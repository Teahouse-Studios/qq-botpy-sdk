# QQ 频道接口

本文介绍 `client.api`（`BotAPI`）封装的 QQ 频道（Guild）REST 接口，涵盖频道与子频道管理、消息收发、权限控制、日程、论坛、表情表态以及频道公告下线说明。

## 适用范围与权限前提

除单聊与群聊（`/v2/*`）接口外，`BotAPI` 完整保留了 QQ 频道相关接口（`/guilds/*`、`/channels/*`、`/dms/*` 与 `/users/@me/*`）。

调用频道接口前请注意以下权限边界：

- 部分查询接口（例如 `get_guild_members()`、`get_guild_role_members()` 与 `get_voice_members()`）以及全量消息、私域论坛事件（`Intents(guild_messages=True, forums=True)`）仅对私域机器人开放。
- 发送子频道消息（`post_message()`）与频道私聊消息（`post_dms()`）要求机器人保持 WebSocket Gateway 在线，被动回复有效期为 5 分钟。子频道消息每秒最多 5 条，主动消息每个子频道每日限 20 条。频道私聊主动消息对单个用户每日限 2 条，全机器人每日累计限 200 条。

## 常用频道、子频道与消息操作

以下示例演示查询机器人加入的频道、读取子频道列表、发送与撤回子频道消息以及发起频道私聊：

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
- `create_channel(guild_id, name, type, sub_type, **fields)` 接受 `ChannelType`、`ChannelSubType` 枚举及 `position`、`parent_id`、`private_type`、`private_user_ids`、`speak_permission`、`application_id` 等可选字段，并保留合法的 `0` 值。
- 修改子频道 Markdown 或内联键盘消息使用 `patch_guild_message(channel_id, patch_msg_id, msg_id=None, event_id=None, markdown=None, keyboard=None)`，调用前需要向平台申请权限。

下表按领域汇总频道核心管理与消息接口：

| 分类 | `client.api` 方法 |
| --- | --- |
| 频道与机器人 | `me()`、`me_guilds()`、`get_guild(guild_id)`、`get_ws_url()` |
| 子频道管理 | `get_channels(guild_id)`、`get_channel(channel_id)`、`create_channel()`、`update_channel(channel_id, **fields)`、`delete_channel(channel_id)` |
| 身份组管理 | `get_guild_roles(guild_id)`、`create_guild_role(guild_id, **fields)`、`update_guild_role(guild_id, role_id, **fields)`、`delete_guild_role(guild_id, role_id)`、`create_guild_role_member(guild_id, role_id, user_id, channel_id=None)`、`delete_guild_role_member()` |
| 成员管理 | `get_guild_member(guild_id, user_id)`、`get_guild_members(guild_id, after="0", limit=1)`、`get_guild_role_members(guild_id, role_id, start_index="0", limit=1)`、`get_delete_member(guild_id, user_id, add_blacklist=False, delete_history_msg_days=0)` |
| 禁止发言 | `mute_all(guild_id, mute_end_timestamp=None, mute_seconds=None)`、`cancel_mute_all(guild_id)`、`mute_member(guild_id, user_id, ...)`、`mute_multi_member(guild_id, user_ids, ...)`、`cancel_mute_multi_member(guild_id, user_ids)` |
| 消息与私聊 | `get_message(channel_id, message_id)`、`post_message()`、`post_keyboard_message(channel_id, keyboard=None, markdown=None)`、`patch_guild_message()`、`recall_message(channel_id, message_id, hidetip=False)`、`create_dms(guild_id, user_id)`、`post_dms()` |

## 子频道权限与接口授权

修改成员或身份组在子频道中的权限时，使用 `botpy.Permission` 组合权限位：

```python
from botpy import Permission

perm = Permission(view_permission=True, speak_permission=True)
await client.api.update_channel_user_permissions(channel_id, user_id, add=perm)
await client.api.update_channel_role_permissions(channel_id, role_id, remove=Permission(speak_permission=True))
```

说明：

- `Permission` 支持 `view_permission`（`1 << 0`，查看权限）、`manager_permission`（`1 << 1`，管理权限）、`speak_permission`（`1 << 2`，发言权限）与 `live_permission`（`1 << 3`，直播权限，仅适用于直播子频道）4 个标志位。
- 查询子频道权限使用 `get_channel_user_permissions(channel_id, user_id)` 与 `get_channel_role_permissions(channel_id, role_id)`。
- 查询机器人在频道内已获得的接口权限使用 `get_permissions(guild_id)`，向频道管理员发起接口权限授权申请使用 `post_permission_demand(guild_id, channel_id, api_identify, desc)`。

## 表情表态、精华消息、日程、论坛与语音控制

以下按功能列出频道场景的其他业务接口：

### 表情表态与精华消息

- 表情表态：`put_reaction(channel_id, message_id, emoji_type, emoji_id)` 添加表态，`delete_reaction(...)` 删除表态，`get_reaction_users(..., cookie=None, limit=20)` 分页获取表态成员。`emoji_type` 中 `1` 表示系统表情，`2` 表示 Emoji 表情。
- 精华消息：`put_pin(channel_id, message_id)` 添加精华，`delete_pin(channel_id, message_id)` 移除精华（传入 `"all"` 删除子频道内全部精华消息），`get_pins(channel_id)` 查询全部精华消息。每个子频道最多设置 20 条精华消息。

### 日程管理

- 查询日程：`get_schedules(channel_id, since=None)` 获取日程列表（省略 `since` 时返回当天日程），`get_schedule(channel_id, schedule_id)` 获取单条日程详情。
- 变更日程：`create_schedule(channel_id, name, start_timestamp, end_timestamp, jump_channel_id, remind_type)`、`update_schedule(channel_id, schedule_id, ...)` 与 `delete_schedule(channel_id, schedule_id)`。创建与修改要求机器人具备频道管理员权限，单个管理员每日限 10 次、单个频道每日限 100 次。

### 论坛帖子

- 帖子查询：`get_threads(channel_id)` 获取帖子列表，`get_thread_detail(channel_id, thread_id)` 获取帖子详情。
- 帖子发布与删除：`post_thread(channel_id, title, content, format)` 发布帖子，`delete_thread(channel_id, thread_id)` 删除帖子。`format` 取值分别为 `1`（普通文本）、`2`（HTML）、`3`（Markdown）与 `4`（JSON）。

### 语音子频道控制

- 成员查询与麦控：`get_voice_members(channel_id)` 获取语音子频道在线成员列表（仅私域机器人可用），`update_audio(channel_id, audio_control)` 控制音频播放，`on_microphone(channel_id)` 与 `off_microphone(channel_id)` 控制机器人上麦或下麦（仅音频类机器人申请权限后可用）。

## 频道公告下线说明

平台已下线 `POST /guilds/{guild_id}/announces` 与 `DELETE /guilds/{guild_id}/announces/{message_id}` 频道公告接口。

以下 3 个方法仅保留历史定义以维持兼容，调用时会发出 `DeprecationWarning`：

- `create_announce(guild_id, channel_id, message_id)`
- `create_recommend_announce(guild_id, announces_type, recommend_channels)`
- `delete_announce(guild_id, message_id="all")`

## 相关

- [全部事件回调速查](../reference/event-callbacks.md)：查看频道、子频道、论坛与表情表态相关事件回调。
- [扩展工具](../reference/extensions.md)：了解 `botpy.ext` 提供的子频道跳转转义与身份组颜色转换工具。
- [发送消息](../messaging/sending-messages.md)：了解统一发送方法与被动回复限制。
