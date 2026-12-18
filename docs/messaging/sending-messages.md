# 发送消息

本文介绍回复入站消息、向指定目标发送文本与富格式消息、撤回消息以及被动回复限制。

## 使用 `reply()` 最小回复

在经典消息回调中，直接调用消息对象的 `reply()` 即可沿原会话回复文本：

```python
import botpy
from botpy.message import C2CMessage, GroupMessage


class MyClient(botpy.Client):
    async def on_c2c_message_create(self, message: C2CMessage):
        await message.reply(content=f"收到：{message.content}")

    async def on_group_at_message_create(self, message: GroupMessage):
        await message.reply(content=f"群聊收到：{message.content}")
```

说明：

- 绑定客户端的 `Message`、`DirectMessage`、`GroupMessage` 与 `C2CMessage` 调用 `.reply()` 时，会委托至 `Client.send()` 统一发送流程，自动复用 `ReplyLimiter`、`MessageSendPolicy`、`msg_seq` 递增与 `on_message_sent` 回调。
- `reply()` 支持传入 `markdown`、`keyboard`、`card`、`suggest_prompt`（仅单聊）等与 `Client.send()` 相同的关键字参数。

## 使用 `send_text()` 回复或主动发送

在统一回调 `on_message` 中使用 `message.reply_target` 即可回复。若要主动向指定用户、群聊或子频道发送消息，可以构造省略 `message_id` 的 `ReplyTarget`：

```python
from botpy.protocol import ReplyTarget, parse_target

# 1. 被动回复入站消息
await client.send_text(message.reply_target, "处理完成。")

# 2. 向指定群聊主动发送文本
group_target = ReplyTarget(scope="group", target_id=group_openid)
await client.send_text(group_target, "定时播报已就绪。")

# 3. 通过目标字符串解析生成 ReplyTarget
c2c_target = parse_target("qqbot:c2c:<user_openid>").to_reply_target()
await client.send_text(c2c_target, "你好。")
```

说明：

- `ReplyTarget` 的 `scope` 支持 `"c2c"`、`"group"`、`"channel"` 与 `"dm"` 4 种场景。
- `send_text()` 超过 `5000` 个字符（`TEXT_CHUNK_LIMIT`）时自动分段发送，单段返回单个响应，多段返回响应列表。
- 启用 `Client(markdown_support=True)` 时，`send_text()` 默认以原生 Markdown 格式发送。
- 单聊场景还提供 `await client.send_wakeup(target, content)`（设置 `is_wakeup=True` 发送互动召回消息）与 `await client.send_typing(target, duration_seconds=60)`（发送输入状态通知）。

## 发送 Markdown、内联键盘与单聊自动建议

需要发送富格式内容或快捷建议气泡时，可使用 `send_markdown()`、`send_text_with_keyboard()` 或底层统一入口 `send()`：

```python
# 发送原生 Markdown，并校验内嵌图片转存结果
await client.send_markdown(
    message.reply_target,
    "# 状态报告\n\n服务运行正常。",
    force_verify_image_resource=True,
)

# 单聊文本或 Markdown 附带可点击的自动建议气泡
await client.send_text(
    c2c_target,
    "今天想查询哪座城市的天气？",
    suggest_prompt=["北京天气", "上海天气", "深圳天气"],
)

# 发送图文卡片（自动使用 MessageType.CARD）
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

说明：

- `send_markdown()` 中设置 `force_verify_image_resource=True` 会要求平台校验内嵌图片转存结果，转存失败时中断发送并返回错误。
- `suggest_prompt` 仅适用于单聊（`c2c`）的文本（`MessageType.TEXT`）与原生 Markdown（`MessageType.MARKDOWN`）消息，接受 `1` 至 `3` 条非空字符串或 `{"text": "..."}` 字典（`SuggestPrompt`），每条不超过 `20` 个字符。长文本自动分段时，`suggest_prompt` 仅附带在最后 1 段消息上。
- `send()` 自动忽略值为 `None` 的参数，单聊与群聊会自动推断 `MessageType`（`TEXT=0`、`TEXT_IMAGE=1`、`MARKDOWN=2`、`ARK=3`、`EMBED=4`、`INPUT_NOTIFY=6`、`MEDIA=7`、`CARD=8`）。平台新增但尚未单独封装的字段可通过 `extra={...}` 原样传递。
- 内联按钮键盘声明与点击响应参见[按钮与交互](interactions.md)。
- 配置 `Client(on_message_sent=callback)` 或调用 `client.set_message_sent_hook(callback)` 可在平台响应包含 `ext_info.ref_idx` 时接收同步或异步回调。

## 消息撤回

调用 `await client.recall_message(target, message_id, *, hidetip=False)` 可按目标场景撤回已发送消息：

| 目标场景 | 对应接口 | 说明 |
| --- | --- | --- |
| `c2c` | `client.api.recall_c2c_message()` | 撤回单聊消息，超过 `2` 分钟不可撤回 |
| `group` | `client.api.recall_group_message()` | 撤回群聊消息，超过 `2` 分钟不可撤回 |
| `channel` | `client.api.recall_message()` | 撤回子频道消息，`hidetip=True` 时隐藏撤回提示 |
| `dm` | 无 | 平台未提供频道私聊撤回路由，调用抛出 `ValueError` |

单聊与群聊撤回失败时，SDK 会按平台错误代码抛出 `MessageRecallError` 子类（`RecallPermissionDeniedError`、`RecallWindowExpiredError`、`MessageRecalledByOtherError`、`MessageAlreadyRecalledError` 与 `RecallRetryableError`），完整对照参见[异常处理与重试](../production/error-handling.md)。

## 被动回复限制与自动回退

当 `ReplyTarget` 携带 `message_id` 向单聊或群聊发送消息时，SDK 默认通过 `ReplyLimiter` 跟踪被动回复的有效期与次数上限：

| 消息来源 | 默认有效期 | 默认次数上限 | 群主或管理员上限 |
| --- | --- | --- | --- |
| 单聊消息（`c2c`） | `60` 分钟 | `4` 次 | `4` 次 |
| 群聊消息（`group`） | `60` 分钟 | `5` 次 | `50` 次 |

说明：

- 若机器人的开发者为目标群聊的群主或管理员，可通过 `Client(reply_limiter=ReplyLimiter(group_limit=50))`（或导入 `ADMIN_GROUP_REPLY_LIMIT`）将群聊上限调整为 `50` 次。
- 传入 `ReplyLimiter(limit=N)` 会覆盖单聊与群聊 2 档默认上限。
- 群消息 `msg_id` 同样可用于单聊回复该群消息的发送者，且与群内回复共用群聊有效期与次数上限。
- 超出有效期或次数上限时，`Client.send()` 自动移除 `msg_id`、`event_id` 与 `msg_seq`，以主动消息继续发送。
- 直接调用底层 `client.api.post_group_message()`、`post_c2c_message()` 或 `post_c2c_typing()` 仅发起单次 HTTP 请求，被动回复重试与 `(msg_id, msg_seq)` 幂等重发由 `Client.send()` 与 `MessageSendPolicy` 统一管理。

## 下一步

- [单聊流式回复](streaming.md)：在单聊中逐步推送长正文并附带自动建议。
- [按钮与交互](interactions.md)：发送带回调按钮的消息并响应点击事件。
- [发送富媒体](../media/rich-media.md)：在单聊与群聊中发送图片、视频、语音与文件。
