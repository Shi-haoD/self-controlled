"""内置只读专家：种子、版本快照与对外序列化（不含 instructions）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.ai import AiExpert, AiExpertVersion, AiProvider, AiRunContext, AiSkill
from app.services.ai_octop_catalog import OCTOP_EXPERTS, OCTOP_EXPERTS_BY_CODE, skill_metadata
from app.services import ai_provider_catalog, ai_web_research

# 阶段 A：专家编辑/目录能力真话。当前执行仍是 ai_agent 里的旧版 Python 工具循环；
# 主线 B/C 接入 octop-harness 并有构造/运行证据前，这里绝不改报新内核或新版本。
EXPERT_RUNTIME_ENGINE = "legacy"
EXPERT_RUNTIME_VERSION = "legacy-python-loop"

_EXPERT_MODEL_FIELDS = (
    "code",
    "name",
    "emoji",
    "tagline",
    "description",
    "welcome",
    "instructions",
    "quick_prompts",
    "default_skill_code",
    "version",
    "source",
    "source_version",
    "source_hash",
    "enabled",
    "builtin",
    "sort_order",
)


def _expert_seed(data: Dict[str, Any]) -> Dict[str, Any]:
    """只保留 AiExpert 的真实列，避免把 API 层展示字段误传给 ORM。"""
    seed: Dict[str, Any] = {}
    for key in _EXPERT_MODEL_FIELDS:
        value = data.get(key)
        if key == "quick_prompts":
            seed[key] = list(value or [])
        elif value is None:
            seed[key] = "" if key in {"emoji", "tagline", "description", "welcome", "instructions", "source", "source_version", "source_hash"} else value
        else:
            seed[key] = value
    return seed


# 三个内置专家均来自同一个静态注册表；旧 office 版本快照保留，升级使用新 version。
BUILTIN_EXPERTS: List[Dict[str, Any]] = [_expert_seed(item) for item in OCTOP_EXPERTS]
_BUILTIN_EXPERT_BY_CODE = {item["code"]: item for item in BUILTIN_EXPERTS}

BUILTIN_EXPERT_CODE = "office-automation"
BUILTIN_EXPERT = _BUILTIN_EXPERT_BY_CODE[BUILTIN_EXPERT_CODE]
BUILTIN_EXPERT_NAME = BUILTIN_EXPERT["name"]
BUILTIN_EXPERT_VERSION = BUILTIN_EXPERT["version"]
BUILTIN_EXPERT_EMOJI = BUILTIN_EXPERT["emoji"]
BUILTIN_EXPERT_INSTRUCTIONS = BUILTIN_EXPERT["instructions"]
BUILTIN_EXPERT_QUICK_PROMPTS = list(BUILTIN_EXPERT["quick_prompts"])

# 向后兼容旧测试/调用：office-automation 的原始证据哈希（计划 §2.1）。
SOURCE_HASHES: Dict[str, str] = dict(OCTOP_EXPERTS_BY_CODE[BUILTIN_EXPERT_CODE]["source_hashes"])


def _source_hashes_for(code: str) -> Dict[str, str]:
    data = OCTOP_EXPERTS_BY_CODE.get(code)
    return dict(data["source_hashes"]) if data else {}


def expert_snapshot(expert: AiExpert) -> Dict[str, Any]:
    """可审计的版本快照；仅落库，不在公开列表里暴露 instructions。"""
    return {
        "code": expert.code,
        "name": expert.name,
        "emoji": expert.emoji,
        "tagline": expert.tagline,
        "description": expert.description,
        "welcome": expert.welcome,
        "instructions": expert.instructions,
        "quick_prompts": list(expert.quick_prompts or []),
        "default_skill_code": expert.default_skill_code,
        "version": expert.version,
        "source": expert.source,
        "source_version": expert.source_version,
        "source_hash": expert.source_hash,
        "source_hashes": _source_hashes_for(expert.code),
        "builtin": bool(expert.builtin),
        "enabled": bool(expert.enabled),
        "sort_order": expert.sort_order,
    }


def _seed_one_builtin_expert(db: Session, data: Dict[str, Any]) -> AiExpert:
    """幂等写入一位专家并补齐其版本快照；commit 冲突时重查再收尾。"""
    for attempt in range(2):
        try:
            expert = db.query(AiExpert).filter(AiExpert.code == data["code"]).first()
            if expert is None:
                expert = AiExpert(**data)
                db.add(expert)
            else:
                # 内置专家是只读注册表；种子升级时以审核过的常量恢复外壳字段。
                for key, value in data.items():
                    setattr(expert, key, list(value) if key == "quick_prompts" else value)
                expert.update_time = datetime.now()
            db.flush()
            has_version = (
                db.query(AiExpertVersion.id)
                .filter(AiExpertVersion.expert_id == expert.id, AiExpertVersion.version == expert.version)
                .first()
            )
            if has_version is None:
                db.add(AiExpertVersion(expert_id=expert.id, version=expert.version, snapshot=expert_snapshot(expert)))
            db.commit()
            db.refresh(expert)
            return expert
        except IntegrityError:
            db.rollback()
            if attempt == 1:
                raise
    raise RuntimeError("无法写入内置专家: " + data["code"])


def ensure_builtin_experts(db: Session) -> List[AiExpert]:
    """幂等确保 3 位内置专家存在并补齐版本快照；已有快照历史永不覆写。"""
    experts = [_seed_one_builtin_expert(db, data) for data in BUILTIN_EXPERTS]
    # R4：把旧的 default_skill_code 首次迁移成独立绑定；已有绑定（含空绑定）绝不覆盖。
    from app.services import ai_skill_bindings

    if ai_skill_bindings.ensure_missing_default_bindings(db):
        db.commit()
    return experts


def _expert_public_skill(db: Session, expert: AiExpert, skill: AiSkill) -> Dict[str, Any]:
    """技能摘要：展示状态与适配元数据，但绝不返回 instructions。"""
    payload: Dict[str, Any] = {
        "id": skill.id,
        "code": skill.code,
        "title": skill.title or "",
        "description": skill.description or "",
        "enabled": bool(skill.enabled),
        "version": skill.version,
        "isDefault": bool(expert.default_skill_code and skill.code == expert.default_skill_code),
        "builtin": bool(skill.builtin),
        "allowedTools": list(skill.allowed_tools or []),
    }
    payload.update(skill_metadata(skill.code))
    return payload


def expert_runtime_status() -> Dict[str, Any]:
    """当前真正承接专家对话的内核；新引擎仅在内部 runtime 健康探测成功后报 ready。"""
    try:
        from app.services import ai_runtime

        if ai_runtime.runtime_engine_enabled():
            try:
                response = httpx.get(ai_runtime.runtime_url().rstrip("/") + "/healthz", timeout=1.5)
                info = response.json() if response.status_code == 200 else {}
            except Exception:
                info = {}
            if info.get("status") == "ok" and info.get("engine") == ai_runtime.RUNTIME_ENGINE:
                return {
                    "engine": ai_runtime.RUNTIME_ENGINE,
                    "version": str(info.get("engineVersion") or ai_runtime.RUNTIME_ENGINE_VERSION),
                    "ready": True,
                }
            return {"engine": ai_runtime.RUNTIME_ENGINE, "version": ai_runtime.RUNTIME_ENGINE_VERSION, "ready": False}
    except Exception:
        # 配置/模块异常时回落到当前默认旧引擎，不把专家对话整体变成不可用。
        pass
    return {
        "engine": EXPERT_RUNTIME_ENGINE,
        "version": EXPERT_RUNTIME_VERSION,
        "ready": True,
    }


def _provider_ready(db: Session) -> bool:
    """与 AI 对话取服务商同一条件：至少一个已启用且配置完整的服务商（未做在线探测）。"""
    return bool(ai_provider_catalog.available_providers(db))


def _tools_allowed(db: Session, current_user: Optional[Any]) -> bool:
    """按本次请求用户判断工具准入；无用户上下文时保守返回 False。"""
    if current_user is None:
        return False
    from app.services import ai_agent

    try:
        return bool(ai_agent.has_tool_permission(db, current_user))
    except Exception:
        return False


def _skill_effective_state(
    skill: Dict[str, Any],
    *,
    runtime_ready: bool,
    provider_ready: bool,
    tools_allowed: bool,
) -> tuple[str, str]:
    """把静态适配器与真实启用/账号/配置合成对当前用户有效的状态与人话原因。

    ready/limited/unavailable 与能力标签共用；绝不把 guidance 或仅历史 enabled=true
    的外部运行时技能当成可执行。"""
    adapter = str(skill.get("adapter") or "unknown")
    enabled = bool(skill.get("enabled"))
    if not runtime_ready:
        return "unavailable", "当前执行内核尚未就绪，无法开始专家对话。"
    if not provider_ready:
        return "unavailable", "尚未配置可用的模型服务商，请先到 AI 管理添加。"
    if not enabled:
        if adapter == "unavailable":
            return "unavailable", "需要外部运行环境，当前未启用；不会执行代码或实时取数。"
        return "unavailable", "该配套技能已停用，请到 AI 管理重新启用。"
    if adapter == "unavailable":
        return "unavailable", "需要外部运行环境，当前未启用；不会执行代码或实时取数。"
    if adapter == "guidance":
        return "limited", "仅提供方法指引，不执行代码或实时取数。"
    if adapter == "ready":
        if not tools_allowed:
            return "limited", "当前账号没有调用只读工具的权限（需要 report.tools.use），仅能获得文字指导。"
        return "ready", ""
    return "unavailable", "适配器状态未知，当前不会执行。"


def _expert_availability(
    skills: List[Dict[str, Any]],
    runtime: Dict[str, Any],
    *,
    provider_ready: bool,
) -> Dict[str, Any]:
    """只从服务端已算出的有效技能状态汇总，不由前端推断。"""
    states = [str(skill.get("state") or "unavailable") for skill in skills]
    reasons: List[str] = []
    if not runtime.get("ready"):
        reasons.append("当前执行内核尚未就绪。")
    if not provider_ready:
        reasons.append("尚未配置可用的模型服务商，请先到 AI 管理添加。")
    if any(state == "ready" for state in states):
        state = "ready"
    elif any(state == "limited" for state in states):
        state = "limited"
    else:
        state = "unavailable"
        if not reasons:
            reasons.append("该专家暂无已启用的配套技能，请到 AI 管理检查技能状态。")
    if state == "limited":
        for skill in skills:
            if skill.get("state") != "limited":
                continue
            reason = str(skill.get("stateReason") or "").strip()
            if reason and reason not in reasons:
                reasons.append(reason)
    if state == "ready":
        # 已有一项真实可执行能力；其余技能的限制仍保留在逐条 capabilities/skills 中。
        reasons = []
    return {"state": state, "reasons": reasons}


def expert_public_dict(
    db: Session, expert: AiExpert, current_user: Optional[Any] = None
) -> Dict[str, Any]:
    """列表/SSE 摘要安全字段，绝不包含 instructions。"""
    skill_id = None
    if expert.default_skill_code:
        skill_id = (
            db.query(AiSkill.id).filter(AiSkill.code == expert.default_skill_code).scalar()
        )
    catalog_entry = OCTOP_EXPERTS_BY_CODE.get(expert.code) or {}
    skill_codes = list(catalog_entry.get("skill_codes") or [])
    skills: List[Dict[str, Any]] = []
    if skill_codes:
        rows = db.query(AiSkill).filter(AiSkill.code.in_(skill_codes)).all()
        by_code = {row.code: row for row in rows}
        # 目录顺序就是界面顺序；不要按 id 或数据库返回顺序重排。
        for code in skill_codes:
            row = by_code.get(code)
            if row is not None:
                skills.append(_expert_public_skill(db, expert, row))
    runtime = expert_runtime_status()
    runtime_ready = bool(runtime.get("ready"))
    provider_ready = _provider_ready(db)
    tools_allowed = _tools_allowed(db, current_user)
    capabilities: List[Dict[str, Any]] = []
    for skill in skills:
        state, reason = _skill_effective_state(
            skill,
            runtime_ready=runtime_ready,
            provider_ready=provider_ready,
            tools_allowed=tools_allowed,
        )
        # 旧 adapter/availabilityLabel 原样保留，state 是当前用户本次可见的有效状态。
        skill["state"] = state
        skill["stateReason"] = reason
        capabilities.append({
            "label": skill.get("title") or skill.get("code") or "",
            "state": state,
            "reason": reason,
            "skillCode": skill.get("code") or "",
        })
    # R4：真正决定专家对话的是独立绑定解析结果；旧 skills 字段保留为目录兼容视图。
    from app.services import ai_skill_bindings

    skill_binding = ai_skill_bindings.resolve_expert_skill_plan(db, expert, current_user)
    for entry in list(skill_binding.get("effectiveSkills") or []) + list(skill_binding.get("boundSkills") or []):
        state, reason = _skill_effective_state(
            entry, runtime_ready=runtime_ready, provider_ready=provider_ready,
            tools_allowed=tools_allowed,
        )
        entry["state"] = state
        entry["stateReason"] = reason
    skill_binding["skillCount"] = len(skill_binding.get("boundSkills") or [])
    skill_binding["packageCount"] = len(skill_binding.get("boundPackages") or [])
    skill_binding["effectiveSkillCount"] = len(skill_binding.get("effectiveSkills") or [])
    # R4：配置了绑定的专家，可用状态必须由真正会生效的技能决定，而不是由旧目录里
    # 恰好仍处于启用状态的技能决定。未绑定专家保留旧行为（按账号授权使用普通工具）。
    if skill_binding.get("configured"):
        availability = _expert_availability(
            list(skill_binding.get("effectiveSkills") or []),
            runtime,
            provider_ready=provider_ready,
        )
        if not skill_binding.get("effectiveSkills"):
            block_reason = ai_skill_bindings.plan_block_reason(skill_binding)
            if block_reason and block_reason not in availability["reasons"]:
                availability["reasons"].insert(0, block_reason)
    else:
        availability = _expert_availability(
            skills, runtime, provider_ready=provider_ready
        )
    return {
        "id": expert.id,
        "code": expert.code,
        "name": expert.name,
        "emoji": expert.emoji or "",
        "color": catalog_entry.get("color", ""),
        "iconName": catalog_entry.get("icon_name", ""),
        "tagline": expert.tagline or "",
        "description": expert.description or "",
        "welcome": expert.welcome or "",
        "quickPrompts": list(expert.quick_prompts or []),
        "defaultSkillId": skill_id,
        "defaultSkillCode": expert.default_skill_code,
        "skills": skills,
        "runtime": runtime,
        "availability": availability,
        "capabilities": capabilities,
        "skillBinding": skill_binding,
        "webResearch": ai_web_research.web_research_for_user(db, current_user),
        "version": expert.version,
        "source": expert.source or "",
        "sourceVersion": expert.source_version or "",
        "sourceHash": expert.source_hash or "",
        "sourceHashes": _source_hashes_for(expert.code),
        "builtin": bool(expert.builtin),
        "enabled": bool(expert.enabled),
        "sortOrder": expert.sort_order or 0,
        "createTime": expert.create_time.isoformat() if expert.create_time else "",
        "updateTime": expert.update_time.isoformat() if expert.update_time else "",
    }


def expert_summary(expert: AiExpert) -> Dict[str, Any]:
    return {
        "id": expert.id,
        "code": expert.code,
        "name": expert.name,
        "emoji": expert.emoji or "",
        "version": expert.version,
    }


def run_context_dict(ctx: Optional[AiRunContext], manifest: Optional[Any] = None) -> Optional[Dict[str, Any]]:
    """把持久化的 run 快照映射为前端可读 context；旧 run 返回 None。"""
    if ctx is None:
        return None
    expert = None
    if ctx.expert_code or ctx.expert_name or ctx.expert_version:
        expert = {
            "code": ctx.expert_code,
            "name": ctx.expert_name,
            "version": ctx.expert_version,
            "hash": ctx.expert_hash or "",
        }
    skill = None
    if ctx.skill_id is not None or ctx.skill_code or ctx.skill_name:
        skill = {
            "id": ctx.skill_id,
            "code": ctx.skill_code,
            "name": ctx.skill_name,
            "title": ctx.skill_name,
            "version": ctx.skill_version,
        }
    payload = {
        "expert": expert,
        "skill": skill,
        "allowedTools": list(ctx.allowed_tools or []),
    }
    if manifest is not None:
        from app.services import ai_skill_bindings

        binding = ai_skill_bindings.manifest_public(manifest)
        if binding is not None:
            payload["skillBinding"] = binding
    return payload
