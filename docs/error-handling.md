# 错误处理与日志配置

本文介绍 `qq-botpy-sdk` 的结构化异常体系、消息发送失败处置策略、消息撤回异常分类，以及标准库 `logging` 与 Loguru 日志配置方式。

## 异常体系

核心异常统一导出于 `botpy.protocol`。其中 `MessageSendTimeoutError` 定义在 `botpy.protocol.send_policy`，其余结构化异常定义在 `botpy.protocol.errors`，并同时在 `botpy.errors` 中重新导出。

| 异常类 | 基类 | 关键属性与触发场景 |
| --- | --- | --- |
| `BotPyError` | `RuntimeError` | SDK 全部结构化异常的统一基类 |
| `ApiError` | `BotPyError` | OpenAPI 返回错误，携带 `status`、`code`、`trace_id`、`method`、`url`、`response`、`retry_after` |
| `BadRequestError` | `ApiError` | HTTP `400` 或 `422`，表示请求参数或数据格式校验失败 |
| `AuthenticationError` | `ApiError` | HTTP `401`、`403` 或 `err_code == 40011027`，表示登录信息无效、过期或缺少接口权限 |
| `RateLimitError` | `ApiError` | HTTP `429`，表示触发平台频率限制，可读取 `retry_after` |
| `MessageRecallError` | `ApiError` | 消息撤回失败基类，携带固定分类字段 `reason` 与 `original_error` |
| `TransportError` | `BotPyError` | 网络超时、连接断开、代理错误或 Gateway 等待超时，携带 `method`、`url`、`cause`、`attempts` |
| `MessageSendTimeoutError` | `TransportError` | 消息发送重试总耗时超过策略上限，额外携带 `elapsed`、`timeout`、`last_code` |
| `UploadDailyLimitExceededError` | `BotPyError` | 分片上传准备阶段触发平台每日上传额度上限，携带 `file_path`、`file_size` |
| `MediaImageQuotaExceededError` | `BotPyError` | 素材图片数量超过上限且自动释放未能腾出空间，携带 `total`、`deleted`、`max_rounds` |

兼容保留的旧版异常名称位于 `botpy.errors`：

- `AuthenticationFailedError`（401）与 `ForbiddenError`（403）继承自 `AuthenticationError`，新代码建议直接捕获 `AuthenticationError`。
- `SequenceNumberError`（429）继承自 `RateLimitError`，新代码建议直接捕获 `RateLimitError`。
- `NotFoundError`（404）、`MethodNotAllowedError`（405）与 `ServerError`（仅用于 `5xx` 响应）继承自 `ApiError`。

说明：

- `ApiError.from_response()` 优先从响应体提取 `err_code`（其次 `code`）写入 `ApiError.code`，并优先从响应标头 `X-Tps-trace-Id` 提取 `trace_id`（缺少该标头时回退读取响应体中的 `trace_id`）。
- `ApiError` 提供 5 个只读分类属性，包括 `is_server_error`、`is_token_expired`、`is_retryable`、`is_relation_invalid` 与 `is_daily_proactive_limit`。
- `botpy.protocol`、`botpy.protocol.errors` 与 `botpy.errors` 同步导出以下常量与判断函数：
  - 常量：`SERVER_ERROR_CODE_MIN`（`50000000`）、`SERVER_ERROR_CODE_MAX`（`59999999`）、`TOKEN_EXPIRED_ERR_CODE`（`40011027`）、`RELATION_INVALID_ERR_CODES`、`DAILY_PROACTIVE_LIMIT_ERR_CODES`、`USER_REJECTED_ERR_CODES`、`PROACTIVE_DISABLED_ERR_CODES`。
  - 函数：`is_server_error_code()`、`is_token_expired_error_code()`、`is_retryable_error_code()`、`is_relation_invalid_error_code()`、`is_daily_proactive_limit_error_code()` 与 `recall_error_from_api_error()`。
- 响应体与异常错误代码提取工具 `extract_error_code()` 与 `extract_exception_error_code()` 定义在 `botpy.protocol.errors`。
- 平台异步受理成功响应（HTTP `201` 或 `202`）中，`err_code` 为 `304023`（推送消息异步调用成功）或 `304024`（回复消息异步调用成功）时属于正常受理结果（`ACCEPTED_ERR_CODES`）。

