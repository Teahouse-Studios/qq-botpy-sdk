# -*- coding: utf-8 -*-
"""REST 接口请求参数的公共校验函数。"""

from collections.abc import Sequence
from typing import Any, Dict, List, Mapping, Optional, Union
from urllib.parse import urlsplit

from ..types.media_image import MEDIA_IMAGE_CONTENT_TYPES

_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


def validate_bounded_list(value: Sequence[Any], name: str, maximum: int) -> List[Any]:
    """校验非空且长度受限的序列参数并返回列表副本。"""

    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        raise TypeError(f"{name} 必须为序列")
    items = list(value)
    if not items:
        raise ValueError(f"{name} 不能为空")
    if len(items) > maximum:
        raise ValueError(f"{name} 最多支持 {maximum} 项")
    return items


def validate_optional_list(value: Sequence[Any], name: str, maximum: int) -> List[Any]:
    """校验允许为空但长度受限的序列参数并返回列表副本。"""

    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        raise TypeError(f"{name} 必须为序列")
    items = list(value)
    if len(items) > maximum:
        raise ValueError(f"{name} 最多支持 {maximum} 项")
    return items


def validate_page_limit(limit: int, *, maximum: int = 100) -> None:
    """校验分页大小参数，取值范围为 1 到 ``maximum``。"""

    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit 必须为整数")
    if not 1 <= limit <= maximum:
        raise ValueError(f"limit 取值范围为 1 到 {maximum}")


def text_width(value: str) -> int:
    """按平台规则计算文本宽度，ASCII 字符记 1 个单位，非 ASCII 字符记 2 个单位。"""

    return sum(1 if ord(character) < 128 else 2 for character in value)


def validate_required_text(value: Any, name: str, maximum: Optional[int] = None) -> str:
    """校验非空字符串参数并按需限制字符单位宽度。"""

    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} 必须为非空字符串")
    if maximum is not None and text_width(value) > maximum:
        raise ValueError(f"{name} 不能超过 {maximum} 个字符单位")
    return value


def validate_https_url(value: Any, name: str) -> str:
    """校验不包含控制字符的 HTTPS 地址。"""

    url = validate_required_text(value, name)
    if any(ord(character) < 32 or ord(character) == 127 for character in url):
        raise ValueError(f"{name} 不能包含控制字符")
    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError(f"{name} 必须为有效的 HTTPS 地址")
    return url


def _validate_sub_menu_item(value: Any, index: int) -> Dict[str, Any]:
    name = f"menu.items[].sub_menu_items[{index}]"
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} 必须为映射类型")
    item = dict(value)
    validate_required_text(item.get("name"), f"{name}.name", 14)
    item_type = item.get("type")
    if item_type not in {"send_message", "link"}:
        raise ValueError(f"{name}.type 必须为 'send_message' 或 'link'")
    if item_type == "send_message":
        validate_required_text(item.get("send_message"), f"{name}.send_message")
    else:
        validate_https_url(item.get("link"), f"{name}.link")
    return item


def validate_menu(value: Mapping[str, Any]) -> Dict[str, Any]:
    """校验并规范化单聊全局自定义菜单配置。"""

    if not isinstance(value, Mapping):
        raise TypeError("menu 必须为映射类型")
    result = dict(value)
    if "items" not in result:
        return result
    items = validate_optional_list(result["items"], "menu.items", 10)
    normalized = []
    for index, raw_item in enumerate(items):
        name = f"menu.items[{index}]"
        if not isinstance(raw_item, Mapping):
            raise TypeError(f"{name} 必须为映射类型")
        item = dict(raw_item)
        validate_required_text(item.get("name"), f"{name}.name", 10)
        item_type = item.get("type")
        if item_type not in {"switch", "send_message", "link", "menu"}:
            raise ValueError(f"{name}.type 取值无效")
        if item_type == "switch":
            switch = item.get("switch")
            if not isinstance(switch, Mapping):
                raise TypeError(f"{name}.switch 必须为映射类型")
            validate_required_text(switch.get("switch_id"), f"{name}.switch.switch_id")
            if not isinstance(switch.get("default"), bool):
                raise TypeError(f"{name}.switch.default 必须为布尔值")
            item["switch"] = dict(switch)
        elif item_type == "send_message":
            validate_required_text(item.get("send_message"), f"{name}.send_message")
        elif item_type == "link":
            validate_https_url(item.get("link"), f"{name}.link")
        else:
            sub_items = validate_bounded_list(item.get("sub_menu_items"), f"{name}.sub_menu_items", 5)
            item["sub_menu_items"] = [
                _validate_sub_menu_item(sub_item, sub_index) for sub_index, sub_item in enumerate(sub_items)
            ]
        normalized.append(item)
    result["items"] = normalized
    return result


