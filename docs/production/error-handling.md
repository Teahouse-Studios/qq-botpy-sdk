# 错误处理

本文说明 `qq-botpy-sdk` 的异常分类、捕获方式与开放平台重试策略。

## 捕获异常

调用 `Client` 或 `client.api` 的异步方法时，可按异常类型区分参数错误、认证失败、频率限制、服务端异常与网络故障。编写 `except` 分支时，具体子类必须位于 `ApiError` 与 `BotPyError` 之前。 <DocHint label="导入路径" kind="detail" text="`ApiError`、`BadRequestError`、`AuthenticationError`、`RateLimitError` 与 `TransportError` 定义于 `botpy.protocol.errors`，均可从 `botpy.protocol` 或 `botpy.errors` 导入。" /> <DocHint label="状态映射" kind="rule" text="通过 `Client` 或 `BotHttp` 调用收到 HTTP `5xx` 时抛出 `ServerError`。\n独立使用 `ApiClient` 时统一抛出 `ApiError`，可通过 `exc.status` 或 `exc.is_server_error` 判断。" />

示例：

```python
from botpy.errors import (
    ApiError,
    AuthenticationError,
    BadRequestError,
    RateLimitError,
    ServerError,
    TransportError,
)

try:
    await client.send_text(target, "你好")
except BadRequestError as exc:
    print("请求参数无效：", exc.code, exc.trace_id)
except AuthenticationError as exc:
    print("认证失败或缺少接口权限：", exc.code, exc.status)
except RateLimitError as exc:
    print("触发频率限制，建议等待秒数：", exc.retry_after)
except ServerError as exc:
    print("平台服务端异常：", exc.status, exc.code, exc.trace_id)
except ApiError as exc:
    print("其他开放平台接口错误：", exc.status, exc.code, exc.message)
except TransportError as exc:
    print("网络连接或等待超时：", exc.attempts, exc.cause)
```

## 异常类型

### 核心异常

全部结构化异常均继承自 `BotPyError(RuntimeError)`：

| 异常类 | 基类 | 说明 |
| --- | --- | --- |
| `BotPyError` | `RuntimeError` | SDK 全部结构化异常的统一基类 |
| `ApiError` | `BotPyError` | 开放平台返回错误，携带 `status`、`code`、`trace_id`、`method`、`url`、`response`、`retry_after` <DocHint label="其他子类" kind="detail" text="`NotFoundError`（`404`）、`MethodNotAllowedError`（`405`）与 `ServerError`（`5xx`）均继承自 `ApiError`。" /> |
| `BadRequestError` | `ApiError` | HTTP `400` 或 `422`，表示请求参数或格式校验失败 |
| `AuthenticationError` | `ApiError` | HTTP `401`、`403`、`err_code == 40011027` 或令牌接口业务错误，表示访问令牌无效、过期或缺少接口权限 <DocHint label="令牌错误" kind="detail" text="`TokenManager` 在 HTTP `200` 响应体收到非 `0` 业务 `code` 时抛出携带 `code` 与 `trace_id` 的 `AuthenticationError`。" /> <DocHint label="兼容子类" kind="detail" text="`botpy.errors` 保留 `AuthenticationFailedError`（`401`）与 `ForbiddenError`（`403`）作为兼容子类，新代码建议直接捕获 `AuthenticationError`。" /> |
| `RateLimitError` | `ApiError` | HTTP `429`，表示触发平台频率限制，可读取 `retry_after` <DocHint label="兼容子类" kind="detail" text="`SequenceNumberError`（`429`）继承自 `RateLimitError`，新代码建议直接捕获 `RateLimitError`。" /> |
| `MessageRecallError` | `ApiError` | 消息撤回失败基类，携带分类属性 `reason` 与 `original_error` |
| `TransportError` | `BotPyError` | 网络超时、连接断开、代理错误或网关等待超时，携带 `method`、`url`、`cause`、`attempts` |
| `MessageSendTimeoutError` | `TransportError` | 消息发送重试总耗时超过策略上限，额外携带 `elapsed`、`timeout`、`last_code` <DocHint label="导入路径" kind="detail" text="该异常类从 `botpy.protocol` 或 `botpy.protocol.send_policy` 导入。" /> |
| `UploadDailyLimitExceededError` | `BotPyError` | 分片上传准备阶段触发平台每日上传额度上限，携带 `file_path`、`file_size` |
| `MediaImageQuotaExceededError` | `BotPyError` | 素材图片数量超过上限且自动释放未能腾出空间，携带 `total`、`deleted`、`max_rounds` |

