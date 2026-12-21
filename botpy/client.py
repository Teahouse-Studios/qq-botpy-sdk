import asyncio
import traceback
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Coroutine,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Set,
    Tuple,
    Type,
    Union,
)

from . import logging
from ._client.config import (
    GatewayReadyPolicy,
    LoggingConfig,
    MediaConfig,
    PolicyConfig,
    SessionConfig,
    TransportConfig,
)
from ._client.media_service import MediaService
from ._client.message_sender import CURRENT_OUTBOUND_TARGET, MessageSender
from ._internal.logging import get_logger
from .api import BotAPI
from .configuration import ConfigurationManager, Menu, Panel
from .connection import ConnectionSession, ConnectionState
from .flags import Intents
from .http import BotHttp
from .middleware import Middleware, MiddlewareContext, create_middleware_context, run_middleware_chain
from .protocol.constants import DEFAULT_API_BASE_URL
from .protocol.errors import TransportError
from .protocol.events import normalize_inbound_message
from .protocol.media import ProgressCallback
from .protocol.media_image import (
    MediaImageCapacityPolicy,
    MediaImageQuotaPolicy,
    MediaImageRegistry,
    MediaImageUploadResult,
)
from .protocol.message import (
    LARGE_MEDIA_THRESHOLD,
    MAX_MEDIA_UPLOAD_SIZE,
    MediaFileType,
    MediaSendResult,
    MediaUrlResult,
    MessageType,
)
from .protocol.models import InboundMessage, InteractionContext, RawEvent, ReplyTarget
from .protocol.proxy import ProxyConfig
from .protocol.ratelimit import RateLimiter
from .protocol.reply import ReplyLimiter
from .protocol.send_policy import MessageSendPolicy
from .protocol.session import SessionStore
from .protocol.streaming import DEFAULT_STREAM_THROTTLE_MS, StreamSession
from .protocol.transport.base import EventTransport
from .protocol.transport.gateway import GatewayTransport, build_gateway_session
from .protocol.upload_cache import UploadCache
from .robot import Robot, Token
from .types.session import Session

if TYPE_CHECKING:
    from .protocol.transport.webhook import WebhookServerAdapter

_log = get_logger("botpy")

_LEGACY_EVENT_CALLBACKS = {
    "group_member_add": "message_group_member_add",
    "group_member_remove": "message_group_member_remove",
}

__all__ = (
    "Client",
    "LoggingConfig",
    "MediaConfig",
    "PolicyConfig",
    "SessionConfig",
    "TransportConfig",
)


def _bound_client_method(instance: Any, name: str) -> Callable[..., Any]:
    if isinstance(instance, Client):
        return getattr(instance, name)
    custom = getattr(instance, name, None)
    if callable(custom):
        return custom
    return getattr(Client, name).__get__(instance, type(instance))


def _has_custom_handler(instance: Any, name: str) -> bool:
    handler = getattr(instance, name, None)
    if not callable(handler):
        return False
    default = getattr(Client, name, None)
    func = getattr(handler, "__func__", handler)
    return func is not default


