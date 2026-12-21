# 快速开始

本文说明如何编写并启动第一个自动回复消息的机器人。阅读前请先完成[安装](installation.md)。

## 最小可运行代码

新建 `bot.py`，继承 `botpy.Client` 并实现 `on_ready` 与 `on_message` 回调。示例：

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

在终端配置环境变量并运行脚本：

```bash
export QQBOT_APP_ID="<你的 AppID>"
export QQBOT_APP_SECRET="<你的 AppSecret>"
python3 bot.py
```

说明：

- `intents=botpy.Intents(public_messages=True)` 用于订阅单聊（C2C）与群聊公域消息事件。 <DocHint label="触发场景" kind="detail" text="用户在单聊中发送消息或在群聊中提及机器人时，客户端会触发 `on_message()`。" />
- `on_message()` 接收规范化后的 `InboundMessage`，调用 `self.send_text(message.reply_target, ...)` 即可沿原会话回复文本。
- `client.run()` 为阻塞调用，负责换取访问令牌、连接 WebSocket 网关并运行事件循环，应放在脚本末尾。 <DocHint label="启停流程" kind="detail" text="客户端先换取访问令牌并获取机器人信息，网关握手完成后触发 `on_ready()`。\n在终端按 `Ctrl+C` 停止时，客户端会自动关闭连接并回收后台资源。" />

## 接入已有异步程序

项目已运行在异步事件循环中时，可结合 `async with` 调用 `client.start()`。示例：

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

- 退出 `async with` 上下文时，客户端会自动调用 `await client.close()` 关闭连接并取消后台任务。 <DocHint label="延迟绑定" kind="detail" text="`Client.__init__` 延迟至调用 `start()` 或 `run()` 时才获取事件循环。" />
- 需要由外部框架调度运行时，可传入 `ret_coro=True`，使 `await client.start(...)` 返回后台运行协程。

## 下一步

- [客户端配置](configuration.md)：按需调整超时、分组配置或代理设置。
- [接收消息](../messaging/receiving-events.md)：按需订阅更多事件，查看消息字段。
- [发送消息](../messaging/sending-messages.md)：学习发送 Markdown、内联键盘或主动消息。
