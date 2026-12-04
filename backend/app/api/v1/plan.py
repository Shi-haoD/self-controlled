"""年度计划：按年拆分导出（多 sheet）+ AI 分析建议"""

import io
import json
from datetime import date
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

        import httpx

        from app.models.ai import AiProvider

        messages = [
            {"role": "system", "content": "你是严谨的工作规划助手，只输出 JSON 数组。"},
            {"role": "user", "content": prompt},
        ]
        enabled = db.query(AiProvider).filter(AiProvider.enabled == 1).all()
        chain: List[Any] = []
        if body.get("providerId"):
            chain += [p for p in enabled if p.id == int(body["providerId"])]
        chain += [p for p in enabled if getattr(p, "is_default", 0) == 1]
        chain += [p for p in enabled if p not in chain]

        errors: List[str] = []
        text = ""
        for provider in chain:
            base = (provider.base_url or "").rstrip("/")
            urls = [base + "/v1/chat/completions", base + "/chat/completions"]
            payload = {
                "model": body.get("model") or provider.model or "qwen3-8b",
                "messages": messages,
                "temperature": 0.5,
                "max_tokens": 2500,
                "stream": False,
            }
            for url in urls:
                try:
                    async with httpx.AsyncClient(timeout=150) as client:
                        resp = await client.post(
                            url,
                            headers={
                                "Content-Type": "application/json",
                                "Authorization": f"Bearer {provider.api_key}",
                            },
                            json=payload,
                        )
                        if resp.status_code >= 400:
                            errors.append(f"{provider.name} HTTP {resp.status_code}")
                            if resp.status_code in (404, 405):
                                continue
                            break
                        data = resp.json()
                        text = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
                        if text.strip():
                            print(f"[plan-ai] 使用 {provider.name} / {payload['model']}")
                            break
                        errors.append(f"{provider.name} 返回空内容")
                        break
                except Exception as pe:  # noqa: BLE001
                    errors.append(f"{provider.name} {pe.__class__.__name__}")
                    continue
            if text and text.strip():
                break
        ai_error = "；".join([e for e in errors if e])[:300]
        if text:
            raw = (text or "").strip()
            start_i, end_i = raw.find("["), raw.rfind("]")
            if start_i >= 0 and end_i > start_i:
                data = json.loads(raw[start_i : end_i + 1])
                if isinstance(data, list):
                    items = [d for d in data if isinstance(d, dict) and d.get("title")]
                    by_ai = bool(items)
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
