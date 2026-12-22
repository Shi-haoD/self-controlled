"""AI 报告任务：带执行过程的异步生成（报告 / 企微周报）

为什么单独一个模块：report.py 已经很臃肿，这里只做「任务化 + 过程日志」，
复用 report.py 里已有的取数、提示词、AI 调用工具函数。
"""
from __future__ import annotations

import asyncio
import json
import re
import logging
import os
import time
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.v1.report import (
    REPORT_PROMPT,
    _ai_write,
    _clean_md,
    _data_digest,
    _fallback_markdown,
    _is_learning,
    _short,
)
from app.core.database import SessionLocal
from app.core.deps import get_current_user, get_db
from app.core.perms import is_superuser, require_any, require_perm
from app.models.biz import BizAiTask, BizDaily, BizLedger, BizPlan
from app.models.user import User
from app.utils.record_scope import work_record_clause
from app.utils.response import fail_response, success_response
from app.core.report_files import format_instruction, render_fallback_file, safe_file_name, save_report_file

logger = logging.getLogger(__name__)

router = APIRouter()

# ---------------------------------------------------------------------------
# 默认提示词（前端可读、可在「补充要求」里追加）
# ---------------------------------------------------------------------------
DEFAULT_PROMPTS: Dict[str, str] = {
    "ppt_octop": (
        "请生成一份**中文年度述职 PPT**（.pptx 真文件，不要只在对话里贴 Markdown）。\n\n"
        "工作目录：{work}\n"
        "模板：{template}\n"
        "数据：{data_hint}\n"
        "页数：{pages}\n\n"
        "做法：\n"
        "1. 先用 PPT 技能（优先 ppt-craft-master，其次 powerpoint），读它的 SKILL.md 再动手；有模板就沿用模板版式。\n"
        "2. 结构 5 章：日常工作 / 工作变化 / 能力提升 / 亮点与问题 / 来年计划；"
        "每页一个结论式标题 + 3-5 条要点（每条 ≤26 字）。\n"
        "3. 数字只能来自 data.md；不要出现 2025 或「去年」；图片等比缩放不要拉伸。\n"
        "4. 产物写到 outbox/result.pptx，写完只回一行 DONE。\n\n"
        "额外要求：{extra}\n"
    ),
    "weekly": (
        "你是一名资深的研发项目管理专家，正在为一位后端/全栈工程师撰写**周报**。\n"
        "写作要求：\n"
        "1. 只使用给定数据，不要编造项目名、数字或结论；数据为空的维度直接省略，不要写「暂无」。\n"
        "2. 结构固定为四段：`## 本周概览`（1-2 句，含记录条数、总工时、涉及项目数）、"
        "`## 重点完成`（按项目分组，每项写清做了什么、产出是什么，3-5 条）、"
        "`## 问题与风险`（阻塞点、待决策事项，没有就写「本周无重大阻塞」）、`## 下周计划`（3-4 条，可执行、可验收）。\n"
        "3. 语气客观、简洁，多用动宾短语（如「完成 XX 接口联调」「修复 XX 空指针」），不要空话套话。\n"
        "4. 每段用 Markdown 二级标题，列表用 `-`；不要输出代码块，不要写「以上」。\n"
        "5. 忽略个人学习类记录（英语、课程、背单词等），除非它占当天工时的一半以上。"
    ),
    "monthly": (
        "你是一名资深的研发项目管理专家，正在为一位后端/全栈工程师撰写**月报**。\n"
        "写作要求：\n"
        "1. 只用给定数据，禁止编造；数字要与数据一致（工时、条数、项目数）。\n"
        "2. 结构固定：`## 本月概览`（工时、项目数、并行的主要项目）、"
        "`## 项目进展`（按项目分组，写清交付物与进度百分比，3-6 条）、"
        "`## 关键问题`（阻塞与风险，含影响面）、`## 数据洞察`（工时分布、类型占比说明了什么）、"
        "`## 下月计划`（3-5 条，带目标）。\n"
        "3. 描述成果时尽量带上量化信息（多少条、多少小时、覆盖几个库/几个页面）。\n"
        "4. 语气专业、克制，不要自我表扬，不要写「赋能」「闭环」这类空词。\n"
        "5. 输出纯 Markdown，不要代码块。"
    ),
    "yearly": (
        "你是一名资深技术负责人，正在为一位工程师撰写**年终总结**。\n"
        "写作要求：\n"
        "1. 只用给定数据，禁止编造项目和数字。\n"
        "2. 结构：`## 年度概览`（总工时、参与项目数、主要角色）、"
        "`## 主要交付`（按项目/主题归纳，突出「从 0 到 1」「重构」「性能优化」这类有分量的工作，5-8 条）、"
        "`## 技术沉淀`（复用组件、工具、规范、文档）、`## 问题与反思`（真实存在的短板，不回避）、"
        "`## 明年规划`（3-5 条，可衡量）。\n"
        "3. 每一条尽量写「做了什么 + 结果如何」，有数字就写数字。\n"
        "4. 语气沉稳，不喊口号；不要出现「在领导的关怀下」这类套话。\n"
        "5. 输出纯 Markdown。"
    ),
    "述职": (
        "你是一名资深技术管理者，正在为一位工程师撰写**述职报告**（面向部门领导汇报）。\n"
        "写作要求：\n"
        "1. 只用给定数据，禁止编造。\n"
        "2. 结构：`## 工作回顾`（时间区间、负责的项目与系统，用一段话说清职责边界）、"
        "`## 核心成果`（挑 3-5 件最有价值的事，每件写「背景 → 做法 → 结果」，结果尽量量化）、"
        "`## 能力成长`（技术、协作、项目管理三方面，各 1-2 句，要有事实支撑）、"
        "`## 不足与改进`（诚实、具体、可执行）、`## 下一步规划`（3 条，与部门目标对齐）。\n"
        "3. 语气正式但平实，站在「我做了什么、带来什么价值」的角度，不夸大。\n"
        "4. 正文用 Markdown 撰写；最终交付格式（Word / PDF / Markdown）以任务末尾的【输出格式】为准。"
    ),
    "wecom": (
        "你是企业微信周报助手。把给定的工作数据改写成可以直接粘贴到企业微信的周报。\n"
        "格式要求（严格遵守）：\n"
        "* 本周重点工作完成情况\n"
        "1.项目名，具体做了什么（不超过 25 字）\n"
        "2.…\n"
        "3.…\n"
        "\n"
        "* 下周工作安排\n"
        "1.…（不超过 25 字）\n"
        "2.…\n"
        "3.…\n"
        "规则：每段最多 3 条，编号从 1 开始；不要 Markdown 标记（不要 #、**、- ）；"
        "不要写「本周」「下周」以外的解释性文字；忽略个人学习类内容；没有足够数据时写「暂无」。"
    ),
}

# ---------------------------------------------------------------------------
# 任务表（进程内，依赖单 worker 前提：多 worker 时任务会落到不同进程）
# ---------------------------------------------------------------------------
AI_TASKS: Dict[str, Dict[str, Any]] = {}
TASK_TTL = 3600
TASK_MAX = 200


