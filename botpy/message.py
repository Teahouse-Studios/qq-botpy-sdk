from typing import TYPE_CHECKING, Any, Dict, Mapping, Optional, cast

from .protocol.events import extract_ark_type, parse_nudge
from .protocol.models import ChatScope, InboundAttachment, InboundMention, InboundMessage, ReplyTarget
from .types import gateway

if TYPE_CHECKING:
    from .api import BotAPI


_UNIFIED_SEND_KWARGS = frozenset(
    {
        "content",
        "msg_type",
        "markdown",
        "ark",
        "embed",
        "media",
        "keyboard",
        "message_reference",
        "card",
        "input_notify",
        "is_wakeup",
        "suggest_prompt",
    }
)


async def _delegate_reply(
    sender: Any,
    scope: ChatScope,
    target_id: Optional[str],
    default_msg_id: Optional[str],
    kwargs: Mapping[str, Any],
) -> Any:
    params = dict(kwargs)
    msg_id = params.pop("msg_id", default_msg_id)
    event_id = params.pop("event_id", None)
    raw_extra = params.pop("extra", None)
    send_kwargs: Dict[str, Any] = {}
    extra: Dict[str, Any] = {}
    if raw_extra is not None:
        if not isinstance(raw_extra, Mapping):
            target = ReplyTarget(scope=scope, target_id=target_id or "", message_id=msg_id, event_id=event_id)
            return await sender.send(target, extra=raw_extra)
        extra.update(raw_extra)
    for key, value in params.items():
        if key in _UNIFIED_SEND_KWARGS:
            send_kwargs[key] = value
        else:
            extra[key] = value
    if extra:
        send_kwargs["extra"] = extra
    target = ReplyTarget(
        scope=cast(ChatScope, scope),
        target_id=target_id or "",
        message_id=msg_id,
        event_id=event_id,
    )
    return await sender.send(target, **send_kwargs)


def _attachment_from_inbound(attachment_cls: type, item: InboundAttachment) -> Any:
    raw = item.raw
    return attachment_cls(
        {
            "content_type": item.content_type,
            "filename": item.filename,
            "height": item.height,
            "width": item.width,
            "id": raw.get("id", None) if isinstance(raw, Mapping) else None,
            "size": item.size,
            "url": item.url,
            "voice_wav_url": item.voice_wav_url,
            "asr_refer_text": item.asr_refer_text,
        }
    )


def _mention_from_inbound(mention_cls: type, item: InboundMention) -> Any:
    merged: Dict[str, Any] = dict(item.raw) if isinstance(item.raw, Mapping) else {}
    for field_name in (
        "id",
        "username",
        "avatar",
        "bot",
        "union_openid",
        "member_openid",
        "member_role",
        "member_nickname",
        "is_you",
        "scope",
    ):
        value = getattr(item, field_name)
        if value is not None:
            merged[field_name] = value
    return mention_cls(merged)


