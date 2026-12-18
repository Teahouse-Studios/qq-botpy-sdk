from typing import TYPE_CHECKING, Any, Mapping

from .types import interaction

if TYPE_CHECKING:
    from .api import BotAPI


class Interaction:
    __slots__ = (
        "_api",
        "id",
        "application_id",
        "type",
        "scene",
        "chat_type",
        "event_id",
        "data",
        "guild_id",
        "channel_id",
        "user_openid",
        "group_openid",
        "group_member_openid",
        "timestamp",
        "version",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: interaction.InteractionPayload):
        self._api = api
        data = data if isinstance(data, Mapping) else {}

        self.id = data.get("id", None)
        self.type = data.get("type", None)
        self.scene = data.get("scene", None)
        self.chat_type = data.get("chat_type", None)
        self.application_id = data.get("application_id", None)
        self.event_id = event_id
        self.data = self._Data(data.get("data") or {})
        self.guild_id = data.get("guild_id", None)
        self.channel_id = data.get("channel_id", None)
        self.user_openid = data.get("user_openid", None)
        self.group_openid = data.get("group_openid", None)
        self.group_member_openid = data.get("group_member_openid", None)
        self.timestamp = data.get("timestamp", None)
        self.version = data.get("version", None)

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})

    async def acknowledge(self, code: int = 0, data=None):
        """向平台确认本次交互处理结果。"""

        if not self.id:
            raise ValueError("确认交互结果需要提供 interaction id")
        return await self._api.on_interaction_result(self.id, code, data)

    class _Data:
        def __init__(self, data):
            data = data if isinstance(data, Mapping) else {}
            self.type = data.get("type", None)
            self.resolved = Interaction._Resolved(data.get("resolved") or {})

        def __repr__(self):
            return str(self.__dict__)

    class _Resolved:
        def __init__(self, data):
            data = data if isinstance(data, Mapping) else {}
            self.button_id = data.get("button_id", None)
            self.button_data = data.get("button_data", None)
            self.message_id = data.get("message_id", None)
            self.user_id = data.get("user_id", None)
            self.feature_id = data.get("feature_id", None)

        def __repr__(self):
            return str(self.__dict__)
