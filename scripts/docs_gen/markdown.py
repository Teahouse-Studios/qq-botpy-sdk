"""Markdown 纯函数转换模块。

负责路由换算、标题与锚点提取、YAML front matter 注入、模板变量展开、站内链接与源码外链重写、
docstring 规范化以及 Vue 模板安全转义。所有函数均为纯内存转换，独立于具体静态站点引擎配置。
"""

from __future__ import annotations

import html
import json
import re
import unicodedata
from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import unquote

FENCE_PATTERN = re.compile(r"^\s*(?:```|~~~)")
LINK_PATTERN = re.compile(r"(?P<open>!?\[[^\]]*\]\()(?P<target>[^)\s]+)(?P<close>(?:\s+\"[^\"]*\")?\))")
SCHEME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
INLINE_CODE_SPLIT = re.compile(r"(`+[^`]*?`+)")
DOC_HINT_OPEN_PATTERN = re.compile(r"<DocHint(?=\s|/?>)")
_DOC_HINT_CLOSE_PATTERN = re.compile(r"</DocHint\s*>")
_NOTICE_BOX_OPEN_PATTERN = re.compile(r"<NoticeBox(?=\s|/?>)")
_PRESERVED_VUE_OPEN_PATTERN = re.compile(r"<(?:DocHint|NoticeBox)(?=\s|/?>)")
_PRESERVED_VUE_CLOSE_PATTERN = re.compile(r"</(?:DocHint|NoticeBox)\s*>")
_HTML_HREF_ATTR_PATTERN = re.compile(r'href=(["\'])([^"\']+)\1')
_FENCE_OPEN_PATTERN = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_LINK_TITLE_TAIL_PATTERN = re.compile(r'^\s+"[^"]*"\s*\)')
_BADGE_LINE_PATTERN = re.compile(r"^\s*\[!\[[^\]]*\]\(https://img\.shields\.io/[^)]+\)\]\([^)]+\)\s*$")
_RST_DOUBLE_BACKTICK = re.compile(r"``([^`\n]+)``")
_SPHINX_ROLE_PATTERN = re.compile(r":(?:py:)?(?P<role>class|func|meth|mod|attr|data|exc|obj):`(?P<target>[^`\n]+)`")
_SPHINX_FIELD_START = (
    ":param ",
    ":type ",
    ":return:",
    ":returns:",
    ":rtype:",
    ":raise ",
    ":raises ",
    ":raises:",
    "Args:",
    "Returns:",
    "Raises:",
)
_HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_CUSTOM_ANCHOR_PATTERN = re.compile(r"\s*\{#([A-Za-z0-9_.-]+)\}\s*$")
_CONTROL_PATTERN = re.compile(r"[\u0000-\u001f]")
_COMBINING_PATTERN = re.compile(r"[\u0300-\u036f]")
_SLUG_SEPARATOR_PATTERN = re.compile(r"[\s~`!@#$%^&*()\-_+=[\]{}|\\;:\"'“”‘’<>,.?/【】]+")
_LEADING_DIGIT_PATTERN = re.compile(r"^(\d)")
_MD_LINK_TEXT = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_TEMPLATE_VAR_PATTERN = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")
_CJK_PUNCT = frozenset("，。、；：！？（）【】《》“”‘’")


def _is_cjk_char(char: str) -> bool:
    code = ord(char)
    return 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF or 0xF900 <= code <= 0xFAFF


def _fence_delimiter(line: str) -> tuple[str, int] | None:
    match = _FENCE_OPEN_PATTERN.match(line)
    if match is None:
        return None
    marker = match.group(1)
    rest = match.group(2)
    # CommonMark 规定反引号代码块标记的信息字符串不得包含反引号。
    if marker[0] == "`" and "`" in rest:
        return None
    return marker[0], len(marker)


def _is_closing_fence(line: str, fence_char: str, fence_len: int) -> bool:
    stripped = line.strip()
    return len(stripped) >= fence_len and set(stripped) == {fence_char}


