# 中间件与持久化存储

本文介绍 `botpy.middleware` 提供的统一消息中间件管线，以及 `botpy.storage` 和 `botpy.protocol.session` 中的可插拔存储接口。

## 中间件管线

`Client` 收到单聊、群聊、频道或频道私聊消息后，会先将其规范化为 `InboundMessage`，封装为 `MiddlewareContext`，再依次经过注册的中间件，最终调用 `Client.on_message_context(context)`。

中间件采用 Koa 风格异步洋葱模型，签名为 `async def middleware(context: MiddlewareContext, next_call: NextCallable) -> None`。调用 `await next_call()` 会进入下游中间件与最终回调，在 `next_call()` 之前可执行前置过滤，在 `next_call()` 之后可执行清理或统计。

以下示例演示如何通过 `Client.use()` 组合多个内置中间件：

```python
import botpy
from botpy.middleware import (
    RateLimitTier,
    ScopePolicy,
    access_policy,
    concurrency_guard,
    content_sanitizer,
    error_handler,
    message_filter,
    rate_limiter,
)


class MyClient(botpy.Client):
    async def on_message_context(self, context):
        await self.send_text(context.reply_target, f"已处理：{context.message.content}")


client = MyClient(intents=botpy.Intents(public_messages=True))
client.use(
    error_handler(),
    message_filter(),
    content_sanitizer(collapse_whitespace=True, parse_face_tags=True),
    access_policy(group=ScopePolicy(mode="allowlist", allow=("group-openid",))),
    rate_limiter(per_sender=RateLimitTier(max_requests=5, window_seconds=60)),
    concurrency_guard(strategy="queue", max_queue=3),
)
```

说明：

- 既可以在构造 `Client(middlewares=[...])` 时一次性传入，也可以在启动前通过 `client.use(mw1, mw2)` 链式追加。
- 已注册的中间件元组可通过只读属性 `client.middlewares` 获取。
- `run_middleware_chain()` 禁止在同一个中间件内重复调用 `next_call()`，重复调用会抛出 `RuntimeError`。

## `MiddlewareContext` 对象

每个中间件均接收同一个 `MiddlewareContext` 实例，常用属性与方法如下表所示。

| 成员 | 类型 | 说明 |
| --- | --- | --- |
| `client` / `bot` | `ClientProtocol` | 当前客户端实例，支持公开只读属性 `app_id` |
| `message` | `InboundMessage` | 当前统一入站消息对象，可在中间件中替换为新实例 |
| `reply_target` | `ReplyTarget` | `message.reply_target` 的快捷属性 |
| `state` | `dict[str, Any]` | 中间件共享状态字典，用于在各阶段传递解析结果 |
| `normalized_text` | `str \| None` | 类型化字段，保存文本清洗后的内容（同步更新 `context.message.content`） |
| `command` | `ParsedCommand \| None` | 类型化字段，保存 `slash_command` 解析结果（同步写入 `state["command"]`） |
| `mention` | `MentionDecision \| None` | 类型化字段，保存 `mention_gate` 判定结果（同步写入 `state["mention"]`） |
| `history` | `list[HistoryEntry] \| None` | 类型化字段，保存 `history_buffer` 读取的历史消息列表（同步写入 `state["history"]`） |
| `quote` | `ResolvedQuote \| None` | 类型化字段，保存 `quote_ref` 解析的引用结果（同步写入 `state["quote"]`） |
| `envelope` | `str \| None` | 类型化字段，保存 `envelope_formatter` 拼装的上下文文本（同步写入 `state["envelope"]`） |
| `logger` / `log` | `logging.Logger` | 当前日志记录器 |
| `received_at` | `int` | 接收消息时的毫秒级时间戳 |
| `abort_event` | `asyncio.Event` | 按需创建的中止信号事件，耗时处理逻辑可监听该事件及时退出 |
| `stopped` | `bool` | 管线是否已被提前停止 |
| `stop_reason` | `str \| None` | 停止原因标识 |
| `aborted` | `bool` | 是否已触发中止信号 |
| `stop(reason=None)` | 方法 | 标记管线停止，跳过后续中间件与最终回调 |
| `abort(reason=None)` | 方法 | 将 `abort_event` 设为已触发状态并以指定原因停止管线 |

