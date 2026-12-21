"""公开 API 数据模型的单页化 Markdown 渲染器。

每个公开类与公开函数各生成独立一页文章，每个包含常量的领域生成独立的模块常量页，
并生成 ``api/index.md`` 导出索引页，全部链接均指向独立页面路由。
"""

from __future__ import annotations

import ast
import html
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .markdown import (
    clean_docstring_body,
    clean_docstring_inline,
    clean_docstring_summary,
    dest_to_route,
    ensure_frontmatter,
    extract_headings,
)
from .models import (
    ApiAttribute,
    ApiClass,
    ApiConstant,
    ApiMember,
    ApiModule,
    ApiParameter,
    ApiRaise,
    ApiSectionSpec,
    ProjectMetadata,
    RenderedPage,
    SiteConfig,
)

_API_SLUG_STRIP = re.compile(r"[^a-z0-9-]+")
_MD_LINK_STRIP = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_API_OUTLINE = [2, 4]


@dataclass(frozen=True)
class _PlannedSymbolPage:
    kind: str
    section: ApiSectionSpec
    module: ApiModule
    name: str
    dest_rel: str
    route: str
    disambiguated: bool
    api_class: ApiClass | None = None
    api_function: ApiMember | None = None


@dataclass(frozen=True)
class _PlannedConstantsPage:
    section: ApiSectionSpec
    modules: tuple[ApiModule, ...]
    dest_rel: str
    route: str


def api_symbol_slug(name: str) -> str:
    """将 API 符号名称或模块路径转换为稳定的小写 URL 片段。

    :param name: 类名、函数名称或点分模块路径。
    :return: 仅包含小写字母、数字与连字符的片段字符串。
    """
    normalized = name.lower().replace(".", "-").replace("_", "-")
    return _API_SLUG_STRIP.sub("", normalized).strip("-")


def render_api_pages(
    metadata: ProjectMetadata,
    modules: Sequence[ApiModule],
    site_config: SiteConfig,
) -> list[RenderedPage]:
    """将提取出的公开 API 模块渲染为索引页与全部独立单页参考文档。

    :param metadata: 项目元数据。
    :param modules: 公开 API 模块列表。
    :param site_config: 声明式站点配置。
    :return: 以 ``api/index.md`` 为首，随后按领域顺序排列的全部独立 API 页面列表。
    """
    by_section: dict[str, list[ApiModule]] = {}
    for module in modules:
        by_section.setdefault(module.section, []).append(module)

    grouped: list[tuple[ApiSectionSpec, list[ApiModule]]] = []
    for section in site_config.api_sections:
        section_modules = sorted(by_section.get(section.key, []), key=lambda item: item.module_name)
        if section_modules:
            grouped.append((section, section_modules))

    symbol_pages, constants_by_section, symbol_routes = _plan_api_pages(grouped)
    index_page = render_api_index(
        metadata,
        grouped,
        symbol_pages=symbol_pages,
        constants_by_section=constants_by_section,
    )

    pages: list[RenderedPage] = [index_page]
    pages_by_section: dict[str, list[_PlannedSymbolPage]] = {}
    for item in symbol_pages:
        pages_by_section.setdefault(item.section.key, []).append(item)

    for section, _section_modules in grouped:
        planned_items = pages_by_section.get(section.key, [])
        class_items = sorted(
            (item for item in planned_items if item.kind == "class"),
            key=lambda item: (item.name.lower(), item.module.module_name),
        )
        func_items = sorted(
            (item for item in planned_items if item.kind == "function"),
            key=lambda item: (item.name.lower(), item.module.module_name),
        )
        for item in class_items:
            assert item.api_class is not None
            pages.append(
                render_api_class_page(
                    item.api_class,
                    item.module,
                    item.section,
                    dest_rel=item.dest_rel,
                    disambiguated=item.disambiguated,
                    symbol_routes=symbol_routes,
                )
            )
        for item in func_items:
            assert item.api_function is not None
            pages.append(
                render_api_function_page(
                    item.api_function,
                    item.module,
                    item.section,
                    dest_rel=item.dest_rel,
                    disambiguated=item.disambiguated,
                    symbol_routes=symbol_routes,
                )
            )
        constants_plan = constants_by_section.get(section.key)
        if constants_plan is not None:
            pages.append(
                render_api_constants_page(constants_plan.section, constants_plan.modules, constants_plan.dest_rel)
            )

    return pages


