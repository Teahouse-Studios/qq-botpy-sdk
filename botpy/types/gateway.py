from __future__ import annotations

from typing import Any, Dict, List, Literal, TypedDict, Union

from .user import Member


class WsContext(TypedDict):
    id: str  # 被动事件中携带的上下文信息，仅有部分事件支持。


class UserPayload(TypedDict):
    id: str
    username: str
    bot: bool
    status: int
    avatar: str


class C2CUser(TypedDict, total=False):
    """单聊消息事件中的发送者信息。"""

    id: str
    username: str
    avatar: str
    bot: bool
    union_openid: str
    user_openid: str


class GroupUser(TypedDict, total=False):
    """群聊消息事件中的发送者信息。"""

    id: str
    username: str
    avatar: str
    bot: bool
    union_openid: str
    member_openid: str
    member_role: str
    member_nickname: str


class GroupMentionsUser(TypedDict, total=False):
    """群聊消息事件 ``mentions`` 中的被提及成员信息。"""

    id: str
    username: str
    bot: bool
    member_openid: str
    member_role: str
    is_you: bool
    scope: str
    member_nickname: str


class C2CNudgeUser(TypedDict, total=False):
    """单聊戳一戳事件中的发起者或接收者信息。"""

    id: str
    username: str
    user_openid: str
    union_openid: str


class GroupNudgeUser(TypedDict, total=False):
    """群聊戳一戳事件中的发起者或接收者信息。"""

    id: str
    username: str
    member_openid: str
    member_nickname: str
    union_openid: str
    bot: bool
    is_you: bool


NudgeUser = Union[C2CNudgeUser, GroupNudgeUser]

Nudge = TypedDict(
    "Nudge",
    {
        "from": NudgeUser,
        "to": NudgeUser,
        "action": str,
    },
    total=False,
)


class FriendAuthor(TypedDict, total=False):
    """好友变更事件中的用户信息。"""

    union_openid: str


class C2CManageEventPayload(TypedDict, total=False):
    """单聊好友及主动消息开关管理事件数据。"""

    timestamp: int
    openid: str
    scene: int
    scene_param: str
    author: FriendAuthor
    short_code: str


class SubscribeMsgTemplateResult(TypedDict, total=False):
    """单个订阅消息模板的授权状态结果。"""

    template_id: int
    custom_template_id: str
    op: int
    subscribe_id: str
    subscribe_ts: int
    update_ts: int


class SubscribeMessageStatusPayload(TypedDict, total=False):
    """``SUBSCRIBE_MESSAGE_STATUS`` 事件数据。"""

    group_openid: str
    openid: str
    result: List[SubscribeMsgTemplateResult]


class MessageRefPayload(TypedDict):
    message_id: str


ArkType = Literal[
    "tuwen",  # 图文混排
    "feed",  # 大图
    "miniapp",  # 小程序
    "map",  # 地图
    "contact_card",  # 名片
    "video_share",  # 视频分享
    "music_together",  # 一起听歌
    "picture",  # 图片
]
ARKType = ArkType


class ARKData(TypedDict, total=False):
    """ARK 结构化卡片数据，``fields`` 的模板字段由 ``ark_type`` 确定。"""

    prompt: str
    ark_type: ArkType
    ark_name: str
    fields: Dict[str, Any]


ArkData = ARKData


class MsgElement(TypedDict, total=False):
    """``msg_elements`` 中的消息元素（例如被引用消息或合并转发中的消息）。"""

    msg_idx: str
    message_type: int
    content: str
    attachments: List[MessageAttachPayload]
    ark_data: ARKData
    msg_elements: List[MsgElement]


class MessageExtras(TypedDict, total=False):
    """群聊与单聊消息可能携带的结构化字段。"""

    message_type: int
    ark_data: ARKData
    msg_elements: List[MsgElement]
    nudge: Nudge
    union_group_openid: str


class _MessageAttachOptionalPayload(TypedDict, total=False):
    voice_wav_url: str
    asr_refer_text: str


class MessageAttachPayload(_MessageAttachOptionalPayload):
    content_type: str
    filename: str
    height: int
    width: int
    id: str
    size: int
    url: str


class ReadyEvent(TypedDict):
    version: int
    session_id: str
    user: UserPayload
    shard: List[int]


class WsUrlPayload(TypedDict):
    url: str


class MessagePayload(MessageExtras, TypedDict):
    author: UserPayload
    channel_id: str
    content: str
    guild_id: str
    id: str
    member: Member
    message_reference: MessageRefPayload
    mentions: List[UserPayload]
    attachments: List[MessageAttachPayload]
    seq: int
    seq_in_channel: str
    timestamp: str


class DirectMessagePayload(MessageExtras, TypedDict):
    author: UserPayload
    channel_id: str
    content: str
    direct_message: bool
    guild_id: str
    id: str
    member: Member
    message_reference: MessageRefPayload
    attachments: List[MessageAttachPayload]
    seq: int
    seq_in_channel: str
    src_guild_id: str
    timestamp: str


class MessageAuditPayload(TypedDict):
    audit_id: str
    message_id: str
    guild_id: str
    channel_id: str
    audit_time: str
    create_time: str
    seq_in_channel: str
