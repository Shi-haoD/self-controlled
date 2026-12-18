# 上下文压缩与流式消费：让模型看得少，让用户看得及时

长对话如何不被自身历史撑破？已发生的事实又怎样在断线后重新对齐？本章沿着上下文压缩、运行事件与 SSE 三条链路，说明模型看到的状态怎样被裁剪，以及客户端为何不能把连接结束直接当作运行成功。

## 一张地图：模型上下文不是全部历史

读 DeerFlow 的流式代码，最容易混在一起的是四种东西。它们生命周期不同、存储位置不同，能表达的事实也不同。

| 对象 | 谁拥有 | 保存多久 | 主要用途 |
| --- | --- | --- | --- |
| 模型上下文 | 当前模型请求 | 一次调用 | 真正送给 provider 的系统消息、历史、摘要、提醒 |
| ThreadState 与 checkpoint | LangGraph 线程 | 跨轮次，可恢复 | messages、todos、artifacts、summary_text 等权威状态 |
| Run Events | RunEventStore | 按配置持久化 | 审计、诊断、历史投影、证据封存 |
| SSE 帧 | StreamBridge 与连接 | 有界缓冲区 | 尽快把增量送到浏览器、IM 或 SDK |

一次模型调用看到的上下文，是 ThreadState 与中间件投影共同拼出来的请求副本；它不一定等于 checkpoint 里的全部消息。比如摘要会把较早历史替换成摘要，动态上下文可能只在请求中出现，工具结果可能在模型侧被缩短而状态里仍保存原文。反过来，Run Events 是回调产生的追加记录，也不能当作模型上下文来重发。

可以用下面这张关系图记住阅读入口：

~~~mermaid
flowchart LR
  C[客户端] -->|POST /runs/stream| G[Gateway]
  G --> W[worker / RunManager]
  W --> A[Lead Agent 图]
  A --> M[模型请求：裁剪后的上下文]
  A -->|回调| J[RunJournal]
  J --> E[(RunEventStore：持久事件)]
  W -->|values / messages / custom| B[StreamBridge]
  B --> S[sse_consumer]
  S -->|SSE 帧| C
  A <-->|checkpoint| K[(ThreadState)]
  M -. 摘要投影 .-> K
~~~

这张图只表达“方向”，没有表达全部时序。尤其注意两条旁路：RunJournal 与 StreamBridge 是并行消费者，前者持久记录，后者为当前连接提供低延迟副本。某条路径丢了一帧，不代表另一条路径没有记录；某条路径有一段记录，也不代表连接上已经给用户看过。

## 触发压缩：先判定，再选择要留下的内容

自动摘要由 Summarization 中间件承担。它在发往模型的 pre-model 钩子中工作，因此压缩的产物影响的是**下一次模型调用**，而不是立刻重写磁盘上的历史。配置里的 summarization.enabled 默认关闭；启用后既要看 token 阈值，也要看保留策略。开启并不等于每轮都总结。

最值得读的是 DeerFlowSummarizationMiddleware._prepare_compaction。它先取得当前 messages 和已有的 summary_text，计算本次触发的 token 数；自动模式下没有达到条件就返回 None。随后先去掉名为 todo_reminder 的临时提醒消息，再按摘要中间件的策略找出截断位置，并分别得到 messages_to_summarize 与 preserved_messages。这里的 todo_reminder 是当前 todos 的快照，不是用户说过的话，所以不能把它折叠进摘要。原状态里的 todos 不会因这次过滤改变，之后 TodoMiddleware 可按最新状态重建提醒。

源码中关键的三步是：

~~~python
trigger_messages = self._messages_for_trigger_count(messages, previous_summary)
total_tokens = self.token_counter(trigger_messages)
if not force and not self._should_summarize(trigger_messages, total_tokens):
    return None
~~~

~~~python
messages = [message for message in messages if not (isinstance(message, HumanMessage) and message.name == TODO_REMINDER_MESSAGE_NAME)]
cutoff_index = self._determine_cutoff_index(messages)
...
messages_to_summarize, preserved_messages = self._partition_messages(messages, cutoff_index)
~~~

