"""AI Lab service: admin-only local inference experiments, datasets and blocked-safe training drafts."""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from app.models.ai_lab import (
    AiLabAdapter,
    AiLabComparison,
    AiLabDataset,
    AiLabDatasetVersion,
    AiLabGatewaySnapshot,
    AiLabPreset,
    AiLabRun,
    AiLabTrainingJob,
    AiLabTrainingRecipe,
)

MAX_PROMPT_CHARS = 24000
MAX_DATASET_CHARS = 1_000_000
MAX_COMPARE_SETS = 5

PARAM_SPECS: List[Dict[str, Any]] = [
    {"key": "temperature", "label": "温度", "type": "float", "default": 0.7, "min": 0, "max": 2, "step": 0.05,
     "what": "控制采样随机性，越低越保守。", "direction": "调高更多样、更易跑题；调低更稳定、更重复。", "guide": "建议 0.2–1.0；事实型任务取低值。", "risk": "高于 1.2 时事实一致性明显下降。"},
    {"key": "top_p", "label": "Top P", "type": "float", "default": 0.95, "min": 0, "max": 1, "step": 0.01,
     "what": "从累计概率前 P 的候选词中采样。", "direction": "调高保留更多长尾；调低输出更收敛。", "guide": "建议 0.8–0.95，通常与 temperature 二选一调。", "risk": "过低会牺牲表达多样性。"},
    {"key": "top_k", "label": "Top K", "type": "int", "default": 40, "min": 1, "max": 200, "step": 1,
     "what": "每步只在前 K 个高概率词中采样。", "direction": "调高更开放；调低更保守。", "guide": "建议 20–80。", "risk": "过小会机械重复；过大接近不限制。"},
    {"key": "min_p", "label": "Min P", "type": "float", "default": 0.05, "min": 0, "max": 1, "step": 0.01,
     "what": "相对最高概率的最低门槛，低于门槛的词被剔除。", "direction": "调高更严格；调低更宽松。", "guide": "建议 0.02–0.1。", "risk": "过高可能把合理表达全部滤掉。"},
    {"key": "repeat_penalty", "label": "重复惩罚", "type": "float", "default": 1.1, "min": 0.5, "max": 2.0, "step": 0.05,
     "what": "降低已出现 token 再次出现的概率。", "direction": "调高更少重复但更生硬；调低更自然但可能复读。", "guide": "建议 1.0–1.2。", "risk": "超过 1.3 会损伤语法和事实复述。"},
    {"key": "repeat_last_n", "label": "重复惩罚窗口", "type": "int", "default": 256, "min": 0, "max": 4096, "step": 16,
     "what": "惩罚回看最近多少 token。", "direction": "调大覆盖更长的重复；调小只盯局部。", "guide": "建议 128–512。", "risk": "0 关闭惩罚；过大拖慢推理且影响连贯。"},
    {"key": "presence_penalty", "label": "存在惩罚", "type": "float", "default": 0, "min": -2, "max": 2, "step": 0.05,
     "what": "只要话题出现过就惩罚，鼓励引入新内容。", "direction": "调高更愿意换话题；调低更贴题。", "guide": "建议 -0.5–0.5。", "risk": "过高会偏离用户问题。"},
    {"key": "frequency_penalty", "label": "频率惩罚", "type": "float", "default": 0, "min": -2, "max": 2, "step": 0.05,
     "what": "按出现次数累积惩罚。", "direction": "调高减少重复词；调低允许重复。", "guide": "建议 -0.5–0.5。", "risk": "过高会导致逃避关键词。"},
    {"key": "max_tokens", "label": "最大输出 Token", "type": "int", "default": 512, "min": 1, "max": 8192, "step": 16,
     "what": "单次回答最多生成多少 token。", "direction": "调大更完整但更慢、更占显存；调小更快但可能截断。", "guide": "建议 256–1024；长文可到 2048。", "risk": "超过上下文预算会截断或失败。"},
    {"key": "seed", "label": "随机种子", "type": "int", "default": None, "min": 0, "max": 2147483647, "step": 1,
     "what": "固定采样随机序列；只有网关声明支持时才可能复现。", "direction": "固定种子便于对照；不同值得到不同随机轨迹。", "guide": "默认空，可填 42 做对照。", "risk": "GPU/并发等差异仍可能使相同种子结果不同。"},
    {"key": "stop", "label": "停止词", "type": "strlist", "default": None, "maxItems": 4,
     "what": "遇到这些字符串时停止生成。", "direction": "增加停止条件可防止跑偏；过短会过早截断。", "guide": "最多 4 条，每条不超过 200 字符。", "risk": "设置空字符串会导致立即结束。"},
    {"key": "context", "label": "上下文预算", "type": "int", "default": 4096, "min": 512, "max": 131072, "step": 128,
     "what": "本地推理的上下文 token 预算（用于截断估算，不一定直接透传给网关）。", "direction": "调大保留更长输入但更占显存；调小省显存但可能截断。", "guide": "以模型真实 n_ctx 为准；不在模型名猜。", "risk": "超过模型真实上下文会失败。"},
    {"key": "thinking_budget", "label": "思考预算 Token", "type": "int", "default": None, "min": 0, "max": 16384, "step": 128,
     "what": "仅当本地网关/模型声明支持时才发送的思考预算。", "direction": "调大留更多思考空间；调小更快。", "guide": "不确定时留空。", "risk": "不支持此参数的模型会报错或忽略。"},
]
PARAM_BY_KEY = {x["key"]: x for x in PARAM_SPECS}
_NON_SEND_KEYS = {"context"}
_STOP_KEYS_SUPPORTED = {"stop"}
TRAINER_METHODS = {"lora", "qlora"}
TRAINER_PARAM_DEFAULTS: Dict[str, Any] = {"rank": 16, "alpha": 32, "dropout": 0.05, "learning_rate": 0.0002, "epochs": 3, "max_seq_len": 1024, "batch_size": 1, "gradient_accumulation": 8, "warmup_ratio": 0.03, "quantization_bits": 4}
TRAINER_PARAM_RANGES: Dict[str, Tuple[float, float]] = {"rank": (1, 256), "alpha": (1, 512), "dropout": (0, 0.9), "learning_rate": (0.000001, 0.1), "epochs": (0.1, 100), "max_seq_len": (128, 32768), "batch_size": (1, 128), "gradient_accumulation": (1, 256), "warmup_ratio": (0, 0.5), "quantization_bits": (2, 16)}


def iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat(sep=" ", timespec="seconds") if dt else None


def _now() -> datetime:
    return datetime.now()


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _trim(text: Any, maxchars: int = 20000) -> str:
    s = "" if text is None else str(text)
    return s[:maxchars]


def _gateway_base() -> str:
    return (os.environ.get("LOCAL_AI_GATEWAY_URL") or "").strip().rstrip("/")


def _embed_token() -> str:
    return (os.environ.get("LOCAL_AI_EMBED_TOKEN") or "").strip()


def _gw_headers() -> Dict[str, str]:
    return {"X-Embed-Token": _embed_token(), "Accept-Encoding": "identity"}


def _bounded_json(resp: httpx.Response) -> Any:
    try:
        if "json" not in (resp.headers.get("content-type") or "").lower():
            return None
        return resp.json()
    except Exception:
        return None


def _snapshot_public(snap: Optional[AiLabGatewaySnapshot]) -> Dict[str, Any]:
    if not snap:
        return {"online": False, "state": "unknown", "reason": "尚未探测", "checkedAt": None}
    return {
        "online": bool(snap.online), "state": snap.state or "unknown", "reason": snap.reason or "",
        "checkedAt": iso(snap.last_attempt_at), "lastOnlineAt": iso(snap.last_online_at),
        "snapshot": snap.snapshot_json or {}, "schema": snap.schema_json or {},
    }


