# -*- coding: utf-8 -*-
"""QQ 开放平台机器人 REST API 聚合入口。"""

from ._api import (
    AnnounceAPIMixin,
    ChannelAPIMixin,
    ForumAPIMixin,
    GroupAPIMixin,
    GuildAPIMixin,
    InteractionAPIMixin,
    MediaAPIMixin,
    MenuPanelAPIMixin,
    MessageAPIMixin,
    ScheduleAPIMixin,
    _BaseAPI,
)
from ._api.validation import (  # noqa: F401
    validate_menu as _validate_menu,
    validate_panel as _validate_panel,
    validate_panel_scope as _validate_panel_scope,
)
from .http import BotHttp, Route


class BotAPI(
    GuildAPIMixin,
    ChannelAPIMixin,
    MessageAPIMixin,
    InteractionAPIMixin,
    AnnounceAPIMixin,
    ScheduleAPIMixin,
    ForumAPIMixin,
    MenuPanelAPIMixin,
    GroupAPIMixin,
    MediaAPIMixin,
    _BaseAPI,
):
    """QQ 开放平台机器人 REST API 异步封装类。

    - 可通过 ``Client`` 实例的 ``self.api`` 属性调用各接口。
    - 可通过 ``Client(timeout=5)`` 设置请求超时时间。
    - 返回的自定义结构均为字典数据，并通过 ``TypedDict`` 提供类型提示。
    """


__all__ = ("BotAPI", "BotHttp", "Route")
