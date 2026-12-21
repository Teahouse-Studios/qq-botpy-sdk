"""基于内存页面模型的独立站内断链与锚点校验器。

该模块仅依赖 ``RenderedPage`` 列表与静态资源路径清单，在内存中完成校验并独立于具体静态站点引擎。
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from pathlib import PurePosixPath
from urllib.parse import unquote

from .markdown import SCHEME_PATTERN, dest_to_route, extract_markdown_links
from .models import LinkIssue, RenderedPage

_HOME_LINK_KEYS = frozenset({"href", "image", "logo"})


def validate_pages(
    pages: Sequence[RenderedPage],
    *,
    asset_paths: Collection[str] = (),
    base: str = "/",
    check_anchors: bool = True,
) -> list[LinkIssue]:
    """校验一组已渲染页面中的所有站内路由、静态资源、首页元数据链接与锚点。

    :param pages: 站点全部已渲染页面列表。
    :param asset_paths: 站点 ``public/`` 下的有效静态资源路径集合（例如 ``/logo.svg``）。
    :param base: 规范化后的站点基础路径，用于还原原生 HTML ``href`` 中的子路径前缀。
    :param check_anchors: 设为 ``True`` 时同步校验站内链接中的 ``#anchor`` 片段是否存在对应标题。
    :return: 断链与无效锚点列表，为空表示全部链接有效。
    """
    headings_by_route: dict[str, frozenset[str]] = {}
    for page in pages:
        headings_by_route[_normalize_route(page.route)] = page.headings
    normalized_assets = {_normalize_asset(item) for item in asset_paths}

    issues: list[LinkIssue] = []
    for page in pages:
        lines = page.content.splitlines(keepends=True)
        body_start_index = 0
        if lines and lines[0].strip() == "---":
            for index in range(1, len(lines)):
                stripped = lines[index].strip()
                if stripped == "---":
                    body_start_index = index + 1
                    break
                if stripped.startswith("home:"):
                    for target in _extract_home_frontmatter_targets(stripped[len("home:") :].strip()):
                        reason = _check_target(
                            target,
                            page,
                            headings_by_route,
                            normalized_assets,
                            base,
                            strip_base=False,
                            check_anchors=check_anchors,
                        )
                        if reason:
                            issues.append(
                                LinkIssue(page_rel=page.dest_rel, lineno=index + 1, target=target, reason=reason)
                            )

        body = "".join(lines[body_start_index:])
        for lineno, target, is_html_href in extract_markdown_links(body, start_lineno=body_start_index + 1):
            reason = _check_target(
                target,
                page,
                headings_by_route,
                normalized_assets,
                base,
                strip_base=is_html_href,
                check_anchors=check_anchors,
            )
            if reason:
                issues.append(LinkIssue(page_rel=page.dest_rel, lineno=lineno, target=target, reason=reason))
    return issues


def _extract_home_frontmatter_targets(raw_value: str) -> list[str]:
    if not raw_value:
        return []
    try:
        parsed = json.loads(raw_value)
    except ValueError:
        return []
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except ValueError:
            return []
    targets: list[str] = []
    _walk_home_targets(parsed, targets)
    return targets


def _walk_home_targets(node: object, targets: list[str]) -> None:
    if isinstance(node, Mapping):
        for key, value in node.items():
            if key in _HOME_LINK_KEYS and isinstance(value, str) and value.strip():
                targets.append(value.strip())
            else:
                _walk_home_targets(value, targets)
    elif isinstance(node, list):
        for item in node:
            _walk_home_targets(item, targets)


def _normalize_route(route: str) -> str:
    cleaned = route.strip()
    if cleaned != "/" and cleaned.endswith("/"):
        cleaned = cleaned.rstrip("/")
    if cleaned.endswith(".html"):
        cleaned = cleaned[:-5]
    return cleaned or "/"


def _normalize_asset(path: str) -> str:
    cleaned = path.strip()
    return cleaned if cleaned.startswith("/") else f"/{cleaned}"


def _check_target(
    target: str,
    current_page: RenderedPage,
    headings_by_route: dict[str, frozenset[str]],
    normalized_assets: set[str],
    base: str,
    *,
    strip_base: bool,
    check_anchors: bool,
) -> str:
    if not target or SCHEME_PATTERN.match(target) or target.startswith("//"):
        return ""

    path_part, has_anchor, raw_anchor = target.partition("#")
    path_part = unquote(path_part.split("?", 1)[0])
    anchor = unquote(raw_anchor).strip().lower() if has_anchor else ""

    if not path_part:
        if check_anchors and anchor and anchor not in current_page.headings:
            return f"页内锚点 #{anchor} 未匹配任何标题"
        return ""

    if strip_base and base != "/" and path_part.startswith(base):
        path_part = "/" + path_part[len(base) :]

    if path_part.startswith("/"):
        target_route = _normalize_route(path_part)
        if target_route in headings_by_route:
            if check_anchors and anchor and anchor not in headings_by_route[target_route]:
                return f"目标页面 {target_route} 中未找到锚点 #{anchor}"
            return ""
        if _normalize_asset(path_part) in normalized_assets:
            return ""
        return "站内目标页面或静态资源不存在"

    resolved_rel = _resolve_relative_posix(current_page.dest_rel, path_part)
    if resolved_rel is None:
        return "相对路径超出站点根目录"
    raw_candidate = dest_to_route(resolved_rel) if resolved_rel.endswith(".md") else f"/{resolved_rel}"
    candidate_route = _normalize_route(raw_candidate)
    if candidate_route in headings_by_route:
        if check_anchors and anchor and anchor not in headings_by_route[candidate_route]:
            return f"目标页面 {candidate_route} 中未找到锚点 #{anchor}"
        return ""
    if _normalize_asset(resolved_rel) in normalized_assets:
        return ""
    return "相对链接目标未映射到已生成页面"


def _resolve_relative_posix(current_dest_rel: str, relative_target: str) -> str | None:
    parent_parts = list(PurePosixPath(current_dest_rel).parent.parts)
    if parent_parts == ["."]:
        parent_parts = []
    stack = list(parent_parts)
    for part in PurePosixPath(relative_target).parts:
        if part in ("", "."):
            continue
        if part == "..":
            if not stack:
                return None
            stack.pop()
            continue
        stack.append(part)
    return "/".join(stack)
