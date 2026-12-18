# 迁移指南

本文说明从上游 `tencent-connect/botpy` 或早期版本迁移至当前 `qq-botpy-sdk` 时需要核对的环境依赖、协议行为、接口约束与兼容弃用项。

## 安装包、依赖与初始化

- **包名与导入名**：PyPI 包名为 `qq-botpy-sdk`，Python 导入包名保持 `botpy`。请卸载旧包 `qq-botpy` 后安装 `qq-botpy-sdk`。
- **核心与可选依赖**：要求 Python 3.10 及以上版本。核心安装仅包含 `httpx` 与 `httpx-ws`。使用 Webhook Ed25519 验签、YAML 配置读取或 APScheduler 定时任务扩展时，请按需安装对应可选依赖组（extra）：`qq-botpy-sdk[webhook]`、`qq-botpy-sdk[yaml]`、`qq-botpy-sdk[scheduler]` 或 `qq-botpy-sdk[all]`。
- **按需导入命名空间**：`botpy`、`botpy.protocol` 与 `botpy.protocol.transport` 通过模块级 `__getattr__` 按需加载公开符号，导入纯 Python 子模块不会触发网络或加密依赖加载。顶层命名空间仅导出明确声明的公开类、函数与常量，请直接从标准库或目标子模块导入非公开符号。
- **零副作用日志初始化**：导入 `botpy` 或 `botpy.logging` 仅向 `botpy` 根日志记录器挂载 `logging.NullHandler`，跳过全局 `basicConfig`、命令行参数检测与文件创建。`Client` 与 `configure_logging()` 默认设置 `ext_handlers=False`，默认停用 `botpy.log` 文件输出。需要启用默认轮转文件日志时，请明确传入 `ext_handlers=True` 或自定义日志配置。
- **事件循环按需获取**：`Client.__init__` 延迟至调用 `start()` 或 `run()` 时获取事件循环，保持调用方既有事件循环状态。提供 `TransportConfig`、`MediaConfig`、`PolicyConfig`、`SessionConfig` 与 `LoggingConfig` 5 个分组配置数据类，并保留既有关键字参数兼容。
- **API 域名统一**：开放平台 REST API 默认地址固定为 `https://api.bot.qq.com`。`is_sandbox` 仅作为兼容参数保留，自定义域名请使用 `Client(base_url=...)` 与 `token_base_url`。

## 连接、传输与共享连接池

- **默认启用 TLS 证书校验**：客户端默认校验证书。使用私有 CA 证书时，请通过 `Client(ssl=ssl.create_default_context(cafile=...))` 明确配置。`httpx` 不支持旧客户端特有的指纹校验对象。
- **统一代理配置**：通过 `Client(proxy=...)` 同时为 REST API、access token 与 Gateway WebSocket 配置 HTTP 或 SOCKS5 代理。无效代理配置会在构造 `Client` 时立即抛出 `ValueError`。
- **共享 HTTP 连接池**：`BotHttp`、`ApiClient`、`TokenManager` 与 `Token` 支持可选参数 `http_client` 传入外部共享的 `httpx.AsyncClient` 实例（外部传入时由调用方负责关闭）。未传入时，`BotHttp` 会按需创建 1 个共享 `httpx.AsyncClient` 供 `TokenManager` 与 `ApiClient` 共用，并在 `close()` 时统一关闭。
- **统一传输与分片级就绪检查**：WebSocket 网关封装为 `GatewayTransport(EventTransport)`、`GatewayShardPool` 与 `GatewayWebSocket`，`botpy.types.session.Session` 与 `ShardConfig` 为强类型数据类并保留字典下标访问兼容。重连期间消息发送等待默认按分片粒度判定（`gateway_ready_policy="shard"`），目标所属健康分片可直接发送，需要全部分片就绪时请传入 `gateway_ready_policy="all"`（默认等待上限 `gateway_send_timeout=30.0` 秒，首次尝试前超时抛出 `attempts=0` 的 `TransportError`）。
- **心跳与关闭代码恢复**：Gateway 要求心跳收到 Opcode 11 ACK，超时 1 个周期会主动断开并恢复。关闭代码由 `ReconnectPolicy` 分类处理，权限不足（`4914`、`4915`）等致命错误会立即停止重连。
- **Webhook 服务器防护**：内置 `AsyncioWebhookServer` 默认启用 `read_timeout=10.0`（超时返回 HTTP `408`）、`max_connections=128`（超限返回 HTTP `503`）与 `Transfer-Encoding: chunked` 支持，`AiohttpWebhookServer` 作为兼容别名保留。
- **资源关闭与任务回收**：调用 `await client.close()` 或退出 `async with client:` 上下文时，客户端会统一停止事件传输、取消并回收待完成事件回调任务、取消活跃流式会话、关闭会话存储、停止配置同步与素材清理后台任务并关闭共享 HTTP 连接池。