def _split_fenced_chunks(text: str, *, start_lineno: int = 1) -> list[tuple[bool, str, int]]:
    lines = text.splitlines(keepends=True)
    chunks: list[tuple[bool, str, int]] = []
    buffer: list[str] = []
    buffer_lineno = start_lineno
    fence_char = ""
    fence_len = 0

    for offset, line in enumerate(lines):
        lineno = start_lineno + offset
        if fence_char:
            if _is_closing_fence(line, fence_char, fence_len):
                fence_char = ""
                fence_len = 0
            chunks.append((True, line, lineno))
            continue
        fence_info = _fence_delimiter(line)
        if fence_info is not None:
            if buffer:
                chunks.append((False, "".join(buffer), buffer_lineno))
                buffer.clear()
            fence_char, fence_len = fence_info
            chunks.append((True, line, lineno))
            continue
        if not buffer:
            buffer_lineno = lineno
        buffer.append(line)

    if buffer:
        chunks.append((False, "".join(buffer), buffer_lineno))
    return chunks


def _scan_inline_code_end(text: str, start: int) -> int:
    length = len(text)
    tick_end = start
    while tick_end < length and text[tick_end] == "`":
        tick_end += 1
    tick_count = tick_end - start
    pos = tick_end
    while pos < length:
        if text[pos] == "`":
            run_end = pos
            while run_end < length and text[run_end] == "`":
                run_end += 1
            if run_end - pos == tick_count:
                return run_end
            pos = run_end
            continue
        pos += 1
    return -1


def _find_tag_end_from(text: str, pos: int) -> tuple[int, bool] | None:
    length = len(text)
    quote: str | None = None
    while pos < length:
        char = text[pos]
        if quote is not None:
            if char == quote:
                quote = None
            pos += 1
            continue
        if char in {'"', "'"}:
            quote = char
            pos += 1
            continue
        if char == "/" and pos + 1 < length and text[pos + 1] == ">":
            return pos + 2, True
        if char == ">":
            return pos + 1, False
        pos += 1
    return None


def _iter_tag_text_attrs(open_tag: str) -> list[tuple[int, int, str]]:
    end = len(open_tag) - (2 if open_tag.endswith("/>") else 1)
    pos = len("<DocHint")
    found: list[tuple[int, int, str]] = []
    while pos < end:
        while pos < end and open_tag[pos].isspace():
            pos += 1
        if pos >= end:
            break
        name_start = pos
        while pos < end and (open_tag[pos].isalnum() or open_tag[pos] in "_:@.-"):
            pos += 1
        if pos == name_start:
            pos += 1
            continue
        attr_name = open_tag[name_start:pos]
        while pos < end and open_tag[pos].isspace():
            pos += 1
        if pos >= end or open_tag[pos] != "=":
            continue
        pos += 1
        while pos < end and open_tag[pos].isspace():
            pos += 1
        if pos >= end:
            break
        if open_tag[pos] in {'"', "'"}:
            quote = open_tag[pos]
            val_start = pos + 1
            val_end = open_tag.find(quote, val_start, end)
            if val_end < 0:
                val_end = end
                pos = end
            else:
                pos = val_end + 1
            if attr_name == "text":
                found.append((val_start, val_end, open_tag[val_start:val_end]))
        else:
            while pos < end and not open_tag[pos].isspace():
                pos += 1
    return found


def _match_markdown_link(
    text: str,
    start: int,
    *,
    allow_image: bool = True,
    allow_title: bool = True,
) -> tuple[str, str, str, int] | None:
    length = len(text)
    if start >= length:
        return None
    bracket_start = start
    if text[start] == "!":
        if not allow_image or start + 1 >= length or text[start + 1] != "[":
            return None
        bracket_start = start + 1
    elif text[start] != "[":
        return None

    depth = 0
    close_bracket = -1
    pos = bracket_start
    while pos < length:
        char = text[pos]
        if char == "\\" and pos + 1 < length:
            pos += 2
            continue
        if char == "\n" and pos + 1 < length and text[pos + 1] == "\n":
            return None
        if char == "`":
            code_end = _scan_inline_code_end(text, pos)
            if code_end >= 0:
                pos = code_end
                continue
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                close_bracket = pos
                break
        pos += 1

    if close_bracket < 0 or close_bracket + 1 >= length or text[close_bracket + 1] != "(":
        return None

    target_start = close_bracket + 2
    paren_depth = 1
    pos = target_start
    target_end = -1
    close_paren = -1
    while pos < length:
        char = text[pos]
        if char in "\r\n":
            return None
        if char == "(":
            paren_depth += 1
        elif char == ")":
            paren_depth -= 1
            if paren_depth == 0:
                target_end = pos
                close_paren = pos
                break
        elif char.isspace():
            if not allow_title or paren_depth != 1:
                return None
            tail_match = _LINK_TITLE_TAIL_PATTERN.match(text, pos)
            if tail_match is None:
                return None
            target_end = pos
            close_paren = tail_match.end() - 1
            break
        pos += 1

    if target_end <= target_start or close_paren < 0:
        return None
    open_part = text[start:target_start]
    target = text[target_start:target_end]
    close_part = text[target_end : close_paren + 1]
    return open_part, target, close_part, close_paren + 1


