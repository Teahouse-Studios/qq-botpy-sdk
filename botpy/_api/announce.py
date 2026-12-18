# -*- coding: utf-8 -*-
from typing import List
import warnings

from ..http import Route
from ..types import announce


class AnnounceAPIMixin:
    """频道公告相关接口（已下线，保留历史兼容）。"""

    async def create_announce(self, guild_id: str, channel_id: str, message_id: str) -> announce.Announce:
        """创建消息类型的频道公告（已下线，仅为历史兼容保留）。

        平台已下线 ``POST /guilds/{guild_id}/announces`` 接口，该方法仅保留历史定义以维持兼容。

        :param guild_id: 频道 ID。
        :param channel_id: 公告消息所在子频道 ID。
        :param message_id: 设为公告的消息 ID。
        :return: 频道公告字典数据。
        """

        warnings.warn(
            "POST /guilds/{guild_id}/announces 频道公告接口已下线，该方法仅为历史兼容保留。",
            DeprecationWarning,
            stacklevel=2,
        )
        payload = {"channel_id": channel_id, "message_id": message_id}
        route = Route("POST", "/guilds/{guild_id}/announces", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def create_recommend_announce(
        self, guild_id: str, announces_type: announce.AnnouncesType, recommend_channels: List[announce.RecommendChannel]
    ) -> announce.Announce:
        """创建推荐子频道类型的频道公告（已下线，仅为历史兼容保留）。

        平台已下线 ``POST /guilds/{guild_id}/announces`` 接口，该方法仅保留历史定义以维持兼容。

        :param guild_id: 频道 ID。
        :param announces_type: 公告类别枚举值。
        :param recommend_channels: 推荐子频道列表。
        :return: 频道公告字典数据。
        """

        warnings.warn(
            "POST /guilds/{guild_id}/announces 频道公告接口已下线，该方法仅为历史兼容保留。",
            DeprecationWarning,
            stacklevel=2,
        )
        payload = {"announces_type": int(announces_type), "recommend_channels": recommend_channels}
        route = Route("POST", "/guilds/{guild_id}/announces", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def delete_announce(self, guild_id: str, message_id: str = "all") -> str:
        """删除频道公告（已下线，仅为历史兼容保留）。

        平台已下线 ``DELETE /guilds/{guild_id}/announces/{message_id}`` 接口，该方法仅保留历史定义以维持兼容。

        :param guild_id: 频道 ID。
        :param message_id: 要删除的公告消息 ID，传入 ``all`` 时跳过消息 ID 校验。
        :return: 删除成功时返回 ``None``。
        """

        warnings.warn(
            "DELETE /guilds/{guild_id}/announces/{message_id} 频道公告接口已下线，该方法仅为历史兼容保留。",
            DeprecationWarning,
            stacklevel=2,
        )
        route = Route("DELETE", "/guilds/{guild_id}/announces/{message_id}", guild_id=guild_id, message_id=message_id)
        return await self._http.request(route)
