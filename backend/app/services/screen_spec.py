"""自定义页面配置的校验、哈希、AI patch 白名单与 diff 工具。

这里不碰数据库；API 层在写入前和 AI apply 前都必须调用 validate_spec。
"""

import copy
import hashlib
import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

WIDGET_TYPES = frozenset({
    "bar", "line", "pie", "kpi", "table", "pivot", "progress", "filter",
    "text", "barStack", "barH", "area", "scatter", "gauge", "radar", "word",
    "funnel", "heatmap", "treemap", "sunburst", "ring", "liquid", "statGroup",
    "timeline", "image", "divider",
})

# AI 只允许改这些已知的展示/取数字段；其中不允许任何 html/style 或脚本字段。
WIDGET_FIELDS = frozenset({
    "id", "type", "title", "x", "y", "w", "h", "conn_id", "sql", "unit", "color",
    "fontSize", "limit", "dimIndex", "valIndex", "dim2Index", "pageSize",
    "dimField", "valField", "field", "fields", "columns", "timeField", "groupField",
    "valueField", "nameField", "table", "pivot", "heat", "filters", "echartsOption",
    "linkFilter", "linkedField", "hidden", "locked", "colorLocked", "textColor",
    "src", "target", "align", "titleSize", "jumpUrl", "filterControl", "filterDefault",
    "filterLabel", "filterOptionsSql", "filterParam", "backgroundColor", "borderColor",
    "borderRadius", "subtitle", "description", "max", "min", "precision", "suffix",
    "prefix", "showLegend", "showLabel", "legend", "series", "smooth", "areaStyle",
    "symbolSize", "url", "openMode", "label", "icon", "emptyText", "data", "options",
    "value", "width", "height", "showTitle",
})

SPEC_FIELDS = frozenset({
    "widgets", "theme", "themePreset", "background", "showGrid", "refreshSeconds",
    "params", "variant", "filters",
})

MAX_WIDGETS = 80
MAX_SPEC_BYTES = 512 * 1024
MAX_TEXT_CHARS = 20000
MAX_ECHARTS_CHARS = 30000
MAX_PATCH_OPS = 20
MAX_PATCH_ADDS = 8

_FORBIDDEN_SQL = re.compile(
    r"\b(insert|update|delete|drop|truncate|alter|create|grant|revoke|vacuum|call|do|copy|merge)\b",
    re.I,
)
_SAFE_SQL = re.compile(r"^\s*(select|with|show|describe|desc|explain)\b", re.I)
_DANGEROUS_UI = re.compile(
    r"<\s*/?\s*(script|iframe|object|embed|link|style)\b|javascript\s*:|on(?:error|load|click)\s*=",
    re.I,
)
_BAD_KEYS = frozenset({"__proto__", "constructor", "prototype"})


class SpecValidationError(ValueError):
    """可安全展示给用户的配置校验错误。"""


class AiResultError(ValueError):
    """模型返回的 JSON/patch 不符合约定。"""


