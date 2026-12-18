import re
from dataclasses import dataclass
from typing import Literal, Optional

from .models import ReplyTarget


TargetType = Literal["c2c", "group", "channel"]

_QQBOT_PREFIX_RE = re.compile(r"^qqbot:", re.IGNORECASE)
_TARGET_PREFIX_WITH_ID_RE = re.compile(r"^(c2c|group|channel):.+$", re.IGNORECASE)
_HEX_32_RE = re.compile(r"[0-9a-fA-F]{32}")
_UUID_RE = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_QQBOT_TARGET_LIKE_RE = re.compile(r"^(?:qqbot:)?(?:c2c|group|channel):", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedTarget:
    type: TargetType
    id: str

    def to_reply_target(self) -> ReplyTarget:
        return ReplyTarget(scope=self.type, target_id=self.id)


def parse_target(value: str) -> ParsedTarget:
    if not isinstance(value, str):
        raise TypeError("target 必须为字符串")
    normalized = _QQBOT_PREFIX_RE.sub("", value)
    for target_type in ("c2c", "group", "channel"):
        prefix = f"{target_type}:"
        if normalized.lower().startswith(prefix):
            target_id = normalized[len(prefix) :]
            if not target_id:
                raise ValueError(f"{target_type} 目标无效，缺少目标 ID")
            return ParsedTarget(target_type, target_id)
    if not normalized:
        raise ValueError("目标无效，缺少目标 ID")
    return ParsedTarget("c2c", normalized)


def normalize_target(value: str) -> Optional[str]:
    normalized = _QQBOT_PREFIX_RE.sub("", value)
    if _TARGET_PREFIX_WITH_ID_RE.match(normalized):
        return f"qqbot:{normalized}"
    if _HEX_32_RE.fullmatch(normalized) or _UUID_RE.fullmatch(normalized):
        return f"qqbot:c2c:{normalized}"
    return None


def looks_like_qqbot_target(value: str) -> bool:
    return normalize_target(value) is not None or bool(_QQBOT_TARGET_LIKE_RE.match(value))
