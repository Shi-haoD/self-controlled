"""自定义大屏 / 报表 API。

只读查询、配置校验、乐观锁版本与 AI 草稿流都在本模块完成。
AI 永远先生成待确认草稿，用户显式点击「应用」后才会写入 BizScreen。
"""
from __future__ import annotations

import logging
import math
import re
import time
from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.v1.connmeta import FORBIDDEN, SAFE_SQL, _cell, _open
from app.api.v1.custom import BizConn
from app.core import ai_client
from app.core.deps import get_current_user, get_db
from app.core.perms import get_user_permissions, is_superuser
from app.models.ai import AiUsage
from app.models.biz import AiScreenDraft, BizScreen, BizScreenRevision
from app.models.system import Menu
from app.models.user import User
from app.services.ai_prompt_preview import PreviewError, consume_preview, create_preview
from app.services.ai_provider_catalog import (
    ProviderUnavailableError,
    provider_model_names,
    resolve_provider,
)
from app.services.screen_ai import (
    SCREEN_AI_TIMEOUT_SECONDS,
    ai_warnings,
    build_messages,
    collect_connection_schema,
    messages_view,
)
from app.services.screen_spec import (
    AiResultError,
    SpecValidationError,
    apply_ai_patch,
    diff_meta,
    diff_specs,
    ensure_valid_spec,
    parse_ai_result,
    spec_hash,
    sql_policy_error,
)
from app.utils.response import fail_response, success_response

logger = logging.getLogger(__name__)
router = APIRouter()
MAX_WIDGETS = 80
MAX_ROWS = 2000
MAX_COLUMNS = 60
MAX_CELL_CHARS = 2000
MAX_TOTAL_CHARS = 400_000
QUERY_TIMEOUT_MS = 5000
AI_PREVIEW_MAX_WIDGETS = 30
AI_PREVIEW_BUDGET_SECONDS = 2.0
AI_PREVIEW_ROW_LIMIT = 20
AI_DRAFT_TTL_SECONDS = 1800


# ---------------------------------------------------------------------------
# 基础辅助：归属 / 权限 / 序列化
# ---------------------------------------------------------------------------

def _kind_of(r: BizScreen) -> str:
    return "report" if r.kind == "report" else "screen"


def _deny() -> Dict[str, Any]:
    return fail_response(message="无权限操作该页面", code=4030)


def _owner_id(db: Session, sid: int) -> Optional[int]:
    row = (
        db.query(BizScreenRevision.created_by)
        .filter(
            BizScreenRevision.screen_id == sid,
            BizScreenRevision.created_by.isnot(None),
        )
        .order_by(BizScreenRevision.version.asc())
        .first()
    )
    return row[0] if row else None


def _version_of(db: Session, sid: int) -> int:
    value = db.query(func.max(BizScreenRevision.version)).filter(
        BizScreenRevision.screen_id == sid
    ).scalar()
    return int(value or 0)


def _version_map(db: Session, ids: List[int]) -> Dict[int, int]:
    if not ids:
        return {}
    rows = (
        db.query(BizScreenRevision.screen_id, func.max(BizScreenRevision.version))
        .filter(BizScreenRevision.screen_id.in_(ids))
        .group_by(BizScreenRevision.screen_id)
        .all()
    )
    return {int(sid): int(ver or 0) for sid, ver in rows}


def _owner_map(db: Session, ids: List[int]) -> Dict[int, int]:
    if not ids:
        return {}
    rows = (
        db.query(
            BizScreenRevision.screen_id,
            BizScreenRevision.created_by,
            BizScreenRevision.version,
        )
        .filter(
            BizScreenRevision.screen_id.in_(ids),
            BizScreenRevision.created_by.isnot(None),
        )
        .order_by(BizScreenRevision.screen_id, BizScreenRevision.version)
        .all()
    )
    out: Dict[int, int] = {}
    for sid, uid, _ver in rows:
        out.setdefault(int(sid), int(uid))
    return out


def _can(
    db: Session,
    user: User,
    r: BizScreen,
    action: str,
    *,
    admin: Optional[bool] = None,
    perms: Optional[set] = None,
    owner: Any = ...,
) -> bool:
    """按 kind + action 判断权限；管理员放行，普通用户还必须满足归属条件。

    owner 为 None 代表无归属的历史数据（兼容共享）。已有归属后仅创建者本人可操作。
    """
    if admin is None:
        admin = bool(is_superuser(user, db))
    if admin:
        return True
    if perms is None:
        perms = set(get_user_permissions(db, user))
    if f"custom.{_kind_of(r)}.{action}" not in perms:
        return False
    if owner is ...:
        owner = _owner_id(db, r.id)
    return owner is None or owner == user.id


def _require_screen(
    db: Session,
    user: User,
    sid: int,
    action: str,
    *,
    lock: bool = False,
) -> Tuple[Optional[BizScreen], Optional[Dict[str, Any]]]:
    q = db.query(BizScreen).filter(BizScreen.id == sid)
    if lock:
        q = q.with_for_update()
    r = q.first()
    if not r:
        return None, fail_response(message="记录不存在", code=4004)
    if not _can(db, user, r, action):
        return None, _deny()
    return r, None


def _screen_data(
    r: BizScreen,
    *,
    version: int,
    owner: Optional[int],
    can_edit: bool,
) -> Dict[str, Any]:
    return {
        "id": r.id,
        "name": r.name,
        "kind": _kind_of(r),
        "conn_id": r.conn_id,
        "spec": r.spec or {},
        "width": r.width,
        "height": r.height,
        "status": r.status,
        "sort_order": r.sort_order,
        "menu_id": r.menu_id,
        "remark": r.remark,
        "update_time": r.update_time,
        "create_time": r.create_time,
        "version": version,
        "owner_id": owner,
        "canEdit": can_edit,
    }


def _data(r: BizScreen, db: Session, user: User) -> Dict[str, Any]:
    admin = bool(is_superuser(user, db))
    perms = set(get_user_permissions(db, user))
    owner = _owner_id(db, r.id)
    version = _version_of(db, r.id)
    can_edit = admin or (
        f"custom.{_kind_of(r)}.update" in perms and (owner is None or owner == user.id)
    )
    return _screen_data(r, version=version, owner=owner, can_edit=can_edit)


def _fmt_dt(value: Any) -> Optional[str]:
    if not value:
        return None
    try:
        return value.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:  # noqa: BLE001
        return str(value)


def _as_optional_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("not int")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("not int")
    return int(value)


def _expected_from_body(
    body: Dict[str, Any], *, required: bool = False
) -> Tuple[Optional[int], Optional[Dict[str, Any]]]:
    raw = body.get("expectedVersion")
    if raw is None:
        if required:
            return None, fail_response(message="缺少 expectedVersion，请刷新页面后重试", code=4000)
        return None, None
    try:
        value = _as_optional_int(raw)
    except (TypeError, ValueError):
        value = None
    if value is None or value < 0:
        return None, fail_response(message="expectedVersion 必须是非负整数", code=4000)
    return value, None


# ---------------------------------------------------------------------------
# 版本快照
# ---------------------------------------------------------------------------

