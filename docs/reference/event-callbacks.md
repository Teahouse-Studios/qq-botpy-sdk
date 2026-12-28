# 经典事件回调速查

本文整理了 `botpy.Client` 子类支持的全部经典 `on_*` 事件回调及其参数类型。

## 基本用法

在 `botpy.Client` 子类中定义对应的异步方法即可接收经典事件回调。统一消息回调（`on_message_context`、`on_message`）、`on_raw_event`、`on_interaction_context` 与 `Intents` 位值清单参见[接收消息](../messaging/receiving-events.md)。 <DocHint label="按需构造" kind="detail" text="`ConnectionState.dispatch_raw_event()` 仅在客户端子类定义了对应 `on_*` 方法时才构造经典模型对象，避免不必要的对象构造开销。" />

以下示例监听单聊消息：

```python
import botpy
from botpy.message import C2CMessage


class MyClient(botpy.Client):
    async def on_c2c_message_create(self, message: C2CMessage):
        await message.reply(content=f"收到：{message.content}")
```

## 生命周期回调

| 回调方法 | 参数类型 | 触发说明 |
| --- | --- | --- |
| `on_ready(self)` | 无 | 网关分片就绪或 `transport="webhook"` 回调服务启动完成时触发 |
| `on_resumed(self)` | 无 | WebSocket 会话恢复完成时触发 |
| `on_error(self, event_method, *args, **kwargs)` | 字符串与变长参数 | 事件回调抛出未捕获异常时触发，默认打印异常堆栈 |

## 群聊事件

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `public_messages` | `on_group_at_message_create(self, message)` | `GroupMessage`（`botpy.message`） | 收到群内提及机器人的消息（`GROUP_AT_MESSAGE_CREATE`） |
| `public_messages` | `on_message_group_create(self, message)` | `GroupMessage`（`botpy.message`） | 收到群内消息事件（`GROUP_MESSAGE_CREATE`） |
| `public_messages` | `on_group_add_robot(self, event)` | `GroupManageEvent`（`botpy.manage`） | 机器人加入群聊 |
| `public_messages` | `on_group_del_robot(self, event)` | `GroupManageEvent`（`botpy.manage`） | 机器人退出群聊 |
| `group_member_event` | `on_group_join_request(self, event)` | `GroupJoinRequestEvent`（`botpy.manage`） | 用户申请加入群聊 |
| `public_messages` | `on_group_bot_proactive_msg_change(self, event)` | `GroupBotProactiveMsgChangeEvent`（`botpy.manage`） | 机器人主动消息开关变更 |
| `public_messages` | `on_group_bot_recv_scope_change(self, event)` | `GroupBotRecvScopeChangeEvent`（`botpy.manage`） | 机器人接收消息范围变更 |
| `public_messages` | `on_group_member_role_change(self, event)` | `GroupMemberRoleChangeEvent`（`botpy.manage`） | 群成员角色变更 |
| `public_messages` | `on_group_bot_permission_change(self, event)` | `GroupBotPermissionChangeEvent`（`botpy.manage`） | 机器人管理员权限变更 |
| `public_messages` | `on_group_msg_receive(self, event)` | `GroupManageEvent`（`botpy.manage`） | 已下线，请使用 `on_group_bot_recv_scope_change` <DocHint label="已下线" kind="limit" text="`GROUP_MSG_RECEIVE` 已在开放平台下线并合并至 `GROUP_BOT_RECV_SCOPE_CHANGE`。\n收到旧事件时 SDK 会发出 `DeprecationWarning` 并继续分发。" /> |
| `public_messages` | `on_group_msg_reject(self, event)` | `GroupManageEvent`（`botpy.manage`） | 已下线，请使用 `on_group_bot_recv_scope_change` <DocHint label="已下线" kind="limit" text="`GROUP_MSG_REJECT` 已在开放平台下线并合并至 `GROUP_BOT_RECV_SCOPE_CHANGE`。\n收到旧事件时 SDK 会发出 `DeprecationWarning` 并继续分发。" /> |
| `group_member_event` | `on_group_member_add(self, event)` | `GroupMemberEvent`（`botpy.manage`） | 群成员加入群聊 <DocHint label="兼容回退" kind="detail" text="未定义该方法时兼容回退至 `on_message_group_member_add`。" /> |
| `group_member_event` | `on_group_member_remove(self, event)` | `GroupMemberEvent`（`botpy.manage`） | 群成员退出或被移出群聊 <DocHint label="兼容回退" kind="detail" text="未定义该方法时兼容回退至 `on_message_group_member_remove`。" /> |

