from typing import Any, Mapping, Optional


def _parse_int_code(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value:
        if value.isdigit():
            return int(value)
        if value.startswith("-") and len(value) > 1 and value[1:].isdigit():
            return int(value)
    return None


def extract_error_code(payload: Any) -> Optional[int]:
    """从响应数据中提取平台错误代码。

    优先读取 ``err_code`` 字段，缺失时读取 ``code`` 字段。

    :param payload: 响应体映射或任意对象。
    :return: 解析所得的整数错误代码，无法提取时返回 ``None``。
    """

    if not isinstance(payload, Mapping):
        return None
    for key in ("err_code", "code"):
        parsed = _parse_int_code(payload.get(key))
        if parsed is not None:
            return parsed
    return None


def extract_exception_error_code(exc: BaseException) -> Optional[int]:
    """从异常对象中提取平台错误代码。

    优先读取异常对象的 ``code`` 属性，缺失时从 ``response`` 属性中解析。

    :param exc: 待解析的异常对象。
    :return: 解析所得的整数错误代码，无法提取时返回 ``None``。
    """

    parsed = _parse_int_code(getattr(exc, "code", None))
    if parsed is not None:
        return parsed
    return extract_error_code(getattr(exc, "response", None))
