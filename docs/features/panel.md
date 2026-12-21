# 命令面板

本文介绍如何使用声明式 `Panel` 配置命令面板，并按场景或指定对象同步至 QQ 平台。

## 声明面板

单个 `Client` 可声明多块命令面板，每块面板通过第一个参数 `key` 作为跨重启固定标识，登录后自动比对远程面板并同步差异。

以下示例同时声明 1 块单聊全量面板与 1 块定向群聊管理面板：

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
    Panel(
        "group-admin",
        scope="group",
        target_type="specific",
        group_openids=["group-openid-1", "group-openid-2"],
        items=[
            Panel.command("群签到", desc="每日打卡"),
            Panel.command("管理设置", only_admin=True),
        ],
        remark="指定群管理面板",
    ),
]

client = botpy.Client(
    intents=botpy.Intents(public_messages=True),
    panels=panels,
)
```

说明：

- **标识 `key`**：SDK 将 `key` 编码为 `[botpy:<key>]` 前缀写入面板的 `remark` 字段，用于跨重启匹配远程 `panel_id`。 <DocHint label="标识规则" kind="rule" text="`key` 必须由 1 至 64 个字母、数字、`.`、`_` 或 `-` 组成，且同一客户端内必须唯一。\n上线后请保持 `key` 不变，且切勿在平台后台修改或删除前缀标记，否则 SDK 会因无法识别而重复创建面板。" />
- **面板项**：通过 `Panel.command(name, *, desc=None, only_admin=False)` 或 `Panel.link(name, url, *, desc=None, only_admin=False)` 创建，`only_admin=True` 仅在群聊与频道生效。 <DocHint label="数量上限" kind="limit" text="`Panel` 支持从顶层 `botpy` 或 `botpy.configuration` 导入。\n单个机器人最多创建 20 块面板，每块最多 20 项，名称最多占 14 个平台字符单位，描述最多占 30 个单位，链接必须为有效 `https://` URL，`remark` 包含标记后的总长度不得超过 255 个字符。" />
- **生效场景与定向**：`scope` 支持 `"c2c"`、`"group"`、`"channel"`、`"dm"` 4 种场景，`target_type` 支持 `"all"`（默认）或 `"specific"`。 <DocHint label="定向规则" kind="rule" text="`target_type='specific'` 仅支持 `'c2c'`（仅接受 `user_openids`）与 `'group'`（仅接受 `group_openids`），`'channel'` 与 `'dm'` 仅支持 `'all'`。\n已有 `key` 对应的远程面板无法直接修改 `scope` 或 `target_type`，修改这 2 个字段会抛出 `ConfigurationSyncError`。" /> <DocHint label="分批上限" kind="detail" text="声明式 `user_openids` 或 `group_openids` 最多传入 1000 个不重复的非空 OpenID。\n同步时先用前 20 个对象调用 `create_panel()`，再按每批 20 项自动调用 `update_panel_targets()` 同步剩余差量（先移除多余目标，再添加新增目标）。" />

### 构造签名

以下为 `Panel` 构造方法的完整签名：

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

## 同步机制

声明式面板同步按以下 3 步执行：

1. 分页读取 4 个场景的远程面板，并按 `[botpy:<key>]` 前缀匹配。
2. 自动创建缺失面板，对内容或定向对象存在差异的面板执行更新。
3. 未在 `panels` 中声明的面板以及手动创建的无标记面板均保持原样。

运行期间的同步与删除规则如下：

- **失败策略**：`Client(config_sync_strict=False)`（默认）在同步失败时记录告警并继续启动，设为 `True` 时抛出异常并中止启动。
- **手动同步**：调用 `await client.configuration.sync()` 重新同步全部声明。 <DocHint label="统计结果" kind="detail" text="返回的 `ConfigurationSyncResult` 包含 `panels_created`、`panels_updated` 与 `panel_targets_changed` 3 个面板统计字段。" />
- **删除面板**：省略 `panels` 或传入 `panels=[]` 均保持远程面板原样，需要删除时请直接调用 `await client.api.delete_panel(panel_id)`。

<NoticeBox type="warning">

多副本部署时，并发创建相同 `key` 可能在平台上产生重复面板，导致后续同步抛出 `ConfigurationSyncError`。请仅由单个受协调的副本（例如独立发布任务或主节点）传入 `panels`，其余事件处理副本省略该参数。

滚动发布期间请避免旧版本覆盖新配置。若多个副本均传入面板配置，建议保持 `config_sync_strict=False`。

</NoticeBox>

## 底层接口

需要手动管理面板或定向目标时，可直接通过 `client.api` 调用底层面板接口。

示例：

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

直接调用底层接口会立即修改远程配置，`Client` 内保存的声明对象保持原样。 <DocHint label="单次限制" kind="limit" text="`get_panels(scope, *, cursor=None, limit=20)` 的 `limit` 上限为 50。\n直接调用 `create_panel()` 或 `update_panel_targets()` 单次最多传入 20 个 OpenID，且 `update_panel_targets()` 的 `user_openids` 与 `group_openids` 必须二选一。" />

## 下一步

- [自定义菜单](menu.md)：配置单聊（C2C）全局自定义菜单。
- [群管理](group-management.md)：查询群信息、成员列表并处理群管理事件。
- [客户端配置](../getting-started/configuration.md)：了解 `PolicyConfig` 和分组配置对象。