`resolve_policy(context, path, explicit, default)` 按明确传参、`context.state["policy"]` 嵌套键与默认值的顺序解析动态策略。`resolve_client_app_id(client)` 用于从客户端提取机器人 AppID（优先读取公开属性 `client.app_id`）。

## 内置中间件参考

常用内置中间件与辅助类型均可以从 `botpy.middleware` 或顶层 `botpy` 导入。其中 `ClientProtocol`、`resolve_client_app_id`、`DEFAULT_RATE_LIMIT_MAX_KEYS` 与 `DEFAULT_MAX_HISTORY_GROUPS` 仅从 `botpy.middleware` 导出。

### 消息过滤与清洗

`message_filter` 用于过滤机器人自身消息并按消息 ID 去重：

```python
from botpy.middleware import message_filter

mw = message_filter(
    skip_self_echo=True,
    deduplicate=True,
    window_seconds=5.0,
    max_size=1000,
)
```

说明：

- `skip_self_echo` 为 `True` 时过滤 `author_is_bot is True` 的消息，停止原因为 `"self-echo"`。
- `deduplicate` 为 `True` 时在 `window_seconds` 秒窗口内对相同 `message.id` 去重，最多保留 `max_size` 条记录，停止原因为 `"deduplication"`。

`content_sanitizer` 用于清理提及标签、表情标签与空白字符，并更新 `context.message.content`：

```python
from botpy.middleware import content_sanitizer

mw = content_sanitizer(
    strip_bot_mention=True,
    strip_all_mentions=False,
    collapse_whitespace=False,
    parse_face_tags=False,
    bot_id=None,
    transform=None,
)
```

说明：

- `strip_all_mentions=True` 移除所有 `<@!...>` 提及标签。为 `False` 且 `strip_bot_mention=True` 时仅移除当前机器人的提及标签。
- `parse_face_tags=True` 将 QQ 表情标签转换为对应表情符号或文本描述，为 `False` 时直接移除表情标签。
- `transform(content, context)` 支持在清洗完成后执行自定义文本变换。

### 访问控制与提及判断

`access_policy` 按单聊、群聊与频道 3 种作用域执行允许或拒绝规则：

```python
from botpy.middleware import ScopePolicy, access_policy

mw = access_policy(
    c2c=ScopePolicy(mode="open", deny=("blocked-user",)),
    group=ScopePolicy(mode="allowlist", allow=("group-a", "group-b")),
    guild=ScopePolicy(mode="disabled"),
    on_block=lambda ctx, reason: ctx.log.info("已拦截请求：%s", reason),
)
```

说明：

- `ScopePolicy.mode` 支持 `"open"`、`"allowlist"` 与 `"disabled"` 3 种模式。
- `allow` 与 `deny` 均支持字符串（支持 `"*"` 通配）、正则表达式 `re.Pattern` 或同步/异步判断函数，且 `deny` 优先级高于 `mode` 与 `allow`。
- 频道私聊（`dm`）沿用 `c2c` 策略，群聊（`group`）匹配 `target_id`，频道（`channel`）匹配子频道 `target_id`。拦截时停止原因以 `"access:"` 开头。

`mention_gate` 用于判定群聊消息是否提及机器人，并将结果 `MentionDecision` 写入 `context.state["mention"]`：

```python
from botpy.middleware import mention_gate

mw = mention_gate(
    require_mention_in_group=True,
    always_answer_c2c=True,
    is_implicit_mention=None,
    on_skip=None,
    ignore_other_mentions=False,
    passthrough=False,
    resolve_config=None,
)
```

说明：

- `MentionDecision` 包含 `was_mentioned`、`implicit`、`should_answer` 与 `reason`（`"no_mention"`、`"other_mention"` 或 `"passthrough"`）4 个字段。
- 设为 `passthrough=True` 时仅记录 `context.state["mention"]`，放行消息继续流向后续中间件，适合搭配 `history_buffer` 记录非提及消息。
- 支持通过 `resolve_config(context)`（键名为 `require_mention_in_group` 与 `ignore_other_mentions`）或 `context.state["policy"]["group"]`（键名为 `require_mention` 与 `ignore_other_mentions`）动态覆盖对应配置。

### 频率限制与并发保护

`rate_limiter` 基于滑动窗口对入站消息执行全局、会话与发送者 3 级频率限制：

