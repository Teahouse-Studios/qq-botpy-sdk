import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
from http import HTTPStatus
import json
import logging
import math
import re
import time
from typing import Any, Awaitable, Callable, Mapping, Optional, Protocol, Union, runtime_checkable

from ..._internal.async_utils import maybe_await
from ..._internal.logging import get_logger
from ..events import parse_gateway_event
from .base import EventHandler
from .webhook_verify import derive_ed25519_keypair, sign_validation_response, verify_webhook_signature


OP_DISPATCH = 0
OP_HTTP_CALLBACK_ACK = 12
OP_VALIDATION = 13

# 平台 URL 验证请求的令牌与时间戳格式校验规则。
_PLAIN_TOKEN_RE = re.compile(r"[A-Za-z0-9_+./=-]{1,256}")
_EVENT_TS_RE = re.compile(r"[0-9]{1,16}")

HeaderValue = Union[str, list[str], tuple[str, ...]]


@dataclass(frozen=True)
class WebhookRequest:
    body: bytes
    headers: Mapping[str, HeaderValue] = field(default_factory=dict)


@dataclass(frozen=True)
class WebhookResponse:
    status: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)


WebhookRequestHandler = Callable[[WebhookRequest], Awaitable[WebhookResponse]]
StartedHandler = Callable[[Mapping[str, Any]], Union[Awaitable[None], None]]
ErrorHandler = Callable[[BaseException], Union[Awaitable[None], None]]


@runtime_checkable
class WebhookServerAdapter(Protocol):
    async def listen(
        self,
        host: str,
        port: int,
        path: str,
        handler: WebhookRequestHandler,
    ) -> None:
        ...

    async def close(self) -> None:
        ...