常用错误分类与异步受理判断如下：

- **分类属性**：`ApiError` 提供 `is_server_error`、`is_token_expired`、`is_retryable`、`is_relation_invalid` 与 `is_daily_proactive_limit` 5 个只读属性。 <DocHint label="字段提取" kind="detail" text="`ApiError.from_response()` 优先从响应体提取 `err_code`（其次 `code`）写入 `ApiError.code`。\n优先从响应标头 `X-Tps-trace-Id` 提取 `trace_id`，缺少该标头时回退读取响应体中的 `trace_id`。" /> <DocHint label="辅助函数" kind="detail" text="`botpy.protocol`、`botpy.protocol.errors` 与 `botpy.errors` 均导出 `is_server_error_code()`、`is_token_expired_error_code()`、`is_retryable_error_code()`、`is_relation_invalid_error_code()`、`is_daily_proactive_limit_error_code()` 与 `recall_error_from_api_error()`。\n`botpy.protocol.errors` 还提供 `extract_error_code()` 与 `extract_exception_error_code()`。" />
- **异步受理代码**：响应中 `err_code` 为 `304023`（推送消息异步受理）、`304024`（回复消息异步受理）或 `40034120`（消息提交安全审核成功）均按发送成功处理。 <DocHint label="导入路径" kind="detail" text="对应常量 `ACCEPTED_ERR_CODES` 从 `botpy.protocol` 或 `botpy.protocol.send_policy` 导入。" />

### 撤回异常

调用 `client.recall_message()`、`client.api.recall_group_message()` 或 `client.api.recall_c2c_message()` 失败时，以下 8 个错误代码会映射为 `MessageRecallError` 子类。 <DocHint label="异常链" kind="detail" text="撤回子类均保留 `code`、`trace_id`、`method` 与 `url`，原始 `ApiError` 保存在 `original_error` 属性与 `__cause__` 中。\n遇到未收录的错误代码时，SDK 直接抛出原始 `ApiError`，捕获时请将具体子类写在 `ApiError` 之前。" />

| 错误代码 | 异常类 | `reason` 属性 | 含义 |
| --- | --- | --- | --- |
| `40062003`、`40064007`、`40064008` | `RecallPermissionDeniedError` | `"permission_denied"` | 无权撤回该消息（非群管理员、机器人已停用撤回权限或群主未授权撤回他人消息） |
| `40064004` | `RecallWindowExpiredError` | `"window_expired"` | 已超出 2 分钟撤回时限 |
| `40064009`、`40064011` | `MessageRecalledByOtherError` | `"recalled_by_other"` | 消息已被其他成员撤回 |
| `40064010` | `MessageAlreadyRecalledError` | `"already_recalled_by_bot"` | 消息已被机器人自身撤回 |
| `50065001` | `RecallRetryableError` | `"retry_later"` | 平台短时失败，可稍后重试 |

## 重试策略

### 平台重试原则

依据 QQ 开放平台 API 调用指南，调用方必须依据 `err_code` 而非 `message` 文本判断失败原因，仅以下 2 类错误代码允许重试：

- **服务端内部错误（`50000000`–`59999999`）**：采用带随机抖动的指数退避重试，并严格限制最大重试次数。 <DocHint label="业务优先" kind="rule" text="响应体包含 `4xxxx` 业务错误代码时，即使 HTTP 状态码为 `500`，`ApiClient` 也会跳过重试并直接抛出 `ApiError`。" />
- **访问令牌无效（`40011027`）**：刷新访问令牌后仅重试 1 次。`ApiClient` 在任意 HTTP 状态码（包括 `200`、`400`、`401`、`403`）下检测到该错误代码均会刷新并重发 1 次，再次失败立即抛出 `AuthenticationError`。

