# 群管理 API 与事件

这些接口使用群 OpenID，并要求机器人具备对应的群权限。入群申请、禁言和自动审批策略通常要求机器人是群管理员；
群基本信息、机器人群内状态和群成员管理接口还可能需要平台白名单权限（无权限时平台返回 `11253`）。

## API 列表

| SDK 方法 | 平台接口 |
| --- | --- |
| `get_group_info()` | 获取群基本信息 |
| `get_group_bot_state()` | 获取机器人群内状态 |
| `get_group_announces()` | 分页查询群公告列表（含入群须知） |
| `get_group_members()` | 分页获取群成员列表 |
| `get_group_member()` | 获取群成员信息 |
| `batch_remove_group_members()` | 批量移除群成员，可同时拉黑 |
| `get_group_member_blacklist()` | 分页查询群黑名单 |
| `update_group_member_blacklist()` | 批量加入或移出群黑名单 |
| `add_group_member_blacklist()` | 加入群黑名单的便捷方法 |
| `remove_group_member_blacklist()` | 移出群黑名单的便捷方法 |
| `get_group_join_requests()` | 分页拉取入群申请 |
| `approve_group_join_request()` | 通过入群申请 |
| `decline_group_join_request()` | 拒绝入群申请，可同时拉黑 |
| `handle_group_join_request()` | 使用 `approve` / `decline` 执行通用审批 |
| `get_group_mute_setting()` | 查询全员及成员禁言状态 |
| `set_group_member_mutes()` | 批量增加、更新或解除成员禁言 |
| `get_group_join_approval_strategies()` | 查询自动审批策略 |
| `create_group_join_approval_strategy()` | 创建自动审批策略 |
| `update_group_join_approval_strategy()` | 修改自动审批策略 |
| `delete_group_join_approval_strategy()` | 删除自动审批策略 |
| `execute_group_join_approval_strategy()` | 对关联群执行全量扫描 |
| `update_group_join_approval_whitelist()` | 增删策略白名单 QQ 号码 |

## 群基本信息与机器人状态

```python
info = await client.api.get_group_info(group_openid)
print(info["group_name"], info["group_member_num"], info["group_tags"], info.get("union_group_openid"))
print(info.get("owner_openid"), info.get("owner_union_openid"))

state = await client.api.get_group_bot_state(group_openid)
print(state["member_openid"], state["joined_at"], state["member_role"])
for item in state.get("admin_permissions", []):
    print(item["permission"], item["group_authorized"])
```

`union_group_openid` 是群在第三方应用间的统一标识，仅在群绑定第三方应用时返回。
`owner_openid` 是群主 openid；`owner_union_openid` 是群主在应用/开放平台下的统一标识（如有）。
`joined_at` 为 RFC3339 时间字符串。`recv_msg_setting` 可能为 `all`、`only_mention`
或 `mention_and_context`；`member_role` 可能为 `member`、`owner` 或 `admin`。
`admin_permissions` 是机器人管理员权限项及群主授权状态，固定返回 3 项，`permission` 为
`remove_member`、`recall_others_message` 或 `at_all_members`，`group_authorized` 表示群主是否授权。

`get_group_info` 的频率限制为 30 QPS（按 appid 维度），`get_group_bot_state` 为 30 QPM，
且仅对具备白名单权限的机器人开放。无权限时平台可能返回错误码 `11253`。

## 群公告列表

`get_group_announces(group_openid, *, cursor=None, limit=None)` 分页查询群公告与入群须知，
频率限制 30 QPS。`limit` 默认 10、最大 50；`cursor` 首页不传或传空串，后续传上一页返回的
`next_cursor`，为空串表示没有更多。仅白名单机器人可用，无权限时平台可能返回 `11253`。

```python
result = await client.api.get_group_announces(group_openid, limit=20)
for item in result["announces"]:
    print(item["type"], item["pinned"], item["publish_time"], item["content"])
    print(item["publisher_openid"], item["publisher_name"], item["read_count"], item["images"])

while result["next_cursor"]:
    result = await client.api.get_group_announces(group_openid, cursor=result["next_cursor"], limit=20)
```

`announces` 按时间倒序合并公告与入群须知；入群须知（`type == "instruction"`）仅在首页出现且排在最前。
`publish_time` 为 RFC3339 字符串；入群须知的 `pinned` 恒为 `false`、`read_count` 恒为 `0`。
完整字段定义见 `botpy.types.group.GroupAnnouncement` 与 `GroupAnnouncementList`。

