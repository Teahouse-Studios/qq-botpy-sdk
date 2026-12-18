# 群管理接口与事件

本文介绍 `qq-botpy-sdk` 封装的群聊管理 REST 接口与对应事件回调，涵盖群信息、机器人状态、群公告、群成员、黑名单、入群审批、成员禁止发言与自动审批策略。

## 权限前提

群管理接口均以群 OpenID（`group_openid`）标识目标群聊，并受平台权限约束：

- 入群申请审批、成员禁止发言与自动审批策略通常要求机器人具备群管理员身份。
- 群基本信息、机器人群内状态、群公告与群成员管理接口通常要求平台白名单权限，缺少权限时平台会返回错误代码 `11253`。

## 接口速查表

| SDK 方法（`client.api`） | 用途 |
| --- | --- |
| `get_group_info()` | 获取群基本信息 |
| `get_group_bot_state()` | 获取机器人在群内的状态与管理员权限 |
| `get_group_announces()` | 分页查询群公告与入群须知 |
| `get_group_members()` | 分页获取群成员列表 |
| `get_group_member()` | 获取单个群成员详情 |
| `batch_remove_group_members()` | 批量移除群成员，支持同步加入群黑名单 |
| `get_group_member_blacklist()` | 分页查询群黑名单 |
| `update_group_member_blacklist()` | 批量加入或移出群黑名单（`op="add"` 或 `"del"`） |
| `add_group_member_blacklist()` | 批量加入群黑名单的便捷方法 |
| `remove_group_member_blacklist()` | 批量移出群黑名单的便捷方法 |
| `get_group_join_requests()` | 分页获取入群申请列表 |
| `approve_group_join_request()` | 通过入群申请 |
| `decline_group_join_request()` | 拒绝入群申请，支持同步加入群黑名单 |
| `handle_group_join_request()` | 按 `op="approve"` 或 `"decline"` 执行通用入群审批 |
| `get_group_mute_setting()` | 查询全员及成员禁止发言配置 |
| `set_group_member_mutes()` | 批量添加、修改或解除成员禁止发言 |
| `get_group_join_approval_strategies()` | 分页查询入群自动审批策略 |
| `create_group_join_approval_strategy()` | 创建入群自动审批策略 |
| `update_group_join_approval_strategy()` | 修改入群自动审批策略 |
| `delete_group_join_approval_strategy()` | 删除入群自动审批策略 |
| `execute_group_join_approval_strategy()` | 对策略关联群执行全量扫描 |
| `update_group_join_approval_whitelist()` | 增删自动审批策略白名单 QQ 号码 |

## 群基本信息与机器人状态

以下示例查询群聊基本信息与机器人在群内的状态：

```python
info = await client.api.get_group_info(group_openid)
print(
    info["group_name"],
    info["group_member_num"],
    info["group_tags"],
    info.get("union_group_openid"),
    info.get("owner_openid"),
    info.get("owner_union_openid"),
)

state = await client.api.get_group_bot_state(group_openid)
print(state["member_openid"], state["joined_at"], state["member_role"])
for item in state.get("admin_permissions", []):
    print(item["permission"], item["group_authorized"])
```

说明：

- `union_group_openid` 与 `owner_union_openid` 仅在群聊或群主绑定第三方应用时返回。
- `joined_at` 为 RFC 3339 时间字符串，`recv_msg_setting` 取值为 `"all"`、`"only_mention"` 或 `"mention_and_context"`，`member_role` 取值为 `"member"`、`"owner"` 或 `"admin"`。
- `admin_permissions` 固定包含 3 项管理员权限及群主授权状态（`group_authorized`），权限名称为 `"remove_member"`、`"recall_others_message"` 与 `"at_all_members"`。
- `get_group_info()` 的接口频率限制为 `30 QPS`（按 AppID 维度），`get_group_bot_state()` 为 `30 QPM`。

## 群公告列表

`get_group_announces(group_openid, *, cursor=None, limit=None)` 分页查询群公告与入群须知，频率限制为 `30 QPS`：

