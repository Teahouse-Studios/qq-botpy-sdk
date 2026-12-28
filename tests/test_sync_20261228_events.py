# -*- coding: utf-8 -*-
"""20261228 事件、消息模型、交互模型、Intents 与中间件同步单元测试。"""

import asyncio
from typing import get_type_hints
import unittest

import botpy.protocol as protocol
from botpy.client import Client
from botpy.connection import ConnectionState
from botpy.flags import Intents
from botpy.interaction import Interaction
from botpy.manage import C2CManageEvent, SubscribeMessageStatusEvent
from botpy.message import C2CMessage, GroupMessage
from botpy.middleware import (
    content_sanitizer,
    create_middleware_context,
    mention_gate,
    run_middleware_chain,
)
from botpy.protocol import (
    InboundInteraction,
    InboundInteractionResolved,
    InboundMention,
    InboundMessage,
    MessageType,
    NudgeInfo,
    NudgeUser,
    ReplyTarget,
    SubscribeMessageStatus,
    SubscribeMessageTemplateResult,
    normalize_inbound_interaction,
    normalize_inbound_message,
    normalize_subscribe_message_status,
    parse_gateway_event,
    parse_nudge,
)
from botpy.protocol import message as protocol_message
from botpy.types import gateway as types_gateway
from botpy.types import interaction as types_interaction
from botpy.types import message as types_message


class _DummyLogger:
    def __init__(self):
        self.errors = []

    def error(self, message, *args):
        self.errors.append(message % args if args else message)


