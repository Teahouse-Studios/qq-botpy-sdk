# 语音转码

本文介绍如何使用 `botpy.protocol` 提供的 FFmpeg 语音转码、环境检测、格式判断与超时控制函数。

SDK 未内置 FFmpeg、SILK 或 MP3 解码器。原生格式语音可直接上传发送，非原生格式音频可通过系统 FFmpeg 转换为单声道 PCM 或封装为 WAV。

## 使用 `ffmpeg_to_pcm()` 转码音频

将非原生格式音频转换为 24000 Hz 单声道 PCM 字节流，再封装为 WAV 后发送语音消息：

```python
from botpy.protocol import ffmpeg_to_pcm, pcm_to_wav

pcm_bytes = await ffmpeg_to_pcm("voice.ogg", sample_rate=24_000)
wav_bytes = pcm_to_wav(pcm_bytes, sample_rate=24_000)
await client.send_voice(target, data=wav_bytes, file_name="voice.wav")
```

说明：

- `ffmpeg_to_pcm(input_path, sample_rate=24_000, *, ffmpeg=None, timeout=60.0)` 调用系统 FFmpeg 输出单声道、16 位小端序（`s16le`）PCM 字节流，默认采样率为 `24000 Hz`。
- `pcm_to_wav(pcm_data, sample_rate, channels=1, bits_per_sample=16)` 为原始 PCM 字节数据添加标准 WAV 文件头。参数小于或等于 `0` 时抛出 `ValueError`。

## 环境检测与格式判断

转码前可先检测系统是否安装了 FFmpeg，并判断目标音频是否属于需要转码的格式：

```python
from botpy.protocol import detect_ffmpeg, ffmpeg_to_pcm, should_transcode_voice

ffmpeg_path = detect_ffmpeg()
if ffmpeg_path is None:
    raise RuntimeError("请先在运行环境中安装 FFmpeg")

if should_transcode_voice("clip.ogg"):
    pcm_bytes = await ffmpeg_to_pcm("clip.ogg", ffmpeg=ffmpeg_path)
```

说明：

- `detect_ffmpeg()` 通过 `shutil.which("ffmpeg")` 查找可执行文件路径，未找到时返回 `None`。在 `ffmpeg_to_pcm()` 中省略 `ffmpeg` 参数时，会在工作线程中自动查找。
- `should_transcode_voice(source, mime_type=None)` 判断音频是否需要转码。`.silk`、`.slk`、`.amr`、`.wav` 与 `.mp3`，以及对应多用途互联网邮件扩展（MIME）类型，均属于 QQ 原生语音格式，返回 `False`。其他音频格式（例如 `.ogg`、`.opus`、`.flac`、`.m4a`）返回 `True`。
- `strip_amr_header(data)` 用于移除 AMR 字节流开头的 `#!AMR\n` 6 字节标头。

## 超时参数与子进程回收

`ffmpeg_to_pcm()` 默认最长等待 `60.0` 秒（常量 `DEFAULT_FFMPEG_TIMEOUT` 定义于 `botpy.protocol.audio`），可以按文件时长调整或取消超时限制：

```python
import asyncio
from botpy.protocol import ffmpeg_to_pcm

try:
    pcm_bytes = await ffmpeg_to_pcm("long_clip.flac", timeout=30.0)
except asyncio.TimeoutError:
    print("音频转码超时")
except RuntimeError as exc:
    print(f"FFmpeg 不可用或执行失败：{exc}")
```

说明：

- 传入 `timeout=None` 时不限制执行时间。传入非有限正数或布尔值会抛出 `ValueError`。
- 耗时超出 `timeout` 或外层协程被取消时，`ffmpeg_to_pcm()` 会强制终止并等待回收 FFmpeg 子进程，防止残留僵尸进程。
- 系统缺少 FFmpeg 或 FFmpeg 返回非零退出码时抛出 `RuntimeError`。

## 下一步

- [发送富媒体](rich-media.md)：了解 `send_voice()` 与富媒体体积上限。
- [素材图片管理](media-images.md)：查看图片尺寸解析与 Markdown 素材图片接口。
- [客户端配置](../getting-started/configuration.md)：了解 `Client` 的常用运行参数。
