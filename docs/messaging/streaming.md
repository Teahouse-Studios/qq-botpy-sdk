# 单聊流式回复

本文介绍如何使用 `client.open_stream()` 在单聊（C2C）中发送替换模式流式回复，以及如何在正文结束后附带自动建议。

## 最小示例

收到单聊入站消息后，创建 `StreamSession`，在循环中不断传入截至当前的完整正文，结束时调用 `complete()`：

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

- `open_stream(target, *, event_id=None, throttle_ms=500, content_type="markdown", is_wakeup=None)` 仅支持 `scope == "c2c"` 且包含 `target.message_id` 的单聊回复目标。
- `stream.update(full_text)` 采用替换模式（`replace`），每次需要传入截至当前的完整文本。
- 发生异常时请调用 `stream.cancel()` 取消待发送的节流定时器。调用 `await client.close()` 时，客户端也会自动取消所有活跃的流式会话。

## 节流推送与会话状态

`StreamSession` 内部按节流间隔合并频繁更新，避免短时间内触发平台频率限制：

```python
stream = client.open_stream(
    message.reply_target,
    throttle_ms=500,
    content_type="text",
)
```

说明：

- `content_type` 支持 `"markdown"`（默认）与 `"text"`。
- `throttle_ms` 默认为 `500 ms`（`DEFAULT_STREAM_THROTTLE_MS`），内部限制下限为 `300 ms`（`MIN_STREAM_THROTTLE_MS`）。
- 同一流式会话的全部更新帧共享同一个 `msg_seq` 并递增 `index`。遇到 `RateLimitError`（HTTP `429`）或 `50000000` 至 `59999999` 服务端内部错误时，自动执行带抖动的指数退避重试（最多重试 `3` 次，默认抖动比例为 `0.2`）。
- 可通过只读属性 `stream.completed`、`stream.suggest_generating` 与 `stream.stream_message_id` 查询会话状态与平台返回的流式消息 ID。

## 携带自动建议（`suggest_prompt`）

如果需要在正文结束后生成并展示可点击的自动建议气泡，先调用 `start_suggest()` 进入建议生成状态，再在 `complete(suggest_prompt=...)` 中提交建议列表：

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

- `start_suggest(full_text=None)` 会发送状态 `11` 帧，若传入 `full_text` 会在发送前更新最终正文。
- 如果建议已经就绪，也可以跳过 `start_suggest()`，直接调用 `await stream.complete(suggest_prompt=["继续展开", "换个例子"])`。
- `suggest_prompt` 接受 `1` 至 `3` 条非空字符串或 `{"text": "..."}` 字典（`SuggestPrompt`），每条不超过 `20` 个字符，格式不符时会在发起请求前抛出 `TypeError` 或 `ValueError`。

## 状态约束与 `is_wakeup`

单聊流式消息的状态枚举定义于 `botpy.protocol.StreamInputState`：

| 枚举项 | 数值 | 含义 | 触发方法 |
| --- | --- | --- | --- |
| `StreamInputState.GENERATING` | `1` | 正文生成中 | `stream.update()` |
| `StreamInputState.DONE` | `10` | 正文生成结束（无自动建议） | `stream.complete()` |
| `StreamInputState.SUGGEST_GENERATING` | `11` | 自动建议生成中 | `stream.start_suggest()` |
| `StreamInputState.COMPLETED` | `20` | 消息发送完成（携带自动建议） | `stream.complete(suggest_prompt=...)` |

说明：

- 调用 `start_suggest()` 后，`stream.suggest_generating` 变为 `True`，此后继续调用 `stream.update()` 会抛出 `RuntimeError`。
- 协议要求携带 `suggest_prompt` 时跳过状态 `10`，由状态 `1` 或状态 `11` 直接进入状态 `20`。`stream.complete()` 会根据是否调用过 `start_suggest()` 或是否传入 `suggest_prompt` 自动选择状态 `10` 或 `20`，重复调用具备幂等性。
- 传入 `open_stream(target, is_wakeup=True)` 可将当前流式回复标记为互动召回消息。
- 直接调用底层接口 `client.api.post_c2c_stream_message()` 时，`msg_id` 与 `event_id` 可按需二选一，设置 `is_wakeup=True` 可跳过被动回复有效期校验，且 `suggest_prompt` 仅允许在 `input_state=20` 时传入。

## 下一步

- [发送消息](sending-messages.md)：查看普通单聊、群聊发送与自动建议用法。
- [异常处理与重试](../production/error-handling.md)：了解接口异常分类与重试机制。
- [频率限制与排队](../production/rate-limits.md)：查看单聊消息出站配额与优先级。
