from typing import TYPE_CHECKING, Any, Dict

if TYPE_CHECKING:
    from .api import BotAPI


class GroupManageEvent:
    __slots__ = (
        "_api",
        "event_id",
        "timestamp",
        "group_openid",
        "op_member_openid",
        "union_group_openid",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: Dict):
        self._api = api
        self.event_id = event_id
        self.timestamp = data.get("timestamp", None)
        self.group_openid = data.get("group_openid", None)
        self.op_member_openid = data.get("op_member_openid", None)
        self.union_group_openid = data.get("union_group_openid", None)

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})


class C2CManageEvent:
    __slots__ = (
        "_api",
        "event_id",
        "timestamp",
        "openid",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: Dict):
        self._api = api
        self.event_id = event_id
        self.timestamp = data.get("timestamp", None)
        self.openid = data.get("openid", None)

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})


class GroupMemberEvent:
    __slots__ = (
        "_api",
        "event_id",
        "timestamp",
        "group_openid",
        "member_openid",
        "user_openid",
        "union_group_openid",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: Dict):
        self._api = api
        self.event_id = event_id
        self.timestamp = data.get("timestamp", None)
        self.group_openid = data.get("group_openid", None)
        self.member_openid = data.get("member_openid", None)
        self.user_openid = data.get("user_openid", None)
        self.union_group_openid = data.get("union_group_openid", None)

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})


class GroupBotProactiveMsgChangeEvent:
    """机器人主动消息开关变更事件（``GROUP_BOT_PROACTIVE_MSG_CHANGE``）。"""

    __slots__ = (
        "_api",
        "event_id",
        "timestamp",
        "group_openid",
        "bot_openid",
        "op_member_openid",
        "allow_proactive_msg",
        "previous_allow_proactive_msg",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: Dict):
        self._api = api
        self.event_id = event_id
        self.timestamp = data.get("timestamp", None)
        self.group_openid = data.get("group_openid", None)
        self.bot_openid = data.get("bot_openid", None)
        self.op_member_openid = data.get("op_member_openid", None)
        self.allow_proactive_msg = data.get("allow_proactive_msg", None)
        self.previous_allow_proactive_msg = data.get("previous_allow_proactive_msg", None)

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})


class GroupBotRecvScopeChangeEvent:
    """机器人接收消息范围变更事件（``GROUP_BOT_RECV_SCOPE_CHANGE``）。"""

    __slots__ = (
        "_api",
        "event_id",
        "timestamp",
        "group_openid",
        "bot_openid",
        "op_member_openid",
        "recv_msg_setting",
        "previous_recv_msg_setting",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: Dict):
        self._api = api
        self.event_id = event_id
        self.timestamp = data.get("timestamp", None)
        self.group_openid = data.get("group_openid", None)
        self.bot_openid = data.get("bot_openid", None)
        self.op_member_openid = data.get("op_member_openid", None)
        self.recv_msg_setting = data.get("recv_msg_setting", None)
        self.previous_recv_msg_setting = data.get("previous_recv_msg_setting", None)

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})


class GroupMemberRoleChangeEvent:
    """群成员角色变更事件（``GROUP_MEMBER_ROLE_CHANGE``）。"""

    __slots__ = (
        "_api",
        "event_id",
        "timestamp",
        "group_openid",
        "member_openid",
        "op_member_openid",
        "member_role",
        "previous_member_role",
        "admin_permissions",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: Dict):
        self._api = api
        self.event_id = event_id
        self.timestamp = data.get("timestamp", None)
        self.group_openid = data.get("group_openid", None)
        self.member_openid = data.get("member_openid", None)
        self.op_member_openid = data.get("op_member_openid", None)
        self.member_role = data.get("member_role", None)
        self.previous_member_role = data.get("previous_member_role", None)
        self.admin_permissions = list(data.get("admin_permissions") or [])

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})


class GroupBotPermissionChangeEvent:
    """机器人管理员权限变更事件（``GROUP_BOT_PERMISSION_CHANGE``）。"""

    __slots__ = (
        "_api",
        "event_id",
        "timestamp",
        "group_openid",
        "bot_openid",
        "op_member_openid",
        "changes",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: Dict):
        self._api = api
        self.event_id = event_id
        self.timestamp = data.get("timestamp", None)
        self.group_openid = data.get("group_openid", None)
        self.bot_openid = data.get("bot_openid", None)
        self.op_member_openid = data.get("op_member_openid", None)
        self.changes = list(data.get("changes") or [])

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})


class GroupJoinRequestEvent:
    __slots__ = (
        "_api",
        "event_id",
        "group_openid",
        "join_request_id",
        "risk_tips",
        "union_openid",
        "member_openid",
        "username",
        "apply_at",
        "apply_source",
        "invited_by",
        "bot",
        "verify_info",
        "auto_approved",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: Dict):
        self._api = api
        self.event_id = event_id
        self.group_openid = data.get("group_openid", None)
        self.join_request_id = data.get("join_request_id", None)
        self.risk_tips = data.get("risk_tips", None)
        self.union_openid = data.get("union_openid", None)
        self.member_openid = data.get("member_openid", None)
        self.username = data.get("username", None)
        self.apply_at = data.get("apply_at", None)
        self.apply_source = data.get("apply_source", None)
        self.invited_by = data.get("invited_by", None)
        self.bot = data.get("bot", None)
        self.verify_info = data.get("verify_info", None)
        self.auto_approved = data.get("auto_approved", None)

    async def approve(self):
        """通过当前入群申请。"""

        if not self.group_openid or not self.member_openid:
            raise ValueError("通过入群申请需要提供 group_openid 和 member_openid")
        return await self._api.approve_group_join_request(
            self.group_openid,
            self.member_openid,
            join_request_id=self.join_request_id,
        )

    async def decline(self, *, reject_reason=None, add_to_member_blacklist=False):
        """拒绝当前入群申请，并可选择同时加入群黑名单。"""

        if not self.group_openid or not self.member_openid:
            raise ValueError("拒绝入群申请需要提供 group_openid 和 member_openid")
        return await self._api.decline_group_join_request(
            self.group_openid,
            self.member_openid,
            join_request_id=self.join_request_id,
            reject_reason=reject_reason,
            add_to_member_blacklist=add_to_member_blacklist,
        )

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})
