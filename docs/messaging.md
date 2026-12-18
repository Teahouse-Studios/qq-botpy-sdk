# 消息发送、流式回复与交互

本文介绍 `Client` 的统一消息发送接口、被动回复限制、消息撤回、单聊流式回复、交互确认、出站钩子以及通用 REST 与用户接口。

## 统一消息发送

`Client` 提供面向单聊（C2C）、群聊、频道与频道私聊（DM）的统一发送入口，所有方法均以 `ReplyTarget` 作为目标参数：

| 方法 | 说明 |
| --- | --- |
| `send(target, *, content=None, msg_type=None, markdown=None, ark=None, embed=None, media=None, keyboard=None, message_reference=None, card=None, input_notify=None, is_wakeup=None, suggest_prompt=None, extra=None)` | 底层统一发送入口，单聊与群聊自动推断 `msg_type` 并递增 `msg_seq`，`extra` 原样传递未封装字段 |
| `send_text(target, content, *, suggest_prompt=None)` | 发送文本消息，超过 `5000` 个字符时自动切分（多段时 `suggest_prompt` 仅附于尾段）。启用 `Client(markdown_support=True)` 时使用 Markdown 发送 |
| `send_markdown(target, content, keyboard=None, *, force_verify_image_resource=None, suggest_prompt=None)` | 发送原生 Markdown 消息，支持附带内联键盘、图片转存校验开关与单聊自动建议 |
| `send_text_with_keyboard(target, content, keyboard, *, suggest_prompt=None)` | 发送带内联键盘的文本消息 |
| `send_wakeup(target, content, *, suggest_prompt=None)` | 发送单聊唤醒消息（仅支持 `c2c` 目标），自动设置 `is_wakeup=True` |
| `send_typing(target, duration_seconds=60)` | 向单聊用户发送“正在输入”状态通知（仅支持 `c2c` 目标） |
| `recall_message(target, message_id, *, hidetip=False)` | 按场景撤回消息，支持 `c2c`、`group` 与 `channel` 目标 |

以下示例演示常用消息发送方式：

```python
# 发送文本（单段返回单个响应，多段返回响应列表）
await client.send_text(context.reply_target, "处理完成。")

# 发送 Markdown 并启用图片转存校验
await client.send_markdown(
    context.reply_target,
    "# 状态报告\n\n服务运行正常。",
    force_verify_image_resource=True,
)

# 发送图文卡片（自动使用 msg_type=8）
await client.send(
    context.reply_target,
    card={
        "type": "tuwen",
        "content": {
            "title": "标题",
            "description": "摘要说明",
            "url": "https://example.com",
            "pic_url": "https://example.com/cover.png",
        },
    },
)
```

说明：

- `send_markdown()` 中 `force_verify_image_resource=True` 会要求平台校验 Markdown 内嵌图片的转存结果，转存失败时中断发送并返回错误。省略该参数时沿用平台默认行为。
- 键盘对象或单个按钮支持设置 `small=True` 启用小尺寸按钮布局。SDK 会在发送前转换为 `keyboard.content.style.font_size = "small"`，并保留其他样式字段。
- 单聊与群聊的 `msg_type` 枚举统一定义在 `botpy.types.message.MessageType`（同步从 `botpy.protocol` 导出，`GroupMessageType` 为兼容别名），包括 `TEXT=0`、`TEXT_IMAGE=1`、`MARKDOWN=2`、`ARK=3`、`EMBED=4`、`INPUT_NOTIFY=6`、`MEDIA=7`、`CARD=8`。
- 绑定客户端的经典消息对象（`Message`、`DirectMessage`、`GroupMessage` 与 `C2CMessage`）调用 `.reply()` 时，统一委托至 `Client.send()` 发送管线并复用 `ReplyLimiter`、`MessageSendPolicy`、`msg_seq` 递增与 `on_message_sent` 回调。
- 群聊主动或事件回复接口 `client.api.post_group_message()` 支持的 `event_id` 事件类型为 `INTERACTION_CREATE`、`GROUP_ADD_ROBOT` 与 `GROUP_BOT_RECV_SCOPE_CHANGE`。直接调用 `post_group_message()`、`post_c2c_message()` 或 `post_c2c_typing()` 仅发起单次 HTTP 请求，被动回复重试与 `(msg_id, msg_seq)` 幂等重发由 `Client.send()` 与 `MessageSendPolicy` 统一管理。
- `send()` 自动过滤值为 `None` 的字段，仅在频道（`channel`）与频道私聊（`dm`）之外的场景附加 `msg_type` 与 `msg_seq`。
- `Client.send()` 自动按 `MessageSendPolicy` 处置平台 `err_code` 与网络异常，详细规则参见[错误处理与日志配置](error-handling.md)。

## 单聊自动建议（`suggest_prompt`）

单聊文本（`msg_type=0`）与原生 Markdown（`msg_type=2`）消息支持附带 `suggest_prompt`，用于在客户端展示可点击的快捷建议气泡（点击后直接作为用户消息发送）：

