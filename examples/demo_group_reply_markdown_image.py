# -*- coding: utf-8 -*-
"""在单聊（C2C）与群聊 Markdown 消息中引用平台临时直接链接的示例。

``upload_media()`` 返回的 ``file_info`` 仅能用于 ``msg_type=7`` 的富媒体消息。
Markdown 图片需要提供 URL，因此此处调用 ``upload_media_url()`` 获取 ``raw_url``。
平台并非对所有机器人开放 Markdown 权限，未开放时发送会返回权限错误。
"""
import os

import botpy
from botpy.protocol import MediaFileType, format_qqbot_markdown_image


class MyClient(botpy.Client):
    async def on_message(self, message):
        # 统一入站消息包含 reply_target，可直接用于上传与发送。
        target = message.reply_target
        with open(os.path.join(os.path.dirname(__file__), "resource", "test.png"), "rb") as source:
            data = source.read()

        # 小图片默认采用一次性上传并仅返回 file_info，需要直接链接时必须使用分片上传。
        uploaded = await self.upload_media_url(
            target,
            MediaFileType.IMAGE,
            data=data,
            file_name="test.png",
        )
        image_markdown = format_qqbot_markdown_image(uploaded.raw_url)

        # raw_url 为临时直接链接，uploaded.ttl 为剩余有效秒数，过期后需要重新上传。
        await self.send_markdown(target, content=f"收到消息：{message.content}\n{image_markdown}")


if __name__ == "__main__":
    intents = botpy.Intents.none()
    intents.public_messages = True

    client = MyClient(intents=intents)
    client.run(appid=os.environ["QQBOT_APP_ID"], secret=os.environ["QQBOT_APP_SECRET"])
