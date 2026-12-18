# 06 模型调用：消息、工具与用量怎样穿过协议适配层

上一章看模型之外的处理顺序；这一章把镜头转向发出模型请求的那一层。你会看到运行时怎样选择并缓存模型、把统一消息交给适配器，怎样接收文本与工具调用片段，以及重试、超时和用量统计各自保证到哪一步。

> 证据口径：本章以快照内 `octop_harness` 1.0.15 的 `llm/factory.py`、`llm/http_timeout.py`、`protocols/langgraph.py`、`middleware/model_retry.py` 与 `config/__init__.py` 为主；Octop 自己的接线在 `src/octop/infra/agents/providers/harness_factory.py`。源码根为 `octop-src`，下文 `octop_harness/...` 均相对其 `.venv/Lib/site-packages/`。这里没有实际发出付费模型请求，结论来自静态阅读。

## 先把“模型调用”拆成四层

初学者看到“调用大模型”，容易直接想到一段拼接 JSON 再 `POST` 的代码。Octop 并不在 Agent 循环里手写厂商 HTTP 请求体：它把模型服务配置成若干 `ProviderConfig` 与 `ModelConfig`，由 `ChatModelFactory` 返回一个 LangChain `BaseChatModel` 实例；模型节点调用该实例时，`langchain-openai`、`langchain-anthropic` 或 Bedrock 的聊天模型实现再把消息转换成各家协议。Harness 自己的代码主要处理**选择哪个模型、装配哪些能力、修正兼容性差异以及把结果转成流事件**。

这四层的边界值得先记住：

| 层 | 在快照中的位置 | 输入与输出 | 它不负责什么 |
| --- | --- | --- | --- |
| 选型与配置 | `octop_harness/llm/factory.py`、`middleware/model_router.py` | 根据模型引用、角色绑定或回合路由给出具体模型；请求还带路由与限权设置 | 不执行工具，也不决定图的下一条边 |
| 模型对象构造 | `octop_harness/llm/factory.py:58-83`、`:246-253` | 按 provider 的 `protocol` 构造并缓存适配器实例，注入 headers、凭据提供者、超时等 | 不把 LangChain 消息逐字段手工改写成厂商 HTTP JSON |
| SDK 协议适配 | 第三方 `langchain_openai`、`langchain_anthropic`、`langchain_aws` 等 | 将统一消息、工具 schema 编成各厂商所需格式并解析返回流 | 不属于 Octop 自有源码；本章不假定其所有内部细节 |
| 流事件与用量 | `octop_harness/protocols/langgraph.py` | 从 LangChain 消息块提取文本、思考、工具参数片段、usage 等，输出 `AgentEvent` | 不重新计算模型账单，也不保证每个厂商都返回完整 usage |

这里的“统一消息”是 LangChain 的消息对象，例如 `AIMessage`、工具消息、系统消息和人类消息。工具定义由 harness 的工具层交给绑定工具后的模型对象，最终如何编码为 OpenAI 的 `tools` 或 Anthropic 的工具声明，属于适配器实现。**本篇没有逐家验证实际 wire JSON，也没有在 `factory.py` 中见到把所有工具 schema 手工改成 `function/tool_calls` 或 `tool_use` 的代码**；因此不会给出未经核对的字段样板来冒充源码事实。

## 从一轮回答到模型对象：调用路径全图

下面把这些层放回一次流式对话。模型路由器是在图运行时运行的中间件，它并不绕开图的节点调度；模型返回的 tool call 片段也不会在本章被直接执行，执行属于下一轮图和工具节点的工作。

```mermaid
flowchart TD
    A["用户消息或恢复调用"] --> B["LangGraph 模型节点与 ModelRouter"]
    B --> C["解析模型引用或角色绑定"]
    C --> D{"模型对象是否已缓存?"}
    D -- "否" --> E["按 protocol 构造 ChatOpenAI / ChatAnthropic / ChatBedrockConverse"]
    D -- "是" --> F["复用 BaseChatModel"]
    E --> F
    F --> G["SDK 组装请求并连接模型服务"]
    G --> H["流式消息块与 usage"]
    H --> I["LangGraphProtocol 投影为 AgentEvent"]
    I --> J["HarnessAgent 门面向调用方产出"]
    I --> K{"是否含 tool_call 片段?"}
    K -- "是" --> L["聚合并交给图决定是否执行工具"]
    K -- "否" --> M["文本、思考与状态事件"]
    L --> N["工具结果进入下一轮模型调用"]
    N --> C
```

