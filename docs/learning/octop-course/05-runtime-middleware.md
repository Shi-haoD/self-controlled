# 05 运行时中间件：审批、压缩、记忆与子智能体的触发顺序

模型并非直接面对整段对话。中间件在请求前改工具清单或系统提示，在模型调用外套审批与重试，在模型返回后筛选记忆内容。本章用装配顺序串起这些横切机制，说明状态由谁持有、何时触发或不该触发。

> 本章以 `octop_harness` 1.0.15 的运行时装配为主，并核对 Octop 的 HITL、技能与插件接线。这里的“中间件”是 LangChain/DeepAgents 的 AgentMiddleware 钩子，不同于 FastAPI 的 HTTP middleware；把二者混为一谈会找不到注册位置。

## 一条请求会穿过哪些层

`HarnessAgent._build_middleware()` 的 docstring 自己列出一份声明顺序（`octop_harness/agent.py:1695-1716`）。这不是一个通用框架文档，而是项目维护者写的实际装配合同：bootstrap 提到最前，然后 router、模型设置、会话头、技能过滤、MCP 错误、工具与文件系统守卫、文件捕获、MCP 工具、重试、PII、媒体卸载、checkpoint 时间戳、记忆、调用方自定义中间件、团队、对话模式、decision、工具过滤、工具搜索、task 工具排序、拒绝透传、上下文用量。源码里这些位置会因配置或功能开关被跳过，因此正确读法是“相对先后固定，启用项按条件插入”。

```mermaid
flowchart TD
    IN[一次用户消息] --> DB[Bootstrap 引导，若尚未完成]
    DB --> R[ModelRouter 选择本轮模型]
    R --> S[SessionHeader / SkillFilter / MCP错误层]
    S --> G[Optional: ToolGuard / FilesystemGuard]
    G --> F[FileCapture 观察改写后的工具调用]
    F --> T[Optional: MCP工具 / ModelRetry / PII / MediaOffload]
    T --> M[记忆中间件: 召回注入、捕获、JSONL]
    M --> U[用户中间件 → PeerAgent → ConversationMode → Decision]
    U --> H[ToolsFilter → ToolSearch → Task排序 → 拒绝透传 → ContextUsage]
    H --> LLM[模型节点；返回后按相反嵌套顺序做后处理]
```

图上把“模型前、模型后”放在一条箭头里只是方便排版。中间件通常是洋葱式包裹：外层先看到请求，调用内层，再取得响应做收尾。项目 docstring 对若干细节给了理由：`MediaOffloadMiddleware` 放在 PII 之后、记忆之前，这样 PII 仍处理纯文本，而会话日志记录的是轻量占位符、不是原始 base64；`PeerAgentMiddleware` 的 `@` 名单作为该轮临时 note 注入，避免破坏系统前缀缓存；工具搜索在所有会增删工具的层之后，免得被隐藏的工具从搜索目录泄漏。读顺序时要连这些理由一起记，而不是背一份 middleware 名称表。

| 相对顺序 | 主要成员 | 触发条件 / 状态要点 |
| --- | --- | --- |
| 最前/最后外衣 | `BootstrapMiddleware` 插到第 0 位；`ContextUsageMiddleware` 最后追加 | bootstrap 只有启用且未完成标记时插入；上下文用量的默认上限由当前配置计算 |
| 路由与会话 | `ModelRouterMiddleware`、`ModelSettingsMiddleware`、`SessionHeaderMiddleware` | 模型选择按单轮配置与模态需要变化；会话头与请求设置是模型调用包装层 |
| 能力与权限过滤 | `SkillFilterMiddleware`、`MCPToolErrorMiddleware`、`ToolGuardMiddleware`、`FilesystemGuardMiddleware`、文件捕获 | 技能允许集/禁用集在模型前过滤；工具守卫由 `tool_guard_enabled` 控制；文件守卫始终追加，权限规则只有存在且执行后端支持时生效 |
| 外部工具与可靠性 | `MCPToolMiddleware`、`ModelRetryMiddleware`、PII、媒体卸载 | MCP 只有配置或工具名集合存在才插入；重试由开关控制；PII 只有启用时插入；媒体卸载只处理满足阈值的媒体 |
| 记录与记忆 | `CheckpointTsMiddleware`、`MemoryRuntime.build_middleware()` | 时间戳层总在；记忆中间件可能返回 None（模块未启用） |
| 调用方扩展 | `cfg.middleware`、`PeerAgentMiddleware` | 调用方中间件插在记忆之后；团队开启且有 manager 才插入 peer 层 |
| 末段收口 | ConversationMode、可选 Decision、ToolsFilter、ToolSearch、Task排序、RefusalPassthrough | 工具搜索只看最后模型可见清单；`RefusalPassthrough` 要替换 DeepAgents 尾部同名拒绝处理，所以位置虽列出但实际语义是“最内层附近” |

