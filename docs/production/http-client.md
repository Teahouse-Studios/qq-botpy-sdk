# 独立 HTTP 客户端

本文介绍如何在脱离 `Client` 与事件长连接的场景下，单独使用 `TokenManager` 与 `ApiClient` 调用 QQ 开放平台 REST API。

## 最小可运行示例

在定时脚本、管理后台或单次任务中，可以直接组合 `TokenManager` 与 `ApiClient` 发起接口请求：

```python
import asyncio
import os

from botpy.protocol import ApiClient, TokenManager


async def main():
    token_manager = TokenManager(
        app_id=os.environ["QQBOT_APP_ID"],
        secret=os.environ["QQBOT_APP_SECRET"],
    )
    api_client = ApiClient(token_manager)
    try:
        me = await api_client.get("/users/@me")
        print(me)
    finally:
        await api_client.close()
        await token_manager.close()


asyncio.run(main())
```

说明：

- `ApiClient` 提供 `get()`、`post()`、`put()`、`patch()`、`delete()` 与通用 `request()` 异步方法。
- 请求时会自动获取访问令牌，并附加 `Authorization: QQBot <token>` 与 `X-Union-Appid` 请求标头。
- 使用结束后必须调用 `await api_client.close()` 与 `await token_manager.close()` 释放底层连接。

## 共享 `httpx.AsyncClient` 连接池

默认情况下，`TokenManager` 与 `ApiClient` 各自维护独立的 `httpx.AsyncClient`。在常驻服务或高频调用场景中，建议通过 `http_client` 参数注入 1 个共享的 `httpx.AsyncClient` 连接池：

```python
import asyncio
import os

import httpx
from botpy.protocol import ApiClient, RateLimiter, TokenManager


async def main():
    limits = httpx.Limits(max_connections=100, max_keepalive_connections=20)
    async with httpx.AsyncClient(limits=limits) as shared_http:
        token_manager = TokenManager(
            app_id=os.environ["QQBOT_APP_ID"],
            secret=os.environ["QQBOT_APP_SECRET"],
            http_client=shared_http,
        )
        api_client = ApiClient(
            token_manager,
            http_client=shared_http,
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

- `TokenManager`、`ApiClient`、`BotHttp` 与 `Token` 均支持通过 `http_client` 传入外部共享的 `httpx.AsyncClient` 实例。
- 外部传入共享客户端时，关闭 `ApiClient` 或 `TokenManager` 会保持该共享客户端打开，由调用方统一负责关闭。
- 使用 `BotHttp` 且未传入外部 `http_client` 时，`BotHttp` 会按需创建 `1` 个内部共享的 `httpx.AsyncClient` 供 `TokenManager` 与 `ApiClient` 共用，并在 `BotHttp.close()` 中统一关闭。
- `ApiClient` 与 `TokenManager` 均保留了 `session` 兼容参数。同时传入不同的 `session` 与 `http_client` 实例会立即抛出 `ValueError`。

## 访问令牌缓存与安全校验

`TokenManager` 与 `ApiClient` 内置以下认证管理与安全约束：

- **并发安全缓存**：`TokenManager` 使用单调时钟（`time.monotonic`）跟踪令牌有效期，并通过异步锁将并发刷新请求合并为 `1` 次。默认在过期前 `refresh_margin=60` 秒自动刷新。
- **后台预刷新**：常驻进程可调用 `token_manager.start_background_refresh()` 启动后台刷新任务，并在退出时通过 `await token_manager.close()` 或 `await token_manager.stop_background_refresh()` 停止。
- **单次失效重发**：`ApiClient` 在遇到 HTTP `401` 或任意 HTTP 状态码下响应体 `err_code == 40011027` 时，自动强制刷新令牌并重发 `1` 次。
- **同源校验**：当 `auth=True` 的请求传入完整绝对 URL 时，`ApiClient` 会校验目标协议、主机名与端口是否与 `base_url` 一致，防止认证密钥外泄至第三方主机。请求预签名存储地址时请传入 `auth=False`。

## 超时、代理与重试抖动参数

以下示例配置超时、代理、随机抖动退避与自定义证书校验：

```python
import ssl

from botpy.protocol import ApiClient, DEFAULT_RETRY_JITTER, RateLimiter, TokenManager

ssl_context = ssl.create_default_context(cafile="/path/to/ca.pem")
proxy = "http://user:password@127.0.0.1:3128"

token_manager = TokenManager(
    app_id=app_id,
    secret=app_secret,
    timeout=20.0,
    refresh_margin=60.0,
    max_retries=2,
    proxy=proxy,
    ssl=ssl_context,
)

api_client = ApiClient(
    token_manager,
    timeout=10.0,
    max_retries=2,
    retry_base_delay=0.5,
    retry_jitter=DEFAULT_RETRY_JITTER,
    proxy=proxy,
    ssl=ssl_context,
    rate_limiter=RateLimiter(),
)
```

`ApiClient` 常用构造参数如下：

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `base_url` | `"https://api.bot.qq.com"` | REST API 基础地址，不得包含用户信息 |
| `timeout` | `5` | 单次 HTTP 请求默认超时时间（秒），也支持在单次 `request(..., timeout=...)` 中覆盖 |
| `max_retries` | `2` | 可重试错误的最大重试次数 |
| `retry_base_delay` | `0.5` | 指数退避基础间隔（秒），第 `attempt` 次重试等待 `retry_base_delay * (2 ** attempt)` |
| `retry_jitter` | `0.0` | 随机抖动比例，取值范围为 `0` 到 `1`。独立构造默认为 `0.0`，通过 `Client` 或 `BotHttp` 创建时默认启用 `DEFAULT_RETRY_JITTER`（`0.2`） |
| `jitter_random` | `random.random` | 生成 `0` 到 `1` 之间随机数的函数，便于单元测试固定抖动结果 |
| `proxy` | `None` | 代理配置，支持 `http`、`https`、`socks5`、`socks5h` URL 字符串、`httpx.Proxy` 或 `httpx.URL` |
| `ssl` | `None` | 传给 `httpx.AsyncClient` 的 `ssl.SSLContext` 或布尔值，为 `None` 时默认启用证书校验 |
| `rate_limiter` | `None` | 可选 `RateLimiter` 实例，独立使用时按需传入 |
| `user_agent` | `"qq-botpy"` | 请求使用的 `User-Agent` 标头，不得包含控制字符 |

说明：

- 使用 `socks5` 或 `socks5h` 代理需要先安装 `httpx[socks]`（提供 `socksio` 依赖）。代理地址包含密码时，调试日志会自动脱敏为 `user:***@host:port`。
- 若传入了外部 `http_client`，代理与 TLS 证书应直接配置在外部 `httpx.AsyncClient` 实例上。
- `ApiClient` 默认仅对 `GET`、`HEAD`、`OPTIONS`、`PUT`、`DELETE` 幂等方法自动重试 HTTP `429`、`50000000`–`59999999` 服务端内部错误与网络异常。`POST` 与 `PATCH` 仅在明确传入 `retry_unsafe=True` 时重试状态码错误，在请求确定未发出或传入 `retry_ambiguous=True` 时重试网络异常。
- 响应缺少 `X-Tps-trace-Id` 标头时，`ApiClient` 会自动从 JSON 响应体中回退读取 `trace_id`。

## 下一步

- [频率限制与排队](rate-limits.md)
- [异常处理与重试策略](error-handling.md)
- [客户端配置](../getting-started/configuration.md)
