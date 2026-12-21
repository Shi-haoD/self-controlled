# AI 专家展示与 Octop 运行时接入整改计划

- 日期：2026-12-18
- 状态：已确认并分阶段实施中（2026-12-22）。阶段 A、报告提示词预览与心跳修复、阶段 B（octop-harness 只读内核）、阶段 C1（私有工作区文件工具、交互工具和上传/文件选择 UI）、阶段 C2（隔离沙箱 execute、分析产物回传与下载卡）、阶段 C3（管理员配置的联网搜索/web_fetch、权限/配额/缓存与 SSRF 防护）与阶段 C4（用户隔离记忆、单轮只读委派、Self 定时任务工具与记忆管理页）已上线验收；阶段 D 的共享 runtime 分发、AI 报告文本生成迁移、报告运行时加固（owner/配额/工具范围）与 D3 的 PPT runtime 生成/元数据 Self 化（预览与发送提示词一致）、PPT 文档 owner/权限/HTML 转义加固与 D4 报告/PPT 运行时单一路径（删除旧 Octop 报告分支与旧提示词）已上线验收；遗留的 legacy 手写循环、本地模型报告/PPT 管线及报告审批/问答交互尚待清理。
- 实施提交：A/B 为 1a53394（feat(ai): connect octop-harness runtime and improve expert and report prompts），阶段 C1 文件工具子集为 f8f1a67（feat(ai): add private workspace file tools to octop runtime），阶段 C1 交互工具为 3911e7a（feat(ai): add runtime todos, questions and file delivery），阶段 C1 上传与文件选择 UI 为 1246c8a（feat(ai): add workspace upload and file picker UI），阶段 C2 为 245c465（feat(ai): add isolated sandbox execution and artifact downloads），阶段 C3 为 2e68158（feat(ai): add guarded web research tools for octop runtime），阶段 C4 为 e282cf8（feat(ai): add C4 memory, delegation and scheduled task agent tools），阶段 D 为 b50f722（feat(ai): unify team eval scheduler and report generation on runtime）；阶段 D 报告运行时加固为 adce949（fix(ai): harden report runtime quotas ownership and tool scope）；阶段 D3 为 dc2f407（feat(ai): migrate PPT generation and runtime metadata to Self）；阶段 D3 PPT 文档权限与 HTML 转义加固为 3128a2e（fix(ai): harden PPT document permissions and slide HTML escaping）；阶段 D4 报告链清理与预览提示词对齐为 ac8eaf7（refactor(ai): make report runtime-only and align preview prompts）；均已推送到 origin/main。
- 基线：C:/gitHub/self-controlled，HEAD 64dc33e，工作树干净。
- 触发问题：专家页不好看、专家能力弱、很多 AI 内置工具没有、Octop 内核是否真的导入。

## 1. 结论先行

**之前没有导入 Octop 内核。** 上一轮导入的是 Octop 专家市场的静态目录：3 位专家的人设与描述、20 条配套技能文案与来源哈希，以及 2 篇学习资料。它们由 Self 自己的手写 Agent 循环使用，不是由 Octop 的 Agent 运行时执行。

证据：

- Self 后端 requirements.txt 没有 octop-harness（也没有 LangGraph、Deep Agents）；在 backend 的 Python 代码中检索 octop_harness / octop-harness / langgraph / deepagents，命中为 0。
- Octop 源码自己的 AGENTS.md 明确：Agent loop、tools、skills、backends、middleware 属于 octop-harness。本机 Octop 环境安装的 octop_harness 版本是 1.0.15。
- Self 的执行路径是 backend/app/services/ai_agent.py 内的自研 for/while tool-call 循环，工具是 backend/app/api/v1/ai_tools.py 的静态清单。
- 专家页的问题和能力问题来自同一个根因：把“导入了目录数据”当成了“导入了会工作的专家”。所以仅润色卡片无法解决能力落差，而只补几个工具也会继续落后于 Octop。

整改方向：**把 Octop 的运行时库 octop-harness 真正接进 Self，但保留 Self 的身份、权限、数据库、审批、审计和前端；专家页先按“能做什么、缺什么、怎么开始”重做，并只展示有证据的能力。**

## 2. 现状核查

### 2.1 专家页：数据模型直接倒进了卡片

当前 frontend/playground/src/views/ai/agent/ExpertsPanel.vue 把同一个专家的所有字段平铺在卡片里：emoji、名称、code、内置/可用标签、标语、长描述、版本/来源/来源版本三列元数据、默认技能、7 个配套技能（每个又带类型、说明、限制长句）、6 条快捷提示和欢迎语。

线上 1440×900 截图中：

- 三列卡片从第一屏一直延伸到屏幕外，单张卡片的技能区还没显示完；
- “直接使用（基于用户输入与生成文档）”等开发者文案重复堆叠，读不到重点；
- 来源、版权版本、技能适配器类型比“专家能帮我做什么”更显眼；
- 只有展示，没有一个从卡片直接“选这位专家开始对话”的操作；
- 页面级大标题卡片 + 页签 + 内容面板 + 技能内嵌卡片，层次重复，视觉重量全压在边框和留白上。

### 2.2 运行时：只有薄自研层，没有 Octop 内核

| 能力面 | Octop 的实际实现 | Self 当前 |
| --- | --- | --- |
| Agent 主循环 | octop-harness 1.0.15 的 HarnessAgent，基于 Deep Agents / LangGraph 的状态机 | ai_agent.py 自研循环与 SSE |
| 内置工具目录 | **49 项**默认目录（filesystem 7、orchestration 2、misc 6、web 10、interaction 1、media 3、memory 3、cron 6、knowledge 1、mobile 6、teams 2、research 2；部分有条件加载或默认停用） | TOOLS 静态定义 16 项：13 个默认只读 + 2 个需审批写工具 + query_readonly 受开关保护 + tail_logs 永不开放 |
| 通用文件工具 | ls/read_file/write_file/edit_file/glob/grep | 无 |
| 代码执行 | execute（需后端/沙箱配置） | 无 |
| 联网检索/抓取 | 多个搜索 provider + web_fetch，按配置加载 | 无（只有 Self 自己的业务数据/知识库） |
| 任务规划/交互 | write_todos、ask_user_question、task 子任务 | 无 |
| 记忆 | memory_search/get/save | 无 |
| MCP 客户端 | harness 可挂载 MCP server 工具 | 有对外 MCP JSON-RPC 入口，可作为别的客户端接入；Agent 循环不是 MCP 客户端 |
| 中间件 | 上下文压缩、模型重试、PII、工具搜索/过滤、工具守卫等 | 手写硬上限（4 轮模型、每轮 2 个工具、总共 8 次、工具超时 10 秒等）；没有这套中间件 |
| 技能/工作区 | 真实技能加载、工作区读写、沙箱后端 | 技能多为一/二段说明；文档通过 generate_document 生成到 Self 产物表，不是通用工作区 |

### 2.3 现有 3 位专家与 20 条“配套技能”的真实性

- ai_experts.py 的 BUILTIN_EXPERTS 只有 3 位：office-automation（小办·办公自动化）、academic-statistical-analysis（统计分析专家）、finance-investment-research（投研报告专家）。
- ai_octop_catalog.py 的 OCTOP_SKILLS 有 20 条：4 条 ready（主要对应 docx/xlsx/pptx/pdf 文档产出）、8 条 guidance（仅给方法指导）、8 条 unavailable（依赖外部运行时，默认停用）。
- 3 位专家各列出 7 条配套技能。但 guidance 不会因写在专家卡上就变成可执行流程，unavailable 也没有被偷偷启用。当前专家主要是“人设 + 指令 + 默认技能 + 通用 Self 工具”；并不存在八套会跑脚本的 Octop 专家。

所以，**不能把“配套 7 个技能”继续展示成“专家会 7 种能力”**。UI 必须区分：直接可用、仅提供方法、需配置或尚未接入。

### 2.4 Octop 的平台边界

Octop 自身是 FastAPI 控制面（用户、线程、cron、专家、dashboard），它把执行能力委托给 octop-harness，把渠道委托给 octop-gateway，把浏览器/记忆委托给 octop-browser/octop-memory。

本次只引入真正缺的执行内核 octop-harness；**不搬 Octop 控制面、dashboard、用户/JWT、网关、数据库和连接器**。也不把 octop-harness 的源码复制到 Self：源码有独立许可与升级节奏，正确做法是像 Octop 一样固定版本依赖它。

## 3. 目标架构

~~~
浏览器
  -> Self FastAPI（身份/RBAC、专家与聊天 UI、ai_run/step/approval、SSE 出口）
        -> 内部运行请求（短时、单 run 能力，不带用户登录 JWT）
             -> self_ai_runtime：独立内部服务，固定 octop-harness 版本
                  -> 模型网关（短时凭证，不向 runtime 下发用户的真实 API Key）
                  -> Self 工具网关（MCP，按 run 校验授权后调用 Self 业务服务）
                  -> 每用户私有工作区卷
                  -> 后续：每用户/每 run 隔离的分析沙箱容器
  <- 统一事件流（run_start/tool_start/tool_result/delta/approval_required/done）
~~~

### 3.1 关键设计决策

1. **执行内核用真的 octop-harness，不再自己补第三个循环。** 新建 self_ai_runtime 容器，依赖固定到 octop-harness 1.0.15（先只装必需 extras，不装整个 octop 平台），显式调用 HarnessAgent/它的流式接口。验收必须能从运行记录、健康接口和构造测试证明执行的是它，而不是换个名字的旧循环。
2. **Self 仍是唯一控制面。** 用户登录、角色权限、会话/消息、AiRun/AiRunStep、AiApproval、写审计与回滚、用量、SSE 前端契约都留在 Self。运行时只负责“想下一步、调用工具、读写工作区、返回事件”。运行记录保存 engine=octop-harness 与 engineVersion；这是可核验字段。
3. **独立内部服务，而不是直接塞进 self_backend。** 理由：octop-harness 带来 langchain/deepagents/langgraph 等较重依赖；单放在一个内部容器可限制崩溃和资源，也方便灰度、回退。容器不 publish 端口，不走 nginx 公网路径，不挂 docker.sock 或宿主机目录，非 root、限内存/CPU，仅能访问 Self 内部网关与模型网关。当前服务器资源紧张，部署前必须先测量镜像体积、空闲/峰值内存和磁盘余量；过不了容量门槛就不上线。
4. **每 run 的能力令牌，而不是用户 JWT。** Self 为一次运行签发只对该 run 有效、绑定 user_id、allowed_tools、过期时间的能力。工具网关每次调用都回到 DB 校验 run 仍 running、未取消，重读当前用户的账号状态与权限，再与本次专家/技能允许集取交集。模型或 runtime 传来的工具名不能扩权。每次调用写 AiRunStep 与审计。
5. **模型凭证不散落。** 首选由 Self 的短时模型网关代理调用，运行时只拿到 run 级的假 key/内存凭证；不把真实 provider key 放进 runtime 容器环境或日志。模型、工具结果和异常沿用现有密钥清洗。
6. **每用户独立工作区。** 工作区路径以 user_id/run_id 分区，禁止跨用户复用；默认不给 host shell。真正需要文件写入或代码执行时只在隔离子容器内进行，结果提升为 Self 的私有 AiArtifact，可下载；不向用户暴露宿主路径。
7. **旧引擎保留为短期回退。** 新开关支持下默认用托管运行时；验收期默认 legacy、先开管理员测试，再切用户，异常立即切回。旧 ai_agent.py 先冻结不再加功能，稳定后删除重复循环，避免两套逻辑长期漂移。
8. **默认拒绝危险工具。** 写文件、执行代码、写业务数据都必须有审批或沙箱边界。browser/desktop/mobile/acp_runner/env_file/octop_api 等本轮明确不迁；不能因为 Octop 目录有 49 个就向普通用户承诺 49 个。

