# 迁移指南

本文整理了从上游 `tencent-connect/botpy` 或早期版本升级至当前 `qq-botpy-sdk` 时的核对清单。

## 安装环境

- **包名**：PyPI 包名为 `qq-botpy-sdk`，Python 导入包名保持为 `botpy`。从上游迁移前，请先卸载 `qq-botpy`。
- **运行环境**：要求 Python 3.10 及以上版本。
- **核心依赖**：最小安装仅包含 `httpx`、`httpx-ws`。
- **可选依赖组（extra）**：需要 Webhook Ed25519 签名校验、YAML 读取或定时任务扩展时，请按需安装 `qq-botpy-sdk[webhook]`、`qq-botpy-sdk[yaml]`、`qq-botpy-sdk[scheduler]` 或 `qq-botpy-sdk[all]`。

## 替代接口对照

| 旧用法或已下线项 | 当前推荐写法 | 说明 |
| --- | --- | --- |
| `on_group_msg_receive` / `on_group_msg_reject` | `on_group_bot_recv_scope_change` | 平台当前使用 `GROUP_BOT_RECV_SCOPE_CHANGE` 替代已下线的 2 个事件。旧回调保留兼容并发出 `DeprecationWarning`。 |
| `on_message_group_member_add` / `on_message_group_member_remove` | `on_group_member_add` / `on_group_member_remove` | 群成员进出标准回调名称。未定义新回调时兼容回退至旧名称。 |
| `create_announce` / `create_recommend_announce` / `delete_announce` | 停止依赖频道公告接口 | 平台已下线频道公告接口。SDK 保留方法并发出 `DeprecationWarning`。 |
| `get_schedules` / `get_schedule` / `create_schedule` / `update_schedule` / `delete_schedule` | 停止依赖频道日程接口 | 平台已下线频道日程接口。SDK 保留 5 个方法与 `Schedule` 类型以维持兼容，调用时会发出 `DeprecationWarning`。 |
| `batch_remove_group_members(..., add_to_member_blacklist=...)` | 省略该参数，加入群黑名单请调用 `add_group_member_blacklist()` | 平台批量移除接口仅接收 `member_openids`，响应仅包含 `remove_members_result`。明确传入非 `None` 值会触发 `DeprecationWarning`，请求体仍仅发送 `member_openids`（`decline_group_join_request()` 仍支持 `add_to_member_blacklist`）。 |
| 仅启用 `Intents(public_messages=True)` 监听 `on_group_join_request` | 同时启用 `Intents(group_member_event=True)` | `GROUP_JOIN_REQUEST` 属于 `group_member_event`（`1 << 24`）事件通道，需要启用该标志位才能收到入群申请事件。 |
| `ReconnectPolicy.INSUFFICIENT_INTENTS` / `DISALLOWED_INTENTS` | `ReconnectPolicy.BOT_OFFLINE` / `BOT_BANNED` | 关闭代码 `4914`（机器人已下架）与 `4915`（机器人已封禁）的新常量名称，旧名称保留为兼容别名。 |
| `botpy.ext.cog_apscheduler.scheduler` | `create_scheduler()` 后调用 `scheduler.start()` | 模块导入时调度器保持未启动状态。直接访问 `scheduler` 会按需创建并发出 `DeprecationWarning`。 |
| `botpy.ext.command_util.Commands` | `SlashCommandRouter` / `slash_command()` | 旧版命令装饰器会发出 `DeprecationWarning`，建议使用中间件命令路由。 |
| `AuthenticationFailedError` / `ForbiddenError` | `AuthenticationError` | HTTP `401`、`403` 的兼容异常名称，作为 `AuthenticationError` 子类保留。 |
| `SequenceNumberError` | `RateLimitError` | HTTP `429` 的兼容异常名称，作为 `RateLimitError` 子类保留。 |
| `FileType` / `GroupMessageType` | `MediaFileType` / `MessageType` | 统一枚举定义于 `botpy.types.message` 并从 `botpy.protocol` 导出。旧名称保留兼容别名。 |
| `AiohttpWebhookServer` | `AsyncioWebhookServer` | 兼容别名，底层使用基于 `asyncio` 的轻量 HTTP 服务器。 |
| `FileSessionStore` / `FileKVStore` | `JsonFileSessionStore` / `JsonFileKVStore` | 兼容别名，分别对应会话存储、通用键值存储的 JSON 文件实现。 |
| 逐事件编写 `on_at_message_create` 等经典回调 | `on_message` / `on_message_context` 配合中间件 | 全部经典回调保持兼容，新代码建议使用统一消息回调。 |

## 初始化行为