def _make_revision(
    r: BizScreen,
    version: int,
    source: str,
    summary: Optional[str],
    created_by: Optional[int],
) -> BizScreenRevision:
    return BizScreenRevision(
        screen_id=r.id,
        version=version,
        name=r.name,
        kind=_kind_of(r),
        conn_id=r.conn_id,
        spec=deepcopy(r.spec or {}),
        width=r.width,
        height=r.height,
        status=r.status,
        sort_order=r.sort_order,
        remark=r.remark,
        source=source,
        summary=(summary or "")[:500] or None,
        created_by=created_by,
    )


def _ensure_baseline(db: Session, r: BizScreen, current: int) -> int:
    """历史数据无任何版本时，在首次写入前补建 v1；v1 不归属任何人。"""
    if current > 0:
        return current
    db.add(
        _make_revision(
            r,
            1,
            "manual",
            "历史版本（首次保存时补建）",
            None,
        )
    )
    db.flush()
    return 1


def _bump_revision(
    db: Session,
    r: BizScreen,
    current: int,
    source: str,
    summary: Optional[str],
    created_by: Optional[int],
) -> int:
    current = _ensure_baseline(db, r, current)
    new_version = current + 1
    db.add(_make_revision(r, new_version, source, summary, created_by))
    return new_version


def _revision_data(
    rev: BizScreenRevision, names: Optional[Dict[int, str]] = None
) -> Dict[str, Any]:
    spec = rev.spec if isinstance(rev.spec, dict) else {}
    widgets = spec.get("widgets") if isinstance(spec.get("widgets"), list) else []
    return {
        "id": rev.id,
        "version": rev.version,
        "name": rev.name,
        "kind": rev.kind or "screen",
        "width": rev.width,
        "height": rev.height,
        "source": rev.source,
        "summary": rev.summary,
        "createdBy": rev.created_by,
        "createdByName": (names or {}).get(rev.created_by) if rev.created_by else None,
        "createdAt": _fmt_dt(rev.create_time),
        "widgetCount": len(widgets),
    }


# ---------------------------------------------------------------------------
# 只读 SQL：权限策略 / 单句 / 只读事务 / 超时 / 行与单元格上限
# ---------------------------------------------------------------------------

def _check_sql(sql: str) -> Optional[str]:
    """兼容旧内部函数名；真正的规则集中在 screen_spec.sql_policy_error。"""
    return sql_policy_error(sql)


class _QueryGuardError(Exception):
    pass


def _coerce_limit(value: Any, default: int = 500) -> int:
    try:
        n = int(value if value not in (None, "") else default)
    except (TypeError, ValueError):
        n = default
    return max(1, min(n, MAX_ROWS))


def _query_error(exc: Exception, elapsed_ms: int) -> Dict[str, Any]:
    code = getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None)
    num = None
    try:
        if exc.args and isinstance(exc.args[0], int):
            num = exc.args[0]
    except Exception:  # noqa: BLE001
        num = None
    text = str(exc).lower()
    if (
        code == "57014"
        or num in (3024, 1317)
        or "statement timeout" in text
        or "max_execution_time" in text
        or "canceling statement" in text
    ):
        message, error_code = "查询超时，请优化 SQL 或缩小范围后重试", "timeout"
    elif code in ("42501",) or num in (1044, 1045, 1142, 1143, 1227, 1148, 1149):
        message, error_code = "当前数据库账号无权访问该对象", "permission"
    elif code in ("42P01", "42703") or num in (1054, 1146):
        message, error_code = "查询的数据表或字段不存在，请检查 SQL", "not_found"
    elif code == "42601" or num == 1064:
        message, error_code = "SQL 语法错误，请检查语句", "syntax"
    else:
        message, error_code = "查询失败，请检查 SQL、表名和字段名", "failed"
    return {
        "columns": [],
        "rows": [],
        "rowCount": 0,
        "elapsedMs": elapsed_ms,
        "error": message,
        "errorCode": error_code,
        "truncated": False,
    }


def _safe_cell(value: Any) -> Any:
    try:
        cv = _cell(value)
    except Exception:  # noqa: BLE001
        cv = "<无法展示>"
    if isinstance(cv, float) and not math.isfinite(cv):
        cv = str(cv)
    if cv is None or isinstance(cv, (bool, int, float)):
        return cv
    if not isinstance(cv, str):
        try:
            cv = str(cv)
        except Exception:  # noqa: BLE001
            cv = "<无法展示>"
    if len(cv) > MAX_CELL_CHARS:
        cv = cv[:MAX_CELL_CHARS] + "…"
    return cv


def _run(
    conn: BizConn,
    sql: str,
    limit: int = 500,
    *,
    timeout_ms: int = QUERY_TIMEOUT_MS,
) -> Dict[str, Any]:
    """在独立只读事务中执行单条 SQL，限制时间、行数、列数和单元格宽度。

    返回的 error 是中文通用文案，不回传数据库原始异常（可能包含主机、表名或 SQL 片段）。
    """
    started = time.perf_counter()
    raw_sql = str(sql or "").strip()
    clean = raw_sql[:-1].strip() if raw_sql.endswith(";") else raw_sql
    policy_error = sql_policy_error(clean)
    if policy_error:
        return {
            "columns": [],
            "rows": [],
            "rowCount": 0,
            "elapsedMs": 0,
            "error": policy_error,
            "errorCode": "policy",
            "truncated": False,
        }
    row_limit = max(1, min(int(limit or 500), MAX_ROWS))
    ms = max(50, min(int(timeout_ms or QUERY_TIMEOUT_MS), 60_000))
    real = None
    cur = None
    try:
        kind, real = _open(conn)
        cur = real.cursor()
        if kind == "postgres":
            try:
                real.read_only = True
            except Exception:  # noqa: BLE001
                pass
            cur.execute("SET LOCAL statement_timeout = %d" % ms)
        elif kind == "mysql":
            try:
                cur.execute("SET SESSION max_execution_time = %d" % ms)
            except Exception:  # noqa: BLE001
                # MariaDB 等旧版本不认识该变量；仍以只读事务兜底。
                try:
                    real.rollback()
                except Exception:  # noqa: BLE001
                    pass
            cur.execute("START TRANSACTION READ ONLY")
        else:
            raise _QueryGuardError("暂不支持该数据库类型的试跑")
        cur.execute(clean)
        columns: List[str] = []
        rows: List[List[Any]] = []
        truncated = False
        if cur.description:
            columns = [str(d[0]) for d in cur.description]
            if len(columns) > MAX_COLUMNS:
                raise _QueryGuardError(f"查询返回列过多（最多 {MAX_COLUMNS} 列）")
            fetched = cur.fetchmany(row_limit + 1)
            if len(fetched) > row_limit:
                truncated = True
                fetched = fetched[:row_limit]
            total_chars = 0
            for row in fetched:
                if len(row) > MAX_COLUMNS:
                    raise _QueryGuardError(f"查询返回列过多（最多 {MAX_COLUMNS} 列）")
                cells = [_safe_cell(v) for v in row]
                total_chars += sum(len(str(v)) + 2 for v in cells)
                if total_chars > MAX_TOTAL_CHARS:
                    truncated = True
                    break
                rows.append(cells)
        return {
            "columns": columns,
            "rows": rows,
            "rowCount": len(rows),
            "elapsedMs": int((time.perf_counter() - started) * 1000),
            "truncated": truncated,
        }
    except _QueryGuardError as exc:
        return {
            "columns": [],
            "rows": [],
            "rowCount": 0,
            "elapsedMs": int((time.perf_counter() - started) * 1000),
            "error": str(exc),
            "errorCode": "limit",
            "truncated": True,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("screen SQL 执行失败：%s", exc.__class__.__name__)
        return _query_error(exc, int((time.perf_counter() - started) * 1000))
    finally:
        try:
            if cur is not None:
                cur.close()
        except Exception:  # noqa: BLE001
            pass
        if real is not None:
            try:
                real.rollback()
            except Exception:  # noqa: BLE001
                pass
            try:
                real.close()
            except Exception:  # noqa: BLE001
                pass


def _conn_of(db: Session, conn_id: Any) -> Optional[BizConn]:
    try:
        return db.query(BizConn).get(int(conn_id))
    except Exception:  # noqa: BLE001
        return None


_PARAM_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_\-\u4e00-\u9fa5]{1,80})\s*\}\}")
_PARAM_NUMBER_RE = re.compile(r"^[+-]?\d{1,20}(?:\.\d{1,10})?$")
_PARAM_TEXT_STRIP_RE = re.compile(r"[^0-9A-Za-z_\-\u4e00-\u9fa5 .:/%]")


