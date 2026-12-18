# 04 AgentHarness 运行循环：谁真正遍历图，谁只转播事件

上一章把专家与技能送进模型眼前；这一章沿一次调用观察谁真正执行循环，谁只负责把状态翻译成事件。需分清 HarnessAgent、编译后的 LangGraph 与协议投影，并理解取消、恢复与错误边界。

> 阅读定位：这一章的对象主要来自 `octop_harness` 1.0.15，而不是 Octop 仓库自己重写的循环。源码根 `octop-src` 下的路径 `octop_harness/...` 指 `.venv/Lib/site-packages/octop_harness/...`。引用行号以本次冻结的安装源码为准。

## 先拆三个对象：名字相近，职责完全不同

初学者最容易把“Agent 在思考”当成一个 `while` 循环写在 `agent.py` 中。读完源码你会发现，这个仓库的 `agent.py` 更像一个**门面与生命周期协调器**：它编译图、准备工具和中间件、维护每个 thread 的取消事件，并把 `stream()` 包在若干调用范围内；真正让模型节点、工具节点、条件边反复轮转的，是 DeepAgents 在 LangGraph 上编译出来的图。与此同时，`protocols/langgraph.py` 又把图原生输出的 values、updates、messages、custom 四类数据，归一为上层 UI 能消费的事件。

| 对象 | 真正负责 | 不负责 | 本章对应的源码 |
| --- | --- | --- | --- |
| `HarnessAgent` | 配置收口、图装配、每 thread 的取消/恢复状态、文件变更窗口、日志调用范围 | 不手写模型→工具→模型的算法 | `octop_harness/agent.py` |
| DeepAgents 编译的图 | agent 节点、工具节点、子图、中间件钩子的调度；哪些字段进入 checkpoint | 不决定 WebSocket 帧、不决定 IM 文案 | 通过 `deepagents.create_deep_agent()` 返回，本项目只装配参数 |
| `LangGraphProtocol` | 把图流转换成 `token`、`tool_call_chunk` 等事件；把 HITL 恢复命令送回去 | 不自己发起 HTTP 模型请求，不负责审批 UI | `octop_harness/protocols/langgraph.py` |
| Octop 会话/网关层 | 把用户输入变成运行任务，再将事件投影成聊天记录、IM 消息或流式片段 | 不拥有图内部节点状态机 | 第 02 章与 Octop 的 gateway/history 代码 |

“LangGraph/agent.py”这样的路径在本源码中并不是一个模块。请把三件事分开找：门面在 `agent.py`，协议适配在 `protocols/langgraph.py`，图本体来自第三方 `deepagents` 与 LangGraph。反过来，看到 `prompt | model | tools` 的可视化也不等于源码里写了这些节点；这里的事实依据是运行时调用 `deepagents.create_deep_agent(**kwargs)`，而不是手写节点清单。

## 一次 `stream()` 的控制流

先看鸟瞰图。这里的“准备调用”指把宽松入参归一成 `ChatRequest`，并转成 LangGraph 可用的消息和配置；它本身不调用模型。真正接触模型是在图执行到模型节点时，经过 `ModelRouterMiddleware` 选型之后，图外只能观察流事件。

```mermaid
sequenceDiagram
    participant C as Octop调用方
    participant H as HarnessAgent.stream
    participant P as LangGraphProtocol
    participant G as DeepAgents/LangGraph图
    participant M as ModelRouter与ChatModel
    C->>H: ChatRequest(消息, thread_id, skills, allowed_tools)
    H->>H: _prepare_call → normalize_messages / to_runnable_config
    H->>H: 注册该thread的cancel_event，启动文件窗口
    H->>P: stream(messages, config)
    P->>G: graph.astream(stream_mode=[values,updates,messages,custom])
    G->>M: 模型节点: 中间件选具体聊天模型
    M-->>G: AIMessage.content / tool_calls / usage_metadata
    G-->>P: messages/updates/values/custom 块
    P-->>H: 归一化 token/reasoning/tool_call_chunk/usage 等
    H-->>C: yield事件；遇hitl_required缓存可恢复的config
    C->>H: cancel(thread_id)或resume_hitl(thread_id, decisions)
    H-->>P: 设置Event取消，或resume_stream(Command(resume=...))
```

