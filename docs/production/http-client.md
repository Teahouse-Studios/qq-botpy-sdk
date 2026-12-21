# 独立 HTTP 客户端

在定时脚本、管理后台或单次任务中脱离 `Client` 调用 QQ 开放平台 REST API 时，可组合 `TokenManager` 与 `ApiClient` 发起请求。

## 最小示例

以下示例创建 `TokenManager` 与 `ApiClient` 并查询当前机器人信息：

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

基本用法要点如下：

- **请求方法**：`ApiClient` 提供 `get()`、`post()`、`put()`、`patch()`、`delete()` 与通用 `request()` 异步方法，自动获取访问令牌并附加 `Authorization: QQBot <token>` 与 `X-Union-Appid` 请求标头。 <DocHint label="追踪标识" kind="detail" text="响应缺少 `X-Tps-trace-Id` 标头时，`ApiClient` 会自动从 JSON 响应体回退读取 `trace_id`。" />
- **释放连接**：使用结束后必须调用 `await api_client.close()` 与 `await token_manager.close()` 释放底层连接。

## 复用连接池

默认情况下，`TokenManager` 与 `ApiClient` 各自维护独立的 `httpx.AsyncClient`。常驻服务或高频调用场景中，建议通过 `http_client` 注入共享连接池。 <DocHint label="关闭权责" kind="rule" text="外部传入共享客户端时，关闭 `ApiClient` 或 `TokenManager` 会保持该共享客户端打开，由调用方统一负责关闭。\n代理与 TLS 证书也应直接配置在外部 `httpx.AsyncClient` 实例上。" /> <DocHint label="内部共享" kind="detail" text="`Token` 与 `BotHttp` 均支持传入 `http_client`。未传入外部实例时，`BotHttp` 会按需创建 1 个内部共享客户端并在 `BotHttp.close()` 中统一关闭。\n保留 `session` 兼容参数，同时传入不同的 `session` 与 `http_client` 实例会立即抛出 `ValueError`。" />

示例：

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

## 令牌缓存

`TokenManager` 与 `ApiClient` 内置以下访问令牌管理与安全校验机制：

- **并发安全缓存**：`TokenManager` 使用单调时钟（`time.monotonic`）跟踪令牌有效期，并通过异步锁将并发刷新请求合并为 1 次，默认在过期前 `refresh_margin=60` 秒自动刷新。
- **后台预刷新**：常驻进程可调用 `token_manager.start_background_refresh()` 启动后台刷新任务，退出时通过 `await token_manager.close()` 或 `await token_manager.stop_background_refresh()` 停止。
- **单次失效重发**：`ApiClient` 遇到 HTTP `401`，或在任意 HTTP 状态码下检测到响应体 `err_code == 40011027` 时，自动强制刷新令牌并重发 1 次。
- **同源校验**：`auth=True` 的请求传入完整绝对 URL 时，`ApiClient` 会校验目标与 `base_url` 同源，防止认证密钥外泄至第三方主机。请求预签名对象存储等外部链接时请传入 `auth=False`。 <DocHint label="校验维度" kind="rule" text="同源校验同时核对目标 URL 的协议、主机名与端口是否与 `base_url` 一致。" />

## 请求参数

以下示例配置请求超时、代理、随机抖动退避与自定义证书校验：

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
| `timeout` | `5` | 单次 HTTP 请求默认超时时间（秒） <DocHint label="单次覆盖" kind="tip" text="支持在单次 `request(..., timeout=...)` 中覆盖默认超时。" /> |
| `max_retries` | `2` | 可重试错误的最大重试次数 <DocHint label="方法限制" kind="rule" text="默认仅对 `GET`、`HEAD`、`OPTIONS`、`PUT`、`DELETE` 等幂等方法自动重试，涵盖 HTTP `429`、`50000000`–`59999999` 与网络异常。\n`POST` 与 `PATCH` 仅在指定 `retry_unsafe=True` 时重试状态码错误，遇到网络异常时仅在请求确定未发送或指定 `retry_ambiguous=True` 时重试。" /> |
| `retry_base_delay` | `0.5` | 指数退避基础间隔（秒），第 `attempt` 次重试等待 `retry_base_delay * (2 ** attempt)` |
| `retry_jitter` | `0.0` | 随机抖动比例，取值范围为 0 到 1 <DocHint label="默认差异" kind="detail" text="独立构造默认为 `0.0`，通过 `Client` 或 `BotHttp` 创建时默认启用 `DEFAULT_RETRY_JITTER`（`0.2`）。\n可传入 `jitter_random`（默认 `random.random`）固定单元测试随机源。" /> |
| `proxy` | `None` | 代理配置，支持 `http`、`https`、`socks5`、`socks5h`、`httpx.Proxy` 或 `httpx.URL` <DocHint label="代理细节" kind="detail" text="使用 `socks5` 或 `socks5h` 代理需要先安装 `httpx[socks]`（提供 `socksio` 依赖）。\n代理地址包含密码时，调试日志会自动脱敏为 `user:***@host:port`。" /> |
| `ssl` | `None` | 传递给 `httpx.AsyncClient` 的 `ssl.SSLContext` 或布尔值，为 `None` 时默认启用证书校验 |
| `rate_limiter` | `None` | 可选 `RateLimiter` 实例，独立使用时按需传入 |
| `user_agent` | `"qq-botpy"` | 请求使用的 `User-Agent` 标头 <DocHint label="字符限制" kind="limit" text="不得包含控制字符。" /> |

## 下一步

- [频率限制](rate-limits.md)
- [错误处理](error-handling.md)
- [客户端配置](../getting-started/configuration.md)