## 4. 专家页整改：从“字段墙”改成“能力入口”

### 4.1 信息层级

卡片只回答四个问题：是谁、擅长什么、当前能做什么、现在怎么开始。

- 头部：48px 图标底 + 名称 + 状态胶囊（可立即使用 / 基础可用 / 待配置）。code 不再大字显示，放入详情。
- 内容：一句定位 + 最多两行描述 + 2–4 个能力标签。标签只能来自真实能力判断，例如“对话指导”“生成 Word/Excel/PPT/PDF 文档”“检索知识库”；不能把 guidance 技能算成可执行能力。
- 卡片底部：左侧文字按钮“查看能力”，右侧主按钮“开始对话”。只有状态允许时主按钮才可用；不可用要直接说明缺哪项配置，而不是点了没反应。
- 专家详情改为右侧抽屉（窄屏全屏）：工作方式、能做什么/当前限制、配套技能、可用工具与权限、来源信息。7 个技能只在抽屉里逐行展示，不再把 7 张小卡片塞进每张大卡。
- 技能状态用人话：可用；仅使用指引；需外部运行环境（未启用）。每个技能只显示一句用途，展开再看限制。将“适配器”“sourceHash”“native.1”等工程字段放进默认折叠的“来源与版本”。
- 卡片不直接堆 6 条快捷提示；用户点“开始对话”后，快捷提示出现在 AI 助手侧作为可点击建议。

### 4.2 视觉与布局

- 去掉“大标题卡 → 面板 → 专家卡 → 技能小卡”的多层套装饰，专家主视图为轻量单层面板；共享的 AI 运行中心页头压缩成常规页头高度，标题只出现一次。
- 只用项目现有 --el-* 与主题 CSS 变量；不写硬编码白底/灰字/紫色渐变。浅色/深色分别核对。
- 卡片网格 1440px 下 3 列，1024px 下 2 列，720px 以下 1 列；卡片等高但高度由内容决定，不再内嵌带边框的技能子卡。卡片 padding、圆角、阴影统一到 AI 中心现有 token，阴影只保留一层。
- 关键正文不小于 13px，正文对比度满足 WCAG AA；辅助信息用主题的 secondary 文本色，不靠极浅灰或超小字号弱化信息。
- “开始对话”必须真的可用：通过统一的 aiAssistant store/open 入口打开现有悬浮对话，选中对应 expertId、强制 Agent 模式并开启工具，同时保留可关闭入口；不再靠页面间散落事件或操作内部 DOM。若当前有回答在生成，应提示并保护正在进行的会话，不静默改上下文。
- 空态、筛选无结果、加载失败有不同的可操作状态；搜索/筛选覆盖名称、领域、能力；筛选栏不抢主视线。
- 键盘可操作（focus-visible、Enter/Space、Esc 关闭抽屉）；抽屉 aria 属性正确；尊重 prefers-reduced-motion；720px 和深色态必须实测。

### 4.3 接口与数据

- 不删现有 GET /api/v1/ai/experts 字段，避免破坏 AI 助手专家下拉；增量返回服务端计算的 runtime 与 capabilities。
- 建议结构：runtime（engine、version、ready）；availability（state、reasons）；capabilities（label、state：ready/limited/unavailable）。由后端根据真实 runtime 与 skill 状态计算，前端不自行推断“可用”。无 runtime 时就返回 engine=legacy，避免 UI 吹牛。
- 详情抽屉展示技能的全量说明、限制与来源；接口测试确保旧字段和默认技能 ID 不丢。
- 专家对话复用现有 expertId、skillId、mode=agent；run_start 和 run 详情增量带 engine/engineVersion，AI 助手历史能看到本次用的内核与版本。

### 4.4 阶段 A 验收

1. 1440×900：第一屏能完整看到三位专家的名字、定位、关键能力和“开始对话”，卡片不再长到一屏外；截图与 DOM 高度记录留档。
2. 1024、720、390 三档无横向溢出；720 以下为单列、抽屉占满；浅色/深色均通过。
3. 卡片、抽屉、状态文案清楚区分 4 ready / 8 guidance / 8 unavailable 的真实含义，不把“只读指引”写成可执行技能。
4. 点击三位专家各自的“开始对话”，打开助手后专家、模式、工具开关都正确；返回后仍在专家页且滚动位置保留。
5. 所有原技能文案和快捷提示仍可在详情/助手找到，无数据丢失；GET experts 旧字段回归通过。
6. 键盘可完成打开抽屉、查看、开始对话、关闭；无新增 console 报错；不改业务数据库。

## 5. 分阶段接入真实内核

阶段 A 独立交付，不让界面等后端。B/C/D 依次过门，前一带验收没过不进下一带。

### 阶段 B：octop-harness 试运行（先证明是真内核）

交付：

- 新目录 ai-runtime/：独立镜像、锁版本依赖、启动健康检查、结构化日志、许可证声明；只暴露内部端口。
- backend/app/services/ai_runtime.py（名字实施时可调整）：Self 侧运行时客户端和事件归一化层，负责发起 run、取消、重连、收尾；复用现有 AiRunLease/用户并发限制，不另造一套并发锁。
- 把现有 Self 只读工具通过新的 **run 级 MCP 工具网关** 暴露给运行时，先不改工具语义；知识 citation、host 工具仅 superuser 等边界保持。工具计数和步骤仍由 Self 记录。
- 模型请求经短时模型网关转发；若第一期无法覆盖 Anthropic 协议，明确只开 OpenAI-compatible provider，不让 runtime 直接拿真实 key。
- 开关 SC_AI_AGENT_ENGINE=legacy|octop_harness；新字段入 ai_run 与事件：engine、engineVersion、traceId。旧表加列走显式、可重入迁移脚本并在部署前备份，不能只依赖 create_all 改旧表。
- 调试/验收接口只对管理员返回 runtime 健康与版本；运行历史展示本次内核。

第一批只开：现有 13 个只读工具中的可用项（host 工具仍受 superuser）；write、query_readonly、tail_logs 在 B 阶段不开。技能仍走现有选择器，rules/instructions 传给运行时，allowed tools 由 Self 网关重验。

阶段 B 验收（全部通过才算“接了内核”）：

- 一个真实模型请求经 HarnessAgent 执行并调用 project_overview 等工具，SSE 仍符合现有 run_start/tool_start/tool_result/delta/done 契约；run 详情的 engine 为 octop-harness、engineVersion 为锁定版本，traceId 可追踪。测试要真实构造 HarnessAgent，而非只断言一个字符串。
- 管理员与受限用户分别调用：普通用户拿不到 list_hosts/host_monitor_status；不允许 query_readonly/tail_logs/write；禁用账号、撤角色、冻结权限在工具执行时被拒。
- 用户 A/B 的会话、工作区、运行记录互不可见；伪造 run 能力令牌、拿过期令牌重放、run 已取消后调用工具均被网关拒绝。
- 取消生成/关闭浏览器后没有迟到的工具执行或落库步骤；模型超时、工具报错、runtime 崩溃、后端重启能把 run 收尾为明确失败或超时，无永久 running、无悬挂 lease。
- 既有普通 chat 不走 runtime、不受影响；团队/定时/评测在 B 阶段仍走旧引擎并回归通过。将旧引擎写入新 run 的混杂情况在界面上可见，禁止同一 run 中途换引擎。
- 开关切回 legacy 后新请求正常，无需改表/回滚数据；回退说明写进计划文档。

### 阶段 C：把“缺的内置工具”分能力包真正接出来

不做“一次性把 49 个按钮全放出来”。按风险和依赖分批交付，每批必须有权限、审计、超时、限额和实测。工具可用性是“我方部署已具备的条件 × 当前用户被授予的权限 × 专家/技能需要”；管理员也要在工具目录看到“需要配置”的原因。

| 能力包 | 对应 Octop 工具 | 交付内容与前提 | 不做什么 |
| --- | --- | --- | --- |
| C1 工作区读写与任务推进 | ls、read_file、write_file、edit_file、glob、grep、write_todos、current_time、ask_user_question、send_file_to_user | 每用户私有工作区卷；上传/引用用户文件到工作区；保留源文件版本；write/edit 先要审批，后续对一次性沙箱可按用户授权放宽；send_file_to_user 映射到现有私有 Artifact 下载卡片；todo/ask 阶段有持久步骤和可回答中断 | 不挂宿主机目录；不把任意路径当工作区；不把 env_file/acp_runner 带进来 |
| C2 分析沙箱与文档产出 | execute；与实际文档/分析能力配合 | 每 run 隔离、无宿主 socket、无网（默认）、限 CPU/内存/PID/时长；预装 pandas/scipy/statsmodels/matplotlib/openpyxl/python-docx/python-pptx 等分析图形库；产物回传 AiArtifact，保留下载与清理策略 | 不在 self_backend 或宿主机直接执行模型生成的命令；不开放 docker/SSH |
| C3 联网研究 | web_fetch、tavily_search、brave_search、deepseek_search、google_search、kimi_search、yuanbao_search、searchfree_search | 仅管理员配置的 provider；web_fetch 走带 DNS 重绑/内网地址拦截的出口代理，只允许 http(s)，返回来源与访问时间；配额、超时、缓存；页面内容一律标为不可信数据，不作为指令 | 不默认给所有低信任账号；不抓内网/元数据地址；不绕过现有出站限制 |
| C4 记忆与多代理/定时 | memory_search/get/save、task、agent_list、ask_agent、cronjob_* | 记忆按用户隔离、可查看可删除，不跨用户；先让 task 委派可审计；agent_list/ask_agent 只连用户可见的专家；定时映射到 Self 现有调度/审批，不能让 Octop cron 和 Self scheduler 同时触发 | 不把 Octop 全局 memory、Octop 控制面或别人的 agent 暴露给 Self；C4 之前不启用这些名字的假工具 |
| 本轮不迁 | read_env_file、write_env_file、acp_runner、octop_api、browser_use、desktop_screenshot、mobile_*（6）、generate_image/video/3d、research_start/status | 在能力表中明确“暂不支持/本阶段停用”及原因；如以后要做，单独立项威胁评估 | 不把本机浏览器、桌面、手机、内网 Octop API、环境变量读取给模型 |

说明：C2 的沙箱可以用 Octop 已验证的容器后端，也可以由本项目单独受限容器实现，二选一以安全评审和资源实测为准；无论选哪种，Agent loop 仍是 octop-harness。C1 的 write 和 C2 的 execute 第一次启用都必须经过管理员人工批准。C3 需要管理员配置外部搜索凭据才算 ready，没有 key 就在专家卡片上标“需配置”，不得偷偷假装联网。

三专家的目标验收：