def _find_dochint_close(text: str, start: int) -> int:
    length = len(text)
    pos = start
    while pos < length:
        if text[pos] == "`":
            code_end = _scan_inline_code_end(text, pos)
            pos = code_end if code_end >= 0 else pos + 1
            continue
        close_match = _DOC_HINT_CLOSE_PATTERN.match(text, pos)
        if close_match is not None:
            return close_match.end()
        pos += 1
    return -1


def expand_template_variables(text: str, variables: Mapping[str, str]) -> str:
    """在构建阶段展开 Markdown 正文与组件属性中的 ``{{key}}`` 模板变量。

    跳过 Markdown 代码块、行内反引号与 HTML 注释，未在 ``variables`` 中声明的变量保持原样。

    :param text: 原始 Markdown 文本。
    :param variables: 变量名称至替换文本的映射。
    :return: 展开模板变量后的 Markdown 文本。
    """
    if not variables or "{{" not in text:
        return text

    def _expand_chunk(chunk: str) -> str:
        parts: list[str] = []
        cursor = 0
        length = len(chunk)
        while cursor < length:
            if chunk.startswith("<!--", cursor):
                end = chunk.find("-->", cursor + 4)
                end = length if end < 0 else end + 3
                parts.append(chunk[cursor:end])
                cursor = end
                continue
            if chunk[cursor] == "`":
                code_end = _scan_inline_code_end(chunk, cursor)
                if code_end >= 0:
                    parts.append(chunk[cursor:code_end])
                    cursor = code_end
                    continue
                tick_end = cursor
                while tick_end < length and chunk[tick_end] == "`":
                    tick_end += 1
                parts.append(chunk[cursor:tick_end])
                cursor = tick_end
                continue
            if chunk.startswith("{{", cursor):
                match = _TEMPLATE_VAR_PATTERN.match(chunk, cursor)
                if match is not None:
                    value = variables.get(match.group(1))
                    if value is not None:
                        parts.append(value)
                        cursor = match.end()
                        continue
            parts.append(chunk[cursor])
            cursor += 1
        return "".join(parts)

    output: list[str] = []
    for is_fenced, chunk, _lineno in _split_fenced_chunks(text):
        output.append(chunk if is_fenced else _expand_chunk(chunk))
    return "".join(output)


def strip_doc_hints(text: str) -> str:
    """剥离 Markdown 文本中的 ``<DocHint>`` 标签及插槽内容，保留代码块与行内代码原样。

    :param text: 原始 Markdown 文本。
    :return: 移除 ``<DocHint>`` 后的纯文本。
    """
    if "<DocHint" not in text:
        return text

    def _strip_chunk(chunk: str) -> str:
        parts: list[str] = []
        cursor = 0
        length = len(chunk)
        while cursor < length:
            if chunk.startswith("<!--", cursor):
                end = chunk.find("-->", cursor + 4)
                end = length if end < 0 else end + 3
                parts.append(chunk[cursor:end])
                cursor = end
                continue
            if chunk[cursor] == "`":
                code_end = _scan_inline_code_end(chunk, cursor)
                if code_end >= 0:
                    parts.append(chunk[cursor:code_end])
                    cursor = code_end
                    continue
                tick_end = cursor
                while tick_end < length and chunk[tick_end] == "`":
                    tick_end += 1
                parts.append(chunk[cursor:tick_end])
                cursor = tick_end
                continue
            match = DOC_HINT_OPEN_PATTERN.match(chunk, cursor)
            if match is not None:
                found = _find_tag_end_from(chunk, match.end())
                if found is not None:
                    tag_end, self_closing = found
                    remove_end = tag_end
                    if not self_closing:
                        close_end = _find_dochint_close(chunk, tag_end)
                        if close_end >= 0:
                            remove_end = close_end
                    next_char = chunk[remove_end] if remove_end < length else ""
                    # 移除角标前用于分隔的水平空格，避免剥离后残留多余空白。
                    while parts and parts[-1] == " ":
                        parts.pop()
                    if parts and parts[-1].endswith(" "):
                        parts[-1] = parts[-1].rstrip(" ")
                    if next_char == " ":
                        prev_char = parts[-1][-1] if parts and parts[-1] else ""
                        if not prev_char or prev_char in _CJK_PUNCT or prev_char in "\r\n":
                            remove_end += 1
                    cursor = remove_end
                    continue
            parts.append(chunk[cursor])
            cursor += 1
        return "".join(parts)

    output: list[str] = []
    for is_fenced, chunk, _lineno in _split_fenced_chunks(text):
        output.append(chunk if is_fenced else _strip_chunk(chunk))
    return "".join(output)


