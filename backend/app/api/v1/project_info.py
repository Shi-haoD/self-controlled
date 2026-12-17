"""项目信息知识库：项目详情聚合 + 附件上传"""

import json
import os
import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import require_perm
from app.models.biz import (
    BizBug,
    BizDaily,
    BizIssue,
    BizLedger,
    BizPlan,
    BizProject,
    BizProjectInfo,
)
from app.models.user import User
from app.utils.record_scope import work_record_clause
from app.utils.response import fail_response, success_response

router = APIRouter()

UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/app/uploads")
PROJ_DIR = os.path.join(UPLOAD_DIR, "projects")


def _ensure():
    os.makedirs(PROJ_DIR, exist_ok=True)


def _safe(name: str) -> str:
    keep = []
    for ch in name:
        if ch.isalnum() or ch in ("-", "_", "."):
            keep.append(ch)
        elif "\u4e00" <= ch <= "\u9fa5":
            keep.append(ch)
        else:
            keep.append("_")
    return "".join(keep)[:60] or "file"


def _ids(v: Optional[str]) -> List[int]:
    if not v:
        return []
    try:
        data = json.loads(v)
        return [int(x) for x in data] if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []



def _clean_architecture(items: Any) -> List[Dict[str, str]]:
    """清洗前端传来的项目架构字段：[{label, value}]"""
    out: List[Dict[str, str]] = []
    if not isinstance(items, list):
        return out
    for it in items:
        if not isinstance(it, dict):
            continue
        label = str(it.get("label") or "").strip()[:60]
        value = str(it.get("value") or "").strip()
        if label or value:
            out.append({"label": label, "value": value[:4000]})
        if len(out) >= 80:
            break
    return out


def _architecture(info: "BizProjectInfo | None") -> List[Dict[str, str]]:
    """读取项目架构；旧数据没有 architecture 时，把 node/nginx 旧字段迁移成两项。"""
    items = _clean_architecture(_parse(info.architecture if info else None))
    if items:
        return items
    legacy: List[Dict[str, str]] = []
    if info and (info.node_version or "").strip():
        legacy.append({"label": "Node 版本", "value": info.node_version.strip()})
    if info and (info.nginx_conf or "").strip():
        legacy.append({"label": "Nginx 地址", "value": info.nginx_conf.strip()})
    return legacy


def _arch_value(items: List[Dict[str, str]], label: str) -> str:
    for it in items:
        if it.get("label") == label:
            return it.get("value") or ""
    return ""


def _update_arch_value(items: List[Dict[str, str]], label: str, value: str) -> List[Dict[str, str]]:
    found = False
    for it in items:
        if it.get("label") == label:
            it["value"] = value
            found = True
    if not found and value:
        items.append({"label": label, "value": value})
    return [it for it in items if it.get("label") != label or (it.get("value") or "").strip()]

def _parse(v: Optional[str]) -> List[Dict[str, Any]]:
    if not v:
        return []
    try:
        data = json.loads(v)
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


