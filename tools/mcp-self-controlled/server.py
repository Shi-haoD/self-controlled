# -*- coding: utf-8 -*-
"""self-controlled MCP server（stdio / JSON-RPC 2.0，纯标准库，Python 3.8+）

设计原则（2026-12 评审后重写）：

1. 传输遵循 MCP 规范：stdio 消息按换行分隔（JSONL）。`Content-Length` 分帧
   是 LSP 的约定，不是 MCP；只有显式 `SC_TRANSPORT=frame` 时才启用（兼容旧脚本）。
2. 业务数据一律走应用 API（`/api/v1/dataset/*`、`/api/v1/report/tasks/history`），
   由后端做鉴权、行级数据域与审计；MCP 不持有业务库写权限。
3. 直连数据库的只有元数据（表/字段）与 opt-in 的只读查询；敏感表/列默认拒绝。
4. 每次工具调用写一条 JSONL 审计到 `~/.sc-mcp/audit.jsonl`（不落库）。

接入配置（Claude Code ~/.claude.json 或项目 .mcp.json）：

    {
      "mcpServers": {
        "self-controlled": {
          "command": "python",
          "args": ["C:/gitHub/self-controlled/tools/mcp-self-controlled/server.py"],
          "env": {
            "SC_API_BASE": "http://127.0.0.1:8000",
            "SC_API_TOKEN": "<登录后的 accessToken>"
          }
        }
      }
    }

环境变量：

    SC_REPO         仓库根目录（默认脚本上三级）
    SC_TRANSPORT    jsonl（默认）| frame
    SC_PG_CONT / SC_BE_CONT / SC_DB / SC_PG_USER
    SC_PSQL_DSN     不用 docker 时直连 psql
    SC_SSH_HOST / SC_SSH_USER / SC_SSH_KEY / SC_SSH_PORT / SC_SSH_STRICT
    SC_DOCKER       默认 "sudo docker"
    SC_API_BASE     后端地址（默认 http://127.0.0.1:8000）
    SC_API_TOKEN    访问业务数据工具的 Bearer token（必填才能用 dataset/report 工具）
    SC_ALLOW_QUERY  1 才允许 query_readonly（默认 0：关闭）
    SC_ALLOW_LOGS   1 才允许 tail_logs（默认 0：关闭）
    SC_MAX_ROWS     单次返回行数上限（默认 200，硬上限 500）
    SC_STATEMENT_TIMEOUT_MS  只读查询超时（默认 3000）
    SC_AUDIT_LOG    审计文件路径（默认 ~/.sc-mcp/audit.jsonl）
"""

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request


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
SERVER_VERSION = "2.0.0"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL = "2024-11-05"

REPO = os.environ.get(
    "SC_REPO",
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)
PG_CONT = os.environ.get("SC_PG_CONT", "self_postgres")
BE_CONT = os.environ.get("SC_BE_CONT", "self_backend")
DB_NAME = os.environ.get("SC_DB", "self_controlled")
PG_USER = os.environ.get("SC_PG_USER", "admin")
DSN = os.environ.get("SC_PSQL_DSN", "")

SSH_HOST = os.environ.get("SC_SSH_HOST", "")
SSH_USER = os.environ.get("SC_SSH_USER", "ubuntu")
SSH_KEY = os.environ.get("SC_SSH_KEY", "")
SSH_PORT = os.environ.get("SC_SSH_PORT", "22")
SSH_STRICT = os.environ.get("SC_SSH_STRICT", "0") == "1"
DOCKER = os.environ.get("SC_DOCKER", "sudo docker")

API_BASE = (os.environ.get("SC_API_BASE") or "http://127.0.0.1:8000").rstrip("/")
API_TOKEN = os.environ.get("SC_API_TOKEN", "")
ALLOW_QUERY = os.environ.get("SC_ALLOW_QUERY", "0") == "1"
ALLOW_LOGS = os.environ.get("SC_ALLOW_LOGS", "0") == "1"
MAX_ROWS = min(int(os.environ.get("SC_MAX_ROWS") or 200), 500)
STATEMENT_TIMEOUT_MS = int(os.environ.get("SC_STATEMENT_TIMEOUT_MS") or 3000)
AUDIT_LOG = os.environ.get(
    "SC_AUDIT_LOG", os.path.join(os.path.expanduser("~"), ".sc-mcp", "audit.jsonl")
)

