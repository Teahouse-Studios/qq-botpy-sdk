# -*- coding: utf-8 -*-
from typing import Any, Dict, Mapping, Optional

from ..http import Route


class InteractionAPIMixin:
    """互动回调响应相关接口。"""

    async def on_interaction_result(
        self,
        interaction_id: str,
        code: int = 0,
        data: Optional[Mapping[str, Any]] = None,
    ):
        """回应互动回调事件的处理结果。

        :param interaction_id: 互动事件 ID。
        :param code: 回调结果代码，0 成功，1 操作失败，2 操作频繁，3 重复操作，4 没有权限，5 仅管理员可操作。
        :param data: 可选的回调附加数据。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        payload: Dict[str, Any] = {"code": code}
        if data is not None:
            payload["data"] = dict(data)
        route = Route("PUT", "/interactions/{id}", id=interaction_id)
        return await self._http.request(route, json=payload)