@router.post("/upload", summary="上传项目附件", dependencies=[Depends(require_perm("project.detail.view"))])
async def upload(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _ensure()
    raw = await file.read()
    if not raw:
        return fail_response(message="文件为空", code=4000)
    if len(raw) > 30 * 1024 * 1024:
        return fail_response(message="文件超过 30MB", code=4000)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    fname = file.filename or "file"
    stored = f"{stamp}-{uuid.uuid4().hex[:6]}-{_safe(fname)}"
    with open(os.path.join(PROJ_DIR, stored), "wb") as f:
        f.write(raw)
    ext = os.path.splitext(fname)[1].lower().lstrip(".")
    return success_response(
        data={
            "name": fname,
            "url": f"/uploads/projects/{stored}",
            "size": len(raw),
            "ext": ext,
            "preview": ext in ("pdf", "doc", "docx", "md", "txt", "png", "jpg", "jpeg", "gif", "webp"),
        },
        message="已上传",
    )


@router.get(
    "/info",
    summary="项目信息列表（含聚合统计）",
    dependencies=[Depends(require_perm("project.detail.view"))],
)
def list_info(
    keyword: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 项目信息知识库要显示全部项目（包括「已废弃」），只有下拉选项里才隐藏
    projects = (
        db.query(BizProject)
        .order_by(
            (BizProject.sort_order.is_(None)) | (BizProject.sort_order == 0),
            BizProject.sort_order,
            BizProject.id,
        )
        .all()
    )
    infos = {i.project_id: i for i in db.query(BizProjectInfo).all()}

    hours = dict(
        db.query(BizDaily.project, func.sum(BizDaily.actual_hours))
        .filter(work_record_clause(BizDaily))
        .group_by(BizDaily.project)
        .all()
    )
    # 「记录数」口径统一：排除纯休息行（rest_hours > 0 且 content 为空），见 utils/record_scope
    records = dict(
        db.query(BizDaily.project, func.count(BizDaily.id))
        .filter(work_record_clause(BizDaily))
        .group_by(BizDaily.project)
        .all()
    )
    bugs = dict(db.query(BizBug.project_name, func.count(BizBug.id)).group_by(BizBug.project_name).all())
    bugs_open = dict(
        db.query(BizBug.project_name, func.count(BizBug.id))
        .filter(BizBug.status.in_(["新建", "修改中", "待回归"]))
        .group_by(BizBug.project_name)
        .all()
    )

    out = []
    for p in projects:
        if keyword and keyword.lower() not in (p.name or "").lower():
            continue
        info = infos.get(p.id)
        arch = _architecture(info)
        out.append(
            {
                "id": info.id if info else None,
                "projectId": p.id,
                "projectName": p.name,
                "owner": p.owner,
                "status": p.status,
                "startDate": p.start_date.isoformat() if p.start_date else None,
                "endDate": p.end_date.isoformat() if p.end_date else None,
                "localFile": (info.local_file if info else None) or "",
                "onlineUrl": (info.online_url if info else None) or p.online_url or "",
                "svnUrl": (info.svn_url if info else None) or "",
                "nginxConf": _arch_value(arch, "Nginx 地址")
                or ((info.nginx_conf if info else None) or ""),
                "nodeVersion": _arch_value(arch, "Node 版本")
                or ((info.node_version if info else None) or ""),
                "architecture": arch,
                "remark": (info.remark if info else None) or "",
                "attachments": _parse(info.attachments if info else None),
                "status": p.status,
                "priority": p.priority or "中",
                "sortOrder": p.sort_order or 0,
                "ownerIds": _ids(p.owner_ids),
                "deptIds": _ids(p.dept_ids),
                "hours": round(float(hours.get(p.name) or 0), 1),
                "records": int(records.get(p.name) or 0),
                "bugs": int(bugs.get(p.name) or 0),
                "bugsOpen": int(bugs_open.get(p.name) or 0),
            }
        )
    return success_response(data=out)


@router.post(
    "/info",
    summary="保存项目信息",
    dependencies=[Depends(require_perm("project.detail.view"))],
)
def save_info(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = body.get("projectId")
    project = None
    if pid:
        project = db.query(BizProject).filter(BizProject.id == pid).first()
        if not project:
            return fail_response(message="项目不存在", code=4004)
    else:
        # 没有项目ID：按名称找，找不到就新建一个项目
        name = (body.get("projectName") or "").strip()
        if not name:
            return fail_response(message="请填写项目名称", code=4000)
        project = db.query(BizProject).filter(BizProject.name == name).first()
        if not project:
            project = BizProject(
                name=name,
                owner=(body.get("owner") or current_user.real_name or current_user.username),
                status=body.get("status") or "进行中",
                progress=body.get("progress") or 0,
            )
            db.add(project)
            db.flush()
        pid = project.id

    row = db.query(BizProjectInfo).filter(BizProjectInfo.project_id == pid).first()
    if not row:
        row = BizProjectInfo(project_id=pid)
        db.add(row)

    # 项目改名：同步所有按项目名称关联的表，避免工时/缺陷/台账统计对不上
    old_name = project.name
    if "projectName" in body:
        new_name = (body.get("projectName") or "").strip()
        if not new_name:
            return fail_response(message="项目名称不能为空", code=4000)
        if new_name != old_name:
            dup = (
                db.query(BizProject)
                .filter(BizProject.name == new_name, BizProject.id != project.id)
                .first()
            )
            if dup:
                return fail_response(message="项目名称已存在，请换一个名称", code=4000)
            project.name = new_name
            for model, col in (
                (BizDaily, BizDaily.project),
                (BizLedger, BizLedger.project),
                (BizBug, BizBug.project_name),
                (BizIssue, BizIssue.project),
                (BizProjectInfo, BizProjectInfo.project_name),
            ):
                db.query(model).filter(col == old_name).update({col: new_name}, synchronize_session=False)

    row.project_name = project.name
    for key, col in (
        ("localFile", "local_file"),
        ("onlineUrl", "online_url"),
        ("svnUrl", "svn_url"),
        ("nginxConf", "nginx_conf"),
        ("nodeVersion", "node_version"),
        ("remark", "remark"),
    ):
        if key in body:
            setattr(row, col, (body[key] or None))
    if "architecture" in body:
        row.architecture = json.dumps(_clean_architecture(body.get("architecture")), ensure_ascii=False)
        # 架构是唯一数据源：清掉旧字段，避免清空架构后又从旧列回退显示
        row.node_version = None
        row.nginx_conf = None
    elif "nodeVersion" in body or "nginxConf" in body:
        # 兼容旧客户端：把 node / nginx 并入架构字段
        items = _architecture(row)
        if "nodeVersion" in body:
            items = _update_arch_value(items, "Node 版本", str(body.get("nodeVersion") or "").strip())
        if "nginxConf" in body:
            items = _update_arch_value(items, "Nginx 地址", str(body.get("nginxConf") or "").strip())
        row.architecture = json.dumps(items, ensure_ascii=False)
    if "attachments" in body:
        row.attachments = json.dumps(body["attachments"], ensure_ascii=False)

    # 负责人 / 负责部门（多选）：写 owner_ids/dept_ids，并同步成名称字符串
    if "ownerIds" in body or "deptIds" in body:
        if "ownerIds" in body:
            ids = [int(x) for x in (body.get("ownerIds") or []) if str(x).strip().isdigit()]
            project.owner_ids = json.dumps(ids, ensure_ascii=False)
        if "deptIds" in body:
            ids = [int(x) for x in (body.get("deptIds") or []) if str(x).strip().isdigit()]
            project.dept_ids = json.dumps(ids, ensure_ascii=False)
        from app.api.v1.biz import _sync_project_names

        _sync_project_names(db, project)

    db.commit()
    db.refresh(row)
    return success_response(data={"id": row.id}, message="已保存")


@router.get(
    "/detail/{project_id}",
    summary="项目详情（聚合日程/工时/Bug/计划）",
    dependencies=[Depends(require_perm("project.detail.view"))],
)
def project_detail(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    p = db.query(BizProject).filter(BizProject.id == project_id).first()
    if not p:
        return fail_response(message="项目不存在", code=4004)
    info = db.query(BizProjectInfo).filter(BizProjectInfo.project_id == project_id).first()
    arch = _architecture(info)

    days = (
        db.query(BizDaily)
        .filter(BizDaily.project == p.name)
        # 「记录数」口径统一：排除纯休息行，见 utils/record_scope
        .filter(work_record_clause(BizDaily))
        .order_by(BizDaily.work_date.desc())
        .limit(20)
        .all()
    )
    bug_rows = db.query(BizBug).filter(BizBug.project_name == p.name).limit(30).all()
    plans = db.query(BizPlan).filter(BizPlan.title.like(f"%{p.name}%")).limit(20).all()
    # 工作台账：该项目相关的缺失功能 / 待办事项（未解决优先，日期越久远越靠前）
    ledger_rows = (
        db.query(BizLedger)
        .filter(BizLedger.project == p.name)
        .order_by(BizLedger.record_date.asc(), BizLedger.id.asc())
        .limit(60)
        .all()
    )
    done_status = ("已解决", "已完成", "关闭", "已关闭")
    ledger_rows.sort(key=lambda x: (1 if (x.status or "") in done_status else 0,))
    ledger_done = len([x for x in ledger_rows if (x.status or "") in done_status])

    return success_response(
        data={
            "project": {
                "id": p.id,
                "name": p.name,
                "code": p.code,
                "owner": p.owner,
                "dept": p.dept,
                "ownerIds": _ids(p.owner_ids),
                "deptIds": _ids(p.dept_ids),
                "status": p.status,
                "priority": p.priority,
                "progress": p.progress,
                "startDate": p.start_date.isoformat() if p.start_date else None,
                "endDate": p.end_date.isoformat() if p.end_date else None,
                "onlineUrl": p.online_url,
            },
            "info": {
                "localFile": info.local_file if info else "",
                "onlineUrl": (info.online_url if info else "") or p.online_url or "",
                "svnUrl": info.svn_url if info else "",
                "nginxConf": _arch_value(arch, "Nginx 地址")
                or ((info.nginx_conf if info else None) or ""),
                "nodeVersion": _arch_value(arch, "Node 版本")
                or ((info.node_version if info else None) or ""),
                "architecture": arch,
                "remark": info.remark if info else "",
                "attachments": _parse(info.attachments if info else None),
            },
            "stats": {
                "hours": round(sum(float(d.actual_hours or 0) for d in days), 1),
                "records": len(days),
                "bugs": len(bug_rows),
                "bugsOpen": len([b for b in bug_rows if b.status in ("新建", "修改中", "待回归")]),
                "plans": len(plans),
            },
            "recentDays": [
                {
                    "date": d.work_date.isoformat() if d.work_date else None,
                    "content": d.content,
                    "hours": float(d.actual_hours or 0),
                }
                for d in days
            ],
            "bugs": [
                {
                    "id": b.id,
                    "title": b.title,
                    "status": b.status,
                    "severity": b.severity,
                }
                for b in bug_rows
            ],
            "plans": [{"id": x.id, "title": x.title, "result": x.result} for x in plans],
            "ledgers": [
                {
                    "id": x.id,
                    "date": x.record_date.isoformat() if x.record_date else None,
                    "title": x.title,
                    "category": x.category,
                    "priority": x.priority,
                    "status": x.status,
                    "source": x.source,
                    "detail": x.detail,
                }
                for x in ledger_rows
            ],
            "ledgerStats": {
                "total": len(ledger_rows),
                "open": len(ledger_rows) - ledger_done,
                "done": ledger_done,
            },
        }
    )


@router.delete(
    "/info/{project_id}",
    summary="删除项目信息（可选连同项目一起删）",
    dependencies=[Depends(require_perm("project.detail.view"))],
)
def delete_info(
    project_id: int,
    withProject: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    info = db.query(BizProjectInfo).filter(BizProjectInfo.project_id == project_id).first()
    project = db.query(BizProject).filter(BizProject.id == project_id).first()
    if not info and not project:
        return fail_response(message="记录不存在", code=4004)

    if info:
        db.delete(info)

    removed_project = False
    if withProject and project:
        used = (
            db.query(func.count(BizDaily.id))
            .filter(BizDaily.project == project.name, work_record_clause(BizDaily))
            .scalar()
            or 0
        )
        if used:
            db.commit()
            return success_response(
                data={"removedProject": False, "records": int(used)},
                message=f"信息已删除；该项目还有 {used} 条工作记录，项目本体保留",
            )
        db.delete(project)
        removed_project = True

    db.commit()
    return success_response(
        data={"removedProject": removed_project},
        message="已删除",
    )


@router.get(
    "/candidates",
    summary="还没建信息的项目（供新增时选择）",
    dependencies=[Depends(require_perm("project.detail.view"))],
)
def candidates(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    have = {i.project_id for i in db.query(BizProjectInfo.project_id).all() if i.project_id}
    rows = db.query(BizProject).order_by(BizProject.name).all()
    return success_response(
        data=[{"id": p.id, "name": p.name} for p in rows if p.id not in have]
    )


@router.post(
    "/info/reorder",
    summary="拖拽/上下移后保存排序",
    dependencies=[Depends(require_perm("project.detail.view"))],
)
def reorder_info(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ids = [int(x) for x in (body.get("projectIds") or [])]
    if not ids:
        return fail_response(message="缺少排序列表", code=4000)
    for idx, pid in enumerate(ids, start=1):
        row = db.query(BizProject).filter(BizProject.id == pid).first()
        if row:
            row.sort_order = idx
    db.commit()
    return success_response(data={"count": len(ids)}, message="排序已保存")


@router.post(
    "/info/quick",
    summary="快速修改项目状态 / 紧急度",
    dependencies=[Depends(require_perm("project.detail.view"))],
)
def quick_update(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = body.get("projectId")
    if not pid:
        return fail_response(message="缺少项目ID", code=4000)
    row = db.query(BizProject).filter(BizProject.id == pid).first()
    if not row:
        return fail_response(message="项目不存在", code=4004)
    if "status" in body:
        row.status = body["status"] or "进行中"
    if "priority" in body:
        row.priority = body["priority"] or "中"
    db.commit()
    return success_response(
        data={"projectId": pid, "status": row.status, "priority": row.priority},
        message="已更新",
    )