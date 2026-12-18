# -*- coding: utf-8 -*-
"""素材图片上传与本机镜像管理。

上传用于 Markdown 消息的素材图片需要完成 3 个步骤：

1. 调用 ``POST /v2/media-images/prepare`` 申请上传并获取预签名 URL。
2. 通过 HTTP ``PUT`` 将图片二进制数据上传至预签名 URL。
3. 调用 ``POST /v2/media-images/complete`` 完成上传并获取 ``image_id`` 与引用链接。

单个机器人默认最多保存 100 张有效图片，超出上限时平台返回错误代码 ``40035007``。
该模块维护本机列表镜像 :class:`MediaImageRegistry`，启动时同步一次，
并在每次上传成功后派发后台任务按 :class:`MediaImageCapacityPolicy` 检查容量水位。
"""

import asyncio
import hashlib
import math
from collections import deque
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Deque, List, Mapping, Optional, Protocol, Sequence, Set, Tuple, Union

from .._internal.errors import extract_exception_error_code
from .._internal.logging import get_logger
from ..types.media_image import (
    MEDIA_IMAGE_EXTENSIONS,
    MEDIA_IMAGE_MAX_COUNT,
    MEDIA_IMAGE_MAX_SIZE,
    MEDIA_IMAGE_NOT_FOUND_CODE,
    MEDIA_IMAGE_QUOTA_EXCEEDED_CODE,
)
from .errors import MediaImageQuotaExceededError
from .image import ImageSize, format_qqbot_markdown_image, parse_image_size


class MediaImageUploadApi(Protocol):
    """``MediaImageUploader`` 需要的最小 API 集合，便于测试替换。"""

    async def post_media_image_prepare(self, **payload: Any) -> Mapping[str, Any]: ...

    async def put_media_image(self, presigned_url: str, data: bytes, **kwargs: Any) -> Any: ...

    async def post_media_image_complete(self, **payload: Any) -> Mapping[str, Any]: ...

    async def get_media_images(self, **kwargs: Any) -> Mapping[str, Any]: ...

    async def delete_media_image(self, image_id: str) -> Any: ...


@dataclass(frozen=True)
class MediaImageQuotaPolicy:
    """素材图片数量超过上限时的自动释放策略。

    ``delete_per_round`` 为 ``None`` 时按整页删除最旧图片，传入正整数时每轮仅删除指定张数。
    ``protect`` 中的 ``image_id`` 始终受到保护，不会被自动删除。
    """

    enabled: bool = True
    max_rounds: int = 3
    delete_per_round: Optional[int] = None
    protect: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise TypeError("配额策略的 enabled 必须为布尔值")
        if isinstance(self.max_rounds, bool) or not isinstance(self.max_rounds, int) or self.max_rounds < 1:
            raise ValueError("配额策略的 max_rounds 必须为正整数")
        if self.delete_per_round is not None:
            if (
                isinstance(self.delete_per_round, bool)
                or not isinstance(self.delete_per_round, int)
                or self.delete_per_round < 1
            ):
                raise ValueError("配额策略的 delete_per_round 必须为正整数或 None")
        protect = self.protect
        if isinstance(protect, str) or not isinstance(protect, Sequence):
            raise TypeError("配额策略的 protect 必须为图片 ID 序列")
        if any(not isinstance(item, str) or not item for item in protect):
            raise ValueError("配额策略的 protect 必须包含非空字符串")
        object.__setattr__(self, "protect", tuple(protect))


