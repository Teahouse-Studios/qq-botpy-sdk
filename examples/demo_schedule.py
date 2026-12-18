# -*- coding: utf-8 -*-
import os
import time

import botpy
from botpy import logging

from botpy.message import Message
from botpy.ext.cog_yaml import read

test_config = read(os.path.join(os.path.dirname(__file__), "config.yaml"))

_log = logging.get_logger()

CHANNEL_SCHEDULE_ID = "12333"  # 替换为目标频道的日程子频道 ID。


class MyClient(botpy.Client):
    async def on_ready(self):
        _log.info(f"机器人“{self.robot.name}”已就绪")

    async def on_at_message_create(self, message: Message):
        schedule_id: str = ""  # 日程 ID，可提前填写或在发送 /创建日程 命令后获取。
        _log.info("收到消息：%s" % message.content)
        # 先回复消息以确认收到请求。
        await message.reply(content=f"机器人“{self.robot.name}”收到你的 @ 消息：{message.content}")

        delay = 1000 * 60
        start_time = int(round(time.time() * 1000)) + delay
        end_time = start_time + delay

        # 根据消息中的命令执行对应的日程操作。
        if "/创建日程" in message.content:
            schedule = await self.api.create_schedule(
                CHANNEL_SCHEDULE_ID,
                name="test",
                start_timestamp=str(start_time),
                end_timestamp=str(end_time),
                jump_channel_id=CHANNEL_SCHEDULE_ID,
                remind_type="0",
            )
            schedule_id = schedule.id

        elif "/查询日程" in message.content:
            schedule = await self.api.get_schedule(CHANNEL_SCHEDULE_ID, schedule_id)
            _log.info(schedule)

        elif "/更新日程" in message.content:
            await self.api.update_schedule(
                CHANNEL_SCHEDULE_ID,
                schedule_id,
                name="update",
                start_timestamp=str(start_time),
                end_timestamp=str(end_time),
                jump_channel_id=CHANNEL_SCHEDULE_ID,
                remind_type="0",
            )
        elif "/删除日程" in message.content:
            await self.api.delete_schedule(CHANNEL_SCHEDULE_ID, schedule_id)


if __name__ == "__main__":
    # 通过预设类型设置需要监听的事件通道。
    # intents = botpy.Intents.none()
    # intents.public_guild_messages=True

    # 通过 kwargs 设置需要监听的事件通道。
    intents = botpy.Intents(public_guild_messages=True)
    client = MyClient(intents=intents)
    client.run(appid=test_config["appid"], secret=test_config["secret"])
