from json import JSONDecodeError, loads
from typing import TYPE_CHECKING, Any, Mapping

from .types import forum

if TYPE_CHECKING:
    from .api import BotAPI


def _parse_forum_json(raw: Any) -> Mapping[str, Any]:
    if isinstance(raw, Mapping):
        return raw
    if isinstance(raw, (str, bytes, bytearray)):
        if not raw:
            return {}
        try:
            parsed = loads(raw)
        except (TypeError, ValueError, JSONDecodeError):
            return {}
        return parsed if isinstance(parsed, Mapping) else {}
    return {}


class _Text:
    def __init__(self, data):
        data = data if isinstance(data, Mapping) else {}
        self.text = data.get("text", None)

    def __repr__(self):
        return str(self.__dict__)


class _Image:
    def __init__(self, data):
        data = data if isinstance(data, Mapping) else {}
        self.plat_image = self._PlatImage(data.get("plat_image") or {})

    def __repr__(self):
        return str(self.__dict__)

    class _PlatImage:
        def __init__(self, data):
            data = data if isinstance(data, Mapping) else {}
            self.url = data.get("url", None)
            self.width = data.get("width", None)
            self.height = data.get("height", None)
            self.image_id = data.get("image_id", None)

        def __repr__(self):
            return str(self.__dict__)


class _Video:
    def __init__(self, data):
        data = data if isinstance(data, Mapping) else {}
        self.plat_video = self._PlatVideo(data.get("plat_video") or {})

    def __repr__(self):
        return str(self.__dict__)

    class _PlatVideo:
        def __init__(self, data):
            data = data if isinstance(data, Mapping) else {}
            self.url = data.get("url", None)
            self.width = data.get("width", None)
            self.height = data.get("height", None)
            self.video_id = data.get("video_id", None)
            self.cover = data.get("cover", {})

        def __repr__(self):
            return str(self.__dict__)

        class _Cover:
            def __init__(self, data):
                data = data if isinstance(data, Mapping) else {}
                self.url = data.get("url", None)
                self.width = data.get("width", None)
                self.height = data.get("height", None)

            def __repr__(self):
                return str(self.__dict__)


class _Url:
    def __init__(self, data):
        data = data if isinstance(data, Mapping) else {}
        self.url = data.get("url", None)
        self.desc = data.get("desc", None)

    def __repr__(self):
        return str(self.__dict__)


class Thread:
    __slots__ = (
        "_api",
        "thread_info",
        "channel_id",
        "guild_id",
        "author_id",
        "event_id",
    )

    def __init__(self, api: "BotAPI", event_id: Any, data: forum.Thread):
        self._api = api
        data = data if isinstance(data, Mapping) else {}

        self.author_id = data.get("author_id", None)
        self.channel_id = data.get("channel_id", None)
        self.guild_id = data.get("guild_id", None)
        self.thread_info = self._ThreadInfo(data.get("thread_info") or {})
        self.event_id = event_id

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})

    class _ThreadInfo:
        def __init__(self, data):
            data = data if isinstance(data, Mapping) else {}
            self.title = self._Title(_parse_forum_json(data.get("title")))
            self.content = self._Content(_parse_forum_json(data.get("content")))
            self.thread_id = data.get("thread_id", None)
            self.date_time = data.get("date_time", None)

        def __repr__(self):
            return str(self.__dict__)

        class _Title:
            def __init__(self, data):
                data = data if isinstance(data, Mapping) else {}
                self.paragraphs = [self._Paragraphs(items) for items in data.get("paragraphs") or []]

            def __repr__(self):
                return str(self.__dict__)

            class _Paragraphs:
                def __init__(self, data):
                    data = data if isinstance(data, Mapping) else {}
                    self.elems = [self._Elems(items) for items in data.get("elems") or []]
                    self.props = data.get("props", None)

                def __repr__(self):
                    return str(self.__dict__)

                class _Elems:
                    def __init__(self, data):
                        data = data if isinstance(data, Mapping) else {}
                        self.type = data.get("type", None)
                        self.text = _Text(data.get("text") or {})

                    def __repr__(self):
                        return str(self.__dict__)

        class _Content:
            def __init__(self, data):
                data = data if isinstance(data, Mapping) else {}
                self.paragraphs = [self._Paragraphs(items) for items in data.get("paragraphs") or []]

            def __repr__(self):
                return str(self.__dict__)

            class _Paragraphs:
                def __init__(self, data):
                    data = data if isinstance(data, Mapping) else {}
                    self.elems = [self._Elems(items) for items in data.get("elems") or []]
                    self.props = data.get("props", None)

                def __repr__(self):
                    return str(self.__dict__)

                class _Elems:
                    def __init__(self, data):
                        data = data if isinstance(data, Mapping) else {}
                        self.type = data.get("type", None)
                        if self.type == 1:
                            self.text = _Text(data.get("text") or {})
                        elif self.type == 2:
                            self.image = _Image(data.get("image") or {})
                        elif self.type == 3:
                            self.video = _Video(data.get("video") or {})
                        elif self.type == 4:
                            self.url = _Url(data.get("url") or {})

                    def __repr__(self):
                        return str(self.__dict__)


class OpenThread:
    __slots__ = (
        "_api",
        "thread_info",
        "channel_id",
        "guild_id",
        "author_id",
        "event_id",
    )

    def __init__(self, api: "BotAPI", data: forum.OpenForumEvent, event_id: Any = None):
        self._api = api
        data = data if isinstance(data, Mapping) else {}

        self.guild_id = data.get("guild_id", None)
        self.channel_id = data.get("channel_id", None)
        self.author_id = data.get("author_id", None)
        self.thread_info = data.get("thread_info", None)
        self.event_id = event_id if event_id is not None else data.get("event_id", None)

    def __repr__(self):
        return str({items: str(getattr(self, items)) for items in self.__slots__ if not items.startswith("_")})
