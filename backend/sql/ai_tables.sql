-- =============================================
-- AI 模块建表脚本（PostgreSQL 16+）
-- 说明：后端启动时会自动 create_all 补齐这些表，
--       本文件用于手工建表 / 迁移 / 文档留档。
-- 执行：psql -U admin -d self_controlled -f ai_tables.sql
-- =============================================

-- 服务商 / API Key
CREATE TABLE IF NOT EXISTS ai_provider (
    id           SERIAL PRIMARY KEY,
    name         VARCHAR(100) NOT NULL UNIQUE,
    base_url     VARCHAR(255) NOT NULL DEFAULT 'http://127.0.0.1:11434',
    api_key      TEXT         NOT NULL,
    model        VARCHAR(100) NOT NULL DEFAULT 'qwen3-8b',
    enabled      SMALLINT     DEFAULT 1,
    is_default   SMALLINT     DEFAULT 0,
    remark       VARCHAR(255),
    create_time  TIMESTAMP    DEFAULT now(),
    update_time  TIMESTAMP    DEFAULT now()
);
COMMENT ON TABLE ai_provider IS 'AI 服务商与 API Key';

-- 全局对话参数（单行 id=1）
CREATE TABLE IF NOT EXISTS ai_config (
    id              INTEGER PRIMARY KEY DEFAULT 1,
    system_prompt   TEXT,
    model           VARCHAR(100) DEFAULT 'qwen3-8b',
    temperature     DOUBLE PRECISION DEFAULT 0.8,
    top_p           DOUBLE PRECISION DEFAULT 0.95,
    top_k           INTEGER DEFAULT 40,
    min_p           DOUBLE PRECISION DEFAULT 0.05,
    repeat_penalty  DOUBLE PRECISION DEFAULT 1.1,
    repeat_last_n   INTEGER DEFAULT 256,
    max_tokens      INTEGER DEFAULT 512,
    stream          BOOLEAN DEFAULT FALSE,
    extra           JSONB,
    update_time     TIMESTAMP DEFAULT now()
);
COMMENT ON TABLE ai_config IS 'AI 对话全局参数';

-- 会话
CREATE TABLE IF NOT EXISTS ai_conversation (
    id             SERIAL PRIMARY KEY,
    user_id        INTEGER REFERENCES sys_user(id),
    title          VARCHAR(200) DEFAULT '新对话',
    provider_id    INTEGER,
    model          VARCHAR(100),
    message_count  INTEGER DEFAULT 0,
    create_time    TIMESTAMP DEFAULT now(),
    update_time    TIMESTAMP DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_ai_conv_user ON ai_conversation (user_id);

-- 消息
CREATE TABLE IF NOT EXISTS ai_message (
    id               SERIAL PRIMARY KEY,
    conversation_id  INTEGER NOT NULL REFERENCES ai_conversation(id),
    user_id          INTEGER,
    role             VARCHAR(20) NOT NULL,
    content          TEXT NOT NULL,
    tokens           INTEGER DEFAULT 0,
    latency_ms       INTEGER DEFAULT 0,
    create_time      TIMESTAMP DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_ai_msg_conv ON ai_message (conversation_id);

-- 用量流水
CREATE TABLE IF NOT EXISTS ai_usage (
    id                 SERIAL PRIMARY KEY,
    user_id            INTEGER,
    provider_id        INTEGER,
    provider_name      VARCHAR(100),
    model              VARCHAR(100),
    scene              VARCHAR(30) DEFAULT 'chat',
    prompt_tokens      INTEGER DEFAULT 0,
    completion_tokens  INTEGER DEFAULT 0,
    total_tokens       INTEGER DEFAULT 0,
    latency_ms         INTEGER DEFAULT 0,
    status             VARCHAR(20) DEFAULT 'success',
    error_msg          VARCHAR(500),
    create_time        TIMESTAMP DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_ai_usage_time ON ai_usage (create_time);

-- 初始默认服务商（api_key 为占位符，部署时改成你自己的 key，切勿提交真实 key）
INSERT INTO ai_provider (name, base_url, api_key, model, enabled, is_default, remark)
VALUES ('本地 Qwen3-8B', 'http://127.0.0.1:11434',
        '<API_KEY>',
        'qwen3-8b', 1, 1, 'llama.cpp 部署的本地模型')
ON CONFLICT (name) DO NOTHING;

-- 初始配置
INSERT INTO ai_config (id, system_prompt, model)
VALUES (1, '你是一个乐于助人的助手。', 'qwen3-8b')
ON CONFLICT (id) DO NOTHING;


-- 我的文档（PPT / Word / PDF / Markdown 等产出物）
CREATE TABLE IF NOT EXISTS biz_ppt_doc (
    id SERIAL PRIMARY KEY,
    name VARCHAR(200) NOT NULL,
    slides TEXT,
    slide_count INTEGER DEFAULT 0,
    cover_color VARCHAR(20) DEFAULT '#3B82F6',
    template_id INTEGER,
    source VARCHAR(20) DEFAULT 'blank',
    file_url TEXT,
    task_id VARCHAR(40),
    doc_type VARCHAR(16) DEFAULT 'pptx',
    content TEXT,
    username VARCHAR(50),
    create_time TIMESTAMP DEFAULT now(),
    update_time TIMESTAMP DEFAULT now()
);
