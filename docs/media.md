# 媒体上传、素材管理与工具函数

本文介绍 `qq-botpy-sdk` 的富媒体上传、分片上传与缓存机制、Markdown 素材图片协议，以及可独立导入的协议工具函数。

## 富媒体上传与发送

富媒体接口面向单聊（C2C）与群聊场景，通过上传获取 `file_info` 后再发送富媒体消息。

以下示例演示 4 种媒体类型的便捷发送方法、强制分片上传以及获取临时直接链接：

```python
from botpy.protocol import MediaFileType, format_qqbot_markdown_image

await client.send_image(target, local_path="cat.png")
await client.send_video(target, data=video_bytes, on_progress=progress)
await client.send_voice(target, url="https://example.com/voice.silk")
await client.send_file(target, local_path="report.pdf", content="报告")

# 对小文件同样使用分片上传协议
await client.upload_media(target, MediaFileType.IMAGE, data=png_bytes, force_chunked=True)

# 强制分片上传并获取可用于 Markdown 图片的临时直接链接
uploaded = await client.upload_media_url(target, MediaFileType.IMAGE, data=png_bytes)
markdown = format_qqbot_markdown_image(uploaded.raw_url)
```

说明：

- `upload_media()` 仅执行上传并返回平台响应字典。`send_media()`、`send_image()`、`send_video()`、`send_voice()` 与 `send_file()` 在上传后自动发送消息，返回 `MediaSendResult(upload, message)`。
- 媒体来源支持 `url`、`file_data`（Base64 字符串）、`data`（`bytes`）与 `local_path` 4 种，每次调用必须提供其中 1 种。
- `local_path` 必须指向常规文件，符号链接与空文件会在发起请求前被拒绝。
- `file_type` 使用 `MediaFileType` 枚举（统一定义于 `botpy.types.message` 并从 `botpy.protocol` 导出，`FileType` 为兼容别名），各类型体积上限如下表所示。

| 枚举项 | 数值 | 单次上传上限 | 分片上传上限 |
| --- | --- | --- | --- |
| `MediaFileType.IMAGE` | `1` | `20 MiB` | `30 MiB` |
| `MediaFileType.VIDEO` | `2` | `20 MiB` | `100 MiB` |
| `MediaFileType.VOICE` | `3` | `20 MiB` | `20 MiB` |
| `MediaFileType.FILE` | `4` | `20 MiB` | `100 MiB` |

### 分片上传与临时直接链接

当 `data`（`bytes`）或 `local_path` 体积达到 `5 MiB`（`LARGE_MEDIA_THRESHOLD`），或者对 `data`、`file_data`（Base64）或 `local_path` 传入 `force_chunked=True` 时，SDK 使用分片上传协议（`ChunkedMediaUploader`）：

1. 在工作线程校验本机路径、计算文件哈希 `UploadHashes`（`md5`、`sha1`、`md5_10m`）并调用 `post_upload_prepare()`。
2. 由 `asyncio.Semaphore` 控制并发度调度全部分片，在工作线程读取分片并计算分片 MD5 后通过 `put_upload_part()` 向预签名地址上传，同时触发可选回调 `on_progress(uploaded_bytes, file_size)`（传入已上传字节数与文件总字节数 2 个整数）。
3. 每个分片完成后调用 `post_upload_part_finish()`，全部分片完成后调用 `post_upload_complete()` 获取最终媒体信息。

说明：

- `upload_media_url()` 始终采用分片协议，返回 `MediaUrlResult(upload, raw_url, ttl)`。若平台响应缺少 `raw_url`，该方法会抛出 `RuntimeError`。
- `url` 来源缺少本地字节内容，无法计算哈希摘要，因此不支持 `force_chunked=True` 或 `upload_media_url()`。
- 分片准备阶段若触发平台每日上传额度上限，SDK 会抛出 `UploadDailyLimitExceededError`。
- 协议解析会规范化平台返回字段，包括将字符串形式的 `block_size` 转换为整数，兼容 `upload_config` 子对象中的 `concurrency` 与 `retry_timeout`，并将分片索引统一转换为从 `1` 开始的整数。

### 上传缓存 `UploadCache`

对于 `data`、`file_data` 与 `local_path` 3 种具备本地字节内容的上传，SDK 默认按内容 MD5、场景（`c2c` 或 `group`）、目标 ID 与媒体类型缓存响应结果：

