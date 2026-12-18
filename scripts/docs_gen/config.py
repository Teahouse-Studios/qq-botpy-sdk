"""站点声明式配置、默认排除规则与基础路径规范化工具。"""

from __future__ import annotations

from pathlib import Path

from .models import ApiSectionSpec, CategorySpec, PageSpec, SiteConfig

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

    :return: 包含分类、页面映射、API 分节与排除规则的站点配置对象。
    """
    return SiteConfig(
        title="qq-botpy-sdk",
        description="基于 QQ 机器人开放平台的异步 Python SDK 与机器人开发框架",
        lang="zh-CN",
        default_base=DEFAULT_BASE,
        repository_url=DEFAULT_REPO_URL,
        seed_color=DEFAULT_SEED_COLOR,
        footer_message="基于 QQ 机器人开放平台的异步 Python SDK 与机器人开发框架，由 Teahouse Studios 社区维护。",
        footer_copyright="MIT License · Teahouse Studios",
        categories=(
            CategorySpec(key="guide", text="快速入门", icon="rocket_launch"),
            CategorySpec(key="protocol", text="协议与机制", icon="layers"),
            CategorySpec(key="modules", text="业务模块", icon="widgets"),
            CategorySpec(key="api", text="API 参考", icon="code"),
            CategorySpec(key="reference", text="参考与迁移", icon="menu_book"),
        ),
        curated_pages=(
            PageSpec("docs/getting-started.md", "guide/getting-started.md", "guide"),
            PageSpec("docs/events.md", "guide/events.md", "guide"),
            PageSpec("docs/messaging.md", "guide/messaging.md", "guide"),
            PageSpec("docs/media.md", "guide/media.md", "guide"),
            PageSpec("docs/middleware-and-storage.md", "protocol/middleware-and-storage.md", "protocol"),
            PageSpec("docs/transport.md", "protocol/transport.md", "protocol"),
            PageSpec("docs/rate-limits.md", "protocol/rate-limits.md", "protocol"),
            PageSpec("docs/error-handling.md", "protocol/error-handling.md", "protocol"),
            PageSpec("docs/group-management.md", "modules/group-management.md", "modules"),
            PageSpec("docs/menu-and-panel.md", "modules/menu-and-panel.md", "modules"),
            PageSpec("docs/guild-and-legacy.md", "modules/guild-and-legacy.md", "modules"),
            PageSpec("docs/README.md", "reference/doc-index.md", "reference", title_override="文档索引"),
            PageSpec("MIGRATION.md", "reference/migration.md", "reference", title_override="迁移指南"),
            PageSpec("examples/README.md", "reference/examples.md", "reference", title_override="示例目录"),
        ),
        api_sections=(
            ApiSectionSpec("core", "核心客户端与模型", "核心入口、客户端、鉴权、事件对象与日志接口"),
            ApiSectionSpec("protocol", "协议与传输层", "HTTP 客户端、频率限制、重连策略、媒体上传、流式回复与 Webhook 传输"),
            ApiSectionSpec("middleware", "中间件管线", "统一消息中间件抽象、内置策略中间件与命令路由"),
            ApiSectionSpec("storage", "持久化存储", "异步键值存储协议、文件后端与会话历史适配器"),
            ApiSectionSpec("ext", "扩展工具", "定时任务、颜色转换、命令装饰器与 YAML 读取辅助模块"),
            ApiSectionSpec("types", "类型定义", "开放平台消息、频道、表情、日程与网关数据结构定义"),
        ),
        excluded_doc_filenames=EXCLUDED_DOC_FILENAMES,
        allowed_image_suffixes=ALLOWED_IMAGE_SUFFIXES,
        extra_docs_category="reference",
    )