从上图可见，取消和恢复不是另起一个“小 Agent”。取消是给正在等待异步迭代的协程一个可抢占信号；恢复则是让同一个 thread 下的 checkpoint 从人工中断处继续。这个图是控制流示意，不是对图节点数量的断言。

### 第 1 步：把请求变成消息与配置

`_prepare_call` 的实现只有三个返回项，却决定了后面全部边界：

```python
# octop_harness/agent.py:2227-2237
def _prepare_call(self, request, protocol):
    req = ChatRequest.coerce(request)
    return req.normalize_messages(), req.to_runnable_config(), self._get_protocol(protocol)
```

注意：以上为保留逻辑的缩写，完整签名含返回类型 `tuple[Any, Any, ChatProtocol]`，见原文 `octop_harness/agent.py:2227-2237`。`ChatRequest` 在 `octop_harness/request.py:28-77` 定义。它不是“文字消息的包装”这么简单，而是一份**单次调用的权限与路由契约**。下表把最常弄错的字段列出来。

| 字段 | 缺省语义 | 真实影响 | 阅读源码时的提醒 |
| --- | --- | --- | --- |
| `thread_id` | `None` 时自动生成 uuid hex | 进入 `configurable.thread_id`，也是 checkpoint 的会话键与取消表键 | “自动生成”的 id 与用户明确指定的 id 有 `_auto_thread_id` 标记可区分 |
| `messages` | 字符串、OpenAI 风格 dict 列表或 LangChain `BaseMessage` 列表 | 经 `normalize_messages()` 才交给图 | 不要把 WebSocket 原始 JSON 当成已经是图消息 |
| `model` | 可选的 `"<provider>/<model_id>"` 覆盖 | 写入 `configurable.model`；模型节点内再由路由器选具体对象 | 它不等于“编译期换掉了图里的所有模型”；摘要等辅助调用有自身边界 |
| `mcp_servers` | `None` 默认**不加** MCP 工具；显式列表才启用 | 决定本次调用暴露什么外部工具 | `mcp_use_default=True` 时使用默认 MCP 列表 |
| `skills` | `None` 保留全量；`[]` 关闭全部；列表为允许项 | 由技能过滤中间件缩减注入集合 | 这是每次调用的约束，不等于永久改技能开关 |
| `conversation_mode` | `ask` / `plan` / `craft` | Ask/Plan 强制 `skills=[]` 并隐藏 MCP；通用 `configurable` 不能把它们“加回来” | 权限降级不能靠调用方后写配置覆盖 |
| `allowed_tools` | `None` 继承；`[]` 全部禁；列表是上限 | 与已有配置取交集，只缩不扩 | 与工具注册是两层概念，后续再按工具名过滤 |
| `configurable` | 额外配置 | 自动注入的若干键可被它覆盖，Ask/Plan 是例外 | `thread_id`、`model`、`skills` 等不是独立于配置的另一套真相 |
| `recursion_limit` | `None` 则不手写此键 | 交给 LangGraph 默认值；显式数字才覆盖 | 不要把默认轮数写成固定数字，源码没有在这个分支硬编码 |

`to_runnable_config()` 的合并顺序在 `octop_harness/request.py:115-160`：先塞入 `thread_id`，再按非空写入 `user`、`source`、`model`、`agent_id`，然后处理 MCP、技能、对话模式，接着 `configurable.update(self.configurable)`，最后对权限再收口。这意味着：调用方在 `configurable` 中自行塞的 `model` 或 `allowed_tools` 也会参与系统，只是 Ask/Plan 的禁用和 allowed-tools 的交集仍会在后面执行。这也是为什么“客户端请求体只留一个 user 字段”不能当作安全模型。

