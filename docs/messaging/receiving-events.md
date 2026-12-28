# 接收消息

本文介绍如何通过统一消息回调、`Intents` 订阅与其他回调入口接收开放平台事件。

## 统一消息回调

重写 `Client.on_message(self, message)` 即可用同一套代码接收单聊（C2C）、群聊、频道与频道私聊（DM）消息。 <DocHint label="覆盖事件" kind="detail" text="统一涵盖 `C2C_MESSAGE_CREATE`、`GROUP_AT_MESSAGE_CREATE`、`GROUP_MESSAGE_CREATE`、`AT_MESSAGE_CREATE`、`MESSAGE_CREATE` 与 `DIRECT_MESSAGE_CREATE` 6 类事件。" />

示例：

```python
import botpy
from botpy.protocol import InboundMessage


class MyClient(botpy.Client):
    async def on_message(self, message: InboundMessage):
        print(message.reply_target.scope, message.author_id, message.content)
        await self.send_text(message.reply_target, f"收到：{message.content}")


client = MyClient(intents=botpy.Intents(public_messages=True))
```

`InboundMessage` 常用字段如下：

| 字段 | 说明 |
| --- | --- |
| `id`、`content`、`event_type`、`timestamp`、`event_id` | 消息基本标识、正文内容与事件元信息 |
| `reply_target` | `ReplyTarget` 实例，用于沿原会话回复 <DocHint label="内部字段" kind="detail" text="包含 `scope`（`'c2c'`、`'group'`、`'channel'` 或 `'dm'`）、`target_id`、`message_id` 与 `event_id`。" /> |
| `author_id`、`author_name`、`author_avatar`、`author_union_openid`、`author_is_bot` | 发送者标识、昵称、头像与机器人标记 |
| `attachments` | `InboundAttachment` 列表 <DocHint label="附件字段" kind="detail" text="提供 `url`、`filename`、`content_type`、`size`、`width`、`height`、`voice_wav_url` 与 `asr_refer_text`。" /> |
| `mentions` | `InboundMention` 列表，记录被提及成员信息 <DocHint label="提及字段" kind="detail" text="提供 `id`、`username`、`bot`、`member_openid`、`member_role`、`member_nickname`、`is_you`、`scope`（`'single'` 或 `'all'`）、`avatar` 与 `union_openid`，兼容字典下标读取。\n群聊全量消息正文中成员提及按 `<@member_openid>` 或 `<@all>` 格式编码。" /> |
| `nudge` | `NudgeInfo` 实例，仅在戳一戳事件（`message_type == MessageType.NUDGE`，即 `104`）中提供 <DocHint label="戳一戳" kind="detail" text="包含 `from_user`、`to_user`（`NudgeUser`）与 `action`（默认 `'戳一戳'`），同时兼容 `['from']`、`['to']`、`['action']` 字典键读取。\n单聊提供 `user_openid`，群聊提供 `member_openid`、`member_nickname`、`bot` 与 `is_you`，`content` 为戳一戳提示文案。" /> |
| `message_type`、`ark_type`、`ark_data`、`msg_elements`、`metadata`、`raw` | 消息类型编号、结构化卡片与原始事件数据 <DocHint label="类型编号" kind="detail" text="群聊与单聊 `message_type` 包括 `0`（普通文本）、`3`（结构化卡片）、`101`（并行消息）、`102`（聊天记录）、`103`（引用消息）与 `104`（`MessageType.NUDGE`，戳一戳）。\n`metadata` 同时保留原始 `mentions` 与 `nudge` 字典。" /> |

### 戳一戳消息

单聊与群聊收到戳一戳事件时，`message_type` 为 `MessageType.NUDGE`（`104`），`nudge` 解析为 `NudgeInfo`（可从 `botpy.protocol` 导入 `NudgeInfo`、`NudgeUser` 与 `parse_nudge`）。示例：