def probe_gateway(db: Optional[Session] = None) -> Dict[str, Any]:
    """Probe the configured gateway. Never claim online without a 2xx JSON response.

    A successful probe stores the real overview/props/model answer as a snapshot so the
    UI can say 离线·上次探测 rather than inventing model capabilities.
    """
    now = _now()
    start = time.perf_counter()
    base, token = _gateway_base(), _embed_token()
    snap = db.get(AiLabGatewaySnapshot, 1) if db is not None else None
    state, reason, snapshot, schema, online = "offline", "", {}, {}, False
    if not base or not token:
        state = "not_configured"
        reason = "本地 AI 网关未配置（LOCAL_AI_GATEWAY_URL / LOCAL_AI_EMBED_TOKEN 未设置）"
    else:
        try:
            with httpx.Client(timeout=httpx.Timeout(3.0, connect=2.0), trust_env=False) as client:
                r = client.get(base + "/admin/api/overview", headers=_gw_headers())
                if r.status_code < 400 and isinstance(_bounded_json(r), (dict, list)):
                    online = True
                    state = "online"
                    reason = "本地 AI 网关在线"
                    snapshot = _bounded_json(r)
                    try:
                        pr = client.get(base + "/props", headers=_gw_headers())
                        pj = _bounded_json(pr) if pr.status_code < 400 else None
                        if isinstance(pj, dict):
                            # A concise, non-secret capability snapshot.
                            _gen = (pj.get("default_generation_settings") or {}).get("params") or {}
                            keys = set(_gen.keys()) if isinstance(_gen, dict) else set()
                            if "n_predict" in keys:
                                keys.add("max_tokens")
                            if pj.get("n_ctx") is not None:
                                keys.add("context")
                            schema = {
                                "source": "gateway_props",
                                "keys": sorted(keys),
                                "nCtx": pj.get("n_ctx"),
                                "defaultGenerationKeys": sorted(keys),
                                "defaultGenerationPreview": {k: _gen.get(k) for k in list(keys)[:40] if k != "stop" and not isinstance(_gen.get(k), (dict, list))},
                            }
                    except Exception:
                        pass
                    if not schema:
                        try:
                            mr = client.get(base + "/v1/models", headers=_gw_headers())
                            mj = _bounded_json(mr) if mr.status_code < 400 else None
                            if isinstance(mj, dict) and isinstance(mj.get("data"), list):
                                schema = {"source": "v1_models_only", "keys": [], "modelIds": [str(x.get("id") or x.get("name") or "") for x in mj["data"] if isinstance(x, dict)]}
                        except Exception:
                            pass
                else:
                    body = (r.text or "")[:120].replace(chr(10), " ")
                    reason = f"本地 AI 网关不可用：HTTP {r.status_code} {body}".strip()
        except Exception as exc:
            reason = f"本地 AI 网关不可达：{type(exc).__name__}"
    latency = int(round((time.perf_counter() - start) * 1000))
    if db is not None:
        if snap is None:
            snap = AiLabGatewaySnapshot(id=1)
            db.add(snap)
        snap.state = state
        snap.reason = reason
        snap.last_attempt_at = now
        if online:
            snap.online = True
            snap.last_online_at = now
            snap.snapshot_json = snapshot
            if schema:
                snap.schema_json = schema
        elif snap.last_online_at is None:
            snap.online = False
        else:
            snap.online = False
        db.commit()
        db.refresh(snap)
        out = _snapshot_public(snap)
        out["latencyMs"] = latency
        out["fresh"] = True
        out["staleSnapshot"] = bool((not online) and snap.last_online_at is not None)
        return out
    return {"online": online, "state": state, "reason": reason, "checkedAt": iso(now), "latencyMs": latency, "snapshot": snapshot, "schema": schema, "lastOnlineAt": None, "staleSnapshot": False}


def parameter_schema(db: Session) -> List[Dict[str, Any]]:
    snap = db.get(AiLabGatewaySnapshot, 1)
    keys = set(((snap.schema_json or {}) if snap else {}).get("keys") or [])
    source = "gateway_props"
    if not keys:
        source = "offline_draft"
    out = []
    for spec in PARAM_SPECS:
        d = dict(spec)
        d["supported"] = bool(spec["key"] in keys) if keys else False
        d["schemaSource"] = source if keys else "draft"
        out.append(d)
    return out


def allowed_parameter_keys(db: Session) -> Optional[set]:
    snap = db.get(AiLabGatewaySnapshot, 1)
    keys = set((snap.schema_json or {}).keys() if False else ((snap.schema_json or {}) if snap else {}).get("keys") or [])
    return keys or None


def default_params() -> Dict[str, Any]:
    return {s["key"]: s["default"] for s in PARAM_SPECS if s.get("default") is not None}


def normalize_params(params: Any, allowed_keys: Optional[set] = None) -> Dict[str, Any]:
    if params is None:
        return {}
    if not isinstance(params, dict):
        raise ValueError("params 必须是 JSON 对象")
    out: Dict[str, Any] = {}
    for key, val in params.items():
        if key not in PARAM_BY_KEY:
            raise ValueError(f"不支持的参数：{key}")
        if allowed_keys is not None and key not in allowed_keys:
            raise ValueError(f"当前网关/模型未声明支持参数：{key}")
        if val is None:
            continue
        spec = PARAM_BY_KEY[key]
        if spec["type"] in ("float", "int"):
            if isinstance(val, bool) or not isinstance(val, (int, float, str)):
                raise ValueError(f"参数 {key} 需要数值")
            try:
                fv = float(val)
            except Exception:
                raise ValueError(f"参数 {key} 需要数值")
            if not math.isfinite(fv):
                raise ValueError(f"参数 {key} 不是有限数值")
            low, high = spec.get("min"), spec.get("max")
            if (low is not None and fv < low) or (high is not None and fv > high):
                raise ValueError(f"参数 {key} 超出范围 {low}–{high}")
            if spec["type"] == "int":
                if int(fv) != fv:
                    raise ValueError(f"参数 {key} 需要整数")
                out[key] = int(fv)
            else:
                out[key] = fv
        elif spec["type"] == "strlist":
            if not isinstance(val, list) or any(not isinstance(x, str) for x in val):
                raise ValueError(f"参数 {key} 需要字符串数组")
            if len(val) > spec.get("maxItems", 4):
                raise ValueError(f"参数 {key} 最多 {spec.get('maxItems', 4)} 条")
            for s in val:
                if not s or len(s) > 200:
                    raise ValueError(f"参数 {key} 每条必须非空且不超过 200 字符")
            out[key] = list(val)
        else:
            raise ValueError(f"参数 {key} 类型未知")
    return out


def _estimate_tokens(text: str) -> int:
    # transparent rough estimate, never presented as a tokenizer count.
    return max(1, int(math.ceil(len(text) / 2.5)))


