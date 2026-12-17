# 迁移指南

本文记录协议层、连接管理和高层发送接口改造后需要关注的行为变化。

## 运行环境与依赖

- 独立维护版发布包名为 `qq-botpy-sdk`，Python 导入名仍为 `botpy`。
- 最低 Python 版本仍为 3.10；HTTP 客户端由 `httpx` 提供，Gateway WebSocket 由 `httpx-ws` 提供。
- `cryptography` 现在是 Webhook Ed25519 签名校验所需的正式运行时依赖。
- uv 通过 `pyproject.toml` 管理依赖；首次执行 `uv sync` 会生成用于复现开发环境的 `uv.lock`。
- Webhook 默认使用无额外框架依赖的 `AsyncioWebhookServer`；旧的 `AiohttpWebhookServer` 名称仍作为兼容别名保留。

## Gateway 与生命周期

- TLS 证书校验默认开启，不再接受无提示的无证书校验连接。私有 CA 请通过
  `Client(ssl=ssl_context)` 显式配置。
- Gateway 会依据关闭码选择 Resume、Identify、刷新 token、退避重连或停止；致命关闭码不会无限重试。
- 心跳必须收到 Opcode 11 ACK。超过一个心跳周期未确认时会主动断开并恢复连接。
- WebSocket 模式下，消息发送会在连接或重连期间等待所有分片 READY/RESUMED。
  `gateway_send_timeout` 默认为 30 秒，`None` 表示一直等待；首次请求前超时时 HTTP 请求尚未发出。
- `Client.close()` 会关闭事件传输、流式会话、WebSocket、Session Store、Token 和 HTTP Session。

## HTTP 请求

- HTTP 错误现在携带状态码、平台错误码、trace id、请求方法、URL、响应体和 `Retry-After`。
- 默认只自动重试 GET、HEAD、OPTIONS、PUT 和 DELETE。POST/PATCH 不会自动重试，避免消息等
  非幂等接口在网络抖动时重复执行。
- 常规 C2C/群聊消息中，仅携带 `msg_id` 的被动回复会在不确定的传输失败后重试一次；
  主动消息仍不重试。
- 已确认可安全重复的分片上传 prepare/finish/complete 流程会显式开启 POST 重试。
- 401 会强制刷新一次 access token 后重试一次原请求。
- `TransportError` 保留 `method`、`url`、原始 `cause` 和 `attempts`；`attempts=0` 表示请求未发出，
  重试前等待 Gateway 超时则保留此前的实际请求次数。
- 登录成功后会启动后台 token 提前刷新循环，长时间没有 HTTP 流量时也能保证后续 Gateway 重连使用新 token。
- `Client(proxy=...)` 可统一为 REST API、access token 和 Gateway WebSocket 配置 HTTP 代理；
  非法代理配置会在构造 `Client` 时立即抛出 `ValueError`。
- 消息和媒体 payload 会过滤值为 `None` 的字段。
- **默认启用出站请求整流**：`Client(rate_limit=...)` 默认为 `None`，等价于按官方文档核对后的
  接口频率限制排队限速。每个接口、Bot 维度、单关系维度各自维护令牌桶并按到达顺序排队，收到
  `429` 时按 `Retry-After` 让同通道请求一起退避。行为上可能出现此前不会发生的等待（最坏约
  60 秒），因此显式指定 `rate_limit=False` 可恢复“不做任何整流、直接发送”的旧行为；也可以传入
  `RateLimiter` 实例或参数字典自定义。每日额度（窗口大于 `max_pacing_window`，默认 1 小时）
  只提示不阻塞。旧的 `BotHttp(timeout=...)` 直接构造方式同样默认启用整流，可传
  `BotHttp(..., rate_limit=False)` 关闭。
- **等待队列改为按优先级排序**：被动回复（带 `msg_id`/`event_id`）视为对话消息，插到通道
  队头；主动消息按批量推送处理，排在其后。此前队列是严格 FIFO 的，一批批量推送会把之后到达
  的对话消息堵在队尾。优先级不改变令牌桶速率，只降低对话消息的排队延迟；已经取令牌的请求
  不会被抢占。`low_priority_interval`（默认 4）保证批量推送不会被持续到来的对话消息反向
  饿死，设为 `None` 关闭。自定义接口可用 `client.api.request(..., priority=...)` 显式指定。