def join_wrapped_text(left: str, right: str) -> str:
    """按中文排版规则拼接折行的 2 段文本，避免汉字词组被空格截断或全角标点旁产生多余空格。

    :param left: 前段文本。
    :param right: 后段文本。
    :return: 拼接后的单段文本。
    """
    head = left.strip()
    tail = right.strip()
    if not head:
        return tail
    if not tail:
        return head
    last_char = head[-1]
    first_char = tail[0]
    if last_char in _CJK_PUNCT or first_char in _CJK_PUNCT:
        return f"{head}{tail}"
    if _is_cjk_char(last_char) and _is_cjk_char(first_char):
        return f"{head}{tail}"
    return f"{head} {tail}"


def join_wrapped_lines(lines: Sequence[str]) -> str:
    """将多行折行文本按中文排版规则合并为单段连续文本。

    :param lines: 按顺序排列的多行文本片段。
    :return: 合并后的连续文本。
    """
    merged = ""
    for line in lines:
        merged = join_wrapped_text(merged, line)
    return merged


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
    stripped_hints = strip_doc_hints(text)
    custom = _CUSTOM_ANCHOR_PATTERN.search(stripped_hints)
    if custom:
        return custom.group(1).strip()
    cleaned = _MD_LINK_TEXT.sub(r"\1", stripped_hints).replace("`", "")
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
    cleaned_markdown = strip_doc_hints(markdown_text)
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    fence_char = ""
    fence_len = 0
    in_frontmatter = False
    for index, line in enumerate(cleaned_markdown.splitlines()):
        stripped = line.strip()
        if index == 0 and stripped == "---":
            in_frontmatter = True
            continue
        if in_frontmatter:
            if stripped == "---":
                in_frontmatter = False
            continue
        if fence_char:
            if _is_closing_fence(line, fence_char, fence_len):
                fence_char = ""
                fence_len = 0
            continue
        fence_info = _fence_delimiter(line)
        if fence_info is not None:
            fence_char, fence_len = fence_info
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

    提取前先剥离正文与标题中的 ``<DocHint>`` 标签，并跳过 ``<NoticeBox>`` 提示框块。

    :param markdown_text: Markdown 文本。
    :param fallback_title: 文档缺少一级标题时的回退标题。
    :return: 由标题与摘要组成的二元组。
    """
    cleaned_markdown = strip_doc_hints(markdown_text)
    title = fallback_title
    description = ""
    fence_char = ""
    fence_len = 0
    in_frontmatter = False
    in_notice_box = False
    for index, line in enumerate(cleaned_markdown.splitlines()):
        stripped = line.strip()
        if index == 0 and stripped == "---":
            in_frontmatter = True
            continue
        if in_frontmatter:
            if stripped == "---":
                in_frontmatter = False
            continue
        if fence_char:
            if _is_closing_fence(line, fence_char, fence_len):
                fence_char = ""
                fence_len = 0
            continue
        fence_info = _fence_delimiter(line)
        if fence_info is not None:
            fence_char, fence_len = fence_info
            continue
        if stripped.startswith("# ") and title == fallback_title:
            raw_title = _CUSTOM_ANCHOR_PATTERN.sub("", stripped[2:])
            title = _MD_LINK_TEXT.sub(r"\1", raw_title).replace("`", "").strip()
            continue
        if in_notice_box:
            if "</NoticeBox>" in stripped:
                in_notice_box = False
            continue
        if _NOTICE_BOX_OPEN_PATTERN.match(stripped):
            if "</NoticeBox>" not in stripped and not stripped.endswith("/>"):
                in_notice_box = True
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

    保留行内代码片段以及 ``<DocHint>``、``<NoticeBox>`` 主题组件标签原样。

    :param text: 待放入 Markdown 正文的说明文本。
    :return: 转义后的安全文本。
    """
    parts: list[str] = []
    plain: list[str] = []
    cursor = 0
    length = len(text)

    def _flush_plain() -> None:
        if not plain:
            return
        cleaned = html.escape("".join(plain), quote=False)
        cleaned = cleaned.replace("{{", "&#123;&#123;").replace("}}", "&#125;&#125;")
        parts.append(cleaned)
        plain.clear()

    while cursor < length:
        if text[cursor] == "`":
            code_end = _scan_inline_code_end(text, cursor)
            if code_end >= 0:
                _flush_plain()
                parts.append(text[cursor:code_end])
                cursor = code_end
                continue
        if text[cursor] == "<":
            close_match = _PRESERVED_VUE_CLOSE_PATTERN.match(text, cursor)
            if close_match is not None:
                _flush_plain()
                parts.append(close_match.group(0))
                cursor = close_match.end()
                continue
            open_match = _PRESERVED_VUE_OPEN_PATTERN.match(text, cursor)
            if open_match is not None:
                found = _find_tag_end_from(text, open_match.end())
                if found is not None:
                    tag_end, _self_closing = found
                    _flush_plain()
                    parts.append(text[cursor:tag_end])
                    cursor = tag_end
                    continue
        plain.append(text[cursor])
        cursor += 1

    _flush_plain()
    return "".join(parts)


