import ast
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from docs_gen import (  # noqa: E402
    ApiAttribute,
    ApiClass,
    ApiConstant,
    ApiMember,
    ApiModule,
    ApiParameter,
    ApiRaise,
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
    home,
    link_checker,
    markdown,
    metadata,
    pipeline,
    sources,
    vitepress,
)


def _create_fake_theme(
    theme_root: Path,
    *,
    with_lockfile: bool = False,
    dependencies: dict[str, str] | None = None,
) -> None:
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
        "dependencies": dict(dependencies)
        if dependencies is not None
        else {"akari-ui-components": "^0.3.4", "vitepress": "2.0.0-alpha.21", "vue": "^3.5.48"},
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
            "home_component": "DocsHome",
        },
    }
    (theme_root / "docs-theme.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if with_lockfile:
        (theme_root / "package.json").write_text('{"name":"theme","private":true}\n', encoding="utf-8")
        (theme_root / "package-lock.json").write_text('{"lockfileVersion":3}\n', encoding="utf-8")


def _populate_fake_node_modules(
    modules_dir: Path,
    packages: tuple[str, ...] = ("akari-ui-components", "vitepress", "vue"),
) -> Path:
    vp_script = modules_dir / "vitepress" / "bin" / "vitepress.js"
    vp_script.parent.mkdir(parents=True, exist_ok=True)
    vp_script.write_text("// fake vitepress\n", encoding="utf-8")
    for pkg in packages:
        pkg_json = modules_dir / Path(*pkg.split("/")) / "package.json"
        pkg_json.parent.mkdir(parents=True, exist_ok=True)
        pkg_json.write_text(json.dumps({"name": pkg, "version": "1.0.0"}) + "\n", encoding="utf-8")
    return vp_script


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

- [在线文档](https://teahouse-studios.github.io/qq-botpy-sdk/)
- [迁移指南](MIGRATION.md#环境要求)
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
        "# 安装\n\n"
        "当前版本为 {{sdk.version_tag}}（版本号 {{sdk.version}}），要求 Python {{sdk.python_min}} 及以上版本。"
        ' <DocHint label="版本要求" kind="detail" '
        'text="约束为 {{sdk.requires_python}}，占位符示例 `{{sdk.version}}`。" />\n\n'
        "行内代码 `{{sdk.version}}` 保持原样，完成后参见[快速开始](quickstart.md)。\n\n"
        "```markdown\n"
        "{{sdk.version}}\n"
        "```\n",
        encoding="utf-8",
    )
    (docs_dir / "getting-started" / "quickstart.md").write_text(
        """# 快速开始

本文说明最小可运行机器人。

查看[安装](installation.md)、[发送消息](../messaging/sending-messages.md#回复文本)与[中间件](../middleware/pipeline.md)。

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
        "# 文档说明\n\n完整文档请访问 [在线文档](https://teahouse-studios.github.io/qq-botpy-sdk/)。\n",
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
        self.assertIn("docs/README.md", site_cfg.excluded_doc_filenames)
        self.assertEqual(
            [cat.key for cat in site_cfg.categories],
            ["getting-started", "messaging", "framework", "production", "api", "reference"],
        )
        self.assertEqual(
            [cat.text for cat in site_cfg.categories],
            ["起步", "消息收发", "功能扩展", "生产部署", "API 参考", "参考资料"],
        )
        categories_by_key = {cat.key: cat for cat in site_cfg.categories}
        self.assertEqual([grp.key for grp in categories_by_key["messaging"].groups], ["messaging", "media"])
        self.assertEqual([grp.text for grp in categories_by_key["messaging"].groups], ["消息处理", "媒体处理"])
        self.assertEqual(
            [grp.key for grp in categories_by_key["framework"].groups],
            ["middleware", "storage", "features"],
        )
        self.assertEqual(
            [grp.text for grp in categories_by_key["framework"].groups],
            ["中间件", "持久化存储", "平台功能"],
        )
        self.assertEqual(
            [grp.key for grp in categories_by_key["api"].groups],
            ["core", "protocol", "middleware", "storage", "ext", "types"],
        )
        self.assertEqual(
            [grp.text for grp in categories_by_key["api"].groups],
            ["核心客户端", "协议层", "中间件", "持久化存储", "扩展工具", "类型定义"],
        )
        for cat in site_cfg.categories:
            self.assertNotIn("与", cat.text)
            for grp in cat.groups:
                self.assertNotIn("与", grp.text)
        for section in site_cfg.api_sections:
            self.assertNotIn("与", section.title)
        self.assertTrue(categories_by_key["api"].collapsed)
        self.assertTrue(all(grp.collapsed for grp in categories_by_key["api"].groups))
        self.assertEqual(len(site_cfg.curated_pages), 30)
        self.assertFalse(
            any(
                page.source_rel == "docs/README.md" or page.dest_rel == "reference/doc-index.md"
                for page in site_cfg.curated_pages
            )
        )
        self.assertEqual(site_cfg.curated_pages[0].dest_rel, "getting-started/installation.md")
        self.assertEqual(site_cfg.curated_pages[1].dest_rel, "getting-started/quickstart.md")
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
            for doc_hint_icon in ("info", "lightbulb", "rule", "error", "keyboard_arrow_down"):
                self.assertIn(f"/{doc_hint_icon}", registered)
        theme_root = REPO_ROOT / "vendor" / "akari-bot-docs-template"
        theme_dir = theme_root / "docs" / ".vitepress" / "theme"
        if (theme_root / "docs-theme.json").is_file() and (theme_dir / "index.ts").is_file():
            theme_spec = vitepress.load_theme_spec(theme_root)
            index_ts = (theme_dir / "index.ts").read_text(encoding="utf-8")
            self.assertEqual(theme_spec.config.get("home_component"), "DocsHome")
            self.assertIn('app.component("DocHint", DocHint)', index_ts)
            self.assertIn('app.component("SearchDock", SearchDock)', index_ts)
            self.assertIn('app.component("NoticeBox", NoticeBox)', index_ts)
            self.assertIn("./components/content/DocsHome.vue", index_ts)
            self.assertIn('if (DocsHome) app.component("DocsHome", DocsHome)', index_ts)
            self.assertFalse((theme_dir / "components" / "content" / "DocsHome.vue").exists())
            has_local_dochint = (theme_dir / "components" / "content" / "DocHint.vue").is_file()
            has_ui_lib = "akari-ui-components" in theme_spec.dependencies
            self.assertTrue(has_local_dochint or has_ui_lib)
            if has_ui_lib:
                self.assertIn("akari-ui-components/primitives", index_ts)
                self.assertIn('app.component("AkariFluidWall", FluidWall)', index_ts)
                vite_ts = (theme_dir / "vite.ts").read_text(encoding="utf-8")
                self.assertIn('noExternal: ["akari-ui-components"]', vite_ts)
            doc_toc_vue = (theme_dir / "components" / "content" / "DocToc.vue").read_text(encoding="utf-8")
            doc_fabs_vue = (theme_dir / "components" / "content" / "DocFabs.vue").read_text(encoding="utf-8")
            self.assertIn("frontmatter.value.toc !== false", doc_toc_vue)
            self.assertIn("frontmatter.value.outline !== false", doc_toc_vue)
            self.assertIn("frontmatter.value.toc !== false", doc_fabs_vue)
            self.assertIn("frontmatter.value.outline !== false", doc_fabs_vue)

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

            variables = metadata.build_template_variables(meta)
            self.assertEqual(variables["sdk.name"], "qq-botpy-sdk")
            self.assertEqual(variables["sdk.version"], "2.9.0")
            self.assertEqual(variables["sdk.version_tag"], "v2.9.0")
            self.assertEqual(variables["sdk.requires_python"], ">=3.10,<4.0")
            self.assertEqual(variables["sdk.python_min"], "3.10")
            self.assertEqual(variables["sdk.pypi_url"], "https://pypi.org/project/qq-botpy-sdk/")

            reordered_meta = ProjectMetadata(
                name="qq-botpy-sdk",
                version="9.8.7",
                description="desc",
                requires_python="<4.0,>=3.11",
                dependencies=(),
                repository_url="https://github.com/Teahouse-Studios/qq-botpy-sdk",
                issues_url="https://github.com/Teahouse-Studios/qq-botpy-sdk/issues",
            )
            self.assertEqual(metadata.build_template_variables(reordered_meta)["sdk.python_min"], "3.11")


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
            self.assertIn("examples/README.md", source_rels)
            self.assertIn("docs/extra-notes.md", source_rels)
            self.assertIn("docs/extra/nested-notes.md", source_rels)
            self.assertNotIn("docs/README.md", source_rels)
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
        linked = markdown.clean_docstring_inline(
            "抛出 :class:`~botpy.protocol.BadRequestError` 并调用 :meth:`send`。",
            symbol_routes={"BadRequestError": "/api/badrequesterror"},
        )
        self.assertIn("[`BadRequestError`](/api/badrequesterror)", linked)
        self.assertIn("`send`", linked)
        self.assertNotIn(":class:", linked)
        self.assertNotIn(":meth:", linked)

        self.assertEqual(
            markdown.join_wrapped_lines(["的帧中", "携带 ``suggest_prompt``。"]), "的帧中携带 ``suggest_prompt``。"
        )
        self.assertEqual(
            markdown.join_wrapped_lines(["参数包括：", "（`a`、", "`b`）", "与", "English", "words。"]),
            "参数包括：（`a`、`b`）与 English words。",
        )
        multiline_body = markdown.clean_docstring_body(
            "第一行在中文词组\n继续拼接，\n第二行衔接 ``code``\n与后续文本。\n\n- 列表项第一行\n  继续说明。\n"
        )
        self.assertIn("第一行在中文词组继续拼接，第二行衔接 `code` 与后续文本。", multiline_body)
        self.assertIn("- 列表项第一行继续说明。", multiline_body)

    def test_expand_template_variables_skips_code_and_comments(self):
        variables = {
            "sdk.name": "qq-botpy-sdk",
            "sdk.version": "9.8.7",
            "sdk.version_tag": "v9.8.7",
            "sdk.requires_python": ">=3.11,<4.0",
            "sdk.python_min": "3.11",
            "sdk.pypi_url": "https://pypi.org/project/qq-botpy-sdk/",
        }
        raw = (
            "# 安装 {{sdk.version_tag}}\n\n"
            "当前版本为 {{ sdk.version }}，要求 Python {{sdk.python_min}}（{{sdk.requires_python}}），"
            "发布页参见 [PyPI]({{sdk.pypi_url}})。\n"
            '<DocHint label="版本" kind="detail" '
            'text="版本 {{sdk.version_tag}}，原始写法 `{{sdk.version_tag}}`。" />\n'
            '<NoticeBox type="info">\n\n包名 {{sdk.name}}，未知变量 {{unknown.token}}。\n\n</NoticeBox>\n'
            "行内代码 `{{sdk.version}}` 与双反引号 ``{{sdk.requires_python}}`` 保持原样。\n"
            "<!-- 注释中的 {{sdk.version}} 保持原样 -->\n"
            "```python\n"
            'VERSION = "{{sdk.version}}"\n'
            "```\n"
            "~~~~markdown\n"
            "```text\n"
            "{{sdk.version_tag}}\n"
            "```\n"
            "~~~~\n"
        )
        expanded = markdown.expand_template_variables(raw, variables)
        self.assertIn("# 安装 v9.8.7", expanded)
        self.assertIn("当前版本为 9.8.7，要求 Python 3.11（>=3.11,<4.0）", expanded)
        self.assertIn("[PyPI](https://pypi.org/project/qq-botpy-sdk/)", expanded)
        self.assertIn('text="版本 v9.8.7，原始写法 `{{sdk.version_tag}}`。"', expanded)
        self.assertIn("包名 qq-botpy-sdk，未知变量 {{unknown.token}}。", expanded)
        self.assertIn("行内代码 `{{sdk.version}}` 与双反引号 ``{{sdk.requires_python}}`` 保持原样。", expanded)
        self.assertIn("<!-- 注释中的 {{sdk.version}} 保持原样 -->", expanded)
        self.assertIn('VERSION = "{{sdk.version}}"', expanded)
        self.assertIn("{{sdk.version_tag}}\n```", expanded)

    def test_rewrite_markdown_links_in_memory(self):
        repo_root = Path("/virtual/repo").resolve()
        source_path = (repo_root / "docs" / "getting-started" / "quickstart.md").resolve()
        route_map = {
            (repo_root / "docs" / "getting-started" / "installation.md").resolve(): "/getting-started/installation",
            (repo_root / "docs" / "getting-started" / "configuration.md").resolve(): "/getting-started/configuration",
            (repo_root / "docs" / "messaging" / "sending-messages.md").resolve(): "/messaging/sending-messages",
            (repo_root / "MIGRATION.md").resolve(): "/reference/migration",
        }
        image_map = {(repo_root / "docs" / "img" / "a.png").resolve(): "/assets/img/a.png"}
        license_path = (repo_root / "LICENSE").resolve()

        raw = (
            "参见[安装](installation.md)、[发消息](../messaging/sending-messages.md#回复文本)、"
            "[配置](configuration.md)、[迁移](../../MIGRATION.md#env)、"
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
        self.assertIn("[配置](/getting-started/configuration)", rewritten)
        self.assertIn("[迁移](/reference/migration#env)", rewritten)
        self.assertIn("![图](/assets/img/a.png)", rewritten)
        self.assertIn("[许可](https://github.com/Teahouse-Studios/qq-botpy-sdk/blob/master/LICENSE)", rewritten)
        self.assertIn("[查询](?tab=1)", rewritten)
        self.assertIn("`[不改](missing.md)`", rewritten)

    def test_rewrite_dochint_links_and_skip_code_or_comments(self):
        repo_root = Path("/virtual/repo").resolve()
        source_path = (repo_root / "docs" / "getting-started" / "quickstart.md").resolve()
        route_map = {
            (repo_root / "docs" / "getting-started" / "installation.md").resolve(): "/getting-started/installation",
            (repo_root / "docs" / "getting-started" / "configuration.md").resolve(): "/getting-started/configuration",
            (repo_root / "docs" / "messaging" / "sending-messages.md").resolve(): "/messaging/sending-messages",
            (repo_root / "MIGRATION.md").resolve(): "/reference/migration",
        }
        image_map = {(repo_root / "docs" / "img" / "a.png").resolve(): "/assets/img/a.png"}
        license_path = (repo_root / "LICENSE").resolve()

        raw = (
            "正文外链接 [保持原样](installation.md)。\n"
            '<DocHint label="详情" kind="detail" text="参见 [安装](installation.md)、'
            "[`Client`](../messaging/sending-messages.md#回复文本)、"
            "[迁移](../../MIGRATION.md#env) 与 [许可](../../LICENSE)。\\n"
            '行内代码 `[忽略](installation.md)` 保持原样。" />\n'
            '<DocHint label="单引号" kind="tip" text=\'默认值 "auto"，参见 [配置](configuration.md)。\' />\n'
            "<DocHint\n"
            '  label="多行"\n'
            "  title=\"text='[不改](installation.md)'\"\n"
            '  text="跨行参见 [发消息](../messaging/sending-messages.md)"\n'
            "/>\n"
            '| 字段 | 说明 <DocHint label="表格" kind="rule" '
            'text="支持 `a \\| b`，参见 [安装](installation.md)。" /> |\n'
            '行内代码 `<DocHint text="忽略 [安装](installation.md)" />`\n'
            '<!-- <DocHint text="注释忽略 [安装](installation.md)" /> -->\n'
            '```markdown\n<DocHint text="代码块忽略 [安装](installation.md)" />\n```\n'
            '~~~~markdown\n```text\n<DocHint text="嵌套围栏忽略 [安装](installation.md)" />\n```\n~~~~\n'
        )
        only_hints = markdown.rewrite_dochint_links(
            raw,
            source_path,
            repo_root,
            route_map,
            image_map,
            "https://github.com/Teahouse-Studios/qq-botpy-sdk",
            path_exists=lambda path: path == license_path,
            path_is_dir=lambda _path: False,
        )
        self.assertIn("正文外链接 [保持原样](installation.md)。", only_hints)
        self.assertIn("参见 [安装](/getting-started/installation)", only_hints)
        self.assertIn("[`Client`](/messaging/sending-messages#回复文本)", only_hints)
        self.assertIn("[迁移](/reference/migration#env)", only_hints)
        self.assertIn("[许可](https://github.com/Teahouse-Studios/qq-botpy-sdk/blob/master/LICENSE)", only_hints)
        self.assertIn("`[忽略](installation.md)`", only_hints)
        self.assertIn("text='默认值 \"auto\"，参见 [配置](/getting-started/configuration)。'", only_hints)
        self.assertIn("title=\"text='[不改](installation.md)'\"", only_hints)
        self.assertIn('text="跨行参见 [发消息](/messaging/sending-messages)"', only_hints)
        self.assertIn("支持 `a \\| b`，参见 [安装](/getting-started/installation)。", only_hints)
        self.assertIn('`<DocHint text="忽略 [安装](installation.md)" />`', only_hints)
        self.assertIn('<!-- <DocHint text="注释忽略 [安装](installation.md)" /> -->', only_hints)
        self.assertIn('<DocHint text="代码块忽略 [安装](installation.md)" />', only_hints)
        self.assertIn('<DocHint text="嵌套围栏忽略 [安装](installation.md)" />', only_hints)

        combined = markdown.rewrite_markdown_links(
            "正文 [`Client`](installation.md)。\n"
            '<DocHint label="提示" kind="tip">插槽 [发消息](../messaging/sending-messages.md)</DocHint>\n'
            '<NoticeBox type="warning">\n\n警告 [配置](configuration.md)。\n\n</NoticeBox>\n'
            "<!-- [注释忽略](installation.md) -->\n"
            '<DocHint label="细节" kind="detail" text="属性 [安装](installation.md)" />\n',
            source_path,
            repo_root,
            route_map,
            image_map,
            "https://github.com/Teahouse-Studios/qq-botpy-sdk",
        )
        self.assertIn("正文 [`Client`](/getting-started/installation)。", combined)
        self.assertIn('<DocHint label="提示" kind="tip">插槽 [发消息](/messaging/sending-messages)</DocHint>', combined)
        self.assertIn("警告 [配置](/getting-started/configuration)。", combined)
        self.assertIn("<!-- [注释忽略](installation.md) -->", combined)
        self.assertIn('text="属性 [安装](/getting-started/installation)"', combined)

    def test_escape_vue_prose_preserves_dochint_and_noticebox(self):
        hint_sample = (
            '说明 <Client> 与 {{var}}。 <DocHint label="细节" kind="detail" text="默认 {\'a\': 1}、{{x}} 与 `<T>`。" />'
        )
        escaped_hint = markdown.escape_vue_prose(hint_sample)
        self.assertEqual(
            escaped_hint,
            "说明 &lt;Client&gt; 与 &#123;&#123;var&#125;&#125;。 "
            '<DocHint label="细节" kind="detail" text="默认 {\'a\': 1}、{{x}} 与 `<T>`。" />',
        )

        slot_sample = '<DocHint label="提示" kind="tip">使用 `code`、<Client> 与 {{var}}</DocHint>'
        self.assertEqual(
            markdown.escape_vue_prose(slot_sample),
            '<DocHint label="提示" kind="tip">使用 `code`、&lt;Client&gt; 与 &#123;&#123;var&#125;&#125;</DocHint>',
        )

        notice_sample = '<NoticeBox type="warning" title="警告">禁止 <raw> 与 {{val}}，使用 `safe`。</NoticeBox>'
        self.assertEqual(
            markdown.escape_vue_prose(notice_sample),
            '<NoticeBox type="warning" title="警告">'
            "禁止 &lt;raw&gt; 与 &#123;&#123;val&#125;&#125;，使用 `safe`。"
            "</NoticeBox>",
        )

    def test_strip_doc_hints_from_headings_and_description(self):
        doc = (
            '# 发送消息 <DocHint label="标题提示" kind="detail" text="不应进入标题。" />\n\n'
            '<NoticeBox type="warning">\n\n'
            "警告框内容不应成为页面摘要。\n\n"
            "</NoticeBox>\n\n"
            '使用 `message.reply()` 回复消息。 <DocHint label="上限" kind="limit" text="最多回复 5 次。" /> '
            '<DocHint label="细节" kind="detail">插槽内容</DocHint>\n\n'
            "## 二级标题 <DocHint\n"
            '  label="跨行"\n'
            '  text="同样剥离"\n'
            "/>\n"
        )
        title, desc = markdown.extract_heading_and_description(doc, "fallback")
        self.assertEqual(title, "发送消息")
        self.assertEqual(desc, "使用 message.reply() 回复消息。")
        headings = markdown.extract_headings(doc)
        self.assertIn("发送消息", headings)
        self.assertIn("二级标题", headings)
        self.assertFalse(any("dochint" in item for item in headings))

        inline_doc = "# 组件语法\n\n本文说明 `<DocHint />` 的写法。\n"
        _, inline_desc = markdown.extract_heading_and_description(inline_doc, "fallback")
        self.assertEqual(inline_desc, "本文说明 <DocHint /> 的写法。")

    def test_docs_home_page_json_order_assets_and_icons(self):
        meta = ProjectMetadata(
            name="qq-botpy-sdk",
            version="2.9.0",
            description="desc",
            requires_python=">=3.10",
            dependencies=("httpx>=0.28.1,<1",),
            repository_url="https://github.com/Teahouse-Studios/qq-botpy-sdk",
            issues_url="https://github.com/Teahouse-Studios/qq-botpy-sdk/issues",
        )
        all_routes = {
            "/",
            "/getting-started/installation",
            "/getting-started/quickstart",
            "/getting-started/configuration",
            "/messaging/receiving-events",
            "/middleware/pipeline",
            "/features/group-management",
            "/production/gateway",
            "/production/error-handling",
            "/api/",
            "/reference/local-testing",
            "/reference/migration",
            "/reference/examples",
        }
        page = home.render_home_page(
            meta,
            config.default_site_config(),
            guide_page_count=31,
            api_page_count=393,
            api_module_count=82,
            available_routes=all_routes,
        )
        self.assertEqual(page.dest_rel, "index.md")
        self.assertEqual(page.route, "/")
        self.assertIn("<DocsHome />", page.content)
        self.assertIn("toc: false", page.content)
        self.assertIn("outline: false", page.content)
        self.assertNotIn("pip install", page.content)
        self.assertNotIn("img.shields.io", page.content)
        self.assertNotIn("从这里开始", page.content)
        self.assertNotIn("阅读路径", page.content)
        self.assertNotIn("首次使用", page.content)
        self.assertNotIn("深入开发", page.content)

        home_line = next(line for line in page.content.splitlines() if line.startswith("home: "))
        data = json.loads(json.loads(home_line[len("home: ") :]))
        self.assertNotIn("actions", data)
        self.assertNotIn("roles", data)
        self.assertNotIn("start", data["sections"])
        self.assertEqual(data["topics"][0]["href"], "/getting-started/installation")
        self.assertEqual(data["topics"][-1]["href"], "/api/")
        self.assertEqual([stat["value"] for stat in data["stats"]], ["v2.9.0", "31", "393", "82"])
        self.assertEqual(data["sections"]["searchPlaceholder"], "搜索文档")
        self.assertEqual(data["sections"]["topics"]["title"], "按主题浏览")
        self.assertEqual(data["sections"]["contributeLabel"], "参与贡献")
        self.assertEqual(
            [topic["title"] for topic in data["topics"]],
            ["起步指南", "消息收发", "中间件", "平台功能", "生产部署", "API 参考"],
        )
        self.assertEqual([card["title"] for card in data["contribute"]["cards"]], ["参与贡献", "本机开发"])
        for topic in data["topics"]:
            self.assertNotIn("与", topic["title"])
        for card in data["contribute"]["cards"]:
            self.assertNotIn("与测试", card["title"])
            self.assertNotIn("与开发", card["title"])
            for link in card["links"]:
                self.assertNotIn("与", link["label"])

        assets = home.build_home_assets()
        for svg_content in assets.values():
            self.assertNotIn("与", svg_content)
        theme_files = home.build_home_theme_files()
        self.assertIn("components/content/DocsHome.vue", theme_files)
        rendered_home_vue = home.render_home_component()
        docs_home_vue = theme_files["components/content/DocsHome.vue"]
        self.assertEqual(docs_home_vue, rendered_home_vue)
        self.assertIn('data-akari-media="managed"', rendered_home_vue)
        self.assertIn('<div v-if="home" class="akari-home" data-akari-media="managed">', rendered_home_vue)
        template_match = re.search(r"<template>\s*(.*?)\s*</template>", rendered_home_vue, re.DOTALL)
        self.assertIsNotNone(template_match)
        assert template_match is not None
        template_html = template_match.group(1)
        self.assertTrue(template_html.startswith('<div v-if="home" class="akari-home" data-akari-media="managed">'))
        self.assertTrue(template_html.endswith("</div>"))
        self.assertGreaterEqual(template_html.count("<img"), 3)
        topic_image_rule = re.search(r"\.akari-home__topic-image\s*\{([^}]*)\}", rendered_home_vue)
        self.assertIsNotNone(topic_image_rule)
        assert topic_image_rule is not None
        self.assertIn("margin: 0;", topic_image_rule.group(1))
        self.assertIn("border-radius: 0;", topic_image_rule.group(1))
        prose_css = (
            REPO_ROOT / "vendor" / "akari-bot-docs-template" / "docs" / ".vitepress" / "theme" / "styles" / "prose.css"
        )
        if prose_css.is_file():
            prose_text = prose_css.read_text(encoding="utf-8")
            self.assertIn(
                '.akari-prose img:not([data-akari-media="managed"], [data-akari-media="managed"] img,',
                prose_text,
            )
        self.assertNotIn("akari-home__actions", docs_home_vue)
        self.assertNotIn("HomeAction", docs_home_vue)
        self.assertNotIn("home.actions", docs_home_vue)
        self.assertNotIn("HomeRole", docs_home_vue)
        self.assertNotIn("home.roles", docs_home_vue)
        self.assertNotIn("sections.start", docs_home_vue)
        self.assertNotIn("akari-home-start", docs_home_vue)
        self.assertNotIn("akari-home__roles", docs_home_vue)
        self.assertNotIn("akari-home__role", docs_home_vue)
        self.assertNotIn("akari-home__step-badge", docs_home_vue)
        self.assertNotIn("从这里开始", docs_home_vue)
        self.assertNotIn("首次使用", docs_home_vue)
        self.assertNotIn("深入开发", docs_home_vue)
        self.assertNotIn("<m3e-button", docs_home_vue)
        self.assertIn("<SearchDock", docs_home_vue)
        self.assertIn('variant="aurora"', docs_home_vue)
        self.assertIn('texture="none"', docs_home_vue)
        self.assertIn(':grid="0"', docs_home_vue)
        self.assertNotIn('variant="silk"', docs_home_vue)
        self.assertNotIn('variant="mesh"', docs_home_vue)
        self.assertNotIn("akari-fluid-wall__grid", docs_home_vue)
        routes, referenced_assets = home.collect_home_targets(data)
        self.assertTrue(routes.issubset(all_routes))
        self.assertTrue(referenced_assets.issubset({f"/{key}" for key in assets}))
        self.assertEqual(
            home.collect_home_icons({}),
            frozenset({"arrow_forward", "open_in_new", "description", "code", "article"}),
        )

        icons_ts = REPO_ROOT / "vendor" / "akari-bot-docs-template" / "docs" / ".vitepress" / "theme" / "icons.ts"
        if icons_ts.is_file():
            registered = icons_ts.read_text(encoding="utf-8")
            for icon_name in home.collect_home_icons(data):
                self.assertIn(f"/{icon_name}", registered)

        filtered = home.build_home_data(meta, available_routes={"/api/"})
        self.assertNotIn("actions", filtered)
        self.assertNotIn("roles", filtered)
        self.assertNotIn("start", filtered["sections"])
        self.assertEqual([item["href"] for item in filtered["topics"]], ["/api/"])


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

    def test_validate_pages_checks_home_frontmatter_json_links_and_assets(self):
        payload = json.dumps(
            {
                "topics": [
                    {"href": "/api/", "image": "/home/ok.svg"},
                    {"href": "/api/", "image": "/home/missing.svg"},
                ],
                "contribute": {
                    "cards": [
                        {
                            "logo": "/home/ok.svg",
                            "links": [
                                {"label": "ok", "href": "/getting-started/installation"},
                                {"label": "bad", "href": "/missing-route"},
                            ],
                        }
                    ]
                },
            },
            ensure_ascii=False,
        )
        pages = [
            RenderedPage(
                dest_rel="index.md",
                route="/",
                title="首页",
                description="",
                category="",
                content=f"---\nhome: {json.dumps(payload, ensure_ascii=False)}\n---\n\n<DocsHome />\n",
                headings=frozenset(),
            ),
            RenderedPage(
                dest_rel="getting-started/installation.md",
                route="/getting-started/installation",
                title="安装",
                description="",
                category="getting-started",
                content="# 安装\n",
                headings=frozenset({"安装"}),
            ),
            RenderedPage(
                dest_rel="api/index.md",
                route="/api/",
                title="API 导出索引",
                description="",
                category="api",
                content="# API 导出索引\n",
                headings=frozenset({"api-导出索引"}),
            ),
        ]
        issues = link_checker.validate_pages(pages, asset_paths={"/home/ok.svg"}, base="/")
        self.assertEqual([issue.target for issue in issues], ["/home/missing.svg", "/missing-route"])

    def test_validate_pages_checks_dochint_attributes_and_slots(self):
        pages = [
            RenderedPage(
                dest_rel="getting-started/quickstart.md",
                route="/getting-started/quickstart",
                title="快速开始",
                description="",
                category="getting-started",
                content=(
                    "# 快速开始\n\n"
                    "## 安装\n\n"
                    '有效角标 <DocHint label="细节" kind="detail" '
                    'text="参见 [`安装`](/getting-started/installation#步骤) 与 `[忽略](/nope)`。" />\n'
                    '断链角标 <DocHint label="规则" kind="rule" '
                    'text="无效路由 [缺页](/getting-started/missing) 与 '
                    '[坏锚点](/getting-started/installation#无此节)。" />\n'
                    "<DocHint\n"
                    '  label="跨行"\n'
                    '  text="相对断链 [缺页](../missing.md)\n页内坏锚点 [跳](#不存在)"\n'
                    "/>\n"
                    '<DocHint label="插槽" kind="tip">插槽 [断链](/slot-missing)</DocHint>\n'
                    '<NoticeBox type="warning">\n\n警告框 [坏链](/notice-missing)\n\n</NoticeBox>\n'
                    '行内 `<DocHint text="[忽略](/code-missing)" />`\n'
                    '<!-- <DocHint text="[注释忽略](/comment-missing)" /> -->\n'
                    "```markdown\n"
                    '<DocHint text="[代码块忽略](/fence-missing)" />\n'
                    "```\n"
                ),
                headings=frozenset({"快速开始", "安装"}),
            ),
            RenderedPage(
                dest_rel="getting-started/installation.md",
                route="/getting-started/installation",
                title="安装",
                description="",
                category="getting-started",
                content="# 安装\n\n## 步骤\n",
                headings=frozenset({"安装", "步骤"}),
            ),
        ]
        issues = link_checker.validate_pages(pages, base="/qq-botpy-sdk/")
        self.assertEqual(
            [(item.lineno, item.target) for item in issues],
            [
                (6, "/getting-started/missing"),
                (6, "/getting-started/installation#无此节"),
                (9, "../missing.md"),
                (10, "#不存在"),
                (12, "/slot-missing"),
                (15, "/notice-missing"),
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

    def test_api_extractor_parses_sphinx_docstrings_attributes_and_reexports(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_root = Path(tmp) / "repo"
            (repo_root / "botpy" / "protocol").mkdir(parents=True, exist_ok=True)
            (repo_root / "botpy" / "__init__.py").write_text(
                '_LAZY_EXPORTS = {"Client": (".client", "Client")}\n__all__ = tuple(sorted(_LAZY_EXPORTS.keys()))\n',
                encoding="utf-8",
            )
            (repo_root / "botpy" / "client.py").write_text(
                '''"""客户端核心入口。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class MediaConfig:
    """媒体分组配置。"""

    max_size: int = 1024  # 最大字节数。


class Client:
    """机器人客户端。"""

    def __init__(self, timeout: float = 5.0) -> None:
        """初始化客户端。

        :param timeout: 请求超时时间（秒）。
        :raises ValueError: 超时为负数时抛出。
        """

    async def send(self, target: str, content: str = "") -> dict:
        """发送消息。

        :param target: 目标会话标识。
        :param content: 消息文本，
            继续说明并支持 ``markdown``。
        :return: 开放平台返回的
            响应字典。
        :raises RuntimeError: 通道未就绪时抛出。
        """
        return {}
''',
                encoding="utf-8",
            )

            modules = api_extractor.extract_api_modules(repo_root, config.default_site_config())
            self.assertEqual([mod.module_name for mod in modules], ["botpy.client"])
            classes = {cls.name: cls for cls in modules[0].classes}
            self.assertEqual(classes["Client"].import_paths, ("botpy", "botpy.client"))
            self.assertEqual(classes["MediaConfig"].attributes[0].name, "max_size")
            self.assertEqual(classes["MediaConfig"].attributes[0].default, "1024")
            self.assertEqual(classes["MediaConfig"].attributes[0].description, "最大字节数。")

            methods = {item.name: item for item in classes["Client"].methods}
            self.assertEqual(methods["__init__"].parameters[0].name, "timeout")
            self.assertEqual(methods["__init__"].parameters[0].description, "请求超时时间（秒）。")
            self.assertEqual(methods["__init__"].raises[0].exception, "ValueError")
            self.assertEqual(methods["send"].parameters[1].description, "消息文本，继续说明并支持 ``markdown``。")
            self.assertEqual(methods["send"].return_type, "dict")
            self.assertEqual(methods["send"].return_description, "开放平台返回的响应字典。")
            self.assertEqual(methods["send"].raises[0].exception, "RuntimeError")

    def test_api_renderer_renders_single_page_per_api_with_disambiguation_and_sphinx_parsing(self):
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
        core_module = ApiModule(
            module_name="botpy.client",
            relative_path="botpy/client.py",
            section="core",
            summary="核心入口，支持 <Client> 与 {{placeholder}}。",
            classes=(
                ApiClass(
                    name="Client",
                    bases=("BaseClient",),
                    summary="处理 ``on_ready`` 与 <raw> 事件。",
                    methods=(
                        ApiMember(
                            "__init__",
                            "def __init__(self, timeout: float = 5.0) -> None",
                            "初始化客户端。",
                            parameters=(ApiParameter("timeout", "float", "5.0", "超时秒数。"),),
                            raises=(ApiRaise("ValueError", "超时小于 0 时抛出。"),),
                        ),
                        ApiMember(
                            "start",
                            "async def start(self, appid: str) -> dict",
                            "启动连接并抛出 :class:`~botpy.protocol.BadRequestError`。",
                            parameters=(ApiParameter("appid", "str", "", "机器人应用编号。"),),
                            return_type="dict",
                            return_description="握手结果字典。",
                            raises=(ApiRaise("BadRequestError", "鉴权参数无效时抛出。"),),
                        ),
                    ),
                    attributes=(ApiAttribute("timeout", "float", "5.0", "默认超时时间。"),),
                    import_paths=("botpy", "botpy.client"),
                ),
                ApiClass(
                    name="Message",
                    bases=(),
                    summary="核心消息对象。",
                    methods=(),
                    import_paths=("botpy.client",),
                ),
            ),
            functions=(
                ApiMember(
                    "create_client",
                    "def create_client(timeout: float = 5.0) -> Client",
                    "构造客户端。",
                    parameters=(ApiParameter("timeout", "float", "5.0", "超时时间。"),),
                    return_type="Client",
                    return_description="新建的客户端实例。",
                    kind="function",
                ),
            ),
            constants=(ApiConstant("DEFAULT_TIMEOUT", "float", "5.0", "默认请求超时时间。"),),
            symbol_imports={"create_client": ("botpy", "botpy.client")},
        )
        types_module = ApiModule(
            module_name="botpy.types.message",
            relative_path="botpy/types/message.py",
            section="types",
            summary="消息类型定义。",
            classes=(
                ApiClass(
                    name="Message",
                    bases=("TypedDict",),
                    summary="开放平台消息结构。",
                    methods=(),
                    attributes=(ApiAttribute("content", "str", "", "文本正文。"),),
                    import_paths=("botpy.types.message",),
                ),
            ),
            functions=(),
        )
        protocol_module = ApiModule(
            module_name="botpy.protocol.errors",
            relative_path="botpy/protocol/errors.py",
            section="protocol",
            summary="协议异常。",
            classes=(
                ApiClass(
                    name="BadRequestError",
                    bases=("RuntimeError",),
                    summary="请求参数错误。",
                    methods=(),
                    import_paths=("botpy.protocol", "botpy.protocol.errors"),
                ),
            ),
            functions=(),
        )

        pages = api_renderer.render_api_pages(meta, [core_module, types_module, protocol_module], site_cfg)
        by_route = {page.route: page for page in pages}
        self.assertIn("/api/", by_route)
        self.assertIn("/api/client", by_route)
        self.assertIn("/api/message", by_route)
        self.assertIn("/api/types-message-message", by_route)
        self.assertIn("/api/badrequesterror", by_route)
        self.assertIn("/api/create-client", by_route)
        self.assertIn("/api/core-constants", by_route)
        self.assertNotIn("/api/core", by_route)
        self.assertNotIn("/api/protocol", by_route)

        index_page = by_route["/api/"]
        self.assertEqual(index_page.group, "")
        self.assertEqual(index_page.title, "API 导出索引")
        self.assertIn("## 运行环境", index_page.content)
        self.assertNotIn("## 版本与环境", index_page.content)
        self.assertIn("[模块常量](/api/core-constants)", index_page.content)
        self.assertNotIn("常量与类型别名", index_page.content)
        self.assertIn("&lt;Client&gt;", index_page.content)
        self.assertIn("&#123;&#123;placeholder&#125;&#125;", index_page.content)
        self.assertIn("[`Client`](/api/client)", index_page.content)
        self.assertIn("[`Message`](/api/types-message-message)", index_page.content)
        self.assertNotIn("](/api/core#", index_page.content)

        client_page = by_route["/api/client"]
        self.assertEqual(client_page.group, "core")
        self.assertIn("outline: [2, 4]", client_page.content)
        self.assertIn("## 属性", client_page.content)
        self.assertNotIn("## 属性与字段", client_page.content)
        self.assertIn("from botpy import Client", client_page.content)
        self.assertIn("`on_ready`", client_page.content)
        self.assertIn("&lt;raw&gt;", client_page.content)
        self.assertIn("[`BadRequestError`](/api/badrequesterror)", client_page.content)
        self.assertIn("- `appid`（`str`）：机器人应用编号。", client_page.content)
        self.assertIn("- `dict`：握手结果字典。", client_page.content)
        self.assertIn("- [`BadRequestError`](/api/badrequesterror)：鉴权参数无效时抛出。", client_page.content)
        self.assertNotIn(":param", client_page.content)
        self.assertNotIn(":class:", client_page.content)

        fn_page = by_route["/api/create-client"]
        self.assertEqual(fn_page.group, "core")
        self.assertIn("from botpy import create_client", fn_page.content)
        self.assertIn("- `timeout`（`float`，默认 `5.0`）：超时时间。", fn_page.content)

        const_page = by_route["/api/core-constants"]
        self.assertEqual(const_page.group, "core")
        self.assertEqual(const_page.title, "模块常量")
        self.assertIn("# 核心客户端 · 模块常量", const_page.content)
        self.assertNotIn("常量与类型别名", const_page.content)
        self.assertIn("DEFAULT_TIMEOUT: float = 5.0", const_page.content)
        self.assertIn("默认请求超时时间。", const_page.content)

        disambiguated_page = by_route["/api/types-message-message"]
        self.assertEqual(disambiguated_page.group, "types")
        self.assertIn('title: "Message · botpy.types.message"', disambiguated_page.content)
        self.assertIn("from botpy.types.message import Message", disambiguated_page.content)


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
            dependencies=("httpx>=0.28.1,<1",),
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
                "api": (
                    {"text": "API 导出索引", "link": "/api/"},
                    {"text": "Client", "link": "/api/client", "group": "core"},
                    {"text": "ApiClient", "link": "/api/apiclient", "group": "protocol"},
                ),
            },
        )

        sidebar = vitepress.build_sidebar_items(site_cfg, bundle.nav_by_category)
        api_cat = next(item for item in sidebar if item.get("text") == "API 参考")
        self.assertTrue(api_cat["collapsed"])
        self.assertEqual(
            api_cat["items"],
            [
                {"text": "API 导出索引", "link": "/api/"},
                {
                    "text": "核心客户端",
                    "collapsed": True,
                    "items": [{"text": "Client", "link": "/api/client"}],
                },
                {
                    "text": "协议层",
                    "collapsed": True,
                    "items": [{"text": "ApiClient", "link": "/api/apiclient"}],
                },
            ],
        )
        messaging_cat = next(item for item in sidebar if item.get("text") == "消息收发")
        self.assertEqual(
            messaging_cat["items"],
            [
                {
                    "text": "消息处理",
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
        framework_cat = next(item for item in sidebar if item.get("text") == "功能扩展")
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

        footer_groups = vitepress.build_footer_links(bundle.nav_by_category, meta)
        self.assertEqual(
            [group["title"] for group in footer_groups],
            ["起步", "生产部署", "参考资料", "开源社区"],
        )

        config_text = vitepress.render_vitepress_config(bundle, theme, site_cfg)
        self.assertIn('"base": "/qq-botpy-sdk/"', config_text)
        self.assertIn('"version": "v2.9.0"', config_text)
        self.assertIn('"httpx>=0.28.1,<1"', config_text)
        self.assertIn('"ignoreDeadLinks": false', config_text)
        self.assertIn('"link": "/messaging/receiving-events"', config_text)
        self.assertIn('"text": "消息处理"', config_text)
        self.assertIn('"text": "媒体处理"', config_text)
        self.assertIn('"title": "参考资料"', config_text)
        self.assertIn('"title": "开源社区"', config_text)
        self.assertNotIn('"group":', config_text)
        self.assertIn("akariMarkdown(md, { remoteImageSize: false })", config_text)
        self.assertIn("transformHtml: akariTransformHtml", config_text)
        self.assertIn("buildEnd: akariBuildEnd({ webp: false })", config_text)
        self.assertIn('akariHead({"storageKey": "qq-botpy-sdk-docs-settings"})', config_text)
        self.assertIn(
            '["link", {"rel": "icon", "type": "image/svg+xml", "href": "/qq-botpy-sdk/logo.svg"}]',
            config_text,
        )
        self.assertNotIn("...[[", config_text)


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
                _populate_fake_node_modules(Path(cwd) / "node_modules")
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

            # 离线模式检测到缺少主题依赖时抛出错误。
            incomplete_modules = tmp_path / "incomplete_modules"
            _populate_fake_node_modules(incomplete_modules, packages=("vitepress", "vue"))
            with self.assertRaises(DocsGenerationError) as missing_ctx:
                builder.ensure_toolchain(
                    work_dir,
                    theme,
                    offline=True,
                    node_modules_dir=incomplete_modules,
                    runner=fake_runner,
                )
            self.assertIn("akari-ui-components", str(missing_ctx.exception))

            # 工作目录的 node_modules 缺少主题依赖或与锁文件摘要不一致时，离线模式拒绝复用。
            stale_work = tmp_path / "stale_work"
            _populate_fake_node_modules(stale_work / "node_modules", packages=("vitepress", "vue"))
            with self.assertRaises(DocsGenerationError) as stale_missing_ctx:
                builder.ensure_toolchain(stale_work, theme, offline=True, runner=fake_runner)
            self.assertIn("akari-ui-components", str(stale_missing_ctx.exception))

            _populate_fake_node_modules(stale_work / "node_modules")
            (stale_work / builder.TOOLCHAIN_STAMP_NAME).write_text(
                json.dumps({"digest": "outdated-digest"}) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(DocsGenerationError) as stale_digest_ctx:
                builder.ensure_toolchain(stale_work, theme, offline=True, runner=fake_runner)
            self.assertIn("锁文件不一致", str(stale_digest_ctx.exception))

            # 工作目录的 node_modules 为符号链接时，在线安装前先解除符号链接再运行 npm ci。
            linked_work = tmp_path / "linked_work"
            linked_work.mkdir()
            (linked_work / "node_modules").symlink_to(incomplete_modules, target_is_directory=True)
            calls.clear()
            rebuilt_bin = builder.ensure_toolchain(linked_work, theme, offline=False, runner=fake_runner)
            self.assertTrue(rebuilt_bin.is_file())
            self.assertFalse((linked_work / "node_modules").is_symlink())
            self.assertFalse((incomplete_modules / "akari-ui-components").exists())
            self.assertTrue(any("ci" in cmd for cmd in calls))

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

    def test_run_vitepress_dev_forwards_args_and_handles_keyboard_interrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vp_bin = tmp_path / "vitepress.js"
            src_dir = tmp_path / "src"
            captured: list[tuple[list[str], Path | None]] = []

            def ok_runner(argv, cwd):
                captured.append((list(argv), cwd))
                return subprocess.CompletedProcess(list(argv), 0, "", "")

            code = builder.run_vitepress_dev(
                vp_bin,
                src_dir,
                tmp_path,
                host="0.0.0.0",
                port=6173,
                runner=ok_runner,
            )
            self.assertEqual(code, 0)
            self.assertEqual(len(captured), 1)
            cmd, cwd = captured[0]
            self.assertEqual(cwd, tmp_path.resolve())
            self.assertEqual(
                cmd[1:],
                [str(vp_bin), "dev", str(src_dir.resolve()), "--host", "0.0.0.0", "--port", "6173"],
            )

            def fail_runner(argv, _cwd):
                return subprocess.CompletedProcess(list(argv), 2, "", "")

            self.assertEqual(builder.run_vitepress_dev(vp_bin, src_dir, tmp_path, runner=fail_runner), 2)

            def interrupt_runner(_argv, _cwd):
                raise KeyboardInterrupt

            self.assertEqual(builder.run_vitepress_dev(vp_bin, src_dir, tmp_path, runner=interrupt_runner), 0)

    def test_run_vitepress_preview_validates_index_links_dist_and_handles_interrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vp_bin = tmp_path / "vitepress.js"
            src_dir = tmp_path / "src"
            (src_dir / ".vitepress").mkdir(parents=True)
            out_dir = tmp_path / "site"

            def noop_runner(argv, _cwd):
                return subprocess.CompletedProcess(list(argv), 0, "", "")

            with self.assertRaises(DocsGenerationError):
                builder.run_vitepress_preview(vp_bin, src_dir, out_dir, tmp_path, runner=noop_runner)

            out_dir.mkdir(parents=True)
            (out_dir / "index.html").write_text("<html></html>", encoding="utf-8")
            observed: list[tuple[list[str], Path | None, bool, Path]] = []

            def inspect_runner(argv, cwd):
                dist_link = src_dir.resolve() / ".vitepress" / "dist"
                observed.append((list(argv), cwd, dist_link.is_symlink(), dist_link.resolve()))
                return subprocess.CompletedProcess(list(argv), 0, "", "")

            code = builder.run_vitepress_preview(
                vp_bin,
                src_dir,
                out_dir,
                tmp_path,
                host="127.0.0.1",
                port=4273,
                base="/qq-botpy-sdk/",
                runner=inspect_runner,
            )
            self.assertEqual(code, 0)
            self.assertEqual(len(observed), 1)
            cmd, cwd, is_link, link_target = observed[0]
            self.assertEqual(cwd, tmp_path.resolve())
            self.assertEqual(
                cmd[1:],
                [str(vp_bin), "preview", str(src_dir.resolve()), "--port", "4273", "--base", "/qq-botpy-sdk/"],
            )
            self.assertNotIn("--outDir", cmd)
            self.assertTrue(is_link)
            self.assertEqual(link_target, out_dir.resolve())
            self.assertFalse((src_dir / ".vitepress" / "dist").exists())

            def interrupt_runner(_argv, _cwd):
                raise KeyboardInterrupt

            self.assertEqual(
                builder.run_vitepress_preview(vp_bin, src_dir, out_dir, tmp_path, runner=interrupt_runner),
                0,
            )
            self.assertFalse((src_dir / ".vitepress" / "dist").exists())

            def fail_runner(argv, _cwd):
                return subprocess.CompletedProcess(list(argv), 3, "", "")

            self.assertEqual(
                builder.run_vitepress_preview(vp_bin, src_dir, out_dir, tmp_path, runner=fail_runner),
                3,
            )
            self.assertFalse((src_dir / ".vitepress" / "dist").exists())

            existing_dist = src_dir / ".vitepress" / "dist"
            existing_dist.mkdir(parents=True)
            with self.assertRaises(DocsGenerationError):
                builder.run_vitepress_preview(vp_bin, src_dir, out_dir, tmp_path, runner=noop_runner)
            self.assertTrue(existing_dist.is_dir())

    def test_dev_site_generates_prepares_toolchain_and_runs_dev(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_root = tmp_path / "repo"
            theme_root = tmp_path / "theme"
            work_dir = tmp_path / "work"
            fake_modules = tmp_path / "node_modules"
            _populate_fake_node_modules(fake_modules)
            _create_sample_repo(repo_root)
            _create_fake_theme(theme_root)
            calls: list[list[str]] = []

            def fake_runner(argv, _cwd):
                cmd = list(argv)
                calls.append(cmd)
                if "--version" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, "v22.14.0\n", "")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            summary, exit_code = builder.dev_site(
                repo_root,
                theme_root,
                work_dir,
                base="/",
                host="127.0.0.1",
                port=5179,
                offline=True,
                node_modules_dir=fake_modules,
                runner=fake_runner,
            )
            self.assertEqual(exit_code, 0)
            self.assertEqual(summary.base, "/")
            config_mts = (work_dir / "src" / ".vitepress" / "config.mts").read_text(encoding="utf-8")
            self.assertIn('"base": "/"', config_mts)
            dev_calls = [cmd for cmd in calls if "dev" in cmd]
            self.assertEqual(len(dev_calls), 1)
            self.assertEqual(
                dev_calls[0][2:],
                ["dev", str((work_dir / "src").resolve()), "--host", "127.0.0.1", "--port", "5179"],
            )

    def test_preview_site_default_build_and_skip_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_root = tmp_path / "repo"
            theme_root = tmp_path / "theme"
            work_dir = tmp_path / "work"
            fake_modules = tmp_path / "node_modules"
            _populate_fake_node_modules(fake_modules)
            _create_sample_repo(repo_root)
            _create_fake_theme(theme_root)
            calls: list[list[str]] = []

            def fake_runner(argv, _cwd):
                cmd = list(argv)
                calls.append(cmd)
                if "--version" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, "v22.14.0\n", "")
                if "build" in cmd:
                    out_idx = cmd.index("--outDir") + 1
                    built_dir = Path(cmd[out_idx])
                    built_dir.mkdir(parents=True, exist_ok=True)
                    (built_dir / "index.html").write_text("<html></html>", encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            summary, out_dir, exit_code = builder.preview_site(
                repo_root,
                theme_root,
                work_dir,
                base="/",
                port=4179,
                offline=True,
                node_modules_dir=fake_modules,
                runner=fake_runner,
            )
            self.assertIsNotNone(summary)
            assert summary is not None
            self.assertEqual(summary.base, "/")
            self.assertEqual(out_dir, (work_dir / "site").resolve())
            self.assertEqual(exit_code, 0)
            build_indices = [idx for idx, cmd in enumerate(calls) if "build" in cmd]
            preview_indices = [idx for idx, cmd in enumerate(calls) if "preview" in cmd]
            self.assertEqual(len(build_indices), 1)
            self.assertEqual(len(preview_indices), 1)
            self.assertLess(build_indices[0], preview_indices[0])
            self.assertEqual(
                calls[preview_indices[0]][2:],
                ["preview", str((work_dir / "src").resolve()), "--port", "4179", "--base", "/"],
            )

            calls.clear()
            prebuilt_dir = tmp_path / "prebuilt"
            prebuilt_dir.mkdir()
            (prebuilt_dir / "index.html").write_text("<html></html>", encoding="utf-8")
            skipped_summary, skipped_out, skipped_code = builder.preview_site(
                repo_root,
                theme_root,
                work_dir,
                out_dir=prebuilt_dir,
                base="/qq-botpy-sdk/",
                port=4180,
                offline=True,
                node_modules_dir=fake_modules,
                skip_build=True,
                runner=fake_runner,
            )
            self.assertIsNone(skipped_summary)
            self.assertEqual(skipped_out, prebuilt_dir.resolve())
            self.assertEqual(skipped_code, 0)
            self.assertFalse(any("build" in cmd for cmd in calls))
            preview_calls = [cmd for cmd in calls if "preview" in cmd]
            self.assertEqual(len(preview_calls), 1)
            self.assertEqual(
                preview_calls[0][2:],
                ["preview", str((work_dir / "src").resolve()), "--port", "4180", "--base", "/qq-botpy-sdk/"],
            )


class CliTests(unittest.TestCase):
    def test_parser_defaults_for_all_subcommands(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DOCS_BASE", None)
            os.environ.pop("QQ_BOTPY_DOCS_BASE", None)
            parser = cli.build_parser()

            gen_args = parser.parse_args(["generate"])
            build_args = parser.parse_args(["build"])
            dev_args = parser.parse_args(["dev"])
            preview_args = parser.parse_args(["preview"])

            self.assertEqual(gen_args.base, "/qq-botpy-sdk/")
            self.assertEqual(build_args.base, "/qq-botpy-sdk/")
            self.assertEqual(dev_args.base, "/")
            self.assertEqual(dev_args.host, "127.0.0.1")
            self.assertEqual(dev_args.port, 5173)
            self.assertFalse(dev_args.offline)
            self.assertIsNone(dev_args.node_modules_dir)
            self.assertEqual(preview_args.base, "/")
            self.assertEqual(preview_args.host, "127.0.0.1")
            self.assertEqual(preview_args.port, 4173)
            self.assertIsNone(preview_args.out_dir)
            self.assertFalse(preview_args.offline)
            self.assertIsNone(preview_args.node_modules_dir)
            self.assertFalse(preview_args.skip_build)

        with mock.patch.dict(os.environ, {"DOCS_BASE": "/custom-base/"}, clear=False):
            parser = cli.build_parser()
            self.assertEqual(parser.parse_args(["generate"]).base, "/custom-base/")
            self.assertEqual(parser.parse_args(["build"]).base, "/custom-base/")
            self.assertEqual(parser.parse_args(["dev"]).base, "/")
            self.assertEqual(parser.parse_args(["preview"]).base, "/")
            self.assertEqual(parser.parse_args(["dev", "--base", "/qq-botpy-sdk/"]).base, "/qq-botpy-sdk/")
            self.assertEqual(parser.parse_args(["preview", "--base", "/qq-botpy-sdk/"]).base, "/qq-botpy-sdk/")

    def test_cli_dev_and_preview_dispatch_and_url_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_root = tmp_path / "repo"
            theme_root = tmp_path / "theme"
            work_dir = tmp_path / "work"
            out_dir = tmp_path / "site"
            modules_dir = tmp_path / "node_modules"

            dev_calls: list[dict[str, object]] = []

            def fake_dev_site(*args, **kwargs):
                dev_calls.append({"args": args, "kwargs": kwargs})
                return (mock.sentinel.summary, 0)

            buf = io.StringIO()
            with mock.patch.object(cli, "dev_site", side_effect=fake_dev_site), contextlib.redirect_stdout(buf):
                code = cli.main(
                    [
                        "dev",
                        "--repo-root",
                        str(repo_root),
                        "--theme-dir",
                        str(theme_root),
                        "--work-dir",
                        str(work_dir),
                        "--base",
                        "/qq-botpy-sdk/",
                        "--host",
                        "0.0.0.0",
                        "--port",
                        "5200",
                        "--offline",
                        "--node-modules-dir",
                        str(modules_dir),
                    ]
                )
            self.assertEqual(code, 0)
            self.assertIn("http://0.0.0.0:5200/qq-botpy-sdk/", buf.getvalue())
            self.assertEqual(len(dev_calls), 1)
            self.assertEqual(dev_calls[0]["args"], (repo_root.resolve(), theme_root.resolve(), work_dir.resolve()))
            self.assertEqual(
                dev_calls[0]["kwargs"],
                {
                    "src_dir": (work_dir / "src").resolve(),
                    "base": "/qq-botpy-sdk/",
                    "host": "0.0.0.0",
                    "port": 5200,
                    "offline": True,
                    "node_modules_dir": modules_dir,
                },
            )

            preview_calls: list[dict[str, object]] = []

            def fake_preview_site(*args, **kwargs):
                preview_calls.append({"args": args, "kwargs": kwargs})
                return (None, out_dir.resolve(), 0)

            buf = io.StringIO()
            with mock.patch.object(cli, "preview_site", side_effect=fake_preview_site), contextlib.redirect_stdout(buf):
                code = cli.main(
                    [
                        "preview",
                        "--repo-root",
                        str(repo_root),
                        "--theme-dir",
                        str(theme_root),
                        "--work-dir",
                        str(work_dir),
                        "--out-dir",
                        str(out_dir),
                        "--host",
                        "::1",
                        "--port",
                        "4200",
                        "--offline",
                        "--node-modules-dir",
                        str(modules_dir),
                        "--skip-build",
                    ]
                )
            self.assertEqual(code, 0)
            self.assertIn("http://[::1]:4200/", buf.getvalue())
            self.assertEqual(len(preview_calls), 1)
            self.assertEqual(preview_calls[0]["args"], (repo_root.resolve(), theme_root.resolve(), work_dir.resolve()))
            self.assertEqual(
                preview_calls[0]["kwargs"],
                {
                    "src_dir": (work_dir / "src").resolve(),
                    "out_dir": out_dir,
                    "base": "/",
                    "host": "::1",
                    "port": 4200,
                    "offline": True,
                    "node_modules_dir": modules_dir,
                    "skip_build": True,
                },
            )

            err_buf = io.StringIO()
            with (
                mock.patch.object(cli, "preview_site", side_effect=DocsGenerationError("缺少静态站点首页产物")),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err_buf),
            ):
                err_code = cli.main(["preview", "--skip-build"])
            self.assertEqual(err_code, 1)
            self.assertIn("缺少静态站点首页产物", err_buf.getvalue())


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
            self.assertGreaterEqual(summary.api_page_count, 5)
            self.assertIn("/getting-started/installation", summary.routes)
            self.assertIn("/getting-started/quickstart", summary.routes)
            self.assertIn("/messaging/sending-messages", summary.routes)
            self.assertIn("/media/rich-media", summary.routes)
            self.assertIn("/middleware/pipeline", summary.routes)
            self.assertIn("/production/gateway", summary.routes)
            self.assertIn("/reference/extra-notes", summary.routes)
            self.assertIn("/reference/extra/nested-notes", summary.routes)
            self.assertIn("/reference/examples", summary.routes)
            self.assertNotIn("/reference/doc-index", summary.routes)
            self.assertFalse((src_dir / "reference" / "doc-index.md").exists())
            self.assertIn("/api/", summary.routes)
            self.assertIn("/api/client", summary.routes)
            self.assertIn("/api/apiclient", summary.routes)
            self.assertIn("/api/create-client", summary.routes)
            self.assertNotIn("/api/core", summary.routes)
            self.assertNotIn("/reference/_build/ignored", summary.routes)
            self.assertTrue((src_dir / "public" / "assets" / "img" / "flow.svg").is_file())
            self.assertTrue((src_dir / "public" / "home" / "topic-getting-started.svg").is_file())
            self.assertTrue((src_dir / ".vitepress" / "theme" / "components" / "content" / "DocsHome.vue").is_file())
            self.assertFalse(any("architecture-audit" in p.as_posix() for p in src_dir.rglob("*")))
            self.assertFalse(any(p.suffix.lower() in {".pdf", ".tmp"} for p in src_dir.rglob("*")))

            index_md = (src_dir / "index.md").read_text(encoding="utf-8")
            self.assertIn("<DocsHome />", index_md)
            self.assertNotIn("pip install", index_md)
            self.assertNotIn("## 导航", index_md)

            config_mts = (src_dir / ".vitepress" / "config.mts").read_text(encoding="utf-8")
            self.assertIn('"version": "v2.9.0"', config_mts)
            self.assertNotIn("/reference/doc-index", config_mts)
            self.assertIn('"text": "消息处理"', config_mts)
            self.assertIn('"text": "媒体处理"', config_mts)
            self.assertIn('"text": "中间件"', config_mts)
            self.assertIn('"text": "API 导出索引"', config_mts)
            self.assertIn('"link": "/api/client"', config_mts)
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

    def test_dochint_rewriting_description_stripping_and_dead_link_guard_in_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_root = tmp_path / "repo"
            _create_sample_repo(repo_root)
            quickstart = repo_root / "docs" / "getting-started" / "quickstart.md"
            quickstart.write_text(
                "# 快速开始\n\n"
                '最小示例说明。 <DocHint label="细节" kind="detail" '
                'text="参见 [发送消息](../messaging/sending-messages.md#回复文本)。" />\n',
                encoding="utf-8",
            )
            bundle = pipeline.assemble_site(repo_root, base="/qq-botpy-sdk/")
            page = next(item for item in bundle.pages if item.route == "/getting-started/quickstart")
            self.assertEqual(page.description, "最小示例说明。")
            self.assertNotIn("<DocHint", page.description)
            self.assertIn('text="参见 [发送消息](/messaging/sending-messages#回复文本)。"', page.content)

            quickstart.write_text(
                "# 快速开始\n\n"
                '角标断链。 <DocHint label="限制" kind="limit" text="参见 [缺页](../messaging/missing.md)。" />\n',
                encoding="utf-8",
            )
            with self.assertRaises(DocsGenerationError) as ctx:
                pipeline.assemble_site(repo_root, base="/qq-botpy-sdk/")
            self.assertIn("../messaging/missing.md", str(ctx.exception))

    def test_version_change_updates_all_compile_time_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_root = tmp_path / "repo"
            theme_root = tmp_path / "theme"
            src_dir = tmp_path / "out" / "src"
            _create_sample_repo(repo_root)
            _create_fake_theme(theme_root)

            pyproject_path = repo_root / "pyproject.toml"
            updated_pyproject = (
                pyproject_path.read_text(encoding="utf-8")
                .replace('version = "2.9.0"', 'version = "9.8.7"')
                .replace('requires-python = ">=3.10,<4.0"', 'requires-python = ">=3.11,<4.0"')
            )
            pyproject_path.write_text(updated_pyproject, encoding="utf-8")

            summary = pipeline.generate_site(repo_root, theme_root, src_dir, base="/qq-botpy-sdk/")
            self.assertNotIn("/reference/doc-index", summary.routes)
            self.assertFalse((src_dir / "reference" / "doc-index.md").exists())

            index_md = (src_dir / "index.md").read_text(encoding="utf-8")
            home_line = next(line for line in index_md.splitlines() if line.startswith("home: "))
            home_payload = json.loads(json.loads(home_line[len("home: ") :]))
            self.assertEqual(home_payload["stats"][0]["value"], "v9.8.7")
            self.assertNotIn("2.9.0", index_md)

            api_index_md = (src_dir / "api" / "index.md").read_text(encoding="utf-8")
            self.assertIn("- 当前版本：`v9.8.7`", api_index_md)
            self.assertIn("- Python 版本要求：`>=3.11,<4.0`", api_index_md)
            self.assertNotIn("2.9.0", api_index_md)

            config_mts = (src_dir / ".vitepress" / "config.mts").read_text(encoding="utf-8")
            self.assertIn('"version": "v9.8.7"', config_mts)
            self.assertNotIn("2.9.0", config_mts)

            install_md = (src_dir / "getting-started" / "installation.md").read_text(encoding="utf-8")
            self.assertIn("当前版本为 v9.8.7（版本号 9.8.7），要求 Python 3.11 及以上版本。", install_md)
            self.assertIn('text="约束为 >=3.11,<4.0，占位符示例 `{{sdk.version}}`。"', install_md)
            self.assertIn("行内代码 `{{sdk.version}}` 保持原样", install_md)
            self.assertIn("```markdown\n{{sdk.version}}\n```", install_md)
            self.assertNotIn("2.9.0", install_md)

    def test_root_and_index_markdown_docs_exclude_vue_hint_components(self):
        online_docs_url = "https://teahouse-studios.github.io/qq-botpy-sdk/"
        for rel in ("README.md", "README.rst", "MIGRATION.md", "docs/README.md", "examples/README.md"):
            path = REPO_ROOT / rel
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("<DocHint", text, f"{rel} 不应包含站点专用组件 <DocHint>")
            self.assertNotIn("<NoticeBox", text, f"{rel} 不应包含站点专用组件 <NoticeBox>")
            self.assertNotIn("<DocsHome", text, f"{rel} 不应包含站点专用组件 <DocsHome>")
            self.assertNotIn("{{sdk.", text, f"{rel} 不应包含未展开的模板变量")
            self.assertNotIn("2.4.1", text, f"{rel} 不应包含硬编码旧版本号")
            self.assertNotIn("3.0.0", text, f"{rel} 不应包含硬编码旧版本号")
            self.assertNotIn("/reference/doc-index", text, f"{rel} 不应引用已移除的文档索引路由")
        for rel in ("README.md", "README.rst", "docs/README.md"):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn(online_docs_url, text, f"{rel} 必须直接指向在线文档站点")
            self.assertNotIn("docs/README.md", text, f"{rel} 不应指向仓库内 docs/README.md 索引")
            self.assertNotIn("## 文档导航", text, f"{rel} 不应保留手写文档导航索引")
            self.assertNotIn("docs/getting-started/", text, f"{rel} 不应罗列 docs/ 内手写文档索引")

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

            project_meta = metadata.load_project_metadata(REPO_ROOT)
            self.assertEqual(project_meta.version, "3.0.1")
            expected_version_tag = f"v{project_meta.version}"

            summary = pipeline.generate_site(REPO_ROOT, theme_root, src_dir, base="/qq-botpy-sdk/")
            self.assertGreaterEqual(summary.page_count, 400)
            self.assertGreaterEqual(summary.api_module_count, 80)
            self.assertGreaterEqual(summary.api_page_count, 380)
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
                "/reference/migration",
                "/reference/examples",
                "/api/",
                "/api/client",
                "/api/botapi",
                "/api/badrequesterror",
                "/api/configure-logging",
                "/api/rate-limiter",
                "/api/kvstore",
                "/api/message",
                "/api/types-message-message",
            ):
                self.assertIn(expected_route, summary.routes)
            for obsolete_route in (
                "/guide/getting-started",
                "/reference/getting-started",
                "/reference/events",
                "/reference/messaging",
                "/reference/transport",
                "/reference/doc-index",
                "/api/core",
                "/api/protocol",
                "/api/middleware",
                "/api/storage",
                "/api/ext",
                "/api/types",
            ):
                self.assertNotIn(obsolete_route, summary.routes)

            home_md = (src_dir / "index.md").read_text(encoding="utf-8")
            self.assertIn("<DocsHome />", home_md)
            self.assertNotIn("pip install", home_md)
            self.assertNotIn("从这里开始", home_md)
            self.assertNotIn("首次使用", home_md)
            self.assertNotIn("深入开发", home_md)
            home_line = next(line for line in home_md.splitlines() if line.startswith("home: "))
            home_payload = json.loads(json.loads(home_line[len("home: ") :]))
            self.assertNotIn("actions", home_payload)
            self.assertNotIn("roles", home_payload)
            self.assertNotIn("start", home_payload["sections"])
            self.assertEqual(home_payload["topics"][0]["href"], "/getting-started/installation")
            self.assertEqual(home_payload["stats"][0]["value"], expected_version_tag)
            self.assertFalse((src_dir / "reference" / "doc-index.md").exists())
            docs_home_path = src_dir / ".vitepress" / "theme" / "components" / "content" / "DocsHome.vue"
            self.assertTrue(docs_home_path.is_file())
            docs_home_vue = docs_home_path.read_text(encoding="utf-8")
            self.assertIn('<div v-if="home" class="akari-home" data-akari-media="managed">', docs_home_vue)
            topic_image_rule = re.search(r"\.akari-home__topic-image\s*\{([^}]*)\}", docs_home_vue)
            self.assertIsNotNone(topic_image_rule)
            assert topic_image_rule is not None
            self.assertIn("border-radius: 0;", topic_image_rule.group(1))
            self.assertNotIn("akari-home__actions", docs_home_vue)
            self.assertNotIn("akari-home__roles", docs_home_vue)
            self.assertNotIn("akari-home__role", docs_home_vue)
            self.assertNotIn("sections.start", docs_home_vue)
            self.assertNotIn("从这里开始", docs_home_vue)
            self.assertNotIn("首次使用", docs_home_vue)
            self.assertNotIn("深入开发", docs_home_vue)
            self.assertNotIn("<m3e-button", docs_home_vue)
            self.assertIn('variant="aurora"', docs_home_vue)
            self.assertIn('texture="none"', docs_home_vue)
            self.assertIn(':grid="0"', docs_home_vue)
            self.assertNotIn('variant="silk"', docs_home_vue)
            self.assertNotIn('variant="mesh"', docs_home_vue)

            api_index_md = (src_dir / "api" / "index.md").read_text(encoding="utf-8")
            self.assertIn(f"- 当前版本：`{expected_version_tag}`", api_index_md)
            self.assertIn("- Python 版本要求：`>=3.10,<4.0`", api_index_md)
            self.assertNotIn("#botpy-", api_index_md)
            self.assertIn("## 运行环境", api_index_md)
            self.assertNotIn("## 版本与环境", api_index_md)
            self.assertIn("[模块常量](/api/core-constants)", api_index_md)
            self.assertNotIn("常量与类型别名", api_index_md)
            self.assertIn("[`Client`](/api/client)", api_index_md)
            self.assertIn("[`BotAPI`](/api/botapi)", api_index_md)
            self.assertIn("` 等 5 项）", api_index_md)
            self.assertNotIn("`等 ", api_index_md)

            client_api_md = (src_dir / "api" / "client.md").read_text(encoding="utf-8")
            self.assertIn("from botpy import Client", client_api_md)
            self.assertIn("outline: [2, 4]", client_api_md)
            self.assertNotIn("## 属性与字段", client_api_md)
            self.assertNotIn(":param ", client_api_md)
            self.assertNotIn("返回错误 且中止发送", client_api_md)
            self.assertNotIn("、 [`", client_api_md)

            config_mts = (src_dir / ".vitepress" / "config.mts").read_text(encoding="utf-8")
            self.assertIn(f'"version": "{expected_version_tag}"', config_mts)
            self.assertNotIn("2.4.1", config_mts)
            self.assertNotIn("3.0.0", config_mts)
            self.assertNotIn("/reference/doc-index", config_mts)

            install_md = (src_dir / "getting-started" / "installation.md").read_text(encoding="utf-8")
            self.assertIn(f"当前版本为 {expected_version_tag}", install_md)
            self.assertIn("Python 3.10 及以上版本", install_md)
            self.assertIn("Python 版本要求为 >=3.10,<4.0", install_md)
            self.assertNotIn("{{sdk.", install_md)
            self.assertNotIn("2.4.1", install_md)
            self.assertNotIn("3.0.0", install_md)

            for md_file in src_dir.rglob("*.md"):
                md_text = md_file.read_text(encoding="utf-8")
                self.assertNotIn("2.4.1", md_text, f"{md_file} 不应包含旧版本号 2.4.1")
                self.assertNotIn("3.0.0", md_text, f"{md_file} 不应包含旧版本号 3.0.0")
                self.assertNotIn("/reference/doc-index", md_text, f"{md_file} 不应包含已移除路由 /reference/doc-index")
            for subgroup_label in (
                "消息收发",
                "消息处理",
                "媒体处理",
                "功能扩展",
                "中间件",
                "持久化存储",
                "平台功能",
                "核心客户端",
                "协议层",
                "扩展工具",
                "类型定义",
                "参考资料",
                "模块常量",
            ):
                self.assertIn(f'"text": "{subgroup_label}"', config_mts)
            for footer_title in ("起步", "生产部署", "参考资料", "开源社区"):
                self.assertIn(f'"title": "{footer_title}"', config_mts)
            for legacy_label in (
                "消息与媒体",
                "消息与交互",
                "框架与能力",
                "参考与迁移",
                "社区与源码",
                "核心客户端与模型",
                "协议与传输层",
                "常量与类型别名",
            ):
                self.assertNotIn(legacy_label, config_mts)
            self.assertIn('"link": "/api/client"', config_mts)
            self.assertIn('"link": "/api/botapi"', config_mts)
            self.assertNotIn('"/api/core#', config_mts)
            self.assertNotIn('"group":', config_mts)
            self.assertFalse(any("architecture-audit" in route for route in summary.routes))
            self.assertFalse(any(path.suffix.lower() == ".pdf" for path in src_dir.rglob("*")))


if __name__ == "__main__":
    unittest.main()