## 群成员管理

群成员管理接口目前为内邀能力，仅对白名单机器人开放。成员列表单页最多返回 30 人；
群黑名单单页默认 20 人、最大 100 人。分页游标为 `next_cursor`，空串表示已到末页。

```python
result = await client.api.get_group_members(group_openid)
for member in result["members"]:
    print(member["member_openid"], member["username"], member["member_role"])

while result["next_cursor"]:
    result = await client.api.get_group_members(group_openid, cursor=result["next_cursor"])

member = await client.api.get_group_member(group_openid, member_openid)
print(member["joined_at"], member["union_openid"])
```

批量移除成员（单次最多 20 人），可选择同时加入群黑名单：

```python
result = await client.api.batch_remove_group_members(
    group_openid,
    [member_openid],
    add_to_member_blacklist=True,
)
print(result["remove_members_result"], result["add_to_member_blacklist_fail_openids"])
```

查询并操作群黑名单（单次最多 20 人）。只有目标用户不在群中时才能加入群黑名单：

```python
blacklist = await client.api.get_group_member_blacklist(group_openid, limit=50)
for user in blacklist["users"]:
    print(user["member_openid"], user["banned_at"])

await client.api.add_group_member_blacklist(group_openid, [member_openid])
await client.api.remove_group_member_blacklist(group_openid, [member_openid])

# 等价的通用写法：
await client.api.update_group_member_blacklist(
    group_openid,
    op="del",
    member_openids=[member_openid],
)
```

加入或移出失败的 OpenID 会出现在响应的 `fail_openids` 列表中。

## 入群申请

```python
requests = await client.api.get_group_join_requests(
    group_openid,
    cursor=None,
    limit=20,
)

for request in requests["list"]:
    await client.api.approve_group_join_request(
        group_openid,
        request["member_openid"],
        join_request_id=request["join_request_id"],
    )
```

拒绝并加入群黑名单：

```python
await client.api.decline_group_join_request(
    group_openid,
    member_openid,
    join_request_id=join_request_id,
    reject_reason="未通过验证",
    add_to_member_blacklist=True,
)
```

## 成员禁言

```python
setting = await client.api.get_group_mute_setting(group_openid)

await client.api.set_group_member_mutes(
    group_openid,
    [
        {
            "op": "add",
            "member_openid": member_openid,
            "mute_expire_at": "2026-08-12T12:00:00+08:00",
        }
    ],
)

await client.api.set_group_member_mutes(
    group_openid,
    [{"op": "del", "member_openid": member_openid, "mute_expire_at": ""}],
)
```

单次最多设置 10 个成员。`op` 支持 `add`、`update` 和 `del`。

## 自动审批策略

创建策略时，`group_openids` 和 `group_ids` 必须二选一：

```python
strategy = await client.api.create_group_join_approval_strategy(
    group_openids=[group_openid],
    is_enable="on",
    remark="内部用户自动审批",
)

strategy_id = strategy["strategy_id"]
await client.api.update_group_join_approval_whitelist(
    strategy_id,
    op="add",
    whitelist_users=["1234567", "1234568"],
)
await client.api.execute_group_join_approval_strategy(strategy_id)
```

每个机器人最多创建 20 个策略。关联群列表单次最多 100 个，白名单单次最多修改 10000 个号码。
白名单号码应使用字符串，避免跨语言调用时发生整数精度问题。

## 群事件

群机器人管理和入群申请事件使用 `GROUP_AND_C2C_EVENT (1 << 25)`，群成员加入、退出事件使用 `GROUP_MEMBER_EVENT (1 << 24)`：

```python
intents = botpy.Intents(public_messages=True, group_member_event=True)
```

| 回调 | 事件对象 | Intent |
| --- | --- | --- |
| `on_group_add_robot` | `GroupManageEvent` | `public_messages` |
| `on_group_del_robot` | `GroupManageEvent` | `public_messages` |
| `on_group_msg_receive` | `GroupManageEvent` | `public_messages` |
| `on_group_msg_reject` | `GroupManageEvent` | `public_messages` |
| `on_group_member_add` | `GroupMemberEvent` | `group_member_event` |
| `on_group_member_remove` | `GroupMemberEvent` | `group_member_event` |
| `on_group_join_request` | `GroupJoinRequestEvent` | `public_messages` |
| `on_group_bot_proactive_msg_change` | `GroupBotProactiveMsgChangeEvent` | `public_messages` |
| `on_group_bot_recv_scope_change` | `GroupBotRecvScopeChangeEvent` | `public_messages` |
| `on_group_member_role_change` | `GroupMemberRoleChangeEvent` | `public_messages` |
| `on_group_bot_permission_change` | `GroupBotPermissionChangeEvent` | `public_messages` |

