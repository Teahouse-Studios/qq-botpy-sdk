import asyncio
import ast
from collections import OrderedDict
import importlib
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import warnings

from botpy._internal import (
    AsyncJsonPersister,
    atomic_write_json,
    extract_error_code,
    extract_exception_error_code,
    is_passive_reply_payload,
    maybe_await,
    sanitize_filename,
)
from botpy.ext.command_util import Commands
from botpy.middleware import (
    ClientProtocol,
    HistoryEntry,
    MemoryHistoryStore,
    MiddlewareContext,
    RateLimitTier,
    SlashCommand,
    concurrency_guard,
    content_sanitizer,
    create_middleware_context,
    mention_gate,
    rate_limiter,
    run_middleware_chain,
    slash_command,
    typing_indicator,
)
from botpy.middleware.builtin import _bot_mention_regex
from botpy.middleware.policy import _mention_search_regex
from botpy.protocol.audio import ffmpeg_to_pcm
from botpy.protocol.image import (
    ImageSize,
    extract_qqbot_image_size,
    format_qqbot_markdown_image,
    has_qqbot_image_size,
)
from botpy.protocol.media import ChunkedMediaUploader
from botpy.protocol.media_image import MediaImageRegistry, format_media_image_markdown
from botpy.protocol.message import MediaFileType
from botpy.protocol.models import InboundMessage, ReplyTarget, SessionState
from botpy.protocol.ratelimit import (
    DEFAULT_ROUTE_RULES,
    RateLimiter,
    RequestPriority,
    _PriorityGate,
    normalise_template,
)
from botpy.protocol.reply import ReplyLimiter
from botpy.protocol.session import JsonFileSessionStore
from botpy.protocol.transport.webhook import AsyncioWebhookServer, WebhookRequest, WebhookTransport
from botpy.protocol.transport.webhook_verify import derive_ed25519_keypair, ed25519_sign
from botpy.protocol.upload_cache import UploadCache
from botpy.storage import JsonFileKVStore, KVHistoryStore, MemoryKVStore
from botpy.types.inline import normalize_keyboard

REPO_ROOT = Path(__file__).resolve().parent.parent
BOTPY_ROOT = REPO_ROOT / "botpy"


def _collect_runtime_imports(py_file: Path) -> list[tuple[str, str]]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    rel = py_file.relative_to(REPO_ROOT).with_suffix("")
    pkg_parts = list(rel.parts[:-1])
    found: list[tuple[str, str]] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.If):
            test = node.test
            if (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
                isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
            ):
                for stmt in node.orelse:
                    visit(stmt)
                return
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((alias.name, ""))
        elif isinstance(node, ast.ImportFrom):
            base = pkg_parts[: len(pkg_parts) - node.level + 1] if node.level else []
            mod = ".".join(base + ([node.module] if node.module else []))
            for alias in node.names:
                found.append((mod, alias.name))
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return found


def _make_message(
    *,
    message_id: str = "m1",
    content: str = "hello",
    scope: str = "c2c",
    target_id: str = "t1",
    author_id: str = "u1",
    event_type: str = "C2C_MESSAGE_CREATE",
) -> InboundMessage:
    return InboundMessage(
        id=message_id,
        content=content,
        reply_target=ReplyTarget(scope=scope, target_id=target_id, message_id=message_id),
        event_type=event_type,
        author_id=author_id,
        author_is_bot=False,
    )


class _DummyLogger:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.debugs: list[str] = []

    def error(self, message: str, *args) -> None:
        self.errors.append(message % args if args else message)

    def debug(self, message: str, *args) -> None:
        self.debugs.append(message % args if args else message)


