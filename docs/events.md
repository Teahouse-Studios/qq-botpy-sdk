# 事件监听与模型

本文介绍 `botpy.Intents` 事件订阅方式、统一事件与消息模型，以及 `Client` 支持的全部事件回调。

## 订阅事件（`Intents`）

通过 `botpy.Intents` 选择需要监听的事件集合，并在构造 `Client` 时传入。

### 订阅方式

方式一是在初始化时传入关键字参数：

```python
import botpy

intents = botpy.Intents(
    public_messages=True,
    public_guild_messages=True,
    direct_message=True,
    interaction=True,
)
client = MyClient(intents=intents)
```

方式二是从空集合或预设快捷方法出发，按需启用或停用对应属性：

```python
# 订阅所有公域事件（不包含私域 guild_messages 与 forums）
intents = botpy.Intents.default()

# 订阅全部事件（包含私域事件）
intents = botpy.Intents.all()

# 从空集合逐项启用
intents = botpy.Intents.none()
intents.public_messages = True
intents.group_member_event = True
```

### `Intents` 参数清单

| 参数名称 | 位值 | 覆盖事件范围 | 权限要求 |
| --- | --- | --- | --- |
| `guilds` | `1 << 0` | 频道与子频道变更事件 | 公域 |
| `guild_members` | `1 << 1` | 频道成员加入、资料变更与移除事件 | 公域 |
| `guild_messages` | `1 << 9` | 频道内全部消息与消息删除事件 | 仅私域机器人 |
| `guild_message_reactions` | `1 << 10` | 频道消息表情表态增删事件 | 公域 |
| `direct_message` | `1 << 12` | 频道私聊（DM）消息与删除事件 | 公域 |
| `open_forum_event` | `1 << 18` | 开放论坛主题、帖子与评论事件 | 公域 |
| `audio_or_live_channel_member` | `1 << 19` | 音视频或直播子频道成员进出事件 | 公域 |
| `group_member_event` | `1 << 24` | 群成员加入与移除事件 | 公域 |
| `public_messages` | `1 << 25` | 群聊、单聊消息及群与好友管理事件 | 公域 |
| `interaction` | `1 << 26` | 按钮点击等互动事件 | 公域 |
| `message_audit` | `1 << 27` | 频道消息审核通过与拒绝事件 | 公域 |
| `forums` | `1 << 28` | 私域论坛主题、帖子、评论与审核事件 | 仅私域机器人 |
| `audio_action` | `1 << 29` | 语音子频道播放与上下麦事件 | 公域 |
| `public_guild_messages` | `1 << 30` | 频道公域 @ 消息与公域消息删除事件 | 公域 |

## 统一回调与协议模型

除按平台事件拆分的经典回调外，`Client` 提供跨场景统一的回调入口，新项目建议优先使用。

### 统一回调入口

| 回调方法 | 参数类型 | 说明 |
| --- | --- | --- |
| `on_ready(self)` | 无 | 网关分片就绪或 Webhook 服务启动完成时触发 |
| `on_resumed(self)` | 无 | WebSocket 会话恢复完成时触发 |
| `on_error(self, event_method, *args, **kwargs)` | 字符串与变长参数 | 事件回调抛出未捕获异常时触发，默认打印异常堆栈 |
| `on_raw_event(self, event)` | `RawEvent` | 接收全部 Dispatch 原始事件，涵盖 SDK 尚未封装的新事件类型 |
| `on_message_context(self, context)` | `MiddlewareContext` | 接收经过中间件管线处理后的统一消息上下文，默认调用 `on_message` |
| `on_message(self, message)` | `InboundMessage` | 接收统一规范化后的单聊、群聊、频道与频道私聊消息 |
| `on_interaction_context(self, context)` | `InteractionContext` | 接收包含 `client`、原始 `RawEvent`、`state` 与接收时间的交互上下文 |

以下示例同时使用统一消息回调与原始事件回调：

```python
import botpy
from botpy.middleware import MiddlewareContext
from botpy.protocol import InteractionContext, RawEvent


class MyClient(botpy.Client):
    async def on_message_context(self, context: MiddlewareContext):
        msg = context.message
        await self.send_text(msg.reply_target, f"来自 {msg.reply_target.scope}：{msg.content}")

    async def on_interaction_context(self, context: InteractionContext):
        await self.acknowledge_interaction(context.event.data["id"], code=0)

    async def on_raw_event(self, event: RawEvent):
        print(event.event_type, event.sequence, event.event_id)
```

