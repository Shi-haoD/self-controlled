"""Personal display preferences for AI pages: frozen intent preview, confirm and save."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.services import ai_prompt_preview as preview
from app.services import ai_view_preferences as prefs
from app.utils.response import fail_response, success_response

router = APIRouter()


def _error(exc: Exception) -> dict:
    if isinstance(exc, preview.PreviewError):
        return fail_response(message=str(exc), code=getattr(exc, "code", 4009) or 4009)
    return fail_response(message=str(exc), code=4000)


@router.get("/view-preferences", summary="我的 AI 页面展示偏好（报告阅读页）")
def get_view_preferences(page: str = Query(prefs.PAGE_REPORT_READER), db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        return success_response(data=prefs.state_for(db, user, page))
    except ValueError as exc:
        return _error(exc)


@router.put("/view-preferences", summary="保存我的页面展示偏好（仅白名单字段）")
def put_view_preferences(body: dict, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        return success_response(data=prefs.save_preference(db, user, str((body or {}).get("page") or prefs.PAGE_REPORT_READER), (body or {}).get("prefs") or {}))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _error(exc)


@router.post("/view-preferences/preview", summary="冻结翻译展示需求的提示词（尚未调用模型）")
def preview_view_interpretation(body: dict, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        return success_response(data=prefs.create_interpret_preview(db, user, str((body or {}).get("page") or prefs.PAGE_REPORT_READER), str((body or {}).get("instruction") or "")))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _error(exc)


@router.post("/view-preferences/confirm", summary="确认后一次性翻译展示需求并保存偏好")
async def confirm_view_interpretation(body: dict, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        return success_response(data=await prefs.interpret_preview(db, user, str((body or {}).get("page") or prefs.PAGE_REPORT_READER), str((body or {}).get("previewId") or ""), str((body or {}).get("previewHash") or "")), message="展示偏好已更新")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _error(exc)
