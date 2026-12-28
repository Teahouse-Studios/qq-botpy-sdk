# 内置中间件

本文介绍 `botpy.middleware` 提供的内置中间件，按防护过滤、流量并发与会话上下文 3 类场景说明核心用法。

## 功能速查

内置中间件按推荐挂载顺序汇总如下：

| 顺序 | 中间件 | 核心作用 | 适用场景 |
| --- | --- | --- | --- |
| 1 | `error_handler` | 捕获下游异常并记录日志 | 最外层统一异常处理 |
| 2 | `message_filter` | 过滤机器人自身消息并按 ID 去重 | 所有入站消息 |
| 3 | `content_sanitizer` | 清理提及标签、表情标签与首尾空白 | 文本解析与命令路由前 |
| 4 | `mention_gate` | 判断群聊消息是否提及机器人 | 群聊防误触发 |
| 5 | `access_policy` | 按作用域执行允许或拒绝规则 | 单聊、群聊、频道访问控制 |
| 6 | `rate_limiter` | 按全局、会话、发送者 3 级滑动窗口限制频率 | 防止高频滥用 |
| 7 | `concurrency_guard` | 按会话串行化处理并发消息 | 避免同一会话并发冲突 |
| 8 | `typing_indicator` | 单聊耗时回复期间自动发送输入状态提示 | AI 对话等耗时任务 |
| 9 | `history_buffer` | 记录群聊近期历史至 `context.history` | 多轮对话上下文 |
| 10 | `quote_ref` | 索引并解析引用消息至 `context.quote` | 回复引用追踪 |
| 11 | `envelope_formatter` | 组装发送者、引用、历史与正文至 `context.envelope` | 大模型上下文封装 |

常用内置中间件与辅助类型均支持从顶层 `botpy` 或 `botpy.middleware` 导入。 <DocHint label="导出例外" kind="detail" text="以下 4 个符号仅从 `botpy.middleware` 导出，分别为 `ClientProtocol`（客户端 `app_id` 协议）、`resolve_client_app_id`（提取 `app_id`）、`DEFAULT_RATE_LIMIT_MAX_KEYS`（默认 `10_000`）与 `DEFAULT_MAX_HISTORY_GROUPS`（默认 `10_000`）。" />

## 推荐组合

以下示例按推荐顺序挂载异常捕获、消息过滤、文本清理与提及过滤中间件：

```python
import botpy
from botpy.middleware import (
    content_sanitizer,
    error_handler,
    mention_gate,
    message_filter,
)

client = botpy.Client(intents=botpy.Intents(public_messages=True))
client.use(
    error_handler(),
    message_filter(),
    content_sanitizer(),
    mention_gate(),
)
```

说明：

- `error_handler()` 注册在管线最外层，用于捕获所有下游中间件与回调的异常。
- 前置过滤中间件放在命令路由或业务回调之前，减少无效消息进入后续阶段。

## 防护过滤

以下示例为群聊启用允许列表，同时在单聊中拒绝指定用户：

```python
from botpy.middleware import ScopePolicy, access_policy

client.use(
    access_policy(
        group=ScopePolicy(mode="allowlist", allow=("group-openid-1",)),
        c2c=ScopePolicy(mode="open", deny=("blocked-user-openid",)),
    )
)
```

该分组包含 5 个核心防护中间件：

