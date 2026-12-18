# qq-botpy-sdk

基于 QQ 机器人开放平台的异步 Python SDK，支持单聊、群聊与频道开发。

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/qq-botpy-sdk)](https://pypi.org/project/qq-botpy-sdk/)
[![Repository](https://img.shields.io/badge/GitHub-Teahouse--Studios%2Fqq--botpy--sdk-181717?logo=github)](https://github.com/Teahouse-Studios/qq-botpy-sdk)

## 安装

需要 Python 3.10 及以上版本。PyPI 包名为 `qq-botpy-sdk`，Python 导入包名为 `botpy`：

```bash
pip install --upgrade qq-botpy-sdk
```

可选依赖组与源码安装方式参见[安装指南](docs/getting-started/installation.md)。

## 快速开始

以下示例监听单聊与群聊消息，收到后直接原路回复文本：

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

完整的环境变量配置、启动步骤与异步上下文用法参见[快速开始](docs/getting-started/quickstart.md)。

## 文档导航

文档按学习阶段划分，完整清单参见[文档索引](docs/README.md)：

- **起步**：[安装](docs/getting-started/installation.md)、[快速开始](docs/getting-started/quickstart.md)、[客户端配置](docs/getting-started/configuration.md)
- **消息与媒体**：[接收消息](docs/messaging/receiving-events.md)、[发送消息](docs/messaging/sending-messages.md)、[单聊流式回复](docs/messaging/streaming.md)、[按钮与交互](docs/messaging/interactions.md)、[发送富媒体](docs/media/rich-media.md)
- **中间件与能力**：[中间件管线](docs/middleware/pipeline.md)、[斜杠命令路由](docs/middleware/commands.md)、[键值存储](docs/storage/kv-store.md)、[群管理](docs/features/group-management.md)
- **生产部署**：[Gateway 网关与重连](docs/production/gateway.md)、[Webhook 部署](docs/production/webhook.md)、[频率限制与排队](docs/production/rate-limits.md)、[异常处理与重试](docs/production/error-handling.md)
- **参考与迁移**：[经典事件回调速查](docs/reference/event-callbacks.md)、[迁移指南](MIGRATION.md)、[示例目录](examples/README.md)

## 项目说明与许可证

- 当前仓库 Fork 自 [tencent-connect/botpy](https://github.com/tencent-connect/botpy)，由 Teahouse Studios 社区维护，与腾讯及 QQ 机器人开放平台官方团队无关。
- 问题反馈与拉取请求（PR）请提交至 [Teahouse-Studios/qq-botpy-sdk](https://github.com/Teahouse-Studios/qq-botpy-sdk)。
- 当前项目采用 [MIT License](LICENSE)，原始上游版权声明保留在许可证文件与相关源文件中。
