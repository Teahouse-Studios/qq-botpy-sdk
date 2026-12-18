# 传输层、重连与 Webhook

本文介绍 `qq-botpy-sdk` 的 WebSocket Gateway 连接管理、重连策略、Webhook 回调模式以及底层 `TokenManager` 与 `ApiClient` 的独立使用方式。

## 事件传输模式

`Client` 通过 `transport` 参数支持 3 种事件接入方式：

- `"websocket"`（默认）：通过 `GatewayTransport` 连接 QQ 开放平台 WebSocket Gateway，自动处理分片（`GatewayShardPool`）、心跳、鉴权与连接恢复。
- `"webhook"`：启动内置 HTTP 回调服务器，接收平台推送的 Webhook 事件。
- 自定义 `EventTransport` 实例：实现 `start(handler)` 与 `close()` 2 个异步方法，将自定义传输来源的 `RawEvent` 交由客户端分发。

## WebSocket Gateway 机制

### 分片、心跳与恢复

WebSocket 模式下，客户端按以下流程维护长连接：

1. 登录成功后请求 `GET /gateway/bot` 获取接入地址、建议分片数与启动并发限制。
2. 按 `max_concurrency` 分批建立分片连接，批次之间间隔 5 秒。
3. 收到 Opcode 10（Hello）后，根据服务端返回的 `heartbeat_interval` 周期性发送携带最新序列号的心跳帧（Opcode 1）。
4. 校验服务端返回的 Opcode 11（Heartbeat ACK）。若超过 1 个心跳周期未收到确认，客户端会主动关闭当前连接并进入恢复流程。
5. 若存在有效的会话记录（`session_id` 与 `sequence`），优先发送 Opcode 6（Resume）从断点补发事件。否则发送 Opcode 2（Identify）建立新会话。

### 会话持久化

通过 `session_store` 参数配置会话存储后，进程重启时可以复用已有会话直接恢复：

```python
import botpy
from botpy.protocol import JsonFileSessionStore

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    session_store=JsonFileSessionStore("./.botpy-sessions", ttl=300),
)
```

说明：

- `JsonFileSessionStore` 按机器人 AppID 与分片编号将 `SessionState` 写入独立 JSON 文件，默认节流间隔为 1 秒、有效期为 300 秒，文件写入卸载至工作线程异步节流执行。
- 进程启动加载会话时，通过 `botpy.protocol.session.validate_session_state()` 校验记录有效期与分片总数。若记录已过期或分片总数发生变化，客户端会自动清理旧记录并重新执行 Identify。
- Gateway 会话模型 `Session` 与分片配置 `ShardConfig` 定义在 `botpy.types.session`，采用强类型数据类并保留字典下标访问兼容。
- 多进程部署请改用基于共享存储的 `KVSessionStore`，参见[中间件与持久化存储](middleware-and-storage.md)。

### 关闭代码分类与重连策略

`botpy.protocol.ReconnectPolicy` 根据 WebSocket 关闭代码确定后续动作。默认退避序列为 `1`、`2`、`5`、`10`、`30`、`60` 秒，最大重试次数为 100 次。

| 关闭代码 | 判定原因 | 动作 |
| --- | --- | --- |
| `4914`、`4915` | Intent 权限不足或未启用 | 致命错误，停止重连 |
| `4004` | Token 鉴权失败 | 清除已拒绝的 Token 并刷新后重连 |
| `4008` | 触发网关频率限制 | 等待 60 秒后重连 |
| `4006`、`4007`、`4009`、`9001`、`9005` | 会话失效、序列号越界或会话超时 | 清理持久化会话后重连 |
| `4900`–`4913` | 网关内部异常 | 清理持久化会话后重连 |
| `1000` | 正常关闭 | 停止重连 |
| 其他代码 | 临时网络或服务中断 | 按退避序列重连，连续 3 次在 5 秒内断开时等待 60 秒 |

