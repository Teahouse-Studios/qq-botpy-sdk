import asyncio
import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Optional, Protocol, Tuple, Union

from .._internal.async_utils import maybe_await
from .._internal.errors import extract_exception_error_code
from .._internal.fs import sanitize_filename
from .._internal.logging import get_logger
from .errors import UploadDailyLimitExceededError
from .message import CHUNKED_MEDIA_MAX_SIZE, MEDIA_FILE_SIZE_LIMITS, MediaFileType
from .upload_cache import UploadCache


MD5_10M_SIZE = 10_002_432
DEFAULT_CONCURRENT_PARTS = 1
MAX_CONCURRENT_PARTS = 10
DEFAULT_PART_FINISH_RETRY_TIMEOUT = 120.0
MAX_PART_FINISH_RETRY_TIMEOUT = 600.0
PART_FINISH_RETRY_INTERVAL = 1.0
UPLOAD_PREPARE_DAILY_LIMIT_CODE = 40093002
PART_FINISH_RETRYABLE_CODE = 40093001


class ChunkedUploadApi(Protocol):
    async def post_upload_prepare(self, scope: str, target_id: str, **payload: Any) -> Mapping[str, Any]: ...

    async def put_upload_part(self, presigned_url: str, data: bytes, *, timeout: float = 300) -> Any: ...

    async def post_upload_part_finish(self, scope: str, target_id: str, **payload: Any) -> Any: ...

    async def post_upload_complete(self, scope: str, target_id: str, **payload: Any) -> Mapping[str, Any]: ...


ProgressCallback = Callable[[int, int], Union[Awaitable[None], None]]


@dataclass(frozen=True)
class ChunkedUploadProgress:
    completed_parts: int
    total_parts: int
    uploaded_bytes: int
    total_bytes: int


@dataclass(frozen=True)
class UploadHashes:
    md5: str
    sha1: str
    md5_10m: str


@dataclass(frozen=True)
class _UploadPart:
    index: int
    presigned_url: str