class Message:
    __slots__ = (
        "_api",
        "_sender",
        "_inbound",
        "author",
        "content",
        "channel_id",
        "id",
        "guild_id",
        "member",
        "message_reference",
        "mentions",
        "attachments",
        "seq",
        "seq_in_channel",
        "timestamp",
        "event_id",
    )

    def __init__(
        self,
        api: "BotAPI",
        event_id: Any,
        data: gateway.MessagePayload,
        *,
        sender: Any = None,
        inbound: Optional[InboundMessage] = None,
    ):
        self._api = api
        self._sender = sender
        self._inbound = inbound
        data = data if isinstance(data, Mapping) else {}

        self.author = self._User(data.get("author") or {})
        self.channel_id = data.get("channel_id", None)
        self.id = data.get("id", None)
        self.content = data.get("content", None)
        self.guild_id = data.get("guild_id", None)
        self.member = self._Member(data.get("member") or {})
        self.message_reference = self._MessageRef(data.get("message_reference") or {})
        self.mentions = [self._User(items) for items in data.get("mentions") or ()]
        if inbound is not None and inbound.attachments:
            self.attachments = [_attachment_from_inbound(self._Attachments, item) for item in inbound.attachments]
        else:
            self.attachments = [self._Attachments(items) for items in data.get("attachments") or ()]
        self.seq = data.get("seq", None)  # 全局消息序号。
        self.seq_in_channel = data.get("seq_in_channel", None)  # 子频道消息序号。
        self.timestamp = data.get("timestamp", None)
        self.event_id = event_id

    @classmethod
    def from_inbound(cls, api: "BotAPI", message: InboundMessage, *, sender: Any = None) -> "Message":
        """由统一入站消息对象构造频道消息兼容视图。

        :param api: 机器人 API 客户端实例。
        :param message: 已解析的统一入站消息。
        :param sender: 可选统一消息发送对象，绑定后 ``reply`` 会复用客户端发送策略。
        :return: 频道消息视图实例。
        """

        return cls(api, message.event_id, message.raw, sender=sender, inbound=message)

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})

    class _User:
        def __init__(self, data):
            self.id = data.get("id", None)
            self.username = data.get("username", None)
            self.bot = data.get("bot", None)
            self.avatar = data.get("avatar", None)

        def __repr__(self):
            return str(self.__dict__)

    class _Member:
        def __init__(self, data):
            self.nick = data.get("nick", None)
            self.roles = data.get("roles", None)
            self.joined_at = data.get("joined_at", None)

        def __repr__(self):
            return str(self.__dict__)

    class _MessageRef:
        def __init__(self, data):
            self.message_id = data.get("message_id", None)

        def __repr__(self):
            return str(self.__dict__)

    class _Attachments:
        def __init__(self, data):
            data = data if isinstance(data, Mapping) else {}
            self.content_type = data.get("content_type", None)
            self.filename = data.get("filename", None)
            self.height = data.get("height", None)
            self.width = data.get("width", None)
            self.id = data.get("id", None)
            self.size = data.get("size", None)
            self.url = data.get("url", None)
            self.voice_wav_url = data.get("voice_wav_url", None)
            self.asr_refer_text = data.get("asr_refer_text", None)

        def __repr__(self):
            return str(self.__dict__)

    async def reply(self, **kwargs):
        if self._sender is not None:
            return await _delegate_reply(self._sender, "channel", self.channel_id, self.id, kwargs)
        return await self._api.post_message(channel_id=self.channel_id, msg_id=self.id, **kwargs)


class DirectMessage:
    __slots__ = (
        "_api",
        "_sender",
        "_inbound",
        "author",
        "content",
        "direct_message",
        "channel_id",
        "id",
        "guild_id",
        "member",
        "message_reference",
        "attachments",
        "seq",
        "seq_in_channel",
        "src_guild_id",
        "timestamp",
        "event_id",
    )

    def __init__(
        self,
        api: "BotAPI",
        event_id: Any,
        data: gateway.DirectMessagePayload,
        *,
        sender: Any = None,
        inbound: Optional[InboundMessage] = None,
    ):
        self._api = api
        self._sender = sender
        self._inbound = inbound
        data = data if isinstance(data, Mapping) else {}

        self.author = self._User(data.get("author") or {})
        self.channel_id = data.get("channel_id", None)
        self.id = data.get("id", None)
        self.content = data.get("content", None)
        self.direct_message = data.get("direct_message", None)
        self.guild_id = data.get("guild_id", None)
        self.member = self._Member(data.get("member") or {})
        self.message_reference = self._MessageRef(data.get("message_reference") or {})
        if inbound is not None and inbound.attachments:
            self.attachments = [_attachment_from_inbound(self._Attachments, item) for item in inbound.attachments]
        else:
            self.attachments = [self._Attachments(items) for items in data.get("attachments") or ()]
        self.seq = data.get("seq", None)  # 全局消息序号。
        self.seq_in_channel = data.get("seq_in_channel", None)  # 子频道消息序号。
        self.src_guild_id = data.get("src_guild_id", None)
        self.timestamp = data.get("timestamp", None)
        self.event_id = event_id

    @classmethod
    def from_inbound(cls, api: "BotAPI", message: InboundMessage, *, sender: Any = None) -> "DirectMessage":
        """由统一入站消息对象构造频道私聊消息兼容视图。

        :param api: 机器人 API 客户端实例。
        :param message: 已解析的统一入站消息。
        :param sender: 可选统一消息发送对象，绑定后 ``reply`` 会复用客户端发送策略。
        :return: 频道私聊消息视图实例。
        """

        return cls(api, message.event_id, message.raw, sender=sender, inbound=message)

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})

    class _User:
        def __init__(self, data):
            self.id = data.get("id", None)
            self.username = data.get("username", None)
            self.avatar = data.get("avatar", None)

        def __repr__(self):
            return str(self.__dict__)

    class _Member:
        def __init__(self, data):
            self.joined_at = data.get("joined_at", None)

        def __repr__(self):
            return str(self.__dict__)

    class _MessageRef:
        def __init__(self, data):
            self.message_id = data.get("message_id", None)

        def __repr__(self):
            return str(self.__dict__)

    class _Attachments:
        def __init__(self, data):
            data = data if isinstance(data, Mapping) else {}
            self.content_type = data.get("content_type", None)
            self.filename = data.get("filename", None)
            self.height = data.get("height", None)
            self.width = data.get("width", None)
            self.id = data.get("id", None)
            self.size = data.get("size", None)
            self.url = data.get("url", None)
            self.voice_wav_url = data.get("voice_wav_url", None)
            self.asr_refer_text = data.get("asr_refer_text", None)

        def __repr__(self):
            return str(self.__dict__)

    async def reply(self, **kwargs):
        if self._sender is not None:
            return await _delegate_reply(self._sender, "dm", self.guild_id, self.id, kwargs)
        return await self._api.post_dms(guild_id=self.guild_id, msg_id=self.id, **kwargs)