图中有两个容易被忽略的回路。第一，模型每轮都可能重新经过路由，但工厂会缓存同配置的模型对象；不是每条 token 都重新构造客户端。第二，工具结果返回后往往再次请求模型；因此“模型调用次数”不等于“用户发送了几条消息”。

## 源码走读一：协议分派、缓存与热同步

`ChatModelFactory._build()` 的分派非常短，却是理解扩展面的关键：

```python
# octop_harness/llm/factory.py:246-253
def _build(self, provider: ProviderConfig, model: ModelConfig, *, max_retries: int | None = None) -> BaseChatModel:
    if provider.protocol == "openai":
        return _build_openai(provider, model, max_retries=max_retries)
    if provider.protocol == "anthropic":
        return _build_anthropic(provider, model, max_retries=max_retries)
    if provider.protocol == "bedrock":
        return _build_bedrock(provider, model, max_retries=max_retries)
    raise ValueError(f"Unsupported provider protocol: {provider.protocol!r}")
```

这里的 `openai` 是适配器协议名，不等于只允许 OpenAI 官方服务。`_build_openai()` 将 `provider.base_url` 传给 `ChatOpenAI`，所以兼容该协议的厂商可以通过配置自己的地址和密钥接入；但“配置能构造对象”与“厂商支持 Responses、流式 usage、工具搜索或 thinking 回传”是不同命题，后文的能力开关会单独约束。Anthropic 与 Bedrock 走独立分支，任一分支的异常不会在本函数中自动变成另一种协议；不认识的协议直接抛 `ValueError`。

`get_chat_model()` 的缓存与 `max_retries` 也值得读。通常缓存的键是模型引用；显式给 `max_retries` 时，键变为 `(model_ref, max_retries)`（`octop_harness/llm/factory.py:192-215`）。源码注释指出记忆抽取使用 `max_retries=0` 并自己管理重试，这样可以避免与主模型的默认重试策略互相污染。对自建系统的启示是：**重试是客户端状态的一部分，不只是请求参数**；如果缓存模型实例而不区分允许的重试次数，同一个对象可能带着不合适的策略被两条调用路径复用。

Octop 一侧用 `sync_providers_to_harness(harness_manager, providers, shared_factory)` 把数据库侧的配置热同步到共享工厂（`src/octop/infra/agents/providers/harness_factory.py:16-44`）。有共享工厂时，它先找出已经存在、但不在本次列表中的 provider id 并移除，再逐个 `add_provider()`；每个删除和添加都单独捕获异常并记日志，不会让第一个坏配置中断余下同步。该文件顶部把这层职责称为“Hot-sync DB provider configs”；但数据库行如何转换成 `octop_harness.config.ProviderConfig`、界面显示哪些可选项，属于另一段装配逻辑，本章未逐字段核对，不能把 `ProviderConfig` 的字段名直接当作数据库列名。

密钥方面，`_build_openai()` 优先接受 `provider.api_key_provider` 可调用对象。源码注释说明 OpenAI SDK 会在每次请求前解析它，所以续期后的凭据可在不重建模型对象的情况下生效。这个能力适合短期令牌；它同时也提醒开发者：**不要为了“更新 key”而打印请求对象或在日志里序列化调用参数**。凭据来自哪里、如何保存和脱敏，是第八章与存储侧需要分别审计的问题，模型工厂本身不证明整套密钥管理安全。

## 源码走读二：OpenAI 协议分支真正决定的东西

`_build_openai()` 从第 286 行开始。最核心的构造参数不是“提示词”，而是端点、凭据、流式用量与 API 模式：

```python
# octop_harness/llm/factory.py:296-317（节选）
kwargs: dict[str, Any] = {
    "model": model.id,
    "base_url": provider.base_url,
    "api_key": provider.api_key,
    "stream_usage": provider.stream_usage,
}
if max_retries is not None:
    kwargs["max_retries"] = max_retries
if provider.api_key_provider is not None:
    kwargs["api_key"] = provider.api_key_provider
stateless = provider.stateless_responses
use_responses_api = stateless or model.api_mode == "responses"
if model.native_tool_search and not use_responses_api:
    raise ValueError("OpenAI native_tool_search requires api_mode='responses'")
kwargs["use_responses_api"] = use_responses_api
if use_responses_api:
    kwargs["output_version"] = "responses/v1"
```

