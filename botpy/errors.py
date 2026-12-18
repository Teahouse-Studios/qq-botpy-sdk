# -*- coding: utf-8 -*-
"""向后兼容的异常名称。

结构化异常定义在 :mod:`botpy.protocol.errors` 中，该模块保留既有异常名称以维持调用方兼容。
"""

from typing import Any, Optional

from .protocol.errors import (
    DAILY_PROACTIVE_LIMIT_ERR_CODES,
    PROACTIVE_DISABLED_ERR_CODES,
    RELATION_INVALID_ERR_CODES,
    SERVER_ERROR_CODE_MAX,
    SERVER_ERROR_CODE_MIN,
    TOKEN_EXPIRED_ERR_CODE,
    USER_REJECTED_ERR_CODES,
    ApiError,
    AuthenticationError,
    BadRequestError,
    BotPyError,
    MediaImageQuotaExceededError,
    MessageAlreadyRecalledError,
    MessageRecallError,
    MessageRecalledByOtherError,
    RateLimitError,
    RecallPermissionDeniedError,
    RecallRetryableError,
    RecallWindowExpiredError,
    TransportError,
    UploadDailyLimitExceededError,
    is_daily_proactive_limit_error_code,
    is_relation_invalid_error_code,
    is_retryable_error_code,
    is_server_error_code,
    is_token_expired_error_code,
    recall_error_from_api_error,
)


class _LegacyErrorMixin:
    default_status: Optional[int] = None

    def __init__(
        self,
        msg: str,
        *,
        status: Optional[int] = None,
        code: Optional[int] = None,
        trace_id: Optional[str] = None,
        method: Optional[str] = None,
        url: Optional[str] = None,
        response: Any = None,
        retry_after: Optional[float] = None,
    ) -> None:
        self.msgs = msg
        super().__init__(
            msg,
            status=self.default_status if status is None else status,
            code=code,
            trace_id=trace_id,
            method=method,
            url=url,
            response=response,
            retry_after=retry_after,
        )

    def __str__(self) -> str:
        return self.msgs


class _LegacyApiError(_LegacyErrorMixin, ApiError):
    pass


class AuthenticationFailedError(_LegacyErrorMixin, AuthenticationError):
    """HTTP 401 兼容异常类，新代码建议捕获 :class:`AuthenticationError`。"""

    default_status = 401


class NotFoundError(_LegacyApiError):
    default_status = 404


class MethodNotAllowedError(_LegacyApiError):
    default_status = 405


class SequenceNumberError(_LegacyErrorMixin, RateLimitError):
    """HTTP 429 兼容异常类，新代码建议捕获 :class:`RateLimitError`。"""

    default_status = 429


class ServerError(_LegacyApiError):
    """HTTP 5xx 服务端异常类。"""

    default_status = 500


class ForbiddenError(_LegacyErrorMixin, AuthenticationError):
    """HTTP 403 兼容异常类，新代码建议捕获 :class:`AuthenticationError`。"""

    default_status = 403


HttpErrorDict = {
    400: BadRequestError,
    401: AuthenticationFailedError,
    403: ForbiddenError,
    404: NotFoundError,
    405: MethodNotAllowedError,
    422: BadRequestError,
    429: SequenceNumberError,
    500: ServerError,
    502: ServerError,
    503: ServerError,
    504: ServerError,
}


def map_http_error(error: ApiError) -> ApiError:
    """将传输层 :class:`ApiError` 映射为兼容的 HTTP 状态异常，避免冗余重复包装。

    :param error: ``ApiClient`` 抛出的结构化接口异常。
    :return: 对应状态码的异常实例，原异常已符合目标类型时直接返回原对象。
    """

    if isinstance(error, AuthenticationError):
        if error.status == 401 and not isinstance(error, AuthenticationFailedError):
            return AuthenticationFailedError(
                error.message,
                status=error.status,
                code=error.code,
                trace_id=error.trace_id,
                method=error.method,
                url=error.url,
                response=error.response,
                retry_after=error.retry_after,
            )
        if error.status == 403 and not isinstance(error, ForbiddenError):
            return ForbiddenError(
                error.message,
                status=error.status,
                code=error.code,
                trace_id=error.trace_id,
                method=error.method,
                url=error.url,
                response=error.response,
                retry_after=error.retry_after,
            )
        return error

    exception_type = HttpErrorDict.get(error.status) if error.status is not None else None
    if exception_type is None:
        if error.status is not None and error.status >= 500:
            exception_type = ServerError
        else:
            return error

    if isinstance(error, exception_type):
        return error
    return exception_type(
        error.message,
        status=error.status,
        code=error.code,
        trace_id=error.trace_id,
        method=error.method,
        url=error.url,
        response=error.response,
        retry_after=error.retry_after,
    )


__all__ = (
    "ApiError",
    "AuthenticationError",
    "AuthenticationFailedError",
    "BadRequestError",
    "BotPyError",
    "DAILY_PROACTIVE_LIMIT_ERR_CODES",
    "ForbiddenError",
    "HttpErrorDict",
    "MediaImageQuotaExceededError",
    "MessageAlreadyRecalledError",
    "MessageRecallError",
    "MessageRecalledByOtherError",
    "MethodNotAllowedError",
    "NotFoundError",
    "PROACTIVE_DISABLED_ERR_CODES",
    "RELATION_INVALID_ERR_CODES",
    "RateLimitError",
    "RecallPermissionDeniedError",
    "RecallRetryableError",
    "RecallWindowExpiredError",
    "SERVER_ERROR_CODE_MAX",
    "SERVER_ERROR_CODE_MIN",
    "SequenceNumberError",
    "ServerError",
    "TOKEN_EXPIRED_ERR_CODE",
    "TransportError",
    "USER_REJECTED_ERR_CODES",
    "UploadDailyLimitExceededError",
    "is_daily_proactive_limit_error_code",
    "is_relation_invalid_error_code",
    "is_retryable_error_code",
    "is_server_error_code",
    "is_token_expired_error_code",
    "map_http_error",
    "recall_error_from_api_error",
)
