import unittest

from botpy.api import BotAPI
from botpy.connection import ConnectionState
from botpy.errors import (
    ApiError,
    MessageAlreadyRecalledError,
    MessageRecalledByOtherError,
    RecallPermissionDeniedError,
    RecallRetryableError,
    RecallWindowExpiredError,
)
from botpy.flags import Intents
from botpy.manage import (
    GroupBotPermissionChangeEvent,
    GroupBotProactiveMsgChangeEvent,
    GroupBotRecvScopeChangeEvent,
    GroupMemberRoleChangeEvent,
)
from botpy.message import C2CMessage, GroupMessage
from botpy.client import Client
from botpy.protocol import (
    ADMIN_GROUP_REPLY_LIMIT,
    DEFAULT_C2C_REPLY_LIMIT,
    DEFAULT_GROUP_REPLY_LIMIT,
    RawEvent,
    ReplyLimiter,
    ReplyTarget,
    normalize_inbound_message,
    recall_error_from_api_error,
)
from botpy.protocol.ratelimit import DEFAULT_ROUTE_RULES, RateLimitBudget, match_route


class RecordingHttp:
    def __init__(self, response=None, error=None):
        self.calls = []
        self.response = {"ok": True} if response is None else response
        self.error = error

    async def request(self, route, **kwargs):
        self.calls.append((route, kwargs))
        if self.error is not None:
            raise self.error
        return self.response


class ChangelogApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_group_announces_route_and_pagination(self):
        http = RecordingHttp({"announces": [], "next_cursor": ""})
        api = BotAPI(http)

        result = await api.get_group_announces("group")

        self.assertEqual({"announces": [], "next_cursor": ""}, result)
        route, kwargs = http.calls[-1]
        self.assertEqual("GET", route.method)
        self.assertEqual("/v2/groups/group/announces", route.path.format_map(route.parameters))
        self.assertIsNone(kwargs.get("params"))

        await api.get_group_announces("group", cursor="next", limit=50)
        _, kwargs = http.calls[-1]
        self.assertEqual({"cursor": "next", "limit": 50}, kwargs.get("params"))

        await api.get_group_announces("group", cursor="")
        _, kwargs = http.calls[-1]
        self.assertEqual({"cursor": ""}, kwargs.get("params"))

        await api.get_group_announces("group", cursor="next", limit=1)
        _, kwargs = http.calls[-1]
        self.assertEqual({"cursor": "next", "limit": 1}, kwargs.get("params"))

        await api.get_group_announces("group", limit=50)
        _, kwargs = http.calls[-1]
        self.assertEqual({"limit": 50}, kwargs.get("params"))

    async def test_group_announces_validates_arguments(self):
        api = BotAPI(RecordingHttp())
        for value in (123, b"cursor"):
            with self.subTest(cursor=value):
                with self.assertRaises(TypeError):
                    await api.get_group_announces("group", cursor=value)
        for value in (True, "10", 10.0):
            with self.subTest(limit=value):
                with self.assertRaises(TypeError):
                    await api.get_group_announces("group", limit=value)
        for value in (0, -1, 51):
            with self.subTest(limit=value):
                with self.assertRaises(ValueError):
                    await api.get_group_announces("group", limit=value)

    async def test_generate_url_link_payload(self):
        http = RecordingHttp({"data": {"url": "https://example.invalid/share"}})
        api = BotAPI(http)

        result = await api.generate_url_link()

        self.assertEqual("https://example.invalid/share", result["data"]["url"])
        route, kwargs = http.calls[-1]
        self.assertEqual("POST", route.method)
        self.assertEqual("/v2/generate_url_link", route.path.format_map(route.parameters))
        self.assertEqual({}, kwargs.get("json"))

        await api.generate_url_link(callback_data="x" * 32)
        _, kwargs = http.calls[-1]
        self.assertEqual({"callback_data": "x" * 32}, kwargs.get("json"))

    async def test_generate_url_link_validates_callback_data(self):
        api = BotAPI(RecordingHttp())
        with self.assertRaises(TypeError):
            await api.generate_url_link(callback_data=123)
        with self.assertRaises(ValueError):
            await api.generate_url_link(callback_data="x" * 33)

    def test_new_routes_are_rate_limited(self):
        announces = match_route("GET", "/v2/groups/group/announces", DEFAULT_ROUTE_RULES)
        url_link = match_route("POST", "/v2/generate_url_link", DEFAULT_ROUTE_RULES)
        self.assertEqual("GET /v2/groups/{}/announces", announces)
        self.assertEqual("POST /v2/generate_url_link", url_link)
        self.assertEqual((RateLimitBudget(30, 1.0),), DEFAULT_ROUTE_RULES[announces].budgets)
        self.assertEqual((RateLimitBudget(50, 1.0),), DEFAULT_ROUTE_RULES[url_link].budgets)

    def test_group_info_rate_limit_is_thirty_per_second(self):
        info = match_route("GET", "/v2/groups/group/info", DEFAULT_ROUTE_RULES)
        bot_state = match_route("GET", "/v2/groups/group/bot_state", DEFAULT_ROUTE_RULES)
        self.assertEqual((RateLimitBudget(30, 1.0),), DEFAULT_ROUTE_RULES[info].budgets)
        self.assertEqual((RateLimitBudget(30, 1.0),), DEFAULT_ROUTE_RULES[bot_state].budgets)


