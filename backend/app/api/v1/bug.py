"""Bug 管理：附件上传 + 状态流转 + 项目看板"""

import json
import os
import uuid
from datetime import date, datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import require_perm
from app.models.biz import BizBug, BizDaily, BizPlan, BizProject
from app.models.user import User
from app.utils.record_scope import work_record_clause
from app.utils.response import fail_response, success_response

router = APIRouter()

UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/app/uploads")
BUG_DIR = os.path.join(UPLOAD_DIR, "bugs")

STATUS_FLOW = ["新建", "修改中", "待回归", "已回归", "关闭"]


def _ensure():
    os.makedirs(BUG_DIR, exist_ok=True)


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


@router.post(
    "/upload",
    summary="上传 Bug 附件/图片",
    dependencies=[Depends(require_perm("work.daily.create"))],
)
async def upload(
    file: UploadFile = File(...),
    kind: str = Form("file"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _ensure()
    raw = await file.read()
    if not raw:
        return fail_response(message="文件为空", code=4000)
    if len(raw) > 20 * 1024 * 1024:
        return fail_response(message="文件超过 20MB", code=4000)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    stored = f"{stamp}-{uuid.uuid4().hex[:6]}-{_safe(file.filename or 'file')}"
    with open(os.path.join(BUG_DIR, stored), "wb") as f:
        f.write(raw)
    return success_response(
        data={
            "name": file.filename,
            "url": f"/uploads/bugs/{stored}",
            "size": len(raw),
            "kind": kind,
            "contentType": file.content_type,
        },
        message="已上传",
    )


@router.get(
    "/list",
    summary="Bug 列表",
    dependencies=[Depends(require_perm("work.daily.view"))],
)
async def bug_list(
    project: Optional[str] = None,
    status: Optional[str] = None,
    keyword: Optional[str] = None,
    page: int = 1,
    pageSize: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(BizBug)
    if project:
        q = q.filter(BizBug.project_name == project)
    if status:
        q = q.filter(BizBug.status == status)
    if keyword:
        like = f"%{keyword}%"
        q = q.filter((BizBug.title.like(like)) | (BizBug.desc.like(like)))
    total = q.count()
    rows = (
        q.order_by(BizBug.update_time.desc(), BizBug.id.desc())
        .offset((page - 1) * pageSize)
        .limit(pageSize)
        .all()
    )

    def one(b: BizBug) -> Dict[str, Any]:
        def parse(v):
            if not v:
                return []
            try:
                return json.loads(v)
            except Exception:
                return []

        return {
            "id": b.id,
            "title": b.title,
            "project_id": b.project_id,
            "project_name": b.project_name,
            "module": b.module,
            "severity": b.severity,
            "priority": b.priority,
            "status": b.status,
            "reporter": b.reporter,
            "assignee": b.assignee,
            "verifier": b.verifier,
            "found_date": b.found_date.isoformat() if b.found_date else None,
            "fix_date": b.fix_date.isoformat() if b.fix_date else None,
            "verify_date": b.verify_date.isoformat() if b.verify_date else None,
            "desc": b.desc,
            "fix_note": b.fix_note,
            "verify_note": b.verify_note,
            "attachments": parse(b.attachments),
            "images": parse(b.images),
            "remark": b.remark,
            "create_time": b.create_time.isoformat() if b.create_time else None,
            "update_time": b.update_time.isoformat() if b.update_time else None,
        }

    return success_response(data={"total": total, "items": [one(b) for b in rows]})


@router.post(
    "/save",
    summary="新建/修改 Bug",
    dependencies=[Depends(require_perm("work.daily.update"))],
)
async def bug_save(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    bid = body.get("id")
    row = db.query(BizBug).filter(BizBug.id == bid).first() if bid else None
    if bid and not row:
        return fail_response(message="Bug 不存在", code=4004)
    if not row:
        row = BizBug(status="新建")
        db.add(row)

    for k in ("title", "module", "severity", "priority", "status", "reporter", "assignee",
              "verifier", "desc", "fix_note", "verify_note", "remark", "project_name"):
        if k in body:
            setattr(row, k, body[k])
    if "project_id" in body:
        row.project_id = body["project_id"]
    for k in ("found_date", "fix_date", "verify_date"):
        if k in body and body[k]:
            try:
                setattr(row, k, date.fromisoformat(str(body[k])[:10]))
            except Exception:
                pass
    for k in ("attachments", "images"):
        if k in body:
            v = body[k]
            setattr(row, k, json.dumps(v, ensure_ascii=False) if isinstance(v, list) else (v or None))
    if not row.found_date:
        row.found_date = date.today()

    db.commit()
    db.refresh(row)
    return success_response(data={"id": row.id}, message="已保存")


@router.post(
    "/{bid}/transition",
    summary="Bug 状态流转：发起 -> 修改 -> 回归",
    dependencies=[Depends(require_perm("work.daily.update"))],
)
async def bug_transition(
    bid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(BizBug).filter(BizBug.id == bid).first()
    if not row:
        return fail_response(message="Bug 不存在", code=4004)

    to = body.get("to")
    if to not in STATUS_FLOW:
        return fail_response(message="状态不合法", code=4000)

    label = getattr(current_user, "real_name", None) or getattr(current_user, "username", "")
    if to == "修改中":
        row.assignee = row.assignee or label
        row.status = "修改中"
    elif to == "待回归":
        row.status = "待回归"
        row.fix_date = row.fix_date or date.today()
        if body.get("fix_note"):
            row.fix_note = body["fix_note"]
    elif to == "已回归":
        row.status = "已回归"
        row.verify_date = row.verify_date or date.today()
        row.verifier = row.verifier or label
        if body.get("verify_note"):
            row.verify_note = body["verify_note"]
    elif to == "关闭":
        row.status = "关闭"
    else:
        row.status = "新建"

    db.commit()
    return success_response(data={"id": row.id, "status": row.status}, message=f"已转为「{row.status}」")


@router.delete(
    "/{bid}",
    summary="删除 Bug",
    dependencies=[Depends(require_perm("work.daily.delete"))],
)
async def bug_delete(
    bid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(BizBug).filter(BizBug.id == bid).first()
    if not row:
        return fail_response(message="Bug 不存在", code=4004)
    db.delete(row)
    db.commit()
    return success_response(message="已删除")


def _ids_of(raw):
    """owner_ids / dept_ids 是 JSON 字符串，转成 int 数组"""
    if not raw:
        return []
    if isinstance(raw, list):
        return [int(x) for x in raw if str(x).strip().isdigit()]
    try:
        v = json.loads(raw)
        return [int(x) for x in v] if isinstance(v, list) else []
    except Exception:
        return []


@router.get(
    "/project-board",
    summary="项目管理看板（周期/工时/Bug/计划）",
    dependencies=[Depends(require_perm("work.daily.view"))],
)
async def project_board(
    year: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 看板显示全部项目（含「已废弃」），由前端按状态筛选
    # 顺序与「项目信息」页一致（未设置排序的排最后，再按 id）
    from app.api.v1.biz import project_order_key

    projects = db.query(BizProject).order_by(*project_order_key()).all()

    # 工时 / 记录数 / 最近工作：可按年份过滤（year 为空 = 全部年份）
    hours_q = db.query(BizDaily.project, func.sum(BizDaily.actual_hours))
    # 「记录数」统一口径：排除纯休息行（rest_hours > 0 且 content 为空），见 utils/record_scope
    records_q = db.query(BizDaily.project, func.count(BizDaily.id)).filter(
        work_record_clause(BizDaily)
    )
    last_q = db.query(BizDaily.project, func.max(BizDaily.work_date))
    if year:
        from sqlalchemy import extract as _extract

        cond = _extract("year", BizDaily.work_date) == int(year)
        hours_q = hours_q.filter(cond)
        records_q = records_q.filter(cond)
        last_q = last_q.filter(cond)
    hours = dict(hours_q.group_by(BizDaily.project).all())
    records = dict(records_q.group_by(BizDaily.project).all())
    last_work = dict(last_q.group_by(BizDaily.project).all())
    bugs_total = dict(
        db.query(BizBug.project_name, func.count(BizBug.id)).group_by(BizBug.project_name).all()
    )
    bugs_open = dict(
        db.query(BizBug.project_name, func.count(BizBug.id))
        .filter(BizBug.status.in_(["新建", "修改中", "待回归"]))
        .group_by(BizBug.project_name)
        .all()
    )

    # 看板「计划」：BizPlan 只有 year / month / category / title 等字段，没有 project
    # （也没有 project_id）可关联，无法按项目统计计划，所以 per-project 一律为 0；
    # 改为在 summary 里给出「本年计划完成情况」（年度维度是真实可用的）。
    plan_year = int(year or date.today().year)
    plan_rows = db.query(BizPlan).filter(BizPlan.year == plan_year).all()
    plans_total = len(plan_rows)
    plans_done = len([x for x in plan_rows if (x.result or "") in ("完成", "已完成")])
    plan_by_project: Dict[str, int] = {}

    out = []
    today = date.today()
    for p in projects:
        h = float(hours.get(p.name) or 0)
        b_total = int(bugs_total.get(p.name) or 0)
        b_open = int(bugs_open.get(p.name) or 0)
        s = p.start_date
        e = p.end_date
        cycle = ""
        if s and e:
            cycle = f"{(e - s).days} 天"
        remain = (e - today).days if e else None
        out.append(
            {
                "id": p.id,
                "name": p.name,
                "code": p.code,
                "owner": p.owner,
                "dept": p.dept,
                "status": p.status,
                "priority": p.priority,
                "progress": p.progress or 0,
                "startDate": s.isoformat() if s else None,
                "endDate": e.isoformat() if e else None,
                "ownerIds": _ids_of(p.owner_ids),
                "deptIds": _ids_of(p.dept_ids),
                "cycle": cycle,
                "remainDays": remain,
                "hours": round(h, 1),
                "records": int(records.get(p.name) or 0),
                "lastWork": last_work.get(p.name).isoformat() if last_work.get(p.name) else None,
                "bugsTotal": b_total,
                "bugsOpen": b_open,
                "plans": plan_by_project.get(p.name, 0),
                "onlineUrl": p.online_url,
            }
        )
    out.sort(key=lambda x: (-x["bugsOpen"], x["remainDays"] if x["remainDays"] is not None else 9999))
    return success_response(
        data={
            "projects": out,
            "summary": {
                "total": len(out),
                "doing": len([x for x in out if x["status"] == "进行中"]),
                "maintain": len([x for x in out if x["status"] == "维护中"]),
                "done": len([x for x in out if x["status"] == "已完成"]),
                "paused": len([x for x in out if x["status"] == "已暂停"]),
                "scrapped": len([x for x in out if x["status"] == "已废弃"]),
                "bugsOpen": sum(x["bugsOpen"] for x in out),
                "hours": round(sum(x["hours"] for x in out), 1),
                "planYear": plan_year,
                "plansTotal": plans_total,
                "plansDone": plans_done,
            },
        }
    )