### 第 2 步：图在创建时已经装好工具、中间件和存储

`HarnessAgent` 构造阶段先准备工具与中间件。普通路径下，技能路径来自 `self._workspace.skill_paths(extra=config.skills_dir)`，随后送进 `_build_graph(...)`；记忆路径则先交给 DeepAgents 的记忆中间件，然后再拼接 `_build_middleware()`。记忆、压缩、技能过滤、模型路由等并不是在执行 `stream()` 时临时现造的。相关装配点见 `octop_harness/agent.py:1484-1529` 与 `:1995-2125`。这说明一类常见误区：改了一个开关若要影响图结构，必须走重编译或“中间件运行时读配置”的既定路径；不是每次聊天都给聊天请求打补丁。

图创建的核心调用是：

```python
# octop_harness/agent.py:2121-2125（结构化摘录，保留调用关系）
with _patched_summarization_factory(_capture_summarization_middleware):
    graph = deepagents.create_deep_agent(**kwargs)
if captured:
    self._summarization_mw = captured[-1]
return graph
```

紧邻其上的 `octop_harness/agent.py:2104-2119` 说明了为什么要替换工厂：DeepAgents 自己会造摘要中间件，Harness 需要捕获它并改造成读取自身配置的实例。所以你在日志里看到的摘要调用、模型上下文长度阈值，可能不是模型节点直接产生，而是这个“被包了一层”的中间件产生。不要只盯着 `system_prompt` 而不看中间件注册。

`_build_seed_model()`（`octop_harness/agent.py:2127-2144`）先用 `model_factory.get_chat_model(self._config.pick_default_model_ref())` 得到编译时种子模型，再装一个 turn-aware profile。它并不意味着整场对话从此永久只用这个模型；`ModelRouterMiddleware` 会在每次模型请求时依据当前 turn 选择并替换 `request.model`。这两层分别是“编译期必须有模型对象”与“执行期按轮选模型”。

## 模型一轮怎样留下轨迹：消息、tool_calls 与 rounds

你要观察的不是一个叫 `round++` 的变量，而是图的状态流与 checkpoint。一次工具调用通常表现为：模型输出带工具调用意图的 `AIMessage`，图执行工具节点并得到工具结果消息，再把结果并入下一轮模型输入；模型再次生成，直到它给出最终文本或触发中断/停止条件。源码中这一循环由 DeepAgents 的图与工具节点负责，Harness 的 `messages` 投影把它呈现出来。

### `messages` 流不等于“所有内部消息都直接给用户”

`octop_harness/protocols/langgraph.py:272-328` 的投影逻辑有几个重要筛选。第一，`_is_internal_model_stream` 会过滤 `lc_source == "summarization"` 产生的内部模型流（`:35-43`），否则上下文压缩时模型写的摘要可能被误播成用户可见 token。第二，普通 `tool`、`human`、`system` 消息不直接变成用户事件，但如果消息带有 `octop_tool_result` 标记，则可被投影为 `tool_result`。第三，已有管理型流式标记的消息避免重复发正文，但 usage 仍可提取。第四，`reasoning_content` 与 content 中的 thinking 块被投影成 `reasoning`，正文交给 `ThinkSplitter` 拆分；普通 `text` 与工具调用参数积木分开走。

工具调用相关字段的真相要沿两层看：在 LangChain 消息层，模型输出里有 `tool_calls`，流式块里常有 `tool_call_chunks`；到协议层，`octop_harness/protocols/langgraph.py:68-79` 定义的事件枚举只有 `tool_call_chunk`，并不存在一个名为 `tool_calls` 的对外事件。也就是说，协议层把“模型宣布准备调用工具”的增量参数发出去，随后真正的执行结果以 `tool_result` 类型抵达。把 `tool_call_chunk` 直接当作“工具已经执行成功”，是前端与上层消费的事件级误判。