两段分别来自 backend/packages/harness/deerflow/agents/middlewares/summarization_middleware.py:916-918 和同文件 :925-945，第二段用省略号略去重放技能与定位最新真实用户请求的检查。它体现了一个容易忽略的顺序：**先排除非对话状态，再切分；不是先把整段状态送去总结**。同一个方法还锁定最新一条真实用户消息，使它不因截断点移动而留在待摘要区；本轮请求必须原样保留，否则模型会“忘记刚被问什么”。状态 system 消息、被标记的动态提醒以及当前真实用户请求也在压缩保护范围之内。这一点在 backend/docs/summarization.md:28-37 有完整说明。

保留尾部不等于留下几条“最近消息”就结束。工具调用与工具结果是一对结构，不能把 AI 的调用留下却把对应 ToolMessage 送进摘要；保留策略会尊重这个边界，使模型仍能匹配 tool_call_id。若你是第一次读这里，可以把压缩看成两步：在历史里找一条安全切线，再把切线左边变成一段可携带的摘要。切在哪里比摘要文案更影响正确性。

## 摘要不是破坏性覆盖：先成功，后提交

自动压缩有失败的可能：模型超时、返回空摘要、触发输出长度、无法把选中的文本塞进预算。DeerFlow 的处理是让失败止步，而不是拿着半段摘要删掉旧消息。核心入口 compact_state 先从 state 确定待压缩消息，冻结其内容哈希，再生成摘要，只有摘要非空才触发前置钩子并记录一次 compaction。

~~~python
prepared = self._prepare_compaction(state, force=force, runtime=runtime)
if prepared is None:
    return None
messages_to_summarize, preserved_messages, previous_summary, total_tokens = prepared
source_content_hashes = self._freeze_compaction_sources(messages_to_summarize)
summary = self._summarize_with(messages_to_summarize, previous_summary=previous_summary, runtime=runtime)
if summary is None:
    if raise_on_failure:
        raise SummaryGenerationError("summary generation failed")
    return None
~~~

以上摘录自 backend/packages/harness/deerflow/agents/middlewares/summarization_middleware.py:1062-1071。它说明自动路径和手动路径的关键差别不在触发条件，而在错误怎么报告：自动路径返回 None，活动历史不变，以后达到条件再试；手动 /compact 调用 compact_state 时把 raise_on_failure 设为真，让失败变成可返回给调用者的明确错误。手动触发由运行时上下文压缩辅助模块持有，它还要确认线程没有未完成的执行、写 checkpoint 时保持单写者；这不是直接修改前端数组。

更深一层是分块。backend/docs/summarization.md:17-65 记录了当前实现：选中的旧历史从最旧到最新切成有界片段，每次调用拿已有摘要加下一段源文本；摘要作为“携带文本”最多占原输入预算的一半，超长时只截摘要的头部和尾部并留下标记，源文本本身不这样丢中间。单条巨型消息会按连续片段拆开，隐私脱敏发生在拆分之前，转义发生在拼提示块之前。所有片段都成功后，才统一提交摘要、替换消息并运行钩子；任何一块失败，活动历史都保持原样。

这套设计还给出几个可用于排障的数字：一次最多处理 64 块；达到上限时会留下原历史并开启约五分钟冷却，冷却键包含用户、线程、执行器、起始消息、原摘要与策略，换更小的源窗口或改变策略可重新尝试；缓存只在本进程保存至多 128 个哈希项，不是跨 worker 的持久预算；空摘要、部分摘要和触发长度上限的响应均不能被当成成功。自动路径的摘要候选还可能先从配置模型回退到本次 run 自己的模型，因此“一次压缩”不等于“一次 LLM 调用”。这些界限见 backend/docs/summarization.md:39-63，不能仅凭日志里的 call_count 推算账单。

