# MCP 工具（来自 `tools/mcp-self-controlled/server.py` 的 TOOLS）

stdio 传输默认 **JSONL**（每行一条 JSON-RPC 消息），不要用 `Content-Length` 分帧；
需要旧脚本兼容时设 `SC_TRANSPORT=frame`。

| 工具 | 说明 |
| --- | --- |
| `project_overview` | 仓库结构、skill 文档索引与常用命令 |
| `list_tables` | 列出业务表（est_rows 为估算值）与中文注释；敏感表已隐藏 |
| `describe_table` | 查询某张业务表的字段、类型、注释、可空；敏感列已隐藏 |
| `list_datasets` | 列出后端内置数据集（7 个：日报明细/按项目/按月/台账/计划/问题/项目看板），口径以后端为准 |
| `preview_dataset` | 按数据集取数（走应用 API，权限与数据域由后端负责）。写周报/月报、看工时统计时优先用这个而不是自由 SQL |
| `report_history` | AI 报告 / 企微周报 / PPT 生成的历史任务元数据（状态、耗时、字数），不含正文 |
| `query_readonly` | 【默认关闭，仅供本地开发者】单条只读 SQL；需要 SC_ALLOW_QUERY=1 + 只读库角色。业务取数请用 preview_dataset |
| `api_routes` | 解析后端路由（method + path） |
| `tail_logs` | 【默认关闭】后端容器最近日志，开启后仍会脱敏 key/token |

安全默认值：

- 业务数据只走 `list_datasets` / `preview_dataset` / `report_history`（应用 API，后端负责鉴权与数据域）。
- `query_readonly` 默认关闭，需 `SC_ALLOW_QUERY=1` 且配只读库角色 `mcp_ro`；单语句 + 关键字黑名单 + 敏感表拒绝 + 行数封顶。
- `tail_logs` 默认关闭（`SC_ALLOW_LOGS=1`），开启后仍做密钥脱敏。
- 敏感表/列（`ai_provider`、`ai_api_key`、`sys_user`、`biz_conn` 等）在 `list_tables` / `describe_table` / `query_readonly` 中一律拒绝。
- 每次调用写 JSONL 审计到 `~/.sc-mcp/audit.jsonl`。
