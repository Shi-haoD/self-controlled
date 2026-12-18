# 模型调用：从模型工厂到流式回执

同一份模型配置怎样变成真实请求？工具调用、用量与超时又由哪一层负责？本章从模型工厂出发，拆开协议适配、流式回执与失败重试，划清一次模型调用和整个任务成败之间的边界。

## 先分清四件事

初学模型调用，常见的混淆是把“模型回了字”“模型调了工具”“上游收了钱”“这次 run 成功”当成同一件事。DeerFlow 把它们拆在不同对象里：模型回执描述一次请求的结果，Agent 图决定下一步执行什么，Run 记录描述整个任务，SSE 只是把这些变化送到客户端。模型适配器不知道线程是否存在，统计层也不能仅凭流里出现了几个字就宣布任务完成。

| 层次 | 主要输入 | 主要输出 | 不负责什么 |
| --- | --- | --- | --- |
| 模型工厂 | 配置档、请求的思考开关与强度、调用方覆盖 | 一个可调用的聊天模型实例 | 不执行任务，不判断工具是否可授权 |
| 模型适配器 | 标准化后的消息、工具声明、采样参数 | 文本、推理内容、tool calls、usage | 不执行工具，不决定整个 run 的成败 |
| LLM 错误处理中间件 | 每次模型调用及其异常 | 成功的回执，或带失败标记的普通 AIMessage | 不替调用方静默换一个模型，不把取消当网络错误 |
| Agent 运行时 | 模型回执、工具结果、线程状态 | 状态转移、工具调用、持久事件与终态 | 不是每个 SSE 帧的权威业务状态 |

下图只表示调用关系，不表示真实时间顺序中的全部并发：

~~~mermaid
flowchart TD
  A["请求参数：模型名、thinking、effort"] --> B["create_chat_model()"]
  B --> C["解析后的 BaseChatModel 实例"]
  C --> D["Lead Agent 图：模型节点与工具节点"]
  D --> E["LLMErrorHandlingMiddleware"]
  E --> F["模型适配器：序列化请求、解析响应"]
  F --> G["上游模型 API"]
  G --> F
  F --> E
  E --> D
  D -->|"工具结果写回消息"| E
  D --> H["ThreadState：消息、工具调用、用量元数据"]
~~~

这里有两条经常被混在一起的路径：一条是模型回执经中间件返回 Agent 图，另一条是运行层把图产生的状态和流项目投影给客户端。第 5 章讨论后一条；本章只追到模型回执如何产生、如何被解释、失败后由谁决定下一步。

## 唯一构造入口：配置不是原样转发

Lead、子智能体、标题生成、摘要和网关探测都应走同一个工厂。这不是代码洁癖，而是能力校验、凭据读取、请求限速必须只有一处入口，否则两个调用者可能对同一模型给出互相矛盾的请求。入口是 backend/packages/harness/deerflow/models/factory.py:618 的 create_chat_model；下面引用它的开头，行号与源码一致：

~~~python
    config = app_config or get_app_config()
    if name is None:
        name = config.models[0].name
    model_config = config.get_model_config(name)
    if model_config is None:
        raise ValueError(f"Model {name} not found in config") from None
    model_class = resolve_class(model_config.use, BaseChatModel)
    if model_config.use == "langchain_openai:ChatOpenAI" and model_class is ChatOpenAI:
        model_class = GuardedChatOpenAI
    if model_config.use == "langchain_deepseek:ChatDeepSeek":
        from langchain_deepseek import ChatDeepSeek

        from deerflow.models.patched_deepseek import GuardedChatDeepSeek

        if model_class is ChatDeepSeek:
            model_class = GuardedChatDeepSeek
~~~

这段（factory.py:646-661）完成三件事。第一，没传模型名时用配置列表第一项；传了不存在的名字则在工厂阶段报错，但 Lead 自己的解析层还有更早的一条回退规则，后文会单列。第二，use 字段指向要实例化的类，配置决定适配器；对恰好是官方 ChatOpenAI 的类，替换为带额外保护的子类。第三，工厂之后的参数处理并不是“把配置对象整个交给 SDK”。

