"""数据连接 · 元数据浏览（表列表 / 表预览 / SQL 执行）"""

import re
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.api.v1.custom import BizConn, _dec
from app.core.deps import get_current_user, get_db
from app.core.perms import require_perm
from app.models.user import User
from app.utils.response import fail_response, success_response

router = APIRouter()

SAFE_SQL = re.compile(r"^\s*(select|with|show|describe|desc|explain)\b", re.I)
FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|truncate|alter|create|grant|revoke|vacuum|call|do|copy|merge)\b", re.I
)


def _open(c: BizConn):
    kind = (c.db_type or "").lower()
    if kind == "postgres":
        import psycopg

        return "postgres", psycopg.connect(
            host=c.host,
            port=int(c.port or 5432),
            dbname=c.db_name or "postgres",
            user=c.username or "postgres",
            password=_dec(c.password),
            connect_timeout=8,
        )
    if kind == "mysql":
        try:
            import pymysql  # type: ignore
        except ImportError:
            raise RuntimeError("后端未安装 pymysql 驱动，无法浏览 MySQL 表结构")
        return "mysql", pymysql.connect(
            host=c.host,
            port=int(c.port or 3306),
            database=c.db_name or None,
            user=c.username or "root",
            password=_dec(c.password),
            connect_timeout=8,
            charset="utf8mb4",
        )
    raise RuntimeError(f"{c.db_type} 暂不支持元数据浏览（目前支持 PostgreSQL / MySQL）")


def _safe_table(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][\w$]*", name or ""):
        raise ValueError("表名不合法")
    return name


