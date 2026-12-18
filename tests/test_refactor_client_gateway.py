# -*- coding: utf-8 -*-
"""客户端、Gateway、统一事件模型、统一传输与按需导入架构重构回归测试。"""

import ast
import asyncio
import base64
import json
import logging
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

try:
    import tomllib  # type: ignore[import-not-found]
except ImportError:
    tomllib = None

import botpy
import botpy.client
from botpy.channel import Channel
from botpy.client import (
    Client,
    LoggingConfig,
    MediaConfig,
    PolicyConfig,
    SessionConfig,
    TransportConfig,
)
from botpy.connection import ConnectionSession, ConnectionState
from botpy.flags import Intents, Permission
from botpy.forum import OpenThread, Thread
from botpy.gateway import BotWebSocket
from botpy.interaction import Interaction
from botpy.message import C2CMessage, DirectMessage, GroupMessage, Message
from botpy.protocol import (
    EventTransport,
    GatewayTransport,
    MAX_ARK_EXTRACTION_DEPTH,
    MediaFileType,
    MessageType,
    RawEvent,
    ReplyLimiter,
    ReplyTarget,
    UploadCache,
    extract_ark_type,
    normalize_inbound_message,
    parse_gateway_event,
)
import botpy.protocol.message as protocol_message
import botpy.types.message as types_message
from botpy.types.session import Session, ShardConfig


REPO_ROOT = Path(__file__).resolve().parent.parent


class _DummyToken:
    def __init__(self, app_id: str = "app-id", access_token: str = "token"):
        self.app_id = app_id
        self.access_token = access_token

    async def get_access_token(self, force_refresh: bool = False) -> str:
        return self.access_token

    def get_string(self, access_token=None) -> str:
        return f"QQBot {access_token or self.access_token}"


class _RecordingApi:
    def __init__(self):
        self.calls = []

    async def post_c2c_message(self, openid, **kwargs):
        self.calls.append(("c2c_message", openid, dict(kwargs)))
        return {"id": "c2c-msg", "ext_info": {"ref_idx": "ref-c2c"}}

    async def post_group_message(self, group_openid, **kwargs):
        self.calls.append(("group_message", group_openid, dict(kwargs)))
        return {"id": "group-msg", "ext_info": {"ref_idx": "ref-group"}}

    async def post_message(self, channel_id, **kwargs):
        self.calls.append(("channel_message", channel_id, dict(kwargs)))
        return {"id": "channel-msg", "ext_info": {"ref_idx": "ref-channel"}}

    async def post_dms(self, guild_id, **kwargs):
        self.calls.append(("dm_message", guild_id, dict(kwargs)))
        return {"id": "dm-msg", "ext_info": {"ref_idx": "ref-dm"}}

    async def post_c2c_file(self, openid, **kwargs):
        self.calls.append(("c2c_file", openid, dict(kwargs)))
        return {"file_uuid": "uuid", "file_info": "c2c-info", "ttl": 60}

    async def post_group_file(self, group_openid, **kwargs):
        self.calls.append(("group_file", group_openid, dict(kwargs)))
        return {"file_uuid": "uuid", "file_info": "group-info", "ttl": 60}

    async def post_upload_prepare(self, scope, target_id, **kwargs):
        self.calls.append(("upload_prepare", scope, target_id, dict(kwargs)))
        return {
            "upload_id": "up-1",
            "block_size": 1024,
            "concurrency": 1,
            "parts": [{"index": 1, "presigned_url": "https://cos.example/part-1"}],
        }

    async def put_upload_part(self, url, data, **kwargs):
        self.calls.append(("upload_put", url, len(data)))
        return {}

    async def post_upload_part_finish(self, scope, target_id, **kwargs):
        self.calls.append(("upload_finish", scope, target_id, dict(kwargs)))
        return {}

    async def post_upload_complete(self, scope, target_id, **kwargs):
        self.calls.append(("upload_complete", scope, target_id, dict(kwargs)))
        return {"file_uuid": "uuid", "file_info": "chunked-info", "ttl": 60, "raw_url": "https://cdn.example/raw"}


