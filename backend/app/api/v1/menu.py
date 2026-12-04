from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.utils.response import fail_response, success_response

router = APIRouter()


# sys_menu: id, pid, name, path, component, redirect, meta(jsonb), icon,
#           type, status, sort_order, auth_code
from app.models.system import Menu as SysMenu


def _menu_dict(m) -> Dict[str, Any]:
    return {
        "id": m.id,
        "pid": m.pid,
        "name": m.name,
        "path": m.path,
        "component": m.component,
        "icon": m.icon,
        "type": m.type,
        "status": m.status,
        "sort_order": m.sort_order,
        "auth_code": m.auth_code,
        "meta": m.meta or {},
    }


@router.get("/all", summary="获取用户所有菜单（后端驱动模式用）")
def get_all_menus(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """返回数据库里配置的菜单树；没有配置时返回空数组（前端继续用静态路由）"""
    if SysMenu is None:
        return success_response(data=[])
    rows = db.query(SysMenu).filter(SysMenu.status == 1).order_by(SysMenu.sort_order).all()
    if not rows:
        return success_response(data=[])

    by_id = {r.id: _menu_dict(r) for r in rows}
    tree: List[Dict[str, Any]] = []
    for r in rows:
        item = by_id[r.id]
        item["children"] = []
        if r.pid and r.pid in by_id:
            # 父节点可能排在子节点之后（sort_order 只按同级排），用 setdefault 兜底
            by_id[r.pid].setdefault("children", []).append(item)
        else:
            tree.append(item)

    def to_route(node: Dict[str, Any]) -> Dict[str, Any]:
        meta = dict(node.get("meta") or {})
        meta.setdefault("title", node["name"])
        if node.get("icon"):
            meta.setdefault("icon", node["icon"])
        route: Dict[str, Any] = {
            "path": node.get("path") or "",
            "name": node.get("name"),
            "meta": meta,
        }
        if node.get("component"):
            route["component"] = node["component"]
        if node["children"]:
            route["children"] = [to_route(c) for c in node["children"]]
        return route

    return success_response(data=[to_route(n) for n in tree])


@router.get("/tree", summary="菜单树（管理页用）")
def menu_tree(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if SysMenu is None:
        return success_response(data=[])
    rows = db.query(SysMenu).order_by(SysMenu.sort_order).all()
    by_id = {r.id: dict(_menu_dict(r), children=[]) for r in rows}
    tree: List[Dict[str, Any]] = []
    for r in rows:
        node = by_id[r.id]
        if r.pid and r.pid in by_id:
            by_id[r.pid]["children"].append(node)
        else:
            tree.append(node)
    return success_response(data=tree)


@router.post("/sync", summary="用前端当前路由重建菜单数据")
def sync_menus(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """前端把当前实际生效的路由树发过来，整体覆盖 sys_menu。

    body: { "items": [ {path,name,title,icon,component,sort,children:[...]} ] }
    """
    if SysMenu is None:
        return fail_response(message="菜单表未初始化", code=5000)
    items = body.get("items") or []
    if not isinstance(items, list) or not items:
        return fail_response(message="没有可同步的菜单", code=4000)

    db.query(SysMenu).delete()
    db.commit()

    counter = {"n": 0}
    inserted = {"n": 0}

    def add(node: Dict[str, Any], pid: Optional[int], depth: int):
        counter["n"] += 1
        row = SysMenu(
            pid=pid,
            name=str(node.get("title") or node.get("name") or "未命名")[:100],
            path=(node.get("path") or "")[:200],
            component=(node.get("component") or "")[:200] or None,
            icon=(node.get("icon") or "")[:50] or None,
            type="catalog" if node.get("children") else "menu",
            status=1,
            sort_order=int(node.get("sort") if node.get("sort") is not None else counter["n"]),
            meta={"title": node.get("title") or node.get("name"), "level": depth},
        )
        db.add(row)
        db.flush()
        inserted["n"] += 1
        for child in node.get("children") or []:
            add(child, row.id, depth + 1)

    for item in items:
        add(item, None, 0)
    db.commit()
    return success_response(data={"count": inserted["n"]}, message="已同步菜单")
