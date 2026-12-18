# -*- coding: utf-8 -*-
from typing import Any, Awaitable, Callable, ClassVar, Dict, Optional
from urllib.parse import quote

import httpx

from ._internal.logging import get_logger
from .errors import map_http_error
from .protocol.constants import DEFAULT_API_BASE_URL, DEFAULT_SANDBOX_API_BASE_URL
from .protocol.errors import ApiError
from .protocol.http import DEFAULT_RETRY_JITTER, ApiClient, _close_session, _safe_url
from .protocol.proxy import ProxyConfig, describe_proxy, normalize_proxy
from .protocol.ratelimit import RateLimiter, build_limiter
from .robot import Token
from .types import robot

_log = get_logger("botpy")


def _attach_shared_client(token: Any, http_client: httpx.AsyncClient) -> None:
    attach = getattr(token, "attach_http_client", None)
    if callable(attach):
        attach(http_client)
        return
    manager = getattr(token, "_manager", None)
    attach_shared = getattr(manager, "attach_shared_session", None)
    if callable(attach_shared):
        attach_shared(http_client)


class Route:
    DOMAIN: ClassVar[str] = "api.bot.qq.com"
    # 保留该常量名称以兼容外部调用方。
    SANDBOX_DOMAIN: ClassVar[str] = DOMAIN
    SCHEME: ClassVar[str] = "https"

    def __init__(self, method: str, path: str, is_sandbox: bool = False, **parameters: Any) -> None:
        if not isinstance(method, str) or not method or not method.isascii() or not method.isalpha():
            raise ValueError("HTTP 请求方法必须仅包含 ASCII 字母")
        if not isinstance(path, str) or not path.startswith("/"):
            raise ValueError("路由路径必须以 '/' 开头")
        if any(ord(character) < 32 or ord(character) == 127 for character in path):
            raise ValueError("路由路径不得包含控制字符")
        self.method: str = method.upper()
        self.path: str = path
        self.is_sandbox = is_sandbox
        self.parameters = parameters
        self._base_url: Optional[str] = None

    def bind_base_url(self, base_url: str) -> None:
        """绑定已配置的 API 基础地址，用于诊断日志与 ``url`` 属性计算。"""

        self._base_url = base_url.rstrip("/")

    @property
    def formatted_path(self) -> str:
        """返回对路径参数执行百分号编码后的路由路径。"""

        encoded = {key: quote(str(value), safe="") for key, value in self.parameters.items()}
        return self.path.format_map(encoded)

    @property
    def url(self) -> str:
        if self._base_url is not None:
            base_url = self._base_url
        elif self.is_sandbox:
            base_url = DEFAULT_SANDBOX_API_BASE_URL
        else:
            base_url = DEFAULT_API_BASE_URL
        return f"{base_url}{self.formatted_path}"