工厂先执行 model_config.model_dump(exclude_none=True, exclude=set(_MODEL_METADATA_FIELDS))（factory.py:662）。_MODEL_METADATA_FIELDS 中包括 use、name、display_name、aliases、description、supports_thinking、supports_reasoning_effort、reasoning、when_thinking_enabled、when_thinking_disabled、thinking、supports_vision、context_window、pricing、request_admission（factory.py:22-47）。这些字段要么是编辑器展示信息，要么是 DeerFlow 自己解释的约定。把 pricing 或 aliases 直接发给 OpenAI 兼容服务器，轻则被拒，重则被收进未知 kwargs 而改变行为。唯一例外是旧式的 reasoning 布尔值或字符串：它们历史上就是 provider 参数，需要保留转发，不能和新的约定混为一谈（factory.py:663-669）。

合并顺序也值得记住。配置非空字段先成为默认值；调用方的 model_overrides 只更新非 None 项；工厂随后执行思考、推理与兼容性变换；显式传入的非 None kwargs 再覆盖；最终才实例化（factory.py:676-739、802-818）。所以“配置文件写了一个参数，为什么没出现在请求里”要先看它是否被识别为 DeerFlow 元数据、是否被后面的兼容规则移除，而不是先怀疑网络。

### 思考能力：请求被接受不等于原样尊重

配置中可能有两种表达。新式是 ReasoningCapabilities 约定，旧式是 supports_thinking、supports_reasoning_effort 等布尔元数据。resolve_reasoning_contract 只有遇到真正的 ReasoningCapabilities 才采用约定，否则退回布尔语义并按 legacy 处理（models/reasoning.py:105-139）。

| 阶段 | 源码行为 | 对使用者意味着什么 |
| --- | --- | --- |
| 读取能力 | unsupported、optional 或 required；声明了 effort 则得到严格取值表、别名与默认值 | 能不能思考、允许哪些 effort 由配置声明，不由模型名字猜 |
| 解释请求 | unsupported 却要求思考会记调整；required 却想关闭时，按 on_disable_request 拒绝或强制开启 | 界面上的开关是愿望，工厂可能纠正或明确报错 |
| 解释 effort | 没声明能力会丢弃；严格取值表接受值或别名，无效值退回默认并记录 adjustment | 不能假定传了 high 就一定会发给供应商 |
| 写入请求 | 声明 reasoning.effort.path 时只走该路径；旧式路径仍兼容 | 同一个设置不能同时有两个序列化字段，以免互相打架 |

这些判断集中在 resolve_reasoning_request（models/reasoning.py:142-187）和工厂中 _apply_contract_thinking_settings、_apply_legacy_thinking_settings 两分支。一个很实际的调试教训是：模型网关报 400 不一定是工具 schema 错；先检查是否请求了 profile 不支持的 thinking，或配置里残留了旧式 effort 字段。能力声明属于模型档案，不能从名字里含 reasoner 就推断出来。

### 构造前后的小动作

工厂还有几处体现“约定在构造前归一”。它把 OpenAI 兼容的 api_base 归一为 base_url，再应用该客户端需要的默认值；对 OpenAI 兼容流式响应，如果没有配置 stream_chunk_timeout，会补 240 秒默认值。源码注释解释：langchain-openai 的 120 秒默认值对首块可能要等 90 到 150 秒的推理模型过于急躁，而该值可逐模型覆盖（factory.py:402-447）。对非 OpenAI 兼容客户端，则会删掉这个参数，避免被转进 model_kwargs 后在请求时被拒。具体实现以 _apply_stream_chunk_timeout_default（factory.py:413-447）为准。

context_window 被翻译成实例 profile 中的 max_input_tokens，并且在构造后与 SDK 推断出的 profile 合并，而不是把只有这一项的 profile 整个塞进构造器（factory.py:777-784、820-828）。这样压缩触发能读到输入窗口，工具调用等能力又不会被覆盖。若调用方已提供 profile，工厂不抢着改。request_admission 则在构造前换成共享的 rate_limiter，并拒绝同时指定自定义限速器；开启时会把 SDK 侧 max_retries 清成零，原因在后文的重试层解释（factory.py:786-796）。