- **主动消息不再重放「结果未知」的网络失败**：网络失败现在区分「请求确定没有发出」（连接
  失败 / 连接超时 / 连接池超时 / 客户端已关闭）与「已发出但结果未知」（读超时 / 连接中断 /
  协议错误）。前者任何消息都退避重发；后者只有被动回复重发，因为主动消息没有
  `(msg_id, msg_seq)` 去重保护，重发可能让用户收到两条。需要旧行为（主动消息也重发）时显式
  传 `MessageSendPolicy(replay_ambiguous_proactive=True)`。
- **回退 / 换 `msg_seq` 也受发送预算约束**：这两条立即重发路径此前绕过了 `max_attempts` 与
  60 秒总时长上限，现在与网络退避走同一套检查。
- **并发槽位改为在取令牌之前获取**：此前先取令牌再等并发槽位，等待期间堆积的令牌会在槽位
  释放后成串发出（实测可把 1/s 的接口打成 0.02s 间隔的突发）。代价是等待令牌的请求也会占用
  一个槽位；`max_concurrency` 默认 `None`（关闭），只有显式启用时受影响。
- **限流等待结束后会重新检查生命周期**：限流/槽位等待期间客户端被关闭或 Gateway 掉线时，
  发送前会重新确认，不再向已关闭的 session 发请求。
- **通道回收只回收已完全恢复的通道**：`max_buckets` 超出后，此前会回收仍有未恢复配额的通道，
  再次访问时拿到满令牌的新桶、把已消耗的平台配额静默清零。现在只回收「令牌桶已补满且惩罚已
  结束」的空闲通道，所有通道都有未恢复状态时允许超过 `max_buckets`（软上限）。
- **主动消息配额默认按「已认证」档位**（单聊 10 QPS、群聊 60 QPM）。平台没有查询认证等级的
  接口，档位只能由使用者声明：已认证机器人用默认值即可，**未认证机器人必须显式降档**
  （`rate_limit={"certification": "unverified"}`，单聊 5 QPS + 30 QPM、群聊 30 QPM），
  否则会按超出自身配额的速率发出，触发 `40034100 主动消息发送超过频控限制`。SDK 会在构造
  整流器时打印当前档位并提醒未认证机器人降档。

## 群管理、事件与消息字段补齐（2026-11 ~ 12）

- `BotAPI` 新增 `get_group_announces(group_openid, *, cursor=None, limit=None)`：调用
  `GET /v2/groups/{group_openid}/announces`，`cursor` 须为 `str`、`limit` 须为 1~50 的整数
  （`bool` 会被拒绝）；返回平台原始响应 `{"announces": [...], "next_cursor": "..."}`，并提供
  `GroupAnnouncement` / `GroupAnnouncementList` 类型。入群须知 `type="instruction"` 仅在首页出现。
- `BotAPI` 新增 `generate_url_link(callback_data=None)`：调用 `POST /v2/generate_url_link`，
  `callback_data` 须为不超过 32 字符的字符串或 `None`，返回 `{"data": {"url": "..."}}`。
- `GroupInfo` 补 `owner_openid`、`owner_union_openid`；`GroupBotState` 补 `admin_permissions`
  （每项 `permission` / `group_authorized`，权限项为 `remove_member`、`recall_others_message`、
  `at_all_members`）。
- 新增 `GROUP_BOT_PROACTIVE_MSG_CHANGE`、`GROUP_BOT_RECV_SCOPE_CHANGE`、`GROUP_MEMBER_ROLE_CHANGE`、
  `GROUP_BOT_PERMISSION_CHANGE` 四类 `public_messages` 事件的解析与回调：`on_group_bot_proactive_msg_change`、
  `on_group_bot_recv_scope_change`、`on_group_member_role_change`、`on_group_bot_permission_change`，
  事件对象分别为 `GroupBotProactiveMsgChangeEvent`、`GroupBotRecvScopeChangeEvent`、
  `GroupMemberRoleChangeEvent`、`GroupBotPermissionChangeEvent`（可从 `botpy.manage` 导入）。
