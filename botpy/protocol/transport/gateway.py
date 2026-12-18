# -*- coding: utf-8 -*-
"""WebSocket Gateway 统一事件传输与分片连接池实现。"""

import asyncio
from collections import OrderedDict
import inspect
import json
import logging
from typing import Any, Awaitable, Callable, Dict, List, Mapping, MutableMapping, Optional, Set, Tuple, Union

import httpx

from ..._internal.logging import get_logger
from ...types import gateway
from ...types.session import Session, ShardConfig, TokenProtocol
from ..events import parse_gateway_event
from ..models import RawEvent, SessionState
from ..proxy import describe_proxy
from ..reconnect import CloseAction, ReconnectPolicy
from ..session import SessionStore
from .base import EventHandler

_log = get_logger("botpy")

# 目标与分片映射缓存的最大条目数量，防止多群与多用户场景下无限增长。
MAX_TARGET_SHARD_CACHE = 20_000

_SHARD_TARGET_EVENTS: Dict[str, Tuple[str, str, bool]] = {
    "C2C_MESSAGE_CREATE": ("c2c", "user_openid", True),
    "GROUP_AT_MESSAGE_CREATE": ("group", "group_openid", False),
    "GROUP_MESSAGE_CREATE": ("group", "group_openid", False),
    "AT_MESSAGE_CREATE": ("channel", "channel_id", False),
    "MESSAGE_CREATE": ("channel", "channel_id", False),
    "DIRECT_MESSAGE_CREATE": ("dm", "guild_id", False),
    "INTERACTION_CREATE": ("", "", False),
}


def _summarize_gateway_message(message: Any) -> str:
    if isinstance(message, Mapping):
        payload: Any = message
    else:
        if isinstance(message, bytes):
            message = message.decode("utf-8", errors="replace")
        if not isinstance(message, str):
            return f"<{type(message).__name__}>"
        try:
            payload = json.loads(message)
        except (TypeError, ValueError):
            return f"<{len(message)} chars>"
    if not isinstance(payload, Mapping):
        return f"<{type(payload).__name__}>"
    data = payload.get("d")
    if isinstance(data, Mapping):
        data = dict(data)
        if "token" in data:
            data["token"] = "<redacted>"
        payload = dict(payload)
        payload["d"] = data
    summary = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return summary[:512] + ("..." if len(summary) > 512 else "")


def _extract_event_target(event_type: str, data: Any) -> Optional[Tuple[str, str]]:
    if not isinstance(data, Mapping):
        return None
    upper = event_type.upper()
    if upper == "INTERACTION_CREATE":
        if data.get("group_openid"):
            return ("group", str(data["group_openid"]))
        if data.get("user_openid"):
            return ("c2c", str(data["user_openid"]))
        if data.get("channel_id"):
            return ("channel", str(data["channel_id"]))
        if data.get("guild_id"):
            return ("dm", str(data["guild_id"]))
        return None
    spec = _SHARD_TARGET_EVENTS.get(upper)
    if spec is None:
        return None
    scope, field_name, from_author = spec
    if not scope:
        return None
    if from_author:
        author = data.get("author")
        value = author.get(field_name) if isinstance(author, Mapping) else None
    else:
        value = data.get(field_name)
    if value is None:
        return None
    target_id = str(value)
    return (scope, target_id) if target_id else None