```python
await client.send_text(
    context.reply_target,
    "今天想查询哪座城市的天气？",
    suggest_prompt=["北京天气", "上海天气", "深圳天气"],
)

await client.send_markdown(
    context.reply_target,
    "### 查询完成\n\n你可以继续执行以下操作：",
    suggest_prompt=[{"text": "查看未来 7 天"}, {"text": "切换城市"}],
)
```

说明：

- 仅适用于单聊（`c2c`）的文本与 Markdown 消息，群聊与频道目标不支持该字段。
- `suggest_prompt` 接受字符串序列或 `botpy.types.message.SuggestPrompt`（`{"text": "..."}`）字典序列，数量为 `1` 至 `3` 条（`MAX_SUGGEST_PROMPTS = 3`），每条非空且不超过 `20` 个字符（`MAX_SUGGEST_PROMPT_LENGTH = 20`）。
- 底层校验与格式转换由 `botpy.protocol.normalize_suggest_prompt()` 完成，参数类型或长度不符合要求时会在发起请求前抛出 `TypeError` 或 `ValueError`。
- `send_text()` 切分长文本为多段发送时，`suggest_prompt` 仅附加至最后 1 段消息。
- 底层接口 `client.api.post_c2c_message(..., suggest_prompt=...)` 与经典消息方法 `C2CMessage.reply(suggest_prompt=...)` 均支持该参数。

## 被动回复限制与自动回退

当 `ReplyTarget` 携带 `message_id` 发送单聊或群聊消息时，SDK 通过 `ReplyLimiter` 跟踪被动回复的有效期与次数上限：

| 消息来源 | 默认有效期 | 默认次数上限 | 群主或管理员上限 |
| --- | --- | --- | --- |
| 单聊消息（`c2c`） | `60` 分钟 | `4` 次 | `4` 次 |
| 群聊消息（`group`） | `60` 分钟 | `5` 次 | `50` 次 |

说明：

- 当机器人的开发者为目标群聊的群主或管理员时，可通过 `Client(reply_limiter=ReplyLimiter(group_limit=50))`（或导入 `ADMIN_GROUP_REPLY_LIMIT`）将群聊上限调整为 `50` 次。
- 若明确传入 `ReplyLimiter(limit=N)`，则 `limit` 会作为全局上限覆盖单聊与群聊 2 档默认值。
- 群消息的 `msg_id` 同样可用于单聊接口回复该群消息的发送者（前提为好友关系）。`Client` 会记录入站消息的原始来源，使同一条群消息 `msg_id` 在群聊与单聊回复之间共用群聊有效期与次数上限。
- 超出有效期或次数上限时，`Client.send()` 会移除 `msg_id`、`event_id` 与 `msg_seq`，自动以主动消息发送。

## 消息撤回

`await client.recall_message(target, message_id, *, hidetip=False)` 根据 `target.scope` 调用对应的撤回接口：

- `c2c`：调用 `client.api.recall_c2c_message()`。
- `group`：调用 `client.api.recall_group_message()`。
- `channel`：调用 `client.api.recall_message()`，`hidetip=True` 时隐藏撤回提示。
- `dm`：平台未提供频道私聊撤回路由，调用会抛出 `ValueError`。

单聊与群聊撤回失败时，SDK 会将平台错误代码映射为 `MessageRecallError` 子类（`RecallPermissionDeniedError`、`RecallWindowExpiredError`、`MessageRecalledByOtherError`、`MessageAlreadyRecalledError`、`RecallRetryableError`），完整对照参见[错误处理与日志配置](error-handling.md)。

## 单聊流式消息

`client.open_stream()` 为携带入站 `message_id` 的单聊（`c2c`）目标创建替换模式（replace-mode）流式回复会话 `StreamSession`，支持正文流式更新与可选的自动建议生成阶段：

```python
stream = client.open_stream(
    context.reply_target,
    throttle_ms=500,
    content_type="markdown",
)
full_text = ""

try:
    async for chunk in model_stream():
        full_text += chunk
        await stream.update(full_text)

    # 可选：进入自动建议生成中阶段（状态 11），随后在状态 20 帧中附带 suggest_prompt
    await stream.start_suggest()
    suggestions = await generate_suggestions(full_text)
    await stream.complete(suggest_prompt=suggestions)
except Exception:
    stream.cancel()
    raise
```

说明：

