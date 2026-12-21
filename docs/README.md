# 文档索引

本文按主题整理了 `qq-botpy-sdk` 的全部文档。

## 起步

- [安装](getting-started/installation.md)：检查运行环境，按需安装核心包或可选依赖组。
- [快速开始](getting-started/quickstart.md)：编写并启动第一个自动回复消息的机器人。
- [客户端配置](getting-started/configuration.md)：配置 `Client` 的常用构造选项。

## 消息处理

- [接收消息](messaging/receiving-events.md)：通过 `on_message`、`Intents` 或经典回调接收消息事件。
- [发送消息](messaging/sending-messages.md)：回复入站消息、主动发送消息或撤回已发送消息。
- [单聊流式回复](messaging/streaming.md)：通过 `open_stream()` 在单聊中逐步推送正文。
- [按钮交互](messaging/interactions.md)：发送内联按钮并响应点击回调。

## 媒体处理

- [发送富媒体](media/rich-media.md)：在单聊或群聊中上传并发送富媒体消息。
- [素材图片](media/media-images.md)：上传并管理 Markdown 专用的 `qqbot-media://` 素材图片。
- [语音转码](media/audio.md)：使用系统 FFmpeg 将音频转换为 PCM 或 WAV 格式。

## 中间件

- [中间件管线](middleware/pipeline.md)：理解中间件执行顺序，编写自定义中间件。
- [斜杠命令路由](middleware/commands.md)：使用 `SlashCommandRouter` 注册并分发斜杠命令。
- [内置中间件](middleware/builtin.md)：使用文本清理、访问控制、入站频率限制等内置中间件。

## 持久化存储

- [键值存储](storage/kv-store.md)：通过 `KVStore` 协议读写内存或 JSON 文件持久化数据。
- [存储适配器](storage/adapters.md)：将键值存储接入会话、历史消息或引用索引。

## 平台功能

- [群管理](features/group-management.md)：调用群管理接口并处理群管理事件。
- [单聊菜单](features/menu.md)：通过声明式 `Menu` 同步单聊底部全局菜单。
- [命令面板](features/panel.md)：通过声明式 `Panel` 批量同步命令面板。
- [QQ 频道接口](features/guild.md)：调用频道、子频道、权限位、日程、论坛等频道接口。

## 生产部署

- [WebSocket 网关](production/gateway.md)：配置网关分片连接、重连策略或会话恢复。
- [Webhook 部署](production/webhook.md)：启用内置 `WebhookTransport` 并校验 Ed25519 签名。
- [频率限制](production/rate-limits.md)：配置出站通道配额、认证档位或自定义规则。
- [错误处理](production/error-handling.md)：捕获结构化异常，配置发送重试策略。
- [日志配置](production/logging.md)：配置标准库日志输出、轮转文件或 Loguru 接入。
- [独立 HTTP 客户端](production/http-client.md)：脱离 `Client` 单独使用 `ApiClient` 发起接口请求。

## 参考资料

- [经典事件回调速查](reference/event-callbacks.md)：查阅全部经典 `on_*` 回调的参数类型。
- [扩展工具](reference/extensions.md)：使用 `botpy.ext` 提供的定时任务、YAML 读取等辅助工具。
- [本机开发](reference/local-testing.md)：在本机配置开发环境、运行单元测试或构建文档。
- [迁移指南](../MIGRATION.md)：查阅升级至当前版本时的核对清单。
- [示例目录](../examples/README.md)：浏览仓库中的可运行示例脚本列表。
