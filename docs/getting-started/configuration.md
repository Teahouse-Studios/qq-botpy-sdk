# 客户端配置

本文介绍 `botpy.Client` 的常用构造参数、5 个分组配置数据类以及网络代理与证书配置。

## 最常用的 3 个参数

多数场景下，仅需在构造 `Client` 时配置事件订阅、请求超时与 Markdown 开关即可启动：

```python
import botpy

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    timeout=10,
    markdown_support=False,
)
```

说明：

- `intents`（必填）：声明需要订阅的开放平台事件集合，全部选项参见[接收消息](../messaging/receiving-events.md)。
- `timeout`（默认 `5`）：单个 HTTP 请求的超时时间，单位为秒。
- `markdown_support`（默认 `False`）：设为 `True` 时，`send_text()` 默认以原生 Markdown 格式发送。仅在机器人具备原生 Markdown 权限时启用该选项。
- 其余运行机制默认已按生产要求启用，包括出站频率限制、TLS 证书校验与零副作用日志初始化。

## 按需引入 5 个分组配置数据类

当配置项增多时，可以从顶层 `botpy`（或 `botpy.client`）导入 5 个不可变分组配置数据类，按职责组织参数：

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
    transport_config=TransportConfig(mode="websocket", timeout=10.0),
    policy_config=PolicyConfig(markdown_support=False),
    media_config=MediaConfig(),
    session_config=SessionConfig(session_store=JsonFileSessionStore("./.botpy-sessions")),
    logging_config=LoggingConfig(ext_handlers=False),
)
```

各分组配置数据类的职责、主要字段与专题页面如下：

| 配置类 | 参数名 | 常用字段 | 专题文档 |
| --- | --- | --- | --- |
| `TransportConfig` | `transport_config` | `mode`、`timeout`、`base_url`、`token_base_url`、`user_agent`、`ssl`、`proxy`、`rate_limit`、`http_client`、`webhook_*`、`gateway_send_timeout`、`gateway_ready_policy` | [Gateway 网关与重连](../production/gateway.md)、[Webhook 部署](../production/webhook.md)、[频率限制与排队](../production/rate-limits.md) |
| `PolicyConfig` | `policy_config` | `markdown_support`、`reply_limiter`、`send_policy`、`on_message_sent`、`middlewares`、`menu`、`panels`、`config_sync_strict` | [发送消息](../messaging/sending-messages.md)、[中间件管线](../middleware/pipeline.md)、[异常处理与重试](../production/error-handling.md) |
| `MediaConfig` | `media_config` | `upload_cache`、`quota_policy`、`capacity_policy` | [发送富媒体](../media/rich-media.md)、[素材图片管理](../media/media-images.md) |
| `SessionConfig` | `session_config` | `session_store`、`session_interval` | [Gateway 网关与重连](../production/gateway.md) |
| `LoggingConfig` | `logging_config` | `config`、`format`、`level`、`bot_log`、`ext_handlers`、`loguru_logger` | [日志配置](../production/logging.md) |

说明：

- 5 个分组参数均为仅关键字参数。传入某一组配置对象时，该组内的全部选项均以配置对象为准。
- `Client.__init__` 同时保留平铺关键字参数（例如 `proxy`、`rate_limit`、`middlewares`、`session_store`、`loguru_logger`），适合仅需调整少数选项的场景。

## 网络代理、自定义地址与 TLS 证书

若运行环境需要经过代理访问开放平台，或使用自建网关与私有证书颁发机构（CA），可以通过 `proxy`、`base_url`、`token_base_url` 与 `ssl` 参数配置：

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

- `proxy` 同时作用于 REST API、访问令牌请求与 Gateway WebSocket 连接，支持 `http`、`https`、`socks5`、`socks5h` URL 字符串以及 `httpx.Proxy`、`httpx.URL` 实例。
- 使用 `socks5` 或 `socks5h` 代理时需要先安装 `httpx[socks]`（提供 `socksio`）。代理 URL 包含账号密码时，日志输出会自动脱敏为 `user:***@host:port`。
- 传入 `None` 或空白字符串表示未在参数中指定代理，此时 `httpx` 会按默认规则遵循环境变量 `HTTP_PROXY`、`HTTPS_PROXY` 与 `ALL_PROXY`。无效代理地址会在构造 `Client` 时立即抛出 `ValueError`。
- `ssl` 接受 `ssl.SSLContext` 或布尔值，为 `None` 时启用默认证书校验。
- 开放平台 REST API 默认地址为 `https://api.bot.qq.com`。`is_sandbox` 仅作为兼容参数保留，自定义地址请通过 `base_url` 与 `token_base_url` 指定。

## 客户端状态与资源关闭

客户端运行期间提供以下只读属性与关闭方法：

- `client.robot`：登录完成后返回当前机器人信息 `Robot`（包含 `id`、`name`、`avatar`），未登录时访问会抛出 `RuntimeError`。
- `client.app_id`：返回当前登录的 AppID 字符串，未登录时返回 `None`。
- `client.is_closed()`：查询客户端是否已关闭。
- `await client.close()`：统一停止事件传输、取消事件回调任务与活跃流式会话、关闭会话存储、停止后台同步任务并关闭共享 HTTP 连接池。已关闭的实例无法再次调用 `start()`、`use()` 或发送消息。

## 下一步

- [Gateway 网关与重连](../production/gateway.md)：配置重连策略、会话持久化与分片就绪策略。
- [频率限制与排队](../production/rate-limits.md)：了解出站配额与未认证机器人档位设置。
- [日志配置](../production/logging.md)：按需启用控制台输出、文件轮转或 Loguru 转发。
