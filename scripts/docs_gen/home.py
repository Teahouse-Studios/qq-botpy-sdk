"""面向 ``qq-botpy-sdk`` 的文档站点首页数据、矢量插画与 ``DocsHome`` 组件生成模块。

该模块仅依赖 ``models`` 与 ``config``，负责生成符合 ``akari-bot-docs-template`` 约定的
首页 front matter JSON、``<DocsHome />`` 组件源码以及 ``public/home/`` 矢量静态资源。
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Any

from .config import default_site_config
from .models import ProjectMetadata, RenderedPage, SiteConfig

HOME_COMPONENT_NAME = "DocsHome"
HOME_THEME_COMPONENTS_DIR = "components/content"
DEFAULT_HOME_LEAD = "面向 QQ 机器人开放平台的异步 Python SDK，支持单聊、群聊及 QQ 频道机器人开发。"

_EXTERNAL_PREFIXES = ("http://", "https://", "//", "mailto:")


def _normalize_route(route: str) -> str:
    cleaned = route.strip()
    if cleaned != "/" and cleaned.endswith("/"):
        cleaned = cleaned.rstrip("/")
    return cleaned or "/"


def _is_external(href: str) -> bool:
    return href.startswith(_EXTERNAL_PREFIXES)


def _route_is_available(href: str, normalized_routes: frozenset[str] | None) -> bool:
    if normalized_routes is None or _is_external(href):
        return True
    return _normalize_route(href) in normalized_routes


def _pick_first_route(candidates: tuple[str, ...], normalized_routes: frozenset[str] | None) -> str:
    for candidate in candidates:
        if _route_is_available(candidate, normalized_routes):
            return candidate
    return ""


def _build_stats(
    metadata: ProjectMetadata,
    *,
    guide_page_count: int,
    api_page_count: int,
    api_module_count: int,
) -> list[dict[str, str]]:
    return [
        {"value": f"v{metadata.version}", "label": "当前版本", "icon": "sell"},
        {"value": str(guide_page_count), "label": "指南文档", "icon": "article"},
        {"value": str(api_page_count), "label": "API 页面", "icon": "description"},
        {"value": str(api_module_count), "label": "公开模块", "icon": "package_2"},
    ]


def _build_topics(normalized_routes: frozenset[str] | None) -> list[dict[str, str]]:
    topic_specs = (
        (
            "起步",
            "起步指南",
            "安装运行环境，启动第一个可回复消息的机器人。",
            ("/getting-started/installation", "/getting-started/quickstart"),
            "/home/topic-getting-started.svg",
            "rocket_launch",
        ),
        (
            "消息",
            "消息收发",
            "接收各场景消息事件，回复文本、流式内容及媒体文件。",
            ("/messaging/receiving-events", "/messaging/sending-messages", "/media/rich-media"),
            "/home/topic-messaging.svg",
            "chat",
        ),
        (
            "扩展",
            "中间件",
            "编排消息处理管线，按需接入命令路由及持久化存储。",
            ("/middleware/pipeline", "/middleware/commands", "/storage/kv-store"),
            "/home/topic-middleware.svg",
            "layers",
        ),
        (
            "平台",
            "平台功能",
            "调用群聊管理、单聊菜单及 QQ 频道等平台接口。",
            ("/features/group-management", "/features/menu", "/features/panel", "/features/guild"),
            "/home/topic-features.svg",
            "widgets",
        ),
        (
            "部署",
            "生产部署",
            "配置网关重连、Webhook 接入及生产环境容错策略。",
            ("/production/gateway", "/production/webhook", "/production/error-handling"),
            "/home/topic-production.svg",
            "shield",
        ),
        (
            "接口",
            "API 参考",
            "查阅全部公开类、函数及模块常量的独立接口文档。",
            ("/api/",),
            "/home/topic-api.svg",
            "code",
        ),
    )
    topics: list[dict[str, str]] = []
    for tag, title, description, candidates, image, icon in topic_specs:
        href = _pick_first_route(candidates, normalized_routes)
        if not href:
            continue
        topics.append(
            {
                "tag": tag,
                "title": title,
                "description": description,
                "href": href,
                "image": image,
                "icon": icon,
            }
        )
    return topics


def _build_contribute_cards(
    metadata: ProjectMetadata,
    normalized_routes: frozenset[str] | None,
) -> list[dict[str, Any]]:
    pypi_url = f"https://pypi.org/project/{metadata.name}/"
    raw_cards: tuple[dict[str, Any], ...] = (
        {
            "title": "参与贡献",
            "description": "项目托管在 GitHub 上，欢迎提交问题反馈或拉取请求（PR）。",
            "logo": "/home/github.svg",
            "icon": "code",
            "links": (
                {"label": "GitHub 仓库", "href": metadata.repository_url, "icon": "code"},
                {"label": "问题反馈", "href": metadata.issues_url, "icon": "bug_report"},
                {"label": "PyPI 包页面", "href": pypi_url, "icon": "package_2"},
            ),
        },
        {
            "title": "本机开发",
            "description": "克隆仓库并安装依赖后，可以在本机运行单元测试及文档预览。",
            "icon": "terminal",
            "links": (
                {"label": "本机开发", "href": "/reference/local-testing", "icon": "checklist"},
                {"label": "迁移指南", "href": "/reference/migration", "icon": "menu_book"},
                {"label": "示例目录", "href": "/reference/examples", "icon": "extension"},
            ),
        },
    )
    cards: list[dict[str, Any]] = []
    for spec in raw_cards:
        links = [dict(link) for link in spec["links"] if _route_is_available(link["href"], normalized_routes)]
        if not links:
            continue
        card: dict[str, Any] = {
            "title": spec["title"],
            "description": spec["description"],
            "icon": spec["icon"],
            "links": links,
        }
        if "logo" in spec:
            card["logo"] = spec["logo"]
        cards.append(card)
    return cards


def build_home_data(
    metadata: ProjectMetadata,
    site_config: SiteConfig | None = None,
    *,
    guide_page_count: int = 0,
    api_page_count: int = 0,
    api_module_count: int = 0,
    available_routes: Collection[str] | None = None,
) -> dict[str, Any]:
    """构造传入 ``<DocsHome />`` 的结构化首页数据字典。

    当 ``available_routes`` 非空时，仅保留目标存在的站内路由入口，避免测试或裁剪站点产生断链。

    :param metadata: 从 ``pyproject.toml`` 提取的项目元数据。
    :param site_config: 可选声明式站点配置，省略时使用默认配置。
    :param guide_page_count: 指南与参考文档页面数。
    :param api_page_count: 独立 API 参考页面总数（包含导出索引页）。
    :param api_module_count: 提取的公开 API 模块总数。
    :param available_routes: 站点内有效页面路由集合，省略时保留全部预设链接。
    :return: 符合 ``DocsHome`` 组件前端数据结构要求的字典。
    """
    active_config = site_config or default_site_config()
    normalized_routes = (
        frozenset(_normalize_route(route) for route in available_routes) if available_routes is not None else None
    )
    title = metadata.name or active_config.title
    return {
        "title": title,
        "lead": DEFAULT_HOME_LEAD,
        "sections": {
            "searchPlaceholder": "搜索文档",
            "statsLabel": "文档概况",
            "topics": {
                "eyebrow": "浏览",
                "title": "按主题浏览",
            },
            "contributeLabel": "参与贡献",
        },
        "stats": _build_stats(
            metadata,
            guide_page_count=guide_page_count,
            api_page_count=api_page_count,
            api_module_count=api_module_count,
        ),
        "topics": _build_topics(normalized_routes),
        "contribute": {
            "cards": _build_contribute_cards(metadata, normalized_routes),
        },
    }


def render_home_page(
    metadata: ProjectMetadata,
    site_config: SiteConfig | None = None,
    *,
    guide_page_count: int = 0,
    api_page_count: int = 0,
    api_module_count: int = 0,
    available_routes: Collection[str] | None = None,
    component_name: str = HOME_COMPONENT_NAME,
) -> RenderedPage:
    """渲染站点首页 ``index.md`` 的 ``RenderedPage`` 对象。

    首页正文仅输出 ``<DocsHome />`` 组件标签，全部展示内容通过 YAML front matter 中的
    ``home`` JSON 字符串传递给主题组件。

    :param metadata: 项目元数据。
    :param site_config: 可选声明式站点配置，省略时使用默认配置。
    :param guide_page_count: 指南与参考文档页面数。
    :param api_page_count: 独立 API 参考页面总数（包含导出索引页）。
    :param api_module_count: 提取的公开 API 模块总数。
    :param available_routes: 站点内有效页面路由集合，省略时保留全部预设链接。
    :param component_name: 首页渲染组件名称，默认为 ``DocsHome``。
    :return: 完整的站点首页 ``RenderedPage`` 实例。
    """
    home_data = build_home_data(
        metadata,
        site_config,
        guide_page_count=guide_page_count,
        api_page_count=api_page_count,
        api_module_count=api_module_count,
        available_routes=available_routes,
    )
    title = str(home_data["title"])
    lead = str(home_data["lead"])
    payload = json.dumps(home_data, ensure_ascii=False, separators=(",", ":"))
    tag = component_name.strip() or HOME_COMPONENT_NAME
    lines = [
        "---",
        f"title: {json.dumps(title, ensure_ascii=False)}",
        f"description: {json.dumps(lead, ensure_ascii=False)}",
        "toc: false",
        "outline: false",
        f"home: {json.dumps(payload, ensure_ascii=False)}",
        "---",
        "",
        f"<{tag} />",
        "",
    ]
    return RenderedPage(
        dest_rel="index.md",
        route="/",
        title=title,
        description=lead,
        category="",
        content="\n".join(lines),
        headings=frozenset(),
    )


def collect_home_targets(home_data: Mapping[str, Any]) -> tuple[frozenset[str], frozenset[str]]:
    """提取首页数据中引用的全部站内页面路由与静态资源路径。

    :param home_data: 由 ``build_home_data`` 生成的首页数据字典。
    :return: 由站内页面路由集合与静态资源路径集合组成的二元组。
    """
    routes: set[str] = set()
    assets: set[str] = set()

    def record_href(raw: object) -> None:
        if isinstance(raw, str) and raw.startswith("/") and not raw.startswith("//"):
            routes.add(raw)

    def record_asset(raw: object) -> None:
        if isinstance(raw, str) and raw.startswith("/") and not raw.startswith("//"):
            assets.add(raw)

    for topic in home_data.get("topics", ()):
        if isinstance(topic, Mapping):
            record_href(topic.get("href"))
            record_asset(topic.get("image"))
    contribute = home_data.get("contribute")
    if isinstance(contribute, Mapping):
        for card in contribute.get("cards", ()):
            if isinstance(card, Mapping):
                record_asset(card.get("logo"))
                for link in card.get("links", ()):
                    if isinstance(link, Mapping):
                        record_href(link.get("href"))

    return frozenset(routes), frozenset(assets)


def collect_home_icons(home_data: Mapping[str, Any]) -> frozenset[str]:
    """提取首页数据与 ``DocsHome`` 模板中引用的全部 Material 图标名称。

    :param home_data: 由 ``build_home_data`` 生成的首页数据字典。
    :return: 首页依赖的全部 Material 图标名称集合。
    """
    # 包含 DocsHome.vue 模板固定引用的导航箭头、外链与默认回退图标。
    icons: set[str] = {"arrow_forward", "open_in_new", "description", "code", "article"}

    def record(raw: object) -> None:
        if isinstance(raw, str) and raw.strip():
            icons.add(raw.strip())

    for group_key in ("stats", "topics"):
        for item in home_data.get(group_key, ()):
            if isinstance(item, Mapping):
                record(item.get("icon"))
    contribute = home_data.get("contribute")
    if isinstance(contribute, Mapping):
        for card in contribute.get("cards", ()):
            if isinstance(card, Mapping):
                record(card.get("icon"))
                for link in card.get("links", ()):
                    if isinstance(link, Mapping):
                        record(link.get("icon"))

    return frozenset(icons)


def _topic_svg_frame(
    grad_id: str,
    bg_start: str,
    bg_end: str,
    glow_color: str,
    body: str,
    label: str,
) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="400" viewBox="0 0 640 400" '
        f'role="img" aria-label="{label}">\n'
        f"  <defs>\n"
        f'    <linearGradient id="{grad_id}" x1="0%" y1="0%" x2="100%" y2="100%">\n'
        f'      <stop offset="0%" stop-color="{bg_start}"/>\n'
        f'      <stop offset="100%" stop-color="{bg_end}"/>\n'
        f"    </linearGradient>\n"
        f"  </defs>\n"
        f'  <rect width="640" height="400" fill="url(#{grad_id})"/>\n'
        f'  <circle cx="548" cy="74" r="144" fill="{glow_color}" fill-opacity="0.22"/>\n'
        f'  <circle cx="96" cy="348" r="120" fill="{glow_color}" fill-opacity="0.16"/>\n'
        f"{body}\n"
        f"</svg>\n"
    )


def _svg_topic_getting_started() -> str:
    body = "\n".join(
        [
            '  <rect x="88" y="64" width="464" height="272" rx="26" fill="#FFFFFF" fill-opacity="0.92"/>',
            '  <rect x="88" y="64" width="464" height="52" rx="26" fill="#EFF6FF"/>',
            '  <rect x="88" y="96" width="464" height="20" fill="#EFF6FF"/>',
            '  <circle cx="122" cy="90" r="7" fill="#93C5FD"/>',
            '  <circle cx="146" cy="90" r="7" fill="#60A5FA"/>',
            '  <circle cx="170" cy="90" r="7" fill="#2563EB"/>',
            '  <rect x="122" y="148" width="164" height="20" rx="10" fill="#DBEAFE"/>',
            '  <rect x="122" y="182" width="236" height="14" rx="7" fill="#BFDBFE"/>',
            '  <rect x="122" y="210" width="192" height="14" rx="7" fill="#E2E8F0"/>',
            '  <line x1="154" y1="274" x2="486" y2="274" stroke="#BFDBFE" stroke-width="6" stroke-linecap="round"/>',
            '  <circle cx="154" cy="274" r="22" fill="#2563EB"/>',
            '  <path d="M146 274l6 6 12-13" fill="none" stroke="#FFFFFF" stroke-width="4" stroke-linecap="round"/>',
            '  <circle cx="320" cy="274" r="22" fill="#3B82F6"/>',
            '  <circle cx="320" cy="274" r="8" fill="#FFFFFF"/>',
            '  <circle cx="486" cy="274" r="22" fill="#DBEAFE" stroke="#60A5FA" stroke-width="4"/>',
            '  <rect x="396" y="146" width="122" height="78" rx="18" fill="#2563EB"/>',
            '  <path d="M446 168l28 17-28 17z" fill="#EFF6FF"/>',
        ]
    )
    return _topic_svg_frame("grad-start", "#DBEAFE", "#BFDBFE", "#2563EB", body, "起步指南")


def _svg_topic_messaging() -> str:
    body = "\n".join(
        [
            '  <rect x="86" y="68" width="290" height="104" rx="24" fill="#FFFFFF" fill-opacity="0.94"/>',
            '  <circle cx="136" cy="120" r="24" fill="#0284C7"/>',
            '  <circle cx="136" cy="114" r="8" fill="#E0F2FE"/>',
            '  <path d="M120 136c4-9 28-9 32 0" fill="#E0F2FE"/>',
            '  <rect x="176" y="98" width="164" height="16" rx="8" fill="#BAE6FD"/>',
            '  <rect x="176" y="126" width="122" height="14" rx="7" fill="#E0F2FE"/>',
            '  <rect x="242" y="196" width="312" height="128" rx="26" fill="#0284C7"/>',
            '  <rect x="274" y="226" width="180" height="16" rx="8" fill="#E0F2FE"/>',
            '  <rect x="274" y="254" width="234" height="14" rx="7" fill="#7DD3FC"/>',
            '  <rect x="274" y="280" width="146" height="14" rx="7" fill="#38BDF8"/>',
            '  <rect x="86" y="206" width="126" height="118" rx="22" fill="#FFFFFF" fill-opacity="0.9"/>',
            '  <circle cx="122" cy="242" r="12" fill="#38BDF8"/>',
            '  <path d="M104 304l28-34 22 20 18-16 24 30z" fill="#0284C7"/>',
        ]
    )
    return _topic_svg_frame("grad-msg", "#E0F2FE", "#BAE6FD", "#0284C7", body, "消息收发")


def _svg_topic_middleware() -> str:
    body = "\n".join(
        [
            '  <line x1="210" y1="74" x2="210" y2="326" stroke="#6366F1" stroke-width="6" stroke-dasharray="10 10"/>',
            '  <rect x="108" y="72" width="204" height="64" rx="20" fill="#FFFFFF" fill-opacity="0.94"/>',
            '  <circle cx="144" cy="104" r="14" fill="#4F46E5"/>',
            '  <rect x="172" y="95" width="110" height="18" rx="9" fill="#C7D2FE"/>',
            '  <rect x="108" y="168" width="204" height="64" rx="20" fill="#4F46E5"/>',
            '  <circle cx="144" cy="200" r="14" fill="#E0E7FF"/>',
            '  <rect x="172" y="191" width="110" height="18" rx="9" fill="#A5B4FC"/>',
            '  <rect x="108" y="264" width="204" height="64" rx="20" fill="#FFFFFF" fill-opacity="0.94"/>',
            '  <circle cx="144" cy="296" r="14" fill="#6366F1"/>',
            '  <rect x="172" y="287" width="110" height="18" rx="9" fill="#C7D2FE"/>',
            '  <path d="M312 200h68" stroke="#4F46E5" stroke-width="6" stroke-linecap="round"/>',
            '  <rect x="380" y="114" width="154" height="172" rx="24" fill="#FFFFFF" fill-opacity="0.94"/>',
            '  <ellipse cx="457" cy="152" rx="48" ry="16" fill="#4F46E5"/>',
            '  <rect x="409" y="152" width="96" height="86" fill="#6366F1" fill-opacity="0.86"/>',
            '  <ellipse cx="457" cy="238" rx="48" ry="16" fill="#4338CA"/>',
            '  <ellipse cx="457" cy="195" rx="48" ry="14" fill="none" stroke="#E0E7FF" stroke-width="4"/>',
        ]
    )
    return _topic_svg_frame("grad-mw", "#E0E7FF", "#C7D2FE", "#4F46E5", body, "中间件")


def _svg_topic_features() -> str:
    body = "\n".join(
        [
            '  <rect x="86" y="68" width="218" height="122" rx="24" fill="#FFFFFF" fill-opacity="0.94"/>',
            '  <circle cx="136" cy="128" r="22" fill="#0D9488"/>',
            '  <circle cx="176" cy="128" r="22" fill="#14B8A6"/>',
            '  <circle cx="216" cy="128" r="22" fill="#5EEAD4"/>',
            '  <rect x="328" y="68" width="226" height="122" rx="24" fill="#0F766E"/>',
            '  <rect x="358" y="102" width="76" height="24" rx="12" fill="#99F6E4"/>',
            '  <rect x="448" y="102" width="76" height="24" rx="12" fill="#2DD4BF"/>',
            '  <rect x="358" y="140" width="166" height="22" rx="11" fill="#14B8A6"/>',
            '  <rect x="86" y="214" width="468" height="118" rx="24" fill="#FFFFFF" fill-opacity="0.94"/>',
            '  <rect x="116" y="246" width="124" height="54" rx="16" fill="#CCFBF1"/>',
            '  <rect x="258" y="246" width="124" height="54" rx="16" fill="#99F6E4"/>',
            '  <rect x="400" y="246" width="124" height="54" rx="16" fill="#0D9488"/>',
            '  <rect x="430" y="266" width="64" height="14" rx="7" fill="#CCFBF1"/>',
        ]
    )
    return _topic_svg_frame("grad-feat", "#CCFBF1", "#99F6E4", "#0D9488", body, "平台功能")


def _svg_topic_production() -> str:
    body = "\n".join(
        [
            '  <rect x="86" y="70" width="468" height="260" rx="28" fill="#FFFFFF" fill-opacity="0.92"/>',
            '  <path d="M214 112l72 26v58c0 52-30 92-72 108-42-16-72-56-72-108v-58z" fill="#1D4ED8"/>',
            '  <path d="M188 198l18 18 36-40" fill="none" stroke="#EFF6FF" stroke-width="10" stroke-linecap="round"/>',
            '  <rect x="334" y="122" width="176" height="44" rx="14" fill="#DBEAFE"/>',
            '  <circle cx="362" cy="144" r="10" fill="#2563EB"/>',
            '  <rect x="386" y="137" width="98" height="14" rx="7" fill="#60A5FA"/>',
            '  <rect x="334" y="182" width="176" height="44" rx="14" fill="#EFF6FF"/>',
            '  <circle cx="362" cy="204" r="10" fill="#3B82F6"/>',
            '  <rect x="386" y="197" width="106" height="14" rx="7" fill="#93C5FD"/>',
            '  <rect x="334" y="242" width="176" height="44" rx="14" fill="#EFF6FF"/>',
            '  <rect x="354" y="258" width="136" height="12" rx="6" fill="#DBEAFE"/>',
            '  <rect x="354" y="258" width="92" height="12" rx="6" fill="#2563EB"/>',
        ]
    )
    return _topic_svg_frame("grad-prod", "#DBEAFE", "#C7D2FE", "#1D4ED8", body, "生产部署")


def _svg_topic_api() -> str:
    body = "\n".join(
        [
            '  <rect x="86" y="68" width="468" height="264" rx="26" fill="#FFFFFF" fill-opacity="0.94"/>',
            '  <rect x="118" y="102" width="136" height="196" rx="18" fill="#EEF2FF"/>',
            '  <rect x="138" y="126" width="96" height="18" rx="9" fill="#4338CA"/>',
            '  <rect x="138" y="160" width="84" height="14" rx="7" fill="#A5B4FC"/>',
            '  <rect x="138" y="188" width="92" height="14" rx="7" fill="#C7D2FE"/>',
            '  <rect x="138" y="216" width="76" height="14" rx="7" fill="#C7D2FE"/>',
            '  <rect x="138" y="244" width="88" height="14" rx="7" fill="#A5B4FC"/>',
            '  <rect x="278" y="102" width="244" height="84" rx="18" fill="#4338CA"/>',
            '  <path d="M332 132l-18 12 18 12M368 132l18 12-18 12M356 124l-12 40" fill="none" '
            'stroke="#EEF2FF" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>',
            '  <rect x="406" y="130" width="92" height="14" rx="7" fill="#C7D2FE"/>',
            '  <rect x="406" y="152" width="68" height="12" rx="6" fill="#A5B4FC"/>',
            '  <rect x="278" y="206" width="244" height="92" rx="18" fill="#F5F3FF"/>',
            '  <rect x="302" y="228" width="196" height="14" rx="7" fill="#A5B4FC"/>',
            '  <rect x="302" y="254" width="152" height="14" rx="7" fill="#C4B5FD"/>',
        ]
    )
    return _topic_svg_frame("grad-api", "#EDE9FE", "#DDD6FE", "#4338CA", body, "API 参考")


def _svg_github_mark() -> str:
    path_data = (
        "M48.854 0C21.839 0 0 22 0 49.217c0 21.756 13.993 40.172 33.405 46.69 "
        "2.427.49 3.316-1.059 3.316-2.362 0-1.141-.08-5.052-.08-9.127 "
        "-13.59 2.934-16.42-5.867-16.42-5.867-2.184-5.704-5.42-7.17-5.42-7.17 "
        "-4.448-3.015.324-3.015.324-3.015 4.934.326 7.523 5.052 7.523 5.052 "
        "4.367 7.496 11.404 5.378 14.235 4.074.404-3.178 1.699-5.378 3.074-6.6 "
        "-10.839-1.141-22.243-5.378-22.243-24.283 0-5.378 1.94-9.778 5.014-13.2 "
        "-.485-1.222-2.184-6.275.486-13.038 0 0 4.125-1.304 13.426 5.052 "
        "a46.97 46.97 0 0 1 12.214-1.63c4.125 0 8.33.571 12.213 1.63 "
        "9.302-6.356 13.427-5.052 13.427-5.052 2.67 6.763.97 11.816.485 13.038 "
        "3.155 3.422 5.015 7.822 5.015 13.2 0 18.905-11.404 23.06-22.324 24.283 "
        "1.78 1.548 3.316 4.481 3.316 9.126 0 6.6-.08 11.897-.08 13.526 "
        "0 1.304.89 2.853 3.316 2.364 19.412-6.52 33.405-24.935 33.405-46.691 "
        "C97.707 22 75.788 0 48.854 0z"
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="98" height="96" viewBox="0 0 98 96" '
        'role="img" aria-label="GitHub">\n'
        f'  <path fill="#181717" fill-rule="evenodd" clip-rule="evenodd" d="{path_data}"/>\n'
        "</svg>\n"
    )


def build_home_assets() -> dict[str, str]:
    """返回首页所需的矢量静态资源映射（键为相对于站点 ``public/`` 的路径）。

    :return: 相对路径至 UTF-8 SVG 文本内容的映射字典。
    """
    return {
        "home/topic-getting-started.svg": _svg_topic_getting_started(),
        "home/topic-messaging.svg": _svg_topic_messaging(),
        "home/topic-middleware.svg": _svg_topic_middleware(),
        "home/topic-features.svg": _svg_topic_features(),
        "home/topic-production.svg": _svg_topic_production(),
        "home/topic-api.svg": _svg_topic_api(),
        "home/github.svg": _svg_github_mark(),
    }


_DOCS_HOME_VUE = """<script setup lang="ts">
import { computed } from "vue";
import { useData, withBase } from "vitepress";
import imageColors from "virtual:akari-image-colors";
import { lookupImageMeta } from "../../heroColorCache";
import { useAkariColorScheme } from "../../composables/useColorScheme";

