# -*- coding: utf-8 -*-
"""统一消息发送、被动回复序号与流式会话管理服务。"""

from collections import OrderedDict
from collections.abc import Sequence
from contextvars import ContextVar
import logging
from typing import Any, Callable, Mapping, MutableMapping, Optional, Tuple, Union
from weakref import WeakSet

from .._internal.async_utils import maybe_await
from .._internal.logging import get_logger
from ..protocol.http import DEFAULT_RETRY_JITTER
from ..protocol.message import MessageType, normalize_suggest_prompt
from ..protocol.models import ReplyTarget
from ..protocol.reply import ReplyLimiter
from ..protocol.send_policy import DEFAULT_BACKOFF_JITTER, MessageSendPolicy
from ..protocol.streaming import DEFAULT_STREAM_THROTTLE_MS, StreamSession
from ..protocol.text import TEXT_CHUNK_LIMIT, chunk_text

_log = get_logger("botpy")

# 维护同一被动回复 msg_id 序列号的缓存上限。
MAX_REPLY_SEQUENCES = 10_000

# 在出站发送协程上下文中传递当前发送目标，供 Gateway 分片级就绪检查读取。
CURRENT_OUTBOUND_TARGET: ContextVar[Optional[Tuple[str, str]]] = ContextVar("botpy_outbound_target", default=None)