@dataclass(frozen=True)
class MediaImageCapacityPolicy:
    """上传完成后的容量水位检查策略。

    每次上传成功后会派发后台任务检查本机镜像中的有效图片数量，
    达到 ``high_watermark``（默认 80%）时删除队尾最旧的图片。
    ``protect`` 中的 ``image_id`` 与刚上传的图片会自动排除在删除范围之外。
    """

    enabled: bool = True
    high_watermark: float = 0.8
    max_count: int = MEDIA_IMAGE_MAX_COUNT
    protect: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise TypeError("容量策略的 enabled 必须为布尔值")
        if isinstance(self.high_watermark, bool) or not isinstance(self.high_watermark, (int, float)):
            raise TypeError("容量策略的 high_watermark 必须为数值")
        if not 0 < float(self.high_watermark) <= 1:
            raise ValueError("容量策略的 high_watermark 取值范围为 (0, 1]")
        if isinstance(self.max_count, bool) or not isinstance(self.max_count, int) or self.max_count < 1:
            raise ValueError("容量策略的 max_count 必须为正整数")
        protect = self.protect
        if isinstance(protect, str) or not isinstance(protect, Sequence):
            raise TypeError("容量策略的 protect 必须为图片 ID 序列")
        if any(not isinstance(item, str) or not item for item in protect):
            raise ValueError("容量策略的 protect 必须包含非空字符串")
        object.__setattr__(self, "protect", tuple(protect))

    @property
    def threshold(self) -> int:
        """触发水位检查的图片数量。"""

        return max(1, math.ceil(float(self.high_watermark) * self.max_count))


@dataclass(frozen=True)
class MediaImageQuotaRelease:
    """一次配额释放的结果。"""

    total: Optional[int]
    deleted: Tuple[str, ...]

    @property
    def deleted_count(self) -> int:
        return len(self.deleted)


@dataclass(frozen=True)
class MediaImageUploadResult:
    """一次素材图片上传的结果。"""

    image_id: str
    url: str
    ttl: int
    preview_url: Optional[str]
    upload_id: str
    file_name: str
    content_type: str
    size: int
    markdown: str
    released_images: Tuple[str, ...] = ()
    """上传前为释放配额而自动删除的 ``image_id`` 列表。"""


def guess_media_image_content_type(file_name: str) -> Optional[str]:
    """按文件扩展名返回平台支持的 MIME 类型，不支持时返回 ``None``。"""

    if not isinstance(file_name, str) or not file_name:
        return None
    return MEDIA_IMAGE_EXTENSIONS.get(Path(file_name).suffix.lower())


def format_media_image_markdown(url: str, *, alt: str = "", size: Optional[ImageSize] = None) -> str:
    """生成 Markdown 图片语法，已知宽高时附带 ``#宽px #高px`` 标记。"""

    return format_qqbot_markdown_image(url, size=size, alt=alt, use_default_size=False)


def _hash_media_image(data: bytes) -> Tuple[str, str]:
    return hashlib.md5(data).hexdigest(), hashlib.sha1(data).hexdigest()