## HTTP 异常、重试与频率限制

- **结构化异常与 HTTP 状态映射**：核心异常继承自 `BotPyError` / `ApiError`，`botpy.errors` 同步导出 `AuthenticationError` 与 `BadRequestError`。HTTP `400` 与 `422` 映射为 `BadRequestError(ApiError)`。`AuthenticationFailedError`（401）与 `ForbiddenError`（403）继承自 `AuthenticationError`。`ServerError` 仅用于 `5xx` 响应。`ApiError` 优先从响应体提取 `err_code`（其次 `code`），`trace_id` 优先读取 `X-Tps-trace-Id` 标头并支持回退读取响应体，提供 `is_server_error`、`is_token_expired`、`is_retryable`、`is_relation_invalid` 与 `is_daily_proactive_limit` 只读属性，`err_code == 40011027` 统一映射为 `AuthenticationError`。
- **HTTP 层与发送策略分层重试**：`ApiClient` 遇到 HTTP `401` 或 `err_code == 40011027` 时刷新令牌并重试 1 次，对 `50000000`–`59999999` 内部错误执行带抖动退避并跳过 `4xxxx` 错误代码，`POST` 与 `PATCH` 仅在传入 `retry_unsafe=True` 时重试状态码错误。直接调用 `BotAPI.post_group_message()`、`post_c2c_message()` 或 `post_c2c_typing()` 时仅发起单次 HTTP 请求，被动回复重试与 `(msg_id, msg_seq)` 幂等重发统一由 `MessageSendPolicy` 承担。
- **默认启用出站频率限制**：`Client` 与 `BotHttp` 默认启用 `RateLimiter` 队列化令牌桶与 `429` 通道退避，内置规则覆盖 `BotAPI` 全部静态路由。若需要由外部系统控制速率，请传入 `rate_limit=False`。
- **认证档位声明**：主动消息机器人维度配额默认按已认证档位（`"certified"`，单聊 `10 QPS`、群聊 `60 QPM`）计算。未通过企业或个人认证的机器人必须配置 `rate_limit={"certification": "unverified"}`（单聊 `5 QPS` 且 `30 QPM`、群聊 `30 QPM`），避免触发平台频率限制错误 `40034100`。
- **队列优先级与并发槽位顺序**：被动回复默认获得最高发送优先级（`RequestPriority.INTERACTIVE`），主动消息按批量优先级排队（`RequestPriority.BULK`），每连续放行 `4` 个高或常规优先级请求后会放行 `1` 个等待最久的低优先级请求（`low_priority_interval`）。启用 `max_concurrency` 时先等待并消耗令牌再获取并发槽位，避免低频路由等待令牌阻塞其他路由。详细配置参见[请求频率限制与排队](docs/rate-limits.md)。

## 消息发送、被动回复与撤回

