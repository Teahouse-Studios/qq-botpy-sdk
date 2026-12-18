# 迁移指南

本文整理了从上游 `tencent-connect/botpy` 或早期版本升级至当前 `qq-botpy-sdk` 时需要核对的安装依赖、行为变化与兼容弃用对照。

## 安装与初始化变更

- **包名与运行环境**：PyPI 包名为 `qq-botpy-sdk`，Python 导入包名保持为 `botpy`，运行环境要求 Python 3.10 及以上版本。从上游迁移前请先卸载 `qq-botpy`。
- **核心与可选依赖**：核心安装仅包含 `httpx` 与 `httpx-ws`。需要 Webhook Ed25519 签名验证、YAML 配置文件读取或定时任务扩展时，请按需安装 `qq-botpy-sdk[webhook]`、`qq-botpy-sdk[yaml]`、`qq-botpy-sdk[scheduler]` 或 `qq-botpy-sdk[all]`。
- **按需导入命名空间**：`botpy`、`botpy.protocol` 与 `botpy.protocol.transport` 通过模块级 `__getattr__` 按需加载公开符号，顶层命名空间仅导出明确声明的公开类、函数与常量。
- **零副作用日志初始化**：导入 `botpy` 或 `botpy.logging` 仅向 `botpy` 根日志记录器添加 `logging.NullHandler`，`Client` 与 `configure_logging()` 默认设置 `ext_handlers=False`。需要输出轮转文件 `botpy.log` 时请明确传入 `ext_handlers=True`，参见[日志配置](docs/production/logging.md)。
- **事件循环与分组配置**：`Client.__init__` 延迟至调用 `start()` 或 `run()` 时获取事件循环，并提供 `TransportConfig`、`MediaConfig`、`PolicyConfig`、`SessionConfig` 与 `LoggingConfig` 5 个分组配置数据类，参见[客户端配置](docs/getting-started/configuration.md)。
- **API 域名统一**：开放平台 REST API 默认基础地址固定为 `https://api.bot.qq.com`。`is_sandbox` 仅作为兼容参数保留，自定义域名请使用 `base_url` 与 `token_base_url`。

## 弃用项与替代接口对照

| 旧用法或已下线项 | 当前推荐写法 | 说明 |
| --- | --- | --- |
| `on_group_msg_receive` / `on_group_msg_reject` | `on_group_bot_recv_scope_change` | 平台已下线 `GROUP_MSG_RECEIVE` 与 `GROUP_MSG_REJECT` 并合并至 `GROUP_BOT_RECV_SCOPE_CHANGE`，旧回调保留兼容并发出 `DeprecationWarning` |
| `on_message_group_member_add` / `on_message_group_member_remove` | `on_group_member_add` / `on_group_member_remove` | 群成员进出标准回调名称，未定义新回调时兼容回退至旧名称 |
| `create_announce` / `create_recommend_announce` / `delete_announce` | 停止依赖频道公告接口 | 平台已标注频道公告接口下线，SDK 保留方法并发出 `DeprecationWarning` |
| `botpy.ext.cog_apscheduler.scheduler` | `create_scheduler()` + `scheduler.start()` | 模块导入时调度器保持未启动状态，直接访问 `scheduler` 会按需创建并发出 `DeprecationWarning` |
| `botpy.ext.command_util.Commands` | `SlashCommandRouter` / `slash_command()` | 旧版命令装饰器会发出 `DeprecationWarning`，建议迁移至统一中间件命令路由 |
| `AuthenticationFailedError` / `ForbiddenError` | `AuthenticationError` | HTTP `401` 与 `403` 兼容异常名称，继续作为 `AuthenticationError` 子类保留 |
| `SequenceNumberError` | `RateLimitError` | HTTP `429` 兼容异常名称，继续作为 `RateLimitError` 子类保留 |
| `FileType` / `GroupMessageType` | `MediaFileType` / `MessageType` | 统一枚举定义于 `botpy.types.message` 与 `botpy.protocol`，旧名称保留别名兼容 |
| `AiohttpWebhookServer` | `AsyncioWebhookServer` | 兼容别名，底层均使用基于 `asyncio` 的轻量 HTTP 服务器 |
| `FileSessionStore` / `FileKVStore` | `JsonFileSessionStore` / `JsonFileKVStore` | 兼容别名，分别用于会话与通用键值 JSON 文件持久化 |
| 逐事件编写 `on_at_message_create` 等经典消息回调 | `on_message` / `on_message_context` + 中间件 | 全部经典回调保持兼容，新代码建议使用统一消息回调与 `botpy.middleware` |