def _read_local_image(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError("local_path 必须指向常规文件且不得为符号链接")
    return path.read_bytes()


class MediaImageRegistry:
    """本机维护的素材图片列表镜像。

    平台接口 ``GET /v2/media-images`` 按上传时间降序返回结果，首页最新、末页最旧。
    镜像保持相同顺序（``entries[0]`` 最新、``entries[-1]`` 最旧），上传成功后插入队首，
    释放配额时从队尾弹出。

    所有写入与删除操作共用 :attr:`_delete_lock` 互斥锁，确保并发后台任务按顺序更新镜像，
    避免多个任务同时修改同一张图片记录。
    """

    def __init__(self, api: MediaImageUploadApi, *, logger: Any = None) -> None:
        self.api = api
        self.logger = logger or get_logger("botpy.protocol.media_image")
        self._entries: List[str] = []
        self._total: Optional[int] = None
        self._last_page_size = 1
        self._loaded = False
        self._sync_lock = asyncio.Lock()
        self._delete_lock = asyncio.Lock()
        self._tasks: Set[asyncio.Task] = set()
        self._recent: Deque[str] = deque(maxlen=1024)
        # 已确认删除的 image_id。由于远端列表为最终一致，合并快照时过滤这些 ID，避免已删除图片重新出现。
        self._deleted_ids: Deque[str] = deque(maxlen=4096)
        self._closed = False

    @property
    def loaded(self) -> bool:
        """是否已与远端完成过同步。"""

        return self._loaded

    @property
    def total(self) -> Optional[int]:
        """本机镜像记录的有效图片总数，未同步时为 ``None``。"""

        return self._total

    @property
    def page_size(self) -> int:
        """最近一次同步时最后一页的条目数量，用于整页释放。"""

        return self._last_page_size

    @property
    def entries(self) -> Tuple[str, ...]:
        """当前镜像中的 ``image_id``，按上传时间降序排列。"""

        return tuple(self._entries)

    async def sync(self) -> Optional[int]:
        """全量同步远端素材图片列表，返回同步后的有效图片总数。

        分页查询期间不持有删除锁，写入快照时与删除操作共用同一互斥锁，
        并依据 ``_deleted_ids`` 过滤快照中尚未生效的已删除图片。
        """

        async with self._sync_lock:
            remote_ids, remote_total, last_page_size = await self._fetch_remote()
            async with self._delete_lock:
                self._apply_snapshot(remote_ids, remote_total, last_page_size)
                return self._total

    async def _fetch_remote(self) -> Tuple[List[str], Optional[int], int]:
        cursor: Optional[str] = None
        seen: Set[str] = set()
        ids: List[str] = []
        total: Optional[int] = None
        last_page_size = 0
        while True:
            page = await self.api.get_media_images(cursor=cursor)
            if not isinstance(page, Mapping):
                break
            page_ids = _page_image_ids(page)
            ids.extend(page_ids)
            last_page_size = len(page_ids)
            value = page.get("total")
            if isinstance(value, int) and not isinstance(value, bool):
                total = value
            next_cursor = page.get("next_cursor")
            if not isinstance(next_cursor, str) or not next_cursor or next_cursor in seen:
                break
            seen.add(next_cursor)
            cursor = next_cursor
        return list(dict.fromkeys(ids)), total, max(last_page_size, 1)

    def _apply_snapshot(self, remote_ids: List[str], remote_total: Optional[int], last_page_size: int) -> None:
        # 调用方必须先持有 `_delete_lock`，再将远端快照合并至本机镜像。
        deleted = set(self._deleted_ids)
        stale = [image_id for image_id in remote_ids if image_id in deleted]
        if stale:
            remote_ids = [image_id for image_id in remote_ids if image_id not in deleted]
        # `_recent` 按上传时间先后排列，仅将远端快照中尚未出现的记录插入队首。
        # 已在远端列表出现的记录随之移出 `_recent`，避免后续被其他操作删除后重新插回镜像。
        pending = [image_id for image_id in self._recent if image_id not in remote_ids and image_id not in deleted]
        merged = list(dict.fromkeys(list(reversed(pending)) + remote_ids))
        self._entries = merged
        if remote_total is not None:
            self._total = max(0, remote_total - len(stale)) + len(pending)
        else:
            self._total = len(merged)
        self._recent = deque(
            (image_id for image_id in self._recent if image_id not in remote_ids),
            maxlen=self._recent.maxlen,
        )
        self._last_page_size = max(last_page_size, 1)
        self._loaded = True

    async def ensure_loaded(self) -> Optional[int]:
        """首次使用时按需同步一次，已同步过则直接返回本机记录的总数。"""

        if self._loaded:
            return self._total
        return await self.sync()

    async def record_upload(self, image_id: str) -> None:
        """在镜像互斥锁保护下将新上传成功的图片记录插入队首。"""

        if not isinstance(image_id, str) or not image_id:
            return
        async with self._delete_lock:
            self._recent.append(image_id)
            if image_id in self._entries:
                return
            self._entries.insert(0, image_id)
            if self._loaded:
                self._total = (self._total or 0) + 1

    def forget(self, image_id: str) -> None:
        """从本机镜像中移除已删除的图片。"""

        if image_id in self._entries:
            self._entries.remove(image_id)
            if self._loaded and self._total is not None:
                self._total = max(0, self._total - 1)
        if image_id in self._recent:
            self._recent.remove(image_id)

    async def delete(self, image_id: str) -> Any:
        """删除指定图片并同步更新本机镜像。

        与容量水位触发的删除及上传记录共用同一互斥锁，并在失败回滚时按相邻元素重新定位。
        """

        async with self._delete_lock:
            # 镜像尚未同步时仅删除远端记录，避免在本机构造不完整条目。
            existed = False
            next_entry: Optional[str] = None
            if image_id in self._entries:
                index = self._entries.index(image_id)
                next_entry = self._entries[index + 1] if index + 1 < len(self._entries) else None
                del self._entries[index]
                self._decrement_locked()
                existed = True
            try:
                result = await self.api.delete_media_image(image_id)
            except Exception as exc:
                if extract_exception_error_code(exc) == MEDIA_IMAGE_NOT_FOUND_CODE:
                    # 远端已不存在该图片，保持本机移除状态即可。
                    self._remember_deleted(image_id)
                    return None
                if existed and image_id not in self._entries:
                    if next_entry is not None and next_entry in self._entries:
                        self._entries.insert(self._entries.index(next_entry), image_id)
                    else:
                        self._entries.append(image_id)
                    self._increment_locked()
                raise
            self._remember_deleted(image_id)
            return result

    async def release_oldest(self, *, count: int = 1, protect: Collection[str] = ()) -> Tuple[str, ...]:
        """从队尾依次删除 ``count`` 张最旧图片，返回实际删除的 ``image_id``。"""

        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError("count 必须为正整数")
        if not self._loaded:
            await self.ensure_loaded()
        deleted: List[str] = []
        async with self._delete_lock:
            for _ in range(count):
                image_id = self._pop_oldest_locked(protect)
                if image_id is None:
                    break
                if await self._delete_locked(image_id):
                    deleted.append(image_id)
        return tuple(deleted)

    async def check_capacity(
        self,
        policy: MediaImageCapacityPolicy,
        *,
        protect: Collection[str] = (),
    ) -> Optional[str]:
        """检查容量水位，达到阈值时删除队尾 1 张图片并返回其 ``image_id``。"""

        if not policy.enabled or self._closed:
            return None
        if not self._loaded:
            await self.ensure_loaded()
        async with self._delete_lock:
            current = self._total if self._total is not None else len(self._entries)
            if current < policy.threshold:
                return None
            protected = tuple(policy.protect) + tuple(protect)
            while True:
                image_id = self._pop_oldest_locked(protected)
                if image_id is None:
                    return None
                if await self._delete_locked(image_id):
                    break
            self.logger.info(
                "[botpy] 素材图片达到容量水位 %s/%s，已删除最旧图片：%s",
                current,
                policy.max_count,
                image_id,
            )
            return image_id

    def schedule_capacity_check(
        self,
        policy: MediaImageCapacityPolicy,
        *,
        protect: Collection[str] = (),
    ) -> Optional["asyncio.Task[None]"]:
        """派发后台任务检查容量水位，任务异常仅记录日志而不影响上传结果。"""

        if not policy.enabled or self._closed:
            return None
        task = asyncio.create_task(self._run_capacity_check(policy, protect=tuple(protect)))
        self._track(task)
        return task

    def schedule_sync(self) -> Optional["asyncio.Task[None]"]:
        """派发后台任务全量同步一次远端列表。"""

        if self._closed:
            return None
        task = asyncio.create_task(self._run_sync())
        self._track(task)
        return task

    async def aclose(self) -> None:
        """取消仍在运行的后台任务。"""

        self._closed = True
        pending = [task for task in self._tasks if not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._tasks.clear()

    async def _run_capacity_check(
        self,
        policy: MediaImageCapacityPolicy,
        *,
        protect: Tuple[str, ...],
    ) -> None:
        try:
            await self.check_capacity(policy, protect=protect)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # 后台任务内部拦截异常，防止未捕获异常扩散至事件循环。
            self.logger.warning("[botpy] 素材图片容量检查失败：%s", exc)

    async def _run_sync(self) -> None:
        try:
            await self.sync()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.logger.warning("[botpy] 素材图片列表同步失败：%s", exc)

    def _track(self, task: "asyncio.Task[None]") -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _pop_oldest_locked(self, protect: Collection[str]) -> Optional[str]:
        protected = set(protect)
        for index in range(len(self._entries) - 1, -1, -1):
            image_id = self._entries[index]
            if image_id in protected:
                continue
            del self._entries[index]
            return image_id
        return None

    async def _delete_locked(self, image_id: str) -> bool:
        try:
            await self.api.delete_media_image(image_id)
        except Exception as exc:
            if extract_exception_error_code(exc) == MEDIA_IMAGE_NOT_FOUND_CODE:
                self._remember_deleted(image_id)
                self._decrement_locked()
                return False
            if image_id not in self._entries:
                self._entries.append(image_id)
            raise
        self._remember_deleted(image_id)
        self._decrement_locked()
        return True

    def _remember_deleted(self, image_id: str) -> None:
        if image_id not in self._deleted_ids:
            self._deleted_ids.append(image_id)

    def _decrement_locked(self) -> None:
        if self._total is not None:
            self._total = max(0, self._total - 1)

    def _increment_locked(self) -> None:
        if self._total is not None:
            self._total += 1


class MediaImageUploader:
    """执行素材图片的 prepare、PUT 与 complete 3 步上传流程。

    图片数量达到上限（错误代码 ``40035007``）时，按 :class:`MediaImageQuotaPolicy`
    从本机镜像队尾删除最旧图片后重新申请上传，删除记录通过
    :attr:`MediaImageUploadResult.released_images` 返回。每次上传成功后还会按
    :class:`MediaImageCapacityPolicy` 派发后台任务检查容量水位。
    """

    def __init__(
        self,
        api: MediaImageUploadApi,
        *,
        logger: Any = None,
        quota_policy: Optional[MediaImageQuotaPolicy] = None,
        capacity_policy: Optional[MediaImageCapacityPolicy] = None,
        registry: Optional[MediaImageRegistry] = None,
    ) -> None:
        self.api = api
        self.logger = logger or get_logger("botpy.protocol.media_image")
        self.quota_policy = quota_policy or MediaImageQuotaPolicy()
        self.capacity_policy = capacity_policy or MediaImageCapacityPolicy()
        self.registry = registry or MediaImageRegistry(api, logger=self.logger)

    async def upload(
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
        """上传 1 张图片并返回引用链接。

        ``data`` 与 ``local_path`` 必须恰好提供一项。省略 ``content_type`` 时按扩展名推断。
        省略 ``alt`` 时使用不包含扩展名的文件名。省略 ``quota_policy`` 或 ``capacity_policy``
        时使用实例默认策略。
        """

        if (data is None) == (local_path is None):
            raise ValueError("必须在 data 和 local_path 中恰好提供一项")
        if file_name is not None and not isinstance(file_name, str):
            raise TypeError("file_name 必须为字符串")
        if content_type is not None and not isinstance(content_type, str):
            raise TypeError("content_type 必须为字符串")
        if alt is not None and not isinstance(alt, str):
            raise TypeError("alt 必须为字符串")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout 必须大于 0")
        if quota_policy is not None and not isinstance(quota_policy, MediaImageQuotaPolicy):
            raise TypeError("quota_policy 必须为 MediaImageQuotaPolicy 实例")
        if capacity_policy is not None and not isinstance(capacity_policy, MediaImageCapacityPolicy):
            raise TypeError("capacity_policy 必须为 MediaImageCapacityPolicy 实例")
        policy = quota_policy or self.quota_policy
        capacity = capacity_policy or self.capacity_policy

        if data is not None:
            if not isinstance(data, bytes):
                raise TypeError("data 必须为 bytes")
            payload = data
            display_name = file_name or "image.png"
        else:
            path = Path(local_path)
            payload = await asyncio.to_thread(_read_local_image, path)
            display_name = file_name or path.name

        if not payload:
            raise ValueError("图片数据不能为空")
        file_size = len(payload)
        if file_size > MEDIA_IMAGE_MAX_SIZE:
            raise ValueError(f"图片大小 {file_size} 字节超过上限 {MEDIA_IMAGE_MAX_SIZE} 字节")

        expected_type = guess_media_image_content_type(display_name)
        if expected_type is None:
            raise ValueError("file_name 必须以 .png、.jpg、.jpeg、.gif 或 .webp 结尾")
        if content_type is not None and content_type != expected_type:
            raise ValueError("content_type 与 file_name 扩展名不匹配")
        content_type = content_type or expected_type

        md5, sha1 = await asyncio.to_thread(_hash_media_image, payload)
        released: List[str] = []
        rounds = 0

        prepared, released, rounds = await self._call_with_quota_release(
            lambda: self.api.post_media_image_prepare(
                file_name=display_name,
                file_size=file_size,
                content_type=content_type,
                md5=md5,
                sha1=sha1,
            ),
            policy=policy,
            released=released,
            rounds=rounds,
        )
        upload_id = prepared.get("upload_id")
        presigned_url = prepared.get("presigned_url")
        if not upload_id or not presigned_url:
            raise RuntimeError("prepare 响应缺少 upload_id 或 presigned_url")

        await self.api.put_media_image(
            presigned_url,
            payload,
            content_type=content_type,
            timeout=timeout,
        )

        completed, released, _ = await self._call_with_quota_release(
            lambda: self.api.post_media_image_complete(upload_id=upload_id, md5=md5),
            policy=policy,
            released=released,
            rounds=rounds,
        )
        image_url = completed.get("url")
        if not image_url:
            raise RuntimeError("complete 响应缺少 url")

        size = parse_image_size(payload)
        markdown = format_media_image_markdown(
            image_url,
            alt=alt if alt is not None else Path(display_name).stem,
            size=size,
        )
        result = MediaImageUploadResult(
            image_id=str(completed.get("image_id") or ""),
            url=image_url,
            ttl=int(completed.get("ttl") or 0),
            preview_url=completed.get("preview_url"),
            upload_id=str(upload_id),
            file_name=display_name,
            content_type=content_type,
            size=file_size,
            markdown=markdown,
            released_images=tuple(released),
        )
        if result.image_id:
            await self.registry.record_upload(result.image_id)
            self.registry.schedule_capacity_check(capacity, protect=(result.image_id,))
        return result

    async def _call_with_quota_release(
        self,
        call: Callable[[], Awaitable[Mapping[str, Any]]],
        *,
        policy: MediaImageQuotaPolicy,
        released: List[str],
        rounds: int,
    ) -> Tuple[Mapping[str, Any], List[str], int]:
        while True:
            try:
                return await call(), released, rounds
            except Exception as exc:
                if extract_exception_error_code(exc) != MEDIA_IMAGE_QUOTA_EXCEEDED_CODE:
                    raise
                if not policy.enabled:
                    raise MediaImageQuotaExceededError(
                        "素材图片配额已用尽，且已停用自动释放",
                        deleted=len(released),
                        max_rounds=policy.max_rounds,
                    ) from exc
                if rounds >= policy.max_rounds:
                    raise MediaImageQuotaExceededError(
                        "释放最旧图片后素材图片配额仍已用尽",
                        deleted=len(released),
                        max_rounds=policy.max_rounds,
                    ) from exc
                rounds += 1
                release = await self.release_quota(policy)
                if not release.deleted:
                    raise MediaImageQuotaExceededError(
                        "素材图片配额已用尽，且无可供释放的历史图片",
                        total=release.total,
                        deleted=len(released),
                        max_rounds=policy.max_rounds,
                    ) from exc
                released.extend(release.deleted)

    async def release_quota(self, policy: Optional[MediaImageQuotaPolicy] = None) -> MediaImageQuotaRelease:
        """从本机镜像队尾删除最旧图片以释放配额。

        ``protect`` 中的图片会自动跳过。``delete_per_round`` 为 ``None`` 时按最近一次
        同步的页大小整页删除。若远端提示图片不存在，则按已删除处理并继续流程。
        """

        policy = policy or self.quota_policy
        if not isinstance(policy, MediaImageQuotaPolicy):
            raise TypeError("policy 必须为 MediaImageQuotaPolicy 实例")

        # 先获取删除前的有效图片总数并在删除后返回，镜像未同步时先执行一次同步。
        total = await self.registry.ensure_loaded()
        if total is None:
            total = self.registry.total
        count = policy.delete_per_round if policy.delete_per_round is not None else self.registry.page_size
        deleted = await self.registry.release_oldest(count=count, protect=policy.protect)
        if deleted:
            self.logger.info("[botpy] 素材图片配额已满，已自动删除最旧的 %s 张图片", len(deleted))
        return MediaImageQuotaRelease(total=total, deleted=deleted)


def _page_image_ids(page: Mapping[str, Any]) -> List[str]:
    images = page.get("images")
    if not isinstance(images, Collection) or isinstance(images, (str, bytes, bytearray)):
        return []
    ids: List[str] = []
    for item in images:
        if not isinstance(item, Mapping):
            continue
        image_id = item.get("image_id")
        if isinstance(image_id, str) and image_id:
            ids.append(image_id)
    return ids
