# -*- coding: utf-8 -*-
import asyncio
import random
import time
from collections.abc import Sequence
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Protocol, Union

from .._internal.logging import get_logger
from .errors import ApiError, RateLimitError, extract_exception_error_code, is_server_error_code
from .http import compute_backoff_delay, validate_jitter_ratio
from .message import StreamInputState, normalize_suggest_prompt


DEFAULT_STREAM_THROTTLE_MS = 500
MIN_STREAM_THROTTLE_MS = 300
MAX_STREAM_RETRIES = 3
STREAM_RETRY_BASE_DELAY = 1.0


class StreamMessageApi(Protocol):
    async def post_c2c_stream_message(self, openid: str, **payload: Any) -> Any:
        ...


class StreamSession:
    """管理单条单聊 ``replace`` 模式流式消息会话。

    ``update()`` 接收截至当前的完整正文，所有分片共享同一个 ``msg_seq``，仅 ``index`` 递增。
    需要附带自动建议时，可在正文结束后调用 ``start_suggest()`` 发送状态 11，再调用
    ``complete(suggest_prompt=...)`` 发送状态 20 帧。
    """

    def __init__(
        self,
        api: StreamMessageApi,
        *,
        openid: str,
        msg_id: str,
        event_id: str,
        msg_seq: int,
        throttle_ms: int = DEFAULT_STREAM_THROTTLE_MS,
        content_type: str = "markdown",
        is_wakeup: Optional[bool] = None,
        retry_jitter: float = 0.0,
        jitter_random: Callable[[], float] = random.random,
        logger: Any = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not openid:
            raise ValueError("必须提供非空 openid")
        if not msg_id:
            raise ValueError("必须提供非空 msg_id")
        if not event_id:
            raise ValueError("必须提供非空 event_id")
        if not isinstance(msg_seq, int) or isinstance(msg_seq, bool):
            raise TypeError("msg_seq 必须为整数")
        if not isinstance(throttle_ms, int) or isinstance(throttle_ms, bool):
            raise TypeError("throttle_ms 必须为整数")
        if content_type not in {"text", "markdown"}:
            raise ValueError("content_type 必须为 'text' 或 'markdown'")
        if is_wakeup is not None and not isinstance(is_wakeup, bool):
            raise TypeError("is_wakeup 必须为布尔值或 None")
        self.retry_jitter = validate_jitter_ratio(retry_jitter, "retry_jitter")
        if not callable(jitter_random):
            raise TypeError("jitter_random 必须为可调用对象")

        self.api = api
        self.openid = openid
        self.msg_id = msg_id
        self.event_id = event_id
        self.msg_seq = msg_seq
        self.throttle_seconds = max(throttle_ms, MIN_STREAM_THROTTLE_MS) / 1000
        self.content_type = content_type
        self.is_wakeup = is_wakeup
        self._jitter_random = jitter_random
        self.logger = logger or get_logger("botpy.protocol.streaming")
        self._sleep = sleep
        self._clock = clock

        self._stream_msg_id: Optional[str] = None
        self._index = 0
        self._last_flush_at = 0.0
        self._last_sent_text = ""
        self._pending_text = ""
        self._timer_task: Optional[asyncio.Task] = None
        self._flush_lock = asyncio.Lock()
        self._suggest_generating = False
        self._completed = False

    @property
    def completed(self) -> bool:
        return self._completed

    @property
    def suggest_generating(self) -> bool:
        """当前流式会话是否已进入自动建议生成阶段（状态 11）。"""

        return self._suggest_generating

    @property
    def stream_message_id(self) -> Optional[str]:
        return self._stream_msg_id

    async def update(self, full_text: str) -> None:
        """更新当前完整正文，并按节流间隔发送生成中（状态 1）分片。

        :param full_text: 截至当前的完整消息正文。
        :raises TypeError: ``full_text`` 不是字符串时抛出。
        :raises RuntimeError: 会话已进入自动建议生成阶段后调用时抛出。
        """

        if self._completed:
            return
        if self._suggest_generating:
            raise RuntimeError("进入自动建议生成阶段后无法继续更新流式正文")
        if not isinstance(full_text, str):
            raise TypeError("full_text 必须为字符串")

        self._pending_text = full_text
        if self._flush_lock.locked():
            return

        elapsed = self._clock() - self._last_flush_at
        if elapsed >= self.throttle_seconds:
            await self._flush(input_state=StreamInputState.GENERATING)
            return

        if self._timer_task is None or self._timer_task.done():
            delay = max(0.0, self.throttle_seconds - elapsed)
            self._timer_task = asyncio.create_task(self._flush_after(delay))

    async def start_suggest(self, full_text: Optional[str] = None) -> Any:
        """发送自动建议生成中（状态 11）分片，用于正文结束后生成自动建议。

        :param full_text: 可选的最终正文内容，传入时会在发送状态 11 分片前更新待发送正文。
        :return: 平台返回的流式消息响应，会话已结束时返回 ``None``。
        :raises TypeError: ``full_text`` 不是字符串或 ``None`` 时抛出。
        """

        if self._completed:
            return None
        if full_text is not None:
            if not isinstance(full_text, str):
                raise TypeError("full_text 必须为字符串")
            self._pending_text = full_text
        self._suggest_generating = True
        self._cancel_timer()
        return await self._flush(input_state=StreamInputState.SUGGEST_GENERATING)

    async def complete(
        self,
        suggest_prompt: Optional[Sequence[Union[str, Mapping[str, Any]]]] = None,
    ) -> Any:
        """发送最终结束帧并结束流式会话。

        传入 ``suggest_prompt`` 或已调用 ``start_suggest()`` 时发送状态 20（消息发送完成），
        否则发送状态 10（生成结束）。重复调用不会重复发送。

        :param suggest_prompt: 可选自动建议列表，支持 1 至 3 条非空字符串或 ``SuggestPrompt`` 字典，
            每条不超过 20 个字符。
        :return: 平台返回的最终帧响应，会话已结束时返回 ``None``。
        :raises TypeError: ``suggest_prompt`` 或其元素类型不符合要求时抛出。
        :raises ValueError: ``suggest_prompt`` 数量或文本长度不符合要求时抛出。
        """

        if self._completed:
            return None
        normalized_prompts = normalize_suggest_prompt(suggest_prompt) if suggest_prompt is not None else None
        final_state = (
            StreamInputState.COMPLETED
            if normalized_prompts is not None or self._suggest_generating
            else StreamInputState.DONE
        )
        self._completed = True
        self._cancel_timer()
        return await self._flush(input_state=final_state, suggest_prompt=normalized_prompts)

    def cancel(self) -> None:
        """取消会话并停止后续节流发送。"""

        self._completed = True
        self._cancel_timer()

    async def _flush_after(self, delay: float) -> None:
        try:
            await self._sleep(delay)
            if not self._completed and not self._suggest_generating:
                await self._flush(input_state=StreamInputState.GENERATING)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            self.logger.error("[botpy] 流式消息节流发送失败：%s", exc)
        finally:
            if self._timer_task is asyncio.current_task():
                self._timer_task = None

    async def _flush(
        self,
        *,
        done: bool = False,
        input_state: Optional[StreamInputState] = None,
        suggest_prompt: Optional[List[Dict[str, str]]] = None,
    ) -> Any:
        state = (
            input_state if input_state is not None else (StreamInputState.DONE if done else StreamInputState.GENERATING)
        )
        is_generating = state == StreamInputState.GENERATING
        async with self._flush_lock:
            result = None
            while True:
                text = self._pending_text
                if is_generating and text == self._last_sent_text:
                    return result

                payload: Dict[str, Any] = {
                    "input_mode": "replace",
                    "input_state": int(state),
                    "content_type": self.content_type,
                    "content_raw": text,
                    "event_id": self.event_id,
                    "msg_id": self.msg_id,
                    "msg_seq": self.msg_seq,
                    "index": self._next_index(),
                }
                if self.is_wakeup is not None:
                    payload["is_wakeup"] = self.is_wakeup
                if self._stream_msg_id:
                    payload["stream_msg_id"] = self._stream_msg_id
                if suggest_prompt is not None:
                    payload["suggest_prompt"] = suggest_prompt

                result = await self._send_with_retry(payload)
                if isinstance(result, Mapping) and result.get("id") and not self._stream_msg_id:
                    self._stream_msg_id = str(result["id"])
                self._last_sent_text = text
                self._last_flush_at = self._clock()

                if not is_generating or self._completed or self._suggest_generating or self._pending_text == text:
                    return result

    async def _send_with_retry(self, payload: dict) -> Any:
        for attempt in range(MAX_STREAM_RETRIES + 1):
            try:
                return await self.api.post_c2c_stream_message(self.openid, **payload)
            except Exception as exc:
                if not self._is_retryable_error(exc) or attempt >= MAX_STREAM_RETRIES:
                    raise
                raw_retry_after = getattr(exc, "retry_after", None)
                retry_after = (
                    float(raw_retry_after)
                    if isinstance(raw_retry_after, (int, float))
                    and not isinstance(raw_retry_after, bool)
                    and raw_retry_after > 0
                    else None
                )
                delay = compute_backoff_delay(
                    STREAM_RETRY_BASE_DELAY,
                    attempt,
                    jitter=self.retry_jitter,
                    jitter_random=self._jitter_random,
                    retry_after=retry_after,
                )
                self.logger.debug(
                    "[botpy] 流式消息发送受限或服务端异常，%.1f 秒后重试（第 %d/%d 次）",
                    delay,
                    attempt + 1,
                    MAX_STREAM_RETRIES,
                )
                await self._sleep(delay)
                payload["index"] = self._next_index()
        return None

    def _next_index(self) -> int:
        current = self._index
        self._index += 1
        return current

    def _cancel_timer(self) -> None:
        task = self._timer_task
        self._timer_task = None
        if task is not None and not task.done():
            task.cancel()

    @classmethod
    def _is_retryable_error(cls, exc: BaseException) -> bool:
        if cls._is_rate_limit_error(exc):
            return True
        return is_server_error_code(extract_exception_error_code(exc))

    @staticmethod
    def _is_rate_limit_error(exc: BaseException) -> bool:
        if isinstance(exc, RateLimitError):
            return True
        if isinstance(exc, ApiError) and exc.status == 429:
            return True
        return extract_exception_error_code(exc) in (429, 50002)
