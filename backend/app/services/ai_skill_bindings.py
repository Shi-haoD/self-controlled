"""R4：真实技能包、专家技能绑定与运行工具范围解析。

独立绑定表是管理员配置的唯一真相；内置专家 default_skill_code 只在第一次初始化
时作为默认绑定种子，之后种子重跑不会覆盖。解析只按当前用户权限返回可用技能，
不会在全部不可用时退化成全工具。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from app.core.perms import is_superuser
from app.models.ai import (
    AiExpert, AiExpertSkill, AiExpertSkillConfig, AiExpertSkillConfigRevision,
    AiExpertSkillPackage, AiRunSkillManifest, AiSkill, AiSkillPackage,
    AiSkillPackageItem,
)
from app.services.ai_octop_catalog import skill_metadata


def _is_admin(user: Any, db: Session) -> bool:
    return bool(user is not None and is_superuser(user, db))


def _visible(skill: AiSkill, user: Any, db: Session) -> bool:
    if skill is None:
        return False
    if user is None:
        return bool(skill.builtin)
    return _is_admin(user, db) or bool(skill.builtin) or skill.owner_id == user.id


def _skill_brief(skill: AiSkill) -> Dict[str, Any]:
    payload = {
        "id": skill.id,
        "code": skill.code or "",
        "title": skill.title or "",
        "description": skill.description or "",
        "version": skill.version or 1,
        "enabled": bool(skill.enabled),
        "builtin": bool(skill.builtin),
        "ownerId": skill.owner_id,
        "allowedTools": list(skill.allowed_tools or []),
    }
    payload.update(skill_metadata(skill.code or ""))
    return payload


def _unusable_reason(skill: AiSkill, user: Any, db: Session) -> str:
    if not _visible(skill, user, db):
        return "当前账号无权使用该技能"
    if not bool(skill.enabled):
        return "技能已停用"
    if str(skill_metadata(skill.code or "").get("adapter") or "") == "unavailable":
        return "依赖的外部运行时尚未接入"
    return ""


def _coord(value: Any, label: str) -> List[int]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(label + " 必须是数组")
    result: List[int] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int):
            raise ValueError(label + " 只允许整数 ID")
        if item not in result:
            result.append(item)
    return result


def _skill_rows(db: Session, ids: Sequence[int]) -> List[AiSkill]:
    if not ids:
        return []
    rows = db.query(AiSkill).filter(AiSkill.id.in_(list(ids))).all()
    by_id = {row.id: row for row in rows}
    return [by_id[i] for i in ids if i in by_id]


def _package_rows(db: Session, ids: Sequence[int]) -> List[AiSkillPackage]:
    if not ids:
        return []
    rows = db.query(AiSkillPackage).filter(AiSkillPackage.id.in_(list(ids))).all()
    by_id = {row.id: row for row in rows}
    return [by_id[i] for i in ids if i in by_id]


def package_members(db: Session, package_id: int) -> List[Tuple[AiSkillPackageItem, AiSkill]]:
    items = (
        db.query(AiSkillPackageItem)
        .filter(AiSkillPackageItem.package_id == package_id)
        .order_by(AiSkillPackageItem.sort_order.asc(), AiSkillPackageItem.id.asc())
        .all()
    )
    rows = _skill_rows(db, [int(item.skill_id) for item in items])
    by_id = {row.id: row for row in rows}
    return [(item, by_id[item.skill_id]) for item in items if item.skill_id in by_id]


def package_public(db: Session, package: AiSkillPackage, user: Any = None) -> Dict[str, Any]:
    """包详情：按 sort_order 返回成员，工具是成员工具的去重并集。"""
    members = package_members(db, package.id)
    skills: List[Dict[str, Any]] = []
    tools: List[str] = []
    for _item, skill in members:
        if not _visible(skill, user, db):
            continue
        brief = _skill_brief(skill)
        reason = _unusable_reason(skill, user, db)
        brief["usable"] = not reason
        brief["reason"] = reason
        skills.append(brief)
        for name in skill.allowed_tools or []:
            if name not in tools:
                tools.append(name)
    return {
        "id": package.id,
        "code": package.code or "",
        "name": package.name or "",
        "description": package.description or "",
        "version": package.version or 1,
        "enabled": bool(package.enabled),
        "skillIds": [int(item.skill_id) for item, _skill in members],
        "skills": skills,
        "allowedTools": tools,
        "createTime": package.create_time.isoformat() if package.create_time else "",
        "updateTime": package.update_time.isoformat() if package.update_time else "",
    }


def list_packages(db: Session, user: Any, include_disabled: bool = False) -> List[Dict[str, Any]]:
    query = db.query(AiSkillPackage).order_by(AiSkillPackage.id.asc())
    if not include_disabled:
        query = query.filter(AiSkillPackage.enabled.is_(True))
    return [package_public(db, package, user) for package in query.all()]


def create_package(
    db: Session, *, code: str, name: str, description: str, enabled: bool,
    skill_ids: Sequence[int], actor: Any,
) -> AiSkillPackage:
    if db.query(AiSkillPackage).filter(AiSkillPackage.code == code).first() is not None:
        raise ValueError("技能包 code 已存在")
    ids = _coord(list(skill_ids), "skillIds")
    if len(ids) != len(list(skill_ids)):
        raise ValueError("技能列表包含重复项")
    missing = set(ids) - {row.id for row in _skill_rows(db, ids)}
    if missing:
        raise ValueError("技能不存在：" + "、".join(str(i) for i in sorted(missing)))
    package = AiSkillPackage(
        code=code, name=name, description=description, version=1, enabled=bool(enabled),
    )
    db.add(package)
    db.flush()
    for index, skill_id in enumerate(ids):
        db.add(AiSkillPackageItem(package_id=package.id, skill_id=skill_id, sort_order=index))
    db.commit()
    db.refresh(package)
    return package


def update_package(
    db: Session, package: AiSkillPackage, *, fields: Dict[str, Any], skill_ids: Optional[Sequence[int]],
    actor_id: Optional[int] = None,
) -> AiSkillPackage:
    if "name" in fields:
        package.name = fields["name"]
    if "description" in fields:
        package.description = fields["description"]
    if "enabled" in fields:
        package.enabled = bool(fields["enabled"])
    if skill_ids is not None:
        ids = _coord(list(skill_ids), "skillIds")
        if len(ids) != len(list(skill_ids)):
            raise ValueError("技能列表包含重复项")
        missing = set(ids) - {row.id for row in _skill_rows(db, ids)}
        if missing:
            raise ValueError("技能不存在：" + "、".join(str(i) for i in sorted(missing)))
        db.query(AiSkillPackageItem).filter(AiSkillPackageItem.package_id == package.id).delete(
            synchronize_session=False
        )
        db.flush()
        for index, skill_id in enumerate(ids):
            db.add(AiSkillPackageItem(package_id=package.id, skill_id=skill_id, sort_order=index))
    effective_changed = "enabled" in fields or skill_ids is not None
    package.version = int(package.version or 1) + 1
    package.update_time = datetime.now()
    db.flush()
    if effective_changed:
        # 包成员/启停变化会改变所有绑定专家的有效集；给每个绑定写一个新修订，
        # 以保留改前/改后的审计快照，并推进 bindingVersion。
        rows = db.query(AiExpertSkillPackage).filter(
            AiExpertSkillPackage.package_id == package.id
        ).all()
        for expert_id in sorted({int(row.expert_id) for row in rows}):
            _bump_expert_config(db, expert_id, actor_id)
    db.commit()
    db.refresh(package)
    return package


def _config_snapshot(db: Session, expert: AiExpert, version: int) -> Dict[str, Any]:
    cfg = _get_config(db, expert.id)
    direct = (
        db.query(AiExpertSkill).filter(AiExpertSkill.expert_id == expert.id)
        .order_by(AiExpertSkill.sort_order.asc(), AiExpertSkill.id.asc()).all()
    )
    package_rows = (
        db.query(AiExpertSkillPackage).filter(AiExpertSkillPackage.expert_id == expert.id)
        .order_by(AiExpertSkillPackage.sort_order.asc(), AiExpertSkillPackage.id.asc()).all()
    )
    skill_by_id = {row.id: row for row in _skill_rows(db, [int(r.skill_id) for r in direct])}
    packages: List[Dict[str, Any]] = []
    package_by_id = {row.id: row for row in _package_rows(db, [int(r.package_id) for r in package_rows])}
    for row in package_rows:
        package = package_by_id.get(row.package_id)
        if package is None:
            continue
        members = package_members(db, package.id)
        packages.append({
            "id": package.id, "code": package.code or "", "name": package.name or "",
            "version": package.version or 1, "enabled": bool(package.enabled),
            "skillIds": [int(item.skill_id) for item, _skill in members],
            "skills": [
                {"id": skill.id, "code": skill.code or "", "title": skill.title or "",
                 "version": skill.version or 1, "enabled": bool(skill.enabled)}
                for item, skill in members
            ],
        })
    return {
        "expertId": expert.id,
        "expertCode": expert.code,
        "expertName": expert.name or "",
        "expertVersion": expert.version or 1,
        "bindingVersion": int(version),
        "skills": [
            {"id": skill.id, "code": skill.code or "", "title": skill.title or "",
             "version": skill.version or 1, "enabled": bool(skill.enabled)}
            for skill in [skill_by_id.get(row.skill_id) for row in direct] if skill is not None
        ],
        "packages": packages,
    }


def _write_revision(db: Session, expert: AiExpert, version: int, actor_id: Optional[int]) -> None:
    snapshot = _config_snapshot(db, expert, version)
    db.add(AiExpertSkillConfigRevision(
        expert_id=expert.id, version=version, snapshot=snapshot, changed_by=actor_id,
        create_time=datetime.now(),
    ))


def _get_config(db: Session, expert_id: int) -> Optional[AiExpertSkillConfig]:
    return (
        db.query(AiExpertSkillConfig).filter(AiExpertSkillConfig.expert_id == expert_id).first()
    )


def ensure_default_binding_for_expert(db: Session, expert: AiExpert) -> Optional[AiExpertSkillConfig]:
    """首次为老专家补 default_skill_code 绑定；已有配置（包括空绑定）绝不覆盖。"""
    cfg = _get_config(db, expert.id)
    if cfg is not None:
        return cfg
    code = (expert.default_skill_code or "").strip()
    if not code:
        return None
    skill = db.query(AiSkill).filter(AiSkill.code == code).first()
    if skill is None:
        return None
    cfg = AiExpertSkillConfig(expert_id=expert.id, version=1, updated_by=None)
    db.add(cfg)
    db.flush()
    db.add(AiExpertSkill(expert_id=expert.id, skill_id=skill.id, sort_order=0))
    db.flush()
    _write_revision(db, expert, 1, None)
    db.commit()
    db.refresh(cfg)
    return cfg


def ensure_missing_default_bindings(db: Session) -> int:
    """幂等补齐缺失的默认绑定；调用方负责 commit。返回新建配置数。"""
    changed = 0
    for expert in db.query(AiExpert).order_by(AiExpert.id.asc()).all():
        if _get_config(db, expert.id) is not None:
            continue
        if ensure_default_binding_for_expert(db, expert) is not None:
            changed += 1
    return changed


def _bound_rows(db: Session, expert_id: int):
    direct = (
        db.query(AiExpertSkill).filter(AiExpertSkill.expert_id == expert_id)
        .order_by(AiExpertSkill.sort_order.asc(), AiExpertSkill.id.asc()).all()
    )
    packages = (
        db.query(AiExpertSkillPackage).filter(AiExpertSkillPackage.expert_id == expert_id)
        .order_by(AiExpertSkillPackage.sort_order.asc(), AiExpertSkillPackage.id.asc()).all()
    )
    return direct, packages


def _plan_from_config(db: Session, expert: AiExpert, user: Any, cfg: Optional[AiExpertSkillConfig]) -> Dict[str, Any]:
    if cfg is None:
        return {
            "expertId": expert.id, "expertCode": expert.code, "configured": False,
            "bindingVersion": None, "selectionMode": "unbound",
            "boundSkills": [], "boundPackages": [], "effectiveSkills": [],
            "effectivePackages": [], "ignoredSkills": [], "ignoredPackages": [],
            "allowedTools": [], "warnings": ["此专家尚未配置技能绑定，将按当前账号已授权的 Agent 工具运行。"],
        }
    direct, pkg_bindings = _bound_rows(db, expert.id)
    direct_skills = _skill_rows(db, [int(r.skill_id) for r in direct])
    skill_by_id = {row.id: row for row in direct_skills}
    bound_skills: List[Dict[str, Any]] = []
    effective: Dict[int, Dict[str, Any]] = {}
    ignored: Dict[int, Dict[str, Any]] = {}
    warnings: List[str] = []

    def add_candidate(skill: AiSkill, source: str) -> None:
        reason = _unusable_reason(skill, user, db)
        if reason:
            if skill.id not in ignored:
                item = _skill_brief(skill)
                item.update({"reason": reason, "sources": []})
                ignored[skill.id] = item
            if source not in ignored[skill.id]["sources"]:
                ignored[skill.id]["sources"].append(source)
            return
        if skill.id not in effective:
            item = _skill_brief(skill)
            item["sources"] = []
            effective[skill.id] = item
        if source not in effective[skill.id]["sources"]:
            effective[skill.id]["sources"].append(source)

    for row in direct:
        skill = skill_by_id.get(row.skill_id)
        if skill is None:
            continue
        brief = _skill_brief(skill)
        reason = _unusable_reason(skill, user, db)
        brief.update({"usable": not reason, "reason": reason})
        bound_skills.append(brief)
        add_candidate(skill, "专家直绑")

    bound_packages: List[Dict[str, Any]] = []
    effective_packages: List[Dict[str, Any]] = []
    ignored_packages: List[Dict[str, Any]] = []
    pkg_by_id = {row.id: row for row in _package_rows(db, [int(p.package_id) for p in pkg_bindings])}
    for binding in pkg_bindings:
        package = pkg_by_id.get(binding.package_id)
        if package is None:
            continue
        members = package_members(db, package.id)
        pkg_info = {
            "id": package.id, "code": package.code or "", "name": package.name or "",
            "description": package.description or "", "version": package.version or 1,
            "enabled": bool(package.enabled), "skillIds": [int(item.skill_id) for item, _s in members],
        }
        pkg_info["skills"] = [
            {"id": skill.id, "code": skill.code or "", "title": skill.title or "",
             "version": skill.version or 1, "enabled": bool(skill.enabled),
             "allowedTools": list(skill.allowed_tools or [])}
            for _item, skill in members
        ]
        bound_packages.append(pkg_info)
        if not package.enabled:
            ignored_packages.append({
                "id": package.id, "code": package.code or "", "name": package.name or "",
                "reason": "技能包已停用",
            })
            warnings.append("技能包「%s」已停用，已忽略。" % (package.name or package.code))
            continue
        for _item, skill in members:
            add_candidate(skill, "技能包「%s」" % (package.name or package.code))
        if any(skill.id in effective for _item, skill in members):
            effective_packages.append({
                "id": package.id, "code": package.code or "", "name": package.name or "",
                "version": package.version or 1, "skillIds": [int(item.skill_id) for item, _s in members],
                "effectiveSkillIds": [int(item.skill_id) for item, skill in members if skill.id in effective],
            })
        else:
            # It still had no usable skills. Record it as ignored as well for explicit UI reason.
            ignored_packages.append({
                "id": package.id, "code": package.code or "", "name": package.name or "",
                "reason": "技能包内没有当前账号可用的技能",
            })
            warnings.append("技能包「%s」没有可用技能，已忽略。" % (package.name or package.code))

    for item in ignored.values():
        warnings.append("技能「%s」已忽略：%s" % (item.get("title") or item.get("code"), item.get("reason") or ""))
    effective_list = list(effective.values())
    allowed: List[str] = []
    for skill in effective_list:
        for name in skill.get("allowedTools") or []:
            if name not in allowed:
                allowed.append(name)
    if not effective_list:
        warnings.append("此专家当前没有可用技能，请管理员在「AI 运行中心 → 专家 → 配置技能」修复。")
        ignored_packages = ignored_packages or []
    elif not allowed:
        warnings.append("生效技能没有声明可用工具，本轮将不携带工具。")
    return {
        "expertId": expert.id, "expertCode": expert.code, "configured": True,
        "bindingVersion": int(cfg.version or 1), "selectionMode": "expert_default",
        "boundSkills": bound_skills, "boundPackages": bound_packages,
        "effectiveSkills": effective_list, "effectivePackages": effective_packages,
        "ignoredSkills": list(ignored.values()), "ignoredPackages": ignored_packages,
        "allowedTools": allowed, "warnings": warnings,
    }


def resolve_expert_skill_plan(db: Session, expert: AiExpert, user: Any) -> Dict[str, Any]:
    cfg = ensure_default_binding_for_expert(db, expert)
    return _plan_from_config(db, expert, user, cfg)


def explicit_skill_plan(skill: AiSkill, user: Any, db: Session) -> Dict[str, Any]:
    """用户明确选择单个技能时的严格范围，不走专家绑定。"""
    entry = _skill_brief(skill)
    entry["sources"] = ["本次明确选择"]
    allowed = list(skill.allowed_tools or [])
    return {
        "expertId": None, "expertCode": None, "configured": True,
        "bindingVersion": None, "selectionMode": "explicit_skill",
        "boundSkills": [_skill_brief(skill)], "boundPackages": [],
        "effectiveSkills": [entry], "effectivePackages": [],
        "ignoredSkills": [], "ignoredPackages": [],
        "allowedTools": allowed, "warnings": [],
    }


def plan_block_reason(plan: Dict[str, Any]) -> str:
    if plan.get("selectionMode") == "unbound" or plan.get("effectiveSkills"):
        return ""
    warnings = [str(x) for x in plan.get("warnings") or []]
    return "该专家当前没有可用技能。以下是配置检查结果：" + "；".join(warnings)


def plan_instructions(db: Session, plan: Dict[str, Any]) -> str:
    rows = _skill_rows(db, [int(s["id"]) for s in plan.get("effectiveSkills") or []])
    by_id = {row.id: row for row in rows}
    parts: List[str] = []
    for entry in plan.get("effectiveSkills") or []:
        skill = by_id.get(int(entry["id"]))
        if skill is None:
            continue
        text = str(skill.instructions or "").strip()
        if text:
            parts.append("【技能：%s】\n%s" % (skill.title or skill.code, text))
    return "\n\n".join(parts)


def _clean_skill(entry: Dict[str, Any]) -> Dict[str, Any]:
    keep = ("id", "code", "title", "description", "version", "enabled", "builtin",
            "ownerId", "allowedTools", "sources", "usable", "reason")
    return {key: entry[key] for key in keep if key in entry}


def _clean_package(entry: Dict[str, Any]) -> Dict[str, Any]:
    result = {k: entry[k] for k in ("id", "code", "name", "description", "version", "enabled",
                                    "skillIds", "effectiveSkillIds", "reason") if k in entry}
    if "skills" in entry:
        result["skills"] = [
            {k: s[k] for k in ("id", "code", "title", "version", "enabled", "allowedTools") if k in s}
            for s in entry.get("skills") or []
        ]
    return result


def plan_skill_meta(plan: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """传给 runner/SSE 的轻量技能摘要：保留旧 id/title/code/version 兼容字段。"""
    if plan.get("selectionMode") == "unbound" or not plan.get("effectiveSkills"):
        return None
    primary = plan["effectiveSkills"][0]
    return {
        "id": primary["id"], "title": primary.get("title") or primary.get("code") or "",
        "code": primary.get("code") or "", "version": str(primary.get("version") or 1),
        "selectionMode": plan.get("selectionMode"),
        "bindingVersion": plan.get("bindingVersion"),
        "boundSkills": [_clean_skill(x) for x in plan.get("boundSkills") or []],
        "boundPackages": [_clean_package(x) for x in plan.get("boundPackages") or []],
        "effectiveSkills": [_clean_skill(x) for x in plan.get("effectiveSkills") or []],
        "effectivePackages": [
            {k: x[k] for k in ("id", "code", "name", "version", "skillIds", "effectiveSkillIds") if k in x}
            for x in plan.get("effectivePackages") or []
        ],
        "ignoredSkills": [_clean_skill(x) for x in plan.get("ignoredSkills") or []],
        "ignoredPackages": [
            {k: x[k] for k in ("id", "code", "name", "reason") if k in x}
            for x in plan.get("ignoredPackages") or []
        ],
        "allowedTools": list(plan.get("allowedTools") or []),
        "warnings": list(plan.get("warnings") or []),
    }


def save_run_manifest(
    db: Session, *, run_id: int, conversation_id: Optional[int], user_id: Optional[int],
    expert_meta: Optional[Dict[str, Any]], skill_meta: Optional[Dict[str, Any]],
    allowed_tools: Sequence[str],
) -> None:
    """运行快照：把真正下发的有效技能、包、忽略原因和最终工具记录一次。"""
    if not isinstance(skill_meta, dict) or not skill_meta.get("selectionMode"):
        return  # 旧调用方没有 R4 metadata，不凭空创建半份清单
    if db.query(AiRunSkillManifest.id).filter(AiRunSkillManifest.run_id == run_id).first():
        return
    expert = expert_meta or {}
    row = AiRunSkillManifest(
        run_id=run_id, conversation_id=conversation_id, user_id=user_id,
        expert_id=expert.get("id"), expert_code=expert.get("code"),
        binding_version=skill_meta.get("bindingVersion"),
        selection_mode=skill_meta.get("selectionMode"),
        bound_skills=list(skill_meta.get("boundSkills") or []),
        bound_packages=list(skill_meta.get("boundPackages") or []),
        effective_skills=list(skill_meta.get("effectiveSkills") or []),
        ignored_skills=list(skill_meta.get("ignoredSkills") or []),
        ignored_packages=list(skill_meta.get("ignoredPackages") or []),
        allowed_tools=list(allowed_tools or []),
    )
    db.add(row)


def manifest_public(row: Optional[AiRunSkillManifest]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    ignored_ids = {item.get("id") for item in (row.ignored_packages or []) if isinstance(item, dict)}
    bound_packages = list(row.bound_packages or [])
    effective_packages = [
        {"id": item.get("id"), "code": item.get("code"), "name": item.get("name"),
         "version": item.get("version")}
        for item in bound_packages
        if isinstance(item, dict) and item.get("id") not in ignored_ids
    ]
    return {
        "runId": row.run_id, "conversationId": row.conversation_id, "userId": row.user_id,
        "expertId": row.expert_id, "expertCode": row.expert_code,
        "bindingVersion": row.binding_version, "selectionMode": row.selection_mode,
        "boundSkills": list(row.bound_skills or []), "boundPackages": bound_packages,
        "effectiveSkills": list(row.effective_skills or []), "effectivePackages": effective_packages,
        "ignoredSkills": list(row.ignored_skills or []), "ignoredPackages": list(row.ignored_packages or []),
        "allowedTools": list(row.allowed_tools or []),
        "createTime": row.create_time.isoformat() if row.create_time else "",
    }


def revisions_public(db: Session, expert_id: int, limit: int = 50) -> List[Dict[str, Any]]:
    rows = (
        db.query(AiExpertSkillConfigRevision)
        .filter(AiExpertSkillConfigRevision.expert_id == expert_id)
        .order_by(AiExpertSkillConfigRevision.version.desc(), AiExpertSkillConfigRevision.id.desc())
        .limit(limit).all()
    )
    return [{
        "id": row.id, "version": row.version, "changedBy": row.changed_by,
        "createTime": row.create_time.isoformat() if row.create_time else "",
        "snapshot": row.snapshot or {},
    } for row in rows]


def replace_expert_binding(
    db: Session, expert: AiExpert, *, skill_ids: Sequence[int], package_ids: Sequence[int],
    actor: Any,
) -> Dict[str, Any]:
    ids = _coord(list(skill_ids), "skillIds")
    package_ids = _coord(list(package_ids), "packageIds")
    if len(ids) != len(list(skill_ids)):
        raise ValueError("技能列表包含重复项")
    if len(package_ids) != len(list(package_ids)):
        raise ValueError("技能包列表包含重复项")
    missing_skills = set(ids) - {row.id for row in _skill_rows(db, ids)}
    if missing_skills:
        raise ValueError("技能不存在：" + "、".join(str(i) for i in sorted(missing_skills)))
    missing_packages = set(package_ids) - {row.id for row in _package_rows(db, package_ids)}
    if missing_packages:
        raise ValueError("技能包不存在：" + "、".join(str(i) for i in sorted(missing_packages)))
    cfg = ensure_default_binding_for_expert(db, expert)
    new_cfg = cfg is None
    if new_cfg:
        cfg = AiExpertSkillConfig(expert_id=expert.id, version=1, updated_by=actor.id)
        db.add(cfg)
        db.flush()
    db.query(AiExpertSkill).filter(AiExpertSkill.expert_id == expert.id).delete(synchronize_session=False)
    db.query(AiExpertSkillPackage).filter(AiExpertSkillPackage.expert_id == expert.id).delete(
        synchronize_session=False
    )
    db.flush()
    for index, skill_id in enumerate(ids):
        db.add(AiExpertSkill(expert_id=expert.id, skill_id=skill_id, sort_order=index))
    for index, package_id in enumerate(package_ids):
        db.add(AiExpertSkillPackage(expert_id=expert.id, package_id=package_id, sort_order=index))
    if not new_cfg:
        cfg.version = int(cfg.version or 1) + 1
    cfg.updated_by = actor.id
    cfg.update_time = datetime.now()
    db.flush()
    _write_revision(db, expert, cfg.version, actor.id)
    db.commit()
    db.refresh(cfg)
    return _plan_from_config(db, expert, actor, cfg)


def _bump_expert_config(db: Session, expert_id: int, actor_id: Optional[int]) -> None:
    cfg = _get_config(db, expert_id)
    if cfg is None:
        return
    expert = db.get(AiExpert, expert_id)
    if expert is None:
        return
    cfg.version = int(cfg.version or 1) + 1
    cfg.updated_by = actor_id
    cfg.update_time = datetime.now()
    db.flush()
    _write_revision(db, expert, cfg.version, actor_id)


def cleanup_skill_dependencies(db: Session, skill_id: int, actor_id: Optional[int]) -> None:
    """删除技能前清理直接绑定与包成员，并给受影响配置留修订版本。"""
    direct = db.query(AiExpertSkill).filter(AiExpertSkill.skill_id == skill_id).all()
    direct_expert_ids = [int(row.expert_id) for row in direct]
    package_items = db.query(AiSkillPackageItem).filter(AiSkillPackageItem.skill_id == skill_id).all()
    package_ids = sorted({int(row.package_id) for row in package_items})
    expert_ids = set(direct_expert_ids)
    for package_id in package_ids:
        rows = db.query(AiExpertSkillPackage).filter(AiExpertSkillPackage.package_id == package_id).all()
        expert_ids.update(int(row.expert_id) for row in rows)
    for row in direct:
        db.delete(row)
    for row in package_items:
        db.delete(row)
    for package_id in package_ids:
        pkg = db.get(AiSkillPackage, package_id)
        if pkg is not None:
            pkg.version = int(pkg.version or 1) + 1
            pkg.update_time = datetime.now()
    db.flush()
    for expert_id in sorted(expert_ids):
        _bump_expert_config(db, expert_id, actor_id)


def delete_package(db: Session, package: AiSkillPackage, actor_id: Optional[int]) -> None:
    bindings = db.query(AiExpertSkillPackage).filter(
        AiExpertSkillPackage.package_id == package.id
    ).all()
    expert_ids = sorted({int(row.expert_id) for row in bindings})
    for row in bindings:
        db.delete(row)
    db.query(AiSkillPackageItem).filter(AiSkillPackageItem.package_id == package.id).delete(
        synchronize_session=False
    )
    db.flush()
    db.delete(package)
    db.flush()
    for expert_id in expert_ids:
        _bump_expert_config(db, expert_id, actor_id)
    db.commit()
