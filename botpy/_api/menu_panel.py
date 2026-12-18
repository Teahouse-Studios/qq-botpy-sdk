# -*- coding: utf-8 -*-
from collections.abc import Sequence
from typing import Any, Dict, Optional

from ..http import Route
from ..types import menu, panel
from .validation import (
    validate_menu,
    validate_openid_list,
    validate_page_limit,
    validate_panel,
    validate_panel_scope,
    validate_panel_targets,
    validate_required_text,
)


class MenuPanelAPIMixin:
    """单聊自定义菜单与命令面板管理相关接口。"""

    async def get_menu(self) -> menu.GlobalMenuResponse:
        """查询当前生效的单聊全局自定义菜单。"""

        route = Route("GET", "/v2/menu")
        return await self._http.request(route)

    async def update_menu(self, menu_config: menu.Menu) -> menu.MenuVersionResponse:
        """全量覆盖当前单聊全局自定义菜单。"""

        validated_menu = validate_menu(menu_config)
        route = Route("PUT", "/v2/menu")
        return await self._http.request(route, json={"menu": validated_menu})

    async def get_global_menu(self) -> menu.GlobalMenuResponse:
        """``get_menu`` 的语义化别名。"""

        return await self.get_menu()

    async def update_global_menu(self, menu_config: menu.Menu) -> menu.MenuVersionResponse:
        """``update_menu`` 的语义化别名。"""

        return await self.update_menu(menu_config)

    async def get_panels(
        self,
        scope: panel.PanelScope,
        *,
        cursor: Optional[str] = None,
        limit: int = 20,
    ) -> panel.PanelListResponse:
        """分页查询指定聊天场景中当前生效的命令面板。"""

        validate_panel_scope(scope)
        validate_page_limit(limit, maximum=50)
        if cursor is not None and not isinstance(cursor, str):
            raise TypeError("cursor 必须为字符串或 None")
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
        """创建命令面板，并可为单聊用户或群指定生效对象。"""

        targets = validate_panel_targets(
            scope,
            target_type,
            user_openids,
            group_openids,
        )
        payload: Dict[str, Any] = {
            "scope": scope,
            "target_type": target_type,
            "panel": validate_panel(panel_config),
            **targets,
        }
        route = Route("POST", "/v2/panels")
        return await self._http.request(route, json=payload)

    async def get_panel(self, panel_id: str) -> panel.PanelDetail:
        """查询指定命令面板的完整配置和关联对象。"""

        validate_required_text(panel_id, "panel_id")
        route = Route("GET", "/v2/panels/{panel_id}", panel_id=panel_id)
        return await self._http.request(route)

    async def update_panel(
        self,
        panel_id: str,
        panel_config: panel.Panel,
    ) -> panel.PanelVersionResponse:
        """全量覆盖指定命令面板的元素和备注。"""

        validate_required_text(panel_id, "panel_id")
        payload = {"panel": validate_panel(panel_config)}
        route = Route("PUT", "/v2/panels/{panel_id}", panel_id=panel_id)
        return await self._http.request(route, json=payload)

    async def delete_panel(self, panel_id: str) -> Any:
        """删除指定命令面板。"""

        validate_required_text(panel_id, "panel_id")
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
        """增加或移除定向（``specific``）命令面板的关联用户或群。"""

        validate_required_text(panel_id, "panel_id")
        if op not in {"add", "del"}:
            raise ValueError("op 必须为 'add' 或 'del'")
        if (user_openids is None) == (group_openids is None):
            raise ValueError("user_openids 与 group_openids 必须二选一提供")
        payload: Dict[str, Any] = {"op": op}
        if user_openids is not None:
            payload["user_openids"] = validate_openid_list(user_openids, "user_openids")
        else:
            payload["group_openids"] = validate_openid_list(group_openids, "group_openids")
        route = Route("PUT", "/v2/panels/{panel_id}/target", panel_id=panel_id)
        return await self._http.request(route, json=payload)
