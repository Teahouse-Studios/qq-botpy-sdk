from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
from typing import Any, Dict, List, Mapping, Union

from ..types.message import MediaFileType, MessageType


MAX_MEDIA_UPLOAD_SIZE = 20 * 1024 * 1024
LARGE_MEDIA_THRESHOLD = 5 * 1024 * 1024
CHUNKED_MEDIA_MAX_SIZE = 100 * 1024 * 1024
MAX_SUGGEST_PROMPTS = 3
MAX_SUGGEST_PROMPT_LENGTH = 20


MEDIA_FILE_SIZE_LIMITS = {
    1: 30 * 1024 * 1024,
    2: CHUNKED_MEDIA_MAX_SIZE,
    3: MAX_MEDIA_UPLOAD_SIZE,
    4: CHUNKED_MEDIA_MAX_SIZE,
}


class StreamInputState(IntEnum):
    """单聊流式消息 ``input_state`` 状态枚举。"""

    GENERATING = 1
    DONE = 10
    SUGGEST_GENERATING = 11
    COMPLETED = 20


def normalize_suggest_prompt(
    suggest_prompt: Sequence[Union[str, Mapping[str, Any]]],
) -> List[Dict[str, str]]:
    """校验并将自动建议列表转换为平台请求格式。

    :param suggest_prompt: 字符串或包含 ``text`` 字段的字典序列，数量为 1 至 3 条，每条非空且不超过 20 个字符。
    :return: 规范化后的 ``[{"text": ...}]`` 列表副本。
    :raises TypeError: 参数本身或元素类型不符合要求时抛出。
    :raises ValueError: 数量超出 1 至 3 条、文本为空或超过 20 个字符时抛出。
    """

    if isinstance(suggest_prompt, (str, bytes, bytearray)) or not isinstance(suggest_prompt, Sequence):
        raise TypeError("suggest_prompt 必须为序列类型")
    items = list(suggest_prompt)
    if not items:
        raise ValueError("suggest_prompt 不能为空")
    if len(items) > MAX_SUGGEST_PROMPTS:
        raise ValueError(f"suggest_prompt 最多支持 {MAX_SUGGEST_PROMPTS} 条")

    normalized: List[Dict[str, str]] = []
    for index, item in enumerate(items):
        if isinstance(item, str):
            text = item
        elif isinstance(item, Mapping):
            raw_text = item.get("text")
            if raw_text is None:
                raise ValueError(f"suggest_prompt[{index}].text 必须为非空字符串")
            if not isinstance(raw_text, str):
                raise TypeError(f"suggest_prompt[{index}].text 必须为字符串")
            text = raw_text
        else:
            raise TypeError(f"suggest_prompt[{index}] 必须为字符串或映射类型")

        if not text or not text.strip():
            raise ValueError(f"suggest_prompt[{index}].text 必须为非空字符串")
        if len(text) > MAX_SUGGEST_PROMPT_LENGTH:
            raise ValueError(f"suggest_prompt[{index}].text 长度不得超过 {MAX_SUGGEST_PROMPT_LENGTH} 个字符")
        normalized.append({"text": text})
    return normalized


@dataclass(frozen=True)
class MediaSendResult:
    """一次上传并发送操作的 2 个阶段结果。"""

    upload: Mapping[str, Any]
    message: Any


@dataclass(frozen=True)
class MediaUrlResult:
    """一次上传并获取临时直接链接操作的结果。

    ``raw_url`` 为平台返回的临时直接链接，可直接用于 Markdown 图片等内容。
    ``ttl`` 为剩余有效秒数，``0`` 表示平台未返回有效期。
    """

    upload: Mapping[str, Any]
    raw_url: str
    ttl: int


__all__ = (
    "CHUNKED_MEDIA_MAX_SIZE",
    "LARGE_MEDIA_THRESHOLD",
    "MAX_MEDIA_UPLOAD_SIZE",
    "MAX_SUGGEST_PROMPTS",
    "MAX_SUGGEST_PROMPT_LENGTH",
    "MEDIA_FILE_SIZE_LIMITS",
    "MediaFileType",
    "MediaSendResult",
    "MediaUrlResult",
    "MessageType",
    "StreamInputState",
    "normalize_suggest_prompt",
)
