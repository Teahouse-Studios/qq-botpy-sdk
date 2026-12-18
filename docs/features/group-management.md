# 群管理接口与事件

本文介绍 `client.api` 封装的群聊管理 REST 接口与群管理事件回调，涵盖群信息、群公告、成员、黑名单、入群审批与成员禁止发言管理。

## 常用操作示例

群管理接口均以群 OpenID（`group_openid`）标识目标群聊。以下示例展示查询群信息、在回调中审批入群申请与设置成员禁止发言 3 类常用操作：

```python
import botpy
from botpy.manage import GroupJoinRequestEvent


class MyClient(botpy.Client):
    async def on_group_join_request(self, event: GroupJoinRequestEvent) -> None:
        if event.auto_approved:
            return
        await event.approve()

    async def inspect_and_mute(self, group_openid: str, member_openid: str) -> None:
        info = await self.api.get_group_info(group_openid)
        print(info["group_name"], info["group_member_num"])

        await self.api.set_group_member_mutes(
            group_openid,
            [
                {
                    "op": "add",
                    "member_openid": member_openid,
                    "mute_expire_at": "2026-08-12T12:00:00+08:00",
                }
            ],
        )


client = MyClient(intents=botpy.Intents(public_messages=True))
```

说明：

- 入群审批、成员禁止发言与自动审批策略通常要求机器人具备群管理员身份。
- 群信息、机器人状态、群公告与群成员接口通常要求平台白名单权限，缺少权限时平台返回错误代码 `11253`。

## 群信息、机器人状态与群公告

### 群基本信息与机器人状态

以下示例查询群聊基本信息以及机器人在群内的角色与管理员权限：

```python
info = await client.api.get_group_info(group_openid)
print(info["group_name"], info["group_member_num"], info["group_tags"])

state = await client.api.get_group_bot_state(group_openid)
print(state["member_openid"], state["member_role"], state["recv_msg_setting"])
for item in state.get("admin_permissions", []):
    print(item["permission"], item["group_authorized"])
```

说明：

- `get_group_info()` 返回字段中，`union_group_openid` 与 `owner_union_openid` 仅在群聊或群主绑定第三方应用时返回。
- `get_group_bot_state()` 中，`joined_at` 为 RFC 3339 时间字符串，`member_role` 取值为 `"member"`、`"owner"` 或 `"admin"`，`recv_msg_setting` 取值为 `"all"`、`"only_mention"` 或 `"mention_and_context"`。
- `admin_permissions` 固定列出 3 项管理员权限的群主授权状态（`group_authorized`），权限名称分别为 `"remove_member"`、`"recall_others_message"` 与 `"at_all_members"`。

### 群公告列表

以下示例通过 `cursor` 分页读取群公告与入群须知：

```python
result = await client.api.get_group_announces(group_openid, limit=20)
for item in result["announces"]:
    print(item["type"], item["pinned"], item["publish_time"], item["content"])

while result["next_cursor"]:
    result = await client.api.get_group_announces(
        group_openid,
        cursor=result["next_cursor"],
        limit=20,
    )
```

说明：

- `limit` 默认值为 `10`，有效取值范围为 1 到 50。`next_cursor` 为空字符串时表示已到达末页。
- `announces` 按发布时间降序合并群公告（`type="announcement"`）与入群须知（`type="instruction"`）。入群须知仅在首页返回并排列在最前，且 `pinned` 恒为 `False`、`read_count` 恒为 `0`。

## 成员、黑名单、入群审批与禁止发言

### 群成员与群黑名单

以下示例演示分页查询群成员、批量移除成员以及维护群黑名单：

```python
page = await client.api.get_group_members(group_openid)
detail = await client.api.get_group_member(group_openid, member_openid)

removed = await client.api.batch_remove_group_members(
    group_openid,
    [member_openid],
    add_to_member_blacklist=True,
)

blacklist = await client.api.get_group_member_blacklist(group_openid, limit=50)
await client.api.add_group_member_blacklist(group_openid, [member_openid])
await client.api.remove_group_member_blacklist(group_openid, [member_openid])
```

说明：

- `get_group_members()` 单页最多返回 30 名成员，通过 `cursor=page["next_cursor"]` 翻页。
- `batch_remove_group_members()` 与黑名单增删接口单次最多操作 20 名成员。
- `get_group_member_blacklist()` 默认 `limit=20`，最大 100。
- `add_group_member_blacklist()` 与 `remove_group_member_blacklist()` 内部调用 `update_group_member_blacklist(group_openid, op="add"|"del", member_openids=...)`。
- 仅当目标用户不在群内时才能通过黑名单接口将其加入群黑名单，失败的 OpenID 会返回在 `fail_openids` 列表中。

### 入群审批与自动审批策略

除在 `on_group_join_request` 回调中直接调用 `event.approve()` 或 `event.decline()` 外，也可以主动获取申请列表或配置自动审批策略：

```python
requests = await client.api.get_group_join_requests(group_openid, limit=20)
for req in requests["list"]:
    await client.api.approve_group_join_request(
        group_openid,
        req["member_openid"],
        join_request_id=req["join_request_id"],
    )

await client.api.decline_group_join_request(
    group_openid,
    member_openid,
    join_request_id=join_request_id,
    reject_reason="未通过验证",
    add_to_member_blacklist=True,
)
```

需要按白名单自动审批时，可创建并执行自动审批策略：

