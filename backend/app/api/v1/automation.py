"""AI 助手 · 自动化中心
触发器（每天/每周/每月/间隔） + 条件 + 动作（休息日填报 / 工时汇总 / 台账提醒 / 项目僵化 / 计划提醒）
"""

import asyncio
import json
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import Column, Date, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import require_perm
from app.models.base import Base
from app.models.biz import BizDaily, BizLedger, BizPlan, BizProject, BizSiteContent, BizLearn
from app.models.notification import SysMessage
from app.models.user import User
from app.services import ai_provider_catalog
from app.utils.response import fail_response, success_response

router = APIRouter()


class BizAutoJob(Base):
    """自动化任务：触发器 + 条件 + 动作"""

    __tablename__ = "biz_auto_job"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False)
    action_type = Column(String(50), nullable=False, comment="动作类型")
    trigger_type = Column(String(30), default="daily", comment="daily/weekly/monthly/interval")
    trigger_config = Column(Text, comment="JSON：{time:'10:00',weekday:1,day:1,minutes:60}")
    condition_config = Column(Text, comment="JSON 条件")
    action_config = Column(Text, comment="JSON 动作参数")
    enabled = Column(Integer, default=1)
    remark = Column(String(300))
    # 兼容旧字段
    code = Column(String(50), comment="旧字段：任务类型")
    run_time = Column(String(10), default="10:00")
    config = Column(Text)
    last_run_at = Column(DateTime)
    last_status = Column(String(20))
    last_message = Column(String(500))
    create_time = Column(DateTime, server_default=func.now())
    update_time = Column(DateTime, server_default=func.now(), onupdate=func.now())


class BizAutoLog(Base):
    __tablename__ = "biz_auto_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(Integer, index=True)
    job_name = Column(String(100))
    status = Column(String(20))
    message = Column(String(1000))
    create_time = Column(DateTime, server_default=func.now())


class BizRestDay(Base):
    """特殊休息日（周末之外）"""

    __tablename__ = "biz_rest_day"

    id = Column(Integer, primary_key=True, autoincrement=True)
    day = Column(Date, nullable=False, index=True)
    rest_type = Column(String(30), default="双休")
    hours = Column(Integer, default=8)
    remark = Column(String(200))
    create_time = Column(DateTime, server_default=func.now())


