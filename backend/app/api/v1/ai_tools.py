"""AI 助手 → MCP / Skill（站内管理 + 测试）。

设计要点：
1. 工具清单与 `tools/mcp-self-controlled/server.py` 保持一致（9 个），这里用同一份语义实现，
   业务数据一律走已有的数据集/历史查询函数，不重写取数口径。
2. `query_readonly` 在站内默认关闭（`SC_ALLOW_QUERY=1` 才开），开启后也强制：
   单条 SELECT、敏感表/列拒绝、LIMIT 封顶、只读事务。
3. Skill 文档从容器内 `/app/skills`（仓库 `skills/` 目录挂载）读取，可在线浏览与一致性校验。
"""
from __future__ import annotations

import ast
import json
import os
import re
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy import inspect as sa_inspect, text
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import require_perm
from app.models.biz import BizAiTask
from app.models.user import User
from app.utils.response import fail_response, success_response

router = APIRouter()

SKILL_DIR = os.environ.get("SC_SKILL_DIR", "/app/skills")
MAX_ROWS = 200
ROW_CAP = 500

SENSITIVE_TABLES = {
    "ai_provider", "ai_api_key", "ai_config", "ai_key_audit", "ai_conversation",
    "sys_user", "sys_user_role", "sys_role", "sys_permission", "sys_user_permission",
    "biz_conn", "sys_config",
}
SENSITIVE_COL_HINTS = (
    "password", "passwd", "secret", "token", "api_key", "apikey",
    "access_key", "private_key", "credential", "salt",
)
WRITE_WORDS = (
    "insert", "update", "delete", "drop", "alter", "truncate", "create",
    "grant", "revoke", "copy", "vacuum", "reindex", "comment", "call", "do",
)

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "project_overview",
        "title": "项目概览",
        "desc": "库表 / 接口 / 页面的规模与关键约定，做分析前的第一站。",
        "kind": "read",
        "args": [],
        "example": {},
    },
    {
        "name": "list_tables",
        "title": "表清单",
        "args": [],
        "desc": "列出业务表与估算行数（敏感表已隐藏）。",
        "kind": "read",
        "example": {},
    },
    {
        "name": "describe_table",
        "title": "表结构",
        "args": [
            {"name": "table", "type": "string", "required": True, "desc": "表名"},
        ],
        "desc": "字段名 / 类型 / 中文注释 / 是否可空（敏感列已隐藏）。",
        "kind": "read",
        "example": {"table": "biz_daily"},
    },
    {
        "name": "list_datasets",
        "title": "数据集清单",
        "args": [],
        "desc": "7 个内置数据集的 code / 名称 / 字段 / 是否支持时间范围。",
        "kind": "read",
        "example": {},
    },
    {
        "name": "preview_dataset",
        "title": "取数据集样本",
        "args": [
            {"name": "code", "type": "string", "required": True, "desc": "数据集 code"},
            {"name": "start", "type": "string", "desc": "开始日期 YYYY-MM-DD"},
            {"name": "end", "type": "string", "desc": "结束日期 YYYY-MM-DD"},
            {"name": "limit", "type": "number", "desc": "行数，默认 20，最大 200"},
        ],
        "desc": "真实数据 + digest 摘要，口径与 AI 报告 / PPT 生成完全一致。",
        "kind": "read",
        "example": {"code": "daily_by_project", "start": "2026-12-01", "end": "2026-12-31", "limit": 10},
    },
    {
        "name": "report_history",
        "title": "生成历史",
        "args": [
            {"name": "mode", "type": "string", "desc": "report / wecom / ppt，留空为全部"},
            {"name": "limit", "type": "number", "desc": "条数，默认 20"},
        ],
        "desc": "AI 报告 / 企微周报 / PPT 的生成记录（标题、区间、状态、耗时、字数）。",
        "kind": "read",
        "example": {"mode": "ppt", "limit": 10},
    },
    {
        "name": "query_readonly",
        "title": "只读 SQL",
        "args": [
            {"name": "sql", "type": "text", "required": True, "desc": "单条 SELECT"},
            {"name": "limit", "type": "number", "desc": "行数，默认 100，最大 500"},
        ],
        "desc": "兜底能力，默认关闭；开启后仍拒绝写语句与敏感表/列。",
        "kind": "gated",
        "example": {"sql": "select work_date, project, actual_hours from biz_daily order by id desc limit 5"},
    },
    {
        "name": "api_routes",
        "title": "接口清单",
        "args": [],
        "desc": "后端已注册的路由（方法 + 路径），排查接口是否上线时用。",
        "kind": "read",
        "example": {},
    },
    {
        "name": "tail_logs",
        "title": "服务日志",
        "args": [{"name": "lines", "type": "number", "desc": "行数，默认 100"}],
        "desc": "容器日志只能从宿主机读，站内不开放；请用 MCP 客户端接 SSH。",
        "kind": "disabled",
        "example": {"lines": 50},
    },
]

