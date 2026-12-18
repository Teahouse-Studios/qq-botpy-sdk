# -*- coding: utf-8 -*-
"""子频道跳转标记（``#name``）解析与转义工具。

注意事项：
- 发送格式要求为 ``#name ``，末尾自动添加的空格必须保留。
- 无法区分真实子频道跳转与普通同名文本。
- 当存在同名子频道时无法准确区分目标子频道。
- 当接口提供正式的子频道跳转字段时，应停止使用该模块。
"""

__all__ = [
    "get_channel_jump",
    "get_channel_jump_strict",
    "escape_channel_jump"
]

import re
from typing import List, Dict

from botpy import BotAPI
from botpy.message import Message

_CHANNEL_JUMP_RE = re.compile(r"#(.{1,12}?)(?= )")


def get_channel_jump(text: str = None, message: Message = None) -> List[str]:
    """粗略识别文本中的子频道跳转标记。

    :param text: 待解析的文本，为空时使用 ``message.content``
    :param message: 消息对象
    :return: 不包含 ``#`` 前缀的子频道名称列表
    """
    return _CHANNEL_JUMP_RE.findall(message.content if text is None else text)


async def get_channel_jump_strict(api: BotAPI, message: Message = None, text: str = None,
                                  guild_id: str = None) -> Dict[str, str]:
    """结合频道列表准确识别文本中的子频道跳转标记。

    :param api: ``BotAPI`` 实例
    :param message: 消息对象
    :param text: 待解析的文本，为空时使用 ``message.content``
    :param guild_id: 频道 ID，为空时使用 ``message.guild_id``
    :return: 去重后的映射字典，键为不包含 ``#`` 前缀的子频道名称，值为子频道 ID
    """
    channels = await api.get_channels(guild_id or message.guild_id)
    text = message.content if text is None else text
    jumps = {}

    for channel in channels:
        if "#%s " % channel["name"] in text:
            jumps[channel["name"]] = channel["id"]

    return jumps


async def escape_channel_jump(api: BotAPI, message: Message = None, text: str = None, guild_id: str = None) -> str:
    """将文本中的子频道跳转标记转义为 ``<#id>`` 格式。

    :param api: ``BotAPI`` 实例
    :param message: 消息对象
    :param text: 待转义的文本，为空时使用 ``message.content``
    :param guild_id: 频道 ID，为空时使用 ``message.guild_id``
    :return: 转义后的文本
    """
    channels = await api.get_channels(guild_id or message.guild_id)
    text = message.content if text is None else text

    for channel in channels:
        text = text.replace("#%s " % channel["name"], "<#%s> " % channel["id"])

    return text