`stream_usage` 被显式传入，源码注释解释了原因：`langchain-openai` 通常只为官方 OpenAI 端点默认开启流式用量；使用自定义 `base_url` 时它保持关闭，流的 `AIMessage` 就不会带 `usage_metadata`（同文件第 300 至 303 行）。所以同是“OpenAI 兼容”，能不能在最后一个 chunk 收到可核算的 token 用量，要靠端点实际支持。业务侧看到 `usage` 缺失时，应把它当成能力或响应缺口，而不是推导为零消耗。

`api_mode="responses"` 与 `stateless_responses` 的关系也要读懂。前者选择 Responses 风格的适配路径；后者在满足时强制启用该路径，并设置 `store=False`、`streaming=True`、`use_previous_response_id=False`、`include=["reasoning.encrypted_content"]`（`octop_harness/llm/factory.py:318-328`）。源码注释的意思是：无状态端点不保存响应状态，客户端发送完整对话记录，包括加密 reasoning，不依赖 `previous_response_id`。这并不等于 Octop 的“持久化会话”也消失；图 checkpoint、消息保存与模型服务端是否保存响应是不同层面。

同样的分支还决定：`native_tool_search` 只有走 Responses 才允许，否则在构造时就报错；`api_fallback="chat_completions"` 且**不是** stateless 时会预先构造一个 Chat Completions 回退实例（同文件第 346 至 355 行）。无状态模式不享受这个回退。回退只在特定“Responses API 不可用”错误上触发，条件见 `:407-432`：例如状态码 404、405、501，或 400 响应文本命中明确的 markers。它不是“所有错误都换协议再试”的万能开关，也不应该被扩展成那样，因为认证失败、参数错误和限流需要不同恢复策略。

Factory 末尾还注入 `model.input` 支持的内容类型、模型输出 token 等上限和兼容参数，再返回实例（`octop_harness/llm/factory.py:358-367`，`:979-1017`）。这些细节告诉我们的原则是：**模型元数据会改变请求能力和失败点**，不应只保存一个 model 名字。不过，本篇没有逐项验证各模型 profile 的取值，也不以注释中的示例当所有厂商的默认能力。

## 选型：模型引用如何变成这一次调用的具体对象

在讨论字段解析前，先回答“到底调用谁”。工厂把一个可命名的引用解析成 `provider_id/model_id`：`resolve_ref()` 收到显式带斜杠的引用就直接使用；收到 `auto` 时调用 `resolve_for_turn()`，把消息、`configurable` 等交给回合选型；收到不带斜杠的角色名时先查 `agent_config.role_bindings`，找不到再退到默认模型；空字符串、无角色绑定又无配置等情形明确报错（`octop_harness/llm/factory.py:100-127`）。因此，同一个 Agent 可以配置默认模型，也可以让某次调用或某个角色选择别的模型；不能把图上初始编制的那个模型理解为整个生命周期永不更换。回合选型的具体优先级由 `resolve_turn_model_ref()` 统一定义，本篇未逐条复核它的全部分支，所以只讲工厂如何调用它，不在这里杜撰“消息总是压过请求配置”之类的排序。

真正负责运行期切换的是 `ModelRouterMiddleware`。它的同步与异步包装方法只在调用 `handler` 前把 `request.model` 换成选出的对象（`octop_harness/middleware/model_router.py:51-71`）；`_select_ref()` 从请求里取运行时可配置项和消息，调用 `resolve_turn_model_ref()`，并在得到引用后写回 `configurable["model"]`，供抽取等后续步骤在主模型信息缺失时参考（同文件 `:73-92`）。这一步不会无条件覆盖所有配置：源码只改了 `request.model`，并与上一节工厂中的解析规则组合。对初学者来说，最稳妥的读法是把它当成“模型节点每执行一次，先做一次轻量选择”，而不是“用户发一条消息时固定一次模型”。

