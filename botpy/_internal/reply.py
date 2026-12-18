from typing import Any, Mapping, Tuple

# 携带其中任意非空字段即表示对入站事件的被动回复。
PASSIVE_REPLY_MARKERS: Tuple[str, ...] = ("msg_id", "event_id")


def is_passive_reply_payload(payload: Any) -> bool:
    """判断请求数据是否为被动回复消息。

    :param payload: 待检查的请求体映射或任意对象。
    :return: 包含非空 ``msg_id`` 或 ``event_id`` 字段时返回 ``True``。
    """

    if not isinstance(payload, Mapping):
        return False
    return any(payload.get(marker) for marker in PASSIVE_REPLY_MARKERS)
