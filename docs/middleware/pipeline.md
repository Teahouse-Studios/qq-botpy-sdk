# 中间件管线

本文介绍如何使用 `botpy.middleware` 编写、挂载并控制入站消息中间件。

## 管线速览

入站消息处理由挂载、执行顺序与流程控制 3 个核心环节组成：

- **挂载入口**：调用 `client.use(mw1, mw2)` 在启动前链式追加，或在初始化 `Client(middlewares=[...])` 时传入。 <DocHint label="其他入口" kind="detail" text="也可通过 `PolicyConfig(middlewares=(...))` 配置。\n只读属性 `client.middlewares` 返回当前已注册中间件的元组。" />
- **洋葱模型**：单聊（C2C）、群聊、频道与频道私聊消息先规范化为 `InboundMessage` 并封装为 `MiddlewareContext`，随后按注册顺序进入各中间件，最终由 `Client.on_message_context(context)` 处理。 <DocHint label="执行规则" kind="rule" text="`on_message_context()` 默认调用 `on_message(context.message)`。\n`await next_call()` 之前按注册顺序执行，之后按注册逆序执行，同一中间件内重复调用 `next_call()` 会抛出 `RuntimeError`。" />
- **流程控制**：调用 `context.stop()` 拦截后续阶段，调用 `context.abort()` 触发中止事件通知耗时任务及时退出。

## 最小示例

以下示例定义一个统计处理耗时的中间件，并挂载到 `Client`：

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

- 中间件签名为 `async def middleware(context: MiddlewareContext, next_call: NextCallable) -> None`。
- `await next_call()` 之前适合前置过滤、权限校验或文本清理，之后适合耗时统计、资源回收或异常捕获。

## 上下文对象

同一条消息的全部中间件共享同一个 `MiddlewareContext` 实例，用于读取消息和传递状态。

常用基础成员如下：

| 成员 | 类型 | 说明 |
| --- | --- | --- |
| `client` / `bot` | `ClientProtocol` | 当前客户端实例 <DocHint label="公开属性" kind="detail" text="支持访问客户端公开只读属性 `app_id`。" /> |
| `message` / `reply_target` | `InboundMessage` / `ReplyTarget` | 统一入站消息（可在中间件中替换）与快捷回复目标 |
| `state` | `dict[str, Any]` | 各中间件共享的状态字典 |
| `logger` / `log` | `logging.Logger` | 当前日志记录器 |
| `received_at` | `int` | 接收消息时的毫秒级时间戳 |
| `stopped` / `stop_reason` | `bool` / `str \| None` | 管线停止状态与停止原因标识 |
| `aborted` / `abort_event` | `bool` / `asyncio.Event` | 中止状态与按需创建的中止事件 |

内置中间件还会将解析结果写入对应的类型化字段，并同步保存至 `context.state`：

| 字段 | 写入来源 | 说明 |
| --- | --- | --- |
| `normalized_text` | `content_sanitizer` | 清理后的文本内容，同时更新 `context.message.content` |
| `command` | `SlashCommandRouter` | 解析所得的 `ParsedCommand`，同步写入 `state["command"]` |
| `mention` | `mention_gate` | 生成的 `MentionDecision`，同步写入 `state["mention"]` |
| `history` | `history_buffer` | 读取的历史消息列表，同步写入 `state["history"]` |
| `quote` | `quote_ref` | 解析所得的 `ResolvedQuote`，同步写入 `state["quote"]` |
| `envelope` | `envelope_formatter` | 组装的上下文文本，同步写入 `state["envelope"]` |

## 流程控制

中间件可通过 `context.stop()` 提前拦截消息，耗时回调则可通过 `context.abort_event` 响应外部中止信号。

以下示例拦截空文本消息，并在回调中检查中止事件：

```python
import botpy
from botpy.middleware import MiddlewareContext, NextCallable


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

- **提前拦截**：调用 `context.stop(reason=None)` 后直接返回，管线即跳过后续中间件与消息回调。 <DocHint label="状态更新" kind="detail" text="`stop()` 会将 `context.stopped` 设为 `True`，并记录 `stop_reason`。" />
- **中止信号**：外部调用 `context.abort(reason=None)` 会触发 `context.abort_event`，便于耗时任务及时退出。 <DocHint label="中止细节" kind="detail" text="`abort()` 将 `context.aborted` 设为 `True`，并以 `reason or 'aborted'` 停止管线。\n`abort_event` 仅在首次访问时创建 `asyncio.Event` 实例。" />

## 进阶用法

- **读取动态策略**：自定义中间件可调用 `resolve_policy(context, path, explicit, default)` 读取运行时配置。 <DocHint label="优先级" kind="rule" text="依次采用明确传入的 `explicit`、`context.state['policy']` 嵌套字典中对应 `path` 的取值，以及默认值 `default`。" />
- **离线运行管线**：单元测试中可组合 `create_middleware_context(client, message, logger)` 与 `await run_middleware_chain(middlewares, context)` 独立执行管线。 <DocHint label="返回值" kind="detail" text="管线正常执行完毕时返回 `True`，提前停止时返回 `False`。" />

## 下一步

- [斜杠命令路由](commands.md)：使用前缀路由注册命令并解析参数。
- [内置中间件](builtin.md)：按场景启用过滤、频率限制、并发保护等内置中间件。
- [接收消息](../messaging/receiving-events.md)：查看 `InboundMessage` 和 `ReplyTarget` 字段说明。