## 单聊事件

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `public_messages` | `on_c2c_message_create(self, message)` | `C2CMessage`（`botpy.message`） | 收到单聊（C2C）消息（`C2C_MESSAGE_CREATE`） |
| `public_messages` | `on_friend_add(self, event)` | `C2CManageEvent`（`botpy.manage`） | 用户添加机器人为好友 <DocHint label="事件字段" kind="detail" text="`C2CManageEvent` 提供 `openid`、`timestamp`、`scene`（来源场景值）、`scene_param`（分享链接回传 `callback_data`）、`short_code`（分享短链接代码）、`author.union_openid` 与便捷属性 `union_openid`。" /> |
| `public_messages` | `on_friend_del(self, event)` | `C2CManageEvent`（`botpy.manage`） | 用户删除机器人好友 <DocHint label="事件字段" kind="detail" text="提供 `openid`、`timestamp`、`author.union_openid` 与便捷属性 `union_openid`。" /> |
| `public_messages` | `on_c2c_msg_receive(self, event)` | `C2CManageEvent`（`botpy.manage`） | 单聊用户允许机器人发送主动消息 |
| `public_messages` | `on_c2c_msg_reject(self, event)` | `C2CManageEvent`（`botpy.manage`） | 单聊用户拒绝机器人发送主动消息 |

## 订阅消息事件

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `public_messages` | `on_subscribe_message_status(self, event)` | `SubscribeMessageStatusEvent`（`botpy.manage`） | 用户或群聊订阅消息授权状态变更（`SUBSCRIBE_MESSAGE_STATUS`） <DocHint label="事件字段" kind="detail" text="提供 `group_openid`（群订阅）、`openid`（个人订阅）与 `result` 列表。\n`result` 元素包含 `template_id`、`custom_template_id`、`op`（`1` 允许，`2` 拒绝）、`subscribe_id`、`subscribe_ts` 与 `update_ts`，兼容字典下标读取，也可使用 `botpy.protocol.normalize_subscribe_message_status()` 解析为 `SubscribeMessageStatus`。" /> |

## 互动事件

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `interaction` | `on_interaction_create(self, interaction)` | `Interaction`（`botpy.interaction`） | 收到消息按钮、单聊快捷菜单或消息反馈等互动事件 |

## 频道事件

### 频道消息

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `public_guild_messages` | `on_at_message_create(self, message)` | `Message`（`botpy.message`） | 收到频道内提及机器人的消息 |
| `public_guild_messages` | `on_public_message_delete(self, message)` | `Message`（`botpy.message`） | 频道公域消息被删除 |
| `guild_messages` | `on_message_create(self, message)` | `Message`（`botpy.message`） | 收到频道内全部消息（仅私域机器人） |
| `guild_messages` | `on_message_delete(self, message)` | `Message`（`botpy.message`） | 频道消息被删除或撤回（仅私域机器人） |

### 频道私聊

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `direct_message` | `on_direct_message_create(self, message)` | `DirectMessage`（`botpy.message`） | 收到频道私聊（DM）消息 |
| `direct_message` | `on_direct_message_delete(self, message)` | `DirectMessage`（`botpy.message`） | 频道私聊消息被删除 |

### 表情表态

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `guild_message_reactions` | `on_message_reaction_add(self, reaction)` | `Reaction`（`botpy.reaction`） | 频道消息新增表情表态 |
| `guild_message_reactions` | `on_message_reaction_remove(self, reaction)` | `Reaction`（`botpy.reaction`） | 频道消息删除表情表态 |

### 消息审核

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `message_audit` | `on_message_audit_pass(self, message)` | `MessageAudit`（`botpy.message`） | 消息审核通过 |
| `message_audit` | `on_message_audit_reject(self, message)` | `MessageAudit`（`botpy.message`） | 消息审核未通过 |

### 频道结构

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `guilds` | `on_guild_create(self, guild)` | `Guild`（`botpy.guild`） | 机器人加入新频道 |
| `guilds` | `on_guild_update(self, guild)` | `Guild`（`botpy.guild`） | 频道资料发生变更 |
| `guilds` | `on_guild_delete(self, guild)` | `Guild`（`botpy.guild`） | 机器人退出频道或频道解散 |
| `guilds` | `on_channel_create(self, channel)` | `Channel`（`botpy.channel`） | 子频道被创建 |
| `guilds` | `on_channel_update(self, channel)` | `Channel`（`botpy.channel`） | 子频道资料发生变更 |
| `guilds` | `on_channel_delete(self, channel)` | `Channel`（`botpy.channel`） | 子频道被删除 |

