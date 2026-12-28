# -*- coding: utf-8 -*-
"""20261228 开放平台 REST 接口、错误代码、频率限制、重连与鉴权同步单元测试。"""

import asyncio
import json
import unittest

from botpy.api import BotAPI
from botpy.errors import (
    ApiError,
    AuthenticationError,
    MessageRecalledByOtherError,
    RecallPermissionDeniedError,
    recall_error_from_api_error,
)
from botpy.protocol.auth import TokenManager
from botpy.protocol.http import ApiClient
from botpy.protocol.ratelimit import DEFAULT_ROUTE_RULES, RateLimitBudget, RateLimiter, match_route
from botpy.protocol.reconnect import RATE_LIMIT_DELAY, ReconnectPolicy
from botpy.protocol.send_policy import (
    ACCEPTED_ERR_CODES,
    DOCUMENTED_MESSAGE_CODES,
    DUPLICATE_MESSAGE_CODES,
    PASSIVE_FALLBACK_CODES,
    TRANSIENT_CODES,
    UNREACHABLE_CODES,
    MessageSendPolicy,
    SendErrorCategory,
    classify_send_error,
    describe_send_error,
)
from botpy.types import group as group_types
from botpy.types import schedule as schedule_types


class _RecordingHttp:
    def __init__(self, response=None, error=None):
        self.calls = []
        self.response = {"ok": True} if response is None else response
        self.error = error

    async def request(self, route, **kwargs):
        self.calls.append((route, kwargs))
        if self.error is not None:
            raise self.error
        return self.response


class _FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        await asyncio.sleep(0)


class _FakeResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}

    @property
    def text(self):
        if self._payload is None:
            return ""
        if isinstance(self._payload, str):
            return self._payload
        return json.dumps(self._payload)


class _FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.is_closed = False

    async def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)

    async def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self.responses.pop(0)


class _FakeTokenProvider:
    app_id = "app-id"

    async def get_access_token(self, force_refresh=False):
        return "access-token"


class ScheduleOfflineDeprecationTests(unittest.IsolatedAsyncioTestCase):
    """G-01 频道日程 5 个已下线接口的兼容与告警回归测试。"""

    async def test_all_five_schedule_methods_warn_and_preserve_routes(self):
        http = _RecordingHttp({"id": "sched-1"})
        api = BotAPI(http)

        with self.assertWarnsRegex(DeprecationWarning, r"GET /channels/\{channel_id\}/schedules"):
            await api.get_schedules("ch-1", since="1700000000000")
        with self.assertWarnsRegex(DeprecationWarning, r"GET /channels/\{channel_id\}/schedules/\{schedule_id\}"):
            await api.get_schedule("ch-1", "sched-1")
        with self.assertWarnsRegex(DeprecationWarning, r"POST /channels/\{channel_id\}/schedules"):
            await api.create_schedule("ch-1", "例会", "1700000000000", "1700003600000", "ch-2", 0)
        with self.assertWarnsRegex(DeprecationWarning, r"PATCH /channels/\{channel_id\}/schedules/\{schedule_id\}"):
            await api.update_schedule("ch-1", "sched-1", "新例会", "1700000000000", "1700003600000", "ch-2", 1)
        with self.assertWarnsRegex(DeprecationWarning, r"DELETE /channels/\{channel_id\}/schedules/\{schedule_id\}"):
            await api.delete_schedule("ch-1", "sched-1")

        self.assertEqual(
            [
                ("GET", "/channels/{channel_id}/schedules"),
                ("GET", "/channels/{channel_id}/schedules/{schedule_id}"),
                ("POST", "/channels/{channel_id}/schedules"),
                ("PATCH", "/channels/{channel_id}/schedules/{schedule_id}"),
                ("DELETE", "/channels/{channel_id}/schedules/{schedule_id}"),
            ],
            [(route.method, route.path) for route, _ in http.calls],
        )
        self.assertEqual({"since": "1700000000000"}, http.calls[0][1]["params"])
        self.assertEqual("例会", http.calls[2][1]["json"]["schedule"]["name"])
        self.assertEqual("新例会", http.calls[3][1]["json"]["schedule"]["name"])
        self.assertIn("已下线", schedule_types.Schedule.__doc__)


