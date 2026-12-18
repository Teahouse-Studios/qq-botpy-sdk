# -*- coding: utf-8 -*-
"""HTTP 传输、异常体系、日志初始化、模块化 BotAPI 与类型定义重构测试。"""

import ast
import asyncio
from collections.abc import Mapping
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import typing
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from botpy.api import BotAPI, Route
from botpy.errors import (
    ApiError,
    AuthenticationError,
    AuthenticationFailedError,
    BadRequestError,
    ForbiddenError,
    HttpErrorDict,
    RateLimitError,
    RecallWindowExpiredError,
    SequenceNumberError,
    ServerError,
    TransportError,
    map_http_error,
)
from botpy.http import BotHttp
from botpy.protocol.auth import TokenManager
from botpy.protocol.http import ApiClient, compute_backoff_delay
from botpy.protocol.ratelimit import RateLimitBudget, RateLimiter, RouteRule
from botpy.protocol.streaming import StreamSession
from botpy.types.channel import ChannelSubType, ChannelType, PrivateType, SpeakPermission
from botpy.types.guild import GuildMembers
from botpy.types.inline import Keyboard
from botpy.types.interaction import InteractionData
from botpy.types.message import FileType, GroupMessageType, KeyboardPayload, MediaFileType, MessageType
from botpy.types.pins_message import PinsMessage
from botpy.types.rich_text import AtInfo, AtType
from botpy.types.schedule import Schedule
from botpy.types.session import Session, ShardConfig
from botpy.types.user import User


class _FakeResponse:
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


class _FakeAsyncClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False

    @property
    def is_closed(self):
        return self.closed

    async def post(self, url, **kwargs):
        self.calls.append(("POST", url, dict(kwargs)))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    async def request(self, method, url, **kwargs):
        self.calls.append((method, url, dict(kwargs)))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    async def aclose(self):
        self.closed = True


class _FakeTokenProvider:
    app_id = "app-id"

    def __init__(self, tokens=None):
        self.tokens = list(tokens or ["access-token"])
        self.current = self.tokens.pop(0)
        self.get_calls = 0
        self.check_token_calls = 0

    async def check_token(self):
        self.check_token_calls += 1

    async def get_access_token(self, force_refresh=False):
        self.get_calls += 1
        if force_refresh and self.tokens:
            self.current = self.tokens.pop(0)
        return self.current

    async def close(self):
        return None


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