@router.get(
    "/custom/conns/{cid}/tables",
    summary="列出连接下的所有表/视图",
    dependencies=[Depends(require_perm("custom.conn.view"))],
)
def list_tables(
    cid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    c = db.query(BizConn).get(cid)
    if not c:
        return fail_response(message="连接不存在", code=4004)
    started = time.time()
    try:
        kind, conn = _open(c)
        out: List[Dict[str, Any]] = []
        try:
            cur = conn.cursor()
            if kind == "postgres":
                cur.execute(
                    """
                    select t.table_schema, t.table_name, t.table_type, obj_description(c.oid) as comment
                    from information_schema.tables t
                    left join pg_class c on c.relname = t.table_name
                    left join pg_namespace n on n.oid = c.relnamespace and n.nspname = t.table_schema
                    where t.table_schema not in ('pg_catalog', 'information_schema')
                    order by t.table_schema, t.table_name
                    """
                )
                for schema, name, ttype, comment in cur.fetchall():
                    out.append(
                        {
                            "schema": schema,
                            "name": name,
                            "type": "视图" if "VIEW" in str(ttype).upper() else "表",
                            "comment": comment or "",
                        }
                    )
            else:
                cur.execute("show tables")
                for row in cur.fetchall():
                    out.append({"schema": c.db_name or "", "name": row[0], "type": "表", "comment": ""})
            cur.close()
        finally:
            conn.close()
        return success_response(
            data={"tables": out, "elapsedMs": int((time.time() - started) * 1000)},
            message=f"共 {len(out)} 个对象",
        )
    except Exception as e:  # noqa: BLE001
        return fail_response(message=f"{e.__class__.__name__}: {str(e)[:300]}", code=4001)


@router.get(
    "/custom/conns/{cid}/preview",
    summary="预览表数据",
    dependencies=[Depends(require_perm("custom.conn.view"))],
)
def preview_table(
    cid: int,
    table: str,
    schema: Optional[str] = None,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    c = db.query(BizConn).get(cid)
    if not c:
        return fail_response(message="连接不存在", code=4004)
    limit = max(1, min(int(limit or 100), 1000))
    try:
        tname = _safe_table(table)
        if schema:
            tname = f"{_safe_table(schema)}.{tname}"
        started = time.time()
        kind, conn = _open(c)
        try:
            cur = conn.cursor()
            # 注意：必须使用已通过 _safe_table 校验的 tname，不能再用原始 schema/table 拼 SQL
            if kind == "postgres":
                sql = f'select * from {tname} limit {limit}'
            else:
                sql = f"select * from `{tname}` limit {limit}"
            cur.execute(sql)
            cols = [d[0] for d in (cur.description or [])]
            rows = []
            for r in cur.fetchall():
                rows.append([_cell(v) for v in r])
            cur.close()
        finally:
            conn.close()
        return success_response(
            data={
                "sql": sql,
                "columns": cols,
                "columnComments": _column_comments(c, kind, table, schema) if kind == "postgres" else {},
                "rows": rows,
                "rowCount": len(rows),
                "elapsedMs": int((time.time() - started) * 1000),
            }
        )
    except Exception as e:  # noqa: BLE001
        return fail_response(message=f"{e.__class__.__name__}: {str(e)[:300]}", code=4001)


def _column_comments(c: BizConn, kind: str, table: str, schema: Optional[str]) -> Dict[str, str]:
    """读取字段注释（PostgreSQL 支持）；失败时返回空字典，不影响主流程。"""
    if kind != "postgres":
        return {}
    try:
        _k, conn = _open(c)
        try:
            cur = conn.cursor()
            cur.execute(
                """
                select c.column_name, coalesce(col_description(pc.oid, c.ordinal_position), '') as cmt
                from information_schema.columns c
                join pg_class pc on pc.relname = c.table_name
                join pg_namespace pn on pn.oid = pc.relnamespace and pn.nspname = c.table_schema
                where c.table_name = %s and c.table_schema = %s
                order by c.ordinal_position
                """,
                (table, schema or "public"),
            )
            out = {name: (cmt or "") for name, cmt in cur.fetchall()}
            cur.close()
            return out
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return {}


@router.get(
    "/custom/conns/{cid}/columns",
    summary="列出表字段（含注释）",
    dependencies=[Depends(require_perm("custom.conn.view"))],
)
def list_columns(
    cid: int,
    table: str,
    schema: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    c = db.query(BizConn).get(cid)
    if not c:
        return fail_response(message="连接不存在", code=4004)
    try:
        kind, conn = _open(c)
        try:
            cur = conn.cursor()
            if kind == "postgres":
                cur.execute(
                    """
                    select c.column_name, c.data_type,
                           coalesce(col_description(pc.oid, c.ordinal_position), '') as cmt
                    from information_schema.columns c
                    join pg_class pc on pc.relname = c.table_name
                    join pg_namespace pn on pn.oid = pc.relnamespace and pn.nspname = c.table_schema
                    where c.table_name = %s and c.table_schema = %s
                    order by c.ordinal_position
                    """,
                    (table, schema or "public"),
                )
                cols = [
                    {"name": n, "type": t, "comment": cmt or ""}
                    for n, t, cmt in cur.fetchall()
                ]
            else:
                cur.execute(f"describe `{table}`")
                cols = [{"name": r[0], "type": str(r[1]), "comment": ""} for r in cur.fetchall()]
            cur.close()
        finally:
            conn.close()
        return success_response(data={"table": table, "columns": cols})
    except Exception as e:  # noqa: BLE001
        return fail_response(message=f"{e.__class__.__name__}: {str(e)[:300]}", code=4001)


@router.get(
    "/custom/conns/{cid}/distinct",
    summary="取某列的去重值（供筛选项下拉）",
    dependencies=[Depends(require_perm("custom.conn.view"))],
)
def distinct_values(
    cid: int,
    table: str,
    column: str,
    schema: Optional[str] = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """只允许字母数字下划线，防止注入。"""
    import re as _re

    if not _re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table or "") or not _re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_]*", column or ""
    ):
        return fail_response(message="表名或字段名不合法", code=4000)
    c = db.query(BizConn).get(cid)
    if not c:
        return fail_response(message="连接不存在", code=4004)
    if schema and not _re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
        return fail_response(message="schema 不合法", code=4000)
    limit = max(1, min(int(limit or 200), 1000))
    try:
        kind, conn = _open(c)
        try:
            cur = conn.cursor()
            if kind == "postgres":
                cur.execute(
                    f'select distinct "{column}" from "{schema or "public"}"."{table}" '
                    f'where "{column}" is not null and "{column}"::text <> \'\' '
                    f'order by 1 limit %s',
                    (limit,),
                )
            else:
                cur.execute(
                    f"select distinct `{column}` from `{table}` where `{column}` is not null "
                    f"and `{column}` <> '' order by 1 limit {limit}"
                )
            vals = [r[0] for r in cur.fetchall()]
            cur.close()
        finally:
            conn.close()
        return success_response(
            data={"column": column, "values": [str(v) for v in vals], "count": len(vals)}
        )
    except Exception as e:  # noqa: BLE001
        return fail_response(message=f"{e.__class__.__name__}: {str(e)[:300]}", code=4001)


@router.post(
    "/custom/conns/{cid}/query",
    summary="执行 SQL（只读）",
    dependencies=[Depends(require_perm("custom.conn.view"))],
)
def run_query(
    cid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    c = db.query(BizConn).get(cid)
    if not c:
        return fail_response(message="连接不存在", code=4004)
    sql = (body.get("sql") or "").strip().rstrip(";")
    if not sql:
        return fail_response(message="SQL 不能为空")
    if not SAFE_SQL.match(sql) or FORBIDDEN.search(sql):
        return fail_response(message="只允许执行只读查询（select / with / show / explain）", code=4002)
    limit = max(1, min(int(body.get("limit") or 200), 2000))
    started = time.time()
    try:
        kind, conn = _open(c)
        try:
            cur = conn.cursor()
            cur.execute(sql)
            cols = [d[0] for d in (cur.description or [])]
            rows = []
            if cur.description:
                for r in cur.fetchmany(limit):
                    rows.append([_cell(v) for v in r])
            cur.close()
        finally:
            conn.close()
        return success_response(
            data={
                "columns": cols,
                "rows": rows,
                "rowCount": len(rows),
                "truncated": len(rows) >= limit,
                "elapsedMs": int((time.time() - started) * 1000),
            },
            message=f"返回 {len(rows)} 行",
        )
    except Exception as e:  # noqa: BLE001
        return fail_response(message=f"{e.__class__.__name__}: {str(e)[:300]}", code=4001)


def _cell(v: Any) -> Any:
    import datetime as _dt
    import decimal

    if v is None:
        return None
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time)):
        return v.isoformat(sep=" ") if isinstance(v, _dt.datetime) else v.isoformat()
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (bytes, bytearray)):
        return f"<{len(v)} bytes>"
    if isinstance(v, (int, float, str, bool)):
        return v
    return str(v)


