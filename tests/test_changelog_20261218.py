# -*- coding: utf-8 -*-
"""20261218 变更同步单元测试。"""

import json
import unittest

from botpy.api import BotAPI
from botpy.client import Client
from botpy.connection import ConnectionState
from botpy.errors import (
    DAILY_PROACTIVE_LIMIT_ERR_CODES,
    PROACTIVE_DISABLED_ERR_CODES,
    RELATION_INVALID_ERR_CODES,
    SERVER_ERROR_CODE_MAX,
    SERVER_ERROR_CODE_MIN,
    TOKEN_EXPIRED_ERR_CODE,
    USER_REJECTED_ERR_CODES,
    ApiError,
    is_daily_proactive_limit_error_code,
    is_relation_invalid_error_code,
    is_retryable_error_code,
    is_server_error_code,
    is_token_expired_error_code,
)
from botpy.flags import Intents
from botpy.http import BotHttp
from botpy.manage import GroupManageEvent
from botpy.message import C2CMessage
from botpy.protocol import (
    DEFAULT_BACKOFF_JITTER,
    DEFAULT_RETRY_JITTER,
    MAX_SUGGEST_PROMPTS,
    MAX_SUGGEST_PROMPT_LENGTH,
    ApiClient,
    AuthenticationError,
    MessageSendPolicy,
    MessageType,
    ReplyTarget,
    SendErrorCategory,
    StreamInputState,
    StreamSession,
    classify_send_error,
    describe_send_error,
    normalize_suggest_prompt,
)
from botpy.types.announce import AnnouncesType


class RecordingHttp:
    def __init__(self, response=None):
        self.calls = []
        self.response = {"id": "msg-1"} if response is None else response

    async def request(self, route, **kwargs):
        self.calls.append((route, kwargs))
        return self.response


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status = status
        self.status_code = status
        self.payload = payload
        self.headers = headers or {}

    @property
    def text(self):
        if self.payload is None:
            return ""
        if isinstance(self.payload, str):
            return self.payload
        return json.dumps(self.payload)


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False

    @property
    def is_closed(self):
        return self.closed

    async def request(self, method, url, **kwargs):
        copied = dict(kwargs)
        if "headers" in copied:
            copied["headers"] = dict(copied["headers"])
        self.calls.append((method, url, copied))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    async def aclose(self):
        self.closed = True


class FakeTokenProvider:
    app_id = "app-id"

    def __init__(self, tokens=None):
        self.tokens = list(tokens or ["access-token"])
        self.current_token = self.tokens.pop(0)
        self.force_refresh_calls = 0

    async def get_access_token(self, force_refresh=False):
        if force_refresh:
            self.force_refresh_calls += 1
            if self.tokens:
                self.current_token = self.tokens.pop(0)
        return self.current_token


class RecordingApi:
    def __init__(self):
        self.calls = []

    async def post_c2c_message(self, openid, **kwargs):
        self.calls.append(("c2c_message", openid, dict(kwargs)))
        return {"id": "c2c-msg"}

    async def post_group_message(self, group_openid, **kwargs):
        self.calls.append(("group_message", group_openid, dict(kwargs)))
        return {"id": "group-msg"}

    async def post_c2c_stream_message(self, openid, **kwargs):
        self.calls.append(("stream_message", openid, dict(kwargs)))
        return {"id": "stream-1"}


