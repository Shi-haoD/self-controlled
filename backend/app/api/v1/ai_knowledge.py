"""R9 knowledge source/chunk API. Existing /ai/knowledge CRUD stays compatible."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.models.ai_knowledge import AiKnowledgeRetrievalLog
from app.models.user import User
from app.services import ai_knowledge as knowledge
from app.utils.response import fail_response, success_response

router = APIRouter()


def _knowledge_error(exc: Exception):
    if isinstance(exc, PermissionError):
        return fail_response(str(exc), 4003)
    if isinstance(exc, (LookupError,)):
        return fail_response(str(exc), 4004)
    return fail_response(str(exc), 4000)


@router.post("/sources/preview", summary="解析并生成可审阅的知识源片段预览（尚未启用）")
def preview_knowledge_source(
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return success_response(data=knowledge.preview_source(db, current_user, payload or {}))
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, (PermissionError, LookupError, knowledge.KnowledgeError, ValueError)):
            return _knowledge_error(exc)
        raise


@router.get("/sources/{source_id}", summary="读取知识源版本与完整片段预览")
def get_knowledge_source(source_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    try:
        return success_response(data=knowledge.get_source_detail(db, current_user, source_id))
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, (PermissionError, LookupError)):
            return _knowledge_error(exc)
        raise


@router.get("/docs/{doc_id}/sources", summary="某知识文档的全部来源版本与摘要")
def list_knowledge_sources(doc_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    try:
        return success_response(data=knowledge.list_sources(db, current_user, doc_id))
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, (PermissionError, LookupError)):
            return _knowledge_error(exc)
        raise


@router.post("/sources/{source_id}/enable", summary="确认启用知识源：启用后才进入检索")
def enable_knowledge_source(source_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    try:
        return success_response(data=knowledge.enable_source(db, current_user, source_id, True))
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, (PermissionError, LookupError, knowledge.KnowledgeError, ValueError)):
            return _knowledge_error(exc)
        raise


@router.post("/sources/{source_id}/disable", summary="停用知识源：停用后不再被召回")
def disable_knowledge_source(source_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    try:
        return success_response(data=knowledge.enable_source(db, current_user, source_id, False))
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, (PermissionError, LookupError, knowledge.KnowledgeError, ValueError)):
            return _knowledge_error(exc)
        raise


@router.post("/sources/{source_id}/rebuild", summary="重新切分并重建该知识源片段")
def rebuild_knowledge_source(source_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    try:
        return success_response(data=knowledge.rebuild_source(db, current_user, source_id))
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, (PermissionError, LookupError, knowledge.KnowledgeError, ValueError)):
            return _knowledge_error(exc)
        raise


@router.get("/chunks/{chunk_id}", summary="读取引用片段全文、页码/段号与原文档信息")
def get_knowledge_chunk(chunk_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    try:
        return success_response(data=knowledge.chunk_detail(db, current_user, chunk_id))
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, (PermissionError, LookupError)):
            return _knowledge_error(exc)
        raise


@router.post("/retrieval-test", summary="检索测试（仅启用资料；可指定预览中的 sourceId 做入库前测试）")
def test_knowledge_retrieval(
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        q = str(payload.get("query") or "")
        lim = payload.get("limit") or 5
        doc_id = payload.get("docId")
        source_id = payload.get("sourceId")
        if doc_id is not None:
            doc_id = int(doc_id)
        if source_id is not None:
            source_id = int(source_id)
        out = knowledge.search_chunks(db, current_user, q, limit=int(lim), doc_id=doc_id, source_id=source_id)
        return success_response(data=out)
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, (PermissionError, LookupError, knowledge.KnowledgeError, ValueError)):
            return _knowledge_error(exc)
        raise


@router.get("/retrieval-logs", summary="当前账号的检索测试历史与今日用量")
def list_knowledge_retrieval_logs(
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = db.query(AiKnowledgeRetrievalLog).filter(AiKnowledgeRetrievalLog.user_id == current_user.id).order_by(AiKnowledgeRetrievalLog.id.desc()).limit(limit).all()
    items = [{"id": r.id, "docId": r.doc_id, "sourceId": r.source_id, "query": r.query, "hitCount": r.hit_count, "durationMs": r.duration_ms, "createdAt": r.created_at.isoformat() if r.created_at else None} for r in rows]
    used = knowledge._history_count(db, int(current_user.id))
    return success_response(data={"items": items, "usedToday": used, "limit": knowledge.DAILY_RETRIEVAL_CAP})
