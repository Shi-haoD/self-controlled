"""C4 后端工具：长期记忆、只读委派与定时任务。

这些工具经 ai_tools.TOOLS / DISPATCH 暴露，再由 ai_agent.agent_tool_names 按
ai.chat.memory / ai.chat.delegate / ai.chat.schedule 动态授权（不会因为
ai.chat.write 自动开放）。每个实现内部都再次复核权限，防止绕过白名单。
"""
from __future__ import annotations

import asyncio
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core import ai_client
from app.models.ai import (
    AiConversation,
    AiDelegation,
    AiExpert,
    AiMemory,
    AiProvider,
    AiRun,
    AiSchedule,
    AiScheduleRun,
    AiSkill,
    AiUsage,
)
from app.services import ai_provider_catalog, ai_scheduler

# ---- 长期记忆
MEMORY_LIMIT_PER_USER = 200
MEMORY_CONTENT_MAX = 4000
MEMORY_TITLE_MAX = 120
MEMORY_TAGS_MAX = 5
MEMORY_TAG_MAX = 24
MEMORY_QUERY_MAX = 200
MEMORY_SEARCH_DEFAULT = 5
MEMORY_SEARCH_MAX = 10
MEMORY_LIST_DEFAULT = 50
MEMORY_LIST_MAX = 100

# ---- 委派
DELEGATION_INPUT_MAX = 4000
DELEGATION_ANSWER_MAX = 8000
DELEGATION_TIMEOUT_SECONDS = 75.0
DELEGATION_PARAMS = {"temperature": 0.3, "max_tokens": 1500}

# ---- 定时任务
SCHEDULE_NAME_MAX = 200
SCHEDULE_PROMPT_MAX = 50000
SCHEDULE_TYPES = ("interval", "daily", "weekly")
# 可由 ai_control.rollback_approval 撤销的 C4 写工具。
ROLLBACK_TOOL_NAMES = ("memory_save", "cronjob_create", "cronjob_update", "cronjob_delete")

_SECRET_RE = re.compile(r"(?i)(sk-[A-Za-z0-9_\-]{8,}|bearer\s+[A-Za-z0-9._\-]{8,})")


# ---------------------------------------------------------------- 通用
def _has_perm(db: Session, user: Any, code: str) -> bool:
    from app.services import ai_agent

    return ai_agent.has_ai_permission(db, user, code)


def _require_perm(db: Session, user: Any, code: str) -> None:
    if not _has_perm(db, user, code):
        raise PermissionError("缺少权限：" + code)


def _dt_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        return value.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(value)


def _parse_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        return datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def _required_str(args: Dict[str, Any], key: str, label: str, limit: int) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label + "不能为空")
    value = value.strip()
    if len(value) > limit:
        raise ValueError("%s不能超过 %d 个字符" % (label, limit))
    return value


def _optional_str(args: Dict[str, Any], key: str, label: str, limit: int) -> str:
    value = args.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(label + "必须为字符串")
    value = value.strip()
    if len(value) > limit:
        raise ValueError("%s不能超过 %d 个字符" % (label, limit))
    return value


