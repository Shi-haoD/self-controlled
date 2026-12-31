"""Curated learning content pack and model-board snapshot. Source facts verified 2026-12-30."""
# Generated content is editable through versioned learning studio after seeding.
EXPANDED_DOCS: list[dict] = [
  {
    "slug": "database-relational-sql",
    "title": "关系型数据库实操：从表设计到 SQL 调优",
    "category": "数据库",
    "level": "入门 → 进阶",
    "tags": "SQL,PostgreSQL,索引,事务,EXPLAIN",
    "summary": "用 PostgreSQL 18 学习关系模型、约束、JOIN、窗口函数、事务隔离和索引；每步有可运行 SQL、预期现象与练习题。",
    "sources": [
      {
        "title": "PostgreSQL 18 官方文档",
        "url": "https://www.postgresql.org/docs/18/",
        "publisher": "PostgreSQL",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Use The Index, Luke! — SQL 索引与执行计划",
        "url": "https://use-the-index-luke.com/",
        "publisher": "Markus Winand",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Transaction Isolation",
        "url": "https://www.postgresql.org/docs/18/transaction-iso.html",
        "publisher": "PostgreSQL",
        "accessedAt": "2026-12-30"
      }
    ],
    "content": "# 关系型数据库：从建表到查得准、查得快\n\n关系型数据库把数据放在有行有列、带约束的表中，用 SQL 查询，用事务保证一组修改要么全成功要么全不发生。学会它不是背语法，而是能回答三个问题：**表设计能否表达业务？查询结果对不对？数据量变大后还快不快？**\n\n> 快照日期 2026-12-30。PostgreSQL 官方新闻显示 18.7 等小版本已发布，19 仍是候选版本；练习优先用 18 稳定版。命令和 SQL 标准概念在 MySQL / SQL Server 中大体通用，但 EXPLAIN 选项和隔离实现要查各自文档。\n\n## 1. 先设计再建表：一个小订单模型\n\n~~~sql\nCREATE TABLE customer (\n  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,\n  email text NOT NULL UNIQUE CHECK (email = lower(email)),\n  created_at timestamptz NOT NULL DEFAULT now()\n);\nCREATE TABLE orders (\n  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,\n  customer_id bigint NOT NULL REFERENCES customer(id),\n  status text NOT NULL CHECK (status IN ('new','paid','cancelled')),\n  paid_at timestamptz,\n  created_at timestamptz NOT NULL DEFAULT now()\n);\n~~~\n\n设计要点：主键选无业务含义的稳定 ID；金额用 `numeric(12,2)` 而非浮点；时间用带时区的 `timestamptz`；状态用 CHECK 或字典表，别拼错；外键挡住孤儿订单。**多对多**用中间表（order_id、product_id、quantity，联合主键），不要把 ID 逗号塞在一个字段。\n\n## 2. 查询从问题出发\n\n1. 每类状态多少订单：`SELECT status, count(*) FROM orders GROUP BY status;`\n2. 只看已付款且金额大于 100 的订单：在 WHERE 写条件，聚合后再筛选用 HAVING；WHERE 在分组前、HAVING 在分组后。\n3. 每个客户最近一单：用窗口函数而不是写循环。\n\n~~~sql\nSELECT customer_id, id, paid_at\nFROM (\n  SELECT customer_id, id, paid_at,\n         row_number() OVER (PARTITION BY customer_id ORDER BY created_at DESC) AS rn\n  FROM orders WHERE status = 'paid'\n) t WHERE rn = 1;\n~~~\n\nJOIN 后行数会因一对多放大；大数求和前先确认粒度。LEFT JOIN 后对右表字段过滤要放在 ON 里，否则可能变 INNER JOIN。NULL 不是 0：`NULL = NULL` 不成立，用 IS NULL；COUNT(col) 不数 NULL，COUNT(*) 数行。\n\n## 3. 事务：订单与明细必须一起成功\n\n~~~sql\nBEGIN;\nINSERT INTO orders(customer_id, status) VALUES (42, 'new') RETURNING id;\n-- 应用拿到 id 后写明细；假设这里失败\nROLLBACK;\n~~~\n\n- **原子性 A**：COMMIT 才持久；异常 ROLLBACK。别在长事务里调用外部 HTTP 或等用户半小时。\n- **隔离级别 I**：读已提交能避免读到未提交数据，但两次读取之间别人可能改了数据；可重复读/串行化适合对一致性要求更高的计算，同时准备处理序列化失败并重试。默认隔离不是“绝对不可重复读”。\n- **改余额别先 SELECT 再覆盖写**：高并发下两个请求会把彼此覆盖。用单条原子 UPDATE 或 `SELECT … FOR UPDATE` 锁行并检查受影响行数。\n- 死锁通常因事务以不同顺序锁同一批行；约定按 id 排序再更新，并捕获死锁后重试。\n\n## 4. 索引与 EXPLAIN：不是越多越好\n\nB-tree 适合等值、范围和排序。给 `orders(customer_id, created_at DESC)` 建联合索引，匹配最左前缀，能同时过滤并排序；只为每个列单独建索引往往不如合适的联合索引。对 `email = lower(email)` 条件应建表达式索引；模糊搜索 `LIKE '%词%'` 无法有效用普通 B-tree。\n\n~~~sql\nCREATE INDEX orders_customer_recent ON orders (customer_id, created_at DESC);\nEXPLAIN (ANALYZE, BUFFERS) SELECT * FROM orders WHERE customer_id = 42 ORDER BY created_at DESC LIMIT 20;\n~~~\n\n先看节点预计行数 vs 实际行数、用了 Seq Scan 还是 Index Scan、扫描行数、耗时。**数据量小的时候全表扫反而更快，不代表索引无效。** 用大量真实测试数据、开启生产级统计信息后再决定。分区、物化视图、归档先别急，先消除 N+1 查询和返回不必要的大字段。\n\n## 练习与自检\n\n- 写“每个客户总已付款金额”，筛选累计超过 1000 的客户。\n- 构造两个会话，在 psql 中复现“丢失更新”，再用原子 UPDATE 修复。\n- 在 50 万行测试表比较有无联合索引的 EXPLAIN ANALYZE，记下扫描行和耗时两个数字。\n\n能解释为什么建索引、为什么这样写事务、如何通过实际执行计划验证，比背一百条语法更重要。"
  },
  {
    "slug": "database-nosql-selection",
    "title": "非关系型数据库选型与实战：Redis、MongoDB、Elasticsearch、向量库",
    "category": "数据库",
    "level": "进阶",
    "tags": "NoSQL,Redis,MongoDB,Elasticsearch,pgvector",
    "summary": "用业务读写模式选 NoSQL；讲清缓存穿透/一致性、文档建模、全文检索和向量召回的最小做法。",
    "sources": [
      {
        "title": "Redis 文档中心",
        "url": "https://redis.io/docs/latest/",
        "publisher": "Redis",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "MongoDB Manual",
        "url": "https://www.mongodb.com/docs/manual/",
        "publisher": "MongoDB",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Elasticsearch Reference",
        "url": "https://www.elastic.co/guide/en/elasticsearch/reference/current/index.html",
        "publisher": "Elastic",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "pgvector README",
        "url": "https://github.com/pgvector/pgvector",
        "publisher": "pgvector",
        "accessedAt": "2026-12-30"
      }
    ],
    "content": "# 非关系型数据库：按访问模式选，不是“关系型过时了”\n\n关系型数据库依然是订单、权限、账务等需要强一致事务的默认选择。NoSQL 擅长特定姿势：缓存、海量文档、全文检索、向量相似度。**不要先选数据库再找理由；先写出三条最重要的查询，再比较写入量、一致性、 TTL、运维和查询模式。**\n\n> 日期 2026-12-30。Redis 8.4 已发布；本文只使用长期稳定的命令与概念，版本特性以官方 release notes 为准。\n\n## 1. Redis：不是只做缓存\n\n~~~bash\nSET login:42 '{\"name\":\"小林\"}' EX 3600\nGET login:42\nINCR rate:api:42:20261230\nEXPIRE rate:api:42:20261230 60\n~~~\n\n- 缓存旁路：先读 Redis，未命中读数据库，回填时给 TTL，**加随机抖动防止同一时刻大面积过期**。\n- 原子计数/分布式锁别用 GET+SET 两步；计数用 INCR，简单锁用 SET key token NX PX 30000，释放时用 Lua 比较 token 再删，避免删掉别人的锁。\n- 缓存穿透：防不存在的 ID 反复查库（缓存空值/布隆过滤器）；缓存击穿：热点 key 过期时互斥回填；缓存雪崩：TTL 加抖动。\n- 一致性：删缓存再写库等顺序都有窗口。先明确能接受多旧数据；金额/库存最终以数据库原子事务或条件更新为准，不把缓存当唯一真相。\n- 持久化：RDB 是周期快照，AOF 更接近逐条日志；按可容忍丢失时间配置，并做恢复演练。redis.io/docs/latest/develop/data-types 是数据类型入口。\n\n## 2. MongoDB：围绕聚合根建模文档\n\nMongoDB 存文档（JSON 类结构），字段可嵌套数组。适合结构变化、以整份文档读写、水平扩展优先的内容管理/事件目录。\n\n~~~javascript\n// 在 mongosh 中执行\ndb.orders.insertOne({orderNo:'A001',items:[{sku:'book',qty:1,price:59}],status:'paid',createdAt:new Date()});\ndb.orders.createIndex({orderNo:1},{unique:true});\ndb.orders.find({status:'paid'}).sort({createdAt:-1}).limit(20).explain('executionStats');\n~~~\n\n建模原则：一起查、一起改、有大小上限的数据放一个文档；订单行可以嵌入订单，但客户被无限涨的评论不能嵌入（16MB 文档上限）。数组共用索引会膨胀。需要多文档原子变更时用 session 事务，但跨分片的分布式事务有限制。聚合 `$match → $group → $sort → $limit` 才事半功倍。`$lookup` 一次不能代替 SQL 的无限 JOIN，分页别用很深 skip，基于排序键游标。\n\n## 3. Elasticsearch：为搜索而非为账本\n\n全文搜索会分词、相关度排序、高亮、聚合。文档写入后搜索有延迟，别把它当订单的强一致主库。\n\n~~~json\n{\n  \"query\": {\"multi_match\": {\"query\": \"SQL 调优\", \"fields\": [\"title^2\", \"content\"]}},\n  \"highlight\": {\"fields\": {\"content\": {}}}\n}\n~~~\n\n把 MySQL/PostgreSQL 或 Mongo 作为源数据，写入 ES 建索引。中文分词要选合适插件并实测“数据库”“Spring Boot”等词；分片设计看节点数/数据量，不是越大越好；用别名字段支持重建索引，全量重建加增量追平后验证文档数。搜索无结果时先看分词 _analyze，不用先怀疑用户。\n\n## 4. 向量数据库：RAG 的基础同理\n\n向量召回根据语义相似度找相近文本。PostgreSQL 可扩展 pgvector，小数据量先别多部署一套服务：\n\n~~~sql\nCREATE EXTENSION IF NOT EXISTS vector;\nCREATE TABLE chunk (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, doc_id bigint, text text, embedding vector(768));\nCREATE INDEX ON chunk USING hnsw (embedding vector_cosine_ops);\nSELECT doc_id, text, 1 - (embedding <=> '[…]') AS score FROM chunk ORDER BY embedding <=> '[…]' LIMIT 5;\n~~~\n\n模型相同才能比较向量；建向量前要保存 embedding 模型与版本，换模型要重算索引。返回 topK 结果仅是候选，不是答案。对需要权限控制的业务，**在向量检索的 SQL 层面同查 owner/权限**，不要先召回再在提示词里要求模型忘记机密。评测用真实问题测命中率、无关率、延迟；向量库不能替代数据库唯一约束和事务。\n\n## 选型速记与练习\n\n| 需求 | 首选 | 关键检查 |\n|---|---|---|\n| 账号账务/确需 UNION JOIN | 关系型 | 约束、事务、执行计划 |\n| 高频读/短时计数/简单缓存 | Redis | TTL、穿透/过期/持久化 |\n| 独立文档、嵌套对象 | MongoDB | 文档上限、索引、聚合 |\n| 全文搜索/过滤/聚合分析 | Elasticsearch | 分词、索引重建、一致性延迟 |\n| 语义召回 | pgvector 或专用向量库 | 模型版本、权限、评测 |\n\n练习：为一个商品页写出缓存 key 与失效策略；对同一批商品分别在 Mongo 与 PG 建索引并给 EXPLAIN/winningPlan 截图；用一个 50 条的问题集测向量检索 top5 命中率，保留评测记录。"
  },
  {
    "slug": "coze-agent-workflow-practice",
    "title": "Coze 实操：从一句话 Bot 到可维护的工作流",
    "category": "Coze",
    "level": "入门 → 进阶",
    "tags": "Coze,扣子,工作流,插件,知识库",
    "summary": "用真实业务流程拆节点：输入/输出契约、LLM 提示、分支、代码节点、知识库、插件与发布前评测。",
    "sources": [
      {
        "title": "Coze 官方文档入口",
        "url": "https://www.coze.com/docs/guides/welcome",
        "publisher": "Coze",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Coze 开放平台文档",
        "url": "https://www.coze.cn/open/docs",
        "publisher": "扣子",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Coze 官方站点",
        "url": "https://www.coze.cn/",
        "publisher": "扣子",
        "accessedAt": "2026-12-30"
      }
    ],
    "content": "# Coze（扣子）：把需求拆成可测试的工作流\n\nCoze 提供可视化智能体、工作流、插件、知识库与发布渠道。适合快速做办公助手、客服分流、信息抽取；但**图形界面拖出来不等于上线可用**，关键是输入输出约定、失败分支、权限与评测。以下使用通用的核心概念，具体按钮名称随版本会变化，以官方文档为准。\n\n> 快照日期 2026-12-30。不要把 Bot 的「看起来会答」当验收，要给它 10–20 个真实问题测。\n\n## 1. 从任务边界开始\n\n先写一句话：用户是谁、输入什么、期望结果、绝不能做什么。例如“运营提交活动文案和预算，返回三条投放建议和 JSON 字段，不承诺效果”。如果只是固定格式的单次改写，用 **单 Agent + 提示词**；流程有多步、需要调用系统、需要确定性判断时再用 **Workflow**。不要为了显得高级把所有东西都做成多 Agent。\n\n准备三份输入：典型成功样例、边界样例（空值/长文本/多语言）、失败样例（知识库没有答案）。如果 3 个样例都描述不清，模型也无法稳定。\n\n## 2. 搭一个客服分流工作流\n\n节点顺序：**开始 → 意图分类 LLM → 条件分支 →（知识库检索 → 回答 LLM）或（创建工单插件）→ 结束**。\n\n- 开始节点：明确类型与必填。用户消息 string、用户 ID string、订单号可选 string。输入变量命名用英文且固定，例如 `user_query`。\n- LLM 分类节点：温度设低，让输出只有 `faq` / `ticket` / `fallback` 三类之一。能写规则先写规则，分类提示不要夹带私人信息。\n- 条件分支：分别连到 FAQ 和工单；必须留默认 else 分支，展示“暂时无法判断，请联系人工”。别只配了 if 没配 else。\n- 知识库检索：先在知识库搜关键词找命中资料，再让回答节点引用。限制回答“没有命中就明说不知道”，不能让模型凭空洞补。\n- 插件/HTTP：调用订单系统前检查当前用户权限；只给需要的最小字段；设置连接超时与失败提示。把下游 5xx 与空结果分别处理，实现幂等避免客户重复点工单重复创建。\n- 结束节点：返回 `answer`、`category`、`sources`（可空数组）、`needHuman` boolean。固定输出 schema，上游系统好消费。\n\n## 3. 复杂数据处理用代码节点或 HTTP 兜底\n\n将计算和格式校验放在代码节点，而不是求 LLM“算对”。例如校验日期格式、计算退款金额、拼接 Markdown 表格，都用确定代码；LLM 只抽取非结构化文本。代码节点输入来自节点引用，空值要先判断；捕获错误并在工作流级配置失败提示。不要把密钥写进提示词或代码节点明文，应使用平台提供的凭据/环境变量能力；用不到的密钥不下发。\n\n如果流程图出现循环，要有最大次数与退出条件，并在测试中验证会终止。多分支汇合时统一数据结构，别让一条分支返回字符串、另一条返回对象。\n\n## 4. 发布与接入\n\n在 Coze 里测试时，用调试面板查看**每个节点的实际输入与输出**，不要只看最终自然语言答案。验证点：分类是否准确、知识检索是否命中、插件是否被调用、输出字段是否合法。发布/发布为 API 需要查看当前平台文档并确认所用版本的功能与额度；API 调用通常需要令牌、机器人/工作流 ID 与权限，凭据放服务端环境变量，不暴露给浏览器。\n\n~~~text\n伪代码（不是某平台固定 API 字段）：\nPOST /workflow/run  Authorization: Bearer <服务端保存的令牌>\n{\"workflow_id\":\"…\",\"input\":{\"user_query\":\"我的订单还没到\",\"user_id\":\"u42\"}}\n响应必须是你可控的 JSON；超时/429/5xx 都要重试或降级，不能无限等。\n~~~\n\n生产接入必须加服务端超时、限流、日志（脱敏）与费用监控。用户输入是不可信文本，不要让它覆盖系统规则或拿到别人的订单。\n\n## 5. 评测清单与迭代\n\n准备至少 12 个问题，覆盖：正常 FAQ、需要订单查询、无答案、辱骂/注入、超长输入。记录期望分类、是否必须人工、期望字段。每次改提示词或换模型，重跑同一批并对比通过率。**系统提示词版本化**，写清版本号和修改原因；新版本先灰度给少量用户。\n\n常见坑：流程图看起来通但节点类型不匹配；调用插件没权限；知识库过期；模型编造来源；只测一句最顺的样例就发布。排错顺序是先看节点输入 → 看该节点原始输出 → 再改提示词或规则；不要靠反复按“重新生成”碰运气。\n\n## 动手练习\n\n做一个“公司请假问答 BOT”，从 3 篇制度文档建知识库，要求回答带段落引用，不在文档里就提示联系 HR。画出节点图，导出 5 组调试输入输出，故意构造“文档没有”的问题验证它不会编造。再给流程加一条创建请假意向工单的分支，并验证缺失字段会被拒绝。最后用一句话总结：Coze 的价值是流程编排，不是替代你对权限、数据与评测的责任。"
  },
  {
    "slug": "python-fastapi-production",
    "title": "Python + FastAPI 项目实操：校验、数据库、迁移与测试",
    "category": "Python",
    "level": "入门 → 进阶",
    "tags": "Python 3.14,FastAPI,Pydantic,SQLAlchemy,pytest",
    "summary": "从虚拟环境建一个待办 API：分层、Pydantic v2 校验、SQLAlchemy 2.0 会话、依赖注入、测试与常见错误。",
    "sources": [
      {
        "title": "Python 3.14 文档",
        "url": "https://docs.python.org/3.14/",
        "publisher": "Python",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Python 3.14.11 发布",
        "url": "https://www.python.org/downloads/release/python-31411/",
        "publisher": "Python",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "FastAPI Tutorial",
        "url": "https://fastapi.tiangolo.com/tutorial/",
        "publisher": "FastAPI",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "SQLAlchemy 2.0 Documentation",
        "url": "https://docs.sqlalchemy.org/en/20/",
        "publisher": "SQLAlchemy",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Pydantic Docs",
        "url": "https://docs.pydantic.dev/latest/",
        "publisher": "Pydantic",
        "accessedAt": "2026-12-30"
      }
    ],
    "content": "# Python + FastAPI：一个真的能跑、能测的后端\n\n本文用 Python 3.14.11（2026-12-08 官方发布）及 FastAPI / Pydantic v2 / SQLAlchemy 2.0 搭一个小待办 API。思路不依赖具体小版本；pip 包版本请用锁文件固定并定期更新。\n\n## 1. 创建隔离环境与最小项目\n\n~~~bash\npy -3.14 -m venv .venv\n# Windows: .venv\\Scripts\\activate    macOS/Linux: source .venv/bin/activate\npython -m pip install --upgrade pip\npip install \"fastapi[standard]\" \"sqlalchemy>=2\" \"pydantic>=2\" pytest httpx\npip freeze > requirements.lock\nuvicorn app.main:app --reload\n~~~\n\n目录：`app/main.py` 负责路由组装、`app/schemas.py` 是请求/响应模型、`app/db.py` 是数据库会话、`tests/` 放测试。文件少时不需要为了“企业级”装 DDD、消息队列；模块职责清楚即可。\n\n## 2. 请求校验放 Pydantic，不手写 if 迷宫\n\n~~~python\n# app/schemas.py\nfrom datetime import datetime\nfrom pydantic import BaseModel, Field, ConfigDict\n\nclass TaskCreate(BaseModel):\n    title: str = Field(min_length=1, max_length=100)\n    priority: int = Field(default=2, ge=1, le=3)\n\nclass TaskOut(BaseModel):\n    model_config = ConfigDict(from_attributes=True)\n    id: int\n    title: str\n    priority: int\n    done: bool\n    created_at: datetime\n~~~\n\nPydantic 会自动拒绝空标题、越界优先级并把 422 错误位置返回。数据库模型（ORM）与输入模型分开，避免客户端擅自写 `id`、`owner_id`。读取用响应模型 `response_model=list[TaskOut]`，不会把密码列带出去。业务校验（例如“同一用户不能重名”）仍然要在服务层/数据库约束做。\n\n## 3. SQLAlchemy 2.0：显式类型与会话生命周期\n\n~~~python\n# app/db.py（示意，SQLite 用于本地）\nfrom sqlalchemy import create_engine, String, Boolean\nfrom sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker\n\nclass Base(DeclarativeBase): pass\nclass Task(Base):\n    __tablename__ = \"task\"\n    id: Mapped[int] = mapped_column(primary_key=True)\n    title: Mapped[str] = mapped_column(String(100), nullable=False)\n    priority: Mapped[int] = mapped_column(default=2)\n    done: Mapped[bool] = mapped_column(Boolean, default=False)\n\nengine = create_engine(\"sqlite:///./dev.db\", connect_args={\"check_same_thread\": False})\nSessionLocal = sessionmaker(engine, expire_on_commit=False)\n\ndef get_db():\n    with SessionLocal() as db:\n        yield db\n~~~\n\nFastAPI 路由用 `db: Session = Depends(get_db)` 注入，不创建模块级全局 Session（并发会串事务）。SQLAlchemy 2 推荐 `Mapped`/`mapped_column` 与 `select(Task).where(...)`。新增用 `db.add(obj); db.commit(); db.refresh(obj)`；查询列表别在循环中每次 get 关联对象（N+1），用 join/selectinload 并只看 EXPLAIN。真正上线迁移用 Alembic 管理版本，别依赖 create_all 改已有生产表。\n\n## 4. 路由：依赖注入、错误与分页约定\n\n~~~python\n# app/main.py\nfrom fastapi import FastAPI, Depends, HTTPException\nfrom sqlalchemy import select\nfrom sqlalchemy.orm import Session\nfrom .db import get_db, Task, Base, engine\nfrom .schemas import TaskCreate, TaskOut\nBase.metadata.create_all(engine)\napp = FastAPI(title=\"Tasks\")\n\n@app.post(\"/tasks\", response_model=TaskOut, status_code=201)\ndef create_task(body: TaskCreate, db: Session = Depends(get_db)):\n    task = Task(title=body.title, priority=body.priority)\n    db.add(task); db.commit(); db.refresh(task)\n    return task\n\n@app.get(\"/tasks\", response_model=list[TaskOut])\ndef list_tasks(done: bool | None = None, limit: int = 20, db: Session = Depends(get_db)):\n    stmt = select(Task).order_by(Task.id).limit(min(max(limit, 1), 100))\n    if done is not None: stmt = stmt.where(Task.done == done)\n    return list(db.scalars(stmt))\n~~~\n\n分页别一次查十万条；用 cursor/键集或 limit+offset 并约定上限。API 出错时返回一致错误体，不要直接把数据库堆栈发给客户端。异步路由就不会阻塞事件循环：耗时的 CPU 计算、同步数据库或文件处理用线程池/普通 def，网络 I/O 可用 httpx.AsyncClient 并设超时。区分 async def 内部调用同步阻塞代码这一常见性能坑。\n\n## 5. 测试与交付\n\n~~~python\nfrom fastapi.testclient import TestClient\nfrom app.main import app\nclient = TestClient(app)\ndef test_reject_empty_title():\n    r = client.post(\"/tasks\", json={\"title\": \"\"})\n    assert r.status_code == 422\ndef test_create_and_list():\n    r = client.post(\"/tasks\", json={\"title\": \"读文档\", \"priority\": 2})\n    assert r.status_code == 201 and r.json()[\"title\"] == \"读文档\"\n    assert any(t[\"title\"] == \"读文档\" for t in client.get(\"/tasks\").json())\n~~~\n\n测试使用独立的内存/临时数据库覆盖 get_db，别污染开发库；每个用例起始状态独立，测试删除后 404、无权限不泄露别人的数据。然后运行 `python -m pytest -q`。上线前加自动文档 `/docs` 可用于本地调试，生产考虑是否可以公开；登录权限、输入限流、CORS 白名单、结构化日志、健康检查都要有。部署可用 uvicorn/gunicorn 多 worker 或容器，但不要在每次请求就建数据库连接池。\n\n## 练习\n\n1. 加 PATCH /tasks/{id}/done 并只允许修改存在的任务，不存在返回 404。2. 给任务加 owner，写一个第二个用户读不到它的小测。3. 用 `pytest -q` 全绿并给列表接口加最大 limit。4. 用 timeit 或浏览器观察一个慢接口，找出阻塞点。"
  },
  {
    "slug": "java-spring-boot-service",
    "title": "Java + Spring Boot 项目实操：从 Controller 到 JPA 测试",
    "category": "Java",
    "level": "入门 → 进阶",
    "tags": "Java,Spring Boot 4,Gradle,JPA,Validation",
    "summary": "以最新稳定 Spring Boot 为基线建立分层 CRUD 服务：DTO 校验、JPA 实体、统一异常、集成测试和上线配置。",
    "sources": [
      {
        "title": "Spring Boot 文档",
        "url": "https://docs.spring.io/spring-boot/index.html",
        "publisher": "Spring",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Spring Boot 4.0 系统要求",
        "url": "https://docs.spring.io/spring-boot/4.0/system-requirements.html",
        "publisher": "Spring",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Spring Data JPA Reference",
        "url": "https://docs.spring.io/spring-data/jpa/reference/",
        "publisher": "Spring",
        "accessedAt": "2026-12-30"
      }
    ],
    "content": "# Spring Boot 服务端：先能跑通一条业务，再扩展\n\n2026-12-30 查官方文档时，Spring Boot 当前稳定版本为 4.2.0；官方 4.0 文档写明需要 Java 17+ 并兼容 Java 25。实际项目应固定父版本，按公司 Java 版本选择受支持分支，不盲目复制旧教程的 `javax.*`（现在多数组件是 `jakarta.*`）。\n\n## 1. 建项目与目录\n\n用 start.spring.io 或在 IDE 里选：Spring Web、Validation、Spring Data JPA、选一种数据库驱动（本地 H2 或 PostgreSQL）、Spring Boot Test。构建工具 Maven/Gradle 选一个团队熟悉的。典型结构：\n\n~~~text\nsrc/main/java/com/example/todo/\n  TodoApplication.java\n  task/Task.java          @Entity\n  task/TaskRepository.java extends JpaRepository<Task, Long>\n  task/TaskService.java   @Transactional 业务\n  task/TaskController.java @RestController\n  task/TaskRequest.java   record + Bean Validation\nsrc/main/resources/application.yml\nsrc/test/java/…         集成测试\n~~~\n\n启动类 `@SpringBootApplication`。Controller 不要写 SQL，Repository 不要承载业务流程。Model 与 DTO 分离：Entity 用于持久化，Request/Response 用 record，避免请求直接绑定数据库对象被人改 id。\n\n## 2. 实体、仓库、校验\n\n~~~java\n@Entity\npublic class Task {\n  @Id @GeneratedValue(strategy = GenerationType.IDENTITY) private Long id;\n  @Column(nullable = false, length = 100) private String title;\n  private int priority;\n  private boolean done;\n  protected Task() {} // JPA\n  public Task(String title, int priority) { this.title = title; this.priority = priority; }\n  // getter 或按项目选择 Lombok；把修改方法集中在这里，避免到处 public setter\n}\npublic interface TaskRepository extends JpaRepository<Task, Long> {\n  List<Task> findByDone(boolean done);\n}\npublic record TaskRequest(@NotBlank @Size(max=100) String title,\n                          @Min(1) @Max(3) Integer priority) {}\n~~~\n\nController 入参写 `@Valid @RequestBody TaskRequest req`，校验失败 Spring 自动 400。生产不要用 `spring.jpa.hibernate.ddl-auto=update` 赌自动改表；用 Flyway/Liquibase 版本迁移，验证 SQL 与回滚方案。实体关系能懒加载就懒加载，但输出 DTO 时不能把未加载代理序列化出去；不要忘记 N+1。\n\n## 3. 服务与 API\n\n~~~java\n@RestController\n@RequestMapping(\"/api/tasks\")\nclass TaskController {\n  private final TaskService service;\n  TaskController(TaskService service) { this.service = service; } // 构造器注入\n  @GetMapping List<Task> list(@RequestParam(required=false) Boolean done) { return service.list(done); }\n  @PostMapping @ResponseStatus(HttpStatus.CREATED) Task create(@Valid @RequestBody TaskRequest r) {\n    return service.create(r.title(), r.priority() == null ? 2 : r.priority());\n  }\n  @PatchMapping(\"/{id}/done\") Task complete(@PathVariable Long id) { return service.complete(id); }\n}\n~~~\n\nService 方法用 `@Transactional`；更新先 findById().orElseThrow(NotFound)，不要先 get 判空再无条件 save 造成竞态；需要并发控制时用版本号 @Version 或原子 JSON 条件更新。异常用统一 `@RestControllerAdvice` 映射为 JSON：404 找不到、400 参数问题、500 记日志但不把堆栈/连接串返回给用户。\n\n数组分页用 `Pageable` 并限制 size 上限；API 路径、分页结构、错误码从第一版定契约，前端才好对接。\n\n## 4. 配置文件与安全\n\n~~~yaml\n# application.yml 示例（勿把真实密码写进仓库）\nspring:\n  datasource:\n    url: jdbc:postgresql://localhost:5432/todo\n    username: app\n    password: 环境变量注入或密钥管理\n  jpa:\n    hibernate.ddl-auto: validate\n    open-in-view: false\nserver:\n  port: 8080\n~~~\n\n生产通过环境变量/启动参数注入密码，不提交 `application-prod.yml` 明文密钥；接口鉴权用 Spring Security，CORS 白名单按来源配置，别统统 allow * 加携带凭据。日志不要打印 token。Actuator/health 仅暴露必要端点，管理端点不裸奔公网。容器镜像用最小运行时，应用进程不要 root。\n\n## 5. 测试与观察\n\n~~~java\n@SpringBootTest\n@AutoConfigureMockMvc\nclass TaskApiTest {\n  @Autowired MockMvc mvc;\n  @Test void rejectsBlankTitle() throws Exception {\n    mvc.perform(post(\"/api/tasks\").contentType(APPLICATION_JSON).content(\"{\\\"title\\\":\\\"\\\"}\"))\n       .andExpect(status().isBadRequest());\n  }\n}\n~~~\n\n集成测试要证明合法创建 201、错误输入拒绝、更新未存在的 id 404、查询只返回应有数据。启动后先 `./mvnw test`（或 `./gradlew test`）。服务上线的三个问题：数据库谁能连、失败如何发现（健康检查/日志/指标）、新版本如何回滚（迁移往后兼容）。前端调用跨域/401 先看浏览器网络和服务端日志，而不是猜注解。\n\n## 练习\n\n加一个 `GET /api/tasks/{id}`；加“任务标题不能重复”并在数据库加唯一约束；把一条创建和查询链路的日志 traceId 带上；写 `TaskApiTest` 覆盖成功/失败场景。最后读官方文档，确认你用的 Spring Boot 版本需要哪个 Java。"
  },
  {
    "slug": "linux-commands-troubleshooting",
    "title": "Linux 命令与排障手册：文件、权限、进程、systemd、网络",
    "category": "运维",
    "level": "入门 → 进阶",
    "tags": "Linux,bash,systemd,权限,网络排障",
    "summary": "用“先观察再动手”的方式练会高频命令和安全排查路径，覆盖权限、磁盘、进程服务、端口、日志与常见事故。",
    "sources": [
      {
        "title": "GNU Coreutils Manual",
        "url": "https://www.gnu.org/software/coreutils/manual/coreutils.html",
        "publisher": "GNU",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "systemd.service 手册",
        "url": "https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html",
        "publisher": "systemd",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "systemd journalctl 手册",
        "url": "https://www.freedesktop.org/software/systemd/man/latest/journalctl.html",
        "publisher": "systemd",
        "accessedAt": "2026-12-30"
      }
    ],
    "content": "# Linux 运维基础：能用命令回答“现在发生了什么”\n\n会敲命令不等于会运维。排障顺序固定：看状态 → 缩小范围 → 查日志 → 小改动验证 → 记录。**不要上来就 rm -rf、reboot 或 chmod 777。** 以下适用于常见 systemd Linux 发行版，配置文件位置/包管理名称用前查发行版。\n\n## 1. 文件、查找与磁盘\n\n~~~bash\npwd; ls -lah; find /var/log -type f -mtime -1 2>/dev/null | head\ngrep -RIn --include='*.log' 'ERROR' /var/log/app | head -20\ndf -h; df -i; du -xh --max-depth=1 /var 2>/dev/null | sort -h | tail\nstat file.txt; cat -n config.yml | sed -n '1,80p'\n~~~\n\n`df -h` 看容量，`df -i` 看 inode（“还有空间但写不进”常是 inode 用完）。du 找到大目录后再逐层确认；不要随手清掉别人正在用的数据库 WAL/日志文件，删正在写入的文件可能只是释放 inode 不释放空间。查看文件优先 less / tail -f，修改生产配置前备份并 diff；sed -i 前先干跑确认模式唯一。文件名含空格用引号，脚本变量用双引号 \"$var\"。\n\n## 2. 权限与服务用户\n\n~~~bash\nid; ls -l /opt/app\nsudo systemctl status myapp --no-pager\nsudo journalctl -u myapp -n 100 --no-pager\nsudo -u appuser bash -c 'test -r /opt/app/config.yml && echo readable'\n~~~\n\nls -l 中 r 读、w 写、x 目录可进入/文件可执行。要进入 `/data/app/file`，路径上每一级目录都要有 x，不只是文件所在目录。最小权限：应用用专用非 root 用户 `appuser`；数据目录按组授权，不用 `chmod -R 777`。sudo 规则谨慎；命令含重定向 `sudo cmd > /root/x` 时重定向可能在当前用户 shell 执行而失败，要整体以目标权限运行。SUID、sudoers、authorized_keys 变更要谨慎并保留一个可用登录。\n\n## 3. 进程、端口和服务\n\n~~~bash\nps aux | head; ps -eo pid,ppid,user,%mem,%cpu,args --sort=-%cpu | head\nss -lntp                  # 谁在监听哪些 TCP 端口\ncurl -sv http://127.0.0.1:8080/healthz -m 3\nkill -TERM <pid>          # 优雅停；确认后不得已才 kill -9\nsystemctl daemon-reload && sudo systemctl restart myapp\nsystemctl is-active myapp; systemctl is-enabled myapp\n~~~\n\n端口不通分四层：进程是否活着；是否监听 127.0.0.1（只本机）还是 0.0.0.0/某个网卡；主机防火墙/云安全组是否放行；反向代理是否把请求转到正确 upstream。ss/cot 查本机，curl 本机回环绕过域名和代理变量，`curl --noproxy '*'` 可排除代理。看环境变量时不要整块打印含密钥的 .env。\n\n## 4. systemd 单元样例\n\n~~~ini\n[Unit]\nDescription=Orders API\nAfter=network.target\n[Service]\nUser=appuser\nWorkingDirectory=/opt/app\nEnvironmentFile=/etc/myapp/env\nExecStart=/opt/app/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8080\nRestart=on-failure\nRestartSec=3\n[Install]\nWantedBy=multi-user.target\n~~~\n\n改完 `systemctl daemon-reload` 再 restart；`journalctl -u myapp -f` 实时看日志。`Restart=on-failure` 只处理退出，应用进程内部卡死仍要靠探活。别把密钥写进单元文件；EnvironmentFile 设 600 权限。不要用 nohup 长期守护生产进程，系统重启就没了。\n\n## 5. 网络、日志与一张排障清单\n\n~~~bash\nip addr; ip route\ngetent hosts api.example.com      # 看 DNS 真实解析\nss -ntp | head                    # 当前连接\njournalctl --since '20 min ago' -p err --no-pager | tail -50\n~~~\n\n域名不通先 getent 判断 DNS，再确认端口，再 TLS 时间/证书与代理。Linux 日志有限，生产还要应用结构化日志、时间同步与轮转（logrotate），别让日志占满磁盘。内存看 `free -h`，OOM 查 `journalctl -k | grep -i oom`，load 高再结合 CPU/IO/ps 判断。\n\n动手练习：安全删除临时测试目录前先 echo 确认展开路径；用非 root 用户启动一个 systemd 服务，并制造端口占用看日志；只靠 ss、curl、journalctl 诊断“接口 502”，写出每一步证据。纪律比快捷键更值钱：涉及删除、重启、权限、数据库操作，先确认对象与回滚方案。"
  },
  {
    "slug": "docker-kubernetes-production",
    "title": "Docker 与 Kubernetes 实操：镜像、发布、探针、配置与回滚",
    "category": "运维",
    "level": "进阶",
    "tags": "Docker,Kubernetes,1.38,探针,发布,回滚",
    "summary": "从 Compose 到 K8s 1.38：安全镜像、Deployment/Service、配置与 Secret、健康探针、滚动更新和排障命令。",
    "sources": [
      {
        "title": "Docker Docs",
        "url": "https://docs.docker.com/",
        "publisher": "Docker",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Kubernetes 文档",
        "url": "https://kubernetes.io/docs/concepts/",
        "publisher": "Kubernetes",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Kubernetes v1.38 Release",
        "url": "https://kubernetes.io/releases/1.38/",
        "publisher": "Kubernetes",
        "accessedAt": "2026-12-30"
      }
    ],
    "content": "# Docker 与 Kubernetes：让同一份镜像稳定地跑起来\n\nDocker 把应用和运行依赖打包成镜像，容器是运行实例。Kubernetes 管理一组机器上的容器副本、服务发现、滚动发布与自愈。先熟练本机 docker compose，再上集群；小项目一套 Compose 往往比 K8s 更合适。\n\n> 2026-12-30 查询：Kubernetes 官方 release 页面列出 1.38.0（2026-12-16）。实际云厂商支持的版本可能更旧，命令接口多年稳定。\n\n## 1. Dockerfile 与镜像\n\n~~~dockerfile\nFROM python:3.12-slim\nRUN useradd -r -u 10001 appuser\nWORKDIR /app\nCOPY requirements.lock ./\nRUN pip install --no-cache-dir -r requirements.lock\nCOPY app ./app\nUSER appuser\nEXPOSE 8000\nHEALTHCHECK CMD python -c \"import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')\" || exit 1\nCMD [\"uvicorn\",\"app.main:app\",\"--host\",\"0.0.0.0\",\"--port\",\"8000\"]\n~~~\n\n分层缓存先复制依赖清单再装包，最后复制源码；.dockerignore 排除 .git/.env/venv。应用在容器监听 0.0.0.0（容器内是 127.0.0.1 外面进不来），宿主机发布端口可用 `docker run -p 127.0.0.1:8000:8000`。不要把密钥烘焙进镜像、不要用 :latest 作为唯一版本，打不可变 tag 或 digest。\n\n常用：`docker compose up -d`、`docker compose ps`、`docker compose logs -f backend`、`docker exec -it 容器 sh`。数据放 named volume 而不是容器可写层，删容器数据不会没。healthcheck 只说明进程能响应，不是完整的业务验收。\n\n## 2. K8s 最小资源\n\nDeployment 管副本与更新，Service 给 Pod 一个稳定虚拟地址，Ingress/Gateway 管 HTTP 入口。不要随便用 NodePort 把管理端口暴露公网。\n\n~~~yaml\napiVersion: apps/v1\nkind: Deployment\nmetadata: {name: orders-api}\nspec:\n  replicas: 2\n  selector: {matchLabels: {app: orders-api}}\n  template:\n    metadata: {labels: {app: orders-api}}\n    spec:\n      containers:\n      - name: api\n        image: registry.example.com/orders-api:2026.12.30-1\n        ports: [{containerPort: 8000}]\n        envFrom: [{configMapRef: {name: orders-config}}]\n        readinessProbe: {httpGet: {path: /healthz, port: 8000}, initialDelaySeconds: 3, periodSeconds: 5}\n        livenessProbe: {httpGet: {path: /healthz, port: 8000}, periodSeconds: 10, failureThreshold: 3}\n        resources: {requests: {cpu: 100m, memory: 128Mi}, limits: {memory: 512Mi}}\n---\napiVersion: v1\nkind: Service\nmetadata: {name: orders-api}\nspec:\n  selector: {app: orders-api}\n  ports: [{port: 80, targetPort: 8000}]\n~~~\n\n镜像必须集群能拉到。给 CPU/内存 requests 与合理 limits；内存 limit 超了进程可能被 OOMKilled，不要只把 limit 调很大掩盖泄漏。readiness 决定是否接流量，liveness 决定是否重启；/healthz 别绑定数据库强依赖，避免数据库抖动把所有 Pod 一起杀死。应用收到 SIGTERM 先停止接新请求，再在 terminationGracePeriodSeconds 内退出。\n\n## 3. ConfigMap、Secret 与数据库\n\nConfigMap 放非敏感配置；Secret 只是 base64，不等同加密，需配合 RBAC 和加密存储/外部密钥管理，不要把真实密钥粘到 YAML 提交 Git。StatefulSet + PVC 适合需要稳定存储的数据库，但生产数据库也可用云托管；无论哪种都需备份并实际恢复演练。应用启动等数据库可用，迁移作为Job/发布步骤，不能依赖所有副本同时启动自动改表。\n\n## 4. 发布、观察与回滚\n\n~~~bash\nkubectl apply -f k8s/orders-api.yaml\nkubectl get pods -l app=orders-api -w\nkubectl logs deploy/orders-api --tail=100\nkubectl describe pod <pod>        # ImagePullBackOff/CrashLoop/探针失败的 Events\nkubectl rollout status deploy/orders-api\nkubectl rollout history deploy/orders-api\nkubectl rollout undo deploy/orders-api\nkubectl top pods\n~~~\n\n故障优先 kubectl describe 看 Events，再 logs，再看 get pod -o yaml 的 lastState 退出码。CrashLoopBackOff 常是启动配置错/端口错/依赖不可用；Pending 看调度资源与 PVC；Service 访问不了看 selector 是否匹配 Pod labels 与 targetPort。短暂排障可用 `kubectl run curl --rm -it --image=curlimages/curl -- curl ...`，更稳的是集群内诊断工具。不用重启一切掩盖根因；把事件、pod 状态、关键日志记下来。\n\n练习：本机启动带 healthcheck 的 Compose 服务访问 /healthz；在 kind/minikube 上部署上述 Deployment，扩到 3 副本滚动更新到错误镜像观察，再 rollout undo。写出 readiness、liveness、Service selector 的输出证据。"
  },
  {
    "slug": "jenkins-cicd-declarative-pipeline",
    "title": "Jenkins 实操：声明式 Pipeline、凭据、制品与质量门禁",
    "category": "运维",
    "level": "中级",
    "tags": "Jenkins,Pipeline,CI/CD,Groovy,测试",
    "summary": "用 Jenkinsfile 串起 checkout→lint/test→构建镜像→部署，避免明文凭据与“构建绿但功能坏”，讲清代理、凭据和回滚。",
    "sources": [
      {
        "title": "Jenkins Pipeline 文档",
        "url": "https://www.jenkins.io/doc/book/pipeline/",
        "publisher": "Jenkins",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Jenkins LTS 更新日志",
        "url": "https://www.jenkins.io/changelog-stable/",
        "publisher": "Jenkins",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Jenkins 使用凭据",
        "url": "https://www.jenkins.io/doc/book/using/using-credentials/",
        "publisher": "Jenkins",
        "accessedAt": "2026-12-30"
      }
    ],
    "content": "# Jenkins：把“能重复通过的构建”写成代码\n\nCI（持续集成）在每次提交自动跑检查；CD（持续交付/部署）把通过检查的制品送到环境。Jenkins 老但真实项目大量在用。核心不是装多少插件，而是**干净环境、可复现命令、最少权限凭据、失败能定位、能回滚**。\n\n> 2026-12-30 官方 changelog 快照：每周更新线、LTS 2.580.3（2026-11-25）等；版本更新频繁，以官方页面与你们的升级窗口为准，别照抄历史教程中的旧 Jenkins 版本。\n\n## 1. 先看清四种对象\n\n- Controller：调度构建、界面/配置；尽量不要在 Controller 上跑重构建任务（安全与稳定性）。\n- Agent/Node：真正执行构建的机器/容器；需要相应 JDK、Docker 等工具。\n- Pipeline Job：按 Jenkinsfile 执行步骤；可存 Git 中，可审查、可分支。\n- Credentials：给特定任务使用秘密的受控引用；日志里不能输出值。\n\nPipeline 基础块：agent（在哪跑）、stages/steps（做什么）、environment（非密钥变量）、options（超时、构建保留）、post（成功/失败通知）。永远设置 `timeout(time: 20, unit: 'MINUTES')`，避免挂死的步骤占满队列。\n\n## 2. 最小 Jenkinsfile\n\n~~~groovy\npipeline {\n  agent any\n  options { timeout(time: 20, unit: 'MINUTES'); disableConcurrentBuilds() }\n  stages {\n    stage('Checkout') { steps { checkout scm } }\n    stage('Test') {\n      steps {\n        sh 'python -m venv .venv && .venv/bin/python -m pip install -r requirements.lock'\n        sh '.venv/bin/python -m pytest -q'\n      }\n    }\n    stage('Build image') {\n      when { branch 'main' }\n      steps { sh 'docker build -t orders-api:$BUILD_NUMBER .' }\n    }\n  }\n  post { always { junit testResults: 'reports/*.xml', allowEmptyResults: true } }\n}\n~~~\n\nWindows Agent 把 sh 改为 bat/powershell 并适配路径；跨平台建议在 Linux 容器中构建，减少环境差异。命令实际退出码非 0 时 sh 默认让 stage 失败——这是好事，不要用 `|| true` 吞失败。JUnit 报告字段若没配置生成就不会出现，不能把不存在当测试通过。\n\n## 3. 凭据、制品与部署\n\n不要写 `sh \"docker login -p 密码\"`，密码会出现在进程列表/日志。用 Jenkins Credentials 绑定，例如 `withCredentials([usernamePassword(credentialsId: 'registry-login', usernameVariable: 'REG_USER', passwordVariable: 'REG_PASS')])`，再用 `sh 'printf \"%s\" \"$REG_PASS\" | docker login ... -u \"$REG_USER\" --password-stdin'`。注意 Groovy 双引号会字符串插值，防御性避免直接拼密码；可屏蔽插件也别依赖为唯一防线。云部署优先短期 OIDC/工作负载身份，限制凭据只能推指定仓库/环境。\n\n制品唯一可追溯：用构建号/Git SHA 打 tag 并推镜像仓库，部署环境指定这个不可变 tag。构建产物保存策略与保留期要可见。部署到环境前人工批准（使用 input 或部署系统门禁）与自动失败回滚，重要环境不让 PR 分支直接部署。数据库迁移向前兼容，旧版本回滚不能撞坏新 schema。\n\n## 4. 触发、并发与排障\n\nSCM 轮询/Webhook 触发构建；PR 与 main 分支用差异策略：PR 必须 test/lint；main 可额外做镜像；发布用 tag。同分支并发可能互相覆盖部署，`disableConcurrentBuilds` 或部署锁避免；不同 PR 能隔离尽量并行。\n\n失败先点开该 stage 的 Console Output，再确认 agent 标签与工作目录是否可用、权限/磁盘、命令是否本地能复现。常见坑：shell 变量单双引号用错；只在桌面配置了系统环境而 Jenkins Agent 没有；测试在两次构建间共享缓存污染；构建成功后才发现镜像未推（docker tag 错）；jmeter/性能门禁结果不好却继续部署。让每个门禁都有明确的通过/失败判据。\n\n## 练习\n\nfork 一个示例项目，写 Jenkinsfile 让 PR 只跑 lint+test，main 构建镜像；故意让一个测试失败确认后续 stage 不运行；加 `timeout` 与 artifacts 记录；不用明文密码完成私有镜像仓库登录。验收时贴出一次成功和一次失败构建的 Console 证据。"
  },
  {
    "slug": "react-19-modern-patterns",
    "title": "React 19 实战：组件、状态、数据获取与测试",
    "category": "前端",
    "level": "入门 → 进阶",
    "tags": "React 19,Vite,TypeScript,Hooks,测试",
    "summary": "从 Vite+TypeScript 起一个可运行的 React 应用，讲清 props/state、不可变更新、Effect 边界、异步请求、列表 key 和常见性能坑。",
    "sources": [
      {
        "title": "React Learn",
        "url": "https://react.dev/learn",
        "publisher": "React",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "React Compiler",
        "url": "https://react.dev/learn/react-compiler",
        "publisher": "React",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "React 19.3 官方公告",
        "url": "https://react.dev/blog/2026/09/09/react-19-3",
        "publisher": "React",
        "accessedAt": "2026-12-30"
      }
    ],
    "content": "# React 现代基础：用状态推导界面，不让 DOM 自己打架\n\nReact 用组件函数把 props 和 state 变成 UI；state 改变，React 重新渲染组件并更新 DOM。它是声明式，不要手动 querySelector 改同一份内容。2026-12-30 官方公告显示最新版为 React 19.3.1（2026-09 发布）；新项目可用官方 Vite 或框架模板，按官方安装指南选，别把旧教程 CRA 默认当唯一方式。\n\n## 1. 起步与最小组件\n\n~~~bash\nnpm create vite@latest react-demo -- --template react-ts\ncd react-demo && npm install && npm run dev\nnpm test   # 模板可能需要 vitest 等配置，先读生成的 package.json\n~~~\n\n~~~tsx\nexport type Task = { id: number; title: string; done: boolean };\nexport function TaskRow({ task, onToggle }: { task: Task; onToggle: (id: number) => void }) {\n  return <label>\n    <input type=\"checkbox\" checked={task.done} onChange={() => onToggle(task.id)} />\n    <span style={{ textDecoration: task.done ? 'line-through' : 'none' }}>{task.title}</span>\n  </label>;\n}\n~~~\n\n组件是纯函数：同一 props/state 输出一致。组件内不要直接改 props；列表渲染的 key 用稳定 id，别用会变的数组下标（删除排序后状态会串）。条件渲染用三元/&&，0 && <p> 会渲染数字 0，判断 `items.length > 0`。事件处理传函数 `onClick={() => remove(id)}`，不是立即调用后的返回值。\n\n## 2. 状态提升与不可变更新\n\n~~~tsx\nimport { useState } from 'react';\nconst [tasks, setTasks] = useState<Task[]>([{id:1,title:'读 React 文档',done:false}]);\nfunction toggle(id: number) {\n  setTasks(prev => prev.map(t => t.id === id ? {...t, done: !t.done} : t));\n}\n~~~\n\nsetTasks 是批量异步的，不要立即读 tasks 期待新值；更新依赖旧值时用函数形式 prev。别改原对象/数组后 set 同一个引用，React 看不出变化。唯一有意义的派生值直接算（例如已完成数量 filter）；只有确实昂贵才 useMemo。React Compiler 1.0 已稳定，可用于自动优化组件，但不要靠“编译器会救”为每行加依赖错误。表单受控值必须绑定 `value` 和 `onChange`；想非受控用 ref 要明确。\n\n## 3. Effect 与数据请求：不要把所有逻辑塞 Effect\n\n只在和外部系统同步时用 useEffect（订阅、定时器、浏览器 API、网络请求）。能从 props/state 算出的别用 Effect 再 setState，否则容易多渲染和死循环。\n\n~~~tsx\nimport { useEffect, useState } from 'react';\nfunction TaskList() {\n  const [tasks, setTasks] = useState<Task[]>([]);\n  const [state, setState] = useState<'loading'|'ok'|'error'>('loading');\n  useEffect(() => {\n    const ctrl = new AbortController();\n    fetch('/api/tasks', {signal: ctrl.signal})\n      .then(async r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json() as Promise<Task[]>; })\n      .then(data => { setTasks(data); setState('ok'); })\n      .catch(e => { if (e.name !== 'AbortError') setState('error'); });\n    return () => ctrl.abort();\n  }, []);\n  if (state === 'loading') return <p>加载中…</p>;\n  if (state === 'error') return <p>加载失败，请重试</p>;\n  return <>{tasks.length ? tasks.map(t => <TaskRow key={t.id} task={t} onToggle={() => {}} />) : <p>暂无任务</p>}</>;\n}\n~~~\n\n依赖数组 [] 表示只挂载时执行一次；用到 props/state 就用进去。清理函数要撤销订阅和取消未完成请求，避免卸载后写状态/竞态覆盖。复杂缓存、重试、分页、mutations 可选用成熟数据请求库（如 TanStack Query）并在学习时理解其 staleTime 语义；不要过度造轮子。生产要根据接口形状校验数据，不把后端返回当已知类型。\n\n## 4. 组件组织、性能与可访问性\n\n把大页面拆成“输入区、列表、项”，通用 Card/Button 才抽到共享层；业务状态在一个父组件拥有并通过 props 下发，跨很远才考虑 Context/store。Context 更新会让消费组件重渲，按关注点拆。用 React DevTools Profiler 找出真慢的组件后再 `React.memo`；传不稳定回调导致 memo 无效时可稳定处理。输入长列表虚拟滚动、图片懒加载，先测再优化。\n\n可访问性不是附加项：label 关联 input、按钮用 button、表单错误用文本说明并关联 aria-describedby、模态框焦点管理且 Esc 关闭、图标按钮有 aria-label。颜色对比验证。默认不渲染 v-html 一类的危险 HTML 注入；必须展示富文本时使用经过配置的安全 Markdown 渲染器。\n\n## 5. 测试与交付\n\n用 Vitest + React Testing Library 按用户可见行为写测试：输入标题点添加后出现文本；点击完成 checkbox 状态变化；API 失败显示错误。测试桩 fetch 返回固定响应，别访问真实线上服务。`npm run build` 必须成功，产物部署到静态托管，开发 API 代理到后端，生产用同源反向代理并处理刷新回退到 index.html。\n\n常见坑：在 map 的每一项里定义组件导致每次重挂；useEffect 漏依赖或无限请求；把对象直接作为样式字符串；只在本地 dev 没代理到线上；错误吞掉一直显示空白。浏览器控制台与 Network 是排障入口。\n\n## 练习\n\n做一个可增删、筛选完成/未完成的待做列表，数据从 mock API 加载，写三种状态与至少两个交互测试；用 React DevTools 查看一次状态更新的渲染范围；在 1440 与 720 宽度下确认可用。完成后对照官方 Learn 的 Describing the UI、Adding Interactivity、Escape Hatches 三章再复盘。"
  },
  {
    "slug": "angular-signals-standalone",
    "title": "Angular 实战：standalone 组件、Signals、路由与 HttpClient",
    "category": "前端",
    "level": "进阶",
    "tags": "Angular,Signals,standalone,TypeScript,RxJS",
    "summary": "用 Angular 当前官方推荐的 standalone 与 Signals 组织应用：模板、控制流、计算状态、HttpClient、表单和网路测试。",
    "sources": [
      {
        "title": "Angular 文档",
        "url": "https://angular.dev/",
        "publisher": "Angular",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Angular Signals 指南",
        "url": "https://angular.dev/guide/signals",
        "publisher": "Angular",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Angular 版本发布表",
        "url": "https://angular.dev/reference/releases",
        "publisher": "Angular",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Angular Zoneless",
        "url": "https://angular.dev/guide/zoneless",
        "publisher": "Angular",
        "accessedAt": "2026-12-30"
      }
    ],
    "content": "# Angular：框架提供结构，把业务的依赖说清楚\n\nAngular 是 TypeScript 优先的完整前端框架，内置路由、表单、HTTP 客户端、依赖注入与测试工具。2026-12-30 查询官方版本页，当前活跃版本为 v22.3；教程可能在更新。Angular 21 已宣布 Signals、独立组件/无 Zone 等成为推荐现代化路径，v22 继续沿此。新项目用 CLI 创建，不要复制旧 NgModule + 手写乱依赖教程。\n\n## 1. 创建与独立组件\n\n~~~bash\nnpm install -g @angular/cli\nng new tasks-ui --style=css --routing --ssr=false\ncd tasks-ui && ng serve\nng test --watch=false\n~~~\n\n默认 standalone 组件：不要为了“模块感”声明 NgModule。通过 `imports` 引入需要的东西。组件的状态由 signal 承载，模板读 signal 自动追踪依赖。\n\n~~~ts\n// task-card.component.ts\nimport { Component, input, output } from '@angular/core';\nexport type Task = { id: number; title: string; done: boolean };\n@Component({\n  selector: 'app-task-card', standalone: true,\n  template: `\n    <label>\n      <input type=\"checkbox\" [checked]=\"task().done\" (change)=\"toggle.emit(task().id)\" />\n      {{ task().title }}\n    </label>`,\n})\nexport class TaskCardComponent {\n  readonly task = input.required<Task>();\n  readonly toggle = output<number>();\n}\n~~~\n\ninput()/output() 是 signal 风格契约；模板中用 task() 读取。父组件用 `&lt;app-task-card [task]=\"t\" (toggle)=\"toggle($event)\" /&gt;`。事件不要命名成原生 click，避免混淆。要双向绑定模型用 model()，不要为了快直接修改父 object。\n\n## 2. Signals 与派生状态\n\n~~~ts\nimport { Component, computed, signal } from '@angular/core';\n@Component({\n  selector: 'app-task-page', standalone: true, imports: [TaskCardComponent],\n  template: `\n    <p>已完成 {{ doneCount() }} / {{ tasks().length }}</p>\n    @for (t of tasks(); track t.id) {\n      <app-task-card [task]=\"t\" (toggle)=\"toggle(t.id)\" />\n    } @empty { <p>暂无任务</p> }\n    <button (click)=\"add()\">添加示例</button>`,\n})\nexport class TaskPageComponent {\n  tasks = signal<Task[]>([]);\n  doneCount = computed(() => this.tasks().filter(t => t.done).length);\n  toggle(id: number) { this.tasks.update(xs => xs.map(t => t.id===id ? {...t,done:!t.done}:t)); }\n  add() { this.tasks.update(xs => [...xs, {id: Date.now(), title: '新任务', done: false}]); }\n}\n~~~\n\ncomputed 是懒计算的派生值，读取时收集依赖，自动更新；别手动在多个地方改“完成数”。effect 用于同步外部副作用（localStorage 等），不要拿它当普通赋值。@if/@for 是内置控制流，track 用稳定 id 提高列表更新效率；旧 *ngIf/*ngFor 仍可见，但新代码优先内置语法。RxJS 处理事件流/防抖仍非常有用，Signal 与 Observable 可通过官方 interop 互转，别把普通数组也包装成流。\n\n## 3. 路由与 HttpClient\n\n~~~ts\n// app.routes.ts\nimport { Routes } from '@angular/router';\nexport const routes: Routes = [\n  { path: '', loadComponent: () => import('./home.component').then(m => m.HomeComponent) },\n  { path: 'tasks', loadComponent: () => import('./task-page.component').then(m => m.TaskPageComponent) },\n  { path: '**', redirectTo: '' },\n];\n~~~\n\n主入口 bootstrapApplication(AppComponent, {providers: [provideRouter(routes), provideHttpClient()]})。重定向到子路径时服务器要回退到 index.html（开发服务器会自动，生产 nginx 要配 try_files）。懒加载按页面拆 bundle，不在首屏加载所有管理面板。\n\n~~~ts\nprivate http = inject(HttpClient);\ntasks = signal<Task[]>([]);\nload() {\n  this.http.get<Task[]>('/api/tasks').subscribe({\n    next: rows => this.tasks.set(rows),\n    error: err => { this.error.set('加载失败'); console.error(err.status); },\n  });\n}\n~~~\n\n在 constructor 里调用 load() 或用 HttpResource/资源 API，要设置 loading/error 状态、避免重复发送。RxJS subscribe 返回 Subscription 可 cleanup；http.get 默认完成一次，不会像长连接一样长期泄漏。生产 API 要带认证/错误拦截器时统一做，别在每个组件拼 token。HttpClient 的泛型不校验运行时 JSON，后端变更要同步接口约定。\n\n## 4. 表单、变更检测与性能\n\n简单表单用 Reactive Forms（FormBuilder/FormControl），模板驱动在小型表单也可；FormGroup 的 valid 与错误信息显示要分开；提交前能控制 disabled 防双击。Angular 21 起 Signal Forms 作为新选择，历史项目和团队熟悉度很重要，学习时先会一种成熟方式，再对照官方 Signal Forms 文档评估迁移。\n\n当前推荐 zoneless：不再依赖 Zone.js 猴子补丁检测异步。使用 signal 后状态变化会通知视图；用第三方事件或手动核心变量时需明确通知策略。升级时按官方更新指南逐步测试，不直接关 zone 寄希望它不出问题。OnPush 和 track 有助于控制渲染，但优先测性能而不是盲加。\n\n## 5. 测试与部署\n\n用 TestBed 或组件 harness 写测试：component fixture 创建组件、设置 input、点击触发事件，验证 DOM；HttpClient 用 HttpTestingController 假响应，成功/失败各测一个。运行 `ng test`、`ng build`，把 dist 部署到静态服务器；API 代理/环境配置按官方应用构建文档。不要在生产 bundle 里放密钥。可访问性同样适用于 Angular：label、按钮语义、键盘焦点、错误文字要齐全。\n\n练习：给 tasks 增加筛选 all/active/done（computed）、HTTP 加载与失败重试按钮；写两个组件测试；用 track 保持列表状态并确认删除中间项不会串。"
  },
  {
    "slug": "mobile-app-selection-and-practice",
    "title": "移动端开发实战：Kotlin、SwiftUI、Flutter 与 React Native 怎么选",
    "category": "移动端",
    "level": "入门 → 进阶",
    "tags": "Android,iOS,Kotlin,SwiftUI,Flutter,React Native",
    "summary": "从第一屏到网络请求、权限、离线、发布，比较四条真实移动开发路线的学习成本、适用团队和最小可运行例子。",
    "sources": [
      {
        "title": "Android 开发者文档",
        "url": "https://developer.android.com/docs",
        "publisher": "Android",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "SwiftUI Tutorials",
        "url": "https://developer.apple.com/tutorials/swiftui",
        "publisher": "Apple",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "Flutter 文档",
        "url": "https://docs.flutter.dev/",
        "publisher": "Flutter",
        "accessedAt": "2026-12-30"
      },
      {
        "title": "React Native 文档",
        "url": "https://reactnative.dev/docs/getting-started",
        "publisher": "Meta",
        "accessedAt": "2026-12-30"
      }
    ],
    "content": "# 移动端：先选交付方式，再学框架 API\n\n真正做 App 要面对五个部分：语言与 UI 框架、平台运行环境与开发工具、状态与网络、设备权限与离线、应用商店/企业分发与签名。**如果只需要一个内部表单或网页，移动端响应式网页/PWA 可能最快；要深度用 Bluetooth、后台任务、稳定离线与商店审核，原生或成熟跨平台框架更稳。** 不要被框架口号决定。\n\n## 1. 四条路线对比\n\n| 路线 | 语言/框架 | 强项 | 学习前要有的准备 |\n|---|---|---|---|\n| Android 原生 | Kotlin + Jetpack Compose | Android 深度能力、Material | Android Studio、Gradle、Kotlin |\n| iOS 原生 | Swift + SwiftUI | Apple 生态体验、系统集成 | macOS + Xcode（Windows 写不了正式构建） |\n| Flutter | Dart + widget + Skia/Impeller | 一套代码 iOS/Android，UI 一致 | Dart 语言、原生打包机制 |\n| React Native | JS/TS + React + 原生桥 | 复用 React 知识，混合原生模块 | Node、Metro、原生工程 |\n\n官方文档：Android developer.android.com/docs（Compose 入门），SwiftUI developer.apple.com/tutorials/swiftui（Xcode），Flutter docs.flutter.dev（当前稳定版查询官方 release notes），React Native reactnative.dev/docs/getting-started。版本升级快，今天建项目用官方工具生成，再读相应版本的迁移指南。\n\n## 2. Android Jetpack Compose 最小界面\n\n~~~kotlin\n// Kotlin 伪代码，按新版 Android Studio Compose 模板调整导入\n@Composable\nfun Greeting(name: String, modifier: Modifier = Modifier) {\n    Text(text = \"你好，$name\", modifier = modifier.padding(16.dp))\n}\n@Composable\nfun Counter() {\n    var count by rememberSaveable { mutableIntStateOf(0) }\n    Column(Modifier.padding(16.dp)) {\n        Text(\"计数：$count\")\n        Button(onClick = { count++ }) { Text(\"加一\") }\n    }\n}\n~~~\n\nCompose 写 UI 是函数和状态，状态用 remember 记，跨重建要 rememberSaveable；不要在 Composable 内直接传网络请求副作用，用 ViewModel 的 stateFlow/State 管理，collectAsStateWithLifecycle 渲染。权限不是 manifest 写了自动拥有：相机/位置要运行时请求并解释，敏感权限按最小化，拒绝/永久拒绝要有引导。网络在 IO 调度器用 Retrofit/OkHttp 并处理无网与错误，别在主线程阻塞。\n\n## 3. SwiftUI 与跨平台示例\n\nSwiftUI 用 struct View + @State/@Binding 等描述界面；在 macOS Xcode 新建 App 模板后最小代码：\n\n~~~swift\nstruct CounterView: View {\n    @State private var count = 0\n    var body: some View {\n        VStack(spacing: 12) {\n            Text(\"计数：\\(count)\")\n            Button(\"加一\") { count += 1 }\n        }.padding()\n    }\n}\n~~~\n\nFlutter 用 Dart 和 widget 树，StatefulWidget 配 setState 或选用 Riverpod/Bloc 等状态方案；一个最小例子：\n\n~~~dart\nclass CounterPage extends StatefulWidget {\n  const CounterPage({super.key});\n  @override State<CounterPage> createState() => _CounterPageState();\n}\nclass _CounterPageState extends State<CounterPage> {\n  int count = 0;\n  @override Widget build(BuildContext context) => Scaffold(\n    body: Center(child: Column(children: [\n      Text('计数：$count'),\n      ElevatedButton(onPressed: () => setState(() => count++), child: const Text('加一')),\n    ])),\n  );\n}\n~~~\n\nReact Native 用函数组件和 React hooks，核心组件 View/Text/FlatList，样式用 StyleSheet，不是 HTML 标签；第三方原生依赖常需要重新 prebuild/编译，不要把它当纯网页。Flutter 的 Dart 空安全、async/await 与 widget rebuild 要按基础学习；RN 的 React 知识与 Web 不完全相同（例如不存在 DOM）。\n\n## 4. 网络、权限、离线与测试\n\n- 请求：用各自 HTTP 客户端封装 baseURL、超时、鉴权与统一错误。错误分无网、超时、服务端4xx/5xx；不要让所有失败都显示“未知错误”。令牌别放日志/硬编码，优先系统 Keychain/Keystore 的封装。WebView 加载外链要考虑白名单与隐私。\n- 权限：最小化请求次数和范围，按实际需要请求；被拒绝时功能降级而不是闪退。相机/相册在模拟器上可能没有真实数据，要真机验收。处理应用退后台被系统回收恢复状态。\n- 离线：本地数据库/SQLite 或偏好存储缓存必需数据；写操作加可重试队列，设计冲突与幂等键。离线缓存必须有清除/过期与隐私删除。图片压缩再上传，大列表分页或虚拟化；电量/流量意识。\n- 测试：业务纯函数单元测试 + 关键流程 widget/UI 测试；分别在真机/模拟器验证权限、深链、旋转/字号、慢网与断网。Firebase/应用崩溃平台或本地日志能帮定位但不能代替测试。\n\n## 5. 发布与学习路线\n\nAndroid 发布需签名、生成 AAB、商店/内部分发；iOS 需 Apple Developer、证书/描述文件与 App Store Connect；Flutter/RN 还要会处理各自插件和商店审核隐私标签。构建可在 CI 自动完成，签名密钥不能提交仓库。商店拒绝常见于缺隐私说明、权限滥用、测试账号不可用；按官方商店政策检查。\n\n建议先做同一个“待办 + 联网读取天气 + 离线缓存”小项目，再决定深入：Android 学者读 Compose 与 ViewModel，iOS 学 SwiftUI 状态与 URLSession，跨平台者读各自文档的架构和部署。如果团队没有人能维护 iOS 签名/Xcode，别假设 Flutter 能省掉发布成本；写下来哪种方案由谁维护，比追热点重要。"
  }
]

