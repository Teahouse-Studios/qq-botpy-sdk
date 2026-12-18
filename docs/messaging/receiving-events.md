# 接收消息

本文介绍如何通过统一消息回调接收单聊、群聊与频道消息，以及如何按需订阅 `Intents` 事件与使用经典回调。

## 使用 `on_message` 接收统一消息

重写 `Client.on_message(self, message)` 即可用同一套代码接收单聊（C2C）、群聊、频道与频道私聊（DM）消息：

```python
import botpy
from botpy.protocol import InboundMessage


class MyClient(botpy.Client):
    async def on_message(self, message: InboundMessage):
        print(message.reply_target.scope, message.author_id, message.content)
        await self.send_text(message.reply_target, f"收到：{message.content}")


client = MyClient(intents=botpy.Intents(public_messages=True))
```

说明：

- `on_message` 统一涵盖 `C2C_MESSAGE_CREATE`、`GROUP_AT_MESSAGE_CREATE`、`GROUP_MESSAGE_CREATE`、`AT_MESSAGE_CREATE`、`MESSAGE_CREATE` 与 `DIRECT_MESSAGE_CREATE` 6 类消息事件。
- `InboundMessage` 包含以下常用字段：
  - `id`、`content`、`event_type`、`timestamp`、`event_id`：消息基本标识与正文内容。
  - `reply_target`：`ReplyTarget` 实例，包含 `scope`（`"c2c"`、`"group"`、`"channel"` 或 `"dm"`）、`target_id`、`message_id` 与 `event_id`。
  - `author_id`、`author_name`、`author_avatar`、`author_union_openid`、`author_is_bot`：消息发送者信息。
  - `attachments`：`InboundAttachment` 列表，提供 `url`、`filename`、`content_type`、`size`、`width`、`height`、`voice_wav_url` 与 `asr_refer_text`。
  - `message_type`、`ark_type`、`ark_data`、`msg_elements`、`metadata`、`raw`：消息类型编号、结构化卡片与原始事件数据。

## 使用 `Intents` 按需订阅事件

在构造 `Client` 时传入 `botpy.Intents`，仅订阅业务需要的事件集合。

按需传入关键字参数：

```python
import botpy

intents = botpy.Intents(
    public_messages=True,
    public_guild_messages=True,
    direct_message=True,
    interaction=True,
)
```

也可以使用预设快捷方法构造：

```python
# 订阅全部公域事件（不包含私域 guild_messages 与 forums）
intents = botpy.Intents.default()

# 订阅全部事件（包含私域事件）
intents = botpy.Intents.all()

# 从空集合逐项启用
intents = botpy.Intents.none()
intents.public_messages = True
intents.group_member_event = True
```

`Intents` 支持的全部标志位如下：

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

## 使用 `on_message_context` 与其他统一回调

需要读取中间件写入的上下文状态时，可以重写 `on_message_context(self, context)`。该方法是中间件管线的终点，默认实现会调用 `await self.on_message(context.message)`：

```python
import botpy
from botpy.middleware import MiddlewareContext
from botpy.protocol import RawEvent


class MyClient(botpy.Client):
    async def on_message_context(self, context: MiddlewareContext):
        msg = context.message
        await self.send_text(msg.reply_target, f"场景 {msg.reply_target.scope}：{msg.content}")

    async def on_raw_event(self, event: RawEvent):
        print(event.event_type, event.sequence, event.event_id)
```

说明：

- `on_ready()` 在网关分片就绪或 Webhook 服务启动完成时触发，`on_resumed()` 在 WebSocket 会话恢复完成时触发。
- `on_error(event_method, *args, **kwargs)` 在事件回调抛出未捕获异常时触发，默认打印异常堆栈。
- `on_raw_event(event)` 接收全部原始 Dispatch 事件，适用于处理 SDK 尚未单独封装的新平台事件。
- 中间件注册与上下文状态用法参见[中间件管线](../middleware/pipeline.md)。

## 经典分场景回调

若希望按场景拆分处理逻辑，也可以重写经典事件回调（例如 `on_group_at_message_create` 与 `on_c2c_message_create`）：

```python
import botpy
from botpy.message import C2CMessage, GroupMessage


class MyClient(botpy.Client):
    async def on_group_at_message_create(self, message: GroupMessage):
        await message.reply(content=f"群消息：{message.content}")

    async def on_c2c_message_create(self, message: C2CMessage):
        await message.reply(content=f"单聊消息：{message.content}")
```

说明：

- `GroupMessage`、`C2CMessage`、`Message` 与 `DirectMessage` 均支持类方法 `from_inbound(api, message, *, sender=None)` 从 `InboundMessage` 构造兼容视图。
- `GroupMessage` 与 `C2CMessage` 提供 `message_type`、`ark_data`、`msg_elements`、`ark_type`（最大递归层级为 `32` 层）与 `message_scene` 字段。
- 全部经典 `on_*` 回调名称与参数类型参见[经典事件回调速查](../reference/event-callbacks.md)。

## 下一步

- [发送消息](sending-messages.md)：学习回复消息、主动发送、Markdown 与被动回复限制。
- [中间件管线](../middleware/pipeline.md)：在收到消息前插入过滤、命令路由与频率限制。
- [经典事件回调速查](../reference/event-callbacks.md)：查阅全部事件回调名称与参数类型。