class SuggestPromptValidationTests(unittest.TestCase):
    def test_normalizes_strings_dicts_and_mixed_sequences(self):
        original = [{"text": "今天适合做点什么？"}, "讲个冷笑话", {"text": "推荐一部电影"}]

        normalized = normalize_suggest_prompt(original)

        self.assertEqual(
            [
                {"text": "今天适合做点什么？"},
                {"text": "讲个冷笑话"},
                {"text": "推荐一部电影"},
            ],
            normalized,
        )
        normalized[0]["text"] = "changed"
        self.assertEqual("今天适合做点什么？", original[0]["text"])

    def test_accepts_exact_length_and_count_boundaries(self):
        exact_twenty = "一二三四五六七八九十一二三四五六七八九十"
        self.assertEqual(MAX_SUGGEST_PROMPT_LENGTH, len(exact_twenty))

        result = normalize_suggest_prompt([exact_twenty] * MAX_SUGGEST_PROMPTS)

        self.assertEqual(3, len(result))
        self.assertEqual(exact_twenty, result[0]["text"])

    def test_rejects_invalid_counts_texts_and_types(self):
        for bad_type in ("裸字符串", b"bytes", 123, {"text": "单条字典"}):
            with self.subTest(bad_type=bad_type), self.assertRaises(TypeError):
                normalize_suggest_prompt(bad_type)

        for bad_item in ([123], [{"text": 123}], [{"text": True}]):
            with self.subTest(bad_item=bad_item), self.assertRaises(TypeError):
                normalize_suggest_prompt(bad_item)

        too_long = "一" * (MAX_SUGGEST_PROMPT_LENGTH + 1)
        for bad_value in ([], ["a", "b", "c", "d"], [""], ["   "], [{}], [{"text": ""}], [too_long]):
            with self.subTest(bad_value=bad_value), self.assertRaises(ValueError):
                normalize_suggest_prompt(bad_value)


class SuggestPromptApiAndClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_post_c2c_message_supports_suggest_prompt_for_text_and_markdown(self):
        http = RecordingHttp()
        api = BotAPI(http)

        await api.post_c2c_message(
            "user-1",
            msg_type=0,
            content="正文",
            suggest_prompt=["继续展开", {"text": "换个角度"}],
        )
        await api.post_c2c_message(
            "user-1",
            msg_type=2,
            markdown={"content": "# 标题"},
            suggest_prompt=["总结成三点"],
        )

        self.assertEqual(
            [{"text": "继续展开"}, {"text": "换个角度"}],
            http.calls[0][1]["json"]["suggest_prompt"],
        )
        self.assertEqual(
            [{"text": "总结成三点"}],
            http.calls[1][1]["json"]["suggest_prompt"],
        )

    async def test_post_c2c_message_rejects_suggest_prompt_for_other_message_types(self):
        api = BotAPI(RecordingHttp())

        for msg_type in (6, 7, 8):
            with self.subTest(msg_type=msg_type), self.assertRaises(ValueError):
                await api.post_c2c_message("user-1", msg_type=msg_type, suggest_prompt=["建议"])

    async def test_c2c_message_reply_forwards_suggest_prompt(self):
        http = RecordingHttp()
        api = BotAPI(http)
        incoming = C2CMessage(api, "event-1", {"id": "msg-in", "author": {"user_openid": "user-1"}})

        await incoming.reply(content="收到", suggest_prompt=["查看详情"])

        payload = http.calls[0][1]["json"]
        self.assertEqual("msg-in", payload["msg_id"])
        self.assertEqual([{"text": "查看详情"}], payload["suggest_prompt"])

    async def test_post_c2c_stream_message_supports_states_11_20_suggest_prompt_and_is_wakeup(self):
        http = RecordingHttp({"id": "stream-id"})
        api = BotAPI(http)

        await api.post_c2c_stream_message(
            "user-1",
            input_mode="append",
            input_state=StreamInputState.SUGGEST_GENERATING,
            content_type="markdown",
            content_raw="",
            msg_id="msg-in",
            msg_seq=1,
            index=1,
            stream_msg_id="stream-id",
        )
        await api.post_c2c_stream_message(
            "user-1",
            input_mode="append",
            input_state=StreamInputState.COMPLETED,
            content_type="markdown",
            content_raw="",
            msg_seq=2,
            index=2,
            stream_msg_id="stream-id",
            is_wakeup=True,
            suggest_prompt=["继续展开讲讲", "换成更短的版本"],
        )

        suggesting_payload = http.calls[0][1]["json"]
        completed_payload = http.calls[1][1]["json"]
        self.assertEqual(11, suggesting_payload["input_state"])
        self.assertNotIn("event_id", suggesting_payload)
        self.assertEqual(20, completed_payload["input_state"])
        self.assertTrue(completed_payload["is_wakeup"])
        self.assertNotIn("msg_id", completed_payload)
        self.assertEqual(
            [{"text": "继续展开讲讲"}, {"text": "换成更短的版本"}],
            completed_payload["suggest_prompt"],
        )

    async def test_post_c2c_stream_message_validates_state_and_types(self):
        api = BotAPI(RecordingHttp())

        for invalid_state in (StreamInputState.GENERATING, StreamInputState.DONE, StreamInputState.SUGGEST_GENERATING):
            with self.subTest(state=invalid_state), self.assertRaises(ValueError):
                await api.post_c2c_stream_message(
                    "user-1",
                    input_mode="append",
                    input_state=invalid_state,
                    content_type="markdown",
                    content_raw="",
                    msg_seq=1,
                    index=0,
                    suggest_prompt=["建议"],
                )

        with self.assertRaises(TypeError):
            await api.post_c2c_stream_message(
                "user-1",
                input_mode="append",
                input_state=True,
                content_type="markdown",
                content_raw="",
                msg_seq=1,
                index=0,
            )

        with self.assertRaises(TypeError):
            await api.post_c2c_stream_message(
                "user-1",
                input_mode="append",
                input_state=StreamInputState.GENERATING,
                content_type="markdown",
                content_raw="",
                msg_seq=1,
                index=0,
                is_wakeup="yes",
            )

    async def test_client_send_helpers_forward_and_validate_suggest_prompt(self):
        api = RecordingApi()
        dummy = type("DummyClient", (), {"api": api})()
        c2c_target = ReplyTarget(scope="c2c", target_id="user-1", message_id="inbound-1")
        group_target = ReplyTarget(scope="group", target_id="group-1", message_id="inbound-2")

        await Client.send_text(dummy, c2c_target, "单段文本", suggest_prompt=["下一步"])
        await Client.send_markdown(dummy, c2c_target, "# 标题", suggest_prompt=["补充例子"])
        await Client.send_text_with_keyboard(
            dummy,
            c2c_target,
            "请选择",
            {"content": {"rows": []}},
            suggest_prompt=["换一批"],
        )
        await Client.send_wakeup(dummy, c2c_target, "召回消息", suggest_prompt=["查看更新"])

        self.assertEqual([{"text": "下一步"}], api.calls[0][2]["suggest_prompt"])
        self.assertEqual([{"text": "补充例子"}], api.calls[1][2]["suggest_prompt"])
        self.assertEqual([{"text": "换一批"}], api.calls[2][2]["suggest_prompt"])
        self.assertEqual([{"text": "查看更新"}], api.calls[3][2]["suggest_prompt"])
        self.assertTrue(api.calls[3][2]["is_wakeup"])

        with self.assertRaises(ValueError):
            await Client.send(dummy, group_target, content="群消息", suggest_prompt=["不可用"])
        with self.assertRaises(ValueError):
            await Client.send_text(dummy, group_target, "群消息", suggest_prompt=["不可用"])
        with self.assertRaises(ValueError):
            await Client.send(
                dummy,
                c2c_target,
                msg_type=MessageType.MEDIA,
                media={"file_info": "info"},
                suggest_prompt=["不可用"],
            )

    async def test_send_text_attaches_suggest_prompt_only_to_final_chunk(self):
        api = RecordingApi()
        dummy = type("DummyClient", (), {"api": api})()
        c2c_target = ReplyTarget(scope="c2c", target_id="user-1")
        long_text = "a" * 5100

        await Client.send_text(dummy, c2c_target, long_text, suggest_prompt=["总结重点"])

        self.assertEqual(2, len(api.calls))
        self.assertNotIn("suggest_prompt", api.calls[0][2])
        self.assertEqual([{"text": "总结重点"}], api.calls[1][2]["suggest_prompt"])