`tool_call_chunk` 投影字段可见同文件 `:272-328`：含 `id`、`name`、`args`、`index`、`node` 等。`index` 很关键，因为一个 assistant 回合可以并行提出多个工具调用，增量片段必须按 index 聚合；不能收到第一段 JSON 解析不出来就当成模型坏了。`node` 是图节点来源，有助于查出是主模型、子图还是别的节点；但同名字段在不同事件上的组合并不完全一样，写 UI reducer 时必须按事件类型分支。

表下再强调 `rounds`：源码通过 `ChatRequest.recursion_limit`、LangGraph 的步数/递归计数与 checkpoint 保留执行进度，Harness 并没有向外保证一个稳定的“第几轮回答”编号字段。若你的课程项目想统计工具轮次，应从完整事件流里按 `tool_call_chunk` 聚合、等待对应 `tool_result` 与后续模型正文来重建，并注明这是观测口径，而不是 LangGraph 内部计数器的直接复制。

### `updates` 与 `values`：诊断快照不是聊天正文

`LangGraphProtocol` 接收四类流：`values`、`updates`、`messages`、`custom`，并给 `vertices` 之外的数据做归一。关键投影函数在 `octop_harness/protocols/langgraph.py:330-365`：`updates` 里若出现 `__interrupt__`，会先转成 `hitl_required` 并结束这条更新分支，不再把它当普通状态变更；节点更新中的 message 通道经 `_channel_messages()` 处理，能应对 `Overwrite`；若更新内容本身被 `_live_tool_message` 判断为可实时展示的工具消息，就发 `tool_result`，否则发 `state_update`。`values` 则成为 `state_snapshot`，`custom` 成为 `custom`。这些快照可以用来做调试时间线，但不应整包塞进对话气泡。

下面的表把“发生了什么”与“用户应看到什么”分开。类型取值以枚举原文为准，不是想象的 JSON 协议。

| 上层事件 `type` | 典型触发处 | 正常消费方式 | 常见误区 |
| --- | --- | --- | --- |
| `token` | 文本正文经 `ThinkSplitter` 后产出 | 追加到流式正文缓冲区 | 把工具参数也拼成可见回答 |
| `reasoning` | 消息 `reasoning_content`、content 的 thinking 块、splitter 分离内容 | 放折叠的思考区，或按产品策略丢弃 | 当作事实证据或把隐藏推理当用户承诺 |
| `tool_call_chunk` | 模型流中的 `tool_call_chunks` | 按 id/index 合并参数，显示“准备调用” | 一见到 name 就假定工具执行成功 |
| `tool_result` | 带专用标记的工具结果消息 / 可实时展示的工具更新 | 关联到具体调用，展示结果或摘要 | 无条件全文回灌给下一轮模型造成重复膨胀 |
| `state_update` | 非消息型节点更新 | 记录状态变更，驱动进度 UI | 把中间状态当最终回答 |
| `state_snapshot` | `values` 快照 | 调试、恢复时读取图状态 | 每次覆盖已渲染正文导致闪烁 |
| `custom` | 图的 custom 流 | 各中间件自定义进度 | 误当增量文本 |
| `usage` | 模型消息的元数据或决策保存事件 | 汇总 token/成本观测 | 把它当结算账单；可能缺字段 |
| `hitl_required` | `updates` 含 `__interrupt__` | 保存暂停信息，等用户决策后 resume | 当坏数据丢弃，导致 thread 永远停住 |

