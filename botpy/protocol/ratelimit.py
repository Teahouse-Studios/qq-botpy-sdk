# -*- coding: utf-8 -*-
"""出站请求的频率限制与排队。

QQ 开放平台对每个 REST 接口均声明了调用频率上限，消息类接口还会叠加主动消息的
机器人维度、单关系维度与每日配额限制。为避免突发并发触发 HTTP ``429``，SDK 在传输层之上引入队列化令牌桶：

* 每个逻辑通道（接口、单关系与机器人维度）持有独立的令牌桶。
* 同一通道上的请求按优先级串行排队，平滑发出。
* 收到 ``429`` 响应时按 ``Retry-After`` 为该通道追加惩罚等待时间。
* 未单独声明频率限制的接口使用保守的同族默认配额。
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any, Awaitable, Callable, Deque, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .._internal.logging import get_logger
from .._internal.reply import is_passive_reply_payload

__all__ = [
    "RateLimitBudget",
    "RateLimiter",
    "RequestPriority",
    "RouteRule",
    "MessageQuota",
    "DEFAULT_ROUTE_RULES",
    "DEFAULT_BUDGETS",
    "DEFAULT_MAX_BUCKETS",
    "DEFAULT_MAX_PACING_WINDOW",
    "DEFAULT_PENALTY_SECONDS",
    "DEFAULT_LOW_PRIORITY_INTERVAL",
    "normalise_template",
    "match_route",
]

DEFAULT_MAX_BUCKETS = 4096
DEFAULT_PENALTY_SECONDS = 1.0
# 连续放行该数量的高或常规优先级请求后，强制放行 1 个低优先级请求，避免低优先级长期等待。
DEFAULT_LOW_PRIORITY_INTERVAL = 4
# 窗口时长超过该值的配额（例如每日 1000 条）仅输出告警日志而不阻塞发送。
DEFAULT_MAX_PACING_WINDOW = 3600.0
_DAILY_WINDOW = 86400.0

_QUANTITY_RE = re.compile(r"(?P<count>\d+)\s*/?\s*(?P<unit>QPS|QPM)", re.IGNORECASE)
_UNIT_WINDOW = {"qps": 1.0, "qpm": 60.0}
# `5/qps & 30/qpm` 使用 `/` 连接数量与单位，因此分隔符仅识别带空格的 `/`。
_SEPARATOR_RE = re.compile(r"&|,|，|、|\s/\s")
_PARAMETER_RE = re.compile(r"\{[^}]*\}")


@lru_cache(maxsize=2048)
def _normalise_template_cached(path: str) -> str:
    normalised = _PARAMETER_RE.sub("{}", path.strip())
    if not normalised.startswith("/"):
        normalised = "/" + normalised.lstrip("/")
    return normalised.rstrip("/") or "/"


def normalise_template(path: str) -> str:
    """将路由模板中的参数名统一替换为 ``{}``，便于跨模块比对。"""

    if not isinstance(path, str) or not path:
        raise ValueError("path 必须为非空字符串")
    return _normalise_template_cached(path)


def _segments(path: str) -> Tuple[str, ...]:
    # 路由匹配会对限制表中的每个模板执行一次拆分，缓存后可消除重复拆分开销。
    return _segments_cached(path)


@lru_cache(maxsize=2048)
def _segments_cached(path: str) -> Tuple[str, ...]:
    return tuple(segment for segment in path.strip("/").split("/") if segment)


@dataclass(frozen=True)
class RateLimitBudget:
    """单个令牌桶的配额定义，表示 ``window`` 秒内允许 ``limit`` 次请求。

    ``burst`` 对应 ``2 QPM / 10 QPM burst`` 形式的突发上限，此时桶容量为 ``burst``，
    补充速率仍按 ``limit / window`` 计算。
    """

    limit: int
    window: float
    burst: Optional[int] = None

    def __post_init__(self) -> None:
        if isinstance(self.limit, bool) or not isinstance(self.limit, int) or self.limit <= 0:
            raise ValueError("limit 必须为正整数")
        if isinstance(self.window, bool) or not isinstance(self.window, (int, float)) or self.window <= 0:
            raise ValueError("window 必须为大于 0 的秒数")
        if self.burst is not None:
            if isinstance(self.burst, bool) or not isinstance(self.burst, int) or self.burst < self.limit:
                raise ValueError("burst 必须为不小于 limit 的整数")

    @property
    def capacity(self) -> float:
        return float(self.burst if self.burst is not None else self.limit)

    @property
    def rate(self) -> float:
        """每秒补充的令牌数。"""

        return self.limit / float(self.window)

    @property
    def interval(self) -> float:
        """稳定状态下两次请求之间的最小间隔（秒）。"""

        return 1.0 / self.rate

    @classmethod
    def parse(cls, text: str) -> Tuple["RateLimitBudget", ...]:
        """解析文档中的频率限制表达式（例如 ``"5/qps & 30/qpm"``、``"2 QPM / 10 QPM burst"``）。"""

        if not isinstance(text, str) or not text.strip():
            raise ValueError("频率限制文本必须为非空字符串")
        budgets: List[RateLimitBudget] = []
        burst: Optional[int] = None
        # 逐段解析，避免 "2 QPM / 10 QPM burst" 中前一段被后一段的 burst 说明误导。
        for part in _SEPARATOR_RE.split(text):
            match = _QUANTITY_RE.search(part)
            if match is None:
                continue
            count = int(match.group("count"))
            window = _UNIT_WINDOW[match.group("unit").casefold()]
            if "burst" in part.casefold():
                burst = count
            else:
                budgets.append(cls(count, window))
        if not budgets:
            if burst is None:
                raise ValueError(f"无法从 {text!r} 中解析频率限制")
            # 仅包含 burst 容量时，按同一 60 秒窗口作为持续速率使用。
            return (cls(burst, 60.0),)
        if burst is not None:
            budgets[0] = replace(budgets[0], burst=max(burst, budgets[0].limit))
        return tuple(budgets)

    def describe(self) -> str:
        suffix = f" burst={self.burst}" if self.burst is not None else ""
        return f"{self.limit}/{self.window:g}s{suffix}"


@dataclass(frozen=True)
class MessageQuota:
    """消息类接口额外叠加的主动消息配额。

    ``bot_budgets`` 为机器人维度的全局配额，``relationship_budgets`` 按接收方
    （群聊、用户或子频道）单独计数，两者均仅作用于主动消息。
    ``always_budgets`` 对主动与被动消息同时生效（例如子频道每秒 5 条）。
    """

    bot_budgets: Tuple[RateLimitBudget, ...] = ()
    relationship_budgets: Tuple[RateLimitBudget, ...] = ()
    always_budgets: Tuple[RateLimitBudget, ...] = ()


@dataclass(frozen=True)
class RouteRule:
    """单个接口的频率限制规则。"""

    budgets: Tuple[RateLimitBudget, ...] = ()
    quota: Optional[MessageQuota] = None

    def describe(self) -> str:
        parts = [budget.describe() for budget in self.budgets]
        return " + ".join(parts) if parts else "-"


class _TrieNode:
    __slots__ = ("static", "wildcard", "rule_key", "order")

    def __init__(self) -> None:
        self.static: Dict[str, _TrieNode] = {}
        self.wildcard: Optional[_TrieNode] = None
        self.rule_key: Optional[str] = None
        self.order: int = -1


class _RouteIndex:
    __slots__ = ("_roots",)

    def __init__(self, keys: Iterable[str]) -> None:
        self._roots: Dict[Tuple[str, int], _TrieNode] = {}
        for order, key in enumerate(keys):
            try:
                key_method, template = key.split(" ", 1)
            except ValueError:  # pragma: no cover - 规则表由该模块维护。
                continue
            segments = _segments(template)
            root_key = (key_method, len(segments))
            node = self._roots.get(root_key)
            if node is None:
                node = _TrieNode()
                self._roots[root_key] = node
            for segment in segments:
                if segment == "{}":
                    if node.wildcard is None:
                        node.wildcard = _TrieNode()
                    node = node.wildcard
                else:
                    child = node.static.get(segment)
                    if child is None:
                        child = _TrieNode()
                        node.static[segment] = child
                    node = child
            if node.rule_key is None:
                node.rule_key = key
                node.order = order

    def match(self, method: str, wanted: Tuple[str, ...]) -> Optional[str]:
        root = self._roots.get((method, len(wanted)))
        if root is None:
            return None
        best_key: Optional[str] = None
        best_score = -1
        best_order = 0
        total = len(wanted)
        stack: List[Tuple[_TrieNode, int, int]] = [(root, 0, 0)]
        while stack:
            node, index, score = stack.pop()
            if index == total:
                if node.rule_key is not None and (
                    score > best_score or (score == best_score and node.order < best_order)
                ):
                    best_score = score
                    best_order = node.order
                    best_key = node.rule_key
                continue
            if node.wildcard is not None:
                stack.append((node.wildcard, index + 1, score))
            static_child = node.static.get(wanted[index])
            if static_child is not None:
                stack.append((static_child, index + 1, score + 1))
        return best_key


class _RuleTable(dict):
    # 在保持 dict 兼容的同时跟踪变更版本号，使路由前缀树索引自动与规则表同步。

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._version = 0
        self._index: Optional[_RouteIndex] = None
        self._index_version = -1

    def _bump(self) -> None:
        self._version += 1

    def __setitem__(self, key: str, value: RouteRule) -> None:
        if key not in self:
            self._bump()
        super().__setitem__(key, value)

    def __delitem__(self, key: str) -> None:
        super().__delitem__(key)
        self._bump()

    def clear(self) -> None:
        super().clear()
        self._bump()

    def pop(self, *args: Any) -> Any:
        result = super().pop(*args)
        self._bump()
        return result

    def popitem(self) -> Tuple[str, RouteRule]:
        result = super().popitem()
        self._bump()
        return result

    def setdefault(self, key: str, default: Any = None) -> Any:
        if key not in self:
            self._bump()
        return super().setdefault(key, default)

    def update(self, *args: Any, **kwargs: Any) -> None:
        super().update(*args, **kwargs)
        self._bump()

    def match(self, method: str, wanted: Tuple[str, ...]) -> Optional[str]:
        if self._index is None or self._index_version != self._version:
            self._index = _RouteIndex(self.keys())
            self._index_version = self._version
        return self._index.match(method, wanted)


# 按 QQ 开放平台接口文档核对后的默认频率限制表。
DEFAULT_ROUTE_RULES: Dict[str, RouteRule] = _RuleTable(
    {
        "GET /users/@me": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /users/@me/guilds": RouteRule((RateLimitBudget(50, 1.0),)),
        "POST /users/@me/dms": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /gateway/bot": RouteRule((RateLimitBudget(2, 60.0, burst=10),)),
        "GET /gateway": RouteRule((RateLimitBudget(2, 60.0, burst=10),)),
        "GET /guilds/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /guilds/{}/channels": RouteRule((RateLimitBudget(50, 1.0),)),
        "POST /guilds/{}/channels": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /guilds/{}/roles": RouteRule((RateLimitBudget(50, 1.0),)),
        "POST /guilds/{}/roles": RouteRule((RateLimitBudget(50, 1.0),)),
        "PATCH /guilds/{}/roles/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /guilds/{}/roles/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "PUT /guilds/{}/members/{}/roles/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /guilds/{}/members/{}/roles/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /guilds/{}/members": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /guilds/{}/members/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /guilds/{}/members/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /guilds/{}/roles/{}/members": RouteRule((RateLimitBudget(50, 1.0),)),
        "PATCH /guilds/{}/mute": RouteRule((RateLimitBudget(50, 1.0),)),
        "PATCH /guilds/{}/members/{}/mute": RouteRule((RateLimitBudget(50, 1.0),)),
        "POST /guilds/{}/announces": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /guilds/{}/announces/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /guilds/{}/api_permission": RouteRule((RateLimitBudget(50, 1.0),)),
        "POST /guilds/{}/api_permission/demand": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /channels/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "PATCH /channels/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /channels/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /channels/{}/voice/members": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /channels/{}/members/{}/permissions": RouteRule((RateLimitBudget(50, 1.0),)),
        "PUT /channels/{}/members/{}/permissions": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /channels/{}/roles/{}/permissions": RouteRule((RateLimitBudget(50, 1.0),)),
        "PUT /channels/{}/roles/{}/permissions": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /channels/{}/messages/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "PATCH /channels/{}/messages/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /channels/{}/messages/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "POST /channels/{}/audio": RouteRule((RateLimitBudget(50, 1.0),)),
        "PUT /channels/{}/mic": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /channels/{}/mic": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /channels/{}/schedules": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /channels/{}/schedules/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "POST /channels/{}/schedules": RouteRule((RateLimitBudget(50, 1.0),)),
        "PATCH /channels/{}/schedules/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /channels/{}/schedules/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "PUT /channels/{}/messages/{}/reactions/{}/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /channels/{}/messages/{}/reactions/{}/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /channels/{}/messages/{}/reactions/{}/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /channels/{}/pins": RouteRule((RateLimitBudget(50, 1.0),)),
        "PUT /channels/{}/pins/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /channels/{}/pins/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /channels/{}/threads": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /channels/{}/threads/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "PUT /channels/{}/threads": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /channels/{}/threads/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "PUT /interactions/{}": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /v2/users/{}/info": RouteRule((RateLimitBudget(10, 1.0),)),
        # 群聊与单聊消息接口级上限均为 100 QPS，主动消息另受机器人维度与单关系配额约束（参见 PROACTIVE_BOT_BUDGETS）。
        "POST /v2/groups/{}/messages": RouteRule(
            (RateLimitBudget(100, 1.0),),
            MessageQuota(
                relationship_budgets=(RateLimitBudget(20, 60.0), RateLimitBudget(1000, _DAILY_WINDOW)),
            ),
        ),
        "POST /v2/users/{}/messages": RouteRule(
            (RateLimitBudget(100, 1.0),),
            MessageQuota(
                relationship_budgets=(RateLimitBudget(20, 60.0), RateLimitBudget(1000, _DAILY_WINDOW)),
            ),
        ),
        "POST /v2/users/{}/stream_messages": RouteRule((RateLimitBudget(50, 1.0),)),
        "DELETE /v2/users/{}/messages/{}": RouteRule((RateLimitBudget(10, 1.0),)),
        "DELETE /v2/groups/{}/messages/{}": RouteRule((RateLimitBudget(10, 1.0),)),
        # 子频道每 1 秒最多 5 条消息，主动推送默认每天每子频道 20 条。
        "POST /channels/{}/messages": RouteRule(
            (RateLimitBudget(50, 1.0),),
            MessageQuota(
                relationship_budgets=(RateLimitBudget(20, _DAILY_WINDOW),),
                always_budgets=(RateLimitBudget(5, 1.0),),
            ),
        ),
        # 频道私聊每个机器人每天对单个用户上限 2 条，全量累计上限 200 条主动消息。
        "POST /dms/{}/messages": RouteRule(
            (RateLimitBudget(50, 1.0),),
            MessageQuota(
                bot_budgets=(RateLimitBudget(200, _DAILY_WINDOW),),
                relationship_budgets=(RateLimitBudget(2, _DAILY_WINDOW),),
            ),
        ),
        "POST /v2/groups/{}/files": RouteRule((RateLimitBudget(50, 1.0),)),
        "POST /v2/users/{}/files": RouteRule((RateLimitBudget(50, 1.0),)),
        "POST /v2/groups/{}/upload_prepare": RouteRule((RateLimitBudget(10, 1.0),)),
        "POST /v2/groups/{}/upload_part_finish": RouteRule((RateLimitBudget(10, 1.0),)),
        "POST /v2/users/{}/upload_prepare": RouteRule((RateLimitBudget(10, 1.0),)),
        "POST /v2/users/{}/upload_part_finish": RouteRule((RateLimitBudget(10, 1.0),)),
        "POST /v2/media-images/prepare": RouteRule((RateLimitBudget(10, 1.0),)),
        "POST /v2/media-images/complete": RouteRule((RateLimitBudget(10, 1.0),)),
        "GET /v2/media-images": RouteRule((RateLimitBudget(30, 1.0),)),
        "DELETE /v2/media-images/{}/delete": RouteRule((RateLimitBudget(10, 1.0),)),
        "POST /v2/generate_url_link": RouteRule((RateLimitBudget(50, 1.0),)),
        "GET /v2/groups/{}/announces": RouteRule((RateLimitBudget(30, 1.0),)),
        "GET /v2/groups/{}/bot_state": RouteRule((RateLimitBudget(30, 60.0),)),
        "GET /v2/groups/{}/info": RouteRule((RateLimitBudget(30, 1.0),)),
        "GET /v2/groups/{}/members": RouteRule((RateLimitBudget(60, 60.0),)),
        "GET /v2/groups/{}/members/{}": RouteRule((RateLimitBudget(30, 60.0),)),
        "GET /v2/groups/{}/join_request_list": RouteRule((RateLimitBudget(30, 60.0),)),
        "GET /v2/groups/{}/member_blacklist": RouteRule((RateLimitBudget(30, 60.0),)),
        "POST /v2/groups/{}/member_blacklist": RouteRule((RateLimitBudget(60, 60.0),)),
        "POST /v2/groups/{}/batch_remove_members": RouteRule((RateLimitBudget(30, 60.0),)),
        "GET /v2/groups/{}/restrict_chat_setting": RouteRule((RateLimitBudget(30, 60.0),)),
        "POST /v2/groups/{}/restrict_chat_setting": RouteRule((RateLimitBudget(60, 60.0),)),
        "POST /v2/groups/{}/approval_join_request/{}": RouteRule((RateLimitBudget(60, 60.0),)),
        "GET /v2/groups/join_approval_strategy": RouteRule((RateLimitBudget(60, 60.0),)),
        "POST /v2/groups/join_approval_strategy": RouteRule((RateLimitBudget(60, 60.0),)),
        "DELETE /v2/groups/join_approval_strategy/{}": RouteRule((RateLimitBudget(60, 60.0),)),
        "PATCH /v2/groups/join_approval_strategy/{}": RouteRule((RateLimitBudget(60, 60.0),)),
        "POST /v2/groups/join_approval_strategy/{}/execute": RouteRule((RateLimitBudget(60, 60.0),)),
        "POST /v2/groups/join_approval_strategy/{}/whitelist_users": RouteRule((RateLimitBudget(60, 60.0),)),
        "GET /v2/menu": RouteRule((RateLimitBudget(30, 60.0),)),
        "PUT /v2/menu": RouteRule((RateLimitBudget(5, 60.0),)),
        "GET /v2/panels": RouteRule((RateLimitBudget(30, 60.0),)),
        "POST /v2/panels": RouteRule((RateLimitBudget(10, 60.0),)),
        "GET /v2/panels/{}": RouteRule((RateLimitBudget(30, 60.0),)),
        "PUT /v2/panels/{}": RouteRule((RateLimitBudget(10, 60.0),)),
        "DELETE /v2/panels/{}": RouteRule((RateLimitBudget(10, 60.0),)),
        "PUT /v2/panels/{}/target": RouteRule((RateLimitBudget(60, 60.0),)),
    }
)

# 未在平台文档中单独标注频率的接口默认按每秒 50 次限制。
DEFAULT_BUDGETS: Tuple[RateLimitBudget, ...] = (RateLimitBudget(50, 1.0),)

# 认证等级控制主动消息的机器人维度配额，默认采用“已认证”档位。
PROACTIVE_BOT_BUDGETS: Dict[str, Dict[str, Tuple[RateLimitBudget, ...]]] = {
    "unverified": {
        "c2c": (RateLimitBudget(5, 1.0), RateLimitBudget(30, 60.0)),
        "group": (RateLimitBudget(30, 60.0),),
    },
    "certified": {
        "c2c": (RateLimitBudget(10, 1.0),),
        "group": (RateLimitBudget(60, 60.0),),
    },
}

_QUOTA_KINDS = {
    "POST /v2/groups/{}/messages": "group",
    "POST /v2/users/{}/messages": "c2c",
}


def match_route(method: str, path: str, table: Mapping[str, RouteRule]) -> Optional[str]:
    """将具体请求路径匹配到规则表中的路由模板，并返回对应的键。

    静态路径片段更多的模板优先匹配，确保 ``/v2/groups/join_approval_strategy``
    优先于 ``/v2/groups/{}/...`` 被命中。
    """

    wanted = _segments(path)
    if isinstance(table, _RuleTable):
        return table.match(method, wanted)
    best: Optional[str] = None
    best_score = -1
    for key in table:
        try:
            key_method, template = key.split(" ", 1)
        except ValueError:  # pragma: no cover - 规则表由该模块维护。
            continue
        if key_method != method:
            continue
        candidates = _segments(template)
        if len(candidates) != len(wanted):
            continue
        score = 0
        for candidate, actual in zip(candidates, wanted):
            if candidate == "{}":
                continue
            if candidate != actual:
                break
            score += 1
        else:
            if score > best_score:
                best_score = score
                best = key
    return best


class _TokenBucket:
    __slots__ = ("budget", "_clock", "tokens", "updated_at", "blocked_until", "warned")

    def __init__(self, budget: RateLimitBudget, clock: Callable[[], float]) -> None:
        self.budget = budget
        self._clock = clock
        self.tokens = budget.capacity
        self.updated_at = clock()
        self.blocked_until = 0.0
        self.warned = False

    def _refill(self, now: float) -> None:
        elapsed = now - self.updated_at
        if elapsed > 0:
            self.tokens = min(self.budget.capacity, self.tokens + elapsed * self.budget.rate)
            self.updated_at = now

    def delay(self, now: float) -> float:
        self._refill(now)
        if self.tokens >= 1.0:
            self.warned = False
            return max(0.0, self.blocked_until - now)
        missing = (1.0 - self.tokens) / self.budget.rate
        return max(missing, self.blocked_until - now)

    def consume(self, now: float) -> None:
        self._refill(now)
        self.tokens = max(0.0, self.tokens - 1.0)
        self.updated_at = now

    def penalise(self, now: float, seconds: float) -> None:
        self.blocked_until = max(self.blocked_until, now + max(0.0, seconds))
        # 惩罚期内清空可用令牌，避免惩罚结束后立即发出突发流量。
        self.tokens = 0.0
        self.updated_at = now

    def recoverable_at(self) -> float:
        missing = max(0.0, self.budget.capacity - self.tokens)
        refill_at = self.updated_at + (missing / self.budget.rate if missing > 0 else 0.0)
        return max(refill_at, self.blocked_until)

    def can_discard(self, now: float) -> bool:
        # 仅当令牌已补满且惩罚期结束时才可回收，避免静默重置已消耗的配额与退避状态。
        elapsed = now - self.updated_at
        restored = self.tokens if elapsed <= 0 else min(self.budget.capacity, self.tokens + elapsed * self.budget.rate)
        return restored >= self.budget.capacity and self.blocked_until <= now


class RequestPriority:
    """出站请求的排队优先级，数值越小越优先获取令牌。

    优先级仅控制等待队列中的放行顺序，保持整体速率上限不变，避免批量推送阻塞对话消息。
    """

    # 被动回复等对话消息优先发出，降低对话延迟。
    INTERACTIVE = 0
    # 常规 API 调用。
    NORMAL = 1
    # 主动推送或批量消息，允许适当延后发送。
    BULK = 2


def _priority_bucket(priority: int) -> int:
    if priority <= RequestPriority.INTERACTIVE:
        return 0
    if priority >= RequestPriority.BULK:
        return 2
    return 1


class _Waiter:
    __slots__ = ("bucket", "event", "granted", "cancelled")

    def __init__(self, bucket: int) -> None:
        self.bucket = bucket
        self.event = asyncio.Event()
        self.granted = False
        self.cancelled = False


class _PriorityGate:
    # 使用 3 条按优先级划分的双端队列实现 O(1) 入队、出队与低优先级防饥饿调度。
    __slots__ = ("_queues", "_counts", "_busy", "_served_since_low", "_low_priority_interval")

    def __init__(self, low_priority_interval: Optional[int]) -> None:
        self._queues: Tuple[Deque[_Waiter], Deque[_Waiter], Deque[_Waiter]] = (deque(), deque(), deque())
        self._counts: List[int] = [0, 0, 0]
        self._busy = False
        self._served_since_low = 0
        self._low_priority_interval = low_priority_interval

    @property
    def locked(self) -> bool:
        return self._busy

    @property
    def waiting(self) -> int:
        return self._counts[0] + self._counts[1] + self._counts[2]

    def waiting_by_priority(self) -> Dict[str, int]:
        return {
            "interactive": self._counts[0],
            "normal": self._counts[1],
            "bulk": self._counts[2],
        }

    async def acquire(self, priority: int) -> None:
        # 空闲且无人排队时直接占用，避免每个请求都创建 Event。
        if not self._busy and self.waiting == 0:
            self._busy = True
            return
        bucket = _priority_bucket(priority)
        waiter = _Waiter(bucket)
        self._queues[bucket].append(waiter)
        self._counts[bucket] += 1
        try:
            await waiter.event.wait()
        except BaseException:
            # 取消时若已获得所有权则必须移交后续等待者，否则通道会永久阻塞。
            if waiter.granted:
                self._hand_over()
            else:
                self._discard(waiter)
            raise

    def release(self) -> None:
        self._hand_over()

    def _discard(self, waiter: _Waiter) -> None:
        if waiter.cancelled or waiter.granted:
            return
        waiter.cancelled = True
        bucket = waiter.bucket
        self._counts[bucket] -= 1
        queue = self._queues[bucket]
        if self._counts[bucket] == 0:
            queue.clear()
            return
        while queue and (queue[0].cancelled or queue[0].granted):
            queue.popleft()
        while queue and (queue[-1].cancelled or queue[-1].granted):
            queue.pop()

    def _pop_bucket(self, bucket: int) -> Optional[_Waiter]:
        queue = self._queues[bucket]
        while queue:
            waiter = queue.popleft()
            if waiter.cancelled or waiter.granted:
                continue
            self._counts[bucket] -= 1
            return waiter
        return None

    def _select(self) -> Optional[_Waiter]:
        if (
            self._low_priority_interval is not None
            and self._served_since_low >= self._low_priority_interval
            and self._counts[2] > 0
        ):
            waiter = self._pop_bucket(2)
            if waiter is not None:
                self._served_since_low = 0
                return waiter
        for bucket in (0, 1, 2):
            if self._counts[bucket] == 0:
                continue
            waiter = self._pop_bucket(bucket)
            if waiter is not None:
                if bucket == 2:
                    self._served_since_low = 0
                else:
                    self._served_since_low += 1
                return waiter
        return None

    def _hand_over(self) -> None:
        waiter = self._select()
        if waiter is not None:
            # `granted` 赋值与 `event.set()` 之间无 await 切换点，取消不会插入中间状态。
            waiter.granted = True
            waiter.event.set()
            return
        self._busy = False


class _Channel:
    __slots__ = ("budgets", "gate", "buckets", "pending")

    def __init__(
        self,
        budgets: Sequence[RateLimitBudget],
        clock: Callable[[], float],
        low_priority_interval: Optional[int],
    ) -> None:
        self.budgets = tuple(budgets)
        self.gate = _PriorityGate(low_priority_interval)
        self.buckets = tuple(_TokenBucket(budget, clock) for budget in budgets)
        self.pending = 0

    def recoverable_at(self) -> float:
        return max((bucket.recoverable_at() for bucket in self.buckets), default=0.0)


class RateLimiter:
    """出站请求频率限制器，按接口、单关系与机器人维度排队控制速率。

    :param enabled: 停用后 :meth:`acquire` 立即返回。该开关仅在初始化时读取，运行时不应修改。
    :param max_concurrency: 可选的全局并发请求上限，传入 ``None`` 表示不限制。
    :param certification: 认证档位，取值为 ``"certified"``（默认）或 ``"unverified"``。未认证机器人必须明确指定 ``"unverified"``。
    :param route_rules: 覆盖或补充默认规则表，键格式为 ``"METHOD /path/{}/template"``。
    :param default_budgets: 未匹配到路由模板时采用的保守配额。
    :param max_buckets: 通道注册表上限，超出后按最久未使用顺序回收已恢复的通道。
    :param default_penalty: 收到 ``429`` 且响应缺少 ``Retry-After`` 时的默认惩罚秒数。
    :param max_pacing_window: 窗口长于该值的配额视为每日额度，仅输出告警日志而不阻塞发送。
    :param low_priority_interval: 连续放行多少个高或常规优先级请求后强制放行 1 个低优先级请求，传入 ``None`` 表示停用。
    :param clock: 时钟函数，便于测试注入。
    :param sleep: 异步休眠函数，便于测试注入。
    :param logger: 可选日志记录器。
    """

    def __init__(
        self,
        *,
        enabled: bool = True,
        max_concurrency: Optional[int] = None,
        certification: str = "certified",
        route_rules: Optional[Mapping[str, RouteRule]] = None,
        default_budgets: Sequence[RateLimitBudget] = DEFAULT_BUDGETS,
        max_buckets: int = DEFAULT_MAX_BUCKETS,
        default_penalty: float = DEFAULT_PENALTY_SECONDS,
        max_pacing_window: float = DEFAULT_MAX_PACING_WINDOW,
        low_priority_interval: Optional[int] = DEFAULT_LOW_PRIORITY_INTERVAL,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        if not isinstance(enabled, bool):
            raise TypeError("enabled 必须为布尔值")
        if certification not in PROACTIVE_BOT_BUDGETS:
            raise ValueError("certification 必须为 'unverified' 或 'certified'")
        if max_concurrency is not None:
            if isinstance(max_concurrency, bool) or not isinstance(max_concurrency, int) or max_concurrency <= 0:
                raise ValueError("max_concurrency 必须为正整数或 None")
        if isinstance(max_buckets, bool) or not isinstance(max_buckets, int) or max_buckets <= 0:
            raise ValueError("max_buckets 必须为正整数")
        if default_penalty < 0:
            raise ValueError("default_penalty 不能为负数")
        if max_pacing_window <= 0:
            raise ValueError("max_pacing_window 必须大于 0")
        if low_priority_interval is not None and (
            isinstance(low_priority_interval, bool)
            or not isinstance(low_priority_interval, int)
            or low_priority_interval <= 0
        ):
            raise ValueError("low_priority_interval 必须为正整数或 None")

        self.enabled = enabled
        self.max_concurrency = max_concurrency
        self.certification = certification
        self.default_penalty = float(default_penalty)
        self.max_buckets = max_buckets
        self.max_pacing_window = float(max_pacing_window)
        self.low_priority_interval = low_priority_interval
        self._clock = clock
        self._sleep = sleep
        self._logger = logger or get_logger("botpy.protocol.ratelimit")
        self._rules: Dict[str, RouteRule] = _RuleTable(DEFAULT_ROUTE_RULES)
        if route_rules:
            for raw_key, rule in route_rules.items():
                if not isinstance(rule, RouteRule):
                    raise TypeError("route_rules 的值必须为 RouteRule 实例")
                method, _, template = raw_key.partition(" ")
                if not method or not template:
                    raise ValueError(f"路由规则键格式必须为 'POST /path'，当前值为 {raw_key!r}")
                self._rules[f"{method.upper()} {normalise_template(template)}"] = rule
        self._default_budgets = tuple(default_budgets)
        self._channels: "OrderedDict[Tuple[Any, ...], _Channel]" = OrderedDict()
        self._next_evict_at = 0.0
        self._semaphore = asyncio.Semaphore(max_concurrency) if max_concurrency else None
        self._log_certification_hint()

    def _log_certification_hint(self) -> None:
        # 平台未提供查询认证等级的接口，启动时提示当前生效档位以便未认证机器人及时调整。
        if not self.enabled:
            return
        budgets = PROACTIVE_BOT_BUDGETS[self.certification]
        summary = "，".join(
            f"{label} {' + '.join(budget.describe() for budget in budgets[kind])}"
            for kind, label in (("c2c", "单聊"), ("group", "群聊"))
            if budgets.get(kind)
        )
        if self.certification == "certified":
            self._logger.info(
                "[botpy] 主动消息按“已认证”档位控制速率（%s）。若机器人未通过企业或个人认证，"
                "请设置 rate_limit={'certification': 'unverified'}，否则会超出平台配额并触发频率限制。",
                summary,
            )
        else:
            self._logger.info("[botpy] 主动消息按“未认证”档位控制速率（%s）。", summary)

    @property
    def route_rules(self) -> Mapping[str, RouteRule]:
        return dict(self._rules)

    async def acquire(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        route_template: Optional[str] = None,
        priority: Optional[int] = None,
    ) -> None:
        """为当前协程获取发送配额，必要时排队等待。

        省略 ``priority`` 时按请求语义自动判定。携带 ``msg_id`` 或 ``event_id`` 的被动回复
        按对话优先级优先放行，主动消息按批量优先级排在其后。
        """

        if not self.enabled:
            return
        planned, resolved = self._resolve(
            method,
            path,
            json_body=json_body,
            route_template=route_template,
            priority=priority,
        )
        for key, budgets in planned:
            await self._acquire_channel(key, budgets, resolved)

    async def acquire_slot(self) -> None:
        """占用 1 个全局并发请求名额，未配置 ``max_concurrency`` 时直接返回。"""

        if self.enabled and self._semaphore is not None:
            await self._semaphore.acquire()

    def release_slot(self) -> None:
        if self.enabled and self._semaphore is not None:
            self._semaphore.release()

    def notify_rate_limited(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        route_template: Optional[str] = None,
        retry_after: Optional[float] = None,
    ) -> None:
        """平台返回 ``429`` 后追加惩罚等待时间，使同通道的后续请求统一退避。"""

        if not self.enabled:
            return
        penalty = self.default_penalty if retry_after is None else max(0.0, float(retry_after))
        now = self._clock()
        for key, budgets in self._plan(method, path, json_body=json_body, route_template=route_template)[1]:
            channel = self._channel(key, budgets)
            for bucket in channel.buckets:
                bucket.penalise(now, penalty)
        if penalty > 0:
            self._logger.debug(
                "[botpy] 触发平台频率限制，%s %s 暂停 %.3f 秒后重试",
                method,
                path,
                penalty,
            )

    def snapshot(self) -> Dict[str, Any]:
        """返回等待队列快照，便于可观测性集成。"""

        channels = []
        for key, channel in self._channels.items():
            channels.append(
                {
                    "key": " ".join(str(part) for part in key),
                    "pending": channel.pending,
                    "waiting_by_priority": channel.gate.waiting_by_priority(),
                    "budgets": [budget.describe() for budget in channel.budgets],
                    "available": [round(bucket.tokens, 3) for bucket in channel.buckets],
                }
            )
        return {
            "enabled": self.enabled,
            "certification": self.certification,
            "rules": len(self._rules),
            "channels": channels,
        }

    def plan_for(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        route_template: Optional[str] = None,
    ) -> List[Tuple[Tuple[Any, ...], Tuple[RateLimitBudget, ...]]]:
        """返回指定请求对应的通道与配额计划，便于配置核对与测试验证。"""

        return self._plan(method, path, json_body=json_body, route_template=route_template)[1]

    def _resolve(
        self,
        method: str,
        path: str,
        *,
        json_body: Any,
        route_template: Optional[str],
        priority: Optional[int],
    ) -> Tuple[List[Tuple[Tuple[Any, ...], Tuple[RateLimitBudget, ...]]], int]:
        matched, planned = self._plan(method, path, json_body=json_body, route_template=route_template)
        if priority is None:
            priority = self._derive_priority(matched, json_body)
        return planned, priority

    def _derive_priority(self, matched: Optional[str], json_body: Any) -> int:
        if matched is None or self._rules[matched].quota is None:
            return RequestPriority.NORMAL
        if is_passive_reply_payload(json_body):
            return RequestPriority.INTERACTIVE
        return RequestPriority.BULK

    def _plan(
        self,
        method: str,
        path: str,
        *,
        json_body: Any,
        route_template: Optional[str],
    ) -> Tuple[Optional[str], List[Tuple[Tuple[Any, ...], Tuple[RateLimitBudget, ...]]]]:
        method = str(method).upper()
        template = normalise_template(route_template) if route_template else None
        matched = None
        if template is not None:
            candidate = f"{method} {template}"
            matched = candidate if candidate in self._rules else match_route(method, template, self._rules)
        if matched is None:
            matched = match_route(method, path, self._rules)

        planned: "OrderedDict[Tuple[Any, ...], Tuple[RateLimitBudget, ...]]" = OrderedDict()

        def add(key: Tuple[Any, ...], budgets: Sequence[RateLimitBudget]) -> None:
            if not budgets:
                return
            # 同一通道的配额必须合并为固定集合，避免因配额变化反复重建通道导致令牌状态丢失。
            existing = planned.get(key, ())
            merged = list(existing)
            for budget in budgets:
                if budget not in merged:
                    merged.append(budget)
            planned[key] = tuple(merged)

        if matched is not None:
            rule = self._rules[matched]
            add(("route", matched), rule.budgets)
        elif self._default_budgets:
            # 未命中预设规则时优先按路由模板创建通道桶，防止具体实体 ID 造成通道数量膨胀。
            fallback_template = template or normalise_template(path)
            add(("route", f"{method} {fallback_template}"), self._default_budgets)

        if matched is not None:
            quota = self._rules[matched].quota
            if quota is not None:
                resource = self._resource_id(matched, path)
                # 主动与被动消息共用接口，但单关系配额仅对主动消息生效，因此使用独立通道键以保持各类配额集合恒定。
                if quota.always_budgets and resource:
                    add(("relationship", matched, resource), quota.always_budgets)
                if self._is_proactive(quota, json_body):
                    budget_kind = _QUOTA_KINDS.get(matched)
                    # 规则中明确声明的机器人维度配额优先，否则按认证等级采用默认档位。
                    bot_budgets = quota.bot_budgets
                    if not bot_budgets and budget_kind:
                        bot_budgets = PROACTIVE_BOT_BUDGETS[self.certification].get(budget_kind, ())
                    add(("bot", "proactive", budget_kind or matched), bot_budgets)
                    if quota.relationship_budgets and resource:
                        add(("proactive", matched, resource), quota.relationship_budgets)

        # 按固定顺序加锁，避免同一请求持有多个通道锁时与其他请求发生循环死锁。
        return matched, sorted(planned.items(), key=lambda item: item[0])

    @staticmethod
    def _is_proactive(quota: MessageQuota, json_body: Any) -> bool:
        if not quota.bot_budgets and not quota.relationship_budgets:
            return False
        if not isinstance(json_body, Mapping):
            return True
        return not is_passive_reply_payload(json_body)

    @staticmethod
    def _resource_id(matched: str, path: str) -> Optional[str]:
        _method, _, template = matched.partition(" ")
        template_segments = _segments(template)
        actual_segments = _segments(path)
        if len(template_segments) != len(actual_segments):
            return None
        for template_segment, actual_segment in zip(template_segments, actual_segments):
            if template_segment == "{}":
                return actual_segment
        return None

    def _channel(self, key: Tuple[Any, ...], budgets: Sequence[RateLimitBudget]) -> _Channel:
        channel = self._channels.get(key)
        if channel is not None and channel.budgets == tuple(budgets):
            self._channels.move_to_end(key)
            return channel
        channel = _Channel(budgets, self._clock, self.low_priority_interval)
        self._channels[key] = channel
        self._channels.move_to_end(key)
        self._evict()
        return channel

    def _evict(self) -> None:
        if len(self._channels) <= self.max_buckets:
            self._next_evict_at = 0.0
            return
        now = self._clock()
        if now < self._next_evict_at:
            return
        # 仅回收空闲且令牌桶已完全恢复的旧通道。若全部通道均未恢复，记录最早可恢复时刻以避免每次插入重复全表扫描。
        earliest = math.inf
        has_active = False
        for key in list(self._channels.keys())[:-1]:
            if len(self._channels) <= self.max_buckets:
                break
            channel = self._channels[key]
            if channel.gate.locked or channel.pending:
                has_active = True
                continue
            if all(bucket.can_discard(now) for bucket in channel.buckets):
                del self._channels[key]
            else:
                earliest = min(earliest, channel.recoverable_at())
        if len(self._channels) <= self.max_buckets:
            self._next_evict_at = 0.0
        elif not has_active and earliest < math.inf:
            self._next_evict_at = earliest
        else:
            self._next_evict_at = 0.0

    async def _acquire_channel(
        self,
        key: Tuple[Any, ...],
        budgets: Sequence[RateLimitBudget],
        priority: int,
    ) -> None:
        channel = self._channel(key, budgets)
        channel.pending += 1
        try:
            # 每个通道按优先级排队获取令牌，使同一通道的请求保持均匀间隔且高优先级请求先获得令牌。
            await channel.gate.acquire(priority)
            try:
                while True:
                    now = self._clock()
                    delay = 0.0
                    for bucket in channel.buckets:
                        waiting = bucket.delay(now)
                        if waiting <= 0:
                            continue
                        if bucket.budget.window > self.max_pacing_window:
                            # 每日上限属于配额而非短时速率，阻塞等待会导致请求停滞数小时，此处仅告警并放行。
                            if not bucket.warned:
                                bucket.warned = True
                                self._logger.warning(
                                    "[botpy] %s 的 %s 配额已用尽，本次请求仍会发出，可能被平台拒绝",
                                    " ".join(str(part) for part in key),
                                    bucket.budget.describe(),
                                )
                            continue
                        delay = max(delay, waiting)
                    if delay <= 0:
                        for bucket in channel.buckets:
                            bucket.consume(now)
                        if self._next_evict_at > 0.0:
                            self._next_evict_at = min(self._next_evict_at, channel.recoverable_at())
                        return
                    if self._logger.isEnabledFor(logging.DEBUG):
                        self._logger.debug(
                            "[botpy] 频率限制排队 %s，等待 %.3f 秒",
                            " ".join(str(part) for part in key),
                            delay,
                        )
                    await self._sleep(delay)
            finally:
                channel.gate.release()
        finally:
            channel.pending -= 1


def build_limiter(
    value: Any = None,
    *,
    enabled: bool = True,
) -> Optional[RateLimiter]:
    """将 ``Client(rate_limit=...)`` 的配置规范化为 :class:`RateLimiter` 或 ``None``。"""

    if value is None or value is True:
        return RateLimiter(enabled=enabled) if enabled else None
    if value is False:
        return None
    if isinstance(value, RateLimiter):
        return value
    if isinstance(value, Mapping):
        options = dict(value)
        options.setdefault("enabled", enabled)
        return RateLimiter(**options)
    raise TypeError("rate_limit 必须为布尔值、RateLimiter 参数映射或 RateLimiter 实例")
