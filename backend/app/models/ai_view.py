"""Per-user display preferences for AI-related pages (server persisted)."""

from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, Integer, String, UniqueConstraint

from app.models.base import Base


class AiViewPreference(Base):
    """A user's whitelisted display settings for one AI view, plus short chat history."""

    __tablename__ = "ai_view_preference"
    __table_args__ = (
        UniqueConstraint("user_id", "page", name="uq_ai_view_preference_user_page"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    page = Column(String(40), nullable=False, default="report_reader")
    prefs = Column(JSON, nullable=False, default=dict)
    history = Column(JSON, nullable=False, default=list)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)
