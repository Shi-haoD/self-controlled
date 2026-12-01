# -*- coding: utf-8 -*-
"""self-controlled MCP server（stdio / JSON-RPC 2.0，纯标准库，Python 3.8+）

对外暴露 6 个工具，让任意 MCP 客户端（Claude Code / Cursor / 自研 agent）能直接
读这个项目的结构、查数据库、看日志。

接入配置（Claude Code ~/.claude.json 或项目 .mcp.json）：

    {
      "mcpServers": {
        "self-controlled": {
          "command": "python",
          "args": ["C:/gitHub/self-controlled/tools/mcp-self-controlled/server.py"]
        }
      }
    }

可用环境变量覆盖默认值：

    SC_REPO       仓库根目录（默认脚本上两级）
    SC_PG_CONT    数据库容器名（默认 self_postgres）
    SC_BE_CONT    后端容器名（默认 self_backend）
    SC_DB         数据库名（默认 self_controlled）
    SC_PG_USER    数据库用户（默认 admin）

不支持 Docker 时，可设置 SC_PSQL_DSN（如 "host=127.0.0.1 port=5432 dbname=xxx user=xxx password=xxx"），
脚本会改用本机 psql 直连。
"""

import csv
import io
import json
import os
import re
import subprocess
import sys


def _force_utf8():
    """Windows 控制台默认 GBK，必须强制 UTF-8，否则中文会乱码/丢字"""
    for stream in (sys.stdout, sys.stdin, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # py3.7+
        except Exception:  # noqa: BLE001
            pass


_force_utf8()

try:  # Python 3.3+
    from shlex import quote as shquote
except ImportError:  # pragma: no cover
    def shquote(s):
        return "'" + str(s).replace("'", "'\\''") + "'"

SERVER_NAME = "self-controlled"
SERVER_VERSION = "1.0.0"
PROTOCOL_VERSION = "2024-11-05"

REPO = os.environ.get(
    "SC_REPO",
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)
PG_CONT = os.environ.get("SC_PG_CONT", "self_postgres")
BE_CONT = os.environ.get("SC_BE_CONT", "self_backend")
DB_NAME = os.environ.get("SC_DB", "self_controlled")
PG_USER = os.environ.get("SC_PG_USER", "admin")
DSN = os.environ.get("SC_PSQL_DSN", "")

# 远程模式：docker 跑在另一台机器上时，用 SSH 执行
SSH_HOST = os.environ.get("SC_SSH_HOST", "")
SSH_USER = os.environ.get("SC_SSH_USER", "ubuntu")
SSH_KEY = os.environ.get("SC_SSH_KEY", "")
SSH_PORT = os.environ.get("SC_SSH_PORT", "22")
DOCKER = os.environ.get("SC_DOCKER", "sudo docker")

MAX_ROWS = 200
FORBIDDEN = r"^\s*(insert|update|delete|drop|alter|truncate|grant|revoke|create|vacuum|copy)\b"


# ----------------------------------------------------------------- 基础设施
def run(cmd, timeout=60):
    """执行命令，返回 (rc, stdout, stderr)"""
    try:
        p = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=isinstance(cmd, str),
        )
        out, err = p.communicate(timeout=timeout)
        return (
            p.returncode,
            out.decode("utf-8", "replace"),
            err.decode("utf-8", "replace"),
        )
    except Exception as e:  # noqa: BLE001
        return 1, "", "%s: %s" % (type(e).__name__, e)


def psql(sql, csv=True):
    """通过 docker exec psql 或本机 psql 执行 SQL"""
    args = ["-A", "-F", "\t", "-v", "ON_ERROR_STOP=1"]
    if csv:
        args.append("--csv")
    if DSN:
        cmd = ["psql", DSN, "-c", sql] + args
    else:
        cmd = DOCKER.split() + [
            "exec",
            PG_CONT,
            "psql",
            "-U",
            PG_USER,
            "-d",
            DB_NAME,
            "-c",
            sql,
        ] + args
    return run(remote(cmd), timeout=90)


def remote(cmd):
    """SSH_HOST 存在时，把命令包成 ssh 远程执行"""
    if not SSH_HOST:
        return cmd
    inner = " ".join(shquote(c) for c in cmd) if isinstance(cmd, list) else cmd
    ssh = ["ssh", "-p", SSH_PORT, "-o", "StrictHostKeyChecking=no"]
    if SSH_KEY:
        ssh += ["-i", SSH_KEY]
    ssh += ["%s@%s" % (SSH_USER, SSH_HOST), inner]
    return ssh


