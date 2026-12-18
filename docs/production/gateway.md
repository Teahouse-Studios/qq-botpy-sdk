# WebSocket 网关与重连

本文介绍 `qq-botpy-sdk` 的 WebSocket Gateway 默认连接机制、会话持久化、分片级就绪检查与自定义重连策略。

## 默认连接机制

`Client` 默认使用 WebSocket 模式（`transport="websocket"`），无需额外配置即可自动维护长连接并在连接断开后自动恢复。

最小可运行示例：

```python
import os

import botpy


class MyClient(botpy.Client):
    async def on_ready(self):
        print(f"机器人 {self.robot.name} 已连接")

    async def on_message_context(self, context):
        await self.send_text(context.message.reply_target, f"收到：{context.message.content}")


client = MyClient(intents=botpy.Intents(public_messages=True))
client.run(
    appid=os.environ["QQBOT_APP_ID"],
    secret=os.environ["QQBOT_APP_SECRET"],
)
```

WebSocket 模式下，客户端按以下流程运行：

1. 登录成功后请求 `GET /gateway/bot`，获取接入地址、建议分片数与启动并发限制。
2. 按 `max_concurrency` 分批建立分片连接，默认批次间隔为 `5.0` 秒。
3. 收到 Opcode `10`（Hello）后，根据服务端返回的 `heartbeat_interval` 周期性发送携带最新序列号的心跳帧（Opcode `1`）。
4. 校验服务端返回的 Opcode `11`（Heartbeat ACK）。若超过 `1` 个心跳周期未收到确认，客户端会主动关闭当前连接并进入重连流程。
5. 若存在有效的会话记录（`session_id` 与 `sequence`），优先发送 Opcode `6`（Resume）从断点补发事件。否则发送 Opcode `2`（Identify）建立新会话。

说明：

- 默认退避序列为 `1`、`2`、`5`、`10`、`30`、`60` 秒，最大重连次数为 `100` 次。
- 若需要调整分片批次启动间隔，可通过 `SessionConfig(session_interval=...)` 配置。

## 会话持久化与重启恢复

默认情况下，会话记录保存在进程内存中。传入 `session_store` 后，进程重启时可以复用既有会话直接执行 Resume。

以下示例将分片会话写入本机目录：

```python
import botpy
from botpy.protocol import JsonFileSessionStore

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    session_store=JsonFileSessionStore("./.botpy-sessions", ttl=300),
)
```

说明：

- `JsonFileSessionStore` 按机器人 AppID 与分片编号保存独立 JSON 文件，默认 `ttl=300` 秒、`save_throttle=1` 秒。
- 文件写入通过后台工作线程异步节流执行，避免阻塞事件循环。
- `FileSessionStore` 为 `JsonFileSessionStore` 的兼容别名，测试场景也可使用进程内 `MemorySessionStore(ttl=300)`。
- 读取持久化数据时，`JsonFileSessionStore` 会先检查记录是否超出 `ttl`，再调用 `botpy.protocol.session.validate_session_state()` 校验 `session_id`、`sequence`、`shard_id`、`shard_count` 与 `app_id`。
- 建立分片会话时，若加载到的 `shard_count` 与当前分片总数不一致，客户端会自动清理旧记录并重新执行 Identify。
- 多进程部署需要共享会话存储，请改用 `KVSessionStore`，参见[存储适配器](../storage/adapters.md)。

若你实现自定义 `SessionStore`，可以直接复用 `validate_session_state()` 校验反序列化所得字典：

```python
from botpy.protocol.session import validate_session_state

state = validate_session_state(
    payload,
    expected_shard_id=0,
    expected_app_id="102000000",
)
```

说明：

- 校验通过时返回 `SessionState` 实例，字段缺失、类型错误或分片编号不匹配时返回 `None`。

## 分片级就绪检查与发送等待

WebSocket 模式下，当网关处于初始连接或重连恢复过程中，消息发送请求会先按 `gateway_ready_policy` 检查分片就绪状态再发出。

以下示例配置分片级检查策略与等待上限：

```python
client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    gateway_ready_policy="shard",
    gateway_send_timeout=30.0,
)
```

`gateway_ready_policy` 支持 3 种检查粒度：

| 取值 | 判定方式 | 适用场景 |
| --- | --- | --- |
| `"shard"`（默认） | 按目标所属分片判定，目标分片未知时回退至任一就绪分片 | 多分片部署，确保健康分片不受重连分片阻塞 |
| `"any"` | 存在至少 `1` 个就绪分片即允许发送 | 仅需网关整体在线的轻量场景 |
| `"all"` | 等待全部已注册分片均进入就绪状态 | 强一致性或多目标协同发送场景 |

说明：