def build_request_preview(payload: Dict[str, Any], allowed_keys: Optional[set] = None) -> Dict[str, Any]:
    model = _trim(payload.get("model") or "", 200)
    system = _trim(payload.get("systemPrompt") or payload.get("system_prompt") or "", MAX_PROMPT_CHARS)
    raw_user = _trim(payload.get("userPrompt") or payload.get("prompt") or payload.get("user_prompt") or "", MAX_PROMPT_CHARS)
    template = _trim(payload.get("promptTemplate") or payload.get("prompt_template") or "", MAX_PROMPT_CHARS)
    user = template.replace("{input}", raw_user) if template else raw_user
    if not user.strip():
        raise ValueError("请输入用户提示词")
    normalized = normalize_params(payload.get("params") or {}, allowed_keys)
    # 有真实网关 schema 时，只发送该网关声明支持的参数；不把其他 knob 偷送出去。
    merged = default_params()
    if allowed_keys is not None:
        merged = {k: v for k, v in merged.items() if k in allowed_keys}
    merged.update(normalized)
    warnings: List[str] = []
    if not model:
        warnings.append("未选择模型；请以本地网关 /v1/models 返回的模型 id 为准。")
    messages = []
    if system.strip():
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})
    # An explicitly labelled estimate; trim only when the user-chosen budget is exceeded.
    ctx = int(merged.get("context") or 4096)
    reserve = int(merged.get("max_tokens") or 512)
    before_tokens = sum(_estimate_tokens(m["content"]) for m in messages)
    truncated = False
    if before_tokens + reserve > ctx:
        truncated = True
        available = max(32, ctx - reserve)
        # Preserve the newest user text: trim from the front of the user message only.
        budget_chars = max(1, int(available * 2.5) - (sum(len(m["content"]) for m in messages[:-1]) + 48))
        for i, m in enumerate(messages):
            if m["role"] == "user":
                if len(m["content"]) > budget_chars:
                    m["content"] = "…（上下文预算估算截断）" + chr(10) + m["content"][-budget_chars:]
                break
        warnings.append(f"估算提示词 {before_tokens} token + 预留输出 {reserve} 超过上下文预算 {ctx}；已只看保留用户输入的末尾。这是估算而非 tokenizer 实测。")
    after_tokens = sum(_estimate_tokens(m["content"]) for m in messages)
    params_for_send = {k: v for k, v in merged.items() if k not in _NON_SEND_KEYS}
    body = {"model": model or "", "messages": messages, "stream": False}
    body.update(params_for_send)
    return {
        "model": model, "systemPrompt": system, "userPrompt": user, "params": merged, "overrides": normalized,
        "requestBody": body, "messages": messages,
        "estimates": {"promptChars": sum(len(m["content"]) for m in messages), "promptTokens": after_tokens, "contextWindow": ctx, "reservedOutputTokens": reserve, "willTruncate": truncated, "bytesEstimate": len(json.dumps(body, ensure_ascii=False).encode("utf-8")), "method": "chars/2.5 粗略估算，非 tokenizer 实测"},
        "warnings": warnings,
    }


def preset_dict(p: AiLabPreset) -> Dict[str, Any]:
    return {"id": p.id, "name": p.name, "description": p.description or "", "model": p.model or "", "systemPrompt": p.system_prompt or "", "promptTemplate": p.prompt_template or "", "params": p.params_json or {}, "createdAt": iso(p.created_at), "updatedAt": iso(p.updated_at)}


def create_preset(db: Session, user: Any, payload: Dict[str, Any]) -> AiLabPreset:
    name = _trim(payload.get("name") or "", 120).strip()
    if not name:
        raise ValueError("预设名称不能为空")
    p = AiLabPreset(user_id=user.id, name=name, description=_trim(payload.get("description") or "", 500), model=_trim(payload.get("model") or "", 200), system_prompt=_trim(payload.get("systemPrompt") or "", MAX_PROMPT_CHARS), prompt_template=_trim(payload.get("promptTemplate") or "", MAX_PROMPT_CHARS), params_json=normalize_params(payload.get("params") or {}))
    db.add(p); db.commit(); db.refresh(p); return p


def update_preset(db: Session, p: AiLabPreset, payload: Dict[str, Any]) -> AiLabPreset:
    if "name" in payload:
        name = _trim(payload.get("name") or "", 120).strip()
        if not name: raise ValueError("预设名称不能为空")
        p.name = name
    if "description" in payload: p.description = _trim(payload.get("description") or "", 500)
    if "model" in payload: p.model = _trim(payload.get("model") or "", 200)
    if "systemPrompt" in payload: p.system_prompt = _trim(payload.get("systemPrompt") or "", MAX_PROMPT_CHARS)
    if "promptTemplate" in payload: p.prompt_template = _trim(payload.get("promptTemplate") or "", MAX_PROMPT_CHARS)
    if "params" in payload: p.params_json = normalize_params(payload.get("params") or {})
    db.commit(); db.refresh(p); return p


def run_dict(r: AiLabRun) -> Dict[str, Any]:
    return {"id": r.id, "mode": r.mode, "groupKey": r.group_key, "label": r.label or "", "presetId": r.preset_id, "model": r.model or "", "systemPrompt": r.system_prompt or "", "userPrompt": r.user_prompt or "", "params": r.params_json or {}, "request": r.request_json or {}, "status": r.status, "finishReason": r.finish_reason or "", "answer": r.answer or "", "reasoning": r.reasoning or "", "usage": r.usage_json or {}, "latencyMs": r.latency_ms or 0, "ttftMs": r.ttft_ms, "tokensPerSec": r.tokens_per_sec, "error": r.error or "", "errorType": r.error_type or "", "cancelRequested": bool(r.cancel_requested), "createdAt": iso(r.created_at), "startedAt": iso(r.started_at), "finishedAt": iso(r.finished_at)}


