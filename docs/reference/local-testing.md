# 本机开发

本文说明 `qq-botpy-sdk` 的本机环境搭建、离线单元测试、静态检查以及文档站点预览与构建方式。

## 环境准备

克隆仓库时需要同步初始化位于 `vendor/akari-bot-docs-template` 的文档主题子模块（submodule），并运行 `uv sync` 同步依赖。 <DocHint label="子模块" kind="tip" text="若此前克隆未指定 `--recurse-submodules`，可在仓库根目录运行 `git submodule update --init --recursive` 补充初始化。" /> <DocHint label="版本依赖" kind="detail" text="Python 版本要求由根目录 `pyproject.toml` 中的 `requires-python` 字段声明。\n`uv sync` 会根据 `uv.lock` 安装运行时依赖及开发分组中的全部可选依赖（包括 `APScheduler`、`cryptography`、`PyYAML` 与 `pre-commit`）。" />

示例：

```bash
git clone --recurse-submodules https://github.com/Teahouse-Studios/qq-botpy-sdk.git
cd qq-botpy-sdk
uv sync
```

## 单元测试

在仓库根目录执行无需平台应用密钥的全量离线单元测试，或按路径运行指定测试模块。 <DocHint label="排除规则" kind="detail" text="文件匹配模式 `test_[!a]*.py` 会自动排除 `tests/test_api.py`。\n`tests/test_api.py` 依赖真实机器人应用密钥并会调用线上修改接口，仅在准备好隔离测试机器人与测试资源后单独运行。" />

常用命令：

```bash
# 运行全量离线单元测试
uv run python -m unittest discover -s tests -p "test_[!a]*.py"

# 单独运行指定测试模块
uv run python tests/test_gateway.py
python3 tests/test_docs_generator.py -v
```

<NoticeBox type="warning">

运行示例脚本前，请将 `examples/config.example.yaml` 复制为 `examples/config.yaml` 并填入 AppID 与 AppSecret。切勿将真实密钥、令牌或 `config.yaml` 提交至版本库。

</NoticeBox>

## 静态检查

提交代码或准备发布版本前，依次运行语法编译、代码格式、锁文件检查与打包验证。 <DocHint label="检查说明" kind="detail" text="`compileall` 检查整个仓库的源码、示例、脚本与测试语法。\n`pre-commit` 执行 Black 格式化（行宽上限 120 个字符）与 Flake8 规则校验，`uv build` 会在 `dist/` 目录生成源码包（sdist）与 wheel 包。" />

示例：

```bash
uv run python -m compileall -q botpy examples scripts tests
uv run pre-commit run --all-files
uv lock --check
uv build
```

## 文档站点

本机预览或构建文档站点前，需要已初始化 `vendor/akari-bot-docs-template` 主题子模块，并安装满足 `vendor/akari-bot-docs-template/docs-theme.json` 中 `node` 字段要求的 Node.js 环境。

`scripts/docs_generator.py` 提供 4 个子命令：

| 子命令 | 用途 | 默认行为 |
| --- | --- | --- |
| `dev` | 启动 VitePress 热更新开发服务器 | 监听 `http://127.0.0.1:5173/`，基础路径 `/` |
| `preview` | 构建静态站点并启动本机预览服务 | 监听 `http://127.0.0.1:4173/`，基础路径 `/` <DocHint label="预览机制" kind="detail" text="运行期间会将站点源码目录下的 `.vitepress/dist` 临时链接至静态输出目录。\n按 `Ctrl+C` 可停止 `dev` 或 `preview` 服务并正常退出。" /> |
| `build` | 完整构建静态站点 | 输出入口位于 `docs/_build/site/index.html` <DocHint label="断链拦截" kind="rule" text="生成阶段自动检查相对链接与页面锚点，存在断链时返回非零退出码并输出定位信息。" /> |
| `generate` | 仅生成站点源码、配置与 API 参考 | 跳过 VitePress 编译，仍执行链接与锚点校验 |

常用命令：

```bash
# 热更新开发与离线热更新
python3 scripts/docs_generator.py dev
python3 scripts/docs_generator.py dev --offline --host 127.0.0.1 --port 5173

# 静态预览与跳过构建直接预览
python3 scripts/docs_generator.py preview
python3 scripts/docs_generator.py preview --skip-build --base /qq-botpy-sdk/

# 完整构建、离线构建与仅生成源码
python3 scripts/docs_generator.py build --base /qq-botpy-sdk/
python3 scripts/docs_generator.py build --offline --base /qq-botpy-sdk/
python3 scripts/docs_generator.py generate --base /qq-botpy-sdk/
```

常用命令行选项如下：

| 选项 | 适用子命令 | 说明 |
| --- | --- | --- |
| `--base` | `generate`、`build`、`dev`、`preview` | 站点基础路径，`generate` 与 `build` 默认 `/qq-botpy-sdk/`，`dev` 与 `preview` 默认 `/` <DocHint label="环境变量" kind="detail" text="执行 `generate` 或 `build` 时，依次读取 `DOCS_BASE`、`QQ_BOTPY_DOCS_BASE` 后回退至 `/qq-botpy-sdk/`。\n执行 `preview --skip-build` 时，`--base` 取值应与构建阶段保持一致。" /> |
| `--offline` | `build`、`dev`、`preview` | 跳过在线 npm 安装，使用本机依赖执行构建或启动服务 <DocHint label="离线复用" kind="tip" text="可配合 `--node-modules-dir` 指定复用的既有 `node_modules` 目录。" /> |
| `--host`、`--port` | `dev`、`preview` | 主机地址（默认 `127.0.0.1`）与监听端口（`dev` 默认 `5173`，`preview` 默认 `4173`） <DocHint label="参数差异" kind="detail" text="在 `dev` 中同时将监听主机与端口传递至 VitePress。\n在 `preview` 中 `--host` 仅用于命令行输出的本机访问主机名。" /> |
| `--skip-build` | `preview` | 跳过构建步骤，直接预览既有静态产物 |
| `--theme-dir`、`--work-dir`、`--src-dir`、`--out-dir` | `generate`、`build`、`dev`、`preview` | 覆盖主题、工作区、生成源码或静态输出目录 <DocHint label="默认路径" kind="detail" text="未指定 `--theme-dir` 时，依次读取 `QQ_BOTPY_DOCS_THEME` 或使用 `vendor/akari-bot-docs-template`。\n`--work-dir` 默认 `docs/_build`，`--src-dir` 默认为工作目录下的 `src` 子目录，`--out-dir`（仅 `build`、`preview`）默认 `docs/_build/site`。" /> |

## 相关

- [安装指南](../getting-started/installation.md)
- [迁移指南](../../MIGRATION.md)
- [示例目录](../../examples/README.md)
