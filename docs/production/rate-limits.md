# 频率限制与排队

本文介绍 `botpy.protocol.ratelimit` 内置的出站请求频率限制机制、认证档位配置、通道划分、队列优先级与自定义路由规则。

## 为什么内置频率限制及默认行为

QQ 开放平台对每个 REST 接口规定了调用频率上限，并对消息发送接口叠加机器人维度、单关系维度与每日额度限制。为避免突发并发触发 HTTP `429` 或引发重试堆积，`Client` 与 `BotHttp` 默认启用队列化令牌桶（`RateLimiter`）。

默认机制按以下 4 步运行：

1. 每个逻辑通道维护独立令牌桶，配额依据开放平台接口规范设定。
2. 同一通道上的请求进入优先级队列串行获取令牌，同优先级内按先到先得顺序放行。
3. 收到 HTTP `429` 时，依据 `Retry-After`（缺失时使用 `default_penalty=1.0` 秒）为对应通道施加惩罚等待，使同通道的后续请求统一退避。
4. 未在规则表中单独声明的接口使用默认配额（每秒 `50` 次）。

说明：

- 配置全局并发上限 `max_concurrency` 时，请求先排队获取令牌，再占用并发槽位发起 HTTP 请求。该顺序可避免低频路由在等待令牌期间占用并发槽位，防止不同路由互相阻塞。
- 频率限制仅作用于与 `base_url` 主机和端口匹配的 REST 请求。`TokenManager` 获取访问令牌以及上传至预签名对象存储地址的请求均跳过接口配额计数。

## 认证档位配置

单聊（C2C）与群聊主动消息的机器人维度配额取决于开放平台认证等级，通过 `certification` 参数声明。平台未提供查询认证等级的接口，因此默认采用 `"certified"` 档位，并在构造 `RateLimiter` 时输出 INFO 日志提示。

未通过企业或个人认证的机器人必须配置 `"unverified"`，否则会超出平台配额并触发 `40034100` 错误：

```python
import botpy

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    rate_limit={"certification": "unverified"},
)
```

2 种认证档位的机器人维度主动消息配额如下：

| 认证档位（`certification`） | 单聊（C2C）主动消息 | 群聊主动消息 |
| --- | --- | --- |
| `"certified"`（默认，企业或个人认证） | `10` 次/秒 | `60` 次/分 |
| `"unverified"`（未认证） | `5` 次/秒且 `30` 次/分 | `30` 次/分 |

说明：

- 单关系主动消息配额对 2 种档位一致，单聊与群聊均为每个对象每分钟 `20` 条及每天 `1000` 条。

## 通道划分与请求优先级

### 逻辑通道划分

每次出站请求会按路由与消息类型映射到对应的逻辑通道，并按固定键顺序加锁获取令牌：

| 通道键 | 含义 | 说明 |
| --- | --- | --- |
| `("route", "METHOD /path/{}")` | 接口级通道 | 对应开放平台声明的接口频率限制 |
| `("bot", "proactive", kind)` | 机器人维度通道 | 主动消息的全局配额，所有接收对象共享 |
| `("proactive", route, resource)` | 单关系主动消息通道 | 按单个群聊、用户或子频道独立计数的主动消息配额 |
| `("relationship", route, resource)` | 单关系常驻通道 | 对主动消息与被动回复均生效的配额（例如子频道每秒最多 `5` 条） |

说明：

- 路由模板中的路径参数均规范化为 `{}`。匹配时使用前缀树索引并优先命中静态路径段更多的模板，因此 `/v2/groups/join_approval_strategy` 会优先匹配自身规则。
- 缺少 `msg_id` 与 `event_id` 的消息视作主动消息，会同时消耗机器人维度与单关系主动消息配额。被动回复仅受接口级与常驻通道约束。
- 本机被动回复次数与有效期限制由 `ReplyLimiter` 负责，参见[发送消息](../messaging/sending-messages.md)。

