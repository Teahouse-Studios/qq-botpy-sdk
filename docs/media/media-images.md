# 素材图片

本文介绍如何在 Markdown 消息中上传并管理 `qqbot-media://` 素材图片。

素材图片接口（`/v2/media-images`）独立于富媒体 `file_info` 协议，上传后返回绑定当前机器人的 `qqbot-media://image/v1/<token>` 引用。 <DocHint label="有效期" kind="detail" text="默认有效期为 90 天，每次被消息引用后自动顺延。" />

## 上传素材图片

调用 `send_markdown_image()` 可一步完成上传并发送，也可以先调用 `upload_media_image()` 获取引用后再自行拼接 Markdown 正文。示例：

```python
# 一步上传并以 Markdown 图片消息发送
await client.send_markdown_image(target, local_path="cake.png", alt="今日甜品")

# 先上传获取引用，再组合自定义 Markdown 内容
uploaded = await client.upload_media_image(data=png_bytes, file_name="cake.png")
print(uploaded.image_id, uploaded.url)
await client.send_markdown(target, f"新品上架\n{uploaded.markdown}")
```

说明：

- 仅支持 `png`、`jpeg`、`gif`、`webp` 4 种图片格式，单张体积上限为 10 MiB，来源必须从 `data`（`bytes`）与 `local_path` 中二选一。 <DocHint label="校验流程" kind="rule" text="文件名扩展名必须与 `content_type` 一致。\n`upload_media_image()` 内部通过 `MediaImageUploader` 提交 `md5` 与 `sha1` 摘要，依次调用 `post_media_image_prepare()`、`put_media_image()` 与 `post_media_image_complete()`。" />
- `upload_media_image()` 返回 `MediaImageUploadResult`，可直接读取 `url` 与已拼接的 `markdown` 语法。 <DocHint label="返回字段" kind="detail" text="包含 `image_id`、`url`、`ttl`、`preview_url`、`upload_id`、`file_name`、`content_type`、`size`、`markdown` 与 `released_images`。\n解析出宽高时 `markdown` 自动附带 `#512px #512px` 形式的尺寸标注，`preview_url` 仅适合临时预览。" />

## 管理已有素材

使用 `list_media_images()` 分页查询已上传的素材列表，使用 `delete_media_image()` 手动删除指定素材。示例：

```python
page = await client.list_media_images()
if page.get("next_cursor"):
    page = await client.list_media_images(cursor=page["next_cursor"])

await client.delete_media_image(uploaded.image_id)
```

## 自动释放配额

单个机器人默认最多保留 100 张有效素材图片。触发上限错误 `40035007` 时，SDK 默认按 `MediaImageQuotaPolicy` 自动删除最旧图片并重试上传，被删除的 `image_id` 会记录在 `result.released_images` 中。

以下示例自定义配额释放策略：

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

可通过 `Client(media_image_quota_policy=...)` 或 `MediaConfig(quota_policy=...)` 配置全局默认策略，并在单次上传时通过 `quota_policy` 参数覆盖。 <DocHint label="策略参数" kind="detail" text="默认 `enabled=True`、`max_rounds=3`、`delete_per_round=None`（按最近一次同步的分页大小整页删除），`protect` 接受受保护的 `image_id` 元组。" /> <DocHint label="释放失败" kind="limit" text="达到最大轮数仍失败或已无可删除图片时，抛出 `MediaImageQuotaExceededError`（包含 `total`、`deleted`、`max_rounds` 属性）。" />

## 容量水位清理

每次新素材记录至镜像后，SDK 会派发后台任务按 `MediaImageCapacityPolicy` 检查容量水位。默认 `high_watermark=0.8`、`max_count=100`，达到 80 张时自动删除队尾最旧的 1 张非受保护图片。 <DocHint label="水位规则" kind="detail" text="`high_watermark` 取值范围为 `(0, 1]`，`capacity.threshold` 返回实际触发清理的图片数量。\n删除返回 `40035008`（图片不存在）时按已删除处理，容量检查会继续清理下一张直至成功或队列为空。" />

以下示例通过 `MediaConfig` 自定义容量水位策略：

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
```

### 本机列表镜像

`client.media_image_registry` 维护按上传时间降序排列的本机镜像（`entries[0]` 最新，`entries[-1]` 最旧）。登录成功后会在后台自动同步 1 次，需要手动刷新时可调用 `sync_media_images()`。 <DocHint label="镜像维护" kind="detail" text="上传成功后自动调用 `await registry.record_upload(image_id)` 插入队首，写入和删除操作共用同一异步互斥锁串行执行。\n脱离 `Client` 单独使用时，可从 `botpy.protocol` 导入 `MediaImageUploader` 与 `MediaImageRegistry`，直接调用 `record_upload()` 必须使用 `await`。" />

示例：

```python
await client.sync_media_images()
print(client.media_image_registry.entries)
```

## 尺寸辅助函数

以下工具函数均可从 `botpy.protocol` 导入，用于解析图片头尺寸或处理 QQ Markdown 图片语法：

| 符号 | 用途 |
| --- | --- |
| `ImageSize(width, height)` / `DEFAULT_IMAGE_SIZE` | 图片宽高数据类，默认尺寸常量为 `512 × 512` |
| `parse_image_size(data)` | 从 PNG、GIF、JPEG 或 WebP 字节头解析图片宽高，无法识别时返回 `None` |
| `get_image_size_from_data_url(value)` | 从 `data:image/...` 字符串解析图片宽高 |
| `format_qqbot_markdown_image(url, size=None, *, alt="", use_default_size=True)` | 生成带可选替代文本和 `#<宽>px #<高>px` 尺寸标注的 Markdown 图片语法 |
| `format_media_image_markdown(url, *, alt="", size=None)` | 面向素材图片生成 Markdown 语法，仅在传入尺寸时附加标注 |
| `has_qqbot_image_size(markdown)` | 判断 Markdown 文本中是否包含 QQ 图片尺寸标注 |
| `extract_qqbot_image_size(markdown)` | 从 Markdown 文本中提取首个图片尺寸标注并返回 `ImageSize` |
| `guess_media_image_content_type(file_name)` | 按文件扩展名返回素材图片对应的多用途互联网邮件扩展（MIME）类型 |

## 下一步

- [发送富媒体](rich-media.md)：上传并发送图片、视频、语音、文件等富媒体消息。
- [发送消息](../messaging/sending-messages.md)：查看 `send_markdown()` 的校验参数。
- [客户端配置](../getting-started/configuration.md)：通过 `MediaConfig` 统一管理媒体策略。
