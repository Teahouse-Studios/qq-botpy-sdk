# 快速开始与客户端配置

本文说明 `qq-botpy-sdk` 的安装方式、最小可运行示例、`Client` 核心配置参数与本地开发测试流程。

## 环境要求

运行基于 `qq-botpy-sdk` 的机器人需要满足以下条件：

- Python 3.10 及以上版本。
- QQ 机器人开放平台提供的 AppID 与 AppSecret。
- 使用 WebSocket 模式时，运行环境需要能够访问 QQ 机器人开放平台 Gateway 与 REST API。
- 使用 Webhook 模式时，需要具备平台可访问的公网 HTTPS 回调地址。

## 安装

PyPI 包名为 `qq-botpy-sdk`，Python 导入包名保持为 `botpy`。核心安装仅包含 `httpx` 与 `httpx-ws`，按需扩展功能通过可选依赖组（extra）安装。

从 PyPI 安装基础版本：

```bash
pip install --upgrade qq-botpy-sdk
```

按需安装可选依赖组：

```bash
pip install "qq-botpy-sdk[webhook]"    # Webhook Ed25519 验签（cryptography）
pip install "qq-botpy-sdk[yaml]"       # YAML 配置文件读取（PyYAML）
pip install "qq-botpy-sdk[scheduler]"  # 定时任务扩展（APScheduler）
pip install "qq-botpy-sdk[all]"        # 安装全部可选依赖
```

安装仓库最新开发版本：

```bash
pip install "git+https://github.com/Teahouse-Studios/qq-botpy-sdk.git"
```

在 `uv` 项目中添加仓库版本：

```bash
uv add "qq-botpy-sdk @ git+https://github.com/Teahouse-Studios/qq-botpy-sdk.git"
```

克隆源码用于本地开发：

```bash
git clone --recurse-submodules https://github.com/Teahouse-Studios/qq-botpy-sdk.git
cd qq-botpy-sdk
uv sync
```

## 最小可运行示例

以下示例继承 `botpy.Client`，通过统一消息回调 `on_message_context` 同时接收单聊（C2C）、群聊、频道与频道私聊（DM）消息并回复文本：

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

- `intents` 用于声明需要订阅的事件类型，全部选项参见[事件监听与模型](events.md)。
- `on_message_context` 接收经过中间件管线处理后的 `MiddlewareContext`，默认实现会调用 `on_message`。
- `client.run()` 内部创建并运行事件循环，属于阻塞调用，应放在脚本末尾。

## 启动与关闭生命周期

除同步入口 `client.run(appid, secret)` 之外，你也可以在已有异步事件循环中结合 `async with` 使用 `client.start()`：