const EXTERNAL_URL = /^(?:[a-z][a-z\\d+.-]*:|\\/\\/)/i;

type HomeStat = {
  value: string;
  label: string;
  icon?: string;
};

type HomeLink = {
  label: string;
  href: string;
  icon?: string;
};

type HomeTopic = {
  title: string;
  description: string;
  href: string;
  image?: string;
  icon?: string;
  tag: string;
};

type HomeContribute = {
  title: string;
  description: string;
  icon?: string;
  logo?: string;
  links: HomeLink[];
};

type HomeSection = {
  eyebrow: string;
  title: string;
};

type HomeSections = {
  searchPlaceholder: string;
  statsLabel: string;
  topics: HomeSection;
  contributeLabel: string;
};

type HomeData = {
  title: string;
  lead: string;
  sections: HomeSections;
  stats: HomeStat[];
  topics: HomeTopic[];
  contribute: {
    cards: HomeContribute[];
  };
};

const { frontmatter, page, site, theme } = useData();
const { resolved } = useAkariColorScheme();
const isDark = computed(() => resolved.value === "dark");

const home = computed<HomeData | null>(() => {
  const value = frontmatter.value.home;
  if (!value) return null;
  if (typeof value === "string") {
    try {
      return JSON.parse(value) as HomeData;
    } catch {
      return null;
    }
  }
  return value as HomeData;
});