- 缓存默认使用单调时钟（`time.monotonic`），容量为 `500` 项，按最近最少使用（LRU）与到期时间均摊清理，并在服务端 `ttl` 结束前 `60` 秒提前失效。
- 缓存同时保存 `file_info`、`file_uuid`、`ttl` 与 `raw_url`。命中缓存时返回的 `ttl` 为剩余有效秒数。
- `UploadCache.get()` 返回 `file_info` 字符串，`UploadCache.get_response()` 返回完整缓存字典。`upload_media_url()` 仅复用包含 `raw_url` 的缓存条目。
- `url` 上传与跨目标上传均不使用缓存。你可以通过 `Client(upload_cache=UploadCache(...))` 自定义缓存容量与提前失效时间。

## Markdown 素材图片管理

素材图片接口（`/v2/media-images`）与富媒体 `file_info` 属于 2 套独立协议。素材图片上传后返回 `qqbot-media://image/v1/<token>` 引用，专用于 Markdown 消息内嵌图片。该引用与机器人绑定，有效期为滑动 90 天，每次被消息引用后自动顺延。

以下示例演示上传素材图片、直接发送 Markdown 图片以及查询和删除素材：

```python
# 一步上传并发送包含图片的 Markdown 消息
await client.send_markdown_image(target, local_path="cake.png", alt="今日甜品")

# 先上传获取引用，再组合自定义 Markdown 内容
uploaded = await client.upload_media_image(data=png_bytes, file_name="cake.png")
print(uploaded.url)
print(uploaded.markdown)
await client.send_markdown(target, f"新品上架\n{uploaded.markdown}")

# 分页查询与手动删除
page = await client.list_media_images()
if page.get("next_cursor"):
    page = await client.list_media_images(cursor=page["next_cursor"])
await client.delete_media_image(uploaded.image_id)
```

说明：

- `upload_media_image()` 依次执行 `post_media_image_prepare()`、`put_media_image()` 与 `post_media_image_complete()` 3 步协议，返回 `MediaImageUploadResult`。
- `MediaImageUploadResult` 包含 `image_id`、`url`、`ttl`、`preview_url`、`upload_id`、`file_name`、`content_type`、`size`、`markdown` 与 `released_images` 字段。成功解析图片宽高时，`markdown` 会自动附带 `#<宽>px #<高>px` 尺寸标注。
- 仅支持 `png`、`jpeg`、`gif` 与 `webp` 4 种格式，文件扩展名必须与 `content_type` 一致，单张体积上限为 `10 MiB`。
- 准备阶段需要提交 `md5` 与 `sha1` 摘要，因此上传仅接受 `data` 或 `local_path` 2 种来源。`preview_url` 为短时效预览外链，请勿持久化保存。

### 配额上限与自动释放

单个机器人默认最多保留 `100` 张有效素材图片，达到上限时平台返回错误代码 `40035007`。SDK 默认启用 `MediaImageQuotaPolicy`，在触发 `40035007` 时自动释放最旧的素材并重试上传，被删除的 `image_id` 会记录在 `result.released_images` 中：

```python
from botpy.protocol import MediaImageQuotaPolicy

# 按保守策略最多释放 2 轮，每轮删除 5 张并保护指定图片
policy = MediaImageQuotaPolicy(
    max_rounds=2,
    delete_per_round=5,
    protect=("102083127_3f9a",),
)
await client.send_markdown_image(target, local_path="cake.png", quota_policy=policy)

# 停用自动释放，达到数量上限时直接抛出 MediaImageQuotaExceededError
await client.upload_media_image(
    local_path="cake.png",
    quota_policy=MediaImageQuotaPolicy(enabled=False),
)
```

说明：

- `MediaImageQuotaPolicy` 参数包括 `enabled`（默认 `True`）、`max_rounds`（默认 `3`）、`delete_per_round`（默认 `None`，按整页数量删除）与 `protect`（禁止删除的 `image_id` 元组）。
- 可通过 `Client(media_image_quota_policy=...)` 设置全局默认策略，并在单次上传时通过 `quota_policy` 参数覆盖。
- 释放达到最大轮数仍失败，或已无可删除图片时，抛出 `MediaImageQuotaExceededError`，异常对象携带 `total`、`deleted` 与 `max_rounds` 属性。