class SendPolicyAndRecallErrorSyncTests(unittest.IsolatedAsyncioTestCase):
    """G-02 最新业务错误代码分类、撤回异常映射与群接口说明同步测试。"""

    async def test_40034031_and_40034036_trigger_passive_fallback(self):
        for code in (40034031, 40034036):
            with self.subTest(code=code):
                self.assertIn(code, PASSIVE_FALLBACK_CODES)
                self.assertEqual(SendErrorCategory.PASSIVE_FALLBACK, classify_send_error(code))
                clock = _FakeClock()
                policy = MessageSendPolicy(clock=clock, sleep=clock.sleep)
                seen = []
                outcomes = [ApiError("expired", code=code), {"id": "sent"}]

                async def attempt(payload):
                    seen.append(dict(payload))
                    item = outcomes.pop(0)
                    if isinstance(item, BaseException):
                        raise item
                    return item

                result = await policy.execute({"content": "hi", "msg_id": "m-1", "msg_seq": 2}, attempt)

                self.assertEqual({"id": "sent"}, result)
                self.assertEqual(2, len(seen))
                self.assertNotIn("msg_id", seen[1])
                self.assertNotIn("msg_seq", seen[1])
                self.assertEqual([], clock.sleeps)

    async def test_40034014_triggers_duplicate_sequence_bump_without_proactive_fallback(self):
        self.assertIn(40034014, DUPLICATE_MESSAGE_CODES)
        self.assertEqual(SendErrorCategory.DUPLICATE, classify_send_error(40034014))

        clock = _FakeClock()
        policy = MessageSendPolicy(clock=clock, sleep=clock.sleep)
        seen = []
        outcomes = [ApiError("duplicate", code=40034014), {"id": "sent"}]

        async def attempt(payload):
            seen.append(dict(payload))
            item = outcomes.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item

        result = await policy.execute(
            {"content": "hi", "msg_id": "m-1", "msg_seq": 1},
            attempt,
            next_sequence=lambda _payload: 2,
        )

        self.assertEqual({"id": "sent"}, result)
        self.assertEqual([1, 2], [call["msg_seq"] for call in seen])
        self.assertEqual("m-1", seen[1]["msg_id"])

    async def test_40034120_is_treated_as_accepted_success(self):
        self.assertIn(40034120, ACCEPTED_ERR_CODES)
        self.assertNotIn(40034120, DOCUMENTED_MESSAGE_CODES)

        clock = _FakeClock()
        policy = MessageSendPolicy(clock=clock, sleep=clock.sleep)
        response = {"err_code": 40034120, "message": "消息提交安全审核成功"}

        async def attempt(_payload):
            return response

        self.assertEqual(response, await policy.execute({"content": "hi"}, attempt))

    async def test_40034100_is_unreachable_and_not_retried(self):
        self.assertNotIn(40034100, TRANSIENT_CODES)
        self.assertIn(40034100, UNREACHABLE_CODES)
        self.assertEqual(SendErrorCategory.UNREACHABLE, classify_send_error(40034100))

        clock = _FakeClock()
        policy = MessageSendPolicy(clock=clock, sleep=clock.sleep)
        calls = 0

        async def attempt(_payload):
            nonlocal calls
            calls += 1
            raise ApiError("rate limited", code=40034100)

        with self.assertRaises(ApiError) as caught:
            await policy.execute({"content": "hi"}, attempt)

        self.assertEqual(40034100, caught.exception.code)
        self.assertEqual(1, calls)
        self.assertEqual([], clock.sleeps)

    def test_latest_20261225_message_error_codes_are_documented_and_described(self):
        expected_unreachable = (
            40034001,
            40034002,
            40034003,
            40034007,
            40034012,
            40034013,
            40034015,
            40034016,
            40034017,
            40034018,
            40034019,
            40034020,
            40034021,
            40034022,
            40034023,
            40034028,
            40034030,
            40034032,
            40034033,
            40034034,
            40034100,
            40034103,
            40034106,
            40034107,
            40034108,
            40034109,
            40034110,
            40034112,
            40034113,
            40034114,
            40034115,
            40034116,
            40034117,
            40034119,
            40034125,
            40034126,
            40034130,
            40034131,
            40034132,
            40034133,
            40034134,
            40034135,
            40034136,
            40034137,
            40034138,
            40034139,
            40034140,
            40054008,
            40054009,
            40054011,
            40054012,
            40054014,
            40054015,
            40054017,
            40111001,
            40111002,
            40111003,
            40113001,
            40113002,
            40113003,
            40113004,
        )
        for code in expected_unreachable:
            with self.subTest(unreachable_code=code):
                self.assertEqual(SendErrorCategory.UNREACHABLE, classify_send_error(code))
                self.assertTrue(describe_send_error(code))

        expected_transient = (
            40034004,
            40034141,
            40054006,
            50035001,
            50035002,
            50035003,
            50035004,
            50035005,
            50035006,
            50055001,
            50055002,
            50055003,
            50055006,
            50055007,
        )
        for code in expected_transient:
            with self.subTest(transient_code=code):
                self.assertEqual(SendErrorCategory.TRANSIENT, classify_send_error(code))
                self.assertTrue(describe_send_error(code))

        self.assertIn("允许主动发消息", describe_send_error(40034035))
        self.assertIn("机器人主动在群聊内发言", describe_send_error(40034105))
        for code in (40034106, 40034107, 40034108, 40034109, 40034110):
            self.assertEqual("请求参数有错误", describe_send_error(code))

    async def test_recall_errors_map_40064007_40064008_and_40064011(self):
        cases = (
            (40064007, RecallPermissionDeniedError, "permission_denied"),
            (40064008, RecallPermissionDeniedError, "permission_denied"),
            (40064011, MessageRecalledByOtherError, "recalled_by_other"),
        )
        for code, error_type, reason in cases:
            with self.subTest(code=code):
                original = ApiError("recall failed", status=400, code=code, trace_id="trace-1")
                mapped = recall_error_from_api_error(original)
                self.assertIsInstance(mapped, error_type)
                self.assertEqual(reason, mapped.reason)
                self.assertIs(original, mapped.original_error)

                api = BotAPI(_RecordingHttp(error=original))
                with self.assertRaises(error_type) as caught:
                    await api.recall_group_message("group-1", "msg-1")
                self.assertIs(original, caught.exception.__cause__)
                self.assertEqual(code, caught.exception.code)

    async def test_proactive_post_remains_non_retriable_on_server_error(self):
        session = _FakeSession(
            [
                _FakeResponse(status=500, payload={"err_code": 50035001, "message": "消息发送异常"}),
                _FakeResponse(status=200, payload={"id": "duplicate"}),
            ]
        )
        client = ApiClient(_FakeTokenProvider(), session=session, max_retries=2)

        with self.assertRaises(ApiError) as caught:
            await client.post("/v2/groups/g1/messages", json_body={"content": "proactive"})

        self.assertEqual(50035001, caught.exception.code)
        self.assertEqual(1, len(session.calls))

    def test_group_docstrings_remove_obsolete_11253_whitelist_notes(self):
        for method in (
            BotAPI.get_group_info,
            BotAPI.get_group_bot_state,
            BotAPI.get_group_announces,
            BotAPI.batch_remove_group_members,
        ):
            with self.subTest(method=method.__name__):
                doc = method.__doc__ or ""
                self.assertNotIn("11253", doc)
                self.assertNotIn("白名单", doc)

        self.assertIn("40103011", BotAPI.batch_remove_group_members.__doc__)
        self.assertIn("40103012", BotAPI.batch_remove_group_members.__doc__)


