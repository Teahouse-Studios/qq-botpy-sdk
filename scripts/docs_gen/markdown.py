"""Markdown 纯函数转换模块。

负责路由换算、标题与锚点提取、YAML front matter 注入、站内链接与源码外链重写、
Vue 模板安全转义与首页组装。所有函数均为纯内存转换，独立于具体静态站点引擎配置。
"""

from __future__ import annotations

import html
import json
import re
import unicodedata
from collections.abc import Callable, Collection, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .models import ProjectMetadata

FENCE_PATTERN = re.compile(r"^\s*(?:```|~~~)")
LINK_PATTERN = re.compile(r"(?P<open>!?\[[^\]]*\]\()(?P<target>[^)\s]+)(?P<close>(?:\s+\"[^\"]*\")?\))")
SCHEME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
INLINE_CODE_SPLIT = re.compile(r"(`+[^`]*?`+)")
_BADGE_LINE_PATTERN = re.compile(r"^\s*\[!\[[^\]]*\]\(https://img\.shields\.io/[^)]+\)\]\([^)]+\)\s*$")
_RST_DOUBLE_BACKTICK = re.compile(r"``([^`\n]+)``")
_HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_CUSTOM_ANCHOR_PATTERN = re.compile(r"\s*\{#([A-Za-z0-9_.-]+)\}\s*$")
_CONTROL_PATTERN = re.compile(r"[\u0000-\u001f]")
_COMBINING_PATTERN = re.compile(r"[\u0300-\u036f]")
_SLUG_SEPARATOR_PATTERN = re.compile(r"[\s~`!@#$%^&*()\-_+=[\]{}|\\;:\"'“”‘’<>,.?/【】]+")
_LEADING_DIGIT_PATTERN = re.compile(r"^(\d)")
_MD_LINK_TEXT = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def dest_to_route(dest_rel: str) -> str:
    """将站点内相对 Markdown 路径转换为 Clean URL 路由。

    :param dest_rel: 相对于站点源码根目录的 Markdown 路径。
    :return: 以 ``/`` 开头的站内路由。
    """
    normalized = Path(dest_rel).as_posix().lstrip("/")
    if normalized == "index.md":
        return "/"
    if normalized.endswith("/index.md"):
        return f"/{normalized[: -len('index.md')]}"
    if normalized.endswith(".md"):
        return f"/{normalized[:-3]}"
    return f"/{normalized}"


def slugify_heading(text: str) -> str:
    """将 Markdown 标题文本转换为与 VitePress 一致的锚点标识。

    :param text: 原始标题文本。
    :return: 规范化后的锚点字符串。
    """
    custom = _CUSTOM_ANCHOR_PATTERN.search(text)
    if custom:
        return custom.group(1).strip()
    cleaned = _MD_LINK_TEXT.sub(r"\1", text).replace("`", "")
    normalized = unicodedata.normalize("NFKD", cleaned)
    normalized = _COMBINING_PATTERN.sub("", normalized)
    normalized = _CONTROL_PATTERN.sub("", normalized)
    slug = _SLUG_SEPARATOR_PATTERN.sub("-", normalized)
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    slug = _LEADING_DIGIT_PATTERN.sub(r"_\1", slug)
    return slug.lower()


def extract_headings(markdown_text: str) -> frozenset[str]:
    """提取 Markdown 文档中全部标题对应的锚点集合。

    当同一页面出现重复标题时，按 Markdown 渲染器约定附加 ``-1``、``-2`` 后缀。

    :param markdown_text: Markdown 文档文本。
    :return: 页面内所有有效锚点标识集合。
    """
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    in_fence = False
    in_frontmatter = False
    for index, line in enumerate(markdown_text.splitlines()):
        stripped = line.strip()
        if index == 0 and stripped == "---":
            in_frontmatter = True
            continue
        if in_frontmatter:
            if stripped == "---":
                in_frontmatter = False
            continue
        if FENCE_PATTERN.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _HEADING_PATTERN.match(line)
        if not match:
            continue
        base_slug = slugify_heading(match.group(2))
        if not base_slug:
            continue
        seen = counts.get(base_slug, 0)
        counts[base_slug] = seen + 1
        anchors.add(base_slug if seen == 0 else f"{base_slug}-{seen}")
    return frozenset(anchors)


