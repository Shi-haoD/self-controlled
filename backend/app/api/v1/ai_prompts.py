"""统一提示词中心 API：目录、编辑/审计、个人补充与发送前确认开关。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.perms import require_perm
from app.services import ai_prompt_registry as reg
from app.utils.response import fail_response, success_response

router = APIRouter()


def _error(exc: Exception) -> dict:
    if isinstance(exc, KeyError):
        return fail_response("提示词不存在", 4004)
    if isinstance(exc, PermissionError):
        return fail_response(str(exc), 4030)
    return fail_response(str(exc), 4000)


@router.get("/prompts")
def list_prompts(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return success_response(data=reg.list_prompt_payloads(db))


@router.get("/prompts/{key}")
def get_prompt(key: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        return success_response(data=reg.prompt_payload(db, key))
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@router.get("/prompts/{key}/revisions")
def get_prompt_revisions(key: str, limit: int = 50, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        return success_response(data=reg.list_revisions(db, key, limit))
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@router.put("/prompts/{key}")
def update_prompt(key: str, body: dict, db: Session = Depends(get_db), user=Depends(require_perm("report.prompt.update"))):
    try:
        return success_response(data=reg.save_prompt(db, key, body.get("content"), user))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _error(exc)


@router.post("/prompts/{key}/reset")
def reset_prompt(key: str, db: Session = Depends(get_db), user=Depends(require_perm("report.prompt.update"))):
    try:
        return success_response(data=reg.reset_prompt(db, key, user))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _error(exc)


@router.post("/prompts/{key}/rollback")
def rollback_prompt(key: str, body: dict, db: Session = Depends(get_db), user=Depends(require_perm("report.prompt.update"))):
    try:
        rid = int(body.get("revisionId"))
        return success_response(data=reg.rollback_prompt(db, key, rid, user))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _error(exc)


@router.get("/prompt-preferences/me")
def get_prompt_preferences(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return success_response(data=reg.preference_payload(db, user))


@router.put("/prompt-preferences/me")
def update_prompt_preferences(body: dict, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        return success_response(data=reg.save_preference(db, user, body or {}))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _error(exc)