## 平台 API 重试策略与重点错误处置

依据 QQ 机器人开放平台 API 调用指南，调用方必须依据 `err_code` 而非 `message` 判断失败原因。仅以下 2 类错误代码允许重试：

- **服务端内部错误（`50000000`–`59999999`）**：采用带随机抖动的指数退避重试，并严格限制最大重试次数。无限重试等异常调用会触发平台接口能力暂停。
- **AccessToken 无效或过期（`40011027`）**：刷新 access token 后重试 1 次。`ApiClient` 在任意 HTTP 状态（包括 `200`、`400`、`401` 与 `403`）下检测到 `40011027` 均会强制刷新令牌并重发 1 次。

对于 `4xxxx` 业务错误代码，即使 HTTP 状态码为 `500`，`ApiClient` 也会跳过重试并直接抛出 `ApiError`。重试发送消息类接口时必须复用同一个 `msg_id` 与 `msg_seq`，以便平台按 `(msg_id, msg_seq)` 去重。

以下重点业务错误代码均不可重试，建议按场景执行对应处理：

| 场景分类 | 错误代码 | 推荐处理方式 |
| --- | --- | --- |
| 关系链失效 | `40011028`（资源或用户、群已注销）、`40054004`（无好友关系）、`40034101`（机器人非群成员）、`40011036`（Query 参数 `user_id` 无效） | 清理本地关系链缓存并停止发送，待关系重新建立后再恢复 |
| 每日主动消息上限 | `40034145`（单用户每日 `1000` 条）、`40034146`（单群每日 `1000` 条） | 检查 `msg_id`、`event_id`、`msg_seq` 传递与异常重试逻辑，降低发送频率或改用被动回复 |
| 用户拒收主动消息 | `40054013`、`40034102`、`40034035` | 停止向该用户推送主动消息 |
| 群主动消息开关未启用 | `40034105` | 等待群主或管理员启用主动消息开关，或改用被动回复 |

## 消息发送失败处理

`Client.send()` 通过 `MessageSendPolicy` 按平台 `err_code` 与网络错误类型执行分类处置。

### 4 类错误处置

| 分类 | 常量表 | 触发场景 | 处置动作 |
| --- | --- | --- | --- |
| `passive_fallback` | `PASSIVE_FALLBACK_CODES` | `msg_id` 或 `event_id` 过期、无效、越权或被动回复超过上限 | 移除 `msg_id`、`event_id`、`msg_seq` 后回退为主动消息重发 1 次 |
| `duplicate` | `DUPLICATE_MESSAGE_CODES` | 消息去重（`40054005`） | 首次发送时更换新的 `msg_seq` 重发 1 次，再次去重则立即抛出异常 |
| `transient` | `TRANSIENT_CODES` 与 `50000000`–`59999999` | 平台服务端内部错误或短时服务异常（例如图片转存失败、查询异常） | 复用原 `msg_id` 与 `msg_seq`，按带抖动的 `3 × 2ⁿ⁻¹` 秒指数退避重发，受总时长上限约束 |
| `unreachable` | `UNREACHABLE_CODES` | 已知不可达或确定性失败（例如非群成员、被禁止发言、内容违规、配额耗尽） | 立即抛出 `ApiError` |

未收录在分类表中的未知错误代码一律按不可重试处理并直接抛出 `ApiError`，防止重复投递。

### 回退主动消息的错误代码

以下错误代码会触发被动回复回退为主动消息：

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
| `40034128` | 被动回复时间或次数超过上限 |

说明：

- 回退仅执行 1 次。若消息本身为主动消息，则直接向上抛出异常。
- 回退为主动消息发送成功后，`ReplyLimiter` 仅在真正以被动回复送达时计入被动次数。

### 消息去重与网络退避

针对 `40054005`（消息被去重）：

1. 首次发送命中时，自动递增 `msg_seq` 并立即重发 1 次。
2. 再次命中时立即抛出 `ApiError`，避免重复发送或错误回退为主动消息。
3. 在网络重试之后命中时同样立即停止并抛出异常，因为前一次请求可能已经送达。