def extract_heading_and_description(markdown_text: str, fallback_title: str) -> tuple[str, str]:
    """从 Markdown 文档提取一级标题与首段摘要。

    :param markdown_text: Markdown 文本。
    :param fallback_title: 文档缺少一级标题时的回退标题。
    :return: 由标题与摘要组成的二元组。
    """
    title = fallback_title
    description = ""
    in_fence = False
    in_frontmatter = False
    for index, line in enumerate(markdown_text.splitlines()):
        stripped = line.strip()
        if index == 0 and stripped == "---":
            in_frontmatter = True
            continue
        if in_frontmatter:
            if stripped == "---":
                in_frontmatter = False
            continue
        if FENCE_PATTERN.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if stripped.startswith("# ") and title == fallback_title:
            raw_title = _CUSTOM_ANCHOR_PATTERN.sub("", stripped[2:])
            title = _MD_LINK_TEXT.sub(r"\1", raw_title).replace("`", "").strip()
            continue
        if (
            not description
            and stripped
            and not stripped.startswith(("#", "|", "-", "*", ">", "!", "[![", "<"))
            and not _BADGE_LINE_PATTERN.match(line)
        ):
            description = _MD_LINK_TEXT.sub(r"\1", stripped).replace("`", "")[:160].strip()
    return title, description


def ensure_frontmatter(
    markdown_text: str,
    title: str,
    description: str,
    extra: Mapping[str, Any] | None = None,
) -> str:
    """为缺少 YAML front matter 的 Markdown 补充标题与描述头部。

    :param markdown_text: 原始 Markdown 文本。
    :param title: 页面标题。
    :param description: 页面描述。
    :param extra: 额外写入 front matter 的键值对。
    :return: 包含 front matter 的 Markdown 文本。
    """
    if markdown_text.startswith("---\n"):
        return markdown_text
    lines = ["---", f"title: {json.dumps(title, ensure_ascii=False)}"]
    if description:
        lines.append(f"description: {json.dumps(description, ensure_ascii=False)}")
    for key, value in (extra or {}).items():
        if isinstance(value, bool):
            lines.append(f"{key}: {'true' if value else 'false'}")
        else:
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    lines.extend(["---", "", markdown_text.lstrip("\n")])
    return "\n".join(lines)


def escape_vue_prose(text: str) -> str:
    """转义纯文本中的尖括号与双花括号，避免 Vue 模板编译器误解析。

    :param text: 待放入 Markdown 正文的说明文本。
    :return: 转义后的安全文本，保留行内代码片段原样。
    """
    parts = INLINE_CODE_SPLIT.split(text)
    escaped: list[str] = []
    for index, part in enumerate(parts):
        if index % 2 == 1:
            escaped.append(part)
            continue
        cleaned = html.escape(part, quote=False)
        cleaned = cleaned.replace("{{", "&#123;&#123;").replace("}}", "&#125;&#125;")
        escaped.append(cleaned)
    return "".join(escaped)


def clean_docstring_summary(docstring: str) -> str:
    """提取 Python docstring 首段说明并转换为安全的 Markdown 行内文本。

    :param docstring: 原始 docstring 字符串。
    :return: 规范化并完成模板转义的简要说明。
    """
    if not docstring:
        return ""
    lines: list[str] = []
    for raw in docstring.strip().splitlines():
        stripped = raw.strip()
        if not stripped:
            if lines:
                break
            continue
        if stripped.startswith((":param ", ":type ", ":return:", ":rtype:", ":raises ", "Args:", "Returns:")):
            break
        lines.append(stripped)
    if not lines:
        return ""
    joined = _RST_DOUBLE_BACKTICK.sub(r"`\1`", " ".join(lines))
    return escape_vue_prose(joined)


