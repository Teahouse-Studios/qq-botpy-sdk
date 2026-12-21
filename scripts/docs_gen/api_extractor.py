"""基于标准库 ``ast`` 与 ``tokenize`` 的静态公开 API 提取器。

该模块静态解析 Python 源码并生成结构化数据模型，独立于目标包导入与 Markdown 渲染。
提取过程同时解析 Sphinx 字段说明、类属性与枚举成员、私有混入类补全以及公开包重导出路径。
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

from .markdown import join_wrapped_lines, join_wrapped_text
from .models import ApiAttribute, ApiClass, ApiConstant, ApiMember, ApiModule, ApiParameter, ApiRaise, SiteConfig

_CONSTANT_NAME_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]+$")
_TYPE_ALIAS_NAME_PATTERN = re.compile(r"^[A-Z][A-Za-z0-9]+$")
_FORWARD_REF_PATTERN = re.compile(r"""^(['"])([A-Za-z_][A-Za-z0-9_.\[\], |]*)\1$""")
_SPHINX_PARAM_PATTERN = re.compile(r"^:param\s+(?P<spec>[^:]+):\s*(?P<text>.*)$")
_SPHINX_TYPE_PATTERN = re.compile(r"^:type\s+(?P<name>[^:]+):\s*(?P<text>.*)$")
_SPHINX_RETURN_PATTERN = re.compile(r"^:returns?:\s*(?P<text>.*)$")
_SPHINX_RTYPE_PATTERN = re.compile(r"^:rtype:\s*(?P<text>.*)$")
_SPHINX_RAISES_PATTERN = re.compile(r"^:raises?(?:\s+(?P<exc>[^:]+))?:\s*(?P<text>.*)$")
_TOOL_COMMENT_PREFIXES = ("noqa", "type:", "fmt:", "pragma:", "pylint:", "pyright:", "mypy:", "-*-", "coding:")
_MAX_CONSTANT_REPR_LEN = 80
_MAX_IMPORT_HOPS = 4
_SINGLE_LINE_SIG_LIMIT = 88


def extract_api_modules(
    repo_root: Path,
    site_config: SiteConfig,
    *,
    package_name: str = "botpy",
) -> list[ApiModule]:
    """扫描目标源码包并提取全部公开模块、类、函数与常量。

    :param repo_root: 仓库根目录。
    :param site_config: 声明式站点配置，用于确定公开 API 领域分组映射。
    :param package_name: 需要扫描的顶层 Python 包目录名。
    :return: 按模块路径排序的公开 API 模块列表。
    """
    resolved_root = Path(repo_root).expanduser().resolve()
    package_root = resolved_root / package_name
    if not package_root.is_dir():
        return []
    section_keys = frozenset(section.key for section in site_config.api_sections)
    ast_cache: dict[Path, ast.Module | None] = {}
    comment_cache: dict[Path, dict[int, tuple[str, bool]]] = {}
    reexports = _collect_package_reexports(package_root, package_name, ast_cache)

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
            _comment_cache=comment_cache,
            _reexports=reexports,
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
    _comment_cache: dict[Path, dict[int, tuple[str, bool]]] | None = None,
    _reexports: Mapping[tuple[str, str], tuple[str, ...]] | None = None,
) -> ApiModule | None:
    """从单个 Python 源文件静态提取公开模块数据模型。

    :param path: 目标 Python 源文件路径。
    :param repo_root: 仓库根目录。
    :param package_root: 顶层包根目录。
    :param package_name: 顶层包名。
    :param section_keys: 允许映射为独立领域分组的子包名集合。
    :return: 解析所得的模块模型，文件无法读取或语法无效时返回 ``None``。
    """
    cache = _ast_cache if _ast_cache is not None else {}
    comments_by_file = _comment_cache if _comment_cache is not None else {}
    resolved_path = path.resolve()
    tree = _load_ast(resolved_path, cache)
    if tree is None:
        return None
    comments = _load_comments(resolved_path, comments_by_file)

    resolved_pkg = package_root.resolve()
    module_name = _path_to_module_name(resolved_path, resolved_pkg, package_name)
    rel_parts = resolved_path.relative_to(resolved_pkg).parts
    section = rel_parts[0] if len(rel_parts) > 1 and rel_parts[0] in section_keys else "core"

    exported = _extract_dunder_all(tree)
    private_imports = _collect_private_imports(tree, resolved_path, resolved_pkg, cache)
    local_private_classes = {
        node.name: (node, resolved_path)
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name.startswith("_")
    }
    reexport_map = _reexports or {}

    def _import_paths_for(symbol: str) -> tuple[str, ...]:
        paths = list(reexport_map.get((module_name, symbol), ()))
        if module_name not in paths:
            paths.append(module_name)
        paths.sort(key=lambda item: (item.count("."), len(item), item))
        return tuple(paths)

    classes: list[ApiClass] = []
    functions: list[ApiMember] = []
    constants: list[ApiConstant] = []
    defined_names: set[str] = set()
    seen_constants: set[str] = set()
    symbol_imports: dict[str, tuple[str, ...]] = {}
    body = tree.body

    for index, node in enumerate(body):
        next_node = body[index + 1] if index + 1 < len(body) else None
        if isinstance(node, ast.ClassDef):
            if _is_exported_name(node.name, exported):
                import_paths = _import_paths_for(node.name)
                classes.append(
                    _extract_api_class(
                        node,
                        resolved_path,
                        private_imports,
                        local_private_classes,
                        comments_by_file,
                        import_paths=import_paths,
                    )
                )
                defined_names.add(node.name)
                symbol_imports[node.name] = import_paths
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _is_overload(node):
                continue
            if _is_exported_name(node.name, exported):
                functions.append(_extract_api_member(node, kind="function"))
                defined_names.add(node.name)
                symbol_imports[node.name] = _import_paths_for(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            doc = _statement_description(node, next_node, comments)
            for constant in _extract_api_constants(node, exported, description=doc):
                if constant.name not in seen_constants:
                    constants.append(constant)
                    seen_constants.add(constant.name)
                    defined_names.add(constant.name)
                    symbol_imports[constant.name] = _import_paths_for(constant.name)

    # 公开模块的 __all__ 若重新导出了私有子包中定义的类或函数，在此并入公开文档模型。
    if exported is not None:
        for symbol_name in sorted(exported):
            if symbol_name in defined_names or symbol_name.startswith("_"):
                continue
            target_info = private_imports.get(symbol_name)
            if target_info is None:
                continue
            target_node, target_path = target_info
            import_paths = _import_paths_for(symbol_name)
            if isinstance(target_node, ast.ClassDef):
                classes.append(
                    _extract_api_class(
                        target_node,
                        target_path,
                        private_imports,
                        local_private_classes,
                        comments_by_file,
                        name_override=symbol_name,
                        import_paths=import_paths,
                    )
                )
                defined_names.add(symbol_name)
                symbol_imports[symbol_name] = import_paths
            elif isinstance(target_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(_extract_api_member(target_node, name_override=symbol_name, kind="function"))
                defined_names.add(symbol_name)
                symbol_imports[symbol_name] = import_paths

    module_summary, _body, _p, _pt, _rd, _rt, _r = _parse_sphinx_docstring(ast.get_docstring(tree) or "")
    return ApiModule(
        module_name=module_name,
        relative_path=resolved_path.relative_to(repo_root.resolve()).as_posix(),
        section=section,
        summary=module_summary,
        classes=tuple(classes),
        functions=tuple(functions),
        constants=tuple(constants),
        symbol_imports=symbol_imports,
    )


def _path_to_module_name(path: Path, package_root: Path, package_name: str) -> str:
    rel_parts = path.resolve().relative_to(package_root.resolve()).parts
    if path.name == "__init__.py":
        module_parts = (package_name, *rel_parts[:-1])
    else:
        module_parts = (package_name, *rel_parts[:-1], path.stem)
    return ".".join(module_parts)


def _load_ast(path: Path, cache: dict[Path, ast.Module | None]) -> ast.Module | None:
    if path in cache:
        return cache[path]
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, UnicodeDecodeError, SyntaxError):
        tree = None
    cache[path] = tree
    return tree


def _load_comments(path: Path, cache: dict[Path, dict[int, tuple[str, bool]]]) -> dict[int, tuple[str, bool]]:
    if path in cache:
        return cache[path]
    result: dict[int, tuple[str, bool]] = {}
    try:
        text = path.read_text(encoding="utf-8")
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (OSError, UnicodeDecodeError, tokenize.TokenError, IndentationError):
        cache[path] = result
        return result

    code_lines: set[int] = set()
    for tok in tokens:
        if tok.type not in {
            tokenize.COMMENT,
            tokenize.NL,
            tokenize.NEWLINE,
            tokenize.INDENT,
            tokenize.DEDENT,
            tokenize.ENDMARKER,
            tokenize.ENCODING,
        }:
            code_lines.add(tok.start[0])

    for tok in tokens:
        if tok.type != tokenize.COMMENT:
            continue
        cleaned = tok.string.lstrip("#").strip()
        lower = cleaned.lower()
        if not cleaned or any(lower.startswith(prefix) for prefix in _TOOL_COMMENT_PREFIXES):
            continue
        lineno = tok.start[0]
        is_standalone = lineno not in code_lines
        result[lineno] = (cleaned, is_standalone)

    cache[path] = result
    return result


def _statement_description(
    node: ast.stmt,
    next_node: ast.stmt | None,
    comments: Mapping[int, tuple[str, bool]],
) -> str:
    lineno = getattr(node, "lineno", 0)
    inline = comments.get(lineno)
    if inline is not None and not inline[1]:
        return inline[0]
    if (
        isinstance(next_node, ast.Expr)
        and isinstance(next_node.value, ast.Constant)
        and isinstance(next_node.value.value, str)
    ):
        summary, *_ = _parse_sphinx_docstring(next_node.value.value)
        if summary:
            return summary
    leading: list[str] = []
    cursor = lineno - 1
    while cursor > 0:
        entry = comments.get(cursor)
        if entry is None or not entry[1]:
            break
        leading.append(entry[0])
        cursor -= 1
    if leading:
        leading.reverse()
        return join_wrapped_lines(leading)
    return ""


def _collect_package_reexports(
    package_root: Path,
    package_name: str,
    ast_cache: dict[Path, ast.Module | None],
) -> dict[tuple[str, str], tuple[str, ...]]:
    resolved_pkg = package_root.resolve()
    mapping: dict[tuple[str, str], set[str]] = {}
    for init_path in sorted(resolved_pkg.rglob("__init__.py")):
        rel_parts = init_path.relative_to(resolved_pkg).parts
        if any(part.startswith("_") and part != "__init__.py" for part in rel_parts):
            continue
        tree = _load_ast(init_path, ast_cache)
        if tree is None:
            continue
        pkg_module = _path_to_module_name(init_path, resolved_pkg, package_name)
        exported = _extract_dunder_all(tree)
        direct_targets = _extract_reexport_targets(tree, init_path, resolved_pkg)
        for public_name, (target_path, target_symbol) in direct_targets.items():
            if public_name.startswith("_"):
                continue
            if exported is not None and public_name not in exported:
                continue
            defining = _resolve_public_origin(
                target_path,
                target_symbol,
                resolved_pkg,
                package_name,
                ast_cache,
                visited=set(),
                depth=0,
            )
            if defining is None:
                continue
            origin_module, origin_symbol = defining
            if origin_symbol == public_name:
                mapping.setdefault((origin_module, origin_symbol), set()).add(pkg_module)
    return {
        key: tuple(sorted(values, key=lambda item: (item.count("."), len(item), item)))
        for key, values in mapping.items()
    }


def _extract_reexport_targets(
    tree: ast.Module,
    source_path: Path,
    package_root: Path,
) -> dict[str, tuple[Path, str]]:
    targets: dict[str, tuple[Path, str]] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level > 0:
            target_file = _resolve_relative_module(source_path, node.level, node.module, package_root)
            if target_file is None:
                continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                local_name = alias.asname or alias.name
                targets[local_name] = (target_file, alias.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            target_name, value = _simple_assignment(node)
            if target_name != "_LAZY_EXPORTS" or not isinstance(value, ast.Dict):
                continue
            for key_node, val_node in zip(value.keys, value.values):
                if not (isinstance(key_node, ast.Constant) and isinstance(key_node.value, str)):
                    continue
                if not (isinstance(val_node, ast.Tuple) and len(val_node.elts) == 2):
                    continue
                mod_node, sym_node = val_node.elts
                if not (
                    isinstance(mod_node, ast.Constant)
                    and isinstance(mod_node.value, str)
                    and isinstance(sym_node, ast.Constant)
                    and isinstance(sym_node.value, str)
                ):
                    continue
                rel_spec = mod_node.value
                level = len(rel_spec) - len(rel_spec.lstrip("."))
                mod_rest = rel_spec[level:] or None
                if level <= 0:
                    continue
                target_file = _resolve_relative_module(source_path, level, mod_rest, package_root)
                if target_file is not None:
                    targets[key_node.value] = (target_file, sym_node.value)
    return targets


def _resolve_public_origin(
    file_path: Path,
    symbol_name: str,
    package_root: Path,
    package_name: str,
    ast_cache: dict[Path, ast.Module | None],
    *,
    visited: set[tuple[Path, str]],
    depth: int,
) -> tuple[str, str] | None:
    key = (file_path, symbol_name)
    if depth > _MAX_IMPORT_HOPS or key in visited:
        return None
    visited.add(key)
    tree = _load_ast(file_path, ast_cache)
    if tree is None:
        return None
    is_public_file = not _is_private_subpackage_path(file_path, package_root)
    mod_name = _path_to_module_name(file_path, package_root, package_name)
    if is_public_file and _defines_or_reexports_private(tree, symbol_name, file_path, package_root):
        return (mod_name, symbol_name)
    nested_targets = _extract_reexport_targets(tree, file_path, package_root)
    next_hop = nested_targets.get(symbol_name)
    if next_hop is not None:
        return _resolve_public_origin(
            next_hop[0],
            next_hop[1],
            package_root,
            package_name,
            ast_cache,
            visited=visited,
            depth=depth + 1,
        )
    return (mod_name, symbol_name) if is_public_file else None


def _defines_or_reexports_private(
    tree: ast.Module,
    symbol_name: str,
    file_path: Path,
    package_root: Path,
) -> bool:
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == symbol_name:
            return True
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == symbol_name:
            return True
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == symbol_name:
                    return True
    exported = _extract_dunder_all(tree)
    if exported is not None and symbol_name in exported:
        for node in tree.body:
            if not isinstance(node, ast.ImportFrom) or node.level <= 0:
                continue
            target_file = _resolve_relative_module(file_path, node.level, node.module, package_root)
            if target_file is None or not _is_private_subpackage_path(target_file, package_root):
                continue
            for alias in node.names:
                if (alias.asname or alias.name) == symbol_name:
                    return True
    return False


def _simple_assignment(node: ast.stmt) -> tuple[str, ast.expr | None]:
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return node.target.id, node.value
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id, node.value
    return "", None


def _collect_private_imports(
    tree: ast.Module,
    source_path: Path,
    package_root: Path,
    cache: dict[Path, ast.Module | None],
) -> dict[str, tuple[ast.AST, Path]]:
    resolved_symbols: dict[str, tuple[ast.AST, Path]] = {}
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
) -> tuple[ast.AST, Path] | None:
    if depth > _MAX_IMPORT_HOPS:
        return None
    tree = _load_ast(file_path, cache)
    if tree is None:
        return None
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == symbol_name:
            return node, file_path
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
                    break
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "__all__":
                value = node.value
        if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
            found = True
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
    source_path: Path,
    private_imports: Mapping[str, tuple[ast.AST, Path]],
    local_private_classes: Mapping[str, tuple[ast.ClassDef, Path]],
    comment_cache: dict[Path, dict[int, tuple[str, bool]]],
    *,
    name_override: str = "",
    import_paths: tuple[str, ...] = (),
) -> ApiClass:
    public_bases: list[str] = []
    inherited_mixins: list[tuple[ast.ClassDef, Path]] = []
    for base in node.bases:
        base_name = _safe_unparse(base)
        if isinstance(base, ast.Name) and base.id in private_imports:
            target_node, target_path = private_imports[base.id]
            if isinstance(target_node, ast.ClassDef):
                inherited_mixins.append((target_node, target_path))
                continue
        if isinstance(base, ast.Name) and base.id in local_private_classes:
            inherited_mixins.append(local_private_classes[base.id])
            continue
        if not base_name.startswith("_"):
            public_bases.append(base_name)

    methods: list[ApiMember] = []
    seen_methods: set[str] = set()
    attributes: list[ApiAttribute] = []
    seen_attrs: set[str] = set()

    for owner, owner_path in ((node, source_path), *inherited_mixins):
        owner_comments = _load_comments(owner_path, comment_cache)
        body = owner.body
        for index, child in enumerate(body):
            next_child = body[index + 1] if index + 1 < len(body) else None
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if _is_overload(child):
                    continue
                if child.name.startswith("_") and child.name != "__init__":
                    continue
                if child.name in seen_methods:
                    continue
                member_kind = _classify_method_kind(child)
                methods.append(_extract_api_member(child, kind=member_kind))
                seen_methods.add(child.name)
            elif isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
                attr_name = child.target.id
                if attr_name.startswith("_") or attr_name in seen_attrs:
                    continue
                attributes.append(
                    ApiAttribute(
                        name=attr_name,
                        type_annotation=_clean_type_annotation(_safe_unparse(child.annotation)),
                        default=_format_constant_value(child.value) if child.value is not None else "",
                        description=_statement_description(child, next_child, owner_comments),
                    )
                )
                seen_attrs.add(attr_name)
            elif isinstance(child, ast.Assign):
                default_text = _format_constant_value(child.value)
                doc = _statement_description(child, next_child, owner_comments)
                for target in child.targets:
                    if not isinstance(target, ast.Name):
                        continue
                    attr_name = target.id
                    if attr_name.startswith("_") or attr_name in seen_attrs:
                        continue
                    attributes.append(
                        ApiAttribute(
                            name=attr_name,
                            type_annotation="",
                            default=default_text,
                            description=doc,
                        )
                    )
                    seen_attrs.add(attr_name)

    summary, body_text, _p, _pt, _rd, _rt, _r = _parse_sphinx_docstring(ast.get_docstring(node) or "")
    return ApiClass(
        name=name_override or node.name,
        bases=tuple(public_bases),
        summary=summary,
        methods=tuple(methods),
        description=body_text,
        attributes=tuple(attributes),
        import_paths=import_paths,
    )


def _decorator_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    names: list[str] = []
    for dec in node.decorator_list:
        if isinstance(dec, ast.Name):
            names.append(dec.id)
        elif isinstance(dec, ast.Attribute):
            names.append(dec.attr)
        elif isinstance(dec, ast.Call):
            if isinstance(dec.func, ast.Name):
                names.append(dec.func.id)
            elif isinstance(dec.func, ast.Attribute):
                names.append(dec.func.attr)
    return names


def _is_overload(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return "overload" in _decorator_names(node)


def _classify_method_kind(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    names = _decorator_names(node)
    if "property" in names or "Flag" in names:
        return "property"
    if "classmethod" in names:
        return "classmethod"
    if "staticmethod" in names:
        return "staticmethod"
    return "method"


def _extract_api_member(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    name_override: str = "",
    kind: str = "method",
) -> ApiMember:
    name = name_override or node.name
    summary, body_text, param_docs, param_types, return_desc, rtype, raises_pairs = _parse_sphinx_docstring(
        ast.get_docstring(node) or ""
    )
    signature = _format_member_signature(node, name=name, kind=kind)
    parameters = _extract_parameters(node.args, param_docs, param_types, kind=kind)
    return_type = _clean_type_annotation(_safe_unparse(node.returns)) if node.returns is not None else rtype
    raises = tuple(ApiRaise(exception=exc, description=desc) for exc, desc in raises_pairs)
    return ApiMember(
        name=name,
        signature=signature,
        summary=summary,
        description=body_text,
        parameters=parameters,
        return_type=return_type,
        return_description=return_desc,
        raises=raises,
        kind=kind,
    )


def _format_member_signature(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    name: str,
    kind: str,
) -> str:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    returns = f" -> {_safe_unparse(node.returns)}" if node.returns is not None else ""
    args_single = _safe_unparse(node.args)
    single_line = f"{prefix} {name}({args_single}){returns}"

    decorator_line = ""
    if kind in {"property", "classmethod", "staticmethod"}:
        if kind != "property" or "property" in _decorator_names(node):
            decorator_line = f"@{kind}\n"

    if len(single_line) <= _SINGLE_LINE_SIG_LIMIT and "\n" not in single_line:
        return f"{decorator_line}{single_line}"

    param_lines = _format_multiline_args(node.args)
    if not param_lines:
        return f"{decorator_line}{single_line}"
    formatted_body = "\n".join(f"    {line}," for line in param_lines)
    return f"{decorator_line}{prefix} {name}(\n{formatted_body}\n){returns}"


def _format_multiline_args(args: ast.arguments) -> list[str]:
    lines: list[str] = []
    positional = [*args.posonlyargs, *args.args]
    default_offset = len(positional) - len(args.defaults)
    for index, arg in enumerate(positional):
        default_node = args.defaults[index - default_offset] if index >= default_offset else None
        lines.append(_format_single_arg(arg.arg, arg.annotation, default_node))
        if args.posonlyargs and index == len(args.posonlyargs) - 1:
            lines.append("/")
    if args.vararg is not None:
        lines.append(_format_single_arg(f"*{args.vararg.arg}", args.vararg.annotation, None))
    elif args.kwonlyargs:
        lines.append("*")
    for arg, default_node in zip(args.kwonlyargs, args.kw_defaults):
        lines.append(_format_single_arg(arg.arg, arg.annotation, default_node))
    if args.kwarg is not None:
        lines.append(_format_single_arg(f"**{args.kwarg.arg}", args.kwarg.annotation, None))
    return lines


def _format_single_arg(name: str, annotation: ast.expr | None, default: ast.expr | None) -> str:
    text = name
    if annotation is not None:
        text += f": {_safe_unparse(annotation)}"
    if default is not None:
        sep = " = " if annotation is not None else "="
        text += f"{sep}{_safe_unparse(default)}"
    return text


def _extract_parameters(
    args: ast.arguments,
    param_docs: Mapping[str, str],
    param_types: Mapping[str, str],
    *,
    kind: str,
) -> tuple[ApiParameter, ...]:
    result: list[ApiParameter] = []
    positional = [*args.posonlyargs, *args.args]
    default_offset = len(positional) - len(args.defaults)
    for index, arg in enumerate(positional):
        if index == 0 and (
            (kind in {"method", "property"} and arg.arg == "self") or (kind == "classmethod" and arg.arg == "cls")
        ):
            continue
        default_node = args.defaults[index - default_offset] if index >= default_offset else None
        type_text = (
            _clean_type_annotation(_safe_unparse(arg.annotation))
            if arg.annotation is not None
            else param_types.get(arg.arg, "")
        )
        default_text = _format_constant_value(default_node) if default_node is not None else ""
        result.append(
            ApiParameter(
                name=arg.arg,
                type_annotation=type_text,
                default=default_text,
                description=param_docs.get(arg.arg, ""),
            )
        )
    if args.vararg is not None:
        raw_name = args.vararg.arg
        display = f"*{raw_name}"
        type_text = (
            _clean_type_annotation(_safe_unparse(args.vararg.annotation))
            if args.vararg.annotation is not None
            else param_types.get(raw_name, "")
        )
        result.append(
            ApiParameter(
                name=display,
                type_annotation=type_text,
                default="",
                description=param_docs.get(raw_name) or param_docs.get(display) or "",
            )
        )
    for arg, default_node in zip(args.kwonlyargs, args.kw_defaults):
        type_text = (
            _clean_type_annotation(_safe_unparse(arg.annotation))
            if arg.annotation is not None
            else param_types.get(arg.arg, "")
        )
        default_text = _format_constant_value(default_node) if default_node is not None else ""
        result.append(
            ApiParameter(
                name=arg.arg,
                type_annotation=type_text,
                default=default_text,
                description=param_docs.get(arg.arg, ""),
            )
        )
    if args.kwarg is not None:
        raw_name = args.kwarg.arg
        display = f"**{raw_name}"
        type_text = (
            _clean_type_annotation(_safe_unparse(args.kwarg.annotation))
            if args.kwarg.annotation is not None
            else param_types.get(raw_name, "")
        )
        result.append(
            ApiParameter(
                name=display,
                type_annotation=type_text,
                default="",
                description=param_docs.get(raw_name) or param_docs.get(display) or "",
            )
        )
    return tuple(result)


def _extract_api_constants(
    node: ast.Assign | ast.AnnAssign,
    exported: frozenset[str] | None,
    *,
    description: str = "",
) -> list[ApiConstant]:
    items: list[ApiConstant] = []
    if isinstance(node, ast.AnnAssign):
        if isinstance(node.target, ast.Name) and _is_exported_constant(node.target.id, exported, node.value):
            annotation = _safe_unparse(node.annotation)
            value_repr = _format_constant_value(node.value) if node.value is not None else ""
            items.append(
                ApiConstant(
                    name=node.target.id,
                    type_annotation=annotation,
                    value_repr=value_repr,
                    description=description,
                )
            )
        return items

    value_repr = _format_constant_value(node.value)
    for target in node.targets:
        if isinstance(target, ast.Name) and _is_exported_constant(target.id, exported, node.value):
            items.append(
                ApiConstant(
                    name=target.id,
                    type_annotation="",
                    value_repr=value_repr,
                    description=description,
                )
            )
    return items


def _format_constant_value(node: ast.AST) -> str:
    raw = " ".join(_safe_unparse(node).splitlines()).strip()
    if len(raw) > _MAX_CONSTANT_REPR_LEN:
        return raw[: _MAX_CONSTANT_REPR_LEN - 3].rstrip() + "..."
    return raw


def _parse_sphinx_docstring(
    docstring: str,
) -> tuple[str, str, dict[str, str], dict[str, str], str, str, list[tuple[str, str]]]:
    if not docstring:
        return "", "", {}, {}, "", "", []

    body_lines: list[str] = []
    param_docs: dict[str, str] = {}
    param_types: dict[str, str] = {}
    return_desc = ""
    return_type = ""
    raises: list[tuple[str, str]] = []

    in_fields = False
    current_kind = ""
    current_key = ""

    for raw in docstring.strip().splitlines():
        stripped = raw.strip()
        if not stripped:
            if not in_fields:
                body_lines.append("")
            else:
                current_kind = ""
                current_key = ""
            continue

        param_match = _SPHINX_PARAM_PATTERN.match(stripped)
        if param_match:
            in_fields = True
            spec_parts = param_match.group("spec").strip().split()
            param_name = spec_parts[-1].lstrip("*")
            if len(spec_parts) > 1:
                param_types.setdefault(param_name, " ".join(spec_parts[:-1]))
            param_docs[param_name] = param_match.group("text").strip()
            current_kind = "param"
            current_key = param_name
            continue

        type_match = _SPHINX_TYPE_PATTERN.match(stripped)
        if type_match:
            in_fields = True
            param_name = type_match.group("name").strip().lstrip("*")
            param_types[param_name] = type_match.group("text").strip()
            current_kind = "type"
            current_key = param_name
            continue

        return_match = _SPHINX_RETURN_PATTERN.match(stripped)
        if return_match:
            in_fields = True
            text = return_match.group("text").strip()
            return_desc = join_wrapped_text(return_desc, text)
            current_kind = "return"
            current_key = ""
            continue

        rtype_match = _SPHINX_RTYPE_PATTERN.match(stripped)
        if rtype_match:
            in_fields = True
            return_type = rtype_match.group("text").strip()
            current_kind = "rtype"
            current_key = ""
            continue

        raises_match = _SPHINX_RAISES_PATTERN.match(stripped)
        if raises_match:
            in_fields = True
            exc_name = (raises_match.group("exc") or "").strip() or "Exception"
            raises.append((exc_name, raises_match.group("text").strip()))
            current_kind = "raises"
            current_key = exc_name
            continue

        if not in_fields:
            body_lines.append(stripped)
            continue

        if current_kind == "param" and current_key:
            param_docs[current_key] = join_wrapped_text(param_docs[current_key], stripped)
        elif current_kind == "type" and current_key:
            param_types[current_key] = join_wrapped_text(param_types[current_key], stripped)
        elif current_kind == "return":
            return_desc = join_wrapped_text(return_desc, stripped)
        elif current_kind == "rtype":
            return_type = join_wrapped_text(return_type, stripped)
        elif current_kind == "raises" and raises:
            prev_exc, prev_desc = raises[-1]
            raises[-1] = (prev_exc, join_wrapped_text(prev_desc, stripped))

    body_text = "\n".join(body_lines).strip()
    summary = _first_paragraph(body_lines)
    return summary, body_text, param_docs, param_types, return_desc, return_type, raises


def _first_paragraph(lines: Sequence[str]) -> str:
    collected: list[str] = []
    for line in lines:
        if not line:
            if collected:
                break
            continue
        collected.append(line)
    return join_wrapped_lines(collected)


def _clean_type_annotation(text: str) -> str:
    match = _FORWARD_REF_PATTERN.match(text.strip())
    return match.group(2) if match else text


def _safe_unparse(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:
        return "..."
