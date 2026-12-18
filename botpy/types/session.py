# -*- coding: utf-8 -*-
from collections.abc import Iterator, Mapping, MutableMapping
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Protocol


class TokenProtocol(Protocol):
    """Gateway 会话依赖的最小令牌协议。"""

    app_id: str

    async def get_access_token(self, force_refresh: bool = False) -> str:
        ...

    def get_string(self, access_token: Optional[str] = None) -> str:
        ...


@dataclass
class ShardConfig(MutableMapping[str, Any]):
    """Gateway 分片配置，同时支持属性访问与字典下标访问。"""

    shard_id: int = 0
    shard_count: int = 1

    _FIELD_NAMES = ("shard_id", "shard_count")

    def __getitem__(self, key: str) -> Any:
        if key in self._FIELD_NAMES:
            return getattr(self, key)
        raise KeyError(key)

    def __setitem__(self, key: str, value: Any) -> None:
        if key in self._FIELD_NAMES:
            setattr(self, key, value)
            return
        raise KeyError(key)

    def __delitem__(self, key: str) -> None:
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(self._FIELD_NAMES)

    def __len__(self) -> int:
        return len(self._FIELD_NAMES)

    def to_dict(self) -> Dict[str, int]:
        """转换为普通字典副本。"""

        return {"shard_id": self.shard_id, "shard_count": self.shard_count}

    def copy(self) -> "ShardConfig":
        """返回当前分片配置的浅拷贝。"""

        return ShardConfig(shard_id=self.shard_id, shard_count=self.shard_count)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "ShardConfig":
        """从映射对象构造分片配置。

        :param data: 包含 ``shard_id`` 与 ``shard_count`` 的映射对象。
        :return: 规范化后的 :class:`ShardConfig` 实例。
        """

        if isinstance(data, cls):
            return data
        return cls(
            shard_id=data.get("shard_id", 0),
            shard_count=data.get("shard_count", 1),
        )


@dataclass
class Session(MutableMapping[str, Any]):
    """强类型 Gateway 分片会话对象，保留字典下标兼容接口。"""

    session_id: str = ""
    last_seq: Optional[int] = None
    intent: int = 0
    token: Optional[TokenProtocol] = None
    url: str = ""
    shards: ShardConfig = field(default_factory=ShardConfig)
    ssl: Any = None
    proxy: Any = None
    reconnect_policy: Any = None
    session_store: Any = None
    _extra: Dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    _FIELD_NAMES = (
        "session_id",
        "last_seq",
        "intent",
        "token",
        "url",
        "shards",
        "ssl",
        "proxy",
        "reconnect_policy",
        "session_store",
    )
    _RESETTABLE_FIELDS = frozenset({"last_seq", "ssl", "proxy", "reconnect_policy", "session_store"})

    def __post_init__(self) -> None:
        if isinstance(self.shards, Mapping) and not isinstance(self.shards, ShardConfig):
            self.shards = ShardConfig.from_mapping(self.shards)

    def __getitem__(self, key: str) -> Any:
        if key in self._FIELD_NAMES:
            return getattr(self, key)
        if key in self._extra:
            return self._extra[key]
        raise KeyError(key)

    def __setitem__(self, key: str, value: Any) -> None:
        if key == "shards" and isinstance(value, Mapping) and not isinstance(value, ShardConfig):
            value = ShardConfig.from_mapping(value)
        if key in self._FIELD_NAMES:
            setattr(self, key, value)
            return
        self._extra[key] = value

    def __delitem__(self, key: str) -> None:
        if key in self._extra:
            del self._extra[key]
            return
        if key in self._RESETTABLE_FIELDS:
            setattr(self, key, None)
            return
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        yield from self._FIELD_NAMES
        yield from self._extra

    def __len__(self) -> int:
        return len(self._FIELD_NAMES) + len(self._extra)

    def to_dict(self) -> Dict[str, Any]:
        """转换为普通字典副本。"""

        result: Dict[str, Any] = {
            "session_id": self.session_id,
            "last_seq": self.last_seq,
            "intent": self.intent,
            "token": self.token,
            "url": self.url,
            "shards": self.shards.to_dict() if isinstance(self.shards, ShardConfig) else dict(self.shards),
            "ssl": self.ssl,
            "proxy": self.proxy,
            "reconnect_policy": self.reconnect_policy,
            "session_store": self.session_store,
        }
        result.update(self._extra)
        return result

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "Session":
        """从映射对象构造强类型会话对象。

        :param data: 既有会话字典或 :class:`Session` 实例。
        :return: 规范化后的 :class:`Session` 实例。
        """

        if isinstance(data, cls):
            return data
        known: Dict[str, Any] = {}
        extra: Dict[str, Any] = {}
        for key, value in data.items():
            if key in cls._FIELD_NAMES:
                known[key] = value
            else:
                extra[key] = value
        if "shards" in known and isinstance(known["shards"], Mapping):
            known["shards"] = ShardConfig.from_mapping(known["shards"])
        return cls(**known, _extra=extra)


__all__ = ("Session", "ShardConfig", "TokenProtocol")
