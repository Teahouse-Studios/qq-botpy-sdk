# 自定义菜单与命令面板

本文介绍如何通过声明式 `Menu` 与 `Panel` 在 `Client` 启动时自动同步平台配置，以及如何直接调用底层管理接口。

## 声明式配置示例

你可以在构造 `Client` 时声明全局自定义菜单与多块命令面板。客户端完成登录后会自动对比远端状态并同步变更：

```python
import botpy
from botpy.configuration import Menu, Panel

menu = Menu(
    items=[
        Menu.message("帮助", "/help"),
        Menu.link("官网", "https://example.com"),
        Menu.switch("搜索", "search", default=False),
        Menu.submenu(
            "更多",
            [
                Menu.sub.message("设置", "/settings"),
                Menu.sub.link("文档", "https://example.com/docs"),
            ],
        ),
    ]
)

panels = [
    Panel(
        "c2c-main",
        scope="c2c",
        items=[
            Panel.command("查询天气", desc="查询当前天气"),
            Panel.link(
                "更多服务",
                "https://example.com/services",
                desc="打开服务页面",
            ),
        ],
        remark="单聊常用功能",
    ),
    Panel(
        "group-admin",
        scope="group",
        target_type="specific",
        group_openids=["group-openid-1", "group-openid-2"],
        items=[
            Panel.command("群签到", desc="每日签到"),
            Panel.command("管理设置", only_admin=True),
        ],
        remark="指定群管理面板",
    ),
]

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    menu=menu,
    panels=panels,
    config_sync_strict=False,
)
```

说明：

- `Client.__init__()` 仅保存配置声明，登录获取 access token 后才发起网络请求执行同步。
- 修改代码中的声明后需要重启对应实例，或主动调用 `await client.configuration.sync()` 才能应用新配置。
- 省略 `menu` 或 `panels` 时跳过对应资源的同步。传入空列表 `panels=[]` 会保持平台现有面板不变。

## 全局菜单 `Menu`

平台为单个机器人提供一份全局菜单，仅在单聊（C2C）场景对所有用户生效。因此 `Client` 仅接受单个 `Menu` 实例。

`Menu` 提供以下构造辅助方法：

| 方法 | 用途 |
| --- | --- |
| `Menu.message(name, content)` | 点击后将 `content` 填入聊天输入框 |
| `Menu.link(name, url)` | 点击后打开指定的 HTTPS 链接 |
| `Menu.switch(name, switch_id, default=False)` | 展示功能开关并指定默认状态 |
| `Menu.submenu(name, items)` | 创建包含二级菜单项的折叠菜单 |
| `Menu.sub.message(name, content)` | 创建二级菜单中的消息输入项 |
| `Menu.sub.link(name, url)` | 创建二级菜单中的链接跳转项 |
| `Menu.empty()` | 构造空菜单，用于清空远端菜单配置 |

平台对菜单项的约束如下：

- 一级菜单最多包含 10 项，一级名称最多 10 个平台字符单位（1 个中文字符按 2 个单位计算）。
- 二级菜单最多包含 5 项，名称最多 14 个平台字符单位，仅支持 `Menu.sub.message()` 与 `Menu.sub.link()`，无法继续嵌套。
- 全部链接地址必须以 `https://` 开头。
- 用户启用 `switch` 开关后，平台推送的消息会在 `message_scene.ext` 中携带 `<switch_id>=1`，停用时省略该标记。平台未为开关操作定义独立事件类型。

同步全局菜单时，若本地声明与远端配置存在差异，SDK 会使用本地 `Menu` 全量覆盖远端配置。

## 命令面板 `Panel`

单个 `Client` 可以声明多块命令面板，每块面板通过第一个参数 `key` 作为固定管理标识。

构造方法签名如下：

```python
Panel(
    key,
    *,
    scope,
    items,
    target_type="all",
    user_openids=None,
    group_openids=None,
    remark=None,
)
```

说明：