### 核心数据模型

`botpy.protocol` 导出的核心事件与消息模型如下：

- `RawEvent`：包含 `event_type`、`data`、`sequence`、`event_id`、`opcode` 与原始字典 `raw`。
- `ReplyTarget`：包含 `scope`（`"c2c"`、`"group"`、`"channel"` 或 `"dm"`）、`target_id`、`message_id` 与 `event_id`。
- `InboundMessage`：统一涵盖 `C2C_MESSAGE_CREATE`、`GROUP_AT_MESSAGE_CREATE`、`GROUP_MESSAGE_CREATE`、`AT_MESSAGE_CREATE`、`MESSAGE_CREATE` 与 `DIRECT_MESSAGE_CREATE` 6 类消息事件，字段包括 `id`、`content`、`reply_target`、`event_type`、`author_id`、`author_name`、`author_avatar`、`author_union_openid`、`author_is_bot`、`attachments`（`list[InboundAttachment]`）、`event_id`、`timestamp`、`message_type`、`ark_type`、`ark_data`、`msg_elements`、`metadata` 与 `raw`。
- `InboundAttachment`：包含 `url`、`filename`、`content_type`、`size`、`height`、`width`、`voice_wav_url`、`asr_refer_text` 与 `raw`。
- `InteractionContext`：包含 `client`、`event`（`RawEvent`）、`state` 字典与 `received_at` 时间戳。

## 群聊与单聊消息对象字段

经典回调 `on_group_at_message_create`（`GroupMessage`）与 `on_c2c_message_create`（`C2CMessage`）继承自 `BaseMessage`，除基本文本与附件外还提供以下字段：

| 属性 | 说明 |
| --- | --- |
| `author` | `GroupMessage.author` 提供 `member_openid`、`member_nickname`、`member_role`、`username`、`avatar`、`union_openid`、`bot`。`C2CMessage.author` 提供 `user_openid`、`username`、`avatar`、`union_openid`、`bot` |
| `group_openid` / `union_group_openid` | 仅 `GroupMessage` 拥有，`union_group_openid` 在群聊绑定第三方应用时返回 |
| `message_type` | 平台消息类型编号（`0` 纯文本、`3` 结构化卡片、`101` 并行消息、`102` 聊天记录、`103` 引用消息），未返回时为 `None` |
| `ark_data` | 顶层 ARK 结构化卡片字典（包含 `prompt`、`ark_type`、`ark_name`、`fields`），无卡片时为 `None` |
| `msg_elements` | 消息元素列表（例如引用消息或合并转发内嵌的 `msg_elements`），无元素时为空列表 |
| `ark_type` | 只读属性，优先从顶层 `ark_data` 查找，再递归检索 `msg_elements[].ark_data` 中的 `ark_type` |
| `message_scene` | 消息场景字典（包含扩展键值对 `ext`，例如引用索引或菜单开关标记） |

说明：

- `ark_type` 底层复用 `botpy.protocol.extract_ark_type()`，递归上限为 `MAX_ARK_EXTRACTION_DEPTH`（`32` 层），常见取值定义在 `botpy.types.gateway.ArkType`，包括 `"tuwen"`、`"feed"`、`"miniapp"`、`"map"`、`"contact_card"`、`"video_share"`、`"music_together"` 与 `"picture"`。
- `Message`、`DirectMessage`、`GroupMessage` 与 `C2CMessage` 均支持类方法 `from_inbound(api, message, *, sender=None)` 从 `InboundMessage` 构造轻量视图。已绑定客户端的消息对象调用 `.reply()` 时委托至 `Client.send()` 统一发送管线。
- `botpy.types.gateway` 与 `botpy.types.message` 同步提供 `ARKData`、`MsgElement`、`MessageExtras`、`MessagePayload` 等 `TypedDict` 类型定义。

## 全部经典事件回调清单

在 `botpy.Client` 子类中定义对应 `async def on_<事件名称>(self, ...)` 方法即可监听。以下回调名称与参数类型均与 `botpy/connection.py` 中的分发器完全一致。

### 群聊与单聊事件

