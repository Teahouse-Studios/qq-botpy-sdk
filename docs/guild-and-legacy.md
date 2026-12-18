# 频道接口与扩展工具

本文整理了 `BotAPI` 提供的 QQ 频道（Guild）系列 REST 接口，以及 `botpy.ext` 目录下的内置辅助工具。

## 频道 REST 接口分类

除单聊与群聊（`/v2/*`）接口外，`client.api`（`BotAPI`）还完整封装了 QQ 频道相关接口，按业务领域分组如下。

### 机器人与频道信息

| 方法 | 说明 |
| --- | --- |
| `me()` | 获取当前机器人基本信息 |
| `me_guilds(guild_id=None, limit=100, desc=False)` | 获取机器人已加入的频道列表 |
| `get_guild(guild_id)` | 获取指定频道详情 |
| `get_ws_url()` | 获取带分片建议的 Gateway WebSocket 接入点 |

### 子频道与权限

| 方法 | 说明 |
| --- | --- |
| `get_channels(guild_id)` | 获取频道下的全部子频道列表 |
| `get_channel(channel_id)` | 获取单个子频道详情 |
| `create_channel(guild_id, name, type, sub_type, **fields)` | 创建子频道（保留值为 `0` 的数值参数） |
| `update_channel(channel_id, **fields)` | 修改子频道属性 |
| `delete_channel(channel_id)` | 删除子频道 |
| `get_channel_user_permissions(channel_id, user_id)` | 查询指定成员在子频道的权限 |
| `update_channel_user_permissions(channel_id, user_id, add=None, remove=None)` | 修改指定成员在子频道的权限（接受 `botpy.Permission` 位标志） |
| `get_channel_role_permissions(channel_id, role_id)` | 查询指定身份组在子频道的权限 |
| `update_channel_role_permissions(channel_id, role_id, add=None, remove=None)` | 修改指定身份组在子频道的权限 |

### 身份组、成员与发言管理

| 方法 | 说明 |
| --- | --- |
| `get_guild_roles(guild_id)` | 获取频道身份组列表 |
| `create_guild_role(guild_id, **fields)` | 创建频道身份组 |
| `update_guild_role(guild_id, role_id, **fields)` | 修改频道身份组 |
| `delete_guild_role(guild_id, role_id)` | 删除频道身份组 |
| `create_guild_role_member(guild_id, role_id, user_id, channel_id=None)` | 为成员添加身份组 |
| `delete_guild_role_member(guild_id, role_id, user_id, channel_id=None)` | 移除成员的身份组 |
| `get_guild_member(guild_id, user_id)` | 获取单个频道成员详情 |
| `get_guild_members(guild_id, after="0", limit=1)` | 分页获取频道成员列表 |
| `get_guild_role_members(guild_id, role_id, start_index="0", limit=1)` | 分页获取指定身份组下的成员列表 |
| `get_delete_member(guild_id, user_id, add_blacklist=False, delete_history_msg_days=0)` | 移除频道成员，可选加入黑名单或撤回历史消息 |
| `get_voice_members(channel_id)` | 获取音视频子频道在线成员列表 |
| `mute_all(guild_id, mute_end_timestamp=None, mute_seconds=None)` | 设置频道全员禁止发言 |
| `cancel_mute_all(guild_id)` | 解除频道全员禁止发言 |
| `mute_member(guild_id, user_id, mute_end_timestamp=None, mute_seconds=None)` | 设置单个频道成员禁止发言 |
| `mute_multi_member(guild_id, user_ids, mute_end_timestamp=None, mute_seconds=None)` | 批量设置频道成员禁止发言 |
| `cancel_mute_multi_member(guild_id, user_ids)` | 批量解除频道成员禁止发言 |

### 消息、表情表态、置顶与公告