const brandLogo = computed(() => {
  const akari = (theme.value as { akari?: unknown }).akari;
  const brand = akari && typeof akari === "object" ? (akari as { brand?: unknown }).brand : undefined;
  if (brand && typeof brand === "object") {
    const record = brand as Record<string, unknown>;
    const key = isDark.value ? "logoDark" : "logo";
    const candidate = record[key] ?? record.logo;
    if (typeof candidate === "string" && candidate.trim()) {
      return candidate.trim();
    }
  }
  return "/logo.svg";
});

function isExternal(value: string): boolean {
  return EXTERNAL_URL.test(value);
}

function href(value: string): string {
  return value.startsWith("/") && !value.startsWith("//") ? withBase(value) : value;
}

function asset(value: string): string {
  if (isExternal(value)) return value;
  const normalized = value.startsWith("/") ? value : `/${value}`;
  return withBase(normalized);
}

function mediaStyle(value?: string): Record<string, string> | undefined {
  if (!value) return undefined;
  const meta = lookupImageMeta(imageColors, asset(value), page.value.filePath, site.value.base);
  return meta?.color ? { "--akari-media-color": meta.color } : undefined;
}
</script>

<template>
  <div v-if="home" class="akari-home" data-akari-media="managed">
    <div class="akari-home__hero-layer">
      <section class="akari-home__hero" aria-labelledby="akari-home-title">
        <AkariFluidWall
          class="akari-home__fluid"
          placement="center"
          variant="aurora"
          texture="none"
          :grid="0"
          height="auto"
        >
          <div class="akari-home__brand-badge" aria-hidden="true">
            <img :src="asset(brandLogo)" alt="" width="44" height="44" decoding="async" />
          </div>
          <h1 id="akari-home-title" class="akari-home__title">{{ home.title }}</h1>
          <p class="akari-home__lead">{{ home.lead }}</p>
          <div class="akari-home__search">
            <SearchDock
              variant="hero"
              immersive
              align="center"
              width="min(100%, 560px)"
              :placeholder="home.sections.searchPlaceholder"
            />
          </div>
        </AkariFluidWall>

        <div v-if="home.stats.length" class="akari-home__stats" :aria-label="home.sections.statsLabel">
          <div v-for="stat in home.stats" :key="stat.label" class="akari-home__stat">
            <span class="akari-home__stat-icon" aria-hidden="true">
              <m3e-icon :name.attr="stat.icon || 'description'"></m3e-icon>
            </span>
            <strong>{{ stat.value }}</strong>
            <span>{{ stat.label }}</span>
          </div>
        </div>
      </section>
    </div>

    <div class="akari-home__content">
      <section v-if="home.topics.length" class="akari-home__section" aria-labelledby="akari-home-topics">
        <header class="akari-home__section-head">
          <div>
            <p class="akari-home__eyebrow">{{ home.sections.topics.eyebrow }}</p>
            <h2 id="akari-home-topics">{{ home.sections.topics.title }}</h2>
          </div>
        </header>

        <div class="akari-home__topic-grid">
          <a v-for="topic in home.topics" :key="topic.title" class="akari-home__topic" :href="href(topic.href)">
            <span v-if="topic.image" class="akari-home__topic-media" :style="mediaStyle(topic.image)">
              <img
                class="akari-home__topic-image"
                :src="asset(topic.image)"
                alt=""
                width="640"
                height="400"
                loading="lazy"
                decoding="async"
              />
            </span>
            <span v-else class="akari-home__topic-fallback" aria-hidden="true">
              <m3e-icon :name.attr="topic.icon || 'article'"></m3e-icon>
            </span>
            <span class="akari-home__topic-copy">
              <span class="akari-home__topic-tag">{{ topic.tag }}</span>
              <strong>{{ topic.title }}</strong>
              <span class="akari-home__topic-description">{{ topic.description }}</span>
            </span>
          </a>
        </div>
      </section>

      <section
        v-if="home.contribute.cards.length"
        class="akari-home__contribute"
        :aria-label="home.sections.contributeLabel"
      >
        <article v-for="card in home.contribute.cards" :key="card.title" class="akari-home__contribute-card">
          <div class="akari-home__contribute-head">
            <span v-if="card.logo" class="akari-home__contribute-logo-frame">
              <img
                class="akari-home__contribute-logo"
                :src="asset(card.logo)"
                :alt="card.title"
                width="26"
                height="26"
                loading="lazy"
                decoding="async"
              />
            </span>
            <span v-else class="akari-home__contribute-icon">
              <m3e-icon :name.attr="card.icon || 'code'" aria-hidden="true"></m3e-icon>
            </span>
            <h2>{{ card.title }}</h2>
          </div>
          <p>{{ card.description }}</p>
          <div class="akari-home__contribute-links">
            <a
              v-for="link in card.links"
              :key="link.label"
              :href="href(link.href)"
              :target="isExternal(link.href) ? '_blank' : undefined"
              :rel="isExternal(link.href) ? 'noreferrer' : undefined"
            >
              <m3e-icon v-if="link.icon" :name.attr="link.icon" aria-hidden="true"></m3e-icon>
              <span>{{ link.label }}</span>
              <m3e-icon
                :name.attr="isExternal(link.href) ? 'open_in_new' : 'arrow_forward'"
                aria-hidden="true"
              ></m3e-icon>
            </a>
          </div>
        </article>
      </section>
    </div>
  </div>