针对 `httpx` 网络超时、连接中断、协议错误与代理错误：

- 默认按 `3`、`6`、`12`、`24` 秒执行指数退避（公式为 `backoff_base × 2ⁿ⁻¹`），单次逻辑发送总时长上限为 `60` 秒。
- 当下一次退避将超出总时长上限，或当前尝试已超出上限时，停止重试并抛出 `MessageSendTimeoutError`。
- 回退主动消息与更换 `msg_seq` 的立即重发同样受 `total_timeout` 与 `max_attempts` 约束。
- 客户端内部状态引发的 `TransportError`（例如 Gateway 未就绪超时 `attempts=0` 或客户端已关闭）直接抛出，跳过退避循环。

网络失败区分 2 种发送确定性：

| 失败类型 | 典型原因 | 处置策略 |
| --- | --- | --- |
| 请求确定未发出 | 连接失败、连接超时、连接池超时 | 主动消息与被动回复均按指数退避重发 |
| 请求已发出但结果未知 | 读超时、连接中断、协议错误 | 被动回复重发，主动消息默认直接抛出异常 |

主动消息缺少 `(msg_id, msg_seq)` 去重保护，因此默认仅重发确定未发出的失败。若业务允许重复投递，可通过 `replay_ambiguous_proactive=True` 启用结果未知时的主动消息重发。

### 自定义 `MessageSendPolicy`

以下示例演示如何调整总超时、退避基数、随机抖动比例与最大尝试次数：

```python
from botpy.protocol import DEFAULT_BACKOFF_JITTER, MessageSendPolicy

client = botpy.Client(
    intents=intents,
    send_policy=MessageSendPolicy(
        total_timeout=60.0,
        backoff_base=3.0,
        backoff_jitter=DEFAULT_BACKOFF_JITTER,
        max_attempts=None,
        replay_ambiguous_proactive=False,
    ),
)
```

说明：

- `Client` 默认启用 `backoff_jitter=0.2`（`DEFAULT_BACKOFF_JITTER`），对退避等待时长施加随机抖动。独立构造 `MessageSendPolicy()` 时 `backoff_jitter` 默认为 `0.0`，并支持传入 `jitter_random` 便于测试固定随机源。

`ApiClient` 与 `MessageSendPolicy` 的分层职责如下表所示：

| 层级 | 职责 |
| --- | --- |
| `ApiClient` | HTTP 层的通用重试，包含幂等方法重试、`401` 与 `40011027` 单次刷新令牌，以及 `429` 或服务端内部错误（`50000000`–`59999999`）带抖动退避 |
| `MessageSendPolicy` | 消息发送业务层的 `err_code` 分类处置、相同 `(msg_id, msg_seq)` 幂等重发与发送总时长控制 |

## 消息撤回异常

调用 `client.recall_message()`、`client.api.recall_group_message()` 或 `client.api.recall_c2c_message()` 时，以下错误代码会被映射为 `MessageRecallError` 的具体子类：

| 错误代码 | 异常类 | `reason` 属性 | 含义 |
| --- | --- | --- | --- |
| `40062003` | `RecallPermissionDeniedError` | `"permission_denied"` | 无权撤回该消息 |
| `40064004` | `RecallWindowExpiredError` | `"window_expired"` | 已超出 2 分钟撤回时限 |
| `40064009` | `MessageRecalledByOtherError` | `"recalled_by_other"` | 消息已被其他成员撤回 |
| `40064010` | `MessageAlreadyRecalledError` | `"already_recalled_by_bot"` | 消息已被机器人自身撤回 |
| `50065001` | `RecallRetryableError` | `"retry_later"` | 平台短时失败，可稍后重试 |

说明：

- 上述子类均继承自 `MessageRecallError(ApiError)`，保留 `code`、`trace_id`、`method`、`url` 等字段，原始 `ApiError` 同时记录在 `original_error` 属性与 `__cause__` 中。
- 其他未列出的错误代码直接抛出原始 `ApiError`。在 `except` 分支中，请将具体撤回异常放在 `ApiError` 之前。

