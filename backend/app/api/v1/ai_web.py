"""AI 联网研究管理 API：总开关与搜索服务配置，仅管理员可用。"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.perms import is_superuser
from app.models.user import User
from app.services import ai_web_research
from app.utils.response import fail_response, success_response

router = APIRouter()


class WebConfigUpdate(BaseModel):
    enabled: StrictBool


class WebProviderUpdate(BaseModel):
    enabled: Optional[StrictBool] = None
    apiKey: Optional[str] = None
    clearApiKey: Optional[StrictBool] = None
    options: Optional[Dict[str, Any]] = None


class WebProviderTest(BaseModel):
    query: Optional[str] = Field(default=None, max_length=300)


def _require_admin(db: Session, current_user: User) -> None:
    if not is_superuser(current_user, db):
        raise HTTPException(status_code=403, detail="仅管理员可配置联网检索")


@router.get("/web/config")
def get_web_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_admin(db, current_user)
    return success_response(ai_web_research.get_config(db))


@router.put("/web/config")
def update_web_config(
    body: WebConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_admin(db, current_user)
    try:
        data = ai_web_research.set_web_enabled(db, body.enabled, current_user)
    except ValueError as exc:
        return fail_response(str(exc), code=4000)
    return success_response(data)


@router.put("/web/providers/{code}")
def update_web_provider(
    code: str,
    body: WebProviderUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_admin(db, current_user)
    payload = body.model_dump(exclude_unset=True)
    try:
        data = ai_web_research.update_provider(db, code, payload, current_user)
    except ValueError as exc:
        return fail_response(str(exc), code=4000)
    return success_response(data)


@router.post("/web/providers/{code}/test")
def test_web_provider(
    code: str,
    body: Optional[WebProviderTest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_admin(db, current_user)
    query = body.query if body is not None else None
    try:
        data = ai_web_research.test_provider(db, code, query, current_user)
    except ValueError as exc:
        return fail_response(str(exc), code=4000)
    return success_response(data)
