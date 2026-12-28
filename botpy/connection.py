import asyncio
import inspect
import warnings
from typing import TYPE_CHECKING, Any, Callable, Dict, Optional, Tuple

from .audio import Audio, PublicAudio
from .channel import Channel
from .forum import OpenThread, Thread
from .guild import Guild
from .interaction import Interaction
from .manage import (
    C2CManageEvent,
    GroupBotPermissionChangeEvent,
    GroupBotProactiveMsgChangeEvent,
    GroupBotRecvScopeChangeEvent,
    GroupJoinRequestEvent,
    GroupManageEvent,
    GroupMemberEvent,
    GroupMemberRoleChangeEvent,
    SubscribeMessageStatusEvent,
)
from .message import C2CMessage, DirectMessage, GroupMessage, Message, MessageAudit
from .protocol.models import InboundMessage, RawEvent
from .protocol.transport.gateway import GatewayShardPool
from .reaction import Reaction
from .robot import Robot
from .user import Member

if TYPE_CHECKING:
    from .api import BotAPI


_INBOUND_MESSAGE_DISPATCH: Dict[str, Tuple[str, type]] = {
    "MESSAGE_CREATE": ("message_create", Message),
    "AT_MESSAGE_CREATE": ("at_message_create", Message),
    "DIRECT_MESSAGE_CREATE": ("direct_message_create", DirectMessage),
    "GROUP_MESSAGE_CREATE": ("message_group_create", GroupMessage),
    "GROUP_AT_MESSAGE_CREATE": ("group_at_message_create", GroupMessage),
    "C2C_MESSAGE_CREATE": ("c2c_message_create", C2CMessage),
}

_DEPRECATED_EVENTS = frozenset({"group_msg_reject", "group_msg_receive"})

_PARSER_DISPATCH_NAMES: Dict[str, str] = {
    "group_message_create": "message_group_create",
}


class ConnectionSession(GatewayShardPool):
    """Client 的 WebSocket 连接会话池，负责管理分片连接与重连调度。"""

    def __init__(
        self,
        max_async: int,
        connect: Callable,
        dispatch: Optional[Callable] = None,
        loop: Optional[asyncio.AbstractEventLoop] = None,
        api: Optional["BotAPI"] = None,
        *,
        sender: Any = None,
    ):
        super().__init__(max_async=max_async, connect=connect, loop=loop)
        self.dispatch = dispatch
        if dispatch is not None:
            self.state: Optional[ConnectionState] = ConnectionState(dispatch, api, sender=sender)
            self.parser = self.state.parsers
        else:
            self.state = None
            self.parser = {}

    async def _sleep(self, delay: float) -> None:
        await asyncio.sleep(delay)


