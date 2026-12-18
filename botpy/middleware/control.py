import asyncio
from collections import OrderedDict, deque
from dataclasses import dataclass, field, replace
import time
from typing import Any, Callable, Deque, Dict, Literal, Optional

from .._internal.async_utils import maybe_await
from .base import Middleware, MiddlewareContext

# 滑动窗口频率限制器每个层级默认最多跟踪的独立键数量。
DEFAULT_RATE_LIMIT_MAX_KEYS = 10_000


@dataclass(frozen=True)
class RateLimitTier:
    max_requests: int
    window_seconds: float

    def __post_init__(self) -> None:
        if self.max_requests < 1:
            raise ValueError("max_requests 必须大于 0")
        if self.window_seconds <= 0:
            raise ValueError("window_seconds 必须大于 0")


class _SlidingWindow:
    def __init__(self, tier: RateLimitTier, *, max_keys: int = DEFAULT_RATE_LIMIT_MAX_KEYS) -> None:
        if isinstance(max_keys, bool) or not isinstance(max_keys, int) or max_keys < 1:
            raise ValueError("max_keys 必须为正整数")
        self.tier = tier
        self.max_keys = max_keys
        self.buckets: "OrderedDict[str, Deque[float]]" = OrderedDict()

    def check(self, key: str) -> bool:
        now = time.monotonic()
        window = self.tier.window_seconds

        # 按最近放行时间从队首均摊淘汰已完全过期的键，避免历史 ID 常驻内存。
        while self.buckets:
            _oldest_key, oldest_bucket = next(iter(self.buckets.items()))
            if oldest_bucket and now - oldest_bucket[-1] <= window:
                break
            self.buckets.popitem(last=False)

        bucket = self.buckets.get(key)
        if bucket is not None:
            while bucket and now - bucket[0] > window:
                bucket.popleft()
            if len(bucket) >= self.tier.max_requests:
                return False
            bucket.append(now)
            self.buckets.move_to_end(key)
            return True

        while len(self.buckets) >= self.max_keys:
            self.buckets.popitem(last=False)
        self.buckets[key] = deque((now,))
        return True


def rate_limiter(
    *,
    per_sender: Optional[RateLimitTier] = None,
    per_group: Optional[RateLimitTier] = None,
    global_limit: Optional[RateLimitTier] = None,
    on_limit: Optional[Callable[[MiddlewareContext, str], Any]] = None,
    max_keys: int = DEFAULT_RATE_LIMIT_MAX_KEYS,
) -> Middleware:
    """基于滑动窗口提供发送者、会话与全局 3 级频率限制。"""

    if isinstance(max_keys, bool) or not isinstance(max_keys, int) or max_keys < 1:
        raise ValueError("max_keys 必须为正整数")
    sender_window = _SlidingWindow(per_sender, max_keys=max_keys) if per_sender else None
    group_window = _SlidingWindow(per_group, max_keys=max_keys) if per_group else None
    global_window = _SlidingWindow(global_limit, max_keys=1) if global_limit else None

    async def middleware(context: MiddlewareContext, next_call) -> None:
        sender_id = context.message.author_id or ""
        scope = context.reply_target.scope
        group_key = context.reply_target.target_id if scope in ("group", "channel") else sender_id
        checks = (
            ("global", global_window, "__global__"),
            ("per_group", group_window, group_key),
            ("per_sender", sender_window, sender_id),
        )
        for name, window, key in checks:
            if window is not None and not window.check(key):
                if on_limit is not None:
                    await maybe_await(on_limit(context, name))
                context.stop(f"rate-limit:{name}")
                return
        await next_call()

    return middleware


ConcurrencyStrategy = Literal["queue", "drop", "abort", "merge"]


@dataclass
class _Waiter:
    context: MiddlewareContext
    future: asyncio.Future
    granted: bool = False


@dataclass
class _TargetState:
    busy: bool = False
    active_context: Optional[MiddlewareContext] = None
    queue: Deque[_Waiter] = field(default_factory=deque)
    merge_buffer: list[_Waiter] = field(default_factory=list)


