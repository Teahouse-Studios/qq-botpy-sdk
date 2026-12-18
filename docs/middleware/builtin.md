# 内置中间件

本文按常见使用场景介绍 `botpy.middleware` 提供的内置中间件，并说明各项关键参数与导出路径。

常用中间件与辅助类型均可以从顶层 `botpy` 或 `botpy.middleware` 导入。文末单独列出仅从 `botpy.middleware` 导出的符号。

## 输入清理与提及过滤

这一组中间件通常放在管线前段，用于去重、清理文本并判断群消息是否需要回复。

### 消息过滤 `message_filter`

过滤机器人自身发出的消息，并在时间窗口内按消息 ID 去重：

```python
from botpy.middleware import message_filter

client.use(message_filter())
```

关键参数：

- `skip_self_echo=True`：过滤 `author_is_bot is True` 的消息，停止原因为 `"self-echo"`。
- `deduplicate=True`：在 `window_seconds` 秒内对相同 `message.id` 去重，停止原因为 `"deduplication"`。
- `window_seconds=5.0`：去重时间窗口（秒），必须大于或等于 `0`。
- `max_size=1000`：内存去重缓存的最大消息数，必须大于 `0`。

### 内容清理 `content_sanitizer`

清理提及标签、QQ 表情标签和首尾空白，并将结果同步写入 `context.normalized_text` 与 `context.message.content`：

```python
from botpy.middleware import content_sanitizer

client.use(content_sanitizer())
```

关键参数：

- `strip_bot_mention=True`：移除当前机器人的 `<@!...>` 提及标签。可通过 `bot_id` 指定目标 ID，省略时自动读取客户端 `app_id`。
- `strip_all_mentions=False`：设为 `True` 时移除所有 `<@!...>` 提及标签。
- `parse_face_tags=False`：为 `True` 时将 QQ 表情标签转换为对应表情符号或文本描述，为 `False` 时直接移除表情标签。
- `collapse_whitespace=False`：为 `True` 时将连续空白合并为单个空格。
- `transform=None`：可选转换函数 `transform(content, context) -> str`，在基础清理之后执行。

### 群聊提及过滤 `mention_gate`

判断群聊消息是否提及机器人，并将 `MentionDecision(was_mentioned, implicit, should_answer, reason)` 写入 `context.mention` 与 `context.state["mention"]`：

```python
from botpy.middleware import mention_gate

client.use(mention_gate())
```

关键参数：

- `require_mention_in_group=True`：群聊场景下是否要求提及机器人。
- `always_answer_c2c=True`：单聊（`c2c`）与频道私聊（`dm`）是否始终放行。
- `is_implicit_mention=None`：同步或异步自定义判定函数，用于识别未带 `@` 标记的隐式触发条件。
- `ignore_other_mentions=False`：为 `True` 且消息仅提及了其他成员时，将判定 `reason` 标记为 `"other_mention"`（其余未提及情况为 `"no_mention"`，放行时为 `"passthrough"`）。
- `passthrough=False`：设为 `True` 时仅记录判定结果并继续放行，适合与 `history_buffer` 配合记录普通群消息。
- `on_skip=None`：判定跳过时触发的同步或异步回调 `on_skip(context, decision)`。
- `resolve_config=None`：按消息动态返回配置字典的回调，支持 `require_mention_in_group` 与 `ignore_other_mentions` 2 个键。也可通过 `context.state["policy"]["group"]` 中的 `require_mention` 与 `ignore_other_mentions` 动态覆盖。

## 访问控制

`access_policy` 按单聊、群聊与频道 3 种作用域执行允许或拒绝规则：

```python
from botpy.middleware import ScopePolicy, access_policy

client.use(
    access_policy(
        group=ScopePolicy(mode="allowlist", allow=("group-openid-1",)),
        c2c=ScopePolicy(mode="open", deny=("blocked-user-openid",)),
    )
)
```

关键参数：

