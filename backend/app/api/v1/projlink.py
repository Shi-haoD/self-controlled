"""项目链接台账（与项目信息的项目不做关联，只记链接）"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import require_perm
from app.models.biz import BizProjLink, BizProject, BizProjectInfo
from app.models.user import User
from app.utils.response import fail_response, success_response

from app.api.v1.biz import project_order_key

router = APIRouter()


def _row(r: BizProjLink) -> Dict[str, Any]:
    return {
        "id": r.id,
        "name": r.name,
        "online_url": r.online_url or "",
        "test_url": r.test_url or "",
        "svn_url": r.svn_url or "",
        "remark": r.remark or "",
        "sort_order": r.sort_order or 0,
        "update_time": r.update_time.strftime("%Y-%m-%d %H:%M") if r.update_time else None,
    }


@router.get("/links", summary="项目链接列表", dependencies=[Depends(require_perm("project.link.view"))])
def list_links(
    keyword: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(BizProjLink)
    if keyword:
        like = f"%{keyword}%"
        q = q.filter(
            BizProjLink.name.ilike(like)
            | BizProjLink.online_url.ilike(like)
            | BizProjLink.svn_url.ilike(like)
            | BizProjLink.remark.ilike(like)
        )
    rows = q.order_by(BizProjLink.sort_order, BizProjLink.id).all()
    return success_response(data=[_row(r) for r in rows])


@router.post("/links", summary="新增项目链接", dependencies=[Depends(require_perm("project.link.create"))])
def create_link(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not (body.get("name") or "").strip():
        return fail_response(message="项目名称必填")
    r = BizProjLink(
        name=str(body["name"]).strip()[:150],
        online_url=(body.get("online_url") or "")[:500] or None,
        test_url=(body.get("test_url") or "")[:500] or None,
        svn_url=(body.get("svn_url") or "")[:500] or None,
        remark=body.get("remark") or None,
        sort_order=int(body.get("sort_order") or 0),
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return success_response(data=_row(r), message="已新增")


@router.put("/links/{lid}", summary="修改项目链接", dependencies=[Depends(require_perm("project.link.update"))])
def update_link(
    lid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r = db.query(BizProjLink).get(lid)
    if not r:
        return fail_response(message="记录不存在", code=4004)
    for f in ("name", "online_url", "test_url", "svn_url", "remark"):
        if f in body:
            setattr(r, f, (body[f] or None))
    if body.get("sort_order") is not None:
        r.sort_order = int(body["sort_order"])
    db.commit()
    db.refresh(r)
    return success_response(data=_row(r), message="已保存")


@router.delete("/links/{lid}", summary="删除项目链接", dependencies=[Depends(require_perm("project.link.delete"))])
def delete_link(
    lid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r = db.query(BizProjLink).get(lid)
    if not r:
        return fail_response(message="记录不存在", code=4004)
    db.delete(r)
    db.commit()
    return success_response(message="已删除")


@router.post("/links/import", summary="从项目信息导入有链接的项目", dependencies=[Depends(require_perm("project.link.create"))])
def import_links(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """把项目信息里填了线上地址/svn 地址的项目导入到链接台账（按名称去重，已存在则补空字段）"""
    overwrite = bool(body.get("overwrite"))
    infos = {i.project_id: i for i in db.query(BizProjectInfo).all()}
    # 与「项目信息」页同样的排序，导入后的顺序一致
    projects = db.query(BizProject).order_by(*project_order_key()).all()
    existing = {r.name: r for r in db.query(BizProjLink).all()}

    created = updated = skipped = 0
    for p in projects:
        info = infos.get(p.id)
        online = ((info.online_url if info else None) or p.online_url or "").strip()
        svn = ((info.svn_url if info else None) or "").strip()
        if not online and not svn:
            skipped += 1
            continue
        name = (p.name or "").strip()
        if not name:
            skipped += 1
            continue
        hit = existing.get(name)
        if hit:
            touched = False
            if overwrite or not (hit.online_url or "").strip():
                if online and hit.online_url != online:
                    hit.online_url = online
                    touched = True
            if overwrite or not (hit.svn_url or "").strip():
                if svn and hit.svn_url != svn:
                    hit.svn_url = svn
                    touched = True
            if touched:
                updated += 1
            continue
        db.add(
            BizProjLink(
                name=name,
                online_url=online or None,
                svn_url=svn or None,
                remark=(info.remark if info else None) or None,
            )
        )
        existing[name] = BizProjLink()
        created += 1
    db.commit()
    return success_response(
        data={"created": created, "updated": updated, "skipped": skipped},
        message=f"导入完成：新增 {created} 条，更新 {updated} 条，跳过 {skipped} 个无链接项目",
    )