“启用顺序已定”不等于“运行时一定执行所有钩子”。例如 LangChain `AgentMiddleware` 的钩子可以只在 `before_model`、`wrap_model_call`、工具调用前后触发；中间件不实现某钩子，就不在那一点起作用。有效的二次开发方式是先找它实现了哪个钩子，再查 `request.override(...)`、state 更新还是仅观测。把“追加一个 middleware”以为是每次调用 guaranteed 的同步回调，是常见错误。

## HITL：审批是图的中断，不是聊天里的提示音

`HarnessAgent._resolve_interrupt_on()` 汇合两类来源：已配置的安全策略 `cfg.interrupt_on`，以及 `ask_user_question` 工具（`octop_harness/agent.py:1655-1670`）。二者语义不同：前者通常是“先批准才执行工具”，后者是向人类提问并接收回答代替工具执行，所以它的 `allowed_decisions` 只有 `respond`。`_ask_user_active()` 的注释明确说该工具独立于安全策略，默认安全审批关闭也可用；这是产品协作通道，不是权限门禁。

安全 HITL 还有 bootstrap 例外：如果尚未完成 onboarding，`cfg.interrupt_on` 不加入 `interrupt_on`，源码说要让引导过程能写 USER.md；但 `ask_user_question` 如已启用仍单独加入（`:1655-1670`）。最终只在非空时写进 `kwargs["interrupt_on"]` 交给 `deepagents.create_deep_agent`（`:2088-2090`）。因此审核门是由图编译参数真正生效的，不是 `Prompt` 里的一句“调用前请先确认”。没有这个编译参数时，提示词无法强制模型不调用工具。

触发后，DeepAgents 图会在工具节点处产生中断，协议将其投影成上一章的 `hitl_required`。Octop 的 `HitlSessionPolicy` 把每 thread 的“本次不再问”存在自己的策略对象：`mode` 可以是 `ask`、`allow_all`、`allow_tools`、`smart`；`allows()` 第一位就拒绝 `ask_user_question`，`allow_tools` 只放行列出的工具，`smart` 只读工具或只读 shell 可放行（`src/octop/infra/agents/security/hitl_session.py:65-96`）。说明“全部允许”不能把向人类提问变成没人回答的自动执行。

Octop 在把 `interrupt_on` 交给运行器前调用 `apply_session_bypass`（同文件 `:389-418`）：对除 `ask_user_question` 外的每一项包一层 `when` 谓词，若 `store.allows_interrupt(tool, req)` 为真就直接返回 False；否则回退原谓词。也就是**按会话的可撤回绕过**，而不是一次“全部允许”就去修改 ACP runner 的永久模式。想要让一个生产代理真正安全，不能只改前端四点按钮；必须审 `store.allows_interrupt`、原 `when`、以及工具自身是否还有独立的系统级硬拒绝。源码有谓词层不等于全部风险被覆盖。

| 触发时的信息 | 谁决定 | 之后发生什么 |
| --- | --- | --- |
| `interrupt_on[tool]` 的 when 返回 True | DeepAgents 图在工具执行前中断 | 若无会话绕过，HITL 事件携带 action_request 给网关/UI；工具尚未执行 |
| 用户选 `approve` | 调用方提交 decisions，Octop 走 `resume_hitl` | 仅恢复被挂起的工具动作；若下个工具又命中，再中断 |
| 用户选 `allow_tools` 或 `allow_all` | 会话策略库保存 mode/工具名，下轮组装 predicate 时读取 | 后续相应工具可以不再询问；`ask_user_question` 仍按 `respond` 通道向人提问 |
| `ask_user_question` | 图因其 interrupt 配置停下等 `respond` | 它不是批准执行，而是把人的答复送入当前 thread |
| 用户选 `reject` | 决策被送回，模型得到拒绝的结果 | 不会出现“以拒绝为名叫工具成功执行”的常规路径；模型仍需给出新的回答 |