class BatchRemoveAndValidationLimitSyncTests(unittest.IsolatedAsyncioTestCase):
    """G-04 批量移除字段同步与 B-02 群管理参数上限修正测试。"""

    async def test_batch_remove_omits_blacklist_field_and_warns_when_explicitly_passed(self):
        http = _RecordingHttp({"remove_members_result": "success"})
        api = BotAPI(http)

        await api.batch_remove_group_members("group-1", ["m-1", "m-2"])
        self.assertEqual({"member_openids": ["m-1", "m-2"]}, http.calls[-1][1]["json"])

        for flag in (False, True):
            with self.subTest(flag=flag):
                with self.assertWarnsRegex(DeprecationWarning, "add_to_member_blacklist"):
                    await api.batch_remove_group_members("group-1", ["m-1"], add_to_member_blacklist=flag)
                self.assertEqual({"member_openids": ["m-1"]}, http.calls[-1][1]["json"])

        with self.assertRaises(TypeError):
            await api.batch_remove_group_members("group-1", ["m-1"], add_to_member_blacklist="yes")

        self.assertEqual(
            {"remove_members_result": str},
            group_types.BatchRemoveMembersResult.__annotations__,
        )

    async def test_approval_join_request_still_supports_add_to_member_blacklist(self):
        http = _RecordingHttp({})
        api = BotAPI(http)

        await api.decline_group_join_request(
            "group-1",
            "member-1",
            join_request_id="req-1",
            reject_reason="spam",
            add_to_member_blacklist=True,
        )

        self.assertEqual(
            {
                "op": "decline",
                "join_request_id": "req-1",
                "reject_reason": "spam",
                "add_to_member_blacklist": True,
            },
            http.calls[-1][1]["json"],
        )

    async def test_group_management_limits_match_official_boundaries(self):
        http = _RecordingHttp({})
        api = BotAPI(http)

        twenty_members = [{"op": "del", "member_openid": f"m-{index}"} for index in range(20)]
        await api.set_group_member_mutes("group-1", twenty_members)
        self.assertEqual(20, len(http.calls[-1][1]["json"]["members"]))
        with self.assertRaises(ValueError):
            await api.set_group_member_mutes(
                "group-1",
                twenty_members + [{"op": "del", "member_openid": "m-20"}],
            )

        await api.get_group_join_requests("group-1", limit=50)
        self.assertEqual({"limit": 50}, http.calls[-1][1]["params"])
        with self.assertRaises(ValueError):
            await api.get_group_join_requests("group-1", limit=51)

        await api.get_group_join_approval_strategies(limit=50)
        self.assertEqual({"limit": 50}, http.calls[-1][1]["params"])
        with self.assertRaises(ValueError):
            await api.get_group_join_approval_strategies(limit=51)

        # 群黑名单查询的分页上限为 100。
        await api.get_group_member_blacklist("group-1", limit=100)
        self.assertEqual({"limit": 100}, http.calls[-1][1]["params"])
        with self.assertRaises(ValueError):
            await api.get_group_member_blacklist("group-1", limit=101)


