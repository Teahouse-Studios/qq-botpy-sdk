"""站点声明式配置、默认排除规则与基础路径规范化工具。"""

from __future__ import annotations

from pathlib import Path

from .models import ApiSectionSpec, CategorySpec, PageSpec, SidebarGroupSpec, SiteConfig

DEFAULT_REPO_URL = "https://github.com/Teahouse-Studios/qq-botpy-sdk"
DEFAULT_BASE = "/qq-botpy-sdk/"
DEFAULT_THEME_RELATIVE = Path("vendor") / "akari-bot-docs-template"
DEFAULT_WORK_RELATIVE = Path("docs") / "_build"
DEFAULT_SEED_COLOR = "#2563EB"
DEFAULT_NODE_MAJOR = 22

EXCLUDED_DOC_FILENAMES = frozenset({"architecture-audit.md"})
ALLOWED_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".avif"})

LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="qq-botpy-sdk">
  <rect width="64" height="64" rx="18" fill="#2563EB"/>
  <rect x="14" y="18" width="36" height="26" rx="11" fill="#EFF6FF"/>
  <circle cx="26" cy="31" r="3.5" fill="#1D4ED8"/>
  <circle cx="38" cy="31" r="3.5" fill="#1D4ED8"/>
  <path d="M26 44l6 7 6-7" fill="#EFF6FF"/>
</svg>
"""


def normalize_base(base: str | None) -> str:
    """将站点基础路径规范化为以 ``/`` 开头且以 ``/`` 结尾的形式。

    :param base: 原始基础路径，为空时回退至 ``/``。
    :return: 规范化后的站点基础路径。
    """
    cleaned = (base or "").strip()
    if not cleaned or cleaned == "/":
        return "/"
    return f"/{cleaned.strip('/')}/"


def default_site_config() -> SiteConfig:
    """返回 ``qq-botpy-sdk`` 默认的声明式站点配置。

    :return: 包含分类、页面映射、API 领域分组与排除规则的站点配置对象。
    """
    api_sections = (
        ApiSectionSpec("core", "核心客户端", "机器人客户端入口、平台接口及事件对象"),
        ApiSectionSpec("protocol", "协议层", "HTTP 通信、网关传输及协议错误处理"),
        ApiSectionSpec("middleware", "中间件", "消息中间件管线、内置策略及命令路由"),
        ApiSectionSpec("storage", "持久化存储", "异步键值存储接口及内置存储后端"),
        ApiSectionSpec("ext", "扩展工具", "定时任务、命令装饰器及常用辅助函数"),
        ApiSectionSpec("types", "类型定义", "开放平台消息、频道及网关数据结构"),
    )
    api_sidebar_groups = tuple(
        SidebarGroupSpec(key=section.key, text=section.title, collapsed=True) for section in api_sections
    )
    return SiteConfig(
        title="qq-botpy-sdk",
        description="面向 QQ 机器人开放平台的异步 Python SDK",
        lang="zh-CN",
        default_base=DEFAULT_BASE,
        repository_url=DEFAULT_REPO_URL,
        seed_color=DEFAULT_SEED_COLOR,
        footer_message="面向 QQ 机器人开放平台的异步 Python SDK，由 Teahouse Studios 社区维护。",
        footer_copyright="MIT License · Teahouse Studios",
        categories=(
            CategorySpec(key="getting-started", text="起步", icon="rocket_launch"),
            CategorySpec(
                key="messaging",
                text="消息收发",
                icon="chat",
                groups=(
                    SidebarGroupSpec(key="messaging", text="消息处理"),
                    SidebarGroupSpec(key="media", text="媒体处理"),
                ),
            ),
            CategorySpec(
                key="framework",
                text="功能扩展",
                icon="widgets",
                groups=(
                    SidebarGroupSpec(key="middleware", text="中间件"),
                    SidebarGroupSpec(key="storage", text="持久化存储"),
                    SidebarGroupSpec(key="features", text="平台功能"),
                ),
            ),
            CategorySpec(key="production", text="生产部署", icon="shield"),
            CategorySpec(
                key="api",
                text="API 参考",
                icon="code",
                groups=api_sidebar_groups,
                collapsed=True,
            ),
            CategorySpec(key="reference", text="参考资料", icon="menu_book"),
        ),
        curated_pages=(
            PageSpec("docs/getting-started/installation.md", "getting-started/installation.md", "getting-started"),
            PageSpec("docs/getting-started/quickstart.md", "getting-started/quickstart.md", "getting-started"),
            PageSpec("docs/getting-started/configuration.md", "getting-started/configuration.md", "getting-started"),
            PageSpec(
                "docs/messaging/receiving-events.md",
                "messaging/receiving-events.md",
                "messaging",
                group="messaging",
            ),
            PageSpec(
                "docs/messaging/sending-messages.md",
                "messaging/sending-messages.md",
                "messaging",
                group="messaging",
            ),
            PageSpec("docs/messaging/streaming.md", "messaging/streaming.md", "messaging", group="messaging"),
            PageSpec("docs/messaging/interactions.md", "messaging/interactions.md", "messaging", group="messaging"),
            PageSpec("docs/media/rich-media.md", "media/rich-media.md", "messaging", group="media"),
            PageSpec("docs/media/media-images.md", "media/media-images.md", "messaging", group="media"),
            PageSpec("docs/media/audio.md", "media/audio.md", "messaging", group="media"),
            PageSpec("docs/middleware/pipeline.md", "middleware/pipeline.md", "framework", group="middleware"),
            PageSpec("docs/middleware/commands.md", "middleware/commands.md", "framework", group="middleware"),
            PageSpec("docs/middleware/builtin.md", "middleware/builtin.md", "framework", group="middleware"),
            PageSpec("docs/storage/kv-store.md", "storage/kv-store.md", "framework", group="storage"),
            PageSpec("docs/storage/adapters.md", "storage/adapters.md", "framework", group="storage"),
            PageSpec(
                "docs/features/group-management.md",
                "features/group-management.md",
                "framework",
                group="features",
            ),
            PageSpec("docs/features/menu.md", "features/menu.md", "framework", group="features"),
            PageSpec("docs/features/panel.md", "features/panel.md", "framework", group="features"),
            PageSpec("docs/features/guild.md", "features/guild.md", "framework", group="features"),
            PageSpec("docs/production/gateway.md", "production/gateway.md", "production"),
            PageSpec("docs/production/webhook.md", "production/webhook.md", "production"),
            PageSpec("docs/production/rate-limits.md", "production/rate-limits.md", "production"),
            PageSpec("docs/production/error-handling.md", "production/error-handling.md", "production"),
            PageSpec("docs/production/logging.md", "production/logging.md", "production"),
            PageSpec("docs/production/http-client.md", "production/http-client.md", "production"),
            PageSpec("docs/README.md", "reference/doc-index.md", "reference", title_override="文档索引"),
            PageSpec("MIGRATION.md", "reference/migration.md", "reference", title_override="迁移指南"),
            PageSpec("docs/reference/event-callbacks.md", "reference/event-callbacks.md", "reference"),
            PageSpec("docs/reference/extensions.md", "reference/extensions.md", "reference"),
            PageSpec("docs/reference/local-testing.md", "reference/local-testing.md", "reference"),
            PageSpec("examples/README.md", "reference/examples.md", "reference", title_override="示例目录"),
        ),
        api_sections=api_sections,
        excluded_doc_filenames=EXCLUDED_DOC_FILENAMES,
        allowed_image_suffixes=ALLOWED_IMAGE_SUFFIXES,
        extra_docs_category="reference",
    )
