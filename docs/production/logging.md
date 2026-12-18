# 日志配置

本文说明 `qq-botpy-sdk` 的默认零副作用日志行为、标准库 `logging` 启用方式、YAML 配置文件加载与 Loguru 接入方法。

## 默认零副作用行为

`botpy` 内部使用 Python 标准库 `logging`，根日志记录器名称为 `"botpy"`。导入 `botpy` 或 `botpy.logging` 时，SDK 仅向 `"botpy"` 记录器挂载 `logging.NullHandler`。

该默认行为具有以下特点：

- 导入阶段保持调用方既有全局日志配置，跳过全局 `logging.basicConfig()` 调用。
- 默认设置 `ext_handlers=False`，停用自动创建 `botpy.log` 文件的行为。
- 若应用自身已配置标准库根记录器，`botpy` 的日志会通过默认向上传播自动汇入应用的日志输出。

## 常用启用方式

若你的应用尚未配置日志，可以直接在启动入口使用标准库 `logging.basicConfig()` 或调用 `botpy.configure_logging()`。

最小控制台日志示例：

```python
import logging

import botpy

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
botpy.configure_logging(level=logging.INFO)
```

若希望同时按天轮转写入本机 `botpy.log` 文件，可以通过 `configure_logging()` 或 `Client` 参数启用 `ext_handlers=True`：

```python
import logging

import botpy

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    log_level=logging.INFO,
    ext_handlers=True,
)
```

说明：

- 使用分组配置时，可通过 `LoggingConfig(config=..., format=..., level=..., bot_log=..., ext_handlers=..., loguru_logger=...)` 传入 `Client(logging_config=...)`。
- `configure_logging()` 与 `Client` 日志参数的对应关系与作用如下表所示。

| `configure_logging()` 参数 | `Client` 对应参数 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `config` | `log_config` | `None` | 接受 `logging.config.dictConfig` 字典，或 `.json`、`.yaml`、`.yml`、`.ini` 文件路径 |
| `_format` | `log_format` | `None` | 传给 `logging.basicConfig(format=..., force=True)` 的格式字符串 |
| `level` | `log_level` | `None` | 设置 `"botpy"` 及已缓存子记录器的日志级别，省略时沿用标准库默认级别 |
| `bot_log` | `bot_log` | `True` | `True` 启用默认传播与配置，`None` 清理附加处理器，`False` 清理附加处理器并停用向上传播 |
| `ext_handlers` | `ext_handlers` | `False` | `True` 启用按天轮转的 `botpy.log`（保留 `7` 天、UTF-8 编码、路径按当前工作目录解析），也支持传入自定义处理器配置字典或字典列表 |
| `force` | 无 | `False` | 设为 `True` 时，即使已存在附加处理器仍继续追加 `ext_handlers` |

## 使用 YAML、JSON 或 INI 配置文件

加载 `.yaml` 或 `.yml` 格式的日志配置文件需要先安装 `yaml` 可选依赖组（extra）：

```bash
pip install "qq-botpy-sdk[yaml]"
```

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

说明：

- 同样可以直接通过 `Client(intents=intents, log_config="logging.yaml")` 加载配置文件。
- `.json` 文件按 UTF-8 读取并交给 `logging.config.dictConfig()` 解析。
- `.ini` 或其他扩展名文件交给 `logging.config.fileConfig(config, disable_existing_loggers=False)` 解析，保留已初始化的外部记录器配置。

## 接入 Loguru

`botpy` 提供 `LoguruHandler` 与 `configure_loguru()` 将标准库日志转发至 Loguru，且 Loguru 为可选依赖。

安装 Loguru：

```bash
pip install loguru
```

### 通过 `Client` 接入

在配置好 Loguru 的输出目标后，通过 `loguru_logger` 传入 `Client`：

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

说明：

- 传入 `loguru_logger` 后，`Client` 会自动停用默认的 `botpy.log` 文件处理器，防止同一条日志重复写入。
- Loguru 的输出目标、级别、轮转周期、保留时长与异步队列均由应用自行控制。

### 多客户端与全局接管

运行多个 `Client` 实例，或脱离 `Client` 独立使用协议层组件时，可在启动前统一调用 `botpy.configure_loguru()`：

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

若需要将全部标准库日志统一转发至 Loguru，可传入 `logger_name=None` 接管根日志记录器：

```python
botpy.configure_loguru(logger, logger_name=None)
```

说明：

- `configure_loguru()` 支持参数 `logger_name="botpy"`、`level=logging.DEBUG`、`remove_handlers=True` 与 `propagate=False`。
- `LoguruHandler` 会将标准库 `extra` 字段自动绑定至 Loguru 的 `extra` 上下文，并在 `stdlib_logger` 字段记录原始记录器名称。
- `exc_info` 异常堆栈与标准库自定义数字级别均会完整转发至 Loguru。
- 接管根日志记录器时，请核对 `uvicorn`、`gunicorn` 等外部框架是否安装了独立处理器，避免日志重复输出。

## 下一步

- [客户端配置](../getting-started/configuration.md)
- [异常处理与重试策略](error-handling.md)
- [扩展工具](../reference/extensions.md)
