"""
AI 能力接口

包含：
  - 服务商 / API Key 管理（增删改查、设默认、连通性测试）
  - 全局对话参数配置
  - 对话（非流式 + SSE 流式），自动落库会话与用量
  - 会话列表 / 历史 / 重命名 / 删除
  - 用量统计（总览、按天、按模型、明细）

上游协议为 OpenAI 兼容： POST {base_url}/v1/chat/completions
"""

import json
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import is_superuser, require_perm
from app.models.ai import AiApproval, AiApprovalLease, AiArtifact, AiConfig, AiConversation, AiExpert, AiMessage, AiProvider, AiQuestion, AiRun, AiRunContext, AiRunStep, AiUsage, AiWriteAction
from app.models.user import User
from app.services import ai_prompt_preview, ai_prompt_registry, ai_provider_catalog
from app.utils.response import fail_response, success_response

router = APIRouter()

DEFAULT_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3-8b"
DEFAULT_SYSTEM_PROMPT = "你是一个乐于助人的助手。"


# --------------------------------------------------------------------------
# 工具函数
# --------------------------------------------------------------------------


def _mask_key(key: Optional[str]) -> str:
    """API Key 脱敏：只暴露头尾"""
    if not key:
        return ""
    if len(key) <= 12:
        return "****"
    return f"{key[:10]}****{key[-4:]}"


def _provider_dict(p: AiProvider) -> Dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "baseUrl": p.base_url,
        "apiKeyMask": _mask_key(p.api_key),
        "protocol": p.protocol or "openai",
        "model": p.model,
        "enabled": bool(p.enabled),
        "isDefault": bool(p.is_default),
        "models": ai_provider_catalog.provider_model_items(p),
        "modelsPreset": ai_provider_catalog.provider_preset_names(p),
        "available": ai_provider_catalog.provider_availability(p)[0],
        "availabilityReason": ai_provider_catalog.provider_availability(p)[1],
        "remark": p.remark,
        "createTime": p.create_time.strftime("%Y-%m-%d %H:%M:%S")
        if p.create_time
        else None,
    }


def _get_config(db: Session) -> AiConfig:
    cfg = db.query(AiConfig).filter(AiConfig.id == 1).first()
    if not cfg:
        cfg = AiConfig(
            id=1,
            system_prompt=DEFAULT_SYSTEM_PROMPT,
            model=DEFAULT_MODEL,
            temperature=0.8,
            top_p=0.95,
            top_k=40,
            min_p=0.05,
            repeat_penalty=1.1,
            repeat_last_n=256,
            max_tokens=512,
            stream=False,
        )
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def _config_dict(c: AiConfig) -> Dict[str, Any]:
    return {
        "systemPrompt": c.system_prompt,
        "model": c.model,
        "temperature": c.temperature,
        "topP": c.top_p,
        "topK": c.top_k,
        "minP": c.min_p,
        "repeatPenalty": c.repeat_penalty,
        "repeatLastN": c.repeat_last_n,
        "maxTokens": c.max_tokens,
        "stream": bool(c.stream),
        "extra": c.extra or {},
    }


def _pick_provider(
    db: Session, provider_id: Optional[int]
) -> Optional[AiProvider]:
    """选服务商：指定 > 默认 > 第一个可用。已绑定但停用的服务商抛错，绝不换别家。"""
    return ai_provider_catalog.resolve_provider(db, provider_id)


def _build_payload(
    cfg: AiConfig,
    provider: AiProvider,
    messages: List[Dict[str, str]],
    overrides: Optional[Dict[str, Any]] = None,
    stream: bool = False,
) -> Dict[str, Any]:
    """按 llama.cpp / OpenAI 兼容协议组装请求体"""
    overrides = overrides or {}
    payload: Dict[str, Any] = {
        "model": overrides.get("model") or cfg.model or provider.model or DEFAULT_MODEL,
        "messages": messages,
        "temperature": overrides.get("temperature", cfg.temperature),
        "top_p": overrides.get("topP", cfg.top_p),
        "top_k": overrides.get("topK", cfg.top_k),
        "min_p": overrides.get("minP", cfg.min_p),
        "repeat_penalty": overrides.get("repeatPenalty", cfg.repeat_penalty),
        "repeat_last_n": overrides.get("repeatLastN", cfg.repeat_last_n),
        "max_tokens": overrides.get("maxTokens", cfg.max_tokens),
        "stream": stream,
    }
    if cfg.extra:
        payload.update(cfg.extra)
    return payload


