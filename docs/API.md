# 新增 API 参考

## Client 配置

```python
client = botpy.Client(
    intents=intents,
    menu=menu,
    panels=panels,
    config_sync_strict=False,
    markdown_support=False,
    base_url="https://api.bot.qq.com",
    token_base_url="https://api.bot.qq.com",
    user_agent="my-bot/1.0",
    ssl=ssl_context,
    upload_cache=UploadCache(),
    reply_limiter=ReplyLimiter(group_limit=50, ttl_seconds=3600),  # 可选：群管理员上限 50 次
    on_message_sent=lambda ref_idx, meta: save_ref(ref_idx, meta),
    loguru_logger=logger,
    gateway_send_timeout=30.0,
    proxy="http://127.0.0.1:3128",
)
```

`base_url` 是 REST API 的调用根地址，默认使用 `https://api.bot.qq.com`，也可以配置为内部网关或测试环境的
HTTPS 地址。`token_base_url` 控制获取 access token 的地址，默认与 REST API 使用同一域名。

`ssl` 会传给 httpx，可使用 `ssl.SSLContext` 或布尔值。生产环境不要使用 `False`；自定义 CA 应使用
`ssl.create_default_context(cafile=...)`。httpx 不支持旧版客户端特有的 Fingerprint 对象。

`proxy` 同样会传给 httpx，并统一作用于 REST API、access token 与 Gateway WebSocket。取值可以是
`http`/`https`/`socks5`/`socks5h` URL 字符串，或 `httpx.Proxy`/`httpx.URL` 实例；`None` 与空字符串表示
不使用代理。代理 URL 中可以直接携带 `user:password`，日志只会输出 `user:***@host:port`。非法协议、
缺少主机名、端口越界或包含控制字符的配置会在构造 `Client` 时抛出 `ValueError`；使用 `socks5` 需要安装
`httpx[socks]`。httpx 默认还会读取 `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`，显式 `proxy` 优先，且不支持
`NO_PROXY`。

首次登录会同步获取 token，随后启动后台提前刷新循环；`Client.close()` 会停止该任务。

`loguru_logger` 是可选兼容入口，不会让 Loguru 成为强制依赖。配置方法见 [LOGURU.md](./LOGURU.md)。

`menu` 和 `panels` 用于声明机器人启动时要同步的全局菜单与指令面板。`config_sync_strict=False` 时同步失败会
记录错误并继续启动；设为 `True` 时同步失败将中止启动。构造方法、同步边界与多副本部署注意事项见
[自定义菜单与指令面板](./MENU_PANEL.md)。

WebSocket 模式下，消息发送会在 Gateway 连接或重连时等待所有分片 READY/RESUMED。
`gateway_send_timeout` 默认为 30 秒；`None` 表示一直等待，`0` 表示不等待。首次请求前等待超时会在
HTTP 请求发出前抛出 `TransportError`；重试等待超时则保留此前的请求次数。

## 统一消息发送

- `await client.send(target, content=..., msg_type=..., markdown=..., media=..., extra=...)`
- `await client.send_text(target, content)`
- `await client.send_markdown(target, content, keyboard=None, force_verify_image_resource=None)`
- `await client.send_text_with_keyboard(target, content, keyboard)`
- `await client.send_wakeup(target, content)`
- `await client.recall_message(target, message_id)`

`send_markdown()` 的 `force_verify_image_resource=True` 会让平台校验 Markdown 内图片的转存结果：
转存失败时消息不会发出，直接返回错误。省略时不下发该字段，保持平台默认的 `False` 行为。

键盘对象或单个按钮可以设置 `small=True` 使用更小的按钮布局。SDK 发送前会将该选项转换为
`keyboard.content.style.font_size = "small"`，并保留其他键盘样式字段。

群聊和 C2C 的 `client.send()` 支持图文卡片，传入 `card={"type": "tuwen", "content": {...}}` 时会自动使用
`msg_type=8`。C2C 还支持 `input_notify={"input_type": 1, "input_second": 5}`（自动使用 `msg_type=6`）
和 `is_wakeup=True`。

