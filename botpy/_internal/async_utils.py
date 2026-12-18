import inspect
from typing import Any


async def maybe_await(value: Any) -> Any:
    """在值为可等待对象时等待其完成，否则原样返回。

    :param value: 同步返回值或可等待对象。
    :return: 解析后的结果值。
    """

    return await value if inspect.isawaitable(value) else value
