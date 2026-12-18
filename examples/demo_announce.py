# -*- coding: utf-8 -*-
import os

import botpy
from botpy import logging

from botpy.message import Message
from botpy.types.announce import AnnouncesType
from botpy.ext.cog_yaml import read

test_config = read(os.path.join(os.path.dirname(__file__), "config.yaml"))

_log = logging.get_logger()


class MyClient(botpy.Client):
    async def on_at_message_create(self, message: Message):
        _log.info(f"机器人“{self.robot.name}”收到消息：{message.content}")

        # 先回复消息以确认收到命令。
        await self.api.post_message(message.channel_id, content="已收到命令：%s" % message.content)

        # 根据命令内容对引用的消息设置或删除公告。
        message_id = message.message_reference.message_id
        if "/建公告" in message.content:
            await self.api.create_announce(message.guild_id, message.channel_id, message_id)

        elif "/删公告" in message.content:
            await self.api.delete_announce(message.guild_id, message_id)

        elif "/设置推荐子频道" in message.content:
            channel_list = [{"channel_id": message.channel_id, "introduce": "introduce"}]
            await self.api.create_recommend_announce(message.guild_id, AnnouncesType.MEMBER, channel_list)


if __name__ == "__main__":
    # 通过预设类型设置需要监听的事件通道。
    # intents = botpy.Intents.none()
    # intents.public_guild_messages=True

    # 通过 kwargs 设置需要监听的事件通道。
    intents = botpy.Intents(public_guild_messages=True)
    client = MyClient(intents=intents)
    client.run(appid=test_config["appid"], secret=test_config["secret"])