class NudgeEventModelTests(unittest.TestCase):
    """覆盖 G-03 单聊与群聊戳一戳事件解析测试。"""

    def test_message_type_nudge_and_typed_dicts_are_exported(self):
        self.assertEqual(104, int(MessageType.NUDGE))
        self.assertEqual(104, int(MessageType.nudge))
        self.assertIs(protocol_message.MessageType, types_message.MessageType)
        self.assertIs(MessageType, types_message.MessageType)

        for name in (
            "C2CNudgeUser",
            "GroupNudgeUser",
            "NudgeUser",
            "Nudge",
            "C2CUser",
            "GroupUser",
            "GroupMentionsUser",
        ):
            with self.subTest(symbol=name):
                self.assertTrue(hasattr(types_gateway, name))
                self.assertTrue(hasattr(types_message, name))

        self.assertIn("nudge", types_gateway.MessageExtras.__annotations__)
        self.assertIn("message_type", types_gateway.MessageExtras.__annotations__)
        self.assertIn("from", types_gateway.Nudge.__annotations__)
        self.assertIn("to", types_gateway.Nudge.__annotations__)
        self.assertIn("action", types_gateway.Nudge.__annotations__)

    def test_c2c_nudge_event_normalizes_and_builds_c2c_message(self):
        payload = {
            "op": 0,
            "s": 10,
            "id": "evt-c2c-nudge",
            "t": "C2C_MESSAGE_CREATE",
            "d": {
                "id": "ROBOT1.0_c2c_nudge",
                "content": "小华戳了戳你",
                "timestamp": "2026-12-24T21:50:16+08:00",
                "author": {
                    "id": "USER_OPENID",
                    "username": "小华",
                    "user_openid": "USER_OPENID",
                    "union_openid": "USER_UNION_OPENID",
                },
                "message_type": 104,
                "nudge": {
                    "from": {
                        "id": "USER_OPENID",
                        "username": "小华",
                        "user_openid": "USER_OPENID",
                        "union_openid": "USER_UNION_OPENID",
                    },
                    "to": {
                        "id": "BOT_OPENID",
                        "username": "机器人123",
                        "user_openid": "BOT_OPENID",
                        "union_openid": "BOT_UNION_OPENID",
                    },
                    "action": "戳一戳",
                },
            },
        }

        inbound = normalize_inbound_message(parse_gateway_event(payload))
        self.assertIsNotNone(inbound)
        self.assertEqual(MessageType.NUDGE, inbound.message_type)
        self.assertIsInstance(inbound.nudge, NudgeInfo)
        self.assertEqual("戳一戳", inbound.nudge.action)
        self.assertEqual("USER_OPENID", inbound.nudge.from_user.user_openid)
        self.assertEqual("小华", inbound.nudge.from_user.username)
        self.assertEqual("USER_UNION_OPENID", inbound.nudge.from_user.union_openid)
        self.assertEqual("BOT_OPENID", inbound.nudge.to_user.id)
        self.assertEqual("机器人123", inbound.nudge.to_user.username)
        # 同时兼容按原始字段名称读取。
        self.assertIn("from", inbound.nudge)
        self.assertEqual("USER_OPENID", inbound.nudge["from"]["user_openid"])
        self.assertEqual("BOT_OPENID", inbound.nudge.get("to").get("id"))
        self.assertEqual("戳一戳", inbound.nudge["action"])
        self.assertEqual(payload["d"]["nudge"], inbound.nudge.raw)
        self.assertEqual(payload["d"]["nudge"], inbound.metadata["nudge"])

        direct = C2CMessage(None, "evt-c2c-nudge", payload["d"])
        from_in = C2CMessage.from_inbound(None, inbound)
        for msg in (direct, from_in):
            self.assertEqual(104, msg.message_type)
            self.assertIsInstance(msg.nudge, NudgeInfo)
            self.assertEqual("USER_OPENID", msg.nudge.from_user.user_openid)
            self.assertEqual("BOT_OPENID", msg.nudge.to_user.user_openid)
            self.assertEqual("戳一戳", msg.nudge.action)

    def test_group_nudge_event_for_at_and_full_mode_and_manual_from_inbound(self):
        raw_data = {
            "id": "ROBOT1.0_grp_nudge",
            "content": "小华戳了戳你",
            "timestamp": "2026-12-24T21:53:39+08:00",
            "author": {
                "id": "MEMBER_OPENID",
                "username": "小华",
                "member_openid": "MEMBER_OPENID",
                "member_nickname": "小华",
                "union_openid": "USER_UNION_OPENID",
            },
            "group_openid": "GROUP_OPENID",
            "message_type": 104,
            "nudge": {
                "from": {
                    "id": "MEMBER_OPENID",
                    "username": "小华",
                    "member_openid": "MEMBER_OPENID",
                    "member_nickname": "小华",
                    "union_openid": "USER_UNION_OPENID",
                },
                "to": {
                    "id": "BOT_MEMBER_OPENID",
                    "username": "机器人123",
                    "bot": True,
                    "member_openid": "BOT_MEMBER_OPENID",
                    "is_you": True,
                    "member_nickname": "机器人123",
                    "union_openid": "BOT_UNION_OPENID",
                },
                "action": "戳一戳",
            },
            "union_group_openid": "GROUP_UNION_OPENID",
        }

        for event_type in ("GROUP_AT_MESSAGE_CREATE", "GROUP_MESSAGE_CREATE"):
            with self.subTest(event_type=event_type):
                inbound = normalize_inbound_message(
                    parse_gateway_event({"op": 0, "id": "evt-grp", "t": event_type, "d": raw_data})
                )
                self.assertIsNotNone(inbound)
                self.assertEqual(104, inbound.message_type)
                self.assertEqual("MEMBER_OPENID", inbound.nudge.from_user.member_openid)
                self.assertEqual("小华", inbound.nudge.from_user.member_nickname)
                self.assertTrue(inbound.nudge.to_user.bot)
                self.assertTrue(inbound.nudge.to_user.is_you)
                self.assertEqual("BOT_MEMBER_OPENID", inbound.nudge["to"]["member_openid"])

                view = GroupMessage.from_inbound(None, inbound)
                self.assertEqual(104, view.message_type)
                self.assertTrue(view.nudge.to_user.is_you)
                self.assertEqual("GROUP_UNION_OPENID", view.union_group_openid)

        # 手动构造不包含 raw.nudge 的 InboundMessage 时，from_inbound 仍保留结构化字段。
        manual_nudge = NudgeInfo(
            from_user=NudgeUser(id="m1", member_openid="m1", username="甲"),
            to_user=NudgeUser(id="bot", member_openid="bot", bot=True, is_you=True),
            action="戳一戳",
        )
        manual_inbound = InboundMessage(
            id="m-manual",
            content="甲戳了戳你",
            reply_target=ReplyTarget(scope="group", target_id="g1", message_id="m-manual"),
            event_type="GROUP_AT_MESSAGE_CREATE",
            message_type=MessageType.NUDGE,
            nudge=manual_nudge,
        )
        manual_view = GroupMessage.from_inbound(None, manual_inbound)
        self.assertEqual(104, manual_view.message_type)
        self.assertIs(manual_nudge, manual_view.nudge)
        self.assertIs(manual_nudge, parse_nudge(manual_nudge))
        self.assertIsNone(parse_nudge("invalid"))