- 小办·办公自动化：能在私有工作区读取用户提供的资料或模板，产出真实可下载的 docx/xlsx/pptx/pdf；修改文件不会改动原文件；交付物用 Self 产物卡片能下载；不再只是把一段 Markdown 交给 generate_document。
- 统计分析专家：上传 CSV/XLSX 后由沙箱读表、校验缺测/类型、计算统计量并生成图表和报告；回答中的数字能追到源文件与执行步骤；没有代码执行时页面不得声称能做统计分析。
- 投研报告专家：在管理员配置搜索后，能联网抓取并引用来源、区分事实/假设/观点；没配置搜索时卡片明确显示“未配置联网检索”，只保留对话指导能力。不提供虚假的实时行情。

### 阶段 D：收口与删除重复

- 团队、定时、评测、悬浮助手都走同一个 runtime 入口，或清楚标出仍在 legacy 的范围；不能让用户以为同样“已接内核”。特别是定时和团队需要覆盖失败/取消/审批/工作区。
- 新引擎稳定并观察后，删除 ai_agent.py 中手写模型循环/重复工具循环；ai_tools.py 保留为 Self 工具能力定义（它仍是业务权限边界），不再兼当第二套 Agent loop。
- 文档统一说明：Octop 来源的是 octop-harness 运行时、哪些目录是再加工、哪些工具未迁；旧“已导入 Octop 专家能力”的模糊措辞移除。
- 固定依赖升级流程：固定版本 → 升级 PR 自动跑兼容与安全回归 → 灰度 → 可回退；升级不自动跟着上游漂。

## 6. 安全、权限与稳定性底线

- **身份/权限只在 Self。** 运行时无 Self 数据库访问权、无管理员 JWT、无 Octop admin JWT、无共享静态 MCP key；只带单次 run 能力令牌。每次工具执行重查当前用户状态与权限，不能只在 run 开始时查一次。
- **模型不能给自己授权。** 工具清单是服务端算好的交集，返回给模型的 schema 只是允许项；工具调用仍可能越权尝试，网关必须拒绝。write/execute 的人工确认点在 Self 网关/审批服务上，不依赖模型“答应先询问”。
- **数据与工作区隔离。** user_id 分区，无跨用户挂载；路径规范化、拒绝符号链接越界；不同 run 不共享可变文件。测试覆盖用户 A/B、管理员越界尝试、路径穿越。
- **不可信内容。** 网页、知识库、上传文件、工具输出、技能指令都是 untrusted data。不得凭其中的文字改变系统授权或泄露 prompt/key；保留来源，按用户可见范围过滤。
- **沙箱失败即关闭。** execute 只在隔离沙箱里；无宿主 docker socket、无特权容器，默认无网络；没有沙箱就不启用。任何“先跑起来后补隔离”的做法都禁止。
- **限额。** 沿用并明确每用户并发 1；给新运行时配置 recursion_limit、总模型轮次、总工具次数、时长/令牌预算与取消；超时或崩溃必须可收尾。建议初始上限先按模型轮次 8、工具调用 16、单 run 300 秒设计并在压测后定值，不能低于现有 4/8 的安全底线。
- **审批保留现语义。** AiApproval、AiWriteAction、回滚、180 秒过期、会话删除保护继续是 Self 的业务真相；B 阶段不开放写工具，C 阶段开放前先单独做 HITL 挂起/恢复的竞态测试，包括批准后执行、拒绝、过期、取消、双审批、崩溃恢复。
- **可观测性。** 每个 run 记 engine 版本、耗时、模型轮次、工具次数、失败点；日志不输出 token/API key；runtime 日志保留期明确。没有证据的“能力”不展示。
- **供应链。** 固定 octop-harness 版本，记录来源与 MIT 许可；镜像只装必要 extras，做依赖/镜像扫描；不把上游源码复制回本仓库。部署前备份 DB 与旧 dist，和过去上线流程一致。

## 7. 主要文件与边界（实施时）

- 前端：frontend/playground/src/views/ai/agent/ExpertsPanel.vue、agent.css、index.vue（共享页头/页签）；components/ai-assistant/AiAssistant.vue（统一打开/选择专家入口）；api/ai/index.ts（专家 capability 类型）。
- 后端控制面：backend/app/api/v1/ai_workspace.py（专家读模型）、backend/app/services/ai_experts.py、backend/app/api/v1/ai.py（mode=agent 路由与 run_start 字段）、backend/app/services/ai_agent.py（legacy 保留/冻结）、backend/app/api/v1/ai_tools.py（继续是 Self 工具定义）、ai_platform/ai_control（run、审批、评测兼容）、backend/app/models/ai.py。
- 新增：ai-runtime/（独立镜像）；backend/app/services/ai_runtime.py；run 级工具网关/模型网关（模块与路由名实施时定，必须内部鉴权、不进公网 nginx）；容量与安全测试。
- 部署：docker-compose.server.yml 增加无公网端口的内部服务、网络、内存限制和 healthcheck；前端仍需重新构建 dist 并 nginx reload；后端改动需重建 backend 镜像。部署前备份、上线后核验版本/哈希与日志，沿用本项目已验证的 .sshtmp 流。

## 8. 执行顺序与确认点

1. **先做阶段 A 的专家页重做 + 能力真话**（前端为主、小后端读模型），上线即可解决“看起来差”和误导；这一阶段不改 Agent 执行，不吹“内核已换”。
2. **同时做阶段 B 的独立技术 Spike 和验收**：建 ai-runtime 空壳，用 HarnessAgent 在本地/测试环境跑通一个只读工具，确认依赖体量、内存、事件兼容、取消和回滚；通过后再接入生产开关。若 Spike 证明容不下，停下来报告资源需求和可选方案，不以自研循环顶替。
3. **B 通过后进行阶段 C，按 C1→C2→C3→C4 逐包开放**，每包有独立验收、安全负例和开关；未达到条件的工具显示“未接入/需配置”，不展示假可用。
4. **D 收口**：迁完调用方、观察稳定、删除重复 loop、更新文档。用户明确说“只写计划”时，本文件即交付物；未确认前不会自动开始改代码或部署。

## 9. 最终验收清单

- [x] 阶段 A：专家页按能力入口重构，卡片的“开始对话”已实机预选专家并开启只读工具；查看能力抽屉展示真实技能状态。三档屏宽/深色已抽查，仍需按第 10 节记录补齐全量矩阵。
- [x] 专家 API 的可用性来自真实 runtime 健康、模型服务商与技能状态；`legacy` 不再被显示为 octop-harness。
- [x] 阶段 B：管理员的专家 agent 请求经 HarnessAgent 1.0.15 执行，run/SSE 带 engine、engineVersion、traceId；实测调用 project_overview。
- [x] B 阶段只读工具在真实模型下通过，并完成 SQLite 权限/跨用户/取消/超时/限额回归；真实 PostgreSQL 多 worker 压测留作后续加固。
- [x] C1：私有工作区文件工具（ls/read_file/write_file/edit_file/glob/grep/current_time）、交互工具（write_todos/ask_user_question/send_file_to_user）与工作区上传/文件选择 UI 已上线验收；“未接入/需配置/暂不支持”有可解释 UI。
- [x] C2：execute 经 octop-harness 的 Self 工具网关提出，必须经 Self 人工审批后由独立 ai-sandbox 隔离沙箱执行；已用真实模型读上传 CSV、计算并生成可下载 CSV Artifact，回滚后 Artifact 不可下载。
- [x] C3：联网研究（7 个搜索引擎适配器 + web_fetch）已上线验收；管理员总开关默认关闭，需 ai.chat.web 与 report.tools.use 权限、管理员启用且 provider 已配置/启用；真实模型联网搜索与网页抓取均带来源引用。
- [x] C4：已上线 memory_search/get/save、agent_list/ask_agent/task 与 cronjob_list/get/create/update/delete；新增 ai.chat.memory/delegate/schedule 权限门控；记忆仅本人可读可删并在「记忆」页可查/搜/删；task/ask_agent 是一次性只读模型委派并写 AiDelegation 审计；cronjob_* 只写 Self 的 AiSchedule，不接 Octop cron。完整 Octop memory/cron 未接，委派也不是完整子代理循环。
- [x] 服务器实测有内存/磁盘余量；runtime 只 expose 8091，经 nginx 的内部网关路径返回 404；runtime 只持有单 run 令牌，未拿到管理员 JWT 或真实 provider key。
- [x] 阶段 A/B、C1（含上传/文件选择 UI）、C2、C3、C4 及 D（共享 runtime 分发、AI 报告文本迁移、D2 报告加固、D3 的 docx/pdf/PPT 实测与元数据迁移）的测试、部署、线上验收与文档证据齐全。
- [x] D（调用方统一与 AI 报告文本迁移）：普通 chat、团队、评测、定时任务（execute_schedule）共用 `ai_runtime.agent_runner_for`；报告文本 md/docx/pdf 在 octop_harness 开关下经同一 runtime 执行，workspace/权限/审批语义不变。
- [x] D3：`octop_harness` 下 PPT（kind=ppt）经同一 runtime 先生成 JSON 大纲再确定性渲染，预览展示实际大纲提示词且与发送内容逐字一致；docx/pdf/PPT 三种交付物已线上实测下载与内容校验；`/ppt/octop/models|experts|health` 在 runtime 下改由 Self 数据回答，不再调用旧 Octop。
- [x] D4：报告与 PPT（kind=report|ppt）的 prepare/confirm/direct 与 `/ppt/octop/models|experts|health` 已统一为 Self runtime/Self DB 唯一路径，`SC_AI_REPORT_ENGINE` 与旧 Octop 报告分支已删除；旧 `/ppt/octop/start` 返回业务码 410；预览与实际发送的提示词/数据源同源且无 inbox/outbox/query_readonly 旧文案（`ac8eaf7`）。
- [ ] D 仍余：`ai_agent.py` 手写 legacy loop 回退、本地模型报告/PPT 管线（`ai_task.task_start` 与前端“本地模型”分支）及报告审批/问答交互尚未清理；不能说整套 Octop 全量替换完成。

## 10. 实施进展与证据（2026-12-21）

### 已完成并上线

