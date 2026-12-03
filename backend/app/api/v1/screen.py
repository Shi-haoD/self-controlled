"""自定义大屏 / 报表：可视化搭建（组件 + SQL 取数 + 挂载菜单）

设计要点
- 一个「大屏」或「报表」= 画布尺寸 + 一组组件（绝对定位）+ 每个组件的取数 SQL
- 数据来自「数据连接」（biz_conn），复用 connmeta 的只读校验与驱动
- 保存后可以把记录挂到 sys_menu 的任意父级下（读菜单管理的数据）
"""

import re
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.v1.connmeta import FORBIDDEN, SAFE_SQL, _cell, _open
from app.api.v1.custom import BizConn
from app.core.deps import get_current_user, get_db
from app.core.perms import require_any
from app.models.biz import BizScreen
from app.models.system import Menu
from app.models.user import User
from app.utils.response import fail_response, success_response

router = APIRouter()

MAX_WIDGETS = 80
MAX_ROWS = 2000


def _data(r: BizScreen) -> Dict[str, Any]:
    return {
        "id": r.id,
        "name": r.name,
        "kind": r.kind or "screen",
        "conn_id": r.conn_id,
        "spec": r.spec or {},
        "width": r.width or 1920,
        "height": r.height or 1080,
        "status": r.status if r.status is not None else 1,
        "sort_order": r.sort_order or 0,
        "menu_id": r.menu_id,
        "remark": r.remark,
        "update_time": r.update_time.strftime("%Y-%m-%d %H:%M:%S") if r.update_time else None,
    }


def _check_sql(sql: str) -> Optional[str]:
    s = (sql or "").strip().rstrip(";")
    if not s:
        return "SQL 不能为空"
    if not SAFE_SQL.match(s) or FORBIDDEN.search(s):
        return "只允许执行只读查询（select / with / show / explain）"
    return None


def _run(conn: BizConn, sql: str, limit: int = 500) -> Dict[str, Any]:
    """执行一条只读 SQL，返回列与行（失败时返回 error 而不是抛异常）"""
    msg = _check_sql(sql)
    if msg:
        return {"columns": [], "rows": [], "error": msg}
    started = time.time()
    try:
        conn_obj = _open(conn)  # noqa: F841  (元组第二个是连接)
        kind, real = conn_obj
        try:
            cur = real.cursor()
            cur.execute(sql.strip().rstrip(";"))
            cols = [d[0] for d in (cur.description or [])]
            rows: List[List[Any]] = []
            if cur.description:
                for r in cur.fetchmany(max(1, min(limit, MAX_ROWS))):
                    rows.append([_cell(v) for v in r])
            cur.close()
        finally:
            real.close()
        return {
            "columns": cols,
            "rows": rows,
            "rowCount": len(rows),
            "elapsedMs": int((time.time() - started) * 1000),
        }
    except Exception as e:  # noqa: BLE001
        return {"columns": [], "rows": [], "error": f"{e.__class__.__name__}: {str(e)[:300]}"}


def _conn_of(db: Session, conn_id: Any) -> Optional[BizConn]:
    if not conn_id:
        return None
    try:
        return db.query(BizConn).get(int(conn_id))
    except Exception:  # noqa: BLE001
        return None


