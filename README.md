# qq-botpy-sdk

基于 QQ 机器人开放平台的异步 Python SDK 与机器人开发框架。

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/qq-botpy-sdk)](https://pypi.org/project/qq-botpy-sdk/)
[![Repository](https://img.shields.io/badge/GitHub-Teahouse--Studios%2Fqq--botpy--sdk-181717?logo=github)](https://github.com/Teahouse-Studios/qq-botpy-sdk)
[![Status](https://img.shields.io/badge/status-community%20maintained-orange)](#项目状态)

## 项目状态

当前仓库 Fork 自 [tencent-connect/botpy](https://github.com/tencent-connect/botpy)，由 Teahouse Studios 独立维护。PyPI 包名为 `qq-botpy-sdk`，Python 导入包名保持为 `botpy`。

使用前请注意以下事项：

- 当前项目为社区维护版本，与腾讯及 QQ 机器人开放平台官方团队无关。
- 问题反馈、功能建议与拉取请求（PR）请提交至 [Teahouse-Studios/qq-botpy-sdk](https://github.com/Teahouse-Studios/qq-botpy-sdk)。
- 升级前请查阅[迁移指南](MIGRATION.md)确认配置与接口变更。
- QQ、QQ 机器人及相关名称与商标归其权利人所有。

## 核心能力

- **连接与传输**：支持 WebSocket Gateway（`GatewayTransport`、心跳 ACK、Resume、关闭代码分类重连、分片级就绪检查与会话持久化）与内置 Webhook 服务（Ed25519 验签、回调验证、重放保护、连接并发与读超时限制），同时支持自定义 `EventTransport`。
- **HTTP 与频率限制**：基于 `httpx` 与 `httpx-ws` 提供共享连接池、并发安全令牌缓存与后台刷新、覆盖全部静态路由的队列化令牌桶、对话消息优先调度、按 `err_code` 与随机抖动退避重试、代理与自定义 TLS 证书，以及通用 REST 调用入口。
- **消息、媒体与流式回复**：统一封装单聊（C2C）、群聊、频道与频道私聊（DM）消息模型，支持文本切分、被动回复自动回退、单聊自动建议（`suggest_prompt`）、分片上传、素材管理与单聊流式回复。
- **平台业务与交互**：提供群基本信息、群公告、群成员与黑名单、入群审批、成员禁止发言、自动审批策略、声明式全局菜单与命令面板，以及高层交互确认接口。
- **中间件与存储**：内置过滤、文本清洗、访问控制、提及判断、入站频率限制、会话并发保护、斜杠命令路由、对话历史、引用解析与输入状态中间件，并提供可插拔异步键值存储与适配器。
- **配置与可观测性**：提供按需导入的公开命名空间、5 个 `Client` 分组配置数据类、零副作用标准库 `logging` 初始化、可选 Loguru 桥接，以及结构化异常体系与频率限制运行快照。

## 安装

运行环境要求 Python 3.10 及以上版本，并需要 QQ 机器人开放平台的 AppID 与 AppSecret。核心安装仅包含 `httpx` 与 `httpx-ws`，按需功能通过可选依赖组（extra）提供。

从 PyPI 安装基础版本：

```bash
pip install --upgrade qq-botpy-sdk
```

按需安装可选依赖组（Webhook 验签、YAML 配置、定时任务或全部功能）：

```bash
pip install "qq-botpy-sdk[webhook]"
pip install "qq-botpy-sdk[yaml]"
pip install "qq-botpy-sdk[scheduler]"
pip install "qq-botpy-sdk[all]"
```

安装仓库最新开发版本：

```bash
pip install "git+https://github.com/Teahouse-Studios/qq-botpy-sdk.git"
```

在 `uv` 项目中安装：

```bash
uv add "qq-botpy-sdk @ git+https://github.com/Teahouse-Studios/qq-botpy-sdk.git"
```

安装后使用 `import botpy` 导入。

## 快速开始

以下最小示例通过 `on_message_context` 统一处理单聊、群聊、频道与频道私聊消息并回复文本：

```python
import os

import botpy


class MyClient(botpy.Client):
    async def on_ready(self):
        print(f"机器人 {self.robot.name} 已连接")

    async def on_message_context(self, context):
        message = context.message
        print(message.event_type, message.author_id, message.content)
        await self.send_text(
            message.reply_target,
            f"收到：{message.content}",
        )


intents = botpy.Intents(
    public_messages=True,
    public_guild_messages=True,
    direct_message=True,
    interaction=True,
)

client = MyClient(intents=intents)
client.run(
    appid=os.environ["QQBOT_APP_ID"],
    secret=os.environ["QQBOT_APP_SECRET"],
)
```

说明：

- 经典事件回调（例如 `on_at_message_create`、`on_c2c_message_create`、`on_group_at_message_create` 与 `on_interaction_create`）保持兼容。
- 完整的客户端配置参数、异步生命周期管理、代理与证书配置参见[快速开始与客户端配置](docs/getting-started.md)。

## 文档导航

完整目录参见[文档索引](docs/README.md)，按主题分域查阅如下：

| 文档 | 内容 |
| --- | --- |
| [快速开始与客户端配置](docs/getting-started.md) | 安装方式、最小示例、`Client` 构造参数、代理与证书、本地开发测试 |
| [事件监听与模型](docs/events.md) | `Intents` 订阅、统一事件模型、消息结构与全部经典事件回调 |
| [消息发送、流式回复与交互](docs/messaging.md) | 统一消息发送、被动回复限制、消息撤回、单聊流式回复、交互确认与通用 REST |
| [媒体上传、素材管理与工具函数](docs/media.md) | 富媒体上传与缓存、分片上传、Markdown 素材图片管理与协议工具函数 |
| [中间件与持久化存储](docs/middleware-and-storage.md) | 中间件管线、内置中间件参考、`KVStore` 与会话、历史、引用存储适配器 |
| [传输层、重连与 Webhook](docs/transport.md) | WebSocket Gateway 重连策略、会话持久化、Webhook 验签与独立 `ApiClient` |
| [请求频率限制与排队](docs/rate-limits.md) | 出站请求通道划分、队列优先级、认证档位配额与默认接口限制表 |
| [错误处理与日志配置](docs/error-handling.md) | 结构化异常体系、消息发送失败处置、撤回异常子类、标准库日志与 Loguru |
| [群管理接口与事件](docs/group-management.md) | 群信息、群公告、成员与黑名单、入群审批、禁止发言与自动审批策略 |
| [自定义菜单与命令面板](docs/menu-and-panel.md) | 声明式 `Menu` 与 `Panel`、启动同步规则与多副本部署说明 |
| [频道接口与扩展工具](docs/guild-and-legacy.md) | QQ 频道系列 REST 接口、`Permission` 权限位与 `botpy.ext` 辅助模块 |
| [迁移指南](MIGRATION.md) | 版本升级与从历史代码迁移时的配置、协议与兼容性说明 |
| [示例目录](examples/README.md) | 频道、群聊、单聊、媒体、素材管理与统一客户端示例代码 |

## 本地开发与测试

克隆仓库后同步依赖并运行离线测试套件：

```bash
git clone --recurse-submodules https://github.com/Teahouse-Studios/qq-botpy-sdk.git
cd qq-botpy-sdk
uv sync
uv run python -m unittest discover -s tests -p "test_[!a]*.py"
uv run python -m compileall -q botpy examples scripts tests
uv lock --check
```

若需要本地构建静态文档站点（依赖 Node.js 22 及以上版本与 `vendor/akari-bot-docs-template` 子模块）：

```bash
python3 scripts/docs_generator.py build --base /qq-botpy-sdk/
```

说明：

- 默认测试发现模式会排除 `tests/test_api.py`。该测试文件依赖真实平台账号并会操作线上资源，仅在准备好隔离测试机器人时手动运行。

## 当前边界

- SDK 未捆绑 `silk-wasm` 或 MP3 WASM 音频解码器，语音能力通过原生格式直传、PCM/WAV 工具函数与可选系统 FFmpeg 提供。
- 内置 JSON 文件会话与键值存储面向单进程轻量部署。多进程部署应按 `SessionStore` 或 `KVStore` 协议接入共享存储。
- 平台新增但 SDK 尚未封装的事件可通过 `on_raw_event` 接收，消息发送新增字段可通过 `Client.send(..., extra={...})` 原样传递。

## 许可证

当前仓库采用 [MIT License](LICENSE)，原始上游版权声明保留在许可证文件与相关源文件中。
