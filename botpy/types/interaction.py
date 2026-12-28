from enum import Enum
from typing import List, TypedDict


class InteractionMessageScene(TypedDict, total=False):
    """互动事件中的消息场景扩展信息。"""

    ext: List[str]


class AuthorizeData(TypedDict, total=False):
    """用户或群授权互动事件中的授权数据。"""

    opt_scene: str
    scope: str


class InteractionDataResolved(TypedDict, total=False):
    """互动事件 ``data.resolved`` 解析字段。"""

    button_data: str
    button_id: str
    user_id: str
    feature_id: str
    message_id: str
    feedback_opt: str
    checked: int
    action: str
    message_scene: InteractionMessageScene
    authorize_data: AuthorizeData


InteractionResolved = InteractionDataResolved


class InteractionData(TypedDict, total=False):
    type: int
    resolved: InteractionDataResolved


class InteractionPayload(TypedDict, total=False):
    id: str
    application_id: str
    type: int
    scene: str
    chat_type: int
    data: InteractionData
    guild_id: str
    channel_id: str
    user_openid: str
    group_openid: str
    group_member_openid: str
    timestamp: str
    version: int


class InteractionType(Enum):
    """``INTERACTION_CREATE`` 事件外层 ``type`` 枚举。"""

    PING = 1
    APPLICATION_COMMAND = 2
    HTTP_PROXY = 10
    INLINE_KEYBOARD = 11
    CALLBACK_COMMAND = 12
    MESSAGE_FEEDBACK = 13

    def __int__(self) -> int:
        return self.value


class InteractionDataType(Enum):
    """``INTERACTION_CREATE`` 事件 ``data.type`` 枚举。"""

    CHAT_INPUT_SEARCH = 9
    HTTP_PROXY = 10
    INLINE_KEYBOARD_BUTTON_CLICK = 11
    CALLBACK_COMMAND = 12
    MESSAGE_FEEDBACK = 13

    def __int__(self) -> int:
        return self.value