class StreamSessionSuggestPromptTests(unittest.IsolatedAsyncioTestCase):
    async def test_complete_with_suggest_prompt_skips_state_10_and_sends_state_20(self):
        api = RecordingApi()
        session = StreamSession(
            api,
            openid="user-1",
            msg_id="msg-in",
            event_id="event-in",
            msg_seq=3,
            clock=lambda: 100.0,
        )

        await session.update("正文内容")
        await session.complete(suggest_prompt=["继续展开", "换个例子"])

        states = [call[2]["input_state"] for call in api.calls]
        self.assertEqual([1, 20], states)
        self.assertEqual(
            [{"text": "继续展开"}, {"text": "换个例子"}],
            api.calls[1][2]["suggest_prompt"],
        )
        self.assertNotIn("suggest_prompt", api.calls[0][2])

    async def test_start_suggest_transitions_from_state_1_to_11_to_20(self):
        api = RecordingApi()
        session = StreamSession(
            api,
            openid="user-1",
            msg_id="msg-in",
            event_id="event-in",
            msg_seq=4,
            clock=lambda: 100.0,
        )

        await session.update("第 1 段")
        await session.start_suggest("完整正文")
        self.assertTrue(session.suggest_generating)
        self.assertFalse(session.completed)
        with self.assertRaises(RuntimeError):
            await session.update("不允许继续更新正文")

        await session.complete(suggest_prompt=["总结"])

        self.assertTrue(session.completed)
        self.assertEqual([1, 11, 20], [call[2]["input_state"] for call in api.calls])
        self.assertEqual(["第 1 段", "完整正文", "完整正文"], [call[2]["content_raw"] for call in api.calls])
        self.assertEqual([{"text": "总结"}], api.calls[2][2]["suggest_prompt"])

    async def test_complete_without_suggest_prompt_after_start_suggest_still_uses_state_20(self):
        api = RecordingApi()
        session = StreamSession(
            api,
            openid="user-1",
            msg_id="msg-in",
            event_id="event-in",
            msg_seq=5,
            clock=lambda: 100.0,
        )

        await session.update("正文")
        await session.start_suggest()
        await session.complete()

        self.assertEqual([1, 11, 20], [call[2]["input_state"] for call in api.calls])
        self.assertNotIn("suggest_prompt", api.calls[2][2])

    async def test_invalid_suggest_prompt_does_not_mark_session_completed(self):
        api = RecordingApi()
        session = StreamSession(
            api,
            openid="user-1",
            msg_id="msg-in",
            event_id="event-in",
            msg_seq=6,
            clock=lambda: 100.0,
        )

        await session.update("正文")
        with self.assertRaises(ValueError):
            await session.complete(suggest_prompt=[])

        self.assertFalse(session.completed)
        await session.complete(suggest_prompt=["有效建议"])
        self.assertTrue(session.completed)
        self.assertEqual(20, api.calls[-1][2]["input_state"])

    async def test_stream_session_retries_5xxxx_server_errors_with_jitter_and_stops_on_4xxxx(self):
        class FlakyStreamApi:
            def __init__(self, outcomes):
                self.outcomes = list(outcomes)
                self.calls = []

            async def post_c2c_stream_message(self, openid, **payload):
                self.calls.append((openid, dict(payload)))
                item = self.outcomes.pop(0)
                if isinstance(item, BaseException):
                    raise item
                return item

        sleeps = []

        async def record_sleep(delay):
            sleeps.append(delay)

        api = FlakyStreamApi(
            [
                ApiError("流式消息分片发送失败", status=500, code=50055007),
                ApiError("系统繁忙", status=400, code=50015001),
                {"id": "stream-ok"},
            ]
        )
        session = StreamSession(
            api,
            openid="user-1",
            msg_id="msg-in",
            event_id="event-in",
            msg_seq=7,
            retry_jitter=0.5,
            jitter_random=lambda: 0.5,
            sleep=record_sleep,
            clock=lambda: 100.0,
        )

        await session.update("hello")

        self.assertEqual([1.25, 2.5], sleeps)
        self.assertEqual([0, 1, 2], [call[1]["index"] for call in api.calls])

        non_retryable_api = FlakyStreamApi([ApiError("已结束", status=400, code=40034018)])
        failing_session = StreamSession(
            non_retryable_api,
            openid="user-1",
            msg_id="msg-in",
            event_id="event-in",
            msg_seq=8,
            sleep=record_sleep,
            clock=lambda: 100.0,
        )
        with self.assertRaises(ApiError):
            await failing_session.update("hello")
        self.assertEqual(1, len(non_retryable_api.calls))

    async def test_client_open_stream_passes_content_type_is_wakeup_and_default_jitter(self):
        api = RecordingApi()
        dummy = type("DummyClient", (), {"api": api})()
        target = ReplyTarget(scope="c2c", target_id="user-1", message_id="msg-in")

        session = Client.open_stream(dummy, target, content_type="text", is_wakeup=True)

        self.assertEqual("text", session.content_type)
        self.assertTrue(session.is_wakeup)
        self.assertEqual(DEFAULT_RETRY_JITTER, session.retry_jitter)


