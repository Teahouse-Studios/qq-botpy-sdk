from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime
import time
from typing import Any, Callable, Deque, Iterable, Mapping, Optional, Protocol, Set

from .._internal.async_utils import maybe_await
from ..protocol.models import InboundAttachment
from ..storage.adapters import HistoryEntry, RefEntry
from .base import Middleware, MiddlewareContext, resolve_policy

# 进程内会话历史存储默认最多保留的会话数量，超出时按 LRU 淘汰最久未活跃会话。
DEFAULT_MAX_HISTORY_GROUPS = 10_000


class HistoryStore(Protocol):
    def append(self, group_key: str, entry: HistoryEntry, limit: int) -> Any: ...

    def list(self, group_key: str, limit: int) -> Any: ...


@dataclass
class _HistoryBuffer:
    entries: Deque[HistoryEntry] = field(default_factory=deque)
    message_ids: Set[str] = field(default_factory=set)


class MemoryHistoryStore:
    """按会话保存固定长度历史记录的内存存储，支持会话数上限与 O(1) 去重。"""

    def __init__(self, *, max_groups: Optional[int] = DEFAULT_MAX_HISTORY_GROUPS) -> None:
        if max_groups is not None:
            if isinstance(max_groups, bool) or not isinstance(max_groups, int) or max_groups < 1:
                raise ValueError("max_groups 必须为正整数或 None")
        self.max_groups = max_groups
        self._buffers: "OrderedDict[str, _HistoryBuffer]" = OrderedDict()

    def append(self, group_key: str, entry: HistoryEntry, limit: int) -> None:
        if limit < 1:
            raise ValueError("limit 必须大于 0")
        buffer = self._buffers.get(group_key)
        if buffer is None:
            if self.max_groups is not None:
                while len(self._buffers) >= self.max_groups:
                    self._buffers.popitem(last=False)
            buffer = _HistoryBuffer()
            self._buffers[group_key] = buffer
        else:
            self._buffers.move_to_end(group_key)

        if entry.message_id in buffer.message_ids:
            return
        buffer.entries.append(entry)
        buffer.message_ids.add(entry.message_id)
        while len(buffer.entries) > limit:
            dropped = buffer.entries.popleft()
            buffer.message_ids.discard(dropped.message_id)

    def list(self, group_key: str, limit: int) -> list[HistoryEntry]:
        buffer = self._buffers.get(group_key)
        if buffer is None:
            return []
        self._buffers.move_to_end(group_key)
        entries = list(buffer.entries)
        return entries[-limit:] if limit < len(entries) else entries

    def clear(self, group_key: str) -> None:
        self._buffers.pop(group_key, None)

    def __len__(self) -> int:
        return len(self._buffers)


class RefIndexStore(Protocol):
    def get(self, key: str) -> Any: ...

    def set(self, key: str, entry: RefEntry) -> Any: ...


class MemoryRefIndexStore:
    """支持 LRU 淘汰策略的内存引用消息索引。"""

    def __init__(self, max_size: int = 500) -> None:
        if max_size < 1:
            raise ValueError("max_size 必须大于 0")
        self.max_size = max_size
        self._entries: "OrderedDict[str, RefEntry]" = OrderedDict()

    def get(self, key: str) -> Optional[RefEntry]:
        entry = self._entries.get(key)
        if entry is not None:
            self._entries.move_to_end(key)
        return entry

    def set(self, key: str, entry: RefEntry) -> None:
        self._entries[key] = entry
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_size:
            self._entries.popitem(last=False)

    def __len__(self) -> int:
        return len(self._entries)


@dataclass(frozen=True)
class ResolvedQuote:
    ref_key: str
    source: str
    text: str
    entry: Optional[RefEntry] = None
    raw_content: Optional[str] = None
    attachments: tuple[InboundAttachment, ...] = ()


