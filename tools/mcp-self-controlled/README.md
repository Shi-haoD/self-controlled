# self-controlled MCP Server

把「自控工作记录系统」的数据集、生成历史、仓库结构、数据库结构、日志提供给任意 MCP 客户端（Claude Code / Cursor / 自研 agent）。

- **零依赖**：只用 Python 标准库（3.8+），不需要装 `mcp` SDK
- **业务数据走应用 API**：数据集 / 生成历史走 `/api/v1/...`，鉴权与数据域在后端，MCP 不重写口径
- **SQL 只是兜底**：`query_readonly` 默认关闭；开启后强制只读角色 `mcp_ro` + 单语句 + 黑名单 + 敏感表/列拒绝 + 行数封顶
- **规范化传输**：stdio 默认换行分隔 JSON（JSONL），`SC_TRANSPORT=frame` 才是旧式 `Content-Length`
- **可审计**：每次调用写 `~/.sc-mcp/audit.jsonl`

## 工具清单

| 工具 | 参数 | 返回 | 需要的配置 |
| --- | --- | --- | --- |
| `project_overview` | — | 仓库目录、skill 文档索引、常用命令 | — |
| `list_tables` | — | 表清单 + 估算行数（敏感表隐藏） | 只读库 |
| `describe_table` | `table` | 字段/类型/中文注释（敏感列隐藏） | 只读库 |
| `list_datasets` | — | 7 个内置数据集的 code/名称/字段 | `SC_API_BASE` + `SC_API_TOKEN` |
| `preview_dataset` | `code`, `start`, `end`, `limit` | 数据集样本（真实数据，含口径） | 同上 |
| `report_history` | `mode`, `limit` | AI 报告 / 企微周报 / PPT 生成历史 | 同上 |
| `query_readonly` | `sql`, `limit` | 只读 SQL（默认关闭） | `SC_ALLOW_QUERY=1` + `mcp_ro` |
| `api_routes` | — | 后端接口（方法 + 路径） | — |
| `tail_logs` | `lines` | 后端最近日志（自动脱敏） | `SC_ALLOW_LOGS=1` |

## 接入

写进 `~/.claude.json` 或项目的 `.mcp.json`：

```json
{
  "mcpServers": {
    "self-controlled": {
      "command": "python",
      "args": ["C:/gitHub/self-controlled/tools/mcp-self-controlled/server.py"],
      "env": {
        "SC_API_BASE": "http://your-server:8000",
        "SC_API_TOKEN": "<登录后的 accessToken>",
        "SC_SSH_HOST": "your-server-ip",
        "SC_SSH_USER": "ubuntu",
        "SC_SSH_KEY": "C:/path/to/key.pem",
        "SC_DOCKER": "sudo docker",
        "SC_PG_USER": "mcp_ro",
        "SC_PG_PASSWORD": "<只读角色密码>"
      }
    }
  }
}
```

本机直接跑 docker（不需要 SSH）时，把 `SC_SSH_*` 去掉、`SC_DOCKER` 设为 `docker`。

## 只读角色（服务器执行一次）

```sql
CREATE ROLE mcp_ro LOGIN PASSWORD '<强密码>';
GRANT CONNECT ON DATABASE self_controlled TO mcp_ro;
GRANT USAGE ON SCHEMA public TO mcp_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO mcp_ro;
-- 再逐表 REVOKE：ai_provider / ai_api_key / ai_config / ai_key_audit / sys_user / sys_user_role / biz_conn
```

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `SC_REPO` | 脚本上两级目录 | 仓库根 |
| `SC_TRANSPORT` | `jsonl` | 客户端用默认；`frame` 仅兼容旧脚本 |
| `SC_API_BASE` / `SC_API_TOKEN` | 空 | 数据集 / 历史工具需要 |
| `SC_SSH_HOST` / `SC_SSH_USER` / `SC_SSH_KEY` / `SC_SSH_PORT` | 空 / `ubuntu` / 空 / `22` | 设置后所有 docker 命令走 SSH |
| `SC_DOCKER` | `sudo docker` | docker 可执行前缀 |
| `SC_PG_CONT` / `SC_BE_CONT` | `self_postgres` / `self_backend` | 容器名 |
| `SC_DB` / `SC_PG_USER` / `SC_PG_PASSWORD` | `self_controlled` / `mcp_ro` / 空 | **不要**用 `admin` |
| `SC_ALLOW_QUERY` / `SC_ALLOW_LOGS` | 关闭 | 显式开启 SQL / 日志 |
| `SC_MAX_ROWS` | `200`（上限 500） | `query_readonly` 行数封顶 |
| `SC_AUDIT_FILE` | `~/.sc-mcp/audit.jsonl` | 审计日志 |

## 自测

```bash
# 握手 + 工具列表（JSONL：一行一条消息）
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' |
  python tools/mcp-self-controlled/server.py

# 看数据（走应用 API，不需要 SQL）
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"preview_dataset","arguments":{"code":"daily_by_project","start":"2026-12-01","end":"2026-12-31","limit":5}}}' |
  SC_API_BASE=http://your-server:8000 SC_API_TOKEN=<token> python tools/mcp-self-controlled/server.py

# 兜底：只读 SQL（需显式开启）
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"query_readonly","arguments":{"sql":"select count(*) from biz_daily"}}}' |
  SC_ALLOW_QUERY=1 python tools/mcp-self-controlled/server.py
```

## 协议实现

JSON-RPC 2.0 over stdio，支持 `initialize`、`notifications/initialized`、`ping`、`tools/list`、`tools/call`；
默认按行收发（JSONL，MCP stdio 规范）；`SC_TRANSPORT=frame` 才是旧式 `Content-Length` 分帧。
`initialize` 会在 `2025-06-18 / 2025-03-26 / 2024-11-05` 中协商，返回 `serverInfo.version = 2.0.0`。