def sql_policy_error(sql: Any) -> Optional[str]:
    """只读 SQL 的统一校验（不在这里连接数据库）。"""
    s = str(sql or "").strip()
    if not s:
        return "SQL 不能为空"
    if "\x00" in s:
        return "SQL 含有非法字符"
    while s.endswith(";"):
        s = s[:-1].rstrip()
    if ";" in s:
        return "一次只允许执行一条只读查询，不能包含多语句"
    if not _SAFE_SQL.match(s) or _FORBIDDEN_SQL.search(s):
        return "只允许执行只读查询（select / with / show / explain）"
    return None


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _walk_json(value: Any, path: str, errors: List[str], depth: int = 0) -> None:
    if depth > 12:
        errors.append(f"{path} 嵌套过深")
        return
    if value is None or isinstance(value, (bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            errors.append(f"{path} 必须是有限数值")
        return
    if isinstance(value, str):
        if len(value) > MAX_TEXT_CHARS:
            errors.append(f"{path} 文本超过 {MAX_TEXT_CHARS} 字符")
        if _DANGEROUS_UI.search(value):
            errors.append(f"{path} 不允许包含 HTML/脚本或内联事件")
        return
    if isinstance(value, list):
        if len(value) > 500:
            errors.append(f"{path} 列表过长")
            return
        for i, item in enumerate(value):
            _walk_json(item, f"{path}[{i}]", errors, depth + 1)
        return
    if isinstance(value, dict):
        if len(value) > 200:
            errors.append(f"{path} 字段过多")
            return
        for k, v in value.items():
            if not isinstance(k, str):
                errors.append(f"{path} 的字段名必须是字符串")
                continue
            if k.lower() in _BAD_KEYS:
                errors.append(f"{path} 含非法字段 {k}")
            _walk_json(v, f"{path}.{k}", errors, depth + 1)
        return
    errors.append(f"{path} 含非 JSON 值")


def validate_spec(spec: Any, *, strict: bool = False) -> List[str]:
    """返回错误列表；空列表代表通过。strict=true 用于 AI 新增/修改的字段白名单。"""
    errors: List[str] = []
    if not isinstance(spec, dict):
        return ["页面配置必须是 JSON 对象"]
    if strict:
        unknown_top = sorted(set(spec) - SPEC_FIELDS)
        if unknown_top:
            errors.append("不支持的页面字段：" + ", ".join(unknown_top[:8]))
    try:
        raw = json.dumps(spec, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        return ["页面配置必须是可序列化的 JSON"]
    if len(raw.encode("utf-8")) > MAX_SPEC_BYTES:
        errors.append(f"页面配置超过 {MAX_SPEC_BYTES // 1024}KB 上限")
    widgets = spec.get("widgets", [])
    if widgets is None:
        widgets = []
    if not isinstance(widgets, list):
        errors.append("spec.widgets 必须是数组")
        return errors
    if len(widgets) > MAX_WIDGETS:
        errors.append(f"组件数量不能超过 {MAX_WIDGETS}")
    seen = set()
    for i, w in enumerate(widgets):
        p = f"第 {i + 1} 个组件"
        if not isinstance(w, dict):
            errors.append(f"{p}必须是对象")
            continue
        wid = w.get("id")
        if not (isinstance(wid, str) or (isinstance(wid, int) and not isinstance(wid, bool))):
            errors.append(f"{p}缺少有效 id")
        elif not str(wid).strip():
            errors.append(f"{p}的 id 不能为空")
        elif len(str(wid)) > 80:
            errors.append(f"{p}的 id 过长")
        elif str(wid) in seen:
            errors.append(f"组件 id 重复：{wid}")
        else:
            seen.add(str(wid))
        wtype = w.get("type")
        if wtype not in WIDGET_TYPES:
            errors.append(f"{p}的 type 不支持：{wtype!r}")
        if "title" in w and w.get("title") is not None:
            if not isinstance(w.get("title"), str):
                errors.append(f"{p}的 title 必须是字符串")
            elif len(w["title"]) > 200:
                errors.append(f"{p}的 title 不能超过 200 字")
        if strict:
            unknown = sorted(set(w) - WIDGET_FIELDS)
            if unknown:
                errors.append(f"{p}含未授权字段：" + ", ".join(unknown[:8]))
            for req in ("title", "x", "y", "w", "h"):
                if req not in w:
                    errors.append(f"{p}缺少 {req}")
        for key, lo, hi in (("x", -20000, 20000), ("y", -20000, 20000), ("w", 1, 20000), ("h", 1, 20000)):
            if key in w:
                if not _is_num(w[key]):
                    errors.append(f"{p}的 {key} 必须是有限数字")
                elif not (lo <= float(w[key]) <= hi):
                    errors.append(f"{p}的 {key} 超出允许范围")
        for key in ("fontSize", "titleSize", "pageSize", "dimIndex", "valIndex", "dim2Index", "limit"):
            if key in w and w[key] is not None:
                if not _is_num(w[key]) or float(w[key]) < 0:
                    errors.append(f"{p}的 {key} 必须是非负有限数字")
        if w.get("conn_id") not in (None, ""):
            try:
                int(w.get("conn_id"))
            except (TypeError, ValueError):
                errors.append(f"{p}的 conn_id 不合法")
        sql = w.get("sql")
        if sql not in (None, ""):
            if not isinstance(sql, str):
                errors.append(f"{p}的 sql 必须是字符串")
            elif len(sql) > MAX_TEXT_CHARS:
                errors.append(f"{p}的 SQL 过长")
            else:
                msg = sql_policy_error(sql)
                if msg:
                    errors.append(f"{p}：{msg}")
        opt = w.get("echartsOption")
        if isinstance(opt, str) and len(opt) > MAX_ECHARTS_CHARS:
            errors.append(f"{p}的 echartsOption 超过 {MAX_ECHARTS_CHARS} 字符")
        _walk_json(w, p, errors)
    if "theme" in spec and spec["theme"] not in ("dark", "light"):
        errors.append("spec.theme 只能是 dark 或 light")
    if "refreshSeconds" in spec and spec["refreshSeconds"] is not None:
        if not _is_num(spec["refreshSeconds"]) or float(spec["refreshSeconds"]) < 0:
            errors.append("refreshSeconds 必须是非负有限数字")
    if "params" in spec and spec["params"] is not None:
        if not isinstance(spec["params"], list):
            errors.append("spec.params 必须是数组")
        elif len(spec["params"]) > 30:
            errors.append("spec.params 数量不能超过 30")
    if "showGrid" in spec and not isinstance(spec["showGrid"], bool):
        errors.append("spec.showGrid 必须是布尔值")
    _walk_json(spec, "spec", errors)
    # 去重但保留顺序，便于前端直接展示前几条
    out: List[str] = []
    for e in errors:
        if e not in out:
            out.append(e)
    return out


def ensure_valid_spec(spec: Any, *, strict: bool = False) -> None:
    errors = validate_spec(spec, strict=strict)
    if errors:
        raise SpecValidationError("；".join(errors[:4]))


def spec_hash(spec: Any) -> str:
    raw = json.dumps(spec or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _bright(value: Any, limit: int = 160) -> Any:
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    try:
        s = json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(value)[:limit]
    return value if len(s) <= limit else s[:limit] + "…"


def diff_specs(before: Any, after: Any) -> List[Dict[str, Any]]:
    """组件级 diff。changes 是 [{field,before,after}]，值只为展示而截断。"""
    old_widgets = before.get("widgets") if isinstance(before, dict) else []
    new_widgets = after.get("widgets") if isinstance(after, dict) else []
    old_widgets = old_widgets if isinstance(old_widgets, list) else []
    new_widgets = new_widgets if isinstance(new_widgets, list) else []
    old = {str(w.get("id")): w for w in old_widgets if isinstance(w, dict)}
    new = {str(w.get("id")): w for w in new_widgets if isinstance(w, dict)}
    diff: List[Dict[str, Any]] = []
    for wid, w in old.items():
        if wid not in new:
            diff.append({"widgetId": wid, "title": w.get("title") or wid, "action": "remove", "changes": []})
        elif w != new[wid]:
            nw = new[wid]
            fields = sorted(set(w) | set(nw))
            changes = [{"field": f, "before": _bright(w.get(f)), "after": _bright(nw.get(f))} for f in fields if w.get(f) != nw.get(f)]
            diff.append({"widgetId": wid, "title": nw.get("title") or wid, "action": "update", "changes": changes})
    for wid, w in new.items():
        if wid not in old:
            diff.append({"widgetId": wid, "title": w.get("title") or wid, "action": "add", "changes": []})
    return diff


def diff_meta(before_name: str, before_remark: str, after_name: str, after_remark: str) -> List[Dict[str, Any]]:
    out = []
    if (before_name or "") != (after_name or ""):
        out.append({"field": "name", "before": before_name or "", "after": after_name or ""})
    if (before_remark or "") != (after_remark or ""):
        out.append({"field": "remark", "before": before_remark or "", "after": after_remark or ""})
    return out


def parse_ai_result(text: Any) -> Dict[str, Any]:
    """严格解析模型文本中的 JSON（允许一层 ```json 代码围栏）。"""
    if not isinstance(text, str) or not text.strip():
        raise AiResultError("AI 没有返回内容")
    s = text.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].strip().lower() in ("```", "```json"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise AiResultError("AI 返回的不是 JSON 对象")
    try:
        data = json.loads(s[start:end + 1])
    except (ValueError, TypeError):
        raise AiResultError("AI 返回了非法 JSON，请重试")
    if not isinstance(data, dict):
        raise AiResultError("AI 返回的必须是 JSON 对象")
    extra = set(data) - {"summary", "name", "remark", "patch"}
    if extra:
        raise AiResultError("AI 返回了未约定的字段：" + ", ".join(sorted(extra)[:5]))
    patch = data.get("patch")
    if not isinstance(patch, list):
        raise AiResultError("AI 返回缺少 patch 数组")
    if len(patch) > MAX_PATCH_OPS:
        raise AiResultError(f"AI 一次最多修改 {MAX_PATCH_OPS} 个组件")
    for i, op in enumerate(patch):
        if not isinstance(op, dict):
            raise AiResultError(f"patch[{i}] 必须是对象")
        if op.get("op") not in ("add", "update", "remove"):
            raise AiResultError(f"patch[{i}].op 只能是 add/update/remove")
        allowed = {"op", "widgetId", "widget"}
        if set(op) - allowed:
            raise AiResultError(f"patch[{i}] 含未授权字段")
        if op["op"] in ("update", "remove") and op.get("widgetId") in (None, ""):
            raise AiResultError(f"patch[{i}] 缺少 widgetId")
        if op["op"] in ("add", "update") and not isinstance(op.get("widget"), dict):
            raise AiResultError(f"patch[{i}] 缺少 widget 对象")
        if op["op"] == "remove" and "widget" in op:
            raise AiResultError(f"patch[{i}] remove 不能携带 widget")
    summary = data.get("summary") or "AI 调整页面配置"
    if not isinstance(summary, str):
        raise AiResultError("summary 必须是字符串")
    if len(summary) > 1000:
        raise AiResultError("summary 过长")
    if data.get("name") is not None and not isinstance(data.get("name"), str):
        raise AiResultError("name 必须是字符串")
    if data.get("remark") is not None and not isinstance(data.get("remark"), str):
        raise AiResultError("remark 必须是字符串")
    return {"summary": summary.strip()[:1000], "name": data.get("name"), "remark": data.get("remark"), "patch": patch}


def apply_ai_patch(spec: Any, name: str, remark: Optional[str], result: Dict[str, Any]) -> Tuple[str, Optional[str], Dict[str, Any]]:
    """按白名单执行受控 patch 并返回 candidate（不写数据库）。"""
    if not isinstance(spec, dict):
        raise SpecValidationError("当前页面配置格式不合法，无法调整")
    cand = copy.deepcopy(spec)
    widgets = list(cand.get("widgets") or [])
    adds = 0
    for i, op in enumerate(result.get("patch") or []):
        kind = op.get("op")
        if kind == "add":
            w = copy.deepcopy(op.get("widget") or {})
            adds += 1
            if adds > MAX_PATCH_ADDS:
                raise SpecValidationError(f"AI 一次最多新增 {MAX_PATCH_ADDS} 个组件")
            if len(widgets) >= MAX_WIDGETS:
                raise SpecValidationError(f"组件数量不能超过 {MAX_WIDGETS}")
            unknown = sorted(set(w) - WIDGET_FIELDS)
            if unknown:
                raise SpecValidationError("模型尝试写入未授权字段：" + ", ".join(unknown[:6]))
            wid = op.get("widgetId") or w.get("id")
            if wid in (None, ""):
                wid = "ai_" + uuid4().hex[:8]
            if w.get("id") not in (None, "") and str(w["id"]) != str(wid):
                raise SpecValidationError("新增组件的 id 与 widgetId 不一致")
            w["id"] = str(wid)
            widgets.append(w)
        elif kind == "update":
            wid = str(op.get("widgetId"))
            idx = next((j for j, x in enumerate(widgets) if str(x.get("id")) == wid), -1)
            if idx < 0:
                raise SpecValidationError(f"找不到要修改的组件：{wid}")
            partial = op.get("widget") or {}
            unknown = sorted(set(partial) - WIDGET_FIELDS)
            if unknown:
                raise SpecValidationError("模型尝试修改未授权字段：" + ", ".join(unknown[:6]))
            if "id" in partial and str(partial["id"]) != wid:
                raise SpecValidationError("不允许修改组件 id")
            merged = dict(widgets[idx])
            merged.update(copy.deepcopy(partial))
            merged["id"] = widgets[idx].get("id")
            widgets[idx] = merged
        elif kind == "remove":
            wid = str(op.get("widgetId"))
            idx = next((j for j, x in enumerate(widgets) if str(x.get("id")) == wid), -1)
            if idx < 0:
                raise SpecValidationError(f"找不到要删除的组件：{wid}")
            widgets.pop(idx)
        else:
            raise SpecValidationError(f"不支持的 patch 操作：{kind}")
    cand["widgets"] = widgets
    new_name = result.get("name")
    new_name = name if new_name is None else str(new_name).strip()
    if not new_name:
        raise SpecValidationError("页面名称不能为空")
    if len(new_name) > 100:
        raise SpecValidationError("页面名称不能超过 100 字")
    new_remark = remark if result.get("remark") is None else result.get("remark")
    if new_remark is not None and len(str(new_remark)) > 2000:
        raise SpecValidationError("备注不能超过 2000 字")
    ensure_valid_spec(cand)
    return new_name, new_remark, cand


def spec_is_empty(spec: Any) -> bool:
    return not (isinstance(spec, dict) and (spec.get("widgets") or []))
