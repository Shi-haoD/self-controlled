"""
AI 模块数据模型

表结构：
  ai_provider      服务商 / API Key（可多条，支持默认）
  ai_config        全局对话参数（单行，id=1）
  ai_conversation  会话
  ai_message       会话消息
  ai_usage         调用用量流水

说明：本模块的表由启动时 Base.metadata.create_all 自动创建，
      同时提供 sql/ai_tables.sql 作为等价的手工 DDL。
"""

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
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.models.base import Base


class AiProvider(Base):
    """AI 服务商 / API Key"""

    __tablename__ = "ai_provider"

    id = Column(Integer, primary_key=True, index=True, comment="主键")
    name = Column(String(100), nullable=False, unique=True, comment="名称，如 本地 Qwen")
    base_url = Column(
        String(255),
        nullable=False,
        default="http://127.0.0.1:11434",
        comment="服务地址，不带 /v1",
    )
    api_key = Column(Text, nullable=False, comment="API Key（接口返回时脱敏）")
    protocol = Column(String(20), default="openai", comment="协议：openai | anthropic")
    model = Column(String(100), nullable=False, default="qwen3-8b", comment="默认模型")
    enabled = Column(SmallInteger, default=1, comment="1启用 0停用")
    is_default = Column(SmallInteger, default=0, comment="1为默认服务商")
    remark = Column(String(255), comment="备注")
    models_json = Column(Text, comment="最近一次拉取到的可用模型列表 JSON")
    models_preset = Column(Text, comment="常用模型白名单（JSON 数组）")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(
        DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间"
    )


class AiConfig(Base):
    """全局对话参数（单行配置）"""

    __tablename__ = "ai_config"

    id = Column(Integer, primary_key=True, default=1, comment="固定为 1")
    system_prompt = Column(
        Text, default="你是一个乐于助人的助手。", comment="默认系统提示词"
    )
    model = Column(String(100), default="qwen3-8b", comment="默认模型")
    temperature = Column(Float, default=0.8)
    top_p = Column(Float, default=0.95)
    top_k = Column(Integer, default=40)
    min_p = Column(Float, default=0.05)
    repeat_penalty = Column(Float, default=1.1)
    repeat_last_n = Column(Integer, default=256)
    max_tokens = Column(Integer, default=512)
    stream = Column(Boolean, default=False, comment="默认是否流式输出")
    extra = Column(JSONB, comment="透传给上游的额外参数")
    update_time = Column(
        DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间"
    )


class AiConversation(Base):
    """AI 会话"""

    __tablename__ = "ai_conversation"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), index=True, comment="所属用户")
    title = Column(String(200), default="新对话", comment="会话标题")
    provider_id = Column(Integer, comment="使用的服务商")
    model = Column(String(100), comment="使用的模型")
    message_count = Column(Integer, default=0, comment="消息条数")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiMessage(Base):
    """AI 会话消息"""

    __tablename__ = "ai_message"

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(
        Integer, ForeignKey("ai_conversation.id"), index=True, nullable=False
    )
    user_id = Column(Integer, index=True)
    role = Column(String(20), nullable=False, comment="system/user/assistant")
    content = Column(Text, nullable=False)
    tokens = Column(Integer, default=0)
    latency_ms = Column(Integer, default=0)
    create_time = Column(DateTime, default=datetime.now, index=True)


class AiUsage(Base):
    """AI 调用用量流水（用于统计看板）"""

    __tablename__ = "ai_usage"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, index=True)
    provider_id = Column(Integer, index=True)
    provider_name = Column(String(100))
    model = Column(String(100))
    scene = Column(String(30), default="chat", comment="chat/test")
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    latency_ms = Column(Integer, default=0)
    status = Column(String(20), default="success", comment="success/error")
    error_msg = Column(String(500))
    create_time = Column(DateTime, default=datetime.now, index=True)


class AiApiKey(Base):
    """API Key 管理（加密存储，按 scope 区分公共/私有）"""

    __tablename__ = "ai_api_key"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, comment="名称")
    provider = Column(String(50), default="openai", comment="协议：openai|anthropic")
    base_url = Column(String(255), comment="服务地址")
    site_url = Column(String(255), comment="官网/申请地址")
    models_json = Column(Text, comment="最近一次拉到的模型列表 JSON")
    key_encrypted = Column(Text, nullable=False, comment="加密后的 key")
    key_mask = Column(String(60), comment="脱敏展示")
    scope = Column(String(20), default="public", index=True, comment="public|private")
    owner_id = Column(Integer, index=True, comment="私有 key 的归属用户")
    owner_name = Column(String(50))
    enabled = Column(SmallInteger, default=1)
    last_test_at = Column(DateTime)
    last_test_ok = Column(SmallInteger, comment="1通过 0失败")
    last_test_msg = Column(String(255))
    remark = Column(String(255))
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiKeyAudit(Base):
    """API Key 操作审计"""

    __tablename__ = "ai_key_audit"

    id = Column(Integer, primary_key=True, index=True)
    key_id = Column(Integer, index=True)
    key_name = Column(String(100))
    action = Column(String(30), comment="create|update|delete|test|toggle")
    operator = Column(String(50))
    detail = Column(String(255))
    create_time = Column(DateTime, default=datetime.now)


class AiRun(Base):
    """一次 Agent 工具调用运行（流式 SSE 的一次 run）。"""

    __tablename__ = "ai_run"
    __table_args__ = (
        # 每个用户同时只能有一个 running 的 agent run；数据库层再做一次并发兜底。
        Index(
            "uq_ai_run_running_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'running'"),
            sqlite_where=text("status = 'running'"),
        ),
    )

    id = Column(Integer, primary_key=True, index=True, comment="运行ID（公开的 runId）")
    conversation_id = Column(
        Integer, ForeignKey("ai_conversation.id"), nullable=False, index=True, comment="会话ID"
    )
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True, comment="用户ID")
    assistant_message_id = Column(
        Integer, ForeignKey("ai_message.id"), nullable=True, index=True, comment="最终 assistant 消息ID"
    )
    mode = Column(String(20), nullable=False, default="agent", comment="chat|agent")
    status = Column(
        String(20),
        nullable=False,
        default="running",
        comment="running/success/error/cancelled",
    )
    model = Column(String(100), comment="使用的模型")
    create_time = Column(DateTime, default=datetime.now)
    finish_time = Column(DateTime, nullable=True)
    error = Column(Text, comment="失败/取消原因")


class AiRunStep(Base):
    """Agent run 中一次工具调用（开始即写入，完成后回填结果）。"""

    __tablename__ = "ai_run_step"
    __table_args__ = (Index("ix_ai_run_step_run_seq", "run_id", "seq"),)

    id = Column(Integer, primary_key=True, index=True, comment="步骤ID（公开的 stepId）")
    run_id = Column(Integer, ForeignKey("ai_run.id"), nullable=False, index=True, comment="所属 run")
    name = Column(String(64), nullable=False, comment="工具名")
    title = Column(String(200), comment="工具标题")
    args = Column(
        JSON().with_variant(JSONB, "postgresql"), comment="参数 JSON"
    )
    result = Column(Text, comment="工具结果文本（可能被截断）")
    ok = Column(Boolean, nullable=False, default=False)
    error = Column(Text, comment="失败原因")
    duration_ms = Column(Integer, default=0)
    seq = Column(Integer, default=0, comment="本次 run 内的递增序号")
    create_time = Column(DateTime, default=datetime.now)