class GatewayHotPathAndTaskTrackingTests(unittest.IsolatedAsyncioTestCase):
    async def test_on_message_parses_json_once_and_guards_debug_summary(self):
        pool = ConnectionSession(
            max_async=1,
            connect=AsyncMock(),
            dispatch=None,
            loop=asyncio.get_running_loop(),
        )
        session = Session(
            session_id="sid",
            intent=1,
            token=_DummyToken(),
            url="wss://gateway.example.invalid",
            shards=ShardConfig(shard_id=0, shard_count=1),
        )
        ws_client = BotWebSocket(session, pool)
        events = []

        async def handle_event(event: RawEvent) -> None:
            events.append(event)

        ws_client._event_handler = handle_event
        raw_frame = json.dumps(
            {
                "op": 0,
                "s": 7,
                "t": "C2C_MESSAGE_CREATE",
                "d": {"id": "msg-1", "content": "hi", "author": {"user_openid": "user-1"}},
            }
        )

        logger = logging.getLogger("botpy")
        original_level = logger.level
        logger.setLevel(logging.INFO)
        try:
            real_loads = json.loads
            with patch("botpy.protocol.transport.gateway.json.loads", wraps=real_loads) as loads_spy, patch(
                "botpy.protocol.transport.gateway._summarize_gateway_message"
            ) as summarize_spy:
                await ws_client.on_message(object(), raw_frame)
                await ws_client.send_msg(json.dumps({"op": 2, "d": {"token": "secret"}}))

            self.assertEqual(1, loads_spy.call_count)
            summarize_spy.assert_not_called()
            self.assertEqual(1, len(events))
            self.assertEqual(7, session.last_seq)
            self.assertEqual(0, pool.resolve_shard_id("c2c", "user-1"))
        finally:
            logger.setLevel(original_level)

    async def test_client_tracks_event_tasks_and_cancels_them_on_close(self):
        started = asyncio.Event()
        cancelled = asyncio.Event()

        class HangingClient(Client):
            async def on_raw_event(self, event: RawEvent) -> None:
                started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise

        client = HangingClient(Intents.none(), bot_log=None)
        event = parse_gateway_event({"op": 0, "t": "CUSTOM_EVENT", "d": {}})
        await client._dispatch_transport_event(event)
        await started.wait()

        self.assertEqual(1, len(client._event_tasks))
        await client.close()

        self.assertTrue(cancelled.is_set())
        self.assertEqual(0, len(client._event_tasks))

    async def test_client_skips_unoverridden_callbacks_when_no_middlewares(self):
        client = Client(Intents.none(), bot_log=None)
        scheduled = []
        client._schedule_event = lambda coro, name, *args, **kwargs: scheduled.append(name)

        event = parse_gateway_event(
            {
                "op": 0,
                "t": "C2C_MESSAGE_CREATE",
                "d": {"id": "msg-1", "content": "hello", "author": {"user_openid": "user-1"}},
            }
        )
        await client._dispatch_transport_event(event)

        self.assertEqual([], scheduled)
        await client.close()


