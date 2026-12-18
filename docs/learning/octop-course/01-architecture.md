# 01 全局架构与代码地图：从界面到模型的一条请求

这一章先把 Octop 放回运行现场，从界面、网关、会话、运行时到模型，画清分层与目录地图，并给出术语表和读源码的顺序。再沿一句话的传递路径说明每层职责，以及改动会波及哪里，并示范怎样用它排查故障。

> 证据基线：Octop `1.0.5`，上游源码 commit `5a4e471951e97090b54bf957f9144fb16ee07381`，MIT。以下源码路径除另行说明外，均相对素材根 `octop-src/`；`octop_harness` 不在 `src/octop` 内，而在该根下的 `.venv/Lib/site-packages/octop_harness/`，本次镜像的发行信息为 `1.0.15`。不要把发行包里的行号当成上游仓库的行号。

## 1. 先把系统分成两张地图

初学者最容易把“Octop”想成一个巨大的 Python 文件。真实代码更像两条并行地图。**控制面**回答谁在用、哪个智能体、属于哪条会话、历史写到哪里、额度多少：它主要在 `src/octop/`。**运行面**回答这一轮怎样推理、何时调用工具、何时暂停等人、上下文太长怎么办：它主要在独立安装的 `octop_harness`。控制面通过 `AgentManager` 把标准化请求交给运行面，再把运行面的流式块翻译回前端和 IM 事件。

```mermaid
flowchart LR
    UI["React Dashboard<br/>HTTP / WebSocket"] --> API["FastAPI 适配层<br/>api/routers + 中间件"]
    API --> CP["控制面<br/>GlobalProcessor / ThreadRegistry"]
    UI -. "IM 或 CLI 入口" .-> CP
    CP --> AM["AgentManager<br/>生命周期、锁、请求装配"]
    AM --> HM["HarnessAgentManager"]
    HM --> HA["HarnessAgent<br/>LangGraph 图 + 中间件"]
    HA --> LLM["ChatModelFactory<br/>OpenAI / Anthropic / Bedrock 等"]
    HA --> Tools["工具与后端<br/>文件、终端、MCP、子智能体"]
    HA --> CPK["Checkpointer / 历史投影"]
    CP --> DB[("控制面数据库<br/>SQLite 或 PostgreSQL")]
    Tools --> FS[("工作区与远程后端<br/>本地、对象存储、容器沙箱")]
    API --> HIST["历史与投影<br/>infra/history"]
    CP --> HIST
```

这里没有把每个箭头都画成函数调用：API 到控制面主要发生在网关的入站处理里，而“历史投影”既有同步的数据库写入，也有从运行事件累积出的文本与附件帧。图的用途是让你知道该去哪一层找问题，而不是替代后面的源码走读。

### 分层责任表

| 层 | 主要位置 | 负责什么 | 不该在这里找什么 |
| --- | --- | --- | --- |
| 界面 | `dashboard/src/` | React 页面、会话视图、表单、通过 fetch 或 WebSocket 发消息 | 模型循环、SQL、Python 内部对象 |
| HTTP/WS | `src/octop/api/` | JWT 中间件、路由、上传、SSE/WS、错误映射 | 新的业务规则；“薄适配”是仓库自己的要求 |
| 网关编排 | `src/octop/infra/gateway/` | 入站消息、线程绑定、斜杠命令、HITL 协调、流投影 | 工具自己的实现 |
| 智能体控制 | `src/octop/infra/agents/` | 注册与启动、专家包、技能包、策略装配、配置存储 | Provider SDK 的底层流解析 |
| 数据与文件 | `src/octop/infra/db/`、`infra/backend/`、`infra/history/` | 迁移与 Repository、工作区后端解析、版本化历史 | Agent 的提示词推理 |
| 运行库 | `.venv/Lib/site-packages/octop_harness/` | 图执行、中间件链、Skills、Memory、模型工厂、压缩 | Dashboard 页面或用户鉴权 |

仓库根目录的 `AGENTS.md` 还把运行时责任拆给四个库：Harness 管 Agent 循环、工具、技能、后端与中间件；Gateway 管 IM 协议、媒体上传、群激活；Memory 管捕获、召回、排序与存储；Browser 管 Chrome CDP。对课程来说，重要的不是背仓库名，而是见到 bug 时先问：**行为所有者在哪一个库？** 例如“审批后是否恢复图”属于 Harness/网关协调，“审批卡片怎样渲染”却可能属于 IM gateway 的原生消息能力。

