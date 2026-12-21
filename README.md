# qq-botpy-sdk

`qq-botpy-sdk` 是基于 QQ 机器人开放平台的异步 Python SDK，支持在单聊、群聊、频道中开发机器人。

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/qq-botpy-sdk)](https://pypi.org/project/qq-botpy-sdk/)
[![Repository](https://img.shields.io/badge/GitHub-Teahouse--Studios%2Fqq--botpy--sdk-181717?logo=github)](https://github.com/Teahouse-Studios/qq-botpy-sdk)

## 安装

运行环境需要 Python 3.10 及以上版本。PyPI 包名为 `qq-botpy-sdk`，Python 导入包名为 `botpy`。

使用 `pip` 安装稳定版本：

```bash
pip install --upgrade qq-botpy-sdk
```

其他安装方式参见[安装](docs/getting-started/installation.md)。

## 快速开始

以下示例订阅公域消息事件，收到消息后沿原会话回复文本：

```python
import os
import botpy


class MyClient(botpy.Client):
    async def on_message(self, message):
        await self.send_text(message.reply_target, f"收到：{message.content}")


client = MyClient(intents=botpy.Intents(public_messages=True))
client.run(
    appid=os.environ["QQBOT_APP_ID"],
    secret=os.environ["QQBOT_APP_SECRET"],
)
```

完整的启动步骤参见[快速开始](docs/getting-started/quickstart.md)。

## 文档导航

完整目录参见[文档索引](docs/README.md)。常用文档按主题分类如下：

- **起步**：[安装](docs/getting-started/installation.md)、[快速开始](docs/getting-started/quickstart.md)、[客户端配置](docs/getting-started/configuration.md)
- **消息收发**：[接收消息](docs/messaging/receiving-events.md)、[发送消息](docs/messaging/sending-messages.md)、[单聊流式回复](docs/messaging/streaming.md)、[按钮交互](docs/messaging/interactions.md)、[发送富媒体](docs/media/rich-media.md)
- **功能扩展**：[中间件管线](docs/middleware/pipeline.md)、[斜杠命令路由](docs/middleware/commands.md)、[键值存储](docs/storage/kv-store.md)、[群管理](docs/features/group-management.md)
- **生产部署**：[WebSocket 网关](docs/production/gateway.md)、[Webhook 部署](docs/production/webhook.md)、[频率限制](docs/production/rate-limits.md)、[错误处理](docs/production/error-handling.md)
- **参考资料**：[经典事件回调速查](docs/reference/event-callbacks.md)、[迁移指南](MIGRATION.md)、[示例目录](examples/README.md)

## 项目说明

- 当前仓库 Fork 自 [tencent-connect/botpy](https://github.com/tencent-connect/botpy)，由 Teahouse Studios 社区独立维护，不属于腾讯或 QQ 机器人开放平台官方项目。
- 可在 [Teahouse-Studios/qq-botpy-sdk](https://github.com/Teahouse-Studios/qq-botpy-sdk) 提交问题反馈或拉取请求（PR）。

## 许可证

当前仓库采用 [MIT License](LICENSE)。原始上游版权声明保留在许可证文件和相关源文件中。