### 队列优先级

为防止大批量主动推送阻塞实时对话回复，通道内的等待队列按 `RequestPriority` 排序：

| 优先级值 | 常量项 | 自动判定规则 | 适用场景 |
| --- | --- | --- | --- |
| `0` | `RequestPriority.INTERACTIVE` | 消息请求体包含 `msg_id` 或 `event_id` | 被动回复 |
| `1` | `RequestPriority.NORMAL` | 其余非消息类接口 | 常规 REST 调用 |
| `2` | `RequestPriority.BULK` | 消息请求体缺少被动回复标记 | 主动消息与批量推送 |

说明：

- 优先级仅控制同一通道上谁先获取下一个令牌，正在等待令牌的当前持有者不受抢占。
- 为防止持续到达的高优先级请求导致低优先级请求长期无法发送，每连续放行 `low_priority_interval`（默认 `4`）个高或常规优先级请求后，队列会强制放行 `1` 个等待最久的低优先级请求。传入 `low_priority_interval=None` 可切换为严格优先级。
- 调用通用 REST 接口时，可通过 `client.api.request(..., priority=RequestPriority.INTERACTIVE)` 明确指定优先级。

## 自定义配置、运行快照与边界

`Client(rate_limit=...)` 与 `BotHttp(..., rate_limit=...)` 均支持传入配置字典、自定义 `RateLimiter` 实例或布尔值 `False`。

以下示例覆盖单条路由规则、限制全局并发并获取运行快照：

```python
import botpy
from botpy.protocol import RateLimitBudget, RateLimiter, RouteRule

limiter = RateLimiter(
    certification="certified",
    max_concurrency=16,
    max_buckets=4096,
    default_penalty=1.0,
    max_pacing_window=3600.0,
    low_priority_interval=4,
    route_rules={
        "POST /v2/groups/{}/messages": RouteRule((RateLimitBudget(20, 60.0),)),
    },
)

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    rate_limit=limiter,
)

stats = limiter.snapshot()
```

说明：

- 若需要完全停用客户端频率限制（例如由外部网关统一控制速率），可传入 `Client(intents=intents, rate_limit=False)`。
- `limiter.snapshot()` 返回启用状态、认证档位、规则总数以及各活跃通道的排队深度、按优先级统计的等待数量与剩余令牌数。
- `limiter.plan_for(method, path, json_body=...)` 返回指定请求将占用的全部通道键与配额，便于核对配置与编写单元测试。
- 窗口时长大于 `max_pacing_window`（默认 `3600.0` 秒）的配额视作每日额度（例如单聊与群聊每日 `1000` 条、子频道每日 `20` 条）。耗尽时 SDK 会输出 `WARNING` 日志并放行请求，交由平台返回结构化错误，避免协程长时间阻塞。
- 通道缓存数量超过 `max_buckets`（默认 `4096`）时，系统按最久未使用顺序仅回收空闲、令牌已满且无活跃 `429` 惩罚的通道。全部通道均未恢复时允许临时超出上限，防止已消耗配额被清空。

## `DEFAULT_ROUTE_RULES` 默认规则概览

下表汇总了 `botpy.protocol.ratelimit.DEFAULT_ROUTE_RULES` 中的核心接口级规则。内置规则表已覆盖 `BotAPI` 全部静态 REST 路由：

