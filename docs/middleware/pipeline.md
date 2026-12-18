# 中间件管线

本文介绍 `botpy.middleware` 统一入站消息中间件管线的执行顺序、自定义写法与上下文控制方式。

## 核心概念与执行顺序

`Client` 收到单聊（C2C）、群聊、频道或频道私聊消息后，会先将其规范化为 `InboundMessage` 并封装为 `MiddlewareContext`。随后消息依次经过注册的中间件，最后进入 `Client.on_message_context(context)`（默认转调 `on_message(context.message)`）。

中间件采用 Koa 风格异步洋葱模型，函数签名为 `async def middleware(context: MiddlewareContext, next_call: NextCallable) -> None`：

- 在 `await next_call()` 之前的代码按注册顺序依次执行，适用于前置过滤、鉴权与文本清理。
- 调用 `await next_call()` 会进入下一个中间件及最终的消息回调。
- 在 `await next_call()` 之后的代码按注册逆序依次执行，适用于耗时统计、资源回收与异常捕获。

## 编写自定义中间件

以下示例通过自定义中间件记录单条消息的处理耗时，并挂载到 `Client` 中：

```python
import time
import botpy
from botpy.middleware import MiddlewareContext, NextCallable


async def timing_middleware(context: MiddlewareContext, next_call: NextCallable) -> None:
    started = time.monotonic()
    await next_call()
    elapsed_ms = (time.monotonic() - started) * 1000
    context.log.info("消息 %s 处理完成，耗时 %.1f ms", context.message.id, elapsed_ms)


class MyClient(botpy.Client):
    async def on_message_context(self, context: MiddlewareContext) -> None:
        await self.send_text(context.reply_target, f"已收到：{context.message.content}")


client = MyClient(intents=botpy.Intents(public_messages=True))
client.use(timing_middleware)
```

说明：

- 可以通过 `client.use(mw1, mw2)` 在启动前链式追加中间件，也可以在构造客户端时传入 `Client(middlewares=[mw1, mw2])` 或 `PolicyConfig(middlewares=(mw1, mw2))`。
- 只读属性 `client.middlewares` 返回当前已注册中间件的元组。
- 同一个中间件内调用多次 `next_call()` 会抛出 `RuntimeError`。
- 离线单元测试中，可以组合使用 `create_middleware_context(client, message, logger)` 与 `await run_middleware_chain(middlewares, context)` 独立运行管线。

## `MiddlewareContext` 常用字段

所有中间件共享同一个 `MiddlewareContext` 实例，各阶段通过该对象读取消息并传递中间状态。

| 成员 | 类型 | 说明 |
| --- | --- | --- |
| `client` / `bot` | `ClientProtocol` | 当前客户端实例，支持公开只读属性 `app_id` |
| `message` | `InboundMessage` | 当前统一入站消息对象，可在中间件中替换为新对象 |
| `reply_target` | `ReplyTarget` | `message.reply_target` 的快捷只读属性 |
| `state` | `dict[str, Any]` | 各中间件共享的状态字典 |
| `logger` / `log` | `logging.Logger` | 当前日志记录器 |
| `received_at` | `int` | 接收消息时的毫秒级时间戳 |
| `stopped` | `bool` | 管线是否已被提前停止 |
| `stop_reason` | `str \| None` | 停止原因标识 |
| `aborted` | `bool` | 是否已触发中止信号 |
| `abort_event` | `asyncio.Event` | 按需创建的中止事件，耗时任务可监听该事件及时退出 |

内置中间件还会将结构化结果写入以下类型化字段，并同步保存到 `context.state` 对应键中：

- `normalized_text`：`content_sanitizer` 清理后的文本内容（同时更新 `context.message.content`）。
- `command`：`SlashCommandRouter` 解析出的 `ParsedCommand`（同步写入 `state["command"]`）。
- `mention`：`mention_gate` 生成的 `MentionDecision`（同步写入 `state["mention"]`）。
- `history`：`history_buffer` 读取的历史消息列表（同步写入 `state["history"]`）。
- `quote`：`quote_ref` 解析的 `ResolvedQuote`（同步写入 `state["quote"]`）。
- `envelope`：`envelope_formatter` 组装的上下文文本（同步写入 `state["envelope"]`）。

## 提前停止与中止信号

中间件可以通过 `context.stop()` 拦截当前消息，或通过 `context.abort()` 向正在运行的耗时任务发出中止信号。

以下示例演示如何拦截空消息，并在最终回调中监听中止事件：

```python
async def drop_empty(context: MiddlewareContext, next_call: NextCallable) -> None:
    if not (context.message.content or "").strip():
        context.stop("empty-content")
        return
    await next_call()


class MyClient(botpy.Client):
    async def on_message_context(self, context: MiddlewareContext) -> None:
        if context.abort_event.is_set():
            return
        await self.send_text(context.reply_target, context.message.content)
```

说明：

- `context.stop(reason=None)` 会将 `context.stopped` 设为 `True` 并记录 `stop_reason`。调用后直接返回即可跳过后续中间件与最终回调。
- `context.abort(reason=None)` 会将 `context.aborted` 设为 `True`，触发 `context.abort_event`，并以 `reason or "aborted"` 停止管线。
- 若自定义中间件需要动态读取运行时策略，可调用 `resolve_policy(context, path, explicit, default)`，按“明确传入的参数 → `context.state["policy"]` 嵌套字典 → 默认值”的优先级返回配置值。

## 下一步

- [斜杠命令路由](commands.md)：使用前缀路由注册命令、解析参数并控制权限。
- [内置中间件](builtin.md)：按场景启用过滤、频率限制、并发保护与会话历史中间件。
- [接收事件与统一消息模型](../messaging/receiving-events.md)：查看 `InboundMessage` 与 `ReplyTarget` 字段说明。
