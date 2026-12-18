# 斜杠命令路由

本文说明如何使用 `SlashCommandRouter` 注册前缀命令、解析命令参数，并按场景与权限控制命令执行。

## 最小注册与挂载

通过 `slash_command()` 创建 `SlashCommandRouter` 实例，使用 `register()` 注册 `SlashCommand`，再将 `router.middleware` 挂载到客户端管线即可启用命令路由。

以下示例注册一个 `/ping` 命令并挂载到 `Client`：

```python
import botpy
from botpy.middleware import SlashCommand, slash_command

router = slash_command()
router.register(
    SlashCommand(
        name="ping",
        description="检查机器人状态",
        handler=lambda ctx: "pong",
    )
)

client = botpy.Client(intents=botpy.Intents(public_messages=True))
client.use(router.middleware)
```

说明：

- `slash_command(**options)` 是创建 `SlashCommandRouter` 的快捷工厂函数，默认前缀为 `("/",)`。
- 匹配命令前会自动移除消息中的 `<@!...>` 提及标签，命令名称匹配不区分大小写。
- 匹配成功后，路由器会将 `ParsedCommand` 写入 `context.command` 与 `context.state["command"]`，发送处理器返回值，随后调用 `context.stop(f"command:matched:{name}")` 结束管线。
- 处理器支持同步或异步函数。返回 `str` 或 `{"kind": "text", "content": "..."}` 时默认通过 `client.send_text()` 回复，返回 `None` 时跳过自动回复。
- 未匹配前缀或未注册该命令名称的消息会自动传递给 `await next_call()`，交由后续中间件与 `on_message_context()` 处理。

## 参数、别名与帮助输出

`SlashCommand` 支持为同一命令配置多个别名，并通过 `context.command` 读取解析后的命令名称与参数。

以下示例演示别名、自定义前缀、参数解析与内置 `/help` 输出：

```python
from botpy.middleware import MiddlewareContext, SlashCommand, slash_command


async def handle_echo(context: MiddlewareContext) -> str:
    assert context.command is not None
    if not context.command.args:
        return "用法：/echo <文本>"
    return f"参数个数：{len(context.command.args)}，原文：{context.command.raw}"


router = slash_command(prefixes=("/", "!"), auto_help=True)
router.register(
    SlashCommand(
        name=("echo", "e"),
        description="原样返回输入文本",
        usage="/echo <文本>",
        handler=handle_echo,
    )
)
```

说明：

- `ParsedCommand` 包含 `name`（小写命令名称）、`args`（按空白切分的参数元组 `tuple[str, ...]`）与 `raw`（命令名称之后的原始参数文本）3 个只读字段。
- `SlashCommand.name` 支持单个字符串或别名元组，同一路由器内注册重复名称会抛出 `ValueError`。
- `auto_help=True`（默认）会在未注册 `"help"` 命令时自动注册 `/help`，列出全部 `hidden=False` 的命令及其 `usage` 和 `description`。
- 运行期间可通过 `router.unregister(name)` 移除单个命令名称，或通过 `router.list()` 获取去重后的 `SlashCommand` 元组。
- `catch_errors=True`（默认）会捕获处理器异常、记录错误日志并向用户回复错误提示。设为 `False` 时以 `command:error:<name>` 停止管线并继续向上抛出异常。
- 若需要自定义结果发送方式（例如统一发送 Markdown），可传入同步或异步回调 `on_result(context, result)` 替代默认的 `send_text()` 逻辑。

## 访问控制与适用场景

路由器支持全局级的发送者白名单与群聊提及要求，单条命令支持独立限定生效场景和权限校验函数。

以下示例演示群聊专用管理命令的配置方式：

```python
from botpy.middleware import MiddlewareContext, SlashCommand, slash_command

ADMIN_IDS = {"admin-openid-1"}


def is_admin(context: MiddlewareContext):
    if context.message.author_id in ADMIN_IDS:
        return True
    return "仅管理员可执行该命令。"


router = slash_command(
    allow_from=("*",),
    require_mention_in_group=True,
    commands=(
        SlashCommand(
            name="status",
            description="查看当前群运行状态",
            scope="group",
            authorized=is_admin,
            handler=lambda ctx: f"群 {ctx.reply_target.target_id} 运行正常",
        ),
    ),
)
```

说明：

- `allow_from` 为空集合（默认）或包含 `"*"` 时放行全部发送者。配置具体 `author_id` 后，未在列表中的发送者会跳过命令路由并继续执行后续中间件。
- `require_mention_in_group=True`（默认）要求群聊消息提及机器人后才匹配命令，会依次检查 `context.mention.was_mentioned`、`event_type == "GROUP_AT_MESSAGE_CREATE"` 以及 `metadata["mentions"]` 中的 `is_you` 字段。
- `SlashCommand.scope` 支持 `"all"`（默认）、`"c2c"`（同时匹配 `c2c` 与 `dm`）、`"group"`、`"channel"` 与 `"dm"` 5 种取值。场景不匹配时回复范围提示并以 `command:scope-denied:<name>` 停止管线。
- `SlashCommand.authorized` 接受同步或异步回调。返回 `True` 表示放行，返回字符串时将该字符串作为拒绝提示回复，返回其他非 `True` 值时回复 `"无权限执行此命令"`，均以 `command:unauthorized:<name>` 停止管线。

## 下一步

- [中间件管线](pipeline.md)：了解管线执行顺序与自定义中间件写法。
- [内置中间件](builtin.md)：搭配 `mention_gate`、`access_policy` 与 `rate_limiter` 保护命令入口。
- [扩展工具](../reference/extensions.md)：查看旧版 `botpy.ext.command_util.Commands` 装饰器的弃用说明。
