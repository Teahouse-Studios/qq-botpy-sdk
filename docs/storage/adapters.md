# 存储适配器

本文说明如何通过 `botpy.storage` 与 `botpy.middleware` 的存储适配器，将键值存储接入 Gateway 会话恢复、会话历史与引用消息索引。

## 共享同一个键值存储

`KVSessionStore`、`KVHistoryStore` 与 `KVRefIndexStore` 使用不同的默认键前缀隔离数据，因此可以将同一个 `KVStore` 实例同时接入客户端与中间件。

以下示例使用单个 `JsonFileKVStore` 同时持久化 Gateway 会话、群聊历史与引用消息索引：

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

- 3 个适配器的默认键前缀分别为 `"botpy:session:"`、`"botpy:history:"` 与 `"botpy:ref:"`，内部均会对业务键执行 URL 安全 Base64 编码，避免特殊字符引发键冲突。
- 当 `Client` 关闭时会自动调用 `session_store.close()`，`KVSessionStore.close()` 会进一步触发底层 `store.flush()`。若未挂载 `KVSessionStore`，请在程序退出前手动调用 `await kv.close()`。

## Gateway 会话适配器 `KVSessionStore`

`KVSessionStore` 实现 `botpy.protocol.SessionStore` 协议，供 `Client(session_store=...)` 在重启后恢复 WebSocket 会话。

构造方法签名如下：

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

- 实现 `load(app_id, shard_id)`、`save(app_id, state)`、`clear(app_id, shard_id)` 与 `close()` 4 个异步方法。
- 读取会话时会通过 `validate_session_state(..., expected_shard_id=shard_id)` 校验数据结构，遇到损坏或分片不匹配的记录会自动清理并返回 `None`。
- 保存会话时会跳过缺少 `session_id` 或 `sequence` 的未就绪状态。
- 仅需要持久化 Gateway 会话而无需通用键值存储时，也可以直接使用 `botpy.protocol` 提供的专用 `MemorySessionStore` 或 `JsonFileSessionStore`（别名 `FileSessionStore`），参见 [WebSocket 网关与重连](../production/gateway.md)。

## 会话历史存储 `KVHistoryStore` 与 `MemoryHistoryStore`

`history_buffer` 中间件依赖 `HistoryStore` 协议读写 `HistoryEntry` 列表。`HistoryEntry` 定义于 `botpy.storage`，同时从 `botpy.middleware` 与顶层 `botpy` 导出。

`HistoryEntry` 包含以下 5 个只读字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `sender_id` | `str` | 发送者 ID |
| `content` | `str` | 消息文本内容 |
| `timestamp` | `int` | 毫秒级时间戳 |
| `message_id` | `str` | 消息唯一 ID，用于去重 |
| `sender_name` | `str \| None` | 发送者昵称，默认为 `None` |

以下说明 2 种内置实现的特点与适用场景：

- `MemoryHistoryStore(*, max_groups=DEFAULT_MAX_HISTORY_GROUPS)`：进程内内存历史存储，是 `history_buffer()` 的默认后端，从 `botpy.middleware` 或顶层 `botpy` 导出。支持 `append(group_key, entry, limit)`、`list(group_key, limit)`、`clear(group_key)` 与 `len()`，并按 `message_id` 执行 O(1) 去重。活跃会话超过 `max_groups`（默认 `10_000`，常量仅从 `botpy.middleware` 导出）时按最近最少使用（LRU）顺序淘汰。
- `KVHistoryStore(store, *, prefix="botpy:history:", ttl=None)`：从 `botpy.storage` 或顶层 `botpy` 导出，将历史记录持久化到任意 `KVStore`。按会话键维护细粒度 `asyncio.Lock` 保护并发读写与 `clear()`，同样支持按 `message_id` 去重并仅保留最新的 `limit` 条记录。

## 引用消息索引 `KVRefIndexStore` 与 `MemoryRefIndexStore`

`quote_ref` 中间件依赖 `RefIndexStore` 协议按 `msg_idx` 读写 `RefEntry`。`RefEntry` 定义于 `botpy.storage`，同时从 `botpy.middleware` 与顶层 `botpy` 导出。

`RefEntry` 包含以下字段：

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

以下说明 2 种内置实现的特点：

- `MemoryRefIndexStore(max_size=500)`：进程内内存引用索引，是 `quote_ref()` 的默认后端，从 `botpy.middleware` 或顶层 `botpy` 导出。提供 `get(key)`、`set(key, entry)` 与 `len()`，超出 `max_size` 时按 LRU 顺序淘汰。
- `KVRefIndexStore(store, *, prefix="botpy:ref:", ttl=7 * 24 * 60 * 60)`：从 `botpy.storage` 或顶层 `botpy` 导出，将引用索引持久化到任意 `KVStore`。默认生存时间（TTL）为 7 天（`604800` 秒），自动序列化与还原 `attachments`，并提供 `get(key)`、`set(key, entry)` 与 `delete(key)` 3 个异步方法。

## 下一步

- [键值存储](kv-store.md)：了解 `MemoryKVStore`、`JsonFileKVStore` 与自定义 `KVStore` 实现方式。
- [内置中间件](../middleware/builtin.md)：查看 `history_buffer`、`quote_ref` 与 `envelope_formatter` 的详细参数。
- [WebSocket 网关与重连](../production/gateway.md)：配置 Gateway 会话持久化与重连策略。