- **统一枚举与发送管线**：`botpy.types.message` 与 `botpy.protocol` 统一导出 `MediaFileType` 与 `MessageType`（`FileType`、`GroupMessageType` 与 `KeyboardPayload` 保留别名兼容）。绑定客户端的 `Message`、`DirectMessage`、`GroupMessage` 与 `C2CMessage` 调用 `.reply()` 时，统一委托至 `Client.send()` 发送管线并复用 `ReplyLimiter`、`MessageSendPolicy`、`msg_seq` 递增与 `on_message_sent` 回调。
- **长文本切分与 Markdown 模式**：`Client.send_text()` 超过 `5000` 个字符自动切分，单段返回单个响应，多段返回响应列表。仅在机器人具备原生 Markdown 权限时启用 `Client(markdown_support=True)`。
- **被动回复有效期与次数**：有效期为 `60` 分钟。单聊每条 `msg_id` 默认最多回复 `4` 次，群聊默认最多回复 `5` 次。当机器人开发者为群主或管理员时，可通过 `ReplyLimiter(group_limit=50)` 提升至 `50` 次。同一条群消息 `msg_id` 在群聊与单聊回复之间共用群聊上限与计时，超过上限或过期后自动移除被动上下文并回退为主动消息发送。
- **按 `err_code` 分类处置**：`Client.send()` 通过 `MessageSendPolicy` 自动处理被动上下文失效回退、`40054005` 首次更换 `msg_seq` 重发与 `50000000`–`59999999` 及网络异常的带抖动指数退避（重试复用同一 `msg_id` 与 `msg_seq`，总时长上限 `60` 秒，超时抛出 `MessageSendTimeoutError`）。请求已发出但结果未知时，被动回复自动重发，主动消息默认直接抛出异常（业务允许重复投递时可配置 `MessageSendPolicy(replay_ambiguous_proactive=True)`）。
- **单聊自动建议与流式扩展**：单聊文本与 Markdown 消息支持 `suggest_prompt`（`1`–`3` 条，每条不超过 `20` 个字符）。流式消息提供 `StreamInputState`（`1`/`10`/`11`/`20`）、`StreamSession.start_suggest()`、`complete(suggest_prompt=...)` 以及 `open_stream(..., content_type="markdown", is_wakeup=None)`，携带自动建议时自动跳过状态 `10` 并进入状态 `20`。
- **频道接口参数修正**：`create_channel()` 保留值为 `0` 的数值参数，`patch_guild_message()` 默认参数为 `keyboard=None`，`get_schedules()` 通过查询参数 `params` 传递 `since`。
- **撤回异常细分**：`recall_message()`、`recall_group_message()` 与 `recall_c2c_message()` 针对 `40062003`、`40064004`、`40064009`、`40064010` 与 `50065001` 分别抛出 `MessageRecallError` 子类（均为 `ApiError` 子类，携带 `original_error` 与 `reason` 属性）。按子类捕获的 `except` 分支请写在 `except ApiError` 之前。

## 媒体上传、存储与扩展

- **富媒体分片与缓存**：`data`（`bytes`）与 `local_path` 达到 `5 MiB` 自动使用分片上传协议，传入 `force_chunked=True` 可对小文件或 `file_data`（Base64）强制分片。`upload_media_url()` 强制分片并返回 `MediaUrlResult(upload, raw_url, ttl)`。`UploadCache` 默认使用单调时钟 `time.monotonic`，按内容 MD5、场景、目标与类型缓存完整响应，并在服务端 `ttl` 前 `60` 秒失效。
- **Markdown 素材图片**：通过 `upload_media_image()`、`send_markdown_image()`、`list_media_images()`、`delete_media_image()` 与 `sync_media_images()` 使用 `/v2/media-images` 协议获取 `qqbot-media://` 引用。直接操作镜像时请注意 `MediaImageRegistry.record_upload()` 为异步方法（`async def`），需要通过 `await` 调用。详情参见[媒体上传、素材管理与工具函数](docs/media.md)。
- **有界内存与异步持久化**：`MemoryKVStore`、`JsonFileKVStore` 默认设置 `max_size=10_000`（`DEFAULT_KV_MAX_SIZE`），`MemoryHistoryStore` 默认设置 `max_groups=10_000`（`DEFAULT_MAX_HISTORY_GROUPS`），入站 `rate_limiter` 默认设置 `max_keys=10_000`（`DEFAULT_RATE_LIMIT_MAX_KEYS`）。`JsonFileKVStore` 与 `JsonFileSessionStore` 均通过后台异步节流写入磁盘。`HistoryEntry` 与 `RefEntry` 定义于 `botpy.storage` 并在 `botpy.middleware` 同步导出。
- **音频转码超时保护**：`ffmpeg_to_pcm()` 默认设置 `timeout=60.0`（`DEFAULT_FFMPEG_TIMEOUT`），超时或任务取消时会终止并回收子进程。

