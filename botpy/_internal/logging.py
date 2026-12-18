import logging


def get_logger(name: str = "botpy") -> logging.Logger:
    """返回指定名称的标准库日志记录器。

    :param name: 日志记录器名称，默认为 ``"botpy"``。
    :return: 对应的 ``logging.Logger`` 实例。
    """

    return logging.getLogger(name)
