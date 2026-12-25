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
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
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
    engine = Column(String(30), nullable=True, default="legacy", comment="Agent 内核：legacy|octop-harness")
    engine_version = Column(String(40), nullable=True, comment="Agent 内核版本（octop-harness 锁定版本）")
    trace_id = Column(String(64), nullable=True, comment="运行 traceId（内核链路追踪）")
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


class AiRunEvent(Base):
    """运行级 append-only 事件流（R6）。

    seq 在同一 run 内严格递增；模型轮次、工具调用、审批/提问与终态都写这里。
    ``AiRunStep`` 只保留为兼容旧接口的投影，不再作为新运行的唯一过程来源。
    """

    __tablename__ = "ai_run_event"
    __table_args__ = (
        UniqueConstraint("run_id", "seq", name="uq_ai_run_event_run_seq"),
        UniqueConstraint("run_id", "dedupe_key", name="uq_ai_run_event_run_dedupe"),
        Index("ix_ai_run_event_run_time", "run_id", "event_time"),
    )

    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, ForeignKey("ai_run.id"), nullable=False, index=True)
    seq = Column(Integer, nullable=False, comment="同一 run 内递增序号")
    event_type = Column(String(64), nullable=False, index=True)
    phase = Column(String(32), nullable=True)
    round_no = Column(Integer, nullable=True, comment="模型轮次（1-based）")
    attempt = Column(Integer, nullable=True)
    tool_call_id = Column(String(80), nullable=True)
    step_id = Column(Integer, nullable=True)
    status = Column(String(32), nullable=True)
    title = Column(String(256), nullable=True)
    detail = Column(Text, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    payload = Column(JSON().with_variant(JSONB, "postgresql"), nullable=True)
    dedupe_key = Column(String(120), nullable=True)
    event_time = Column(DateTime, default=datetime.now, nullable=False)
    create_time = Column(DateTime, default=datetime.now, nullable=False)


# ---------------------------------------------------------------------------
# P1 / P2：技能、知识库、评测、审批与写入回滚、团队、定时任务
# ---------------------------------------------------------------------------
_AI_JSON = JSON().with_variant(JSONB, "postgresql")


class AiSkill(Base):
    __tablename__ = "ai_skill"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(80), nullable=False, unique=True, index=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, default="")
    instructions = Column(Text, default="")
    allowed_tools = Column(_AI_JSON, default=list)
    version = Column(Integer, default=1)
    enabled = Column(Boolean, default=True)
    builtin = Column(Boolean, default=False)
    owner_id = Column(Integer, ForeignKey("sys_user.id"), nullable=True, index=True)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiSkillVersion(Base):
    __tablename__ = "ai_skill_version"

    id = Column(Integer, primary_key=True, index=True)
    skill_id = Column(Integer, ForeignKey("ai_skill.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    title = Column(String(200))
    description = Column(Text)
    instructions = Column(Text)
    allowed_tools = Column(_AI_JSON, default=list)
    created_by = Column(Integer, nullable=True)
    create_time = Column(DateTime, default=datetime.now)


class AiSkillPackage(Base):
    """真实技能包：一组成员按 sort_order 排列，不允许嵌套包。"""

    __tablename__ = "ai_skill_package"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(80), nullable=False, unique=True, index=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, default="")
    version = Column(Integer, default=1)
    enabled = Column(Boolean, default=True)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiSkillPackageItem(Base):
    __tablename__ = "ai_skill_package_item"
    __table_args__ = (UniqueConstraint("package_id", "skill_id", name="uq_ai_skill_package_item"),)

    id = Column(Integer, primary_key=True, index=True)
    package_id = Column(Integer, ForeignKey("ai_skill_package.id"), nullable=False, index=True)
    skill_id = Column(Integer, ForeignKey("ai_skill.id"), nullable=False, index=True)
    sort_order = Column(Integer, default=0)
    create_time = Column(DateTime, default=datetime.now)


class AiExpertSkill(Base):
    """专家绑定的单个技能。与目录 default_skill_code 解耦，种子不会覆盖。"""

    __tablename__ = "ai_expert_skill"
    __table_args__ = (UniqueConstraint("expert_id", "skill_id", name="uq_ai_expert_skill"),)

    id = Column(Integer, primary_key=True, index=True)
    expert_id = Column(Integer, ForeignKey("ai_expert.id"), nullable=False, index=True)
    skill_id = Column(Integer, ForeignKey("ai_skill.id"), nullable=False, index=True)
    sort_order = Column(Integer, default=0)
    create_time = Column(DateTime, default=datetime.now)


class AiExpertSkillPackage(Base):
    __tablename__ = "ai_expert_skill_package"
    __table_args__ = (UniqueConstraint("expert_id", "package_id", name="uq_ai_expert_skill_package"),)

    id = Column(Integer, primary_key=True, index=True)
    expert_id = Column(Integer, ForeignKey("ai_expert.id"), nullable=False, index=True)
    package_id = Column(Integer, ForeignKey("ai_skill_package.id"), nullable=False, index=True)
    sort_order = Column(Integer, default=0)
    create_time = Column(DateTime, default=datetime.now)


class AiExpertSkillConfig(Base):
    """专家技能绑定版本。存在但没有绑定表示管理员已清空（必须报无可用技能）。"""

    __tablename__ = "ai_expert_skill_config"

    id = Column(Integer, primary_key=True, index=True)
    expert_id = Column(Integer, ForeignKey("ai_expert.id"), nullable=False, unique=True, index=True)
    version = Column(Integer, nullable=False, default=1)
    updated_by = Column(Integer, nullable=True)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiExpertSkillConfigRevision(Base):
    """绑定版本审计快照；每次 PUT 追加，不从快照里回写当前配置。"""

    __tablename__ = "ai_expert_skill_config_revision"
    __table_args__ = (UniqueConstraint("expert_id", "version", name="uq_ai_expert_skill_config_revision"),)

    id = Column(Integer, primary_key=True, index=True)
    expert_id = Column(Integer, ForeignKey("ai_expert.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    snapshot = Column(_AI_JSON, default=dict)
    changed_by = Column(Integer, nullable=True)
    create_time = Column(DateTime, default=datetime.now)


class AiRunSkillManifest(Base):
    """一次专家运行实际解析的有效技能/包/忽略原因与工具范围。"""

    __tablename__ = "ai_run_skill_manifest"

    id = Column(Integer, primary_key=True, index=True)
    run_id = Column(Integer, ForeignKey("ai_run.id"), unique=True, nullable=False, index=True)
    conversation_id = Column(Integer, nullable=True, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    expert_id = Column(Integer, nullable=True)
    expert_code = Column(String(80), nullable=True)
    binding_version = Column(Integer, nullable=True)
    selection_mode = Column(String(40), nullable=True)
    bound_skills = Column(_AI_JSON, default=list)
    bound_packages = Column(_AI_JSON, default=list)
    effective_skills = Column(_AI_JSON, default=list)
    ignored_skills = Column(_AI_JSON, default=list)
    ignored_packages = Column(_AI_JSON, default=list)
    allowed_tools = Column(_AI_JSON, default=list)
    create_time = Column(DateTime, default=datetime.now)


class AiKnowledgeDoc(Base):
    __tablename__ = "ai_knowledge_doc"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False)
    source = Column(String(255), default="")
    tags = Column(_AI_JSON, default=list)
    visibility = Column(String(20), default="private", index=True)
    owner_id = Column(Integer, nullable=True, index=True)
    role_id = Column(Integer, nullable=True, index=True)
    enabled = Column(Boolean, default=True)
    content = Column(Text, default="")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiEvalCase(Base):
    __tablename__ = "ai_eval_case"

    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, nullable=False, index=True)
    name = Column(String(200), nullable=False)
    prompt = Column(Text, nullable=False)
    expected_contains = Column(Text, nullable=True)
    required_tools = Column(_AI_JSON, default=list)
    model = Column(String(100), nullable=True)
    skill_id = Column(Integer, nullable=True)
    enabled = Column(Boolean, default=True)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiEvalAttempt(Base):
    __tablename__ = "ai_eval_attempt"

    id = Column(Integer, primary_key=True, index=True)
    case_id = Column(Integer, ForeignKey("ai_eval_case.id"), nullable=False, index=True)
    owner_id = Column(Integer, nullable=False, index=True)
    run_id = Column(Integer, nullable=True)
    conversation_id = Column(Integer, nullable=True)
    status = Column(String(20), default="error")
    passed = Column(Boolean, default=False)
    score = Column(Float, default=0.0)
    output = Column(Text, default="")
    detail = Column(_AI_JSON, default=dict)
    latency_ms = Column(Integer, default=0)
    create_time = Column(DateTime, default=datetime.now)


class AiApproval(Base):
    __tablename__ = "ai_approval"

    id = Column(Integer, primary_key=True, index=True)
    run_id = Column(Integer, ForeignKey("ai_run.id"), nullable=False, index=True)
    step_id = Column(Integer, ForeignKey("ai_run_step.id"), nullable=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    conversation_id = Column(Integer, nullable=True, index=True)
    tool_name = Column(String(64), nullable=False)
    args = Column(_AI_JSON, default=dict)
    summary = Column(String(500), default="")
    risk_level = Column(String(20), default="medium")
    status = Column(String(20), default="pending", index=True)
    decided_by = Column(Integer, nullable=True)
    decided_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)
    reason = Column(Text, nullable=True)
    result = Column(Text, nullable=True)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiWriteAction(Base):
    __tablename__ = "ai_write_action"

    id = Column(Integer, primary_key=True, index=True)
    approval_id = Column(Integer, ForeignKey("ai_approval.id"), nullable=False, unique=True)
    run_id = Column(Integer, nullable=True, index=True)
    user_id = Column(Integer, nullable=True)
    tool_name = Column(String(64), nullable=False)
    target_type = Column(String(30), nullable=False)
    target_id = Column(Integer, nullable=True)
    before_json = Column(_AI_JSON, nullable=True)
    after_json = Column(_AI_JSON, nullable=True)
    undone = Column(Boolean, default=False)
    undone_at = Column(DateTime, nullable=True)
    create_time = Column(DateTime, default=datetime.now)


class AiTeam(Base):
    __tablename__ = "ai_team"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, default="")
    instructions = Column(Text, default="")
    members = Column(_AI_JSON, default=list)
    builtin = Column(Boolean, default=False)
    enabled = Column(Boolean, default=True)
    owner_id = Column(Integer, nullable=True, index=True)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiSchedule(Base):
    __tablename__ = "ai_schedule"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    name = Column(String(200), nullable=False)
    prompt = Column(Text, nullable=False)
    skill_id = Column(Integer, nullable=True)
    model = Column(String(100), nullable=True)
    provider_id = Column(Integer, nullable=True)
    schedule_type = Column(String(20), default="interval")
    config = Column(_AI_JSON, default=dict)
    enabled = Column(Boolean, default=True)
    notify = Column(Boolean, default=True)
    last_run_at = Column(DateTime, nullable=True)
    next_run_at = Column(DateTime, nullable=True, index=True)
    last_status = Column(String(20), nullable=True)
    last_message = Column(Text, nullable=True)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiScheduleRun(Base):
    __tablename__ = "ai_schedule_run"

    id = Column(Integer, primary_key=True, index=True)
    schedule_id = Column(Integer, ForeignKey("ai_schedule.id"), nullable=False, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    conversation_id = Column(Integer, nullable=True)
    run_id = Column(Integer, nullable=True)
    status = Column(String(20), default="error")
    summary = Column(Text, default="")
    error = Column(Text, default="")
    create_time = Column(DateTime, default=datetime.now)


class AiApprovalLease(Base):
    """审批执行租约：写线程领取审批时签发，最终提交必须匹配该 token。"""

    __tablename__ = "ai_approval_lease"

    approval_id = Column(Integer, ForeignKey("ai_approval.id"), primary_key=True)
    token = Column(String(64), nullable=False)
    create_time = Column(DateTime, default=datetime.now)


class AiRunLease(Base):
    """团队运行期间持有的用户级名额（数据库主键保证多 worker 互斥）。"""

    __tablename__ = "ai_run_lease"

    user_id = Column(Integer, primary_key=True)
    token = Column(String(64), nullable=False, unique=True)
    kind = Column(String(20), default="team")
    create_time = Column(DateTime, default=datetime.now)
    expires_at = Column(DateTime, nullable=False, index=True)


class AiQuestion(Base):
    """Agent 向用户提问：运行中暂停等待一次回答，或跳过/过期/取消。"""

    __tablename__ = "ai_question"

    id = Column(Integer, primary_key=True, index=True)
    run_id = Column(Integer, ForeignKey("ai_run.id"), nullable=False, index=True)
    step_id = Column(Integer, ForeignKey("ai_run_step.id"), nullable=True, index=True)
    conversation_id = Column(Integer, nullable=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    questions = Column(_AI_JSON, default=list)
    status = Column(String(20), default="pending", index=True)
    answer = Column(Text, nullable=True)
    answered_by = Column(Integer, nullable=True)
    answered_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiExpert(Base):
    """只读专家注册表（内置种子，管理端不开放任意提示词写入）。"""

    __tablename__ = "ai_expert"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(80), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    emoji = Column(String(16), default="")
    tagline = Column(String(300), default="")
    description = Column(Text, default="")
    welcome = Column(Text, default="")
    instructions = Column(Text, default="")
    quick_prompts = Column(_AI_JSON, default=list)
    default_skill_code = Column(String(80), nullable=True)
    version = Column(String(40), default="1.0.0")
    source = Column(String(160), default="")
    source_version = Column(String(80), default="")
    source_hash = Column(String(128), default="")
    enabled = Column(Boolean, default=True)
    builtin = Column(Boolean, default=False)
    sort_order = Column(Integer, default=0)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiExpertVersion(Base):
    """专家版本快照；同一专家版本只落一次，历史不覆写。"""

    __tablename__ = "ai_expert_version"
    __table_args__ = (UniqueConstraint("expert_id", "version", name="uq_ai_expert_version"),)

    id = Column(Integer, primary_key=True, index=True)
    expert_id = Column(Integer, ForeignKey("ai_expert.id"), nullable=False, index=True)
    version = Column(String(40), nullable=False)
    snapshot = Column(_AI_JSON, default=dict)
    create_time = Column(DateTime, default=datetime.now)


class AiRunContext(Base):
    """一次 agent run 的不可变专家/技能/工具集解释快照。"""

    __tablename__ = "ai_run_context"

    id = Column(Integer, primary_key=True, index=True)
    run_id = Column(Integer, ForeignKey("ai_run.id"), unique=True, nullable=False, index=True)
    conversation_id = Column(Integer, nullable=True, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    expert_code = Column(String(80), nullable=True)
    expert_name = Column(String(120), nullable=True)
    expert_version = Column(String(40), nullable=True)
    expert_hash = Column(String(128), nullable=True)
    skill_id = Column(Integer, nullable=True)
    skill_code = Column(String(80), nullable=True)
    skill_name = Column(String(160), nullable=True)
    skill_version = Column(String(40), nullable=True)
    allowed_tools = Column(_AI_JSON, default=list)
    create_time = Column(DateTime, default=datetime.now)


class AiArtifact(Base):
    """用户私有文档产物，二进制只保存在数据库，不经公开静态目录。"""

    __tablename__ = "ai_artifact"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    conversation_id = Column(Integer, nullable=True, index=True)
    run_id = Column(Integer, nullable=True, index=True)
    title = Column(String(120), nullable=False)
    filename = Column(String(200), nullable=False)
    format = Column(String(16), nullable=False)
    mime_type = Column(String(160), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    content = Column(LargeBinary, nullable=False)
    create_time = Column(DateTime, default=datetime.now, index=True)


class AiDocumentUsage(Base):
    """文档生成配额账本：只追加，不随产物/会话删除而回退。"""

    __tablename__ = "ai_document_usage"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    conversation_id = Column(Integer, nullable=True, index=True)
    run_id = Column(Integer, nullable=True, index=True)
    artifact_id = Column(Integer, nullable=True, index=True)
    size_bytes = Column(Integer, nullable=False)
    create_time = Column(DateTime, default=datetime.now, index=True)


class AiWebSetting(Base):
    """联网研究总开关（单例 id=1），默认关闭，需管理员显式开启。"""

    __tablename__ = "ai_web_setting"

    id = Column(Integer, primary_key=True, default=1, comment="固定为 1")
    enabled = Column(Boolean, default=False, nullable=False)
    updated_by = Column(Integer, nullable=True)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiWebProvider(Base):
    """联网搜索服务配置；api_key 仅服务端可见，接口只回传掩码。"""

    __tablename__ = "ai_web_provider"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(40), unique=True, nullable=False, index=True)
    enabled = Column(Boolean, default=True, nullable=False)
    api_key = Column(Text, nullable=True)
    options = Column(_AI_JSON, default=dict)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiMemory(Base):
    """C4 长期记忆：按用户隔离，Agent 通过 memory_* 工具读写（写入需审批）。"""

    __tablename__ = "ai_memory"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    title = Column(String(120), nullable=False, default="")
    content = Column(Text, nullable=False)
    tags = Column(_AI_JSON, default=list)
    source = Column(String(20), nullable=False, default="agent")
    run_id = Column(Integer, nullable=True, index=True)
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiDelegation(Base):
    """C4 委派审计：每次 task / ask_agent 一次性只读模型调用一条记录。"""

    __tablename__ = "ai_delegation"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    run_id = Column(Integer, nullable=True, index=True)
    kind = Column(String(20), nullable=False, default="task")
    target_expert_code = Column(String(80), nullable=True)
    prompt = Column(Text, nullable=False, default="")
    response = Column(Text, nullable=False, default="")
    status = Column(String(20), nullable=False, default="success")
    error = Column(Text, nullable=True)
    model = Column(String(100), nullable=False, default="")
    provider_id = Column(Integer, nullable=True)
    duration_ms = Column(Integer, nullable=False, default=0)
    usage = Column(_AI_JSON, default=dict)
    create_time = Column(DateTime, default=datetime.now, index=True)


class AiPromptRevision(Base):
    """提示词配置的不可变修订记录。"""

    __tablename__ = "ai_prompt_revision"

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(80), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    action = Column(String(20), nullable=False, default="save")
    content = Column(Text, nullable=False, default="")
    content_hash = Column(String(64), nullable=False, default="")
    prev_hash = Column(String(64), nullable=True)
    actor_id = Column(Integer, nullable=True)
    actor_name = Column(String(80), nullable=False, default="")
    create_time = Column(DateTime, default=datetime.now, index=True)

    __table_args__ = (UniqueConstraint("key", "version", name="uq_ai_prompt_revision_key_version"),)


class AiPromptPreference(Base):
    """用户的个人提示词设置：补充指令与普通聊天发送前确认开关。"""

    __tablename__ = "ai_prompt_preference"

    user_id = Column(Integer, ForeignKey("sys_user.id"), primary_key=True)
    confirm_chat = Column(Boolean, nullable=False, default=True)
    system_prompt_extra = Column(Text, nullable=False, default="")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiPromptPreview(Base):
    """确认后才会发送给模型的冻结提示词快照（DB 持久，一次性消费）。"""

    __tablename__ = "ai_prompt_preview"

    id = Column(Integer, primary_key=True, index=True)
    preview_id = Column(String(64), nullable=False, unique=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    mode = Column(String(24), nullable=False, default="chat")
    preview_hash = Column(String(64), nullable=False, index=True)
    snapshot = Column(_AI_JSON, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    used_at = Column(DateTime, nullable=True)
    create_time = Column(DateTime, default=datetime.now)


class AiReportWorkflow(Base):
    """持久化的文字报告工作流（S0–S6 状态、输出与可恢复快照）。"""

    __tablename__ = "ai_report_workflow"

    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(String(32), nullable=False, unique=True, index=True)
    user_id = Column(Integer, ForeignKey("sys_user.id"), nullable=False, index=True)
    conversation_id = Column(Integer, nullable=True)
    run_id = Column(Integer, nullable=True, index=True)
    preview_id = Column(String(64), nullable=True)
    status = Column(String(24), nullable=False, default="running", index=True)
    stage_key = Column(String(16), nullable=True)
    stage_title = Column(String(200), nullable=False, default="")
    attempts = Column(Integer, nullable=False, default=1)
    lease_token = Column(String(64), nullable=True)
    heartbeat_at = Column(DateTime, nullable=False, default=datetime.now, index=True)
    started_at = Column(DateTime, nullable=False, default=datetime.now)
    finished_at = Column(DateTime, nullable=True)
    error = Column(Text, nullable=True)
    title = Column(String(200), nullable=False, default="")
    report_kind = Column(String(32), nullable=False, default="monthly")
    format = Column(String(16), nullable=False, default="md")
    snapshot = Column(_AI_JSON, nullable=False)
    state = Column(_AI_JSON, nullable=False, default=dict)
    markdown = Column(Text, nullable=True)
    artifact_id = Column(Integer, nullable=True)
    doc_id = Column(Integer, nullable=True)
    create_time = Column(DateTime, default=datetime.now, index=True)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AiReportStage(Base):
    """报告 S0–S6 阶段记录：每次模型调用/校验/重试/工具事件都落库。"""

    __tablename__ = "ai_report_stage"

    id = Column(Integer, primary_key=True, index=True)
    workflow_id = Column(Integer, ForeignKey("ai_report_workflow.id"), nullable=False, index=True)
    task_id = Column(String(32), nullable=False, index=True)
    stage_key = Column(String(16), nullable=False)
    stage_name = Column(String(200), nullable=False, default="")
    status = Column(String(24), nullable=False, default="pending")
    attempt = Column(Integer, nullable=False, default=0)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    duration_ms = Column(Integer, nullable=False, default=0)
    provider_name = Column(String(100), nullable=True)
    model = Column(String(100), nullable=True)
    input_summary = Column(Text, nullable=False, default="")
    input_ref = Column(_AI_JSON, nullable=False, default=dict)
    output_text = Column(Text, nullable=True)
    output_json = Column(_AI_JSON, nullable=False, default=dict)
    error = Column(Text, nullable=True)
    usage = Column(_AI_JSON, nullable=False, default=dict)
    events = Column(_AI_JSON, nullable=False, default=list)
    create_time = Column(DateTime, default=datetime.now, index=True)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (UniqueConstraint("workflow_id", "stage_key", name="uq_ai_report_stage_workflow_key"),)


class AiArtifactRevision(Base):
    """AI 产物的一次可恢复全文快照（只追加，不覆盖历史）。"""

    __tablename__ = "ai_artifact_revision"

    id = Column(Integer, primary_key=True, index=True)
    artifact_id = Column(
        Integer, ForeignKey("ai_artifact.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = Column(Integer, nullable=False, index=True)
    revision_no = Column(Integer, nullable=False)
    parent_id = Column(Integer, nullable=True)
    source = Column(String(16), nullable=False, default="original")
    format = Column(String(16), nullable=False, default="md")
    title = Column(String(200), nullable=False, default="")
    sha256 = Column(String(64), nullable=False)
    size_bytes = Column(Integer, nullable=False, default=0)
    content = Column(LargeBinary, nullable=True)
    snapshot = Column(_AI_JSON, nullable=False, default=dict)
    summary = Column(String(300), nullable=False, default="")
    instruction = Column(Text, nullable=True)
    provider_name = Column(String(100), nullable=True)
    model = Column(String(100), nullable=True)
    create_time = Column(DateTime, nullable=False, default=datetime.now, index=True)

    __table_args__ = (
        UniqueConstraint("artifact_id", "revision_no", name="uq_ai_artifact_revision_no"),
    )


class AiArtifactEdit(Base):
    """针对已有产物的一轮对话修订记录（用于工作区历史与继续对话）。"""

    __tablename__ = "ai_artifact_edit"

    id = Column(Integer, primary_key=True, index=True)
    artifact_id = Column(
        Integer, ForeignKey("ai_artifact.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = Column(Integer, nullable=False, index=True)
    instruction = Column(Text, nullable=False, default="")
    reply = Column(Text, nullable=False, default="")
    revision_id = Column(Integer, nullable=True, index=True)
    provider_name = Column(String(100), nullable=True)
    model = Column(String(100), nullable=True)
    create_time = Column(DateTime, nullable=False, default=datetime.now, index=True)
