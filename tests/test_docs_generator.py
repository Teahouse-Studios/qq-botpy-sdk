import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from docs_gen import (  # noqa: E402
    ApiClass,
    ApiConstant,
    ApiMember,
    ApiModule,
    DocsGenerationError,
    ProjectMetadata,
    RenderedPage,
    SiteBundle,
    ThemeSpec,
    api_extractor,
    api_renderer,
    builder,
    cli,
    config,
    link_checker,
    markdown,
    metadata,
    pipeline,
    sources,
    vitepress,
)


def _create_fake_theme(theme_root: Path, *, with_lockfile: bool = False) -> None:
    theme_dir = theme_root / "docs" / ".vitepress" / "theme"
    theme_dir.mkdir(parents=True, exist_ok=True)
    for filename in ("index.ts", "head.ts", "markdown.ts", "vite.ts"):
        (theme_dir / filename).write_text("export {}\n", encoding="utf-8")
    manifest = {
        "schema": 1,
        "name": "vitepress-akari-theme-docs",
        "version": "1.0.1",
        "theme_dir": "docs/.vitepress/theme",
        "vitepress": "2.0.0-alpha.21",
        "node": ">=22.12.0",
        "dependencies": {"vitepress": "2.0.0-alpha.21", "vue": "^3.5.43"},
        "config": {
            "appearance": False,
            "clean_urls": True,
            "custom_element_prefixes": ["m3e-"],
            "head_module": "head.ts",
            "head_export": "akariHead",
            "markdown_module": "markdown.ts",
            "markdown_export": "akariMarkdown",
            "vite_module": "vite.ts",
            "vite_export": "akariVitePlugins",
            "hooks_module": "vite.ts",
            "boot_export": "akariTransformHtml",
            "build_export": "akariBuildEnd",
            "postcss_export": "akariBootStylePlugins",
            "theme_config_key": "akari",
            "search": {"provider": "local"},
        },
    }
    (theme_root / "docs-theme.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if with_lockfile:
        (theme_root / "package.json").write_text('{"name":"theme","private":true}\n', encoding="utf-8")
        (theme_root / "package-lock.json").write_text('{"lockfileVersion":3}\n', encoding="utf-8")


def _create_sample_repo(repo_root: Path) -> None:
    repo_root.mkdir(parents=True, exist_ok=True)
    (repo_root / "pyproject.toml").write_text(
        """[project]
name = "qq-botpy-sdk"
version = "2.9.0"
description = "Async Python SDK"
requires-python = ">=3.10,<4.0"
dependencies = ["httpx>=0.28.1,<1"]

[project.optional-dependencies]
webhook = ["cryptography>=50.0.0,<51"]

[project.urls]
Repository = "https://github.com/Teahouse-Studios/qq-botpy-sdk"
Issues = "https://github.com/Teahouse-Studios/qq-botpy-sdk/issues"
""",
        encoding="utf-8",
    )
    (repo_root / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    (repo_root / "README.md").write_text(
        """# qq-botpy-sdk

异步 Python SDK 简介。

[![PyPI](https://img.shields.io/pypi/v/qq-botpy-sdk)](https://pypi.org/project/qq-botpy-sdk/)

## 导航

- [安装](docs/getting-started/installation.md)
- [快速开始](docs/getting-started/quickstart.md)
- [发送消息](docs/messaging/sending-messages.md)
- [迁移指南](MIGRATION.md#环境要求)
- [文档索引](docs/README.md)
- [示例目录](examples/README.md)
- [MIT License](LICENSE)
""",
        encoding="utf-8",
    )
    (repo_root / "MIGRATION.md").write_text(
        "# 迁移指南\n\n## 环境要求\n\n升级说明，参见[快速开始](docs/getting-started/quickstart.md)。\n",
        encoding="utf-8",
    )
    (repo_root / "examples").mkdir(parents=True, exist_ok=True)
    (repo_root / "examples" / "README.md").write_text("# examples\n\n示例代码说明。\n", encoding="utf-8")

    docs_dir = repo_root / "docs"
    for subdir in ("img", "_build", "getting-started", "messaging", "media", "middleware", "production", "extra"):
        (docs_dir / subdir).mkdir(parents=True, exist_ok=True)
    (docs_dir / "img" / "flow.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>\n", encoding="utf-8")
    (docs_dir / "_build" / "ignored.png").write_bytes(b"PNG")
    (docs_dir / "_build" / "ignored.md").write_text("# 构建产物\n\n不应收集。\n", encoding="utf-8")
    (docs_dir / "getting-started" / "installation.md").write_text(
        "# 安装\n\n本文说明环境要求与最小安装，完成后参见[快速开始](quickstart.md)。\n",
        encoding="utf-8",
    )
    (docs_dir / "getting-started" / "quickstart.md").write_text(
        """# 快速开始

本文说明最小可运行机器人。

查看[安装](installation.md)、[发送消息](../messaging/sending-messages.md#回复文本)与[文档索引](../README.md)。

迁移说明参见[迁移指南](../../MIGRATION.md#环境要求)，参考图示 ![架构](../img/flow.svg)。

行内代码 `[忽略](missing.md)` 不应重写。

```markdown
[代码块内忽略](missing.md)
```
""",
        encoding="utf-8",
    )
    (docs_dir / "messaging" / "sending-messages.md").write_text(
        "# 发送消息\n\n## 回复文本\n\n支持[富媒体](../media/rich-media.md)与[中间件](../middleware/pipeline.md)。\n",
        encoding="utf-8",
    )
    (docs_dir / "media" / "rich-media.md").write_text(
        "# 富媒体上传\n\n参见[网关部署](../production/gateway.md)。\n",
        encoding="utf-8",
    )
    (docs_dir / "middleware" / "pipeline.md").write_text(
        "# 中间件管线\n\n参见[发送消息](../messaging/sending-messages.md)。\n",
        encoding="utf-8",
    )
    (docs_dir / "production" / "gateway.md").write_text(
        "# WebSocket 网关\n\n参见[快速开始](../getting-started/quickstart.md)。\n",
        encoding="utf-8",
    )
    (docs_dir / "README.md").write_text(
        "# 文档索引\n\n- [快速开始](getting-started/quickstart.md)\n- [迁移指南](../MIGRATION.md)\n",
        encoding="utf-8",
    )
    (docs_dir / "extra-notes.md").write_text("# 补充说明\n\n自动发现页面。\n", encoding="utf-8")
    (docs_dir / "extra" / "nested-notes.md").write_text("# 嵌套补充\n\n子目录自动发现页面。\n", encoding="utf-8")
    (docs_dir / "architecture-audit.md").write_text("# 内部审计\n\n不应发布。\n", encoding="utf-8")
    (docs_dir / "legacy.pdf").write_bytes(b"%PDF-1.4\n")
    (docs_dir / "scratch.tmp").write_text("temp\n", encoding="utf-8")

    (repo_root / "botpy" / "_internal").mkdir(parents=True, exist_ok=True)
    (repo_root / "botpy" / "protocol").mkdir(parents=True, exist_ok=True)
    (repo_root / "botpy" / "__init__.py").write_text("from .client import Client\n", encoding="utf-8")
    (repo_root / "botpy" / "client.py").write_text(
        '''"""客户端核心入口，支持 <Client> 与 {{placeholder}} 转义检查。"""

__all__ = ["Client", "create_client", "DEFAULT_TIMEOUT"]

DEFAULT_TIMEOUT: float = 5.0
INTERNAL_IGNORED = "hidden"


class Client:
    """机器人客户端，处理 ``on_ready`` 与 <raw> 事件。"""

    def __init__(self, timeout: float = 5.0) -> None:
        self.timeout = timeout

    async def start(self, appid: str, secret: str) -> None:
        """启动客户端连接。"""

    def _private_helper(self) -> None:
        pass


def create_client(timeout: float = 5.0) -> Client:
    """构造客户端实例。"""
    return Client(timeout=timeout)


class HiddenClass:
    pass
''',
        encoding="utf-8",
    )
    (repo_root / "botpy" / "_internal" / "secret.py").write_text(
        "class InternalOnly:\n    pass\n",
        encoding="utf-8",
    )
    (repo_root / "botpy" / "protocol" / "http.py").write_text(
        '''"""协议层 HTTP 封装。"""

MAX_RETRIES = 3
HttpAlias = ApiClient


class ApiClient:
    """异步 REST 客户端。"""

    async def request(self, method: str, path: str) -> dict:
        """发送 HTTP 请求。"""
        return {}
''',
        encoding="utf-8",
    )


class ConfigAndMetadataTests(unittest.TestCase):
    def test_normalize_base(self):
        self.assertEqual(config.normalize_base(""), "/")
        self.assertEqual(config.normalize_base("/"), "/")
        self.assertEqual(config.normalize_base("qq-botpy-sdk"), "/qq-botpy-sdk/")
        self.assertEqual(config.normalize_base("/qq-botpy-sdk"), "/qq-botpy-sdk/")
        self.assertEqual(config.normalize_base("/qq-botpy-sdk///"), "/qq-botpy-sdk/")

    def test_default_site_config_structure(self):
        site_cfg = config.default_site_config()
        self.assertIn("architecture-audit.md", site_cfg.excluded_doc_filenames)
        self.assertEqual(
            [cat.key for cat in site_cfg.categories],
            ["getting-started", "messaging", "framework", "production", "api", "reference"],
        )
        categories_by_key = {cat.key: cat for cat in site_cfg.categories}
        self.assertEqual([grp.key for grp in categories_by_key["messaging"].groups], ["messaging", "media"])
        self.assertEqual(
            [grp.key for grp in categories_by_key["framework"].groups],
            ["middleware", "storage", "features"],
        )
        self.assertEqual(len(site_cfg.curated_pages), 31)
        for page in site_cfg.curated_pages:
            self.assertIn(page.category, categories_by_key)
            if page.group:
                group_keys = {grp.key for grp in categories_by_key[page.category].groups}
                self.assertIn(page.group, group_keys)
        self.assertTrue(any(page.source_rel == "docs/getting-started/quickstart.md" for page in site_cfg.curated_pages))
        icons_ts = REPO_ROOT / "vendor" / "akari-bot-docs-template" / "docs" / ".vitepress" / "theme" / "icons.ts"
        if icons_ts.is_file():
            registered = icons_ts.read_text(encoding="utf-8")
            for cat in site_cfg.categories:
                self.assertIn(f"/{cat.icon}", registered)

    def test_docs_gen_package_has_no_circular_imports(self):
        pkg_dir = SCRIPTS_DIR / "docs_gen"
        graph: dict[str, set[str]] = {}
        for py_file in sorted(pkg_dir.glob("*.py")):
            if py_file.name == "__init__.py":
                continue
            mod = py_file.stem
            deps: set[str] = set()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
                    deps.add(node.module.split(".")[0])
            graph[mod] = deps

        visited: dict[str, int] = {}

        def has_cycle(node: str) -> bool:
            visited[node] = 1
            for dep in graph.get(node, ()):
                state = visited.get(dep, 0)
                if state == 1 or (state == 0 and has_cycle(dep)):
                    return True
            visited[node] = 2
            return False

        for module_name in graph:
            if visited.get(module_name, 0) == 0:
                self.assertFalse(has_cycle(module_name), f"检测到循环依赖：{module_name}")

    def test_load_project_metadata_success_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with self.assertRaises(DocsGenerationError):
                metadata.load_project_metadata(tmp_path)

            _create_sample_repo(tmp_path / "repo")
            meta = metadata.load_project_metadata(tmp_path / "repo")
            self.assertEqual(meta.name, "qq-botpy-sdk")
            self.assertEqual(meta.version, "2.9.0")
            self.assertEqual(meta.dependencies, ("httpx>=0.28.1,<1",))
            self.assertEqual(meta.optional_dependencies, {"webhook": ("cryptography>=50.0.0,<51",)})


class SourcesTests(unittest.TestCase):
    def test_collect_sources_applies_exclusions_and_discovers_extra_docs(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_root = Path(tmp) / "repo"
            _create_sample_repo(repo_root)
            site_cfg = config.default_site_config()

            collected = sources.collect_sources(repo_root, site_cfg)
            source_rels = [doc.spec.source_rel for doc in collected.documents]

            self.assertIn("docs/getting-started/installation.md", source_rels)
            self.assertIn("docs/getting-started/quickstart.md", source_rels)
            self.assertIn("docs/messaging/sending-messages.md", source_rels)
            self.assertIn("MIGRATION.md", source_rels)
            self.assertIn("docs/extra-notes.md", source_rels)
            self.assertIn("docs/extra/nested-notes.md", source_rels)
            self.assertNotIn("docs/_build/ignored.md", source_rels)
            self.assertNotIn("docs/architecture-audit.md", source_rels)
            self.assertFalse(any(rel.endswith((".pdf", ".tmp")) for rel in source_rels))

            dest_by_source = {doc.spec.source_rel: doc.spec.dest_rel for doc in collected.documents}
            self.assertEqual(dest_by_source["docs/extra-notes.md"], "reference/extra-notes.md")
            self.assertEqual(dest_by_source["docs/extra/nested-notes.md"], "reference/extra/nested-notes.md")

            image_rels = [asset.public_rel for asset in collected.images]
            self.assertEqual(image_rels, ["assets/img/flow.svg"])


class MarkdownTransformTests(unittest.TestCase):
    def test_dest_to_route_and_slugify_heading(self):
        self.assertEqual(markdown.dest_to_route("index.md"), "/")
        self.assertEqual(markdown.dest_to_route("api/index.md"), "/api/")
        self.assertEqual(markdown.dest_to_route("getting-started/quickstart.md"), "/getting-started/quickstart")
        self.assertEqual(markdown.slugify_heading("订阅事件（`Intents`）"), "订阅事件-intents")
        self.assertEqual(markdown.slugify_heading("`botpy.protocol.media_image`"), "botpy-protocol-media-image")
        self.assertEqual(markdown.slugify_heading("1. 环境准备"), "_1-环境准备")
        self.assertEqual(markdown.slugify_heading("消息、媒体与流式"), "消息、媒体与流式")
        self.assertEqual(markdown.slugify_heading("自定义标题 {#custom-id}"), "custom-id")
        title, desc = markdown.extract_heading_and_description("# 扩展工具（`botpy.ext`）\n\n说明文本。\n", "fallback")
        self.assertEqual(title, "扩展工具（botpy.ext）")
        self.assertEqual(desc, "说明文本。")

    def test_extract_headings_deduplicates_and_skips_code_fences(self):
        text = """---
title: "示例"
---

# 页面标题

## 介绍

```markdown
## 代码块假标题
```

## 介绍
"""
        headings = markdown.extract_headings(text)
        self.assertIn("介绍", headings)
        self.assertIn("介绍-1", headings)
        self.assertNotIn("代码块假标题", headings)

    def test_ensure_frontmatter_and_vue_escaping(self):
        wrapped = markdown.ensure_frontmatter("# 标题\n\n正文\n", "标题", "简介", extra={"toc": False})
        self.assertTrue(wrapped.startswith('---\ntitle: "标题"\ndescription: "简介"\ntoc: false\n---'))
        self.assertEqual(markdown.ensure_frontmatter(wrapped, "其他", "其他"), wrapped)

        cleaned = markdown.clean_docstring_summary("支持 ``on_ready``、<Client> 与 {{var}}。\n\n:param x: 忽略")
        self.assertEqual(cleaned, "支持 `on_ready`、&lt;Client&gt; 与 &#123;&#123;var&#125;&#125;。")

    def test_rewrite_markdown_links_in_memory(self):
        repo_root = Path("/virtual/repo").resolve()
        source_path = (repo_root / "docs" / "getting-started" / "quickstart.md").resolve()
        route_map = {
            (repo_root / "docs" / "getting-started" / "installation.md").resolve(): "/getting-started/installation",
            (repo_root / "docs" / "messaging" / "sending-messages.md").resolve(): "/messaging/sending-messages",
            (repo_root / "docs" / "README.md").resolve(): "/reference/doc-index",
            (repo_root / "MIGRATION.md").resolve(): "/reference/migration",
        }
        image_map = {(repo_root / "docs" / "img" / "a.png").resolve(): "/assets/img/a.png"}
        license_path = (repo_root / "LICENSE").resolve()

        raw = (
            "参见[安装](installation.md)、[发消息](../messaging/sending-messages.md#回复文本)、"
            "[索引](../README.md)、[迁移](../../MIGRATION.md#env)、"
            "![图](../img/a.png)、[许可](../../LICENSE)、[查询](?tab=1)\n"
            "行内 `[不改](missing.md)`\n"
            "```md\n[不改](missing.md)\n```\n"
        )
        rewritten = markdown.rewrite_markdown_links(
            raw,
            source_path,
            repo_root,
            route_map,
            image_map,
            "https://github.com/Teahouse-Studios/qq-botpy-sdk",
            path_exists=lambda path: path == license_path,
            path_is_dir=lambda _path: False,
        )
        self.assertIn("[安装](/getting-started/installation)", rewritten)
        self.assertIn("[发消息](/messaging/sending-messages#回复文本)", rewritten)
        self.assertIn("[索引](/reference/doc-index)", rewritten)
        self.assertIn("[迁移](/reference/migration#env)", rewritten)
        self.assertIn("![图](/assets/img/a.png)", rewritten)
        self.assertIn("[许可](https://github.com/Teahouse-Studios/qq-botpy-sdk/blob/master/LICENSE)", rewritten)
        self.assertIn("[查询](?tab=1)", rewritten)
        self.assertIn("`[不改](missing.md)`", rewritten)

    def test_build_home_markdown_filters_unavailable_action_routes_and_renders_cards(self):
        meta = ProjectMetadata(
            name="qq-botpy-sdk",
            version="2.4.1",
            description="desc",
            requires_python=">=3.10",
            dependencies=(),
            repository_url="https://github.com/Teahouse-Studios/qq-botpy-sdk",
            issues_url="https://github.com/Teahouse-Studios/qq-botpy-sdk/issues",
        )
        readme = (
            "# qq-botpy-sdk\n\n"
            "简介句。\n\n"
            "[![PyPI](https://img.shields.io/pypi/v/qq-botpy-sdk)](https://pypi.org/)\n\n"
            "## 章节\n\n正文。\n"
        )
        title, lead, content = markdown.build_home_markdown(
            readme,
            meta,
            "/qq-botpy-sdk/",
            page_count=3,
            api_module_count=1,
            available_routes={"/api/"},
        )
        self.assertEqual(title, "qq-botpy-sdk")
        self.assertEqual(lead, "简介句。")
        self.assertIn('href="/qq-botpy-sdk/api/"', content)
        self.assertNotIn("getting-started/quickstart", content)
        self.assertNotIn("<m3e-card", content)
        self.assertNotIn("img.shields.io", content)
        self.assertIn("</div>\n\n## 章节", content)

        _, _, full_content = markdown.build_home_markdown(
            readme,
            meta,
            "/qq-botpy-sdk/",
            page_count=39,
            api_module_count=82,
            available_routes={
                "/getting-started/installation",
                "/getting-started/quickstart",
                "/messaging/receiving-events",
                "/middleware/pipeline",
                "/production/gateway",
                "/api/",
                "/reference/migration",
            },
        )
        self.assertIn('href="/qq-botpy-sdk/getting-started/quickstart"', full_content)
        self.assertIn(
            '<m3e-card variant="outlined" actionable href="/qq-botpy-sdk/getting-started/installation">', full_content
        )
        self.assertIn(
            '<m3e-card variant="outlined" actionable href="/qq-botpy-sdk/messaging/receiving-events">', full_content
        )
        self.assertIn('<m3e-card variant="outlined" actionable href="/qq-botpy-sdk/middleware/pipeline">', full_content)
        self.assertIn('<m3e-card variant="outlined" actionable href="/qq-botpy-sdk/production/gateway">', full_content)


class LinkCheckerTests(unittest.TestCase):
    def test_validate_pages_catches_missing_routes_and_anchors(self):
        pages = [
            RenderedPage(
                dest_rel="index.md",
                route="/",
                title="首页",
                description="",
                category="",
                content=(
                    "# 首页\n\n"
                    "[有效](/getting-started/quickstart#安装)\n"
                    "[无效路由](/getting-started/missing)\n"
                    "[无效锚点](/getting-started/quickstart#不存在)\n"
                    "[无效页内锚点](#无此节)\n"
                    '<m3e-button href="/qq-botpy-sdk/getting-started/quickstart">ok</m3e-button>\n'
                    '<m3e-card href="/qq-botpy-sdk/api/">api</m3e-card>\n'
                    '<m3e-button href="/qq-botpy-sdk/broken">bad</m3e-button>\n'
                    "行内 `[忽略](nope.md)`\n"
                ),
                headings=frozenset({"首页"}),
            ),
            RenderedPage(
                dest_rel="getting-started/quickstart.md",
                route="/getting-started/quickstart",
                title="快速开始",
                description="",
                category="getting-started",
                content="# 快速开始\n\n## 安装\n\n![图标](/logo.svg)\n[API](../api/index.md)\n[越界](../../out.md)\n",
                headings=frozenset({"快速开始", "安装"}),
            ),
            RenderedPage(
                dest_rel="api/index.md",
                route="/api/",
                title="API 概览",
                description="",
                category="api",
                content="# API 概览\n",
                headings=frozenset({"api-概览"}),
            ),
        ]

        issues = link_checker.validate_pages(pages, asset_paths={"/logo.svg"}, base="/qq-botpy-sdk/")
        targets = [issue.target for issue in issues]
        self.assertEqual(
            targets,
            [
                "/getting-started/missing",
                "/getting-started/quickstart#不存在",
                "#无此节",
                "/qq-botpy-sdk/broken",
                "../../out.md",
            ],
        )


class ApiExtractorAndRendererTests(unittest.TestCase):
    def test_api_extractor_extracts_clean_models_without_html_escaping(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_root = Path(tmp) / "repo"
            _create_sample_repo(repo_root)
            site_cfg = config.default_site_config()

            modules = api_extractor.extract_api_modules(repo_root, site_cfg)
            by_name = {module.module_name: module for module in modules}

            self.assertEqual(sorted(by_name.keys()), ["botpy.client", "botpy.protocol.http"])
            client_mod = by_name["botpy.client"]
            self.assertEqual(client_mod.section, "core")
            self.assertIn("<Client>", client_mod.summary)
            self.assertEqual([cls.name for cls in client_mod.classes], ["Client"])
            self.assertEqual([fn.name for fn in client_mod.functions], ["create_client"])
            self.assertEqual([c.name for c in client_mod.constants], ["DEFAULT_TIMEOUT"])
            self.assertEqual(client_mod.constants[0].type_annotation, "float")

            http_mod = by_name["botpy.protocol.http"]
            self.assertEqual(http_mod.section, "protocol")
            self.assertEqual([c.name for c in http_mod.constants], ["MAX_RETRIES", "HttpAlias"])

    def test_api_extractor_resolves_private_mixins_and_reexports(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_root = Path(tmp) / "repo"
            (repo_root / "botpy" / "_api").mkdir(parents=True, exist_ok=True)
            (repo_root / "botpy" / "_api" / "__init__.py").write_text(
                "from .guild import GuildMixin\nfrom .cfg import GroupConfig\n",
                encoding="utf-8",
            )
            (repo_root / "botpy" / "_api" / "guild.py").write_text(
                'class GuildMixin:\n    async def get_guild(self, guild_id: str) -> dict:\n        """获取频道。"""\n',
                encoding="utf-8",
            )
            (repo_root / "botpy" / "_api" / "cfg.py").write_text(
                'class GroupConfig:\n    """分组配置。"""\n    timeout: float = 5.0\n',
                encoding="utf-8",
            )
            (repo_root / "botpy" / "api.py").write_text(
                'from ._api import GroupConfig, GuildMixin\n\n__all__ = ["BotAPI", "GroupConfig"]\n\n'
                'class BotAPI(GuildMixin):\n    """REST API。"""\n',
                encoding="utf-8",
            )

            modules = api_extractor.extract_api_modules(repo_root, config.default_site_config())
            self.assertEqual([mod.module_name for mod in modules], ["botpy.api"])
            classes = {cls.name: cls for cls in modules[0].classes}
            self.assertIn("BotAPI", classes)
            self.assertIn("GroupConfig", classes)
            self.assertEqual([m.name for m in classes["BotAPI"].methods], ["get_guild"])
            self.assertEqual(classes["BotAPI"].bases, ())

    def test_api_renderer_renders_in_memory_models_with_vue_escaping(self):
        meta = ProjectMetadata(
            name="qq-botpy-sdk",
            version="2.9.0",
            description="Async SDK",
            requires_python=">=3.10",
            dependencies=("httpx>=0.28.1,<1",),
            repository_url="https://github.com/Teahouse-Studios/qq-botpy-sdk",
            issues_url="https://github.com/Teahouse-Studios/qq-botpy-sdk/issues",
        )
        site_cfg = config.default_site_config()
        module = ApiModule(
            module_name="botpy.client",
            relative_path="botpy/client.py",
            section="core",
            summary="核心入口，支持 <Client> 与 {{placeholder}}。",
            classes=(
                ApiClass(
                    name="Client",
                    bases=("BaseClient",),
                    summary="处理 ``on_ready`` 与 <raw> 事件。",
                    methods=(ApiMember("start", "async def start(self) -> None", "启动连接。"),),
                ),
            ),
            functions=(ApiMember("create_client", "def create_client() -> Client", "构造客户端。"),),
            constants=(ApiConstant("DEFAULT_TIMEOUT", "float", "5.0"),),
        )

        pages = api_renderer.render_api_pages(meta, [module], site_cfg)
        self.assertEqual([page.route for page in pages], ["/api/", "/api/core"])
        self.assertIn("&lt;Client&gt;", pages[0].content)
        self.assertIn("&#123;&#123;placeholder&#125;&#125;", pages[1].content)
        self.assertIn("`on_ready`", pages[1].content)
        self.assertIn("DEFAULT_TIMEOUT: float = 5.0", pages[1].content)
        self.assertIn("botpy-client", pages[1].headings)


class VitePressAdapterTests(unittest.TestCase):
    def test_theme_manifest_validation_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with self.assertRaises(DocsGenerationError):
                vitepress.load_theme_spec(tmp_path / "missing")

            bad_schema = tmp_path / "bad_schema"
            bad_schema.mkdir()
            (bad_schema / "docs-theme.json").write_text('{"schema": 99}', encoding="utf-8")
            with self.assertRaises(DocsGenerationError):
                vitepress.load_theme_spec(bad_schema)

            escape_theme = tmp_path / "escape_theme"
            escape_theme.mkdir()
            (escape_theme / "docs-theme.json").write_text(
                json.dumps({"schema": 1, "theme_dir": "../bad_schema"}),
                encoding="utf-8",
            )
            with self.assertRaises(DocsGenerationError):
                vitepress.load_theme_spec(escape_theme)

    def test_render_vitepress_config_from_in_memory_bundle(self):
        site_cfg = config.default_site_config()
        meta = ProjectMetadata(
            name="qq-botpy-sdk",
            version="2.9.0",
            description="Async SDK",
            requires_python=">=3.10",
            dependencies=(),
            repository_url="https://github.com/Teahouse-Studios/qq-botpy-sdk",
            issues_url="https://github.com/Teahouse-Studios/qq-botpy-sdk/issues",
        )
        theme = ThemeSpec(
            name="vitepress-akari-theme-docs",
            version="1.0.1",
            root=Path("/tmp/theme"),
            theme_dir=Path("/tmp/theme/docs/.vitepress/theme"),
            vitepress_version="2.0.0-alpha.21",
            node_major=22,
            config={
                "appearance": False,
                "clean_urls": True,
                "custom_element_prefixes": ["m3e-"],
                "head_module": "head.ts",
                "head_export": "akariHead",
                "markdown_module": "markdown.ts",
                "markdown_export": "akariMarkdown",
                "vite_module": "vite.ts",
                "vite_export": "akariVitePlugins",
                "hooks_module": "vite.ts",
                "boot_export": "akariTransformHtml",
                "build_export": "akariBuildEnd",
                "postcss_export": "akariBootStylePlugins",
                "theme_config_key": "akari",
                "search": {"provider": "local"},
            },
        )
        bundle = SiteBundle(
            metadata=meta,
            base="/qq-botpy-sdk/",
            pages=(),
            assets=(),
            generated_assets={"logo.svg": config.LOGO_SVG},
            api_modules=(),
            nav_by_category={
                "getting-started": ({"text": "安装", "link": "/getting-started/installation"},),
                "messaging": (
                    {"text": "接收事件", "link": "/messaging/receiving-events", "group": "messaging"},
                    {"text": "富媒体上传", "link": "/media/rich-media", "group": "media"},
                ),
                "framework": (
                    {"text": "中间件管线", "link": "/middleware/pipeline", "group": "middleware"},
                    {"text": "额外页面", "link": "/framework/extra"},
                ),
                "production": ({"text": "WebSocket 网关", "link": "/production/gateway"},),
            },
        )

        sidebar = vitepress.build_sidebar_items(site_cfg, bundle.nav_by_category)
        messaging_cat = next(item for item in sidebar if item.get("text") == "消息与媒体")
        self.assertEqual(
            messaging_cat["items"],
            [
                {
                    "text": "消息与交互",
                    "collapsed": False,
                    "items": [{"text": "接收事件", "link": "/messaging/receiving-events"}],
                },
                {
                    "text": "媒体处理",
                    "collapsed": False,
                    "items": [{"text": "富媒体上传", "link": "/media/rich-media"}],
                },
            ],
        )
        framework_cat = next(item for item in sidebar if item.get("text") == "框架与能力")
        self.assertEqual(
            framework_cat["items"],
            [
                {
                    "text": "中间件",
                    "collapsed": False,
                    "items": [{"text": "中间件管线", "link": "/middleware/pipeline"}],
                },
                {"text": "额外页面", "link": "/framework/extra"},
            ],
        )

        config_text = vitepress.render_vitepress_config(bundle, theme, site_cfg)
        self.assertIn('"base": "/qq-botpy-sdk/"', config_text)
        self.assertIn('"version": "v2.9.0"', config_text)
        self.assertIn('"ignoreDeadLinks": false', config_text)
        self.assertIn('"link": "/messaging/receiving-events"', config_text)
        self.assertIn('"text": "消息与交互"', config_text)
        self.assertIn('"text": "媒体处理"', config_text)
        self.assertNotIn('"group":', config_text)
        self.assertIn("akariMarkdown(md, { remoteImageSize: false })", config_text)
        self.assertIn("transformHtml: akariTransformHtml", config_text)
        self.assertIn("buildEnd: akariBuildEnd({ webp: false })", config_text)
        self.assertIn('href": "/qq-botpy-sdk/logo.svg"', config_text)


class BuilderTests(unittest.TestCase):
    def test_check_node_version_with_injected_runner(self):
        def ok_runner(argv, _cwd):
            return subprocess.CompletedProcess(list(argv), 0, "v24.21.0\n", "")

        self.assertEqual(builder.check_node_version(22, runner=ok_runner), 24)

        def old_runner(argv, _cwd):
            return subprocess.CompletedProcess(list(argv), 0, "v18.19.0\n", "")

        with self.assertRaises(DocsGenerationError):
            builder.check_node_version(22, runner=old_runner)

    def test_ensure_toolchain_install_cache_and_offline_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            theme_root = tmp_path / "theme"
            work_dir = tmp_path / "work"
            _create_fake_theme(theme_root, with_lockfile=True)
            theme = vitepress.load_theme_spec(theme_root)
            calls: list[list[str]] = []

            def fake_runner(argv, cwd):
                cmd = list(argv)
                calls.append(cmd)
                if "--version" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, "v22.14.0\n", "")
                vp = Path(cwd) / builder.VITEPRESS_BIN_RELATIVE
                vp.parent.mkdir(parents=True, exist_ok=True)
                vp.write_text("// fake vitepress\n", encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with self.assertRaises(DocsGenerationError):
                builder.ensure_toolchain(work_dir, theme, offline=True, runner=fake_runner)

            vp_bin = builder.ensure_toolchain(work_dir, theme, offline=False, runner=fake_runner)
            self.assertTrue(vp_bin.is_file())
            self.assertTrue(any("ci" in cmd for cmd in calls))

            calls.clear()
            vp_cached = builder.ensure_toolchain(work_dir, theme, offline=False, runner=fake_runner)
            self.assertEqual(vp_cached, vp_bin)
            self.assertFalse(any("ci" in cmd or "install" in cmd for cmd in calls))

    def test_run_vitepress_build_checks_output_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vp_bin = tmp_path / "vitepress.js"
            src_dir = tmp_path / "src"
            out_dir = tmp_path / "site"

            def fail_runner(argv, _cwd):
                return subprocess.CompletedProcess(list(argv), 2, "", "boom")

            with self.assertRaises(DocsGenerationError):
                builder.run_vitepress_build(vp_bin, src_dir, out_dir, tmp_path, runner=fail_runner)

            def empty_runner(argv, _cwd):
                return subprocess.CompletedProcess(list(argv), 0, "", "")

            with self.assertRaises(DocsGenerationError):
                builder.run_vitepress_build(vp_bin, src_dir, out_dir, tmp_path, runner=empty_runner)

            def ok_runner(argv, _cwd):
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / "index.html").write_text("<html></html>", encoding="utf-8")
                return subprocess.CompletedProcess(list(argv), 0, "", "")

            builder.run_vitepress_build(vp_bin, src_dir, out_dir, tmp_path, runner=ok_runner)
            self.assertTrue((out_dir / "index.html").is_file())


class PipelineIntegrationTests(unittest.TestCase):
    def test_generate_site_end_to_end_and_cli_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_root = tmp_path / "repo"
            theme_root = tmp_path / "theme"
            src_dir = tmp_path / "out" / "src"
            _create_sample_repo(repo_root)
            _create_fake_theme(theme_root)

            summary = pipeline.generate_site(repo_root, theme_root, src_dir, base="/qq-botpy-sdk/")
            self.assertEqual(summary.base, "/qq-botpy-sdk/")
            self.assertEqual(summary.api_module_count, 2)
            self.assertIn("/getting-started/quickstart", summary.routes)
            self.assertIn("/messaging/sending-messages", summary.routes)
            self.assertIn("/media/rich-media", summary.routes)
            self.assertIn("/middleware/pipeline", summary.routes)
            self.assertIn("/production/gateway", summary.routes)
            self.assertIn("/reference/extra-notes", summary.routes)
            self.assertIn("/reference/extra/nested-notes", summary.routes)
            self.assertNotIn("/reference/_build/ignored", summary.routes)
            self.assertTrue((src_dir / "public" / "assets" / "img" / "flow.svg").is_file())
            self.assertFalse(any("architecture-audit" in p.as_posix() for p in src_dir.rglob("*")))
            self.assertFalse(any(p.suffix.lower() in {".pdf", ".tmp"} for p in src_dir.rglob("*")))

            config_mts = (src_dir / ".vitepress" / "config.mts").read_text(encoding="utf-8")
            self.assertIn('"text": "消息与交互"', config_mts)
            self.assertIn('"text": "媒体处理"', config_mts)
            self.assertIn('"text": "中间件"', config_mts)
            self.assertNotIn('"group":', config_mts)

            cli_src = tmp_path / "cli_src"
            exit_code = cli.main(
                [
                    "generate",
                    "--repo-root",
                    str(repo_root),
                    "--theme-dir",
                    str(theme_root),
                    "--src-dir",
                    str(cli_src),
                    "--base",
                    "/qq-botpy-sdk/",
                ]
            )
            self.assertEqual(exit_code, 0)
            self.assertTrue((cli_src / ".vitepress" / "config.mts").is_file())

    def test_broken_internal_link_fails_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_root = tmp_path / "repo"
            _create_sample_repo(repo_root)
            (repo_root / "docs" / "getting-started" / "quickstart.md").write_text(
                "# 快速开始\n\n断链：[不存在页面](../messaging/not-found.md)\n",
                encoding="utf-8",
            )
            with self.assertRaises(DocsGenerationError) as ctx:
                pipeline.assemble_site(repo_root, base="/")
            self.assertIn("../messaging/not-found.md", str(ctx.exception))

    def test_real_repository_docs_generate_without_dead_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            real_theme = REPO_ROOT / "vendor" / "akari-bot-docs-template"
            if (real_theme / "docs-theme.json").is_file():
                theme_root = real_theme
            else:
                theme_root = tmp_path / "theme"
                _create_fake_theme(theme_root)
            src_dir = tmp_path / "src"

            summary = pipeline.generate_site(REPO_ROOT, theme_root, src_dir, base="/qq-botpy-sdk/")
            self.assertGreaterEqual(summary.page_count, 38)
            self.assertGreaterEqual(summary.api_module_count, 20)
            for expected_route in (
                "/getting-started/installation",
                "/getting-started/quickstart",
                "/getting-started/configuration",
                "/messaging/receiving-events",
                "/messaging/sending-messages",
                "/messaging/streaming",
                "/messaging/interactions",
                "/media/rich-media",
                "/media/media-images",
                "/media/audio",
                "/middleware/pipeline",
                "/middleware/commands",
                "/middleware/builtin",
                "/storage/kv-store",
                "/storage/adapters",
                "/features/group-management",
                "/features/menu",
                "/features/panel",
                "/features/guild",
                "/production/gateway",
                "/production/webhook",
                "/production/rate-limits",
                "/production/error-handling",
                "/production/logging",
                "/production/http-client",
                "/reference/event-callbacks",
                "/reference/extensions",
                "/reference/local-testing",
                "/reference/doc-index",
                "/reference/migration",
                "/reference/examples",
                "/api/",
            ):
                self.assertIn(expected_route, summary.routes)
            for obsolete_route in (
                "/guide/getting-started",
                "/reference/getting-started",
                "/reference/events",
                "/reference/messaging",
                "/reference/transport",
            ):
                self.assertNotIn(obsolete_route, summary.routes)
            config_mts = (src_dir / ".vitepress" / "config.mts").read_text(encoding="utf-8")
            for subgroup_label in ("消息与交互", "媒体处理", "中间件", "持久化存储", "平台能力"):
                self.assertIn(f'"text": "{subgroup_label}"', config_mts)
            self.assertNotIn('"group":', config_mts)
            self.assertFalse(any("architecture-audit" in route for route in summary.routes))
            self.assertFalse(any(path.suffix.lower() == ".pdf" for path in src_dir.rglob("*")))


if __name__ == "__main__":
    unittest.main()
