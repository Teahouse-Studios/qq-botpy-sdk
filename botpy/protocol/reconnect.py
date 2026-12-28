from dataclasses import dataclass
import time
from typing import Callable, Optional, Sequence


RECONNECT_DELAYS = (1.0, 2.0, 5.0, 10.0, 30.0, 60.0)
RATE_LIMIT_DELAY = 60.0


@dataclass(frozen=True)
class CloseAction:
    should_reconnect: bool
    clear_session: bool = False
    refresh_token: bool = False
    fatal: bool = False
    reconnect_delay: Optional[float] = None
    reason: str = ""


class ReconnectPolicy:
    """Gateway 关闭码分类与跨连接重试退避状态。"""

    INVALID_OPCODE = 4001
    INVALID_PAYLOAD = 4002
    AUTH_FAILED = 4004
    INVALID_SESSION = 4006
    SEQ_OUT_OF_RANGE = 4007
    RATE_LIMITED = 4008
    SESSION_TIMEOUT = 4009
    INVALID_SHARD = 4010
    SHARDING_REQUIRED = 4011
    INVALID_VERSION = 4012
    INVALID_INTENTS = 4013
    UNAUTHORIZED_INTENTS = 4014
    BOT_OFFLINE = 4914
    BOT_BANNED = 4915
    # 兼容历史常量名称，分别对应 4914 与 4915 致命关闭代码。
    INSUFFICIENT_INTENTS = BOT_OFFLINE
    DISALLOWED_INTENTS = BOT_BANNED

    _FATAL_REASONS = {
        INVALID_OPCODE: "无效的操作码",
        INVALID_PAYLOAD: "无效的消息数据",
        INVALID_SHARD: "分片参数无效",
        SHARDING_REQUIRED: "连接处理的频道数量过多，需要调整分片",
        INVALID_VERSION: "协议版本无效",
        INVALID_INTENTS: "事件订阅参数无效",
        UNAUTHORIZED_INTENTS: "缺少事件订阅权限",
        BOT_OFFLINE: "机器人已下架，仅允许连接沙箱环境",
        BOT_BANNED: "机器人已被封禁，禁止连接",
    }

    def __init__(
        self,
        *,
        delays: Sequence[float] = RECONNECT_DELAYS,
        max_attempts: int = 100,
        quick_disconnect_threshold: float = 5.0,
        max_quick_disconnects: int = 3,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not delays:
            raise ValueError("delays 不能为空")
        self.delays = tuple(max(0.0, float(delay)) for delay in delays)
        self.max_attempts = max(1, max_attempts)
        self.quick_disconnect_threshold = max(0.0, quick_disconnect_threshold)
        self.max_quick_disconnects = max(1, max_quick_disconnects)
        self._clock = clock
        self._attempts = 0
        self._connected_at: Optional[float] = None
        self._quick_disconnects = 0

    @property
    def attempts(self) -> int:
        return self._attempts

    def on_connected(self) -> None:
        self._attempts = 0
        self._connected_at = self._clock()

    def next_delay(self, custom_delay: Optional[float] = None) -> Optional[float]:
        if self._attempts >= self.max_attempts:
            return None
        if custom_delay is None:
            index = min(self._attempts, len(self.delays) - 1)
            delay = self.delays[index]
        else:
            delay = max(0.0, float(custom_delay))
        self._attempts += 1
        return delay

    def handle_close(self, code: Optional[int], *, closing: bool = False) -> CloseAction:
        if closing:
            return CloseAction(False, reason="客户端主动关闭")

        if code in self._FATAL_REASONS:
            return CloseAction(False, fatal=True, reason=self._FATAL_REASONS[code])

        if code == self.AUTH_FAILED:
            return CloseAction(True, refresh_token=True, reason="访问令牌无效")

        if code == self.RATE_LIMITED:
            return CloseAction(True, reconnect_delay=RATE_LIMIT_DELAY, reason="触发频率限制")

        if code == self.SESSION_TIMEOUT:
            return CloseAction(True, reason="连接已过期，保留会话重连")

        if code in (self.INVALID_SESSION, self.SEQ_OUT_OF_RANGE, 9001, 9005):
            return CloseAction(
                True,
                clear_session=True,
                reason="会话无效或序列号越界",
            )

        if code is not None and 4900 <= code <= 4913:
            return CloseAction(
                True,
                clear_session=True,
                reason="网关内部错误",
            )

        if code == 1000:
            return CloseAction(False, reason="正常关闭")

        if self._is_quick_disconnect():
            self._quick_disconnects += 1
            if self._quick_disconnects >= self.max_quick_disconnects:
                self._quick_disconnects = 0
                return CloseAction(
                    True,
                    reconnect_delay=RATE_LIMIT_DELAY,
                    reason="短时间内频繁断开连接",
                )
        else:
            self._quick_disconnects = 0

        return CloseAction(True, reason=f"关闭码 {code}")

    def _is_quick_disconnect(self) -> bool:
        if self._connected_at is None:
            return False
        return self._clock() - self._connected_at < self.quick_disconnect_threshold
