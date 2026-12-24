"""R5 可信报告工作流：阶段定义、留痕持久化与确定性质量门。

本模块只放纯规则与持久化辅助；运行时调用仍由 octop_ppt 的驱动函数完成，
避免和 ai_runtime / octop_ppt 的既有导入链形成环。
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import threading
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.ai import AiReportStage, AiReportWorkflow
from app.core.database import SessionLocal

REPORT_STAGES: List[Tuple[str, str]] = [
    ("S0", "数据准备（冻结摘要、区间与提示词）"),
    ("S1", "用户确认提示词（一次性快照）"),
    ("S2", "模型编写结构化大纲"),
    ("S3", "按节撰写正文"),
    ("S4", "确定性检查与模型复核"),
    ("S5", "渲染交付文件"),
    ("S6", "归档产物并完成"),
]
STAGE_NAMES = dict(REPORT_STAGES)
STAGE_ORDER = [key for key, _ in REPORT_STAGES]
REPORT_MAX_MODEL_ROUNDS = 6
REPORT_MAX_TOOL_CALLS = 16
REPORT_STAGE_TIMEOUT_SECONDS = 300
REPORT_WORKFLOW_TIMEOUT_SECONDS = 1200
REPORT_STALE_SECONDS = 240
_TRACE_LOCK = threading.RLock()


def now_ts() -> float:
    return time.time()


def _epoch(value: Any) -> Optional[int]:
    if isinstance(value, datetime):
        return int(value.timestamp())
    if isinstance(value, (int, float)) and value:
        return int(value)
    return None


def quality_policy(report_kind: str) -> Dict[str, Any]:
    tables = {
        "weekly": (500, 5000),
        "monthly": (1200, 9000),
        "yearly": (1800, 12000),
        "述职": (1500, 9000),
    }
    lo, hi = tables.get(str(report_kind or ""), (800, 8000))
    return {
        "name": str(report_kind or "report"),
        "targetMin": lo,
        "targetMax": hi,
        "sectionsMin": 3,
        "sectionsMax": 6,
        "retryLimit": 2,
        "sourceRule": "每节必须引用冻结数据切片里的来源；缺失数据写「未提供」。",
    }


def stable_hash(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def request_snapshot_for_workflow(wf: Dict[str, Any]) -> Dict[str, Any]:
    """Return the exact confirmed request-time prompt snapshot plus stable hashes."""
    snapshot = (wf or {}).get("snapshot") or {}
    entry = snapshot.get("entry") or {}
    artifact = entry.get("artifact") or {}
    raw_messages = artifact.get("messages") or []
    messages: List[Dict[str, str]] = []
    for message in raw_messages:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if not isinstance(content, str):
            content = "" if content is None else str(content)
        messages.append({"role": str(message.get("role") or ""), "content": content})
    prompt = str(artifact.get("prompt") or "")
    data_md = str(artifact.get("dataMd") or "")
    return {
        "previewId": wf.get("previewId") or snapshot.get("previewId") or "",
        "previewHash": snapshot.get("previewHash") or "",
        "confirmedAt": snapshot.get("confirmedAt"),
        "ownerId": entry.get("ownerId"),
        "prompt": prompt,
        "dataMd": data_md,
        "messages": messages,
        "messageCount": len(messages),
        "totalChars": sum(len(item["content"]) for item in messages),
        "messagesHash": stable_hash(messages),
        "promptHash": stable_hash(prompt),
        "promptSha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "dataSha256": hashlib.sha256(data_md.encode("utf-8")).hexdigest(),
    }


def extract_json_object(text: str) -> Dict[str, Any]:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            raw = "\n".join(lines[1:-1]).strip()
    first, last = raw.find("{"), raw.rfind("}")
    if first < 0 or last <= first:
        raise ValueError("大纲不是 JSON 对象")
    try:
        obj = json.loads(raw[first:last + 1])
    except Exception as exc:  # noqa: BLE001
        raise ValueError("大纲 JSON 无法解析：" + str(exc)[:100]) from exc
    if not isinstance(obj, dict):
        raise ValueError("大纲 JSON 顶层必须是对象")
    return obj


def _clean_text(value: Any, limit: int = 500) -> str:
    return str(value or "").replace("\n", " ").strip()[:limit]


def _string_list(value: Any, limit: int = 14) -> List[str]:
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        items = value
    else:
        items = []
    out: List[str] = []
    for item in items:
        txt = _clean_text(item, 160)
        if txt and txt not in out:
            out.append(txt)
        if len(out) >= limit:
            break
    return out


def parse_outline(text: str, policy: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and normalise an outline; raise ValueError for retry."""
    obj = extract_json_object(text)
    raw = obj.get("sections")
    if not isinstance(raw, list):
        raise ValueError("大纲缺少 sections 数组")
    sections: List[Dict[str, Any]] = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        title = _clean_text(item.get("title") or item.get("heading"), 120).lstrip("#").strip()
        if not title:
            continue
        key = title.casefold()
        if key in seen:
            continue
        seen.add(key)
        target = item.get("targetChars") or item.get("target_chars") or 0
        try:
            target = int(target)
        except (TypeError, ValueError):
            target = 0
        if target <= 0:
            target = 450
        sections.append({
            "key": "s%d" % (len(sections) + 1),
            "title": title,
            "purpose": _clean_text(item.get("purpose") or item.get("goal"), 600),
            "targetChars": max(80, min(target, 1600)),
            "requiredData": _string_list(item.get("requiredData") or item.get("required_data")),
            "dataKeywords": _string_list(item.get("dataKeywords") or item.get("data_keywords")),
        })
    lo, hi = int(policy.get("sectionsMin") or 3), int(policy.get("sectionsMax") or 6)
    if len(sections) < lo:
        raise ValueError("大纲只给出 %d 节，至少需要 %d 节" % (len(sections), lo))
    if len(sections) > hi:
        raise ValueError("大纲给出 %d 节，超过 %d 节上限" % (len(sections), hi))
    total = sum(s["targetChars"] for s in sections)
    low, high = int(policy["targetMin"]), int(policy["targetMax"])
    if total < low:
        scale = low / max(1, total)
        for sec in sections:
            sec["targetChars"] = max(120, int(sec["targetChars"] * scale))
    elif total > high:
        scale = high / total
        for sec in sections:
            sec["targetChars"] = max(100, int(sec["targetChars"] * scale))
    title = _clean_text(obj.get("title"), 160)
    return {
        "title": title,
        "sections": sections,
        "targetChars": sum(s["targetChars"] for s in sections),
        "raw": obj,
    }


