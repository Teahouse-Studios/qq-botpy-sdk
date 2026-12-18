import asyncio
import time
from typing import (
    TYPE_CHECKING,
    Any,
    Awaitable,
    Callable,
    Dict,
    Iterable,
    Optional,
    Protocol,
    TypeVar,
    Union,
    runtime_checkable,
)

from .._internal.async_utils import maybe_await
from ..protocol.models import InboundMessage, ReplyTarget

if TYPE_CHECKING:
    from .commands import ParsedCommand
    from .conversation import HistoryEntry, ResolvedQuote
    from .policy import MentionDecision


NextCallable = Callable[[], Awaitable[None]]
MiddlewareResult = Union[Awaitable[None], None]
Middleware = Callable[["MiddlewareContext", NextCallable], MiddlewareResult]
T = TypeVar("T")


@runtime_checkable
class ClientProtocol(Protocol):
    """中间件访问客户端属性时的最小公开接口定义。"""

    @property
    def app_id(self) -> Optional[str]: ...


def resolve_client_app_id(client: Any) -> Optional[str]:
    """优先从公开属性 ``app_id`` 读取机器人标识，未提供时回退读取旧属性 ``_appid``。

    :param client: 客户端实例或兼容测试模拟对象。
    :return: 非空机器人标识字符串，未配置时返回 ``None``。
    """

    app_id = getattr(client, "app_id", None)
    if app_id:
        return str(app_id)
    legacy = getattr(client, "_appid", None)
    if legacy:
        return str(legacy)
    return None


class MiddlewareContext:
    """单条统一入站消息在中间件执行流程中的上下文。"""

    def __init__(self, client: Any, message: InboundMessage, logger: Any) -> None:
        self.client = client
        self.message = message
        self.state: Dict[str, Any] = {}
        self.logger = logger
        self.received_at = time.time_ns() // 1_000_000
        self.normalized_text: Optional[str] = None
        self.command: Optional["ParsedCommand"] = None
        self.history: Optional[list["HistoryEntry"]] = None
        self.quote: Optional["ResolvedQuote"] = None
        self.mention: Optional["MentionDecision"] = None
        self.envelope: Optional[str] = None
        self._stopped = False
        self._stop_reason: Optional[str] = None
        self._aborted = False
        self._abort_event: Optional[asyncio.Event] = None

    @property
    def reply_target(self) -> ReplyTarget:
        return self.message.reply_target

    @property
    def bot(self) -> Any:
        """当前 Client 的别名，便于中间件调用机器人 API。"""

        return self.client

    @property
    def log(self) -> Any:
        return self.logger

    @property
    def stopped(self) -> bool:
        return self._stopped

    @property
    def stop_reason(self) -> Optional[str]:
        return self._stop_reason

    @property
    def abort_event(self) -> asyncio.Event:
        """中止时设置为已触发状态，耗时任务可监听该事件以停止执行。"""

        if self._abort_event is None:
            self._abort_event = asyncio.Event()
            if self._aborted:
                self._abort_event.set()
        return self._abort_event

    @property
    def aborted(self) -> bool:
        return self._aborted

    def stop(self, reason: Optional[str] = None) -> None:
        self._stopped = True
        self._stop_reason = reason

    def abort(self, reason: Optional[str] = None) -> None:
        self._aborted = True
        if self._abort_event is not None:
            self._abort_event.set()
        self.stop(reason or "aborted")


def create_middleware_context(client: Any, message: InboundMessage, logger: Any) -> MiddlewareContext:
    return MiddlewareContext(client=client, message=message, logger=logger)


async def run_middleware_chain(
    middlewares: Iterable[Middleware],
    context: MiddlewareContext,
) -> bool:
    """按 Koa 风格运行中间件，阻止重复调用同一个 ``next()``。"""

    chain = tuple(middlewares)
    index = -1

    async def dispatch(position: int) -> None:
        nonlocal index
        if position <= index:
            raise RuntimeError("next() called multiple times")
        index = position
        if context.stopped or position >= len(chain):
            return

        await maybe_await(chain[position](context, lambda: dispatch(position + 1)))

    await dispatch(0)
    return not context.stopped


def resolve_policy(
    context: MiddlewareContext,
    path: str,
    explicit: Optional[T],
    default: T,
) -> T:
    """按明确传入的配置、``context.state["policy"]`` 与默认值的优先级解析策略。"""

    if explicit is not None:
        return explicit

    value: Any = context.state.get("policy")
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return default
        value = value[key]
    return default if value is None else value
