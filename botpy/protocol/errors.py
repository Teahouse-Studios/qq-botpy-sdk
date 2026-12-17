from typing import Any, Mapping, Optional


def extract_error_code(payload: Any) -> Optional[int]:
    """从响应体中取出平台错误码。

    开放平台在失败响应里返回的是 ``err_code``（文档明确要求「根据 ``err_code``
    判断请求是否失败」），部分旧接口/网关还会返回 ``code``；两者都接受，
    ``err_code`` 优先。
    """

    if not isinstance(payload, Mapping):
        return None
    for key in ("err_code", "code"):
        raw_code = payload.get(key)
        if isinstance(raw_code, bool):
            continue
        if isinstance(raw_code, int):
            return raw_code
        if isinstance(raw_code, str) and raw_code.lstrip("-").isdigit():
            return int(raw_code)
    return None


def extract_exception_error_code(exc: BaseException) -> Optional[int]:
    """从异常对象上取出平台错误码。

    新版异常把错误码放在 ``code`` 上，个别旧异常只保留原始响应体；两种都看。
    """

    code = getattr(exc, "code", None)
    if isinstance(code, bool):
        code = None
    if isinstance(code, int):
        return code
    if isinstance(code, str) and code.lstrip("-").isdigit():
        return int(code)
    return extract_error_code(getattr(exc, "response", None))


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

        error_type = RateLimitError if status == 429 else cls
        if status in (401, 403):
            error_type = AuthenticationError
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


class AuthenticationError(ApiError):
    """认证信息无效或权限不足。"""


class RateLimitError(ApiError):
    """请求被平台限流。"""


class MessageRecallError(ApiError):
    """撤回消息失败。``reason`` 提供稳定的失败原因分类。"""

    reason = "recall_failed"


class RecallPermissionDeniedError(MessageRecallError):
    """无撤回权限（群聊错误码 40062003）：机器人不是群管理员，且消息不是自己发送的。"""

    reason = "permission_denied"


class RecallWindowExpiredError(MessageRecallError):
    """已超出消息撤回时限（错误码 40064004）：消息发送超过 2 分钟。"""

    reason = "window_expired"


class MessageRecalledByOtherError(MessageRecallError):
    """消息已被其他成员撤回（群聊错误码 40064009）。"""

    reason = "recalled_by_other"


class MessageAlreadyRecalledError(MessageRecallError):
    """消息已被本机器人撤回过，无法重复撤回（群聊错误码 40064010）。"""

    reason = "already_recalled_by_bot"


class RecallRetryableError(MessageRecallError):
    """平台侧消息撤回失败，可稍后重试（群聊错误码 50065001）。"""

    reason = "retry_later"


_RECALL_ERROR_TYPES = {
    40062003: RecallPermissionDeniedError,
    40064004: RecallWindowExpiredError,
    40064009: MessageRecalledByOtherError,
    40064010: MessageAlreadyRecalledError,
    50065001: RecallRetryableError,
}


def recall_error_from_api_error(error: ApiError) -> ApiError:
    """按平台错误码把撤回失败转换为具体的 :class:`MessageRecallError`。

    未识别的错误码原样返回，调用方抛出的仍是原异常。
    """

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
    """素材图片数量超过平台上限，且自动释放没能腾出空间。

    ``total`` 是清理前查询到的有效图片总数；``deleted`` 是本次清理实际删掉的数量；
    ``max_rounds`` 是策略里配置的最大释放轮数（用于定位是策略太保守还是确实删不动）。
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