</template>

<style scoped>
.akari-home {
  --home-radius: 24px;
  display: flex;
  flex-direction: column;
  gap: clamp(24px, 3vw, 36px);
  color: var(--md-sys-color-on-surface);
}

.akari-home__hero-layer {
  width: calc(100% + 48px);
  margin: -24px -24px 0;
}

.akari-home__content {
  position: relative;
  z-index: 2;
  display: flex;
  flex-direction: column;
  width: calc(100% + 48px);
  margin-inline: -24px;
  padding-block: 0 20px;
  gap: clamp(32px, 5vw, 56px);
}

.akari-home a {
  color: inherit;
  text-decoration: none;
}

.akari-home p {
  max-inline-size: none;
  margin-inline-start: 0;
}

.akari-home a::before {
  content: none !important;
  display: none !important;
}

@media (max-width: 600px) {
  .akari-home__hero-layer {
    width: calc(100% + 8px);
    margin: -12px -4px 0;
  }

  .akari-home__content {
    width: calc(100% + 8px);
    margin-inline: -4px;
  }
}

@media (min-width: 960px) {
  .akari-home__hero-layer {
    width: calc(100% + 80px);
    margin-block: -24px 0;
    margin-inline: -24px -56px;
  }

  .akari-home__content {
    width: calc(100% + 80px);
    margin-inline: -24px -56px;
  }
}