def history_buffer(
    *,
    limit: int = 50,
    store: Optional[HistoryStore] = None,
    record_on_skip: bool = True,
    group_key: Optional[Callable[[MiddlewareContext], Optional[str]]] = None,
) -> Middleware:
    """记录群聊最近消息，并将当前消息之前的历史写入 ``state['history']``。"""

    if limit < 1:
        raise ValueError("limit 必须大于 0")
    history_store = store if store is not None else MemoryHistoryStore()
    get_key = group_key or _default_history_key

    async def middleware(context: MiddlewareContext, next_call) -> None:
        key = get_key(context)
        if not key:
            await next_call()
            return
        effective_limit = int(resolve_policy(context, "group.history_limit", limit, 50))
        if effective_limit < 1:
            effective_limit = 1

        try:
            history = await maybe_await(history_store.list(key, effective_limit))
        except Exception as exc:
            context.log.error("[botpy] 读取消息历史失败：%s", exc)
            history = []
        history_list = list(history or ())
        context.history = history_list
        context.state["history"] = history_list

        entry = HistoryEntry(
            sender_id=context.message.author_id or "",
            sender_name=context.message.author_name,
            content=context.message.content,
            timestamp=_parse_timestamp(context.message.timestamp),
            message_id=context.message.id,
        )
        if record_on_skip:
            await _append_history(history_store, key, entry, effective_limit, context)
        await next_call()
        if not record_on_skip and not context.stopped:
            await _append_history(history_store, key, entry, effective_limit, context)

    return middleware


def quote_ref(
    *,
    store: Optional[RefIndexStore] = None,
    max_size: int = 500,
    content_limit: int = 200,
    enrich_entry: Optional[Callable[[RefEntry, MiddlewareContext], Any]] = None,
    prefer_msg_elements: bool = True,
) -> Middleware:
    """记录 ``msg_idx`` 映射，并解析当前消息的 ``ref_msg_idx`` 引用。"""

    if content_limit < 0:
        raise ValueError("content_limit 必须大于或等于 0")
    ref_store = store if store is not None else MemoryRefIndexStore(max_size=max_size)

    async def middleware(context: MiddlewareContext, next_call) -> None:
        metadata = context.message.metadata
        key = str(metadata.get("msg_idx") or context.message.id)
        if key:
            entry = RefEntry(
                message_id=context.message.id,
                sender_id=context.message.author_id or "",
                sender_name=context.message.author_name,
                content=(context.message.content or "")[:content_limit],
                timestamp=context.message.timestamp,
                author_is_bot=context.message.author_is_bot,
                scope=context.reply_target.scope,
                attachments=tuple(context.message.attachments),
            )
            if enrich_entry is not None:
                entry = await maybe_await(enrich_entry(entry, context))
            try:
                await maybe_await(ref_store.set(key, entry))
            except Exception as exc:
                context.log.error("[botpy] 写入引用消息索引失败：%s", exc)

        ref_key = metadata.get("ref_msg_idx")
        if ref_key is not None:
            await _resolve_quote(
                context,
                ref_store,
                str(ref_key),
                prefer_msg_elements=prefer_msg_elements,
            )
        await next_call()

    return middleware


def envelope_formatter(
    *,
    history_limit: int = 5,
    include_quote: bool = True,
    include_sender: bool = True,
    formatter: Optional[Callable[[MiddlewareContext], Any]] = None,
) -> Middleware:
    """将发送者、引用、历史与当前消息组装为适合模型输入的结构化封装文本。"""

    if history_limit < 0:
        raise ValueError("history_limit 必须大于或等于 0")

    async def middleware(context: MiddlewareContext, next_call) -> None:
        if formatter is not None:
            envelope = await maybe_await(formatter(context))
        else:
            envelope = _build_envelope(
                context,
                history_limit=history_limit,
                include_quote=include_quote,
                include_sender=include_sender,
            )
        envelope_text = str(envelope)
        context.envelope = envelope_text
        context.state["envelope"] = envelope_text
        await next_call()

    return middleware


def _default_history_key(context: MiddlewareContext) -> Optional[str]:
    return context.reply_target.target_id if context.reply_target.scope == "group" else None


async def _append_history(
    store: HistoryStore,
    key: str,
    entry: HistoryEntry,
    limit: int,
    context: MiddlewareContext,
) -> None:
    try:
        await maybe_await(store.append(key, entry, limit))
    except Exception as exc:
        context.log.error("[botpy] 写入消息历史失败：%s", exc)