def clean_docstring_inline(
    text: str,
    *,
    symbol_routes: Mapping[str, str] | None = None,
    current_route: str = "",
) -> str:
    """将单段 docstring 文本中的 RST 语法与 Sphinx 角色转换为安全 Markdown。

    :param text: 原始 docstring 单行或合并后的段落文本。
    :param symbol_routes: 可选符号名称至站内独立 API 路由的映射，用于将交叉引用转为页面链接。
    :param current_route: 当前页面路由，用于跳过指向自身页面的自链接。
    :return: 清理并转义后的 Markdown 行内文本。
    """
    if not text:
        return ""
    routes = symbol_routes or {}

    def _replace_role(match: re.Match[str]) -> str:
        role = match.group("role")
        raw_target = match.group("target").strip()
        short_mode = raw_target.startswith("~")
        target = raw_target[1:] if short_mode else raw_target
        display = target.rsplit(".", 1)[-1] if short_mode else target
        if role in {"class", "func", "exc"} and routes:
            route = routes.get(target) or routes.get(display)
            if route and route != current_route:
                return f"[`{display}`]({route})"
        return f"`{display}`"

    converted = _SPHINX_ROLE_PATTERN.sub(_replace_role, text)
    converted = _RST_DOUBLE_BACKTICK.sub(r"`\1`", converted)
    return escape_vue_prose(converted)


