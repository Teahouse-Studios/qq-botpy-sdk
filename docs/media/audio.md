# 语音转码

本文介绍如何使用系统 FFmpeg 将非原生音频转换为 PCM 或 WAV 并发送语音消息。

## 转码音频

非原生格式音频可通过 `ffmpeg_to_pcm()` 转换为 24000 Hz 单声道 PCM 字节流，再通过 `pcm_to_wav()` 封装为 WAV 发送语音消息。示例：

```python
from botpy.protocol import ffmpeg_to_pcm, pcm_to_wav, should_transcode_voice

if should_transcode_voice("voice.ogg"):
    pcm_bytes = await ffmpeg_to_pcm("voice.ogg", sample_rate=24_000)
    wav_bytes = pcm_to_wav(pcm_bytes, sample_rate=24_000)
    await client.send_voice(target, data=wav_bytes, file_name="voice.wav")
```

以下音频辅助函数均从 `botpy.protocol` 导出：

| 函数 | 关键参数（默认值） | 说明 |
| --- | --- | --- |
| `should_transcode_voice()` | `source`、`mime_type=None` | 按文件扩展名或多用途互联网邮件扩展（MIME）类型判断是否需要转码 <DocHint label="原生格式" kind="detail" text="`.silk`、`.slk`、`.amr`、`.wav`、`.mp3` 属于 QQ 原生语音格式，返回 `False`。`.ogg`、`.opus`、`.flac`、`.m4a` 等其他格式返回 `True`。" /> |
| `detect_ffmpeg()` | 无 | 检查系统中是否已安装 FFmpeg，未找到时返回 `None` <DocHint label="查找方式" kind="detail" text="通过 `shutil.which('ffmpeg')` 查找可执行文件路径。\n调用 `ffmpeg_to_pcm()` 省略 `ffmpeg` 参数时会在工作线程中自动查找。" /> |
| `ffmpeg_to_pcm()` | `input_path`、`sample_rate=24_000`、`ffmpeg=None`、`timeout=60.0` | 异步调用系统 FFmpeg 输出单声道 PCM 字节流 <DocHint label="输出格式" kind="detail" text="输出单声道、16 位小端序（`s16le`）PCM 字节流，默认采样率为 24000 Hz。" /> |
| `pcm_to_wav()` | `pcm_data`、`sample_rate`、`channels=1`、`bits_per_sample=16` | 为原始 PCM 字节数据封装标准 WAV 文件头 <DocHint label="参数校验" kind="limit" text="数值参数小于或等于 `0` 时抛出 `ValueError`。" /> |
| `strip_amr_header()` | `data` | 移除 AMR 字节流开头的 `#!AMR\n` 6 字节标头 |

## 超时控制

`ffmpeg_to_pcm()` 默认最长等待 60.0 秒（常量 `DEFAULT_FFMPEG_TIMEOUT` 定义于 `botpy.protocol.audio`）。超时抛出 `asyncio.TimeoutError`，系统缺少 FFmpeg 或 FFmpeg 返回非零退出码时抛出 `RuntimeError`。示例：

```python
import asyncio
from botpy.protocol import detect_ffmpeg, ffmpeg_to_pcm

if detect_ffmpeg() is None:
    raise RuntimeError("请先在运行环境中安装 FFmpeg")

try:
    pcm_bytes = await ffmpeg_to_pcm("long_clip.flac", timeout=30.0)
except asyncio.TimeoutError:
    print("音频转码超时")
except RuntimeError as exc:
    print(f"FFmpeg 不可用或运行失败：{exc}")
```

耗时超出 `timeout` 或外层协程被取消时，`ffmpeg_to_pcm()` 会强制终止并等待回收 FFmpeg 子进程，避免残留僵尸进程。 <DocHint label="超时参数" kind="detail" text="传入 `timeout=None` 时不限制执行时间。传入非有限正数或布尔值会抛出 `ValueError`。" />

## 下一步

- [发送富媒体](rich-media.md)：了解 `send_voice()` 的上传方法。
- [素材图片](media-images.md)：了解 Markdown 专用素材图片的上传方式。
- [客户端配置](../getting-started/configuration.md)：了解 `Client` 的常用运行参数。