## 从工具声明到模型回执

工厂返回模型实例后，Lead 把它、工具和中间件交给 create_agent（backend/packages/harness/deerflow/agents/lead_agent/agent.py:1568-1575）。模型适配器看到的是提供方格式的工具声明；模型返回的工具调用是数据，不是已经获准执行的动作。工具权限、审批、沙箱检查在图的工具路径上完成，下一章讨论文件边界时还会再遇到。

“工具绑定”在不同适配器里不是同一段代码。以 Codex 适配器为例，bind_tools 将格式化后的工具包装成 RunnableBinding，generate 的同步和异步路径把 tools 与 tool_choice 传进请求（models/openai_codex_provider.py:542-565）。它的 _parse_response 遍历 Responses API 的 output items，把 reasoning 摘要、最终文本和 function_call 分别映射到 AIMessage 的推理内容、content、tool_calls；解析失败或参数非法的调用则进入 invalid_tool_calls，而不是伪装成合法调用（同文件 :478-540）。因此排障时要分辨“根本没有调用”“参数 JSON 坏了”“工具已执行但返回失败”三种情形，不能只看一段最终文字。

OpenAI 兼容适配器更常见的坑是 HTTP 层的成功不等于语义上的成功。GuardedChatOpenAI 混入的 OpenAIEmptyChoicesMixin 会在 choices 是空列表时抛出类型化的 EmptyModelResponseError，而不是让 LangChain 去索引第零项；另有两个 mixin 跟踪流中是否见过工具调用以及是否出现结束标志（models/openai_response.py:15-48）。若看到了 tool_call_chunks，却到流结束还没看到 Chat Completions 的 finish_reason 或 Responses 的终态 status，它会补发一个带 stream_truncated 元数据的 AIMessageChunk（同文件 :45-48、65-79）。原因写在源码注释里：被断开的工具参数增量可能合并成看似完整的 JSON，后续层只有靠这个标记才能把截断调用与真正完成的调用分开（同文件 :51-62）。不要把它理解成“补全了参数”——补的是失败证据，不是内容。

不同协议还会藏着自己的细节。Codex 从 Responses usage 映射 LangChain usage_metadata，并在结果里保留总 token 使用情况（openai_codex_provider.py:79、478-540）。Claude 适配器遇到缓存标记与 thinking 块时有自己的顺序和拷贝规则；已有标记不能原地写到共享的请求字典里，否则可能随 checkpoint 留到下一轮。这些不是可随意省略的兼容层，而是模型调用结果能安全进入图状态的一部分。

## 流式输出、工具参数与用量

流式是模型适配器的交付方式，不是 SSE 的同义词。适配器消费上游的协议帧，输出 LangChain 的增量；worker 的 astream 再把图事件翻译为 values、messages 或 custom 模式。到 Gateway 变成 SSE 之前，还要经过流事件桥接与序列化，这部分已在第 5 章走过。读本章只需记住：上游流结束、适配器产出完整回执、图节点完成、run 终态是四个不同事实。

| 观察对象 | 典型含义 | 不能据此断言 |
| --- | --- | --- |
| HTTP 200 且 choices 非空 | 上游按协议返回了一个模型结果 | 工具调用一定合理，run 一定成功 |
| tool_call_chunks 增量 | 工具参数正在流式拼接 | 参数已经完整，可以执行 |
| 无终止标记却有调用增量 | 流可能被代理或连接中断 | 可以把已有拼接结果当真调用 |
| usage_metadata 的末块快照 | 供应商报告该次调用的输入输出计数 | 整个线程只花了这么多，账单必等于此数 |
| 模型流迭代结束 | 该适配器不再产出增量 | 运行层已经提交终态或已送达所有浏览器 |