TOOL_MAP = {t["name"]: t for t in TOOLS}


# ---------------------------------------------------------------- 审计
def _audit(db: Session, user: User, name: str, args: Dict[str, Any], ok: bool, ms: int, err: str = "") -> None:
    """把每次工具调用记进 biz_ai_task 之前先保证不污染业务表：只写一条精简记录到日志表。"""
    try:
        db.execute(
            text(
                "insert into biz_ai_task (task_id, user_id, username, mode, kind, format, status, period, title, content, create_time) "
                "values (:tid, :uid, :un, 'mcp', :kind, 'json', :st, '', :title, :content, now())"
            ),
            {
                "tid": "mcp" + str(int(time.time() * 1000))[-24:],
                "uid": getattr(user, "id", None),
                "un": getattr(user, "username", ""),
                "kind": name[:32],
                "st": "done" if ok else "error",
                "title": ("[MCP] " + name)[:240],
                "content": (err or "ok")[:2000],
            },
        )
        db.commit()
    except Exception:
        db.rollback()


# ---------------------------------------------------------------- 各工具实现
def _tables(db: Session) -> List[Dict[str, Any]]:
    rows = db.execute(
        text(
            "select c.relname as name, obj_description(c.oid) as comment, "
            "       greatest(c.reltuples::bigint, 0) as est_rows "
            "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
            "where n.nspname = 'public' and c.relkind = 'r' "
            "order by c.relname"
        )
    ).mappings().all()
    out = []
    for r in rows:
        if r["name"] in SENSITIVE_TABLES or r["name"].startswith("pg_"):
            continue
        out.append({"name": r["name"], "comment": r["comment"] or "", "rows": int(r["est_rows"] or 0)})
    return out


def _columns(db: Session, table: str) -> List[Dict[str, Any]]:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table or ""):
        return []
    if table in SENSITIVE_TABLES:
        return []
    rows = db.execute(
        text(
            "select a.attname as name, format_type(a.atttypid, a.atttypmod) as type, "
            "       col_description(a.attrelid, a.attnum) as comment, a.attnotnull as notnull "
            "from pg_attribute a join pg_class c on c.oid = a.attrelid "
            "join pg_namespace n on n.oid = c.relnamespace "
            "where n.nspname = 'public' and c.relname = :t and a.attnum > 0 and not a.attisdropped "
            "order by a.attnum"
        ),
        {"t": table},
    ).mappings().all()
    out = []
    for r in rows:
        low = r["name"].lower()
        if any(h in low for h in SENSITIVE_COL_HINTS):
            continue
        out.append({
            "name": r["name"], "type": r["type"],
            "comment": r["comment"] or "", "notNull": bool(r["notnull"]),
        })
    return out


def _dataset_list() -> List[Dict[str, Any]]:
    from app.api.v1.dataset import DATASETS

    return [
        {
            "code": code,
            "name": d.get("name", code),
            "desc": d.get("desc", ""),
            "fields": d.get("fields", []),
            "range": bool(d.get("range")),
        }
        for code, d in DATASETS.items()
    ]