def _safe_param_text(value: Any) -> str:
    """引号内文本参数只保留无害字符，无法闭合字符串或改变语句结构。"""
    return _PARAM_TEXT_STRIP_RE.sub("", str(value).strip())[:120]


def _render_param_sql(sql: str, overrides: Dict[str, Any]) -> str:
    """在安全上下文中替换占位符。

    数字可直接出现在单引号外；文本只能出现在 SQL 单引号字符串内部，并移除
    引号、反斜杠、注释符等可能改变语句结构的字符。未知占位符或类型不匹配时
    保留原样，让数据库报告 SQL 错误，而不是把用户输入拼接成 SQL 片段。
    """
    values: Dict[str, str] = {}
    for key, value in list((overrides or {}).items())[:30]:
        k = str(key)
        if _PARAM_PLACEHOLDER_RE.fullmatch("{{" + k + "}}"):
            values[k] = str(value)
    if not values or "{{" not in sql:
        return sql

    out: List[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        # 注释内不替换参数。
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end < 0 else end + 1
            out.append(sql[i:end])
            i = end
            continue
        if sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            end = n if end < 0 else end + 2
            out.append(sql[i:end])
            i = end
            continue
        # 单引号字符串里只允许经过过滤的文本参数。'' 是 SQL 的标准转义。
        if ch == "'":
            out.append(ch)
            i += 1
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        out.append("''")
                        i += 2
                        continue
                    out.append("'")
                    i += 1
                    break
                m = _PARAM_PLACEHOLDER_RE.match(sql, i)
                if m and m.group(1) in values:
                    out.append(_safe_param_text(values[m.group(1)]))
                    i = m.end()
                    continue
                out.append(sql[i])
                i += 1
            continue
        # 双引号标识符和 PostgreSQL dollar-quoted 字符串都不接受用户值。
        if ch == '"':
            out.append(ch)
            i += 1
            while i < n:
                out.append(sql[i])
                if sql[i] == '"':
                    if i + 1 < n and sql[i + 1] == '"':
                        out.append(sql[i + 1])
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if ch == "$":
            tag = re.match(r"\$[A-Za-z0-9_]*\$", sql[i:])
            if tag:
                end = sql.find(tag.group(0), i + len(tag.group(0)))
                end = n if end < 0 else end + len(tag.group(0))
                out.append(sql[i:end])
                i = end
                continue
        m = _PARAM_PLACEHOLDER_RE.match(sql, i)
        if m:
            key = m.group(1)
            value = values.get(key)
            if value is not None and _PARAM_NUMBER_RE.fullmatch(value.strip()):
                out.append(value.strip())
                i = m.end()
                continue
            out.append(m.group(0))
            i = m.end()
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _render_spec(
    db: Session,
    r: BizScreen,
    spec: Dict[str, Any],
    *,
    overrides: Optional[Dict[str, Any]] = None,
    limit_cap: Optional[int] = None,
    max_widgets: Optional[int] = None,
    budget_seconds: Optional[float] = None,
) -> Tuple[Dict[str, Any], List[str], bool]:
    """渲染整页组件。可选用预算用于 AI 候选配置试跑。"""
    widgets = spec.get("widgets") if isinstance(spec, dict) else []
    if not isinstance(widgets, list):
        widgets = []
    out: Dict[str, Any] = {}
    warnings: List[str] = []
    conn_cache: Dict[int, Optional[BizConn]] = {}
    deadline = time.perf_counter() + budget_seconds if budget_seconds else None
    attempted = 0
    budget_hit = False
    for w in widgets:
        if not isinstance(w, dict):
            continue
        wid = str(w.get("id") or "")
        if not wid:
            continue
        sql = _render_param_sql(str(w.get("sql") or ""), overrides or {})
        if not sql.strip():
            out[wid] = {"columns": [], "rows": [], "skip": True}
            continue
        if max_widgets is not None and attempted >= max_widgets:
            budget_hit = True
            out[wid] = {
                "columns": [],
                "rows": [],
                "rowCount": 0,
                "skipped": True,
                "error": f"超出 AI 试跑组件数上限（{max_widgets} 个）",
                "errorCode": "budget",
            }
            continue
        if deadline is not None and time.perf_counter() >= deadline:
            budget_hit = True
            out[wid] = {
                "columns": [],
                "rows": [],
                "rowCount": 0,
                "skipped": True,
                "error": "超出 AI 试跑总时长（2 秒）",
                "errorCode": "budget",
            }
            continue
        cid = w.get("conn_id") or r.conn_id
        try:
            cid_i = int(cid)
        except Exception:  # noqa: BLE001
            out[wid] = {
                "columns": [],
                "rows": [],
                "rowCount": 0,
                "error": "组件未配置数据连接",
                "errorCode": "conn",
            }
            continue
        if cid_i not in conn_cache:
            conn_cache[cid_i] = _conn_of(db, cid_i)
        conn = conn_cache[cid_i]
        if not conn:
            out[wid] = {
                "columns": [],
                "rows": [],
                "rowCount": 0,
                "error": "数据连接不存在",
                "errorCode": "conn",
            }
            continue
        widget_limit = _coerce_limit(w.get("limit"), 500)
        if limit_cap is not None:
            widget_limit = min(widget_limit, max(1, limit_cap))
        timeout_ms = QUERY_TIMEOUT_MS
        if deadline is not None:
            remaining_ms = int((deadline - time.perf_counter()) * 1000)
            if remaining_ms <= 0:
                budget_hit = True
                out[wid] = {
                    "columns": [],
                    "rows": [],
                    "rowCount": 0,
                    "skipped": True,
                    "error": "超出 AI 试跑总时长（2 秒）",
                    "errorCode": "budget",
                }
                continue
            timeout_ms = max(50, min(timeout_ms, remaining_ms))
        attempted += 1
        out[wid] = _run(conn, sql, widget_limit, timeout_ms=timeout_ms)
    if budget_hit:
        warnings.append("AI 试跑有组件超出预算，已跳过；应用后请以正式预览为准。")
    if limit_cap is not None:
        warnings.append(f"AI 试跑每个组件最多返回 {limit_cap} 行样例。")
    return out, warnings, budget_hit


def _filter_option_lists(
    db: Session,
    r: BizScreen,
    spec: Dict[str, Any],
    overrides: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, List[str]], bool]:
    """读取保存的筛选器候选项 SQL，返回每个筛选器组件的去重选项。

    只允许执行页面配置里已经保存的 filterOptionsSql；展示页查看者不能借此
    提交任意 SQL。查询仍走只读事务、超时与行数限制。
    """
    options: Dict[str, List[str]] = {}
    failed = False
    widgets = spec.get("widgets") if isinstance(spec, dict) else []
    if not isinstance(widgets, list):
        return options, failed
    for w in widgets:
        if not isinstance(w, dict) or w.get("type") != "filter" or w.get("hidden"):
            continue
        if w.get("filterControl") == "input" or not str(w.get("filterOptionsSql") or "").strip():
            continue
        wid = str(w.get("id") or "")
        if not wid:
            continue
        conn = _conn_of(db, w.get("conn_id") or r.conn_id)
        if not conn:
            failed = True
            options[wid] = []
            continue
        sql = _render_param_sql(str(w.get("filterOptionsSql") or ""), overrides or {})
        res = _run(conn, sql, 500)
        if res.get("error"):
            failed = True
            options[wid] = []
            continue
        values: List[str] = []
        seen = set()
        for row in res.get("rows") or []:
            if not row or row[0] is None:
                continue
            value = str(row[0])[:500]
            if value and value not in seen:
                seen.add(value)
                values.append(value)
        options[wid] = values
    return options, failed