def _char_bigrams(text: str) -> set:
    compact = re.sub(r"\s+", "", str(text or "").lower())
    grams = {compact[i:i + 2] for i in range(max(0, len(compact) - 1))}
    grams.update(w.lower() for w in re.findall(r"[A-Za-z0-9_][A-Za-z0-9_.%-]{1,}", compact))
    return grams


def slice_data_for_section(data_md: str, section: Dict[str, Any]) -> Dict[str, Any]:
    """Select only relevant digest sections using outline vocabulary; never invent data."""
    full = str(data_md or "")
    parts = re.split(r"(?m)(?=^##\s+)", full)
    intro = parts[0].strip() if parts else ""
    blocks: List[Tuple[str, str]] = []
    for part in parts[1:]:
        head = part.splitlines()[0].lstrip("#").strip()
        blocks.append((head, part.strip()))
    blob = " ".join([str(section.get("title") or ""), str(section.get("purpose") or ""),
                     " ".join(section.get("requiredData") or []), " ".join(section.get("dataKeywords") or [])])
    wanted = _char_bigrams(blob)
    picked: List[Tuple[str, str]] = []
    for head, text in blocks:
        is_global = ("关键指标" in head) or ("核心指标" in head) or ("总览" in head)
        score = len(wanted & _char_bigrams(head + " " + text[:1800]))
        if is_global or score > 0:
            picked.append((head, text))
    if not picked and blocks:
        picked = blocks[:1]
    text_out = "\n\n".join([block for _, block in picked]).strip()
    if not text_out:
        text_out = intro[:2400].strip() or "（数据切评为空，未提供对应明细）"
    sources = [head for head, _ in picked if head]
    return {"text": text_out, "sources": sources, "chars": len(text_out), "blocks": len(picked)}


def build_outline_user_prompt(base_user: str, policy: Dict[str, Any]) -> str:
    return (
        str(base_user or "").strip()
        + "\n\n【阶段 S2 · 先输出报告大纲，不要写正文】\n"
        "你是报告编辑。请根据上面的原始要求与已冻结的工作数据摘要，先设计结构化大纲。\n"
        "只返回一个 JSON 对象，不要 Markdown 代码围栏、不要解释：\n"
        '{"title":"报告标题", "sections":[{"title":"章节标题","purpose":"这一章回答什么、写什么",'
        '"targetChars":450,"requiredData":["本章必须引用的数据指标或数据集名称"],'
        '"dataKeywords":["检索数据用关键词1","关键词2"]}]}\n'
        "硬规则：%s 到 %s 个章节；章节按顺序覆盖原要求的全部固定章节，不得漏项或重名；"
        "targetChars 为 150–1200 的整数，合计控制在 %s–%s 字；"
        "不要输出正文，不要在任何字段里编造数据。"
        "requiredData 只能列出冻结摘要里确实存在的指标、状态与数字；不得推测事项是否完成、进度百分比或因果，"
        "不得把已完成事项列为待办；摘要未列出的数据视为未提供，不要要求补齐。" % (
            policy["sectionsMin"], policy["sectionsMax"], policy["targetMin"], policy["targetMax"],
        )
    )


def _guard_from_system(system: str) -> str:
    text = str(system or "")
    for marker in ("\n\n【工作数据摘要（冻结预览）】", "\n\n【预览确认时冻结的工作数据摘要】"):
        if marker in text:
            return text.split(marker)[0].strip()
    return text.strip()


