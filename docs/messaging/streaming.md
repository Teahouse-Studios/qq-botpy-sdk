# 单聊流式回复

本文介绍如何在单聊（C2C）中使用 `client.open_stream()` 逐步推送流式回复与自动建议。

## 最小示例

收到单聊入站消息后，调用 `client.open_stream(target)` 创建 `StreamSession`，在循环中持续传入截至当前的完整正文，结束时调用 `complete()`。 <DocHint label="目标要求" kind="rule" text="`open_stream()` 仅支持 `scope == 'c2c'` 且包含 `target.message_id` 的单聊回复目标。" />

示例：

```python
stream = client.open_stream(message.reply_target)
full_text = ""

try:
    async for chunk in model_stream():
        full_text += chunk
        await stream.update(full_text)
    await stream.complete()
except Exception:
    stream.cancel()
    raise
```

说明：

- `stream.update(full_text)` 采用替换模式（`replace`），每次必须传入截至当前的完整正文，内部默认按 500 ms 节流合并高频更新。 <DocHint label="节流参数" kind="detail" text="签名为 `open_stream(target, *, event_id=None, throttle_ms=500, content_type='markdown', is_wakeup=None)`。\n`content_type` 支持 `'markdown'`（默认）或 `'text'`，`throttle_ms` 默认为 `DEFAULT_STREAM_THROTTLE_MS`（500 ms），下限为 `MIN_STREAM_THROTTLE_MS`（300 ms）。" />
- 同一流式会话共用同一个 `msg_seq` 并依次递增 `index`，遇到 `RateLimitError`（HTTP `429`）或 `50000000` 至 `59999999` 服务端内部错误时自动按带抖动的指数退避重试。 <DocHint label="重试参数" kind="detail" text="最多重试 3 次，默认抖动比例为 `0.2`。" />
- 发生异常时调用 `stream.cancel()` 取消待发送的节流定时器。 <DocHint label="会话状态" kind="detail" text="运行期间可通过只读属性 `stream.completed`、`stream.suggest_generating` 与 `stream.stream_message_id` 查询会话状态。\n调用 `await client.close()` 时，客户端会自动取消全部活跃流式会话。" />

## 附带自动建议

需要在正文结束后展示可点击的自动建议气泡时，先调用 `start_suggest()` 进入建议生成状态，再在 `complete(suggest_prompt=...)` 中提交建议列表。示例：

```python
stream = client.open_stream(message.reply_target, content_type="markdown")
full_text = ""

try:
    async for chunk in model_stream():
        full_text += chunk
        await stream.update(full_text)

    await stream.start_suggest()
    suggestions = await generate_suggestions(full_text)
    await stream.complete(suggest_prompt=suggestions)
except Exception:
    stream.cancel()
    raise
```

说明：

- `start_suggest(full_text=None)` 会发送状态 `11` 帧，传入 `full_text` 时先更新最终正文。 <DocHint label="快捷跳过" kind="tip" text="建议列表已就绪时，可直接调用 `await stream.complete(suggest_prompt=['继续展开', '换个例子'])`，无需先调用 `start_suggest()`。" />
- `suggest_prompt` 支持 1 至 3 条非空字符串或 `{"text": "..."}` 字典（`SuggestPrompt`），每条不超过 20 个字符。 <DocHint label="前置校验" kind="limit" text="格式不符时会在发起请求前抛出 `TypeError` 或 `ValueError`。" />

## 状态流转

单聊流式消息的状态枚举定义于 `botpy.protocol.StreamInputState`：

| 枚举项 | 数值 | 含义 | 触发方法 |
| --- | --- | --- | --- |
| `StreamInputState.GENERATING` | `1` | 正文生成中 | `stream.update()` |
| `StreamInputState.DONE` | `10` | 正文生成结束（无自动建议） | `stream.complete()` |
| `StreamInputState.SUGGEST_GENERATING` | `11` | 自动建议生成中 | `stream.start_suggest()` |
| `StreamInputState.COMPLETED` | `20` | 消息发送完成（携带自动建议） | `stream.complete(suggest_prompt=...)` |

`stream.complete()` 会根据是否调用过 `start_suggest()` 或是否传入 `suggest_prompt`，自动选择状态 `10` 或 `20`（携带 `suggest_prompt` 时由状态 `1` 或 `11` 直接进入状态 `20`）。 <DocHint label="状态约束" kind="rule" text="调用 `start_suggest()` 后 `stream.suggest_generating` 变为 `True`，此后继续调用 `stream.update()` 会抛出 `RuntimeError`。\n重复调用 `stream.complete()` 具备幂等性。" />

## 互动召回标记

传入 `open_stream(target, is_wakeup=True)` 可将该流式回复标记为互动召回消息。 <DocHint label="底层接口" kind="rule" text="直接调用 `client.api.post_c2c_stream_message()` 时，`msg_id` 与 `event_id` 按需二选一，传入 `is_wakeup=True` 可跳过被动回复有效期校验，`suggest_prompt` 仅允许在 `input_state=20` 时传入。" />

## 下一步

- [发送消息](sending-messages.md)：查看常规单聊、群聊发送方法。
- [错误处理](../production/error-handling.md)：了解接口异常分类，配置重试策略。
- [频率限制](../production/rate-limits.md)：查看单聊消息出站配额，了解优先级规则。
