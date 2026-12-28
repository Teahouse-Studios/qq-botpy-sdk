import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Mapping, Optional


ChatScope = Literal["c2c", "group", "channel", "dm"]


@dataclass(frozen=True)
class ReplyTarget:
    scope: ChatScope
    target_id: str
    message_id: Optional[str] = None
    event_id: Optional[str] = None


@dataclass(frozen=True)
class SessionState:
    session_id: str
    sequence: Optional[int]
    shard_id: int = 0
    shard_count: int = 1


@dataclass(frozen=True)
class RawEvent:
    event_type: str
    data: Any
    sequence: Optional[int] = None
    event_id: Optional[str] = None
    opcode: int = 0
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class InteractionContext:
    client: Any
    event: RawEvent
    state: Dict[str, Any] = field(default_factory=dict)
    received_at: float = field(default_factory=time.time)


@dataclass(frozen=True)
class InboundAttachment:
    url: Optional[str] = None
    filename: Optional[str] = None
    content_type: Optional[str] = None
    size: Optional[int] = None
    height: Optional[int] = None
    width: Optional[int] = None
    voice_wav_url: Optional[str] = None
    asr_refer_text: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class InboundMention:
    """入站消息中被提及成员的结构化信息。"""

    id: Optional[str] = None
    username: Optional[str] = None
    bot: Optional[bool] = None
    member_openid: Optional[str] = None
    member_role: Optional[str] = None
    member_nickname: Optional[str] = None
    is_you: Optional[bool] = None
    scope: Optional[str] = None
    avatar: Optional[str] = None
    union_openid: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict)

    def __getitem__(self, key: str) -> Any:
        if key in self.raw:
            return self.raw[key]
        if key != "raw" and hasattr(self, key):
            value = getattr(self, key)
            if value is not None:
                return value
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        if key in self.raw:
            return True
        return key != "raw" and hasattr(self, key) and getattr(self, key) is not None


@dataclass(frozen=True)
class NudgeUser:
    """戳一戳事件中的发起者或接收者信息。"""

    id: Optional[str] = None
    username: Optional[str] = None
    user_openid: Optional[str] = None
    member_openid: Optional[str] = None
    member_nickname: Optional[str] = None
    union_openid: Optional[str] = None
    bot: Optional[bool] = None
    is_you: Optional[bool] = None
    raw: Mapping[str, Any] = field(default_factory=dict)

    def __getitem__(self, key: str) -> Any:
        if key in self.raw:
            return self.raw[key]
        if key != "raw" and hasattr(self, key):
            value = getattr(self, key)
            if value is not None:
                return value
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        if key in self.raw:
            return True
        return key != "raw" and hasattr(self, key) and getattr(self, key) is not None


@dataclass(frozen=True)
class NudgeInfo:
    """单聊与群聊戳一戳事件的结构化信息。"""

    from_user: Optional[NudgeUser] = None
    to_user: Optional[NudgeUser] = None
    action: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict)

    def __getitem__(self, key: str) -> Any:
        if key == "from":
            if self.from_user is not None:
                return self.from_user
            if "from" in self.raw:
                return self.raw["from"]
            raise KeyError(key)
        if key == "to":
            if self.to_user is not None:
                return self.to_user
            if "to" in self.raw:
                return self.raw["to"]
            raise KeyError(key)
        if key == "action":
            if self.action is not None:
                return self.action
            if "action" in self.raw:
                return self.raw["action"]
            raise KeyError(key)
        if key in self.raw:
            return self.raw[key]
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        if key == "from":
            return self.from_user is not None or "from" in self.raw
        if key == "to":
            return self.to_user is not None or "to" in self.raw
        if key == "action":
            return self.action is not None or "action" in self.raw
        return key in self.raw


@dataclass(frozen=True)
class InboundInteractionResolved:
    """互动事件中已解析的交互详情字段。"""

    button_id: Optional[str] = None
    button_data: Optional[str] = None
    message_id: Optional[str] = None
    user_id: Optional[str] = None
    feature_id: Optional[str] = None
    feedback_opt: Optional[str] = None
    checked: Optional[int] = None
    action: Optional[str] = None
    message_scene: Optional[Mapping[str, Any]] = None
    authorize_data: Optional[Mapping[str, Any]] = None
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class InboundInteraction:
    """统一后的 ``INTERACTION_CREATE`` 互动事件模型。"""

    id: str
    interaction_type: Optional[int] = None
    data_type: Optional[int] = None
    scene: Optional[str] = None
    chat_type: Optional[int] = None
    application_id: Optional[str] = None
    guild_id: Optional[str] = None
    channel_id: Optional[str] = None
    user_openid: Optional[str] = None
    group_openid: Optional[str] = None
    group_member_openid: Optional[str] = None
    timestamp: Optional[str] = None
    version: Optional[int] = None
    event_id: Optional[str] = None
    resolved: InboundInteractionResolved = field(default_factory=InboundInteractionResolved)
    raw: Mapping[str, Any] = field(default_factory=dict)

    @property
    def needs_acknowledge(self) -> bool:
        """当前互动类型是否需要调用互动回调接口回应。"""

        return self.interaction_type in (11, 12)


@dataclass(frozen=True)
class SubscribeMessageTemplateResult:
    """单个订阅消息模板的授权状态结果。"""

    template_id: Optional[int] = None
    custom_template_id: Optional[str] = None
    op: Optional[int] = None
    subscribe_id: Optional[str] = None
    subscribe_ts: Optional[int] = None
    update_ts: Optional[int] = None
    raw: Mapping[str, Any] = field(default_factory=dict)

    def __getitem__(self, key: str) -> Any:
        if key in self.raw:
            return self.raw[key]
        if key != "raw" and hasattr(self, key):
            value = getattr(self, key)
            if value is not None:
                return value
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        if key in self.raw:
            return True
        return key != "raw" and hasattr(self, key) and getattr(self, key) is not None


@dataclass(frozen=True)
class SubscribeMessageStatus:
    """统一后的 ``SUBSCRIBE_MESSAGE_STATUS`` 订阅授权状态事件模型。"""

    group_openid: Optional[str] = None
    openid: Optional[str] = None
    result: List[SubscribeMessageTemplateResult] = field(default_factory=list)
    event_id: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class InboundMessage:
    id: str
    content: str
    reply_target: ReplyTarget
    event_type: str
    author_id: Optional[str] = None
    author_name: Optional[str] = None
    author_is_bot: Optional[bool] = None
    attachments: List[InboundAttachment] = field(default_factory=list)
    event_id: Optional[str] = None
    timestamp: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    author_avatar: Optional[str] = None
    author_union_openid: Optional[str] = None
    message_type: Optional[int] = None
    ark_type: Optional[str] = None
    ark_data: Optional[Mapping[str, Any]] = None
    msg_elements: List[Mapping[str, Any]] = field(default_factory=list)
    mentions: List[InboundMention] = field(default_factory=list)
    nudge: Optional[NudgeInfo] = None