- **按需导入**：`botpy`、`botpy.protocol`、`botpy.protocol.transport` 通过模块级 `__getattr__` 按需加载公开符号。顶层命名空间仅导出明确声明的公开符号。
- **默认静默日志**：导入 `botpy` 或 `botpy.logging` 时，仅向 `botpy` 根日志记录器添加 `logging.NullHandler`。`Client`、`configure_logging()` 默认设置 `ext_handlers=False`。需要输出轮转文件 `botpy.log` 时请明确传入 `ext_handlers=True`，参见[日志配置](docs/production/logging.md)。
- **事件循环延迟获取**：`Client.__init__` 延迟至调用 `start()` 或 `run()` 时获取事件循环。
- **分组配置数据类**：顶层提供 `TransportConfig`、`MediaConfig`、`PolicyConfig`、`SessionConfig`、`LoggingConfig` 5 个分组配置数据类，参见[客户端配置](docs/getting-started/configuration.md)。
- **默认接口地址**：开放平台 REST API 默认基础地址固定为 `https://api.bot.qq.com`。`is_sandbox` 仅作为兼容参数保留，自定义域名请使用 `base_url`、`token_base_url`。

## 网络传输

- **默认 TLS 校验**：默认启用 TLS 证书校验。使用私有证书颁发机构（CA）时，请通过 `Client(ssl=ssl.create_default_context(cafile=...))` 明确配置。
- **统一代理**：`Client(proxy=...)` 同时作用于 REST API、访问令牌请求、WebSocket 网关。代理配置无效时，构造阶段会立即抛出 `ValueError`。
- **共享连接池**：`BotHttp`、`ApiClient`、`TokenManager`、`Token` 支持传入可选 `http_client`（`httpx.AsyncClient` 实例）。外部传入时由调用方关闭。未传入时由 `BotHttp` 创建 1 个共享连接池，并在 `close()` 时统一关闭。
- **WebSocket 网关**：网关模块封装为 `GatewayTransport`、`GatewayShardPool`、`GatewayWebSocket`。默认按目标分片等待就绪（`gateway_ready_policy="shard"`，`gateway_send_timeout=30.0` 秒）。首次尝试前超时会抛出 `attempts=0` 的 `TransportError`。需要全部分片就绪时请传入 `gateway_ready_policy="all"`，参见 [WebSocket 网关](docs/production/gateway.md)。
- **心跳超时**：网关要求心跳收到 Opcode 11 确认，超时 1 个周期会主动断开连接并尝试恢复。
- **关闭代码分类**：`ReconnectPolicy` 对 `4009`（连接过期）保留会话以发起 Resume，对 `4001`、`4002`、`4010`–`4014`、`4914`（机器人已下架，仅允许连接沙箱环境）与 `4915`（机器人已封禁）立即停止重连。
- **Webhook 保护**：内置 `AsyncioWebhookServer` 默认启用 `read_timeout=10.0`（超时返回 HTTP `408`）并限制 `max_connections=128`（超过上限时返回 HTTP `503`），支持分块传输编码，参见 [Webhook 部署](docs/production/webhook.md)。
- **关闭客户端**：退出 `async with client:` 或调用 `await client.close()` 时，客户端先停止事件传输，取消未完成的回调任务和活跃流式会话。随后关闭会话存储，停止后台同步任务，最后关闭共享连接池。

## 错误处理

- **结构化 HTTP 异常**：HTTP `400`、`422` 映射为 `BadRequestError(ApiError)`。HTTP `401`、`403`、`err_code == 40011027` 以及令牌接口在 HTTP `200` 响应体返回的非 `0` 业务错误均映射为 `AuthenticationError`。`ServerError` 仅用于 `5xx` 响应。
- **异常辅助属性**：`ApiError` 优先提取 `err_code`、`X-Tps-trace-Id`，提供 `is_server_error`、`is_token_expired`、`is_retryable`、`is_relation_invalid`、`is_daily_proactive_limit` 只读属性，参见[错误处理](docs/production/error-handling.md)。
- **HTTP 层重试**：`ApiClient` 遇到 HTTP `401` 或 `40011027` 时刷新令牌并重试 1 次。遇到 `50000000` 至 `59999999` 内部错误时采用带抖动的退避重试。`POST`、`PATCH` 仅在传入 `retry_unsafe=True` 时重试状态码错误。
- **策略分层**：直接调用 `BotAPI.post_group_message()`、`post_c2c_message()`、`post_c2c_typing()` 仅发起单次请求。被动回复重试、幂等重发由 `MessageSendPolicy` 承担。

## 频率限制

- **默认启用出站限制**：`Client`、`BotHttp` 默认启用 `RateLimiter` 队列化令牌桶并处理 HTTP `429` 退避。停用时需要传入 `rate_limit=False`。
- **认证档位**：主动消息配额默认按已认证档位（`"certified"`）计算。未通过企业或个人认证的机器人必须配置 `rate_limit={"certification": "unverified"}`，参见[频率限制](docs/production/rate-limits.md)。
- **优先级调度**：被动回复默认使用 `RequestPriority.INTERACTIVE`，主动消息使用 `RequestPriority.BULK`。每连续放行 4 个高或常规优先级请求后，放行 1 个低优先级请求（`low_priority_interval`）。启用 `max_concurrency` 时先获取令牌再占用并发槽位。
- **群状态路由配额**：`GET /v2/groups/{}/bot_state` 的默认配额为每秒 30 次，与 `GET /v2/groups/{}/info` 和 `GET /v2/groups/{}/announces` 一致。

## 消息发送