class BotStateRateLimitSyncTests(unittest.IsolatedAsyncioTestCase):
    """G-05 GET /v2/groups/{group_openid}/bot_state 升级为 30 QPS 的频率限制测试。"""

    async def test_bot_state_route_allows_thirty_requests_per_second(self):
        key = match_route("GET", "/v2/groups/group-1/bot_state", DEFAULT_ROUTE_RULES)
        self.assertEqual("GET /v2/groups/{}/bot_state", key)
        self.assertEqual((RateLimitBudget(30, 1.0),), DEFAULT_ROUTE_RULES[key].budgets)

        clock = _FakeClock()
        limiter = RateLimiter(clock=clock, sleep=clock.sleep)
        for _ in range(30):
            await limiter.acquire("GET", "/v2/groups/group-1/bot_state")
        self.assertEqual(0.0, clock.now)

        await limiter.acquire("GET", "/v2/groups/group-1/bot_state")
        self.assertAlmostEqual(1.0 / 30.0, clock.now, places=6)


class ReconnectCloseCodeSyncTests(unittest.TestCase):
    """B-06 WebSocket 关闭代码分类规则与常量兼容测试。"""

    def test_4009_reconnects_without_clearing_session(self):
        policy = ReconnectPolicy()

        action = policy.handle_close(ReconnectPolicy.SESSION_TIMEOUT)

        self.assertTrue(action.should_reconnect)
        self.assertFalse(action.clear_session)
        self.assertFalse(action.refresh_token)
        self.assertFalse(action.fatal)

    def test_fatal_close_codes_and_legacy_aliases(self):
        policy = ReconnectPolicy()
        self.assertEqual(4914, ReconnectPolicy.BOT_OFFLINE)
        self.assertEqual(4915, ReconnectPolicy.BOT_BANNED)
        self.assertEqual(4914, ReconnectPolicy.INSUFFICIENT_INTENTS)
        self.assertEqual(4915, ReconnectPolicy.DISALLOWED_INTENTS)

        for code in (4001, 4002, 4010, 4011, 4012, 4013, 4014, 4914, 4915):
            with self.subTest(code=code):
                action = policy.handle_close(code)
                self.assertFalse(action.should_reconnect)
                self.assertTrue(action.fatal)

        self.assertIn("沙箱", policy.handle_close(4914).reason)
        self.assertIn("封禁", policy.handle_close(4915).reason)
        self.assertIn("订阅", policy.handle_close(4014).reason)

    def test_reidentify_and_rate_limit_codes_keep_expected_semantics(self):
        policy = ReconnectPolicy()

        for code in (4006, 4007, 4900, 4913):
            with self.subTest(code=code):
                action = policy.handle_close(code)
                self.assertTrue(action.should_reconnect)
                self.assertTrue(action.clear_session)
                self.assertFalse(action.fatal)

        rate_limit = policy.handle_close(4008)
        self.assertTrue(rate_limit.should_reconnect)
        self.assertFalse(rate_limit.clear_session)
        self.assertEqual(RATE_LIMIT_DELAY, rate_limit.reconnect_delay)