为什么需要按调用选型？考虑同一 Agent 既处理纯文本，也处理图片。模型路由可以让某轮使用支持视觉的模型，而文本轮仍用更便宜或更适切的默认模型；两种选择的凭证、端点和能力开关仍由各自 provider 配置决定。这里只说明代码给这种用法留了入口，并未宣称 Octop 默认一定替用户调用多模态模型，也未验证某具体部署启用了哪条规则。类似地，角色绑定是给后台任务、辅助调用提供命名的能力位，不等于主会话可以任意切到任何模型。

选型成功后，工厂还要验证目标：`get_chat_model()` 按斜杠拆出 provider 与 model id，查不到 provider，或 model 不存在、未启用，都抛 `ValueError`；校验通过才构造并缓存（`octop_harness/llm/factory.py:206-215`）。这告诉我们，不要把“模型在列表里”与“本 Agent 此刻可用”混为一谈：provider 配置是否已同步给共享工厂、目标模型是否 enabled，都会影响最终结果。DEBUG 或单元测试应先断言选中的引用与构造结果，而不是只在 UI 上看到模型名称正常就结束。

一个真实系统还应记录每次调用最终用了哪个引用。否则当多模态路由、角色绑定与自动选型叠加后，用户仅凭“刚才好像回答了”无法知道走的是哪条线路，更难比较延迟与费用。快照在路由后把选中引用写回运行时配置，读者可以把这点与第八章可观测性要求相连：记录模型引用与调用关联标识，但不要把密钥和完整提示词一并写入普通运行日志。

## 工具 schema、tool_calls 与流式参数片段

一轮“模型提出了工具调用”实际有三步。第一步是模型侧根据本轮可用工具定义选择调用，并用统一消息中的 tool call 内容表达。第二步是流式事件把这个调用拆成若干 `tool_call_chunk`；投影代码在 `octop_harness/protocols/langgraph.py:272-328` 从 LangChain 消息的 `tool_call_chunks` 提取 id、名称、参数片段、索引与节点，发出事件。第三步才是图或工具执行器聚合参数、运行工具，将结果作为一个工具消息送回模型。

| 观测量 | 代表什么 | 不能推出什么 |
| --- | --- | --- |
| 流中的名称与参数片段 | 模型正在提出某工具、某组参数 | 参数已完整、schema 已校验、工具已执行或已成功 |
| 聚合后的 tool call | 模型给出的一个候选动作 | 一定会被允许执行；HITL 或工具层仍可拦截 |
| `tool_result` 事件或工具消息 | 运行时获得某工具返回并投影成结果 | 外部副作用一定可回滚；异常文本也可能只是被包装的结果 |
| usage 里的 token 数 | 该模型响应所报告的使用规模 | 按当前价目计算出的金额；缓存、推理与不同计费项口径可不同 |

需要保留一个边界：本章读到的工厂代码负责准备模型对象和兼容性补丁，具体“把 Pydantic 参数 schema 编为各协议工具声明”的转换主要在 LangChain 适配器及其模型绑定流程里。是否有某个工具在 Octop 部署里真正暴露，还受第 05 章的 allowed tools、MCP 与回合模式等约束；仅看到技能说明或本文这类抽象描述，不能证明某工具可被调用。

流式 chunk 的增量字段也不保证每次都填同样内容。协议把它统一为 `tool_call_chunk`，调用方仍要按 id 与索引聚合，而不能把每个片段当作独立调用；尚未收到工具执行事件时，UI 应显示“提出或准备调用”，而不是“执行成功”。这正是第二章的流式投影在模型事实之上增加展示语义时必须守住的边界。

## 流式解析、用量与错误：三个容易混在一起的终点

LangGraph 的图输出和模型 SDK 的 chunk 不是同一层。`LangGraphProtocol` 订阅图的 `values`、`updates`、`messages`、`custom` 四类流，把消息块、状态更新与自定义数据分开投影（`octop_harness/protocols/langgraph.py:204-228`、`:354-365`）。这意味着即使某个厂商只返回模型流，调用方看到的也可能还有节点更新、工具结果、HITL 请求和最终快照；不要把 `token` 的最后一帧当作整轮运行的结束。

用量事件有一个值得单独说明的合并过程。`octop_harness/protocols/langgraph.py:123-159` 会合并 `response_metadata.token_usage` 或 `usage`，以及 `usage_metadata` 再传给规范化函数；同时从消息元数据寻找模型名，`call_id` 在缺失时使用 `msg.id` 或由节点与序号拼成的回退值。投影是**尽量保留可用信息**，不是向模型确认账单。若某个响应没有 usage，流没有对应事件；若适配器需要以最终 chunk 才给出 usage，消费方也不能只读第一帧。`stream_usage` 的开关决定了是否主动要求这类信息，但服务端是否遵循仍取决于端点实现。成本核算必须在宿主之外用真实价目和口径另做，不能凭本类字段杜撰公式。

