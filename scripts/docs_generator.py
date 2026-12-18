#!/usr/bin/env python3
"""``qq-botpy-sdk`` 文档站点生成器命令行入口脚本。"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from docs_gen.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
