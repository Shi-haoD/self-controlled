"""Self ↔ Octop MCP / skill-package integration state."""

from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Integer, JSON, String, Text, UniqueConstraint

from app.models.base import Base


class AiMcpIntegrationToken(Base):
    """A single, rotatable, hashed machine credential scoped to the read-only MCP endpoint."""

    __tablename__ = "ai_mcp_integration_token"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(80), nullable=False, unique=True, default="octop")
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    token_hint = Column(String(24), nullable=False, default="")
    token_cipher = Column(Text, nullable=False, default="")
    user_id = Column(Integer, nullable=False)
    scopes = Column(JSON, nullable=False, default=list)
    enabled = Column(Boolean, nullable=False, default=True)
    last_used_at = Column(DateTime)
    revoked_at = Column(DateTime)
    created_by = Column(Integer)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiOctopLink(Base):
    """Ledger row for one Octop-side resource owned by Self Controlled sync."""

    __tablename__ = "ai_octop_link"
    __table_args__ = (UniqueConstraint("kind", "local_key", name="uq_ai_octop_link_kind_local"),)

    id = Column(Integer, primary_key=True, index=True)
    kind = Column(String(40), nullable=False)
    local_key = Column(String(180), nullable=False)
    remote_id = Column(String(100))
    remote_name = Column(String(240))
    local_hash = Column(String(64))
    status = Column(String(24), nullable=False, default="pending")
    error = Column(Text)
    details = Column(JSON, nullable=False, default=dict)
    last_synced_at = Column(DateTime)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiOctopSyncState(Base):
    """Singleton state of the last Octop synchronization attempt."""

    __tablename__ = "ai_octop_sync_state"

    id = Column(Integer, primary_key=True)
    status = Column(String(24), nullable=False, default="never")
    message = Column(Text, nullable=False, default="")
    last_attempt_at = Column(DateTime)
    last_success_at = Column(DateTime)
    summary = Column(JSON, nullable=False, default=dict)
    connector_verification = Column(JSON, nullable=False, default=dict)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)

