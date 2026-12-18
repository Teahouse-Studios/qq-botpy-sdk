import asyncio
import math
import shutil
import struct
from pathlib import Path
from typing import Optional, Union

from .media_utils import clean_extension, is_audio_file


QQ_NATIVE_VOICE_EXTENSIONS = {".silk", ".slk", ".amr", ".wav", ".mp3"}
# 单次 FFmpeg 音频转码默认最长等待 60 秒。
DEFAULT_FFMPEG_TIMEOUT = 60.0


def pcm_to_wav(
    pcm_data: bytes,
    sample_rate: int,
    channels: int = 1,
    bits_per_sample: int = 16,
) -> bytes:
    """将 PCM s16le 等原始样本封装为标准 WAV。"""

    if sample_rate <= 0 or channels <= 0 or bits_per_sample <= 0:
        raise ValueError("音频格式参数必须大于 0")
    byte_rate = sample_rate * channels * bits_per_sample // 8
    block_align = channels * bits_per_sample // 8
    header = b"".join(
        (
            b"RIFF",
            struct.pack("<I", 36 + len(pcm_data)),
            b"WAVEfmt ",
            struct.pack("<IHHIIHH", 16, 1, channels, sample_rate, byte_rate, block_align, bits_per_sample),
            b"data",
            struct.pack("<I", len(pcm_data)),
        )
    )
    return header + pcm_data


def strip_amr_header(data: bytes) -> bytes:
    return data[6:] if data.startswith(b"#!AMR\n") else data


def should_transcode_voice(source: str, mime_type: Optional[str] = None) -> bool:
    if clean_extension(source) in QQ_NATIVE_VOICE_EXTENSIONS:
        return False
    if mime_type and mime_type.lower() in {
        "audio/silk",
        "audio/amr",
        "audio/wav",
        "audio/wave",
        "audio/x-wav",
        "audio/mpeg",
        "audio/mp3",
    }:
        return False
    return is_audio_file(source, mime_type)


def detect_ffmpeg() -> Optional[str]:
    return shutil.which("ffmpeg")


async def _terminate_process(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    try:
        process.kill()
    except ProcessLookupError:
        pass
    try:
        await process.wait()
    except BaseException:
        pass


async def ffmpeg_to_pcm(
    input_path: Union[str, Path],
    sample_rate: int = 24_000,
    *,
    ffmpeg: Optional[str] = None,
    timeout: Optional[float] = DEFAULT_FFMPEG_TIMEOUT,
) -> bytes:
    """调用系统 FFmpeg 将输入音频转换为单声道 PCM s16le 字节流。

    :param input_path: 输入音频文件路径。
    :param sample_rate: 目标采样率（Hz），默认为 24000。
    :param ffmpeg: 可选 FFmpeg 可执行文件路径，省略时在工作线程中检索 ``PATH``。
    :param timeout: 最长转码等待时间（秒），传入 ``None`` 时不限制执行时间。
    :return: 转码所得的 PCM 字节数据。
    :raises ValueError: 当 ``timeout`` 不是正有限数或 ``None`` 时抛出。
    :raises RuntimeError: 当系统缺少 FFmpeg 或进程返回非零退出码时抛出。
    :raises asyncio.TimeoutError: 当转码耗时超过 ``timeout`` 时抛出并终止子进程。
    """

    if timeout is not None:
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(float(timeout))
            or timeout <= 0
        ):
            raise ValueError("timeout 必须为有限正数或 None")
        timeout = float(timeout)

    executable = ffmpeg or await asyncio.to_thread(detect_ffmpeg)
    if executable is None:
        raise RuntimeError("未安装 ffmpeg 或 PATH 中不可用")
    process = await asyncio.create_subprocess_exec(
        executable,
        "-i",
        str(input_path),
        "-f",
        "s16le",
        "-ar",
        str(sample_rate),
        "-ac",
        "1",
        "-acodec",
        "pcm_s16le",
        "-v",
        "error",
        "pipe:1",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        if timeout is not None:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
        else:
            stdout, stderr = await process.communicate()
    except asyncio.TimeoutError as exc:
        await _terminate_process(process)
        raise asyncio.TimeoutError(f"ffmpeg 转码超过 {timeout} 秒") from exc
    except BaseException:
        # 协程被取消或发生意外异常时终止并回收子进程，防止残留僵尸进程。
        await _terminate_process(process)
        raise
    if process.returncode != 0:
        raise RuntimeError(f"ffmpeg 执行失败：{stderr.decode(errors='replace').strip()}")
    return stdout
