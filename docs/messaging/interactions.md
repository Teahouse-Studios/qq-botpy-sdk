# 按钮交互

本文介绍如何发送内联按钮键盘、监听点击事件并发送后续回复。

## 发送内联按钮

使用 `botpy.types.inline` 中的类型定义或等价字典构造按钮键盘，再通过 `send_text_with_keyboard()` 或 `send_markdown()` 发送。示例：

```python
from botpy.types.inline import (
    Action,
    Button,
    Keyboard,
    KeyboardContent,
    KeyboardRow,
    Permission,
    RenderData,
)

keyboard = Keyboard(
    content=KeyboardContent(
        rows=[
            KeyboardRow(
                buttons=[
                    Button(
                        id="btn_confirm",
                        render_data=RenderData(label="确认", visited_label="已确认", style=1),
                        action=Action(
                            type=1,
                            permission=Permission(type=2),
                            data="confirm:order_42",
                        ),
                    )
                ]
            )
        ]
    )
)

await client.send_text_with_keyboard(message.reply_target, "请确认本次操作：", keyboard)
```

说明：

- `action.type` 为 `1` 时表示回调按钮，用户点击后会推送 `INTERACTION_CREATE` 事件。 <DocHint label="按钮类型" kind="detail" text="`0` 表示跳转按钮，`2` 表示命令按钮。" /> <DocHint label="键盘模板" kind="tip" text="使用开放平台审核通过的键盘模板时，可直接传入包含模板 ID 的字典，例如 `{'id': '102000001_1700000000'}`。" />
- 在键盘字典或任意按钮上设置 `small=True` 时，SDK 会在发送前自动转换为 `content.style.font_size = "small"`。 <DocHint label="样式转换" kind="detail" text="转换过程保留其余样式字段与原始输入对象。" />

## 响应点击事件

在 `Intents` 中启用 `interaction=True`，重写 `on_interaction_create(self, interaction)` 接收点击事件，随后调用 `await interaction.acknowledge()` 返回确认结果。示例：

```python
import os
import botpy
from botpy.interaction import Interaction


class MyClient(botpy.Client):
    async def on_interaction_create(self, interaction: Interaction):
        button_data = interaction.data.resolved.button_data
        print("按钮回调数据：", button_data)
        await interaction.acknowledge(code=0)


intents = botpy.Intents(public_messages=True, interaction=True)
client = MyClient(intents=intents)
client.run(
    appid=os.environ["QQBOT_APP_ID"],
    secret=os.environ["QQBOT_APP_SECRET"],
)
```

说明：

- 通过 `interaction.data.resolved` 读取点击上下文，包含 `button_id`、`button_data`、`message_id`、`user_id` 与 `feature_id`。 <DocHint label="事件字段" kind="detail" text="`Interaction` 还提供 `id`、`type`、`scene`、`chat_type`、`event_id`、`guild_id`、`channel_id`、`user_openid`、`group_openid`、`group_member_openid`、`timestamp` 与 `version`。" />
- 调用 `await interaction.acknowledge(code=0, data=None)` 向平台确认本次交互。 <DocHint label="其他方式" kind="detail" text="也可调用 `await client.acknowledge_interaction(interaction, code=0, data=None)`（支持传入对象或 ID 字符串），或直接调用底层 `await client.api.on_interaction_result(interaction_id, code=0, data=None)`。" />

### 回调后回复

收到按钮点击回调后，可使用事件携带的 `event_id` 构造 `ReplyTarget` 发送后续回复。示例：

```python
import botpy
from botpy.interaction import Interaction
from botpy.protocol import ReplyTarget


class MyClient(botpy.Client):
    async def on_interaction_create(self, interaction: Interaction):
        await interaction.acknowledge(code=0)
        if interaction.group_openid:
            target = ReplyTarget(
                scope="group",
                target_id=interaction.group_openid,
                event_id=interaction.event_id,
            )
            await self.send_text(target, "已收到按钮确认。")
```

## 确认结果代码

`acknowledge()` 与 `acknowledge_interaction()` 的 `code` 参数表示本次交互的处理结果：

| `code` | 含义 |
| --- | --- |
| `0` | 操作成功 |
| `1` | 操作失败 |
| `2` | 操作频繁 |
| `3` | 重复操作 |
| `4` | 没有权限 |
| `5` | 仅管理员可操作 |

## 统一交互上下文

需要统一处理原始交互事件或附加自定义状态时，可重写 `on_interaction_context(self, context)`。示例：

```python
import botpy
from botpy.protocol import InteractionContext


class MyClient(botpy.Client):
    async def on_interaction_context(self, context: InteractionContext):
        data = context.event.data
        await self.acknowledge_interaction(data["id"], code=0)
```

`InteractionContext` 包含 `client`、`event`（`RawEvent`）、`state` 字典与 `received_at` 时间戳。 <DocHint label="共存规则" kind="detail" text="`on_interaction_context` 与 `on_interaction_create` 相互独立，可按需单独实现或同时定义。" />

## 下一步

- [发送消息](sending-messages.md)：了解文本消息、Markdown 消息、被动回复规则。
- [单聊菜单](../features/menu.md)：配置单聊会话底部的固定菜单按钮。
- [命令面板](../features/panel.md)：配置群聊、单聊中的声明式命令面板。
