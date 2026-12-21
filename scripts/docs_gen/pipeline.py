"""文档生成流程编排模块。

按顺序编排元数据解析、文档源文件收集、静态 API 提取与单页化渲染、``<DocsHome />`` 首页构建、
Markdown 转换与独立断链校验，最后交由站点适配层写入目标源码目录。
"""

from __future__ import annotations

from pathlib import Path

from .api_extractor import extract_api_modules
from .api_renderer import render_api_pages
from .config import LOGO_SVG, default_site_config, normalize_base
from .home import HOME_COMPONENT_NAME, build_home_assets, build_home_theme_files, render_home_page
from .link_checker import validate_pages
from .markdown import (
    dest_to_route,
    ensure_frontmatter,
    expand_template_variables,
    extract_heading_and_description,
    extract_headings,
    rewrite_markdown_links,
)
from .metadata import build_template_variables, load_project_metadata
from .models import DocsGenerationError, GenerationSummary, RenderedPage, SiteBundle, SiteConfig
from .sources import collect_sources
from .vitepress import load_theme_spec, write_vitepress_site


def assemble_site(
    repo_root: Path,
    *,
    base: str | None = None,
    site_config: SiteConfig | None = None,
    check_anchors: bool = True,
    home_component: str = HOME_COMPONENT_NAME,
) -> SiteBundle:
    """在内存中完成站点组装、链接重写与断链校验，生成独立于静态站点引擎的 ``SiteBundle``。

    :param repo_root: 仓库根目录。
    :param base: 站点基础路径，省略时采用配置默认值。
    :param site_config: 可选声明式站点配置，省略时使用默认配置。
    :param check_anchors: 设为 ``True`` 时同步校验站内链接中的标题锚点。
    :param home_component: 首页 Vue 组件名称，默认为 ``DocsHome``。
    :return: 通过链接校验的完整内存站点集合。
    :raises DocsGenerationError: 项目元数据缺失或检测到断链与无效锚点。
    """
    resolved_repo = Path(repo_root).expanduser().resolve()
    active_config = site_config or default_site_config()
    normalized_base = normalize_base(base if base is not None else active_config.default_base)

    metadata = load_project_metadata(resolved_repo)
    template_variables = build_template_variables(metadata)
    collected = collect_sources(resolved_repo, active_config)
    api_modules = extract_api_modules(resolved_repo, active_config)

    route_by_source: dict[Path, str] = {}
    if collected.readme_path is not None:
        route_by_source[collected.readme_path] = "/"
    for document in collected.documents:
        route_by_source[document.source_path] = dest_to_route(document.spec.dest_rel)
    image_by_source = {asset.source_path: f"/{asset.public_rel}" for asset in collected.images}

    nav_by_category: dict[str, list[dict[str, str]]] = {category.key: [] for category in active_config.categories}
    guide_pages: list[RenderedPage] = []

    for document in collected.documents:
        expanded = expand_template_variables(document.raw_text, template_variables)
        rewritten = rewrite_markdown_links(
            expanded,
            document.source_path,
            resolved_repo,
            route_by_source,
            image_by_source,
            metadata.repository_url,
        )
        fallback_title = document.spec.title_override or document.source_path.stem
        title, description = extract_heading_and_description(rewritten, fallback_title)
        if document.spec.title_override:
            title = document.spec.title_override
        content = ensure_frontmatter(rewritten, title=title, description=description)
        route = dest_to_route(document.spec.dest_rel)
        page = RenderedPage(
            dest_rel=document.spec.dest_rel,
            route=route,
            title=title,
            description=description,
            category=document.spec.category,
            content=content,
            headings=extract_headings(content),
            group=document.spec.group,
        )
        guide_pages.append(page)
        nav_entry: dict[str, str] = {"text": page.title, "link": page.route}
        if page.group:
            nav_entry["group"] = page.group
        nav_by_category.setdefault(page.category, []).append(nav_entry)

    api_pages = render_api_pages(metadata, api_modules, active_config)
    for page in api_pages:
        nav_entry = {"text": page.title, "link": page.route}
        if page.group:
            nav_entry["group"] = page.group
        nav_by_category.setdefault(page.category, []).append(nav_entry)

    rendered_pages = [*guide_pages, *api_pages]
    available_routes = {page.route for page in rendered_pages} | {"/"}
    component_name = home_component.strip() or HOME_COMPONENT_NAME
    home_page = render_home_page(
        metadata,
        active_config,
        guide_page_count=len(guide_pages),
        api_page_count=len(api_pages),
        api_module_count=len(api_modules),
        available_routes=available_routes,
        component_name=component_name,
    )
    all_pages = (home_page, *rendered_pages)
    generated_assets = {"logo.svg": LOGO_SVG, **build_home_assets()}
    theme_files = build_home_theme_files(component_name=component_name)
    asset_paths = {f"/{asset.public_rel}" for asset in collected.images} | {f"/{key}" for key in generated_assets}

    issues = validate_pages(all_pages, asset_paths=asset_paths, base=normalized_base, check_anchors=check_anchors)
    if issues:
        details = "\n".join(f"  - {item.page_rel}:{item.lineno} -> {item.target}（{item.reason}）" for item in issues)
        raise DocsGenerationError(f"检测到站内断链或无效锚点：\n{details}")

    return SiteBundle(
        metadata=metadata,
        base=normalized_base,
        pages=all_pages,
        assets=collected.images,
        generated_assets=generated_assets,
        api_modules=tuple(api_modules),
        nav_by_category={key: tuple(items) for key, items in nav_by_category.items()},
        theme_files=theme_files,
    )


def generate_site(
    repo_root: Path,
    theme_root: Path,
    src_dir: Path,
    *,
    base: str | None = None,
    site_config: SiteConfig | None = None,
    check_anchors: bool = True,
) -> GenerationSummary:
    """组装文档并调用 VitePress 适配层写入目标站点源码目录。

    :param repo_root: 仓库根目录。
    :param theme_root: ``akari-bot-docs-template`` 子模块目录。
    :param src_dir: 输出的站点源码目录。
    :param base: 站点基础路径。
    :param site_config: 可选声明式站点配置。
    :param check_anchors: 设为 ``True`` 时同步校验站内链接中的标题锚点。
    :return: 本次生成的摘要信息。
    :raises DocsGenerationError: 主题无效、元数据缺失或检测到断链。
    """
    active_config = site_config or default_site_config()
    theme = load_theme_spec(theme_root)
    home_component = str(theme.config.get("home_component") or HOME_COMPONENT_NAME).strip() or HOME_COMPONENT_NAME
    bundle = assemble_site(
        repo_root,
        base=base,
        site_config=active_config,
        check_anchors=check_anchors,
        home_component=home_component,
    )
    resolved_src = Path(src_dir).expanduser().resolve()
    write_vitepress_site(bundle, theme, active_config, resolved_src)
    api_page_count = sum(1 for page in bundle.pages if page.category == "api")
    return GenerationSummary(
        src_dir=resolved_src,
        base=bundle.base,
        page_count=len(bundle.pages),
        api_module_count=len(bundle.api_modules),
        routes=frozenset(page.route for page in bundle.pages),
        api_page_count=api_page_count,
    )