| 方法 | 说明 |
| --- | --- |
| `get_message(channel_id, message_id)` | 获取子频道指定消息详情 |
| `post_message(channel_id, ...)` | 发送子频道消息 |
| `patch_guild_message(channel_id, patch_msg_id, ...)` | 修改子频道 Markdown 或内联键盘消息（`keyboard` 默认为 `None`） |
| `post_keyboard_message(channel_id, keyboard=None, markdown=None)` | 发送带内联键盘的子频道消息 |
| `recall_message(channel_id, message_id, hidetip=False)` | 撤回子频道消息 |
| `create_dms(guild_id, user_id)` | 创建频道私聊会话 |
| `post_dms(guild_id, ...)` | 发送频道私聊消息 |
| `put_reaction(channel_id, message_id, emoji_type, emoji_id)` | 为子频道消息添加表情表态 |
| `delete_reaction(channel_id, message_id, emoji_type, emoji_id)` | 删除子频道消息上的表情表态 |
| `get_reaction_users(channel_id, message_id, emoji_type, emoji_id, cookie=None, limit=20)` | 分页获取表情表态成员列表 |
| `put_pin(channel_id, message_id)` | 置顶子频道消息 |
| `delete_pin(channel_id, message_id)` | 取消置顶子频道消息 |
| `get_pins(channel_id)` | 获取子频道置顶消息列表 |
| `create_announce(guild_id, channel_id, message_id)` | 创建频道消息公告（平台已下线，调用会发出 `DeprecationWarning`） |
| `create_recommend_announce(guild_id, announces_type, recommend_channels)` | 创建推荐子频道公告（平台已下线，调用会发出 `DeprecationWarning`） |
| `delete_announce(guild_id, message_id="all")` | 删除频道公告（平台已下线，调用会发出 `DeprecationWarning`） |

### 音频、日程、帖子与接口权限

| 方法 | 说明 |
| --- | --- |
| `update_audio(channel_id, audio_control)` | 控制语音子频道音频播放状态 |
| `on_microphone(channel_id)` / `off_microphone(channel_id)` | 控制机器人在语音子频道上麦或下麦 |
| `get_schedules(channel_id, since=None)` | 获取日程列表（`since` 通过查询参数 `params` 传递） |
| `get_schedule(channel_id, schedule_id)` | 获取单个日程详情 |
| `create_schedule(...)` / `update_schedule(...)` / `delete_schedule(...)` | 创建、更新或删除子频道日程 |
| `get_threads(channel_id)` / `get_thread_detail(channel_id, thread_id)` | 获取论坛子频道主题列表或主题详情 |
| `post_thread(channel_id, title, content, format)` / `delete_thread(channel_id, thread_id)` | 发布或删除论坛主题 |
| `get_permissions(guild_id)` | 查询机器人在频道内拥有的接口权限列表 |
| `post_permission_demand(guild_id, channel_id, api_identify, desc)` | 向频道管理员发起接口权限授权申请 |

## `botpy.Permission` 子频道权限位

调用 `update_channel_user_permissions()` 或 `update_channel_role_permissions()` 时，使用 `botpy.Permission` 组合权限位：

```python
from botpy import Permission

perm = Permission(view_permission=True, speak_permission=True)
await client.api.update_channel_user_permissions(channel_id, user_id, add=perm)
```

支持的标志位包括 `view_permission`（`1 << 0`）、`manager_permission`（`1 << 1`）、`speak_permission`（`1 << 2`）与 `live_permission`（`1 << 3`）。

## `botpy.ext` 扩展工具

`botpy.ext` 提供以下轻量辅助模块：

- `botpy.ext.command_util.Commands(*commands)`：用于历史消息回调的命令匹配装饰器，已标记弃用并发出 `DeprecationWarning`。新项目请改用[中间件与持久化存储](middleware-and-storage.md)中的 `slash_command()` 与 `SlashCommandRouter`。
- `botpy.ext.cog_yaml.read(yaml_path)`：读取本地 YAML 配置文件并返回字典，使用前需要安装可选依赖组 `qq-botpy-sdk[yaml]`。
- `botpy.ext.channel_jump`：提供 `get_channel_jump()`、`get_channel_jump_strict()` 与 `escape_channel_jump()`，用于识别和转义子频道跳转文本（`#子频道名称 `）。
- `botpy.ext.convert_color.start(color)`：将 RGB 三元组或 `#RRGGBB` 十六进制颜色字符串转换为身份组接口使用的整数颜色值。
- `botpy.ext.cog_apscheduler.create_scheduler(*, timezone="Asia/Shanghai", **kwargs)`：创建未启动的 `AsyncIOScheduler` 实例，使用前需要安装可选依赖组 `qq-botpy-sdk[scheduler]`。模块导入不自动启动调度器，请在异步事件循环运行后手动调用 `scheduler.start()`。直接访问旧属性 `botpy.ext.cog_apscheduler.scheduler` 会按需创建实例并发出 `DeprecationWarning`。

## 相关

- [事件监听与模型](events.md)
- [消息发送、流式回复与交互](messaging.md)
- [群管理接口与事件](group-management.md)
