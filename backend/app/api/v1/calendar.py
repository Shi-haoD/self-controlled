"""日历：月视图（工作日/周末/法定节假日 + 日常记录 + 日程）+ 全局提醒"""

import json
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import is_superuser, require_perm
from app.models.biz import BizCalendarEvent, BizDaily, BizLeaveQuota, BizLedger
from app.models.user import User
from app.utils.record_scope import sum_rest_hours
from app.utils.response import fail_response, success_response

router = APIRouter()

WEEK_NAMES = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

# chinese_calendar 返回的是英文节日名，转成中文
HOLIDAY_CN = {
    "New Year's Day": "元旦",
    "Spring Festival": "春节",
    "Tomb-sweeping Day": "清明节",
    "Labour Day": "劳动节",
    "Dragon Boat Festival": "端午节",
    "Mid-autumn Festival": "中秋节",
    "National Day": "国庆节",
    "National Day and Mid-autumn Festival": "国庆节、中秋节",
    "National Day and Mid-Autumn Festival": "国庆节、中秋节",
}


def _cn_holiday(name: str) -> str:
    if not name:
        return ""
    return HOLIDAY_CN.get(name, name)


def _attachments(raw):
    """attachments 存的是 JSON 字符串，这里还原成数组"""
    if not raw:
        return []
    if isinstance(raw, list):
        return raw
    try:
        val = json.loads(raw)
        if isinstance(val, list):
            return val
    except Exception:
        pass
    # 兼容历史数据：早期写成 Python repr（单引号），用 literal_eval 兜底
    try:
        import ast as _ast

        val = _ast.literal_eval(raw)
        return val if isinstance(val, list) else []
    except Exception:
        return []


def _day_kind(d: date) -> Dict[str, Any]:
    """判断某天是工作日 / 周末 / 法定节假日 / 调休补班"""
    is_holiday = False
    is_workday = True
    name = ""
    try:
        import chinese_calendar as cn

        is_holiday = cn.is_holiday(d)
        is_workday = cn.is_workday(d)
        if is_holiday:
            try:
                detail = cn.get_holiday_detail(d)
                name = _cn_holiday(detail[1] or "")
            except Exception:
                name = ""
    except Exception:
        is_holiday = d.weekday() >= 5
        is_workday = not is_holiday

    weekend = d.weekday() >= 5
    if is_workday and weekend:
        kind = "makeup"                       # 调休补班（周末上班）
    elif weekend and not is_workday:
        # 周末：有节日名才算节假日，否则就是普通周末
        kind = "holiday" if name else "weekend"
    elif is_holiday and not is_workday:
        kind = "holiday"                      # 工作日的法定节假日
    else:
        kind = "work"                         # 工作日

    return {
        "date": d.isoformat(),
        "day": d.day,
        "weekday": d.weekday(),
        "weekName": WEEK_NAMES[d.weekday()],
        "kind": kind,
        "holidayName": name,
        "isWorkday": bool(is_workday),
    }