def concurrency_guard(
    *,
    strategy: ConcurrencyStrategy = "queue",
    max_queue: int = 3,
    max_processing_seconds: float = 0,
    on_drop: Optional[Callable[[MiddlewareContext], Any]] = None,
    on_merge: Optional[Callable[[list[MiddlewareContext]], MiddlewareContext]] = None,
    urgent_predicate: Optional[Callable[[MiddlewareContext], bool]] = None,
) -> Middleware:
    """按 ``ReplyTarget`` 串行处理消息，支持排队、丢弃、中止和合并策略。"""

    if strategy not in ("queue", "drop", "abort", "merge"):
        raise ValueError(f"未知的并发策略：{strategy}")
    if max_queue < 0:
        raise ValueError("max_queue 必须大于或等于 0")
    if max_processing_seconds < 0:
        raise ValueError("max_processing_seconds 必须大于或等于 0")

    states: Dict[str, _TargetState] = {}

    async def middleware(context: MiddlewareContext, next_call) -> None:
        key = f"{context.reply_target.scope}:{context.reply_target.target_id}"
        state = states.setdefault(key, _TargetState())

        if state.busy:
            disposition = await _handle_busy(
                states,
                key,
                state,
                context,
                strategy,
                max_queue,
                on_drop,
                on_merge,
                urgent_predicate,
            )
            if disposition == "skip":
                return
            if disposition == "parallel":
                await next_call()
                return
        else:
            state.busy = True

        state.active_context = context
        try:
            if max_processing_seconds > 0:
                try:
                    await asyncio.wait_for(next_call(), timeout=max_processing_seconds)
                except asyncio.TimeoutError:
                    context.abort("concurrency:processing-timeout")
            else:
                await next_call()
        finally:
            state.active_context = None
            _release_next(states, key, state, strategy, on_merge)

    return middleware


async def _handle_busy(
    states: Dict[str, _TargetState],
    key: str,
    state: _TargetState,
    context: MiddlewareContext,
    strategy: ConcurrencyStrategy,
    max_queue: int,
    on_drop,
    on_merge,
    urgent_predicate,
) -> Literal["owner", "parallel", "skip"]:
    if strategy == "drop":
        await _drop(context, on_drop, "concurrency:drop")
        return "skip"

    if strategy == "abort":
        if state.active_context is not None:
            state.active_context.abort("concurrency:abort")
        while state.queue:
            waiter = state.queue.popleft()
            waiter.context.abort("concurrency:superseded")
            if not waiter.future.done():
                waiter.future.set_result(False)

    if strategy == "merge" and urgent_predicate is not None and urgent_predicate(context):
        for waiter in state.merge_buffer:
            if not waiter.future.done():
                waiter.future.set_result(False)
        state.merge_buffer.clear()
        return "parallel"

    target_queue = state.merge_buffer if strategy == "merge" else state.queue
    if len(target_queue) >= max_queue:
        suffix = "merge-full" if strategy == "merge" else "queue-full"
        await _drop(context, on_drop, f"concurrency:{suffix}")
        return "skip"

    future = asyncio.get_running_loop().create_future()
    waiter = _Waiter(context=context, future=future)
    target_queue.append(waiter)
    try:
        return "owner" if bool(await future) else "skip"
    except BaseException:
        # 若等待协程在获得执行权后、恢复执行前被取消，必须立即移交所有权以防止目标永久死锁。
        if waiter.granted:
            _release_next(states, key, state, strategy, on_merge)
        else:
            try:
                target_queue.remove(waiter)
            except ValueError:
                pass
        raise


def _release_next(
    states: Dict[str, _TargetState],
    key: str,
    state: _TargetState,
    strategy: ConcurrencyStrategy,
    on_merge,
) -> None:
    if strategy == "merge" and state.merge_buffer:
        batch = [waiter for waiter in state.merge_buffer if not waiter.future.done()]
        state.merge_buffer.clear()
        if batch:
            contexts = [waiter.context for waiter in batch]
            try:
                survivor = on_merge(contexts) if on_merge is not None else _default_merge(contexts)
            except Exception as exc:
                contexts[0].log.error("[botpy] 合并并发消息失败：%s", exc)
                survivor = _default_merge(contexts)
            if survivor not in contexts:
                survivor = contexts[0]
            for waiter in batch:
                is_survivor = waiter.context is survivor
                if is_survivor:
                    waiter.granted = True
                waiter.future.set_result(is_survivor)
            state.busy = True
            return

    while state.queue:
        waiter = state.queue.popleft()
        if not waiter.future.done():
            waiter.granted = True
            waiter.future.set_result(True)
            state.busy = True
            return
    state.busy = False
    states.pop(key, None)


def _default_merge(contexts: list[MiddlewareContext]) -> MiddlewareContext:
    first = contexts[0]
    content_contexts = [context for context in contexts if context.message.content]
    if content_contexts:
        content = "\n".join(context.message.content for context in content_contexts)
        attachments = [
            attachment for context in content_contexts for attachment in context.message.attachments
        ]
        first.message = replace(first.message, content=content, attachments=attachments)
    return first


async def _drop(context: MiddlewareContext, callback, reason: str) -> None:
    if callback is not None:
        await maybe_await(callback(context))
    context.stop(reason)
