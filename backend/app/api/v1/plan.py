"""年度计划：按年拆分导出（多 sheet）+ AI 分析建议"""

import io
import json
from datetime import date, datetime
from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import require_perm
from app.models.biz import BizDaily, BizPlan
from app.models.user import User
from app.utils.record_scope import work_record_clause
from app.models.plan_ai import PlanAiDraft
from app.services import ai_prompt_preview
from app.services.ai_provider_catalog import ProviderUnavailableError, provider_model_names, resolve_provider
from app.utils.response import fail_response, success_response

router = APIRouter()

COLUMNS = [
    ("year", "年份", 8),
    ("month", "月份", 6),
    ("category", "类别", 12),
    ("title", "计划内容", 40),
    ("node_estimate", "时间节点估算", 16),
    ("has_doc", "是否产出文档", 12),
    ("goal", "实现目标", 32),
    ("result", "实现结果", 10),
    ("finish_date", "实现日期", 12),
    ("actual_hours", "实际用时", 10),
    ("difficulty", "难度", 8),
]


@router.get("/years", summary="计划涉及的所有年份", dependencies=[Depends(require_perm("work.plan.view"))])
def plan_years(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = db.query(BizPlan.year).distinct().order_by(BizPlan.year.desc()).all()
    years = [int(r[0]) for r in rows if r[0]]
    if not years:
        years = [date.today().year]
    return success_response(data=years)


@router.get("/by-year", summary="按年分组统计", dependencies=[Depends(require_perm("work.plan.view"))])
def plan_by_year(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = db.query(BizPlan).all()
    bucket: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        y = r.year or 0
        b = bucket.setdefault(
            y,
            {"year": y, "total": 0, "done": 0, "doing": 0, "notStarted": 0, "hours": 0.0},
        )
        b["total"] += 1
        if r.result == "完成":
            b["done"] += 1
        elif r.result == "进行中":
            b["doing"] += 1
        else:
            b["notStarted"] += 1
        b["hours"] = round(b["hours"] + float(r.actual_hours or 0), 1)
    out = sorted(bucket.values(), key=lambda x: -x["year"])
    for item in out:
        item["rate"] = round(item["done"] / item["total"] * 100, 1) if item["total"] else 0
    return success_response(data=out)


@router.get(
    "/export",
    summary="导出计划（每年一个 sheet）",
    dependencies=[Depends(require_perm("work.plan.view"))],
)
def export_plans(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except Exception:  # noqa: BLE001
        return fail_response(message="服务端缺少 openpyxl", code=5000)

    rows = db.query(BizPlan).order_by(BizPlan.year, BizPlan.month, BizPlan.id).all()
    by_year: Dict[int, List[BizPlan]] = {}
    for r in rows:
        by_year.setdefault(r.year or 0, []).append(r)
    if not by_year:
        by_year[date.today().year] = []

    wb = Workbook()
    wb.remove(wb.active)
    header_fill = PatternFill("solid", fgColor="E8F0FE")
    header_font = Font(bold=True)

    for year in sorted(by_year.keys()):
        ws = wb.create_sheet(title=f"{year}年")
        for idx, (_, title, width) in enumerate(COLUMNS, start=1):
            cell = ws.cell(row=1, column=idx, value=title)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.column_dimensions[cell.column_letter].width = width
        for r_idx, plan in enumerate(by_year[year], start=2):
            for c_idx, (key, _, _) in enumerate(COLUMNS, start=1):
                val = getattr(plan, key, None)
                if key == "has_doc":
                    val = "是" if val else "否"
                if key == "finish_date" and val:
                    val = val.isoformat()
                cell = ws.cell(row=r_idx, column=c_idx, value=val)
                cell.alignment = Alignment(vertical="center", wrap_text=key in ("title", "goal"))
        ws.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="plans.xlsx"'},
    )


def _heuristic_suggestions(db: Session, year: int) -> List[Dict[str, Any]]:
    plans = db.query(BizPlan).filter(BizPlan.year == year).all()
    out: List[Dict[str, Any]] = []

    for p in [x for x in plans if x.result not in ("完成", "放弃")][:4]:
        out.append(
            {
                "title": f"推进「{p.title}」并本季度收尾",
                "category": p.category or "工作计划",
                "month": p.month or date.today().month,
                "goal": "把遗留计划闭环，产出可验收结果",
                "reason": "本年遗留未完成",
            }
        )

    have_months = {x.month for x in plans if x.month}
    for m in range(1, 13):
        if m not in have_months and len(out) < 8:
            out.append(
                {
                    "title": f"{m} 月度工作与学习计划",
                    "category": "工作计划" if m % 2 else "学习计划",
                    "month": m,
                    "goal": "明确当月目标与验收标准",
                    "reason": f"{m} 月还没有任何计划",
                }
            )

    top = (
        db.query(BizDaily.project, func.count(BizDaily.id).label("c"))
        .filter(BizDaily.work_date >= date(year, 1, 1))
        # 「记录数」口径统一：排除纯休息行，见 utils/record_scope
        .filter(work_record_clause(BizDaily))
        .group_by(BizDaily.project)
        .order_by(func.count(BizDaily.id).desc())
        .limit(2)
        .all()
    )
    for name, _c in top:
        if name and len(out) < 10:
            out.append(
                {
                    "title": f"「{name}」年度迭代与优化",
                    "category": "工作计划",
                    "month": date.today().month,
                    "goal": "按季度迭代，补充文档与测试",
                    "reason": "该项目是投入最多的项目",
                }
            )
    return out[:10]


@router.post(
    "/ai",
    summary="AI 分析并给出建议计划",
    dependencies=[Depends(require_perm("work.plan.view"))],
)
async def plan_ai(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return fail_response(message="旧 AI 建议入口已停用：请先调用 /api/v1/plan/ai/preview 查看完整提示词，确认后生成可选草案，再用 /api/v1/plan/ai/drafts/{id}/apply 应用。", code=410)
    year = int(body.get("year") or date.today().year)
    use_multi = bool(body.get("multiDim"))
    online = bool(body.get("online"))

    plans = db.query(BizPlan).filter(BizPlan.year == year).all()
    summary_lines = [
        f"年度计划共 {len(plans)} 项，完成 {len([p for p in plans if p.result == '完成'])} 项",
        "未完成：" + "、".join([p.title for p in plans if p.result not in ("完成", "放弃")][:8]),
    ]
    if use_multi:
        top_projects = (
            db.query(BizDaily.project, func.count(BizDaily.id))
            .filter(BizDaily.work_date >= date(year, 1, 1))
            .filter(work_record_clause(BizDaily))
            .group_by(BizDaily.project)
            .order_by(func.count(BizDaily.id).desc())
            .limit(8)
            .all()
        )
        summary_lines.append(
            "项目记录数：" + "、".join([f"{p}({c})" for p, c in top_projects if p])
        )
        types = (
            db.query(BizDaily.work_type, func.count(BizDaily.id))
            .filter(BizDaily.work_date >= date(year, 1, 1))
            .filter(work_record_clause(BizDaily))
            .group_by(BizDaily.work_type)
            .limit(8)
            .all()
        )
        summary_lines.append("工作类型：" + "、".join([f"{t}({c})" for t, c in types if t]))

    prompt = (
        "请基于下面的真实工作数据，为下阶段提出 6 条具体可执行的计划建议。\n"
        + "\n".join(summary_lines)
        + "\n要求：只输出 JSON 数组，每项形如 "
        '{"title":"计划内容","category":"工作计划|学习计划|个人计划","month":1-12,'
        '"goal":"实现目标","reason":"建议理由"}，中文，不要 markdown。'
    )

    items: List[Dict[str, Any]] = []
    by_ai = False
    try:
        from app.api.v1.ai import _build_payload, _get_config, _pick_provider, _upstream_chat

        provider = _pick_provider(db, body.get("providerId"))
        if provider:
            cfg = _get_config(db)
            messages = [
                {"role": "system", "content": "你是严谨的工作规划助手，只输出 JSON 数组。"},
                {"role": "user", "content": prompt + ("\n可以联网参考行业实践。" if online else "")},
            ]
            payload = _build_payload(cfg, provider, messages, {"temperature": 0.4}, False)
            payload["model"] = body.get("model") or provider.model
            text, _ = await _upstream_chat(provider, payload)
            raw = (text or "").strip()
            start, end = raw.find("["), raw.rfind("]")
            if start >= 0 and end > start:
                data = json.loads(raw[start : end + 1])
                if isinstance(data, list):
                    items = [d for d in data if isinstance(d, dict) and d.get("title")][:10]
                    by_ai = bool(items)
    except ProviderUnavailableError as e:
        return fail_response(message=str(e), code=4003)
    except Exception as e:  # noqa: BLE001
        print("计划 AI 失败，使用规则建议：", e)

    if not items:
        items = _heuristic_suggestions(db, year)

    return success_response(
        data={"year": year, "byAI": by_ai, "items": items, "hint": summary_lines},
        message="已生成建议" if items else "没有可用建议",
    )


@router.post(
    "/adopt",
    summary="采纳建议计划（批量创建）",
    dependencies=[Depends(require_perm("work.plan.create"))],
)
def adopt_plans(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return fail_response(message="旧建议直接采纳入口已停用：只有经预览确认的 AI 草案才能用 /api/v1/plan/ai/drafts/{id}/apply 选择性应用。", code=410)
    year = int(body.get("year") or date.today().year)
    items = body.get("items") or []
    if not items:
        return fail_response(message="没有要采纳的建议", code=4000)
    created = 0
    for it in items:
        row = BizPlan(
            year=year,
            month=int(it.get("month") or 0) or None,
            category=(it.get("category") or "工作计划")[:30],
            title=str(it.get("title"))[:200],
            goal=it.get("goal"),
            result="未开始",
            node_estimate=it.get("reason"),
        )
        db.add(row)
        created += 1
    db.commit()
    return success_response(data={"created": created}, message=f"已采纳 {created} 条")


@router.post(
    "/ai-generate",
    summary="AI 生成年报计划（用上一年的全部数据生成下一年计划并覆盖）",
    dependencies=[Depends(require_perm("work.plan.update"))],
)
async def plan_ai_generate(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return fail_response(message="旧 AI 直覆盖入口已停用：请先 /api/v1/plan/ai/preview 预览并确认，生成差异草案后再选择性应用；年度计划不会再被自动覆盖。", code=410)
    target_year = int(body.get("year") or (date.today().year + 1))
    source_year = int(body.get("sourceYear") or (target_year - 1))

    start = date(source_year, 1, 1)
    end = date(source_year, 12, 31)

    # ---------- 汇总上一年数据 ----------
    rows = (
        db.query(BizDaily)
        .filter(BizDaily.work_date >= start, BizDaily.work_date <= end)
        # 「记录数」口径统一：排除纯休息行，见 utils/record_scope
        .filter(work_record_clause(BizDaily))
        .all()
    )

    projects: Dict[str, Dict[str, float]] = {}
    types: Dict[str, int] = {}
    for r in rows:
        if (r.content or "").strip() == "" and not (r.rest_type or ""):
            continue
        key = (r.project or "未分配").strip()
        b = projects.setdefault(key, {"hours": 0.0, "count": 0})
        b["hours"] += float(r.actual_hours or 0)
        b["count"] += 1
        t = (r.work_type or "未填写").strip()
        types[t] = types.get(t, 0) + 1

    top_projects = sorted(projects.items(), key=lambda x: -x[1]["hours"])[:12]

    plans = (
        db.query(BizPlan)
        .filter(BizPlan.year == source_year)
        .order_by(BizPlan.month, BizPlan.id)
        .all()
    )
    done = [p for p in plans if (p.result or "") == "完成"]
    undone = [p for p in plans if (p.result or "") not in ("完成", "放弃")]
    dropped = [p for p in plans if (p.result or "") == "放弃"]

    digest = {
        "上一年度": source_year,
        "工作记录数": len(rows),
        "累计工时": round(sum(float(r.actual_hours or 0) for r in rows), 1),
        "项目投入": [
            {"项目": k, "工时": round(v["hours"], 1), "记录": int(v["count"])} for k, v in top_projects
        ],
        "工作类型分布": sorted(types.items(), key=lambda x: -x[1])[:10],
        "计划总数": len(plans),
        "已完成": [p.title for p in done][:20],
        "未完成": [p.title for p in undone][:20],
        "已放弃": [p.title for p in dropped][:10],
    }

    prompt = (
        f"你是我的工作规划助手。下面是我 {source_year} 年的真实工作数据（JSON）。\n"
        f"请据此为 {target_year} 年制定一份年度计划，要求：\n"
        "1. 只输出 JSON 数组，不要 markdown、不要解释；\n"
        "2. 每项字段：month(1-12 整数)、category(工作计划/学习计划/个人计划)、"
        "title(计划内容，20 字以内)、node_estimate(时间节点，如 4周)、"
        "goal(实现目标，40 字以内)、difficulty(高/中/低)；\n"
        "3. 数量 12-16 条，按月份从 1 到 12 排列；\n"
        "4. 必须体现上一年投入最多的项目、未完成的计划（要延续）和明确的技术主线；\n"
        "5. 全部用中文，title 要具体可执行，不要空话。\n"
        "数据：" + json.dumps(digest, ensure_ascii=False)
    )

    items: List[Dict[str, Any]] = []
    by_ai = False
    ai_error = ""
    try:
        from app.api.v1.ai import _build_payload, _get_config, _pick_provider, _upstream_chat

        messages = [
            {"role": "system", "content": "你是严谨的工作规划助手，只输出 JSON 数组。"},
            {"role": "user", "content": prompt},
        ]
        provider = _pick_provider(db, body.get("providerId"))
        if not provider:
            raise ValueError("还没有可用的 AI 服务商，请到模型服务商设置中配置")
        cfg = _get_config(db)
        payload = _build_payload(cfg, provider, messages, {"temperature": 0.5}, False)
        payload["model"] = body.get("model") or provider.model
        text, _usage = await _upstream_chat(provider, payload)
        raw = (text or "").strip()
        start_i, end_i = raw.find("["), raw.rfind("]")
        if start_i >= 0 and end_i > start_i:
            data = json.loads(raw[start_i : end_i + 1])
            if isinstance(data, list):
                items = [d for d in data if isinstance(d, dict) and d.get("title")]
                by_ai = bool(items)
    except ProviderUnavailableError as e:
        return fail_response(message=str(e), code=4003)
    except Exception as e:  # noqa: BLE001
        ai_error = f"{e.__class__.__name__}: {e}"

    if not items:
        return fail_response(
            message=ai_error or "AI 没有返回可用结果（请检查模型配置）",
            code=4001,
        )

    # ---------- 覆盖写入目标年度 ----------
    deleted = db.query(BizPlan).filter(BizPlan.year == target_year).delete(synchronize_session=False)

    created = 0
    for it in items[:20]:
        try:
            month = int(it.get("month") or 1)
        except Exception:
            month = 1
        month = min(max(month, 1), 12)
        db.add(
            BizPlan(
                year=target_year,
                month=month,
                category=(it.get("category") or "工作计划")[:20],
                title=(it.get("title") or "").strip()[:200],
                node_estimate=(it.get("node_estimate") or "")[:50] or None,
                has_doc=True,
                goal=(it.get("goal") or "")[:500] or None,
                result="未开始",
                difficulty=(it.get("difficulty") or "")[:10] or None,
                remark="AI 生成",
            )
        )
        created += 1
    db.commit()

    return success_response(
        data={
            "year": target_year,
            "sourceYear": source_year,
            "created": created,
            "deleted": deleted,
            "byAI": by_ai,
            "items": items[:20],
            "digest": digest,
        },
        message=f"已用 {source_year} 年数据生成 {target_year} 年计划 {created} 条",
    )



# ============================================================================
# R11.2 — annual-plan AI: frozen preview → confirmed draft → selective apply → undo
# ============================================================================
_PLAN_AI_MODES = {"advice": "plan_advice", "generate": "plan_generate"}
_PLAN_AI_FIELDS = ("month", "category", "title", "node_estimate", "goal", "difficulty")
_PLAN_AI_COMPARE_FIELDS = (
    "year", "month", "category", "title", "node_estimate", "has_doc", "goal",
    "result", "finish_date", "actual_hours", "difficulty", "doc_url", "remark",
)


def _plan_snapshot(row: BizPlan) -> Dict[str, Any]:
    return {
        "id": row.id, "year": row.year, "month": row.month, "category": row.category,
        "title": row.title, "node_estimate": row.node_estimate, "has_doc": bool(row.has_doc),
        "goal": row.goal, "result": row.result,
        "finish_date": row.finish_date.isoformat() if row.finish_date else None,
        "actual_hours": row.actual_hours, "difficulty": row.difficulty,
        "doc_url": row.doc_url, "remark": row.remark,
        "create_time": row.create_time.isoformat(timespec="seconds") if row.create_time else None,
        "update_time": row.update_time.isoformat(timespec="seconds") if row.update_time else None,
    }


def _plan_same(left: Dict[str, Any], right: Dict[str, Any]) -> bool:
    for field in _PLAN_AI_COMPARE_FIELDS:
        a, b = left.get(field), right.get(field)
        if field == "has_doc":
            if bool(a) != bool(b):
                return False
        elif field == "actual_hours":
            if (a is None) != (b is None) or (a is not None and abs(float(a) - float(b)) > 1e-9):
                return False
        elif ("" if a is None else str(a)) != ("" if b is None else str(b)):
            return False
    return True


def _plan_ai_int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _plan_ai_build_context(db: Session, kind: str, year: int, source_year: int, use_multi: bool) -> tuple:
    """Return exact model messages + a JSON-serialisable digest; no model call here."""
    if not (2000 <= year <= 2100):
        raise ValueError("计划年份必须在 2000–2100 之间")
    if kind == "advice":
        plans = db.query(BizPlan).filter(BizPlan.year == year).order_by(BizPlan.month, BizPlan.id).all()
        summary_lines = [
            f"年度计划共 {len(plans)} 项，完成 {len([p for p in plans if p.result == '完成'])} 项",
            "未完成：" + "、".join([p.title for p in plans if p.result not in ("完成", "放弃")][:8]),
        ]
        if use_multi:
            top_projects = (
                db.query(BizDaily.project, func.count(BizDaily.id))
                .filter(BizDaily.work_date >= date(year, 1, 1))
                .filter(work_record_clause(BizDaily))
                .group_by(BizDaily.project).order_by(func.count(BizDaily.id).desc()).limit(8).all()
            )
            summary_lines.append("项目记录数：" + "、".join([f"{p}({c})" for p, c in top_projects if p]))
            types = (
                db.query(BizDaily.work_type, func.count(BizDaily.id))
                .filter(BizDaily.work_date >= date(year, 1, 1))
                .filter(work_record_clause(BizDaily))
                .group_by(BizDaily.work_type).limit(8).all()
            )
            summary_lines.append("工作类型：" + "、".join([f"{t}({c})" for t, c in types if t]))
        prompt = (
            "请基于下面的真实工作数据，为下阶段提出 6 条具体可执行的计划建议。\n"
            + "\n".join(summary_lines)
            + "\n要求：只输出 JSON 数组，每项形如 "
            '{"title":"计划内容","category":"工作计划|学习计划|个人计划","month":1-12,'
            '"goal":"实现目标","reason":"建议理由"}，中文，不要 markdown。'
        )
        messages = [
            {"role": "system", "content": "你是严谨的工作规划助手，只输出 JSON 数组。"},
            {"role": "user", "content": prompt},
        ]
        digest = {"year": year, "planCount": len(plans),
                  "done": len([p for p in plans if p.result == "完成"]),
                  "summaryLines": summary_lines, "workRecords": None}
        warnings = ["这是计划建议的模型请求预览；确认后只生成草案，不会直接写入计划。"]
        return messages, digest, warnings

    # next-year generation: only read source year data; never mutate target here
    start = date(source_year, 1, 1)
    end = date(source_year, 12, 31)
    rows = (
        db.query(BizDaily)
        .filter(BizDaily.work_date >= start, BizDaily.work_date <= end)
        .filter(work_record_clause(BizDaily)).all()
    )
    projects: Dict[str, Dict[str, float]] = {}
    types: Dict[str, int] = {}
    for r in rows:
        if (r.content or "").strip() == "" and not (r.rest_type or ""):
            continue
        key = (r.project or "未分配").strip()
        b = projects.setdefault(key, {"hours": 0.0, "count": 0})
        b["hours"] += float(r.actual_hours or 0)
        b["count"] += 1
        t = (r.work_type or "未填写").strip()
        types[t] = types.get(t, 0) + 1
    top_projects = sorted(projects.items(), key=lambda x: -x[1]["hours"])[:12]
    plans = db.query(BizPlan).filter(BizPlan.year == source_year).order_by(BizPlan.month, BizPlan.id).all()
    done = [p for p in plans if (p.result or "") == "完成"]
    undone = [p for p in plans if (p.result or "") not in ("完成", "放弃")]
    dropped = [p for p in plans if (p.result or "") == "放弃"]
    digest = {
        "上一年度": source_year, "工作记录数": len(rows),
        "累计工时": round(sum(float(r.actual_hours or 0) for r in rows), 1),
        "项目投入": [{"项目": k, "工时": round(v["hours"], 1), "记录": int(v["count"])} for k, v in top_projects],
        "工作类型分布": sorted(types.items(), key=lambda x: -x[1])[:10],
        "计划总数": len(plans), "已完成": [p.title for p in done][:20],
        "未完成": [p.title for p in undone][:20], "已放弃": [p.title for p in dropped][:10],
    }
    prompt = (
        f"你是我的工作规划助手。下面是我 {source_year} 年的真实工作数据（JSON）。\n"
        f"请据此为 {year} 年制定一份年度计划，要求：\n"
        "1. 只输出 JSON 数组，不要 markdown、不要解释；\n"
        "2. 每项字段：month(1-12 整数)、category(工作计划/学习计划/个人计划)、"
        "title(计划内容，20 字以内)、node_estimate(时间节点，如 4周)、"
        "goal(实现目标，40 字以内)、difficulty(高/中/低)；\n"
        "3. 数量 12-16 条，按月份从 1 到 12 排列；\n"
        "4. 必须体现上一年投入最多的项目、未完成的计划（要延续）和明确的技术主线；\n"
        "5. 全部用中文，title 要具体可执行，不要空话。\n"
        "数据：" + json.dumps(digest, ensure_ascii=False)
    )
    messages = [
        {"role": "system", "content": "你是严谨的工作规划助手，只输出 JSON 数组。"},
        {"role": "user", "content": prompt},
    ]
    warnings = ["这是下一年度计划草案的模型请求预览；确认后只生成可选择的草案差异，不会覆盖该年份现有计划。"]
    return messages, digest, warnings


def _plan_ai_normalize(raw_items: Any, limit: int = 20) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    if not isinstance(raw_items, list):
        return out
    for it in raw_items:
        if not isinstance(it, dict):
            continue
        title = str(it.get("title") or it.get("计划内容") or "").strip()[:200]
        if not title:
            continue
        key = " ".join(title.split()).casefold()
        if key in seen:
            continue
        seen.add(key)
        month_raw = it.get("month")
        try:
            month = int(month_raw) if month_raw not in (None, "", 0) else None
        except (TypeError, ValueError):
            month = None
        if month is not None:
            month = min(max(month, 1), 12)
        category = str(it.get("category") or "工作计划").strip()[:30] or "工作计划"
        node = str(it.get("node_estimate") or "").strip()[:50] or None
        goal = str(it.get("goal") or "").strip()[:1000] or None
        difficulty = str(it.get("difficulty") or "").strip()[:20] or None
        reason = str(it.get("reason") or "").strip()[:500] or None
        out.append({"title": title, "category": category, "month": month,
                    "node_estimate": node, "goal": goal, "difficulty": difficulty,
                    "reason": reason, "source": "ai"})
        if len(out) >= limit:
            break
    return out


def _plan_ai_diff(items: List[Dict[str, Any]], existing: List[BizPlan]) -> List[Dict[str, Any]]:
    by_title: Dict[str, BizPlan] = {}
    for row in existing:
        by_title.setdefault(" ".join(str(row.title or "").split()).casefold(), row)
    out: List[Dict[str, Any]] = []
    for idx, it in enumerate(items):
        key = " ".join(str(it.get("title") or "").split()).casefold()
        row = by_title.get(key)
        changes = []
        if row is not None:
            for field in ("category", "month", "goal", "node_estimate", "difficulty"):
                old = getattr(row, field)
                new = it.get(field)
                if field == "month":
                    old_n = int(old) if old not in (None, 0) else None
                    new_n = int(new) if new not in (None, 0) else None
                    if old_n == new_n:
                        continue
                    changes.append({"field": field, "from": old_n, "to": new_n})
                else:
                    if ("" if old is None else str(old).strip()) == ("" if new is None else str(new).strip()):
                        continue
                    changes.append({"field": field, "from": old, "to": new})
            action = "update" if changes else "keep"
            out.append({**it, "key": f"i{idx}", "action": action, "existingId": row.id,
                        "changes": changes, "beforeTitle": row.title})
        else:
            out.append({**it, "key": f"i{idx}", "action": "new", "existingId": None,
                        "changes": [], "beforeTitle": None})
    return out


def _plan_ai_draft_dict(row: PlanAiDraft, include_before: bool = False) -> Dict[str, Any]:
    items = list(row.items_json or [])
    counts = {"new": 0, "update": 0, "keep": 0}
    for it in items:
        a = it.get("action")
        if a in counts:
            counts[a] += 1
    result = {
        "id": row.id, "kind": row.kind, "year": row.year, "sourceYear": row.source_year,
        "providerId": row.provider_id, "providerName": row.provider_name, "model": row.model,
        "status": row.status, "items": items, "counts": counts,
        "beforeCount": len(row.before_json or []), "warnings": list(row.warnings_json or []),
        "digest": row.digest_json or {}, "promptChars": row.prompt_chars,
        "usage": row.usage_json or {},
        "createdAt": row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else None,
        "appliedAt": row.applied_at.strftime("%Y-%m-%d %H:%M:%S") if row.applied_at else None,
        "undoneAt": row.undone_at.strftime("%Y-%m-%d %H:%M:%S") if row.undone_at else None,
    }
    if include_before:
        result["beforeSnapshot"] = list(row.before_json or [])
    return result


def _plan_ai_parse_json_list(text: str) -> List[Dict[str, Any]]:
    raw = (text or "").strip()
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        raise ValueError("模型没有返回 JSON 数组")
    data = json.loads(raw[start:end + 1])
    if not isinstance(data, list):
        raise ValueError("模型返回的不是 JSON 数组")
    return data


@router.post("/ai/preview", summary="预览年度计划 AI 将发送的完整提示词（不调用模型）",
             dependencies=[Depends(require_perm("work.plan.view"))])
def plan_ai_preview(body: Dict[str, Any], db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user)):
    kind = str(body.get("kind") or "generate").strip().lower()
    if kind not in _PLAN_AI_MODES:
        return fail_response(message="不支持的 AI 计划类型", code=4000)
    year = _plan_ai_int(body.get("year"), date.today().year + (1 if kind == "generate" else 0))
    source_year = _plan_ai_int(body.get("sourceYear"), year - 1)
    use_multi = bool(body.get("multiDim"))
    try:
        messages, digest, warnings = _plan_ai_build_context(db, kind, year, source_year, use_multi)
    except ValueError as exc:
        return fail_response(message=str(exc), code=4000)
    except Exception as exc:  # noqa: BLE001
        return fail_response(message=f"生成计划上下文失败：{exc}", code=5000)
    try:
        provider = resolve_provider(db, body.get("providerId"))
    except ProviderUnavailableError as exc:
        return fail_response(message=str(exc), code=4003)
    if provider is None:
        return fail_response(message="当前没有可用的模型服务商，请先到 AI 设置启用并配置服务商。", code=4002)
    model = str(body.get("model") or provider.model or "").strip()
    if not model or model not in provider_model_names(provider):
        return fail_response(message="所选模型不在当前可用的模型目录中，请刷新后重新选择。", code=4003)
    from app.api.v1.ai import _build_payload, _chat_params, _get_config
    cfg = _get_config(db)
    # The global chat default (512) truncates a JSON plan array mid-object; reserve enough room for the full answer.
    payload = _build_payload(cfg, provider, messages, {"temperature": 0.4 if kind == "advice" else 0.5}, False)
    payload["max_tokens"] = 2048 if kind == "advice" else 4096
    payload["model"] = model
    params = _chat_params(payload)
    mode = _PLAN_AI_MODES[kind]
    snapshot = {"schema": 1, "mode": mode, "kind": kind, "year": year,
                "sourceYear": source_year if kind == "generate" else year,
                "providerId": provider.id, "providerName": provider.name,
                "model": model, "messages": messages, "params": params,
                "digest": digest, "warnings": warnings}
    view = {
        "engine": "plan-ai", "kind": kind, "providerId": provider.id,
        "providerName": provider.name, "model": model,
        "messages": _plan_preview_messages(messages), "messageCount": len(messages),
        "totalChars": sum(len(str(m.get("content") or "")) for m in messages),
        "params": params, "allowedToolNames": [], "tools": [], "toolCount": 0,
        "limits": {"timeoutSeconds": 180},
        "warnings": warnings + ["确认后只生成草案，仍需你勾选并点击应用；应用前年度计划不变。"],
        "plan": {"kind": kind, "year": year, "sourceYear": source_year if kind == "generate" else year,
                 "planCount": digest.get("planCount", digest.get("计划总数", 0)),
                 "workRecords": digest.get("workRecords", digest.get("工作记录数"))},
    }
    return success_response(data=ai_prompt_preview.create_preview(db, current_user, mode, snapshot, view))


def _plan_preview_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for idx, m in enumerate(messages):
        role = str(m.get("role") or "")
        content = str(m.get("content") or "")
        label = "系统提示（最终合并文本）" if role == "system" else ("本次用户输入（含本次指令）" if idx == len(messages) - 1 else "历史消息")
        out.append({"index": idx + 1, "role": role, "label": label, "chars": len(content), "content": content})
    return out


@router.post("/ai/confirm", summary="确认计划提示词预览并生成可审核 AI 草案（不写年度计划）",
             dependencies=[Depends(require_perm("work.plan.view"))])
async def plan_ai_confirm(body: Dict[str, Any], db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    import time as _time
    from app.api.v1.ai import _upstream_chat
    try:
        preview_id = str(body.get("previewId") or "").strip()
        preview_hash = str(body.get("previewHash") or "").strip()
        # Both plan preview modes are one-shot. The frontend sends the mode it displayed.
        mode = str(body.get("mode") or "").strip()
        if mode not in ("plan_advice", "plan_generate"):
            return fail_response(message="缺少计划预览模式", code=4000)
        snapshot = ai_prompt_preview.consume_preview(db, current_user, preview_id, preview_hash, mode)
    except ai_prompt_preview.PreviewError as exc:
        return fail_response(message=exc.message, code=exc.code)
    kind = str(snapshot.get("kind") or mode.replace("plan_", ""))
    year = _plan_ai_int(snapshot.get("year"), date.today().year)
    source_year = _plan_ai_int(snapshot.get("sourceYear"), year - 1 if kind == "generate" else year)
    try:
        provider = resolve_provider(db, snapshot.get("providerId"))
    except ProviderUnavailableError as exc:
        return fail_response(message=str(exc), code=4003)
    if provider is None:
        return fail_response(message="所选模型服务商已不可用，请重新预览。", code=4003)
    model = str(snapshot.get("model") or "").strip()
    if not model or model not in provider_model_names(provider):
        return fail_response(message="所选模型已不在服务商可用清单中，请重新预览。", code=4003)
    payload = {"model": model, "messages": snapshot.get("messages") or [],
               "stream": False, **dict(snapshot.get("params") or {})}
    started = _time.perf_counter()
    try:
        text, usage = await _upstream_chat(provider, payload)
        raw_items = _plan_ai_parse_json_list(text)
    except Exception as exc:  # noqa: BLE001
        return fail_response(message=f"AI 生成计划失败：{exc.__class__.__name__}: {exc}", code=4001)
    latency_ms = int((_time.perf_counter() - started) * 1000)
    items = _plan_ai_normalize(raw_items, limit=20 if kind == "generate" else 10)
    if not items:
        return fail_response(message="AI 没有返回可用的计划条目，请重试。", code=4001)
    existing = db.query(BizPlan).filter(BizPlan.year == year).order_by(BizPlan.id).all()
    diffed = _plan_ai_diff(items, existing)
    draft = PlanAiDraft(user_id=current_user.id, kind=kind, year=year,
                        source_year=source_year if kind == "generate" else year,
                        provider_id=provider.id, provider_name=provider.name, model=model,
                        status="draft", items_json=diffed, before_json=[_plan_snapshot(p) for p in existing],
                        digest_json=dict(snapshot.get("digest") or {}), warnings_json=list(snapshot.get("warnings") or []),
                        prompt_chars=sum(len(str(m.get("content") or "")) for m in (snapshot.get("messages") or [])),
                        raw_excerpt=(text or "")[:2000], usage_json={**(usage or {}), "latencyMs": latency_ms})
    db.add(draft)
    try:
        from app.models.ai import AiUsage
        up = usage or {}
        db.add(AiUsage(user_id=current_user.id, provider_id=provider.id, provider_name=provider.name,
                       model=model, scene="plan", prompt_tokens=int(up.get("prompt_tokens") or up.get("promptTokens") or 0),
                       completion_tokens=int(up.get("completion_tokens") or up.get("completionTokens") or 0),
                       total_tokens=int(up.get("total_tokens") or up.get("totalTokens") or 0),
                       latency_ms=latency_ms, status="success"))
    except Exception:
        pass
    db.commit()
    db.refresh(draft)
    return success_response(data=_plan_ai_draft_dict(draft), message=f"已生成 {len(diffed)} 条草案（尚未写入年度计划）")


@router.get("/ai/drafts", summary="当前用户的年度计划 AI 草案列表",
            dependencies=[Depends(require_perm("work.plan.view"))])
def plan_ai_drafts(db: Session = Depends(get_db), limit: int = 20,
                   current_user: User = Depends(get_current_user)):
    limit = max(1, min(int(limit or 20), 50))
    rows = db.query(PlanAiDraft).filter(PlanAiDraft.user_id == current_user.id).order_by(PlanAiDraft.id.desc()).limit(limit).all()
    return success_response(data={"items": [_plan_ai_draft_dict(r) for r in rows]})


@router.get("/ai/drafts/{draft_id}", summary="AI 计划草案详情（含应用前快照）",
            dependencies=[Depends(require_perm("work.plan.view"))])
def plan_ai_draft_detail(draft_id: int, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    row = db.query(PlanAiDraft).filter(PlanAiDraft.id == draft_id, PlanAiDraft.user_id == current_user.id).first()
    if not row:
        return fail_response(message="草案不存在或无权查看", code=4004)
    return success_response(data=_plan_ai_draft_dict(row, include_before=True))


@router.post("/ai/drafts/{draft_id}/apply", summary="应用所选 AI 计划草案条目（仅所选，不覆盖整年）",
             dependencies=[Depends(require_perm("work.plan.create"))])
def plan_ai_draft_apply(draft_id: int, body: Dict[str, Any], db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    row = db.query(PlanAiDraft).filter(PlanAiDraft.id == draft_id, PlanAiDraft.user_id == current_user.id).first()
    if not row:
        return fail_response(message="草案不存在或无权操作", code=4004)
    if row.status != "draft":
        return fail_response(message="该草案已应用或已撤销，不能重复应用", code=4009)
    keys = [str(k) for k in (body.get("itemKeys") or [])]
    if not keys:
        return fail_response(message="请先勾选要应用的草稿条目", code=4000)
    chosen = [it for it in (row.items_json or []) if it.get("key") in set(keys)]
    actionable = [it for it in chosen if it.get("action") in ("new", "update")]
    if not actionable:
        return fail_response(message="所选条目均为保留项，没有可应用的变更", code=4000)
    created = []
    updated = []
    for it in actionable:
        if it.get("action") == "new":
            p = BizPlan(year=row.year, month=it.get("month"), category=it.get("category") or "工作计划",
                        title=it["title"], node_estimate=it.get("node_estimate"), has_doc=False,
                        goal=it.get("goal"), result="未开始", difficulty=it.get("difficulty"),
                        remark="AI 草案，经用户确认后应用")
            db.add(p)
            db.flush()
            created.append({"id": p.id, "after": _plan_snapshot(p)})
        elif it.get("action") == "update" and it.get("existingId"):
            p = db.query(BizPlan).filter(BizPlan.id == it["existingId"], BizPlan.year == row.year).first()
            if not p:
                db.rollback()
                return fail_response(message="草案对应的原计划已不存在，请重新生成预览。", code=4009)
            before = _plan_snapshot(p)
            for field in ("month", "category", "title", "node_estimate", "goal", "difficulty"):
                setattr(p, field, it.get(field))
            db.flush()
            updated.append({"id": p.id, "before": before, "after": _plan_snapshot(p)})
    row.applied_json = {"created": created, "updated": updated}
    row.status = "applied"
    row.applied_at = datetime.now()
    db.commit()
    db.refresh(row)
    return success_response(data={**_plan_ai_draft_dict(row), "applied": {"created": len(created), "updated": len(updated)}},
                            message=f"已应用：新增 {len(created)} 条，更新 {len(updated)} 条")


@router.post("/ai/drafts/{draft_id}/undo", summary="一键撤销最近应用的计划 AI 草案",
             dependencies=[Depends(require_perm("work.plan.update"))])
def plan_ai_draft_undo(draft_id: int, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    row = db.query(PlanAiDraft).filter(PlanAiDraft.id == draft_id, PlanAiDraft.user_id == current_user.id).first()
    if not row:
        return fail_response(message="草案不存在或无权操作", code=4004)
    if row.status != "applied":
        return fail_response(message="只有已应用且尚未撤销的草案可以撤销", code=4009)
    newer = (db.query(PlanAiDraft).filter(PlanAiDraft.user_id == current_user.id, PlanAiDraft.year == row.year,
                                          PlanAiDraft.status == "applied", PlanAiDraft.id > row.id).first())
    if newer:
        return fail_response(message="请先撤销更新的已应用草案，撤销必须按应用倒序进行。", code=4009)
    applied = row.applied_json or {}
    for c in applied.get("created", []):
        p = db.get(BizPlan, int(c["id"]))
        if not p or not _plan_same(_plan_snapshot(p), c.get("after") or {}):
            return fail_response(message="撤销已取消：AI 新建的计划被手动修改或删除，不能覆盖你的编辑。", code=4009)
    for u in applied.get("updated", []):
        p = db.get(BizPlan, int(u["id"]))
        if not p or not _plan_same(_plan_snapshot(p), u.get("after") or {}):
            return fail_response(message="撤销已取消：被 AI 修改的计划之后又被手动修改，不能覆盖你的编辑。", code=4009)
    removed = 0
    restored = 0
    for c in applied.get("created", []):
        p = db.get(BizPlan, int(c["id"]))
        if p:
            db.delete(p)
            removed += 1
    for u in applied.get("updated", []):
        p = db.get(BizPlan, int(u["id"]))
        before = u.get("before") or {}
        if p:
            for field in _PLAN_AI_FIELDS:
                val = before.get(field)
                if field == "month":
                    val = int(val) if val not in (None, 0) else None
                setattr(p, field, val)
            restored += 1
    row.status = "undone"
    row.undone_at = datetime.now()
    db.commit()
    db.refresh(row)
    return success_response(data={**_plan_ai_draft_dict(row), "restored": restored, "removed": removed},
                            message=f"已撤销：删除 {removed} 条新建计划，恢复 {restored} 条原标题/字段")
