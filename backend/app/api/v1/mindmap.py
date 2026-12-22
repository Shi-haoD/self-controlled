"""思维导图：AI 生成（基于真实数据）"""

import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import require_perm
from app.models.biz import BizDaily, BizMindmap, BizPlan, BizProject
from app.models.user import User
from app.services.ai_provider_catalog import ProviderUnavailableError
from app.utils.response import fail_response, success_response

router = APIRouter()


def _fmt_hours(v: float) -> str:
    return f"{round(v, 1)}h"


def build_project_tree(db: Session, year: Optional[int] = None) -> Dict[str, Any]:
    """按项目聚合工时，生成导图数据"""
    year = year or date.today().year
    rows = db.query(BizDaily).filter(BizDaily.work_date >= date(year, 1, 1)).all()
    bucket: Dict[str, Dict[str, float]] = {}
    for r in rows:
        pj = (r.project or "未分配项目").strip() or "未分配项目"
        b = bucket.setdefault(pj, {"hours": 0.0, "count": 0, "rest": 0.0})
        b["hours"] += float(r.actual_hours or 0)
        b["rest"] += float(r.rest_hours or 0)
        b["count"] += 1

    top = sorted(bucket.items(), key=lambda kv: -kv[1]["hours"])[:12]
    children = []
    for name, v in top:
        children.append(
            {
                "id": f"p-{abs(hash(name)) % 10**8}",
                "topic": f"{name}（{_fmt_hours(v['hours'])}）",
                "expanded": False,
                "children": [
                    {"id": f"{abs(hash(name)) % 10**8}-a", "topic": f"工时 {_fmt_hours(v['hours'])}"},
                    {"id": f"{abs(hash(name)) % 10**8}-b", "topic": f"记录 {int(v['count'])} 条"},
                    {"id": f"{abs(hash(name)) % 10**8}-c", "topic": f"休息 {_fmt_hours(v['rest'])}"},
                ],
            }
        )

    total = sum(v["hours"] for _, v in top)
    return {
        "nodeData": {
            "id": "root",
            "topic": f"{year} 年项目工时分布（合计 {_fmt_hours(total)}）",
            "root": True,
            "children": children,
        },
    }


def build_year_tree(db: Session, year: Optional[int] = None) -> Dict[str, Any]:
    """按月份聚合"""
    year = year or date.today().year
    rows = db.query(BizDaily).filter(BizDaily.work_date >= date(year, 1, 1)).all()
    months: Dict[str, Dict[str, float]] = {}
    for r in rows:
        if not r.work_date:
            continue
        m = r.work_date.strftime("%m 月")
        b = months.setdefault(m, {"hours": 0.0, "count": 0})
        b["hours"] += float(r.actual_hours or 0)
        b["count"] += 1

    children = []
    for m in sorted(months.keys()):
        v = months[m]
        children.append(
            {
                "id": f"m-{m}",
                "topic": f"{m} · {_fmt_hours(v['hours'])}",
                "children": [{"id": f"m-{m}-c", "topic": f"{int(v['count'])} 条记录"}],
            }
        )

    plans = db.query(BizPlan).filter(BizPlan.year == year).limit(12).all()
    if plans:
        children.append(
            {
                "id": "plans",
                "topic": f"{year} 年度计划（{len(plans)} 项）",
                "children": [
                    {"id": f"plan-{p.id}", "topic": f"{p.title}（{p.result or '进行中'}）"} for p in plans
                ],
            }
        )

    return {
        "nodeData": {
            "id": "root",
            "topic": f"{year} 年度工作全景",
            "root": True,
            "children": children,
        },
    }


@router.get(
    "/data",
    summary="基于真实数据生成导图",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def mindmap_data(
    kind: str = "project",
    year: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if kind == "year":
        return success_response(data=build_year_tree(db, year))
    return success_response(data=build_project_tree(db, year))


@router.post(
    "/ai",
    summary="AI 生成思维导图",
    dependencies=[Depends(require_perm("report.ai.view"))],
)
async def mindmap_ai(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """根据主题 + 真实数据，让 AI 输出一级/二级节点"""
    topic = (body.get("topic") or "").strip()
    kind = body.get("kind") or "project"
    year = body.get("year") or date.today().year

    # 先取真实数据做上下文
    if kind == "year":
        base = build_year_tree(db, year)
    else:
        base = build_project_tree(db, year)
    seed_children = base["nodeData"].get("children", [])
    context_lines = [c["topic"] for c in seed_children][:12]

    prompt = (
        "你是工作汇报助手。请基于下面的真实工作数据，生成一张思维导图。\n"
        f"主题：{topic or '年度工作总结'}\n"
        f"数据来源（项目/月份及其工时）：{'; '.join(context_lines)}\n\n"
        "要求：\n"
        "1. 只输出 JSON，不要任何解释、不要 markdown 代码块\n"
        '2. 结构：{"topic":"中心主题","children":[{"topic":"一级","children":[{"topic":"二级"}]}]}\n'
        "3. 一级节点 4-6 个，每个一级节点下 2-4 个二级节点\n"
        "4. 内容要具体，能体现数据（把工时/项目名写进去）\n"
        "5. 全部用中文"
    )

    ai_text = ""
    try:
        from app.api.v1.ai import _build_payload, _get_config, _pick_provider, _upstream_chat

        provider = _pick_provider(db, body.get("providerId"))
        if provider:
            cfg = _get_config(db)
            messages = [
                {"role": "system", "content": "你是资深的工作总结与知识整理助手，只输出 JSON。"},
                {"role": "user", "content": prompt},
            ]
            payload = _build_payload(cfg, provider, messages, {"temperature": 0.3}, False)
            payload["model"] = body.get("model") or provider.model
            text, _usage = await _upstream_chat(provider, payload)
            ai_text = text or ""
    except ProviderUnavailableError as e:
        return fail_response(message=str(e), code=4003)
    except Exception as e:  # noqa: BLE001
        ai_text = ""
        print("AI 生成失败，退回本地数据：", e)

    tree = None
    if ai_text:
        raw = ai_text.strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.lower().startswith("json"):
                raw = raw[4:]
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            try:
                tree = json.loads(raw[start : end + 1])
            except Exception:
                tree = None

    if not tree:
        # AI 不可用时，用真实数据兜底
        tree = {"topic": topic or f"{year} 年度工作总结", "children": seed_children}

    def to_node(node: Dict[str, Any], idx: str) -> Dict[str, Any]:
        kids = node.get("children") or []
        return {
            "id": f"n-{idx}",
            "topic": str(node.get("topic") or node.get("name") or "节点")[:60],
            "expanded": True,
            "children": [to_node(c, f"{idx}-{i}") for i, c in enumerate(kids)],
        }

    root_child = to_node(tree, "0")
    data = {
        "nodeData": {
            "id": "root",
            "topic": root_child["topic"],
            "root": True,
            "children": root_child["children"],
        }
    }
    return success_response(data={"data": data, "byAI": bool(ai_text)}, message="已生成")
