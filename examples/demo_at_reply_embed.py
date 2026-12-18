# -*- coding: utf-8 -*-
import os

import botpy
from botpy import logging

from botpy.message import Message
from botpy.types.message import Embed, EmbedField
from botpy.ext.cog_yaml import read

test_config = read(os.path.join(os.path.dirname(__file__), "config.yaml"))

_log = logging.get_logger()


class MyClient(botpy.Client):
    async def on_ready(self):
        _log.info(f"机器人“{self.robot.name}”已就绪")

    async def on_at_message_create(self, message: Message):
        # 构造 Embed 消息请求数据。
        embed = Embed(
            title="embed消息",
            prompt="消息透传显示",
            fields=[
                EmbedField(name="<@!1234>hello world"),
                EmbedField(name="<@!1234>hello world"),
            ],
        )

        # embed = {
        #     "title": "embed消息",
        #     "prompt": "消息透传显示",
        #     "fields": [
        #         {"name": "<@!1234>hello world"},
        #         {"name": "<@!1234>hello world"},
        #     ],
        # }

        await self.api.post_message(channel_id=message.channel_id, embed=embed)
        # await message.reply(embed=embed)  # 也可直接调用 reply 发送。


if __name__ == "__main__":
    # 通过预设类型设置需要监听的事件通道。
    # intents = botpy.Intents.none()
    # intents.public_guild_messages=True

    # 通过 kwargs 设置需要监听的事件通道。
    intents = botpy.Intents(public_guild_messages=True)
    client = MyClient(intents=intents)
    client.run(appid=test_config["appid"], secret=test_config["secret"])