- **`error_handler(handler=None, rethrow=False, predicate=None)`**：捕获下游异常并记录日志，可传入同步或异步回调 `handler(exc, context)` 发送错误提示或告警。 <DocHint label="控制参数" kind="detail" text="设为 `rethrow=True` 时，在记录日志并执行 `handler` 后继续向上抛出异常。\n传入 `predicate(exc)` 时仅拦截返回 `True` 的异常，其余异常直接向上抛出。" />
- **`message_filter(skip_self_echo=True, deduplicate=True, window_seconds=5.0, max_size=1000)`**：过滤 `author_is_bot is True` 的自身消息，并在 `window_seconds` 秒内按 `message.id` 去重。 <DocHint label="参数边界" kind="detail" text="`window_seconds` 必须大于或等于 `0`，`max_size` 必须大于 `0`。\n自身回声与去重拦截的停止原因分别为 `'self-echo'` 与 `'deduplication'`。" />
- **`content_sanitizer(...)`**：清理机器人提及标签（`strip_bot_mention=True`）、QQ 表情标签与首尾空白，结果写入 `context.normalized_text` 并更新 `context.message.content`。 <DocHint label="提及清理" kind="detail" text="设为 `strip_all_mentions=True` 时移除全部 `<@!...>`、`<@member_openid>` 与 `<@all>` 标签。\n启用 `strip_bot_mention=True` 时除匹配 `bot_id`（省略时读取客户端 `app_id`）外，还会从 `mentions` 及 `metadata['mentions']` 提取 `is_you=True` 成员的 `member_openid` 与 `id` 清理提及标记，若该项 `scope == 'all'` 则同步移除 `<@all>`。" /> <DocHint label="文本处理" kind="detail" text="设为 `parse_face_tags=True` 时将表情标签转换为表情符号或文本描述，否则直接移除。\n此外可通过 `collapse_whitespace=True` 合并连续空白，或传入后置函数 `transform(content, context)` 进一步处理文本。" />
- **`mention_gate(...)`**：在群聊中要求提及机器人（`require_mention_in_group=True`），单聊（`c2c`）与频道私聊（`dm`）默认放行（`always_answer_c2c=True`），结果 `MentionDecision(was_mentioned, implicit, should_answer, reason)` 写入 `context.mention` 与 `context.state["mention"]`。 <DocHint label="判定细节" kind="detail" text="`is_implicit_mention` 支持同步或异步函数识别隐式触发，设为 `passthrough=True` 时仅记录判定结果并继续放行，适合搭配 `history_buffer`。\n设为 `ignore_other_mentions=True` 且消息仅提及他人时 `reason` 为 `'other_mention'`，其余未提及为 `'no_mention'`，放行为 `'passthrough'`。" /> <DocHint label="动态覆盖" kind="rule" text="判定跳过时触发同步或异步回调 `on_skip(context, decision)`。\n可通过 `resolve_config`（`require_mention_in_group`、`ignore_other_mentions`）或 `context.state['policy']['group']`（`require_mention`、`ignore_other_mentions`）动态覆盖。" />
- **`access_policy(c2c=..., group=..., guild=..., on_block=None)`**：按作用域接受 `ScopePolicy` 或同结构字典（默认 `mode="open"`），`ScopePolicy.mode` 支持 `"open"`、`"allowlist"`（允许列表模式）与 `"disabled"` 3 种模式。 <DocHint label="匹配规则" kind="rule" text="频道私聊（`dm`）沿用 `c2c` 策略，群聊与频道按 `reply_target.target_id` 匹配。\n`allow` 与 `deny` 支持精确字符串（`'*'` 匹配全部）、`re.Pattern` 以及同步或异步函数 `matcher(context)`，`deny` 优先级高于 `mode` 与 `allow`。" /> <DocHint label="拦截回调" kind="detail" text="拦截时调用同步或异步回调 `on_block(context, reason)`，并以 `'access:'` 加原因标识停止管线。" />

## 流量并发

以下示例同时启用发送者级频率限制、会话串行保护与单聊输入状态提示：

```python
from botpy.middleware import (
    RateLimitTier,
    concurrency_guard,
    rate_limiter,
    typing_indicator,
)

client.use(
    rate_limiter(per_sender=RateLimitTier(max_requests=5, window_seconds=60)),
    concurrency_guard(strategy="queue", max_queue=3),
    typing_indicator(),
)
```

该分组包含 3 个流量与并发控制中间件：

- **`rate_limiter(per_sender=None, per_group=None, global_limit=None, ...)`**：基于滑动窗口按全局、会话、发送者顺序校验，每级接受 `RateLimitTier(max_requests, window_seconds)`。 <DocHint label="计数规则" kind="detail" text="群聊与频道的 `per_group` 按 `target_id` 计数，单聊与频道私聊按 `author_id` 计数。\n`max_keys` 默认为 `DEFAULT_RATE_LIMIT_MAX_KEYS`（`10_000`），按最近放行时间淘汰过期键。" /> <DocHint label="超限回调" kind="rule" text="超出上限时调用同步或异步回调 `on_limit(context, tier_name)`，并以 `'rate-limit:'` 加层级名称停止管线。" />
- **`concurrency_guard(strategy="queue", max_queue=3, max_processing_seconds=0, ...)`**：按 `ReplyTarget`（`scope:target_id`）串行化同一会话内的消息处理。 <DocHint label="超时回调" kind="detail" text="`max_processing_seconds` 默认为 `0`（不限制时长），大于 `0` 且超时时触发 `context.abort('concurrency:processing-timeout')`。\n消息被丢弃时触发同步或异步回调 `on_drop(context)`。" />
- **`typing_indicator(duration_seconds=60, keepalive=True, keepalive_interval_seconds=50, ...)`**：处理单聊（`c2c`）消息期间自动发送“正在输入”状态并定期续期，下游结束时自动取消后台任务。 <DocHint label="控制选项" kind="detail" text="`duration_seconds` 与 `keepalive_interval_seconds` 均必须大于 `0`，设为 `keepalive=False` 时停用自动续期。\n`predicate` 返回 `False` 时跳过发送，设为 `await_typing=True` 时等待首次发送完成后再进入下游（默认后台发送）。" />

