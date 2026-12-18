# 扩展工具（`botpy.ext`）

本文整理了 `botpy.ext` 提供的定时任务、YAML 配置读取、颜色转换、子频道跳转解析以及已弃用命令装饰器等辅助模块。

## 模块总览

| 模块 | 主要接口 | 额外依赖 | 状态 |
| --- | --- | --- | --- |
| `botpy.ext.cog_apscheduler` | `create_scheduler()` | `qq-botpy-sdk[scheduler]` | 可用 |
| `botpy.ext.cog_yaml` | `read()` | `qq-botpy-sdk[yaml]` | 可用 |
| `botpy.ext.convert_color` | `start()` | 无 | 可用 |
| `botpy.ext.channel_jump` | `get_channel_jump()`、`get_channel_jump_strict()`、`escape_channel_jump()` | 无 | 可用 |
| `botpy.ext.command_util` | `Commands` | 无 | 已弃用 |

## 定时任务（`cog_apscheduler`）

使用定时任务扩展前需要先安装 `scheduler` 可选依赖组（extra）：

```bash
pip install "qq-botpy-sdk[scheduler]"
```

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

说明：

- `create_scheduler()` 返回未启动的 `AsyncIOScheduler` 实例。模块导入不会自动启动调度器，请在异步事件循环运行后手动调用 `scheduler.start()`。
- 可以通过关键字参数原样传递 `AsyncIOScheduler` 支持的额外选项（例如 `job_defaults` 或 `executors`）。
- 未安装 `APScheduler` 时调用该函数会抛出 `ImportError`。
- 直接访问旧属性 `botpy.ext.cog_apscheduler.scheduler` 会按需创建默认调度器并发出 `DeprecationWarning`，新代码请统一调用 `create_scheduler()`。

## 读取 YAML 配置（`cog_yaml`）

使用前需要先安装 `yaml` 可选依赖组（extra）：

```bash
pip install "qq-botpy-sdk[yaml]"
```

接口签名：

```python
def read(yaml_path) -> Dict[str, Any]: ...
```

使用示例：

```python
from botpy.ext.cog_yaml import read

config = read("config.yaml")
appid = config["appid"]
secret = config["secret"]
```

说明：

- `read()` 以 UTF-8 编码打开文件并调用 `yaml.safe_load()` 返回解析所得字典。
- 未安装 `PyYAML` 时调用该函数会抛出 `ImportError`。

## 颜色转换（`convert_color`）

`botpy.ext.convert_color.start()` 用于将 RGB 三元组或十六进制颜色字符串转换为频道身份组接口所需的整数颜色值。

接口签名：

```python
def start(color: Union[tuple, str]) -> int: ...
```

使用示例：

```python
from botpy.ext.convert_color import start

color_from_rgb = start((255, 128, 0))
color_from_hex = start("#ff8000")
```

说明：

- RGB 输入必须为包含 `3` 个整数的元组，每个通道数值的取值范围为 `0` 到 `255`。
- 十六进制输入支持带 `#` 或无 `#` 的 `6` 位十六进制字符串（例如 `"#ffffff"` 或 `"ffffff"`）。
- 计算规则为 `r + 256 * g + 65536 * b`。传入格式或取值无效时抛出 `TypeError`。

## 子频道跳转解析与转义（`channel_jump`）

`botpy.ext.channel_jump` 用于识别和转义频道消息文本中的子频道跳转标记（`#子频道名称 `）。

模块提供 `3` 个函数：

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

使用示例：

```python
from botpy.ext.channel_jump import escape_channel_jump, get_channel_jump, get_channel_jump_strict

# 仅按正则粗略提取，返回不包含 # 前缀的子频道名称列表
names = get_channel_jump(message=message)

# 结合频道子频道列表准确匹配，返回 {子频道名称: 子频道 ID}
mapping = await get_channel_jump_strict(client.api, message=message)

# 将 #子频道名称 替换为 <#子频道ID> 
escaped = await escape_channel_jump(client.api, message=message)
```

说明：

- `text` 为 `None` 时自动使用 `message.content`，`guild_id` 为 `None` 时自动使用 `message.guild_id`。
- 识别依赖 `#子频道名称 ` 末尾的空格，发送或预处理文本时必须保留该空格。
- 该工具基于纯文本匹配，无法区分真实子频道跳转与普通同名文本，存在同名子频道时也无法准确区分目标子频道。

## 已弃用的命令装饰器（`command_util.Commands`）

`botpy.ext.command_util.Commands(*args)` 是面向旧版消息回调的子串匹配装饰器，实例化时会发出 `DeprecationWarning`。

```python
from botpy.ext.command_util import Commands

@Commands("ping", "hello")
async def handle_command(api, message, params=None):
    ...
```

说明：

- 该装饰器通过 `command in message.content` 执行子串匹配，并将 `command` 之后的文本写入 `kwargs["params"]`。
- 新项目请改用 `botpy.middleware` 中的 `SlashCommandRouter` 与 `slash_command()`，参见[命令路由](../middleware/commands.md)。

## 相关

- [命令路由](../middleware/commands.md)
- [频道接口](../features/guild.md)
- [迁移指南](../../MIGRATION.md)