def _record_usage(
    db: Session,
    user: Optional[User],
    provider: Optional[AiProvider],
    model: str,
    usage: Dict[str, Any],
    latency_ms: int,
    scene: str = "chat",
    status: str = "success",
    error_msg: Optional[str] = None,
) -> AiUsage:
    row = AiUsage(
        user_id=user.id if user else None,
        provider_id=provider.id if provider else None,
        provider_name=provider.name if provider else None,
        model=model,
        scene=scene,
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
        total_tokens=int(usage.get("total_tokens") or 0),
        latency_ms=latency_ms,
        status=status,
        error_msg=(error_msg or "")[:500] or None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _chat_params(payload: Dict[str, Any]) -> Dict[str, Any]:
    """从 payload 提取上游参数（去掉 model/messages/stream，只保留通用项）"""
    allow = {"temperature", "top_p", "top_k", "max_tokens", "stop"}
    return {k: v for k, v in payload.items() if k in allow and v is not None}


async def _upstream_chat(provider: AiProvider, payload: Dict[str, Any], timeout: float = 180.0):
    """按 provider.protocol 调用上游，返回 (text, usage)"""
    from app.core.ai_client import call

    return await call(
        provider,
        payload.get("model") or DEFAULT_MODEL,
        payload.get("messages") or [],
        _chat_params(payload),
        timeout,
    )


def _extract_reply(data: Dict[str, Any]) -> str:
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        return ""


# --------------------------------------------------------------------------
# 服务商 / API Key 管理
# --------------------------------------------------------------------------


@router.get("/providers", summary="服务商列表", dependencies=[Depends(require_perm("ai.manage.view"))])
def list_providers(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    rows = db.query(AiProvider).order_by(AiProvider.id).all()
    return success_response(data=[_provider_dict(p) for p in rows])


@router.get("/providers/available", summary="当前用户可用的模型服务商与模型目录")
def list_available_providers(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    """唯一可用模型来源：服务端过滤停用/配置不完整的服务商，前端不再自行猜。"""
    return success_response(data=ai_provider_catalog.available_catalog(db))


@router.post("/providers", summary="新增服务商 / API Key", dependencies=[Depends(require_perm("ai.manage.create"))])
def create_provider(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    name = (body.get("name") or "").strip()
    api_key = (body.get("apiKey") or "").strip()
    if not name or not api_key:
        return fail_response(message="名称和 API Key 不能为空", code=4000)
    if db.query(AiProvider).filter(AiProvider.name == name).first():
        return fail_response(message="名称已存在", code=4001)

    row = AiProvider(
        name=name,
        base_url=(body.get("baseUrl") or DEFAULT_BASE_URL).strip(),
        api_key=api_key,
        model=(body.get("model") or DEFAULT_MODEL).strip(),
        protocol=(body.get("protocol") or "openai").strip(),
        enabled=1 if body.get("enabled", True) else 0,
        is_default=1 if body.get("isDefault") else 0,
        remark=body.get("remark"),
    )
    if row.is_default:
        db.query(AiProvider).update({AiProvider.is_default: 0})
    db.add(row)
    db.commit()
    db.refresh(row)
    _MODEL_CACHE.clear()
    return success_response(data=_provider_dict(row), message="新增成功")


@router.put("/providers/{provider_id}", summary="修改服务商", dependencies=[Depends(require_perm("ai.manage.update"))])
def update_provider(
    provider_id: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(AiProvider).filter(AiProvider.id == provider_id).first()
    if not row:
        return fail_response(message="服务商不存在", code=4004)

    if body.get("name"):
        row.name = body["name"].strip()
    if body.get("baseUrl"):
        row.base_url = body["baseUrl"].strip()
    if body.get("apiKey"):
        row.api_key = body["apiKey"].strip()
    if body.get("model"):
        row.model = body["model"].strip()
    if body.get("protocol"):
        row.protocol = body["protocol"].strip()
    if "enabled" in body:
        row.enabled = 1 if body["enabled"] else 0
    if body.get("remark") is not None:
        row.remark = body["remark"]
    if body.get("isDefault"):
        db.query(AiProvider).update({AiProvider.is_default: 0})
        row.is_default = 1

    db.commit()
    db.refresh(row)
    _MODEL_CACHE.clear()
    return success_response(data=_provider_dict(row), message="修改成功")


@router.delete("/providers/{provider_id}", summary="删除服务商", dependencies=[Depends(require_perm("ai.manage.delete"))])
def delete_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(AiProvider).filter(AiProvider.id == provider_id).first()
    if not row:
        return fail_response(message="服务商不存在", code=4004)
    db.delete(row)
    db.commit()
    _MODEL_CACHE.clear()
    return success_response(message="删除成功")


# 模型列表缓存：{provider_id: (expire_ts, payload)}
_MODEL_CACHE: dict = {}
_MODEL_TTL = 300


def _parse_models(data: dict) -> list:
    """把各家 /v1/models 的返回统一成 {id, name, context, domain, tags}"""
    items = data.get("data") or data.get("models") or []
    out = []
    for m in items:
        mid = m.get("id") or m.get("name") or m.get("model")
        if not mid:
            continue
        low = str(mid).lower()
        domain = m.get("domain") or ""
        # 过滤掉非对话模型
        if "embedding" in low or domain in ("VideoGeneration", "ImageGeneration"):
            continue
        modalities = m.get("modalities") or {}
        outs = modalities.get("output_modalities") or ["text"]
        task = m.get("task_type") or []
        if "text" not in outs and not any("chat" in str(t) for t in task):
            continue
        ctx = m.get("context_window") or m.get("context_length") or m.get("max_input_tokens")
        tags = []
        if domain:
            tags.append(domain)
        if modalities.get("input_modalities") and "image" in modalities["input_modalities"]:
            tags.append("多模态")
        if m.get("features", {}).get("tools", {}).get("function_calling"):
            tags.append("tools")
        out.append(
            {
                "id": str(mid),
                "name": m.get("name") or str(mid),
                "context": ctx,
                "domain": domain,
                "tags": tags,
            }
        )
    # 去重（同名模型有多个版本号时，保留最新 created 的）
    seen, uniq = set(), []
    for m in out:
        if m["id"] in seen:
            continue
        seen.add(m["id"])
        uniq.append(m)
    return uniq


@router.get(
    "/providers/{provider_id}/models",
    summary="查询服务商可用模型",
    dependencies=[Depends(require_perm("ai.manage.view"))],
)
async def list_provider_models(
    provider_id: int,
    refresh: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """查询上游 /v1/models 仅作补充；停用服务商直接拒绝，回退只用保存的模型清单。"""
    import time as _time

    now = _time.time()
    row = db.get(AiProvider, provider_id)
    if not row:
        return fail_response(message="服务商不存在", code=4004)
    ok, reason = ai_provider_catalog.provider_availability(row)
    if not ok:
        return fail_response(message=reason, code=4003)

    version = ai_provider_catalog.catalog_version(db)
    cached = _MODEL_CACHE.get(provider_id)
    if (
        not refresh
        and isinstance(cached, tuple)
        and len(cached) == 2
        and cached[0] > now
        and isinstance(cached[1], dict)
        and cached[1].get("version") == version
    ):
        return success_response(data=cached[1].get("payload"))

    base = row.base_url.rstrip("/")
    header_variants = [
        {"Authorization": f"Bearer {row.api_key}"},
        {"x-api-key": row.api_key, "anthropic-version": "2023-06-01"},
    ]

    models: list = []
    error_text = ""
    async with httpx.AsyncClient(timeout=25) as client:
        for headers in header_variants:
            try:
                resp = await client.get(f"{base}/v1/models", headers=headers)
                if resp.status_code >= 400:
                    error_text = f"{resp.status_code}"
                    continue
                models = _parse_models(resp.json())
                if models:
                    break
            except Exception as e:  # noqa: BLE001
                error_text = str(e)[:120]

    fallback_flag = not bool(models)
    if fallback_flag:
        models = [
            {**item, "tags": ["已保存"]}
            for item in ai_provider_catalog.provider_model_items(row)
        ]
    elif row.model and row.model not in [m["id"] for m in models]:
        models.insert(
            0,
            {"id": row.model, "name": row.model, "context": None, "domain": "", "tags": ["默认"]},
        )

    payload = {
        "models": models,
        "default": row.model,
        "protocol": row.protocol or "openai",
        "count": len(models),
        "fallback": fallback_flag,
        "catalogVersion": version,
        "error": error_text[:120] if fallback_flag else "",
    }
    _MODEL_CACHE[provider_id] = (now + _MODEL_TTL, {"version": version, "payload": payload})
    return success_response(data=payload)

@router.post("/providers/{provider_id}/default", summary="设为默认服务商", dependencies=[Depends(require_perm("ai.manage.update"))])
def set_default_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(AiProvider).filter(AiProvider.id == provider_id).first()
    if not row:
        return fail_response(message="服务商不存在", code=4004)
    db.query(AiProvider).update({AiProvider.is_default: 0})
    row.is_default = 1
    db.commit()
    _MODEL_CACHE.clear()
    return success_response(message="已设为默认")


@router.post("/providers/{provider_id}/test", summary="测试服务商连通性", dependencies=[Depends(require_perm("ai.manage.update"))])
async def test_provider(
    provider_id: int,
    body: Optional[Dict[str, Any]] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(AiProvider).filter(AiProvider.id == provider_id).first()
    if not row:
        return fail_response(message="服务商不存在", code=4004)

    body = body or {}
    prompt = body.get("prompt") or "你好，请用一句话回复"
    model = body.get("model") or row.model or DEFAULT_MODEL
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.7,
        "max_tokens": 64,
        "stream": False,
    }

    started = time.time()
    try:
        reply, usage = await _upstream_chat(row, payload)
        latency = int((time.time() - started) * 1000)
        _record_usage(db, current_user, row, model, usage, latency, scene="test")
        return success_response(
            data={
                "ok": True,
                "latencyMs": latency,
                "reply": reply,
                "model": model,
                "usage": usage,
            },
            message="连接成功",
        )
    except Exception as e:  # noqa: BLE001
        latency = int((time.time() - started) * 1000)
        _record_usage(
            db,
            current_user,
            row,
            model,
            {},
            latency,
            scene="test",
            status="error",
            error_msg=str(e),
        )
        return fail_response(message=f"连接失败: {e}", code=5001)


# --------------------------------------------------------------------------
# 全局配置
# --------------------------------------------------------------------------


@router.get("/config", summary="获取对话参数配置", dependencies=[Depends(require_perm("ai.settings.view"))])
def get_config(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    cfg = _get_config(db)
    return success_response(data=_config_dict(cfg))


@router.put("/config", summary="保存对话参数配置", dependencies=[Depends(require_perm("ai.settings.update"))])
def update_config(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cfg = _get_config(db)
    mapping = {
        "systemPrompt": "system_prompt",
        "model": "model",
        "temperature": "temperature",
        "topP": "top_p",
        "topK": "top_k",
        "minP": "min_p",
        "repeatPenalty": "repeat_penalty",
        "repeatLastN": "repeat_last_n",
        "maxTokens": "max_tokens",
        "stream": "stream",
        "extra": "extra",
    }
    for key, attr in mapping.items():
        if key in body:
            setattr(cfg, attr, body[key])
    db.commit()
    db.refresh(cfg)
    return success_response(data=_config_dict(cfg), message="保存成功")


# --------------------------------------------------------------------------
# 对话
# --------------------------------------------------------------------------


def _prepare_messages(
    db: Session,
    cfg: AiConfig,
    user: User,
    body: Dict[str, Any],
    conversation: Optional[AiConversation],
) -> List[Dict[str, str]]:
    """组装 messages：系统提示 + 历史 + 本次输入"""
    messages: List[Dict[str, str]] = []
    system_prompt = body.get("systemPrompt")
    if system_prompt is None:
        system_prompt = cfg.system_prompt
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    if conversation:
        history = (
            db.query(AiMessage)
            .filter(AiMessage.conversation_id == conversation.id)
            .order_by(AiMessage.id)
            .all()
        )
        for m in history[-20:]:
            messages.append({"role": m.role, "content": m.content})
    else:
        for m in body.get("history") or []:
            role = m.get("role")
            content = m.get("content")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})

    content = (body.get("content") or "").strip()
    if content:
        messages.append({"role": "user", "content": content})
    return messages


def _ensure_conversation(
    db: Session,
    user: User,
    body: Dict[str, Any],
    provider: AiProvider,
    model: str,
) -> AiConversation:
    conv_id = body.get("conversationId")
    if conv_id:
        conv = (
            db.query(AiConversation)
            .filter(
                AiConversation.id == conv_id, AiConversation.user_id == user.id
            )
            .first()
        )
        if conv:
            return conv
    conv = AiConversation(
        user_id=user.id,
        provider_id=provider.id if provider else None,
        model=model,
        title=(body.get("content") or "新对话")[:50],
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def _expert_skill_usable(skill: Any) -> bool:
    if skill is None or not skill.enabled:
        return False
    from app.services.ai_octop_catalog import skill_metadata

    return skill_metadata(skill.code or "").get("adapter") != "unavailable"


def _resolve_expert_skill(db: Session, expert: AiExpert, current_user: User):
    """解析专家的可用技能：默认优先，停用/外部运行时则按目录顺序回退。"""
    from app.models.ai import AiSkill
    from app.services.ai_octop_catalog import OCTOP_EXPERTS_BY_CODE

    codes: List[str] = []
    if expert.default_skill_code:
        codes.append(expert.default_skill_code)
    catalog_entry = OCTOP_EXPERTS_BY_CODE.get(expert.code) or {}
    codes.extend(str(code) for code in (catalog_entry.get("skill_codes") or []) if code)
    # 去重但保留目录顺序；只返回对当前用户可见、已启用且可原生执行的技能。
    codes = list(dict.fromkeys(codes))
    if not codes:
        return None
    rows = db.query(AiSkill).filter(AiSkill.code.in_(codes)).all()
    by_code = {row.code: row for row in rows}
    for code in codes:
        candidate = by_code.get(code)
        if not _expert_skill_usable(candidate):
            continue
        if (
            bool(candidate.builtin)
            or candidate.owner_id == current_user.id
            or is_superuser(current_user, db)
        ):
            return candidate
    return None


class _ChatInputError(Exception):
    def __init__(self, message: str, code: int = 4000):
        super().__init__(message)
        self.message = message
        self.code = code


def _agent_sse_response(
    *,
    user_id: int,
    conv_id: int,
    provider_snapshot,
    model: str,
    messages: List[Dict[str, Any]],
    params: Dict[str, Any],
    user_content: str,
    provider_id: Optional[int],
    provider_name: Optional[str],
    extra_instructions: Optional[str],
    allowed_tool_names: Optional[List[str]],
    skill_meta: Optional[Dict[str, Any]],
    expert_meta: Optional[Dict[str, Any]],
    expert_hash: str,
):
    from app.services import ai_agent
    from app.services import ai_runtime

    async def event_generator():
        started = time.time()
        runner = ai_runtime.agent_runner_for(provider_snapshot)
        try:
            async for event in runner(
                user_id=user_id,
                conversation_id=conv_id,
                provider=provider_snapshot,
                model=model,
                messages=messages,
                params=params,
                user_content=user_content,
                provider_id=provider_id,
                provider_name=provider_name,
                started=started,
                extra_instructions=extra_instructions,
                allowed_tool_names=allowed_tool_names,
                skill_meta=skill_meta,
                expert_meta=expert_meta,
                expert_hash=expert_hash,
            ):
                yield ai_agent.sse_event(event)
        except Exception as exc:  # noqa: BLE001
            yield ai_agent.sse_event(
                {
                    "type": "error",
                    "error": "Agent 执行失败："
                    + ai_agent.safe_exception_text(exc, [provider_snapshot.api_key]),
                    "conversationId": conv_id,
                }
            )
            yield ai_agent.sse_event(
                {
                    "type": "done",
                    "done": True,
                    "conversationId": conv_id,
                    "latencyMs": int((time.time() - started) * 1000),
                    "usage": {},
                }
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _chat_sse_response(
    *,
    user_id: int,
    conv_id: int,
    provider,
    provider_id: Optional[int],
    provider_name: Optional[str],
    model: str,
    messages: List[Dict[str, Any]],
    params: Dict[str, Any],
    user_content: str,
):
    async def event_generator():
        collected: List[str] = []
        usage: Dict[str, Any] = {}
        started = time.time()
        status = "success"
        error_msg = None
        try:
            from app.core.ai_client import stream as ai_stream

            async for delta, final_usage in ai_stream(provider, model, messages, params):
                if final_usage is not None:
                    usage = final_usage
                if delta:
                    collected.append(delta)
                    yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
        except Exception as e:  # noqa: BLE001
            status = "error"
            error_msg = str(e)
            yield f"data: {json.dumps({'error': str(e), 'conversationId': conv_id}, ensure_ascii=False)}\n\n"
        finally:
            latency = int((time.time() - started) * 1000)
            reply = "".join(collected)
            if not usage and reply:
                usage = {
                    "prompt_tokens": len(user_content),
                    "completion_tokens": len(reply),
                    "total_tokens": len(user_content) + len(reply),
                    "estimated": True,
                }
            try:
                from app.core.database import SessionLocal

                s = SessionLocal()
                s.add(AiMessage(conversation_id=conv_id, user_id=user_id, role="user", content=user_content))
                s.add(AiMessage(conversation_id=conv_id, user_id=user_id, role="assistant", content=reply,
                               tokens=int(usage.get("completion_tokens") or 0), latency_ms=latency))
                conv2 = s.query(AiConversation).filter(AiConversation.id == conv_id).first()
                if conv2:
                    conv2.message_count = (conv2.message_count or 0) + 2
                s.add(AiUsage(
                    user_id=user_id, provider_id=provider_id, provider_name=provider_name,
                    model=model, scene="chat", prompt_tokens=int(usage.get("prompt_tokens") or 0),
                    completion_tokens=int(usage.get("completion_tokens") or 0),
                    total_tokens=int(usage.get("total_tokens") or 0), latency_ms=latency,
                    status=status, error_msg=(error_msg or "")[:500] or None,
                ))
                s.commit()
                s.close()
            except Exception as e:  # noqa: BLE001
                print(f"保存流式对话失败: {e}")
            yield "data: " + json.dumps(
                {"done": True, "conversationId": conv_id, "latencyMs": latency, "usage": usage},
                ensure_ascii=False,
            ) + "\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _preview_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for idx, message in enumerate(messages):
        role = str(message.get("role") or "")
        content = str(message.get("content") or "")
        if role == "system":
            tag = "系统提示（最终合并文本）"
        elif idx == len(messages) - 1 and role == "user":
            tag = "本次用户输入（含本次指令）"
        elif role == "assistant":
            tag = "历史回答"
        else:
            tag = "历史用户输入"
        out.append({"index": idx + 1, "role": role, "label": tag, "chars": len(content), "content": content})
    return out


def _preview_agent_body(body: Dict[str, Any], db: Session, current_user: User) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Build exactly the messages that the agent runtime is allowed to send."""
    from app.services import ai_agent, ai_runtime
    from app.api.v1 import ai_platform
    from app.services import ai_experts

    cfg = _get_config(db)
    try:
        provider = _pick_provider(db, body.get("providerId"))
    except ai_provider_catalog.ProviderUnavailableError as exc:
        raise _ChatInputError(str(exc), 4003)
    if not provider:
        raise _ChatInputError("还没有配置可用的服务商，请先到 AI 管理添加", 4002)
    model = body.get("model") or provider.model or cfg.model
    expert = None
    expert_meta = None
    expert_hash = ""
    expert_id_input = body.get("expertId")
    if expert_id_input not in (None, "", 0, "0"):
        ai_platform.ensure_builtins(db)
        ai_experts.ensure_builtin_experts(db)
        try:
            expert_pk = int(expert_id_input)
        except (TypeError, ValueError):
            raise _ChatInputError("专家不存在或不可用", 4004)
        expert = db.get(AiExpert, expert_pk)
        if expert is None or not expert.enabled:
            raise _ChatInputError("专家不存在或不可用", 4004)
        expert_meta = {"id": expert.id, "name": expert.name, "emoji": expert.emoji,
                       "code": expert.code, "version": expert.version}
        expert_hash = expert.source_hash or ""
    skill = None
    skill_id_input = body.get("skillId")
    if skill_id_input not in (None, "", 0, "0"):
        from app.models.ai import AiSkill

        try:
            skill_pk = int(skill_id_input)
        except (TypeError, ValueError):
            raise _ChatInputError("技能不存在或不可用", 4004)
        skill = db.get(AiSkill, skill_pk)
        visible_skill = skill is not None and (
            bool(skill.builtin) or skill.owner_id == current_user.id or is_superuser(current_user, db)
        )
        if not visible_skill or not _expert_skill_usable(skill):
            raise _ChatInputError("技能不存在或不可用", 4004)
    elif expert is not None and expert.default_skill_code:
        skill = _resolve_expert_skill(db, expert, current_user)
        if skill is None:
            raise _ChatInputError("技能不存在或不可用", 4004)
    requested_conv_id = body.get("conversationId")
    existing_conv = None
    if requested_conv_id:
        existing_conv = db.query(AiConversation).filter(
            AiConversation.id == requested_conv_id, AiConversation.user_id == current_user.id
        ).first()
    messages = _prepare_messages(db, cfg, current_user, body, existing_conv)
    if not messages or messages[-1].get("role") != "user":
        raise _ChatInputError("对话内容不能为空", 4000)
    messages = [m for m in messages if m.get("role") == "system" or
                (isinstance(m.get("content"), str) and m["content"].strip())]
    if not messages or messages[-1].get("role") != "user":
        raise _ChatInputError("对话内容不能为空", 4000)
    messages = ai_agent.append_agent_system_prompt(messages)
    messages = ai_prompt_registry.append_personal_supplement(
        messages, ai_prompt_registry.personal_extra(db, current_user)
    )
    skill_allowed = list(skill.allowed_tools or []) if skill is not None else None
    skill_instructions = skill.instructions if skill is not None else None
    skill_meta = ({"id": skill.id, "title": skill.title, "code": skill.code, "version": skill.version}
                  if skill is not None else None)
    extra_instructions = skill_instructions
    if expert is not None:
        parts = [str(expert.instructions or "").strip()]
        if skill_instructions and str(skill_instructions).strip():
            parts.append("【技能指令】\n" + str(skill_instructions).strip())
        extra_instructions = "\n\n".join(p for p in parts if p) or None
    prepared = ai_runtime._prepare_messages(messages, extra_instructions)
    system_text, chat_messages = ai_runtime._split_messages(prepared)
    final_messages: List[Dict[str, Any]] = []
    if system_text:
        final_messages.append({"role": "system", "content": system_text})
    final_messages.extend(chat_messages)
    if not final_messages or final_messages[-1].get("role") != "user":
        raise _ChatInputError("对话内容不能为空", 4000)
    payload = _build_payload(cfg, provider, final_messages, body.get("overrides"), True)
    payload["model"] = model
    snapshot = {
        "schema": 1, "mode": "agent", "providerId": provider.id, "providerName": provider.name,
        "model": model, "messages": final_messages, "params": _chat_params(payload),
        "userContent": final_messages[-1]["content"],
        "conversationId": existing_conv.id if existing_conv else None,
        "skillAllowed": skill_allowed, "skillMeta": skill_meta, "expertMeta": expert_meta,
        "expertHash": expert_hash,
        "engine": ai_runtime.choose_agent_engine(provider),
    }
    base_names = ai_agent.agent_tool_names(db, current_user)
    if snapshot["engine"] == ai_runtime.RUNTIME_ENGINE:
        tool_names = ai_runtime._filter_runtime_tool_names(base_names, skill_allowed)
    else:
        tool_names = [n for n in base_names if skill_allowed is None or n in set(skill_allowed)]
    from app.api.v1 import ai_tools
    tool_meta = []
    for name in tool_names:
        info = ai_tools.TOOL_MAP.get(name) or {}
        tool_meta.append({"name": name, "title": info.get("title") or name,
                          "kind": info.get("kind") or "read",
                          "needsApproval": name in ai_tools.WRITE_TOOL_NAMES})
    view = {
        "engine": snapshot["engine"], "providerId": provider.id, "providerName": provider.name,
        "model": model, "messages": _preview_messages(final_messages),
        "messageCount": len(final_messages),
        "totalChars": sum(len(str(m.get("content") or "")) for m in final_messages),
        "params": snapshot["params"],
        "allowedToolNames": tool_names, "tools": tool_meta, "toolCount": len(tool_meta),
        "limits": {"maxModelRounds": ai_runtime.RUNTIME_MAX_MODEL_ROUNDS,
                   "maxToolCalls": ai_runtime.RUNTIME_MAX_TOOL_CALLS,
                   "timeoutSeconds": ai_runtime.RUNTIME_TIMEOUT_SECONDS},
        "expert": expert_meta, "skill": skill_meta,
        "warnings": [],
    }
    if skill is None:
        view["warnings"].append("未选择技能：将按当前账号已授权的 Agent 工具运行。")
    if ai_prompt_registry.user_confirm_chat(db, current_user):
        view["confirmRequired"] = True
    return snapshot, view


def _preview_chat_body(body: Dict[str, Any], db: Session, current_user: User) -> tuple[Dict[str, Any], Dict[str, Any]]:
    cfg = _get_config(db)
    try:
        provider = _pick_provider(db, body.get("providerId"))
    except ai_provider_catalog.ProviderUnavailableError as exc:
        raise _ChatInputError(str(exc), 4003)
    if not provider:
        raise _ChatInputError("还没有配置可用的服务商，请先到 AI 管理添加", 4002)
    model = body.get("model") or provider.model or cfg.model
    messages = _prepare_messages(db, cfg, current_user, body, None)
    if not messages or messages[-1].get("role") != "user":
        raise _ChatInputError("对话内容不能为空", 4000)
    messages = ai_prompt_registry.append_personal_supplement(
        messages, ai_prompt_registry.personal_extra(db, current_user)
    )
    conv = None
    if body.get("conversationId"):
        conv = db.query(AiConversation).filter(
            AiConversation.id == body.get("conversationId"), AiConversation.user_id == current_user.id
        ).first()
    payload = _build_payload(cfg, provider, messages, body.get("overrides"), True)
    payload["model"] = model
    snapshot = {
        "schema": 1, "mode": "chat", "providerId": provider.id, "providerName": provider.name,
        "model": model, "messages": messages, "params": _chat_params(payload),
        "userContent": messages[-1]["content"],
        "conversationId": conv.id if conv else None, "engine": "chat",
    }
    view = {
        "engine": "chat", "mode": "chat", "providerId": provider.id, "providerName": provider.name,
        "model": model, "messages": _preview_messages(messages), "messageCount": len(messages),
        "totalChars": sum(len(str(m.get("content") or "")) for m in messages),
        "params": snapshot["params"],
        "allowedToolNames": [], "tools": [], "toolCount": 0, "limits": {"timeoutSeconds": 180},
        "warnings": ["普通对话模式未启用 Agent 工具。需要读取或调用工具时请使用 Agent 工具。"],
    }
    return snapshot, view


async def _chat_stream_confirmed(snapshot: Dict[str, Any], db: Session, current_user: User):
    from app.services import ai_agent

    try:
        provider = _pick_provider(db, snapshot.get("providerId"))
    except ai_provider_catalog.ProviderUnavailableError as exc:
        return fail_response(message=str(exc), code=4003)
    if not provider:
        return fail_response(message="还没有配置可用的服务商，请先到 AI 管理添加", code=4002)
    model = str(snapshot.get("model") or provider.model or "")
    messages = snapshot.get("messages") or []
    content = str(snapshot.get("userContent") or "")
    conv = _ensure_conversation(
        db, current_user,
        {"conversationId": snapshot.get("conversationId"), "content": content},
        provider, model,
    )
    params = dict(snapshot.get("params") or {})
    if snapshot.get("mode") == "agent":
        return _agent_sse_response(
            user_id=current_user.id, conv_id=conv.id, provider_snapshot=ai_agent.snapshot_provider(provider),
            model=model, messages=messages, params=params, user_content=content,
            provider_id=provider.id, provider_name=provider.name,
            extra_instructions=None,
            allowed_tool_names=snapshot.get("skillAllowed"),
            skill_meta=snapshot.get("skillMeta"),
            expert_meta=snapshot.get("expertMeta"), expert_hash=str(snapshot.get("expertHash") or ""),
        )
    return _chat_sse_response(
        user_id=current_user.id, conv_id=conv.id, provider=provider,
        provider_id=provider.id, provider_name=provider.name, model=model,
        messages=messages, params=params, user_content=content,
    )


@router.post("/chat/preview", summary="预览本次将发送的完整提示词（不发送）", dependencies=[Depends(require_perm("ai.chat.view"))])
def preview_chat(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mode = str(body.get("mode") or "chat").strip().lower()
    if mode not in ("chat", "agent"):
        return fail_response(message="不支持的对话模式，仅支持 chat 或 agent", code=4000)
    try:
        snapshot, view = (_preview_agent_body(body, db, current_user) if mode == "agent"
                          else _preview_chat_body(body, db, current_user))
        return success_response(data=ai_prompt_preview.create_preview(db, current_user, mode, snapshot, view))
    except _ChatInputError as exc:
        return fail_response(message=exc.message, code=exc.code)


async def _agent_chat_stream(
    body: Dict[str, Any],
    db: Session,
    current_user: User,
):
    """mode='agent'：只读工具调用闭环的 SSE 流（循环编排在 app.services.ai_agent）。"""
    from app.services import ai_agent
    from app.services import ai_runtime

    cfg = _get_config(db)
    try:
        provider = _pick_provider(db, body.get("providerId"))
    except ai_provider_catalog.ProviderUnavailableError as exc:
        return fail_response(message=str(exc), code=4003)
    if not provider:
        return fail_response(message="还没有配置可用的服务商，请先到 AI 管理添加", code=4002)

    model = body.get("model") or provider.model or cfg.model

    expert = None
    expert_meta = None
    expert_hash = ""
    expert_id_input = body.get("expertId")
    if expert_id_input not in (None, "", 0, "0"):
        # 专家只能由服务端内置注册表解析；绝不读取 body 自带的 instructions。
        from app.api.v1 import ai_platform
        from app.services import ai_experts

        ai_platform.ensure_builtins(db)
        ai_experts.ensure_builtin_experts(db)
        try:
            expert_pk = int(expert_id_input)
        except (TypeError, ValueError):
            return fail_response(message="专家不存在或不可用", code=4004)
        expert = db.get(AiExpert, expert_pk)
        if expert is None or not expert.enabled:
            return fail_response(message="专家不存在或不可用", code=4004)
        expert_meta = {
            "id": expert.id, "name": expert.name, "emoji": expert.emoji,
            "code": expert.code, "version": expert.version,
        }
        expert_hash = expert.source_hash or ""

    skill = None
    skill_id_input = body.get("skillId")
    if skill_id_input not in (None, "", 0, "0"):
        from app.models.ai import AiSkill

        try:
            skill_pk = int(skill_id_input)
        except (TypeError, ValueError):
            return fail_response(message="技能不存在或不可用", code=4004)
        skill = db.get(AiSkill, skill_pk)
        visible_skill = skill is not None and (
            bool(skill.builtin)
            or skill.owner_id == current_user.id
            or is_superuser(current_user, db)
        )
        if not visible_skill or not _expert_skill_usable(skill):
            return fail_response(message="技能不存在或不可用", code=4004)
    elif expert is not None and expert.default_skill_code:
        # 未显式选技能时默认优先；默认被停用或不可用时回退到该专家第一个可用配套，
        # 全部不可用则拒绝，绝不放宽为全量工具。
        skill = _resolve_expert_skill(db, expert, current_user)
        if skill is None:
            return fail_response(message="技能不存在或不可用", code=4004)

    # 已有会话以 DB 历史为准；新会话（或 conversationId 无效）才用客户端 history。
    existing_conv = None
    requested_conv_id = body.get("conversationId")
    if requested_conv_id:
        existing_conv = (
            db.query(AiConversation)
            .filter(
                AiConversation.id == requested_conv_id,
                AiConversation.user_id == current_user.id,
            )
            .first()
        )
    messages = _prepare_messages(db, cfg, current_user, body, existing_conv)
    if not messages or messages[-1].get("role") != "user":
        return fail_response(message="对话内容不能为空", code=4000)
    # 取消的运行可能留下空 assistant 内容；空的历史消息不能传给上游。
    messages = [
        m
        for m in messages
        if m.get("role") == "system"
        or (isinstance(m.get("content"), str) and m["content"].strip())
    ]
    if not messages or messages[-1].get("role") != "user":
        return fail_response(message="对话内容不能为空", code=4000)
    messages = ai_agent.append_agent_system_prompt(messages)
    messages = ai_prompt_registry.append_personal_supplement(
        messages, ai_prompt_registry.personal_extra(db, current_user)
    )

    provider_snapshot = ai_agent.snapshot_provider(provider)
    provider_id = provider.id
    provider_name = provider.name
    user_id = current_user.id

    conv = _ensure_conversation(db, current_user, body, provider, model)
    conv_id = conv.id

    payload = _build_payload(cfg, provider, messages, body.get("overrides"), True)
    payload["model"] = model
    user_content = messages[-1]["content"]
    skill_allowed = list(skill.allowed_tools or []) if skill is not None else None
    skill_instructions = skill.instructions if skill is not None else None
    skill_meta = (
        {"id": skill.id, "title": skill.title, "code": skill.code, "version": skill.version}
        if skill is not None
        else None
    )
    extra_instructions = skill_instructions
    if expert is not None:
        # 专家 persona 仅来自服务端种子；技能补充指令保留在独立段。
        parts = [str(expert.instructions or "").strip()]
        if skill_instructions and str(skill_instructions).strip():
            parts.append("【技能指令】\n" + str(skill_instructions).strip())
        extra_instructions = "\n\n".join(p for p in parts if p) or None

    async def event_generator():
        started = time.time()
        # Phase B：只有这里按开关/协议选择 Agent 引擎；未启用时保持 legacy 原路径。
        runner = ai_runtime.agent_runner_for(provider_snapshot)
        try:
            async for event in runner(
                user_id=user_id,
                conversation_id=conv_id,
                provider=provider_snapshot,
                model=model,
                messages=messages,
                params=_chat_params(payload),
                user_content=user_content,
                provider_id=provider_id,
                provider_name=provider_name,
                started=started,
                extra_instructions=extra_instructions,
                allowed_tool_names=skill_allowed,
                skill_meta=skill_meta,
                expert_meta=expert_meta,
                expert_hash=expert_hash,
            ):
                yield ai_agent.sse_event(event)
        except Exception as exc:  # noqa: BLE001
            # run_agent_events 已负责收尾；这里兜底极端情况并保持 SSE 契约。
            yield ai_agent.sse_event(
                {
                    "type": "error",
                    "error": "Agent 执行失败："
                    + ai_agent.safe_exception_text(exc, [provider_snapshot.api_key]),
                    "conversationId": conv_id,
                }
            )
            yield ai_agent.sse_event(
                {
                    "type": "done",
                    "done": True,
                    "conversationId": conv_id,
                    "latencyMs": int((time.time() - started) * 1000),
                    "usage": {},
                }
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _chat_nonstream_confirmed(
    snapshot: Dict[str, Any], db: Session, current_user: User
):
    """非流式发送只能使用已确认的提示词快照，不再重新组装消息。"""
    cfg = _get_config(db)
    try:
        provider = _pick_provider(db, snapshot.get("providerId"))
    except ai_provider_catalog.ProviderUnavailableError as exc:
        return fail_response(message=str(exc), code=4003)
    if not provider:
        return fail_response(message="还没有配置可用的服务商，请先到 AI 管理添加", code=4002)

    model = str(snapshot.get("model") or provider.model or cfg.model)
    messages = snapshot.get("messages") or []
    content = str(snapshot.get("userContent") or "")
    if not messages or messages[-1].get("role") != "user":
        return fail_response(message="对话内容不能为空", code=4000)
    conv = _ensure_conversation(
        db,
        current_user,
        {"conversationId": snapshot.get("conversationId"), "content": content},
        provider,
        model,
    )
    payload = {**(snapshot.get("params") or {}), "model": model, "messages": messages, "stream": False}
    started = time.time()
    try:
        reply, usage = await _upstream_chat(provider, payload)
    except Exception as exc:  # noqa: BLE001
        latency = int((time.time() - started) * 1000)
        _record_usage(db, current_user, provider, model, {}, latency, status="error", error_msg=str(exc))
        return fail_response(message=f"AI 调用失败: {exc}", code=5002)

    latency = int((time.time() - started) * 1000)
    db.add(AiMessage(conversation_id=conv.id, user_id=current_user.id, role="user", content=content))
    db.add(
        AiMessage(
            conversation_id=conv.id,
            user_id=current_user.id,
            role="assistant",
            content=reply,
            tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=latency,
        )
    )
    conv.message_count = (conv.message_count or 0) + 2
    conv.model = model
    conv.provider_id = provider.id
    db.commit()
    _record_usage(db, current_user, provider, model, usage, latency)
    return success_response(
        data={
            "conversationId": conv.id,
            "content": reply,
            "model": model,
            "latencyMs": latency,
            "usage": usage,
            "providerName": provider.name,
        },
        message="ok",
    )


@router.post("/chat", summary="AI 对话（非流式）", dependencies=[Depends(require_perm("ai.chat.view"))])
async def chat(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    preview_id = str(body.get("previewId") or "").strip()
    preview_digest = str(body.get("previewHash") or "").strip()
    if preview_id or preview_digest:
        try:
            snapshot = ai_prompt_preview.consume_preview(db, current_user, preview_id, preview_digest, "chat")
        except ai_prompt_preview.PreviewError as exc:
            return fail_response(message=exc.message, code=exc.code)
        return await _chat_nonstream_confirmed(snapshot, db, current_user)
    if ai_prompt_registry.user_confirm_chat(db, current_user):
        return fail_response(message="请先查看并确认本次将发送的提示词后再发送", code=4020)

    cfg = _get_config(db)
    try:
        provider = _pick_provider(db, body.get("providerId"))
    except ai_provider_catalog.ProviderUnavailableError as exc:
        return fail_response(message=str(exc), code=4003)
    if not provider:
        return fail_response(message="还没有配置可用的服务商，请先到 AI 管理添加", code=4002)

    model = body.get("model") or provider.model or cfg.model
    messages = _prepare_messages(db, cfg, current_user, body, None)
    if not messages or messages[-1]["role"] != "user":
        return fail_response(message="对话内容不能为空", code=4000)
    messages = ai_prompt_registry.append_personal_supplement(
        messages, ai_prompt_registry.personal_extra(db, current_user)
    )

    conv = _ensure_conversation(db, current_user, body, provider, model)

    payload = _build_payload(cfg, provider, messages, body.get("overrides"), False)
    payload["model"] = model

    started = time.time()
    try:
        reply, usage = await _upstream_chat(provider, payload)
    except Exception as e:  # noqa: BLE001
        latency = int((time.time() - started) * 1000)
        _record_usage(
            db,
            current_user,
            provider,
            model,
            {},
            latency,
            status="error",
            error_msg=str(e),
        )
        return fail_response(message=f"AI 调用失败: {e}", code=5002)

    latency = int((time.time() - started) * 1000)

    user_content = messages[-1]["content"]
    db.add(
        AiMessage(
            conversation_id=conv.id,
            user_id=current_user.id,
            role="user",
            content=user_content,
        )
    )
    db.add(
        AiMessage(
            conversation_id=conv.id,
            user_id=current_user.id,
            role="assistant",
            content=reply,
            tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=latency,
        )
    )
    conv.message_count = (conv.message_count or 0) + 2
    conv.model = model
    conv.provider_id = provider.id
    db.commit()

    _record_usage(db, current_user, provider, model, usage, latency)

    return success_response(
        data={
            "conversationId": conv.id,
            "content": reply,
            "model": model,
            "latencyMs": latency,
            "usage": usage,
            "providerName": provider.name,
        },
        message="ok",
    )


@router.post("/chat/stream", summary="AI 对话（SSE 流式）", dependencies=[Depends(require_perm("ai.chat.view"))])
async def chat_stream(
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mode = str(body.get("mode") or "chat").strip().lower()
    if mode not in ("chat", "agent"):
        return fail_response(message="不支持的对话模式，仅支持 chat 或 agent", code=4000)
    preview_id = str(body.get("previewId") or "").strip()
    preview_digest = str(body.get("previewHash") or "").strip()
    if preview_id or preview_digest:
        try:
            snapshot = ai_prompt_preview.consume_preview(db, current_user, preview_id, preview_digest, mode)
        except ai_prompt_preview.PreviewError as exc:
            return fail_response(message=exc.message, code=exc.code)
        return await _chat_stream_confirmed(snapshot, db, current_user)
    if ai_prompt_registry.user_confirm_chat(db, current_user):
        return fail_response(message="请先查看并确认本次将发送的提示词后再发送", code=4020)
    if mode == "agent":
        return await _agent_chat_stream(body, db, current_user)

    cfg = _get_config(db)
    try:
        provider = _pick_provider(db, body.get("providerId"))
    except ai_provider_catalog.ProviderUnavailableError as exc:
        return fail_response(message=str(exc), code=4003)
    if not provider:
        return fail_response(message="还没有配置可用的服务商，请先到 AI 管理添加", code=4002)

    model = body.get("model") or provider.model or cfg.model
    messages = _prepare_messages(db, cfg, current_user, body, None)
    if not messages or messages[-1]["role"] != "user":
        return fail_response(message="对话内容不能为空", code=4000)
    messages = ai_prompt_registry.append_personal_supplement(
        messages, ai_prompt_registry.personal_extra(db, current_user)
    )

    conv = _ensure_conversation(db, current_user, body, provider, model)
    payload = _build_payload(cfg, provider, messages, body.get("overrides"), True)
    payload["model"] = model

    user_content = messages[-1]["content"]
    conv_id = conv.id
    provider_id = provider.id
    provider_name = provider.name
    user_id = current_user.id

    async def event_generator():
        collected: List[str] = []
        usage: Dict[str, Any] = {}
        started = time.time()
        status = "success"
        error_msg = None
        try:
            from app.core.ai_client import stream as ai_stream

            async for delta, final_usage in ai_stream(
                provider,
                payload.get("model") or model,
                payload.get("messages") or [],
                _chat_params(payload),
            ):
                if final_usage is not None:
                    usage = final_usage
                if delta:
                    collected.append(delta)
                    yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
        except Exception as e:  # noqa: BLE001
            status = "error"
            error_msg = str(e)
            yield f"data: {json.dumps({'error': str(e), 'conversationId': conv_id}, ensure_ascii=False)}\n\n"
        finally:
            latency = int((time.time() - started) * 1000)
            reply = "".join(collected)
            # 流式时上游不一定回 usage，按字符数估算
            if not usage and reply:
                usage = {
                    "prompt_tokens": len(user_content),
                    "completion_tokens": len(reply),
                    "total_tokens": len(user_content) + len(reply),
                    "estimated": True,
                }
            try:
                from app.core.database import SessionLocal

                s = SessionLocal()
                s.add(
                    AiMessage(
                        conversation_id=conv_id,
                        user_id=user_id,
                        role="user",
                        content=user_content,
                    )
                )
                s.add(
                    AiMessage(
                        conversation_id=conv_id,
                        user_id=user_id,
                        role="assistant",
                        content=reply,
                        tokens=int(usage.get("completion_tokens") or 0),
                        latency_ms=latency,
                    )
                )
                conv2 = (
                    s.query(AiConversation)
                    .filter(AiConversation.id == conv_id)
                    .first()
                )
                if conv2:
                    conv2.message_count = (conv2.message_count or 0) + 2
                s.add(
                    AiUsage(
                        user_id=user_id,
                        provider_id=provider_id,
                        provider_name=provider_name,
                        model=model,
                        scene="chat",
                        prompt_tokens=int(usage.get("prompt_tokens") or 0),
                        completion_tokens=int(usage.get("completion_tokens") or 0),
                        total_tokens=int(usage.get("total_tokens") or 0),
                        latency_ms=latency,
                        status=status,
                        error_msg=(error_msg or "")[:500] or None,
                    )
                )
                s.commit()
                s.close()
            except Exception as e:  # noqa: BLE001
                print(f"保存流式对话失败: {e}")

            yield (
                "data: "
                + json.dumps(
                    {
                        "done": True,
                        "conversationId": conv_id,
                        "latencyMs": latency,
                        "usage": usage,
                    },
                    ensure_ascii=False,
                )
                + "\n\n"
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --------------------------------------------------------------------------
# 会话
# --------------------------------------------------------------------------


@router.get("/conversations", summary="会话列表", dependencies=[Depends(require_perm("ai.chat.view"))])
def list_conversations(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    rows = (
        db.query(AiConversation)
        .filter(AiConversation.user_id == current_user.id)
        .order_by(AiConversation.update_time.desc(), AiConversation.id.desc())
        .limit(100)
        .all()
    )
    return success_response(
        data=[
            {
                "id": r.id,
                "title": r.title,
                "model": r.model,
                "messageCount": r.message_count,
                "updateTime": r.update_time.strftime("%Y-%m-%d %H:%M")
                if r.update_time
                else None,
            }
            for r in rows
        ]
    )


@router.get("/conversations/{conversation_id}", summary="会话详情", dependencies=[Depends(require_perm("ai.chat.view"))])
def get_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conv = (
        db.query(AiConversation)
        .filter(
            AiConversation.id == conversation_id,
            AiConversation.user_id == current_user.id,
        )
        .first()
    )
    if not conv:
        return fail_response(message="会话不存在", code=4004)
    msgs = (
        db.query(AiMessage)
        .filter(AiMessage.conversation_id == conv.id)
        .order_by(AiMessage.id)
        .all()
    )
    runs = (
        db.query(AiRun)
        .filter(AiRun.conversation_id == conv.id)
        .order_by(AiRun.id)
        .all()
    )
    run_by_message = {r.assistant_message_id: r for r in runs if r.assistant_message_id}
    steps_by_run: Dict[int, List[AiRunStep]] = {}
    run_ids = [r.id for r in runs]
    if run_ids:
        all_steps = (
            db.query(AiRunStep)
            .filter(AiRunStep.run_id.in_(run_ids))
            .order_by(AiRunStep.run_id, AiRunStep.seq, AiRunStep.id)
            .all()
        )
        for step in all_steps:
            steps_by_run.setdefault(step.run_id, []).append(step)
    context_by_run: Dict[int, Optional[Dict[str, Any]]] = {}
    if run_ids:
        from app.services.ai_experts import run_context_dict

        for ctx in db.query(AiRunContext).filter(AiRunContext.run_id.in_(run_ids)).all():
            context_by_run[ctx.run_id] = run_context_dict(ctx)

    from app.api.v1.ai_control import approval_dict
    from app.services.ai_agent import extract_citations, question_dict

    approvals = (
        db.query(AiApproval)
        .filter(AiApproval.conversation_id == conv.id)
        .order_by(AiApproval.id)
        .all()
    )
    approval_by_step = {a.step_id: a.id for a in approvals if a.step_id is not None}
    questions = (
        db.query(AiQuestion)
        .filter(AiQuestion.conversation_id == conv.id)
        .order_by(AiQuestion.id)
        .all()
    )
    question_by_step = {q.step_id: q.id for q in questions if q.step_id is not None}
    messages_out: List[Dict[str, Any]] = []
    for m in msgs:
        item: Dict[str, Any] = {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "tokens": m.tokens,
            "runId": None,
            "createTime": m.create_time.strftime("%H:%M:%S")
            if m.create_time
            else None,
        }
        if m.role == "assistant":
            item["context"] = None
            run = run_by_message.get(m.id)
            if run is not None:
                item["runId"] = run.id
                item["engine"] = run.engine or "legacy"
                item["engineVersion"] = run.engine_version
                item["traceId"] = run.trace_id
                item["context"] = context_by_run.get(run.id)
                item["steps"] = [
                    {
                        "id": s.id,
                        "name": s.name,
                        "title": s.title,
                        "args": s.args if isinstance(s.args, dict) else {},
                        "result": s.result if s.result is not None else "",
                        "ok": bool(s.ok),
                        "error": s.error,
                        "durationMs": int(s.duration_ms or 0),
                        "citations": extract_citations(s.result),
                        "approvalId": approval_by_step.get(s.id),
                        "questionId": question_by_step.get(s.id),
                    }
                    for s in steps_by_run.get(run.id, [])
                ]
                item["runStatus"] = run.status
                # 错误原因在刷新后也要能看见（例如模型超时且没有正文）。
                item["runError"] = (run.error or "")[:2000] or None
            else:
                item["steps"] = []
                item["runStatus"] = None
                item["runError"] = None
                item["engine"] = None
                item["engineVersion"] = None
                item["traceId"] = None
        messages_out.append(item)
    return success_response(
        data={
            "id": conv.id,
            "title": conv.title,
            "model": conv.model,
            "messages": messages_out,
            "approvals": [approval_dict(a) for a in approvals],
            "questions": [question_dict(q) for q in questions],
        }
    )


@router.put("/conversations/{conversation_id}", summary="重命名会话", dependencies=[Depends(require_perm("ai.chat.view"))])
def rename_conversation(
    conversation_id: int,
    body: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conv = (
        db.query(AiConversation)
        .filter(
            AiConversation.id == conversation_id,
            AiConversation.user_id == current_user.id,
        )
        .first()
    )
    if not conv:
        return fail_response(message="会话不存在", code=4004)
    if body.get("title"):
        conv.title = body["title"][:200]
        db.commit()
    return success_response(message="已更新")


@router.delete("/conversations/{conversation_id}", summary="删除会话", dependencies=[Depends(require_perm("ai.chat.view"))])
def delete_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conv = (
        db.query(AiConversation)
        .filter(
            AiConversation.id == conversation_id,
            AiConversation.user_id == current_user.id,
        )
        .with_for_update()
        .first()
    )
    if not conv:
        return fail_response(message="会话不存在", code=4004)
    active_run = (
        db.query(AiRun.id)
        .filter(AiRun.conversation_id == conv.id, AiRun.status == "running")
        .first()
    )
    if active_run is not None:
        # running run 还在写 step / 消息，删除会绕过每用户仅 1 个 run 的约束，
        # 也会让旧生成器在已删行上继续执行。先拒绝；用户停止生成后即可删除。
        db.rollback()
        return fail_response(message="会话正在生成回复，请先停止生成后再删除", code=409)
    run_ids = [row[0] for row in db.query(AiRun.id).filter(AiRun.conversation_id == conv.id).all()]
    if run_ids:
        approval_ids = [
            row[0]
            for row in db.query(AiApproval.id).filter(AiApproval.conversation_id == conv.id).all()
        ]
        if approval_ids:
            # 写操作/已执行审批是业务审计记录，删除会话不能把它们一起抹掉。
            has_write_action = (
                db.query(AiWriteAction.id)
                .filter(AiWriteAction.approval_id.in_(approval_ids))
                .first()
                is not None
            )
            has_final_approval = (
                db.query(AiApproval.id)
                .filter(
                    AiApproval.id.in_(approval_ids),
                    AiApproval.status.in_(("executed", "rolled_back")),
                )
                .first()
                is not None
            )
            if has_write_action or has_final_approval:
                db.rollback()
                return fail_response(
                    message="该会话包含审批写记录不可删，请保留审计记录",
                    code=409,
                )
            db.query(AiApprovalLease).filter(
                AiApprovalLease.approval_id.in_(approval_ids)
            ).delete(synchronize_session=False)
            db.query(AiApproval).filter(AiApproval.id.in_(approval_ids)).delete(synchronize_session=False)
        # 新阶段的外键子表必须先删：上下文引用 ai_run；文档产物随所属会话一并清理，
        # 否则旧会话的私有文档没有独立删除入口，PostgreSQL 也会拒绝删除被引用的 run。
        db.query(AiRunContext).filter(AiRunContext.run_id.in_(run_ids)).delete(synchronize_session=False)
        db.query(AiQuestion).filter(AiQuestion.run_id.in_(run_ids)).delete(synchronize_session=False)
        db.query(AiRunStep).filter(AiRunStep.run_id.in_(run_ids)).delete(synchronize_session=False)
    db.query(AiArtifact).filter(
        AiArtifact.conversation_id == conv.id,
        AiArtifact.user_id == conv.user_id,
    ).delete(synchronize_session=False)
    db.query(AiQuestion).filter(AiQuestion.conversation_id == conv.id).delete(synchronize_session=False)
    db.query(AiRun).filter(AiRun.conversation_id == conv.id).delete(synchronize_session=False)
    db.query(AiMessage).filter(AiMessage.conversation_id == conv.id).delete(synchronize_session=False)
    db.delete(conv)
    db.commit()
    return success_response(message="已删除")


# --------------------------------------------------------------------------
# 用量统计
# --------------------------------------------------------------------------


@router.get("/usage/summary", summary="用量总览", dependencies=[Depends(require_perm("ai.manage.view"))])
def usage_summary(
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    since = datetime.now() - timedelta(days=days)

    total = (
        db.query(
            func.count(AiUsage.id),
            func.coalesce(func.sum(AiUsage.prompt_tokens), 0),
            func.coalesce(func.sum(AiUsage.completion_tokens), 0),
            func.coalesce(func.sum(AiUsage.total_tokens), 0),
            func.coalesce(func.avg(AiUsage.latency_ms), 0),
        )
        .filter(AiUsage.create_time >= since)
        .first()
    )

    by_day = (
        db.query(
            func.to_char(AiUsage.create_time, "YYYY-MM-DD").label("day"),
            func.count(AiUsage.id),
            func.coalesce(func.sum(AiUsage.total_tokens), 0),
        )
        .filter(AiUsage.create_time >= since)
        .group_by("day")
        .order_by("day")
        .all()
    )

    by_model = (
        db.query(
            AiUsage.model,
            func.count(AiUsage.id),
            func.coalesce(func.sum(AiUsage.total_tokens), 0),
        )
        .filter(AiUsage.create_time >= since)
        .group_by(AiUsage.model)
        .order_by(func.sum(AiUsage.total_tokens).desc())
        .all()
    )

    errors = (
        db.query(func.count(AiUsage.id))
        .filter(AiUsage.create_time >= since, AiUsage.status == "error")
        .scalar()
    )

    return success_response(
        data={
            "days": days,
            "total": {
                "requests": total[0] or 0,
                "promptTokens": int(total[1] or 0),
                "completionTokens": int(total[2] or 0),
                "totalTokens": int(total[3] or 0),
                "avgLatencyMs": int(total[4] or 0),
                "errors": errors or 0,
            },
            "byDay": [
                {"day": r[0], "requests": r[1], "tokens": int(r[2] or 0)}
                for r in by_day
            ],
            "byModel": [
                {"model": r[0] or "unknown", "requests": r[1], "tokens": int(r[2] or 0)}
                for r in by_model
            ],
        }
    )


@router.get("/usage/logs", summary="用量明细", dependencies=[Depends(require_perm("ai.manage.view"))])
def usage_logs(
    page: int = Query(1, ge=1),
    pageSize: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(AiUsage).order_by(AiUsage.id.desc())
    total = q.count()
    rows = q.offset((page - 1) * pageSize).limit(pageSize).all()
    return success_response(
        data={
            "total": total,
            "page": page,
            "pageSize": pageSize,
            "items": [
                {
                    "id": r.id,
                    "providerName": r.provider_name,
                    "model": r.model,
                    "scene": r.scene,
                    "promptTokens": r.prompt_tokens,
                    "completionTokens": r.completion_tokens,
                    "totalTokens": r.total_tokens,
                    "latencyMs": r.latency_ms,
                    "status": r.status,
                    "errorMsg": r.error_msg,
                    "createTime": r.create_time.strftime("%Y-%m-%d %H:%M:%S")
                    if r.create_time
                    else None,
                }
                for r in rows
            ],
        }
    )