def parse_csv(text):
    """把 psql --csv 输出解析成二维数组（正确处理引号、逗号、换行）"""
    if not text or not text.strip():
        return []
    return [row for row in csv.reader(io.StringIO(text)) if row]


def read_text(rel):
    path = os.path.join(REPO, rel)
    if not os.path.isfile(path):
        return ""
    with io.open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


# ----------------------------------------------------------------- 工具实现
def tool_project_overview(_args):
    """仓库结构 + 文档索引 + 常用命令"""
    entries = []
    for name in sorted(os.listdir(REPO)):
        p = os.path.join(REPO, name)
        entries.append(name + ("/" if os.path.isdir(p) else ""))
    docs = []
    ref = os.path.join(REPO, "skills", "self-controlled", "reference")
    if os.path.isdir(ref):
        docs = ["skills/self-controlled/reference/" + n for n in sorted(os.listdir(ref))]
    return {
        "repo": REPO,
        "topLevel": entries[:60],
        "skill": "skills/self-controlled/SKILL.md",
        "references": docs,
        "commands": {
            "buildFrontend": "cd frontend && pnpm build:play",
            "deployFrontend": "覆盖 /opt/self-controlled/frontend-dist 后无需重启",
            "rebuildBackend": "docker compose -f docker-compose.server.yml build backend && up -d backend",
            "logs": "docker logs -f --tail=100 %s" % BE_CONT,
            "psql": "docker exec -it %s psql -U %s -d %s" % (PG_CONT, PG_USER, DB_NAME),
            "regenDocs": "python scripts/gen_skill_docs.py",
        },
    }


def tool_list_tables(_args):
    """列出所有表 + 行数"""
    sql = (
        "select c.relname as table, "
        "(select count(*) from information_schema.columns col where col.table_name = c.relname) as cols, "
        "coalesce(obj_description(c.oid), '') as comment "
        "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where c.relkind = 'r' and n.nspname = 'public' order by c.relname"
    )
    rc, out, err = psql(sql)
    if rc != 0:
        return {"error": err.strip()[:400] or "psql 执行失败"}
    rows = parse_csv(out)
    if not rows:
        return {"tables": []}
    header = rows[0]
    tables = [dict(zip(header, r)) for r in rows[1:]]
    return {"count": len(tables), "tables": tables}


def tool_describe_table(args):
    """字段、类型、注释"""
    table = (args or {}).get("table", "").strip()
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", table):
        return {"error": "表名不合法"}
    sql = (
        "select a.attname as name, format_type(a.atttypid, a.atttypmod) as type, "
        "coalesce(col_description(a.attrelid, a.attnum), '') as comment, "
        "case when a.attnotnull then 'NO' else 'YES' end as nullable "
        "from pg_attribute a join pg_class c on c.oid = a.attrelid "
        "join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'public' and c.relname = '%s' and a.attnum > 0 and not a.attisdropped "
        "order by a.attnum" % table
    )
    rc, out, err = psql(sql)
    if rc != 0:
        return {"error": err.strip()[:400]}
    rows = parse_csv(out)
    if not rows:
        return {"table": table, "columns": [], "note": "表不存在或没有字段"}
    header = rows[0]
    return {
        "table": table,
        "columns": [dict(zip(header, r)) for r in rows[1:]],
    }


def tool_query(args):
    """只读 SQL"""
    sql = (args or {}).get("sql", "").strip()
    if not sql:
        return {"error": "sql 不能为空"}
    if re.match(FORBIDDEN, sql, re.I):
        return {"error": "只允许 SELECT / WITH / SHOW / EXPLAIN 查询"}
    limit = int((args or {}).get("limit") or MAX_ROWS)
    rc, out, err = psql(sql)
    if rc != 0:
        return {"error": err.strip()[:600]}
    rows = parse_csv(out)
    if not rows:
        return {"columns": [], "rows": [], "rowCount": 0}
    header = rows[0]
    body = rows[1 : limit + 1]
    return {"columns": header, "rows": body, "rowCount": len(body)}


