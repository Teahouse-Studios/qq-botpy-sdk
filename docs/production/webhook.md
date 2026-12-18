# Webhook 部署

本文说明使用 Webhook 模式接收 QQ 开放平台事件回调的依赖安装、最小启动示例、内置服务器防护配置与签名校验工具。

## 安装依赖

Webhook 回调验签依赖 `cryptography` 执行 Ed25519 签名校验，使用前需要先安装 `webhook` 可选依赖组（extra）：

```bash
pip install "qq-botpy-sdk[webhook]"
```

## 最小可运行示例

以下示例通过 `WebhookTransport` 启动本机回调服务并接入 `Client`：

```python
import os

import botpy
from botpy.protocol import WebhookTransport


class MyClient(botpy.Client):
    async def on_message_context(self, context):
        await self.send_text(context.message.reply_target, f"收到：{context.message.content}")


transport = WebhookTransport(
    app_id=os.environ["QQBOT_APP_ID"],
    app_secret=os.environ["QQBOT_APP_SECRET"],
    host="0.0.0.0",
    port=8080,
    path="/callback",
)

client = MyClient(
    intents=botpy.Intents(public_messages=True),
    transport=transport,
)
client.run(
    appid=os.environ["QQBOT_APP_ID"],
    secret=os.environ["QQBOT_APP_SECRET"],
)
```

说明：

- `WebhookTransport` 内置 Ed25519 验签、回调地址验证（Opcode `13`）与事件确认响应（Opcode `12`），`path` 必须以 `/` 开头。
- 无需调整高级参数时，也可以直接使用 `Client` 快捷写法 `Client(intents=intents, transport="webhook", webhook_host="0.0.0.0", webhook_port=8080, webhook_path="/callback")`。该写法在回调服务器启动完成后还会自动触发 `on_ready()`。

## 内置服务器防护与反向代理

`WebhookTransport` 默认使用基于标准库 `asyncio` 的 `AsyncioWebhookServer` 监听本机 HTTP 端口。你可以通过构造 `AsyncioWebhookServer` 调整连接读超时与最大并发连接数。

以下示例配置超时、连接上限与反向代理监听地址：

```python
import os

import botpy
from botpy.protocol import AsyncioWebhookServer, WebhookTransport

server = AsyncioWebhookServer(
    max_body_size=1024 * 1024,
    read_timeout=10.0,
    max_connections=128,
)

transport = WebhookTransport(
    app_id=os.environ["QQBOT_APP_ID"],
    app_secret=os.environ["QQBOT_APP_SECRET"],
    host="127.0.0.1",
    port=8080,
    path="/callback",
    server=server,
)
```

说明：

- `read_timeout`（默认 `10.0` 秒）限制单条连接读取请求标头与请求体的总时长，超时后返回 HTTP `408 Request Timeout`。
- `max_connections`（默认 `128`，传入 `None` 表示不限制）限制同时处理的并发连接数，达到上限后返回 HTTP `503 Service Unavailable`。
- `max_body_size`（默认 `1048576` 字节，即 `1 MiB`）同时约束请求标头与请求体大小，超出后返回 HTTP `413`。
- `AsyncioWebhookServer` 支持 `Transfer-Encoding: chunked` 分块传输请求体。`AiohttpWebhookServer` 保留为 `AsyncioWebhookServer` 的兼容别名。
- 使用 `Client(transport="webhook", ...)` 快捷写法时，也可以通过 `webhook_server=server` 传入自定义服务器实例。

生产环境部署反向代理时的建议配置：

- 将 SDK 绑定至本机回环地址（例如 `127.0.0.1:8080`），避免回调端口直接暴露至公网。
- 由 Nginx、Caddy 或反向代理网关处理 HTTPS/TLS 加密，并将公网回调路径原样转发至本机 HTTP 端口。
- 反向代理必须原样转发完整原始请求体字节与 `X-Signature-Ed25519`、`X-Signature-Timestamp` 请求标头，保持 JSON 请求体字节不变。
- 在 QQ 开放平台后台配置对应的公网 HTTPS 回调 URL，触发平台 URL 验证后即可生效。

## 安全校验与接入外部 Web 框架

`WebhookTransport` 默认启用以下 4 项请求校验：

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| Ed25519 验签 | 始终启用 | 校验 `X-Signature-Ed25519` 与 `X-Signature-Timestamp` 请求标头，失败返回 HTTP `401` |
| `signature_max_age` | `300.0` 秒 | 仅接受签名时间戳与当前时间偏差不超过该值的请求，传入 `None` 可停用时间窗口检查 |
| `max_body_size` | `1048576` 字节 | 单次请求体大小上限，超出返回 HTTP `413` |
| `replay_cache_size` | `4096` | 进程内缓存最近已处理的签名数量，拒绝重复签名投递并返回 HTTP `401` |

若你需要将回调端点挂载至 FastAPI、Starlette 或其他既有 HTTP 服务，可以采用以下 2 种方式之一：

- 实现 `botpy.protocol.WebhookServerAdapter` 协议的 `listen(host, port, path, handler)` 与 `close()` 方法，并通过 `server=` 传入 `WebhookTransport`。
- 直接在框架路由中构造 `WebhookRequest(body=..., headers=...)` 并调用 `await transport.handle_request(request)`，再将返回的 `WebhookResponse(status, body, headers)` 写回框架响应。

## 签名校验函数与预生成密钥

脱离 `WebhookTransport` 自行处理回调请求时，可以单独调用底层签名与验签函数。高并发场景下，建议先通过 `derive_ed25519_keypair()` 预生成并复用密钥对，减少重复计算开销。

以下示例演示预生成密钥对并校验请求与签发验证响应：

```python
from botpy.protocol import sign_validation_response, verify_webhook_signature
from botpy.protocol.transport.webhook_verify import derive_ed25519_keypair

private_key, public_key = derive_ed25519_keypair(app_secret)

is_valid = verify_webhook_signature(
    body=raw_body,
    timestamp=headers["X-Signature-Timestamp"],
    signature=headers["X-Signature-Ed25519"],
    bot_secret=app_secret,
    public_key=public_key,
)

validation_payload = sign_validation_response(
    plain_token=plain_token,
    event_ts=event_ts,
    bot_secret=app_secret,
    private_key=private_key,
)
```

说明：

- `derive_ed25519_keypair(bot_secret)` 位于 `botpy.protocol.transport.webhook_verify`，内置 `lru_cache(maxsize=64)`，返回由 `Ed25519PrivateKey` 与 `Ed25519PublicKey` 组成的二元组。
- `verify_webhook_signature()`、`sign_validation_response()` 与 `ed25519_sign()` 均可从 `botpy.protocol` 导入，并支持传入可选关键字参数 `public_key` 或 `private_key`。
- `WebhookTransport` 在初始化阶段会自动调用 `derive_ed25519_keypair()` 缓存密钥对，常规部署无需手动调用。

## 下一步

- [WebSocket 网关与重连](gateway.md)
- [客户端配置](../getting-started/configuration.md)
- [接收事件与模型](../messaging/receiving-events.md)