### 本地列表镜像与容量水位

SDK 维护一份远端素材列表的本地镜像 `MediaImageRegistry`（可通过 `client.media_image_registry` 访问），避免每次释放配额都遍历远端分页：

- 客户端登录成功后会在后台自动同步一次远端素材列表，你也可以随时调用 `await client.sync_media_images()` 主动全量同步。
- 上传成功的新图片通过异步方法 `await registry.record_upload(image_id)` 插入镜像队首，删除操作从队尾（最旧）弹出，两者共享同一异步锁串行化执行，避免并发任务重复删除同一张图片。本机文件校验与读取卸载至工作线程执行。
- 每次上传成功后，SDK 派发后台任务按 `MediaImageCapacityPolicy` 检查当前数量。达到水位阈值（默认 `high_watermark=0.8`、`max_count=100`，即 `80` 张）时自动删除队尾最旧的 1 张非受保护图片。
- 删除接口返回 `40035008`（图片不存在）时按已删除处理，容量检查会继续清理下一张直至成功或队列为空。

```python
from botpy.protocol import MediaImageCapacityPolicy

# 自定义水位策略
capacity = MediaImageCapacityPolicy(
    enabled=True,
    high_watermark=0.9,
    max_count=100,
    protect=("pinned-image-id",),
)
client = botpy.Client(intents=intents, media_image_capacity_policy=capacity)

# 查看镜像内容（最新在前）并手动同步
await client.sync_media_images()
print(client.media_image_registry.entries)
```

说明：

- `high_watermark` 取值范围为 `(0, 1]`，`capacity.threshold` 返回触发清理的图片数量阈值。
- 后台容量检查失败时仅记录告警日志，对上传返回值无影响。调用 `await client.close()` 会取消运行中的后台同步与清理任务。

## 独立协议工具函数

以下工具函数均可从 `botpy.protocol` 直接导入，适用于消息预处理、媒体格式转换与日志格式化。

| 分类 | 符号 | 说明 |
| --- | --- | --- |
| 文本与哈希 | `chunk_text(text, limit=5000)`、`compute_file_hash(data)` | 按固定字符上限切分文本，以及计算内容 MD5 摘要 |
| 媒体识别 | `parse_data_url()`、`guess_mime_type()`、`detect_media_kind()`、`clean_extension()` | 解析 Data URL、推断 MIME 类型与媒体分类 |
| 来源判定 | `is_image_file()`、`is_audio_file()`、`is_video_file()`、`is_http_source()`、`is_data_source()` | 根据路径、扩展名或 MIME 判断媒体类型与来源协议 |
| 图片与 Markdown | `ImageSize`、`parse_image_size()`、`get_image_size_from_data_url()`、`format_qqbot_markdown_image(url, size=None, *, alt="", use_default_size=True)`、`format_media_image_markdown()`、`has_qqbot_image_size()`、`extract_qqbot_image_size()` | 读取图片头尺寸并生成或解析带尺寸标注的 QQ Markdown 图片语法（支持自定义 `alt` 文本） |
| 目标解析 | `ParsedTarget`、`parse_target()`、`normalize_target()`、`looks_like_qqbot_target()` | 解析并规范化 `qqbot:c2c:<id>`、`qqbot:group:<id>` 与 `qqbot:channel:<id>` 字符串，可通过 `to_reply_target()` 转为 `ReplyTarget` |
| 音频工具 | `pcm_to_wav()`、`strip_amr_header()`、`should_transcode_voice()`、`detect_ffmpeg()`、`ffmpeg_to_pcm(..., timeout=60.0)` | PCM/WAV 封装与带超时及子进程回收保护的系统 FFmpeg 音频转码（默认超时常量 `DEFAULT_FFMPEG_TIMEOUT` 位于 `botpy.protocol.audio`，SDK 内部未捆绑 FFmpeg 或 WASM 解码器） |
| 格式化 | `format_error_message()`、`format_duration()`、`format_file_size()` | 格式化异常文本、毫秒时长与字节体积 |

## 相关

- [消息发送、流式回复与交互](messaging.md)
- [错误处理与日志配置](error-handling.md)
- [请求频率限制与排队](rate-limits.md)