class ChunkedMediaUploader:
    """执行 QQ 开放平台的大文件分片上传流程。"""

    def __init__(
        self,
        api: ChunkedUploadApi,
        *,
        logger: Any = None,
        upload_cache: Optional[UploadCache] = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.api = api
        self.logger = logger or get_logger("botpy.protocol.media")
        self.upload_cache = upload_cache
        self._sleep = sleep
        self._clock = clock

    async def upload(
        self,
        scope: str,
        target_id: str,
        file_type: Union[int, MediaFileType],
        *,
        data: Optional[bytes] = None,
        local_path: Optional[Union[str, Path]] = None,
        file_name: Optional[str] = None,
        on_progress: Optional[ProgressCallback] = None,
        require_raw_url: bool = False,
    ) -> Mapping[str, Any]:
        if scope not in ("c2c", "group"):
            raise ValueError("分片上传仅支持 c2c 和 group 目标")
        if not isinstance(target_id, str) or not target_id:
            raise ValueError("必须提供非空 target_id")
        if (data is None) == (local_path is None):
            raise ValueError("分片上传必须在 data 和 local_path 中恰好提供一项")
        if file_name is not None and not isinstance(file_name, str):
            raise TypeError("file_name 必须为字符串")
        if on_progress is not None and not callable(on_progress):
            raise TypeError("on_progress 必须为可调用对象")
        if not isinstance(require_raw_url, bool):
            raise TypeError("require_raw_url 必须为布尔值")
        try:
            normalized_type = MediaFileType(file_type)
        except (TypeError, ValueError) as exc:
            raise ValueError("file_type 必须为有效的 MediaFileType") from exc
        if isinstance(file_type, bool):
            raise ValueError("file_type 必须为有效的 MediaFileType")

        path: Optional[Path] = None
        if data is not None:
            if not isinstance(data, bytes):
                raise TypeError("data 必须为 bytes")
            file_size = len(data)
            display_name = file_name or "file"
            path_label = "<bytes>"
        else:
            path = Path(local_path)
            file_size = await asyncio.to_thread(_inspect_local_file, path)
            display_name = file_name or path.name
            path_label = str(path)

        self._validate_size(normalized_type, file_size)
        hashes = (
            await asyncio.to_thread(_hash_bytes, data)
            if data is not None
            else await asyncio.to_thread(_hash_file, path)
        )
        if self.upload_cache is not None:
            cached = self.upload_cache.get_response(hashes.md5, scope, target_id, normalized_type)
            if cached is not None and (not require_raw_url or cached.get("raw_url")):
                return {**cached, "cached": True}
        prepare_name = sanitize_filename(display_name) if normalized_type == MediaFileType.FILE else display_name
        try:
            prepared = await self.api.post_upload_prepare(
                scope,
                target_id,
                file_type=int(normalized_type),
                file_name=prepare_name,
                file_size=file_size,
                md5=hashes.md5,
                sha1=hashes.sha1,
                md5_10m=hashes.md5_10m,
            )
        except Exception as exc:
            if extract_exception_error_code(exc) == UPLOAD_PREPARE_DAILY_LIMIT_CODE:
                raise UploadDailyLimitExceededError(path_label, file_size, str(exc)) from exc
            raise

        upload_id, block_size, parts, concurrency, retry_timeout = _parse_prepare_response(prepared, file_size)
        semaphore = asyncio.Semaphore(concurrency)
        completed_parts = 0
        uploaded_bytes = 0

        async def upload_part(part: _UploadPart) -> None:
            nonlocal completed_parts, uploaded_bytes
            async with semaphore:
                offset = (part.index - 1) * block_size
                length = min(block_size, file_size - offset)
                if length <= 0:
                    raise ValueError(f"上传分片 {part.index} 超出源文件范围")
                # 在工作线程中完成分片读取与 MD5 计算，避免大块数据阻塞事件循环。
                part_data, part_md5 = await asyncio.to_thread(
                    _read_and_hash_part,
                    path,
                    data,
                    offset,
                    length,
                    part.index,
                )

                await self.api.put_upload_part(part.presigned_url, part_data, timeout=300)
                await self._finish_part(
                    scope,
                    target_id,
                    upload_id=upload_id,
                    part_index=part.index,
                    block_size=length,
                    md5=part_md5,
                    retry_timeout=retry_timeout,
                )
                completed_parts += 1
                uploaded_bytes += length
                if on_progress is not None:
                    await maybe_await(on_progress(uploaded_bytes, file_size))

        # 直接使用信号量并发调度全部分片，避免单个慢分片拖慢整批槽位释放。
        tasks = [asyncio.create_task(upload_part(part)) for part in parts]
        try:
            await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

        completed = await self.api.post_upload_complete(scope, target_id, upload_id=upload_id)
        if self.upload_cache is not None and isinstance(completed, Mapping):
            self.upload_cache.store_response(hashes.md5, scope, target_id, normalized_type, completed)
        return completed

    async def _finish_part(
        self,
        scope: str,
        target_id: str,
        *,
        upload_id: str,
        part_index: int,
        block_size: int,
        md5: str,
        retry_timeout: float,
    ) -> None:
        deadline = self._clock() + retry_timeout
        while True:
            try:
                # 线上接口要求从 1 开始的分片索引与数字类型 block_size，此处按实际接口约定发送。
                await self.api.post_upload_part_finish(
                    scope,
                    target_id,
                    upload_id=upload_id,
                    part_index=part_index,
                    block_size=block_size,
                    md5=md5,
                )
                return
            except Exception as exc:
                if extract_exception_error_code(exc) != PART_FINISH_RETRYABLE_CODE:
                    raise
                remaining = deadline - self._clock()
                if remaining <= 0:
                    raise
                delay = min(PART_FINISH_RETRY_INTERVAL, remaining)
                self.logger.warning(
                    "[botpy] 分片 %d 确认尚未就绪，%.1f 秒后重试",
                    part_index,
                    delay,
                )
                await self._sleep(delay)

    @staticmethod
    def _validate_size(file_type: MediaFileType, file_size: int) -> None:
        if file_size <= 0:
            raise ValueError("媒体文件不能为空")
        limit = MEDIA_FILE_SIZE_LIMITS.get(int(file_type), CHUNKED_MEDIA_MAX_SIZE)
        if file_size > limit:
            raise ValueError(f"{file_type.name.lower()} 类型媒体文件过大，上限为 {limit // (1024 * 1024)} MiB")


def _inspect_local_file(path: Path) -> int:
    if path.is_symlink() or not path.is_file():
        raise ValueError("local_path 必须指向常规文件且不得为符号链接")
    return path.stat().st_size


def _read_and_hash_part(
    path: Optional[Path],
    data: Optional[bytes],
    offset: int,
    length: int,
    part_index: int,
) -> Tuple[bytes, str]:
    if data is not None:
        part_data = data[offset : offset + length]
    else:
        assert path is not None
        part_data = _read_file_part(path, offset, length)
    if len(part_data) != length:
        raise OSError(f"读取分片 {part_index} 期间源文件发生变更")
    return part_data, hashlib.md5(part_data).hexdigest()


def _parse_prepare_response(
    response: Mapping[str, Any],
    file_size: int,
) -> tuple[str, int, list[_UploadPart], int, float]:
    # 兼容线上返回的多种字段结构，包括字符串数字与嵌套在 `upload_config` 中的配置项。
    if not isinstance(response, Mapping):
        raise ValueError("upload_prepare 返回的响应不是 JSON 对象")
    upload_id = response.get("upload_id")
    raw_config = response.get("upload_config")
    config: Mapping[str, Any] = raw_config if isinstance(raw_config, Mapping) else {}
    block_size = _coerce_int(_first_present(response.get("block_size"), config.get("block_size")))
    raw_parts = response.get("parts")
    if not isinstance(upload_id, str) or not upload_id:
        raise ValueError("upload_prepare 响应缺少有效 upload_id")
    if block_size is None or block_size <= 0:
        raise ValueError("upload_prepare 响应包含无效 block_size")
    if not isinstance(raw_parts, list) or not raw_parts:
        raise ValueError("upload_prepare 响应缺少有效 parts 列表")

    raw_indexes = []
    raw_urls = []
    for raw_part in raw_parts:
        if not isinstance(raw_part, Mapping):
            raise ValueError("upload_prepare 响应包含格式无效的分片项")
        index = _coerce_int(raw_part.get("index"))
        url = raw_part.get("presigned_url")
        if index is None or index < 0:
            raise ValueError("upload_prepare 响应包含无效分片索引")
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ValueError("upload_prepare 响应包含无效 presigned_url")
        raw_indexes.append(index)
        raw_urls.append(url)

    # 线上接口返回的分片索引可能从 0 或 1 开始，统一规范化为从 1 开始。
    first_index = min(raw_indexes)
    if first_index == 0:
        index_offset = 1
    elif first_index == 1:
        index_offset = 0
    else:
        raise ValueError("upload_prepare 响应包含无效分片索引")

    parts = []
    seen_indexes = set()
    for index, url in zip(raw_indexes, raw_urls):
        index += index_offset
        if index in seen_indexes:
            raise ValueError("upload_prepare 响应包含重复分片索引")
        if (index - 1) * block_size >= file_size:
            raise ValueError("upload_prepare 响应包含超出源文件范围的分片")
        seen_indexes.add(index)
        parts.append(_UploadPart(index=index, presigned_url=url))

    expected_indexes = set(range(1, (file_size + block_size - 1) // block_size + 1))
    if seen_indexes != expected_indexes:
        raise ValueError("upload_prepare 响应的分片未完整覆盖源文件")
    parts.sort(key=lambda part: part.index)

    concurrency = _coerce_int(_first_present(config.get("concurrency"), response.get("concurrency")))
    if concurrency is None or concurrency <= 0:
        concurrency = DEFAULT_CONCURRENT_PARTS
    concurrency = min(concurrency, MAX_CONCURRENT_PARTS)

    raw_retry_timeout = _coerce_number(_first_present(config.get("retry_timeout"), response.get("retry_timeout")))
    if raw_retry_timeout is not None and raw_retry_timeout > 0:
        retry_timeout = min(max(float(raw_retry_timeout), 0.0), MAX_PART_FINISH_RETRY_TIMEOUT)
    else:
        retry_timeout = DEFAULT_PART_FINISH_RETRY_TIMEOUT
    return upload_id, block_size, parts, concurrency, retry_timeout


def _first_present(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value
    return None


def _coerce_int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        if text.lstrip("+-").isdigit():
            return int(text)
    return None


def _coerce_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        try:
            return float(text)
        except ValueError:
            return None
    return None


def _hash_bytes(data: bytes) -> UploadHashes:
    md5 = hashlib.md5(data).hexdigest()
    sha1 = hashlib.sha1(data).hexdigest()
    md5_10m = hashlib.md5(data[:MD5_10M_SIZE]).hexdigest() if len(data) > MD5_10M_SIZE else md5
    return UploadHashes(md5=md5, sha1=sha1, md5_10m=md5_10m)


def _hash_file(path: Path) -> UploadHashes:
    md5_hash = hashlib.md5()
    sha1_hash = hashlib.sha1()
    md5_10m_hash = hashlib.md5()
    consumed = 0
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            md5_hash.update(chunk)
            sha1_hash.update(chunk)
            remaining = MD5_10M_SIZE - consumed
            if remaining > 0:
                md5_10m_hash.update(chunk[:remaining])
            consumed += len(chunk)
    md5 = md5_hash.hexdigest()
    md5_10m = md5_10m_hash.hexdigest() if consumed > MD5_10M_SIZE else md5
    return UploadHashes(md5=md5, sha1=sha1_hash.hexdigest(), md5_10m=md5_10m)


def _read_file_part(path: Path, offset: int, length: int) -> bytes:
    with path.open("rb") as source:
        source.seek(offset)
        return source.read(length)
