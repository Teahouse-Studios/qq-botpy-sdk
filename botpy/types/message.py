# -*- coding: utf-8 -*-
from enum import Enum, IntEnum
from typing import List, Literal, TypedDict

from .gateway import (  # noqa: F401
    ARKData,
    ARKType,
    ArkData,
    ArkType,
    C2CNudgeUser,
    C2CUser,
    GroupMentionsUser,
    GroupNudgeUser,
    GroupUser,
    MessageExtras,
    MessagePayload,
    MsgElement,
    Nudge,
    NudgeUser,
)
from .inline import Keyboard, KeyboardContent  # noqa: F401


class Attachment(TypedDict):
    url: str


class Thumbnail(TypedDict):
    url: str  # 缩略图地址。


class EmbedField(TypedDict):
    name: str


class Embed(TypedDict, total=False):
    title: str  # 标题。
    prompt: str  # 消息弹窗内容。
    thumbnail: Thumbnail  # 缩略图。
    fields: List[EmbedField]  # 字段列表。


class ArkObjKv(TypedDict):
    key: str
    value: str


class ArkObj(TypedDict):
    obj_kv: List[ArkObjKv]


class ArkKv(TypedDict, total=False):
    key: str
    value: str
    obj: List[ArkObj]


class Ark(TypedDict):
    template_id: int
    kv: List[ArkKv]


class Reference(TypedDict, total=False):
    message_id: str
    ignore_get_message_error: bool


MessageReference = Reference


class MessageCardContent(TypedDict, total=False):
    title: str
    description: str
    url: str
    pic_url: str


class MessageCard(TypedDict, total=False):
    type: Literal["tuwen"]
    content: MessageCardContent


class InputNotify(TypedDict, total=False):
    input_type: Literal[1]
    input_second: int


class SuggestPrompt(TypedDict):
    """单聊消息与流式消息中的单条自动建议项。"""

    text: str


class MessageMarkdownParams(TypedDict):
    key: str
    values: List[str]


class MarkdownPayload(TypedDict, total=False):
    template_id: int
    custom_template_id: str
    params: List[MessageMarkdownParams]
    content: str
    # 是否校验 Markdown 图片转存结果。为 True 时转存失败会直接报错，默认为 False。
    force_verify_image_resource: bool


KeyboardPayload = Keyboard


class _MediaOptionalFields(TypedDict, total=False):
    raw_url: str  # 临时直接链接，可用于 Markdown 图片等内容，仅在平台返回时存在并随 ttl 过期。


class Media(_MediaOptionalFields):
    file_uuid: str  # 文件 ID。
    file_info: str  # 文件信息，用于发送消息接口的 media 字段。
    ttl: int  # 剩余有效秒数，到期后 file_info 失效，等于 0 表示长期有效。


class Message(MessagePayload):
    edited_timestamp: str
    mention_everyone: str
    attachments: List[Attachment]
    embeds: List[Embed]
    ark: Ark
    message_reference: Reference
    markdown: MarkdownPayload
    keyboard: KeyboardPayload
    card: MessageCard
    input_notify: InputNotify
    is_wakeup: bool
    suggest_prompt: List[SuggestPrompt]


class TypesEnum(Enum):
    around = "around"
    before = "before"
    after = "after"
    latest = ""


class MessagesPager(TypedDict):
    type: TypesEnum
    id: str
    limit: str


class DmsPayload(TypedDict):
    guild_id: str  # 频道私聊会话的 guild_id，每个频道私聊会话对应独立 guild。
    channel_id: str
    creat_time: str


class DMOriginalAuthor(TypedDict):
    id: str
    username: str
    bot: bool


class DeletedMessage(TypedDict):
    guild_id: str
    channel_id: str
    id: str
    author: DMOriginalAuthor


class DeletionOperator(TypedDict):
    id: str


class DeletedMessageInfo(TypedDict):
    message: DeletedMessage
    op_user: DeletionOperator


class MediaFileType(IntEnum):
    """QQ 开放平台媒体上传 ``file_type``。"""

    IMAGE = 1
    VIDEO = 2
    VOICE = 3
    FILE = 4
    # 保留小写名称别名以维持兼容。
    image = 1
    video = 2
    audio = 3
    file = 4


FileType = MediaFileType


class MessageType(IntEnum):
    """QQ 开放平台 ``msg_type`` 与入站消息 ``message_type`` 枚举。"""

    TEXT = 0
    TEXT_IMAGE = 1
    MARKDOWN = 2
    ARK = 3
    EMBED = 4
    INPUT_NOTIFY = 6
    MEDIA = 7
    CARD = 8
    NUDGE = 104
    # 保留小写名称别名以维持兼容。
    text = 0
    text_image = 1
    markdown = 2
    ark = 3
    embed = 4
    input_notify = 6
    media = 7
    card = 8
    nudge = 104


GroupMessageType = MessageType