## 2. 从目录进入：源码地图

先看能带你找到入口的文件，而不是逐层列出成千上万行。下表中的行号都是本次读取到的定位，不把目录名当作行为证明。

| 你关心的问题 | 打开哪里 | 这一步给你什么 |
| --- | --- | --- |
| 服务怎样起 | `src/octop/infra/server.py`、`src/octop/launch.py` | 单例依赖接线与 uvicorn 生命周期 |
| 前端聊天怎样进来 | `src/octop/api/routers/chat/ws.py:54` | WebSocket 鉴权、帧协议、入队与取消 |
| 谁分发入站消息 | `src/octop/infra/gateway/process/processor.py:292` | `GlobalProcessor` 的依赖与 `__call__` / `iter_turn_chunks` |
| 线程如何持久化 | `src/octop/infra/gateway/threads.py`、`src/octop/infra/db/repos/threads.py` | `ThreadRegistry` 与表访问的边界 |
| Agent 何时可调用 | `src/octop/infra/agents/manager.py:2365` 起 | `stream` 的锁、invocation 计数与委托 |
| Harness 的核心 | `.venv/Lib/site-packages/octop_harness/agent.py:138` | `HarnessAgent` 初始化、图、流、取消、审批恢复 |
| 图事件怎样变协议块 | `octop_harness/protocols/langgraph.py:178` | `LangGraphProtocol` 的投影规则 |
| 模型怎样被创建 | `.../octop_harness/llm/factory.py`、`.../providers/` | 提供商配置到聊天模型实例的边界 |
| 专家与技能素材 | `src/octop/infra/agents/experts/library/`、`src/octop/infra/skills/` | 内置专家包、技能包的平台实现 |
| 文件、上传与沙箱 | `src/octop/api/common/attachments.py`、`infra/gateway/media/inbound_store.py`、`infra/backend/resolver.py`、`.../backends/workspace.py` | 两种存储平面与路径边界 |
| 用户、租户与审计 | `src/octop/infra/db/repos/`、`api/middleware/jwt_auth.py` | 权限控制与数据库表 |
| 观测与配置 | `src/octop/api/routers/observability.py`、`.../octop_harness/observability/` | Langfuse、日志、用量记录 |

`dashboard/src/api/` 是前端的请求封装目录，`dashboard/src/pages/` 是路由页面；而后端 `src/octop/dashboard/` 是构建产物，目录说明明确要求不要直接改它。读源码时先把“源码目录”和“打包后快照”分开，能避免很多错觉：你在浏览器看到的静态文件不是 React 源码本身。

### 术语表：以后不再混用

| 术语 | 在代码里指什么 | 初学时的常见误解 |
| --- | --- | --- |
| Agent（智能体） | 一条有配置、工作区和运行时的受管实体，控制面用 `agent_id` 标识 | 一个 Python 函数，或仅是一段系统提示词 |
| Thread | 持久化的对话线程；入站时由会话键解析或创建，消息历史、审批暂停都围绕它定位 | 一个 WebSocket 连接；断线重连不等于新线程 |
| Session | 一词多义：入站有 `session_key`，Memory 有 `session_id`，网关有 `SessionExecutionRegistry` | 认为存在一个名为 Session 的万能对象贯穿全部层 |
| Turn | 一次用户输入触发的完整处理及其工具往返，最终有 `done` 或等待审批/错误状态 | 一次 HTTP 请求或一次模型调用 |
| Harness / HarnessAgent | 运行智能体图的组件；后者在图、checkpoint、中间件和工具执行之间做协调 | 后台任务队列，或另一套 UI 后台 |
| Middleware | 在模型或工具调用前后钩入的 LangChain/Deep Agents 风格组件，也可能直接包装请求 | 一定是 FastAPI 中间件 |
| 专家包 | `manifest.json` 加若干说明文件、可选技能/工具组成的模板目录，可被种子复制到 Agent | 已经实例化并正在运行的 Agent |
| Skill | 带 frontmatter 的 `SKILL.md` 指令单元，目录发现、可按需读取并进入模型上下文 | 一个总会自动执行的 Python 插件 |
| Plugin | 平台/运行时有 manifest 的扩展包，kind 可以是 tool、skill、hook 或 channel | 与 Expert、Skill 同义 |
| Checkpoint | LangGraph 线程状态在步骤间的持久化快照；重试、恢复与压缩都依赖它 | 仅指前端做的一个进度标记 |
| HITL | Human-in-the-loop，工具执行前暂停请求批准或回答问题，然后恢复同一图线程 | 简单地弹一个前端 toast |
| BackendWorkspace | Harness 提供的 L1 文件抽象，把相对工作区路径映射到本地、云、容器等实现 | 本机 `pathlib.Path` 的别名 |

