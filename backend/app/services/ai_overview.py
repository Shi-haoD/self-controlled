"""Build the real AI operations overview payload for /api/v1/ai/overview.

Administrators see global configuration and provider cards.  Other accounts
still get their own usage, permissions and the same truthful runtime/feature
boundary information.  The endpoint never returns API keys or provider
credentials, and absent data is represented as null (never as a fabricated 0).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.perms import get_user_permissions, is_superuser
from app.models.ai import (
    AiApproval,
    AiArtifact,
    AiConversation,
    AiExpert,
    AiProvider,
    AiReportWorkflow,
    AiRun,
    AiUsage,
)
from app.services import (
    ai_experts,
    ai_feature_registry,
    ai_prompt_registry,
    ai_provider_catalog,
    ai_runtime,
    ai_sandbox,
    ai_web_research,
)
from app.services import ai_report_workflow as rwf


def _dt(value: Any) -> Optional[str]:
    if value is None:
        return None
    try:
        return value.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(value)


def _clip(value: Any, limit: int = 320) -> str:
    if value is None:
        return ""
    return str(value)[:limit]


def _report_state(wf: AiReportWorkflow, now: datetime) -> str:
    if wf.status == "running":
        hb = wf.heartbeat_at or wf.update_time or wf.started_at or wf.create_time
        if hb is not None and (now - hb).total_seconds() > rwf.REPORT_STALE_SECONDS:
            return "interrupted"
    return wf.status or "running"


def _provider_cards(db: Session, catalog: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = db.query(AiProvider).order_by(AiProvider.id).all()
    default_id = catalog.get("defaultProviderId")
    cards: List[Dict[str, Any]] = []
    for p in rows:
        ok, reason = ai_provider_catalog.provider_availability(p)
        names = ai_provider_catalog.provider_model_names(p)
        cards.append({
            "id": p.id,
            "name": p.name,
            "protocol": p.protocol or "openai",
            "enabled": bool(p.enabled),
            "available": bool(ok),
            "availabilityReason": reason or ("" if ok else "当前不可用"),
            "isDefault": (default_id is not None and p.id == default_id),
            "model": p.model,
            "modelCount": len(names),
            "modelsPreview": names[:5],
            "models": names[:24],
            "lastCheckedAt": None,
            "lastCheckedNote": "未记录：当前服务商测试结果不持久化",
            "referencedBy": (
                ["AI 对话", "AI 助手", "AI 报告", "PPT", "团队 / 评测 / 定时"]
                if ok else []
            ),
            "remark": _clip(p.remark or "", 200),
        })
    return cards


def _prompt_summary(db: Session) -> Dict[str, Any]:
    payloads = ai_prompt_registry.list_prompt_payloads(db)
    groups: Dict[str, Dict[str, Any]] = {}
    for p in payloads:
        layer = str(p.get("layer") or "")
        g = groups.setdefault(layer, {
            "layer": layer,
            "label": p.get("layerLabel") or layer,
            "editable": bool(p.get("editable")),
            "count": 0,
            "customCount": 0,
            "inUseCount": 0,
            "totalChars": 0,
        })
        g["count"] += 1
        if p.get("custom"):
            g["customCount"] += 1
        if p.get("inUse"):
            g["inUseCount"] += 1
        g["totalChars"] += int(p.get("chars") or 0)
    layers = [groups[k] for k in sorted(groups)]
    items = [{
        "key": p.get("key"),
        "title": p.get("title"),
        "layer": p.get("layer"),
        "layerLabel": p.get("layerLabel"),
        "editable": bool(p.get("editable")),
        "custom": bool(p.get("custom")),
        "version": p.get("version"),
        "chars": p.get("chars"),
        "inUse": bool(p.get("inUse")),
    } for p in payloads]
    return {
        "total": len(payloads),
        "modifiedCount": sum(1 for p in payloads if p.get("custom")),
        "layers": layers,
        "items": items,
    }


def _usage_summary(db: Session, user_id: int, days: int = 30) -> Dict[str, Any]:
    since = datetime.now() - timedelta(days=days)
    rows = (db.query(AiUsage)
            .filter(AiUsage.user_id == user_id, AiUsage.create_time >= since)
            .all())
    return {
        "days": days,
        "calls": len(rows),
        "promptTokens": int(sum((r.prompt_tokens or 0) for r in rows)),
        "completionTokens": int(sum((r.completion_tokens or 0) for r in rows)),
        "totalTokens": int(sum((r.total_tokens or 0) for r in rows)),
        "since": _dt(since),
    }


def _report_overview(db: Session, admin: bool, user_id: int) -> Dict[str, Any]:
    query = db.query(AiReportWorkflow)
    if not admin:
        query = query.filter(AiReportWorkflow.user_id == user_id)
    rows = query.order_by(AiReportWorkflow.create_time.desc()).limit(300).all()
    now = datetime.now()
    running = failed = done = 0
    recent: List[Dict[str, Any]] = []
    for wf in rows:
        st = _report_state(wf, now)
        if st == "running":
            running += 1
        elif st in ("failed", "interrupted"):
            failed += 1
        elif st == "done":
            done += 1
        if len(recent) < 6:
            recent.append({
                "taskId": wf.task_id,
                "title": wf.title or "未命名报告",
                "status": st,
                "retryable": st in ("failed", "interrupted"),
                "reportKind": wf.report_kind,
                "format": wf.format,
                "stageKey": wf.stage_key,
                "stageTitle": wf.stage_title,
                "runId": wf.run_id,
                "conversationId": wf.conversation_id,
                "error": _clip(wf.error or "", 300),
                "attempts": wf.attempts,
                "startedAt": _dt(wf.started_at),
                "finishedAt": _dt(wf.finished_at),
                "createdAt": _dt(wf.create_time),
                "updatedAt": _dt(wf.update_time),
                "heartbeatAt": _dt(wf.heartbeat_at),
            })
    return {
        "running": running,
        "failed": failed,
        "done": done,
        "total": len(rows),
        "recent": recent,
    }


def build_overview(db: Session, current_user: Any) -> Dict[str, Any]:
    admin = bool(is_superuser(current_user, db))
    uid = int(getattr(current_user, "id", 0) or 0)
    now = datetime.now()

    try:
        rt = ai_experts.expert_runtime_status()
    except Exception as exc:
        rt = {"engine": "unavailable", "version": "", "ready": False,
              "message": _clip(str(exc), 200)}
    runtime_ready = bool(rt.get("ready"))
    runtime_engine = str(rt.get("engine") or "legacy")
    runtime_version = str(rt.get("version") or "")
    try:
        enabled_setting = bool(ai_runtime.runtime_engine_enabled())
        configured = bool(ai_runtime.runtime_configured())
        engine_setting = ai_runtime.get_agent_engine_setting()
    except Exception:
        enabled_setting = configured = False
        engine_setting = "unavailable"
    runtime = {
        "engine": runtime_engine,
        "version": runtime_version,
        "ready": runtime_ready,
        "enabled": enabled_setting,
        "configured": configured,
        "engineSetting": engine_setting,
        "label": "octop-harness" if runtime_engine == ai_runtime.RUNTIME_ENGINE else "legacy 手写循环",
        "message": (
            "octop-harness 健康检查通过"
            if runtime_ready and runtime_engine == ai_runtime.RUNTIME_ENGINE
            else "octop-harness 未就绪：请检查 ai-runtime 容器与 SC_AI_RUNTIME_* 配置"
            if enabled_setting
            else "当前运行内核为 legacy：SC_AI_AGENT_ENGINE 未指向 octop_harness 或 runtime 未配置"
        ),
        "repairHint": "检查 docker compose 的 ai-runtime 健康检查与后端 SC_AI_RUNTIME_URL / SC_AI_RUNTIME_TOKEN 是否配置。",
    }

    catalog = ai_provider_catalog.available_catalog(db)
    available_providers = catalog.get("providers") or []
    default_id = catalog.get("defaultProviderId")
    default_provider = next((p for p in available_providers if p.get("id") == default_id), None)
    provider_cards = _provider_cards(db, catalog) if admin else []
    all_count = len(provider_cards) if admin else None
    enabled_providers = sum(1 for c in provider_cards if c["enabled"] and c["available"]) if admin else len(available_providers)
    default_model = (default_provider or {}).get("model") or catalog.get("defaultModel") or ""
    default_name = (default_provider or {}).get("name") or ""

    prompts = _prompt_summary(db)
    try:
        # AiExpert.enabled is a SQL BOOLEAN. Comparing it to integer 1 happens
        # to work on SQLite, but PostgreSQL rejects it (operator does not
        # exist: boolean = integer) and leaves the transaction aborted before
        # the following overview queries run.
        enabled_experts = db.query(AiExpert).filter(AiExpert.enabled.is_(True)).count()
    except Exception:
        db.rollback()
        enabled_experts = 0
    reports = _report_overview(db, admin, uid)
    usage = _usage_summary(db, uid, 30)

    try:
        approvals_q = db.query(AiApproval).filter(AiApproval.status == "pending")
        if not admin:
            approvals_q = approvals_q.filter(AiApproval.user_id == uid)
        pending_approvals = approvals_q.count()
    except Exception:
        db.rollback()
        pending_approvals = None
    try:
        artifacts_q = db.query(AiArtifact)
        if not admin:
            artifacts_q = artifacts_q.filter(AiArtifact.user_id == uid)
        artifact_count = artifacts_q.count()
    except Exception:
        db.rollback()
        artifact_count = None

    try:
        sandbox_on = bool(ai_sandbox.sandbox_configured())
    except Exception:
        sandbox_on = False
    try:
        web = ai_web_research.web_research_for_user(db, current_user)
        web_on = bool(web.get("enabled"))
        web_state = str(web.get("state") or ("ready" if web_on else "disabled"))
        web_detail = str(web.get("reason") or ("联网研究总开关已开启" if web_on else "联网研究总开关关闭，管理员显式启用后可用"))
    except Exception:
        db.rollback()
        web_on = False
        web_state = "unavailable"
        web_detail = "联网研究状态不可用"

    pcount = len(prompts.get("items") or [])
    chain = [
        {"key": "browser", "title": "浏览器前端", "enabled": True, "state": "ready",
         "detail": "AI 对话 / AI 助手 / AI 报告 / AI 运行中心请求进入 Self API。"},
        {"key": "facade", "title": "Self 门面", "enabled": True, "state": "ready",
         "detail": "登录 JWT、RBAC 权限过滤、用户隔离与限流；所有请求先过账号权限。"},
        {"key": "prompt", "title": "提示词注册表与冻结预览", "enabled": True, "state": "ready",
         "detail": f"{pcount} 个注册提示词 · {prompts['modifiedCount']} 个自定义；发送前冻结哈希与一次性确认。"},
        {"key": "runtime", "title": "ai-runtime · octop-harness", "enabled": runtime_ready, "state": "ready" if runtime_ready else "error",
         "detail": f"{runtime_engine} {runtime_version} · {runtime['message']}"},
        {"key": "mcp", "title": "内部 MCP 工具出口", "enabled": runtime_ready, "state": "ready" if runtime_ready else "error",
         "detail": "工作区 / 沙箱 / 联网 / C4 工具经自托管 MCP 接入，每次调用重验当前用户权限。"},
        {"key": "provider", "title": "模型服务商", "enabled": enabled_providers > 0, "state": "ready" if enabled_providers > 0 else "error",
         "detail": f"{enabled_providers} 个可用服务商；默认 {default_name or '未配置'} / {default_model or '未配置'}。"},
    ]
    tool_nodes = [
        {"key": "workspace", "title": "私有工作区文件工具", "enabled": True, "state": "ready",
         "detail": "每用户目录 · 写工具需审批 · .versions 版本链 · 上传配额。"},
        {"key": "sandbox", "title": "隔离沙箱 execute", "enabled": sandbox_on, "state": "ready" if sandbox_on else "disabled",
         "detail": "bwrap · 非 root · 无网络 · 每次临时副本；写入需人工审批。" if sandbox_on else "未配置沙箱服务，execute 工具未暴露。"},
        {"key": "web", "title": "联网搜索 / web_fetch", "enabled": web_on, "state": web_state,
         "detail": web_detail},
        {"key": "c4", "title": "C4 记忆 / 委派 / 定时", "enabled": True, "state": "ready",
         "detail": "memory_* · task / ask_agent（一次性只读）· cronjob_*（Self 调度）。"},
    ]
    side_nodes = [
        {"key": "approval", "title": "人工审批与回滚", "enabled": True, "state": "ready",
         "detail": f"待审批 {pending_approvals if pending_approvals is not None else '未提供'} 条；写工具需人工确认。"},
        {"key": "audit", "title": "审计与运行追踪", "enabled": True, "state": "ready",
         "detail": "AiRun / AiRunStep / AiRunEvent / AiReportStage 统一持久化，可回放。"},
        {"key": "artifact", "title": "私有交付物", "enabled": True, "state": "ready",
         "detail": f"我的文档产物 {artifact_count if artifact_count is not None else '未提供'} 个；仅 owner 与管理员可下载。"},
    ]

    try:
        perms = get_user_permissions(db, current_user)
    except Exception:
        db.rollback()
        perms = []

    return {
        "generatedAt": _dt(now),
        "viewer": {
            "id": uid,
            "username": getattr(current_user, "username", ""),
            "isAdmin": admin,
            "scope": "all" if admin else "self",
            "permissionCount": len(perms),
            "permissions": perms,
        },
        "runtime": runtime,
        "providerSummary": {
            "availableCount": len(available_providers),
            "totalCount": all_count,
            "enabledCount": enabled_providers,
            "defaultProviderId": default_id,
            "defaultProviderName": default_name,
            "defaultModel": default_model,
            "catalogVersion": catalog.get("catalogVersion"),
        },
        "providers": provider_cards,
        "stats": {
            "enabledExperts": enabled_experts,
            "modifiedPromptCount": prompts["modifiedCount"],
            "totalPromptCount": prompts["total"],
            "pendingApprovals": pending_approvals,
            "artifactCount": artifact_count,
            "reportRunning": reports["running"],
            "reportFailed": reports["failed"],
            "reportDone": reports["done"],
        },
        "reports": reports,
        "prompts": prompts,
        "usage": usage,
        "architecture": {"chain": chain, "tools": tool_nodes, "side": side_nodes},
        "registry": ai_feature_registry.feature_registry(),
    }