摘要成功后，ThreadState 的 summary_text 保存新摘要，较早的消息由压缩结果替换，尾部继续保留。持久上下文通道会把摘要、已加载技能和委派等连续信息投影回下一次请求；因此你能在状态里只看到摘要，并不等于模型只收到摘要一句话。摘要本身是不可逆的有损记录，它保证“新源文本都被处理过”，不保证早期每一个数字或限定语都被无损保存。读到这里，应把摘要视为一种状态转移，而不是普通文本字段。

## 一次摘要留下的证据，不要拿去当账单

Summarization 中间件对每次成功结果记录一条 middleware:summarize 事件。backend/docs/summarization.md:82-102 列出 changes 里的主要字段：noop 表示新旧摘要字节相同；llm_call_skipped 表示这次所有块都来自“相同输入返回同一个旧摘要”的缓存；summary_chars、previous_summary_chars、summarized_message_count 描述文本和覆盖规模；call_count、noop_count、skip_count 是随中间件实例累积的计数器。它们能回答“到底改没改摘要、是否省了调用”，不能回答 token 成本。分块与候选回退会让调用次数大于 call_count，真实用量要回到逐模型调用的事件与 RunRow 的汇总。

这类事件默认不把摘要正文或消息正文复制进证据。排障时你应优先看动作码、数量、预算和错误返回，而不要把日志里缺失正文当作压缩没有发生。它们也提醒我们：观测字段要区分每次一次的“调用记录”和随实例累加的“指标快照”，后者并发写入的先后顺序不保证与完成顺序一致。

## Run Events：另一条追加式时间线

RunJournal 是回调观察者，不是模型的一部分。它把根调用开始、结束、模型输入输出、工具结果、错误以及中间件审计映射为可检索事件。所有事件共享同一信封：thread_id、run_id、seq、event_type、category、content、metadata、created_at。seq 是线程全局严格递增，不是每个 run 从一重新开始；数据库还会为每个线程保存独立的高水位，删除某个 run 不会让以后复用旧序号。想快速核查，可以读 backend/docs/RUN_EVENT_STREAM.md:12-46 和 :71-87。

分类决定投影。category=message 只是说“有资格投影成消息”，并不保证历史页可见：线程历史还会过滤中间件模型调用、子智能体自己的 AI 回复、被 regenerate 取代的运行，并尊重 hide_from_ui；trace、outputs、error、middleware、context、subagent、workspace 则走各自专用查询，不会混进消息列表。因此同一个子智能体调用既可留下父级 task 的工具消息，也可通过 run-events 端点按 task_id 查步骤，两者不是重复存储同一段文本。

最强的完成证据不是 SSE 的 end，也不是普通的 run.end。run.terminal 是 trace 类单例，身份由 thread_id、run_id、event_type 确定，只允许 put_if_absent 创建；正文只存 success、error、interrupted、timeout，元数据有 protocol_version: 1 与 recovered 布尔值。run.end 曾多次在业务错误前发出 success，它始终只是根图调用的回调观察；只有当前 owner worker 得到最终提交确认后，才可密封最终证据。正常收尾依次包括完成钩子、冻结并排空 Journal、确认终态单例、捕获证据边界、写 Evidence Seal，然后释放屏障并发送 SSE END。这段依据见 backend/docs/RUN_EVENT_STREAM.md:73-138。不要把“收到 END”与“业务成功”或“证据已完整”画等号。

## 三种基础流：values、messages、custom

Gateway 的 worker 会先规范化公开请求里的 streamMode，再把 messages-tuple 翻译成图 API 的 messages。backend/packages/harness/deerflow/runtime/stream_modes.py:43-47 的映射只有一项名字差异；不认识的名称不会静默回退。这一差异会跨三个协议层重复出现：前端与 Platform SDK 的 HTTP 名称是 messages-tuple，LangGraph Python 图接口叫 messages，而 Bridge 发出的 SSE event 又按上游模式命名。写调用方时要明确自己站在哪一层，不能把字符串随意复用。

LangGraph 的三种基础源各有语义：