# 只读面：敏感表与敏感列默认拒绝（不是"查到再脱敏"）
SENSITIVE_TABLES = {
    "ai_api_key",
    "ai_config",
    "ai_key_audit",
    "ai_provider",
    "biz_conn",
    "sys_user",
    "sys_user_role",
}
SENSITIVE_COLUMNS = (
    "api_key",
    "key_encrypted",
    "password",
    "secret",
    "token",
    "email",
    "phone",
)
# 只读查询里出现即拒绝的关键字（含会写盘/执行命令/改会话状态的函数与子句）
DENY_WORDS = (
    "insert",
    "update",
    "delete",
    "drop",
    "alter",
    "truncate",
    "create",
    "grant",
    "revoke",
    "copy",
    "call",
    "vacuum",
    "reindex",
    "comment",
    "into",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "lo_import",
    "lo_export",
    "pg_sleep",
    "set_config",
    "dblink",
    "pg_terminate",
    "pg_cancel",
    "pg_reload",
    "pg_rotate",
    "for update",
    "for share",
    "for key share",
    "for no key update",
)
DENY_RE = re.compile(r"(\b(?:%s)\b)" % "|".join(w.replace(" ", r"\s+") for w in DENY_WORDS), re.I)
SAFE_START = re.compile(r"^\s*(select|with)\b", re.I)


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


def psql(sql, prelude=None):
    """通过 docker exec psql 或本机 psql 执行单条 SQL（prelude 为会话级 SET）"""
    args = ["-A", "-F", "\t", "-v", "ON_ERROR_STOP=1", "--csv"]
    if DSN:
        cmd = ["psql", DSN]
    else:
        cmd = DOCKER.split() + [
            "exec",
            PG_CONT,
            "psql",
            "-U",
            PG_USER,
            "-d",
            DB_NAME,
        ]
    if prelude:
        for stmt in prelude:
            cmd += ["-c", stmt]
    cmd += ["-c", sql] + args
    return run(remote(cmd), timeout=90)


def remote(cmd):
    """SSH_HOST 存在时，把命令包成 ssh 远程执行"""
    if not SSH_HOST:
        return cmd
    inner = " ".join(shquote(c) for c in cmd) if isinstance(cmd, list) else cmd
    host_key = "yes" if SSH_STRICT else "accept-new"
    ssh = ["ssh", "-p", SSH_PORT, "-o", "StrictHostKeyChecking=%s" % host_key]
    if SSH_KEY:
        ssh += ["-i", SSH_KEY]
    ssh += ["%s@%s" % (SSH_USER, SSH_HOST), inner]
    return ssh


def parse_csv(text):
    """把 psql --csv 输出解析成二维数组"""
    import csv

    if not text or not text.strip():
        return []
    return [row for row in csv.reader(io.StringIO(text)) if row]


def read_text(rel):
    path = os.path.join(REPO, rel)
    if not os.path.isfile(path):
        return ""
    with io.open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def audit(tool, args, ok, rows=None, ms=None, note=""):
    """JSONL 审计：只记参数摘要，不记 SQL 字面量与结果内容"""
    try:
        digest = hashlib.sha1(
            json.dumps(args or {}, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:12]
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "tool": tool,
            "args": digest,
            "ok": bool(ok),
            "rows": rows,
            "ms": ms,
            "note": note[:120],
        }
        os.makedirs(os.path.dirname(AUDIT_LOG), exist_ok=True)
        with io.open(AUDIT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


# ----------------------------------------------------------------- 只读守卫
def _strip_sql_noise(sql):
    """去掉注释，便于做关键字判定（字符串内的内容保持原样由调用方负责）"""
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    sql = re.sub(r"--[^\n]*", " ", sql)
    return sql


def guard_sql(sql, cap):
    """返回 (ok, wrapped_sql_or_error)"""
    raw = (sql or "").strip()
    if not raw:
        return False, "sql 不能为空"
    body = _strip_sql_noise(raw).strip()
    if body.endswith(";"):
        body = body[:-1].rstrip()
    if ";" in body:
        return False, "只允许单条语句（检测到 ';'）"
    if not SAFE_START.match(body):
        return False, "只允许 SELECT / WITH 查询"
    hit = DENY_RE.search(body)
    if hit:
        return False, "包含被禁止的关键字：%s" % hit.group(1)
    low = body.lower()
    for t in SENSITIVE_TABLES:
        if re.search(r"\b%s\b" % re.escape(t), low):
            return False, "敏感表不允许直接查询：%s" % t
    for c in SENSITIVE_COLUMNS:
        if re.search(r"\b%s\b" % re.escape(c), low):
            return False, "敏感列不允许查询：%s" % c
    if "information_schema" in low or low.startswith("select current_setting"):
        pass  # 元数据查询允许
    wrapped = "select * from (\n%s\n) as _q limit %d" % (body, cap + 1)
    return True, wrapped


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
            "checkDocs": "python scripts/gen_skill_docs.py --check",
        },
    }


