# -*- coding: utf-8 -*-
from typing import Any, Mapping, Optional

from .._internal.errors import extract_error_code, extract_exception_error_code

# 开放平台可重试服务端内部错误代码区间。
SERVER_ERROR_CODE_MIN = 50000000
SERVER_ERROR_CODE_MAX = 59999999
# AccessToken 无效或过期错误代码，需要刷新登录信息后重试。
TOKEN_EXPIRED_ERR_CODE = 40011027
# 关系链失效类错误代码集合，调用方应清理本机缓存的关系链并停止发送。
RELATION_INVALID_ERR_CODES = frozenset({40011028, 40054004, 40034101, 40011036})
# 单用户或单群每日主动消息达到 1000 条上限的错误代码集合。
DAILY_PROACTIVE_LIMIT_ERR_CODES = frozenset({40034145, 40034146})
# 用户停用主动消息推送触发的错误代码集合。
USER_REJECTED_ERR_CODES = frozenset({40054013})
# 群聊主动消息开关未启用触发的错误代码集合。
PROACTIVE_DISABLED_ERR_CODES = frozenset({40034105})


def is_server_error_code(code: Optional[int]) -> bool:
    """判断错误代码是否位于平台可重试的服务端内部错误区间。

    :param code: 平台返回的 ``err_code``。
    :return: 位于 50000000 至 59999999 区间时返回 ``True``。
    """

    return (
        isinstance(code, int) and not isinstance(code, bool) and SERVER_ERROR_CODE_MIN <= code <= SERVER_ERROR_CODE_MAX
    )


def is_token_expired_error_code(code: Optional[int]) -> bool:
    """判断错误代码是否为 AccessToken 无效或过期（40011027）。

    :param code: 平台返回的 ``err_code``。
    :return: 为 40011027 时返回 ``True``。
    """

    return isinstance(code, int) and not isinstance(code, bool) and code == TOKEN_EXPIRED_ERR_CODE


def is_retryable_error_code(code: Optional[int]) -> bool:
    """依据 API 调用指南判断错误代码是否允许重试。

    仅 50000000 至 59999999 的服务端内部错误以及 40011027 令牌过期错误允许重试。

    :param code: 平台返回的 ``err_code``。
    :return: 允许重试时返回 ``True``。
    """

    return is_server_error_code(code) or is_token_expired_error_code(code)


def is_relation_invalid_error_code(code: Optional[int]) -> bool:
    """判断错误代码是否属于关系链失效场景。

    :param code: 平台返回的 ``err_code``。
    :return: 属于 40011028、40054004、40034101 或 40011036 时返回 ``True``。
    """

    return isinstance(code, int) and not isinstance(code, bool) and code in RELATION_INVALID_ERR_CODES


def is_daily_proactive_limit_error_code(code: Optional[int]) -> bool:
    """判断错误代码是否属于主动消息达到单用户或单群每日上限场景。

    :param code: 平台返回的 ``err_code``。
    :return: 属于 40034145 或 40034146 时返回 ``True``。
    """

    return isinstance(code, int) and not isinstance(code, bool) and code in DAILY_PROACTIVE_LIMIT_ERR_CODES


class BotPyError(RuntimeError):
    """所有新版 botpy 异常的基类。"""


