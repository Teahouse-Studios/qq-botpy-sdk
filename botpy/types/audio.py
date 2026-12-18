# -*- coding: utf-8 -*-
from typing import TypedDict, Literal


# 音频播放状态取值分别为 0（开始）、1（暂停）、2（继续）、3（停止）。
AudioStatus = Literal[0, 1, 2, 3]

PublicAudioType = Literal[2, 5]

class AudioControl(TypedDict):
    audio_url: str
    text: str
    status: AudioStatus


class AudioAction(TypedDict):
    guild_id: str
    channel_id: str
    audio_url: str
    text: str


class AudioLive(TypedDict):
    guild_id: str
    channel_id: str
    channel_type: PublicAudioType
    user_id: str