@router.get(
    "/custom/screens",
    summary="大屏/报表列表",
    dependencies=[Depends(require_any("custom.screen.view", "custom.report.view", "custom.conn.view"))],
)
def list_screens(
    kind: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(BizScreen)
    if kind in ("screen", "report"):
        q = q.filter(BizScreen.kind == kind)
    rows = q.order_by(BizScreen.sort_order, BizScreen.id).all()
    return success_response(data=[_data(r) for r in rows])


@router.get(
    "/custom/screens/{sid}",
    summary="大屏/报表详情",
    dependencies=[Depends(require_any("custom.screen.view", "custom.report.view", "custom.conn.view"))],
)
def get_screen(
    sid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r = db.query(BizScreen).get(sid)
    if not r:
        return fail_response(message="记录不存在", code=4004)
    return success_response(data=_data(r))


@router.post(
    "/custom/screens",
    summary="新增大屏/报表",
    dependencies=[Depends(require_any("custom.screen.create", "custom.report.create", "custom.conn.create"))],
)
def create_screen(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    name = (body.get("name") or "").strip()
    if not name:
        return fail_response(message="名称不能为空")
    kind = body.get("kind") if body.get("kind") in ("screen", "report") else "screen"
    spec = body.get("spec") or {}
    widgets = spec.get("widgets") or []
    if len(widgets) > MAX_WIDGETS:
        return fail_response(message=f"组件数量不能超过 {MAX_WIDGETS}")
    r = BizScreen(
        name=name[:100],
        kind=kind,
        conn_id=body.get("conn_id"),
        spec=spec,
        width=int(body.get("width") or (1920 if kind == "screen" else 1200)),
        height=int(body.get("height") or (1080 if kind == "screen" else 900)),
        status=1 if body.get("status") in (None, 1, True) else 0,
        sort_order=int(body.get("sort_order") or 0),
        remark=(body.get("remark") or None),
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return success_response(data=_data(r), message="已创建")


@router.put(
    "/custom/screens/{sid}",
    summary="修改大屏/报表",
    dependencies=[Depends(require_any("custom.screen.update", "custom.report.update", "custom.conn.update"))],
)
def update_screen(
    sid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r = db.query(BizScreen).get(sid)
    if not r:
        return fail_response(message="记录不存在", code=4004)
    if "name" in body and (body.get("name") or "").strip():
        r.name = str(body["name"]).strip()[:100]
    if "kind" in body and body.get("kind") in ("screen", "report"):
        r.kind = body["kind"]
    if "conn_id" in body:
        r.conn_id = body.get("conn_id")
    if "spec" in body:
        spec = body.get("spec") or {}
        if len(spec.get("widgets") or []) > MAX_WIDGETS:
            return fail_response(message=f"组件数量不能超过 {MAX_WIDGETS}")
        r.spec = spec
    if "width" in body and body.get("width"):
        r.width = int(body["width"])
    if "height" in body and body.get("height"):
        r.height = int(body["height"])
    if "status" in body:
        r.status = 1 if body.get("status") in (1, True, "1") else 0
    if "sort_order" in body:
        r.sort_order = int(body.get("sort_order") or 0)
    if "remark" in body:
        r.remark = body.get("remark")
    db.commit()
    db.refresh(r)
    return success_response(data=_data(r), message="已保存")


@router.delete(
    "/custom/screens/{sid}",
    summary="删除大屏/报表",
    dependencies=[Depends(require_any("custom.screen.delete", "custom.report.delete", "custom.conn.delete"))],
)
def delete_screen(
    sid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r = db.query(BizScreen).get(sid)
    if not r:
        return fail_response(message="记录不存在", code=4004)
    # 同时移除挂载的菜单
    if r.menu_id:
        m = db.query(Menu).get(r.menu_id)
        if m:
            db.delete(m)
    db.delete(r)
    db.commit()
    return success_response(message="已删除")


@router.post(
    "/custom/screens/run",
    summary="编辑器中试跑一条组件 SQL",
    dependencies=[Depends(require_any("custom.screen.view", "custom.report.view", "custom.conn.view"))],
)
def run_widget_sql(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conn = _conn_of(db, body.get("conn_id"))
    if not conn:
        return fail_response(message="请先在组件里选择数据连接", code=4004)
    res = _run(conn, body.get("sql") or "", int(body.get("limit") or 200))
    if res.get("error"):
        return fail_response(message=res["error"], code=4001)
    return success_response(data=res, message=f"返回 {res.get('rowCount', 0)} 行")


@router.post(
    "/custom/screens/{sid}/preview",
    summary="渲染整页数据（每个组件按自己的 SQL 取数）",
    dependencies=[Depends(require_any("custom.screen.view", "custom.report.view", "custom.conn.view"))],
)
def preview_screen(
    sid: int,
    body: Optional[Dict[str, Any]] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r = db.query(BizScreen).get(sid)
    if not r:
        return fail_response(message="记录不存在", code=4004)
    body = body or {}
    overrides: Dict[str, Any] = body.get("params") or {}
    spec = r.spec or {}
    widgets = spec.get("widgets") or []
    conn_cache: Dict[int, BizConn] = {}
    out: Dict[str, Any] = {}
    for w in widgets:
        wid = str(w.get("id") or "")
        if not wid:
            continue
        sql = str(w.get("sql") or "")
        # 简单参数替换：{{param}} -> 传入值（默认空串，避免 SQL 报错）
        for k, v in overrides.items():
            # 参数值只允许常见安全字符，避免用参数把 union/子查询塞进只读 SQL
            safe_v = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fa5 .:/]", "", str(v))[:120]
            sql = sql.replace("{{" + str(k) + "}}", safe_v)
        if not sql.strip():
            out[wid] = {"columns": [], "rows": [], "skip": True}
            continue
        cid = w.get("conn_id") or r.conn_id
        try:
            cid_i = int(cid)
        except Exception:  # noqa: BLE001
            out[wid] = {"columns": [], "rows": [], "error": "组件未配置数据连接"}
            continue
        conn = conn_cache.get(cid_i)
        if conn is None:
            conn = _conn_of(db, cid_i)
            if conn:
                conn_cache[cid_i] = conn
        if not conn:
            out[wid] = {"columns": [], "rows": [], "error": "数据连接不存在"}
            continue
        out[wid] = _run(conn, sql, int(w.get("limit") or 500))
    return success_response(data={"widgets": out, "renderedAt": time.strftime("%Y-%m-%d %H:%M:%S")})


@router.get(
    "/custom/screens/menus/parents",
    summary="可挂载的父级菜单（读 sys_menu）",
    dependencies=[Depends(require_any("custom.screen.view", "custom.report.view", "custom.conn.view"))],
)
def mount_parents(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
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


@router.get(
    "/custom/screens-mounted",
    summary="已挂到菜单的大屏/报表（前端注入侧边栏用）",
)
def mounted_screens(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = (
        db.query(BizScreen)
        .filter(BizScreen.menu_id.isnot(None), BizScreen.status == 1)
        .order_by(BizScreen.sort_order, BizScreen.id)
        .all()
    )
    out = []
    for r in rows:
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
                "kind": r.kind,
            }
        )
    return success_response(data=out)


@router.post(
    "/custom/screens/{sid}/mount",
    summary="挂载到左侧菜单（读/写 sys_menu）",
    dependencies=[Depends(require_any("custom.screen.update", "custom.report.update", "custom.conn.update"))],
)
def mount_screen(
    sid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r = db.query(BizScreen).get(sid)
    if not r:
        return fail_response(message="记录不存在", code=4004)

    pid = body.get("pid")
    pid = int(pid) if pid not in (None, "", 0, "0") else None
    if pid and not db.query(Menu).get(pid):
        return fail_response(message="父级菜单不存在", code=4004)

    title = (body.get("title") or r.name or "未命名")[:100]
    icon = (body.get("icon") or None)
    sort_order = int(body.get("sort_order") or 99)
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


@router.delete(
    "/custom/screens/{sid}/mount",
    summary="从菜单上摘下来",
    dependencies=[Depends(require_any("custom.screen.update", "custom.report.update", "custom.conn.update"))],
)
def unmount_screen(
    sid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r = db.query(BizScreen).get(sid)
    if not r:
        return fail_response(message="记录不存在", code=4004)
    if r.menu_id:
        m = db.query(Menu).get(r.menu_id)
        if m:
            db.delete(m)
        r.menu_id = None
        db.commit()
    return success_response(message="已从菜单移除")
