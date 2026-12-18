# 安装

本文说明安装 `qq-botpy-sdk` 所需的运行环境、最小安装命令以及按需启用的可选依赖组。

## 环境要求

使用 `qq-botpy-sdk` 开发机器人需要满足以下条件：

- Python 3.10 及以上版本。
- 已在 QQ 机器人开放平台创建应用并获取 AppID 与 AppSecret。
- 使用 WebSocket 模式时，运行环境需要能够访问 QQ 机器人开放平台服务地址。

## 最小安装

PyPI 包名为 `qq-botpy-sdk`，Python 导入包名为 `botpy`。核心安装仅包含 `httpx` 与 `httpx-ws`。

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

## 安装仓库开发版本

若需要使用仓库最新提交，可以直接从 GitHub 安装：

```bash
pip install "git+https://github.com/Teahouse-Studios/qq-botpy-sdk.git"
```

## 可选依赖组（extra）

Webhook 签名验证、YAML 配置文件读取与定时任务功能通过可选依赖组按需安装：

| 可选依赖组 | 包含依赖 | 适用场景 |
| --- | --- | --- |
| `qq-botpy-sdk[webhook]` | `cryptography` | Webhook Ed25519 签名验证，参见 [Webhook 部署](../production/webhook.md) |
| `qq-botpy-sdk[yaml]` | `PyYAML` | 读取 YAML 配置或日志配置文件，参见[日志配置](../production/logging.md) |
| `qq-botpy-sdk[scheduler]` | `APScheduler` | 定时任务扩展工具，参见[扩展工具](../reference/extensions.md) |
| `qq-botpy-sdk[all]` | 上述全部可选依赖 | 一次性安装全部扩展能力 |

按需安装单个可选依赖组示例：

```bash
pip install "qq-botpy-sdk[webhook]"
```

## 下一步

- [快速开始](quickstart.md)：编写并启动第一个自动回复消息的机器人。
- [客户端配置](configuration.md)：了解 `Client` 的常用配置参数与网络代理设置。
- [本机开发与测试](../reference/local-testing.md)：克隆仓库源码并运行离线单元测试。
