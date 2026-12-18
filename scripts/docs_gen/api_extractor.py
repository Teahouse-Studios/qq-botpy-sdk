"""基于标准库 ``ast`` 的静态公开 API 提取器。

该模块仅解析 Python 源码并产出结构化数据模型，不导入目标包代码，也不耦合 Markdown 渲染。
当公开模块通过私有内部子包（例如 ``_api`` 或 ``_client``）组合混入类或重新导出符号时，
提取器通过静态相对导入解析补全公开类方法与导出定义，确保私有实现路径不暴露为独立模块。
"""

from __future__ import annotations

import ast
import re
from collections.abc import Collection, Mapping
from pathlib import Path

from .models import ApiClass, ApiConstant, ApiMember, ApiModule, SiteConfig

_CONSTANT_NAME_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]+$")
_TYPE_ALIAS_NAME_PATTERN = re.compile(r"^[A-Z][A-Za-z0-9]+$")
_MAX_CONSTANT_REPR_LEN = 80
_MAX_IMPORT_HOPS = 4


def extract_api_modules(
    repo_root: Path,
    site_config: SiteConfig,
    *,
    package_name: str = "botpy",
) -> list[ApiModule]:
    """扫描目标源码包并提取全部公开模块、类、函数与常量。

    :param repo_root: 仓库根目录。
    :param site_config: 声明式站点配置，用于确定公开 API 分节映射。
    :param package_name: 需要扫描的顶层 Python 包目录名。
    :return: 按模块路径排序的公开 API 模块列表。
    """
    resolved_root = Path(repo_root).expanduser().resolve()
    package_root = resolved_root / package_name
    if not package_root.is_dir():
        return []
    section_keys = frozenset(section.key for section in site_config.api_sections)
    ast_cache: dict[Path, ast.Module | None] = {}
    modules: list[ApiModule] = []
    for path in sorted(package_root.rglob("*.py")):
        rel_parts = path.relative_to(package_root).parts
        if any(part.startswith("_") and part != "__init__.py" for part in rel_parts):
            continue
        if path.name == "__init__.py" and len(rel_parts) == 1:
            continue
        module = extract_api_module(
            path,
            repo_root=resolved_root,
            package_root=package_root,
            package_name=package_name,
            section_keys=section_keys,
            _ast_cache=ast_cache,
        )
        if module is not None and (module.classes or module.functions or module.constants):
            modules.append(module)
    modules.sort(key=lambda item: item.module_name)
    return modules