def _dataset_preview(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    from app.api.v1.dataset import DATASETS

    code = str(args.get("code") or "").strip()
    if code not in DATASETS:
        raise ValueError("未知数据集：%s（可用：%s）" % (code, "、".join(DATASETS)))
    body: Dict[str, Any] = {}
    if args.get("start"):
        body["start"] = args["start"]
    if args.get("end"):
        body["end"] = args["end"]
    limit = int(args.get("limit") or 20)
    body["limit"] = max(1, min(limit, MAX_ROWS))
    data = DATASETS[code]["fn"](db, user, body)
    rows = data.get("rows") or []
    if len(rows) > body["limit"]:
        data["rows"] = rows[: body["limit"]]
        data["truncated"] = True
    return data


def _history(db: Session, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    mode = str(args.get("mode") or "").strip()
    limit = max(1, min(int(args.get("limit") or 20), 100))
    q = db.query(BizAiTask)
    # 与 AI 报告历史接口保持同一可见范围：仅 admin 用户可看全部，
    # 其他用户始终按 user_id 过滤，不能靠模型提示词约束数据隔离。
    if (getattr(user, "username", "") or "") != "admin":
        q = q.filter(BizAiTask.user_id == user.id)
    if mode:
        q = q.filter(BizAiTask.mode == mode)
    rows = q.order_by(BizAiTask.id.desc()).limit(limit).all()
    return {
        "total": len(rows),
        "items": [
            {
                "taskId": r.task_id,
                "mode": r.mode,
                "kind": r.kind,
                "status": r.status,
                "period": r.period,
                "title": r.title,
                "words": len(r.content or ""),
                "username": r.username,
                "createTime": r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else "",
            }
            for r in rows
        ],
    }


def _query_readonly(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    if os.environ.get("SC_ALLOW_QUERY", "0") != "1":
        raise PermissionError(
            "站内默认关闭「只读 SQL」。确认需要时在 docker-compose 里给 backend 设 SC_ALLOW_QUERY=1，"
            "或改用 preview_dataset / report_history 这类受控工具。"
        )
    sql = str(args.get("sql") or "").strip().rstrip(";")
    limit = max(1, min(int(args.get("limit") or 100), ROW_CAP))
    if not sql:
        raise ValueError("sql 不能为空")
    low = sql.lower()
    if ";" in low:
        raise ValueError("只允许单条语句")
    if not re.match(r"^(select|with)\b", low):
        raise ValueError("只允许 SELECT / WITH 查询")
    for w in WRITE_WORDS:
        if re.search(r"\b%s\b" % w, low):
            raise ValueError("语句里出现写操作关键字：%s" % w)
    for t in SENSITIVE_TABLES:
        if re.search(r"\b%s\b" % re.escape(t), low):
            raise ValueError("拒绝访问敏感表：%s" % t)
    for h in SENSITIVE_COL_HINTS:
        if h in low:
            raise ValueError("拒绝访问敏感列：%s" % h)
    started = time.time()
    db.execute(text("set transaction read only"))
    rows = db.execute(text("select * from (%s) t limit :lim" % sql), {"lim": limit}).mappings().all()
    return {
        "columns": list(rows[0].keys()) if rows else [],
        "rows": [dict(r) for r in rows],
        "count": len(rows),
        "ms": int((time.time() - started) * 1000),
    }


def _api_routes() -> Dict[str, Any]:
    """优先读 skill 里自动生成的 api.md（源码解析结果，最准）。"""
    md = os.path.join(SKILL_DIR, "self-controlled", "reference", "api.md")
    items: List[Dict[str, Any]] = []
    if os.path.isfile(md):
        with open(md, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                m = re.match(r"^\|\s*(GET|POST|PUT|DELETE|PATCH)\s*\|\s*`([^`]+)`", line)
                if m:
                    items.append({"method": m.group(1), "path": m.group(2)})
    if not items:  # 兜底：直接枚举已注册路由
        try:
            from app.main import app

            for r in app.routes:
                path = getattr(r, "path", "")
                if not path.startswith("/api/"):
                    continue
                for m in sorted(getattr(r, "methods", []) or []):
                    if m in ("HEAD", "OPTIONS"):
                        continue
                    items.append({"method": m, "path": path})
        except Exception:  # noqa: BLE001
            items = []
    items.sort(key=lambda x: (x["path"], x["method"]))
    return {"count": len(items), "source": "api.md" if items else "none", "items": items}


def _overview(db: Session) -> Dict[str, Any]:
    tables = _tables(db)
    routes = _api_routes()
    ds = _dataset_list()
    return {
        "tables": len(tables),
        "apiRoutes": routes["count"],
        "datasets": len(ds),
        "mcpTools": len(TOOLS),
        "conventions": [
            "休息行：rest_hours>0 且 content 为空，且项目/类型/难度/紧急度必须 NULL；8 小时 = 1 天。",
            "项目排序统一 project_order_key()：sort_order 为 NULL 或 0 的排最后，再按 sort_order、id。",
            "记录数口径全站统一走 utils/record_scope.py 的 work_record_clause()。",
            "业务数据优先用数据集（preview_dataset），不要手写 SQL 复算工时。",
        ],
        "datasets": [d["code"] for d in ds],
    }


DISPATCH = {
    "project_overview": lambda db, user, a: _overview(db),
    "list_tables": lambda db, user, a: {"count": 0, "items": _tables(db)},
    "describe_table": lambda db, user, a: {
        "table": a.get("table", ""),
        "columns": _columns(db, str(a.get("table") or "")),
    },
    "list_datasets": lambda db, user, a: {"items": _dataset_list()},
    "preview_dataset": lambda db, user, a: _dataset_preview(db, user, a),
    "report_history": lambda db, user, a: _history(db, user, a),
    "query_readonly": lambda db, user, a: _query_readonly(db, a),
    "api_routes": lambda db, user, a: _api_routes(),
    "tail_logs": lambda db, user, a: (_ for _ in ()).throw(
        PermissionError("容器日志需要在宿主机读取：用 MCP 客户端，配置 SC_SSH_HOST / SC_ALLOW_LOGS=1。")
    ),
}


# ---------------------------------------------------------------- 路由：工具
@router.get(
    "/ai-tools/mcp/tools",
    summary="MCP 工具清单（含参数定义与示例）",
    dependencies=[Depends(require_perm("report.tools.view"))],
)
async def mcp_tools(current_user: User = Depends(get_current_user)):
    return success_response(
        {
            "version": "2.0.0",
            "transport": "jsonl",
            "allowQuery": os.environ.get("SC_ALLOW_QUERY", "0") == "1",
            "tools": TOOLS,
        }
    )


@router.post(
    "/ai-tools/mcp/call",
    summary="在站内调用一个 MCP 工具（测试用）",
    dependencies=[Depends(require_perm("report.tools.use"))],
)
async def mcp_call(
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    name = str(body.get("name") or "").strip()
    args = body.get("args") or {}
    if not isinstance(args, dict):
        return fail_response(message="args 必须是对象", code=4000)
    if name not in DISPATCH:
        return fail_response(message="未知工具：%s" % name, code=4004)
    started = time.time()
    try:
        data = DISPATCH[name](db, current_user, args)
        ms = int((time.time() - started) * 1000)
        _audit(db, current_user, name, args, True, ms)
        return success_response(
            {"tool": name, "ms": ms, "result": data, "calledAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        )
    except PermissionError as e:
        db.rollback()
        ms = int((time.time() - started) * 1000)
        _audit(db, current_user, name, args, False, ms, str(e))
        return fail_response(message=str(e), code=4003)
    except Exception as e:  # noqa: BLE001
        db.rollback()
        ms = int((time.time() - started) * 1000)
        msg = "%s: %s" % (type(e).__name__, e)
        _audit(db, current_user, name, args, False, ms, msg)
        return fail_response(message=msg, code=5000)


@router.get(
    "/ai-tools/mcp/calls",
    summary="站内 MCP 调用审计（最近 N 条）",
    dependencies=[Depends(require_perm("report.tools.view"))],
)
async def mcp_calls(
    limit: int = Query(30, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = (
        db.query(BizAiTask)
        .filter(BizAiTask.mode == "mcp")
        .order_by(BizAiTask.id.desc())
        .limit(limit)
        .all()
    )
    return success_response(
        {
            "total": len(rows),
            "items": [
                {
                    "id": r.id,
                    "tool": (r.kind or "").strip(),
                    "status": r.status,
                    "detail": (r.content or "")[:300],
                    "username": r.username,
                    "time": r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else "",
                }
                for r in rows
            ],
        }
    )


# ---------------------------------------------------------------- 路由：Skill
def _skill_files() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not os.path.isdir(SKILL_DIR):
        return out
    for root, _dirs, files in os.walk(SKILL_DIR):
        for f in files:
            if not f.endswith(".md"):
                continue
            p = os.path.join(root, f)
            rel = os.path.relpath(p, SKILL_DIR).replace("\\", "/")
            st = os.stat(p)
            out.append({
                "path": rel,
                "name": f,
                "size": st.st_size,
                "updated": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
    out.sort(key=lambda x: (0 if x["path"].count("/") == 0 else 1, x["path"]))
    return out


@router.get(
    "/ai-tools/skills",
    summary="Skill 文档清单",
    dependencies=[Depends(require_perm("report.tools.view"))],
)
async def skills(current_user: User = Depends(get_current_user)):
    files = _skill_files()
    return success_response(
        {
            "dir": SKILL_DIR,
            "mounted": os.path.isdir(SKILL_DIR),
            "count": len(files),
            "items": files,
        }
    )


@router.get(
    "/ai-tools/skills/content",
    summary="Skill 文档内容",
    dependencies=[Depends(require_perm("report.tools.view"))],
)
async def skill_content(
    path: str = Query(..., description="相对 skills 目录的路径，如 self-controlled/SKILL.md"),
    current_user: User = Depends(get_current_user),
):
    rel = (path or "").replace("\\", "/").lstrip("/")
    if ".." in rel.split("/"):
        return fail_response(message="非法路径", code=4000)
    full = os.path.join(SKILL_DIR, rel)
    if not os.path.isfile(full):
        return fail_response(message="文档不存在：%s" % rel, code=4004)
    with open(full, "r", encoding="utf-8", errors="ignore") as f:
        content = f.read()
    return success_response({"path": rel, "size": len(content.encode("utf-8")), "content": content})


@router.get(
    "/ai-tools/skills/check",
    summary="Skill 与 MCP 工具清单一致性校验",
    dependencies=[Depends(require_perm("report.tools.view"))],
)
async def skill_check(current_user: User = Depends(get_current_user)):
    """核对 reference/mcp-tools.md 是否列全了当前 TOOLS（防止改了工具忘记更新文档）。"""
    problems: List[str] = []
    files = {f["path"]: f for f in _skill_files()}
    overview = "self-controlled/reference/mcp-tools.md"
    if overview not in files:
        problems.append("缺少 %s" % overview)
    else:
        with open(os.path.join(SKILL_DIR, overview), "r", encoding="utf-8", errors="ignore") as f:
            doc = f.read()
        for t in TOOLS:
            if "`%s`" % t["name"] not in doc:
                problems.append("文档缺少工具：%s" % t["name"])
    if "self-controlled/SKILL.md" not in files:
        problems.append("缺少 self-controlled/SKILL.md")
    return success_response(
        {
            "ok": not problems,
            "toolCount": len(TOOLS),
            "docCount": len(files),
            "problems": problems,
            "checkedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    )


# ---------------------------------------------------------------- MCP 协议端点（给 octop 专家等外部 MCP 客户端用）
MCP_KEY = os.environ.get("SC_MCP_KEY", "").strip()


def _mcp_schema(tool: Dict[str, Any]) -> Dict[str, Any]:
    props: Dict[str, Any] = {}
    req: List[str] = []
    for a in tool.get("args") or []:
        props[a["name"]] = {
            "type": "number" if a.get("type") == "number" else "string",
            "description": a.get("desc") or "",
        }
        if a.get("required"):
            req.append(a["name"])
    return {
        "name": tool["name"],
        "description": ("%s：%s" % (tool.get("title") or tool["name"], tool.get("desc") or "")).strip(),
        "inputSchema": {"type": "object", "properties": props, "required": req},
    }


def _mcp_auth(db: Session, request: Request) -> Optional[User]:
    key = (request.headers.get("x-mcp-key") or "").strip()
    if not key:
        auth = (request.headers.get("authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            key = auth[7:].strip()
    if not MCP_KEY or key != MCP_KEY:
        return None
    return db.query(User).order_by(User.id).first()


@router.post("/ai-tools/mcp", summary="MCP 服务端（streamable HTTP / JSON-RPC 2.0）")
async def mcp_rpc(request: Request, db: Session = Depends(get_db)):
    from fastapi.responses import JSONResponse

    user = _mcp_auth(db, request)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, status_code=200)
    reqs = body if isinstance(body, list) else [body]
    out: List[Dict[str, Any]] = []
    for r in reqs:
        if not isinstance(r, dict):
            continue
        mid = r.get("id")
        method = str(r.get("method") or "")
        params = r.get("params") or {}
        if method == "initialize":
            out.append({
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "protocolVersion": params.get("protocolVersion") or "2025-03-26",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "self-controlled", "version": "2.0.0"},
                },
            })
        elif method.startswith("notifications/"):
            continue
        elif method == "ping":
            out.append({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif method == "tools/list":
            out.append({"jsonrpc": "2.0", "id": mid, "result": {"tools": [_mcp_schema(t) for t in TOOLS]}})
        elif method == "tools/call":
            name = str(params.get("name") or "").strip()
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                args = {}
            started = time.time()
            if name not in DISPATCH:
                out.append({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": "未知工具：%s" % name}], "isError": True}})
                continue
            try:
                data = DISPATCH[name](db, user, args)
                ms = int((time.time() - started) * 1000)
                _audit(db, user, name, args, True, ms)
                text = json.dumps(data, ensure_ascii=False, default=str)
                out.append({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text[:60000]}], "isError": False}})
            except PermissionError as e:
                db.rollback()
                ms = int((time.time() - started) * 1000)
                _audit(db, user, name, args, False, ms, str(e))
                out.append({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": str(e)}], "isError": True}})
            except Exception as e:  # noqa: BLE001
                db.rollback()
                ms = int((time.time() - started) * 1000)
                msg = "%s: %s" % (type(e).__name__, e)
                _audit(db, user, name, args, False, ms, msg)
                out.append({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": msg}], "isError": True}})
        else:
            out.append({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "Method not found"}})
    if not out:
        return JSONResponse({}, status_code=202)
    payload: Any = out[0] if isinstance(body, dict) else out
    return JSONResponse(payload)