- `GroupMessage` / `C2CMessage`（及 `BaseMessage`）新增 `message_type`、`ark_data`、`ark_type`（只读，
  在顶层 ARK 或引用消息 `msg_elements[].ark_data` 中查找）、`msg_elements`；`ark_type` 新增
  `picture` 枚举。`botpy.types.gateway` / `botpy.types.message` 补齐 `ARKData`、`MsgElement`、
  `MessageExtras`、`MessagePayload`、`DirectMessagePayload` 等类型，原有字段和位置参数保持兼容。
- 协议层 `InboundMessage` 同步提供 `message_type`、`ark_type`、`ark_data`、`msg_elements`，并在
  `metadata` 中保留 `ark_type` / `ark_data`；消息对象仍保留原始 `raw`。

## 消息发送

- `Client.send_text()` 超过 5000 字符时会自动切分；单段仍返回单个响应，多段返回响应列表。
- `Client(markdown_support=True)` 会让 `send_text()` 使用 Markdown 消息；未获平台权限时保持默认值 `False`。
- **被动回复有效期与次数按消息来源区分**：有效期由 5 分钟延长为 60 分钟；同一入站 `msg_id`
  的单聊回复默认最多 4 次，群聊回复默认最多 5 次（此前两档共用全局默认 4 次）。机器人开发者
  为群主或管理员时，可传 `ReplyLimiter(group_limit=50)` 将群聊上限提高到 50 次；显式
  `ReplyLimiter(limit=N)` 仍作为全局次数上限覆盖两档。超过有效期或次数上限后，SDK 仍移除
  `msg_id`、`event_id` 和 `msg_seq`，自动转为主动消息。
- **群消息 `msg_id` 支持用于单聊回复**：`ReplyLimiter` 新增 `register_message(message_id, scope)`、
  `scope="c2c"|"group"` 参数与 `effective_limit()`；`Client` 会登记入站消息的原始来源，使同一个
  群消息 `msg_id` 在群聊与单聊回复之间共用群聊的次数上限，判断有效期时不再只看发送接口。
- **群消息撤回错误细分**：`recall_group_message()` / `recall_c2c_message()` 对 40062003、
  40064004、40064009、40064010、50065001 分别抛出 `MessageRecallError` 的具体子类
  （`RecallPermissionDeniedError`、`RecallWindowExpiredError`、`MessageRecalledByOtherError`、
  `MessageAlreadyRecalledError`、`RecallRetryableError`），这些子类同时是 `ApiError`；未识别的
  错误码行为不变。按具体异常捕获的代码需放在 `ApiError` 之前。
- **群基本信息限频调整为 30 QPS（按 appid）**：`GET /v2/groups/{}/info` 的默认整流由 30/60s
  改为 30/1s；`GET /v2/groups/{}/announces` 新增 30 QPS 规则；`get_group_bot_state()` 保持 30 QPM。
- **消息发送改为按平台 `err_code` 决策**：`ApiError.from_response()` 现在优先读取 `err_code`
  （此前只读 `code`，导致 `ApiError.code` 常为 `None`）。`Client.send()` 会据此
  ① 在 `msg_id`/`event_id` 失效时回退为主动消息重发一次，② 在 `40054005` 去重时首次换
  `msg_seq` 重发一次，③ 在网络超时/连接中断以及文档标注「请重试」的错误码上按
  `3 × 2ⁿ` 秒指数退避重发（总时长上限 60 秒，超时抛 `MessageSendTimeoutError`），
  ④ 对其余错误码（含 `40034101`/`40054002`/`40054003`）立即抛错不再重试。
  此前这些错误会原样抛出且不做任何回退，因此失败率会下降、但发送耗时上限提高到 60 秒；
  可通过 `Client(send_policy=MessageSendPolicy(...))` 调整或注入自定义策略。
  详见 [docs/SEND_ERRORS.md](./docs/SEND_ERRORS.md)。
- `Client.send()` 仍是显式低层入口；通过 `extra` 可透传平台新增字段。

## 媒体上传

- 空文件、超出媒体类型限制的文件、符号链接和非法文件名会在请求前被拒绝。
- bytes、base64 和本地文件达到 5 MiB 时自动使用分片协议；`upload_media(..., force_chunked=True)`
  可对小文件强制分片，`url` 源不支持强制分片。