def rewrite_markdown_links(
    text: str,
    source_path: Path,
    repo_root: Path,
    route_by_source: Mapping[Path, str],
    image_by_source: Mapping[Path, str],
    repo_url: str,
    *,
    path_exists: Callable[[Path], bool] | None = None,
    path_is_dir: Callable[[Path], bool] | None = None,
) -> str:
    """将 Markdown 正文中的相对链接重写为站内路由、静态资源地址或仓库源码链接。

    跳过 Markdown 代码块与行内代码跨度，保持代码示例原样。

    :param text: 原始 Markdown 文本。
    :param source_path: 当前文档绝对源路径。
    :param repo_root: 仓库根目录绝对路径。
    :param route_by_source: 文档源路径至站内路由的映射。
    :param image_by_source: 图片源路径至站内静态地址的映射。
    :param repo_url: 源码仓库地址，用于转换非文档类相对链接。
    :param path_exists: 可选的文件存在性检查函数，便于单元测试注入。
    :param path_is_dir: 可选的目录判断函数，便于单元测试注入。
    :return: 重写后的 Markdown 文本。
    """
    exists_fn = path_exists or (lambda path: path.exists())
    is_dir_fn = path_is_dir or (lambda path: path.is_dir())
    resolved_root = repo_root.resolve()
    lines = text.splitlines(keepends=True)
    in_fence = False
    for index, line in enumerate(lines):
        if FENCE_PATTERN.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        parts = INLINE_CODE_SPLIT.split(line)
        for seg_index in range(0, len(parts), 2):
            parts[seg_index] = LINK_PATTERN.sub(
                lambda match: _rewrite_single_link(
                    match,
                    source_path,
                    resolved_root,
                    route_by_source,
                    image_by_source,
                    repo_url,
                    exists_fn,
                    is_dir_fn,
                ),
                parts[seg_index],
            )
        lines[index] = "".join(parts)
    return "".join(lines)


def _rewrite_single_link(
    match: re.Match[str],
    source_path: Path,
    repo_root: Path,
    route_by_source: Mapping[Path, str],
    image_by_source: Mapping[Path, str],
    repo_url: str,
    exists_fn: Callable[[Path], bool],
    is_dir_fn: Callable[[Path], bool],
) -> str:
    target = match.group("target")
    if not target or target.startswith(("/", "#")) or SCHEME_PATTERN.match(target):
        return match.group(0)
    path_part, hash_mark, anchor = target.partition("#")
    path_part, query_mark, query = path_part.partition("?")
    if not path_part:
        return match.group(0)
    resolved = (source_path.parent / unquote(path_part)).resolve()
    suffix = f"{query_mark}{query}" if query_mark else ""
    suffix += f"{hash_mark}{anchor}" if hash_mark else ""

    route = route_by_source.get(resolved)
    if route is not None:
        return f"{match.group('open')}{route}{suffix}{match.group('close')}"
    asset_url = image_by_source.get(resolved)
    if asset_url is not None:
        return f"{match.group('open')}{asset_url}{suffix}{match.group('close')}"
    # 指向仓库中非文档文件（例如 LICENSE 或示例脚本）的相对链接转换为 GitHub 源码地址，避免断链。
    if resolved.is_relative_to(repo_root) and exists_fn(resolved):
        rel_posix = resolved.relative_to(repo_root).as_posix()
        kind = "tree" if is_dir_fn(resolved) else "blob"
        return f"{match.group('open')}{repo_url.rstrip('/')}/{kind}/master/{rel_posix}{suffix}{match.group('close')}"
    return match.group(0)


