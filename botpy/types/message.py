# -*- coding: utf-8 -*-
from enum import Enum
from typing import List, Literal, TypedDict

from .gateway import ARKData, ARKType, ArkData, ArkType, MessageExtras, MessagePayload, MsgElement  # noqa: F401
from .inline import Keyboard, KeyboardContent


class Attachment(TypedDict):
    url: str


class Thumbnail(TypedDict):
    url: str  # 图片地址


class EmbedField(TypedDict):
    name: str


class Embed(TypedDict, total=False):
    title: str  # 标题
    prompt: str  # 消息弹窗内容
    thumbnail: Thumbnail  # 缩略图
    fields: List[EmbedField]  # 消息创建时间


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


class MessageMarkdownParams(TypedDict):
    key: str
    values: List[str]


class MarkdownPayload(TypedDict, total=False):
    template_id: int
    custom_template_id: str
    params: List[MessageMarkdownParams]
    content: str
    # 是否校验 Markdown 图片转存结果；为 True 时转存失败会直接报错，默认 False
    force_verify_image_resource: bool


class KeyboardPayload(TypedDict, total=False):
    id: str
    content: KeyboardContent
    small: bool


class _MediaOptionalFields(TypedDict, total=False):
    raw_url: str  # 临时直链，可用于 Markdown 图片等内容；仅在平台返回时存在，随 ttl 过期


class Media(_MediaOptionalFields):
    file_uuid: str  # 文件ID
    file_info: str  # 文件信息，用于发消息接口的media字段使用
    ttl: int  # 有效期，标识剩余多少秒到期，到期后 file_info 失效，当等于 0 时，表示可长期使用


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
    guild_id: str  # 注意，这里是私信会话的guild_id， 每个私信会话居然是个单独的guild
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


class FileType(Enum):
    image = 1
    video = 2
    audio = 3
    file = 4


class GroupMessageType(Enum):
    text = 0
    text_image = 1
    markdown = 2
    ark = 3
    embed = 4
    media = 7
