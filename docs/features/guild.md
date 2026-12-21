# QQ 频道接口

本文介绍 `client.api`（`BotAPI`）封装的 QQ 频道接口，用于管理频道结构、收发子频道消息与调用互动扩展能力。

## 快速示例

以下示例展示频道查询、子频道消息收发、撤回与频道私聊的基本调用方式：

```python
guilds = await client.api.me_guilds(limit=20)
guild_id = guilds[0]["id"]

channels = await client.api.get_channels(guild_id)
channel_id = channels[0]["id"]

sent = await client.api.post_message(channel_id, content="频道消息示例", msg_id=inbound_msg_id)
await client.api.recall_message(channel_id, sent["id"], hidetip=False)

dms = await client.api.create_dms(guild_id, user_id)
await client.api.post_dms(dms["guild_id"], content="频道私聊示例", msg_id=inbound_msg_id)
```

说明：

- `me_guilds(guild_id=None, limit=100, desc=False)` 通过 `guild_id` 与 `desc` 控制前后翻页，`me()` 返回当前机器人自身信息。
- `create_channel(guild_id, name, type, sub_type, **fields)` 用于创建子频道，`patch_guild_message(...)` 用于修改子频道 Markdown 或内联键盘消息。 <DocHint label="可选字段" kind="detail" text="`create_channel()` 支持 `ChannelType`、`ChannelSubType` 枚举及 `position`、`parent_id`、`private_type`、`private_user_ids`、`speak_permission`、`application_id` 等字段，传入 `0` 时原样保留。\n`patch_guild_message(channel_id, patch_msg_id, msg_id=None, event_id=None, markdown=None, keyboard=None)` 需要先向平台申请权限。" />

## 接口速查

### 基础管理

| 分类 | `client.api` 方法 |
| --- | --- |
| 频道查询 | `me()`、`me_guilds()`、`get_guild(guild_id)`、`get_ws_url()` |
| 子频道管理 | `get_channels(guild_id)`、`get_channel(channel_id)`、`create_channel()`、`update_channel(channel_id, **fields)`、`delete_channel(channel_id)` |
| 身份组管理 | `get_guild_roles(guild_id)`、`create_guild_role(guild_id, **fields)`、`update_guild_role(guild_id, role_id, **fields)`、`delete_guild_role(guild_id, role_id)`、`create_guild_role_member(guild_id, role_id, user_id, channel_id=None)`、`delete_guild_role_member()` |
| 成员管理 | `get_guild_member(guild_id, user_id)`、`get_guild_members(guild_id, after="0", limit=1)`、`get_guild_role_members(guild_id, role_id, start_index="0", limit=1)`、`get_delete_member(guild_id, user_id, add_blacklist=False, delete_history_msg_days=0)` <DocHint label="私域权限" kind="limit" text="`get_guild_members()` 与 `get_guild_role_members()` 仅对私域机器人开放。" /> |
| 禁止发言 | `mute_all(guild_id, mute_end_timestamp=None, mute_seconds=None)`、`cancel_mute_all(guild_id)`、`mute_member(guild_id, user_id, ...)`、`mute_multi_member(guild_id, user_ids, ...)`、`cancel_mute_multi_member(guild_id, user_ids)` |
| 子频道消息 | `get_message(channel_id, message_id)`、`post_message()`、`post_keyboard_message(channel_id, keyboard=None, markdown=None)`、`patch_guild_message()`、`recall_message(channel_id, message_id, hidetip=False)` |
| 频道私聊 | `create_dms(guild_id, user_id)`、`post_dms()` |

### 扩展能力