- values 在节点完成后给出该图的完整 state 快照，常带 messages、todos、artifacts；它是快照，不是 token，也不是相对上一帧的差量。
- messages 在模型输出时给出文本或工具调用增量，通常是 AIMessageChunk 与元数据的元组；工具节点完成时也可能冒出完整 ToolMessage。前端必须按消息 identity 与完成事件规则处理，不能把每个 chunk 当完整回答。
- custom 由应用代码主动写出字典事件，例如子智能体的 task_started、task_running；内置事件必须有非空字符串 type，才能同时作为 callback 事件被 AST 流消费者观察。

worker 是这些模式落到桥上的地方。单模式且不订阅子图时，agent.astream 直接返回裸 chunk；多模式时返回带 mode 的元组，worker 拆开后统一调用 _publish_stream_item。下面这段单模式分支最能说明“流式不是另一种 agent”：

~~~python
async for chunk in _graph_stream_events(stream, accessor, thread_id, invocation_id, journal):
    if record.abort_event.is_set():
        broke_on_abort = True
        logger.info("Run %s abort requested — stopping", run_id)
        break
    ...
    sse_event = _lg_mode_to_sse_event(single_mode)
    single_payload = serialize(chunk, mode=single_mode)
    if single_mode == "values" and seq_stamper is not None:
        single_payload = await seq_stamper.stamp(single_payload)
    await bridge.publish(run_id, sse_event, single_payload)
~~~

见 backend/packages/harness/deerflow/runtime/runs/worker.py:1923-1938（中间省略指标与部分回复观察）。取消信号在一个 chunk 到来时被检查，随即停止迭代并进入收尾；这说明推送是观察结果的路径，不能代替 RunManager 的取消和所有权判定。序列化按 mode 产出可 JSON 化的值，values 还可能在发布前盖上单调序号供断线后重放；messages 元组在桥的另一端应保持 Platform 兼容形状。真正的状态持久化由 checkpointer 和 run 记录负责，而不是 StreamBridge 的内存队列。

## SSE：有 id 的帧，以及没有 id 的恢复边界

Gateway 的 format_sse 只做一件小而严格的事：按 event、data、可选 id、空行的顺序输出一帧，data 用 JSON 编码。使用 LangGraph SDK 的客户端依赖这个线格式。桥里的 StreamEvent 有 id、event、data 三个字段，id 主要服务于 Last-Event-ID 重连；它不同于 RunEvents 表的 seq，也不同于 run_id。

~~~python
def format_sse(event: str, data: Any, *, event_id: str | None = None) -> str:
    payload = json.dumps(data, default=str, ensure_ascii=False)
    parts = [f"event: {event}", f"data: {payload}"]
    if event_id:
        parts.append(f"id: {event_id}")
    parts.append("")
    parts.append("")
    return "\n".join(parts)
~~~

以上摘自 backend/app/gateway/services.py:255-268。sse_consumer 随后从桥订阅，把每条普通条目的 event 和 data 转成帧；收到桥的 END 哨兵时发出普通 end 并关闭流；空闲期间可以发以冒号开头的 SSE 心跳注释。桥的缓冲区是有界的，快订阅者能重放窗口内全部事件，慢到已越过头部的订阅者则不能假装无事发生。此时 sse_consumer 会先发一个名为 gap 的帧，带 code=stream_replay_gap、请求游标、最早和最新可用 id，以及 recovery=reload_durable_state，然后**不发 id 也不发普通 end**就关闭这一条订阅，见 backend/app/gateway/services.py:3855-3868 和 backend/docs/STREAMING.md:155-173。断线恢复时若 cursor 指向的流已被清理，也会得到没有可用区间的 gap，而不是空白数据。

gap 是“你看到的不是完整重放”的恢复边界，不是 run 的终态，所以不会按 creator 的 on_disconnect=cancel 去取消后台任务。客户端不能再执行原计划的普通收尾，更不能继续相信刚才积累的 token 临时状态。正确动作是：丢掉不可靠的本地增量快照，读取 thread 的最新 checkpoint（在需要时从已提交输入重建刚发出的用户消息），再用最新可用事件 id 跟随；如果窗口为空，则不带游标重新加入。

