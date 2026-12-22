"""
汇报中心接口

  GET  /report/dashboard      数据看板（ECharts 所需 series）
  GET  /report/mindmap        思维导图数据（项目/学习/计划/工作）
  POST /report/generate       AI 生成述职 / 总结（Markdown）
  GET  /report/export/{entity} CSV 导出
"""

import csv
import io
import json
import re
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import is_superuser, require_perm
from app.models.ai import AiConfig, AiProvider
from app.models.biz import BizDaily, BizIssue, BizMaintain, BizPlan, BizProject, BizStudy
from app.models.user import User
from app.services import ai_provider_catalog
from app.utils.record_scope import is_rest_only
from app.utils.response import fail_response, success_response

router = APIRouter()


# ---------------------------------------------------------------------------
# 数据看板
# ---------------------------------------------------------------------------
def _month_range(n: int = 12) -> List[str]:
    today = date.today().replace(day=1)
    months = []
    for i in range(n - 1, -1, -1):
        y, m = today.year, today.month - i
        while m <= 0:
            m += 12
            y -= 1
        months.append(f"{y}-{m:02d}")
    return months


@router.get(
    "/dashboard",
    summary="数据看板",
    dependencies=[Depends(require_perm("work.stats.view"))],
)
def dashboard(
    year: Optional[int] = Query(None, description="年度计划的年份，默认当前年"),
    months: int = Query(12, ge=1, le=36, description="月度趋势回溯月数，默认 12"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    is_admin = is_superuser(current_user, db)
    months_range = _month_range(months)

    daily_q = db.query(BizDaily)
    if not is_admin:
        daily_q = daily_q.filter(BizDaily.user_id == current_user.id)
    dailies = daily_q.all()

    month_bucket: Dict[str, Dict[str, float]] = {m: {"plan": 0.0, "actual": 0.0} for m in months_range}
    for d in dailies:
        if not d.work_date:
            continue
        key = d.work_date.strftime("%Y-%m")
        if key in month_bucket:
            month_bucket[key]["plan"] += d.plan_hours or 0
            month_bucket[key]["actual"] += d.actual_hours or 0

    proj_bucket: Dict[str, float] = {}
    for d in dailies:
        k = d.project or "未填写"
        proj_bucket[k] = round(proj_bucket.get(k, 0) + (d.actual_hours or 0), 2)
    proj_sorted = sorted(proj_bucket.items(), key=lambda x: -x[1])[:10]

    type_bucket: Dict[str, float] = {}
    for d in dailies:
        k = d.work_type or "未填写"
        type_bucket[k] = round(type_bucket.get(k, 0) + (d.actual_hours or 0), 2)

    diff_bucket: Dict[str, int] = {}
    for d in dailies:
        k = d.difficulty or "未填写"
        diff_bucket[k] = diff_bucket.get(k, 0) + 1

    weekday = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    weekday_bucket = {w: 0.0 for w in weekday}
    for d in dailies:
        if d.work_date:
            weekday_bucket[weekday[d.work_date.weekday()]] += d.actual_hours or 0

    year = date.today().year
    plans = db.query(BizPlan).filter(BizPlan.year == year).all()
    plan_month_bucket = {m: {"total": 0, "done": 0} for m in range(1, 13)}
    for p in plans:
        m = p.month or 0
        if 1 <= m <= 12:
            plan_month_bucket[m]["total"] += 1
            plan_month_bucket[m]["done"] += 1 if p.result == "完成" else 0

    issues = db.query(BizIssue).all()
    issue_bucket: Dict[str, int] = {}
    for i in issues:
        k = i.status or "待处理"
        issue_bucket[k] = issue_bucket.get(k, 0) + 1

    studies_q = db.query(BizStudy)
    if not is_admin:
        studies_q = studies_q.filter(BizStudy.user_id == current_user.id)
    studies = studies_q.all()
    study_bucket: Dict[str, float] = {}
    for s in studies:
        k = s.category or "未分类"
        study_bucket[k] = round(study_bucket.get(k, 0) + (s.hours or 0), 2)

    projects = db.query(BizProject).order_by(BizProject.id).all()

    total_plan = round(sum(d.plan_hours or 0 for d in dailies), 2)
    total_actual = round(sum(d.actual_hours or 0 for d in dailies), 2)
    # 达成率只在填了预计工时的记录上算，避免大量未填导致失真
    planned = [d for d in dailies if (d.plan_hours or 0) > 0]
    planned_plan = round(sum(d.plan_hours for d in planned), 2)
    planned_actual = round(sum(d.actual_hours or 0 for d in planned), 2)

    return success_response(
        data={
            "kpi": {
                # 「记录数」统一口径：排除纯休息行（rest_hours > 0 且 content 为空）
                "records": len([d for d in dailies if not is_rest_only(d)]),
                    "actualHours": total_actual,
                "projects": len(projects),
                "projectsActive": len([p for p in projects if p.status == "进行中"]),
                "issuesOpen": len([i for i in issues if i.status in ("待处理", "处理中")]),
                "plansDone": len([p for p in plans if p.result == "完成"]),
                "plansTotal": len(plans),
                "studyHours": round(sum(s.hours or 0 for s in studies), 2),
            },
            "byMonth": {
                "months": months_range,
                "actual": [round(month_bucket[m]["actual"], 2) for m in months_range],
            },
            "byProject": {"names": [p[0] for p in proj_sorted], "values": [p[1] for p in proj_sorted]},
            "byType": {"names": list(type_bucket.keys()), "values": list(type_bucket.values())},
            "byDifficulty": {"names": list(diff_bucket.keys()), "values": list(diff_bucket.values())},
            "byWeekday": {"names": weekday, "values": [round(weekday_bucket[w], 2) for w in weekday]},
            "planByMonth": {
                "months": [f"{i}月" for i in range(1, 13)],
                "total": [plan_month_bucket[i]["total"] for i in range(1, 13)],
                "done": [plan_month_bucket[i]["done"] for i in range(1, 13)],
            },
            "issueStatus": {"names": list(issue_bucket.keys()), "values": list(issue_bucket.values())},
            "studyCategory": {"names": list(study_bucket.keys()), "values": list(study_bucket.values())},
            "projectProgress": [
                {"name": p.name, "progress": p.progress or 0, "status": p.status} for p in projects
            ],
        }
    )


# ---------------------------------------------------------------------------
# 思维导图
# ---------------------------------------------------------------------------
@router.get(
    "/mindmap",
    summary="思维导图数据",
    dependencies=[Depends(require_perm("work.stats.view"))],
)
def mindmap(
    kind: str = Query("project", pattern="^(project|study|plan|work)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if kind == "project":
        projects = db.query(BizProject).order_by(BizProject.id).all()
        children = []
        for p in projects:
            hours = (
                db.query(func.coalesce(func.sum(BizDaily.actual_hours), 0))
                .filter(BizDaily.project == p.name)
                .scalar()
                or 0
            )
            issue_cnt = (
                db.query(func.count(BizIssue.id)).filter(BizIssue.project == p.name).scalar() or 0
            )
            children.append(
                {
                    "name": p.name,
                    "children": [
                        {"name": f"进度 {p.progress or 0}%"},
                        {"name": f"工时 {round(float(hours), 1)}h"},
                        {"name": f"问题 {issue_cnt} 个"},
                        {"name": f"负责人 {p.owner or '-'}"},
                    ],
                }
            )
        return success_response(
            data={"name": "项目全景", "children": children or [{"name": "暂无项目"}]}
        )

    if kind == "study":
        is_admin = is_superuser(current_user, db)
        user_id = current_user.id
        studies_q = db.query(BizStudy)
        if not is_admin and user_id:
            # 学习记录是个人数据（BizStudy 有 user_id）；问题/计划是团队共享实体，不在此过滤
            studies_q = studies_q.filter(BizStudy.user_id == user_id)
        studies = studies_q.all()
        by_cat: Dict[str, List] = {}
        for s in studies:
            by_cat.setdefault(s.category or "未分类", []).append(s)
        children = []
        for cat, items in by_cat.items():
            children.append(
                {
                    "name": f"{cat}（{round(sum(i.hours or 0 for i in items), 1)}h）",
                    "children": [{"name": f"{i.title} {round(i.hours or 0, 1)}h"} for i in items[:12]],
                }
            )
        return success_response(
            data={"name": "学习体系", "children": children or [{"name": "暂无学习记录"}]}
        )

    if kind == "plan":
        year = date.today().year
        plans = db.query(BizPlan).filter(BizPlan.year == year).all()
        by_result: Dict[str, List] = {}
        for p in plans:
            by_result.setdefault(p.result or "未开始", []).append(p)
        children = []
        for res, items in by_result.items():
            children.append(
                {
                    "name": f"{res}（{len(items)}）",
                    "children": [{"name": i.title} for i in items[:15]],
                }
            )
        return success_response(
            data={"name": f"{year} 年度计划", "children": children or [{"name": "暂无计划"}]}
        )

    dailies = db.query(BizDaily).all()
    by_type: Dict[str, List] = {}
    for d in dailies:
        by_type.setdefault(d.work_type or "未分类", []).append(d)
    children = []
    for t, items in by_type.items():
        hours = round(sum(i.actual_hours or 0 for i in items), 1)
        children.append(
            {
                "name": f"{t}（{hours}h）",
                "children": [{"name": (i.content or "-")[:18]} for i in items[:12]],
            }
        )
    return success_response(
        data={"name": "工作构成", "children": children or [{"name": "暂无记录"}]}
    )


# ---------------------------------------------------------------------------
# AI 生成报告
# ---------------------------------------------------------------------------
def _data_digest(db: Session, start: date, end: date, is_admin: bool, user_id: int) -> Dict[str, Any]:
    q = db.query(BizDaily).filter(BizDaily.work_date >= start, BizDaily.work_date <= end)
    if not is_admin:
        q = q.filter(BizDaily.user_id == user_id)
    dailies = q.all()

    by_project: Dict[str, float] = {}
    by_type: Dict[str, float] = {}
    by_week: Dict[str, float] = {}
    for d in dailies:
        by_project[d.project or "未填写"] = round(
            by_project.get(d.project or "未填写", 0) + (d.actual_hours or 0), 1
        )
        by_type[d.work_type or "未填写"] = round(
            by_type.get(d.work_type or "未填写", 0) + (d.actual_hours or 0), 1
        )
        if d.work_date:
            wk = d.work_date.strftime("%Y-W%W")
            by_week[wk] = round(by_week.get(wk, 0) + (d.actual_hours or 0), 1)

    issues = db.query(BizIssue).filter(BizIssue.found_date >= start, BizIssue.found_date <= end).all()
    studies_q = db.query(BizStudy).filter(BizStudy.study_date >= start, BizStudy.study_date <= end)
    if not is_admin:
        studies_q = studies_q.filter(BizStudy.user_id == user_id)
    studies = studies_q.all()
    plans = db.query(BizPlan).filter(BizPlan.year == end.year).all()

    return {
        "period": f"{start.isoformat()} ~ {end.isoformat()}",
        # 「记录数」统一口径：排除纯休息行（rest_hours > 0 且 content 为空）
        "records": len([d for d in dailies if not is_rest_only(d)]),
        "actualHours": round(sum(d.actual_hours or 0 for d in dailies), 1),
        "topProjects": sorted(by_project.items(), key=lambda x: -x[1])[:8],
        "workTypes": sorted(by_type.items(), key=lambda x: -x[1]),
        "weeks": sorted(by_week.items()),
        "issues": {
            "total": len(issues),
            "open": len([i for i in issues if i.status in ("待处理", "处理中")]),
            "titles": [i.title for i in issues[:8]],
        },
        "study": {
            "hours": round(sum(s.hours or 0 for s in studies), 1),
            "items": [f"{s.title}（{s.hours or 0}h）" for s in studies[:10]],
        },
        "plans": {
            "total": len(plans),
            "done": len([p for p in plans if p.result == "完成"]),
            "doing": [p.title for p in plans if p.result == "进行中"][:8],
        },
        "highlights": [
            (d.content or "")[:40] for d in dailies if (d.difficulty or "") in ("困难", "从零开始")
        ][:8],
    }




def _clean_md(text: str) -> str:
    """清理模型输出里的思考标记、代码围栏、杂行"""
    if not text:
        return text
    text = re.sub(r"</?think>", "", text, flags=re.I)
    text = re.sub(r"^\s*```[a-zA-Z]*\s*$", "", text, flags=re.M)
    drop = {"reverse", ".reverse", "thinking", "思考中", "```"}
    lines = []
    for line in text.split("\n"):
        if line.strip().lower() in drop:
            continue
        lines.append(line.rstrip())
    return "\n".join(lines).strip()


REPORT_PROMPT = {
    "weekly": "你是一名前端工程师，请根据本周工作数据写一份周报：本周完成、数据亮点、问题与风险、下周计划。用 Markdown，标题用##，不超过 500 字。",
    "monthly": "你是一名前端工程师，请根据本月工作数据写一份月报：整体产出、重点项目、问题复盘、下月计划。用 Markdown，不超过 700 字。",
    "yearly": "你是一名前端工程师，请根据全年数据写一份年终总结：年度成果、重点项目回顾、能力成长、不足与改进、明年规划。用 Markdown，不超过 900 字。",
    "述职": "你是一名前端工程师，请根据数据写一份述职报告：岗位职责与目标、重点工作与成果（带数据）、问题与改进、能力成长与规划。语气正式、突出数据和结果，用 Markdown，不超过 900 字。",
}


KIND_LABEL = {
    "weekly": "周报",
    "monthly": "月报",
    "yearly": "年终总结",
    "述职": "述职报告",
}


def _fallback_markdown(kind: str, digest: Dict[str, Any]) -> str:
    title = KIND_LABEL.get(kind, "工作报告")
    lines = [f"# {title}（{digest['period']}）", ""]
    lines.append("## 一、整体产出")
    lines.append(f"- 记录 {digest['records']} 条，实际 {digest['actualHours']}h")
    if digest["topProjects"]:
        lines.append("- 主要投入：" + "、".join(f"{n}({h}h)" for n, h in digest["topProjects"][:5]))
    lines.append("")
    lines.append("## 二、工作构成")
    for n, h in digest["workTypes"][:6]:
        lines.append(f"- {n}：{h}h")
    lines.append("")
    if digest["issues"]["total"]:
        lines.append("## 三、问题与改进")
        lines.append(f"- 期间新增问题 {digest['issues']['total']} 个，未关闭 {digest['issues']['open']} 个")
        for t in digest["issues"]["titles"][:5]:
            lines.append(f"- {t}")
        lines.append("")
    if digest["study"]["items"]:
        lines.append("## 四、学习成长")
        lines.append(f"- 学习时长 {digest['study']['hours']}h")
        for t in digest["study"]["items"][:5]:
            lines.append(f"- {t}")
        lines.append("")
    if digest["plans"]["total"]:
        lines.append("## 五、计划执行")
        lines.append(f"- 年度计划 {digest['plans']['total']} 项，完成 {digest['plans']['done']} 项")
        lines.append("")
    lines.append("## 六、下一步")
    lines.append("- 持续推进重点项目，补齐遗留问题，保持技术学习投入。")
    return "\n".join(lines)


LAST_AI_ERROR = ""
LAST_AI_THINKING = ""
LAST_AI_PROVIDER = ""
LAST_AI_MODEL = ""
LAST_AI_USAGE: Dict[str, Any] = {}


def _chat_url(base: str) -> str:
    """拼 chat/completions 地址，兼容 base_url 带 /v1、/v3 或已经带路径的情况"""
    b = (base or "").rstrip("/")
    if b.endswith("/chat/completions"):
        return b
    if b.endswith("/v1") or b.endswith("/v3") or b.endswith("/v2"):
        return b + "/chat/completions"
    if b.endswith("/api/coding"):
        # 火山的 anthropic 兼容入口不是 openai 格式，换成 v3
        return b[: -len("/api/coding")] + "/api/v3/chat/completions"
    return b + "/v1/chat/completions"


async def _ai_call(provider, model: str, payload: Dict[str, Any]) -> tuple:
    """调用单个服务商，返回 (文本, 错误信息)"""
    global LAST_AI_THINKING, LAST_AI_USAGE
    base = (provider.base_url or "").rstrip("/")
    urls = [_chat_url(base), base + "/chat/completions"]
    if "ark.cn-beijing" in base:
        urls.insert(0, base + "/v1/chat/completions")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {provider.api_key}",
    }
    last_msg = ""
    for url in urls:
        _t0 = time.time()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=8.0)) as client:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code >= 400:
                    last_msg = f"{provider.name} HTTP {resp.status_code}: {resp.text[:120]}"
                    if resp.status_code in (404, 405):
                        continue
                    return None, last_msg
                data = resp.json()
                _usage = data.get("usage") or {}
                _ch = (data.get("choices") or [{}])[0] or {}
                LAST_AI_USAGE = {
                    "promptTokens": _usage.get("prompt_tokens") or 0,
                    "completionTokens": _usage.get("completion_tokens") or 0,
                    "totalTokens": _usage.get("total_tokens") or 0,
                    "seconds": round(time.time() - _t0, 1),
                    "finish": _ch.get("finish_reason") or "",
                    "url": url,
                }
                msg = _ch.get("message", {}) or {}
                text = msg.get("content") or ""
                thinking = msg.get("reasoning_content") or msg.get("reasoning") or ""
                if thinking:
                    LAST_AI_THINKING = str(thinking)
                    LAST_AI_USAGE["thinkingChars"] = len(str(thinking))
                if text.strip():
                    return text, ""
                last_msg = f"{provider.name} 返回空内容（finish_reason 可能是 length，可调大 max_tokens）"
                return None, last_msg
        except Exception as e:  # noqa: BLE001
            last_msg = f"{provider.name} 调用异常: {e.__class__.__name__}: {str(e)[:80]}"
    return None, last_msg or f"{provider.name} 无响应"


async def _ai_write(
    prompt: str,
    digest: Dict[str, Any],
    db: Session,
    provider_id: Optional[int] = None,
    model_override: Optional[str] = None,
    think: bool = False,
) -> Optional[str]:
    """按 指定 → 默认 → 其它启用中 的顺序依次尝试，任一成功即返回"""
    global LAST_AI_ERROR, LAST_AI_THINKING, LAST_AI_PROVIDER, LAST_AI_MODEL, LAST_AI_USAGE
    LAST_AI_ERROR = ""
    LAST_AI_THINKING = ""
    LAST_AI_PROVIDER = ""
    LAST_AI_MODEL = ""
    LAST_AI_USAGE = {}

    if provider_id:
        try:
            chosen = ai_provider_catalog.resolve_provider(db, provider_id)
        except ai_provider_catalog.ProviderUnavailableError as exc:
            LAST_AI_ERROR = str(exc)
            return None
        providers = [chosen] if chosen is not None else []
    else:
        providers = ai_provider_catalog.available_providers(db)
    if not providers:
        LAST_AI_ERROR = "没有可用的 AI 服务商（请到模型服务商设置里配置）"
        return None

    errors = []
    for provider in providers:
        cfg = db.query(AiConfig).filter(AiConfig.id == 1).first()
        # 模型名是服务商专属的：只有「用户指定的那个服务商」才用 model_override，
        # 回退到其它服务商时必须用它们自己的模型名，否则一定 400/404
        want = (model_override or "").strip()
        if want and provider_id and provider.id == provider_id:
            model = want
        else:
            model = (
                (provider.model or "").strip()
                or (cfg.model if cfg else "")
                or "qwen3-8b"
            )
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": prompt},
                {
                    "role": "user",
                    "content": "以下是数据，请据此写作：\n" + json.dumps(digest, ensure_ascii=False),
                },
            ],
            "temperature": 0.6,
            "max_tokens": 2600 if think else 2000,
            "stream": False,
        }
        # 豆包 / GLM 这类推理模型默认先"深度思考"几千字再答题，一次要 2~4 分钟；
        # 除非用户勾了「深度思考」，否则显式关掉，响应时间降到 10 秒级。
        _base = provider.base_url or ""
        _mname = (model or "").lower()
        if ("ark.cn-beijing" in _base) or _mname.startswith(("doubao", "glm")):
            payload["thinking"] = {"type": "enabled" if think else "disabled"}
        text, err = await _ai_call(provider, model, payload)
        if not text and "length" in (err or ""):
            # 输出被 max_tokens 截断会返回空内容，放大预算再试一次
            payload["max_tokens"] = 4200
            text, err = await _ai_call(provider, model, payload)
        if text:
            LAST_AI_PROVIDER = provider.name or ""
            LAST_AI_MODEL = model or ""
            print(f"[AI] 使用 {provider.name} / {model} 生成成功")
            return text
        errors.append(err)

    LAST_AI_ERROR = "；".join([e for e in errors if e])[:400] or "AI 无响应"
    return None