.akari-home__hero {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.akari-home__fluid {
  inline-size: 100%;
}

.akari-home :deep(.akari-fluid-wall) {
  border: 0;
  border-radius: 32px;
  min-block-size: clamp(280px, 34vh, 360px);
}

.akari-home :deep(.akari-fluid-wall__veil) {
  opacity: 0.72;
}

.akari-home :deep(.akari-fluid-wall__block[data-slot="main"]) {
  max-inline-size: none;
  inline-size: 100%;
  align-items: center;
  gap: 12px;
}

:global(.akari-search-dock[data-variant="hero"] .akari-search-trigger) {
  border: 1px solid var(--md-sys-color-outline-variant) !important;
  box-shadow: none !important;
}

.akari-home__brand-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 56px;
  height: 56px;
  border-radius: 18px;
  background-color: var(--md-sys-color-surface-container-lowest);
  box-shadow: var(--akari-doc-elevation-level1);
}

.akari-home__brand-badge img {
  display: block;
  width: 40px;
  height: 40px;
  margin: 0;
}

.akari-home__title {
  align-self: center;
  margin: 0;
  max-inline-size: 16em;
  color: var(--md-sys-color-on-surface);
  font-size: clamp(2.1rem, 3.8vw, 3.35rem);
  font-weight: 500;
  line-height: 1.08;
  letter-spacing: -0.04em;
  text-align: center;
  text-wrap: balance;
}

