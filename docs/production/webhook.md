# Webhook 部署

本文说明如何通过内置的 `WebhookTransport` 部署 QQ 开放平台 HTTP 事件回调服务。

## 快速接入

Webhook 回调验签依赖 `cryptography` 校验 Ed25519 签名，使用前请先安装 `webhook` 可选依赖组（extra）：

```bash
pip install "qq-botpy-sdk[webhook]"
```

常规场景可直接使用 `Client(transport="webhook", ...)` 启动本机回调服务：

```python
import os

import botpy


class MyClient(botpy.Client):
    async def on_message_context(self, context):
        await self.send_text(context.message.reply_target, f"收到：{context.message.content}")


client = MyClient(
    intents=botpy.Intents(public_messages=True),
    transport="webhook",
    webhook_host="127.0.0.1",
    webhook_port=8080,
    webhook_path="/callback",
)
client.run(
    appid=os.environ["QQBOT_APP_ID"],
    secret=os.environ["QQBOT_APP_SECRET"],
)
```

`WebhookTransport` 内置 Ed25519 验签、回调地址验证（Opcode `13`）与事件确认响应（Opcode `12`），且回调路径必须以 `/` 开头。 <DocHint label="快捷写法" kind="detail" text="使用 `transport='webhook'` 快捷写法时，回调服务器启动完成后会自动触发 `on_ready()`。\n需要替换内置服务器实例时，可额外传入 `webhook_server=server`。" />

## 服务器配置

需要调整读取超时、并发上限或单独构造传输层时，可组合 `AsyncioWebhookServer` 与 `WebhookTransport`：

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

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    transport=transport,
)
```

内置 `AsyncioWebhookServer` 基于标准库 `asyncio`，支持 `Transfer-Encoding: chunked` 分块传输请求体。 <DocHint label="默认上限" kind="detail" text="`read_timeout` 默认为 `10.0` 秒，限制单条连接读取请求标头与请求体的总时长，超时后返回 HTTP `408 Request Timeout`。\n`max_connections` 默认为 `128`，传入 `None` 表示不限制并发连接数，达到上限后返回 HTTP `503 Service Unavailable`。" /> <DocHint label="兼容别名" kind="detail" text="`AiohttpWebhookServer` 保留为 `AsyncioWebhookServer` 的兼容别名。" />

<NoticeBox type="warning">

生产环境建议将 SDK 绑定至本机回环地址（例如 `127.0.0.1:8080`），由 Nginx、Caddy 等反向代理处理 HTTPS/TLS 加密，避免回调端口直接暴露至公网。

反向代理必须原样转发原始请求体字节，以及 `X-Signature-Ed25519` 与 `X-Signature-Timestamp` 请求标头。

</NoticeBox>

在 QQ 开放平台后台配置对应的公网 HTTPS 回调 URL 并通过平台验证后即可生效。

## 签名校验

`WebhookTransport` 默认启用以下 4 项请求校验：

| 检查项 | 默认值 | 说明 |
| --- | --- | --- |
| Ed25519 验签 | 始终启用 | 校验 `X-Signature-Ed25519` 与 `X-Signature-Timestamp` 请求标头，失败返回 HTTP `401` |
| `signature_max_age` | `300.0` 秒 | 仅接受签名时间戳与当前时间偏差不超过该值的请求 <DocHint label="停用检查" kind="detail" text="传入 `None` 可停用时间窗口检查。" /> |
| `max_body_size` | `1048576` 字节 | 单次请求大小上限（1 MiB），超出返回 HTTP `413` <DocHint label="覆盖范围" kind="detail" text="同时限制请求标头与请求体大小。" /> |
| `replay_cache_size` | `4096` | 进程内缓存最近已处理的签名数量，拒绝重复签名投递并返回 HTTP `401` |

### 独立验签

脱离 `WebhookTransport` 自行处理回调请求时，可直接调用 `botpy.protocol` 导出的底层签名函数。 <DocHint label="密钥复用" kind="tip" text="高并发场景建议通过 `botpy.protocol.transport.webhook_verify.derive_ed25519_keypair()` 预生成并复用密钥对（内置 `lru_cache(maxsize=64)`，返回由 `Ed25519PrivateKey` 与 `Ed25519PublicKey` 组成的二元组）。\n`WebhookTransport` 初始化阶段会自动缓存密钥对，常规部署无需手动调用。" />

以下示例先生成密钥对，再校验请求并构造验证响应：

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

`verify_webhook_signature()`、`sign_validation_response()` 与 `ed25519_sign()` 均支持传入可选关键字参数 `public_key` 或 `private_key`。

## 接入外部框架

将回调端点挂载至 FastAPI、Starlette 或其他既有 HTTP 服务时，可采用以下 2 种方式：

- 实现 `botpy.protocol.WebhookServerAdapter` 协议的 `listen(host, port, path, handler)` 与 `close()` 方法，再通过 `server=` 传入 `WebhookTransport`。
- 在框架路由中构造 `WebhookRequest(body=..., headers=...)` 并调用 `await transport.handle_request(request)`，再将返回的 `WebhookResponse(status, body, headers)` 写回框架响应。

## 下一步

- [WebSocket 网关](gateway.md)
- [客户端配置](../getting-started/configuration.md)
- [接收消息](../messaging/receiving-events.md)
