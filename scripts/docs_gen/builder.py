"""Node 工具链管理与 VitePress 静态构建执行模块。

负责检查 Node 版本、安装或复用 ``node_modules``，以及通过子进程运行 VitePress 构建。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from .models import DocsGenerationError, GenerationSummary, SiteConfig, ThemeSpec
from .pipeline import generate_site
from .vitepress import load_theme_spec

TOOLCHAIN_STAMP_NAME = ".docs-toolchain.json"
VITEPRESS_BIN_RELATIVE = Path("node_modules") / "vitepress" / "bin" / "vitepress.js"
_NODE_MAJOR_PATTERN = re.compile(r"(\d+)")

CommandRunner = Callable[[Sequence[str], Path | None], subprocess.CompletedProcess[str]]


def check_node_version(min_major: int, *, runner: CommandRunner | None = None) -> int:
    """检查当前环境中的 Node.js 主版本是否满足主题下限。

    :param min_major: 主题要求的最小 Node 主版本号。
    :param runner: 可选子进程执行器，便于离线测试注入。
    :return: 检测到的 Node.js 主版本号。
    :raises DocsGenerationError: 未找到 ``node`` 或主版本低于下限。
    """
    node_bin = shutil.which("node") or ("node" if runner is not None else "")
    if not node_bin:
        raise DocsGenerationError("未找到 node 可执行文件，请先安装 Node.js")
    execute = runner or _run_captured
    proc = execute([node_bin, "--version"], None)
    match = _NODE_MAJOR_PATTERN.search(proc.stdout or "")
    if proc.returncode != 0 or not match:
        raise DocsGenerationError(f"无法识别 Node.js 版本：{proc.stdout or proc.stderr}")
    major = int(match.group(1))
    if major < min_major:
        raise DocsGenerationError(f"当前 Node.js 版本为 v{major}，主题要求主版本不低于 {min_major}")
    return major


def ensure_toolchain(
    work_dir: Path,
    theme: ThemeSpec,
    *,
    offline: bool = False,
    node_modules_dir: Path | None = None,
    runner: CommandRunner | None = None,
) -> Path:
    """准备工作目录中的 Node 与 VitePress 构建依赖。

    :param work_dir: 文档构建工作目录。
    :param theme: 解析后的主题规格。
    :param offline: 设为 ``True`` 时跳过在线 ``npm`` 安装，要求本机已存在依赖。
    :param node_modules_dir: 可选的既有 ``node_modules`` 目录路径，用于离线复用依赖。
    :param runner: 可选子进程执行器，便于测试注入。
    :return: VitePress 可执行入口脚本路径。
    :raises DocsGenerationError: Node 版本不满足要求或依赖安装失败。
    """
    resolved_work = Path(work_dir).expanduser().resolve()
    resolved_work.mkdir(parents=True, exist_ok=True)
    check_node_version(theme.node_major, runner=runner)

    lock_src = theme.root / "package-lock.json"
    pkg_src = theme.root / "package.json"
    use_ci = pkg_src.is_file() and lock_src.is_file()
    if use_ci:
        shutil.copy2(pkg_src, resolved_work / "package.json")
        shutil.copy2(lock_src, resolved_work / "package-lock.json")
        digest = _sha256_files((resolved_work / "package.json", resolved_work / "package-lock.json"))
    else:
        payload = {
            "name": "qq-botpy-sdk-docs-site",
            "private": True,
            "type": "module",
            "dependencies": dict(theme.dependencies),
        }
        pkg_path = resolved_work / "package.json"
        pkg_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        digest = _sha256_files((pkg_path,))

    if node_modules_dir is not None:
        return _link_existing_node_modules(resolved_work, Path(node_modules_dir))

    vp_bin = resolved_work / VITEPRESS_BIN_RELATIVE
    stamp_path = resolved_work / TOOLCHAIN_STAMP_NAME
    if vp_bin.is_file() and _read_stamp(stamp_path) == digest:
        return vp_bin
    if offline:
        if vp_bin.is_file():
            return vp_bin
        theme_modules = theme.root / "node_modules"
        if (theme_modules / "vitepress" / "bin" / "vitepress.js").is_file():
            return _link_existing_node_modules(resolved_work, theme_modules)
        raise DocsGenerationError(f"离线模式下缺少 VitePress 依赖：{vp_bin}")

    npm_cmd = _npm_command("ci" if use_ci else "install", "--no-audit", "--no-fund")
    execute = runner or _run_inherited
    proc = execute(npm_cmd, resolved_work)
    if proc.returncode != 0 or not vp_bin.is_file():
        raise DocsGenerationError(f"安装 VitePress 依赖失败，退出码 {proc.returncode}")
    stamp_path.write_text(json.dumps({"digest": digest}, indent=2) + "\n", encoding="utf-8")
    return vp_bin


def run_vitepress_build(
    vp_bin: Path,
    src_dir: Path,
    out_dir: Path,
    work_dir: Path,
    *,
    runner: CommandRunner | None = None,
) -> None:
    """调用 VitePress 执行静态站点编译并核对首页产物。

    :param vp_bin: VitePress 入口脚本路径。
    :param src_dir: 站点源码目录。
    :param out_dir: 静态 HTML 输出目录。
    :param work_dir: 构建工作目录。
    :param runner: 可选子进程执行器。
    :raises DocsGenerationError: 构建返回非零退出码或缺少首页产物。
    """
    node_bin = shutil.which("node") or "node"
    cmd = [node_bin, str(vp_bin), "build", str(src_dir), "--outDir", str(out_dir)]
    execute = runner or _run_inherited
    proc = execute(cmd, work_dir)
    if proc.returncode != 0:
        raise DocsGenerationError(f"VitePress 站点构建失败，退出码 {proc.returncode}")
    if not (out_dir / "index.html").is_file():
        raise DocsGenerationError(f"构建完成后缺少首页产物：{out_dir / 'index.html'}")


def build_site(
    repo_root: Path,
    theme_root: Path,
    work_dir: Path,
    *,
    src_dir: Path | None = None,
    out_dir: Path | None = None,
    base: str | None = None,
    site_config: SiteConfig | None = None,
    offline: bool = False,
    node_modules_dir: Path | None = None,
    runner: CommandRunner | None = None,
) -> tuple[GenerationSummary, Path]:
    """执行文档源码生成、工具链准备与 VitePress 静态站点构建。

    :param repo_root: 仓库根目录。
    :param theme_root: 主题子模块根目录。
    :param work_dir: 构建工作目录。
    :param src_dir: 站点源码输出目录，默认位于 ``<work_dir>/src``。
    :param out_dir: 静态产物输出目录，默认位于 ``<work_dir>/site``。
    :param base: 站点基础路径。
    :param site_config: 可选声明式站点配置。
    :param offline: 设为 ``True`` 时跳过在线安装依赖。
    :param node_modules_dir: 可选的既有 ``node_modules`` 目录路径。
    :param runner: 可选子进程执行器。
    :return: 由生成摘要与静态站点输出目录组成的二元组。
    :raises DocsGenerationError: 生成失败、依赖准备失败或 VitePress 构建失败。
    """
    resolved_work = Path(work_dir).expanduser().resolve()
    resolved_src = Path(src_dir).expanduser().resolve() if src_dir else resolved_work / "src"
    resolved_out = Path(out_dir).expanduser().resolve() if out_dir else resolved_work / "site"
    theme = load_theme_spec(theme_root)
    summary = generate_site(repo_root, theme_root, resolved_src, base=base, site_config=site_config)
    vp_bin = ensure_toolchain(
        resolved_work,
        theme,
        offline=offline,
        node_modules_dir=node_modules_dir,
        runner=runner,
    )
    run_vitepress_build(vp_bin, resolved_src, resolved_out, resolved_work, runner=runner)
    return summary, resolved_out


def _link_existing_node_modules(work_dir: Path, node_modules_dir: Path) -> Path:
    source_modules = node_modules_dir.expanduser().resolve()
    if not (source_modules / "vitepress" / "bin" / "vitepress.js").is_file():
        raise DocsGenerationError(f"指定的 node_modules 中缺少 VitePress：{source_modules}")
    target_modules = work_dir / "node_modules"
    if target_modules.is_symlink():
        if target_modules.resolve() != source_modules:
            target_modules.unlink()
            target_modules.symlink_to(source_modules, target_is_directory=True)
    elif target_modules.exists():
        _remove_tree(target_modules)
        target_modules.symlink_to(source_modules, target_is_directory=True)
    else:
        target_modules.symlink_to(source_modules, target_is_directory=True)
    return work_dir / VITEPRESS_BIN_RELATIVE


def _npm_command(*args: str) -> list[str]:
    if os.name == "nt":
        return ["cmd", "/c", "npm", *args]
    return ["npm", *args]


def _run_captured(argv: Sequence[str], cwd: Path | None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv),
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        check=False,
    )


def _run_inherited(argv: Sequence[str], cwd: Path | None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv),
        cwd=str(cwd) if cwd is not None else None,
        text=True,
        check=False,
    )


def _sha256_files(paths: Sequence[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _read_stamp(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(data.get("digest") or "") if isinstance(data, Mapping) else ""


def _remove_tree(path: Path) -> None:
    for root, _dirs, _files in os.walk(path):
        os.chmod(root, stat.S_IRWXU)
    shutil.rmtree(path)