```python
result = await client.api.get_group_announces(group_openid, limit=20)
for item in result["announces"]:
    print(item["type"], item["pinned"], item["publish_time"], item["content"])
    print(item["publisher_openid"], item["publisher_name"], item["read_count"], item["images"])

while result["next_cursor"]:
    result = await client.api.get_group_announces(
        group_openid,
        cursor=result["next_cursor"],
        limit=20,
    )
```

说明：

- `limit` 默认值为 `10`，有效取值范围为 `1` 至 `50`（整数，拒绝布尔值）。`cursor` 为下一页游标字符串，首页省略，返回空字符串表示已到达末页。
- `announces` 按发布时间降序合并群公告（`type="announcement"`）与入群须知（`type="instruction"`）。入群须知仅在首页返回并排列在最前，且 `pinned` 恒为 `False`、`read_count` 恒为 `0`。
- 返回结构定义在 `botpy.types.group.GroupAnnouncement` 与 `GroupAnnouncementList`。

## 群成员与群黑名单

成员列表单页最多返回 `30` 人，黑名单单页默认 `20` 人、上限 `100` 人，均以 `next_cursor` 分页（空字符串表示末页）：

```python
result = await client.api.get_group_members(group_openid)
for member in result["members"]:
    print(member["member_openid"], member["username"], member["member_role"])

while result["next_cursor"]:
    result = await client.api.get_group_members(group_openid, cursor=result["next_cursor"])

detail = await client.api.get_group_member(group_openid, member_openid)
print(detail["joined_at"], detail.get("union_openid"))
```

批量移除群成员（单次上限 `20` 人）并可选择同步加入黑名单：

```python
result = await client.api.batch_remove_group_members(
    group_openid,
    [member_openid],
    add_to_member_blacklist=True,
)
print(result["remove_members_result"], result["add_to_member_blacklist_fail_openids"])
```

查询与维护群黑名单（单次上限 `20` 人）：

```python
blacklist = await client.api.get_group_member_blacklist(group_openid, limit=50)
for user in blacklist["users"]:
    print(user["member_openid"], user["banned_at"])

await client.api.add_group_member_blacklist(group_openid, [member_openid])
await client.api.remove_group_member_blacklist(group_openid, [member_openid])

# 等价的通用调用形式
await client.api.update_group_member_blacklist(
    group_openid,
    op="del",
    member_openids=[member_openid],
)
```

说明：

- 仅当目标用户已退出群聊时，才能通过黑名单接口将其加入群黑名单。
- 批量操作失败的成员 OpenID 返回在响应的 `fail_openids` 列表中。

## 入群申请审批

```python
requests = await client.api.get_group_join_requests(group_openid, cursor=None, limit=20)
for request in requests["list"]:
    await client.api.approve_group_join_request(
        group_openid,
        request["member_openid"],
        join_request_id=request["join_request_id"],
    )

await client.api.decline_group_join_request(
    group_openid,
    member_openid,
    join_request_id=join_request_id,
    reject_reason="未通过验证",
    add_to_member_blacklist=True,
)
```

在 `on_group_join_request` 回调中，也可以直接调用事件对象的便捷方法 `await event.approve()` 或 `await event.decline(reject_reason="...", add_to_member_blacklist=True)`。

## 成员禁止发言管理

```python
setting = await client.api.get_group_mute_setting(group_openid)

# 添加或更新成员禁止发言截止时间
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

# 解除成员禁止发言
await client.api.set_group_member_mutes(
    group_openid,
    [{"op": "del", "member_openid": member_openid, "mute_expire_at": ""}],
)
```

说明：

- `set_group_member_mutes()` 单次最多操作 `10` 名成员，`op` 支持 `"add"`、`"update"` 与 `"del"` 3 种操作。
- `mute_expire_at` 使用 RFC 3339 时间字符串，解除时传入空字符串。

## 入群自动审批策略

创建自动审批策略时，必须在 `group_openids` 与 `group_ids` 中二选一：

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

说明：

- 单个机器人最多创建 `20` 个自动审批策略。单次关联群列表上限为 `100` 个，白名单单次增删上限为 `10000` 个号码。
- `whitelist_users` 请统一传入字符串列表，避免跨语言序列化时发生整数精度丢失。