class GatewayShardPool:
    """Gateway 分片连接会话池，负责分片启动、重连调度与分片级就绪状态维护。"""

    def __init__(
        self,
        max_async: int,
        connect: Callable[[Any], Awaitable[Any]],
        *,
        loop: Optional[asyncio.AbstractEventLoop] = None,
    ) -> None:
        self._connect = connect
        self._max_async = max_async
        self._loop: Optional[asyncio.AbstractEventLoop] = loop
        self.parser: Dict[str, Callable[[dict], None]] = {}
        self._session_list: List[Tuple[Any, bool]] = []
        self._registered_shards: Set[int] = set()
        self._ready_shards: Set[int] = set()
        self._shard_count: Optional[int] = None
        self._gateway_owners: Dict[int, object] = {}
        self._gateway_ready = asyncio.Event()
        self._any_shard_ready = asyncio.Event()
        self._shard_ready_events: Dict[int, asyncio.Event] = {}
        self._target_shards: "OrderedDict[Tuple[str, str], int]" = OrderedDict()
        self._closed = False
        self._running_tasks: Set[asyncio.Task] = set()

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        """返回当前分片连接池绑定的事件循环。"""

        if self._loop is not None:
            return self._loop
        return asyncio.get_running_loop()

    @loop.setter
    def loop(self, value: Optional[asyncio.AbstractEventLoop]) -> None:
        self._loop = value

    async def _sleep(self, delay: float) -> None:
        await asyncio.sleep(delay)

    async def multi_run(self, session_interval: float = 5) -> None:
        """按并发配额分批启动所有分片连接，并持续调度重连会话。"""

        if len(self._session_list) == 0:
            return
        max_async = max(1, self._max_async)
        running: Set[asyncio.Task] = set()
        active_loop = self._loop or asyncio.get_running_loop()
        self._loop = active_loop

        try:
            # 连接任务通常长期运行，使用 FIRST_COMPLETED 可在单个分片断开时立即处理重新入队的会话。
            while self._session_list or running:
                while self._session_list:
                    batch = []
                    for _ in range(min(max_async, len(self._session_list))):
                        batch.append(self._session_list.pop(0))

                    _log.info("[botpy] 最大并发连接数：%s，启动会话数：%s", max_async, len(batch))
                    for current_session, _is_reconnect in batch:
                        if self._closed:
                            break
                        task = active_loop.create_task(self._runner(current_session))
                        running.add(task)
                        self._running_tasks.add(task)

                    # 网关限制单位时间内的会话启动次数，因此按批次间隔等待。
                    if self._session_list and session_interval > 0:
                        await self._sleep(session_interval)

                if not running:
                    continue

                done, running = await asyncio.wait(
                    running,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in done:
                    self._running_tasks.discard(task)
                    # 读取结果，避免任务异常被静默丢弃。
                    if not task.cancelled():
                        task.result()

                has_initial_session = any(not is_reconnect for _session, is_reconnect in self._session_list)
                if self._session_list and has_initial_session and session_interval > 0:
                    await self._sleep(session_interval)
        finally:
            for task in running:
                if not task.done():
                    task.cancel()
            if running:
                await asyncio.gather(*running, return_exceptions=True)
            self._running_tasks.difference_update(running)

    async def _runner(self, current_session: Any) -> None:
        await self._connect(current_session)

    def add(self, _session: Any, *, is_reconnect: bool = False) -> None:
        """将分片会话加入待启动队列，并记录其所属分片编号。"""

        if self._closed:
            return
        shard_id, shard_count = self._shard_identity(_session)
        if shard_count is not None:
            self._shard_count = shard_count
            self._registered_shards.update(range(shard_count))
        elif shard_id is not None:
            self._registered_shards.add(shard_id)
        self._session_list.append((_session, is_reconnect))

    @property
    def is_ready(self) -> bool:
        """返回所有已注册 Gateway 分片是否均已就绪。"""

        return not self._closed and self._gateway_ready.is_set()

    @property
    def has_ready_shard(self) -> bool:
        """返回是否存在至少 1 个处于就绪状态的 Gateway 分片。"""

        return not self._closed and bool(self._ready_shards)

    @property
    def ready_shards(self) -> frozenset[int]:
        """返回当前就绪分片编号集合。"""

        return frozenset(self._ready_shards)

    @property
    def registered_shards(self) -> frozenset[int]:
        """返回已注册分片编号集合。"""

        return frozenset(self._registered_shards)

    def is_shard_ready(self, shard_id: Optional[int] = None) -> bool:
        """检查指定分片是否就绪，未指定分片时检查是否存在至少 1 个健康分片。"""

        if self._closed:
            return False
        if shard_id is None:
            return bool(self._ready_shards)
        return shard_id in self._ready_shards

    def record_target_shard(self, scope: str, target_id: str, shard_id: int) -> None:
        """记录消息目标所属的分片编号，供出站发送按分片粒度检查就绪状态。"""

        if not scope or not target_id or isinstance(shard_id, bool) or not isinstance(shard_id, int) or shard_id < 0:
            return
        key = (scope, target_id)
        self._target_shards[key] = shard_id
        self._target_shards.move_to_end(key)
        while len(self._target_shards) > MAX_TARGET_SHARD_CACHE:
            self._target_shards.popitem(last=False)

    def resolve_shard_id(self, scope: Optional[str] = None, target_id: Optional[str] = None) -> Optional[int]:
        """根据目标场景与标识解析对应的分片编号，未知时返回 ``None``。"""

        if scope and target_id:
            recorded = self._target_shards.get((scope, target_id))
            if recorded is not None:
                return recorded
            if scope in ("dm", "guild") and self._shard_count and target_id.isdigit():
                return (int(target_id) >> 22) % self._shard_count
        return None

    def is_target_ready(
        self,
        scope: Optional[str] = None,
        target_id: Optional[str] = None,
        *,
        policy: str = "shard",
    ) -> bool:
        """按指定策略判断出站目标对应的 Gateway 分片是否可用。

        :param scope: 目标场景，例如 ``c2c``、``group``、``channel`` 或 ``dm``。
        :param target_id: 目标标识，例如用户 openid、群 openid 或子频道 ID。
        :param policy: 就绪检查策略，支持 ``shard``、``any`` 和 ``all``。
        :return: 目标允许立即发送消息时返回 ``True``。
        """

        if self._closed:
            return False
        if policy == "all":
            return self.is_ready
        if policy == "any":
            return self.has_ready_shard
        shard_id = self.resolve_shard_id(scope, target_id)
        if shard_id is not None:
            return self.is_shard_ready(shard_id)
        return self.has_ready_shard

    def _get_shard_ready_event(self, shard_id: int) -> asyncio.Event:
        event = self._shard_ready_events.get(shard_id)
        if event is None:
            event = asyncio.Event()
            if shard_id in self._ready_shards or self._closed:
                event.set()
            self._shard_ready_events[shard_id] = event
        return event

    def claim_gateway(self, _session: Any, owner: object) -> bool:
        """将分片所有权绑定至最新的 WebSocket 连接，忽略旧连接的迟到回调。"""

        shard_id, _ = self._shard_identity(_session)
        if shard_id is None or self._closed:
            return False
        self._gateway_owners[shard_id] = owner
        self._ready_shards.discard(shard_id)
        self._get_shard_ready_event(shard_id).clear()
        if not self._ready_shards:
            self._any_shard_ready.clear()
        self._gateway_ready.clear()
        return True

    def mark_ready(self, _session: Any, *, owner: Optional[object] = None) -> bool:
        """将指定分片标记为就绪状态。"""

        shard_id, shard_count = self._shard_identity(_session)
        if shard_id is None or self._closed or not self._is_current_owner(shard_id, owner):
            return False
        if shard_count is not None:
            self._shard_count = shard_count
        self._registered_shards.add(shard_id)
        self._ready_shards.add(shard_id)
        self._get_shard_ready_event(shard_id).set()
        self._any_shard_ready.set()
        if self._registered_shards.issubset(self._ready_shards):
            self._gateway_ready.set()
        return True

    def mark_disconnected(self, _session: Any, *, owner: Optional[object] = None) -> bool:
        """将指定分片标记为已断开，不影响其他健康分片的就绪状态。"""

        shard_id, _ = self._shard_identity(_session)
        if shard_id is None or not self._is_current_owner(shard_id, owner):
            return False
        self._ready_shards.discard(shard_id)
        if not self._closed:
            self._get_shard_ready_event(shard_id).clear()
            if not self._ready_shards:
                self._any_shard_ready.clear()
            self._gateway_ready.clear()
        return True

    def is_gateway_owner(self, _session: Any, owner: object) -> bool:
        """返回 ``owner`` 当前是否为该 Gateway 分片的有效连接。"""

        shard_id, _ = self._shard_identity(_session)
        return shard_id is not None and not self._closed and self._is_current_owner(shard_id, owner)

    def mark_closed(self) -> None:
        """关闭连接池并终止所有就绪等待。"""

        self._closed = True
        self._ready_shards.clear()
        self._session_list.clear()
        current_task = asyncio.current_task()
        for task in tuple(self._running_tasks):
            if task is not current_task and not task.done():
                task.cancel()
        # 唤醒所有等待中的出站发送协程，由等待方依据 _closed 状态抛出异常。
        self._gateway_ready.set()
        self._any_shard_ready.set()
        for event in self._shard_ready_events.values():
            event.set()

    async def wait_until_ready(
        self,
        timeout: Optional[float] = None,
        *,
        shard_id: Optional[int] = None,
        require_all: Optional[bool] = None,
    ) -> None:
        """等待 Gateway 分片就绪。

        :param timeout: 最长等待秒数，``None`` 表示持续等待。
        :param shard_id: 指定等待的单个分片编号。
        :param require_all: 未指定 ``shard_id`` 时是否要求全部分片就绪，默认为 ``True``。
        :raises RuntimeError: 连接池已关闭时抛出。
        :raises asyncio.TimeoutError: 等待超时时抛出。
        """

        deadline = None if timeout is None else asyncio.get_running_loop().time() + timeout
        if shard_id is not None:
            wait_event = self._get_shard_ready_event(shard_id)

            def is_satisfied() -> bool:
                return self.is_shard_ready(shard_id)

        elif require_all is False:
            wait_event = self._any_shard_ready

            def is_satisfied() -> bool:
                return self.has_ready_shard

        else:
            wait_event = self._gateway_ready

            def is_satisfied() -> bool:
                return self.is_ready

        while not is_satisfied():
            if self._closed:
                raise RuntimeError("Gateway 连接已关闭")
            if deadline is None:
                await wait_event.wait()
                continue
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise asyncio.TimeoutError
            await asyncio.wait_for(wait_event.wait(), timeout=remaining)

    async def wait_until_shard_ready(
        self,
        shard_id: Optional[int] = None,
        *,
        timeout: Optional[float] = None,
    ) -> None:
        """等待指定分片就绪，未指定分片时等待任意 1 个健康分片就绪。"""

        if shard_id is not None:
            await self.wait_until_ready(timeout=timeout, shard_id=shard_id)
        else:
            await self.wait_until_ready(timeout=timeout, require_all=False)

    async def wait_until_target_ready(
        self,
        scope: Optional[str] = None,
        target_id: Optional[str] = None,
        *,
        timeout: Optional[float] = None,
        policy: str = "shard",
    ) -> None:
        """按指定策略等待出站目标所需的 Gateway 分片就绪。"""

        if policy == "all":
            await self.wait_until_ready(timeout=timeout, require_all=True)
            return
        if policy == "any":
            await self.wait_until_ready(timeout=timeout, require_all=False)
            return
        shard_id = self.resolve_shard_id(scope, target_id)
        await self.wait_until_shard_ready(shard_id, timeout=timeout)

    def _is_current_owner(self, shard_id: int, owner: Optional[object]) -> bool:
        return owner is None or self._gateway_owners.get(shard_id) is owner

    @staticmethod
    def _shard_identity(_session: Any) -> Tuple[Optional[int], Optional[int]]:
        if isinstance(_session, Session):
            shards = _session.shards
            shard_id = shards.shard_id if isinstance(shards, ShardConfig) else shards.get("shard_id")
            shard_count = shards.shard_count if isinstance(shards, ShardConfig) else shards.get("shard_count")
        elif isinstance(_session, Mapping):
            shards = _session.get("shards")
            if not isinstance(shards, Mapping):
                return None, None
            shard_id = shards.get("shard_id")
            shard_count = shards.get("shard_count")
        else:
            return None, None
        if isinstance(shard_id, bool) or not isinstance(shard_id, int) or shard_id < 0:
            shard_id = None
        if isinstance(shard_count, bool) or not isinstance(shard_count, int) or shard_count <= 0:
            shard_count = None
        return shard_id, shard_count


class GatewayWebSocket:
    """机器人的 WebSocket 客户端实现。

    Gateway 操作码说明：

    - ``0`` Dispatch（接收）：服务端推送事件消息。
    - ``1`` Heartbeat（发送/接收）：客户端或服务端发送心跳。
    - ``2`` Identify（发送）：客户端发送鉴权信息。
    - ``6`` Resume（发送）：客户端恢复既有连接。
    - ``7`` Reconnect（接收）：服务端通知客户端重新连接。
    - ``9`` Invalid Session（接收）：Identify 或 Resume 参数无效时由服务端返回。
    - ``10`` Hello（接收）：客户端与网关建立 WebSocket 连接后收到的首条消息。
    - ``11`` Heartbeat ACK（接收）：服务端确认心跳成功时返回。
    """

    WS_DISPATCH_EVENT = 0
    WS_HEARTBEAT = 1
    WS_IDENTITY = 2
    WS_RESUME = 6
    WS_RECONNECT = 7
    WS_INVALID_SESSION = 9
    WS_HELLO = 10
    WS_HEARTBEAT_ACK = 11
    DEFAULT_HEARTBEAT_INTERVAL = 45.0

    def __init__(self, session: Union[Session, MutableMapping[str, Any]], _connection: Any) -> None:
        # `httpx-ws` 的 WebSocket 对象独立于 httpx 响应类型，此处保持 `Any` 类型以兼容测试模拟对象。
        self._conn: Optional[Any] = None
        self._session = session
        self._connection = _connection
        self._parser = getattr(_connection, "parser", {})
        self._can_reconnect = True
        self._reconnect_queued = False
        self._heartbeat_interval = self.DEFAULT_HEARTBEAT_INTERVAL
        self._heartbeat_acknowledged = True
        self._heartbeat_task: Optional[asyncio.Task] = None
        self._event_handler: Optional[EventHandler] = None
        self._closing = False
        self._sleep = asyncio.sleep
        self._reconnect_wait_task: Optional[asyncio.Task] = None
        self._gateway_access_token: Optional[str] = None
        claim_gateway = getattr(self._connection, "claim_gateway", None)
        if claim_gateway is not None:
            claim_gateway(self._session, self)
        reconnect_policy = self._session.get("reconnect_policy")
        if not isinstance(reconnect_policy, ReconnectPolicy):
            reconnect_policy = ReconnectPolicy()
            self._session["reconnect_policy"] = reconnect_policy
        self._reconnect_policy = reconnect_policy

    async def on_error(self, exception: BaseException) -> None:
        if self._closing:
            return
        _log.error("[botpy] WebSocket 连接异常：%s，连接对象：%s", exception, self._conn)
        self._stop_heartbeat()
        if self._conn is None or self._ws_is_closed(self._conn):
            if self._mark_disconnected():
                await self._queue_reconnect()

    async def on_closed(self, close_status_code: Any, close_msg: Any) -> None:
        if not self._mark_disconnected():
            self._stop_heartbeat()
            _log.debug("[botpy] 忽略已被替换的 Gateway 连接关闭回调")
            return
        _log.info("[botpy] Gateway 连接已关闭，返回码：%s，返回信息：%s", close_status_code, close_msg)
        # 检测到心跳超时的任务可能已持有延迟重连流程，重复的关闭帧不得在会话重新入队前取消该任务。
        if self._reconnect_queued:
            return
        self._stop_heartbeat()
        if self._closing:
            return

        action = self._reconnect_policy.handle_close(close_status_code)
        if not self._can_reconnect:
            action = CloseAction(
                should_reconnect=True,
                clear_session=True,
                reason="不允许恢复会话",
            )

        if action.refresh_token:
            _log.info("[botpy] Gateway 要求刷新访问令牌：%s", action.reason)
            self._clear_rejected_access_token()
        if action.clear_session:
            _log.info("[botpy] Gateway 会话已清理：%s", action.reason)
            self._session["session_id"] = ""
            self._session["last_seq"] = None
            await self._clear_persisted_session()
        if action.fatal:
            _log.error("[botpy] Gateway 发生致命关闭，停止重连：%s", action.reason)
            return
        if action.should_reconnect:
            await self._queue_reconnect(action.reconnect_delay)

    async def _queue_reconnect(self, custom_delay: Optional[float] = None) -> None:
        # 确保同一个 WebSocket 实例仅被放回重连队列一次。
        if self._closing or self._reconnect_queued:
            return
        self._reconnect_queued = True
        delay = self._reconnect_policy.next_delay(custom_delay)
        if delay is None:
            _log.error("[botpy] Gateway 重连次数已耗尽")
            return
        _log.info("[botpy] %.1f 秒后发起第 %s 次 Gateway 重连", delay, self._reconnect_policy.attempts)
        if delay > 0:
            self._reconnect_wait_task = asyncio.create_task(self._sleep(delay))
            try:
                await self._reconnect_wait_task
            except asyncio.CancelledError:
                return
            finally:
                self._reconnect_wait_task = None
        if not self._closing:
            self._connection.add(self._session, is_reconnect=True)

    def _stop_heartbeat(self) -> None:
        task = self._heartbeat_task
        self._heartbeat_task = None
        if task and task is not asyncio.current_task() and not task.done():
            task.cancel()

    async def _close_for_reconnect(self, reason: str, can_resume: bool) -> None:
        self._can_reconnect = can_resume
        self._mark_disconnected()
        if self._conn is not None and not self._ws_is_closed(self._conn):
            await self._close_ws(self._conn, 4000, reason)
        await self.on_closed(4000, reason)

    async def start(self, handler: EventHandler) -> None:
        """作为 EventTransport 启动，同时兼容既有事件解析与分发。"""

        self._event_handler = handler
        self._closing = False
        await self.ws_connect()

    async def close(self) -> None:
        """停止当前传输并取消后续重连。"""

        self._closing = True
        self._can_reconnect = False
        self._mark_disconnected()
        self._stop_heartbeat()
        reconnect_wait_task = self._reconnect_wait_task
        if reconnect_wait_task and reconnect_wait_task is not asyncio.current_task():
            reconnect_wait_task.cancel()
        if self._conn is not None and not self._ws_is_closed(self._conn):
            await self._close_ws(self._conn, 1000, "client closing")

    async def on_message(self, ws: Any, message: Any) -> None:
        try:
            msg = json.loads(message)
        except (TypeError, ValueError):
            if _log.isEnabledFor(logging.DEBUG):
                _log.debug("[botpy] 接收 Gateway 消息：%s", _summarize_gateway_message(message))
            raise
        if not isinstance(msg, dict):
            if _log.isEnabledFor(logging.DEBUG):
                _log.debug("[botpy] 接收 Gateway 消息：%s", _summarize_gateway_message(msg))
            raise ValueError("Gateway 消息体必须为 JSON 对象")
        if _log.isEnabledFor(logging.DEBUG):
            _log.debug(
                "[botpy] 接收 Gateway 消息：op=%s，t=%s，s=%s",
                msg.get("op"),
                msg.get("t"),
                msg.get("s"),
            )
        if not self._is_current_gateway():
            _log.debug("[botpy] 忽略已被替换的 Gateway 连接的迟到消息")
            return

        if await self._is_system_event(msg, ws):
            return

        event = msg.get("t")
        opcode = msg.get("op")
        event_seq = msg.get("s")

        if event == "READY":
            ready = await self._ready_handler(msg)
            if not self._mark_ready():
                _log.debug("[botpy] 忽略已被替换的 Gateway READY 事件")
                return
            self._reconnect_policy.on_connected()
            self._start_heartbeat()
            _log.info("[botpy] 机器人“%s”启动成功", ready["user"]["username"])

        if event == "RESUMED":
            if not self._mark_ready():
                _log.debug("[botpy] 忽略已被替换的 Gateway RESUMED 事件")
                return
            self._reconnect_policy.on_connected()
            self._start_heartbeat()
            _log.info("[botpy] 机器人重连成功")

        if opcode == self.WS_DISPATCH_EVENT:
            if event:
                self._record_target_shard(event, msg.get("d"))
                if self._parser:
                    parser_name = event.lower()
                    func = self._parser.get(parser_name)
                    if func is not None:
                        func(msg)
                    elif self._event_handler is None:
                        _log.warning("[botpy] 未识别 Gateway 事件：%s", parser_name)
                    elif _log.isEnabledFor(logging.DEBUG):
                        _log.debug("[botpy] Gateway 事件由原始事件处理器接管：%s", parser_name)
            else:
                _log.warning("[botpy] Gateway Dispatch 缺少事件类型字段 t")

            if self._event_handler is not None:
                await self._event_handler(parse_gateway_event(msg))

        # 在网关事件完成解析与分发后再记录序列号，避免 Resume 跳过处理失败的事件。
        if isinstance(event_seq, int) and not isinstance(event_seq, bool) and event_seq >= 0:
            # 异步事件处理期间可能有新连接接管该分片，旧连接事件不得覆盖新连接的恢复游标。
            if not self._is_current_gateway():
                _log.debug("[botpy] 忽略已被替换的 Gateway 连接的迟到序列号")
                return
            self._session["last_seq"] = event_seq
            await self._persist_session()

    def _record_target_shard(self, event_type: str, data: Any) -> None:
        recorder = getattr(self._connection, "record_target_shard", None)
        if not callable(recorder):
            return
        shard_id, _ = GatewayShardPool._shard_identity(self._session)
        if shard_id is None:
            return
        target = _extract_event_target(event_type, data)
        if target is not None:
            recorder(target[0], target[1], shard_id)

    async def on_connected(self, ws: Any) -> None:
        self._conn = ws
        if self._conn is None:
            raise Exception("[botpy] WebSocket 连接失败")
        if not self._is_current_gateway():
            _log.debug("[botpy] 忽略已被替换的 Gateway 连接鉴权")
            return
        if self._session["session_id"]:
            await self.ws_resume()
        else:
            await self.ws_identify()

    def _mark_ready(self) -> bool:
        marker = getattr(self._connection, "mark_ready", None)
        if marker is not None:
            return marker(self._session, owner=self) is not False
        return True

    def _is_current_gateway(self) -> bool:
        checker = getattr(self._connection, "is_gateway_owner", None)
        if checker is not None:
            return checker(self._session, self) is not False
        return True

    def _mark_disconnected(self) -> bool:
        marker = getattr(self._connection, "mark_disconnected", None)
        if marker is not None:
            return marker(self._session, owner=self) is not False
        return True

    def _clear_rejected_access_token(self) -> None:
        token = self._session["token"]
        rejected_token = self._gateway_access_token
        compare_and_clear = getattr(token, "clear_access_token", None)
        if rejected_token is not None and callable(compare_and_clear):
            if not compare_and_clear(rejected_token):
                _log.info("[botpy] Gateway 拒绝的为旧访问令牌，保留当前访问令牌")
            return
        token.access_token = None

    async def _get_gateway_token(self) -> str:
        token = self._session["token"]
        get_access_token = getattr(token, "get_access_token", None)
        if callable(get_access_token):
            token_value = await get_access_token()
        else:
            await token.check_token()
            token_value = token.access_token
        self._gateway_access_token = token_value

        get_string = token.get_string
        try:
            return get_string(token_value)
        except TypeError:
            if len(inspect.signature(get_string).parameters) == 0:
                return get_string()
            raise

    def _connect_ws(self, url: str, session: httpx.AsyncClient) -> Any:
        try:
            from httpx_ws import aconnect_ws
        except ImportError as exc:
            raise RuntimeError("WebSocket Gateway 传输需要安装 httpx-ws，请先执行 pip install httpx-ws 安装") from exc
        return aconnect_ws(url, session)

    async def ws_connect(self) -> None:
        """建立 WebSocket 连接并持续接收服务端事件。"""

        try:
            from httpx_ws import WebSocketDisconnect
        except ImportError as exc:
            raise RuntimeError("WebSocket Gateway 传输需要安装 httpx-ws，请先执行 pip install httpx-ws 安装") from exc

        _log.info("[botpy] 正在启动 Gateway 连接")
        ws_url = self._session["url"]
        if not ws_url:
            raise Exception("[botpy] 会话 URL 为空")
        proxy = self._session.get("proxy")
        if proxy is not None and _log.isEnabledFor(logging.DEBUG):
            _log.debug("[botpy] Gateway 连接通过代理建立：%s", describe_proxy(proxy))

        # 每个 Gateway 连接使用独立的短期 HTTP 客户端并限制并发数，同时复用已配置的代理。
        async with httpx.AsyncClient(
            limits=httpx.Limits(max_connections=10),
            timeout=None,
            verify=self._session.get("ssl") if self._session.get("ssl") is not None else True,
            proxy=proxy,
        ) as session:
            async with self._connect_ws(ws_url, session) as ws_conn:
                self._conn = ws_conn
                if self._closing:
                    await self._close_ws(ws_conn, 1000, "client closing")
                    return
                while True:
                    try:
                        msg = await ws_conn.receive()
                    except asyncio.CancelledError:
                        raise
                    except Exception as exception:
                        # httpx-ws 的网络故障可能直接抛出异常，统一交由重连策略处理。
                        if isinstance(exception, WebSocketDisconnect):
                            await self.on_closed(
                                getattr(exception, "code", None),
                                getattr(exception, "reason", None),
                            )
                            break
                        await self.on_error(exception)
                        if not self._ws_is_closed(ws_conn):
                            # 状态码 1006 仅用于本机接收标记，不得写入主动发送的关闭帧。
                            await self._close_ws(ws_conn, 1011, str(exception))
                        await self.on_closed(
                            getattr(ws_conn, "close_code", None) or getattr(exception, "code", None),
                            getattr(exception, "reason", None) or str(exception),
                        )
                        break

                    if isinstance(msg, str):
                        await self.on_message(ws_conn, msg)
                    elif isinstance(msg, (bytes, bytearray, memoryview)):
                        # 兼容部分服务端将 JSON 文本数据以二进制帧发送的情况。
                        await self.on_message(ws_conn, bytes(msg).decode("utf-8"))
                    else:
                        msg_type = getattr(msg, "type", None)
                        type_name = getattr(msg_type, "name", msg_type)
                        # httpx-ws 0.9 返回的 wsproto 事件不包含 type 属性，回退使用类名区分事件类型。
                        type_name = str(type_name or msg.__class__.__name__).casefold()
                        data = getattr(msg, "data", None)
                        if "text" in type_name and isinstance(data, str):
                            await self.on_message(ws_conn, data)
                        elif ("bytes" in type_name or "binary" in type_name) and data is not None:
                            await self.on_message(ws_conn, bytes(data).decode("utf-8"))
                        elif "error" in type_name:
                            exception = getattr(ws_conn, "exception", None)
                            if callable(exception):
                                exception = exception() or RuntimeError("WebSocket 传输异常")
                            exception = exception or RuntimeError("WebSocket 传输异常")
                            await self.on_error(exception)
                            await self.on_closed(
                                getattr(ws_conn, "close_code", None),
                                str(exception),
                            )
                        elif "close" in type_name:
                            await self.on_closed(
                                getattr(ws_conn, "close_code", None) or getattr(msg, "code", None),
                                getattr(msg, "reason", None) or getattr(msg, "extra", None),
                            )
                    if self._ws_is_closed(ws_conn):
                        _log.info("[botpy] WebSocket 已关闭，停止接收消息")
                        break

    async def ws_identify(self) -> None:
        """发送 WebSocket 鉴权请求。"""

        if not self._session["intent"]:
            self._session["intent"] = 1

        _log.info("[botpy] 正在发起 Gateway 鉴权")
        gateway_token = await self._get_gateway_token()
        if not self._is_current_gateway():
            _log.debug("[botpy] 忽略已被替换的 Gateway Identify")
            return
        shards = self._session["shards"]
        payload = {
            "op": self.WS_IDENTITY,
            "d": {
                "shard": [shards["shard_id"], shards["shard_count"]],
                "token": gateway_token,
                "intents": self._session["intent"],
            },
        }

        await self.send_msg(json.dumps(payload))

    async def send_msg(self, event_json: str) -> None:
        """通过 WebSocket 发送事件 JSON 字符串。

        :param event_json: 待发送的 JSON 字符串。
        """

        send_msg = event_json
        if _log.isEnabledFor(logging.DEBUG):
            _log.debug("[botpy] 发送 Gateway 消息：%s", _summarize_gateway_message(send_msg))
        if self._conn is None:
            return
        if self._ws_is_closed(self._conn):
            _log.debug("[botpy] WebSocket 连接已关闭，跳过发送：%s", self._conn)
            return
        send_text = getattr(self._conn, "send_text", None)
        if callable(send_text):
            await send_text(send_msg)
            return
        # 兼容提供 `send_str` 接口的自定义传输实现与测试模拟对象。
        send_str = getattr(self._conn, "send_str", None)
        if callable(send_str):
            await send_str(data=send_msg)

    @staticmethod
    async def _close_ws(ws: Any, code: int, reason: str = "") -> None:
        close = getattr(ws, "close", None)
        if not callable(close):
            return
        try:
            await close(code=code, reason=reason[:123])
        except TypeError:
            # 部分旧版模拟对象使用字节串 `message` 参数而非 `reason`。
            await close(code=code, message=reason.encode("utf-8")[:123])

    @staticmethod
    def _ws_is_closed(ws: Any) -> bool:
        if bool(getattr(ws, "closed", False)):
            return True
        state = getattr(getattr(ws, "connection", None), "state", None)
        state_name = str(state).casefold() if state is not None else ""
        return "closed" in state_name or "closing" in state_name

    async def ws_resume(self) -> None:
        """发起 WebSocket 会话恢复请求。"""

        _log.info("[botpy] 正在恢复 Gateway 会话")
        gateway_token = await self._get_gateway_token()
        if not self._is_current_gateway():
            _log.debug("[botpy] 忽略已被替换的 Gateway Resume")
            return
        payload = {
            "op": self.WS_RESUME,
            "d": {
                "token": gateway_token,
                "session_id": self._session["session_id"],
                "seq": self._session["last_seq"],
            },
        }

        await self.send_msg(json.dumps(payload))

    async def _ready_handler(self, message_event: Mapping[str, Any]) -> gateway.ReadyEvent:
        data = message_event["d"]
        self.version = data["version"]
        self._session["session_id"] = data["session_id"]
        shard = data.get("shard")
        if isinstance(shard, (list, tuple)) and len(shard) == 2:
            if isinstance(shard[0], int) and shard[0] >= 0:
                self._session["shards"]["shard_id"] = shard[0]
            if isinstance(shard[1], int) and shard[1] > 0:
                self._session["shards"]["shard_count"] = shard[1]
        self.user = data["user"]
        return data

    async def _persist_session(self) -> None:
        store = self._session.get("session_store")
        session_id = self._session.get("session_id")
        sequence = self._session.get("last_seq")
        if not isinstance(store, SessionStore) or not session_id or sequence is None:
            return
        shard = self._session["shards"]
        try:
            await store.save(
                self._session["token"].app_id,
                SessionState(
                    session_id=session_id,
                    sequence=sequence,
                    shard_id=shard["shard_id"],
                    shard_count=shard["shard_count"],
                ),
            )
        except Exception as exc:
            _log.warning("[botpy] 保存 Gateway 会话失败：%s", exc)

    async def _clear_persisted_session(self) -> None:
        store = self._session.get("session_store")
        if not isinstance(store, SessionStore):
            return
        try:
            await store.clear(
                self._session["token"].app_id,
                self._session["shards"]["shard_id"],
            )
        except Exception as exc:
            _log.warning("[botpy] 清理 Gateway 会话失败：%s", exc)

    async def _is_system_event(self, message_event: Mapping[str, Any], ws: Any) -> bool:
        event_op = message_event["op"]
        if event_op == self.WS_HELLO:
            heartbeat_interval = message_event.get("d", {}).get("heartbeat_interval")
            if isinstance(heartbeat_interval, (int, float)) and heartbeat_interval > 0:
                self._heartbeat_interval = heartbeat_interval / 1000
            else:
                _log.warning(
                    "[botpy] Hello 消息缺少有效 heartbeat_interval，使用默认值 %s 秒",
                    self.DEFAULT_HEARTBEAT_INTERVAL,
                )
            await self.on_connected(ws)
            return True
        if event_op == self.WS_HEARTBEAT:
            # 服务端可能主动要求客户端立即发送一次心跳。
            await self._send_heartbeat(track_ack=False)
            return True
        if event_op == self.WS_HEARTBEAT_ACK:
            self._heartbeat_acknowledged = True
            return True
        if event_op == self.WS_RECONNECT:
            _log.info("[botpy] 收到服务端重连通知，准备恢复会话")
            await self._close_for_reconnect("server requested reconnect", can_resume=True)
            return True
        if event_op == self.WS_INVALID_SESSION:
            can_resume = message_event.get("d") is True
            if can_resume:
                _log.warning("[botpy] 会话失效且支持恢复，准备恢复会话")
            else:
                _log.warning("[botpy] 会话已失效，准备重新鉴权")
            await self._close_for_reconnect("invalid session", can_resume=can_resume)
            return True
        return False

    def _start_heartbeat(self) -> None:
        if self._heartbeat_task and not self._heartbeat_task.done():
            return
        self._heartbeat_acknowledged = True
        loop = getattr(self._connection, "loop", None) or asyncio.get_running_loop()
        self._heartbeat_task = loop.create_task(self._send_heart(self._heartbeat_interval))

    async def _send_heartbeat(self, track_ack: bool = True) -> None:
        payload = {
            "op": self.WS_HEARTBEAT,
            "d": self._session["last_seq"],
        }
        if track_ack:
            self._heartbeat_acknowledged = False
        await self.send_msg(json.dumps(payload))

    async def _send_heart(self, interval: float) -> None:
        _log.info("[botpy] 已启动心跳维持")
        try:
            while True:
                if self._conn is None:
                    _log.debug("[botpy] WebSocket 连接已关闭，心跳维持退出")
                    return
                if self._ws_is_closed(self._conn):
                    _log.debug("[botpy] WebSocket 连接已关闭，停止心跳检测：%s", self._conn)
                    return

                if not self._heartbeat_acknowledged:
                    _log.warning("[botpy] 未在心跳周期内收到 ACK，准备重新连接")
                    await self._close_for_reconnect("heartbeat ACK timeout", can_resume=True)
                    return

                await self._send_heartbeat()
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            return
        except Exception as exception:
            await self.on_error(exception)
            if self._conn is not None and not self._ws_is_closed(self._conn):
                await self._close_ws(self._conn, 4000, "heartbeat failure")


async def build_gateway_session(
    token: TokenProtocol,
    *,
    intent: int,
    url: str,
    shard_id: int,
    shard_count: int,
    session_store: Optional[SessionStore] = None,
    ssl: Any = None,
    proxy: Any = None,
    logger: Optional[logging.Logger] = None,
) -> Session:
    """构造强类型 Gateway 分片会话对象，并在提供会话存储时恢复匹配分片游标。"""

    active_logger = logger or _log
    session_id = ""
    last_seq = None
    if session_store is not None:
        try:
            saved = await session_store.load(token.app_id, shard_id)
        except Exception as exc:
            active_logger.warning("[botpy] 加载 Gateway 会话失败：%s", exc)
        else:
            if saved is not None and saved.shard_count == shard_count:
                session_id = saved.session_id
                last_seq = saved.sequence
                active_logger.info("[botpy] 已恢复分片 %s 的 Gateway 会话", shard_id)
            elif saved is not None:
                try:
                    await session_store.clear(token.app_id, shard_id)
                except Exception as exc:
                    active_logger.warning("[botpy] 清理过期 Gateway 会话失败：%s", exc)

    return Session(
        session_id=session_id,
        last_seq=last_seq,
        intent=intent,
        token=token,
        url=url,
        shards=ShardConfig(shard_id=shard_id, shard_count=shard_count),
        ssl=ssl,
        proxy=proxy,
        session_store=session_store,
    )


class GatewayTransport:
    """封装 WebSocket Gateway 启动、重连、分片就绪检查与事件分发的统一传输实现。"""

    def __init__(
        self,
        token: TokenProtocol,
        *,
        intents: int,
        ws_url_provider: Optional[Callable[[], Awaitable[Mapping[str, Any]]]] = None,
        ws_ap: Optional[Mapping[str, Any]] = None,
        session_store: Optional[SessionStore] = None,
        ssl: Any = None,
        proxy: Any = None,
        session_interval: float = 5.0,
        connection_factory: Optional[Callable[..., GatewayShardPool]] = None,
        websocket_factory: Optional[Callable[[Session, GatewayShardPool], GatewayWebSocket]] = None,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        """初始化 Gateway 事件传输实例。

        :param token: 访问令牌对象，需要实现 :class:`~botpy.types.session.TokenProtocol`。
        :param intents: 订阅的事件标志位整型值。
        :param ws_url_provider: 异步获取 Gateway 接入信息的函数，返回字典需要包含
            ``url``、``shards`` 与 ``session_start_limit``。
        :param ws_ap: 可选的预获取 Gateway 接入信息字典。
        :param session_store: 可选的会话持久化适配器，用于在重连或重启后恢复会话。
        :param ssl: 传递给 httpx 的 SSLContext 或布尔校验开关。
        :param proxy: 可选 HTTP 代理配置。
        :param session_interval: 初始分片批次启动间隔（秒），默认为 5.0。
        :param connection_factory: 可选自定义分片连接池工厂函数。
        :param websocket_factory: 可选自定义单分片 WebSocket 客户端工厂函数。
        :param logger: 可选日志记录器。
        """

        if ws_url_provider is None and ws_ap is None:
            raise ValueError("必须提供 ws_url_provider 或 ws_ap")
        self._token = token
        self._intents = intents
        self._ws_url_provider = ws_url_provider
        self._ws_ap: Dict[str, Any] = dict(ws_ap) if ws_ap is not None else {}
        self._session_store = session_store
        self._ssl = ssl
        self._proxy = proxy
        self._session_interval = session_interval
        self._connection_factory = connection_factory
        self._websocket_factory = websocket_factory
        self._logger = logger or _log
        self._connection: Optional[GatewayShardPool] = None
        self._websockets: Set[GatewayWebSocket] = set()
        self._event_handler: Optional[EventHandler] = None
        self._closed = False
        self._starting = False
        self._connection_created = asyncio.Event()

    @property
    def connection(self) -> Optional[GatewayShardPool]:
        """返回底层分片连接池，未完成初始化时返回 ``None``。"""

        return self._connection

    @property
    def ws_ap(self) -> Dict[str, Any]:
        """返回当前缓存的 Gateway 接入信息字典。"""

        return self._ws_ap

    @property
    def websockets(self) -> Set[GatewayWebSocket]:
        """返回当前活跃的分片 WebSocket 连接集合。"""

        return self._websockets

    @property
    def is_ready(self) -> bool:
        """返回所有已注册分片是否均已就绪。"""

        return not self._closed and self._connection is not None and self._connection.is_ready

    @property
    def has_ready_shard(self) -> bool:
        """返回是否存在至少 1 个处于就绪状态的分片。"""

        return not self._closed and self._connection is not None and self._connection.has_ready_shard

    def is_shard_ready(self, shard_id: Optional[int] = None) -> bool:
        """返回指定分片是否处于就绪状态。"""

        return not self._closed and self._connection is not None and self._connection.is_shard_ready(shard_id)

    def is_target_ready(
        self,
        scope: Optional[str] = None,
        target_id: Optional[str] = None,
        *,
        policy: str = "shard",
    ) -> bool:
        """按指定策略判断出站目标对应的分片是否已就绪。"""

        if self._closed or self._connection is None:
            return False
        return self._connection.is_target_ready(scope, target_id, policy=policy)

    async def prepare(self) -> Dict[str, Any]:
        """获取 Gateway 接入点并初始化分片连接池。"""

        if self._closed:
            raise RuntimeError("无法启动已关闭的 GatewayTransport")
        if self._connection is not None:
            return self._ws_ap

        self._starting = True
        self._connection_created.clear()
        try:
            if not self._ws_ap:
                if self._ws_url_provider is None:
                    raise RuntimeError("缺少 Gateway 接入信息提供函数")
                self._ws_ap = dict(await self._ws_url_provider())
            if self._closed:
                raise RuntimeError("无法启动已关闭的 GatewayTransport")

            max_concurrency = self._ws_ap["session_start_limit"]["max_concurrency"]
            loop = asyncio.get_running_loop()
            if self._connection_factory is not None:
                self._connection = self._connection_factory(
                    max_async=max_concurrency,
                    connect=self._connect_shard,
                    loop=loop,
                )
            else:
                self._connection = GatewayShardPool(
                    max_async=max_concurrency,
                    connect=self._connect_shard,
                    loop=loop,
                )
            return self._ws_ap
        finally:
            self._starting = False
            self._connection_created.set()

    async def start(self, handler: EventHandler) -> None:
        """启动全部 Gateway 分片连接并持续向 ``handler`` 投递规范化原始事件。"""

        if self._closed:
            raise RuntimeError("无法启动已关闭的 GatewayTransport")
        self._event_handler = handler
        await self.prepare()
        if self._closed or self._connection is None:
            raise RuntimeError("无法启动已关闭的 GatewayTransport")

        shards = self._ws_ap["shards"]
        remaining = self._ws_ap["session_start_limit"]["remaining"]
        # 待创建的分片数量不得超过平台剩余可用会话额度。
        if shards > remaining:
            raise Exception("[botpy] 所需分片数量超过平台剩余会话额度")

        self._logger.info("[botpy] 正在启动机器人服务")
        self._logger.debug(
            "[botpy] 会话间隔：%s 秒，分片数：%s，事件标志位：%s",
            self._session_interval,
            shards,
            self._intents,
        )

        token_obj = self._token.bot_token() if hasattr(self._token, "bot_token") else self._token
        for shard_id in range(shards):
            session = await build_gateway_session(
                token_obj,
                intent=self._intents,
                url=self._ws_ap["url"],
                shard_id=shard_id,
                shard_count=shards,
                session_store=self._session_store,
                ssl=self._ssl,
                proxy=self._proxy,
                logger=self._logger,
            )
            self._connection.add(session)

        await self._connection.multi_run(self._session_interval)

    async def _connect_shard(self, session: Session) -> None:
        if self._closed or self._connection is None:
            return
        self._logger.info("[botpy] 正在启动 Gateway 会话")
        if self._websocket_factory is not None:
            ws_client = self._websocket_factory(session, self._connection)
        else:
            ws_client = GatewayWebSocket(session, self._connection)
        self._websockets.add(ws_client)
        try:
            await ws_client.start(self._dispatch_event)
        except (Exception, KeyboardInterrupt, SystemExit) as exc:
            await ws_client.on_error(exc)
        finally:
            self._websockets.discard(ws_client)

    async def _dispatch_event(self, event: RawEvent) -> None:
        if self._event_handler is not None:
            await self._event_handler(event)

    async def wait_until_target_ready(
        self,
        scope: Optional[str] = None,
        target_id: Optional[str] = None,
        *,
        timeout: Optional[float] = None,
        policy: str = "shard",
    ) -> None:
        """等待目标对应的 Gateway 分片进入就绪状态。"""

        if self._closed:
            raise RuntimeError("Gateway 连接已关闭")
        deadline = None if timeout is None else asyncio.get_running_loop().time() + timeout
        if self._connection is None and self._starting:
            if deadline is None:
                await self._connection_created.wait()
            else:
                remaining = max(0.0, deadline - asyncio.get_running_loop().time())
                await asyncio.wait_for(self._connection_created.wait(), timeout=remaining)
            if self._closed:
                raise RuntimeError("Gateway 连接已关闭")
        if self._connection is None:
            return
        remaining = None if deadline is None else max(0.0, deadline - asyncio.get_running_loop().time())
        await self._connection.wait_until_target_ready(scope, target_id, timeout=remaining, policy=policy)

    async def close(self) -> None:
        """停止所有分片连接与重连循环，并释放关联资源。"""

        if self._closed:
            return
        self._closed = True
        self._starting = False
        self._connection_created.set()
        if self._connection is not None:
            self._connection.mark_closed()
        results = await asyncio.gather(
            *(websocket.close() for websocket in tuple(self._websockets)),
            return_exceptions=True,
        )
        self._websockets.clear()
        for result in results:
            if isinstance(result, BaseException):
                self._logger.warning("[botpy] 关闭 WebSocket 时发生异常：%s", result)


__all__ = (
    "GatewayShardPool",
    "GatewayTransport",
    "GatewayWebSocket",
    "MAX_TARGET_SHARD_CACHE",
    "build_gateway_session",
)