def validate_panel(value: Mapping[str, Any]) -> Dict[str, Any]:
    """校验并规范化命令面板配置。"""

    if not isinstance(value, Mapping):
        raise TypeError("panel 必须为映射类型")
    result = dict(value)
    if "remark" in result:
        remark = result["remark"]
        if not isinstance(remark, str):
            raise TypeError("panel.remark 必须为字符串")
        if len(remark) > 255:
            raise ValueError("panel.remark 不能超过 255 个字符")
    if "version" in result:
        version = result["version"]
        if isinstance(version, bool) or not isinstance(version, int) or version < 0:
            raise ValueError("panel.version 必须为非负整数")
    if "items" not in result:
        return result
    items = validate_optional_list(result["items"], "panel.items", 20)
    normalized = []
    for index, raw_item in enumerate(items):
        name = f"panel.items[{index}]"
        if not isinstance(raw_item, Mapping):
            raise TypeError(f"{name} 必须为映射类型")
        item = dict(raw_item)
        validate_required_text(item.get("name"), f"{name}.name", 14)
        item_type = item.get("type")
        if item_type not in {"command", "link"}:
            raise ValueError(f"{name}.type 必须为 'command' 或 'link'")
        if "desc" in item:
            if not isinstance(item["desc"], str):
                raise TypeError(f"{name}.desc 必须为字符串")
            if text_width(item["desc"]) > 30:
                raise ValueError(f"{name}.desc 不能超过 30 个字符单位")
        if "only_admin" in item and not isinstance(item["only_admin"], bool):
            raise TypeError(f"{name}.only_admin 必须为布尔值")
        if item_type == "link":
            validate_https_url(item.get("link"), f"{name}.link")
        normalized.append(item)
    result["items"] = normalized
    return result


def validate_digest(value: Any, name: str, length: int) -> str:
    """校验定长十六进制摘要字符串并统一转为小写。"""

    if not isinstance(value, str) or len(value) != length or any(character not in _HEX_DIGITS for character in value):
        raise ValueError(f"{name} 必须为 {length} 位十六进制字符串")
    return value.lower()


def validate_media_image_content_type(content_type: Any) -> str:
    """校验素材图片 MIME 类型。"""

    if content_type not in MEDIA_IMAGE_CONTENT_TYPES:
        raise ValueError("content_type 必须为 'image/png'、'image/jpeg'、'image/gif' 或 'image/webp'")
    return content_type


def validate_panel_scope(scope: str) -> str:
    """校验命令面板生效场景。"""

    if scope not in {"c2c", "group", "channel", "dm"}:
        raise ValueError("scope 必须为 'c2c'、'group'、'channel' 或 'dm'")
    return scope


def validate_openid_list(value: Sequence[str], name: str) -> List[str]:
    """校验单次最多 20 项的非空 OpenID 序列。"""

    values = validate_bounded_list(value, name, 20)
    if any(not isinstance(item, str) or not item for item in values):
        raise ValueError(f"{name} 必须仅包含非空字符串")
    return values


def validate_panel_targets(
    scope: str,
    target_type: str,
    user_openids: Optional[Sequence[str]],
    group_openids: Optional[Sequence[str]],
) -> Dict[str, List[str]]:
    """校验命令面板的目标范围与关联 OpenID 列表。"""

    validate_panel_scope(scope)
    if target_type not in {"all", "specific"}:
        raise ValueError("target_type 必须为 'all' 或 'specific'")
    if scope in {"channel", "dm"} and target_type != "all":
        raise ValueError("channel 与 dm 场景的命令面板仅支持 target_type='all'")
    if target_type == "all":
        if user_openids is not None or group_openids is not None:
            raise ValueError("target_type='all' 时不能传入目标列表")
        return {}
    if scope == "c2c":
        if group_openids is not None:
            raise ValueError("group_openids 仅适用于群聊命令面板")
        if user_openids is None:
            raise ValueError("定向单聊命令面板必须提供 user_openids")
        return {"user_openids": validate_openid_list(user_openids, "user_openids")}
    if scope == "group":
        if user_openids is not None:
            raise ValueError("user_openids 仅适用于单聊命令面板")
        if group_openids is None:
            raise ValueError("定向群聊命令面板必须提供 group_openids")
        return {"group_openids": validate_openid_list(group_openids, "group_openids")}
    raise ValueError("定向命令面板仅支持 c2c 与 group 场景")


def validate_strategy_groups(
    group_openids: Optional[Sequence[str]],
    group_ids: Optional[Sequence[Union[int, str]]],
    *,
    required: bool,
) -> Dict[str, List[Any]]:
    """校验入群自动审批策略的目标群列表，``group_openids`` 与 ``group_ids`` 互斥。"""

    if group_openids is not None and group_ids is not None:
        raise ValueError("group_openids 与 group_ids 不能同时提供")
    if group_openids is None and group_ids is None:
        if required:
            raise ValueError("group_openids 与 group_ids 必须提供其一")
        return {}
    if group_openids is not None:
        values = validate_bounded_list(group_openids, "group_openids", 100)
        if any(not isinstance(value, str) or not value for value in values):
            raise ValueError("group_openids 必须仅包含非空字符串")
        return {"group_openids": values}
    values = validate_bounded_list(group_ids, "group_ids", 100)
    if any(isinstance(value, bool) or not isinstance(value, (int, str)) for value in values):
        raise ValueError("group_ids 必须仅包含整数或字符串")
    return {"group_ids": values}


__all__ = (
    "text_width",
    "validate_bounded_list",
    "validate_digest",
    "validate_https_url",
    "validate_media_image_content_type",
    "validate_menu",
    "validate_openid_list",
    "validate_optional_list",
    "validate_page_limit",
    "validate_panel",
    "validate_panel_scope",
    "validate_panel_targets",
    "validate_required_text",
    "validate_strategy_groups",
)
