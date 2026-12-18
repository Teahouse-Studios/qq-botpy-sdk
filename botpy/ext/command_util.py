# -*- coding: utf-8 -*-
from functools import wraps
import warnings

from botpy.message import BaseMessage


class Commands:
    """已弃用的旧版子串命令匹配装饰器，请改用 ``botpy.middleware.SlashCommandRouter``。

    :param args: 需要匹配的命令字符串元组。
    """

    def __init__(self, *args):
        warnings.warn(
            "botpy.ext.command_util.Commands 已弃用，请迁移至 botpy.middleware.SlashCommandRouter。",
            DeprecationWarning,
            stacklevel=2,
        )
        self.commands = args

    def __call__(self, func):
        @wraps(func)
        async def decorated(*args, **kwargs):
            message: BaseMessage = kwargs["message"]
            for command in self.commands:
                if command in message.content:
                    params = message.content.split(command)[1].strip()
                    kwargs["params"] = params
                    return await func(*args, **kwargs)
            return False

        return decorated
