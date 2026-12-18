# -*- coding: utf-8 -*-
"""使用素材管理接口将本机图片嵌入 Markdown 消息的示例。

素材图片（``/v2/media-images``）与富媒体消息的 ``file_info`` 属于 2 套独立协议。
上传素材图片后可获得 ``qqbot-media://image/v1/<token>`` 引用，仅能用于 Markdown 内嵌图片。
素材图片与富媒体文件各自独立计算配额，引用有效期按 90 天滑动顺延。

平台并非对所有机器人开放 Markdown 权限，未开放时发送会返回权限错误。
"""
import os

import botpy


class MyClient(botpy.Client):
    async def on_message(self, message):
        target = message.reply_target
        local_path = os.path.join(os.path.dirname(__file__), "resource", "test.png")

        # 上传素材并直接发送仅包含图片的 Markdown 消息。
        result = await self.send_markdown_image(target, local_path=local_path, alt="收到消息")
        print("素材引用：", result.url, "剩余有效秒数：", result.ttl)

        # 也可分步上传以获取引用地址并自行拼接 Markdown，返回的 image_id 可用于删除素材。
        uploaded = await self.upload_media_image(local_path=local_path, alt="收到消息")
        await self.send_markdown(target, f"收到消息：{message.content}\n{uploaded.markdown}")

        # 查询当前有效素材并清理历史图片。
        page = await self.list_media_images()
        for item in page.get("images", []):
            if item.get("image_id") == uploaded.image_id:
                continue
            await self.delete_media_image(item["image_id"])


if __name__ == "__main__":
    intents = botpy.Intents.none()
    intents.public_messages = True

    client = MyClient(intents=intents)
    client.run(appid=os.environ["QQBOT_APP_ID"], secret=os.environ["QQBOT_APP_SECRET"])