这里没有声称待审批卡片默认存哪张表。`hitl_pending` 一类持久化由 Octop 网关层的队列/协调器决定，与 Harness 缓存的 resume 配置不是同一份状态。本章能确认的硬约束是：中断节点靠 checkpoint 和正确的 decisions；`_hitl_resume_configs` 是进程内，不能单独承担跨副本恢复。部署前要沿着“网关在哪存 pending、哪个副本拥有暂停的图”再读路由与租约代码。

## 上下文压缩：在超出窗口前把旧历史换成摘要

压缩最容易讲错的是两个数字。先看事实：DeepAgents 的摘要模块定义自动触发和工具触发两类中间件，自动版按 token 使用量达到配置阈值时摘要旧消息、把完整历史卸载到 backend 并保留最近消息；默认说明给出了 fraction 0.85 / keep 0.10 的例子，但不同模型的 token 计数与窗口让默认值不是“永远 85%”。Harness 在 `octop_harness/middleware/summarization_limits.py:208-260` 里，把 DeepAgents 工厂造出的摘要中间件拿来后应用 `HarnessAgentConfig`：`summarization_enabled=False` 只清自动触发和参数截断触发，中间件仍留着以应用已有摘要、并供手动 `/compact` 复用；启用时若明确提供 `summarization_trigger` / `summarization_keep` / `summarization_trim_tokens` 才覆盖。配置默认 `summarization_enabled=True`，三者为 `None`（`octop_harness/config/__init__.py:834-836`）。所以本节只把 0.85/0.10 当上游示例，不断言 Octop 每次运行都是这两个数。

真正由 Harness 加的硬保护，是摘要输入与失败降级。`build_configured_summarization_middleware` 若没有明确 trim 预算，就默认向 DeepAgents 传 `SUMMARY_INPUT_TOKEN_LIMIT`（`:23`），即 8000 token；重试时降到 4000。这两个数字约束的是**送去总结的旧历史规模**，不是对话窗口本身。摘要失败的降级也很有针对性：`_summary_or_fallback` 只把明确的上下文溢出视作可降级错误；若是 429 限流等其他错误就抛回，不偷换整段历史。确认溢出时先用较小窗口重试；若仍溢出，使用 20 条近期消息保底（环境变量 `OCTOP_SUMMARY_FALLBACK_KEEP` 可覆盖），并给出说明性占位文字，告诉模型旧消息已在历史文件中、继续最近消息、不要重复已完成工具调用。代码明确避免把普通限流也当作“历史丢了也无所谓”。

| 节点 | 触发 | 实际动作 / 状态 | 不应推断成什么 |
| --- | --- | --- |
| 自动摘要前 | 模型用量达到当前配置 trigger，或上游默认触发 | 用摘要中间件把旧消息变成摘要并保留尾部；发摘要模型调用 | 不是删光会话；不是每次用户说“继续”就压缩 |
| 摘要模型流 | 摘要 LLM 开始输出 | `lc_source=summarization` 的内部流被协议过滤，不成为普通 `token` | 不是另起一个用户可见助手回答 |
| 摘要输入超长 | 省去过多历史后仍溢出 | 8000→4000 的重试窗口；以当前线程锁保护临时预算，finally 还原 | 不是每个 429 都重试并降级 |
| 仍溢出 | 缩小窗口后仍明示 context overflow | 生成占位摘要并保留 `summary_fallback_keep()` 条近期消息 | 不能当作完整历史仍保留在上下文；完整消息在历史归档/会话记录中，模型不一定看到 |
| `summarization_enabled=False` | 宿主禁自动压缩 | 清自动触发；中间件保留应用已存摘要，仍可手动 compact | 不是卸载整个中间件，也不是删掉已有摘要 |

二次开发读压缩，建议按“保留什么、送什么给摘要器、摘要失败后模型还能看到什么”三道题检查。第一，`summarization_keep` 是图消息窗口尾部，不等于网页上显示的完整会话。第二，工具长输出可能先在别处被 PII 脱敏、媒体替换为占位符，再进入记忆/摘要流程；不能从显示层反推模型 input。第三，摘要丢失细节后模型可能重复工具调用；Harness 的占位文本明确提示不要重复已完成调用，这只是行为提示，不是重试去重的事务保证。

## 记忆：召回在模型前，捕获在模型后，长期提取在会话外