- `gateway_send_timeout` 默认为 `30.0` 秒。设为 `None` 表示持续等待直至就绪或客户端关闭，设为 `0` 表示未就绪时立即失败。
- 首次尝试发送前等待超时会抛出 `TransportError`，其 `attempts` 属性为 `0`，表明 HTTP 请求尚未发出。
- 若在网络重试前等待恢复超时，`TransportError.attempts` 会保留已实际发起请求的次数。

## 自定义重连策略与关闭代码

单条分片连接的重连行为由 `botpy.protocol.ReconnectPolicy` 控制，并存放在会话对象 `Session.reconnect_policy` 中。

若需要自定义退避序列、最大重连次数或短时断开阈值，可以在 `GatewayTransport` 的 `websocket_factory` 中为每个分片会话绑定策略：

```python
from botpy.protocol import GatewayTransport, GatewayWebSocket, ReconnectPolicy


def build_websocket(session, connection):
    if session.reconnect_policy is None:
        session.reconnect_policy = ReconnectPolicy(
            delays=(1.0, 2.0, 5.0, 15.0, 30.0),
            max_attempts=50,
            quick_disconnect_threshold=5.0,
            max_quick_disconnects=3,
        )
    return GatewayWebSocket(session, connection)
```

说明：

- `delays` 为非空秒数序列，默认为 `(1.0, 2.0, 5.0, 10.0, 30.0, 60.0)`，超出序列长度后沿用末项值。
- `max_attempts` 为跨连接最大重连次数，默认为 `100`。
- `quick_disconnect_threshold`（默认 `5.0` 秒）与 `max_quick_disconnects`（默认 `3` 次）用于识别短时间连续断开。达到阈值后会等待 `60.0` 秒再重连。

`ReconnectPolicy.handle_close()` 按 WebSocket 关闭代码确定后续动作：

| 关闭代码 | 判定原因 | 动作 |
| --- | --- | --- |
| `4914`、`4915` | 事件订阅权限不足或包含未授权事件订阅 | 致命错误，停止重连 |
| `4004` | 访问令牌无效 | 清除已拒绝的访问令牌并刷新后重连 |
| `4008` | 触发网关频率限制 | 等待 `60.0` 秒后重连 |
| `4006`、`4007`、`4009`、`9001`、`9005` | 会话无效、序列号越界或会话超时 | 清理持久化会话后重连 |
| `4900`–`4913` | 网关内部错误 | 清理持久化会话后重连 |
| `1000` | 正常关闭 | 停止重连 |
| 其他代码 | 临时网络或服务中断 | 按退避序列重连，短时连续断开达到上限时等待 `60.0` 秒 |

说明：

- 收到 Opcode `7`（Reconnect）时，客户端会主动断开当前连接并尝试 Resume。
- 收到 Opcode `9`（Invalid Session）时，若事件数据 `d` 为 `True` 则尝试 Resume，否则清理会话并重新执行 Identify。

## 直接使用 `GatewayTransport` 与自定义传输

需要将网关集成至独立调度器，或替换分片连接池与 WebSocket 工厂时，可以直接构造 `botpy.protocol.GatewayTransport` 并传入 `Client(transport=...)`。

以下示例通过 `GatewayTransport` 配置自定义重连策略：

```python
import os

import botpy
from botpy.protocol import GatewayTransport, GatewayWebSocket, ReconnectPolicy


def make_websocket(session, connection):
    if session.reconnect_policy is None:
        session.reconnect_policy = ReconnectPolicy(delays=(2.0, 5.0, 15.0), max_attempts=20)
    return GatewayWebSocket(session, connection)


intents = botpy.Intents(public_messages=True)
token = botpy.Token(
    app_id=os.environ["QQBOT_APP_ID"],
    secret=os.environ["QQBOT_APP_SECRET"],
)

transport = GatewayTransport(
    token,
    intents=intents.value,
    ws_url_provider=lambda: client.api.get_ws_url(),
    websocket_factory=make_websocket,
)
client = botpy.Client(intents=intents, transport=transport)
```

说明：

- `GatewayTransport` 实现 `EventTransport` 协议，需要提供实现 `TokenProtocol` 的令牌对象（例如 `botpy.Token`），以及 `ws_url_provider` 或预获取的 `ws_ap` 字典之一。
- 底层分片连接池为 `GatewayShardPool`，提供 `is_ready`、`has_ready_shard`、`is_shard_ready()`、`is_target_ready()` 与 `wait_until_target_ready()` 等状态查询方法。
- 分片会话模型 `Session` 与分片配置 `ShardConfig` 定义于 `botpy.types.session`，采用强类型数据类并保留字典下标访问兼容。
- 若需要接入其他事件源，可实现 `botpy.protocol.EventTransport` 协议的 `start(handler)` 与 `close()` 2 个异步方法，将 `RawEvent` 投递至客户端。

## 下一步

- [Webhook 部署](webhook.md)
- [存储适配器](../storage/adapters.md)
- [异常处理与重试策略](error-handling.md)