- `c2c`、`group`、`guild`：接受 `ScopePolicy` 实例或同结构字典，省略时默认 `ScopePolicy(mode="open")`。频道私聊（`dm`）沿用 `c2c` 策略，群聊（`group`）与频道（`channel`）按 `reply_target.target_id` 匹配。
- `ScopePolicy.mode`：支持 `"open"`、`"allowlist"` 与 `"disabled"` 3 种模式。
- `ScopePolicy.allow` 与 `ScopePolicy.deny`：每项均支持精确字符串（`"*"` 匹配全部）、`re.Pattern` 正则表达式，或同步/异步判定函数 `matcher(context) -> bool`。`deny` 优先级高于 `mode` 与 `allow`。
- `on_block=None`：拦截请求时调用的同步或异步回调 `on_block(context, reason)`，随后以 `"access:<reason>"` 停止管线。

## 频率限制与并发保护

这一组中间件用于防止单用户高频发送消息与同一会话内的并发处理冲突。

### 滑动窗口频率限制 `rate_limiter`

基于滑动窗口提供发送者、会话与全局 3 级频率限制：

```python
from botpy.middleware import RateLimitTier, rate_limiter

client.use(
    rate_limiter(
        per_sender=RateLimitTier(max_requests=5, window_seconds=60),
    )
)
```

关键参数：

- `per_sender`、`per_group`、`global_limit`：均接受 `RateLimitTier(max_requests, window_seconds)`。检查顺序为全局 → 会话 → 发送者。群聊与频道的 `per_group` 按 `target_id` 计数，单聊与频道私聊按 `author_id` 计数。
- `on_limit=None`：超出频率上限时调用的同步或异步回调 `on_limit(context, tier_name)`，随后以 `"rate-limit:<tier_name>"` 停止管线。
- `max_keys=DEFAULT_RATE_LIMIT_MAX_KEYS`：每个层级最多跟踪的独立键数量，默认为 `10_000`，同时按最近放行时间均摊淘汰已过期的键。

### 会话并发保护 `concurrency_guard`

按 `ReplyTarget`（`scope:target_id`）串行化同一会话内的消息处理：

```python
from botpy.middleware import concurrency_guard

client.use(concurrency_guard(strategy="queue", max_queue=3))
```

关键参数：

- `strategy="queue"`：支持 4 种并发策略：
  - `"queue"`：后续消息排队依次执行，等待队列达到 `max_queue` 时丢弃新消息。
  - `"drop"`：当前会话繁忙时直接丢弃新消息。
  - `"abort"`：新消息到达时调用正在执行上下文的 `abort()` 并取消排队消息，待当前任务释放后执行新消息。
  - `"merge"`：缓冲等待期间到达的多条消息，在当前任务完成后通过 `on_merge` 合并为一条继续执行（默认按换行拼接文本并合并附件）。
- `max_queue=3`：等待队列或合并缓冲的最大长度。
- `max_processing_seconds=0`：单条消息最长处理时间（秒）。为 `0` 时不限制时长，大于 `0` 且超时时触发 `context.abort("concurrency:processing-timeout")`。
- `on_drop=None`：消息被丢弃时调用的同步或异步回调 `on_drop(context)`。
- `on_merge=None`：仅在 `strategy="merge"` 下生效，自定义将 `list[MiddlewareContext]` 合并为单个上下文的函数。
- `urgent_predicate=None`：仅在 `strategy="merge"` 下生效，返回 `True` 的紧急消息会清空缓冲并直接并行执行。

## 输入状态提示

`typing_indicator` 在处理单聊（`c2c`）消息期间自动发送“正在输入”提示并按周期续期，适合耗时较长的回复任务：

```python
from botpy.middleware import typing_indicator

client.use(typing_indicator())
```

关键参数：

- `duration_seconds=60`：单次输入状态的有效时长（秒），必须大于 `0`。
- `keepalive=True`：下游处理未完成时是否自动续期。
- `keepalive_interval_seconds=50`：续期间隔（秒），必须大于 `0`。下游结束时会自动取消并等待回收后台任务。
- `predicate=None`：同步或异步过滤函数，返回 `False` 时跳过发送输入状态。
- `await_typing=False`：为 `True` 时等待首次输入状态发送完成后再进入下游，默认为后台发送。

## 会话历史与上下文封装

这一组中间件面向对话式与大模型应用，用于自动维护近期消息历史、引用解析与提示词封装。

### 群聊历史缓冲 `history_buffer`

