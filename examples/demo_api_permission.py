# -*- coding: utf-8 -*-
import os

import botpy
from botpy import logging

from botpy.message import Message
from botpy.types.permission import APIPermissionDemandIdentify
from botpy.ext.cog_yaml import read

test_config = read(os.path.join(os.path.dirname(__file__), "config.yaml"))

_log = logging.get_logger()


class MyClient(botpy.Client):
    async def on_ready(self):
        _log.info(f"机器人“{self.robot.name}”已就绪")

    async def on_at_message_create(self, message: Message):
        # 先回复消息以确认收到请求。
        await message.reply(content=f"机器人“{self.robot.name}”收到消息：{message.content}")

        # 根据消息中的命令执行对应的权限接口调用。
        if "/权限列表" in message.content:
            apis = await self.api.get_permissions(message.guild_id)
            for api in apis:
                _log.info("接口：%s" % api["desc"] + "，授权状态：%d" % api["auth_status"])
        if "/请求权限" in message.content:
            demand_identity = APIPermissionDemandIdentify(path="/guilds/{guild_id}/members/{user_id}", method="GET")
            demand = await self.api.post_permission_demand(
                message.guild_id, message.channel_id, demand_identity, "获取当前频道成员信息"
            )
            _log.info("接口标题：%s" % demand["title"] + "，说明：%s" % demand["desc"])


if __name__ == "__main__":
    # 通过预设类型设置需要监听的事件通道。
    # intents = botpy.Intents.none()
    # intents.public_guild_messages=True

    # 通过 kwargs 设置需要监听的事件通道。
    intents = botpy.Intents(public_guild_messages=True)
    client = MyClient(intents=intents)
    client.run(appid=test_config["appid"], secret=test_config["secret"])
