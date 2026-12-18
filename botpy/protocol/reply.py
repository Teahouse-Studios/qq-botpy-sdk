import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable, Literal, Optional


ReplyFallbackReason = Literal["expired", "limit_exceeded"]
ReplyScope = Literal["c2c", "group"]

# 被动回复有效期为 60 分钟。单聊每条 msg_id 最多回复 4 次，
# 群聊与群消息在单聊中的回复共用群聊上限（常规机器人为 5 次，群主或管理员身份为 50 次）。
DEFAULT_C2C_REPLY_LIMIT = 4
DEFAULT_GROUP_REPLY_LIMIT = 5
ADMIN_GROUP_REPLY_LIMIT = 50
DEFAULT_PASSIVE_REPLY_TTL_SECONDS = 60 * 60


@dataclass(frozen=True)
class ReplyLimitResult:
    allowed: bool
    remaining: int
    should_fallback_to_proactive: bool
    fallback_reason: Optional[ReplyFallbackReason] = None
    message: Optional[str] = None


@dataclass
class _ReplyRecord:
    count: int
    first_reply_at: float
    limit: int


class ReplyLimiter:
    """跟踪单条入站消息的被动回复次数和有效期。

    群消息的 ``msg_id`` 也可用于单聊回复发送者，此时仍按群聊上限计数并与群内回复共用次数。
    调用 :meth:`register_message` 可记录消息来源，:class:`~botpy.Client` 收到入站消息时会自动记录。
    未记录来源时可通过 ``scope`` 参数指定场景。

    :param limit: 明确指定的上限，设置后覆盖所有场景默认值，传入 ``None`` 时按来源场景选择。
    :param c2c_limit: 单聊消息默认上限，默认为 4。
    :param group_limit: 群聊消息默认上限，默认为 5。机器人为群主或群管理员时可传入 50（参见 :data:`ADMIN_GROUP_REPLY_LIMIT`）。
    :param ttl_seconds: 被动回复有效期，默认 3600 秒（60 分钟）。
    :param max_tracked_messages: 最多跟踪的消息数量，超出后按创建时间顺序淘汰最旧记录。
    :param clock: 时钟函数，默认为 ``time.monotonic``。
    """

    def __init__(
        self,
        *,
        limit: Optional[int] = None,
        c2c_limit: int = DEFAULT_C2C_REPLY_LIMIT,
        group_limit: int = DEFAULT_GROUP_REPLY_LIMIT,
        ttl_seconds: float = DEFAULT_PASSIVE_REPLY_TTL_SECONDS,
        max_tracked_messages: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit is not None:
            self._validate_positive_int("limit", limit)
        self._validate_positive_int("c2c_limit", c2c_limit)
        self._validate_positive_int("group_limit", group_limit)
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)) or ttl_seconds <= 0:
            raise ValueError("ttl_seconds 必须大于 0")
        if (
            not isinstance(max_tracked_messages, int)
            or isinstance(max_tracked_messages, bool)
            or max_tracked_messages <= 0
        ):
            raise ValueError("max_tracked_messages 必须为正整数")
        self._limit_override = limit
        self.c2c_limit = c2c_limit
        self.group_limit = group_limit
        self.ttl_seconds = float(ttl_seconds)
        self.max_tracked_messages = max_tracked_messages
        self._clock = clock
        # 记录严格按首次回复时间升序排列，支持从头部均摊 O(1) 淘汰过期记录。
        self._records: "OrderedDict[str, _ReplyRecord]" = OrderedDict()
        self._origins: "OrderedDict[str, ReplyScope]" = OrderedDict()

    @property
    def limit(self) -> int:
        """未明确设置 ``limit`` 时返回单聊默认上限。"""

        return self._limit_override if self._limit_override is not None else self.c2c_limit

    @staticmethod
    def _validate_positive_int(name: str, value: int) -> None:
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError(f"{name} 必须为正整数")

    @staticmethod
    def _validate_message_id(message_id: str) -> None:
        if not isinstance(message_id, str) or not message_id:
            raise ValueError("必须提供非空 message_id")

    @staticmethod
    def _validate_scope(scope: Optional[ReplyScope]) -> Optional[ReplyScope]:
        if scope is None:
            return None
        if scope not in ("c2c", "group"):
            raise ValueError("scope 必须为 'c2c' 或 'group'")
        return scope

    def register_message(self, message_id: str, scope: ReplyScope) -> None:
        """记录入站消息的来源场景，用于在跨场景回复时沿用同一上限与计数。"""

        self._validate_message_id(message_id)
        if scope not in ("c2c", "group"):
            raise ValueError("scope 必须为 'c2c' 或 'group'")
        self._origins[message_id] = scope
        self._origins.move_to_end(message_id)
        while len(self._origins) > self.max_tracked_messages:
            self._origins.popitem(last=False)

    def effective_limit(self, message_id: str, *, scope: Optional[ReplyScope] = None) -> int:
        """返回指定消息当前适用的被动回复上限。"""

        self._validate_message_id(message_id)
        self._validate_scope(scope)
        record = self._records.get(message_id)
        if record is not None and self._clock() - record.first_reply_at <= self.ttl_seconds:
            return record.limit
        return self._resolve_limit(message_id, scope)

    def _resolve_limit(self, message_id: str, scope: Optional[ReplyScope]) -> int:
        if self._limit_override is not None:
            return self._limit_override
        # 优先使用已记录的消息来源，确保群消息 msg_id 在单聊中回复时仍按群聊规则计数。
        effective_scope = self._origins.get(message_id) or scope
        if effective_scope == "group":
            return self.group_limit
        return self.c2c_limit

    def check(self, message_id: str, *, scope: Optional[ReplyScope] = None) -> ReplyLimitResult:
        self._validate_message_id(message_id)
        self._validate_scope(scope)
        now = self._clock()
        record = self._records.get(message_id)
        if record is None:
            limit = self._resolve_limit(message_id, scope)
            return ReplyLimitResult(True, limit, False)

        if now - record.first_reply_at > self.ttl_seconds:
            return ReplyLimitResult(
                False,
                0,
                True,
                "expired",
                "被动回复有效期已过，请改用主动消息",
            )
        remaining = record.limit - record.count
        if remaining <= 0:
            return ReplyLimitResult(
                False,
                0,
                True,
                "limit_exceeded",
                f"被动回复次数已达上限 ({record.limit})，请改用主动消息",
            )
        return ReplyLimitResult(True, remaining, False)

    def record(self, message_id: str, *, scope: Optional[ReplyScope] = None) -> None:
        self._validate_message_id(message_id)
        self._validate_scope(scope)
        now = self._clock()
        record = self._records.get(message_id)
        if record is None or now - record.first_reply_at > self.ttl_seconds:
            limit = self._resolve_limit(message_id, scope)
            self._records[message_id] = _ReplyRecord(1, now, limit)
            self._records.move_to_end(message_id)
        else:
            record.count += 1
        self._evict(now)

    def stats(self) -> dict:
        return {
            "tracked_messages": len(self._records),
            "total_replies": sum(record.count for record in self._records.values()),
        }

    def clear(self) -> None:
        self._records.clear()
        self._origins.clear()

    def _evict(self, now: float) -> None:
        while self._records:
            _oldest_id, oldest_record = next(iter(self._records.items()))
            if now - oldest_record.first_reply_at <= self.ttl_seconds:
                break
            self._records.popitem(last=False)
        while len(self._records) > self.max_tracked_messages:
            self._records.popitem(last=False)