前端把这一流程写得很直白。frontend/src/core/api/api-client.ts:79-81 记录恢复加入次数预算为 5，原始流不计入，所以最多可能消费六条流；:354-444 的 recoverStreamReplayGaps 捕获名为 gap 的条目，核对 run id，递增次数，然后产出一个合成的 custom 事件 stream_replay_gap，调用 threads.getState 取持久状态并重新注入 values 帧，最后调用 resume 并传 latest_available_event_id。frontend/src/core/threads/hooks.ts:2623-2640 收到这个合成事件后清空临时消息、乐观输入、子任务与用量基线并令相关查询失效，再提示用户。这不是业务代码自己编的“断线重试”，而是协议明确交给持久状态恢复的一段状态机。

## 前端为什么主动不要 values

浏览器聊天默认只在增量上花带宽。frontend/src/core/api/stream-mode.ts:11-15 的 CHAT_RUN_STREAM_MODES 是 messages-tuple、updates、custom，并不含 values；forceChatRunStreamOptions 先校验调用方给的模式，再删除 values，详见同文件 :83-106。注释解释得很具体：如果直接把请求交给 SDK 的懒消息追踪，它可能自动请求 values，于是图每走一步都重传包含完整消息历史的线程状态。对于历史很长的对话，这既浪费带宽，也可能让前端同一消息反复渲染。

然而只消费增量也有代价。用户刷新页面、组件重挂载或断线后，本地增量没有可追的起点，因此 history 与 recover 路径仍要读 checkpoint，再把持久快照和实时增量按消息 id 合并。两个概念不可省：values 是同步权威状态的入口，messages 是低延迟显示增量。真正的聊天设计不是“永远订阅 values”，也不是“增量丢了就算了”，而是知道何时需要哪一路。

## 错误、取消与结束：三个事件别混着讲

现在可以把最容易答错的几条命题列成表：

| 观察到的现象 | 能推出什么 | 不能推出什么 |
| --- | --- | --- |
| SSE end 帧到达 | 这条 bridge 订阅到了它的结束哨兵 | 业务一定成功；证据一定完整 |
| 收到 error 帧 | 对应当前 run 的失败消息被送到这个连接 | 它一定等于持久终态，或每个已完成流都会发它 |
| run.terminal 为 success | owner 已确认最终业务结果 | SSE 已经交付过每个增量 |
| 只收到 gap | 重放不完整，需要恢复 | run 已终止；应取消 run |
| 客户端断开 | 这个连接的观察结束 | 在 continue 策略下后台 run 也结束 |

错误说明可以看 worker 的实际姿态：如果最终状态因 delivery_error 落成 error 且当前所有者仍有效，worker 会向 bridge 发布名为 error 的帧，让前端和 IM 渠道知道失败；注释还指出，若不发这个帧，UI 只看无 error 的流会把它显示成成功。但它在所有权丢失时不会继续发布，因为此时新的 owner 才可能提交终态。具体位置见 backend/packages/harness/deerflow/runtime/runs/worker.py:2202-2212。这解释了一个表象上的矛盾：数据存储里最终是 error，我正在读的这条流却可能没有 error 帧——可能它已经换了 owner 或已越过该流的保留窗口，应用应回查运行记录与持久事件。

取消也一样要回查。abort_event 让 worker 在下一个流项到来时停止，但取消的权威效果由 RunManager 的 compare-and-set 与终态提交决定；SSE 看到普通 end 或客户端主动断开都只是传输层事实。尤其不要在 gap 时取消失败状态，也不要把 waiting_for_input 当终态。第 2 章已讨论 interrupt 与 rollback 的区别，这里只强调：流只负责把发生的变化带过来，状态机负责判断这些变化是否合法。

## 把这一章学以致用

对一个本地实验，可以先不调用真实模型：在测试中用假的流产生三段消息增量，验证 SSE id 在重放窗口内连续；再把窗口缩到很小，让消费者故意停顿，确认收到 gap、没有普通 end、重新读取权威状态后才继续。若模型可用，再开启摘要，用长对话触发一次压缩，观察摘要长度、保留尾部和 middle 摘要错误回退是否与契约一致；不要把没有调用费用当作压缩成功证据。

