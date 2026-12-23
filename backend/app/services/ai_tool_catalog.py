"""AI 工具与能力目录（R7）：从真实 TOOL 定义、账号权限与技能绑定动态生成。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Tuple

from sqlalchemy.orm import Session

from app.api.v1 import ai_tools
from app.core.perms import get_user_permissions, is_superuser
from app.models.ai import AiExpert, AiExpertSkillConfig, AiSkill, AiSkillPackage, AiSkillPackageItem
from app.services import ai_agent, ai_skill_bindings, ai_web_research
from app.services import ai_sandbox


# group key, label, description. 顺序就是 UI 的分组顺序。
GROUP_DEFS: Tuple[Tuple[str, str, str], ...] = (
    ("data", "数据读取与报表", "只读业务数据、统计结构与生成历史。"),
    ("knowledge", "知识库", "在可见、启用的知识文档中检索与读取。"),
    ("hosts", "主机监控", "主机清单与最新监控指标；只有管理员可见。"),
    ("workspace", "私有工作区", "当前账号的沙箱工作目录与文件读写；写文件需审批。"),
    ("documents", "文档与文件交付", "生成并交付当前账号的私有文件。"),
    ("sandbox", "隔离沙箱", "在无网络、非 root、临时副本中执行 Python；需审批。"),
    ("web", "联网研究", "抓取网页与搜索；外部内容是 untrusted data。"),
    ("memory", "长期记忆", "只属于当前账号的长期偏好 / 事实。"),
    ("delegation", "只读委派", "一次性向其他专家取只读意见，不是自主长驻子代理。"),
    ("schedule", "定时任务", "当前账号自己的 AI 定时任务与运行记录。"),
    ("write", "业务写回", "修改业务数据；每次都要人工审批，并保留回滚快照。"),
    ("interaction", "交互与计划", "提问用户、维护本次运行的待办。"),
    ("gated", "受控或永久关闭", "老查询开关与永不开放的内部运维工具。"),
)

_GROUP_BY_NAME: Dict[str, str] = {}
for _key, _names in (
    ("data", ("project_overview", "list_tables", "describe_table", "list_datasets", "preview_dataset", "report_history", "api_routes", "list_issues")),
    ("knowledge", ("search_knowledge", "get_knowledge_doc")),
    ("hosts", ("list_hosts", "host_monitor_status")),
    ("workspace", ("ls", "read_file", "glob", "grep", "current_time", "write_file", "edit_file")),
    ("documents", ("generate_document", "send_file_to_user")),
    ("sandbox", ("execute",)),
    ("web", ai_agent.WEB_TOOL_NAMES),
    ("memory", ("memory_search", "memory_get", "memory_save")),
    ("delegation", ("agent_list", "ask_agent", "task")),
    ("schedule", ("cronjob_list", "cronjob_get", "cronjob_create", "cronjob_update", "cronjob_delete")),
    ("write", ("create_issue", "update_issue_status")),
    ("interaction", ("write_todos", "ask_user_question")),
    ("gated", ("query_readonly", "tail_logs")),
):
    for _name in _names:
        _GROUP_BY_NAME[_name] = _key


def _tool_group(name: str) -> str:
    return _GROUP_BY_NAME.get(name, "data")


TRIAL_EXCLUDED_TOOL_NAMES = (
    set(ai_tools.WRITE_TOOL_NAMES)
    | set(ai_agent.WEB_TOOL_NAMES)
    | {
        "generate_document",
        "send_file_to_user",
        "write_todos",
        "ask_user_question",
        "ask_agent",
        "task",
    }
)


def _trial_eligibility(name: str, available: bool, is_write: bool) -> Tuple[bool, str]:
    """只读试运行：复用真实权限与审计，不绕开审批、配额和运行态。"""
    if available and not is_write and name not in TRIAL_EXCLUDED_TOOL_NAMES:
        return True, "可在目录中试运行；会重新校验当前账号权限并写入工具审计。"
    if not available:
        return False, "当前账号此刻不可用，不能试运行。"
    if is_write or name in ai_tools.WRITE_TOOL_NAMES:
        return False, "写操作必须从对话或审批流程发起并人工审批，目录试运行不能绕过。"
    if name in ai_agent.WEB_TOOL_NAMES:
        return False, "联网工具按真实运行配额执行，只能在对话中使用，目录试运行不绕过配额。"
    return False, "该工具会生成交付物、调用模型或改动交互状态，只能在对话运行中使用。"


def _required_permission(name: str) -> str:
    """只描述公开的权限码或开关，不泄露任何密钥。"""
    if name in ai_agent.DISABLED_TOOL_NAMES:
        return "永久禁用，不随任何权限开放"
    if name in ai_agent.GATED_TOOL_NAMES:
        return "需 SC_ALLOW_QUERY=1（默认关闭）"
    if name in ai_agent.HOST_TOOL_NAMES:
        return "仅管理员"
    if name in ai_agent.WEB_TOOL_NAMES:
        return "report.tools.use + ai.chat.web + 联网开关/服务就绪"
    if name in ai_agent.C4_TOOL_NAMES:
        for code, names in ai_agent.C4_TOOL_GROUPS:
            if name in names:
                return code
    if name in ai_tools.WRITE_TOOL_NAMES:
        return "ai.chat.write"
    return "report.tools.use"


def _availability_reason(db: Session, user: Any, name: str, web: Dict[str, Any], perms: set, superuser: bool) -> str:
    if name in ai_agent.DISABLED_TOOL_NAMES:
        return "站内永久关闭；不向 Agent 暴露。"
    if name in ai_agent.GATED_TOOL_NAMES:
        return "受控查询默认关闭；需显式 SC_ALLOW_QUERY=1。"
    if not ai_agent.has_tool_permission(db, user):
        return "当前账号缺少 report.tools.use 工具使用权限。"
    if name in ai_agent.WEB_TOOL_NAMES:
        if not web.get("enabled"):
            return web.get("reason") or "未启用联网检索（需管理员配置）。"
        if not web.get("availableToUser"):
            return web.get("reason") or "当前账号未授予联网权限。"
        return "联网服务或该搜索服务商未就绪；可先抓取指定网页。"
    if name in ai_agent.HOST_TOOL_NAMES:
        return "主机监控工具仅管理员可用。"
    if name in ai_agent.SANDBOX_TOOL_NAMES and not ai_sandbox.sandbox_configured():
        return "隔离沙箱服务未配置，execute 未暴露。"
    if name in ai_agent.C4_TOOL_NAMES:
        for code, names in ai_agent.C4_TOOL_GROUPS:
            if name in names:
                return f"当前账号缺少 {code} 权限。"
    if name in ai_tools.WRITE_TOOL_NAMES:
        return "当前账号缺少 ai.chat.write 写入权限。"
    return "当前账号缺少 report.tools.use 权限。"


def _brief(value: Any) -> str:
    return str(value or "").strip()


def _bound_skill_names(db: Session) -> List[Dict[str, Any]]:
    """skill -> declared allowed tools。技能定义本身是只读声明，不是本次运行有效集。"""
    out: List[Dict[str, Any]] = []
    for skill in db.query(AiSkill).order_by(AiSkill.id.asc()).all():
        tools = [str(n) for n in (skill.allowed_tools or []) if n]
        out.append({"id": skill.id, "code": skill.code, "title": skill.title, "enabled": bool(skill.enabled), "tools": tools})
    return out


def _bound_experts_by_tool(db: Session, user: Any) -> Dict[str, List[Dict[str, Any]]]:
    """使用专家当前保存的绑定（只读，不在 GET 中补默认配置）。"""
    result: Dict[str, List[Dict[str, Any]]] = {}
    experts = db.query(AiExpert).order_by(AiExpert.sort_order.asc(), AiExpert.id.asc()).all()
    for expert in experts:
        cfg = (
            db.query(AiExpertSkillConfig)
            .filter(AiExpertSkillConfig.expert_id == expert.id)
            .first()
        )
        try:
            plan = ai_skill_bindings._plan_from_config(db, expert, user, cfg)
        except Exception:
            continue
        for name in plan.get("allowedTools") or []:
            result.setdefault(str(name), []).append({
                "id": expert.id, "code": expert.code, "name": expert.name,
                "enabled": bool(expert.enabled),
            })
    return result


def _bound_packages(db: Session) -> List[Dict[str, Any]]:
    rows = db.query(AiSkillPackage).order_by(AiSkillPackage.id.asc()).all()
    items = db.query(AiSkillPackageItem).all()
    by_pkg: Dict[int, List[int]] = {}
    for it in items:
        by_pkg.setdefault(it.package_id, []).append(it.skill_id)
    return [
        {"id": p.id, "code": p.code, "name": p.name, "enabled": bool(p.enabled), "skillIds": by_pkg.get(p.id, [])}
        for p in rows
    ]


def build_tool_catalog(db: Session, user: Any) -> Dict[str, Any]:
    """当前账号此刻能看到的工具真相：静态定义 + 权限/开关可用性 + 技能绑定关系。"""
    available_names = list(ai_agent.agent_tool_names(db, user))
    available_set = set(available_names)
    try:
        perms = set(get_user_permissions(db, user) or [])
    except Exception:
        perms = set()
    try:
        superuser = bool(is_superuser(user, db))
    except Exception:
        superuser = False
    try:
        web = ai_web_research.web_research_for_user(db, user)
    except Exception:
        web = {"state": "unavailable", "reason": "联网研究状态读取失败。", "enabled": False, "availableToUser": False}
    skills = _bound_skill_names(db)
    experts = _bound_experts_by_tool(db, user)
    packages = _bound_packages(db)
    skill_by_id = {s["id"]: s for s in skills}

    tools: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {"total": 0, "available": 0, "needsApproval": 0, "unavailable": 0, "trialReady": 0}
    for t in ai_tools.TOOLS:
        name = str(t.get("name") or "")
        if not name:
            continue
        is_write = bool(t.get("write") or t.get("kind") == "write" or name in ai_tools.WRITE_TOOL_NAMES)
        is_available = name in available_set
        reason = "当前账号可用。" if is_available else _availability_reason(db, user, name, web, perms, superuser)
        trial_eligible, trial_reason = _trial_eligibility(name, is_available, is_write)
        bound_skills = [
            {"id": s["id"], "code": s["code"], "title": s["title"], "enabled": s["enabled"]}
            for s in skills
            if name in s["tools"]
        ]
        bound_packages = [
            {"id": p["id"], "code": p["code"], "name": p["name"], "enabled": p["enabled"]}
            for p in packages
            if any(sid in p["skillIds"] and name in (skill_by_id.get(sid, {}).get("tools") or []) for sid in p["skillIds"])
        ]
        bound_experts = experts.get(name, [])
        group = _tool_group(name)
        tools.append({
            "name": name,
            "title": str(t.get("title") or name),
            "description": str(t.get("desc") or ""),
            "group": group,
            "kind": "write" if is_write else "read",
            "isWrite": is_write,
            "requiresApproval": bool(is_write),
            "interactive": name in ai_agent.INTERACTIVE_TOOL_NAMES,
            "available": is_available,
            "state": "available" if is_available else "unavailable",
            "availabilityReason": reason,
            "requiredPermission": _required_permission(name),
            "args": t.get("args") or [],
            "example": t.get("example") or {},
            "relatedSkills": bound_skills,
            "relatedPackages": bound_packages,
            "relatedExperts": bound_experts,
            "trialEligible": trial_eligible,
            "trialReason": trial_reason,
        })
        metrics["total"] += 1
        metrics["available"] += int(is_available)
        metrics["needsApproval"] += int(is_write)
        metrics["unavailable"] += int(not is_available)
        metrics["trialReady"] += int(trial_eligible)

    groups: List[Dict[str, Any]] = []
    for key, label, desc in GROUP_DEFS:
        in_group = [x for x in tools if x["group"] == key]
        if not in_group:
            continue
        groups.append({
            "key": key, "label": label, "description": desc,
            "total": len(in_group),
            "available": sum(1 for x in in_group if x["available"]),
            "needsApproval": sum(1 for x in in_group if x["requiresApproval"]),
        })

    capability_defs = (
        ("data", "读取业务数据", ("project_overview",)),
        ("workspace", "私有工作区文件", ("ls", "read_file")),
        ("documents", "生成 / 交付文档", ("generate_document", "send_file_to_user")),
        ("sandbox", "隔离沙箱 execute", ("execute",)),
        ("web", "联网研究", ("web_fetch",)),
        ("memory", "长期记忆", ("memory_search", "memory_save")),
        ("delegation", "只读委派", ("agent_list", "ask_agent")),
        ("schedule", "定时任务", ("cronjob_list", "cronjob_create")),
        ("approval", "人工审批与回滚", ("write_file", "create_issue")),
    )
    capabilities: List[Dict[str, Any]] = []
    by_name = {x["name"]: x for x in tools}
    for key, label, sample_names in capability_defs:
        sample = [by_name[n] for n in sample_names if n in by_name]
        ready = any(x["available"] for x in sample)
        if key == "web":
            caps = {"key": key, "label": label, "state": web.get("state") or ("ready" if ready else "unavailable"),
                    "ready": ready, "reason": web.get("reason") or "联网研究状态未提供"}
        else:
            first = next((x for x in sample if not x["available"]), None)
            caps = {"key": key, "label": label, "state": "ready" if ready else "unavailable", "ready": ready,
                    "reason": "当前账号可用" if ready else (first["availabilityReason"] if first else "当前不可用") }
        capabilities.append(caps)

    return {
        "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "viewer": {
            "id": getattr(user, "id", None),
            "username": getattr(user, "username", ""),
            "isAdmin": superuser,
            "permissions": sorted(perms),
        },
        "metrics": metrics,
        "groups": groups,
        "tools": tools,
        "capabilities": capabilities,
        "sources": {
            "definitions": "app.api.v1.ai_tools.TOOLS",
            "availability": "app.services.ai_agent.agent_tool_names",
            "bindings": "当前专家绑定、技能包与技能声明（只读）",
            "notice": "available 表示此刻账号资格；技能若未声明该工具，运行时仍按技能白名单取交集。",
        },
    }
