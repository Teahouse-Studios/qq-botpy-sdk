"""仓库文档源文件与静态图片收集器。

依据 ``SiteConfig`` 声明的页面映射与排除清单收集正式 Markdown 文档与图片资源，
明确排除非正式文件（例如审计报告、PDF 与临时文件）。
"""

from __future__ import annotations

from pathlib import Path

from .models import AssetFile, PageSpec, SiteConfig, SourceCollection, SourceDocument


def discover_pages(repo_root: Path, site_config: SiteConfig) -> list[PageSpec]:
    """按配置顺序发现仓库中所有正式 Markdown 文档页面。

    :param repo_root: 仓库根目录。
    :param site_config: 声明式站点配置。
    :return: 待组装的页面映射列表。
    """
    resolved_root = Path(repo_root).expanduser().resolve()
    pages: list[PageSpec] = []
    seen_sources: set[str] = set()
    for spec in site_config.curated_pages:
        source_rel = Path(spec.source_rel).as_posix()
        source_path = resolved_root / source_rel
        if (
            source_path.is_file()
            and source_path.name not in site_config.excluded_doc_filenames
            and source_rel not in site_config.excluded_doc_filenames
        ):
            pages.append(spec)
            seen_sources.add(source_rel)

    docs_dir = resolved_root / "docs"
    if docs_dir.is_dir():
        dest_prefix = site_config.extra_docs_category.strip("/")
        for entry in sorted(docs_dir.rglob("*.md")):
            if not entry.is_file():
                continue
            rel_to_docs = entry.relative_to(docs_dir)
            # 跳过构建工作目录（例如 `_build`）与隐藏目录，避免收集临时构建产物。
            if any(part.startswith(("_", ".")) for part in rel_to_docs.parts):
                continue
            rel_docs_posix = rel_to_docs.as_posix()
            rel = entry.relative_to(resolved_root).as_posix()
            if (
                entry.name in site_config.excluded_doc_filenames
                or rel_docs_posix in site_config.excluded_doc_filenames
                or rel in site_config.excluded_doc_filenames
            ):
                continue
            if rel in seen_sources:
                continue
            if dest_prefix and rel_to_docs.parts[0] != dest_prefix:
                dest_rel = f"{dest_prefix}/{rel_docs_posix}"
            else:
                dest_rel = rel_docs_posix
            pages.append(PageSpec(source_rel=rel, dest_rel=dest_rel, category=site_config.extra_docs_category))
            seen_sources.add(rel)
    return pages


def collect_doc_images(repo_root: Path, site_config: SiteConfig) -> list[AssetFile]:
    """收集 ``docs/`` 目录中允许发布的图片文件。

    :param repo_root: 仓库根目录。
    :param site_config: 声明式站点配置。
    :return: 按相对路径排序的图片资源列表。
    """
    docs_dir = Path(repo_root).expanduser().resolve() / "docs"
    if not docs_dir.is_dir():
        return []
    assets: list[AssetFile] = []
    for path in sorted(docs_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in site_config.allowed_image_suffixes:
            continue
        rel = path.relative_to(docs_dir)
        # 跳过构建工作目录（例如 `_build`）与隐藏目录，避免将临时产物再次收集为资源。
        if any(part.startswith(("_", ".")) for part in rel.parts):
            continue
        assets.append(AssetFile(source_path=path.resolve(), public_rel=f"assets/{rel.as_posix()}"))
    return assets


def collect_sources(repo_root: Path, site_config: SiteConfig) -> SourceCollection:
    """一次性收集仓库 ``README.md``、全部正式文档正文与文档图片。

    :param repo_root: 仓库根目录。
    :param site_config: 声明式站点配置。
    :return: 结构化文档源文件集合。
    """
    resolved_root = Path(repo_root).expanduser().resolve()
    readme_candidate = (resolved_root / "README.md").resolve()
    readme_path = readme_candidate if readme_candidate.is_file() else None
    readme_text = readme_path.read_text(encoding="utf-8") if readme_path is not None else ""

    documents: list[SourceDocument] = []
    for spec in discover_pages(resolved_root, site_config):
        source_path = (resolved_root / spec.source_rel).resolve()
        documents.append(
            SourceDocument(
                spec=spec,
                source_path=source_path,
                raw_text=source_path.read_text(encoding="utf-8"),
            )
        )
    images = collect_doc_images(resolved_root, site_config)
    return SourceCollection(
        readme_path=readme_path,
        readme_text=readme_text,
        documents=tuple(documents),
        images=tuple(images),
    )
