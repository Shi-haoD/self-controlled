"""Self-owned knowledge source versions, chunks and retrieval audit for R9."""
from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from app.models.base import Base


class AiKnowledgeSource(Base):
    __tablename__ = "ai_knowledge_source"
    id = Column(Integer, primary_key=True, index=True)
    doc_id = Column(Integer, ForeignKey("ai_knowledge_doc.id"), nullable=False, index=True)
    owner_id = Column(Integer, nullable=True, index=True)
    kind = Column(String(20), default="text", nullable=False)
    format = Column(String(20), default="md", nullable=False)
    title = Column(String(200), default="")
    file_name = Column(String(255), default="")
    source_url = Column(String(2048), default="")
    mime = Column(String(120), default="")
    fetched_at = Column(DateTime, nullable=True)
    parse_status = Column(String(20), default="indexed", index=True)
    parse_error = Column(Text, default="")
    notice = Column(Text, default="")
    content_hash = Column(String(64), default="")
    char_count = Column(Integer, default=0)
    chunk_count = Column(Integer, default=0)
    version = Column(Integer, default=1)
    truncated = Column(Boolean, default=False)
    enabled = Column(Boolean, default=False, index=True)
    meta_json = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiKnowledgeChunk(Base):
    __tablename__ = "ai_knowledge_chunk"
    __table_args__ = (UniqueConstraint("source_id", "chunk_index", name="uq_ai_knowledge_source_chunk"),)
    id = Column(Integer, primary_key=True, index=True)
    source_id = Column(Integer, ForeignKey("ai_knowledge_source.id"), nullable=False, index=True)
    doc_id = Column(Integer, ForeignKey("ai_knowledge_doc.id"), nullable=False, index=True)
    chunk_index = Column(Integer, default=0, nullable=False)
    page = Column(Integer, nullable=True)
    line_start = Column(Integer, nullable=True)
    line_end = Column(Integer, nullable=True)
    heading = Column(String(200), default="")
    text = Column(Text, default="")
    char_count = Column(Integer, default=0)
    token_estimate = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.now)


class AiKnowledgeRetrievalLog(Base):
    __tablename__ = "ai_knowledge_retrieval_log"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    doc_id = Column(Integer, nullable=True, index=True)
    source_id = Column(Integer, nullable=True, index=True)
    query = Column(String(500), default="")
    hit_count = Column(Integer, default=0)
    duration_ms = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.now, index=True)
