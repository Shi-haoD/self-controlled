"""AI 平台能力 API：技能、知识库、运行审计、评测、团队与定时任务。"""

import time
import inspect
import json
from functools import wraps
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import Text, cast, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1 import ai as ai_api
from app.api.v1 import ai_tools
from app.core.database import SessionLocal
from app.core.deps import get_db
from app.core.perms import is_superuser, require_perm
from app.models.ai import (
    AiApproval, AiConversation, AiEvalAttempt, AiEvalCase, AiKnowledgeDoc,
    AiMessage, AiProvider, AiRun, AiRunContext, AiRunStep, AiSchedule, AiScheduleRun,
    AiSkill, AiSkillPackage, AiSkillPackageItem, AiSkillVersion, AiTeam,
)
from app.models.user import User
from app.services import ai_agent, ai_octop_catalog, ai_provider_catalog
from app.services import ai_octop_sync
from app.services import ai_skill_bindings
from app.services import ai_overview
from app.services import ai_scheduler
from app.services import ai_runtime
from app.services import ai_tool_catalog
from app.utils.response import fail_response, success_response

router = APIRouter()

def _notify_octop_sync() -> None:
    """Best-effort debounced mirror after a Self-side skill/package mutation."""
    try:
        ai_octop_sync.schedule_octop_sync()
    except Exception:  # noqa: BLE001 - a mirror failure must not undo a successful local save
        pass