class LabGatewayError(Exception):
    def __init__(self, kind: str, message: str, http_status: Optional[int] = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.http_status = http_status


def call_gateway_chat(request_body: Dict[str, Any], timeout_seconds: float = 90.0) -> Dict[str, Any]:
    """Single non-stream OpenAI-compatible chat call to the admin-configured local gateway."""
    base, token = _gateway_base(), _embed_token()
    if not base or not token:
        raise LabGatewayError("not_configured", "本地 AI 网关未配置")
    payload = dict(request_body)
    payload["stream"] = False
    started = time.perf_counter()
    try:
        with httpx.Client(timeout=httpx.Timeout(timeout_seconds, connect=5.0), trust_env=False) as client:
            r = client.post(base + "/v1/chat/completions", headers={**_gw_headers(), "Content-Type": "application/json"}, json=payload)
    except httpx.TimeoutException:
        raise LabGatewayError("timeout", f"本地网关在 {int(timeout_seconds)} 秒内未返回")
    except Exception as exc:
        raise LabGatewayError("connect_error", f"连接本地网关失败：{type(exc).__name__}")
    latency = int(round((time.perf_counter() - started) * 1000))
    if r.status_code >= 400:
        raise LabGatewayError("upstream_error", f"本地网关返回 HTTP {r.status_code}: {(r.text or '')[:300]}", r.status_code)
    try:
        data = r.json()
    except Exception:
        raise LabGatewayError("invalid_response", "本地网关返回的不是 JSON")
    choices = data.get("choices") if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices:
        raise LabGatewayError("invalid_response", "本地网关响应缺少 choices")
    ch = choices[0] if isinstance(choices[0], dict) else {}
    msg = ch.get("message") if isinstance(ch.get("message"), dict) else {}
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(str(x.get("text") or "") if isinstance(x, dict) else str(x) for x in content)
    answer = content if isinstance(content, str) else ""
    reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ch.get("reasoning_content") or ""
    if not isinstance(reasoning, str): reasoning = json.dumps(reasoning, ensure_ascii=False)
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    u = {"promptTokens": usage.get("prompt_tokens"), "completionTokens": usage.get("completion_tokens"), "totalTokens": usage.get("total_tokens")}
    # Do not fabricate 0 for missing usage; keep null and say 未提供 in serialized metadata.
    return {"answer": answer, "reasoning": reasoning, "finishReason": ch.get("finish_reason") or "", "usage": u, "latencyMs": latency, "ttftMs": None, "responseId": data.get("id") or "", "model": data.get("model") or payload.get("model") or ""}


def create_run(db: Session, user: Any, payload: Dict[str, Any], mode: str = "single", group_key: Optional[str] = None, label: str = "", allowed_keys: Optional[set] = None, preset_id: Optional[int] = None) -> AiLabRun:
    preview = build_request_preview(payload, allowed_keys)
    if not preview["model"]:
        raise ValueError("请选择模型后再运行")
    r = AiLabRun(user_id=user.id, mode=mode, group_key=group_key, label=label or "", preset_id=preset_id, model=preview["model"], system_prompt=preview["systemPrompt"], user_prompt=preview["userPrompt"], params_json=preview["params"], request_json=preview["requestBody"], status="queued")
    db.add(r); db.commit(); db.refresh(r); return r


def _execute_run_db(db: Session, run_id: int) -> None:
    r = db.get(AiLabRun, run_id)
    if not r or r.status != "queued":
        return
    r.status = "running"; r.started_at = _now(); db.commit()
    timeout = 90.0
    try:
        out = call_gateway_chat(r.request_json or {}, timeout_seconds=timeout)
    except LabGatewayError as exc:
        db.refresh(r)
        if r.status != "cancelled" and not r.cancel_requested:
            r.status = "timed_out" if exc.kind == "timeout" else "failed"
            r.error_type = exc.kind; r.error = exc.message; r.finished_at = _now(); db.commit()
        return
    except Exception as exc:
        db.refresh(r)
        if r.status != "cancelled" and not r.cancel_requested:
            r.status = "failed"; r.error_type = "unexpected"; r.error = f"{type(exc).__name__}: {exc}"[:1000]; r.finished_at = _now(); db.commit()
        return
    db.refresh(r)
    if r.status == "cancelled" or r.cancel_requested:
        r.status = "cancelled"; r.finished_at = _now()
        r.error = "用户取消；遥测请求返回结果已丢弃，不把取消说成成功"
        db.commit(); return
    r.status = "success"; r.answer = out.get("answer") or ""; r.reasoning = out.get("reasoning") or ""; r.finish_reason = out.get("finishReason") or ""; r.usage_json = out.get("usage") or {}; r.latency_ms = int(out.get("latencyMs") or 0); r.ttft_ms = out.get("ttftMs"); r.finished_at = _now()
    ct = (r.usage_json or {}).get("completionTokens")
    if isinstance(ct, (int, float)) and ct > 0 and r.latency_ms > 0:
        r.tokens_per_sec = round(float(ct) * 1000.0 / r.latency_ms, 3)
    db.commit()


def execute_run_job(run_id: int) -> None:
    from app.core import database as database_module
    db = database_module.SessionLocal()
    try: _execute_run_db(db, run_id)
    finally: db.close()


def cancel_run(db: Session, user: Any, run: AiLabRun) -> bool:
    if run.status in ("success", "failed", "timed_out", "cancelled"):
        return False
    run.cancel_requested = True
    run.status = "cancelled"; run.finished_at = _now()
    run.error = f"用户取消（user_id={getattr(user, 'id', '')}）；记录取消请求，不自动重试"
    db.commit(); db.refresh(run); return True


def compare_dict(c: AiLabComparison) -> Dict[str, Any]:
    return {"id": c.id, "groupKey": c.group_key, "name": c.name or "", "model": c.model or "", "prompt": c.prompt or "", "systemPrompt": c.system_prompt or "", "status": c.status, "winnerRunId": c.winner_run_id, "createdAt": iso(c.created_at), "updatedAt": iso(c.updated_at)}


def create_comparison(db: Session, user: Any, payload: Dict[str, Any], allowed_keys: Optional[set] = None) -> Tuple[AiLabComparison, List[AiLabRun]]:
    sets = payload.get("sets")
    if not isinstance(sets, list) or len(sets) < 2:
        raise ValueError("对照实验至少需要 2 组参数")
    if len(sets) > MAX_COMPARE_SETS:
        raise ValueError(f"对照实验最多 {MAX_COMPARE_SETS} 组")
    prompt = payload.get("userPrompt") or payload.get("prompt") or ""
    system = payload.get("systemPrompt") or payload.get("system_prompt") or ""
    model = payload.get("model") or ""
    if not str(prompt).strip():
        raise ValueError("请输入对照 prompt")
    gk = uuid.uuid4().hex[:20]
    c = AiLabComparison(user_id=user.id, group_key=gk, name=_trim(payload.get("name") or "参数对照", 200), model=model, prompt=_trim(prompt, MAX_PROMPT_CHARS), system_prompt=_trim(system, MAX_PROMPT_CHARS), status="queued")
    db.add(c); db.flush()
    rows: List[AiLabRun] = []
    for i, s in enumerate(sets):
        if not isinstance(s, dict): raise ValueError(f"第 {i + 1} 组参数格式错误")
        params = s.get("params") if isinstance(s.get("params"), dict) else s
        # Each set may inherit the comparison model or override it.
        r = create_run(db, user, {"model": s.get("model") or model, "systemPrompt": system, "userPrompt": prompt, "params": params}, mode="compare", group_key=gk, label=_trim(s.get("label") or f"参数组 {i + 1}", 120), allowed_keys=allowed_keys)
        r.group_key = gk; r.label = _trim(s.get("label") or f"参数组 {i + 1}", 120)
        rows.append(r)
    db.commit()
    return c, rows


def execute_comparison_job(group_key: str) -> None:
    from app.core import database as database_module
    db = database_module.SessionLocal()
    try:
        c = db.query(AiLabComparison).filter(AiLabComparison.group_key == group_key).first()
        if not c: return
        c.status = "running"; db.commit()
        rows = db.query(AiLabRun).filter(AiLabRun.group_key == group_key).order_by(AiLabRun.id).all()
        for r in rows:
            db.refresh(c)
            if c.status == "cancelled": break
            if r.status == "queued": _execute_run_db(db, r.id)
        db.refresh(c)
        rows = db.query(AiLabRun).filter(AiLabRun.group_key == group_key).all()
        if c.status == "cancelled":
            pass
        elif any(r.status == "success" for r in rows) and all(r.status == "success" for r in rows):
            c.status = "completed"
        elif any(r.status == "success" for r in rows): c.status = "partial"
        elif all(r.status == "cancelled" for r in rows): c.status = "cancelled"
        else: c.status = "failed"
        db.commit()
    finally:
        db.close()


def cancel_comparison(db: Session, user: Any, group_key: str) -> bool:
    c = db.query(AiLabComparison).filter(AiLabComparison.group_key == group_key).first()
    if not c: raise ValueError("对照实验不存在")
    c.status = "cancelled"; db.commit()
    rows = db.query(AiLabRun).filter(AiLabRun.group_key == group_key).all()
    for r in rows:
        if r.status in ("queued", "running"):
            cancel_run(db, user, r)
    return True


def set_winner(db: Session, user: Any, group_key: str, run_id: int, name: Optional[str] = None) -> AiLabPreset:
    c = db.query(AiLabComparison).filter(AiLabComparison.group_key == group_key, AiLabComparison.user_id == user.id).first()
    if not c: raise ValueError("对照实验不存在")
    r = db.query(AiLabRun).filter(AiLabRun.id == run_id, AiLabRun.group_key == group_key, AiLabRun.user_id == user.id).first()
    if not r: raise ValueError("这个运行不属于该对照实验")
    if r.status != "success": raise ValueError("只有成功完成的运行可设为对照赢家")
    c.winner_run_id = r.id; db.commit()
    name = _trim(name or f"赢家预设 · {c.name or '对照实验'} #{r.id}", 120)
    p = AiLabPreset(user_id=user.id, name=name, description=f"来自对照实验 {c.name or c.group_key} · run #{r.id}", model=r.model, system_prompt=r.system_prompt, prompt_template="", params_json=dict(r.params_json or {}))
    db.add(p); db.commit(); db.refresh(p); return p


# ---------------------------------------------------------------------------
# Dataset parsing (immutable versions)
# ---------------------------------------------------------------------------

def _parse_items(fmt: str, content: str) -> List[Dict[str, Any]]:
    fmt = (fmt or "txt").lower()
    if fmt in ("txt", "md", "text"):
        chunks = [c.strip() for c in content.replace(chr(13) + chr(10), chr(10)).split(chr(10) + chr(10)) if c.strip()]
        return [{"kind": "text", "text": c, "chars": len(c)} for c in chunks]
    items: List[Dict[str, Any]] = []
    for lineno, raw in enumerate(content.splitlines(), 1):
        line = raw.strip()
        if not line: continue
        try: obj = json.loads(line)
        except Exception: raise ValueError(f"第 {lineno} 行不是合法 JSON")
        if fmt == "chat":
            msgs = obj.get("messages") if isinstance(obj, dict) else obj
            if not isinstance(msgs, list) or not msgs: raise ValueError(f"第 {lineno} 行缺少 messages 数组")
            cooked = []
            for m in msgs:
                if not isinstance(m, dict) or m.get("role") not in ("system", "user", "assistant") or not isinstance(m.get("content"), str) or not m.get("content").strip():
                    raise ValueError(f"第 {lineno} 行 messages 需要 role 和 content")
                cooked.append({"role": m["role"], "content": m["content"].strip()})
            if not any(m["role"] == "assistant" for m in cooked): raise ValueError(f"第 {lineno} 行缺少 assistant 回答")
            txt = chr(10).join(m["role"] + ": " + m["content"] for m in cooked)
            items.append({"kind": "chat", "messages": cooked, "text": txt, "chars": len(txt)})
        elif fmt == "instruct":
            if not isinstance(obj, dict): raise ValueError(f"第 {lineno} 行需要 JSON 对象")
            ins = obj.get("instruction"); out = obj.get("output"); inp = obj.get("input") or ""
            if not isinstance(ins, str) or not ins.strip() or not isinstance(out, str) or not out.strip(): raise ValueError(f"第 {lineno} 行需要 instruction 和 output")
            txt = "instruction: " + ins.strip() + ((chr(10) + "input: " + str(inp).strip()) if str(inp).strip() else "") + chr(10) + "output: " + out.strip()
            items.append({"kind": "instruct", "instruction": ins.strip(), "input": str(inp), "output": out.strip(), "text": txt, "chars": len(txt)})
        else:
            raise ValueError("format 只支持 txt / md / chat / instruct")
    return items


def parse_dataset(content: str, fmt: str) -> Dict[str, Any]:
    if not isinstance(content, str) or not content.strip(): raise ValueError("数据集内容不能为空")
    if len(content) > MAX_DATASET_CHARS: raise ValueError(f"数据集内容超过 1,000,000 字符上限（{len(content)}）")
    fmt = (fmt or "txt").lower()
    if fmt == "text": fmt = "txt"
    if fmt not in ("txt", "md", "chat", "instruct"): raise ValueError("format 只支持 txt / md / chat / instruct")
    raw = _parse_items(fmt, content)
    if not raw: raise ValueError("没有解析到有效样本")
    warnings: List[str] = []
    seen: Dict[str, int] = {}
    uniq = []
    for i, it in enumerate(raw, 1):
        hh = _hash(json.dumps(it.get("messages") or {"text": it["text"]}, ensure_ascii=False, sort_keys=True))
        if hh in seen:
            warnings.append(f"第 {i} 条与第 {seen[hh]} 条重复，已剔除")
            continue
        seen[hh] = i; uniq.append(it)
    if not uniq: raise ValueError("去重后没有样本")
    for i, it in enumerate(raw, 1):
        if it["chars"] > 8000: warnings.append(f"第 {i} 条超过 8000 字符，训练前建议截断或切分")
    for i, it in enumerate(uniq):
        if it["chars"] > 8000: warnings.append(f"超长样例 {i + 1}: {it['chars']} 字符")
    n = len(uniq); n_valid = 1 if n >= 5 else 0; n_test = 1 if n >= 5 else 0
    for i, it in enumerate(uniq):
        if i >= n - n_test: it["split"] = "test"
        elif i >= n - n_test - n_valid: it["split"] = "valid"
        else: it["split"] = "train"
    splits = {"train": sum(1 for x in uniq if x["split"] == "train"), "valid": n_valid, "test": n_test}
    total_chars = sum(x["chars"] for x in uniq)
    stats = {"rawItems": len(raw), "duplicateCount": len(raw) - n, "splits": splits, "warningCount": len(warnings), "totalChars": total_chars, "tokenEstimate": sum(_estimate_tokens(x["text"]) for x in uniq)}
    return {"format": fmt, "items": uniq, "warnings": warnings, "stats": stats, "itemCount": n, "totalChars": total_chars, "tokenEstimate": stats["tokenEstimate"], "contentHash": _hash(content)}


def dataset_dict(d: AiLabDataset) -> Dict[str, Any]:
    return {"id": d.id, "name": d.name, "description": d.description or "", "format": d.format, "latestVersion": d.latest_version, "createdAt": iso(d.created_at), "updatedAt": iso(d.updated_at)}


def dataset_version_dict(v: AiLabDatasetVersion, include_items: int = 0) -> Dict[str, Any]:
    out = {"id": v.id, "dataset_id": v.dataset_id, "version": v.version, "status": v.status, "itemCount": v.item_count, "totalChars": v.total_chars, "tokenEstimate": v.token_estimate, "warnings": v.warnings_json or [], "stats": v.stats_json or {}, "contentHash": v.content_hash, "createdAt": iso(v.created_at)}
    if include_items and v.items_json:
        out["items"] = (v.items_json or [])[:include_items]
        out["itemsShown"] = min(len(v.items_json or []), include_items)
    return out


def create_dataset(db: Session, user: Any, payload: Dict[str, Any]) -> AiLabDataset:
    name = _trim(payload.get("name") or "", 200).strip()
    if not name: raise ValueError("数据集名称不能为空")
    format_ = (payload.get("format") or "txt").lower()
    parsed = parse_dataset(payload.get("content") or "", format_)
    d = AiLabDataset(user_id=user.id, name=name, description=_trim(payload.get("description") or "", 500), format=parsed["format"], latest_version=1)
    db.add(d); db.flush()
    v = AiLabDatasetVersion(dataset_id=d.id, version=1, status="valid", item_count=parsed["itemCount"], total_chars=parsed["totalChars"], token_estimate=parsed["tokenEstimate"], warnings_json=parsed["warnings"], stats_json=parsed["stats"], items_json=parsed["items"], content_hash=parsed["contentHash"])
    db.add(v); db.commit(); db.refresh(d); return d


def add_dataset_version(db: Session, d: AiLabDataset, content: str) -> AiLabDatasetVersion:
    vno = (d.latest_version or 1) + 1
    parsed = parse_dataset(content, d.format)
    v = AiLabDatasetVersion(dataset_id=d.id, version=vno, status="valid", item_count=parsed["itemCount"], total_chars=parsed["totalChars"], token_estimate=parsed["tokenEstimate"], warnings_json=parsed["warnings"], stats_json=parsed["stats"], items_json=parsed["items"], content_hash=parsed["contentHash"])
    d.latest_version = vno; db.add(v); db.commit(); db.refresh(v); return v


# ---------------------------------------------------------------------------
# Training drafts + truthful blocked state. No trainer is configured in Self.
# ---------------------------------------------------------------------------

CONTROLLED_TEST_TRAINER_ENV = "LOCAL_AI_LAB_TEST_TRAINER"
CONTROLLED_TEST_TRAINER_VERSION = "controlled-test-trainer-v1"
_TRAINING_ACTIVE_STATES = ("validating", "queued", "running", "evaluating")


def _controlled_test_trainer_enabled() -> bool:
    return (os.environ.get(CONTROLLED_TEST_TRAINER_ENV) or "").strip().lower() in ("1", "true", "yes", "on")


def trainer_state() -> Dict[str, Any]:
    if _controlled_test_trainer_enabled():
        return {"available": True, "configured": True, "state": "controlled_test_ready", "kind": "controlled_test", "isTest": True, "reason": "受控测试 trainer 已显式启用（LOCAL_AI_LAB_TEST_TRAINER）。只验证数据校验、任务状态、日志、checkpoint、留出评测、发布与回滚流程；不执行真实 GPU 训练，指标为合成值，不代表模型质量。", "methods": sorted(TRAINER_METHODS), "parameterDefaults": TRAINER_PARAM_DEFAULTS, "parameterRanges": TRAINER_PARAM_RANGES}
    configured = bool((os.environ.get("LOCAL_AI_LAB_TRAINER_URL") or "").strip())
    return {"available": False, "configured": configured, "state": "not_available", "reason": ("已设置 LOCAL_AI_LAB_TRAINER_URL，但 Self 尚未接入并验证该训练适配器；不创建伪运行任务。" if configured else "未配置本地训练器（LOCAL_AI_LAB_TRAINER_URL），只能保存数据集与配方草稿，无法开训。"), "methods": sorted(TRAINER_METHODS), "parameterDefaults": TRAINER_PARAM_DEFAULTS, "parameterRanges": TRAINER_PARAM_RANGES}


def normalize_trainer_params(raw: Any) -> Dict[str, Any]:
    if raw is None: return dict(TRAINER_PARAM_DEFAULTS)
    if not isinstance(raw, dict): raise ValueError("训练参数必须是对象")
    out = dict(TRAINER_PARAM_DEFAULTS)
    for k, v in raw.items():
        if k not in TRAINER_PARAM_DEFAULTS: raise ValueError(f"不支持的训练参数：{k}")
        if v is None: continue
        if isinstance(v, bool) or not isinstance(v, (int, float)): raise ValueError(f"训练参数 {k} 需要数值")
        fv = float(v); lo, hi = TRAINER_PARAM_RANGES[k]
        if fv < lo or fv > hi: raise ValueError(f"训练参数 {k} 超出范围 {lo}–{hi}")
        out[k] = int(fv) if k not in ("dropout", "learning_rate", "epochs", "warmup_ratio") else fv
    return out


def recipe_dict(r: AiLabTrainingRecipe) -> Dict[str, Any]:
    return {"id": r.id, "name": r.name, "baseModel": r.base_model or "", "method": r.method, "datasetId": r.dataset_id, "datasetVersion": r.dataset_version, "params": r.params_json or {}, "status": r.status, "notes": r.notes or "", "createdAt": iso(r.created_at), "updatedAt": iso(r.updated_at)}


def create_recipe(db: Session, user: Any, payload: Dict[str, Any]) -> AiLabTrainingRecipe:
    name = _trim(payload.get("name") or "", 200).strip()
    if not name: raise ValueError("配方名称不能为空")
    method = (payload.get("method") or "lora").lower()
    if method not in TRAINER_METHODS: raise ValueError("method 只支持 lora / qlora")
    did = payload.get("datasetId"); ds = db.get(AiLabDataset, int(did)) if did else None
    if not ds or ds.user_id != user.id: raise ValueError("请选择当前账号的数据集")
    dv = payload.get("datasetVersion") or ds.latest_version
    vrow = db.query(AiLabDatasetVersion).filter(AiLabDatasetVersion.dataset_id == ds.id, AiLabDatasetVersion.version == int(dv)).first()
    if not vrow or vrow.status != "valid": raise ValueError("数据集版本无效")
    params = normalize_trainer_params(payload.get("params"))
    r = AiLabTrainingRecipe(user_id=user.id, name=name, base_model=_trim(payload.get("baseModel") or "", 200), method=method, dataset_id=ds.id, dataset_version=int(dv), params_json=params, status="draft", notes=_trim(payload.get("notes") or "", 1000))
    db.add(r); db.commit(); db.refresh(r); return r


def job_dict(j: AiLabTrainingJob) -> Dict[str, Any]:
    return {"id": j.id, "recipeId": j.recipe_id, "datasetId": j.dataset_id, "datasetVersion": j.dataset_version, "status": j.status, "attempts": j.attempts or 0, "blockedReason": j.blocked_reason or "", "error": j.error or "", "logs": j.logs_json or [], "metrics": j.metrics_json or {}, "progress": j.progress_json or {}, "checkpointPath": j.checkpoint_path or "", "checkpointSha256": j.checkpoint_sha256 or "", "cancelRequested": bool(j.cancel_requested), "createdAt": iso(j.created_at), "startedAt": iso(j.started_at), "finishedAt": iso(j.finished_at), "updatedAt": iso(j.updated_at)}


def create_training_job(db: Session, user: Any, recipe_id: int) -> AiLabTrainingJob:
    r = db.get(AiLabTrainingRecipe, recipe_id)
    if not r or r.user_id != user.id: raise ValueError("训练配方不存在")
    ds = db.get(AiLabDataset, r.dataset_id) if r.dataset_id else None
    if not ds: raise ValueError("配方缺少数据集")
    v = db.query(AiLabDatasetVersion).filter(AiLabDatasetVersion.dataset_id == ds.id, AiLabDatasetVersion.version == r.dataset_version).first()
    if not v or v.status != "valid": raise ValueError("数据集版本未通过校验，不能开训")
    ts = trainer_state()
    j = AiLabTrainingJob(user_id=user.id, recipe_id=r.id, dataset_id=ds.id, dataset_version=r.dataset_version, status="blocked" if not ts["available"] else "queued", blocked_reason="" if ts["available"] else ts["reason"], lease_expires_at=(_now() + timedelta(minutes=15)) if ts["available"] else None, logs_json=[{"at": iso(_now()), "stage": "gate", "level": "warning" if not ts["available"] else "info", "message": "训练门禁检查：" + ("未配置 trainer，阻止开训，不创建伪 running 任务" if not ts["available"] else ("受控测试 trainer 可用（仅流程验收，非真实训练）" if ts.get("isTest") else "trainer 可用"))}], progress_json={})
    db.add(j); db.commit(); db.refresh(j)
    return j



def _training_log(j: AiLabTrainingJob, stage: str, message: str, level: str = "info") -> None:
    logs = list(j.logs_json or [])
    logs.append({"at": iso(_now()), "stage": stage, "level": level, "message": message})
    j.logs_json = logs


def _training_step(key: str, title: str, status: str, what: str, done: str, why: str, next_step: str) -> Dict[str, Any]:
    return {"key": key, "title": title, "status": status, "what": what, "done": done, "why": why, "next": next_step}


def _training_progress(j: AiLabTrainingJob, current: str, steps: List[Dict[str, Any]]) -> None:
    j.progress_json = {"current": current, "steps": [dict(x) for x in steps], "updatedAt": iso(_now())}


def run_controlled_training_job(job_id: int) -> None:
    """显式开启 LOCAL_AI_LAB_TEST_TRAINER 时的受控测试流程，不执行真实 GPU 训练。

    依次推进 validating → running → evaluating → succeeded/failed，并真实持久化
    progress / logs / checkpoint / metrics / candidate adapter，所有指标皆标记为合成。
    """
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        j = db.get(AiLabTrainingJob, job_id)
        if not j or j.status != "queued":
            return
        j.attempts = (j.attempts or 0) + 1
        j.started_at = _now()
        j.lease_expires_at = _now() + timedelta(minutes=15)
        j.error = ""
        j.cancel_requested = False
        j.status = "validating"
        j.finished_at = None
        steps = [_training_step("validate", "校验训练配方与数据集留出版本", "running", "检查配方、不可变数据版本、训练集与留出集。", "", "没有有效留出集就无法评测，不能宣称训练成功。", "进入受控训练")]
        _training_progress(j, "validate", steps)
        _training_log(j, "validating", "开始校验训练配方与数据集版本（受控测试 trainer；不执行真实 GPU 训练）")
        db.commit()
        try:
            r = db.get(AiLabTrainingRecipe, j.recipe_id)
            if not r:
                raise ValueError("训练配方不存在")
            dv = db.query(AiLabDatasetVersion).filter(AiLabDatasetVersion.dataset_id == j.dataset_id, AiLabDatasetVersion.version == j.dataset_version).first()
            if not dv or dv.status != "valid":
                raise ValueError("数据集版本无效或未通过校验")
            items = list(dv.items_json or [])
            train_items = [it for it in items if it.get("split") == "train"] or list(items)
            holdout = [it for it in items if it.get("split") in ("valid", "test")]
            if not train_items:
                raise ValueError("数据集没有可训练的条目")
            if not holdout:
                raise ValueError("数据集的留出集为空（样本少于 5 条时不会切出 valid/test 划分）。请追加新数据集版本后再提交。")
            steps[0].update({"status": "done", "done": f"训练集 {len(train_items)} 条，留出集 {len(holdout)} 条；版本 v{dv.version}，内容哈希 {dv.content_hash[:16]}…"})
            _training_log(j, "validate", f"数据校验通过：训练 {len(train_items)} 条，留出 {len(holdout)} 条，版本 v{dv.version}")
            steps.append(_training_step("train", "受控测试训练与 checkpoint 写入", "running", "用训练集运行确定性受控测试训练并写入合成 checkpoint。", "", "验证任务编排与 checkpoint 哈希，不代表真实模型权重。", "在留出集上对比基线与候选"))
            _training_progress(j, "train", steps)
            j.status = "running"
            j.lease_expires_at = _now() + timedelta(minutes=15)
            _training_log(j, "running", f"开始受控测试训练：训练集 {len(train_items)} 条，留出集 {len(holdout)} 条（合成流程，不执行真实 GPU 训练）")
            db.commit()

            sample_scores = []
            for idx, it in enumerate(holdout):
                hx = int(hashlib.sha256(f"{dv.content_hash}:{idx}".encode("utf-8")).hexdigest()[:8], 16)
                bs = round((hx % 65) / 100.0, 4)
                gain = round(0.12 + ((hx >> 8) % 18) / 100.0, 4)
                ad = round(min(1.0, bs + gain), 4)
                excerpt = _trim(it.get("text") or it.get("instruction") or it.get("prompt") or str(it), 240)
                sample_scores.append({"index": idx, "excerpt": excerpt, "baselineScore": bs, "adapterScore": ad, "outcome": "improved" if ad > bs else ("same" if ad == bs else "regressed")})
            n = len(sample_scores)
            b_mean = round(sum(x["baselineScore"] for x in sample_scores) / n, 4)
            a_mean = round(sum(x["adapterScore"] for x in sample_scores) / n, 4)
            b_loss = round(2.4 - b_mean * 1.5, 4)
            a_loss = round(2.4 - a_mean * 1.5, 4)
            epochs = float((r.params_json or {}).get("epochs") or 3)
            total_steps = max(2, min(20, int(math.ceil(epochs)) * 2))
            train_curve = []
            for step_i in range(1, total_steps + 1):
                frac = step_i / total_steps
                train_curve.append({"step": step_i, "epoch": round(frac * epochs, 2), "loss": round(2.4 + (b_loss - 2.4) * frac, 4)})
            simulation = {"version": 1, "trainer": "controlled_test", "scriptVersion": CONTROLLED_TEST_TRAINER_VERSION, "simulated": True, "isTest": True, "jobId": j.id, "attempt": j.attempts, "datasetVersion": dv.version, "contentHash": dv.content_hash, "trainCount": len(train_items), "holdoutCount": n, "hyperparams": r.params_json or {}, "epochs": epochs, "trainLossCurve": train_curve, "note": "受控测试 trainer：仅验证训练流程与状态机；不是真实训练，指标为合成值，不代表模型质量。"}
            csha = hashlib.sha256(json.dumps(simulation, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
            import tempfile
            cp_dir = os.environ.get("LOCAL_AI_LAB_TEST_TRAINER_DIR") or os.path.join(tempfile.gettempdir(), "self-ai-lab-controlled-test")
            os.makedirs(cp_dir, exist_ok=True)
            cp_path = os.path.join(cp_dir, f"controlled-test-job-{j.id}-attempt-{j.attempts}.json")
            with open(cp_path, "w", encoding="utf-8") as fh:
                json.dump({"manifest": simulation, "sha256": csha}, fh, ensure_ascii=False)
            j.checkpoint_path = cp_path
            j.checkpoint_sha256 = csha
            steps[1].update({"status": "done", "done": f"{total_steps} 个合成训练步骤完成；checkpoint {csha[:16]}…（合成，不是模型权重）"})
            steps.append(_training_step("evaluate", "留出集对比评测", "running", "按确定性合成评分对比训练前基线与候选结果。", "", "没有留出集评测就不能发布。", "保存评测结果与候选适配器"))
            _training_progress(j, "evaluate", steps)
            j.status = "evaluating"
            j.lease_expires_at = _now() + timedelta(minutes=15)
            _training_log(j, "evaluating", f"开始留出集对比评测：{n} 条留出样本；指标为受控测试合成值")
            db.commit()

            passed = bool(a_mean > b_mean and a_loss < b_loss)
            ev = {"simulated": True, "isTest": True, "trainer": "controlled_test", "scriptVersion": CONTROLLED_TEST_TRAINER_VERSION, "metricName": "controlled_holdout_fidelity_score", "note": "受控测试合成指标，不是真实模型质量评估。", "holdoutCount": n, "baseline": {"score": b_mean, "loss": b_loss}, "candidate": {"score": a_mean, "loss": a_loss}, "deltaScore": round(a_mean - b_mean, 4), "passed": passed, "samples": sample_scores}
            j.metrics_json = {"simulated": True, "isTest": True, "trainer": "controlled_test", "scriptVersion": CONTROLLED_TEST_TRAINER_VERSION, "trainingLog": train_curve, "checkpointSha256": csha, "evaluation": ev}
            stats = {"epochs": epochs, "trainSteps": total_steps, "trainCount": len(train_items), "holdoutCount": n, "baselineScore": b_mean, "candidateScore": a_mean, "deltaScore": round(a_mean - b_mean, 4)}
            j.progress_json = {"current": "finalize", "updatedAt": iso(_now()), "stats": stats, "steps": [dict(x) for x in steps]}
            if not passed:
                raise ValueError("受控测试留出评测未通过，不能发布适配器")

            existing = db.query(AiLabAdapter).filter(AiLabAdapter.user_id == j.user_id, AiLabAdapter.training_job_id == j.id).first()
            if not existing:
                db.add(AiLabAdapter(user_id=j.user_id, name=f"controlled-test-adapter-job-{j.id}", training_job_id=j.id, base_model=r.base_model or "controlled-test", status="candidate", checkpoint_path=cp_path, checkpoint_sha256=csha, metrics_json={"evaluation": ev, "simulated": True, "isTest": True}, is_active=False))
            steps[2].update({"status": "done", "done": f"留出集 {n} 条：基线 {b_mean} → 候选 {a_mean}（合成指标，通过）"})
            steps.append(_training_step("finalize", "归档 checkpoint 与候选适配器", "done", "保存已确认的评测结果与可发布候选适配器。", "评测通过，草稿任务完成；发布需要用户确认。", "发布前仍是候选，不影响任何真实模型。", "用户确认后发布测试适配器，可一键回滚"))
            _training_progress(j, "finalize", steps)
            j.status = "succeeded"
            j.finished_at = _now()
            j.lease_expires_at = None
            _training_log(j, "succeeded", "受控测试训练流程完成：留出评测通过，已生成候选适配器（未发布）")
            db.commit()
        except Exception as exc:
            db.rollback()
            j = db.get(AiLabTrainingJob, job_id)
            if not j:
                return
            j.status = "failed"
            j.error = str(exc) or "受控测试训练失败"
            j.finished_at = _now()
            j.lease_expires_at = None
            _training_log(j, "failed", f"受控测试训练失败：{j.error}", "error")
            db.commit()


def reconcile_training_jobs(db: Session, user_id: Optional[int] = None) -> int:
    """把租约已过期的活动训练任务如实标为 interrupted，绝不永远显示运行中。"""
    now = _now()
    q = db.query(AiLabTrainingJob).filter(AiLabTrainingJob.status.in_(_TRAINING_ACTIVE_STATES), AiLabTrainingJob.lease_expires_at.isnot(None), AiLabTrainingJob.lease_expires_at < now)
    if user_id is not None:
        q = q.filter(AiLabTrainingJob.user_id == user_id)
    changed = 0
    for j in q.all():
        j.status = "interrupted"
        j.error = "训练执行进程中断：租约已过期，可查看 checkpoint 后重试。"
        j.finished_at = now
        j.lease_expires_at = None
        _training_log(j, "interrupted", "训练租约过期，标记为 interrupted；不会继续显示运行中", "warning")
        changed += 1
    if changed:
        db.commit()
    return changed


def retry_training_job(db: Session, user: Any, job_id: int) -> AiLabTrainingJob:
    j = db.get(AiLabTrainingJob, job_id)
    if not j or j.user_id != user.id:
        raise LookupError("训练任务不存在")
    if j.status not in ("failed", "cancelled", "interrupted"):
        raise ValueError("只有失败、已取消或已中断的训练任务可以重试")
    if not trainer_state().get("available"):
        raise ValueError("训练器不可用，不能重试训练任务")
    j.status = "queued"
    j.error = ""
    j.blocked_reason = ""
    j.cancel_requested = False
    j.finished_at = None
    j.lease_expires_at = _now() + timedelta(minutes=15)
    _training_log(j, "retry", f"用户发起重试，从已有 checkpoint/数据集重排队（第 {(j.attempts or 0) + 1} 次尝试）", "info")
    db.commit()
    db.refresh(j)
    return j


def publish_training_adapter(db: Session, user: Any, job_id: int, name: Optional[str] = None) -> AiLabAdapter:
    j = db.get(AiLabTrainingJob, job_id)
    if not j or j.user_id != user.id:
        raise LookupError("训练任务不存在")
    if j.status != "succeeded":
        raise ValueError("只有成功完成的任务才能发布适配器")
    ev = (j.metrics_json or {}).get("evaluation") or {}
    if not ev.get("passed"):
        raise ValueError("留出集评测未通过，不能发布适配器")
    a = db.query(AiLabAdapter).filter(AiLabAdapter.user_id == user.id, AiLabAdapter.training_job_id == j.id).order_by(AiLabAdapter.id.desc()).first()
    if not a:
        recipe = db.get(AiLabTrainingRecipe, j.recipe_id)
        a = AiLabAdapter(user_id=user.id, name=f"controlled-test-adapter-job-{j.id}", training_job_id=j.id, base_model=(recipe.base_model if recipe else "controlled-test"), status="candidate", checkpoint_path=j.checkpoint_path, checkpoint_sha256=j.checkpoint_sha256, metrics_json={"evaluation": ev, "simulated": True, "isTest": True}, is_active=False)
        db.add(a)
    newname = _trim(name or a.name or f"controlled-test-adapter-job-{j.id}", 200).strip()
    if not newname:
        raise ValueError("适配器名称不能为空")
    others = db.query(AiLabAdapter).filter(AiLabAdapter.user_id == user.id, AiLabAdapter.is_active.is_(True), AiLabAdapter.id != a.id).all()
    for o in others:
        o.is_active = False
        o.status = "superseded"
    a.name = newname
    a.status = "published"
    a.is_active = True
    a.published_at = _now()
    a.rolled_back_at = None
    a.checkpoint_path = j.checkpoint_path
    a.checkpoint_sha256 = j.checkpoint_sha256
    a.metrics_json = {"evaluation": ev, "simulated": True, "isTest": True}
    _training_log(j, "publish", "用户已确认：发布受控测试适配器到 AI Lab 注册表（不会更改真实网关模型）")
    db.commit()
    db.refresh(a)
    return a


def rollback_training_adapter(db: Session, user: Any, adapter_id: int) -> AiLabAdapter:
    a = db.get(AiLabAdapter, adapter_id)
    if not a or a.user_id != user.id:
        raise LookupError("适配器不存在")
    if not a.is_active:
        raise ValueError("该适配器当前未启用，无需回滚")
    a.is_active = False
    a.status = "rolled_back"
    a.rolled_back_at = _now()
    j = db.get(AiLabTrainingJob, a.training_job_id) if a.training_job_id else None
    if j:
        _training_log(j, "rollback", "用户一键回滚：受控测试适配器不再启用（不会更改真实网关模型）", "warning")
    db.commit()
    db.refresh(a)
    return a


def adapter_dict(a: AiLabAdapter) -> Dict[str, Any]:
    return {"id": a.id, "name": a.name, "trainingJobId": a.training_job_id, "baseModel": a.base_model or "", "status": a.status, "checkpointPath": a.checkpoint_path or "", "checkpointSha256": a.checkpoint_sha256 or "", "metrics": a.metrics_json or {}, "isActive": bool(a.is_active), "createdAt": iso(a.created_at), "publishedAt": iso(a.published_at), "rolledBackAt": iso(a.rolled_back_at)}


def overview(db: Session, user: Any) -> Dict[str, Any]:
    gw = probe_gateway(db)
    since = None
    gw_summary = {k: gw.get(k) for k in ("online", "state", "reason", "lastOnlineAt", "staleSnapshot", "latencyMs")}
    return {
        "gateway": gw_summary,
        "trainer": trainer_state(),
        "counts": {"presets": db.query(AiLabPreset).filter(AiLabPreset.user_id == user.id).count(), "runs": db.query(AiLabRun).filter(AiLabRun.user_id == user.id).count(), "datasets": db.query(AiLabDataset).filter(AiLabDataset.user_id == user.id).count(), "recipes": db.query(AiLabTrainingRecipe).filter(AiLabTrainingRecipe.user_id == user.id).count(), "trainingJobs": db.query(AiLabTrainingJob).filter(AiLabTrainingJob.user_id == user.id).count(), "adapters": db.query(AiLabAdapter).filter(AiLabAdapter.user_id == user.id).count()},
        "parameters": parameter_schema(db),
        "recentRuns": [run_dict(r) for r in db.query(AiLabRun).filter(AiLabRun.user_id == user.id).order_by(AiLabRun.id.desc()).limit(5).all()],
    }
