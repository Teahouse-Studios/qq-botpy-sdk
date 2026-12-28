# WebSocket 网关

`Client` 默认通过 WebSocket 长连接接入 QQ 开放平台，自动管理分片启动、心跳维持与断开重连。

## 默认连接

使用默认模式（`transport="websocket"`）时，客户端会在后台维护全部网关分片连接。

最小示例：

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

连接建立后，客户端按以下 3 步维护长连接：

- **分片接入**：登录成功后请求 `GET /gateway/bot`，获取接入地址、建议分片数与启动并发限制，并按 `max_concurrency` 分批建立分片连接。 <DocHint label="批次间隔" kind="detail" text="默认批次启动间隔为 `5.0` 秒，可通过 `SessionConfig(session_interval=...)` 调整。" />
- **心跳维持**：收到 Opcode `10`（Hello）后按 `heartbeat_interval` 周期发送心跳帧（Opcode `1`），并校验服务端返回的 Opcode `11`（Heartbeat ACK）。 <DocHint label="超时重连" kind="detail" text="超过 1 个心跳周期未收到确认时，客户端会主动关闭连接并按默认退避序列（`1`、`2`、`5`、`10`、`30`、`60` 秒，上限 100 次）重连。" />
- **会话恢复**：存在有效会话记录（`session_id` 与 `sequence`）时优先发送 Opcode `6`（Resume）补发事件，否则发送 Opcode `2`（Identify）建立新会话。

## 会话持久化

默认情况下，会话记录保存在进程内存中。传入 `session_store` 后，进程重启时可以复用既有会话发送 Resume。

以下示例将分片会话写入本机目录：

```python
import botpy
from botpy.protocol import JsonFileSessionStore

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    session_store=JsonFileSessionStore("./.botpy-sessions", ttl=300),
)
```

常用存储方式如下：

- **单机持久化**：`JsonFileSessionStore` 按机器人 AppID 与分片编号分别保存 JSON 文件，由后台线程异步节流写入，避免阻塞事件循环。 <DocHint label="默认参数" kind="detail" text="默认 `ttl=300` 秒、`save_throttle=1` 秒。\n`FileSessionStore` 为兼容别名，测试场景可使用进程内 `MemorySessionStore(ttl=300)`。" /> <DocHint label="会话校验" kind="rule" text="读取记录前先检查是否超出 `ttl`，再由 `botpy.protocol.session.validate_session_state()` 校验 `session_id`、`sequence`、`shard_id`、`shard_count` 与 `app_id`。\n`shard_count` 与当前分片总数不一致时，自动清理旧记录并发送 Identify。" />
- **多进程共享**：多进程部署需要共享会话存储，请使用 `KVSessionStore`，参见[存储适配器](../storage/adapters.md)。 <DocHint label="校验函数" kind="tip" text="实现自定义 `SessionStore` 时，可调用 `validate_session_state(payload, expected_shard_id=..., expected_app_id=...)` 校验反序列化所得字典。\n校验通过返回 `SessionState`，字段缺失、类型错误或分片编号不匹配时返回 `None`。" />

## 分片就绪策略

网关处于初始连接或重连恢复阶段时，消息发送请求会先按 `gateway_ready_policy` 检查分片状态，等待超时后抛出 `TransportError`。

以下示例配置分片级检查策略：

```python
client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    gateway_ready_policy="shard",
    gateway_send_timeout=30.0,
)
```

`gateway_ready_policy` 支持 3 种模式：

| 取值 | 判定方式 | 适用场景 |
| --- | --- | --- |
| `"shard"`（默认） | 按目标所属分片判定，目标分片未知时回退至任一就绪分片 | 多分片部署，使正常分片不受重连分片阻塞 |
| `"any"` | 存在至少 1 个就绪分片即允许发送 | 仅需网关整体在线的轻量场景 |
| `"all"` | 等待全部已注册分片均进入就绪状态 | 需要全部分片就绪再发送的场景 |

`gateway_send_timeout` 默认为 `30.0` 秒。 <DocHint label="超时取值" kind="detail" text="设为 `None` 表示持续等待直至就绪或客户端关闭。\n设为 `0` 表示未就绪时立即失败。" /> <DocHint label="重试计数" kind="detail" text="首次发送前等待超时会抛出 `attempts=0` 的 `TransportError`，表明尚未发起 HTTP 请求。\n网络重试前等待恢复超时时，`attempts` 会保留已实际发起请求的次数。" />

## 重连策略

单条分片连接的退避序列、最大重连次数与短时断开阈值由 `botpy.protocol.ReconnectPolicy` 控制（存放在 `Session.reconnect_policy`），可在 `GatewayTransport` 的 `websocket_factory` 中绑定。