class AsyncioWebhookServer:
    """基于标准库 asyncio 的轻量 Webhook HTTP 服务器。"""

    def __init__(
        self,
        *,
        max_body_size: int = 1024 * 1024,
        read_timeout: float = 10.0,
        max_connections: Optional[int] = 128,
    ) -> None:
        """初始化异步 Webhook 服务器。

        :param max_body_size: 允许接收的最大请求体与请求标头字节数。
        :param read_timeout: 单条连接读取请求标头与请求体的总超时时间（秒）。
        :param max_connections: 允许同时处理的最大并发连接数，传入 ``None`` 表示不限制。
        """

        if isinstance(max_body_size, bool) or not isinstance(max_body_size, int) or max_body_size < 1:
            raise ValueError("max_body_size 必须为正整数")
        if (
            isinstance(read_timeout, bool)
            or not isinstance(read_timeout, (int, float))
            or not math.isfinite(float(read_timeout))
            or read_timeout <= 0
        ):
            raise ValueError("read_timeout 必须为有限正数")
        if max_connections is not None:
            if isinstance(max_connections, bool) or not isinstance(max_connections, int) or max_connections < 1:
                raise ValueError("max_connections 必须为正整数或 None")

        self.max_body_size = max_body_size
        self.read_timeout = float(read_timeout)
        self.max_connections = max_connections
        self._active_connections = 0
        self._server: Optional[asyncio.AbstractServer] = None
        self._path = "/"
        self._handler: Optional[WebhookRequestHandler] = None
        self.bound_port: Optional[int] = None

    async def listen(
        self,
        host: str,
        port: int,
        path: str,
        handler: WebhookRequestHandler,
    ) -> None:
        if self._server is not None:
            raise RuntimeError("Webhook 服务器已在运行")
        self._path = path
        self._handler = handler
        try:
            self._server = await asyncio.start_server(self._handle_client, host, port)
        except Exception:
            self._handler = None
            raise
        sockets = self._server.sockets
        if sockets:
            self.bound_port = sockets[0].getsockname()[1]
        else:
            self.bound_port = port

    async def close(self) -> None:
        server = self._server
        self._server = None
        self._handler = None
        self.bound_port = None
        if server is not None:
            server.close()
            await server.wait_closed()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.max_connections is not None and self._active_connections >= self.max_connections:
            try:
                await self._write_response(
                    writer,
                    WebhookResponse(503, b'{"error":"service unavailable"}'),
                    write_timeout=min(self.read_timeout, 5.0),
                )
            except (ConnectionError, RuntimeError, asyncio.TimeoutError):
                pass
            finally:
                await self._close_writer(writer)
            return

        self._active_connections += 1
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.read_timeout
        try:
            header_blob = await self._read_with_deadline(reader.readuntil(b"\r\n\r\n"), loop, deadline)
            if len(header_blob) > self.max_body_size:
                await self._write_response(writer, WebhookResponse(413, b'{"error":"request too large"}'))
                return
            lines = header_blob[:-4].decode("latin-1").split("\r\n")
            method, raw_target, _version = lines[0].split(" ", 2)
            request_path = raw_target.split("?", 1)[0]
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    key, value = line.split(":", 1)
                    headers[key.lower()] = value.strip()

            transfer_encoding = headers.get("transfer-encoding", "").lower()
            if "chunked" in transfer_encoding:
                body = await self._read_chunked_body(reader, loop, deadline)
                if body is None:
                    await self._write_response(writer, WebhookResponse(413, b'{"error":"request too large"}'))
                    return
            else:
                content_length = int(headers.get("content-length", "0"))
                if content_length < 0 or content_length > self.max_body_size:
                    await self._write_response(writer, WebhookResponse(413, b'{"error":"request too large"}'))
                    return
                if content_length:
                    body = await self._read_with_deadline(reader.readexactly(content_length), loop, deadline)
                else:
                    body = b""

            if method != "POST" or request_path != self._path or self._handler is None:
                await self._write_response(writer, WebhookResponse(404, b'{"error":"not found"}'))
                return
            response = await self._handler(WebhookRequest(body=body, headers=headers))
            await self._write_response(writer, response)
        except asyncio.TimeoutError:
            try:
                await self._write_response(
                    writer,
                    WebhookResponse(408, b'{"error":"request timeout"}'),
                    write_timeout=min(self.read_timeout, 5.0),
                )
            except (ConnectionError, RuntimeError, asyncio.TimeoutError):
                pass
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, UnicodeDecodeError, ValueError):
            try:
                await self._write_response(writer, WebhookResponse(400, b'{"error":"bad request"}'))
            except (ConnectionError, RuntimeError, asyncio.TimeoutError):
                pass
        finally:
            self._active_connections -= 1
            await self._close_writer(writer)

    async def _read_chunked_body(
        self,
        reader: asyncio.StreamReader,
        loop: asyncio.AbstractEventLoop,
        deadline: float,
    ) -> Optional[bytes]:
        chunks = bytearray()
        while True:
            size_line = await self._read_with_deadline(reader.readuntil(b"\r\n"), loop, deadline)
            size_text = size_line[:-2].split(b";", 1)[0].strip()
            chunk_size = int(size_text, 16)
            if chunk_size < 0:
                raise ValueError("分块长度无效")
            if chunk_size == 0:
                while True:
                    trailer = await self._read_with_deadline(reader.readuntil(b"\r\n"), loop, deadline)
                    if trailer == b"\r\n":
                        break
                return bytes(chunks)
            if len(chunks) + chunk_size > self.max_body_size:
                return None
            chunk_with_crlf = await self._read_with_deadline(reader.readexactly(chunk_size + 2), loop, deadline)
            if not chunk_with_crlf.endswith(b"\r\n"):
                raise ValueError("分块结尾缺少 CRLF")
            chunks.extend(chunk_with_crlf[:-2])

    @staticmethod
    async def _read_with_deadline(
        coro: Awaitable[bytes],
        loop: asyncio.AbstractEventLoop,
        deadline: float,
    ) -> bytes:
        remaining = deadline - loop.time()
        if remaining <= 0:
            # 清理尚未执行的协程，避免 Python 输出未等待协程警告。
            close = getattr(coro, "close", None)
            if callable(close):
                close()
            raise asyncio.TimeoutError()
        return await asyncio.wait_for(coro, timeout=remaining)

    @staticmethod
    async def _close_writer(writer: asyncio.StreamWriter) -> None:
        writer.close()
        try:
            await writer.wait_closed()
        except (ConnectionError, RuntimeError):
            pass

    @staticmethod
    def _status_phrase(status: int) -> str:
        try:
            return HTTPStatus(status).phrase
        except ValueError:
            return "OK" if 200 <= status < 300 else "Error"

    @classmethod
    async def _write_response(
        cls,
        writer: asyncio.StreamWriter,
        response: WebhookResponse,
        *,
        write_timeout: Optional[float] = None,
    ) -> None:
        headers = {"Content-Type": "application/json", **dict(response.headers)}
        headers["Content-Length"] = str(len(response.body))
        headers["Connection"] = "close"
        header_lines = "".join(f"{key}: {value}\r\n" for key, value in headers.items())
        phrase = cls._status_phrase(response.status)
        writer.write(f"HTTP/1.1 {response.status} {phrase}\r\n{header_lines}\r\n".encode("latin-1") + response.body)
        if write_timeout is not None:
            await asyncio.wait_for(writer.drain(), timeout=write_timeout)
        else:
            await writer.drain()


