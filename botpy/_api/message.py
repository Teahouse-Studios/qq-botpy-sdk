# -*- coding: utf-8 -*-
from collections.abc import Sequence
from typing import Any, BinaryIO, Dict, Mapping, Optional, Union

from ..http import Route
from ..protocol.errors import ApiError, recall_error_from_api_error
from ..protocol.message import StreamInputState, normalize_suggest_prompt
from ..types import emoji, message, pins_message, reaction
from ..types.inline import normalize_keyboard
from .base import read_file_image


class MessageAPIMixin:
    """频道、频道私聊、群聊、单聊消息收发、撤回、流式消息、表态与精华相关接口。"""

    async def get_message(self, channel_id: str, message_id: str) -> message.MessagePayload:
        """获取指定子频道消息。

        :param channel_id: 消息所在子频道 ID。
        :param message_id: 目标消息 ID。
        :return: 消息字典数据。
        """

        route = Route(
            "GET",
            "/channels/{channel_id}/messages/{message_id}",
            channel_id=channel_id,
            message_id=message_id,
        )
        return await self._http.request(route)

    async def post_message(
        self,
        channel_id: str,
        content: str = None,
        embed: message.Embed = None,
        ark: message.Ark = None,
        message_reference: message.Reference = None,
        image: str = None,
        file_image: Union[bytes, BinaryIO, str] = None,
        msg_id: str = None,
        event_id: str = None,
        markdown: message.MarkdownPayload = None,
        keyboard: message.Keyboard = None,
        **extra,
    ) -> message.Message:
        """向子频道发送消息。

        调用前要求机器人在目标子频道具备发送消息权限并保持 WebSocket Gateway 在线。
        被动回复有效期为 5 分钟，主动推送消息每个子频道每日限 2 条。

        :param channel_id: 目标子频道 ID。
        :param content: 纯文本消息内容。
        :param embed: Embed 消息数据。
        :param ark: ARK 模板消息数据。
        :param message_reference: 引用消息数据。
        :param image: 图片地址。
        :param file_image: 本机图片路径、二进制数据或文件对象。
        :param msg_id: 被动回复的消息 ID。
        :param event_id: 被动回复的事件 ID。
        :param markdown: Markdown 消息数据。
        :param keyboard: 内联键盘数据。
        :return: 消息字典数据。
        """

        file_image = await read_file_image(file_image)
        payload = {
            "content": content,
            "embed": embed,
            "ark": ark,
            "message_reference": message_reference,
            "image": image,
            "file_image": file_image,
            "msg_id": msg_id,
            "event_id": event_id,
            "markdown": markdown,
            "keyboard": keyboard,
        }
        payload.update(extra)
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/channels/{channel_id}/messages", channel_id=channel_id)
        return await self._request_message(route, json=payload)

    async def recall_message(self, channel_id: str, message_id: str, hidetip: bool = False) -> str:
        """撤回子频道消息。

        管理员可撤回普通成员的消息，频道主可撤回所有成员的消息。

        :param channel_id: 消息所在子频道 ID。
        :param message_id: 要撤回的消息 ID。
        :param hidetip: 是否隐藏撤回提示小灰条，默认为 ``False``。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        params = {"hidetip": str(hidetip).lower()}
        route = Route(
            "DELETE",
            "/channels/{channel_id}/messages/{message_id}",
            channel_id=channel_id,
            message_id=message_id,
        )
        return await self._http.request(route, params=params)

    async def recall_group_message(self, group_openid: str, message_id: str) -> str:
        """撤回机器人在群聊中发送的消息，发送超过 2 分钟的消息不可撤回。

        失败时按平台错误代码抛出对应的 :class:`~botpy.protocol.MessageRecallError` 子类，
        包括 40062003（无权限）、40064004（超出撤回时限）、40064009（已被其他成员撤回）、
        40064010（已被当前机器人撤回）与 50065001（可稍后重试）。

        :param group_openid: 群聊 OpenID。
        :param message_id: 要撤回的消息 ID。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        route = Route(
            "DELETE",
            "/v2/groups/{group_openid}/messages/{message_id}",
            group_openid=group_openid,
            message_id=message_id,
        )
        try:
            return await self._http.request(route)
        except ApiError as exc:
            mapped = recall_error_from_api_error(exc)
            if mapped is exc:
                raise
            raise mapped from exc

    async def recall_c2c_message(self, openid: str, message_id: str) -> str:
        """撤回机器人在单聊中发送的消息，超出撤回时限等失败时抛出对应的撤回异常。

        :param openid: 目标用户 OpenID。
        :param message_id: 要撤回的消息 ID。
        :return: 成功执行时返回 ``None`` 或空响应。
        """

        route = Route(
            "DELETE",
            "/v2/users/{openid}/messages/{message_id}",
            openid=openid,
            message_id=message_id,
        )
        try:
            return await self._http.request(route)
        except ApiError as exc:
            mapped = recall_error_from_api_error(exc)
            if mapped is exc:
                raise
            raise mapped from exc

    async def post_keyboard_message(
        self,
        channel_id: str,
        keyboard: message.KeyboardPayload = None,
        markdown: message.MarkdownPayload = None,
    ) -> message.Message:
        """向子频道发送携带内联键盘的消息。

        :param channel_id: 目标子频道 ID。
        :param keyboard: 内联键盘数据。
        :param markdown: Markdown 消息数据。
        :return: 消息字典数据。
        """

        payload = {"keyboard": keyboard, "markdown": markdown}
        route = Route("POST", "/channels/{channel_id}/messages", channel_id=channel_id)
        return await self._request_message(route, json=payload)

    async def patch_guild_message(
        self,
        channel_id: str,
        patch_msg_id: str,
        msg_id: Optional[str] = None,
        event_id: Optional[str] = None,
        markdown: Optional[message.MarkdownPayload] = None,
        keyboard: Optional[message.KeyboardPayload] = None,
    ) -> message.Message:
        """修改子频道中的 Markdown 消息，调用前需要向平台申请权限。

        :param channel_id: 目标子频道 ID。
        :param patch_msg_id: 要修改的消息 ID。
        :param msg_id: 被动回复的消息 ID。
        :param event_id: 被动回复的事件 ID。
        :param markdown: Markdown 消息数据。
        :param keyboard: 内联键盘数据。
        :return: 更新后的消息字典数据。
        """

        payload: Dict[str, Any] = {
            "msg_id": msg_id,
            "event_id": event_id,
            "markdown": markdown,
            "keyboard": keyboard,
        }
        payload = {key: value for key, value in payload.items() if value is not None}
        if isinstance(payload.get("keyboard"), Mapping):
            payload["keyboard"] = normalize_keyboard(payload["keyboard"])
        route = Route(
            "PATCH",
            "/channels/{channel_id}/messages/{patch_msg_id}",
            channel_id=channel_id,
            patch_msg_id=patch_msg_id,
        )
        return await self._http.request(route, json=payload)

    async def create_dms(self, guild_id: str, user_id: str) -> message.DmsPayload:
        """创建频道私聊会话。

        :param guild_id: 来源频道 ID。
        :param user_id: 目标用户 ID。
        :return: 频道私聊会话字典数据。
        """

        payload = {"recipient_id": user_id, "source_guild_id": guild_id}
        route = Route("POST", "/users/@me/dms")
        return await self._http.request(route, json=payload)

    async def post_dms(
        self,
        guild_id: str,
        content: str = None,
        embed: message.Embed = None,
        ark: message.Ark = None,
        message_reference: message.Reference = None,
        image: str = None,
        file_image: Union[bytes, BinaryIO, str] = None,
        msg_id: str = None,
        event_id: str = None,
        markdown: message.MarkdownPayload = None,
        keyboard: message.Keyboard = None,
        **extra,
    ) -> message.Message:
        """发送频道私聊消息。

        调用前要求机器人保持 WebSocket Gateway 在线。
        被动回复有效期为 5 分钟，主动推送消息每日限 2 条。

        :param guild_id: 频道私聊会话 ID，可由 ``create_dms`` 返回值获取。
        :param content: 纯文本消息内容。
        :param embed: Embed 消息数据。
        :param ark: ARK 模板消息数据。
        :param message_reference: 引用消息数据。
        :param image: 图片地址。
        :param file_image: 本机图片路径、二进制数据或文件对象。
        :param msg_id: 被动回复的消息 ID。
        :param event_id: 被动回复的事件 ID。
        :param markdown: Markdown 消息数据。
        :param keyboard: 内联键盘数据。
        :return: 消息字典数据。
        """

        file_image = await read_file_image(file_image)
        payload = {
            "content": content,
            "embed": embed,
            "ark": ark,
            "message_reference": message_reference,
            "image": image,
            "file_image": file_image,
            "msg_id": msg_id,
            "event_id": event_id,
            "markdown": markdown,
            "keyboard": keyboard,
        }
        payload.update(extra)
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/dms/{guild_id}/messages", guild_id=guild_id)
        return await self._request_message(route, json=payload)

    async def put_reaction(self, channel_id: str, message_id: str, emoji_type: emoji.EmojiType, emoji_id: str) -> str:
        """为指定消息添加表情表态。

        :param channel_id: 消息所在子频道 ID。
        :param message_id: 目标消息 ID。
        :param emoji_type: 表情类型，1 为系统表情，2 为 Emoji 表情。
        :param emoji_id: 表情 ID，参见
            ``https://bot.q.qq.com/wiki/develop/api/openapi/emoji/model.html#emoji-%E5%88%97%E8%A1%A8``。
        :return: 成功执行时返回空字符串。
        """

        route = Route(
            "PUT",
            "/channels/{channel_id}/messages/{message_id}/reactions/{type}/{id}",
            channel_id=channel_id,
            message_id=message_id,
            type=emoji_type,
            id=emoji_id,
        )
        return await self._http.request(route)

    async def delete_reaction(self, channel_id: str, message_id: str, emoji_type: emoji.EmojiType, emoji_id: str):
        """删除指定消息的表情表态。

        :param channel_id: 消息所在子频道 ID。
        :param message_id: 目标消息 ID。
        :param emoji_type: 表情类型，1 为系统表情，2 为 Emoji 表情。
        :param emoji_id: 表情 ID，参见
            ``https://bot.q.qq.com/wiki/develop/api/openapi/emoji/model.html#emoji-%E5%88%97%E8%A1%A8``。
        :return: 成功执行时返回空字符串。
        """

        route = Route(
            "DELETE",
            "/channels/{channel_id}/messages/{message_id}/reactions/{type}/{id}",
            channel_id=channel_id,
            message_id=message_id,
            type=emoji_type,
            id=emoji_id,
        )
        return await self._http.request(route)

    async def get_reaction_users(
        self,
        channel_id: str,
        message_id: str,
        emoji_type: emoji.EmojiType,
        emoji_id: str,
        cookie: str = None,
        limit: int = 20,
    ) -> reaction.ReactionUsers:
        """分页获取对指定消息添加表情表态的用户列表。

        :param channel_id: 消息所在子频道 ID。
        :param message_id: 目标消息 ID。
        :param emoji_type: 表情类型，1 为系统表情，2 为 Emoji 表情。
        :param emoji_id: 表情 ID。
        :param cookie: 上一次请求返回的分页游标，首次请求不需要填写。
        :param limit: 返回的最大用户数（1 到 100），默认为 20。
        :return: 表情表态用户列表字典数据。
        """

        route = Route(
            "GET",
            "/channels/{channel_id}/messages/{message_id}/reactions/{type}/{id}",
            channel_id=channel_id,
            message_id=message_id,
            type=emoji_type,
            id=emoji_id,
        )
        params = {"limit": limit, "cookie": cookie} if cookie else {"limit": limit}
        return await self._http.request(route, params=params)

    async def put_pin(self, channel_id: str, message_id: str) -> pins_message.PinsMessage:
        """在子频道内添加精华消息。

        每个子频道最多设置 20 条精华消息，仅可见消息可设为精华，
        返回的 ``message_ids`` 包含本次请求后子频道内的全部精华消息 ID。

        :param channel_id: 目标子频道 ID。
        :param message_id: 要设为精华的消息 ID。
        :return: 子频道精华消息字典数据。
        """

        route = Route(
            "PUT",
            "/channels/{channel_id}/pins/{message_id}",
            channel_id=channel_id,
            message_id=message_id,
        )
        return await self._http.request(route, json={})

    async def delete_pin(self, channel_id: str, message_id: str):
        """删除子频道内的精华消息。

        :param channel_id: 目标子频道 ID。
        :param message_id: 要移除精华状态的消息 ID，传入 ``"all"`` 时删除子频道内全部精华消息。
        :return: 成功执行时返回空字符串。
        """

        route = Route(
            "DELETE",
            "/channels/{channel_id}/pins/{message_id}",
            channel_id=channel_id,
            message_id=message_id,
        )
        return await self._http.request(route)

    async def get_pins(self, channel_id: str) -> pins_message.PinsMessage:
        """获取子频道内的全部精华消息。

        :param channel_id: 目标子频道 ID。
        :return: ``PinsMessage`` 字典数据。
        """

        route = Route("GET", "/channels/{channel_id}/pins", channel_id=channel_id)
        return await self._http.request(route)

    async def post_group_message(
        self,
        group_openid: str,
        msg_type: int = 0,
        content: str = None,
        embed: message.Embed = None,
        ark: message.Ark = None,
        message_reference: message.Reference = None,
        media: message.Media = None,
        msg_id: str = None,
        msg_seq: int = 1,
        event_id: str = None,
        markdown: message.MarkdownPayload = None,
        keyboard: message.KeyboardPayload = None,
        card: message.MessageCard = None,
        **extra,
    ) -> message.Message:
        """发送群聊消息。

        被动回复有效期为 60 分钟，每条群消息默认最多回复 5 次（机器人开发者为群主或管理员时为 50 次）。
        群消息的 ``msg_id`` 也可用于单聊回复发送者，且与群内回复共用次数上限。
        ``event_id`` 支持 ``INTERACTION_CREATE``、``GROUP_ADD_ROBOT`` 和 ``GROUP_BOT_RECV_SCOPE_CHANGE`` 事件。

        :param group_openid: 目标群聊的 OpenID。
        :param msg_type: 消息类型，0 为文本，2 为 Markdown，7 为富媒体，8 为图文卡片。
        :param content: 纯文本消息内容。
        :param embed: Embed 消息数据。
        :param ark: ARK 模板消息数据。
        :param message_reference: 引用消息数据。
        :param media: 富媒体消息数据，``msg_type=7`` 时填写。
        :param msg_id: 被动回复的消息 ID。
        :param msg_seq: 回复消息序号，与 ``msg_id`` 联合去重，默认为 1。
        :param event_id: 被动回复的事件 ID，与 ``msg_id`` 二选一。
        :param markdown: Markdown 消息数据，``msg_type=2`` 时填写。
        :param keyboard: 内嵌键盘数据。
        :param card: 图文卡片数据，``msg_type=8`` 时填写。
        :return: 平台返回的消息响应字典。
        """

        payload = {
            "msg_type": msg_type,
            "content": content,
            "embed": embed,
            "ark": ark,
            "message_reference": message_reference,
            "media": media,
            "msg_id": msg_id,
            "msg_seq": msg_seq,
            "event_id": event_id,
            "markdown": markdown,
            "keyboard": keyboard,
            "card": card,
        }
        payload.update(extra)
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/v2/groups/{group_openid}/messages", group_openid=group_openid)
        # 被动回复的重试与幂等控制由 MessageSendPolicy 统一管理，此处保持单次 POST 请求。
        return await self._request_message(route, json=payload)

    async def post_c2c_message(
        self,
        openid: str,
        msg_type: int = 0,
        content: str = None,
        embed: message.Embed = None,
        ark: message.Ark = None,
        message_reference: message.Reference = None,
        media: message.Media = None,
        msg_id: str = None,
        msg_seq: int = 1,
        event_id: str = None,
        markdown: message.MarkdownPayload = None,
        keyboard: message.KeyboardPayload = None,
        card: message.MessageCard = None,
        input_notify: message.InputNotify = None,
        is_wakeup: bool = None,
        suggest_prompt: Optional[Sequence[Union[str, message.SuggestPrompt]]] = None,
        **extra,
    ) -> message.Message:
        """发送单聊消息。

        被动回复有效期为 60 分钟，每条单聊消息最多回复 4 次。
        传入群消息 ``msg_id`` 时按群聊规则计算次数并与群内回复共用上限。
        ``event_id`` 支持 ``INTERACTION_CREATE``、``C2C_MSG_RECEIVE`` 和 ``FRIEND_ADD`` 事件。

        :param openid: 目标用户的 OpenID。
        :param msg_type: 消息类型，0 为文本，2 为 Markdown，6 为输入状态，7 为富媒体，8 为图文卡片。
        :param content: 纯文本消息内容。
        :param embed: Embed 消息数据。
        :param ark: ARK 模板消息数据。
        :param message_reference: 引用消息数据。
        :param media: 富媒体消息数据，``msg_type=7`` 时填写。
        :param msg_id: 被动回复的消息 ID。
        :param msg_seq: 回复消息序号，与 ``msg_id`` 联合去重，默认为 1。
        :param event_id: 被动回复的事件 ID，与 ``msg_id`` 二选一。
        :param markdown: Markdown 消息数据，``msg_type=2`` 时填写。
        :param keyboard: 内嵌键盘数据。
        :param card: 图文卡片数据，``msg_type=8`` 时填写。
        :param input_notify: 输入状态通知数据，``msg_type=6`` 时填写。
        :param is_wakeup: 是否为互动召回消息，与 ``msg_id`` 和 ``event_id`` 互斥。
        :param suggest_prompt: 自动建议列表，仅支持文本（0）和 Markdown（2）消息，最多 3 条，每条最多 20 个字符且非空。
        :return: 平台返回的消息响应字典。
        :raises TypeError: ``suggest_prompt`` 类型不符合要求时抛出。
        :raises ValueError: ``suggest_prompt`` 用于不支持的消息类型或内容超出限制时抛出。
        """

        raw_suggest_prompt = suggest_prompt if suggest_prompt is not None else extra.get("suggest_prompt")
        normalized_suggest_prompt = None
        if raw_suggest_prompt is not None:
            if isinstance(msg_type, bool) or not isinstance(msg_type, int) or int(msg_type) not in (0, 2):
                raise ValueError("suggest_prompt 仅支持文本（msg_type=0）与 Markdown（msg_type=2）消息")
            normalized_suggest_prompt = normalize_suggest_prompt(raw_suggest_prompt)

        payload = {
            "msg_type": msg_type,
            "content": content,
            "embed": embed,
            "ark": ark,
            "message_reference": message_reference,
            "media": media,
            "msg_id": msg_id,
            "msg_seq": msg_seq,
            "event_id": event_id,
            "markdown": markdown,
            "keyboard": keyboard,
            "card": card,
            "input_notify": input_notify,
            "is_wakeup": is_wakeup,
        }
        payload.update(extra)
        if normalized_suggest_prompt is not None:
            payload["suggest_prompt"] = normalized_suggest_prompt
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/v2/users/{openid}/messages", openid=openid)
        # 被动回复的重试与幂等控制由 MessageSendPolicy 统一管理，此处保持单次 POST 请求。
        return await self._request_message(route, json=payload)

    async def post_c2c_typing(
        self,
        openid: str,
        input_second: int = 60,
        msg_id: str = None,
        msg_seq: int = 1,
    ) -> message.Message:
        """向单聊用户发送输入状态通知。"""

        payload = {
            "msg_type": 6,
            "input_notify": {"input_type": 1, "input_second": input_second},
            "msg_seq": msg_seq,
        }
        if msg_id:
            payload["msg_id"] = msg_id
        route = Route("POST", "/v2/users/{openid}/messages", openid=openid)
        return await self._request_message(route, json=payload)

    async def post_c2c_stream_message(
        self,
        openid: str,
        *,
        input_mode: str,
        input_state: int,
        content_type: str,
        content_raw: str,
        event_id: Optional[str] = None,
        msg_id: Optional[str] = None,
        msg_seq: int,
        index: int,
        stream_msg_id: Optional[str] = None,
        is_wakeup: Optional[bool] = None,
        suggest_prompt: Optional[Sequence[Union[str, message.SuggestPrompt]]] = None,
    ) -> message.Message:
        """发送或更新一帧单聊流式消息。

        ``input_state`` 取值为 1（生成中）、10（生成结束）、11（自动建议生成中）和 20（消息发送完成）。
        需要携带自动建议时，正文结束后直接进入状态 11 或状态 20（跳过状态 10），并仅在状态 20 的帧中
        携带 ``suggest_prompt``。

        :param openid: 目标用户的 OpenID。
        :param input_mode: 输入模式，支持 ``append`` 和 ``replace``。
        :param input_state: 流式状态值，可使用 :class:`~botpy.protocol.StreamInputState`。
        :param content_type: 内容格式，支持 ``text`` 和 ``markdown``。
        :param content_raw: 当前分片的正文内容。
        :param event_id: 被动回复的事件 ID，与 ``msg_id`` 二选一。
        :param msg_id: 被动回复的消息 ID，与 ``event_id`` 二选一。
        :param msg_seq: 消息序号，用于去重。
        :param index: 分片序号，从 0 开始递增。
        :param stream_msg_id: 流式消息 ID，首片由服务端返回，后续分片必须携带。
        :param is_wakeup: 是否为互动召回消息，为 ``True`` 时不校验被动回复有效期。
        :param suggest_prompt: 自动建议列表，仅可在 ``input_state=20`` 时携带，最多 3 条，每条最多 20 个字符且非空。
        :return: 平台返回的流式消息响应字典。
        :raises TypeError: ``input_state``、``is_wakeup`` 或 ``suggest_prompt`` 类型不符合要求时抛出。
        :raises ValueError: 非状态 20 携带 ``suggest_prompt`` 或自动建议内容超出限制时抛出。
        """

        if isinstance(input_state, bool) or not isinstance(input_state, int):
            raise TypeError("input_state 必须为整数")
        if is_wakeup is not None and not isinstance(is_wakeup, bool):
            raise TypeError("is_wakeup 必须为布尔值或 None")
        normalized_suggest_prompt = None
        if suggest_prompt is not None:
            if int(input_state) != int(StreamInputState.COMPLETED):
                raise ValueError("suggest_prompt 仅允许在 input_state=20（StreamInputState.COMPLETED）时携带")
            normalized_suggest_prompt = normalize_suggest_prompt(suggest_prompt)

        payload = {
            "input_mode": input_mode,
            "input_state": int(input_state),
            "content_type": content_type,
            "content_raw": content_raw,
            "event_id": event_id,
            "msg_id": msg_id,
            "msg_seq": msg_seq,
            "index": index,
            "stream_msg_id": stream_msg_id,
            "is_wakeup": is_wakeup,
            "suggest_prompt": normalized_suggest_prompt,
        }
        payload = {key: value for key, value in payload.items() if value is not None}
        route = Route("POST", "/v2/users/{openid}/stream_messages", openid=openid)
        return await self._request_message(route, json=payload)
