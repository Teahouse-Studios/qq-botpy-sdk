import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from typing import Any, AsyncIterator, Dict, Mapping, Optional, Tuple

from .._internal.async_utils import maybe_await
from .._internal.fs import encode_urlsafe_key
from ..protocol.models import InboundAttachment, SessionState
from ..protocol.session import validate_session_state
from .kv import KVStore


@dataclass(frozen=True)
class HistoryEntry:
    """会话历史缓冲中的单条消息记录。"""

    sender_id: str
    content: str
    timestamp: int
    message_id: str
    sender_name: Optional[str] = None


@dataclass(frozen=True)
class RefEntry:
    """引用消息索引中的单条消息记录。"""

    message_id: str
    sender_id: str
    content: str
    timestamp: Optional[str] = None
    sender_name: Optional[str] = None
    author_is_bot: Optional[bool] = None
    scope: Optional[str] = None
    attachments: Tuple[InboundAttachment, ...] = ()
    extra: Mapping[str, Any] = field(default_factory=dict)


class KVHistoryStore:
    """将 ``HistoryStore`` 映射到任意 ``KVStore``，按会话键细粒度加锁。"""

    def __init__(
        self,
        store: KVStore,
        *,
        prefix: str = "botpy:history:",
        ttl: Optional[float] = None,
    ) -> None:
        self.store = store
        self.prefix = prefix
        self.ttl = ttl
        self._locks: Dict[str, Tuple[asyncio.Lock, int]] = {}

    @asynccontextmanager
    async def _group_lock(self, key: str) -> AsyncIterator[None]:
        lock, waiters = self._locks.get(key, (None, 0))
        if lock is None:
            lock = asyncio.Lock()
        self._locks[key] = (lock, waiters + 1)
        try:
            async with lock:
                yield
        finally:
            current_lock, current_waiters = self._locks[key]
            if current_waiters <= 1:
                self._locks.pop(key, None)
            else:
                self._locks[key] = (current_lock, current_waiters - 1)

    async def append(self, group_key: str, entry: HistoryEntry, limit: int) -> None:
        if limit < 1:
            raise ValueError("limit 必须大于 0")
        key = self._key(group_key)
        async with self._group_lock(key):
            raw = await maybe_await(self.store.get(key))
            entries = _history_entries(raw)
            if any(existing.message_id == entry.message_id for existing in entries):
                return
            entries.append(entry)
            entries = entries[-limit:]
            await maybe_await(self.store.set(key, [asdict(item) for item in entries], ttl=self.ttl))

    async def list(self, group_key: str, limit: int) -> list[HistoryEntry]:
        if limit < 1:
            raise ValueError("limit 必须大于 0")
        raw = await maybe_await(self.store.get(self._key(group_key)))
        return _history_entries(raw)[-limit:]

    async def clear(self, group_key: str) -> None:
        key = self._key(group_key)
        async with self._group_lock(key):
            await maybe_await(self.store.delete(key))

    def _key(self, value: str) -> str:
        return self.prefix + encode_urlsafe_key(value)


class KVRefIndexStore:
    """将 ``RefIndexStore`` 映射到任意 ``KVStore``。"""

    def __init__(
        self,
        store: KVStore,
        *,
        prefix: str = "botpy:ref:",
        ttl: Optional[float] = 7 * 24 * 60 * 60,
    ) -> None:
        self.store = store
        self.prefix = prefix
        self.ttl = ttl

    async def get(self, key: str) -> Optional[RefEntry]:
        raw = await maybe_await(self.store.get(self._key(key)))
        return _ref_entry(raw)

    async def set(self, key: str, entry: RefEntry) -> None:
        payload = asdict(entry)
        payload["attachments"] = [_attachment_payload(item) for item in entry.attachments]
        await maybe_await(self.store.set(self._key(key), payload, ttl=self.ttl))

    async def delete(self, key: str) -> bool:
        return bool(await maybe_await(self.store.delete(self._key(key))))

    def _key(self, value: str) -> str:
        return self.prefix + encode_urlsafe_key(value)


class KVSessionStore:
    """使用 ``KVStore`` 实现 Gateway ``SessionStore``。"""

    def __init__(
        self,
        store: KVStore,
        *,
        prefix: str = "botpy:session:",
        ttl: float = 300,
    ) -> None:
        self.store = store
        self.prefix = prefix
        self.ttl = ttl

    async def load(self, app_id: str, shard_id: int) -> Optional[SessionState]:
        raw = await maybe_await(self.store.get(self._key(app_id, shard_id)))
        if raw is None:
            return None
        state = validate_session_state(raw, expected_shard_id=shard_id)
        if state is None:
            await self.clear(app_id, shard_id)
            return None
        return state

    async def save(self, app_id: str, state: SessionState) -> None:
        if not state.session_id or state.sequence is None:
            return
        await maybe_await(self.store.set(self._key(app_id, state.shard_id), asdict(state), ttl=self.ttl))

    async def clear(self, app_id: str, shard_id: int) -> None:
        await maybe_await(self.store.delete(self._key(app_id, shard_id)))

    async def close(self) -> None:
        flush = getattr(self.store, "flush", None)
        if callable(flush):
            await maybe_await(flush())

    def _key(self, app_id: str, shard_id: int) -> str:
        return f"{self.prefix}{encode_urlsafe_key(app_id)}:{shard_id}"


def _history_entries(value: Any) -> list[HistoryEntry]:
    if not isinstance(value, list):
        return []
    entries = []
    for item in value:
        if not isinstance(item, dict):
            continue
        try:
            entries.append(HistoryEntry(**item))
        except TypeError:
            continue
    return entries


def _ref_entry(value: Any) -> Optional[RefEntry]:
    if not isinstance(value, dict):
        return None
    payload = dict(value)
    attachments = payload.get("attachments")
    payload["attachments"] = tuple(
        attachment for attachment in (_attachment(item) for item in attachments or ()) if attachment is not None
    )
    try:
        return RefEntry(**payload)
    except TypeError:
        return None


def _attachment_payload(attachment: InboundAttachment) -> dict[str, Any]:
    payload = asdict(attachment)
    payload["raw"] = dict(attachment.raw)
    return payload


def _attachment(value: Any) -> Optional[InboundAttachment]:
    if not isinstance(value, dict):
        return None
    try:
        return InboundAttachment(**value)
    except TypeError:
        return None
