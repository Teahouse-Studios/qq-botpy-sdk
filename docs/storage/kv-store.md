# 键值存储

本文介绍 `botpy.storage` 提供的异步键值存储实现，包括进程内内存存储、JSON 文件持久化与自定义 `KVStore` 协议。

## 内存存储 `MemoryKVStore`

`MemoryKVStore` 将数据保存在当前进程内存中，支持按生存时间（TTL）过期和容量上限淘汰，适合本机开发、单元测试与临时状态缓存。

以下示例演示基本的异步读写、过期时间设置与键查询：

```python
import asyncio
from botpy.storage import MemoryKVStore


async def main() -> None:
    store = MemoryKVStore()
    await store.set("user:1001", {"step": "confirm"}, ttl=300)

    if await store.has("user:1001"):
        state = await store.get("user:1001")
        print(state)

    print(await store.keys(prefix="user:"))
    await store.delete("user:1001")
    await store.close()


asyncio.run(main())
```

说明：

- 构造签名：`MemoryKVStore(*, max_size=DEFAULT_KV_MAX_SIZE, clock=time.monotonic)`。
- `set(key, value, ttl=None)` 中，`ttl` 大于 `0` 时按秒设置过期时间，传入 `None` 或小于等于 `0` 的数值时永不过期。
- `keys(prefix=None)` 与 `clear(prefix=None)` 支持按前缀筛选或清理键，`size()` 返回清理过期项后的当前条目数量。
- 默认 `max_size` 为 `DEFAULT_KV_MAX_SIZE`（`10_000`）。条目数超出上限时，先清理已过期键，再按最近最少使用（LRU）顺序淘汰最旧键。传入 `max_size=None` 可停用容量限制。

## JSON 文件存储 `JsonFileKVStore`

单进程部署需要跨重启保留数据时，可使用 `JsonFileKVStore`（兼容别名 `FileKVStore`）。它将数据以紧凑 JSON 持久化到指定目录中，并在后台通过节流原子替换写入磁盘。

以下示例演示如何创建文件存储并在退出前刷新待写入数据：

```python
import asyncio
from botpy.storage import JsonFileKVStore


async def main() -> None:
    store = JsonFileKVStore("./.botpy-data", file_name="state.json")
    try:
        await store.set("bot:welcome_count", 1)
        print(await store.get("bot:welcome_count"))
    finally:
        await store.close()


asyncio.run(main())
```

说明：

- 构造签名：`JsonFileKVStore(directory, *, file_name="kv-store.json", save_throttle=1, max_size=DEFAULT_KV_MAX_SIZE, clock=time.time, logger=None)`。
- `file_name` 必须为不包含路径分隔符的相对文件名，实际写入路径为 `Path(directory) / file_name`。
- 首次读写时在工作线程中按需加载已有文件，并在修改后按 `save_throttle` 秒节流写入。将 `save_throttle` 设为 `0` 时每次变更都会立即写入磁盘。
- 写入过程通过临时文件与原子替换完成，并将目标文件权限收紧为 `0o600`。进程退出前请调用 `await store.close()` 或 `await store.flush()`，确保节流窗口内的待保存变更写入磁盘。
- `max_size` 默认为 `10_000`（`DEFAULT_KV_MAX_SIZE`），淘汰策略与 `MemoryKVStore` 相同，同样支持传入 `max_size=None` 取消上限。
- `JsonFileKVStore` 面向单进程场景。多进程或集群部署时，请基于外部数据库实现自定义 `KVStore`。

## 自定义 `KVStore` 协议

`KVStore` 是带有 `@runtime_checkable` 标记的 `Protocol`。接入 Redis 或关系型数据库时，仅需实现以下 6 个异步方法即可配合全部存储适配器使用：

```python
from typing import Any, Optional
from botpy.storage import KVStore


class RedisKVStore:
    def __init__(self, redis_client: Any) -> None:
        self._redis = redis_client

    async def get(self, key: str) -> Any: ...

    async def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None: ...

    async def delete(self, key: str) -> bool: ...

    async def has(self, key: str) -> bool: ...

    async def keys(self, prefix: Optional[str] = None) -> list[str]: ...

    async def clear(self, prefix: Optional[str] = None) -> None: ...
```

说明：

- 除上述 6 个必选方法外，适配器在关闭时还会检测可选的 `flush()` 方法（例如 `KVSessionStore.close()` 会在存在 `flush()` 时自动调用）。
- `KVHistoryStore`、`KVRefIndexStore` 与 `KVSessionStore` 写入的 `value` 均为纯 JSON 兼容数据结构（字典、列表、字符串、数值与布尔值），自定义实现可直接采用 JSON 序列化存储。

## 下一步

- [存储适配器](adapters.md)：将 `KVStore` 接入 Gateway 会话恢复、群聊历史与引用索引。
- [内置中间件](../middleware/builtin.md)：了解 `history_buffer` 与 `quote_ref` 的中间件参数。
- [WebSocket 网关与重连](../production/gateway.md)：查看 Gateway 会话恢复与独立会话存储。