| Intent | 回调方法 | 参数类型（导入路径） | 说明 |
| --- | --- | --- | --- |
| `public_messages` | `on_group_at_message_create(self, message)` | `GroupMessage`（`botpy.message`） | 收到群内 @ 机器人消息 |
| `public_messages` | `on_c2c_message_create(self, message)` | `C2CMessage`（`botpy.message`） | 收到单聊消息 |
| `public_messages` | `on_group_add_robot(self, event)` | `GroupManageEvent`（`botpy.manage`） | 机器人加入群聊 |
| `public_messages` | `on_group_del_robot(self, event)` | `GroupManageEvent`（`botpy.manage`） | 机器人退出群聊 |
| `public_messages` | `on_group_join_request(self, event)` | `GroupJoinRequestEvent`（`botpy.manage`） | 用户申请加入群聊 |
| `public_messages` | `on_group_bot_proactive_msg_change(self, event)` | `GroupBotProactiveMsgChangeEvent`（`botpy.manage`） | 机器人主动消息开关变更 |
| `public_messages` | `on_group_bot_recv_scope_change(self, event)` | `GroupBotRecvScopeChangeEvent`（`botpy.manage`） | 机器人接收消息范围变更 |
| `public_messages` | `on_group_member_role_change(self, event)` | `GroupMemberRoleChangeEvent`（`botpy.manage`） | 群成员角色变更 |
| `public_messages` | `on_group_bot_permission_change(self, event)` | `GroupBotPermissionChangeEvent`（`botpy.manage`） | 机器人管理员权限变更 |
| `public_messages` | `on_friend_add(self, event)` | `C2CManageEvent`（`botpy.manage`） | 用户添加机器人为好友 |
| `public_messages` | `on_friend_del(self, event)` | `C2CManageEvent`（`botpy.manage`） | 用户删除机器人好友 |
| `public_messages` | `on_c2c_msg_receive(self, event)` | `C2CManageEvent`（`botpy.manage`） | 单聊用户允许机器人发送主动消息 |
| `public_messages` | `on_c2c_msg_reject(self, event)` | `C2CManageEvent`（`botpy.manage`） | 单聊用户拒绝机器人发送主动消息 |
| `public_messages` | `on_group_msg_receive(self, event)` | `GroupManageEvent`（`botpy.manage`） | 平台已下线，兼容保留并发出 `DeprecationWarning`，请迁移至 `on_group_bot_recv_scope_change` |
| `public_messages` | `on_group_msg_reject(self, event)` | `GroupManageEvent`（`botpy.manage`） | 平台已下线，兼容保留并发出 `DeprecationWarning`，请迁移至 `on_group_bot_recv_scope_change` |
| `group_member_event` | `on_group_member_add(self, event)` | `GroupMemberEvent`（`botpy.manage`） | 群成员加入群聊（兼容回退名称 `on_message_group_member_add`） |
| `group_member_event` | `on_group_member_remove(self, event)` | `GroupMemberEvent`（`botpy.manage`） | 群成员退出或被移出群聊（兼容回退名称 `on_message_group_member_remove`） |

此外，`GROUP_MESSAGE_CREATE` 原始事件会被分发至 `on_message_group_create(self, message: GroupMessage)`，并同步进入统一消息回调 `on_message_context`。

### 频道消息、私聊、审核与互动事件

| Intent | 回调方法 | 参数类型（导入路径） | 说明 |
| --- | --- | --- | --- |
| `public_guild_messages` | `on_at_message_create(self, message)` | `Message`（`botpy.message`） | 收到频道内 @ 机器人消息 |
| `public_guild_messages` | `on_public_message_delete(self, message)` | `Message`（`botpy.message`） | 频道公域消息被删除 |
| `guild_messages` | `on_message_create(self, message)` | `Message`（`botpy.message`） | 收到频道内全部消息（仅私域） |
| `guild_messages` | `on_message_delete(self, message)` | `Message`（`botpy.message`） | 频道消息被删除或撤回（仅私域） |
| `direct_message` | `on_direct_message_create(self, message)` | `DirectMessage`（`botpy.message`） | 收到频道私聊消息 |
| `direct_message` | `on_direct_message_delete(self, message)` | `DirectMessage`（`botpy.message`） | 频道私聊消息被删除 |
| `guild_message_reactions` | `on_message_reaction_add(self, reaction)` | `Reaction`（`botpy.reaction`） | 频道消息新增表情表态 |
| `guild_message_reactions` | `on_message_reaction_remove(self, reaction)` | `Reaction`（`botpy.reaction`） | 频道消息删除表情表态 |
| `interaction` | `on_interaction_create(self, interaction)` | `Interaction`（`botpy.interaction`） | 收到按钮点击等互动事件 |
| `message_audit` | `on_message_audit_pass(self, message)` | `MessageAudit`（`botpy.message`） | 消息审核通过 |
| `message_audit` | `on_message_audit_reject(self, message)` | `MessageAudit`（`botpy.message`） | 消息审核未通过 |