usage 的细节也值得学。`octop_harness/protocols/langgraph.py:123-159` 会把 `response_metadata` 里的 `token_usage` 或 `usage`，以及 `usage_metadata`，送给 `normalize_usage_metadata` 做兼容；`call_id` 从消息 id 或 `node:step` 回退，模型名从 `response_metadata.model_name`、`model` 或元数据的 `ls_model_name` 回退。可见它是**尽力归一**，不是各家 provider 都完整提供同一张 token 账单。第一章讲“由谁拥有哪个字段”，这里就是活生生的例子：没有字段时不要虚构零成本。

## 流式、取消、恢复：三种完全不同的“停止”

把“用户按停止”“工具要审批”“模型报错”都叫作取消，会导致状态机设计错误。源码把前两种分得很开。

### 取消：不是等下一个 chunk 再检查标志

`HarnessAgent.cancel(thread_id)` 的实质是设置该 thread 的 `asyncio.Event`（`octop_harness/agent.py:525-528`）。更关键的是 `_iter_until_cancelled(source, cancel_event)`（`:541-591`）：它不只 `async for` 后检查，而是一边创建 `next_task = it.__anext__()`，一边 `asyncio.wait` 等待 `cancel_event.wait()`；一旦事件先完成，就取消 `next_task`，再取消辅助等待任务，最后在 `finally` 尝试 `aclose()`，并有 5 秒的超时收缩。这意味着即使图的异步迭代卡在一次等待里，有同步的“取消事件”也能抢先终止消费。

代码阅读要辩证：这里的取消是**停止这次流消费并关闭异步生成器**。它不神奇地回滚已经执行的外部副作用，也不删除已经写入的文件或已发出的 HTTP 请求。`_CANCEL_DRAIN_TIMEOUT_S = 5.0` 表明清理有上限；超过上限的清理不可能被此函数保证“等待到彻底结束”。如果工具节点已经把命令交给了本机子进程，是否终止子进程由工具层另负责任，不能拿本段代码作保证。

### HITL：在流的正常终止处挂起，而非抛异常

`stream()` 的消费者见到 dict 中 `type == "hitl_required"` 时，Harness 会保存该 thread 的深拷贝配置到 `_hitl_resume_configs`（`octop_harness/agent.py:620-682`）。为何必须保存？因为恢复不是完全独立的新问题：它要回到同一张图的同一个 checkpoint 与同一个 thread，沿用当时有效的中断配置。`resume_hitl(thread_id, decisions, ...)`（`:684-737`）检查协议是否支持 `resume_stream`，取出缓存配置，重新注册取消事件并消费 `resume_stream(...)`，如果又遇到下一处人工审批则把 `paused` 标记为真，只有流正常结束且不再挂起时才清除恢复配置。

`LangGraphProtocol.resume_stream` 在 `octop_harness/protocols/langgraph.py:230-260` 的核心是构造 `Command(resume={"decisions": decisions})`，并固定合并配置中的 thread id，继续图的流。因此在 UI/网关层，审批提交的“decisions”必须对应当前暂停处请求的 decision；只在别处重新调用普通 `stream()` 假装恢复，不会让同一 checkpoint 的暂停节点继续。又因为 `_hitl_resume_configs` 在 `HarnessAgent` 实例内，若进程重启或请求被路由到另一副本，这份内存缓存就不可依赖。源码注释也明确提醒：host 必须先授权，恢复作用域属于暂停的请求而不是“最近某个 thread”。多实例下的待审批卡片持久化与真正恢复由哪一端承担，要联动第 05、07 章阅读，不能把本缓存说成跨实例持久化。