```python
import botpy
from botpy.protocol import InboundMessage, MessageType


class MyClient(botpy.Client):
    async def on_message(self, message: InboundMessage):
        if message.message_type == MessageType.NUDGE and message.nudge is not None:
            sender = message.nudge.from_user
            target = message.nudge.to_user
            if target is not None and target.is_you is False:
                return
            action = message.nudge.action or "戳一戳"
            name = (sender.member_nickname or sender.username) if sender else "成员"
            await self.send_text(message.reply_target, f"收到来自 {name} 的{action}。")
```

说明：

- 群聊戳一戳中，`to_user.is_you` 标识接收者是否为当前机器人自身，单聊场景下该字段为 `None`。 <DocHint label="类型定义" kind="detail" text="`C2CNudgeUser`、`GroupNudgeUser`、`NudgeUser`、`Nudge`、`C2CUser`、`GroupUser` 与 `GroupMentionsUser` 定义于 `botpy.types.gateway`，并在 `botpy.types.message` 重新导出。" />

## 订阅事件

构造 `Client` 时通过 `botpy.Intents` 按需订阅业务所需的事件集合，也可使用预设方法快捷构造。示例：

```python
import botpy

# 按需订阅指定事件集合
intents = botpy.Intents(
    public_messages=True,
    public_guild_messages=True,
    direct_message=True,
    interaction=True,
)

# 使用预设快捷方法构造全部公域事件、全部事件或空集合
default_intents = botpy.Intents.default()
all_intents = botpy.Intents.all()
empty_intents = botpy.Intents.none()
empty_intents.public_messages = True
empty_intents.group_member_event = True
```

`Intents` 支持的全部标志位如下：

| 参数名 | 位值 | 覆盖事件范围 | 权限要求 |
| --- | --- | --- | --- |
| `guilds` | `1 << 0` | 频道、子频道变更事件 | 公域 |
| `guild_members` | `1 << 1` | 频道成员加入、资料变更、移除事件 | 公域 |
| `guild_messages` | `1 << 9` | 频道内全部消息、消息删除事件 | 仅私域机器人 |
| `guild_message_reactions` | `1 << 10` | 频道消息表情表态添加与删除事件 | 公域 |
| `direct_message` | `1 << 12` | 频道私聊（DM）消息、删除事件 | 公域 |
| `open_forum_event` | `1 << 18` | 开放论坛主题、帖子、评论事件 | 公域 |
| `audio_or_live_channel_member` | `1 << 19` | 音视频或直播子频道成员进出事件 | 公域 |
| `group_member_event` | `1 << 24` | 群成员加入、移除与入群申请事件 <DocHint label="覆盖事件" kind="detail" text="涵盖 `GROUP_MEMBER_ADD`、`GROUP_MEMBER_REMOVE` 与 `GROUP_JOIN_REQUEST`。" /> | 公域 |
| `public_messages` | `1 << 25` | 群聊消息、单聊消息、群管理、好友管理与订阅消息授权状态事件 <DocHint label="订阅授权" kind="detail" text="订阅消息授权状态事件对应 `SUBSCRIBE_MESSAGE_STATUS`，可通过经典回调 `on_subscribe_message_status` 或 `botpy.protocol.normalize_subscribe_message_status()` 解析。" /> | 公域 |
| `interaction` | `1 << 26` | 按钮点击等互动事件 | 公域 |
| `message_audit` | `1 << 27` | 频道消息审核通过、拒绝事件 | 公域 |
| `forums` | `1 << 28` | 私域论坛主题、帖子、评论、审核事件 | 仅私域机器人 |
| `audio_action` | `1 << 29` | 语音子频道播放、上下麦事件 | 公域 |
| `public_guild_messages` | `1 << 30` | 频道公域提及消息、公域消息删除事件 | 公域 |

## 其他回调入口

除 `on_message()` 外，可按业务场景重写以下回调入口：

