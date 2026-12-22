"""Frozen prompt-preview snapshots used by the send gate (R3)."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.models.ai import AiPromptPreview


PREVIEW_TTL_SECONDS = 1800


class PreviewError(Exception):
    """A preview cannot be consumed; code is the public business code."""

    def __init__(self, message: str, code: int = 4009):
        super().__init__(message)
        self.message = message
        self.code = code


def preview_hash(snapshot: Dict[str, Any]) -> str:
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def create_preview(
    db: Session,
    user,
    mode: str,
    snapshot: Dict[str, Any],
    view: Dict[str, Any] | None = None,
    *,
    preview_id: str | None = None,
    ttl_seconds: int | None = None,
) -> Dict[str, Any]:
    now = datetime.now()
    if ttl_seconds is None:
        ttl = int(os.environ.get("SC_AI_PROMPT_PREVIEW_TTL_SECONDS", str(PREVIEW_TTL_SECONDS)) or PREVIEW_TTL_SECONDS)
        ttl = max(60, min(ttl, 86400))
    else:
        ttl = max(30, min(int(ttl_seconds), 86400))
    expires = now + timedelta(seconds=ttl)
    digest = preview_hash(snapshot)
    preview_id = preview_id or uuid.uuid4().hex[:24]
    # Opportunistic cleanup keeps the table bounded without deleting live previews.
    db.query(AiPromptPreview).filter(AiPromptPreview.expires_at < now - timedelta(hours=6)).delete(synchronize_session=False)
    row = AiPromptPreview(
        preview_id=preview_id,
        user_id=user.id,
        mode=mode,
        preview_hash=digest,
        snapshot=snapshot,
        expires_at=expires,
    )
    db.add(row)
    db.commit()
    result = {
        "previewId": preview_id,
        "previewHash": digest,
        "mode": mode,
        "createdAt": now.strftime("%Y-%m-%d %H:%M:%S"),
        "createdAtEpoch": int(now.timestamp()),
        "expiresAt": expires.strftime("%Y-%m-%d %H:%M:%S"),
        "expiresAtEpoch": int(expires.timestamp()),
        "ttlSeconds": ttl,
    }
    if view:
        result.update(view)
    return result


def validate_preview(db: Session, user, preview_id: str, digest: str, mode: str | None = None):
    """Validate a preview without consuming it; return the ORM row."""
    preview_id = str(preview_id or "").strip()
    digest = str(digest or "").strip()
    if not preview_id or not digest:
        raise PreviewError("请先查看并确认本次将发送的提示词", 4020)
    now = datetime.now()
    row = db.query(AiPromptPreview).filter(AiPromptPreview.preview_id == preview_id).first()
    if row is None:
        raise PreviewError("提示词预览不存在，请重新查看并确认", 4004)
    if int(row.user_id or 0) != int(user.id):
        raise PreviewError("无权使用他人的提示词预览，请重新查看并确认", 4030)
    if row.expires_at <= now:
        raise PreviewError("提示词预览已过期，请重新查看并确认", 4004)
    if row.used_at is not None:
        raise PreviewError("本次提示词预览已发送过，请重新查看并确认", 4009)
    if mode is not None and str(row.mode or "") != str(mode or ""):
        raise PreviewError("预览的对话模式不一致，请重新查看并确认", 4009)
    if str(row.preview_hash or "") != digest:
        raise PreviewError("提示词已发生变化，旧确认无效，请重新查看并确认", 4009)
    return row


def consume_preview(db: Session, user, preview_id: str, digest: str, mode: str) -> Dict[str, Any]:
    """Atomically claim a preview exactly once; never let another user or a stale hash send."""
    row = validate_preview(db, user, preview_id, digest, mode)
    now = datetime.now()
    updated = (
        db.query(AiPromptPreview)
        .filter(
            AiPromptPreview.id == row.id,
            AiPromptPreview.used_at.is_(None),
            AiPromptPreview.expires_at > now,
            AiPromptPreview.preview_hash == digest,
            AiPromptPreview.user_id == user.id,
        )
        .update({"used_at": now}, synchronize_session=False)
    )
    if int(updated or 0) != 1:
        db.rollback()
        raise PreviewError("提示词预览已被使用或已失效，请重新查看并确认", 4009)
    db.commit()
    return dict(row.snapshot or {})