### 频道结构与成员事件

| Intent | 回调方法 | 参数类型（导入路径） | 说明 |
| --- | --- | --- | --- |
| `guilds` | `on_guild_create(self, guild)` | `Guild`（`botpy.guild`） | 机器人加入新频道 |
| `guilds` | `on_guild_update(self, guild)` | `Guild`（`botpy.guild`） | 频道资料发生变更 |
| `guilds` | `on_guild_delete(self, guild)` | `Guild`（`botpy.guild`） | 机器人退出频道或频道解散 |
| `guilds` | `on_channel_create(self, channel)` | `Channel`（`botpy.channel`） | 子频道被创建 |
| `guilds` | `on_channel_update(self, channel)` | `Channel`（`botpy.channel`） | 子频道资料发生变更 |
| `guilds` | `on_channel_delete(self, channel)` | `Channel`（`botpy.channel`） | 子频道被删除 |
| `guild_members` | `on_guild_member_add(self, member)` | `Member`（`botpy.user`） | 频道新成员加入 |
| `guild_members` | `on_guild_member_update(self, member)` | `Member`（`botpy.user`） | 频道成员资料或身份组变更 |
| `guild_members` | `on_guild_member_remove(self, member)` | `Member`（`botpy.user`） | 频道成员离开或被移除 |

### 音频与论坛事件

| Intent | 回调方法 | 参数类型（导入路径） | 说明 |
| --- | --- | --- | --- |
| `audio_action` | `on_audio_start(self, audio)` | `Audio`（`botpy.audio`） | 音频开始播放 |
| `audio_action` | `on_audio_finish(self, audio)` | `Audio`（`botpy.audio`） | 音频播放结束 |
| `audio_action` | `on_on_mic(self, audio)` | `Audio`（`botpy.audio`） | 机器人上麦 |
| `audio_action` | `on_off_mic(self, audio)` | `Audio`（`botpy.audio`） | 机器人下麦 |
| `audio_or_live_channel_member` | `on_audio_or_live_channel_member_enter(self, audio)` | `PublicAudio`（`botpy.audio`） | 用户进入音视频或直播子频道 |
| `audio_or_live_channel_member` | `on_audio_or_live_channel_member_exit(self, audio)` | `PublicAudio`（`botpy.audio`） | 用户退出音视频或直播子频道 |
| `forums` | `on_forum_thread_create` / `update` / `delete(self, thread)` | `Thread`（`botpy.forum`） | 私域论坛主题创建、更新或删除 |
| `forums` | `on_forum_post_create` / `delete(self, post)` | `dict`（原始事件数据） | 私域论坛帖子创建或删除 |
| `forums` | `on_forum_reply_create` / `delete(self, reply)` | `dict`（原始事件数据） | 私域论坛评论创建或删除 |
| `forums` | `on_forum_publish_audit_result(self, audit)` | `dict`（原始事件数据） | 私域论坛发表审核结果 |
| `open_forum_event` | `on_open_forum_thread_create` / `update` / `delete(self, thread)` | `OpenThread`（`botpy.forum`） | 公域开放论坛主题创建、更新或删除 |
| `open_forum_event` | `on_open_forum_post_create` / `delete(self, post)` | `dict`（原始事件数据） | 公域开放论坛帖子创建或删除 |
| `open_forum_event` | `on_open_forum_reply_create` / `delete(self, reply)` | `dict`（原始事件数据） | 公域开放论坛评论创建或删除 |

## 相关

- [快速开始与客户端配置](getting-started.md)
- [消息发送、流式回复与交互](messaging.md)
- [群管理接口与事件](group-management.md)
- [中间件与持久化存储](middleware-and-storage.md)