这张表里有两个特别值得记住的结论。第一，**Thread 是持久状态的主键**，连接只是可替换的观察者；第二，**Session 不是一个统一类名**。较准确的说法是“会话键路由到 Thread，而会话执行占用由单独的注册表管理”。这样在看 `session_id`、`session_key`、`thread_id` 同时出现时，你就不会把它们当同一个变量。

## 3. 一次请求的六站旅程

1. **鉴权与适配。** 浏览器通过 `/api/agents/{agent_id}/chat/ws` 建立 WebSocket，`token` 来自查询参数，路由先调用 `resolve_user_from_token`，再检查 `assert_agent_access`。普通 HTTP 路路由则走 FastAPI 的 JWT 中间件，最后由 `current_user` 注入用户。WebSocket 不走普通的 HTTP 中间件路径，源码里能直接看到它自己处理 `missing token` 与权限错误。
2. **生成入站消息并入队。** `user_turn` 帧先校验为 `UserTurnWsFrame`，转成 turn body，调用 `prepare_dashboard_turn` 解析或创建线程；在执行前先 `hub.subscribe`，防止很快的流事件在订阅前丢掉。最后构造 `inbound` 并调用 `channel_manager.enqueue(WS_CHANNEL_ID, inbound)`，而不是在接收循环里直接跑完整 Agent。
3. **GlobalProcessor 理解上下文。** 它从 `InboundMessage` 取 `tenant_id` 作为 Agent 标识，解析用户、会话键、渠道、语言和斜杠命令；还先检查正在等待的 `ask_user_question` 能否直接吸收下一条文本。没有捷径时才通过线程注册表取得 `thread_id`，再构造 Harness 请求。
4. **控制面补齐运行时配置。** 包括模型路由、推理覆盖、本轮 MCP 服务、附件键、知识库配置、工具允许列表、会话模式和团队运行标记。随后 `project_stream` 调用 AgentManager 并把内部块投影成 `MessageEvent`。
5. **AgentManager 守边界。** 同一 `(agent_id, thread_id)` 的流由锁串行化，并登记 invocation；`_prepare_stream_request` 复制请求、补上插件 tool 配置和 Agent 运行时配置，然后委托 HarnessAgentManager。锁属于**控制面这一跳**，图内部的 checkpointer 又是另一层状态，不要混为一谈。
6. **Harness 内循环与回流。** `HarnessAgent.stream` 准备运行时上下文与线程取消事件，调用协议流；LangGraph 的节点、模型和工具事件经 `_project_*` 变成 token、tool_call_chunk、tool_result、usage、HITL 等统一事件。控制面再累计历史、用量、附件帧，最后输出带线程号和耗时的 `done`。

如果要用一句话背诵：**界面只是入口，Thread 才是坐标；GlobalProcessor 决定发往谁，AgentManager 决定何时能发，Harness 决定怎样一轮一轮地发。**

## 4. 源码走读一：WebSocket 不直接调用模型

看 `src/octop/api/routers/chat/ws.py:287–295`：

```python
inbound = build_dashboard_inbound(
    agent_id=agent_id,
    user_id=user_id,
    prepared=prepared_early,
    turn=turn,
    ws_connection_id=connection_id,
    user_is_admin=bool(getattr(user, "is_admin", False)),
)
channel_manager.enqueue(WS_CHANNEL_ID, inbound)
```

