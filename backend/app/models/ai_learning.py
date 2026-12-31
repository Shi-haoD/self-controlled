"""Per-user learning progress and quiz attempts for R9 (server persisted, never localStorage)."""
from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from app.models.base import Base


class AiLearningProgress(Base):
    __tablename__ = "ai_learning_progress"
    __table_args__ = (UniqueConstraint("user_id", "lesson_id", name="uq_ai_learning_user_lesson"),)
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    lesson_id = Column(String(120), nullable=False, index=True)
    status = Column(String(20), default="in_progress")
    note = Column(Text, default="")
    favorite = Column(Boolean, default=False)
    quiz_best = Column(Float, nullable=True)
    quiz_attempts = Column(Integer, default=0)
    last_viewed_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiLearningQuizAttempt(Base):
    __tablename__ = "ai_learning_quiz_attempt"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    lesson_id = Column(String(120), nullable=False, index=True)
    answers_json = Column(JSON, default=list)
    result_json = Column(JSON, default=list)
    score = Column(Float, default=0.0)
    total = Column(Integer, default=0)
    passed = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.now)


class AiLearningRevision(Base):
    """Immutable snapshots of learn documents and course lessons (AI updates + rollback source)."""
    __tablename__ = "ai_learning_revision"
    __table_args__ = (UniqueConstraint("target_type", "target_id", "version", name="uq_ai_learning_revision_version"),)
    id = Column(Integer, primary_key=True, index=True)
    target_type = Column(String(20), nullable=False, index=True)  # doc | lesson
    target_id = Column(String(120), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    title = Column(String(300), default="")
    summary = Column(Text, default="")
    content = Column(Text, default="")
    tags = Column(String(500), default="")
    category = Column(String(100), default="")
    sources_json = Column(JSON, default=list)
    change_summary = Column(String(500), default="")
    generated_by = Column(String(20), default="ai")  # seed | ai | rollback
    provider_name = Column(String(120), default="")
    model = Column(String(200), default="")
    preview_id = Column(String(80), default="")
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class AiModelBoardCheck(Base):
    """Recent web checks of the model board; never stores API keys or raw provider payloads."""
    __tablename__ = "ai_model_board_check"
    id = Column(Integer, primary_key=True, index=True)
    checked_at = Column(DateTime, default=datetime.now, index=True)
    requested_by = Column(Integer, nullable=True)
    provider_code = Column(String(60), default="")
    query = Column(String(500), default="")
    ok = Column(Boolean, default=False)
    result_count = Column(Integer, default=0)
    note = Column(String(500), default="")
    results_json = Column(JSON, default=list)
