# 自定义菜单

本文介绍如何通过声明式 `Menu` 配置单聊（C2C）全局自定义菜单，以及启动同步、多副本部署与底层接口的用法。

平台为单个机器人提供一份全局自定义菜单，仅在单聊（C2C）场景对所有用户生效。若需要在群聊或频道中展示快捷按钮入口，请使用[命令面板](panel.md)。

## 最小声明示例

构造 `Client` 时传入 `menu` 参数，客户端完成登录后会自动比对远端配置并同步差异：

```python
import botpy
from botpy.configuration import Menu

menu = Menu(
    items=[
        Menu.message("帮助", "/help"),
        Menu.link("官网", "https://example.com"),
    ]
)

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    menu=menu,
)
```

说明：

- `Menu` 同时支持从顶层 `botpy` 与 `botpy.configuration` 导入。
- `Client.__init__()` 仅保存菜单声明，登录获取访问令牌后才发起网络请求执行同步。
- 省略 `menu` 参数时会跳过菜单同步，平台原有菜单保持原样。

## 按钮配置与平台约束

除消息按钮与链接按钮外，`Menu` 还支持功能开关与二级折叠菜单。

以下示例演示 4 种菜单项的组合配置：

```python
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
```

`Menu` 提供的全部构造辅助方法如下表所示：

| 方法 | 用途 |
| --- | --- |
| `Menu.message(name, content)` | 点击后将 `content` 填入聊天输入框 |
| `Menu.link(name, url)` | 点击后打开指定的 HTTPS 链接 |
| `Menu.switch(name, switch_id, *, default=False)` | 展示功能开关并指定默认状态 |
| `Menu.submenu(name, items)` | 创建包含二级菜单项的折叠菜单 |
| `Menu.sub.message(name, content)` | 创建二级菜单中的消息输入项 |
| `Menu.sub.link(name, url)` | 创建二级菜单中的链接跳转项 |
| `Menu.empty()` | 构造空菜单，用于明确清空远端菜单配置 |

平台校验约束如下：

- 一级菜单最多包含 10 项，名称最多 10 个平台字符单位（ASCII 字符计 1 个单位，非 ASCII 字符计 2 个单位）。
- 二级菜单最多包含 5 项，名称最多 14 个平台字符单位，仅支持 `Menu.sub.message()` 与 `Menu.sub.link()`，无法继续嵌套。
- 全部链接地址必须为不包含控制字符的合法 `https://` 地址。
- 用户启用 `switch` 开关后，平台推送的消息会在 `message_scene.ext` 中携带 `<switch_id>=1`，停用时省略该标记。平台未为开关切换定义独立事件类型。

## 启动同步与手动同步

登录成功后，SDK 会先调用 `client.api.get_menu()` 读取远端配置并与代码中的 `Menu` 执行规范化比对。仅在存在差异时调用 `update_menu()` 全量覆盖远端菜单。

说明：

- `Client(config_sync_strict=False)`（默认）在同步失败时记录告警日志并继续启动。设为 `True` 时同步失败会中止客户端启动并抛出异常（例如 `ConfigurationSyncError` 或平台接口异常）。
- 修改代码中的 `Menu` 声明后，需要重启实例或主动调用 `await client.configuration.sync()` 才能应用新配置。
- `await client.configuration.sync()` 返回 `ConfigurationSyncResult`，包含 `menu_changed`、`panels_created`、`panels_updated` 与 `panel_targets_changed` 4 个字段。同一进程内的并发同步调用会共享同一个同步任务。

## 多副本部署注意事项

同一机器人运行多个进程或容器副本时，所有传入 `menu` 的副本都会在启动时发起同步。并发写入可能触发平台“操作执行中”冲突，版本不一致的副本还会互相覆盖全局菜单。

生产环境建议遵循以下做法：

- 仅由单个受协调的副本（例如独立发布任务或选主后的主节点）传入 `menu`，其余事件处理副本省略该参数。
- 滚动发布期间避免旧版本副本在重启时覆盖新版本的全局菜单。
- 若多个副本均传入菜单声明，建议保持 `config_sync_strict=False`，避免短暂并发冲突引发集中重启。

## 底层 REST 接口

无需启动时自动同步的场景，可以直接通过 `client.api` 查询或覆盖单聊全局菜单：

```python
current = await client.api.get_global_menu()
updated = await client.api.update_global_menu(menu.to_dict())
print(current.get("version"), updated["version"])
```

说明：

- `get_menu()` 与 `update_menu()` 分别是 `get_global_menu()` 与 `update_global_menu()` 的兼容别名。
- 直接调用底层接口会立即修改平台配置，`Client` 中保存的声明对象保持原样。

## 下一步

- [命令面板](panel.md)：配置适用于单聊、群聊与频道的声明式命令面板。
- [客户端配置](../getting-started/configuration.md)：查看 `PolicyConfig` 与 `config_sync_strict` 配置方式。
- [频率限制与排队](../production/rate-limits.md)：了解平台接口调用频率配额。