class RecallErrorTests(unittest.IsolatedAsyncioTestCase):
    def test_error_codes_map_to_specific_types(self):
        cases = {
            40062003: (RecallPermissionDeniedError, "permission_denied"),
            40064004: (RecallWindowExpiredError, "window_expired"),
            40064007: (RecallPermissionDeniedError, "permission_denied"),
            40064008: (RecallPermissionDeniedError, "permission_denied"),
            40064009: (MessageRecalledByOtherError, "recalled_by_other"),
            40064010: (MessageAlreadyRecalledError, "already_recalled_by_bot"),
            40064011: (MessageRecalledByOtherError, "recalled_by_other"),
            50065001: (RecallRetryableError, "retry_later"),
        }
        for code, (error_type, reason) in cases.items():
            with self.subTest(code=code):
                original = ApiError(
                    "recall failed",
                    status=400,
                    code=code,
                    trace_id="trace",
                    method="DELETE",
                    url="https://example.invalid/recall",
                    response={"err_code": code},
                )
                mapped = recall_error_from_api_error(original)
                self.assertIsInstance(mapped, error_type)
                self.assertEqual(reason, mapped.reason)
                self.assertEqual(code, mapped.code)
                self.assertEqual("trace", mapped.trace_id)
                self.assertEqual("DELETE", mapped.method)

    def test_unknown_code_is_returned_unchanged(self):
        original = ApiError("unknown", status=400, code=12345)
        self.assertIs(original, recall_error_from_api_error(original))

    async def test_api_recall_maps_errors_and_preserves_cause(self):
        original = ApiError("expired", status=400, code=40064004)
        api = BotAPI(RecordingHttp(error=original))

        with self.assertRaises(RecallWindowExpiredError) as caught:
            await api.recall_group_message("group", "message")
        self.assertIs(original, caught.exception.__cause__)
        self.assertEqual(40064004, caught.exception.code)

        with self.assertRaises(RecallWindowExpiredError):
            await api.recall_c2c_message("user", "message")

    async def test_api_recall_unknown_error_is_reraised_unchanged(self):
        original = ApiError("unknown", status=400, code=99999)
        api = BotAPI(RecordingHttp(error=original))
        with self.assertRaises(ApiError) as caught:
            await api.recall_group_message("group", "message")
        self.assertIs(original, caught.exception)