<NoticeBox type="warning">

无限重试或高频无效调用会触发平台暂停机器人接口能力。重试发送消息类接口时必须复用同一个 `msg_id` 与 `msg_seq`，使平台能够按 `(msg_id, msg_seq)` 去重。

</NoticeBox>

HTTP 层与消息发送层的重试职责分工如下：

| 层级 | 职责 |
| --- | --- |
| `ApiClient` | 负责 HTTP 层通用重试，涵盖幂等方法重试、`401` 与 `40011027` 单次刷新令牌，以及 `429` 或 `50000000`–`59999999` 带抖动退避 |
| `MessageSendPolicy` | 负责消息发送业务层的 `err_code` 分类处理、相同 `(msg_id, msg_seq)` 幂等重发与发送总时长上限控制 |

### 消息发送策略

`Client.send()` 与所有绑定客户端的消息对象 `.reply()` 方法均通过 `botpy.protocol.MessageSendPolicy` 按平台 `err_code` 分类处理失败请求。 <DocHint label="未知代码" kind="rule" text="未收录在分类表中的未知错误代码一律按不可重试处理，直接抛出 `ApiError`，防止重复投递。" />

| 分类 | 常量表 | 触发场景 | 后续操作 |
| --- | --- | --- | --- |
| `passive_fallback` | `PASSIVE_FALLBACK_CODES` | `msg_id` 或 `event_id` 过期、无效、越权或被动回复超过上限 | 移除 `msg_id`、`event_id`、`msg_seq` 后回退为主动消息重发 1 次 |
| `duplicate` | `DUPLICATE_MESSAGE_CODES` | 消息去重（`40034014`、`40054005`） | 首次发送时更换新的 `msg_seq` 重发 1 次，再次去重或网络重试后去重则立即抛出异常 |
| `transient` | `TRANSIENT_CODES` 与 `50000000`–`59999999` | 平台服务端内部错误、HTTP `429` 或平台明确提示重试的短时异常 <DocHint label="常见代码" kind="detail" text="包含 `50035001`–`50035006`、`50055001`–`50055003`、`50055006`、`50055007`，以及平台明确提示重试的 `40034004`、`40034141`、`40054006` 与旧频道 `304xxx` 异常。" /> | 复用原 `msg_id` 与 `msg_seq`，按带抖动的 `backoff_base * 2 ** (n - 1)` 秒指数退避重发，受总时长上限约束 |
| `unreachable` | `UNREACHABLE_CODES` | 目标无法送达、配额超限或参数错误（例如 `40034100`、非群成员、被禁止发言、内容违规） | 立即抛出 `ApiError` |

### 网络异常退避

针对 `httpx` 网络超时、连接中断、协议错误与代理错误，`MessageSendPolicy` 按请求发送状态区分 2 种情形。 <DocHint label="退避参数" kind="detail" text="默认退避基数 `backoff_base` 为 `3.0` 秒（基础退避序列为 `3`、`6`、`12`、`24` 秒），单次逻辑发送总时长上限 `total_timeout` 为 `60.0` 秒。\n下一次退避超出总时长上限，或尝试次数达到 `max_attempts` 时停止重试并抛出 `MessageSendTimeoutError`。" /> <DocHint label="边界例外" kind="rule" text="遇到客户端内部状态引发的 `TransportError`（例如网关未就绪超时 `attempts=0` 或客户端已关闭）时，策略会跳过退避循环并直接抛出该异常。\n主动消息缺少 `(msg_id, msg_seq)` 去重保护，结果未知时默认停止重发。若业务允许重复投递，可传入 `replay_ambiguous_proactive=True`。" />

| 失败类型 | 典型原因 | 后续操作 |
| --- | --- | --- |
| 请求确定未发送 | 连接失败、连接超时、连接池超时 | 主动消息与被动回复均按指数退避重发 |
| 请求已发送但结果未知 | 读取超时、连接中断、协议错误 | 被动回复重发，主动消息默认直接抛出异常 |

### 自定义发送策略