class TokenManagerHttp200ErrorSyncTests(unittest.IsolatedAsyncioTestCase):
    """B-07 TokenManager 解析 HTTP 200 业务错误代码测试。"""

    async def test_http_200_business_error_raises_authentication_error_with_code(self):
        session = _FakeSession(
            [
                _FakeResponse(
                    status=200,
                    payload={"code": 100007, "message": "appid invalid"},
                    headers={"X-Tps-trace-Id": "trace-200"},
                )
            ]
        )
        manager = TokenManager("app-id", "secret", session=session, max_retries=2)

        with self.assertRaises(AuthenticationError) as caught:
            await manager.get_access_token()

        error = caught.exception
        self.assertEqual(200, error.status)
        self.assertEqual(100007, error.code)
        self.assertEqual("appid invalid", error.message)
        self.assertEqual("trace-200", error.trace_id)
        self.assertEqual("POST", error.method)
        self.assertEqual("https://api.bot.qq.com/app/getAppAccessToken", error.url)
        self.assertEqual(1, len(session.calls))

    async def test_http_200_missing_token_preserves_http_context(self):
        session = _FakeSession(
            [
                _FakeResponse(
                    status=200,
                    payload={"expires_in": "7200"},
                    headers={"X-Tps-trace-Id": "trace-empty"},
                )
            ]
        )
        manager = TokenManager("app-id", "secret", session=session)

        with self.assertRaises(AuthenticationError) as caught:
            await manager.get_access_token()

        self.assertEqual(200, caught.exception.status)
        self.assertIsNone(caught.exception.code)
        self.assertEqual("trace-empty", caught.exception.trace_id)


if __name__ == "__main__":
    unittest.main()
