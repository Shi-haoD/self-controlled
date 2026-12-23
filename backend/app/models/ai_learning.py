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
