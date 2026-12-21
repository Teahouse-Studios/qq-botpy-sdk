# 发送富媒体

本文介绍如何在单聊（C2C）与群聊中上传并发送图片、视频、语音和文件等富媒体消息。

## 最小示例

直接调用 `send_image()`、`send_video()`、`send_voice()` 或 `send_file()` 即可发送富媒体消息，SDK 会先上传文件获取 `file_info` 再发送。示例：

```python
await client.send_image(target, local_path="cat.png")
await client.send_voice(target, url="https://example.com/voice.silk")
await client.send_video(target, data=video_bytes)
await client.send_file(target, local_path="report.pdf", content="月度报告")
```

说明：

- 仅支持单聊（`c2c`）与群聊（`group`）目标，返回 `MediaSendResult(upload, message)`。 <DocHint label="仅上传" kind="tip" text="仅上传文件时，可调用 `await client.upload_media(target, MediaFileType.IMAGE, ...)` 获取平台响应字典。" />
- 媒体来源支持 `local_path`、`url`、`data`（`bytes`）与 `file_data`（Base64 字符串），每次调用必须恰好提供其中 1 种。 <DocHint label="文件校验" kind="limit" text="`local_path` 必须指向常规文件。传入符号链接或空文件会在发起请求前抛出 `ValueError`。" />

## 分片上传

当 `data` 或 `local_path` 体积达到 5 MiB（`LARGE_MEDIA_THRESHOLD`），或传入 `force_chunked=True` 时，SDK 会自动通过 `ChunkedMediaUploader` 分片上传。 <DocHint label="上传流程" kind="detail" text="在工作线程计算 `UploadHashes`（`md5`、`sha1`、`md5_10m`），依次调用 `post_upload_prepare()`、各分片 `put_upload_part()` 与 `post_upload_part_finish()`，最后调用 `post_upload_complete()`。\n脱离 `Client` 单独编排时，可从 `botpy.protocol` 导入 `ChunkedMediaUploader(api, upload_cache=...)`。" />

示例：

```python
from botpy.protocol import MediaFileType


def on_progress(uploaded_bytes: int, total_bytes: int):
    print(f"已上传：{uploaded_bytes}/{total_bytes} 字节")


# 大文件自动分片，通过 on_progress 接收进度通知
await client.send_video(target, local_path="demo.mp4", on_progress=on_progress)

# 对小文件强制使用分片上传协议
await client.upload_media(target, MediaFileType.IMAGE, data=png_bytes, force_chunked=True)

# 强制分片上传并获取平台返回的临时直接链接 raw_url
uploaded = await client.upload_media_url(target, MediaFileType.IMAGE, data=png_bytes)
print(uploaded.raw_url, uploaded.ttl)
```

说明：

- `on_progress(uploaded_bytes, total_bytes)` 接收已上传字节数与总字节数，支持同步函数或异步协程。
- `upload_media_url()` 始终采用分片协议并返回 `MediaUrlResult(upload, raw_url, ttl)`。 <DocHint label="缺少链接" kind="limit" text="平台响应缺少 `raw_url` 时抛出 `RuntimeError`。" />
- 分片上传仅支持 `data` 与 `local_path` 来源，且无法与 `srv_send_msg=True` 同时使用。 <DocHint label="每日额度" kind="limit" text="准备阶段触发平台每日上传额度限制（错误代码 `40093002`）时，抛出 `UploadDailyLimitExceededError`。" />

## 上传缓存

通过 `local_path`、`data` 或 `file_data` 上传时，SDK 默认使用 `UploadCache` 按内容 MD5、场景（`c2c` 或 `group`）、目标 ID 与媒体类型缓存响应，避免重复上传。 <DocHint label="淘汰策略" kind="detail" text="默认容量 500 项，使用单调时钟（`time.monotonic`）按最近最少使用（LRU）策略和到期时间均摊清理，在服务端 `ttl` 结束前 60 秒提前失效。" />

以下示例自定义缓存容量和提前失效时间：

```python
import botpy
from botpy import MediaConfig
from botpy.protocol import UploadCache

cache = UploadCache(max_size=1000, safety_margin=60)
client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    media_config=MediaConfig(upload_cache=cache),
)
```

缓存仅对同一目标的本机字节上传生效，命中时返回字典附带 `"cached": True` 且 `ttl` 表示剩余有效秒数。 <DocHint label="缓存接口" kind="detail" text="缓存保存 `file_info`、`file_uuid`、`ttl` 与 `raw_url`，`upload_media_url()` 仅复用包含 `raw_url` 的条目。\n`get()` 返回 `file_info` 字符串，`get_response()` 返回完整字典，`stats()` 返回 `UploadCacheStats(size, max_size)`。" />

## 体积上限

媒体类型由 `MediaFileType` 枚举定义。 <DocHint label="导出路径" kind="detail" text="`MediaFileType` 定义于 `botpy.types.message` 并从 `botpy.protocol` 导出，`FileType` 为兼容别名。" />

各类型的上传体积上限如下：

| 枚举项 | 数值 | 单次上传上限 | 分片上传上限 |
| --- | --- | --- | --- |
| `MediaFileType.IMAGE` | `1` | 20 MiB | 30 MiB |
| `MediaFileType.VIDEO` | `2` | 20 MiB | 100 MiB |
| `MediaFileType.VOICE` | `3` | 20 MiB | 20 MiB |
| `MediaFileType.FILE` | `4` | 20 MiB | 100 MiB |

## 下一步

- [素材图片](media-images.md)：上传专用于 Markdown 消息的 `qqbot-media://` 素材图片。
- [语音转码](audio.md)：将非原生格式的音频转换为 PCM 或 WAV。
- [发送消息](../messaging/sending-messages.md)：查看单聊、群聊的消息发送方法。
