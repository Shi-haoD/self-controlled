"""Project document intake: project-scoped connection keys, inbox, document versions and info revisions."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from app.models.base import Base


class ProjectDocSetting(Base):
    __tablename__ = "project_doc_setting"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, nullable=False, unique=True, index=True)
    allowed_extensions = Column(JSON, nullable=False, default=list)
    required_doc_types = Column(JSON, nullable=False, default=list)
    required_info_fields = Column(JSON, nullable=False, default=list)
    max_file_bytes = Column(Integer, nullable=False, default=8 * 1024 * 1024)
    updated_by = Column(Integer)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ProjectDeliveryLink(Base):
    __tablename__ = "project_delivery_link"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_project_delivery_link_name"),)

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    token_hint = Column(String(32), nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    created_by = Column(Integer, nullable=False)
    created_by_name = Column(String(80))
    last_used_at = Column(DateTime)
    revoked_at = Column(DateTime)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ProjectIntake(Base):
    __tablename__ = "project_intake"
    __table_args__ = (
        UniqueConstraint("link_id", "client_request_id", name="uq_project_intake_client_request"),
    )

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, nullable=False, index=True)
    link_id = Column(Integer, nullable=False, index=True)
    kind = Column(String(24), nullable=False)  # document | info
    status = Column(String(24), nullable=False, default="pending", index=True)
    title = Column(String(240), nullable=False)
    summary = Column(Text)
    client_request_id = Column(String(160))
    payload = Column(JSON, nullable=False)
    decision_note = Column(Text)
    decided_by = Column(Integer)
    decided_at = Column(DateTime)
    result_document_id = Column(Integer)
    result_version_id = Column(Integer)
    result_revision_id = Column(Integer)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ProjectDocument(Base):
    __tablename__ = "project_document"
    __table_args__ = (
        UniqueConstraint("project_id", "title", "doc_type", name="uq_project_document_title_type"),
    )

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, nullable=False, index=True)
    title = Column(String(240), nullable=False)
    doc_type = Column(String(80), nullable=False)
    current_version = Column(Integer, nullable=False, default=0)
    created_by = Column(Integer)
    updated_by = Column(Integer)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ProjectDocumentVersion(Base):
    __tablename__ = "project_document_version"
    __table_args__ = (
        UniqueConstraint("document_id", "version_no", name="uq_project_document_version_no"),
        UniqueConstraint("intake_id", name="uq_project_document_version_intake"),
    )

    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, nullable=False, index=True)
    version_no = Column(Integer, nullable=False)
    filename = Column(String(255), nullable=False)
    stored_name = Column(String(255), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    mime = Column(String(160))
    content_text = Column(Text)
    change_note = Column(Text)
    source_link_id = Column(Integer)
    intake_id = Column(Integer, index=True)
    created_by = Column(Integer)
    create_time = Column(DateTime, default=datetime.now)


class ProjectInfoRevision(Base):
    __tablename__ = "project_info_revision"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, nullable=False, index=True)
    intake_id = Column(Integer, unique=True)
    changes = Column(JSON, nullable=False)
    before = Column(JSON, nullable=False)
    after = Column(JSON, nullable=False)
    # Raw values alone are insufficient for fallback fields (info.online_url etc.).
    # Keep the visible values too so stale proposals/rollbacks cannot mask newer edits.
    before_effective = Column(JSON)
    after_effective = Column(JSON)
    status = Column(String(24), nullable=False, default="applied")
    created_by = Column(Integer)
    create_time = Column(DateTime, default=datetime.now)
    rolled_back_by = Column(Integer)
    rolled_back_at = Column(DateTime)
