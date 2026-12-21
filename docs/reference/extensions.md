# 扩展工具

本文整理了 `botpy.ext` 提供的定时任务、YAML 读取、颜色转换与子频道跳转等辅助扩展模块。

## 模块总览

| 模块 | 主要接口 | 额外依赖 | 状态 |
| --- | --- | --- | --- |
| `botpy.ext.cog_apscheduler` | `create_scheduler()` | `qq-botpy-sdk[scheduler]` | 可用 |
| `botpy.ext.cog_yaml` | `read()` | `qq-botpy-sdk[yaml]` | 可用 |
| `botpy.ext.convert_color` | `start()` | 无 | 可用 |
| `botpy.ext.channel_jump` | `get_channel_jump()`、`get_channel_jump_strict()`、`escape_channel_jump()` | 无 | 可用 |
| `botpy.ext.command_util` | `Commands` | 无 | 已弃用 <DocHint label="替代方案" kind="limit" text="实例化时发出 `DeprecationWarning`，新项目请使用[命令路由](../middleware/commands.md)中的 `SlashCommandRouter` 与 `slash_command()`。" /> |

## 定时任务

`botpy.ext.cog_apscheduler` 提供基于 `APScheduler` 的异步调度器工厂函数。使用前请先运行 `pip install "qq-botpy-sdk[scheduler]"` 安装 `scheduler` 可选依赖组（extra）。 <DocHint label="可选依赖" kind="detail" text="未安装 `APScheduler` 时调用该函数会抛出 `ImportError`。" /> <DocHint label="旧属性" kind="limit" text="直接访问旧属性 `botpy.ext.cog_apscheduler.scheduler` 会按需创建默认调度器并发出 `DeprecationWarning`。\n新代码请统一调用 `create_scheduler()`。" />

接口签名：

```python
def create_scheduler(*, timezone: Optional[str] = "Asia/Shanghai", **kwargs: Any) -> AsyncIOScheduler: ...
```

最小示例：

```python
import botpy
from botpy.ext.cog_apscheduler import create_scheduler


class MyClient(botpy.Client):
    async def on_ready(self):
        scheduler = create_scheduler(timezone="Asia/Shanghai")
        scheduler.add_job(self.send_daily_notice, "cron", hour=9, minute=0)
        scheduler.start()

    async def send_daily_notice(self):
        print("执行每日提醒任务")
```

该函数返回未启动的 `AsyncIOScheduler` 实例，请在异步事件循环运行后调用 `scheduler.start()` 启动调度器。 <DocHint label="扩展参数" kind="detail" text="可通过关键字参数原样传递 `AsyncIOScheduler` 支持的额外选项（例如 `job_defaults` 或 `executors`）。" />

## 读取 YAML 配置

`botpy.ext.cog_yaml.read()` 以 UTF-8 编码读取文件，并调用 `yaml.safe_load()` 返回解析所得字典。使用前请先运行 `pip install "qq-botpy-sdk[yaml]"` 安装 `yaml` 可选依赖组。 <DocHint label="可选依赖" kind="detail" text="未安装 `PyYAML` 时调用该函数会抛出 `ImportError`。" />

接口签名：

```python
def read(yaml_path) -> Dict[str, Any]: ...
```

示例：

```python
from botpy.ext.cog_yaml import read

config = read("config.yaml")
appid = config["appid"]
secret = config["secret"]
```

## 颜色转换

`botpy.ext.convert_color.start()` 将 RGB 三元组或 6 位十六进制颜色字符串转换为频道身份组接口所需的整数颜色值。 <DocHint label="转换规则" kind="rule" text="RGB 输入必须为包含 3 个整数的元组，每个通道数值的取值范围为 0 到 255。十六进制支持带 `#` 或无 `#` 的 6 位字符串。\n计算规则为 `r + 256 * g + 65536 * b`，格式或取值无效时抛出 `TypeError`。" />

接口签名：

```python
def start(color: Union[tuple, str]) -> int: ...
```

示例：

```python
from botpy.ext.convert_color import start

color_from_rgb = start((255, 128, 0))
color_from_hex = start("#ff8000")
```

## 子频道跳转

`botpy.ext.channel_jump` 用于提取或转义频道消息文本中的子频道跳转标记（`#子频道名称 `）。 <DocHint label="参数回退" kind="detail" text="`text` 为 `None` 时自动使用 `message.content`，`guild_id` 为 `None` 时自动使用 `message.guild_id`。" /> <DocHint label="匹配限制" kind="limit" text="解析依赖 `#子频道名称 ` 末尾的空格，发送或预处理文本时必须保留该空格。\n基于纯文本按名称匹配，会将同名的常规文本一并识别，且无法区分频道内的同名子频道。" />

接口签名：

```python
def get_channel_jump(text: str = None, message: Message = None) -> List[str]: ...
async def get_channel_jump_strict(
    api: BotAPI,
    message: Message = None,
    text: str = None,
    guild_id: str = None,
) -> Dict[str, str]: ...
async def escape_channel_jump(
    api: BotAPI,
    message: Message = None,
    text: str = None,
    guild_id: str = None,
) -> str: ...
```

示例：

```python
from botpy.ext.channel_jump import escape_channel_jump, get_channel_jump, get_channel_jump_strict

# 仅按正则粗略提取，返回不包含 # 前缀的子频道名称列表。
names = get_channel_jump(message=message)

# 结合频道子频道列表准确匹配，返回 {子频道名称: 子频道 ID}。
mapping = await get_channel_jump_strict(client.api, message=message)

# 将 #子频道名称 替换为 <#子频道ID> 格式。
escaped = await escape_channel_jump(client.api, message=message)
```

## 命令装饰器

`botpy.ext.command_util.Commands(*args)` 是面向旧版消息回调的子串匹配装饰器，已标记为弃用并在实例化时发出 `DeprecationWarning`。新项目请使用 `botpy.middleware` 中的 `SlashCommandRouter` 与 `slash_command()`，参见[命令路由](../middleware/commands.md)。 <DocHint label="旧版行为" kind="detail" text="该装饰器通过 `command in message.content` 执行子串匹配，并将 `command` 之后的文本写入 `kwargs['params']`。" />

## 相关

- [命令路由](../middleware/commands.md)
- [频道接口](../features/guild.md)
- [迁移指南](../../MIGRATION.md)