def render_api_index(
    metadata: ProjectMetadata,
    sections: Sequence[tuple[ApiSectionSpec, Sequence[ApiModule]]],
    *,
    symbol_pages: Sequence[_PlannedSymbolPage] | None = None,
    constants_by_section: Mapping[str, _PlannedConstantsPage] | None = None,
) -> RenderedPage:
    """渲染 ``api/index.md`` 公开 API 导出索引页。

    :param metadata: 项目元数据。
    :param sections: 按领域分组的模块列表。
    :param symbol_pages: 可选的已规划独立页面列表，省略时按传入 ``sections`` 自动规划。
    :param constants_by_section: 可选的按领域规划常量页映射，省略时自动规划。
    :return: 渲染完成的导出索引页面对象。
    """
    if symbol_pages is None or constants_by_section is None:
        planned_symbols, planned_constants, _ = _plan_api_pages(sections)
    else:
        planned_symbols = list(symbol_pages)
        planned_constants = dict(constants_by_section)

    by_module: dict[str, list[_PlannedSymbolPage]] = {}
    count_by_section: dict[str, int] = {}
    for item in planned_symbols:
        by_module.setdefault(item.module.module_name, []).append(item)
        count_by_section[item.section.key] = count_by_section.get(item.section.key, 0) + 1
    for sec_key in planned_constants:
        count_by_section[sec_key] = count_by_section.get(sec_key, 0) + 1

    lines = [
        "# API 导出索引",
        "",
        (
            f"本页整理了 `{metadata.name}` 的全部公开接口索引。"
            "各参考页均在构建阶段从 `botpy/` 源码静态提取，你可以从侧边栏按领域展开查阅。"
        ),
        "",
        "## 运行环境",
        "",
        f"- 当前版本：`v{metadata.version}`",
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

    if sections:
        lines.extend(
            ["## 领域总览", "", "| 领域 | 公开模块数 | 独立 API 页面数 | 覆盖范围 |", "| --- | --- | --- | --- |"]
        )
        for section, sec_modules in sections:
            page_total = count_by_section.get(section.key, 0)
            lines.append(f"| {section.title} | {len(sec_modules)} | {page_total} | {section.summary} |")
        lines.append("")

    for section, sec_modules in sections:
        lines.extend([f"## {section.title}", "", f"{section.summary}。", ""])
        sec_const_plan = planned_constants.get(section.key)
        for module in sec_modules:
            lines.extend([f"### `{module.module_name}`", ""])
            mod_summary = clean_docstring_summary(module.summary)
            if mod_summary:
                lines.extend([mod_summary, ""])
            mod_items = by_module.get(module.module_name, [])
            class_entries = sorted((item for item in mod_items if item.kind == "class"), key=lambda x: x.name.lower())
            func_entries = sorted((item for item in mod_items if item.kind == "function"), key=lambda x: x.name.lower())
            for item in class_entries:
                assert item.api_class is not None
                desc = clean_docstring_summary(item.api_class.summary)
                suffix = f"：{desc}" if desc else ""
                lines.append(f"- [`{item.name}`]({item.route})（类）{suffix}")
            for item in func_entries:
                assert item.api_function is not None
                desc = clean_docstring_summary(item.api_function.summary)
                suffix = f"：{desc}" if desc else ""
                lines.append(f"- [`{item.name}`]({item.route})（函数）{suffix}")
            if module.constants and sec_const_plan is not None:
                sample_names = "、".join(f"`{const.name}`" for const in module.constants[:4])
                extra = f" 等 {len(module.constants)} 项" if len(module.constants) > 4 else ""
                lines.append(f"- [模块常量]({sec_const_plan.route})（包含 {sample_names}{extra}）")
            lines.append("")

    description = f"{metadata.name} 全部公开接口的独立 API 参考页索引。"
    content = ensure_frontmatter(
        "\n".join(lines).rstrip() + "\n",
        title="API 导出索引",
        description=description,
        extra={"outline": _API_OUTLINE},
    )
    return RenderedPage(
        dest_rel="api/index.md",
        route=dest_to_route("api/index.md"),
        title="API 导出索引",
        description=description,
        category="api",
        content=content,
        headings=extract_headings(content),
    )


def render_api_class_page(
    api_class: ApiClass,
    module: ApiModule,
    section: ApiSectionSpec,
    *,
    dest_rel: str,
    disambiguated: bool = False,
    symbol_routes: Mapping[str, str] | None = None,
) -> RenderedPage:
    """将单个公开类渲染为独立 API 参考页面。

    :param api_class: 公开类数据模型。
    :param module: 类所属的公开模块模型。
    :param section: 所属 API 领域分组声明。
    :param dest_rel: 相对于站点源码根目录的输出路径。
    :param disambiguated: 当存在跨模块同名类时设为 ``True``，在页面元数据标题中附加模块路径区分。
    :param symbol_routes: 可选符号名称至独立页面路由的映射，用于将基类与交叉引用转为链接。
    :return: 渲染完成的类参考页面对象。
    """
    route = dest_to_route(dest_rel)
    routes = symbol_routes or {}
    import_module = _preferred_import_module(
        api_class.import_paths, module.symbol_imports.get(api_class.name, ()), module
    )

    lines: list[str] = [
        f"# `{api_class.name}`",
        "",
        f"类，所属模块为 `{module.module_name}`，源码位于 `{module.relative_path}`。",
        "",
    ]

    if api_class.bases:
        base_tokens = [_format_base_reference(base, routes, route) for base in api_class.bases]
        lines.extend([f"继承自 {'、'.join(base_tokens)}。", ""])

    lines.extend(["导入方式：", "", "```python", f"from {import_module} import {api_class.name}", "```", ""])

    body_text = clean_docstring_body(
        api_class.description or api_class.summary,
        symbol_routes=routes,
        current_route=route,
    )
    if body_text:
        lines.extend([body_text, ""])

    init_member = next((method for method in api_class.methods if method.name == "__init__"), None)
    public_methods = [method for method in api_class.methods if method.name != "__init__"]

    if init_member is not None:
        lines.extend(["## 构造签名", ""])
        init_body = clean_docstring_body(
            init_member.description or init_member.summary,
            symbol_routes=routes,
            current_route=route,
        )
        if init_body:
            lines.extend([init_body, ""])
        lines.extend(["```python", f"{init_member.signature}: ...", "```", ""])
        _append_parameter_section(lines, init_member.parameters, routes, route)
        _append_raises_section(lines, init_member.raises, routes, route)

    if api_class.attributes:
        lines.extend(["## 属性", ""])
        bases_suffix = f"({', '.join(api_class.bases)})" if api_class.bases else ""
        attr_code_lines = [f"class {api_class.name}{bases_suffix}:"]
        for attr in api_class.attributes:
            attr_code_lines.append(f"    {_format_attribute_code(attr)}")
        lines.extend(["```python", *attr_code_lines, "```", "", "说明：", ""])
        for attr in api_class.attributes:
            lines.append(_format_attribute_bullet(attr, routes, route))
        lines.append("")
    elif init_member is None and not public_methods:
        bases_suffix = f"({', '.join(api_class.bases)})" if api_class.bases else ""
        lines.extend(["## 定义", "", "```python", f"class {api_class.name}{bases_suffix}: ...", "```", ""])

    for method in public_methods:
        lines.extend([f"## `{api_class.name}.{method.name}`", ""])
        method_body = clean_docstring_body(
            method.description or method.summary,
            symbol_routes=routes,
            current_route=route,
        )
        if method_body:
            lines.extend([method_body, ""])
        lines.extend(["```python", f"{method.signature}: ...", "```", ""])
        _append_parameter_section(lines, method.parameters, routes, route)
        _append_return_section(lines, method.return_type, method.return_description, routes, route)
        _append_raises_section(lines, method.raises, routes, route)

    frontmatter_title = f"{api_class.name} · {module.module_name}" if disambiguated else api_class.name
    plain_summary = _plain_meta_description(
        api_class.summary,
        fallback=f"{module.module_name}.{api_class.name} 类参考说明。",
    )
    content = ensure_frontmatter(
        "\n".join(lines).rstrip() + "\n",
        title=frontmatter_title,
        description=plain_summary,
        extra={"outline": _API_OUTLINE},
    )
    return RenderedPage(
        dest_rel=dest_rel,
        route=route,
        title=api_class.name,
        description=plain_summary,
        category="api",
        content=content,
        headings=extract_headings(content),
        group=section.key,
    )


def render_api_function_page(
    api_func: ApiMember,
    module: ApiModule,
    section: ApiSectionSpec,
    *,
    dest_rel: str,
    disambiguated: bool = False,
    symbol_routes: Mapping[str, str] | None = None,
) -> RenderedPage:
    """将单个模块级公开函数渲染为独立 API 参考页面。

    :param api_func: 公开函数数据模型。
    :param module: 函数所属的公开模块模型。
    :param section: 所属 API 领域分组声明。
    :param dest_rel: 相对于站点源码根目录的输出路径。
    :param disambiguated: 当存在同名函数时设为 ``True``，在页面元数据标题中附加模块路径区分。
    :param symbol_routes: 可选符号名称至独立页面路由的映射。
    :return: 渲染完成的函数参考页面对象。
    """
    route = dest_to_route(dest_rel)
    routes = symbol_routes or {}
    import_module = _preferred_import_module((), module.symbol_imports.get(api_func.name, ()), module)

    lines = [
        f"# `{api_func.name}`",
        "",
        f"函数，所属模块为 `{module.module_name}`，源码位于 `{module.relative_path}`。",
        "",
        "导入方式：",
        "",
        "```python",
        f"from {import_module} import {api_func.name}",
        "```",
        "",
    ]

    func_body = clean_docstring_body(
        api_func.description or api_func.summary,
        symbol_routes=routes,
        current_route=route,
    )
    if func_body:
        lines.extend([func_body, ""])

    lines.extend(["## 签名", "", "```python", f"{api_func.signature}: ...", "```", ""])
    if api_func.parameters:
        lines.extend(["## 参数", ""])
        for param in api_func.parameters:
            lines.append(_format_parameter_bullet(param, routes, route))
        lines.append("")

    if api_func.return_description or (api_func.return_type and api_func.return_type != "None"):
        lines.extend(["## 返回值", ""])
        lines.append(_format_return_bullet(api_func.return_type, api_func.return_description, routes, route))
        lines.append("")

    if api_func.raises:
        lines.extend(["## 异常", ""])
        for item in api_func.raises:
            lines.append(_format_raise_bullet(item, routes, route))
        lines.append("")

    frontmatter_title = f"{api_func.name} · {module.module_name}" if disambiguated else api_func.name
    plain_summary = _plain_meta_description(
        api_func.summary,
        fallback=f"{module.module_name}.{api_func.name} 函数参考说明。",
    )
    content = ensure_frontmatter(
        "\n".join(lines).rstrip() + "\n",
        title=frontmatter_title,
        description=plain_summary,
        extra={"outline": _API_OUTLINE},
    )
    return RenderedPage(
        dest_rel=dest_rel,
        route=route,
        title=api_func.name,
        description=plain_summary,
        category="api",
        content=content,
        headings=extract_headings(content),
        group=section.key,
    )


def render_api_constants_page(
    section: ApiSectionSpec,
    modules: Sequence[ApiModule],
    dest_rel: str,
) -> RenderedPage:
    """将单个领域下的模块级公开常量渲染为独立页面。

    :param section: API 领域分组声明。
    :param modules: 该领域内包含公开常量的模块列表。
    :param dest_rel: 相对于站点源码根目录的输出路径。
    :return: 渲染完成的模块常量参考页面对象。
    """
    route = dest_to_route(dest_rel)
    page_title = f"{section.title} · 模块常量"
    lines = [
        f"# {page_title}",
        "",
        f"本页整理了{section.title}中公开导出的模块常量。",
        "",
    ]

    for module in modules:
        if not module.constants:
            continue
        lines.extend([f"## `{module.module_name}`", ""])
        mod_summary = clean_docstring_summary(module.summary)
        if mod_summary:
            lines.extend([mod_summary, ""])
        lines.extend([f"源码位于 `{module.relative_path}`。", ""])

        const_code_lines = [_format_constant_code(const) for const in module.constants]
        lines.extend(["```python", *const_code_lines, "```", "", "说明：", ""])
        for const in module.constants:
            lines.append(_format_constant_bullet(const))
        lines.append("")

    description = f"{section.title}公开模块常量参考。"
    content = ensure_frontmatter(
        "\n".join(lines).rstrip() + "\n",
        title=page_title,
        description=description,
        extra={"outline": _API_OUTLINE},
    )
    return RenderedPage(
        dest_rel=dest_rel,
        route=route,
        title="模块常量",
        description=description,
        category="api",
        content=content,
        headings=extract_headings(content),
        group=section.key,
    )


def _plan_api_pages(
    sections: Sequence[tuple[ApiSectionSpec, Sequence[ApiModule]]],
) -> tuple[list[_PlannedSymbolPage], dict[str, _PlannedConstantsPage], dict[str, str]]:
    used_paths: set[str] = {"api/index.md"}
    planned: list[_PlannedSymbolPage] = []
    constants_by_section: dict[str, _PlannedConstantsPage] = {}

    # 预先保留领域常量页路径，避免与类或函数文件名冲突。
    for section, sec_modules in sections:
        const_modules = tuple(module for module in sec_modules if module.constants)
        if not const_modules:
            continue
        const_dest = f"api/{api_symbol_slug(section.key)}-constants.md"
        used_paths.add(const_dest)
        constants_by_section[section.key] = _PlannedConstantsPage(
            section=section,
            modules=const_modules,
            dest_rel=const_dest,
            route=dest_to_route(const_dest),
        )

    for section, sec_modules in sections:
        for module in sec_modules:
            for api_class in module.classes:
                dest_rel, disambiguated = _allocate_symbol_dest(api_class.name, module.module_name, used_paths)
                planned.append(
                    _PlannedSymbolPage(
                        kind="class",
                        section=section,
                        module=module,
                        name=api_class.name,
                        dest_rel=dest_rel,
                        route=dest_to_route(dest_rel),
                        disambiguated=disambiguated,
                        api_class=api_class,
                    )
                )
            for api_func in module.functions:
                dest_rel, disambiguated = _allocate_symbol_dest(api_func.name, module.module_name, used_paths)
                planned.append(
                    _PlannedSymbolPage(
                        kind="function",
                        section=section,
                        module=module,
                        name=api_func.name,
                        dest_rel=dest_rel,
                        route=dest_to_route(dest_rel),
                        disambiguated=disambiguated,
                        api_function=api_func,
                    )
                )

    symbol_routes = _build_symbol_route_table(planned)
    return planned, constants_by_section, symbol_routes


def _allocate_symbol_dest(name: str, module_name: str, used_paths: set[str]) -> tuple[str, bool]:
    base_slug = api_symbol_slug(name) or "symbol"
    candidate = f"api/{base_slug}.md"
    if candidate not in used_paths:
        used_paths.add(candidate)
        return candidate, False

    short_module = module_name.split(".", 1)[1] if "." in module_name else module_name
    module_slug = api_symbol_slug(short_module)
    disambiguated_slug = f"{module_slug}-{base_slug}" if module_slug else base_slug
    candidate = f"api/{disambiguated_slug}.md"
    suffix = 2
    while candidate in used_paths:
        candidate = f"api/{disambiguated_slug}-{suffix}.md"
        suffix += 1
    used_paths.add(candidate)
    return candidate, True


def _build_symbol_route_table(planned: Sequence[_PlannedSymbolPage]) -> dict[str, str]:
    routes: dict[str, str] = {}
    short_counts: dict[str, int] = {}
    for item in planned:
        short_counts[item.name] = short_counts.get(item.name, 0) + 1
        routes[f"{item.module.module_name}.{item.name}"] = item.route
        import_paths = (
            item.api_class.import_paths if item.api_class is not None else item.module.symbol_imports.get(item.name, ())
        )
        for pkg_path in import_paths:
            routes.setdefault(f"{pkg_path}.{item.name}", item.route)
    for item in planned:
        if short_counts.get(item.name) == 1:
            routes[item.name] = item.route
    return routes


def _preferred_import_module(
    class_imports: Sequence[str],
    module_imports: Sequence[str],
    module: ApiModule,
) -> str:
    for candidate_list in (class_imports, module_imports):
        if candidate_list:
            return candidate_list[0]
    return module.module_name


def _format_base_reference(base: str, routes: Mapping[str, str], current_route: str) -> str:
    target = routes.get(base)
    if target and target != current_route:
        return f"[`{base}`]({target})"
    return f"`{base}`"


def _append_parameter_section(
    lines: list[str],
    parameters: Sequence[ApiParameter],
    routes: Mapping[str, str],
    current_route: str,
) -> None:
    if not parameters:
        return
    lines.extend(["参数：", ""])
    for param in parameters:
        lines.append(_format_parameter_bullet(param, routes, current_route))
    lines.append("")


def _append_return_section(
    lines: list[str],
    return_type: str,
    return_description: str,
    routes: Mapping[str, str],
    current_route: str,
) -> None:
    if not return_description and (not return_type or return_type == "None"):
        return
    lines.extend(["返回值：", "", _format_return_bullet(return_type, return_description, routes, current_route), ""])


def _append_raises_section(
    lines: list[str],
    raises: Sequence[ApiRaise],
    routes: Mapping[str, str],
    current_route: str,
) -> None:
    if not raises:
        return
    lines.extend(["异常：", ""])
    for item in raises:
        lines.append(_format_raise_bullet(item, routes, current_route))
    lines.append("")


def _format_parameter_bullet(
    param: ApiParameter,
    routes: Mapping[str, str],
    current_route: str,
) -> str:
    details: list[str] = []
    if param.type_annotation:
        details.append(f"`{param.type_annotation}`")
    if param.default:
        details.append(f"默认 `{param.default}`")
    suffix = f"（{'，'.join(details)}）" if details else ""
    desc = clean_docstring_inline(param.description, symbol_routes=routes, current_route=current_route)
    desc_part = f"：{desc}" if desc else ""
    return f"- `{param.name}`{suffix}{desc_part}"


def _format_return_bullet(
    return_type: str,
    return_description: str,
    routes: Mapping[str, str],
    current_route: str,
) -> str:
    desc = clean_docstring_inline(return_description, symbol_routes=routes, current_route=current_route)
    if return_type and desc:
        return f"- `{return_type}`：{desc}"
    if return_type:
        return f"- `{return_type}`"
    return f"- {desc}"


def _format_raise_bullet(
    item: ApiRaise,
    routes: Mapping[str, str],
    current_route: str,
) -> str:
    exc_ref = _format_base_reference(item.exception, routes, current_route)
    desc = clean_docstring_inline(item.description, symbol_routes=routes, current_route=current_route)
    return f"- {exc_ref}：{desc}" if desc else f"- {exc_ref}"


def _format_attribute_code(attr: ApiAttribute) -> str:
    annotation = f": {attr.type_annotation}" if attr.type_annotation else ""
    if not attr.default:
        return f"{attr.name}{annotation}"
    safe_default = attr.default if _is_valid_python_expr(attr.default) else "..."
    return f"{attr.name}{annotation} = {safe_default}"


def _format_attribute_bullet(
    attr: ApiAttribute,
    routes: Mapping[str, str],
    current_route: str,
) -> str:
    details: list[str] = []
    if attr.type_annotation:
        details.append(f"`{attr.type_annotation}`")
    if attr.default:
        details.append(f"默认 `{attr.default}`")
    suffix = f"（{'，'.join(details)}）" if details else ""
    desc = clean_docstring_inline(attr.description, symbol_routes=routes, current_route=current_route)
    desc_part = f"：{desc}" if desc else ""
    return f"- `{attr.name}`{suffix}{desc_part}"


def _format_constant_code(const: ApiConstant) -> str:
    annotation = f": {const.type_annotation}" if const.type_annotation else ""
    if not const.value_repr:
        return f"{const.name}{annotation}"
    safe_value = const.value_repr if _is_valid_python_expr(const.value_repr) else "..."
    return f"{const.name}{annotation} = {safe_value}"


def _is_valid_python_expr(text: str) -> bool:
    try:
        ast.parse(text, mode="eval")
    except SyntaxError:
        return False
    return True


def _format_constant_bullet(const: ApiConstant) -> str:
    details: list[str] = []
    if const.type_annotation:
        details.append(f"`{const.type_annotation}`")
    if const.value_repr:
        details.append(f"取值 `{const.value_repr}`")
    suffix = f"（{'，'.join(details)}）" if details else ""
    desc = clean_docstring_inline(const.description) if const.description else ""
    desc_part = f"：{desc}" if desc else ""
    return f"- `{const.name}`{suffix}{desc_part}"


def _plain_meta_description(raw_summary: str, *, fallback: str) -> str:
    if not raw_summary:
        return fallback
    cleaned = clean_docstring_inline(raw_summary)
    plain = _MD_LINK_STRIP.sub(r"\1", cleaned).replace("`", "")
    plain = html.unescape(plain)
    plain = " ".join(plain.split()).strip()
    return plain[:160] if plain else fallback
