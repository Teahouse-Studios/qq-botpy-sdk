# 素材图片管理

本文介绍面向 Markdown 消息的 `qqbot-media://` 素材图片上传、本机列表镜像、配额与容量水位策略以及图片尺寸辅助函数。

素材图片接口（`/v2/media-images`）与富媒体 `file_info` 属于 2 套独立协议。上传成功后返回绑定当前机器人的 `qqbot-media://image/v1/<token>` 引用，默认有效期为滑动 90 天，每次被消息引用后自动顺延。

## 上传并发送 Markdown 素材图片

直接调用 `send_markdown_image()` 可一步完成上传与发送，也可以先调用 `upload_media_image()` 获取引用后再自行拼接 Markdown 正文：

```python
# 一步上传并以 Markdown 图片消息发送
await client.send_markdown_image(target, local_path="cake.png", alt="今日甜品")

# 先上传获取引用，再组合自定义 Markdown 内容
uploaded = await client.upload_media_image(data=png_bytes, file_name="cake.png")
print(uploaded.image_id, uploaded.url)
await client.send_markdown(target, f"新品上架\n{uploaded.markdown}")

# 分页查询与手动删除
page = await client.list_media_images()
if page.get("next_cursor"):
    page = await client.list_media_images(cursor=page["next_cursor"])
await client.delete_media_image(uploaded.image_id)
```

说明：

- 仅支持 `png`、`jpeg`、`gif` 与 `webp` 4 种图片格式，文件名扩展名必须与 `content_type` 一致，单张体积上限为 `10 MiB`。
- 准备阶段需要提交内容 `md5` 与 `sha1` 摘要，因此仅支持 `data`（`bytes`）与 `local_path` 2 种来源，每次调用必须恰好提供其中 1 种。
- `upload_media_image()` 内部通过 `MediaImageUploader` 依次执行 `post_media_image_prepare()`、`put_media_image()` 与 `post_media_image_complete()` 3 个步骤，返回 `MediaImageUploadResult`。
- `MediaImageUploadResult` 包含 `image_id`、`url`、`ttl`、`preview_url`、`upload_id`、`file_name`、`content_type`、`size`、`markdown` 与 `released_images` 字段。解析出图片宽高时，`markdown` 自动附带 `#<宽>px #<高>px` 尺寸标注。
- `preview_url` 为短时效预览链接，不应持久化保存。

## 配额上限与自动释放（`MediaImageQuotaPolicy`）

单个机器人默认最多保留 `100` 张有效素材图片，超出时平台返回错误代码 `40035007`。SDK 默认启用 `MediaImageQuotaPolicy`，在触发 `40035007` 时自动删除最旧图片并重试上传，被删除的 `image_id` 会记录在 `result.released_images` 中：

```python
from botpy.protocol import MediaImageQuotaPolicy

# 按保守策略最多释放 2 轮，每轮删除 5 张并保护指定图片
policy = MediaImageQuotaPolicy(
    max_rounds=2,
    delete_per_round=5,
    protect=("102083127_3f9a",),
)
await client.send_markdown_image(target, local_path="cake.png", quota_policy=policy)

# 停用自动释放，达到上限时直接抛出 MediaImageQuotaExceededError
await client.upload_media_image(
    local_path="cake.png",
    quota_policy=MediaImageQuotaPolicy(enabled=False),
)
```

说明：

- `MediaImageQuotaPolicy` 支持 `enabled`（默认 `True`）、`max_rounds`（默认 `3`）、`delete_per_round`（默认 `None`，按最近一次同步的页大小整页删除）与 `protect`（受保护的 `image_id` 元组）。
- 可通过 `Client(media_image_quota_policy=...)` 或 `MediaConfig(quota_policy=...)` 配置全局默认策略，并在单次上传时通过 `quota_policy` 参数覆盖。
- 释放达到最大轮数仍失败或已无可删除图片时，抛出 `MediaImageQuotaExceededError`（包含 `total`、`deleted` 与 `max_rounds` 属性）。

## 本机列表镜像与容量水位（`MediaImageRegistry`）

`client.media_image_registry` 维护一份远端素材列表的本机镜像（按上传时间降序排列，`entries[0]` 最新、`entries[-1]` 最旧），避免每次释放配额都重新遍历远端分页：

```python
import botpy
from botpy import MediaConfig
from botpy.protocol import MediaImageCapacityPolicy

capacity = MediaImageCapacityPolicy(
    enabled=True,
    high_watermark=0.9,
    max_count=100,
    protect=("pinned-image-id",),
)
client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    media_config=MediaConfig(capacity_policy=capacity),
)

# 主动全量同步一次远端素材列表并查看镜像条目
await client.sync_media_images()
print(client.media_image_registry.entries)
```

说明：

- 客户端登录成功后会在后台自动同步一次远端列表，也可以随时调用 `await client.sync_media_images()` 全量同步。
- 每次上传成功后，SDK 调用异步方法 `await registry.record_upload(image_id)` 将新图片插入镜像队首，并派发后台任务按 `MediaImageCapacityPolicy` 检查容量水位。达到阈值（默认 `high_watermark=0.8`、`max_count=100`，即 `80` 张）时自动删除队尾最旧的 1 张非受保护图片。
- `high_watermark` 取值范围为 `(0, 1]`，`capacity.threshold` 返回实际触发清理的图片数量。
- 写入与删除操作共用同一异步互斥锁串行化执行。删除接口返回 `40035008`（图片不存在）时按已删除处理，容量检查会继续清理下一张直至成功或队列为空。
- 若脱离 `Client` 单独使用，可从 `botpy.protocol` 导入 `MediaImageUploader` 与 `MediaImageRegistry`。直接调用 `MediaImageRegistry.record_upload()` 时必须使用 `await`。

## 图片尺寸与 Markdown 辅助函数

以下工具函数均可从 `botpy.protocol` 直接导入，用于解析图片头尺寸以及生成或校验 QQ Markdown 图片语法：

| 符号 | 用途 |
| --- | --- |
| `ImageSize(width, height)` / `DEFAULT_IMAGE_SIZE` | 图片宽高数据类，默认尺寸常量为 `512` x `512` |
| `parse_image_size(data)` | 从 PNG、GIF、JPEG 或 WEBP 字节头解析图片宽高，无法识别时返回 `None` |
| `get_image_size_from_data_url(value)` | 从 `data:image/...` 字符串解析图片宽高 |
| `format_qqbot_markdown_image(url, size=None, *, alt="", use_default_size=True)` | 生成带可选替代文本与 `#<宽>px #<高>px` 尺寸标注的 Markdown 图片语法 |
| `format_media_image_markdown(url, *, alt="", size=None)` | 面向素材图片生成 Markdown 语法，缺少尺寸时不附加默认尺寸 |
| `has_qqbot_image_size(markdown)` | 判断 Markdown 文本中是否包含 QQ 图片尺寸标注 |
| `extract_qqbot_image_size(markdown)` | 从 Markdown 文本中提取首个图片尺寸标注并返回 `ImageSize` |
| `guess_media_image_content_type(file_name)` | 按文件扩展名返回素材图片对应的多用途互联网邮件扩展（MIME）类型 |

## 下一步

- [发送富媒体](rich-media.md)：上传并发送普通图片、视频、语音与文件消息。
- [发送消息](../messaging/sending-messages.md)：查看 `send_markdown()` 与 `force_verify_image_resource` 校验参数。
- [客户端配置](../getting-started/configuration.md)：通过 `MediaConfig` 统一管理媒体策略。
