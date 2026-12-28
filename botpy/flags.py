from typing import Callable, overload, Optional, Any, Type, ClassVar, Dict, Iterator, Tuple, TypeVar

__all__ = ("Intents", "Permission")

BF = TypeVar("BF", bound="BaseFlags")


def fill_with_flags(*, inverted: bool = False) -> Callable[[Type[BF]], Type[BF]]:
    def decorator(cls: Type[BF]) -> Type[BF]:
        # fmt: off
        cls.VALID_FLAGS = {
            name: value.flag
            for name, value in cls.__dict__.items()
            if isinstance(value, Flag)
        }
        # fmt: on

        if inverted:
            max_bits = max(cls.VALID_FLAGS.values()).bit_length()
            cls.DEFAULT_VALUE = -1 + (2**max_bits)
        else:
            cls.DEFAULT_VALUE = 0

        return cls

    return decorator


class BaseFlags:
    VALID_FLAGS: ClassVar[Dict[str, int]]
    DEFAULT_VALUE: ClassVar[int]

    value: int

    __slots__ = ("value",)

    def __init__(self, **kwargs: bool):
        self.value = self.DEFAULT_VALUE
        for key, value in kwargs.items():
            if key not in self.VALID_FLAGS:
                raise TypeError(f"{key!r} 不是有效的标志名称")
            setattr(self, key, value)

    @classmethod
    def _from_value(cls, value):
        self = cls.__new__(cls)
        self.value = value
        return self

    def __eq__(self, other: object) -> bool:
        return isinstance(other, self.__class__) and self.value == other.value

    def __ne__(self, other: object) -> bool:
        return not self.__eq__(other)

    def __hash__(self) -> int:
        return hash(self.value)

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} value={self.value}>"

    def __iter__(self) -> Iterator[Tuple[str, bool]]:
        for name, value in self.__class__.__dict__.items():
            if isinstance(value, Flag):
                yield name, self.has_flag(value.flag)

    def has_flag(self, o: int) -> bool:
        return (self.value & o) == o

    def set_flag(self, o: int, toggle: bool) -> None:
        if toggle is True:
            self.value |= o
        elif toggle is False:
            self.value &= ~o
        else:
            raise TypeError(f"{self.__class__.__name__} 的标志值必须为布尔值")


class Flag:
    def __init__(self, func: Callable[[Any], int]):
        self.flag: int = func(None)
        self.__doc__: Optional[str] = func.__doc__

    @overload
    def __get__(self, instance: None, owner: Type[BF]) -> Any:
        ...

    @overload
    def __get__(self, instance: BF, owner: Type[BF]) -> bool:
        ...

    def __get__(self, instance: Optional[BF], owner: Type[BF]) -> Any:
        if instance is None:
            return self
        return instance.has_flag(self.flag)

    def __set__(self, instance: BF, value: bool) -> None:
        instance.set_flag(self.flag, value)

    def __repr__(self) -> str:
        return f"<flag_value flag={self.flag!r}>"