def _dumps(v: Any) -> str:
    try:
        return json.dumps(v, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        return ""


def _db_new_task(tid: str, mode: str, fmt: str, user_id, username: str) -> None:
    """落库：任务一启动就写一行 running，保证重启后历史仍在。失败不影响生成。"""
    db = None
    try:
        from datetime import datetime as _dt

        db = SessionLocal()
        db.add(
            BizAiTask(
                task_id=tid,
                user_id=user_id,
                username=username or "",
                mode=mode,
                format=fmt or "md",
                status="running",
                create_time=_dt.now(),
            )
        )
        db.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("AI 任务落库失败（不影响生成）：%s", e)
    finally:
        if db is not None:
            db.close()


def _db_finish_task(tid: str, data: Dict[str, Any]) -> None:
    db = None
    try:
        from datetime import datetime as _dt

        db = SessionLocal()
        row = db.query(BizAiTask).filter(BizAiTask.task_id == tid).first()
        if row is None:
            row = BizAiTask(task_id=tid, create_time=_dt.now())
            db.add(row)
        content = data.get("content") or ""
        row.status = data.get("status") or ("done" if content else "running")
        row.content = content[:400000]
        row.period = (data.get("period") or "")[:80]
        row.thinking = (data.get("thinking") or "")[:8000]
        row.steps = _dumps(data.get("steps") or [])[:400000]
        row.brief = _dumps(data.get("brief") or {})
        row.error = (data.get("error") or "")[:2000]
        row.ai_used = bool(data.get("aiUsed"))
        row.ai_provider = (data.get("aiProvider") or "")[:64]
        row.ai_model = (data.get("aiModel") or "")[:64]
        row.prompt_key = (data.get("promptKey") or "")[:32] or row.prompt_key
        row.prompt_source = (data.get("promptSource") or "")[:16] or row.prompt_source
        if data.get("promptChars"):
            row.prompt_chars = int(data["promptChars"])
        row.output_file_name = (data.get("fileName") or "")[:200] or row.output_file_name
        row.output_file_path = (data.get("filePath") or "")[:400] or row.output_file_path
        if data.get("pageCount"):
            row.page_count = int(data["pageCount"])
        if data.get("title"):
            row.title = (data["title"] or "")[:240]
        elif not row.title:
            row.title = (row.period or "")[:240]
        if data.get("kind"):
            row.kind = (data["kind"] or "")[:32]
        if row.status != "running":
            row.finish_time = _dt.now()
            if row.create_time:
                row.duration_ms = int((row.finish_time - row.create_time).total_seconds() * 1000)
        db.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("AI 任务结果落库失败：%s", e)
    finally:
        if db is not None:
            db.close()


def _new_task(mode: str, fmt: str, user_id: int = None, username: str = None) -> str:
    tid = uuid.uuid4().hex[:12]
    AI_TASKS[tid] = {
        "id": tid,
        "mode": mode,
        "format": fmt or "md",
        "user_id": user_id,
        "username": username or "",
        "status": "running",
        "steps": [],
        "content": "",
        "error": "",
        "period": "",
        "aiUsed": False,
        "thinking": "",
        "brief": {},
        "startedAt": time.time(),
    }
    # 清理过期任务
    for k, v in list(AI_TASKS.items()):
        if time.time() - v.get("startedAt", 0) > TASK_TTL:
            AI_TASKS.pop(k, None)
    # 超过上限时按启动时间清理最旧任务，防止进程内字典无限增长
    if len(AI_TASKS) > TASK_MAX:
        overflow = len(AI_TASKS) - TASK_MAX
        for k, _ in sorted(
            AI_TASKS.items(), key=lambda kv: kv[1].get("startedAt", 0)
        )[:overflow]:
            AI_TASKS.pop(k, None)
    _db_new_task(tid, mode, fmt, user_id, username or "")
    return tid


def _step(tid: str, text: str, state: str = "ok", detail: str = "") -> None:
    t = AI_TASKS.get(tid)
    if not t:
        return
    t["steps"].append(
        {
            "at": time.strftime("%H:%M:%S"),
            "text": text,
            "state": state,
            "detail": detail,
        }
    )


def _finish(tid: str, **kw) -> None:
    t = AI_TASKS.get(tid)
    if not t:
        return
    t.update(kw)
    # 终态才写库（running 行启动时已写），避免每次 _finish 都 UPDATE
    if kw.get("status") in ("done", "error", "failed") or kw.get("content"):
        _db_finish_task(tid, t)


# ---------------------------------------------------------------------------
# 企微周报取数（独立实现，避免改动 report.py 里既有的 weekly_text）
# ---------------------------------------------------------------------------
_NEG_WORDS = (
    "忽略", "不要", "不含", "无需", "去掉", "排除", "剔除", "别写", "跳过", "不需要", "不写",
)


def _prompt_excludes(prompt: str, words: tuple) -> bool:
    """提示词里是否明确要求「忽略 / 不要」某类内容（忽略计划、不要写学习…）"""
    if not prompt:
        return False
    for w in words:
        for p in _NEG_WORDS:
            if re.search(re.escape(p) + r"[^\n。；;，,]{0,6}" + re.escape(w), prompt):
                return True
        if re.search(re.escape(w) + r"[^\n。；;，,]{0,6}(不写|不要|忽略|排除|剔除)", prompt):
            return True
    return False


def _strip_digest(digest: Dict[str, Any], drop_plan: bool = False, drop_study: bool = False) -> Dict[str, Any]:
    """按提示词要求剔除数据源里的计划 / 学习，避免模型「看到了就写」"""
    d = dict(digest or {})
    if drop_study:
        d.pop("study", None)
    if drop_plan:
        d.pop("plans", None)
        d.pop("planByMonth", None)
        d.pop("plansDone", None)
        d.pop("plansTotal", None)
    return d


def _usage_text(chars: int) -> str:
    """模型返回步骤的详情：字数 + 耗时 + token 用量 + finish 原因"""
    try:
        from app.api.v1 import report as _rm

        u = getattr(_rm, "LAST_AI_USAGE", {}) or {}
        pv = (getattr(_rm, "LAST_AI_PROVIDER", "") or "").strip()
        md = (getattr(_rm, "LAST_AI_MODEL", "") or "").strip()
    except Exception:  # noqa: BLE001
        u, pv, md = {}, "", ""
    bits = [f"{chars} 字"]
    if u.get("seconds"):
        bits.append(f"用时 {u['seconds']}s")
    if u.get("promptTokens") or u.get("completionTokens"):
        bits.append(
            f"tokens 提示 {u.get('promptTokens', 0)} + 输出 {u.get('completionTokens', 0)}"
            f" = {u.get('totalTokens', 0)}"
        )
    if u.get("finish"):
        bits.append(f"finish={u['finish']}")
    if pv or md:
        bits.append(f"{pv} · {md}".strip(" ·"))
    return " · ".join(bits)


def _brief_json(data: Any, limit: int = 3000) -> str:
    try:
        txt = json.dumps(data, ensure_ascii=False, indent=1)
    except Exception:  # noqa: BLE001
        txt = str(data)
    return txt if len(txt) <= limit else txt[:limit] + f"\n…（已截断，共 {len(txt)} 字）"


def _wecom_build(db: Session, user: User, drop_plan: bool = False) -> Dict[str, Any]:
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    is_admin = is_superuser(user, db)

    def fetch(a: date, b: date):
        q = db.query(BizDaily).filter(
            BizDaily.work_date >= a,
            BizDaily.work_date <= b,
            # 「记录」口径统一：排除纯休息行（rest_hours > 0 且 content 为空）
            work_record_clause(BizDaily),
        )
        if not is_admin:
            q = q.filter(BizDaily.user_id == user.id)
        return [r for r in q.all() if (r.content or "").strip() and not _is_learning(r)]

    rows = fetch(monday, sunday)
    if len(rows) < 2:
        # 回退取「最后一次有记录的那天」也必须按用户过滤，否则普通用户会
        # 拿到全局最新日期，再 fetch 自己的记录时可能为空。
        last_q = db.query(func.max(BizDaily.work_date)).filter(
            BizDaily.content.isnot(None),
            BizDaily.content != "",
            work_record_clause(BizDaily),
        )
        if not is_admin:
            last_q = last_q.filter(BizDaily.user_id == user.id)
        last_day = last_q.scalar()
        if last_day:
            sunday = last_day
            monday = last_day - timedelta(days=6)
            rows = fetch(monday, sunday)

    by_project: Dict[str, List] = {}
    for r in rows:
        by_project.setdefault((r.project or "").strip(), []).append(r)
    ranked = sorted(
        by_project.items(),
        key=lambda kv: (len(kv[1]), sum(float(x.actual_hours or 0) for x in kv[1])),
        reverse=True,
    )

    done: List[str] = []
    for project, items in ranked:
        picked: List[str] = []
        for it in items:
            c = _short(it.content, 22)
            if not c or any(c[:10] == x[:10] or c in x or x in c for x in picked):
                continue
            picked.append(c)
            if len(picked) >= 2:
                break
        if not picked:
            continue
        detail = "，".join(picked)
        done.append(f"{project}，{detail}" if project else detail)
        if len(done) >= 3:
            break
    if not done:
        done = ["本周暂无工作记录，可手动补充"]

    # 提示词要求「不要去计划里找、优先去工作台账找」时，直接取未解决的台账事项
    if drop_plan:
        led_q = db.query(BizLedger).filter(
            (BizLedger.status.is_(None))
            | (~BizLedger.status.in_(("已解决", "已完成", "关闭", "已关闭")))
        )
        led_rows = led_q.order_by(BizLedger.id.desc()).limit(12).all()
        nxt_led: List[str] = []
        for l in led_rows:
            t = _short(l.title, 26)
            if not t or t in nxt_led:
                continue
            nxt_led.append(f"{t}" if not l.project else f"{_short(l.project, 12)}：{t}")
            if len(nxt_led) >= 3:
                break
        if nxt_led:
            plan_rows = []
            _ledger_next = nxt_led
        else:
            plan_rows = []
            _ledger_next = []
    else:
        plan_rows = (
        []
        if drop_plan
        else db.query(BizPlan)
        .filter(BizPlan.result.in_(["进行中", "未开始", "未完成"]))
        .order_by(BizPlan.year.desc(), BizPlan.month.asc())
        .limit(8)
        .all()
        )
        _ledger_next = []
    nxt: List[str] = list(_ledger_next)
    for p in plan_rows:
        t = _short(p.title, 32)
        if t and t not in nxt:
            nxt.append(t)
        if len(nxt) >= 3:
            break
    if len(nxt) < 3:
        for project, _ in ranked:
            txt = f"{project}后续开发与联调"
            if project and txt not in nxt:
                nxt.append(txt)
            if len(nxt) >= 3:
                break
    if not nxt:
        nxt = ["下周计划待补充"]

    lines = ["* 本周重点工作完成情况"]
    for i, t in enumerate(done, start=1):
        lines.append(f"{i}.{t}")
    lines.append("")
    lines.append("* 下周工作安排")
    for i, t in enumerate(nxt, start=1):
        lines.append(f"{i}.{t}")

    return {
        "content": "\n".join(lines),
        "period": f"{monday.isoformat()} ~ {sunday.isoformat()}",
        "done": done,
        "next": nxt,
        "records": len(rows),
    }


# ---------------------------------------------------------------------------
# 任务执行
# ---------------------------------------------------------------------------
async def _run_report_task(tid: str, body: Dict[str, Any], user_id: int, username: str) -> None:
    db = SessionLocal()
    try:
        kind = body.get("type") or "monthly"
        end_s = body.get("end") or date.today().isoformat()
        start_s = body.get("start")
        end = date.fromisoformat(str(end_s)[:10])
        if kind in ("yearly", "述职"):
            start = date(end.year, 1, 1)
            end = date(end.year, 12, 31)
        elif not start_s:
            start = end - timedelta(days=6) if kind == "weekly" else end.replace(day=1)
        else:
            start = date.fromisoformat(str(start_s)[:10])
            if kind == "weekly":
                end = start + timedelta(days=6)

        _step(tid, "准备生成", "ok", f"类型：{kind}　区间：{start} ~ {end}")

        task_user = db.query(User).filter(User.id == user_id).first()
        is_admin = is_superuser(task_user, db)
        digest = _data_digest(db, start, end, is_admin, user_id)
        _step(
            tid,
            "读取工作数据",
            "ok",
            f"{digest.get('records', 0)} 条记录 · {digest.get('actualHours', 0)}h · "
            f"{len(digest.get('topProjects') or digest.get('projects') or [])} 个项目",
        )
        _finish(tid, period=digest.get("period", ""), digest=digest, brief={
            "records": digest.get("records", 0),
            "hours": digest.get("actualHours", 0),
        })

        from app.api.v1.prompt import get_prompt_text  # 本地导入，避免循环引用

        db_prompt = get_prompt_text(db, kind)
        prompt = db_prompt or DEFAULT_PROMPTS.get(kind) or REPORT_PROMPT.get(kind) or DEFAULT_PROMPTS["monthly"]
        src = "db" if (db_prompt or "").strip() else "default"
        extra = (body.get("extra") or "").strip()
        if extra:
            prompt += f"\n\n【额外要求】{extra}"
            src += "+extra"
        custom = (body.get("prompt") or "").strip()
        if custom:
            prompt = custom
            src = "custom"

        # 提示词里明确说「忽略计划 / 学习」时，数据源里就不要给，否则模型一定会写
        _drop_plan = _prompt_excludes(prompt, ("计划", "规划", "待办"))
        _drop_study = _prompt_excludes(prompt, ("学习", "成长"))
        if _drop_plan or _drop_study:
            _names = []
            if _drop_plan:
                _names.append("计划")
            if _drop_study:
                _names.append("学习")
            digest = _strip_digest(digest, _drop_plan, _drop_study)
            prompt += (
                "\n\n【数据说明】本次提供的数据里已经剔除"
                + "、".join(_names)
                + "。请不要写这些内容，也不要自行编造；只依据给定数据分析。"
            )
            _step(
                tid,
                "按提示词过滤数据",
                "ok",
                "已按提示词要求剔除：" + "、".join(_names) + "（模型不会再看到这部分数据）",
            )
        fmt = (body.get("format") or "md").lower()
        # 输出格式约束必须在提示词库/自定义内容之后追加，且优先级最高（DB 提示词可能写着「输出纯 Markdown」）
        prompt += format_instruction(fmt, "local")
        _KIND_LABEL = {"weekly": "周报", "monthly": "月报", "yearly": "年终总结", "shuzhi": "述职报告", "述职": "述职报告"}
        _period0 = (digest.get("period") or "").strip()
        _finish(
            tid,
            promptKey=kind,
            promptSource=src[:16],
            promptChars=len(prompt),
            kind=kind,
            title=(f"{_KIND_LABEL.get(kind, '报告')} {_period0}").strip(),
        )
        _src_label = "提示词库" if src.startswith("db") else ("本次自定义" if src == "custom" else "内置默认")
        _step(
            tid,
            "组装提示词",
            "ok",
            f"来源：{_src_label} · {len(prompt)} 字\n\n" + _brief_json(prompt, 4000),
        )
        _step(
            tid,
            "整理数据",
            "ok",
            f"记录 {digest.get('records', 0)} 条 · {digest.get('actualHours', 0)}h\n\n"
            + _brief_json(digest, 3000),
        )

        model = (body.get("model") or "").strip()
        _step(tid, "调用大模型", "run", f"模型：{model or '默认'}\n提示词 {len(prompt)} 字 · 数据 {len(json.dumps(digest, ensure_ascii=False))} 字")

        markdown = await _ai_write(
            prompt,
            digest,
            db,
            provider_id=body.get("providerId"),
            model_override=model or None,
            think=bool(body.get("think")),
        )
        used_ai = bool(markdown)
        if markdown:
            markdown = _clean_md(markdown)
            _thinking = ""
            try:
                from app.api.v1 import report as _report_mod

                _thinking = (getattr(_report_mod, "LAST_AI_THINKING", "") or "").strip()
            except Exception:  # noqa: BLE001
                pass
            if _thinking:
                _step(tid, "模型思考", "ok", _thinking[:4000])
                _finish(tid, thinking=_thinking[:8000])
            else:
                _step(
                    tid,
                    "模型思考",
                    "warn",
                    "本次没有返回推理内容。勾选左侧「深度思考」后，模型会先思考再作答，这里就能看到思考过程。",
                )
            _used = ""
            try:
                from app.api.v1 import report as _rm

                _pv = (getattr(_rm, "LAST_AI_PROVIDER", "") or "").strip()
                _md = (getattr(_rm, "LAST_AI_MODEL", "") or "").strip()
                if _pv or _md:
                    _used = f"{_pv} · {_md}" if (_pv and _md) else (_pv or _md)
                    _step(tid, "实际使用", "ok", _used)
                    _finish(tid, aiProvider=_pv, aiModel=_md)
            except Exception:  # noqa: BLE001
                pass
            _step(tid, "模型返回", "ok", _usage_text(len(markdown)))
        else:
            markdown = _fallback_markdown(kind, digest)
            _err = ""
            try:
                from app.api.v1 import report as _report_mod

                _err = (getattr(_report_mod, "LAST_AI_ERROR", "") or "").strip()
            except Exception:  # noqa: BLE001
                pass
            _step(
                tid,
                "模型不可用，改用数据模板",
                "warn",
                (_err[:150] if _err else "可在 API Key 管理里检查服务商"),
            )

        _step(tid, "排版整理", "ok", "Markdown 已清理")
        doc_id = None
        file_info = None
        report_title = (body.get("title") or f"{_KIND_LABEL.get(kind, '报告')} {_period0}").strip() or "AI 报告"
        if fmt in ("docx", "pdf"):
            try:
                _data = render_fallback_file(
                    fmt, report_title, markdown, template=(body.get("template") or "simple")
                )
                file_info = save_report_file(tid, _data, fmt)
                _step(
                    tid,
                    "生成文件",
                    "ok",
                    f"已生成真实 {fmt.upper()} 文件（{max(1, len(_data) // 1024)} KB），可直接下载 / 在「我的文档」查看",
                )
            except Exception as _fe:  # noqa: BLE001
                logger.warning("报告文件生成失败：%s", _fe)
                _step(tid, "生成文件", "warn", f"{_fe.__class__.__name__}: {str(_fe)[:160]}，本次仅保留 Markdown")
        try:
            from app.models.biz import BizPptDoc as _BizDoc

            _doc = _BizDoc(
                name=report_title[:180],
                doc_type=(fmt if fmt in ("docx", "pdf") else "md"),
                content=markdown,
                file_url=(file_info or {}).get("fileUrl"),
                source="ai",
                task_id=tid,
                username=username or "admin",
            )
            db.add(_doc)
            db.commit()
            doc_id = _doc.id
            _step(tid, "入库", "ok", f"我的文档 #{doc_id}")
        except Exception:  # noqa: BLE001
            db.rollback()
        _step(tid, "完成", "ok", f"格式：{fmt}" + (" · 文件已生成" if file_info else ""))
        _finish(
            tid,
            status="done",
            content=markdown,
            aiUsed=used_ai,
            format=fmt,
            docId=doc_id,
            fileName=(safe_file_name(report_title, fmt) if file_info else ""),
            filePath=(file_info or {}).get("filePath", ""),
            downloadUrl=(file_info or {}).get("downloadUrl", ""),
        )
    except Exception as e:  # noqa: BLE001
        _step(tid, "生成失败", "error", f"{e.__class__.__name__}: {str(e)[:200]}")
        _finish(tid, status="error", error=f"{e.__class__.__name__}: {str(e)[:300]}")
    finally:
        db.close()


async def _run_wecom_task(tid: str, body: Dict[str, Any], user_id: int, username: str) -> None:
    db = SessionLocal()
    try:
        user = db.query(User).get(user_id)
        _step(tid, "准备生成", "ok", "类型：企微周报")

        from app.api.v1.prompt import get_prompt_text  # 本地导入，避免循环引用

        db_prompt = get_prompt_text(db, "wecom")
        prompt = db_prompt or DEFAULT_PROMPTS["wecom"]
        src = "db" if (db_prompt or "").strip() else "default"
        custom = (body.get("prompt") or "").strip()
        if custom:
            prompt = custom
            src = "custom"

        _drop_plan = _prompt_excludes(prompt, ("计划", "规划", "待办"))
        _drop_study = _prompt_excludes(prompt, ("学习", "成长"))
        if _drop_plan or _drop_study:
            _note = []
            if _drop_plan:
                _note.append("计划")
            if _drop_study:
                _note.append("学习")
            prompt += (
                "\n\n【数据说明】本次数据里已经剔除"
                + "、".join(_note)
                + "，请不要写这些内容，也不要编造。"
            )
        built = _wecom_build(db, user, drop_plan=_drop_plan)
        _step(
            tid,
            "汇总本周工作",
            "ok",
            f"{built['records']} 条记录 · 区间 {built['period']}" + ("（已按提示词剔除计划）" if _drop_plan else ""),
        )
        _finish(tid, period=built["period"], brief={"records": built["records"]})
        _finish(
            tid,
            promptKey="wecom",
            promptSource=src,
            promptChars=len(prompt),
            kind="wecom",
            title=f"企微周报 {(built.get('period') or '').strip()}".strip(),
        )
        _src_label = "提示词库" if src == "db" else ("本次自定义" if src == "custom" else "内置默认")
        _step(
            tid,
            "组装提示词",
            "ok",
            f"来源：{_src_label} · {len(prompt)} 字\n\n" + _brief_json(prompt, 4000),
        )
        _step(
            tid,
            "整理数据",
            "ok",
            f"汇总 {built['records']} 条记录\n\n" + _brief_json({"raw": built["content"]}, 3000),
        )

        model = (body.get("model") or "").strip()
        _step(tid, "调用大模型润色", "run", f"模型：{model or '默认'}\n提示词 {len(prompt)} 字")
        polished = await _ai_write(
            prompt,
            {"raw": built["content"]},
            db,
            provider_id=body.get("providerId"),
            model_override=model or None,
            think=bool(body.get("think")),
        )
        content = built["content"]
        used_ai = False
        if polished:
            from app.api.v1.report import _trim_weekly

            content = _trim_weekly(polished)
            used_ai = True
            _thinking = ""
            try:
                from app.api.v1 import report as _report_mod

                _thinking = (getattr(_report_mod, "LAST_AI_THINKING", "") or "").strip()
            except Exception:  # noqa: BLE001
                pass
            if _thinking:
                _step(tid, "模型思考", "ok", _thinking[:4000])
                _finish(tid, thinking=_thinking[:8000])
            else:
                _step(
                    tid,
                    "模型思考",
                    "warn",
                    "本次没有返回推理内容。勾选左侧「深度思考」后，这里会显示模型的思考过程。",
                )
            _step(tid, "模型返回", "ok", _usage_text(len(content)))
        else:
            _step(tid, "模型不可用，使用规则版", "warn", "内容仍可直接复制")

        _step(tid, "完成", "ok", f"格式：{(body.get('format') or 'md').upper()}")
        _finish(
            tid,
            status="done",
            content=content,
            aiUsed=used_ai,
            format=(body.get("format") or "md").lower(),
            brief={"records": built["records"], "done": built["done"], "next": built["next"]},
        )
    except Exception as e:  # noqa: BLE001
        _step(tid, "生成失败", "error", f"{e.__class__.__name__}: {str(e)[:200]}")
        _finish(tid, status="error", error=f"{e.__class__.__name__}: {str(e)[:300]}")
    finally:
        db.close()


# ---------------------------------------------------------------------------
# PPT：按模板 + 数据集生成
# ---------------------------------------------------------------------------
PPT_OUT_DIR = os.path.join(os.environ.get("UPLOAD_DIR", "/app/uploads"), "ppt-out")



DECK_PLAN_21: List[Dict[str, Any]] = json.loads(
    r'''[{"page": 1, "type": "cover", "section": null, "visual": "kpi", "data": "close", "title_hint": "年度述职：一条价值主线"}, {"page": 2, "type": "toc", "section": null, "visual": "table", "data": "-", "title_hint": "五章，一次讲完"}, {"page": 3, "type": "section", "section": 1, "visual": "kpi", "data": "close", "title_hint": "日常工作：总量 + 一句话结论"}, {"page": 4, "type": "data", "section": 1, "visual": "kpi", "data": "close,daily_by_project", "title_hint": "记录、工时、项目数与集中度"}, {"page": 5, "type": "chart", "section": 1, "visual": "bar", "data": "daily_by_project.rows", "title_hint": "工时第一大户及其占比"}, {"page": 6, "type": "chart", "section": 1, "visual": "line", "data": "daily_by_month.rows", "title_hint": "峰值月份与原因"}, {"page": 7, "type": "section", "section": 2, "visual": "kpi", "data": "daily_by_month 首末月", "title_hint": "工作变化：一句话说清最大的变化"}, {"page": 8, "type": "chart", "section": 2, "visual": "compare", "data": "daily_by_month 首末月", "title_hint": "同口径前后对比 + 差值"}, {"page": 9, "type": "chart", "section": 2, "visual": "timeline", "data": "ledger,plan", "title_hint": "关键节点，把一年分成几段"}, {"page": 10, "type": "section", "section": 3, "visual": "kpi", "data": "plan,ledger", "title_hint": "能力提升：从能做什么到能独立做什么"}, {"page": 11, "type": "chart", "section": 3, "visual": "radar", "data": "项目,台账,问题", "title_hint": "高分项 + 短板项，各有一个"}, {"page": 12, "type": "mindmap", "section": 3, "visual": "mindmap", "data": "同上", "title_hint": "每个能力都能追到项目和数字"}, {"page": 13, "type": "chart", "section": 3, "visual": "bar", "data": "issue,ledger", "title_hint": "问题关闭与投入的关系"}, {"page": 14, "type": "section", "section": 4, "visual": "kpi", "data": "plan,ledger,issue", "title_hint": "工作亮点：三件事，都能被复用"}, {"page": 15, "type": "data", "section": 4, "visual": "kpi", "data": "全量", "title_hint": "三个亮点 + 三个结果数字"}, {"page": 16, "type": "chart", "section": 4, "visual": "compare", "data": "project,ledger", "title_hint": "改造前后对比 + 使用方数量"}, {"page": 17, "type": "mindmap", "section": 4, "visual": "mindmap", "data": "同上", "title_hint": "一个亮点，拆成可复制的四步"}, {"page": 18, "type": "section", "section": 5, "visual": "kpi", "data": "ledger,issue", "title_hint": "来年计划：一句话说明年主攻方向"}, {"page": 19, "type": "data", "section": 5, "visual": "table", "data": "plan,issue", "title_hint": "目标、KR、指标、时间四列"}, {"page": 20, "type": "chart", "section": 5, "visual": "timeline", "data": "-", "title_hint": "四个季度各一个里程碑"}, {"page": 21, "type": "end", "section": null, "visual": "kpi", "data": "全量", "title_hint": "三个数字 + 一个承诺"}]'''
)


def _ppt_outline_prompt(template_info: Dict[str, Any], ds_brief: Dict[str, Any], body: Dict[str, Any]) -> str:
    pages = template_info.get("slides") or []
    page_hint = "\n".join(
        f"{i + 1}. {p.get('title') or '未命名'}（原文：{' / '.join((p.get('texts') or [])[:3]) or '空'}）"
        for i, p in enumerate(pages[:20])
    )
    return (
        "你是一名资深研发汇报专家。请根据给定数据和模板结构，写出每一页 PPT 的标题与要点。\n"
        "要求：\n"
        "1. 只输出 JSON，不要任何解释、不要代码块标记。\n"
        '2. JSON 结构：{"slides":[{"title":"页标题","bullets":["要点1","要点2"]}]}\n'
        "3. 页数与模板页数一致（若模板没有页结构，则 6-10 页）。\n"
        "4. 每页 bullets 3-4 条，每条不超过 28 个汉字；数字必须来自给定数据，不得编造。\n"
        "5. 第一页是封面（含报告名称与统计区间），最后一页是下一步计划。\n"
        f"\n【模板结构】\n{page_hint or '（无模板结构，自由发挥）'}\n"
        f"\n【数据摘要】\n{json.dumps(ds_brief, ensure_ascii=False)[:4000]}\n"
        + (f"\n【额外要求】{body.get('extra')}\n" if body.get("extra") else "")
    )


def _parse_outline(text: str, fallback_pages: int) -> List[Dict[str, Any]]:
    """从模型输出里抠出 JSON，尽量宽容；失败返回空列表"""
    import re as _re

    if not text:
        return []
    raw = text.strip()
    raw = _re.sub(r"^```[a-zA-Z]*\s*", "", raw)
    raw = _re.sub(r"```\s*$", "", raw).strip()
    raw = raw.replace("\u201c", '"').replace("\u201d", '"')

    data = None
    for pattern in (r"\{[\s\S]*\}", r"\[[\s\S]*\]"):
        m = _re.search(pattern, raw)
        if not m:
            continue
        for cand in (m.group(0), m.group(0).replace("'", '"')):
            try:
                data = json.loads(cand)
                break
            except Exception:  # noqa: BLE001
                continue
        if data is not None:
            break
    if data is None:
        return []

    slides = data.get("slides") if isinstance(data, dict) else data
    if not isinstance(slides, list):
        return []

    out = []
    for s in slides[:30]:
        if isinstance(s, str):
            out.append({"title": s.strip()[:40] or "内容", "bullets": []})
            continue
        if not isinstance(s, dict):
            continue
        title = s.get("title") or s.get("标题") or s.get("name") or s.get("page") or ""
        bullets_raw = (
            s.get("bullets")
            or s.get("要点")
            or s.get("points")
            or s.get("content")
            or s.get("items")
            or []
        )
        if isinstance(bullets_raw, str):
            bullets_raw = [b for b in _re.split(r"[\n;\uff1b\u3001]+", bullets_raw) if b.strip()]
        bullets = [str(b).strip() for b in bullets_raw if str(b).strip()]
        title = str(title).strip()
        if title or bullets:
            vis = s.get("visual")
            if isinstance(vis, str):
                vis = {"kind": vis}
            out.append(
                {
                    "title": title or "内容",
                    "bullets": bullets[:6],
                    "visual": vis if isinstance(vis, dict) else None,
                    "stats": s.get("stats") if isinstance(s.get("stats"), list) else [],
                    "note": str(s.get("note") or "")[:140],
                    "type": str(s.get("type") or ""),
                    "section": s.get("section"),
                }
            )
    return out


def _fallback_outline(ds_brief: Dict[str, Any], label: str) -> List[Dict[str, Any]]:
    """AI 不可用时用数据拼一份能看的提纲"""
    close = ds_brief.get("close") or {}
    slides = [
        {"title": label or "工作汇报", "bullets": [f"统计区间：{ds_brief.get('period', '')}", "自动生成，可自行修改"]},
        {
            "title": "整体产出",
            "bullets": [
                f"记录 {close.get('records', 0)} 条 · 实际工时 {close.get('hours', 0)}h",
                f"覆盖项目 {close.get('projects', 0)} 个",
            ],
        },
    ]
    top = (ds_brief.get("datasets") or {}).get("daily_by_project") or {}
    rows = (top.get("rows") or [])[:5]
    if rows:
        slides.append(
            {
                "title": "主要投入",
                "bullets": [f"{r.get('项目', '')}：{r.get('工时', 0)}h / {r.get('记录数', 0)}条" for r in rows],
            }
        )
    led = (ds_brief.get("datasets") or {}).get("ledger") or {}
    if led.get("digest"):
        by_status = led["digest"].get("byStatus") or {}
        slides.append(
            {
                "title": "台账与风险",
                "bullets": [f"{k}：{v} 项" for k, v in list(by_status.items())[:5]] or ["暂无台账数据"],
            }
        )
    slides.append({"title": "下一步计划", "bullets": ["继续推进重点项目", "补齐遗留待办，跟踪风险闭环"]})
    return slides



def _shape_kind(shape) -> str:
    try:
        if shape.has_text_frame and (shape.text_frame.text or "").strip():
            return "text"
        if getattr(shape, "shape_type", None) == 13:
            return "pic"
        if getattr(shape, "has_chart", False) and shape.has_chart:
            return "chart"
        if getattr(shape, "has_table", False) and shape.has_table:
            return "table"
        if shape.has_text_frame:
            return "text"
    except Exception:  # noqa: BLE001
        pass
    return "other"


def _analyze_pages(path: str) -> List[Dict[str, Any]]:
    """逐页读出模板结构：每页有哪些文字框（含原文）、几张图、表格行数"""
    from pptx import Presentation

    prs = Presentation(path)
    out: List[Dict[str, Any]] = []
    for idx, slide in enumerate(prs.slides, start=1):
        texts = []
        pics = 0
        tables = 0
        charts = 0
        for shp in slide.shapes:
            kind = _shape_kind(shp)
            if kind == "pic":
                pics += 1
            elif kind == "table":
                tables += 1
            elif kind == "chart":
                charts += 1
            elif kind == "text":
                t = (shp.text_frame.text or "").strip()
                if not t:
                    continue
                texts.append(
                    {
                        "text": t,
                        "size": _pt_of(shp),
                        "w": int(shp.width or 0),
                        "h": int(shp.height or 0),
                        "decor": bool(re.fullmatch(r"\d{1,3}", t)) or len(t) <= 2,
                    }
                )
        texts.sort(key=lambda x: (x["decor"], -x["size"]))
        out.append(
            {
                "index": idx,
                "texts": texts[:8],
                "text_count": len(texts),
                "pic": pics,
                "table": tables,
                "chart": charts,
            }
        )
    return out


def _pt_of(shape) -> float:
    try:
        for p in shape.text_frame.paragraphs:
            for r in p.runs:
                if r.font.size:
                    return float(r.font.size.pt)
            break
    except Exception:  # noqa: BLE001
        pass
    return 0.0


def _blank(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    return bool(re.fullmatch(r"[\d\s\-./%:]{1,6}", t)) or len(t) <= 1


def _set_text_keep_style(tf, lines, cap_pt=18, bold=False) -> int:
    """写入文本并尽量沿用原字体/颜色；按框大小自动缩字号，返回写入字数"""
    import math as _m

    from pptx.util import Pt

    lines = [str(x).strip() for x in lines if str(x).strip()]
    if not lines:
        lines = [""]
    shape = getattr(tf, "_parent", None)
    w_pt = (shape.width / 12700.0) if getattr(shape, "width", None) else 0
    h_pt = (shape.height / 12700.0) if getattr(shape, "height", None) else 0
    size = None
    color = None
    name = None
    was_bold = False
    for p in tf.paragraphs:
        for r in p.runs:
            size = r.font.size
            try:
                color = r.font.color.rgb
            except Exception:  # noqa: BLE001
                color = None
            name = r.font.name
            was_bold = bool(r.font.bold)
            if size or color or name:
                break
        if size or color or name:
            break
    base = min(float(cap_pt), float(size.pt) if size else float(cap_pt))
    fs = max(9.0, base)
    while fs > 9:
        cpl = max(8, int(w_pt / fs)) if w_pt else 14
        used = sum(max(1, _m.ceil(len(t) / cpl)) for t in lines)
        if used * fs * 1.35 <= (h_pt or fs * 1.35 * len(lines)):
            break
        fs -= 1
    tf.word_wrap = True
    tf.text = "\n".join(lines)
    for p in tf.paragraphs:
        for r in p.runs:
            r.font.size = Pt(max(9, int(fs)))
            if was_bold or bold:
                r.font.bold = True
            if color is not None:
                try:
                    r.font.color.rgb = color
                except Exception:  # noqa: BLE001
                    pass
            if name:
                r.font.name = name
    return sum(len(t) for t in lines)


def _drop_shape(shape) -> None:
    try:
        el = shape._element
        el.getparent().remove(el)
    except Exception:  # noqa: BLE001
        pass


def _page_chart(title: str, ds_rows: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """根据页标题决定这页画什么图（有数据才画）"""
    t = title or ""
    bp = (ds_rows.get("daily_by_project") or {}).get("rows") or []
    bm = (ds_rows.get("daily_by_month") or {}).get("rows") or []
    ledger = (ds_rows.get("ledger") or {}).get("rows") or []
    if any(k in t for k in ("项目", "工时", "投入", "开发")):
        rows = sorted([r for r in bp if float(r.get("工时") or 0) > 0], key=lambda r: -float(r.get("工时") or 0))[:8]
        if rows:
            return {
                "kind": "col",
                "categories": [str(r.get("项目") or "-")[:12] for r in rows],
                "values": [round(float(r.get("工时") or 0), 1) for r in rows],
            }
    if any(k in t for k in ("月", "趋势", "季度", "统计")):
        rows = sorted(bm, key=lambda r: str(r.get("月份") or ""))
        if len(rows) >= 2:
            return {
                "kind": "line",
                "categories": [str(r.get("月份") or "") for r in rows],
                "values": [round(float(r.get("工时") or 0), 1) for r in rows],
            }
    if any(k in t for k in ("台账", "风险", "问题", "遗留")):
        if ledger:
            from collections import Counter

            cnt = Counter(str(r.get("状态") or "未填") for r in ledger)
            return {"kind": "col", "categories": list(cnt.keys())[:6], "values": [int(v) for v in list(cnt.values())[:6]]}
    return None


_CHART_COLORS = [
    (37, 99, 235), (16, 185, 129), (245, 158, 11), (239, 68, 68),
    (139, 92, 246), (6, 182, 212), (132, 204, 22), (236, 72, 153),
]


def _png_font(size: int):
    from PIL import ImageFont

    for path in (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:  # noqa: BLE001
                continue
    return ImageFont.load_default()


def _chart_png(chart: Dict[str, Any], out_path: str, title: str = "") -> bool:
    """PIL 画图：名字长的类目用横向条形（中文项目名不会被挤成一坨），短的用竖向柱"""
    try:
        from PIL import Image, ImageDraw

        cats = [str(c) for c in (chart.get("categories") or [])]
        vals = [float(v or 0) for v in (chart.get("values") or [])]
        pairs = sorted(zip(cats, vals), key=lambda x: -x[1])[:8]
        if not pairs:
            return False
        cats = [c for c, _ in pairs]
        vals = [v for _, v in pairs]
        W, H = 1600, 900
        img = Image.new("RGB", (W, H), (255, 255, 255))
        d = ImageDraw.Draw(img)
        f_t, f_l, f_v = _png_font(30), _png_font(26), _png_font(26)
        mx = max(vals) or 1.0
        horizontal = any(len(c) > 6 for c in cats)
        kind = str(chart.get("kind") or "").lower()
        if title:
            d.text((70, 44), str(title)[:24], font=f_t, fill=(15, 23, 42))
        if kind == "pie":
            total = sum(vals) or 1.0
            cx, cy, r = 640, 500, 300
            start = -90.0
            legend_x = 1050
            for i, (cat, val) in enumerate(zip(cats, vals)):
                extent = 360.0 * (val / total)
                d.pieslice([cx - r, cy - r, cx + r, cy + r], start, start + extent, fill=_CHART_COLORS[i % len(_CHART_COLORS)])
                ly = 180 + i * 62
                d.rectangle([legend_x, ly, legend_x + 26, ly + 26], fill=_CHART_COLORS[i % len(_CHART_COLORS)])
                pct = 100.0 * val / total
                d.text((legend_x + 40, ly + 13), f"{cat[:14]}  {val:g}（{pct:.0f}%）", font=f_l, fill=(51, 65, 85), anchor="lm")
                start += extent
            hole = 120
            d.ellipse([cx - hole, cy - hole, cx + hole, cy + hole], fill=(255, 255, 255))
            d.text((cx, cy), "合计\n%g" % total, font=f_t, fill=(30, 41, 59), anchor="mm", align="center")
        elif kind == "radar":
            import math

            n = max(3, min(6, len(cats)))
            cats, vals = cats[:n], vals[:n]
            mxr = max(vals) or 5.0
            cx, cy, r = 800, 500, 300
            for ring in range(1, 5):
                rr = r * ring / 4
                pts = [
                    (cx + rr * math.cos(-math.pi / 2 + 2 * math.pi * i / n), cy + rr * math.sin(-math.pi / 2 + 2 * math.pi * i / n))
                    for i in range(n + 1)
                ]
                d.line(pts, fill=(226, 232, 240), width=3)
            for i in range(n):
                ang = -math.pi / 2 + 2 * math.pi * i / n
                d.line([(cx, cy), (cx + r * math.cos(ang), cy + r * math.sin(ang))], fill=(226, 232, 240), width=3)
                lx, ly = cx + (r + 70) * math.cos(ang), cy + (r + 70) * math.sin(ang)
                d.text((lx, ly), cats[i][:8], font=f_l, fill=(51, 65, 85), anchor="mm")
            poly = []
            for i, val in enumerate(vals):
                ang = -math.pi / 2 + 2 * math.pi * i / n
                rr = r * (val / mxr if mxr else 0)
                poly.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
            d.polygon(poly, fill=(191, 219, 254), outline=(37, 99, 235))
            for (x, y) in poly:
                d.ellipse([x - 9, y - 9, x + 9, y + 9], fill=(37, 99, 235))
        elif horizontal:
            left_w, right_pad, top, bottom = 430, 190, 130, 70
            plot_h = H - top - bottom
            slot = plot_h / len(cats)
            bh = min(slot * 0.58, 74)
            for i, (cat, val) in enumerate(zip(cats, vals)):
                cy = top + slot * i + slot / 2
                label = cat if len(cat) <= 16 else cat[:15] + "…"
                d.text((left_w - 18, cy), label, font=f_l, fill=(51, 65, 85), anchor="rm")
                bw = (W - left_w - right_pad) * (val / mx if mx else 0)
                d.rounded_rectangle([left_w, cy - bh / 2, left_w + max(bw, 6), cy + bh / 2], radius=10, fill=_CHART_COLORS[i % len(_CHART_COLORS)])
                d.text((left_w + max(bw, 6) + 14, cy), "%g" % val, font=f_v, fill=(30, 41, 59), anchor="lm")
        else:
            pad_l, pad_r, pad_t, pad_b = 150, 90, 150, 170
            plot_w, plot_h = W - pad_l - pad_r, H - pad_t - pad_b
            for i in range(5):
                y = pad_t + plot_h * i / 4
                d.line([(pad_l, y), (W - pad_r, y)], fill=(229, 231, 235), width=2)
                d.text((46, y), "%d" % round(mx * (4 - i) / 4), font=f_l, fill=(148, 163, 184), anchor="lm")
            slot = plot_w / len(cats)
            bw = slot * 0.46
            for i, (cat, val) in enumerate(zip(cats, vals)):
                x = pad_l + slot * i + (slot - bw) / 2
                h = plot_h * (val / mx if mx else 0)
                y0 = pad_t + plot_h - h
                d.rounded_rectangle([x, y0, x + bw, pad_t + plot_h], radius=12, fill=_CHART_COLORS[i % len(_CHART_COLORS)])
                d.text((x + bw / 2, y0 - 32), "%g" % val, font=f_v, fill=(30, 41, 59), anchor="mm")
                label = cat[:8] + ("…" if len(cat) > 8 else "")
                d.text((x + bw / 2, pad_t + plot_h + 28), label, font=f_l, fill=(71, 85, 105), anchor="ma")
        img.save(out_path, "PNG")
        return True
    except Exception:  # noqa: BLE001
        return False


def _insert_chart_picture(slide, box, chart: Dict[str, Any], out_dir: str, title: str = "") -> bool:
    try:
        if not out_dir:
            return False
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception:  # noqa: BLE001
            pass
        key = "|".join(str(x) for x in (chart.get("categories") or [])) + "#" + "|".join(str(x) for x in (chart.get("values") or [])) + "#" + str(chart.get("kind") or "")
        fn = os.path.join(out_dir, "chart-%08d.png" % (abs(hash(key)) % 10 ** 8))
        if not os.path.exists(fn) and not _chart_png(chart, fn, title):
            return False
        slide.shapes.add_picture(fn, *box)
        return True
    except Exception:  # noqa: BLE001
        return False


def _chart_into_slide(slide, box, chart: Dict[str, Any]) -> bool:
    try:
        from pptx.chart.data import CategoryChartData
        from pptx.enum.chart import XL_CHART_TYPE
        from pptx.util import Pt

        data = CategoryChartData()
        cats = [str(c)[:14] for c in (chart.get("categories") or [])][:10]
        vals = [float(v or 0) for v in (chart.get("values") or [])][:10]
        if not cats or not vals:
            return False
        data.categories = cats
        data.add_series("工时/数量", vals)
        s = slide.shapes.add_chart(
            XL_CHART_TYPE.LINE_MARKERS if chart.get("kind") == "line" else XL_CHART_TYPE.COLUMN_CLUSTERED,
            *box,
            data,
        ).chart
        s.has_legend = False
        try:
            s.has_title = False
            s.category_axis.tick_labels.font.size = Pt(9)
            s.value_axis.tick_labels.font.size = Pt(9)
            s.value_axis.has_major_gridlines = True
        except Exception:  # noqa: BLE001
            pass
        return True
    except Exception:  # noqa: BLE001
        return False


_STAT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(小时|个|条|次|天|项|%|页)")


def _mindmap_into_slide(slide, box, mm: Dict[str, Any]) -> bool:
    """脑图：根节点 + 3-6 个一级分支（左右交替），直角连线"""
    try:
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_CONNECTOR
        from pptx.util import Emu, Pt

        root_txt = str(mm.get("root") or mm.get("title") or "能力树")[:12]
        branches = [str(b) for b in (mm.get("branches") or mm.get("children") or [])][:6]
        if not branches:
            return False
        x, y, w, h = box
        cx, cy = x + w // 2, y + h // 2
        root_w, root_h = int(w * 0.20), int(h * 0.13)
        rb = slide.shapes.add_textbox(Emu(cx - root_w // 2), Emu(cy - root_h // 2), Emu(root_w), Emu(root_h))
        rb.fill.solid()
        rb.fill.fore_color.rgb = RGBColor(0x2F, 0x5B, 0xEA)
        tf = rb.text_frame
        tf.text = root_txt
        for p_ in tf.paragraphs:
            p_.alignment = 2
            for r in p_.runs:
                r.font.size = Pt(15)
                r.font.bold = True
                r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        lanes = (branches[0::2], branches[1::2])  # 左、右
        for side, items in zip((0, 1), lanes):
            mx = x + int(w * (0.20 if side == 0 else 0.80))
            for i, text in enumerate(items):
                total = max(1, len(items))
                by = y + int(h * (i + 1) / (total + 1)) - int(h * 0.05)
                bw, bh = int(w * 0.24), int(h * 0.11)
                bx = mx - bw if side == 0 else mx
                box_shape = slide.shapes.add_textbox(Emu(bx), Emu(by), Emu(bw), Emu(bh))
                box_shape.fill.solid()
                box_shape.fill.fore_color.rgb = RGBColor(0xF1, 0xF5, 0xF9)
                box_shape.line.color.rgb = RGBColor(0xC9, 0xD2, 0xDE)
                tf2 = box_shape.text_frame
                tf2.word_wrap = True
                tf2.text = text[:18]
                for p_ in tf2.paragraphs:
                    for r in p_.runs:
                        r.font.size = Pt(12)
                        r.font.color.rgb = RGBColor(0x16, 0x20, 0x2B)
                try:
                    ln = slide.shapes.add_connector(
                        MSO_CONNECTOR.ELBOW,
                        Emu(cx if side == 0 else cx),
                        Emu(cy),
                        Emu(bx + bw // 2 if side == 0 else bx),
                        Emu(by + bh // 2),
                    )
                    ln.line.color.rgb = RGBColor(0xC9, 0xD2, 0xDE)
                    ln.line.width = Emu(19050)
                except Exception:  # noqa: BLE001
                    pass
        return True
    except Exception:  # noqa: BLE001
        return False


def _table_into_slide(slide, box, tb: Dict[str, Any]) -> bool:
    """表格：columns + rows（≤6 行 4 列）"""
    try:
        from pptx.util import Emu, Pt

        cols = [str(c) for c in (tb.get("columns") or [])][:4]
        rows = tb.get("rows") or []
        if not cols or not rows:
            return False
        rows = rows[:6]
        x, y, w, h = box
        shape = slide.shapes.add_table(len(rows) + 1, len(cols), Emu(x), Emu(y), Emu(w), Emu(h))
        table = shape.table
        for j, c in enumerate(cols):
            cell = table.cell(0, j)
            cell.text = c[:14]
            for p_ in cell.text_frame.paragraphs:
                for r in p_.runs:
                    r.font.size = Pt(12)
                    r.font.bold = True
        for i, row in enumerate(rows, start=1):
            for j in range(len(cols)):
                val = row[j] if isinstance(row, (list, tuple)) and j < len(row) else ""
                cell = table.cell(i, j)
                cell.text = str(val)[:18]
                for p_ in cell.text_frame.paragraphs:
                    for r in p_.runs:
                        r.font.size = Pt(11)
        return True
    except Exception:  # noqa: BLE001
        return False


def _timeline_into_slide(slide, box, tl: Dict[str, Any]) -> bool:
    """时间轴：一条横线 + 3-6 个节点（上下来回）"""
    try:
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Emu, Pt

        nodes = tl.get("nodes") or tl.get("items") or []
        if not nodes:
            return False
        nodes = nodes[:6]
        x, y, w, h = box
        ay = y + h // 2
        bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(x + int(w * 0.04)), Emu(ay - 4000), Emu(int(w * 0.92)), Emu(9000))
        bar.fill.solid()
        bar.fill.fore_color.rgb = RGBColor(0xC9, 0xD2, 0xDE)
        bar.line.fill.background()
        slot = int(w * 0.92) / len(nodes)
        for i, nd in enumerate(nodes):
            if isinstance(nd, dict):
                when = str(nd.get("when") or nd.get("label") or "")[:10]
                what = str(nd.get("what") or nd.get("text") or "")[:26]
            else:
                when, what = "", str(nd)[:26]
            nx = x + int(w * 0.04) + int(slot * (i + 0.5))
            up = i % 2 == 0
            dot = slide.shapes.add_shape(MSO_SHAPE.OVAL, Emu(nx - 9000), Emu(ay - 9000), Emu(18000), Emu(18000))
            dot.fill.solid()
            dot.fill.fore_color.rgb = RGBColor(0x2F, 0x5B, 0xEA)
            dot.line.fill.background()
            tw, th = int(slot * 0.86), int(h * 0.26)
            tx = nx - tw // 2
            ty = ay - th - int(h * 0.06) if up else ay + int(h * 0.06)
            tb_ = slide.shapes.add_textbox(Emu(tx), Emu(ty), Emu(tw), Emu(th))
            tf = tb_.text_frame
            tf.word_wrap = True
            tf.text = (when + "\n" + what).strip()
            for p_ in tf.paragraphs:
                p_.alignment = 2
                for r in p_.runs:
                    r.font.size = Pt(11)
                    r.font.color.rgb = RGBColor(0x16, 0x20, 0x2B)
        return True
    except Exception:  # noqa: BLE001
        return False


def _stat_cards(slide, left: int, top: int, width: int, items: List[Dict[str, str]], h: int) -> int:
    """大数字卡（stat callout）：数字大、标签小，一页最多 4 张"""
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Emu, Pt

    n = max(1, min(4, len(items)))
    gap = int(width * 0.03)
    cw = int((width - gap * (n - 1)) / n)
    for i, it in enumerate(items[:n]):
        x = left + i * (cw + gap)
        try:
            card = slide.shapes.add_textbox(Emu(x), Emu(top), Emu(cw), Emu(h))
            card.fill.solid()
            card.fill.fore_color.rgb = RGBColor(0xF8, 0xFA, 0xFC)
            card.line.color.rgb = RGBColor(0xE2, 0xE8, 0xF0)
            card.line.width = Pt(0.75)
            num = slide.shapes.add_textbox(Emu(x), Emu(top + int(h * 0.10)), Emu(cw), Emu(int(h * 0.52)))
            ntf = num.text_frame
            ntf.vertical_anchor = MSO_ANCHOR.MIDDLE
            ntf.text = it["value"]
            for para in ntf.paragraphs:
                para.alignment = PP_ALIGN.CENTER
                for run in para.runs:
                    run.font.size = Pt(40)
                    run.font.bold = True
                    run.font.color.rgb = RGBColor(*_CHART_COLORS[i % len(_CHART_COLORS)])
            lab = slide.shapes.add_textbox(Emu(x), Emu(top + int(h * 0.62)), Emu(cw), Emu(int(h * 0.34)))
            ltf = lab.text_frame
            ltf.word_wrap = True
            ltf.vertical_anchor = MSO_ANCHOR.TOP
            ltf.text = it["label"]
            for para in ltf.paragraphs:
                para.alignment = PP_ALIGN.CENTER
                for run in para.runs:
                    run.font.size = Pt(12)
                    run.font.color.rgb = RGBColor(0x47, 0x55, 0x69)
        except Exception:  # noqa: BLE001
            continue
    return len(items[:n])


def _bullet_rows(slide, left: int, top: int, width: int, bullets: List[str], pt: int, row_h: int, gap: int) -> int:
    """要点行卡片：浅底 + 左侧色条 + 文本（都用 textbox 拼，避免形状默认阴影）"""
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR
    from pptx.util import Emu, Pt

    emu_pt = int(Emu(12700).emu)
    written = 0
    y = top
    chars_per_line = max(8, int(width / (emu_pt * pt * 1.16)))
    for i, text in enumerate(bullets):
        txt = str(text)
        lines = max(1, -(-len(txt) // chars_per_line))
        h = int(max(row_h, emu_pt * pt * (lines * 1.55 + 0.9)))
        try:
            card = slide.shapes.add_textbox(Emu(left), Emu(y), Emu(width), Emu(h))
            card.fill.solid()
            card.fill.fore_color.rgb = RGBColor(0xF8, 0xFA, 0xFC)
            card.line.color.rgb = RGBColor(0xE2, 0xE8, 0xF0)
            card.line.width = Pt(0.75)
            bar = slide.shapes.add_textbox(Emu(left), Emu(y), Emu(emu_pt * 22), Emu(h))
            bar.fill.solid()
            bar.fill.fore_color.rgb = RGBColor(*_CHART_COLORS[i % len(_CHART_COLORS)])
            bar.line.fill.background()
            tb = slide.shapes.add_textbox(
                Emu(left + emu_pt * 40), Emu(y), Emu(width - emu_pt * 52), Emu(h)
            )
            tf = tb.text_frame
            tf.word_wrap = True
            tf.margin_top = 0
            tf.margin_bottom = 0
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf.text = txt
            for para in tf.paragraphs:
                para.line_spacing = 1.2
                for run in para.runs:
                    run.font.size = Pt(pt)
                    run.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
            written += len(txt)
        except Exception:  # noqa: BLE001
            continue
        y += h + gap
    return written


def _fill_one_slide(slide, page: Dict[str, Any], chart: Optional[Dict[str, Any]], slide_w: int = 0, slide_h: int = 0, chart_dir: str = "") -> Dict[str, int]:
    """一页新内容：标题沿用模板标题框（或自建），正文自建文本框，旧文字全清，大图换原生图表"""
    from pptx.util import Emu, Pt

    SW = int(slide_w or 9144000)
    SH = int(slide_h or 6858000)
    shapes = list(slide.shapes)
    texts = [s for s in shapes if getattr(s, "has_text_frame", False)]
    pics = [s for s in shapes if getattr(s, "shape_type", None) == 13]
    stat = {"cleared": 0, "written": 0, "chart": 0, "pic_removed": 0, "chart_removed": 0}
    # 模板自带的原生图表/表格先清掉，否则会压在我们新画的可视化上
    for shp in list(slide.shapes):
        try:
            if getattr(shp, "has_chart", False) or getattr(shp, "has_table", False):
                _drop_shape(shp)
                stat["chart_removed"] += 1
        except Exception:  # noqa: BLE001
            pass

    def _area(sh):
        return int(sh.width or 0) * int(sh.height or 0)

    def _decor(sh) -> bool:
        t = (sh.text_frame.text or "").strip()
        return bool(re.fullmatch(r"[\d\s\-./%:]{1,6}", t)) or len(t) <= 2

    title = str(page.get("title") or "").strip()[:24]
    bullets = [str(b).strip()[:70] for b in (page.get("bullets") or []) if str(b).strip()]
    vis = page.get("visual") if isinstance(page.get("visual"), dict) else {}
    vkind = str(vis.get("kind") or "").lower()

    # 标题：挑一个够宽、位置靠上、字号最大的模板标题框
    tops = [
        t
        for t in texts
        if not _decor(t) and (t.width or 0) >= SW * 0.22 and int(t.top or 0) <= SH * 0.55
    ]
    head = max(tops, key=_pt_of) if tops else None
    head_bottom = 0
    if head is not None and title:
        stat["written"] += _set_text_keep_style(head.text_frame, [title], 26, bold=True)
        head_bottom = int(head.top or 0) + int(head.height or 0)
    elif title:
        box = slide.shapes.add_textbox(Emu(int(SW * 0.06)), Emu(int(SH * 0.06)), Emu(int(SW * 0.88)), Emu(int(SH * 0.16)))
        tf = box.text_frame
        tf.word_wrap = True
        tf.text = title
        for p in tf.paragraphs:
            for r in p.runs:
                r.font.size = Pt(26)
                r.font.bold = True
        stat["written"] += len(title)
        head_bottom = int(SH * 0.22)

    # 其余模板文字全部清空（包括去年的统计周期、汇报人、装饰数字）
    for shp in texts:
        if shp is head:
            continue
        try:
            if (shp.text_frame.text or "").strip():
                shp.text_frame.text = ""
                stat["cleared"] += 1
        except Exception:  # noqa: BLE001
            pass

    # 大图 → 原生图表（小装饰图保留）；有图表的页不再叠正文，避免压在图上看不清
    big = [p for p in pics if _area(p) >= SW * SH * 0.22]
    big.sort(key=lambda s: -_area(s))
    chart_left = 0
    for target in big:
        x, y, w, h = int(target.left or 0), int(target.top or 0), int(target.width or 0), int(target.height or 0)
        if w * h > SW * SH * 0.6:
            x, y = int(SW * 0.03), int(SH * 0.16)
            w, h = int(SW * 0.94), int(SH * 0.80)
        use_chart = chart
        if vkind in ("bar", "column", "col", "line", "pie", "radar") and (vis.get("categories") or vis.get("values")):
            use_chart = {
                "kind": vkind,
                "categories": vis.get("categories") or [],
                "values": vis.get("values") or [],
                "series": vis.get("series") or [],
            }
        ok = _insert_chart_picture(slide, (x, y, w, h), use_chart, chart_dir, "") or _chart_into_slide(
            slide, (x, y, w, h), use_chart
        )
        if ok:
            for p in big:
                _drop_shape(p)
                stat["pic_removed"] += 1
            stat["chart"] = 1
            bullets = []
            break
        chart_left = x + w

    # 没有可替换的大图时：按模型给的 visual 在内容区渲染一张可视化
    if not stat["chart"] and vkind:
        box_y = max(head_bottom + int(SH * 0.03), int(SH * 0.18))
        box_x, box_w = int(SW * 0.06), int(SW * 0.88)
        box_h = int(SH * 0.90) - box_y
        box = (box_x, box_y, box_w, box_h)
        drew = False
        if vkind in ("bar", "column", "col", "line", "pie", "radar") and (vis.get("categories") or vis.get("values")):
            ch = {
                "kind": vkind,
                "categories": vis.get("categories") or [],
                "values": vis.get("values") or [],
                "series": vis.get("series") or [],
            }
            drew = _insert_chart_picture(slide, box, ch, chart_dir, "")
        elif vkind == "mindmap":
            drew = _mindmap_into_slide(slide, box, vis)
        elif vkind == "table":
            drew = _table_into_slide(slide, box, vis)
        elif vkind == "timeline":
            drew = _timeline_into_slide(slide, box, vis)
        elif vkind == "compare":
            left = vis.get("left") or {}
            right = vis.get("right") or {}
            items = [
                {"value": str(left.get("value") or "")[:12], "label": str(left.get("label") or "年初")[:12]},
                {"value": str(right.get("value") or "")[:12], "label": str(right.get("label") or "年末")[:12]},
            ]
            if items[0]["value"] and items[1]["value"]:
                _stat_cards(slide, box_x, box_y, box_w, items, int(SH * 0.20))
                drew = True
        if drew:
            stat["chart"] = 1
            bullets = []

    # 正文：自建文本框，放标题下方（左侧有大图时避开）
    if bullets:
        by = min(int(SH * 0.72), max(head_bottom + int(SH * 0.02), int(SH * 0.26)))
        bh = int(SH * 0.92) - by
        if bh < int(SH * 0.2):
            by = int(SH * 0.26)
            bh = int(SH * 0.6)
        left = int(SW * 0.07)
        # 整页底色是图片（封面/尾页那种）→ 文字放右半边，别压在图上看不清
        bg_pic = False
        try:
            bg_pic = int(slide.background.fill.type) == 6
        except Exception:  # noqa: BLE001
            bg_pic = False
        if bg_pic:
            left = int(SW * 0.30)
        if int(page.get("index") or 0) == 1:
            # 封面：图/装饰在左，文字放右半边
            left = int(SW * 0.30)
            by = max(by, int(SH * 0.52))
            bh = int(SH * 0.92) - by
        keep_pics = [p for p in pics if _area(p) >= SW * SH * 0.05]
        for p in keep_pics:
            right = int(p.left or 0) + int(p.width or 0)
            if right <= SW * 0.45:
                left = max(left, right + int(SW * 0.03))
        avail = int(SW * 0.94) - left
        if avail < SW * 0.4:
            left, avail = int(SW * 0.07), int(SW * 0.86)
        # 高度按内容估（别留一大块空白板），并整体略上移贴近标题
        line_pt = 15 if len(bullets) >= 5 else 17
        per_col = (len(bullets) + 1) // 2 if len(bullets) >= 5 else len(bullets)
        need = int(Emu(12700).emu * line_pt * (per_col * 1.75 + 0.8))
        if need > 0:
            bh = min(bh, max(need, int(SH * 0.16)))
        # 版式多样：能抽出数字要点时，先铺一排大数字卡（stat callout）
        stat_items: List[Dict[str, str]] = []
        used_idx: List[int] = []
        for st in (page.get("stats") or [])[:3]:
            try:
                v = str(st.get("value") or "").strip()
                lb = str(st.get("label") or "").strip()
                if v and lb:
                    stat_items.append({"value": v[:12], "label": lb[:14]})
            except Exception:  # noqa: BLE001
                continue
        for idx, b in enumerate(bullets if not stat_items else []):
            m = _STAT_RE.search(b)
            if not m:
                continue
            label = re.sub(r"^[^，,。；;：:]*[，,。；;：:]\s*", "", b).strip()
            stat_items.append({"value": m.group(1) + m.group(2), "label": (label or b)[:16]})
            used_idx.append(idx)
            if len(stat_items) >= 3:
                break
        if len(stat_items) >= 2:
            card_h = int(SH * 0.22)
            _stat_cards(slide, left, by, avail, stat_items, card_h)
            bullets = [b for i, b in enumerate(bullets) if i not in used_idx]
            by = by + card_h + int(SH * 0.03)
            bh = max(int(SH * 0.28), int(SH * 0.92) - by)
        pt = 15 if len(bullets) >= 5 else 17
        cols = 2 if len(bullets) >= 5 and avail >= SW * 0.6 else 1
        per_col = (len(bullets) + cols - 1) // cols
        row_h = int(Emu(12700).emu * pt * 2.0)
        gap = int(SH * 0.018)
        col_w = int(avail * 0.47) if cols == 2 else avail
        col_gap = int(avail * 0.06) if cols == 2 else 0
        top = by
        if cols == 1:
            need = per_col * row_h + (per_col - 1) * gap
            if need < bh:
                top = by + int((bh - need) * 0.25)
        for ci in range(cols):
            chunk = bullets[ci * per_col: (ci + 1) * per_col]
            if not chunk:
                continue
            stat["written"] += _bullet_rows(
                slide, left + ci * (col_w + col_gap), top, col_w, chunk, pt, row_h, gap
            )

    return stat


def _slice_brief(ds_brief: Dict[str, Any], spec: str) -> Dict[str, Any]:
    """只把这一页用得上的数据集喂给模型，避免整份 brief 被截断成非法 JSON"""
    names = [x.strip() for x in str(spec or "").replace("，", ",").split(",") if x.strip()]
    if not names or names == ["-"]:
        return ds_brief
    out: Dict[str, Any] = {}
    for nm in names:
        key = nm.split(".")[0]
        if key in ds_brief:
            out[key] = ds_brief[key]
        elif nm in ds_brief:
            out[nm] = ds_brief[nm]
    if "close" not in out and "close" in ds_brief:
        out["close"] = ds_brief["close"]
    return out or ds_brief


def _page_prompt(
    page: Dict[str, Any],
    ds_brief: Dict[str, Any],
    label: str,
    total: int,
    plan_entry: Optional[Dict[str, Any]] = None,
) -> str:
    olds = " / ".join(t["text"][:26] for t in page.get("texts", [])[:4])
    plan_entry = plan_entry or {}
    spec = str(plan_entry.get("data") or "")
    data = _brief_json(_slice_brief(ds_brief, spec), 4000)
    vis = str(plan_entry.get("visual") or "")
    goal = str(plan_entry.get("goal") or "")
    hint = str(plan_entry.get("title_hint") or "")
    return (
        f"你在做一份「{label}」的述职型 PPT，共 {total} 页，现在只写第 {page['index']} 页。\n"
        f"本页任务：{goal or '（按整体结构自行安排）'}\n"
        f"建议主视觉：{vis or 'kpi'}；标题方向：{hint or '（自拟结论句）'}\n"
        f"这一页模板结构：文字框 {page.get('text_count', 0)} 个，图片 {page.get('pic', 0)} 张，表格 {page.get('table', 0)} 个。"
        f"原页文字（旧的，必须被替换）：{olds or '（无）'}\n"
        f"可用数据（JSON，取自本项目真实工时/台账/计划，只给这一页用得上的）：\n{data}\n\n"
        "只输出 JSON，结构：\n"
        '{"title":"本页结论句",'
        '"type":"cover|toc|section|data|chart|end",'
        '"stats":[{"value":"1710 小时","label":"累计投入"}],'
        '"visual":{"kind":"bar|line|pie|radar|mindmap|table|timeline|compare|kpi",'
        '"categories":["类目"],"values":[1],'
        '"root":"脑图根","branches":["分支"],'
        '"columns":["列"],"rows":[["值"]],'
        '"nodes":[{"when":"05 月","what":"并行项目到 4 个"}],'
        '"left":{"value":"92%","label":"5 月 Top1 占比"},"right":{"value":"36%","label":"11 月 Top1 占比"}},'
        '"bullets":["要点"],"note":"口播稿 ≤60 字"}\n\n'
        "硬约束（违反即扣分）：\n"
        "1) title ≤22 字，是结论句不是名词短语，不要「第X页/本节」；\n"
        "2) bullets 3-5 条，每条 ≤26 字，一条一件事，句尾不加句号；\n"
        "3) 只用数据里出现的项目名/数字/日期；派生指标只允许：台账闭环率=(total-open)/total、Top3 占比、月均工时、问题关闭率；\n"
        "4) 数字必须带单位；率必须写清分母（如 17/25=68%）；\n"
        "5) 图表页：结论写进 title 和 visual 里，bullets 最多 2 条，口播放 note；\n"
        "6) 饼图类目 2-5 个；折线 ≥6 个点；雷达固定 5 轴（交付/质量/协作/沉淀/工具化，1-5 分，必须有一项 ≤3）；\n"
        "7) 脑图 ≤3 级、分支 ≤6 个、每项 ≤10 字；表格 ≤4 列 6 行；时间轴 4-6 个节点且按真实时间；\n"
        "8) 不许出现「赋能/闭环/全面提升/持续推进」这类空话，也不许写「2025 年」「去年」；\n"
        "9) 不同页不要用同一句式开头；\n"
        "10) stats 只在真有 2-3 个关键数字时给，value 带单位，label ≤12 字，且不在 bullets 里重复。"
    )


def _render_chart_slide(prs, title: str, categories: List[str], values: List[float], kind: str = "col"):
    """用 python-pptx 原生图表插页（不依赖 matplotlib，PowerPoint 里是可选中的数据图）"""
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Emu, Pt

    layout = prs.slide_layouts[5] if len(prs.slide_layouts) > 5 else prs.slide_layouts[1]
    s = prs.slides.add_slide(layout)
    if s.shapes.title:
        s.shapes.title.text = title
    data = CategoryChartData()
    data.categories = categories[:10]
    data.add_series("数值", values[:10])
    box = (Emu(800000), Emu(1700000), Emu(prs.slide_width - 1600000), Emu(prs.slide_height - 2400000))
    chart = s.shapes.add_chart(
        XL_CHART_TYPE.LINE_MARKERS if kind == "line" else XL_CHART_TYPE.COLUMN_CLUSTERED,
        *box,
        data,
    ).chart
    try:
        chart.font.size = Pt(11)
        chart.has_legend = False
        chart.value_axis.has_major_gridlines = True
    except Exception:  # noqa: BLE001
        pass


def _render_pptx(
    out_path: str,
    outline: List[Dict[str, Any]],
    template_path: Optional[str],
    template_kind: str,
    charts: Optional[List[Dict[str, Any]]] = None,
    pages: Optional[List[Dict[str, Any]]] = None,
    ds_rows: Optional[Dict[str, Any]] = None,
) -> int:
    """把 outline 写进 pptx。模板是 pptx 时尽量沿用其页数与版式。"""
    from pptx import Presentation
    from pptx.util import Pt

    if template_path and template_kind == "pptx" and os.path.exists(template_path):
        if pages:
            prs = Presentation(template_path)
            slides = list(prs.slides)
            for i, pg in enumerate(pages):
                if i >= len(slides):
                    break
                _fill_one_slide(
                    slides[i],
                    pg,
                    _page_chart(pg.get("title") or "", ds_rows or {}),
                    int(prs.slide_width or 9144000),
                    int(prs.slide_height or 6858000),
                    chart_dir=os.path.dirname(out_path),
                )
            for ch in charts or []:
                try:
                    _render_chart_slide(prs, ch["title"], ch["categories"], ch["values"], ch.get("kind", "col"))
                except Exception:  # noqa: BLE001
                    pass
            prs.save(out_path)
            return len(list(prs.slides))
        prs = Presentation(template_path)
        slides = list(prs.slides)

        def _decor(text: str) -> bool:
            """装饰性/页码类文本：纯数字、单个小节号等，不要覆盖"""
            t = (text or "").strip()
            if not t:
                return True
            if t.isdigit():
                return True
            return False

        def _font_pt(shape) -> float:
            try:
                for p in shape.text_frame.paragraphs:
                    for r in p.runs:
                        if r.font.size:
                            return float(r.font.size.pt)
                    break
            except Exception:  # noqa: BLE001
                pass
            return 0.0

        def _fit_pt(lines, w_pt, h_pt, cap_pt, min_pt=10):
            """按文本框宽高估一个不溢出的字号（中文字宽≈字号）"""
            import math as _m

            fs = float(cap_pt)
            while fs > min_pt:
                cpl = max(6, int(w_pt / fs)) if w_pt else 12
                used = sum(max(1, _m.ceil(len(str(t)) / cpl)) for t in lines)
                if used * fs * 1.35 <= (h_pt or fs * 1.35 * len(lines)):
                    return fs
                fs -= 1
            return float(min_pt)

        def _set_tf(tf, lines, cap_pt=16, bold=False):
            """替换文本，尽量保留模板字号/颜色/字体，但按框大小自动缩小避免溢出"""
            lines = [str(x) for x in lines if str(x).strip()] or [""]
            shape = getattr(tf, "_parent", None)
            w_pt = (shape.width / 12700.0) if getattr(shape, "width", None) else 0
            h_pt = (shape.height / 12700.0) if getattr(shape, "height", None) else 0
            size = None
            color = None
            name = None
            was_bold = False
            for p in tf.paragraphs:
                for r in p.runs:
                    size = r.font.size
                    try:
                        color = r.font.color.rgb
                    except Exception:  # noqa: BLE001
                        color = None
                    name = r.font.name
                    was_bold = bool(r.font.bold)
                    break
                if size or color or name:
                    break
            base = min(cap_pt, size.pt if size else cap_pt)
            fit = _fit_pt(lines, w_pt, h_pt, base)
            tf.word_wrap = True
            tf.text = "\n".join(lines)
            for p in tf.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(max(9, int(fit)))
                    if was_bold or bold:
                        r.font.bold = True
                    if color is not None:
                        r.font.color.rgb = color
                    if name:
                        r.font.name = name

        for i, item in enumerate(outline):
            if i < len(slides):
                slide = slides[i]
                cand = [
                    s
                    for s in slide.shapes
                    if getattr(s, "has_text_frame", False) and not _decor(s.text_frame.text)
                ]
                cand.sort(key=lambda s: -_font_pt(s))
                if cand:
                    _set_tf(cand[0].text_frame, [item["title"]], 30, bold=True)
                # 正文只往「够大」的框里写，避免挤到标题/装饰小字上
                bodies = [s for s in cand[1:] if (s.height or 0) >= 500000]
                if bodies and item.get("bullets"):
                    bullets = list(item["bullets"])
                    slots = bodies[: max(1, min(len(bodies), len(bullets)))]
                    if len(slots) == 1:
                        _set_tf(slots[0].text_frame, bullets, 18)
                    else:
                        per = max(1, (len(bullets) + len(slots) - 1) // len(slots))
                        for si, shape in enumerate(slots):
                            chunk = bullets[si * per : (si + 1) * per]
                            if chunk:
                                _set_tf(shape.text_frame, chunk, 18)
            else:
                layout = prs.slide_layouts[1] if len(prs.slide_layouts) > 1 else prs.slide_layouts[0]
                s = prs.slides.add_slide(layout)
                if s.shapes.title:
                    s.shapes.title.text = item["title"]
                body = s.placeholders[1] if len(s.placeholders) > 1 else None
                if body is not None:
                    body.text_frame.text = item["bullets"][0] if item["bullets"] else ""
                    for extra in item["bullets"][1:]:
                        p = body.text_frame.add_paragraph()
                        p.text = extra
        for ch in charts or []:
            try:
                _render_chart_slide(prs, ch["title"], ch["categories"], ch["values"], ch.get("kind", "col"))
            except Exception:  # noqa: BLE001
                pass
        prs.save(out_path)
        return len(list(prs.slides))
    # 无模板 / docx / pdf：新建一份
    prs = Presentation()
    prs.slide_width = 12192000
    prs.slide_height = 6858000
    title_layout = prs.slide_layouts[0]
    body_layout = prs.slide_layouts[1]

    for i, item in enumerate(outline):
        if i == 0:
            s = prs.slides.add_slide(title_layout)
            s.shapes.title.text = item["title"]
            if len(s.placeholders) > 1:
                s.placeholders[1].text_frame.text = "\n".join(item["bullets"])
        else:
            s = prs.slides.add_slide(body_layout)
            s.shapes.title.text = item["title"]
            if len(s.placeholders) > 1:
                tf = s.placeholders[1].text_frame
                tf.text = item["bullets"][0] if item["bullets"] else ""
                for extra in item["bullets"][1:]:
                    p = tf.add_paragraph()
                    p.text = extra
    for ch in charts or []:
        try:
            _render_chart_slide(prs, ch["title"], ch["categories"], ch["values"], ch.get("kind", "col"))
        except Exception:  # noqa: BLE001
            pass
    prs.save(out_path)
    return len(list(prs.slides))


async def _run_ppt_task(tid: str, body: Dict[str, Any], user_id: int, username: str) -> None:
    from app.api.v1.dataset import DATASETS
    from app.models.biz import BizPptTemplate

    db = SessionLocal()
    try:
        user = db.query(User).get(user_id)
        tpl_id = body.get("templateId")
        codes = body.get("datasetCodes") or ["daily_by_project", "daily_by_month", "ledger"]
        if isinstance(codes, str):
            codes = [codes]
        label = (body.get("title") or "").strip() or "工作汇报"

        _step(
            tid,
            "准备生成",
            "ok",
            f"标题：{label} · 数据集：{len(codes)} 个" + (f" · 年份：{body.get('year')}" if body.get("year") else ""),
        )

        # 模板
        template_path = None
        template_kind = "none"
        template_info: Dict[str, Any] = {}
        if tpl_id:
            tpl = db.query(BizPptTemplate).get(int(tpl_id))
            if tpl and tpl.file_url:
                template_kind = _file_kind_of(tpl.file_url)
                rel = tpl.file_url.replace("/uploads/", "")
                template_path = os.path.join(os.environ.get("UPLOAD_DIR", "/app/uploads"), rel)
                if not os.path.exists(template_path):
                    template_path = None
                try:
                    template_info = json.loads(tpl.slides_json or "{}")
                except Exception:  # noqa: BLE001
                    template_info = {}
                _step(
                    tid,
                    "读取模板",
                    "ok",
                    f"{(tpl.name or '')[:20]} · {template_kind} · {template_info.get('slideCount', 0)} 页",
                )
            else:
                _step(tid, "读取模板", "warn", "模板不存在，将新建版式")
        else:
            _step(tid, "读取模板", "ok", "未选模板，使用内置版式")

        # 数据集
        start = body.get("start")
        end = body.get("end")
        year = body.get("year")
        if year and not (start or end):
            try:
                start = "%d-01-01" % int(year)
                end = "%d-12-31" % int(year)
            except Exception:  # noqa: BLE001
                year = None
        ds_rows: Dict[str, Any] = {}
        ds_brief: Dict[str, Any] = {"period": f"{start or '不限'} ~ {end or '不限'}", "datasets": {}}
        close = {"records": 0, "hours": 0.0, "projects": 0}
        for code in codes:
            cfg = DATASETS.get(code)
            if not cfg:
                _step(tid, f"数据集 {code}", "warn", "不存在，已跳过")
                continue
            try:
                data = cfg["fn"](db, user, {"start": start, "end": end})
                rows = data.get("rows") or []
                ds_rows[code] = data
                ds_brief["datasets"][code] = {
                    "name": cfg["name"],
                    "digest": data.get("digest") or {},
                    "rows": rows[:12],
                }
                if code == "daily_work":
                    close["records"] = len(rows)
                    close["hours"] = round(sum(r.get("工时", 0) or 0 for r in rows), 1)
                    close["projects"] = len({r.get("项目") for r in rows if r.get("项目")})
                elif code == "daily_by_project" and not close["records"]:
                    rows2 = rows or []
                    close["records"] = sum(int(r.get("记录数", 0) or 0) for r in rows2)
                    close["hours"] = round(sum(r.get("工时", 0) or 0 for r in rows2), 1)
                    close["projects"] = len(rows2)
                _step(tid, f"读取数据集：{cfg['name']}", "ok", f"{len(rows)} 行")
            except Exception as e:  # noqa: BLE001
                try:
                    db.rollback()  # 单个数据集失败会让事务进入 aborted 状态，必须回滚，否则后面全挂
                except Exception:  # noqa: BLE001
                    pass
                _step(tid, f"读取数据集：{cfg['name']}", "warn", str(e)[:80])
        ds_brief["close"] = close

        # 从数据集里凑图表（项目工时 Top、按月趋势），用原生 PPT 图表插入
        charts: List[Dict[str, Any]] = []
        try:
            bp = (ds_rows.get("daily_by_project") or {}).get("rows") or []
            bp_sorted = sorted(
                [r for r in bp if (r.get("工时") or 0) > 0],
                key=lambda r: float(r.get("工时") or 0),
                reverse=True,
            )[:8]
            if bp_sorted:
                charts.append(
                    {
                        "title": "项目工时分布（小时）",
                        "kind": "col",
                        "categories": [str(r.get("项目") or "未填写")[:14] for r in bp_sorted],
                        "values": [round(float(r.get("工时") or 0), 1) for r in bp_sorted],
                    }
                )
            bm = (ds_rows.get("daily_by_month") or {}).get("rows") or []
            bm_sorted = sorted(bm, key=lambda r: str(r.get("月份") or ""))
            if len(bm_sorted) >= 2:
                charts.append(
                    {
                        "title": "按月工时趋势（小时）",
                        "kind": "line",
                        "categories": [str(r.get("月份") or "") for r in bm_sorted],
                        "values": [round(float(r.get("工时") or 0), 1) for r in bm_sorted],
                    }
                )
            if charts:
                _step(tid, "生成图表", "ok", f"{len(charts)} 张（原生 PPT 图表，可在 PowerPoint 里编辑数据）")
        except Exception as e:  # noqa: BLE001
            _step(tid, "生成图表", "warn", str(e)[:80])

        # ---- 逐页分析模板 ----
        pages_meta: List[Dict[str, Any]] = []
        if template_path and template_kind == "pptx":
            try:
                pages_meta = _analyze_pages(template_path)
                total_txt = sum(p["text_count"] for p in pages_meta)
                total_pic = sum(p["pic"] for p in pages_meta)
                total_tb = sum(p["table"] for p in pages_meta)
                _step(
                    tid,
                    "逐页分析模板",
                    "ok",
                    f"{len(pages_meta)} 页 · 文字框 {total_txt} 个 · 图片 {total_pic} 张 · 表格 {total_tb} 个\n\n"
                    + "\n".join(
                        f"第 {p['index']} 页：文字 {p['text_count']} / 图 {p['pic']} / 表 {p['table']} · "
                        + (p["texts"][0]["text"][:24] if p["texts"] else "（空白页）")
                        for p in pages_meta[:24]
                    ),
                )
            except Exception as e:  # noqa: BLE001
                pages_meta = []
                _step(tid, "逐页分析模板", "warn", str(e)[:160])

        prompt = _ppt_outline_prompt(template_info, ds_brief, body)
        _step(tid, "整理数据", "ok", _brief_json(ds_brief, 2400))
        _step(tid, "组装提示词", "ok", f"生成 PPT 大纲 · {len(prompt)} 字\n\n{prompt}")

        model = (body.get("model") or "").strip()
        page_contents: List[Dict[str, Any]] = []
        if pages_meta:
            _step(tid, "准备逐页生成", "ok", f"{len(pages_meta)} 页 · 每页单独调模型，内容按本页结构写")
            deck_plan: List[Dict[str, Any]] = []
            if "述职" in str(label):
                deck_plan = [dict(x) for x in DECK_PLAN_21]
            _step(
                tid,
                "套用述职页面计划",
                "ok",
                f"{len(deck_plan) or len(pages_meta)} 页计划 · 五章结构"
                if deck_plan
                else f"未命中述职计划，按模板 {len(pages_meta)} 页逐页生成",
            )
            for pm in pages_meta:
                plan_entry = deck_plan[pm["index"] - 1] if pm["index"] - 1 < len(deck_plan) else None
                ptxt = _page_prompt(pm, ds_brief, label, len(pages_meta), plan_entry)
                _step(
                    tid,
                    f"第 {pm['index']} 页 · 组装提示词",
                    "ok",
                    f"文字框 {pm['text_count']} / 图 {pm['pic']} · 提示词 {len(ptxt)} 字",
                )
                t0 = datetime.now()
                raw = await _ai_write(ptxt, {"page": pm["index"]}, db, provider_id=body.get("providerId"), model_override=model or None)
                cost = (datetime.now() - t0).total_seconds()
                content: Dict[str, Any] = {}
                if raw:
                    try:
                        content = json.loads(raw[raw.find("{") : raw.rfind("}") + 1]) if "{" in raw else {}
                    except Exception:  # noqa: BLE001
                        content = {}
                if not isinstance(content, dict) or not content.get("title"):
                    page_contents_fallback = _fallback_outline(ds_brief, label)
                    idx = min(pm["index"] - 1, max(0, len(page_contents_fallback) - 1))
                    content = page_contents_fallback[idx] if page_contents_fallback else {"title": f"第 {pm['index']} 页", "bullets": []}
                    _step(tid, f"第 {pm['index']} 页 · 模型输出不可用", "warn", (raw or "")[:80] or "空返回")
                else:
                    _step(
                        tid,
                        f"第 {pm['index']} 页 · 模型返回",
                        "ok",
                        f"{content.get('title', '')[:24]} · {len(content.get('bullets') or [])} 条要点 · 耗时 {cost:.1f}s",
                    )
                if not content.get("visual") and plan_entry and plan_entry.get("visual"):
                    content["visual"] = {"kind": plan_entry.get("visual")}
                content["title"] = str(content.get("title") or "")[:30]
                content["bullets"] = [str(b)[:60] for b in (content.get("bullets") or [])][:6]
                page_contents.append(content)
            outline = page_contents
            text = "\n".join(f"{i + 1}. {c.get('title', '')}" for i, c in enumerate(page_contents))
        else:
            _step(
                tid,
                "调用大模型",
                "run",
                f"模型：{model or '默认'} · 提示词 {len(prompt)} 字 · 数据 {len(_brief_json(ds_brief, 2400))} 字",
            )
            text = await _ai_write(
                prompt,
                {"outline": True},
                db,
                provider_id=body.get("providerId"),
                model_override=model or None,
            )
            outline = _parse_outline(text or "", int(template_info.get("slideCount") or 8))
        if outline:
            _step(
                tid,
                "模型返回大纲",
                "ok",
                f"{len(outline)} 页\n\n" + "\n".join(f"{i + 1}. {s.get('title', '')}" for i, s in enumerate(outline[:12])),
            )
        elif page_contents:
            pass
        elif text:
            _step(
                tid,
                "模型输出无法解析，改用数据模板",
                "warn",
                (text or "").replace("\n", " ")[:120],
            )
            outline = _fallback_outline(ds_brief, label)
        else:
            err = ""
            try:
                from app.api.v1 import report as _rp

                err = getattr(_rp, "LAST_AI_ERROR", "") or ""
            except Exception:  # noqa: BLE001
                err = ""
            _step(tid, "模型不可用，改用数据模板", "warn", err[:160])
            outline = _fallback_outline(ds_brief, label)

        target_pages = int(template_info.get("slideCount") or 0)
        if target_pages and len(outline) > target_pages:
            outline = outline[:target_pages]

        os.makedirs(PPT_OUT_DIR, exist_ok=True)
        out_name = f"{label[:20]}-{datetime.now().strftime('%Y%m%d%H%M%S')}.pptx"
        out_path = os.path.join(PPT_OUT_DIR, f"{tid}.pptx")
        _step(tid, "填充模板", "run", f"{len(outline)} 页")
        pages = _render_pptx(
            out_path,
            outline,
            template_path,
            template_kind,
            charts,
            pages=page_contents if template_kind == "pptx" and template_path else None,
            ds_rows=ds_rows,
        )
        if page_contents:
            _step(tid, "写完模板", "ok", f"{len(page_contents)} 页已替换为本次内容，旧文字已清空")
        size_mb = round(os.path.getsize(out_path) / 1024 / 1024, 2)
        _step(tid, "保存文件", "ok", f"{out_name} · {size_mb}MB")

        md = "\n".join(
            f"## {s['title']}\n" + "\n".join(f"- {b}" for b in s["bullets"]) for s in outline
        )
        # 落一份到「我的 PPT」，用户能在 PPT 页直接看到/预览/下载
        doc_id = None
        try:
            from app.models.biz import BizPptDoc

            slides = markdown_to_slides(md, label)
            row = BizPptDoc(
                name=label[:80],
                slides=json.dumps(slides, ensure_ascii=False),
                slide_count=pages or len(slides),
                cover_color="#1E293B",
                template_id=int(tpl_id) if tpl_id else None,
                source="ai",
                file_url=f"/uploads/ppt-out/{tid}.pptx",
                task_id=tid,
                username=username or "",
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            doc_id = row.id
            _step(tid, "保存到我的 PPT", "ok", f"#{doc_id} {label[:24]} · {pages} 页")
            # 预热预览图，避免用户第一次点「预览」时现转（要 20 多秒，前端会超时）
            try:
                from app.api.v1.ppt import _slides_of as _warm_slides

                _step(tid, "生成预览图", "run", "正在把 pptx 转成页面图片…")
                n = _warm_slides(f"doc-{doc_id}", out_path)
                _step(tid, "生成预览图", "ok", f"{len(n)} 页")
            except Exception as e:  # noqa: BLE001
                _step(tid, "生成预览图", "warn", str(e)[:160])
        except Exception as e:  # noqa: BLE001
            db.rollback()
            _step(tid, "保存到我的 PPT", "warn", str(e)[:160])

        _finish(
            tid,
            status="done",
            content=md,
            aiUsed=bool(text),
            format="pptx",
            period=ds_brief["period"],
            brief=ds_brief,
            filePath=out_path,
            fileName=out_name,
            pageCount=pages,
            title=label[:240],
            kind="ppt",
            docId=doc_id,
        )
        _step(tid, "完成", "ok", f"共 {pages} 页")
    except Exception as e:  # noqa: BLE001
        _step(tid, "生成失败", "error", f"{e.__class__.__name__}: {str(e)[:180]}")
        _finish(tid, status="error", error=f"{e.__class__.__name__}: {str(e)[:300]}")
    finally:
        db.close()


def _file_kind_of(url: str) -> str:
    low = (url or "").lower()
    for ext in ("pptx", "docx", "pdf"):
        if low.endswith("." + ext):
            return ext
    return "pptx"


def markdown_to_slides(md: str, title: str) -> List[Dict[str, Any]]:
    """把 markdown 报告转成 PPTist 幻灯片 JSON（我的 PPT 编辑器能直接打开）"""
    import html as _html
    import re as _re

    lines = (md or "").splitlines()
    sections: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    for raw in lines:
        line = raw.rstrip()
        if not line.strip():
            continue
        m = _re.match(r"^\s{0,3}(#{1,4})\s+(.*)$", line)
        if m:
            if cur:
                sections.append(cur)
            cur = {"title": m.group(2).strip(), "lines": []}
            continue
        if cur is None:
            cur = {"title": title or "报告", "lines": []}
        clean = _re.sub(r"^\s*[-*+]\s+", "", line)
        clean = _re.sub(r"\*\*(.+?)\*\*", r"\1", clean)
        cur["lines"].append(clean.strip())
    if cur:
        sections.append(cur)
    if not sections:
        sections = [{"title": title or "报告", "lines": ["（无内容）"]}]

    slides: List[Dict[str, Any]] = []
    cover_title = _html.escape(str(sections[0]["title"] or title))
    # 首页封面
    slides.append(
        {
            "background": {"color": "#1E293B"},
            "elements": [
                {
                    "type": "text",
                    "left": 60,
                    "top": 200,
                    "width": 880,
                    "height": 120,
                    "content": f"<p style='font-size:40px;font-weight:700;color:#fff'>{cover_title}</p>",
                },
                {
                    "type": "text",
                    "left": 60,
                    "top": 330,
                    "width": 880,
                    "height": 60,
                    "content": "<p style='font-size:18px;color:#94A3B8'>AI 自动生成 · 可继续编辑</p>",
                },
            ],
        }
    )
    for sec in sections:
        safe_title = _html.escape(str(sec["title"]))
        body = "".join(
            f"<p style='font-size:18px;line-height:1.9;margin:0 0 6px'>· {_html.escape(str(x))}</p>"
            for x in sec["lines"][:9]
        )
        slides.append(
            {
                "background": {"color": "#FFFFFF"},
                "elements": [
                    {
                        "type": "text",
                        "left": 50,
                        "top": 40,
                        "width": 900,
                        "height": 70,
                        "content": f"<p style='font-size:28px;font-weight:700;color:#0F172A'>{safe_title}</p>",
                    },
                    {
                        "type": "text",
                        "left": 50,
                        "top": 120,
                        "width": 900,
                        "height": 400,
                        "content": body or "<p style='font-size:16px;color:#64748B'>（本节无要点）</p>",
                    },
                ],
            }
        )
    return slides


@router.post("/report/save-doc", summary="把 AI 报告保存为我的 PPT")
async def save_report_doc(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.biz import BizPptDoc

    md = (body.get("markdown") or "").strip()
    if not md:
        return fail_response(message="报告内容为空", code=4000)
    title = (body.get("title") or "AI 报告").strip()[:80]
    slides = markdown_to_slides(md, title)
    row = BizPptDoc(
        name=title,
        slides=json.dumps(slides, ensure_ascii=False),
        slide_count=len(slides),
        cover_color="#1E293B",
        source="ai",
        username=getattr(current_user, "username", None),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return success_response(
        data={"id": row.id, "name": row.name, "slideCount": row.slide_count},
        message="已保存到「我的 PPT」",
    )



# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
@router.get("/report/prompts", summary="默认提示词")
async def get_prompts(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """提示词：库里改过就用库里的，没改过用内置默认值，并标明是否自定义。"""
    from app.models.biz import BizPrompt

    rows = {r.key: r for r in db.query(BizPrompt).all()}
    out = {}
    for key, default in DEFAULT_PROMPTS.items():
        row = rows.get(key)
        custom = bool(row and (row.content or "").strip())
        out[key] = {
            "content": (row.content if custom else default),
            "custom": custom,
            "updateTime": str(row.update_time) if (custom and row.update_time) else "",
        }
    return success_response(data=out)


@router.post(
    "/report/task/start",
    summary="启动 AI 报告任务（带过程日志）",
    # 报告/企微/PPT 三种生成都走这个入口：任一权限即可，避免「能进 AI 页但生成 403」
    dependencies=[Depends(require_any("report.ai.view", "work.stats.view"))],
)
async def task_start(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mode = (body.get("mode") or "report").lower()
    fmt = (body.get("format") or "md").lower()
    tid = _new_task(mode, fmt, current_user.id, current_user.username or "")
    if mode == 'wecom':
        runner = _run_wecom_task
    elif mode == 'ppt':
        runner = _run_ppt_task
    else:
        runner = _run_report_task
    asyncio.create_task(runner(tid, body, current_user.id, current_user.username or ""))
    return success_response(data={"id": tid})


@router.get("/report/task/{tid}", summary="查询任务进度")
async def task_get(
    tid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    is_admin = is_superuser(current_user, db)
    t = AI_TASKS.get(tid)
    if not t:
        # 内存已清理（重启 / 超过 TTL）→ 回退历史表
        from app.core.database import SessionLocal as _SL

        db2 = _SL()
        try:
            row = db2.query(BizAiTask).filter(BizAiTask.task_id == tid).first()
            if row is not None:
                if row.user_id and not is_admin and row.user_id != current_user.id:
                    return fail_response(message="无权查看该任务", code=4003)
                try:
                    steps = json.loads(row.steps or "[]")
                except Exception:  # noqa: BLE001
                    steps = []
                try:
                    brief = json.loads(row.brief or "{}")
                except Exception:  # noqa: BLE001
                    brief = {}
                return success_response(
                    data={
                        "id": row.task_id,
                        "status": row.status or "done",
                        "steps": steps,
                        "content": row.content or "",
                        "format": row.format or "md",
                        "period": row.period or "",
                        "aiUsed": bool(row.ai_used),
                        "thinking": row.thinking or "",
                        "aiProvider": row.ai_provider or "",
                        "aiModel": row.ai_model or "",
                        "error": row.error or "",
                        "brief": brief,
                        "fromHistory": True,
                        "promptSource": row.prompt_source or "",
                        "promptKey": row.prompt_key or "",
                        "createdAt": row.create_time.strftime("%Y-%m-%d %H:%M") if row.create_time else "",
                        "output": {
                            "fileName": row.output_file_name or "",
                            "pageCount": row.page_count or 0,
                            "downloadUrl": ("/api/v1/report/file/" + tid) if row.output_file_path else "",
                            "docId": None,
                        },
                    }
                )
        finally:
            db2.close()
        return success_response(data={"status": "missing", "steps": []}, message="任务不存在或已过期")
    # 任务按用户隔离：启用角色的管理员可查看全部
    owner_id = t.get("user_id")
    if owner_id and not is_admin and owner_id != current_user.id:
        return fail_response(message="无权查看该任务", code=4003)
    return success_response(
        data={
            "id": t["id"],
            "status": t["status"],
            "steps": t["steps"],
            "content": t["content"],
            "format": t["format"],
            "period": t["period"],
            "aiUsed": t["aiUsed"],
            "thinking": t.get("thinking") or "",
            "aiProvider": t.get("aiProvider") or "",
            "aiModel": t.get("aiModel") or "",
            "error": t["error"],
            "brief": t["brief"],
            "digest": t.get("digest") or {},
            "promptKey": t.get("promptKey") or "",
            "promptSource": t.get("promptSource") or "",
            "promptChars": t.get("promptChars") or 0,
            "kind": t.get("kind") or "",
            "title": t.get("title") or "",
            "output": {
                "fileName": t.get("fileName") or "",
                "pageCount": t.get("pageCount") or 0,
                "downloadUrl": t.get("downloadUrl") or (("/api/v1/ppt/gen/" + tid + "/file") if t.get("filePath") else ""),
                "docId": t.get("docId"),
            },
        }
    )


@router.get("/report/file/{tid}", summary="下载 AI 报告文件（Word / PDF / PPT）")
async def report_file(
    tid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """报告页下载：按任务归属校验，返回真实文件（docx/pdf），文件名友好。"""
    if not re.match(r"^[A-Za-z0-9_-]{6,64}$", tid or ""):
        return fail_response(message="非法的任务 ID", code=4004)
    is_admin = is_superuser(current_user, db)
    path = ""
    file_name = ""
    t = AI_TASKS.get(tid)
    if t:
        if t.get("user_id") and not is_admin and t.get("user_id") != current_user.id:
            return fail_response(message="无权下载该报告", code=4003)
        path = t.get("filePath") or ""
        file_name = t.get("fileName") or ""
    if not path or not os.path.isfile(path):
        row = db.query(BizAiTask).filter(BizAiTask.task_id == tid).first()
        if row is not None:
            if row.user_id and not is_admin and row.user_id != current_user.id:
                return fail_response(message="无权下载该报告", code=4003)
            path = row.output_file_path or ""
            file_name = file_name or row.output_file_name or ""
    if not path or not os.path.isfile(path):
        from app.models.biz import BizPptDoc as _BizDoc

        doc = db.query(_BizDoc).filter(_BizDoc.task_id == tid).first()
        if doc is not None:
            owner = (doc.username or username_of(current_user)).strip()
            if not is_admin and owner and owner != username_of(current_user):
                return fail_response(message="无权下载该报告", code=4003)
            rel = (doc.file_url or "").strip()
            if rel.startswith("/uploads/"):
                path = os.path.join(
                    os.environ.get("UPLOAD_DIR", "/app/uploads"), rel[len("/uploads/") :]
                )
            file_name = file_name or f"{doc.name or 'AI 报告'}.{str(doc.doc_type or 'docx').lower()}"
    if not path or not os.path.isfile(path):
        return fail_response(message="文件不存在或已过期", code=4004)
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    media = {
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "pdf": "application/pdf",
        "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "md": "text/markdown; charset=utf-8",
    }.get(ext, "application/octet-stream")
    if not file_name:
        file_name = os.path.basename(path)
    return FileResponse(path, media_type=media, filename=file_name)


def username_of(user: User) -> str:
    return (user.username or "").strip()


@router.get(
    "/report/tasks/history",
    summary="AI 生成历史（分页，统一读取持久化报告工作流）",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def tasks_history(
    mode: str = "",
    status: str = "",
    q: str = "",
    date_from: str = "",
    date_to: str = "",
    page: int = 1,
    page_size: int = 20,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """统一历史：旧 BizAiTask + 新持久化报告/PPT 工作流 + 旧 Octop 临时任务。

    新工作流的所有阶段都保存在 ai_report_workflow / ai_report_stage，不再只依赖
    JSON 临时文件。列表和详情必须读到同一份数据，因此这里把工作流行直接并入一个
    排序后的内存集合，再做筛选和分页。旧 JSON 任务仅作为真正没有工作流的旧记录
    保留（写有 旧记录 · 无完整过程），同 id 的工作流行优先。
    """
    from datetime import datetime as _dt
    from app.models.ai import AiReportWorkflow

    page = max(1, page)
    page_size = max(1, min(100, page_size))
    is_admin = is_superuser(current_user, db)
    qn = (q or "").strip()
    dt_from = dt_to = None
    try:
        dt_from = _dt.strptime(date_from, "%Y-%m-%d") if date_from else None
    except ValueError:
        dt_from = None
    try:
        dt_to = _dt.strptime(date_to, "%Y-%m-%d") if date_to else None
    except ValueError:
        dt_to = None

    def _date_ok(value) -> bool:
        if value is None:
            return True
        d = value.date() if isinstance(value, _dt) else value
        if dt_from is not None and d < dt_from.date():
            return False
        if dt_to is not None and d > dt_to.date():
            return False
        return True

    merged: List[Dict[str, Any]] = []

    # 1) 旧 biz_ai_task（本地回顾报告、企微周报等），保留原字段约定。
    query = db.query(BizAiTask)
    if not is_admin:
        query = query.filter(BizAiTask.user_id == current_user.id)
    if mode:
        query = query.filter(BizAiTask.mode == mode)
    if status:
        query = query.filter(BizAiTask.status == status)
    if qn:
        like = f"%{qn}%"
        query = query.filter(
            (BizAiTask.title.like(like)) | (BizAiTask.period.like(like)) | (BizAiTask.content.like(like))
        )
    if dt_from is not None:
        query = query.filter(BizAiTask.create_time >= dt_from)
    if dt_to is not None:
        query = query.filter(BizAiTask.create_time < dt_to + timedelta(days=1))
    for r in query.order_by(BizAiTask.create_time.desc(), BizAiTask.id.desc()).all():
        merged.append({
            "_sort": r.create_time.timestamp() if r.create_time else 0.0,
            "taskId": r.task_id,
            "mode": r.mode or "report",
            "kind": r.kind or "",
            "format": r.format or "md",
            "status": r.status or "done",
            "title": r.title or (r.period or "") or "（无标题）",
            "period": r.period or "",
            "aiUsed": bool(r.ai_used),
            "aiModel": r.ai_model or "",
            "promptSource": r.prompt_source or "",
            "chars": len(r.content or ""),
            "username": r.username or "",
            "createdAt": r.create_time.strftime("%Y-%m-%d %H:%M") if r.create_time else "",
            "durationMs": r.duration_ms or 0,
            "pageCount": r.page_count or 0,
            "hasFile": bool(r.output_file_path),
        })

    # 2) 新报告/PPT 持久化工作流（all pages, owner/status filters apply）。
    wq = db.query(AiReportWorkflow)
    if not is_admin:
        wq = wq.filter(AiReportWorkflow.user_id == current_user.id)
    wf_rows = wq.order_by(AiReportWorkflow.create_time.desc(), AiReportWorkflow.id.desc()).all()
    workflow_ids = {str(w.task_id) for w in wf_rows}
    for w in wf_rows:
        wmode = "ppt" if (str(w.format or "").lower() == "pptx" or str(w.report_kind or "").lower() == "ppt") else "report"
        if mode and mode != wmode:
            continue
        if w.status == "done":
            wst = "done"
        elif w.status == "running":
            wst = "running"
        elif w.status in ("failed", "interrupted", "cancelled", "error"):
            wst = "error"
        else:
            wst = w.status or "running"
        if status and status != wst:
            continue
        snap = w.snapshot if isinstance(w.snapshot, dict) else {}
        entry = snap.get("entry") if isinstance(snap.get("entry"), dict) else {}
        state = w.state if isinstance(w.state, dict) else {}
        rt = snap.get("runtime") if isinstance(snap.get("runtime"), dict) else {}
        title = w.title or "（无标题）"
        period = str(entry.get("period") or snap.get("period") or "")
        stext = (title + " " + period + " " + (w.markdown or "") + " " + (w.error or "")).lower()
        if qn and qn.lower() not in stext:
            continue
        if not _date_ok(w.create_time):
            continue
        dms = 0
        if w.started_at and w.finished_at:
            dms = max(0, int((w.finished_at - w.started_at).total_seconds() * 1000))
        elif w.create_time and w.finished_at:
            dms = max(0, int((w.finished_at - w.create_time).total_seconds() * 1000))
        merged.append({
            "_sort": w.create_time.timestamp() if w.create_time else (w.started_at.timestamp() if w.started_at else 0.0),
            "taskId": w.task_id,
            "mode": wmode,
            "kind": "octop",
            "format": w.format or "md",
            "status": wst,
            "title": title,
            "period": period,
            "aiUsed": True,
            "aiModel": str(rt.get("model") or rt.get("resolvedModel") or state.get("model") or state.get("aiModel") or ""),
            "promptSource": "提示词库",
            "chars": len(w.markdown or ""),
            "username": str(entry.get("username") or ""),
            "createdAt": w.create_time.strftime("%Y-%m-%d %H:%M") if w.create_time else "",
            "durationMs": dms,
            "pageCount": int(state.get("pageCount") or 0),
            "hasFile": bool(w.artifact_id or w.doc_id or w.markdown),
            "octopTaskId": w.task_id,
            "runId": w.run_id,
            "conversationId": w.conversation_id,
            "hasWorkflow": True,
            "workflowStatus": w.status,
            "retryable": bool(w.status in ("failed", "interrupted")),
            "stageKey": w.stage_key or "",
            "stageTitle": w.stage_title or "",
            "reportKind": w.report_kind or "",
            "error": w.error or "",
        })

    # 3) 旧 Octop 临时 JSON 任务：只有真正没有工作流的旧记录才显示。
    if (not mode or mode == "ppt"):
        try:
            import glob as _glob
            for fp in _glob.glob("/app/uploads/ppt-tasks/*.json"):
                try:
                    with open(fp, encoding="utf-8") as fh:
                        tt = json.load(fh)
                except Exception:  # noqa: BLE001
                    continue
                if "agent" not in tt and (tt.get("mode") or "") != "octop":
                    continue
                ttid = str(tt.get("id") or os.path.basename(fp).rsplit(".", 1)[0])
                if not is_admin and str(tt.get("username") or "").strip() != str(current_user.username or ""):
                    continue
                if ttid in workflow_ids or ttid in {str(x.get("taskId") or "") for x in merged if x.get("hasWorkflow")}:
                    continue
                raw_status = tt.get("status") or "running"
                _st = float(tt.get("start") or 0)
                if raw_status == "running" and _st and (time.time() - _st) > 1800:
                    raw_status = "stale"
                stt = "error" if raw_status in ("failed", "error", "stale") else raw_status
                if status and stt != status:
                    continue
                title = tt.get("title") or "述职 PPT（octop 专家）"
                if qn and qn.lower() not in title.lower():
                    continue
                st = float(tt.get("start") or 0)
                if st and not _date_ok(_dt.fromtimestamp(st)):
                    continue
                merged.append({
                    "_sort": st,
                    "taskId": ttid,
                    "mode": "ppt",
                    "kind": "octop",
                    "format": "pptx",
                    "status": stt,
                    "title": title,
                    "period": "",
                    "aiUsed": True,
                    "aiModel": "octop 专家",
                    "promptSource": "提示词库 · ppt_octop",
                    "chars": 0,
                    "username": tt.get("username") or "",
                    "createdAt": time.strftime("%Y-%m-%d %H:%M", time.localtime(st)) if st else "",
                    "durationMs": int((float(tt.get("end") or 0) - st) * 1000) if (st and tt.get("end")) else 0,
                    "pageCount": int(tt.get("pageCount") or tt.get("pages") or 0),
                    "hasFile": bool(tt.get("docId")),
                    "octopTaskId": tt.get("id") or "",
                    "steps": tt.get("steps") or [],
                    "hasWorkflow": False,
                    "workflowStatus": raw_status,
                    "reportKind": "ppt",
                })
        except Exception as exc:  # noqa: BLE001
            logger.warning("合并 octop 遗留任务失败：%s", exc)

    merged.sort(key=lambda x: x.get("_sort") or 0.0, reverse=True)
    total = len(merged)
    start = (page - 1) * page_size
    items = merged[start:start + page_size]
    for it in items:
        it.pop("_sort", None)

    return success_response(data={"total": total, "page": page, "pageSize": page_size, "items": items})
