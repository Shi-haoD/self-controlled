"""AI 写操作审批 API：审批列表、决策与回滚。"""

import json
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1 import ai_tools
from app.core.deps import get_db
from app.core.perms import is_superuser, require_perm
from app.models.ai import AiApproval, AiQuestion, AiWriteAction
from app.models.biz import BizIssue
from app.models.user import User
from app.services.ai_agent import _dt_text, has_ai_permission, question_dict
from app.services import ai_c4, ai_sandbox, ai_workspace_files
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


QUESTION_STATUSES = ("pending", "answered", "skipped", "expired", "cancelled")


@router.get("/questions")
def list_questions(
    status: Optional[str] = Query(None),
    scope: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    """列出 AI 对话中向用户提出的问题（默认只看自己的；管理员可 scope=all）。"""
    q = db.query(AiQuestion)
    if not (is_superuser(current_user, db) and scope == "all"):
        q = q.filter(AiQuestion.user_id == current_user.id)
    if status:
        if status not in QUESTION_STATUSES:
            return fail_response("非法的提问状态", 4000)
        q = q.filter(AiQuestion.status == status)
    total = q.count()
    rows = q.order_by(AiQuestion.id.desc()).offset(offset).limit(limit).all()
    return success_response({"items": [question_dict(item) for item in rows], "total": total})


@router.post("/questions/{question_id}/answer")
def answer_question(
    question_id: int,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_perm("ai.chat.view")),
):
    """回答或跳过本人在 AI 对话中的提问；只有 pending 且未过期的提问可作答。"""
    item = db.query(AiQuestion).with_for_update().filter(AiQuestion.id == question_id).first()
    if not item or item.user_id != current_user.id:
        return fail_response("提问不存在", 4004)
    now = datetime.now()
    if item.status == "pending" and item.expires_at and item.expires_at <= now:
        item.status = "expired"
        item.update_time = now
        db.commit()
        return fail_response("提问已过期", 409)
    if item.status != "pending":
        return fail_response("当前提问状态不可操作", 4000)
    body = body if isinstance(body, dict) else {}
    skipped = bool(body.get("skipped"))
    if skipped:
        item.status = "skipped"
        item.answer = None
    else:
        raw_answers = body.get("answers")
        if not isinstance(raw_answers, list) or not raw_answers:
            return fail_response("请提供 answers 数组，或设置 skipped=true 跳过", 4000)
        question_count = len(item.questions) if isinstance(item.questions, list) else 0
        if len(raw_answers) > max(5, question_count):
            return fail_response("answers 过多", 4000)
        cleaned = []
        seen = set()
        for raw in raw_answers:
            if not isinstance(raw, dict):
                return fail_response("answers 的每一项必须是对象", 4000)
            try:
                index = int(raw.get("questionIndex"))
            except Exception:
                return fail_response("questionIndex 必须是整数", 4000)
            if index < 0 or index >= question_count or index in seen:
                return fail_response("questionIndex 越界或重复", 4000)
            answer = str(raw.get("answer") or "").strip()
            if not answer:
                return fail_response("未回答的问题请使用 skipped=true 跳过，不能提交空答案", 4000)
            if len(answer) > 2000:
                return fail_response("单个回答不能超过 2000 字", 4000)
            seen.add(index)
            cleaned.append({"questionIndex": index, "answer": answer})
        item.status = "answered"
        item.answer = json.dumps(cleaned, ensure_ascii=False)
    item.answered_by = current_user.id
    item.answered_at = now
    item.update_time = now
    db.commit()
    db.refresh(item)
    return success_response(question_dict(item))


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
    issue = None
    if action.tool_name in ("create_issue", "update_issue_status"):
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
    elif action.tool_name == "execute":
        # 代码已执行无法撤回；回滚只撤销它新保存的文件产物（配额账本保持只追加）。
        after = action.after_json if isinstance(action.after_json, dict) else {}
        ai_sandbox.discard_sandbox_artifacts(db, action.user_id, after.get("artifactId") or [])
    elif action.tool_name in ai_c4.ROLLBACK_TOOL_NAMES:
        # 长期记忆与定时任务回滚：ai_c4 只做带锁的归属/快照校验与 flush，提交留给本端点。
        try:
            conflict = ai_c4.rollback_write_action(db, action)
        except Exception:  # noqa: BLE001
            db.rollback()
            return _conflict("回滚失败，目标数据可能已被修改，请人工核对")
        if conflict:
            db.rollback()
            return _conflict(str(conflict))
    else:
        return fail_response("不支持回滚该类型的写操作", 4000)
    action.undone = True
    action.undone_at = now
    approval.status = "rolled_back"
    approval.update_time = now
    db.commit()
    db.refresh(approval)
    return success_response(approval_dict(approval))
