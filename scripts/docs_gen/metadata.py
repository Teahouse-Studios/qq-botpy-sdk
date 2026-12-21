"""读取仓库 ``pyproject.toml`` 中的项目版本、依赖与链接元数据。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from .config import DEFAULT_REPO_URL
from .models import DocsGenerationError, ProjectMetadata

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 兼容分支。
    tomllib = None  # type: ignore[assignment]

_PYTHON_MIN_PATTERN = re.compile(r"(?:>=|==|~=)\s*(\d+(?:\.\d+)+)")
_ANY_VERSION_PATTERN = re.compile(r"(\d+(?:\.\d+)+)")


def load_project_metadata(repo_root: Path) -> ProjectMetadata:
    """从仓库根目录的 ``pyproject.toml`` 提取项目元数据。

    :param repo_root: 仓库根目录。
    :return: 解析后的项目元数据对象。
    :raises DocsGenerationError: ``pyproject.toml`` 缺失或 TOML 语法无效。
    """
    pyproject_path = Path(repo_root) / "pyproject.toml"
    if not pyproject_path.is_file():
        raise DocsGenerationError(f"缺少 pyproject.toml 文件：{pyproject_path}")
    text = pyproject_path.read_text(encoding="utf-8")
    if tomllib is not None:
        return _parse_with_tomllib(text)
    return _parse_pyproject_fallback(text)


def _parse_with_tomllib(text: str) -> ProjectMetadata:
    try:
        data = tomllib.loads(text)
    except ValueError as exc:
        raise DocsGenerationError(f"解析 pyproject.toml 失败：{exc}") from exc
    project = data.get("project") if isinstance(data, Mapping) else {}
    if not isinstance(project, Mapping):
        project = {}
    urls = project.get("urls") if isinstance(project.get("urls"), Mapping) else {}
    raw_deps = project.get("dependencies")
    dependencies = tuple(str(item).strip() for item in raw_deps) if isinstance(raw_deps, list) else ()
    raw_optional = project.get("optional-dependencies")
    optional_dependencies: dict[str, tuple[str, ...]] = {}
    if isinstance(raw_optional, Mapping):
        for group_name, group_deps in raw_optional.items():
            if isinstance(group_deps, list):
                optional_dependencies[str(group_name).strip()] = tuple(str(item).strip() for item in group_deps)
    repo_url = str(urls.get("Repository") or urls.get("Homepage") or DEFAULT_REPO_URL).strip()
    issues_url = str(urls.get("Issues") or f"{repo_url.rstrip('/')}/issues").strip()
    return ProjectMetadata(
        name=str(project.get("name") or "qq-botpy-sdk").strip(),
        version=str(project.get("version") or "0.0.0").strip(),
        description=str(project.get("description") or "").strip(),
        requires_python=str(project.get("requires-python") or ">=3.10").strip(),
        dependencies=dependencies,
        repository_url=repo_url,
        issues_url=issues_url,
        optional_dependencies=optional_dependencies,
    )


def _parse_pyproject_fallback(text: str) -> ProjectMetadata:
    def _match_field(pattern: str, default: str) -> str:
        found = re.search(pattern, text, re.MULTILINE)
        return found.group(1).strip() if found else default

    deps_block = re.search(r"(?ms)^dependencies\s*=\s*\[(.*?)\]", text)
    deps: list[str] = []
    if deps_block:
        deps = [match.group(1).strip() for match in re.finditer(r'"([^"]+)"', deps_block.group(1))]
    optional_dependencies: dict[str, tuple[str, ...]] = {}
    opt_section = re.search(r"(?ms)^\[project\.optional-dependencies\]\s*\n(.*?)(?=^\[|\Z)", text)
    if opt_section:
        for group_match in re.finditer(r"(?ms)^([A-Za-z0-9_-]+)\s*=\s*\[(.*?)\]", opt_section.group(1)):
            items = tuple(item.group(1).strip() for item in re.finditer(r'"([^"]+)"', group_match.group(2)))
            optional_dependencies[group_match.group(1).strip()] = items
    repo_url = _match_field(r'^Repository\s*=\s*"([^"]+)"', DEFAULT_REPO_URL)
    issues_url = _match_field(r'^Issues\s*=\s*"([^"]+)"', f"{repo_url.rstrip('/')}/issues")
    return ProjectMetadata(
        name=_match_field(r'^name\s*=\s*"([^"]+)"', "qq-botpy-sdk"),
        version=_match_field(r'^version\s*=\s*"([^"]+)"', "0.0.0"),
        description=_match_field(r'^description\s*=\s*"([^"]+)"', ""),
        requires_python=_match_field(r'^requires-python\s*=\s*"([^"]+)"', ">=3.10"),
        dependencies=tuple(deps),
        repository_url=repo_url,
        issues_url=issues_url,
        optional_dependencies=optional_dependencies,
    )


def build_template_variables(metadata: ProjectMetadata) -> dict[str, str]:
    """根据项目元数据构造构建阶段可展开的 Markdown 模板变量映射。

    :param metadata: 从 ``pyproject.toml`` 读取的项目元数据。
    :return: 变量名称至字符串取值的映射字典。
    """
    return {
        "sdk.name": metadata.name,
        "sdk.version": metadata.version,
        "sdk.version_tag": f"v{metadata.version}",
        "sdk.requires_python": metadata.requires_python,
        "sdk.python_min": _extract_python_min_version(metadata.requires_python),
        "sdk.repository_url": metadata.repository_url,
        "sdk.issues_url": metadata.issues_url,
        "sdk.pypi_url": f"https://pypi.org/project/{metadata.name}/",
    }


def _extract_python_min_version(requires_python: str) -> str:
    match = _PYTHON_MIN_PATTERN.search(requires_python) or _ANY_VERSION_PATTERN.search(requires_python)
    return match.group(1) if match else requires_python