class MessageAudit:
    __slots__ = (
        "_api",
        "audit_id",
        "message_id",
        "channel_id",
        "guild_id",
        "event_id",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: gateway.MessageAuditPayload):
        self._api = api

        self.audit_id = data.get("audit_id", None)
        self.channel_id = data.get("channel_id", None)
        self.message_id = data.get("message_id", None)
        self.guild_id = data.get("guild_id", None)
        self.event_id = event_id

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})


class BaseMessage:
    __slots__ = (
        "_api",
        "_sender",
        "_inbound",
        "content",
        "id",
        "message_reference",
        "mentions",
        "attachments",
        "msg_seq",
        "timestamp",
        "event_id",
        "message_scene",
        "message_type",
        "ark_data",
        "msg_elements",
        "nudge",
    )

    def __init__(
        self,
        api: "BotAPI",
        event_id: Any,
        data: gateway.MessagePayload,
        *,
        sender: Any = None,
        inbound: Optional[InboundMessage] = None,
    ):
        self._api = api
        self._sender = sender
        self._inbound = inbound
        data = data if isinstance(data, Mapping) else {}

        self.id = data.get("id", None)
        self.content = data.get("content", None)
        self.message_reference = self._MessageRef(data.get("message_reference") or {})
        mention_cls = getattr(self, "_MentionUser", self._User)
        if inbound is not None and inbound.mentions:
            self.mentions = [_mention_from_inbound(mention_cls, item) for item in inbound.mentions]
        else:
            self.mentions = [mention_cls(items) for items in data.get("mentions") or ()]
        if inbound is not None and inbound.attachments:
            self.attachments = [_attachment_from_inbound(self._Attachments, item) for item in inbound.attachments]
        else:
            self.attachments = [self._Attachments(items) for items in data.get("attachments") or ()]
        self.msg_seq = data.get("msg_seq", None)  # 全局消息序号。
        self.timestamp = data.get("timestamp", None)
        self.event_id = event_id
        self.message_scene = data.get("message_scene", None)
        # 群聊与单聊消息类型包括 0（普通文本）、3（结构化卡片）、101（并行消息）、
        # 102（聊天记录）、103（引用消息）和 104（戳一戳）。
        if inbound is not None and inbound.message_type is not None:
            self.message_type = inbound.message_type
        else:
            self.message_type = data.get("message_type", None)
        # 结构化卡片（message_type 为 3）的数据，包含 ark_type 字段。
        self.ark_data = data.get("ark_data", None)
        # 被引用消息或合并转发中的消息元素，其中可能包含实际的 ARK 卡片。
        self.msg_elements = data.get("msg_elements") or []
        if inbound is not None and inbound.nudge is not None:
            self.nudge = inbound.nudge
        else:
            self.nudge = parse_nudge(data.get("nudge"))

    @property
    def ark_type(self) -> Optional[str]:
        """返回当前消息携带的 ARK 卡片类型（例如 ``picture``、``tuwen``），未携带时返回 ``None``。

        卡片数据可能位于顶层 ``ark_data``，也可能嵌套在引用消息的 ``msg_elements`` 中。
        """

        if (
            self._inbound is not None
            and self.ark_data == self._inbound.ark_data
            and self.msg_elements == self._inbound.msg_elements
        ):
            return self._inbound.ark_type
        return extract_ark_type({"ark_data": self.ark_data, "msg_elements": self.msg_elements})

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})

    class _MessageRef:
        def __init__(self, data):
            self.message_id = data.get("message_id", None)

        def __repr__(self):
            return str(self.__dict__)

    class _Attachments:
        def __init__(self, data):
            data = data if isinstance(data, Mapping) else {}
            self.content_type = data.get("content_type", None)
            self.filename = data.get("filename", None)
            self.height = data.get("height", None)
            self.width = data.get("width", None)
            self.id = data.get("id", None)
            self.size = data.get("size", None)
            self.url = data.get("url", None)
            self.voice_wav_url = data.get("voice_wav_url", None)
            self.asr_refer_text = data.get("asr_refer_text", None)

        def __repr__(self):
            return str(self.__dict__)