四个易错的偷懒说法值得背下来对照源码：第一，“有摘要就会删除状态中的全部旧消息”，实际上保护当前用户请求、系统消息及工具边界，且有副本才可提交；第二，“Run Events 就是 SSE 的持久备份”，两者产生者、顺序、过滤与用途都不同；第三，“收到 end 就说明成功”，终态必须读运行业务记录或 run.terminal；第四，“gap 重新连接同一个 cursor 就行”，被裁掉的区间无法靠重连变回来，必须先加载持久状态。遇到对不上的现象，回到状态拥有者、事件产生者和传输消费者三个问题逐层定位来源。

### 本章自检

<details><summary>1. 为什么摘要中间件先排除 todo_reminder，而不是直接把所有消息分成前后两段？</summary>

todo_reminder 是当前 todos 的临时提示，重写后不能代表过去发生的对话。把它放进摘要会把旧状态当历史固化，留在尾部又可能重复。TodoMiddleware 会在需要时从当前 todos 重建提醒。过滤针对压缩视图，state.todos 本身不改；失败时也不提交这项移除。
</details>

<details><summary>2. 某次摘要最后一块因输出长度失败，之前的块已经生成了文字。现在 ThreadState 的 messages 是否会丢掉旧段？</summary>

不会。分块所有步骤成功前不会统一提交摘要与消息替换；compact_state 返回 None，自动路径保持历史不变，手动 /compact 则报告生成失败。部分候选输出和早先块的中间摘要不应被当作已提交状态。
</details>

<details><summary>3. 客户端收到一个大 gap 帧后立即看到连接关闭，它应该重试同一个 Last-Event-ID 吗？</summary>

不应该直接重新连同一游标，更不应把它当 run 失败。gap 帧没有 id，也不发普通 end，表示保留窗口已无法完整重放。应按 recovery=reload_durable_state 重新读取 checkpoint（必要时恢复已提交输入），再使用 latest_available_event_id 跟随，或空窗口时去掉游标加入；前端有最多五次恢复加入的预算。
</details>

<details><summary>4. SSE 的 messages 和 HTTP 里的 messages-tuple 是一回事吗？values 为什么不应被当成 token 流？</summary>

是同一图源在不同协议层的名称：公开运行时接受 messages-tuple，to_langgraph_stream_modes 会映射成图 API 的 messages。values 是节点完成后完整 state 快照，不是文本增量；聊天前端主动移除 values，用 messages-tuple 承担低延迟显示，再用 history 与恢复路径取得权威快照。
</details>

<details><summary>5. 为什么 SSE end 和 Run Events 的 run.terminal 不可互换？</summary>

end 只是当前 bridge 订阅的结束哨兵，说明这条连接的消费结束；它受有界缓冲、重连、推送失败与观察位置影响。run.terminal 是 owner 最终业务提交后确认的 trace 单例，状态集合明确，还有协议版本与 recovered 标记。run.end 甚至可能在最终 error 前出现，业务成败必须看权威运行状态或 run.terminal。
</details>

## 延伸阅读

- [DeerFlow 流式设计：两条路径与协议边界](C:/Users/lsh99/Documents/deepseek-harness/default-workspace/deer-flow-source/backend/docs/STREAMING.md)
- [Run Event Stream：信封、终态与证据次序](C:/Users/lsh99/Documents/deepseek-harness/default-workspace/deer-flow-source/backend/docs/RUN_EVENT_STREAM.md)
- [Conversation Summarization：分块、失败与遥测](C:/Users/lsh99/Documents/deepseek-harness/default-workspace/deer-flow-source/backend/docs/summarization.md)
- [调用压缩助手的前端恢复实现](C:/Users/lsh99/Documents/deepseek-harness/default-workspace/deer-flow-source/frontend/src/core/api/api-client.ts)
- [第 2 章：运行生命周期与线程所有权](C:/gitHub/self-controlled/docs/learning/deerflow-course/02-run-lifecycle.md)