| 接口 | 默认配额 | 说明 |
| --- | --- | --- |
| `GET /gateway`、`GET /gateway/bot` | `2/60s`（`burst=10`） | Gateway 接入点查询 |
| `GET /users/@me`、`GET /users/@me/guilds`、`POST /users/@me/dms` | `50/1s` | 机器人与频道私聊会话接口 |
| `GET /guilds/{}`、`GET /guilds/{}/channels`、`POST /guilds/{}/channels` | `50/1s` | 频道与子频道查询和创建 |
| `GET /channels/{}`、`PATCH /channels/{}`、`DELETE /channels/{}` | `50/1s` | 子频道详情与变更 |
| `PUT /interactions/{}` | `50/1s` | 交互确认接口 |
| `GET /v2/users/{}/info` | `10/1s` | 用户基本信息 |
| `POST /v2/groups/{}/messages`、`POST /v2/users/{}/messages` | `100/1s` | 另叠加主动消息机器人维度与单关系配额（`20/60s`、`1000/86400s`） |
| `POST /v2/users/{}/stream_messages` | `50/1s` | 单聊流式消息 |
| `DELETE /v2/groups/{}/messages/{}`、`DELETE /v2/users/{}/messages/{}` | `10/1s` | 群聊与单聊消息撤回 |
| `POST /channels/{}/messages` | `50/1s` | 另叠加单子频道 `5/1s` 与主动消息 `20/86400s` |
| `POST /dms/{}/messages` | `50/1s` | 另叠加主动消息全机器人 `200/86400s` 与单用户 `2/86400s` |
| `POST /v2/groups/{}/files`、`POST /v2/users/{}/files` | `50/1s` | 富媒体单次上传 |
| `POST /v2/groups/{}/upload_prepare`、`POST /v2/groups/{}/upload_part_finish` | `10/1s` | 群聊分片上传 |
| `POST /v2/users/{}/upload_prepare`、`POST /v2/users/{}/upload_part_finish` | `10/1s` | 单聊分片上传 |
| `POST /v2/media-images/prepare`、`POST /v2/media-images/complete`、`DELETE /v2/media-images/{}/delete` | `10/1s` | Markdown 素材图片准备、完成与删除 |
| `GET /v2/media-images` | `30/1s` | Markdown 素材图片分页列表 |
| `POST /v2/generate_url_link` | `50/1s` | 生成分享链接 |
| `GET /v2/groups/{}/info`、`GET /v2/groups/{}/announces` | `30/1s` | 群基本信息与群公告列表 |
| `GET /v2/groups/{}/bot_state`、`GET /v2/groups/{}/members/{}`、`GET /v2/groups/{}/join_request_list`、`GET /v2/groups/{}/member_blacklist`、`POST /v2/groups/{}/batch_remove_members`、`GET /v2/groups/{}/restrict_chat_setting` | `30/60s` | 群管理查询与批量移除接口 |
| `GET /v2/groups/{}/members`、`POST /v2/groups/{}/member_blacklist`、`POST /v2/groups/{}/restrict_chat_setting`、`POST /v2/groups/{}/approval_join_request/{}` | `60/60s` | 群成员列表与管理写入接口 |
| `GET`、`POST /v2/groups/join_approval_strategy` 及子路径（`/{}`、`/{}/execute`、`/{}/whitelist_users`） | `60/60s` | 入群自动审批策略接口 |
| `GET /v2/menu`、`GET /v2/panels`、`GET /v2/panels/{}` | `30/60s` | 菜单与命令面板查询 |
| `PUT /v2/menu` | `5/60s` | 全局菜单更新 |
| `POST /v2/panels`、`PUT /v2/panels/{}`、`DELETE /v2/panels/{}` | `10/60s` | 命令面板写入操作 |
| `PUT /v2/panels/{}/target` | `60/60s` | 命令面板关联对象更新 |
| 频道身份组、成员、禁止发言、表情表态、置顶、公告、日程、音频与论坛路由 | `50/1s` | 覆盖 `BotAPI` 全部频道静态路由 |

说明：

- 自定义路由未命中规则表时，使用 `default_budgets`（默认 `50/1s`），并优先以 `route_template` 作为通道键，防止具体对象 ID 导致通道数量膨胀。

## 下一步

- [异常处理与重试策略](error-handling.md)
- [发送消息](../messaging/sending-messages.md)
- [独立 HTTP 客户端](http-client.md)