def build_home_markdown(
    readme_text: str,
    metadata: ProjectMetadata,
    base: str,
    page_count: int,
    api_module_count: int,
    *,
    available_routes: Collection[str] | None = None,
) -> tuple[str, str, str]:
    """根据 ``README.md`` 与项目元数据生成站点首页 Markdown。

    :param readme_text: 已完成链接重写的 ``README.md`` 文本。
    :param metadata: 项目元数据。
    :param base: 规范化后的站点基础路径。
    :param page_count: 站点页面总数。
    :param api_module_count: 公开 API 模块总数。
    :param available_routes: 站点内有效页面路由集合，用于仅展示目标存在的快捷入口按钮。
    :return: 由首页标题、首页描述与完整首页 Markdown 组成的三元组。
    """
    lines = readme_text.splitlines()
    lead = "基于 QQ 机器人开放平台的异步 Python SDK 与机器人开发框架。"
    body_start = 0
    saw_title = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not saw_title and stripped.startswith("# "):
            saw_title = True
            body_start = index + 1
            continue
        if saw_title and not stripped:
            body_start = index + 1
            continue
        if saw_title and stripped and not _BADGE_LINE_PATTERN.match(line) and not stripped.startswith("## "):
            lead = stripped
            body_start = index + 1
            break
        if stripped.startswith("## "):
            body_start = index
            break

    while body_start < len(lines):
        stripped = lines[body_start].strip()
        if not stripped or _BADGE_LINE_PATTERN.match(lines[body_start]):
            body_start += 1
            continue
        break

    remaining_body = "\n".join(lines[body_start:]).strip()
    action_specs = (
        ("/getting-started/quickstart", "filled", "rocket_launch", "快速开始"),
        ("/api/", "outlined", "code", "API 参考"),
        ("/reference/migration", "text", "menu_book", "迁移指南"),
    )
    action_lines: list[str] = []
    for route, variant, icon, label in action_specs:
        if available_routes is not None and route not in available_routes:
            continue
        href = f"{base}{route.lstrip('/')}"
        action_lines.extend(
            [
                f'  <m3e-button variant="{variant}" href="{href}">',
                f'    <m3e-icon slot="icon" name="{icon}"></m3e-icon>',
                f"    {label}",
                "  </m3e-button>",
            ]
        )

    path_specs = (
        (
            "/getting-started/installation",
            "rocket_launch",
            "起步",
            "完成环境准备、最小安装，并运行第一个可回复消息的机器人。",
        ),
        (
            "/messaging/receiving-events",
            "chat",
            "消息与媒体",
            "接收单聊、群聊与频道消息，发送文本、流式回复与富媒体。",
        ),
        (
            "/middleware/pipeline",
            "widgets",
            "框架与能力",
            "组合中间件管线、命令路由、持久化存储与群管理能力。",
        ),
        (
            "/production/gateway",
            "shield",
            "生产部署",
            "配置网关重连、Webhook、频率限制、异常处理与日志。",
        ),
    )
    card_lines: list[str] = []
    for route, icon, card_title, card_desc in path_specs:
        if available_routes is not None and route not in available_routes:
            continue
        href = f"{base}{route.lstrip('/')}"
        card_heading = (
            f'    <m3e-heading m3e-toc-ignore slot="header" variant="title" size="medium">{card_title}</m3e-heading>'
        )
        card_lines.extend(
            [
                f'  <m3e-card variant="outlined" actionable href="{href}">',
                f'    <m3e-icon slot="header" name="{icon}"></m3e-icon>',
                card_heading,
                f'    <div slot="content">{card_desc}</div>',
                "  </m3e-card>",
            ]
        )

    py_req = html.escape(metadata.requires_python)
    hero_lines = [f"# {metadata.name}", "", lead, ""]
    if action_lines:
        hero_lines.extend(
            [
                '<div style="display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin:20px 0 16px;">',
                *action_lines,
                "</div>",
                "",
            ]
        )
    hero_lines.extend(
        [
            '<div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 24px;">',
            f'  <m3e-chip><m3e-icon slot="icon" name="sell"></m3e-icon>v{html.escape(metadata.version)}</m3e-chip>',
            f'  <m3e-chip><m3e-icon slot="icon" name="check"></m3e-icon>Python {py_req}</m3e-chip>',
            f'  <m3e-chip><m3e-icon slot="icon" name="article"></m3e-icon>{page_count} 篇文档</m3e-chip>',
            f'  <m3e-chip><m3e-icon slot="icon" name="code"></m3e-icon>{api_module_count} 个公开模块</m3e-chip>',
            "</div>",
            "",
        ]
    )
    if card_lines:
        card_grid_open = (
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));'
            'gap:16px;margin:0 0 32px;">'
        )
        hero_lines.extend([card_grid_open, *card_lines, "</div>", ""])
    hero_block = "\n".join(hero_lines)
    content = f"{hero_block}\n{remaining_body}\n" if remaining_body else f"{hero_block}\n"
    full_markdown = ensure_frontmatter(content, title=metadata.name, description=lead, extra={"toc": False})
    return metadata.name, lead, full_markdown