接下来把超时、重试与取消放在一起对比。它们都能让调用“没有正常得到完整回答”，却不是同一机制：

| 机制 | 快照中的规则 | 状态与限制 |
| --- | --- | --- |
| HTTP 超时 | `octop_harness/llm/http_timeout.py:48-52`：`LLM_HTTP_TIMEOUT = LLMTimeout(connect=5.0, read=600.0, write=600.0, pool=600.0)` | 连接与读取等分项预算；不是“60 秒没首字就一定失败”的产品承诺 |
| OpenAI 分支传参 | `octop_harness/llm/factory.py:337-341` 将上述 timeout 传给 SDK | 自定义 HTTP 客户端若不传，SDK 可能忽略其超时；注释特意解释这点 |
| Anthropic 与 Bedrock | 同文件 `:1031-1054` 将读取超时设为 `LLM_HTTP_TIMEOUT.read`；`:1063-1084` 给 botocore 配 connect、read 与可选 retries | 三者装配方式不完全相同，不能假设 SDK 默认重试行为一致 |
| Harness 中间件重试 | `octop_harness/config/__init__.py:750-753`：启用，最大重试 2，初始延迟 1 秒，最大延迟 60 秒；`octop_harness/agent.py:1772-1780` 以 `on_failure="error"` 装入 | 是否对某异常重试由底层中间件规则决定；本篇未逐类核对所有异常 |
| 取消 | `octop_harness/agent.py:525-591`：给该 thread 设置取消事件，抢先取消正在等待的流迭代并尝试关闭 | 不是超时，也不是回滚；已经发往模型服务的请求和产生的计费不保证被撤回 |
| 重试耗尽 | `octop_harness/middleware/model_retry.py:9-20` 表明外层显式请求 `continue` 才可能得到合成的失败回复；HarnessAgent 自己用 error，不把合成文本冒充正常回答 | 重试次数增加意味着墙钟时间可能成倍；10 分钟读预算、5 秒连接预算与重试延迟应一起估算 |

用一句话区分：**超时是对一次等待的限制，重试是在失败后增加尝试，取消是调用方改变这一轮的意愿。** 三者叠加后的最坏时长没有简单常数上界；设计超时告警和额度时必须假设它们会累乘，而不是仅看 `LLM_HTTP_TIMEOUT` 的一个数字。另一个细节是 SDK 层可能也有重试；快照只在调用方显式给 `max_retries` 时把它传入各 builder，因此不要在文档里写“默认总共恰好请求 N 次”，除非已验证对应 SDK 版本和传入值。

`ModelRetryMiddleware` 子类还在显式合成的失败回复上标记 `response_metadata["octop_runtime_error"] = True`。这不是装饰性字段，而是为外部调用者保留来源：正常模型也可能说出“调用失败”这类文字，但这条 provenance 表示回复由重试耗尽路径合成。宿主在展示时应提醒失败，不应把它当成有效答案继续写入知识或触发高影响动作。HarnessAgent 使用 `on_failure="error"` 时，错误恢复与合成回复是两种可配置行为，不能混为一谈。

## 对 Self 的借鉴：复制边界，而不是复制补丁堆

第一，保留一个明确的模型工厂接口和协议分派点。上层只表达“这一轮需要哪种模型能力”，由适配器把消息和工具声明换成厂商格式；这样替换模型供应商不必改会话状态机或 UI。第二，把可选能力当作构造期与运行期都可见的约束：没有 Responses 就不要宣称支持原生工具搜索；自定义端点不返回 usage 时界面就允许空值。第三，重试、超时、取消分别建模，并让日志保留模型引用、调用关联 id、是否回退协议、重试次数与结果，而非只记最终文本。

不宜照搬的是为兼容差异积累的每个厂商补丁。快照里确有 reasoning 回传、Responses 回退、输入内容类型过滤等专门逻辑；这些补丁依赖 SDK 版本和真实端点行为，升级后可能失效或重复。Self 若用自己的模型客户端，应先写契约测试：同一统一消息经过适配器是否保留所需字段、流中 usage 是否出现、工具调用片段能否正确聚合、回退是否只在预期错误发生。没有这些测试，只复制几十行 `kwargs` 很容易得到“看起来支持”却实际缺字段的调用层。