class ChangelogEventTests(unittest.TestCase):
    def setUp(self):
        self.dispatched = []
        self.state = ConnectionState(lambda event, value: self.dispatched.append((event, value)), None)

    def test_bot_proactive_msg_change_event(self):
        self.state.parsers["group_bot_proactive_msg_change"](
            {
                "id": "event-id",
                "d": {
                    "timestamp": 1710000000,
                    "group_openid": "group",
                    "bot_openid": "bot",
                    "op_member_openid": "operator",
                    "allow_proactive_msg": False,
                    "previous_allow_proactive_msg": True,
                },
            }
        )
        name, event = self.dispatched[0]
        self.assertEqual("group_bot_proactive_msg_change", name)
        self.assertIsInstance(event, GroupBotProactiveMsgChangeEvent)
        self.assertEqual("event-id", event.event_id)
        self.assertEqual(1710000000, event.timestamp)
        self.assertEqual("group", event.group_openid)
        self.assertEqual("bot", event.bot_openid)
        self.assertEqual("operator", event.op_member_openid)
        self.assertFalse(event.allow_proactive_msg)
        self.assertTrue(event.previous_allow_proactive_msg)
        self.assertIn("'allow_proactive_msg': 'False'", repr(event))

    def test_bot_recv_scope_change_event(self):
        self.state.parsers["group_bot_recv_scope_change"](
            {
                "id": "event-id",
                "d": {
                    "timestamp": 1710000000,
                    "group_openid": "group",
                    "bot_openid": "bot",
                    "op_member_openid": "operator",
                    "recv_msg_setting": "only_mention",
                    "previous_recv_msg_setting": "all",
                },
            }
        )
        name, event = self.dispatched[0]
        self.assertEqual("group_bot_recv_scope_change", name)
        self.assertIsInstance(event, GroupBotRecvScopeChangeEvent)
        self.assertEqual("only_mention", event.recv_msg_setting)
        self.assertEqual("all", event.previous_recv_msg_setting)
        self.assertEqual("operator", event.op_member_openid)

    def test_member_role_change_event(self):
        changes = [{"permission": "remove_member", "group_authorized": True}]
        self.state.parsers["group_member_role_change"](
            {
                "id": "event-id",
                "d": {
                    "timestamp": 1710000000,
                    "group_openid": "group",
                    "member_openid": "member",
                    "op_member_openid": "operator",
                    "member_role": "admin",
                    "previous_member_role": "member",
                    "admin_permissions": changes,
                },
            }
        )
        name, event = self.dispatched[0]
        self.assertEqual("group_member_role_change", name)
        self.assertIsInstance(event, GroupMemberRoleChangeEvent)
        self.assertEqual("member", event.member_openid)
        self.assertEqual("admin", event.member_role)
        self.assertEqual("member", event.previous_member_role)
        self.assertEqual(changes, event.admin_permissions)

    def test_bot_permission_change_event(self):
        changes = [{"permission": "at_all_members", "enabled": True}]
        self.state.parsers["group_bot_permission_change"](
            {
                "id": "event-id",
                "d": {
                    "timestamp": 1710000000,
                    "group_openid": "group",
                    "bot_openid": "bot",
                    "op_member_openid": "operator",
                    "changes": changes,
                },
            }
        )
        name, event = self.dispatched[0]
        self.assertEqual("group_bot_permission_change", name)
        self.assertIsInstance(event, GroupBotPermissionChangeEvent)
        self.assertEqual("bot", event.bot_openid)
        self.assertEqual(changes, event.changes)


class ArkMessageFieldTests(unittest.TestCase):
    def setUp(self):
        self.api = BotAPI(RecordingHttp())

    def test_group_message_exposes_ark_fields(self):
        message = GroupMessage(
            self.api,
            "event-id",
            {
                "id": "message-id",
                "content": "",
                "group_openid": "group",
                "message_type": 3,
                "ark_data": {
                    "ark_name": "card",
                    "ark_type": "picture",
                    "fields": {"#PROMPT#": "hello", "#METATITLE#": "title"},
                },
            },
        )
        self.assertEqual(3, message.message_type)
        self.assertEqual("picture", message.ark_type)
        self.assertEqual("hello", message.ark_data["fields"]["#PROMPT#"])
        self.assertEqual([], message.msg_elements)

    def test_c2c_quote_message_finds_nested_ark_type(self):
        message = C2CMessage(
            self.api,
            "event-id",
            {
                "id": "message-id",
                "content": "quoted",
                "message_type": 103,
                "msg_elements": [
                    {
                        "message_type": 3,
                        "ark_data": {"ark_type": "tuwen", "fields": {"#TITLE#": "t"}},
                    }
                ],
                "author": {"user_openid": "user"},
            },
        )
        self.assertEqual(103, message.message_type)
        self.assertEqual("tuwen", message.ark_type)
        self.assertIsNone(message.ark_data)
        self.assertEqual(1, len(message.msg_elements))
        self.assertEqual("tuwen", message.msg_elements[0]["ark_data"]["ark_type"])

    def test_plain_message_has_no_ark_type(self):
        message = GroupMessage(self.api, "event-id", {"id": "message-id", "message_type": 0})
        self.assertEqual(0, message.message_type)
        self.assertIsNone(message.ark_type)
        self.assertIsNone(message.ark_data)
        self.assertEqual([], message.msg_elements)


