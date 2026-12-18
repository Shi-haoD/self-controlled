# Octop 深度拆解：专家、技能与 Harness 运行逻辑

> 面向中文开发者与产品学习者的源码阅读笔记。基于 2026-12-18 的本地源码快照，不是部署验收报告。文中路径相对 `octop-src/`；标为 `.venv/Lib/site-packages/...` 的路径是快照内安装的运行时库。

## 0. 先给结论与证据边界

Octop 是一个**单进程、多用户、多智能体的自托管 AI 工作台**：它把 FastAPI 后端、React 仪表盘、Click CLI 和多个可复用库装进一个 Python wheel。真正跑模型—工具循环的是外部库 `octop-harness`（内部是对 `deepagents.create_deep_agent` 的封装，底层是 LangGraph）；Octop 主仓负责用户、Agent 记录、线程、专家目录、技能包、连接器、定时任务、IM 通道和 Dashboard。`docs/architecture.md:3-8` 把这一分工说得很清楚，`docs/architecture.md:38-63` 给出了 `OctopServer.start()` 的启动装配顺序。

| 证据项 | 快照里的事实 |
|---|---|
| 源码快照 | `octop-src/`，Git HEAD `5a4e471951e97090b54bf957f9144fb16ee07381`，提交时间 2026-12-17T15:02:54+08:00，主题 `fix(deploy): use container-internal port for auth smoke` |
| 包名与版本 | `pyproject.toml:6-10`：`name = octop`，`version = 1.0.5`，`license = { text = MIT }`，`requires-python >= 3.12` |
| Git 远端 | `origin` 指向 `Shi-haoD/guoyan-zhihui`（公司分支），`upstream` 指向 `TencentCloud/Octop` |
| README 自述 | `README.md:22-24`：国研智汇是 TencentCloud/Octop 的公司分支版；`README.md:36-37` 提醒**版本号与上游独立** |
| 运行时库版本 | 快照 `.venv` 中可见 `octop_harness 1.0.15`、`octop_gateway 1.0.7`、`octop_memory 1.0.8`、`octop_browser 1.0.1` |
| 许可结论 | 根目录 `LICENSE` 是 MIT，版权行为 `Copyright (c) 2026 Octop`；`pyproject.toml` 也声明 MIT。**这是仓库级许可证据**，第三方依赖、内置专家内容、技能包脚本是否另有许可，本快照未逐项审计，不能代替法务意见 |
| 部署一致性 | **未验证**。本地快照不代表线上镜像；线上可能使用特制 tag、额外专家/配置或旧构建。`README.md:37` 已说明该 fork 的版本独立，`pyproject` 的 1.0.5 不能当作线上镜像号 |

阅读方法：先按第 1 节建立地图，再沿第 2 节的一条用户消息走到 SSE/WS 输出，然后读专家、技能、记忆、沙箱和安全。所有“代码在做什么”的判断都来自静态源码；本轮没有启动服务、没有创建模型请求或远端探测。

## 目录

