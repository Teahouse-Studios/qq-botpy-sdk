"""公开 API 数据模型的 Markdown 渲染器。

该模块读取 ``ApiModule`` 与 ``ProjectMetadata`` 并生成 ``RenderedPage``，独立于源码文件与 AST 解析。
"""

from __future__ import annotations

from collections.abc import Sequence

from .markdown import (
    clean_docstring_summary,
    dest_to_route,
    ensure_frontmatter,
    extract_headings,
    slugify_heading,
)
from .models import ApiModule, ApiSectionSpec, ProjectMetadata, RenderedPage, SiteConfig


def render_api_pages(
    metadata: ProjectMetadata,
    modules: Sequence[ApiModule],
    site_config: SiteConfig,
) -> list[RenderedPage]:
    """将提取出的公开 API 模块按配置分节渲染为概览页与各分节参考页。

    :param metadata: 项目元数据。
    :param modules: 公开 API 模块列表。
    :param site_config: 声明式站点配置。
    :return: 包含 ``api/index.md`` 与各分节页面的列表。
    """
    by_section: dict[str, list[ApiModule]] = {}
    for module in modules:
        by_section.setdefault(module.section, []).append(module)

    grouped: list[tuple[ApiSectionSpec, list[ApiModule]]] = []
    for section in site_config.api_sections:
        section_modules = by_section.get(section.key, [])
        if section_modules:
            grouped.append((section, section_modules))

    pages = [render_api_index(metadata, grouped)]
    for section, section_modules in grouped:
        pages.append(render_api_section(section, section_modules))
    return pages


def render_api_index(
    metadata: ProjectMetadata,
    sections: Sequence[tuple[ApiSectionSpec, Sequence[ApiModule]]],
) -> RenderedPage:
    """渲染 ``api/index.md`` 公开 API 概览页面。

    :param metadata: 项目元数据。
    :param sections: 按分节分组的模块列表。
    :return: 渲染完成的概览页面对象。
    """
    lines = [
        "# API 参考",
        "",
        (
            "本文整理了 `qq-botpy-sdk` 当前导出的公开模块索引与基础依赖信息，"
            "各分节页面在文档构建阶段从 `botpy/` 源码自动提取。"
        ),
        "",
        "## 版本与环境",
        "",
        f"- 当前包版本：`v{metadata.version}`",
        f"- Python 版本要求：`{metadata.requires_python}`",
        "- 导入包名：`botpy`",
        "",
    ]
    if metadata.dependencies:
        lines.extend(["## 核心运行时依赖", ""])
        for dependency in metadata.dependencies:
            lines.append(f"- `{dependency}`")
        lines.append("")

    if metadata.optional_dependencies:
        lines.extend(["## 可选依赖组", "", "| 依赖组 | 安装命令 | 包含依赖 |", "| --- | --- | --- |"])
        for group_name, group_deps in metadata.optional_dependencies.items():
            joined = "、".join(f"`{item}`" for item in group_deps)
            lines.append(f'| `{group_name}` | `pip install "{metadata.name}[{group_name}]"` | {joined} |')
        lines.append("")

    lines.extend(["## 模块索引", "", "| 分节 | 模块数 | 覆盖范围 |", "| --- | --- | --- |"])
    for section, modules in sections:
        lines.append(f"| [{section.title}](/api/{section.key}) | {len(modules)} | {section.summary} |")
    lines.append("")

    for section, modules in sections:
        lines.extend([f"### {section.title}", ""])
        for module in modules:
            anchor = slugify_heading(module.module_name)
            summary_text = clean_docstring_summary(module.summary)
            desc = f"：{summary_text}" if summary_text else ""
            lines.append(f"- [`{module.module_name}`](/api/{section.key}#{anchor}){desc}")
        lines.append("")

    description = "qq-botpy-sdk 公开模块、类、函数与常量签名参考索引。"
    content = ensure_frontmatter(
        "\n".join(lines).rstrip() + "\n",
        title="API 参考",
        description=description,
    )
    return RenderedPage(
        dest_rel="api/index.md",
        route=dest_to_route("api/index.md"),
        title="API 概览",
        description=description,
        category="api",
        content=content,
        headings=extract_headings(content),
    )


def render_api_section(
    section: ApiSectionSpec,
    modules: Sequence[ApiModule],
) -> RenderedPage:
    """渲染单个 API 分节页面。

    :param section: 分节声明。
    :param modules: 该分节包含的公开模块列表。
    :return: 渲染完成的分节页面对象。
    """
    lines = [
        f"# {section.title}",
        "",
        f"本文整理了{section.title}相关的公开模块、类、函数与常量签名，内容在文档构建阶段从源码静态提取，涵盖{section.summary}。",
        "",
        "## 目录",
        "",
    ]
    for module in modules:
        lines.append(f"- `{module.module_name}`")
    lines.append("")

    for module in modules:
        lines.extend([f"## `{module.module_name}`", ""])
        module_summary = clean_docstring_summary(module.summary)
        if module_summary:
            lines.extend([module_summary, ""])
        lines.extend([f"源码位置：`{module.relative_path}`", ""])

        for api_class in module.classes:
            bases = f"({', '.join(api_class.bases)})" if api_class.bases else ""
            lines.extend([f"### `{api_class.name}`", ""])
            class_summary = clean_docstring_summary(api_class.summary)
            if class_summary:
                lines.extend([class_summary, ""])
            signature_lines = [f"class {api_class.name}{bases}:"]
            if api_class.methods:
                for method in api_class.methods:
                    signature_lines.append(f"    {method.signature}: ...")
            else:
                signature_lines.append("    ...")
            lines.extend(["```python", *signature_lines, "```", ""])
            documented_methods = [
                (item.name, clean_docstring_summary(item.summary))
                for item in api_class.methods
                if clean_docstring_summary(item.summary)
            ]
            if documented_methods:
                lines.append("说明：")
                lines.append("")
                for method_name, method_summary in documented_methods:
                    lines.append(f"- `{method_name}`：{method_summary}")
                lines.append("")

        for api_func in module.functions:
            lines.extend([f"### `{api_func.name}`", ""])
            func_summary = clean_docstring_summary(api_func.summary)
            if func_summary:
                lines.extend([func_summary, ""])
            lines.extend(["```python", f"{api_func.signature}: ...", "```", ""])

        if module.constants:
            lines.extend(["### 公开常量", "", "```python"])
            for constant in module.constants:
                annotation = f": {constant.type_annotation}" if constant.type_annotation else ""
                assignment = f" = {constant.value_repr}" if constant.value_repr else ""
                lines.append(f"{constant.name}{annotation}{assignment}")
            lines.extend(["```", ""])

    dest_rel = f"api/{section.key}.md"
    description = f"{section.title}公开接口参考，涵盖{section.summary}。"
    content = ensure_frontmatter(
        "\n".join(lines).rstrip() + "\n",
        title=f"API 参考 · {section.title}",
        description=description,
    )
    return RenderedPage(
        dest_rel=dest_rel,
        route=dest_to_route(dest_rel),
        title=section.title,
        description=description,
        category="api",
        content=content,
        headings=extract_headings(content),
    )
