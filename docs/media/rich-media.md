# 发送富媒体

本文介绍在单聊与群聊中发送图片、视频、语音与文件的方法，以及大文件自动分片上传与上传缓存复用机制。

## 发送图片、视频、语音与文件

直接调用 `send_image()`、`send_video()`、`send_voice()` 或 `send_file()`，SDK 会先上传文件获取 `file_info`，再发送富媒体消息：

```python
await client.send_image(target, local_path="cat.png")
await client.send_voice(target, url="https://example.com/voice.silk")
await client.send_video(target, data=video_bytes)
await client.send_file(target, local_path="report.pdf", content="月度报告")
```

说明：

- 富媒体发送仅支持单聊（`c2c`）与群聊（`group`）目标，返回 `MediaSendResult(upload, message)`。
- 媒体来源支持 `local_path`、`url`、`data`（`bytes`）与 `file_data`（Base64 字符串）4 种，每次调用必须恰好提供其中 1 种。
- `local_path` 必须指向常规文件，符号链接与空文件会在发起请求前抛出 `ValueError`。
- 仅上传文件而不立即发送消息时，可调用 `await client.upload_media(target, MediaFileType.IMAGE, ...)`，返回平台响应字典。

## 媒体类型与体积上限

媒体类型由 `MediaFileType` 枚举定义（位于 `botpy.types.message` 并从 `botpy.protocol` 导出，`FileType` 为兼容别名）：

| 枚举项 | 数值 | 单次上传上限 | 分片上传上限 |
| --- | --- | --- | --- |
| `MediaFileType.IMAGE` | `1` | `20 MiB` | `30 MiB` |
| `MediaFileType.VIDEO` | `2` | `20 MiB` | `100 MiB` |
| `MediaFileType.VOICE` | `3` | `20 MiB` | `20 MiB` |
| `MediaFileType.FILE` | `4` | `20 MiB` | `100 MiB` |

## 大文件自动分片上传与 `ChunkedMediaUploader`

当 `data` 或 `local_path` 体积达到 `5 MiB`（`LARGE_MEDIA_THRESHOLD`），或传入 `force_chunked=True` 时，SDK 自动使用 `ChunkedMediaUploader` 执行分片上传协议：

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

- `ChunkedMediaUploader` 会在工作线程中计算 `UploadHashes`（`md5`、`sha1`、`md5_10m`），依次执行 `post_upload_prepare()`、并发调用 `put_upload_part()` 与 `post_upload_part_finish()`，最后调用 `post_upload_complete()`。
- `on_progress(uploaded_bytes, total_bytes)` 接收已上传字节数与总字节数 2 个整数，支持同步函数或异步协程。
- `upload_media_url()` 始终采用分片协议并返回 `MediaUrlResult(upload, raw_url, ttl)`。若平台响应缺少 `raw_url`，则抛出 `RuntimeError`。
- `url` 来源缺少本机字节内容，因此不支持 `force_chunked=True` 或 `upload_media_url()`。分片上传同样不支持 `srv_send_msg=True`。
- 分片准备阶段触发平台每日上传额度限制（错误代码 `40093002`）时，抛出 `UploadDailyLimitExceededError`。
- 若需要脱离 `Client` 单独编排分片上传，可从 `botpy.protocol` 导入 `ChunkedMediaUploader(api, upload_cache=...)`。

## 上传缓存复用（`UploadCache`）

对于 `local_path`、`data` 与 `file_data` 3 种具备本机字节内容的上传，SDK 默认按内容 MD5、场景（`c2c` 或 `group`）、目标 ID 与媒体类型缓存完整上传响应，避免重复上传同一文件：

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

说明：

- `UploadCache` 默认容量为 `500` 项，使用单调时钟（`time.monotonic`），按最近最少使用（LRU）与到期时间均摊清理，并在服务端 `ttl` 结束前 `60` 秒提前失效。
- 缓存保存 `file_info`、`file_uuid`、`ttl` 与 `raw_url`。命中缓存时，`ttl` 为相对当前时刻的剩余有效秒数，且返回字典中附带 `"cached": True`。
- `UploadCache.get()` 返回 `file_info` 字符串，`UploadCache.get_response()` 返回完整字典，`UploadCache.stats()` 返回 `UploadCacheStats(size, max_size)`。
- `url` 上传与跨目标上传均不写入或复用缓存。`upload_media_url()` 仅复用包含 `raw_url` 的缓存条目。

## 下一步

- [素材图片管理](media-images.md)：上传与管理专用于 Markdown 消息的 `qqbot-media://` 素材图片。
- [语音转码](audio.md)：将非原生格式的音频转换为 PCM 或 WAV。
- [发送消息](../messaging/sending-messages.md)：查看单聊与群聊的消息发送和撤回方法。
