from typing import Any, Optional

from ._internal.logging import get_logger
from .protocol.auth import TokenManager
from .protocol.constants import DEFAULT_API_BASE_URL
from .protocol.proxy import ProxyConfig
from .types import robot

_log = get_logger()


class Robot:
    def __init__(self, data: robot.Robot):
        self._update(data)

    def _update(self, data: robot.Robot) -> None:
        self.name = data.get("username")
        self.id = int(data["id"])
        self.avatar = data.get("avatar")


class Token:
    TYPE_BOT = "QQBot"
    TYPE_NORMAL = "Bearer"

    def __init__(
        self,
        app_id: str,
        secret: str,
        *,
        base_url: str = DEFAULT_API_BASE_URL,
        timeout: float = 20,
        user_agent: str = "qq-botpy",
        ssl=None,
        proxy: Optional[ProxyConfig] = None,
        http_client: Optional[Any] = None,
    ):
        """初始化机器人访问令牌。

        :param app_id: 机器人应用 ID。
        :param secret: 机器人密钥。
        :param proxy: 可选的 HTTP 代理，例如 ``http://127.0.0.1:3128``。
        :param http_client: 可选的共享 ``httpx.AsyncClient`` 连接池，由调用方负责生命周期管理。
        """
        self.app_id = app_id
        self.secret = secret
        self.Type = self.TYPE_BOT
        self._manager = TokenManager(
            app_id,
            secret,
            base_url=base_url,
            timeout=timeout,
            user_agent=user_agent,
            ssl=ssl,
            proxy=proxy,
            http_client=http_client,
            logger=_log,
        )

    @property
    def proxy(self):
        return self._manager.proxy

    @property
    def access_token(self):
        return self._manager.cached_token

    @access_token.setter
    def access_token(self, value):
        if value is None:
            self._manager.clear()
        else:
            self._manager.set_cached_token(value, self._manager.expires_at)

    @property
    def expires_in(self):
        return int(self._manager.expires_at)

    @expires_in.setter
    def expires_in(self, value):
        self._manager.set_cached_token(self.access_token, float(value))

    async def check_token(self):
        await self._manager.get_access_token()

    async def update_access_token(self):
        await self._manager.get_access_token(force_refresh=True)

    async def get_access_token(self, force_refresh: bool = False) -> str:
        return await self._manager.get_access_token(force_refresh=force_refresh)

    async def refresh_access_token(self, stale_token: str) -> str:
        return await self._manager.refresh_access_token(stale_token)

    def clear_access_token(self, stale_token: str) -> bool:
        return self._manager.clear_if_current(stale_token)

    async def close(self):
        await self._manager.close()

    def attach_http_client(self, http_client: Any) -> bool:
        """为当前令牌管理器绑定共享异步 HTTP 客户端。

        :param http_client: 由外部统一管理生命周期的 ``httpx.AsyncClient`` 实例。
        :return: 成功绑定共享客户端时返回 ``True``，管理器已有活跃客户端时返回 ``False``。
        """

        attach = getattr(self._manager, "attach_shared_session", None)
        if callable(attach):
            return bool(attach(http_client))
        return False

    def start_background_refresh(self):
        return self._manager.start_background_refresh()

    async def stop_background_refresh(self):
        await self._manager.stop_background_refresh()

    def bot_token(self):
        return self

    def get_string(self, access_token=None):
        token = self.access_token if access_token is None else access_token
        if self.Type == self.TYPE_NORMAL:
            return token
        return "{} {}".format(self.Type, token)

    def get_type(self):
        return self.Type
