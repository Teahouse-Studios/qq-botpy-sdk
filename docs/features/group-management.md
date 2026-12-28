# 群管理

本文介绍通过 `client.api` 管理 QQ 群聊的常用接口，以及在客户端中监听群管理事件的方法。

## 能力速查

群管理接口均以群 OpenID（`group_openid`）标识目标群聊，按领域汇总如下：

| 领域 | 核心 `client.api` 方法 | 权限要求 |
| --- | --- | --- |
| 群信息 | `get_group_info()`、`get_group_bot_state()` | 机器人已在目标群聊内 <DocHint label="错误代码" kind="limit" text="目标群聊已注销或解散时，平台返回错误代码 `40011028`。" /> |
| 群公告 | `get_group_announces()` | 机器人已在目标群聊内 |
| 群成员 | `get_group_members()`、`get_group_member()`、`batch_remove_group_members()` | 成员查询为内邀接口，移除成员需要群管理员权限 <DocHint label="权限错误" kind="limit" text="应用无接口访问权限时返回 `11253`，群已解散时 `get_group_member()` 返回 `40011028`。\n移除成员时，机器人未启用操作开关返回 `40103011`，群主未启用操作开关返回 `40103012`。" /> |
| 群黑名单 | `get_group_member_blacklist()`、`add_group_member_blacklist()`、`remove_group_member_blacklist()` | 需要群管理员权限 |
| 入群审批 | `get_group_join_requests()`、`approve_group_join_request()`、`decline_group_join_request()`、自动审批策略接口 | 需要群管理员权限 |
| 禁止发言 | `get_group_mute_setting()`、`set_group_member_mutes()` | 需要群管理员权限 |

## 快速示例

以下示例展示审批入群申请、查询群信息与设置成员禁止发言：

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


client = MyClient(intents=botpy.Intents(public_messages=True, group_member_event=True))
```

## 群信息

以下示例查询群基本信息、机器人在群内的角色授权，并分页读取群公告与入群须知：

```python
info = await client.api.get_group_info(group_openid)
print(info["group_name"], info["group_member_num"], info["group_tags"])

state = await client.api.get_group_bot_state(group_openid)
print(state["member_openid"], state["member_role"], state["recv_msg_setting"])

result = await client.api.get_group_announces(group_openid, limit=20)
while result["next_cursor"]:
    result = await client.api.get_group_announces(
        group_openid,
        cursor=result["next_cursor"],
        limit=20,
    )
```

说明：

- **群基本信息**：`get_group_info(group_openid)` 返回群名称、成员数与群标签。 <DocHint label="绑定字段" kind="detail" text="`union_group_openid` 与 `owner_union_openid` 仅在群聊或群主绑定第三方应用时返回。" />
- **机器人状态**：`get_group_bot_state(group_openid)` 返回角色（`member_role`）、接收消息范围（`recv_msg_setting`）与群主授权的管理员权限列表（`admin_permissions`）。 <DocHint label="字段取值" kind="detail" text="`joined_at` 为 RFC 3339 时间字符串，`member_role` 可选 `'member'`、`'owner'` 或 `'admin'`，`recv_msg_setting` 可选 `'all'`、`'only_mention'` 或 `'mention_and_context'`。\n`admin_permissions` 固定列出 `'remove_member'`、`'recall_others_message'` 与 `'at_all_members'` 3 项权限的群主授权状态（`group_authorized`）。" />
- **群公告分页**：`get_group_announces(group_openid, cursor=None, limit=10)` 按发布时间降序合并群公告（`type="announcement"`）与入群须知（`type="instruction"`），`next_cursor` 为空字符串表示已到达末页。 <DocHint label="分页细则" kind="detail" text="`limit` 默认为 `10`，取值范围为 1 到 50。\n入群须知仅在首页返回并排列在最前，且 `pinned` 恒为 `False`，`read_count` 恒为 `0`。" />

## 成员管理

以下示例分页查询群成员、读取成员详情、批量移除成员，并管理群黑名单：

```python
page = await client.api.get_group_members(group_openid)
detail = await client.api.get_group_member(group_openid, member_openid)

