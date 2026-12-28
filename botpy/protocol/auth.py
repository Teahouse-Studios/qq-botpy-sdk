# -*- coding: utf-8 -*-
import asyncio
import inspect
import json
import logging
import time
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

import httpx

from .._internal.logging import get_logger
from .constants import DEFAULT_API_BASE_URL
from .errors import ApiError, AuthenticationError, TransportError, extract_error_code
from .http import _close_session, _resolve_shared_session, compute_backoff_delay
from .proxy import ProxyConfig, describe_proxy, normalize_proxy


_log = get_logger("botpy.protocol.auth")


class TokenManager:
    """并发安全的 QQ 机器人访问令牌管理器。"""

    def __init__(
        self,
        app_id: str,
        secret: str,
        *,
        base_url: str = DEFAULT_API_BASE_URL,
        timeout: float = 20,
        refresh_margin: float = 60,
        max_retries: int = 2,
        session: Optional[httpx.AsyncClient] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        logger: Optional[logging.Logger] = None,
        user_agent: str = "qq-botpy",
        ssl: Any = None,
        proxy: Optional[ProxyConfig] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not app_id:
            raise ValueError("必须提供 app_id")
        if not secret:
            raise ValueError("必须提供 secret")
        if not callable(clock):
            raise TypeError("clock 必须为可调用对象")

        self.app_id = app_id.strip()
        self.secret = secret
        self.base_url = base_url.rstrip("/")
        parsed_base_url = urlsplit(self.base_url)
        if (
            parsed_base_url.scheme.lower() not in {"http", "https"}
            or not parsed_base_url.netloc
            or parsed_base_url.username is not None
            or parsed_base_url.password is not None
        ):
            raise ValueError("base_url 必须为不包含用户信息的 HTTP 或 HTTPS URL")
        self._timeout_value = timeout
        self._default_timeout = httpx.Timeout(timeout)
        self.refresh_margin = max(0, refresh_margin)
        self.max_retries = max(0, max_retries)
        resolved_session = _resolve_shared_session(session, http_client)
        self._session = resolved_session
        self._owns_session = resolved_session is None
        self._session_lock = asyncio.Lock()
        self._refresh_lock = asyncio.Lock()
        self._clock = clock
        self._access_token: Optional[str] = None
        self._expires_at = 0.0
        self._expires_monotonic = 0.0
        self._refresh_monotonic = 0.0
        self._logger = logger or _log
        if not isinstance(user_agent, str) or any(
            ord(character) < 32 or ord(character) == 127 for character in user_agent
        ):
            raise ValueError("user_agent 不得包含控制字符")
        self.user_agent = user_agent
        self.ssl = ssl
        # 外部传入的 `session` 或 `http_client` 已包含传输配置，代理设置仅作用于当前管理器创建的会话。
        self.proxy = normalize_proxy(proxy)
        self._background_task: Optional[asyncio.Task] = None
        self._closed = False

    @property
    def timeout(self) -> float:
        return self._timeout_value

    @timeout.setter
    def timeout(self, value: float) -> None:
        self._timeout_value = value
        self._default_timeout = httpx.Timeout(value)

    @property
    def cached_token(self) -> Optional[str]:
        return self._access_token

    @property
    def expires_at(self) -> float:
        return self._expires_at

    @property
    def status(self) -> str:
        if self._refresh_lock.locked():
            return "refreshing"
        if self._is_valid():
            return "valid"
        return "expired" if self._access_token else "none"

    def attach_shared_session(self, session: httpx.AsyncClient) -> bool:
        """关联外部共享的 ``httpx.AsyncClient`` 连接池。

        仅在当前管理器尚未持有有效会话时生效，且关闭管理器时保持共享客户端打开。

        :param session: 共享的异步 HTTP 客户端实例。
        :return: 成功绑定返回 ``True``，已有有效会话时返回 ``False``。
        """

        if self._session is not None and not self._session.is_closed:
            return False
        self._session = session
        self._owns_session = False
        return True

    def clear(self) -> None:
        self._access_token = None
        self._expires_at = 0.0
        self._expires_monotonic = 0.0
        self._refresh_monotonic = 0.0

    def clear_if_current(self, stale_token: str) -> bool:
        """仅在当前缓存的令牌与调用方被拒绝的令牌一致时执行清理。"""

        if self._access_token != stale_token:
            return False
        self.clear()
        return True

    def set_cached_token(self, token: Optional[str], expires_at: float = 0) -> None:
        self._access_token = token
        if not token:
            self._expires_at = 0.0
            self._expires_monotonic = 0.0
            self._refresh_monotonic = 0.0
            return

        epoch_expires = float(expires_at)
        remaining = epoch_expires - time.time()
        mono_now = self._clock()
        self._expires_at = epoch_expires
        self._expires_monotonic = mono_now + remaining
        self._refresh_monotonic = max(mono_now, self._expires_monotonic - self.refresh_margin)

    async def get_access_token(self, force_refresh: bool = False) -> str:
        self._ensure_open()
        if not force_refresh and self._is_valid():
            return self._access_token  # type: ignore[return-value]

        # 通过加锁与双重检查保证并发调用仅触发 1 次令牌刷新。
        async with self._refresh_lock:
            self._ensure_open()
            if not force_refresh and self._is_valid():
                return self._access_token  # type: ignore[return-value]
            return await self._fetch_token()

    async def refresh_access_token(self, stale_token: str) -> str:
        """当 ``stale_token`` 仍为当前缓存令牌时执行一次刷新。"""

        self._ensure_open()
        async with self._refresh_lock:
            self._ensure_open()
            if self._access_token != stale_token and self._is_unexpired():
                return self._access_token  # type: ignore[return-value]
            return await self._fetch_token()

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        await self.stop_background_refresh()
        if self._owns_session and self._session and not self._session.is_closed:
            await _close_session(self._session)

    def start_background_refresh(self) -> asyncio.Task:
        """启动单实例访问令牌提前刷新循环。"""

        self._ensure_open()
        if self._background_task is None or self._background_task.done():
            self._background_task = asyncio.create_task(
                self._background_refresh_loop(),
                name=f"[botpy] token-refresh-{self.app_id}",
            )
        return self._background_task

    async def stop_background_refresh(self) -> None:
        task = self._background_task
        self._background_task = None
        if task is None or task.done():
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    def _is_valid(self) -> bool:
        return bool(self._access_token) and self._clock() < self._refresh_monotonic

    def _is_unexpired(self) -> bool:
        return bool(self._access_token) and self._clock() < self._expires_monotonic

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("TokenManager 已关闭")

    async def _get_session(self) -> httpx.AsyncClient:
        self._ensure_open()
        if self._session and not self._session.is_closed:
            return self._session
        async with self._session_lock:
            self._ensure_open()
            if not self._session or self._session.is_closed:
                if self.proxy is not None:
                    self._logger.debug("[botpy] 访问令牌请求通过代理发送：%s", describe_proxy(self.proxy))
                self._session = httpx.AsyncClient(
                    verify=self.ssl if self.ssl is not None else True,
                    proxy=self.proxy,
                )
                self._owns_session = True
        return self._session

    async def _fetch_token(self) -> str:
        url = f"{self.base_url}/app/getAppAccessToken"
        last_error: Optional[BaseException] = None

        for attempt in range(self.max_retries + 1):
            try:
                session = await self._get_session()
                response = await session.post(
                    url,
                    json={"appId": self.app_id, "clientSecret": self.secret},
                    headers={"User-Agent": self.user_agent},
                    timeout=self._default_timeout,
                )
                text = response.text
                if inspect.isawaitable(text):
                    text = await text
                try:
                    data: Any = json.loads(text) if text else {}
                except json.JSONDecodeError:
                    data = text

                trace_id = response.headers.get("X-Tps-trace-Id")
                if not 200 <= response.status_code < 300:
                    error = ApiError.from_response(
                        status=response.status_code,
                        payload=data,
                        trace_id=trace_id,
                        method="POST",
                        url=url,
                    )
                    if response.status_code >= 500 and attempt < self.max_retries:
                        await asyncio.sleep(compute_backoff_delay(0.5, attempt))
                        continue
                    raise AuthenticationError(
                        error.message,
                        status=error.status,
                        code=error.code,
                        trace_id=error.trace_id,
                        method=error.method,
                        url=error.url,
                        response=error.response,
                    )

                if not isinstance(data, dict):
                    raise AuthenticationError(
                        "令牌接口返回的响应不是 JSON 对象",
                        status=response.status_code,
                        trace_id=trace_id,
                        method="POST",
                        url=url,
                        response=data,
                    )

                if not trace_id:
                    raw_trace_id = data.get("trace_id")
                    if isinstance(raw_trace_id, str) and raw_trace_id:
                        trace_id = raw_trace_id

                # 令牌接口在 HTTP 200 响应体中通过非 0 code 返回业务错误。
                business_code = extract_error_code(data)
                if business_code is not None and business_code != 0:
                    raw_message = data.get("message") or data.get("msg")
                    message = str(raw_message) if raw_message is not None else "获取访问令牌失败"
                    raise AuthenticationError(
                        message,
                        status=response.status_code,
                        code=business_code,
                        trace_id=trace_id,
                        method="POST",
                        url=url,
                        response=data,
                    )

                token = data.get("access_token")
                expires_in = data.get("expires_in")
                try:
                    expires_seconds = float(expires_in)
                except (TypeError, ValueError):
                    expires_seconds = 0
                if not isinstance(token, str) or not token or expires_seconds <= 0:
                    raise AuthenticationError(
                        "令牌响应缺少有效 access_token 或 expires_in",
                        status=response.status_code,
                        trace_id=trace_id,
                        method="POST",
                        url=url,
                        response=data,
                    )

                mono_now = self._clock()
                refresh_margin = min(self.refresh_margin, max(1.0, expires_seconds * 0.1))
                self._access_token = token
                self._expires_at = time.time() + expires_seconds
                self._expires_monotonic = mono_now + expires_seconds
                self._refresh_monotonic = self._expires_monotonic - refresh_margin
                self._logger.debug(
                    "[botpy] 访问令牌已刷新，有效期为 %s 秒",
                    int(expires_seconds),
                )
                return token
            except (asyncio.TimeoutError, httpx.HTTPError, RuntimeError) as exc:
                if (
                    isinstance(exc, RuntimeError)
                    and str(exc)
                    not in {
                        "Session is closed",
                        "HTTP client is closed",
                    }
                    and "client has been closed" not in str(exc).casefold()
                ):
                    raise
                last_error = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(compute_backoff_delay(0.5, attempt))
                    continue
                break

        raise TransportError(
            "刷新访问令牌失败",
            method="POST",
            url=url,
            cause=last_error,
            attempts=self.max_retries + 1,
        ) from last_error

    async def _background_refresh_loop(self) -> None:
        while True:
            try:
                await self.get_access_token()
                delay = max(1.0, self._refresh_monotonic - self._clock())
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._logger.warning("[botpy] 后台刷新访问令牌失败：%s", exc)
                delay = 30.0
            await asyncio.sleep(delay)