def clean_docstring_summary(
    docstring: str,
    *,
    symbol_routes: Mapping[str, str] | None = None,
    current_route: str = "",
) -> str:
    """提取 Python docstring 首段说明并转换为安全的 Markdown 行内文本。

    :param docstring: 原始 docstring 字符串。
    :param symbol_routes: 可选符号名称至站内独立 API 路由的映射。
    :param current_route: 当前页面路由。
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
        if stripped.startswith(_SPHINX_FIELD_START):
            break
        lines.append(stripped)
    if not lines:
        return ""
    return clean_docstring_inline(
        join_wrapped_lines(lines),
        symbol_routes=symbol_routes,
        current_route=current_route,
    )


def clean_docstring_body(
    docstring: str,
    *,
    symbol_routes: Mapping[str, str] | None = None,
    current_route: str = "",
) -> str:
    """将多段 docstring 正文（不包含 Sphinx 字段段）转换为安全的 Markdown 段落与列表。

    :param docstring: 已去除 Sphinx 字段段或完整的 docstring 文本。
    :param symbol_routes: 可选符号名称至站内独立 API 路由的映射。
    :param current_route: 当前页面路由。
    :return: 规范化并完成模板转义的多段 Markdown 文本。
    """
    if not docstring:
        return ""
    blocks: list[str] = []
    paragraph_lines: list[str] = []
    list_items: list[str] = []

    def _flush_paragraph() -> None:
        if paragraph_lines:
            merged = join_wrapped_lines(paragraph_lines)
            blocks.append(
                clean_docstring_inline(
                    merged,
                    symbol_routes=symbol_routes,
                    current_route=current_route,
                )
            )
            paragraph_lines.clear()

    def _flush_list() -> None:
        if list_items:
            rendered = [
                f"- {clean_docstring_inline(item, symbol_routes=symbol_routes, current_route=current_route)}"
                for item in list_items
            ]
            blocks.append("\n".join(rendered))
            list_items.clear()

    for raw in docstring.strip().splitlines():
        stripped = raw.strip()
        if stripped.startswith(_SPHINX_FIELD_START):
            break
        if not stripped:
            _flush_paragraph()
            _flush_list()
            continue
        if stripped.startswith(("- ", "* ")):
            _flush_paragraph()
            list_items.append(stripped[2:].strip())
            continue
        if list_items:
            list_items[-1] = join_wrapped_text(list_items[-1], stripped)
            continue
        paragraph_lines.append(stripped)

    _flush_paragraph()
    _flush_list()
    return "\n\n".join(blocks)


def rewrite_dochint_links(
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
    """将 ``<DocHint text="...">`` 属性中的相对链接重写为站内路由、静态资源或仓库源码地址。

    跳过 Markdown 代码块、行内反引号与 HTML 注释，保持正文其他部分原样。

    :param text: 原始 Markdown 文本。
    :param source_path: 当前文档绝对源路径。
    :param repo_root: 仓库根目录绝对路径。
    :param route_by_source: 文档源路径至站内路由的映射。
    :param image_by_source: 图片源路径至站内静态地址的映射。
    :param repo_url: 源码仓库地址，用于转换非文档类相对链接。
    :param path_exists: 可选的文件存在性检查函数，便于单元测试注入。
    :param path_is_dir: 可选的目录判断函数，便于单元测试注入。
    :return: 重写 ``<DocHint>`` 属性链接后的 Markdown 文本。
    """
    if "<DocHint" not in text:
        return text
    exists_fn = path_exists or (lambda path: path.exists())
    is_dir_fn = path_is_dir or (lambda path: path.is_dir())
    resolved_root = repo_root.resolve()

    def _rewrite_target(target: str) -> str:
        return _resolve_rewritten_target(
            target,
            source_path,
            resolved_root,
            route_by_source,
            image_by_source,
            repo_url,
            exists_fn,
            is_dir_fn,
        )

    def _rewrite_chunk(chunk: str) -> str:
        parts: list[str] = []
        cursor = 0
        length = len(chunk)
        while cursor < length:
            if chunk.startswith("<!--", cursor):
                end = chunk.find("-->", cursor + 4)
                end = length if end < 0 else end + 3
                parts.append(chunk[cursor:end])
                cursor = end
                continue
            if chunk[cursor] == "`":
                code_end = _scan_inline_code_end(chunk, cursor)
                if code_end >= 0:
                    parts.append(chunk[cursor:code_end])
                    cursor = code_end
                    continue
                tick_end = cursor
                while tick_end < length and chunk[tick_end] == "`":
                    tick_end += 1
                parts.append(chunk[cursor:tick_end])
                cursor = tick_end
                continue
            match = DOC_HINT_OPEN_PATTERN.match(chunk, cursor)
            if match is not None:
                found = _find_tag_end_from(chunk, match.end())
                if found is not None:
                    tag_end, _self_closing = found
                    open_tag = chunk[match.start() : tag_end]
                    parts.append(_rewrite_dochint_open_tag(open_tag, _rewrite_target))
                    cursor = tag_end
                    continue
            parts.append(chunk[cursor])
            cursor += 1
        return "".join(parts)

    output: list[str] = []
    for is_fenced, chunk, _lineno in _split_fenced_chunks(text):
        output.append(chunk if is_fenced else _rewrite_chunk(chunk))
    return "".join(output)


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
    """将 Markdown 正文与 ``<DocHint>`` 中的相对链接重写为站内路由、静态资源地址或仓库源码链接。

    跳过 Markdown 代码块、行内反引号与 HTML 注释，保持代码示例与注释内容原样。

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

    def _rewrite_target(target: str) -> str:
        return _resolve_rewritten_target(
            target,
            source_path,
            resolved_root,
            route_by_source,
            image_by_source,
            repo_url,
            exists_fn,
            is_dir_fn,
        )

    def _rewrite_chunk(chunk: str) -> str:
        parts: list[str] = []
        cursor = 0
        length = len(chunk)
        while cursor < length:
            if chunk.startswith("<!--", cursor):
                end = chunk.find("-->", cursor + 4)
                end = length if end < 0 else end + 3
                parts.append(chunk[cursor:end])
                cursor = end
                continue
            if chunk[cursor] == "`":
                code_end = _scan_inline_code_end(chunk, cursor)
                if code_end >= 0:
                    parts.append(chunk[cursor:code_end])
                    cursor = code_end
                    continue
                tick_end = cursor
                while tick_end < length and chunk[tick_end] == "`":
                    tick_end += 1
                parts.append(chunk[cursor:tick_end])
                cursor = tick_end
                continue
            hint_match = DOC_HINT_OPEN_PATTERN.match(chunk, cursor)
            if hint_match is not None:
                found = _find_tag_end_from(chunk, hint_match.end())
                if found is not None:
                    tag_end, _self_closing = found
                    open_tag = chunk[hint_match.start() : tag_end]
                    parts.append(_rewrite_dochint_open_tag(open_tag, _rewrite_target))
                    cursor = tag_end
                    continue
            if chunk[cursor] in {"!", "["}:
                link_match = _match_markdown_link(chunk, cursor, allow_image=True, allow_title=True)
                if link_match is not None:
                    open_part, target, close_part, link_end = link_match
                    if "![" in open_part[1:]:
                        open_part = (
                            open_part[0]
                            + _rewrite_inline_links(
                                open_part[1:-2],
                                _rewrite_target,
                                allow_image=True,
                                allow_title=True,
                            )
                            + open_part[-2:]
                        )
                    rewritten_target = _rewrite_target(target)
                    parts.append(f"{open_part}{rewritten_target}{close_part}")
                    cursor = link_end
                    continue
            parts.append(chunk[cursor])
            cursor += 1
        return "".join(parts)

    output: list[str] = []
    for is_fenced, chunk, _lineno in _split_fenced_chunks(text):
        output.append(chunk if is_fenced else _rewrite_chunk(chunk))
    return "".join(output)