class GroupMentionsAndSanitizerTests(unittest.IsolatedAsyncioTestCase):
    """覆盖 G-06 GroupMentionsUser 与中间件清理测试。"""

    def test_group_message_and_inbound_preserve_is_you_and_scope(self):
        raw_data = {
            "id": "msg-mention-1",
            "content": "<@7A3B9C1D5E2F4A6B8C0D1E3F5A7B9C2D> <@all> 早上好",
            "group_openid": "group-1",
            "author": {"member_openid": "sender-1", "username": "小明"},
            "mentions": [
                {
                    "id": "7A3B9C1D5E2F4A6B8C0D1E3F5A7B9C2D",
                    "username": "测试机器人",
                    "bot": True,
                    "member_openid": "7A3B9C1D5E2F4A6B8C0D1E3F5A7B9C2D",
                    "member_role": "admin",
                    "is_you": True,
                    "scope": "single",
                    "member_nickname": "小助手",
                },
                {
                    "id": "all",
                    "username": "全体成员",
                    "bot": False,
                    "is_you": False,
                    "scope": "all",
                },
            ],
        }

        inbound = normalize_inbound_message(
            parse_gateway_event({"op": 0, "id": "evt-m", "t": "GROUP_MESSAGE_CREATE", "d": raw_data})
        )
        self.assertIsNotNone(inbound)
        self.assertEqual(2, len(inbound.mentions))
        self.assertIsInstance(inbound.mentions[0], InboundMention)
        self.assertTrue(inbound.mentions[0].is_you)
        self.assertEqual("single", inbound.mentions[0].scope)
        self.assertEqual("小助手", inbound.mentions[0].member_nickname)
        self.assertFalse(inbound.mentions[1].is_you)
        self.assertEqual("all", inbound.mentions[1].scope)
        self.assertEqual("all", inbound.mentions[1]["scope"])

        direct = GroupMessage(None, "evt-m", raw_data)
        from_in = GroupMessage.from_inbound(None, inbound)
        for msg in (direct, from_in):
            self.assertEqual(2, len(msg.mentions))
            self.assertIsInstance(msg.mentions[0], GroupMessage._User)
            self.assertTrue(msg.mentions[0].is_you)
            self.assertEqual("single", msg.mentions[0].scope)
            self.assertEqual("admin", msg.mentions[0].member_role)
            self.assertFalse(msg.mentions[1].is_you)
            self.assertEqual("all", msg.mentions[1].scope)

    async def test_sanitizer_and_mention_gate_with_group_full_mode_mentions(self):
        client = type("ClientStub", (), {"app_id": "102057050"})()
        bot_openid = "7A3B9C1D5E2F4A6B8C0D1E3F5A7B9C2D"
        raw_data = {
            "id": "msg-2",
            "content": f"<@{bot_openid}>   帮我查一下 <user@example.com> ",
            "group_openid": "group-1",
            "author": {"member_openid": "sender-1", "username": "小明"},
            "mentions": [
                {
                    "id": bot_openid,
                    "member_openid": bot_openid,
                    "is_you": True,
                    "scope": "single",
                }
            ],
        }
        inbound = normalize_inbound_message(
            parse_gateway_event({"op": 0, "id": "evt-2", "t": "GROUP_MESSAGE_CREATE", "d": raw_data})
        )
        ctx = create_middleware_context(client, inbound, _DummyLogger())
        await run_middleware_chain(
            (mention_gate(), content_sanitizer(collapse_whitespace=True)),
            ctx,
        )

        self.assertTrue(ctx.mention.was_mentioned)
        self.assertEqual("帮我查一下 <user@example.com>", ctx.message.content)

    async def test_sanitizer_handles_legacy_numeric_and_at_all_scope(self):
        client = type("ClientStub", (), {"app_id": "12345"})()
        msg_all = InboundMessage(
            id="m-all",
            content="<@all> <@!12345> <@12345> 大家好",
            reply_target=ReplyTarget(scope="group", target_id="g1", message_id="m-all"),
            event_type="GROUP_MESSAGE_CREATE",
            mentions=[InboundMention(is_you=True, scope="all")],
        )
        ctx = create_middleware_context(client, msg_all, _DummyLogger())
        await run_middleware_chain((content_sanitizer(strip_bot_mention=True),), ctx)
        self.assertEqual("大家好", ctx.message.content)

        # 未标记 is_you 时仅 strip_all_mentions 会剥离 <@all> 和其他成员提及。
        msg_other = InboundMessage(
            id="m-other",
            content="<@all> <@abc_def-99> 通知",
            reply_target=ReplyTarget(scope="group", target_id="g1", message_id="m-other"),
            event_type="GROUP_MESSAGE_CREATE",
            mentions=[InboundMention(member_openid="abc_def-99", is_you=False, scope="single")],
        )
        ctx_keep = create_middleware_context(client, msg_other, _DummyLogger())
        await run_middleware_chain((content_sanitizer(strip_bot_mention=True),), ctx_keep)
        self.assertEqual("<@all> <@abc_def-99> 通知", ctx_keep.message.content)

        ctx_strip_all = create_middleware_context(client, msg_other, _DummyLogger())
        await run_middleware_chain((content_sanitizer(strip_all_mentions=True),), ctx_strip_all)
        self.assertEqual("通知", ctx_strip_all.message.content)