class InboundArkTests(unittest.TestCase):
    def test_inbound_message_normalizes_ark_and_elements(self):
        ark_data = {"ark_type": "picture", "ark_name": "card", "fields": {"#PROMPT#": "hello"}}
        event = RawEvent(
            event_type="GROUP_AT_MESSAGE_CREATE",
            data={
                "id": "message-id",
                "content": "",
                "group_openid": "group",
                "author": {"member_openid": "member"},
                "message_type": 3,
                "ark_data": ark_data,
                "msg_elements": [{"message_type": 3, "ark_data": ark_data}, "ignored"],
                "timestamp": "2026-11-27T00:00:00+08:00",
            },
        )
        message = normalize_inbound_message(event)
        self.assertIsNotNone(message)
        self.assertEqual(3, message.message_type)
        self.assertEqual("picture", message.ark_type)
        self.assertEqual(ark_data, message.ark_data)
        self.assertEqual([{"message_type": 3, "ark_data": ark_data}], message.msg_elements)
        self.assertEqual(ark_data, message.metadata["ark_data"])
        self.assertEqual("picture", message.metadata["ark_type"])

    def test_inbound_quote_uses_nested_ark_type(self):
        event = RawEvent(
            event_type="C2C_MESSAGE_CREATE",
            data={
                "id": "message-id",
                "content": "",
                "author": {"user_openid": "user"},
                "message_type": 103,
                "msg_elements": [{"message_type": 3, "ark_data": {"ark_type": "miniapp"}}],
            },
        )
        message = normalize_inbound_message(event)
        self.assertEqual(103, message.message_type)
        self.assertEqual("miniapp", message.ark_type)
        self.assertIsNone(message.ark_data)
        self.assertEqual("miniapp", message.metadata["ark_type"])
        self.assertEqual("miniapp", message.raw["msg_elements"][0]["ark_data"]["ark_type"])

    def test_inbound_plain_message_remains_compatible(self):
        event = RawEvent(
            event_type="C2C_MESSAGE_CREATE",
            data={"id": "message-id", "content": "hi", "author": {"user_openid": "user"}},
        )
        message = normalize_inbound_message(event)
        self.assertIsNone(message.message_type)
        self.assertIsNone(message.ark_type)
        self.assertIsNone(message.ark_data)
        self.assertEqual([], message.msg_elements)
        self.assertNotIn("ark_type", message.metadata)