| 情形 | 标志/状态 | 谁驱动下一步 | 清理与边界 |
| --- | --- | --- | --- |
| 正常结束 | `_iter_until_cancelled` 耗尽并继续 finally | 上层收到最后事件 | `finally` 中关闭生成器；正常不留下取消事件条目 |
| 用户取消 | 该 thread 的 `cancel_event` 置位 | 上层停止接收流 | 抢占 `__anext__`，关闭生成器，最多等待 5 秒清理；不保证外部副作用回滚 |
| 命中 HITL | `hitl_required` 事件，`paused=True` | 上层展示审批并调用 `resume_hitl` | 保留 resume 配置；后续 resume 仍可再暂停；配置是进程内 |
| `resume_hitl` 正常完成且不再暂停 | `paused=False` | 消费方得到后续 token/工具事件 | 清除该 thread resume 配置；若协议无 `resume_stream` 则直接 ValueError |
| 生成器或流抛出异常 | 异常沿异步栈上抛 | 调用者处理 | `finally` 仍做 aclose / pop 事件；本层不是重试器 |

### 错误处理：先认清哪一层会抛，哪一层只清理

`HarnessAgent` 的 `_iter_until_cancelled` 在 finally 里吞的是**清理阶段**的异常，并不是吞掉正常流里的模型或工具异常。正常迭代中的 `next_task.result()` 异常会重新向调用方抛出；`call`/`stream` 外层的 logging scope 与上下文管理器负责收尾，协议层是否对 checkpoint 做了额外保护由 `_guarded_checkpoint_stream` 负责，不能凭名字想象它自动重试模型。要回答“为什么会重试、重试几次、是否 fallback provider”，必须去第 06 章读具体的聊天模型适配和 Octop 调用包装；第四章这几段函数自身没有提供通用重试策略。

另一个易错点是 `stream_events`。`octop_harness/agent.py:739-762` 通过协议的 `stream_events` 得到更面向 v3 的事件投影（messages、values、output、subgraphs 等）；它**没有**走 `iter_with_runtime_slash` 的运行时 slash 拦截。所以调试事件结构时看到的结果，与产品聊天入口可能不同。同样，调试时不要看到协议原始 event dict 就宣称“用户已经看到”。

## 与 provider 的边界：模型对象什么时候被看见

图中节点发起的不是随手写的 `requests.post`，而是通过 LangChain 聊天模型对象与模型节点交互。`ModelRouterMiddleware.awrap_model_call` 在 `octop_harness/middleware/model_router.py:59-71` 把 `request.model` 换成通过 `ChatModelFactory` 得到的实例，然后才 `await handler(request)`。选型参考 `resolve_turn_model_ref`，本文件头注释列出优先级：显式 `configurable.model`、用户自定义 `model_selector`、内置多模态选择、配置的默认模型，最后才是第一个已启用模型。摘要是另外一条流：它有 `lc_source` 内部标记并被 normal 投影屏蔽，意味着不能把“所有 provider 调用”都视为直接对应的用户 token。

对二次开发最有用的边界问题是三句：这次请求的路由键是什么（`configurable.model` 或默认规则）？当前由哪一类中间件接管了模型请求（路由、记忆回放、摘要压缩等）？我改的是编译进图的 middleware、单次可用的 configurable，还是最终厂商适配器？把这三问答出来，常常比在 `agent.py` 里加一个全局变量更可靠。更深一层的请求格式、流式 SSE 解析、工具 schema 转换、usage 和超时重试，放到第 06 章；这里只需要记住，**Harness 的循环骨架与 provider 适配是两本账**。

## 从循环骨架到可验证的调试假设

读到这里，回看一次“机器人重复调用工具”或“取消后仍出现了完整答案”，应先问是哪一类证据让你得出这个判断，而不是立刻改提示词。事件流中的 `messages` 块是某一节点输出与元数据的投影，`updates` 是节点更新，`values` 是当前图快照，它们的粒度与重复频率不同。同一份工具参数可能在流式参数块、更新快照和最终消息里各出现一次；若把这些副本相加，就会误以为工具执行了三遍。真正应核对的是工具调用标识、对应结果和实际副作用，而不是在界面看到几张卡片就断定循环次数。

