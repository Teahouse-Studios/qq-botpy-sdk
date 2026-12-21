# 客户端配置

本文介绍 `botpy.Client` 的常用构造选项、分组配置数据类与网络传输配置。

## 常用参数

多数场景下，仅需设置事件订阅、请求超时与 Markdown 开关即可启动客户端。示例：

```python
import botpy

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    timeout=10,
    markdown_support=False,
)
```

说明：

- `intents`（必填）：用于声明需要订阅的开放平台事件集合，全部标志位参见[接收消息](../messaging/receiving-events.md)。
- `timeout`（默认 `5`）：单个 HTTP 请求的超时时间，单位为秒。 <DocHint label="默认机制" kind="detail" text="出站频率限制、TLS 证书校验与静默日志初始化均默认启用。" />
- `markdown_support`（默认 `False`）：设为 `True` 时，`send_text()` 默认以原生 Markdown 格式发送。 <DocHint label="权限说明" kind="tip" text="原生 Markdown 无需申请权限即可使用，按需启用 `markdown_support=True` 切换 `send_text()` 默认发送格式。" />

## 分组配置

配置项较多时，可从顶层 `botpy`（或 `botpy.client`）导入 5 个不可变分组配置数据类按职责组织参数：

| 配置类 | 参数名 | 常用字段 | 专题文档 |
| --- | --- | --- | --- |
| `TransportConfig` | `transport_config` | `mode`、`timeout`、`base_url`、`token_base_url`、`user_agent`、`ssl`、`proxy`、`rate_limit`、`http_client`、`webhook_*`、`gateway_send_timeout`、`gateway_ready_policy` | [WebSocket 网关](../production/gateway.md)、[Webhook 部署](../production/webhook.md)、[频率限制](../production/rate-limits.md) |
| `PolicyConfig` | `policy_config` | `markdown_support`、`reply_limiter`、`send_policy`、`on_message_sent`、`middlewares`、`menu`、`panels`、`config_sync_strict` | [发送消息](../messaging/sending-messages.md)、[中间件管线](../middleware/pipeline.md)、[错误处理](../production/error-handling.md) |
| `MediaConfig` | `media_config` | `upload_cache`、`quota_policy`、`capacity_policy` | [发送富媒体](../media/rich-media.md)、[素材图片](../media/media-images.md) |
| `SessionConfig` | `session_config` | `session_store`、`session_interval` | [WebSocket 网关](../production/gateway.md) |
| `LoggingConfig` | `logging_config` | `config`、`format`、`level`、`bot_log`、`ext_handlers`、`loguru_logger` | [日志配置](../production/logging.md) |

5 个分组参数均为仅关键字参数，传入后覆盖该组全部选项。 <DocHint label="平铺参数" kind="tip" text="仅需调整少数选项时，可直接向 `Client` 传入 `proxy`、`rate_limit`、`middlewares`、`session_store`、`loguru_logger` 等平铺关键字参数。" />

示例：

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

## 网络配置

### 网络代理

需要通过代理访问开放平台时，可通过 `proxy` 统一配置 REST API、访问令牌请求与 WebSocket 网关代理。示例：

```python
import botpy

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    proxy="http://user:password@127.0.0.1:3128",
)
```

说明：

- 支持 `http`、`https`、`socks5`、`socks5h` URL 字符串，以及 `httpx.Proxy`、`httpx.URL` 实例。 <DocHint label="代理依赖" kind="tip" text="使用 `socks5` 或 `socks5h` 代理前，需要先安装 `httpx[socks]`（提供 `socksio`）。" /> <DocHint label="脱敏校验" kind="detail" text="包含账号密码的代理 URL 在日志中会自动脱敏为 `user:***@host:port`。\n代理地址无效时，构造 `Client` 会立即抛出 `ValueError`。" />
- 传入 `None` 或空白字符串时，`httpx` 按默认规则遵循环境变量 `HTTP_PROXY`、`HTTPS_PROXY` 与 `ALL_PROXY`。

### 自定义接口地址

开放平台 REST API 默认地址为 `https://api.bot.qq.com`。接入自建网关或测试代理时，可通过 `base_url` 与 `token_base_url` 指定接口地址。 <DocHint label="兼容参数" kind="limit" text="`is_sandbox` 仅作为兼容参数保留，自定义接口地址请使用 `base_url` 与 `token_base_url`。" />

示例：

```python
import botpy

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    base_url="https://your-gateway.example.com",
    token_base_url="https://your-token.example.com",
)
```

### TLS 证书

客户端默认启用 TLS 证书校验。使用私有证书颁发机构（CA）时，可通过 `ssl` 传入自定义证书上下文。 <DocHint label="参数类型" kind="detail" text="`ssl` 接受 `ssl.SSLContext` 或布尔值，为 `None` 时启用默认证书校验。" />

示例：

```python
import ssl
import botpy

ssl_context = ssl.create_default_context(cafile="/path/to/ca.pem")
client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    ssl=ssl_context,
)
```

## 生命周期

运行期间可查询客户端状态，退出时通过 `close()` 或 `async with` 回收运行资源：

- `client.robot`：登录完成后返回当前机器人信息 `Robot`（包含 `id`、`name`、`avatar`）。 <DocHint label="未登录" kind="limit" text="登录完成前访问 `client.robot` 会抛出 `RuntimeError`。" />
- `client.app_id`：返回当前登录的 AppID 字符串，未登录时返回 `None`。
- `client.is_closed()`：查询客户端是否已关闭。
- `await client.close()`：退出 `async with client:` 上下文时自动调用，按顺序回收全部运行资源。 <DocHint label="关闭顺序" kind="detail" text="依次停止事件传输连接、取消未完成回调任务与活跃流式会话、关闭会话存储并停止后台同步任务，最后关闭共享 HTTP 连接池。\n客户端关闭后，无法再对其调用 `start()`、`use()` 或发送消息。" />

## 下一步

- [WebSocket 网关](../production/gateway.md)：配置重连策略、会话持久化或分片就绪策略。
- [频率限制](../production/rate-limits.md)：了解出站配额，配置未认证机器人档位。
- [日志配置](../production/logging.md)：按需启用控制台输出、文件轮转或 Loguru 转发。