| 回调方法 | 适用场景 | 接收参数 |
| --- | --- | --- |
| `on_message_context(context)` | 读取中间件写入的状态，作为管线终点 | `MiddlewareContext` <DocHint label="默认实现" kind="detail" text="默认直接调用 `await self.on_message(context.message)`，注册方式参见[中间件管线](../middleware/pipeline.md)。" /> |
| `on_raw_event(event)` | 处理尚未单独封装的新平台事件 | `RawEvent` <DocHint label="常用字段" kind="detail" text="提供 `event_type`、`sequence`、`event_id` 与原始事件数据。" /> |
| `on_ready()` / `on_resumed()` / `on_error()` | 监听就绪、会话恢复与未捕获异常 | 无参数 / 异常上下文 <DocHint label="触发时机" kind="detail" text="`on_ready()` 在网关分片就绪或 Webhook 服务启动完成时触发。\n`on_resumed()` 在 WebSocket 会话恢复完成时触发。\n`on_error(event_method, *args, **kwargs)` 默认输出异常堆栈。" /> |
| `on_group_at_message_create` 等经典回调 | 按场景拆分处理逻辑 | `GroupMessage`、`C2CMessage` 等 <DocHint label="完整清单" kind="detail" text="全部经典回调参见[经典事件回调速查](../reference/event-callbacks.md)。" /> |

### 中间件上下文

需要读取中间件写入的上下文状态时，可重写 `on_message_context(self, context)`。示例：

```python
import botpy
from botpy.middleware import MiddlewareContext


class MyClient(botpy.Client):
    async def on_message_context(self, context: MiddlewareContext):
        msg = context.message
        await self.send_text(msg.reply_target, f"场景 {msg.reply_target.scope}：{msg.content}")
```

### 原始事件

需要处理尚未单独封装的新平台事件时，可重写 `on_raw_event(self, event)`。示例：

```python
import botpy
from botpy.protocol import RawEvent


class MyClient(botpy.Client):
    async def on_raw_event(self, event: RawEvent):
        print(event.event_type, event.sequence, event.event_id)
```

### 经典分场景回调

按场景拆分处理逻辑时，可直接重写经典事件回调。示例：

```python
import botpy
from botpy.message import C2CMessage, GroupMessage


class MyClient(botpy.Client):
    async def on_group_at_message_create(self, message: GroupMessage):
        await message.reply(content=f"群消息：{message.content}")

    async def on_c2c_message_create(self, message: C2CMessage):
        await message.reply(content=f"单聊消息：{message.content}")
```

`GroupMessage`、`C2CMessage`、`Message` 与 `DirectMessage` 均支持类方法 `from_inbound(api, message, *, sender=None)` 从 `InboundMessage` 构造兼容视图，其附件对象均保留 `voice_wav_url` 与 `asr_refer_text` 语音字段。 <DocHint label="扩展字段" kind="detail" text="`GroupMessage` 与 `C2CMessage` 提供 `message_type`、`nudge`（`NudgeInfo`）、`ark_data`、`msg_elements`、`ark_type` 与 `message_scene`，`ark_type` 解析的最大递归层级为 32 层。\n`GroupMessage.mentions` 元素提供 `is_you` 与 `scope` 属性，对应类型 `GroupMentionsUser` 可从 `botpy.types.gateway` 或 `botpy.types.message` 导入。" /> <DocHint label="订阅事件" kind="detail" text="`SUBSCRIBE_MESSAGE_STATUS` 对应经典回调 `on_subscribe_message_status(self, event)`（`SubscribeMessageStatusEvent`），也可通过 `botpy.protocol.normalize_subscribe_message_status()` 转换为 `SubscribeMessageStatus`。" />

## 下一步

- [发送消息](sending-messages.md)：学习回复消息、主动发送、消息撤回。
- [中间件管线](../middleware/pipeline.md)：在收到消息前插入过滤、命令路由等处理步骤。
- [经典事件回调速查](../reference/event-callbacks.md)：查阅全部经典事件回调的参数类型。
