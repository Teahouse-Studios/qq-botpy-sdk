# 键值存储

本文介绍 `botpy.storage` 提供的异步键值存储实现，用于保存机器人运行期间的临时或持久化数据。

## 后端选型

根据部署方式选择合适的存储实现：

| 实现 | 持久化 | 适用场景 | 备注 |
| --- | --- | --- | --- |
| `MemoryKVStore` | 否 | 本机开发、单元测试、进程内临时状态 | 支持生存时间（TTL）与容量淘汰 |
| `JsonFileKVStore` | 单个 JSON 文件 | 单进程重启后保留状态 | 兼容别名 `FileKVStore` |
| 自定义 `KVStore` | 外部数据库 | 多进程或集群部署 | 实现 6 个异步方法即可接入适配器 |

## 内存存储

`MemoryKVStore` 将数据保存在当前进程内存中，支持按生存时间（TTL）过期与容量上限淘汰。

以下示例展示异步读写、过期时间设置与前缀查询：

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

- **TTL 与前缀操作**：`set(key, value, ttl=None)` 在 `ttl` 大于 `0` 时按秒过期，`keys(prefix=None)` 与 `clear(prefix=None)` 支持按前缀筛选或清理。 <DocHint label="过期边界" kind="rule" text="传入 `ttl=None` 或小于等于 `0` 的数值时永不过期。\n`size()` 返回清理过期项后的当前条目数量。" />
- **容量淘汰**：默认 `max_size` 为 `DEFAULT_KV_MAX_SIZE`（`10_000`），超出上限时先清理已过期键，再按最近最少使用（LRU）顺序淘汰最旧键。 <DocHint label="构造参数" kind="detail" text="完整签名为 `MemoryKVStore(*, max_size=DEFAULT_KV_MAX_SIZE, clock=time.monotonic)`。\n传入 `max_size=None` 可停用容量限制。" />

## 文件存储

单进程部署需要跨重启保留数据时，可使用 `JsonFileKVStore`（兼容别名 `FileKVStore`）将数据以紧凑 JSON 持久化至指定目录。

以下示例创建文件存储，并在退出前关闭以刷新待写入数据：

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

- **安全退出**：进程退出前必须调用 `await store.close()` 或 `await store.flush()`，确保节流间隔内的变更写入磁盘。 <DocHint label="原子写入" kind="detail" text="首次读写在工作线程按需加载，变更默认按 `save_throttle=1` 秒节流，设为 `0` 时每次变更立即写入磁盘。\n写入通过临时文件原子替换完成，并将目标文件权限设为 `0o600`。" />
- **路径与容量**：实际写入路径为 `Path(directory) / file_name`，容量上限与 LRU 淘汰策略与 `MemoryKVStore` 一致。 <DocHint label="构造参数" kind="detail" text="完整签名为 `JsonFileKVStore(directory, *, file_name='kv-store.json', save_throttle=1, max_size=DEFAULT_KV_MAX_SIZE, clock=time.time, logger=None)`。\n`file_name` 必须为不包含路径分隔符的相对文件名，传入 `max_size=None` 可停用容量限制。" /> <DocHint label="适用边界" kind="limit" text="仅适用于单进程场景。\n多进程或集群部署请基于外部数据库实现自定义 `KVStore`。" />

## 自定义协议

`KVStore` 是使用 `@runtime_checkable` 装饰的 `Protocol`。接入 Redis 或关系型数据库时，实现以下 6 个异步方法即可配合全部存储适配器使用。

示例：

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

- `KVHistoryStore`、`KVRefIndexStore` 与 `KVSessionStore` 写入的 `value` 均为 JSON 兼容数据结构（字典、列表、字符串、数值、布尔值），自定义实现可直接采用 JSON 序列化存储。 <DocHint label="可选刷新" kind="detail" text="适配器在关闭时还会检测可选的 `flush()` 方法，例如 `KVSessionStore.close()` 会在底层存在 `flush()` 时自动调用。" />

## 下一步

- [存储适配器](adapters.md)：将 `KVStore` 接入 WebSocket 网关会话、群聊历史和引用索引。
- [内置中间件](../middleware/builtin.md)：了解 `history_buffer` 和 `quote_ref` 的中间件参数。
- [WebSocket 网关](../production/gateway.md)：查看网关会话恢复和独立会话存储。
