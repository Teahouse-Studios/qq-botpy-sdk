"""文档生成管线共享的数据模型与异常定义。

该模块仅定义跨层共享的数据模型与异常类型，作为上下游模块的单向基础依赖。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class DocsGenerationError(RuntimeError):
    """文档生成、链接校验或站点构建失败时抛出的异常。"""


@dataclass(frozen=True)
class ProjectMetadata:
    """从 ``pyproject.toml`` 提取的项目元数据。

    :param name: PyPI 包名。
    :param version: 当前版本号。
    :param description: 项目一句话说明。
    :param requires_python: Python 版本要求声明。
    :param dependencies: 核心运行时依赖声明列表。
    :param repository_url: 源码仓库地址。
    :param issues_url: 问题反馈地址。
    :param optional_dependencies: 可选依赖组名称至依赖列表的映射。
    """

    name: str
    version: str
    description: str
    requires_python: str
    dependencies: tuple[str, ...]
    repository_url: str
    issues_url: str
    optional_dependencies: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class SidebarGroupSpec:
    """侧边栏分类内的嵌套子分组声明。

    :param key: 子分组唯一标识。
    :param text: 子分组展示名称。
    :param collapsed: 是否默认折叠，为 ``False`` 时默认展开。
    """

    key: str
    text: str
    collapsed: bool = False


@dataclass(frozen=True)
class CategorySpec:
    """侧边栏顶层分类声明。

    :param key: 分类唯一标识。
    :param text: 分类展示名称。
    :param icon: Material 图标名称。
    :param groups: 分类内可选的嵌套子分组声明列表。
    :param collapsed: 分类在移动端抽屉中是否默认折叠。
    """

    key: str
    text: str
    icon: str
    groups: tuple[SidebarGroupSpec, ...] = ()
    collapsed: bool = False


@dataclass(frozen=True)
class PageSpec:
    """单个文档页面的来源与目标路径映射。

    :param source_rel: 相对于仓库根目录的源文件路径。
    :param dest_rel: 相对于站点源码根目录的目标路径。
    :param category: 所属侧边栏分类标识。
    :param title_override: 覆盖默认一级标题时使用的名称。
    :param group: 所属侧边栏子分组标识，为空时直接列在顶层分类下。
    """

    source_rel: str
    dest_rel: str
    category: str
    title_override: str = ""
    group: str = ""


@dataclass(frozen=True)
class ApiSectionSpec:
    """公开 API 领域分组声明。

    :param key: 分组标识，同时对应子包前缀与侧边栏子分组标识。
    :param title: 分组展示标题。
    :param summary: 分组覆盖范围说明。
    """

    key: str
    title: str
    summary: str


@dataclass(frozen=True)
class SiteConfig:
    """站点结构、分类、页面映射与过滤规则的声明式配置。

    :param title: 站点主标题。
    :param description: 站点描述。
    :param lang: 站点默认语言标签。
    :param default_base: 默认基础路径。
    :param repository_url: 默认仓库地址。
    :param seed_color: 默认主题色（十六进制色值）。
    :param footer_message: 页脚简介文案。
    :param footer_copyright: 页脚版权文案。
    :param categories: 侧边栏分类定义列表。
    :param curated_pages: 明确归类的页面映射列表。
    :param api_sections: 公开 API 领域分组定义列表。
    :param excluded_doc_filenames: 明确排除的文档文件名或相对路径集合。
    :param allowed_image_suffixes: 允许随文档发布的图片扩展名集合。
    :param extra_docs_category: 未单独归类的正式 Markdown 文档默认归入的分类标识。
    """

    title: str
    description: str
    lang: str
    default_base: str
    repository_url: str
    seed_color: str
    footer_message: str
    footer_copyright: str
    categories: tuple[CategorySpec, ...]
    curated_pages: tuple[PageSpec, ...]
    api_sections: tuple[ApiSectionSpec, ...]
    excluded_doc_filenames: frozenset[str]
    allowed_image_suffixes: frozenset[str]
    extra_docs_category: str = "reference"


@dataclass(frozen=True)
class SourceDocument:
    """已读取到内存中的原始 Markdown 文档。

    :param spec: 页面映射声明。
    :param source_path: 已解析的绝对源文件路径。
    :param raw_text: 原始 Markdown 文本内容。
    """

    spec: PageSpec
    source_path: Path
    raw_text: str


@dataclass(frozen=True)
class AssetFile:
    """需要复制到站点静态资源目录的源文件描述。

    :param source_path: 原始文件绝对路径。
    :param public_rel: 相对于站点 ``public/`` 目录的输出路径。
    """

    source_path: Path
    public_rel: str


@dataclass(frozen=True)
class SourceCollection:
    """文档源文件收集阶段生成的结构化集合。

    :param readme_path: 仓库根目录 ``README.md`` 绝对路径，缺失时为 ``None``。
    :param readme_text: ``README.md`` 文本内容。
    :param documents: 所有正式文档页面列表。
    :param images: 允许发布的文档图片列表。
    """

    readme_path: Path | None
    readme_text: str
    documents: tuple[SourceDocument, ...]
    images: tuple[AssetFile, ...]


@dataclass(frozen=True)
class ApiParameter:
    """从源码与 docstring 提取的结构化参数信息。

    :param name: 参数名，可变参数携带 ``*`` 或 ``**`` 前缀。
    :param type_annotation: 参数类型注解字符串。
    :param default: 参数默认值展示文本。
    :param description: 参数用途说明文本。
    """

    name: str
    type_annotation: str = ""
    default: str = ""
    description: str = ""


@dataclass(frozen=True)
class ApiRaise:
    """从 docstring 提取的异常抛出说明。

    :param exception: 异常类型名称。
    :param description: 触发条件与原因说明。
    """

    exception: str
    description: str = ""


@dataclass(frozen=True)
class ApiAttribute:
    """从源码静态提取的公开类属性、数据类字段、``TypedDict`` 键或枚举成员。

    :param name: 属性名称。
    :param type_annotation: 属性类型注解字符串。
    :param default: 属性默认值或枚举取值展示文本。
    :param description: 属性说明文本。
    """

    name: str
    type_annotation: str = ""
    default: str = ""
    description: str = ""


@dataclass(frozen=True)
class ApiConstant:
    """从源码静态提取的模块级公开常量或类型别名。

    :param name: 常量标识符名称。
    :param type_annotation: 可选的类型注解字符串。
    :param value_repr: 简短且安全的字面量展示文本。
    :param description: 可选的常量说明文本。
    """

    name: str
    type_annotation: str
    value_repr: str
    description: str = ""


@dataclass(frozen=True)
class ApiMember:
    """从源码静态提取的函数、方法或属性信息。

    :param name: 函数、方法或属性名称。
    :param signature: 完整定义签名（可包含装饰器与多行折行）。
    :param summary: 首段简要说明文本。
    :param description: 去除 Sphinx 字段段后的完整正文说明。
    :param parameters: 结构化参数列表。
    :param return_type: 返回值类型注解字符串。
    :param return_description: 返回值说明文本。
    :param raises: 可能抛出的异常说明列表。
    :param kind: 成员类型（``function``、``method``、``classmethod``、``staticmethod`` 或 ``property``）。
    """

    name: str
    signature: str
    summary: str
    description: str = ""
    parameters: tuple[ApiParameter, ...] = ()
    return_type: str = ""
    return_description: str = ""
    raises: tuple[ApiRaise, ...] = ()
    kind: str = "method"


@dataclass(frozen=True)
class ApiClass:
    """从源码静态提取的公开类信息。

    :param name: 类名。
    :param bases: 公开基类名称列表。
    :param summary: 类首段简要说明文本。
    :param methods: 公开方法与属性列表。
    :param description: 类完整正文说明文本。
    :param attributes: 公开类属性、数据类字段、``TypedDict`` 键或枚举成员列表。
    :param import_paths: 推荐的导入模块路径列表，按简洁程度排序。
    """

    name: str
    bases: tuple[str, ...]
    summary: str
    methods: tuple[ApiMember, ...]
    description: str = ""
    attributes: tuple[ApiAttribute, ...] = ()
    import_paths: tuple[str, ...] = ()


@dataclass(frozen=True)
class ApiModule:
    """从源码静态提取的公开模块信息。

    :param module_name: Python 点分模块路径。
    :param relative_path: 相对于仓库根目录的源码路径。
    :param section: 所属 API 领域分组标识。
    :param summary: 模块说明文本。
    :param classes: 公开类列表。
    :param functions: 公开函数列表。
    :param constants: 公开常量列表。
    :param symbol_imports: 符号名称至推荐导入模块路径列表的映射。
    """

    module_name: str
    relative_path: str
    section: str
    summary: str
    classes: tuple[ApiClass, ...]
    functions: tuple[ApiMember, ...]
    constants: tuple[ApiConstant, ...] = ()
    symbol_imports: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class RenderedPage:
    """完成链接重写与 front matter 组装的页面数据。

    :param dest_rel: 相对于站点源码根目录的输出路径。
    :param route: 以 ``/`` 开头的站内路由。
    :param title: 页面标题。
    :param description: 页面描述。
    :param category: 所属分类标识，首页为空字符串。
    :param content: 最终 Markdown 文本。
    :param headings: 页面内已提取的标题锚点集合。
    :param group: 所属侧边栏子分组标识，无分组时为空字符串。
    """

    dest_rel: str
    route: str
    title: str
    description: str
    category: str
    content: str
    headings: frozenset[str]
    group: str = ""


@dataclass(frozen=True)
class LinkIssue:
    """断链校验发现的单条问题记录。

    :param page_rel: 所在页面相对路径。
    :param lineno: 所在行号。
    :param target: 原始链接目标。
    :param reason: 失败原因说明。
    """

    page_rel: str
    lineno: int
    target: str
    reason: str


@dataclass(frozen=True)
class ThemeSpec:
    """从外部主题清单 ``docs-theme.json`` 读取的主题规格。

    :param name: 主题名称。
    :param version: 主题版本号。
    :param root: 主题仓库根目录。
    :param theme_dir: 主题源码目录。
    :param vitepress_version: 声明的 VitePress 版本。
    :param node_major: 要求的 Node 主版本下限。
    :param dependencies: 声明的 npm 依赖映射。
    :param config: 主题配置声明映射。
    """

    name: str
    version: str
    root: Path
    theme_dir: Path
    vitepress_version: str
    node_major: int
    dependencies: Mapping[str, str] = field(default_factory=dict)
    config: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SiteBundle:
    """独立于静态站点引擎的完整内存站点集合。

    :param metadata: 项目元数据。
    :param base: 规范化后的站点基础路径。
    :param pages: 已通过校验的全部页面。
    :param assets: 需要复制的磁盘静态资源。
    :param generated_assets: 需要直接写入 ``public/`` 的文本型静态资源映射。
    :param api_modules: 提取出的全部公开 API 模块。
    :param nav_by_category: 按分类组织的导航条目列表。
    :param theme_files: 需要写入站点主题目录的补充组件或样式文件映射。
    """

    metadata: ProjectMetadata
    base: str
    pages: tuple[RenderedPage, ...]
    assets: tuple[AssetFile, ...]
    generated_assets: Mapping[str, str]
    api_modules: tuple[ApiModule, ...]
    nav_by_category: Mapping[str, tuple[dict[str, str], ...]]
    theme_files: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class GenerationSummary:
    """一次文档源码生成的输出摘要。

    :param src_dir: 输出的站点源码目录。
    :param base: 规范化后的站点基础路径。
    :param page_count: 生成页面总数。
    :param api_module_count: 提取的公开 API 模块数。
    :param routes: 站点有效页面路由集合。
    :param api_page_count: 生成的 API 参考页面总数（包含索引页）。
    """

    src_dir: Path
    base: str
    page_count: int
    api_module_count: int
    routes: frozenset[str]
    api_page_count: int = 0