def _int_arg(
    value: Any,
    field: str,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(field + " 必须为整数")
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(field + " 必须为整数")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(field + " 必须为整数")
    if isinstance(value, str) and str(n) != value.strip():
        raise ValueError(field + " 必须为整数")
    if minimum is not None and n < minimum:
        raise ValueError("%s 不能小于 %d" % (field, minimum))
    if maximum is not None and n > maximum:
        raise ValueError("%s 不能大于 %d" % (field, maximum))
    return n


def _required_int(args: Dict[str, Any], key: str) -> int:
    n = _int_arg(args.get(key), key)
    if n is None:
        raise ValueError("缺少必填参数：" + key)
    return n


def _limit_arg(value: Any, default: int, maximum: int) -> int:
    n = _int_arg(value, "limit")
    if n is None:
        return default
    return max(1, min(n, maximum))


def _flag(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    raise ValueError("布尔参数格式无效")


def _limit_text(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit]


# ---------------------------------------------------------------- 长期记忆
def memory_snapshot(m: AiMemory) -> Dict[str, Any]:
    return {
        "id": m.id,
        "title": m.title or "",
        "content": m.content or "",
        "tags": list(m.tags or []),
        "source": m.source or "agent",
        "runId": m.run_id,
        "createTime": _dt_text(m.create_time),
        "updateTime": _dt_text(m.update_time),
    }


def _default_memory_title(content: str) -> str:
    first = " ".join((content or "").split()).strip()
    return (first or "未命名记忆")[:MEMORY_TITLE_MAX]


def _normalize_tags(raw: Any) -> List[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("tags 必须为字符串数组")
    out: List[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise ValueError("每个标签必须为字符串")
        tag = item.strip()
        if not tag:
            continue
        if len(tag) > MEMORY_TAG_MAX:
            raise ValueError("单个标签不能超过 %d 个字符" % MEMORY_TAG_MAX)
        if tag in out:
            continue
        if len(out) >= MEMORY_TAGS_MAX:
            raise ValueError("标签最多 %d 个" % MEMORY_TAGS_MAX)
        out.append(tag)
    return out


def _active_run(db: Session, user_id: int) -> Optional[AiRun]:
    return (
        db.query(AiRun)
        .filter(AiRun.user_id == user_id, AiRun.status == "running")
        .order_by(AiRun.id.desc())
        .first()
    )


def _active_run_id(db: Session, user_id: int) -> Optional[int]:
    run = _active_run(db, user_id)
    return run.id if run is not None else None


def memory_save(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _require_perm(db, user, "ai.chat.memory")
    content = _required_str(args, "content", "记忆内容", MEMORY_CONTENT_MAX)
    raw_title = args.get("title")
    if raw_title is None or (isinstance(raw_title, str) and not raw_title.strip()):
        title = _default_memory_title(content)
    else:
        if not isinstance(raw_title, str):
            raise ValueError("记忆标题必须为字符串")
        title = raw_title.strip()
        if len(title) > MEMORY_TITLE_MAX:
            raise ValueError("记忆标题不能超过 %d 个字符" % MEMORY_TITLE_MAX)
    tags = _normalize_tags(args.get("tags"))
    count = db.query(AiMemory).filter(AiMemory.user_id == user.id).count()
    if count >= MEMORY_LIMIT_PER_USER:
        raise ValueError("长期记忆最多保存 %d 条，请先删除旧记忆" % MEMORY_LIMIT_PER_USER)
    memory = AiMemory(
        user_id=user.id,
        title=title,
        content=content,
        tags=tags,
        source="agent",
        run_id=_active_run_id(db, user.id),
        create_time=datetime.now(),
        update_time=datetime.now(),
    )
    db.add(memory)
    db.flush()
    after = memory_snapshot(memory)
    return {
        "targetType": "memory",
        "targetId": memory.id,
        "before": None,
        "after": after,
        "memory": after,
        "message": "已保存长期记忆 #%s：%s" % (memory.id, title),
    }


def memory_get(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _require_perm(db, user, "ai.chat.memory")
    memory_id = _required_int(args, "id")
    memory = db.get(AiMemory, memory_id)
    if memory is None or memory.user_id != user.id:
        raise PermissionError("记忆不存在或无权访问")
    return memory_snapshot(memory)


def memory_search(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _require_perm(db, user, "ai.chat.memory")
    query = _required_str(args, "query", "query", MEMORY_QUERY_MAX)
    limit = _limit_arg(args.get("limit"), MEMORY_SEARCH_DEFAULT, MEMORY_SEARCH_MAX)
    lowered = query.lower()
    tokens = [t for t in lowered.split() if t][:20] or [lowered]
    rows = db.query(AiMemory).filter(AiMemory.user_id == user.id).all()
    scored: List[tuple] = []
    for memory in rows:
        title = (memory.title or "").lower()
        content = (memory.content or "").lower()
        tags = " ".join(str(t) for t in (memory.tags or [])).lower()
        score = 0
        for token in tokens:
            if token in title:
                score += 5
            if token in tags:
                score += 3
            if token in content:
                score += 1
        if lowered in title:
            score += 3
        if score <= 0:
            continue
        scored.append((score, memory.update_time or memory.create_time, memory.id, memory))
    scored.sort(key=lambda item: (item[0], item[1] or datetime.min, item[2]), reverse=True)
    items = []
    for score, _updated, _mid, memory in scored[:limit]:
        snap = memory_snapshot(memory)
        items.append({
            "id": snap["id"],
            "title": snap["title"],
            "snippet": _limit_text(snap["content"], 300),
            "tags": snap["tags"],
            "source": snap["source"],
            "runId": snap["runId"],
            "updateTime": snap["updateTime"],
            "score": score,
        })
    return {"items": items, "total": len(scored), "query": query}


def list_memories(
    db: Session,
    user: Any,
    query: str = "",
    limit: Any = MEMORY_LIST_DEFAULT,
    offset: Any = 0,
) -> Dict[str, Any]:
    """用户自己的长期记忆管理列表（不要求 ai.chat.* 能力，便于撤销授权后管理数据）。"""
    limit_value = _limit_arg(limit, MEMORY_LIST_DEFAULT, MEMORY_LIST_MAX)
    offset_value = _int_arg(offset, "offset") or 0
    offset_value = max(0, offset_value)
    keyword = (query or "").strip().lower()[:MEMORY_QUERY_MAX]
    rows = (
        db.query(AiMemory)
        .filter(AiMemory.user_id == user.id)
        .order_by(AiMemory.update_time.desc(), AiMemory.id.desc())
        .all()
    )
    if keyword:
        rows = [
            m
            for m in rows
            if keyword in (m.title or "").lower()
            or keyword in (m.content or "").lower()
            or any(keyword in str(t).lower() for t in (m.tags or []))
        ]
    total = len(rows)
    page = rows[offset_value:offset_value + limit_value]
    return {"items": [memory_snapshot(m) for m in page], "total": total}


def delete_memory(db: Session, user: Any, memory_id: Any) -> bool:
    try:
        mid = int(memory_id)
    except (TypeError, ValueError):
        return False
    memory = (
        db.query(AiMemory)
        .filter(AiMemory.id == mid, AiMemory.user_id == user.id)
        .first()
    )
    if memory is None:
        return False
    db.delete(memory)
    db.commit()
    return True


# ---------------------------------------------------------------- 只读委派
DELEGATION_GUARD = (
    "你是一次性的只读委派模型：本次调用没有任何工具可用，不能调用工具、读取文件、"
    "访问数据库或联网。不得声称自己调用过工具、执行过操作或查看过未提供的材料；"
    "只能根据用户提供的问题与上下文给出有依据的回答。信息不足时请明确说明，不要编造。"
    "请用简洁、清晰的中文回答。"
)
TASK_SYSTEM_PROMPT = "你是一个只读的子任务执行助手，请直接、完整地完成用户描述的子任务。\n\n" + DELEGATION_GUARD


def _snapshot_provider(provider: AiProvider) -> SimpleNamespace:
    """把 ORM 行拷成纯对象，跨线程调用 ai_client 时不再触碰 Session。"""
    return SimpleNamespace(
        id=getattr(provider, "id", None),
        name=getattr(provider, "name", "") or "",
        base_url=getattr(provider, "base_url", "") or "",
        protocol=getattr(provider, "protocol", None) or "openai",
        api_key=getattr(provider, "api_key", "") or "",
        model=getattr(provider, "model", "") or "",
    )


def _resolve_delegation_target(db: Session, user_id: int):
    """按“当前 running 的 AiRun -> 会话 provider -> 默认可用 provider”解析。"""
    run = _active_run(db, user_id)
    provider: Optional[AiProvider] = None
    if run is not None:
        conversation = db.get(AiConversation, run.conversation_id)
        if conversation is not None and conversation.provider_id:
            provider = db.get(AiProvider, conversation.provider_id)
            if provider is None:
                raise ValueError("会话使用的模型服务商不存在，无法委派且不会静默换厂商")
            ok, reason = ai_provider_catalog.provider_availability(provider)
            if not ok:
                # 与运行时模型网关一致：不可用的服务商不能继续被委派调用，也不能静默换厂商。
                raise ValueError("会话使用的模型服务商不可用：%s" % reason)
    if provider is None:
        rows = ai_provider_catalog.available_providers(db)
        provider = rows[0] if rows else None
    if provider is None:
        raise ValueError("尚未配置可用的模型服务商，无法委派")
    if not (getattr(provider, "base_url", None) and getattr(provider, "api_key", None)):
        raise ValueError("模型服务商配置不完整，无法委派")
    model = (((run.model if run is not None else "") or provider.model or "")).strip()
    if not model:
        raise ValueError("模型服务商未配置模型，无法委派")
    return run, _snapshot_provider(provider), model


def _safe_error(exc: BaseException, secrets: List[str]) -> str:
    text = str(exc) or type(exc).__name__
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    text = _SECRET_RE.sub("***", text)
    return (type(exc).__name__ + ": " + text)[:400]


def _call_model_sync(provider: Any, model: str, messages: List[Dict[str, str]], params: Dict[str, Any], timeout: float):
    """在同步工具调用中执行一次 ai_client.call；若当前线程已有事件循环则转到临时线程。"""

    async def _run():
        return await ai_client.call(provider, model, messages, params, timeout=timeout)

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_run())
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(_run())).result()


def _delegation_user_content(prompt: str, context: str) -> str:
    if context:
        return prompt + "\n\n【补充上下文】\n" + context
    return prompt


def _usage_counts(usage: Any) -> tuple:
    raw = usage if isinstance(usage, dict) else {}
    try:
        prompt_tokens = max(0, int(raw.get("prompt_tokens") or raw.get("input_tokens") or 0))
    except (TypeError, ValueError):
        prompt_tokens = 0
    try:
        completion_tokens = max(0, int(raw.get("completion_tokens") or raw.get("output_tokens") or 0))
    except (TypeError, ValueError):
        completion_tokens = 0
    try:
        total_tokens = max(0, int(raw.get("total_tokens") or (prompt_tokens + completion_tokens)))
    except (TypeError, ValueError):
        total_tokens = prompt_tokens + completion_tokens
    return prompt_tokens, completion_tokens, total_tokens


def _audit_delegation(
    db: Session,
    *,
    user_id: int,
    run_id: Optional[int],
    kind: str,
    target_expert_code: Optional[str],
    prompt: str,
    response: str,
    status: str,
    error: str,
    model: str,
    provider_id: Optional[int],
    provider_name: str,
    duration_ms: int,
    usage: Any,
) -> AiDelegation:
    """写入一条 AiDelegation 审计，并同步一条 scene=delegate 的 AiUsage，然后 commit。"""
    row = AiDelegation(
        user_id=user_id,
        run_id=run_id,
        kind=kind,
        target_expert_code=target_expert_code,
        prompt=prompt,
        response=response,
        status=status,
        error=error or None,
        model=model or "",
        provider_id=provider_id,
        duration_ms=int(duration_ms),
        usage=usage if isinstance(usage, dict) else {},
    )
    prompt_tokens, completion_tokens, total_tokens = _usage_counts(usage if status == "success" else None)
    db.add(row)
    db.add(
        AiUsage(
            user_id=user_id,
            provider_id=provider_id,
            provider_name=_limit_text(provider_name or "", 100),
            model=_limit_text(model or "", 100),
            scene="delegate",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=int(duration_ms),
            status="success" if status == "success" else "error",
            error_msg=(error or "")[:500] or None,
        )
    )
    db.commit()
    db.refresh(row)
    return row


def _delegate(
    db: Session,
    user: Any,
    *,
    kind: str,
    prompt: str,
    context: str,
    system_prompt: str,
    target_expert_code: Optional[str] = None,
) -> Dict[str, Any]:
    started = time.time()
    user_content = _delegation_user_content(prompt, context)
    run = _active_run(db, user.id)
    run_id = run.id if run is not None else None

    def elapsed_ms() -> int:
        return int((time.time() - started) * 1000)

    try:
        run, provider, model = _resolve_delegation_target(db, user.id)
        run_id = run.id if run is not None else None
    except ValueError as exc:
        message = str(exc)[:400]
        try:
            _audit_delegation(
                db, user_id=user.id, run_id=run_id, kind=kind, target_expert_code=target_expert_code,
                prompt=user_content, response="", status="error", error=message, model="",
                provider_id=None, provider_name="", duration_ms=elapsed_ms(), usage=None,
            )
        except Exception:
            db.rollback()
        raise ValueError(message)

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]
    secrets = [getattr(provider, "api_key", "") or ""]
    text: Any = None
    usage: Any = None
    try:
        result = _call_model_sync(
            provider, model, messages, dict(DELEGATION_PARAMS), DELEGATION_TIMEOUT_SECONDS
        )
        if not isinstance(result, (tuple, list)) or len(result) != 2:
            raise RuntimeError("委派模型返回格式无效")
        text, usage = result
        answer = (text or "").strip() if isinstance(text, str) else str(text or "").strip()
        if not answer:
            raise RuntimeError("委派模型返回空响应")
    except Exception as exc:
        message = _safe_error(exc, secrets)
        try:
            _audit_delegation(
                db, user_id=user.id, run_id=run_id, kind=kind, target_expert_code=target_expert_code,
                prompt=user_content, response="", status="error", error=message, model=model,
                provider_id=provider.id, provider_name=provider.name, duration_ms=elapsed_ms(), usage=None,
            )
        except Exception:
            db.rollback()
        raise RuntimeError("委派调用失败：" + message) from None

    answer = answer[:DELEGATION_ANSWER_MAX]
    duration_ms = elapsed_ms()
    try:
        row = _audit_delegation(
            db, user_id=user.id, run_id=run_id, kind=kind, target_expert_code=target_expert_code,
            prompt=user_content, response=answer, status="success", error="", model=model,
            provider_id=provider.id, provider_name=provider.name, duration_ms=duration_ms, usage=usage,
        )
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        raise RuntimeError("委派审计写入失败：" + _safe_error(exc, secrets)) from None

    result_payload: Dict[str, Any] = {
        "delegationId": row.id,
        "kind": kind,
        "answer": answer,
        "model": model,
        "durationMs": duration_ms,
        "note": "这是一次性只读模型委派：没有工具循环，也没有访问你的对话或工具。",
    }
    if target_expert_code:
        result_payload["expert"] = target_expert_code
    return result_payload


def agent_list(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _require_perm(db, user, "ai.chat.delegate")
    rows = (
        db.query(AiExpert)
        .filter(AiExpert.enabled.is_(True))
        .order_by(AiExpert.sort_order.asc(), AiExpert.id.asc())
        .all()
    )
    items = [
        {
            "code": e.code,
            "name": e.name,
            "tagline": e.tagline or "",
            "description": e.description or "",
        }
        for e in rows
    ]
    return {"items": items, "total": len(items)}


def ask_agent(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _require_perm(db, user, "ai.chat.delegate")
    code = _required_str(args, "agent", "agent", 80)
    question = _required_str(args, "question", "question", DELEGATION_INPUT_MAX)
    context = _optional_str(args, "context", "context", DELEGATION_INPUT_MAX)
    expert = db.query(AiExpert).filter(AiExpert.code == code).first()
    if expert is None or not bool(expert.enabled):
        message = "专家不存在或已停用：%s" % code
        started = time.time()
        try:
            _audit_delegation(
                db, user_id=user.id, run_id=_active_run_id(db, user.id), kind="expert",
                target_expert_code=code, prompt=_delegation_user_content(question, context),
                response="", status="error", error=message, model="", provider_id=None,
                provider_name="", duration_ms=int((time.time() - started) * 1000), usage=None,
            )
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
        if expert is None:
            raise ValueError(message)
        raise PermissionError(message)
    system_prompt = (expert.instructions or "").strip() or (
        "你是专家「%s」。%s" % (expert.name or code, expert.tagline or "")
    )
    system_prompt = system_prompt + "\n\n【只读委派约束】\n" + DELEGATION_GUARD
    result = _delegate(
        db, user, kind="expert", prompt=question, context=context,
        system_prompt=system_prompt, target_expert_code=expert.code,
    )
    result["expertName"] = expert.name
    return result


def task(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _require_perm(db, user, "ai.chat.delegate")
    description = _required_str(args, "description", "description", DELEGATION_INPUT_MAX)
    context = _optional_str(args, "context", "context", DELEGATION_INPUT_MAX)
    return _delegate(
        db, user, kind="task", prompt=description, context=context, system_prompt=TASK_SYSTEM_PROMPT,
    )


# ---------------------------------------------------------------- 定时任务
def _time_text(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("time 必须为 HH:MM 格式")
    value = value.strip()
    parts = value.split(":")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError("time 必须为 HH:MM 格式")
    hour, minute = int(parts[0]), int(parts[1])
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError("time 必须为合法的 HH:MM")
    return "%02d:%02d" % (hour, minute)


def _resolve_schedule_config(stype: str, payload: Dict[str, Any], existing: Optional[AiSchedule]) -> Dict[str, Any]:
    existing_cfg: Dict[str, Any] = {}
    if existing is not None and existing.schedule_type == stype:
        existing_cfg = ai_scheduler._as_dict(existing.config)
    if stype == "interval":
        raw = payload.get("intervalMinutes", existing_cfg.get("intervalMinutes"))
        n = _int_arg(raw, "intervalMinutes", 5, 1440)
        if n is None:
            raise ValueError("interval 类型的定时任务必须提供 intervalMinutes（5–1440）")
        return {"intervalMinutes": n}
    if stype == "daily":
        return {"time": _time_text(payload.get("time", existing_cfg.get("time")))}
    if stype == "weekly":
        raw_weekday = payload.get("weekday", existing_cfg.get("weekday"))
        weekday = _int_arg(raw_weekday, "weekday", 0, 6)
        if weekday is None:
            raise ValueError("weekly 类型的定时任务必须提供 weekday（0–6，0=周一）")
        return {"time": _time_text(payload.get("time", existing_cfg.get("time"))), "weekday": weekday}
    raise ValueError("scheduleType 只能为 interval、daily 或 weekly")


def _validate_skill(db: Session, user: Any, value: Any) -> Optional[int]:
    if value in (None, "", 0, "0"):
        return None
    sid = _int_arg(value, "skillId")
    skill = db.get(AiSkill, sid) if sid is not None else None
    if skill is None or not bool(skill.enabled):
        raise ValueError("技能不存在或不可用")
    if not (is_admin_user(db, user) or bool(skill.builtin) or skill.owner_id == user.id):
        raise ValueError("技能不存在或不可用")
    return sid


def is_admin_user(db: Session, user: Any) -> bool:
    from app.core.perms import is_superuser

    try:
        return bool(is_superuser(user, db))
    except Exception:
        return False


def schedule_snapshot(s: AiSchedule) -> Dict[str, Any]:
    cfg = ai_scheduler._as_dict(s.config)
    stype = s.schedule_type or "interval"
    interval_minutes = cfg.get("intervalMinutes") if stype == "interval" else None
    time_text = cfg.get("time") if stype in ("daily", "weekly") else None
    weekday = cfg.get("weekday") if stype == "weekly" else None
    return {
        "id": s.id,
        "userId": s.user_id,
        "name": s.name,
        "prompt": s.prompt,
        "skillId": s.skill_id,
        "model": s.model,
        "providerId": s.provider_id,
        "scheduleType": stype,
        "config": cfg,
        "intervalMinutes": interval_minutes,
        "time": time_text,
        "weekday": weekday,
        "enabled": bool(s.enabled),
        "notify": bool(s.notify),
        "lastRunAt": _dt_text(s.last_run_at),
        "nextRunAt": _dt_text(s.next_run_at),
        "lastStatus": s.last_status or "",
        "lastMessage": s.last_message or "",
        "createTime": _dt_text(s.create_time),
        "updateTime": _dt_text(s.update_time),
    }


def _schedule_run_snapshot(r: AiScheduleRun) -> Dict[str, Any]:
    return {
        "id": r.id,
        "scheduleId": r.schedule_id,
        "userId": r.user_id,
        "conversationId": r.conversation_id,
        "runId": r.run_id,
        "status": r.status,
        "summary": r.summary or "",
        "error": r.error or "",
        "createTime": _dt_text(r.create_time),
    }


def _owned_schedule(db: Session, user: Any, schedule_id: Any) -> AiSchedule:
    """只按本人所有权查找（管理员也不能通过 C4 工具改他人的定时任务）。"""
    sid = _int_arg(schedule_id, "id")
    if sid is None:
        raise ValueError("缺少必填参数：id")
    schedule = db.get(AiSchedule, sid)
    if schedule is None or schedule.user_id != user.id:
        raise PermissionError("定时任务不存在或无权访问")
    return schedule


def cronjob_list(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _require_perm(db, user, "ai.chat.schedule")
    rows = (
        db.query(AiSchedule)
        .filter(AiSchedule.user_id == user.id)
        .order_by(AiSchedule.id.desc())
        .all()
    )
    return {"items": [schedule_snapshot(s) for s in rows], "total": len(rows)}


def cronjob_get(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _require_perm(db, user, "ai.chat.schedule")
    schedule = _owned_schedule(db, user, args.get("id"))
    snap = schedule_snapshot(schedule)
    runs = (
        db.query(AiScheduleRun)
        .filter(AiScheduleRun.schedule_id == schedule.id)
        .order_by(AiScheduleRun.id.desc())
        .limit(5)
        .all()
    )
    snap["recentRuns"] = [_schedule_run_snapshot(r) for r in runs]
    return snap


def cronjob_create(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _require_perm(db, user, "ai.chat.schedule")
    name = _required_str(args, "name", "定时任务名称", SCHEDULE_NAME_MAX)
    prompt = _required_str(args, "prompt", "定时任务提示词", SCHEDULE_PROMPT_MAX)
    stype = str(args.get("scheduleType") or "interval").strip()
    config = _resolve_schedule_config(stype, args, None)
    skill_id = _validate_skill(db, user, args.get("skillId"))
    enabled = _flag(args.get("enabled"), False)
    notify = _flag(args.get("notify"), True)
    next_run_at = ai_scheduler.compute_next_run(stype, config, datetime.now()) if enabled else None
    now = datetime.now()
    schedule = AiSchedule(
        user_id=user.id,
        name=name,
        prompt=prompt,
        skill_id=skill_id,
        schedule_type=stype,
        config=config,
        enabled=enabled,
        notify=notify,
        next_run_at=next_run_at,
        create_time=now,
        update_time=now,
    )
    db.add(schedule)
    db.flush()
    after = schedule_snapshot(schedule)
    message = "已创建定时任务 #%s（%s）。新任务默认暂停，经用户确认后用 cronjob_update 设置 enabled=true 才会启用。"
    if enabled:
        message = "已创建定时任务 #%s（%s），已按请求启用。"
    return {
        "targetType": "ai_schedule",
        "targetId": schedule.id,
        "before": None,
        "after": after,
        "schedule": after,
        "message": message % (schedule.id, name),
    }


def cronjob_update(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _require_perm(db, user, "ai.chat.schedule")
    schedule = _owned_schedule(db, user, args.get("id"))
    before = schedule_snapshot(schedule)
    if "name" in args:
        schedule.name = _required_str(args, "name", "定时任务名称", SCHEDULE_NAME_MAX)
    if "prompt" in args:
        schedule.prompt = _required_str(args, "prompt", "定时任务提示词", SCHEDULE_PROMPT_MAX)
    stype = str(args.get("scheduleType", schedule.schedule_type) or schedule.schedule_type).strip()
    if stype not in SCHEDULE_TYPES:
        raise ValueError("scheduleType 只能为 interval、daily 或 weekly")
    config = _resolve_schedule_config(stype, args, schedule)
    if "skillId" in args:
        schedule.skill_id = _validate_skill(db, user, args.get("skillId"))
    if "enabled" in args:
        schedule.enabled = _flag(args.get("enabled"), bool(schedule.enabled))
    if "notify" in args:
        schedule.notify = _flag(args.get("notify"), bool(schedule.notify))
    schedule.schedule_type = stype
    schedule.config = config
    schedule.next_run_at = (
        ai_scheduler.compute_next_run(stype, config, datetime.now()) if schedule.enabled else None
    )
    schedule.update_time = datetime.now()
    db.flush()
    after = schedule_snapshot(schedule)
    return {
        "targetType": "ai_schedule",
        "targetId": schedule.id,
        "before": before,
        "after": after,
        "schedule": after,
        "message": "已更新定时任务 #%s（%s），当前%s。" % (
            schedule.id, schedule.name, "已启用" if schedule.enabled else "暂停",
        ),
    }


def cronjob_delete(db: Session, user: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _require_perm(db, user, "ai.chat.schedule")
    schedule = _owned_schedule(db, user, args.get("id"))
    runs = (
        db.query(AiScheduleRun)
        .filter(AiScheduleRun.schedule_id == schedule.id)
        .order_by(AiScheduleRun.id.asc())
        .all()
    )
    before = schedule_snapshot(schedule)
    before["runs"] = [_schedule_run_snapshot(r) for r in runs]
    schedule_id = schedule.id
    schedule_name = schedule.name
    db.query(AiScheduleRun).filter(AiScheduleRun.schedule_id == schedule_id).delete(synchronize_session=False)
    db.delete(schedule)
    db.flush()
    return {
        "targetType": "ai_schedule",
        "targetId": schedule_id,
        "before": before,
        "after": {"deleted": True, "id": schedule_id},
        "message": "已删除定时任务 #%s（%s）及其 %d 条运行记录；回滚将重建任务与运行记录。"
        % (schedule_id, schedule_name, len(runs)),
    }


# ---------------------------------------------------------------- 写操作回滚
def _restore_schedule_fields(schedule: AiSchedule, snap: Dict[str, Any]) -> None:
    schedule.name = str(snap.get("name") or "")
    schedule.prompt = str(snap.get("prompt") or "")
    schedule.skill_id = snap.get("skillId")
    schedule.model = snap.get("model")
    schedule.provider_id = snap.get("providerId")
    schedule.schedule_type = str(snap.get("scheduleType") or "interval")
    schedule.config = snap.get("config") if isinstance(snap.get("config"), dict) else {}
    schedule.enabled = bool(snap.get("enabled"))
    schedule.notify = bool(snap.get("notify"))
    schedule.last_run_at = _parse_dt(snap.get("lastRunAt"))
    schedule.next_run_at = _parse_dt(snap.get("nextRunAt"))
    schedule.last_status = snap.get("lastStatus") or None
    schedule.last_message = snap.get("lastMessage") or None
    schedule.create_time = _parse_dt(snap.get("createTime"))
    schedule.update_time = _parse_dt(snap.get("updateTime"))


def rollback_write_action(db: Session, action: Any) -> Optional[str]:
    """撤销 C4 写操作；返回 None 表示已在当前事务内完成，返回字符串表示冲突原因。"""
    tool = action.tool_name
    user_id = action.user_id
    after = action.after_json if isinstance(action.after_json, dict) else {}

    if tool == "memory_save":
        memory = (
            db.query(AiMemory)
            .filter(AiMemory.id == action.target_id)
            .with_for_update()
            .first()
        )
        if memory is None or memory.user_id != user_id:
            return "目标记忆已不存在，无法回滚（可能已被删除）"
        if memory_snapshot(memory) != after:
            return "目标记忆已被修改，无法自动回滚，请人工核对"
        db.delete(memory)
        db.flush()
        return None

    if tool == "cronjob_create":
        schedule = (
            db.query(AiSchedule)
            .filter(AiSchedule.id == action.target_id)
            .with_for_update()
            .first()
        )
        if schedule is None or schedule.user_id != user_id:
            return "目标定时任务已不存在，无法回滚（可能已被删除）"
        if schedule_snapshot(schedule) != after:
            return "目标定时任务已被修改，无法自动回滚，请人工核对"
        db.query(AiScheduleRun).filter(AiScheduleRun.schedule_id == schedule.id).delete(synchronize_session=False)
        db.delete(schedule)
        db.flush()
        return None

    if tool == "cronjob_update":
        schedule = (
            db.query(AiSchedule)
            .filter(AiSchedule.id == action.target_id)
            .with_for_update()
            .first()
        )
        before = action.before_json if isinstance(action.before_json, dict) else {}
        if schedule is None or schedule.user_id != user_id:
            return "目标定时任务已不存在，无法回滚"
        if not before:
            return "写操作缺少可回滚的快照，请人工核对"
        if schedule_snapshot(schedule) != after:
            return "目标定时任务已被修改，无法自动回滚，请人工核对"
        _restore_schedule_fields(schedule, before)
        schedule.update_time = _parse_dt(before.get("updateTime"))
        db.flush()
        return None

    if tool == "cronjob_delete":
        before = action.before_json if isinstance(action.before_json, dict) else {}
        if not before:
            return "写操作缺少可回滚的快照，请人工核对"
        existing = (
            db.query(AiSchedule)
            .filter(AiSchedule.id == action.target_id)
            .with_for_update()
            .first()
        )
        if existing is not None:
            return "原定时任务 ID 已被占用，无法自动回滚，请人工核对"
        schedule = AiSchedule(user_id=user_id)
        _restore_schedule_fields(schedule, before)
        schedule.user_id = user_id
        if schedule.create_time is None:
            schedule.create_time = datetime.now()
        if schedule.update_time is None:
            schedule.update_time = schedule.create_time
        db.add(schedule)
        db.flush()
        restored_runs = 0
        for raw in before.get("runs") or []:
            if not isinstance(raw, dict):
                continue
            run = AiScheduleRun(
                schedule_id=schedule.id,
                user_id=raw.get("userId") if raw.get("userId") is not None else user_id,
                conversation_id=raw.get("conversationId"),
                run_id=raw.get("runId"),
                status=str(raw.get("status") or "error"),
                summary=str(raw.get("summary") or ""),
                error=str(raw.get("error") or ""),
                create_time=_parse_dt(raw.get("createTime")) or datetime.now(),
            )
            db.add(run)
            restored_runs += 1
        action.target_id = schedule.id
        action.after_json = schedule_snapshot(schedule)
        db.flush()
        return None

    return "不支持回滚该类型的写操作"