MODEL_BOARD: dict = {
  "version": "2026-12-30.1",
  "asOf": "2026-12-30",
  "title": "AI 模型对比：看原生分，不混算",
  "intro": "这里只摘录有出处的公开榜单快照。不同榜单测量对象不同：能力评测、用户盲测偏好、专项任务不能相加成一个总分，也不能保证适合你的业务。请点开来源，并用自己的真实任务做小规模评测。",
  "updateNote": "分数是历史快照，不是实时；点联网核对可查看最新检索线索，核对结果不会自动替换静态榜单。",
  "boards": [
    {
      "id": "aa-intelligence-v5-1-1",
      "name": "Artificial Analysis Intelligence Index",
      "shortName": "AA 智能指数",
      "metric": "综合指数",
      "unit": "分",
      "scoreLabel": "AA Index",
      "sourceName": "Artificial Analysis",
      "sourceUrl": "https://artificialanalysis.ai/",
      "snapshotDate": "2026-12-27",
      "version": "v5.1.1",
      "description": "Artificial Analysis 用多组评测（含推理、编程、终端任务等）汇总的智能指数，分数越高能力倾向越强。不是聊天体验评分，也不是价格。",
      "caveat": "同厂商有不同变体/推理档位，表中标注来自公开报道/聚合页，仅列已核对的头部模型；未列不等于差。",
      "sources": [
        {
          "title": "Artificial Analysis 官网",
          "url": "https://artificialanalysis.ai/"
        },
        {
          "title": "Claude Opus 5.6 / Sonnet 5.6 公告（2026-12-21）",
          "url": "https://artificialanalysis.ai/articles/claude-opus-5-6-and-sonnet-5-6"
        },
        {
          "title": "Intelligence Index v5.1 说明",
          "url": "https://artificialanalysis.ai/pt/articles/artificial-analysis-intelligence-index-v5-1"
        },
        {
          "title": "BenchGecko 指数聚合页",
          "url": "https://benchgecko.ai/benchmark/aa-intelligence-index-v5-1-1"
        }
      ],
      "rows": [
        {
          "rank": 1,
          "model": "Claude Opus 5.6（Max）",
          "vendor": "Anthropic",
          "score": 65.2,
          "note": "AA 官方公告称 Opus 5.6 max 在该指数排名第1"
        },
        {
          "rank": 2,
          "model": "Claude Fable 5.2",
          "vendor": "Anthropic",
          "score": 61.9,
          "note": "AA 公告/聚合榜快照"
        },
        {
          "rank": 3,
          "model": "GPT-6.3 Astra",
          "vendor": "OpenAI",
          "score": 61.5,
          "note": "聚合榜快照"
        },
        {
          "rank": 4,
          "model": "Gemini 4 Neon",
          "vendor": "Google",
          "score": 59.4,
          "note": "聚合榜快照"
        }
      ]
    },
    {
      "id": "lmarena-overall",
      "name": "LMArena 综合偏好 Elo",
      "shortName": "Arena Elo",
      "metric": "Elo 评分",
      "unit": "Elo",
      "scoreLabel": "Elo",
      "sourceName": "LMArena / 周榜转引",
      "sourceUrl": "https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset",
      "snapshotDate": "2026-12-27",
      "version": "公开周榜（2026-12-21 至 12-27）",
      "description": "LMArena 让用户对两个模型的同名对话盲评，按投票拟合相对 Elo。分高表示在用户偏好盲测中表现好，不等于真实任务准确率。",
      "caveat": "Elo 与 AA 指数单位不同，不能相加或直接比大小；模型名后的档位不同会影响分数，误差范围约 ±10。",
      "sources": [
        {
          "title": "LMArena 官方榜单数据集（HF）",
          "url": "https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset"
        },
        {
          "title": "2026-12-28 周榜报道（凤凰网科技）",
          "url": "https://tech.ifeng.com/c/8zE5ARuXwfY"
        }
      ],
      "rows": [
        {
          "rank": 1,
          "model": "GPT-6.3 Astra（Max）",
          "vendor": "OpenAI",
          "score": 1552,
          "note": "公开周榜转引 ±10；分数取自二维偏好评测"
        },
        {
          "rank": 2,
          "model": "Gemini 4 Carbon（High）",
          "vendor": "Google",
          "score": 1529,
          "note": "公开周榜转引"
        },
        {
          "rank": 3,
          "model": "Gemini 4 Argon（High）",
          "vendor": "Google",
          "score": 1523,
          "note": "公开周榜转引"
        },
        {
          "rank": 4,
          "model": "Gemini 4 Neon（xHigh）",
          "vendor": "Google",
          "score": 1518,
          "note": "公开周榜转引"
        },
        {
          "rank": 5,
          "model": "Muse Wonder（Max）",
          "vendor": "—",
          "score": 1514,
          "note": "公开周榜转引"
        },
        {
          "rank": 6,
          "model": "Claude Fable 5.2（Max）",
          "vendor": "Anthropic",
          "score": 1505.3,
          "note": "公开周榜转引"
        }
      ]
    },
    {
      "id": "aa-lcr",
      "name": "AA-LCR 长上下文推理",
      "shortName": "AA-LCR",
      "metric": "正确率",
      "unit": "%",
      "scoreLabel": "通过率 %",
      "sourceName": "BenchLM 转引 Artificial Analysis",
      "sourceUrl": "https://benchlm.ai/benchmarks/lcr",
      "snapshotDate": "2026-12-30",
      "version": "抓取快照",
      "description": "长上下文推理任务上的通过率，适合需要读长报告、长合同的场景参考。它是专项指标，不是整体智能排序。",
      "caveat": "数字来自二次聚合页，未在 AA 官网逐项复核；仅列页面可见头部三项，不合成总体分。",
      "sources": [
        {
          "title": "BenchLM AA-LCR 聚合页",
          "url": "https://benchlm.ai/benchmarks/lcr"
        },
        {
          "title": "Artificial Analysis 官网",
          "url": "https://artificialanalysis.ai/"
        }
      ],
      "rows": [
        {
          "rank": 1,
          "model": "Kimi K3",
          "vendor": "Moonshot AI",
          "score": 88.7,
          "note": "BenchLM 聚合页快照"
        },
        {
          "rank": 2,
          "model": "Step 5 Preview",
          "vendor": "阶跃星辰",
          "score": 88.3,
          "note": "BenchLM 聚合页快照"
        },
        {
          "rank": 3,
          "model": "Kimi K3.1 Pro",
          "vendor": "Moonshot AI",
          "score": 86.3,
          "note": "BenchLM 聚合页快照"
        }
      ]
    }
  ],
  "methodNotes": [
    "看总能力倾向：先看 AA Intelligence Index 原生分及版本。",
    "看大众对话偏好：看 Arena Elo，并注意置信区间、档位与时间。",
    "专项能力：看 LCR、编程、成本等对应评测，不用综合榜代替。",
    "选你自己的模型：写 10–30 个真实任务，记录正确性、耗时、成本、是否需工具；小规模 Eval 比榜单可靠。"
  ]
}
