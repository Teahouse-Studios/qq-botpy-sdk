# -*- coding: utf-8 -*-
import asyncio
import inspect
import json
import logging
import math
import random
from typing import Any, Awaitable, Callable, Dict, Mapping, Optional, Protocol
from urllib.parse import urlsplit, urlunsplit

import httpx

from .._internal.logging import get_logger
from .constants import DEFAULT_API_BASE_URL
from .errors import (
    ApiError,
    TransportError,
    extract_error_code,
    is_server_error_code,
    is_token_expired_error_code,
)
from .proxy import ProxyConfig, describe_proxy, normalize_proxy
from .ratelimit import RateLimiter


TRACE_ID_HEADER = "X-Tps-trace-Id"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}
DEFAULT_RETRY_JITTER = 0.2
MAX_LOG_SUMMARY_CHARS = 1024
MAX_LOG_DEPTH = 4
MAX_LOG_ITEMS = 20
SENSITIVE_LOG_KEYS = {
    "access_token",
    "app_secret",
    "authorization",
    "bot_token",
    "client_secret",
    "content",
    "content_raw",
    "cookie",
    "credential",
    "email",
    "file_data",
    "file_image",
    "file_info",
    "group_openid",
    "group_openids",
    "member_openid",
    "openid",
    "openids",
    "phone",
    "presigned_url",
    "refresh_token",
    "secret",
    "send_message",
    "set_cookie",
    "sign",
    "signature",
    "token",
    "union_openid",
    "upload_id",
    "user_openid",
    "user_openids",
    "verify_message",
}
NORMALIZED_SENSITIVE_LOG_KEYS = {
    "".join(character for character in key.casefold() if character.isalnum()) for key in SENSITIVE_LOG_KEYS
}


def validate_jitter_ratio(value: Any, name: str = "retry_jitter") -> float:
    """校验退避随机抖动比例并返回浮点数。

    :param value: 待校验的抖动比例，取值范围为 0 到 1。
    :param name: 参数名称，用于构造异常说明。
    :return: 校验后的浮点抖动比例。
    :raises ValueError: 参数不是取值范围为 0 到 1 的有限数值时抛出。
    """

    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or not 0.0 <= float(value) <= 1.0
    ):
        raise ValueError(f"{name} 必须为取值范围为 0 到 1 的有限数值")
    return float(value)


def compute_backoff_delay(
    base_delay: float,
    attempt: int,
    *,
    jitter: float = 0.0,
    jitter_random: Callable[[], float] = random.random,
    retry_after: Optional[float] = None,
) -> float:
    """计算指数退避等待时长（秒），优先使用服务端返回的 ``retry_after``。

    :param base_delay: 首次重试的基础延迟（秒）。
    :param attempt: 从 0 开始的重试序号。
    :param jitter: 随机抖动比例，取值范围为 0 到 1。
    :param jitter_random: 返回 0 到 1 之间浮点数的随机函数。
    :param retry_after: 可选的服务端建议等待秒数。
    :return: 本次重试前需要等待的秒数。
    :raises ValueError: ``attempt`` 为负数时抛出。
    """

    if attempt < 0:
        raise ValueError("attempt 不能为负数")
    if isinstance(retry_after, (int, float)) and not isinstance(retry_after, bool) and retry_after >= 0:
        return float(retry_after)
    delay = float(base_delay) * (2**attempt)
    if jitter <= 0 or delay <= 0:
        return delay
    return delay + delay * jitter * jitter_random()


def _resolve_shared_session(
    session: Optional[httpx.AsyncClient],
    http_client: Optional[httpx.AsyncClient],
) -> Optional[httpx.AsyncClient]:
    if session is not None and http_client is not None and session is not http_client:
        raise ValueError("session 与 http_client 不能同时传入不同实例")
    return session if session is not None else http_client


def _safe_url(url: str) -> str:
    parsed = urlsplit(url)
    # 诊断日志不得暴露认证信息或带签名的查询参数，此处仅根据解析后的主机与端口重建 netloc。
    host = parsed.hostname or ""
    try:
        port = parsed.port
    except ValueError:
        port = None
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{port}" if port is not None else host
    return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))


