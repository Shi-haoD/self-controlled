"""PPT outline workflow gates (pure helpers, no database or network).

PPT reuses the persisted report workflow engine (S0-S6). These checks make
the outline stage fail closed: a model JSON that is empty, malformed, has
placeholder text, or cites a number absent from the frozen data must be
retried rather than silently replaced by a fabricated fallback outline.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional

PPT_STAGE_NAMES = {
    "S0": "数据准备（冻结数据与模板）",
    "S1": "用户确认提示词（一次性快照）",
    "S2": "模型生成 PPT 大纲",
    "S3": "逐页要点扩写（PPT 大纲直接成稿）",
    "S4": "确定性与内容检查",
    "S5": "渲染 PPTX 并校验",
    "S6": "归档产物并完成",
}
PPT_STAGE_ORDER = ["S0", "S1", "S2", "S3", "S4", "S5", "S6"]

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*%?")
_PLACEHOLDER_RE = re.compile(
    r"\{[A-Za-z_][A-Za-z0-9_]*\}|\b(?:TODO|TBD|FIXME)\b|待补充|待完善|待填写|待定|占位符|XXX",
    re.IGNORECASE,
)


def _numbers(text: str) -> set:
    return {m.group(0).replace(",", "") for m in _NUM_RE.finditer(str(text or ""))}


def allowed_numbers(ds_brief: Dict[str, Any], title: str = "") -> set:
    parts = [json.dumps(ds_brief or {}, ensure_ascii=False), str(title or "")]
    return _numbers("\n".join(parts))


def ppt_quality_checks(
    outline: List[Dict[str, Any]], ds_brief: Dict[str, Any], *, title: str = "",
    template_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return deterministic gates for a parsed slide outline."""
    checks: List[Dict[str, Any]] = []

    def add(key: str, label: str, passed: bool, detail: str) -> None:
        checks.append({"key": key, "label": label, "passed": bool(passed), "detail": detail})

    slides: List[Dict[str, Any]] = list(outline or [])
    add("slide_count", "至少有一页有标题的幻灯片", len(slides) > 0,
        "共 %d 页" % len(slides) if slides else "大纲为空或不是有效数组")
    bad_shape: List[str] = []
    empty: List[str] = []
    placeholder_hits: List[str] = []
    content_numbers: set = set()
    for i, slide in enumerate(slides, start=1):
        if not isinstance(slide, dict):
            bad_shape.append("第 %d 页不是对象" % i)
            continue
        st = str(slide.get("title") or "").strip()
        bullets = slide.get("bullets") if isinstance(slide.get("bullets"), list) else []
        good_bullets = [str(b).strip() for b in bullets if str(b).strip()]
        if not st:
            bad_shape.append("第 %d 页标题为空" % i)
        if not good_bullets:
            empty.append("第 %d 页无要点" % i)
        text = st + "\n" + "\n".join(good_bullets)
        placeholder_hits.extend(_PLACEHOLDER_RE.findall(text))
        content_numbers |= _numbers(text)
    add("slide_structure", "每页有标题和要点", not bad_shape and not empty,
        "逐页检查通过" if not bad_shape and not empty else "；".join((bad_shape + empty)[:8]))
    add("placeholders", "没有未填占位符", not placeholder_hits,
        "未发现 TODO/待补充/未填充变量" if not placeholder_hits else "发现占位符：" + "、".join(sorted(set(placeholder_hits))[:8]))
    allowed = allowed_numbers(ds_brief or {}, title)
    untraced = sorted(n for n in content_numbers if n not in allowed)
    add("numeric_traceability", "数字可追溯到冻结数据", not untraced,
        "大纲数字均可在数据摘要或报告标题中找到" if not untraced else "未找到来源的数字：" + "、".join(untraced[:12]))
    titles = [str(s.get("title") or "").strip().casefold() for s in slides if isinstance(s, dict) and str(s.get("title") or "").strip()]
    dup_titles = sorted({t for t in titles if titles.count(t) > 1})
    add("unique_slide_titles", "没有重复页标题", not dup_titles,
        "每页标题唯一" if not dup_titles else "重复标题：" + "、".join(dup_titles[:6]))
    if template_info:
        try:
            target = int(template_info.get("slideCount") or 0)
        except (TypeError, ValueError):
            target = 0
        if target:
            add("template_page_count", "页数不超过模板页数", len(slides) <= target,
                "大纲 %d 页，模板 %d 页" % (len(slides), target))
    issues = [{"section": "*", "severity": "major", "problem": c["detail"], "fix": c["label"]}
              for c in checks if not c["passed"]]
    return {"passed": all(c["passed"] for c in checks), "checks": checks, "issues": issues,
            "charCount": len(json.dumps(slides, ensure_ascii=False)), "checkedAt": int(time.time())}


def outline_text(outline: List[Dict[str, Any]]) -> str:
    """Render the accepted outline as slide Markdown for the workflow record."""
    parts: List[str] = []
    for i, slide in enumerate(outline or [], start=1):
        if not isinstance(slide, dict):
            continue
        parts.append("## %s" % (str(slide.get("title") or "未命名").strip()))
        for b in slide.get("bullets") or []:
            if str(b).strip():
                parts.append("- " + str(b).strip())
        if i < len(outline):
            parts.append("")
    return "\n".join(parts).strip()


def retry_feedback(outline: Any, issues: List[Dict[str, Any]]) -> str:
    reasons = "\n".join("- " + str(x.get("problem") or x.get("fix") or "") for x in (issues or [])[:12])
    prev = json.dumps(outline, ensure_ascii=False)[:5000] if outline else ""
    return ("上一轮 PPT 大纲未通过程序校验，请只输出修复后的完整 JSON 对象。"
            "该对象仅包含 slides 数组，每项必须有 title 字符串和 bullets 字符串数组；不要解释，不要代码围栏。\n"
            "必须修复：\n" + reasons + "\n\n上一轮大纲：\n" + prev)