用量尤其容易讲错。LangChain 的 usage_metadata 通常给出输入、输出和总计，输入明细中可能有缓存读取计数。对 DeepSeek 原生字段的兼容说明见 backend/docs/CONFIGURATION.md:53-67：当标准 prompt_tokens_details.cached_tokens 缺失或为 null 时，适配器把原生 prompt_cache_hit_tokens 保留为 input_token_details.cache_read；显式标准计数包括零优先。缓存 token 是输入 token 的子集，不能再加进输入总和中。这份文档还提醒，这些是供应商汇报的估算，不是 DeerFlow 直接测到的真金白银。

流式计数的形态也不统一。vLLM 适配器有一个可选的 cumulative_stream_usage 开关；开启后，上游每个 chunk 给的是累计用量快照，不是本次增量。VllmChatModel._usage_delta 用每个 completion_id 保存上一次快照，减法得到当前 delta；到终态删除快照，并限制缓存大小和空闲清理（models/vllm_provider.py:231-253）。如果没有这步，同一批 token 会在多个增量块中被重复相加。解析出用量之后，它还要经过运行层按调用去重和汇总；单看某条进度帧的累计值，不能直接当作线程总账。关于 run 级聚合以第 5 章的运行事件口径为准。

异常回执也要按结构读。供应商返回空 choices 已是错误；返回了文字但 usage 为空或缺失，并不在源码的保护规则中因此丢弃正确文本。这也解释为什么“usage 字段为 null”与“没有答案”不能划等号。但记录缺失应在统计里可见，不能默默填零后宣称计费准确。

## 超时、限速与重试：每层只做自己那一件事

模型调用的时间不是一个 timeout。排队、连接、首块等待、块间停顿、整个 provider 响应和外围 run 的期限彼此独立。读源码时若只记住一个数字，就很容易把限速等待误改成请求超时，或在中间件里重复上游 SDK 的重试。

| 控制 | 源码依据 | 作用边界 |
| --- | --- | --- |
| request_admission.max_wait_seconds | models/request_admission.py:86-110；backend/docs/CONFIGURATION.md:69-128 | 只等本地准入，不含拿 permit 后的模型响应时间 |
| stream_chunk_timeout | models/factory.py:402-447 | OpenAI 兼容适配器的无新块预算，默认 240 秒，不是整次 run 总时限 |
| Codex HTTP 客户端 | models/openai_codex_provider.py:388-425 | 适配器自有的请求与重试实现；异步路径取消时关闭 HTTP 流，不使用后台线程假装取消 |
| MindIE 分段 timeout | models/mindie_provider.py:326-338 | 默认 connect 30 秒、read 900 秒、write 60 秒、pool 30 秒，经规范化的 timeout 参数传入 |
| 外围 run 的等待期限 | runtime 与 Gateway 的 run 控制 | 排队与调用会一起消耗这次 run 的时间预算，最终由运行状态机裁决 |

其中最容易忽略的是限速。RequestAdmission 是进程内按模型名或共享 group 复用的 FIFO 节拍器，不是分布式配额服务。其核心是用一个锁决定“现在放行”或“排到队尾”。下面节选两个方法（models/request_admission.py:32-55）：

~~~python
    def _try(self, ticket: object) -> bool:
        with self._lock:
            now = monotonic()
            if self._waiters and self._waiters[0] is not ticket:
                return False
            if now < self._next:
                return False
            self._next = now + self._interval
            return True

    def _try_or_enqueue(self, *, blocking: bool) -> tuple[bool, object | None]:
        """Atomically admit immediately or join the FIFO before newcomers can pass."""
        with self._lock:
            now = monotonic()
            if not self._waiters and now >= self._next:
                self._next = now + self._interval
                return True, None
            if not blocking:
                return False, None
            if len(self._waiters) >= self.config.max_queue_size:
                raise AdmissionError("LLM admission queue is full; reduce workload or increase queue capacity.")
            ticket = object()
            self._waiters.append(ticket)
            return False, ticket
~~~

同一把锁让“有空位就立即通过”和“没空位就加入队列”成为一个原子决定，所以后来者不可能每次都在空隙里抢跑到等待者前面。_delay 把单次睡眠上限压到 50 毫秒（同文件 :69-78），这是等待轮询的上界，不是强制每个请求之间隔 50 毫秒；临近下一次放行或截止时会缩短。同步和异步 acquire 都在 finally 移除自己的 ticket，取消和超时不占用本可放行的节拍。

