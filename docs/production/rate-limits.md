# 频率限制

`Client` 与 `BotHttp` 默认启用基于令牌桶的 `RateLimiter`，按开放平台接口与消息维度自动排队并处理 HTTP `429` 退避。

## 认证档位

单聊（C2C）与群聊主动消息的机器人维度配额取决于开放平台认证等级，通过 `certification` 参数声明。

<NoticeBox type="warning">

开放平台未提供查询认证等级的接口，因此默认采用 `"certified"` 档位并在构造 `RateLimiter` 时输出 INFO 日志提示。未通过企业或个人认证的机器人必须配置 `certification="unverified"`，否则会超出平台配额并触发 `40034100` 错误。

</NoticeBox>

以下示例将认证档位设为 `"unverified"`：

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
| `"certified"`（默认，企业或个人认证） | 每秒 10 次 | 每分钟 60 次 |
| `"unverified"`（未认证） | 每秒 5 次，每分钟 30 次 | 每分钟 30 次 |

单聊与群聊的单关系主动消息配额不受认证档位影响，均为每个对象每分钟 20 条、每日 1000 条。

## 调度机制

`RateLimiter` 在发送 REST 请求前按以下 3 项规则执行排队与频率限制：

- **令牌桶与惩罚退避**：每个逻辑通道维护独立令牌桶，未在规则表中声明的路由使用默认配额（每秒 50 次）。收到 HTTP `429` 时按 `Retry-After` 对同通道后续请求统一退避。 <DocHint label="惩罚默认" kind="detail" text="响应缺少 `Retry-After` 时使用 `default_penalty=1.0` 秒。" /> <DocHint label="生效范围" kind="rule" text="频率限制仅作用于与 `base_url` 主机和端口匹配的 REST 请求。\n`TokenManager` 获取访问令牌以及上传至预签名对象存储的请求均跳过接口配额计数。" />
- **并发与优先级队列**：同一通道上的请求进入优先级队列串行获取令牌。配置 `max_concurrency` 时先获取令牌再占用并发槽位，避免低频路由阻塞其他路由。 <DocHint label="反饥饿" kind="rule" text="队列每连续放行 `low_priority_interval`（默认 `4`）个高优先级或常规请求，就会放行 1 个等待最久的低优先级请求。\n传入 `low_priority_interval=None` 可切换为严格优先级调度。" />
- **长窗口与缓存边界**：每日额度等长窗口配额耗尽时输出 `WARNING` 日志并放行，由平台返回结构化错误。通道缓存超过上限时按最久未使用顺序仅回收空闲且令牌已满的通道。 <DocHint label="默认阈值" kind="detail" text="窗口大于 `max_pacing_window`（默认 `3600.0` 秒）的配额视为每日额度，例如单聊与群聊每日 1000 条、子频道每日 20 条。\n`max_buckets` 默认为 `4096`，全部通道均未恢复或存在活跃 `429` 惩罚时允许临时超出上限，防止已消耗配额被清空。" />

### 通道划分

每次出站请求按路由与消息类型映射到对应的逻辑通道，并按固定键顺序加锁获取令牌。 <DocHint label="路由匹配" kind="detail" text="路由模板中的路径参数均规范化为 `{}` 并使用前缀树索引，优先匹配静态路径段更多的模板（例如 `/v2/groups/join_approval_strategy`）。" /> <DocHint label="消息分类" kind="rule" text="未携带 `msg_id` 与 `event_id` 的消息视为主动消息，会同时消耗机器人维度配额与单关系主动消息配额。\n被动回复仅受接口级通道与单关系常驻通道约束，本机回复次数与有效期限制由 `ReplyLimiter` 负责，参见[发送消息](../messaging/sending-messages.md)。" />

| 通道键 | 含义 | 说明 |
| --- | --- | --- |
| `("route", "METHOD /path/{}")` | 接口级通道 | 对应开放平台声明的接口频率限制 |
| `("bot", "proactive", kind)` | 机器人维度通道 | 主动消息的全局配额，所有接收对象共享 |
| `("proactive", route, resource)` | 单关系主动消息通道 | 按单个群聊、用户或子频道独立计数的主动消息配额 |
| `("relationship", route, resource)` | 单关系常驻通道 | 对主动消息与被动回复均生效的配额（例如子频道每秒最多 5 条） |

### 队列优先级

通道内的等待队列按 `RequestPriority` 排序，防止批量推送阻塞实时回复。 <DocHint label="手动指定" kind="tip" text="调用通用 REST 接口时，可通过 `client.api.request(..., priority=RequestPriority.INTERACTIVE)` 明确指定优先级。\n优先级仅确定同一通道上下一个获取令牌的请求，已开始等待的请求会继续正常发送。" />

| 优先级值 | 常量项 | 自动判定规则 | 适用场景 |
| --- | --- | --- | --- |
| `0` | `RequestPriority.INTERACTIVE` | 消息请求体包含 `msg_id` 或 `event_id` | 被动回复 |
| `1` | `RequestPriority.NORMAL` | 其余非消息类接口 | 常规 REST 调用 |
| `2` | `RequestPriority.BULK` | 消息请求体缺少被动回复标记 | 主动消息与批量推送 |

## 自定义配置

`Client(rate_limit=...)` 与 `BotHttp(..., rate_limit=...)` 均支持传入配置字典、自定义 `RateLimiter` 实例或布尔值 `False`。 <DocHint label="停用限制" kind="tip" text="需要由外部网关统一控制速率时，可传入 `Client(intents=intents, rate_limit=False)` 停用客户端频率限制。" />