class InteractionModelAndTypesTests(unittest.TestCase):
    """覆盖 G-07 互动事件枚举、类型修正与字段解析测试。"""

    def test_interaction_enums_and_payload_field_types(self):
        self.assertEqual(1, int(types_interaction.InteractionType.PING))
        self.assertEqual(2, int(types_interaction.InteractionType.APPLICATION_COMMAND))
        self.assertEqual(10, int(types_interaction.InteractionType.HTTP_PROXY))
        self.assertEqual(11, int(types_interaction.InteractionType.INLINE_KEYBOARD))
        self.assertEqual(12, int(types_interaction.InteractionType.CALLBACK_COMMAND))
        self.assertEqual(13, int(types_interaction.InteractionType.MESSAGE_FEEDBACK))

        self.assertEqual(9, int(types_interaction.InteractionDataType.CHAT_INPUT_SEARCH))
        self.assertEqual(10, int(types_interaction.InteractionDataType.HTTP_PROXY))
        self.assertEqual(11, int(types_interaction.InteractionDataType.INLINE_KEYBOARD_BUTTON_CLICK))
        self.assertEqual(12, int(types_interaction.InteractionDataType.CALLBACK_COMMAND))
        self.assertEqual(13, int(types_interaction.InteractionDataType.MESSAGE_FEEDBACK))

        hints = get_type_hints(types_interaction.InteractionPayload)
        self.assertIs(str, hints["application_id"])
        self.assertIs(str, hints["guild_id"])
        self.assertIs(str, hints["channel_id"])
        self.assertIs(str, hints["timestamp"])

        resolved_hints = get_type_hints(types_interaction.InteractionDataResolved)
        for field_name in ("feedback_opt", "checked", "action", "message_scene", "authorize_data"):
            self.assertIn(field_name, resolved_hints)
        self.assertIs(types_interaction.InteractionResolved, types_interaction.InteractionDataResolved)

    def test_interaction_feedback_menu_story_and_authorize_parsing(self):
        feedback_payload = {
            "op": 0,
            "id": "evt-fb",
            "t": "INTERACTION_CREATE",
            "d": {
                "id": "inter-fb-1",
                "application_id": "1904842048",
                "type": 13,
                "scene": "c2c",
                "chat_type": 2,
                "timestamp": "2026-12-24T21:53:54+08:00",
                "user_openid": "USER_OPENID",
                "version": 1,
                "data": {
                    "type": 13,
                    "resolved": {
                        "button_data": "fb-callback",
                        "message_id": "bot-msg-1",
                        "feedback_opt": "LIKE",
                        "checked": 1,
                        "message_scene": {"ext": ["disable_net_search=1"]},
                    },
                },
            },
        }
        interaction = Interaction(None, "evt-fb", feedback_payload["d"])
        self.assertEqual(13, interaction.type)
        self.assertFalse(interaction.needs_acknowledge)
        self.assertEqual("LIKE", interaction.data.resolved.feedback_opt)
        self.assertEqual(1, interaction.data.resolved.checked)
        self.assertEqual({"ext": ["disable_net_search=1"]}, interaction.data.resolved.message_scene)
        self.assertEqual("bot-msg-1", interaction.data.resolved.message_id)

        unified = normalize_inbound_interaction(parse_gateway_event(feedback_payload))
        self.assertIsInstance(unified, InboundInteraction)
        self.assertIsInstance(unified.resolved, InboundInteractionResolved)
        self.assertFalse(unified.needs_acknowledge)
        self.assertEqual("1904842048", unified.application_id)
        self.assertEqual("LIKE", unified.resolved.feedback_opt)
        self.assertEqual(1, unified.resolved.checked)
        self.assertEqual({"ext": ["disable_net_search=1"]}, unified.resolved.message_scene)

        auth_payload = {
            "op": 0,
            "id": "evt-auth",
            "t": "INTERACTION_CREATE",
            "d": {
                "id": "inter-auth-1",
                "application_id": "102057050",
                "type": 18,
                "scene": "c2c",
                "timestamp": "2026-07-20T21:54:38+08:00",
                "user_openid": "USER_OPENID",
                "version": 1,
                "data": {
                    "type": 15,
                    "resolved": {
                        "action": "ENTER_STORY",
                        "authorize_data": {"opt_scene": "setting", "scope": "c2c_push"},
                    },
                },
            },
        }
        auth_inter = Interaction(None, "evt-auth", auth_payload["d"])
        self.assertEqual("ENTER_STORY", auth_inter.data.resolved.action)
        self.assertEqual({"opt_scene": "setting", "scope": "c2c_push"}, auth_inter.data.resolved.authorize_data)

        auth_unified = normalize_inbound_interaction(parse_gateway_event(auth_payload))
        self.assertEqual("ENTER_STORY", auth_unified.resolved.action)
        self.assertEqual({"opt_scene": "setting", "scope": "c2c_push"}, auth_unified.resolved.authorize_data)

        menu_inter = Interaction(None, "evt-menu", {"id": "inter-menu-1", "type": 12, "data": {"type": 12}})
        self.assertTrue(menu_inter.needs_acknowledge)
        self.assertIsNone(normalize_inbound_interaction(parse_gateway_event({"op": 0, "t": "READY", "d": {}})))


