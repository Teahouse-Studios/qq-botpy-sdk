from typing import TYPE_CHECKING, Any

from .types import audio

if TYPE_CHECKING:
    from .api import BotAPI


class Audio:
    __slots__ = (
        "_api",
        "channel_id",
        "guild_id",
        "audio_url",
        "text",
        "event_id",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: audio.AudioAction):
        self._api = api

        self.channel_id = data.get("channel_id", None)
        self.guild_id = data.get("guild_id", None)
        self.audio_url = data.get("audio_url", None)
        self.text = data.get("text", None)
        self.event_id = event_id

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})


class PublicAudio:
    __slots__ = (
        "_api",
        "guild_id",
        "channel_id",
        "channel_type",
        "user_id",
    )

    def __init__(self, api: "BotAPI", data: audio.AudioLive):
        self._api = api
        self.guild_id = data.get("guild_id", None)
        self.channel_id = data.get("channel_id", None)
        self.channel_type = data.get("channel_type", None)
        self.user_id = data.get("user_id", None)

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})
