# -*- coding: utf-8 -*-
"""SDK 日志初始化与 Loguru 桥接辅助函数。

导入该模块仅向 ``botpy`` 根日志记录器挂载 :class:`logging.NullHandler`。
需要启用控制台、文件或 Loguru 输出时，请调用 :func:`configure_logging` 或 :func:`configure_loguru`。
"""

import inspect
import json
import logging
import logging.config
import os
import sys
from logging.handlers import TimedRotatingFileHandler
from typing import Any, Dict, List, Optional, Union

DEFAULT_LOGGER_NAME = "botpy"

DEFAULT_PRINT_FORMAT = "\033[1;33m[%(levelname)s]\t(%(filename)s:%(lineno)s)%(funcName)s\t\033[0m%(message)s"
DEFAULT_FILE_FORMAT = "%(asctime)s\t[%(levelname)s]\t(%(filename)s:%(lineno)s)%(funcName)s\t%(message)s"

DEFAULT_FILE_HANDLER: Dict[str, Any] = {
    "handler": TimedRotatingFileHandler,
    "format": DEFAULT_FILE_FORMAT,
    "level": logging.DEBUG,
    "when": "D",
    "backupCount": 7,
    "encoding": "utf-8",
    # 相对路径在实例化日志处理器时按当前工作目录解析，并将 %(name)s 替换为日志记录器名称。
    "filename": "%(name)s.log",
}

logs: Dict[str, logging.Logger] = {}
_ext_handlers: List[Dict[str, Any]] = []

_LOG_RECORD_FIELDS = frozenset(logging.makeLogRecord({}).__dict__)
_LOGGING_FILENAMES = frozenset({__file__, logging.__file__})

_root_sdk_logger = logging.getLogger(DEFAULT_LOGGER_NAME)
if not any(isinstance(handler, logging.NullHandler) for handler in _root_sdk_logger.handlers):
    _root_sdk_logger.addHandler(logging.NullHandler())


class LoguruHandler(logging.Handler):
    """将标准库日志记录转发至 Loguru，按需加载 ``loguru`` 包。"""

    def __init__(self, loguru_logger: Any = None, level: int = logging.NOTSET) -> None:
        super().__init__(level=level)
        if loguru_logger is None:
            try:
                from loguru import logger as loguru_logger
            except ImportError as exc:
                raise RuntimeError("未安装 loguru，请先执行 pip install loguru 安装") from exc
        self.loguru_logger = loguru_logger

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level = self.loguru_logger.level(record.levelname).name
        except (AttributeError, ValueError, TypeError):
            level = record.levelno

        getframe = getattr(sys, "_getframe", None)
        frame = getframe(1) if callable(getframe) else inspect.currentframe()
        depth = 1 if callable(getframe) else 0
        while frame is not None and frame.f_code.co_filename in _LOGGING_FILENAMES:
            frame = frame.f_back
            depth += 1

        extra = {
            key: value
            for key, value in record.__dict__.items()
            if key not in _LOG_RECORD_FIELDS and key not in {"message", "asctime"}
        }
        extra.setdefault("stdlib_logger", record.name)
        target = self.loguru_logger.bind(**extra) if hasattr(self.loguru_logger, "bind") else self.loguru_logger
        target.opt(depth=depth, exception=record.exc_info).log(level, record.getMessage())


def configure_loguru(
    loguru_logger: Any = None,
    *,
    logger_name: Optional[str] = DEFAULT_LOGGER_NAME,
    level: int = logging.DEBUG,
    remove_handlers: bool = True,
    propagate: bool = False,
) -> LoguruHandler:
    """将 ``botpy`` 或根标准库日志记录器转发至 Loguru。

    传入 ``logger_name="botpy"`` 时仅接管 SDK 日志，传入 ``None`` 时接管根日志记录器。
    Loguru 的 sink、格式、轮转与异步队列仍由调用方自行配置。
    """

    target_logger = logging.getLogger(logger_name) if logger_name else logging.getLogger()
    if remove_handlers:
        for handler in tuple(target_logger.handlers):
            target_logger.removeHandler(handler)
            handler.close()
        if logger_name == DEFAULT_LOGGER_NAME:
            _ext_handlers.clear()

    handler = LoguruHandler(loguru_logger, level=level)
    target_logger.addHandler(handler)
    target_logger.setLevel(level)
    target_logger.propagate = propagate if logger_name else False
    if logger_name:
        logs[logger_name] = target_logger
    return handler