async def _resolve_quote(
    context: MiddlewareContext,
    store: RefIndexStore,
    ref_key: str,
    *,
    prefer_msg_elements: bool,
) -> None:
    try:
        entry = await maybe_await(store.get(ref_key))
    except Exception as exc:
        context.log.error("[botpy] 读取引用消息索引失败：%s", exc)
        entry = None
    elements_quote = _quote_from_elements(context.message.metadata.get("msg_elements"))
    if elements_quote is not None and (prefer_msg_elements or entry is None):
        raw_content, attachments, text = elements_quote
        resolved = ResolvedQuote(
            ref_key=ref_key,
            source="msg_elements",
            raw_content=raw_content,
            attachments=attachments,
            text=text,
        )
    elif entry is not None:
        resolved = ResolvedQuote(
            ref_key=ref_key,
            source="store",
            entry=entry,
            attachments=entry.attachments,
            text=_entry_text(entry),
        )
    else:
        resolved = ResolvedQuote(ref_key=ref_key, source="none", text="")
    context.quote = resolved
    context.state["quote"] = resolved


def _quote_from_elements(value: Any) -> Optional[tuple[str, tuple[InboundAttachment, ...], str]]:
    if not isinstance(value, list) or not value or not isinstance(value[0], Mapping):
        return None
    element = value[0]
    raw_content = str(element.get("content") or "")
    attachments = tuple(_parse_attachment(item) for item in element.get("attachments") or ())
    attachments = tuple(item for item in attachments if item is not None)
    if not raw_content and not attachments:
        return None
    return raw_content, attachments, _build_attachment_text(raw_content, attachments)


def _parse_attachment(value: Any) -> Optional[InboundAttachment]:
    if not isinstance(value, Mapping):
        return None
    return InboundAttachment(
        url=_optional_string(value.get("url")),
        filename=_optional_string(value.get("filename")),
        content_type=_optional_string(value.get("content_type")),
        asr_refer_text=_optional_string(value.get("asr_refer_text")),
        raw=dict(value),
    )


def _entry_text(entry: RefEntry) -> str:
    return _build_attachment_text(entry.content, entry.attachments)


def _build_attachment_text(content: str, attachments: Iterable[InboundAttachment]) -> str:
    parts = [content.strip()] if content.strip() else []
    parts.extend(_attachment_label(attachment) for attachment in attachments)
    return "\n".join(part for part in parts if part) or "[empty message]"


def _attachment_label(attachment: InboundAttachment) -> str:
    content_type = (attachment.content_type or "").lower()
    if content_type.startswith("audio/"):
        return f"[voice: {attachment.asr_refer_text}]" if attachment.asr_refer_text else "[voice]"
    if content_type.startswith("image/"):
        return f"[image: {attachment.filename or 'image'}]"
    if content_type.startswith("video/"):
        return f"[video: {attachment.filename or 'video'}]"
    return f"[file: {attachment.filename or 'file'}]"


def _build_envelope(
    context: MiddlewareContext,
    *,
    history_limit: int,
    include_quote: bool,
    include_sender: bool,
) -> str:
    sections = []
    if include_sender:
        sender = context.message.author_name or context.message.author_id or "unknown"
        scope = context.reply_target.scope
        target = context.reply_target.target_id
        sections.append(f"<from>\nuser: {sender}\nscope: {scope}({target})\n</from>")

    quote = context.state.get("quote", context.quote)
    if include_quote and isinstance(quote, ResolvedQuote) and quote.text:
        sender = None
        if quote.entry is not None:
            sender = quote.entry.sender_name or quote.entry.sender_id
        line = f"{sender}: {quote.text}" if sender else quote.text
        sections.append(f"<reply_to>\n{line}\n</reply_to>")

    history = context.state.get("history", context.history)
    if isinstance(history, list) and history_limit > 0:
        lines = []
        for entry in history[-history_limit:]:
            if isinstance(entry, HistoryEntry):
                sender = entry.sender_name or entry.sender_id
                lines.append(f"{sender}: {entry.content[:200]}")
        if lines:
            history_text = "\n".join(lines)
            sections.append(f"<history>\n{history_text}\n</history>")

    message_parts = []
    if context.message.content.strip():
        message_parts.append(context.message.content.strip())
    message_parts.extend(_attachment_label(attachment) for attachment in context.message.attachments)
    if message_parts:
        message_text = "\n".join(message_parts)
        sections.append(f"<message>\n{message_text}\n</message>")
    return "\n\n".join(sections)


def _parse_timestamp(value: Optional[str]) -> int:
    if value:
        try:
            normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
            return int(datetime.fromisoformat(normalized).timestamp() * 1000)
        except ValueError:
            pass
    return time.time_ns() // 1_000_000


def _optional_string(value: Any) -> Optional[str]:
    return str(value) if value is not None else None
