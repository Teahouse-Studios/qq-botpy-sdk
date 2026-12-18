# -*- coding: utf-8 -*-
from typing import Any, Optional

from ..http import Route
from ..types import media_image, message
from ..types.media_image import MEDIA_IMAGE_MAX_SIZE
from .validation import (
    validate_digest,
    validate_https_url,
    validate_media_image_content_type,
    validate_required_text,
)


class MediaAPIMixin:
    """富媒体上传、大文件分片上传与素材图片管理相关接口。"""

    async def post_upload_prepare(
        self,
        scope: str,
        target_id: str,
        *,
        file_type: int,
        file_name: str,
        file_size: int,
        md5: str,
        sha1: str,
        md5_10m: str,
    ) -> dict:
        """准备单聊或群聊媒体分片上传。"""

        if scope == "c2c":
            route = Route("POST", "/v2/users/{target_id}/upload_prepare", target_id=target_id)
        elif scope == "group":
            route = Route("POST", "/v2/groups/{target_id}/upload_prepare", target_id=target_id)
        else:
            raise ValueError("分片上传仅支持 c2c 与 group 目标")
        payload = {
            "file_type": file_type,
            "file_name": file_name,
            "file_size": file_size,
            "md5": md5,
            "sha1": sha1,
            "md5_10m": md5_10m,
        }
        return await self._http.request(route, json=payload, timeout=120, retry_unsafe=True)

    async def put_upload_part(self, presigned_url: str, data: bytes, *, timeout: float = 300):
        """将单个分片 PUT 到平台返回的 COS 预签名地址。"""

        return await self._http.request_url(
            "PUT",
            presigned_url,
            data=data,
            headers={"Content-Length": str(len(data))},
            auth=False,
            retries=2,
            timeout=timeout,
        )

    async def post_upload_part_finish(
        self,
        scope: str,
        target_id: str,
        *,
        upload_id: str,
        part_index: int,
        block_size: int,
        md5: str,
    ):
        """确认单个媒体分片已经上传完成。

        服务端实际要求 ``part_index`` 从 1 开始递增且 ``block_size`` 为 JSON 整数。
        """

        if scope == "c2c":
            route = Route("POST", "/v2/users/{target_id}/upload_part_finish", target_id=target_id)
        elif scope == "group":
            route = Route("POST", "/v2/groups/{target_id}/upload_part_finish", target_id=target_id)
        else:
            raise ValueError("分片上传仅支持 c2c 与 group 目标")
        payload = {
            "upload_id": upload_id,
            "part_index": int(part_index),
            "block_size": int(block_size),
            "md5": md5,
        }
        return await self._http.request(route, json=payload, timeout=120, retry_unsafe=True)

    async def post_upload_complete(self, scope: str, target_id: str, *, upload_id: str) -> message.Media:
        """合并所有已确认分片并返回可发送的 ``file_info``。"""

        if scope == "c2c":
            route = Route("POST", "/v2/users/{target_id}/files", target_id=target_id)
        elif scope == "group":
            route = Route("POST", "/v2/groups/{target_id}/files", target_id=target_id)
        else:
            raise ValueError("分片上传仅支持 c2c 与 group 目标")
        return await self._http.request(
            route,
            json={"upload_id": upload_id},
            timeout=120,
            retry_unsafe=True,
        )

    async def post_group_file(
        self,
        group_openid: str,
        file_type: int,
        url: str = None,
        srv_send_msg: bool = False,
        file_data: str = None,
        file_name: str = None,
    ) -> message.Media:
        """上传或直接发送群聊富媒体文件。

        :param group_openid: 目标群 OpenID。
        :param file_type: 媒体类型，1 图片（PNG/JPG），2 视频（MP4），3 语音（SILK），4 文件。
        :param url: 媒体资源的公网地址。
        :param srv_send_msg: 为 ``True`` 时由服务端直接发送到目标群，并消耗主动消息配额。
        :param file_data: 媒体资源的 Base64 编码数据。
        :param file_name: 普通文件在目标端显示的文件名。
        :return: 富媒体元数据字典。
        """

        payload = {
            "file_type": file_type,
            "url": url,
            "srv_send_msg": srv_send_msg,
            "file_data": file_data,
            "file_name": file_name,
        }
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/v2/groups/{group_openid}/files", group_openid=group_openid)
        if srv_send_msg:
            return await self._request_message(route, json=payload, timeout=120)
        return await self._http.request(route, json=payload, timeout=120)

    async def post_c2c_file(
        self,
        openid: str,
        file_type: int,
        url: str = None,
        srv_send_msg: bool = False,
        file_data: str = None,
        file_name: str = None,
    ) -> message.Media:
        """上传或直接发送单聊富媒体文件。

        :param openid: 目标用户 OpenID。
        :param file_type: 媒体类型，1 图片（PNG/JPG），2 视频（MP4），3 语音（SILK），4 文件。
        :param url: 媒体资源的公网地址。
        :param srv_send_msg: 为 ``True`` 时由服务端直接发送到目标用户，并消耗主动消息配额。
        :param file_data: 媒体资源的 Base64 编码数据。
        :param file_name: 普通文件在目标端显示的文件名。
        :return: 富媒体元数据字典。
        """

        payload = {
            "file_type": file_type,
            "url": url,
            "srv_send_msg": srv_send_msg,
            "file_data": file_data,
            "file_name": file_name,
        }
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/v2/users/{openid}/files", openid=openid)
        if srv_send_msg:
            return await self._request_message(route, json=payload, timeout=120)
        return await self._http.request(route, json=payload, timeout=120)

    async def post_media_image_prepare(
        self,
        *,
        file_name: str,
        file_size: int,
        content_type: str,
        md5: str,
        sha1: str,
    ) -> media_image.MediaImagePrepareResponse:
        """申请上传单张素材图片并返回预签名上传地址。

        ``file_name`` 的扩展名必须与 ``content_type`` 一致，``md5`` 与 ``sha1``
        为文件内容的十六进制摘要，平台以此记录上传任务。
        """

        validate_required_text(file_name, "file_name")
        if "." not in file_name:
            raise ValueError("file_name 必须包含文件扩展名")
        if isinstance(file_size, bool) or not isinstance(file_size, int) or file_size <= 0:
            raise ValueError("file_size 必须为正整数")
        if file_size > MEDIA_IMAGE_MAX_SIZE:
            raise ValueError(f"file_size 不能超过 {MEDIA_IMAGE_MAX_SIZE} 字节")
        validate_media_image_content_type(content_type)
        validate_digest(md5, "md5", 32)
        validate_digest(sha1, "sha1", 40)

        payload = {
            "file_name": file_name,
            "file_size": file_size,
            "content_type": content_type,
            "md5": md5.lower(),
            "sha1": sha1.lower(),
        }
        route = Route("POST", "/v2/media-images/prepare")
        return await self._http.request(route, json=payload, timeout=120)

    async def put_media_image(
        self,
        presigned_url: str,
        data: bytes,
        *,
        content_type: str,
        timeout: float = 300,
    ):
        """将图片二进制数据 PUT 到 ``prepare`` 返回的预签名地址。

        ``Content-Type`` 必须与 ``prepare`` 阶段声明值完全一致，否则 COS 返回 HTTP 403。
        """

        validate_https_url(presigned_url, "presigned_url")
        if not isinstance(data, bytes):
            raise TypeError("data 必须为 bytes 类型")
        if not data:
            raise ValueError("data 不能为空")
        if len(data) > MEDIA_IMAGE_MAX_SIZE:
            raise ValueError(f"data 长度不能超过 {MEDIA_IMAGE_MAX_SIZE} 字节")
        validate_media_image_content_type(content_type)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout 必须为大于 0 的数值")

        return await self._http.request_url(
            "PUT",
            presigned_url,
            data=data,
            headers={"Content-Type": content_type, "Content-Length": str(len(data))},
            auth=False,
            retries=2,
            timeout=timeout,
        )

    async def post_media_image_complete(
        self,
        *,
        upload_id: str,
        md5: str,
    ) -> media_image.MediaImageCompleteResponse:
        """完成素材图片上传，返回 ``qqbot-media://`` 引用与 ``image_id``。"""

        validate_required_text(upload_id, "upload_id")
        validate_digest(md5, "md5", 32)
        route = Route("POST", "/v2/media-images/complete")
        return await self._http.request(route, json={"upload_id": upload_id, "md5": md5.lower()}, timeout=120)

    async def get_media_images(self, *, cursor: Optional[str] = None) -> media_image.MediaImageListResponse:
        """分页查询当前机器人的有效素材图片，按上传时间降序排列。"""

        if cursor is not None and not isinstance(cursor, str):
            raise TypeError("cursor 必须为字符串或 None")
        route = Route("GET", "/v2/media-images")
        if cursor:
            return await self._http.request(route, params={"cursor": cursor})
        return await self._http.request(route)

    async def delete_media_image(self, image_id: str) -> Any:
        """删除单张素材图片并释放数量配额，``image_id`` 不存在时平台返回 40035008。"""

        validate_required_text(image_id, "image_id")
        route = Route("DELETE", "/v2/media-images/{image_id}/delete", image_id=image_id)
        return await self._http.request(route)