这段代码回答了两件架构问题。其一，WebSocket 路由认识的是传输层和“入站信封”，它不构造模型参数，不调用 `HarnessAgent`，也不写 LangGraph 状态；因此同一个 GlobalProcessor 也能被 IM 渠道、CLI 或测试驱动。其二，`enqueue` 意味着网络协程完成的工作是**接收和入队**，执行与流输出是另一个异步消费路径。这样前端断线时，运行仍可能继续，重连后可以按线程重新订阅；`finally` 里的注释也明确说断线不应取消进行中的 turn。

同一文件的 `cancel` 分支是反证：它先处理待发送的 steer 丢弃，再调用 `agent_registry.cancel_stream(agent_id, thread_id)` 和 `session_executions.cancel(thread_id)`。若 WebSocket 直接拥有 Agent 循环，不需要这两个跨对象调用。因此理解“谁拥有执行权”比记住路由名称更重要。

## 5. 源码走读二：GlobalProcessor 先解析，再决定线程

`src/octop/infra/gateway/process/processor.py:1345–1353` 是另一个观察点：

```python
thread_id = await self._thread_registry.get_or_create_by_key(
    session_key=session_key,
    agent_id=agent_id,
    user_id=user_id,
    channel_type=channel_type,
    channel_channel_id=msg.channel_id or None,
    channel_metadata=im_meta,
)
self._schedule_auto_thread_title(thread_id, msg.text, user_id=user_id)
```

这里没有把“来自网页的第一条消息”写死成单例线程，而是让线程注册表以会话键查或建；也就是说，渠道、用户、Agent 和渠道元数据共同决定会话归属。拿到 `thread_id` 后才安排自动标题，并检查 `executions.blocks_input(thread_id)`：有后台或定时任务占用时，普通输入可以直接收到 busy 文案，控制命令仍可取消，这体现了同一线程上的执行占用会反过来影响输入接纳。再往下才看到 `build_harness_request` 与 `project_stream`，所以**路由、并发准入、请求装配、流投影**四件事在同一个大方法里出现，但职责上仍是四个步骤。

读大型 `processor.py` 时建议在白纸上画出这四列，每见到一个 `if` 就标明它属于哪列。这样出现的 `request`、`projection_state`、`history_tracker` 不会是一团模糊的“聊天状态”，而各有明确归属。

## 6. 三条不应混淆的边界

**第一，控制面不拥有推理循环。** `src/octop/` 负责初始化、装配、审批协调与历史；真正的图和中间件在 `octop_harness`，并且该库的约束说只改行为所有者。**第二，文件存储不是数据库归档。** SQLite/PostgreSQL 保存控制面实体和可查询记录，工作区内容则通过 `BackendWorkspace`；容器后端的“同路径”甚至不是自动 bind mount，而是容器内的独立树。**第三，流事件不是模型 token 原样转发。** Harness 已经统一了 token、推理、工具调用、工具结果、状态更新、usage 等事件；控制面又把它投影成 Dashboard/IM 可消费的格式。多一次投影意味着排查“前端为何没看到某条消息”时，要同时检查运行事件、历史 tracker 和 presenter，而不能只抓一次 LLM 响应。

### 一张排障定位表

| 症状 | 先确认的层 | 一个具体检查点 |
| --- | --- | --- |
| 连接建立失败 4001 | WS 鉴权 | 查询参数 token 与 `resolve_user_from_token` |
| 能聊天但未记住专家文件 | 工作区初始化/专家 seed | `agent.workspace` 与专家同步结果 |
| 同一线程两个请求互相竞争 | 控制面会话占用或 AgentManager 线程锁 | `blocks_input`、`_thread_execution_lock` |
| 工具调用后一直不输出 | Harness 流/审批 | `hitl_required`、暂停配置与待审批记录 |
| 模型说用了某工具但 UI 没有条目 | 流投影/历史 tracker | 运行事件的工具 id 与 Dashboard 去重集合 |
| 压缩后上下文明显变短 | Harness 压缩与 checkpointer | `_summarization_event` 与摘要消息 |

## 7. 怎样继续读这套课程

