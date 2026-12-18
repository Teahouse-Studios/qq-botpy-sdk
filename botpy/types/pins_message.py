# -*- coding: utf-8 -*-
from typing import List, TypedDict


class PinsMessage(TypedDict):
    guild_id: str
    channel_id: str
    message_ids: List[str]