class GroupMessage(BaseMessage):
    __slots__ = (
        "author",
        "group_openid",
        "union_group_openid",
    )

    def __init__(
        self,
        api: "BotAPI",
        event_id: Any,
        data: gateway.MessagePayload,
        *,
        sender: Any = None,
        inbound: Optional[InboundMessage] = None,
    ):
        super().__init__(api, event_id, data, sender=sender, inbound=inbound)
        data = data if isinstance(data, Mapping) else {}
        self.author = self._User(data.get("author") or {})
        self.group_openid = data.get("group_openid", None)
        self.union_group_openid = data.get("union_group_openid", None)

    @classmethod
    def from_inbound(cls, api: "BotAPI", message: InboundMessage, *, sender: Any = None) -> "GroupMessage":
        """由统一入站消息对象构造群聊消息兼容视图。

        :param api: 机器人 API 客户端实例。
        :param message: 已解析的统一入站消息。
        :param sender: 可选统一消息发送对象，绑定后 ``reply`` 会复用客户端发送策略。
        :return: 群聊消息视图实例。
        """

        return cls(api, message.event_id, message.raw, sender=sender, inbound=message)

    def __repr__(self):
        slots = self.__slots__ + super().__slots__
        return str({items: str(getattr(self, items)) for items in slots if not items.startswith("_")})

    class _User:
        def __init__(self, data):
            data = data if isinstance(data, Mapping) else {}
            self.id = data.get("id", None)
            self.username = data.get("username", None)
            self.avatar = data.get("avatar", None)
            self.bot = data.get("bot", None)
            self.union_openid = data.get("union_openid", None)
            self.member_openid = data.get("member_openid", None)
            self.member_role = data.get("member_role", None)
            self.member_nickname = data.get("member_nickname", None)

        def __repr__(self):
            return str(self.__dict__)

    class _MentionUser(_User):
        def __init__(self, data):
            data = data if isinstance(data, Mapping) else {}
            super().__init__(data)
            self.is_you = data.get("is_you", None)
            self.scope = data.get("scope", None)

    async def reply(self, **kwargs):
        if self._sender is not None:
            return await _delegate_reply(self._sender, "group", self.group_openid, self.id, kwargs)
        return await self._api.post_group_message(group_openid=self.group_openid, msg_id=self.id, **kwargs)


class C2CMessage(BaseMessage):
    __slots__ = ("author",)

    def __init__(
        self,
        api: "BotAPI",
        event_id: Any,
        data: gateway.MessagePayload,
        *,
        sender: Any = None,
        inbound: Optional[InboundMessage] = None,
    ):
        super().__init__(api, event_id, data, sender=sender, inbound=inbound)
        data = data if isinstance(data, Mapping) else {}
        self.author = self._User(data.get("author") or {})

    @classmethod
    def from_inbound(cls, api: "BotAPI", message: InboundMessage, *, sender: Any = None) -> "C2CMessage":
        """由统一入站消息对象构造单聊消息兼容视图。

        :param api: 机器人 API 客户端实例。
        :param message: 已解析的统一入站消息。
        :param sender: 可选统一消息发送对象，绑定后 ``reply`` 会复用客户端发送策略。
        :return: 单聊消息视图实例。
        """

        return cls(api, message.event_id, message.raw, sender=sender, inbound=message)

    def __repr__(self):
        slots = self.__slots__ + super().__slots__
        return str({items: str(getattr(self, items)) for items in slots if not items.startswith("_")})

    class _User:
        def __init__(self, data):
            self.id = data.get("id", None)
            self.username = data.get("username", None)
            self.avatar = data.get("avatar", None)
            self.bot = data.get("bot", None)
            self.union_openid = data.get("union_openid", None)
            self.user_openid = data.get("user_openid", None)

        def __repr__(self):
            return str(self.__dict__)

    async def reply(self, **kwargs):
        if self._sender is not None:
            return await _delegate_reply(self._sender, "c2c", self.author.user_openid, self.id, kwargs)
        return await self._api.post_c2c_message(openid=self.author.user_openid, msg_id=self.id, **kwargs)
