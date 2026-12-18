# -*- coding: utf-8 -*-
from typing import Any, Dict, List, Union

from ..http import Route
from ..types import guild, permission, user
from .validation import validate_required_text


class GuildAPIMixin:
    """频道、身份组、成员、用户信息与接口权限相关接口。"""

    async def get_guild(self, guild_id: str) -> guild.GuildPayload:
        """获取频道信息。

        :param guild_id: 频道 ID。
        :return: 频道信息字典数据。
        """

        route = Route("GET", "/guilds/{guild_id}", guild_id=guild_id)
        return await self._http.request(route)

    async def get_guild_roles(self, guild_id: str) -> guild.GuildRoles:
        """获取频道身份组列表。

        :param guild_id: 频道 ID。
        :return: 频道身份组列表字典数据。
        """

        route = Route("GET", "/guilds/{guild_id}/roles", guild_id=guild_id)
        return await self._http.request(route)

    async def create_guild_role(self, guild_id: str, **fields: Any) -> guild.GuildRole:
        """创建频道身份组。

        可选关键字参数包括 ``name``（名称）、``color``（ARGB 十六进制颜色对应的十进制整数）和
        ``hoist``（是否在成员列表单独展示，0 表示否，1 表示是）。

        :param guild_id: 频道 ID。
        :return: 创建后的身份组字典数据。
        """

        route = Route("POST", "/guilds/{guild_id}/roles", guild_id=guild_id)
        return await self._http.request(route, json=fields)

    async def update_guild_role(self, guild_id: str, role_id: str, **fields: Any) -> guild.GuildRole:
        """修改频道身份组。

        可选关键字参数包括 ``name``（名称）、``color``（ARGB 十六进制颜色对应的十进制整数）和
        ``hoist``（是否在成员列表单独展示，0 表示否，1 表示是）。

        :param guild_id: 频道 ID。
        :param role_id: 要修改的身份组 ID。
        :return: 修改后的身份组字典数据。
        """

        route = Route("PATCH", "/guilds/{guild_id}/roles/{role_id}", guild_id=guild_id, role_id=role_id)
        return await self._http.request(route, json=fields)

    async def delete_guild_role(self, guild_id: str, role_id: str) -> str:
        """删除频道身份组。

        :param guild_id: 频道 ID。
        :param role_id: 身份组 ID。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        route = Route("DELETE", "/guilds/{guild_id}/roles/{role_id}", guild_id=guild_id, role_id=role_id)
        return await self._http.request(route)

    async def create_guild_role_member(
        self,
        guild_id: str,
        role_id: str,
        user_id: str,
        channel_id: str = None,
    ) -> str:
        """增加频道身份组成员。

        :param guild_id: 频道 ID。
        :param role_id: 身份组 ID。
        :param user_id: 要添加的用户 ID。
        :param channel_id: 目标子频道 ID，当身份组 ID 为 5（子频道管理员）时必须指定。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        payload = {"channel": {"id": channel_id}}
        route = Route(
            "PUT",
            "/guilds/{guild_id}/members/{user_id}/roles/{role_id}",
            guild_id=guild_id,
            user_id=user_id,
            role_id=role_id,
        )
        return await self._http.request(route, json=payload)

    async def delete_guild_role_member(self, guild_id: str, role_id: str, user_id: str, channel_id: str = None) -> str:
        """删除频道身份组成员。

        :param guild_id: 频道 ID。
        :param role_id: 身份组 ID。
        :param user_id: 目标用户 ID。
        :param channel_id: 目标子频道 ID，当身份组 ID 为 5（子频道管理员）时必须指定。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        payload = {"channel": {"id": channel_id}}
        route = Route(
            "DELETE",
            "/guilds/{guild_id}/members/{user_id}/roles/{role_id}",
            guild_id=guild_id,
            user_id=user_id,
            role_id=role_id,
        )
        return await self._http.request(route, json=payload)

    async def get_guild_member(self, guild_id: str, user_id: str) -> user.Member:
        """获取频道指定成员信息。

        :param guild_id: 频道 ID。
        :param user_id: 用户 ID。
        :return: 成员字典数据。
        """

        route = Route(
            "GET",
            "/guilds/{guild_id}/members/{user_id}",
            guild_id=guild_id,
            user_id=user_id,
        )
        return await self._http.request(route)

    async def get_delete_member(
        self,
        guild_id: str,
        user_id: str,
        add_blacklist: bool = False,
        delete_history_msg_days: int = 0,
    ) -> str:
        """移除频道成员。

        :param guild_id: 频道 ID。
        :param user_id: 用户 ID。
        :param add_blacklist: 是否同时加入黑名单。
        :param delete_history_msg_days: 撤回该成员历史消息的天数，仅支持 3、7、15、30、-1（全部）或 0（不撤回）。
        :return: 成功执行时返回空字符串或 ``None``。
        """

        # 平台仅支持固定撤回天数，其余取值统一回退为 0（不撤回）。
        if delete_history_msg_days not in (3, 7, 15, 30, 0, -1):
            delete_history_msg_days = 0
        payload = {"add_blacklist": add_blacklist, "delete_history_msg_days": delete_history_msg_days}
        route = Route(
            "DELETE",
            "/guilds/{guild_id}/members/{user_id}",
            guild_id=guild_id,
            user_id=user_id,
        )
        return await self._http.request(route, json=payload)

    async def get_guild_members(self, guild_id: str, after: str = "0", limit: int = 1) -> List[user.Member]:
        """分页获取频道成员列表，仅私域机器人可在管理端申请使用。

        :param guild_id: 频道 ID。
        :param after: 上一批成员中最后一个用户的 ID，首次请求传入 ``"0"``，默认为 ``"0"``。
        :param limit: 分页大小，取值范围为 1 到 400，默认为 1。
        :return: 成员字典数据列表。
        """

        params = {"after": after, "limit": limit}
        route = Route("GET", "/guilds/{guild_id}/members", guild_id=guild_id)
        return await self._http.request(route, params=params)

    async def get_guild_role_members(
        self, guild_id: str, role_id: str, start_index: str = "0", limit: int = 1
    ) -> Dict[str, Union[List[user.Member], str]]:
        """分页获取频道身份组成员列表，仅私域机器人可在管理端申请使用。

        :param guild_id: 频道 ID。
        :param role_id: 身份组 ID。
        :param start_index: 上一次响应中的 ``next`` 游标，首次请求传入 ``"0"``，默认为 ``"0"``。
        :param limit: 分页大小，取值范围为 1 到 400，默认为 1。
        :return: 包含成员列表与分页游标的字典数据。
        """

        params = {"start_index": start_index, "limit": limit}
        route = Route(
            "GET",
            "/guilds/{guild_id}/roles/{role_id}/members",
            guild_id=guild_id,
            role_id=role_id,
        )
        return await self._http.request(route, params=params)

    async def me(self) -> user.User:
        """获取当前机器人的用户信息。

        :return: 用户字典数据。
        """

        route = Route("GET", "/users/@me")
        return await self._http.request(route)

    async def get_user_info(self, user_openid: str) -> user.UserInfo:
        """获取指定用户的基本信息。

        ``union_openid`` 仅在用户绑定第三方应用时返回，``allow_proactive_msg`` 表示用户是否接受主动消息。

        :param user_openid: 用户 OpenID。
        :return: 用户基本信息字典数据。
        """

        validate_required_text(user_openid, "user_openid")
        route = Route("GET", "/v2/users/{user_openid}/info", user_openid=user_openid)
        return await self._http.request(route)

    async def me_guilds(self, guild_id: str = None, limit: int = 100, desc: bool = False) -> List[guild.GuildPayload]:
        """分页获取当前机器人已加入的频道列表。

        :param guild_id: 翻页起始频道 ID。
        :param limit: 返回的最大频道数量（1 到 100），默认为 100。
        :param desc: 为 ``True`` 时向前翻页并降序返回，默认为 ``False``。
        :return: 频道字典数据列表。
        """

        params = {"limit": limit}
        if desc and guild_id:
            params["before"] = guild_id
        elif guild_id:
            params["after"] = guild_id
        route = Route("GET", "/users/@me/guilds")
        return await self._http.request(route, params=params)

    async def mute_all(self, guild_id: str, mute_end_timestamp: str = None, mute_seconds: str = None) -> str:
        """对频道内的全体非管理员成员设置禁止发言，要求机器人具备管理员权限。

        :param guild_id: 目标频道 ID。
        :param mute_end_timestamp: 解除禁止发言的 Unix 毫秒时间戳。
        :param mute_seconds: 禁止发言时长（秒），与 ``mute_end_timestamp`` 二选一，同时传入时以后者为准。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        payload = {
            "mute_end_timestamp": mute_end_timestamp,
            "mute_seconds": mute_seconds,
        }
        route = Route("PATCH", "/guilds/{guild_id}/mute", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def cancel_mute_all(self, guild_id: str) -> str:
        """解除频道内全体成员的禁止发言状态。

        :param guild_id: 目标频道 ID。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        payload = {
            "mute_end_timestamp": "0",
            "mute_seconds": "0",
        }
        route = Route("PATCH", "/guilds/{guild_id}/mute", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def mute_member(
        self, guild_id: str, user_id: str, mute_end_timestamp: str = None, mute_seconds: str = None
    ) -> str:
        """对频道内的指定非管理员成员设置禁止发言，要求机器人具备管理员权限。

        :param guild_id: 目标频道 ID。
        :param user_id: 目标成员 ID。
        :param mute_end_timestamp: 解除禁止发言的 Unix 毫秒时间戳。
        :param mute_seconds: 禁止发言时长（秒），与 ``mute_end_timestamp`` 二选一，同时传入时以后者为准。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        payload = {
            "mute_end_timestamp": mute_end_timestamp,
            "mute_seconds": mute_seconds,
        }
        route = Route("PATCH", "/guilds/{guild_id}/members/{user_id}/mute", guild_id=guild_id, user_id=user_id)
        return await self._http.request(route, json=payload)

    async def mute_multi_member(
        self, guild_id: str, user_ids: List[str], mute_end_timestamp: str = None, mute_seconds: str = None
    ) -> str:
        """批量对频道内的多个成员设置禁止发言。

        :param guild_id: 目标频道 ID。
        :param user_ids: 目标用户 ID 列表。
        :param mute_end_timestamp: 解除禁止发言的 Unix 毫秒时间戳。
        :param mute_seconds: 禁止发言时长（秒），与 ``mute_end_timestamp`` 二选一，同时传入时以后者为准。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        payload = {
            "mute_end_timestamp": mute_end_timestamp,
            "mute_seconds": mute_seconds,
            "user_ids": user_ids,
        }
        route = Route("PATCH", "/guilds/{guild_id}/mute", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def cancel_mute_multi_member(self, guild_id: str, user_ids: List[str]) -> str:
        """批量解除频道内多个成员的禁止发言状态。

        :param guild_id: 目标频道 ID。
        :param user_ids: 要解除禁止发言的用户 ID 列表。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        payload = {"mute_end_timestamp": "0", "mute_seconds": "0", "user_ids": user_ids}
        route = Route("PATCH", "/guilds/{guild_id}/mute", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def get_permissions(self, guild_id: str) -> List[permission.APIPermission]:
        """获取机器人在指定频道中可用的接口权限列表。

        :param guild_id: 频道 ID。
        :return: ``APIPermission`` 字典数据列表。
        """

        route = Route("GET", "/guilds/{guild_id}/api_permission", guild_id=guild_id)
        data = await self._http.request(route)
        return data["apis"]

    async def post_permission_demand(
        self, guild_id: str, channel_id: str, api_identify: permission.APIPermissionDemandIdentify, desc: str
    ) -> permission.APIPermissionDemand:
        """创建指向指定频道的接口权限授权链接。

        :param guild_id: 频道 ID。
        :param channel_id: 接收授权请求消息的子频道 ID。
        :param api_identify: 接口权限需求标识。
        :param desc: 权限请求说明。
        :return: ``APIPermissionDemand`` 字典数据。
        """

        payload = {"channel_id": channel_id, "api_identify": api_identify, "desc": desc}
        route = Route("POST", "/guilds/{guild_id}/api_permission/demand", guild_id=guild_id)
        return await self._http.request(route, json=payload)