```python
import asyncio
import os

import botpy


class MyClient(botpy.Client):
    async def on_ready(self):
        print(f"机器人 {self.robot.name} 已就绪")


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

- `Client.__init__` 延迟至调用 `start()` 或 `run()` 时按需获取事件循环，保持调用方既有事件循环状态。
- `await client.start(appid, secret, ret_coro=True)` 返回后台运行协程，便于集成至外部异步框架。
- 退出 `async with` 上下文或手动调用 `await client.close()` 时，客户端会依次停止事件传输、取消并回收待完成事件回调任务、取消活跃流式会话、关闭 WebSocket 连接、将缓存写入磁盘并关闭会话存储、取消后台素材同步任务并关闭共享 HTTP 连接池。
- 已关闭的 `Client` 实例无法再次调用 `start()`、`use()` 或发送消息，可通过 `client.is_closed()` 查询关闭状态。
- `client.robot` 属性在登录完成后可用，返回当前机器人信息 `Robot`。只读属性 `client.app_id` 返回当前登录的机器人 AppID 字符串。

## 分组配置与 `Client` 构造参数

`botpy` 提供 5 个不可变分组配置数据类，便于按职责组织客户端选项：

```python
import botpy
from botpy import (
    LoggingConfig,
    MediaConfig,
    PolicyConfig,
    SessionConfig,
    TransportConfig,
)
from botpy.protocol import JsonFileSessionStore

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    transport_config=TransportConfig(
        mode="websocket",
        timeout=10.0,
        gateway_send_timeout=30.0,
        gateway_ready_policy="shard",
    ),
    media_config=MediaConfig(),
    policy_config=PolicyConfig(markdown_support=False),
    session_config=SessionConfig(
        session_store=JsonFileSessionStore("./.botpy-sessions"),
        session_interval=5.0,
    ),
    logging_config=LoggingConfig(ext_handlers=False),
)
```

说明：

- 5 个分组配置类均可从顶层 `botpy` 或 `botpy.client` 导入。
- 除分组配置外，`Client.__init__` 仍兼容全部平铺关键字参数。以下为全部构造参数清单。

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `intents` | 必填 | `Intents` 实例，声明需要订阅的平台事件 |
| `timeout` | `5` | 单个 HTTP 请求超时时间，单位为秒 |
| `is_sandbox` | `False` | 兼容保留参数，开放平台 REST API 统一使用 `https://api.bot.qq.com` |
| `base_url` | `None` | 自定义 REST API 基础地址，为 `None` 时默认使用 `https://api.bot.qq.com` |
| `token_base_url` | `https://api.bot.qq.com` | 自定义 access token 服务基础地址 |
| `user_agent` | `"qq-botpy"` | HTTP 请求的 `User-Agent` 标头 |
| `ssl` | `None` | 传递给 `httpx` 与 `httpx-ws` 的 `ssl.SSLContext` 或布尔值，为 `None` 时启用默认证书校验 |
| `proxy` | `None` | HTTP 或 SOCKS5 代理地址，统一作用于 REST API、access token 与 WebSocket 连接 |
| `transport` | `"websocket"` | 事件接收方式，可选 `"websocket"`、`"webhook"` 或自定义 `EventTransport` 实例 |
| `webhook_host` | `"0.0.0.0"` | Webhook 模式下的监听地址 |
| `webhook_port` | `8080` | Webhook 模式下的监听端口 |
| `webhook_path` | `"/"` | Webhook 模式下的回调路径，必须以 `/` 开头 |
| `webhook_server` | `None` | 自定义 `WebhookServerAdapter` 实例，为 `None` 时使用内置 `AsyncioWebhookServer` |
| `session_store` | `None` | Gateway 会话存储 `SessionStore`，用于进程重启后恢复连接 |
| `gateway_send_timeout` | `30.0` | WebSocket 重连期间等待目标分片就绪的最大秒数，`None` 表示持续等待，`0` 表示立即失败 |
| `gateway_ready_policy` | `"shard"` | 出站消息的 Gateway 就绪检查粒度，可选 `"shard"`（按目标分片）、`"any"`（任一分片）或 `"all"`（全部分片） |
| `middlewares` | `None` | 初始消息中间件序列，按声明顺序包裹 `on_message_context` |
| `markdown_support` | `False` | 为 `True` 时 `send_text()` 默认发送原生 Markdown 消息 |
| `upload_cache` | `None` | 媒体上传缓存 `UploadCache`，默认每个客户端独立创建内存缓存 |
| `reply_limiter` | `None` | 被动回复限制器 `ReplyLimiter`，默认按来源与有效期约束回复次数 |
| `send_policy` | `None` | 消息发送失败策略 `MessageSendPolicy`，参见[错误处理与日志配置](error-handling.md) |
| `rate_limit` | `None` | 出站请求频率限制配置，默认启用，`False` 表示停用，也可传入字典或 `RateLimiter` 实例 |
| `on_message_sent` | `None` | 平台响应包含 `ext_info.ref_idx` 时触发的同步或异步回调函数 |
| `menu` | `None` | 声明式单聊全局菜单 `Menu`，登录成功后按差异同步 |
| `panels` | `None` | 声明式命令面板 `Panel` 序列，登录成功后按固定 key 非破坏性同步 |
| `config_sync_strict` | `False` | 为 `True` 时菜单或面板同步失败会中止客户端启动 |
| `media_image_quota_policy` | `None` | 素材图片数量达到上限时的自动释放策略 `MediaImageQuotaPolicy` |
| `media_image_capacity_policy` | `None` | 素材图片上传后的后台容量水位检查策略 `MediaImageCapacityPolicy` |
| `log_config` | `None` | 标准库日志配置字典或 JSON/YAML/INI 文件路径 |
| `log_format` | `None` | 控制台日志格式字符串 |
| `log_level` | `None` | 控制台日志级别 |
| `bot_log` | `True` | 控制是否启用框架日志，`None` 表示停用附加处理器，`False` 表示同时停用控制台输出 |
| `ext_handlers` | `False` | 附加日志处理器配置，默认停用文件日志，设为 `True` 启用按天轮转的 `botpy.log` 输出，或传入自定义处理器配置列表 |
| `loguru_logger` | `None` | 可选 Loguru 实例，传入后将 `botpy` 标准库日志转发至该实例 |
| `transport_config` | `None` | 仅关键字参数，传入 `TransportConfig` 实例统一配置网络、传输与可选共享 `http_client` |
| `media_config` | `None` | 仅关键字参数，传入 `MediaConfig` 实例统一配置上传缓存与素材图片策略 |
| `policy_config` | `None` | 仅关键字参数，传入 `PolicyConfig` 实例统一配置发送策略、中间件与声明式界面 |
| `session_config` | `None` | 仅关键字参数，传入 `SessionConfig` 实例统一配置会话存储与分片启动间隔 |
| `logging_config` | `None` | 仅关键字参数，传入 `LoggingConfig` 实例统一配置日志输出 |

