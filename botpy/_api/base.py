# -*- coding: utf-8 -*-
import asyncio
from io import BufferedReader
import os
from typing import Any, Awaitable, BinaryIO, Callable, Mapping, Optional, Union

from ..http import BotHttp, Route
from ..types.inline import normalize_keyboard


def _read_file_image_sync(file_image: Union[BinaryIO, str, os.PathLike[str]]) -> bytes:
    if isinstance(file_image, (str, os.PathLike)):
        with open(file_image, "rb") as img:
            return img.read()
    return file_image.read()


async def read_file_image(
    file_image: Union[bytes, bytearray, BinaryIO, str, os.PathLike[str], None],
) -> Optional[bytes]:
    """在工作线程中读取本机图片路径或二进制流对象，避免阻塞事件循环。"""

    if file_image is None:
        return None
    if isinstance(file_image, bytes):
        return file_image
    if isinstance(file_image, bytearray):
        return bytes(file_image)
    if isinstance(file_image, (str, os.PathLike, BufferedReader)) or hasattr(file_image, "read"):
        return await asyncio.to_thread(_read_file_image_sync, file_image)
    return file_image


class _BaseAPI:
    def __init__(
        self,
        http: BotHttp,
        message_guard: Optional[Callable[[], Awaitable[None]]] = None,
    ):
        """初始化机器人 API 客户端。

        :param http: 用于发送请求的 HTTP 客户端。
        :param message_guard: 可选的发送前异步检查回调，用于在发送消息前确认 Gateway 状态。
        """

        self._http = http
        self._message_guard = message_guard

    async def _wait_until_message_send_ready(self) -> None:
        if self._message_guard is not None:
            await self._message_guard()

    async def _request_message(self, route: Route, **kwargs: Any) -> Any:
        # 首次发送及每次 HTTP 重试前均执行 Gateway 发送前检查。
        await self._wait_until_message_send_ready()
        request_json = kwargs.get("json")
        if isinstance(request_json, Mapping) and isinstance(request_json.get("keyboard"), Mapping):
            request_json = dict(request_json)
            request_json["keyboard"] = normalize_keyboard(request_json["keyboard"])
            kwargs["json"] = request_json
        if self._message_guard is not None:
            kwargs["before_attempt"] = self._message_guard
        return await self._http.request(route, **kwargs)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json: Any = None,
        retry_unsafe: bool = False,
        timeout: Optional[float] = None,
        priority: Optional[int] = None,
    ) -> Any:
        """调用任意 QQ 开放平台 REST API 接口。

        :param method: HTTP 方法名。
        :param path: 以 ``/`` 开头的接口路径。
        :param params: 可选查询参数。
        :param json: 可选 JSON 请求体。
        :param retry_unsafe: 是否允许对非幂等请求执行安全重试。
        :param timeout: 可选单次请求超时时间（秒）。
        :param priority: 可选排队优先级（``RequestPriority``），省略时由频率限制器按请求语义自动判定。
        :return: 平台返回的解析结果。
        """

        if not isinstance(path, str) or not path.startswith("/"):
            raise ValueError("path 必须以 '/' 开头")
        route = Route(method.upper(), path)
        return await self._http.request(
            route,
            params=params,
            json=json,
            retry_unsafe=retry_unsafe,
            timeout=timeout,
            priority=priority,
        )

    async def get(self, path: str, *, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> Any:
        return await self.request("GET", path, params=params, **kwargs)

    async def post(self, path: str, json: Any = None, **kwargs: Any) -> Any:
        return await self.request("POST", path, json=json, **kwargs)

    async def put(self, path: str, json: Any = None, **kwargs: Any) -> Any:
        return await self.request("PUT", path, json=json, **kwargs)

    async def patch(self, path: str, json: Any = None, **kwargs: Any) -> Any:
        return await self.request("PATCH", path, json=json, **kwargs)

    async def delete(self, path: str, **kwargs: Any) -> Any:
        return await self.request("DELETE", path, **kwargs)

    async def get_token(self, force_refresh: bool = False) -> str:
        """返回当前有效的 Access Token，供高级集成使用。

        :param force_refresh: 为 ``True`` 时强制刷新令牌。
        :return: Access Token 字符串。
        """

        return await self._http.get_access_token(force_refresh=force_refresh)

    async def get_ws_url(self):
        """获取机器人的 WebSocket Gateway 地址与分片信息。

        :return: 包含 ``url`` 字段的响应字典数据。
        """

        route = Route("GET", "/gateway/bot")
        return await self._http.request(route)
