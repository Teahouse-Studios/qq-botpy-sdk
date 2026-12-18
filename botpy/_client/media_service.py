# -*- coding: utf-8 -*-
"""媒体上传、分片编排与素材图片管理服务。"""

import asyncio
import base64
import logging
from pathlib import Path
from typing import Any, Mapping, Optional, Tuple, Union
from urllib.parse import unquote, urlparse

from .._internal.fs import sanitize_filename
from .._internal.logging import get_logger
from ..protocol.media import ChunkedMediaUploader, ProgressCallback
from ..protocol.media_image import (
    MediaImageCapacityPolicy,
    MediaImageQuotaPolicy,
    MediaImageRegistry,
    MediaImageUploader,
    MediaImageUploadResult,
)
from ..protocol.message import (
    LARGE_MEDIA_THRESHOLD,
    MAX_MEDIA_UPLOAD_SIZE,
    MEDIA_FILE_SIZE_LIMITS,
    MediaFileType,
    MediaUrlResult,
)
from ..protocol.models import ReplyTarget
from ..protocol.upload_cache import UploadCache, compute_file_hash

_log = get_logger("botpy")


def _coerce_ttl(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, int):
        return max(value, 0)
    if isinstance(value, float):
        return max(int(value), 0)
    if isinstance(value, str):
        text = value.strip()
        try:
            return max(int(float(text)), 0)
        except ValueError:
            return 0
    return 0