## 连接与传输变更

- **默认启用 TLS 证书校验**：使用私有证书颁发机构（CA）时，请通过 `Client(ssl=ssl.create_default_context(cafile=...))` 明确配置。
- **统一代理配置**：`Client(proxy=...)` 同时作用于 REST API、访问令牌请求与 Gateway WebSocket。无效代理配置会在构造阶段立即抛出 `ValueError`。
- **共享 HTTP 连接池**：`BotHttp`、`ApiClient`、`TokenManager` 与 `Token` 支持传入可选 `http_client`（`httpx.AsyncClient` 实例，外部传入时由调用方关闭）。未传入时由 `BotHttp` 创建 1 个共享连接池并在 `close()` 时统一关闭。
- **分片级就绪检查与会话恢复**：Gateway 封装为 `GatewayTransport`、`GatewayShardPool` 与 `GatewayWebSocket`，默认按目标分片等待就绪（`gateway_ready_policy="shard"`，`gateway_send_timeout=30.0` 秒，首次尝试前超时抛出 `attempts=0` 的 `TransportError`）。需要全部分片就绪时请传入 `gateway_ready_policy="all"`，参见 [Gateway 网关与重连](docs/production/gateway.md)。
- **心跳确认与关闭代码恢复**：Gateway 要求心跳收到 Opcode 11 确认，超时 1 个周期会主动断开并恢复。`4914`、`4915` 等致命关闭代码会由 `ReconnectPolicy` 立即停止重连。
- **Webhook 服务保护**：内置 `AsyncioWebhookServer` 默认启用 `read_timeout=10.0`（超时返回 HTTP `408`）与 `max_connections=128`（超限返回 HTTP `503`），并支持分块传输编码，参见 [Webhook 部署](docs/production/webhook.md)。
- **资源统一回收**：退出 `async with client:` 或调用 `await client.close()` 时，会统一停止事件传输、取消事件回调任务与活跃流式会话、关闭会话存储、停止配置同步与素材清理任务并关闭共享连接池。

## 异常、重试与频率限制变更

- **结构化 HTTP 异常映射**：HTTP `400` 与 `422` 映射为 `BadRequestError(ApiError)`，HTTP `401`、`403` 与 `err_code == 40011027` 映射为 `AuthenticationError`，`ServerError` 仅用于 `5xx` 响应。`ApiError` 优先提取 `err_code` 与 `X-Tps-trace-Id`，提供 `is_server_error`、`is_token_expired`、`is_retryable`、`is_relation_invalid` 与 `is_daily_proactive_limit` 只读属性，参见[异常处理与重试](docs/production/error-handling.md)。
- **HTTP 层重试规则**：`ApiClient` 遇到 HTTP `401` 或 `40011027` 时刷新令牌并重试 1 次，对 `50000000` 至 `59999999` 内部错误执行带抖动退避重试，`POST` 与 `PATCH` 仅在传入 `retry_unsafe=True` 时重试状态码错误。
- **单次请求与策略分层**：直接调用 `BotAPI.post_group_message()`、`post_c2c_message()` 或 `post_c2c_typing()` 仅发起单次请求，被动回复重试与幂等重发由 `MessageSendPolicy` 承担。
- **默认启用出站频率限制**：`Client` 与 `BotHttp` 默认启用 `RateLimiter` 队列化令牌桶与 HTTP `429` 退避，停用需传入 `rate_limit=False`。
- **认证档位配置**：主动消息配额默认按已认证档位（`"certified"`）计算。未通过企业或个人认证的机器人必须配置 `rate_limit={"certification": "unverified"}`，参见[频率限制与排队](docs/production/rate-limits.md)。
- **优先级与并发顺序**：被动回复默认使用 `RequestPriority.INTERACTIVE`，主动消息使用 `RequestPriority.BULK`，每连续放行 `4` 个高或常规优先级请求后放行 `1` 个低优先级请求（`low_priority_interval`）。启用 `max_concurrency` 时先获取令牌再占用并发槽位。

## 消息、流式与撤回变更