class BotHttp:
    """底层 REST 客户端，负责连接池管理、请求转发、异常映射与出站频率限制。"""

    def __init__(
        self,
        timeout: float,
        is_sandbox: bool = False,
        app_id: Optional[str] = None,
        secret: Optional[str] = None,
        base_url: Optional[str] = None,
        token_base_url: str = DEFAULT_API_BASE_URL,
        user_agent: str = "qq-botpy",
        ssl: Any = None,
        proxy: Optional[ProxyConfig] = None,
        rate_limit: Any = None,
        retry_jitter: float = DEFAULT_RETRY_JITTER,
        http_client: Optional[httpx.AsyncClient] = None,
    ):
        self.timeout = timeout
        self.is_sandbox = is_sandbox
        domain = Route.SANDBOX_DOMAIN if is_sandbox else Route.DOMAIN
        self.base_url = (base_url or f"{Route.SCHEME}://{domain}").rstrip("/")
        self.token_base_url = token_base_url.rstrip("/")
        self.user_agent = user_agent
        self.ssl = ssl
        self.proxy = normalize_proxy(proxy)
        self.retry_jitter = retry_jitter
        # 传入 `None` 时沿用默认频率限制规则。
        self.rate_limiter: Optional[RateLimiter] = build_limiter(rate_limit)

        self._shared_http_client: Optional[httpx.AsyncClient] = http_client
        self._owns_shared_http_client = False
        self._token: Optional[Token] = (
            None
            if not app_id
            else Token(
                app_id=app_id,
                secret=secret,
                base_url=self.token_base_url,
                user_agent=self.user_agent,
                ssl=self.ssl,
                proxy=self.proxy,
            )
        )
        if self._token is not None and self._shared_http_client is not None:
            _attach_shared_client(self._token, self._shared_http_client)
        self._client: Optional[ApiClient] = None
        self._closed = False

    @property
    def http_client(self) -> Optional[httpx.AsyncClient]:
        """返回当前关联或创建的共享 ``httpx.AsyncClient`` 实例。"""

        return self._shared_http_client

    def ensure_http_client(self) -> httpx.AsyncClient:
        """按需返回供 ``TokenManager`` 与 ``ApiClient`` 共享的 ``httpx.AsyncClient``。

        :return: 共享的异步 HTTP 客户端实例。
        :raises RuntimeError: 客户端已关闭时抛出。
        """

        if self._closed:
            raise RuntimeError("[botpy] HTTP 客户端已关闭")
        if self._shared_http_client is None or (
            self._owns_shared_http_client and self._shared_http_client.is_closed
        ):
            self._shared_http_client = httpx.AsyncClient(
                verify=self.ssl if self.ssl is not None else True,
                proxy=self.proxy,
            )
            self._owns_shared_http_client = True
        return self._shared_http_client

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._client:
            await self._client.close()
        if self._token:
            await self._token.close()
        if (
            self._owns_shared_http_client
            and self._shared_http_client is not None
            and not self._shared_http_client.is_closed
        ):
            await _close_session(self._shared_http_client)
        if self._owns_shared_http_client:
            self._shared_http_client = None
        self._client = None

    async def check_session(self) -> None:
        """校验客户端与令牌状态，并按需初始化内部 :class:`ApiClient` 与共享连接池。"""

        if self._closed:
            raise RuntimeError("[botpy] HTTP 客户端已关闭")
        if self._token is None:
            raise RuntimeError("[botpy] token 尚未初始化")

        if self._client is None:
            shared_client = self.ensure_http_client()
            _attach_shared_client(self._token, shared_client)
            if self.proxy is not None:
                _log.debug("[botpy] REST 请求通过代理发送：%s", describe_proxy(self.proxy))
            self._client = ApiClient(
                self._token,
                base_url=self.base_url,
                timeout=self.timeout,
                max_retries=2,
                retry_jitter=self.retry_jitter,
                user_agent=self.user_agent,
                http_client=shared_client,
                ssl=self.ssl,
                proxy=self.proxy,
                rate_limiter=self.rate_limiter,
                logger=_log,
            )

    async def request(self, route: Route, retry_time: int = 0, **kwargs: Any):
        if retry_time > 2:
            raise RuntimeError("[botpy] 请求重试次数超过限制")
        if "json" in kwargs:
            json_ = kwargs["json"]
            json__get = json_.get("file_image")
            if json__get and isinstance(json__get, bytes):
                form_fields = {}
                for key, value in kwargs.pop("json").items():
                    if not value:
                        continue
                    if isinstance(value, dict):
                        if key == "message_reference":
                            _log.error(
                                "[botpy] 接口参数冲突，请求地址：%s，"
                                "原因：file_image 与 message_reference 不能同时传入，已按优先级移除 message_reference",
                                _safe_url(route.url),
                            )
                        continue
                    # httpx 的 multipart 编码器仅接受文本或字节串，将标量字段转为字符串以兼容数值标志位。
                    form_fields[key] = (None, value if isinstance(value, (str, bytes, bytearray)) else str(value))
                form_fields["file_image"] = (None, json__get)
                kwargs["files"] = form_fields

        await self.check_session()
        route.is_sandbox = self.is_sandbox
        route.bind_base_url(self.base_url)
        _log.debug("[botpy] 请求方式：%s，请求 URL：%s", route.method, _safe_url(route.url))

        json_body = kwargs.pop("json", None)
        data = kwargs.pop("data", None)
        files = kwargs.pop("files", None)
        params = kwargs.pop("params", None)
        timeout = kwargs.pop("timeout", None)
        retry_unsafe = kwargs.pop("retry_unsafe", False)
        retry_ambiguous = kwargs.pop("retry_ambiguous", False)
        before_attempt: Optional[Callable[[], Awaitable[None]]] = kwargs.pop("before_attempt", None)
        priority: Optional[int] = kwargs.pop("priority", None)
        if kwargs:
            raise TypeError("不支持的 HTTP 请求参数：%s" % ", ".join(sorted(kwargs)))

        try:
            return await self._client.request(
                route.method,
                route.formatted_path,
                params=params,
                json_body=json_body,
                data=data,
                files=files,
                retries=2 - retry_time,
                retry_unsafe=retry_unsafe,
                retry_ambiguous=retry_ambiguous,
                timeout=timeout,
                before_attempt=before_attempt,
                route_template=route.path,
                priority=priority,
            )
        except ApiError as error:
            mapped = map_http_error(error)
            if mapped is error:
                raise
            raise mapped from error

    async def request_url(
        self,
        method: str,
        url: str,
        *,
        data: Any = None,
        headers: Optional[Dict[str, str]] = None,
        auth: bool = False,
        retries: int = 2,
        timeout: Optional[float] = None,
    ):
        """请求完整 URL，主要用于无机器人鉴权的媒体预签名地址。"""

        await self.check_session()
        try:
            return await self._client.request(
                method,
                url,
                data=data,
                headers=headers,
                auth=auth,
                retries=retries,
                retry_unsafe=False,
                timeout=timeout,
            )
        except ApiError as error:
            mapped = map_http_error(error)
            if mapped is error:
                raise
            raise mapped from error

    async def get_access_token(self, force_refresh: bool = False) -> str:
        if self._closed:
            raise RuntimeError("[botpy] HTTP 客户端已关闭")
        if self._token is None:
            raise RuntimeError("[botpy] token 尚未初始化")
        _attach_shared_client(self._token, self.ensure_http_client())
        return await self._token.get_access_token(force_refresh=force_refresh)

    async def login(self, token: Token) -> robot.Robot:
        """登录并保存访问令牌与会话状态。"""

        if self._closed:
            raise RuntimeError("[botpy] HTTP 客户端已关闭")

        previous_token = self._token
        if self._client and self._client.token_provider is not token:
            await self._client.close()
            self._client = None
        if previous_token and previous_token is not token:
            await previous_token.close()
        self._token = token
        await self.check_session()
        token.start_background_refresh()

        return await self.request(Route("GET", "/users/@me"))
