"""面向 ``qq-botpy-sdk`` 的模块化文档站点生成包。"""

from .api_extractor import extract_api_module, extract_api_modules
from .api_renderer import render_api_index, render_api_pages, render_api_section
from .builder import build_site, check_node_version, ensure_toolchain, run_vitepress_build
from .cli import build_parser, main
from .config import default_site_config, normalize_base
from .link_checker import validate_pages
from .markdown import (
    build_home_markdown,
    clean_docstring_summary,
    dest_to_route,
    ensure_frontmatter,
    escape_vue_prose,
    extract_heading_and_description,
    extract_headings,
    rewrite_markdown_links,
    slugify_heading,
)
from .metadata import load_project_metadata
from .models import (
    ApiClass,
    ApiConstant,
    ApiMember,
    ApiModule,
    ApiSectionSpec,
    AssetFile,
    CategorySpec,
    DocsGenerationError,
    GenerationSummary,
    LinkIssue,
    PageSpec,
    ProjectMetadata,
    RenderedPage,
    SiteBundle,
    SiteConfig,
    SourceCollection,
    SourceDocument,
    ThemeSpec,
)
from .pipeline import assemble_site, generate_site
from .sources import collect_doc_images, collect_sources, discover_pages
from .vitepress import (
    build_footer_links,
    build_sidebar_items,
    load_theme_spec,
    render_vitepress_config,
    write_vitepress_site,
)

__all__ = [
    "ApiClass",
    "ApiConstant",
    "ApiMember",
    "ApiModule",
    "ApiSectionSpec",
    "AssetFile",
    "CategorySpec",
    "DocsGenerationError",
    "GenerationSummary",
    "LinkIssue",
    "PageSpec",
    "ProjectMetadata",
    "RenderedPage",
    "SiteBundle",
    "SiteConfig",
    "SourceCollection",
    "SourceDocument",
    "ThemeSpec",
    "assemble_site",
    "build_footer_links",
    "build_home_markdown",
    "build_parser",
    "build_sidebar_items",
    "build_site",
    "check_node_version",
    "clean_docstring_summary",
    "collect_doc_images",
    "collect_sources",
    "default_site_config",
    "dest_to_route",
    "discover_pages",
    "ensure_frontmatter",
    "ensure_toolchain",
    "escape_vue_prose",
    "extract_api_module",
    "extract_api_modules",
    "extract_heading_and_description",
    "extract_headings",
    "generate_site",
    "load_project_metadata",
    "load_theme_spec",
    "main",
    "normalize_base",
    "render_api_index",
    "render_api_pages",
    "render_api_section",
    "render_vitepress_config",
    "rewrite_markdown_links",
    "run_vitepress_build",
    "slugify_heading",
    "validate_pages",
    "write_vitepress_site",
]