| 分类 | `client.api` 方法 | 关键说明 |
| --- | --- | --- |
| 接口授权 | `get_permissions(guild_id)`、`post_permission_demand(guild_id, channel_id, api_identify, desc)` | 查询已获授权列表或向频道管理员发起授权申请 |
| 表情表态 | `put_reaction(...)`、`delete_reaction(...)`、`get_reaction_users(channel_id, message_id, emoji_type, emoji_id, cookie=None, limit=20)` | 添加、删除表态或分页查询表态成员 <DocHint label="参数说明" kind="detail" text="添加与删除均传入 `(channel_id, message_id, emoji_type, emoji_id)`。\n`emoji_type` 中 `1` 表示系统表情，`2` 表示 Emoji 表情。" /> |
| 精华消息 | `put_pin(channel_id, message_id)`、`delete_pin(channel_id, message_id)`、`get_pins(channel_id)` | 管理子频道精华消息 <DocHint label="数量上限" kind="limit" text="每个子频道最多设置 20 条精华消息。\n`delete_pin()` 传入 `'all'` 可删除子频道内全部精华消息。" /> |
| 日程管理 | `get_schedules(channel_id, since=None)`、`get_schedule(channel_id, schedule_id)`、`create_schedule(...)`、`update_schedule(...)`、`delete_schedule(channel_id, schedule_id)` | 查询与维护频道日程 <DocHint label="配额说明" kind="limit" text="省略 `since` 时返回当天日程，`create_schedule()` 参数为 `(channel_id, name, start_timestamp, end_timestamp, jump_channel_id, remind_type)`。\n创建、更新与删除操作需要频道管理员权限，单个管理员每日限 10 次，单个频道每日限 100 次。" /> |
| 论坛帖子 | `get_threads(channel_id)`、`get_thread_detail(channel_id, thread_id)`、`post_thread(channel_id, title, content, format)`、`delete_thread(channel_id, thread_id)` | 查询、发表与删除论坛帖子 <DocHint label="正文格式" kind="detail" text="`format` 支持 4 种取值，分别为 `1`（普通文本）、`2`（HTML）、`3`（Markdown）与 `4`（JSON）。" /> |
| 语音子频道 | `get_voice_members(channel_id)`、`update_audio(channel_id, audio_control)`、`on_microphone(channel_id)`、`off_microphone(channel_id)` | 查询在线成员、控制播放与上下麦 <DocHint label="权限要求" kind="limit" text="`get_voice_members()` 仅私域机器人可用。\n音频播放与上下麦接口仅对已申请权限的音频类机器人开放。" /> |

## 子频道权限

修改成员或身份组在子频道中的权限时，使用 `botpy.Permission` 组合权限位。

示例：

```python
from botpy import Permission

perm = Permission(view_permission=True, speak_permission=True)
await client.api.update_channel_user_permissions(channel_id, user_id, add=perm)
await client.api.update_channel_role_permissions(channel_id, role_id, remove=Permission(speak_permission=True))
```

说明：

- `Permission` 支持 4 个标志位，分别为 `view_permission`（`1 << 0`，查看）、`manager_permission`（`1 << 1`，管理）、`speak_permission`（`1 << 2`，发言）与 `live_permission`（`1 << 3`，直播，仅适用于直播子频道）。
- 查询子频道权限使用 `get_channel_user_permissions(channel_id, user_id)` 与 `get_channel_role_permissions(channel_id, role_id)`。

## 配额限制

`BotAPI` 完整封装了频道相关路径（`/guilds/*`、`/channels/*`、`/dms/*`、`/users/@me/*`），调用前请注意以下权限与频率配额：

- **私域限制**：成员列表、语音在线成员以及全量消息、私域论坛事件（`Intents(guild_messages=True, forums=True)`）仅对私域机器人开放。
- **在线与被动回复**：发送子频道消息（`post_message()`）与频道私聊消息（`post_dms()`）要求机器人保持 WebSocket 网关在线，被动回复有效期为 5 分钟。
- **子频道消息配额**：每秒最多发送 5 条，主动消息每个子频道每日限 20 条。
- **频道私聊配额**：主动消息对单个用户每日限 2 条，全机器人每日累计限 200 条。

<NoticeBox type="warning">

平台已下线频道公告接口（`POST /guilds/{guild_id}/announces` 与 `DELETE /guilds/{guild_id}/announces/{message_id}`）。 <DocHint label="遗留方法" kind="limit" text="SDK 仅保留 `create_announce(guild_id, channel_id, message_id)`、`create_recommend_announce(guild_id, announces_type, recommend_channels)` 与 `delete_announce(guild_id, message_id='all')` 以维持兼容，调用时会发出 `DeprecationWarning`。" />

</NoticeBox>

## 下一步

- [事件回调速查](../reference/event-callbacks.md)：查看频道、子频道、论坛和表情表态相关事件回调。
- [扩展工具](../reference/extensions.md)：了解 `botpy.ext` 提供的子频道跳转转义和身份组颜色转换工具。
- [发送消息](../messaging/sending-messages.md)：了解统一发送方法和被动回复限制。