def tool_list_tables(_args):
    """列出业务表（行数为估算值）+ 中文注释；敏感表不出现在结果里"""
    sql = (
        "select c.relname as table, "
        "greatest(c.reltuples::bigint, 0) as est_rows, "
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
    tables = [t for t in tables if t.get("table") not in SENSITIVE_TABLES]
    return {
        "count": len(tables),
        "note": "est_rows 为 pg_class.reltuples 估算值，非精确 count；敏感表已隐藏",
        "tables": tables,
    }


def tool_describe_table(args):
    """字段、类型、注释、可空；敏感列隐藏"""
    table = (args or {}).get("table", "").strip()
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", table):
        return {"error": "表名不合法"}
    if table in SENSITIVE_TABLES:
        return {"error": "敏感表不允许查看：%s" % table}
    sql = (
        "select a.attname as name, format_type(a.atttypid, a.atttypmod) as type, "
        "coalesce(col_description(a.attrelid, a.attnum), '') as comment, "
        "case when a.attnotnull then 'NO' else 'YES' end as nullable "
        "from pg_attribute a join pg_class c on c.oid = a.attrelid "
        "join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'public' and c.relname = %s and a.attnum > 0 and not a.attisdropped "
        "order by a.attnum"
    )
    sql = sql % ("'" + table.replace("'", "''") + "'")
    rc, out, err = psql(sql)
    if rc != 0:
        return {"error": err.strip()[:400]}
    rows = parse_csv(out)
    if not rows:
        return {"table": table, "columns": [], "note": "表不存在或没有字段"}
    header = rows[0]
    cols = [dict(zip(header, r)) for r in rows[1:]]
    hidden = [c for c in cols if any(s in (c.get("name") or "").lower() for s in SENSITIVE_COLUMNS)]
    cols = [c for c in cols if c not in hidden]
    return {
        "table": table,
        "columns": cols,
        "hiddenColumns": [c.get("name") for c in hidden],
    }


def tool_query_readonly(args):
    """opt-in 的只读 SQL（默认关闭）：单语句 + 关键字黑名单 + 敏感表列拒绝 + 行数封顶"""
    if not ALLOW_QUERY:
        return {
            "error": "query_readonly 默认关闭。业务取数请用 preview_dataset；"
            "确需直连 SQL 时在 MCP env 里设 SC_ALLOW_QUERY=1 并配只读库角色"
        }
    sql = (args or {}).get("sql", "")
    want = int((args or {}).get("limit") or MAX_ROWS)
    cap = max(1, min(want, MAX_ROWS))
    ok, wrapped = guard_sql(sql, cap)
    if not ok:
        return {"error": wrapped}
    rc, out, err = psql(wrapped, prelude=["SET statement_timeout = %d" % STATEMENT_TIMEOUT_MS])
    if rc != 0:
        return {"error": err.strip()[:600]}
    rows = parse_csv(out)
    if not rows:
        return {"columns": [], "rows": [], "rowCount": 0, "truncated": False}
    header = rows[0]
    body = rows[1:]
    truncated = len(body) > cap
    body = body[:cap]
    return {"columns": header, "rows": body, "rowCount": len(body), "truncated": truncated}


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


def _api(method, path, payload=None, timeout=30):
    """调用应用 API（业务数据唯一入口：鉴权、数据域、审计都在后端）"""
    if not API_TOKEN:
        return {"error": "未配置 SC_API_TOKEN，业务数据工具不可用（在 MCP env 里填登录后的 accessToken）"}
    url = API_BASE + path
    data = None
    headers = {"Authorization": "Bearer " + API_TOKEN, "Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:400]
        return {"error": "HTTP %s: %s" % (e.code, body)}
    except Exception as e:  # noqa: BLE001
        return {"error": "%s: %s" % (type(e).__name__, e)}
    try:
        return json.loads(body)
    except ValueError:
        return {"error": "响应不是 JSON：%s" % body[:200]}


def tool_list_datasets(_args):
    """列出后端内置数据集（口径由后端 DATASETS 定义）"""
    res = _api("GET", "/api/v1/dataset/list")
    if isinstance(res, dict) and res.get("code") not in (0, None) and res.get("error") is None:
        if res.get("code") != 0:
            return {"error": res.get("message") or "接口返回错误"}
    return res


def tool_preview_dataset(args):
    """按数据集取数（走 /api/v1/dataset/preview，权限与数据域由后端负责）"""
    code = (args or {}).get("code", "").strip()
    if not code:
        return {"error": "code 不能为空（先调 list_datasets）"}
    limit = int((args or {}).get("limit") or MAX_ROWS)
    limit = max(1, min(limit, MAX_ROWS))
    payload = {
        "code": code,
        "start": (args or {}).get("start") or None,
        "end": (args or {}).get("end") or None,
        "year": (args or {}).get("year") or None,
        "onlyOpen": bool((args or {}).get("onlyOpen")),
        "limit": limit,
    }
    res = _api("POST", "/api/v1/dataset/preview", payload, timeout=60)
    if isinstance(res, dict) and res.get("error"):
        return res
    if isinstance(res, dict) and res.get("code") not in (0, None):
        return {"error": res.get("message") or "业务错误", "code": res.get("code")}
    return res


def tool_report_history(args):
    """AI 报告/企微/PPT 的历史任务（只返回元数据，不含正文）"""
    params = []
    mode = (args or {}).get("mode")
    if mode:
        params.append("mode=%s" % urllib.request.quote(str(mode)))
    limit = max(1, min(int((args or {}).get("limit") or 20), 50))
    params.append("limit=%d" % limit)
    qs = ("?" + "&".join(params)) if params else ""
    res = _api("GET", "/api/v1/report/tasks/history" + qs)
    if isinstance(res, dict) and res.get("error"):
        return res
    if isinstance(res, dict) and res.get("code") not in (0, None):
        return {"error": res.get("message") or "业务错误", "code": res.get("code")}
    return res


def _mask(text):
    text = re.sub(r"(sk-[A-Za-z0-9_\-]{6})[A-Za-z0-9_\-]+", r"\1***", text)
    text = re.sub(r"(ark-[0-9a-f]{6})[0-9a-f\-]+", r"\1***", text)
    text = re.sub(r"(?i)(password|passwd|secret|token|authorization)(\s*[=:]\s*)\S+", r"\1\2***", text)
    text = re.sub(r"(?i)bearer\s+[A-Za-z0-9._\-]+", "Bearer ***", text)
    return text


def tool_tail_logs(args):
    """后端最近日志（默认关闭；开启后仍做密钥脱敏）"""
    if not ALLOW_LOGS:
        return {"error": "tail_logs 默认关闭，需要时在 MCP env 里设 SC_ALLOW_LOGS=1"}
    n = int((args or {}).get("lines") or 80)
    n = max(10, min(n, 200))
    rc, out, err = run(remote(DOCKER.split() + ["logs", "--tail", str(n), BE_CONT]), timeout=60)
    if rc != 0 and not out:
        return {"error": (err or "docker logs 失败").strip()[:400]}
    return {"container": BE_CONT, "lines": _mask(out[-8000:])}


HANDLERS = {
    "project_overview": tool_project_overview,
    "list_tables": tool_list_tables,
    "describe_table": tool_describe_table,
    "query_readonly": tool_query_readonly,
    "api_routes": tool_api_routes,
    "list_datasets": tool_list_datasets,
    "preview_dataset": tool_preview_dataset,
    "report_history": tool_report_history,
    "tail_logs": tool_tail_logs,
}

TOOLS = [
    {
        "name": "project_overview",
        "description": "仓库结构、skill 文档索引与常用命令",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_tables",
        "description": "列出业务表（est_rows 为估算值）与中文注释；敏感表已隐藏",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "describe_table",
        "description": "查询某张业务表的字段、类型、注释、可空；敏感列已隐藏",
        "inputSchema": {
            "type": "object",
            "properties": {"table": {"type": "string", "description": "表名，如 biz_daily"}},
            "required": ["table"],
        },
    },
    {
        "name": "list_datasets",
        "description": "列出后端内置数据集（7 个：日报明细/按项目/按月/台账/计划/问题/项目看板），口径以后端为准",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "preview_dataset",
        "description": "按数据集取数（走应用 API，权限与数据域由后端负责）。写周报/月报、看工时统计时优先用这个而不是自由 SQL",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "数据集 code：daily_work|daily_by_project|daily_by_month|ledger|plan|issue|project",
                },
                "start": {"type": "string", "description": "开始日期 YYYY-MM-DD"},
                "end": {"type": "string", "description": "结束日期 YYYY-MM-DD"},
                "year": {"type": "integer", "description": "年份（部分数据集使用）"},
                "onlyOpen": {"type": "boolean", "description": "只看未关闭（台账/问题）"},
                "limit": {"type": "integer", "description": "行数上限，默认 200，最大 500"},
            },
            "required": ["code"],
        },
    },
    {
        "name": "report_history",
        "description": "AI 报告 / 企微周报 / PPT 生成的历史任务元数据（状态、耗时、字数），不含正文",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "description": "weekly|monthly|yearly|述职|wecom|ppt"},
                "limit": {"type": "integer", "description": "条数，默认 20，最大 50"},
            },
        },
    },
    {
        "name": "query_readonly",
        "description": "【默认关闭，仅供本地开发者】单条只读 SQL；需要 SC_ALLOW_QUERY=1 + 只读库角色。业务取数请用 preview_dataset",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "单条 SELECT / WITH 语句"},
                "limit": {"type": "integer", "description": "行数上限，默认 200，最大 500"},
            },
            "required": ["sql"],
        },
    },
    {
        "name": "api_routes",
        "description": "解析后端路由（method + path）",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "tail_logs",
        "description": "【默认关闭】后端容器最近日志，开启后仍会脱敏 key/token",
        "inputSchema": {
            "type": "object",
            "properties": {"lines": {"type": "integer", "description": "行数，默认 80，最大 200"}},
        },
    },
]