class ErrorHierarchyAndBotHttpTests(unittest.IsolatedAsyncioTestCase):
    def test_error_inheritance_and_exports(self):
        self.assertTrue(issubclass(AuthenticationFailedError, AuthenticationError))
        self.assertTrue(issubclass(ForbiddenError, AuthenticationError))
        self.assertTrue(issubclass(SequenceNumberError, RateLimitError))
        self.assertTrue(issubclass(BadRequestError, ApiError))
        self.assertFalse(issubclass(BadRequestError, ServerError))
        self.assertIs(BadRequestError, HttpErrorDict[400])
        self.assertIs(BadRequestError, HttpErrorDict[422])

    def test_map_http_error_converts_plain_api_error_for_400_and_422(self):
        for status in (400, 422):
            with self.subTest(status=status):
                plain = ApiError(
                    "invalid payload",
                    status=status,
                    code=40034005,
                    trace_id="trace-1",
                    method="POST",
                    url="https://api.bot.qq.com/v2/test",
                    response={"err_code": 40034005},
                    retry_after=1.5,
                )
                mapped = map_http_error(plain)
                self.assertIsInstance(mapped, BadRequestError)
                self.assertEqual("invalid payload", mapped.message)
                self.assertEqual(status, mapped.status)
                self.assertEqual(40034005, mapped.code)
                self.assertEqual("trace-1", mapped.trace_id)
                self.assertEqual("POST", mapped.method)
                self.assertEqual("https://api.bot.qq.com/v2/test", mapped.url)
                self.assertEqual({"err_code": 40034005}, mapped.response)
                self.assertEqual(1.5, mapped.retry_after)

    async def test_bot_http_maps_400_422_401_403_409_and_5xx_accurately(self):
        cases = [
            (400, {"err_code": 40034005, "message": "bad param"}, BadRequestError, False),
            (422, {"message": "unprocessable"}, BadRequestError, False),
            (401, {"message": "unauthorized"}, AuthenticationFailedError, True),
            (403, {"message": "forbidden"}, ForbiddenError, True),
            (409, {"message": "conflict"}, ApiError, False),
            (500, {"message": "internal"}, ServerError, False),
            (507, {"message": "storage"}, ServerError, False),
        ]
        for status, payload, expected_cls, is_auth in cases:
            with self.subTest(status=status):
                provider = _FakeTokenProvider(tokens=["tok-1", "tok-2"])
                responses = [_FakeResponse(status=status, payload=payload)]
                if status == 401:
                    # 401 会自动刷新 1 次令牌并重试，需要提供重试后的第 2 次响应。
                    responses.append(_FakeResponse(status=status, payload=payload))
                fake_client = _FakeAsyncClient(responses)
                http = BotHttp(timeout=5, http_client=fake_client)
                http._token = provider
                http._client = ApiClient(provider, http_client=fake_client, max_retries=0)
                with self.assertRaises(expected_cls) as caught:
                    await http.request(Route("POST", "/v2/test"), json={"x": 1})
                self.assertEqual(status, caught.exception.status)
                if is_auth:
                    self.assertIsInstance(caught.exception, AuthenticationError)
                if status < 500:
                    self.assertNotIsInstance(caught.exception, ServerError)
                if status in (400, 422, 409):
                    # 400、422 与未映射 4xx 直接原样抛出，不叠加额外包装。
                    self.assertIsNone(caught.exception.__cause__)

    async def test_bot_http_preserves_40011027_authentication_error_on_http_400(self):
        provider = _FakeTokenProvider(tokens=["stale", "still-stale"])
        fake_client = _FakeAsyncClient(
            [
                _FakeResponse(status=400, payload={"err_code": 40011027, "message": "expired"}),
                _FakeResponse(status=400, payload={"err_code": 40011027, "message": "expired"}),
            ]
        )
        http = BotHttp(timeout=5, http_client=fake_client)
        http._token = provider
        http._client = ApiClient(provider, http_client=fake_client, max_retries=0)

        with self.assertRaises(AuthenticationError) as caught:
            await http.request(Route("GET", "/v2/users/u/info"))
        self.assertEqual(400, caught.exception.status)
        self.assertEqual(40011027, caught.exception.code)
        self.assertNotIsInstance(caught.exception, ServerError)

    async def test_recall_error_preserves_original_error_context_without_redundant_wrapping(self):
        provider = _FakeTokenProvider()
        fake_client = _FakeAsyncClient(
            [
                _FakeResponse(
                    status=400,
                    payload={"err_code": 40064004, "message": "window expired"},
                    headers={"X-Tps-trace-Id": "trace-recall"},
                )
            ]
        )
        http = BotHttp(timeout=5, http_client=fake_client)
        http._token = provider
        http._client = ApiClient(provider, http_client=fake_client, max_retries=0)
        api = BotAPI(http)

        with self.assertRaises(RecallWindowExpiredError) as caught:
            await api.recall_group_message("group-1", "msg-1")

        self.assertEqual(400, caught.exception.status)
        self.assertEqual(40064004, caught.exception.code)
        self.assertEqual("trace-recall", caught.exception.trace_id)
        self.assertIsInstance(caught.exception.original_error, BadRequestError)
        self.assertIs(caught.exception.original_error, caught.exception.__cause__)
        self.assertIsNone(caught.exception.original_error.__cause__)

    async def test_bot_http_check_session_skips_duplicate_auth_and_drops_dead_attributes(self):
        provider = _FakeTokenProvider()
        fake_client = _FakeAsyncClient([_FakeResponse(payload={"ok": True})])
        http = BotHttp(timeout=5, http_client=fake_client)
        http._token = provider

        self.assertFalse(hasattr(http, "_headers"))
        self.assertFalse(hasattr(http, "_session"))
        self.assertFalse(hasattr(http, "_global_over"))

        await http.request(Route("GET", "/users/@me"))

        self.assertEqual(0, provider.check_token_calls)
        self.assertEqual(1, provider.get_calls)
        self.assertFalse(hasattr(http, "_headers"))
        await http.close()


