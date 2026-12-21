# 自定义菜单

本文介绍如何使用声明式 `Menu` 配置单聊（C2C）全局自定义菜单，并同步至 QQ 平台。

<NoticeBox type="warning">

单个机器人仅拥有 1 份全局自定义菜单，修改后会立即对全部单聊（C2C）用户生效。多副本部署时请仅由单个受协调的副本传入 `menu`，避免并发写入冲突或旧版本副本覆盖新配置。

若需要在群聊或频道中展示快捷入口，请使用[命令面板](panel.md)。

</NoticeBox>

## 声明菜单

构造 `Client` 时传入 `menu` 参数，登录获取访问令牌后会自动比对远程配置并同步差异。

以下示例演示消息按钮、链接按钮、功能开关与二级折叠菜单 4 种配置项的组合声明：

```python
import botpy
from botpy.configuration import Menu

menu = Menu(
    items=[
        Menu.message("帮助", "/help"),
        Menu.link("官网", "https://example.com"),
        Menu.switch("联网搜索", "web_search", default=False),
        Menu.submenu(
            "更多",
            [
                Menu.sub.message("偏好设置", "/settings"),
                Menu.sub.link("使用文档", "https://example.com/docs"),
            ],
        ),
    ]
)

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    menu=menu,
)
```

`Menu` 提供的全部构造辅助方法如下：

| 方法 | 用途 |
| --- | --- |
| `Menu.message(name, content)` | 点击后将 `content` 填入聊天输入框 |
| `Menu.link(name, url)` | 点击后打开指定的 HTTPS 链接 <DocHint label="链接校验" kind="limit" text="链接必须为不包含控制字符的有效 `https://` URL。" /> |
| `Menu.switch(name, switch_id, *, default=False)` | 展示功能开关并指定默认状态 <DocHint label="状态读取" kind="rule" text="用户启用开关后，后续单聊消息会在 `message_scene.ext` 中携带该 `switch_id` 与 `=1` 的组合（例如 `web_search=1`），停用时省略该标记。\n平台仅通过消息扩展字段传递开关状态。" /> |
| `Menu.submenu(name, items)` | 创建包含二级菜单项的折叠菜单 <DocHint label="数量限制" kind="limit" text="一级菜单最多 10 项，名称最多占 10 个平台字符单位（ASCII 计 1，非 ASCII 计 2）。\n二级菜单最多 5 项，名称最多占 14 个单位，仅支持 `Menu.sub.message()` 与 `Menu.sub.link()`。" /> |
| `Menu.sub.message(name, content)` | 创建二级菜单中的消息输入项 |
| `Menu.sub.link(name, url)` | 创建二级菜单中的链接跳转项 |
| `Menu.empty()` | 构造空菜单，明确清空远程菜单配置 |

`Menu` 支持从顶层 `botpy` 或 `botpy.configuration` 导入，省略 `menu` 参数时远程原有菜单保持原样。

## 同步机制

- **启动自动比对**：登录成功后调用 `client.api.get_menu()` 与代码中的声明执行规范化比对，仅在存在差异时调用 `update_menu()` 全量覆盖。 <DocHint label="失败策略" kind="rule" text="`Client(config_sync_strict=False)`（默认）在同步失败时记录告警并继续启动。\n设为 `True` 时会抛出 `ConfigurationSyncError` 或平台异常并中止启动。" />
- **手动触发同步**：修改代码中的 `Menu` 声明后，需要重启实例或调用 `await client.configuration.sync()` 才能应用新配置。 <DocHint label="返回结果" kind="detail" text="返回 `ConfigurationSyncResult`，包含 `menu_changed`、`panels_created`、`panels_updated` 与 `panel_targets_changed` 4 个字段。\n同一进程内的并发同步调用共享同一个同步任务。" />
- **多副本建议**：仅由独立发布任务或选主后的主节点传入 `menu`，其余事件处理副本省略该参数。 <DocHint label="冲突规避" kind="tip" text="滚动发布期间应避免旧版本副本重启时覆盖新配置。\n若多个副本均传入菜单声明，建议保持 `config_sync_strict=False`，降低并发触发平台“操作执行中”冲突引发集中重启的风险。" />

## 底层接口

需要手动控制同步时机时，可直接通过 `client.api` 查询或更新单聊全局菜单。

示例：

```python
current = await client.api.get_global_menu()
updated = await client.api.update_global_menu(menu.to_dict())
print(current.get("version"), updated["version"])
```

直接调用底层接口会立即修改远程配置，`Client` 内保存的声明对象保持原样。 <DocHint label="兼容别名" kind="detail" text="`get_menu()` 与 `update_menu()` 分别为 `get_global_menu()` 与 `update_global_menu()` 的兼容别名。" />

## 下一步

- [命令面板](panel.md)：配置适用于单聊、群聊和频道的声明式命令面板。
- [客户端配置](../getting-started/configuration.md)：查看 `PolicyConfig` 和 `config_sync_strict` 配置方式。
- [频率限制](../production/rate-limits.md)：了解平台接口调用频率配额。
