# 发送消息

本文介绍如何回复入站消息、主动发送文本或富内容消息，以及撤回已发送消息。

## 常用方法速查

以下为 `Client` 提供的核心发送与撤回方法：

| 方法 | 适用场景 | 关键说明 |
| --- | --- | --- |
| `send_text(target, content, ...)` | 发送纯文本（启用 `markdown_support=True` 后发送 Markdown） | 超过 5000 个字符自动分段 <DocHint label="分段规则" kind="detail" text="阈值为 `TEXT_CHUNK_LIMIT`（5000 个字符）。\n单段返回单个响应，多段返回响应列表。" /> |
| `send_markdown(target, content, ...)` | 发送原生 Markdown 与内联键盘 | 可选 `force_verify_image_resource=True` <DocHint label="图片校验" kind="rule" text="设为 `True` 时要求平台校验内嵌图片转存结果，转存失败时平台会中断发送并返回错误响应。" /> |
| `send(target, ...)` | 发送图文卡片或原样传递平台扩展字段 | 自动推断 `MessageType` 并支持 `extra={...}` <DocHint label="字段行为" kind="detail" text="自动忽略值为 `None` 的参数。\n单聊与群聊自动推断 `TEXT=0`、`TEXT_IMAGE=1`、`MARKDOWN=2`、`ARK=3`、`EMBED=4`、`INPUT_NOTIFY=6`、`MEDIA=7`、`CARD=8`。" /> |
| `send_wakeup(target, content)` | 单聊互动召回消息 | 仅单聊，自动设置 `is_wakeup=True` |
| `send_typing(target, duration_seconds=60)` | 单聊输入状态提示 | 仅单聊 |
| `recall_message(target, message_id, *, hidetip=False)` | 撤回已发送消息 | 单聊与群聊限 2 分钟内，不支持频道私聊 |

## 回复消息

在 `on_message()` 中传入 `message.reply_target` 调用 `send_text()` 即可沿原会话回复文本。示例：

```python
import botpy
from botpy.protocol import InboundMessage


class MyClient(botpy.Client):
    async def on_message(self, message: InboundMessage):
        await self.send_text(message.reply_target, f"收到：{message.content}")
```

### 经典回调

在经典分场景回调中，可直接调用消息对象的 `reply()` 回复消息。示例：

```python
import botpy
from botpy.message import C2CMessage, GroupMessage


class MyClient(botpy.Client):
    async def on_c2c_message_create(self, message: C2CMessage):
        await message.reply(content=f"收到：{message.content}")

    async def on_group_at_message_create(self, message: GroupMessage):
        await message.reply(content=f"群聊收到：{message.content}")
```

绑定客户端的 `Message`、`DirectMessage`、`GroupMessage`、`C2CMessage` 调用 `reply()` 时会统一委托至 `Client.send()`，并支持 `markdown`、`keyboard`、`card` 与 `suggest_prompt`（仅单聊）等参数。 <DocHint label="复用机制" kind="detail" text="该流程自动复用 `ReplyLimiter`、`MessageSendPolicy`、`msg_seq` 递增与 `on_message_sent` 回调。" />

## 主动发送

向指定用户、群聊或子频道主动发送消息时，构造省略 `message_id` 的 `ReplyTarget` 即可。示例：

```python
from botpy.protocol import ReplyTarget, parse_target

# 向指定群聊主动发送文本
group_target = ReplyTarget(scope="group", target_id=group_openid)
await client.send_text(group_target, "定时播报已就绪。")

# 通过目标字符串解析生成 ReplyTarget
c2c_target = parse_target("qqbot:c2c:<user_openid>").to_reply_target()
await client.send_text(c2c_target, "你好。")
```

`ReplyTarget.scope` 支持 `"c2c"`、`"group"`、`"channel"` 与 `"dm"` 4 种场景。 <DocHint label="单聊辅助" kind="tip" text="单聊场景还提供 `send_wakeup(target, content)` 发送互动召回消息，以及 `send_typing(target, duration_seconds=60)` 发送输入状态提示。" />

## 发送 Markdown

发送原生 Markdown 内容时调用 `send_markdown()`，需要附带内联按钮时可传入 `keyboard`（声明方式参见[按钮交互](interactions.md)）。 <DocHint label="权限说明" kind="tip" text="原生 Markdown 无需申请权限即可直接使用。" />

示例：

```python
await client.send_markdown(
    message.reply_target,
    "# 状态报告\n\n服务运行正常。",
    force_verify_image_resource=True,
)
```

### 提及群成员

在群聊消息中提及指定成员或全部成员时，平台对支持的消息类型与使用条件有明确区分。 <DocHint label="频道差异" kind="detail" text='文字子频道中 `<qqbot-at-user id="" />` 与 `<qqbot-at-everyone />` 均支持文本、图文与 Markdown 消息，`id` 填写用户的 `user_openid`，提及全部成员需要具备平台授权权限。' />

| 能力 | 嵌入格式 | 支持的消息类型 | 使用条件与限制 |
| --- | --- | --- | --- |
| `@用户` | `<qqbot-at-user id="" />` | 仅原生 Markdown 消息 | `id` 填写被提及群成员的 `member_openid` |
| `@全部成员` | `<qqbot-at-everyone />` | 文本消息、Markdown 消息 | 机器人必须为该群管理员，每群每自然日最多发送 1 次 |