def extract_markdown_links(text: str, *, start_lineno: int = 1) -> list[tuple[int, str, bool]]:
    """提取 Markdown 正文、``<DocHint>`` 属性与插槽以及原生 HTML ``href`` 中的全部链接。

    跳过 Markdown 代码块、行内反引号与 HTML 注释，并保留每条链接从 1 开始递增的行号。

    :param text: 待扫描的 Markdown 正文文本（不包含 YAML front matter）。
    :param start_lineno: ``text`` 首行在原文档中从 1 开始递增的行号。
    :return: 由行号、链接目标与是否为 HTML ``href`` 属性组成的三元组列表。
    """
    results: list[tuple[int, str, bool]] = []
    for is_fenced, chunk, chunk_lineno in _split_fenced_chunks(text, start_lineno=start_lineno):
        if is_fenced:
            continue
        newline_offsets = [idx for idx, char in enumerate(chunk) if char == "\n"]

        def _lineno_at(offset: int) -> int:
            return chunk_lineno + bisect_right(newline_offsets, offset - 1)

        cursor = 0
        length = len(chunk)
        while cursor < length:
            if chunk.startswith("<!--", cursor):
                end = chunk.find("-->", cursor + 4)
                cursor = length if end < 0 else end + 3
                continue
            if chunk[cursor] == "`":
                code_end = _scan_inline_code_end(chunk, cursor)
                if code_end >= 0:
                    cursor = code_end
                    continue
                while cursor < length and chunk[cursor] == "`":
                    cursor += 1
                continue
            hint_match = DOC_HINT_OPEN_PATTERN.match(chunk, cursor)
            if hint_match is not None:
                found = _find_tag_end_from(chunk, hint_match.end())
                if found is not None:
                    tag_end, _self_closing = found
                    open_tag = chunk[hint_match.start() : tag_end]
                    for val_start, _val_end, value in _iter_tag_text_attrs(open_tag):
                        for link_offset, target in _extract_inline_links(value, allow_image=False, allow_title=False):
                            results.append((_lineno_at(hint_match.start() + val_start + link_offset), target, False))
                    cursor = tag_end
                    continue
            if chunk[cursor] in {"!", "["}:
                link_match = _match_markdown_link(chunk, cursor, allow_image=True, allow_title=True)
                if link_match is not None:
                    open_part, target, _close_part, link_end = link_match
                    if "![" in open_part[1:]:
                        for inner_offset, inner_target in _extract_inline_links(
                            open_part[1:-2],
                            allow_image=True,
                            allow_title=True,
                        ):
                            results.append((_lineno_at(cursor + 1 + inner_offset), inner_target, False))
                    results.append((_lineno_at(cursor), target, False))
                    cursor = link_end
                    continue
            if chunk.startswith("href=", cursor) and (
                cursor == 0 or not (chunk[cursor - 1].isalnum() or chunk[cursor - 1] in "_:@.-")
            ):
                href_match = _HTML_HREF_ATTR_PATTERN.match(chunk, cursor)
                if href_match is not None:
                    results.append((_lineno_at(cursor), href_match.group(2), True))
                    cursor = href_match.end()
                    continue
            cursor += 1
    return results