## 网络、代理与自定义证书

`Client` 支持通过参数自定义请求地址、TLS 证书与代理：

```python
import ssl

import botpy

ssl_context = ssl.create_default_context(cafile="/path/to/ca.pem")

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    base_url="https://your-gateway.example.com",
    token_base_url="https://your-token.example.com",
    ssl=ssl_context,
    proxy="http://user:password@127.0.0.1:3128",
)
```

说明：

- `ssl` 接受 `ssl.SSLContext` 或布尔值，生产环境请保持证书校验启用。使用私有 CA 时请传入 `ssl.create_default_context(cafile=...)`。
- `proxy` 支持 `http`、`https`、`socks5`、`socks5h` URL 字符串，也支持 `httpx.Proxy` 或 `httpx.URL` 实例。传入 `None` 或空字符串表示停用代理。
- 代理 URL 包含认证信息时，日志会自动脱敏为 `user:***@host:port`。使用 `socks5` 协议需要安装 `httpx[socks]`。
- 无效代理协议、缺少主机名、端口越界或包含控制字符时，`Client` 构造阶段会立即抛出 `ValueError`。
- `httpx` 默认读取环境变量 `HTTP_PROXY`、`HTTPS_PROXY` 与 `ALL_PROXY`。明确传入 `proxy` 参数时以参数值为准。

## 本地开发与测试

在克隆后的源码目录中，可以使用以下命令执行离线测试与打包校验：

```bash
uv run python -m unittest discover -s tests -p "test_[!a]*.py"
uv run python -m compileall -q botpy examples
uv lock --check
uv build
```

说明：

- `tests/test_api.py` 需要真实机器人登录信息并会调用线上修改接口，默认发现模式已将其排除。
- 仅在准备好隔离的测试机器人与测试资源后，才可以单独运行 `tests/test_api.py`。
- 运行示例脚本前，请将 `examples/config.example.yaml` 复制为 `examples/config.yaml` 并填入登录信息，切勿提交包含真实密钥的文件。

## 相关

- [事件监听与模型](events.md)
- [消息发送、流式回复与交互](messaging.md)
- [传输层、重连与 Webhook](transport.md)
- [错误处理与日志配置](error-handling.md)
