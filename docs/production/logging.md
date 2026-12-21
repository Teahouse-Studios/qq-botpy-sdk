# 日志配置

本文说明如何配置 `qq-botpy-sdk` 的控制台输出、轮转文件日志与 Loguru 转发。

## 基础配置

`botpy` 内部使用 Python 标准库 `logging`，根日志记录器名称为 `"botpy"`。导入 `botpy` 或 `botpy.logging` 时仅挂载 `logging.NullHandler`，保持应用既有的全局日志配置不变。 <DocHint label="默认静默" kind="detail" text="默认设置 `ext_handlers=False`，跳过全局 `logging.basicConfig()` 与 `botpy.log` 文件创建。\n应用自身已配置标准库根记录器时，`botpy` 日志会默认向上传播并汇入应用日志。" />

应用尚未配置日志时，可直接在启动入口启用控制台输出：

```python
import logging

import botpy

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
botpy.configure_logging(level=logging.INFO)
```

需要按天轮转写入本机 `botpy.log` 时，可通过 `Client` 或 `configure_logging()` 启用 `ext_handlers=True`。 <DocHint label="轮转细则" kind="detail" text="默认保留 7 天、UTF-8 编码、路径按当前工作目录解析。\n也支持传入自定义处理器配置字典或字典列表。" /> <DocHint label="分组配置" kind="tip" text="使用分组配置时，可通过 `LoggingConfig(config=..., format=..., level=..., bot_log=..., ext_handlers=..., loguru_logger=...)` 传入 `Client(logging_config=...)`。" />

示例：

```python
import logging

import botpy

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    log_level=logging.INFO,
    ext_handlers=True,
)
```

`configure_logging()` 与 `Client` 的日志参数对应关系如下：

| `configure_logging()` 参数 | `Client` 对应参数 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `config` | `log_config` | `None` | 接受 `logging.config.dictConfig` 字典，或 `.json`、`.yaml`、`.yml`、`.ini` 文件路径 |
| `_format` | `log_format` | `None` | 传递给 `logging.basicConfig(format=..., force=True)` 的格式字符串 |
| `level` | `log_level` | `None` | 设置 `"botpy"` 及已缓存子记录器的日志级别，省略时沿用标准库默认级别 |
| `bot_log` | `bot_log` | `True` | 设为 `True` 时启用默认传播与配置，设为 `None` 时清理附加处理器，设为 `False` 时清理附加处理器并停用向上传播 |
| `ext_handlers` | `ext_handlers` | `False` | 设为 `True` 时启用按天轮转的 `botpy.log`，也支持传入自定义处理器配置字典或字典列表 |
| `force` | 无 | `False` | 设为 `True` 时，即使已存在附加处理器仍继续追加 `ext_handlers` |

## 配置文件

支持加载 `.json`、`.yaml`、`.yml` 与 `.ini` 日志配置文件，加载 YAML 文件前需要先运行 `pip install "qq-botpy-sdk[yaml]"` 安装 `yaml` 可选依赖组（extra）。 <DocHint label="解析规则" kind="detail" text="`.json` 文件按 UTF-8 读取并交由 `logging.config.dictConfig()` 解析。\n`.ini` 或其他扩展名文件交由 `logging.config.fileConfig(config, disable_existing_loggers=False)` 解析，保留已初始化的外部记录器配置。" /> <DocHint label="快捷加载" kind="tip" text="除 `configure_logging(config=...)` 外，也可以直接通过 `Client(intents=intents, log_config='logging.yaml')` 加载配置文件。" />

创建标准 `dictConfig` 结构的 `logging.yaml`：

```yaml
version: 1
disable_existing_loggers: false
formatters:
  standard:
    format: "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
handlers:
  console:
    class: logging.StreamHandler
    level: INFO
    formatter: standard
loggers:
  botpy:
    level: INFO
    handlers: [console]
    propagate: false
```

在启动前加载配置文件：

```python
import botpy

botpy.configure_logging(config="logging.yaml")
```

## 接入 Loguru

安装可选依赖 `loguru`（`pip install loguru`）后，可通过 `LoguruHandler` 与 `configure_loguru()` 将标准库日志转发至 Loguru。

### 客户端接入

配置好 Loguru 的输出目标后，通过 `loguru_logger` 传入 `Client`。传入后会自动停用默认的 `botpy.log` 文件处理器，防止重复写入，输出目标、轮转与异步队列均由 Loguru 控制。

示例：

```python
import sys

import botpy
from loguru import logger

logger.remove()
logger.configure(extra={"stdlib_logger": "app"})
logger.add(
    sys.stderr,
    level="INFO",
    enqueue=True,
    format=(
        "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
        "<level>{level: <8}</level> | "
        "<cyan>{extra[stdlib_logger]}</cyan> | <level>{message}</level>"
    ),
)

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    loguru_logger=logger,
)
```

### 全局接入

运行多个 `Client` 实例，或脱离 `Client` 独立使用协议层组件时，可在启动前调用 `botpy.configure_loguru()`。 <DocHint label="常用参数" kind="detail" text="默认参数为 `logger_name='botpy'`、`level=logging.DEBUG`、`remove_handlers=True` 与 `propagate=False`。\n传入 `logger_name=None` 可转发全部标准库日志，此时请核对 `uvicorn`、`gunicorn` 等外部框架是否安装了独立处理器，避免日志重复输出。" /> <DocHint label="字段转发" kind="detail" text="`LoguruHandler` 会将标准库 `extra` 字段、`exc_info` 异常堆栈与自定义数字级别完整转发至 Loguru，并在 `stdlib_logger` 字段记录原始记录器名称。" />

示例：

```python
import logging

import botpy
from botpy.protocol import ApiClient
from loguru import logger

# 仅接管 botpy 日志记录器，默认移除已有处理器并设置 propagate=False。
botpy.configure_loguru(logger)

client_a = botpy.Client(intents_a, ext_handlers=False)
client_b = botpy.Client(intents_b, ext_handlers=False)

# 底层协议对象传入标准库子记录器即可汇入 Loguru。
protocol_logger = logging.getLogger("botpy.protocol.custom")
api_client = ApiClient(token_manager, logger=protocol_logger)
```

## 下一步

- [客户端配置](../getting-started/configuration.md)
- [错误处理](error-handling.md)
- [扩展工具](../reference/extensions.md)