# ----------------------------------------------------------------- JSON-RPC
def _log(msg):
    sys.stderr.write("[mcp] %s\n" % msg)
    sys.stderr.flush()


def handle(req):
    method = req.get("method")
    rid = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        want = params.get("protocolVersion")
        proto = want if want in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": (
                    "优先用 list_datasets + preview_dataset 取业务数据（口径与数据域由后端负责）；"
                    "query_readonly 默认关闭，只给本地开发者；敏感表/列不可见。"
                ),
            },
        }

    if method in ("notifications/initialized", "initialized"):
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        fn = HANDLERS.get(name)
        if not fn:
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": "未知工具：%s" % name}],
                },
            }
        t0 = time.time()
        try:
            out = fn(args)
        except Exception as e:  # noqa: BLE001
            out = {"error": "%s: %s" % (type(e).__name__, e)}
        ms = int((time.time() - t0) * 1000)
        is_err = isinstance(out, dict) and out.get("error")
        rows = None
        if isinstance(out, dict):
            rows = out.get("rowCount") or out.get("count")
        audit(name, args, not is_err, rows=rows, ms=ms, note=(out.get("error") if is_err else ""))
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "isError": bool(is_err),
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(out, ensure_ascii=False)[:120000],
                    }
                ],
            },
        }

    if method in ("resources/list", "prompts/list"):
        key = "resources" if method.startswith("resources") else "prompts"
        return {"jsonrpc": "2.0", "id": rid, "result": {key: []}}

    if rid is None:  # 通知类
        return None
    return {
        "jsonrpc": "2.0",
        "id": rid,
        "error": {"code": -32601, "message": "Method not found: %s" % method},
    }


def send_jsonl(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def send_frame(obj):
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    sys.stdout.buffer.flush()


def main_jsonl(send):
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        resp = handle(req)
        if resp is not None:
            send(resp)


def main_frame():
    stream = sys.stdin.buffer
    while True:
        header = {}
        while True:
            raw = stream.readline()
            if not raw:
                return
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                break
            if ":" in line:
                k, v = line.split(":", 1)
                header[k.strip().lower()] = v.strip()
        length = int(header.get("content-length") or 0)
        if length <= 0:
            continue
        body = stream.read(length)
        try:
            req = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            send_frame({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        resp = handle(req)
        if resp is not None:
            send_frame(resp)


def main():
    mode = (os.environ.get("SC_TRANSPORT") or "jsonl").lower()
    _log("start %s v%s transport=%s allow_query=%s allow_logs=%s"
         % (SERVER_NAME, SERVER_VERSION, mode, ALLOW_QUERY, ALLOW_LOGS))
    if mode == "frame":
        main_frame()
    else:
        main_jsonl(send_jsonl)


if __name__ == "__main__":
    main()