但进程内限速不等于整体限流。文档明确指出，多 worker 或多副本各自有一份预算，运维要拆分额度；它不统计 TPM，也不是分布式 quota。llm_call.max_concurrent_calls 是另一个独立的并发槽：一次获准的模型调用占槽，等待准入也占槽，退避睡眠不占槽。代码位置见 agents/middlewares/llm_error_handling_middleware.py:615-662 的 _bounded_model_call。因此同时打开进程并发和共享租户的 RPM 时，不能用其中一项替代另一项。

### 重试的责任层

若给模型开启 request_admission，工厂会把 SDK 暴露的 max_retries 置零；Claude 和 Codex 适配器也会把自身 retry_max_attempts 降为一，并在原配置更大时打日志（factory.py:786-796、models/claude_provider.py:92-98）。这样每次真正的新请求都重新经过中间件的准入与共享节奏，而不是 SDK 在暗处连打好几次。反之，没有 paced 的自定义 provider 可能只经过自己适配器的重试，不能保证自动获得这层行为。

LLMErrorHandlingMiddleware 位于 Agent 的模型调用外层，其默认重试次数为三次尝试、基础退避与上限退避由配置覆盖，并且有进程级并发限制和熔断器（llm_error_handling_middleware.py:390-419、478-555）。下面不是按异常文字猜，而是看结构化类型、状态码与错误码的节选：

~~~python
        if _is_context_overflow(exc, status=status, code=code):
            return False, "context_overflow"
        if status in {401, 403}:
            return False, "auth"
        # Exact provider codes refine a rate-limit response, never override a
        # contradictory HTTP status. Prose is retained as diagnostic data only.
        if status in {None, 429}:
            if code in {"insufficient_quota", "quota_exceeded", "billing_hard_limit_reached"}:
                return False, "quota"
            if code == "limit_burst_rate":
                return True, "burst_rate"
            if code in {"rate_limit_exceeded", "rate_limit_error"}:
                return True, "transient"
        if status is None:
            status = _extract_in_band_status(exc)
        if status is not None:
            return (True, "transient") if status in _RETRIABLE_STATUS_CODES or 500 <= status <= 599 else (False, "generic")
~~~

以上节选自 _classify_error（同文件 :584-607）。关键的分类结果可整理为下表；这比背固定错误文案牢靠，因为供应商可能换措辞，但类型和协议字段相对稳定。

| 情形 | 是否盲目重发 | 源码中的特别处理 |
| --- | --- | --- |
| AdmissionError，本地队列满或等超时 | 否 | 请求还没发出，重试只会继续挤本地队列 |
| context_overflow | 否，改走裁剪重试 | 按预算缩短出站请求，只做一次 overflow trim；即使配置只允许一次尝试也保留这条路径（:885-904、941-951） |
| 401、403，或者额度耗尽类错误码 | 否 | 认证与配额不会因快速重试而恢复；不能把任意工具结果里的 JSON 当认证失败 |
| 一般 5xx、超时、连接与协议错误 | 在剩余预算内 | 经过退避；取消是 CancelledError，释放半开探测后原样抛出，不走失败回退 |
| 空 choices 或特定空流标记 | 是，但受专门预算约束 | empty_response 消耗 run 范围的预算，避免每次用户重试都白付一次上游调用（:953-954） |
| 429 限速 | 视状态与错误码 | burst 有单独策略；如果携带有效 Retry-After，会推迟共享准入组的后续请求，较短提示不缩短既有暂停 |

熔断器不是重试次数的另一个名字。它是 closed、open、half_open 三态：连续失败达到阈值后 open，后续调用快速失败；half_open 只放一个探测者，成功才恢复（同文件 :478-555）。因此看到“没有发起请求就失败了”，应检查本地准入或熔断状态，而不是只怪供应商。带 Retry-After 的冷却与熔断也不同：前者延后同一组的准入时间，已发出的请求不受影响，其他 group 不被无故惩罚；它不会取消队列的先进先出与截止时间。