`MemoryRuntime` 在 `octop_harness/memory/runtime.py:42-129` 建立 per-agent 记忆服务；是否启用取决于配置。`build_middleware()` 的可见事实是：记忆与 JSONL 日志各有开关，两者都关闭时没有中间件；只开 JSONL 时只有日志；两者同时开启时按 `memory_jsonl_enabled` 决定是否同时记 JSONL。因此不要写“所有聊天一定会上传到长期记忆库”。技能与记忆还有一个容易混淆点：记忆召回通过中间件注入，不是技能目录的另一个 SKILL.md；手动文档来源会被提示读取工作区 `USER.md`、`MEMORY.md`，但召回评分/提取提示词由 `octop_memory` 库承担，本章不重造它的算法。

`octop_harness/middleware/memory.py:486-527` 的 `before_model` 只在有 service、召回开关开、最后一条是 `HumanMessage` 且本 thread 尚无本次召回快照时执行。它从 configurable 找 session/thread 身份，准备 recall query，然后通过 `request.override(messages=replay_recall_snapshots(request.messages))` 把一份带内部元数据的快照放进模型输入。`octop_harness/middleware/memory_recall.py:168-223` 的快照记录成功、空或失败结果，并在后续请求中重放。关键设计是：**即便有一次召回返回空，也 stamp 成“已召回”的快照**，不会之后每个模型步都重新注入一次；原始消息上的内部元数据还会在 replay 时剥掉，避免泄漏给 provider。召回失败策略是 best-effort，渲染为空不把整个聊天打断。

模型调用返回后，`after_model`（`octop_harness/middleware/memory.py:529-597`）检查游标之后的新消息，经 `_filter_visible_messages` 去掉中间思考与工具细碎流量，只捕获触发用户与最终助手回答；若 configurable 标记本步排除，或处于维护窗口，就跳过。真正写入长期服务是通过后台线程提交 `MemoryService.capture_turn(user, assistant, session_id, thread_id, user_id)`；JSONL 日志则记录每步新消息与触发用户，二者不是同一份数据。会话结束时 `end_session` 触发提取（可 incremental/promote/regenerate pages），默认可在后台进行。空闲提取与定时维护在 runtime 里按配置互斥，重复构造相同配置的中间件会复用旧实例/停掉旧计时器，以免每重载一次就多一个小时级线程；这是读源码时才看得到的运维边界。

| 阶段 | 入口 | 关键条件 | 状态与后果 |
| --- | --- | --- |
| 召回前 | `before_model` | 有新人类消息、开关开、本 thread 尚无快照 | 生成 recall 文本与候选，stamped 快照随消息重放 |
| 模型调用包装 | `awrap_model_call` | 已准备 recall | 重放快照、剥内部字段；原 state 不必等于实际送模型的消息 |
| 返回后捕获 | `after_model` | 游标后有可见用户/最终助手消息、排除标记未设 | 后台提交捕获；JSONL 记完整流量（按开关） |
| 会话收束 | `end_session` | 会话结束 | 触发增量提取/维护；默认后台，可取消 idle timer |
| 记忆关闭 | runtime 配置 | 两开关全关 | `build_middleware()` 返回 None，没有这些钩子 |

审计记忆时，除了“存了什么”，还要问“谁有权读”。源码中 session_id、thread_id、user_id 来自运行上下文，而这个上下文由上层调用传入；`MemoryRuntime` 本身并不能证明跨租户隔离已经正确。多用户产品要把 Octop 的 thread owner 检查、session 归档策略、记忆库命名空间一起核对。另一个误区是把召回快照当法律意义的审计记录：它是给模型的重放材料，可能为空或失败，不等价于原始召回候选与所有工具结果。

## 子智能体与同伴 Agent：不同机制，不要合成一个名字

DeepAgents 的子智能体在 `agent.py` 的 `subagents` 参数中作为**嵌套图/可运行对象**传入（`octop_harness/agent.py:2070-2081`）。`octop_harness/subagents/loader.py:164-210` 从 Markdown 定义解析：必须从行首 `---` 开始，YAML 需有非空 description，正文可作 system prompt；`name` 可由元数据 id 或路径推导；`tools` 只在有 parent_tools 时解析并限制在父工具池内，`skills` 也可在定义中声明。扫描目录由 BackendWorkspace 的 system read roots（默认 agents 目录）与额外目录组成，按名字合并，调用方配置中的定义可覆盖同名文件。失败读取会警告跳过；不同文件同名后扫描者覆盖前者。这意味着目录顺序和显式配置优先顺序本身就是行为合同。

