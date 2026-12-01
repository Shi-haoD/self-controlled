# self-controlled MCP Server

把「自控工作记录系统」的仓库结构、数据库、日志暴露给任意 MCP 客户端（Claude Code / Cursor / 自研 agent）。

- **零依赖**：只用 Python 标准库（3.8+），不需要装 `mcp` SDK
- **只读安全**：`query` 工具会拦截 `insert/update/delete/drop/alter/truncate/create/grant/...`
- **可远程**：docker 跑在服务器上时，用 `SC_SSH_*` 走 SSH 执行

## 工具清单

| 工具 | 参数 | 返回 |
| --- | --- | --- |
| `project_overview` | — | 仓库目录、skill 文档索引、常用命令 |
| `list_tables` | — | 库内所有表（含字段数、表注释） |
| `describe_table` | `table` | 字段名/类型/中文注释/是否可空 |
| `query` | `sql`, `limit` | 只读 SQL 的列与行 |
| `api_routes` | — | 后端接口（方法 + 路径），从源码解析 |
| `tail_logs` | `lines` | 后端容器最近日志 |

## 接入

写进 `~/.claude.json` 或项目的 `.mcp.json`：

```json
{
  "mcpServers": {
    "self-controlled": {
      "command": "python",
      "args": ["C:/gitHub/self-controlled/tools/mcp-self-controlled/server.py"],
      "env": {
        "SC_SSH_HOST": "your-server-ip",
        "SC_SSH_USER": "ubuntu",
        "SC_SSH_KEY": "C:/path/to/key.pem",
        "SC_DOCKER": "sudo docker"
      }
    }
  }
}
```

本机直接跑 docker（不需要 SSH）时，把 `SC_SSH_*` 去掉、`SC_DOCKER` 设为 `docker`。

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `SC_REPO` | 脚本上两级目录 | 仓库根 |
| `SC_SSH_HOST` / `SC_SSH_USER` / `SC_SSH_KEY` / `SC_SSH_PORT` | 空 / `ubuntu` / 空 / `22` | 设置后所有 docker 命令走 SSH |
| `SC_DOCKER` | `sudo docker` | docker 可执行前缀 |
| `SC_PG_CONT` | `self_postgres` | 数据库容器名 |
| `SC_BE_CONT` | `self_backend` | 后端容器名 |
| `SC_DB` | `self_controlled` | 数据库名 |
| `SC_PG_USER` | `admin` | 数据库用户 |
| `SC_PSQL_DSN` | 空 | 设置后改用本机 `psql` 直连，不经 docker |
| `SC_TRANSPORT` | `frame` | `jsonl` 使用逐行 JSON（便于命令行调试） |

## 自测

```bash
# 工具列表
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | \
  SC_TRANSPORT=jsonl python tools/mcp-self-controlled/server.py

# 查一条数据
echo '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"query","arguments":{"sql":"select count(*) from biz_daily"}}}' | \
  SC_TRANSPORT=jsonl python tools/mcp-self-controlled/server.py
```

## 协议实现

JSON-RPC 2.0 over stdio，支持 `initialize`、`notifications/initialized`、`ping`、`tools/list`、`tools/call`；
默认用 `Content-Length` 分帧（MCP 规范），`SC_TRANSPORT=jsonl` 时按行收发。