def tool_api_routes(_args):
    """解析 main.py + router 文件，列出接口"""
    src = read_text("backend/app/main.py")
    out = []
    for m in re.finditer(
        r"app\.include_router\(\s*(\w+)(?:_api)?\.router,\s*prefix=\"([^\"]+)\"", src
    ):
        module, prefix = m.group(1), m.group(2)
        path = os.path.join(REPO, "backend", "app", "api", "v1", module + ".py")
        if not os.path.isfile(path):
            continue
        body = read_text(os.path.join("backend", "app", "api", "v1", module + ".py"))
        for r in re.finditer(r"@router\.(get|post|put|delete|patch)\(\s*[\"']([^\"']*)", body):
            out.append({"method": r.group(1).upper(), "path": prefix + r.group(2)})
    out.sort(key=lambda x: (x["path"], x["method"]))
    return {"count": len(out), "routes": out[:400]}


def tool_tail_logs(args):
    """后端最近日志"""
    n = int((args or {}).get("lines") or 80)
    n = max(10, min(n, 400))
    rc, out, err = run(
        remote(DOCKER.split() + ["logs", "--tail", str(n), BE_CONT]), timeout=60
    )
    if rc != 0 and not out:
        return {"error": (err or "docker logs 失败").strip()[:400]}
    return {"container": BE_CONT, "lines": out[-8000:]}


TOOLS = [
    {
        "name": "project_overview",
        "description": "查看本仓库结构、skill 文档索引与常用命令",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_tables",
        "description": "列出数据库所有表（含字段数与中文注释）",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "describe_table",
        "description": "查询某张表的字段、类型、注释、是否可空",
        "inputSchema": {
            "type": "object",
            "properties": {"table": {"type": "string", "description": "表名"}},
            "required": ["table"],
        },
    },
    {
        "name": "query",
        "description": "执行只读 SQL（SELECT/WITH/SHOW/EXPLAIN），返回列与行",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string"},
                "limit": {"type": "number", "description": "最多返回行数，默认 200"},
            },
            "required": ["sql"],
        },
    },
    {
        "name": "api_routes",
        "description": "列出后端全部接口（方法 + 路径）",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "tail_logs",
        "description": "查看后端容器最近日志",
        "inputSchema": {
            "type": "object",
            "properties": {"lines": {"type": "number", "description": "默认 80"}},
        },
    },
]

HANDLERS = {
    "project_overview": tool_project_overview,
    "list_tables": tool_list_tables,
    "describe_table": tool_describe_table,
    "query": tool_query,
    "api_routes": tool_api_routes,
    "tail_logs": tool_tail_logs,
}


# ----------------------------------------------------------------- JSON-RPC
def send(msg):
    data = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(data))
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def send_jsonl(msg):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(req):
    method = req.get("method")
    rid = req.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "capabilities": {"tools": {}},
            },
        }
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = req.get("params") or {}
        name = params.get("name")
        fn = HANDLERS.get(name)
        if not fn:
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "error": {"code": -32601, "message": "unknown tool: %s" % name},
            }
        try:
            data = fn(params.get("arguments") or {})
            text = json.dumps(data, ensure_ascii=False, indent=2)
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {"content": [{"type": "text", "text": text}]},
            }
        except Exception as e:  # noqa: BLE001
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "isError": True,
                    "content": [
                        {"type": "text", "text": "%s: %s" % (type(e).__name__, e)}
                    ],
                },
            }
    return {
        "jsonrpc": "2.0",
        "id": rid,
        "error": {"code": -32601, "message": "unknown method: %s" % method},
    }


def main_frame():
    """Content-Length 分帧（标准 MCP stdio 传输）"""
    stdin = sys.stdin.buffer
    while True:
        line = stdin.readline()
        if not line:
            break
        if not line.strip():
            continue
        if line.lower().startswith(b"content-length:"):
            n = int(line.split(b":")[1].strip())
            while True:
                h = stdin.readline()
                if h in (b"\r\n", b"\n", b""):
                    break
            body = stdin.read(n)
        else:
            body = line
        try:
            req = json.loads(body.decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            continue
        resp = handle(req)
        if resp is not None:
            send(resp)


def main_jsonl():
    """逐行 JSON（部分客户端用这种模式）"""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        resp = handle(req)
        if resp is not None:
            send_jsonl(resp)


if __name__ == "__main__":
    mode = os.environ.get("SC_TRANSPORT", "frame")
    if mode == "jsonl":
        main_jsonl()
    else:
        main_frame()
