import asyncio
import json
import logging
import os
from pathlib import Path
import time
from typing import Callable, Dict, Mapping, Optional, Protocol, Tuple, Union, runtime_checkable

from .._internal.fs import AsyncJsonPersister, encode_urlsafe_key, restrict_file
from .._internal.logging import get_logger
from .models import SessionState


SessionKey = Tuple[str, int]


def validate_session_state(
    payload: object,
    *,
    expected_shard_id: int,
    expected_app_id: Optional[str] = None,
) -> Optional[SessionState]:
    """校验持久化字典并构造合法的 :class:`SessionState`。

    :param payload: 反序列化所得的会话数据映射。
    :param expected_shard_id: 期望匹配的分片编号。
    :param expected_app_id: 可选的期望机器人 AppID。
    :return: 校验通过时返回 ``SessionState``，否则返回 ``None``。
    """

    if not isinstance(payload, Mapping):
        return None
    if expected_app_id is not None and payload.get("app_id") != expected_app_id:
        return None
    session_id = payload.get("session_id")
    sequence = payload.get("sequence")
    shard_id = payload.get("shard_id")
    shard_count = payload.get("shard_count")
    if (
        not isinstance(session_id, str)
        or not session_id
        or not isinstance(sequence, int)
        or isinstance(sequence, bool)
        or not isinstance(shard_id, int)
        or isinstance(shard_id, bool)
        or shard_id != expected_shard_id
        or not isinstance(shard_count, int)
        or isinstance(shard_count, bool)
        or shard_count < 1
    ):
        return None
    return SessionState(
        session_id=session_id,
        sequence=sequence,
        shard_id=shard_id,
        shard_count=shard_count,
    )


async def _session_sleep(delay: float) -> None:
    await asyncio.sleep(delay)


@runtime_checkable
class SessionStore(Protocol):
    """Gateway Resume 状态的异步持久化接口。"""

    async def load(self, app_id: str, shard_id: int) -> Optional[SessionState]: ...

    async def save(self, app_id: str, state: SessionState) -> None: ...

    async def clear(self, app_id: str, shard_id: int) -> None: ...

    async def close(self) -> None: ...


class MemorySessionStore:
    """带过期时间的进程内 SessionStore，适合测试和自定义适配器示例。"""

    def __init__(self, *, ttl: float = 300, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = max(0.0, ttl)
        self._clock = clock
        self._states: Dict[SessionKey, Tuple[SessionState, float]] = {}
        self._lock = asyncio.Lock()

    async def load(self, app_id: str, shard_id: int) -> Optional[SessionState]:
        key = (app_id, shard_id)
        async with self._lock:
            stored = self._states.get(key)
            if stored is None:
                return None
            state, saved_at = stored
            if self._clock() - saved_at > self.ttl:
                self._states.pop(key, None)
                return None
            return state

    async def save(self, app_id: str, state: SessionState) -> None:
        async with self._lock:
            self._states[(app_id, state.shard_id)] = (state, self._clock())

    async def clear(self, app_id: str, shard_id: int) -> None:
        async with self._lock:
            self._states.pop((app_id, shard_id), None)

    async def close(self) -> None:
        return None


class JsonFileSessionStore:
    """按机器人和分片保存独立 JSON 文件的 SessionStore。"""

    def __init__(
        self,
        directory: Union[str, os.PathLike[str]],
        *,
        ttl: float = 300,
        save_throttle: float = 1,
        clock: Callable[[], float] = time.time,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.directory = Path(directory)
        self.ttl = max(0.0, ttl)
        self.save_throttle = max(0.0, save_throttle)
        self._clock = clock
        self._logger = logger or get_logger("botpy.protocol.session")
        self._lock = asyncio.Lock()
        self._persisters: Dict[SessionKey, AsyncJsonPersister] = {}

    async def load(self, app_id: str, shard_id: int) -> Optional[SessionState]:
        self._validate_identity(app_id, shard_id)
        key = (app_id, shard_id)
        async with self._lock:
            persister = self._persisters.get(key)
        if persister is not None:
            await persister.flush()
        return await asyncio.to_thread(self._load_sync, app_id, shard_id)

    async def save(self, app_id: str, state: SessionState) -> None:
        self._validate_identity(app_id, state.shard_id)
        if not state.session_id or state.sequence is None:
            return

        key = (app_id, state.shard_id)
        payload = {
            "app_id": app_id,
            "session_id": state.session_id,
            "sequence": state.sequence,
            "shard_id": state.shard_id,
            "shard_count": state.shard_count,
            "saved_at": self._clock(),
        }
        async with self._lock:
            persister = self._persisters.get(key)
            if persister is None:
                persister = AsyncJsonPersister(
                    self._path_for(app_id, state.shard_id),
                    throttle=self.save_throttle,
                    defer_first=False,
                    indent=None,
                    clock=self._clock,
                    sleep=_session_sleep,
                    logger=self._logger,
                    error_label="保存 Gateway 会话失败",
                )
                self._persisters[key] = persister
        # 磁盘写入在主锁外由持久化器串行执行，避免阻塞 WebSocket 帧读取。
        await persister.schedule(payload, raise_on_error=(self.save_throttle == 0))

    async def clear(self, app_id: str, shard_id: int) -> None:
        self._validate_identity(app_id, shard_id)
        key = (app_id, shard_id)
        async with self._lock:
            persister = self._persisters.pop(key, None)
        if persister is not None:
            await persister.cancel()
        await asyncio.to_thread(self._remove_sync, app_id, shard_id)

    async def close(self) -> None:
        async with self._lock:
            persisters = tuple(self._persisters.values())
        if persisters:
            await asyncio.gather(*(persister.flush() for persister in persisters), return_exceptions=True)

    def _load_sync(self, app_id: str, shard_id: int) -> Optional[SessionState]:
        path = self._path_for(app_id, shard_id)
        if path.is_symlink():
            self._remove_path(path)
            return None
        if not path.exists():
            return None
        try:
            restrict_file(path)
            payload = json.loads(path.read_text(encoding="utf-8"))
            saved_at = float(payload["saved_at"])
            if self._clock() - saved_at > self.ttl:
                self._remove_path(path)
                return None
            state = validate_session_state(payload, expected_shard_id=shard_id, expected_app_id=app_id)
            if state is None:
                self._remove_path(path)
                return None
            return state
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            self._logger.warning("[botpy] 无法读取 Gateway 会话文件 %s：%s", path, exc)
            self._remove_path(path)
            return None

    def _remove_sync(self, app_id: str, shard_id: int) -> None:
        self._remove_path(self._path_for(app_id, shard_id))

    @staticmethod
    def _remove_path(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except (OSError, NotImplementedError):
            pass

    def _path_for(self, app_id: str, shard_id: int) -> Path:
        self._validate_identity(app_id, shard_id)
        encoded_app_id = encode_urlsafe_key(app_id)
        return self.directory / f"session-{encoded_app_id}-{shard_id}.json"

    @staticmethod
    def _validate_identity(app_id: str, shard_id: int) -> None:
        if not isinstance(app_id, str) or not app_id:
            raise ValueError("app_id 必须为非空字符串")
        if isinstance(shard_id, bool) or not isinstance(shard_id, int) or shard_id < 0:
            raise ValueError("shard_id 必须为非负整数")


FileSessionStore = JsonFileSessionStore