class UnifiedEventAndReplyTests(unittest.IsolatedAsyncioTestCase):
    def test_enums_are_canonical_single_source_of_truth(self):
        self.assertIs(protocol_message.MediaFileType, types_message.MediaFileType)
        self.assertIs(protocol_message.MessageType, types_message.MessageType)
        self.assertIs(types_message.FileType, types_message.MediaFileType)
        self.assertIs(types_message.GroupMessageType, types_message.MessageType)
        self.assertEqual(6, int(MessageType.INPUT_NOTIFY))
        self.assertEqual(8, int(MessageType.CARD))

    def test_extract_ark_type_enforces_recursion_depth_limit_and_base_message_reuses_it(self):
        node = {"ark_data": {"ark_type": "deep_card"}}
        for _ in range(MAX_ARK_EXTRACTION_DEPTH + 4):
            node = {"msg_elements": [node]}

        self.assertIsNone(extract_ark_type(node))
        msg = GroupMessage(None, "evt-1", node)
        self.assertIsNone(msg.ark_type)

        shallow = {"msg_elements": [{"msg_elements": [{"ark_data": {"ark_type": "picture"}}]}]}
        self.assertEqual("picture", extract_ark_type(shallow))
        self.assertEqual("picture", C2CMessage(None, "evt-2", shallow).ark_type)

    async def test_legacy_message_reply_delegates_to_client_pipeline_when_bound(self):
        api = _RecordingApi()
        sent_hooks = []

        class LegacyReplyClient(Client):
            def __init__(self):
                super().__init__(
                    Intents.none(),
                    bot_log=None,
                    reply_limiter=ReplyLimiter(limit=1, group_limit=1),
                    on_message_sent=lambda ref_idx, meta: sent_hooks.append((ref_idx, meta)),
                )
                self.api = api
                self.received = []

            async def on_group_at_message_create(self, message: GroupMessage) -> None:
                self.received.append(message)

            async def on_c2c_message_create(self, message: C2CMessage) -> None:
                self.received.append(message)

        client = LegacyReplyClient()
        try:
            group_event = parse_gateway_event(
                {
                    "op": 0,
                    "t": "GROUP_AT_MESSAGE_CREATE",
                    "id": "evt-group",
                    "d": {
                        "id": "grp-msg-1",
                        "content": "ping",
                        "group_openid": "group-1",
                        "author": {"member_openid": "member-1"},
                    },
                }
            )
            await client._dispatch_transport_event(group_event)
            await asyncio.sleep(0)

            self.assertEqual(1, len(client.received))
            legacy_group_msg = client.received[0]
            self.assertIsInstance(legacy_group_msg, GroupMessage)

            await legacy_group_msg.reply(content="first")
            await legacy_group_msg.reply(content="second")

            # 第 1 次为被动回复带 msg_id 与 msg_seq，第 2 次超过 ReplyLimiter 上限自动转为主动消息。
            self.assertEqual("grp-msg-1", api.calls[0][2]["msg_id"])
            self.assertEqual(1, api.calls[0][2]["msg_seq"])
            self.assertNotIn("msg_id", api.calls[1][2])
            self.assertEqual(2, len(sent_hooks))
            self.assertEqual("ref-group", sent_hooks[0][0])

            # 脱离 Client 单独构造的旧模型仍回退直调 self._api，保持单元测试兼容。
            standalone = C2CMessage(api, "evt-standalone", {"id": "in-1", "author": {"user_openid": "u-1"}})
            await standalone.reply(content="direct")
            self.assertEqual("c2c_message", api.calls[-1][0])
            self.assertEqual("in-1", api.calls[-1][2]["msg_id"])
        finally:
            await client.close()

    async def test_channel_and_dm_legacy_views_delegate_reply_and_reuse_inbound(self):
        api = _RecordingApi()
        client = Client(Intents.none(), bot_log=None)
        client.api = api
        try:
            ch_inbound = normalize_inbound_message(
                parse_gateway_event(
                    {
                        "op": 0,
                        "t": "AT_MESSAGE_CREATE",
                        "id": "evt-ch",
                        "d": {"id": "m-ch", "channel_id": "ch-1", "content": "hi", "author": {"id": "u-1"}},
                    }
                )
            )
            dm_inbound = normalize_inbound_message(
                parse_gateway_event(
                    {
                        "op": 0,
                        "t": "DIRECT_MESSAGE_CREATE",
                        "id": "evt-dm",
                        "d": {"id": "m-dm", "guild_id": "dm-1", "content": "hi", "author": {"id": "u-1"}},
                    }
                )
            )
            ch_msg = Message.from_inbound(api, ch_inbound, sender=client)
            dm_msg = DirectMessage.from_inbound(api, dm_inbound, sender=client)

            await ch_msg.reply(content="reply-ch", image="https://example.invalid/a.png")
            await dm_msg.reply(content="reply-dm")

            self.assertEqual("channel_message", api.calls[0][0])
            self.assertEqual("https://example.invalid/a.png", api.calls[0][2]["image"])
            self.assertEqual("dm_message", api.calls[1][0])
            self.assertEqual("m-dm", api.calls[1][2]["msg_id"])
        finally:
            await client.close()


