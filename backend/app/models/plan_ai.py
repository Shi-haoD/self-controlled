"""R11 annual-plan AI drafts: immutable before snapshots and one-click undo."""

from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, Text

from app.models.base import Base


class PlanAiDraft(Base):
    __tablename__ = "plan_ai_draft"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    kind = Column(String(20), nullable=False, default="generate", comment="generate|advice")
    year = Column(Integer, nullable=False, index=True)
    source_year = Column(Integer, nullable=True)
    provider_id = Column(Integer, nullable=True)
    provider_name = Column(String(100), nullable=True)
    model = Column(String(100), nullable=True)
    status = Column(String(20), nullable=False, default="draft", index=True)
    # Full proposed normalised items (including per-item action/reason/changes).
    items_json = Column(JSON, nullable=True)
    before_json = Column(JSON, nullable=True)
    applied_json = Column(JSON, nullable=True)
    digest_json = Column(JSON, nullable=True)
    warnings_json = Column(JSON, nullable=True)
    prompt_chars = Column(Integer, nullable=True)
    raw_excerpt = Column(Text, nullable=True)
    usage_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    applied_at = Column(DateTime, nullable=True)
    undone_at = Column(DateTime, nullable=True)
