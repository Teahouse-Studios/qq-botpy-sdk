# -*- coding: utf-8 -*-

# 异步api

from io import BufferedReader
from collections.abc import Sequence
from typing import Any, Awaitable, Callable, List, Union, BinaryIO, Dict, Mapping, Optional
from urllib.parse import urlsplit

from .flags import Permission
from .http import BotHttp, Route
from .protocol.errors import ApiError, recall_error_from_api_error
from .types import (
    guild,
    user,
    channel,
    message,
    audio,
    announce,
    permission,
    schedule,
    emoji,
    pins_message,
    reaction,
    forum,
    group,
    menu,
    panel,
    media_image,
)

from .types.media_image import MEDIA_IMAGE_CONTENT_TYPES, MEDIA_IMAGE_MAX_SIZE
from .types.inline import normalize_keyboard


def _bounded_list(value: Sequence[Any], name: str, maximum: int) -> List[Any]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        raise TypeError(f"{name} must be a sequence")
    items = list(value)
    if not items:
        raise ValueError(f"{name} must not be empty")
    if len(items) > maximum:
        raise ValueError(f"{name} supports at most {maximum} items")
    return items


def _validate_page_limit(limit: int) -> None:
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")


def _validate_panel_limit(limit: int) -> None:
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    if not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")


def _optional_list(value: Sequence[Any], name: str, maximum: int) -> List[Any]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        raise TypeError(f"{name} must be a sequence")
    items = list(value)
    if len(items) > maximum:
        raise ValueError(f"{name} supports at most {maximum} items")
    return items


def _text_width(value: str) -> int:
    """Count ASCII as one unit and non-ASCII characters as two platform units."""

    return sum(1 if ord(character) < 128 else 2 for character in value)


def _required_text(value: Any, name: str, maximum: Optional[int] = None) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be a non-empty string")
    if maximum is not None and _text_width(value) > maximum:
        raise ValueError(f"{name} must not exceed {maximum} character units")
    return value


def _validate_https_url(value: Any, name: str) -> str:
    url = _required_text(value, name)
    if any(ord(character) < 32 or ord(character) == 127 for character in url):
        raise ValueError(f"{name} must not contain control characters")
    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError(f"{name} must be a valid HTTPS URL")
    return url


def _validate_sub_menu_item(value: Any, index: int) -> Dict[str, Any]:
    name = f"menu.items[].sub_menu_items[{index}]"
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be a mapping")
    item = dict(value)
    _required_text(item.get("name"), f"{name}.name", 14)
    item_type = item.get("type")
    if item_type not in {"send_message", "link"}:
        raise ValueError(f"{name}.type must be 'send_message' or 'link'")
    if item_type == "send_message":
        _required_text(item.get("send_message"), f"{name}.send_message")
    else:
        _validate_https_url(item.get("link"), f"{name}.link")
    return item