- `upload_media_url()` 强制分片上传并返回 `MediaUrlResult(upload, raw_url, ttl)`，用于 Markdown 等需要
  临时直链的场景；平台未返回 `raw_url` 时抛出 `RuntimeError`。
- 相同内容只会在相同 scope、target 和 file type 下复用上传结果，并在服务端 TTL 前 60 秒失效。
- 缓存现在保存完整响应字段（`file_info`、`file_uuid`、`ttl`、`raw_url`）。命中缓存时返回的 `ttl`
  是剩余有效秒数而不是 `0`；`UploadCache.get_response()` 是读取完整字段的入口，`get()` 仍只返回
  `file_info`。`upload_media_url()` 不会复用缺少 `raw_url` 的缓存条目。
- 缓存仅适用于 SDK 能计算内容摘要的 bytes、base64 和本地文件；URL 上传不会缓存。
- `upload_prepare` 响应中的 `block_size` 允许是字符串，`concurrency` 与 `retry_timeout` 允许位于
  `upload_config` 子对象，`parts[].index` 允许是 0-based 或 1-based；SDK 统一归一化为整数和
  1-based 索引。`upload_part_finish` 以实际接口行为为准发送 1-based 索引与 JSON 数字。
- `Media` 新增可选字段 `raw_url: NotRequired[str]`，表示随 `ttl` 过期的临时直链。

## 新增入口

- `client.api.get/post/put/patch/delete/request()`：调用尚未封装的 REST API。
- `await client.api.get_token()`：获取当前有效 access token。
- `await client.api.get_user_info(user_openid)`：获取用户基本信息（`username`、`avatar`、`allow_proactive_msg`，
  绑定第三方应用时另有 `union_openid`）。
- 入站消息新增作者字段：`GroupMessage.author.member_nickname` / `avatar` / `union_openid` / `bot`，
  `C2CMessage.author.username` / `avatar` / `union_openid` / `bot`；`GroupMessage` 与群管理/群成员事件新增
  `union_group_openid`。
- `await client.acknowledge_interaction(...)` 和 `Interaction.acknowledge(...)`：高层 Interaction ACK。
- `on_interaction_context(context)`：收到包含 `client`、原始事件、`state` 和接收时间的统一上下文。
- `UploadCache`、`ReplyLimiter`、`chunk_text()`：可单独导入和替换默认实现。
- 新增 Data URL/MIME/媒体类型、图片尺寸与 Markdown、目标解析、音频/FFmpeg 和格式化工具。
- `on_message_sent` / `set_message_sent_hook()` 可收集平台返回的出站 `ref_idx`。
- 新增素材管理入口：`upload_media_image()` / `send_markdown_image()` / `list_media_images()` /
  `delete_media_image()`，以及底层的 `post_media_image_prepare()`、`put_media_image()`、
  `post_media_image_complete()`。素材图片走 `/v2/media-images` 三步协议换取 `qqbot-media://` 引用，
  与富媒体消息的 `file_info` 上传互不替代。
- 素材图片数量触顶（`err_code=40035007`）时默认自动释放：先翻分页取最后一页（最旧的一批），整页删除后
  重试上传，删掉的 `image_id` 记在 `MediaImageUploadResult.released_images`。策略由
  `MediaImageQuotaPolicy`（`enabled` / `max_rounds` / `delete_per_round` / `protect`）控制，可通过
  `Client(media_image_quota_policy=...)` 或单次 `quota_policy=` 覆盖；释放到上限仍失败抛
  `MediaImageQuotaExceededError`。
- 素材图片列表改为本地镜像 `MediaImageRegistry`：登录成功后后台自动同步一次（也可 `await
  client.sync_media_images()` 手动触发），上传插队首、释放从队尾弹出，删除不再每次翻分页。
  每次上传成功会派发后台任务检查容量，默认 80% 水位（100 张里的 80 张）时删除最旧一张；所有删除在
  同一把异步锁内串行，避免并发任务取到同一张图片。策略由 `MediaImageCapacityPolicy`
  （`enabled` / `high_watermark` / `max_count` / `protect`）控制，可通过
  `Client(media_image_capacity_policy=...)` 或单次 `capacity_policy=` 覆盖。

完整签名和示例见 [docs/API.md](./docs/API.md)。