class ApiError(BotPyError):
    """QQ OpenAPI 返回的结构化错误。"""

    def __init__(
        self,
        message: str,
        *,
        status: Optional[int] = None,
        code: Optional[int] = None,
        trace_id: Optional[str] = None,
        method: Optional[str] = None,
        url: Optional[str] = None,
        response: Any = None,
        retry_after: Optional[float] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.trace_id = trace_id
        self.method = method
        self.url = url
        self.response = response
        self.retry_after = retry_after

    @property
    def is_server_error(self) -> bool:
        """当前错误是否为可重试的服务端内部错误（50000000 至 59999999）。"""

        return is_server_error_code(self.code)

    @property
    def is_token_expired(self) -> bool:
        """当前错误是否为 AccessToken 无效或过期（40011027）。"""

        return is_token_expired_error_code(self.code)

    @property
    def is_retryable(self) -> bool:
        """当前错误是否符合 API 调用指南定义的可重试条件。"""

        return is_retryable_error_code(self.code)

    @property
    def is_relation_invalid(self) -> bool:
        """当前错误是否属于关系链失效场景。"""

        return is_relation_invalid_error_code(self.code)

    @property
    def is_daily_proactive_limit(self) -> bool:
        """当前错误是否属于主动消息每日上限场景。"""

        return is_daily_proactive_limit_error_code(self.code)

    def __str__(self) -> str:
        context = []
        if self.status is not None:
            context.append(f"status={self.status}")
        if self.code is not None:
            context.append(f"code={self.code}")
        if self.trace_id:
            context.append(f"trace_id={self.trace_id}")
        suffix = f" ({', '.join(context)})" if context else ""
        return f"{self.message}{suffix}"

    @classmethod
    def from_response(
        cls,
        *,
        status: int,
        payload: Any,
        trace_id: Optional[str],
        method: str,
        url: str,
        retry_after: Optional[float] = None,
    ) -> "ApiError":
        message = str(payload)
        code = None
        if isinstance(payload, Mapping):
            raw_message = payload.get("message") or payload.get("msg")
            if raw_message is not None:
                message = str(raw_message)
            code = extract_error_code(payload)
            if not trace_id:
                raw_trace_id = payload.get("trace_id")
                if isinstance(raw_trace_id, str) and raw_trace_id:
                    trace_id = raw_trace_id

        error_type = cls
        if status in (401, 403) or is_token_expired_error_code(code):
            error_type = AuthenticationError
        elif status == 429:
            error_type = RateLimitError
        elif status in (400, 422):
            error_type = BadRequestError
        return error_type(
            message,
            status=status,
            code=code,
            trace_id=trace_id,
            method=method,
            url=url,
            response=payload,
            retry_after=retry_after,
        )


class BadRequestError(ApiError):
    """请求参数无效或服务端拒绝处理（HTTP 400 或 422）。"""


class AuthenticationError(ApiError):
    """认证信息无效或权限不足。"""


class RateLimitError(ApiError):
    """请求触发平台频率限制。"""


class MessageRecallError(ApiError):
    """撤回消息失败，通过 ``reason`` 提供固定的失败原因分类。"""

    reason = "recall_failed"

    def __init__(
        self,
        message: str,
        *,
        status: Optional[int] = None,
        code: Optional[int] = None,
        trace_id: Optional[str] = None,
        method: Optional[str] = None,
        url: Optional[str] = None,
        response: Any = None,
        retry_after: Optional[float] = None,
        original_error: Optional[ApiError] = None,
    ) -> None:
        super().__init__(
            message,
            status=status,
            code=code,
            trace_id=trace_id,
            method=method,
            url=url,
            response=response,
            retry_after=retry_after,
        )
        self.original_error = original_error


class RecallPermissionDeniedError(MessageRecallError):
    """无撤回权限（错误代码 40062003、40064007 或 40064008）。

    例如机器人非群管理员、机器人未启用撤回权限或群主未授权撤回他人消息。
    """

    reason = "permission_denied"


class RecallWindowExpiredError(MessageRecallError):
    """已超出消息撤回时限（错误代码 40064004），消息发送已超过 2 分钟。"""

    reason = "window_expired"


class MessageRecalledByOtherError(MessageRecallError):
    """消息已被其他成员撤回（错误代码 40064009 或 40064011）。"""

    reason = "recalled_by_other"


class MessageAlreadyRecalledError(MessageRecallError):
    """消息已被当前机器人撤回，无法重复撤回（群聊错误代码 40064010）。"""

    reason = "already_recalled_by_bot"


class RecallRetryableError(MessageRecallError):
    """平台撤回消息失败，可稍后重试（群聊错误代码 50065001）。"""

    reason = "retry_later"


_RECALL_ERROR_TYPES = {
    40062003: RecallPermissionDeniedError,
    40064004: RecallWindowExpiredError,
    40064007: RecallPermissionDeniedError,
    40064008: RecallPermissionDeniedError,
    40064009: MessageRecalledByOtherError,
    40064010: MessageAlreadyRecalledError,
    40064011: MessageRecalledByOtherError,
    50065001: RecallRetryableError,
}


def recall_error_from_api_error(error: ApiError) -> ApiError:
    """按平台错误代码将撤回失败转换为对应的 :class:`MessageRecallError`。

    未识别的错误代码保持原异常返回。
    """

    if isinstance(error, MessageRecallError):
        return error
    code = extract_exception_error_code(error)
    error_type = _RECALL_ERROR_TYPES.get(code)
    if error_type is None:
        return error
    return error_type(
        error.message,
        status=error.status,
        code=code,
        trace_id=error.trace_id,
        method=error.method,
        url=error.url,
        response=error.response,
        retry_after=error.retry_after,
        original_error=error,
    )


class TransportError(BotPyError):
    """网络连接、超时或传输层错误。"""

    def __init__(
        self,
        message: str,
        *,
        method: Optional[str] = None,
        url: Optional[str] = None,
        cause: Optional[BaseException] = None,
        attempts: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.method = method
        self.url = url
        self.cause = cause
        self.attempts = attempts

    def __str__(self) -> str:
        context = []
        if self.cause is not None:
            context.append(f"cause={type(self.cause).__name__}")
        if self.attempts is not None:
            context.append(f"attempts={self.attempts}")
        suffix = f" ({', '.join(context)})" if context else ""
        return f"{self.message}{suffix}"


class UploadDailyLimitExceededError(BotPyError):
    """分片上传准备阶段触发平台每日上传额度限制。"""

    def __init__(self, file_path: str, file_size: int, message: str) -> None:
        super().__init__(message)
        self.file_path = file_path
        self.file_size = file_size


class MediaImageQuotaExceededError(BotPyError):
    """素材图片数量超过平台上限且自动释放未能腾出空间时抛出。

    ``total`` 为清理前查询到的有效图片总数，``deleted`` 为本次清理实际删除的数量，
    ``max_rounds`` 为策略配置的最大释放轮数。
    """

    def __init__(
        self,
        message: str,
        *,
        total: Optional[int] = None,
        deleted: int = 0,
        max_rounds: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.total = total
        self.deleted = deleted
        self.max_rounds = max_rounds


__all__ = (
    "ApiError",
    "AuthenticationError",
    "BadRequestError",
    "BotPyError",
    "DAILY_PROACTIVE_LIMIT_ERR_CODES",
    "MediaImageQuotaExceededError",
    "MessageAlreadyRecalledError",
    "MessageRecallError",
    "MessageRecalledByOtherError",
    "PROACTIVE_DISABLED_ERR_CODES",
    "RELATION_INVALID_ERR_CODES",
    "RateLimitError",
    "RecallPermissionDeniedError",
    "RecallRetryableError",
    "RecallWindowExpiredError",
    "SERVER_ERROR_CODE_MAX",
    "SERVER_ERROR_CODE_MIN",
    "TOKEN_EXPIRED_ERR_CODE",
    "TransportError",
    "USER_REJECTED_ERR_CODES",
    "UploadDailyLimitExceededError",
    "extract_error_code",
    "extract_exception_error_code",
    "is_daily_proactive_limit_error_code",
    "is_relation_invalid_error_code",
    "is_retryable_error_code",
    "is_server_error_code",
    "is_token_expired_error_code",
    "recall_error_from_api_error",
)
