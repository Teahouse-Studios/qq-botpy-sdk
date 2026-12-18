# -*- coding: utf-8 -*-
"""Client 分组配置数据类定义与校验函数。"""

from dataclasses import dataclass
import math
from typing import Any, Callable, Iterable, List, Literal, Mapping, Optional, Tuple, Union

from ..middleware import Middleware
from ..protocol.constants import DEFAULT_API_BASE_URL
from ..protocol.media_image import MediaImageCapacityPolicy, MediaImageQuotaPolicy
from ..protocol.proxy import ProxyConfig, normalize_proxy
from ..protocol.reply import ReplyLimiter
from ..protocol.send_policy import MessageSendPolicy
from ..protocol.session import SessionStore
from ..protocol.transport.base import EventTransport
from ..protocol.upload_cache import UploadCache

GatewayReadyPolicy = Literal["shard", "any", "all"]
VALID_GATEWAY_READY_POLICIES = frozenset({"shard", "any", "all"})


def validate_gateway_send_timeout(value: Optional[float]) -> Optional[float]:
    """校验 Gateway 重连等待超时时间。"""

    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ValueError("gateway_send_timeout 必须为非负有限数值或 None")
    try:
        numeric = float(value)
    except OverflowError as exc:
        raise ValueError("gateway_send_timeout 必须为非负有限数值或 None") from exc
    if not math.isfinite(numeric):
        raise ValueError("gateway_send_timeout 必须为非负有限数值或 None")
    return numeric


def validate_gateway_ready_policy(value: str) -> GatewayReadyPolicy:
    """校验出站消息的 Gateway 分片就绪检查策略。"""

    if not isinstance(value, str):
        raise TypeError("gateway_ready_policy 必须为字符串")
    normalized = value.lower()
    if normalized not in VALID_GATEWAY_READY_POLICIES:
        raise ValueError("gateway_ready_policy 必须为 'shard'、'any' 或 'all'")
    return normalized  # type: ignore[return-value]


@dataclass(frozen=True)
class TransportConfig:
    """客户端网络与事件传输分组配置。"""

    mode: Union[str, EventTransport] = "websocket"
    timeout: float = 5
    is_sandbox: bool = False
    base_url: Optional[str] = None
    token_base_url: str = DEFAULT_API_BASE_URL
    user_agent: str = "qq-botpy"
    ssl: Any = None
    proxy: Optional[ProxyConfig] = None
    rate_limit: Union[bool, Any, None] = None
    http_client: Optional[Any] = None
    webhook_host: str = "0.0.0.0"
    webhook_port: int = 8080
    webhook_path: str = "/"
    webhook_server: Optional[Any] = None
    gateway_send_timeout: Optional[float] = 30.0
    gateway_ready_policy: GatewayReadyPolicy = "shard"

    def __post_init__(self) -> None:
        if isinstance(self.mode, str):
            normalized_mode = self.mode.lower()
            if normalized_mode not in ("websocket", "webhook"):
                raise ValueError("transport 必须为 'websocket'、'webhook' 或 EventTransport 实例")
            object.__setattr__(self, "mode", normalized_mode)
        elif not isinstance(self.mode, EventTransport):
            raise TypeError("transport 必须为字符串或 EventTransport 实例")

        object.__setattr__(self, "gateway_send_timeout", validate_gateway_send_timeout(self.gateway_send_timeout))
        object.__setattr__(self, "gateway_ready_policy", validate_gateway_ready_policy(self.gateway_ready_policy))
        object.__setattr__(self, "proxy", normalize_proxy(self.proxy))


@dataclass(frozen=True)
class MediaConfig:
    """客户端媒体上传与素材图片管理分组配置。"""

    upload_cache: Optional[UploadCache] = None
    quota_policy: Optional[MediaImageQuotaPolicy] = None
    capacity_policy: Optional[MediaImageCapacityPolicy] = None

    def __post_init__(self) -> None:
        if self.quota_policy is not None and not isinstance(self.quota_policy, MediaImageQuotaPolicy):
            raise TypeError("media_image_quota_policy 必须为 MediaImageQuotaPolicy 实例或 None")
        if self.capacity_policy is not None and not isinstance(self.capacity_policy, MediaImageCapacityPolicy):
            raise TypeError("media_image_capacity_policy 必须为 MediaImageCapacityPolicy 实例或 None")


@dataclass(frozen=True)
class PolicyConfig:
    """客户端消息发送策略、中间件与声明式配置分组选项。"""

    markdown_support: bool = False
    reply_limiter: Optional[ReplyLimiter] = None
    send_policy: Optional[MessageSendPolicy] = None
    on_message_sent: Optional[Callable[[str, Mapping[str, Any]], Any]] = None
    middlewares: Tuple[Middleware, ...] = ()
    menu: Optional[Any] = None
    panels: Tuple[Any, ...] = ()
    config_sync_strict: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.markdown_support, bool):
            raise TypeError("markdown_support 必须为布尔值")
        if not isinstance(self.config_sync_strict, bool):
            raise TypeError("config_sync_strict 必须为布尔值")
        if self.on_message_sent is not None and not callable(self.on_message_sent):
            raise TypeError("on_message_sent 必须为可调用对象")
        middlewares_tuple = tuple(self.middlewares or ())
        if not all(callable(middleware) for middleware in middlewares_tuple):
            raise TypeError("middleware 必须为可调用对象")
        object.__setattr__(self, "middlewares", middlewares_tuple)
        panels_iterable: Iterable[Any] = self.panels or ()
        object.__setattr__(self, "panels", tuple(panels_iterable))


@dataclass(frozen=True)
class SessionConfig:
    """客户端 Gateway 会话恢复与分片启动分组配置。"""

    session_store: Optional[SessionStore] = None
    session_interval: float = 5.0

    def __post_init__(self) -> None:
        if (
            isinstance(self.session_interval, bool)
            or not isinstance(self.session_interval, (int, float))
            or self.session_interval < 0
            or not math.isfinite(float(self.session_interval))
        ):
            raise ValueError("session_interval 必须为非负有限数值")
        object.__setattr__(self, "session_interval", float(self.session_interval))


@dataclass(frozen=True)
class LoggingConfig:
    """客户端日志初始化分组配置。"""

    config: Optional[Union[str, dict]] = None
    format: Optional[str] = None
    level: Optional[int] = None
    bot_log: Optional[bool] = True
    ext_handlers: Union[dict, List[dict], bool] = False
    loguru_logger: Any = None


__all__ = (
    "GatewayReadyPolicy",
    "LoggingConfig",
    "MediaConfig",
    "PolicyConfig",
    "SessionConfig",
    "TransportConfig",
    "VALID_GATEWAY_READY_POLICIES",
    "validate_gateway_ready_policy",
    "validate_gateway_send_timeout",
)