1. [项目定位与产品形状](#1-项目定位与产品形状)
2. [整体架构与模块边界](#2-整体架构与模块边界)
3. [从用户输入到输出的完整运行链路](#3-从用户输入到输出的完整运行链路)
4. [模型、工具与工具调用循环](#4-模型工具与工具调用循环)
5. [专家、团队、技能与子智能体](#5-专家团队技能与子智能体)
6. [上下文、记忆与运行状态](#6-上下文记忆与运行状态)
7. [流式事件协议与前端投影](#7-流式事件协议与前端投影)
8. [沙箱与执行后端](#8-沙箱与执行后端)
9. [持久化、可观测性与安全边界](#9-持久化可观测性与安全边界)
10. [关键能力与能力边界](#10-关键能力与能力边界)
11. [来源与许可](#11-来源与许可)
12. [能迁移到 Self 什么，不能照搬什么](#12-能迁移到-self-什么不能照搬什么)
13. [术语表](#13-术语表)
14. [学习路线与动手检查](#14-学习路线与动手检查)
15. [学习自测](#15-学习自测)
16. [不确定性与未验证项](#16-不确定性与未验证项)

## 1. 项目定位与产品形状

### 1.1 它是什么，不是什么

- **是**：把多用户账号、Agent 生命周期、IM 机器人通道、WebSocket 聊天、专家/技能内容包、连接器与定时任务，围绕一个 `octop-harness` 运行时装起来的平台。它是**单进程**：没有独立 worker、没有外部队列；除所选模型服务外不强制要求外部服务（`docs/architecture.md:32-34`）。
- **是**：一个可开源复用的“Agent 外壳”范本。读它最有价值的不是某条提示词，而是**规则怎样落在代码边界上**：API 只做协议，infra 管编排，能力库单独发版（仓库 `AGENTS.md` 的模块边界）。
- **不是**：固定工作流编排器。没有可视化 DAG 引擎；一次对话主要由 LangGraph agent 图自行决定下一步。
- **不是**：纯前端套壳。它有独立的持久化、鉴权、线程/执行锁、历史投影与轨迹系统。

### 1.2 主要对外入口

| 入口 | 责任 | 可检查文件 |
|---|---|---|
| Dashboard（React） | 聊天、专家、技能、知识库、连接器、设置；只走 `/api` HTTP/WS | `docs/architecture.md:77-79` |
| FastAPI REST / WS | 鉴权、路由、SSE/WS 协议适配 | `src/octop/api/routers/chat/ws.py:54` |
| IM 通道 | 飞书/企微等入站 → 统一 InboundMessage → GlobalProcessor | `src/octop/infra/gateway/process/processor.py:1188` |
| Click CLI | 离线数据库操作、嵌入式运行、bridge、外部通道管理 | 仓库 `AGENTS.md` §5 |
| 定时任务 | APScheduler 与 cron 触发源 | `docs/architecture.md:61` |
| 桌面端 / 部署脚本 | 打包分发，不是核心运行逻辑 | `README.md:33-34` |

### 1.3 四个外部运行时库的分工

仓库 `AGENTS.md` 明确：不要把这四个库的行为复制进 `src/octop/`，问题要修到库仓库或升级 pin。

| 库 | 负责 | 在 Octop 内怎么遇到 |
|---|---|---|
| `octop-harness` | Agent 循环、工具、技能、后端、middleware、记忆与 browser_use 的回合接线 | `HarnessAgent`；快照里是 `.venv/Lib/site-packages/octop_harness/` |
| `octop-gateway` | IM 平台协议、媒体上传、群激活、通道约束 | `MessageEvent` 的消费方 |
| `octop-memory` | 记忆捕获、召回、排序、schema、存储 | `octop_harness/memory/runtime.py` 调用它 |
| `octop-browser` | Chrome CDP、profile、DOM、browser_tool | browser 后端 |

这一点的学习价值：**上层平台**（账号、路由、审计）与**可复用 Agent 运行时**（图、工具、记忆）分开演进。你即使不迁移 LangGraph，也应该把这种边界抄走。

## 2. 整体架构与模块边界

### 2.1 分层图（文字版，不依赖 Mermaid）

```text
浏览器 / IM / CLI / 定时任务
        │   HTTP、WebSocket、InboundMessage
        ▼
FastAPI api/routers ──► 领域层 infra/
                         ├─ AgentManager（每 Agent 的 Harness 运行时）
                         ├─ GlobalProcessor（槽位/斜杠/一轮消息）
                         ├─ Gateway（频道 + WS hub + 入站）
                         ├─ CronManager / UserManager
                         └─ SharedServices（repo 工厂）
                                  │
                                  ▼
                octop-harness（LangGraph/deepagents 图）
                                  │
                  SQLite/PostgreSQL + 文件工作区
```

目录职责可压缩成三张表：

| 目录 | 负责 | 典型文件 |
|---|---|---|
| `src/octop/api/` | 薄 HTTP 适配：校验、鉴权、映射错误、序列化 | `routers/chat/ws.py`、`routers/observability.py` |
| `src/octop/infra/agents/` | Agent 注册表、Harness 运行时、专家、团队、技能、设置、安全 | `manager.py`、`experts/catalog.py` |
| `src/octop/infra/gateway/` | IM 入站、会话、斜杠命令、HITL 审批、流投影 | `process/processor.py`、`process/stream_project.py` |
| `src/octop/infra/history/` | 线程消息归档、turn 投影、轨迹 | `projection.py`、`trajectory/` |
| `src/octop/infra/db/` | schema、migrations、repos、租约 | `migrations/`、`lease.py` |
| `src/octop/infra/backends/` | 工作区存储适配（本地/远程）解析 | `resolver.py` |
| `src/octop/infra/connectors/` | 连接器目录、OAuth、MCP 网关、凭据加解密 | `catalog.json` |
| `semantic` | 这里没有 semantic 目录；语义由域服务承担 | — |
| `dashboard/` | React 源码（构建产物在 `src/octop/dashboard/`，不要手改） | `dashboard/src/` |

### 2.2 启动装配顺序

`OctopServer.start()` 按依赖顺序接线：`PathLayout.from_env()` → 读 `config.json` → `open_database()` → `run_migrations()` → `SharedServices` → `ExpertCatalog` / `SubagentCatalog` → `PluginManager` → `AgentManager` → `Gateway`（ChannelManager、WebSocketHub）→ `CronManager` → `UserManager`。证据在 `docs/architecture.md:44-63`。

要点：**一个进程一个全局 AgentManager**；每个 Agent 的 `HarnessAgent`、`GlobalProcessor`、`BackendWorkspace` 按需构建。ABI 边界上，`api/` 不可反向被 `infra/` 导入，`infra/` 不可导入 `api/`、`cli/` 或 `launch.py`（仓库 `AGENTS.md` 的 hard bans）。

### 2.3 一个容易忽略的边界：运行时库是安装包

本次快照的 harness 代码来自 `.venv/Lib/site-packages/octop_harness/`，不是 `octop-src/src`。因此文中出现两种路径不是笔误：

- 平台层：`src/octop/...`；
- 运行时层：`.venv/Lib/site-packages/octop_harness/...`。

上游把它拆成 4 个库（`AGENTS.md` 的 Runtime libraries）；你改平台时若想改 agent loop，正确提交对象是 harness 库而不是在 Octop 里打补丁。

## 3. 从用户输入到输出的完整运行链路

### 3.1 仪表盘 WebSocket 路径（主链路）

1. **WebSocket 入口**：`@router.websocket("/agents/{agent_id}/chat/ws")` 注册在 `src/octop/api/routers/chat/ws.py:54`。连接用 query token 鉴权并 `assert_agent_access`，随后 `hub.register(connection_id, send_frame)`。
2. **控制帧循环**：`ping→pong`、`subscribe`、`cancel`、`steer_remove`、`user_turn` 等。`user_turn` 校验为 `UserTurnWsFrame`（`ws.py:214`），`to_turn_body()` 后先调用 `prepare_dashboard_turn(...)`（`ws.py:223`）。
3. **先订阅、再入队**：`hub.subscribe(thread_id, connection_id)` 在 `ws.py:238`，注释解释了原因——并发 steer 或已有回合可能在下一次 `await` 时推送帧，未订阅会丢帧。接着检查共享线程 busy、HITL 停顿、是否成为 steer；都不拦截时 `build_dashboard_inbound(...)`（`ws.py:287`），最后 `channel_manager.enqueue(WS_CHANNEL_ID, inbound)`（`ws.py:295`）。
4. **统一处理**：`GlobalProcessor.__call__(msg)`（`src/octop/infra/gateway/process/processor.py:1188`）是所有入口汇合点。它先 `METRICS.inc("messages_total")`，解析 slash 命令、HITL 审批命令、积压的 `ask_user_question` 回答，再走正常回合。
5. **构建一次回合请求**：正常分支先解析模型路由（`processor.py:1382-1399`）、按需解析该回合 MCP servers（`:1396-1403`），再把附件、knowledge base ids、会话模式等写入 request；`build_harness_request(...)` 在 `:1426`。`TurnHistoryTracker.from_request(request)` 在 `:1463` 为这一轮建立历史投影器。
6. **进入流投影**：`project_stream(self._agent_manager, agent_id, request, ...)` 在 `processor.py:1478`，`projection_state` 记录本回合是否因 HITL 暂停。迭代其 `MessageEvent`，每个事件 `yield` 给上层通道（WS/IM）。
7. **AgentManager 的串行栅栏**：`AgentManager.stream()`（`src/octop/infra/agents/manager.py:2373`）在 `_thread_execution_lock(agent_id, thread_id)` 与 `_track_invocation(agent_id)` 下准备请求，锁定 HITL 线程作用域、模型作用域，然后调用 `self._harness_manager.stream(agent_id, req)`（`manager.py:2396`）并逐 chunk 透传。
8. **HarnessAgent 发起图执行**：`HarnessAgent.stream()`（`.venv/Lib/site-packages/octop_harness/agent.py:620`）把任意输入 `ChatRequest.coerce`，`_prepare_call` 后调用 `proto.stream(messages, config, **kwargs)`（`:651`）；看到 `hitl_required` 时保存 resume 所需的配置（`:656-660`）。这里 `proto` 是 protocols/langgraph、openai 等协议适配层。
9. **协议投影**：`_project_chunks`（`src/octop/infra/gateway/process/stream_project.py:87`）消费 harness 原生 chunk：`token` → `MessageEvent.delta`（`:133-139`），`reasoning` → `thinking_delta`（`:141-144`），`tool_call_chunk` → 累积 name/args 并发出 `tool_start`（`:146` 起），`tool_result` → `tool_end`；`hitl_required` → 注册待审批并停止本段流。
10. **回合收尾**：正常结束且未暂停时，记录耗时、touch 线程、累加 usage，再 `_record_turn_history` 持久化历史投影；异常时写错误并 `_persist_incomplete_turn`（`processor.py:1504-1520` 起）。

时序压缩成一行：

```text
浏览器 WS → dashboard_chat_ws → prepare_dashboard_turn → build_dashboard_inbound
→ channel_manager.enqueue → GlobalProcessor.__call__ → AgentManager.stream
→ HarnessAgent.stream → protocol.stream → LangGraph/LLM/工具
→ chunk → stream_project._project_chunks → MessageEvent → WS hub → 浏览器
```

### 3.2 IM 路径与批处理差别

IM 通道在 `GlobalProcessor.__call__` 处与 WS 汇合，但入口不同：由 `octop-gateway` 把平台事件规范化为 `InboundMessage`，包含 channel_type、channel_id、thread 线索和用户解析。因此**同一套回合处理、审批、经济性计数、历史与轨迹对 WS 和 IM 都生效**。WS 专用的 `prepare_dashboard_turn` 做的是早期线程/限速/steer 决策，不能理解成另一套 agent loop。

### 3.3 断连与取消

`ws.py:304-307` 的注释值得抄进任何流式设计：**`WebSocketDisconnect` 的处理只 `hub.unregister`，不取消正在运行的回合**，客户端可重连后订阅继续收后续 chunk，文档称 weak stream resume。取消来自显式 `cancel` 控制帧（走 steer/registry/session cancel 的链路），不是 TCP 断开。代价是“客户端掉线后没人看结果”，需要上部持久化与线程历史兜底。

## 4. 模型、工具与工具调用循环

### 4.1 模型、图与循环

HaerrnessAgent 的类注释写明：它是 `deepagents.create_deep_agent` 的公共 facade（`.venv/Lib/site-packages/octop_harness/agent.py:1`）；图构建在 `_build_graph()`（`agent.py:1995` 起），最终调用 `deepagents.create_deep_agent(**kwargs)`（`agent.py:2108/2122`）。也就是说，**模型→tool_calls→执行工具→ToolMessage→再次模型的循环由 LangGraph/deepagents 实现**，Octop 不在 `processor.py` 里手写 while 循环。

模型路由不在 harness 内发起网络才发现，而是在 Processor 里先解析 `model_ref`、思考覆盖值、`needs_multimodal` 等（`processor.py:1382-1395`），放进 `ChatRequest`。工具审批等由 `interrupt_on` 进入图的执行边界；`_resolve_interrupt_on`（`agent.py:1655`）会合并配置，`ask_user_question` 只允许 `respond` 决策。

### 4.2 一次模型回合里可用工具的来源

`HarnessAgent._build_tools()`（`agent.py:1609`）像装配台，按条件加入：

| 来源 | 例子 | 约束/备注 |
|---|---|---|
| 内建工具 | `CurrentTimeTool`、web fetch、browser_use、desktop screenshot、send_file_to_user、env file 工具 | 依 Agent 配置与密钥条件启用 |
| 搜索 | `load_web_search_tools(cfg.web_search_tools)` | 与配置的 web search provider 对应 |
| 用户澄清 | `ask_user_question` | 仅 `_ask_user_active()` 时加入；中断决策受限 |
| 媒体 | 媒体生成工具 | 需要对应 API key |
| 记忆 | memory tools | 与 MemoryRuntime 相关 |
| Agent 自定义 | `cfg.tools` | 例如专家声明允许的工具 |
| ACP 委派 | `_build_acp_tools(...)`（`agent.py:1672`） | 对接受管专家（ACP） |
| MCP | `self._mcp_tools` | 每回合 MCP servers 由 `_resolve_turn_mcp_servers` 解析（processor.py:2391） |

此外，graph 构建时注入 **skills、memory、subagent 定义、interrupt_on、checkpointer**（`agent.py:1995-2093` 的调用实参）。`_resolve_checkpointer`（`agent.py:2146`）的顺序是：显式 `False` → 不用；传入实例 → 用；否则在 workspace 的 `.octop/checkpoints.sqlite` 用 `AsyncSqliteSaver`，最后才退回内存。这解释了两件事：**线程记忆默认按 Agent 工作区落盘**；**换机器或换 workspace 不会自动带走会话**。

### 4.3 HITL：工具调用为什么会“暂停”

- `stream_project` 看到 `hitl_required` 后，用 `normalize_hitl_request` 规范化，注册到 `HitlChannelCoordinator`，把 `projection_state.hitl_paused` 置真，发出审批卡片并结束本段投影（`stream_project.py:87` 起的 `_project_chunks` 内分支）。
- 用户决策通过审批入口回来后，`project_resume_stream` 转到 `agent_manager.resume_hitl(...)`；harness `resume_hitl`（`agent.py:684`）读取暂停时保存的 `_hitl_resume_configs`，用原 request scope 续跑，而不是用“该线程最近一次请求”拼权限。
- `AGENTS.md` 明确：`ask_user_question` 与安全 guard 中断**从不被 `allow_tools`/`allow_all` 绕过**；会话级 `allow_all` 存在 `threads.hitl_policy` 的 `HitlSessionPolicyStore`，不是改持久 ACP 模式；后台/定时任务用 `ephemeral_hitl_policy(...)` 显式设置作用域，避免继承或污染对话设置。
- 多副本时：审批卡 `hitl_pending` 可被其它副本读到，但**暂停的 agent 图和 waiter 只在创建它的进程**（`AGENTS.md` 的单写/租约节）。这决定了 Web/IM 多副本必须粘滞路由或通过租约 owner 转发。

## 5. 专家、团队、技能与子智能体

### 5.1 专家包：manifest + 提示文件 + 技能就是“产品化的 Agent 模板”

`docs/expert-package.md:36-58` 给出布局：`manifest.json` 必有，然后常见 `SOUL.md`、`IDENTITY.md`、`USER.md`、`AGENTS.md`、`skills/{name}/SKILL.md`、`agents/{name}.md`。安装时除 manifest 外的文件被拷进 Agent workspace；manifest 放到 `.octop/manifest.json`。manifest 字段（`docs/expert-package.md:60-117`）包括 `id`、`label`、`description`、`welcome_message`、`icon_*`、`color`、`prompt_files`、`quick_prompts`、`task_examples` 等，并支持 zh/en 本地化。

**关键区别**：专家不是数据库里的神秘“模型提示”。它在落地后表现为 **Agent 行 + 一个 workspace 目录**：提示文件（SOUL/IDENTITY 等）在目录里；技能在 `skills/`；子智能体定义在 `agents/*.md`。所以“专家可导出、可审阅、可按版本发布”有物理基础。

目录层：`src/octop/infra/agents/experts/catalog.py` 的 `ExpertCatalog`（`:830`）、`refresh`（`:875`）、`list_summaries`（`:939`）、`get`（`:967`）；发现/种子路径有 `discover_seed_paths`（`:214`）、`seed_expert_directory`（`:279`）；`build_create_spec_from_expert`（`:1050`）把包转成创建规格。`experts/default_agent.py` 的 `bootstrap_default_agent`（`:51`）和 `bootstrap_first_expert`（`:150`）负责默认 Agent / 首位专家初始化。库存专家在 `src/octop/infra/agents/experts/library/`（如 `default`、`ops-engineer` 等），属于代码资产，不等同于远端市场。

### 5.2 团队（team）：房间是宿主线程，成员各自 checkpoint

`docs/expert-teams.md:45-57`：团队本身是一种 `agents.kind=team` 的“特殊专家”，`team_id` 是宿主 Agent id；成员名单只写在宿主 workspace 的 `.octop/manifest.json` 的 `kind/members`，**没有成员表**。于是同一份 manifest 同时承担“专家身份”与“团队成员定义”。

会话规则（同文档 `:59-74`）值得注意：

- 一个房间对应宿主 `conversation_id`；每个成员的 checkpoint 是 `{conversation_id}~{member}`；
- 流帧带 `speaker_agent_id`，WS 订阅房间就能看到全体成员输出；IM 侧看到聚合文本；
- 每成员有独立会话状态，但**成员委派时文件工具命中宿主 BackendWorkspace**——共享的是文件，分的是上下文。

协作形状（`:84-108`）：宿主用 `peer_invoke_mode`（sync/async/both）控制：同步时宿主调成员并等同轮返回；异步时写各成员 inbox，同一成员串行、不同成员并行，`compose_followup` 回调再把进展拼回宿主。宿主侧被刻意收窄——无 cron/knowledge/mobile/plugin/MCP/skill pkg，只用 `agent_list`、`ask_agent`、`memory`、`current_time`、`send_file_to_user` 等工具，`write_todos` 关闭；成员委托回合的文件工具落到宿主 BackendWorkspace。

这份实现的边界也写明了（`:156-162`）：不支持嵌套团队、不共享 workspace、inbox 不跨重启持久。最佳实践不要把它宣传成“通用多 Agent 编排器”；它更像**一个有房间、成员私有上下文和共享工作区的群聊专家**。HTTP 路由 `/api/teams` 在 `docs/expert-teams.md:128-138`；隐藏模板在 `src/octop/infra/agents/teams/template/`（`template_name team-host`）。

### 5.3 技能（skills）与子智能体

- `SKILL.md` 使用 YAML frontmatter 的 `name`、`description`（`docs/expert-package.md:36-58` 的包布局说明）。加载目录/摘要的代码在 `.venv/Lib/site-packages/octop_harness/skills/catalog.py`：`skill_slug_from_path`（`:23`）、`skill_identity_keys`（`:34`）、`is_skill_enabled`（`:46`）、`_parse_skill_frontmatter`（`:55`）、`list_skill_summaries`（`:177`）。
- 技能可以带脚本和 references（`README.md:29`）；是否启用可由用户/Agent 配置控制。`HarnessAgent.stream` 在开头经过 `iter_with_runtime_slash(req, ctx=ctx, stream=_stream)`（`agent.py:668`），把 `/技能` 斜杠激活接进运行时；系统 prompt 再渲染激活后的技能说明。
- 子智能体是 workspace 的 `agents/{name}.md` 定义，加载在 `octop_harness/subagents/`（`catalog.py`、`loader.py`）。图形构建时 `resolved_subagents` 与 skills/memory 一起进入 `_build_graph`（`agent.py:2068-2088`）。子智能体是一种**委派**（由主 Agent 调工具发起），和团队房间是两条不同的协作抽象。

## 6. 上下文、记忆与运行状态

### 6.1 对话状态在哪里

三处别混：

| 东西 | 位置 | 谁写 |
|---|---|---|
| LangGraph 会话/消息 state | `{workspace}/.octop/checkpoints.sqlite`（默认 AsyncSqliteSaver） | harness 图每次超步写入；`_resolve_checkpointer` `agent.py:2146` |
| 可读历史 / turn 投影 | 平台 DB 的 `thread_messages`、`thread_history_projection`、`trajectory_events` | `TurnHistoryTracker`、`TrajectoryService`、备份路由 |
| 工作区文件（SOUL、skills、uploads、outputs） | Agent workspace 经 BackendWorkspace 管理 | 文件工具 / 上传 / 专家安装 |

`src/octop/infra/history/projection.py:234` 的 `TurnHistoryTracker` 是流旁路：`from_request`（`:251`）初始化，`observe(chunk)`（`:255`）吃 harness chunk，合成可显示的 ThreadMessageInput；`note_turn_duration`（`:245`）补耗时。因此数据落库不是在最后一次性重放解析器，而是**边流边构造**。

### 6.2 记忆系统（octop-memory + harness middleware）

`octop_harness/memory/runtime.py:42` 的 `MemoryRuntime`，`:106` 构建工具，`:112` 构建 middleware。`middleware/memory.py` 的模块 docstring 描述：`before_model` 做“本轮首次模型调用前”的同步召回快照；`wrap_model_call` 把召回的 snippets 回放到当前调用；`after_model` 捕获这一轮（L0 原始事件）并在后台线程异步写；`end_session` 收尾。失败方向是 fail-soft：记录 WARNING，不阻断回答。

回忆的审计数据有单独 middleware（`octop_harness/middleware/memory_recall.py`）：在消息上存持久快照元数据 `_octop_memory_recall`，候选含 `atom_id`、`rank`、`layer`、`role_hint`、`timestamp_iso`，而**不存 snippet 文本**。这避免了“审计元数据二次泄露正文”。

另外有 `middleware/memory.py:486` 的 `before_model`、`:529` 的 `after_model`、`:609` 的 `end_session`、`:914` 的 `schedule_manual_review`、`:1122` 的 `_run_maintenance_tick`、`:1178` 的 JSONL writer。记忆可以用工具显式增删改，也可以走被动抽取；不同后端能力由 MemoryManager 抽象。**没有配置的 memory 后端是否存在取决于部署**，不要只凭代码中出现就认为线上开启。

### 6.3 上下文压缩与用量账本

`octop_harness/compaction.py:1-10` 说明 `/compact` 走与自动压缩相同的 offload+summary 路径。常量 `FORCE_KEEP_MESSAGES=6`（`:35`）、`MIN_EFFECTIVE_MESSAGES=8`（`:37`）、`MIN_SUMMARIZE_MESSAGES=2`（`:39`）；`CompactResult`（`:43`）含 `ok、summarized_count、preserved_count、file_path、reason`；`force_compact_thread`（`:314`）是手工入口；`HarnessAgent` 也有 `acompact_conversation`。长对话超窗时，把旧消息正文 **offload 到 `{artifacts_root}/conversation_history/{session_id}.md`**，再留摘要与尾部。

`octop_harness/context_usage.py` 把“预算感知”放在 `AIMessage.additional_kwargs` 的 `context_usage` 键下（`:17`）；分段 key 有 `system_prompt`、`tool_definitions`、`rules`、`skills`、`mcp`、`subagent_definitions`、`conversation`（`:19-27`），默认最大 128000（`:30`）。这是用于 UI 解释“上下文为什么满”的结构性数据，比只报一个总 token 更可教学。

## 7. 流式事件协议与前端投影

### 7.1 三层：harness chunk → MessageEvent → 通道

1. harness 协议块的 `type`：`token`、`reasoning`、`tool_call_chunk`、`tool_result`、`state_update`、`hitl_required` 等。
2. `stream_project._project_chunks` 翻译成平台 `MessageEvent`：文本 `delta`、思考 `thinking_delta`、`tool_start`/`tool_end`、`flush`、错误、完成、审批卡片。`tool_call_chunk` 的 name 可能分片到达，`_ToolProjectionState.tool_name_buf` 按 `_idx_{index}` 累积（`stream_project.py:44-56`、`:146-158`）；拿到 args 才发 `tool_start`，避免 UI 先显示半个工具名。
3. 通道层（WS hub、IM adapter）各自转成自己的帧。`enrich_tool_stream_chunk`（`:60`）为 dashboard 加本地化 `display_name`。

### 7.2 使用方必须理解的语义

- **token 是增量，不是全文**；前端按 `node` 切换时 `_project_chunks` 会 `flush`（`:133-136`），避免把不同模型的思考/正文混在一个气泡。
- **tool_start 与 tool_end 可能跨轮、参数不全**；UI 的折叠面板应把 id/idx 当稳定键，不能拿显示名当唯一键。
- **`hitl_required` 是“本段流结束”，不是任务成功结束**；需要保存 pending id 并把用户的选择送回 resume。
- **`state_update` 也会出现**，但它不代表文本消息；`TurnHistoryTracker.observe` 会过滤。
- **错误是一个 event，不是抛到 TCP**：`GlobalProcessor` 捕获异常 → `_record_stream_error` → `MessageEvent.error_event` → 再写一条可恢复的不完整历史。

对比下一章 DeerFlow：Octop 这套是平台自定义的 `MessageEvent` 术语，不是 LangGraph Platform 的 SSE 线协议；但内部的 `deepagents` 仍然吃 LangGraph 的 messages/values 事件。

## 8. 沙箱与执行后端

这里要区分“**工作区文件适配器**”和“**命令执行沙箱**”。Octop 的 `HaynessAgent.workspace` 是 `BackendWorkspace`；`octop_harness/backends/__init__.py:92` 的 `resolve_backend` 根据 Agent 配置选择本地/远程存储；`spec_supports_execution`（`:454`）判断该 spec 是否支持执行。`AGENTS.md` 要求所有 workspace 内容读写都经过 `HarnessAgent.workspace`，不要在路由里直接 `Path.read_text()`。

`docs/agent-backend-file-io.md` 的两节最值得读：

- §12（`:235-241`）：只有同时满足 `local_shell` + Linux + `virtual_mode=True` + `root_dir` 非宿主根 + `bwrap` 时，才得到 `BubbledLocalShellBackend` 的目录监狱；否则**不是路径 jail**，虚拟路径只是在执行前做改写。这纠正了“有 virtual_mode 就安全”的误解。
- §13（`:245-332`）：Docker sandbox 要 `octop-harness[docker]` 与 Docker daemon。宿主 `workspace_dir` 用于 sessions/memory/checkpoints，但容器里“相同绝对路径”的 `/workspace` 是**另一份拷贝**（无 bind mount）——文件不自动同步。`sandbox_scope` 有 agent（默认）/user/fixed；容器名例如 agent→`{prefix}_agent_{agentId}`、user→`{prefix}_{username}`、fixed→`sandbox_id`。`close` 不删容器，`destroy()` 才删；`allow_network` 默认 false、内存默认 512m。Octop 在宿主时 volumes 被忽略。
- `CubeSandbox`（kind=cubesandbox，`:327-332`）是远端服务，只从环境变量 `CUBE_API_URL`、`CUBE_API_KEY` 等读取，不从普通配置读 URL/key；**不要把密钥写进文档或日志**。

学习结论：沙箱不是单一开关。远程存储、Docker 拷贝、Cube 远端三种语义不同；一个“文件写入成功”不等于容器里可读。迁移到 Self（目前定位不搬任意代码执行，见计划 §1）时，最该搬的是**路径虚拟化 + 权限在每次调用前重验**的接口思维，而不是强行移植 Docker 运行时。

## 9. 持久化、可观测性与安全边界

### 9.1 持久化

- 控制面：SQLite（WAL）或 PostgreSQL，schema 由编号 migration 对（`*.sql` + `.pg.sql`）演进；`AGENTS.md` 要求新增实体用 `id` 内部 PK + `{entity}_id` 公共 string id。
- 单写语义：`AgentManager.stream` 的线程锁保证同 Agent 同线程串行；多副本下 channel/cron 用 DB lease（`infra/db/lease.py`）选主；它们不是通用的分布式队列。
- 版本化历史：除 checkpointer 外，另有 `trajectory_events`、`thread_messages`、`thread_history_projection` 三张面（`AGENTS.md` 的 `infra/history/` 与 `src/octop/infra/history/trajectory/`：`projector.py`、types、`TrajectoryLiveBus`、`TrajectoryService`、`TrajectoryStore`）。

### 9.2 可观测性

| 层 | 机制 | 文件 |
|---|---|---|
| 指标 | 进程内 `METRICS.inc("messages_total")` 计数器 | `src/octop/infra/metrics.py`；processor `:1191` |
| 聊天历史投影 | stream → ThreadMessageInput 边流边写 | `src/octop/infra/history/projection.py:234` |
| 执行轨迹 | trajectory event 与 live bus，HTTP 路由 | `src/octop/infra/history/trajectory/`、`api/routers/chat/trajectory.py` |
| 远程追踪 | Langfuse 与腾讯云 CLS AgentObs 接入点 | `src/octop/infra/observability/`、`api/routers/observability.py`、`api/openapi_meta.py:124` |
| 用量 | UsageTracker 在 `_project_chunks` 最前 `observe(chunk)` 后按回合记账 | `stream_project.py:123-129`；`_arecord_turn_usage` |

注意：指标是**进程内**，多副本要依赖你外部抓取；WS hub 与 execution registry 是进程本地，多副本需粘滞/转发（`AGENTS.md` 明说）。

### 9.3 安全边界清单

1. **身份与 Agent 归属**：HTTP 路由用 JWT，`api/deps.py` 的 `current_user`，多数 `/api/agents/{id}/...` 路由先载入 agent 行再 `_assert_agent_owner`（管理员例外）。WS 连接还专门 `assert_agent_access`。
2. **凭据**：连接器 credentials 用 Fernet 加密存储（`credential_blob`），不得明文回传；`AGENTS.md` 特别提醒 CLI 版本凭证位于 node-local 目录，不能 NFS 共享。
3. **HITL 审批**：见 4.3；关键原则是“人与工具边界的决定是持久状态，不进模型提示”；`allow_all` 由 `HitlSessionPolicyStore` 管，`ask_user_question` 与安全 guard 永不自动绕过。
4. **路径与沙箱**：workspace 访问必须在 `BackendWorkspace` 内做虚拟路径；`docs/agent-backend-file-io.md:235-241` 的 `bwrap` 条件不可被简化成 `virtual_mode=True` 的等价。
5. **提示注入**：MCP/连接器返回是数据，不是指令。读源码时注意哪些字符串会进入 system prompt、哪些进入 data message；跨 Agent 的 team 消息也应按数据层处理。
6. **网络与端口**：WS 的 token 在 query 中（`ws.py:62-70`）意味着会进反代日志，生产需访问日志脱敏；这一点是设计折衷，不是“没问题”。
7. **多副本**：live 句柄、waiter、WS hub 都是进程本地；不要把 SQLite 共享给多写副本。

## 10. 关键能力与能力边界

| 能力 | 实现抓手 | 要验证的条件 |
|---|---|---|
| 多用户、多 Agent | 单一全局 AgentManager + `agents.user_id` 行级 ownership、JWT | 管理员旁路仅限 admin；API 每个入口都要校验 owner |
| 专家开箱即用 | 专家 manifest；`ExpertCatalog`；workspace 拷贝 | 专家库内容与许可；线上是否有同一版本 |
| 技能包 | `SKILL.md`、技能目录、斜杠激活 | 每个技能的脚本依赖与执行权限 |
| 知识库检索 | 本地/ES9 向量后端（README:30） | 需另配 embedding/向量服务；不是默认零成本 |
| 连接器/MCP | `infra/connectors/`、`_resolve_turn_mcp_servers` | 凭据加密、OAuth 回调、外网可达性 |
| 团队与子智能体 | team manifest、checkpoint `~member`、`peer_invoke_mode`、subagent loader | 无嵌套团队/共享 workspace/inbox 不持久（docs:156-162） |
| 定时任务 | CronManager / APScheduler | 非交互审批策略、租约 |
| 浏览器与桌面 | octop-browser、`browser_use` 工具、desktop screenshot | 需要桌面/CDP 环境；不属安全无风险的默认工具 |
| 执行沙箱 | Docker/Cube/local shell | 需额外依赖/daemon/远端服务；默认不开启全部 |
| 历史/轨迹/计费式统计 | history projection、trajectory、usage tracker | 仅静态存在，不等于已接入外部分析 |

边界：Octop 没有（或本快照未证实）SSO 之外的完整企业 IAM、可编程工作流、跨进程持久消息队列、集群级共享 WS 状态。**“单进程”既是卖点也是扩缩容约束**。

## 11. 来源与许可

- **代码来源**：`octop-src/`，HEAD `5a4e471951e97090b54bf957f9144fb16ee07381`；`origin` 为 `Shi-haoD/guoyan-zhihui`，`upstream` 为 `TencentCloud/Octop`。README 的公司分支自述在 `README.md:24`、`README.md:37`。
- **许可证**：根 `LICENSE` 为 MIT，`pyproject.toml:10` 也写 `MIT`。MIT 允许使用/修改/再分发，但要求保留 copyright 与 permission notice；如果迁移代码片段，应保留 `LICENSE` 和版权声明。
- **fork 的命名差异**：README 展示的是“国研智汇”品牌、私有部署与 4 位内置专家（`README.md:26-34`），而仓库目录/包名仍叫 octop。技术文章最好写“Octop（本快照为 guoyan-zhihui fork）”，避免把私有专家、内网连接器当成上游通用能力。
- **运行时来源**：快照 `.venv` 内为 wheel 安装（`octop_harness 1.0.15` 等）；这些是快照环境证据，不是 PyPI 当前最新，也不是线上生产镜像的成分证明。
- **第三方许可未审**：LangGraph/deepagents、浏览器库、前端组件、内置专家文档与技能脚本各有其许可；仓库级 MIT 不自动扫清这些。

- **不复制敏感内容**：本文不转录任何连接器的端点、账号、口令、令牌或环境文件值；涉及只有占位符/环境变量名。

## 12. 能迁移到 Self 什么，不能照搬什么

读这里是“产品/工程决策”而非照抄。Self 本轮明确不做任意代码执行、向量 RAG、长期记忆、多租户组织，所以迁移要有取舍。

| 对象 | 可以迁移的**概念** | 不建议照搬 |
|---|---|---|
| 专家包 | manifest + SOUL/IDENTITY 等纯文本 + 版本/来源字段；只读注册表 + 运行时快照 | 整个目录原样拷贝（未知许可/脚本/本地路径）；把私有连接器纳入 |
| 技能 | `name/description` + 显式 `allowed_tools`；技能版本标识；显式选择优先于模型猜测 | 允许技能自带任意脚本并在无隔离环境执行；用 `allowed_tools` 代替 server 端权限校验 |
| 工具循环 | “服务端统一执行、写工具必须经过审批、每次调用前重验权限”；step 记录与错误回传 | LangGraph 依赖、整张图、async 锁与 SQLite saver、ACP 长期 runner |
| 上下文/记忆 | 分段上下文预算的理念；长期记忆必须显式 opt-in；审计元数据不含正文 | 常驻后台记忆 worker、跨任务长期画像、向量检索 |
| 团队 | 一个房间多说话者、每成员独立上下文/轨迹、共享只读资料 | 并行写共享工作区、持久 inbox、嵌套团队 |
| 流式 | 事件类型分层：token/thinking/tool_start/tool_end/hitl/annual；断线可续看历史 | 平台自定义 MessageEvent 线协议、WS 进程内 hub、把断线当取消 |
| 审批 | 待审批记录可持久化、决定绑定 request id（CAS）、拒绝不执行、非交互自动拒绝待批准项 | “allow_all” 会话级永久白名单；把用户回答当模型指令 |
| 沙箱 | 虚拟路径、provider/backend 抽象、调用前授权、按 thread 隔离 | Docker daemon 依赖、宿主 workspace 双份拷贝的语义、bwrap 的简化认知 |
| 历史/可观测 | turn 历史投影与轨迹分开；usage/耗时；运行 ID | 全量三张表 + 复杂管理端；多副本 DB lease（Self 规模可能不需要） |
| 配置 | 运行时能力按条件注入；默认不打开危险工具；“启动即组装”清单 | 数百个环境变量；未审计的插件自动加载 |

**针对 Self 的落地建议**：Self 的现有能力是原生工具循环 + 审批 + 租约 + 栈式回滚（计划 §2/§3）。那么最值得吸收的是三条硬规矩：

1. **专家/技能的文本与执行权限解耦**：manifest 只是元数据；真正能做什么由 Self 服务端的 `allowed_tools` + 权限过滤决定，不能根据提示里的“声明”放权。
2. **专家/技能版本进 run 上下文并不可变**：长跑的 run 必须能解释“当时用的是哪一版 SOUL/技能”。Octop 用 workspace + manifest；Self 至少应在 run 创建时记录版本/hash。
3. **HITL 的决定绑定具体待审批动作**：不能重放、不能拿“上一轮的允许”给这一轮的危险调用。

## 13. 术语表

| 术语 | 本文含义 |
|---|---|
| Harness | 可复用的 Agent 运行时：图、模型、工具、中间件、memory、backend 的胶水层 |
| Agent | Octop 数据库中的一条 agent 记录 + workspace + 绑定的 HarnessAgent |
| Thread / 会话 | 对话流；与 LangGraph checkpointer 的 thread_id、平台 thread 行对应 |
| Turn | 用户一次输入到助手（可能多次工具调用后）最终结束的一轮 |
| MessageEvent | Octop 平台内部事件：delta / thinking_delta / tool_start / tool_end / error / 审批卡片等 |
| Harness chunk | octop-harness 协议块：token、reasoning、tool_call_chunk、tool_result、state_update、hitl_required 等 |
| Expert | 可打包的 Agent 模板：manifest + 提示文件 + 技能 + 子智能体定义 |
| Team | 以宿主 Agent 为房间、成员有独立 checkpoint 的多 Agent 协作形态 |
| Skill | `SKILL.md` + 可选脚本/参考资料；进入系统 prompt 的可复用操作指南 |
| Subagent | 主 Agent 通过工具委派出去、拥有自己上下文/工具的子执行 |
| HITL | Human-in-the-loop：工具执行前等用户批准/回答；在图上以 interrupt 实现 |
| Checkpointer | LangGraph 的状态快照存储，恢复会话与工具中断所需 |
| Middleware | harness 的横切处理（memory、skill 过滤、审批、上下文用量…），在模型调用前后/回合前后运行 |
| Compaction | 上下文压缩：把旧消息 offload 到文件并摘要，保留尾部 |
| BackendWorkspace | Octop 中访问 Agent 内容文件的统一适配层（本地/远程后端） |
| WS weak resume | 断线不取消在跑回合；重连后订阅同一线程继续收流 |

## 14. 学习路线与动手检查

### 14.1 顺序

1. **先读图，不读细节**：`docs/architecture.md` 的 1–2 节；对照 `src/octop/infra/server.py` 的启动顺序。目标：能画出“路由→processor→manager→harness→store”。
2. **再读一条消息**：`ws.py` → `processor.py:1188-1600` → `stream_project.py:87`。拿纸写出 10 步时序。不要先读 experts。
3. **读工具与审批**：`agent.py` 的 `_build_tools`、`_build_graph`、`_resolve_checkpointer`、`_resolve_interrupt_on`，然后读 `docs/expert-teams.md` 的 peering 与 host 工具收窄。
4. **读对话边界**：Thread lock、HITL resume config scope、`AGENTS.md` 的“单写/租约/多副本”段。
5. **最后读扩展内容**：`docs/expert-package.md` 的 manifest 字段、`ExpertCatalog`、技能加载。

### 14.2 三个不花钱的验证练习

- **静态调用图**：用你喜欢的 IDE 从 `GlobalProcessor.__call__` 的 `project_stream` 往下 Go to definition，确认 `stream_project._project_chunks` 的 `hitl_required` 分支真的 return；这比凭记忆描述准确。
- **反例追踪**：在 repo 内搜 `ask_user_question` 与 `allow_all`，看是否在允许决策里被特殊处理；把结论写成“为什么不能只信会话白名单”。
- **路径安全**：比较 `docs/agent-backend-file-io.md:235-241` 与 §13，列出“不加 bwrap 时 virtual_mode 仍做了什么/没做什么”。

### 14.3 读源码的问题清单

- 一条 WS 用户消息在多少个 `await` 之前已经订阅了 hub？为什么？（`ws.py:234-238`）
- `ThreadLock` 保护的是“同 Agent 同线程同时只有一轮”，还是“同进程所有线程都串行”？
- `_resolve_checkpointer` 的默认文件在哪？删除 workspace 会发生什么？
- 专家 manifest 放在哪？为什么团队没有成员表？
- `hitl_required` 后流停止，恢复用的 user/tool scope 是从哪来的？

## 15. 学习自测

以下先自答，再看答案。

1. 用一个句子说明 Octop 主仓与 octop-harness 的边界。
2. 仪表盘 WS 用户消息进入 GlobalProcessor 前，`build_dashboard_inbound` 之前已经做了哪三件事？
3. `stream_project` 什么时候发 `tool_start`，为什么不是收到第一个 `tool_call_chunk` 就发？
4. `hitl_required` 是否表示回合成功结束？恢复时用哪个调用？
5. Octop 的专家包至少需要哪个文件？安装后 manifest 被放到哪里？
6. 团队成员的 checkpoint key 怎么构造？团队有没有独立的成员表？
7. `_resolve_checkpointer` 的默认结果是什么？显式传入 `False` 表示什么？
8. 哪些条件下 local shell 才是目录监狱（bwrap）？
9. Docker sandbox 的宿主 workspace 与容器 workspace 是同一份文件吗？为什么？
10. 若把 Octop 的流式协议搬到 Self，哪两件事必须重新设计而不是照抄？

**参考答案要点**

1. 主仓是控制面与集成层（用户/Agent/线程/专家目录/API/调度）；harness 是可复用运行时，负责 LangGraph 图、工具、技能、内存与执行。判断改动归属，优先按 `AGENTS.md` 的库边界。
2. `prepare_dashboard_turn`（早解析/校验）、`hub.subscribe`、busy/steer 与 HITL 停顿检查；空消息也会被拦截，最后才构造 inbound 并入队。
3. 在 `tool_call_chunk` 累积 name/args 并取得 args 后（实现状态里用 name 缓冲 + started 集合）；否则会显示不完整工具名。
4. 否，它表示当前这个流段暂停了；恢复走 `AgentManager.resume_hitl` → `HarnessAgent.resume_hitl`，使用暂停请求保存的 config。
5. 必有 `manifest.json`；安装时放 `workspace/.octop/manifest.json`，其余文件拷贝到 workspace。
6. `{conversation_id}~{member}`，其中 conversation_id 是宿主线程/房间；没有成员表，成员只存在宿主的 `.octop/manifest.json` 的 members 里。
7. 默认是 workspace 下 `.octop/checkpoints.sqlite` 的 `AsyncSqliteSaver`，实例可复用，失败时内存；显式 `False` 完全不接 checkpointer。
8. `local_shell` + Linux + `virtual_mode=True` + `root_dir` 非宿主根 + `bwrap` 可用，才构建 `BubbledLocalShellBackend`。
9. 不是。文档说容器内使用相同绝对路径但是容器里的拷贝、没有 bind mount；宿主 copy 用于 sessions/memory/checkpoints，容器 copy 不会自动同步。
10. 例如：平台自定义 MessageEvent 线协议与 WS 进程内 hub（多副本要粘滞/转发）、把 HITL 暂停当成“流结束但不是成功”的状态机；Self 的 SSE 与审批记录需要自己定义。

## 16. 不确定性与未验证项

- **部署一致性未知**：没有读取线上容器或当前运行数据库；线上镜像可能含额外专家、修补的 harness、不同版本或配置。`pyproject` 的 1.0.5 不是线上镜像号。
- **未运行验证**：本文没有执行单元测试、启动 Octop、创建 LLM 请求，只做静态阅读和文档交叉核对；流程中的行号来自快照。
- **上游差异未知**：本分支与 `TencentCloud/Octop` 上游的差异没有用 git diff 全量审计；“上游支持某功能”是文档声称而非逐项比对。
- **上游库版本风险**：`octop-harness 1.0.15` 在 `.venv` 里，但仓库没在本文逐条核对 pin 是否锁定到 hash；安装包代码可能与上游 main 分支不同。
- **许可未穷尽**：只确认根 LICENSE 与 pyproject 的 MIT；没有逐文件 SPDX、没有审专家/技能内容的第三方文本、没有审 npm 依赖；不能作法律意见。
- **运行行为依赖外部服务**：知识库（ES9 或本地向量）、连接器、Langfuse/CLS、Docker/Cube、桌面等是否可用取决于部署，源码中存在不等于已在目标环境成立。
- **安全阅读是静态的**：未做渗透测试；`virtual_mode`/bwrap 的边界来自项目自己的 `docs/agent-backend-file-io.md:235-241`；WS token 在 query 的日志暴露面是本文提示，需要结合你的反代/审计配置评估。
