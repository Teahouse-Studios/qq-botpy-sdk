# -*- coding: utf-8 -*-
"""WebSocket Gateway 客户端兼容导出模块。"""

from typing import Any

import httpx

try:
    from httpx_ws import WebSocketDisconnect, aconnect_ws  # noqa: F401
except ImportError:
    WebSocketDisconnect = None  # type: ignore[assignment]
    aconnect_ws = None  # type: ignore[assignment]

from .protocol.transport.gateway import GatewayWebSocket, _summarize_gateway_message  # noqa: F401


class BotWebSocket(GatewayWebSocket):
    """机器人的 WebSocket 客户端实现。"""

    def _connect_ws(self, url: str, session: httpx.AsyncClient) -> Any:
        if aconnect_ws is None:
            raise RuntimeError("WebSocket Gateway 传输需要安装 httpx-ws，请先执行 pip install httpx-ws 安装")
        return aconnect_ws(url, session)


__all__ = ("BotWebSocket",)