class ImportBoundaryAuditTests(unittest.TestCase):
    """基于 AST 校验各子包单向依赖边界（A4）。"""

    def test_internal_package_uses_stdlib_only(self):
        stdlib_names = getattr(sys, "stdlib_module_names", None)
        for py_file in sorted((BOTPY_ROOT / "_internal").rglob("*.py")):
            for mod, name in _collect_runtime_imports(py_file):
                target = f"{mod}.{name}" if name else mod
                if target.startswith("botpy."):
                    self.assertTrue(
                        target.startswith("botpy._internal"),
                        f"{py_file} 不应依赖上层模块 {target}",
                    )
                elif stdlib_names is not None:
                    top_level = mod.split(".", 1)[0]
                    self.assertIn(top_level, stdlib_names, f"{py_file} 不应导入第三方库 {top_level}")

    def test_types_has_no_runtime_dependency_on_robot_api_or_client(self):
        forbidden = ("botpy.robot", "botpy.api", "botpy._api", "botpy.client")
        for py_file in sorted((BOTPY_ROOT / "types").rglob("*.py")):
            for mod, name in _collect_runtime_imports(py_file):
                target = f"{mod}.{name}" if name else mod
                for prefix in forbidden:
                    self.assertFalse(
                        target == prefix or target.startswith(prefix + "."),
                        f"{py_file} 违反分层约束，导入了 {target}",
                    )

    def test_protocol_has_no_runtime_dependency_on_botpy_logging_api_or_client(self):
        forbidden = ("botpy.logging", "botpy.api", "botpy._api", "botpy.client")
        for py_file in sorted((BOTPY_ROOT / "protocol").rglob("*.py")):
            for mod, name in _collect_runtime_imports(py_file):
                target = f"{mod}.{name}" if name else mod
                for prefix in forbidden:
                    self.assertFalse(
                        target == prefix or target.startswith(prefix + "."),
                        f"{py_file} 违反分层约束，导入了 {target}",
                    )

    def test_storage_has_no_dependency_on_middleware(self):
        for py_file in sorted((BOTPY_ROOT / "storage").rglob("*.py")):
            for mod, name in _collect_runtime_imports(py_file):
                target = f"{mod}.{name}" if name else mod
                self.assertFalse(
                    target == "botpy.middleware" or target.startswith("botpy.middleware."),
                    f"{py_file} 违反分层约束，导入了 {target}",
                )

    def test_configuration_does_not_import_private_api_helpers(self):
        config_file = BOTPY_ROOT / "configuration.py"
        for mod, name in _collect_runtime_imports(config_file):
            if mod == "botpy.api" or mod.startswith("botpy._api"):
                self.assertFalse(
                    name.startswith("_"),
                    f"{config_file} 不应导入 {mod} 的私有符号 {name}",
                )


class RouteRuleCoverageAuditTests(unittest.IsolatedAsyncioTestCase):
    """校验 BotAPI 全部静态路由覆盖率与频率限制优化（C5、P3）。"""

    def test_all_bot_api_static_routes_are_covered_in_default_route_rules(self):
        api_files = [BOTPY_ROOT / "api.py"]
        api_pkg = BOTPY_ROOT / "_api"
        if api_pkg.is_dir():
            api_files.extend(sorted(api_pkg.rglob("*.py")))

        discovered: set[str] = set()
        for py_file in api_files:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func
                fn_name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
                if fn_name != "Route" or len(node.args) < 2:
                    continue
                if isinstance(node.args[0], ast.Constant) and isinstance(node.args[1], ast.Constant):
                    method = str(node.args[0].value).upper()
                    template = normalise_template(str(node.args[1].value))
                    discovered.add(f"{method} {template}")

        self.assertGreaterEqual(len(discovered), 98)
        missing = sorted(discovered - set(DEFAULT_ROUTE_RULES))
        self.assertEqual([], missing, f"DEFAULT_ROUTE_RULES 缺失路由：{missing}")

    def test_unmatched_route_buckets_by_template_instead_of_entity_id(self):
        limiter = RateLimiter()
        plan_a = limiter.plan_for("POST", "/v2/custom/entity-1/action", route_template="/v2/custom/{id}/action")
        plan_b = limiter.plan_for("POST", "/v2/custom/entity-2/action", route_template="/v2/custom/{id}/action")

        self.assertEqual([("route", "POST /v2/custom/{}/action")], [key for key, _ in plan_a])
        self.assertEqual(plan_a, plan_b)

    async def test_priority_gate_handles_bulk_cancellations_and_order(self):
        gate = _PriorityGate(low_priority_interval=2)
        await gate.acquire(RequestPriority.NORMAL)
        order: list[str] = []

        async def worker(name: str, priority: int) -> None:
            await gate.acquire(priority)
            order.append(name)
            gate.release()

        t_bulk1 = asyncio.create_task(worker("b1", RequestPriority.BULK))
        t_bulk2 = asyncio.create_task(worker("b2", RequestPriority.BULK))
        t_inter1 = asyncio.create_task(worker("i1", RequestPriority.INTERACTIVE))
        t_inter2 = asyncio.create_task(worker("i2", RequestPriority.INTERACTIVE))
        t_inter3 = asyncio.create_task(worker("i3", RequestPriority.INTERACTIVE))
        await asyncio.sleep(0)

        t_bulk1.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await t_bulk1
        self.assertEqual({"interactive": 3, "normal": 0, "bulk": 1}, gate.waiting_by_priority())

        gate.release()
        await asyncio.gather(t_bulk2, t_inter1, t_inter2, t_inter3)
        self.assertEqual(["i1", "i2", "b2", "i3"], order)


