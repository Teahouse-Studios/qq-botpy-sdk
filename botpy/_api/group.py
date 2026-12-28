# -*- coding: utf-8 -*-
from collections.abc import Sequence
from typing import Any, Dict, Mapping, Optional, Union
import warnings

from ..http import Route
from ..types import group
from .validation import (
    validate_bounded_list,
    validate_openid_list,
    validate_page_limit,
    validate_required_text,
    validate_strategy_groups,
)


class GroupAPIMixin:
    """群信息、群成员、群黑名单、入群审批与自动审批策略相关接口。"""

    async def get_group_info(self, group_openid: str) -> group.GroupInfo:
        """获取指定群的基本信息，目标群聊已注销时平台返回错误代码 ``40011028``。"""

        route = Route("GET", "/v2/groups/{group_openid}/info", group_openid=group_openid)
        return await self._http.request(route)

    async def get_group_bot_state(self, group_openid: str) -> group.GroupBotState:
        """获取机器人在指定群中的状态，目标群聊已注销时平台返回错误代码 ``40011028``。"""

        route = Route("GET", "/v2/groups/{group_openid}/bot_state", group_openid=group_openid)
        return await self._http.request(route)

    async def get_group_announces(
        self,
        group_openid: str,
        *,
        cursor: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> group.GroupAnnouncementList:
        """分页查询群公告列表（公告与入群须知合并，按时间降序排列）。

        入群须知仅在首页返回且排列在最前，``next_cursor`` 为空表示没有更多记录。
        目标群聊已注销时平台返回错误代码 ``40011028``。

        :param group_openid: 目标群 OpenID。
        :param cursor: 下一页游标，首页不传。
        :param limit: 单页数量，默认 10，最大 50。
        :return: 群公告列表字典数据。
        """

        if cursor is not None and not isinstance(cursor, str):
            raise TypeError("cursor 必须为字符串或 None")
        if limit is not None:
            validate_page_limit(limit, maximum=50)
        params: Dict[str, Any] = {}
        if cursor is not None:
            params["cursor"] = cursor
        if limit is not None:
            params["limit"] = limit
        route = Route("GET", "/v2/groups/{group_openid}/announces", group_openid=group_openid)
        return await self._http.request(route, params=params or None)

    async def generate_url_link(self, callback_data: Optional[str] = None) -> group.ShareLink:
        """生成带自定义参数的机器人分享链接，用于邀请用户添加机器人为好友。

        :param callback_data: 用户通过该链接添加机器人时回传给后台的数据，最长 32 个字符。
        :return: 响应字典数据，分享链接位于 ``data["url"]``。
        """

        if callback_data is not None:
            if not isinstance(callback_data, str):
                raise TypeError("callback_data 必须为字符串或 None")
            if len(callback_data) > 32:
                raise ValueError("callback_data 长度不能超过 32 个字符")
        payload: Dict[str, Any] = {}
        if callback_data is not None:
            payload["callback_data"] = callback_data
        route = Route("POST", "/v2/generate_url_link")
        return await self._http.request(route, json=payload)

    async def get_group_members(
        self,
        group_openid: str,
        *,
        cursor: Optional[str] = None,
    ) -> group.GroupMemberList:
        """分页获取群成员列表，单页最多返回 30 位成员。

        该接口为内邀能力，应用无接口访问权限时平台返回错误代码 ``11253``。
        """

        if cursor is not None and not isinstance(cursor, str):
            raise TypeError("cursor 必须为字符串或 None")
        params = {"cursor": cursor} if cursor is not None else None
        route = Route("GET", "/v2/groups/{group_openid}/members", group_openid=group_openid)
        return await self._http.request(route, params=params)

    async def get_group_member(self, group_openid: str, member_openid: str) -> group.GroupMember:
        """获取指定群成员的详细信息，群已解散时返回 ``40011028``，无接口访问权限时返回 ``11253``。"""

        validate_required_text(member_openid, "member_openid")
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
        add_to_member_blacklist: Optional[bool] = None,
    ) -> group.BatchRemoveMembersResult:
        """批量移除群成员，单次最多 20 人。

        机器人未启用移除群成员开关时平台返回错误代码 ``40103011``，群主未启用该权限开关时返回 ``40103012``。

        :param group_openid: 目标群聊 OpenID。
        :param member_openids: 要移除的成员 OpenID 序列，单次最多 20 项。
        :param add_to_member_blacklist: 已废弃的历史兼容参数，传入非 ``None`` 值时触发
            ``DeprecationWarning`` 并忽略该参数。
        :return: 批量移除结果字典数据，成功时 ``remove_members_result`` 为 ``"success"``。
        """

        members = validate_openid_list(member_openids, "member_openids")
        if add_to_member_blacklist is not None:
            if not isinstance(add_to_member_blacklist, bool):
                raise TypeError("add_to_member_blacklist 必须为布尔值或 None")
            warnings.warn(
                "POST /v2/groups/{group_openid}/batch_remove_members 不支持 add_to_member_blacklist 字段，"
                "该参数仅为历史兼容保留。若需要加入群黑名单，请调用 add_group_member_blacklist()。",
                DeprecationWarning,
                stacklevel=2,
            )
        payload = {"member_openids": members}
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
        """分页查询群黑名单列表，``limit`` 默认 20，最大 100。"""

        validate_page_limit(limit)
        if cursor is not None and not isinstance(cursor, str):
            raise TypeError("cursor 必须为字符串或 None")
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

        仅当目标用户不在群中时才能加入群黑名单。
        """

        if op not in {"add", "del"}:
            raise ValueError("op 必须为 'add' 或 'del'")
        members = validate_openid_list(member_openids, "member_openids")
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
        """分页获取群入群申请列表，``limit`` 默认 20，最大 50，要求机器人具备群管理员身份。"""

        validate_page_limit(limit, maximum=50)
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
            raise ValueError("op 必须为 'approve' 或 'decline'")
        if not isinstance(add_to_member_blacklist, bool):
            raise TypeError("add_to_member_blacklist 必须为布尔值")
        if op == "approve" and (reject_reason is not None or add_to_member_blacklist):
            raise ValueError("仅当 op='decline' 时允许传入拒绝相关参数")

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
        """通过 1 条入群申请。"""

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
        """拒绝 1 条入群申请，并可选择同时加入群黑名单。"""

        return await self.handle_group_join_request(
            group_openid,
            member_openid,
            op="decline",
            join_request_id=join_request_id,
            reject_reason=reject_reason,
            add_to_member_blacklist=add_to_member_blacklist,
        )

    async def get_group_mute_setting(self, group_openid: str) -> group.GroupMuteSetting:
        """查询群级和成员级禁止发言状态，要求机器人具备群管理员身份。"""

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
        """批量新增、更新或解除群成员禁止发言状态，单次最多 20 人。"""

        member_items = validate_bounded_list(members, "members", 20)
        payload_members = []
        for item in member_items:
            if not isinstance(item, Mapping):
                raise TypeError("members 中的每一项必须为映射类型")
            op = item.get("op")
            member_openid = item.get("member_openid")
            if op not in {"add", "update", "del"}:
                raise ValueError("成员禁止发言操作 op 必须为 'add'、'update' 或 'del'")
            if not isinstance(member_openid, str) or not member_openid:
                raise ValueError("member_openid 必须为非空字符串")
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
        """分页获取当前生效中的入群自动审批策略，``limit`` 默认 20，最大 50。"""

        validate_page_limit(limit, maximum=50)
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
        """创建入群自动审批策略，群 OpenID 列表与群号列表必须二选一。"""

        if is_enable not in {"on", "off"}:
            raise ValueError("is_enable 必须为 'on' 或 'off'")
        if remark is not None and len(remark) > 255:
            raise ValueError("remark 长度不能超过 255 个字符")
        payload: Dict[str, Any] = validate_strategy_groups(group_openids, group_ids, required=True)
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
                raise ValueError("is_enable 必须为 'on' 或 'off'")
            payload["is_enable"] = is_enable
        if expire_at is not None:
            payload["expire_at"] = expire_at
        if remark is not None:
            if len(remark) > 255:
                raise ValueError("remark 长度不能超过 255 个字符")
            payload["remark"] = remark
        if group_action is not None:
            if not isinstance(group_action, Mapping):
                raise TypeError("group_action 必须为映射类型")
            op = group_action.get("op")
            if op not in {"add", "del"}:
                raise ValueError("group_action.op 必须为 'add' 或 'del'")
            targets = validate_strategy_groups(
                group_action.get("group_openids"),
                group_action.get("group_ids"),
                required=True,
            )
            payload["group_action"] = {"op": op, **targets}
        if not payload:
            raise ValueError("至少需要提供一个要更新的策略字段")

        route = Route(
            "PATCH",
            "/v2/groups/join_approval_strategy/{strategy_id}",
            strategy_id=strategy_id,
        )
        return await self._http.request(route, json=payload)

    async def delete_group_join_approval_strategy(self, strategy_id: str) -> Any:
        """删除 1 条入群自动审批策略。"""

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
            raise ValueError("op 必须为 'add' 或 'del'")
        users = validate_bounded_list(whitelist_users, "whitelist_users", 10000)
        if any(not isinstance(value, str) or not value for value in users):
            raise ValueError("whitelist_users 必须仅包含非空字符串")
        route = Route(
            "POST",
            "/v2/groups/join_approval_strategy/{strategy_id}/whitelist_users",
            strategy_id=strategy_id,
        )
        return await self._http.request(route, json={"op": op, "whitelist_users": users})