def _encode_base64_ascii(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _decode_base64(file_data: str) -> bytes:
    if not isinstance(file_data, str) or not file_data:
        raise ValueError("file_data 必须为非空 base64 字符串")
    try:
        encoded = file_data.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("file_data 必须仅包含 ASCII base64 字符") from exc
    try:
        return base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise ValueError("file_data 必须为有效的 base64 数据") from exc


def _decode_and_hash_base64_upload(file_data: str, max_upload_size: int) -> Tuple[int, str]:
    decoded = _decode_base64(file_data)
    MediaService.validate_media_size(MediaFileType.FILE, len(decoded))
    MediaService.validate_upload_size(len(decoded), max_upload_size=max_upload_size)
    return len(decoded), compute_file_hash(decoded)


def _inspect_local_file(path: Path) -> Tuple[int, str]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("local_path 必须指向常规文件且不得为符号链接")
    return path.stat().st_size, path.name


def _read_and_hash_local_file(path: Path, max_upload_size: int) -> Tuple[bytes, str]:
    raw = path.read_bytes()
    MediaService.validate_upload_size(len(raw), max_upload_size=max_upload_size)
    return raw, compute_file_hash(raw)


class MediaService:
    """负责富媒体上传、缓存复用、分片切换与素材图片生命周期管理的内部服务。"""

    def __init__(
        self,
        api: Any,
        *,
        upload_cache: Optional[UploadCache] = None,
        quota_policy: Optional[MediaImageQuotaPolicy] = None,
        capacity_policy: Optional[MediaImageCapacityPolicy] = None,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.api = api
        self._logger = logger or _log
        self.upload_cache = upload_cache or UploadCache(logger=self._logger)
        self.quota_policy = quota_policy or MediaImageQuotaPolicy()
        self.capacity_policy = capacity_policy or MediaImageCapacityPolicy()
        self._chunked_media_uploader: Optional[ChunkedMediaUploader] = None
        self._media_image_registry: Optional[MediaImageRegistry] = None
        self._media_image_uploader: Optional[MediaImageUploader] = None

    @staticmethod
    def validate_upload_size(size: int, *, max_upload_size: int = MAX_MEDIA_UPLOAD_SIZE) -> None:
        if size > max_upload_size:
            raise ValueError("媒体文件过大，单次上传上限为 20 MiB")

    @staticmethod
    def validate_media_size(file_type: MediaFileType, size: int) -> None:
        if size <= 0:
            raise ValueError("媒体文件不能为空")
        limit = MEDIA_FILE_SIZE_LIMITS[int(file_type)]
        if size > limit:
            raise ValueError(f"{file_type.name.lower()} 类型媒体文件过大，上限为 {limit // (1024 * 1024)} MiB")

    @staticmethod
    def decode_base64(file_data: str) -> bytes:
        return _decode_base64(file_data)

    @staticmethod
    def decode_base64_upload(file_data: str, *, max_upload_size: int = MAX_MEDIA_UPLOAD_SIZE) -> bytes:
        decoded = _decode_base64(file_data)
        MediaService.validate_media_size(MediaFileType.FILE, len(decoded))
        MediaService.validate_upload_size(len(decoded), max_upload_size=max_upload_size)
        return decoded

    @staticmethod
    def sanitize_media_file_name(file_name: str) -> str:
        return sanitize_filename(file_name, default="file")

    def get_chunked_uploader(self) -> ChunkedMediaUploader:
        if self._chunked_media_uploader is None or self._chunked_media_uploader.api is not self.api:
            self._chunked_media_uploader = ChunkedMediaUploader(
                self.api,
                logger=self._logger,
                upload_cache=self.upload_cache,
            )
        elif self._chunked_media_uploader.upload_cache is not self.upload_cache:
            self._chunked_media_uploader.upload_cache = self.upload_cache
        return self._chunked_media_uploader

    def get_media_image_registry(self) -> MediaImageRegistry:
        if self._media_image_registry is None:
            self._media_image_registry = MediaImageRegistry(self.api, logger=self._logger)
        return self._media_image_registry

    def get_media_image_uploader(self) -> MediaImageUploader:
        if self._media_image_uploader is None:
            self._media_image_uploader = MediaImageUploader(
                self.api,
                logger=self._logger,
                quota_policy=self.quota_policy,
                capacity_policy=self.capacity_policy,
                registry=self.get_media_image_registry(),
            )
        return self._media_image_uploader

    async def upload_media(
        self,
        target: ReplyTarget,
        file_type: Union[int, MediaFileType],
        *,
        url: Optional[str] = None,
        file_data: Optional[str] = None,
        data: Optional[bytes] = None,
        local_path: Optional[Union[str, Path]] = None,
        file_name: Optional[str] = None,
        srv_send_msg: bool = False,
        on_progress: Optional[ProgressCallback] = None,
        force_chunked: bool = False,
        require_raw_url: bool = False,
        max_upload_size: int = MAX_MEDIA_UPLOAD_SIZE,
        large_media_threshold: int = LARGE_MEDIA_THRESHOLD,
    ) -> Mapping[str, Any]:
        """上传媒体文件，按体积与选项自动选择单次上传或分片上传协议。"""

        if target.scope not in ("c2c", "group"):
            raise ValueError("媒体上传仅支持 c2c 和 group 目标")
        if isinstance(file_type, bool):
            raise ValueError("file_type 必须为有效的 MediaFileType")
        try:
            normalized_type = MediaFileType(file_type)
        except (TypeError, ValueError) as exc:
            raise ValueError("file_type 必须为有效的 MediaFileType") from exc
        if not isinstance(force_chunked, bool):
            raise TypeError("force_chunked 必须为布尔值")

        sources = (url, file_data, data, local_path)
        if sum(source is not None for source in sources) != 1:
            raise ValueError("必须在 url、file_data、data 和 local_path 中恰好提供一项")
        if force_chunked and url is not None:
            if require_raw_url:
                raise ValueError("upload_media_url 不支持 url 来源")
            raise ValueError("使用 url 上传时不支持 force_chunked")
        if on_progress is not None and not callable(on_progress):
            raise TypeError("on_progress 必须为可调用对象")

        chunked_data: Optional[bytes] = None
        chunked_path: Optional[Path] = None
        content_hash: Optional[str] = None
        inline_bytes: Optional[bytes] = None

        if url is not None:
            if not isinstance(url, str) or not url.strip():
                raise ValueError("url 必须为非空字符串")
        elif file_data is not None:
            if not isinstance(file_data, str) or not file_data:
                raise ValueError("file_data 必须为非空 base64 字符串")
            if force_chunked:
                # 分片路径将完整哈希计算与缓存查询统一交由 ChunkedMediaUploader 在工作线程执行。
                raw_file_data = await asyncio.to_thread(_decode_base64, file_data)
                self.validate_media_size(normalized_type, len(raw_file_data))
                chunked_data = raw_file_data
            else:
                _, content_hash = await asyncio.to_thread(_decode_and_hash_base64_upload, file_data, max_upload_size)
        elif data is not None:
            if not isinstance(data, bytes):
                raise TypeError("data 必须为 bytes")
            size = len(data)
            self.validate_media_size(normalized_type, size)
            if force_chunked or size >= large_media_threshold:
                chunked_data = data
            else:
                self.validate_upload_size(size, max_upload_size=max_upload_size)
                content_hash = await asyncio.to_thread(compute_file_hash, data)
                inline_bytes = data
        else:
            path = Path(local_path)  # type: ignore[arg-type]
            size, resolved_name = await asyncio.to_thread(_inspect_local_file, path)
            self.validate_media_size(normalized_type, size)
            if file_name is None:
                file_name = resolved_name
            if force_chunked or size >= large_media_threshold:
                chunked_path = path
            else:
                self.validate_upload_size(size, max_upload_size=max_upload_size)
                inline_bytes, content_hash = await asyncio.to_thread(_read_and_hash_local_file, path, max_upload_size)

        if content_hash is not None:
            cached = self.upload_cache.get_response(content_hash, target.scope, target.target_id, normalized_type)
            if cached is not None and (not require_raw_url or cached.get("raw_url")):
                return {**cached, "cached": True}

        if chunked_data is not None or chunked_path is not None:
            if srv_send_msg:
                raise ValueError("分片上传协议不支持 srv_send_msg")
            uploader = self.get_chunked_uploader()
            return await uploader.upload(
                target.scope,
                target.target_id,
                normalized_type,
                data=chunked_data,
                local_path=chunked_path,
                file_name=file_name,
                on_progress=on_progress,
                require_raw_url=require_raw_url,
            )

        if inline_bytes is not None:
            file_data = await asyncio.to_thread(_encode_base64_ascii, inline_bytes)

        if file_name is None and url and normalized_type == MediaFileType.FILE:
            file_name = unquote(Path(urlparse(url).path).name) or None
        if file_name is not None:
            file_name = self.sanitize_media_file_name(file_name)

        method = self.api.post_c2c_file if target.scope == "c2c" else self.api.post_group_file
        result = await method(
            target.target_id,
            file_type=int(normalized_type),
            url=url,
            srv_send_msg=srv_send_msg,
            file_data=file_data,
            file_name=file_name if normalized_type == MediaFileType.FILE else None,
        )
        if content_hash is not None and isinstance(result, Mapping):
            self.upload_cache.store_response(content_hash, target.scope, target.target_id, normalized_type, result)
        return result

    async def upload_media_url(
        self,
        target: ReplyTarget,
        file_type: Union[int, MediaFileType],
        *,
        url: Optional[str] = None,
        file_data: Optional[str] = None,
        data: Optional[bytes] = None,
        local_path: Optional[Union[str, Path]] = None,
        file_name: Optional[str] = None,
        on_progress: Optional[ProgressCallback] = None,
        max_upload_size: int = MAX_MEDIA_UPLOAD_SIZE,
        large_media_threshold: int = LARGE_MEDIA_THRESHOLD,
    ) -> MediaUrlResult:
        """强制使用分片协议上传媒体并返回平台临时直接链接 ``raw_url``。"""

        response = await self.upload_media(
            target,
            file_type,
            url=url,
            file_data=file_data,
            data=data,
            local_path=local_path,
            file_name=file_name,
            srv_send_msg=False,
            on_progress=on_progress,
            force_chunked=True,
            require_raw_url=True,
            max_upload_size=max_upload_size,
            large_media_threshold=large_media_threshold,
        )
        raw_url = response.get("raw_url") if isinstance(response, Mapping) else None
        if not isinstance(raw_url, str) or not raw_url:
            raise RuntimeError("媒体上传响应缺少 raw_url")
        return MediaUrlResult(upload=response, raw_url=raw_url, ttl=_coerce_ttl(response.get("ttl")))

    async def upload_media_image(
        self,
        *,
        data: Optional[bytes] = None,
        local_path: Optional[Union[str, Path]] = None,
        file_name: Optional[str] = None,
        content_type: Optional[str] = None,
        alt: Optional[str] = None,
        timeout: float = 300,
        quota_policy: Optional[MediaImageQuotaPolicy] = None,
        capacity_policy: Optional[MediaImageCapacityPolicy] = None,
    ) -> MediaImageUploadResult:
        """上传素材图片并返回 ``qqbot-media://`` 引用。"""

        uploader = self.get_media_image_uploader()
        return await uploader.upload(
            data=data,
            local_path=local_path,
            file_name=file_name,
            content_type=content_type,
            alt=alt,
            timeout=timeout,
            quota_policy=quota_policy,
            capacity_policy=capacity_policy,
        )

    def schedule_media_image_sync(self) -> None:
        if self.api is None:
            return
        try:
            self.get_media_image_registry().schedule_sync()
        except RuntimeError:
            # 无运行中的事件循环时不阻塞登录流程，首次上传前再按需同步。
            self._logger.debug("[botpy] 素材图片列表未能立即同步，将在首次使用时按需同步")

    async def sync_media_images(self) -> Optional[int]:
        registry = self.get_media_image_registry()
        if self._media_image_uploader is not None and self._media_image_uploader.registry is not registry:
            self._media_image_uploader.registry = registry
        return await registry.sync()

    async def list_media_images(self, *, cursor: Optional[str] = None) -> Mapping[str, Any]:
        return await self.api.get_media_images(cursor=cursor)

    async def delete_media_image(self, image_id: str) -> Any:
        if not isinstance(image_id, str) or not image_id:
            raise ValueError("image_id 必须为非空字符串")
        return await self.get_media_image_registry().delete(image_id)

    async def aclose(self) -> None:
        if self._media_image_registry is not None:
            await self._media_image_registry.aclose()
        if self.upload_cache is not None:
            self.upload_cache.clear()


__all__ = ("MediaService",)
