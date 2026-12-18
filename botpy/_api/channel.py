# -*- coding: utf-8 -*-
from enum import Enum
from typing import List

from ..flags import Permission
from ..http import Route
from ..types import audio, channel, user


_CREATE_CHANNEL_VALID_KEYS = (
    "position",
    "parent_id",
    "private_type",
    "private_user_ids",
    "speak_permission",
    "application_id",
)


class ChannelAPIMixin:
    """子频道管理、子频道权限与语音控制相关接口。"""

    async def get_voice_members(self, channel_id: str) -> List[user.Member]:
        """获取语音子频道中的成员列表。

        仅私域机器人可用，开通权限后需要将机器人移出频道并重新添加才能生效。

        :param channel_id: 语音子频道 ID，传入非语音子频道时平台返回 HTTP 400。
        :return: 成员字典数据列表。
        """

        route = Route("GET", "/channels/{channel_id}/voice/members", channel_id=channel_id)
        return await self._http.request(route)

    async def get_channel(self, channel_id: str) -> channel.ChannelPayload:
        """获取子频道信息。

        :param channel_id: 子频道 ID。
        :return: 子频道字典数据。
        """

        route = Route("GET", "/channels/{channel_id}", channel_id=channel_id)
        return await self._http.request(route)

    async def get_channels(self, guild_id: str) -> List[channel.ChannelPayload]:
        """获取频道下的子频道列表。

        :param guild_id: 频道 ID。
        :return: 子频道字典数据列表。
        """

        route = Route("GET", "/guilds/{guild_id}/channels", guild_id=guild_id)
        return await self._http.request(route)

    async def create_channel(
        self, guild_id: str, name: str, type: channel.ChannelType, sub_type: channel.ChannelSubType, **fields
    ) -> channel.ChannelPayload:
        """创建子频道。

        可选关键字参数包括 ``position``（排序值）、``parent_id``（分组 ID）、``private_type``（私密类型）、
        ``private_user_ids``（私密成员 ID 列表）、``speak_permission``（发言权限）和
        ``application_id``（应用子频道 AppID）。

        :param guild_id: 频道 ID。
        :param name: 子频道名称。
        :param type: 子频道类型。
        :param sub_type: 子频道子类型。
        :return: 创建后的子频道字典数据。
        """

        payload = {
            "name": name,
            "type": int(type),
            "subtype": int(sub_type),
        }
        # 仅过滤值为 None 的可选字段，保留合法的 0 值（例如 position=0、private_type=0）。
        payload.update(
            {
                key: int(value) if isinstance(value, Enum) else value
                for key, value in fields.items()
                if key in _CREATE_CHANNEL_VALID_KEYS and value is not None
            }
        )
        route = Route("POST", "/guilds/{guild_id}/channels", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def update_channel(self, channel_id: str, **fields) -> channel.ChannelPayload:
        """更新子频道信息。

        可选关键字参数包括 ``name``（名称）、``position``（排序值）、``parent_id``（分组 ID）、
        ``private_type``（私密类型）和 ``speak_permission``（发言权限）。

        :param channel_id: 要修改的子频道 ID。
        :return: 更新后的子频道字典数据。
        """

        route = Route("PATCH", "/channels/{channel_id}", channel_id=channel_id)
        return await self._http.request(route, json=fields)

    async def delete_channel(self, channel_id: str) -> channel.ChannelPayload:
        """删除子频道。

        :param channel_id: 要删除的子频道 ID。
        :return: 被删除的子频道字典数据。
        """

        route = Route("DELETE", "/channels/{channel_id}", channel_id=channel_id)
        return await self._http.request(route)

    async def get_channel_user_permissions(self, channel_id: str, user_id: str) -> channel.ChannelPermissions:
        """获取指定用户在子频道中的权限。

        :param channel_id: 子频道 ID。
        :param user_id: 用户 ID。
        :return: 子频道权限字典数据。
        """

        route = Route(
            "GET",
            "/channels/{channel_id}/members/{user_id}/permissions",
            channel_id=channel_id,
            user_id=user_id,
        )
        return await self._http.request(route)

    async def update_channel_user_permissions(
        self, channel_id: str, user_id: str, add: Permission = None, remove: Permission = None
    ) -> str:
        """修改指定用户在子频道中的权限。

        :param channel_id: 子频道 ID。
        :param user_id: 目标用户 ID。
        :param add: 要授予的权限，例如 ``Permission(view_permission=True)``。
        :param remove: 要移除的权限，例如 ``Permission(view_permission=True, manager_permission=True)``。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        payload = {"add": str(add.value) if add else None, "remove": str(remove.value) if remove else None}
        route = Route(
            "PUT",
            "/channels/{channel_id}/members/{user_id}/permissions",
            channel_id=channel_id,
            user_id=user_id,
        )
        return await self._http.request(route, json=payload)

    async def get_channel_role_permissions(self, channel_id: str, role_id: str) -> channel.ChannelPermissions:
        """获取指定身份组在子频道中的权限。

        :param channel_id: 子频道 ID。
        :param role_id: 身份组 ID。
        :return: 子频道权限字典数据。
        """

        route = Route(
            "GET",
            "/channels/{channel_id}/roles/{role_id}/permissions",
            channel_id=channel_id,
            role_id=role_id,
        )
        return await self._http.request(route)

    async def update_channel_role_permissions(
        self, channel_id: str, role_id: str, add: Permission = None, remove: Permission = None
    ) -> str:
        """修改指定身份组在子频道中的权限。

        :param channel_id: 子频道 ID。
        :param role_id: 身份组 ID。
        :param add: 要授予的权限，例如 ``Permission(view_permission=True)``。
        :param remove: 要移除的权限，例如 ``Permission(view_permission=True, speak_permission=True)``。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        payload = {"add": str(add.value) if add else None, "remove": str(remove.value) if remove else None}
        route = Route(
            "PUT",
            "/channels/{channel_id}/roles/{role_id}/permissions",
            channel_id=channel_id,
            role_id=role_id,
        )
        return await self._http.request(route, json=payload)

    async def update_audio(self, channel_id: str, audio_control: audio.AudioControl) -> str:
        """控制语音子频道中的音频播放，仅音频类机器人申请权限后可用。

        :param channel_id: 语音子频道 ID。
        :param audio_control: ``audio.AudioControl`` 字典数据。
        :return: 响应字符串。
        """

        route = Route("POST", "/channels/{channel_id}/audio", channel_id=channel_id)
        return await self._http.request(route, json=audio_control)

    async def on_microphone(self, channel_id) -> str:
        """控制机器人在指定语音子频道上麦，仅音频类机器人申请权限后可用。

        :param channel_id: 语音子频道 ID。
        :return: 成功执行时返回空字符串或 ``None``。
        """

        route = Route("PUT", "/channels/{channel_id}/mic", channel_id=channel_id)
        return await self._http.request(route)

    async def off_microphone(self, channel_id) -> str:
        """控制机器人在指定语音子频道下麦，仅音频类机器人申请权限后可用。

        :param channel_id: 语音子频道 ID。
        :return: 成功执行时返回空字符串或 ``None``。
        """

        route = Route("DELETE", "/channels/{channel_id}/mic", channel_id=channel_id)
        return await self._http.request(route)
