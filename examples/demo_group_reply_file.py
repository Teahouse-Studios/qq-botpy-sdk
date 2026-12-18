# -*- coding: utf-8 -*-
import asyncio
import os

import botpy
from botpy import logging
from botpy.ext.cog_yaml import read
from botpy.message import GroupMessage, Message

test_config = read(os.path.join(os.path.dirname(__file__), "config.yaml"))

_log = logging.get_logger()


class MyClient(botpy.Client):
    async def on_ready(self):
        _log.info(f"机器人“{self.robot.name}”已就绪")

    async def on_group_at_message_create(self, message: GroupMessage):
        file_url = ""  # 填写待上传资源的 URL。
        uploadMedia = await message._api.post_group_file(
            group_openid=message.group_openid,
            file_type=1,  # 文件类型需要与资源匹配，支持的类型参见方法说明。
            url=file_url  # 资源文件 URL。
        )

        # 上传完成后获取 Media 对象，用于发送富媒体消息。
        await message._api.post_group_message(
            group_openid=message.group_openid,
            msg_type=7,  # 7 表示富媒体消息类型。
            msg_id=message.id,
            media=uploadMedia
        )

if __name__ == "__main__":
    # 通过预设类型设置需要监听的事件通道。
    # intents = botpy.Intents.none()
    # intents.public_messages=True

    # 通过 kwargs 设置需要监听的事件通道。
    intents = botpy.Intents(public_messages=True)
    client = MyClient(intents=intents)
    client.run(appid=test_config["appid"], secret=test_config["secret"])
