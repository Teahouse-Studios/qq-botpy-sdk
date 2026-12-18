import asyncio
from collections import OrderedDict
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import time
from typing import Any, Callable, Dict, Optional, Protocol, Union, runtime_checkable

from .._internal.fs import AsyncJsonPersister, restrict_file
from .._internal.logging import get_logger

# 进程内与单文件键值存储的默认最大条目数，超出时优先清理过期键并按 LRU 淘汰。
DEFAULT_KV_MAX_SIZE = 10_000


def _validate_max_size(max_size: Optional[int]) -> Optional[int]:
    if max_size is None:
        return None
    if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size <= 0:
        raise ValueError("max_size 必须为正整数或 None")
    return max_size


@runtime_checkable
class KVStore(Protocol):
    """支持 TTL 的异步键值存储接口。"""

    async def get(self, key: str) -> Any: ...

    async def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None: ...

    async def delete(self, key: str) -> bool: ...

    async def has(self, key: str) -> bool: ...

    async def keys(self, prefix: Optional[str] = None) -> list[str]: ...

    async def clear(self, prefix: Optional[str] = None) -> None: ...


@dataclass
class _Entry:
    value: Any
    expire_at: Optional[float] = None


class MemoryKVStore:
    """适用于测试和单进程临时状态的内存键值存储，支持 TTL 与 LRU 容量上限。"""

    def __init__(
        self,
        *,
        max_size: Optional[int] = DEFAULT_KV_MAX_SIZE,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_size = _validate_max_size(max_size)
        self._clock = clock
        self._entries: Dict[str, _Entry] = {}
        self._lru: "OrderedDict[str, None]" = OrderedDict()
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> Any:
        async with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if self._expired(entry):
                self._entries.pop(key, None)
                self._lru.pop(key, None)
                return None
            self._touch(key)
            return entry.value

    async def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None:
        expire_at = self._clock() + ttl if ttl is not None and ttl > 0 else None
        async with self._lock:
            self._entries[key] = _Entry(value=value, expire_at=expire_at)
            self._touch(key)
            self._enforce_limit()

    async def delete(self, key: str) -> bool:
        async with self._lock:
            self._lru.pop(key, None)
            return self._entries.pop(key, None) is not None

    async def has(self, key: str) -> bool:
        return await self.get(key) is not None

    async def keys(self, prefix: Optional[str] = None) -> list[str]:
        async with self._lock:
            self._purge_expired()
            keys = list(self._entries)
        return [key for key in keys if prefix is None or key.startswith(prefix)]

    async def clear(self, prefix: Optional[str] = None) -> None:
        async with self._lock:
            if prefix is None:
                self._entries.clear()
                self._lru.clear()
            else:
                for key in tuple(self._entries):
                    if key.startswith(prefix):
                        self._entries.pop(key, None)
                        self._lru.pop(key, None)

    async def close(self) -> None:
        return None

    async def size(self) -> int:
        async with self._lock:
            self._purge_expired()
            return len(self._entries)

    def _touch(self, key: str) -> None:
        self._lru[key] = None
        self._lru.move_to_end(key)

    def _expired(self, entry: _Entry) -> bool:
        return entry.expire_at is not None and entry.expire_at <= self._clock()

    def _purge_expired(self) -> None:
        for key, entry in tuple(self._entries.items()):
            if self._expired(entry):
                self._entries.pop(key, None)
                self._lru.pop(key, None)

    def _enforce_limit(self) -> None:
        if self.max_size is None or len(self._entries) <= self.max_size:
            return
        self._purge_expired()
        while len(self._entries) > self.max_size and self._lru:
            evicted_key, _ = self._lru.popitem(last=False)
            self._entries.pop(evicted_key, None)


class JsonFileKVStore:
    """单进程 JSON 文件键值存储，支持节流保存、紧凑序列化与原子替换。"""

    def __init__(
        self,
        directory: Union[str, os.PathLike[str]],
        *,
        file_name: str = "kv-store.json",
        save_throttle: float = 1,
        max_size: Optional[int] = DEFAULT_KV_MAX_SIZE,
        clock: Callable[[], float] = time.time,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        if (
            not isinstance(file_name, str)
            or not file_name
            or file_name in {".", ".."}
            or "/" in file_name
            or "\\" in file_name
            or Path(file_name).name != file_name
        ):
            raise ValueError("file_name 必须为不包含路径分隔符的相对文件名")
        self.path = Path(directory) / file_name
        self.save_throttle = max(0.0, save_throttle)
        self.max_size = _validate_max_size(max_size)
        self._clock = clock
        self._logger = logger or get_logger("botpy.storage.kv")
        self._entries: Dict[str, _Entry] = {}
        self._lru: "OrderedDict[str, None]" = OrderedDict()
        self._loaded = False
        self._init_lock = asyncio.Lock()
        self._lock = asyncio.Lock()
        self._persister = AsyncJsonPersister(
            self.path,
            throttle=self.save_throttle,
            defer_first=True,
            indent=None,
            logger=self._logger,
            error_label="保存键值存储失败",
        )

    async def get(self, key: str) -> Any:
        await self._ensure_loaded()
        should_save = False
        async with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if self._expired(entry):
                self._entries.pop(key, None)
                self._lru.pop(key, None)
                should_save = True
                result = None
            else:
                self._touch(key)
                result = entry.value
        if should_save:
            await self._schedule_save()
        return result

    async def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None:
        await self._ensure_loaded()
        expire_at = self._clock() + ttl if ttl is not None and ttl > 0 else None
        async with self._lock:
            self._entries[key] = _Entry(value=value, expire_at=expire_at)
            self._touch(key)
            self._enforce_limit()
        await self._schedule_save()

    async def delete(self, key: str) -> bool:
        await self._ensure_loaded()
        async with self._lock:
            self._lru.pop(key, None)
            removed = self._entries.pop(key, None) is not None
        if removed:
            await self._schedule_save()
        return removed

    async def has(self, key: str) -> bool:
        return await self.get(key) is not None

    async def keys(self, prefix: Optional[str] = None) -> list[str]:
        await self._ensure_loaded()
        async with self._lock:
            removed = self._purge_expired()
            keys = list(self._entries)
        if removed:
            await self._schedule_save()
        return [key for key in keys if prefix is None or key.startswith(prefix)]

    async def clear(self, prefix: Optional[str] = None) -> None:
        await self._ensure_loaded()
        async with self._lock:
            if prefix is None:
                changed = bool(self._entries)
                self._entries.clear()
                self._lru.clear()
            else:
                matched = [key for key in self._entries if key.startswith(prefix)]
                changed = bool(matched)
                for key in matched:
                    self._entries.pop(key, None)
                    self._lru.pop(key, None)
        if changed:
            await self._schedule_save()

    async def flush(self) -> None:
        await self._ensure_loaded()
        await self._persister.flush()

    async def close(self) -> None:
        await self.flush()

    async def size(self) -> int:
        return len(await self.keys())

    async def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        async with self._init_lock:
            if self._loaded:
                return
            entries = await asyncio.to_thread(self._load_sync)
            async with self._lock:
                self._entries = entries
                self._lru = OrderedDict((key, None) for key in entries)
                self._enforce_limit()
            self._loaded = True

    def _touch(self, key: str) -> None:
        self._lru[key] = None
        self._lru.move_to_end(key)

    async def _schedule_save(self) -> None:
        # 持久化调度在主锁外执行，避免磁盘写入阻塞其他内存读写操作。
        await self._persister.schedule(snapshot_provider=self._build_snapshot)

    async def _build_snapshot(self) -> Dict[str, Any]:
        async with self._lock:
            self._purge_expired()
            entries = {
                key: {"value": entry.value, "expire_at": entry.expire_at}
                for key, entry in self._entries.items()
            }
        return {"version": 1, "entries": entries}

    def _load_sync(self) -> Dict[str, _Entry]:
        if self.path.is_symlink():
            self.path.unlink(missing_ok=True)
            return {}
        if not self.path.exists():
            return {}
        try:
            restrict_file(self.path)
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            raw_entries = payload.get("entries", payload)
            if not isinstance(raw_entries, dict):
                return {}
            entries: Dict[str, _Entry] = {}
            for key, value in raw_entries.items():
                if not isinstance(key, str) or not isinstance(value, dict) or "value" not in value:
                    continue
                expire_at = value.get("expire_at")
                entry = _Entry(
                    value=value["value"],
                    expire_at=float(expire_at) if expire_at is not None else None,
                )
                if not self._expired(entry):
                    entries[key] = entry
            return entries
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
            self._logger.warning("[botpy] 读取键值存储 %s 失败：%s", self.path, exc)
            return {}

    def _expired(self, entry: _Entry) -> bool:
        return entry.expire_at is not None and entry.expire_at <= self._clock()

    def _purge_expired(self) -> bool:
        removed = False
        for key, entry in tuple(self._entries.items()):
            if self._expired(entry):
                self._entries.pop(key, None)
                self._lru.pop(key, None)
                removed = True
        return removed

    def _enforce_limit(self) -> None:
        if self.max_size is None or len(self._entries) <= self.max_size:
            return
        self._purge_expired()
        while len(self._entries) > self.max_size and self._lru:
            evicted_key, _ = self._lru.popitem(last=False)
            self._entries.pop(evicted_key, None)


FileKVStore = JsonFileKVStore
