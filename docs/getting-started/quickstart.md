# 快速开始

本文说明如何编写并启动第一个自动回复消息的机器人。阅读前需要先完成[安装](installation.md)。

## 最小可运行代码

创建文件 `bot.py`，继承 `botpy.Client` 并实现 `on_ready` 与 `on_message`：

```python
import os
import botpy


class MyClient(botpy.Client):
    async def on_ready(self):
        print(f"机器人 {self.robot.name} 已连接")

    async def on_message(self, message):
        await self.send_text(message.reply_target, f"收到：{message.content}")


client = MyClient(intents=botpy.Intents(public_messages=True))
client.run(
    appid=os.environ["QQBOT_APP_ID"],
    secret=os.environ["QQBOT_APP_SECRET"],
)
```

说明：

- `intents=botpy.Intents(public_messages=True)` 订阅单聊（C2C）与群聊公域消息事件。
- `on_message` 接收规范化后的 `InboundMessage`，调用 `self.send_text(message.reply_target, ...)` 即可沿原会话回复文本。
- `client.run()` 内部创建并运行事件循环，属于阻塞调用，应放在脚本末尾。

## 启动机器人

在终端设置机器人 AppID 与 AppSecret 环境变量后运行脚本：

```bash
export QQBOT_APP_ID="<你的 AppID>"
export QQBOT_APP_SECRET="<你的 AppSecret>"
python3 bot.py
```

## 启动后的运行过程

脚本运行后会依次执行以下步骤：

1. 客户端使用 AppID 与 AppSecret 向开放平台换取访问令牌并获取机器人信息。
2. 客户端连接开放平台 WebSocket 网关，握手完成后触发 `on_ready()` 并在终端打印机器人名称。
3. 当用户在单聊中发送消息或在群聊中 @ 机器人时，客户端触发 `on_message()` 并原样回复消息文本。
4. 在终端按 `Ctrl+C` 可停止运行，客户端会自动关闭连接并回收后台资源。

## 在已有异步程序中启动

如果代码已经运行在异步事件循环中，可以结合 `async with` 调用 `client.start()`：

```python
import asyncio
import os
import botpy


class MyClient(botpy.Client):
    async def on_message(self, message):
        await self.send_text(message.reply_target, f"收到：{message.content}")


async def main():
    intents = botpy.Intents(public_messages=True)
    async with MyClient(intents=intents) as client:
        await client.start(
            appid=os.environ["QQBOT_APP_ID"],
            secret=os.environ["QQBOT_APP_SECRET"],
        )


asyncio.run(main())
```

说明：

- `Client.__init__` 延迟至调用 `start()` 或 `run()` 时获取事件循环，保持外部事件循环原样。
- 退出 `async with` 上下文时，客户端会自动调用 `await client.close()` 关闭连接与任务。
- 若需要交由外部框架自行调度，可传入 `ret_coro=True` 让 `await client.start(...)` 返回后台运行协程。

## 下一步

- [客户端配置](configuration.md)：按需调整超时、分组配置与代理设置。
- [接收消息](../messaging/receiving-events.md)：按需订阅更多事件并查看消息字段。
- [发送消息](../messaging/sending-messages.md)：学习发送 Markdown、内联键盘与主动消息。
