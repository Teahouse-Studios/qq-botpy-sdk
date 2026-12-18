import asyncio
import json
import logging
import time
import unittest

import httpx

from botpy.api import BotAPI
from botpy.connection import ConnectionSession
from botpy.errors import NotFoundError, ServerError
from botpy.flags import Intents
from botpy.http import BotHttp, Route
from botpy.client import Client
from botpy.protocol import (
    ApiClient,
    ApiError,
    MessageSendPolicy,
    ReplyLimiter,
    ReplyTarget,
    TokenManager,
    TransportError,
)


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None, delay=0):
        self.status = status
        self.status_code = status
        self.payload = payload
        self.headers = headers or {}
        self.delay = delay

    @property
    def text(self):
        if self.payload is None:
            return ""
        if isinstance(self.payload, str):
            return self.payload
        return json.dumps(self.payload)


class FakeRequestContext:
    def __init__(self, result):
        self.result = result

    async def __aenter__(self):
        if isinstance(self.result, BaseException):
            raise self.result
        if getattr(self.result, "delay", 0):
            await asyncio.sleep(self.result.delay)
        return self.result

    def __await__(self):
        async def resolve():
            if isinstance(self.result, BaseException):
                raise self.result
            if getattr(self.result, "delay", 0):
                await asyncio.sleep(self.result.delay)
            return self.result

        return resolve().__await__()

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False

    @property
    def is_closed(self):
        return self.closed

    def post(self, url, **kwargs):
        kwargs = dict(kwargs)
        if "headers" in kwargs:
            kwargs["headers"] = dict(kwargs["headers"])
        self.calls.append(("POST", url, kwargs))
        return FakeRequestContext(self.responses.pop(0))

    def request(self, method, url, **kwargs):
        kwargs = dict(kwargs)
        if "headers" in kwargs:
            kwargs["headers"] = dict(kwargs["headers"])
        self.calls.append((method, url, kwargs))
        return FakeRequestContext(self.responses.pop(0))

    async def close(self):
        self.closed = True


class FakeTokenProvider:
    app_id = "app-id"

    def __init__(self, tokens=None):
        self.calls = 0
        self.force_refresh_calls = 0
        self.tokens = list(tokens or ["access-token"])
        self.current_token = self.tokens.pop(0)

    async def get_access_token(self, force_refresh=False):
        self.calls += 1
        if force_refresh:
            self.force_refresh_calls += 1
            if self.tokens:
                self.current_token = self.tokens.pop(0)
        return self.current_token


class LegacyTokenProvider(FakeTokenProvider):
    async def check_token(self):
        await self.get_access_token()

    def get_string(self):
        return "QQBot access-token"

    async def close(self):
        return None


class TokenManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_token_requests_are_singleflight(self):
        session = FakeSession([FakeResponse(payload={"access_token": "token", "expires_in": "7200"}, delay=0.02)])
        manager = TokenManager("app", "secret", session=session)

        tokens = await asyncio.gather(*(manager.get_access_token() for _ in range(10)))

        self.assertEqual(["token"] * 10, tokens)
        self.assertEqual(1, len(session.calls))
        self.assertEqual("valid", manager.status)

    async def test_cached_token_avoids_network_request(self):
        session = FakeSession([])
        manager = TokenManager("app", "secret", session=session)
        manager.set_cached_token("cached", time.time() + 3600)

        token = await manager.get_access_token()

        self.assertEqual("cached", token)
        self.assertEqual([], session.calls)

    async def test_refresh_margin_is_fixed_when_token_is_cached(self):
        session = FakeSession([FakeResponse(payload={"access_token": "fresh", "expires_in": "7200"})])
        manager = TokenManager("app", "secret", session=session, refresh_margin=60)
        manager.set_cached_token("stale", time.time() + 30)

        token = await manager.get_access_token()

        self.assertEqual("fresh", token)
        self.assertEqual(1, len(session.calls))

    async def test_background_refresh_is_singleton_and_stops_on_close(self):
        manager = TokenManager("app", "secret", session=FakeSession([]))
        manager.set_cached_token("cached", time.time() + 3600)

        first = manager.start_background_refresh()
        second = manager.start_background_refresh()
        await asyncio.sleep(0)

        self.assertIs(first, second)
        self.assertFalse(first.done())
        await manager.close()
        self.assertTrue(first.done())

    async def test_concurrent_stale_token_refreshes_are_singleflight(self):
        session = FakeSession([FakeResponse(payload={"access_token": "fresh", "expires_in": "7200"}, delay=0.02)])
        manager = TokenManager("app", "secret", session=session)
        manager.set_cached_token("stale", time.time() + 3600)

        tokens = await asyncio.gather(*(manager.refresh_access_token("stale") for _ in range(10)))

        self.assertEqual(["fresh"] * 10, tokens)
        self.assertEqual(1, len(session.calls))

    async def test_closed_token_manager_cannot_reopen_session(self):
        session = FakeSession([])
        manager = TokenManager("app", "secret", session=session)
        await manager.close()

        with self.assertRaises(RuntimeError):
            await manager.get_access_token()

        self.assertEqual([], session.calls)

    async def test_close_releases_owned_httpx_session(self):
        manager = TokenManager("app", "secret")
        session = await manager._get_session()

        await manager.close()

        self.assertTrue(session.is_closed)


class ApiClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_request_adds_auth_headers_and_parses_json(self):
        provider = FakeTokenProvider()
        session = FakeSession([FakeResponse(payload={"ok": True})])
        client = ApiClient(provider, session=session)

        result = await client.get("/test")

        self.assertEqual({"ok": True}, result)
        method, url, kwargs = session.calls[0]
        self.assertEqual("GET", method)
        self.assertEqual("https://api.bot.qq.com/test", url)
        self.assertEqual("QQBot access-token", kwargs["headers"]["Authorization"])
        self.assertEqual("app-id", kwargs["headers"]["X-Union-Appid"])

    async def test_debug_log_includes_redacted_truncated_response_and_safe_url(self):
        logger = logging.getLogger("tests.botpy.protocol.response")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        session = FakeSession(
            [
                FakeResponse(
                    payload={
                        "is_end": True,
                        "access-token": "token-secret",
                        "user_openids": ["user-secret"],
                        "content": "message-secret",
                        "nested": {"safe": "x" * 2000},
                    },
                    headers={"X-Tps-trace-Id": "trace-id"},
                )
            ]
        )
        client = ApiClient(FakeTokenProvider(), session=session, logger=logger)

        with self.assertLogs(logger, level="DEBUG") as captured:
            await client.get(
                "https://upload.example.com/object?X-Amz-Signature=query-secret",
                auth=False,
            )

        output = "\n".join(captured.output)
        self.assertIn('"is_end":true', output)
        self.assertIn("<redacted>", output)
        self.assertIn("chars truncated", output)
        self.assertIn("https://upload.example.com/object", output)
        for secret in ("token-secret", "user-secret", "message-secret", "query-secret"):
            self.assertNotIn(secret, output)

    async def test_response_summary_does_not_repr_unknown_objects(self):
        from botpy.protocol.http import _summarize_payload

        class SecretObject:
            def __repr__(self):
                return "unknown-object-secret"

        summary = _summarize_payload({"value": SecretObject(), "data": b"secret bytes"})

        self.assertNotIn("unknown-object-secret", summary)
        self.assertNotIn("secret bytes", summary)
        self.assertIn("<SecretObject>", summary)
        self.assertIn("bytes", summary)

    async def test_safe_request_retries_transport_error(self):
        delays = []

        async def record_sleep(delay):
            delays.append(delay)

        provider = FakeTokenProvider()
        session = FakeSession([httpx.NetworkError("reset"), FakeResponse(payload={"ok": True})])
        client = ApiClient(provider, session=session, sleep=record_sleep)

        result = await client.get("/retry")

        self.assertEqual({"ok": True}, result)
        self.assertEqual(2, len(session.calls))
        self.assertEqual([0.5], delays)

    async def test_post_retries_connection_failure_before_request_is_sent(self):
        delays = []

        async def record_sleep(delay):
            delays.append(delay)

        session = FakeSession([httpx.ConnectTimeout("connect timeout"), FakeResponse(payload={"ok": True})])
        client = ApiClient(FakeTokenProvider(), session=session, sleep=record_sleep)

        result = await client.post("/messages", json_body={"content": "hello"})

        self.assertEqual({"ok": True}, result)
        self.assertEqual(2, len(session.calls))
        self.assertEqual([0.5], delays)

    async def test_api_error_contains_platform_context(self):
        provider = FakeTokenProvider()
        session = FakeSession(
            [
                FakeResponse(
                    status=400,
                    payload={"code": 12345, "message": "bad request"},
                    headers={"X-Tps-trace-Id": "trace-id"},
                )
            ]
        )
        client = ApiClient(provider, session=session)

        with self.assertRaises(ApiError) as caught:
            await client.post("/failed", json_body={"value": 1})

        self.assertEqual(400, caught.exception.status)
        self.assertEqual(12345, caught.exception.code)
        self.assertEqual("trace-id", caught.exception.trace_id)
        self.assertEqual("POST", caught.exception.method)

    async def test_204_returns_none(self):
        client = ApiClient(FakeTokenProvider(), session=FakeSession([FakeResponse(status=204)]))

        self.assertIsNone(await client.delete("/resource"))

    async def test_close_releases_owned_httpx_session(self):
        client = ApiClient(FakeTokenProvider())
        session = await client._get_session()

        await client.close()

        self.assertTrue(session.is_closed)

    async def test_401_refreshes_token_once_and_retries(self):
        provider = FakeTokenProvider(tokens=["expired-token", "fresh-token"])
        session = FakeSession(
            [
                FakeResponse(status=401, payload={"message": "expired"}),
                FakeResponse(payload={"ok": True}),
            ]
        )
        client = ApiClient(provider, session=session, max_retries=0)

        result = await client.post("/refresh", json_body={"value": 1})

        self.assertEqual({"ok": True}, result)
        self.assertEqual(1, provider.force_refresh_calls)
        self.assertEqual("QQBot expired-token", session.calls[0][2]["headers"]["Authorization"])
        self.assertEqual("QQBot fresh-token", session.calls[1][2]["headers"]["Authorization"])

    async def test_concurrent_401_responses_share_one_token_refresh(self):
        provider = FakeTokenProvider(tokens=["expired-token", "fresh-token"])
        session = FakeSession(
            [
                FakeResponse(status=401, payload={"message": "expired"}, delay=0.02),
                FakeResponse(status=401, payload={"message": "expired"}, delay=0.02),
                FakeResponse(payload={"ok": 1}),
                FakeResponse(payload={"ok": 2}),
            ]
        )
        client = ApiClient(provider, session=session, max_retries=0)

        results = await asyncio.gather(client.get("/first"), client.get("/second"))

        self.assertEqual([{"ok": 1}, {"ok": 2}], results)
        self.assertEqual(1, provider.force_refresh_calls)
        self.assertEqual(
            ["QQBot expired-token", "QQBot expired-token"],
            [call[2]["headers"]["Authorization"] for call in session.calls[:2]],
        )
        self.assertEqual(
            ["QQBot fresh-token", "QQBot fresh-token"],
            [call[2]["headers"]["Authorization"] for call in session.calls[2:]],
        )

    async def test_transport_error_counts_request_after_401_retry(self):
        provider = FakeTokenProvider(tokens=["expired-token", "fresh-token"])
        session = FakeSession(
            [
                FakeResponse(status=401, payload={"message": "expired"}),
                httpx.RemoteProtocolError("response lost"),
            ]
        )
        client = ApiClient(provider, session=session, max_retries=0)

        with self.assertRaises(TransportError) as caught:
            await client.post("/messages", json_body={"content": "hello"})

        self.assertEqual(2, caught.exception.attempts)

    async def test_closed_http_client_cannot_reopen_session(self):
        session = FakeSession([FakeResponse(payload={"ok": True})])
        client = ApiClient(FakeTokenProvider(), session=session)
        await client.close()

        with self.assertRaises(RuntimeError):
            await client.get("/after-close")

        self.assertEqual([], session.calls)

    async def test_close_during_backoff_aborts_retry_with_attempt_count(self):
        session = FakeSession([httpx.NetworkError("reset"), FakeResponse(payload={"ok": True})])
        client = None

        async def close_during_backoff(delay):
            await client.close()

        client = ApiClient(
            FakeTokenProvider(),
            session=session,
            sleep=close_during_backoff,
        )

        with self.assertRaises(TransportError) as caught:
            await client.get("/retry")

        self.assertEqual(1, caught.exception.attempts)
        self.assertEqual(1, len(session.calls))

    async def test_unsafe_post_does_not_retry_by_default(self):
        provider = FakeTokenProvider()
        session = FakeSession([httpx.NetworkError("reset")])
        client = ApiClient(provider, session=session)

        with self.assertRaises(TransportError) as caught:
            await client.post("/messages", json_body={"content": "hello"})

        self.assertEqual(1, len(session.calls))
        self.assertEqual("POST", caught.exception.method)
        self.assertIsInstance(caught.exception.cause, httpx.NetworkError)
        self.assertEqual(1, caught.exception.attempts)
        self.assertIn("cause=NetworkError", str(caught.exception))


class MessageTransportRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_group_and_c2c_messages_send_new_payload_fields(self):
        class Http:
            def __init__(self):
                self.calls = []

            async def request(inner_self, route, **kwargs):
                inner_self.calls.append((route, kwargs["json"]))
                return {"id": "message"}

        card = {
            "type": "tuwen",
            "content": {
                "title": "Title",
                "description": "Description",
                "url": "https://example.com",
                "pic_url": "https://example.com/image.png",
            },
        }
        http = Http()
        api = BotAPI(http)

        await api.post_group_message("group", msg_type=8, card=card)
        await api.post_c2c_message(
            "user",
            msg_type=6,
            input_notify={"input_type": 1, "input_second": 5},
            is_wakeup=True,
        )

        self.assertEqual("/v2/groups/{group_openid}/messages", http.calls[0][0].path)
        self.assertEqual(card, http.calls[0][1]["card"])
        self.assertEqual(8, http.calls[0][1]["msg_type"])
        self.assertEqual(6, http.calls[1][1]["msg_type"])
        self.assertEqual({"input_type": 1, "input_second": 5}, http.calls[1][1]["input_notify"])
        self.assertTrue(http.calls[1][1]["is_wakeup"])

    async def test_http_retry_waits_for_gateway_to_resume(self):
        retry_started = asyncio.Event()
        client = Client(Intents.none(), bot_log=None, gateway_send_timeout=1)
        provider = LegacyTokenProvider()
        session = FakeSession([httpx.ConnectTimeout("connect timeout"), FakeResponse(payload={"id": "sent"})])
        pool = ConnectionSession(
            max_async=1,
            connect=lambda session: None,
            dispatch=lambda *args: None,
            loop=asyncio.get_running_loop(),
        )
        shard = {"shards": {"shard_id": 0, "shard_count": 1}}
        pool.add(shard)
        pool.mark_ready(shard)
        client._connection = pool

        async def disconnect_during_backoff(delay):
            pool.mark_disconnected(shard)
            retry_started.set()

        http = BotHttp(timeout=5)
        http._token = provider
        http._client = ApiClient(provider, session=session, sleep=disconnect_during_backoff)
        client.http = http
        client.api._http = http
        target = ReplyTarget(scope="group", target_id="group", message_id="inbound-message")

        sending = asyncio.create_task(client.send_markdown(target, "# queued"))
        await retry_started.wait()
        await asyncio.sleep(0)
        self.assertFalse(sending.done())
        self.assertEqual(1, len(session.calls))

        pool.mark_ready(shard)
        result = await sending

        self.assertEqual({"id": "sent"}, result)
        self.assertEqual(2, len(session.calls))
        await client.close()

    async def test_gateway_timeout_after_transport_failure_keeps_attempt_count(self):
        client = Client(Intents.none(), bot_log=None, gateway_send_timeout=0)
        provider = LegacyTokenProvider()
        session = FakeSession([httpx.ConnectTimeout("connect timeout")])
        pool = ConnectionSession(
            max_async=1,
            connect=lambda session: None,
            dispatch=lambda *args: None,
            loop=asyncio.get_running_loop(),
        )
        shard = {"shards": {"shard_id": 0, "shard_count": 1}}
        pool.add(shard)
        pool.mark_ready(shard)
        client._connection = pool

        async def disconnect_during_backoff(delay):
            pool.mark_disconnected(shard)

        http = BotHttp(timeout=5)
        http._token = provider
        http._client = ApiClient(provider, session=session, sleep=disconnect_during_backoff)
        client.http = http
        client.api._http = http
        target = ReplyTarget(scope="group", target_id="group", message_id="inbound-message")

        with self.assertRaises(TransportError) as caught:
            await client.send_markdown(target, "# queued")

        self.assertEqual(1, caught.exception.attempts)
        self.assertIn("retry aborted", str(caught.exception))
        self.assertEqual(1, len(session.calls))
        await client.close()

    async def test_passive_group_markdown_retries_stale_connection_once(self):
        delays = []
        now = [0.0]

        async def record_sleep(delay):
            delays.append(delay)
            now[0] += delay

        provider = LegacyTokenProvider()
        session = FakeSession([httpx.RemoteProtocolError("stale keep-alive"), FakeResponse(payload={"id": "sent"})])
        http = BotHttp(timeout=5)
        http._token = provider
        http._client = ApiClient(provider, session=session)
        limiter = ReplyLimiter()
        policy = MessageSendPolicy(backoff_base=0.5, clock=lambda: now[0], sleep=record_sleep)
        dummy = type("DummyClient", (), {"api": BotAPI(http), "_reply_limiter": limiter, "_send_policy": policy})()
        target = ReplyTarget(
            scope="group",
            target_id="group",
            message_id="inbound-message",
            event_id="event",
        )

        result = await Client.send_markdown(dummy, target, "# hello")

        self.assertEqual({"id": "sent"}, result)
        self.assertEqual(2, len(session.calls))
        self.assertEqual([0.5], delays)
        first_method, first_url, first_kwargs = session.calls[0]
        second_method, second_url, second_kwargs = session.calls[1]
        self.assertEqual((first_method, first_url), (second_method, second_url))
        self.assertEqual(first_kwargs["json"], second_kwargs["json"])
        self.assertEqual("inbound-message", first_kwargs["json"]["msg_id"])
        self.assertEqual(1, first_kwargs["json"]["msg_seq"])
        self.assertEqual({"content": "# hello"}, first_kwargs["json"]["markdown"])
        self.assertEqual(1, limiter.stats()["total_replies"])

    async def test_proactive_group_message_does_not_retry_ambiguous_disconnect(self):
        provider = LegacyTokenProvider()
        session = FakeSession([httpx.RemoteProtocolError("response lost")])
        http = BotHttp(timeout=5)
        http._token = provider
        http._client = ApiClient(provider, session=session)

        with self.assertRaises(TransportError):
            await BotAPI(http).post_group_message("group", content="hello")

        self.assertEqual(1, len(session.calls))

    async def test_passive_group_message_does_not_replay_server_error(self):
        provider = LegacyTokenProvider()
        session = FakeSession(
            [
                FakeResponse(status=500, payload={"message": "uncertain commit"}),
                FakeResponse(payload={"id": "duplicate"}),
            ]
        )
        http = BotHttp(timeout=5)
        http._token = provider
        http._client = ApiClient(provider, session=session)

        with self.assertRaises(ServerError):
            await BotAPI(http).post_group_message(
                "group",
                content="hello",
                msg_id="inbound-message",
            )

        self.assertEqual(1, len(session.calls))


class CompatibilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_bot_http_keeps_route_api_and_maps_legacy_error(self):
        provider = LegacyTokenProvider()
        session = FakeSession([FakeResponse(status=404, payload={"message": "missing"})])
        http = BotHttp(timeout=5)
        http._token = provider
        http._client = ApiClient(provider, session=session)

        with self.assertRaises(NotFoundError) as caught:
            await http.request(Route("GET", "/missing"))

        self.assertEqual(404, caught.exception.status)
        self.assertEqual("missing", caught.exception.message)
        self.assertIsInstance(caught.exception, RuntimeError)
        self.assertEqual("missing", str(caught.exception))

    def test_reply_target_supports_all_python_chat_scopes(self):
        for scope in ("c2c", "group", "channel", "dm"):
            target = ReplyTarget(scope=scope, target_id="target")
            self.assertEqual(scope, target.scope)

    async def test_bot_api_generic_gateway_and_token_access(self):
        class Http:
            async def request(inner_self, route, **kwargs):
                inner_self.route = route
                inner_self.kwargs = kwargs
                return {"ok": True}

            async def get_access_token(inner_self, force_refresh=False):
                inner_self.force_refresh = force_refresh
                return "token"

        from botpy.api import BotAPI

        http = Http()
        api = BotAPI(http)
        result = await api.post("/future/endpoint", {"value": 1})
        token = await api.get_token(force_refresh=True)

        self.assertEqual({"ok": True}, result)
        self.assertEqual("POST", http.route.method)
        self.assertEqual({"value": 1}, http.kwargs["json"])
        self.assertEqual("token", token)
        self.assertTrue(http.force_refresh)


if __name__ == "__main__":
    unittest.main()