@router.get("/overview", summary="AI 运行总览（真实状态、迁移进度与能力边界）")
def get_ai_overview(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    """管理员看全局状态与全部服务商；其他账号看自己的用量、权限与相同边界。"""
    return success_response(data=ai_overview.build_overview(db, current_user))


@router.get("/tool-catalog", summary="AI 工具与 MCP 能力目录（当前账号真实可用性）")
def get_ai_tool_catalog(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    """从真实 TOOL 定义、账号权限、联网/沙箱开关与技能绑定生成，不另维护一份手写能力表。"""
    return success_response(data=ai_tool_catalog.build_tool_catalog(db, current_user))


@router.post("/tool-catalog/trial", summary="只读工具试运行（沿用账号权限、真实执行并记录审计）")
def trial_ai_tool(
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    """只试运行目录里标为 trialEligible 的工具；写/联网/交付/委派不会走这里绕过审批或配额。"""
    name = str(payload.get("name") or "").strip()
    raw_args = payload.get("args")
    if raw_args is None:
        raw_args = {}
    if not name:
        return fail_response("请选择要试运行的只读工具", 4000)
    if not isinstance(raw_args, dict):
        return fail_response("args 必须是 JSON 对象", 4000)
    try:
        if len(json.dumps(raw_args, ensure_ascii=False)) > 100000:
            return fail_response("试运行参数过大", 4000)
    except (TypeError, ValueError):
        return fail_response("args 必须是可序列化的 JSON 对象", 4000)
    catalog = ai_tool_catalog.build_tool_catalog(db, current_user)
    tool = next((row for row in catalog.get("tools", []) if row.get("name") == name), None)
    if tool is None:
        return fail_response("工具不存在", 4004)
    if not tool.get("trialEligible"):
        return fail_response(str(tool.get("trialReason") or "这个工具不能在目录里试运行"), 4003)
    outcome = ai_agent._run_tool_sync(int(current_user.id), name, raw_args)
    return success_response(data={
        "name": name,
        "ok": bool(outcome.get("ok")),
        "result": outcome.get("result"),
        "error": outcome.get("error"),
        "durationMs": int(outcome.get("durationMs") or 0),
        "citations": outcome.get("citations") or [],
    })


def _value_error_guard(fn):
    """把校验用的 ValueError 转成统一 fail_response，而不是 HTTP 500。"""
    if inspect.iscoroutinefunction(fn):
        @wraps(fn)
        async def _async_guarded(*args, **kwargs):
            try:
                return await fn(*args, **kwargs)
            except ValueError as exc:
                return fail_response(str(exc), 4000)
        return _async_guarded

    @wraps(fn)
    def _sync_guarded(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as exc:
            return fail_response(str(exc), 4000)
    return _sync_guarded

_BASE_TOOLS = [
    "project_overview", "list_tables", "describe_table", "list_datasets",
    "preview_dataset", "report_history", "api_routes",
]
_HOST_TOOLS = ["list_hosts", "host_monitor_status"]
_KB_TOOLS = ["search_knowledge", "get_knowledge_doc"]
_RUN_STATUSES = ("running", "success", "error", "cancelled")

BUILTIN_SKILLS = [
    {
        "code": "builtin_ops_overview", "title": "经营总览简报",
        "description": "汇总经营数据并生成只读简报",
        "instructions": "先浏览系统已有的数据集和报表，再按需读取数据，最后给出条理清晰的经营总览简报；所有结论都要有数据依据。",
        "allowed_tools": list(_BASE_TOOLS),
    },
    {
        "code": "builtin_host_health", "title": "主机健康巡检",
        "description": "巡检主机清单与最新监控指标（仅管理员）",
        "instructions": "先查看主机清单，再读取最新监控状态，指出风险主机和异常指标；不要输出任何凭据信息。",
        "allowed_tools": list(_HOST_TOOLS),
    },
    {
        "code": "builtin_knowledge_research", "title": "知识库研究",
        "description": "基于知识库文档回答问题并给出引用",
        "instructions": "先搜索知识库，再读取最相关文档，基于文档内容作答并注明引用来源；资料不足时明确说明。",
        "allowed_tools": list(_KB_TOOLS),
    },
    {
        "code": "builtin_office_documents", "title": "办公文档工作流",
        "description": "小办默认技能：整理 Markdown 内容并生成可下载的 Word、Excel、PPT、PDF 或 Markdown 文档",
        "instructions": (
            "把用户提供的材料整理成结构清晰、可直接交付的文档。先确认格式、标题与内容；"
            "缺失的事实不要编造，资料不足时只列待补充信息。需要时先检索知识库补充依据。"
            "只能在对话运行中通过 generate_document 生成真实文件（docx/xlsx/pptx/pdf/md），"
            "不要声称已读取本地文件、执行脚本、访问网络或生成图表宏。"
            "每次生成后用返回的 downloadUrl 提示用户下载，并说明文件格式与大小。"
        ),
        "allowed_tools": list(_BASE_TOOLS) + list(_KB_TOOLS) + ["list_issues", "generate_document"],
    },
]

# Octop 导入技能沿用同一张目录；原始脚本/外部运行时不会在运行时被调用。
# 每个技能的 enabled 是初始值；已经入库的 builtin 技能保留管理员的选择。
BUILTIN_SKILLS.extend({
    "code": item["code"],
    "title": item["title"],
    "description": item["description"],
    "instructions": item["instructions"],
    "allowed_tools": list(_BASE_TOOLS) + list(_KB_TOOLS) + ["generate_document"],
    "enabled": item["enabled"],
} for item in ai_octop_catalog.OCTOP_SKILLS)

BUILTIN_TEAM = {
    "name": "经营×运维联合巡检",
    "description": "经营、主机运维、知识研究、首席综合四个角色顺序协作",
    "instructions": "各成员依次完成自己的只读调研，首席综合员在最后汇总全部结果，输出统一行动建议。",
    "members": [
        {"name": "经营分析师", "role": "经营数据分析", "instructions": "基于经营数据与报表给出关键发现和风险。", "allowedTools": list(_BASE_TOOLS)},
        {"name": "主机运维工程师", "role": "主机运维巡检", "instructions": "检查主机与监控指标，列出需要关注的主机。", "allowedTools": list(_HOST_TOOLS)},
        {"name": "知识研究员", "role": "知识库检索", "instructions": "检索知识库，提供与本次巡检相关的制度与经验。", "allowedTools": list(_KB_TOOLS)},
        {"name": "首席综合员", "role": "综合研判", "instructions": "综合前三位成员的发现，给出优先级与后续行动建议。", "allowedTools": []},
    ],
}


def _is_admin(user: User, db: Session) -> bool:
    return bool(is_superuser(user, db))


def _dt_text(value: Any) -> Optional[str]:
    return ai_agent._dt_text(value) if value is not None else None


def _clip(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = str(value)
    return text[:limit]


def _str_list(value: Any, field: str) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(field + " 必须为字符串数组")
    out: List[str] = []
    seen = set()
    for item in value:
        if not isinstance(item, str):
            raise ValueError(field + " 只能包含字符串")
        item = item.strip()
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _flag(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _int_opt(value: Any, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> Optional[int]:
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
        raise ValueError(field + " 不能小于 %d" % minimum)
    if maximum is not None and n > maximum:
        raise ValueError(field + " 不能大于 %d" % maximum)
    return n


def _required_text(payload: Dict[str, Any], key: str, label: str, limit: int) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label + "不能为空")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(label + "不能超过 %d 个字符" % limit)
    return value


def _optional_text(payload: Dict[str, Any], key: str, label: str, limit: int) -> str:
    value = payload.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(label + " 必须为字符串")
    if len(value) > limit:
        raise ValueError(label + "不能超过 %d 个字符" % limit)
    return value


# ---------------------------------------------------------------------------
# 内置技能 / 团队
# ---------------------------------------------------------------------------


def _restore_reserved_builtin(db: Session, skill: AiSkill, data: Dict[str, Any]) -> None:
    """把被抢注的保留 code 恢复成真正的内置技能，不信任其原有内容/归属。"""
    changed = False
    if not bool(skill.builtin):
        skill.builtin = True
        skill.owner_id = None
        skill.title = data["title"]
        skill.description = data["description"]
        skill.instructions = data["instructions"]
        skill.allowed_tools = list(data["allowed_tools"])
        skill.enabled = bool(data.get("enabled", True))
        skill.version = int(skill.version or 1) + 1
        db.add(AiSkillVersion(
            skill_id=skill.id, version=skill.version, title=skill.title,
            description=skill.description, instructions=skill.instructions,
            allowed_tools=list(skill.allowed_tools or []), created_by=None,
        ))
        changed = True
    elif skill.owner_id is not None:
        skill.owner_id = None
        changed = True
    if changed:
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


def ensure_builtins(db: Session) -> None:
    """幂等写入内置技能与团队；保留 code 被抢注时强制修复为内置。"""
    for data in BUILTIN_SKILLS:
        exists = db.query(AiSkill).filter(AiSkill.code == data["code"]).first()
        if exists:
            _restore_reserved_builtin(db, exists, data)
            continue
        skill = AiSkill(
            code=data["code"], title=data["title"], description=data["description"],
            instructions=data["instructions"], allowed_tools=list(data["allowed_tools"]),
            version=1, enabled=bool(data.get("enabled", True)), builtin=True, owner_id=None,
        )
        db.add(skill)
        try:
            db.flush()
            db.add(AiSkillVersion(
                skill_id=skill.id, version=1, title=skill.title,
                description=skill.description, instructions=skill.instructions,
                allowed_tools=list(skill.allowed_tools or []), created_by=None,
            ))
            db.commit()
        except IntegrityError:
            db.rollback()
            exists = db.query(AiSkill).filter(AiSkill.code == data["code"]).first()
            if exists:
                _restore_reserved_builtin(db, exists, data)
    exists_team = (
        db.query(AiTeam)
        .filter(AiTeam.builtin.is_(True), AiTeam.name == BUILTIN_TEAM["name"])
        .first()
    )
    if not exists_team:
        team = AiTeam(
            name=BUILTIN_TEAM["name"], description=BUILTIN_TEAM["description"],
            instructions=BUILTIN_TEAM["instructions"],
            members=[dict(m) for m in BUILTIN_TEAM["members"]],
            builtin=True, enabled=True, owner_id=None,
        )
        db.add(team)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


# ---------------------------------------------------------------------------
# 技能
# ---------------------------------------------------------------------------


def _skill_visible(user: User, db: Session, skill: AiSkill) -> bool:
    return _is_admin(user, db) or bool(skill.builtin) or skill.owner_id == user.id


def _skill_dict(skill: AiSkill, user: User, db: Session) -> Dict[str, Any]:
    admin = _is_admin(user, db)
    editable = admin or (skill.owner_id == user.id and not bool(skill.builtin))
    payload = {
        "id": skill.id, "code": skill.code, "title": skill.title,
        "description": skill.description or "", "instructions": skill.instructions or "",
        "allowedTools": list(skill.allowed_tools or []), "version": skill.version or 1,
        "enabled": bool(skill.enabled), "builtin": bool(skill.builtin),
        "shared": bool(skill.builtin),
        "ownerId": skill.owner_id, "editable": editable,
        "createTime": _dt_text(skill.create_time), "updateTime": _dt_text(skill.update_time),
    }
    payload.update(ai_octop_catalog.skill_metadata(skill.code))
    return payload


def _validate_allowed_tools(db: Session, user: User, raw: Any) -> List[str]:
    names = _str_list(raw, "allowedTools")
    available = set(ai_agent.agent_tool_names(db, user))
    invalid = [n for n in names if n not in ai_tools.TOOL_MAP or n not in available]
    if invalid:
        raise ValueError("包含不存在或当前不可用的工具：" + "、".join(invalid))
    return names


@router.get("/agent/tools")
def list_agent_tools(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    names = ai_agent.agent_tool_names(db, current_user)
    items = []
    for name in names:
        tool = ai_tools.TOOL_MAP.get(name)
        if not tool:
            continue
        items.append({
            "name": name, "title": tool.get("title") or name,
            "description": tool.get("desc") or "",
            "write": name in ai_tools.WRITE_TOOL_NAMES,
            "requiresSuperuser": name in _HOST_TOOLS,
        })
    return success_response(data=items)


@router.get("/skills")
def list_skills(
    includeDisabled: int = Query(0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    ensure_builtins(db)
    admin = _is_admin(current_user, db)
    query = db.query(AiSkill)
    if not admin:
        query = query.filter(or_(AiSkill.builtin.is_(True), AiSkill.owner_id == current_user.id))
    if not includeDisabled:
        query = query.filter(AiSkill.enabled.is_(True))
    skills = query.order_by(AiSkill.id).all()
    items = [_skill_dict(s, current_user, db) for s in skills]
    return success_response(data={"items": items, "total": len(items)})


@router.post("/skills")
@_value_error_guard
def create_skill(
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    payload = payload or {}
    title = _required_text(payload, "title", "技能名称", 200)
    instructions = _required_text(payload, "instructions", "指令", 20000)
    description = _optional_text(payload, "description", "描述", 2000)
    allowed = _validate_allowed_tools(db, current_user, payload.get("allowedTools"))
    code = payload.get("code")
    if code is not None and not isinstance(code, str):
        return fail_response(message="code 必须为字符串", code=4000)
    code = (code or "").strip() or ("skill_" + __import__("uuid").uuid4().hex[:12])
    if len(code) > 80:
        return fail_response(message="code 不能超过 80 个字符", code=4000)
    if code in {item["code"] for item in BUILTIN_SKILLS}:
        return fail_response(message="该 code 是内置技能保留值，不能新建", code=4003)
    if db.query(AiSkill).filter(AiSkill.code == code).first():
        return fail_response(message="技能 code 已存在", code=4000)
    admin = _is_admin(current_user, db)
    shared = _flag(payload.get("shared"), False) and admin
    skill = AiSkill(
        code=code, title=title, description=description, instructions=instructions,
        allowed_tools=allowed, version=1, enabled=_flag(payload.get("enabled"), True),
        builtin=shared, owner_id=None if shared else current_user.id,
    )
    db.add(skill)
    try:
        db.flush()
        db.add(AiSkillVersion(
            skill_id=skill.id, version=1, title=title, description=description,
            instructions=instructions, allowed_tools=list(allowed), created_by=current_user.id,
        ))
        db.commit()
    except IntegrityError:
        db.rollback()
        return fail_response(message="技能 code 已存在", code=4000)
    db.refresh(skill)
    _notify_octop_sync()
    return success_response(data=_skill_dict(skill, current_user, db), message="创建成功")


@router.put("/skills/{skill_id}")
@_value_error_guard
def update_skill(
    skill_id: int,
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    skill = db.get(AiSkill, skill_id)
    if skill is None:
        return fail_response(message="技能不存在", code=4004)
    admin = _is_admin(current_user, db)
    if not admin and (skill.builtin or skill.owner_id != current_user.id):
        return fail_response(message="无权修改该技能", code=4003)
    payload = payload or {}
    if "title" in payload:
        skill.title = _required_text(payload, "title", "技能名称", 200)
    if "description" in payload:
        skill.description = _optional_text(payload, "description", "描述", 2000)
    if "instructions" in payload:
        skill.instructions = _required_text(payload, "instructions", "指令", 20000)
    if "allowedTools" in payload:
        skill.allowed_tools = _validate_allowed_tools(db, current_user, payload.get("allowedTools"))
    if "enabled" in payload:
        requested_enabled = _flag(payload.get("enabled"), bool(skill.enabled))
        if requested_enabled:
            from app.services.ai_octop_catalog import skill_metadata

            if skill_metadata(skill.code or "").get("adapter") == "unavailable":
                return fail_response(message="该技能依赖尚未接入的外部运行时，当前不可启用", code=4000)
        skill.enabled = requested_enabled
    if "shared" in payload and admin:
        shared = _flag(payload.get("shared"), bool(skill.builtin))
        # 仅真正切换共享状态时迁移归属；管理员编辑他人私有技能时不得顺手改 owner。
        if shared != bool(skill.builtin):
            skill.builtin = shared
            skill.owner_id = None if shared else current_user.id
    skill.version = int(skill.version or 1) + 1
    skill.update_time = datetime.now()
    db.add(AiSkillVersion(
        skill_id=skill.id, version=skill.version, title=skill.title,
        description=skill.description or "", instructions=skill.instructions or "",
        allowed_tools=list(skill.allowed_tools or []), created_by=current_user.id,
    ))
    db.commit()
    db.refresh(skill)
    _notify_octop_sync()
    return success_response(data=_skill_dict(skill, current_user, db), message="保存成功")


@router.delete("/skills/{skill_id}")
def delete_skill(
    skill_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    skill = db.get(AiSkill, skill_id)
    if skill is None:
        return fail_response(message="技能不存在", code=4004)
    if skill.builtin:
        return fail_response(message="内置技能不可删除", code=4000)
    if not _is_admin(current_user, db) and skill.owner_id != current_user.id:
        return fail_response(message="无权删除该技能", code=4003)
    ai_skill_bindings.cleanup_skill_dependencies(db, skill.id, current_user.id)
    db.query(AiSkillVersion).filter(AiSkillVersion.skill_id == skill.id).delete(synchronize_session=False)
    db.delete(skill)
    db.commit()
    _notify_octop_sync()
    return success_response(data={"id": skill_id}, message="已删除")


@router.get("/skills/{skill_id}/versions")
def list_skill_versions(
    skill_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    skill = db.get(AiSkill, skill_id)
    if skill is None or not _skill_visible(current_user, db, skill):
        return fail_response(message="技能不存在", code=4004)
    rows = (
        db.query(AiSkillVersion).filter(AiSkillVersion.skill_id == skill.id)
        .order_by(AiSkillVersion.version.desc(), AiSkillVersion.id.desc()).all()
    )
    items = [{
        "id": v.id, "skillId": v.skill_id, "version": v.version, "title": v.title,
        "description": v.description or "", "instructions": v.instructions or "",
        "allowedTools": list(v.allowed_tools or []), "createdBy": v.created_by,
        "createTime": _dt_text(v.create_time),
    } for v in rows]
    return success_response(data={"items": items, "total": len(items)})


# ---------------------------------------------------------------------------
# 技能包（有序成员，全局配置；只有管理员可改）
# ---------------------------------------------------------------------------


@router.get("/skill-packages", summary="技能包列表（含顺序成员和合并工具）")
def list_skill_packages(
    includeDisabled: int = Query(0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    include_disabled = bool(includeDisabled) and _is_admin(current_user, db)
    items = ai_skill_bindings.list_packages(db, current_user, include_disabled=include_disabled)
    return success_response(data={"items": items, "total": len(items)})


@router.post("/skill-packages", summary="新建技能包")
@_value_error_guard
def create_skill_package(
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    if not _is_admin(current_user, db):
        return fail_response(message="仅管理员可以管理技能包", code=4003)
    payload = payload or {}
    name = _required_text(payload, "name", "技能包名称", 200)
    description = _optional_text(payload, "description", "描述", 2000)
    code = payload.get("code")
    if code is not None and not isinstance(code, str):
        return fail_response(message="code 必须为字符串", code=4000)
    code = (code or "").strip() or ("pkg_" + __import__("uuid").uuid4().hex[:12])
    if len(code) > 80:
        return fail_response(message="code 不能超过 80 个字符", code=4000)
    skill_ids = payload.get("skillIds") or []
    package = ai_skill_bindings.create_package(
        db, code=code, name=name, description=description,
        enabled=_flag(payload.get("enabled"), True), skill_ids=skill_ids,
        actor=current_user,
    )
    _notify_octop_sync()
    return success_response(
        data=ai_skill_bindings.package_public(db, package, current_user), message="创建成功"
    )


@router.put("/skill-packages/{package_id}", summary="修改技能包或成员顺序")
@_value_error_guard
def update_skill_package(
    package_id: int,
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    if not _is_admin(current_user, db):
        return fail_response(message="仅管理员可以管理技能包", code=4003)
    package = db.get(AiSkillPackage, package_id)
    if package is None:
        return fail_response(message="技能包不存在", code=4004)
    payload = payload or {}
    fields: Dict[str, Any] = {}
    if "name" in payload:
        fields["name"] = _required_text(payload, "name", "技能包名称", 200)
    if "description" in payload:
        fields["description"] = _optional_text(payload, "description", "描述", 2000)
    if "enabled" in payload:
        fields["enabled"] = _flag(payload.get("enabled"), bool(package.enabled))
    skill_ids = payload.get("skillIds") if "skillIds" in payload else None
    package = ai_skill_bindings.update_package(
        db, package, fields=fields, skill_ids=skill_ids, actor_id=current_user.id
    )
    _notify_octop_sync()
    return success_response(
        data=ai_skill_bindings.package_public(db, package, current_user), message="保存成功"
    )


@router.delete("/skill-packages/{package_id}", summary="删除技能包并清理专家绑定")
def delete_skill_package(
    package_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    if not _is_admin(current_user, db):
        return fail_response(message="仅管理员可以管理技能包", code=4003)
    package = db.get(AiSkillPackage, package_id)
    if package is None:
        return fail_response(message="技能包不存在", code=4004)
    ai_skill_bindings.delete_package(db, package, current_user.id)
    _notify_octop_sync()
    return success_response(data={"id": package_id}, message="已删除")


# ---------------------------------------------------------------------------
# 知识库
# ---------------------------------------------------------------------------

def _knowledge_dict(doc: AiKnowledgeDoc, include_content: bool = False) -> Dict[str, Any]:
    content = doc.content or ""
    item = {
        "id": doc.id, "title": doc.title, "source": doc.source or "",
        "tags": list(doc.tags or []), "visibility": doc.visibility,
        "roleId": doc.role_id, "ownerId": doc.owner_id, "enabled": bool(doc.enabled),
        "contentLength": len(content), "preview": content[:300],
        "createTime": _dt_text(doc.create_time), "updateTime": _dt_text(doc.update_time),
    }
    if include_content:
        item["content"] = content
    return item


def _knowledge_visible(db: Session, user: User, doc: AiKnowledgeDoc) -> bool:
    if _is_admin(user, db):
        return True
    if doc.visibility == "team":
        return True
    if doc.visibility == "private":
        return doc.owner_id == user.id
    if doc.visibility == "role":
        return doc.role_id is not None and user.role_id is not None and doc.role_id == user.role_id
    return False


@router.get("/knowledge")
def list_knowledge(
    q: str = Query(""), limit: int = Query(30), offset: int = Query(0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    if limit < 1 or limit > 100 or offset < 0:
        return fail_response(message="分页参数超出范围", code=4000)
    query = db.query(AiKnowledgeDoc)
    cond = ai_tools.knowledge_visibility_condition(current_user, db)
    if cond is not None:
        query = query.filter(cond)
    q = (q or "").strip()
    if q:
        pattern = "%" + q + "%"
        # tags is JSONB on PostgreSQL; ILIKE must run on its text form, not on JSONB itself.
        query = query.filter(or_(AiKnowledgeDoc.title.ilike(pattern), AiKnowledgeDoc.content.ilike(pattern), cast(AiKnowledgeDoc.tags, Text).ilike(pattern)))
    total = query.count()
    rows = query.order_by(AiKnowledgeDoc.id.desc()).offset(offset).limit(limit).all()
    return success_response(data={"items": [_knowledge_dict(d) for d in rows], "total": total})


@router.post("/knowledge")
@_value_error_guard
def create_knowledge(
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    payload = payload or {}
    title = _required_text(payload, "title", "标题", 200)
    content = payload.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("知识内容不能为空")
    source = _optional_text(payload, "source", "来源", 255)
    tags = _str_list(payload.get("tags"), "tags")
    visibility = str(payload.get("visibility") or "private").strip()
    if visibility not in ("private", "team", "role"):
        raise ValueError("visibility 只能为 private、team 或 role")
    admin = _is_admin(current_user, db)
    role_id = None
    if visibility == "role":
        role_id = _int_opt(payload.get("roleId"), "roleId")
        if role_id is None:
            if not admin and current_user.role_id is not None:
                role_id = current_user.role_id
            else:
                raise ValueError("role 可见性必须指定 roleId")
        if not admin and role_id != current_user.role_id:
            raise ValueError("只能将文档分享给本人所属角色")
    doc = AiKnowledgeDoc(
        title=title, content=content, source=source, tags=tags, visibility=visibility,
        owner_id=current_user.id, role_id=role_id, enabled=_flag(payload.get("enabled"), True),
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return success_response(data=_knowledge_dict(doc, include_content=True), message="创建成功")


@router.get("/knowledge/{doc_id}")
def get_knowledge(
    doc_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    doc = db.get(AiKnowledgeDoc, doc_id)
    if doc is None or not _knowledge_visible(db, current_user, doc):
        return fail_response(message="知识文档不存在", code=4004)
    return success_response(data=_knowledge_dict(doc, include_content=True))


@router.put("/knowledge/{doc_id}")
@_value_error_guard
def update_knowledge(
    doc_id: int,
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    doc = db.get(AiKnowledgeDoc, doc_id)
    if doc is None or not _knowledge_visible(db, current_user, doc):
        return fail_response(message="知识文档不存在", code=4004)
    admin = _is_admin(current_user, db)
    if not admin and doc.owner_id != current_user.id:
        return fail_response(message="无权修改该文档", code=4003)
    payload = payload or {}
    if "title" in payload:
        doc.title = _required_text(payload, "title", "标题", 200)
    if "content" in payload:
        content = payload.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("知识内容不能为空")
        doc.content = content
    if "source" in payload:
        doc.source = _optional_text(payload, "source", "来源", 255)
    if "tags" in payload:
        doc.tags = _str_list(payload.get("tags"), "tags")
    if "enabled" in payload:
        doc.enabled = _flag(payload.get("enabled"), bool(doc.enabled))
    visibility = str(payload.get("visibility", doc.visibility) or doc.visibility).strip()
    if visibility not in ("private", "team", "role"):
        raise ValueError("visibility 只能为 private、team 或 role")
    if visibility == "role":
        if "roleId" in payload:
            role_id = _int_opt(payload.get("roleId"), "roleId")
        else:
            role_id = doc.role_id if doc.visibility == "role" else None
        if role_id is None:
            if not admin and current_user.role_id is not None:
                role_id = current_user.role_id
            else:
                raise ValueError("role 可见性必须指定 roleId")
        if not admin and role_id != current_user.role_id:
            raise ValueError("只能将文档分享给本人所属角色")
        doc.role_id = role_id
    else:
        doc.role_id = None
    doc.visibility = visibility
    doc.update_time = datetime.now()
    db.commit()
    db.refresh(doc)
    return success_response(data=_knowledge_dict(doc, include_content=True), message="保存成功")


@router.delete("/knowledge/{doc_id}")
def delete_knowledge(
    doc_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    doc = db.get(AiKnowledgeDoc, doc_id)
    if doc is None or not _knowledge_visible(db, current_user, doc):
        return fail_response(message="知识文档不存在", code=4004)
    if not _is_admin(current_user, db) and doc.owner_id != current_user.id:
        return fail_response(message="无权删除该文档", code=4003)
    from app.models.ai_knowledge import AiKnowledgeChunk, AiKnowledgeRetrievalLog, AiKnowledgeSource
    db.query(AiKnowledgeChunk).filter(AiKnowledgeChunk.doc_id == doc_id).delete(synchronize_session=False)
    db.query(AiKnowledgeSource).filter(AiKnowledgeSource.doc_id == doc_id).delete(synchronize_session=False)
    db.query(AiKnowledgeRetrievalLog).filter(AiKnowledgeRetrievalLog.doc_id == doc_id).delete(synchronize_session=False)
    db.delete(doc)
    db.commit()
    return success_response(data={"id": doc_id}, message="已删除")


# ---------------------------------------------------------------------------
# 运行记录
# ---------------------------------------------------------------------------

def _run_io(db: Session, run: AiRun) -> tuple:
    """返回该 run 的用户输入与最终答复文本（只读，不泄漏系统提示）。"""
    answer = ""
    assistant_msg = db.get(AiMessage, run.assistant_message_id) if run.assistant_message_id else None
    if assistant_msg is not None:
        answer = assistant_msg.content or ""
    q = db.query(AiMessage).filter(AiMessage.conversation_id == run.conversation_id)
    if assistant_msg is not None:
        q = q.filter(AiMessage.id < assistant_msg.id)
    q = q.filter(AiMessage.role == "user")
    if assistant_msg is not None and assistant_msg.create_time is not None:
        q = q.filter(AiMessage.create_time <= assistant_msg.create_time)
    last_user = q.order_by(AiMessage.id.desc()).first()
    return (last_user.content if last_user and last_user.content else "", answer)


def _run_secrets(db: Session) -> List[str]:
    """运行记录的输入、输出与错误都不能回显上游凭据。"""
    rows = db.query(AiProvider.api_key).filter(AiProvider.api_key.isnot(None)).all()
    return [str(k) for (k,) in rows if k]


def _redact_value(value: Any, secrets: List[str]) -> Any:
    if isinstance(value, str):
        return ai_agent.hide_secrets(value, secrets)
    if isinstance(value, dict):
        return {k: _redact_value(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(v, secrets) for v in value]
    return value


def _run_list_dict(db: Session, run: AiRun, conv: Optional[AiConversation],
                   secrets: Optional[List[str]] = None) -> Dict[str, Any]:
    if secrets is None:
        secrets = _run_secrets(db)
    steps = db.query(AiRunStep).filter(AiRunStep.run_id == run.id).order_by(AiRunStep.id).all()
    tool_names: List[str] = []
    for st in steps:
        if st.name and st.name not in tool_names:
            tool_names.append(st.name)
    input_text, answer = _run_io(db, run)
    latency = None
    if run.create_time is not None and run.finish_time is not None:
        latency = max(0, int((run.finish_time - run.create_time).total_seconds() * 1000))
    return {
        "id": run.id, "conversationId": run.conversation_id,
        "conversationTitle": ai_agent.hide_secrets(conv.title if conv else "", secrets),
        "status": run.status, "mode": run.mode, "model": run.model,
        "engine": run.engine or "legacy", "engineVersion": run.engine_version,
        "traceId": run.trace_id,
        "createTime": _dt_text(run.create_time), "finishTime": _dt_text(run.finish_time),
        "error": ai_agent.hide_secrets(run.error or "", secrets), "latencyMs": latency,
        "stepCount": len(steps), "toolNames": tool_names,
        "inputPreview": _clip(ai_agent.hide_secrets(input_text, secrets), 200),
        "assistantPreview": _clip(ai_agent.hide_secrets(answer, secrets), 200),
    }


@router.get("/runs")
def list_runs(
    status: str = Query(""), model: str = Query(""), q: str = Query(""),
    dateFrom: str = Query(""), dateTo: str = Query(""),
    limit: int = Query(30), offset: int = Query(0), scope: str = Query(""),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    admin = _is_admin(current_user, db)
    if limit < 1 or limit > 100 or offset < 0:
        return fail_response(message="分页参数超出范围", code=4000)
    query = db.query(AiRun, AiConversation).join(AiConversation, AiRun.conversation_id == AiConversation.id)
    if not (admin and scope == "all"):
        query = query.filter(AiConversation.user_id == current_user.id)
    if status:
        if status not in _RUN_STATUSES:
            return fail_response(message="status 不合法", code=4000)
        query = query.filter(AiRun.status == status)
    if model:
        query = query.filter(AiRun.model == model)
    if dateFrom:
        try:
            start = datetime.strptime(dateFrom, "%Y-%m-%d")
        except ValueError:
            return fail_response(message="dateFrom 格式应为 YYYY-MM-DD", code=4000)
        query = query.filter(AiRun.create_time >= start)
    if dateTo:
        try:
            end = datetime.strptime(dateTo, "%Y-%m-%d")
        except ValueError:
            return fail_response(message="dateTo 格式应为 YYYY-MM-DD", code=4000)
        query = query.filter(AiRun.create_time < end + timedelta(days=1))
    keyword = (q or "").strip()
    if keyword:
        pattern = "%" + keyword + "%"
        step_exists = (
            db.query(AiRunStep.id)
            .filter(AiRunStep.run_id == AiRun.id,
                    or_(AiRunStep.name.ilike(pattern), AiRunStep.title.ilike(pattern)))
            .exists()
        )
        query = query.filter(or_(
            AiConversation.title.ilike(pattern), AiRun.error.ilike(pattern), step_exists,
        ))
    total = query.count()
    rows = query.order_by(AiRun.id.desc()).offset(offset).limit(limit).all()
    secrets = _run_secrets(db)
    items = [_run_list_dict(db, run, conv, secrets) for run, conv in rows]
    return success_response(data={"items": items, "total": total})


@router.get("/runs/{run_id}")
def get_run_detail(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    run = db.get(AiRun, run_id)
    if run is None:
        return fail_response(message="运行记录不存在", code=4004)
    conv = db.get(AiConversation, run.conversation_id) if run.conversation_id else None
    if not _is_admin(current_user, db) and (conv is None or conv.user_id != current_user.id):
        return fail_response(message="运行记录不存在", code=4004)
    secrets = _run_secrets(db)
    base = _run_list_dict(db, run, conv, secrets)
    steps = db.query(AiRunStep).filter(AiRunStep.run_id == run.id).order_by(AiRunStep.id).all()
    input_text, answer = _run_io(db, run)
    base["steps"] = [{
        "id": st.id, "name": st.name, "title": st.title,
        "args": _redact_value(st.args if st.args is not None else {}, secrets),
        "result": _redact_value(st.result, secrets), "ok": bool(st.ok),
        "error": ai_agent.hide_secrets(st.error or "", secrets),
        "durationMs": st.duration_ms,
        "citations": ai_agent.extract_citations(st.result),
    } for st in steps]
    base["input"] = ai_agent.hide_secrets(input_text, secrets)
    base["answer"] = ai_agent.hide_secrets(answer, secrets)
    ctx = db.query(AiRunContext).filter(AiRunContext.run_id == run.id).first()
    from app.services import ai_experts
    from app.models.ai import AiRunSkillManifest
    manifest = db.query(AiRunSkillManifest).filter(AiRunSkillManifest.run_id == run.id).first()
    base["context"] = ai_experts.run_context_dict(ctx, manifest) if ctx is not None else None
    # R5: expose the same persisted S0–S6 workflow trace as the report task detail,
    # so /ai/runs/{id} is not empty while the report task has full stages (and vice versa).
    from app.services import ai_report_workflow as _report_workflow
    wf = _report_workflow.workflow_public_by_run(db, run.id)
    base["workflow"] = wf
    base["workflowStages"] = wf.get("stages") if wf else []
    if wf:
        request_snapshot = _report_workflow.request_snapshot_for_workflow(wf)
        base["requestSnapshot"] = request_snapshot
        # Compare the stored conversation user message with the frozen request snapshot.
        # This is an explicit server-side consistency check, not a second source of truth.
        matched = False
        user_message_id = None
        if run.assistant_message_id:
            assistant_message = db.get(AiMessage, run.assistant_message_id)
            if assistant_message is not None:
                user_message = (
                    db.query(AiMessage)
                    .filter(
                        AiMessage.conversation_id == assistant_message.conversation_id,
                        AiMessage.role == "user",
                        AiMessage.id < assistant_message.id,
                    )
                    .order_by(AiMessage.id.desc())
                    .first()
                )
                if user_message is not None:
                    user_message_id = user_message.id
                    matched = user_message.content == request_snapshot.get("prompt")
        base["requestSnapshotCheck"] = {
            "userMessageContentMatches": bool(matched),
            "conversationUserMessageId": user_message_id,
            "assistantMessageId": run.assistant_message_id,
            "messagesHash": request_snapshot.get("messagesHash"),
        }
    # R6: one append-only trace shared by the runs UI, the same-detail API and raw debugging.
    from app.services import ai_run_trace as _run_trace
    trace_events = _redact_value(_run_trace.events_for_run(db, run.id), secrets)
    base["trace"] = {
        "events": trace_events,
        "summary": _run_trace.trace_summary(trace_events, run),
        "legacySteps": _run_trace.legacy_step_events_from_steps(db, run.id) if not trace_events else [],
    }
    return success_response(data=base)


@router.get("/runs/{run_id}/trace")
def get_run_trace(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    """Read only the persisted event trace for one run (same owner gate as run detail)."""
    full = get_run_detail(run_id=run_id, db=db, current_user=current_user)
    if not full.get("data"):
        return full
    data = full["data"]
    return success_response(data={
        "runId": data.get("id"),
        "trace": data.get("trace") or {"events": [], "summary": {}, "legacySteps": []},
        "workflowStages": data.get("workflowStages") or [],
        "requestSnapshot": data.get("requestSnapshot"),
        "requestSnapshotCheck": data.get("requestSnapshotCheck"),
    })


# ---------------------------------------------------------------------------
# 评测用例
# ---------------------------------------------------------------------------


def _eval_case_dict(case: AiEvalCase) -> Dict[str, Any]:
    return {
        "id": case.id, "ownerId": case.owner_id, "name": case.name,
        "prompt": case.prompt, "expectedContains": case.expected_contains,
        "requiredTools": list(case.required_tools or []), "model": case.model,
        "skillId": case.skill_id, "enabled": bool(case.enabled),
        "createTime": _dt_text(case.create_time), "updateTime": _dt_text(case.update_time),
    }


def _eval_attempt_dict(a: AiEvalAttempt) -> Dict[str, Any]:
    return {
        "id": a.id, "caseId": a.case_id, "ownerId": a.owner_id, "runId": a.run_id,
        "conversationId": a.conversation_id, "status": a.status,
        "passed": bool(a.passed), "score": a.score, "output": a.output or "",
        "detail": a.detail if a.detail is not None else {}, "latencyMs": a.latency_ms,
        "createTime": _dt_text(a.create_time),
    }


def _validate_required_tools(raw: Any) -> List[str]:
    names = _str_list(raw, "requiredTools")
    invalid = [n for n in names if n not in ai_tools.TOOL_MAP]
    if invalid:
        raise ValueError("requiredTools 包含未知工具：" + "、".join(invalid))
    return names


def _validate_eval_skill(db: Session, user: User, value: Any) -> Optional[int]:
    if value in (None, "", 0, "0"):
        return None
    sid = _int_opt(value, "skillId")
    skill = db.get(AiSkill, sid) if sid is not None else None
    if skill is None or not skill.enabled or not _skill_visible(user, db, skill):
        raise ValueError("技能不存在或不可用")
    return sid


def _get_case(db: Session, user: User, case_id: int) -> Optional[AiEvalCase]:
    case = db.get(AiEvalCase, case_id)
    if case is None:
        return None
    if not _is_admin(user, db) and case.owner_id != user.id:
        return None
    return case


@router.get("/eval/cases")
def list_eval_cases(
    scope: str = Query(""),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    query = db.query(AiEvalCase)
    if not (_is_admin(current_user, db) and scope == "all"):
        query = query.filter(AiEvalCase.owner_id == current_user.id)
    rows = query.order_by(AiEvalCase.id.desc()).all()
    return success_response(data={"items": [_eval_case_dict(c) for c in rows], "total": len(rows)})


@router.post("/eval/cases")
@_value_error_guard
def create_eval_case(
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    payload = payload or {}
    name = _required_text(payload, "name", "用例名称", 200)
    prompt = _required_text(payload, "prompt", "评测提示词", 50000)
    expected = payload.get("expectedContains")
    if expected is not None and not isinstance(expected, str):
        raise ValueError("expectedContains 必须为字符串")
    expected = expected.strip() if isinstance(expected, str) else None
    if expected == "":
        expected = None
    required = _validate_required_tools(payload.get("requiredTools"))
    skill_id = _validate_eval_skill(db, current_user, payload.get("skillId"))
    model = payload.get("model")
    if model is not None and not isinstance(model, str):
        raise ValueError("model 必须为字符串")
    case = AiEvalCase(
        owner_id=current_user.id, name=name, prompt=prompt,
        expected_contains=expected, required_tools=required,
        model=(model or "").strip() or None, skill_id=skill_id,
        enabled=_flag(payload.get("enabled"), True),
    )
    db.add(case)
    db.commit()
    db.refresh(case)
    return success_response(data=_eval_case_dict(case), message="创建成功")


@router.post("/eval/cases/from-run/{run_id}")
@_value_error_guard
def create_eval_case_from_run(
    run_id: int,
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    run = db.get(AiRun, run_id)
    if run is None:
        return fail_response(message="运行记录不存在", code=4004)
    conv = db.get(AiConversation, run.conversation_id) if run.conversation_id else None
    if not _is_admin(current_user, db) and (conv is None or conv.user_id != current_user.id):
        return fail_response(message="运行记录不存在", code=4004)
    payload = payload or {}
    input_text, _answer = _run_io(db, run)
    if not input_text.strip():
        return fail_response(message="该运行没有可用的用户输入", code=4000)
    raw_name = payload.get("name")
    if raw_name is not None and not isinstance(raw_name, str):
        raise ValueError("name 必须为字符串")
    name = (raw_name or "").strip()[:200] or ("评测：" + input_text.strip()[:100])
    expected = payload.get("expectedContains")
    if expected is not None and not isinstance(expected, str):
        raise ValueError("expectedContains 必须为字符串")
    expected = expected.strip() if isinstance(expected, str) else None
    if expected == "":
        expected = None
    required = _validate_required_tools(payload.get("requiredTools"))
    case = AiEvalCase(
        owner_id=current_user.id, name=name, prompt=input_text,
        expected_contains=expected, required_tools=required,
        model=run.model, skill_id=None, enabled=True,
    )
    db.add(case)
    db.commit()
    db.refresh(case)
    return success_response(data=_eval_case_dict(case), message="已从运行创建评测用例")


@router.post("/eval/cases/{case_id}/run")
@_value_error_guard
async def run_eval_case(
    case_id: int,
    payload: Optional[Dict[str, Any]] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    case = _get_case(db, current_user, case_id)
    if case is None:
        return fail_response(message="评测用例不存在", code=4004)
    body = payload if isinstance(payload, dict) else ({} if payload is None else payload)
    if not isinstance(body, dict):
        return fail_response(message="请求体格式错误", code=4000)
    case_name = case.name
    prompt = case.prompt
    expected = case.expected_contains or ""
    required = list(case.required_tools or [])
    case_skill_id = case.skill_id
    case_model = case.model

    started = time.time()
    run_id: Optional[int] = None
    conv_id: Optional[int] = None
    actual_tools: List[str] = []
    output_parts: List[str] = []
    run_status = "error"
    error_text = ""
    final_output = ""
    provider = None
    try:
        cfg = ai_api._get_config(db)
        pid = _int_opt(body.get("providerId"), "providerId")
        provider = ai_api._pick_provider(db, pid)
        if provider is None:
            raise ValueError("还没有配置可用的服务商，请先到 AI 管理添加")
        model = str(body.get("model") or case_model or provider.model or cfg.model or "").strip()
        if not model:
            raise ValueError("未配置模型，无法运行评测")

        allowed = [n for n in ai_agent.agent_tool_names(db, current_user)
                   if n not in ai_tools.WRITE_TOOL_NAMES]
        extra_instructions = None
        skill_meta = None
        if case_skill_id:
            skill = db.get(AiSkill, case_skill_id)
            if skill is None or not skill.enabled or not _skill_visible(current_user, db, skill):
                raise ValueError("评测用例关联的技能不存在或不可用")
            allowed = [n for n in allowed if n in set(skill.allowed_tools or [])]
            extra_instructions = skill.instructions
            skill_meta = {"id": skill.id, "title": skill.title, "code": skill.code, "version": skill.version}

        conv = AiConversation(
            user_id=current_user.id, title=("[评测] " + case_name)[:200],
            provider_id=provider.id, model=model, message_count=0,
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)
        conv_id = conv.id

        messages: List[Dict[str, str]] = []
        if cfg.system_prompt:
            messages.append({"role": "system", "content": cfg.system_prompt})
        messages.append({"role": "user", "content": prompt})
        messages = ai_agent.append_agent_system_prompt(messages)
        payload_obj = ai_api._build_payload(cfg, provider, messages, None, True)
        payload_obj["model"] = model
        provider_snapshot = ai_agent.snapshot_provider(provider)

        async for event in ai_runtime.agent_runner_for(provider_snapshot)(
            user_id=current_user.id, conversation_id=conv_id,
            provider=provider_snapshot, model=model, messages=messages,
            params=ai_api._chat_params(payload_obj), user_content=prompt,
            provider_id=provider.id, provider_name=provider.name, started=time.time(),
            extra_instructions=extra_instructions, allowed_tool_names=allowed,
            skill_meta=skill_meta,
        ):
            etype = event.get("type")
            if etype == "run_start":
                run_id = event.get("runId")
            elif etype == "tool_start":
                name = event.get("name")
                if name and name not in actual_tools:
                    actual_tools.append(name)
            elif etype == "delta":
                output_parts.append(event.get("delta") or "")
            elif etype == "error":
                error_text = event.get("error") or "评测运行失败"
            elif etype == "done":
                pass

        if run_id:
            state = _read_run_outcome(run_id)
            if state is not None:
                run_status = state["status"]
                final_output = state["answer"]
                error_text = error_text or state["error"] or ""
        if not final_output:
            final_output = "".join(output_parts).strip()
    except Exception as exc:  # noqa: BLE001
        try:
            db.rollback()
        except Exception:
            pass
        api_key = getattr(provider, "api_key", "") if provider is not None else ""
        error_text = "评测运行失败：" + ai_agent.safe_exception_text(exc, [api_key or ""])
        run_status = "error"
        final_output = "".join(output_parts).strip()

    if run_status != "success":
        passed = False
        score = 0.0
        missing = [n for n in required if n not in actual_tools]
        expected_matched = (not expected) or (expected in final_output)
        reason = "运行失败：" + (error_text or run_status)
        attempt_status = "error"
    else:
        missing = [n for n in required if n not in actual_tools]
        expected_matched = (not expected) or (expected in final_output)
        passed = not missing and expected_matched
        score = 1.0 if passed else 0.0
        if passed:
            reason = "通过"
        elif missing:
            reason = "未调用必需工具：" + "、".join(missing)
        else:
            reason = "输出未包含预期内容"
        attempt_status = "success"

    detail = {
        "reason": reason, "missingTools": missing, "actualTools": actual_tools,
        "expectedContains": expected, "expectedMatched": expected_matched,
        "status": run_status,
    }
    latency_ms = int((time.time() - started) * 1000)
    attempt = AiEvalAttempt(
        case_id=case_id, owner_id=current_user.id, run_id=run_id,
        conversation_id=conv_id, status=attempt_status, passed=passed,
        score=score, output=(final_output or "")[:20000], detail=detail,
        latency_ms=latency_ms, create_time=datetime.now(),
    )
    attempt_db = SessionLocal()
    try:
        attempt_db.add(attempt)
        attempt_db.commit()
        attempt_db.refresh(attempt)
        data = _eval_attempt_dict(attempt)
    finally:
        attempt_db.close()
    return success_response(data=data)


@router.put("/eval/cases/{case_id}")
@_value_error_guard
def update_eval_case(
    case_id: int,
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    case = _get_case(db, current_user, case_id)
    if case is None:
        return fail_response(message="评测用例不存在", code=4004)
    payload = payload or {}
    if "name" in payload:
        case.name = _required_text(payload, "name", "用例名称", 200)
    if "prompt" in payload:
        case.prompt = _required_text(payload, "prompt", "评测提示词", 50000)
    if "expectedContains" in payload:
        expected = payload.get("expectedContains")
        if expected is not None and not isinstance(expected, str):
            raise ValueError("expectedContains 必须为字符串")
        case.expected_contains = (expected or "").strip() or None
    if "requiredTools" in payload:
        case.required_tools = _validate_required_tools(payload.get("requiredTools"))
    if "skillId" in payload:
        case.skill_id = _validate_eval_skill(db, current_user, payload.get("skillId"))
    if "model" in payload:
        model = payload.get("model")
        if model is not None and not isinstance(model, str):
            raise ValueError("model 必须为字符串")
        case.model = (model or "").strip() or None
    if "enabled" in payload:
        case.enabled = _flag(payload.get("enabled"), bool(case.enabled))
    case.update_time = datetime.now()
    db.commit()
    db.refresh(case)
    return success_response(data=_eval_case_dict(case), message="保存成功")


@router.delete("/eval/cases/{case_id}")
def delete_eval_case(
    case_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    case = _get_case(db, current_user, case_id)
    if case is None:
        return fail_response(message="评测用例不存在", code=4004)
    db.query(AiEvalAttempt).filter(AiEvalAttempt.case_id == case.id).delete(synchronize_session=False)
    db.delete(case)
    db.commit()
    return success_response(data={"id": case_id}, message="已删除")


@router.get("/eval/cases/{case_id}/attempts")
def list_eval_attempts(
    case_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    case = _get_case(db, current_user, case_id)
    if case is None:
        return fail_response(message="评测用例不存在", code=4004)
    rows = (db.query(AiEvalAttempt).filter(AiEvalAttempt.case_id == case.id)
            .order_by(AiEvalAttempt.id.desc()).all())
    return success_response(data={"items": [_eval_attempt_dict(a) for a in rows], "total": len(rows)})


# ---------------------------------------------------------------------------
# 团队
# ---------------------------------------------------------------------------
import asyncio


def _team_visible(user: User, db: Session, team: AiTeam) -> bool:
    return _is_admin(user, db) or bool(team.builtin) or team.owner_id == user.id


def _team_dict(team: AiTeam, user: User, db: Session) -> Dict[str, Any]:
    admin = _is_admin(user, db)
    editable = admin or (team.owner_id == user.id and not bool(team.builtin))
    members = []
    for m in (team.members or []):
        if not isinstance(m, dict):
            continue
        members.append({
            "name": m.get("name") or "",
            "role": m.get("role") or "",
            "instructions": m.get("instructions") or "",
            "allowedTools": list(m.get("allowedTools") or m.get("allowed_tools") or []),
        })
    return {
        "id": team.id, "name": team.name, "description": team.description or "",
        "instructions": team.instructions or "", "members": members,
        "builtin": bool(team.builtin), "enabled": bool(team.enabled),
        "ownerId": team.owner_id, "editable": editable,
        "createTime": _dt_text(team.create_time), "updateTime": _dt_text(team.update_time),
    }


def _validate_team_tools(db: Session, user: User, nearby: Any) -> List[str]:
    names = _str_list(nearby, "allowedTools")
    available = set(ai_agent.agent_tool_names(db, user))
    invalid = []
    for n in names:
        if n in ai_tools.WRITE_TOOL_NAMES or n not in ai_tools.TOOL_MAP or n not in available:
            invalid.append(n)
    if invalid:
        raise ValueError("成员 allowedTools 包含写工具或当前不可用的工具：" + "、".join(invalid))
    return names


def _normalize_team_members(db: Session, user: User, raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list) or len(raw) < 1 or len(raw) > 4:
        raise ValueError("团队成员必须为 1–4 人")
    out: List[Dict[str, Any]] = []
    for idx, member in enumerate(raw):
        if not isinstance(member, dict):
            raise ValueError("团队成员格式错误")
        name = member.get("name")
        role = member.get("role")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("第 %d 位成员缺少 name" % (idx + 1))
        if not isinstance(role, str) or not role.strip():
            raise ValueError("第 %d 位成员缺少 role" % (idx + 1))
        name = name.strip()
        role = role.strip()
        if len(name) > 100 or len(role) > 100:
            raise ValueError("成员 name / role 不能超过 100 个字符")
        instructions = member.get("instructions") or ""
        if not isinstance(instructions, str):
            raise ValueError("成员 instructions 必须为字符串")
        if len(instructions) > 4000:
            raise ValueError("成员 instructions 不能超过 4000 个字符")
        allowed = _validate_team_tools(
            db, user, member.get("allowedTools", member.get("allowed_tools")) or []
        )
        out.append({
            "name": name, "role": role, "instructions": instructions,
            "allowedTools": allowed,
        })
    return out


@router.get("/teams")
def list_teams(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    ensure_builtins(db)
    query = db.query(AiTeam)
    if not _is_admin(current_user, db):
        query = query.filter(or_(AiTeam.builtin.is_(True), AiTeam.owner_id == current_user.id))
    rows = query.order_by(AiTeam.id).all()
    return success_response(data={
        "items": [_team_dict(t, current_user, db) for t in rows], "total": len(rows),
    })


@router.post("/teams")
@_value_error_guard
def create_team(
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    payload = payload or {}
    name = _required_text(payload, "name", "团队名称", 200)
    description = _optional_text(payload, "description", "团队描述", 2000)
    instructions = _optional_text(payload, "instructions", "团队指令", 4000)
    members = _normalize_team_members(db, current_user, payload.get("members"))
    team = AiTeam(
        name=name, description=description, instructions=instructions, members=members,
        builtin=False, enabled=_flag(payload.get("enabled"), True), owner_id=current_user.id,
    )
    db.add(team)
    db.commit()
    db.refresh(team)
    return success_response(data=_team_dict(team, current_user, db), message="创建成功")


@router.put("/teams/{team_id}")
@_value_error_guard
def update_team(
    team_id: int,
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    team = db.get(AiTeam, team_id)
    if team is None:
        return fail_response(message="团队不存在", code=4004)
    if not _is_admin(current_user, db) and (team.builtin or team.owner_id != current_user.id):
        return fail_response(message="无权修改该团队", code=4003)
    payload = payload or {}
    if "name" in payload:
        team.name = _required_text(payload, "name", "团队名称", 200)
    if "description" in payload:
        team.description = _optional_text(payload, "description", "团队描述", 2000)
    if "instructions" in payload:
        team.instructions = _optional_text(payload, "instructions", "团队指令", 4000)
    if "members" in payload:
        team.members = _normalize_team_members(db, current_user, payload.get("members"))
    if "enabled" in payload:
        team.enabled = _flag(payload.get("enabled"), bool(team.enabled))
    team.update_time = datetime.now()
    db.commit()
    db.refresh(team)
    return success_response(data=_team_dict(team, current_user, db), message="保存成功")


@router.delete("/teams/{team_id}")
def delete_team(
    team_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    team = db.get(AiTeam, team_id)
    if team is None:
        return fail_response(message="团队不存在", code=4004)
    if team.builtin:
        return fail_response(message="内置团队不可删除", code=4000)
    if not _is_admin(current_user, db) and team.owner_id != current_user.id:
        return fail_response(message="无权删除该团队", code=4003)
    db.delete(team)
    db.commit()
    return success_response(data={"id": team_id}, message="已删除")


def _read_run_outcome(run_id: Optional[int]) -> Optional[Dict[str, Any]]:
    """读取 run 最终状态与 assistant 内容（独立连接，避免流式请求缓存）。"""
    if not run_id:
        return None
    read_db = SessionLocal()
    try:
        run = read_db.get(AiRun, run_id)
        if run is None:
            return None
        answer = ""
        if run.assistant_message_id:
            msg = read_db.get(AiMessage, run.assistant_message_id)
            if msg is not None:
                answer = msg.content or ""
        return {"status": run.status, "answer": answer, "error": run.error or ""}
    finally:
        read_db.close()


def _merge_usage(total: Dict[str, Any], usage: Any) -> None:
    if not isinstance(usage, dict):
        return
    for k, v in usage.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            total[k] = total.get(k, 0) + v


@router.post("/teams/{team_id}/run")
@_value_error_guard
async def run_team(
    team_id: int,
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    team = db.get(AiTeam, team_id)
    if team is None or not _team_visible(current_user, db, team):
        return fail_response(message="团队不存在", code=4004)
    if not team.enabled:
        return fail_response(message="团队已停用", code=4004)
    payload = payload or {}
    content = str(payload.get("content") or "").strip()
    if not content:
        return fail_response(message="对话内容不能为空", code=4000)
    cfg = ai_api._get_config(db)
    provider = ai_api._pick_provider(db, _int_opt(payload.get("providerId"), "providerId"))
    if provider is None:
        return fail_response(message="还没有配置可用的服务商，请先到 AI 管理添加", code=4002)
    model = str(payload.get("model") or provider.model or cfg.model or "").strip()
    if not model:
        return fail_response(message="未配置模型", code=4000)

    existing_conv = None
    requested_conv_id = payload.get("conversationId")
    if requested_conv_id:
        existing_conv = (
            db.query(AiConversation)
            .filter(AiConversation.id == requested_conv_id,
                    AiConversation.user_id == current_user.id)
            .first()
        )
        if existing_conv is None:
            return fail_response(message="会话不存在或无权访问", code=4004)
    messages = ai_api._prepare_messages(db, cfg, current_user, payload, existing_conv)
    if not messages or messages[-1].get("role") != "user":
        return fail_response(message="对话内容不能为空", code=4000)
    messages = [
        m for m in messages
        if m.get("role") == "system"
        or (isinstance(m.get("content"), str) and m["content"].strip())
    ]
    if not messages or messages[-1].get("role") != "user":
        return fail_response(message="对话内容不能为空", code=4000)
    messages = ai_agent.append_agent_system_prompt(messages)
    base_messages = [dict(m) for m in messages]

    if existing_conv is None:
        existing_conv = AiConversation(
            user_id=current_user.id, title=content[:50], provider_id=provider.id,
            model=model, message_count=0,
        )
        db.add(existing_conv)
        db.commit()
        db.refresh(existing_conv)
    conv_id = existing_conv.id

    raw_members = team.members or []
    members: List[Dict[str, Any]] = []
    for m in raw_members:
        if not isinstance(m, dict):
            continue
        allowed = list(m.get("allowedTools") or m.get("allowed_tools") or [])
        allowed = [n for n in allowed if n not in ai_tools.WRITE_TOOL_NAMES]
        members.append({
            "name": m.get("name") or "", "role": m.get("role") or "",
            "instructions": m.get("instructions") or "", "allowedTools": allowed,
        })
    if not members:
        return fail_response(message="该团队没有可运行的成员", code=4000)

    provider_snapshot = ai_agent.snapshot_provider(provider)
    provider_id = provider.id
    provider_name = provider.name
    payload_obj = ai_api._build_payload(cfg, provider, base_messages, None, True)
    payload_obj["model"] = model
    params = ai_api._chat_params(payload_obj)
    team_instructions = (team.instructions or "").strip()
    team_name = team.name
    team_id_value = team.id
    team_members_meta = [
        {"index": i, "name": m["name"], "role": m["role"], "allowedTools": m["allowedTools"]}
        for i, m in enumerate(members)
    ]
    user_id = current_user.id
    secret_key = provider_snapshot.api_key

    async def event_generator():
        started = time.time()
        total_usage: Dict[str, Any] = {}
        previous: List[str] = []
        last_answer = ""
        overall_status = "error"
        team_error = ""
        team_lease_token: Optional[str] = None
        try:
            # 团队全生命周期只占一个用户级租约；成员之间的间隙不得被别的请求插队。
            team_lease_token = ai_agent.acquire_team_lease(user_id)
            yield ai_agent.sse_event({
                "type": "team_start", "teamId": team_id_value, "teamName": team_name,
                "conversationId": conv_id, "members": team_members_meta,
            })
            for idx, member in enumerate(members):
                mname = member["name"]
                mallowed = member["allowedTools"]
                instr_parts = ["【团队成员】", "姓名：" + mname, "角色：" + member["role"]]
                if member.get("instructions"):
                    instr_parts.append("成员指令：" + member["instructions"])
                if team_instructions:
                    instr_parts.append("【团队总指令】\n" + team_instructions)
                if previous:
                    instr_parts.append("【前序成员结论，仅供参考】\n" + "\n\n".join(previous))
                extra = "\n".join(instr_parts)
                mmessages = [dict(m) for m in base_messages]
                member_usage: Dict[str, Any] = {}
                deltas: List[str] = []
                member_error = ""
                run_id: Optional[int] = None
                announced = False
                try:
                    async for event in ai_runtime.agent_runner_for(provider_snapshot)(
                        user_id=user_id, conversation_id=conv_id,
                        provider=provider_snapshot, model=model, messages=mmessages,
                        params=params, user_content=(content if idx == 0 else ""),
                        provider_id=provider_id, provider_name=provider_name,
                        started=time.time(), extra_instructions=extra,
                        allowed_tool_names=mallowed, run_lease_token=team_lease_token,
                    ):
                        etype = event.get("type")
                        if etype == "run_start":
                            run_id = event.get("runId")
                        if not announced and etype != "run_start":
                            yield ai_agent.sse_event({
                                "type": "member_start", "memberIndex": idx,
                                "memberName": mname, "runId": run_id,
                            })
                            announced = True
                        if etype == "run_start":
                            yield ai_agent.sse_event({
                                "type": "member_start", "memberIndex": idx,
                                "memberName": mname, "runId": run_id,
                            })
                            announced = True
                        if etype == "delta":
                            deltas.append(event.get("delta") or "")
                        elif etype == "error":
                            member_error = event.get("error") or "成员执行失败"
                        if etype == "done":
                            member_usage = event.get("usage") or {}
                            continue
                        out = dict(event)
                        out["memberIndex"] = idx
                        out["memberName"] = mname
                        yield ai_agent.sse_event(out)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    member_error = "成员执行失败：" + ai_agent.safe_exception_text(exc, [secret_key or ""])
                    yield ai_agent.sse_event({
                        "type": "error", "error": member_error,
                        "conversationId": conv_id, "memberIndex": idx, "memberName": mname,
                    })
                if not announced:
                    yield ai_agent.sse_event({
                        "type": "member_start", "memberIndex": idx,
                        "memberName": mname, "runId": run_id,
                    })
                    announced = True
                _merge_usage(total_usage, member_usage)
                state = _read_run_outcome(run_id)
                member_status = state["status"] if state is not None else "error"
                if run_id is None:
                    member_status = "error"
                if member_error and member_status == "success":
                    member_status = "error"
                yield ai_agent.sse_event({
                    "type": "member_done", "memberIndex": idx, "memberName": mname,
                    "runId": run_id, "status": member_status,
                })
                if member_status != "success":
                    team_error = (member_error or (state or {}).get("error")
                                  or "成员执行失败")
                    overall_status = "error"
                    break
                member_answer = (state or {}).get("answer") or "".join(deltas).strip()
                last_answer = member_answer
                previous.append("成员 " + mname + "（" + member["role"] + "）：\n" + _clip(member_answer, 3000))
            else:
                overall_status = "success"

            latency_ms = int((time.time() - started) * 1000)
            if overall_status == "success":
                yield ai_agent.sse_event({
                    "type": "team_done", "done": True, "conversationId": conv_id,
                    "teamId": team_id_value, "teamName": team_name, "status": "success",
                    "latencyMs": latency_ms, "usage": total_usage, "answer": last_answer,
                })
            else:
                yield ai_agent.sse_event({
                    "type": "team_done", "done": True, "conversationId": conv_id,
                    "teamId": team_id_value, "teamName": team_name, "status": "error",
                    "error": team_error, "latencyMs": latency_ms, "usage": total_usage,
                })
            yield ai_agent.sse_event({
                "type": "done", "done": True, "conversationId": conv_id,
                "latencyMs": int((time.time() - started) * 1000), "usage": total_usage,
            })
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            message = "团队运行失败：" + ai_agent.safe_exception_text(exc, [secret_key or ""])
            yield ai_agent.sse_event({"type": "error", "error": message, "conversationId": conv_id})
            latency_ms = int((time.time() - started) * 1000)
            yield ai_agent.sse_event({
                "type": "team_done", "done": True, "conversationId": conv_id,
                "teamId": team_id_value, "teamName": team_name, "status": "error",
                "error": message, "latencyMs": latency_ms, "usage": total_usage,
            })
            yield ai_agent.sse_event({
                "type": "done", "done": True, "conversationId": conv_id,
                "latencyMs": latency_ms, "usage": total_usage,
            })
        finally:
            if team_lease_token:
                ai_agent.release_team_lease(user_id, team_lease_token)

    return StreamingResponse(
        event_generator(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# 定时任务
# ---------------------------------------------------------------------------
def _schedule_dict(s: AiSchedule) -> Dict[str, Any]:
    cfg = ai_scheduler._as_dict(s.config)
    stype = s.schedule_type or "interval"
    interval_minutes = cfg.get("intervalMinutes") if stype == "interval" else None
    time_text = cfg.get("time") if stype in ("daily", "weekly") else None
    weekday = cfg.get("weekday") if stype == "weekly" else None
    return {
        "id": s.id, "userId": s.user_id, "name": s.name, "prompt": s.prompt,
        "skillId": s.skill_id, "model": s.model, "providerId": s.provider_id,
        "scheduleType": stype, "config": cfg,
        "intervalMinutes": interval_minutes, "time": time_text, "weekday": weekday,
        "enabled": bool(s.enabled), "notify": bool(s.notify),
        "lastRunAt": _dt_text(s.last_run_at), "nextRunAt": _dt_text(s.next_run_at),
        "lastStatus": s.last_status or "", "lastMessage": s.last_message or "",
        "createTime": _dt_text(s.create_time), "updateTime": _dt_text(s.update_time),
    }


def _schedule_run_dict(r: AiScheduleRun) -> Dict[str, Any]:
    return {
        "id": r.id, "scheduleId": r.schedule_id, "userId": r.user_id,
        "conversationId": r.conversation_id, "runId": r.run_id,
        "status": r.status, "summary": r.summary or "", "error": r.error or "",
        "createTime": _dt_text(r.create_time),
    }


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


def _resolve_schedule_config(
    stype: str, payload: Dict[str, Any], existing: Optional[AiSchedule]
) -> Dict[str, Any]:
    existing_cfg = {}
    if existing is not None and existing.schedule_type == stype:
        existing_cfg = ai_scheduler._as_dict(existing.config)
    if stype == "interval":
        raw = payload.get("intervalMinutes", existing_cfg.get("intervalMinutes"))
        n = _int_opt(raw, "intervalMinutes", 5, 1440)
        if n is None:
            raise ValueError("interval 类型的定时任务必须提供 intervalMinutes（5–1440）")
        return {"intervalMinutes": n}
    if stype == "daily":
        raw_time = payload.get("time", existing_cfg.get("time"))
        return {"time": _time_text(raw_time)}
    if stype == "weekly":
        raw_time = payload.get("time", existing_cfg.get("time"))
        raw_weekday = payload.get("weekday", existing_cfg.get("weekday"))
        weekday = _int_opt(raw_weekday, "weekday", 0, 6)
        if weekday is None:
            raise ValueError("weekly 类型的定时任务必须提供 weekday（0–6，0=周一）")
        return {"time": _time_text(raw_time), "weekday": weekday}
    raise ValueError("scheduleType 只能为 interval、daily 或 weekly")


def _validate_schedule_provider(db: Session, value: Any) -> Optional[int]:
    if value in (None, "", 0, "0"):
        return None
    pid = _int_opt(value, "providerId")
    if pid is None:
        return None
    try:
        provider = ai_provider_catalog.resolve_provider(db, pid)
    except ai_provider_catalog.ProviderUnavailableError as exc:
        raise ValueError(str(exc)) from exc
    return provider.id if provider is not None else None


def _get_schedule(db: Session, user: User, schedule_id: int) -> Optional[AiSchedule]:
    schedule = db.get(AiSchedule, schedule_id)
    if schedule is None:
        return None
    if not _is_admin(user, db) and schedule.user_id != user.id:
        return None
    return schedule


@router.get("/schedules")
def list_schedules(
    scope: str = Query(""),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    query = db.query(AiSchedule)
    if not (_is_admin(current_user, db) and scope == "all"):
        query = query.filter(AiSchedule.user_id == current_user.id)
    rows = query.order_by(AiSchedule.id.desc()).all()
    return success_response(data={"items": [_schedule_dict(s) for s in rows], "total": len(rows)})


@router.post("/schedules")
@_value_error_guard
def create_schedule(
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    payload = payload or {}
    name = _required_text(payload, "name", "定时任务名称", 200)
    prompt = _required_text(payload, "prompt", "定时任务提示词", 50000)
    stype = str(payload.get("scheduleType") or "interval").strip()
    config = _resolve_schedule_config(stype, payload, None)
    skill_id = _validate_eval_skill(db, current_user, payload.get("skillId"))
    provider_id = _validate_schedule_provider(db, payload.get("providerId"))
    model = payload.get("model")
    if model is not None and not isinstance(model, str):
        raise ValueError("model 必须为字符串")
    model = (model or "").strip()[:100] or None
    enabled = _flag(payload.get("enabled"), True)
    notify = _flag(payload.get("notify"), True)
    next_run_at = (
        ai_scheduler.compute_next_run(stype, config, datetime.now()) if enabled else None
    )
    schedule = AiSchedule(
        user_id=current_user.id, name=name, prompt=prompt, skill_id=skill_id,
        model=model, provider_id=provider_id, schedule_type=stype, config=config,
        enabled=enabled, notify=notify, next_run_at=next_run_at,
    )
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return success_response(data=_schedule_dict(schedule), message="创建成功")


@router.put("/schedules/{schedule_id}")
@_value_error_guard
def update_schedule(
    schedule_id: int,
    payload: Dict[str, Any] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    schedule = _get_schedule(db, current_user, schedule_id)
    if schedule is None:
        return fail_response(message="定时任务不存在", code=4004)
    payload = payload or {}
    if "name" in payload:
        schedule.name = _required_text(payload, "name", "定时任务名称", 200)
    if "prompt" in payload:
        schedule.prompt = _required_text(payload, "prompt", "定时任务提示词", 50000)
    stype = str(payload.get("scheduleType", schedule.schedule_type) or schedule.schedule_type).strip()
    if stype not in ("interval", "daily", "weekly"):
        raise ValueError("scheduleType 只能为 interval、daily 或 weekly")
    config = _resolve_schedule_config(stype, payload, schedule)
    if "skillId" in payload:
        schedule.skill_id = _validate_eval_skill(db, current_user, payload.get("skillId"))
    if "providerId" in payload:
        schedule.provider_id = _validate_schedule_provider(db, payload.get("providerId"))
    if "model" in payload:
        model = payload.get("model")
        if model is not None and not isinstance(model, str):
            raise ValueError("model 必须为字符串")
        schedule.model = (model or "").strip()[:100] or None
    if "enabled" in payload:
        schedule.enabled = _flag(payload.get("enabled"), bool(schedule.enabled))
    if "notify" in payload:
        schedule.notify = _flag(payload.get("notify"), bool(schedule.notify))
    schedule.schedule_type = stype
    schedule.config = config
    schedule.next_run_at = (
        ai_scheduler.compute_next_run(stype, config, datetime.now())
        if schedule.enabled else None
    )
    schedule.update_time = datetime.now()
    db.commit()
    db.refresh(schedule)
    return success_response(data=_schedule_dict(schedule), message="保存成功")


@router.delete("/schedules/{schedule_id}")
def delete_schedule(
    schedule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    schedule = _get_schedule(db, current_user, schedule_id)
    if schedule is None:
        return fail_response(message="定时任务不存在", code=4004)
    db.query(AiScheduleRun).filter(AiScheduleRun.schedule_id == schedule.id).delete(synchronize_session=False)
    db.delete(schedule)
    db.commit()
    return success_response(data={"id": schedule_id}, message="已删除")


@router.post("/schedules/{schedule_id}/run-now")
async def run_schedule_now(
    schedule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    schedule = _get_schedule(db, current_user, schedule_id)
    if schedule is None:
        return fail_response(message="定时任务不存在", code=4004)
    run_id = await ai_scheduler.execute_schedule(SessionLocal, schedule_id)
    db.expire_all()
    schedule = db.get(AiSchedule, schedule_id)
    run = db.get(AiScheduleRun, run_id) if run_id else None
    return success_response(data={
        "run": _schedule_run_dict(run) if run is not None else None,
        "schedule": _schedule_dict(schedule) if schedule is not None else None,
    }, message="已执行")


@router.get("/schedules/{schedule_id}/runs")
def list_schedule_runs(
    schedule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    schedule = _get_schedule(db, current_user, schedule_id)
    if schedule is None:
        return fail_response(message="定时任务不存在", code=4004)
    rows = (db.query(AiScheduleRun).filter(AiScheduleRun.schedule_id == schedule_id)
            .order_by(AiScheduleRun.id.desc()).all())
    return success_response(data={
        "items": [_schedule_run_dict(r) for r in rows], "total": len(rows),
    })