# ---------------------------------------------------------------------------
# 元数据：给前端渲染「触发器 / 动作」表单
# ---------------------------------------------------------------------------
TRIGGERS = [
    {
        "value": "daily",
        "label": "每天定时",
        "fields": [{"key": "time", "label": "执行时间", "type": "time", "default": "10:00"}],
    },
    {
        "value": "weekly",
        "label": "每周定时",
        "fields": [
            {"key": "weekday", "label": "星期", "type": "select", "options": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"], "default": "周一"},
            {"key": "time", "label": "执行时间", "type": "time", "default": "09:00"},
        ],
    },
    {
        "value": "monthly",
        "label": "每月定时",
        "fields": [
            {"key": "day", "label": "几号", "type": "number", "default": 1, "min": 1, "max": 28},
            {"key": "time", "label": "执行时间", "type": "time", "default": "09:00"},
        ],
    },
    {
        "value": "interval",
        "label": "固定间隔",
        "fields": [{"key": "minutes", "label": "间隔（分钟）", "type": "number", "default": 60, "min": 5, "max": 1440}],
    },
]

ACTIONS = [
    {
        "value": "rest_fill",
        "label": "休息日自动填报",
        "desc": "如果当天是休息日（周末或特殊休息日），自动补一条休息记录",
        "fields": [
            {"key": "weekendRestType", "label": "周末休息类型", "type": "select", "options": ["双休", "单休", "法定节假日"], "default": "双休"},
            {"key": "weekendHours", "label": "工时", "type": "number", "default": 8},
            {"key": "skipIfExists", "label": "已有记录则跳过", "type": "switch", "default": True},
        ],
    },
    {
        "value": "daily_summary",
        "label": "每日工时汇总",
        "desc": "统计当天的工作记录条数与工时，写入日志，可选发系统消息",
        "fields": [
            {"key": "notify", "label": "发系统消息", "type": "switch", "default": False},
        ],
    },
    {
        "value": "ledger_remind",
        "label": "台账逾期提醒",
        "desc": "把超过 N 天仍「待处理」的台账汇总提醒",
        "fields": [
            {"key": "days", "label": "超过天数", "type": "number", "default": 7},
            {"key": "limit", "label": "最多列几条", "type": "number", "default": 10},
            {"key": "notify", "label": "发系统消息", "type": "switch", "default": True},
        ],
    },
    {
        "value": "project_stale",
        "label": "项目长期无记录 → 标记已暂停",
        "desc": "「进行中」的项目超过 N 天没有工作记录，自动改为已暂停",
        "fields": [
            {"key": "days", "label": "超过天数", "type": "number", "default": 30},
            {"key": "notify", "label": "发系统消息", "type": "switch", "default": True},
        ],
    },
    {
        "value": "ai_daily_digest",
        "label": "AI 生成当日总结",
        "desc": "把当天的工作记录交给 AI，生成一段总结，写入系统消息与日志",
        "fields": [
            {"key": "providerId", "label": "模型服务商ID", "type": "number", "default": 0},
            {"key": "notify", "label": "发系统消息", "type": "switch", "default": True},
        ],
    },
    {
        "value": "ai_weekly_digest",
        "label": "AI 生成周报",
        "desc": "汇总本周记录交给 AI，生成周报正文，写入系统消息与日志",
        "fields": [
            {"key": "providerId", "label": "模型服务商ID", "type": "number", "default": 0},
            {"key": "notify", "label": "发系统消息", "type": "switch", "default": True},
        ],
    },
    {
        "value": "plan_remind",
        "label": "年度计划未完成提醒",
        "desc": "汇总当年未完成的计划条数并提醒",
        "fields": [
            {"key": "notify", "label": "发系统消息", "type": "switch", "default": True},
        ],
    },
    {
        "value": "ai_learn_sync",
        "label": "AI 同步学习中心概览",
        "desc": "抓取 GitHub 上的 README 与 SKILL 参考文档，交给 AI 更新「学习中心概览」并写一条学习资料",
        "fields": [
            {"key": "repo", "label": "GitHub 仓库", "type": "text", "default": "Shi-haoD/self-controlled"},
            {"key": "branch", "label": "分支", "type": "text", "default": "main"},
            {"key": "providerId", "label": "模型服务商ID", "type": "number", "default": 0},
            {"key": "notify", "label": "发系统消息", "type": "switch", "default": True},
        ],
    },
    {
        "value": "ai_about_sync",
        "label": "AI 同步 GitHub README / 关于页",
        "desc": "抓取 GitHub README，交给 AI 整理成项目「关于」页内容",
        "fields": [
            {"key": "repo", "label": "GitHub 仓库", "type": "text", "default": "Shi-haoD/self-controlled"},
            {"key": "branch", "label": "分支", "type": "text", "default": "main"},
            {"key": "providerId", "label": "模型服务商ID", "type": "number", "default": 0},
            {"key": "notify", "label": "发系统消息", "type": "switch", "default": True},
        ],
    },
]

CONDITIONS = [
    {"value": "always", "label": "无条件"},
    {"value": "rest_day", "label": "仅休息日"},
    {"value": "workday", "label": "仅工作日"},
]


def ensure_default_job(db: Session):
    """保证有一条默认的「休息日填报」任务"""
    job = db.query(BizAutoJob).filter(BizAutoJob.action_type == "rest_fill").first()
    if job:
        return job
    job = BizAutoJob(
        name="休息日自动填报",
        action_type="rest_fill",
        trigger_type="daily",
        trigger_config=json.dumps({"time": "10:00"}),
        condition_config=json.dumps({"type": "rest_day"}),
        action_config=json.dumps({"weekendRestType": "双休", "weekendHours": 8, "skipIfExists": True}, ensure_ascii=False),
        enabled=1,
        code="rest_fill",
        run_time="10:00",
        remark="每天 10:00：今天若是休息日，自动补一条休息记录",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def _json(raw: Optional[str]) -> Dict[str, Any]:
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _is_rest_day(db: Session, day: date, cfg: Dict[str, Any]):
    special = db.query(BizRestDay).filter(BizRestDay.day == day).first()
    if special:
        stype = (special.rest_type or "").strip()
        hours = int(special.hours or 0)
        # 「补班」（调休上班）是工作日，直接返回 None，不能再落到下面的周末分支
        if stype == "补班" or hours <= 0:
            return None
        return stype or "双休", hours or 8
    if day.weekday() >= 5:
        return cfg.get("weekendRestType") or "双休", int(cfg.get("weekendHours") or 8)
    return None


# ---------------------------------------------------------------------------
# 法定节假日 / 调休上班日（内置数据，每年国务院办公厅发通知后加到字典里即可）
#
# 只登记「工作日中的节假日」——周末本来就会被周末规则补上，不重复登记；
# 「补班」是周末上班日，登记成 补班/0h，判定时按工作日处理。
# ---------------------------------------------------------------------------
HOLIDAY_PRESETS: Dict[int, Dict[str, Any]] = {
    2026: {
        "note": "国办发明电〔2025〕7号",
        "holidays": {
            "2026-01-01": "元旦",
            "2026-01-02": "元旦",
            "2026-02-16": "春节",
            "2026-02-17": "春节",
            "2026-02-18": "春节",
            "2026-02-19": "春节",
            "2026-02-20": "春节",
            "2026-02-23": "春节",
            "2026-04-06": "清明节",
            "2026-05-01": "劳动节",
            "2026-05-04": "劳动节",
            "2026-05-05": "劳动节",
            "2026-06-19": "端午节",
            "2026-09-25": "中秋节",
            "2026-10-01": "国庆节",
            "2026-10-02": "国庆节",
            "2026-10-05": "国庆节",
            "2026-10-06": "国庆节",
            "2026-10-07": "国庆节",
        },
        "makeup": [
            "2026-01-04",
            "2026-02-14",
            "2026-02-28",
            "2026-05-09",
            "2026-09-20",
            "2026-10-10",
        ],
    },
    2027: {
        "note": "国办发明电〔2026〕10号",
        "holidays": {
            "2027-01-01": "元旦",
            "2027-02-05": "春节",
            "2027-02-08": "春节",
            "2027-02-09": "春节",
            "2027-02-10": "春节",
            "2027-02-11": "春节",
            "2027-02-12": "春节",
            "2027-04-05": "清明节",
            "2027-05-03": "劳动节",
            "2027-05-04": "劳动节",
            "2027-05-05": "劳动节",
            "2027-06-09": "端午节",
            "2027-09-15": "中秋节",
            "2027-10-01": "国庆节",
            "2027-10-04": "国庆节",
            "2027-10-05": "国庆节",
            "2027-10-06": "国庆节",
            "2027-10-07": "国庆节",
        },
        "makeup": [
            "2027-01-31",
            "2027-02-14",
            "2027-05-08",
            "2027-09-26",
            "2027-10-09",
        ],
    },
}


def seed_rest_days(db: Session, years: Optional[List[int]] = None) -> Dict[str, Any]:
    """把内置节假日/补班日写进 biz_rest_day（幂等：已有该日期就跳过，不覆盖手工修改）"""
    target = years or list(HOLIDAY_PRESETS.keys())
    created = skipped = 0
    details: List[Dict[str, Any]] = []
    for y in target:
        preset = HOLIDAY_PRESETS.get(int(y))
        if not preset:
            continue
        note = preset.get("note") or ""
        items: List[tuple] = []
        for day_str, name in (preset.get("holidays") or {}).items():
            items.append((day_str, "法定节假日", 8, f"法定节假日·{name}（{note}）"))
        for day_str in preset.get("makeup") or []:
            items.append((day_str, "补班", 0, f"调休上班·补班（{note}）"))
        for day_str, rest_type, hours, remark in items:
            try:
                day = date.fromisoformat(day_str)
            except Exception:
                continue
            exists = db.query(BizRestDay).filter(BizRestDay.day == day).first()
            if exists:
                skipped += 1
                continue
            db.add(BizRestDay(day=day, rest_type=rest_type, hours=hours, remark=remark[:200]))
            created += 1
            details.append({"day": day_str, "rest_type": rest_type, "hours": hours})
    db.commit()
    return {"created": created, "skipped": skipped, "years": target, "items": details}


def _notify(db: Session, title: str, content: str, user_id: int = 1, mtype: str = "automation"):
    try:
        db.add(
            SysMessage(
                sender_id=user_id,
                receiver_id=user_id,
                title=title[:200],
                content=content[:2000],
                msg_type=mtype,
                priority="normal",
            )
        )
        db.commit()
    except Exception:
        db.rollback()


# ---------------------------------------------------------------------------
# 动作实现
# ---------------------------------------------------------------------------
def act_rest_fill(db: Session, job: BizAutoJob, day: date) -> Dict[str, Any]:
    cfg = _json(job.action_config) or _json(job.config)
    hit = _is_rest_day(db, day, cfg)
    if not hit:
        return {"status": "跳过", "message": f"{day} 不是休息日"}
    rest_type, hours = hit
    exists = db.query(BizDaily).filter(BizDaily.work_date == day, BizDaily.rest_type.isnot(None)).first()
    if exists and cfg.get("skipIfExists", True):
        return {"status": "跳过", "message": f"{day} 已有休息记录（{exists.rest_type} {exists.rest_hours or 0}h）"}
    db.add(
        BizDaily(
            user_id=1,
            user_name="系统自动化",
            work_date=day,
            rest_type=rest_type,
            rest_hours=hours,
            actual_hours=0,
            plan_hours=0,
            diff_hours=0,
            remark="自动化：休息日自动填报",
        )
    )
    db.commit()
    return {"status": "成功", "message": f"已为 {day} 添加休息记录：{rest_type} {hours}h"}


def act_daily_summary(db: Session, job: BizAutoJob, day: date) -> Dict[str, Any]:
    cfg = _json(job.action_config)
    rows = db.query(BizDaily).filter(BizDaily.work_date == day).all()
    work = [r for r in rows if (r.content or "").strip()]
    hours = round(sum(float(r.actual_hours or 0) for r in work), 1)
    projects = sorted({(r.project or "").strip() for r in work if (r.project or "").strip()})
    msg = f"{day} 共 {len(work)} 条记录 / {hours}h，涉及 {len(projects)} 个项目"
    if work:
        msg += "：" + "、".join(projects[:5])
    if cfg.get("notify"):
        _notify(db, f"每日工时汇总 {day}", msg)
    return {"status": "成功", "message": msg}


def act_ledger_remind(db: Session, job: BizAutoJob, day: date) -> Dict[str, Any]:
    cfg = _json(job.action_config)
    days = int(cfg.get("days") or 7)
    limit = int(cfg.get("limit") or 10)
    cutoff = day - timedelta(days=days)
    rows = (
        db.query(BizLedger)
        .filter(BizLedger.status == "待处理")
        .filter(BizLedger.record_date <= cutoff)
        .order_by(BizLedger.record_date)
        .limit(limit)
        .all()
    )
    if not rows:
        return {"status": "跳过", "message": f"没有超过 {days} 天未处理的台账"}
    msg = f"{len(rows)} 条台账超过 {days} 天未处理：" + "；".join(
        f"{(r.title or '')[:18]}({(r.record_date.isoformat() if r.record_date else '')})" for r in rows[:5]
    )
    if cfg.get("notify", True):
        _notify(db, f"台账逾期提醒（{len(rows)} 条）", msg)
    return {"status": "成功", "message": msg}


def act_project_stale(db: Session, job: BizAutoJob, day: date) -> Dict[str, Any]:
    cfg = _json(job.action_config)
    days = int(cfg.get("days") or 30)
    cutoff = day - timedelta(days=days)
    projects = (
        db.query(BizProject)
        .filter((BizProject.status.is_(None)) | (BizProject.status == "进行中"))
        .all()
    )
    last_map = {}
    for name, last in db.query(BizDaily.project, func.max(BizDaily.work_date)).group_by(BizDaily.project).all():
        if name:
            last_map[name] = last
    stale = []
    for p in projects:
        last = last_map.get(p.name)
        if last is None or last < cutoff:
            stale.append(p)
    if not stale:
        return {"status": "跳过", "message": f"没有超过 {days} 天无记录的项目"}
    for p in stale:
        p.status = "已暂停"
    db.commit()
    names = "、".join((p.name or "")[:16] for p in stale[:5])
    msg = f"{len(stale)} 个项目超过 {days} 天无记录，已标记为「已暂停」：{names}"
    if cfg.get("notify", True):
        _notify(db, "项目长期无记录", msg)
    return {"status": "成功", "message": msg}


def _ai_chat(db: Session, prompt: str, provider_id: int = 0) -> str:
    """调用已配置的 AI 服务商（依次尝试）"""
    import httpx

    if provider_id:
        try:
            chosen = ai_provider_catalog.resolve_provider(db, provider_id)
        except ai_provider_catalog.ProviderUnavailableError as exc:
            raise ValueError(str(exc)) from exc
        chain = [chosen] if chosen is not None else []
    else:
        chain = ai_provider_catalog.available_providers(db)
    for provider in chain:
        base = (provider.base_url or "").rstrip("/")
        for url in (base + "/v1/chat/completions", base + "/chat/completions"):
            try:
                with httpx.Client(timeout=120) as client:
                    resp = client.post(
                        url,
                        headers={"Content-Type": "application/json", "Authorization": f"Bearer {provider.api_key}"},
                        json={
                            "model": provider.model or "qwen3-8b",
                            "messages": [
                                {"role": "system", "content": "你是简洁的中文工作周报助手。"},
                                {"role": "user", "content": prompt},
                            ],
                            "temperature": 0.4,
                            "max_tokens": 1200,
                            "stream": False,
                        },
                    )
                    if resp.status_code >= 400:
                        if resp.status_code in (404, 405):
                            continue
                        break
                    data = resp.json()
                    text = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
                    if text.strip():
                        return text.strip()
                    break
            except Exception:
                continue
    return ""


def _digest_prompt(rows, title: str) -> str:
    lines = []
    for r in rows:
        if not (r.content or "").strip():
            continue
        lines.append(
            f"- {r.work_date}｜{r.project or '未填项目'}｜{r.work_type or ''}｜{(r.content or '')[:120]}｜{r.actual_hours or 0}h"
        )
    body = "\n".join(lines[:120]) or "（没有工作记录）"
    return (
        f"请根据下面这些工作记录，写一份{title}，中文，200 字以内，分 3 点：完成情况、遇到的问题、下一步计划。"
        f"不要编造记录里没有的内容。\n\n{body}"
    )


def act_ai_daily_digest(db: Session, job: BizAutoJob, day: date) -> Dict[str, Any]:
    cfg = _json(job.action_config)
    rows = db.query(BizDaily).filter(BizDaily.work_date == day).all()
    work = [r for r in rows if (r.content or "").strip()]
    if not work:
        return {"status": "跳过", "message": f"{day} 没有工作记录"}
    text = _ai_chat(db, _digest_prompt(work, "当天工作总结"), int(cfg.get("providerId") or 0))
    if not text:
        return {"status": "失败", "message": "AI 未返回内容（检查模型配置）"}
    if cfg.get("notify", True):
        _notify(db, f"AI 当日总结 {day}", text)
    return {"status": "成功", "message": f"AI 已生成当日总结（{len(work)} 条记录，{len(text)} 字）"}


def act_ai_weekly_digest(db: Session, job: BizAutoJob, day: date) -> Dict[str, Any]:
    cfg = _json(job.action_config)
    start = day - timedelta(days=day.weekday())
    rows = (
        db.query(BizDaily)
        .filter(BizDaily.work_date >= start, BizDaily.work_date <= day)
        .all()
    )
    work = [r for r in rows if (r.content or "").strip()]
    if not work:
        return {"status": "跳过", "message": f"{start} ~ {day} 没有工作记录"}
    text = _ai_chat(db, _digest_prompt(work, "本周工作周报"), int(cfg.get("providerId") or 0))
    if not text:
        return {"status": "失败", "message": "AI 未返回内容（检查模型配置）"}
    if cfg.get("notify", True):
        _notify(db, f"AI 周报 {start} ~ {day}", text)
    return {"status": "成功", "message": f"AI 已生成本周周报（{len(work)} 条记录，{len(text)} 字）"}


def act_plan_remind(db: Session, job: BizAutoJob, day: date) -> Dict[str, Any]:
    cfg = _json(job.action_config)
    year = day.year
    rows = db.query(BizPlan).filter(BizPlan.year == year).all()
    undone = [r for r in rows if (r.result or "") not in ("完成", "放弃")]
    done = len(rows) - len(undone)
    rate = round(done * 100 / len(rows), 1) if rows else 0
    msg = f"{year} 年计划 {len(rows)} 项，完成 {done} 项（{rate}%），未完成 {len(undone)} 项"
    if undone:
        msg += "：" + "、".join((r.title or "")[:14] for r in undone[:5])
    if cfg.get("notify", True):
        _notify(db, f"{year} 年度计划进度", msg)
    return {"status": "成功", "message": msg}


def _gh_fetch(repo: str, branch: str, path: str) -> str:
    """从 GitHub raw 抓一个文本文件，失败返回空串"""
    import httpx

    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{path}"
    try:
        with httpx.Client(timeout=25, follow_redirects=True) as client:
            r = client.get(url)
            if r.status_code == 200:
                return r.text or ""
    except Exception:  # noqa: BLE001
        pass
    return ""


def _site_set(db: Session, key: str, title: str, content: str, source: str = "ai") -> None:
    row = db.query(BizSiteContent).filter(BizSiteContent.key == key).first()
    if row is None:
        db.add(BizSiteContent(key=key, title=title, content=content, source=source))
    else:
        row.title = title
        row.content = content
        row.source = source
    db.commit()


def act_ai_learn_sync(db: Session, job: BizAutoJob, day: date) -> Dict[str, Any]:
    """AI 更新「学习中心概览」+ 写一条学习资料（每周五自动跑）"""
    cfg = _json(job.action_config)
    repo = (cfg.get("repo") or "Shi-haoD/self-controlled").strip()
    branch = (cfg.get("branch") or "main").strip()
    pid = int(cfg.get("providerId") or 0)

    try:
        from sqlalchemy import text as _text

        tables = db.execute(
            _text("select count(*) from information_schema.tables where table_schema='public'")
        ).scalar()
    except Exception:  # noqa: BLE001
        tables = 0
    learns = db.query(BizLearn).order_by(BizLearn.id.desc()).limit(30).all()
    learn_titles = "、".join((x.title or "") for x in learns[:20])
    readme = _gh_fetch(repo, branch, "README.md")[:4000]
    skill = _gh_fetch(repo, branch, "skills/self-controlled/SKILL.md")[:4000]
    old = db.query(BizSiteContent).filter(BizSiteContent.key == "learn_overview").first()
    old_text = (old.content or "")[:2500] if old else ""

    prompt = (
        "你是项目文档维护助手。根据下面的事实，撰写一份「学习中心概览」Markdown 文档（800-1200 字，中文）。\n"
        "结构要求：\n"
        "## 这个项目是什么\n## 核心模块（按业务列 4-6 条）\n## 数据模型（重点表与约定）\n## 技术栈\n## 模块地图（前端页面 / 后端路由 / 关键脚本）\n"
        "硬性要求：只写事实，不要编造不存在的功能；数字用事实里的；不要复述整个 README，要提炼成「导航型」概览；"
        "如果已有旧概览，请在其基础上增量更新（合并新信息），不要推倒重写。\n\n"
        f"【事实】数据表 {tables} 张；学习资料 {len(learns)} 篇：{learn_titles}\n"
        f"【README 摘录】\n{readme}\n\n【SKILL.md 摘录】\n{skill}\n\n【旧概览】\n{old_text or '（暂无旧概览）'}"
    )
    text = _ai_chat(db, prompt, pid)
    if not text:
        return {"status": "失败", "message": "AI 未返回内容（检查模型配置）"}

    _site_set(db, "learn_overview", "学习中心概览", text, "ai")

    doc_title = "项目概览（每周自动同步）"
    row = db.query(BizLearn).filter(BizLearn.title == doc_title).first()
    if row is None:
        db.add(
            BizLearn(
                category="项目",
                title=doc_title,
                level="入门",
                tags="项目概览,自动同步",
                summary=(text[:120] if text else ""),
                content=text,
                is_pinned=0,
                sort_order=0,
            )
        )
    else:
        row.content = text
        row.summary = text[:120]
    db.commit()

    if cfg.get("notify", True):
        _notify(db, "学习中心概览已更新", f"AI 已同步学习中心概览与学习资料（{len(text)} 字）")
    return {"status": "成功", "message": f"AI 已更新学习中心概览（{len(text)} 字）并写入学习资料「{doc_title}」"}


def act_ai_about_sync(db: Session, job: BizAutoJob, day: date) -> Dict[str, Any]:
    """拉取 GitHub README，AI 整理成项目「关于」页内容"""
    cfg = _json(job.action_config)
    repo = (cfg.get("repo") or "Shi-haoD/self-controlled").strip()
    branch = (cfg.get("branch") or "main").strip()
    pid = int(cfg.get("providerId") or 0)
    readme = _gh_fetch(repo, branch, "README.md")
    if not readme.strip():
        return {"status": "失败", "message": f"抓取 GitHub README 失败（{repo}@{branch}）"}
    prompt = (
        "你是项目介绍页文案助手。根据下面的 README 内容，写一份项目「关于」页 Markdown（500-800 字，中文）。\n"
        "结构：## 这个项目是什么（2-3 句）\n## 能做什么（5-8 条要点）\n## 技术栈\n## 怎么开始（精简 3-5 步）\n## 安全性说明（如有）\n"
        "硬性要求：只写 README 里有的内容，不要编造；用第二人称「你拿它来做什么」的口吻；不要贴大段代码；不要出现真实 IP/密码/密钥（如有请替换为占位符）。\n\n"
        f"【README】\n{readme[:6000]}"
    )
    text = _ai_chat(db, prompt, pid)
    if not text:
        return {"status": "失败", "message": "AI 未返回内容（检查模型配置）"}
    _site_set(db, "about", "关于", text, "github")
    if cfg.get("notify", True):
        _notify(db, "关于页已同步", f"已根据 GitHub README 更新关于页（{len(text)} 字）")
    return {"status": "成功", "message": f"已根据 GitHub README 更新关于页（{len(text)} 字）"}

ACTIONS_IMPL: Dict[str, Callable[[Session, BizAutoJob, date], Dict[str, Any]]] = {
    "rest_fill": act_rest_fill,
    "daily_summary": act_daily_summary,
    "ledger_remind": act_ledger_remind,
    "project_stale": act_project_stale,
    "plan_remind": act_plan_remind,
    "ai_daily_digest": act_ai_daily_digest,
    "ai_weekly_digest": act_ai_weekly_digest,
    "ai_learn_sync": act_ai_learn_sync,
    "ai_about_sync": act_ai_about_sync,
}


def _condition_ok(db: Session, job: BizAutoJob, day: date) -> Optional[str]:
    cond = _json(job.condition_config)
    t = cond.get("type") or "always"
    is_rest = _is_rest_day(db, day, {}) is not None
    if t == "rest_day" and not is_rest:
        return f"{day} 不是休息日（条件不满足）"
    if t == "workday" and is_rest:
        return f"{day} 是休息日（条件不满足）"
    return None


def run_job_impl(db: Session, job: BizAutoJob, day: Optional[date] = None) -> Dict[str, Any]:
    day = day or date.today()
    blocked = _condition_ok(db, job, day)
    if blocked:
        return {"status": "跳过", "message": blocked}
    impl = ACTIONS_IMPL.get(job.action_type or job.code or "")
    if not impl:
        return {"status": "跳过", "message": f"未实现的动作类型 {job.action_type}"}
    try:
        return impl(db, job, day)
    except Exception as e:  # noqa: BLE001
        return {"status": "失败", "message": f"{e.__class__.__name__}: {str(e)[:300]}"}


def _log(db: Session, job: BizAutoJob, status: str, message: str):
    job.last_run_at = datetime.now()
    job.last_status = status
    job.last_message = message[:500]
    db.add(BizAutoLog(job_id=job.id, job_name=job.name, status=status, message=message[:1000]))
    db.commit()


def _row(j: BizAutoJob) -> Dict[str, Any]:
    return {
        "id": j.id,
        "name": j.name,
        "action_type": j.action_type or j.code,
        "trigger_type": j.trigger_type or "daily",
        "trigger_config": _json(j.trigger_config) or {"time": j.run_time or "10:00"},
        "condition_config": _json(j.condition_config) or {"type": "always"},
        "action_config": _json(j.action_config) or _json(j.config),
        "enabled": bool(j.enabled),
        "remark": j.remark,
        "last_run_at": j.last_run_at.strftime("%Y-%m-%d %H:%M:%S") if j.last_run_at else None,
        "last_status": j.last_status,
        "last_message": j.last_message,
    }


@router.get("/ai/automation/meta", summary="自动化元数据", dependencies=[Depends(require_perm("ai.automation.view"))])
def meta(current_user: User = Depends(get_current_user)):
    return success_response(
        data={"triggers": TRIGGERS, "actions": ACTIONS, "conditions": CONDITIONS}
    )


@router.get("/ai/automation/jobs", summary="任务列表", dependencies=[Depends(require_perm("ai.automation.view"))])
def list_jobs(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    ensure_default_job(db)
    jobs = db.query(BizAutoJob).order_by(BizAutoJob.id).all()
    return success_response(data=[_row(j) for j in jobs])


@router.post("/ai/automation/jobs", summary="新建任务", dependencies=[Depends(require_perm("ai.automation.update"))])
def create_job(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not body.get("name") or not body.get("action_type"):
        return fail_response(message="名称和动作类型必填")
    job = BizAutoJob(
        name=str(body["name"])[:100],
        action_type=str(body["action_type"])[:50],
        trigger_type=str(body.get("trigger_type") or "daily")[:30],
        trigger_config=json.dumps(body.get("trigger_config") or {}, ensure_ascii=False),
        condition_config=json.dumps(body.get("condition_config") or {"type": "always"}, ensure_ascii=False),
        action_config=json.dumps(body.get("action_config") or {}, ensure_ascii=False),
        enabled=1 if body.get("enabled", True) else 0,
        remark=(body.get("remark") or "")[:300] or None,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return success_response(data=_row(job), message="已创建")


@router.put("/ai/automation/jobs/{jid}", summary="修改任务", dependencies=[Depends(require_perm("ai.automation.update"))])
def update_job(
    jid: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    j = db.query(BizAutoJob).get(jid)
    if not j:
        return fail_response(message="任务不存在", code=4004)
    if "name" in body:
        j.name = str(body["name"])[:100]
    if "action_type" in body:
        j.action_type = str(body["action_type"])[:50]
    if "trigger_type" in body:
        j.trigger_type = str(body["trigger_type"])[:30]
    if "trigger_config" in body:
        j.trigger_config = json.dumps(body["trigger_config"] or {}, ensure_ascii=False)
        tc = body["trigger_config"] or {}
        if tc.get("time"):
            j.run_time = str(tc["time"])[:10]
    if "condition_config" in body:
        j.condition_config = json.dumps(body["condition_config"] or {"type": "always"}, ensure_ascii=False)
    if "action_config" in body:
        j.action_config = json.dumps(body["action_config"] or {}, ensure_ascii=False)
    if "enabled" in body:
        j.enabled = 1 if body["enabled"] else 0
    if "remark" in body:
        j.remark = (body["remark"] or "")[:300] or None
    db.commit()
    db.refresh(j)
    return success_response(data=_row(j), message="已保存")


@router.delete(
    "/ai/automation/jobs/{jid}", summary="删除任务", dependencies=[Depends(require_perm("ai.automation.update"))]
)
def delete_job(
    jid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    j = db.query(BizAutoJob).get(jid)
    if not j:
        return fail_response(message="任务不存在", code=4004)
    db.delete(j)
    db.commit()
    return success_response(message="已删除")


@router.post(
    "/ai/automation/jobs/{jid}/run", summary="立即执行", dependencies=[Depends(require_perm("ai.automation.run"))]
)
def run_job(
    jid: int,
    body: Dict[str, Any] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    j = db.query(BizAutoJob).get(jid)
    if not j:
        return fail_response(message="任务不存在", code=4004)
    day = date.today()
    if body and body.get("day"):
        try:
            day = date.fromisoformat(str(body["day"])[:10])
        except Exception:
            pass
    res = run_job_impl(db, j, day)
    _log(db, j, res["status"], res["message"])
    return success_response(data=res, message=res["message"])


@router.get("/ai/automation/logs", summary="执行日志", dependencies=[Depends(require_perm("ai.automation.view"))])
def list_logs(limit: int = 50, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    rows = db.query(BizAutoLog).order_by(BizAutoLog.id.desc()).limit(max(1, min(limit, 200))).all()
    return success_response(
        data=[
            {
                "id": r.id,
                "job_name": r.job_name,
                "status": r.status,
                "message": r.message,
                "create_time": r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else None,
            }
            for r in rows
        ]
    )


# 特殊休息日
@router.get("/ai/automation/rest-days", summary="特殊休息日", dependencies=[Depends(require_perm("ai.automation.view"))])
def list_rest_days(
    year: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(BizRestDay)
    if year:
        from sqlalchemy import extract as _extract

        q = q.filter(_extract("year", BizRestDay.day) == int(year))
    rows = q.order_by(BizRestDay.day.asc()).limit(400).all()
    return success_response(
        data=[
            {
                "id": r.id,
                "day": r.day.isoformat() if r.day else None,
                "rest_type": r.rest_type,
                "hours": r.hours,
                "remark": r.remark,
            }
            for r in rows
        ]
    )


@router.post(
    "/ai/automation/rest-days/seed",
    summary="同步内置法定节假日 / 补班日",
    dependencies=[Depends(require_perm("ai.automation.update"))],
)
def seed_rest_days_api(
    body: Optional[Dict[str, Any]] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    years = None
    if body and body.get("years"):
        try:
            years = [int(y) for y in body["years"]]
        except Exception:
            years = None
    res = seed_rest_days(db, years)
    return success_response(data=res, message=f"已同步：新增 {res['created']} 条，跳过 {res['skipped']} 条")



@router.post("/ai/automation/rest-days", summary="新增休息日", dependencies=[Depends(require_perm("ai.automation.update"))])
def add_rest_day(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        day = date.fromisoformat(str(body.get("day"))[:10])
    except Exception:
        return fail_response(message="日期格式应为 YYYY-MM-DD")
    exists = db.query(BizRestDay).filter(BizRestDay.day == day).first()
    if exists:
        exists.rest_type = body.get("rest_type") or exists.rest_type
        exists.hours = int(body.get("hours") or exists.hours or 8)
        exists.remark = body.get("remark") or exists.remark
    else:
        db.add(
            BizRestDay(
                day=day,
                rest_type=body.get("rest_type") or "双休",
                hours=int(body.get("hours") or 8),
                remark=(body.get("remark") or None),
            )
        )
    db.commit()
    return success_response(message="已保存")


@router.delete(
    "/ai/automation/rest-days/{rid}", summary="删除休息日", dependencies=[Depends(require_perm("ai.automation.update"))]
)
def del_rest_day(rid: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    r = db.query(BizRestDay).get(rid)
    if not r:
        return fail_response(message="记录不存在", code=4004)
    db.delete(r)
    db.commit()
    return success_response(message="已删除")


# ---------------------------------------------------------------------------
# 调度循环
# ---------------------------------------------------------------------------
WEEKDAY_MAP = {"周一": 0, "周二": 1, "周三": 2, "周四": 3, "周五": 4, "周六": 5, "周日": 6}


def _trigger_due(job: BizAutoJob, now: datetime) -> bool:
    cfg = _json(job.trigger_config) or {"time": job.run_time or "10:00"}
    t = (cfg.get("time") or "10:00")[:5]
    if now.strftime("%H:%M") != t:
        return False
    if job.last_run_at and job.last_run_at.strftime("%Y-%m-%d %H:%M") == now.strftime("%Y-%m-%d %H:%M"):
        return False
    typ = job.trigger_type or "daily"
    if typ == "daily":
        return True
    if typ == "weekly":
        return now.weekday() == WEEKDAY_MAP.get(str(cfg.get("weekday") or "周一"), 0)
    if typ == "monthly":
        return now.day == int(cfg.get("day") or 1)
    return False


def _interval_due(job: BizAutoJob, now: datetime) -> bool:
    cfg = _json(job.trigger_config)
    minutes = int(cfg.get("minutes") or 60)
    if not job.last_run_at:
        return True
    return (now - job.last_run_at).total_seconds() >= minutes * 60


async def scheduler_loop(session_factory):
    while True:
        try:
            db = session_factory()
            try:
                ensure_default_job(db)
                now = datetime.now()
                for job in db.query(BizAutoJob).filter(BizAutoJob.enabled == 1).all():
                    typ = job.trigger_type or "daily"
                    due = _interval_due(job, now) if typ == "interval" else _trigger_due(job, now)
                    if not due:
                        continue
                    res = run_job_impl(db, job, now.date())
                    _log(db, job, res["status"], res["message"])
            finally:
                db.close()
        except Exception:
            pass
        await asyncio.sleep(60)
