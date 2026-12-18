import asyncio
import base64
import json
import logging
import os
from pathlib import Path
import re
import time
from typing import Any, Awaitable, Callable, Optional, Union
import uuid

from .async_utils import maybe_await

_INVALID_FILENAME_CHARS_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')


def sanitize_filename(file_name: str, *, default: str = "file") -> str:
    """将文件名中的路径分隔符、控制字符及保留字符替换为下划线。

    :param file_name: 原始文件名字符串。
    :param default: 清理后为空时使用的默认文件名。
    :return: 清理后的安全文件名。
    :raises TypeError: 当 ``file_name`` 不是字符串时抛出。
    """

    if not isinstance(file_name, str):
        raise TypeError("file_name 必须为字符串")
    cleaned = _INVALID_FILENAME_CHARS_RE.sub("_", file_name)
    cleaned = " ".join(cleaned.split()).strip()
    return cleaned or default


def encode_urlsafe_key(value: str) -> str:
    """将字符串编码为不含填充符的 URL 安全 Base64 键名。

    :param value: 原始键字符串。
    :return: 编码后的 ASCII 键名字符串。
    """

    return base64.urlsafe_b64encode(value.encode("utf-8")).decode("ascii").rstrip("=")


def restrict_file(path: Union[str, os.PathLike[str]], mode: int = 0o600) -> None:
    """将目标文件权限收紧为指定模式。

    在不支持修改权限的文件系统上保持文件原状。

    :param path: 目标文件路径。
    :param mode: 八进制文件权限模式，默认为 ``0o600``。
    """

    try:
        os.chmod(path, mode, follow_symlinks=False)
    except (OSError, NotImplementedError):
        pass