removed = await client.api.batch_remove_group_members(
    group_openid,
    [member_openid],
)

blacklist = await client.api.get_group_member_blacklist(group_openid, limit=50)
await client.api.add_group_member_blacklist(group_openid, [member_openid])
await client.api.remove_group_member_blacklist(group_openid, [member_openid])
```

说明：

- **成员查询**：`get_group_members()` 通过 `cursor=page["next_cursor"]` 翻页，单页最多返回 30 名成员。
- **批量移除**：`batch_remove_group_members()` 单次最多移除 20 名成员，请求体仅发送 `member_openids`，响应 `BatchRemoveMembersResult` 仅包含 `remove_members_result`（成功时为 `"success"`）。 <DocHint label="权限错误" kind="limit" text="机器人未启用移除群成员开关时返回 `40103011`，群主未启用该开关时返回 `40103012`。" /> <DocHint label="兼容参数" kind="detail" text="`add_to_member_blacklist` 仅作为已废弃的历史兼容参数保留，传入非 `None` 值会触发 `DeprecationWarning` 且请求体仍仅发送 `member_openids`。\n需要将成员加入群黑名单时，请单独调用 `add_group_member_blacklist()`。" />
- **群黑名单**：支持分页查询、添加与移除，操作失败的 OpenID 会返回在 `fail_openids` 列表中。 <DocHint label="操作限制" kind="limit" text="`get_group_member_blacklist()` 默认 `limit=20`，上限 `100`。\n添加或移除接口单次最多操作 20 名成员（底层调用 `update_group_member_blacklist(group_openid, op=..., member_openids=...)`，`op` 可选 `'add'` 或 `'del'`），仅当目标用户不在群内时才能通过黑名单接口加入。" />

## 入群审批

### 手动审批

除在 `on_group_join_request` 回调中直接调用 `event.approve()` 或 `event.decline()` 外，也可以主动获取申请列表并审批。

示例：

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

说明：

- `get_group_join_requests(group_openid, *, cursor=None, limit=20)` 默认每页返回 20 条记录，`limit` 取值范围为 1 至 50。
- `decline_group_join_request()` 与 `GroupJoinRequestEvent.decline()` 均支持 `add_to_member_blacklist=True`，拒绝申请的同时将目标用户加入群黑名单。需要动态切换审批操作时，可调用通用接口 `handle_group_join_request()`。 <DocHint label="通用接口" kind="detail" text="签名为 `handle_group_join_request(group_openid, member_openid, *, op, join_request_id=None, reject_reason=None, add_to_member_blacklist=False)`，`op` 可选 `'approve'` 或 `'decline'`。\n仅当 `op='decline'` 时允许传入 `reject_reason` 或 `add_to_member_blacklist=True`。" />

### 自动审批策略

需要按白名单自动审批时，可创建策略、添加白名单号码并触发执行。

示例：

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

- 策略管理还提供查询、更新与删除接口。 <DocHint label="其他接口" kind="detail" text="对应方法分别为 `get_group_join_approval_strategies(*, cursor=None, limit=20)`、`update_group_join_approval_strategy()` 与 `delete_group_join_approval_strategy()`。\n`get_group_join_approval_strategies()` 的 `limit` 取值范围为 1 至 50。" />
- 创建策略时 `group_openids` 与 `group_ids` 必须二选一，白名单号码列表请统一传入字符串。 <DocHint label="数量上限" kind="limit" text="单条策略单次最多关联 100 个群，单个机器人最多创建 20 条策略。\n`update_group_join_approval_whitelist()` 单次最多添加或移除 10000 个号码，`whitelist_users` 传入字符串列表可避免整数精度丢失。" />

## 禁止发言

以下示例查询群禁止发言配置，并修改或解除指定成员的禁止发言状态：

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

`set_group_member_mutes()` 支持 `"add"`、`"update"`、`"del"` 3 种操作，单次最多操作 20 名成员。 <DocHint label="时间格式" kind="detail" text="`mute_expire_at` 使用 RFC 3339 时间字符串，解除禁止发言时传入空字符串。" />

## 群管理事件

监听群管理事件需要启用 `public_messages`（`1 << 25`），监听群成员进出与入群申请事件还需要启用 `group_member_event`（`1 << 24`）。

下表列出当前活跃的群管理与群成员事件回调：

| 回调方法 | 事件对象（`botpy.manage`） | Intent | 说明 |
| --- | --- | --- | --- |
| `on_group_add_robot` | `GroupManageEvent` | `public_messages` | 机器人加入群聊 |
| `on_group_del_robot` | `GroupManageEvent` | `public_messages` | 机器人退出群聊 |
| `on_group_join_request` | `GroupJoinRequestEvent` | `group_member_event` | 用户申请加入群聊 |
| `on_group_bot_proactive_msg_change` | `GroupBotProactiveMsgChangeEvent` | `public_messages` | 机器人主动消息开关变更 |
| `on_group_bot_recv_scope_change` | `GroupBotRecvScopeChangeEvent` | `public_messages` | 机器人接收消息范围变更 <DocHint label="已下线" kind="limit" text="平台已下线 `GROUP_MSG_RECEIVE` 与 `GROUP_MSG_REJECT` 事件，新代码请使用 `on_group_bot_recv_scope_change`。\n收到旧事件时 SDK 仍会分发至 `on_group_msg_receive` 或 `on_group_msg_reject` 并发出 `DeprecationWarning`。" /> |
| `on_group_member_role_change` | `GroupMemberRoleChangeEvent` | `public_messages` | 群成员角色变更 |
| `on_group_bot_permission_change` | `GroupBotPermissionChangeEvent` | `public_messages` | 机器人管理员权限变更 |
| `on_group_member_add` | `GroupMemberEvent` | `group_member_event` | 群成员加入群聊 <DocHint label="兼容回退" kind="detail" text="子类未定义 `on_group_member_add` 或 `on_group_member_remove` 时，回退至历史回调 `on_message_group_member_add` 或 `on_message_group_member_remove`。" /> |
| `on_group_member_remove` | `GroupMemberEvent` | `group_member_event` | 群成员退出或被移出群聊 |

以下示例监听 `GROUP_BOT_RECV_SCOPE_CHANGE` 事件并读取变更前后的接收设置：

```python
import botpy
from botpy.manage import GroupBotRecvScopeChangeEvent


