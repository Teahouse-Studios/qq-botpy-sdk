# 本机开发、测试与文档构建

本文说明 `qq-botpy-sdk` 的源码克隆、离线单元测试、静态校验以及静态文档站点的本机构建命令。

## 克隆仓库与同步依赖

克隆源码并同步开发依赖时，请携带 `--recurse-submodules` 参数，以同步初始化位于 `vendor/akari-bot-docs-template` 的文档主题子模块（submodule）：

```bash
git clone --recurse-submodules https://github.com/Teahouse-Studios/qq-botpy-sdk.git
cd qq-botpy-sdk
uv sync
```

若此前克隆时未附加 `--recurse-submodules`，可以在仓库根目录补充初始化子模块：

```bash
git submodule update --init --recursive
```

说明：

- Python 版本要求由根目录 `pyproject.toml` 中的 `requires-python` 字段声明。
- `uv sync` 会根据 `uv.lock` 安装运行时依赖及开发分组中的全部可选依赖（包括 `APScheduler`、`cryptography`、`PyYAML` 与 `pre-commit`）。

## 运行离线单元测试

在仓库根目录执行以下命令，运行无需平台登录信息的全量离线单元测试：

```bash
uv run python -m unittest discover -s tests -p "test_[!a]*.py"
```

单独运行指定测试模块：

```bash
uv run python tests/test_gateway.py
python3 tests/test_docs_generator.py -v
```

说明：

- 文件匹配模式 `test_[!a]*.py` 会自动排除 `tests/test_api.py`。
- `tests/test_api.py` 依赖真实机器人登录信息并会调用线上修改接口，仅在准备好隔离的测试机器人与测试资源后单独运行。
- 运行示例脚本前，请将 `examples/config.example.yaml` 复制为 `examples/config.yaml` 并填入登录信息，切勿将真实密钥、令牌或 `config.yaml` 提交至版本库。

## 静态检查与打包验证

提交代码或准备发包前，可依次运行语法编译、代码格式与锁文件校验：

```bash
uv run python -m compileall -q botpy examples scripts tests
uv run pre-commit run --all-files
uv lock --check
uv build
```

说明：

- `compileall` 检查全部源码、示例、脚本与测试文件是否存在语法错误。
- `pre-commit` 执行 Black 格式化（行宽上限 `120` 个字符）与 Flake8 规则校验。
- `uv build` 会在 `dist/` 目录生成源码包与 wheel 包。

## 本机构建文档站点

本机构建静态文档站点依赖以下 `2` 项前置条件：

- 已初始化 `vendor/akari-bot-docs-template` 主题子模块（通过 `--recurse-submodules` 或 `git submodule update --init --recursive`）。
- 本机已安装满足主题清单 `vendor/akari-bot-docs-template/docs-theme.json` 中 `node` 字段要求的 Node.js 环境。

完整构建静态站点（生成 Markdown 源码、API 参考、校验站内链接并执行 VitePress 静态构建）：

```bash
python3 scripts/docs_generator.py build --base /qq-botpy-sdk/
```

复用本机已安装的 `node_modules` 执行离线构建（跳过在线 npm 安装）：

```bash
python3 scripts/docs_generator.py build --offline --base /qq-botpy-sdk/
```

仅生成站点源码、配置与 API 参考（跳过 VitePress 编译）：

```bash
python3 scripts/docs_generator.py generate --base /qq-botpy-sdk/
```

`scripts/docs_generator.py` 常用命令行选项如下：

| 选项 | 适用子命令 | 说明 |
| --- | --- | --- |
| `--base` | `generate`、`build` | 站点基础路径（例如 `/qq-botpy-sdk/`），默认读取环境变量 `DOCS_BASE` 或 `QQ_BOTPY_DOCS_BASE` |
| `--theme-dir` | `generate`、`build` | 覆盖主题根目录，默认读取 `QQ_BOTPY_DOCS_THEME` 或 `vendor/akari-bot-docs-template` |
| `--work-dir` | `generate`、`build` | 构建工作目录，默认为 `docs/_build` |
| `--src-dir` | `generate`、`build` | 生成的站点源码目录，默认为 `<work-dir>/src` |
| `--out-dir` | `build` | 静态站点输出目录，默认为 `docs/_build/site` |
| `--offline` | `build` | 跳过在线 npm 安装，使用本机依赖执行构建 |
| `--node-modules-dir` | `build` | 指定复用的既有 `node_modules` 目录 |

说明：

- 构建完成后，静态入口文件位于 `docs/_build/site/index.html`。
- 构建脚本在生成阶段会自动检查相对链接与页面锚点，存在断链时返回非零退出码并输出定位信息。

## 相关

- [安装指南](../getting-started/installation.md)
- [迁移指南](../../MIGRATION.md)
- [文档索引](../README.md)