- `key` 会被编码写入面板的 `remark` 管理标记中，用于下次同步时匹配远端 `panel_id`。同一客户端内各面板的 `key` 必须唯一，上线后请保持不变。修改 `key` 会创建一块新面板，在平台后台删除或修改由 SDK 管理的标记会导致 SDK 无法识别原有面板。
- `scope` 支持 `"c2c"`、`"group"`、`"channel"` 与 `"dm"` 4 种场景。
- `target_type` 支持 `"all"`（对该场景全局生效）与 `"specific"`（按对象定向生效）。仅 `"c2c"` 与 `"group"` 支持 `"specific"`，其中 `"c2c"` 通过 `user_openids` 指定用户，`"group"` 通过 `group_openids` 指定群聊，`"channel"` 与 `"dm"` 仅支持 `"all"`。
- 面板项通过 `Panel.command(name, desc=None, only_admin=False)` 或 `Panel.link(name, url, desc=None, only_admin=False)` 创建。`only_admin=True` 仅在存在管理员角色的群聊或频道中生效。
- 单个机器人最多创建 20 块命令面板，每块面板最多包含 20 项。命令名称最多 14 个平台字符单位，描述最多 30 个平台字符单位，链接必须以 `https://` 开头。
- 声明式 `Panel` 支持最多 `1000` 个目标 OpenID，SDK 同步时会自动按每批 `20` 项分批提交。直接调用底层 `create_panel()` 或 `update_panel_targets()` 时，单次请求的 OpenID 列表最多包含 `20` 项。
- `remark` 与管理标记合计最多 255 个字符且对终端用户不可见。`key` 越长，留给自定义 `remark` 的可用长度越短。

## 启动同步规则

声明式配置同步采用非破坏性协调机制：

1. 全局菜单存在差异时，使用本地 `Menu` 覆盖远端全局菜单。
2. 对声明的每块 `Panel`，按管理 `key` 查找远端面板。未找到时创建面板，已存在时更新内容并按差异调整关联对象。
3. 未在当前 `panels` 中声明的面板保持原样，无管理标记的手动面板同样保持原样。

若需要删除平台上的面板，请明确调用 `await client.api.delete_panel(panel_id)`。

`config_sync_strict` 控制同步失败时的启动策略：

- `False`（默认）：记录告警日志并继续启动机器人，已成功的部分生效，其余保持原有配置。
- `True`：任意声明同步失败时立即中止客户端启动并抛出异常。同步跨越多个平台接口，已成功写入的请求无法自动回滚。

运行期间需要主动重新执行一次同步时，可以调用：

```python
result = await client.configuration.sync()
```

返回值 `ConfigurationSyncResult` 包含 `menu_changed`、`panels_created`、`panels_updated` 与 `panel_targets_changed` 统计信息，同一进程内的并发同步调用会自动合并。

## 多副本部署注意事项

同一机器人运行多个进程或容器副本时，所有传入 `menu` 或 `panels` 的副本都会在启动时发起同步。并发请求可能触发平台“操作执行中”冲突，版本不一致的副本还会互相覆盖全局菜单或面板。

生产环境建议遵循以下做法：

- 仅由单个受协调的副本（例如独立管理任务、发布前作业或选主后的主节点）传入 `menu` 与 `panels`，其余事件处理副本省略这 2 个参数。
- 滚动发布期间避免旧版本副本在重启时覆盖新版本的全局菜单。
- 若多副本均传入配置，建议保持 `config_sync_strict=False` 以降低短暂并发冲突引发集中重启的风险。

## 直接调用底层 REST 接口

无需启动时自动同步的场景，可以直接通过 `client.api` 操作菜单与面板：

```python
current_menu = await client.api.get_global_menu()
version = await client.api.update_global_menu(menu.to_dict())

page = await client.api.get_panels("c2c", limit=20)
created = await client.api.create_panel(
    "c2c",
    panel.to_dict(),
    target_type="specific",
    user_openids=["user-openid"],
)
detail = await client.api.get_panel(created["panel_id"])
await client.api.update_panel(created["panel_id"], panel.to_dict())
await client.api.update_panel_targets(
    created["panel_id"],
    op="add",
    user_openids=["another-user-openid"],
)
await client.api.delete_panel(created["panel_id"])
```

说明：

- `get_menu()` 与 `update_menu()` 为 `get_global_menu()` 与 `update_global_menu()` 的兼容别名。
- 直接调用底层接口会立即修改远端配置，`Client` 中保存的声明对象保持原样。

## 相关

- [快速开始与客户端配置](getting-started.md)
- [请求频率限制与排队](rate-limits.md)
- [错误处理与日志配置](error-handling.md)