### 重试耗尽之后：带标记的 AIMessage

这是源码里最容易吓到初学者的一段。同步循环在最后没有再次抛异常，而是返回一条普通的 AIMessage。下面节选最终分支（llm_error_handling_middleware.py:973-984）：

~~~python
                logger.warning(
                    "LLM call failed after %d attempt(s): %s",
                    attempt,
                    _extract_error_detail(exc),
                    exc_info=exc,
                )
                if retriable and reason not in _NON_CIRCUIT_FAILURE_REASONS:
                    self._record_failure(admission=admission)
                else:
                    # These outcomes do not show that the provider is broadly unavailable.
                    self._release_half_open_probe(admission=admission)
                return self._build_user_fallback_message(exc, reason)
~~~

_build_user_fallback_message 根据原因构造对用户可读的固定文案，并把 deerflow_error_fallback 设为 true，同时写入 error_type、error_reason、error_detail，有结构化来源时还带 error_status_code 和 error_code（同文件 :735-797）。所以图的正常结束不等于模型任务成功。后续的委派判断、运行层与 UI 必须读取这个标记或相应的运行结果，不能只看“最后一条是 AIMessage”。这也解释了为什么把节点正常返回等同于 completed 会出错：失败被转成可渲染的消息是错误处理策略，不是对真实结果的伪装。唯一的例外形态是前端收到的错误回执，而不是真实模型答完了。

另一个边界是“回退”这个词。在这个中间件循环中，失败重试打向同一个模型调用，没有看到失败后自动换 provider 或换模型的分支。模型名的选择回退发生在更早的配置与授权层：Lead 的 _resolve_model_name 遇到请求名字不在配置里时记录警告并用 models[0]（lead_agent/agent.py:229-241）；启用授权时，_authorize_model_name 在拒绝后可能挑一个 filter_resources 可见且 model:use 获准的默认项，fail_closed 的错误配置则抛出（同文件 :244-303）。这与“用户明确选了某模型，授权拒绝后静默改默认”不同：models/selection.py:93-136 的 authorize_selected_model 会直接拒绝显式选择，且 bind_selected_task_model 只把解析结果提供给该 run。排障时要先问回退发生在选模型、重试还是错误回执层，不能统称模型 fallback。

## 把这一章学以致用

读这类代码，最便宜而有效的实验是把变量分开，而不是先买一个 API key。第一步只测工厂：用测试配置调用 create_chat_model，分别传入不存在的模型名、未声明的 thinking、严格取值表外的 effort，观察是 ValueError、退回默认还是记录 adjustment；检查生成实例时哪些字段没有被转发。第二步不调用真实网络，利用仓库已有的离线 HTTP transport 测试思路，模拟三种回执：HTTP 成功但 choices 空、流中出现工具调用却没有结束标记、完成文本但 usage 缺失。前两种应产生不同类型的失败证据，最后一种不能丢掉文本。第三步才配置一个小 RPM 的准入组，并发发几个请求，测队列满、取消、等待到期与重试是否重新领取名额。仓库的 backend/tests/test_model_request_admission.py 与 models/AGENTS.md 中列出的 provider 测试可作阅读入口，不必把测试通过当成线上容量证明。

几个常见误区可以做成检查表。第一，展示名和别名不是 provider 参数，pricing 也不是请求成本字段；它们出现在配置里不等于应发给上游。第二，模型配置写着支持 thinking 不代表每个请求都满足，strict effort 会归一，required 也可能拒绝关闭请求。第三，HTTP 200、流结束、有 usage 和 run 成功都不是同义词。第四，重试不是越多层越稳：开启准入后上游 SDK 重试被刻意压低，是为了避免绕过节拍并叠乘等待时间；如果要给新适配器接上这套机制，必须检查它是否绕过 BaseChatModel 准入钩子或暗地重试。第五，限速是进程内 RPM 节拍，不是多副本共享额度，也不是 TPM 控制。第六，事件流或消息文本中的错误解释不是分类依据，结构化异常和标记才是。