.akari-home__lead {
  align-self: center;
  max-inline-size: 42em;
  margin: 0 auto;
  color: var(--md-sys-color-on-surface-variant);
  font-size: clamp(0.95rem, 1.15vw, 1.06rem);
  line-height: 1.6;
  text-align: center;
}

.akari-home__search {
  width: min(100%, 560px);
  margin: 12px auto 0;
}

.akari-home__stats {
  position: relative;
  z-index: 2;
  display: grid;
  width: 100%;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-block-start: 4px;
}

.akari-home__stat {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-height: 88px;
  padding: 14px 16px;
  border: 1px solid var(--md-sys-color-outline-variant);
  border-radius: 20px;
  background-color: transparent;
  color: var(--md-sys-color-on-surface);
}

.akari-home__stat-icon {
  position: absolute;
  inset-block-start: 12px;
  inset-inline-end: 12px;
  color: var(--md-sys-color-on-surface-variant);
  opacity: 0.8;
  font-size: 1.15rem;
  line-height: 1;
}

.akari-home__stat strong {
  font-size: clamp(1.5rem, 2.3vw, 2rem);
  font-weight: 500;
  line-height: 1.1;
  letter-spacing: -0.03em;
}

.akari-home__stat > span:last-child {
  color: var(--md-sys-color-on-surface-variant);
  font-size: 0.82rem;
  opacity: 0.9;
}