```python
from botpy.middleware import RateLimitTier, rate_limiter

mw = rate_limiter(
    per_sender=RateLimitTier(max_requests=5, window_seconds=60),
    per_group=RateLimitTier(max_requests=20, window_seconds=60),
    global_limit=RateLimitTier(max_requests=100, window_seconds=60),
    on_limit=lambda ctx, tier: ctx.client.send_text(ctx.reply_target, "请求过于频繁，请稍后再试。"),
)
```

说明：

- 触发限制时调用 `on_limit(context, tier_name)` 并停止管线，停止原因为 `"rate-limit:<tier_name>"`。
- 群聊与频道按 `target_id` 计数 `per_group`，单聊与频道私聊按 `author_id` 计数。
- 支持通过 `max_keys`（默认 `10_000`，常量 `DEFAULT_RATE_LIMIT_MAX_KEYS`）限制滑动窗口缓存键数，并均摊清理已过期键。

`concurrency_guard` 按 `ReplyTarget`（`scope:target_id`）串行化同一会话内的消息处理，防止并发冲突：

```python
from botpy.middleware import concurrency_guard

mw = concurrency_guard(
    strategy="queue",
    max_queue=3,
    max_processing_seconds=60,
    on_drop=None,
    on_merge=None,
    urgent_predicate=None,
)
```

说明：

- `strategy="queue"`：将后续消息放入等待队列依次执行，队列长度达到 `max_queue` 后丢弃新消息。
- `strategy="drop"`：会话繁忙时直接丢弃新消息。
- `strategy="abort"`：新消息到达时调用正在执行上下文的 `abort()` 并取消已排队消息，待当前任务释放后执行新消息。
- `strategy="merge"`：缓存等待期间到达的多条消息，在当前任务完成后通过 `on_merge`（默认按换行拼接文本并合并附件）合并为一条消息处理。满足 `urgent_predicate(context)` 的紧急消息会跳过缓冲直接并行执行。
- `max_processing_seconds` 默认为 `0`（不限制处理时长）。设为大于 `0` 的数值时，超时会触发 `context.abort("concurrency:processing-timeout")`。

### 斜杠命令路由

`slash_command` 创建 `SlashCommandRouter`，可将其 `.middleware` 注册到管线中解析并分发前缀命令：

```python
from botpy.middleware import SlashCommand, slash_command


router = slash_command(
    prefixes=("/", "!"),
    auto_help=True,
    require_mention_in_group=True,
)
router.register(
    SlashCommand(
        name=("ping", "p"),
        description="检查机器人状态",
        usage="/ping",
        scope="all",
        handler=lambda ctx: "pong",
    )
)

client.use(router.middleware)
```

说明：

- `SlashCommand.name` 支持单个字符串或别名元组，匹配时不区分大小写。
- `SlashCommand.scope` 支持 `"all"`、`"c2c"`（同时匹配 `c2c` 与 `dm`）、`"group"`、`"channel"` 与 `"dm"`。
- 命中命令时，解析结果 `ParsedCommand(name, args, raw)` 写入 `context.state["command"]` 与 `context.command`，命令返回值自动通过 `on_result` 或 `client.send_text()` 回复，随后停止管线。
- `SlashCommand.authorized` 支持同步或异步权限检查，返回 `True` 表示放行，返回字符串时将该字符串作为拒绝提示回复给用户。
- `auto_help=True` 时自动注册 `/help` 命令列出全部未隐藏的命令。

### 对话上下文与输入状态

以下 4 个中间件面向对话式与大模型应用：

- `typing_indicator(duration_seconds=60, predicate=None, await_typing=False, keepalive=True, keepalive_interval_seconds=50)`：处理单聊（`c2c`）消息时自动发送“正在输入”状态，并在下游执行期间按间隔续期，结束后取消并等待回收续期任务与初始任务。
- `history_buffer(limit=50, store=None, record_on_skip=True, group_key=None)`：记录群聊历史消息，将当前消息之前的 `list[HistoryEntry]` 写入 `context.history` 与 `context.state["history"]`。默认使用 `MemoryHistoryStore(max_groups=10_000)`（常量 `DEFAULT_MAX_HISTORY_GROUPS`，按 LRU 淘汰），可替换为 `KVHistoryStore`。
- `quote_ref(store=None, max_size=500, content_limit=200, enrich_entry=None, prefer_msg_elements=True)`：索引 `msg_idx` 与消息内容，并在收到包含 `ref_msg_idx` 的引用消息时解析被引用内容，写入 `context.quote` 与 `context.state["quote"]`（`ResolvedQuote`）。默认使用 `MemoryRefIndexStore`，可替换为 `KVRefIndexStore`。
- `envelope_formatter(history_limit=5, include_quote=True, include_sender=True, formatter=None)`：将发送者、引用内容、近期历史与当前消息组合为结构化文本，写入 `context.envelope` 与 `context.state["envelope"]`。

