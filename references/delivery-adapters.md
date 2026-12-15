# 跨宿主投递适配器规范（MCP / SMTP / Webhook / 本地归档）

> **用途**：本文件收录阶段 5（产出与分发）在不同 Agent 宿主与外部投递通道下的连接细节。主流程只需遵守第一节的**四条通用投递安全铁律**；仅在宿主实际挂载了特定邮件/IM 连接器时，按需查阅第二节对应适配器规格。

---

## 一、四条通用投递安全铁律（所有宿主强制执行）

1. **发信前必过质量门禁与人工授权**
   - 报告与一页简报必须先通过 `osint.py lint` 零错误校验（退出码 `0`），非零退出码一律禁止外发。
   - 任何对外发送动作（邮件、IM 群组 Webhook、工单推送）均属外部副作用操作：**必须先向用户确认收件地址/目标通道**（未给则问，严禁猜测或使用默认收件人），除非用户在当前会话或定时任务指令中已明确授予“免确认直发”权限。
2. **先验当前会话工具写权限，再渲染专用载荷**
   - 在异构 Agent 宿主（Claude Code、Cursor、Antigravity、Cline、自定义 MCP Client 等）中，“插件已安装”或“账号已连接”**不等于当前会话拥有发送工具调用权**（常见仅暴露只读工具、未暴露 `SendMessage` 的会话级权限隔离）。
   - 动用 MCP 投递前，先检查当前会话已注册的可用工具列表。若无可用发送工具，立即切换至 **SMTP / Webhook 脚本通道**或**本地交付包归档**，不得误报为“用户邮箱未开通”。
3. **严格识别“两步确认令牌（Two-Step Confirmation）”**
   - 许多具备安全护栏的邮件/消息 MCP 工具在首次不带确认参数调用时，仅返回预览摘要（如 `operation_summary`）与确认令牌（如 `confirmation_token`），**此时消息尚未发出**。
   - 严禁将首次返回的确认提示当作“发送成功”。必须展示摘要获用户确认后携带令牌完成二次调用（或在已获明确授权且接口支持时显式传入跳过确认标志）。
4. **区分“入队（Queued）”与“实际送达（Delivered）”，严禁谎报已发送**
   - 接口返回 `queued: true` 或异步任务 ID 仅代表进入服务端发送队列。若连接器支持查询已发送列表（如 `ListMessages(dir="sent")`），应核对发件人身份、收件人与附件状态。
   - 所有外部通路均不可用时，必须诚实告知用户**“未对外发出，已生成本地完整交付包”**，给出本地文件路径，绝不伪造发送成功状态。

---

## 二、分通道适配器规格

### 2.1 标准 SMTP 通道（跨宿主零依赖首选）
- **配置加载**：自动按三级路径查找 `OSINT_SMTP_HOST` / `OSINT_SMTP_USER` / `OSINT_SMTP_PASS`（可选 `OSINT_SMTP_PORT` / `OSINT_SMTP_SECURITY` / `OSINT_SMTP_FROM` / `OSINT_SMTP_NAME`）：
  1. 进程环境变量 `OSINT_*`
  2. 工作区 `.osint/config.env`（或 `OSINT_ENV_FILE` 指定文件）
  3. `~/.config/osint-desk/config.env`（Windows：`%USERPROFILE%\.osint-desk\config.env`）
- **预检机制**：发送前可先带 `--dry-run` 校验收件人格式、附件体积与凭据就绪状态（只报“已设/未设”，绝不回显密码明文）。
- **认证提示**：主流邮箱（QQ 邮箱、163、Gmail、Microsoft 365 等）的 `OSINT_SMTP_PASS` 须使用**应用专用密码/客户端授权码**，而非网页登录密码。

### 2.2 通用 IM Webhook 通道（飞书 / 企业微信 / 钉钉 / Slack / Telegram）
- **适用场景**：定时监测快评、预警指标触发推送。
- **载荷约束**：IM 消息卡片通常有严格字数上限（2 KB–4 KB），仅推送**一页简报（BLUF + 三条要闻 + 预警触发项 + 置信度分布尾注）**，完整报告与台账归档于本地工作区或附访问链接。

### 2.3 特定邮件 MCP 连接器载荷备忘（按宿主实际暴露工具匹配）

#### A. 类 `qq-mail` MCP 连接器（如 `mcp__qq-mail__SendMessage`）
- **发件别名控制**：多别名账号若省略 `alias_id`，服务端可能默认回落至非预期主别名（如 `@foxmail.com` 而非 `@qq.com`）。发送前应先调 `GetMe` 核实别名列表并显式传入 `alias_id`。
- **内联附件限制**：`attachments` 字段要求 `{filename, content_type, content(base64), size, sha1}` 数组，且受硬限约束：**单文件 ≤ 1 MiB、总计 ≤ 3 MiB、最多 3 个附件**。超出限制时仅发送简报正文，完整报告改为本地交付。
- **送达核验**：调用 `ListMessages` 检查 `sent` 目录核实 `from`、`to` 与 `has_attachments`。

#### B. 类 `agent-mail` MCP 连接器（如 `mcp__agent-mail__SendMessage`）
- **两步附件上传**：不可直接将 Base64 塞入 `attachments`；须先调用上传工具（如 `upload_attachment`）换取 `file_id`，再填入发送接口的 `file_refs` 字段。
- **身份与配额提示**：此类代发服务通常使用平台公共发件域名且日配额较低（如 50 封/日），交付说明中须注明实际发件域名与剩余配额。

#### C. 通用 Google Workspace (Gmail) / Microsoft Graph 邮件 MCP
- 检查工具 Schema 支持 `html` 还是纯文本 `body`，以及是否提供 `create_draft`（草稿模式）。在高审慎场景下，若用户未授权直发，优先调用 `create_draft` 写入草稿箱由用户审阅后点击发送。

### 2.4 本地交付包归档（兜底必留档）
无论外部通道是否发送成功，每次作业必须在当前运行目录下保留完整离线交付包：
- `report.md`：完整开源情报评估报告（含附录 A–E）
- `briefing.md` & `briefing.html`：一页简报及内联 CSS 邮件版 HTML
- `pir.json` & `ledger.json`：结构化需求卡与 15 字段事件信源台账（供下期复利回填）