```python
from botpy.manage import (
    GroupBotPermissionChangeEvent,
    GroupBotProactiveMsgChangeEvent,
    GroupBotRecvScopeChangeEvent,
    GroupJoinRequestEvent,
    GroupMemberEvent,
    GroupMemberRoleChangeEvent,
)


class MyClient(botpy.Client):
    async def on_group_member_add(self, event: GroupMemberEvent):
        print(event.group_openid, event.member_openid, event.user_openid, event.union_group_openid)

    async def on_group_join_request(self, event: GroupJoinRequestEvent):
        if event.auto_approved:
            print("自动审批策略：", event.auto_approved["strategy_id"])
            return
        await event.approve()

    async def on_group_bot_proactive_msg_change(self, event: GroupBotProactiveMsgChangeEvent):
        print(event.event_id, event.group_openid, event.bot_openid, event.op_member_openid)
        print(event.allow_proactive_msg, event.previous_allow_proactive_msg)

    async def on_group_bot_recv_scope_change(self, event: GroupBotRecvScopeChangeEvent):
        print(event.group_openid, event.bot_openid, event.op_member_openid)
        print(event.recv_msg_setting, event.previous_recv_msg_setting)

    async def on_group_member_role_change(self, event: GroupMemberRoleChangeEvent):
        print(event.group_openid, event.member_openid, event.op_member_openid)
        print(event.member_role, event.previous_member_role, event.admin_permissions)

    async def on_group_bot_permission_change(self, event: GroupBotPermissionChangeEvent):
        print(event.event_id, event.group_openid, event.bot_openid, event.op_member_openid)
        for change in event.changes:
            print(change.get("permission"), change.get("enabled"))
```

四个新事件均需 `public_messages`（`GROUP_AND_C2C_EVENT`），事件对象带 `event_id` 与 `timestamp`：

- `GROUP_BOT_PROACTIVE_MSG_CHANGE`：机器人主动消息开关变更，字段 `allow_proactive_msg`（当前是否接收主动推送）、`previous_allow_proactive_msg`（变更前状态）。
- `GROUP_BOT_RECV_SCOPE_CHANGE`：机器人接收消息范围变更，字段 `recv_msg_setting` 与 `previous_recv_msg_setting`，取值为 `all` / `only_mention` / `mention_and_context`。
- `GROUP_MEMBER_ROLE_CHANGE`：群成员角色变更，字段 `member_openid`、`member_role`、`previous_member_role`、`admin_permissions`（每项含 `permission`、`group_authorized`）及操作者 `op_member_openid`。
- `GROUP_BOT_PERMISSION_CHANGE`：机器人管理员权限变更，`changes` 列表中每项含 `permission`（`remove_member` / `recall_others_message` / `at_all_members`）与 `enabled`。

这些字段按平台当前返回原样保存在事件对象上，平台未返回时为 `None` 或空列表；SDK 不对枚举值做额外过滤。

`GROUP_ADD_ROBOT`、`GROUP_DEL_ROBOT`、`GROUP_MEMBER_ADD`、`GROUP_MEMBER_REMOVE` 事件会在事件对象上提供
`union_group_openid`（群绑定第三方应用时有效）。`GROUP_JOIN_REQUEST`、`GROUP_MSG_RECEIVE` 和
`GROUP_MSG_REJECT` 事件不包含该字段。

`GroupJoinRequestEvent.approve()` 和 `decline()` 会自动携带事件中的群 OpenID、成员 OpenID 与申请 ID。
例如：`await event.decline(reject_reason="未通过验证", add_to_member_blacklist=True)`。

旧版本曾将成员事件分发为 `on_message_group_member_add` 和 `on_message_group_member_remove`。新代码应使用
`on_group_member_add` 和 `on_group_member_remove`；SDK 在未定义新回调时仍会回退调用旧名称。