以下示例分别在群聊中提及单个成员与全部成员：

```python
# 群聊提及指定成员，仅限原生 Markdown 消息
await client.send_markdown(
    group_target,
    f'<qqbot-at-user id="{member_openid}" /> 请查看本次通知。',
)

# 群聊提及全部成员，支持文本与 Markdown 消息（需要群管理员权限，每群每日限 1 次）
await client.send_text(group_target, "<qqbot-at-everyone /> 今日例会将在 10 分钟后开始。")
```

## 单聊自动建议

在单聊中发送文本或原生 Markdown 消息时，可通过 `suggest_prompt` 附带可点击的快捷建议气泡。示例：

```python
await client.send_text(
    c2c_target,
    "今天想查询哪座城市的天气？",
    suggest_prompt=["北京天气", "上海天气", "深圳天气"],
)
```

`suggest_prompt` 仅适用于单聊（`c2c`）的文本（`MessageType.TEXT`）或原生 Markdown（`MessageType.MARKDOWN`）消息。支持传入 1 至 3 条非空字符串或 `{"text": "..."}`（`SuggestPrompt`），每条不超过 20 个字符。 <DocHint label="分段附带" kind="detail" text="长文本自动分段发送时，`suggest_prompt` 仅附带在最后 1 段消息上。" />

## 发送卡片消息

需要发送图文卡片或原样传递平台扩展字段时，可直接调用底层统一入口 `send()`。示例：

```python
await client.send(
    message.reply_target,
    card={
        "type": "tuwen",
        "content": {
            "title": "每日简报",
            "description": "查看今日系统状态摘要",
            "url": "https://example.com",
            "pic_url": "https://example.com/cover.png",
        },
    },
)
```

平台新增但尚未单独封装的字段可通过 `extra={...}` 原样传递。需要捕获平台响应中的 `ext_info.ref_idx` 时，可注册 `on_message_sent` 回调。 <DocHint label="回调注册" kind="detail" text="通过 `Client(on_message_sent=callback)` 或 `client.set_message_sent_hook(callback)` 注册，支持同步或异步函数。" />

## 消息撤回

调用 `await client.recall_message(target, message_id, *, hidetip=False)` 可按目标场景撤回已发送消息：

| 目标场景 | 对应接口 | 说明 |
| --- | --- | --- |
| `c2c` | `client.api.recall_c2c_message()` | 撤回单聊消息，超过 2 分钟不可撤回 |
| `group` | `client.api.recall_group_message()` | 撤回群聊消息，超过 2 分钟不可撤回 |
| `channel` | `client.api.recall_message()` | 撤回子频道消息，`hidetip=True` 时隐藏撤回提示 |
| `dm` | 无 | 不支持撤回，调用会抛出 `ValueError` |

单聊与群聊撤回失败时，SDK 按平台错误代码抛出 `MessageRecallError` 子类。 <DocHint label="异常子类" kind="detail" text="包含 `RecallPermissionDeniedError`、`RecallWindowExpiredError`、`MessageRecalledByOtherError`、`MessageAlreadyRecalledError` 与 `RecallRetryableError`，完整对照参见[错误处理](../production/error-handling.md)。" />

## 被动回复限制

当 `ReplyTarget` 携带 `message_id` 向单聊或群聊发送消息时，SDK 默认通过 `ReplyLimiter` 跟踪被动回复的有效期与次数上限：

| 消息来源 | 默认有效期 | 默认次数上限 | 群主或管理员上限 |
| --- | --- | --- | --- |
| 单聊消息（`c2c`） | 60 分钟 | 4 次 | 4 次 |
| 群聊消息（`group`） | 60 分钟 | 5 次 | 50 次 |

说明：

- 超出有效期或次数上限时，`Client.send()` 会自动移除 `msg_id`、`event_id` 与 `msg_seq`，以主动消息继续发送。 <DocHint label="群聊复用" kind="rule" text="群消息 `msg_id` 同样可用于单聊回复该消息发送者，并与群聊共用有效期和次数上限。" /> <DocHint label="调整上限" kind="tip" text="开发者为群主或管理员时，可配置 `Client(reply_limiter=ReplyLimiter(group_limit=50))`（或导入 `ADMIN_GROUP_REPLY_LIMIT`）。\n传入 `ReplyLimiter(limit=N)` 会同时覆盖单聊与群聊默认上限。" />
- 被动回复重试与 `(msg_id, msg_seq)` 幂等重发由 `Client.send()` 和 `MessageSendPolicy` 统一管理。 <DocHint label="底层接口" kind="limit" text="直接调用 `client.api.post_group_message()`、`post_c2c_message()`、`post_c2c_typing()` 每次仅发起单次 HTTP 请求。" />

## 下一步

- [单聊流式回复](streaming.md)：在单聊中逐步推送长正文。
- [按钮交互](interactions.md)：发送带回调按钮的消息并响应点击事件。
- [发送富媒体](../media/rich-media.md)：在单聊或群聊中发送图片、视频、语音、文件。
