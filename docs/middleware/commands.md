# 斜杠命令路由

本文说明如何使用 `SlashCommandRouter` 注册前缀命令，并在中间件管线中完成命令分发与访问控制。

## 快速上手

通过 `slash_command()` 创建路由器并注册 `SlashCommand`，再将 `router.middleware` 挂载到 `Client` 即可启用命令路由。

以下示例注册 `/ping` 与带别名 `e` 的 `/echo` 命令，并同时支持 `/` 与 `!` 前缀：

```python
import botpy
from botpy.middleware import MiddlewareContext, SlashCommand, slash_command


async def handle_echo(context: MiddlewareContext) -> str:
    assert context.command is not None
    if not context.command.args:
        return "用法：/echo <文本>"
    return f"参数个数：{len(context.command.args)}，原文：{context.command.raw}"


router = slash_command(prefixes=("/", "!"))
router.register(
    SlashCommand(name="ping", description="检查机器人状态", handler=lambda ctx: "pong")
)
router.register(
    SlashCommand(
        name=("echo", "e"),
        description="原样返回输入文本",
        usage="/echo <文本>",
        handler=handle_echo,
    )
)

client = botpy.Client(intents=botpy.Intents(public_messages=True))
client.use(router.middleware)
```

说明：

- **前缀匹配**：`slash_command(**options)` 默认前缀为 `("/",)`，匹配前自动移除消息中的 `<@!...>` 提及标签，命令名称不区分大小写。 <DocHint label="未匹配" kind="rule" text="消息未匹配前缀或命令名称未注册时，路由器会调用 `await next_call()` 交由后续中间件处理。" />
- **返回值回复**：处理器支持同步或异步函数，返回 `str` 或 `{"kind": "text", "content": "..."}` 时默认通过 `client.send_text()` 回复，返回 `None` 时跳过自动回复。 <DocHint label="状态写入" kind="detail" text="匹配成功后将 `ParsedCommand` 写入 `context.command` 与 `context.state['command']`。\n回复完成后以 `'command:matched:'` 加命令名称停止管线。" />
- **参数读取**：`context.command` 为 `ParsedCommand`，包含 3 个只读字段，分别为小写命令名称 `name`、按空白切分的参数元组 `args`（`tuple[str, ...]`）与原始参数文本 `raw`。
- **别名管理**：`SlashCommand.name` 支持单个字符串或别名元组，同一路由器内注册重复名称会抛出 `ValueError`。 <DocHint label="动态管理" kind="detail" text="运行期间可调用 `router.unregister(name)` 移除单个命令名称，调用 `router.list()` 获取去重后的 `SlashCommand` 元组。" />

## 访问控制

路由器支持全局发送者允许列表与群聊提及检查，单条命令还可限定生效场景或配置自定义权限校验。

以下示例配置 1 条仅限管理员在群聊中执行的 `/status` 命令：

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

访问控制配置项如下：

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `allow_from` | 空集合 | 路由器级发送者允许列表 <DocHint label="放行规则" kind="rule" text="为空集合或包含 `'*'` 时放行全部发送者。\n配置具体 `author_id` 后，其余发送者的消息会跳过命令路由，交由后续中间件处理。" /> |
| `require_mention_in_group` | `True` | 群聊中要求提及机器人后才匹配命令 <DocHint label="判定顺序" kind="detail" text="依次检查 `context.mention.was_mentioned`、`event_type == 'GROUP_AT_MESSAGE_CREATE'`，以及 `metadata['mentions']` 中的 `is_you` 字段。" /> |
| `SlashCommand.scope` | `"all"` | 限定命令生效场景，可选 `"all"`、`"c2c"`、`"group"`、`"channel"`、`"dm"` <DocHint label="范围规则" kind="rule" text="`'c2c'` 同时匹配 `c2c` 与 `dm`。\n场景不匹配时回复范围提示，并以 `'command:scope-denied:'` 加命令名称停止管线。" /> |
| `SlashCommand.authorized` | `None` | 单条命令的同步或异步权限校验回调 <DocHint label="返回值" kind="rule" text="返回 `True` 时放行，返回字符串时回复该文本，返回其他值时回复“无权限执行此命令”。\n校验未通过时以 `'command:unauthorized:'` 加命令名称停止管线。" /> |

## 内置选项

路由器还提供 3 项常用运行配置：

- **自动帮助（`auto_help=True`）**：未手动注册 `"help"` 时自动提供 `/help`，列出全部 `hidden=False` 命令的 `usage` 与 `description`。 <DocHint label="隐藏命令" kind="tip" text="需要隐藏内部命令时，请在 `SlashCommand` 中设置 `hidden=True`。" />
- **自定义回复（`on_result=None`）**：传入同步或异步回调 `on_result(context, result)`，替换默认的 `send_text()` 逻辑（例如统一发送 Markdown）。
- **异常捕获（`catch_errors=True`）**：捕获处理器异常、记录错误日志并向用户回复错误提示。 <DocHint label="向上抛出" kind="detail" text="设为 `False` 时以 `'command:error:'` 加命令名称停止管线，并将异常继续向上抛出。" />

## 下一步

- [中间件管线](pipeline.md)：了解管线执行顺序和自定义中间件写法。
- [内置中间件](builtin.md)：搭配 `mention_gate`、`access_policy`、`rate_limiter` 保护命令入口。
- [扩展工具](../reference/extensions.md)：查看旧版 `botpy.ext.command_util.Commands` 装饰器的弃用说明。