最后可算一个学习练习但不发送请求：选一条已知模型响应样例，逐字段追踪它从 SDK 消息到 `AgentEvent` 的路径，记录哪些信息被保留、哪些被丢弃、usage 何时缺失。若发现某厂商字段没有投影，不要直接修改厂牌公共层；先判断应该在 provider 兼容层、统一消息层还是 UI 投影层恢复，这与第 04 章“谁遍历图，谁只转播”的分层原则相同。

## 本章自检

<details>
<summary>1. 设置了 base_url 就能使用所有 OpenAI 特性吗？源码在哪个构造点约束能力？</summary>

不能。`_build_openai()` 可把 base_url 传给 ChatOpenAI，但 `native_tool_search` 要求走 Responses，否则在 `octop_harness/llm/factory.py:311-315` 构造时报 ValueError；`stream_usage` 也由 provider 设置显式传入，兼容厂商不一定支持。协议兼容只是入口，能力仍需逐项确认。
</details>

<details>
<summary>2. 收到最后一个 token 或 usage 后，为什么还不能说整轮运行结束？</summary>

模型流只是 LangGraph 四类输出之一。消息之后可能还有节点更新、工具结果、下一次模型请求、HITL 请求和最终状态快照；见 `octop_harness/protocols/langgraph.py:204-228` 及更新投影。用量事件是模型响应元数据，不是图的生命周期终止信号。
</details>

<details>
<summary>3. 有 tool_call_chunk 就表示工具执行成功了吗？聚合前应保留哪些关联信息？</summary>

不表示。片段只是模型正在提出调用；应保留 id、名称、参数片段、索引与 node，聚合完整参数后再看是否得到 tool_result。权限拦截、schema 失败或 HITL 暂停都可能在执行前发生，见 `octop_harness/protocols/langgraph.py:272-328`。
</details>

<details>
<summary>4. LLM_HTTP_TIMEOUT 的 600 秒是否是一轮对话的硬上限？重试和取消为什么改变答案？</summary>

不是。它是 HTTP 客户端的分项超时配置（connect 5 秒、read/write/pool 各 600 秒，见 `octop_harness/llm/http_timeout.py:48-52`），不是整个 Agent 回合的墙钟上限。SDK 和 Harness 中间件的重试可能累加尝试时间；取消是另一个事件，只抢先取消本地流迭代，不保证远端停止。
</details>

<details>
<summary>5. Harness 的 ModelRetryMiddleware 为什么给失败消息加 octop_runtime_error？对产品有什么启示？</summary>

外部调用者若显式选择 continue，重试中间件可能合成一条 AIMessage；标记让宿主识别这不是正常模型回答。HarnessAgent 自身使用 on_failure="error"，不走这种合成。产品对合成错误应提示与阻断后续自动动作，且不能把它当成可引用的知识事实，见 `octop_harness/middleware/model_retry.py:9-20`。
</details>

## 延伸阅读

- `octop-src/.venv/Lib/site-packages/octop_harness/llm/factory.py`：模型工厂源码，从 `get_chat_model()`、`_build_openai()` 和 fallback 判定开始，再读 reasoning-aware 子类；不必先记所有兼容分支。
- `octop-src/.venv/Lib/site-packages/octop_harness/llm/http_timeout.py` 与 `octop-src/.venv/Lib/site-packages/octop_harness/middleware/model_retry.py`：超时策略与重试中间件都很短，对照读能分清等待预算、重试尝试与失败回复的 provenance。
- `octop-src/.venv/Lib/site-packages/octop_harness/protocols/langgraph.py`：LangGraph 事件投影，重点看消息投影、`tool_call_chunk` 与 usage 元数据。
- `octop-src/src/octop/infra/agents/providers/harness_factory.py`：Octop 的 provider 热同步，把“配置怎样进入共享工厂”与“工厂如何构造客户端”分开理解。
- 回到[第 04 章](04-agent-harness.md)看模型节点如何嵌在图里，再看[第 02 章](02-request-flow.md)中只有本层事件怎样成为用户可见的流。