- `open_stream(target, *, event_id=None, throttle_ms=500, content_type="markdown", is_wakeup=None)` 仅支持 `scope == "c2c"` 且包含 `target.message_id` 的目标。`content_type` 支持 `"markdown"` 或 `"text"`，`is_wakeup=True` 用于互动召回流式消息，并默认启用 `0.2` 重试抖动（`DEFAULT_RETRY_JITTER`）。
- 平台流式状态枚举定义在 `botpy.protocol.StreamInputState`，包括 `GENERATING = 1`（生成中）、`DONE = 10`（生成结束）、`SUGGEST_GENERATING = 11`（自动建议生成中）与 `COMPLETED = 20`（消息发送完成）。
- 若不需要自动建议，直接调用 `await stream.complete()` 发送状态 `10` 帧结束会话。若需要携带 `suggest_prompt`，协议要求跳过状态 `10`。你可以直接调用 `await stream.complete(suggest_prompt=[...])`（由状态 `1` 进入状态 `20`），或先调用 `await stream.start_suggest(full_text=None)` 发送状态 `11` 帧，再调用 `await stream.complete(suggest_prompt=[...])` 发送状态 `20` 帧。
- 调用 `start_suggest()` 后，只读属性 `stream.suggest_generating` 变为 `True`，此时继续调用 `stream.update()` 会抛出 `RuntimeError`。
- `stream.update(full_text)` 接收截至当前的完整文本，按不低于 `300 ms`（`MIN_STREAM_THROTTLE_MS`）的节流间隔向平台发送更新帧。所有帧共享同一个 `msg_seq` 并递增 `index`，遇到 `RateLimitError`（HTTP `429`）或 `50000000` 至 `59999999` 服务端内部错误时执行带抖动的有界指数退避重试。
- `stream.complete()` 重复调用具备幂等性。异常中断时请调用 `stream.cancel()` 取消待发送定时器。客户端执行 `close()` 时会自动取消所有活跃的流式会话。
- 可通过只读属性 `stream.completed`、`stream.suggest_generating` 与 `stream.stream_message_id` 查询会话状态与平台返回的流式消息 ID。
- 直接调用底层 `client.api.post_c2c_stream_message()` 时，`msg_id` 与 `event_id` 支持按需二选一（支持传入 `is_wakeup=True` 跳过有效期校验），`suggest_prompt` 仅允许在 `input_state=20` 的请求中携带。

## 交互确认（Interaction ACK）

收到按钮点击等交互事件后，可以通过高层上下文回调或经典事件对象向平台返回确认状态：

```python
import botpy


class MyClient(botpy.Client):
    async def on_interaction_context(self, context):
        interaction_id = context.event.data["id"]
        context.state["handled"] = True
        await self.acknowledge_interaction(interaction_id, code=0)

    async def on_interaction_create(self, interaction):
        await interaction.acknowledge(code=0)
```

说明：

- `client.acknowledge_interaction(interaction, code=0, data=None)` 既接受字符串形式的交互 ID，也接受包含 `id` 属性的 `Interaction` 对象。
- 底层调用 `client.api.on_interaction_result(interaction_id, code=0, data=None)`。

## 出站消息引用钩子

当平台发送消息响应包含 `ext_info.ref_idx` 时，SDK 会触发 `on_message_sent` 回调，便于将机器人发出消息的 `ref_idx` 写入引用索引：

```python
def on_sent(ref_idx, meta):
    print(ref_idx, meta["scope"], meta["target_id"])


client = botpy.Client(intents=intents, on_message_sent=on_sent)

# 运行期间也可以动态替换或清除回调函数
client.set_message_sent_hook(None)
```

说明：

- 回调函数同时支持同步函数与异步协程，接收 `ref_idx`（字符串）与 `meta`（包含 `scope`、`target_id`、`payload` 或 `kind` 的字典）2 个参数。
- 回调内部抛出异常时仅记录告警日志，对消息发送返回值无影响。

## 通用 REST 接口、用户信息与分享链接

### 通用 REST 调用

对于尚未单独封装的开放平台 REST 接口，可以通过 `client.api` 直接发起已鉴权、带频率限制的请求：

```python
guilds = await client.api.get("/users/@me/guilds", params={"limit": 100})
result = await client.api.post("/v2/custom/endpoint", json={"enabled": True})
token = await client.api.get_token()
```

说明：

- 提供 `get()`、`post()`、`put()`、`patch()`、`delete()` 与通用 `request(method, path, *, params=None, json=None, retry_unsafe=False, timeout=None, priority=None)`。
- `POST` 与 `PATCH` 默认仅在明确传入 `retry_unsafe=True` 时才会自动重试状态码错误。
- `await client.api.get_token(force_refresh=False)` 返回当前有效的 access token。

### 获取用户信息

```python
info = await client.api.get_user_info(user_openid)
print(info["username"], info["avatar"], info["allow_proactive_msg"])
```

`get_user_info(user_openid)` 调用 `GET /v2/users/{user_openid}/info`（频率限制为 `10 QPS`），返回 `botpy.types.user.UserInfo`。`union_openid` 仅在用户绑定第三方应用时返回，`allow_proactive_msg` 表示用户是否接受机器人主动消息。

### 生成好友分享链接

```python
link = await client.api.generate_url_link(callback_data="invite_001")
print(link["data"]["url"])
```

`generate_url_link(callback_data=None)` 调用 `POST /v2/generate_url_link`（频率限制为 `50 QPS`），生成邀请用户添加机器人为好友的分享链接。`callback_data` 为可选字符串，长度上限为 `32` 个字符，用户通过链接添加好友时会原样返回给开发者。返回类型定义在 `botpy.types.group.ShareLink`。

## 相关

- [事件监听与模型](events.md)
- [媒体上传、素材管理与工具函数](media.md)
- [请求频率限制与排队](rate-limits.md)
- [错误处理与日志配置](error-handling.md)
