"""AI 写操作审批 API：审批列表、决策与回滚。"""

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1 import ai_tools
from app.core.deps import get_db
from app.core.perms import is_superuser, require_perm
from app.models.ai import AiApproval, AiWriteAction
from app.models.biz import BizIssue
from app.models.user import User
from app.services.ai_agent import _dt_text, has_ai_permission
from app.services import ai_workspace_files
from app.utils.response import fail_response, success_response

router = APIRouter()

APPROVAL_STATUSES = (
    "pending", "approved", "rejected", "expired", "cancelled",
    "executing", "executed", "failed", "rolled_back",
)


def approval_dict(a: AiApproval) -> Dict[str, Any]:
    """审批对象统一序列化，供审批 API 与对话详情复用。"""
    tool = ai_tools.TOOL_MAP.get(a.tool_name) or {}
    return {
        "id": a.id,
        "runId": a.run_id,
        "stepId": a.step_id,
        "conversationId": a.conversation_id,
        "userId": a.user_id,
        "toolName": a.tool_name,
        "title": tool.get("title") or a.tool_name,
        "args": a.args if a.args is not None else {},
        "summary": a.summary,
        "riskLevel": a.risk_level,
        "status": a.status,
        "decidedBy": a.decided_by,
        "decidedAt": _dt_text(a.decided_at),
        "expiresAt": _dt_text(a.expires_at),
        "reason": a.reason,
        "result": a.result,
        "createTime": _dt_text(a.create_time),
        "updateTime": _dt_text(a.update_time),
    }


@router.get("/approvals")
def list_approvals(
    status: Optional[str] = Query(None),
    scope: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    q = db.query(AiApproval)
    if not (is_superuser(current_user, db) and scope == "all"):
        q = q.filter(AiApproval.user_id == current_user.id)
    if status:
        if status not in APPROVAL_STATUSES:
            return fail_response("非法的审批状态", 4000)
        q = q.filter(AiApproval.status == status)
    total = q.count()
    rows = q.order_by(AiApproval.id.desc()).offset(offset).limit(limit).all()
    return success_response({"items": [approval_dict(a) for a in rows], "total": total})


@router.post("/approvals/{approval_id}/decision")
def decide_approval(
    approval_id: int,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    approval = db.query(AiApproval).with_for_update().filter(AiApproval.id == approval_id).first()
    if not approval or approval.user_id != current_user.id:
        return fail_response("审批不存在", 4004)
    if not has_ai_permission(db, current_user, "ai.chat.approve"):
        return fail_response("无权限：ai.chat.approve", 4003)
    decision = str((body or {}).get("decision") or "").strip()
    if decision not in ("approved", "rejected"):
        return fail_response("decision 只能为 approved 或 rejected", 4000)
    now = datetime.now()
    if approval.status == "pending" and approval.expires_at and approval.expires_at <= now:
        approval.status = "expired"
        approval.update_time = now
        db.commit()
        return fail_response("审批已过期", 409)
    if approval.status != "pending":
        return fail_response("当前审批状态不可操作", 4000)
    approval.status = decision
    approval.decided_by = current_user.id
    approval.decided_at = now
    approval.update_time = now
    reason = str((body or {}).get("reason") or "").strip()
    if reason:
        approval.reason = reason[:500]
    db.commit()
    db.refresh(approval)
    return success_response(approval_dict(approval))


def _conflict(message: str):
    return fail_response(message, 409)


@router.post("/approvals/{approval_id}/rollback")
def rollback_approval(
    approval_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    approval = db.query(AiApproval).with_for_update().filter(AiApproval.id == approval_id).first()
    if not approval:
        return fail_response("审批不存在", 4004)
    if approval.user_id != current_user.id and not is_superuser(current_user, db):
        return fail_response("审批不存在", 4004)
    if approval.status == "rolled_back":
        return fail_response("该写操作已回滚，不能重复回滚", 4000)
    if approval.status != "executed":
        return fail_response("只有已执行的写操作可以回滚", 4000)
    action = db.query(AiWriteAction).filter(AiWriteAction.approval_id == approval.id).first()
    if not action or action.undone:
        return fail_response("写操作记录不存在或已回滚", 4000)
    issue = (
        db.query(BizIssue)
        .with_for_update()
        .filter(BizIssue.id == action.target_id)
        .first()
    )
    now = datetime.now()
    if action.tool_name == "create_issue":
        if not issue:
            return _conflict("目标问题已不存在，无法回滚（可能已被他人删除或修改）")
        after = action.after_json if isinstance(action.after_json, dict) else {}
        if not ai_tools._issue_snapshot_matches(issue, after):
            return _conflict("目标问题已被修改，无法自动回滚，请人工核对")
        db.delete(issue)
    elif action.tool_name == "update_issue_status":
        if not issue:
            return _conflict("目标问题已不存在，无法回滚")
        after = action.after_json if isinstance(action.after_json, dict) else {}
        before = action.before_json if isinstance(action.before_json, dict) else {}
        if not ai_tools._issue_snapshot_matches(issue, after):
            return _conflict("问题状态或字段已被修改，无法自动回滚，请人工核对")
        if not before or "status" not in before:
            return _conflict("写操作缺少可回滚的快照，请人工核对")
        # 恢复整个 before 快照（不止 status）：撤销 update 时若让 onupdate
        # 把 update_time 推进，则更早的 create_issue 审批永远无法再按 after
        # 快照匹配回滚。只恢复 before/after 有差异的字段仍会被逐字段校验。
        ai_tools._restore_issue_snapshot(issue, before)
    elif action.tool_name in ("write_file", "edit_file"):
        # 文件回滚通过逐字节校验 after 快照 + .versions 历史恢复；冲突时保持
        # 审批 executed 与写入原样，让用户人工核对，不静默覆盖别人的修改。
        try:
            ai_workspace_files.rollback_file(action.user_id, action.before_json, action.after_json)
        except ValueError as exc:
            return _conflict(str(exc))
    else:
        return fail_response("不支持回滚该类型的写操作", 4000)
    action.undone = True
    action.undone_at = now
    approval.status = "rolled_back"
    approval.update_time = now
    db.commit()
    db.refresh(approval)
    return success_response(approval_dict(approval))
