# 存储适配器

本文说明如何使用内置存储适配器，将 `KVStore` 接入 WebSocket 网关会话与消息上下文中间件。

## 适配器速查

3 个内置适配器通过独立默认键前缀隔离数据，支持共用同一个底层 `KVStore` 实例：

| 适配器 | 接入目标 | 默认键前缀 | 默认生存时间（TTL） | 默认内存实现 |
| --- | --- | --- | --- | --- |
| `KVSessionStore` | `Client(session_store=...)` | `"botpy:session:"` | `300` 秒 | `MemorySessionStore` <DocHint label="专用后端" kind="tip" text="仅需要持久化网关会话时，也可直接使用 `botpy.protocol` 的 `MemorySessionStore` 或 `JsonFileSessionStore`（别名 `FileSessionStore`），参见 [WebSocket 网关](../production/gateway.md)。" /> |
| `KVHistoryStore` | `history_buffer(store=...)` | `"botpy:history:"` | `None`（不过期） | `MemoryHistoryStore` <DocHint label="默认容量" kind="detail" text="默认 `max_groups=DEFAULT_MAX_HISTORY_GROUPS`（`10_000`，常量仅从 `botpy.middleware` 导出），超出时按最近最少使用（LRU）顺序淘汰。\n提供 `append(group_key, entry, limit)`、`list(group_key, limit)`、`clear(group_key)` 与 `len()`。" /> |
| `KVRefIndexStore` | `quote_ref(store=...)` | `"botpy:ref:"` | `604800` 秒（7 天） | `MemoryRefIndexStore` <DocHint label="默认容量" kind="detail" text="默认 `max_size=500`，超出容量时按 LRU 顺序淘汰，提供 `get(key)`、`set(key, entry)` 与 `len()`。" /> |

## 共享实例

以下示例使用单个 `JsonFileKVStore` 同时持久化 WebSocket 网关会话、群聊历史与引用消息索引：

```python
import botpy
from botpy.middleware import history_buffer, quote_ref
from botpy.storage import (
    JsonFileKVStore,
    KVHistoryStore,
    KVRefIndexStore,
    KVSessionStore,
)


class MyClient(botpy.Client):
    async def on_message_context(self, context):
        history_count = len(context.history or [])
        quote_text = context.quote.text if context.quote else "无"
        await self.send_text(
            context.reply_target,
            f"近期历史 {history_count} 条，引用内容：{quote_text}",
        )


kv = JsonFileKVStore("./.botpy-data", file_name="state.json")

client = MyClient(
    intents=botpy.Intents(public_messages=True),
    session_store=KVSessionStore(kv, ttl=300),
)
client.use(
    history_buffer(store=KVHistoryStore(kv, ttl=3600)),
    quote_ref(store=KVRefIndexStore(kv)),
)
```

说明：

- 适配器内部对业务键执行 URL 安全 Base64 编码，避免特殊字符引发键冲突。
- `Client` 关闭时会自动调用 `session_store.close()` 并触发底层 `store.flush()`。 <DocHint label="手动关闭" kind="tip" text="若未挂载 `KVSessionStore`，请在程序退出前手动调用 `await kv.close()`。" />

## 网关会话

`KVSessionStore` 实现 `botpy.protocol.SessionStore` 协议，供 `Client(session_store=...)` 在重启后恢复 WebSocket 会话。

以下为构造方法签名：

```python
class KVSessionStore:
    def __init__(
        self,
        store: KVStore,
        *,
        prefix: str = "botpy:session:",
        ttl: float = 300,
    ) -> None: ...
```

说明：

- 提供 `load(app_id, shard_id)`、`save(app_id, state)`、`clear(app_id, shard_id)`、`close()` 4 个异步方法。 <DocHint label="状态校验" kind="rule" text="读取时通过 `validate_session_state(..., expected_shard_id=shard_id)` 校验数据结构，遇到损坏或分片不匹配的记录时自动清理并返回 `None`。\n保存时会跳过缺少 `session_id` 或 `sequence` 的未就绪状态。" />

## 会话历史

`history_buffer` 依赖 `HistoryStore` 协议读写 `HistoryEntry` 列表。持久化使用 `KVHistoryStore(store, *, prefix="botpy:history:", ttl=None)`，内存默认使用 `MemoryHistoryStore(*, max_groups=DEFAULT_MAX_HISTORY_GROUPS)`。 <DocHint label="实现细节" kind="detail" text="`HistoryEntry` 可从 `botpy.storage`、`botpy.middleware` 与 `botpy` 导入，`KVHistoryStore` 从 `botpy.storage` 或 `botpy` 导入，`MemoryHistoryStore` 从 `botpy.middleware` 或 `botpy` 导入。\n2 种实现均按 `message_id` 去重并仅保留最新 `limit` 条，`KVHistoryStore` 按会话键维护独立 `asyncio.Lock` 保护并发读写与 `clear()`。" />

`HistoryEntry` 字段如下：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `sender_id` | `str` | 发送者 ID |
| `content` | `str` | 消息文本内容 |
| `timestamp` | `int` | 毫秒级时间戳 |
| `message_id` | `str` | 消息唯一 ID，用于去重 |
| `sender_name` | `str \| None` | 发送者昵称，默认为 `None` |

## 引用索引

`quote_ref` 依赖 `RefIndexStore` 协议按 `msg_idx` 读写 `RefEntry`。持久化使用 `KVRefIndexStore(store, *, prefix="botpy:ref:", ttl=7 * 24 * 60 * 60)` 并自动序列化与还原 `attachments`，内存默认使用 `MemoryRefIndexStore(max_size=500)`。 <DocHint label="导出说明" kind="detail" text="`RefEntry` 可从 `botpy.storage`、`botpy.middleware` 与 `botpy` 导入，`KVRefIndexStore` 从 `botpy.storage` 或 `botpy` 导入，`MemoryRefIndexStore` 从 `botpy.middleware` 或 `botpy` 导入。\n`KVRefIndexStore` 提供 `get(key)`、`set(key, entry)` 与 `delete(key)` 3 个异步方法。" />

`RefEntry` 字段如下：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `message_id` | `str` | 原始消息 ID |
| `sender_id` | `str` | 发送者 ID |
| `content` | `str` | 截断保存的消息文本 |
| `timestamp` | `str \| None` | 原始时间戳字符串，默认为 `None` |
| `sender_name` | `str \| None` | 发送者昵称，默认为 `None` |
| `author_is_bot` | `bool \| None` | 发送者是否为机器人，默认为 `None` |
| `scope` | `str \| None` | 会话场景标识，默认为 `None` |
| `attachments` | `tuple[InboundAttachment, ...]` | 附件元组，默认为空元组 |
| `extra` | `Mapping[str, Any]` | 附加元数据字典，默认为空字典 |

## 下一步

- [键值存储](kv-store.md)：了解 `MemoryKVStore`、`JsonFileKVStore` 和自定义 `KVStore` 实现方式。
- [内置中间件](../middleware/builtin.md)：查看 `history_buffer`、`quote_ref`、`envelope_formatter` 的详细参数。
- [WebSocket 网关](../production/gateway.md)：配置网关会话持久化和重连策略。