@router.post(
    "/custom/upload",
    summary="上传 CSV/Excel 生成可查询的数据表",
    dependencies=[Depends(require_perm("custom.conn.create"))],
)
async def upload_file(
    file: UploadFile = File(...),
    table_name: str = Form(""),
    encoding: str = Form("auto"),
    remove_spaces: str = Form("0"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """把文件解析成表，写入 public.upload_<name>，之后可用 SQL / 表预览查看"""
    import csv
    import io as _io
    import re as _re

    from sqlalchemy import text

    name = (table_name or file.filename or "upload").rsplit(".", 1)[0]
    name = _re.sub(r"[^0-9A-Za-z_\u4e00-\u9fa5]", "_", name).strip("_") or "upload"
    if not name.startswith("upload_"):
        name = f"upload_{name}"
    name = name[:50]
    raw = await file.read()
    if len(raw) > 100 * 1024 * 1024:
        return fail_response(message="文件超过 100MB")

    rows: List[List[str]] = []
    filename = (file.filename or "").lower()
    try:
        if filename.endswith((".xlsx", ".xlsm", ".xltx")):
            from openpyxl import load_workbook

            wb = load_workbook(_io.BytesIO(raw), read_only=True, data_only=True)
            ws = wb[wb.sheetnames[0]]
            for r in ws.iter_rows(values_only=True):
                rows.append(["" if v is None else str(v) for v in r])
            wb.close()
        else:
            enc = encoding if encoding not in ("", "auto") else "utf-8-sig"
            for candidate in ([enc, "utf-8-sig", "gbk"] if encoding in ("", "auto") else [enc]):
                try:
                    text_data = raw.decode(candidate)
                    break
                except Exception:
                    text_data = None
            if text_data is None:
                text_data = raw.decode("utf-8", errors="replace")
            rdr = csv.reader(_io.StringIO(text_data))
            for r in rdr:
                rows.append(["" if v is None else str(v) for v in r])
    except Exception as e:  # noqa: BLE001
        return fail_response(message=f"解析文件失败：{e.__class__.__name__}: {str(e)[:200]}")

    rows = [r for r in rows if any((c or "").strip() for c in r)]
    if len(rows) < 2:
        return fail_response(message="文件至少需要表头 + 1 行数据")
    if len(rows) > 1000_000:
        return fail_response(message="数据量超过 100 万行")

    header = [(c or "").strip() or f"col{i + 1}" for i, c in enumerate(rows[0])]
    header = [(_re.sub(r"[^0-9A-Za-z_\u4e00-\u9fa5]", "_", h).strip("_") or f"col{i + 1}")[:50] for i, h in enumerate(header)]
    # 去重列名
    seen = {}
    for i, h in enumerate(header):
        if h in seen:
            seen[h] += 1
            header[i] = f"{h}_{seen[h]}"
        else:
            seen[h] = 0
    body = rows[1:]
    if remove_spaces in ("1", "true", "yes"):
        body = [[(c or "").strip() for c in r] for r in body]

    try:
        with db.bind.begin() as conn:  # type: ignore[union-attr]
            conn.execute(text(f'DROP TABLE IF EXISTS public."{name}"'))
            cols = ", ".join(f'"{h}" text' for h in header)
            conn.execute(text(f'CREATE TABLE public."{name}" ({cols})'))
            if body:
                placeholders = ", ".join(f":{i}" for i in range(len(header)))
                stmt = text(f'INSERT INTO public."{name}" VALUES ({placeholders})')
                payloads = []
                for r in body:
                    r = (r + [""] * len(header))[: len(header)]
                    payloads.append({str(i): (v if v != "" else None) for i, v in enumerate(r)})
                chunk = 500
                for i in range(0, len(payloads), chunk):
                    conn.execute(stmt, payloads[i : i + chunk])
        return success_response(
            data={
                "table": name,
                "schema": "public",
                "columns": header,
                "rows": len(body),
                "encoding": encoding,
            },
            message=f"已导入 {len(body)} 行到表 {name}",
        )
    except Exception as e:  # noqa: BLE001
        return fail_response(message=f"入库失败：{e.__class__.__name__}: {str(e)[:250]}")