### 频道成员

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `guild_members` | `on_guild_member_add(self, member)` | `Member`（`botpy.user`） | 频道新成员加入 |
| `guild_members` | `on_guild_member_update(self, member)` | `Member`（`botpy.user`） | 频道成员资料或身份组变更 |
| `guild_members` | `on_guild_member_remove(self, member)` | `Member`（`botpy.user`） | 频道成员离开或被移除 |

## 音频事件

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `audio_action` | `on_audio_start(self, audio)` | `Audio`（`botpy.audio`） | 音频开始播放 |
| `audio_action` | `on_audio_finish(self, audio)` | `Audio`（`botpy.audio`） | 音频播放结束 |
| `audio_action` | `on_on_mic(self, audio)` | `Audio`（`botpy.audio`） | 机器人上麦 |
| `audio_action` | `on_off_mic(self, audio)` | `Audio`（`botpy.audio`） | 机器人下麦 |
| `audio_or_live_channel_member` | `on_audio_or_live_channel_member_enter(self, audio)` | `PublicAudio`（`botpy.audio`） | 用户进入音视频或直播子频道 |
| `audio_or_live_channel_member` | `on_audio_or_live_channel_member_exit(self, audio)` | `PublicAudio`（`botpy.audio`） | 用户退出音视频或直播子频道 |

## 论坛事件

私域论坛主题事件封装为 `Thread`，公域开放论坛主题事件封装为 `OpenThread`，其余帖子、评论与审核回调均传递原始事件字典。 <DocHint label="原始字典" kind="detail" text="私域 `forum_post_*`、`forum_reply_*`、`forum_publish_audit_result` 与公域 `open_forum_post_*`、`open_forum_reply_*` 均直接传递平台推送的原始事件体 `d` 字段字典。" />

| Intent | 回调方法 | 参数类型（导入路径） | 触发说明 |
| --- | --- | --- | --- |
| `forums` | `on_forum_thread_create(self, thread)` | `Thread`（`botpy.forum`） | 私域论坛主题创建（仅私域机器人） |
| `forums` | `on_forum_thread_update(self, thread)` | `Thread`（`botpy.forum`） | 私域论坛主题更新（仅私域机器人） |
| `forums` | `on_forum_thread_delete(self, thread)` | `Thread`（`botpy.forum`） | 私域论坛主题删除（仅私域机器人） |
| `forums` | `on_forum_post_create(self, post)` | `dict` | 私域论坛帖子创建 |
| `forums` | `on_forum_post_delete(self, post)` | `dict` | 私域论坛帖子删除 |
| `forums` | `on_forum_reply_create(self, reply)` | `dict` | 私域论坛评论创建 |
| `forums` | `on_forum_reply_delete(self, reply)` | `dict` | 私域论坛评论删除 |
| `forums` | `on_forum_publish_audit_result(self, audit)` | `dict` | 私域论坛发表审核结果 |
| `open_forum_event` | `on_open_forum_thread_create(self, thread)` | `OpenThread`（`botpy.forum`） | 公域开放论坛主题创建 |
| `open_forum_event` | `on_open_forum_thread_update(self, thread)` | `OpenThread`（`botpy.forum`） | 公域开放论坛主题更新 |
| `open_forum_event` | `on_open_forum_thread_delete(self, thread)` | `OpenThread`（`botpy.forum`） | 公域开放论坛主题删除 |
| `open_forum_event` | `on_open_forum_post_create(self, post)` | `dict` | 公域开放论坛帖子创建 |
| `open_forum_event` | `on_open_forum_post_delete(self, post)` | `dict` | 公域开放论坛帖子删除 |
| `open_forum_event` | `on_open_forum_reply_create(self, reply)` | `dict` | 公域开放论坛评论创建 |
| `open_forum_event` | `on_open_forum_reply_delete(self, reply)` | `dict` | 公域开放论坛评论删除 |

## 相关

- [接收消息](../messaging/receiving-events.md)
- [群管理](../features/group-management.md)
- [迁移指南](../../MIGRATION.md)
