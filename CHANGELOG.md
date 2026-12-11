# Changelog

## [4.3.6] - 2026-12-11

### Added

- Declare `min_sdk_version = "2.7.1"`: ErisPulse below this version fails loading with a clear error and skips this adapter.

### Fixed

- 显式限定包发现（`[tool.setuptools.packages.find]` 仅含 `EmailAdapter*`）：测试运行产生的临时目录不再被误打包导致构建失败；发行内容与模块路径不变。

## [4.3.5] - 2026-12-11

### Fixed

- 清除静默吞异常：SMTP/IMAP 关闭、登录失败清理、i18n 注册、配置读取与 meta 事件等异常路径按软降级/清理留痕分级记录日志（带账户上下文）；轮询超时与坏邮件字节维持软降级不崩溃。

## [4.3.4] - 2026-12-11

### Fixed

- 入站附件/内嵌图片成段携带原始字节：`file`/`image` 段 `data.file` 为 bytes、`data.name` 为文件名（去掉以文件名冒充的 `file_id`），`event.get_files()` 可直取内容；`disposition=inline` 的 `image/*` 部件转 `image` 段（无文件名时回退 `inline.<子类型>`），非图片 inline 不转段；`file` 段保留 `file_name`/`size`，顶层 `attachments` 与 `email_raw` 不变。

## [4.3.3] - 2026-12-11

### Fixed

- SMTP/IMAP 调用全部经 `asyncio.to_thread` 收口，不再阻塞事件循环；`IMAP4_SSL`/SMTP 连接与读写显式超时，连接失败或超时按轮询间隔软降级重试（记 warning，不中断轮询）。轮询间隔与超时等行为参数集中于 `EmailAdapter` 类常量。

## [4.1.0] - 2026-07-08

### Fixed

- 修复账户级配置中 `smtp_server`/`imap_server` 等为 `None` 时覆盖全局默认值导致 SMTP/IMAP 连接失败的问题
  - `_connect_smtp`/`_connect_imap`/`_poll_emails` 改为在连接时直接回退到 `self.cfg`（全局配置），不依赖 `_load_accounts` 合并
  - 修复 `self._config_instance`（始终为 None）→ `self.cfg`（实时读取配置存储）
  - 新增 SMTP/IMAP 未配置时的明确错误提示
- 修复配置字段 `description` 的 `default` 为英文导致 zh-CN 用户在 Dashboard 看到英文的问题（`default` 改为中文）

### Changed

- 邮件事件转换重构为标准 OB12 格式：
  - `user_id` 从原始 From 头改为纯邮箱地址（如 `wsu2059@qq.com`）
  - 新增 `user_nickname` 字段（发件人显示名）
  - `message` 消息段不再混合 Subject/From 前缀，正文为纯文本段
  - 附件转为标准 OB12 `file` 消息段
  - 新增 `email_subject`/`email_from` 便捷扩展字段
  - `email_raw`/`attachments` 保持不变（向后兼容）

- 配置 schema 迁移到新格式：
  - `webui` 字段重命名为 `ui`（`EmailGlobalConfig` 和 `EmailAccountConfig`）
  - 纯字符串 `description` 改为 `{"i18n": "...", "default": "..."}` 结构
  - 两个配置类均添加 `_schema_meta` 分组标签（group_labels）
- 所有日志消息和 `make_error` 消息支持国际化（i18n），通过 `ErisPulse.Core.i18n` 注册 zh-CN / en 翻译
- 配置字段描述注册 i18n 翻译（zh-CN / en）

### Added

- 新增 `_register_i18n()` 方法，注册配置字段和日志消息的多语言翻译
- 新增 `CHANGELOG.md`

### Migration Notes

从 4.0.x 升级时无需手动操作，适配器会自动迁移旧版 `[EmailAdapter.global]` 配置到 `[EmailAdapter]`。
