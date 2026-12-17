from __future__ import annotations

from typing import Any, Dict, List, Literal, TypedDict

from .user import Member


class WsContext(TypedDict):
    id: str  # 被动事件里携带的上下文信息，目前仅有部分事件支持


class UserPayload(TypedDict):
    id: str
    username: str
    bot: bool
    status: int
    avatar: str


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
    """ARK 结构化卡片数据；``ark_type`` 决定 ``fields`` 的模板字段。"""

    prompt: str
    ark_type: ArkType
    ark_name: str
    fields: Dict[str, Any]


ArkData = ARKData


class MsgElement(TypedDict, total=False):
    """``msg_elements`` 中的一条消息元素（如被引用消息、合并转发内的消息）。"""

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


class MessageAttachPayload(TypedDict):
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