@router.get("/month", summary="日历月视图", dependencies=[Depends(require_perm("work.daily.view"))])
async def month_view(
    year: int = Query(None),
    month: int = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    today = date.today()
    y = year or today.year
    m = month or today.month

    first = date(y, m, 1)
    if m == 12:
        last = date(y, 12, 31)
    else:
        last = date(y, m + 1, 1) - timedelta(days=1)

    days: List[Dict[str, Any]] = []
    d = first
    while d <= last:
        days.append(_day_kind(d))
        d += timedelta(days=1)

    # 日常记录按天汇总（非管理员只看自己的记录）
    q = db.query(BizDaily).filter(BizDaily.work_date >= first, BizDaily.work_date <= last)
    if not is_superuser(current_user, db):
        q = q.filter(BizDaily.user_id == current_user.id)
    rows = q.all()
    by_day: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if not r.work_date:
            continue
        key = r.work_date.isoformat()
        item = by_day.setdefault(
            key,
            {"hours": 0.0, "restHours": 0.0, "count": 0, "projects": [], "items": [], "restTypes": [], "restSources": []},
        )
        item["hours"] = round(item["hours"] + float(r.actual_hours or 0), 1)
        item["restHours"] = round(item["restHours"] + float(r.rest_hours or 0), 1)
        item["count"] += 1
        if r.rest_type:
            item.setdefault("restTypes", [])
            if r.rest_type not in item["restTypes"]:
                item["restTypes"].append(r.rest_type)
            src = "手填"
            rm = (r.remark or "")
            if "自动化" in rm:
                src = "自动补"
            elif "导入" in rm:
                src = "导入"
            if src not in item["restSources"]:
                item["restSources"].append(src)
        if r.project and r.project not in item["projects"]:
            item["projects"].append(r.project)
        item["items"].append(
            {
                "id": r.id,
                "project": r.project,
                "content": r.content,
                "hours": float(r.actual_hours or 0),
                "restType": r.rest_type,
                "restHours": float(r.rest_hours or 0),
                "workType": r.work_type,
                "difficulty": r.difficulty,
                "urgency": r.urgency,
                "planHours": float(r.plan_hours or 0),
                "remark": r.remark,
                "attachments": _attachments(r.attachments),
            }
        )

    # 休息天数口径：按 8 小时/天折算；「休息天数」不再包含请假，
    # 请假单独用 leaveDays 表示，避免半天假同时算进休息与请假（重复计数）。
    rest_only_hours, leave_hours_total = sum_rest_hours(rows)
    rest_hours_total = round(rest_only_hours + leave_hours_total, 1)

    # 日程：按创建人隔离（biz_calendar_event 只有 username 字段，按登录名过滤）
    ev_q = db.query(BizCalendarEvent).filter(
        BizCalendarEvent.event_date >= first, BizCalendarEvent.event_date <= last
    )
    if not is_superuser(current_user, db):
        ev_q = ev_q.filter(BizCalendarEvent.username == current_user.username)
    events = ev_q.order_by(BizCalendarEvent.event_date, BizCalendarEvent.start_time).all()
    ev_by_day: Dict[str, List[Dict[str, Any]]] = {}
    for e in events:
        key = e.event_date.isoformat()
        ev_by_day.setdefault(key, []).append(
            {
                "id": e.id,
                "title": e.title,
                "color": e.color or "#3B82F6",
                "category": e.category,
                "startTime": e.start_time,
                "endTime": e.end_time,
                "desc": e.desc,
                "remindAt": e.remind_at.isoformat() if e.remind_at else None,
                "remindDone": bool(e.remind_done),
            }
        )

    # 工作台账：按 record_date 落到日历上（团队共用，不做用户隔离）
    led_rows = (
        db.query(BizLedger)
        .filter(BizLedger.record_date >= first, BizLedger.record_date <= last)
        .order_by(BizLedger.record_date, BizLedger.id)
        .all()
    )
    led_by_day: Dict[str, List[Dict[str, Any]]] = {}
    for r in led_rows:
        if not r.record_date:
            continue
        key = r.record_date.isoformat()
        led_by_day.setdefault(key, []).append(
            {
                "id": r.id,
                "title": r.title,
                "project": r.project,
                "category": r.category,
                "priority": r.priority,
                "status": r.status,
                "source": r.source,
                "detail": r.detail,
                "ownerNames": r.owner_names,
                "createdBy": getattr(r, "created_by", None),
                "canEdit": bool(
                    (current_user.username or "") == "admin"
                    or not getattr(r, "created_by", None)
                    or int(getattr(r, "created_by", 0) or 0) == int(current_user.id)
                ),
                "done": (r.status or "") in ("已解决", "已完成", "关闭", "已关闭"),
            }
        )

    for day in days:
        key = day["date"]
        rec = by_day.get(key, {})
        day["record"] = {
            "hours": rec.get("hours", 0.0),
            "restHours": rec.get("restHours", 0.0),
            "count": rec.get("count", 0),
            "projects": rec.get("projects", [])[:3],
            "restTypes": rec.get("restTypes", []),
            "restSource": (rec.get("restSources") or [""])[0] if rec.get("restSources") else "",
            "restSources": rec.get("restSources", []),
        }
        day["items"] = rec.get("items", [])
        day["events"] = ev_by_day.get(key, [])
        day["ledgers"] = led_by_day.get(key, [])
        day["ledgerCount"] = len(day["ledgers"])
        day["ledgerOpen"] = sum(1 for x in day["ledgers"] if not x.get("done"))
        day["isToday"] = key == today.isoformat()

    return success_response(
        data={
            "year": y,
            "month": m,
            "days": days,
            "summary": {
                "workDays": sum(1 for x in days if x["kind"] == "work"),
                "weekendDays": sum(1 for x in days if x["kind"] == "weekend"),
                "holidayDays": sum(1 for x in days if x["kind"] == "holiday"),
                "makeupDays": sum(1 for x in days if x["kind"] == "makeup"),
                "hours": round(sum(x["record"]["hours"] for x in days), 1),
                "restHours": rest_hours_total,
                "restHoursOnly": rest_only_hours,
                "leaveHours": leave_hours_total,
                "eventCount": len(events),
                "ledgerCount": len(led_rows),
                "ledgerOpen": sum(1 for x in led_rows if (x.status or "") not in ("已解决", "已完成", "关闭", "已关闭")),
                "restDays": round(rest_only_hours / 8, 1),
                "leaveDays": round(leave_hours_total / 8, 1),
                "leaves": _leave_summary(db, current_user, y),
                "leaveReminder": _leave_reminder(db, getattr(current_user, "username", ""), y),
                "leaveTypes": list(LEAVE_TYPES),
            },
        }
    )


@router.post(
    "/events",
    summary="新增日程",
    dependencies=[Depends(require_perm("work.daily.create"))],
)
async def create_event(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not body.get("title") or not body.get("event_date"):
        return fail_response(message="标题和日期不能为空", code=4000)
    remind_at = None
    if body.get("remindAt"):
        try:
            remind_at = datetime.fromisoformat(str(body["remindAt"]).replace("Z", ""))
        except Exception:
            remind_at = None
    row = BizCalendarEvent(
        title=str(body["title"])[:200],
        event_date=date.fromisoformat(str(body["event_date"])[:10]),
        start_time=body.get("startTime") or None,
        end_time=body.get("endTime") or None,
        color=body.get("color") or "#3B82F6",
        category=body.get("category") or "日程",
        desc=body.get("desc") or None,
        remind_at=remind_at,
        remind_advance=int(body.get("remindAdvance") or 0),
        remind_done=False,
        username=getattr(current_user, "username", None),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return success_response(data={"id": row.id}, message="已添加")


@router.put(
    "/events/{eid}",
    summary="修改日程",
    dependencies=[Depends(require_perm("work.daily.update"))],
)
async def update_event(
    eid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(BizCalendarEvent).filter(BizCalendarEvent.id == eid).first()
    if not row:
        return fail_response(message="日程不存在", code=4004)
    # 归属校验：非超级管理员只能改自己的日程
    if not is_superuser(current_user, db) and (row.username or "") != (current_user.username or ""):
        return fail_response(message="无权修改他人的日程", code=4003)
    for k in ("title", "start_time", "end_time", "color", "category", "desc"):
        if k in body:
            setattr(row, k, body[k] or None)
    if "event_date" in body and body["event_date"]:
        row.event_date = date.fromisoformat(str(body["event_date"])[:10])
    if "remindAt" in body:
        if body["remindAt"]:
            try:
                row.remind_at = datetime.fromisoformat(str(body["remindAt"]).replace("Z", ""))
                row.remind_done = False
            except Exception:
                row.remind_at = None
        else:
            row.remind_at = None
    db.commit()
    return success_response(data={"id": row.id}, message="已保存")


@router.delete(
    "/events/{eid}",
    summary="删除日程",
    dependencies=[Depends(require_perm("work.daily.delete"))],
)
async def delete_event(
    eid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(BizCalendarEvent).filter(BizCalendarEvent.id == eid).first()
    if not row:
        return fail_response(message="日程不存在", code=4004)
    # 归属校验：非超级管理员只能删自己的日程
    if not is_superuser(current_user, db) and (row.username or "") != (current_user.username or ""):
        return fail_response(message="无权删除他人的日程", code=4003)
    db.delete(row)
    db.commit()
    return success_response(message="已删除")


@router.get("/reminders/due", summary="到期提醒（全局轮询）")
async def due_reminders(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    now = datetime.now()
    q = db.query(BizCalendarEvent).filter(
        BizCalendarEvent.remind_at.isnot(None),
        BizCalendarEvent.remind_at <= now,
        BizCalendarEvent.remind_done.is_(False),
    )
    # 提醒按归属隔离：非超级管理员只看到自己日程的提醒
    if not is_superuser(current_user, db):
        q = q.filter(BizCalendarEvent.username == current_user.username)
    rows = q.order_by(BizCalendarEvent.remind_at).limit(20).all()
    return success_response(
        data=[
            {
                "id": r.id,
                "title": r.title,
                "date": r.event_date.isoformat() if r.event_date else "",
                "startTime": r.start_time,
                "color": r.color,
                "category": r.category,
                "desc": r.desc,
                "remindAt": r.remind_at.isoformat() if r.remind_at else None,
            }
            for r in rows
        ]
    )


@router.post("/reminders/{eid}/ack", summary="标记提醒已读")
async def ack_reminder(
    eid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(BizCalendarEvent).filter(BizCalendarEvent.id == eid).first()
    if not row:
        return fail_response(message="不存在", code=4004)
    row.remind_done = True
    db.commit()
    return success_response(message="ok")


@router.get("/reminders/upcoming", summary="未来 30 天提醒列表")
async def upcoming(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    today = date.today()
    q = db.query(BizCalendarEvent).filter(
        BizCalendarEvent.remind_at.isnot(None),
        BizCalendarEvent.remind_done.is_(False),
        BizCalendarEvent.event_date >= today,
    )
    if not is_superuser(current_user, db):
        q = q.filter(BizCalendarEvent.username == current_user.username)
    rows = q.order_by(BizCalendarEvent.remind_at).limit(50).all()
    return success_response(
        data=[
            {
                "id": r.id,
                "title": r.title,
                "date": r.event_date.isoformat(),
                "remindAt": r.remind_at.isoformat() if r.remind_at else None,
                "color": r.color,
            }
            for r in rows
        ]
    )

# ---------------- 假期额度（法定年假 / 公司福利假 / 调休） ----------------
LEAVE_KINDS = [
    {"kind": "annual", "name": "法定年假", "field": "annual_hours", "types": ("年假", "法定年假"), "refresh": "yearly"},
    {"kind": "welfare", "name": "公司福利假", "field": "welfare_hours", "types": ("公司福利假", "福利假"), "refresh": "yearly"},
    {"kind": "comp", "name": "调休", "field": "comp_hours", "types": ("调休", "补休"), "refresh": "never"},
]
LEAVE_DEFAULTS = {"annual_hours": 40.0, "welfare_hours": 24.0, "comp_hours": 0.0}
LEAVE_TYPES = tuple(t for k in LEAVE_KINDS for t in k["types"])


def _quota_row(db, username: str, year: int):
    try:
        return (
            db.query(BizLeaveQuota)
            .filter(BizLeaveQuota.username == username, BizLeaveQuota.year == int(year))
            .first()
        )
    except Exception:  # noqa: BLE001
        return None


def _leave_summary(db, user, year: int) -> list:
    username = user if isinstance(user, str) else getattr(user, "username", "")
    uid = None if isinstance(user, str) else getattr(user, "id", None)
    disp = None if isinstance(user, str) else getattr(user, "real_name", None)
    row = _quota_row(db, username, year)
    from sqlalchemy import or_
    owners = []
    if uid is not None:
        owners.append(BizDaily.user_id == uid)
    for name in {username, disp}:
        if name:
            owners.append(BizDaily.user_name == name)
    year_cond = func.extract("year", BizDaily.work_date) == year

    def _sum(extra=None, col=None):
        try:
            conds = [year_cond]
            if extra is not None:
                conds.append(extra)
            if owners:
                conds.append(or_(*owners))
            c = col if col is not None else BizDaily.rest_hours
            return float(db.query(func.coalesce(func.sum(c), 0)).filter(*conds).scalar() or 0)
        except Exception:  # noqa: BLE001
            return 0.0

    out = []
    for k in LEAVE_KINDS:
        raw = getattr(row, k["field"], None) if row is not None else None
        manual = float(raw if raw is not None else LEAVE_DEFAULTS[k["field"]])
        overtime = 0.0
        if k["kind"] == "comp":
            overtime = _sum(BizDaily.rest_type.like("%加班%"),
                            func.coalesce(BizDaily.actual_hours, BizDaily.rest_hours, 0))
            total = round(overtime + manual, 1)
        else:
            total = manual
        used = _sum(BizDaily.rest_type.in_(k["types"]))
        left = round(total - used, 1)
        out.append({
            "kind": k["kind"], "name": k["name"],
            "total": round(total, 1), "used": round(used, 1), "left": left,
            "total_days": round(total / 8, 2), "used_days": round(used / 8, 2), "left_days": round(left / 8, 2),
            "unit": "day", "step_days": 0.5, "refresh": k["refresh"],
            "overtime_days": round(overtime / 8, 2),
            "manual_days": round(manual / 8, 2),
        })
    return out


def _leave_reminder(db, username: str, year: int):
    """年底提醒：当年 12 月提示年假/福利假即将清零。"""
    try:
        today = date.today()
        if int(year) != today.year or today.month != 12:
            return None
        items = _leave_summary(db, username, year)
        hot = [x for x in items if x["kind"] in ("annual", "welfare") and x["left"] > 0]
        if not hot:
            return None
        parts = "、".join(f"{x['name']} {x['left_days']:g} 天" for x in hot)
        return {"level": "warn", "text": f"{parts} 将于 1 月 1 日清零，记得安排用掉"}
    except Exception:  # noqa: BLE001
        return None


@router.put("/leaves", summary="保存假期额度（法定年假 / 公司福利假 / 调休）")
async def save_leaves(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    year = int(body.get("year") or date.today().year)
    row = _quota_row(db, current_user.username, year)
    if not row:
        row = BizLeaveQuota(username=current_user.username, year=year)
        db.add(row)
    try:
        def _hours(hkey: str, dkey: str) -> float:
            if dkey in body and body.get(dkey) is not None:
                return round(float(body[dkey]) * 8, 2)
            return float(body.get(hkey, LEAVE_DEFAULTS[hkey]))

        row.annual_hours = _hours("annual_hours", "annual_days")
        row.welfare_hours = _hours("welfare_hours", "welfare_days")
        row.comp_hours = _hours("comp_hours", "comp_days")
        row.remark = body.get("remark")
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return fail_response(message=f"保存假期额度失败: {exc}")
    return success_response(_leave_summary(db, current_user, year), "已保存")