嵌套图不等同父图的一部分。源码 `:1955-1976` 专门处理：子智能体若省略 `tools`，继承传入的父工具集合，然后再按父 MCP 过滤；它会从子智能体工具里移除 `ask_user_question`，注释写明嵌套图没有父级 HITL 配置，这个工具在里面无法向真人提问，所以不应挂载。它还让 `ToolsFilterMiddleware(config=cfg, turn_only=True)` 单独附在子智能体 spec 上（`:2070-2081`），并把父调用共享的 `_file_capture` 中间件也附进每个子图（`:1978-1995` 起）：子图不会自动拥有父的全部中间件，文件捕获必须随 spec 一起走，才能把写操作纳入父调用的文件变更窗口。这是“插件自动继承”的典型反例。

同伴 Agent 是 `PeerAgentMiddleware`（`octop_harness/middleware/peer.py:165-206`）。它在有团队且 team manager 存在时插入，暴露 `agent_list` / `ask_agent` 工具；用户文本含 `@名字` 时，在模型请求中追加该轮可用同伴名单。正则 `:35-36` 还刻意避免把 `@path/file.ext` 当 Agent 提及。它把提示放 turn note 而不是改主 system prompt，是为了让普通轮次与 `@` 轮次共享系统缓存。同伴调用取决于配置的 invoke mode 与团队 manager；不能仅因 UI 有多个专家就断言每次工具调用都并发跑同伴。并行执行、等待、汇总的团队机制属于 Octop 的 `teams` 服务，本章只标出中间件的入口和触发信号。

子智能体另有三个常见坑。第一，子定义文件名不等于显示名，权威键是解析出来的 name，重名要看覆盖规则。第二，父可用技能/工具不自动传给子图，源码在解析和附加过滤器都做了显式限制；遗漏这些限制会让子在权限或行为上例外。第三，子图写文件成功仍要纳入父调用观察，不能因为子图有独立上下文就假设它的副作用天然被隔离。设计安全测试时至少要有“子图试图调用父的未授权工具”“同名定义覆盖”“子图写入文件是否出现在父变更报告”这三个用例。

## Hook 与策略：可扩展不等于随便执行脚本

Octop 的插件 manifest 可以声明 `kind: hook`。核对 `octop_harness/plugins/manifest.py:11-54`，字段包括 id/version、kind、entry、name、description、requires 等；但 `octop_harness/plugins/context.py:47-71` 里钩子并不是任意 shell 命令，它通过注册接口挂成 `MiddlewareRegistration(instance, priority=...)`，与 `tool` 类型注册工具、`skill` 类型注册技能分开。也就是说，你写的 hook 是对图生命周期的 Python 扩展（实现某中间件钩子），不是像 git hook 那样往目录丢一个可执行文件就会运行。安装第三方插件前还要看它能否 import 任意依赖、是否受信任、入口加载逻辑是否接受不可信来源；源码此处只能证明类型机制，不构成插件安全背书。

项目自带的可配置守卫也要区别看。`ToolGuardMiddleware` 只有在 `tool_guard_enabled` 时插入，接受规则目录与 mode（`octop_harness/agent.py:1726-1735`）；它和 `ToolsFilterMiddleware` 不是一回事：前者检查工具调用是否触犯规则，后者裁剪模型可见工具。`FilesystemGuardMiddleware` 总是插入，但传给它的权限列表要看 `cfg.permissions` 且 backend 支持执行语义（`:1737-1758`）；注释说在 root 外会软失败，权限 deny 规则指执行后端。所以不能因为“FilesystemGuard”名字里有 Guard 就把它叫作 OS 级只读沙箱。模型 PII 脱敏亦只在 `pii_enabled` 时加入，surface 还分 input、output、tool_results；它不是所有记录、日志或 memory 的全局脱敏器。

顺序上的两个安全推论很重要。其一，Memory 在 user middleware 之前、在 FilesystemGuard 与 FileCapture 之后：文件守卫会把路径改写成相对路径/规范化旧 Windows 路径，捕获在其后看到改写结果，否则权限检查放过但捕获的仍是另一路径。其二，ToolsFilter 在后、工具搜索更后，所以已禁止的工具不应从搜索目录再次出现。你新增 middleware 时若插入位置在 ToolsFilter 之前，就必须自己验证它添加的工具是否会被最后一道过滤正确裁剪；若在之后加新工具，又可能绕过前面的裁剪。对安全代码，顺序是逻辑的一部分，不是代码风格。