def atomic_write_json(
    path: Union[str, os.PathLike[str]],
    payload: Any,
    *,
    indent: Optional[int] = None,
    ensure_ascii: bool = False,
    dir_mode: int = 0o700,
    file_mode: int = 0o600,
) -> None:
    """通过临时文件与原子替换写入 JSON 文件，并限制目录与文件权限。

    :param path: 目标 JSON 文件路径。
    :param payload: 可序列化为 JSON 的数据结构。
    :param indent: JSON 缩进空格数，为 ``None`` 时输出紧凑格式。
    :param ensure_ascii: 是否转义非 ASCII 字符，默认为 ``False``。
    :param dir_mode: 父目录权限模式，默认为 ``0o700``。
    :param file_mode: 目标文件权限模式，默认为 ``0o600``。
    """

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True, mode=dir_mode)
    try:
        os.chmod(target.parent, dir_mode)
    except (OSError, NotImplementedError):
        pass

    serialized = json.dumps(payload, ensure_ascii=ensure_ascii, indent=indent)
    temporary = target.with_suffix(f"{target.suffix}.{os.getpid()}-{uuid.uuid4().hex[:8]}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW

    try:
        descriptor = os.open(temporary, flags, file_mode)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(serialized)
        os.replace(temporary, target)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


class AsyncJsonPersister:
    """支持节流调度与锁外线程池写入的异步 JSON 持久化工具。

    磁盘写入通过 ``asyncio.to_thread`` 在独立 I/O 锁内串行执行，
    调用方的内存状态锁可继续响应内存读写。
    """

    def __init__(
        self,
        path: Union[str, os.PathLike[str]],
        *,
        throttle: float = 1.0,
        defer_first: bool = False,
        indent: Optional[int] = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Optional[Callable[[float], Awaitable[Any]]] = None,
        logger: Optional[logging.Logger] = None,
        error_label: str = "保存 JSON 文件失败",
    ) -> None:
        """初始化异步 JSON 持久化器。

        :param path: 目标 JSON 文件路径。
        :param throttle: 两次写入之间的最小节流间隔（秒），为 0 时立即写入。
        :param defer_first: 首次调度时是否等待一个完整节流间隔再写入。
        :param indent: JSON 缩进空格数，为 ``None`` 时输出紧凑格式。
        :param clock: 用于计算节流间隔的时钟函数，默认使用单调时钟。
        :param sleep: 异步等待函数，默认为 ``asyncio.sleep``。
        :param logger: 写入异常时记录告警的日志记录器。
        :param error_label: 写入失败日志中的前缀说明。
        """

        self.path = Path(path)
        self.throttle = max(0.0, float(throttle))
        self._defer_first = bool(defer_first)
        self.indent = indent
        self._clock = clock
        self._sleep = sleep or asyncio.sleep
        self._logger = logger or logging.getLogger("botpy._internal.fs")
        self._error_label = error_label
        self._io_lock = asyncio.Lock()
        self._has_pending = False
        self._pending_payload: Any = None
        self._snapshot_provider: Optional[Callable[[], Any]] = None
        self._last_written: Optional[float] = None
        self._worker_task: Optional[asyncio.Task] = None
        self._sleep_task: Optional[asyncio.Task] = None
        self._flush_requested = False
        self._cancel_requested = False

    async def schedule(
        self,
        payload: Any = None,
        *,
        snapshot_provider: Optional[Callable[[], Any]] = None,
        raise_on_error: bool = False,
    ) -> None:
        """记录待写入数据并按节流策略安排持久化。

        可传入已构造的 ``payload``，或传入 ``snapshot_provider`` 回调函数，
        由后台任务在实际写入前按需生成最新快照。

        :param payload: 待写入的 JSON 数据。
        :param snapshot_provider: 返回最新快照（返回 ``None`` 表示跳过写入）的同步或异步回调函数。
        :param raise_on_error: 当 ``throttle == 0`` 立即写入失败时是否向上抛出异常。
        """

        self._cancel_requested = False
        self._has_pending = True
        if snapshot_provider is not None:
            self._snapshot_provider = snapshot_provider
            self._pending_payload = None
        else:
            self._pending_payload = payload
            self._snapshot_provider = None

        if self.throttle == 0:
            await self.flush(raise_on_error=raise_on_error)
            return

        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._run_worker())

    async def flush(self, *, raise_on_error: bool = False) -> None:
        """立即唤醒等待中的后台任务并完成全部待写入数据的持久化。

        :param raise_on_error: 写入失败时是否向上抛出异常，默认记录告警后返回。
        """

        self._flush_requested = True
        try:
            sleep_task = self._sleep_task
            if sleep_task is not None and not sleep_task.done():
                sleep_task.cancel()

            worker = self._worker_task
            if worker is not None and worker is not asyncio.current_task():
                await asyncio.gather(worker, return_exceptions=True)

            while self._has_pending and not self._cancel_requested:
                ok = await self._write_once(raise_on_error=raise_on_error)
                if not ok:
                    break
        finally:
            self._flush_requested = False

    async def cancel(self) -> None:
        """取消未执行的节流等待并等待正在执行的磁盘写入结束。"""

        self._cancel_requested = True
        self._has_pending = False
        self._pending_payload = None
        self._snapshot_provider = None

        sleep_task = self._sleep_task
        if sleep_task is not None and not sleep_task.done():
            sleep_task.cancel()

        worker = self._worker_task
        if worker is not None and worker is not asyncio.current_task():
            await asyncio.gather(worker, return_exceptions=True)

        async with self._io_lock:
            self._last_written = None
            self._cancel_requested = False

    async def close(self) -> None:
        """写入全部待保存数据并结束后台任务。"""

        await self.flush()

    async def _run_worker(self) -> None:
        current = asyncio.current_task()
        try:
            while self._has_pending and not self._cancel_requested and not self._flush_requested:
                delay = self._remaining_delay()
                if delay > 0:
                    sleep_task = asyncio.create_task(self._sleep(delay))
                    self._sleep_task = sleep_task
                    try:
                        await sleep_task
                    except asyncio.CancelledError:
                        if self._cancel_requested or self._flush_requested:
                            return
                        return
                    finally:
                        if self._sleep_task is sleep_task:
                            self._sleep_task = None
                if self._cancel_requested or self._flush_requested:
                    return
                ok = await self._write_once(raise_on_error=False)
                if not ok:
                    return
        except asyncio.CancelledError:
            return
        finally:
            if self._worker_task is current:
                self._worker_task = None

    def _remaining_delay(self) -> float:
        if self._last_written is None:
            return self.throttle if self._defer_first else 0.0
        elapsed = self._clock() - self._last_written
        if elapsed < 0:
            return self.throttle
        return max(0.0, self.throttle - elapsed)

    async def _write_once(self, *, raise_on_error: bool) -> bool:
        async with self._io_lock:
            if not self._has_pending or self._cancel_requested:
                return True
            provider = self._snapshot_provider
            payload = self._pending_payload
            self._has_pending = False
            self._pending_payload = None

            if provider is not None:
                payload = await maybe_await(provider())
                if payload is None:
                    return True

            try:
                await asyncio.to_thread(
                    atomic_write_json,
                    self.path,
                    payload,
                    indent=self.indent,
                )
            except (OSError, TypeError, ValueError) as exc:
                self._logger.warning("[botpy] %s：%s", self._error_label, exc)
                if not self._has_pending and not self._cancel_requested:
                    self._has_pending = True
                    if provider is None:
                        self._pending_payload = payload
                if raise_on_error:
                    raise
                return False

            self._last_written = self._clock()
            return True