最后把一次调用和整个线程连起来看：本章的模型回执只是一步。工具调用一旦返回，Agent 要决定是否执行、如何记入状态；随后工具结果再进入下一次模型上下文。上下文太长会触发裁剪，流式输出要经过投影才能到达客户端，而多副本部署还要面对共享存储与所有者。这些问题分别在前后章展开，先在这里把“模型说了什么”与“系统据此做了什么”分开，后面读文件、安全与恢复代码时才不会被看似正常的消息误导。

### 本章自检

<details><summary>1. 配置里给模型写了 display_name、pricing、context_window，为什么抓包只看得到 model 等少数参数？</summary>

这些是 DeerFlow 自己的展示或能力元数据，位于 _MODEL_METADATA_FIELDS，工厂在构造适配器前把它们剔除了。context_window 会另存到实例的 profile，供压缩阈值等使用；它不会自动变供应商参数。是否发送某个字段取决于适配器约定和兼容处理，而不是配置里出现就原样发出。
</details>

<details><summary>2. 上游返回了带 tool_calls 的流，但最后没有 finish_reason，为什么不能只看拼接出的参数 JSON 就执行工具？</summary>

OpenAI 兼容流的断线可能让 SDK 静默结束迭代，LangChain 仍会把增量拼出一段看似合法的 JSON。OpenAIStreamTruncationMixin 会在见过工具增量却没见过终止标志时补一个 stream_truncated 标记；后续层据此丢弃这次不完整调用，而不是冒险执行。正常的工具解析也需看结构化 tool_calls 与 invalid_tool_calls，不能凭最终文字猜。
</details>

<details><summary>3. 为什么开了 request_admission 后，SDK 和 Claude、Codex 适配器的重试会被设为一次？</summary>

准入是进程内共享节拍器。如果 SDK 自己连发重试，新请求可能不重新进入准入和被限速，多个层各自重试还会相乘。于是工厂把 SDK 的 max_retries 置零，Claude 与 Codex 把内部重试次数降到一，让 LLMErrorHandlingMiddleware 的每次尝试重新过同一节拍器。没有经过该中间件或适配钩子的自定义模型不受这项保证。
</details>

<details><summary>4. 用户看到了一条正常的 AIMessage，为什么 run 仍可能应判失败？该如何查？</summary>

重试不可用或耗尽后，中间件不抛异常，而是返回带 deerflow_error_fallback=true 的 AIMessage，并附 error_reason、error_type、状态码或错误码。它让图可以正常收尾并显示可读提示，但是协议上的失败回执。下游应检查标记和 run 记录，不能只按消息类型或文本语气推断成功；中断、取消不是普通的可重试失败。
</details>

<details><summary>5. 模型报错后会自动换另一个已配置的模型吗？哪些“回退”实际不是故障转移？</summary>

就所读的 LLM 错误处理循环而言，重试的是同一次模型调用，没有按失败自动切 provider 或模型的通用分支。配置解析可能把未知的请求模型名落到默认 models[0]；启用授权时也有一条按可见且可用的模型选默认的路径。显式模型选择被拒则直接拒绝。这些属于选型与授权，不是网络错误后的健康检查切换，更不能宣传成高可用多模型容灾。
</details>

## 延伸阅读

- [模型工厂：配置解析、能力归一与实例化](C:/Users/lsh99/Documents/deepseek-harness/default-workspace/deer-flow-source/backend/packages/harness/deerflow/models/factory.py)
- [模型目录的约束与供应商线协议](C:/Users/lsh99/Documents/deepseek-harness/default-workspace/deer-flow-source/backend/packages/harness/deerflow/models/AGENTS.md)
- [模型请求准入与限速的运维边界](C:/Users/lsh99/Documents/deepseek-harness/default-workspace/deer-flow-source/backend/docs/CONFIGURATION.md)
- [OpenAIStreamTruncationMixin：为什么截断需要失败标记](C:/Users/lsh99/Documents/deepseek-harness/default-workspace/deer-flow-source/backend/packages/harness/deerflow/models/openai_response.py)
- [第 5 章：上下文压缩与流式消费](C:/gitHub/self-controlled/docs/learning/deerflow-course/05-context-streaming.md)