.akari-home__section-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
  margin-bottom: clamp(20px, 2.5vw, 28px);
}

.akari-home__eyebrow {
  margin: 0 0 8px;
  color: var(--md-sys-color-primary);
  font-size: 0.72rem;
  font-weight: 600;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}

.akari-home__section-head h2 {
  margin: 0;
  font-size: clamp(1.9rem, 3.2vw, 2.75rem);
  font-weight: 500;
  line-height: 1.1;
  letter-spacing: -0.035em;
}

.akari-home__topic-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.akari-home__topic {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--md-sys-color-outline-variant);
  border-radius: var(--home-radius);
  background-color: var(--md-sys-color-surface-container-low);
  color: var(--md-sys-color-on-surface);
  transition: background-color 180ms ease, border-color 180ms ease;
}

.akari-home__topic:hover,
.akari-home__topic:focus-visible {
  border-color: var(--md-sys-color-primary);
  background-color: var(--md-sys-color-surface-container);
}

.akari-home__topic-media {
  display: block;
  width: 100%;
  margin: 0;
  background-color: color-mix(
    in srgb,
    var(--akari-media-color, var(--md-sys-color-primary)) 12%,
    var(--md-sys-color-surface-container)
  );
}

.akari-home__topic-image {
  display: block;
  width: 100%;
  height: auto;
  aspect-ratio: 16 / 10;
  margin: 0;
  border-radius: 0;
  object-fit: cover;
}