推荐顺序是先“线”后“面”：用第 2 章跟完请求从 WebSocket 到 AgentManager 的控制段落；用第 4 章拆开 Harness 图与工具轮次；第 3 章解释专家和技能素材如何变成运行时能力；第 5 章再把审批、压缩、记忆、子智能体这些看似横插一脚的机制放回中间件顺序中；第 6 章才下探模型协议与用量；第 7、8 章给出存储边界和实验、安全建议。每章末尾的自检可以用来判断自己是能复述名称，还是能用源码证据指向一次真实的状态变化。

不要把八章当八个互不相干的模块。例如“上下文压缩”同时依赖图消息状态（第 4 章）、中间件（第 5 章）和历史文件（第 7 章）；“审批”既属于中间件，又依赖控制面的待审批记录与恢复接口（第 2、8 章）。每遇到一个名词，问自己三个问题：它的主键是什么？它谁写入、谁读取？它发生在模型调用前、后还是之外？

### 初学者最容易忽略的设计取舍

一是**同一个入站接口同时服务人机对话和系统触发**。定时任务、渠道消息与网页聊天最终都要变成受管线程上的一次执行，因此你在 `processor.py` 里看到很多“这是谁发来的、能不能排队、是不是取消命令”的判断并不奇怪。二是**同一个工作区不等于同一个安全域**。控制面数据库、会话日志、模型记忆可能落在宿主，而容器的文件和 Shell 可能在另一棵文件树；能读一个示例配置文件，不代表容器里的智能体也能看见它。三是**事件比最终文字更接近执行事实**。工具调用、工具结果、用量和审批暂停都是显式事件，阅读代码时应追踪事件如何被投影和记账，而不是只盯最后那句助手回复。

## 8. 把架构地图变成选型与排障工具

先给一个可操作的阅读方法：每次看到新功能，先找“行为所有者”，再找“状态放在哪里”，最后找“它何时跨边界”。用三个变动练习。第一，若是“工具审批卡片上多一个按钮”，先查 `octop-gateway` 或控制面的渠道适配，因为卡片呈现属于渠道协议层，而审批决定与图暂停在 Harness 与 HITL 协调层；不要从 `api/routers` 塞一条模型提示来假装授权。第二，若是“让技能发现目录多一个来源”，核心在 Harness 的 `BackendWorkspace.skill_paths`、deepagents 的技能中间件与 `SkillFilterMiddleware`，控制面的管理列表只是另一条扫描视图。第三，若是“新增一张可查询的任务表”，先改编号迁移和存储库，再由领域服务调用，不把 SQL 放进 FastAPI 路由，因为仓库的模块边界规定 API 只做 HTTP 校验与映射。这样的定位能避免把同一条规则复制到多个入口，最终出现网页已拦住而 IM 仍放行的漏洞。

还要留意，图中的箭头描述依赖方向，不等于进程边界：控制面与 Harness 往往在同一 Python 进程里通过函数与异步生成器调用，只有 IM 渠道、远程沙箱或外部模型才真的跨进程或跨网络。因此本地断点可能直接看到两层的调用栈，但只要规则规定由运行时库拥有行为，修复仍应放在那个库，不能因为调用栈恰好经过控制面就就近打补丁。
第二步，把一个抽象名词变成几个字段再验证。看到 Thread，问它的主键是什么，谁创建与更新，删除后是否还会留下消息；看到检查点，问它由哪个后端写，是本次进程内还是落到宿主；看到“工具审批通过”，追问决定绑定的是哪一个待审批动作，拒绝后是否还会执行。真正读懂架构的标志，不是能背出六层名字，而是能指出一个状态从哪个函数进入、被谁持久化、出错时由谁清理。遇到没有写明的事实，应回到实现或提出可证伪的假设，不能用目录名或一张示意图代替证据。

第三步，用一条最小故障链检查地图。比如“用户说网页断线后看不见后续回答”，先判定聊天帧由进程内 Hub 推送，断线不等于取消；随后分别检查连接订阅是否恢复、历史补齐从哪里来、真正的执行者是否还在运行。这样就不会把网络超时误诊为模型超时，也不会在界面加轮询却漏掉后端没有保存的根因。Octop 把传输、控制面业务和运行时库的边界暴露出来；它的代价是这些边界依靠上下文与事件约定连接，排障时要跨目录取证。学习这套源码，应当带走这种由状态变化和所有权定位的习惯，而不是仅记住方框的名字。