```python
strategy = await client.api.create_group_join_approval_strategy(
    group_openids=[group_openid],
    is_enable="on",
    remark="内部成员自动审批",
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

- `handle_group_join_request(group_openid, member_openid, *, op, join_request_id=None, reject_reason=None, add_to_member_blacklist=False)` 为通用审批接口，`op` 取 `"approve"` 或 `"decline"`。仅当 `op="decline"` 时允许传入拒绝理由或加入黑名单参数。
- 自动审批策略还提供 `get_group_join_approval_strategies()`、`update_group_join_approval_strategy()` 与 `delete_group_join_approval_strategy()`。
- 创建策略时 `group_openids` 与 `group_ids` 必须二选一，单次最多关联 100 个群，单个机器人最多创建 20 条策略。
- `update_group_join_approval_whitelist()` 单次最多增删 10000 个号码，`whitelist_users` 请统一传入字符串列表以避免整数精度丢失。

### 成员禁止发言管理

以下示例查询群禁止发言配置，以及添加、修改或解除成员禁止发言状态：

```python
setting = await client.api.get_group_mute_setting(group_openid)

await client.api.set_group_member_mutes(
    group_openid,
    [
        {
            "op": "update",
            "member_openid": member_openid,
            "mute_expire_at": "2026-08-12T18:00:00+08:00",
        }
    ],
)

await client.api.set_group_member_mutes(
    group_openid,
    [{"op": "del", "member_openid": member_openid, "mute_expire_at": ""}],
)
```

说明：

- `set_group_member_mutes()` 单次最多操作 10 名成员，`op` 支持 `"add"`、`"update"` 与 `"del"` 3 种操作。
- `mute_expire_at` 使用 RFC 3339 时间字符串，解除禁止发言时传入空字符串。

## 群管理事件与下线说明

监听群管理与群成员事件时，需要启用 `public_messages`（`1 << 25`）和 `group_member_event`（`1 << 24`）：

```python
intents = botpy.Intents(public_messages=True, group_member_event=True)
```

下表列出全部群管理与群成员事件回调：

| 回调方法 | 事件对象（`botpy.manage`） | Intent | 说明 |
| --- | --- | --- | --- |
| `on_group_add_robot` | `GroupManageEvent` | `public_messages` | 机器人加入群聊 |
| `on_group_del_robot` | `GroupManageEvent` | `public_messages` | 机器人退出群聊 |
| `on_group_join_request` | `GroupJoinRequestEvent` | `public_messages` | 用户申请加入群聊 |
| `on_group_bot_proactive_msg_change` | `GroupBotProactiveMsgChangeEvent` | `public_messages` | 机器人主动消息开关变更 |
| `on_group_bot_recv_scope_change` | `GroupBotRecvScopeChangeEvent` | `public_messages` | 机器人接收消息范围变更 |
| `on_group_member_role_change` | `GroupMemberRoleChangeEvent` | `public_messages` | 群成员角色变更 |
| `on_group_bot_permission_change` | `GroupBotPermissionChangeEvent` | `public_messages` | 机器人管理员权限变更 |
| `on_group_member_add` | `GroupMemberEvent` | `group_member_event` | 群成员加入群聊 |
| `on_group_member_remove` | `GroupMemberEvent` | `group_member_event` | 群成员退出或被移出群聊 |
| `on_group_msg_receive` | `GroupManageEvent` | `public_messages` | 已下线，保留兼容并发出 `DeprecationWarning` |
| `on_group_msg_reject` | `GroupManageEvent` | `public_messages` | 已下线，保留兼容并发出 `DeprecationWarning` |

### `GROUP_BOT_RECV_SCOPE_CHANGE` 与旧事件下线说明

平台已下线 `GROUP_MSG_RECEIVE` 与 `GROUP_MSG_REJECT` 事件，并将机器人群内接收消息范围的变更统一合并为 `GROUP_BOT_RECV_SCOPE_CHANGE`。

以下示例演示如何监听新事件并读取变更前后的范围设置：

```python
from botpy.manage import GroupBotRecvScopeChangeEvent


class MyClient(botpy.Client):
    async def on_group_bot_recv_scope_change(self, event: GroupBotRecvScopeChangeEvent) -> None:
        print(
            event.group_openid,
            event.previous_recv_msg_setting,
            event.recv_msg_setting,
        )
```

说明：

- 收到 `GROUP_MSG_RECEIVE` 或 `GROUP_MSG_REJECT` 时，SDK 仍兼容分发至 `on_group_msg_receive` 与 `on_group_msg_reject`，同时发出 `DeprecationWarning`。新代码请统一迁移至 `on_group_bot_recv_scope_change`。
- 调用 `client.api.post_group_message()` 通过 `event_id` 回复事件时，平台支持的事件类型为 `INTERACTION_CREATE`、`GROUP_ADD_ROBOT` 与 `GROUP_BOT_RECV_SCOPE_CHANGE`。
- `GROUP_ADD_ROBOT`、`GROUP_DEL_ROBOT`、`GROUP_MEMBER_ADD` 与 `GROUP_MEMBER_REMOVE` 在群聊绑定第三方应用时会携带 `union_group_openid`。
- 若子类未定义 `on_group_member_add` 或 `on_group_member_remove`，SDK 仍兼容回退至历史回调名称 `on_message_group_member_add` 与 `on_message_group_member_remove`。

## 相关

- [全部事件回调速查](../reference/event-callbacks.md)：查看完整的 `on_*` 回调列表与参数类型。
- [发送消息](../messaging/sending-messages.md)：了解群消息发送、回复限制与撤回规则。
- [频率限制与排队](../production/rate-limits.md)：查看群管理接口的默认调用频率配额。
