# -*- coding: utf-8 -*-
"""APScheduler 定时任务扩展。

该模块仅在调用 :func:`create_scheduler` 时创建异步调度器实例，
由调用方在异步事件循环运行后手动调用 ``start()`` 启动。
"""

from typing import Any, Optional
import warnings

from botpy._internal.logging import get_logger

__all__ = ["create_scheduler", "scheduler"]

_log = get_logger("botpy.ext.cog_apscheduler")
_default_scheduler: Any = None


def create_scheduler(*, timezone: Optional[str] = "Asia/Shanghai", **kwargs: Any) -> Any:
    """创建并返回未启动的 ``AsyncIOScheduler`` 实例。

    调用方应在异步事件循环运行后手动调用 ``scheduler.start()``。

    :param timezone: 调度器时区名称，默认为 ``"Asia/Shanghai"``。
    :param kwargs: 传递给 ``AsyncIOScheduler`` 的附加配置参数。
    :return: 新创建的 ``AsyncIOScheduler`` 实例。
    :raises ImportError: 当运行环境未安装 ``APScheduler`` 可选依赖时抛出。
    """

    try:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
    except ImportError as exc:
        raise ImportError(
            "使用定时任务扩展需要安装 APScheduler，请执行 `pip install 'qq-botpy-sdk[scheduler]'`。"
        ) from exc

    options = dict(kwargs)
    if timezone is not None and "timezone" not in options:
        options["timezone"] = timezone
    instance = AsyncIOScheduler(**options)
    _log.debug("[botpy] 已创建 APScheduler 定时任务调度器")
    return instance


def __getattr__(name: str) -> Any:
    global _default_scheduler
    if name == "scheduler":
        warnings.warn(
            "botpy.ext.cog_apscheduler.scheduler 已弃用，请改用 create_scheduler() 并在异步上下文中手动调用 start()。",
            DeprecationWarning,
            stacklevel=2,
        )
        if _default_scheduler is None:
            _default_scheduler = create_scheduler()
        return _default_scheduler
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
