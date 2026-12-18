# DeerFlow 深度拆解：Super Agent Harness、运行链路与多智能体支撑

> 面向中文开发者与产品学习者的源码阅读笔记，基于 2026-12-18 的本地源码快照。路径相对 `deer-flow-source/`。这是一份静态源码解读，不是部署验收，也没有发起任何模型或联网请求。

## 0. 结论、证据与读法

**一句话**：DeerFlow 2.x 是一套以 LangChain/LangGraph 为执行内核的 **Super Agent Harness**：引导 Agent（lead agent）通过 `create_agent` 组图，中间件负责上下文、记忆、审批、摘要、预算、子智能体限额；Gateway 负责线程、运行、SSE、鉴权与线程级沙箱；前端和 IM 是它的消费者。它不再是 v1 的固定“计划 → 搜索 → 写报告”流水线，而是**由可配置工具、技能、子智能体和状态驱动的通用 agent harness**。

| 证据项 | 快照事实 |
|---|---|
| 快照识别 | `deer-flow-source/`；**没有 `.git` 目录**，因此无法给出 commit hash；只能用版本号作为快照标识 |
| 版本 | `backend/pyproject.toml:1-4` 为 `version = 2.3.0-dev`；`frontend/package.json:3`、`deploy/helm/deer-flow/Chart.yaml:5-6` 同日版 |
| 许可 | 根 `LICENSE:1-4` 为 MIT，版权声明含 `Bytedance Ltd` 与 `2025-2026 DeerFlow Authors` |
| README 定位 | `README.md:10`：开源 Super Agent Harness，编排 sub-agents、memory、sandboxes 与可扩展 skills |
| 代际 | `README.md:14-15`：2.0 是重写，和 v1 不共享代码；1.x 分支才是旧的 Deep Research |
| 运行要求 | `README.md:3-4`：Python 3.12+、Node 22+ |
| 部署一致性与日期 | 未验证线上镜像；快照日期为 2026-12-18，2.3.0-dev 是开发版本的标识，不能当作已发布 tag |

**如何阅读**：先读第 1 节区分“v1 旧故事”与“2.x 真实结构”，再沿第 3 节追一条 `POST /api/threads/{thread_id}/runs/stream`；读第 4 节理解 middleware 这张真正的“流程图”；最后看第 8、9 节的安全边界和第 12 节的 Self 迁移取舍。

## 目录

