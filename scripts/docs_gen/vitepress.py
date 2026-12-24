"""VitePress 与 ``akari-bot-docs-template`` 主题适配层。

专门负责解析 ``docs-theme.json``、生成侧边栏与页脚配置、组装 ``.vitepress/config.mts``、
注入行内代码 ``v-pre`` 保护以及将 ``SiteBundle`` 写入 VitePress 源码目录。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import textwrap
from collections.abc import Mapping, Sequence
from pathlib import Path

from .config import DEFAULT_NODE_MAJOR
from .models import CategorySpec, DocsGenerationError, ProjectMetadata, SiteBundle, SiteConfig, ThemeSpec

THEME_MANIFEST_NAME = "docs-theme.json"
_NODE_MAJOR_PATTERN = re.compile(r"(\d+)")

# 行内代码包含 `{{` 时需要声明 v-pre，防止 Vue 将双花括号解析为模板插值。
V_PRE_INLINE_CODE_RULE = """const render = md.renderer.rules.code_inline
if (!render) return
md.renderer.rules.code_inline = (tokens, idx, options, env, self) => {
  const rendered = render(tokens, idx, options, env, self)
  return tokens[idx].content.includes("{{") ? rendered.replace("<code", "<code v-pre") : rendered
}"""


def load_theme_spec(theme_root: Path) -> ThemeSpec:
    """读取并校验外部主题目录中的 ``docs-theme.json`` 清单。

    :param theme_root: ``akari-bot-docs-template`` 子模块根目录。
    :return: 解析后的主题规格。
    :raises DocsGenerationError: 清单缺失、schema 无效或主题目录越界。
    """
    resolved_root = Path(theme_root).expanduser().resolve()
    manifest_path = resolved_root / THEME_MANIFEST_NAME
    if not manifest_path.is_file():
        raise DocsGenerationError(f"未找到主题清单 {THEME_MANIFEST_NAME}，请确认已初始化子模块：{resolved_root}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DocsGenerationError(f"读取主题清单失败：{exc}") from exc
    if not isinstance(manifest, Mapping) or manifest.get("schema") != 1:
        raise DocsGenerationError(f"主题清单 schema 无效，仅支持 schema = 1：{manifest_path}")

    raw_theme_dir = str(manifest.get("theme_dir") or "docs/.vitepress/theme")
    theme_dir = (resolved_root / raw_theme_dir).resolve()
    if theme_dir != resolved_root and not theme_dir.is_relative_to(resolved_root):
        raise DocsGenerationError(f"主题目录超出主题根目录：{theme_dir}")
    if not theme_dir.is_dir():
        raise DocsGenerationError(f"主题源码目录不存在：{theme_dir}")

    node_match = _NODE_MAJOR_PATTERN.search(str(manifest.get("node") or f">={DEFAULT_NODE_MAJOR}"))
    node_major = int(node_match.group(1)) if node_match else DEFAULT_NODE_MAJOR
    raw_deps = manifest.get("dependencies")
    dependencies = {str(k): str(v) for k, v in raw_deps.items()} if isinstance(raw_deps, Mapping) else {}
    vitepress_version = str(manifest.get("vitepress") or dependencies.get("vitepress") or "")
    if vitepress_version:
        dependencies.setdefault("vitepress", vitepress_version)
    raw_config = manifest.get("config")
    config = dict(raw_config) if isinstance(raw_config, Mapping) else {}
    return ThemeSpec(
        name=str(manifest.get("name") or resolved_root.name),
        version=str(manifest.get("version") or ""),
        root=resolved_root,
        theme_dir=theme_dir,
        vitepress_version=vitepress_version,
        node_major=node_major,
        dependencies=dependencies,
        config=config,
    )


def build_sidebar_items(
    site_config: SiteConfig,
    nav_by_category: Mapping[str, Sequence[Mapping[str, str]]],
) -> list[dict[str, object]]:
    """根据声明式分类与子分组配置组装 Akari 主题侧边栏导航树。

    :param site_config: 站点配置。
    :param nav_by_category: 按分类聚合的页面导航条目。
    :return: VitePress 与 Akari 主题共用的侧边栏配置列表。
    """
    sidebar: list[dict[str, object]] = [{"text": "首页", "link": "/", "icon": "home"}]
    for category in site_config.categories:
        entries = list(nav_by_category.get(category.key, ()))
        if not entries:
            continue
        children = _build_category_items(category, entries)
        if not children:
            continue
        sidebar.append(
            {
                "text": category.text,
                "icon": category.icon,
                "collapsed": category.collapsed,
                "items": children,
            }
        )
    return sidebar


def build_footer_links(
    nav_by_category: Mapping[str, Sequence[Mapping[str, str]]],
    metadata: ProjectMetadata,
) -> list[dict[str, object]]:
    """构造站点页脚的多列链接导航。

    :param nav_by_category: 按分类聚合的页面导航条目。
    :param metadata: 项目元数据。
    :return: 页脚分组链接列表。
    """
    groups: list[dict[str, object]] = []
    for key, title in (
        ("getting-started", "起步"),
        ("production", "生产部署"),
        ("reference", "参考资料"),
    ):
        items = [{"text": entry["text"], "link": entry["link"]} for entry in nav_by_category.get(key, ())][:5]
        if key == "reference":
            api_entries = nav_by_category.get("api", ())
            api_index = next((entry for entry in api_entries if entry.get("link") == "/api/"), None)
            if api_index is not None:
                items = [{"text": api_index["text"], "link": api_index["link"]}, *items[:4]]
        if items:
            groups.append({"title": title, "items": items})
    groups.append(
        {
            "title": "开源社区",
            "items": [
                {"text": "GitHub 仓库", "link": metadata.repository_url},
                {"text": "问题反馈", "link": metadata.issues_url},
                {"text": "PyPI 包页面", "link": f"https://pypi.org/project/{metadata.name}/"},
            ],
        }
    )
    return groups


def render_vitepress_config(
    bundle: SiteBundle,
    theme: ThemeSpec,
    site_config: SiteConfig,
) -> str:
    """生成 VitePress ``.vitepress/config.mts`` 配置源码文本。

    :param bundle: 已组装并通过校验的内存站点集合。
    :param theme: 主题规格。
    :param site_config: 声明式站点配置。
    :return: 完整的 TypeScript 配置源码文本。
    """
    metadata = bundle.metadata
    sidebar_items = build_sidebar_items(site_config, bundle.nav_by_category)
    nav_items: list[dict[str, object]] = []
    for item in sidebar_items:
        if not isinstance(item.get("items"), list) or not item["items"]:
            continue
        first_link = _find_first_link(item)
        if first_link:
            nav_items.append({"text": item["text"], "link": first_link})
    theme_key = str(theme.config.get("theme_config_key") or "akari")
    search_config = theme.config.get("search")
    if not isinstance(search_config, Mapping):
        search_config = {"provider": "local"}

    storage_key = f"{metadata.name}-docs-settings"
    akari_config: dict[str, object] = {
        "appBar": {
            "title": metadata.name,
            "version": f"v{metadata.version}",
            "logo": "/logo.svg",
            "socialLinks": [
                {
                    "icon": "github",
                    "link": metadata.repository_url,
                    "label": "GitHub",
                }
            ],
        },
        "brand": {"logo": "/logo.svg", "logoDark": "/logo.svg"},
        "sidebar": {"items": sidebar_items},
        "settings": {
            "enabled": True,
            "persist": True,
            "storageKey": storage_key,
            "defaults": {"color": site_config.seed_color},
        },
        "search": {
            "enabled": True,
            "shortcut": "k",
            "maxResults": 8,
            "backend": {"type": "local"},
        },
        "toc": {"enabled": True, "maxDepth": 3},
        "footer": {
            "message": site_config.footer_message,
            "copyright": site_config.footer_copyright,
            "showPrevNext": True,
            "links": build_footer_links(bundle.nav_by_category, metadata),
        },
    }
    if metadata.dependencies:
        akari_config["dependencies"] = {metadata.name: list(metadata.dependencies)}

    payload: dict[str, object] = {
        "title": metadata.name,
        "description": site_config.description,
        "lang": site_config.lang,
        "base": bundle.base,
        "cleanUrls": bool(theme.config.get("clean_urls", True)),
        "appearance": bool(theme.config.get("appearance", False)),
        "lastUpdated": False,
        "ignoreDeadLinks": False,
        "themeConfig": {
            "siteTitle": metadata.name,
            "nav": nav_items,
            "sidebar": sidebar_items,
            "search": dict(search_config),
            theme_key: akari_config,
        },
    }

    imports = ['import { defineConfig } from "vitepress"']
    head_export = _collect_theme_import(theme, "head", imports)
    markdown_export = _collect_theme_import(theme, "markdown", imports)
    vite_export = _collect_theme_import(theme, "vite", imports)
    hooks_module = str(theme.config.get("hooks_module") or "").strip()
    boot_export = str(theme.config.get("boot_export") or "").strip()
    build_export = str(theme.config.get("build_export") or "").strip()
    postcss_export = str(theme.config.get("postcss_export") or "").strip()
    if hooks_module:
        for export_name in (boot_export, build_export, postcss_export):
            if export_name:
                imports.append(f'import {{ {export_name} }} from "./theme/{hooks_module}"')

    favicon_tag = ["link", {"rel": "icon", "type": "image/svg+xml", "href": f"{bundle.base}logo.svg"}]
    parts = [
        "// 该文件由 scripts/docs_gen 自动生成。",
        *imports,
        "",
        "export default defineConfig({",
        f"  ...{json.dumps(payload, ensure_ascii=False, indent=2)},",
    ]
    if head_export:
        head_options = json.dumps({"storageKey": storage_key}, ensure_ascii=False)
        parts.append(f"  head: [...{head_export}({head_options}), {json.dumps(favicon_tag, ensure_ascii=False)}],")
    else:
        parts.append(f"  head: [{json.dumps(favicon_tag, ensure_ascii=False)}],")
    if boot_export:
        parts.append(f"  transformHtml: {boot_export},")

    # 停用远程图片尺寸探测，使离线构建与 CI 构建仅使用本机资源。
    rule = textwrap.indent(V_PRE_INLINE_CODE_RULE, " " * 6)
    if markdown_export:
        parts.append(
            "  markdown: {\n"
            '    theme: { light: "github-light", dark: "github-dark" },\n'
            "    headers: { level: [2, 3] },\n"
            "    config: (md) => {\n"
            f"      {markdown_export}(md, {{ remoteImageSize: false }})\n"
            f"{rule}\n"
            "    },\n"
            "  },"
        )
    else:
        parts.append(f"  markdown: {{\n    config: (md) => {{\n{rule}\n    }},\n  }},")

    if vite_export or postcss_export:
        vite_lines = ["  vite: {"]
        if vite_export:
            vite_lines.append(f"    plugins: [...{vite_export}()],")
        if postcss_export:
            vite_lines.extend(
                [
                    "    css: {",
                    "      postcss: {",
                    f"        plugins: [...{postcss_export}({json.dumps(site_config.seed_color)})],",
                    "      },",
                    "    },",
                ]
            )
        vite_lines.append("  },")
        parts.append("\n".join(vite_lines))

    if build_export:
        parts.append(f"  buildEnd: {build_export}({{ webp: false }}),")

    prefixes = theme.config.get("custom_element_prefixes")
    if isinstance(prefixes, list) and prefixes:
        prefix_json = json.dumps([str(item) for item in prefixes], ensure_ascii=False)
        parts.append(
            "  vue: {\n"
            "    template: { compilerOptions: { isCustomElement: (tag) => "
            f"{prefix_json}.some((prefix) => tag.startsWith(prefix)) }} }},\n"
            "  },"
        )
    parts.append("})")
    return "\n".join(parts) + "\n"


def write_vitepress_site(
    bundle: SiteBundle,
    theme: ThemeSpec,
    site_config: SiteConfig,
    src_dir: Path,
) -> None:
    """将 ``SiteBundle``、静态资源、主题源码与 VitePress 配置写入目标源码目录。

    :param bundle: 已通过校验的内存站点集合。
    :param theme: 主题规格。
    :param site_config: 声明式站点配置。
    :param src_dir: 输出的 VitePress 源码目录。
    """
    resolved_src = Path(src_dir).expanduser().resolve()
    if resolved_src.exists():
        _remove_tree(resolved_src)
    resolved_src.mkdir(parents=True, exist_ok=True)

    for page in bundle.pages:
        dest_path = resolved_src / page.dest_rel
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_text(page.content, encoding="utf-8")

    public_dir = resolved_src / "public"
    public_dir.mkdir(parents=True, exist_ok=True)
    for rel_path, content in bundle.generated_assets.items():
        asset_path = public_dir / rel_path
        asset_path.parent.mkdir(parents=True, exist_ok=True)
        asset_path.write_text(content, encoding="utf-8")
    for asset in bundle.assets:
        target = public_dir / asset.public_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(asset.source_path, target)

    vp_dir = resolved_src / ".vitepress"
    theme_dest = vp_dir / "theme"
    shutil.copytree(theme.theme_dir, theme_dest, dirs_exist_ok=True)
    for rel_path, content in bundle.theme_files.items():
        theme_file = (theme_dest / rel_path).resolve()
        if not theme_file.is_relative_to(theme_dest.resolve()):
            raise DocsGenerationError(f"主题补充文件路径超出主题目录：{rel_path}")
        theme_file.parent.mkdir(parents=True, exist_ok=True)
        theme_file.write_text(content, encoding="utf-8")
    config_text = render_vitepress_config(bundle, theme, site_config)
    (vp_dir / "config.mts").write_text(config_text, encoding="utf-8")


def _build_category_items(
    category: CategorySpec,
    entries: Sequence[Mapping[str, str]],
) -> list[dict[str, object]]:
    if not category.groups:
        return [{"text": entry["text"], "link": entry["link"]} for entry in entries]

    grouped: dict[str, list[dict[str, str]]] = {group.key: [] for group in category.groups}
    leading_ungrouped: list[dict[str, str]] = []
    trailing_ungrouped: list[dict[str, str]] = []
    saw_grouped = False
    for entry in entries:
        leaf = {"text": entry["text"], "link": entry["link"]}
        group_key = entry.get("group", "")
        if group_key and group_key in grouped:
            saw_grouped = True
            grouped[group_key].append(leaf)
        elif not saw_grouped:
            leading_ungrouped.append(leaf)
        else:
            trailing_ungrouped.append(leaf)

    children: list[dict[str, object]] = list(leading_ungrouped)
    for group in category.groups:
        group_items = grouped[group.key]
        if not group_items:
            continue
        children.append(
            {
                "text": group.text,
                "collapsed": group.collapsed,
                "items": group_items,
            }
        )
    children.extend(trailing_ungrouped)
    return children


def _find_first_link(item: Mapping[str, object]) -> str:
    direct = item.get("link")
    if isinstance(direct, str) and direct:
        return direct
    children = item.get("items")
    if isinstance(children, Sequence) and not isinstance(children, (str, bytes)):
        for child in children:
            if isinstance(child, Mapping):
                found = _find_first_link(child)
                if found:
                    return found
    return ""


def _collect_theme_import(theme: ThemeSpec, kind: str, imports: list[str]) -> str:
    module = str(theme.config.get(f"{kind}_module") or "").strip()
    export = str(theme.config.get(f"{kind}_export") or "").strip()
    if not module or not export:
        return ""
    imports.append(f'import {{ {export} }} from "./theme/{module}"')
    return export


def _remove_tree(path: Path) -> None:
    for root, _dirs, _files in os.walk(path):
        os.chmod(root, stat.S_IRWXU)
    shutil.rmtree(path)