`send_text()` 自动切分超过 5000 字符的文本。单段返回一个平台响应，多段返回响应列表。C2C 和群聊携带
`message_id` 时会执行被动回复限制；超限后自动转主动发送。被动回复有效期为 60 分钟：单聊每条消息
最多 4 次；群聊每条消息默认 5 次，机器人开发者（机器人账号的管理员）为群主或管理员时可使用
`ReplyLimiter(group_limit=50)` 提升至 50 次。群消息的 `msg_id` 也可用于单聊接口回复该群消息的发送者
（要求是好友），此时仍按群规则计时并与其群内回复共用次数上限。常规消息 POST 中，仅这类带 `msg_id`
的被动回复会对不确定的传输失败重试一次；主动消息不自动重试。

消息对象的 `message_type`、`ark_data`、`ark_type` 与 `msg_elements` 字段说明见
[事件监听](./事件监听.md#群与-c2c-公域事件的监听)。

`recall_message()` 撤回群聊或 C2C 消息失败时，除 `ApiError` 外还会按平台错误码抛出具体子类：
`RecallPermissionDeniedError`（40062003）、`RecallWindowExpiredError`（40064004）、
`MessageRecalledByOtherError`（40064009）、`MessageAlreadyRecalledError`（40064010）与
`RecallRetryableError`（50065001，可稍后重试）。这些异常可通过 `botpy.errors` 或
`botpy.protocol.errors` 导入，原始 `ApiError` 保留在 `__cause__`；其他错误码仍抛出 `ApiError`。

## 媒体

```python
await client.send_image(target, local_path="cat.png")
await client.send_video(target, data=video_bytes, on_progress=progress)
await client.send_voice(target, url="https://example.com/voice.silk")
await client.send_file(target, local_path="report.pdf", content="报告")

# 小文件也强制走分片协议
await client.upload_media(target, MediaFileType.IMAGE, data=png_bytes, force_chunked=True)

# 获取 Markdown 可用的临时直链
uploaded = await client.upload_media_url(target, MediaFileType.IMAGE, data=png_bytes)
markdown = format_qqbot_markdown_image(uploaded.raw_url)
```

`upload_media()` 返回上传响应；`send_media()` 和四个类型便捷方法返回 `MediaSendResult(upload, message)`。
相同 bytes、base64 或本地文件会按内容 MD5、聊天 scope、目标和媒体类型缓存；缓存保留
`file_info`、`file_uuid`、`ttl` 和 `raw_url`，因此 Markdown 直链同样可以复用。

bytes、base64 和本地文件达到 5 MiB 时自动使用分片协议，`force_chunked=True` 可对小文件强制分片。
`upload_media_url()` 始终使用分片协议并要求平台返回 `raw_url`，返回
`MediaUrlResult(upload, raw_url, ttl)`；`url` 源没有本地内容摘要，不能用于该入口，平台未返回
直链时抛出 `RuntimeError`。

分片协议对平台返回做了兼容处理：`block_size` 可能是字符串，`concurrency` 与 `retry_timeout` 可能位于
`upload_config` 子对象，`parts[].index` 可能从 0 或 1 开始。SDK 统一归一化为整数和 1-based 索引，并在
`upload_part_finish` 中按实际接口要求发送 JSON 数字（接口文档示例中的 `part_index=0` 与字符串
`block_size` 不可用）。

## 素材管理

素材图片（`/v2/media-images`）和上面富媒体消息用的 `file_info` 是两套协议。素材图片上传后拿到的是
`qqbot-media://image/v1/<token>` 引用，只能用于 Markdown 消息内嵌图片，不占用文件配额；引用与机器人绑定，
有效期滑动 90 天，每次被引用后自动顺延。

```python
# 一步到位：上传并发送一条只含图片的 Markdown 消息
await client.send_markdown_image(target, local_path="cake.png", alt="今日甜品")

# 分步使用：先拿引用，再自己拼 Markdown
uploaded = await client.upload_media_image(data=png_bytes, file_name="cake.png")
print(uploaded.url)       # qqbot-media://image/v1/<token>
print(uploaded.markdown)  # ![](qqbot-media://image/v1/<token>)，含宽高时自动带上 #宽px #高px
await client.send_markdown(target, f"出炉了\n{uploaded.markdown}")

# 管理与清理
page = await client.list_media_images()
page = await client.list_media_images(cursor=page.get("next_cursor"))
await client.delete_media_image(uploaded.image_id)
```

`upload_media_image()` 返回 `MediaImageUploadResult`，字段为 `image_id`、`url`、`ttl`、`preview_url`、
`upload_id`、`file_name`、`content_type`、`size`、`markdown` 和 `released_images`。它内部依次调用
`post_media_image_prepare()` → `put_media_image()` → `post_media_image_complete()`，三步也可以直接通过
`client.api` 手动执行。

### 数量超限自动释放

单机器人默认最多保留 100 张有效图片，触顶时 prepare/complete 返回 `40035007`。SDK 默认开启自动释放：
翻完分页找到**最后一页**（最旧的一批），整页删除后再重新上传，删掉的 `image_id` 记在
`result.released_images` 里。

```python
from botpy.protocol import MediaImageQuotaPolicy

# 默认策略：最多释放 3 轮，每轮删掉最旧的一整页
uploaded = await client.upload_media_image(local_path="cake.png")
print(uploaded.released_images)

# 保守策略：每轮只删 5 张，并保护仍在用的图片
policy = MediaImageQuotaPolicy(max_rounds=2, delete_per_round=5, protect=("102083127_3f9a",))
await client.send_markdown_image(target, local_path="cake.png", quota_policy=policy)

# 关掉自动释放，超限时直接抛 MediaImageQuotaExceededError
await client.upload_media_image(local_path="cake.png", quota_policy=MediaImageQuotaPolicy(enabled=False))
```

`Client(media_image_quota_policy=...)` 可以设置全局默认策略。释放到上限仍失败、或最旧一页已无可删图片时，
抛 `MediaImageQuotaExceededError`，异常上带 `total`、`deleted` 与 `max_rounds`。

约束：仅支持 `png` / `jpeg` / `gif` / `webp`，扩展名必须与 `content_type` 一致，单张不超过 10 MB，单个机器人
最多保留 100 张有效图片。上传只接受 `bytes` 或本地文件，不支持 `url` 源——平台要求 prepare 阶段提交
`md5` 与 `sha1`，远程 URL 无法在本地计算摘要。`preview_url` 是短时效外链，不要持久化。

### 本地列表镜像与容量水位

SDK 会在本地维护一份远端素材列表的镜像（`MediaImageRegistry`），不用每次都翻分页：

- 登录成功后自动在后台同步一次（`Client._bot_login()` → `schedule_sync()`）；也可以随时手动
  `await client.sync_media_images()` 强制全量同步。
- 上传成功后新图片直接插到镜像队首，删除时从队尾（最旧）弹出；`client.delete_media_image()` 也会同步更新镜像。
- 每次上传成功后会派发一个**后台任务**检查容量，达到水位（默认 80%，即 100 张里的 80 张）就删除队尾最旧的一张。

因为后台任务执行顺序不确定，所有「弹出队尾 → 调删除接口」都在一把异步锁内完成，保证弹出严格按顺序、不会
两个任务同时指向同一张图片。删除成功后该 `image_id` 会记进删除记录，之后即使远端列表快照还是旧数据
（最终一致），同步时也会把它过滤掉，不会「复活」。

`client.delete_media_image(image_id)` 手动删除同样走这把锁并更新镜像；删除返回 `40035008`（图片不存在）
按已删除处理，容量检查会继续弹下一张直到删成功或无可删。

```python
from botpy.protocol import MediaImageCapacityPolicy

# 默认：100 张上限、80% 水位、每次删最旧一张
await client.sync_media_images()          # 手动同步一次远端列表
print(client.media_image_registry.entries)   # image_id 元组，最新在前

# 自定义：上限按实际配额调整，水位 90%
policy = MediaImageCapacityPolicy(high_watermark=0.9, max_count=100)
client = Client(appid="...", secret="...", media_image_capacity_policy=policy)

# 关闭后台容量检查
await client.upload_media_image(
    local_path="cake.png",
    capacity_policy=MediaImageCapacityPolicy(enabled=False),
)
```

`MediaImageCapacityPolicy` 字段：`enabled`（默认 `True`）、`high_watermark`（默认 `0.8`，取值 `(0, 1]`）、
`max_count`（默认 `100`）、`protect`（永不删除的 `image_id`）。`Client(media_image_capacity_policy=...)` 设置全局
默认策略，单次调用可用 `capacity_policy=` 覆盖。后台任务的异常只记 warning，不影响上传结果；`client.close()`
会取消仍在运行的后台任务。

## 通用 REST API

```python
guilds = await client.api.get("/users/@me/guilds", params={"limit": 100})
result = await client.api.post("/future/endpoint", {"enabled": True})
token = await client.api.get_token()
```

POST/PATCH 默认不重试。只有确认接口具有幂等语义时，才传 `retry_unsafe=True`。

`TransportError` 提供 `method`、`url`、原始 `cause` 和 `attempts` 便于诊断；`attempts=0` 明确表示
HTTP 请求尚未发出。

## 用户信息

```python
info = await client.api.get_user_info(user_openid)
print(info["username"], info["avatar"], info["allow_proactive_msg"])
```

`get_user_info()` 封装 `GET /v2/users/{user_openid}/info`，频率限制为 10 QPS。`union_openid` 仅在用户绑定
第三方应用时返回；`allow_proactive_msg` 表示用户是否接受主动消息。

## 群管理

```python
info = await client.api.get_group_info(group_openid)
bot_state = await client.api.get_group_bot_state(group_openid)
members = await client.api.get_group_members(group_openid)
member = await client.api.get_group_member(group_openid, member_openid)
announces = await client.api.get_group_announces(group_openid, limit=20)
blacklist = await client.api.get_group_member_blacklist(group_openid)
requests = await client.api.get_group_join_requests(group_openid, limit=20)
mute_setting = await client.api.get_group_mute_setting(group_openid)
strategies = await client.api.get_group_join_approval_strategies(limit=20)
```

群信息、群成员管理、入群申请审批、成员禁言、自动审批策略和新增群事件的完整说明见
[群管理 API 与事件](./GROUP_MANAGEMENT.md)。

## 分享链接

```python
link = await client.api.generate_url_link(callback_data="invite_001")
print(link["data"]["url"])
```

`generate_url_link(callback_data=None)` 调用 `POST /v2/generate_url_link`（50 QPS），生成邀请用户添加
机器人为好友的分享链接。`callback_data` 可选，最长 32 字符，用户通过链接添加机器人时会透传给开发者。
返回平台原始响应 `{"data": {"url": "..."}}`，类型为 `botpy.types.group.ShareLink`。

## 自定义菜单与指令面板

```python
from botpy.configuration import Menu, Panel

menu = Menu(items=[Menu.message("帮助", "/help")])
panel = Panel(
    "main",
    scope="c2c",
    items=[Panel.command("查询天气", desc="查询当前天气")],
)

client = botpy.Client(
    intents=intents,
    menu=menu,
    panels=[panel],
)
```

平台只提供一个 C2C 全局菜单，但一个机器人可以配置多个不同场景的 Panel。SDK 使用 Panel 的稳定 key 匹配受管
资源，启动时创建或更新当前声明，不自动删除未声明或非受管面板。完整说明见
[自定义菜单与指令面板](./MENU_PANEL.md)。

底层 REST 方法包括 `get_global_menu()`、`update_global_menu()`、`get_panels()`、`create_panel()`、
`get_panel()`、`update_panel()`、`update_panel_targets()` 和 `delete_panel()`。

## Interaction

```python
class MyClient(botpy.Client):
    async def on_interaction_context(self, context):
        interaction_id = context.event.data["id"]
        context.state["handled"] = True
        await self.acknowledge_interaction(interaction_id, code=0)

    async def on_interaction_create(self, interaction):
        await interaction.acknowledge(0)
```

旧的 `on_interaction_create` 继续可用；新的 Context 回调适合共享状态和后续中间件扩展。

## 独立工具

```python
from botpy.protocol import ReplyLimiter, UploadCache, chunk_text, compute_file_hash
```

- `UploadCache`：TTL/LRU 有界内存缓存，默认最大 500 项。
- `ReplyLimiter`：默认每条入站消息一小时内最多 4 次被动回复。
- `chunk_text(text, limit=5000)`：固定字符窗口切分。
- `compute_file_hash(data)`：生成上传缓存使用的 MD5。
- `parse_data_url()`、`guess_mime_type()`、`detect_media_kind()`：Data URL、MIME 和媒体类型识别。
- `parse_image_size()`、`format_qqbot_markdown_image()`：图片头尺寸和 QQ Markdown 图片语法。
- `parse_target()`、`normalize_target()`：解析 `qqbot:c2c/group/channel:<id>` 目标。
- `pcm_to_wav()`、`ffmpeg_to_pcm()`、`detect_ffmpeg()`：语音格式基础转换；FFmpeg 不随 SDK 捆绑。
- `format_error_message()`、`format_duration()`、`format_file_size()`：通用格式化工具。

当平台响应包含 `ext_info.ref_idx` 时，`on_message_sent` 会收到该索引和 scope、target、payload 元数据；
也可在运行中通过 `client.set_message_sent_hook()` 替换。