@fill_with_flags()
class Intents(BaseFlags):
    """事件订阅标志位集合。

    支持的事件通道包括 ``public_messages``（群聊与 C2C 公域消息及管理事件）、
    ``group_member_event``（群成员与入群申请事件）、``public_guild_messages``（公域频道消息事件）、
    ``guild_messages``（私域频道消息事件）、``direct_message``（频道私聊事件）、
    ``guild_message_reactions``（表情表态事件）、``guilds``（频道事件）、
    ``guild_members``（频道成员事件）、``interaction``（互动事件）、
    ``message_audit``（消息审核事件）、``forums``（私域论坛事件）和 ``audio_action``（音频事件）。
    """

    __slots__ = ()

    def __init__(self, **kwargs: bool) -> None:
        super().__init__(**kwargs)

    @classmethod
    def all(cls):
        """启用全部事件的监听。"""
        self = cls.none()
        self.guild_messages = True
        self.forums = True
        self.interaction = True
        self.audio_action = True
        self.guilds = True
        self.guild_members = True
        self.guild_message_reactions = True
        self.direct_message = True
        self.message_audit = True
        self.group_member_event = True
        self.public_messages = True
        self.public_guild_messages = True
        self.audio_or_live_channel_member = True
        self.open_forum_event = True
        return self

    @classmethod
    def none(cls):
        """返回未启用任何事件监听的 ``Intents`` 实例。"""
        self = cls.__new__(cls)
        self.value = self.DEFAULT_VALUE
        return self

    @classmethod
    def default(cls):
        """启用全部公域事件的监听。

        ``guild_messages`` 和 ``forums`` 需要私域机器人权限。
        """
        self = cls.all()
        self.guild_messages = False
        self.forums = False
        return self

    @Flag
    def guilds(self):
        """是否启用频道与子频道事件的监听。

        关联回调包括 ``on_guild_create``、``on_guild_update``、``on_guild_delete``、
        ``on_channel_create``、``on_channel_update`` 和 ``on_channel_delete``。
        """
        return 1 << 0

    @Flag
    def guild_members(self):
        """是否启用频道成员事件的监听。

        关联回调包括 ``on_guild_member_add``、``on_guild_member_update`` 和 ``on_guild_member_remove``。
        """
        return 1 << 1

    @Flag
    def guild_messages(self):
        """是否启用频道全量消息事件的监听，仅私域机器人可启用。

        关联回调包括 ``on_message_create`` 和 ``on_message_delete``。
        """
        return 1 << 9

    @Flag
    def guild_message_reactions(self):
        """是否启用消息表情表态事件的监听。

        关联回调包括 ``on_message_reaction_add`` 和 ``on_message_reaction_remove``。
        """
        return 1 << 10

    @Flag
    def direct_message(self):
        """是否启用频道私聊事件的监听。

        关联回调包括 ``on_direct_message_create`` 和 ``on_direct_message_delete``。
        """
        return 1 << 12

    @Flag
    def interaction(self):
        """是否启用互动事件的监听，关联回调为 ``on_interaction_create``。"""
        return 1 << 26

    @Flag
    def message_audit(self):
        """是否启用消息审核事件的监听。

        关联回调包括 ``on_message_audit_pass`` 和 ``on_message_audit_reject``。
        """
        return 1 << 27

    @Flag
    def forums(self):
        """是否启用频道论坛事件的监听，仅私域机器人可启用。

        关联回调包括 ``on_forum_thread_create``、``on_forum_thread_update``、``on_forum_thread_delete``、
        ``on_forum_post_create``、``on_forum_post_delete``、``on_forum_reply_create``、
        ``on_forum_reply_delete`` 和 ``on_forum_publish_audit_result``。
        """
        return 1 << 28

    @Flag
    def audio_action(self):
        """是否启用音频控制事件的监听。

        关联回调包括 ``on_audio_start``、``on_audio_finish``、``on_on_mic`` 和 ``on_off_mic``。
        """
        return 1 << 29

    @Flag
    def public_guild_messages(self):
        """是否启用公域频道消息事件的监听。

        关联回调包括 ``on_at_message_create`` 和 ``on_public_message_delete``。
        """
        return 1 << 30

    @Flag
    def audio_or_live_channel_member(self):
        """是否启用音视频与直播子频道成员进出事件的监听。

        关联回调包括 ``on_audio_or_live_channel_member_enter`` 和 ``on_audio_or_live_channel_member_exit``。
        """
        return 1 << 19

    @Flag
    def open_forum_event(self):
        """是否启用开放论坛事件的监听。

        关联回调包括 ``on_open_forum_thread_create``、``on_open_forum_thread_update``、
        ``on_open_forum_thread_delete``、``on_open_forum_post_create``、``on_open_forum_post_delete``、
        ``on_open_forum_reply_create`` 和 ``on_open_forum_reply_delete``。
        """
        return 1 << 18

    @Flag
    def group_member_event(self):
        """是否启用群成员与入群申请事件的监听。

        关联回调包括 ``on_group_member_add``、``on_group_member_remove`` 和 ``on_group_join_request``。
        """
        return 1 << 24

    @Flag
    def public_messages(self):
        """是否启用公域群聊与 C2C 消息及管理事件的监听。

        关联回调包括：

        - ``on_group_at_message_create``：收到群聊 @ 机器人消息。
        - ``on_message_group_create``：收到群聊全量消息。
        - ``on_c2c_message_create``：收到单聊消息。
        - ``on_group_add_robot``：机器人加入群聊。
        - ``on_group_del_robot``：机器人退出群聊。
        - ``on_group_msg_reject``：群消息接收停用（已下线，请使用 ``on_group_bot_recv_scope_change``）。
        - ``on_group_msg_receive``：群消息接收启用（已下线，请使用 ``on_group_bot_recv_scope_change``）。
        - ``on_group_bot_proactive_msg_change``：机器人主动消息开关变更。
        - ``on_group_bot_recv_scope_change``：机器人接收消息范围变更。
        - ``on_group_member_role_change``：群成员角色变更。
        - ``on_group_bot_permission_change``：机器人管理员权限变更。
        - ``on_friend_add``：用户添加机器人。
        - ``on_friend_del``：用户删除机器人。
        - ``on_c2c_msg_reject``：用户停用机器人主动消息。
        - ``on_c2c_msg_receive``：用户启用机器人主动消息。
        - ``on_subscribe_message_status``：订阅消息授权状态变更。
        """
        return 1 << 25


@fill_with_flags()
class Permission(BaseFlags):
    """子频道权限标志位集合。"""

    def __init__(self, **kwargs: bool) -> None:
        super().__init__(**kwargs)

    @Flag
    def view_permission(self):
        """可查看子频道权限（``0x0000000001``），支持指定成员可见和身份组可见类型。"""
        return 1 << 0

    @Flag
    def manager_permission(self):
        """可管理子频道权限（``0x0000000002``），创建者、管理员与子频道管理员均具备该权限。"""
        return 1 << 1

    @Flag
    def speak_permission(self):
        """可发言子频道权限（``0x0000000004``），支持指定成员发言和身份组发言类型。"""
        return 1 << 2

    @Flag
    def live_permission(self):
        """可直播子频道权限（``0x0000000008``），仅可在直播子频道中设置。"""
        return 1 << 3