把这一节压缩成一个审查顺序：先问中间件改变的是模型可见范围、执行路径还是仅观察副作用，再问它在列表中的位置能否看到改写后的值，最后问它失败时是拒绝还是跳过。`ToolsFilterMiddleware` 缩小模型可选择的工具，`ToolGuardMiddleware` 对已经选出的调用做规则判断，`FilesystemGuardMiddleware` 约束后端执行范围，脱敏器则只改被指定的数据面；四者不能互相替代。给一个已验证的模型策略加 denied 名单，不代表 shell 内的任意路径访问被操作系统拒绝；给文件守卫写了 allow，也不代表模型永远不会提出越权工具调用。中间件能形成的是一组有顺序的检查与改写，而真正的安全下界还取决于后端、凭据和宿主。

同样，注册一个 hook 不等于获得任意系统调用权限。它运行在宿主 Python 进程中，本来就是被信任的扩展代码；能力大小由它能 import 的库与拿到的上下文决定，而不是由 manifest 的 kind 名称决定。若要做最小评估，先固定一个观察型中间件，记录它在模型前后收到的字段，离线检查输出是否含凭据或不必要的用户内容；再增加拒绝逻辑，并用“允许工具”“禁止工具”“允许但文件超出根目录”三类输入验证。不要先安装来源不明的全局 hook 来测试顺序，因为测试的代价可能已经是完整宿主权限。理解触发与失败语义，比背出中间件名更有助于判断它能否成为安全边界。
## 本章自检

<details>
<summary>1. 为什么“在提示词里要求模型先征得同意”不等同于 HITL？</summary>

提示词只是模型输入，模型仍可能不遵守；HITL 是在图编译时用 `interrupt_on` 注册的工具执行门禁，命中后在工具执行前产生中断，等待 resume decisions。`octop_harness/agent.py:1655-1670,2088-2090`。
</details>

<details>
<summary>2. 用户在会话里点“全部允许”，能跳过 `ask_user_question` 吗？</summary>

不能。`HitlSessionPolicy.allows()` 开头对 `_ASK_USER_TOOL_NAME` 返回 False；`apply_session_bypass` 又明确跳过对该工具改写 when。该工具只接受 respond，是向人提问而非工具批准。见 `src/octop/infra/agents/security/hitl_session.py:65-96,389-418`。
</details>

<details>
<summary>3. Harness 对摘要额外加的两个重要保护是什么？</summary>

限制送给摘要器的旧历史输入预算（默认 8000、溢出重试 4000），以及只在确认上下文溢出且缩小仍失败时降级为保留近期 20 条的占位说明；普通限流等错误不被吞并降级。见 `octop_harness/middleware/summarization_limits.py:150-225`。
</details>

<details>
<summary>4. 为什么记忆召回要在每个 thread 记录“是否已经召回”，空结果也算？</summary>

中间件每步前调用模型；若无快照就会每步、甚至每个工具轮次重复召回注入，改变行为并膨胀上下文。空结果也 stamp 表示本轮已尝试；后续 replay 剥私有元数据再给模型。见 `octop_harness/middleware/memory.py:486-527` 与 `octop_harness/middleware/memory_recall.py:168-223`。
</details>

<details>
<summary>5. 子智能体怎么会写文件却不触发父级的文件变更提示？设计时怎样防？</summary>

子图不会自动继承父级所有 middleware。Harness 显式给每个子图附上父调用的 `_file_capture`，并让 task 工具把父 configurable 传下去，才让写入进入父调用窗口；若构造自己的子图或绕过 Harness，要复验这份继承链。见 `octop_harness/agent.py:1978-1995,2070-2081`。
</details>

## 延伸阅读

- `octop_harness/agent.py:1695-1913`：逐项对照装配注释和实际插入条件，是自己新增中间件前的必读。
- `octop_harness/middleware/summarization_limits.py`：看 protect input、上下文溢出的窄分类、失败保留尾部，而不是只看 trigger。
- `octop_harness/middleware/memory.py` 与 `octop_harness/memory/runtime.py`：区分配置、会话内中间件、后台长期提取三层。
- `octop_harness/subagents/loader.py` 与 `src/octop/infra/agents/security/hitl_session.py`：分别看声明解析、工具裁剪与按 thread 的审批语义。
- `octop_harness/plugins/context.py`：确认你写的是 AgentMiddleware 还是工具注册，不能靠 plugin.yaml 的名字猜。