class RetryBoundaryAndStreamingTests(unittest.IsolatedAsyncioTestCase):
    async def test_post_group_and_c2c_do_not_pass_hardcoded_retry_time_or_retry_ambiguous(self):
        http = _RecordingHttp({"id": "m-1"})
        api = BotAPI(http)

        await api.post_group_message("g1", content="hi", msg_id="m-in")
        await api.post_c2c_message("u1", content="hi", msg_id="m-in")
        await api.post_c2c_typing("u1", msg_id="m-in")

        for _, kwargs in http.calls:
            self.assertNotIn("retry_time", kwargs)
            self.assertNotIn("retry_ambiguous", kwargs)

    async def test_direct_post_group_message_does_not_retry_ambiguous_disconnect_even_with_msg_id(self):
        provider = _FakeTokenProvider()
        fake_client = _FakeAsyncClient(
            [
                httpx.RemoteProtocolError("stale keep-alive"),
                _FakeResponse(payload={"id": "duplicate"}),
            ]
        )
        http = BotHttp(timeout=5, http_client=fake_client)
        http._token = provider
        http._client = ApiClient(provider, http_client=fake_client)
        api = BotAPI(http)

        with self.assertRaises(TransportError) as caught:
            await api.post_group_message("g1", content="hi", msg_id="m-in")

        self.assertEqual(1, caught.exception.attempts)
        self.assertEqual(1, len(fake_client.calls))

    async def test_direct_post_group_message_retries_unsent_connect_timeout_and_40011027(self):
        provider = _FakeTokenProvider(tokens=["old-token", "new-token"])
        fake_client = _FakeAsyncClient(
            [
                httpx.ConnectTimeout("connect timeout"),
                _FakeResponse(status=400, payload={"err_code": 40011027, "message": "expired"}),
                _FakeResponse(payload={"id": "sent"}),
            ]
        )
        http = BotHttp(timeout=5, http_client=fake_client)
        http._token = provider
        http._client = ApiClient(provider, http_client=fake_client, retry_base_delay=0.0)
        api = BotAPI(http)

        result = await api.post_group_message("g1", content="hi")

        self.assertEqual({"id": "sent"}, result)
        self.assertEqual(3, len(fake_client.calls))

    def test_stream_session_uses_structured_rate_limit_detection_only(self):
        self.assertTrue(StreamSession._is_rate_limit_error(RateLimitError("limited", status=429)))
        self.assertTrue(StreamSession._is_rate_limit_error(SequenceNumberError("limited", status=429)))
        self.assertTrue(StreamSession._is_rate_limit_error(ApiError("limited", status=429)))
        self.assertTrue(StreamSession._is_rate_limit_error(ApiError("limited", status=400, code=50002)))
        self.assertTrue(StreamSession._is_rate_limit_error(ApiError("limited", response={"err_code": "50002"})))
        self.assertFalse(StreamSession._is_rate_limit_error(RuntimeError("rate limit exceeded")))
        self.assertFalse(StreamSession._is_rate_limit_error(ApiError("触发限流提示", status=400, code=40034018)))

    def test_compute_backoff_delay_helper(self):
        self.assertEqual(2.5, compute_backoff_delay(2.0, 0, jitter=0.5, jitter_random=lambda: 0.5))
        self.assertEqual(4.0, compute_backoff_delay(2.0, 1))
        self.assertEqual(7.0, compute_backoff_delay(2.0, 3, retry_after=7.0))
        with self.assertRaises(ValueError):
            compute_backoff_delay(1.0, -1)


