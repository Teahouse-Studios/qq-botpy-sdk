# -*- coding: utf-8 -*-
"""消息发送的失败分类与重发策略。

QQ 开放平台的消息发送接口在响应体的 ``err_code`` 字段返回业务错误，
需要依据 ``err_code`` 判断请求是否失败，而非依赖 HTTP 状态码或 ``message``。
该模块将这些错误代码分为 4 类，分别对应以下处理动作。

- ``PASSIVE_FALLBACK_CODES`` 对应被动回复上下文不可用（例如 ``msg_id`` 或 ``event_id`` 过期、越权或事件不支持回复），
  处理时移除 ``msg_id``、``event_id`` 与 ``msg_seq``，回退为主动消息重发。
- ``DUPLICATE_MESSAGE_CODES`` 对应消息去重，首次发送时更换 ``msg_seq`` 重发 1 次，再次去重则直接抛出异常。
- ``TRANSIENT_CODES`` 与 ``50000000`` 至 ``59999999`` 对应服务端内部错误或平台明确提示重试的短时异常，按指数退避重发。
- ``UNREACHABLE_CODES`` 对应已知不可达或需要人工处理的确定性失败（例如非群成员、被禁止发言、无好友关系、用户拒收、
  内容违规或参数错误），立即抛出异常而不重试。

发送总时长受 ``total_timeout``（默认 60 秒）约束，当下次退避将超出总时长上限或单次尝试已超时，
即停止重发并抛出 :class:`MessageSendTimeoutError`。
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any, Awaitable, Callable, Mapping, MutableMapping, Optional

import httpx

from .._internal.logging import get_logger
from .._internal.reply import is_passive_reply_payload
from .errors import ApiError, RateLimitError, TransportError, extract_error_code, is_server_error_code
from .http import _request_was_not_sent, compute_backoff_delay, validate_jitter_ratio

__all__ = [
    "SendErrorCategory",
    "MessageSendPolicy",
    "MessageSendTimeoutError",
    "PASSIVE_FALLBACK_CODES",
    "DUPLICATE_MESSAGE_CODES",
    "TRANSIENT_CODES",
    "UNREACHABLE_CODES",
    "ACCEPTED_ERR_CODES",
    "DOCUMENTED_MESSAGE_CODES",
    "classify_send_error",
    "DEFAULT_TOTAL_TIMEOUT",
    "DEFAULT_BACKOFF_BASE",
    "DEFAULT_BACKOFF_JITTER",
]

DEFAULT_TOTAL_TIMEOUT = 60.0
DEFAULT_BACKOFF_BASE = 3.0
DEFAULT_BACKOFF_JITTER = 0.2

# 仅网络层失败可重试，UnsupportedProtocol 等配置错误不纳入重试范围。
_NETWORK_CAUSE_TYPES = (
    httpx.TimeoutException,
    httpx.NetworkError,
    httpx.ProtocolError,
    httpx.ProxyError,
)

#: 被动回复上下文失效错误代码，移除 msg_id、event_id 与 msg_seq 后回退为主动消息重发。
#: 前半部分为频道消息接口错误代码，后半部分为 v2 群聊与单聊接口错误代码。
PASSIVE_FALLBACK_CODES: Mapping[int, str] = {
    304103: "消息 ID 已过期，无法回复",
    304026: "MSG_ID 回复的消息 ID 错误",
    304027: "MSG_EXPIRE 回复的消息已过期",
    304028: "MSG_PROTECT 非 @ 当前用户的消息不允许回复",
    40034005: "回复消息 msg_id 已过期",
    40034024: "请求参数 msg_id 无效或越权",
    40034025: "请求参数 event_id 无效",
    40034026: "请求参数 event_id 已过期",
    40034027: "该事件不支持回复消息",
    40034031: "回复的 msg_id 被限制回复",
    40034036: "回复的 msg_id 已过期，无法回复",
    40034128: "被动回复时间或次数超过上限",
}

#: 消息去重错误代码，首次发送时更换 msg_seq 重发 1 次，再次去重则直接抛出异常。
DUPLICATE_MESSAGE_CODES: Mapping[int, str] = {
    40034014: "消息被去重，请修改 msg_seq 取值",
    40054005: "消息被去重，请检查请求 msg_seq",
}

#: 服务端内部错误或平台明确提示重试的短时异常错误代码，按指数退避重发。
TRANSIENT_CODES: Mapping[int, str] = {
    304007: "GET_GUILD 查询频道异常",
    304008: "GET_BOT 查询机器人异常",
    304009: "GET_CHENNAL 查询子频道异常",
    304010: "CHANGE_IMAGE_URL 图片转存错误",
    304017: "UPLOAD_IMAGE 图片上传错误",
    304021: "GET_FILE 下载文件错误",
    304029: "CORPUS_ERROR 调用语料服务错误",
    304052: "发送消息设置引导超频",
    40034004: "富媒体信息转存失败（请重试）",
    40034141: "图片转存失败（请重试）",
    40054006: "验证好友关系失败（请重试）",
    50035001: "消息发送异常（请稍后重试）",
    50035002: "查询频道信息失败（请稍后重试）",
    50035003: "消息发送异常（请稍后重试）",
    50035004: "图片处理异常（请稍后重试）",
    50035005: "消息发送异常（请稍后重试）",
    50035006: "消息发送异常（请稍后重试）",
    50055001: "消息发送异常（请稍后重试）",
    50055002: "消息发送异常（请稍后重试）",
    50055003: "消息发送异常（请稍后重试）",
    50055006: "ARK 消息发送异常（请稍后重试）",
    50055007: "流式消息分片发送失败（请重试）",
}

#: 已知不可达或需要人工处理的确定性失败错误代码，遇到后立即抛出异常。
UNREACHABLE_CODES: Mapping[int, str] = {
    22006: "消息类型与内容不匹配",
    50059: "输入类型错误",
    304003: "URL_NOT_ALLOWED URL 未报备",
    304004: "无权限使用该 ARK 模板",
    304005: "EMBED_LIMIT embed 长度超过上限",
    304006: "SERVER_CONFIG 后台配置错误",
    304011: "NO_TEMPLATE 模板不存在",
    304012: "GET_TEMPLATE 获取模板错误",
    304014: "TEMPLATE_PRIVILEGE 没有模板权限",
    304016: "SEND_ERROR 发送消息错误",
    304018: "SESSION_NOT_EXIST 机器人未连接 Gateway",
    304019: "AT_EVERYONE_TIMES @全体成员 次数超过上限",
    304020: "FILE_SIZE 文件大小超过上限",
    304022: "PUSH_TIME 推送消息时间限制",
    304025: "BEAT 消息被打击",
    304030: "CORPUS_NOT_MATCH 语料不匹配",
    304031: "频道私聊已停用",
    304032: "频道私聊不存在",
    304033: "拉取频道私聊错误",
    304034: "不是频道私聊成员",
    304035: "推送消息超过子频道数量限制",
    304036: "无 Markdown 模板权限",
    304037: "没有发送消息按钮组件的权限",
    304038: "消息按钮组件不存在",
    304039: "消息按钮组件解析错误",
    304040: "消息按钮组件消息内容错误",
    304044: "获取消息设置错误",
    304045: "子频道主动消息数频率受限（配额类错误，退避无法恢复）",
    304046: "不允许在此子频道发送主动消息",
    304047: "主动消息推送超过限制的子频道数",
    304048: "不允许在此频道发送主动消息",
    304049: "频道私聊主动消息数频率受限（配额类错误，退避无法恢复）",
    304050: "频道私聊主动消息总量频率受限（配额类错误，退避无法恢复）",
    304051: "消息设置引导请求构造错误",
    304061: "消息内容无效",
    304062: "订阅按钮数量达到上限",
    304064: "订阅消息未授权",
    304080: "文件信息无效",
    305007: "键盘样式参数错误",
    340067: "获取机器人信息失败",
    340069: "消息类型无效",
    40011027: "AccessToken 无效或过期",
    40011028: "请求的资源不存在（用户或群已注销）",
    40011036: "请求 Query 参数无效",
    40034001: "富媒体文件下载失败",
    40034002: "富媒体文件格式不支持",
    40034003: "富媒体文件上传超时",
    40034006: "消息内容违规",
    40034007: "Markdown 参数个数超过上限",
    40034008: "Markdown 参数存在空值",
    40034009: "Markdown 参数包含换行符",
    40034010: "模板参数中不能包含 Markdown 语法",
    40034011: "无效的 Markdown 内容",
    40034012: "不允许发送原生 Markdown",
    40034013: "Markdown 仅支持原生语法与模板二选一",
    40034015: "流式消息 stream.id 参数无效",
    40034016: "流式消息 msg_type 不一致",
    40034017: "流式消息 Markdown 分片必须以换行符结束",
    40034018: "流式消息已结束，无法继续发送",
    40034019: "流式引导已结束，无法继续发送",
    40034020: "同一流式消息发送超过时间上限",
    40034021: "其他流式消息正在发送",
    40034022: "已启动新的流式消息",
    40034023: "消息发送失败，富媒体转存失败",
    40034028: "请求参数不允许包含 URL",
    40034029: "内联键盘行或列超过上限",
    40034030: "消息 content 字段不能为空",
    40034032: "请求参数 file_info 无效",
    40034033: "请求参数 msg_type 无效",
    40034034: "用户今日广告次数已达上限",
    40034035: "单聊主动消息需要用户在机器人资料卡中启用“允许主动发消息”开关",
    40034100: "主动消息发送超过频率限制（配额类错误，退避无法恢复）",
    40034101: "机器人非群成员",
    40034102: "用户已停用主动消息推送",
    40034103: "不允许发送 URL",
    40034105: "群聊主动消息需要群主在群机器人资料卡中启用“机器人主动在群聊内发言”开关",
    40034106: "请求参数有错误",
    40034107: "请求参数有错误",
    40034108: "请求参数有错误",
    40034109: "请求参数有错误",
    40034110: "请求参数有错误",
    40034111: "主动消息在静默时段禁止推送",
    40034112: "频道不存在",
    40034113: "@ 次数超过上限",
    40034114: "无权在当前子频道发送消息",
    40034115: "频道处于禁止发言状态",
    40034116: "消息过长",
    40034117: "消息发送失败",
    40034119: "消息发送失败，请求参数错误",
    40034122: "召回消息已达区间上限",
    40034123: "不支持召回消息",
    40034124: "Markdown 消息参数错误",
    40034125: "请求参数 keyboard.id 不存在",
    40034126: "无 ARK 模板权限",
    40034127: "无 Markdown 模板权限",
    40034130: "子频道主动消息数频率受限（配额类错误，退避无法恢复）",
    40034131: "频道私聊主动消息数频率受限（配额类错误，退避无法恢复）",
    40034132: "不允许在此子频道发送主动消息",
    40034133: "消息发送超过频率限制",
    40034134: "不允许在此频道发送主动消息",
    40034135: "消息内容不能为空",
    40034136: "发送失败，重复消息",
    40034137: "频道私聊不存在",
    40034138: "引用消息越权",
    40034139: "推送消息数量达到频道上限",
    40034140: "订阅消息发送次数超过上限",
    40034142: "@全体成员 次数超过上限",
    40034143: "@全体成员 需要管理员权限",
    40034144: "开发者未授权 @全体成员",
    40034145: "主动消息达到单用户每日发送上限",
    40034146: "主动消息达到单群每日发送上限",
    40054002: "机器人已被禁止发言",
    40054003: "机器人不是群成员",
    40054004: "无好友关系",
    40054007: "消息长度超过上限",
    40054008: "群处于禁止发言状态",
    40054009: "无 @all 权限",
    40054010: "不允许发送 URL",
    40054011: "ARK JSON 格式无效",
    40054012: "消息发送失败",
    40054013: "用户拒收消息",
    40054014: "流式消息分片过长，请拆分发送",
    40054015: "流式消息分片数超过上限",
    40054016: "机器人已下线",
    40054017: "消息内容被拦截",
    40054018: "消息过长或异常",
    40111001: "流式消息已发送内容前缀不可修改",
    40111002: "分片索引错误，同一 stream_msg_id 下 index 必须递增",
    40111003: "流式消息请求参数不能为空",
    40113001: "请求参数 stream_msg_id 不存在",
    40113002: "请求参数 index 必须递增",
    40113003: "已提交的消息内容不可修改",
    40113004: "流式消息分片发送过快",
}

#: 异步受理或提交安全审核成功的 err_code，按成功处理。
ACCEPTED_ERR_CODES = frozenset({304023, 304024, 40034120})

#: 已收录的全部消息发送错误代码集合，用于覆盖率核对。
DOCUMENTED_MESSAGE_CODES = frozenset(
    set(PASSIVE_FALLBACK_CODES) | set(DUPLICATE_MESSAGE_CODES) | set(TRANSIENT_CODES) | set(UNREACHABLE_CODES)
)


class SendErrorCategory:
    """错误代码分类常量。"""

    PASSIVE_FALLBACK = "passive_fallback"
    DUPLICATE = "duplicate"
    TRANSIENT = "transient"
    UNREACHABLE = "unreachable"
    UNKNOWN = "unknown"


def classify_send_error(code: Optional[int]) -> str:
    """将平台错误代码映射到处理分类，未收录且非服务端内部错误代码按不可重试处理。"""

    if code is None:
        return SendErrorCategory.UNKNOWN
    if code in DUPLICATE_MESSAGE_CODES:
        return SendErrorCategory.DUPLICATE
    if code in PASSIVE_FALLBACK_CODES:
        return SendErrorCategory.PASSIVE_FALLBACK
    if code in TRANSIENT_CODES or is_server_error_code(code):
        return SendErrorCategory.TRANSIENT
    if code in UNREACHABLE_CODES:
        return SendErrorCategory.UNREACHABLE
    return SendErrorCategory.UNKNOWN


def describe_send_error(code: Optional[int]) -> str:
    """返回错误代码对应的说明文本，用于拼接可读的异常信息。"""

    if code is None:
        return ""
    for table in (DUPLICATE_MESSAGE_CODES, PASSIVE_FALLBACK_CODES, TRANSIENT_CODES, UNREACHABLE_CODES):
        if code in table:
            return table[code]
    if is_server_error_code(code):
        return "服务端内部错误（可重试）"
    return ""


class MessageSendTimeoutError(TransportError):
    """消息发送在总时长上限内未能完成时抛出的异常。"""

    def __init__(
        self,
        message: str,
        *,
        attempts: int,
        elapsed: float,
        timeout: float,
        cause: Optional[BaseException] = None,
        last_code: Optional[int] = None,
    ) -> None:
        super().__init__(message, cause=cause, attempts=attempts)
        self.elapsed = elapsed
        self.timeout = timeout
        self.last_code = last_code

    def __str__(self) -> str:
        return f"{self.message} (attempts={self.attempts}, elapsed={self.elapsed:.1f}s, timeout={self.timeout:g}s)"


class MessageSendPolicy:
    """依据平台错误代码执行回退主动发送、更换序号、指数退避重发或立即抛出异常。

    :param total_timeout: 单次逻辑发送的总时长上限（秒），默认 60 秒。
    :param backoff_base: 指数退避基数（秒），默认 3 秒，第 n 次重发等待 ``base * 2 ** (n - 1)``。
    :param backoff_jitter: 附加随机抖动比例，取值范围为 0 到 1。
    :param jitter_random: 生成 0 到 1 之间浮点数的随机函数，默认 ``random.random``。
    :param max_attempts: 可选的尝试次数上限，为 ``None`` 时仅受总时长约束。
    :param replay_ambiguous_proactive: 主动消息在请求已发出但结果未知的网络失败后是否退避重发。
        默认为 ``False``，避免无去重保护的主动消息重复投递。被动回复具备 ``msg_id`` 去重保护，始终可重发。
    :param clock: 单调时钟函数，便于测试注入。
    :param sleep: 异步等待函数，便于测试注入。
    :param logger: 可选日志记录器，默认使用 ``botpy.protocol.send_policy``。
    """

    def __init__(
        self,
        *,
        total_timeout: float = DEFAULT_TOTAL_TIMEOUT,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        backoff_jitter: float = 0.0,
        jitter_random: Callable[[], float] = random.random,
        max_attempts: Optional[int] = None,
        replay_ambiguous_proactive: bool = False,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        if total_timeout <= 0:
            raise ValueError("total_timeout 必须大于 0")
        if backoff_base <= 0:
            raise ValueError("backoff_base 必须大于 0")
        self.backoff_jitter = validate_jitter_ratio(backoff_jitter, "backoff_jitter")
        if not callable(jitter_random):
            raise TypeError("jitter_random 必须为可调用对象")
        if max_attempts is not None and (isinstance(max_attempts, bool) or max_attempts <= 0):
            raise ValueError("max_attempts 必须为正整数或 None")
        self.total_timeout = float(total_timeout)
        self.backoff_base = float(backoff_base)
        self._jitter_random = jitter_random
        self.max_attempts = max_attempts
        self.replay_ambiguous_proactive = bool(replay_ambiguous_proactive)
        self._clock = clock
        self._sleep = sleep
        self._logger = logger or get_logger("botpy.protocol.send_policy")

    def backoff_delay(self, retry_index: int) -> float:
        """计算第 ``retry_index`` 次重发前的等待秒数，配置抖动比例时附加随机抖动。

        :param retry_index: 从 0 开始的重发索引。
        :return: 本次重发前需要等待的秒数。
        """

        if retry_index < 0:
            raise ValueError("retry_index 不能为负数")
        return compute_backoff_delay(
            self.backoff_base,
            retry_index,
            jitter=self.backoff_jitter,
            jitter_random=self._jitter_random,
        )

    async def execute(
        self,
        payload: MutableMapping[str, Any],
        attempt: Callable[[MutableMapping[str, Any]], Awaitable[Any]],
        *,
        next_sequence: Optional[Callable[[MutableMapping[str, Any]], Optional[int]]] = None,
    ) -> Any:
        """执行 1 次逻辑发送，按需改写 ``payload`` 并重发。

        ``payload`` 会被原地修改，回退主动消息时删除 ``msg_id``、``event_id`` 与 ``msg_seq``，
        去重重发时替换 ``msg_seq``，调用方可直接记录最终发出的内容。

        :param payload: 本次消息的请求体。
        :param attempt: 单次发送回调，返回平台响应，失败时抛出 :class:`ApiError` 或 :class:`TransportError`。
        :param next_sequence: 可选回调，返回新的 ``msg_seq``。返回 ``None`` 表示无法更换序号，此时去重错误直接抛出。
        :return: 平台受理本次发送后的响应对象。
        """

        started = self._clock()
        deadline = started + self.total_timeout
        attempts = 0
        retry_index = 0
        sequence_bumped = False
        last_error: Optional[BaseException] = None
        last_code: Optional[int] = None

        while True:
            attempts += 1
            try:
                result = await attempt(payload)
                code = self._business_error_code(result)
                if code is None:
                    if self._clock() > deadline:
                        self._logger.warning(
                            "[botpy] 消息发送耗时 %.1f 秒，超过 %.0f 秒总时长上限，但平台已受理本次发送",
                            self._clock() - started,
                            self.total_timeout,
                        )
                    return result
                # 2xx 响应体携带非 0 业务 err_code 时按失败流程处理。
                trace_id = result.get("trace_id") if isinstance(result, Mapping) else None
                last_error = ApiError(
                    describe_send_error(code) or "消息发送失败",
                    code=code,
                    trace_id=trace_id if isinstance(trace_id, str) and trace_id else None,
                    response=result,
                )
                last_code = code
                category = classify_send_error(code)
            except ApiError as error:
                last_error = error
                last_code = error.code
                category = classify_send_error(error.code)
                if category is SendErrorCategory.UNKNOWN and self._is_rate_limited(error):
                    # HTTP 429 通常不带 err_code，按频率限制类错误退避重发。
                    category = SendErrorCategory.TRANSIENT
            except (asyncio.TimeoutError, httpx.HTTPError) as error:
                # 处理未经 SDK 包装的网络层异常。
                last_error = error
                last_code = None
                category = SendErrorCategory.TRANSIENT if self._retryable_transport_failure(error, payload) else None
            except TransportError as error:
                last_error = error
                last_code = None
                category = SendErrorCategory.TRANSIENT if self._retryable_transport_failure(error, payload) else None

            if category is None:
                # 不可重发的网络或客户端状态错误直接交由调用方处理。
                raise last_error

            if category is SendErrorCategory.PASSIVE_FALLBACK:
                if payload.get("msg_id") or payload.get("event_id"):
                    self._ensure_budget(attempts, started, deadline, last_error, last_code)
                    self._logger.info(
                        "[botpy] 被动回复上下文已失效（err_code=%s，%s），回退为主动消息重发",
                        last_code,
                        describe_send_error(last_code),
                    )
                    payload.pop("msg_id", None)
                    payload.pop("event_id", None)
                    payload.pop("msg_seq", None)
                    continue
                # 当前已为主动消息，没有可回退的上下文。
                raise last_error

            if category is SendErrorCategory.DUPLICATE:
                if attempts == 1 and not sequence_bumped and payload.get("msg_id") and next_sequence is not None:
                    sequence = next_sequence(payload)
                    if sequence is not None:
                        self._ensure_budget(attempts, started, deadline, last_error, last_code)
                        self._logger.info(
                            "[botpy] 消息触发去重（err_code=%s），更换 msg_seq=%s 重发 1 次",
                            last_code,
                            sequence,
                        )
                        payload["msg_seq"] = sequence
                        sequence_bumped = True
                        continue
                self._logger.warning(
                    "[botpy] 消息触发去重（err_code=%s）且无法更换 msg_seq，消息可能已发出但消息 ID 未知",
                    last_code,
                )
                raise last_error

            if category is not SendErrorCategory.TRANSIENT:
                raise last_error

            if self.max_attempts is not None and attempts >= self.max_attempts:
                raise self._timeout_error(last_error, last_code, attempts, started, deadline)
            await self._backoff(retry_index, attempts, started, deadline, last_error, last_code)
            retry_index += 1

    @staticmethod
    def _business_error_code(result: Any) -> Optional[int]:
        code = extract_error_code(result)
        if code is None or code == 0 or code in ACCEPTED_ERR_CODES:
            return None
        return code

    @staticmethod
    def _is_rate_limited(error: ApiError) -> bool:
        return isinstance(error, RateLimitError) or error.status == 429

    def _retryable_transport_failure(self, error: BaseException, payload: Mapping[str, Any]) -> bool:
        underlying: BaseException = error
        if isinstance(error, TransportError):
            # SDK 自身状态导致的未发送错误（例如 Gateway 未就绪、重试被中止、客户端已关闭）不重发。
            if error.attempts == 0:
                return False
            if error.cause is not None:
                underlying = error.cause

        if not (isinstance(underlying, asyncio.TimeoutError) or isinstance(underlying, _NETWORK_CAUSE_TYPES)):
            return False
        # 确定未发出的请求均可重发，结果未知的请求默认仅被动回复重发以避免主动消息重复投递。
        if _request_was_not_sent(underlying):
            return True
        return self.replay_ambiguous_proactive or is_passive_reply_payload(payload)

    def _ensure_budget(
        self,
        attempts: int,
        started: float,
        deadline: float,
        last_error: Optional[BaseException],
        last_code: Optional[int],
    ) -> None:
        # 回退主动发送或更换 msg_seq 等立即重发同样受次数与总时长上限约束。
        if self.max_attempts is not None and attempts >= self.max_attempts:
            raise self._timeout_error(last_error, last_code, attempts, started, deadline)
        if self._clock() >= deadline:
            raise self._timeout_error(last_error, last_code, attempts, started, deadline)

    async def _backoff(
        self,
        retry_index: int,
        attempts: int,
        started: float,
        deadline: float,
        last_error: BaseException,
        last_code: Optional[int],
    ) -> None:
        delay = self.backoff_delay(retry_index)
        now = self._clock()
        if now >= deadline or now + delay > deadline:
            raise self._timeout_error(last_error, last_code, attempts, started, deadline)
        self._logger.info(
            "[botpy] 消息发送失败：%s，%.0f 秒后重发（第 %s 次尝试）",
            self._describe_failure(last_code, last_error),
            delay,
            attempts + 1,
        )
        await self._sleep(delay)

    def _timeout_error(
        self,
        last_error: Optional[BaseException],
        last_code: Optional[int],
        attempts: int,
        started: float,
        deadline: float,
    ) -> MessageSendTimeoutError:
        elapsed = max(0.0, self._clock() - started)
        detail = self._describe_failure(last_code, last_error)
        return MessageSendTimeoutError(
            f"消息发送在 {self.total_timeout:g} 秒内未成功，最后一次失败为 {detail}",
            attempts=attempts,
            elapsed=elapsed,
            timeout=self.total_timeout,
            cause=last_error,
            last_code=last_code,
        )

    @staticmethod
    def _describe_failure(last_code: Optional[int], last_error: Optional[BaseException]) -> str:
        if last_code is not None:
            description = describe_send_error(last_code)
            return f"err_code={last_code} {description}".strip()
        if isinstance(last_error, ApiError) and last_error.status is not None:
            return f"HTTP {last_error.status}"
        if last_error is None:
            return "未知错误"
        return type(last_error).__name__