以下示例覆盖单条路由规则并设置全局并发上限：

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
```

### 运行观测

`RateLimiter` 提供 `snapshot()` 与 `plan_for()` 查询运行状态与路由通道，便于监控队列深度或编写单元测试。 <DocHint label="返回内容" kind="detail" text="`snapshot()` 返回全局状态（启用状态、认证档位与规则总数）以及各活跃通道的排队深度、各优先级等待数量与剩余令牌数。\n`plan_for(method, path, json_body=...)` 返回指定请求将占用的全部通道键与配额。" />

示例：

```python
stats = limiter.snapshot()
plan = limiter.plan_for(
    "POST",
    "/v2/groups/group-openid/messages",
    json_body={"content": "hello"},
)
```

## 默认路由规则

`botpy.protocol.ratelimit.DEFAULT_ROUTE_RULES` 已覆盖 `BotAPI` 全部静态 REST 路由，核心接口配额如下。 <DocHint label="未收录项" kind="detail" text="未匹配规则表的自定义路由使用 `default_budgets`（默认每秒 50 次）。\n通道键优先使用 `route_template`，防止具体对象 ID 导致通道数量膨胀。" />

| 接口 | 默认配额 | 说明 |
| --- | --- | --- |
| `GET /gateway`、`GET /gateway/bot` | 每分钟 2 次（`burst=10`） | 网关接入点查询 |
| `GET /users/@me`、`GET /users/@me/guilds`、`POST /users/@me/dms` | 每秒 50 次 | 机器人与频道私聊会话接口 |
| `GET /guilds/{}`、`GET /guilds/{}/channels`、`POST /guilds/{}/channels` | 每秒 50 次 | 频道与子频道查询、创建 |
| `GET /channels/{}`、`PATCH /channels/{}`、`DELETE /channels/{}` | 每秒 50 次 | 子频道详情与变更 |
| `PUT /interactions/{}` | 每秒 50 次 | 交互确认接口 |
| `GET /v2/users/{}/info` | 每秒 10 次 | 用户基本信息 |
| `POST /v2/groups/{}/messages`、`POST /v2/users/{}/messages` | 每秒 100 次 | 同时叠加主动消息机器人维度与单关系配额（每分钟 20 次、每日 1000 次） |
| `POST /v2/users/{}/stream_messages` | 每秒 50 次 | 单聊流式消息 |
| `DELETE /v2/groups/{}/messages/{}`、`DELETE /v2/users/{}/messages/{}` | 每秒 10 次 | 群聊与单聊消息撤回 |
| `POST /channels/{}/messages` | 每秒 50 次 | 同时叠加单子频道每秒 5 次与主动消息每日 20 次 |
| `POST /dms/{}/messages` | 每秒 50 次 | 同时叠加主动消息全机器人每日 200 次与单用户每日 2 次 |
| `POST /v2/groups/{}/files`、`POST /v2/users/{}/files` | 每秒 50 次 | 富媒体单次上传 |
| `POST /v2/groups/{}/upload_prepare`、`POST /v2/groups/{}/upload_part_finish` | 每秒 10 次 | 群聊分片上传 |
| `POST /v2/users/{}/upload_prepare`、`POST /v2/users/{}/upload_part_finish` | 每秒 10 次 | 单聊分片上传 |
| `POST /v2/media-images/prepare`、`POST /v2/media-images/complete`、`DELETE /v2/media-images/{}/delete` | 每秒 10 次 | Markdown 素材图片准备、完成与删除 |
| `GET /v2/media-images` | 每秒 30 次 | Markdown 素材图片分页列表 |
| `POST /v2/generate_url_link` | 每秒 50 次 | 生成分享链接 |
| `GET /v2/groups/{}/info`、`GET /v2/groups/{}/bot_state`、`GET /v2/groups/{}/announces` | 每秒 30 次 | 群基本信息、机器人群状态与群公告列表 |
| `GET /v2/groups/{}/members/{}`、`GET /v2/groups/{}/join_request_list`、`GET /v2/groups/{}/member_blacklist`、`POST /v2/groups/{}/batch_remove_members`、`GET /v2/groups/{}/restrict_chat_setting` | 每分钟 30 次 | 群管理查询与批量移除接口 |
| `GET /v2/groups/{}/members`、`POST /v2/groups/{}/member_blacklist`、`POST /v2/groups/{}/restrict_chat_setting`、`POST /v2/groups/{}/approval_join_request/{}` | 每分钟 60 次 | 群成员列表与管理写入接口 |
| `GET`、`POST /v2/groups/join_approval_strategy` 及子路径（`/{}`、`/{}/execute`、`/{}/whitelist_users`） | 每分钟 60 次 | 入群自动审批策略接口 |
| `GET /v2/menu`、`GET /v2/panels`、`GET /v2/panels/{}` | 每分钟 30 次 | 菜单与命令面板查询 |
| `PUT /v2/menu` | 每分钟 5 次 | 全局菜单更新 |
| `POST /v2/panels`、`PUT /v2/panels/{}`、`DELETE /v2/panels/{}` | 每分钟 10 次 | 命令面板写入操作 |
| `PUT /v2/panels/{}/target` | 每分钟 60 次 | 命令面板关联对象更新 |
| 频道身份组、成员、禁止发言、表情表态、置顶、音频与论坛路由 | 每秒 50 次 | 覆盖 `BotAPI` 全部频道静态路由 <DocHint label="已下线项" kind="limit" text="频道公告与频道日程路由已在平台下线，规则表中的每秒 50 次条目仅为历史兼容方法保留。" /> |

## 下一步

- [错误处理](error-handling.md)
- [发送消息](../messaging/sending-messages.md)
- [独立 HTTP 客户端](http-client.md)
