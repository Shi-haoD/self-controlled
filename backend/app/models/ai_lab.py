"""Self-owned persistence for the admin-only local AI Lab (R8)."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from app.models.base import Base


class AiLabGatewaySnapshot(Base):
    __tablename__ = "ai_lab_gateway_snapshot"
    id = Column(Integer, primary_key=True, default=1)
    online = Column(Boolean, default=False)
    state = Column(String(30), default="unknown")
    reason = Column(Text, default="")
    snapshot_json = Column(JSON, default=dict)
    schema_json = Column(JSON, default=dict)
    last_attempt_at = Column(DateTime, nullable=True)
    last_online_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiLabPreset(Base):
    __tablename__ = "ai_lab_preset"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    description = Column(String(500), default="")
    model = Column(String(200), default="")
    system_prompt = Column(Text, default="")
    prompt_template = Column(Text, default="")
    params_json = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiLabRun(Base):
    __tablename__ = "ai_lab_run"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    mode = Column(String(20), default="single")
    group_key = Column(String(40), index=True)
    label = Column(String(120), default="")
    preset_id = Column(Integer, nullable=True)
    model = Column(String(200), default="")
    system_prompt = Column(Text, default="")
    user_prompt = Column(Text, default="")
    params_json = Column(JSON, default=dict)
    request_json = Column(JSON, default=dict)
    status = Column(String(20), default="queued", index=True)
    finish_reason = Column(String(80), default="")
    answer = Column(Text, default="")
    reasoning = Column(Text, default="")
    usage_json = Column(JSON, default=dict)
    latency_ms = Column(Integer, default=0)
    ttft_ms = Column(Integer, nullable=True)
    tokens_per_sec = Column(Float, nullable=True)
    error = Column(Text, default="")
    error_type = Column(String(40), default="")
    cancel_requested = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.now, index=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)


class AiLabComparison(Base):
    __tablename__ = "ai_lab_comparison"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    group_key = Column(String(40), unique=True, nullable=False, index=True)
    name = Column(String(200), default="")
    model = Column(String(200), default="")
    prompt = Column(Text, default="")
    system_prompt = Column(Text, default="")
    status = Column(String(20), default="queued", index=True)
    winner_run_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.now, index=True)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiLabDataset(Base):
    __tablename__ = "ai_lab_dataset"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    description = Column(String(500), default="")
    format = Column(String(20), default="txt")
    latest_version = Column(Integer, default=1)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiLabDatasetVersion(Base):
    __tablename__ = "ai_lab_dataset_version"
    __table_args__ = (UniqueConstraint("dataset_id", "version", name="uq_ai_lab_dataset_version"),)
    id = Column(Integer, primary_key=True, index=True)
    dataset_id = Column(Integer, ForeignKey("ai_lab_dataset.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    status = Column(String(20), default="valid")
    item_count = Column(Integer, default=0)
    total_chars = Column(Integer, default=0)
    token_estimate = Column(Integer, default=0)
    warnings_json = Column(JSON, default=list)
    stats_json = Column(JSON, default=dict)
    items_json = Column(JSON, default=list)
    content_hash = Column(String(64), default="")
    created_at = Column(DateTime, default=datetime.now)


class AiLabTrainingRecipe(Base):
    __tablename__ = "ai_lab_training_recipe"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    base_model = Column(String(200), default="")
    method = Column(String(20), default="lora")
    dataset_id = Column(Integer, ForeignKey("ai_lab_dataset.id"), nullable=True)
    dataset_version = Column(Integer, nullable=True)
    params_json = Column(JSON, default=dict)
    status = Column(String(20), default="draft")
    notes = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiLabTrainingJob(Base):
    __tablename__ = "ai_lab_training_job"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    recipe_id = Column(Integer, ForeignKey("ai_lab_training_recipe.id"), nullable=False, index=True)
    dataset_id = Column(Integer, nullable=True)
    dataset_version = Column(Integer, nullable=True)
    status = Column(String(20), default="draft", index=True)
    attempts = Column(Integer, default=0)
    blocked_reason = Column(Text, default="")
    error = Column(Text, default="")
    logs_json = Column(JSON, default=list)
    metrics_json = Column(JSON, default=dict)
    progress_json = Column(JSON, default=dict)
    checkpoint_path = Column(String(500), default="")
    checkpoint_sha256 = Column(String(64), default="")
    cancel_requested = Column(Boolean, default=False)
    lease_expires_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiLabAdapter(Base):
    __tablename__ = "ai_lab_adapter"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    training_job_id = Column(Integer, ForeignKey("ai_lab_training_job.id"), nullable=True)
    base_model = Column(String(200), default="")
    status = Column(String(20), default="candidate")
    checkpoint_path = Column(String(500), default="")
    checkpoint_sha256 = Column(String(64), default="")
    metrics_json = Column(JSON, default=dict)
    is_active = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.now)
    published_at = Column(DateTime, nullable=True)
    rolled_back_at = Column(DateTime, nullable=True)