class ErrorHandlingAndRetryStrategyTests(unittest.IsolatedAsyncioTestCase):
    def test_error_code_helpers_and_api_error_properties(self):
        self.assertEqual(50000000, SERVER_ERROR_CODE_MIN)
        self.assertEqual(59999999, SERVER_ERROR_CODE_MAX)
        self.assertEqual(40011027, TOKEN_EXPIRED_ERR_CODE)
        self.assertEqual(frozenset({40011028, 40054004, 40034101, 40011036}), RELATION_INVALID_ERR_CODES)
        self.assertEqual(frozenset({40034145, 40034146}), DAILY_PROACTIVE_LIMIT_ERR_CODES)
        self.assertEqual(frozenset({40054013}), USER_REJECTED_ERR_CODES)
        self.assertEqual(frozenset({40034105}), PROACTIVE_DISABLED_ERR_CODES)

        self.assertTrue(is_server_error_code(50000000))
        self.assertTrue(is_server_error_code(59999999))
        self.assertFalse(is_server_error_code(49999999))
        self.assertFalse(is_server_error_code(60000000))
        self.assertFalse(is_server_error_code(True))
        self.assertTrue(is_token_expired_error_code(40011027))
        self.assertTrue(is_retryable_error_code(50015001))
        self.assertTrue(is_retryable_error_code(40011027))
        self.assertFalse(is_retryable_error_code(40011028))
        self.assertTrue(is_relation_invalid_error_code(40011028))
        self.assertTrue(is_relation_invalid_error_code(40011036))
        self.assertTrue(is_daily_proactive_limit_error_code(40034145))
        self.assertTrue(is_daily_proactive_limit_error_code(40034146))

        token_error = ApiError.from_response(
            status=400,
            payload={"err_code": 40011027, "message": "AccessToken无效或过期", "trace_id": "body-trace"},
            trace_id=None,
            method="POST",
            url="https://api.bot.qq.com/v2/users/u/messages",
        )
        self.assertIsInstance(token_error, AuthenticationError)
        self.assertEqual("body-trace", token_error.trace_id)
        self.assertTrue(token_error.is_token_expired)
        self.assertTrue(token_error.is_retryable)
        self.assertFalse(token_error.is_server_error)

        relation_error = ApiError("资源不存在", status=400, code=40011028)
        self.assertTrue(relation_error.is_relation_invalid)
        self.assertFalse(relation_error.is_retryable)

        limit_error = ApiError("达到每日上限", status=400, code=40034145)
        self.assertTrue(limit_error.is_daily_proactive_limit)
        self.assertFalse(limit_error.is_retryable)

    async def test_api_client_refreshes_token_once_on_40011027_for_any_http_status(self):
        for status in (200, 400, 403):
            with self.subTest(status=status):
                provider = FakeTokenProvider(tokens=["stale-token", "fresh-token"])
                session = FakeSession(
                    [
                        FakeResponse(
                            status=status,
                            payload={"err_code": 40011027, "message": "AccessToken无效或过期"},
                        ),
                        FakeResponse(status=200, payload={"id": "ok"}),
                    ]
                )
                client = ApiClient(provider, session=session, max_retries=0)

                result = await client.post("/v2/users/u/messages", json_body={"content": "hi"})

                self.assertEqual({"id": "ok"}, result)
                self.assertEqual(1, provider.force_refresh_calls)
                self.assertEqual("QQBot stale-token", session.calls[0][2]["headers"]["Authorization"])
                self.assertEqual("QQBot fresh-token", session.calls[1][2]["headers"]["Authorization"])

        # 刷新一次后仍然返回 40011027 时立即抛出认证错误，避免无限重试。
        provider = FakeTokenProvider(tokens=["stale-token", "still-bad"])
        session = FakeSession(
            [
                FakeResponse(status=400, payload={"err_code": 40011027, "message": "expired"}),
                FakeResponse(status=400, payload={"err_code": 40011027, "message": "still expired"}),
            ]
        )
        client = ApiClient(provider, session=session, max_retries=2)
        with self.assertRaises(AuthenticationError) as caught:
            await client.get("/v2/users/u/info")
        self.assertEqual(40011027, caught.exception.code)
        self.assertEqual(2, len(session.calls))

    async def test_api_client_retries_5xxxx_with_jitter_and_skips_4xxxx_even_on_http_500(self):
        delays = []

        async def record_sleep(delay):
            delays.append(delay)

        session = FakeSession(
            [
                FakeResponse(status=400, payload={"err_code": 50015001, "message": "系统繁忙"}),
                FakeResponse(status=500, payload={"err_code": 50055002, "message": "发送异常"}),
                FakeResponse(status=200, payload={"ok": True}),
            ]
        )
        client = ApiClient(
            FakeTokenProvider(),
            session=session,
            max_retries=2,
            retry_base_delay=1.0,
            retry_jitter=0.5,
            jitter_random=lambda: 0.5,
            sleep=record_sleep,
        )

        result = await client.get("/v2/users/u/info")

        self.assertEqual({"ok": True}, result)
        self.assertEqual([1.25, 2.5], delays)
        self.assertEqual(3, len(session.calls))

        # HTTP 500 响应体携带 4xxxx 业务错误代码时立即抛出异常。
        for code in (40011028, 40054004, 40034101, 40011036, 40034145, 40034146, 40054013, 40034105):
            with self.subTest(code=code):
                non_retry_session = FakeSession([FakeResponse(status=500, payload={"err_code": code, "message": "no"})])
                non_retry_client = ApiClient(FakeTokenProvider(), session=non_retry_session, max_retries=2)
                with self.assertRaises(ApiError) as caught:
                    await non_retry_client.get("/v2/users/u/info")
                self.assertEqual(code, caught.exception.code)
                self.assertEqual(1, len(non_retry_session.calls))

    async def test_api_client_keeps_proactive_post_non_retriable_on_server_error(self):
        session = FakeSession(
            [
                FakeResponse(status=500, payload={"err_code": 50055001, "message": "发送异常"}),
                FakeResponse(status=200, payload={"id": "duplicate"}),
            ]
        )
        client = ApiClient(FakeTokenProvider(), session=session, max_retries=2)

        with self.assertRaises(ApiError) as caught:
            await client.post("/v2/users/u/messages", json_body={"content": "proactive"})

        self.assertEqual(50055001, caught.exception.code)
        self.assertEqual(1, len(session.calls))

    async def test_send_policy_classifies_5xxxx_and_key_unreachable_codes_and_applies_jitter(self):
        self.assertEqual(SendErrorCategory.TRANSIENT, classify_send_error(50000000))
        self.assertEqual(SendErrorCategory.TRANSIENT, classify_send_error(50015001))
        self.assertEqual(SendErrorCategory.TRANSIENT, classify_send_error(59999999))
        self.assertIn("服务端内部错误", describe_send_error(50015001))

        for code in (40011027, 40011028, 40011036, 40034145, 40034146, 40054004, 40034101, 40054013, 40034105):
            with self.subTest(code=code):
                self.assertEqual(SendErrorCategory.UNREACHABLE, classify_send_error(code))

        sleeps = []
        now = [0.0]

        async def fake_sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        seen = []
        outcomes = [
            ApiError("系统繁忙", status=500, code=50015001),
            {"id": "sent"},
        ]

        async def attempt(payload):
            seen.append(dict(payload))
            item = outcomes.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item

        policy = MessageSendPolicy(
            backoff_base=2.0,
            backoff_jitter=0.5,
            jitter_random=lambda: 0.5,
            clock=lambda: now[0],
            sleep=fake_sleep,
        )
        result = await policy.execute({"content": "hi", "msg_id": "m-1", "msg_seq": 9}, attempt)

        self.assertEqual({"id": "sent"}, result)
        self.assertEqual([2.5], sleeps)
        # 重试发送消息时保持 msg_id 与 msg_seq 不变以满足平台幂等去重要求。
        self.assertEqual(("m-1", 9), (seen[0]["msg_id"], seen[0]["msg_seq"]))
        self.assertEqual(("m-1", 9), (seen[1]["msg_id"], seen[1]["msg_seq"]))

        for bad_jitter in (-0.1, 1.1, float("nan"), True):
            with self.subTest(bad_jitter=bad_jitter), self.assertRaises(ValueError):
                MessageSendPolicy(backoff_jitter=bad_jitter)
            with self.subTest(bad_api_jitter=bad_jitter), self.assertRaises(ValueError):
                ApiClient(FakeTokenProvider(), retry_jitter=bad_jitter)

    async def test_client_and_bot_http_enable_default_jitter(self):
        client = Client(Intents.none(), bot_log=None)
        try:
            self.assertEqual(DEFAULT_BACKOFF_JITTER, client._send_policy.backoff_jitter)
            self.assertEqual(DEFAULT_RETRY_JITTER, client.http.retry_jitter)
            http = BotHttp(timeout=5)
            self.assertEqual(DEFAULT_RETRY_JITTER, http.retry_jitter)
        finally:
            await client.close()


class OfflineEventAndAnnounceCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    def test_offline_group_msg_switch_events_warn_and_remain_compatible(self):
        dispatched = []
        state = ConnectionState(lambda event, value: dispatched.append((event, value)), None)

        with self.assertWarnsRegex(DeprecationWarning, "GROUP_BOT_RECV_SCOPE_CHANGE"):
            state.parsers["group_msg_receive"](
                {"id": "evt-1", "d": {"timestamp": 1, "group_openid": "g1", "op_member_openid": "u1"}}
            )
        with self.assertWarnsRegex(DeprecationWarning, "GROUP_BOT_RECV_SCOPE_CHANGE"):
            state.parsers["group_msg_reject"](
                {"id": "evt-2", "d": {"timestamp": 2, "group_openid": "g1", "op_member_openid": "u1"}}
            )

        self.assertEqual(["group_msg_receive", "group_msg_reject"], [name for name, _ in dispatched])
        self.assertIsInstance(dispatched[0][1], GroupManageEvent)
        self.assertIsInstance(dispatched[1][1], GroupManageEvent)

    async def test_post_group_message_accepts_recv_scope_change_event_id(self):
        http = RecordingHttp({"id": "group-msg"})
        api = BotAPI(http)

        await api.post_group_message("group-1", content="收到变更通知", event_id="recv-scope-evt-1")

        route, kwargs = http.calls[0]
        self.assertEqual("/v2/groups/{group_openid}/messages", route.path)
        self.assertEqual("recv-scope-evt-1", kwargs["json"]["event_id"])

    async def test_offline_guild_announce_methods_warn_and_keep_routes(self):
        http = RecordingHttp({"guild_id": "g1"})
        api = BotAPI(http)

        with self.assertWarns(DeprecationWarning):
            await api.create_announce("g1", "c1", "m1")
        with self.assertWarns(DeprecationWarning):
            await api.create_recommend_announce("g1", AnnouncesType.MEMBER, [{"channel_id": "c1", "introduce": "hi"}])
        with self.assertWarns(DeprecationWarning):
            await api.delete_announce("g1", "m1")

        self.assertEqual(
            [
                ("POST", "/guilds/{guild_id}/announces"),
                ("POST", "/guilds/{guild_id}/announces"),
                ("DELETE", "/guilds/{guild_id}/announces/{message_id}"),
            ],
            [(route.method, route.path) for route, _ in http.calls],
        )


if __name__ == "__main__":
    unittest.main()