# 保留旧类名以兼容明确传入该适配器的调用方。
AiohttpWebhookServer = AsyncioWebhookServer


class WebhookTransport:
    """QQ Webhook 事件传输，实现验签、URL 验证和 op:12 ACK。"""

    def __init__(
        self,
        app_id: str,
        app_secret: str,
        *,
        host: str = "0.0.0.0",
        port: int = 8080,
        path: str = "/",
        server: Optional[WebhookServerAdapter] = None,
        logger: Optional[logging.Logger] = None,
        on_started: Optional[StartedHandler] = None,
        on_error: Optional[ErrorHandler] = None,
        signature_max_age: Optional[float] = 300.0,
        max_body_size: int = 1024 * 1024,
        clock: Callable[[], float] = time.time,
        replay_cache_size: int = 4096,
    ) -> None:
        if not app_id:
            raise ValueError("必须提供 app_id")
        if not app_secret:
            raise ValueError("必须提供 app_secret")
        if not path.startswith("/"):
            raise ValueError("Webhook 路径必须以 '/' 开头")
        if signature_max_age is not None:
            if (
                isinstance(signature_max_age, bool)
                or not isinstance(signature_max_age, (int, float))
                or not math.isfinite(float(signature_max_age))
                or signature_max_age <= 0
            ):
                raise ValueError("signature_max_age 必须为有限正数或 None")
        if isinstance(max_body_size, bool) or not isinstance(max_body_size, int) or max_body_size < 1:
            raise ValueError("max_body_size 必须为正整数")
        if isinstance(replay_cache_size, bool) or not isinstance(replay_cache_size, int) or replay_cache_size < 1:
            raise ValueError("replay_cache_size 必须为正整数")

        self.app_id = app_id
        self.app_secret = app_secret
        self.host = host
        self.port = port
        self.path = path
        self.server = server or AsyncioWebhookServer(max_body_size=max_body_size)
        self._logger = logger or get_logger("botpy.protocol.webhook")
        self._on_started = on_started
        self._on_error = on_error
        self._handler: Optional[EventHandler] = None
        self._stop_event: Optional[asyncio.Event] = None
        self._dispatch_tasks: set[asyncio.Task] = set()
        self._server_started = False
        self._running = False
        self._signature_max_age = float(signature_max_age) if signature_max_age is not None else None
        self._max_body_size = max_body_size
        self._clock = clock
        self._replay_cache_size = replay_cache_size
        self._seen_signatures: "OrderedDict[str, float]" = OrderedDict()
        self._signature_lock = asyncio.Lock()
        self._private_key, self._public_key = derive_ed25519_keypair(self.app_secret)

    async def start(self, handler: EventHandler) -> None:
        if self._running:
            raise RuntimeError("Webhook 事件传输已在运行")
        self._running = True
        self._handler = handler
        self._stop_event = asyncio.Event()
        try:
            await self.server.listen(self.host, self.port, self.path, self.handle_request)
            self._server_started = True
            if not self._stop_event.is_set():
                await self._invoke_optional(
                    self._on_started,
                    {
                        "transport": "webhook",
                        "host": self.host,
                        "port": getattr(self.server, "bound_port", None) or self.port,
                        "path": self.path,
                    },
                )
            await self._stop_event.wait()
        finally:
            try:
                await self._shutdown()
            finally:
                self._handler = None
                self._running = False

    async def close(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        await self._shutdown()

    async def _shutdown(self) -> None:
        server_error: Optional[BaseException] = None
        if self._server_started:
            # 先清除标记，避免 close() 与 start() 的 finally 重复关闭自定义服务器。
            self._server_started = False
            try:
                await self.server.close()
            except BaseException as exc:
                server_error = exc

        tasks = tuple(self._dispatch_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._dispatch_tasks.clear()

        if server_error is not None:
            raise server_error

    async def handle_request(self, request: WebhookRequest) -> WebhookResponse:
        if len(request.body) > self._max_body_size:
            return self._json_response(413, {"error": "request too large"})
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._json_response(400, {"error": "invalid json"})
        if not isinstance(payload, dict) or not isinstance(payload.get("op"), int):
            return self._json_response(400, {"error": "invalid payload"})

        if payload["op"] == OP_VALIDATION:
            return self._handle_validation(payload)

        timestamp = self._get_header(request.headers, "x-signature-timestamp")
        signature = self._get_header(request.headers, "x-signature-ed25519")
        if not timestamp or not signature:
            return self._json_response(401, {"error": "missing signature"})
        if not verify_webhook_signature(
            body=request.body,
            timestamp=timestamp,
            signature=signature,
            bot_secret=self.app_secret,
            public_key=self._public_key,
        ):
            return self._json_response(401, {"error": "invalid signature"})
        if not await self._accept_signature(timestamp, signature):
            return self._json_response(401, {"error": "invalid signature"})

        if payload["op"] == OP_DISPATCH:
            task = asyncio.create_task(self._dispatch(payload))
            self._dispatch_tasks.add(task)
            task.add_done_callback(self._dispatch_tasks.discard)

        return self._json_response(200, {"op": OP_HTTP_CALLBACK_ACK, "d": 0})

    async def _accept_signature(self, timestamp: str, signature: str) -> bool:
        try:
            timestamp_value = float(timestamp)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(timestamp_value):
            return False
        now = self._clock()
        if self._signature_max_age is not None and abs(now - timestamp_value) > self._signature_max_age:
            return False

        async with self._signature_lock:
            cutoff = now - self._signature_max_age if self._signature_max_age is not None else None
            if cutoff is not None:
                while self._seen_signatures:
                    _oldest_key, seen_at = next(iter(self._seen_signatures.items()))
                    if seen_at >= cutoff:
                        break
                    self._seen_signatures.popitem(last=False)

            existing = self._seen_signatures.get(signature)
            if existing is not None:
                if cutoff is None or existing >= cutoff:
                    return False
                del self._seen_signatures[signature]

            self._seen_signatures[signature] = now
            while len(self._seen_signatures) > self._replay_cache_size:
                self._seen_signatures.popitem(last=False)
        return True

    def _handle_validation(self, payload: Mapping[str, Any]) -> WebhookResponse:
        data = payload.get("d")
        if not isinstance(data, Mapping):
            return self._json_response(400, {"error": "invalid validation"})
        plain_token = data.get("plain_token")
        event_ts = data.get("event_ts")
        # 计算验证响应签名之前，将未签名 URL 验证请求的令牌与时间戳限定在平台约定格式内。
        if (
            not isinstance(plain_token, str)
            or _PLAIN_TOKEN_RE.fullmatch(plain_token) is None
            or not isinstance(event_ts, str)
            or _EVENT_TS_RE.fullmatch(event_ts) is None
            or (
                self._signature_max_age is not None
                and abs(self._clock() - int(event_ts)) > self._signature_max_age
            )
        ):
            return self._json_response(400, {"error": "invalid validation"})
        response = sign_validation_response(
            plain_token=plain_token,
            event_ts=event_ts,
            bot_secret=self.app_secret,
            private_key=self._private_key,
        )
        return self._json_response(200, response)

    async def _dispatch(self, payload: Mapping[str, Any]) -> None:
        handler = self._handler
        if handler is None:
            return
        try:
            await handler(parse_gateway_event(payload))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._logger.error("[botpy] Webhook 事件处理失败：%s", exc)
            await self._invoke_optional(self._on_error, exc)

    @staticmethod
    async def _invoke_optional(callback, *args: Any) -> None:
        if callback is None:
            return
        await maybe_await(callback(*args))

    @staticmethod
    def _get_header(headers: Mapping[str, HeaderValue], name: str) -> Optional[str]:
        for key, value in headers.items():
            if key.lower() != name:
                continue
            if isinstance(value, str):
                return value
            if isinstance(value, (list, tuple)) and value:
                return value[0]
        return None

    @staticmethod
    def _json_response(status: int, payload: Mapping[str, Any]) -> WebhookResponse:
        return WebhookResponse(
            status=status,
            body=json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        )