以下示例通过自定义 `GatewayTransport` 绑定重连策略：

```python
import os

import botpy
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


intents = botpy.Intents(public_messages=True)
token = botpy.Token(
    app_id=os.environ["QQBOT_APP_ID"],
    secret=os.environ["QQBOT_APP_SECRET"],
)

transport = GatewayTransport(
    token,
    intents=intents.value,
    ws_url_provider=lambda: client.api.get_ws_url(),
    websocket_factory=build_websocket,
)
client = botpy.Client(intents=intents, transport=transport)
```

定制重连与传输层的关键约束如下：

- **退避参数**：`delays` 默认为 `(1.0, 2.0, 5.0, 10.0, 30.0, 60.0)`，`max_attempts` 默认为 `100`。 <DocHint label="短时断开" kind="rule" text="`quick_disconnect_threshold`（默认 `5.0` 秒）与 `max_quick_disconnects`（默认 3 次）用于识别短时间连续断开，达到阈值后等待 `60.0` 秒再重连。\n重连次数超出 `delays` 长度后沿用末项值。" />
- **自定义传输**：`GatewayTransport` 实现 `EventTransport` 协议，构造时需要传入实现 `TokenProtocol` 的令牌对象（例如 `botpy.Token`）与 `ws_url_provider`（或预获取的 `ws_ap` 字典）。 <DocHint label="底层组件" kind="detail" text="底层分片连接池为 `GatewayShardPool`，提供 `is_ready`、`has_ready_shard`、`is_shard_ready()`、`is_target_ready()` 与 `wait_until_target_ready()`。\n分片会话模型 `Session` 与 `ShardConfig` 定义于 `botpy.types.session`，采用数据类并保留字典下标访问兼容。" /> <DocHint label="其他来源" kind="tip" text="接入其他事件源时，可实现 `botpy.protocol.EventTransport` 协议的 `start(handler)` 与 `close()` 异步方法，将 `RawEvent` 投递至客户端。" />

## 关闭代码

`ReconnectPolicy.handle_close()` 按 WebSocket 关闭代码确定后续操作，服务端发送的 Opcode `7` 与 `9` 也会自动触发恢复。 <DocHint label="控制帧" kind="detail" text="收到 Opcode `7`（Reconnect）时，客户端会主动断开当前连接并发送 Resume 恢复会话。\n收到 Opcode `9`（Invalid Session）时，若事件数据 `d` 为 `True` 则发送 Resume，否则清理会话并发送 Identify。" />

| 关闭代码 | 判定原因 | 后续操作 |
| --- | --- | --- |
| `4001`、`4002` | 无效的操作码或无效的消息数据 | 停止重连（致命关闭） |
| `4010`–`4014` | 分片参数无效、需要调整分片、协议版本无效或事件订阅参数与权限无效 <DocHint label="代码明细" kind="detail" text="`4010`（`INVALID_SHARD`）、`4011`（`SHARDING_REQUIRED`）、`4012`（`INVALID_VERSION`）、`4013`（`INVALID_INTENTS`）与 `4014`（`UNAUTHORIZED_INTENTS`）均立即停止重连。" /> | 停止重连（致命关闭） |
| `4914`、`4915` | 机器人已下架（仅允许连接沙箱环境）或机器人已被封禁 <DocHint label="常量名称" kind="detail" text="对应 `ReconnectPolicy.BOT_OFFLINE`（`4914`）与 `ReconnectPolicy.BOT_BANNED`（`4915`），旧名称 `INSUFFICIENT_INTENTS` 与 `DISALLOWED_INTENTS` 保留为兼容别名。" /> | 停止重连（致命关闭） |
| `4004` | 访问令牌无效 | 清除已拒绝的访问令牌并刷新后重连 |
| `4008` | 触发网关频率限制 | 等待 60 秒后重连 |
| `4009` | 连接已过期 | 保留持久化会话并重连（发起 Resume） |
| `4006`、`4007`、`9001`、`9005` | 会话无效或序列号越界 | 清理持久化会话后重连 |
| `4900`–`4913` | 网关内部错误 | 清理持久化会话后重连 |
| `1000` | 正常关闭 | 停止重连 |
| 其他代码 | 临时网络或服务中断 | 按退避序列重连 <DocHint label="连续断开" kind="detail" text="短时连续断开达到上限时等待 60 秒再重连。" /> |

## 下一步

- [Webhook 部署](webhook.md)
- [存储适配器](../storage/adapters.md)
- [错误处理](error-handling.md)