def _rewrite_dochint_open_tag(open_tag: str, rewrite_target: Callable[[str], str]) -> str:
    attrs = _iter_tag_text_attrs(open_tag)
    if not attrs:
        return open_tag
    pieces: list[str] = []
    last = 0
    for val_start, val_end, value in attrs:
        pieces.append(open_tag[last:val_start])
        # DocHint.vue 仅解析标准行内链接，此处关闭图片与带标题链接匹配。
        pieces.append(_rewrite_inline_links(value, rewrite_target, allow_image=False, allow_title=False))
        last = val_end
    pieces.append(open_tag[last:])
    return "".join(pieces)


def _rewrite_inline_links(
    text: str,
    rewrite_target: Callable[[str], str],
    *,
    allow_image: bool,
    allow_title: bool,
) -> str:
    parts: list[str] = []
    cursor = 0
    length = len(text)
    while cursor < length:
        if text[cursor] == "`":
            code_end = _scan_inline_code_end(text, cursor)
            if code_end >= 0:
                parts.append(text[cursor:code_end])
                cursor = code_end
                continue
            tick_end = cursor
            while tick_end < length and text[tick_end] == "`":
                tick_end += 1
            parts.append(text[cursor:tick_end])
            cursor = tick_end
            continue
        if text[cursor] == "[" or (allow_image and text[cursor] == "!"):
            link_match = _match_markdown_link(text, cursor, allow_image=allow_image, allow_title=allow_title)
            if link_match is not None:
                open_part, target, close_part, link_end = link_match
                parts.append(f"{open_part}{rewrite_target(target)}{close_part}")
                cursor = link_end
                continue
        parts.append(text[cursor])
        cursor += 1
    return "".join(parts)


def _extract_inline_links(
    text: str,
    *,
    allow_image: bool,
    allow_title: bool,
) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    cursor = 0
    length = len(text)
    while cursor < length:
        if text[cursor] == "`":
            code_end = _scan_inline_code_end(text, cursor)
            if code_end >= 0:
                cursor = code_end
                continue
            while cursor < length and text[cursor] == "`":
                cursor += 1
            continue
        if text[cursor] == "[" or (allow_image and text[cursor] == "!"):
            link_match = _match_markdown_link(text, cursor, allow_image=allow_image, allow_title=allow_title)
            if link_match is not None:
                _open_part, target, _close_part, link_end = link_match
                found.append((cursor, target))
                cursor = link_end
                continue
        cursor += 1
    return found


def _resolve_rewritten_target(
    target: str,
    source_path: Path,
    repo_root: Path,
    route_by_source: Mapping[Path, str],
    image_by_source: Mapping[Path, str],
    repo_url: str,
    exists_fn: Callable[[Path], bool],
    is_dir_fn: Callable[[Path], bool],
) -> str:
    if not target or target.startswith(("/", "#")) or SCHEME_PATTERN.match(target):
        return target
    path_part, hash_mark, anchor = target.partition("#")
    path_part, query_mark, query = path_part.partition("?")
    if not path_part:
        return target
    resolved = (source_path.parent / unquote(path_part)).resolve()
    suffix = f"{query_mark}{query}" if query_mark else ""
    suffix += f"{hash_mark}{anchor}" if hash_mark else ""

    route = route_by_source.get(resolved)
    if route is not None:
        return f"{route}{suffix}"
    asset_url = image_by_source.get(resolved)
    if asset_url is not None:
        return f"{asset_url}{suffix}"
    # 指向仓库中非文档文件（例如 LICENSE 或示例脚本）的相对链接转换为 GitHub 源码地址，避免断链。
    if resolved.is_relative_to(repo_root) and exists_fn(resolved):
        rel_posix = resolved.relative_to(repo_root).as_posix()
        kind = "tree" if is_dir_fn(resolved) else "blob"
        return f"{repo_url.rstrip('/')}/{kind}/master/{rel_posix}{suffix}"
    return target
