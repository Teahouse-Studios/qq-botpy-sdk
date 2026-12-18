# -*- coding: utf-8 -*-
from ..http import Route
from ..types import forum


class ForumAPIMixin:
    """论坛子频道帖子管理相关接口。"""

    async def get_threads(self, channel_id: str) -> forum.ForumRsp:
        """获取论坛子频道下的帖子列表。

        :param channel_id: 论坛子频道 ID。
        :return: ``ForumRsp`` 字典数据。
        """

        route = Route("GET", "/channels/{channel_id}/threads", channel_id=channel_id)
        return await self._http.request(route)

    async def get_thread_detail(self, channel_id: str, thread_id: str) -> forum.ThreadInfo:
        """获取论坛子频道下指定帖子的详情。

        :param channel_id: 论坛子频道 ID。
        :param thread_id: 帖子 ID。
        :return: ``ThreadInfo`` 字典数据。
        """

        route = Route(
            "GET",
            "/channels/{channel_id}/threads/{thread_id}",
            channel_id=channel_id,
            thread_id=thread_id,
        )
        return await self._http.request(route)

    async def post_thread(self, channel_id: str, title: str, content: str, format: forum.Format) -> forum.PostThreadRsp:
        """在论坛子频道发表帖子。

        :param channel_id: 论坛子频道 ID。
        :param title: 帖子标题。
        :param content: 帖子内容。
        :param format: 内容格式枚举值。
        :return: ``PostThreadRsp`` 字典数据。
        """

        route = Route("PUT", "/channels/{channel_id}/threads", channel_id=channel_id)
        payload = {"title": title, "content": content, "format": format}
        return await self._http.request(route, json=payload)

    async def delete_thread(self, channel_id: str, thread_id: str) -> str:
        """删除论坛子频道下的指定帖子。

        :param channel_id: 论坛子频道 ID。
        :param thread_id: 要删除的帖子 ID。
        :return: 成功执行时返回空字符串。
        """

        route = Route(
            "DELETE",
            "/channels/{channel_id}/threads/{thread_id}",
            channel_id=channel_id,
            thread_id=thread_id,
        )
        return await self._http.request(route)