def extract_api_module(
    path: Path,
    *,
    repo_root: Path,
    package_root: Path,
    package_name: str = "botpy",
    section_keys: Collection[str] = (),
    _ast_cache: dict[Path, ast.Module | None] | None = None,
) -> ApiModule | None:
    """从单个 Python 源文件静态提取公开模块数据模型。

    :param path: 目标 Python 源文件路径。
    :param repo_root: 仓库根目录。
    :param package_root: 顶层包根目录。
    :param package_name: 顶层包名称。
    :param section_keys: 允许映射为独立分节的子包名称集合。
    :return: 解析得到的模块模型，文件无法读取或语法无效时返回 ``None``。
    """
    cache = _ast_cache if _ast_cache is not None else {}
    resolved_path = path.resolve()
    tree = _load_ast(resolved_path, cache)
    if tree is None:
        return None

    resolved_pkg = package_root.resolve()
    rel_parts = resolved_path.relative_to(resolved_pkg).parts
    if resolved_path.name == "__init__.py":
        module_parts = (package_name, *rel_parts[:-1])
    else:
        module_parts = (package_name, *rel_parts[:-1], resolved_path.stem)
    module_name = ".".join(module_parts)
    section = rel_parts[0] if len(rel_parts) > 1 and rel_parts[0] in section_keys else "core"

    exported = _extract_dunder_all(tree)
    private_imports = _collect_private_imports(tree, resolved_path, resolved_pkg, cache)

    classes: list[ApiClass] = []
    functions: list[ApiMember] = []
    constants: list[ApiConstant] = []
    defined_names: set[str] = set()
    seen_constants: set[str] = set()

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            if _is_exported_name(node.name, exported):
                classes.append(_extract_api_class(node, private_imports))
                defined_names.add(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _is_exported_name(node.name, exported):
                functions.append(_extract_api_member(node))
                defined_names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for constant in _extract_api_constants(node, exported):
                if constant.name not in seen_constants:
                    constants.append(constant)
                    seen_constants.add(constant.name)
                    defined_names.add(constant.name)

    # 若公开模块的 __all__ 重新导出了私有子包（如 _client.config）中定义的类或函数，则在此并入公开文档。
    if exported is not None:
        for symbol_name in sorted(exported):
            if symbol_name in defined_names or symbol_name.startswith("_"):
                continue
            target = private_imports.get(symbol_name)
            if target is None:
                continue
            if isinstance(target, ast.ClassDef):
                classes.append(_extract_api_class(target, private_imports, name_override=symbol_name))
                defined_names.add(symbol_name)
            elif isinstance(target, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(_extract_api_member(target, name_override=symbol_name))
                defined_names.add(symbol_name)

    return ApiModule(
        module_name=module_name,
        relative_path=resolved_path.relative_to(repo_root.resolve()).as_posix(),
        section=section,
        summary=_extract_docstring_summary(ast.get_docstring(tree) or ""),
        classes=tuple(classes),
        functions=tuple(functions),
        constants=tuple(constants),
    )


def _load_ast(path: Path, cache: dict[Path, ast.Module | None]) -> ast.Module | None:
    if path in cache:
        return cache[path]
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, UnicodeDecodeError, SyntaxError):
        tree = None
    cache[path] = tree
    return tree


def _collect_private_imports(
    tree: ast.Module,
    source_path: Path,
    package_root: Path,
    cache: dict[Path, ast.Module | None],
) -> dict[str, ast.AST]:
    resolved_symbols: dict[str, ast.AST] = {}
    for node in tree.body:
        if not isinstance(node, ast.ImportFrom) or node.level <= 0:
            continue
        target_module = _resolve_relative_module(source_path, node.level, node.module, package_root)
        if target_module is None or not _is_private_subpackage_path(target_module, package_root):
            continue
        for alias in node.names:
            if alias.name == "*":
                continue
            local_name = alias.asname or alias.name
            symbol = _resolve_symbol_in_file(target_module, alias.name, package_root, cache, depth=0)
            if symbol is not None:
                resolved_symbols[local_name] = symbol
    return resolved_symbols


def _resolve_relative_module(source_path: Path, level: int, module: str | None, package_root: Path) -> Path | None:
    base_dir = source_path.parent
    for _ in range(level - 1):
        base_dir = base_dir.parent
    candidate = base_dir
    if module:
        for part in module.split("."):
            candidate = candidate / part
    for target in (candidate.with_suffix(".py"), candidate / "__init__.py"):
        resolved = target.resolve()
        if resolved.is_relative_to(package_root) and resolved.is_file():
            return resolved
    return None


def _is_private_subpackage_path(path: Path, package_root: Path) -> bool:
    rel_parts = path.resolve().relative_to(package_root).parts
    return any(part.startswith("_") and part != "__init__.py" for part in rel_parts)


def _resolve_symbol_in_file(
    file_path: Path,
    symbol_name: str,
    package_root: Path,
    cache: dict[Path, ast.Module | None],
    *,
    depth: int,
) -> ast.AST | None:
    if depth > _MAX_IMPORT_HOPS:
        return None
    tree = _load_ast(file_path, cache)
    if tree is None:
        return None
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == symbol_name:
            return node
    for node in tree.body:
        if not isinstance(node, ast.ImportFrom) or node.level <= 0:
            continue
        for alias in node.names:
            if (alias.asname or alias.name) != symbol_name:
                continue
            next_file = _resolve_relative_module(file_path, node.level, node.module, package_root)
            if next_file is None:
                return None
            return _resolve_symbol_in_file(next_file, alias.name, package_root, cache, depth=depth + 1)
    return None


def _extract_dunder_all(tree: ast.Module) -> frozenset[str] | None:
    names: list[str] = []
    found = False
    for node in tree.body:
        value: ast.AST | None = None
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    value = node.value
                    found = True
                    break
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "__all__":
                value = node.value
                found = True
        if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
            for element in value.elts:
                if isinstance(element, ast.Constant) and isinstance(element.value, str):
                    names.append(element.value)
    return frozenset(names) if found else None


def _is_exported_name(name: str, exported: frozenset[str] | None) -> bool:
    if name.startswith("_"):
        return False
    if exported is not None:
        return name in exported
    return True


def _is_exported_constant(name: str, exported: frozenset[str] | None, value: ast.AST | None = None) -> bool:
    if name.startswith("_"):
        return False
    if exported is not None:
        return name in exported
    if _CONSTANT_NAME_PATTERN.match(name):
        return True
    if _TYPE_ALIAS_NAME_PATTERN.match(name) and isinstance(value, (ast.Subscript, ast.Name, ast.Attribute)):
        return True
    return False


def _extract_api_class(
    node: ast.ClassDef,
    private_imports: Mapping[str, ast.AST],
    *,
    name_override: str = "",
) -> ApiClass:
    public_bases: list[str] = []
    inherited_mixins: list[ast.ClassDef] = []
    for base in node.bases:
        base_name = _safe_unparse(base)
        if isinstance(base, ast.Name) and base.id in private_imports:
            target = private_imports[base.id]
            if isinstance(target, ast.ClassDef):
                inherited_mixins.append(target)
                continue
        if not base_name.startswith("_"):
            public_bases.append(base_name)

    methods: list[ApiMember] = []
    seen_methods: set[str] = set()
    for owner in (node, *inherited_mixins):
        for child in owner.body:
            if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if child.name.startswith("_") and child.name != "__init__":
                continue
            if child.name in seen_methods:
                continue
            methods.append(_extract_api_member(child))
            seen_methods.add(child.name)

    return ApiClass(
        name=name_override or node.name,
        bases=tuple(public_bases),
        summary=_extract_docstring_summary(ast.get_docstring(node) or ""),
        methods=tuple(methods),
    )


def _extract_api_member(node: ast.FunctionDef | ast.AsyncFunctionDef, *, name_override: str = "") -> ApiMember:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    name = name_override or node.name
    args_text = _safe_unparse(node.args)
    returns = f" -> {_safe_unparse(node.returns)}" if node.returns is not None else ""
    signature = f"{prefix} {name}({args_text}){returns}"
    return ApiMember(
        name=name,
        signature=signature,
        summary=_extract_docstring_summary(ast.get_docstring(node) or ""),
    )


def _extract_api_constants(
    node: ast.Assign | ast.AnnAssign,
    exported: frozenset[str] | None,
) -> list[ApiConstant]:
    items: list[ApiConstant] = []
    if isinstance(node, ast.AnnAssign):
        if isinstance(node.target, ast.Name) and _is_exported_constant(node.target.id, exported, node.value):
            annotation = _safe_unparse(node.annotation)
            value_repr = _format_constant_value(node.value) if node.value is not None else ""
            items.append(ApiConstant(name=node.target.id, type_annotation=annotation, value_repr=value_repr))
        return items

    value_repr = _format_constant_value(node.value)
    for target in node.targets:
        if isinstance(target, ast.Name) and _is_exported_constant(target.id, exported, node.value):
            items.append(ApiConstant(name=target.id, type_annotation="", value_repr=value_repr))
    return items


def _format_constant_value(node: ast.AST) -> str:
    raw = " ".join(_safe_unparse(node).splitlines()).strip()
    if len(raw) > _MAX_CONSTANT_REPR_LEN:
        return raw[: _MAX_CONSTANT_REPR_LEN - 3].rstrip() + "..."
    return raw


def _extract_docstring_summary(docstring: str) -> str:
    if not docstring:
        return ""
    lines: list[str] = []
    for raw in docstring.strip().splitlines():
        stripped = raw.strip()
        if not stripped:
            if lines:
                break
            continue
        if stripped.startswith((":param ", ":type ", ":return:", ":rtype:", ":raises ", "Args:", "Returns:")):
            break
        lines.append(stripped)
    return " ".join(lines)


def _safe_unparse(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:
        return "..."