再往深一层，还要区分源码、发行快照、文档与测试这四种材料。源码说明一段分支存在，发行快照的行号证明本次实际读到哪个实现，测试告诉你哪些边界曾经被验证，文档则往往说明设计意图。四者不一致时，不能挑最顺眼的一份当真相；应先把差异记下来，再决定以哪个版本为准。尤其不要把仓库根 `LICENSE` 的 MIT 当成所有专家内容、技能脚本和第三方依赖的许可审查结论；也不要把 `docs/` 中的能力列表当成当前默认配置。地图给的是定位方法，最终结论仍要落到具体文件、具体分支和可重复的验证。

初学者还常把“配置存在”误当成“路径已走通”。只看见工具白名单，就推断某工具在当前专家里一定能调用；实际上还需要专家绑定、工具装配、运行时过滤和模型发出合法调用等环节同时成立。沿目录、装配、请求、状态、事件五个检查点去读，每层只回答一个问题，就能判断缺陷应落在哪层，也不会为一个局部现象重构整个系统。

## 本章自检

<details>
<summary>1. 为什么说 Dashboard 的 WebSocket 路由不是 Agent 的执行者？请给出至少两个源码行为。</summary>

`chat/ws.py` 在 `user_turn` 后构造入站信封并调用 `channel_manager.enqueue`，自己不做图调用；`finally` 注释明确断线不取消正在执行的 turn，取消则另有 `agent_registry.cancel_stream` 与 `session_executions.cancel` 两处调用。这些证据说明连接只是入队者与观察者，执行属于控制面与运行面。
</details>

<details>
<summary>2. 说出 Thread、`session_key`、`session_id`、SessionExecutionRegistry 各自回答的问题，并指出为什么不能把它们当同义词。</summary>

Thread 是持久化对话主键；`session_key` 主要用于入站路由和资源线程绑定；Memory 的 `session_id` 用来归并捕获与提取；`SessionExecutionRegistry` 管理某个线程是否被定时或后台执行占用以及取消。它们是不同层级的数据键或注册表，并没有一个统一 Session 对象包办全部。
</details>

<details>
<summary>3. AgentManager 的 per-thread 锁与 Harness 的 checkpointer 是否重复？</summary>

不重复。前者是控制面 `AgentManager` 在同一进程内让同一 `(agent_id, thread_id)` 的请求按顺序进入 Harness 的执行锁；后者是 Harness/LangGraph 对线程图状态的持久化快照，用于下一轮读取、中断恢复等。锁解决同时进入，checkpoint 保存已经发生过的状态。
</details>

<details>
<summary>4. 为什么“模型 token 到了前端”不足以证明会话历史保存成功？</summary>

因为流至少经过 Harness 事件、控制面投影、Dashboard 接收三层；历史成功保存还取决于 tracker 观察与完成路径。源码中流错误会记录失败、保存不完整回合，而成功完成才统一 touch、记 usage、记录历史。看到若干 token 只说明中间事件流过，不能代替完成后的持久化证据。
</details>

<details>
<summary>5. 如果要在 Octop 增加一种“读文件前先校验”的行为，你首先该确定什么？</summary>

先判断这是控制面业务规则、Harness 工具/中间件行为，还是具体文件后端能力。若它作用于工具调用边界，优先在 Harness 的工具包装或 FilesystemGuard 一类中间件中理解现有权限和审批顺序；不应直接在 Dashboard 过滤，也不应把逻辑复制进每个 API 路由。源码边界告诉你要改哪个所有者，再谈实现。
</details>

## 延伸阅读

- 旧独立导读：[Octop 开源项目总览](../ai-open-source/octop.md)，与本章是不同层次的入口，不在此复制其内容。
- 对照官方仓库内的地图：`octop-src/AGENTS.md` 的 “Runtime libraries”“Module boundaries”“Key patterns”。这是仓库协作约束，不等同于全部运行时实现细节。
- `src/octop/infra/gateway/process/processor.py:292` 起：`GlobalProcessor` 的依赖、`__call__` 和 `iter_turn_chunks`。
- `.venv/Lib/site-packages/octop_harness/agent.py:138` 起：`HarnessAgent` 初始化及 `stream`、`resume_hitl` 的接口。
- 下一章：[请求链路：从 WebSocket 到 AgentManager](02-request-flow.md)。