第二类判断关乎“停止”的含义。取消事件抢先唤醒消费者并请求关闭异步生成器，这是本地流所有权的变化；它没有提供远端事务。一个已经返回成功结果的工具、一条已经写出的文件或一次已经提交的模型请求，都需要各自的补偿或核对逻辑。因此排查取消后的状态，至少要分开看：用户什么时刻发出取消，事件循环何时处理该信号，模型是否已生成完毕，工具是否已开始，检查点记录了哪一步。把这些时刻写在时间线上，比争论“取消有没有生效”更准确。

第三类判断是恢复是否真的回到了同一个暂停点。看到一条后续文本，不足以说明恢复走了保存的配置；应当找 `hitl_required` 之后的 `resume_hitl` 路径、正确的 thread id 和对应决策。若进程重启后恢复缓存不存在，或者调用者直接再开一次普通流，你观察到的可能是新回合，而不是原中断节点的延续。把这三个问题用于实际故障记录：我观察的是原始事件还是经过筛选的投影？停止的是消费者还是外部动作？恢复依赖的是持久检查点还是内存配置？每次只改一个假设，再由下一条有标识的事件验证，这样读循环才不会停留在流程图的复述上。
## 本章自检

<details>
<summary>1. 为什么说这个项目的 agent 循环不在 agent.py 手写 while 语句？</summary>

`HarnessAgent` 负责准备请求、装配工具与中间件、维护取消/恢复以及包装调用；图由 `_build_graph` 调用 `deepagents.create_deep_agent(**kwargs)` 获得，循环和节点调度在 LangGraph/DeepAgents 侧。引用 `octop_harness/agent.py:2104-2125`。
</details>

<details>
<summary>2. ChatRequest 里 skills=None 与 skills=[] 分别表示什么？</summary>

`None` 保留当前完整技能集，空列表表示本次调用关闭全部技能；非空列表作为允许项进一步缩小。Ask/Plan 模式会强制置为空并隐藏 MCP。见 `octop_harness/request.py:45-51` 与 `:115-160`。
</details>

<details>
<summary>3. 取消一个流式回答时，HarnessAgent 做了什么、又没保证什么？</summary>

它设置该 thread 的 cancel_event，`_iter_until_cancelled` 通过并发等待抢先取消 `__anext__`，随后尝试 aclose 并最多等 5 秒清理。它不保证已经发出的外部请求/写入/子进程被回滚或终止，也不把清理异常当作正常结果传给用户。见 `octop_harness/agent.py:525-591`。
</details>

<details>
<summary>4. 收到 tool_call_chunk 就能认为工具已调用成功吗？为什么 token 可能缺失总结文本？</summary>

不能：tool_call_chunk 是模型提出工具调用的流式参数片段，要聚合且等待 tool_result 才知执行结果。普通 messages 投影会过滤 `lc_source=summarization` 的内部模型流（`octop_harness/protocols/langgraph.py:35-43`），所以上下文压缩的摘要不会当普通回答出现。
</details>

<details>
<summary>5. HITL 恢复为什么不能只在新的一次 stream 里重发用户决定？</summary>

暂停点位于同一 thread 的图 checkpoint；需要 `resume_hitl` 用保存的调用配置、正确的 decisions 调协议的 `resume_stream`。否则新请求不会天然接上被中断的节点，且保存的恢复配置还受进程内缓存限制。见 `octop_harness/agent.py:620-737`。
</details>

## 延伸阅读

- `octop_harness/agent.py`：先读 `stream`、`_iter_until_cancelled`、`resume_hitl`，再复盘 `_build_graph` 的装配。
- `octop_harness/request.py`：把每个配置字段当作调用边界，而不是 UI 字段。
- `octop_harness/protocols/langgraph.py`：逐段读四种 stream 模式如何被投影；对照事件枚举。
- `octop_harness/middleware/model_router.py`：理解编译期 seed model 与执行期 router 的分工。
- 回到第 02 章：把这里的内部事件与 Octop 的 `MessageEvent`/流式投影对照，记录丢失的字段与补上的展示信息。