class MessageSender:
    """负责跨单聊、群聊、频道与频道私聊的统一消息发送与策略编排。"""

    def __init__(
        self,
        api: Any,
        *,
        markdown_support: bool = False,
        reply_limiter: Optional[ReplyLimiter] = None,
        send_policy: Optional[MessageSendPolicy] = None,
        on_message_sent: Optional[Callable[[str, Mapping[str, Any]], Any]] = None,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.api = api
        self.markdown_support = markdown_support
        self._logger = logger or _log
        self.reply_limiter = reply_limiter or ReplyLimiter()
        self.send_policy = send_policy or MessageSendPolicy(
            logger=self._logger,
            backoff_jitter=DEFAULT_BACKOFF_JITTER,
        )
        self.on_message_sent = on_message_sent
        self._reply_sequences: "OrderedDict[str, int]" = OrderedDict()
        self._stream_sessions: "WeakSet[StreamSession]" = WeakSet()

    @staticmethod
    def infer_message_type(payload: Mapping[str, Any]) -> MessageType:
        if payload.get("markdown") is not None:
            return MessageType.MARKDOWN
        if payload.get("ark") is not None:
            return MessageType.ARK
        if payload.get("embed") is not None:
            return MessageType.EMBED
        if payload.get("card") is not None:
            return MessageType.CARD
        if payload.get("input_notify") is not None:
            return MessageType.INPUT_NOTIFY
        if payload.get("media") is not None:
            return MessageType.MEDIA
        return MessageType.TEXT

    def next_reply_sequence(self, message_id: Optional[str]) -> int:
        if not message_id:
            return 1
        sequence = self._reply_sequences.get(message_id, 0) + 1
        if sequence > 65535:
            sequence = 1
        self._reply_sequences[message_id] = sequence
        self._reply_sequences.move_to_end(message_id)
        while len(self._reply_sequences) > MAX_REPLY_SEQUENCES:
            self._reply_sequences.popitem(last=False)
        return sequence

    async def notify_message_sent(self, result: Any, meta: Mapping[str, Any]) -> None:
        hook = self.on_message_sent
        if hook is None or not isinstance(result, Mapping):
            return
        ext_info = result.get("ext_info")
        ref_idx = ext_info.get("ref_idx") if isinstance(ext_info, Mapping) else None
        if not isinstance(ref_idx, str) or not ref_idx:
            return
        try:
            await maybe_await(hook(ref_idx, meta))
        except Exception as exc:
            self._logger.warning("[botpy] on_message_sent 回调函数执行失败：%s", exc)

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
    ) -> Any:
        """统一发送文本、Markdown、Ark、Embed、媒体、卡片和键盘消息。"""

        if not isinstance(target, ReplyTarget):
            raise TypeError("target 必须为 ReplyTarget 实例")
        if extra is not None and not isinstance(extra, Mapping):
            raise TypeError("extra 必须为映射类型")

        payload = {
            "content": content,
            "msg_type": int(msg_type) if msg_type is not None else None,
            "markdown": markdown,
            "ark": ark,
            "embed": embed,
            "media": media,
            "keyboard": keyboard,
            "message_reference": message_reference,
            "card": card,
            "input_notify": input_notify,
            "is_wakeup": is_wakeup,
            "suggest_prompt": suggest_prompt,
            "msg_id": target.message_id,
            "event_id": target.event_id,
        }
        if extra:
            payload.update(extra)
        payload = {key: value for key, value in payload.items() if value is not None}

        if payload.get("suggest_prompt") is not None:
            if target.scope != "c2c":
                raise ValueError("suggest_prompt 仅支持 c2c 目标")
            payload["suggest_prompt"] = normalize_suggest_prompt(payload["suggest_prompt"])

        if target.scope in ("c2c", "group"):
            passive_message_id = payload.get("msg_id")
            if passive_message_id:
                limit_result = self.reply_limiter.check(passive_message_id, scope=target.scope)
                if not limit_result.allowed:
                    self._logger.info(
                        "[botpy] 被动回复已转为主动消息：msg_id=%s，reason=%s",
                        passive_message_id,
                        limit_result.fallback_reason,
                    )
                    payload.pop("msg_id", None)
                    payload.pop("event_id", None)
                    payload.pop("msg_seq", None)
                    passive_message_id = None
            if "msg_type" not in payload:
                payload["msg_type"] = int(self.infer_message_type(payload))
            if payload.get("suggest_prompt") is not None and int(payload["msg_type"]) not in (
                int(MessageType.TEXT),
                int(MessageType.MARKDOWN),
            ):
                raise ValueError("suggest_prompt 仅支持文本和 Markdown 消息")
            if "msg_seq" not in payload and payload.get("msg_id"):
                payload["msg_seq"] = self.next_reply_sequence(payload.get("msg_id"))
            method = self.api.post_c2c_message if target.scope == "c2c" else self.api.post_group_message

            async def send_passive_once(current: MutableMapping[str, Any]):
                return await method(target.target_id, **current)

            target_token = CURRENT_OUTBOUND_TARGET.set((target.scope, target.target_id))
            try:
                result = await self.send_policy.execute(
                    payload,
                    send_passive_once,
                    next_sequence=lambda current: self.next_reply_sequence(current.get("msg_id")),
                )
            finally:
                CURRENT_OUTBOUND_TARGET.reset(target_token)
            if passive_message_id and payload.get("msg_id"):
                self.reply_limiter.record(passive_message_id, scope=target.scope)
            await self.notify_message_sent(
                result,
                {"scope": target.scope, "target_id": target.target_id, "payload": dict(payload)},
            )
            return result

        if target.scope in ("channel", "dm"):
            if payload.get("media") is not None:
                raise ValueError("媒体引用仅支持 c2c 和 group 目标")
            payload.pop("msg_type", None)
            payload.pop("msg_seq", None)
            method = self.api.post_message if target.scope == "channel" else self.api.post_dms

            async def send_channel_once(current: MutableMapping[str, Any]):
                return await method(target.target_id, **current)

            target_token = CURRENT_OUTBOUND_TARGET.set((target.scope, target.target_id))
            try:
                result = await self.send_policy.execute(payload, send_channel_once)
            finally:
                CURRENT_OUTBOUND_TARGET.reset(target_token)
            await self.notify_message_sent(
                result,
                {"scope": target.scope, "target_id": target.target_id, "payload": dict(payload)},
            )
            return result

        raise ValueError(f"不支持的回复目标场景：{target.scope}")

    async def send_text(
        self,
        target: ReplyTarget,
        content: str,
        *,
        suggest_prompt: Optional[Sequence[Union[str, Mapping[str, Any]]]] = None,
        send_fn: Optional[Callable[..., Any]] = None,
        send_markdown_fn: Optional[Callable[..., Any]] = None,
    ) -> Any:
        normalized_suggest_prompt = None
        if suggest_prompt is not None:
            if not isinstance(target, ReplyTarget):
                raise TypeError("target 必须为 ReplyTarget 实例")
            if target.scope != "c2c":
                raise ValueError("suggest_prompt 仅支持 c2c 目标")
            normalized_suggest_prompt = normalize_suggest_prompt(suggest_prompt)

        active_send = send_fn or self.send
        active_markdown = send_markdown_fn or self.send_markdown
        chunks = chunk_text(content, TEXT_CHUNK_LIMIT)
        last_index = len(chunks) - 1
        results = []
        for index, chunk in enumerate(chunks):
            chunk_suggest_prompt = normalized_suggest_prompt if index == last_index else None
            if self.markdown_support:
                result = await active_markdown(target, chunk, suggest_prompt=chunk_suggest_prompt)
            else:
                result = await active_send(
                    target,
                    content=chunk,
                    msg_type=MessageType.TEXT,
                    suggest_prompt=chunk_suggest_prompt,
                )
            results.append(result)
        return results[0] if len(results) == 1 else results

    async def send_markdown(
        self,
        target: ReplyTarget,
        content: str,
        keyboard: Optional[Mapping[str, Any]] = None,
        *,
        force_verify_image_resource: Optional[bool] = None,
        suggest_prompt: Optional[Sequence[Union[str, Mapping[str, Any]]]] = None,
        send_fn: Optional[Callable[..., Any]] = None,
    ) -> Any:
        markdown: MutableMapping[str, Any] = {"content": content}
        if force_verify_image_resource is not None:
            if not isinstance(force_verify_image_resource, bool):
                raise TypeError("force_verify_image_resource 必须为布尔值")
            markdown["force_verify_image_resource"] = force_verify_image_resource

        active_send = send_fn or self.send
        return await active_send(
            target,
            msg_type=MessageType.MARKDOWN,
            markdown=markdown,
            keyboard=keyboard,
            suggest_prompt=suggest_prompt,
        )

    async def send_text_with_keyboard(
        self,
        target: ReplyTarget,
        content: str,
        keyboard: Mapping[str, Any],
        *,
        suggest_prompt: Optional[Sequence[Union[str, Mapping[str, Any]]]] = None,
        send_fn: Optional[Callable[..., Any]] = None,
    ) -> Any:
        active_send = send_fn or self.send
        return await active_send(
            target,
            content=content,
            msg_type=MessageType.TEXT,
            keyboard=keyboard,
            suggest_prompt=suggest_prompt,
        )

    async def send_wakeup(
        self,
        target: ReplyTarget,
        content: str,
        *,
        suggest_prompt: Optional[Sequence[Union[str, Mapping[str, Any]]]] = None,
        send_fn: Optional[Callable[..., Any]] = None,
    ) -> Any:
        if target.scope != "c2c":
            raise ValueError("互动召回消息仅支持 c2c 目标")
        active_send = send_fn or self.send
        return await active_send(target, content=content, is_wakeup=True, suggest_prompt=suggest_prompt)

    async def recall_message(self, target: ReplyTarget, message_id: str, *, hidetip: bool = False) -> Any:
        if target.scope == "c2c":
            return await self.api.recall_c2c_message(target.target_id, message_id)
        if target.scope == "group":
            return await self.api.recall_group_message(target.target_id, message_id)
        if target.scope == "channel":
            return await self.api.recall_message(target.target_id, message_id, hidetip=hidetip)
        if target.scope == "dm":
            raise ValueError("频道私聊消息不支持撤回")
        raise ValueError(f"不支持的回复目标场景：{target.scope}")

    async def send_typing(self, target: ReplyTarget, duration_seconds: int = 60) -> Any:
        if target.scope != "c2c":
            raise ValueError("输入状态通知仅支持 c2c 目标")
        sequence = self.next_reply_sequence(target.message_id)
        target_token = CURRENT_OUTBOUND_TARGET.set((target.scope, target.target_id))
        try:
            result = await self.api.post_c2c_typing(
                target.target_id,
                input_second=duration_seconds,
                msg_id=target.message_id,
                msg_seq=sequence,
            )
        finally:
            CURRENT_OUTBOUND_TARGET.reset(target_token)
        await self.notify_message_sent(
            result,
            {"scope": "c2c", "target_id": target.target_id, "kind": "typing"},
        )
        return result

    def open_stream(
        self,
        target: ReplyTarget,
        *,
        event_id: Optional[str] = None,
        throttle_ms: int = DEFAULT_STREAM_THROTTLE_MS,
        content_type: str = "markdown",
        is_wakeup: Optional[bool] = None,
    ) -> StreamSession:
        if target.scope != "c2c":
            raise ValueError("流式回复仅支持 c2c 目标")
        if not target.message_id:
            raise ValueError("创建流式回复需要入站消息提供的 target.message_id")
        if not isinstance(throttle_ms, int) or isinstance(throttle_ms, bool):
            raise TypeError("throttle_ms 必须为整数")

        session = StreamSession(
            self.api,
            openid=target.target_id,
            msg_id=target.message_id,
            event_id=event_id or target.message_id,
            msg_seq=self.next_reply_sequence(target.message_id),
            throttle_ms=throttle_ms,
            content_type=content_type,
            is_wakeup=is_wakeup,
            retry_jitter=DEFAULT_RETRY_JITTER,
            logger=self._logger,
        )
        self._stream_sessions.add(session)
        return session

    def close(self) -> None:
        for stream_session in tuple(self._stream_sessions):
            stream_session.cancel()


__all__ = ("CURRENT_OUTBOUND_TARGET", "MAX_REPLY_SEQUENCES", "MessageSender")