## 群管理与群成员事件

订阅以下事件需要启用 `public_messages`（`1 << 25`）或 `group_member_event`（`1 << 24`）：

```python
intents = botpy.Intents(public_messages=True, group_member_event=True)
```

| 回调方法 | 事件对象（`botpy.manage`） | Intent | 说明 |
| --- | --- | --- | --- |
| `on_group_add_robot` | `GroupManageEvent` | `public_messages` | 机器人加入群聊 |
| `on_group_del_robot` | `GroupManageEvent` | `public_messages` | 机器人退出群聊 |
| `on_group_join_request` | `GroupJoinRequestEvent` | `public_messages` | 用户申请加入群聊 |
| `on_group_bot_proactive_msg_change` | `GroupBotProactiveMsgChangeEvent` | `public_messages` | 机器人主动消息开关变更 |
| `on_group_bot_recv_scope_change` | `GroupBotRecvScopeChangeEvent` | `public_messages` | 机器人接收消息范围变更 |
| `on_group_member_role_change` | `GroupMemberRoleChangeEvent` | `public_messages` | 群成员角色变更 |
| `on_group_bot_permission_change` | `GroupBotPermissionChangeEvent` | `public_messages` | 机器人管理员权限变更 |
| `on_group_msg_receive` | `GroupManageEvent` | `public_messages` | 已下线，兼容保留并发出 `DeprecationWarning`，请迁移至 `on_group_bot_recv_scope_change` |
| `on_group_msg_reject` | `GroupManageEvent` | `public_messages` | 已下线，兼容保留并发出 `DeprecationWarning`，请迁移至 `on_group_bot_recv_scope_change` |
| `on_group_member_add` | `GroupMemberEvent` | `group_member_event` | 群成员加入群聊 |
| `on_group_member_remove` | `GroupMemberEvent` | `group_member_event` | 群成员退出或被移出群聊 |

以下示例监听群成员变更、入群申请与机器人群内权限变更事件：

```python
import botpy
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
            print("已由自动审批策略通过：", event.auto_approved["strategy_id"])
            return
        await event.approve()

    async def on_group_bot_proactive_msg_change(self, event: GroupBotProactiveMsgChangeEvent):
        print(event.group_openid, event.allow_proactive_msg, event.previous_allow_proactive_msg)

    async def on_group_bot_recv_scope_change(self, event: GroupBotRecvScopeChangeEvent):
        print(event.group_openid, event.recv_msg_setting, event.previous_recv_msg_setting)

    async def on_group_member_role_change(self, event: GroupMemberRoleChangeEvent):
        print(event.group_openid, event.member_openid, event.member_role, event.previous_member_role)

    async def on_group_bot_permission_change(self, event: GroupBotPermissionChangeEvent):
        for change in event.changes:
            print(change.get("permission"), change.get("enabled"))
```

说明：

- `GROUP_ADD_ROBOT`、`GROUP_DEL_ROBOT`、`GROUP_MEMBER_ADD` 与 `GROUP_MEMBER_REMOVE` 在群聊绑定第三方应用时携带 `union_group_openid`。
- 调用 `POST /v2/groups/{group_openid}/messages`（`client.api.post_group_message`）使用 `event_id` 回复事件时，平台支持的事件类型为 `INTERACTION_CREATE`、`GROUP_ADD_ROBOT` 与 `GROUP_BOT_RECV_SCOPE_CHANGE`。
- `GroupBotProactiveMsgChangeEvent`、`GroupBotRecvScopeChangeEvent`、`GroupMemberRoleChangeEvent` 与 `GroupBotPermissionChangeEvent` 均携带 `event_id`、`timestamp`、`group_openid` 与 `op_member_openid`。平台未返回的可选字段取值为 `None` 或空列表。
- 若子类未定义 `on_group_member_add` 或 `on_group_member_remove`，SDK 仍兼容回退至历史回调名称 `on_message_group_member_add` 与 `on_message_group_member_remove`。新代码请使用标准回调名称。

## 相关

- [事件监听与模型](events.md)
- [请求频率限制与排队](rate-limits.md)
- [消息发送、流式回复与交互](messaging.md)