记录群聊最近消息，并将当前消息之前的 `list[HistoryEntry]` 写入 `context.history` 与 `context.state["history"]`：

```python
from botpy.middleware import history_buffer

client.use(history_buffer(limit=20))
```

关键参数：

- `limit=50`：每个会话最多保留的历史条数，必须大于 `0`。
- `store=None`：历史存储实现，默认使用 `MemoryHistoryStore(max_groups=DEFAULT_MAX_HISTORY_GROUPS)`。该默认实现最多保留 `10_000` 个活跃会话并按最近最少使用（LRU）顺序淘汰，持久化场景可替换为 `KVHistoryStore`。
- `record_on_skip=True`：为 `True` 时在调用 `next_call()` 之前写入当前消息（即使下游停止管线也会保留记录），为 `False` 时仅在下游正常放行后写入。
- `group_key=None`：自定义会话分组键函数 `group_key(context) -> Optional[str]`，默认仅对 `group` 场景按 `target_id` 分组。

### 引用消息解析 `quote_ref`

索引 `msg_idx` 对应的消息内容，并在收到包含 `ref_msg_idx` 的消息时解析被引用内容，将 `ResolvedQuote` 写入 `context.quote` 与 `context.state["quote"]`：

```python
from botpy.middleware import quote_ref

client.use(quote_ref())
```

关键参数：

- `store=None`：引用索引存储，默认使用 `MemoryRefIndexStore(max_size=max_size)`，持久化场景可替换为 `KVRefIndexStore`。
- `max_size=500`：默认内存索引的最大容量。
- `content_limit=200`：写入索引时保留的文本最大字符数。
- `enrich_entry=None`：写入索引前对 `RefEntry` 执行补充处理的同步或异步回调。
- `prefer_msg_elements=True`：消息包含 `msg_elements` 时优先从中解析引用内容，否则回退读取索引存储。

### 结构化上下文封装 `envelope_formatter`

将发送者、引用内容、近期历史与当前消息按 `<from>`、`<reply_to>`、`<history>`、`<message>` 标签组装为文本，写入 `context.envelope` 与 `context.state["envelope"]`：

```python
from botpy.middleware import envelope_formatter

client.use(envelope_formatter(history_limit=5))
```

关键参数：

- `history_limit=5`：附带的最近历史消息条数，设为 `0` 时省略历史段落。
- `include_quote=True`：是否包含 `context.quote` 解析结果。
- `include_sender=True`：是否包含发送者与作用域信息。
- `formatter=None`：自定义同步或异步格式化函数 `formatter(context) -> Any`，返回值会转换为字符串。

## 异常捕获

`error_handler` 通常注册在管线最外层，用于捕获下游中间件与消息回调抛出的异常并记录日志：

```python
from botpy.middleware import error_handler

client.use(error_handler())
```

关键参数：

- `handler=None`：可选同步或异步回调 `handler(exc, context)`，用于发送友好提示或触发告警。
- `rethrow=False`：为 `True` 时在记录日志并执行 `handler` 后继续向上抛出异常。
- `predicate=None`：可选过滤函数 `predicate(exc) -> bool`，仅处理返回 `True` 的异常，其余异常直接向上抛出。

## 仅从 `botpy.middleware` 导出的符号

以下 4 个符号仅从 `botpy.middleware` 导出，顶层 `botpy` 命名空间不包含它们：

| 符号 | 说明 |
| --- | --- |
| `ClientProtocol` | 中间件访问客户端公开属性 `app_id` 的协议类型 |
| `resolve_client_app_id` | 从客户端提取机器人 `app_id` 的辅助函数 |
| `DEFAULT_RATE_LIMIT_MAX_KEYS` | `rate_limiter` 单层级默认最大键数常量（`10_000`） |
| `DEFAULT_MAX_HISTORY_GROUPS` | `MemoryHistoryStore` 默认最大会话数常量（`10_000`） |

## 下一步

- [斜杠命令路由](commands.md)：在管线中挂载前缀命令路由器。
- [存储适配器](../storage/adapters.md)：为 `history_buffer` 与 `quote_ref` 接入持久化存储。
- [异常体系与重试策略](../production/error-handling.md)：了解发送异常分类与捕获方式。
