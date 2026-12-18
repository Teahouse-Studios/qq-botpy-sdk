import hashlib
import heapq
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple, Union

from .message import MediaFileType
from .models import ChatScope


DEFAULT_UPLOAD_CACHE_SIZE = 500
DEFAULT_UPLOAD_CACHE_SAFETY_MARGIN = 60


def compute_file_hash(data: bytes) -> str:
    """计算上传缓存使用的 MD5 内容摘要。"""

    if not isinstance(data, bytes):
        raise TypeError("data 必须为 bytes")
    return hashlib.md5(data).hexdigest()


@dataclass(frozen=True)
class UploadCacheStats:
    size: int
    max_size: int


@dataclass(frozen=True)
class _UploadCacheEntry:
    file_info: str
    file_uuid: str
    expires_at: float
    generation: int
    raw_url: Optional[str] = None


class UploadCache:
    """按内容、目标和媒体类型缓存平台返回的上传响应字段。"""

    def __init__(
        self,
        *,
        max_size: int = DEFAULT_UPLOAD_CACHE_SIZE,
        safety_margin: int = DEFAULT_UPLOAD_CACHE_SAFETY_MARGIN,
        clock: Callable[[], float] = time.monotonic,
        logger: Any = None,
    ) -> None:
        if not isinstance(max_size, int) or isinstance(max_size, bool) or max_size <= 0:
            raise ValueError("max_size 必须为正整数")
        if not isinstance(safety_margin, int) or isinstance(safety_margin, bool) or safety_margin < 0:
            raise ValueError("safety_margin 必须为非负整数")
        self.max_size = max_size
        self.safety_margin = safety_margin
        self._clock = clock
        self._logger = logger
        self._entries: "OrderedDict[str, _UploadCacheEntry]" = OrderedDict()
        # 按过期时刻组织最小堆，写入与统计时仅弹出已过期条目，避免全表扫描。
        self._expiry_heap: List[Tuple[float, int, str]] = []
        self._generation = 0

    @staticmethod
    def compute_hash(data: bytes) -> str:
        return compute_file_hash(data)

    def get(
        self,
        content_hash: str,
        scope: ChatScope,
        target_id: str,
        file_type: Union[int, MediaFileType],
    ) -> Optional[str]:
        """返回缓存的 ``file_info``，未命中或已过期时返回 ``None``。"""

        cached = self.get_response(content_hash, scope, target_id, file_type)
        return None if cached is None else cached["file_info"]

    def get_response(
        self,
        content_hash: str,
        scope: ChatScope,
        target_id: str,
        file_type: Union[int, MediaFileType],
    ) -> Optional[Dict[str, Any]]:
        """返回缓存的完整响应字段（包含 ``raw_url``），未命中或已过期时返回 ``None``。

        返回的 ``ttl`` 为相对当前时刻的剩余有效秒数。
        """

        key = self._key(content_hash, scope, target_id, file_type)
        entry = self._entries.get(key)
        if entry is None:
            return None
        remaining = entry.expires_at - self._clock()
        if remaining <= 0:
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        if self._logger is not None:
            self._logger.debug("[botpy] 命中上传缓存，file_uuid=%s", entry.file_uuid)
        response = {
            "file_uuid": entry.file_uuid,
            "file_info": entry.file_info,
            "ttl": int(remaining),
        }
        if entry.raw_url:
            response["raw_url"] = entry.raw_url
        return response

    def set(
        self,
        content_hash: str,
        scope: ChatScope,
        target_id: str,
        file_type: Union[int, MediaFileType],
        file_info: str,
        file_uuid: str,
        ttl: Union[int, float],
        *,
        raw_url: Optional[str] = None,
    ) -> None:
        if not isinstance(file_info, str) or not file_info:
            return
        try:
            ttl_seconds = float(ttl)
        except (TypeError, ValueError):
            return
        if ttl_seconds <= 0:
            return

        now = self._clock()
        self._evict_expired(now)

        key = self._key(content_hash, scope, target_id, file_type)
        if key not in self._entries:
            while len(self._entries) >= self.max_size:
                self._entries.popitem(last=False)

        # 缓存过期时间不得超过服务端返回的 TTL，即使该 TTL 短于常规安全余量。
        effective_ttl = max(
            ttl_seconds - self.safety_margin,
            min(10.0, ttl_seconds * 0.9),
        )
        self._generation += 1
        expires_at = now + effective_ttl
        self._entries[key] = _UploadCacheEntry(
            file_info=file_info,
            file_uuid=file_uuid if isinstance(file_uuid, str) else "",
            expires_at=expires_at,
            generation=self._generation,
            raw_url=raw_url if isinstance(raw_url, str) and raw_url else None,
        )
        self._entries.move_to_end(key)
        heapq.heappush(self._expiry_heap, (expires_at, self._generation, key))
        if len(self._expiry_heap) > self.max_size * 4:
            self._compact_heap()

    def store_response(
        self,
        content_hash: str,
        scope: ChatScope,
        target_id: str,
        file_type: Union[int, MediaFileType],
        response: Mapping[str, Any],
    ) -> None:
        self.set(
            content_hash,
            scope,
            target_id,
            file_type,
            response.get("file_info"),
            response.get("file_uuid", ""),
            response.get("ttl", 0),
            raw_url=response.get("raw_url"),
        )

    def stats(self) -> UploadCacheStats:
        self._evict_expired()
        return UploadCacheStats(size=len(self._entries), max_size=self.max_size)

    def clear(self) -> None:
        self._entries.clear()
        self._expiry_heap.clear()

    def _evict_expired(self, now: Optional[float] = None) -> None:
        current = self._clock() if now is None else now
        while self._expiry_heap and self._expiry_heap[0][0] <= current:
            _expires_at, generation, key = heapq.heappop(self._expiry_heap)
            entry = self._entries.get(key)
            if entry is not None and entry.generation == generation:
                self._entries.pop(key, None)

    def _compact_heap(self) -> None:
        self._expiry_heap = [
            (entry.expires_at, entry.generation, key) for key, entry in self._entries.items()
        ]
        heapq.heapify(self._expiry_heap)

    @staticmethod
    def _key(
        content_hash: str,
        scope: ChatScope,
        target_id: str,
        file_type: Union[int, MediaFileType],
    ) -> str:
        if not isinstance(content_hash, str) or not content_hash:
            raise ValueError("必须提供非空 content_hash")
        if scope not in ("c2c", "group", "channel", "dm"):
            raise ValueError("scope 取值无效")
        if not isinstance(target_id, str) or not target_id:
            raise ValueError("必须提供非空 target_id")
        normalized_type = MediaFileType(file_type)
        return f"{content_hash}:{scope}:{target_id}:{int(normalized_type)}"