def _redact_log_value(value: Any, depth: int = 0) -> Any:
    if depth >= MAX_LOG_DEPTH:
        return "<max-depth>"
    if isinstance(value, Mapping):
        result = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= MAX_LOG_ITEMS:
                result["<truncated>"] = f"{len(value) - MAX_LOG_ITEMS} more fields"
                break
            normalized = "".join(character for character in str(key).casefold() if character.isalnum())
            result[str(key)] = (
                "<redacted>" if normalized in NORMALIZED_SENSITIVE_LOG_KEYS else _redact_log_value(item, depth + 1)
            )
        return result
    if isinstance(value, (list, tuple)):
        items = [_redact_log_value(item, depth + 1) for item in value[:MAX_LOG_ITEMS]]
        if len(value) > MAX_LOG_ITEMS:
            items.append(f"<{len(value) - MAX_LOG_ITEMS} more items>")
        return items
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<{type(value).__name__} {len(value)} bytes>"
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def _summarize_payload(payload: Any) -> str:
    redacted = _redact_log_value(payload)
    try:
        summary = json.dumps(redacted, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        summary = f"<{type(redacted).__name__}>"
    if len(summary) <= MAX_LOG_SUMMARY_CHARS:
        return summary
    return summary[:MAX_LOG_SUMMARY_CHARS] + f"...<{len(summary) - MAX_LOG_SUMMARY_CHARS} chars truncated>"


async def _close_session(session: Any) -> None:
    # 兼容仅实现 `close` 方法的测试模拟对象。
    close = getattr(session, "aclose", None) or getattr(session, "close", None)
    if close is None:
        return
    result = close()
    if inspect.isawaitable(result):
        await result


def _request_was_not_sent(error: BaseException) -> bool:
    if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
        return True
    if isinstance(error, RuntimeError):
        message = str(error).casefold()
        return message in {"session is closed", "http client is closed"} or "client has been closed" in message
    return False


class AccessTokenProvider(Protocol):
    app_id: str

    async def get_access_token(self, force_refresh: bool = False) -> str:
        ...


class ApiClient:
    """统一的异步 HTTP 客户端，负责认证、解析、重试和结构化错误。"""

    def __init__(
        self,
        token_provider: AccessTokenProvider,
        *,
        base_url: str = DEFAULT_API_BASE_URL,
        timeout: float = 5,
        max_retries: int = 2,
        retry_base_delay: float = 0.5,
        retry_jitter: float = 0.0,
        jitter_random: Callable[[], float] = random.random,
        user_agent: str = "qq-botpy",
        session: Optional[httpx.AsyncClient] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        logger: Optional[logging.Logger] = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        ssl: Any = None,
        proxy: Optional[ProxyConfig] = None,
        rate_limiter: Optional[RateLimiter] = None,
    ) -> None:
        self.token_provider = token_provider
        self.base_url = base_url.rstrip("/")
        base = urlsplit(self.base_url)
        if (
            base.scheme.lower() not in {"http", "https"}
            or not base.netloc
            or base.username is not None
            or base.password is not None
        ):
            raise ValueError("base_url 必须为不包含用户信息的 HTTP 或 HTTPS URL")
        self._base_origin = (
            base.scheme.lower(),
            base.hostname,
            base.port or self._default_port(base.scheme),
        )
        self._timeout_value = timeout
        self._default_timeout = httpx.Timeout(timeout)
        self.max_retries = max(0, max_retries)
        self.retry_base_delay = max(0, retry_base_delay)
        self.retry_jitter = validate_jitter_ratio(retry_jitter, "retry_jitter")
        if not callable(jitter_random):
            raise TypeError("jitter_random 必须为可调用对象")
        self._jitter_random = jitter_random
        self.user_agent = user_agent
        resolved_session = _resolve_shared_session(session, http_client)
        self._session = resolved_session
        self._owns_session = resolved_session is None
        self._session_lock = asyncio.Lock()
        self._token_refresh_lock = asyncio.Lock()
        self._logger = logger or get_logger("botpy.protocol.http")
        self._sleep = sleep
        self.ssl = ssl
        # 外部传入的 `session` 或 `http_client` 已包含传输配置，代理设置仅作用于当前客户端创建的会话。
        self.proxy = normalize_proxy(proxy)
        if rate_limiter is not None and not isinstance(rate_limiter, RateLimiter):
            raise TypeError("rate_limiter 必须为 RateLimiter 实例或 None")
        self.rate_limiter = rate_limiter
        if not isinstance(user_agent, str) or any(
            ord(character) < 32 or ord(character) == 127 for character in user_agent
        ):
            raise ValueError("user_agent 不得包含控制字符")
        self._closed = False

    @property
    def timeout(self) -> float:
        return self._timeout_value

    @timeout.setter
    def timeout(self, value: float) -> None:
        self._timeout_value = value
        self._default_timeout = httpx.Timeout(value)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._owns_session and self._session and not self._session.is_closed:
            await _close_session(self._session)

    async def get(self, path: str, **kwargs: Any) -> Any:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> Any:
        return await self.request("POST", path, **kwargs)

    async def put(self, path: str, **kwargs: Any) -> Any:
        return await self.request("PUT", path, **kwargs)

    async def patch(self, path: str, **kwargs: Any) -> Any:
        return await self.request("PATCH", path, **kwargs)

    async def delete(self, path: str, **kwargs: Any) -> Any:
        return await self.request("DELETE", path, **kwargs)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json_body: Any = None,
        data: Any = None,
        files: Any = None,
        headers: Optional[Mapping[str, str]] = None,
        auth: bool = True,
        retries: Optional[int] = None,
        retry_unsafe: bool = False,
        retry_ambiguous: bool = False,
        timeout: Optional[float] = None,
        before_attempt: Optional[Callable[[], Awaitable[None]]] = None,
        route_template: Optional[str] = None,
        priority: Optional[int] = None,
    ) -> Any:
        self._ensure_open()
        method = method.upper()
        url = self._build_url(path, auth=auth)
        log_url = _safe_url(url)
        max_retries = self.max_retries if retries is None else max(0, retries)
        can_retry_status = method in SAFE_METHODS or retry_unsafe
        can_retry_transport = can_retry_status or retry_ambiguous
        request_headers: Dict[str, str] = dict(headers or {})
        request_headers.setdefault("User-Agent", self.user_agent)
        caller_supplied_authorization = any(key.casefold() == "authorization" for key in request_headers)
        token_was_refreshed = False

        if auth:
            token = await self.token_provider.get_access_token()
            request_headers.setdefault("Authorization", f"QQBot {token}")
            app_id = getattr(self.token_provider, "app_id", None)
            if app_id:
                request_headers.setdefault("X-Union-Appid", app_id)

        last_error: Optional[BaseException] = None
        retry_count = 0
        request_attempts = 0
        # 平台的频率限制仅针对配置的 API 域名，外部预签名存储地址的传输不计入接口配额。
        limiter = self.rate_limiter if (self.rate_limiter and self._targets_api(url)) else None
        request_timeout = self._default_timeout if timeout is None else httpx.Timeout(timeout)

        while True:
            await self._preflight(before_attempt, method, log_url, request_attempts)
            try:
                # 先排队获取频率限制令牌，再占用全局并发槽位，避免低频路由等待期间造成跨路由队头阻塞。
                if limiter is not None:
                    await limiter.acquire(
                        method,
                        path,
                        json_body=json_body,
                        route_template=route_template,
                        priority=priority,
                    )
                    # 等待令牌期间客户端可能已关闭或连接已断开，发送前再次确认状态。
                    await self._preflight(before_attempt, method, log_url, request_attempts)

                slot_taken = False
                if limiter is not None:
                    await limiter.acquire_slot()
                    slot_taken = True
                try:
                    if limiter is not None:
                        await self._preflight(before_attempt, method, log_url, request_attempts)
                    # 生命周期变更期间会话可能在 2 次重试之间关闭，每轮重试均重新获取有效会话。
                    session = await self._get_session()
                    request_attempts += 1
                    response = await session.request(
                        method,
                        url,
                        params=params,
                        json=json_body,
                        data=data,
                        files=files,
                        headers=request_headers,
                        timeout=request_timeout,
                    )
                finally:
                    if slot_taken:
                        limiter.release_slot()
                payload = await self._read_response(response)
                trace_id = response.headers.get(TRACE_ID_HEADER)
                if not trace_id and isinstance(payload, Mapping):
                    raw_trace_id = payload.get("trace_id")
                    if isinstance(raw_trace_id, str) and raw_trace_id:
                        trace_id = raw_trace_id
                err_code = extract_error_code(payload)

                # HTTP 401 或响应体 err_code 为 40011027 时刷新一次访问令牌并重发。
                token_expired = response.status_code == 401 or is_token_expired_error_code(err_code)
                if token_expired and auth and not caller_supplied_authorization and not token_was_refreshed:
                    token = await self._refresh_access_token(token)
                    request_headers["Authorization"] = f"QQBot {token}"
                    token_was_refreshed = True
                    continue

                if 200 <= response.status_code < 300:
                    if self._logger.isEnabledFor(logging.DEBUG):
                        self._logger.debug(
                            "[botpy] HTTP %s %s -> %s trace_id=%s response=%s",
                            method,
                            log_url,
                            response.status_code,
                            trace_id,
                            _summarize_payload(payload),
                        )
                    return payload

                retry_after = self._parse_retry_after(response.headers, payload)
                error = ApiError.from_response(
                    status=response.status_code,
                    payload=payload,
                    trace_id=trace_id,
                    method=method,
                    url=log_url,
                    retry_after=retry_after,
                )
                if response.status_code == 429 and limiter is not None:
                    # 通知同通道的其他请求统一退避，避免各自再次触发 429。
                    limiter.notify_rate_limited(
                        method,
                        path,
                        json_body=json_body,
                        route_template=route_template,
                        retry_after=retry_after,
                    )
                if err_code is not None:
                    # 存在业务 err_code 时依据错误代码判定，仅 50000000 至 59999999 与 429 允许重试。
                    retryable_status = is_server_error_code(err_code) or response.status_code == 429
                else:
                    retryable_status = response.status_code == 429 or response.status_code >= 500
                if retryable_status and can_retry_status and retry_count < max_retries:
                    await self._sleep(self._delay(retry_count, retry_after=retry_after))
                    retry_count += 1
                    continue
                if self._logger.isEnabledFor(logging.DEBUG):
                    self._logger.debug(
                        "[botpy] HTTP %s %s -> %s trace_id=%s response=%s",
                        method,
                        log_url,
                        response.status_code,
                        trace_id,
                        _summarize_payload(payload),
                    )
                raise error
            except ApiError:
                raise
            except (asyncio.TimeoutError, httpx.HTTPError, RuntimeError) as exc:
                if isinstance(exc, RuntimeError) and not _request_was_not_sent(exc):
                    raise
                last_error = exc
                retryable = can_retry_transport or _request_was_not_sent(exc)
                if retryable and retry_count < max_retries:
                    self._logger.debug(
                        "[botpy] HTTP %s %s 第 %s 次请求发生传输异常：%s，准备重试",
                        method,
                        log_url,
                        request_attempts,
                        type(exc).__name__,
                    )
                    await self._sleep(self._delay(retry_count))
                    retry_count += 1
                    continue
                self._logger.warning(
                    "[botpy] HTTP %s %s 经过 %s 次尝试后仍发生传输异常：%s",
                    method,
                    log_url,
                    request_attempts,
                    type(exc).__name__,
                )
                break

        raise TransportError(
            f"HTTP {method} 请求失败",
            method=method,
            url=log_url,
            cause=last_error,
            attempts=request_attempts,
        ) from last_error

    async def _preflight(
        self,
        before_attempt: Optional[Callable[[], Awaitable[None]]],
        method: str,
        log_url: str,
        request_attempts: int,
    ) -> None:
        # 频率限制与并发槽位等待期间客户端或连接状态可能变化，因此在等待前后分别执行就绪检查。
        try:
            if before_attempt is not None:
                await before_attempt()
            self._ensure_open()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if request_attempts:
                raise TransportError(
                    f"HTTP {method} retry aborted before another request attempt",
                    method=method,
                    url=log_url,
                    cause=exc,
                    attempts=request_attempts,
                ) from exc
            raise

    async def _get_session(self) -> httpx.AsyncClient:
        self._ensure_open()
        if self._session and not self._session.is_closed:
            return self._session
        async with self._session_lock:
            self._ensure_open()
            if not self._session or self._session.is_closed:
                if self.proxy is not None:
                    self._logger.debug("[botpy] HTTP 客户端通过代理发送请求：%s", describe_proxy(self.proxy))
                self._session = httpx.AsyncClient(
                    verify=self.ssl if self.ssl is not None else True,
                    proxy=self.proxy,
                )
                self._owns_session = True
        return self._session

    async def _refresh_access_token(self, stale_token: str) -> str:
        async with self._token_refresh_lock:
            current_token = await self.token_provider.get_access_token()
            if current_token != stale_token:
                return current_token
            compare_and_refresh = getattr(self.token_provider, "refresh_access_token", None)
            if callable(compare_and_refresh):
                return await compare_and_refresh(stale_token)
            return await self.token_provider.get_access_token(force_refresh=True)

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("HTTP client is closed")

    def _build_url(self, path: str, *, auth: bool = True) -> str:
        if not isinstance(path, str) or not path:
            raise ValueError("path 必须为非空字符串")
        if any(ord(character) < 32 or ord(character) == 127 for character in path):
            raise ValueError("请求路径不得包含控制字符")
        parsed = urlsplit(path)
        if parsed.scheme or parsed.netloc:
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
                raise ValueError("绝对请求 URL 必须使用 HTTP 或 HTTPS 协议")
            if parsed.username is not None or parsed.password is not None:
                raise ValueError("请求 URL 不得包含用户信息")
            if auth:
                request_origin = (
                    parsed.scheme.lower(),
                    parsed.hostname,
                    parsed.port or self._default_port(parsed.scheme),
                )
                if request_origin != self._base_origin:
                    raise ValueError("需要鉴权的请求必须指向已配置的 API 域名")
            return path
        return f"{self.base_url}/{path.lstrip('/')}"

    @staticmethod
    def _default_port(scheme: str) -> int:
        return 443 if scheme.lower() == "https" else 80

    def _targets_api(self, url: str) -> bool:
        target = urlsplit(url)
        try:
            target_port = target.port or self._default_port(target.scheme)
        except ValueError:
            return False
        return (target.scheme.lower(), target.hostname, target_port) == self._base_origin

    def _delay(self, attempt: int, *, retry_after: Optional[float] = None) -> float:
        return compute_backoff_delay(
            self.retry_base_delay,
            attempt,
            jitter=self.retry_jitter,
            jitter_random=self._jitter_random,
            retry_after=retry_after,
        )

    @staticmethod
    async def _read_response(response: httpx.Response) -> Any:
        if response.status_code == 204:
            return None
        # `httpx.Response.text` 为属性，部分测试模拟对象提供可等待的 `text()` 方法，此处同时兼容。
        text = response.text
        if inspect.isawaitable(text):
            text = await text
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    @staticmethod
    def _parse_retry_after(headers: Mapping[str, str], payload: Any) -> Optional[float]:
        raw_value: Any = headers.get("Retry-After")
        if raw_value is None and isinstance(payload, Mapping):
            raw_value = payload.get("retry_after")
        try:
            return max(0.0, float(raw_value))
        except (TypeError, ValueError):
            return None