class LegacyModelAndNamespaceCleanupTests(unittest.TestCase):
    def test_client_and_top_level_namespaces_do_not_leak_internal_symbols(self):
        self.assertIn("Client", botpy.client.__all__)
        self.assertIn("TransportConfig", botpy.client.__all__)
        self.assertFalse(hasattr(botpy.client, "_LoopSentinel"))
        self.assertFalse(hasattr(botpy.client, "_loop"))

        leaked = ("asyncio", "base64", "inspect", "math", "re", "traceback", "OrderedDict", "Path", "WeakSet")
        for symbol in leaked:
            with self.subTest(symbol=symbol):
                self.assertNotIn(symbol, botpy.__all__)
                self.assertFalse(hasattr(botpy, symbol))

        # 公开符号仍保持可导出。
        for public_name in ("Client", "BotAPI", "Intents", "Permission", "TransportConfig", "MediaConfig"):
            with self.subTest(public_name=public_name):
                self.assertIn(public_name, botpy.__all__)
                self.assertIsNotNone(getattr(botpy, public_name))

    def test_legacy_model_slot_and_null_bugs_are_fixed(self):
        channel = Channel(None, "evt-1", {"id": "ch-1", "guild_id": "g-1", "name": "general"})
        self.assertEqual("g-1", channel.guild_id)
        self.assertIn("g-1", repr(channel))

        open_thread = OpenThread(None, {"guild_id": "g-1", "channel_id": "ch-1", "author_id": "u-1"}, event_id="evt-2")
        self.assertEqual("evt-2", open_thread.event_id)
        self.assertIsNone(open_thread.thread_info)
        self.assertIn("evt-2", repr(open_thread))

        thread = Thread(None, "evt-3", {"guild_id": "g-1", "thread_info": {}})
        self.assertEqual([], thread.thread_info.title.paragraphs)
        self.assertEqual([], thread.thread_info.content.paragraphs)

        interaction = Interaction(None, "evt-4", {"id": "i-1", "data": {"type": 11}})
        self.assertIsNone(interaction.data.resolved.button_id)
        self.assertIn("i-1", repr(interaction))

        dispatched = []
        state = ConnectionState(lambda name, payload: dispatched.append((name, payload)), None)
        with patch("botpy.connection.OpenThread") as open_thread_cls:
            for parser_name in (
                "open_forum_post_create",
                "open_forum_post_delete",
                "open_forum_reply_create",
                "open_forum_reply_delete",
            ):
                state.parsers[parser_name]({"id": "e", "d": {"post_id": "p-1"}})
            open_thread_cls.assert_not_called()
        self.assertEqual(4, len(dispatched))

        perms = Permission(view_permission=True, speak_permission=True)
        self.assertTrue(perms.view_permission)
        self.assertTrue(perms.speak_permission)
        self.assertFalse(perms.manager_permission)


class ClientConfigPolymorphismAndMediaTests(unittest.IsolatedAsyncioTestCase):
    def test_client_construction_does_not_create_or_mutate_event_loop(self):
        with patch("botpy.client.asyncio.new_event_loop") as new_loop, patch(
            "botpy.client.asyncio.set_event_loop"
        ) as set_loop:
            client = Client(
                Intents.none(),
                transport_config=TransportConfig(timeout=12, gateway_send_timeout=15.0, gateway_ready_policy="any"),
                media_config=MediaConfig(upload_cache=UploadCache()),
                policy_config=PolicyConfig(markdown_support=True),
                session_config=SessionConfig(session_interval=2.0),
                logging_config=LoggingConfig(bot_log=None),
            )

        new_loop.assert_not_called()
        set_loop.assert_not_called()
        self.assertIsNone(client._loop)
        self.assertFalse(client._owns_loop)
        self.assertEqual(12, client.http.timeout)
        self.assertEqual(15.0, client._gateway_send_timeout)
        self.assertEqual("any", client._gateway_ready_policy)
        self.assertTrue(client._markdown_support)
        self.assertEqual(2.0, client._session_interval)
        self.assertIsNone(client.app_id)
        with self.assertRaises(AttributeError):
            client.app_id = "mutated"  # type: ignore[misc]

    async def test_client_app_id_and_send_polymorphism(self):
        seen = []

        class CustomClient(Client):
            async def send(self, target: ReplyTarget, **kwargs):
                seen.append((target.target_id, kwargs))
                return {"id": "custom"}

        client = CustomClient(Intents.none(), bot_log=None)
        try:
            client._appid = "10203040"
            self.assertEqual("10203040", client.app_id)

            await client.send_text(ReplyTarget(scope="c2c", target_id="u-1"), "hello")
            await client.send_markdown(ReplyTarget(scope="group", target_id="g-1"), "# md")

            self.assertEqual(["u-1", "g-1"], [item[0] for item in seen])
        finally:
            await client.close()

    async def test_create_gateway_session_returns_typed_session_dataclass(self):
        client = Client(Intents.none(), bot_log=None)
        try:
            client._ws_ap = {"url": "wss://gateway.example.invalid"}
            session = await client._create_gateway_session(_DummyToken(), 1, 4)

            self.assertIsInstance(session, Session)
            self.assertIsInstance(session.shards, ShardConfig)
            self.assertEqual(1, session.shards.shard_id)
            self.assertEqual(4, session.shards.shard_count)
            self.assertEqual("wss://gateway.example.invalid", session["url"])
        finally:
            await client.close()

    async def test_media_service_eliminates_duplicate_md5_on_chunked_path_and_offloads_inline(self):
        api = _RecordingApi()
        client = Client(Intents.none(), bot_log=None)
        client.api = api
        target = ReplyTarget(scope="c2c", target_id="user-1")
        try:
            # 分片路径（force_chunked=True）不在 MediaService 层提前计算全量 MD5。
            with patch("botpy._client.media_service.compute_file_hash") as service_hash:
                result = await client.upload_media(
                    target,
                    MediaFileType.IMAGE,
                    data=b"payload-bytes",
                    force_chunked=True,
                )
            service_hash.assert_not_called()
            self.assertEqual("chunked-info", result["file_info"])

            # base64 分片路径同样不重复计算全量 MD5。
            encoded = base64.b64encode(b"payload-b64").decode("ascii")
            with patch("botpy._client.media_service.compute_file_hash") as service_hash_b64:
                await client.upload_media(
                    target,
                    MediaFileType.IMAGE,
                    file_data=encoded,
                    force_chunked=True,
                )
            service_hash_b64.assert_not_called()

            # 本机文件内联上传将路径检查、文件读取、哈希计算与 Base64 编码卸载至工作线程。
            with tempfile.TemporaryDirectory() as directory:
                file_path = Path(directory) / "sample.bin"
                file_path.write_bytes(b"small-content")
                with patch("botpy._client.media_service.asyncio.to_thread", wraps=asyncio.to_thread) as to_thread_spy:
                    inline_result = await client.upload_media(target, MediaFileType.FILE, local_path=file_path)

                self.assertEqual("c2c-info", inline_result["file_info"])
                self.assertGreaterEqual(to_thread_spy.await_count, 3)
        finally:
            await client.close()


class GatewayTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_gateway_transport_implements_event_transport_and_lifecycle(self):
        dispatched = []
        closed_sockets = []

        class FakeSocket:
            def __init__(self, session, connection):
                self.session = session
                self.connection = connection
                self.connection.claim_gateway(self.session, self)

            async def start(self, handler):
                self.connection.mark_ready(self.session, owner=self)
                await handler(parse_gateway_event({"op": 0, "t": "READY", "d": {"session_id": "s"}}))

            async def on_error(self, exc):
                return None

            async def close(self):
                closed_sockets.append(self.session.shards.shard_id)

        async def get_ws_url():
            return {
                "url": "wss://gateway.example.invalid",
                "shards": 2,
                "session_start_limit": {"max_concurrency": 2, "remaining": 100},
            }

        transport = GatewayTransport(
            _DummyToken(),
            intents=Intents.default().value,
            ws_url_provider=get_ws_url,
            session_interval=0,
            websocket_factory=FakeSocket,
        )
        self.assertIsInstance(transport, EventTransport)

        async def handler(event: RawEvent) -> None:
            dispatched.append(event.event_type)

        await transport.start(handler)
        self.assertEqual(["READY", "READY"], dispatched)
        self.assertTrue(transport.is_ready)

        await transport.close()
        self.assertFalse(transport.is_ready)

    async def test_client_start_shares_http_client_pool_between_bot_http_and_token(self):
        captured_tokens = []

        class RecordingTransport:
            async def start(self, handler):
                return None

            async def close(self):
                return None

        client = Client(Intents.none(), bot_log=None, transport=RecordingTransport())
        try:
            async def fake_login(token):
                captured_tokens.append(token)
                return {"id": "10086", "username": "bot"}

            with patch.object(client.http, "login", side_effect=fake_login):
                await client.start("10086", "secret")

            self.assertEqual("10086", client.app_id)
            self.assertEqual(1, len(captured_tokens))
            self.assertIsNotNone(client.http.http_client)
            self.assertIs(client.http.http_client, captured_tokens[0]._manager._session)
        finally:
            await client.close()