def _collect_conn_ids(r: BizScreen, spec: Dict[str, Any]) -> List[int]:
    ids: List[int] = []
    if r.conn_id is not None:
        try:
            ids.append(int(r.conn_id))
        except Exception:  # noqa: BLE001
            pass
    widgets = spec.get("widgets") if isinstance(spec, dict) else []
    if isinstance(widgets, list):
        for w in widgets:
            if not isinstance(w, dict):
                continue
            try:
                if w.get("conn_id") is not None and int(w["conn_id"]) not in ids:
                    ids.append(int(w["conn_id"]))
            except Exception:  # noqa: BLE001
                continue
    return ids


# ---------------------------------------------------------------------------
# 基础 CRUD
# ---------------------------------------------------------------------------

@router.get("/custom/screens", summary="大屏/报表列表")
def list_screens(
    kind: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    admin = bool(is_superuser(current_user, db))
    perms = set(get_user_permissions(db, current_user))
    wanted = [k for k in ("screen", "report") if admin or f"custom.{k}.view" in perms]
    if kind in ("screen", "report"):
        if kind not in wanted:
            return _deny()
        wanted = [kind]
    if not wanted:
        return _deny()
    rows = (
        db.query(BizScreen)
        .filter(BizScreen.kind.in_(wanted))
        .order_by(BizScreen.sort_order, BizScreen.id)
        .all()
    )
    ids = [r.id for r in rows]
    owners = _owner_map(db, ids)
    versions = _version_map(db, ids)
    out: List[Dict[str, Any]] = []
    for r in rows:
        owner = owners.get(r.id)
        # 兜底：历史数据 kind 为空时也按 screen.view 判断
        code = f"custom.{_kind_of(r)}.view"
        if not admin and (code not in perms or (owner is not None and owner != current_user.id)):
            continue
        can_edit = admin or (
            f"custom.{_kind_of(r)}.update" in perms
            and (owner is None or owner == current_user.id)
        )
        out.append(
            _screen_data(
                r,
                version=versions.get(r.id, 0),
                owner=owner,
                can_edit=can_edit,
            )
        )
    return success_response(data=out)


@router.get("/custom/screens/{sid}", summary="大屏/报表详情")
def get_screen(
    sid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r, err = _require_screen(db, current_user, sid, "view")
    if err:
        return err
    return success_response(data=_data(r, db, current_user))


@router.post("/custom/screens", summary="新增大屏/报表")
def create_screen(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    kind = body.get("kind") or "screen"
    if kind not in ("screen", "report"):
        return fail_response(message="kind 只能是 screen 或 report", code=4000)
    admin = bool(is_superuser(current_user, db))
    perms = set(get_user_permissions(db, current_user))
    if not admin and f"custom.{kind}.create" not in perms:
        return _deny()
    name = str(body.get("name") or "").strip()
    if not name:
        return fail_response(message="名称不能为空", code=4000)
    spec = body.get("spec") or {}
    try:
        ensure_valid_spec(spec)
    except SpecValidationError as exc:
        return fail_response(message=str(exc), code=4000)
    width_default = 1920 if kind == "screen" else 1200
    height_default = 1080 if kind == "screen" else 900
    try:
        width = int(body.get("width") or width_default)
        height = int(body.get("height") or height_default)
        sort_order = int(body.get("sort_order") or 0)
        conn_id = _as_optional_int(body.get("conn_id"))
    except (TypeError, ValueError):
        return fail_response(message="宽高、排序和 conn_id 必须是整数", code=4000)
    if not (100 <= width <= 20000 and 100 <= height <= 20000):
        return fail_response(message="画布宽高必须在 100 到 20000 之间", code=4000)
    remark = body.get("remark")
    if remark is not None:
        remark = str(remark)
        if len(remark) > 2000:
            return fail_response(message="备注不能超过 2000 字", code=4000)
    r = BizScreen(
        name=name[:100],
        kind=kind,
        conn_id=conn_id,
        spec=spec,
        width=width,
        height=height,
        status=1 if body.get("status") in (None, 1, True, "1") else 0,
        sort_order=sort_order,
        remark=remark,
    )
    db.add(r)
    db.flush()
    # 初始版本：从第一版起就有归属，后续用户只能改自己的页面
    db.add(_make_revision(r, 1, "manual", "初始版本", current_user.id))
    db.commit()
    db.refresh(r)
    return success_response(data=_data(r, db, current_user), message="已创建")


@router.put("/custom/screens/{sid}", summary="修改大屏/报表（可选 expectedVersion 乐观锁）")
def update_screen(
    sid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r, err = _require_screen(db, current_user, sid, "update", lock=True)
    if err:
        return err
    expected, exp_err = _expected_from_body(body, required=False)
    if exp_err:
        return exp_err
    current = _version_of(db, sid)
    if expected is not None and current != expected:
        return fail_response(
            message=f"页面已被更新（当前版本 v{current}），请刷新后重试",
            code=4009,
        )

    admin = bool(is_superuser(current_user, db))
    perms = set(get_user_permissions(db, current_user))
    old_kind = _kind_of(r)
    new_kind = old_kind
    updates: Dict[str, Any] = {}
    if "kind" in body:
        raw_kind = body.get("kind")
        if raw_kind not in ("screen", "report"):
            return fail_response(message="kind 只能是 screen 或 report", code=4000)
        new_kind = raw_kind
        if new_kind != old_kind and not admin and f"custom.{new_kind}.update" not in perms:
            return _deny()
    if "name" in body:
        name = str(body.get("name") or "").strip()
        if not name:
            return fail_response(message="名称不能为空", code=4000)
        updates["name"] = name[:100]
    if new_kind != old_kind:
        updates["kind"] = new_kind
    if "conn_id" in body:
        try:
            updates["conn_id"] = _as_optional_int(body.get("conn_id"))
        except (TypeError, ValueError):
            return fail_response(message="conn_id 必须是整数或 null", code=4000)
    if "spec" in body:
        spec = body.get("spec") or {}
        try:
            ensure_valid_spec(spec)
        except SpecValidationError as exc:
            return fail_response(message=str(exc), code=4000)
        updates["spec"] = spec
    for field, label in (("width", "宽度"), ("height", "高度")):
        if field in body:
            try:
                value = int(body.get(field))
            except (TypeError, ValueError):
                return fail_response(message=f"{label}必须是整数", code=4000)
            if not 100 <= value <= 20000:
                return fail_response(message=f"{label}必须在 100 到 20000 之间", code=4000)
            updates[field] = value
    if "status" in body:
        updates["status"] = 1 if body.get("status") in (1, True, "1") else 0
    if "sort_order" in body:
        try:
            updates["sort_order"] = int(body.get("sort_order") or 0)
        except (TypeError, ValueError):
            return fail_response(message="sort_order 必须是整数", code=4000)
    if "remark" in body:
        remark = body.get("remark")
        if remark is not None:
            remark = str(remark)
            if len(remark) > 2000:
                return fail_response(message="备注不能超过 2000 字", code=4000)
        updates["remark"] = remark

    # basline 与手动版本都放在同一事务；提交成功前不改真实页面
    current = _ensure_baseline(db, r, current)
    for key, value in updates.items():
        setattr(r, key, value)
    r.update_time = datetime.now()
    new_version = current + 1
    db.add(
        _make_revision(
            r,
            new_version,
            "manual",
            "手动保存",
            current_user.id,
        )
    )
    db.commit()
    db.refresh(r)
    return success_response(data=_data(r, db, current_user), message="已保存")


@router.delete("/custom/screens/{sid}", summary="删除大屏/报表")
def delete_screen(
    sid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r, err = _require_screen(db, current_user, sid, "delete", lock=True)
    if err:
        return err
    if r.menu_id:
        m = db.query(Menu).get(r.menu_id)
        if m:
            db.delete(m)
    db.query(BizScreenRevision).filter(BizScreenRevision.screen_id == sid).delete(
        synchronize_session=False
    )
    db.query(AiScreenDraft).filter(AiScreenDraft.screen_id == sid).delete(
        synchronize_session=False
    )
    db.delete(r)
    db.commit()
    return success_response(message="已删除（关联菜单、版本和 AI 草稿已清理）")


@router.post("/custom/screens/run", summary="编辑器中试跑一条组件 SQL")
def run_widget_sql(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    admin = bool(is_superuser(current_user, db))
    perms = set(get_user_permissions(db, current_user))
    # 编辑器试跑可以任意挑选连接与 SQL，属于写权限的延伸，不能仅凭查看权限调用。
    if not admin and not (
        "custom.screen.update" in perms or "custom.report.update" in perms
    ):
        return _deny()
    conn = _conn_of(db, body.get("conn_id"))
    if not conn:
        return fail_response(message="请先在组件里选择数据连接", code=4004)
    res = _run(conn, str(body.get("sql") or ""), _coerce_limit(body.get("limit"), 200))
    if res.get("error"):
        return fail_response(message=res["error"], code=4001)
    return success_response(data=res, message=f"返回 {res.get('rowCount', 0)} 行")


@router.post("/custom/screens/{sid}/preview", summary="渲染整页数据（每个组件按自己的 SQL 取数）")
def preview_screen(
    sid: int,
    body: Optional[Dict[str, Any]] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r, err = _require_screen(db, current_user, sid, "view")
    if err:
        return err
    body = body or {}
    overrides: Dict[str, Any] = body.get("params") or {}
    out, warnings, _ = _render_spec(
        db, r, r.spec or {}, overrides=overrides
    )
    filter_options, options_failed = _filter_option_lists(
        db, r, r.spec or {}, overrides=overrides
    )
    if options_failed:
        warnings.append("部分筛选候选值读取失败，请检查筛选器的候选值 SQL。")
    return success_response(
        data={
            "widgets": out,
            "filterOptions": filter_options,
            "renderedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
            "warnings": warnings,
        }
    )


@router.get("/custom/screens/menus/parents", summary="可挂载的父级菜单（读 sys_menu）")
def mount_parents(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    admin = bool(is_superuser(current_user, db))
    perms = set(get_user_permissions(db, current_user))
    if not admin and not (
        "custom.screen.view" in perms or "custom.report.view" in perms
    ):
        return _deny()
    rows = db.query(Menu).order_by(Menu.sort_order, Menu.id).all()
    by_id = {m.id: m for m in rows}

    def path_of(m: Menu) -> str:
        segs = [m.name or ""]
        pid = m.pid
        guard = 0
        while pid and pid in by_id and guard < 6:
            parent = by_id[pid]
            segs.insert(0, parent.name or "")
            pid = parent.pid
            guard += 1
        return " / ".join([s for s in segs if s])

    options = [
        {
            "id": m.id,
            "pid": m.pid,
            "name": m.name,
            "path": m.path,
            "type": m.type,
            "status": m.status,
            "label": path_of(m),
        }
        for m in rows
        if (m.type or "menu") in ("catalog", "menu")
    ]
    return success_response(data=options)


@router.get("/custom/screens-mounted", summary="已挂到菜单的大屏/报表（前端注入侧边栏用）")
def mounted_screens(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    admin = bool(is_superuser(current_user, db))
    perms = set(get_user_permissions(db, current_user))
    rows = (
        db.query(BizScreen)
        .filter(BizScreen.menu_id.isnot(None), BizScreen.status == 1)
        .order_by(BizScreen.sort_order, BizScreen.id)
        .all()
    )
    ids = [r.id for r in rows]
    owners = _owner_map(db, ids)
    out = []
    for r in rows:
        owner = owners.get(r.id)
        if not admin:
            code = f"custom.{_kind_of(r)}.view"
            if code not in perms:
                continue
            if owner is not None and owner != current_user.id:
                continue
        m = db.query(Menu).get(r.menu_id) if r.menu_id else None
        if not m or m.status != 1:
            continue
        out.append(
            {
                "id": r.id,
                "title": m.name or r.name,
                "icon": m.icon or "lucide:layout-dashboard",
                "pid": m.pid,
                "pid_path": None,
                "path": m.path or f"/custom/view/{r.id}",
                "sort_order": m.sort_order or 99,
                "kind": _kind_of(r),
            }
        )
    return success_response(data=out)


@router.post("/custom/screens/{sid}/mount", summary="挂载到左侧菜单（读/写 sys_menu）")
def mount_screen(
    sid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r, err = _require_screen(db, current_user, sid, "update", lock=True)
    if err:
        return err
    pid = body.get("pid")
    try:
        pid = _as_optional_int(pid) if pid not in ("", 0, "0") else None
    except (TypeError, ValueError):
        return fail_response(message="父级菜单 ID 不正确", code=4000)
    if pid and not db.query(Menu).get(pid):
        return fail_response(message="父级菜单不存在", code=4004)
    title = (str(body.get("title") or r.name or "未命名"))[:100]
    icon = body.get("icon") or None
    try:
        sort_order = int(body.get("sort_order") or 99)
    except (TypeError, ValueError):
        return fail_response(message="排序必须是整数", code=4000)
    path = f"/custom/view/{r.id}"
    component = "/custom/view/index"
    menu = db.query(Menu).get(r.menu_id) if r.menu_id else None
    if not menu:
        menu = Menu(
            pid=pid,
            name=title,
            path=path,
            component=component,
            icon=icon,
            type="menu",
            status=1,
            sort_order=sort_order,
            meta={"title": title, "hideInTab": False},
        )
        db.add(menu)
        db.flush()
        r.menu_id = menu.id
    else:
        menu.pid = pid
        menu.name = title
        menu.path = path
        menu.component = component
        menu.icon = icon
        menu.status = 1
        menu.sort_order = sort_order
        meta = dict(menu.meta or {})
        meta["title"] = title
        menu.meta = meta
    db.commit()
    return success_response(
        data={"menu_id": menu.id, "path": path, "pid": pid}, message="已挂到菜单"
    )


@router.delete("/custom/screens/{sid}/mount", summary="从菜单上摘下来")
def unmount_screen(
    sid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r, err = _require_screen(db, current_user, sid, "update", lock=True)
    if err:
        return err
    if r.menu_id:
        m = db.query(Menu).get(r.menu_id)
        if m:
            db.delete(m)
        r.menu_id = None
        db.commit()
    return success_response(message="已从菜单移除")


# ---------------------------------------------------------------------------
# 版本历史 / 回滚
# ---------------------------------------------------------------------------

@router.get("/custom/screens/{sid}/revisions", summary="页面版本历史")
def list_screen_revisions(
    sid: int,
    limit: int = 30,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r, err = _require_screen(db, current_user, sid, "view")
    if err:
        return err
    current = _version_of(db, sid)
    q = db.query(BizScreenRevision).filter(BizScreenRevision.screen_id == sid)
    total = q.count()
    since = max(1, min(int(limit or 30), 100))
    revs = q.order_by(BizScreenRevision.version.desc()).limit(since).all()
    uids = {rev.created_by for rev in revs if rev.created_by}
    names = {}
    if uids:
        for u in db.query(User).filter(User.id.in_(uids)).all():
            names[u.id] = u.real_name or u.username
    return success_response(
        data={
            "currentVersion": current,
            "total": total,
            "items": [_revision_data(rev, names) for rev in revs],
        }
    )


@router.post(
    "/custom/screens/{sid}/revisions/{rev}/restore",
    summary="回滚到指定版本（生成新版本，不删除历史）",
)
def restore_screen_revision(
    sid: int,
    rev: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r, err = _require_screen(db, current_user, sid, "update", lock=True)
    if err:
        return err
    expected, exp_err = _expected_from_body(body, required=True)
    if exp_err:
        return exp_err
    current = _version_of(db, sid)
    if expected != current:
        return fail_response(
            message=f"页面已被更新（当前版本 v{current}），请刷新后再回滚",
            code=4009,
        )
    target = (
        db.query(BizScreenRevision)
        .filter(
            BizScreenRevision.screen_id == sid,
            BizScreenRevision.version == rev,
        )
        .first()
    )
    if not target:
        return fail_response(message="版本不存在", code=4004)
    if target.version == current:
        return fail_response(message="当前已经是该版本，无需回滚", code=4009)
    admin = bool(is_superuser(current_user, db))
    perms = set(get_user_permissions(db, current_user))
    target_kind = "report" if target.kind == "report" else "screen"
    if not admin and f"custom.{target_kind}.update" not in perms:
        return _deny()
    current = _ensure_baseline(db, r, current)
    r.name = (target.name or r.name or "未命名")[:100]
    r.kind = target_kind
    r.conn_id = target.conn_id
    r.spec = deepcopy(target.spec or {})
    r.width = target.width or r.width or 1920
    r.height = target.height or r.height or 1080
    r.status = target.status if target.status is not None else r.status
    r.sort_order = target.sort_order if target.sort_order is not None else r.sort_order
    r.remark = target.remark
    r.update_time = datetime.now()
    new_version = current + 1
    db.add(
        _make_revision(
            r,
            new_version,
            "rollback",
            f"回滚到 v{target.version}（{target.summary or '历史版本'}）",
            current_user.id,
        )
    )
    db.commit()
    db.refresh(r)
    return success_response(data=_data(r, db, current_user), message="已回滚到该版本")


# ---------------------------------------------------------------------------
# AI 调整：preview -> draft -> apply（弃稿）
# ---------------------------------------------------------------------------

def _draft_data(d: AiScreenDraft) -> Dict[str, Any]:
    return {
        "draftId": d.draft_id,
        "screenId": d.screen_id,
        "baseVersion": d.base_version,
        "instruction": d.instruction,
        "summary": d.summary,
        "providerId": d.provider_id,
        "providerName": d.provider_name,
        "model": d.model,
        "candidateName": d.candidate_name,
        "candidateRemark": d.candidate_remark,
        "candidateSpec": d.candidate_spec or {},
        "diff": d.diff or [],
        "metaDiff": d.meta_diff or [],
        "validation": d.validation or {"ok": True, "warnings": []},
        "previewData": d.preview_data or {},
        "status": d.status,
        "appliedVersion": d.applied_version,
        "expiresAt": _fmt_dt(d.expires_at),
        "expiresAtEpoch": int(d.expires_at.timestamp()) if d.expires_at else None,
        "createdAt": _fmt_dt(d.create_time),
    }


def _usage_int(usage: Dict[str, Any], key: str) -> int:
    try:
        return int(usage.get(key) or 0)
    except Exception:  # noqa: BLE001
        return 0


def _new_usage(
    *,
    user_id: int,
    provider_id: Optional[int],
    provider_name: str,
    model: str,
    usage: Optional[Dict[str, Any]],
    latency_ms: int,
    status: str,
    error_msg: Optional[str] = None,
) -> AiUsage:
    usage = usage or {}
    prompt_tokens = _usage_int(usage, "prompt_tokens")
    completion_tokens = _usage_int(usage, "completion_tokens")
    return AiUsage(
        user_id=user_id,
        provider_id=provider_id,
        provider_name=(provider_name or "")[:100],
        model=(model or "")[:100],
        scene="screen_ai",
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=_usage_int(usage, "total_tokens") or prompt_tokens + completion_tokens,
        latency_ms=int(max(0, latency_ms)),
        status=status,
        error_msg=(error_msg or "")[:500] or None,
    )


@router.post("/custom/screens/{sid}/ai/preview", summary="预览 AI 调整提示词（不发送模型）")
def preview_screen_ai(
    sid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r, err = _require_screen(db, current_user, sid, "update")
    if err:
        return err
    instruction = str(body.get("instruction") or "").strip()
    if not instruction:
        return fail_response(message="请描述你想如何调整当前页面", code=4000)
    if len(instruction) > 2000:
        return fail_response(message="调整要求不能超过 2000 字", code=4000)
    spec = r.spec or {}
    try:
        ensure_valid_spec(spec)
    except SpecValidationError as exc:
        return fail_response(message=str(exc), code=4000)

    provider_id = body.get("providerId")
    if provider_id in ("", None):
        provider_id = None
    else:
        try:
            provider_id = _as_optional_int(provider_id)
        except (TypeError, ValueError):
            return fail_response(message="服务商 ID 不正确", code=4003)
    try:
        provider = resolve_provider(db, provider_id)
    except ProviderUnavailableError as exc:
        return fail_response(message=str(exc), code=4003)
    except Exception:  # noqa: BLE001
        logger.warning("AI 服务商解析失败")
        return fail_response(message="AI 服务商不可用，请到系统设置中检查", code=4003)
    if not provider:
        return fail_response(message="尚未配置可用的 AI 服务商", code=4002)
    model = str(body.get("model") or provider.model or "").strip()
    try:
        models = list(provider_model_names(provider))
    except Exception:  # noqa: BLE001
        models = []
    if not model or model not in models:
        return fail_response(message="所选模型不在该服务商可用模型列表内", code=4003)

    version = _version_of(db, sid)
    hash_value = spec_hash(spec)
    conn_ids = _collect_conn_ids(r, spec)
    try:
        schema_context, schema_warnings = collect_connection_schema(db, conn_ids)
    except Exception:  # noqa: BLE001
        schema_context, schema_warnings = [], ["读取数据表元数据失败；AI 仍可调整版式与标题。"]
    try:
        messages = build_messages(r, spec, version, instruction, schema_context)
    except SpecValidationError as exc:
        return fail_response(message=str(exc), code=4000)
    params = {"temperature": 0.2, "max_tokens": 4096}
    warnings = list(ai_warnings(spec)) + list(schema_warnings or [])
    view = {
        "mode": "screen_ai",
        "screenId": sid,
        "baseVersion": version,
        "specHash": hash_value,
        "instruction": instruction,
        "providerId": provider.id,
        "providerName": provider.name,
        "model": model,
        "resolvedModel": model,
        "messages": messages_view(messages),
        "messageCount": len(messages),
        "totalChars": sum(len(str(m.get("content") or "")) for m in messages),
        "params": params,
        "tools": [],
        "allowedToolNames": [],
        "toolCount": 0,
        "limits": {"timeoutSeconds": SCREEN_AI_TIMEOUT_SECONDS},
        "warnings": warnings,
    }
    snapshot = {
        "screenId": sid,
        "baseVersion": version,
        "specHash": hash_value,
        "name": r.name,
        "remark": r.remark,
        "kind": _kind_of(r),
        "spec": spec,
        "instruction": instruction,
        "providerId": provider.id,
        "providerName": provider.name,
        "model": model,
        "messages": messages,
        "params": params,
    }
    try:
        preview = create_preview(db, current_user, "screen_ai", snapshot, view)
    except PreviewError as exc:
        return fail_response(message=exc.message, code=exc.code)
    return success_response(
        data=preview,
        message="请确认将发送给 AI 的内容，确认后才会调用模型生成草稿",
    )


@router.post("/custom/screens/{sid}/ai/draft", summary="确认提示词并生成 AI 页面调整草稿（不落库）")
async def draft_screen_ai(
    sid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r, err = _require_screen(db, current_user, sid, "update")
    if err:
        return err
    preview_id = str(body.get("previewId") or "")
    preview_hash = str(body.get("previewHash") or "")
    if not preview_id or not preview_hash:
        return fail_response(message="请先预览并确认提示词", code=4009)
    user_id = current_user.id
    try:
        snapshot = consume_preview(db, current_user, preview_id, preview_hash, "screen_ai")
    except PreviewError as exc:
        return fail_response(message=exc.message, code=exc.code)

    if not isinstance(snapshot, dict) or snapshot.get("screenId") != sid:
        return fail_response(message="本次预览不属于当前页面，请重新预览", code=4009)
    base_version = int(snapshot.get("baseVersion") or 0)
    if _version_of(db, sid) != base_version:
        return fail_response(message="页面在确认过程中已更新，请重新预览提示词", code=4009)
    current_spec = r.spec or {}
    if spec_hash(current_spec) != snapshot.get("specHash"):
        return fail_response(message="页面配置已变化，请重新预览提示词", code=4009)

    try:
        provider = resolve_provider(db, snapshot.get("providerId"))
    except ProviderUnavailableError as exc:
        return fail_response(message=str(exc), code=4003)
    except Exception:  # noqa: BLE001
        return fail_response(message="AI 服务商已不可用，请重新预览", code=4003)
    if not provider:
        return fail_response(message="尚未配置可用的 AI 服务商", code=4002)
    model = str(snapshot.get("model") or provider.model or "").strip()
    try:
        models = list(provider_model_names(provider))
    except Exception:  # noqa: BLE001
        models = []
    if model not in models:
        return fail_response(message="所选模型已不可用，请重新预览", code=4003)
    messages = snapshot.get("messages") or []
    params = snapshot.get("params") or {"temperature": 0.2, "max_tokens": 4096}
    if not isinstance(messages, list) or not messages:
        return fail_response(message="本次预览缺少提示词，请重新预览", code=4009)

    started = time.perf_counter()
    try:
        result = await ai_client.call_chat(
            provider,
            model,
            messages,
            params,
            timeout=float(SCREEN_AI_TIMEOUT_SECONDS),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("screen AI call_chat 失败：%s", exc.__class__.__name__)
        db.add(
            _new_usage(
                user_id=user_id,
                provider_id=provider.id,
                provider_name=provider.name,
                model=model,
                usage=None,
                latency_ms=int((time.perf_counter() - started) * 1000),
                status="error",
                error_msg="AI 服务调用失败",
            )
        )
        db.commit()
        return fail_response(message="AI 服务调用失败，请稍后重试", code=4001)
    latency_ms = int((time.perf_counter() - started) * 1000)
    result = result or {}
    usage = result.get("usage") if isinstance(result, dict) else {}
    text = result.get("text") if isinstance(result, dict) else ""
    try:
        parsed = parse_ai_result(text or "")
    except AiResultError as exc:
        db.add(
            _new_usage(
                user_id=user_id,
                provider_id=provider.id,
                provider_name=provider.name,
                model=model,
                usage=usage,
                latency_ms=latency_ms,
                status="error",
                error_msg=str(exc)[:200],
            )
        )
        db.commit()
        return fail_response(message=str(exc), code=4001)

    try:
        candidate_name, candidate_remark, candidate_spec = apply_ai_patch(
            current_spec, r.name, r.remark, parsed
        )
    except SpecValidationError as exc:
        db.add(
            _new_usage(
                user_id=user_id,
                provider_id=provider.id,
                provider_name=provider.name,
                model=model,
                usage=usage,
                latency_ms=latency_ms,
                status="error",
                error_msg="AI 返回的配置未通过安全校验",
            )
        )
        db.commit()
        return fail_response(message=f"AI 返回的配置未通过安全校验：{exc}", code=4001)
    except (AiResultError, ValueError) as exc:
        db.add(
            _new_usage(
                user_id=user_id,
                provider_id=provider.id,
                provider_name=provider.name,
                model=model,
                usage=usage,
                latency_ms=latency_ms,
                status="error",
                error_msg=str(exc)[:200],
            )
        )
        db.commit()
        return fail_response(message=str(exc), code=4001)

    diff = diff_specs(current_spec, candidate_spec)
    meta_diff = diff_meta(r.name, r.remark, candidate_name, candidate_remark)
    if not diff and not meta_diff:
        db.add(
            _new_usage(
                user_id=user_id,
                provider_id=provider.id,
                provider_name=provider.name,
                model=model,
                usage=usage,
                latency_ms=latency_ms,
                status="error",
                error_msg="AI 未提出可应用的修改",
            )
        )
        db.commit()
        return fail_response(
            message="AI 没有提出可应用的修改：" + (str(parsed.get("summary") or "")[:200] or "请换一种说法再试"),
            code=4001,
        )

    preview_widgets, preview_warnings, budget_hit = _render_spec(
        db,
        r,
        candidate_spec,
        limit_cap=AI_PREVIEW_ROW_LIMIT,
        max_widgets=AI_PREVIEW_MAX_WIDGETS,
        budget_seconds=AI_PREVIEW_BUDGET_SECONDS,
    )
    validation_warnings = list(preview_warnings)
    if not any(str(w.get("sql") or "").strip() for w in candidate_spec.get("widgets") or []):
        validation_warnings.append("当前配置没有带 SQL 的取数组件，试跑不会访问数据库。")
    validation = {"ok": True, "warnings": validation_warnings}
    preview_data = {
        "widgets": preview_widgets,
        "renderedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
        "budgetMs": int(AI_PREVIEW_BUDGET_SECONDS * 1000),
        "maxWidgets": AI_PREVIEW_MAX_WIDGETS,
        "rowLimit": AI_PREVIEW_ROW_LIMIT,
        "truncated": budget_hit,
    }
    draft = AiScreenDraft(
        draft_id=uuid4().hex[:24],
        screen_id=sid,
        user_id=user_id,
        base_version=base_version,
        instruction=str(snapshot.get("instruction") or "")[:2000],
        summary=str(parsed.get("summary") or "")[:1000],
        provider_id=provider.id,
        provider_name=provider.name,
        model=model,
        preview_id=preview_id,
        preview_hash=preview_hash,
        base_spec_hash=snapshot.get("specHash"),
        candidate_spec=candidate_spec,
        candidate_name=candidate_name,
        candidate_remark=candidate_remark,
        diff=diff,
        meta_diff=meta_diff,
        validation=validation,
        preview_data=preview_data,
        status="draft",
        expires_at=datetime.now() + timedelta(seconds=AI_DRAFT_TTL_SECONDS),
    )
    db.add(draft)
    db.add(
        _new_usage(
            user_id=user_id,
            provider_id=provider.id,
            provider_name=provider.name,
            model=model,
            usage=usage,
            latency_ms=latency_ms,
            status="success",
            error_msg=None,
        )
    )
    db.commit()
    db.refresh(draft)
    return success_response(data=_draft_data(draft), message="AI 草稿已生成，请查看差异和试跑结果")


@router.post("/custom/screens/{sid}/ai/apply", summary="应用 AI 页面调整草稿（CAS 写入新版本）")
def apply_screen_ai_draft(
    sid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r, err = _require_screen(db, current_user, sid, "update", lock=True)
    if err:
        return err
    expected, exp_err = _expected_from_body(body, required=True)
    if exp_err:
        return exp_err
    draft_id = str(body.get("draftId") or "").strip()
    if not draft_id:
        return fail_response(message="缺少 draftId", code=4000)
    d = (
        db.query(AiScreenDraft)
        .filter(AiScreenDraft.draft_id == draft_id)
        .first()
    )
    if not d:
        return fail_response(message="AI 草稿不存在", code=4004)
    if d.screen_id != sid:
        return fail_response(message="该草稿不属于当前页面", code=4030)
    if d.user_id != current_user.id:
        return fail_response(message="只能应用自己生成的 AI 草稿", code=4030)
    if d.status == "applied":
        return fail_response(message="该草稿已应用，不能重复应用", code=4009)
    if d.status == "discarded":
        return fail_response(message="该草稿已丢弃", code=4009)
    if d.status != "draft":
        return fail_response(message="该草稿不可用", code=4009)
    now = datetime.now()
    if d.expires_at and d.expires_at < now:
        d.status = "expired"
        db.commit()
        return fail_response(message="AI 草稿已过期，请重新生成", code=4009)

    current = _version_of(db, sid)
    if expected != current:
        return fail_response(
            message=f"页面已被更新（当前版本 v{current}），请刷新后重新生成草稿",
            code=4009,
        )
    if int(d.base_version or 0) != current:
        return fail_response(message="AI 草稿基于旧版本，请重新生成", code=4009)
    if spec_hash(r.spec or {}) != d.base_spec_hash:
        return fail_response(message="页面配置已变化，请重新生成草稿", code=4009)
    try:
        ensure_valid_spec(d.candidate_spec or {})
    except SpecValidationError as exc:
        return fail_response(message=f"AI 草稿未通过安全校验：{exc}", code=4001)

    current = _ensure_baseline(db, r, current)
    r.name = d.candidate_name or r.name
    r.remark = d.candidate_remark
    r.spec = deepcopy(d.candidate_spec or {})
    r.update_time = now
    new_version = current + 1
    db.add(
        _make_revision(
            r,
            new_version,
            "ai",
            (d.summary or "AI 调整页面")[:500],
            current_user.id,
        )
    )
    d.status = "applied"
    d.applied_version = new_version
    d.applied_by = current_user.id
    d.applied_time = now
    db.commit()
    db.refresh(r)
    return success_response(data=_data(r, db, current_user), message="AI 草稿已应用")


@router.post("/custom/screens/{sid}/ai/draft/{draft_id}/discard", summary="丢弃 AI 页面调整草稿")
def discard_screen_ai_draft(
    sid: int,
    draft_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    d = (
        db.query(AiScreenDraft)
        .filter(
            AiScreenDraft.draft_id == draft_id,
            AiScreenDraft.screen_id == sid,
        )
        .first()
    )
    if not d:
        return fail_response(message="AI 草稿不存在", code=4004)
    if d.user_id != current_user.id:
        return fail_response(message="只能丢弃自己生成的 AI 草稿", code=4030)
    if d.status == "applied":
        return fail_response(message="已应用的草稿不能丢弃", code=4009)
    if d.status == "discarded":
        return success_response(message="草稿已丢弃")
    d.status = "discarded"
    db.commit()
    return success_response(message="草稿已丢弃")
