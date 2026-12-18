"""内置数据集：把工作记录 / 台账 / 计划 / 问题 / 项目转成可复用、可给 AI 用的数据。

设计：数据集由代码声明（code + 取数函数），不落库；
每个数据集返回 {columns, rows, digest}，digest 是给 AI 的结构化摘要。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import case, func, text
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import is_superuser, require_perm
from app.models.biz import BizDaily, BizIssue, BizLedger, BizPlan, BizProject
from app.models.user import User
from app.utils.record_scope import work_record_clause
from app.utils.response import fail_response, success_response

router = APIRouter()

MAX_ROWS = 500


def _range(body: Dict[str, Any]) -> tuple[Optional[date], Optional[date]]:
    s = (body.get("start") or "").strip()
    e = (body.get("end") or "").strip()
    try:
        d1 = date.fromisoformat(s[:10]) if s else None
    except Exception:  # noqa: BLE001
        d1 = None
    try:
        d2 = date.fromisoformat(e[:10]) if e else None
    except Exception:  # noqa: BLE001
        d2 = None
    return d1, d2


def _num(v) -> float:
    try:
        return round(float(v or 0), 2)
    except Exception:  # noqa: BLE001
        return 0.0


def _scope(q, db: Session, user: User, col):
    """非管理员只看自己"""
    if is_superuser(user, db):
        return q
    return q.filter(col == user.id)


# ---------------- 取数函数 ----------------

def ds_daily_work(db: Session, user: User, body: Dict[str, Any]) -> Dict[str, Any]:
    d1, d2 = _range(body)
    q = db.query(BizDaily)
    q = _scope(q, db, user, BizDaily.user_id)
    if d1:
        q = q.filter(BizDaily.work_date >= d1)
    if d2:
        q = q.filter(BizDaily.work_date <= d2)
    # 「记录数」统一口径：排除纯休息行；休息明细不进工作记录数据集
    q = q.filter(work_record_clause(BizDaily))
    # 先把真实总数数出来，再截断明细（否则 rowCount 会变成 500）
    total = q.count()
    # 汇总工时也走 SQL，保证与 records 一样不受 500 行截断影响
    total_hours = float(
        q.with_entities(func.coalesce(func.sum(BizDaily.actual_hours), 0)).scalar() or 0
    )
    # 项目数也按全量统计，避免明细被截断后 digest 少算
    project_total = int(
        q.with_entities(func.count(func.distinct(BizDaily.project)))
        .filter(BizDaily.project.isnot(None), BizDaily.project != "")
        .scalar()
        or 0
    )
    rows = q.order_by(BizDaily.work_date.desc()).limit(MAX_ROWS).all()
    out = []
    for r in rows:
        h = _num(getattr(r, "actual_hours", 0))
        out.append(
            {
                "日期": str(r.work_date or ""),
                "项目": r.project or "",
                "内容": (r.content or "")[:200],
                "工作类型": r.work_type or "",
                "难度": getattr(r, "difficulty", "") or "",
                "工时": h,
                "休息类型": getattr(r, "rest_type", "") or "",
            }
        )
    return {
        "columns": ["日期", "项目", "内容", "工作类型", "难度", "工时", "休息类型"],
        "rows": out,
        # rowCount 是截断前的真实总行数，truncated 表示明细是否被 MAX_ROWS 截断
        "rowCount": total,
        "truncated": total > len(out),
        "digest": {
            # 记录数用真实总数，不受 500 行截断影响
            "records": total,
            "hours": round(total_hours, 1),
            "projects": project_total,
        },
    }


def ds_daily_by_project(db: Session, user: User, body: Dict[str, Any]) -> Dict[str, Any]:
    d1, d2 = _range(body)
    q = db.query(
        BizDaily.project,
        func.count(BizDaily.id),
        func.coalesce(func.sum(BizDaily.actual_hours), 0),
    )
    q = _scope(q, db, user, BizDaily.user_id)
    if d1:
        q = q.filter(BizDaily.work_date >= d1)
    if d2:
        q = q.filter(BizDaily.work_date <= d2)
    q = q.filter(BizDaily.project.isnot(None), BizDaily.project != "")
    # 「记录数」统一口径：排除纯休息行（本数据集是工作投入视角，无休息列）
    q = q.filter(work_record_clause(BizDaily))
    all_rows = (
        q.group_by(BizDaily.project)
        .order_by(func.sum(BizDaily.actual_hours).desc())
        .all()
    )
    rows = all_rows[:MAX_ROWS]
    total = len(all_rows)
    out = [{"项目": r[0], "记录数": int(r[1] or 0), "工时": _num(r[2])} for r in rows]
    return {
        "columns": ["项目", "记录数", "工时"],
        "rows": out,
        "rowCount": total,
        "truncated": total > len(out),
        "digest": {
            "projectCount": total,
            "totalHours": round(sum(_num(r[2]) for r in all_rows), 1),
            "top": out[:5],
        },
    }


def ds_daily_by_month(db: Session, user: User, body: Dict[str, Any]) -> Dict[str, Any]:
    d1, d2 = _range(body)
    # 用 date_trunc 分组，避免 to_char 参数在 SELECT/GROUP BY 里被绑定成两个占位符
    month_col = func.date_trunc(text("'month'"), BizDaily.work_date)
    q = db.query(
        month_col,
        # 记录数排除纯休息行；工时/休息工时仍按全部行统计
        func.sum(case((work_record_clause(BizDaily), 1), else_=0)),
        func.coalesce(func.sum(BizDaily.actual_hours), 0),
        func.coalesce(func.sum(BizDaily.rest_hours), 0),
    )
    q = _scope(q, db, user, BizDaily.user_id)
    if d1:
        q = q.filter(BizDaily.work_date >= d1)
    if d2:
        q = q.filter(BizDaily.work_date <= d2)
    rows = q.group_by(month_col).order_by(month_col).all()
    out = [
        {"月份": r[0].strftime("%Y-%m") if r[0] else "", "记录数": int(r[1] or 0), "工时": _num(r[2]), "休息工时": _num(r[3])}
        for r in rows
    ]
    return {
        "columns": ["月份", "记录数", "工时", "休息工时"],
        "rows": out,
        "rowCount": len(out),
        "truncated": False,
        "digest": {
            "months": len(out),
            "totalHours": round(sum(r["工时"] for r in out), 1),
            "peak": max(out, key=lambda x: x["工时"]) if out else None,
        },
    }


def ds_ledger(db: Session, user: User, body: Dict[str, Any]) -> Dict[str, Any]:
    d1, d2 = _range(body)
    q = db.query(BizLedger)
    if d1:
        q = q.filter(BizLedger.record_date >= d1)
    if d2:
        q = q.filter(BizLedger.record_date <= d2)
    only_open = bool(body.get("onlyOpen"))
    if only_open:
        q = q.filter(BizLedger.status.notin_(["已完成", "已关闭", "已取消"]))
    total = q.count()
    rows = q.order_by(BizLedger.record_date.desc()).limit(MAX_ROWS).all()
    out = [
        {
            "日期": str(r.record_date or ""),
            "项目": r.project or "",
            "事项": (r.title or "")[:120],
            "类型": r.category or "",
            "紧急度": r.priority or "",
            "状态": r.status or "",
            "来源": getattr(r, "source", "") or "",
        }
        for r in rows
    ]
    # 状态分布按全量统计（不受 500 行明细截断影响）
    by_status: Dict[str, int] = {}
    for k, v in (
        q.with_entities(BizLedger.status, func.count(BizLedger.id))
        .group_by(BizLedger.status)
        .all()
    ):
        key = k or "未填"
        by_status[key] = by_status.get(key, 0) + int(v or 0)
    return {
        "columns": ["日期", "项目", "事项", "类型", "紧急度", "状态", "来源"],
        "rows": out,
        "rowCount": total,
        "truncated": total > len(out),
        "digest": {"total": total, "byStatus": by_status, "open": sum(v for k, v in by_status.items() if k not in ("已完成", "已关闭", "已取消"))},
    }


def ds_plan(db: Session, user: User, body: Dict[str, Any]) -> Dict[str, Any]:
    year = body.get("year")
    q = db.query(BizPlan)
    if year:
        q = q.filter(BizPlan.year == int(year))
    total = q.count()
    done = q.filter(BizPlan.result == "完成").count()
    rows = q.order_by(BizPlan.month, BizPlan.id).limit(MAX_ROWS).all()
    out = [
        {
            "月份": getattr(r, "month", None),
            "类别": getattr(r, "category", "") or "",
            "计划内容": (getattr(r, "title", "") or "")[:120],
            "结果": getattr(r, "result", "") or "",
            "实现日期": str(getattr(r, "finish_date", "") or ""),
            "用时": getattr(r, "actual_hours", None),
        }
        for r in rows
    ]
    return {
        "columns": ["月份", "类别", "计划内容", "结果", "实现日期", "用时"],
        "rows": out,
        "rowCount": total,
        "truncated": total > len(out),
        "digest": {"total": total, "done": done, "rate": round(done / total * 100, 1) if total else 0},
    }


def ds_issue(db: Session, user: User, body: Dict[str, Any]) -> Dict[str, Any]:
    q = db.query(BizIssue)
    if body.get("onlyOpen"):
        q = q.filter(BizIssue.status.notin_(["已解决", "已关闭"]))
    total = q.count()
    open_total = q.filter(BizIssue.status.notin_(["已解决", "已关闭"])).count()
    rows = q.order_by(BizIssue.id.desc()).limit(MAX_ROWS).all()
    out = [
        {
            "类别": getattr(r, "category", "") or "",
            "问题": (getattr(r, "title", "") or "")[:150],
            "严重程度": getattr(r, "severity", "") or "",
            "状态": getattr(r, "status", "") or "",
            "提出人": getattr(r, "reporter", "") or "",
        }
        for r in rows
    ]
    return {
        "columns": ["类别", "问题", "严重程度", "状态", "提出人"],
        "rows": out,
        "rowCount": total,
        "truncated": total > len(out),
        "digest": {"total": total, "open": open_total},
    }


def ds_project(db: Session, user: User, body: Dict[str, Any]) -> Dict[str, Any]:
    total = db.query(func.count(BizProject.id)).scalar() or 0
    rows = db.query(BizProject).order_by(BizProject.sort_order, BizProject.id).limit(MAX_ROWS).all()
    hours = dict(
        db.query(BizDaily.project, func.coalesce(func.sum(BizDaily.actual_hours), 0))
        .group_by(BizDaily.project)
        .all()
    )
    out = []
    for p in rows:
        out.append(
            {
                "项目": p.name or "",
                "状态": p.status or "",
                "紧急度": getattr(p, "priority", "") or "",
                "进度": getattr(p, "progress", None),
                "负责人": getattr(p, "owner", "") or "",
                "累计工时": _num(hours.get(p.name, 0)),
            }
        )
    return {
        "columns": ["项目", "状态", "紧急度", "进度", "负责人", "累计工时"],
        "rows": out,
        "rowCount": total,
        "truncated": total > len(out),
        "digest": {
            "total": total,
            "running": sum(1 for r in out if r["状态"] == "进行中"),
            "paused": sum(1 for r in out if r["状态"] == "已暂停"),
        },
    }


def ds_daily_by_type(db: Session, user: User, body: Dict[str, Any]) -> Dict[str, Any]:
    """按工作类型汇总（新增需求 / bug修复 / 维护任务 …），用于「投入构成」饼图"""
    q = db.query(
        BizDaily.work_type,
        func.count(BizDaily.id),
        func.coalesce(func.sum(BizDaily.actual_hours), 0),
    ).filter(BizDaily.rest_hours.is_(None))
    q = _scope(q, db, user, BizDaily.user_id)
    start, end = _range(body)
    if start:
        q = q.filter(BizDaily.work_date >= start)
    if end:
        q = q.filter(BizDaily.work_date <= end)
    rows = q.group_by(BizDaily.work_type).order_by(func.coalesce(func.sum(BizDaily.actual_hours), 0).desc()).all()
    data = [
        {"类型": (r[0] or "未分类"), "记录数": int(r[1] or 0), "工时": _num(r[2])}
        for r in rows
        if (r[0] or "").strip() not in ("", "学习")
    ]
    return {"columns": ["类型", "记录数", "工时"], "rows": data, "total": len(data)}


def ds_study(db: Session, user: User, body: Dict[str, Any]) -> Dict[str, Any]:
    """学习投入（work_type 或 rest 之外的学习类记录），用于「能力提升」页"""
    q = db.query(BizDaily).filter(
        (BizDaily.work_type == "学习") | (BizDaily.content.like("%学习%"))
    )
    q = _scope(q, db, user, BizDaily.user_id)
    start, end = _range(body)
    if start:
        q = q.filter(BizDaily.work_date >= start)
    if end:
        q = q.filter(BizDaily.work_date <= end)
    rows = q.order_by(BizDaily.work_date.asc()).limit(200).all()
    total_h = sum(float(r.actual_hours or 0) for r in rows)
    by_month: Dict[str, float] = {}
    for r in rows:
        if r.work_date:
            key = r.work_date.strftime("%Y-%m")
            by_month[key] = by_month.get(key, 0.0) + float(r.actual_hours or 0)
    return {
        "columns": ["月份", "学习工时"],
        "rows": [{"月份": k, "学习工时": round(v, 1)} for k, v in sorted(by_month.items())],
        "total_hours": round(total_h, 1),
        "days": len({r.work_date for r in rows if r.work_date}),
        "samples": [{"日期": str(r.work_date), "内容": (r.content or "")[:40]} for r in rows[-12:]],
    }


DATASETS: Dict[str, Dict[str, Any]] = {
    "daily_work": {
        "name": "工作记录明细",
        "desc": "日常记录逐条明细（日期/项目/内容/类型/工时），适合写周报正文与举例",
        "fn": ds_daily_work,
        "fields": ["日期", "项目", "内容", "工作类型", "难度", "工时", "休息类型"],
        "range": True,
    },
    "daily_by_project": {
        "name": "按项目汇总工时",
        "desc": "项目维度的记录数与工时，适合做「主要投入」页",
        "fn": ds_daily_by_project,
        "fields": ["项目", "记录数", "工时"],
        "range": True,
    },
    "daily_by_month": {
        "name": "按月工时趋势",
        "desc": "每个月的记录数、工时、休息工时，适合做趋势图页",
        "fn": ds_daily_by_month,
        "fields": ["月份", "记录数", "工时", "休息工时"],
        "range": True,
    },
    "ledger": {
        "name": "工作台账",
        "desc": "待办/缺失功能/风险台账，适合做「问题与风险」页",
        "fn": ds_ledger,
        "fields": ["日期", "项目", "事项", "类型", "紧急度", "状态", "来源"],
        "range": True,
    },
    "plan": {
        "name": "年度计划执行",
        "desc": "年度计划条目与完成情况，适合做「目标达成」页",
        "fn": ds_plan,
        "fields": ["月份", "类别", "计划内容", "结果", "实现日期", "用时"],
        "range": False,
    },
    "issue": {
        "name": "问题记录",
        "desc": "已记录的问题与解决情况",
        "fn": ds_issue,
        "fields": ["类别", "问题", "严重程度", "状态", "提出人"],
        "range": False,
    },
    "daily_by_type": {
        "name": "按工作类型汇总",
        "desc": "新增需求 / bug修复 / 维护任务等类型的工时占比，适合做构成饼图",
        "fn": ds_daily_by_type,
        "fields": ["类型", "记录数", "工时"],
        "range": True,
    },
    "study": {
        "name": "学习投入",
        "desc": "学习类记录的月度工时与样例，适合做「能力提升」页",
        "fn": ds_study,
        "fields": ["月份", "学习工时"],
        "range": True,
    },
    "project": {
        "name": "项目看板",
        "desc": "项目状态、进度、累计工时",
        "fn": ds_project,
        "fields": ["项目", "状态", "紧急度", "进度", "负责人", "累计工时"],
        "range": False,
    },
}


@router.get(
    "/list",
    summary="数据集列表（内置）",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def list_datasets():
    items = [
        {
            "code": code,
            "name": cfg["name"],
            "desc": cfg["desc"],
            "fields": cfg["fields"],
            "range": cfg["range"],
        }
        for code, cfg in DATASETS.items()
    ]
    return success_response(data=items)


@router.post(
    "/preview",
    summary="预览数据集取数结果",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def preview_dataset(
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    code = (body.get("code") or "").strip()
    cfg = DATASETS.get(code)
    if not cfg:
        return fail_response(message=f"未知数据集：{code}", code=4000)
    try:
        data = cfg["fn"](db, current_user, body)
    except Exception as e:  # noqa: BLE001
        return fail_response(message=f"取数失败：{e}"[:200], code=4001)
    rows = data.get("rows") or []
    limit = int(body.get("limit") or 20)
    return success_response(
        data={
            "code": code,
            "name": cfg["name"],
            "columns": data.get("columns") or [],
            "rows": rows[:limit],
            # rowCount/truncated 透传取数函数给出的真实总数与截断标记
            "rowCount": int(data.get("rowCount", len(rows))),
            "truncated": bool(data.get("truncated", False)),
            "digest": data.get("digest") or {},
        }
    )
