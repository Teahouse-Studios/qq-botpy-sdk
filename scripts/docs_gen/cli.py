"""文档生成器命令行接口。"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from .builder import (
    DEFAULT_DEV_HOST,
    DEFAULT_DEV_PORT,
    DEFAULT_PREVIEW_HOST,
    DEFAULT_PREVIEW_PORT,
    build_site,
    dev_site,
    preview_site,
)
from .config import DEFAULT_BASE, DEFAULT_THEME_RELATIVE, DEFAULT_WORK_RELATIVE, normalize_base
from .models import DocsGenerationError
from .pipeline import generate_site


def build_parser(*, default_repo: Path | None = None) -> argparse.ArgumentParser:
    """构造支持 ``generate``、``build``、``dev`` 与 ``preview`` 子命令的参数解析器。

    :param default_repo: 默认仓库根目录，省略时按当前包位置向上推导。
    :return: 配置完成的命令行参数解析器。
    """
    resolved_repo = default_repo or Path(__file__).resolve().parent.parent.parent
    default_base = os.environ.get("DOCS_BASE") or os.environ.get("QQ_BOTPY_DOCS_BASE") or DEFAULT_BASE
    default_theme = os.environ.get("QQ_BOTPY_DOCS_THEME")

    parser = argparse.ArgumentParser(description="构建与预览 qq-botpy-sdk 的 VitePress 文档站点。")
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("generate", "仅生成 VitePress 站点源码、配置与 API 参考"),
        ("build", "生成站点源码并执行 VitePress 静态构建"),
        ("dev", "生成站点源码并启动 VitePress 热更新开发服务器"),
        ("preview", "构建并启动静态文档站点的本机预览服务"),
    ):
        sub = subparsers.add_parser(name, help=help_text)
        sub.add_argument("--repo-root", type=Path, default=resolved_repo, help="仓库根目录路径")
        sub.add_argument(
            "--theme-dir",
            type=Path,
            default=Path(default_theme) if default_theme else None,
            help="akari-bot-docs-template 主题根目录",
        )
        sub.add_argument("--work-dir", type=Path, default=None, help="构建工作目录，默认 docs/_build")
        sub.add_argument("--src-dir", type=Path, default=None, help="生成的站点源码目录")
        if name in ("generate", "build"):
            sub.add_argument("--base", type=str, default=default_base, help="站点基础路径，例如 /qq-botpy-sdk/")
        else:
            sub.add_argument("--base", type=str, default="/", help="站点基础路径，默认为 /")
        if name in ("build", "preview"):
            sub.add_argument("--out-dir", type=Path, default=None, help="静态产物输出目录")
        if name in ("build", "dev", "preview"):
            sub.add_argument("--offline", action="store_true", help="跳过在线 npm 安装，使用本机依赖")
            sub.add_argument("--node-modules-dir", type=Path, default=None, help="复用的既有 node_modules 目录")
        if name == "dev":
            sub.add_argument(
                "--host",
                type=str,
                default=DEFAULT_DEV_HOST,
                help=f"开发服务器监听主机地址，默认为 {DEFAULT_DEV_HOST}",
            )
            sub.add_argument(
                "--port",
                type=int,
                default=DEFAULT_DEV_PORT,
                help=f"开发服务器监听端口，默认为 {DEFAULT_DEV_PORT}",
            )
        if name == "preview":
            sub.add_argument(
                "--host",
                type=str,
                default=DEFAULT_PREVIEW_HOST,
                help=f"预览地址显示的主机名，默认为 {DEFAULT_PREVIEW_HOST}",
            )
            sub.add_argument(
                "--port",
                type=int,
                default=DEFAULT_PREVIEW_PORT,
                help=f"预览服务监听端口，默认为 {DEFAULT_PREVIEW_PORT}",
            )
            sub.add_argument("--skip-build", action="store_true", help="跳过构建步骤，直接预览既有静态产物")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """命令行入口函数。

    :param argv: 可选命令行参数列表，默认读取 ``sys.argv[1:]``。
    :return: 进程退出码，0 表示成功，非零值表示失败。
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    repo_root = args.repo_root.expanduser().resolve()
    theme_dir = (args.theme_dir or (repo_root / DEFAULT_THEME_RELATIVE)).expanduser().resolve()
    work_dir = (args.work_dir or (repo_root / DEFAULT_WORK_RELATIVE)).expanduser().resolve()
    src_dir = (args.src_dir or (work_dir / "src")).expanduser().resolve()

    try:
        if args.command == "generate":
            summary = generate_site(repo_root, theme_dir, src_dir, base=args.base)
            print(
                f"文档源码已生成至 {summary.src_dir}（共 {summary.page_count} 个页面，"
                f"{summary.api_module_count} 个公开模块，base={summary.base}）。"
            )
            return 0
        if args.command == "build":
            summary, out_dir = build_site(
                repo_root,
                theme_dir,
                work_dir,
                src_dir=src_dir,
                out_dir=args.out_dir,
                base=args.base,
                offline=args.offline,
                node_modules_dir=args.node_modules_dir,
            )
            print(
                f"文档站点已构建至 {out_dir}（共 {summary.page_count} 个页面，"
                f"{summary.api_module_count} 个公开模块，base={summary.base}）。"
            )
            return 0
        if args.command == "dev":
            url = _format_local_url(args.host, args.port, args.base)
            print(f"本机开发预览地址：{url}", flush=True)
            _summary, exit_code = dev_site(
                repo_root,
                theme_dir,
                work_dir,
                src_dir=src_dir,
                base=args.base,
                host=args.host,
                port=args.port,
                offline=args.offline,
                node_modules_dir=args.node_modules_dir,
            )
            return exit_code
        url = _format_local_url(args.host, args.port, args.base)
        print(f"本机静态预览地址：{url}", flush=True)
        _summary, _out_dir, exit_code = preview_site(
            repo_root,
            theme_dir,
            work_dir,
            src_dir=src_dir,
            out_dir=args.out_dir,
            base=args.base,
            host=args.host,
            port=args.port,
            offline=args.offline,
            node_modules_dir=args.node_modules_dir,
            skip_build=args.skip_build,
        )
        return exit_code
    except DocsGenerationError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


def _format_local_url(host: str, port: int, base: str) -> str:
    display_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    return f"http://{display_host}:{port}{normalize_base(base)}"