说明：

- 收到 Opcode 7（Reconnect）时，客户端会主动断开当前连接并尝试 Resume。
- 收到 Opcode 9（Invalid Session）时，若服务端指示无法恢复，客户端会清理会话并重新 Identify。

### 重连期间的消息发送等待

WebSocket 模式下，当 Gateway 正在建立初始连接或重连恢复时，发送消息的 POST 请求会按 `gateway_ready_policy` 检查分片就绪状态后再发出：

```python
client = botpy.Client(
    intents=intents,
    gateway_send_timeout=30.0,
    gateway_ready_policy="shard",
)
```

说明：

- `gateway_ready_policy` 默认为 `"shard"`（按目标所属分片判定，健康分片不受其他重连分片阻塞），也支持设为 `"any"`（任一分片就绪即允许发送）或 `"all"`（等待全部已注册分片就绪）。
- `gateway_send_timeout` 默认为 `30.0` 秒。设为 `None` 表示持续等待直至就绪或客户端关闭，设为 `0` 表示未就绪时立即失败。
- 首次尝试发送前等待超时会抛出 `TransportError`，此时 `attempts` 为 `0`，表明 HTTP 请求尚未发出。
- 若在网络重试前等待恢复超时，`TransportError.attempts` 保留已实际发起请求的次数。

## Webhook 模式

Webhook 模式下，平台通过 HTTPS POST 将事件推送至你的回调地址，客户端内置 Ed25519 验签、回调地址验证（Opcode 13）与事件确认响应（Opcode 12）。使用 Webhook 验签需要先安装可选依赖组 `qq-botpy-sdk[webhook]`。

### 基本配置

```python
import os

import botpy


class MyClient(botpy.Client):
    async def on_message_context(self, context):
        await self.send_text(context.reply_target, f"收到：{context.message.content}")


client = MyClient(
    intents=botpy.Intents(public_messages=True),
    transport="webhook",
    webhook_host="0.0.0.0",
    webhook_port=8080,
    webhook_path="/callback",
)
client.run(
    appid=os.environ["QQBOT_APP_ID"],
    secret=os.environ["QQBOT_APP_SECRET"],
)
```

说明：

- `Client` 默认使用无第三方框架依赖的 `AsyncioWebhookServer(read_timeout=10.0, max_connections=128)` 监听本地 HTTP 端口，支持 `Transfer-Encoding: chunked` 请求体。请求读取超时会返回 HTTP `408 Request Timeout`，并发连接数达到上限会返回 HTTP `503 Service Unavailable`。
- 生产环境建议在 SDK 前端部署反向代理，由反向代理处理 HTTPS/TLS 加密，并在开放平台后台配置对应的公网 HTTPS 回调 URL。
- `AiohttpWebhookServer` 保留为 `AsyncioWebhookServer` 的兼容别名。

### 验签与重放保护

`WebhookTransport` 默认启用以下安全校验：

- **Ed25519 验签**：基于 `app_secret` 生成的密钥校验 `X-Signature-Ed25519` 与 `X-Signature-Timestamp` 请求标头。
- **时间窗口校验**：默认仅接受签名时间戳与当前时间偏差不超过 `300.0` 秒的请求。
- **请求体大小上限**：默认限制单次请求体不超过 `1 MiB`（`1048576` 字节），超出返回 HTTP `413`。
- **重放检测**：进程内缓存最近 `4096` 个已处理签名，拒绝相同签名的重复投递。

若需要调整时间窗口、缓存规模或自定义服务器适配器，可以直接构造 `WebhookTransport` 并传入 `Client(transport=...)`：

```python
from botpy.protocol import WebhookTransport

transport = WebhookTransport(
    app_id=os.environ["QQBOT_APP_ID"],
    app_secret=os.environ["QQBOT_APP_SECRET"],
    host="127.0.0.1",
    port=8080,
    path="/callback",
    signature_max_age=300.0,
    max_body_size=1024 * 1024,
    replay_cache_size=4096,
)
client = MyClient(intents=intents, transport=transport)
```

