# -*- coding: utf-8 -*-
import os

import botpy
from botpy import logging

from botpy.message import Message
from botpy.ext.cog_yaml import read

test_config = read(os.path.join(os.path.dirname(__file__), "config.yaml"))

_log = logging.get_logger()


class MyClient(botpy.Client):
    async def on_ready(self):
        _log.info(f"机器人“{self.robot.name}”已就绪")

    async def on_at_message_create(self, message: Message):
        # 方式 1，读取文件后传入 bytes 类型的图片数据。
        with open("resource/test.png", "rb") as img:
            img_bytes = img.read()
        await message.reply(content=f"机器人“{self.robot.name}”收到你的 @ 消息：{message.content}", file_image=img_bytes)
        # 方式 2，打开文件后直接传入文件对象。
        with open("resource/test.png", "rb") as img:
            await message.reply(content=f"机器人“{self.robot.name}”收到你的 @ 消息：{message.content}", file_image=img)
        # 方式 3，直接传入图片路径。
        await message.reply(
            content=f"机器人“{self.robot.name}”收到你的 @ 消息：{message.content}",
            file_image="resource/test.png",
        )


if __name__ == "__main__":
    # 通过预设类型设置需要监听的事件通道。
    # intents = botpy.Intents.none()
    # intents.public_guild_messages=True

    # 通过 kwargs 设置需要监听的事件通道。
    intents = botpy.Intents(public_guild_messages=True)
    client = MyClient(intents=intents)
    client.run(appid=test_config["appid"], secret=test_config["secret"])