- **经典消息 `.reply()` 委托统一管线**：绑定客户端的 `Message`、`DirectMessage`、`GroupMessage` 与 `C2CMessage` 调用 `.reply()` 时，委托至 `Client.send()` 并复用 `ReplyLimiter`、`MessageSendPolicy`、`msg_seq` 递增与 `on_message_sent` 回调。
- **长文本切分与 Markdown 开关**：`Client.send_text()` 超过 `5000` 个字符自动切分，单段返回单个响应，多段返回响应列表。仅在机器人具备原生 Markdown 权限时启用 `Client(markdown_support=True)`。
- **被动回复上限**：单聊（C2C）与群聊被动回复有效期均为 `60` 分钟，单聊每条 `msg_id` 默认最多回复 `4` 次，群聊默认 `5` 次（开发者为群主或管理员时可配置 `ReplyLimiter(group_limit=50)`）。
- **跨场景共享与回退**：群消息 `msg_id` 在群聊与单聊回复之间共用群聊上限，超限或过期后自动转为主动消息发送，参见[发送消息](docs/messaging/sending-messages.md)。
- **发送失败自动处置**：`Client.send()` 通过 `MessageSendPolicy` 自动处理被动上下文失效回退、`40054005` 更换 `msg_seq` 重发与可重试错误退避（总时长上限 `60` 秒，超时抛出 `MessageSendTimeoutError`）。主动消息结果未知时默认抛出异常，需要重发时可配置 `MessageSendPolicy(replay_ambiguous_proactive=True)`。
- **单聊自动建议与流式状态**：单聊文本与 Markdown 消息支持 `suggest_prompt`（`1` 至 `3` 条，每条不超过 `20` 个字符）。流式消息提供 `StreamInputState`（`1`、`10`、`11`、`20`）、`StreamSession.start_suggest()`、`complete(suggest_prompt=...)` 与 `is_wakeup`，参见[单聊流式回复](docs/messaging/streaming.md)。
- **撤回异常子类**：`recall_message()`、`recall_group_message()` 与 `recall_c2c_message()` 针对 `40062003`、`40064004`、`40064009`、`40064010` 与 `50065001` 分别抛出 `MessageRecallError` 子类（均为 `ApiError` 子类，携带 `original_error` 与 `reason` 属性）。按子类捕获时，请将子类 `except` 分支写在 `except ApiError` 之前。
- **频道接口参数修正**：`create_channel()` 保留值为 `0` 的数值参数，`patch_guild_message()` 默认参数为 `keyboard=None`，`get_schedules()` 通过查询参数 `params` 传递 `since`。

## 媒体、存储与工具变更

- **富媒体分片与上传缓存**：`data` 与 `local_path` 达到 `5 MiB` 自动使用分片上传，传入 `force_chunked=True` 可强制分片，`upload_media_url()` 始终分片并返回 `MediaUrlResult(upload, raw_url, ttl)`。`UploadCache` 使用 `time.monotonic`，默认容量 `500` 项并在 `ttl` 结束前 `60` 秒失效，参见[发送富媒体](docs/media/rich-media.md)。
- **Markdown 素材图片协议**：通过 `upload_media_image()`、`send_markdown_image()`、`list_media_images()`、`delete_media_image()` 与 `sync_media_images()` 使用 `/v2/media-images` 接口。直接调用 `MediaImageRegistry.record_upload()` 时必须使用 `await`，参见[素材图片管理](docs/media/media-images.md)。
- **有界内存与异步持久化**：`MemoryKVStore` 与 `JsonFileKVStore` 默认 `max_size=10_000`，`MemoryHistoryStore` 默认 `max_groups=10_000`，入站 `rate_limiter` 默认 `max_keys=10_000`。`JsonFileKVStore` 与 `JsonFileSessionStore` 均通过后台异步节流写入磁盘。`HistoryEntry` 与 `RefEntry` 定义于 `botpy.storage` 并在 `botpy.middleware` 同步导出，参见[键值存储](docs/storage/kv-store.md)与[存储适配器](docs/storage/adapters.md)。
- **音频转码超时保护**：`ffmpeg_to_pcm()` 默认设置 `timeout=60.0`，超时或任务取消时自动终止并回收子进程，参见[语音转码](docs/media/audio.md)。

## 相关

- [文档索引](docs/README.md)
- [客户端配置](docs/getting-started/configuration.md)
- [经典事件回调速查](docs/reference/event-callbacks.md)
