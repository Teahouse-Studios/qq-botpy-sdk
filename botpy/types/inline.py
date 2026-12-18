from collections.abc import Mapping
from typing import Any, List, Literal, Optional, Tuple, TypedDict


class Permission(TypedDict, total=False):
    type: int
    specify_role_ids: List[str]
    specify_user_ids: List[str]


class RenderData(TypedDict, total=False):
    label: str
    visited_label: str
    style: int


class Modal(TypedDict, total=False):
    content: str
    confirm_text: str
    cancel_text: str


class Action(TypedDict, total=False):
    type: int
    permission: Permission
    click_limit: int
    data: str
    at_bot_show_channel_list: bool
    unsupport_tips: str
    enter: bool
    reply: bool
    anchor: int
    modal: Modal


class Button(TypedDict, total=False):
    small: bool
    id: str
    render_data: RenderData
    action: Action
    group_id: str


class KeyboardRow(TypedDict, total=False):
    buttons: List[Button]


class KeyboardStyle(TypedDict, total=False):
    font_size: Literal["small"]


class _KeyboardContentOptions(TypedDict, total=False):
    style: KeyboardStyle


class KeyboardContent(_KeyboardContentOptions, total=False):
    rows: List[KeyboardRow]


class Keyboard(TypedDict, total=False):
    id: str
    content: KeyboardContent
    small: bool


_SMALL_BUTTON_NESTED_KEYS = ("data", "buttons", "button", "content", "rows")


def _scan_small_setting(value: Any) -> Tuple[bool, Optional[bool]]:
    if isinstance(value, Mapping):
        has_small = "small" in value
        direct_setting = value.get("small")
        explicit: Optional[bool] = direct_setting if isinstance(direct_setting, bool) else None
        if explicit is None:
            style = value.get("style")
            if isinstance(style, Mapping) and style.get("font_size") == "small":
                explicit = True

        nested_setting: Optional[bool] = None
        for key, item in value.items():
            if key == "small":
                continue
            child_has_small, child_setting = _scan_small_setting(item)
            if child_has_small:
                has_small = True
            if explicit is None and key in _SMALL_BUTTON_NESTED_KEYS:
                if child_setting is True:
                    nested_setting = True
                elif child_setting is False and nested_setting is None:
                    nested_setting = False
        return has_small, explicit if explicit is not None else nested_setting

    if isinstance(value, (list, tuple)):
        has_small = False
        nested_setting = None
        for item in value:
            child_has_small, child_setting = _scan_small_setting(item)
            if child_has_small:
                has_small = True
            if child_setting is True:
                nested_setting = True
            elif child_setting is False and nested_setting is None:
                nested_setting = False
        return has_small, nested_setting

    return False, None


def _transform_keyboard(value: Any, small_setting: Optional[bool], *, apply_style: bool) -> Any:
    if isinstance(value, Mapping):
        has_rows = "rows" in value
        result: dict[str, Any] = {}
        for key, item in value.items():
            if key == "small":
                continue
            child_apply = apply_style and not has_rows and key == "content"
            result[key] = _transform_keyboard(item, small_setting, apply_style=child_apply)

        if apply_style and has_rows and small_setting is not None:
            style = result.get("style")
            style_result = dict(style) if isinstance(style, Mapping) else {}
            if small_setting:
                style_result["font_size"] = "small"
                result["style"] = style_result
            elif style_result.get("font_size") == "small":
                style_result.pop("font_size", None)
                if style_result:
                    result["style"] = style_result
                else:
                    result.pop("style", None)
        return result

    if isinstance(value, list):
        return [_transform_keyboard(item, small_setting, apply_style=False) for item in value]
    if isinstance(value, tuple):
        return tuple(_transform_keyboard(item, small_setting, apply_style=False) for item in value)
    return value


def normalize_keyboard(keyboard: Mapping[str, Any]) -> dict:
    """将 SDK 的 ``small`` 快捷选项转换为 QQ 平台的按钮键盘请求格式。

    当输入不包含 ``small`` 键时直接返回原字典以避免冗余拷贝。
    存在 ``small`` 键时在单次遍历中移除该键并更新 ``style.font_size``，同时保持调用方输入不变。

    :param keyboard: 原始按钮键盘配置字典。
    :return: 规范化后的按钮键盘字典。
    """

    if not isinstance(keyboard, Mapping):
        return keyboard

    has_small, small_setting = _scan_small_setting(keyboard)
    if not has_small:
        return keyboard if isinstance(keyboard, dict) else dict(keyboard)
    return _transform_keyboard(keyboard, small_setting, apply_style=True)