class BaselineEventSyncTests(unittest.IsolatedAsyncioTestCase):
    """覆盖 B-01、B-03、B-04、B-05 既有事件与附件字段解析测试。"""

    def test_b01_group_member_event_intent_bit_and_docs(self):
        intents = Intents(group_member_event=True)
        self.assertEqual(1 << 24, intents.value)
        self.assertTrue(Intents.all().group_member_event)
        self.assertTrue(Intents.default().group_member_event)
        self.assertIn("on_group_join_request", Intents.group_member_event.__doc__ or "")
        self.assertNotIn("on_group_join_request", Intents.public_messages.__doc__ or "")

    def test_b03_friend_add_and_del_preserve_scene_and_author_union_openid(self):
        add_payload = {
            "op": 0,
            "id": "evt-friend-add",
            "t": "FRIEND_ADD",
            "d": {
                "openid": "USER_OPENID",
                "timestamp": 1784570600,
                "scene": 2003,
                "scene_param": "callback_abc123",
                "short_code": "sc_xyz",
                "author": {"union_openid": "DB85A74E07BA08B5B44CD9ED332FCBD2"},
            },
        }
        raw_event = parse_gateway_event(add_payload)
        self.assertEqual(2003, raw_event.data["scene"])
        self.assertEqual("callback_abc123", raw_event.data["scene_param"])
        self.assertEqual("sc_xyz", raw_event.data["short_code"])
        self.assertEqual("DB85A74E07BA08B5B44CD9ED332FCBD2", raw_event.data["author"]["union_openid"])

        dispatched = []
        state = ConnectionState(lambda name, value: dispatched.append((name, value)), None)
        state.parsers["friend_add"](add_payload)
        name, event = dispatched[-1]
        self.assertEqual("friend_add", name)
        self.assertIsInstance(event, C2CManageEvent)
        self.assertEqual("USER_OPENID", event.openid)
        self.assertEqual(2003, event.scene)
        self.assertEqual("callback_abc123", event.scene_param)
        self.assertEqual("sc_xyz", event.short_code)
        self.assertEqual("DB85A74E07BA08B5B44CD9ED332FCBD2", event.author.union_openid)
        self.assertEqual("DB85A74E07BA08B5B44CD9ED332FCBD2", event.author["union_openid"])
        self.assertEqual("DB85A74E07BA08B5B44CD9ED332FCBD2", event.author.get("union_openid"))
        self.assertEqual("DB85A74E07BA08B5B44CD9ED332FCBD2", event.union_openid)

        del_without_author = C2CManageEvent(None, "evt-del", {"openid": "USER_OPENID", "timestamp": 1784570601})
        self.assertIsNone(del_without_author.scene)
        self.assertIsNone(del_without_author.author.union_openid)
        self.assertIsNone(del_without_author.union_openid)

    def test_b04_message_attachments_preserve_voice_wav_url_and_asr_refer_text(self):
        self.assertIn("voice_wav_url", types_gateway.MessageAttachPayload.__annotations__)
        self.assertIn("asr_refer_text", types_gateway.MessageAttachPayload.__annotations__)

        raw_data = {
            "id": "msg-voice-1",
            "content": "",
            "group_openid": "group-1",
            "author": {"member_openid": "member-1", "user_openid": "user-1"},
            "attachments": [
                {
                    "url": "https://example.invalid/voice.silk",
                    "filename": "voice.silk",
                    "content_type": "voice",
                    "size": 1024,
                    "voice_wav_url": "https://example.invalid/voice.wav",
                    "asr_refer_text": "你好世界",
                }
            ],
        }
        inbound_grp = normalize_inbound_message(
            parse_gateway_event({"op": 0, "id": "evt-v1", "t": "GROUP_AT_MESSAGE_CREATE", "d": raw_data})
        )
        inbound_c2c = normalize_inbound_message(
            parse_gateway_event({"op": 0, "id": "evt-v2", "t": "C2C_MESSAGE_CREATE", "d": raw_data})
        )

        for msg in (
            GroupMessage(None, "evt-v1", raw_data),
            GroupMessage.from_inbound(None, inbound_grp),
            C2CMessage(None, "evt-v2", raw_data),
            C2CMessage.from_inbound(None, inbound_c2c),
        ):
            self.assertEqual("https://example.invalid/voice.wav", msg.attachments[0].voice_wav_url)
            self.assertEqual("你好世界", msg.attachments[0].asr_refer_text)

    async def test_b05_subscribe_message_status_parser_client_dispatch_and_normalizer(self):
        payload = {
            "op": 0,
            "id": "evt-sub-1",
            "t": "SUBSCRIBE_MESSAGE_STATUS",
            "d": {
                "openid": "A1B2C3D4",
                "group_openid": "G123456",
                "result": [
                    {
                        "template_id": 10001,
                        "custom_template_id": "tpl_abc123",
                        "op": 1,
                        "subscribe_id": "sub_def456",
                        "subscribe_ts": 1784276820,
                        "update_ts": 1784276820,
                    },
                    {
                        "template_id": 10002,
                        "custom_template_id": "tpl_xyz789",
                        "op": 2,
                        "subscribe_id": "sub_ghi012",
                        "subscribe_ts": 1784276815,
                        "update_ts": 1784276820,
                    },
                ],
            },
        }
        raw_event = parse_gateway_event(payload)

        # 统一协议层模型解析。
        normalized = normalize_subscribe_message_status(raw_event)
        self.assertIsInstance(normalized, SubscribeMessageStatus)
        self.assertEqual("A1B2C3D4", normalized.openid)
        self.assertEqual("G123456", normalized.group_openid)
        self.assertEqual(2, len(normalized.result))
        self.assertIsInstance(normalized.result[0], SubscribeMessageTemplateResult)
        self.assertEqual(10001, normalized.result[0].template_id)
        self.assertEqual("tpl_abc123", normalized.result[0].custom_template_id)
        self.assertEqual(1, normalized.result[0].op)
        self.assertEqual("sub_def456", normalized.result[0]["subscribe_id"])
        self.assertIsNone(normalize_subscribe_message_status(parse_gateway_event({"op": 0, "t": "READY", "d": {}})))

        # ConnectionState 解析并分发至 Client.on_subscribe_message_status。
        received = []

        class RecordingClient(Client):
            async def on_subscribe_message_status(self, event: SubscribeMessageStatusEvent):
                received.append(event)

        client = RecordingClient(Intents.none(), bot_log=None)
        try:
            await client._dispatch_transport_event(raw_event)
            await asyncio.sleep(0)
            self.assertEqual(1, len(received))
            event = received[0]
            self.assertIsInstance(event, SubscribeMessageStatusEvent)
            self.assertEqual("evt-sub-1", event.event_id)
            self.assertEqual("A1B2C3D4", event.openid)
            self.assertEqual("G123456", event.group_openid)
            self.assertEqual(2, len(event.result))
            self.assertEqual(10001, event.result[0].template_id)
            self.assertEqual(2, event.result[1].op)
            self.assertEqual("sub_ghi012", event.result[1]["subscribe_id"])
        finally:
            await client.close()

    def test_protocol_lazy_exports_consistency(self):
        self.assertEqual(tuple(sorted(protocol._LAZY_EXPORTS.keys())), protocol.__all__)
        for symbol in (
            "InboundInteraction",
            "InboundInteractionResolved",
            "InboundMention",
            "NudgeInfo",
            "NudgeUser",
            "SubscribeMessageStatus",
            "SubscribeMessageTemplateResult",
            "normalize_inbound_interaction",
            "normalize_subscribe_message_status",
            "parse_nudge",
        ):
            with self.subTest(symbol=symbol):
                self.assertIn(symbol, protocol.__all__)
                self.assertIsNotNone(getattr(protocol, symbol))


if __name__ == "__main__":
    unittest.main()