def _validate_menu(value: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError("menu must be a mapping")
    result = dict(value)
    if "items" not in result:
        return result
    items = _optional_list(result["items"], "menu.items", 10)
    normalized = []
    for index, raw_item in enumerate(items):
        name = f"menu.items[{index}]"
        if not isinstance(raw_item, Mapping):
            raise TypeError(f"{name} must be a mapping")
        item = dict(raw_item)
        _required_text(item.get("name"), f"{name}.name", 10)
        item_type = item.get("type")
        if item_type not in {"switch", "send_message", "link", "menu"}:
            raise ValueError(f"{name}.type is invalid")
        if item_type == "switch":
            switch = item.get("switch")
            if not isinstance(switch, Mapping):
                raise TypeError(f"{name}.switch must be a mapping")
            _required_text(switch.get("switch_id"), f"{name}.switch.switch_id")
            if not isinstance(switch.get("default"), bool):
                raise TypeError(f"{name}.switch.default must be a bool")
            item["switch"] = dict(switch)
        elif item_type == "send_message":
            _required_text(item.get("send_message"), f"{name}.send_message")
        elif item_type == "link":
            _validate_https_url(item.get("link"), f"{name}.link")
        else:
            sub_items = _bounded_list(item.get("sub_menu_items"), f"{name}.sub_menu_items", 5)
            item["sub_menu_items"] = [
                _validate_sub_menu_item(sub_item, sub_index) for sub_index, sub_item in enumerate(sub_items)
            ]
        normalized.append(item)
    result["items"] = normalized
    return result


def _validate_panel(value: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError("panel must be a mapping")
    result = dict(value)
    if "remark" in result:
        remark = result["remark"]
        if not isinstance(remark, str):
            raise TypeError("panel.remark must be a string")
        if len(remark) > 255:
            raise ValueError("panel.remark must not exceed 255 characters")
    if "version" in result:
        version = result["version"]
        if isinstance(version, bool) or not isinstance(version, int) or version < 0:
            raise ValueError("panel.version must be a non-negative integer")
    if "items" not in result:
        return result
    items = _optional_list(result["items"], "panel.items", 20)
    normalized = []
    for index, raw_item in enumerate(items):
        name = f"panel.items[{index}]"
        if not isinstance(raw_item, Mapping):
            raise TypeError(f"{name} must be a mapping")
        item = dict(raw_item)
        _required_text(item.get("name"), f"{name}.name", 14)
        item_type = item.get("type")
        if item_type not in {"command", "link"}:
            raise ValueError(f"{name}.type must be 'command' or 'link'")
        if "desc" in item:
            if not isinstance(item["desc"], str):
                raise TypeError(f"{name}.desc must be a string")
            if _text_width(item["desc"]) > 30:
                raise ValueError(f"{name}.desc must not exceed 30 character units")
        if "only_admin" in item and not isinstance(item["only_admin"], bool):
            raise TypeError(f"{name}.only_admin must be a bool")
        if item_type == "link":
            _validate_https_url(item.get("link"), f"{name}.link")
        normalized.append(item)
    result["items"] = normalized
    return result


_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


def _validate_digest(value: Any, name: str, length: int) -> str:
    if not isinstance(value, str) or len(value) != length or any(character not in _HEX_DIGITS for character in value):
        raise ValueError(f"{name} must be a {length}-character hexadecimal string")
    return value.lower()


def _validate_media_image_content_type(content_type: Any) -> str:
    if content_type not in MEDIA_IMAGE_CONTENT_TYPES:
        raise ValueError("content_type must be 'image/png', 'image/jpeg', 'image/gif' or 'image/webp'")
    return content_type


def _validate_panel_scope(scope: str) -> str:
    if scope not in {"c2c", "group", "channel", "dm"}:
        raise ValueError("scope must be 'c2c', 'group', 'channel', or 'dm'")
    return scope


def _openid_list(value: Sequence[str], name: str) -> List[str]:
    values = _bounded_list(value, name, 20)
    if any(not isinstance(item, str) or not item for item in values):
        raise ValueError(f"{name} must contain non-empty strings")
    return values


def _validate_panel_targets(
    scope: str,
    target_type: str,
    user_openids: Optional[Sequence[str]],
    group_openids: Optional[Sequence[str]],
) -> Dict[str, List[str]]:
    _validate_panel_scope(scope)
    if target_type not in {"all", "specific"}:
        raise ValueError("target_type must be 'all' or 'specific'")
    if scope in {"channel", "dm"} and target_type != "all":
        raise ValueError("channel and dm panels only support target_type='all'")
    if target_type == "all":
        if user_openids is not None or group_openids is not None:
            raise ValueError("target lists are not supported when target_type='all'")
        return {}
    if scope == "c2c":
        if group_openids is not None:
            raise ValueError("group_openids is only valid for group panels")
        if user_openids is None:
            raise ValueError("user_openids is required for a specific c2c panel")
        return {"user_openids": _openid_list(user_openids, "user_openids")}
    if scope == "group":
        if user_openids is not None:
            raise ValueError("user_openids is only valid for c2c panels")
        if group_openids is None:
            raise ValueError("group_openids is required for a specific group panel")
        return {"group_openids": _openid_list(group_openids, "group_openids")}
    raise ValueError("specific panels are only supported for c2c and group scopes")


def _strategy_groups(
    group_openids: Optional[Sequence[str]],
    group_ids: Optional[Sequence[Union[int, str]]],
    *,
    required: bool,
) -> Dict[str, List[Any]]:
    if group_openids is not None and group_ids is not None:
        raise ValueError("group_openids and group_ids are mutually exclusive")
    if group_openids is None and group_ids is None:
        if required:
            raise ValueError("one of group_openids or group_ids is required")
        return {}
    if group_openids is not None:
        values = _bounded_list(group_openids, "group_openids", 100)
        if any(not isinstance(value, str) or not value for value in values):
            raise ValueError("group_openids must contain non-empty strings")
        return {"group_openids": values}
    values = _bounded_list(group_ids, "group_ids", 100)
    if any(isinstance(value, bool) or not isinstance(value, (int, str)) for value in values):
        raise ValueError("group_ids must contain integers or strings")
    return {"group_ids": values}


class BotAPI:
    """
    机器人相关的API接口类

    使用注意:
        - 如果要直接使用api，可以通过client的内部成员变量，通过`self.api.xx`来使用
        - 设置超时时间: Client(timeout=5)
        - API当前返回的所有自定义类型数据为字典数据，通过TypedDict进行类型提示
    """

    def __init__(
        self,
        http: BotHttp,
        message_guard: Optional[Callable[[], Awaitable[None]]] = None,
    ):
        """
        Args:
          http (BotHttp): 用于发送请求的 http 客户端。
        """
        self._http = http
        self._message_guard = message_guard

    async def _wait_until_message_send_ready(self) -> None:
        if self._message_guard is not None:
            await self._message_guard()

    async def _request_message(self, route: Route, **kwargs: Any) -> Any:
        """Run the Gateway guard before the first request and every HTTP retry."""

        await self._wait_until_message_send_ready()
        request_json = kwargs.get("json")
        if isinstance(request_json, Mapping) and isinstance(request_json.get("keyboard"), Mapping):
            request_json = dict(request_json)
            request_json["keyboard"] = normalize_keyboard(request_json["keyboard"])
            kwargs["json"] = request_json
        if self._message_guard is not None:
            kwargs["before_attempt"] = self._message_guard
        return await self._http.request(route, **kwargs)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json: Any = None,
        retry_unsafe: bool = False,
        timeout: Optional[float] = None,
        priority: Optional[int] = None,
    ) -> Any:
        """调用尚未被 SDK 封装的 QQ 开放平台 REST API。

        ``priority`` 可指定排队优先级（``RequestPriority``）；省略时由整流器按请求
        语义自动判定。
        """

        if not isinstance(path, str) or not path.startswith("/"):
            raise ValueError("path must start with '/'")
        route = Route(method.upper(), path)
        return await self._http.request(
            route,
            params=params,
            json=json,
            retry_unsafe=retry_unsafe,
            timeout=timeout,
            priority=priority,
        )

    async def get(self, path: str, *, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> Any:
        return await self.request("GET", path, params=params, **kwargs)

    async def post(self, path: str, json: Any = None, **kwargs: Any) -> Any:
        return await self.request("POST", path, json=json, **kwargs)

    async def put(self, path: str, json: Any = None, **kwargs: Any) -> Any:
        return await self.request("PUT", path, json=json, **kwargs)

    async def patch(self, path: str, json: Any = None, **kwargs: Any) -> Any:
        return await self.request("PATCH", path, json=json, **kwargs)

    async def delete(self, path: str, **kwargs: Any) -> Any:
        return await self.request("DELETE", path, **kwargs)

    async def get_token(self, force_refresh: bool = False) -> str:
        """返回当前有效的 access token，供高级集成使用。"""

        return await self._http.get_access_token(force_refresh=force_refresh)

    # 频道相关接口
    async def get_guild(self, guild_id: str) -> guild.GuildPayload:
        """
        获取频道信息。

        Args:
          guild_id (str): 频道ID（一般从事件中获取相关的ID信息）

        Returns:
          GuildPayload (字典数据)
        """
        route = Route("GET", "/guilds/{guild_id}", guild_id=guild_id)
        return await self._http.request(route)

    # 频道身份组相关接口
    async def get_guild_roles(self, guild_id: str) -> guild.GuildRoles:
        """
        获取频道身份组列表

        Args:
          guild_id (str): 频道ID。

        Returns:
          GuildRolesPayload
        """
        route = Route("GET", "/guilds/{guild_id}/roles", guild_id=guild_id)
        return await self._http.request(route)

    async def create_guild_role(self, guild_id: str, **fields: Any) -> guild.GuildRole:
        """
        创建频道身份组

        Args:
          guild_id (str): 在其中创建角色的频道ID。

        Kwargs（fields）:
          name (str): 名称(非必填)
          color (int): ARGB 的 HEX 十六进制颜色值转换后的十进制数值(非必填)
          hoist (int): 在成员列表中单独展示: 0-否, 1-是(非必填)

        Returns:
          class:GuildRole
        """
        route = Route("POST", "/guilds/{guild_id}/roles", guild_id=guild_id)
        return await self._http.request(route, json=fields)

    async def update_guild_role(self, guild_id: str, role_id: str, **fields: Any) -> guild.GuildRole:
        """
        修改频道身份组

        Args:
          guild_id (str): 在其中创建角色的公会 ID。
          role_id (str): 您要修改的角色的 ID。

        Kwargs（fields）:
          name (str): 名称(非必填)
          color (int): ARGB 的 HEX 十六进制颜色值转换后的十进制数值(非必填)
          hoist (int): 在成员列表中单独展示: 0-否, 1-是(非必填)

        Returns:
          class:GuildRole
        """
        route = Route("PATCH", "/guilds/{guild_id}/roles/{role_id}", guild_id=guild_id, role_id=role_id)
        return await self._http.request(route, json=fields)

    async def delete_guild_role(self, guild_id: str, role_id: str) -> str:
        """
        删除频道身份组

        Args:
          guild_id (str): 频道 ID。
          role_id (str): 身份组 ID。

        Returns:
          成功执行返回`None`。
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
        """
        增加频道身份组成员。

        Args:
          guild_id (str): 频道 ID。
          role_id (str): 身份组 ID。
          user_id (str): 要添加到角色的用户的用户 ID。
          channel_id (str): 您要在其中创建角色的频道的 ID。如果要删除的身份组ID是5-子频道管理员，需要增加channel对象来指定具体是哪个子频道

        Returns:
          成功执行返回`None`。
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
        """
        删除频道身份组成员。

        Args:
          guild_id (str): 频道 ID。
          role_id (str): 身份组 ID。
          user_id (str): 用户的标识。
          channel_id (str): 您要从中删除角色的子频道的 ID。
            如果要删除的身份组ID是5-子频道管理员，需要增加channel对象来指定具体是哪个子频道

        Returns:
          成功执行返回`None`。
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

    # 成员相关接口，添加成员到用户组等
    async def get_guild_member(self, guild_id: str, user_id: str) -> user.Member:
        """
        获取频道指定成员。

        Args:
          guild_id (str): 频道 ID。
          user_id (str): 用户 ID（一般从事件消息中获取。

        Returns:
          user.Member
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
        """
        删除频道成员

        Args:
          guild_id (str): 频道ID
          user_id (str): 用户ID
          add_blacklist (bool): 是否同时添加黑名单
          delete_history_msg_days (int): 用于撤回该成员的消息，可以指定撤回消息的时间范围

        Returns:
          成功执行返回`None`。成功执行返回空字符串
        """
        # 注：消息撤回时间范围仅支持固定的天数：3，7，15，30。 特殊的时间范围：-1: 撤回全部消息。默认值为0不撤回任何消息。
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
        """
        获取成员列表。

        注意:该接口为私域机器人权限, 需要在管理端申请权限

        Args:
          guild_id (str): 频道 ID。
          after (str): 上一批用户中最后一个用户的ID。如果这是第一个请求，请使用 0。. Defaults to 0
          limit (int): 分页大小，1-400。成员较多的频道尽量使用较大的limit值，以减少请求数。. Defaults to 1

        Returns:
          user.Member 对象的列表。
        """
        params = {"after": after, "limit": limit}

        route = Route(
            "GET",
            "/guilds/{guild_id}/members",
            guild_id=guild_id,
        )
        return await self._http.request(route, params=params)

    async def get_guild_role_members(
        self, guild_id: str, role_id: str, start_index: str = "0", limit: int = 1
    ) -> Dict[str, Union[List[user.Member], str]]:
        """
        获取频道身份组成员列表。

        注意:该接口为私域机器人权限, 需要在管理端申请权限

        Args:
          guild_id (str): 频道 ID。
          role_id (str): 身份组 ID。
          start_index (str): 将上一次回包中next填入， 如果是第一次请求填 0，默认为 0。. Defaults to 0
          limit (int): 分页大小，1-400。成员较多的频道尽量使用较大的limit值，以减少请求数。. Defaults to 1

        Returns:
          Dict[str, Union[List[user.Member], str]]
        """
        params = {"start_index": start_index, "limit": limit}

        route = Route(
            "GET",
            "/guilds/{guild_id}/roles/{role_id}/members",
            guild_id=guild_id,
            role_id=role_id,
        )
        return await self._http.request(route, params=params)

    async def get_voice_members(self, channel_id: str) -> List[user.Member]:
        """
        返回语音频道中的成员列表（暂未开放，内部测试使用）

        注意:
          公域机器人暂不支持申请，仅私域机器人可用，选择私域机器人后默认开通。
          注意: 开通后需要先将机器人从频道移除，然后重新添加，方可生效。

        Args:
          channel_id (str): 要获取其语音成员的频道的 ID。查询的子频道不是语音子频道，返回的status code为400

        Returns:
          user.Member 对象的列表。
        """
        route = Route("GET", "/channels/{channel_id}/voice/members", channel_id=channel_id)
        return await self._http.request(route)

    # 子频道相关接口
    async def get_channel(self, channel_id: str) -> channel.ChannelPayload:
        """
        获取频道信息

        Args:
          channel_id (str): 子频道 ID。

        Returns:
          channel.Channel
        """
        route = Route(
            "GET",
            "/channels/{channel_id}",
            channel_id=channel_id,
        )
        return await self._http.request(route)

    async def get_channels(self, guild_id: str) -> List[channel.ChannelPayload]:
        """
        获取频道下的子频道列表

        Args:
          guild_id (str): 频道 ID。

        Returns:
          List[channel.Channel]
        """
        route = Route(
            "GET",
            "/guilds/{guild_id}/channels",
            guild_id=guild_id,
        )
        return await self._http.request(route)

    async def create_channel(
        self, guild_id: str, name: str, type: channel.ChannelType, sub_type: channel.ChannelSubType, **fields
    ) -> channel.ChannelPayload:
        """
        创建子频道

        Args:
          guild_id (str): 频道 ID。
          name (str): 子频道名。
          type (channel.ChannelType): 子频道类型
          sub_type (channel.ChannelSubType): 子频道子类型

        Kwargs（fields）:
          position (int): 排序，非必填
          parent_id (str): 否,分组 ID
          private_type (int): 子频道私密类型 PrivateType
          private_user_ids (List[str]): 子频道私密类型成员 ID
          speak_permission (int): 子频道发言权限 SpeakPermission
          application_id (str): 应用类型子频道 AppID，仅应用子频道需要该字段

        Returns:
          通道对象。
        """
        payload = {
            "name": name,
            "type": int(type),
            "subtype": int(sub_type),
        }
        valid_keys = (
            "position",
            "parent_id",
            "private_type",
            "private_user_ids",
            "speak_permission",
            "application_id",
        )
        payload.update({k: v for k, v in fields.items() if k in valid_keys and v})
        route = Route("POST", "/guilds/{guild_id}/channels", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def update_channel(self, channel_id: str, **fields) -> channel.ChannelPayload:
        """
        更新子频道。

        Args:
          channel_id (str): 要修改的子频道ID。

        Kwargs:
          name	            string	子频道名
          position	        int	    排序
          parent_id	        string	分组 id
          private_type	    int	    子频道私密类型 PrivateType
          speak_permission	int	    子频道发言权限 SpeakPermission

        Returns:Dict:
          channel.Channel
        """
        route = Route("PATCH", "/channels/{channel_id}", channel_id=channel_id)
        return await self._http.request(route, json=fields)

    async def delete_channel(self, channel_id: str) -> channel.ChannelPayload:
        """
        删除子频道

        Args:
          channel_id (str): 要删除的子频道 ID。

        Returns:Dict:
          删除后的channel.Channel
        """
        route = Route("DELETE", "/channels/{channel_id}", channel_id=channel_id)
        return await self._http.request(route)

    # 子频道权限相关接口
    async def get_channel_user_permissions(self, channel_id: str, user_id: str) -> channel.ChannelPermissions:
        """
        获取指定子频道用户的权限。

        Args:
          channel_id (str): 子频道 ID。
          user_id (str): 用户 ID。

        Returns:Dict
          channel.ChannelPermissions
        """
        route = Route(
            "GET", "/channels/{channel_id}/members/{user_id}/permissions", channel_id=channel_id, user_id=user_id
        )
        return await self._http.request(route)

    async def update_channel_user_permissions(
        self, channel_id: str, user_id: str, add: Permission = None, remove: Permission = None
    ) -> str:
        """
        修改指定子频道用户的权限。

        Args:
          channel_id (str): 子频道 ID。
          user_id (str): 您要更改其权限的用户的用户 ID。
          add (Permission): 添加到用户的权限。使用示例：`add = Permission(view_permission=True)`
          remove (Permission): 删除的权限类型，示例：`remove = Permission(view_permission=True,manager_permission=True)`

        Returns:
          成功执行返回`None`。
        """
        payload = {"add": str(add.value) if add else None, "remove": str(remove.value) if remove else None}

        route = Route(
            "PUT", "/channels/{channel_id}/members/{user_id}/permissions", channel_id=channel_id, user_id=user_id
        )
        return await self._http.request(route, json=payload)

    async def get_channel_role_permissions(self, channel_id: str, role_id: str) -> channel.ChannelPermissions:
        """
        获取指定子频道身份组的权限。

        Args:
          channel_id (str): 您要获取权限的子频道的 ID。
          role_id (str): 您要编辑的身份组 ID。

        Returns:Dict
          channel.ChannelPermissions 的字典数据
        """
        route = Route(
            "GET", "/channels/{channel_id}/roles/{role_id}/permissions", channel_id=channel_id, role_id=role_id
        )
        return await self._http.request(route)

    async def update_channel_role_permissions(
        self, channel_id: str, role_id: str, add: Permission = None, remove: Permission = None
    ) -> str:
        """
        修改指定子频道身份组的权限

        Args:
          channel_id (str): 您要更改权限的子频道的 ID。
          role_id (str): 要修改的身份组 ID。
          add (Permission):  添加的权限类型，示例：添加可读权限，`add = Permission(view_permission=True)`
          remove (Permission):  删除的权限类型，示例：删除可读和发言权限, `remove = Permission(view_permission=True,speak_permission=True)`

        Returns:
          成功执行返回`None`。
        """
        payload = {"add": str(add.value) if add else None, "remove": str(remove.value) if remove else None}

        route = Route(
            "PUT", "/channels/{channel_id}/roles/{role_id}/permissions", channel_id=channel_id, role_id=role_id
        )
        return await self._http.request(route, json=payload)

    # 消息
    async def get_message(self, channel_id: str, message_id: str) -> message.MessagePayload:
        """
        获取指定消息。

        Args:
          channel_id (str): 您要从中获取消息的子频道的 ID。
          message_id (str): 要删除的消息的 ID。

        Returns:
          一个消息字典对象。
        """
        route = Route(
            "GET", "/channels/{channel_id}/messages/{message_id}", channel_id=channel_id, message_id=message_id
        )
        return await self._http.request(route)

    async def post_message(
        self,
        channel_id: str,
        content: str = None,
        embed: message.Embed = None,
        ark: message.Ark = None,
        message_reference: message.Reference = None,
        image: str = None,
        file_image: Union[bytes, BinaryIO, str] = None,
        msg_id: str = None,
        event_id: str = None,
        markdown: message.MarkdownPayload = None,
        keyboard: message.Keyboard = None,
        **extra,
    ) -> message.Message:
        """
        发送消息。

        注意:
        - 要求操作人在该子频道具有发送消息的权限。
        - 发送成功之后，会触发一个创建消息的事件。
        - 被动回复消息有效期为 5 分钟
        - 主动推送消息每日每个子频道限 2 条
        - 发送消息接口要求机器人接口需要链接到websocket gateway 上保持在线状态

        Args:
          channel_id (str): 您要将消息发送到的子频道的 ID。
          content (str): 消息的文本内容。
          embed (message.Embed): embed 消息，一种特殊的 ark
          ark (message.Ark): ark 模版消息
          message_reference (message.Reference): 对消息的引用。
          image (str): 要发送的图像的 URL。
          file_image (bytes): 要发送的本地图像的本地路径或数据。
          msg_id (str): 您要回复的消息的 ID。您可以从 AT_CREATE_MESSAGE 事件中获取此 ID。
          event_id (str): 您要回复的消息的事件 ID。
          markdown (message.MarkdownPayload): markdown 消息
          keyboard (message.Keyboard): keyboard 消息

        Returns:
          message.Message: 一个消息字典对象。
        """
        if isinstance(file_image, BufferedReader):
            file_image = file_image.read()
        elif isinstance(file_image, str):
            with open(file_image, "rb") as img:
                file_image = img.read()
        payload = {
            "content": content,
            "embed": embed,
            "ark": ark,
            "message_reference": message_reference,
            "image": image,
            "file_image": file_image,
            "msg_id": msg_id,
            "event_id": event_id,
            "markdown": markdown,
            "keyboard": keyboard,
        }
        payload.update(extra)
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/channels/{channel_id}/messages", channel_id=channel_id)
        return await self._request_message(route, json=payload)

    async def recall_message(self, channel_id: str, message_id: str, hidetip: bool = False) -> str:
        """
        撤回消息。

        注意:
          管理员可以撤回普通成员的消息
          频道主可以撤回所有人的消息

        Args:
          channel_id (str): 您要将消息发送到的频道的 ID。
          message_id (str): 要撤回的消息的 ID。
          hidetip (bool): 是否隐藏撤回提示小灰条。. Defaults to False

        Returns:
          成功执行返回`None`。
        """
        params = {"hidetip": str(hidetip).lower()}

        route = Route(
            "DELETE",
            "/channels/{channel_id}/messages/{message_id}",
            channel_id=channel_id,
            message_id=message_id,
        )
        return await self._http.request(route, params=params)

    async def recall_group_message(self, group_openid: str, message_id: str) -> str:
        """
        撤回群消息。
        用于撤回机器人发送在当前群 group_openid 的消息 message_id，发送超出2分钟的消息不可撤回

        失败时按平台错误码抛出 :class:`~botpy.protocol.MessageRecallError` 子类：
        40062003 无权限、40064004 超出撤回时限、40064009 已被其他成员撤回、
        40064010 已被本机器人撤回过、50065001 可稍后重试。
        Args:
          group_openid (str): 群聊的 openid
          message_id (str): 要撤回的消息的 ID。
        Returns:
          成功执行返回`None`。
        """
        route = Route(
            "DELETE",
            "/v2/groups/{group_openid}/messages/{message_id}",
            group_openid=group_openid,
            message_id=message_id,
        )
        try:
            return await self._http.request(route)
        except ApiError as exc:
            mapped = recall_error_from_api_error(exc)
            if mapped is exc:
                raise
            raise mapped from exc

    async def recall_c2c_message(self, openid: str, message_id: str) -> str:
        """撤回机器人发送给 C2C 用户的消息；超出撤回时限等失败同样会抛出带错误码的撤回异常。"""

        route = Route(
            "DELETE",
            "/v2/users/{openid}/messages/{message_id}",
            openid=openid,
            message_id=message_id,
        )
        try:
            return await self._http.request(route)
        except ApiError as exc:
            mapped = recall_error_from_api_error(exc)
            if mapped is exc:
                raise
            raise mapped from exc

    async def post_keyboard_message(
        self,
        channel_id: str,
        keyboard: message.KeyboardPayload = None,
        markdown: message.MarkdownPayload = None,
    ) -> message.Message:
        """
        `post_keyboard_message` 使用内联键盘发送消息

        Args:
          channel_id (str): 您要将消息发送到的频道的 ID。
          keyboard (message.KeyboardPayload): keyboard 消息的构建参数
          markdown (message.MarkdownPayload): markdown 消息的构建参数。

        Returns:
          一个消息的字典数据对象。
        """
        payload = {"keyboard": keyboard, "markdown": markdown}
        route = Route(
            "POST",
            "/channels/{channel_id}/messages",
            channel_id=channel_id,
        )
        return await self._request_message(route, json=payload)

    async def on_interaction_result(
        self,
        interaction_id: str,
        code: int = 0,
        data: Optional[Mapping[str, Any]] = None,
    ):
        """
        `on_interaction_result` 消息按钮回调结果

        Args:
          interaction_id (str): 消息按钮回调事件的 ID。
          code (int): 回调结果 0 成功，1 操作失败，2 操作频繁，3 重复操作，4 没有权限，5 仅管理员操作

        Returns:
          无
        """
        payload = {"code": code}
        if data is not None:
            payload["data"] = dict(data)
        route = Route(
            "PUT",
            "/interactions/{id}",
            id=interaction_id,
        )
        return await self._http.request(route, json=payload)

    async def patch_guild_message(
        self,
        channel_id: str,
        patch_msg_id: str,
        msg_id: str = None,
        event_id: str = None,
        markdown: message.MarkdownPayload = None,
        keyboard: message.KeyboardPayload = message.KeyboardPayload(content={}),
    ) -> message.Message:
        """
        修改频道markdown消息，需要先申请权限。

        Args:
          channel_id (str): 您要将消息发送到的频道的 ID。
          patch_msg_id (str): 需要修改的消息id。
          msg_id (str): 您要回复的消息的 ID。您可以从 AT_CREATE_MESSAGE 事件中获取此 ID。
          event_id (str): 您要回复的消息的事件 ID。
          markdown (message.MarkdownPayload): markdown 消息的构建参数。
          keyboard (message.KeyboardPayload): keyboard 消息的构建参数

        Returns:
          message.Message: 一个消息字典对象。
        """
        payload = locals()
        payload.pop("self", None)
        route = Route(
            "PATCH",
            "/channels/{channel_id}/messages/{patch_msg_id}",
            channel_id=channel_id,
            patch_msg_id=patch_msg_id,
        )
        return await self._http.request(route, json=payload)

    # 私信消息
    async def create_dms(self, guild_id: str, user_id: str) -> message.DmsPayload:
        """
        创建私信会话。


        Args:
          guild_id (str): 您要将私信消息的来源频道 ID。
          user_id (str): 你要发送私信的用户 ID

        Returns:
          message.DmsPayload: 一个私信会话的字典对象。
        """
        # 创建私信频道
        payload = {"recipient_id": user_id, "source_guild_id": guild_id}
        route = Route("POST", "/users/@me/dms")
        return await self._http.request(route, json=payload)

    async def post_dms(
        self,
        guild_id: str,
        content: str = None,
        embed: message.Embed = None,
        ark: message.Ark = None,
        message_reference: message.Reference = None,
        image: str = None,
        file_image: Union[bytes, BinaryIO, str] = None,
        msg_id: str = None,
        event_id: str = None,
        markdown: message.MarkdownPayload = None,
        keyboard: message.Keyboard = None,
        **extra,
    ) -> message.Message:
        """
        发送私信。

        注意:
        - 要求操作人在该子频道具有发送消息的权限。
        - 发送成功之后，会触发一个创建消息的事件。
        - 被动回复消息有效期为 5 分钟
        - 主动推送消息每日每个子频道限 2 条
        - 发送消息接口要求机器人接口需要链接到websocket gateway 上保持在线状态

        Args:
          guild_id (str): 您要将私信会话的 ID, 从`create_dms`的返回可以获取。
          content (str): 消息的文本内容。
          embed (message.Embed): embed 消息，一种特殊的 ark
          ark (message.Ark): ark 模版消息
          message_reference (message.Reference): 对消息的引用。
          image (str): 要发送的图像的 URL。
          file_image (bytes): 本地图片
          msg_id (str): 您要回复的消息的 ID。您可以从 AT_CREATE_MESSAGE 事件中获取此 ID。
          event_id (str): 您要回复的消息的事件 ID。
          markdown (message.MarkdownPayload): markdown 消息
          keyboard (message.Keyboard): keyboard 消息

        Returns:
          message.Message: 一个消息字典对象。
        """
        if isinstance(file_image, BufferedReader):
            file_image = file_image.read()
        elif isinstance(file_image, str):
            with open(file_image, "rb") as img:
                file_image = img.read()
        payload = {
            "content": content,
            "embed": embed,
            "ark": ark,
            "message_reference": message_reference,
            "image": image,
            "file_image": file_image,
            "msg_id": msg_id,
            "event_id": event_id,
            "markdown": markdown,
            "keyboard": keyboard,
        }
        payload.update(extra)
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/dms/{guild_id}/messages", guild_id=guild_id)
        return await self._request_message(route, json=payload)

    # 音频接口
    async def update_audio(self, channel_id: str, audio_control: audio.AudioControl) -> str:
        """
        音频控制

        用于控制子频道 channel_id 下的音频。
        音频接口：仅限音频类机器人才能使用，后续会根据机器人类型自动开通接口权限，现如需调用，需联系平台申请权限。

        Args:
          channel_id (str): 要将音频发布到的频道的 ID。
          audio_control (audio.AudioControl): 音频.AudioControl 字典类型数据

        Returns:
          一个字符串
        """

        payload = audio_control
        route = Route("POST", "/channels/{channel_id}/audio", channel_id=channel_id)
        return await self._http.request(route, json=payload)

    async def on_microphone(self, channel_id) -> str:
        """
        机器人在 channel_id 对应的语音子频道上麦。

        注意:
          音频接口：仅限音频类机器人才能使用，后续会根据机器人类型自动开通接口权限，现如需调用，需联系平台申请权限。

        Args:
          channel_id: 子频道 ID。

        Returns:
          成功执行返回`None`。成功执行返回空字符串
        """
        route = Route("PUT", "/channels/{channel_id}/mic", channel_id=channel_id)
        return await self._http.request(route)

    async def off_microphone(self, channel_id) -> str:
        """
        机器人在 channel_id 对应的语音子频道下麦。

        注意:
          音频接口：仅限音频类机器人才能使用，后续会根据机器人类型自动开通接口权限，现如需调用，需联系平台申请权限。

        Args:
          channel_id: 子频道 ID。

        Returns:
          成功执行返回`None`。成功执行返回空字符串
        """
        route = Route("DELETE", "/channels/{channel_id}/mic", channel_id=channel_id)
        return await self._http.request(route)

    # 用户相关接口
    async def me(self) -> user.User:
        """
        它返回当前用户的信息。

        Returns:
          一个用户对象。字典类型数据
        """
        route = Route("GET", "/users/@me")
        return await self._http.request(route)

    async def get_user_info(self, user_openid: str) -> user.UserInfo:
        """获取指定用户的基本信息。

        Args:
          user_openid (str): 用户 OpenID。

        Returns:
          用户基本信息。``union_openid`` 仅在用户绑定第三方应用时返回，
          ``allow_proactive_msg`` 表示用户是否接受主动消息。
        """

        _required_text(user_openid, "user_openid")
        route = Route("GET", "/v2/users/{user_openid}/info", user_openid=user_openid)
        return await self._http.request(route)

    async def me_guilds(self, guild_id: str = None, limit: int = 100, desc: bool = False) -> List[guild.GuildPayload]:
        """
        它返回当前用户已加入的 Guild 对象列表。

        Args:
          guild_id (str): 列表的起始频道 ID。
          limit (int): 返回的最大频道数（1-100）。. Defaults to 100
          desc (bool): 如果为 True，则列表将按频道 ID 往前的数据并反序返回。. Defaults to False

        Returns:
          频道列表。
        """
        params = {"limit": limit}
        if desc and guild_id:
            params["before"] = guild_id
        elif guild_id:
            params["after"] = guild_id

        route = Route("GET", "/users/@me/guilds")
        return await self._http.request(route, params=params)

    # WebsocketAPI
    async def get_ws_url(self):
        """
        返回机器人的 websocket URL

        Returns:
          url字典数据。通过 `data['url']` 获取
        """
        route = Route("GET", "/gateway/bot")
        return await self._http.request(route)

    # 禁言接口
    async def mute_all(self, guild_id: str, mute_end_timestamp: str = None, mute_seconds: str = None) -> str:
        """
        使频道中的所有成员禁言。

        用于将频道的全体成员（非管理员）禁言。
        需要使用的 token 对应的用户具备管理员权限。如果是机器人，要求被添加为管理员。

        Args:
          guild_id (str): 要禁言的频道 ID。
          mute_end_timestamp (str): 禁言结束的时间。该值是自 1970 年 1 月 1 日 00:00:00 UTC 以来经过的毫秒数。
          mute_seconds (str): 禁言的秒数。两个字段二选一，默认以 mute_end_timestamp 为准

        Returns:
          成功执行返回`None`。
        """
        payload = {
            "mute_end_timestamp": mute_end_timestamp,
            "mute_seconds": mute_seconds,
        }
        route = Route("PATCH", "/guilds/{guild_id}/mute", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def cancel_mute_all(self, guild_id: str) -> str:
        """
        取消频道中所有成员的禁言。

        Args:
          guild_id (str): 要取消禁言的频道 ID。

        Returns:
          成功执行返回`None`。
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
        """
        使频道中的指定成员禁言。

        用于将频道的指定成员（非管理员）禁言。
        需要使用的 token 对应的用户具备管理员权限。如果是机器人，要求被添加为管理员。

        Args:
          guild_id (str): 要禁言的频道 ID。
          user_id (str): 要禁言的成员 ID
          mute_end_timestamp (str): 禁言结束的时间。该值是自 1970 年 1 月 1 日 00:00:00 UTC 以来经过的毫秒数。
          mute_seconds (str): 禁言的秒数。两个字段二选一，默认以 mute_end_timestamp 为准

        Returns:
          成功执行返回`None`。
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
        """
        使频道中的多个成员禁言

        Args:
          guild_id (str): 将用户禁言的频道 ID。
          user_ids (List[str]): 要禁言的用户 ID 列表。
          mute_end_timestamp (str): 禁言结束的时间。该值是自 1970 年 1 月 1 日 00:00:00 UTC 以来经过的毫秒数。
          mute_seconds (str): 将用户禁言的秒数。两个字段二选一，默认以 mute_end_timestamp 为准

        Returns:
          成功执行返回`None`。
        """
        payload = {
            "mute_end_timestamp": mute_end_timestamp,
            "mute_seconds": mute_seconds,
            "user_ids": user_ids,
        }
        route = Route("PATCH", "/guilds/{guild_id}/mute", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def cancel_mute_multi_member(self, guild_id: str, user_ids: List[str]) -> str:
        """
        取消多个成员的禁言。

        Args:
          guild_id (str): 您想将用户禁言的频道 ID。
          user_ids (List[str]): 您要禁言的用户 ID 列表。

        Returns:
          成功执行返回`None`。
        """
        payload = {"mute_end_timestamp": "0", "mute_seconds": "0", "user_ids": user_ids}
        route = Route("PATCH", "/guilds/{guild_id}/mute", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    # 公告接口
    async def create_announce(self, guild_id: str, channel_id: str, message_id: str) -> announce.Announce:
        """
        创建消息类型的频道公告。

        注意:
          推荐子频道和消息类型全局公告不能同时存在，会互相顶替设置。
          同频道内推荐子频道最多只能创建 3 条。
          只有子频道权限为全体成员可见才可设置为推荐子频道。

        Args:
          guild_id (str): 创建频道的频道ID。
          channel_id (str): 您要将通知发送到的频道的子频道 ID。
          message_id (str): 公告的消息 ID。

        Returns:
          一个新的 Announce 对象。字典类型数据
        """
        payload = {"channel_id": channel_id, "message_id": message_id}
        route = Route("POST", "/guilds/{guild_id}/announces", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def create_recommend_announce(
        self, guild_id: str, announces_type: announce.AnnouncesType, recommend_channels: List[announce.RecommendChannel]
    ) -> announce.Announce:
        """
        创建推荐子频道类型的频道公告

        注意:
          推荐子频道和消息类型全局公告不能同时存在，会互相顶替设置。
          同频道内推荐子频道最多只能创建 3 条。
          只有子频道权限为全体成员可见才可设置为推荐子频道。

        Args:
          guild_id (str): 发公告的频道 ID
          announces_type (announce.AnnouncesType): 公告的类型。
          recommend_channels (List[announce.RecommendChannel]): 列表[announce.RecommendChannel]

        Returns:
          一个新的 Announce 对象。字典类型数据
        """
        payload = {"announces_type": int(announces_type), "recommend_channels": recommend_channels}
        route = Route("POST", "/guilds/{guild_id}/announces", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    async def delete_announce(self, guild_id: str, message_id: str = "all") -> str:
        """
        删除消息类型和推荐子频道类型的频道公告。

        注意:
          message_id 有值时，会校验 message_id 合法性，若不校验校验 message_id，请将 message_id 设置为 all

        Args:
          guild_id (str): 您要从中获取公告的频道的 ID。
          message_id (str): 要删除的公告消息的 ID。

        Returns:
          成功执行返回`None`。
        """
        route = Route("DELETE", "/guilds/{guild_id}/announces/{message_id}", guild_id=guild_id, message_id=message_id)
        return await self._http.request(route)

    # 接口权限接口
    async def get_permissions(self, guild_id: str) -> List[permission.APIPermission]:
        """
        返回 bot 可以在具有给定 ID 的频道中使用的权限列表

        Args:
          guild_id (str): 获取权限的频道 ID。

        Returns:
          APIPermission 字典数据对象的列表。
        """
        route = Route("GET", "/guilds/{guild_id}/api_permission", guild_id=guild_id)
        # 多一层级
        data = await self._http.request(route)
        return data["apis"]

    async def post_permission_demand(
        self, guild_id: str, channel_id: str, api_identify: permission.APIPermissionDemandIdentify, desc: str
    ) -> permission.APIPermissionDemand:
        """
        用于创建 API 接口权限授权链接，该链接指向guild_id对应的频道

        Args:
          guild_id (str): 创建权限请求的频道ID。
          channel_id (str): 需要发送权限请求的通道的子频道ID。
          api_identify (permission.APIPermissionDemandIdentify): API 权限需求标识。
          desc (str): 权限请求的描述。

        Returns:
          一个 permission.APIPermissionDemand 字典数据对象。
        """
        payload = {"channel_id": channel_id, "api_identify": api_identify, "desc": desc}
        route = Route("POST", "/guilds/{guild_id}/api_permission/demand", guild_id=guild_id)
        return await self._http.request(route, json=payload)

    # 日程接口
    async def get_schedules(self, channel_id: str, since: str = None) -> List[schedule.Schedule]:
        """
        获取某个日程子频道里中当天的日程列表。

        注意:
          若带了参数 since，则返回结束时间在 since 之后的日程列表；若未带参数 since，则默认返回当天的日程列表。

        Args:
          channel_id (str): 您要从中获取计划的子频道的 ID。
          since (str): 这个时间后的日程列表。如果不指定此参数，则默认值为当天的日程列表。

        Returns:
          列表[schedule.Schedule]
        """
        payload = {"since": since}
        route = Route("GET", "/channels/{channel_id}/schedules", channel_id=channel_id)
        return await self._http.request(route, json=payload)

    async def get_schedule(self, channel_id: str, schedule_id: str) -> schedule.Schedule:
        """
        获取日程子频道指定的的日程的详情

        Args:
          channel_id (str): 您要从中获取计划的频道的 ID。
          schedule_id (str): 要删除的计划的 ID。
        Returns:
          schedule.Schedule 字典数据
        """
        route = Route(
            "GET", "/channels/{channel_id}/schedules/{schedule_id}", channel_id=channel_id, schedule_id=schedule_id
        )
        return await self._http.request(route)

    async def create_schedule(
        self,
        channel_id: str,
        name: str,
        start_timestamp: str,
        end_timestamp: str,
        jump_channel_id: str,
        remind_type: schedule.RemindType,
    ) -> schedule.Schedule:
        """
        用于在日程子频道创建一个日程。

        注意:
          要求操作人具有管理频道的权限，如果是机器人，则需要将机器人设置为管理员。
          创建成功后，返回创建成功的日程对象。
          创建操作频次限制

        频率限制:
          单个管理员每天限10次
          单个频道每天100次

        Args:
          channel_id (str): 创建计划的通道的 ID。
          name (str): 计划的名称。
          start_timestamp (str): 事件的开始时间，格式为 Unix 时间戳。
          end_timestamp (str): 事件的结束时间，格式为 Unix 时间戳。
          jump_channel_id (str): 要跳转到的频道的频道 ID。
          remind_type (str): 0：无提醒，1：5分钟前，2：15分钟前，3：30分钟前，4：1小时前，5：2小时前，6：1天前，7：2天前

        Returns:
          创建好的schedule.Schedule对象
        """
        payload = {
            "schedule": {
                "name": name,
                "start_timestamp": start_timestamp,
                "end_timestamp": end_timestamp,
                "jump_channel_id": jump_channel_id,
                "reminder_id": remind_type,
            }
        }

        route = Route("POST", "/channels/{channel_id}/schedules", channel_id=channel_id)
        return await self._http.request(route, json=payload)

    async def update_schedule(
        self,
        channel_id: str,
        schedule_id: str,
        name: str,
        start_timestamp: str,
        end_timestamp: str,
        jump_channel_id: str,
        remind_type: schedule.RemindType,
    ) -> schedule.Schedule:
        """
        修改日程。

        注意:
          要求操作人具有管理频道的权限，如果是机器人，则需要将机器人设置为管理员。


        Args:
          channel_id (str): 修改日程的子频道的 ID。
          schedule_id (str): 日程ID
          name (str): 日程的名称。
          start_timestamp (str): 事件的开始时间，格式为 Unix 时间戳。
          end_timestamp (str): 事件的结束时间，格式为 Unix 时间戳。
          jump_channel_id (str): 要跳转到的频道的频道 ID。
          remind_type (str): 0：无提醒，1：5分钟前，2：15分钟前，3：30分钟前，4：1小时前，5：2小时前，6：1天前，7：2天前

        Returns:
          更新好的schedule.Schedule对象
        """
        payload = {
            "schedule": {
                "name": name,
                "start_timestamp": start_timestamp,
                "end_timestamp": end_timestamp,
                "jump_channel_id": jump_channel_id,
                "reminder_id": remind_type,
            }
        }

        route = Route(
            "PATCH", "/channels/{channel_id}/schedules/{schedule_id}", channel_id=channel_id, schedule_id=schedule_id
        )
        return await self._http.request(route, json=payload)

    async def delete_schedule(self, channel_id: str, schedule_id: str) -> str:
        """
        删除日程

        注意:
            要求操作人具有管理频道的权限，如果是机器人，则需要将机器人设置为管理员。

        Args:
          channel_id (str): 日程所属子频道的 ID。
          schedule_id (str): 要删除的日程的 ID。

        Returns:
          成功的话回复一个字符串
        """
        route = Route(
            "DELETE", "/channels/{channel_id}/schedules/{schedule_id}", channel_id=channel_id, schedule_id=schedule_id
        )
        return await self._http.request(route)

    # 表情表态接口
    async def put_reaction(self, channel_id: str, message_id: str, emoji_type: emoji.EmojiType, emoji_id: str) -> str:
        """
        对一条消息进行表情表态。

        Args:
          channel_id (str): 消息发送的子频道的 ID。
          message_id (str): 表态的消息 ID。
          emoji_type (int): EmojiType 1: 系统表情 2: emoji表情
          emoji_id (str): 表情符号的 ID。
            参考: https://bot.q.qq.com/wiki/develop/api/openapi/emoji/model.html#emoji-%E5%88%97%E8%A1%A8

        Returns:
          成功返回空字符串。
        """
        route = Route(
            "PUT",
            "/channels/{channel_id}/messages/{message_id}/reactions/{type}/{id}",
            channel_id=channel_id,
            message_id=message_id,
            type=emoji_type,
            id=emoji_id,
        )
        return await self._http.request(route)

    async def delete_reaction(self, channel_id: str, message_id: str, emoji_type: emoji.EmojiType, emoji_id: str):
        """
        删除消息的表情表态。

        Args:
          channel_id (str): 消息发送的子频道的 ID。
          message_id (str): 表态的消息 ID。
          emoji_type (int): EmojiType 1: 系统表情 2: emoji表情
          emoji_id (str): 表情符号的 ID。
            参考: https://bot.q.qq.com/wiki/develop/api/openapi/emoji/model.html#emoji-%E5%88%97%E8%A1%A8

        Returns:
          成功返回空字符串。
        """
        route = Route(
            "DELETE",
            "/channels/{channel_id}/messages/{message_id}/reactions/{type}/{id}",
            channel_id=channel_id,
            message_id=message_id,
            type=emoji_type,
            id=emoji_id,
        )
        return await self._http.request(route)

    async def get_reaction_users(
        self,
        channel_id: str,
        message_id: str,
        emoji_type: emoji.EmojiType,
        emoji_id: str,
        cookie: str = None,
        limit: int = 20,
    ) -> reaction.ReactionUsers:
        """
        获取表情表态用户列表

        Args:
          channel_id (str): 消息所在子频道的 ID。
          message_id (str): 要从中获取表情表态的消息的 ID。
          emoji_type (emoji.EmojiType): 表情符号的类型。1: 系统表情, 2: emoji表情
          emoji_id (str): 表情符号的 ID。
          cookie (str): cookie 上次请求返回的cookie，第一次请求无需填写。
          limit (int): 返回的最大用户数 (1-100)。. Defaults to 20

        Returns:
          对带有特定表情符号的消息做出反应的用户列表。
        """
        route = Route(
            "GET",
            "/channels/{channel_id}/messages/{message_id}/reactions/{type}/{id}",
            channel_id=channel_id,
            message_id=message_id,
            type=emoji_type,
            id=emoji_id,
        )
        params = {"limit": limit, "cookie": cookie} if cookie else {"limit": limit}
        return await self._http.request(route, params=params)

    # 精华消息API
    async def put_pin(self, channel_id: str, message_id: str) -> pins_message.PinsMessage:
        """
        在子频道内添加精华消息。

        注意:
          每个子频道最多20条精华消息
          只有可见的消息才能被设置为精华消息
          返回对象中 message_ids 为当前请求后子频道内所有精华消息数组

        Args:
          channel_id (str): 用于固定消息的子频道 ID。
          message_id (str): 要固定的消息的 ID。

        Returns:
          频道中所有固定消息的列表。
        """
        route = Route(
            "PUT",
            "/channels/{channel_id}/pins/{message_id}",
            channel_id=channel_id,
            message_id=message_id,
        )
        return await self._http.request(route, json={})

    async def delete_pin(self, channel_id: str, message_id: str):
        """
        删除精华消息。

        注意:
          用于删除子频道 channel_id 下指定 message_id 的精华消息。
          删除子频道内全部精华消息，请将 message_id 设置为 all

        Args:
          channel_id (str): 用于固定消息的子频道 ID。
          message_id (str): 要固定的消息的 ID。

        Returns:
          成功返回空字符串。
        """
        route = Route(
            "DELETE",
            "/channels/{channel_id}/pins/{message_id}",
            channel_id=channel_id,
            message_id=message_id,
        )
        return await self._http.request(route)

    async def get_pins(self, channel_id: str) -> pins_message.PinsMessage:
        """
        用于获取子频道内的所有精华消息。

        Args:
          channel_id (str): 需要获取精华消息的子频道 ID

        Returns:
          频道中的精华消息。pins_message.PinsMessage 字典数据
        """
        route = Route(
            "GET",
            "/channels/{channel_id}/pins",
            channel_id=channel_id,
        )
        return await self._http.request(route)

    # 帖子相关接口
    async def get_threads(self, channel_id: str) -> forum.ForumRsp:
        """
        该接口用于获取子频道下的帖子列表。

        Args:
          channel_id (str): 要获取其帖子列表的子频道的 ID。

        Returns:
          返回值是一个 ForumRsp 对象。
        """
        route = Route(
            "GET",
            "/channels/{channel_id}/threads",
            channel_id=channel_id,
        )
        return await self._http.request(route)

    async def get_thread_detail(self, channel_id: str, thread_id: str) -> forum.ThreadInfo:
        """
        该接口用于获取子频道下的帖子详情。

        Args:
          channel_id (str): 子频道的 ID。
          thread_id (str): 要查询的帖子的 ID。

        Returns:
          返回值是一个ThreadInfo 对象。
        """
        route = Route(
            "GET",
            "/channels/{channel_id}/threads/{thread_id}",
            channel_id=channel_id,
            thread_id=thread_id,
        )
        return await self._http.request(route)

    async def post_thread(self, channel_id: str, title: str, content: str, format: forum.Format) -> forum.PostThreadRsp:
        """
        该接口用于发表帖子。

        Args:
          channel_id (str): 子频道 ID。
          title (str): 线程的标题。
          content (str): 帖子的内容。
          format (forum.Format): 内容的格式。

        Returns:
          返回PostThreadRsp 对象。
        """
        route = Route(
            "PUT",
            "/channels/{channel_id}/threads",
            channel_id=channel_id,
        )

        payload = {"title": title, "content": content, "format": format}
        return await self._http.request(route, json=payload)

    async def delete_thread(self, channel_id: str, thread_id: str) -> str:
        """
        `该接口用于删除指定子频道下的某个帖子

        Args:
          channel_id (str): 要从中删除帖子的子频道的 ID。
          thread_id (str): 要删除的帖子的 ID。

        Returns:
          成功返回空字符串。
        """
        route = Route(
            "DELETE", "/channels/{channel_id}/threads/{thread_id}", channel_id=channel_id, thread_id=thread_id
        )
        return await self._http.request(route)

    # 全局自定义菜单
    async def get_menu(self) -> menu.GlobalMenuResponse:
        """查询当前生效的 C2C 全局自定义菜单。"""

        route = Route("GET", "/v2/menu")
        return await self._http.request(route)

    async def update_menu(self, menu_config: menu.Menu) -> menu.MenuVersionResponse:
        """全量覆盖当前 C2C 全局自定义菜单。"""

        validated_menu = _validate_menu(menu_config)
        route = Route("PUT", "/v2/menu")
        return await self._http.request(route, json={"menu": validated_menu})

    async def get_global_menu(self) -> menu.GlobalMenuResponse:
        """``get_menu`` 的语义化别名。"""

        return await self.get_menu()

    async def update_global_menu(self, menu_config: menu.Menu) -> menu.MenuVersionResponse:
        """``update_menu`` 的语义化别名。"""

        return await self.update_menu(menu_config)

    # 指令面板
    async def get_panels(
        self,
        scope: panel.PanelScope,
        *,
        cursor: Optional[str] = None,
        limit: int = 20,
    ) -> panel.PanelListResponse:
        """分页查询指定聊天场景中当前生效的指令面板。"""

        _validate_panel_scope(scope)
        _validate_panel_limit(limit)
        if cursor is not None and not isinstance(cursor, str):
            raise TypeError("cursor must be a string or None")
        params: Dict[str, Any] = {"scope": scope, "limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        route = Route("GET", "/v2/panels")
        return await self._http.request(route, params=params)

    async def create_panel(
        self,
        scope: panel.PanelScope,
        panel_config: panel.Panel,
        *,
        target_type: panel.PanelTargetType = "all",
        user_openids: Optional[Sequence[str]] = None,
        group_openids: Optional[Sequence[str]] = None,
    ) -> panel.PanelCreateResponse:
        """创建一块指令面板，并可为 C2C 用户或群指定生效对象。"""

        targets = _validate_panel_targets(
            scope,
            target_type,
            user_openids,
            group_openids,
        )
        payload: Dict[str, Any] = {
            "scope": scope,
            "target_type": target_type,
            "panel": _validate_panel(panel_config),
            **targets,
        }
        route = Route("POST", "/v2/panels")
        return await self._http.request(route, json=payload)

    async def get_panel(self, panel_id: str) -> panel.PanelDetail:
        """查询一块指令面板的完整配置和关联对象。"""

        _required_text(panel_id, "panel_id")
        route = Route("GET", "/v2/panels/{panel_id}", panel_id=panel_id)
        return await self._http.request(route)

    async def update_panel(
        self,
        panel_id: str,
        panel_config: panel.Panel,
    ) -> panel.PanelVersionResponse:
        """全量覆盖指定指令面板的元素和备注。"""

        _required_text(panel_id, "panel_id")
        payload = {"panel": _validate_panel(panel_config)}
        route = Route("PUT", "/v2/panels/{panel_id}", panel_id=panel_id)
        return await self._http.request(route, json=payload)

    async def delete_panel(self, panel_id: str) -> Any:
        """删除指定指令面板。"""

        _required_text(panel_id, "panel_id")
        route = Route("DELETE", "/v2/panels/{panel_id}", panel_id=panel_id)
        return await self._http.request(route)

    async def update_panel_targets(
        self,
        panel_id: str,
        *,
        op: panel.PanelTargetOperation,
        user_openids: Optional[Sequence[str]] = None,
        group_openids: Optional[Sequence[str]] = None,
    ) -> Any:
        """增加或移除一块 specific 指令面板的关联用户或群。"""

        _required_text(panel_id, "panel_id")
        if op not in {"add", "del"}:
            raise ValueError("op must be 'add' or 'del'")
        if (user_openids is None) == (group_openids is None):
            raise ValueError("exactly one of user_openids or group_openids is required")
        payload: Dict[str, Any] = {"op": op}
        if user_openids is not None:
            payload["user_openids"] = _openid_list(user_openids, "user_openids")
        else:
            payload["group_openids"] = _openid_list(group_openids, "group_openids")
        route = Route("PUT", "/v2/panels/{panel_id}/target", panel_id=panel_id)
        return await self._http.request(route, json=payload)

    # 群管理接口
    async def get_group_info(self, group_openid: str) -> group.GroupInfo:
        """获取指定群的基本信息。该接口可能需要平台白名单权限。"""

        route = Route("GET", "/v2/groups/{group_openid}/info", group_openid=group_openid)
        return await self._http.request(route)

    async def get_group_bot_state(self, group_openid: str) -> group.GroupBotState:
        """获取机器人在指定群中的状态。该接口可能需要平台白名单权限。"""

        route = Route("GET", "/v2/groups/{group_openid}/bot_state", group_openid=group_openid)
        return await self._http.request(route)

    async def get_group_announces(
        self,
        group_openid: str,
        *,
        cursor: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> group.GroupAnnouncementList:
        """分页查询群公告列表（公告与入群须知合并，按时间倒序）。

        入群须知仅在首页返回且排在最前；``next_cursor`` 为空表示没有更多。
        ``cursor`` 为下一页游标，首页不传；``limit`` 为单页数量，默认 10，最大 50。
        该接口可能需要平台白名单权限，无权限时平台返回 ``11253``。
        """

        if cursor is not None and not isinstance(cursor, str):
            raise TypeError("cursor must be a string or None")
        if limit is not None:
            if not isinstance(limit, int) or isinstance(limit, bool):
                raise TypeError("limit must be an integer or None")
            if limit < 1 or limit > 50:
                raise ValueError("limit must be between 1 and 50")
        params: Dict[str, Any] = {}
        if cursor is not None:
            params["cursor"] = cursor
        if limit is not None:
            params["limit"] = limit
        route = Route("GET", "/v2/groups/{group_openid}/announces", group_openid=group_openid)
        return await self._http.request(route, params=params or None)

    async def generate_url_link(self, callback_data: Optional[str] = None) -> group.ShareLink:
        """生成带自定义参数的机器人分享链接，用于邀请用户添加机器人为好友。

        Args:
          callback_data (Optional[str]): 用户通过该链接添加机器人时回传给后台的数据，最长 32 字符。

        Returns:
          group.ShareLink: 响应体，链接位于 ``data["url"]``。
        """

        if callback_data is not None:
            if not isinstance(callback_data, str):
                raise TypeError("callback_data must be a string or None")
            if len(callback_data) > 32:
                raise ValueError("callback_data must be at most 32 characters")
        payload: Dict[str, Any] = {}
        if callback_data is not None:
            payload["callback_data"] = callback_data
        route = Route("POST", "/v2/generate_url_link")
        return await self._http.request(route, json=payload)

    # 群成员管理
    async def get_group_members(
        self,
        group_openid: str,
        *,
        cursor: Optional[str] = None,
    ) -> group.GroupMemberList:
        """分页获取群成员列表，单页最多返回 30 位成员。

        该接口目前为内邀能力，仅对白名单机器人开放；无权限时平台返回 ``11253``。
        """

        if cursor is not None and not isinstance(cursor, str):
            raise TypeError("cursor must be a string or None")
        params = {"cursor": cursor} if cursor is not None else None
        route = Route("GET", "/v2/groups/{group_openid}/members", group_openid=group_openid)
        return await self._http.request(route, params=params)

    async def get_group_member(self, group_openid: str, member_openid: str) -> group.GroupMember:
        """获取指定群成员的详细信息。该接口可能需要平台白名单权限。"""

        _required_text(member_openid, "member_openid")
        route = Route(
            "GET",
            "/v2/groups/{group_openid}/members/{member_openid}",
            group_openid=group_openid,
            member_openid=member_openid,
        )
        return await self._http.request(route)

    async def batch_remove_group_members(
        self,
        group_openid: str,
        member_openids: Sequence[str],
        *,
        add_to_member_blacklist: bool = False,
    ) -> group.BatchRemoveMembersResult:
        """批量移除群成员，单次最多 20 人，可选择同时加入群黑名单。"""

        members = _openid_list(member_openids, "member_openids")
        if not isinstance(add_to_member_blacklist, bool):
            raise TypeError("add_to_member_blacklist must be a bool")
        payload = {
            "member_openids": members,
            "add_to_member_blacklist": add_to_member_blacklist,
        }
        route = Route(
            "POST",
            "/v2/groups/{group_openid}/batch_remove_members",
            group_openid=group_openid,
        )
        return await self._http.request(route, json=payload)

    async def get_group_member_blacklist(
        self,
        group_openid: str,
        *,
        cursor: Optional[str] = None,
        limit: int = 20,
    ) -> group.GroupBlacklist:
        """分页查询群黑名单列表，``limit`` 默认 20、最大 100。"""

        _validate_page_limit(limit)
        if cursor is not None and not isinstance(cursor, str):
            raise TypeError("cursor must be a string or None")
        params: Dict[str, Any] = {"limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        route = Route("GET", "/v2/groups/{group_openid}/member_blacklist", group_openid=group_openid)
        return await self._http.request(route, params=params)

    async def update_group_member_blacklist(
        self,
        group_openid: str,
        *,
        op: str,
        member_openids: Sequence[str],
    ) -> group.GroupBlacklistResult:
        """批量将用户加入或移出群黑名单，``op`` 为 ``add`` 或 ``del``，单次最多 20 人。

        只有目标用户不在群中时才能加入群黑名单。
        """

        if op not in {"add", "del"}:
            raise ValueError("op must be 'add' or 'del'")
        members = _openid_list(member_openids, "member_openids")
        payload = {"op": op, "member_openids": members}
        route = Route(
            "POST",
            "/v2/groups/{group_openid}/member_blacklist",
            group_openid=group_openid,
        )
        return await self._http.request(route, json=payload)

    async def add_group_member_blacklist(
        self,
        group_openid: str,
        member_openids: Sequence[str],
    ) -> group.GroupBlacklistResult:
        """将用户加入群黑名单。"""

        return await self.update_group_member_blacklist(
            group_openid,
            op="add",
            member_openids=member_openids,
        )

    async def remove_group_member_blacklist(
        self,
        group_openid: str,
        member_openids: Sequence[str],
    ) -> group.GroupBlacklistResult:
        """将用户移出群黑名单。"""

        return await self.update_group_member_blacklist(
            group_openid,
            op="del",
            member_openids=member_openids,
        )

    async def get_group_join_requests(
        self,
        group_openid: str,
        *,
        cursor: Optional[str] = None,
        limit: int = 20,
    ) -> group.JoinRequestList:
        """分页获取群入群申请列表。机器人需要群管理员身份。"""

        _validate_page_limit(limit)
        params: Dict[str, Any] = {"limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        route = Route(
            "GET",
            "/v2/groups/{group_openid}/join_request_list",
            group_openid=group_openid,
        )
        return await self._http.request(route, params=params)

    async def handle_group_join_request(
        self,
        group_openid: str,
        member_openid: str,
        *,
        op: str,
        join_request_id: Optional[str] = None,
        reject_reason: Optional[str] = None,
        add_to_member_blacklist: bool = False,
    ) -> Any:
        """审批入群申请，``op`` 为 ``approve`` 或 ``decline``。"""

        if op not in {"approve", "decline"}:
            raise ValueError("op must be 'approve' or 'decline'")
        if not isinstance(add_to_member_blacklist, bool):
            raise TypeError("add_to_member_blacklist must be a bool")
        if op == "approve" and (reject_reason is not None or add_to_member_blacklist):
            raise ValueError("reject options are only valid when op='decline'")

        payload: Dict[str, Any] = {"op": op}
        if join_request_id is not None:
            payload["join_request_id"] = join_request_id
        if op == "decline":
            if reject_reason is not None:
                payload["reject_reason"] = reject_reason
            payload["add_to_member_blacklist"] = add_to_member_blacklist

        route = Route(
            "POST",
            "/v2/groups/{group_openid}/approval_join_request/{member_openid}",
            group_openid=group_openid,
            member_openid=member_openid,
        )
        return await self._http.request(route, json=payload)

    async def approve_group_join_request(
        self,
        group_openid: str,
        member_openid: str,
        *,
        join_request_id: Optional[str] = None,
    ) -> Any:
        """通过一条入群申请。"""

        return await self.handle_group_join_request(
            group_openid,
            member_openid,
            op="approve",
            join_request_id=join_request_id,
        )

    async def decline_group_join_request(
        self,
        group_openid: str,
        member_openid: str,
        *,
        join_request_id: Optional[str] = None,
        reject_reason: Optional[str] = None,
        add_to_member_blacklist: bool = False,
    ) -> Any:
        """拒绝一条入群申请，并可同时加入群黑名单。"""

        return await self.handle_group_join_request(
            group_openid,
            member_openid,
            op="decline",
            join_request_id=join_request_id,
            reject_reason=reject_reason,
            add_to_member_blacklist=add_to_member_blacklist,
        )

    async def get_group_mute_setting(self, group_openid: str) -> group.GroupMuteSetting:
        """查询群级和成员级禁言状态。机器人需要群管理员身份。"""

        route = Route(
            "GET",
            "/v2/groups/{group_openid}/restrict_chat_setting",
            group_openid=group_openid,
        )
        return await self._http.request(route)

    async def set_group_member_mutes(
        self,
        group_openid: str,
        members: Sequence[group.SetMemberMuteState],
    ) -> Any:
        """批量增加、更新或解除群成员禁言，单次最多 10 人。"""

        member_items = _bounded_list(members, "members", 10)
        payload_members = []
        for item in member_items:
            if not isinstance(item, Mapping):
                raise TypeError("each members item must be a mapping")
            op = item.get("op")
            member_openid = item.get("member_openid")
            if op not in {"add", "update", "del"}:
                raise ValueError("member mute op must be 'add', 'update', or 'del'")
            if not isinstance(member_openid, str) or not member_openid:
                raise ValueError("member_openid must be a non-empty string")
            entry: Dict[str, Any] = {"op": op, "member_openid": member_openid}
            if "mute_expire_at" in item:
                entry["mute_expire_at"] = item["mute_expire_at"]
            payload_members.append(entry)

        route = Route(
            "POST",
            "/v2/groups/{group_openid}/restrict_chat_setting",
            group_openid=group_openid,
        )
        return await self._http.request(route, json={"members": payload_members})

    async def get_group_join_approval_strategies(
        self,
        *,
        cursor: Optional[str] = None,
        limit: int = 20,
    ) -> group.JoinApprovalStrategyList:
        """分页获取当前生效中的入群自动审批策略。"""

        _validate_page_limit(limit)
        params: Dict[str, Any] = {"limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        route = Route("GET", "/v2/groups/join_approval_strategy")
        return await self._http.request(route, params=params)

    async def create_group_join_approval_strategy(
        self,
        *,
        group_openids: Optional[Sequence[str]] = None,
        group_ids: Optional[Sequence[Union[int, str]]] = None,
        is_enable: str = "on",
        expire_at: Optional[str] = None,
        remark: Optional[str] = None,
    ) -> group.JoinApprovalStrategyResult:
        """创建入群自动审批策略。群 OpenID 与群号列表必须二选一。"""

        if is_enable not in {"on", "off"}:
            raise ValueError("is_enable must be 'on' or 'off'")
        if remark is not None and len(remark) > 255:
            raise ValueError("remark must not exceed 255 characters")
        payload: Dict[str, Any] = _strategy_groups(group_openids, group_ids, required=True)
        payload["is_enable"] = is_enable
        if expire_at is not None:
            payload["expire_at"] = expire_at
        if remark is not None:
            payload["remark"] = remark
        route = Route("POST", "/v2/groups/join_approval_strategy")
        return await self._http.request(route, json=payload)

    async def update_group_join_approval_strategy(
        self,
        strategy_id: str,
        *,
        is_enable: Optional[str] = None,
        expire_at: Optional[str] = None,
        group_action: Optional[group.GroupAction] = None,
        remark: Optional[str] = None,
    ) -> group.JoinApprovalStrategyUpdateResult:
        """修改入群自动审批策略的状态、有效期、关联群或备注。"""

        payload: Dict[str, Any] = {}
        if is_enable is not None:
            if is_enable not in {"on", "off"}:
                raise ValueError("is_enable must be 'on' or 'off'")
            payload["is_enable"] = is_enable
        if expire_at is not None:
            payload["expire_at"] = expire_at
        if remark is not None:
            if len(remark) > 255:
                raise ValueError("remark must not exceed 255 characters")
            payload["remark"] = remark
        if group_action is not None:
            if not isinstance(group_action, Mapping):
                raise TypeError("group_action must be a mapping")
            op = group_action.get("op")
            if op not in {"add", "del"}:
                raise ValueError("group_action.op must be 'add' or 'del'")
            targets = _strategy_groups(
                group_action.get("group_openids"),
                group_action.get("group_ids"),
                required=True,
            )
            payload["group_action"] = {"op": op, **targets}
        if not payload:
            raise ValueError("at least one strategy field must be provided")

        route = Route(
            "PATCH",
            "/v2/groups/join_approval_strategy/{strategy_id}",
            strategy_id=strategy_id,
        )
        return await self._http.request(route, json=payload)

    async def delete_group_join_approval_strategy(self, strategy_id: str) -> Any:
        """删除一条入群自动审批策略。"""

        route = Route(
            "DELETE",
            "/v2/groups/join_approval_strategy/{strategy_id}",
            strategy_id=strategy_id,
        )
        return await self._http.request(route)

    async def execute_group_join_approval_strategy(self, strategy_id: str) -> Any:
        """异步扫描策略关联群并执行自动审批。"""

        route = Route(
            "POST",
            "/v2/groups/join_approval_strategy/{strategy_id}/execute",
            strategy_id=strategy_id,
        )
        return await self._http.request(route, json={})

    async def update_group_join_approval_whitelist(
        self,
        strategy_id: str,
        *,
        op: str,
        whitelist_users: Sequence[str],
    ) -> group.JoinApprovalWhitelistResult:
        """批量增加或删除策略白名单 QQ 号码，单次最多 10000 个。"""

        if op not in {"add", "del"}:
            raise ValueError("op must be 'add' or 'del'")
        users = _bounded_list(whitelist_users, "whitelist_users", 10000)
        if any(not isinstance(value, str) or not value for value in users):
            raise ValueError("whitelist_users must contain non-empty strings")
        route = Route(
            "POST",
            "/v2/groups/join_approval_strategy/{strategy_id}/whitelist_users",
            strategy_id=strategy_id,
        )
        return await self._http.request(route, json={"op": op, "whitelist_users": users})

    async def post_group_message(
        self,
        group_openid: str,
        msg_type: int = 0,
        content: str = None,
        embed: message.Embed = None,
        ark: message.Ark = None,
        message_reference: message.Reference = None,
        media: message.Media = None,
        msg_id: str = None,
        msg_seq: int = 1,
        event_id: str = None,
        markdown: message.MarkdownPayload = None,
        keyboard: message.KeyboardPayload = None,
        card: message.MessageCard = None,
        **extra,
    ) -> message.Message:
        """
        发送消息。

        注意:
        - 要求操作人在该群具有发送消息的权限。
        - 发送成功之后，会触发一个创建消息的事件。
        - 被动回复消息有效期为 60 分钟；每条群消息最多回复 5 次（机器人为群主/管理员时 50 次）
        - 群消息的 msg_id 也可用于发送单聊消息，此时仍按群聊上限计数并与群内回复共用次数
        - 发送消息接口要求机器人接口需要链接到websocket gateway 上保持在线状态

        Args:
          group_openid (str): 您要将消息发送到的群的 ID。
          msg_type (int): 消息类型：0 是文本，2 是 Markdown，7 是富媒体，8 是图文卡片
          content (str): 消息的文本内容。
          embed (message.Embed): embed 消息，一种特殊的 ark
          ark (message.Ark): ark 模版消息
          message_reference (message.Reference): 对消息的引用。
          media (message.Media): 富媒体消息
          msg_id (str): 您要回复的消息的 ID。
          msg_seq (int): 回复消息的序号，与 msg_id 联合使用，默认是1。相同的 msg_id + msg_seq 重复发送会失败。
          event_id (str): 您要回复的消息的事件 ID。
          markdown (message.MarkdownPayload): markdown 消息
          keyboard (message.KeyboardPayload): keyboard 消息
          card (message.MessageCard): 图文卡片消息，msg_type=8 时使用

        Returns:
          message.Message: 一个消息字典对象。
        """
        payload = {
            "msg_type": msg_type,
            "content": content,
            "embed": embed,
            "ark": ark,
            "message_reference": message_reference,
            "media": media,
            "msg_id": msg_id,
            "msg_seq": msg_seq,
            "event_id": event_id,
            "markdown": markdown,
            "keyboard": keyboard,
            "card": card,
        }
        payload.update(extra)
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/v2/groups/{group_openid}/messages", group_openid=group_openid)
        return await self._request_message(
            route,
            retry_time=1,
            json=payload,
            retry_ambiguous=bool(msg_id),
        )

    async def post_c2c_message(
        self,
        openid: str,
        msg_type: int = 0,
        content: str = None,
        embed: message.Embed = None,
        ark: message.Ark = None,
        message_reference: message.Reference = None,
        media: message.Media = None,
        msg_id: str = None,
        msg_seq: int = 1,
        event_id: str = None,
        markdown: message.MarkdownPayload = None,
        keyboard: message.KeyboardPayload = None,
        card: message.MessageCard = None,
        input_notify: message.InputNotify = None,
        is_wakeup: bool = None,
        **extra,
    ) -> message.Message:
        """
        发送消息。

        注意:
        - 要求操作人具有发送消息的权限。
        - 发送成功之后，会触发一个创建消息的事件。
        - 被动回复消息有效期为 60 分钟；每条单聊消息最多回复 4 次
        - 若 msg_id 来自群消息，则按群聊规则（5 次，机器人为群主/管理员时 50 次）计数并与群内回复共用次数
        - 发送消息接口要求机器人接口需要链接到websocket gateway 上保持在线状态

        Args:
          openid (str): 您要将消息发送到的用户的 ID。
          msg_type (int): 消息类型：0 是文本，2 是 Markdown，6 是输入中状态，7 是富媒体，8 是图文卡片
          content (str): 消息的文本内容。
          embed (message.Embed): embed 消息，一种特殊的 ark
          ark (message.Ark): ark 模版消息
          message_reference (message.Reference): 对消息的引用。
          media (message.Media): 富媒体消息
          msg_id (str): 您要回复的消息的 ID。
          msg_seq (int): 回复消息的序号，与 msg_id 联合使用，默认是1。相同的 msg_id + msg_seq 重复发送会失败。
          event_id (str): 您要回复的消息的事件 ID。
          markdown (message.MarkdownPayload): markdown 消息
          keyboard (message.KeyboardPayload): keyboard 消息
          card (message.MessageCard): 图文卡片消息，msg_type=8 时使用
          input_notify (message.InputNotify): 输入中状态，msg_type=6 时使用
          is_wakeup (bool): 是否为互动召回消息

        Returns:
          message.Message: 一个消息字典对象。
        """
        payload = {
            "msg_type": msg_type,
            "content": content,
            "embed": embed,
            "ark": ark,
            "message_reference": message_reference,
            "media": media,
            "msg_id": msg_id,
            "msg_seq": msg_seq,
            "event_id": event_id,
            "markdown": markdown,
            "keyboard": keyboard,
            "card": card,
            "input_notify": input_notify,
            "is_wakeup": is_wakeup,
        }
        payload.update(extra)
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/v2/users/{openid}/messages", openid=openid)
        return await self._request_message(
            route,
            retry_time=1,
            json=payload,
            retry_ambiguous=bool(msg_id),
        )

    async def post_c2c_typing(
        self,
        openid: str,
        input_second: int = 60,
        msg_id: str = None,
        msg_seq: int = 1,
    ) -> message.Message:
        """向 C2C 用户发送输入状态通知。"""

        payload = {
            "msg_type": 6,
            "input_notify": {"input_type": 1, "input_second": input_second},
            "msg_seq": msg_seq,
        }
        if msg_id:
            payload["msg_id"] = msg_id
        route = Route("POST", "/v2/users/{openid}/messages", openid=openid)
        return await self._request_message(
            route,
            retry_time=1,
            json=payload,
            retry_ambiguous=bool(msg_id),
        )

    async def post_c2c_stream_message(
        self,
        openid: str,
        *,
        input_mode: str,
        input_state: int,
        content_type: str,
        content_raw: str,
        event_id: str,
        msg_id: str,
        msg_seq: int,
        index: int,
        stream_msg_id: str = None,
    ) -> message.Message:
        """发送或更新一帧 C2C 流式消息。"""

        payload = {
            "input_mode": input_mode,
            "input_state": input_state,
            "content_type": content_type,
            "content_raw": content_raw,
            "event_id": event_id,
            "msg_id": msg_id,
            "msg_seq": msg_seq,
            "index": index,
            "stream_msg_id": stream_msg_id,
        }
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/v2/users/{openid}/stream_messages", openid=openid)
        return await self._request_message(route, json=payload)

    async def post_upload_prepare(
        self,
        scope: str,
        target_id: str,
        *,
        file_type: int,
        file_name: str,
        file_size: int,
        md5: str,
        sha1: str,
        md5_10m: str,
    ) -> dict:
        """准备 C2C 或群聊媒体分片上传。"""

        if scope == "c2c":
            route = Route("POST", "/v2/users/{target_id}/upload_prepare", target_id=target_id)
        elif scope == "group":
            route = Route("POST", "/v2/groups/{target_id}/upload_prepare", target_id=target_id)
        else:
            raise ValueError("chunked upload is only supported for c2c and group targets")
        payload = {
            "file_type": file_type,
            "file_name": file_name,
            "file_size": file_size,
            "md5": md5,
            "sha1": sha1,
            "md5_10m": md5_10m,
        }
        return await self._http.request(route, json=payload, timeout=120, retry_unsafe=True)

    async def put_upload_part(self, presigned_url: str, data: bytes, *, timeout: float = 300):
        """将单个分片 PUT 到平台返回的 COS 预签名地址。"""

        return await self._http.request_url(
            "PUT",
            presigned_url,
            data=data,
            headers={"Content-Length": str(len(data))},
            auth=False,
            retries=2,
            timeout=timeout,
        )

    async def post_upload_part_finish(
        self,
        scope: str,
        target_id: str,
        *,
        upload_id: str,
        part_index: int,
        block_size: int,
        md5: str,
    ):
        """确认一个媒体分片已经上传完成。

        ``part_index`` 采用 1-based 索引、``block_size`` 为 JSON 数字。
        接口文档示例写的是 ``part_index=0`` 与字符串 ``block_size``，
        但实际可用接口要求 1-based + 数字，这里以实际接口行为为准。
        """

        if scope == "c2c":
            route = Route("POST", "/v2/users/{target_id}/upload_part_finish", target_id=target_id)
        elif scope == "group":
            route = Route("POST", "/v2/groups/{target_id}/upload_part_finish", target_id=target_id)
        else:
            raise ValueError("chunked upload is only supported for c2c and group targets")
        payload = {
            "upload_id": upload_id,
            "part_index": int(part_index),
            "block_size": int(block_size),
            "md5": md5,
        }
        return await self._http.request(route, json=payload, timeout=120, retry_unsafe=True)

    async def post_upload_complete(self, scope: str, target_id: str, *, upload_id: str) -> message.Media:
        """合并所有已确认分片并返回可发送的 ``file_info``。"""

        if scope == "c2c":
            route = Route("POST", "/v2/users/{target_id}/files", target_id=target_id)
        elif scope == "group":
            route = Route("POST", "/v2/groups/{target_id}/files", target_id=target_id)
        else:
            raise ValueError("chunked upload is only supported for c2c and group targets")
        return await self._http.request(
            route,
            json={"upload_id": upload_id},
            timeout=120,
            retry_unsafe=True,
        )

    async def post_group_file(
        self,
        group_openid: str,
        file_type: int,
        url: str = None,
        srv_send_msg: bool = False,
        file_data: str = None,
        file_name: str = None,
    ) -> message.Media:
        """
        上传/发送群聊图片

        Args:
          group_openid (str): 您要将消息发送到的群的 ID
          file_type (int): 媒体类型：1 图片png/jpg，2 视频mp4，3 语音silk，4 文件（暂不开放）
          url (str): 需要发送媒体资源的url
          srv_send_msg (bool): 设置 true 会直接发送消息到目标端，且会占用主动消息频次
          file_data (str): 媒体资源的 base64 编码数据
          file_name (str): 普通文件在目标端显示的文件名
        """
        payload = {
            "file_type": file_type,
            "url": url,
            "srv_send_msg": srv_send_msg,
            "file_data": file_data,
            "file_name": file_name,
        }
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/v2/groups/{group_openid}/files", group_openid=group_openid)
        if srv_send_msg:
            return await self._request_message(route, json=payload, timeout=120)
        return await self._http.request(route, json=payload, timeout=120)

    async def post_c2c_file(
        self,
        openid: str,
        file_type: int,
        url: str = None,
        srv_send_msg: bool = False,
        file_data: str = None,
        file_name: str = None,
    ) -> message.Media:
        """
        上传/发送c2c图片

        Args:
          openid (str): 您要将消息发送到的用户的 ID
          file_type (int): 媒体类型：1 图片png/jpg，2 视频mp4，3 语音silk，4 文件（暂不开放）
          url (str): 需要发送媒体资源的url
          srv_send_msg (bool): 设置 true 会直接发送消息到目标端，且会占用主动消息频次
          file_data (str): 媒体资源的 base64 编码数据
          file_name (str): 普通文件在目标端显示的文件名
        """
        payload = {
            "file_type": file_type,
            "url": url,
            "srv_send_msg": srv_send_msg,
            "file_data": file_data,
            "file_name": file_name,
        }
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/v2/users/{openid}/files", openid=openid)
        if srv_send_msg:
            return await self._request_message(route, json=payload, timeout=120)
        return await self._http.request(route, json=payload, timeout=120)

    async def post_media_image_prepare(
        self,
        *,
        file_name: str,
        file_size: int,
        content_type: str,
        md5: str,
        sha1: str,
    ) -> media_image.MediaImagePrepareResponse:
        """申请一张素材图片的上传，返回预签名直传地址。

        ``file_name`` 的扩展名必须与 ``content_type`` 一致；``md5`` 与 ``sha1``
        为文件内容的十六进制摘要，平台用它们登记上传任务。
        """

        _required_text(file_name, "file_name")
        if "." not in file_name:
            raise ValueError("file_name must include an extension")
        if isinstance(file_size, bool) or not isinstance(file_size, int) or file_size <= 0:
            raise ValueError("file_size must be a positive integer")
        if file_size > MEDIA_IMAGE_MAX_SIZE:
            raise ValueError(f"file_size must not exceed {MEDIA_IMAGE_MAX_SIZE} bytes")
        _validate_media_image_content_type(content_type)
        _validate_digest(md5, "md5", 32)
        _validate_digest(sha1, "sha1", 40)

        payload = {
            "file_name": file_name,
            "file_size": file_size,
            "content_type": content_type,
            "md5": md5.lower(),
            "sha1": sha1.lower(),
        }
        route = Route("POST", "/v2/media-images/prepare")
        return await self._http.request(route, json=payload, timeout=120)

    async def put_media_image(
        self,
        presigned_url: str,
        data: bytes,
        *,
        content_type: str,
        timeout: float = 300,
    ):
        """把图片二进制 PUT 到 ``prepare`` 返回的预签名地址。

        ``Content-Type`` 必须与 prepare 声明值完全一致，否则 COS 会拒绝（403）。
        """

        _validate_https_url(presigned_url, "presigned_url")
        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")
        if not data:
            raise ValueError("data must not be empty")
        if len(data) > MEDIA_IMAGE_MAX_SIZE:
            raise ValueError(f"data must not exceed {MEDIA_IMAGE_MAX_SIZE} bytes")
        _validate_media_image_content_type(content_type)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout must be a positive number")

        return await self._http.request_url(
            "PUT",
            presigned_url,
            data=data,
            headers={"Content-Type": content_type, "Content-Length": str(len(data))},
            auth=False,
            retries=2,
            timeout=timeout,
        )

    async def post_media_image_complete(
        self,
        *,
        upload_id: str,
        md5: str,
    ) -> media_image.MediaImageCompleteResponse:
        """完成素材图片上传，返回 ``qqbot-media://`` 引用与 ``image_id``。"""

        _required_text(upload_id, "upload_id")
        _validate_digest(md5, "md5", 32)
        route = Route("POST", "/v2/media-images/complete")
        return await self._http.request(route, json={"upload_id": upload_id, "md5": md5.lower()}, timeout=120)

    async def get_media_images(self, *, cursor: Optional[str] = None) -> media_image.MediaImageListResponse:
        """分页查询当前机器人的有效素材图片，按上传时间倒序。"""

        if cursor is not None and not isinstance(cursor, str):
            raise TypeError("cursor must be a string or None")
        route = Route("GET", "/v2/media-images")
        if cursor:
            return await self._http.request(route, params={"cursor": cursor})
        return await self._http.request(route)

    async def delete_media_image(self, image_id: str) -> Any:
        """删除一张素材图片并释放数量配额；``image_id`` 不存在时平台返回 40035008。"""

        _required_text(image_id, "image_id")
        route = Route("DELETE", "/v2/media-images/{image_id}/delete", image_id=image_id)
        return await self._http.request(route)