class ReplyLimiterChangelogTests(unittest.TestCase):
    def test_default_limits_by_scope(self):
        limiter = ReplyLimiter()
        self.assertEqual(DEFAULT_C2C_REPLY_LIMIT, limiter.limit)
        self.assertEqual(4, limiter.check("c2c-message").remaining)
        self.assertEqual(DEFAULT_GROUP_REPLY_LIMIT, limiter.check("group-message", scope="group").remaining)
        self.assertEqual(5, limiter.effective_limit("group-message", scope="group"))

    def test_c2c_allows_four_replies(self):
        limiter = ReplyLimiter()
        for index in range(4):
            result = limiter.check("c2c-message")
            self.assertTrue(result.allowed)
            self.assertEqual(4 - index, result.remaining)
            limiter.record("c2c-message", scope="c2c")
        blocked = limiter.check("c2c-message")
        self.assertFalse(blocked.allowed)
        self.assertEqual("limit_exceeded", blocked.fallback_reason)
        self.assertIn("(4)", blocked.message)

    def test_group_allows_five_replies_by_default(self):
        limiter = ReplyLimiter()
        for _ in range(5):
            limiter.record("group-message", scope="group")
        blocked = limiter.check("group-message")
        self.assertFalse(blocked.allowed)
        self.assertEqual("limit_exceeded", blocked.fallback_reason)
        self.assertIn("(5)", blocked.message)

    def test_group_admin_can_use_fifty_replies(self):
        limiter = ReplyLimiter(group_limit=ADMIN_GROUP_REPLY_LIMIT)
        limiter.register_message("group-message", "group")
        for index in range(50):
            self.assertTrue(limiter.check("group-message").allowed)
            self.assertEqual(50 - index, limiter.check("group-message").remaining)
            limiter.record("group-message", scope="c2c")
        blocked = limiter.check("group-message")
        self.assertFalse(blocked.allowed)
        self.assertIn("(50)", blocked.message)
        # 单聊来源的消息仍按 4 次计数，不受群管理员上限影响。
        self.assertEqual(4, limiter.check("c2c-message", scope="c2c").remaining)

    def test_group_message_id_replied_in_c2c_shares_group_limit(self):
        limiter = ReplyLimiter()
        limiter.register_message("group-message", "group")
        self.assertEqual(5, limiter.effective_limit("group-message", scope="c2c"))
        self.assertEqual(5, limiter.check("group-message", scope="c2c").remaining)

        limiter.record("group-message", scope="group")
        self.assertEqual(4, limiter.check("group-message", scope="c2c").remaining)
        limiter.record("group-message", scope="c2c")
        limiter.record("group-message", scope="group")
        limiter.record("group-message", scope="c2c")
        result = limiter.check("group-message", scope="c2c")
        self.assertTrue(result.allowed)
        self.assertEqual(1, result.remaining)

        limiter.record("group-message", scope="c2c")
        blocked = limiter.check("group-message", scope="group")
        self.assertFalse(blocked.allowed)
        self.assertEqual("limit_exceeded", blocked.fallback_reason)
        self.assertIn("(5)", blocked.message)

    def test_default_ttl_is_sixty_minutes(self):
        now = [0.0]
        limiter = ReplyLimiter(clock=lambda: now[0])
        limiter.record("message", scope="c2c")
        now[0] = 3600.0
        self.assertTrue(limiter.check("message").allowed)
        now[0] = 3600.1
        expired = limiter.check("message")
        self.assertFalse(expired.allowed)
        self.assertEqual("expired", expired.fallback_reason)

    def test_invalid_scope_is_rejected(self):
        limiter = ReplyLimiter()
        with self.assertRaises(ValueError):
            limiter.register_message("message", "guild")
        for method in (limiter.check, limiter.record, limiter.effective_limit):
            with self.assertRaises(ValueError):
                method("message", scope="guild")

    def test_clear_resets_registered_origins(self):
        limiter = ReplyLimiter()
        limiter.register_message("group-message", "group")
        limiter.record("group-message", scope="group")
        limiter.clear()
        self.assertEqual({"tracked_messages": 0, "total_replies": 0}, limiter.stats())
        self.assertEqual(4, limiter.check("group-message", scope="c2c").remaining)


class ClientGroupRecallScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_group_msg_id_used_for_c2c_reply_keeps_group_limit(self):
        class Api:
            def __init__(self):
                self.calls = []

            async def post_c2c_message(self, target_id, **kwargs):
                self.calls.append((target_id, kwargs))
                return {"id": "sent"}

        client = Client(Intents.none(), bot_log=None)
        client.api = Api()

        async def handle_message(message):
            return None

        client.on_message = handle_message
        limiter = ReplyLimiter(ttl_seconds=3600)
        client._reply_limiter = limiter
        await Client.ws_raw_dispatch(
            client,
            RawEvent(
                event_type="GROUP_AT_MESSAGE_CREATE",
                data={
                    "id": "group-message",
                    "content": "hi",
                    "group_openid": "group",
                    "author": {"member_openid": "member"},
                },
            ),
        )
        target = ReplyTarget(scope="c2c", target_id="user", message_id="group-message")
        for _ in range(5):
            await Client.send(client, target, content="hi")
        self.assertEqual(5, len(client.api.calls))
        self.assertEqual(5, limiter.stats()["total_replies"])

        # 第 6 次超过群聊上限，回退为不带 msg_id 的主动单聊消息。
        await Client.send(client, target, content="hi")
        sixth = client.api.calls[-1][1]
        self.assertNotIn("msg_id", sixth)
        self.assertEqual(6, len(client.api.calls))
        await client.close()
