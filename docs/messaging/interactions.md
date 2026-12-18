# 按钮与交互

本文介绍如何声明并发送内联按钮键盘、监听按钮点击回调 `on_interaction_create` 并向平台确认交互结果。

## 声明并发送内联按钮

使用 `botpy.types.inline` 中的类型定义或等价字典构造按钮键盘，并通过 `send_text_with_keyboard()` 或 `send_markdown()` 发送：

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

- `action.type` 为 `1` 表示回调按钮，用户点击后会向机器人推送 `INTERACTION_CREATE` 事件。`0` 表示跳转按钮，`2` 表示命令按钮。
- 也可以使用已在开放平台审核通过的键盘模板，直接传入 `{"id": "<模板 ID>"}`。
- 在键盘字典或任意按钮上设置 `small=True` 时，SDK 会在发送前自动转换为 `content.style.font_size = "small"`，并保留其他样式字段与原始输入对象。

## 监听点击事件并确认交互

在 `Intents` 中启用 `interaction=True`，并重写 `on_interaction_create(self, interaction)` 接收点击事件后调用 `await interaction.acknowledge()`：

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

- `Interaction` 对象包含 `id`、`type`、`scene`、`chat_type`、`event_id`、`guild_id`、`channel_id`、`user_openid`、`group_openid`、`group_member_openid`、`timestamp` 与 `version`。
- `interaction.data.resolved` 提供 `button_id`、`button_data`、`message_id`、`user_id` 与 `feature_id`。
- 除 `await interaction.acknowledge(code=0, data=None)` 外，也可以调用 `await client.acknowledge_interaction(interaction, code=0, data=None)`（支持传入 `Interaction` 对象或交互 ID 字符串）或底层接口 `await client.api.on_interaction_result(interaction_id, code=0, data=None)`。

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

## 统一交互上下文与后续回复

若希望统一处理原始交互事件并附加自定义状态，可以重写 `on_interaction_context(self, context)`。收到回调后，也可以使用 `interaction.event_id` 构造 `ReplyTarget` 发送后续回复消息：

```python
import botpy
from botpy.protocol import InteractionContext, ReplyTarget


class MyClient(botpy.Client):
    async def on_interaction_context(self, context: InteractionContext):
        data = context.event.data
        await self.acknowledge_interaction(data["id"], code=0)

        if data.get("group_openid"):
            target = ReplyTarget(
                scope="group",
                target_id=data["group_openid"],
                event_id=context.event.event_id,
            )
            await self.send_text(target, "已收到按钮确认。")
```

说明：

- `InteractionContext` 包含 `client`、`event`（`RawEvent`）、`state` 字典与 `received_at` 时间戳。
- `on_interaction_context` 与 `on_interaction_create` 相互独立，可以按需单独实现或同时定义。

## 下一步

- [发送消息](sending-messages.md)：了解 Markdown、文本与被动回复规则。
- [单聊菜单](../features/menu.md)：配置单聊会话底部的固定菜单按钮。
- [命令面板](../features/panel.md)：配置群聊与单聊中的声明式命令面板。
