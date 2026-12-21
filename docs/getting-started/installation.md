# 安装

本文说明如何安装 `qq-botpy-sdk` 并按需附加可选依赖组（extra）。

## 安装稳定版本

当前版本为 {{sdk.version_tag}}，运行环境需要 Python {{sdk.python_min}} 及以上版本。PyPI 包名为 `qq-botpy-sdk`，Python 导入包名为 `botpy`。 <DocHint label="核心依赖" kind="detail" text="最小安装仅包含 `httpx` 与 `httpx-ws`，Python 版本要求为 {{sdk.requires_python}}，无需提前安装其他扩展。\n从上游 `qq-botpy` 迁移前请先卸载旧包，核对清单参见[迁移指南](../../MIGRATION.md)。" /> <DocHint label="前置条件" kind="tip" text="启动机器人前需要在 QQ 机器人开放平台获取 AppID 与 AppSecret。\n使用 WebSocket 模式时，运行环境需要能够访问开放平台服务地址。" />

使用 `pip` 安装稳定版本：

```bash
pip install --upgrade qq-botpy-sdk
```

在 `uv` 项目中添加依赖：

```bash
uv add qq-botpy-sdk
```

安装完成后可运行以下命令验证导入：

```bash
python3 -c "import botpy; print(botpy.Client)"
```

## 可选依赖组

以下扩展功能通过可选依赖组按需安装：

| 可选依赖组 | 包含依赖 | 适用场景 |
| --- | --- | --- |
| `qq-botpy-sdk[webhook]` | `cryptography` | Webhook Ed25519 签名校验，参见 [Webhook 部署](../production/webhook.md) |
| `qq-botpy-sdk[yaml]` | `PyYAML` | 读取 YAML 配置或日志配置文件，参见[日志配置](../production/logging.md) |
| `qq-botpy-sdk[scheduler]` | `APScheduler` | 定时任务扩展工具，参见[扩展工具](../reference/extensions.md) |
| `qq-botpy-sdk[all]` | 上述全部可选依赖 | 一次性安装全部扩展功能 |

以安装 Webhook 签名依赖为例：

```bash
pip install "qq-botpy-sdk[webhook]"
```

## 安装开发版本

需要使用仓库最新提交时，可直接从 GitHub 安装。示例：

```bash
pip install "git+https://github.com/Teahouse-Studios/qq-botpy-sdk.git"
```

## 下一步

- [快速开始](quickstart.md)：编写并启动第一个自动回复消息的机器人。
- [客户端配置](configuration.md)：配置 `Client` 的常用构造选项。
- [本机开发](../reference/local-testing.md)：克隆仓库源码并运行离线单元测试。
