"""Learning center studio API: sourced AI preview/confirm, revisions and model-board checks."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.services import ai_learning_studio as studio
from app.services import ai_prompt_preview
from app.utils.response import fail_response, success_response

router = APIRouter()


def _error(exc: Exception):
    if isinstance(exc, (studio.LearningStudioError, ai_prompt_preview.PreviewError)):
        return fail_response(message=str(exc), code=int(getattr(exc, "code", 4000) or 4000))
    return fail_response(message="操作失败，请稍后重试", code=5000)


def _admin(db: Session, user: User) -> bool:
    from app.core.perms import is_superuser
    return bool(is_superuser(user, db))


@router.get("/studio/status", summary="AI 学习编写可用性、权限与联网检索状态")
def learning_studio_status(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return success_response(data=studio.studio_status(db, current_user))


@router.post("/studio/seed-curated", summary="管理员导入精选学习资料与初始来源版本（幂等）")
def seed_learning_docs(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if not _admin(db, current_user):
        return fail_response("只有管理员可以导入精选学习资料", 4030)
    try:
        data = studio.seed_expanded_docs(db)
        return success_response(data=data, message="精选学习资料已导入；已存在的文档不会重复创建。")
    except Exception:  # noqa: BLE001
        db.rollback()
        return fail_response("导入精选学习资料失败", 5000)


@router.get("/studio/docs-meta", summary="学习文档的当前来源、版本与更新时间")
def learning_doc_meta(
    docId: int | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        studio._require_doc_perm(db, current_user, "view")
    except Exception as exc:  # noqa: BLE001
        return _error(exc)
    return success_response(data={"items": studio.doc_meta(db, docId)})


@router.get("/studio/revisions/{kind}/{target_id}", summary="学习文档或课程小节的内容版本与来源")
def learning_revisions(
    kind: str,
    target_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return success_response(data=studio.revision_history(db, current_user, kind, target_id))
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@router.post("/studio/revisions/{kind}/{target_id}/rollback", summary="回滚到指定历史版本（追加新版本，不删除历史）")
def rollback_learning_revision(
    kind: str,
    target_id: str,
    body: Dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        version = int((body or {}).get("version") or 0)
        if version <= 0:
            return fail_response("请选择要回滚的版本", 4000)
        return success_response(data=studio.rollback_revision(db, current_user, kind, target_id, version), message="已回滚并生成新的内容版本")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _error(exc)


@router.get("/studio/model-board", summary="AI 模型对比：分层榜单快照、口径说明与最近联网核对")
def model_board(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return success_response(data=studio.board_state(db, current_user))


@router.post("/studio/model-board/refresh", summary="管理员联网核对模型榜单（不自动改写快照分数）")
def refresh_model_board(
    body: Dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return success_response(data=studio.refresh_model_board(db, current_user, str((body or {}).get("query") or "")))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _error(exc)


@router.post("/studio/preview", summary="冻结 AI 编写文档的提示词、模型与搜索来源（尚未调用模型）")
def preview_learning(
    body: Dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return success_response(data=studio.preview_learning_update(db, current_user, body or {}))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _error(exc)


@router.post("/studio/confirm", summary="确认冻结快照后一次性生成并保存学习文档新版本")
async def confirm_learning(
    body: Dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        data = await studio.confirm_learning_update(
            db, current_user, str((body or {}).get("previewId") or ""), str((body or {}).get("previewHash") or "")
        )
        return success_response(data=data, message="AI 已生成学习内容并保存为新版本")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _error(exc)