class ConcurrencySlotAndPoolSharingTests(unittest.IsolatedAsyncioTestCase):
    async def test_api_client_acquires_slot_after_rate_limiter_acquire(self):
        events = []

        class OrderRecordingLimiter(RateLimiter):
            async def acquire(self, method, path, **kwargs):
                events.append("acquire")

            async def acquire_slot(self):
                events.append("acquire_slot")

            def release_slot(self):
                events.append("release_slot")

        class EventClient(_FakeAsyncClient):
            async def request(self, method, url, **kwargs):
                events.append("request")
                return await super().request(method, url, **kwargs)

        client = ApiClient(
            _FakeTokenProvider(),
            http_client=EventClient([_FakeResponse(payload={"ok": True})]),
            rate_limiter=OrderRecordingLimiter(),
        )
        await client.get("/users/@me")

        self.assertEqual(["acquire", "acquire_slot", "request", "release_slot"], events)

    async def test_slow_route_waiting_for_tokens_does_not_block_fast_route_slot(self):
        slow_waiting = asyncio.Event()
        release_slow = asyncio.Event()

        class BlockingSlowRouteLimiter(RateLimiter):
            def __init__(self):
                super().__init__(
                    max_concurrency=1,
                    route_rules={
                        "GET /slow": RouteRule((RateLimitBudget(1, 60.0),)),
                        "GET /fast": RouteRule((RateLimitBudget(100, 1.0),)),
                    },
                )

            async def acquire(self, method, path, **kwargs):
                if path == "/slow":
                    slow_waiting.set()
                    await release_slow.wait()

        fake_client = _FakeAsyncClient(
            [_FakeResponse(payload={"route": "fast"}), _FakeResponse(payload={"route": "slow"})]
        )
        client = ApiClient(
            _FakeTokenProvider(),
            http_client=fake_client,
            rate_limiter=BlockingSlowRouteLimiter(),
        )

        slow_task = asyncio.create_task(client.get("/slow"))
        await slow_waiting.wait()

        # max_concurrency=1，但低频路由在等待令牌时未占用槽位，高频路由可立即发出并完成。
        fast_result = await asyncio.wait_for(client.get("/fast"), timeout=1.0)
        self.assertEqual({"route": "fast"}, fast_result)

        release_slow.set()
        slow_result = await slow_task
        self.assertEqual({"route": "slow"}, slow_result)

    async def test_bot_http_shares_single_httpx_client_between_token_manager_and_api_client(self):
        http = BotHttp(timeout=5, app_id="app-id", secret="secret")
        await http.check_session()
        shared = http.http_client
        self.assertIsInstance(shared, httpx.AsyncClient)
        self.assertIs(shared, http._client._session)
        self.assertIs(shared, http._token._manager._session)
        self.assertFalse(http._client._owns_session)
        self.assertFalse(http._token._manager._owns_session)

        await http.close()
        self.assertTrue(shared.is_closed)

    async def test_get_access_token_before_request_shares_http_client_pool(self):
        http = BotHttp(timeout=5, app_id="app-id", secret="secret")
        http._token._manager.set_cached_token("cached-token", 9999999999.0)
        self.assertIsNone(http._token._manager._session)

        token = await http.get_access_token()
        shared = http.http_client
        self.assertEqual("cached-token", token)
        self.assertIsInstance(shared, httpx.AsyncClient)
        self.assertIs(shared, http._token._manager._session)
        self.assertFalse(http._token._manager._owns_session)

        await http.check_session()
        self.assertIs(shared, http._client._session)
        self.assertFalse(http._client._owns_session)

        await http.close()
        self.assertTrue(shared.is_closed)

    async def test_external_shared_http_client_is_not_closed_by_bot_http_or_components(self):
        external = _FakeAsyncClient(
            [
                _FakeResponse(payload={"access_token": "tok-1", "expires_in": "7200"}),
                _FakeResponse(payload={"id": "bot-1"}),
            ]
        )
        http = BotHttp(timeout=5, app_id="app-id", secret="secret", http_client=external)
        result = await http.request(Route("GET", "/users/@me"))

        self.assertEqual({"id": "bot-1"}, result)
        self.assertEqual(2, len(external.calls))
        await http.close()
        self.assertFalse(external.closed)

    async def test_api_client_and_token_manager_cache_default_timeout(self):
        fake_client = _FakeAsyncClient([_FakeResponse(payload={"ok": 1}), _FakeResponse(payload={"ok": 2})])
        api_client = ApiClient(_FakeTokenProvider(), timeout=7.5, http_client=fake_client)

        await api_client.get("/one")
        await api_client.get("/two")

        first_timeout = fake_client.calls[0][2]["timeout"]
        second_timeout = fake_client.calls[1][2]["timeout"]
        self.assertIs(first_timeout, second_timeout)
        self.assertEqual(7.5, first_timeout.read)

        api_client.timeout = 12.0
        self.assertEqual(12.0, api_client._default_timeout.read)

        now = [100.0]
        token_client = _FakeAsyncClient([_FakeResponse(payload={"access_token": "tok", "expires_in": "120"})])
        manager = TokenManager("app", "secret", http_client=token_client, timeout=9.0, clock=lambda: now[0])
        self.assertEqual("tok", await manager.get_access_token())
        self.assertIs(manager._default_timeout, token_client.calls[0][2]["timeout"])
        now[0] += 50.0
        self.assertEqual("tok", await manager.get_access_token())
        self.assertEqual(1, len(token_client.calls))