## 弃用项与迁移对照

| 旧用法或已下线项 | 当前推荐写法 | 说明 |
| --- | --- | --- |
| `on_group_msg_receive` / `on_group_msg_reject` | `on_group_bot_recv_scope_change` | 平台已下线 `GROUP_MSG_RECEIVE` 与 `GROUP_MSG_REJECT` 并合并至 `GROUP_BOT_RECV_SCOPE_CHANGE`。旧回调保留兼容并发出 `DeprecationWarning` |
| `on_message_group_member_add` / `on_message_group_member_remove` | `on_group_member_add` / `on_group_member_remove` | 群成员进出标准回调名称，未定义新回调时仍兼容回退至旧名称 |
| `create_announce` / `create_recommend_announce` / `delete_announce` | 停止依赖频道公告接口 | 平台已标注频道公告接口下线，SDK 保留方法并发出 `DeprecationWarning` |
| `botpy.ext.cog_apscheduler.scheduler` | `create_scheduler()` + `scheduler.start()` | 模块导入不自动启动调度器，直接访问 `scheduler` 会按需创建并发出 `DeprecationWarning` |
| `botpy.ext.command_util.Commands` | `SlashCommandRouter` / `slash_command()` | 旧版命令装饰器会发出 `DeprecationWarning`，建议迁移至统一中间件路由 |
| `AuthenticationFailedError` / `ForbiddenError` | `AuthenticationError` | 旧版 `401` / `403` 异常名称继续作为 `AuthenticationError` 子类保留 |
| `SequenceNumberError` | `RateLimitError` | 旧版 HTTP `429` 异常名称，继续作为 `RateLimitError` 子类保留 |
| `FileType` / `GroupMessageType` | `MediaFileType` / `MessageType` | 统一枚举定义于 `botpy.types.message` 与 `botpy.protocol`，旧名称保留兼容别名 |
| `AiohttpWebhookServer` | `AsyncioWebhookServer` | 兼容别名，底层均使用基于 `asyncio` 的轻量 HTTP 服务器 |
| `FileSessionStore` / `FileKVStore` | `JsonFileSessionStore` / `JsonFileKVStore` | 兼容别名，分别用于会话与通用键值 JSON 文件持久化 |
| 逐事件编写 `on_at_message_create` / `on_group_at_message_create` / `on_c2c_message_create` | `on_message_context` + 中间件管线 | 历史事件回调全部保留，新功能建议接入统一消息回调与 `botpy.middleware` |

## 常用入口索引

- **通用 REST 与工具**：`client.api.get/post/put/patch/delete/request()`、`client.api.get_token()`、`client.api.get_user_info()`、`client.api.generate_url_link()`。
- **群管理与公告**：`get_group_info()`（包含 `owner_openid`）、`get_group_bot_state()`（包含 `admin_permissions`）、`get_group_announces()`、成员与黑名单接口、入群审批与自动审批策略接口，以及 4 个群管理变更事件，参见[群管理接口与事件](docs/group-management.md)。
- **声明式界面配置**：`Menu`、`Panel` 与 `client.configuration.sync()`，参见[自定义菜单与命令面板](docs/menu-and-panel.md)。
- **入站消息扩展字段**：`InboundMessage` 与 `GroupMessage`/`C2CMessage` 均提供 `message_type`、`ark_data`、`ark_type`、`msg_elements` 及作者头像、`union_openid` 字段，并支持 `from_inbound()` 构造视图，参见[事件监听与模型](docs/events.md)。
- **中间件与存储**：`Client.use()`、`botpy.middleware` 全部内置中间件与 `botpy.storage` 持久化适配器，参见[中间件与持久化存储](docs/middleware-and-storage.md)。
- **日志桥接**：`Client(loguru_logger=...)`、`botpy.configure_loguru()` 与 `LoguruHandler`，参见[错误处理与日志配置](docs/error-handling.md)。
