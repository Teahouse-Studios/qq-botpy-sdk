# 文档索引

本文按学习阶段整理了 `qq-botpy-sdk` 的全部使用指南、能力文档与参考页面。

## 起步

- [安装](getting-started/installation.md)：运行环境要求、最小安装命令与可选依赖组说明。
- [快速开始](getting-started/quickstart.md)：编写并启动第一个自动回复消息的机器人。
- [客户端配置](getting-started/configuration.md)：`Client` 常用构造选项、5 个分组配置数据类以及代理与证书配置。

## 消息与交互

- [接收消息](messaging/receiving-events.md)：使用 `on_message`、`Intents`、中间件上下文与经典回调接收事件。
- [发送消息](messaging/sending-messages.md)：回复消息、主动发送、Markdown、内联键盘、单聊自动建议、撤回与被动回复限制。
- [单聊流式回复](messaging/streaming.md)：使用 `open_stream()` 逐步推送单聊正文并附带自动建议。
- [按钮与交互](messaging/interactions.md)：声明内联按钮、监听点击事件并向平台返回确认结果。

## 媒体与语音

- [发送富媒体](media/rich-media.md)：在单聊与群聊中发送图片、视频、语音与文件，以及分片上传与缓存复用。
- [素材图片管理](media/media-images.md)：上传与管理 Markdown 专用素材图片、本机列表镜像、配额策略与尺寸辅助函数。
- [语音转码](media/audio.md)：使用系统 FFmpeg 将音频转换为 PCM 或 WAV，以及环境检测与超时控制。

## 中间件与存储

- [中间件管线](middleware/pipeline.md)：中间件执行顺序、自定义编写方式与 `MiddlewareContext` 常用字段。
- [斜杠命令路由](middleware/commands.md)：使用 `SlashCommandRouter` 注册命令、解析参数、输出帮助与配置访问控制。
- [内置中间件](middleware/builtin.md)：输入清理、提及过滤、访问控制、入站频率限制、并发保护、输入状态与会话历史中间件。
- [键值存储](storage/kv-store.md)：使用 `MemoryKVStore`、`JsonFileKVStore` 与自定义 `KVStore` 协议读写持久化数据。
- [存储适配器](storage/adapters.md)：接入 `KVSessionStore`、`KVHistoryStore`、`MemoryHistoryStore` 与引用索引存储。

## 平台能力

- [群管理](features/group-management.md)：查询群信息与公告、管理成员与黑名单、处理入群审批与禁止发言以及监听群管理事件。
- [单聊菜单](features/menu.md)：通过声明式 `Menu` 配置并同步单聊全局菜单。
- [命令面板](features/panel.md)：通过声明式 `Panel` 配置并批量同步群聊与单聊命令面板。
- [QQ 频道接口](features/guild.md)：频道、子频道、权限位、日程、论坛与表态等频道系列接口说明。

## 生产部署

- [Gateway 网关与重连](production/gateway.md)：WebSocket 分片连接、自定义重连策略、会话持久化与分片级就绪检查。
- [Webhook 部署](production/webhook.md)：启用内置 `WebhookTransport`、配置反向代理与验证 Ed25519 签名。
- [频率限制与排队](production/rate-limits.md)：出站通道划分、请求优先级调度、认证档位配额与自定义频率限制规则。
- [异常处理与重试](production/error-handling.md)：捕获结构化异常、理解平台重试规则与配置 `MessageSendPolicy`。
- [日志配置](production/logging.md)：标准库零副作用日志行为、`configure_logging()`、YAML 配置与 Loguru 接入。
- [独立 HTTP 客户端](production/http-client.md)：脱离 `Client` 单独使用 `ApiClient`、`TokenManager` 与共享连接池。

## 参考与迁移

- [经典事件回调速查](reference/event-callbacks.md)：按类别整理全部经典 `on_*` 回调名称、参数类型与触发说明。
- [扩展工具](reference/extensions.md)：`botpy.ext` 提供的定时任务、YAML 读取、颜色转换与子频道跳转工具。
- [本机开发与测试](reference/local-testing.md)：仓库开发环境同步、离线单元测试与静态文档站点构建命令。
- [迁移指南](../MIGRATION.md)：升级至当前版本时需要核对的环境依赖、协议行为与兼容弃用对照。
- [示例目录](../examples/README.md)：单聊、群聊、频道与媒体上传等可运行示例脚本列表。