可通过 `Client(send_policy=MessageSendPolicy(...))` 调整发送超时、退避基数、随机抖动比例与最大尝试次数。 <DocHint label="抖动默认" kind="detail" text="`Client` 默认创建 `backoff_jitter=0.2`（`DEFAULT_BACKOFF_JITTER`）的策略实例。\n独立构造 `MessageSendPolicy()` 时 `backoff_jitter` 默认为 `0.0`，支持传入 `jitter_random` 固定测试随机源。" />

示例：

```python
import botpy
from botpy.protocol import DEFAULT_BACKOFF_JITTER, MessageSendPolicy

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    send_policy=MessageSendPolicy(
        total_timeout=60.0,
        backoff_base=3.0,
        backoff_jitter=DEFAULT_BACKOFF_JITTER,
        max_attempts=None,
        replay_ambiguous_proactive=False,
    ),
)
```

## 常见错误代码

### 不可重试业务错误

以下重点业务错误代码均不可重试，请按场景采取对应措施。 <DocHint label="常量导出" kind="detail" text="`SERVER_ERROR_CODE_MIN`（`50000000`）、`SERVER_ERROR_CODE_MAX`（`59999999`）、`TOKEN_EXPIRED_ERR_CODE`（`40011027`）、`RELATION_INVALID_ERR_CODES`、`DAILY_PROACTIVE_LIMIT_ERR_CODES`、`USER_REJECTED_ERR_CODES` 与 `PROACTIVE_DISABLED_ERR_CODES` 均可从 `botpy.protocol`、`botpy.protocol.errors` 或 `botpy.errors` 导入。" />

| 场景分类 | 错误代码 | 建议措施 |
| --- | --- | --- |
| 关系链失效 | `40011028`（资源、用户或群已注销）、`40054004`（无好友关系）、`40034101`（机器人非群成员）、`40011036`（查询参数 `user_id` 无效） | 清理本机关系链缓存并停止发送，待关系重新建立后再恢复 |
| 主动消息频率超限 | `40034100`（主动消息超过频率限制）、`40034130`、`40034131` | 归入 `UNREACHABLE_CODES` 立即抛出异常，请核对 `certification` 档位并降低发送频率 |
| 每日主动消息上限 | `40034145`（单用户每日 1000 条）、`40034146`（单群每日 1000 条） | 检查 `msg_id`、`event_id`、`msg_seq` 传递与重试逻辑，降低发送频率或改用被动回复 |
| 用户拒收或未启用单聊主动消息 | `40054013`（`USER_REJECTED_ERR_CODES`）、`40034102`（用户已停用推送）、`40034035`（需要用户在机器人资料卡中启用“允许主动发消息”开关） | 停止向该用户推送主动消息，待用户启用开关后恢复 |
| 群主动消息开关未启用 | `40034105`（`PROACTIVE_DISABLED_ERR_CODES`，需要群主在群机器人资料卡中启用“机器人主动在群聊内发言”开关） | 等待群主启用该开关，或改用被动回复 |

### 被动回复回退代码

以下 12 个错误代码会触发被动回复回退为主动消息。 <DocHint label="回退规则" kind="rule" text="回退仅执行 1 次，若消息本身为主动消息则直接向上抛出异常。\n`ReplyLimiter` 仅在消息以被动回复送达时计入被动回复次数，回退为主动消息发送成功时不计入。" />

| 错误代码 | 含义 |
| --- | --- |
| `304103` | 消息 ID 已过期，无法回复 |
| `304026` | 回复的消息 ID 错误 |
| `304027` | 回复的消息已过期 |
| `304028` | 非提及当前用户的消息禁止回复 |
| `40034005` | 回复消息的 `msg_id` 已过期 |
| `40034024` | 请求参数 `msg_id` 无效或越权 |
| `40034025` | 请求参数 `event_id` 无效 |
| `40034026` | 请求参数 `event_id` 已过期 |
| `40034027` | 该事件不支持回复消息 |
| `40034031` | 回复的 `msg_id` 被限制回复 |
| `40034036` | 回复的 `msg_id` 已过期，无法回复 |
| `40034128` | 被动回复时间或次数超过上限 |

## 下一步

- [日志配置](logging.md)
- [频率限制](rate-limits.md)
- [独立 HTTP 客户端](http-client.md)