class Client:
    """用于与 QQ 机器人 WebSocket 和开放平台 API 交互的客户端类。"""

    def __init__(
        self,
        intents: Intents,
        timeout: int = 5,
        is_sandbox: bool = False,
        log_config: Union[str, dict, None] = None,
        log_format: Optional[str] = None,
        log_level: Optional[int] = None,
        bot_log: Optional[bool] = True,
        ext_handlers: Union[dict, List[dict], bool] = False,
        session_store: Optional[SessionStore] = None,
        transport: Union[str, EventTransport] = "websocket",
        webhook_host: str = "0.0.0.0",
        webhook_port: int = 8080,
        webhook_path: str = "/",
        webhook_server: Optional["WebhookServerAdapter"] = None,
        middlewares: Optional[Iterable[Middleware]] = None,
        markdown_support: bool = False,
        base_url: Optional[str] = None,
        token_base_url: str = DEFAULT_API_BASE_URL,
        user_agent: str = "qq-botpy",
        ssl: Any = None,
        upload_cache: Optional[UploadCache] = None,
        reply_limiter: Optional[ReplyLimiter] = None,
        send_policy: Optional[MessageSendPolicy] = None,
        on_message_sent: Optional[Callable[[str, Mapping[str, Any]], Any]] = None,
        loguru_logger: Any = None,
        menu: Optional[Menu] = None,
        panels: Optional[Iterable[Panel]] = None,
        config_sync_strict: bool = False,
        gateway_send_timeout: Optional[float] = 30.0,
        proxy: Optional[ProxyConfig] = None,
        rate_limit: Union[bool, "RateLimiter", Mapping[str, Any], None] = None,
        media_image_quota_policy: Optional[MediaImageQuotaPolicy] = None,
        media_image_capacity_policy: Optional[MediaImageCapacityPolicy] = None,
        *,
        gateway_ready_policy: GatewayReadyPolicy = "shard",
        transport_config: Optional[TransportConfig] = None,
        media_config: Optional[MediaConfig] = None,
        policy_config: Optional[PolicyConfig] = None,
        session_config: Optional[SessionConfig] = None,
        logging_config: Optional[LoggingConfig] = None,
    ):
        """初始化机器人客户端。

        支持通过分组配置数据类（:class:`TransportConfig`、:class:`MediaConfig`、:class:`PolicyConfig`、
        :class:`SessionConfig` 与 :class:`LoggingConfig`）或既有关键字参数构造客户端。
        事件循环在调用 :meth:`run` 或 :meth:`start` 时获取，构造阶段不修改全局事件循环。

        :param intents: 订阅的事件标志位集合，通过 :class:`Intents` 构造。
        :param timeout: HTTP 请求超时时间（秒），默认为 5。
        :param is_sandbox: 兼容配置项，当前 API 域名统一为 ``api.bot.qq.com``，默认为 ``False``。
        :param log_config: 日志配置字典或 JSON/YAML/INI 配置文件路径，默认为 ``None``。
        :param log_format: 控制台日志输出格式，默认为 ``None``。
        :param log_level: 控制台日志级别，默认为 ``None``。
        :param bot_log: 是否启用机器人日志。``True`` 表示启用，``None`` 表示停用扩展处理器，``False`` 表示同时停用控制台输出。
        :param ext_handlers: 额外的日志处理器配置，格式参见 ``logging.DEFAULT_FILE_HANDLER``，默认为 ``False``。
        :param session_store: 可选的 Gateway 会话持久化适配器，用于进程重启后恢复会话。
        :param transport: 事件传输方式，支持 ``websocket``、``webhook`` 或自定义 :class:`EventTransport`。
        :param middlewares: 依次处理统一入站消息的中间件序列。
        :param markdown_support: ``send_text`` 是否默认使用 Markdown 格式发送消息。
        :param base_url: 自定义开放平台 REST API 基础地址，常用于测试或代理转发。
        :param token_base_url: 自定义访问令牌服务基础地址。
        :param user_agent: HTTP 请求使用的 User-Agent 标头。
        :param ssl: 传给 httpx 与 httpx-ws 的 SSLContext 或布尔值。
        :param upload_cache: 自定义媒体上传缓存，默认每个客户端实例持有独立内存缓存。
        :param reply_limiter: 自定义被动回复限制器。默认有效期 60 分钟，单聊上限 4 次、群聊上限 5 次，
            群主或管理员身份可传入 ``ReplyLimiter(group_limit=ADMIN_GROUP_REPLY_LIMIT)`` 启用 50 次上限。
        :param send_policy: 自定义消息发送失败策略。默认按平台 ``err_code`` 执行回退主动消息、更换 ``msg_seq``
            或指数退避重发，总时长上限 60 秒。主动消息结果未知时默认不重发，需要重发可传入启用
            ``replay_ambiguous_proactive`` 的 :class:`~botpy.protocol.MessageSendPolicy`。
        :param on_message_sent: 平台响应包含 ``ext_info.ref_idx`` 时调用的出站消息回调。
        :param loguru_logger: 可选 Loguru 日志记录器，传入后将标准库日志转发至该实例。
        :param menu: 可选的声明式 C2C 全局菜单，配置后在登录成功时按差异同步。
        :param panels: 可选的声明式命令面板集合，按固定 key 非破坏性同步。
        :param config_sync_strict: 配置同步失败时是否中止客户端启动。
        :param gateway_send_timeout: Gateway 重连期间等待消息发送恢复的秒数，传入 ``None`` 表示持续等待。
        :param proxy: 可选 HTTP 代理，作用于 REST API、访问令牌请求与 Gateway WebSocket。
        :param rate_limit: 出站请求频率限制配置。默认启用，传入 ``False`` 可停用，也可传入
            :class:`~botpy.protocol.RateLimiter` 或参数字典自定义。
        :param media_image_quota_policy: 素材图片数量超过上限时的自动释放策略，默认整页删除最旧图片后重试，
            传入 ``MediaImageQuotaPolicy(enabled=False)`` 可停用。
        :param media_image_capacity_policy: 上传后的容量水位策略，默认在达到 80% 时后台删除最旧 1 张图片，
            传入 ``MediaImageCapacityPolicy(enabled=False)`` 可停用。
        :param gateway_ready_policy: Gateway 出站就绪检查粒度，支持 ``shard``（默认）、``any`` 和 ``all``。
        :param transport_config: 可选的传输分组配置对象 :class:`TransportConfig`。
        :param media_config: 可选的媒体分组配置对象 :class:`MediaConfig`。
        :param policy_config: 可选的发送策略与中间件分组配置对象 :class:`PolicyConfig`。
        :param session_config: 可选的会话恢复分组配置对象 :class:`SessionConfig`。
        :param logging_config: 可选的日志分组配置对象 :class:`LoggingConfig`。
        """

        if transport_config is not None:
            if not isinstance(transport_config, TransportConfig):
                raise TypeError("transport_config 必须为 TransportConfig 实例或 None")
            resolved_transport = transport_config
        else:
            resolved_transport = TransportConfig(
                mode=transport,
                timeout=timeout,
                is_sandbox=is_sandbox,
                base_url=base_url,
                token_base_url=token_base_url,
                user_agent=user_agent,
                ssl=ssl,
                proxy=proxy,
                rate_limit=rate_limit,
                webhook_host=webhook_host,
                webhook_port=webhook_port,
                webhook_path=webhook_path,
                webhook_server=webhook_server,
                gateway_send_timeout=gateway_send_timeout,
                gateway_ready_policy=gateway_ready_policy,
            )

        if media_config is not None:
            if not isinstance(media_config, MediaConfig):
                raise TypeError("media_config 必须为 MediaConfig 实例或 None")
            resolved_media = media_config
        else:
            resolved_media = MediaConfig(
                upload_cache=upload_cache,
                quota_policy=media_image_quota_policy,
                capacity_policy=media_image_capacity_policy,
            )

        if policy_config is not None:
            if not isinstance(policy_config, PolicyConfig):
                raise TypeError("policy_config 必须为 PolicyConfig 实例或 None")
            resolved_policy = policy_config
        else:
            resolved_policy = PolicyConfig(
                markdown_support=markdown_support,
                reply_limiter=reply_limiter,
                send_policy=send_policy,
                on_message_sent=on_message_sent,
                middlewares=tuple(middlewares or ()),
                menu=menu,
                panels=tuple(panels or ()),
                config_sync_strict=config_sync_strict,
            )

        if session_config is not None:
            if not isinstance(session_config, SessionConfig):
                raise TypeError("session_config 必须为 SessionConfig 实例或 None")
            resolved_session = session_config
        else:
            resolved_session = SessionConfig(session_store=session_store)

        if logging_config is not None:
            if not isinstance(logging_config, LoggingConfig):
                raise TypeError("logging_config 必须为 LoggingConfig 实例或 None")
            resolved_logging = logging_config
        else:
            resolved_logging = LoggingConfig(
                config=log_config,
                format=log_format,
                level=log_level,
                bot_log=bot_log,
                ext_handlers=ext_handlers,
                loguru_logger=loguru_logger,
            )

        self.intents: int = intents.value
        self.ret_coro: bool = False
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._owns_loop: bool = False

        self._transport_config = resolved_transport
        self._media_config = resolved_media
        self._policy_config = resolved_policy
        self._session_config = resolved_session
        self._logging_config = resolved_logging

        self._markdown_support = resolved_policy.markdown_support
        self._gateway_send_timeout = resolved_transport.gateway_send_timeout
        self._gateway_ready_policy: GatewayReadyPolicy = resolved_transport.gateway_ready_policy
        self._token_base_url = resolved_transport.token_base_url
        self._user_agent = resolved_transport.user_agent
        self._ssl = resolved_transport.ssl
        self._proxy = resolved_transport.proxy
        self._session_interval = resolved_session.session_interval

        self.http: BotHttp = BotHttp(
            timeout=resolved_transport.timeout,
            is_sandbox=resolved_transport.is_sandbox,
            base_url=resolved_transport.base_url,
            token_base_url=resolved_transport.token_base_url,
            user_agent=resolved_transport.user_agent,
            ssl=resolved_transport.ssl,
            proxy=self._proxy,
            rate_limit=resolved_transport.rate_limit,
            http_client=resolved_transport.http_client,
        )
        self.api: BotAPI = BotAPI(http=self.http, message_guard=self._wait_for_gateway_ready)
        self.configuration = ConfigurationManager(
            self.api,
            menu=resolved_policy.menu,
            panels=resolved_policy.panels,
        )
        self._config_sync_strict = resolved_policy.config_sync_strict

        self._media_service = MediaService(
            self.api,
            upload_cache=resolved_media.upload_cache,
            quota_policy=resolved_media.quota_policy,
            capacity_policy=resolved_media.capacity_policy,
            logger=_log,
        )
        self._media_image_quota_policy = self._media_service.quota_policy
        self._media_image_capacity_policy = self._media_service.capacity_policy
        self._media_image_registry: Optional[MediaImageRegistry] = None
        self._upload_cache = self._media_service.upload_cache

        self._message_sender = MessageSender(
            self.api,
            markdown_support=resolved_policy.markdown_support,
            reply_limiter=resolved_policy.reply_limiter,
            send_policy=resolved_policy.send_policy,
            on_message_sent=resolved_policy.on_message_sent,
            logger=_log,
        )
        self._reply_sequences = self._message_sender._reply_sequences
        self._reply_limiter = self._message_sender.reply_limiter
        self._send_policy = self._message_sender.send_policy
        self._message_sent_hook = resolved_policy.on_message_sent
        self._stream_sessions = self._message_sender._stream_sessions

        self._connection: Optional[ConnectionSession] = None
        self._gateway_starting = False
        self._gateway_connection_created = asyncio.Event()
        self._closed: bool = False
        self._ws_ap: Dict[str, Any] = {}
        self._websockets: Set[Any] = set()
        self._event_tasks: Set[asyncio.Task] = set()
        self._session_store = resolved_session.session_store
        self._robot: Optional[Robot] = None
        self._appid: Optional[str] = None
        self._middlewares: List[Middleware] = list(resolved_policy.middlewares)

        # 维护唯一一份旧版事件解析器，由统一传输分发路径按需构造兼容视图。
        self._transport_state = ConnectionState(self.ws_dispatch, self.api, sender=self)
        self._event_transport: Optional[EventTransport] = None
        if isinstance(resolved_transport.mode, str):
            self._transport_mode = resolved_transport.mode
        else:
            self._transport_mode = "custom"
            self._event_transport = resolved_transport.mode
        self._webhook_host = resolved_transport.webhook_host
        self._webhook_port = resolved_transport.webhook_port
        self._webhook_path = resolved_transport.webhook_path
        self._webhook_server = resolved_transport.webhook_server

        self._configure_client_logging(resolved_logging)

    def _configure_client_logging(self, cfg: LoggingConfig) -> None:
        has_explicit_logging = (
            cfg.config is not None
            or cfg.format is not None
            or cfg.level is not None
            or cfg.bot_log is not True
            or bool(cfg.ext_handlers)
            or cfg.loguru_logger is not None
        )
        if not has_explicit_logging:
            return
        ext_handlers = False if cfg.loguru_logger is not None and cfg.ext_handlers is True else cfg.ext_handlers
        logging.configure_logging(
            config=cfg.config,
            _format=cfg.format,
            level=cfg.level,
            bot_log=cfg.bot_log,
            ext_handlers=ext_handlers,
        )
        if cfg.loguru_logger is not None:
            logging.configure_loguru(cfg.loguru_logger)

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        """返回客户端绑定的事件循环，未显式绑定时返回当前运行中的事件循环。"""

        if self._loop is not None:
            return self._loop
        try:
            return asyncio.get_running_loop()
        except RuntimeError as exc:
            raise RuntimeError("当前没有运行中的事件循环，请在异步上下文中调用 start() 或使用 run()") from exc

    @loop.setter
    def loop(self, value: Optional[asyncio.AbstractEventLoop]) -> None:
        self._loop = value

    @property
    def app_id(self) -> Optional[str]:
        """返回当前机器人应用 ID，未登录或未启动时返回 ``None``。"""

        if self._appid is not None:
            return self._appid
        if self._robot is not None and getattr(self._robot, "id", None) is not None:
            return str(self._robot.id)
        return None

    async def __aenter__(self):
        _log.debug("[botpy] 机器人客户端进入异步上下文")
        await self._async_setup_hook()
        return self

    async def __aexit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_value: Optional[BaseException],
        tb: Optional[TracebackType],
    ) -> None:
        _log.debug("[botpy] 机器人客户端退出异步上下文")

        if not self.is_closed():
            await self.close()

    @property
    def robot(self) -> Robot:
        if self._robot is None:
            raise RuntimeError("机器人尚未登录")
        return self._robot

    def _get_message_sender(self) -> MessageSender:
        sender = getattr(self, "_message_sender", None)
        if sender is None:
            sender = MessageSender(
                self.api,
                markdown_support=getattr(self, "_markdown_support", False),
                reply_limiter=getattr(self, "_reply_limiter", None),
                send_policy=getattr(self, "_send_policy", None),
                on_message_sent=getattr(self, "_message_sent_hook", None),
                logger=_log,
            )
            existing_sequences = getattr(self, "_reply_sequences", None)
            if existing_sequences is not None:
                sender._reply_sequences = existing_sequences
            existing_streams = getattr(self, "_stream_sessions", None)
            if existing_streams is not None:
                sender._stream_sessions = existing_streams
            self._message_sender = sender
            self._reply_limiter = sender.reply_limiter
            self._send_policy = sender.send_policy
            self._reply_sequences = sender._reply_sequences
            self._stream_sessions = sender._stream_sessions
            return sender

        sender.api = self.api
        sender.markdown_support = getattr(self, "_markdown_support", sender.markdown_support)
        limiter = getattr(self, "_reply_limiter", None)
        if limiter is not None:
            sender.reply_limiter = limiter
        policy = getattr(self, "_send_policy", None)
        if policy is not None:
            sender.send_policy = policy
        sender.on_message_sent = getattr(self, "_message_sent_hook", sender.on_message_sent)
        return sender

    def _get_media_service(self) -> MediaService:
        service = getattr(self, "_media_service", None)
        if service is None:
            service = MediaService(
                self.api,
                upload_cache=getattr(self, "_upload_cache", None),
                quota_policy=getattr(self, "_media_image_quota_policy", None),
                capacity_policy=getattr(self, "_media_image_capacity_policy", None),
                logger=_log,
            )
            existing_registry = getattr(self, "_media_image_registry", None)
            if existing_registry is not None:
                service._media_image_registry = existing_registry
            existing_uploader = getattr(self, "_media_image_uploader", None)
            if existing_uploader is not None:
                service._media_image_uploader = existing_uploader
            existing_chunked = getattr(self, "_chunked_media_uploader", None)
            if existing_chunked is not None:
                service._chunked_media_uploader = existing_chunked
            self._media_service = service
            self._upload_cache = service.upload_cache
            return service

        service.api = self.api
        upload_cache = getattr(self, "_upload_cache", None)
        if upload_cache is not None:
            service.upload_cache = upload_cache
        quota_policy = getattr(self, "_media_image_quota_policy", None)
        if quota_policy is not None:
            service.quota_policy = quota_policy
        capacity_policy = getattr(self, "_media_image_capacity_policy", None)
        if capacity_policy is not None:
            service.capacity_policy = capacity_policy
        registry = getattr(self, "_media_image_registry", None)
        if registry is not None:
            service._media_image_registry = registry
        uploader = getattr(self, "_media_image_uploader", None)
        if uploader is not None:
            service._media_image_uploader = uploader
        chunked = getattr(self, "_chunked_media_uploader", None)
        if chunked is not None:
            service._chunked_media_uploader = chunked
        return service

    def _sync_media_service_attrs(self, service: MediaService) -> None:
        self._upload_cache = service.upload_cache
        if service._chunked_media_uploader is not None:
            self._chunked_media_uploader = service._chunked_media_uploader
        if service._media_image_registry is not None:
            self._media_image_registry = service._media_image_registry
        if service._media_image_uploader is not None:
            self._media_image_uploader = service._media_image_uploader

    async def _wait_for_gateway_ready(self) -> None:
        if self._closed:
            raise RuntimeError("无法通过已关闭的 Client 发送消息")
        if getattr(self, "_transport_mode", None) != "websocket":
            return
        connection = getattr(self, "_connection", None)
        if connection is None and isinstance(self._event_transport, GatewayTransport):
            connection = self._event_transport.connection
        if connection is None and not self._gateway_starting:
            return

        outbound_target = CURRENT_OUTBOUND_TARGET.get()
        scope = outbound_target[0] if outbound_target is not None else None
        target_id = outbound_target[1] if outbound_target is not None else None
        policy = getattr(self, "_gateway_ready_policy", "shard")

        def _check_ready(conn: Any) -> bool:
            target_checker = getattr(conn, "is_target_ready", None)
            if callable(target_checker):
                return bool(target_checker(scope, target_id, policy=policy))
            return bool(conn.is_ready)

        if connection is not None and _check_ready(connection):
            return

        timeout = self._gateway_send_timeout
        deadline = None if timeout is None else asyncio.get_running_loop().time() + timeout
        _log.info("[botpy] Gateway 正在连接或重连，消息发送等待恢复，timeout=%s", timeout)
        try:
            if connection is None:
                if deadline is None:
                    await self._gateway_connection_created.wait()
                else:
                    await asyncio.wait_for(
                        self._gateway_connection_created.wait(),
                        timeout=max(0.0, deadline - asyncio.get_running_loop().time()),
                    )
                if self._closed:
                    raise RuntimeError("无法通过已关闭的 Client 发送消息")
                connection = getattr(self, "_connection", None)
                if connection is None and isinstance(self._event_transport, GatewayTransport):
                    connection = self._event_transport.connection
                if connection is None:
                    raise TransportError("Gateway 启动未完成，消息尚未发送", method="POST", attempts=0)
            if _check_ready(connection):
                return
            remaining = None if deadline is None else max(0.0, deadline - asyncio.get_running_loop().time())
            target_waiter = getattr(connection, "wait_until_target_ready", None)
            if callable(target_waiter):
                await target_waiter(scope, target_id, timeout=remaining, policy=policy)
            else:
                await connection.wait_until_ready(timeout=remaining)
        except asyncio.TimeoutError as exc:
            timeout_text = "无限" if timeout is None else f"{timeout:g} 秒"
            raise TransportError(
                f"Gateway 在 {timeout_text} 内未恢复，消息尚未发送",
                method="POST",
                cause=exc,
                attempts=0,
            ) from exc
        if self._closed:
            raise RuntimeError("无法通过已关闭的 Client 发送消息")

    def use(self, *middlewares: Middleware) -> "Client":
        """追加统一消息中间件，并返回当前 Client 以便链式配置。"""

        if self._closed:
            raise RuntimeError("无法向已关闭的 Client 添加中间件")
        if not all(callable(middleware) for middleware in middlewares):
            raise TypeError("middleware 必须为可调用对象")
        self._middlewares.extend(middlewares)
        return self

    @property
    def middlewares(self) -> Tuple[Middleware, ...]:
        return tuple(self._middlewares)

    def set_message_sent_hook(
        self,
        callback: Optional[Callable[[str, Mapping[str, Any]], Any]],
    ) -> None:
        """设置收到出站 ``ref_idx`` 时的同步或异步回调函数。"""

        if callback is not None and not callable(callback):
            raise TypeError("callback 必须为可调用对象")
        self._message_sent_hook = callback
        sender = getattr(self, "_message_sender", None)
        if sender is not None:
            sender.on_message_sent = callback

    async def send(
        self,
        target: ReplyTarget,
        *,
        content: Optional[str] = None,
        msg_type: Optional[Union[int, MessageType]] = None,
        markdown: Optional[Mapping[str, Any]] = None,
        ark: Optional[Mapping[str, Any]] = None,
        embed: Optional[Mapping[str, Any]] = None,
        media: Optional[Mapping[str, Any]] = None,
        keyboard: Optional[Mapping[str, Any]] = None,
        message_reference: Optional[Mapping[str, Any]] = None,
        card: Optional[Mapping[str, Any]] = None,
        input_notify: Optional[Mapping[str, Any]] = None,
        is_wakeup: Optional[bool] = None,
        suggest_prompt: Optional[Sequence[Union[str, Mapping[str, Any]]]] = None,
        extra: Optional[Mapping[str, Any]] = None,
    ):
        """统一发送文本、Markdown、Ark、Embed、媒体、卡片和键盘消息。

        单聊与群聊会自动推断 ``msg_type`` 并维护同一被动回复的 ``msg_seq``。
        ``suggest_prompt`` 仅适用于单聊文本和 Markdown 消息，最多 3 条，每条最多 20 个字符且非空。
        """

        sender = Client._get_message_sender(self)
        return await sender.send(
            target,
            content=content,
            msg_type=msg_type,
            markdown=markdown,
            ark=ark,
            embed=embed,
            media=media,
            keyboard=keyboard,
            message_reference=message_reference,
            card=card,
            input_notify=input_notify,
            is_wakeup=is_wakeup,
            suggest_prompt=suggest_prompt,
            extra=extra,
        )

    def _message_send_policy(self) -> MessageSendPolicy:
        return Client._get_message_sender(self).send_policy

    @staticmethod
    def _infer_message_type(payload: Mapping[str, Any]) -> MessageType:
        return MessageSender.infer_message_type(payload)

    async def send_text(
        self,
        target: ReplyTarget,
        content: str,
        *,
        suggest_prompt: Optional[Sequence[Union[str, Mapping[str, Any]]]] = None,
    ):
        """发送文本消息，超过 5000 个字符时自动分段，启用 ``markdown_support`` 时以 Markdown 格式发送。

        多段发送时，``suggest_prompt`` 仅附带在最后一段消息上。
        """

        sender = Client._get_message_sender(self)
        return await sender.send_text(
            target,
            content,
            suggest_prompt=suggest_prompt,
            send_fn=_bound_client_method(self, "send"),
            send_markdown_fn=_bound_client_method(self, "send_markdown"),
        )

    async def send_markdown(
        self,
        target: ReplyTarget,
        content: str,
        keyboard: Optional[Mapping[str, Any]] = None,
        *,
        force_verify_image_resource: Optional[bool] = None,
        suggest_prompt: Optional[Sequence[Union[str, Mapping[str, Any]]]] = None,
    ):
        """发送原生 Markdown 消息，可选附带内联键盘与单聊自动建议。

        :param target: 发送目标。
        :param content: Markdown 正文内容。
        :param keyboard: 可选内联键盘数据。
        :param force_verify_image_resource: 为 ``True`` 时平台校验图片转存结果，转存失败时返回错误
            且中止发送，默认为 ``False``。
        :param suggest_prompt: 可选自动建议列表，仅适用于单聊目标，最多 3 条，每条最多 20 个字符且非空。
        :return: 平台返回的消息响应字典。
        """

        sender = Client._get_message_sender(self)
        return await sender.send_markdown(
            target,
            content,
            keyboard=keyboard,
            force_verify_image_resource=force_verify_image_resource,
            suggest_prompt=suggest_prompt,
            send_fn=_bound_client_method(self, "send"),
        )

    async def send_text_with_keyboard(
        self,
        target: ReplyTarget,
        content: str,
        keyboard: Mapping[str, Any],
        *,
        suggest_prompt: Optional[Sequence[Union[str, Mapping[str, Any]]]] = None,
    ):
        """发送带内联键盘的文本消息，单聊目标支持附带自动建议。"""

        sender = Client._get_message_sender(self)
        return await sender.send_text_with_keyboard(
            target,
            content,
            keyboard,
            suggest_prompt=suggest_prompt,
            send_fn=_bound_client_method(self, "send"),
        )

    async def send_wakeup(
        self,
        target: ReplyTarget,
        content: str,
        *,
        suggest_prompt: Optional[Sequence[Union[str, Mapping[str, Any]]]] = None,
    ):
        """发送单聊互动召回消息，受平台 30 天周期与频率限制约束，支持附带自动建议。"""

        sender = Client._get_message_sender(self)
        return await sender.send_wakeup(
            target,
            content,
            suggest_prompt=suggest_prompt,
            send_fn=_bound_client_method(self, "send"),
        )

    async def recall_message(self, target: ReplyTarget, message_id: str, *, hidetip: bool = False):
        """按目标类型撤回消息，频道私聊不支持撤回。"""

        sender = Client._get_message_sender(self)
        return await sender.recall_message(target, message_id, hidetip=hidetip)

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
    ) -> Mapping[str, Any]:
        """上传媒体文件，bytes 或本机文件达到 5 MiB 或 ``force_chunked=True`` 时使用分片协议。"""

        return await _bound_client_method(self, "_upload_media")(
            target,
            file_type,
            url=url,
            file_data=file_data,
            data=data,
            local_path=local_path,
            file_name=file_name,
            srv_send_msg=srv_send_msg,
            on_progress=on_progress,
            force_chunked=force_chunked,
            require_raw_url=False,
        )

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
    ) -> MediaUrlResult:
        """强制使用分片协议上传并返回平台临时直接链接 ``raw_url``。

        适用于 Markdown 图片等需要 URL 而非 ``file_info`` 的场景。需要直接链接时应传入
        ``data``、``file_data`` 或 ``local_path``。平台未返回 ``raw_url`` 时抛出 ``RuntimeError``。
        """

        service = Client._get_media_service(self)
        try:
            return await service.upload_media_url(
                target,
                file_type,
                url=url,
                file_data=file_data,
                data=data,
                local_path=local_path,
                file_name=file_name,
                on_progress=on_progress,
                max_upload_size=MAX_MEDIA_UPLOAD_SIZE,
                large_media_threshold=LARGE_MEDIA_THRESHOLD,
            )
        finally:
            Client._sync_media_service_attrs(self, service)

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
        """上传素材图片并返回 ``qqbot-media://`` 引用。

        该方法负责获取素材引用，可通过 ``result.markdown`` 或 :meth:`send_markdown` 将图片嵌入 Markdown 消息。
        ``data`` 与 ``local_path`` 必须恰好提供一项。

        单个机器人默认最多保留 100 张有效图片。达到上限（错误代码 ``40035007``）时，按
        :class:`MediaImageQuotaPolicy` 从本机镜像队尾删除最旧图片后重试，删除的 ``image_id``
        记录在 ``result.released_images`` 中。每次上传成功后还会按 :class:`MediaImageCapacityPolicy`
        派发后台任务检查容量水位。
        """

        service = Client._get_media_service(self)
        try:
            return await service.upload_media_image(
                data=data,
                local_path=local_path,
                file_name=file_name,
                content_type=content_type,
                alt=alt,
                timeout=timeout,
                quota_policy=quota_policy,
                capacity_policy=capacity_policy,
            )
        finally:
            Client._sync_media_service_attrs(self, service)

    def _schedule_media_image_sync(self) -> None:
        if getattr(self, "_closed", False) or getattr(self, "api", None) is None:
            return
        service = Client._get_media_service(self)
        service.schedule_media_image_sync()
        Client._sync_media_service_attrs(self, service)

    def _media_image_registry_obj(self) -> MediaImageRegistry:
        service = Client._get_media_service(self)
        registry = service.get_media_image_registry()
        Client._sync_media_service_attrs(self, service)
        return registry

    @property
    def media_image_registry(self) -> MediaImageRegistry:
        """本机素材图片列表镜像，``entries`` 按上传时间降序排列。"""

        return self._media_image_registry_obj()

    async def sync_media_images(self) -> Optional[int]:
        """主动全量同步一次远端素材图片列表，返回同步后的有效图片总数。"""

        service = Client._get_media_service(self)
        try:
            return await service.sync_media_images()
        finally:
            Client._sync_media_service_attrs(self, service)

    async def list_media_images(self, *, cursor: Optional[str] = None) -> Mapping[str, Any]:
        """分页查询当前机器人的有效素材图片。"""

        return await Client._get_media_service(self).list_media_images(cursor=cursor)

    async def delete_media_image(self, image_id: str) -> Any:
        """删除指定素材图片、释放配额并同步更新本机列表镜像。"""

        service = Client._get_media_service(self)
        try:
            return await service.delete_media_image(image_id)
        finally:
            Client._sync_media_service_attrs(self, service)

    async def send_markdown_image(
        self,
        target: ReplyTarget,
        *,
        data: Optional[bytes] = None,
        local_path: Optional[Union[str, Path]] = None,
        file_name: Optional[str] = None,
        content_type: Optional[str] = None,
        alt: Optional[str] = None,
        keyboard: Optional[Mapping[str, Any]] = None,
        force_verify_image_resource: Optional[bool] = None,
        quota_policy: Optional[MediaImageQuotaPolicy] = None,
        capacity_policy: Optional[MediaImageCapacityPolicy] = None,
    ):
        """上传素材图片并以 Markdown 图片消息发送。

        ``force_verify_image_resource`` 参数说明参见 :meth:`send_markdown`，
        ``quota_policy`` 与 ``capacity_policy`` 参数说明参见 :meth:`upload_media_image`。
        """

        uploaded = await _bound_client_method(self, "upload_media_image")(
            data=data,
            local_path=local_path,
            file_name=file_name,
            content_type=content_type,
            alt=alt,
            quota_policy=quota_policy,
            capacity_policy=capacity_policy,
        )
        send_markdown = _bound_client_method(self, "send_markdown")
        if force_verify_image_resource is None:
            return await send_markdown(target, uploaded.markdown, keyboard=keyboard)
        return await send_markdown(
            target,
            uploaded.markdown,
            keyboard=keyboard,
            force_verify_image_resource=force_verify_image_resource,
        )

    async def _upload_media(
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
    ) -> Mapping[str, Any]:
        service = Client._get_media_service(self)
        try:
            return await service.upload_media(
                target,
                file_type,
                url=url,
                file_data=file_data,
                data=data,
                local_path=local_path,
                file_name=file_name,
                srv_send_msg=srv_send_msg,
                on_progress=on_progress,
                force_chunked=force_chunked,
                require_raw_url=require_raw_url,
                max_upload_size=MAX_MEDIA_UPLOAD_SIZE,
                large_media_threshold=LARGE_MEDIA_THRESHOLD,
            )
        finally:
            Client._sync_media_service_attrs(self, service)

    async def send_media(
        self,
        target: ReplyTarget,
        file_type: Union[int, MediaFileType],
        *,
        url: Optional[str] = None,
        file_data: Optional[str] = None,
        data: Optional[bytes] = None,
        local_path: Optional[Union[str, Path]] = None,
        file_name: Optional[str] = None,
        content: Optional[str] = None,
        on_progress: Optional[ProgressCallback] = None,
    ) -> MediaSendResult:
        """上传媒体并用返回的 ``file_info`` 发送富媒体消息。"""

        upload = await _bound_client_method(self, "upload_media")(
            target,
            file_type,
            url=url,
            file_data=file_data,
            data=data,
            local_path=local_path,
            file_name=file_name,
            srv_send_msg=False,
            on_progress=on_progress,
        )
        file_info = upload.get("file_info") if isinstance(upload, Mapping) else None
        if not file_info:
            raise RuntimeError("媒体上传响应缺少 file_info")
        sent = await _bound_client_method(self, "send")(
            target,
            content=content,
            msg_type=MessageType.MEDIA,
            media={"file_info": file_info},
        )
        return MediaSendResult(upload=upload, message=sent)

    async def send_image(self, target: ReplyTarget, **kwargs) -> MediaSendResult:
        """上传并发送图片。"""

        return await _bound_client_method(self, "send_media")(target, MediaFileType.IMAGE, **kwargs)

    async def send_video(self, target: ReplyTarget, **kwargs) -> MediaSendResult:
        """上传并发送视频。"""

        return await _bound_client_method(self, "send_media")(target, MediaFileType.VIDEO, **kwargs)

    async def send_voice(self, target: ReplyTarget, **kwargs) -> MediaSendResult:
        """上传并发送语音。"""

        return await _bound_client_method(self, "send_media")(target, MediaFileType.VOICE, **kwargs)

    async def send_file(self, target: ReplyTarget, **kwargs) -> MediaSendResult:
        """上传并发送普通文件（需要机器人具备对应权限）。"""

        return await _bound_client_method(self, "send_media")(target, MediaFileType.FILE, **kwargs)

    @staticmethod
    def _validate_upload_size(size: int) -> None:
        MediaService.validate_upload_size(size, max_upload_size=MAX_MEDIA_UPLOAD_SIZE)

    @staticmethod
    def _validate_media_size(file_type: MediaFileType, size: int) -> None:
        MediaService.validate_media_size(file_type, size)

    @staticmethod
    def _validate_base64_upload(file_data: str) -> None:
        MediaService.decode_base64_upload(file_data, max_upload_size=MAX_MEDIA_UPLOAD_SIZE)

    @staticmethod
    def _decode_base64(file_data: str) -> bytes:
        return MediaService.decode_base64(file_data)

    @staticmethod
    def _decode_base64_upload(file_data: str) -> bytes:
        return MediaService.decode_base64_upload(file_data, max_upload_size=MAX_MEDIA_UPLOAD_SIZE)

    @staticmethod
    def _sanitize_media_file_name(file_name: str) -> str:
        return MediaService.sanitize_media_file_name(file_name)

    async def send_typing(self, target: ReplyTarget, duration_seconds: int = 60):
        """向 C2C 用户发送输入状态通知。"""

        sender = Client._get_message_sender(self)
        return await sender.send_typing(target, duration_seconds=duration_seconds)

    async def _notify_message_sent(self, result: Any, meta: Mapping[str, Any]) -> None:
        sender = Client._get_message_sender(self)
        await sender.notify_message_sent(result, meta)

    async def acknowledge_interaction(
        self,
        interaction: Union[str, Any],
        code: int = 0,
        data: Optional[Mapping[str, Any]] = None,
    ):
        """确认按钮等交互事件，支持传入交互 ID 字符串或带 ``id`` 属性的对象。"""

        interaction_id = interaction if isinstance(interaction, str) else getattr(interaction, "id", None)
        if not isinstance(interaction_id, str) or not interaction_id:
            raise ValueError("确认交互结果需要提供 interaction id")
        return await self.api.on_interaction_result(interaction_id, code, data)

    def open_stream(
        self,
        target: ReplyTarget,
        *,
        event_id: Optional[str] = None,
        throttle_ms: int = DEFAULT_STREAM_THROTTLE_MS,
        content_type: str = "markdown",
        is_wakeup: Optional[bool] = None,
    ) -> StreamSession:
        """为一条入站单聊消息创建 ``replace`` 模式流式回复会话。

        :param target: 单聊回复目标，必须包含入站消息的 ``message_id``。
        :param event_id: 可选事件 ID，省略时回退至 ``target.message_id``。
        :param throttle_ms: 节流间隔（毫秒），下限为 300 ms。
        :param content_type: 内容格式，支持 ``text`` 和 ``markdown``。
        :param is_wakeup: 是否为互动召回消息。
        :return: 新建的 :class:`~botpy.protocol.StreamSession` 实例。
        """

        sender = Client._get_message_sender(self)
        return sender.open_stream(
            target,
            event_id=event_id,
            throttle_ms=throttle_ms,
            content_type=content_type,
            is_wakeup=is_wakeup,
        )

    def _next_reply_sequence(self, message_id: Optional[str]) -> int:
        return Client._get_message_sender(self).next_reply_sequence(message_id)

    async def close(self) -> None:
        """关闭客户端关联的全部连接、事件任务与后台资源。"""

        if self._closed:
            return

        self._closed = True
        self._gateway_starting = False
        gateway_connection_created = getattr(self, "_gateway_connection_created", None)
        if gateway_connection_created is not None:
            gateway_connection_created.set()
        connection = getattr(self, "_connection", None)
        if connection is not None:
            connection.mark_closed()

        event_transport = getattr(self, "_event_transport", None)
        if event_transport is not None:
            try:
                await event_transport.close()
            except Exception as exc:
                _log.warning("[botpy] 关闭事件传输时发生异常：%s", exc)

        sender = getattr(self, "_message_sender", None)
        if sender is not None:
            sender.close()
        for stream_session in tuple(getattr(self, "_stream_sessions", ())):
            stream_session.cancel()

        websockets = getattr(self, "_websockets", None)
        if websockets:
            websocket_results = await asyncio.gather(
                *(websocket.close() for websocket in tuple(websockets)),
                return_exceptions=True,
            )
            websockets.clear()
            for result in websocket_results:
                if isinstance(result, BaseException):
                    _log.warning("[botpy] 关闭 WebSocket 时发生异常：%s", result)

        event_tasks = getattr(self, "_event_tasks", None)
        if event_tasks:
            current_task = asyncio.current_task()
            pending = [task for task in tuple(event_tasks) if task is not current_task and not task.done()]
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            for task in tuple(event_tasks):
                if task.done():
                    event_tasks.discard(task)

        session_store = getattr(self, "_session_store", None)
        if session_store is not None:
            try:
                await session_store.close()
            except Exception as exc:
                _log.warning("[botpy] 关闭 Gateway 会话存储失败：%s", exc)

        configuration = getattr(self, "configuration", None)
        if configuration is not None:
            await configuration.close()

        media_service = getattr(self, "_media_service", None)
        if media_service is not None:
            await media_service.aclose()
        else:
            registry = getattr(self, "_media_image_registry", None)
            if registry is not None:
                await registry.aclose()
            upload_cache = getattr(self, "_upload_cache", None)
            if upload_cache is not None:
                upload_cache.clear()

        await self.http.close()

    def is_closed(self) -> bool:
        return self._closed

    async def on_ready(self):
        pass

    async def on_error(self, event_method: str, *args: Any, **kwargs: Any) -> None:
        traceback.print_exc()

    async def on_message(self, message: InboundMessage) -> None:
        """接收跨 C2C、群聊、频道与频道私聊统一后的消息。"""

    async def on_message_context(self, context: MiddlewareContext) -> None:
        """接收包含中间件状态的统一消息上下文，默认转调 :meth:`on_message`。"""

        await self.on_message(context.message)

    async def on_raw_event(self, event: RawEvent) -> None:
        """接收所有 Gateway Dispatch 原始事件，包括 SDK 尚未内置模型的事件。"""

    async def on_interaction_context(self, context: InteractionContext) -> None:
        """接收统一交互事件上下文，同时保留 ``on_interaction_create`` 回调。"""

    async def _async_setup_hook(self) -> None:
        self._loop = asyncio.get_running_loop()

    def run(self, *args: Any, **kwargs: Any) -> None:
        """以阻塞方式启动并运行机器人客户端。

        该方法会在事件循环中持续运行直到退出。需要手动管理协程时，
        请在异步上下文中调用 :meth:`start`。
        """

        async def runner():
            async with self:
                await self.start(*args, **kwargs)

        try:
            if self._loop is not None and not self._loop.is_closed():
                self._loop.run_until_complete(runner())
            else:
                asyncio.run(runner())
        except KeyboardInterrupt:
            return

    async def start(self, appid: str, secret: str, ret_coro: bool = False) -> Optional[Coroutine]:
        """登录并启动机器人客户端。

        :param appid: 机器人应用 ID。
        :param secret: 机器人密钥。
        :param ret_coro: 是否返回后台运行协程对象，由调用方自行调度。
        :return: ``ret_coro`` 为 ``True`` 时返回运行协程对象，否则返回 ``None``。
        """
        if getattr(self, "_closed", False):
            raise RuntimeError("无法启动已关闭的 Client")
        self._loop = asyncio.get_running_loop()

        ensure_client = getattr(self.http, "ensure_http_client", None)
        shared_http_client = ensure_client() if callable(ensure_client) else getattr(self.http, "http_client", None)
        token = Token(
            appid,
            secret,
            base_url=self._token_base_url,
            user_agent=self._user_agent,
            ssl=self._ssl,
            proxy=getattr(self, "_proxy", None),
            http_client=shared_http_client,
        )
        self._appid = appid
        self.ret_coro = ret_coro

        use_gateway = self._transport_mode == "websocket"
        if use_gateway:
            self._gateway_starting = True
            self._gateway_connection_created.clear()
        try:
            await self._bot_login(token, use_gateway=use_gateway)
        except BaseException:
            if use_gateway:
                self._gateway_starting = False
                self._gateway_connection_created.set()
            raise

        if self._closed:
            raise RuntimeError("无法启动已关闭的 Client")

        if self._transport_mode == "webhook":
            from .protocol.transport.webhook import WebhookTransport

            self._event_transport = WebhookTransport(
                appid,
                secret,
                host=self._webhook_host,
                port=self._webhook_port,
                path=self._webhook_path,
                server=self._webhook_server,
                logger=_log,
                on_started=self._handle_transport_started,
                on_error=self._handle_transport_error,
            )

        return await self._transport_init()

    async def _bot_login(self, token: Token, *, use_gateway: bool = True) -> None:
        _log.info("[botpy] 正在登录机器人账号")

        user = await self.http.login(token)
        self._robot = Robot(user)
        transport_state = getattr(self, "_transport_state", None)
        if transport_state is not None:
            transport_state.robot = self._robot
        self._schedule_media_image_sync()

        if self.configuration.enabled:
            try:
                result = await self.configuration.sync()
                _log.info(
                    "[botpy] 声明式配置同步完成：menu_changed=%s，panels_created=%s，"
                    "panels_updated=%s，panel_targets_changed=%s",
                    result.menu_changed,
                    result.panels_created,
                    result.panels_updated,
                    result.panel_targets_changed,
                )
            except asyncio.CancelledError:
                await self.configuration.close()
                raise
            except Exception as exc:
                if self._config_sync_strict:
                    await self.http.close()
                    self._robot = None
                    if transport_state is not None:
                        transport_state.robot = None
                    raise
                _log.warning("[botpy] 声明式配置同步失败，客户端将继续启动：%s", exc)

        if not use_gateway:
            return

        self._ws_ap = await self.api.get_ws_url()
        if getattr(self, "_closed", False):
            raise RuntimeError("无法启动已关闭的 Client")

        gateway_transport = self._build_gateway_transport(token)
        await gateway_transport.prepare()
        self._event_transport = gateway_transport
        self._connection = gateway_transport.connection  # type: ignore[assignment]
        self._gateway_starting = False
        gateway_connection_created = getattr(self, "_gateway_connection_created", None)
        if gateway_connection_created is None:
            gateway_connection_created = asyncio.Event()
            self._gateway_connection_created = gateway_connection_created
        gateway_connection_created.set()

    def _build_gateway_transport(self, token: Token) -> GatewayTransport:
        from .gateway import BotWebSocket

        def _create_connection(*, max_async: int, connect: Callable, loop: asyncio.AbstractEventLoop):
            return ConnectionSession(
                max_async=max_async,
                connect=connect,
                dispatch=None,
                loop=loop,
                api=self.api,
            )

        return GatewayTransport(
            token,
            intents=getattr(self, "intents", 0),
            ws_url_provider=self.api.get_ws_url,
            ws_ap=self._ws_ap or None,
            session_store=getattr(self, "_session_store", None),
            ssl=getattr(self, "_ssl", None),
            proxy=getattr(self, "_proxy", None),
            session_interval=getattr(self, "_session_interval", 5.0),
            connection_factory=_create_connection,
            websocket_factory=BotWebSocket,
            logger=_log,
        )

    async def _transport_init(self) -> Optional[Coroutine]:
        if self._event_transport is None:
            raise RuntimeError("事件传输尚未初始化")
        coroutine = self._run_transport(self._event_transport)
        if self.ret_coro:
            return coroutine
        try:
            await coroutine
        except KeyboardInterrupt:
            _log.info("[botpy] 服务已响应中断信号停止")
            return None
        return None

    async def _run_transport(self, transport: EventTransport) -> None:
        await transport.start(self._dispatch_transport_event)
        if self._transport_mode == "websocket" and not self._closed:
            await self.close()
            _log.info("[botpy] 服务已意外停止")

    async def _handle_transport_started(self, info: Any) -> None:
        _log.info("[botpy] Webhook 事件传输已启动：%s", info)
        self._schedule_event(self.on_ready, "on_ready")

    async def _handle_transport_error(self, error: BaseException) -> None:
        self._schedule_event(self.on_error, "on_webhook_error", "webhook", error)

    async def _dispatch_transport_event(self, event: RawEvent) -> None:
        inbound = normalize_inbound_message(event)
        transport_state = getattr(self, "_transport_state", None)
        if transport_state is not None:
            transport_state.dispatch_raw_event(
                event,
                inbound=inbound,
                should_dispatch=self._has_legacy_handler,
            )
        await self._dispatch_normalized_event(event, inbound)

    def _has_legacy_handler(self, event: str) -> bool:
        if hasattr(self, "on_" + event):
            return True
        legacy_event = _LEGACY_EVENT_CALLBACKS.get(event)
        return bool(legacy_event and hasattr(self, f"on_{legacy_event}"))

    async def _create_gateway_session(self, token: Token, shard_id: int, shard_count: int) -> Session:
        return await build_gateway_session(
            token,
            intent=self.intents,
            url=self._ws_ap["url"],
            shard_id=shard_id,
            shard_count=shard_count,
            session_store=getattr(self, "_session_store", None),
            ssl=getattr(self, "_ssl", None),
            proxy=getattr(self, "_proxy", None),
            logger=_log,
        )

    async def bot_connect(self, session: Session) -> None:
        """启动单个分片的 WebSocket 会话并监听下行事件。

        连接断开时由重连策略判断是否保留 ``session_id``，再将待重连会话重新放回会话队列，
        由外层调度循环统一启动，避免递归重连导致调用栈增长。

        :param session: 分片会话配置对象。
        """
        if self._closed:
            return
        from .gateway import BotWebSocket

        _log.info("[botpy] 正在启动 Gateway 会话")

        client = BotWebSocket(session, self._connection)
        self._websockets.add(client)
        try:
            await client.start(self._dispatch_transport_event)
        except (Exception, KeyboardInterrupt, SystemExit) as exc:
            await client.on_error(exc)
        finally:
            self._websockets.discard(client)

    async def ws_raw_dispatch(self, event: RawEvent) -> None:
        """分发原始事件与统一入站消息回调。"""

        inbound = normalize_inbound_message(event)
        await Client._dispatch_normalized_event(self, event, inbound)

    async def _dispatch_normalized_event(self, event: RawEvent, inbound: Optional[InboundMessage]) -> None:
        if _has_custom_handler(self, "on_raw_event"):
            self._schedule_event(self.on_raw_event, "on_raw_event", event)
        if event.event_type.upper() == "INTERACTION_CREATE" and _has_custom_handler(self, "on_interaction_context"):
            context = InteractionContext(client=self, event=event)
            self._schedule_event(self.on_interaction_context, "on_interaction_context", context)
        if inbound is not None:
            if inbound.reply_target.scope in ("c2c", "group"):
                limiter = getattr(self, "_reply_limiter", None)
                if limiter is None:
                    limiter = ReplyLimiter()
                    self._reply_limiter = limiter
                register = getattr(limiter, "register_message", None)
                if callable(register):
                    register(inbound.id, inbound.reply_target.scope)
            middlewares = getattr(self, "_middlewares", ())
            has_message_handler = (
                middlewares
                or _has_custom_handler(self, "on_message")
                or _has_custom_handler(self, "on_message_context")
            )
            if has_message_handler:
                callback = getattr(self, "_run_message_pipeline", self.on_message)
                self._schedule_event(callback, "on_message", inbound)

    async def _run_message_pipeline(self, message: InboundMessage) -> None:
        context = create_middleware_context(self, message, _log)

        async def dispatch_message(current_context: MiddlewareContext, next_call: Any) -> None:
            await self.on_message_context(current_context)

        await run_middleware_chain((*self._middlewares, dispatch_message), context)

    def ws_dispatch(self, event: str, *args: Any, **kwargs: Any) -> None:
        """分发 WebSocket 下行事件至对应的 ``on_<event>`` 回调方法。"""
        _log.debug("[botpy] 调度事件：%s", event)
        method = "on_" + event

        if hasattr(self, method):
            coro = getattr(self, method)
            self._schedule_event(coro, method, *args, **kwargs)
        else:
            legacy_event = _LEGACY_EVENT_CALLBACKS.get(event)
            legacy_method = f"on_{legacy_event}" if legacy_event else None
            if legacy_method and hasattr(self, legacy_method):
                coro = getattr(self, legacy_method)
                self._schedule_event(coro, legacy_method, *args, **kwargs)
            else:
                _log.debug("[botpy] 事件未注册处理方法：%s", event)

    def _schedule_event(
        self,
        coro: Callable[..., Coroutine[Any, Any, Any]],
        event_name: str,
        *args: Any,
        **kwargs: Any,
    ) -> asyncio.Task:
        wrapped = self._run_event(coro, event_name, *args, **kwargs)
        active_loop = self._loop if self._loop is not None else asyncio.get_running_loop()
        task = active_loop.create_task(wrapped, name=f"[botpy] {event_name}")
        tasks = getattr(self, "_event_tasks", None)
        if tasks is None:
            tasks = set()
            self._event_tasks = tasks
        tasks.add(task)
        task.add_done_callback(self._on_event_task_done)
        return task

    def _on_event_task_done(self, task: asyncio.Task) -> None:
        tasks = getattr(self, "_event_tasks", None)
        if tasks is not None:
            tasks.discard(task)
        if task.cancelled():
            return
        try:
            exc = task.exception()
        except asyncio.CancelledError:
            return
        if exc is not None:
            _log.error("[botpy] 事件任务未捕获异常：%s", exc, exc_info=exc)

    async def _run_event(
        self,
        coro: Callable[..., Coroutine[Any, Any, Any]],
        event_name: str,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        try:
            _log.debug("[botpy] 执行事件回调：%s", event_name)
            await coro(*args, **kwargs)
        except asyncio.CancelledError:
            pass
        except Exception:
            try:
                await self.on_error(event_name, *args, **kwargs)
            except asyncio.CancelledError:
                pass