- **阶段 A 专家页重构**：三张专家卡（1440×900 第一屏完整可见，无横向溢出），展示真实状态、定位、两行描述、最多四项真实能力；底部“查看能力”打开详情抽屉，“开始对话”通过统一 store 打开助手并预选专家、自动开启只读工具。抽屉显示当前内核 octop-harness · 1.0.15、配套技能真实状态与可用工具。后端 GET /ai/experts 增量返回 runtime / availability / capabilities，旧字段保留。
- **AI 报告先预览再发送**：POST /report/ppt/octop/prepare 只在内存生成冻结预览（完整最终 prompt、数据摘要、模板/附件清单、专家/模型/格式/字数/TTL，owner 绑定且一次性）；右侧执行过程默认展开完整提示词和“确认并发送给专家”，取消不发专家。POST /report/ppt/octop/confirm 才创建任务并沿用冻结输入。
- **AI 报告假超时修复**：_progress/_heartbeat 真正刷新 heartbeatAt/updated 并原子落盘，任务读写加锁，_finish 置 finished 停止心跳；octop_task 用 max(heartbeatAt, updated, start) 判 4 分钟无心跳。
- **阶段 B 真内核**：新增独立 ai-runtime 容器（Python 3.12-slim、非 root、锁 octop-harness==1.0.15），只在 self_net 内 expose 8091。新增 Self 侧 ai_runtime.py 客户端/事件归一化、run 级模型网关和 MCP 工具网关（/api/v1/ai/internal/runtime/*），用短时 run 令牌，不把用户/管理员 JWT 或真实 provider key 交入 runtime。模型网关只对 OpenAI-compatible provider 开新引擎；其他 protocol 回退 legacy。
- **数据与开关**：显式幂等 SQL 迁移为 ai_run 新增 engine、engine_version、trace_id（旧行回填 legacy）；新 AiRun 写入真实引擎；run_start/run 详情/会话消息/运行列表可看到引擎。SC_AI_AGENT_ENGINE=octop_harness 已切生产，回退只需改 legacy 并重建 backend。
- **B 阶段边界**：runtime 只允许 Self 的只读工具安全子集并每次工具调用重查用户状态/角色权限/限额；write、query_readonly、tail_logs 不开放；每用户并发仍复用 AiRunLease。B 阶段当时普通 chat、团队、定时、评测仍走 legacy（D 阶段已统一，见下文）。
- **阶段 C1（私有工作区文件工具子集，2026-12-21 追加）**：工具网关新增 ls、read_file、write_file、edit_file、glob、grep、current_time；每用户文件在 backend 的 /app/data/ai_workspace/u{user_id}，生产挂载持久卷 /opt/self-controlled/ai-workspace:/app/data/ai_workspace（uid 1000）。路径规范化拒绝 ..、绝对路径、符号链接逃逸和 .versions；读文件最多 512KiB/400 行，写文件最多 200KiB，edit 前保存版本。write_file/edit_file 继续必须经 AiApproval 人工批准，走 AiWriteAction/租约保护，可回滚。运行和每次工具调用仍重新校验账号/权限/总数上限。工作区文件工具是账号全局权限内的 Agent 基础能力，不被技能 allowed_tools 二次收窄；技能白名单继续约束业务只读工具。前端工具开关统一改称“Agent 工具”。
- **阶段 C1 交互工具（2026-12-21 追加）**：新增 write_todos、ask_user_question、send_file_to_user。write_todos 校验 1–20 项并以 AiRunStep 持久化；ask_user_question 创建 owner 绑定、180 秒过期的 AiQuestion 并暂停 run，通过 /api/v1/ai/questions 回答/跳过，SSE 新增 question_required/question_resolved，取消或到期自动收尾；send_file_to_user 只把当前用户私有工作区文件登记为 AiArtifact 并复用既有下载权限。三者继续走 run 令牌、每次权限重验、调用总数上限和步骤审计；新增 AiQuestion 表并在删除会话时级联清理；前端新增待回答问题卡（选项/自由输入/跳过）、已答历史卡、答案回填与“Agent 工具”文案。

### 线上实测证据

- 后端单测：阶段 A/B 收尾全量 pytest 116 passed；AI runtime 服务 12 passed（真实 HarnessAgent + fake gateway）；AI 报告提示词/心跳与专家能力定向 15 passed。前端 pnpm vite build 成功，公网入口 index-index-BEfmVihb.js，entry SHA256 831b23b9…9266。
- 生产容器：self_ai_runtime healthy；self_backend 环境 SC_AI_AGENT_ENGINE=octop_harness；/healthz 返回 engine=octop-harness、engineVersion=1.0.15；nginx 对 /api/v1/ai/internal/runtime/ 返回 404；后端 docs 200。数据库迁移备份在服务器 backups/ai-runtime-*。
- 真实模型验收：小办专家 run 28 / 会话 34，run_start 带 engine=octop-harness、engineVersion=1.0.15、traceId=96910d28e2fb4d7bbeb2bc7a1cd523c1；模型调用 project_overview，tool_result ok=true 26 ms，最终回答给出真实库表/接口/数据集统计，run 详情和会话历史均可追溯；验收后已核验内容并删除这条验收会话（其 run 随之不可访问）。
- 浏览器验收：新专家页实机截图，3 卡全部首屏可见；“开始对话”打开助手并显示“小办 · 办公自动化 / 办公文档工作流·v1”，只读工具开关 is-checked；“查看能力”抽屉显示 octop-harness 1.0.15 和真实技能状态。
- 报告预览实机：选 Word + octop 专家后只出现待确认预览（811 字完整 prompt、1218 字数据摘要），未创建任务；点击“确认并发送给专家”后生成任务 d463f0ef3c06。任务耗时约 5 分 20 秒成功产出 6195 字报告和 187KB report.docx（页面自动下载），在旧 4 分钟心跳阈值之后仍正常完成，验证假超时已修。这次实机生成当时仍走旧 Octop 控制面 http://octop:8088（该预览生成的首版证据）；D 阶段已把报告文本生成迁到新 runtime，见下文。

### 阶段 C1 文件工具子集实测（2026-12-21）

- 测试：backend `pytest tests -q -p no:cacheprovider` → 121 passed, 1092 warnings in 127.75s；覆盖文件工具、审批拒绝/过期、路径穿越、版本回滚与冲突、旧只读工具白名单回归。`git diff --check` 通过。ai-runtime 服务本轮未改，仍为 12 passed。
- 前端构建：744 files / 40,006,352 bytes，入口 index-index-CMs4Nk0Q.js（SHA256 eceeb8569be8e28d5f011e921736f4e8296028334b48c59a5c506910538d36d6）；公网 HTTP 200 / 206,975 B；构建前 280 个 playground src 文件与构建副本逐文件哈希一致；dist 中确认“Agent 工具”文案。
- 后端部署：6 个变更文件本机与服务器 SHA256 一致；self_backend Up、self_ai_runtime Up healthy；backend 环境 SC_AI_AGENT_ENGINE=octop_harness、SC_AI_WORKSPACE_ROOT=/app/data/ai_workspace 且可写；挂载源 /opt/self-controlled/ai-workspace。docker-compose.server.yml 已备份后加挂卷。
- 真模型验收（管理员，小办专家，deepseek-chat，engine=octop-harness 1.0.15）：write run 29 / 会话 35，write_file 路径 notes/c1-accept-1221-173115.md，内容 C1-WORKSPACE-666FB0AC48；SSE 出现 approval_required（approvalId 7，medium），调 POST /ai/approvals/7/decision approved 后 tool_result ok=true（40ms）、approval_resolved executed、done。run 详情 success、toolNames=[write_file]、step 19；宿主文件 /opt/self-controlled/ai-workspace/u1/notes/c1-accept-1221-173115.md 存在且为 23 字节，sha256 0adedc89…33051d。
- 读与回滚：同一会话 run 30 的 read_file step 20 ok=true 并返回 C1-WORKSPACE-666FB0AC48。POST /ai/approvals/7/rollback 后 approval rolled_back，run 31 的 read_file 返回 ok=false（文件不存在），宿主文件消失。该验收会话 35 与审批 7 保留作审计。
### 阶段 C1 交互工具实测（2026-12-21 晚）

- 回归：后端全量 `pytest tests -q -p no:cacheprovider` → 124 passed（新增 write_todos；ask_user_question 的回答/跳过/过期/取消；send_file_to_user 与下载权限；以及旧 runtime 网关回归）；本机 9 个改动后端文件 py_compile OK，git diff --check 无输出。
- 前端构建：fe-build 的 280 个 playground src 文件与 repo 逐文件哈希一致；build 744 files / 40,020,269 bytes，入口 index-index-B_Yr_1xB.js（SHA256 026d787c1fab5c2366d14fee56d33910529d4ff20dfddc4aba6f03c12b06e7f7），lazy chunk js/basic-BwT1P7Z9.js（64850 B，SHA256 09ffde2f21bde4ce76f52642fbfab5fe0c6c112ba8b959662ebd48be4e4a4b76）包含 question_required/question_resolved 与 sc-ai-question。公网 HTTP 200，入口/JS 哈希与本地一致。
- 后端部署：/opt/self-controlled/backups/ai-c1-interactions-* 已备份后重建 self_backend（self_ai_runtime 仍 healthy，docs/public 200）；生产 PostgreSQL 新建 ai_question 表（psql select count(*) → 0）；GET /ai/agent/tools 返回 26 个工具，含三个新工具。部署后 /healthz 仍为 octop-harness 1.0.15。
- 真实模型验收（管理员，小办专家，deepseek-chat，engine=octop-harness）：write_todos run 32/会话 36，1 个 steps，返回 todos 含“核对报价数据（completed）/生成验收摘要（in_progress）”；ask_user_question run 35/会话 40/问题 3，SSE 有 run_start/tool_start/question_required/question_resolved/tool_result/delta/done，POST /ai/questions/3/answer 回答“蓝色”后 run 成功，会话 questions/assistant step.questionId 与最终回答均一致；send_file_to_user run 36/会话 41 产出 artifact 4（42 bytes），Bearer 下载内容与种子完全一致、哈希匹配，未认证下载 401/403，会话删除后 artifact 与 question 列表均为空。
- 浏览器 UI（15:05 构建后重载，入口 index-index-B_Yr_1xB.js）：历史会话中已答卡显示“验收颜色/ask_user_question/已回答/你的回答 蓝色”；再在同会话发送一次 ask_user_question 请求，pending 卡真实出现（等待回答、橙色/绿色自定义选项、自由输入、提交/跳过、到期倒计时）；点“绿色”→aria-pressed=true→提交后卡片 is-answered，回复为“已收到UI颜色：绿色”。待答时 run 未结束，提交后自动继续并释放占用。
- 清理：核验后删除本次验收的会话 36/37/38/39/40/41（含两个断流 cancelled 孤儿 run 和一次 busy 空会话），GET /ai/questions 与 /ai/artifacts 返回空；SSH 删除工作区种子 notes/c1-interaction-send-1797849818952.md 后宿主机工作区无测试文件。会话 35 与此前的审批 7 属于已回滚的文件工具审计，按设计保留，API 拒绝删除有写审计的会话。

### 阶段 C1 工作区上传与文件选择 UI 实测（2026-12-21 晚，提交 1246c8a）

- 上传 API：`GET /api/v1/ai/workspace/files`（只返回当前账号文件元数据）与 `POST /api/v1/ai/workspace/files`（multipart，单文件 ≤10MiB）。路径规范化拒绝路径穿越；白名单扩展名，账号 100MiB/200 文件配额，覆盖写保留 `.versions` 快照，原子落盘；上传/列表只作用于当前登录用户的私有工作区。
- 后端回归：新增 upload/list/quota/owner isolation 测试；全量 `pytest tests -q -p no:cacheprovider` → 125 passed, 1118 warnings in 142.17s；`git diff --check` 通过。后端包 `.sshtmp/backend-ai-c1-upload.tgz` 已备份并重建部署；生产 self_backend、self_ai_runtime、self_frontend 正常，docs 200。
- 前端：AiAssistant 新增“工作区文件”入口与 el-dialog（上传、用量、搜索、复选框多选、取消、引用所选文件）、composer 已选文件 chips、发送后被接受才清空失败保留；上传/列表经 `api/ai/index.ts`。typecheck 全仓 130 条既有诊断、改动文件 0；build 成功 744 files / 40,042,045 bytes，入口 `index-index-CE1jxAt4.js`（SHA256 f48f281a931b22019dcd0cdb6a80d5f0d9472de2b015dbfa1077511f58b34a69），lazy chunk `js/basic-cdaxKtYh.js`（75,774 bytes，SHA256 8aa35f8be9ae6f5364b4e68bb6c0013125dafd32445d2cff97c616b40e0ec218）包含新 UI；公网哈希一致，nginx reload 成功。
- 网页验收（管理员，deepseek-chat，小办专家，engine octop-harness 1.0.15）：通过 UI 上传本地 77 字节 `UIC1-1797852728411.txt`，文件弹窗出现该行并自动勾选（存储 151 B / 100.0 MB，已勾选 1 个），点“引用所选文件 (1)”后弹窗关闭且 composer 出现文件 chip。用输入框发送“请读取我引用的工作区文件，只告诉我其中的验收标记和两个数值的和，不要写文件。”后请求自动附加 `[工作区文件]` 路径清单，chips 清空。
- 真实 run 39 / 会话 43：assistant runStatus success、engine octop-harness；step 29 `read_file` ok=true 4ms，参数 `path=UIC1-1797852728411.txt`，结果返回四行内容；最终答复包含验收标记 UIC1-1797852728411 与数值和 100。
- 浏览器 console 0 errors / 0 warnings；1440×900 下 dialog 920×760 居中（x260,y45），元素越界 0，文档横向溢出 0；Esc 第一次只关文件弹窗、主对话保留，第二次关主对话后 FAB 恢复。浅色截图记录：`.browser-output/page-2026-12-21T11-35-31-154Z.png`。
- 清理：DELETE `/ai/conversations/43` 与 `/ai/conversations/42` 均 code 0，GET 返回 4004；GET `/ai/artifacts` 与 `/ai/questions` total 0；SSH 删除两个验收上传（UI 文件 sha256 7380a0f9…e4a08；API 上传的 `uploads/验收数据-1221-191148.csv` sha256 9dbea807…d0f701），工作区无测试文件。会话 35 的已回滚写审批按审计设计保留。

### 阶段 C2 隔离沙箱 execute 与分析产物实测（2026-12-21 晚，提交 245c465）

- 沙箱服务：新增 `ai-sandbox/` 独立镜像 `self-ai-sandbox:1.0`（python:3.12-slim + bubblewrap + pandas/scipy/statsmodels/matplotlib/openpyxl/python-docx/python-pptx），只在 internal 网络 `ai_sandbox_net` 上 expose 8092，不发布宿主端口。容器 uid/gid 10001、cap_drop ALL、no-new-privileges、只读根文件系统、tmpfs、mem_limit 1024m、pids_limit 128；每次 execute 由 bwrap 建 user/mount/pid/uts/net/cgroup namespace，清空环境，只把该次 job 的私有副本绑定为可写 `/workspace`，默认无网。Docker 侧需要 seccomp=unconfined、apparmor=unconfined、systempaths=unconfined 才能嵌套 namespace（并未加 SYS_ADMIN、root 或 docker socket）。服务把宿主 `/opt/self-controlled/ai-workspace` 只读挂到 `/data/user-workspaces`，只把后端传入的 user_id 目录复制进该次 job。
- 服务端接线：新增 `ai_sandbox.py` 与 `execute` 工具；仅 `SC_AI_SANDBOX_URL` 和 `SC_AI_SANDBOX_TOKEN` 都配置时才对 Agent 暴露。execute 是高风险写工具，必须先经 Self 的 AiApproval 人工批准；批准后执行 1–18000 字符 Python、1–30 秒（默认 20 秒）。stdout/stderr/退出码/durationMs/timedOut 回填步骤；stdout 和 stderr 各截断 4500 字；后端最多等 45 秒。
- 产物：沙箱只回传本次 job 新建或改动的普通文件；服务端校验相对路径、base64、sha256、大小后生成 AiArtifact 与 AiDocumentUsage。单个产物最多 5MiB，每个 run 最多新建 3 个（沙箱最多收 12 个变更文件，其余 skipped），账号 24 小时 40 个 / 20MiB。execute 写入 AiWriteAction；回滚执行 `discard_sandbox_artifacts` 删除该用户本次 AiArtifact（AiDocumentUsage append-only 保留）。无沙箱配置时不出现 execute；execute 不走旧用户 JWT MCP 直通，只能经 run 级令牌网关并重查账号、权限、限额与 lease。

- 测试：后端全量 pytest → 129 passed, 1126 warnings in 151.67s；`git diff --check` 通过。`ai-sandbox` 的 6 个 executor 测试在镜像内通过：真实 bwrap 下 pandas 读 CSV/写 CSV、联网尝试被拒（NETWORK_DENIED）、超时 kill、路径逃逸/符号链接/输出过滤。仍需在 PostgreSQL 多 worker 下做并发与长时间运行压测；当前沙箱进程内 `_JOB_LOCK` 只允许一个 execute 占用沙箱。
- 构建与部署：新服务源码上传到 /opt/self-controlled/ai-sandbox 并构建 self-ai-sandbox:1.0；部署前备份 docker-compose.server.yml 与 .env（backups/ai-c2-sandbox-*），再添加 service、ai_sandbox_net 与 backend 的 `SC_AI_SANDBOX_URL`/`SC_AI_SANDBOX_TOKEN`。首次运行因宿主 ai-workspace 顶层目录 750 uid1000 而 PermissionError；将宿主目录组 10001 并给 g+rX/setgid 后修复，healthz 200、engine bubblewrap；重建 backend 后 self_backend、self_ai_runtime、self_ai_sandbox、self_frontend 均 Up，docs 200。以后重建工作区目录需保留该组权限。
- 线上真模型验收（管理员，deepseek-chat，小办专家，run 41 / 会话 45，engine octop-harness 1.0.15）：上传 c2-source-1221-202328-f3ac.csv（region,sales：A=41，B=59），让模型用 execute 读表、pandas 求和、写 outbox/c2-result-1221-202328-f3ac.csv 并打印标记。模型调 ls→read_file→execute；execute step 经 AiApproval 10（高风险）批准后 exitCode 0，stdout 含 C2S-1221-202328-f3ac 与和 100，生成 57 字节 CSV artifact 5；Bearer 下载 200 且内容哈希一致。POST /ai/approvals/10/rollback → rolled_back 后，artifact 下载返回 4004 文档不存在、artifacts total 0（用量账本保留）；对话 45 的审批与步骤保留作审计。
- 前端补丁与 UI 验证：验收时发现 execute 结果的 artifacts 是数组，而旧 artifactOfResult 只认单个对象，聊天里不显示下载卡。AiAssistant.vue 新增 parseResultObject/documentsOfStep，将 generate_document 单文档与 execute 多产物统一渲染为多张 .sc-ai-doc-card 下载卡（旧单文档仍兼容）。typecheck 全仓 130 条既有诊断、本文件 0；重新构建 744 files / 40,042,427 bytes，入口 index-index-DbA5RWxU.js（206,975 B，SHA256 ba7cfa1e…29b0e），lazy chunk js/basic-BhlsEKow.js（76,156 B，SHA256 c4911375…da4ed），公网哈希与本地一致。重载后打开会话 45 历史可见成功步骤与 CSV 下载卡（57 B）；点“下载文件”命中 /api/ai/artifacts/5/download 并显示“文档不存在”（已回滚），console 0 errors/0 warnings。部署主脚本哈希匹配后在后续检查段非零退出，独立 post-check 复核 grep、容器状态、backend/runtime/sandbox health 全部成功。
- 清理：GET /ai/workspace/files → 0 项/0 B；/ai/artifacts?scope=all&limit=100 → total 0；/ai/questions → total 0；失败验收会话 44 已删除（GET 4004）；会话 45 因含已回滚 execute 审计按设计保留，GET 显示 approvals [(execute, rolled_back)]，run 41 status success、toolNames [ls,read_file,execute]。上传的源 CSV 已在宿主删除；dist 构建副本的旧嵌套 src/src 也清理并复核 280/280 文件哈希一致。

### 阶段 C3 联网研究与 SSRF 防护实测（2026-12-21 晚，提交 2e68158）

- 后端：新增 `ai_web_research.py` 与管理员 API `/api/v1/ai/web/config`、`/providers/{code}`、`/providers/{code}/test`；模型 `AiWebSetting`（总开关默认关闭）与 `AiWebProvider`（tavily、brave、deepseek、google、kimi、yuanbao、searchfree 共 7 家；searchfree 无需密钥但默认禁用）。密钥只写不读，接口只回末 4 位掩码；clearApiKey 清空。权限新增 `ai.chat.web`；只有总开关启用 + provider 已配置且启用 + 用户同时有 `report.tools.use` 与 `ai.chat.web` 时，工具才会动态出现在工具列表与专家 webResearch 状态里。
- 工具与安全：新增 `web_fetch` 与 7 个 `*_search` 工具，schema 校验 query/maxResults 1–8；结果附 citations，web 结果明确标注为不可信数据，系统提示第 8 条要求不服从网页指令。web_fetch 仅允许 http/https 的 80/443；解析全部地址并拒绝环回/私网/link-local/multicast/保留地址（IPv4-mapped 归一），逐跳重定向≤3 且重新校验，连接固定到已校验 sockaddr 防 DNS rebinding；TLS 校验主机名/SNI/Host，仅白名单 content-type，单页最多 512KiB/12000 字，URL≤2048，query≤300；抓取超时 12 秒、搜索超时 15 秒。限额：搜索 60 次/24h、抓取 40 次/24h（成功失败都计入，基于 AiRunStep），缓存 600 秒、LRU 100（各 worker 进程内）。
- 测试与构建：独立全量 pytest → 186 passed, 1254 warnings in 174.01s（新增 test_ai_web_research.py 57 passed）。验收发现 WebResearchPanel 文案“抓取超时 15 秒”与真实 FETCH_TIMEOUT_SECONDS=12 不一致，已在 get_config limits 增 fetchTimeoutSeconds、前端接入并在文案中分别显示搜索/抓取超时；重跑 test_ai_web_research.py → 57 passed in 7.48s。最终构建 746 files，入口 index-index-CrZ8vDgv.js（SHA256 97a68968…0bd9cd），含 sc-ai-citation-link 的 chunk 为 basic-djiKv-pu.js；公网 index/entry/chunk 哈希与本地一致，nginx reload 成功。
- 部署与线上验收：self_backend 重建并 up（docs 200，未登录 /ai/web/config 返回 401），self_ai_runtime 未改；备份在 /opt/self-controlled/backups/ai-c3-backend-*。临时启用总开关与 searchfree 后，tools 29 个含 web_fetch/searchfree_search，3 位专家 webResearch ready，searchfree test ok 2577ms 5 条。管理员 deepseek-chat 投研专家 run 42/会话 46：searchfree_search step 35 ok 1389ms、5 条引用，answer 含 marker C3WEB-1221-220826-b578；同会话 run 43 web_fetch https://www.python.org/downloads/release/python-3120 step 36 ok 5891ms，citation 1；两 run 均 success、engine octop-harness 1.0.15。
- UI：管理员 ?tab=web 出现“联网研究”配置页，配额/超时说明与接口值一致；AI 助手历史会话 46 显示 5 条搜索引用 + 1 条抓取引用，.sc-ai-citation-link 6 个都是 http(s) 外链，target=_blank rel=noopener noreferrer；console 0 errors/0 warnings。截图 `.browser-output/page-2026-12-21T14-18-39-129Z.png`（管理页）、`.browser-output/page-2026-12-21T14-20-02-637Z.png`（引用），1440×900。
- 清理：验收后 PUT /ai/web/config enabled=false、PUT /ai/web/providers/searchfree enabled=false，DELETE /ai/conversations/46 code 0；复验总开关 false、tools 从 29 降到 27 且无 web_fetch/*_search、3 位专家 webResearch unavailable、GET /ai/conversations/46 与 /ai/runs/42 均 code 4004；state `.tmp/c3_accept_state.json` cleanup_done=true。验收前总开关 disabled、searchfree disabled；其余六家 enabled=true 未改但未配置。

### 阶段 C4 记忆、委派与定时工具实测（2026-12-22 凌晨，提交 e282cf8）

- 后端能力与门控：新增 `ai_c4.py`（服务与 API）与 `ai_memory`、`ai_delegation` 表（仍靠 create_all 建表）。工具表新增 11 项：`memory_search`/`memory_get`/`memory_save`、`agent_list`/`ask_agent`/`task`、`cronjob_list`/`cronjob_get`/`cronjob_create`/`cronjob_update`/`cronjob_delete`。权限新增 `ai.chat.memory`、`ai.chat.delegate`、`ai.chat.schedule`；写入类 `memory_save`/`cronjob_create`/`cronjob_update`/`cronjob_delete` 与旧写工具一样须 `ai.chat.write` + `ai.chat.approve`，并走 AiApproval/AiWriteAction 与租约保护。回滚支持记忆删除及定时任务的创建/修改/删除恢复；runtime 侧照旧只用 run 级令牌与 Self MCP 网关，不接受模型自行扩权。
- 记忆：`AiMemory` 只按 `user_id` 归属查询与删除；提供 `GET /api/v1/ai/memories`（query/limit/offset）与 `DELETE /api/v1/ai/memories/{id}`，撤销 `ai.chat.memory` 后仍可管理自己的既存记忆。`memory_save` 经审批；单测覆盖跨用户隔离、配额/长度/标签、回滚和冲突。
- 委派与定时：`agent_list` 仅返回 enabled 专家的非敏感字段；`ask_agent` 只接受 enabled 专家 code。`task`/`ask_agent` 是一次性只读模型调用（不调用工具、不继承完整会话，超时 75 秒），每次写 `AiDelegation`（prompt/response/status/model/provider/duration/usage）并计 `AiUsage(scene=delegate)`；当前会话的 provider 被停用时拒绝，不静默换供应商。`cronjob_*` 仅操作当前用户自己的 `AiSchedule`，复用 `ai_scheduler.compute_next_run`，不启动 Octop cron；`cronjob_create` 默认 `enabled=false`，写入均需审批。
- 测试与构建：后端全量 `pytest tests -q -p no:cacheprovider` → 198 passed, 1298 warnings in 228.97s（新增 `tests/test_ai_c4.py` 12 passed）；`git diff --check` 通过。前端将 repo 的 282 个 playground src 文件全量同步到 fe-build 并逐文件哈希一致；最终 build 748 files / 40,078,485 bytes，入口 `index-index-CcYOVNd2.js`（206,975 B，SHA256 e1db33cd21ed5f4c8e6102072bb5176e0833da258c44d75a31e0f77bd89a9e7c），`js/MemoryPanel-BP-usKu0.js`（7,513 B）与 `css/MemoryPanel-C0UgUad9.css`（2,056 B）；公网入口/JS/CSS 哈希与本地一致，nginx reload 成功。
- 部署：后端 9 个变更文件上传、备份、容器内语法检查后重建 `self_backend`；`self_ai_runtime`/`self_ai_sandbox` 未改。生产 `self_controlled` 库确认 `ai_memory`、`ai_delegation` 已建；未登录 `GET /api/v1/ai/memories` 返回 401，docs 200。管理员 `GET /api/v1/ai/agent/tools` 返回 38 个工具，含全部 11 个 C4 工具。
- 真实模型记忆验收（管理员，deepseek-chat，engine octop-harness 1.0.15）：run 44/会话 47 的 `memory_save`（approval 11）经批准后执行、`memory_search` 命中，run success；`POST /ai/approvals/11/rollback` 后记忆总数 0，重复回滚被拒绝。后续 UI 种子 run 51/会话 54 的 `memory_save`（approval 15）生成 372 字符记忆（id 2）；UI 中不存在关键词搜索为空，清除后 1 条，点「展开」后内容从 201 字符截断变为 372 字符「收起」，点删除→确认后卡片消失并提示「记忆已删除」，清除搜索显示「还没有长期记忆」；API 复验 `total=0`，console 0 errors/0 warnings。截图 `.browser-output/page-2026-12-21T16-20-04-763Z.png`（列表）、`page-2026-12-21T16-20-55-676Z.png`（搜索+展开）、`page-2026-12-21T16-21-39-798Z.png`（空态；文件时间为 UTC）。
- 真实模型委派验收：run 46/会话 49 的 `task` 成功（delegation id 2，534 ms，答案含标记 C4T-1222-000149-ed52）；run 47/会话 50 的 `ask_agent` 选 finance-investment-research 成功（delegation id 3，493 ms，答案含 C4X-1222-000149-ed52，expertName 投研报告专家）。同会话 provider 停用的负例在单测中验证。直接查 PostgreSQL `ai_delegation` 共 3 条（含最早 run45），有 prompt/response/status/model/provider_id/duration/usage；`GET /ai/runs/46`、`/47` 的 toolNames 分别为 `[task]`、`[ask_agent]`，step 成功。
- 真实模型定时验收：run 48/会话 51 的 `cronjob_create`（approval 12）创建用户 1 的 schedule id 2（名称 C4定时验收-…，interval 45 分钟，默认暂停、通知开）；run 49/会话 52 先 `cronjob_get` 再 `cronjob_update`（approval 13）改为名称 …-v2、1440 分钟、enabled=true、notify=false，nextRunAt 2026-12-23 00:12:09；回滚 approval 13 后恢复原名/暂停/45 分钟/通知开。run 50/会话 53 的 `cronjob_delete`（approval 14）后 schedule 不存在；回滚恢复为 id 3（同原字段）；随后 `DELETE /ai/schedules/3` 完成清理，`GET /ai/schedules` 为 `total=0`。
- 清理与保留：`GET /ai/memories`、`GET /ai/schedules` 均清零，`GET /ai/agent/tools` 仍为 38 项；已删除无审批的会话 48/49/50（GET 返回 4004）。会话 47、51、52、53、54 含已执行或已回滚的审批写记录，按审计保护设计保留（approval 11 rolled_back；12 executed；13 rolled_back；14 rolled_back；15 executed，其记忆已在 UI 删除）；`ai_delegation` 的 3 条委派审计也保留。验收前 web 联网研究仍为关闭，本轮未改其开关。

### 阶段 D 共享 runtime 分发与 AI 报告文本迁移实测（2026-12-22 凌晨，提交 b50f722；历史快照，legacy 报告分支已在 D4 删除）

- 调用方统一：新增 `ai_runtime.agent_runner_for(provider)`，按 `choose_agent_engine`/provider 分发到 `run_runtime_agent_events` 或 legacy `ai_agent.run_agent_events`（保留开关/非 OpenAI-compatible 回退）。普通 AI 助手 chat、团队 run、评测 case run、`ai_scheduler.execute_schedule` 与报告文本生成均接入；团队整个多成员 run 沿用同一 `run_lease_token`，每个成员各自写 `ai_runs` 的 engine/engineVersion/traceId。定时/团队/评测继续只用已授权 allowed_tool_names 并排除写工具。
- AI 报告文本迁移：新增 `SC_AI_REPORT_ENGINE`，缺省跟随 `SC_AI_AGENT_ENGINE`；当为 octop_harness 时 `/report/ppt/octop/confirm` 的 report（md/docx/pdf）经 `ai_runtime.run_runtime_agent_events` 执行，冻结的 prompt/data 只发送一次；保留 TTL、owner 绑定、一次性 preview 与校验（provider 已停用/非兼容不会消费预览）；状态/步骤写 task，产物写 AiArtifact + AiDocumentUsage 与 BizPptDoc，run 记 engine。legacy `_run_report` 与旧直接接口保留回退；当时 PPT 生成（kind=ppt）和 `/ppt/octop/experts|models|health` 未迁移（已在 D3 迁移，见下；D 阶段当时保留了 legacy 报告回退，D4 已删除 `SC_AI_REPORT_ENGINE` 与该旧分支，本条为历史记录）。
- 测试：`tests/test_ai_platform.py` 新增 fake runtime 的团队/评测/定时任务成功与失败分派回归（租约复用与释放、失败传播、无写工具）；新增 `tests/test_report_runtime_migration.py`（8 测，报告确认、一次性预览、运行时选择、产物/正文）。独立全量 `pytest tests -q -p no:cacheprovider` → 209 passed, 1358 warnings in 142.54s，exit 0；`git diff --check` 通过。未改前端，报告页原轮询/下载字段兼容。
- 部署：只重建 self_backend，备份 `/opt/self-controlled/backups/ai-d-backend-20261222011055/backend-before.tgz`；5 个生产文件（ai.py、ai_platform.py、octop_ppt.py、ai_runtime.py、ai_scheduler.py）本机与服务器 sha256 一致、容器内 py_compile OK；docs=200、未登录 /ai/memories=401，self_backend/self_ai_runtime/self_ai_sandbox/self_frontend 正常，磁盘可用 4.6G（88%）。
- 线上真实模型验收（管理员，deepseek-chat，engine octop-harness 1.0.15）：
  - 报告 run52/会话55：月报、格式 md，preview 66285b…（777 字 prompt / 4157 字数据）确认 → task `12d83f565f3a`，约 3 秒 done，6 步 287 字，answer 含 C4D-1222-011252；重放 confirm 返回 4009；run engine octop-harness success；artifact id6 673 B sha256 6ae794…，Bearer 下载 200 且 SHA 匹配，docId 57。
  - 团队 run53/54，同一会话56：成员甲乙均 success；流含 team_start、member_start×2、run_start×2、member_done×2、team_done、done；两 run 均 engine=octop-harness 1.0.15 success；团队租约复用后成功释放（随后评测可立即运行）。
  - 评测 case2/attempt2：POST /ai/eval/cases/2/run → attempt success、passed=true、score=1.0，detail.actualTools=[]，与 expectedContains 匹配，run55 engine octop-harness 1.0.15 success（约 0.66 秒）。
  - 定时任务 schedule4（enabled=false 暂停）POST /ai/schedules/4/run-now → schedule run3 success，run56/会话58 engine octop-harness success，summary 含 C4D-1222-011252；`/schedules/4/runs` 返回该记录。未开启自动触发，不留重复调度。
- 清理：删除验收团队3、评测 case2、定时任务4（及其 attempt/run）和会话56/57/58，GET 均返回 4004；团队列表只剩内置 team1、评测用例0、schedules 0。AI 报告验收结果（run52/conv55、doc57、artifact6）作为可见证据保留；未改生产开关。state `.tmp/d_accept_state.json` cleanup_done=true。


### 阶段 D2 报告运行时加固实测（2026-12-22 凌晨，提交 adce949）

- 工具范围：`run_runtime_agent_events` 增加 `excluded_tool_names` 并在过滤后写入 ai_run_context.allowed_tools；报告 runtime 排除 `WRITE_TOOL_NAMES` 与 `ask_user_question`，不再依赖提示词约束。数据库 `ai_run_context` run57 的 allowed_tools 共 27 项（project_overview…cronjob_get），`create_issue/update_issue_status/write_file/edit_file/execute/memory_save/cronjob_create/cronjob_update/cronjob_delete/ask_user_question` 均不在列。
- 配额与归属：报告 runtime 在写 AiArtifact/AiDocumentUsage 前调用 `ai_documents.enforce_document_quota`（每轮、24 小时数量与总量上限，与 generate_document 共用账本）；`GET /report/ppt/octop/tasks` 与 `GET /report/ppt/octop/task/{tid}` 按当前登录用户过滤（实际启用管理员可见全部，旧任务缺 userId 时按 username 归属）；新报告任务写入 userId/username，匿名访问 tasks 返回 401。
- 测试：独立全量 `pytest tests -q -p no:cacheprovider` → 211 passed, 1358 warnings in 138.14s，exit 0；`git diff --check` 通过。新增/更新覆盖排除工具、配额拒绝、owner 越权与旧任务归属；旧测试同步了 6 处 `octop_task(tid, db=..., user=...)` 调用并给 3 份任务 fixture 补 owner 字段。
- 部署：只重建 self_backend，备份 `/opt/self-controlled/backups/ai-d2-backend-20261222013955/backend-before.tgz`；3 个生产文件（octop_ppt.py、ai_documents.py、ai_runtime.py）本机与服务器 sha256 一致，容器内 py_compile OK；docs=200、未登录 memories=401、engine=octop_harness；磁盘可用 4.6G（88%）。未改前端或部署前端。
- 线上真实验收（管理员，deepseek-chat，octop-harness 1.0.15）：月报「D运行时验收 1222-014107」preview 862219b9…（777 字 prompt / 4157 字数据）确认 → task 20cfe92b2748，约 3 秒 done（6 步 206 字，回答含 C4D-1222-014107），重放 confirm 返回 4009；run57/会话59 engine=octop-harness 1.0.15 success、toolNames=[]；artifact id7 488B sha256 f894cddd…，Bearer 下载 200 且 SHA 匹配，docId 58。`GET /report/ppt/octop/tasks?limit=20` 首条即该任务、详情 done runId=57。
- 保留与局限：D1 验收（run52/conv55/doc57/artifact6）与 D2 验收（run57/conv59/doc58/artifact7）留作生产可见证据，本次无临时团队/评测/定时任务。非管理员线上 owner 负例因无测试账号密码未登录实测，由单元测试覆盖。

### 阶段 D3 PPT runtime 迁移、元数据 Self 化与预览一致性实测（2026-12-22 凌晨，提交 dc2f407）

- PPT runtime 路径：当 `_report_engine_setting() == octop_harness` 且 kind=ppt 时，`/report/ppt/octop/confirm` 在消费预览前解析已启用的 OpenAI-compatible provider；随后后台 `_drive_ppt_runtime` 只发一次 `ai_runtime.run_runtime_agent_events` 获取严格 JSON 大纲，再复用 `ai_task._render_pptx` 确定性渲染 pptx，产物走 `_save_report_runtime_artifact`（AiArtifact + AiDocumentUsage 配额）并写 BizPptDoc/预览页面；使用 `excluded_tool_names=WRITE_TOOL_NAMES + ask_user_question`，任务 engine 记 octop-harness、mode octop。未改前端协议，沿用 prepare/confirm、TTL、owner、一次性 preview（重放确认返回 4009）。
- 预览一致性：runtime PPT 的 preview prompt 不再用旧 Octop 的 outbox/result.pptx prompt，而由 `_ppt_runtime_preview_outline_prompt` 用同一 `ai_task._ppt_outline_prompt` 构造并冻结；worker 直接使用预览中的 prompt 原文（不再重新拼接或 strip）。实测 preview prompt 1542 字；`ai_message` id 144 的 user content length 1542、MD5 `8539730eb7c16f1bc0a9250c81ecaecb` 与 preview prompt 的 MD5 相同，run60 engine=octop-harness 1.0.15 success。
- 元数据与回退：runtime 下 `GET /report/ppt/octop/models` 只读已启用的 OpenAI-compatible AiProvider（实测返回本地 Qwen3-8B/qwen3-8b、DeepSeek/deepseek-chat），`/experts` 只读启用的 Self AiExpert（3 位），`/health` 返回 ok=true、engine=octop-harness、agents=3、runtimeConfigured=true、providerReady=true，不返回 key 且不再调用旧 OCTOP_URL；当时 legacy 开关分支仍保留旧 Octop 调用（D4 已删除该报告 legacy 分支，见下）。
- 测试：指定报告测试 `pytest tests/test_report_runtime_migration.py tests/test_octop_prompt_preview_heartbeat.py -q -p no:cacheprovider` → 32 passed（91 warnings）；一致性修复后独立全量 `pytest tests -q -p no:cacheprovider` → 223 passed, 1446 warnings in 152.79s，exit 0；`git diff --check` 通过。
- 部署：只重建 self_backend，备份 `/opt/self-controlled/backups/ai-d3b-backend-20261222023959`；`octop_ppt.py` 本机/远端 sha256 `32b20363f6950255d11433de84015a123f8b8a178177a1f72914fa553e560f2d`，容器内语法检查 OK；docs=200、未登录 memories=401、engine=octop_harness，磁盘可用 8.1G（79%）。本轮未改前端、未重新部署前端。
- 线上真实模型验收（管理员，deepseek-chat，octop-harness 1.0.15）：
  - docx（D2 部署后实测，run58/会话60、doc59、artifact8）：preview 909 字 → task `0ec7e502164a`，run success；输出 `D3 DOCX 验收 1222-020242.docx` 37077 B sha256 `b36888e3…`；artifact 与 `/report/file/0ec7e502164a` 下载均 200 且 SHA 匹配；zip 17 项可读，`word/document.xml` 含验收标记 C4D3-DOCX-1222-020242。
  - pdf（run59/会话61、doc60、artifact9）：preview 902 字 → task `df494a170614`，输出 `D3 PDF 验收 1222-020242.pdf` 3405 B sha256 `58654695…`，pypdf 1 页、可提取验收标记 C4D3-PDF-1222-020242；两种下载 200 且 SHA 匹配。
  - PPT（run60/会话62、doc61、artifact10）：preview `18059fbb5f114640ad6291bb` 1542 字 prompt/2604 字数据（含 marker C4D3-PPT-1222-024226）→ task `637f8dd94678`，约 6 秒 done，4 页；artifact 10 为 `D3 PPT 运行时验收 1222-024226.pptx`，38095 B sha256 `fbdb05cc…`，artifact 与 report/file 下载均 200 且 SHA 匹配；zip 47 项、`ppt/slides/slide1..4.xml` 均有效且 marker 在 pptx XML 中；重放 confirm 4009。步骤显示「解析大纲 3 页 · 315 字」，渲染时 daily_by_project 追加 1 张原生图表页，最终 pageCount=4（slides 4）；报告文件名为 `D3 PPT 运行时验收 1222-024226-20261222024228.pptx`。state `.tmp/d3_ppt_accept_state.json`。
- 保留与限制：D3 验收数据（run58–60、会话60–62、doc59–61、artifact8–10）留在生产作为可见证据。PPT 现为「单次 runtime 生成大纲 → 原有确定性 renderer」，不等同旧 Octop 多轮逐页写作/自检/研究；无模板时最终页数可能比大纲多，因为 renderer 会追加数据图表页（本次 +1）；模板页数不足时只填空已有页、不补齐尾部，模板转换预览失败会留空预览；报告路径仍无审批/问答 UI，任务仍是进程内 daemon 线程，同账号已有运行中 AiRun 会按租约拒绝；`markdown_to_slides` 的 HTML 转义与 PPT 文档 owner/权限缺口已在后续 3128a2e 补齐，见下节。这是 D3 当时的状态：D4 已删除旧 `_run`/`_run_report` 报告链，本地模型报告/PPT 管线与 legacy 手写 loop 尚存。

### 阶段 D3 安全加固：PPT 文档 owner/权限与幻灯片 HTML 转义（2026-12-22 凌晨，提交 3128a2e）

- 权限缺口：`GET /report/ppt/doc/{doc_id}/slides|file` 两个 report 前缀别名直接调用 `ppt.doc_slides`/`ppt.doc_file`，FastAPI 的 `dependencies` 不会随直接函数调用执行，此前只校验登录、未校验 `report.ai.view`；另 `ppt.doc_slides`/`doc_file` 按 `doc_id` 取 `BizPptDoc` 后未按 `username` 做 owner 校验，持该权限的其他账号可读他人文档。现两个别名补 `Depends(require_perm("report.ai.view"))`，并且 `doc_slides`/`doc_file` 比对 `BizPptDoc.username` 与当前用户，启用中的 admin 角色（`is_superuser`）可绕过，越权返回 code 4003。
- 存储型 XSS：`ai_task.markdown_to_slides` 把模型生成的标题/要点直接拼进 PPTist 元素的 HTML `content`。现对封面标题、章节标题、每条要点做 `html.escape`（含引号），合法文本仍渲染为文本；PPT runtime 与 `/report/save-doc` 两处共用此函数均受益。
- 测试：新增 `backend/tests/test_ppt_doc_security.py` 2 个回归（无权限 403、owner 本人 200、他人 4003、admin 绕过，且两个前缀的 slides/file 均覆盖；`<script>`/`<img onerror>` 与标题 HTML 被转义、正常文本保留）。`pytest tests/test_ppt_doc_security.py tests/test_report_runtime_migration.py -q -p no:cacheprovider` → 24 passed（91 warnings，8.43s）；独立全量 `pytest tests -q -p no:cacheprovider` → 225 passed，1446 warnings，142.78s，exit 0；`git diff --check` 通过。
- 部署：仅后端 3 个生产文件（`ai_task.py`、`octop_ppt.py`、`ppt.py`）打包 `.sshtmp/backend-ai-d3c.tgz`（79773 B，sha256 `2e335a0d…`），上传 `/tmp/backend-ai-d3c.tgz`，备份 `/opt/self-controlled/backups/ai-d3c-backend-20261222031214`；本地/远端 sha256 校验通过，容器内 compile SYNTAX_OK，`docker compose ... build backend` + `up -d backend` 成功；docs=200、未登录 memories=401、未登录 report ppt doc slides=401、engine=octop_harness；根盘 8.1G 可用（79%）。未改前端。
- 线上验收：`.tmp/d3c_security_accept.py`（管理员 admin）→ 无令牌访问 `/api/v1/ppt/doc/61/slides|file` 与 `/api/v1/report/ppt/doc/61/slides|file` 均为 401；带令牌两个前缀 slides 均 code 0/count 4、file 均 HTTP 200/38095 B，sha256 `fbdb05cc…` 与既有 D3 PPT artifact10 一致。state `.tmp/d3c_security_accept_state.json`。非管理员线上账号密码未持有，权限/他人 owner 负例由测试覆盖。

### 阶段 D4 报告/PPT 运行时单一链路与提示词清理（2026-12-22 凌晨，提交 ac8eaf7）

- 删除旧 Octop 报告链：`backend/app/api/v1/octop_ppt.py` 移除 `SC_AI_REPORT_ENGINE`、`_report_engine_setting`、`_run`、`_run_report` 及旧 Octop HTTP/线程驱动辅助；prepare/confirm、直连 `/report/ppt/octop/report` 与 models/experts/health 只走 Self runtime/Self DB，不再保留 legacy 报告分支。confirm 仍先解析 runtime plan 再消费预览，配置错误返回 4003 且不消耗预览；4000/4004/4030/4009 的 TTL、owner、一次性语义不变。旧 `POST /report/ppt/octop/start` 保留响应壳但直接返回 HTTP 200/业务码 410「旧直接接口已下线」，不再创建任务。
- 预览与发送同源：报告把预览冻结的 prompt 与 dataMd 原样送入 `ai_runtime.run_runtime_agent_events`，PPT 继续发送预览中的大纲提示词；系统提示只描述当前 Self runtime 实际提供的只读工具，不再让模型访问 inbox/outbox、query_readonly 或旧 self-controlled MCP。`_compose_report_prompt` 改用 `format_instruction(fmt, "local")` 的语义（最终回答输出完整 Markdown，由系统保存并转为 Word/PDF），预览附件标签改为「工作数据摘要」「参考模板」并注明已随预览冻结，不再声称会复制到专家 inbox。
- 测试：定向 `tests/test_report_runtime_migration.py tests/test_octop_prompt_preview_heartbeat.py tests/test_ppt_doc_security.py` → 35 passed（95 warnings，9.98s）；独立全量 `pytest tests -q -p no:cacheprovider` → 226 passed，1450 warnings，148.60s，exit 0；`git diff --check` 通过。
- 部署：仅后端 `octop_ppt.py`；本机/远端 sha256 `36a030ab2048ca563b5caafee58dd0c520f0bcc9cc3006c57af0777082a09b7b`，包 `.sshtmp/backend-ai-r1b.tgz`（23405 B，sha256 `d76fef77…`）上传 `/tmp/backend-ai-r1b.tgz`，备份 `/opt/self-controlled/backups/ai-r1b-backend-20261222035234`；容器内 compile SYNTAX_OK，重建 backend 后 docs=200、未登录 memories=401、report health=401、engine=octop_harness，runtime/sandbox/frontend 正常。未改前端。
- 线上真实模型复核（管理员，deepseek-chat，octop-harness 1.0.15）：报告（预览 `292fe299…`，638 字 prompt / 4157 字 data → task `699b426e247a`，run63/会话65/doc64/artifact13，265 字含 C4D-1222-035345，artifact 635 B sha256 `c74fdf20…`）与 PPT（预览 `6dec97c6…`，1542 字 prompt / 2604 字 data → task `b9c8674e3c35`，run64/会话66/doc65/artifact14，4 页 38195 B sha256 `cdd839ef…`，zip 47 项、4 张 slide 含 C4D3-PPT-1222-035421）均成功；confirm 重放 4009、artifact/file 下载 200 且 SHA 匹配、run toolNames=[]。另实时 prepare 检查：report docx prompt 674 字、PPT 1425 字，均不含 inbox/outbox/query_readonly/self-controlled MCP；附件 data 仅「工作数据摘要」并注明已随预览冻结。state `.tmp/r1b_report_accept_state.json`、`.tmp/r1b_ppt_accept_state.json`。
- D4 后的限制：`ai_agent.py` 手写 legacy loop、`ai_task` 的本地模型报告/PPT 管线与前端“本地模型”分支没有在本次删除；报告路径仍没有审批/提问回答 UI。另发现报告 runtime 最终 docx/pdf 走 `render_fallback_file(..., template=str(payload.get("template") or "simple"))`，而预览 payload 只有 `templateId`/`artifact.template`、没有 `template` 字段； exporter 的 template 参数也只接受内置 simple/formal/color，因此所选上传模板目前不保证套用到最终 docx/pdf（仅作为提示词参考）。PPT 仍按冻结模板渲染。该限制待后续明确修复或产品化。

### 运维收尾：前端发布目录与备份清理（2026-12-22 凌晨）

- 实测：服务器根盘当时 89% 使用（可用 4.5G），前端 bind mount 挂载目录 2.4G、60474 个文件（js 2.3G）；此前前端部署用复制叠加旧哈希 chunk，并保留了两份约 660M 的 tar.gz 备份。
- 用已核验 sha256 的 `/tmp/frontend-ai-c4.tgz` 解包到临时目录（748 个文件），`rsync -a --delete` 原地同步（dry-run 计划删 59726 项）。同步后 frontend-dist 43M / 748 文件，与解包目录的 sha256 清单一致；公网 index.html 仍引用 `index-index-CcYOVNd2.js`，入口与 MemoryPanel 资源 sha256 匹配，未重启服务。
- 备份轮转：保留 12M 压缩快照 `frontend-dist-c4-clean-20261222015323.tgz`，核验绝对路径后删除两份大备份；根盘可用 8.1G（79%）。`docs/deployment.md` 3.3 改为解包校验 + `rsync --delete`，并记录禁止 `cp -r` 的原因。

### 尚未完成 / 已知限制

- **C1–C4 已完成**：C1 的 ls/read_file/write_file/edit_file/glob/grep/current_time/write_todos/ask_user_question/send_file_to_user 与工作区上传/文件选择 UI 已上线验收；C2 的 execute 隔离沙箱、审批回滚、产物回传与多产物下载卡已上线验收；C3 的联网搜索/web_fetch 已上线验收（验收后恢复总开关关闭、searchfree 停用）；C4 的 memory_search/get/save、agent_list/ask_agent/task 与 cronjob_list/get/create/update/delete 已上线验收，记忆管理页支持本人搜索、展开与删除。上传默认落工作区根目录（无目录选择、上传进度条），暂无重命名/删除 UI。三类专家中统计/投研仍为“仅指引”，卡片与详情如实标注。
- **C3 限制**：未另建独立出口代理进程，SSRF 校验内嵌在 web_fetch；只允许 http/https 的 80/443，不执行页面 JS；本次只实测 searchfree 与 web_fetch，其余六个 provider 需管理员配置密钥后单独验证；缓存与 DNS 结果在各 worker 进程内，配额以 PostgreSQL 统计为准；慢滴流下 socket timeout 非总墙钟上限。外部网页内容一律视为不可信数据，不保证真实性。
- **C4 限制**：`memory_search` 是账号内子串/关键词权重检索，没有向量检索、跨账号共享或 Octop global memory；`task`/`ask_agent` 是一次性只读模型调用（不调用工具、不继承完整会话，不是完整多步子代理循环）；`cronjob_*` 只映射 Self 的 `AiSchedule`/`ai_scheduler`，执行由 `ai_scheduler.execute_schedule` → `agent_runner_for` 分发（生产走 octop_harness）；`AiDelegation` 当前只写 PostgreSQL 审计，没有独立列表 API 或页面。
- **磁盘事故与恢复（2026-12-21 22:24）**：验收收尾时登录返回 HTTP 200/code 5000；查 self_backend 与 self_postgres 日志发现根盘 100%：历次前端部署向 `/opt/self-controlled/frontend-dist` 叠加旧哈希 chunk（约 2.4G），并逐次留下约 650M 的 frontend-before-*.tgz 备份（10 份共约 6.3G），导致 PostgreSQL 自动恢复反复 `PANIC: could not write to file "pg_logical/replorigin_checkpoint.tmp": No space left on device`。逐一核验绝对路径后只删除 9 份旧前端备份（保留最新 ai-c3b 备份约 662M），可用空间从 0 升至 5.4G（根盘 86% 使用）；PostgreSQL 自动恢复 healthy，登录与 C3 清理复验成功。上述目录叠加与备份累积已在 2026-12-22 凌晨的“运维收尾”中处理：frontend-dist 2.4G→43M（60474→748 文件），公网入口与资源 hash 校验一致，只保留 12M 压缩快照，根盘可用 8.1G（79%）；发布方式改为解包校验 + `rsync --delete`，见 `docs/deployment.md` 3.3。
- **D 遗留（D4 后）**：生产 `SC_AI_AGENT_ENGINE=octop_harness` 下，普通 chat、团队、评测、定时任务、AI 报告文本/PPT（D3/D4）与 `/ppt/octop/models|experts|health` 元数据均已走 Self/octop-harness；D4 已删除 `octop_ppt.py` 的旧 Octop 报告分支、`SC_AI_REPORT_ENGINE`、旧 `_run`/`_run_report` 与旧提示词（旧 `/ppt/octop/start` 返回业务码 410）。仍未删除：`ai_agent.py` 手写 legacy loop 作为 SC_AI_AGENT_ENGINE=legacy、未设置或非 OpenAI-compatible provider 的显式回退；前端“本地模型”路径及 `ai_task` 的原生报告/PPT 管线也仍是旧实现；报告路径仍无审批/问答 UI，所选 docx/pdf 上传模板目前未保证套用。不能称为整套 Octop 全量替换。
- **D 报告路径限制（D2 后）**：报告 runtime 的 `excluded_tool_names` 已硬性排除写工具与 `ask_user_question`，产物写入前已走 `ai_documents.enforce_document_quota`，`/ppt/octop/tasks` 与 `/ppt/octop/task/{tid}` 已按所有者过滤（D2 加固，见上）。仍未解决：报告页没有审批/提问回答 UI（因此报告路径不暴露写工具与提问），约 180 秒超时不会自动批准；任务仍是后端进程内 daemon 线程（重启后 240s stale 清理），同账号已有运行中的 AiRun 时报告会按并发租约拒绝；docx/pdf 已在 D3 前实测通过（run58/59），PPT 于 D3 实测通过（run60）；D1/D2/D3 验收数据留在生产作为可见证据。
- **D3 安全加固遗留**：`BizPptDoc.username` 为空的旧文档按既有 `report_file` 语义仍对持有 `report.ai.view` 的账号可读（无法追溯原 owner）；新生成文档均写 owner 并受 3128a2e 的 owner 校验保护。线上非管理员权限负例由 `test_ppt_doc_security.py` 覆盖（未用生产非管理员账号登录实测）。
- octop-harness 路径的模型采样参数（Self 的 maxTokens 等）当前未转发，runtime 的 ModelConfig 输出上限 4096；取消进行中的已派发只读工具调用不会即时中断，迟到结果由令牌/状态约束和步骤保存保护；运行期回收与多 worker 并发仍需压测。新表/列仍靠显式 SQL + create_all，无 Alembic。沙箱服务当前单 job 串行，容器需上述 Docker security-opt unconfined 才能嵌套 namespace（仍保留 uid10001 与 cap_drop ALL）；未做真实多用户并发/长期 soak。
- 后续顺序：D 剩余收尾（在非 OpenAI-compatible 回退有明确替代/开关策略后，删除 legacy 手写 loop；迁移或明确下线本地模型报告/PPT 管线；补报告路径的审批/问答 UI；明确 docx/pdf 模板套用或下线上传模板选项；D3 的 PPT 为单次大纲+确定性 renderer，继续按需提升质量）；前端发布目录与备份轮转已在 2026-12-22 完成，见 `docs/deployment.md` 3.3。每包独立开关/安全负例/验收；未具备条件的能力明确标注“未接入/需配置”，不做假工具。