class InternalUtilsAuditTests(unittest.IsolatedAsyncioTestCase):
    """验证共享内部工具包的基础能力（A3）。"""

    async def test_internal_helpers_behave_consistently(self):
        self.assertEqual(1, await maybe_await(1))

        async def compute() -> int:
            return 2

        self.assertEqual(2, await maybe_await(compute()))
        self.assertEqual("a_b_c.txt", sanitize_filename('a/b:c.txt'))
        self.assertEqual("file", sanitize_filename("   "))
        self.assertIsNone(extract_error_code({"err_code": True, "code": False}))
        self.assertEqual(40093001, extract_error_code({"err_code": "40093001"}))
        self.assertEqual(-12, extract_error_code({"code": "-12"}))

        class FakeError(Exception):
            code = True
            response = {"err_code": 40035007}

        self.assertEqual(40035007, extract_exception_error_code(FakeError()))
        self.assertTrue(is_passive_reply_payload({"msg_id": "m1"}))
        self.assertTrue(is_passive_reply_payload({"event_id": "e1"}))
        self.assertFalse(is_passive_reply_payload({"content": "hi"}))

    async def test_atomic_write_json_and_async_persister(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            atomic_write_json(path, {"ok": True})
            self.assertEqual({"ok": True}, json.loads(path.read_text(encoding="utf-8")))

            persister = AsyncJsonPersister(path, throttle=60.0, defer_first=True)
            await persister.schedule({"seq": 1})
            await persister.schedule({"seq": 2})
            await persister.flush()
            self.assertEqual({"seq": 2}, json.loads(path.read_text(encoding="utf-8")))
            await persister.close()


class WebhookAuditTests(unittest.IsolatedAsyncioTestCase):
    """校验 Webhook 服务器防护、标准状态短语、重放缓存与密钥缓存（P4、P7）。"""

    def test_ed25519_keypair_is_cached(self):
        first_priv, first_pub = derive_ed25519_keypair("secret-cache-test")
        second_priv, second_pub = derive_ed25519_keypair("secret-cache-test")
        self.assertIs(first_priv, second_priv)
        self.assertIs(first_pub, second_pub)

    async def test_webhook_replay_cache_uses_ordered_dict_with_o1_eviction(self):
        now = [1000.0]
        transport = WebhookTransport(
            "app",
            "secret",
            clock=lambda: now[0],
            signature_max_age=300.0,
            replay_cache_size=2,
        )
        self.assertIsInstance(transport._seen_signatures, OrderedDict)

        for idx in range(3):
            body = json.dumps({"op": 0, "d": {"idx": idx}}).encode("utf-8")
            ts = str(int(now[0]))
            sig = ed25519_sign("secret", ts.encode("utf-8") + body)
            req = WebhookRequest(body=body, headers={"x-signature-timestamp": ts, "x-signature-ed25519": sig})
            resp = await transport.handle_request(req)
            self.assertEqual(200, resp.status)
            now[0] += 1.0

        self.assertEqual(2, len(transport._seen_signatures))
        await transport.close()

    async def test_asyncio_server_enforces_read_timeout_and_standard_status_phrases(self):
        server = AsyncioWebhookServer(read_timeout=0.05, max_connections=1)
        gate = asyncio.Event()
        entered = asyncio.Event()

        async def slow_handler(request: WebhookRequest):
            entered.set()
            await gate.wait()
            from botpy.protocol.transport.webhook import WebhookResponse

            return WebhookResponse(200, b'{"ok":true}')

        await server.listen("127.0.0.1", 0, "/callback", slow_handler)
        port = server.bound_port
        try:
            # 1. 慢速连接触发 408 Request Timeout。
            r1, w1 = await asyncio.open_connection("127.0.0.1", port)
            w1.write(b"POST /callback HTTP/1.1\r\nHost: localhost\r\n")
            await w1.drain()
            timeout_resp = await asyncio.wait_for(r1.read(), timeout=1.0)
            w1.close()
            await w1.wait_closed()
            self.assertIn(b"HTTP/1.1 408 Request Timeout\r\n", timeout_resp)

            # 2. 路径查询参数被剥离，同时超出最大并发连接数返回 503 Service Unavailable。
            r2, w2 = await asyncio.open_connection("127.0.0.1", port)
            req2 = (
                b"POST /callback?foo=bar HTTP/1.1\r\n"
                b"Host: localhost\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n"
                b"2\r\n{}\r\n0\r\n\r\n"
            )
            w2.write(req2)
            await w2.drain()
            await asyncio.wait_for(entered.wait(), timeout=1.0)

            r3, w3 = await asyncio.open_connection("127.0.0.1", port)
            w3.write(b"POST /callback HTTP/1.1\r\nHost: localhost\r\nContent-Length: 2\r\n\r\n{}")
            await w3.drain()
            busy_resp = await asyncio.wait_for(r3.read(), timeout=1.0)
            w3.close()
            await w3.wait_closed()
            self.assertIn(b"HTTP/1.1 503 Service Unavailable\r\n", busy_resp)

            gate.set()
            ok_resp = await asyncio.wait_for(r2.read(), timeout=1.0)
            w2.close()
            await w2.wait_closed()
            self.assertIn(b"HTTP/1.1 200 OK\r\n", ok_resp)
        finally:
            await server.close()


class BoundedMemoryAndClockAuditTests(unittest.IsolatedAsyncioTestCase):
    """校验有界内存上限、单调时钟与有序过期清理（P5）。"""

    def test_reply_limiter_keeps_creation_order_on_check_and_evicts_expired(self):
        now = [0.0]
        limiter = ReplyLimiter(limit=3, ttl_seconds=10.0, max_tracked_messages=10, clock=lambda: now[0])
        self.assertIs(time.monotonic, ReplyLimiter()._clock)

        limiter.record("m1")
        now[0] = 5.0
        limiter.record("m2")
        # 访问 m1 不得破坏按首次回复时间的顺序。
        self.assertTrue(limiter.check("m1").allowed)
        self.assertEqual(["m1", "m2"], list(limiter._records.keys()))

        now[0] = 11.0
        limiter.record("m3")
        self.assertNotIn("m1", limiter._records)
        self.assertEqual(["m2", "m3"], list(limiter._records.keys()))

    def test_upload_cache_defaults_to_monotonic_and_evicts_by_expiry_heap(self):
        self.assertIs(time.monotonic, UploadCache()._clock)
        now = [100.0]
        cache = UploadCache(max_size=5, safety_margin=0, clock=lambda: now[0])
        cache.set("long", "c2c", "u1", MediaFileType.IMAGE, "info-long", "u-long", 120)
        cache.set("short", "c2c", "u1", MediaFileType.IMAGE, "info-short", "u-short", 20)

        now[0] = 125.0
        self.assertEqual(1, cache.stats().size)
        self.assertIsNone(cache.get("short", "c2c", "u1", MediaFileType.IMAGE))
        self.assertEqual("info-long", cache.get("long", "c2c", "u1", MediaFileType.IMAGE))

    async def test_memory_kv_and_file_kv_enforce_max_size_and_compact_json(self):
        kv = MemoryKVStore(max_size=2)
        await kv.set("k1", 1)
        await kv.set("k2", 2)
        self.assertEqual(1, await kv.get("k1"))
        await kv.set("k3", 3)
        self.assertIsNone(await kv.get("k2"))
        self.assertEqual(1, await kv.get("k1"))
        self.assertEqual(3, await kv.get("k3"))

        with tempfile.TemporaryDirectory() as directory:
            file_kv = JsonFileKVStore(directory, save_throttle=0, max_size=2)
            await file_kv.set("a", 1)
            await file_kv.set("b", 2)
            await file_kv.set("c", 3)
            await file_kv.close()
            raw_text = (Path(directory) / "kv-store.json").read_text(encoding="utf-8")
            self.assertNotIn("\n", raw_text)
            self.assertEqual({"b", "c"}, set(json.loads(raw_text)["entries"].keys()))

    def test_memory_history_store_caps_groups_and_deduplicates(self):
        store = MemoryHistoryStore(max_groups=2)
        store.append("g1", HistoryEntry("u", "1", 1, "m1"), 2)
        store.append("g1", HistoryEntry("u", "1-dup", 2, "m1"), 2)
        store.append("g2", HistoryEntry("u", "2", 3, "m2"), 2)
        store.list("g1", 2)
        store.append("g3", HistoryEntry("u", "3", 4, "m3"), 2)

        self.assertEqual(2, len(store))
        self.assertEqual([], store.list("g2", 2))
        self.assertEqual(["m1"], [e.message_id for e in store.list("g1", 2)])

    async def test_rate_limiter_sliding_window_bounds_keys_and_evicts_expired(self):
        middleware = rate_limiter(
            per_sender=RateLimitTier(max_requests=1, window_seconds=5.0),
            max_keys=2,
        )
        delivered: list[str] = []

        async def deliver(context: MiddlewareContext, next_call) -> None:
            delivered.append(context.message.author_id or "")

        with patch("botpy.middleware.control.time.monotonic", side_effect=(1.0, 2.0, 3.0, 4.0)):
            for sender in ("u1", "u2", "u3", "u1"):
                ctx = create_middleware_context(object(), _make_message(author_id=sender), _DummyLogger())
                await run_middleware_chain((middleware, deliver), ctx)

        # u1 已被 max_keys=2 淘汰，再次出现时可重新放行。
        self.assertEqual(["u1", "u2", "u3", "u1"], delivered)


class ConcurrencyAndBlockingIOAuditTests(unittest.IsolatedAsyncioTestCase):
    """校验并发取消防死锁、锁粒度、非阻塞磁盘与子进程清理（P2、P6）。"""

    async def test_concurrency_guard_cancel_after_grant_does_not_deadlock(self):
        guard = concurrency_guard(strategy="queue", max_queue=3)
        first_started = asyncio.Event()
        release_first = asyncio.Event()
        completed: list[str] = []

        async def handler(context: MiddlewareContext, next_call) -> None:
            if context.message.id == "first":
                first_started.set()
                await release_first.wait()
            completed.append(context.message.id)

        def ctx(msg_id: str) -> MiddlewareContext:
            return create_middleware_context(object(), _make_message(message_id=msg_id), _DummyLogger())

        t2: asyncio.Task

        async def cancel_second_on_release(context: MiddlewareContext, next_call) -> None:
            await next_call()
            if context.message.id == "first":
                # guard 的 finally 已同步授予 t2 执行权，此处在 t2 恢复前立即取消以验证所有权移交。
                t2.cancel()

        t1 = asyncio.create_task(run_middleware_chain((cancel_second_on_release, guard, handler), ctx("first")))
        await first_started.wait()

        t2 = asyncio.create_task(run_middleware_chain((guard, handler), ctx("second")))
        t3 = asyncio.create_task(run_middleware_chain((guard, handler), ctx("third")))
        await asyncio.sleep(0)

        release_first.set()
        await t1
        with self.assertRaises(asyncio.CancelledError):
            await t2

        await asyncio.wait_for(t3, timeout=1.0)
        self.assertEqual(["first", "third"], completed)

    async def test_concurrency_guard_merge_cancel_after_grant_does_not_deadlock(self):
        guard = concurrency_guard(strategy="merge", max_queue=3)
        first_started = asyncio.Event()
        release_first = asyncio.Event()
        completed: list[str] = []

        async def handler(context: MiddlewareContext, next_call) -> None:
            if context.message.id == "first":
                first_started.set()
                await release_first.wait()
            completed.append(context.message.id)

        def ctx(msg_id: str) -> MiddlewareContext:
            return create_middleware_context(object(), _make_message(message_id=msg_id, content=msg_id), _DummyLogger())

        t2: asyncio.Task

        async def cancel_survivor_on_release(context: MiddlewareContext, next_call) -> None:
            await next_call()
            if context.message.id == "first":
                t2.cancel()

        t1 = asyncio.create_task(run_middleware_chain((cancel_survivor_on_release, guard, handler), ctx("first")))
        await first_started.wait()

        t2 = asyncio.create_task(run_middleware_chain((guard, handler), ctx("second")))
        t3 = asyncio.create_task(run_middleware_chain((guard, handler), ctx("third")))
        await asyncio.sleep(0)

        release_first.set()
        await t1
        with self.assertRaises(asyncio.CancelledError):
            await t2
        await t3

        # 合并批次的幸存者被取消后目标必须已释放，新消息可以继续正常执行。
        await asyncio.wait_for(run_middleware_chain((guard, handler), ctx("fourth")), timeout=1.0)
        self.assertEqual(["first", "fourth"], completed)

    async def test_typing_indicator_cancels_in_flight_keepalive_on_exit(self):
        keepalive_started = asyncio.Event()
        keepalive_cancelled = False
        calls = 0

        class SlowTypingClient:
            async def send_typing(self, target, duration_seconds):
                nonlocal calls, keepalive_cancelled
                calls += 1
                if calls == 2:
                    keepalive_started.set()
                    try:
                        await asyncio.Event().wait()
                    except asyncio.CancelledError:
                        keepalive_cancelled = True
                        raise

        middleware = typing_indicator(
            duration_seconds=30,
            await_typing=True,
            keepalive=True,
            keepalive_interval_seconds=0.005,
        )

        async def handler(context: MiddlewareContext, next_call) -> None:
            await asyncio.wait_for(keepalive_started.wait(), timeout=1.0)

        ctx = create_middleware_context(SlowTypingClient(), _make_message(scope="c2c"), _DummyLogger())
        await asyncio.wait_for(run_middleware_chain((middleware, handler), ctx), timeout=1.0)
        self.assertTrue(keepalive_cancelled)

    async def test_session_store_throttled_save_does_not_block_caller_on_disk_io(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonFileSessionStore(directory, save_throttle=10.0)
            started = time.monotonic()
            await store.save("app", SessionState("sid", 1, shard_id=0, shard_count=1))
            await store.save("app", SessionState("sid", 2, shard_id=0, shard_count=1))
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 0.5)
            await store.close()

            reloaded = await JsonFileSessionStore(directory, save_throttle=0).load("app", 0)
            self.assertIsNotNone(reloaded)
            self.assertEqual(2, reloaded.sequence)

    async def test_kv_history_store_locks_per_group_and_protects_clear(self):
        group_a_entered = asyncio.Event()
        group_b_entered = asyncio.Event()

        class ParallelKVStore(MemoryKVStore):
            async def get(self, key: str):
                if key.endswith("ZzE"):  # base64("g1")
                    group_a_entered.set()
                    await asyncio.wait_for(group_b_entered.wait(), timeout=1.0)
                elif key.endswith("ZzI"):  # base64("g2")
                    group_b_entered.set()
                    await asyncio.wait_for(group_a_entered.wait(), timeout=1.0)
                return await super().get(key)

        history = KVHistoryStore(ParallelKVStore())
        await asyncio.wait_for(
            asyncio.gather(
                history.append("g1", HistoryEntry("u", "a", 1, "m1"), 5),
                history.append("g2", HistoryEntry("u", "b", 2, "m2"), 5),
            ),
            timeout=1.0,
        )
        await history.clear("g1")
        self.assertEqual([], await history.list("g1", 5))
        self.assertEqual(["m2"], [item.message_id for item in await history.list("g2", 5)])

    async def test_media_image_registry_protects_record_upload_and_rolls_back_by_anchor(self):
        delete_started = asyncio.Event()
        release_delete = asyncio.Event()

        class FlakyApi:
            async def get_media_images(self, *, cursor=None):
                return {
                    "images": [{"image_id": "img-1"}, {"image_id": "img-2"}, {"image_id": "img-3"}],
                    "next_cursor": "",
                    "total": 3,
                }

            async def delete_media_image(self, image_id: str):
                delete_started.set()
                await release_delete.wait()
                raise RuntimeError("remote delete failed")

        registry = MediaImageRegistry(FlakyApi())
        await registry.sync()

        delete_task = asyncio.create_task(registry.delete("img-2"))
        await delete_started.wait()
        upload_task = asyncio.create_task(registry.record_upload("img-0"))
        await asyncio.sleep(0)
        # record_upload 必须等待 _delete_lock，在 delete 完成前不会篡改镜像顺序。
        self.assertFalse(upload_task.done())

        release_delete.set()
        with self.assertRaises(RuntimeError):
            await delete_task
        await upload_task
        self.assertEqual(("img-0", "img-1", "img-2", "img-3"), registry.entries)
        self.assertEqual(4, registry.total)

    async def test_chunked_uploader_schedules_next_part_without_waiting_for_slow_peer(self):
        part1_started = asyncio.Event()
        part3_started = asyncio.Event()
        release_part1 = asyncio.Event()

        class StallingPartApi:
            async def post_upload_prepare(self, scope, target_id, **payload):
                return {
                    "upload_id": "up-1",
                    "block_size": 4,
                    "parts": [
                        {"index": 1, "presigned_url": "https://cos.example/p1"},
                        {"index": 2, "presigned_url": "https://cos.example/p2"},
                        {"index": 3, "presigned_url": "https://cos.example/p3"},
                    ],
                    "concurrency": 2,
                    "retry_timeout": 5,
                }

            async def put_upload_part(self, presigned_url, data, *, timeout=300):
                if presigned_url.endswith("/p1"):
                    part1_started.set()
                    await release_part1.wait()
                elif presigned_url.endswith("/p3"):
                    part3_started.set()

            async def post_upload_part_finish(self, scope, target_id, **payload):
                return {}

            async def post_upload_complete(self, scope, target_id, **payload):
                return {"file_uuid": "u", "file_info": "fi", "ttl": 60}

        uploader = ChunkedMediaUploader(StallingPartApi())
        upload_task = asyncio.create_task(uploader.upload("c2c", "u1", MediaFileType.IMAGE, data=b"abcdefghij"))
        await asyncio.wait_for(part1_started.wait(), timeout=1.0)
        # 分片 1 仍被阻塞时，分片 2 完成后分片 3 应立即启动。
        await asyncio.wait_for(part3_started.wait(), timeout=1.0)
        release_part1.set()
        result = await asyncio.wait_for(upload_task, timeout=1.0)
        self.assertEqual("fi", result["file_info"])

    async def test_ffmpeg_to_pcm_kills_process_on_timeout_and_cancel(self):
        class FakeProcess:
            def __init__(self) -> None:
                self.returncode = None
                self.killed = False
                self.waited = False

            async def communicate(self):
                await asyncio.Event().wait()

            def kill(self) -> None:
                self.killed = True
                self.returncode = -9

            async def wait(self):
                self.waited = True
                return self.returncode

        timeout_proc = FakeProcess()
        with patch("botpy.protocol.audio.asyncio.create_subprocess_exec", return_value=timeout_proc):
            with self.assertRaises(asyncio.TimeoutError):
                await ffmpeg_to_pcm("input.ogg", ffmpeg="/usr/bin/ffmpeg", timeout=0.01)
        self.assertTrue(timeout_proc.killed)
        self.assertTrue(timeout_proc.waited)

        cancel_proc = FakeProcess()
        with patch("botpy.protocol.audio.asyncio.create_subprocess_exec", return_value=cancel_proc):
            task = asyncio.create_task(ffmpeg_to_pcm("input.ogg", ffmpeg="/usr/bin/ffmpeg", timeout=10.0))
            await asyncio.sleep(0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue(cancel_proc.killed)
        self.assertTrue(cancel_proc.waited)


class MiddlewareKeyboardImageAndExtAuditTests(unittest.IsolatedAsyncioTestCase):
    """校验 C2、P1、P7、A1 与 C3 的子系统重构项。"""

    async def test_lazy_abort_event_and_typed_context_fields_and_public_app_id(self):
        class PublicClient:
            @property
            def app_id(self) -> str:
                return "98765"

            async def send_text(self, target, content):
                self.last_sent = (target, content)

        client = PublicClient()
        self.assertIsInstance(client, ClientProtocol)

        msg = _make_message(scope="group", content="<@!98765> /echo hi", event_type="GROUP_MESSAGE_CREATE")
        ctx = create_middleware_context(client, msg, _DummyLogger())
        self.assertIsNone(ctx._abort_event)
        self.assertFalse(ctx.aborted)

        router = slash_command(auto_help=False, commands=(SlashCommand(name="echo", handler=lambda c: c.command.raw),))
        await run_middleware_chain(
            (mention_gate(), content_sanitizer(collapse_whitespace=True), router.middleware),
            ctx,
        )
        self.assertIsNotNone(ctx.mention)
        self.assertTrue(ctx.mention.was_mentioned)
        self.assertEqual("/echo hi", ctx.normalized_text)
        self.assertIsNotNone(ctx.command)
        self.assertEqual("echo", ctx.command.name)
        self.assertEqual("hi", ctx.command.raw)
        self.assertIs(_bot_mention_regex("98765"), _bot_mention_regex("98765"))
        self.assertIs(_mention_search_regex("98765"), _mention_search_regex("98765"))

        ctx.abort("done")
        self.assertTrue(ctx.aborted)
        self.assertTrue(ctx.abort_event.is_set())

    def test_normalize_keyboard_zero_copy_when_no_small_key(self):
        plain = {"content": {"rows": [{"buttons": [{"id": "b1"}]}]}}
        self.assertIs(plain, normalize_keyboard(plain))

        with_small = {"content": {"rows": [{"buttons": [{"id": "b1", "small": True}]}]}}
        normalized = normalize_keyboard(with_small)
        self.assertIsNot(with_small, normalized)
        self.assertEqual(
            {"content": {"rows": [{"buttons": [{"id": "b1"}]}], "style": {"font_size": "small"}}},
            normalized,
        )
        self.assertTrue(with_small["content"]["rows"][0]["buttons"][0]["small"])

    def test_markdown_image_formatting_and_alt_size_detection_are_unified(self):
        without_alt = format_media_image_markdown("qqbot-media://image/v1/t", size=ImageSize(64, 32))
        self.assertEqual("![#64px #32px](qqbot-media://image/v1/t)", without_alt)
        self.assertEqual(
            format_qqbot_markdown_image("qqbot-media://image/v1/t", ImageSize(64, 32)),
            without_alt,
        )

        with_alt = format_media_image_markdown("qqbot-media://image/v1/t", alt="蛋糕", size=ImageSize(64, 32))
        self.assertEqual("![蛋糕 #64px #32px](qqbot-media://image/v1/t)", with_alt)
        self.assertTrue(has_qqbot_image_size(with_alt))
        self.assertEqual(ImageSize(64, 32), extract_qqbot_image_size(with_alt))
        self.assertFalse(has_qqbot_image_size("![蛋糕](qqbot-media://image/v1/t)"))

    def test_cog_apscheduler_import_has_no_side_effect_and_command_util_warns(self):
        sys.modules.pop("botpy.ext.cog_apscheduler", None)
        module = importlib.import_module("botpy.ext.cog_apscheduler")
        self.assertTrue(callable(module.create_scheduler))
        self.assertIsNone(module._default_scheduler)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            decorator = Commands("ping")
            self.assertEqual(("ping",), decorator.commands)
        self.assertTrue(any(issubclass(item.category, DeprecationWarning) for item in caught))

    def test_channel_jump_uses_precompiled_regex_and_cog_yaml_imports_lazily(self):
        from botpy.ext import channel_jump

        self.assertTrue(hasattr(channel_jump, "_CHANNEL_JUMP_RE"))
        self.assertEqual(["公告", "闲聊"], channel_jump.get_channel_jump("前往 #公告 或 #闲聊 查看"))

        sys.modules.pop("botpy.ext.cog_yaml", None)
        with patch.dict(sys.modules, {"yaml": None}):
            cog_yaml = importlib.import_module("botpy.ext.cog_yaml")
            with self.assertRaisesRegex(ImportError, r"qq-botpy-sdk\[yaml\]"):
                cog_yaml.read("config.yaml")


if __name__ == "__main__":
    unittest.main()