@router.post(
    "/generate",
    summary="AI 生成述职/总结",
    dependencies=[Depends(require_perm("work.stats.view"))],
)
async def generate_report(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    kind = body.get("type") or "monthly"
    end_s = body.get("end") or date.today().isoformat()
    start_s = body.get("start")
    end = date.fromisoformat(str(end_s)[:10])
    if kind in ("yearly", "述职"):
        # 年终总结 / 述职：固定整年，不跨年
        start = date(end.year, 1, 1)
        end = date(end.year, 12, 31)
    elif not start_s:
        if kind == "weekly":
            start = end - timedelta(days=6)
        else:
            start = end.replace(day=1)
    else:
        start = date.fromisoformat(str(start_s)[:10])
        if kind == "weekly":
            end = start + timedelta(days=6)

    is_admin = is_superuser(current_user, db)
    digest = _data_digest(db, start, end, is_admin, current_user.id)

    from app.api.v1.prompt import get_prompt_text  # 本地导入，避免循环引用

    prompt = get_prompt_text(db, kind) or REPORT_PROMPT.get(kind, REPORT_PROMPT["monthly"])
    extra = (body.get("extra") or "").strip()
    if extra:
        prompt += f"\n额外要求：{extra}"

    markdown = await _ai_write(
        prompt,
        digest,
        db,
        provider_id=body.get("providerId"),
        model_override=body.get("model"),
    )
    used_ai = bool(markdown)
    if markdown:
        markdown = _clean_md(markdown)
    if not markdown:
        markdown = _fallback_markdown(kind, digest)

    return success_response(
        data={
            "type": kind,
            "period": digest["period"],
            "markdown": markdown,
            "aiUsed": used_ai,
            "aiError": "" if used_ai else LAST_AI_ERROR,
            "digest": digest,
        }
    )


# ---------------------------------------------------------------------------
# CSV 导出
# ---------------------------------------------------------------------------
ENTITY_MODEL = {
    "daily": BizDaily,
    "maintains": BizMaintain,
    "projects": BizProject,
    "plans": BizPlan,
    "issues": BizIssue,
    "studies": BizStudy,
}


@router.get(
    "/export/{entity}",
    summary="导出 CSV",
    dependencies=[Depends(require_perm("work.stats.view"))],
)
def export_csv(
    entity: str,
    only_work: bool = Query(True, description="日常记录是否排除纯休息行（与页面统计口径一致）"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    model = ENTITY_MODEL.get(entity)
    if not model:
        return fail_response(message="未知实体", code=4040)
    q = db.query(model)
    # 非管理员只导出自己的记录；没有 user_id 的共享实体（项目/计划等）不隔离
    if not is_superuser(current_user, db) and hasattr(model, "user_id"):
        q = q.filter(model.user_id == current_user.id)
    rows = q.order_by(model.id).all()
    # 日常记录默认排除纯休息行，避免「导出行数比页面统计多」
    if entity == "daily" and only_work:
        rows = [r for r in rows if not is_rest_only(r)]
    cols = [c.name for c in model.__table__.columns]

    buf = io.StringIO()
    buf.write("\ufeff")  # BOM：Excel 打开不乱码
    writer = csv.writer(buf)
    writer.writerow(cols)
    for r in rows:
        line = []
        for c in cols:
            v = getattr(r, c)
            if isinstance(v, datetime):
                v = v.strftime("%Y-%m-%d %H:%M:%S")
            elif isinstance(v, date):
                v = v.strftime("%Y-%m-%d")
            line.append("" if v is None else v)
        writer.writerow(line)

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{entity}.csv"'},
    )


@router.get(
    "/analytics",
    summary="多维度统计（热力图 / 桑基 / 矩阵 / 散点）",
    dependencies=[Depends(require_perm("report.board.view"))],
)
async def analytics(
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(BizDaily)
    # 非管理员只看自己的日常记录，避免统计口径串数据
    if not is_superuser(current_user, db):
        q = q.filter(BizDaily.user_id == current_user.id)
    if start:
        q = q.filter(BizDaily.work_date >= date.fromisoformat(start[:10]))
    if end:
        q = q.filter(BizDaily.work_date <= date.fromisoformat(end[:10]))
    rows = q.all()

    def hours(d):
        return float(d.actual_hours or 0)

    # 工作维度的统计一律排除纯休息行（否则会出现「未填项目 / 未填」一大块）；
    # 判据统一走 utils/record_scope.is_rest_only（rest_hours > 0 且 content 为空）
    work_rows = [d for d in rows if not is_rest_only(d)]

    by_day = {}
    day_count = {}
    for d in work_rows:
        if not d.work_date:
            continue
        k = d.work_date.isoformat()
        by_day[k] = round(by_day.get(k, 0) + hours(d), 2)
        day_count[k] = day_count.get(k, 0) + 1
    heatmap = [
        {"date": k, "hours": v, "count": day_count.get(k, 0)}
        for k, v in sorted(by_day.items())
    ]

    by_pm = {}
    months = sorted({d.work_date.strftime("%Y-%m") for d in work_rows if d.work_date})
    for d in work_rows:
        if not d.work_date:
            continue
        pj = (d.project or "").strip()
        if not pj:
            continue
        m = d.work_date.strftime("%Y-%m")
        by_pm.setdefault(pj, {})
        by_pm[pj][m] = round(by_pm[pj].get(m, 0) + hours(d), 2)
    proj_totals = sorted(by_pm.items(), key=lambda kv: -sum(kv[1].values()))[:12]

    # 项目 x 月份 记录数矩阵
    pm_count = {}
    for d in work_rows:
        if not d.work_date:
            continue
        pj = (d.project or "").strip()
        if not pj:
            continue
        m = d.work_date.strftime("%Y-%m")
        pm_count[(pj, m)] = pm_count.get((pj, m), 0) + 1
    matrix = {
        "months": months,
        "projects": [p for p, _ in proj_totals],
        "values": [[p, m, v] for p, mm in proj_totals for m, v in mm.items()],
        "counts": [[p, m, c] for (p, m), c in pm_count.items()],
    }

    flow = {}
    for d in work_rows:
        pj = (d.project or "").strip()
        if not pj:
            continue
        wt = (d.work_type or "未分类").strip() or "未分类"
        flow[(pj, wt)] = round(flow.get((pj, wt), 0) + hours(d), 2)

    top_proj = {p for p, _ in proj_totals}
    nodes, seen, links = [], set(), []
    for (pj, wt), v in sorted(flow.items(), key=lambda kv: -kv[1]):
        if pj not in top_proj or v <= 0:
            continue
        if pj not in seen:
            nodes.append({"name": pj})
            seen.add(pj)
        if wt not in seen:
            nodes.append({"name": wt})
            seen.add(wt)
        links.append({"source": pj, "target": wt, "value": v})
    sankey = {"nodes": nodes, "links": links[:120]}

    proj_count_map = {}
    for d in work_rows:
        pj = (d.project or "").strip()
        if not pj:
            continue
        proj_count_map[pj] = proj_count_map.get(pj, 0) + 1
    tree = [
        {
            "name": p,
            "value": round(sum(mm.values()), 2),
            "count": proj_count_map.get(p, 0),
        }
        for p, mm in proj_totals
    ]

    # ---------- 单维统计（每个维度单独看） ----------
    def one_dim(field: str, source=None) -> list:
        bucket = {}
        for d in (source if source is not None else rows):
            key = (getattr(d, field, None) or "未填").strip() or "未填"
            b = bucket.setdefault(key, {"hours": 0.0, "count": 0})
            b["hours"] = round(b["hours"] + hours(d), 2)
            b["count"] += 1
        return [
            {"name": k, "hours": v["hours"], "count": v["count"]}
            for k, v in sorted(bucket.items(), key=lambda kv: -kv[1]["hours"])
        ]

    by_type = [x for x in one_dim("work_type", work_rows) if not x["name"].startswith("未填")]
    by_difficulty = [x for x in one_dim("difficulty", work_rows) if not x["name"].startswith("未填")]
    by_urgency = [x for x in one_dim("urgency", work_rows) if not x["name"].startswith("未填")]
    by_rest = one_dim("rest_type")

    weekday = [{"name": n, "hours": 0.0, "count": 0} for n in ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]]
    for d in work_rows:
        if not d.work_date:
            continue
        idx = d.work_date.weekday()
        weekday[idx]["hours"] = round(weekday[idx]["hours"] + hours(d), 2)
        weekday[idx]["count"] += 1

    by_month_map = {}
    for d in work_rows:
        if not d.work_date:
            continue
        m = d.work_date.strftime("%Y-%m")
        b = by_month_map.setdefault(m, {"hours": 0.0, "count": 0, "rest": 0.0})
        b["hours"] = round(b["hours"] + hours(d), 2)
        b["rest"] = round(b["rest"] + float(d.rest_hours or 0), 2)
        b["count"] += 1
    by_month_list = [{"month": m, **v} for m, v in sorted(by_month_map.items())]

    # 休息工时
    rest_total = round(sum(float(d.rest_hours or 0) for d in rows), 1)
    work_total = round(sum(hours(d) for d in rows), 1)
    monthly_rest = {}
    for d in rows:
        if not d.work_date:
            continue
        m = d.work_date.strftime("%Y-%m")
        slot = monthly_rest.setdefault(m, {"work": 0.0, "rest": 0.0})
        slot["work"] = round(slot["work"] + hours(d), 1)
        slot["rest"] = round(slot["rest"] + float(d.rest_hours or 0), 1)

    rest_by_type = {}
    for d in rows:
        if d.rest_type:
            rest_by_type[d.rest_type] = round(
                rest_by_type.get(d.rest_type, 0) + float(d.rest_hours or 0), 1
            )

    # 难度 x 紧急 交叉表（堆叠柱用）
    cross = {}
    for d in work_rows:
        diff = (d.difficulty or "").strip()
        urg = (d.urgency or "").strip()
        if diff in ("", "未填", "未填写") or urg in ("", "未填", "未填写"):
            continue
        cross.setdefault(diff, {})
        cross[diff][urg] = round(cross[diff].get(urg, 0) + hours(d), 2)

    proj_rank = [
        {
            "name": p,
            "hours": round(sum(mm.values()), 2),
            "count": proj_count_map.get(p, 0),
        }
        for p, mm in sorted(by_pm.items(), key=lambda kv: -sum(kv[1].values()))[:15]
    ]
    # 按记录数排序的排行
    proj_rank_by_count = sorted(proj_rank, key=lambda x: -x["count"])

    return success_response(
        data={
            "rest": {
                "total": rest_total,
                "work": work_total,
                "byType": rest_by_type,
                "monthly": [{"month": m, **v} for m, v in sorted(monthly_rest.items())],
            },
            "oneDim": {
                "byType": by_type,
                "byDifficulty": by_difficulty,
                "byUrgency": by_urgency,
                "byRest": by_rest,
                "byWeekday": weekday,
                "byMonth": by_month_list,
                "projectRank": proj_rank,
                "projectRankByCount": proj_rank_by_count,
            },
            "heatmap": heatmap,
            "matrix": matrix,
            "sankey": sankey,
            "treemap": tree,
            "cross": cross,
            "totals": {
                # 「记录数」统一口径：排除纯休息行；休息工时另见 rest.total
                "records": len(work_rows),
                "days": len([k for k in by_day if by_day[k] > 0]),
                "hours": round(sum(hours(d) for d in rows), 1),
                "projects": len(by_pm),
                "days": len(by_day),
                "restHours": rest_total,
            },
        }
    )


@router.get(
    "/holidays",
    summary="中国法定节假日与周末（用于自动补休息日）",
    dependencies=[Depends(require_perm("work.daily.view"))],
)
async def holidays(
    year: int = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from datetime import date as _date

    y = year or _date.today().year
    out = []
    try:
        import chinese_calendar as cn

        d = _date(y, 1, 1)
        end = _date(y, 12, 31)
        while d <= end:
            is_holiday = cn.is_holiday(d)
            is_workday = cn.is_workday(d)
            name = ""
            if is_holiday and not is_workday:
                try:
                    name = cn.get_holiday_detail(d)[1] or ""
                except Exception:
                    name = ""
            out.append(
                {
                    "date": d.isoformat(),
                    "holiday": bool(is_holiday and not is_workday),
                    "weekend": d.weekday() >= 5,
                    "name": name,
                }
            )
            d = _date.fromordinal(d.toordinal() + 1)
    except Exception as e:  # chinese-calendar 不可用时退回纯周末
        from datetime import timedelta

        d = _date(y, 1, 1)
        while d <= _date(y, 12, 31):
            out.append(
                {
                    "date": d.isoformat(),
                    "holiday": False,
                    "weekend": d.weekday() >= 5,
                    "name": "",
                }
            )
            d = d + timedelta(days=1)
    return success_response(data={"year": y, "days": out})


# ---------------------------------------------------------------------------
# 企微周报（纯文本，直接粘到企业微信周报）
# ---------------------------------------------------------------------------
def _trim_weekly(text: str) -> str:
    """把 AI 返回的周报压到每段最多 3 条"""
    out, count = [], 0
    for line in (text or "").splitlines():
        t = line.strip()
        if t.startswith("*") or t.startswith("本周") or t.startswith("下周"):
            out.append("* " + t.lstrip("* ").strip())
            count = 0
            continue
        if not t:
            out.append("")
            continue
        if count >= 3:
            continue
        count += 1
        out.append(t if t[:1].isdigit() else f"{count}.{t}")
    return "\n".join(out).strip()


LEARN_KEYWORDS = ("学习", "课程", "教程", "背单词", "英语", "读书", "训练营", "刷题")


def _is_learning(rec) -> bool:
    """判断这条记录是不是「个人学习」，周报里要过滤掉"""
    wt = (getattr(rec, "work_type", "") or "").strip()
    if wt == "学习":
        return True
    project = (getattr(rec, "project", "") or "").strip()
    content = (getattr(rec, "content", "") or "").strip()
    # 项目名里带「学习」的（dify学习 / Solidtime学习 等）整条不算工作
    if "学习" in project:
        return True
    # 内容以学习为主（且项目为空）时也算学习
    if not project and any(k in content for k in LEARN_KEYWORDS):
        return True
    return False


def _short(text: str, limit: int = 30) -> str:
    t = (text or "").strip().replace("\n", " ").replace("\r", " ")
    t = re.sub(r"\s+", " ", t)
    return t[:limit] + ("…" if len(t) > limit else "")


@router.post(
    "/weekly-text",
    summary="生成企业微信周报（本周完成 / 下周安排）",
    dependencies=[Depends(require_perm("work.stats.view"))],
)
async def weekly_text(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)

    is_admin = is_superuser(current_user, db)

    # ---------- 本周完成情况：按项目聚合 ----------
    def _fetch(start_d, end_d):
        q = db.query(BizDaily).filter(BizDaily.work_date >= start_d, BizDaily.work_date <= end_d)
        if not is_admin:
            q = q.filter(BizDaily.user_id == current_user.id)
        return q.order_by(BizDaily.work_date.desc()).all()

    rows = _fetch(monday, sunday)
    rows = [r for r in rows if not _is_learning(r)]
    # 本周几乎没记录时，退回到「最近一个有内容的 7 天」，避免生成空报告
    real = [r for r in rows if (r.content or "").strip()]
    if len(real) < 2:
        last_day = (
            db.query(func.max(BizDaily.work_date))
            .filter(BizDaily.content.isnot(None), BizDaily.content != "")
            .scalar()
        )
        if last_day:
            sunday = last_day
            monday = last_day - timedelta(days=6)
            rows = [r for r in _fetch(monday, sunday) if not _is_learning(r)]
            real = [r for r in rows if (r.content or "").strip()]

    # 记录太少时，把更早的记录也拉进来补足（最多 30 天）
    if len(real) < 3:
        rows = [r for r in _fetch(monday - timedelta(days=23), sunday) if not _is_learning(r)]
        real = [r for r in rows if (r.content or "").strip()]

    by_project: Dict[str, List] = {}
    for r in real:
        key = (r.project or "").strip()
        by_project.setdefault(key, []).append(r)

    ranked = sorted(
        by_project.items(),
        key=lambda kv: (len(kv[1]), sum(float(x.actual_hours or 0) for x in kv[1])),
        reverse=True,
    )

    done_items: List[str] = []
    for project, items in ranked:
        picked: List[str] = []
        for it in items:
            c = _short(it.content, 22)
            if not c:
                continue
            if any(c[:10] == x[:10] or c in x or x in c for x in picked):
                continue
            picked.append(c)
            if len(picked) >= 2:
                break
        if not picked:
            continue
        detail = "，".join(picked)
        done_items.append(f"{project}，{detail}" if project else detail)
        if len(done_items) >= 3:
            break

    if not done_items:
        done_items = ["本周暂无工作记录，可手动补充"]
    done_items = done_items[:3]

    # ---------- 下周工作安排：未完成计划 + 进行中项目 ----------
    plan_rows = (
        db.query(BizPlan)
        .filter(BizPlan.result.in_(["进行中", "未开始", "未完成"]))
        .order_by(BizPlan.year.desc(), BizPlan.month.asc())
        .limit(8)
        .all()
    )
    next_items: List[str] = []
    for p in plan_rows:
        t = _short(p.title, 32)
        if t and t not in next_items:
            next_items.append(t)
        if len(next_items) >= 3:
            break

    # 用投入最多的项目补足（做“后续开发/联调”）
    if len(next_items) < 4:
        for project, _items in ranked:
            txt = f"{project}后续开发与联调"
            if project and txt not in next_items:
                next_items.append(txt)
            if len(next_items) >= 3:
                break

    if not next_items:
        next_items = ["下周计划待补充"]
    next_items = next_items[:3]

    # ---------- 组装企业微信格式 ----------
    lines = ["* 本周重点工作完成情况"]
    for i, t in enumerate(done_items, start=1):
        lines.append(f"{i}.{t}")
    lines.append("")
    lines.append("* 下周工作安排")
    for i, t in enumerate(next_items, start=1):
        lines.append(f"{i}.{t}")

    content = "\n".join(lines)

    # 有可用模型时让它润色成更“汇报口吻”（不改变格式）
    by_ai = False
    provider_id = body.get("providerId")
    model_override = body.get("model")
    if body.get("useAI"):
        prompt = (
            "你是企业微信周报助手。把下面内容改写成更精炼的汇报口径，"
            "严格保持两段结构：「* 本周重点工作完成情况」「* 下周工作安排」，"
            "每段最多 3 条，每条不超过 25 字，编号从 1 开始，不要 markdown、不要多余解释。"
            "只写工作内容，忽略个人学习（英语、课程、教程、背单词等）。"
        )
        polished = await _ai_write(prompt, {"raw": content}, db, provider_id, model_override)
        if polished:
            content = _trim_weekly(polished)
            by_ai = True

    return success_response(
        data={
            "content": content,
            "period": f"{monday.isoformat()} ~ {sunday.isoformat()}",
            "done": done_items,
            "next": next_items,
            "byAI": by_ai,
            "aiError": "" if by_ai else LAST_AI_ERROR,
        }
    )