### 接入外部 Web 框架

若希望将 Webhook 挂载至 FastAPI、Starlette 或其他现有 HTTP 服务，可以实现 `WebhookServerAdapter` 协议，或直接调用 `await transport.handle_request(WebhookRequest(body=..., headers=...))` 并将返回的 `WebhookResponse(status, body, headers)` 写回框架响应。

底层签名工具函数同样可以从 `botpy.protocol` 单独导入，包括 `verify_webhook_signature()`、`sign_validation_response()`、`ed25519_sign()`，以及位于 `botpy.protocol.transport.webhook_verify` 的密钥派生缓存函数 `derive_ed25519_keypair()`。上述验签与签名函数均支持传入预派生的 `public_key` 或 `private_key`（`WebhookTransport` 在初始化时自动缓存密钥对）。

## 独立使用 `TokenManager` 与 `ApiClient`

无需事件长连接时，可以单独使用协议层的认证与 HTTP 客户端调用开放平台 REST API：

```python
import asyncio
import os

from botpy.protocol import ApiClient, RateLimiter, TokenManager


async def main():
    token_manager = TokenManager(
        app_id=os.environ["QQBOT_APP_ID"],
        secret=os.environ["QQBOT_APP_SECRET"],
    )
    api_client = ApiClient(
        token_manager,
        timeout=10.0,
        rate_limiter=RateLimiter(),
    )
    try:
        me = await api_client.get("/users/@me")
        print(me)
    finally:
        await api_client.close()
        await token_manager.close()


asyncio.run(main())
```

说明：

- `TokenManager`、`ApiClient`、`BotHttp` 与 `Token` 均支持可选参数 `http_client` 传入外部共享的 `httpx.AsyncClient` 实例（外部传入时由调用方负责关闭）。未传入时，`BotHttp` 默认按需创建 1 个共享客户端供 `TokenManager` 与 `ApiClient` 共用，并在 `BotHttp.close()` 统一关闭。
- `TokenManager` 使用单调时钟（`time.monotonic`）跟踪令牌有效期，提供并发安全的 access token 缓存与单次刷新合并，支持提前 60 秒自动刷新，以及通过 `start_background_refresh()` 启动后台定时刷新。
- `ApiClient` 自动附加 `Authorization: QQBot <token>` 与 `X-Union-Appid` 请求标头，在遇到 HTTP `401` 或任意状态下的 `err_code == 40011027` 时执行 1 次强制刷新令牌后重发。
- `ApiClient` 默认仅对 `GET`、`HEAD`、`OPTIONS`、`PUT`、`DELETE` 等幂等方法自动重试 `429` 与 `5xx`，同时遵循平台 `err_code`（对 `50000000`–`59999999` 服务端内部错误执行带抖动退避，跳过 `4xxxx` 业务错误代码）。`POST` 与 `PATCH` 仅在明确传入 `retry_unsafe=True` 时才会重试状态码错误，避免非幂等操作重复执行。
- `ApiClient` 支持 `retry_jitter` 与 `jitter_random` 参数（独立构造默认 `0.0`，通过 `Client` 或 `BotHttp` 创建时默认启用 `DEFAULT_RETRY_JITTER = 0.2`），并在缺少 `X-Tps-trace-Id` 响应标头时自动从响应体读取 `trace_id`。
- 当认证请求传入完整绝对 URL 时，`ApiClient` 校验目标协议、主机名与端口必须与 `base_url` 一致，防止认证密钥外泄至第三方主机。

## 相关

- [快速开始与客户端配置](getting-started.md)
- [请求频率限制与排队](rate-limits.md)
- [错误处理与日志配置](error-handling.md)
- [中间件与持久化存储](middleware-and-storage.md)
