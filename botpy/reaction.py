from typing import TYPE_CHECKING, Any

from .types import reaction

if TYPE_CHECKING:
    from .api import BotAPI


class Reaction:
    __slots__ = (
        "_api",
        "user_id",
        "channel_id",
        "guild_id",
        "emoji",
        "target",
        "event_id",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: reaction.Reaction):
        self._api = api

        self.user_id = data.get("user_id", None)
        self.channel_id = data.get("channel_id", None)
        self.guild_id = data.get("guild_id", None)
        self.emoji = self._Emoji(data.get("emoji", {}))
        self.target = self._Target(data.get("target", {}))
        self.event_id = event_id

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})

    class _Emoji:
        def __init__(self, data):
            self.id = data.get("id", None)
            self.type = data.get("type", None)

        def __repr__(self):
            return str(self.__dict__)

    class _Target:
        def __init__(self, data):
            self.id = data.get("id", None)
            self.type = data.get("type", None)  # 目标类型取值包括 0（消息）、1（帖子）、2（评论）和 3（回复）。

        def __repr__(self):
            return str(self.__dict__)