## 标准库日志配置

`botpy` 内部默认使用标准库 `logging`，记录器名称为 `botpy`。导入 `botpy` 或 `botpy.logging` 仅向 `botpy` 根日志记录器挂载 `logging.NullHandler`，保持调用方既有全局日志配置。调用 `Client(...)` 或 `botpy.logging.configure_logging()` 时按需初始化输出处理器。

可以通过 `Client` 参数（或 `LoggingConfig`）与 `botpy.logging.configure_logging()` 调整日志行为：

- `log_config`：接受 `logging.config.dictConfig` 字典，或 `.json`、`.yaml`、`.yml`、`.ini` 配置文件路径。读取 `.yaml` 或 `.yml` 文件时需要安装 `qq-botpy-sdk[yaml]`。
- `log_format` 与 `log_level`：覆盖日志格式与级别。省略时沿用标准库默认级别，保持调用方既有全局日志配置。
- `bot_log`：设为 `True` 保留默认日志传播并允许按配置启用附加处理器，设为 `None` 清理附加处理器，设为 `False` 同时清理附加处理器并关闭 `botpy` 向上传播。
- `ext_handlers`：默认设为 `False`，默认停用文件日志。传入 `True` 时会在当前工作目录按天轮转输出 `botpy.log`（保留 7 天，相对路径在实例化处理器时按当前工作目录解析），也可传入自定义处理器配置字典列表。

## 接入 Loguru

`botpy` 提供 `LoguruHandler` 与 `configure_loguru()` 桥接标准库日志至 Loguru，且 Loguru 为可选依赖。

安装 Loguru：

```bash
pip install loguru
```

### 通过 `Client` 接入

```python
import sys

import botpy
from loguru import logger

logger.remove()
logger.configure(extra={"stdlib_logger": "app"})
logger.add(
    sys.stderr,
    level="INFO",
    enqueue=True,
    backtrace=True,
    diagnose=False,
    format=(
        "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
        "<level>{level: <8}</level> | "
        "<cyan>{extra[stdlib_logger]}</cyan> | <level>{message}</level>"
    ),
)
logger.add(
    "logs/bot-{time:YYYY-MM-DD}.log",
    rotation="00:00",
    retention="14 days",
    compression="zip",
    enqueue=True,
    encoding="utf-8",
)

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    loguru_logger=logger,
)
```

说明：

- 传入 `loguru_logger` 后，`Client` 自动停用默认的 `botpy.log` 文件处理器，防止同一条日志重复写入。
- Loguru 的输出目标、日志级别、轮转周期、保留时长与异步队列均由应用自行控制。

### 多客户端与全局接管

在创建多个客户端或独立使用底层协议对象时，可在启动前统一调用 `botpy.configure_loguru()`：

```python
import logging

import botpy
from botpy.protocol import ApiClient
from loguru import logger

# 仅接管 botpy 日志记录器，且设置 propagate=False
botpy.configure_loguru(logger)

client_a = botpy.Client(intents_a, ext_handlers=False)
client_b = botpy.Client(intents_b, ext_handlers=False)

# 底层协议对象传入标准库子记录器即可统一进入 Loguru
protocol_logger = logging.getLogger("botpy.protocol.custom")
api_client = ApiClient(token_manager, logger=protocol_logger)
```

若需要将所有标准库日志统一转发至 Loguru，可传入 `logger_name=None` 接管根记录器：

```python
botpy.configure_loguru(logger, logger_name=None)
client = botpy.Client(intents, ext_handlers=False)
```

说明：

- 接管根记录器时，请检查 `uvicorn`、`gunicorn` 等外部框架是否安装了独立处理器，避免重复输出。
- 标准库 `extra` 字段会自动绑定至 Loguru 的 `extra` 上下文，原始记录器名称保存在 `stdlib_logger` 字段中。
- `exc_info` 异常堆栈会完整转发至 Loguru，标准库自定义数字级别同样会按数值级别转发。

## 相关

- [消息发送、流式回复与交互](messaging.md)
- [请求频率限制与排队](rate-limits.md)
- [传输层、重连与 Webhook](transport.md)