1. [项目定位与版本边界](#1-项目定位与版本边界)
2. [整体架构与模块地图](#2-整体架构与模块地图)
3. [一次 AI 请求到输出的完整链路](#3-一次-ai-请求到输出的完整链路)
4. [模型、工具与工具调用循环](#4-模型工具与工具调用循环)
5. [Agent、专家映射、子智能体与技能](#5-agent专家映射子智能体与技能)
6. [上下文、记忆、状态与压缩](#6-上下文记忆状态与压缩)
7. [流式事件与断线恢复](#7-流式事件与断线恢复)
8. [沙箱与执行](#8-沙箱与执行)
9. [持久化、可观测性与安全边界](#9-持久化可观测性与安全边界)
10. [关键能力与能力边界](#10-关键能力与能力边界)
11. [来源与许可](#11-来源与许可)
12. [能迁移到 Self 什么，不能照搬什么](#12-能迁移到-self-什么不能照搬什么)
13. [术语表](#13-术语表)
14. [学习路线与动手检查](#14-学习路线与动手检查)
15. [学习自测](#15-学习自测)
16. [不确定性与未验证项](#16-不确定性与未验证项)

## 1. 项目定位与版本边界

### 1.1 它解决什么问题

DeerFlow 想做一个可自托管的通用 agent 平台：能读知识、调工具、开子智能体、把产出写进沙箱并在线程里长期维持状态；还可以加载技能（skills）和 MCP 工具。`README.md:10` 的定性词是 **open-source super agent harness**，而不是“research workflow”。

服务拓扑来自仓库根 `AGENTS.md` 的 Service topology 表：

| 服务 | 端口 | 职责 |
|---|---:|---|
| Nginx | 2026 | 单一入口；提供前端并把 `/api/*` 转给 Gateway |
| Gateway | 8001 | FastAPI、REST API、内嵌 agent runtime |
| Frontend | 3000 | Next.js 界面 |
| Provisioner | 8002 | 可选，仅 provisioner 或 Kubernetes 沙箱需要 |

仓库分为 `backend/packages/harness/`（可发布包 `deerflow-harness`，import `deerflow.*`）、`backend/app/`（Gateway 与 IM channels，import `app.*`）、`frontend/`、`docker/`、`deploy/helm/`、`skills/`、`contracts/`、`examples/`。尤其要记住硬边界：**harness 不得 import `app`**，`tests/test_harness_boundary.py` 在 CI 中强制（`backend/AGENTS.md`；`backend/packages/harness/deerflow/AGENTS.md`）。

### 1.2 v1 与 2.x：先纠正旧印象

`README.md:14-15` 明说 2.0 是 ground-up rewrite，与 v1 不共享代码，1.x 分支才是旧的 Deep Research。因此：

- **2.x 没有硬编码的“规划节点 → Tavily 搜索节点 → 报告节点”固定图**。本文作者在通读完 `backend/packages/harness/deerflow/agents/factory.py` 的装配、`lead_agent/agent.py` 的 lead 构建和 `subagents/` 后可确认：lead agent 是一张由 `langchain.agents.create_agent` 生成的 agent 图，工具由配置决定。
- **Search、Plan、Report 是“能力/机会”不是“必经流程”**：`community/tavily/tools.py:78` 有 `web_search_tool`、`:122` 有 `web_fetch_tool`；Tavily 只是搜索 provider 之一，同目录还有 ddg_search、firecrawl、image_search、jina_ai；Todo 中间件（`agents/middlewares/todo_middleware.py:556`）负责计划型待办，但不是独立的 planner 节点；最后的“报告”其实可以是 lead 的最终消息或 workspace 产物，而不是专用 report 节点。

### 1.3 何时用“研究流程”视角读它

如果你的目标是把 DeerFlow 当作“多智能体研究助手”的参考，可以这样映射：**检索**=web_search 工具 + 可插入的搜索 provider；**计划**=lead 的 todo 工具 + middleware；**并行研究**=`task` 子智能体（由 lead 发起并等待）或 `batch_task` 持久批次；**报告**=lead 汇总，或把文件写入 outputs 的自定义技能。没有证据支持“DeerFlow 2.x 一定会先做某事再写某文档”，写方案时不要把它讲成固定 SLA。

## 2. 整体架构与模块地图

### 2.1 分层文字图

```text
Next.js / IM / HTTP client / scripts (DeerFlowClient)
      │ /api/* → nginx 2026 → Gateway FastAPI 8001
      ▼
app/gateway（authn/z、threads、runs、SSE、沙箱 API、artifacts、chat）
      ▼
deerflow.runtime（RunManager、RunStore、stream bridge、checkpointer、events）
      ▼
deerflow.agents（lead agent 工厂 + middleware 链）
      ├─ tools / skills / MCP / community providers
      ├─ subagents（task / batch_task）
      ├─ memory（DeerMem 等）与 summaries
      ▼
LangChain create_agent + LangGraph graph / checkpoint
      ▼
deerflow.sandbox → local 或远端 provider（文件、bash、挂载）
      ▼
后缀可换：SQLite / PostgreSQL / Redis / 各家 sandbox
```

`deerflow.runtime` 是平台心脏，不是“工具包”：它把一次 run 的生命周期（admission → worker → checkpoint → terminal commit）做成可审计的状态机；`app/gateway` 是它的 HTTP 门面。`frontend` 只通过 API 消费，不 import Python。

### 2.2 模块速查

| 路径 | 负责 | 代表符号/文件 |
|---|---|---|
| `backend/packages/harness/deerflow/agents/factory.py` | agent 组装公共工厂 | `create_deerflow_agent`（`:73`）、`_assemble_from_features`（`:211`） |
| `.../deerflow/agents/lead_agent/agent.py` | lead 的单入口与描述符 | `make_lead_agent`（`:937`）、`assemble_lead_agent`（`:942`） |
| `.../deerflow/models/factory.py` | 模型工厂 | `create_chat_model`（`:618`） |
| `.../deerflow/tools/tools.py` | 可用工具清单 | `get_available_tools`（`:163`） |
| `.../deerflow/mcp/` | MCP 客户端与连接池 | `client.py:33`、`session_pool.py:213 MCPSessionPool` |
| `.../deerflow/middlewares/` | 横切行为：memory、摘要、预算、审批… | 下节列表 |
| `.../deerflow/subagents/` | 委派、容量、结果合同 | `SubagentExecutor`（`executor.py:991`）、`SubagentRuntime`（`runtime.py:22`） |
| `.../deerflow/runtime/runs/` | run 准入/worker/状态 | `RunRecord`（`manager.py:278`）、`RunManager`（`:390`）、`run_agent`（`worker.py:1154`） |
| `.../deerflow/runtime/stream_bridge/` | 生产者到 SSE 的有界流桥 | memory / redis 实现 |
| `.../deerflow/sandbox/` | 沙箱接口与共享策略 | 路径、租约、下载、env |
| `backend/app/gateway/` | HTTP 服务、权限、run 路由 | `routers/thread_runs.py`、`services.py` |
| `backend/packages/extension-api/` | 扩展公共契约 | `deerflow-extension-api` |
| `frontend/` | Next.js UI；`useStream` 消费 SSE | `frontend/src/core/api/stream-mode.ts` |

### 2.3 为什么“中间件链”就是架构图

`agents/factory.py` 的 docstring（`:222-249`）规定了必守的 middleware 顺序，`_assemble_from_features` 在 `:211` 实施；实际 final call 是 `langchain.agents.create_agent`（`:195-203`）。可以把顺序背成四段：

1. **输入/环境准备**：ThreadData → Uploads → Sandbox →（PII 可选）→ DanglingToolCall → Guardrail → ToolErrorHandling → DurableContext；
2. **上下文整形**：SystemMessageCoalescing → Summarization → Todo → Title → Memory → ViewImage → SubagentLimit → LoopDetection → TokenBudget → ModelContentCompatibility；
3. **澄清**：Clarification 放最后；
4. 横切的审批（`ToolApprovalMiddleware`）在中间按配置插入，不是“模型自己决定是否问用户”。

具体类与行号见 4.2 的表。**这是一种可排列组合的行为管线**：加一个中间件就改一次模型上下文；删掉一个就少一个能力，不需要重画业务流程 DAG。

## 3. 一次 AI 请求到输出的完整链路

### 3.1 Gateway 的 async / SSE 主路径

1. **路由**：`POST /api/threads/{thread_id}/runs/stream` 在 `backend/app/gateway/routers/thread_runs.py:1387`；`@require_permission("runs", "create", owner_check=True, require_existing=True)`（`:1388`）先做权限/所有权校验。响应是 `StreamingResponse`（`:1424`），`Content-Location` 指向规范的 run URL（`:1439`）。
2. **准入**：`:1405` 调 `start_run_reporting_reuse(...)`（定义在 `backend/app/gateway/services.py:2656`）。准入里会校验 thread id（`:2706`）、拒绝 metadata 中的敏感字段（`:2713-2716`）、规范化 stream modes（`:2720`）、用 `asyncio.to_thread` 读 `AppConfig`（`:2726`，避免阻塞事件循环）、处理幂等键/重放/队列、统计权限门槛（`:2692-2699`）。
3. **RunRecord 落盘**：`RunManager` 在 `runtime/runs/manager.py:390`，`RunRecord` 在 `:278`；`manager.py:1151-1182` 的 `create` 会生成 uuid、写 RunStore、登记内存索引。**生产路径**走 `create_or_reject`（`:2389`）与单写栅栏 `reserve_thread_operation`（`:2826`），避免两个并发 run 同线程争写。
4. **后台 worker 启动**：`services.py:3133` 的 `run_after_metadata` 包住实际调用，`:3318` 调 `run_agent(...)`，`:3514` 把它 `asyncio.create_task(worker)`。这意味着 HTTP 连接只负责订阅和输出，**run 生命周期独立于连接**。
5. **agent 执行**：`run_agent` 签名在 `runtime/runs/worker.py:1154`；它从 `RunContext` 取 checkpointer、store、event_store；对 lead 的 `LeadAgentAssembly` 用 `_agent_graph`（`:890`）unwrap；最后用 `agent.astream(input_payload, config=..., stream_mode=single_mode)`（`:1920`，多模式合并路径在 `:1965`）驱动 LangGraph。stream modes 用 `to_langgraph_stream_modes` 归一（`:1353-1355`）。
6. **事件给流桥**：worker 持续把 chunk 发布到 `StreamBridge`；Gateway 的 `sse_consumer`（`backend/app/gateway/services.py:3779`）订阅，经 `format_sse`（`:255`）序列化成 SSE 事件（`event:` 行写事件名、`data:` 行写 JSON，再接空行）。桥支持 `Last-Event-ID` 重连、心跳、多个订阅者 fan-out（`backend/docs/STREAMING.md:146-149`）。
7. **前端消费**：浏览器拿到 SSE 后按事件名累积正文、更新 todos/artifacts 等 UI。LangGraph SDK 读 `Content-Location` 取 run id，`frontend/src/core/api/stream-mode.ts` 定义支持的 mode。

压缩成一条线：

```text
POST /api/threads/{id}/runs/stream
→ require_permission → start_run_reporting_reuse
→ RunManager.create_or_reject → RunStore + 线程单写租约
→ asyncio.create_task(worker) → run_agent → agent.astream stream_mode=[values,messages,custom]
→ StreamBridge publish → sse_consumer → SSE → frontend / IM
→ RunRecord terminal commit + run_event_store 追加记录
```

### 3.2 三条容易忽略的语义

- **连接断开不等于终止 run**：`on_disconnect` 是请求级模式（`body.on_disconnect`，services.py:2733），创建者默认可因断连取消，**重用同一 run 的后来订阅者不得取消它**（`thread_runs.py:1430-1433`）。真正取消走 `POST .../runs/{run_id}/cancel`（`:1652`）。
- **幂等不是去重 SQL**：`start_run_reporting_reuse` 会对比已存的请求摘要；相同 `Idempotency-Key` 但请求不同就 409（services.py:3461-3464），重放同请求复用原 `RunRecord`。HTTP 层的 key 作用域是 owner + thread（Gateway AGENTS）。
- **多个 Gateway worker**：内存 RunRecord 只在持有它的 worker；跨进程取消/takeover/orphan recovery 用 RunStore 的 CAS 与租约；多 worker 部署必须把 `run_events.backend` 设为 `db`。流桥如果是内存实现，就无法跨进程续读；Redis 桥开启跨进程路径。

### 3.3 第二条路：嵌入式 DeerFlowClient

`backend/packages/harness/deerflow/client.py:187` 的 `DeerFlowClient` 允许 Jupyter、脚本、测试绕过 HTTP，直接拿到 LangChain 原生对象：`stream` 在 `:929`、`chat` 在 `:1399`。`backend/docs/STREAMING.md:9` 特别强调两条路径**不能合并**：Gateway 需要 async/HTTP SSE/JSON 序列化，Client 是 sync/in-process/原生类型；`chat()` 还要做 O(n) 的 delta 累加（`:210` 起）。学习时不要拿 Client 的返回值设计 HTTP 契约。

## 4. 模型、工具与工具调用循环

### 4.1 Agent 图与模型

`deerflow.agents:make_lead_agent` 是 `langgraph.json` 的发布入口（`agents/AGENTS.md`），实现是延迟 wrapper（`agents/__init__.py:20`）；Gateway 用 `assemble_lead_agent`（`lead_agent/agent.py:942`）拿图加描述符与 effective model。SDK 层另有 `create_deerflow_agent`（`agents/factory.py:73`）作为公共工厂。图由 `langchain.agents.create_agent` 创建（factory.py:195-203），所以**模型 ↔ tool_calls ↔ ToolMessage ↔ 再入模型**的循环由 LangChain/LangGraph 驱动，DeerFlow 没有在 `run_agent` 里手写 while。

模型统一在 `models/factory.py:618` 的 `create_chat_model(name: str | None = None, thinking_enabled: bool = False, ...)` 构建。`thinking_enabled` 是显式参数，不是猜字符串；subagent 的推理设置也不会从父级隐式继承（`subagents/AGENTS.md`），没设就是 off。

### 4.2 中间件：流程真正的执行顺序

| 顺序/阶段 | 类 | 文件与行号 | 主要作用（读源码名与文档归纳） |
|---|---|---|---|
| 环境 | ThreadData / Uploads / Sandbox middleware | `agents/factory.py:222-249` 排序 | 把线程数据、上传物、沙箱句柄装进 state |
| 健壮性 | DanglingToolCall / Guardrail / ToolErrorHandling | 同上 | 清理悬空 tool call；自定义 guard；把工具异常转成模型能读的消息 |
| 持久上下文 | `DurableContextMiddleware` | `middlewares/durable_context_middleware.py:635` | 固定、可重放的 durable context 快照；技能上下文跨压缩保存 |
| 摘要 | `DeerFlowSummarizationMiddleware` | `middlewares/summarization_middleware.py:188` | 上下文超阈值时摘要；有 memory flush hook |
| 计划/标题 | `TodoMiddleware`、`TitleMiddleware` | `todo_middleware.py:556`、`title_middleware.py:40` | todo 工具与首条标题生成 |
| 记忆 | `MemoryMiddleware` | `middlewares/memory_middleware.py:160` | 记忆注入与回合后捕获 |
| 图片 | `ViewImageMiddleware` | `view_image_middleware.py:33` | 把用户/工具图片转为可看的上下文 |
| 资源节制 | `SubagentLimitMiddleware`、`LoopDetectionMiddleware`、`TokenBudgetMiddleware` | `loop_detection_middleware.py:408`、`token_budget_middleware.py:94` | 子任务并发上限、循环检测、token 预算 |
| 兼容/澄清 | `ModelContentCompatibility`、`ClarificationMiddleware` | `clarification_middleware.py:75` | 模型厂商内容块兼容；澄清问题 |
| HITL | `ToolApprovalMiddleware` | `middlewares/approvals/middleware.py:60` | 原生工具审批、interrupt/resume；见 4.3 |

注意：该顺序包含“按 feature 开启”的中间件；不要理解为所有部署都启用。PII 中间件仅在启用时插在 DurableContext 之前（`factory.py:289-292`）。

### 4.3 HITL、无人值守与工具审批

DeerFlow 有两个正交机制，别混：

1. **RunInteractionPolicy**（`agents/interaction_policy.py`，由 `docs/RUN_INTERACTION_POLICY.md` 说明）：统一决定 lead 的工具可见性、澄清、沙箱网络审批、提示引导。显式 interaction mode 分 interactive 与 scheduled / webhook / autonomous；后三种被视为无人值守：**不能等人类**，要写清假设或以结构化 `BLOCKED` 结束。显式 `interaction_mode` 优先；旧的 `non_interactive`、`channel_name=github`、`disable_clarification` 只是兼容回退。未知显式 mode 是配置错误。
2. **HITL tool approval**：独立的可选项（Ask / Auto / Full 与 deny/ask 红线及 operator ceiling）。原生工具调用暂停用 LangGraph interrupt；durable run 进入 `waiting_for_input`。**恢复（resume）是一次 CAS**，绑定待批准动作的 request id；重复或过期的批准返回 409 而不是“approve 一切”。Auto 模式另起一个**无工具的 reviewer**，只看原始用户意图与准确绑定的一次操作，结论可 checkpoint；不明确就回到人。空、缺失或重复的 tool-call id 会先被剥离并留下可见拒绝说明，**绝不会为此建立暂停**。`waiting_for_input` 不是终态成功/失败，goal/delivery 检查必须保留暂停语义。

`approvals/reviewer.py:39` 有 `ReviewVerdict`，`approvals/store.py:19` 是 `ApprovalStore`，`approvals/runtime.py:13` 是 `ApprovalRuntime`。子智能体遇到待定沙箱网络审批一律拒绝（因为没人能回答）。

### 4.4 可用工具的组装

`get_available_tools`（`deerflow/tools/tools.py:163`）汇总内置工具与配置工具；`deerflow/mcp/tools.py` 用 `langchain_mcp_adapters.client.MultiServerMCPClient`（`:1187`）接入 MCP，参数来自 `mcp/client.py:33 build_server_parameters` 与 `:84 build_servers_config`，会话池是 `mcp/session_pool.py:213 MCPSessionPool`，有 `:106 StaleMCPBindingError` 处理过期绑定。

| 工具来源 | 例子 | 约束 |
|---|---|---|
| 沙箱工具 | `bash`、`ls`、`glob`、`grep`、`read_file`、`write_file`、`str_replace` | 必须过 `sandbox:execute` 鉴权；路径为虚拟路径 |
| 搜索/网页 | Tavily `web_search_tool`、`web_fetch_tool`（`community/tavily/tools.py:78`、`:122`） | 需配置 API key/工具配置；不是默认免费 |
| 子智能体 | `task`、`batch_task` | 受 capacity、turn budget、allowed skill 约束 |
| MCP | 由 `extensions_config.json` 提供的 server | API 可写该文件（只放 MCP/skills），插件不能借此加载 |
| 技能生成 | `SKILL.md` 描述的工具 | skill 的 `allowed-tools` 只是导出元数据，**不会**过滤工具 |
| 其他文件/图像等 | 由 harness 内建或 community 提供 | 视部署配置 |

### 4.5 工具调用循环的关键保护

- `ToolErrorHandling` 把工具异常规范成 ToolMessage；subagent 侧读的是结构化状态，不能只看文本猜成败（`subagents/AGENTS.md`）。
- `LoopDetectionMiddleware` 与 `TokenBudgetMiddleware` 提供硬停止或降级；子智能体的 token/turn 上限用 `stop_reason` 扩展字段报告，不是新 status，有答案的 capped run 仍可 completed（`subagents/AGENTS.md`）。
- `SubagentLimitMiddleware` 管并发数；`subagents/capacity.py:37 SubagentExecutionCapacity` 是执行容量；`SubagentCapacityRejected`/`Timeout`（`:20`、`:24`）区分拒绝与等待。
- 是否真的调用工具由模型决定，**但能不能执行由服务端 gate 决定**：权限、路径、审批与预算都在模型外面。

## 5. Agent、专家映射、子智能体与技能

### 5.1 Lead Agent 与“专家”在 DeerFlow 里是什么

DeerFlow 没有 Octop 那种 `manifest.json + SOUL.md` 的一等“专家包”。本快照中与 Self 的“专家/团队”最接近的三件东西是：

1. **Lead Agent**：每线程的默认编排者，工厂是 `make_lead_agent` / `assemble_lead_agent`（`lead_agent/agent.py:937/942`）。它的系统 prompt 里，框架权威文本必须走 system channel；用户或模型可影响的文本进 sanitized `HumanMessage` 数据通道（`agents/AGENTS.md` 的 Prompt trust），而不是字符串拼接。
2. **Subagent 配置**：`SubagentConfig`（`subagents/config.py:14`）有 `name`、`description`、`system_prompt`、`tools`、`disallowed_tools`、`skills`、`model`、`thinking_enabled`、`reasoning_effort`、`max_turns`。内建两枚：`general-purpose`（`builtins/general_purpose.py:5`，默认 150 turns）与 `bash`（`builtins/bash_agent.py:5`，60 turns）。`config.yaml` 的 `custom_agents` 可定义新的（`subagents/registry.py:29-44`），也能有管理端定义与显式覆盖；覆盖按“内建 → custom_agents → 启用的 managed → 显式覆盖”解析，不改变 `BUILTIN_SUBAGENTS`。
3. **Skills**：`SKILL.md` 技能包（见 5.3）；技能可以在 system prompt 里列摘要、按需激活；技能不是独立“专家”，但可作为专家能力包复用。

**所以回答“DeerFlow 的专家怎么定义”**：2.x 快照没有内置专家 manifest 概念。用专家案例学习时，要自己说清楚映射：lead 的定制化 ≈ 进程启动配置 + overlay prompt；专家 ≈ SubagentConfig / custom_agents；技能复用 ≈ skills。把它硬说成“DeerFlow 专家系统”会误导。

### 5.2 子智能体：直接委派与持久批次

- **`task`**：由 lead 调起的同进程子智能体，等结果；请求概念上由 `task` 工具带 `subagent_type`/处理描述发起，经过 `SubagentRuntime`（`runtime.py:22`）与 `SubagentExecutor`（`executor.py:991`）。
- **`batch_task`**：写 durable 行，由租约式 `SubagentBatchService`（`batch_service.py:403`）在 Gateway 或独立 worker 里执行。每条 item 一个 execution lease，岗位、状态、结果可跨重启恢复；`batch_continuation` 在 lead run 结束后继续。它是“异步/持久化”的扩展，不要等同于同步 `task`。
- **委派不是默认**：`docs/guide/subagents.md:208-252` 说得很直接——只有并行延迟、专门能力或上下文隔离带来的收益大于启动与重复探索成本时才委派。`general_purpose.py:9-16` 的 description 就是这段策略的提示词版本。

上下文快照（`docs/guide/subagents.md:106-152`）：可选 snapshot 把父级**保留着的对话 + compaction summary** 作为历史背景，排除 system prompts、隐藏的 framework message（注入的 memory/todo）、reasoning、工具 metadata、未决工具调用；二进制媒体以省略说明代替；**已压缩掉的消息不能靠 snapshot 恢复**。子级保留自己的角色、模型、工具与 skill 限制。

技能继承：`SubagentConfig.skills` 为 `None` 继承 parent 的可用技能；`[]` 是禁用；显式列表独立（`config.py:23-30` 与 docs:208-252）。复制型 sandbox provider（OpenSandbox、Boxd、E2B、veFaaS）要求显式子技能与父级的有效技能视图匹配才复用同一 sandbox；否则隔离新建。

结果验收（`subagents/AGENTS.md` 与 `report_contract.py:42`）：lead 给验收标准，`acceptance_checks.py` 用**记录下来的工具结果**核验，子智能体的自述不能把自己判为通过；缺失证据 = unverified；测试通过必须有完整计数摘要且至少一个 test ran。这是非常值得迁移的“带证据的结果合同”。

### 5.3 技能（skills）：目录、catalog 与激活

技能包在 `skills/public/`（已提交）或 `skills/custom/`（本地、gitignore）；`deerflow/skills/` 下有 `catalog.py` 的 `SkillCatalog`（`:123`）、frontmatter 解析、安装/导出、security scan、历史锁等。技能有版本概念（导出包与 revision），安装拒绝越界 zip 成员、符号链接与覆盖冲突。技能可以通过 `skills` 配置查看与激活。

运行时：`SkillActivationMiddleware` 在 `agents/middlewares/skill_activation_middleware.py:127`；`skill_context.py:137 extract_skills`、`:224 render_skill_context` 将已读/已激活技能的上下文渲染进后续调用。技能正文懒加载，不把所有 SKILL.md 一股脑塞入 system prompt。**`allowed-tools` 是兼容元数据，永不过滤 subagent 的工具**（`config.py:28-30`）——真正权限必须在工具装配与 server 授权里。

技能是 prompt 级行为包，不是自动被信任的代码包。`extensions_config.json` 可经 API 写 MCP/skills；`config.yaml` 的 `plugins:` 是 operator-only，加载即给 Gateway 权限，需重启。这两者权限必须分开配。

## 6. 上下文、记忆、状态与压缩

### 6.1 ThreadState：图的状态是一等工作区

`agents/thread_state.py:486` 的 `ThreadState(AgentState)` 除消息外有：`sandbox`（`:487`）、`thread_data`（`:488`）、`title`、`artifacts`（`:490`）、`todos`（`:491`）、`goal`/`goal_outcome`（`:492-493`）、`applied_run_inputs`、`uploaded_files`、`viewed_images`（`:496`，只存元数据不存 base64）、`promoted`、`delegations`、`skill_context`、`tool_artifacts`（`:500`）、`task_notes`、`task_history`、`summary_text`、`durable_context_snapshot`、`background_tasks`、`imported_history`。

reducer 是业务规则的代码化：`merge_artifacts`（`:125`）合并去重；`merge_todos`（`:168`）保 last non-None；`merge_goal`（`:181`）在节点没写时保留原目标；`merge_viewed_images`（`:142`）合并视图；`merge_tool_artifacts`（`:440`）使工具产物能跨压缩保活。**只覆写字段会破坏这些语义**，这是 `agents/AGENTS.md` 的红色提醒。

### 6.2 Checkpointer、Store 与运行记录

- 统一 `database` 配置决定 LangGraph checkpointer + Store + app 数据；`config.example.yaml:2933-2995` 的 legacy `checkpointer` 若与 `database` 同时给，会优先用于 checkpointer/Store；默认 SQLite 在 `.deer-flow/data/deerflow.db`（WAL），也可 memory/postgres。
- checkpointer 的 channel mode 在进程生命周期内固定：`full` 或 `delta`，delta 每 `snapshot_frequency`（默认 10）次做完整快照（`config.example.yaml:3082` 附近；`runtime/AGENTS.md`）。`runtime/checkpointer/provider.py` 提供上下文内 checkpointer 的 getter/reset。
- `agents/thread_state.py:486` 的状态在 checkpoint 里；**ThreadState 不是全部持久事实**：run 记录在 RunStore，事件在 RunEventStore，线程元数据在 thread store，文件在沙箱/线程数据目录。读故障排查要对号入座。

### 6.3 记忆（DeerMem）

- 包在 `deerflow/agents/memory/`；入口 `MemoryManager`（`manager.py:132`）、`MemoryCallbacks`（`:73`）、`get_memory_manager`（`:1132`）。默认 manager_class 是 `deermem`，另有 mem0、honcho、openviking、noop。
- `config.example.yaml:2647-2669`：`memory.enabled`、`injection_enabled` 默认真；`shutdown_flush_timeout_seconds: 30.0`；mode 为 `middleware`（每个回合后的被动后台抽取）或实验性的 `tool`（`memory_search`、`memory_get`、`memory_add`、`memory_update`、`memory_delete`；`tools.py` 中对应行号 50/88/120/194/242）。
- **第二个出网点**：可选 prescreen / signal classifier 默认关，一旦启用，会把对话文本（可能有人名、路径、凭据）发到 TypeSafe 的外部 API。做数据合规时要把它当成独立的数据出口，不要只看模型 API。
- 摘要可以触发 memory flush hook：摘要事件携带 `memory_flush_hook`，让长期记忆在上下文丢弃前捕获；空 summary 算失败，绝不提交。

### 6.4 摘要与手动 /compact

`backend/docs/summarization.md:118-160`：`summarization.enabled` 默认 false；`model_name: null` 是**使用本次 run 解析到的模型**，不是 `models[0]`；具名 provider 失败会回退到 run 模型。触发是 token / message 数 / fraction 的 OR；fraction 需要 run 模型提供 context_window。默认保留 20 条消息，`trim_tokens_to_summarize` 4000，`summary_prompt` 用 `{messages}`，可配置 `skill_file_read_tool_names`（默认 read_file/read/view/cat）。

`DeerFlowSummarizationMiddleware` 在 `summarization_middleware.py:188`，工厂 `create_summarization_middleware` 在 `:1391`；`runtime/context_compaction.py` 是手动 `/compact`。摘要不是“把历史全丢”：`durable_context_snapshot` 与 `skill_context` 保存必须跨压缩的内容；`tool_artifacts` 也专门为跨压缩而设（`thread_state.py:420-440` 的注释）。

## 7. 流式事件与断线恢复

### 7.1 三种 LangGraph stream_mode

`backend/docs/STREAMING.md:49-85`：

| mode | 何时发 | 负载 | 用途 |
|---|---|---|---|
| `values` | 每个节点完成后 | 完整 state dict（messages、title、artifacts…） | 节点级快照 |
| `messages` | 每次 LLM yield / tool 节点完成 | `(AIMessageChunk 或 ToolMessage, metadata)` | token 级增量（delta，不是累计） |
| `custom` | tool/代码显式写 StreamWriter | 任意 dict，必须带非空 string `type` | 应用自定义事件 |

**别把 delta 当累计**：STREAMING.md:204-207 明说 messages mode 的 content 仅含这次新 yield。`values` 的完整消息不能重复发：STREAMING.md:245-250 用 `seen_ids` 与 `streamed_ids` 两个 set 防止“token 流已经发过，values 又合成一遍完整消息”。多一层协议还有不同命名：内部 `messages`、Gateway `messages-tuple`、HTTP SSE 的 `messages` 是三个概念（STREAMING.md:333-335），排查时要看具体层。

### 7.2 Gateway SSE 与断线 gap

- `sse_consumer` → `format_sse` 写 SSE 的 `event:`、`data:` 行与结尾空行。`StreamBridge` 是 **有界** 队列（`queue_maxsize`）；新订阅者从 `Last-Event-ID` 取游标（STREAMING.md:155-175）。
- 若游标早于下界或流已清理：发 `event: gap`；**gap 没有 SSE id，后面没有正常 end，订阅立即结束**。它不是 run 终止，不会触发 `on_disconnect=cancel`。客户端必须丢掉不可信的瞬时状态，重新读取 thread checkpoint 与持久 run-event/message history，再以新的 latest id 跟随（STREAMING.md:162-175）。
- 进程内 memory bridge 与跨进程 Redis bridge 的恢复能力不同；`run_events.backend: db` 是多 worker 必须。
- 事件与持久记录要分开：SSE 可能因重连/缓冲而缺失；`RunEventStore` 是 append-only 和可查询的真相层（见 9.2）。

### 7.3 嵌入式 Client 的差异

`DeerFlowClient`（`client.py:187`）走内嵌 sync 路径，原始 LangChain 对象不过 JSON 序列化，没有 SSE 的 `Last-Event-ID` 重连（STREAMING.md:9、`frontend` 那列）。同一方法若镜像 Gateway 路由，应返回同一 schema（`AGENTS.md` 的 TestGatewayConformance）；差异是传输与类型，不是业务语义。

## 8. 沙箱与执行

### 8.1 虚拟路径：模型只看见四个根

`backend/packages/harness/deerflow/sandbox/AGENTS.md` 写的约定：模型/工具见 `/mnt/user-data/{workspace,uploads,outputs}` 与 `/mnt/skills`；**只有 provider 的 mount table 能把虚拟路径映射到宿主**。工具代码只解析虚拟路径，错误信息也要把宿主路径翻回虚拟路径；默认 skills 根没有宿主目录时只搜 mounts，不能回退搜索宿主父目录。

身份是 `(user_id, thread_id)`；远端 sandbox id 由 `derive_sandbox_scope_token` 派生（改输出会孤立所有在跑容器）。`get()`/`get_scoped()` 只读进程内存，不阻塞事件循环；网络/存储都在 acquire 路径。租约有两条：跨实例的 ownership lease 决定谁可 reap 容器，进程内 `SandboxLeaseManager`（`sandbox/lease.py:263`，acquire 在 `:790`、`:815`）对使用者引用计数，归零才释放。

### 8.2 每次工具调用先过授权

**任何 sandbox-backed 工具，在复用已保存的 sandbox id 或 acquire 新 sandbox 前，都要通过 `sandbox:execute` 授权**（`sandbox/AGENTS.md`）。恢复出来的 id 不是权限证明。这比“第一次创建时校验一次”可靠。

`build_sandbox_env()` 先**清除继承的凭据环境变量**，再加上 `sandbox.environment` 和每请求 secrets；下载用 `sandbox/download.py`，读取过程中就有界，不能读完整文件才检查大小。同路径写锁按 `(sandbox.id, path)` 作用域，不能全机一把锁（那会让不同隔离沙箱互相阻塞）。

### 8.3 provider 类型与边界

`sandbox/` 的 local provider 只提供文件操作，**不给 shell**；要执行命令需要另配 execution provider。远端 provider 在 `deerflow/community/` 下，例如 aio_sandbox（Docker 共享线程挂载）、opensandbox、e2b_sandbox、boxd_sandbox、boxlite、vefaas_sandbox、tenki。它们接入了共享的 scope token、AcquireSerializer、WarmPoolMixin 或 ownership store。

沙箱网络审批只给有交互应答者的 run；scheduled/webhook/autonomous/subagent 一律自动拒绝，绝不显示没人能回答的卡。取消时先给受管 shell 发信号，再 drain 被取消命令，只停止属于该 lease owner 的进程。

## 9. 持久化、可观测性与安全边界

### 9.1 单写与多 worker

- 同一线程的所有写入（run、checkpoint、artifact、branch、delete）共用同一个 durable uniqueness 约束，经 `RunManager.reserve_thread_operation()`（`runtime/runs/manager.py:2826`）或 `services.reserve_checkpoint_write()` 预约；在 run 外的手动 compact、修改 state、goal 改写也要预约。
- 多 worker 的 RunRecord 是进程内存 + RunStore CAS 双写；取消/takeover/orphan recovery 都必须是 CAS；`run_events.backend: db`；幂等 key 作用域是 owner+thread；线程 id 必须先校验（会变路径）。
- `run_event` 是 **thread 级 seq**，不是 run 级；`seq` 单调且删除 run 也不降低高水位，防游标跳过（`backend/docs/RUN_EVENT_STREAM.md:14-46`）。

### 9.2 Run event stream：比 SSE 更持久的证据

`backend/docs/RUN_EVENT_STREAM.md:12-69` 的 envelope 必填：`thread_id`、`run_id`、`seq`、`event_type`、`category`、`content`、`metadata`、`created_at`。Category 有 `message`、`trace`、`outputs`、`error`、`middleware`、`context`、`subagent`、`workspace`；所有非 `message` 的不进入消息投影，仍可经 run-events API 查询（例如 `GET /api/threads/{thread_id}/runs/{run_id}/events`，`:343`）。`subagent.step` 来自 `task_*` chunk 的 `subagent_run_event`（`:313-320`）。

这给两种不同需求提供了两张表：**SSE 是瞬时的观看通道，RunEventStore 是可审计、可回放的事实**。

### 9.3 Trace ID ≠ run_id ≠ Langfuse trace

`trace_context.py:46` 的 metadata key 是 `deerflow_trace_id`；`ensure_trace_id`（`:92`）与 `resolve_trace_id`（`:105`）从 ContextVar 绑定和解析。HTTP 入口由中间件绑，不继承上一请求的环境 ID；`X-Trace-Id`/`deerflow_trace_id` 是**输出**，调用方自带会被替换（`deerflow/AGENTS.md`）。不要把 trace 当一个 run id 用。追踪/评测 metadata 与 Langfuse trace 是不同 family；未逐项审计 Langfuse 集成代码，日志使用前按部署设置。

### 9.4 安全边界清单

| 边界 | 实现证据 |
|---|---|
| 路由授权先于读文件/请求外部 | `thread_runs.py:1388` 的 `require_permission(... owner_check=True)`；`app/gateway/authz.py` 统一判模型/技能/权限 |
| 客户端提供的 server-owned 上下文/状态会被剥离或拒绝 | `app/gateway/AGENTS.md`；`services.py:2713-2716` |
| 不可信文本与系统指令分层 | `agents/AGENTS.md`：框架权威走 system；用户/模型可影响文本走 sanitized HumanMessage 数据通道 |
| 工具审批 | 4.3；`request id` 绑定 CAS，重复/过期 409 |
| 沙箱 | 8.1–8.3；env scrub、有界下载、网络审批、每次调用前授权 |
| 无交互 run | `RunInteractionPolicy`；subagent 不等待人类 |
| 插件 | `config.yaml` 的 plugins 是 operator-only、加载即 Gateway 特权、需重启；API-writable 的 `extensions_config.json` 只 MCP/skills |
| 目录/路径 | 线程 id 先过 `deerflow.utils.thread_id`；新建 agent/skill/file 名的路径段要在创建时（含 Windows 保留名）校验 |
| 目录穿越/import | 技能 zip 成员、符号链接、已有名称 409；import 只创建不覆盖 |
| 敏感字段 | run metadata 校验禁止 legacy secrets；catalog 响应是投影，不返回 provider path/credential |

## 10. 关键能力与能力边界

| 能力 | 抓手 | 边界/前置 |
|---|---|---|
| 通用 agent 对话 | lead agent + tools + middleware | 需要模型 API 或本地推理；默认配置示例不保证可跑 |
| 多 provider 模型 | `models/factory` + config | 密钥、context window、thinking 配置不同 |
| 子智能体并行/隔离 | `task`、`batch_task`、capacity、turn budget | 委派不是默认；复制型 sandbox 需技能视图匹配；不能嵌套任意恶意 agent |
| 技能与 MCP | skills 目录、`extensions_config.json`、MCPSessionPool | 技能不是可信代码；插件需要 operator；MCP server 可出网点 |
| 搜索（Tavily 等） | `community/tavily/tools.py` 等 | 需要 key；未配置不工作；搜索结果是不可信输入 |
| 长期记忆 | MemoryManager/DeerMem | 默认配置示例 enabled=true 但需实际配置；可选 prescreen 外发 |
| 上下文压缩 | summarization 中间件、durable skill context | 默认 disabled；丢了细节目视摘要，不保证无损 |
| 持久执行 | RunStore、checkpointer、RunEventStore、stream bridge | 多 worker 需 db run events + Redis 桥；内存桥单进程 |
| 沙箱执行 | sandbox provider、local/e2b 等 | local 没 shell；远端需外部服务与配置 |
| 可观测 | run event、trace id、SSE | 全量事件带来存储成本；不是开箱接好所有厂商 |
| IM channels / Gateway / auth | `backend/app/channels`、gateway routers | 配置/权限矩阵复杂，要逐通道审计 |
| 前端 UI | Next.js | 本轮只核版本字段，没有做 UI 行为审计 |

**边界总结**：它强在“可扩展的 agent runtime + 持久运行记录”，弱在“开箱即用的固定研究流程”。如果你只要一个搜索→简报产品，需要写 skill/工具与提示引导，别指望系统替你自动出现计划；同时，部署复杂度（Nginx、Gateway、Frontend、可选 provisioner、多个存储与沙箱 provider）远高于单文件脚本。

## 11. 来源与许可

- **快照**：`deer-flow-source/`，2026-12-18 阅读；版本 2.3.0-dev（`backend/pyproject.toml:1-4`）。**没有 `.git`**，不能给 commit；不要用“最新 main”代替这个快照的声称。
- **许可**：`LICENSE:1-4` 是 MIT；版权声明为 `Copyright (c) 2025 Bytedance Ltd and 2025-2026 DeerFlow Authors`。MIT 允许使用/修改/再分发，需保留 copyright 与 permission notice；这是仓库级声明，**没有逐项审计**第三方依赖、skills 内容、前端资源、示例资产各自的许可。
- **v1 与 v2 的证据**：`README.md:14-15`；其余关于流程的结论是本快照源码的静态阅读。
- **文档与契约**：`backend/docs/STREAMING.md`、`backend/docs/RUN_EVENT_STREAM.md`、`backend/docs/summarization.md`、`backend/docs/RUN_INTERACTION_POLICY.md`、`contracts/run_event_stream_contract.json` 等与本快照源文件一起构成证据。文档可能滞后于代码；出现冲突时以源码和测试为准（本文对“默认值”的引用来自 config.example 与 docs，并非部署实际值）。
- **安全免责**：本文不使用、不猜测任何密钥、内网 IP、账号口令或生产配置；不包含原文里可能出现的任何实际敏感串。

## 12. 能迁移到 Self 什么，不能照搬什么

以下按 Self 当前已具备“原生工具循环 + 审批 + 租约 + 栈式回滚”（见计划 §2/§3），且本轮**不做任意代码执行、向量 RAG、长期记忆、多租户组织**的前提来评估。

| 对象 | 值得迁移的概念 | 不要照搬 |
|---|---|---|
| 执行架构 | 用一条 record → worker → terminal commit 的状态机描述 run；单写预约；租约与 CAS | 整张 LangGraph / LangChain 依赖图；全部 runtime store 与 Redis bridge |
| Middleware | 将上下文整形按职责拆成**有顺序的** middleware；“谁改上下文、谁见什么”可观测 | 18 个中间件原样搬；为小系统添加多层间接 |
| 审批 | pending 绑定 request id 的 CAS；重复/过期 409；Auto reviewer 工具隔离；等待态不是终态 | “会话级 allow-all”替代逐次判定；让 reviewer 带工具去批准自己 |
| 交互策略 | 显式 interactive / scheduled / webhook / autonomous；无人值守不等人；structured BLOCKED | 用旗标（channel 名）猜是否有交互 |
| 子智能体 | `name/description/system_prompt/tools/disallowed_tools/skills/model/max_turns` 的显式配置；委派需净收益；结果验收 | 默认开多 agent；无容量上限；只信 subagent 自述验收 |
| 技能 | SKILL.md 摘要 + 懒加载；版本/revision；`allowed-tools` 只是元数据；显式显式授权 | 把技能正文当可信指令；zip 解压不校验路径；用技能声明做权限 |
| 上下文 | ThreadState + reducer（goal 不清空、artifact 合并去重）；tool_artifacts 跨压缩；摘要用本次 run 模型 | 全文常驻；固定保留数字不调；忘记“已压缩消息不能靠 snapshot 恢复”的限制 |
| 记忆 | 显式开关与数据出口清单；摘要前 flush；审计元数据 | 默认后台摘录一切、或把 prescreen 外发默认为“无害” |
| 沙箱 | 虚拟路径→provider mount 唯一映射；每次调用前 `sandbox:execute`；env scrub；有界下载 | 直接/任意 shell；以“第一次鉴权”代替每次；本地 provider 误以为有 shell |
| 流式 | SSE gap 的恢复语义（清瞬时状态、重读 checkpoint）；delta/cumulative 分开；重复消息用两个 set | 平台全部 stream_mode 实现；把 gap 当 run 结束；用 memory bridge 做多 worker |
| 可观测 | append-only run event + thread seq；trace id 独立 | 事件类别全盘复制；无限制保存所有 chunk |
| 配置/扩展 | operator-only 插件与 API 可写扩展配置分离；harness 不 import app 的边界 | 在 CLI/路由里写业务；把插件当普通用户扩展 |

**给 Self 的三条优先建议**：

1. **先抄审批和证据合同，不先抄框架**：pending 动作绑定 id 的 CAS、无人值守不等待、子智能体验收走客观证据，这三条补在现有工具循环上收益最大且风险最低。
2. **把“上下文工程”做成有序且有原因的 middleware**：每层只做一件事，读得到“这轮发给了模型什么”；先有预算观测，再加摘要。
3. **run 证据与瞬时流分开存**：SSE 是视图，run event/审计是事实。失败与中断都要有终态记录，才能做回放与度量。

## 13. 术语表

| 术语 | 本文含义 |
|---|---|
| Harness | 可复用的 agent 框架：agents、runtime、tools、sandbox、memory、skills 等 |
| Lead agent | 每线程的主 agent，由 `make_lead_agent` 装配，默认拥有 task 委派能力 |
| Thread | 对话线程（thread_id）；是 checkpoint、文件、单写约束和事件 seq 的作用域 |
| Run | 一次执行尝试（run_id）：从 admittance 到 terminal；可与 HTTP 连接脱钩 |
| Checkpoint | LangGraph 的状态快照；`full` 或 `delta` channel mode |
| Store | LangGraph Store / app 数据存储；与 checkpointer 可以同一 `database` 配置 |
| Middleware | 对模型调用、上下文、工具行为进行横切的中间件；顺序关键 |
| Subagent | 由 lead 委派的子执行；`task` 同进程等待，`batch_task` 持久批次 |
| Skill | 带 frontmatter 的 SKILL.md 包与附件；通过 catalog/activation 进入上下文 |
| MCP | Model Context Protocol；DeerFlow 用 MultiServerMCPClient 连接外部工具 server |
| Sandbox | 隔线程隔离的执行/文件空间；模型只看到 `/mnt/user-data/*` 与 `/mnt/skills` |
| HITL | human-in-the-loop；审批暂停（interrupt）与等待态 `waiting_for_input` |
| `waiting_for_input` | run 的暂停态，不是终态；恢复必须经绑定 request id 的 CAS |
| Run event | 追加式运行记录（带 thread 级 seq），不是瞬时 SSE |
| Trace ID | 请求关联 id（`deerflow_trace_id`），不等于 run_id 或 Langfuse trace 的 id |
| DeerMem | 默认长期记忆 manager_class 的实现（可换 mem0/honcho/openviking/noop） |
| Summarization | 上下文超过阈值的自动摘要；也可手动 /compact |
| Durable context | 跨调用/跨压缩保持的上下文快照；技能元数据等在其内 |
| Tavily | 可选 web_search/web_fetch 的 provider 之一 |
| `on_disconnect` | 创建者的连接断开时的处理策略；不是所有订阅者都能取消 run |

## 14. 学习路线与动手检查

### 14.1 顺序（建议 4 个半天）

1. **半天 1：认清 2.x**。读 `README.md:1-40`、`backend/docs/STREAMING.md:1-50` 和 `agents/factory.py:222-249` 的 middleware 顺序表；写出“lead + middleware + tools + subagent”的图，不要写 v1 的 planner→search→report。
2. **半天 2：追一轮 run**。按 `thread_runs.py:1387-1440` → `services.py:2656-2726`（及 `:3133-3514` 附近）→ `runtime/runs/worker.py:1154-1355`；确认 HTTP 请求如何→准入→run task。
3. **半天 3：读上下文**。`thread_state.py:486-512` 的字段与 reducer；`durable_context_middleware.py`、`summarization_middleware.py`、`memory_middleware.py` 各自在何时读/写 state。
4. **半天 4：边界**。读 `sandbox/AGENTS.md`、`RUN_INTERACTION_POLICY.md`、`RUN_EVENT_STREAM.md`；回答问题：“哪一步决定工具能不能执行？”而非只问“模型会不会调”。

### 14.2 可验证的小练习

- 在 `backend/docs/STREAMING.md:245-250` 找到 `seen_ids`/`streamed_ids` 的职责差，举一个只有单 set 时会重复发完整消息的例子。
- 在 `runtime/runs/worker.py:890-898` 看 `_agent_graph` 如何兼容第三方 factory：如果 factory 直接返回裸 graph，会发生什么？
- 在 `subagents/config.py:23-30` 读 `skills` 的三种取值，画出交给子级时与父级 `available_skills` 的关系。
- 在 `sandbox/AGENTS.md` 里找 `sandbox:execute`，说明为什么“恢复 checkpoint 里的 sandbox id”不能跳过授权。
- 在 `config.example.yaml:2647-2669` 读 memory 默认开关与 prescreen；列出两个外部数据出口（模型 + prescreen）。

### 14.3 读源码时最值得问的问题

1. 这个行为是框架（LangGraph）做的、DeerFlow middleware 做的、还是 gateway 路由做的？
2. 这个状态字段是否要 reducer？不写 reducer 会不会把 goal/tool_artifacts 抹掉？
3. 这个调用会进入模型上下文、进入 event、还是只到本地日志？
4. 如果这里断了（SSE 重连/worker 崩溃），用户看到什么、什么又成了事实？
5. 这一步是可被模型绕过的，还是 server 端硬门？

## 15. 学习自测

先自答，再对照下方答案要点。

1. 为什么把 DeerFlow 2.x 称为 v1 Deep Research 的升级是错的？
2. Gateway 的 `POST /api/threads/{id}/runs/stream` 为什么返回后 run 还能继续？
3. `on_disconnect=cancel` 的创建者语义为什么不适用于后来用同一 run 重连的订阅者？
4. `stream_mode` 三值各是什么，`messages` 的 delta 要如何避免重复？
5. SSE 的 `gap` 事件是什么？收到后该做什么？
6. `RunEventStore` 的 `seq` 是 thread 级还是 run 级？删除旧 run 后 seq 会不会复用？
7. `subagents/config.py` 的 `skills` 三种取值分别表示什么？
8. 子智能体报告自己“测试通过”能作为验收依据吗？为什么？
9. 保活上下文的三类东西：`skill_context`、`durable_context_snapshot`、`tool_artifacts` 各解决什么问题？
10. 摘要由哪个配置控制？`model_name: null` 是哪一个模型？空摘要会怎样？
11. 为什么说 Auto HITL 的 reviewer 必须无工具？恢复为什么不能只看“有 pending 就批准”？
12. 沙箱的 `dev` 工具（shell）和本地 provider 的文件操作是一回事吗？虚拟路径 `/mnt/user-data/workspace` 能直接当宿主路径用吗？
13. DeerFlow 有 `.git` 吗？版本和 commit 的证据分别是什么？
14. Trace ID、run_id、Langfuse trace 是同一东西吗？
15. 如果自建的 Self 要吸收一项 DeerFlow 设计，你会先选什么、为什么？

### 参考答案要点

1. `README.md:14-15`：2.0 是 ground-up rewrite，与 v1 不共享代码；v1 才是旧 Deep Research。2.x 是图 + middleware + 可配置工具/技能/子智能体，不是固定规划搜索报告链。
2. HTTP 进程在 `services.py:3514` 把 worker 以 `asyncio.create_task` 启动；SSE 只是订阅 bridge；run 状态落 RunStore，连接断开只影响订阅和创建者策略。
3. 取消是重操作：只有最初创建该 run 的请求才有权决定其 `on_disconnect`；后来的重连者关闭流不能中断已被复用/共享的 run（`thread_runs.py:1430-1433`）。
4. `values` 节点快照；`messages` token 级 delta（附 metadata）；`custom` 显式事件。用 `streamed_ids` 跳过已经 token 流过的消息在 values 里合成，用 `seen_ids` 去重连续 values。
5. 有界缓冲没有旧事件时发 gap，不带 SSE id 也无正常 end，订阅结束；客户端应丢弃不可信瞬时状态、重读 checkpoint/run-event/message history，再用最新 latest id 跟随。
6. thread 级，单调递增；删除 run 不动 thread 高水位，seq 不回退不复用（`RUN_EVENT_STREAM.md:14-46`）。
7. `None`=继承父级可用技能；`[]`=禁用；非空显式列表=独立（仍受 host 技能授权）。
8. 不能。验收由 `acceptance_checks.py` 的代码按记录下来的工具结果判；子智能体自述不是证据，缺失证据是 unverified，测试通过必须有完整计数摘要。
9. skill_context 记录已读/激活的技能元数据并渲染给后续轮次；durable_context_snapshot 是跨调用固定的上下文视图（策略变化可追加 hidden message）；tool_artifacts 让工具产物索引跨压缩保存。
10. `summarization.enabled` 默认 false；`model_name: null` 使用本次 run 解析的模型（不是 models[0]）；空摘要算失败，永不提交。
11. Auto reviewer 若拿了工具就可能继续操作/被绕过，所以独立、无工具，只看原始意图与准确绑定的一次操作；恢复必须 CAS 到具体 pending request id，缺/重复 id 或过期 answer 一律拒绝，不能用“有 pending 就批准”。
12. 不是。local provider 只做文件；shell 要单独 execution provider。虚拟路径必须经 provider mount table 映射；宿主路径不得暴露给模型。
13. 没有 `.git`，不能报 commit；版本证据是 `backend/pyproject.toml:1-4` 等 `2.3.0-dev`。
14. 不是。trace_context 的 `deerflow_trace_id` 是请求关联；run_id 是一次 run；Langfuse trace 是另一个供应商概念。ContextVar 不能跨裸线程传递，要用数据传。
15. 开放题，但可优先选“绑定 pending id 的审批 CAS + 无交互策略 + 可客观验收的子任务结果”；它们与现有工具循环/审批/租约/回滚兼容，收益高，不必引入 LangGraph 或沙箱。

## 16. 不确定性与未验证项

- **没有 .git**：无法确定快照离哪个 commit、是否有本地未提交改动；2.3.0-dev 无法映射发布 tag。
- **未运行**：没有启动 Gateway、跑测试、连数据库/Redis/沙箱、发 LLM 或搜索请求；所有运行时结论来自源码与仓库文档静态阅读，不能保证线上一致。
- **源与文档可能不同步**：例如默认值与端口从 `config.example.yaml` 与 docs 来，不代表实际部署。
- **没有逐项审计许可**：确认根 LICENSE MIT 与文件头；不保证第三方依赖、skills/public 内容、前端静态资源、示例数据可再分发。
- **没有通读全部实现**：前端只核对版本；Gateway 的 auth、channels、artifacts、scheduled/goal 等只读了规则与关键锚点；`batch_task` 的完整持久协议与各类社区 sandbox provider 未逐行核对。
- **安全不是审计意见**：没有渗透测试；权限边界来自源码注释、文档与关键装饰器，不能代替你部署时的配置审计。
- **“专家”不是 DeerFlow 原生术语**：文中 Self 映射是产品解读，不是上游命名；不要把它写进给上游的行为描述。
- **版本/部署差异**：本快照可能领先或落后于你实际部署的 2.3.0-dev；判定线上能力要读运行实例的有效配置/镜像 digest，不要用本文章代替。
