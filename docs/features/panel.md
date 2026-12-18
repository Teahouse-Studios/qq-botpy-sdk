# 命令面板

本文介绍如何通过声明式 `Panel` 配置单聊、群聊与频道的命令面板，以及定向投放、自动分批同步、多副本部署与底层接口的用法。

## 最小声明示例

单个 `Client` 可以声明多块命令面板，每块面板通过第一个参数 `key` 作为固定管理标识。客户端登录后会自动对比远端面板并按差异同步：

```python
import botpy
from botpy.configuration import Panel

panels = [
    Panel(
        "c2c-main",
        scope="c2c",
        items=[
            Panel.command("查询天气", desc="查询当前城市天气"),
            Panel.link("使用指南", "https://example.com/docs", desc="打开帮助页面"),
        ],
        remark="单聊常用命令面板",
    ),
]

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    panels=panels,
)
```

说明：

- `Panel` 同时支持从顶层 `botpy` 与 `botpy.configuration` 导入。
- `key` 必须由 1 至 64 个字母、数字、`.`、`_` 或 `-` 组成，且同一客户端内各面板的 `key` 必须唯一。SDK 会将其编码为 `[botpy:<key>]` 前缀写入面板的 `remark` 字段，用于跨重启匹配远端 `panel_id`。
- 上线后请保持 `key` 不变。修改 `key` 会创建一块新面板，在平台后台删除或修改 `[botpy:<key>]` 标记会导致 SDK 无法识别原有面板。
- 面板项通过 `Panel.command(name, *, desc=None, only_admin=False)` 或 `Panel.link(name, url, *, desc=None, only_admin=False)` 创建。`only_admin=True` 仅在存在管理员角色的群聊或频道中生效。
- 单个机器人最多创建 20 块面板，每块面板最多包含 20 项。命令名称最多 14 个平台字符单位，描述最多 30 个平台字符单位，链接必须为合法 `https://` 地址，`remark` 与 `[botpy:<key>]` 标记总长度不得超过 255 个字符。

## 定向对象与 1000/20 自动分批提交

`Panel` 支持按 `scope` 指定生效场景，并支持按 `target_type` 选择全量生效或定向投放。

以下示例声明一块定向投放到多个指定群聊的管理面板：

```python
from botpy.configuration import Panel

group_panel = Panel(
    "group-admin",
    scope="group",
    target_type="specific",
    group_openids=["group-openid-1", "group-openid-2"],
    items=[
        Panel.command("群签到", desc="每日打卡"),
        Panel.command("管理设置", only_admin=True),
    ],
    remark="指定群管理面板",
)
```

构造方法完整签名如下：

```python
class Panel:
    def __init__(
        self,
        key: str,
        *,
        scope: str,
        items: Sequence[Mapping[str, Any]],
        target_type: str = "all",
        user_openids: Optional[Sequence[str]] = None,
        group_openids: Optional[Sequence[str]] = None,
        remark: Optional[str] = None,
    ) -> None: ...
```

说明：

- `scope` 支持 `"c2c"`、`"group"`、`"channel"` 与 `"dm"` 4 种场景。
- `target_type` 支持 `"all"`（该场景全局生效）与 `"specific"`（按对象定向生效）。仅 `"c2c"` 与 `"group"` 支持 `"specific"`，其中 `"c2c"` 必须仅提供 `user_openids`，`"group"` 必须仅提供 `group_openids`，`"channel"` 与 `"dm"` 仅支持 `"all"`。
- 声明式 `Panel` 的 `user_openids` 或 `group_openids` 最多可传入 1000 个不重复的非空 OpenID。同步期间，SDK 会先用前 20 个对象调用 `create_panel()`，再按每批 20 项自动分批调用 `update_panel_targets()` 同步剩余增删变更（先移除多余目标，再追加新增目标）。
- 直接调用底层 `create_panel()` 或 `update_panel_targets()` 时，单次请求的 OpenID 列表上限为 20 项。
- 已有管理 `key` 对应的远端面板无法就地修改 `scope` 或 `target_type`，变更这 2 个字段会抛出 `ConfigurationSyncError`。

## 启动同步与删除方式

声明式面板同步采用非破坏性机制：

1. SDK 分页读取 4 个场景的远端面板并按 `[botpy:<key>]` 匹配。
2. 未找到的声明面板会自动创建，已存在的面板在内容或定向对象存在差异时执行更新。
3. 未在 `panels` 中声明的面板以及手动创建的无标记面板均保持原样。

说明：

- 省略 `panels` 参数或传入 `panels=[]` 都会保持远端面板原样。若需要删除面板，请明确调用 `await client.api.delete_panel(panel_id)`。
- `Client(config_sync_strict=False)`（默认）在同步失败时记录告警并继续启动。设为 `True` 时任意同步失败都会中止客户端启动并抛出异常。
- 运行期间需要重新同步时，调用 `result = await client.configuration.sync()`，返回的 `ConfigurationSyncResult` 包含 `panels_created`、`panels_updated` 与 `panel_targets_changed` 统计字段。

## 多副本部署注意事项

同一机器人运行多个进程或容器副本时，所有传入 `panels` 的副本都会在启动时同步面板。并发创建相同 `key` 可能在平台上产生重复面板，导致后续同步抛出 `ConfigurationSyncError`。

生产环境建议遵循以下做法：

- 仅由单个受协调的副本（例如独立发布任务或选主后的主节点）传入 `panels`，其余事件处理副本省略该参数。
- 滚动发布期间避免旧版本副本在重启时覆盖新版本的面板配置或定向目标列表。
- 若多副本均传入面板配置，建议保持 `config_sync_strict=False` 以降低短暂并发冲突引发集中重启的风险。

## 底层 REST 接口

无需启动时自动同步的场景，可以直接通过 `client.api` 管理命令面板：

```python
from botpy.configuration import Panel

c2c_panel = Panel(
    "c2c-vip",
    scope="c2c",
    target_type="specific",
    user_openids=["user-openid-1"],
    items=[Panel.command("会员服务", desc="查看专属功能")],
)

page = await client.api.get_panels("c2c", limit=20)
created = await client.api.create_panel(
    "c2c",
    c2c_panel.to_dict(),
    target_type="specific",
    user_openids=["user-openid-1"],
)
panel_id = created["panel_id"]

detail = await client.api.get_panel(panel_id)
await client.api.update_panel(panel_id, c2c_panel.to_dict())
await client.api.update_panel_targets(
    panel_id,
    op="add",
    user_openids=["user-openid-2"],
)
await client.api.delete_panel(panel_id)
```

说明：

- `get_panels(scope, *, cursor=None, limit=20)` 分页查询指定场景下的生效面板，`limit` 上限为 50。
- `create_panel()` 与 `update_panel_targets()` 单次最多传入 20 个 OpenID，且 `update_panel_targets()` 的 `user_openids` 与 `group_openids` 必须二选一。
- 直接调用底层接口会立即修改远端配置，`Client` 中保存的声明对象保持原样。

## 下一步

- [自定义菜单](menu.md)：配置单聊（C2C）全局自定义菜单。
- [群管理接口与事件](group-management.md)：查询群信息、成员列表并处理群管理事件。
- [客户端配置](../getting-started/configuration.md)：了解 `PolicyConfig` 与分组配置对象。