`concurrency_guard` 支持 4 种并发策略：

| 策略 | 行为说明 |
| --- | --- |
| `"queue"`（默认） | 后续消息排队依次执行，等待队列达到 `max_queue` 时丢弃新消息 |
| `"drop"` | 当前会话繁忙时直接丢弃新消息 |
| `"abort"` | 新消息触发当前上下文 `abort()` 并取消排队消息，待当前任务释放后处理新消息 |
| `"merge"` | 缓冲等待期间到达的消息，当前任务完成后合并为 1 条继续执行 <DocHint label="合并定制" kind="detail" text="默认按换行拼接文本并合并附件。\n可通过 `on_merge` 自定义合并函数，`urgent_predicate` 返回 `True` 的紧急消息会清空缓冲并直接并行执行。" /> |

## 会话上下文

以下示例组合会话历史、引用消息解析与上下文封装中间件：

```python
from botpy.middleware import envelope_formatter, history_buffer, quote_ref

client.use(
    history_buffer(limit=20),
    quote_ref(),
    envelope_formatter(history_limit=5),
)
```

该分组包含 3 个上下文增强中间件：

- **`history_buffer(limit=50, store=None, record_on_skip=True, group_key=None)`**：记录群聊近期消息（`limit` 必须大于 `0`），将当前消息之前的 `list[HistoryEntry]` 写入 `context.history` 与 `context.state["history"]`。 <DocHint label="默认存储" kind="detail" text="默认使用 `MemoryHistoryStore(max_groups=DEFAULT_MAX_HISTORY_GROUPS)`，最多保留 `10_000` 个活跃会话并按最近最少使用（LRU）顺序淘汰。\n持久化可替换为 `KVHistoryStore`，参见[存储适配器](../storage/adapters.md)。" /> <DocHint label="写入时机" kind="rule" text="默认为 `record_on_skip=True`，在调用 `next_call()` 前写入当前消息，设为 `False` 时仅在下游正常放行后写入。\n可通过 `group_key(context)` 自定义分组键，默认仅对 `group` 场景按 `target_id` 分组。" />
- **`quote_ref(store=None, max_size=500, content_limit=200, enrich_entry=None, prefer_msg_elements=True)`**：索引 `msg_idx` 对应的消息内容，收到包含 `ref_msg_idx` 的消息时解析被引用内容，将 `ResolvedQuote` 写入 `context.quote` 与 `context.state["quote"]`。 <DocHint label="索引细节" kind="detail" text="默认为 `prefer_msg_elements=True`，优先从 `msg_elements` 解析，否则回退读取索引存储。\n默认使用 `MemoryRefIndexStore(max_size=500)`（文本上限 200 个字符），支持通过 `enrich_entry` 补充 `RefEntry`，持久化可替换为 `KVRefIndexStore`。" />
- **`envelope_formatter(history_limit=5, include_quote=True, include_sender=True, formatter=None)`**：将发送者、引用内容、近期历史与当前消息按 `<from>`、`<reply_to>`、`<history>`、`<message>` 标签组装为文本，写入 `context.envelope` 与 `context.state["envelope"]`。 <DocHint label="格式选项" kind="detail" text="设为 `history_limit=0` 时省略历史段落，可通过 `include_quote` 与 `include_sender` 控制是否包含引用与发送者信息。\n支持传入同步或异步 `formatter(context)` 自定义输出，返回值会转换为字符串。" />

## 下一步

- [斜杠命令路由](commands.md)：在管线中挂载前缀命令路由器。
- [存储适配器](../storage/adapters.md)：为 `history_buffer` 和 `quote_ref` 接入持久化存储。
- [错误处理](../production/error-handling.md)：了解发送异常分类和捕获方式。