def get_handler(handler: Dict[str, Any], name: str = DEFAULT_LOGGER_NAME) -> logging.Handler:
    """将日志处理器配置字典实例化为日志处理器。

    :param handler: 处理器配置字典。
    :param name: 动态文件路径参数，用于填充 ``filename`` 中的名称占位符。
    :return: 实例化后的日志处理器。
    """

    handler_config = handler.copy()
    if "filename" in handler_config:
        formatted_path = handler_config["filename"] % {"name": name}
        if not os.path.isabs(formatted_path):
            formatted_path = os.path.join(os.getcwd(), formatted_path)
        handler_config["filename"] = formatted_path

    level = handler_config.pop("level", None) or logging.DEBUG
    log_format = handler_config.pop("format", None) or DEFAULT_FILE_FORMAT

    handler_cls = handler_config.pop("handler")
    instance = handler_cls(**handler_config)
    instance.setLevel(level)
    instance.setFormatter(logging.Formatter(log_format))
    return instance


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """获取并缓存指定名称的标准库日志记录器。

    :param name: 日志记录器名称，省略时使用 ``botpy``。
    :return: 对应的 :class:`logging.Logger` 实例。
    """

    logger_name = name or DEFAULT_LOGGER_NAME
    if logger_name in logs:
        return logs[logger_name]

    logger = logging.getLogger(logger_name)
    if _ext_handlers:
        for handler_config in _ext_handlers:
            logger.addHandler(get_handler(handler_config, logger_name))

    logs[logger_name] = logger
    return logger


def configure_logging(
    config: Optional[Union[str, dict]] = None,
    _format: Optional[str] = None,
    level: Optional[int] = None,
    bot_log: Optional[bool] = True,
    ext_handlers: Union[dict, List[dict], bool, None] = False,
    force: bool = False,
) -> None:
    """按需初始化或修改 SDK 日志配置。

    :param config: 日志配置字典或配置文件路径（支持 JSON、YAML 与 INI 格式）。
    :param _format: 传给 ``logging.basicConfig`` 的日志格式字符串。
    :param level: SDK 日志记录器的日志级别。
    :param bot_log: 是否启用机器人日志。``True`` 表示启用，``None`` 表示清理扩展处理器，``False`` 表示同时停用向上传播。
    :param ext_handlers: 额外的日志处理器配置，格式参见 ``DEFAULT_FILE_HANDLER``。
        默认为 ``False``，传入 ``True`` 时启用默认轮转文件处理器。
    :param force: 是否在 ``_ext_handlers`` 非空时强制继续追加处理器，避免多次初始化重复添加。
    """

    if config is not None:
        if isinstance(config, dict):
            logging.config.dictConfig(config)
        elif config.endswith(".json"):
            with open(config, encoding="utf-8") as file:
                loaded_config = json.load(file)
                logging.config.dictConfig(loaded_config)
        elif config.endswith((".yaml", ".yml")):
            try:
                import yaml
            except ImportError as exc:
                raise RuntimeError("加载 YAML 日志配置需要安装 PyYAML，请先执行 pip install PyYAML 安装") from exc
            with open(config, encoding="utf-8") as file:
                loaded_config = yaml.safe_load(file)
                logging.config.dictConfig(loaded_config)
        else:
            # 保留已初始化的外部日志记录器配置，参见 Python 标准库 fileConfig() 文档。
            logging.config.fileConfig(config, disable_existing_loggers=False)

    if _format is not None:
        logging.basicConfig(format=_format, force=True)

    if level is not None:
        logging.getLogger(DEFAULT_LOGGER_NAME).setLevel(level)
        for logger in logs.values():
            logger.setLevel(level)

    if not bot_log:
        logger = logging.getLogger(DEFAULT_LOGGER_NAME)
        if bot_log is False:
            logger.propagate = False
        logs.pop(DEFAULT_LOGGER_NAME, None)

        for handler in tuple(logger.handlers):
            if isinstance(handler, logging.NullHandler):
                continue
            logger.removeHandler(handler)
            handler.close()
        if not any(isinstance(handler, logging.NullHandler) for handler in logger.handlers):
            logger.addHandler(logging.NullHandler())

    if ext_handlers and (not _ext_handlers or force):
        if ext_handlers is True:
            handler_configs: List[Dict[str, Any]] = [DEFAULT_FILE_HANDLER]
        elif isinstance(ext_handlers, list):
            handler_configs = list(ext_handlers)
        else:
            handler_configs = [ext_handlers]

        _ext_handlers.extend(handler_configs)
        if DEFAULT_LOGGER_NAME not in logs:
            logs[DEFAULT_LOGGER_NAME] = logging.getLogger(DEFAULT_LOGGER_NAME)

        for name, logger in logs.items():
            for handler_config in handler_configs:
                logger.addHandler(get_handler(handler_config, name))


__all__ = (
    "DEFAULT_FILE_FORMAT",
    "DEFAULT_FILE_HANDLER",
    "DEFAULT_LOGGER_NAME",
    "DEFAULT_PRINT_FORMAT",
    "LoguruHandler",
    "configure_logging",
    "configure_loguru",
    "get_handler",
    "get_logger",
    "logs",
)
