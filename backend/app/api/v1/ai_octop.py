"""Admin API for the Self Controlled ↔ Octop MCP and skill-package integration."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import is_superuser
from app.models.user import User
from app.services import ai_octop_sync
from app.utils.response import fail_response, success_response

router = APIRouter()


@router.get("/octop-sync", summary="Self → Octop MCP 与技能同步状态（管理员）")
def get_octop_sync_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not is_superuser(current_user, db):
        return fail_response(message="仅管理员可以查看 Octop 同步状态", code=4003)
    return success_response(data=ai_octop_sync.sync_status(db, current_user))


@router.post("/octop-sync/run", summary="立即同步技能、技能包与 MCP 到 Octop（管理员）")
def run_octop_sync(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not is_superuser(current_user, db):
        return fail_response(message="仅管理员可以执行 Octop 同步", code=4003)
    try:
        data = ai_octop_sync.run_sync(db, current_user)
    except ai_octop_sync.OctopSyncError as exc:
        return fail_response(message=str(exc), code=5002)
    return success_response(data=data, message="Synced to Octop")

