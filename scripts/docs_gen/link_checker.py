"""基于内存页面模型的独立站内断链与锚点校验器。

该模块仅依赖 ``RenderedPage`` 列表与静态资源路径清单，在内存中完成校验并独立于具体静态站点引擎。
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from pathlib import PurePosixPath
from urllib.parse import unquote

from .markdown import FENCE_PATTERN, INLINE_CODE_SPLIT, LINK_PATTERN, SCHEME_PATTERN, dest_to_route
from .models import LinkIssue, RenderedPage

_HREF_PATTERN = re.compile(r'\bhref="([^"]+)"')


def validate_pages(
    pages: Sequence[RenderedPage],
    *,
    asset_paths: Collection[str] = (),
    base: str = "/",
    check_anchors: bool = True,
) -> list[LinkIssue]:
    """校验一组已渲染页面中的所有站内路由、静态资源与锚点链接。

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
        in_fence = False
        for lineno, line in enumerate(page.content.splitlines(), start=1):
            if FENCE_PATTERN.match(line):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            parts = INLINE_CODE_SPLIT.split(line)
            for seg_index in range(0, len(parts), 2):
                segment = parts[seg_index]
                for match in LINK_PATTERN.finditer(segment):
                    target = match.group("target")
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
                        issues.append(LinkIssue(page_rel=page.dest_rel, lineno=lineno, target=target, reason=reason))
                for match in _HREF_PATTERN.finditer(segment):
                    target = match.group(1)
                    reason = _check_target(
                        target,
                        page,
                        headings_by_route,
                        normalized_assets,
                        base,
                        strip_base=True,
                        check_anchors=check_anchors,
                    )
                    if reason:
                        issues.append(LinkIssue(page_rel=page.dest_rel, lineno=lineno, target=target, reason=reason))
    return issues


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