class ConnectionState:
    """Client 的 WebSocket 事件解析与分发处理器。"""

    def __init__(self, dispatch: Callable, api: Optional["BotAPI"], *, sender: Any = None):
        self.robot: Optional[Robot] = None

        self.parsers: Dict[str, Callable[[Any], None]] = {}
        for attr, func in inspect.getmembers(self):
            if attr.startswith("parse_"):
                self.parsers[attr[6:].lower()] = func

        self._dispatch = dispatch
        self.api = api
        self._sender = sender

    def dispatch_raw_event(
        self,
        event: RawEvent,
        *,
        inbound: Optional[InboundMessage] = None,
        should_dispatch: Optional[Callable[[str], bool]] = None,
    ) -> None:
        """从已解析的规范事件分发旧版模型回调，未注册对应回调时跳过构造。

        :param event: 传输层传递的原始事件对象。
        :param inbound: 已规范化的统一入站消息对象，可复用其解析结果构造兼容视图。
        :param should_dispatch: 可选回调判定函数，返回 ``False`` 时跳过对应事件对象构造。
        """

        event_type = event.event_type.upper()
        message_spec = _INBOUND_MESSAGE_DISPATCH.get(event_type)
        if message_spec is not None:
            dispatch_name, model_cls = message_spec
            if should_dispatch is not None and not should_dispatch(dispatch_name):
                return
            if inbound is not None:
                model = model_cls.from_inbound(self.api, inbound, sender=self._sender)
            else:
                model = model_cls(self.api, event.event_id, event.data or {}, sender=self._sender)
            self._dispatch(dispatch_name, model)
            return

        parser_name = event.event_type.lower()
        parser = self.parsers.get(parser_name)
        if parser is None:
            return
        dispatch_name = _PARSER_DISPATCH_NAMES.get(parser_name, parser_name)
        if should_dispatch is not None and parser_name not in _DEPRECATED_EVENTS and not should_dispatch(dispatch_name):
            return
        parser(event.raw)

    def parse_ready(self, payload):
        self._dispatch("ready")

    def parse_resumed(self, payload):
        self._dispatch("resumed")

    def parse_guild_create(self, payload):
        _guild = Guild(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("guild_create", _guild)

    def parse_guild_update(self, payload):
        _guild = Guild(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("guild_update", _guild)

    def parse_guild_delete(self, payload):
        _guild = Guild(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("guild_delete", _guild)

    def parse_channel_create(self, payload):
        _channel = Channel(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("channel_create", _channel)

    def parse_channel_update(self, payload):
        _channel = Channel(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("channel_update", _channel)

    def parse_channel_delete(self, payload):
        _channel = Channel(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("channel_delete", _channel)

    def parse_guild_member_add(self, payload):
        _member = Member(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("guild_member_add", _member)

    def parse_guild_member_update(self, payload):
        _member = Member(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("guild_member_update", _member)

    def parse_guild_member_remove(self, payload):
        _member = Member(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("guild_member_remove", _member)

    def parse_message_create(self, payload):
        _message = Message(self.api, payload.get("id", None), payload.get("d", {}), sender=self._sender)
        self._dispatch("message_create", _message)

    def parse_group_message_create(self, payload):
        _message = GroupMessage(self.api, payload.get("id", None), payload.get("d", {}), sender=self._sender)
        self._dispatch("message_group_create", _message)

    def parse_message_delete(self, payload):
        _message = Message(self.api, payload.get("id", None), payload.get("d", {}), sender=self._sender)
        self._dispatch("message_delete", _message)

    def parse_message_reaction_add(self, payload):
        _reaction = Reaction(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("message_reaction_add", _reaction)

    def parse_message_reaction_remove(self, payload):
        _reaction = Reaction(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("message_reaction_remove", _reaction)

    def parse_direct_message_create(self, payload):
        _message = DirectMessage(self.api, payload.get("id", None), payload.get("d", {}), sender=self._sender)
        self._dispatch("direct_message_create", _message)

    def parse_direct_message_delete(self, payload):
        _message = DirectMessage(self.api, payload.get("id", None), payload.get("d", {}), sender=self._sender)
        self._dispatch("direct_message_delete", _message)

    def parse_interaction_create(self, payload):
        _interaction = Interaction(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("interaction_create", _interaction)

    def parse_message_audit_pass(self, payload):
        _message_audit = MessageAudit(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("message_audit_pass", _message_audit)

    def parse_message_audit_reject(self, payload):
        _message_audit = MessageAudit(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("message_audit_reject", _message_audit)

    def parse_audio_start(self, payload):
        _audio = Audio(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("audio_start", _audio)

    def parse_audio_finish(self, payload):
        _audio = Audio(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("audio_finish", _audio)

    def parse_on_mic(self, payload):
        _audio = Audio(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("on_mic", _audio)

    def parse_off_mic(self, payload):
        _audio = Audio(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("off_mic", _audio)

    def parse_at_message_create(self, payload):
        _message = Message(self.api, payload.get("id", None), payload.get("d", {}), sender=self._sender)
        self._dispatch("at_message_create", _message)

    def parse_public_message_delete(self, payload):
        _message = Message(self.api, payload.get("id", None), payload.get("d", {}), sender=self._sender)
        self._dispatch("public_message_delete", _message)

    def parse_group_at_message_create(self, payload):
        _message = GroupMessage(self.api, payload.get("id", None), payload.get("d", {}), sender=self._sender)
        self._dispatch("group_at_message_create", _message)

    def parse_c2c_message_create(self, payload):
        _message = C2CMessage(self.api, payload.get("id", None), payload.get("d", {}), sender=self._sender)
        self._dispatch("c2c_message_create", _message)

    def parse_group_member_add(self, payload):
        _event = GroupMemberEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("group_member_add", _event)

    def parse_group_member_remove(self, payload):
        _event = GroupMemberEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("group_member_remove", _event)

    def parse_group_add_robot(self, payload):
        _event = GroupManageEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("group_add_robot", _event)

    def parse_group_del_robot(self, payload):
        _event = GroupManageEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("group_del_robot", _event)

    def parse_group_msg_reject(self, payload):
        # 该事件已下线并合并至 GROUP_BOT_RECV_SCOPE_CHANGE，此处为历史兼容保留分发。
        warnings.warn(
            "GROUP_MSG_REJECT 事件已下线，请改用 GROUP_BOT_RECV_SCOPE_CHANGE（on_group_bot_recv_scope_change）。",
            DeprecationWarning,
            stacklevel=2,
        )
        _event = GroupManageEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("group_msg_reject", _event)

    def parse_group_msg_receive(self, payload):
        # 该事件已下线并合并至 GROUP_BOT_RECV_SCOPE_CHANGE，此处为历史兼容保留分发。
        warnings.warn(
            "GROUP_MSG_RECEIVE 事件已下线，请改用 GROUP_BOT_RECV_SCOPE_CHANGE（on_group_bot_recv_scope_change）。",
            DeprecationWarning,
            stacklevel=2,
        )
        _event = GroupManageEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("group_msg_receive", _event)

    def parse_group_join_request(self, payload):
        _event = GroupJoinRequestEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("group_join_request", _event)

    def parse_group_bot_proactive_msg_change(self, payload):
        _event = GroupBotProactiveMsgChangeEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("group_bot_proactive_msg_change", _event)

    def parse_group_bot_recv_scope_change(self, payload):
        _event = GroupBotRecvScopeChangeEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("group_bot_recv_scope_change", _event)

    def parse_group_member_role_change(self, payload):
        _event = GroupMemberRoleChangeEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("group_member_role_change", _event)

    def parse_group_bot_permission_change(self, payload):
        _event = GroupBotPermissionChangeEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("group_bot_permission_change", _event)

    def parse_friend_add(self, payload):
        _event = C2CManageEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("friend_add", _event)

    def parse_friend_del(self, payload):
        _event = C2CManageEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("friend_del", _event)

    def parse_c2c_msg_reject(self, payload):
        _event = C2CManageEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("c2c_msg_reject", _event)

    def parse_c2c_msg_receive(self, payload):
        _event = C2CManageEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("c2c_msg_receive", _event)

    def parse_subscribe_message_status(self, payload):
        _event = SubscribeMessageStatusEvent(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("subscribe_message_status", _event)

    def parse_forum_thread_create(self, payload):
        _forum = Thread(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("forum_thread_create", _forum)

    def parse_forum_thread_update(self, payload):
        _forum = Thread(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("forum_thread_update", _forum)

    def parse_forum_thread_delete(self, payload):
        _forum = Thread(self.api, payload.get("id", None), payload.get("d", {}))
        self._dispatch("forum_thread_delete", _forum)

    def parse_forum_post_create(self, payload):
        self._dispatch("forum_post_create", payload.get("d", {}))

    def parse_forum_post_delete(self, payload):
        self._dispatch("forum_post_delete", payload.get("d", {}))

    def parse_forum_reply_create(self, payload):
        self._dispatch("forum_reply_create", payload.get("d", {}))

    def parse_forum_reply_delete(self, payload):
        self._dispatch("forum_reply_delete", payload.get("d", {}))

    def parse_forum_publish_audit_result(self, payload):
        self._dispatch("forum_publish_audit_result", payload.get("d", {}))

    def parse_audio_or_live_channel_member_enter(self, payload):
        _public_audio = PublicAudio(self.api, payload.get("d", {}))
        self._dispatch("audio_or_live_channel_member_enter", _public_audio)

    def parse_audio_or_live_channel_member_exit(self, payload):
        _public_audio = PublicAudio(self.api, payload.get("d", {}))
        self._dispatch("audio_or_live_channel_member_exit", _public_audio)

    def parse_open_forum_thread_create(self, payload):
        _forum = OpenThread(self.api, payload.get("d", {}), event_id=payload.get("id", None))
        self._dispatch("open_forum_thread_create", _forum)

    def parse_open_forum_thread_update(self, payload):
        _forum = OpenThread(self.api, payload.get("d", {}), event_id=payload.get("id", None))
        self._dispatch("open_forum_thread_update", _forum)

    def parse_open_forum_thread_delete(self, payload):
        _forum = OpenThread(self.api, payload.get("d", {}), event_id=payload.get("id", None))
        self._dispatch("open_forum_thread_delete", _forum)

    def parse_open_forum_post_create(self, payload):
        self._dispatch("open_forum_post_create", payload.get("d", {}))

    def parse_open_forum_post_delete(self, payload):
        self._dispatch("open_forum_post_delete", payload.get("d", {}))

    def parse_open_forum_reply_create(self, payload):
        self._dispatch("open_forum_reply_create", payload.get("d", {}))

    def parse_open_forum_reply_delete(self, payload):
        self._dispatch("open_forum_reply_delete", payload.get("d", {}))