class LoggingZeroSideEffectTests(unittest.TestCase):
    def test_import_logging_has_no_side_effects_without_pyyaml(self):
        repo_root = str(Path(__file__).resolve().parents[1])
        script = (
            "import logging, os, sys\n"
            "class BlockYaml:\n"
            "    def find_spec(self, fullname, path, target=None):\n"
            "        if fullname == 'yaml' or fullname.startswith('yaml.'):\n"
            "            raise ModuleNotFoundError('No module named yaml')\n"
            "sys.meta_path.insert(0, BlockYaml())\n"
            "sys.argv = ['host-app', '-d', '--debug']\n"
            "root_handlers_before = list(logging.getLogger().handlers)\n"
            "import importlib.util\n"
            f"spec = importlib.util.spec_from_file_location(\n"
            f"    'botpy_logging_isolated', {os.path.join(repo_root, 'botpy', 'logging.py')!r}\n"
            f")\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "assert list(logging.getLogger().handlers) == root_handlers_before\n"
            "assert not hasattr(mod, 'LOG_COLORS_CONFIG')\n"
            "assert mod.DEFAULT_FILE_HANDLER['filename'] == '%(name)s.log'\n"
            "sdk_logger = mod.get_logger()\n"
            "assert sdk_logger.level == logging.NOTSET\n"
            "assert any(isinstance(h, logging.NullHandler) for h in sdk_logger.handlers)\n"
            "assert not os.path.exists('botpy.log')\n"
            "mod.configure_logging()\n"
            "assert not os.path.exists('botpy.log')\n"
            "try:\n"
            "    mod.configure_logging(config='missing.yaml')\n"
            "    raise AssertionError('expected RuntimeError')\n"
            "except RuntimeError as exc:\n"
            "    assert 'PyYAML' in str(exc)\n"
            "print('OK')\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            completed = subprocess.run(
                [sys.executable, "-c", script],
                cwd=tmpdir,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, completed.returncode, completed.stderr)
            self.assertEqual("OK", completed.stdout.strip())
            self.assertFalse((Path(tmpdir) / "botpy.log").exists())

    def test_get_handler_resolves_relative_filename_at_call_time(self):
        from botpy.logging import DEFAULT_FILE_HANDLER, get_handler

        with tempfile.TemporaryDirectory() as tmpdir:
            previous = os.getcwd()
            try:
                os.chdir(tmpdir)
                handler = get_handler(DEFAULT_FILE_HANDLER, "custom")
                try:
                    expected_path = os.path.realpath(os.path.join(tmpdir, "custom.log"))
                    self.assertEqual(expected_path, os.path.realpath(handler.baseFilename))
                finally:
                    handler.close()
            finally:
                os.chdir(previous)


class BotApiModularAndBugfixTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_channel_keeps_zero_values(self):
        http = _RecordingHttp({"id": "ch-1"})
        api = BotAPI(http)

        await api.create_channel(
            "guild-1",
            "general",
            ChannelType.TEXT_CHANNEL,
            ChannelSubType.TALK,
            position=0,
            private_type=PrivateType.PUBLIC,
            speak_permission=SpeakPermission.INVALID,
            parent_id=None,
            unknown_field=123,
        )

        route, kwargs = http.calls[0]
        self.assertEqual("POST", route.method)
        self.assertEqual("/guilds/{guild_id}/channels", route.path)
        self.assertEqual(
            {
                "name": "general",
                "type": 0,
                "subtype": 0,
                "position": 0,
                "private_type": 0,
                "speak_permission": 0,
            },
            kwargs["json"],
        )

    async def test_patch_guild_message_uses_clean_payload_and_non_mutable_default(self):
        http = _RecordingHttp({"id": "msg-1"})
        api = BotAPI(http)

        await api.patch_guild_message("ch-1", "patch-1", markdown={"content": "# updated"})

        route, kwargs = http.calls[0]
        self.assertEqual("PATCH", route.method)
        self.assertEqual("/channels/ch-1/messages/patch-1", route.formatted_path)
        self.assertEqual({"markdown": {"content": "# updated"}}, kwargs["json"])
        self.assertNotIn("channel_id", kwargs["json"])
        self.assertNotIn("patch_msg_id", kwargs["json"])
        self.assertNotIn("keyboard", kwargs["json"])

    async def test_get_schedules_uses_query_params_not_json_body(self):
        http = _RecordingHttp([])
        api = BotAPI(http)

        await api.get_schedules("ch-1")
        route, kwargs = http.calls[0]
        self.assertEqual("GET", route.method)
        self.assertEqual("/channels/{channel_id}/schedules", route.path)
        self.assertNotIn("json", kwargs)
        self.assertNotIn("params", kwargs)

        await api.get_schedules("ch-1", since="1700000000000")
        _, kwargs = http.calls[1]
        self.assertNotIn("json", kwargs)
        self.assertEqual({"since": "1700000000000"}, kwargs["params"])

    async def test_post_message_and_post_dms_offload_file_image_read_to_thread(self):
        http = _RecordingHttp({"id": "m-1"})
        api = BotAPI(http)

        with tempfile.TemporaryDirectory() as tmpdir:
            img_path = Path(tmpdir) / "sample.png"
            img_path.write_bytes(b"\x89PNG-data")

            with patch("botpy._api.base.asyncio.to_thread", new_callable=AsyncMock) as mocked_to_thread:
                mocked_to_thread.side_effect = lambda fn, *args, **kwargs: fn(*args, **kwargs)

                await api.post_message("ch-1", content="hello", file_image=str(img_path))
                buf = io.BufferedReader(io.BytesIO(b"stream-bytes"))
                await api.post_dms("dm-1", content="dm", file_image=buf)

                self.assertEqual(2, mocked_to_thread.await_count)

        self.assertEqual(b"\x89PNG-data", http.calls[0][1]["json"]["file_image"])
        self.assertEqual(b"stream-bytes", http.calls[1][1]["json"]["file_image"])

    def test_configuration_module_does_not_import_botpy_api_privates(self):
        repo_root = Path(__file__).resolve().parents[1]
        tree = ast.parse((repo_root / "botpy" / "configuration.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "api":
                imported = [alias.name for alias in node.names]
                for name in imported:
                    self.assertFalse(name.startswith("_"), f"configuration.py 不得导入 api 私有符号 {name}")


class TypesAuditTests(unittest.TestCase):
    def test_session_dataclass_mapping_compatibility_and_no_robot_dependency(self):
        repo_root = Path(__file__).resolve().parents[1]
        session_tree = ast.parse((repo_root / "botpy" / "types" / "session.py").read_text(encoding="utf-8"))
        for node in ast.walk(session_tree):
            if isinstance(node, ast.ImportFrom) and node.module and "robot" in node.module:
                self.fail("botpy/types/session.py 不得依赖 botpy.robot")

        session = Session(
            session_id="sid-1",
            last_seq=12,
            intent=1,
            url="wss://gateway.example.invalid",
            shards={"shard_id": 2, "shard_count": 4},
        )
        self.assertIsInstance(session, Mapping)
        self.assertIsInstance(session.shards, ShardConfig)
        self.assertEqual(2, session.shards.shard_id)
        self.assertEqual(4, session["shards"]["shard_count"])
        self.assertEqual("wss://gateway.example.invalid", session["url"])

        session["session_id"] = ""
        session["last_seq"] = None
        session["shards"]["shard_id"] = 3
        self.assertEqual("", session.session_id)
        self.assertIsNone(session.last_seq)
        self.assertEqual(3, session.shards.shard_id)

        loaded = Session.from_mapping({"url": "wss://x", "shards": {"shard_id": 1, "shard_count": 2}, "extra": 9})
        self.assertEqual("wss://x", loaded.url)
        self.assertEqual(1, loaded.shards.shard_id)
        self.assertEqual(9, loaded["extra"])

    def test_unified_enums_and_typeddict_fixes(self):
        self.assertIs(FileType, MediaFileType)
        self.assertIs(GroupMessageType, MessageType)
        self.assertIs(KeyboardPayload, Keyboard)
        self.assertIs(FileType.image, MediaFileType.IMAGE)
        self.assertIs(FileType.audio, MediaFileType.VOICE)
        self.assertIs(GroupMessageType.text, MessageType.TEXT)
        self.assertEqual(6, int(MessageType.INPUT_NOTIFY))
        self.assertEqual(8, int(MessageType.CARD))

        self.assertTrue(typing.is_typeddict(PinsMessage))
        self.assertTrue(typing.is_typeddict(Schedule))
        self.assertTrue(typing.is_typeddict(InteractionData))
        self.assertEqual(AtType, AtInfo.__annotations__["type"])
        self.assertEqual(User, GuildMembers.__annotations__["user"])


if __name__ == "__main__":
    unittest.main()