def build_section_messages(
    base_messages: List[Dict[str, str]], outline: Dict[str, Any], index: int,
    slice_info: Dict[str, Any], policy: Dict[str, Any],
) -> List[Dict[str, str]]:
    system = _guard_from_system((base_messages[0] or {}).get("content", ""))
    base_user = (base_messages[1] or {}).get("content", "") if len(base_messages) > 1 else ""
    sections = outline.get("sections") or []
    sec = sections[index]
    others = "\n".join("%d. %s — %s" % (i + 1, s["title"], s.get("purpose") or "") for i, s in enumerate(sections))
    user = (
        "【阶段 S3 · 报告分节撰写：第 %d / %d 节】\n"
        "报告标题：%s\n\n"
        "【报告大纲】\n%s\n\n"
        "【本节任务】\n标题：%s\n目的：%s\n目标字数：%s 字\n必用数据：%s\n\n"
        "【本节数据切片（仅此切片可用于写作，未列出的数据视为未提供）】\n%s\n\n"
        "【写作规则】\n"
        "- 只输出当前这一节的正文，不要写其他章节、不要输出总标题或解释。\n"
        "- 第一行用二级标题：## %s\n"
        "- 本节数据切片是唯一事实来源；大纲的 purpose / requiredData 只是编辑提示，若与切片冲突以切片为准，不得为满足大纲而编造状态、进度、因果或结论。\n"
        "- 只能使用本节数据切片、大纲与原始要求里出现的事实和数字，不得编造、不得估算；不得把已完成事项写成待办。\n"
        "- 数字优先直接引用切片原文；可用能从切片验证的四则运算（合计、差额、占比＝部分÷总量×100，例如 524.0 − 99.5 = 424.5，39.0 ÷ 1772.0 × 100%% ≈ 2.2%%），"
        "并写清口径、分子分母或算式。除法/占比必须按四舍五入保留合适位数并复核算式结果（如 182.0 ÷ 89.0 ≈ 2.04，不是 2.05；不能向上取整或只改数字不核算式）。数据未给出的指标（如逐项进度百分比）写「未提供」，不得自行推算。\n"
        "- 引用工作台账中的事项名、项目名、类型与状态时逐字照抄，不得改写、漏字、错字或增字；改写一处不得引入新的引文错误。\n"
        "- 不要复述其他章节的整段汇总或清单；只保留支持本节结论所需的事实和数字，避免同一组数字在多个章节反复出现。\n"
        "- 数据不足时明确写「未提供」，不能补造。不得留 TODO、TBD、待补充、占位符。\n"
        "- 面向读者陈述事实，不要出现「切片」「提示词」「大纲」「阶段」「模型」「工具」「我计算」「按口径核对」等制作过程用语，也不要解释你如何筛选数据或评审批次。\n"
        "- 正文自然分段；优先使用简洁的列表或短段。\n"
        "- 严禁空话或重复整段。\n\n"
        "【原始报告要求（仅供遵循）】\n%s\n\n"
        "【本阶段字数范围】合计目标 %s–%s 字。"
        % (index + 1, len(sections), outline.get("title") or "", others,
           sec["title"], sec.get("purpose") or "", sec.get("targetChars") or 450,
           "、".join(sec.get("requiredData") or []) or "仅使用本节数据切片",
           slice_info.get("text") or "", sec["title"], base_user[:3000],
           policy["targetMin"], policy["targetMax"])
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def build_review_messages(outline: Dict[str, Any], markdown: str, drafts: List[Dict[str, Any]],
                          policy: Dict[str, Any], source_data: str = "") -> List[Dict[str, str]]:
    sections_txt = "\n".join("%s. %s" % (d.get("title"), d.get("text") or "") for d in drafts)
    return [
        {"role": "system", "content": "你是资深报告质量审校，只输出严格 JSON，不做修改文。"},
        {"role": "user", "content": (
            "【阶段 S4 · 报告质量复核】\n请审校以下报告草稿，检查：缺章、空段、占位符、"
            "数字是否来自冻结数据、重复与冲突、是否覆盖每章目的。\n"
            "【判定边界】\n"
            "1. 下面【冻结数据】是唯一权威事实来源。大纲的 purpose / requiredData 只是编辑提示；若与冻结数据冲突，以冻结数据为准，不要要求作者按错误大纲补造。\n"
            "2. 数据未提供的指标（如逐项进度百分比）写「未提供」即可，不要因此判 blocker/major，也不要要求编造。\n"
            "3. 数字可直接来自冻结数据，或能由其中数字经四则运算验证（包括两个数简单加减乘除、合计、占比＝部分÷总量×100，可合理四舍五入，如 524.0 − 99.5 = 424.5，39.0 ÷ 1772.0 × 100%% ≈ 2.2%%）；不要把可验证的派生值判成造假，也不要要求删除。要复核算式与四舍五入后的结果：例如 182.0 ÷ 89.0 ≈ 2.04，写成 2.05 属于数字错误，判 major。引用的工作台账事项名/状态若与冻结原文不一致（错字、漏字、增字），属于事实错误，判 major 并要求逐字改回。\n"
            "4. 冻结数据里没有的状态、因果或完成度不得要求作者补写；把已完成事项列为待办属于 blocker/major。\n"
            "5. 写作风格、冗长、重复、内部措辞的意见默认 minor，除非造成事实错误或前后矛盾；只有事实/数字错误、缺章、空章节、硬性要求未达、未经授权编造状态或因果、把已完成当待办才判 major/blocker。不要因个人文风偏好让报告不通过。\n"
            "仅返回 JSON：{\"passed\":true|false,\"summary\":\"一句话\","
            "\"issues\":[{\"section\":\"章节标题\",\"severity\":\"blocker|major|minor\","
            "\"problem\":\"问题\",\"fix\":\"如何修\"}]}。\n"
            "没有 blocker/major 问题才可 passed=true；minor 可接受。\n\n"
            "【冻结数据（权威来源，优先于大纲）】\n%s\n\n"
            "【大纲】\n%s\n\n【报告草稿】\n%s\n\n【字数政策】%s–%s"
            % (source_data[:24000], json.dumps(outline, ensure_ascii=False), markdown[:12000],
               policy["targetMin"], policy["targetMax"])
        )},
    ]


def _strip_heading(text: str, title: str) -> str:
    body = str(text or "").strip()
    lines = body.splitlines()
    if lines and lines[0].lstrip().startswith("#") and title and title in lines[0]:
        body = "\n".join(lines[1:]).strip()
    return body


def _count_chars(text: str) -> int:
    return len(re.sub(r"\s+", "", str(text or "")))


def _number_value(token: str) -> Optional[Decimal]:
    """Normalize a numeric token so 07, 7 and 7.0 compare as the same value."""
    raw = str(token or "").strip().rstrip("%")
    if not raw:
        return None
    try:
        return Decimal(raw).normalize()
    except (InvalidOperation, ValueError):
        return None


def _number_text(value: Decimal) -> str:
    return format(value.normalize(), "f")


_FORMULA_RE = re.compile(r"(?<![\d.])(?:\d[\d,]*(?:\.\d+)?\s*%?\s*[+\-−*/×÷]\s*)+\d[\d,]*(?:\.\d+)?\s*%?\s*[=≈]\s*\d[\d,]*(?:\.\d+)?\s*%?")


def _eval_arithmetic_formula(expr: str) -> Optional[Decimal]:
    """Evaluate only an explicit numeric + - * / formula (no eval)."""
    src = str(expr or "").translate(str.maketrans({"×": "*", "÷": "/", "−": "-", "－": "-"}))
    src = re.sub(r"(?<=\d),(?=\d)", "", src)
    src = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", src)
    if not src or not re.fullmatch(r"[\d.+\-*/()\s]+", src):
        return None
    try:
        tree = ast.parse(src, mode="eval").body
    except SyntaxError:
        return None

    def walk(node: Any) -> Optional[Decimal]:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return Decimal(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            inner = walk(node.operand)
            return -inner if inner is not None else None
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
            return walk(node.operand)
        if isinstance(node, ast.BinOp):
            left, right = walk(node.left), walk(node.right)
            if left is None or right is None:
                return None
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div) and right != 0:
                return left / right
        return None

    return walk(tree)


def compose_report_markdown(outline: Dict[str, Any], drafts: List[Dict[str, Any]]) -> str:
    head = "# " + str(outline.get("title") or "AI 报告").strip()
    chunks = [head]
    for d in drafts:
        title = str(d.get("title") or "").strip()
        body = _strip_heading(d.get("text") or "", title)
        chunks.append("## " + title + "\n\n" + body)
    return "\n\n".join(chunks).strip()


def deterministic_checks(
    outline: Dict[str, Any], drafts: List[Dict[str, Any]], markdown: str,
    policy: Dict[str, Any], data_slices: List[Dict[str, Any]], base_user: str,
) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []

    def add(key: str, label: str, passed: bool, detail: str) -> None:
        checks.append({"key": key, "label": label, "passed": bool(passed), "detail": detail})

    secs = outline.get("sections") or []
    draft_titles = [str(d.get("title") or "").strip().casefold() for d in drafts]
    missing = [s["title"] for s in secs if s["title"].casefold() not in draft_titles]
    add("required_sections", "必需章节完整", not missing,
        "全部 %d 节均已成稿" % len(secs) if not missing else "缺少章节：" + "、".join(missing))
    empties = [d.get("title") for d in drafts if not _strip_heading(d.get("text") or "", str(d.get("title") or "")).strip()]
    add("nonempty_sections", "无空章节", not empties,
        "每节均有正文" if not empties else "空章节：" + "、".join(str(x) for x in empties))
    bad_ph = re.findall(r"\{[A-Za-z_][A-Za-z0-9_]*\}|TODO|TBD|待补充|待完善|待填写|占位符|XXX", markdown, flags=re.I)
    add("placeholders", "没有未填占位符", not bad_ph,
        "未发现 TODO/待补充/变量占位符" if not bad_ph else "发现占位符：" + "、".join(sorted(set(bad_ph))[:8]))
    chars = _count_chars(markdown)
    low, high = int(policy["targetMin"]), int(policy["targetMax"])
    in_range = low <= chars <= high
    add("word_target", "字数进入目标范围", in_range,
        "%d 字（目标 %d–%d）" % (chars, low, high)
        + ("" if in_range else ("，低于目标" if chars < low else "，超出目标，请压减到目标区间")))
    missing_sources = [d.get("title") for d in drafts if not (d.get("citations") or [])]
    add("source_citations", "每节引用数据来源", not missing_sources,
        "每节有来源标注" if not missing_sources else "未引来源：" + "、".join(str(x) for x in missing_sources))

    allowed_text = json.dumps(outline, ensure_ascii=False) + "\n" + str(base_user or "")
    allowed_text += "\n" + "\n".join(str(s.get("text") or "") for s in data_slices)
    allowed_nums = set(re.findall(r"\d+(?:\.\d+)?%?", allowed_text))
    allowed_values = {v for v in (_number_value(x) for x in allowed_nums) if v is not None}
    body_for_nums = "\n".join(
        line for line in markdown.splitlines() if not line.lstrip().startswith("#")
    )
    # Ordered-list markers are formatting, not claims about work data.
    body_for_nums = re.sub(r"(?m)^\s*\d{1,2}[.、)]\s+", "", body_for_nums)
    body_for_nums = re.sub(r"What|S[0-6]|[一二三四五六七八九十]+", "", body_for_nums)
    nums = re.findall(r"\d+(?:\.\d+)?%?", body_for_nums)
    derived_trace: Dict[str, str] = {}
    derived_values: Dict[Decimal, str] = {}
    allowed_list = sorted(allowed_values)
    for i, a in enumerate(allowed_list):
        for b in allowed_list[i:]:
            derived_values.setdefault(a + b, "%s + %s" % (_number_text(a), _number_text(b)))
            derived_values.setdefault(b - a, "%s - %s" % (_number_text(b), _number_text(a)))
    # Collect tokens not directly found.
    unresolved: Dict[Decimal, List[str]] = {}
    for token in nums:
        value = _number_value(token)
        if value is None or value in allowed_values:
            continue
        if value in derived_values:
            derived_trace.setdefault(token, derived_values[value])
            continue
        unresolved.setdefault(value, []).append(token)

    # Four-operation traceability for a quoted ratio/percentage/product.
    # A number is accepted only when the same sentence states a formula with
    # concrete operands (÷ or / for a ratio, × or * for a product) and the
    # rounded result equals the quoted token. A bare assertion such as
    # "占比为 99.9%" is not traceable, and arbitrary pairs elsewhere in the
    # data cannot validate a fabricated value.
    if unresolved:
        _segments = None

        def _contexts(token: str) -> str:
            nonlocal _segments
            if _segments is None:
                _segments = [x for x in re.split(r"(?<=[。；;！？!?])|\n+", body_for_nums) if x.strip()]
            return "\n".join(x for x in _segments if token in x)

        def _rounded_equal(candidate: Decimal, value: Decimal) -> bool:
            for quantum in (Decimal("1"), Decimal("0.1"), Decimal("0.01"), Decimal("0.001"), Decimal("0.0001")):
                try:
                    if candidate.quantize(quantum, rounding=ROUND_HALF_UP) == value:
                        return True
                except InvalidOperation:
                    pass
            return False

        def _equation_for(value: Decimal, texts: List[str]) -> Optional[str]:
            for tok in texts:
                ctx = _contexts(tok)
                if not ctx:
                    continue
                ctx_norm = re.sub(r"(?<=\d),(?=\d)", "", ctx)
                for mm in _FORMULA_RE.finditer(ctx_norm):
                    expr = mm.group(0)
                    left, right = re.split(r"[=≈]", expr, maxsplit=1)
                    computed = _eval_arithmetic_formula(left)
                    if computed is not None and _rounded_equal(computed, value):
                        return expr.strip()
            return None

        for value, texts in unresolved.items():
            equation = _equation_for(value, texts)
            if equation:
                # Credit every spelling of the same numeric value, not only the first.
                for tok in texts:
                    derived_trace.setdefault(tok, "算式 " + equation)
                continue
            for tok in texts:
                ctx = _contexts(tok)
                if not ctx:
                    continue
                ctx_values = {_number_value(x) for x in re.findall(r"\d+(?:\.\d+)?%?", ctx)}
                ctx_values = {x for x in ctx_values if x is not None and x > 0 and x != value}
                has_div = any(ch in ctx for ch in ("÷", "/", "／"))
                has_mul = any(ch in ctx for ch in ("×", "*", "✕"))
                # A percentage can be a rounded quotient of an allowed data value.
                # This accepts "255.0 小时相当于新增需求的 27.2%" and distribution
                # parentheticals such as "低 1583.0 小时（89.3%）" when the decoded quotient
                # matches the frozen data. The sentence still needs a concrete numerator;
                # a bare invented percentage has no candidate and is still rejected.
                has_ratio_word = any(word in ctx for word in ("占", "占比", "比例", "比重", "百分比", "百分率", "分母", "相当于"))
                has_times_word = "倍" in ctx
                allow_ratio_prose = bool(tok.endswith("%"))
                found = None
                best_err: Optional[Decimal] = None
                denominators = sorted({x for x in (ctx_values | allowed_values) if x > 0}) if tok.endswith("%") else sorted(ctx_values)
                for a in sorted(ctx_values, reverse=True):
                    for b in denominators:
                        candidates = []
                        if has_div or allow_ratio_prose or has_times_word:
                            q = a / b
                            if has_div:
                                candidates.append((q, "%s ÷ %s ≈ %s" % (_number_text(a), _number_text(b), _number_text(value))))
                            if has_div or allow_ratio_prose:
                                candidates.append((q * Decimal(100), "%s ÷ %s × 100 ≈ %s" % (_number_text(a), _number_text(b), _number_text(value))))
                            if has_times_word:
                                candidates.append((q, "%s ÷ %s ≈ %s 倍" % (_number_text(a), _number_text(b), _number_text(value))))
                        if has_mul:
                            candidates.append((a * b, "%s × %s ≈ %s" % (_number_text(a), _number_text(b), _number_text(value))))
                        for candidate, expr in candidates:
                            if _rounded_equal(candidate, value):
                                err = abs(candidate - value)
                                if best_err is None or err < best_err:
                                    best_err = err
                                    found = expr

                if found:
                    derived_trace.setdefault(tok, found)

    number_values = [token for token in nums if token not in derived_trace and _number_value(token) not in allowed_values]
    untraced = sorted(set(number_values), key=lambda x: float(_number_value(x) or 0))
    detail_ok = "正文数字均可在数据切片或大纲中直接找到"
    if derived_trace and not untraced:
        detail_ok += "；%d 个派生值经冻结数据四则运算核对（如 %s）" % (
            len(derived_trace), next(iter(derived_trace.values()), ""))

    add("numeric_traceability", "数字可追溯到冻结数据", not untraced,
        detail_ok if not untraced else "未找到来源的数字：" + "、".join(untraced[:10]))
    paras = [p.strip() for p in markdown.split("\n\n") if len(p.strip()) >= 80]
    dup = len(paras) - len(set(paras))
    add("duplicate_paragraphs", "无重复整段", dup == 0,
        "未发现重复段落" if not dup else "发现 %d 个重复段落" % dup)
    passed = all(c["passed"] for c in checks)
    issues: List[Dict[str, str]] = []
    for c in checks:
        if not c["passed"] and c["key"] != "numeric_traceability":
            issues.append({"section": "*", "severity": "major", "problem": c["detail"], "fix": c["label"]})
    if untraced:
        # Point numeric repairs at the sections that actually contain the token;
        # rewriting every good section on a global "*" hint degrades the report.
        by_section: Dict[str, List[str]] = {}
        for d in drafts:
            title = str(d.get("title") or "")
            found_tokens = [tok for tok in untraced if tok in str(d.get("text") or "")]
            if found_tokens:
                by_section[title] = found_tokens
        for title, found_tokens in by_section.items():
            issues.append({
                "section": title, "severity": "major",
                "problem": "本节含不能追溯到冻结数据的数字：" + "、".join(found_tokens[:8]),
                "fix": "只用冻结数据中能核对的数字；允许可复算的加减乘除，并写清算式或分母；除法/占比要按四舍五入重新核算（如 182.0 ÷ 89.0 ≈ 2.04，不是 2.05），不能只改数字不核算式；无法核对的数字删除，缺数据写「未提供」",
            })
        if not by_section:
            issues.append({"section": "*", "severity": "major", "problem": "正文含不能追溯到冻结数据的数字", "fix": "删除没有数据来源的数字"})
    return {"passed": passed, "checks": checks, "issues": issues, "chars": chars,
            "derivedNumbers": derived_trace, "checkedAt": int(now_ts())}


def review_result(text: str) -> Dict[str, Any]:
    obj = extract_json_object(text)
    passed = bool(obj.get("passed") is True)
    issues = []
    for item in obj.get("issues") or []:
        if not isinstance(item, dict):
            continue
        issues.append({
            "section": _clean_text(item.get("section"), 120),
            "severity": _clean_text(item.get("severity") or "major", 20),
            "problem": _clean_text(item.get("problem"), 500),
            "fix": _clean_text(item.get("fix"), 500),
        })
    major = [i for i in issues if i["severity"] in ("blocker", "major")]
    if major:
        passed = False
    return {"passed": passed, "summary": _clean_text(obj.get("summary"), 500), "issues": issues}


def repair_user_prompt(section: Dict[str, Any], previous: str, issues: List[Dict[str, Any]], slice_info: Dict[str, Any], policy: Dict[str, Any]) -> str:
    lines = "\n".join("- [%s] %s → %s" % (i.get("severity"), i.get("problem"), i.get("fix")) for i in issues)
    return (
        "上一轮这一节的草稿未通过质量检查。只重写这一节，不要输出其它章节或解释。\n"
        "章节：%s\n目标字数：%s\n\n【必须修复】\n%s\n\n"
        "【上一版草稿】\n%s\n\n【本节数据切片】\n%s\n\n"
        "第一行必须是：## %s。只使用给定数据，数字不得编造或估算，可用能从切片验证的四则运算并写明口径与算式；"
        "不得把已完成事项写成待办；数据缺失写「未提供」，不得留占位符，不得复述其他章节。引用台账事项名、项目名、状态时必须逐字照抄；只改被指出的问题，不要改写无关事实或引文，也要按算式复算四舍五入结果。"
        % (section["title"], section.get("targetChars") or 450, lines, previous[:8000],
           slice_info.get("text") or "", section["title"])
    )


# ---------------------------------------------------------------------------
# Persistent workflow and stage helpers (short, self-contained DB transactions)
# ---------------------------------------------------------------------------
def _db():
    return SessionLocal()


def _wf_by_task(db: Session, task_id: str) -> Optional[AiReportWorkflow]:
    return db.query(AiReportWorkflow).filter(AiReportWorkflow.task_id == str(task_id)).first()


def create_workflow(
    *, task_id: str, user_id: int, title: str, report_kind: str, fmt: str,
    preview_id: str, snapshot: Dict[str, Any],
) -> int:
    with _TRACE_LOCK:
        db = _db()
        try:
            row = AiReportWorkflow(
                task_id=str(task_id), user_id=int(user_id), title=str(title or "AI 报告")[:200],
                report_kind=str(report_kind or "monthly"), format=str(fmt or "md"),
                preview_id=str(preview_id or "") or None, status="running", stage_key="S0",
                stage_title=STAGE_NAMES["S0"], snapshot=snapshot, state={},
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            return int(row.id)
        finally:
            db.close()


def _stage_public(row: AiReportStage) -> Dict[str, Any]:
    return {
        "id": int(row.id), "taskId": row.task_id, "key": row.stage_key, "name": row.stage_name,
        "status": row.status, "attempt": int(row.attempt or 0),
        "startedAt": _epoch(row.started_at), "finishedAt": _epoch(row.finished_at),
        "durationMs": int(row.duration_ms or 0),
        "providerName": row.provider_name or "", "model": row.model or "",
        "inputSummary": row.input_summary or "", "inputRef": row.input_ref or {},
        "outputText": row.output_text or "", "outputJson": row.output_json or {},
        "error": row.error or "", "usage": row.usage or {}, "events": row.events or [],
        "createTime": _epoch(row.create_time), "updateTime": _epoch(row.update_time),
    }


def _workflow_public_row(db: Session, wf: AiReportWorkflow, *, check_interrupted: bool = True) -> Dict[str, Any]:
    """Serialize one workflow using the caller's session (shared by task and run detail)."""
    if check_interrupted and wf.status == "running":
        hb = _epoch(wf.heartbeat_at) or 0
        if hb and time.time() - hb > REPORT_STALE_SECONDS:
            wf.status = "interrupted"
            wf.error = "任务心跳超时（后端重启或线程退出），已完成阶段已保留，可重试"
            wf.finished_at = datetime.now()
            wf.heartbeat_at = datetime.now()
            db.commit()
    stages = db.query(AiReportStage).filter(AiReportStage.workflow_id == wf.id).all()
    order = {k: i for i, k in enumerate(STAGE_ORDER)}
    stages = sorted(stages, key=lambda s: (order.get(s.stage_key, 99), s.id))
    st = wf.status
    return {
        "id": wf.task_id, "taskId": wf.task_id, "userId": int(wf.user_id or 0),
        "conversationId": wf.conversation_id, "runId": wf.run_id, "previewId": wf.preview_id or "",
        "status": st, "retryable": st in ("failed", "interrupted"),
        "title": wf.title, "reportKind": wf.report_kind, "format": wf.format,
        "stageKey": wf.stage_key or "", "stageTitle": wf.stage_title or "",
        "attempts": int(wf.attempts or 1), "error": wf.error or "",
        "createdAt": _epoch(wf.create_time), "startedAt": _epoch(wf.started_at),
        "finishedAt": _epoch(wf.finished_at), "heartbeatAt": _epoch(wf.heartbeat_at),
        "snapshot": wf.snapshot or {}, "state": wf.state or {},
        "markdown": wf.markdown or "", "artifactId": wf.artifact_id, "docId": wf.doc_id,
        "stages": [_stage_public(s) for s in stages],
    }


def workflow_public(task_id: str, *, check_interrupted: bool = True) -> Optional[Dict[str, Any]]:
    with _TRACE_LOCK:
        db = _db()
        try:
            wf = _wf_by_task(db, task_id)
            if wf is None:
                return None
            return _workflow_public_row(db, wf, check_interrupted=check_interrupted)
        finally:
            db.close()


def workflow_public_by_run(db: Session, run_id: int, *, check_interrupted: bool = True) -> Optional[Dict[str, Any]]:
    """Return the same persisted workflow trace for the /ai/runs/{id} detail view."""
    wf = db.query(AiReportWorkflow).filter(AiReportWorkflow.run_id == int(run_id)).order_by(AiReportWorkflow.id.desc()).first()
    if wf is None:
        return None
    return _workflow_public_row(db, wf, check_interrupted=check_interrupted)


def list_workflows_for_user(user_id: int, *, is_admin: bool = False, limit: int = 100) -> List[Dict[str, Any]]:
    with _TRACE_LOCK:
        db = _db()
        try:
            q = db.query(AiReportWorkflow)
            if not is_admin:
                q = q.filter(AiReportWorkflow.user_id == int(user_id))
            q = q.order_by(AiReportWorkflow.create_time.desc()).limit(max(1, min(int(limit or 50), 200)))
            rows = q.all()
            return [{
                "id": r.task_id, "taskId": r.task_id, "title": r.title, "status": r.status,
                "reportKind": r.report_kind, "format": r.format, "stageKey": r.stage_key or "",
                "stageTitle": r.stage_title or "", "createdAt": _epoch(r.create_time),
                "finishedAt": _epoch(r.finished_at), "error": r.error or "",
                "retryable": r.status in ("failed", "interrupted"),
                "userId": r.user_id, "runId": r.run_id,
            } for r in rows]
        finally:
            db.close()


def workflow_get(task_id: str) -> Optional[Dict[str, Any]]:
    return workflow_public(task_id, check_interrupted=False)


def workflow_set(task_id: str, **fields: Any) -> None:
    with _TRACE_LOCK:
        db = _db()
        try:
            wf = _wf_by_task(db, task_id)
            if wf is None:
                return
            for key, value in fields.items():
                if hasattr(wf, key):
                    setattr(wf, key, value)
            wf.heartbeat_at = datetime.now()
            db.commit()
        finally:
            db.close()


def workflow_patch_state(task_id: str, patch: Dict[str, Any]) -> None:
    with _TRACE_LOCK:
        db = _db()
        try:
            wf = _wf_by_task(db, task_id)
            if wf is None:
                return
            state = dict(wf.state or {})
            state.update(patch)
            wf.state = state
            wf.heartbeat_at = datetime.now()
            db.commit()
        finally:
            db.close()


def workflow_finish(task_id: str, *, status: str, error: Optional[str] = None,
                    markdown: Optional[str] = None, artifact_id: Optional[int] = None,
                    doc_id: Optional[int] = None, stage_key: Optional[str] = None) -> None:
    with _TRACE_LOCK:
        db = _db()
        try:
            wf = _wf_by_task(db, task_id)
            if wf is None:
                return
            wf.status = status
            wf.error = (error or "")[:2000] or None
            if markdown is not None:
                wf.markdown = markdown
            if artifact_id is not None:
                wf.artifact_id = artifact_id
            if doc_id is not None:
                wf.doc_id = doc_id
            if stage_key:
                wf.stage_key = stage_key
                wf.stage_title = STAGE_NAMES.get(stage_key, wf.stage_title)
            wf.heartbeat_at = datetime.now()
            wf.finished_at = datetime.now()
            db.commit()
        finally:
            db.close()


def stage_begin(task_id: str, key: str, name: str, *, input_summary: str = "",
                input_ref: Optional[Dict[str, Any]] = None, provider_name: str = "",
                model: str = "") -> Dict[str, Any]:
    with _TRACE_LOCK:
        db = _db()
        try:
            wf = _wf_by_task(db, task_id)
            if wf is None:
                raise ValueError("报告工作流不存在")
            row = db.query(AiReportStage).filter(
                AiReportStage.workflow_id == wf.id, AiReportStage.stage_key == key).first()
            if row is None:
                row = AiReportStage(workflow_id=wf.id, task_id=task_id, stage_key=key,
                                    stage_name=name, status="pending", attempt=0, output_json={})
                db.add(row)
                db.flush()
            prior = list((row.output_json or {}).get("_priorAttempts") or [])
            if row.attempt and row.status not in ("pending", "skipped"):
                prior.append({"attempt": int(row.attempt), "status": row.status, "error": row.error or "",
                              "outputText": row.output_text or "", "usage": row.usage or {}})
            row.status = "running"
            row.attempt = int(row.attempt or 0) + 1
            row.started_at = datetime.now()
            row.finished_at = None
            row.duration_ms = 0
            row.provider_name = provider_name or row.provider_name
            row.model = model or row.model
            row.input_summary = input_summary or ""
            row.input_ref = input_ref or {}
            row.output_text = ""
            row.output_json = {"_priorAttempts": prior} if prior else {}
            row.error = None
            row.usage = {}
            row.events = []
            wf.stage_key = key
            wf.stage_title = name
            wf.heartbeat_at = datetime.now()
            db.commit()
            result = _stage_public(row)
            return result
        finally:
            db.close()


def stage_patch(task_id: str, key: str, *, output_text: Optional[str] = None,
                output_json: Optional[Dict[str, Any]] = None, usage: Optional[Dict[str, Any]] = None,
                duration_ms: Optional[int] = None, status: Optional[str] = None,
                error: Optional[str] = None, name: Optional[str] = None) -> None:
    with _TRACE_LOCK:
        db = _db()
        try:
            wf = _wf_by_task(db, task_id)
            if wf is None:
                return
            row = db.query(AiReportStage).filter(
                AiReportStage.workflow_id == wf.id, AiReportStage.stage_key == key).first()
            if row is None:
                return
            if name is not None:
                row.stage_name = name
            if output_text is not None:
                row.output_text = output_text
            if output_json is not None:
                merged = dict(output_json)
                prior = (row.output_json or {}).get("_priorAttempts") if isinstance(row.output_json, dict) else None
                if prior and "_priorAttempts" not in merged:
                    merged["_priorAttempts"] = prior
                row.output_json = merged
            if usage is not None:
                row.usage = usage
            if duration_ms is not None:
                row.duration_ms = int(duration_ms)
            if status is not None:
                row.status = status
                if status != "running":
                    row.finished_at = datetime.now()
            if error is not None:
                row.error = error[:2000] if error else None
            wf.heartbeat_at = datetime.now()
            wf.stage_key = key
            wf.stage_title = row.stage_name
            db.commit()
        finally:
            db.close()


def stage_event(task_id: str, key: str, kind: str, detail: str = "", **extra: Any) -> None:
    with _TRACE_LOCK:
        db = _db()
        try:
            wf = _wf_by_task(db, task_id)
            if wf is None:
                return
            row = db.query(AiReportStage).filter(
                AiReportStage.workflow_id == wf.id, AiReportStage.stage_key == key).first()
            if row is None:
                return
            ev = {"at": int(time.time() * 1000), "kind": str(kind), "detail": str(detail or "")}
            for k, v in extra.items():
                if v is not None:
                    ev[k] = v
            row.events = list(row.events or []) + [ev]
            wf.heartbeat_at = datetime.now()
            db.commit()
        finally:
            db.close()


def stage_finish(task_id: str, key: str, *, status: str = "ok",
                 output_text: Optional[str] = None, output_json: Optional[Dict[str, Any]] = None,
                 error: Optional[str] = None, usage: Optional[Dict[str, Any]] = None,
                 duration_ms: Optional[int] = None) -> None:
    stage_patch(task_id, key, output_text=output_text, output_json=output_json, usage=usage,
                duration_ms=duration_ms, status=status, error=error)


def mark_stage_skipped(task_id: str, key: str, detail: str = "此阶段在本次运行中未触发") -> None:
    with _TRACE_LOCK:
        db = _db()
        try:
            wf = _wf_by_task(db, task_id)
            if wf is None:
                return
            row = db.query(AiReportStage).filter(
                AiReportStage.workflow_id == wf.id, AiReportStage.stage_key == key).first()
            if row is None:
                row = AiReportStage(workflow_id=wf.id, task_id=task_id, stage_key=key,
                                    stage_name=STAGE_NAMES.get(key, key), attempt=0, status="skipped",
                                    input_summary=detail, output_json={})
                db.add(row)
            else:
                row.status = "skipped"
                row.input_summary = detail
                row.error = None
                row.finished_at = datetime.now()
            wf.heartbeat_at = datetime.now()
            db.commit()
        finally:
            db.close()


def reset_after_failed(task_id: str) -> None:
    """Resume: completed stages stay; failed/current and later stages become pending."""
    with _TRACE_LOCK:
        db = _db()
        try:
            wf = _wf_by_task(db, task_id)
            if wf is None:
                return
            failed_idx = STAGE_ORDER.index(wf.stage_key) if wf.stage_key in STAGE_ORDER else 0
            for row in db.query(AiReportStage).filter(AiReportStage.workflow_id == wf.id).all():
                if row.stage_key in STAGE_ORDER and STAGE_ORDER.index(row.stage_key) >= failed_idx:
                    row.status = "pending"
                    row.error = None
                    row.finished_at = None
            wf.status = "running"
            wf.error = None
            wf.finished_at = None
            wf.attempts = int(wf.attempts or 1) + 1
            wf.heartbeat_at = datetime.now()
            db.commit()
        finally:
            db.close()