### 异常处理

`error_handler(handler=None, *, rethrow=False, predicate=None)` 捕获下游中间件与回调抛出的异常并记录错误日志：

- 传入 `handler(exc, context)` 可自定义异常反馈或告警逻辑。
- 传入 `predicate(exc)` 时仅处理满足条件的异常，其余异常继续向上抛出。
- `rethrow=True` 时在记录日志并执行 `handler` 后继续向上抛出异常。

## 持久化存储与适配器

`botpy.storage` 定义了支持 TTL 的异步键值存储协议 `KVStore`，提供内存与 JSON 文件 2 种内置实现，以及面向 Gateway 会话、对话历史与引用索引的 3 个适配器。

### 键值存储实现

- `MemoryKVStore(clock=time.monotonic, max_size=10_000)`：进程内内存键值存储，默认使用单调时钟与 `DEFAULT_KV_MAX_SIZE`（`10_000`）LRU 容量上限，适用于测试与临时状态。
- `JsonFileKVStore(directory, *, file_name="kv-store.json", save_throttle=1, max_size=10_000, clock=time.time, logger=None)`：单进程 JSON 文件键值存储（兼容别名 `FileKVStore`），支持有界 LRU 容量上限、紧凑 JSON 序列化与后台异步节流原子写入，退出前请调用 `await store.close()` 或 `await store.flush()`。
- 自定义外部存储：多进程部署时可按 `KVStore` 协议实现 `get`、`set`、`delete`、`has`、`keys`、`clear` 6 个异步方法，接入 Redis 或关系型数据库。

### 存储适配器

以下示例将同一个 `JsonFileKVStore` 同时用于 Gateway 会话恢复、群聊历史与引用索引：

```python
from botpy.middleware import history_buffer, quote_ref
from botpy.storage import (
    JsonFileKVStore,
    KVHistoryStore,
    KVRefIndexStore,
    KVSessionStore,
)

kv = JsonFileKVStore("./.botpy-data", file_name="state.json")

client = MyClient(
    intents=intents,
    session_store=KVSessionStore(kv, ttl=300),
)
client.use(
    history_buffer(store=KVHistoryStore(kv, ttl=3600)),
    quote_ref(store=KVRefIndexStore(kv)),
)
```

说明：

- `KVSessionStore(store, *, prefix="botpy:session:", ttl=300)`：实现 `SessionStore` 协议，供 `Client(session_store=...)` 持久化 Gateway 会话。
- `KVHistoryStore(store, *, prefix="botpy:history:", ttl=None)`：实现 `HistoryStore` 协议，供 `history_buffer(store=...)` 使用，按会话键细粒度加锁保护并发读写与清理。`HistoryEntry` 与 `RefEntry` 均定义于 `botpy.storage` 并同步从 `botpy.middleware` 导出。
- `KVRefIndexStore(store, *, prefix="botpy:ref:", ttl=7 * 24 * 60 * 60)`：实现 `RefIndexStore` 协议，供 `quote_ref(store=...)` 使用。

### 独立 Gateway 会话存储

仅需要持久化 Gateway 会话而无需通用键值存储时，可以直接使用 `botpy.protocol` 导出的专用实现：

- `MemorySessionStore(ttl=300)`：带过期的进程内会话存储。
- `JsonFileSessionStore(directory, *, ttl=300, save_throttle=1)`（兼容别名 `FileSessionStore`）：按 `app_id` 与分片编号分别写入独立 JSON 文件，参见[传输层、重连与 Webhook](transport.md)。

## 相关

- [快速开始与客户端配置](getting-started.md)
- [事件监听与模型](events.md)
- [传输层、重连与 Webhook](transport.md)
