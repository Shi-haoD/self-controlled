# AI 模块数据库设计

数据库：PostgreSQL 16（容器 `self_postgres`，库名 `self_controlled`）

## 建表方式

两种方式等价，任选其一：

1. **自动建表**（推荐）：后端启动时 `lifespan` 里执行
   `Base.metadata.create_all(bind=engine)`，`checkfirst` 保证幂等，只补缺失的表，不动已有表。
2. **手工执行**：`psql -U admin -d self_controlled -f backend/sql/ai_tables.sql`

两种方式都不影响原有的 `sys_* / work_* / project_*` 等表。

## 表关系

```
sys_user 1 ──< ai_conversation 1 ──< ai_message
    │
    └──< ai_usage >── ai_provider（弱关联，无外键）
```

- `ai_config` 是全局单行配置，不参与关联
- `ai_usage.provider_id` 刻意不建外键：服务商删掉后历史用量仍需保留

## 1. ai_provider — 服务商 / API Key

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| id | serial | | 主键 |
| name | varchar(100) | | 唯一名称 |
| base_url | varchar(255) | http://127.0.0.1:11434 | 服务地址，不带 `/v1` |
| api_key | text | | 密钥，接口返回时脱敏 |
| model | varchar(100) | qwen3-8b | 默认模型 |
| enabled | smallint | 1 | 1 启用 / 0 停用 |
| is_default | smallint | 0 | 1 为默认，全局只有一个 |
| remark | varchar(255) | | 备注 |
| create_time | timestamp | now() | |
| update_time | timestamp | now() | |

索引：`UNIQUE(name)`

## 2. ai_config — 全局对话参数（单行）

| 字段 | 类型 | 默认 |
|---|---|---|
| id | integer | 1（固定） |
| system_prompt | text | 你是一个乐于助人的助手。 |
| model | varchar(100) | qwen3-8b |
| temperature | double precision | 0.8 |
| top_p | double precision | 0.95 |
| top_k | integer | 40 |
| min_p | double precision | 0.05 |
| repeat_penalty | double precision | 1.1 |
| repeat_last_n | integer | 256 |
| max_tokens | integer | 512 |
| stream | boolean | false |
| extra | jsonb | 透传字段，合并进上游请求体 |
| update_time | timestamp | now() |

首次 `GET /ai/config` 若无记录会自动插入 id=1 的默认行。

## 3. ai_conversation — 会话

| 字段 | 类型 | 说明 |
|---|---|---|
| id | serial | 主键 |
| user_id | integer | 外键 → sys_user.id |
| title | varchar(200) | 默认取首条提问前 50 字 |
| provider_id | integer | 使用的服务商 |
| model | varchar(100) | 使用的模型 |
| message_count | integer | 消息条数（每轮 +2） |
| create_time / update_time | timestamp | |

索引：`idx_ai_conv_user (user_id)`

## 4. ai_message — 会话消息

| 字段 | 类型 | 说明 |
|---|---|---|
| id | serial | 主键 |
| conversation_id | integer | 外键 → ai_conversation.id |
| user_id | integer | 冗余，便于按人统计 |
| role | varchar(20) | system / user / assistant |
| content | text | 消息正文 |
| tokens | integer | 该条输出的 token 数 |
| latency_ms | integer | 该轮耗时 |
| create_time | timestamp | |

索引：`idx_ai_msg_conv (conversation_id)`

组装上下文时取最近 20 条（`ORDER BY id LIMIT 20`），避免上下文过长拖慢推理。

## 5. ai_usage — 调用用量流水

| 字段 | 类型 | 说明 |
|---|---|---|
| id | serial | 主键 |
| user_id | integer | 调用者 |
| provider_id | integer | 服务商 |
| provider_name | varchar(100) | 冗余快照，防服务商被删 |
| model | varchar(100) | 模型 |
| scene | varchar(30) | chat / test |
| prompt_tokens | integer | 输入 token |
| completion_tokens | integer | 输出 token |
| total_tokens | integer | 合计 |
| latency_ms | integer | 端到端耗时 |
| status | varchar(20) | success / error |
| error_msg | varchar(500) | 失败原因（截断 500） |
| create_time | timestamp | |

索引：`idx_ai_usage_time (create_time)`

统计口径：
- 总览：`SUM/AVG` 聚合，按 `create_time >= now() - interval 'N days'`
- 按天：`to_char(create_time,'YYYY-MM-DD')` 分组
- 按模型：`GROUP BY model`

## 常用运维 SQL

```sql
-- 今天的调用量和 token
SELECT count(*), sum(total_tokens) FROM ai_usage
WHERE create_time::date = current_date;

-- 最近 10 次失败
SELECT create_time, model, error_msg FROM ai_usage
WHERE status='error' ORDER BY id DESC LIMIT 10;

-- 某用户的会话数
SELECT u.username, count(c.id) FROM ai_conversation c
JOIN sys_user u ON u.id = c.user_id GROUP BY u.username;

-- 清理 90 天前的用量流水（可选）
DELETE FROM ai_usage WHERE create_time < now() - interval '90 days';
```