class MyClient(botpy.Client):
    async def on_group_bot_recv_scope_change(self, event: GroupBotRecvScopeChangeEvent) -> None:
        print(
            event.group_openid,
            event.previous_recv_msg_setting,
            event.recv_msg_setting,
        )


client = MyClient(intents=botpy.Intents(public_messages=True, group_member_event=True))
```

说明：

- 调用 `client.api.post_group_message()` 通过 `event_id` 回复事件时，SDK 会将 `event_id` 原样传递至平台，支持事件以平台服务端实际校验为准。 <DocHint label="支持事件" kind="detail" text="开放平台更新日志标注支持 `INTERACTION_CREATE`、`GROUP_ADD_ROBOT` 与 `GROUP_BOT_RECV_SCOPE_CHANGE`，接口参考页仅列出前 2 项，支持范围请以线上实际返回为准。" /> <DocHint label="应用绑定" kind="detail" text="群聊绑定第三方应用时，`GROUP_ADD_ROBOT`、`GROUP_DEL_ROBOT`、`GROUP_MEMBER_ADD`、`GROUP_MEMBER_REMOVE` 事件会携带 `union_group_openid`。" />

## 下一步

- [事件回调速查](../reference/event-callbacks.md)：查看完整的 `on_*` 回调列表和参数类型。
- [发送消息](../messaging/sending-messages.md)：了解群消息发送、回复限制和撤回规则。
- [频率限制](../production/rate-limits.md)：查看群管理接口的默认调用频率配额。
