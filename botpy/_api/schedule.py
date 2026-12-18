# -*- coding: utf-8 -*-
from typing import List, Optional

from ..http import Route
from ..types import schedule


class ScheduleAPIMixin:
    """频道日程管理相关接口。"""

    async def get_schedules(self, channel_id: str, since: Optional[str] = None) -> List[schedule.Schedule]:
        """获取日程子频道中的日程列表。

        :param channel_id: 日程子频道 ID。
        :param since: 起始时间戳，传入时返回结束时间晚于该值的日程列表，省略时返回当天日程列表。
        :return: 日程字典数据列表。
        """

        route = Route("GET", "/channels/{channel_id}/schedules", channel_id=channel_id)
        if since is not None:
            return await self._http.request(route, params={"since": since})
        return await self._http.request(route)

    async def get_schedule(self, channel_id: str, schedule_id: str) -> schedule.Schedule:
        """获取日程子频道中指定日程的详情。

        :param channel_id: 日程子频道 ID。
        :param schedule_id: 日程 ID。
        :return: 日程字典数据。
        """

        route = Route(
            "GET",
            "/channels/{channel_id}/schedules/{schedule_id}",
            channel_id=channel_id,
            schedule_id=schedule_id,
        )
        return await self._http.request(route)

    async def create_schedule(
        self,
        channel_id: str,
        name: str,
        start_timestamp: str,
        end_timestamp: str,
        jump_channel_id: str,
        remind_type: schedule.RemindType,
    ) -> schedule.Schedule:
        """在日程子频道中创建日程。

        要求操作人具备频道管理权限（机器人需要管理员权限）。单个管理员每日限 10 次，单个频道每日限 100 次。

        :param channel_id: 日程子频道 ID。
        :param name: 日程名称。
        :param start_timestamp: 开始时间（Unix 时间戳字符串）。
        :param end_timestamp: 结束时间（Unix 时间戳字符串）。
        :param jump_channel_id: 跳转目标子频道 ID。
        :param remind_type: 提醒类型，0 无提醒，1 为 5 分钟前，2 为 15 分钟前，3 为 30 分钟前，
            4 为 1 小时前，5 为 2 小时前，6 为 1 天前，7 为 2 天前。
        :return: 创建后的日程字典数据。
        """

        payload = {
            "schedule": {
                "name": name,
                "start_timestamp": start_timestamp,
                "end_timestamp": end_timestamp,
                "jump_channel_id": jump_channel_id,
                "reminder_id": remind_type,
            }
        }
        route = Route("POST", "/channels/{channel_id}/schedules", channel_id=channel_id)
        return await self._http.request(route, json=payload)

    async def update_schedule(
        self,
        channel_id: str,
        schedule_id: str,
        name: str,
        start_timestamp: str,
        end_timestamp: str,
        jump_channel_id: str,
        remind_type: schedule.RemindType,
    ) -> schedule.Schedule:
        """修改日程信息，要求操作人具备频道管理权限（机器人需要管理员权限）。

        :param channel_id: 日程子频道 ID。
        :param schedule_id: 日程 ID。
        :param name: 日程名称。
        :param start_timestamp: 开始时间（Unix 时间戳字符串）。
        :param end_timestamp: 结束时间（Unix 时间戳字符串）。
        :param jump_channel_id: 跳转目标子频道 ID。
        :param remind_type: 提醒类型，0 无提醒，1 为 5 分钟前，2 为 15 分钟前，3 为 30 分钟前，
            4 为 1 小时前，5 为 2 小时前，6 为 1 天前，7 为 2 天前。
        :return: 更新后的日程字典数据。
        """

        payload = {
            "schedule": {
                "name": name,
                "start_timestamp": start_timestamp,
                "end_timestamp": end_timestamp,
                "jump_channel_id": jump_channel_id,
                "reminder_id": remind_type,
            }
        }
        route = Route(
            "PATCH",
            "/channels/{channel_id}/schedules/{schedule_id}",
            channel_id=channel_id,
            schedule_id=schedule_id,
        )
        return await self._http.request(route, json=payload)

    async def delete_schedule(self, channel_id: str, schedule_id: str) -> str:
        """删除日程，要求操作人具备频道管理权限（机器人需要管理员权限）。

        :param channel_id: 日程所属子频道 ID。
        :param schedule_id: 要删除的日程 ID。
        :return: 响应字符串。
        """

        route = Route(
            "DELETE",
            "/channels/{channel_id}/schedules/{schedule_id}",
            channel_id=channel_id,
            schedule_id=schedule_id,
        )
        return await self._http.request(route)
