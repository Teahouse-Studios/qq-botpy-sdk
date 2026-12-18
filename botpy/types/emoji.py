# -*- coding: utf-8 -*-
from typing import Literal, TypedDict

# 表情类型取值分别为 1（系统表情）、2（Emoji 表情）。
EmojiType = Literal[1, 2]


class Emoji(TypedDict):
    id: str
    type: EmojiType