.akari-home__topic-fallback {
  display: grid;
  place-items: center;
  width: 100%;
  aspect-ratio: 16 / 10;
  background-color: var(--md-sys-color-surface-container-high);
  color: var(--md-sys-color-primary);
  font-size: 2.2rem;
}

.akari-home__topic-copy {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 18px 20px 22px;
}

.akari-home__topic-tag {
  color: var(--md-sys-color-primary);
  font-size: 0.68rem;
  font-weight: 600;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.akari-home__topic-copy strong {
  font-size: 1.15rem;
  font-weight: 600;
  letter-spacing: -0.02em;
}

.akari-home__topic-description {
  color: var(--md-sys-color-on-surface-variant);
  font-size: 0.85rem;
  line-height: 1.6;
}

.akari-home__contribute {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.akari-home__contribute-card {
  display: flex;
  flex-direction: column;
  padding: clamp(22px, 3vw, 30px);
  border: 1px solid var(--md-sys-color-outline-variant);
  border-radius: var(--home-radius);
  background-color: var(--md-sys-color-surface-container-low);
}

.akari-home__contribute-head {
  display: flex;
  align-items: center;
  gap: 14px;
}

.akari-home__contribute-head h2 {
  margin: 0;
  font-size: clamp(1.35rem, 2.1vw, 1.7rem);
  font-weight: 500;
  line-height: 1.2;
  letter-spacing: -0.03em;
}

.akari-home__contribute-icon,
.akari-home__contribute-logo-frame {
  display: grid;
  flex: 0 0 auto;
  place-items: center;
  width: 42px;
  height: 42px;
  border-radius: 12px;
  background-color: var(--md-sys-color-surface-container-lowest);
  color: var(--md-sys-color-primary);
}

.akari-home__contribute-logo {
  display: block;
  width: 24px;
  height: 24px;
  margin: 0;
}

:global(html.dark) .akari-home__contribute-logo-frame {
  background-color: var(--md-sys-color-inverse-surface);
}

.akari-home__contribute-card > p {
  max-width: 42em;
  margin: 14px 0 0;
  color: var(--md-sys-color-on-surface-variant);
  font-size: 0.92rem;
  line-height: 1.65;
}

.akari-home__contribute-links {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 18px;
  margin-top: auto;
  padding-top: 18px;
}

.akari-home__contribute-links a {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border-bottom: 1px solid transparent;
  color: var(--md-sys-color-primary);
  font-size: 0.85rem;
  font-weight: 500;
  transition: border-color 180ms ease;
}

.akari-home__contribute-links a:hover,
.akari-home__contribute-links a:focus-visible {
  border-color: var(--md-sys-color-primary);
}

@media (max-width: 900px) {
  .akari-home__content {
    gap: 40px;
  }

  .akari-home__contribute {
    grid-template-columns: 1fr;
  }

  .akari-home__topic-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .akari-home__stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .akari-home__title {
    font-size: clamp(1.6rem, 7.2vw, 2.25rem);
  }

  .akari-home__topic-grid {
    grid-template-columns: 1fr;
  }
}
</style>
"""


def render_home_component() -> str:
    """返回适配 ``akari-bot-docs-template`` 的 ``DocsHome.vue`` 单文件组件源码。

    :return: 完整的 Vue 单文件组件源码文本。
    """
    return _DOCS_HOME_VUE


def build_home_theme_files(component_name: str = HOME_COMPONENT_NAME) -> dict[str, str]:
    """返回需要写入 ``.vitepress/theme/`` 的首页组件文件映射。

    :param component_name: 主题清单声明的首页组件名称，默认为 ``DocsHome``。
    :return: 相对于主题目录的路径至文件源码的映射字典。
    """
    name = component_name.strip() or HOME_COMPONENT_NAME
    return {f"{HOME_THEME_COMPONENTS_DIR}/{name}.vue": render_home_component()}