- **经典 `.reply()` 委托**：绑定客户端的 `Message`、`DirectMessage`、`GroupMessage`、`C2CMessage` 调用 `.reply()` 时，会委托至 `Client.send()`。该流程统一复用 `ReplyLimiter`、`MessageSendPolicy`、`msg_seq` 递增、`on_message_sent` 回调。
- **长文本切分**：`Client.send_text()` 超过 5000 个字符时自动切分。单段返回单个响应，多段返回响应列表。
- **Markdown 开关**：启用 `Client(markdown_support=True)` 后，`send_text()` 默认以原生 Markdown 格式发送。原生 Markdown 无需申请权限即可使用。
- **被动回复上限**：单聊（C2C）、群聊被动回复有效期均为 60 分钟。单聊每条 `msg_id` 默认最多回复 4 次，群聊默认 5 次（开发者为群主或管理员时可配置 `ReplyLimiter(group_limit=50)`）。
- **超过上限自动回退**：群消息 `msg_id` 在群聊、单聊回复中共用群聊上限。超过上限或过期后自动转为主动消息发送，参见[发送消息](docs/messaging/sending-messages.md)。
- **发送失败处置**：`Client.send()` 通过 `MessageSendPolicy` 处理被动回复回退（12 个代码，包含 `40034031` 与 `40034036`）及可重试退避，遇到去重代码 `40034014` 或 `40054005` 时更换 `msg_seq` 重发。总时长上限为 60 秒，超时抛出 `MessageSendTimeoutError`。
- **配额与异步受理**：配额类错误代码 `40034100` 归入 `UNREACHABLE_CODES` 并立即抛出异常，安全审核提交成功代码 `40034120` 归入 `ACCEPTED_ERR_CODES` 按成功处理。
- **主动消息重发**：主动消息发送结果未知时默认抛出异常。需要自动重发时，可配置 `MessageSendPolicy(replay_ambiguous_proactive=True)`。
- **频道接口参数**：`create_channel()` 保留值为 `0` 的数值参数。`patch_guild_message()` 默认参数为 `keyboard=None`。频道日程 5 个遗留方法仅为历史兼容保留并触发 `DeprecationWarning`。
- **群管理参数上限**：`set_group_member_mutes()` 单次最多操作 20 名成员，`get_group_join_requests()` 与 `get_group_join_approval_strategies()` 的 `limit` 上限均为 50，参见[群管理](docs/features/group-management.md)。

## 单聊流式回复

- **自动建议**：单聊文本、Markdown 消息支持 `suggest_prompt`（1 至 3 条，每条不超过 20 个字符）。
- **流式状态**：提供 `StreamInputState`（`1`、`10`、`11`、`20`）、`StreamSession.start_suggest()`、`complete(suggest_prompt=...)`、`is_wakeup`，参见[单聊流式回复](docs/messaging/streaming.md)。

## 消息撤回

- `recall_message()`、`recall_group_message()`、`recall_c2c_message()` 针对 `40062003`、`40064004`、`40064007`、`40064008`、`40064009`、`40064010`、`40064011`、`50065001` 分别抛出对应的 `MessageRecallError` 子类。
- 这些异常均为 `ApiError` 子类，携带 `original_error`、`reason` 属性。按子类捕获时，请将子类 `except` 分支写在 `except ApiError` 之前。

## 媒体处理

- **富媒体分片上传**：`data`、`local_path` 达到 5 MiB 时自动使用分片上传，传入 `force_chunked=True` 可强制分片。`upload_media_url()` 始终分片并返回 `MediaUrlResult(upload, raw_url, ttl)`。
- **上传缓存**：`UploadCache` 使用 `time.monotonic`，默认容量 500 项，在 `ttl` 结束前 60 秒失效，参见[发送富媒体](docs/media/rich-media.md)。
- **Markdown 素材图片**：通过 `upload_media_image()`、`send_markdown_image()`、`list_media_images()`、`delete_media_image()`、`sync_media_images()` 使用 `/v2/media-images` 接口。直接调用 `MediaImageRegistry.record_upload()` 时必须使用 `await`，参见[素材图片](docs/media/media-images.md)。
- **语音转码超时**：`ffmpeg_to_pcm()` 默认设置 `timeout=60.0`。超时或任务取消时自动终止并回收子进程，参见[语音转码](docs/media/audio.md)。

## 持久化存储

- **有界内存**：`MemoryKVStore`、`JsonFileKVStore` 默认 `max_size=10_000`。`MemoryHistoryStore` 默认 `max_groups=10_000`，入站 `rate_limiter` 默认 `max_keys=10_000`。
- **异步写入磁盘**：`JsonFileKVStore`、`JsonFileSessionStore` 均通过后台异步节流写入磁盘。
- **模型导出路径**：`HistoryEntry`、`RefEntry` 定义于 `botpy.storage`，并在 `botpy.middleware` 同步导出。详情参见[键值存储](docs/storage/kv-store.md)，适配器用法参见[存储适配器](docs/storage/adapters.md)。

## 相关

- [安装](docs/getting-started/installation.md)
- [客户端配置](docs/getting-started/configuration.md)
- [经典事件回调速查](docs/reference/event-callbacks.md)