class PackagingAndLazyImportTests(unittest.TestCase):
    def test_pyproject_splits_optional_dependencies_and_keeps_dev_complete(self):
        raw_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        if tomllib is not None:
            data = tomllib.loads(raw_text)
            core_joined = " ".join(data["project"]["dependencies"])
            extras = data["project"]["optional-dependencies"]
            dev_joined = " ".join(data["dependency-groups"]["dev"])
        else:
            sections = {}
            current = None
            for line in raw_text.splitlines():
                stripped = line.strip()
                if stripped.startswith("[") and stripped.endswith("]"):
                    current = stripped[1:-1]
                    sections[current] = []
                elif current is not None:
                    sections[current].append(line)
            project_body = "\n".join(sections.get("project", []))
            deps_match = re.search(r"dependencies\s*=\s*\[(.*?)\]", project_body, re.DOTALL)
            core_joined = deps_match.group(1) if deps_match else ""
            extras_body = "\n".join(sections.get("project.optional-dependencies", []))
            extras = {name: True for name in re.findall(r"^([a-zA-Z0-9_-]+)\s*=", extras_body, re.MULTILINE)}
            dev_joined = "\n".join(sections.get("dependency-groups", []))

        self.assertIn("httpx", core_joined)
        self.assertIn("httpx-ws", core_joined)
        for optional_pkg in ("APScheduler", "PyYAML", "cryptography"):
            self.assertNotIn(optional_pkg, core_joined)
            self.assertIn(optional_pkg, dev_joined)

        self.assertIn("yaml", extras)
        self.assertIn("scheduler", extras)
        self.assertIn("webhook", extras)
        self.assertIn("all", extras)

    def test_pure_protocol_modules_import_without_optional_dependencies(self):
        script = """
import logging
import sys
import importlib.abc

BLOCKED = {"yaml", "cryptography", "apscheduler", "httpx_ws"}

class Blocker(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        root = fullname.split(".", 1)[0]
        if root in BLOCKED:
            raise ModuleNotFoundError(f"blocked optional dependency: {fullname}")
        return None

sys.meta_path.insert(0, Blocker())

import botpy

botpy_logger = logging.getLogger("botpy")
null_handlers = [h for h in botpy_logger.handlers if isinstance(h, logging.NullHandler)]
assert len(null_handlers) == 1
assert "botpy.logging" not in sys.modules
assert len(logging.getLogger().handlers) == 0
assert not hasattr(botpy, "_attach_default_null_handler")

from botpy import Intents, Permission, MemoryKVStore
from botpy.protocol import RateLimiter, ReplyTarget, InboundMessage, parse_target, normalize_target
from botpy.protocol.ratelimit import match_route, DEFAULT_ROUTE_RULES
from botpy.protocol.target import ParsedTarget
from botpy.protocol.transport import EventTransport

assert Intents.none().value == 0
assert Permission().value == 0
assert isinstance(RateLimiter(), RateLimiter)
assert parse_target("qqbot:group:123") == ParsedTarget("group", "123")
assert normalize_target("group:123") == "qqbot:group:123"
assert match_route("GET", "/users/@me", DEFAULT_ROUTE_RULES) is not None
assert EventTransport is not None
assert "yaml" not in sys.modules
assert "cryptography" not in sys.modules
assert "apscheduler" not in sys.modules
assert "httpx_ws" not in sys.modules

import botpy.logging as _botpy_logging
null_handlers_after = [h for h in logging.getLogger("botpy").handlers if isinstance(h, logging.NullHandler)]
assert len(null_handlers_after) == 1
assert _botpy_logging.DEFAULT_LOGGER_NAME == "botpy"
"""
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, msg=f"stdout={completed.stdout}\nstderr={completed.stderr}")

    def test_target_and_client_have_no_inline_static_regex_calls(self):
        for rel_path in ("botpy/protocol/target.py", "botpy/client.py"):
            tree = ast.parse((REPO_ROOT / rel_path).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for child in ast.walk(node):
                        if (
                            isinstance(child, ast.Call)
                            and isinstance(child.func, ast.Attribute)
                            and isinstance(child.func.value, ast.Name)
                            and child.func.value.id == "re"
                            and child.func.attr in {"compile", "match", "search", "fullmatch", "sub", "findall"}
                        ):
                            self.fail(f"{rel_path} 中函数 {node.name} 存在内联正则调用 re.{child.func.attr}")


if __name__ == "__main__":
    unittest.main()
