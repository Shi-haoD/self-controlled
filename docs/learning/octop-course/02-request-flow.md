# 02 请求链路：从 WebSocket 到 GlobalProcessor、Session 与 AgentManager

把一条网页消息放上时间轴：它如何被 WebSocket 帧认出，在通道队列等候，经全局处理器判定和会话串行，最后到达智能体的线程锁与运行时。沿途说明状态、并发、取消和事件投影。

## 1. 先看路线：一次 user_turn 经过谁

```mermaid
sequenceDiagram
    participant C as 浏览器
    participant WS as chat/ws.py
    participant CM as ChannelManager
    participant GP as GlobalProcessor
    participant AM as AgentManager
    participant H as HarnessAgent
    C->>WS: user_turn + thread_id / client_pending_id
    WS->>WS: 鉴权、解析线程、hub.subscribe
    WS->>CM: channel_manager.enqueue(WS_CHANNEL_ID, inbound)
    CM->>GP: worker 获 session lock → WebSocketChannel.iter_turn_chunks
    GP->>GP: 线程、模型、附件、工具与历史装配
    GP->>AM: stream(agent_id, request)
    AM->>AM: 取得 per-thread lock、登记 invocation
    AM->>H: stream(agent_id, req)
    loop 多个模型/工具步
        H-->>AM: token / tool_call_chunk / tool_result / usage
        AM-->>GP: 原样逐块 yield
        GP-->>CM: dict chunk，累计历史与用量
        CM-->>C: hub.push_to_thread 推帧
    end
    AM-->>GP: 结束或 hitl_required
    GP-->>CM: done 或 HITL 帧
    CM-->>C: done / turn.ended
```

注意图中有两种“流”：Harness 的事件流，以及发给浏览器的弱流。前者有内部 type，如 `token`、`tool_call_chunk`、`usage`；后者是 Dashboard 可消费帧，可能有 `turn.started`、`phase`、工具卡片状态。两者不是逐字段相同，也不是持久队列：Hub 的 push 是直接调用异步 send 回调。

## 2. 第一站：WebSocket 帧的类型与顺序

路由定义为 `@router.websocket("/agents/{agent_id}/chat/ws")`，实现在 `src/octop/api/routers/chat/ws.py:54` 起。连接建立前先检查 `resolve_user_from_token`；缺 token 或解析失败会以 4001 关闭，Agent 不可访问时则有 4003/4404 分支。成功 `accept()` 后注册连接并向 `WebSocketHub` 登记发送函数。它不是 REST 的简单包装：同一个 socket 接收若干帧类型，每种有不同控制效果。

| 客户端帧 | 源码做的事 | 是否创建 turn |
| --- | --- | --- |
| `ping` | 回 `pong` | 否 |
| `subscribe` | 校验线程可见性、订阅、成员线程补发、回 `turn_status`、清理过期 steer、发送快照 | 否，但它使此连接能收到该线程后续流 |
| `cancel` | 校验线程、标记 cancelling、丢弃排队 steer、调 `agent_registry.cancel_stream` 与 `session_executions.cancel` | 否，作用于正在执行或占用的线程 |
| `steer_remove` | 移除一个尚未提交的追加消息 | 否 |
| `user_turn` | 校验正文结构、提前解析或创建 thread、订阅后判定 busy / HITL / steer、最终入队 | 通常创建一次入站处理；steer 可能并入已有逻辑 turn |
| 其他类型 | 回 `error: unknown message type` | 否 |

若正文不是 JSON，源码把它当作纯文本 `user_turn`；若是合法 JSON 但字段不合法，则 Pydantic 校验失败并发 `error` 与 `done`。这种“先判类型、再判协议”的次序，意味着客户端不能指望任意错误都会创建一个新 turn。

### 为什么先 subscribe 才继续 await

看 `src/octop/api/routers/chat/ws.py:234–238`：

```python
# Subscribe before any further await: steer admission (and any
# concurrently running turn on this thread) pushes frames the
# moment control yields, and push_to_thread drops frames for
# connections that are not subscribed yet.
hub.subscribe(prepared_early.thread_id, connection_id)
```

这里处理的是异步竞态，不是界面排序技巧。`prepare_dashboard_turn` 完成后，线程可能正有别的连接在跑；如果先做后续多个 `await` 再订阅，期间 `push_to_thread` 找不到此连接就会把帧丢掉。先订阅，再检查 `turn.busy` 或接纳 steer，可以确保正在发生的帧至少有一个接收回调。Hub 只保存“当前活跃”内存标志和各线程订阅者，不重放完整历史，因此这不等于可靠的断线重连协议。

## 3. 第二站：ChannelManager 的队列、worker 与锁

`channel_manager.enqueue(WS_CHANNEL_ID, inbound)` 使用的是安装包 `octop_gateway` 的 `ChannelManager`，源码位于 `octop-src/.venv/Lib/site-packages/octop_gateway/manager.py`。`enqueue` 不直接跑 Agent：它把载荷放进以 channel_id 索引的 `asyncio.Queue`；构造参数默认 `workers_per_channel=4`、`queue_maxsize=1000`。若从其他线程调用，源码通过保存的事件循环用 `call_soon_threadsafe` 投递；队列满时只记录错误并丢弃。

worker 循环在 `octop_gateway/manager.py:772–833`。它用 1 秒超时等待队列、解析成 `InboundMessage`、按 `channel.get_debounce_key(message)` 得到 session key，然后才进入 `async with self._session_lock(channel_id, session_key): await channel.handle_inbound(merged)`。因此有四个 worker 并不表示同一会话可以四路并行；它们共享会话锁。

`WebSocketChannel.get_debounce_key`（`src/octop/infra/gateway/ws/ws_channel.py:77–96`）优先用 `thread:{thread_id}`，没有线程 id 时才退回 session_key 等。注释指出 Dashboard 的 session_key 是 user+agent 级，如果拿它当锁键，会把不相关线程串行化，还会让同 session 的排队合并把不同对话混在一起。相应地，`should_batch_inbound` 对 Dashboard 永远返回 `False`（98–100 行），不会把两个 user_turn 拼成一条。其他 IM 渠道则可以批量合并，这是同一 Manager 对不同 channel 的差异化策略，不是核心算法写死。

worker 在拿会话锁前还会调用可选的 `_on_pre_lock` 与 `_admit`；获得锁后进入 channel 的 `handle_inbound`。WebSocketChannel 在 `src/octop/infra/gateway/ws/ws_channel.py:148–151` 主动订阅发起连接，在 163–172 行调用 `steer.begin_turn`、清除被替换的旧 steer、记住上下文、`hub.mark_turn_active(thread_id)`。随后推 `turn.started` 和用户帧，再循环调用 `processor.iter_turn_chunks(current)`。所以“活跃”既是 Hub 的展示状态，又是 Steer 协调器认识的一轮；二者需要同时清理。

## 4. 第三站：GlobalProcessor 的判定树

`GlobalProcessor.__call__` 在 `src/octop/infra/gateway/process/processor.py:1188` 起，面向 IM 的 `MessageEvent`；Dashboard 使用同文件 `iter_turn_chunks`（1580 行起）直接产出 Dashboard 块。它们共享不少思路，但返回类型不同。`iter_turn_chunks` 的 docstring 明确：IM 走 `__call__ → project_stream → MessageEvent`，Dashboard 消费原生块以避免 gateway 批处理；这是读源码时最容易漏掉的“同一个入口有两套投影输出”。

两种处理都在进入模型前做分支。下面按 Dashboard 路径整理，IM 的额外数字审批与文本命令逻辑可以在 `__call__` 中对照。

| 输入形态 | 处理者 | 结果 |
| --- | --- | --- |
| 斜杠审批命令（`HITL_APPROVAL_COMMANDS`） | `HitlCoordinator.iter_slash_resolution` | 恢复等待中的图，产出续跑块；即使没有新 turn 也会发 done |
| 文本回答 `ask_user_question` | `resolve_ask_pending` → `iter_answer_resolution` | 把普通用户在输入框中回答的内容解析成恢复决定 |
| 短语触发 | `_phrase_to_apply` → `_iter_applied_phrase` | 只应用配置/模板类操作，不跑模型 |
| 普通非空正文 | 线程准备、请求装配、`project_stream` | 启动一次图执行 |
| 空内容 | 入队前或装配前拒绝 | `error` 加 `done`，不启动模型 |

`iter_turn_chunks` 先计算 `agent_id = msg.tenant_id`、用户、`session_key`、渠道元数据、语言环境，再通过 ThreadRegistry `get_or_create_by_key` 得到 `thread_id`。它还会安排首条消息的自动标题，检查后台执行占用：若 `session_executions.blocks_input(thread_id)`，允许取消或停止类命令继续，否则给出 busy 文本并 done。通过后，它装配模型选择、推理强度、MCP 服务、附件与内容块、composer 上下文、工具白名单、知识库、会话模式与团队运行信息，再调用 `project_stream`。

### 它不是在“查一个 Session 对象”

这里要特别澄清术语。源码没有一个 `Session` 类贯穿 WS 到模型：`session_key` 是会话路由键，`ThreadRegistry` 用它定位持久化 `thread_id`；`SessionExecutionRegistry` 则是控制面另设的线程占用记录，供 cron 等后台执行和用户输入互斥与取消；Harness 的图状态则按 `thread_id` 找 checkpointer。你看到“Session 并发”时，实际至少可能涉及三种资源：线程行、`session_executions` 的占用、以及内存线程锁。

## 5. 并发与排队：不是一把锁包打天下

**第一层是 ChannelManager 的 session 锁。** 它把同一注册渠道里的同类输入排队，默认 4 个 worker 可服务不同 session；Dashboard 的锁键是 thread，因此同线程顺序处理，跨线程可并行。

**第二层是 steer 与共享 turn 的准入门槛。** WS 在入队前查 `blocks_other_sender(thread_id, user.id)`，若线程是 contributed 且另一发送者被阻塞，回 `turn.busy`，并带 `reason=shared_turn_busy`、`active_turn_id` 以及客户端 pending id。不是 contributed 的情况、以及允许的 sender，会继续做 `_maybe_admit_steer`：如果相位允许，消息不必作为新 turn 排队，而是写入 SteerCoordinator 的 pending 列表，待一轮模型输出之间插入。`hitl_paused` 或处于某些工具阶段时，接纳策略不同；`_clear_stale_hitl_park` 只在“状态停在 HITL 但实际没有待审批”时清掉陈旧 park，避免每条新消息都被当作 steer 而永久卡死。

**第三层是后台任务占用。** `session_executions.blocks_input(thread_id)` 可让普通消息收到 busy，但取消或停止类输入仍通过，以便释放后台执行。WebSocket 的 `cancel` 同时调用 `gateway.session_executions.cancel(thread_id)`，正对应这层。

**第四层是 AgentManager 的 per-thread 执行锁。** 它保护所有真正进入 Harness 的路径，包括普通流和 HITL 恢复。即使上游接纳判定有竞态，同一个 `(agent_id, thread_id)` 的 `stream`、`resume_hitl` 仍在这个锁下串行。

### 状态表：用户能看到的“这个线程现在怎样”

| 状态或帧 | 何时出现 | 由谁写、何时清 |
| --- | --- | --- |
| `turn.started` / `phase=streaming_text` | WSChannel 开始一轮 | channel 在推用户帧前发出；不是图 checkpoint |
| `phase=awaiting_tools` | 出现 `tool_result` | channel 的 steer 状态，说明在工具往返阶段 |
| `phase=between_model_steps` | 有待处理 steer 且上一工具结果后的首个新文本/工具块到来 | 为插入 steer 而标记 |
| `hitl_paused` | 收到 `hitl_required` 或已存在待审批 | channel 在 238–242 行设 phase 并停止当前流，等待单独恢复路径 |
| `turn.resumed` | steer 被接纳，当前流关闭后继续同一逻辑 turn | 先发用户帧与 `steer.drained`，再发此事件 |
| `turn.busy` / `shared_turn_busy` | 其他发送者占用了共享 turn | 入队前回帧，不创建该用户的 turn |
| `turn.ended` | channel 的 finally | 带 `failed`；HITL 暂停时还带 `hitl_paused: true` |
| `turn_status` | 新订阅时的快照 | 查 Hub 的 in-memory active 集合 |
| `steer.discarded` | 取消、过期、失败结束或显式移除 | SteerCoordinator 给出顺序号与 client_pending_ids，客户端据此消去气泡 |

这张表也提示：**phase 是协调器与 UI 的运行时描述，不等于持久化的业务流程状态机。** 服务重启后，未完成的图能否恢复依赖 checkpoint 与审批记录，内存 Hub 的 active 标志本身不会复活。

## 6. 流式事件投影：从 Harness chunk 到网页块

在 `src/octop/infra/gateway/process/stream_project.py:87–229` 的 `_project_chunks` 中，每个 chunk 开头先同步给三个观察者：`usage_tracker.observe`、`history_tracker.observe`，以及可选 `chunk_observer`；然后按 `type` 分支。观察者看到的是原始事件，UI 看到的是投影后的 `MessageEvent`，两者不可互相替代。

| Harness chunk type | 投影动作 | 注意点 |
| --- | --- | --- |
| `token` | 若从工具节点回到不同 node，先 `flush`；再 `delta(content)` | 文本增量不是直接拼到历史 |
| `reasoning` | `thinking_delta` | 只有设置允许显示时下游才展示 |
| `tool_call_chunk` | 以 `index` 累积工具名，新 args 到来且已有名称时发 `tool_start` | 工具名可能分片，不把首块当完整名 |
| `tool_result` | 为当前 index 保证 start、再发 `tool_end`，清理缓冲；从结果提取媒体事件 | 同一工具可能先有分片调用后有完整结果 |
| `state_update` | 节点切换时 flush 文本 | 仅作为边界，不是完整图快照 |
| `hitl_required` | 标准化请求、登记待审批、写 `pending_id`，发原生审批或文本卡，随后返回/终止当前投影 | 恢复走另一条流，不在 while 里假装继续模型 |
| `done`、`usage` 等 | `_project_chunks` 本身不统一发 UI 完成；外层 channel 和 tracker 负责 | token 流结束不等于已记录历史 |

WSChannel 在 `src/octop/infra/gateway/ws/ws_channel.py:194–245` 消费 `iter_turn_chunks` 的 dict 帧。它做工具后 steer 抢占：若看到过 tool_result、又有待处理 steer，并且来了新的 token 或 tool_call_chunk，就把这块丢掉并取消当前 stream，让持久状态停在工具 checkpoint，再按待处理消息重新进入。这段注释特别重要：已经发出但 checkpoint 里没有的新文本必须不显示，否则用户看到的内容和后续模型看到的状态会不一致。

此外，Channel 对每次 `push_to_thread` 包 try/except：即使客户端连接失败，也不能让 delivery 错误终止 Harness 的执行或造成不完整 checkpoint。这并不意味着所有异常都被吞；外层如果遇到真正的处理异常，会尝试推 `error` 和 `done`，最终 `finally` 仍清理 active 与 steer。

## 7. 源码走读：AgentManager 的锁与关闭

看 `src/octop/infra/agents/manager.py:2378–2401`：

```python
# src/octop/infra/agents/manager.py:2378-2402（局部）
thread_id = str(request.get("thread_id") or "")
async with (
    self._thread_execution_lock(agent_id, thread_id),
    self._track_invocation(agent_id),
):
    self._apply_pending_bootstrap_graph_refresh(agent_id)
    req = self._prepare_stream_request(agent_id, request)
    await attach_managed_turn(self, agent_id, req)
    from octop.infra.agents.teams.file_target import (  # noqa: PLC0415
        bind_turn_file_target,
    )

    with (
        hitl_thread_scope(thread_id_from_request(req)),
        turn_model_scope(self._stream_model_label(agent_id, req, thread_id)),
        self._turn_model_access_from_request(req),
        bind_turn_file_target(req),
    ):
        chunk_stream = self._harness_manager.stream(agent_id, cast(Any, req))
        try:
            async for chunk in chunk_stream:
                yield chunk
        finally:
            await close_event_stream(chunk_stream)
    self._apply_pending_bootstrap_graph_refresh(agent_id)
```

这段代码有四个层次。第一，锁和 invocation 计数在进入 `_prepare_stream_request` 之前取得，所以同一个线程不可能在准备请求时绕过锁；`resume_hitl` 也使用同一 `_thread_execution_lock`，避免审批恢复与普通请求重叠。第二，上下文管理器 `hitl_thread_scope`、`turn_model_scope`、`turn_model_access` 与 `bind_turn_file_target` 把线程/本轮模型/用户额度/团队文件目标绑定到当前异步任务，下游中间件靠它们识别上下文，而不是从全局变量盲猜线程。第三，`_harness_manager.stream` 返回异步迭代器，控制面 for 循环只做一次 yield 转发；它并不在别处复制模型逻辑。第四，`finally: await close_event_stream(chunk_stream)` 保证调用者提前 `break` 或取消时也会尝试关闭底层流，而不是把生成器悬挂当清理。

### 取消、异常和“完成的错觉”

取消是协作式的多段过程。WS `cancel` 的步骤是先 `steer.mark_cancelling` 并丢弃待发 steer，再把丢弃通知推给线程订阅者，然后调用 `agent_registry.cancel_stream(agent_id, thread_id)` 与 `session_executions.cancel(thread_id)`。`AgentManager.cancel_stream`（2488–2491 行）只做转发：若存在 `_harness_manager`，调用它的 `cancel(agent_id, thread_id)`。同步返回并不表示图已经停止并完成清理：channel 的循环仍可能读到缓冲中的帧，外层 `finally` 才 `end_turn(failed=…)`、`mark_turn_idle` 并推 `turn.ended`。

错误有至少三个可见出口。其一，入队前校验错误（空内容、协议不合法）只发 `error`/`done`，不形成 Harness 状态。其二，频道 or 迭代器抛异常时，WSChannel 记录异常、推格式化 `error` 与 `done`，之后 finally 设置失败标志并推 `turn.ended`；它不会替用户伪造成功历史。其三，Harness 在自己流里发显式 `error` 块时，channel 设置 `failed=True` 并 break，结束本轮而不是继续猜。另一方面，幂等关闭不保证底层线程必然回滚已经成功提交的 checkpoint；看见 `error` 时判断是否需要重试，仍要读本轮是否已产生工具副作用和已记录历史。

还有一个容易忽略的区别：**断线不等于取消。** `src/octop/api/routers/chat/ws.py:304–310` 的 finally 只 unregister 连接，注释说明客户端可以重连后订阅继续收后续块。Hub 没订阅者时 `push_to_thread` 直接返回；它不缓存每个 token。因此“弱续流”只承诺能接到未来推送，历史补齐要靠订阅时的成员 catch-up 以及线程历史读取，而不是指望 Hub 留了所有旧帧。

## 8. 用结果反推链路：四个排查例子

| 现象 | 优先检查的点 | 为什么不是另一个点 |
| --- | --- | --- |
| 发了两条消息，只看到一个长回答 | SteerCoordinator 是否把第二条接纳为 steer，查看 `steer.drained` 与用户帧 | 不是模型自己合并提示词；WS 已禁止同线程 user_turn 批处理，`should_batch_inbound=False` |
| 发消息立刻收到 busy | `turn.busy` 的 reason，thread 的 contributed、共享发送者、`session_executions.blocks_input` | 不必先查模型额度；可能在入队或协调器阶段就拒绝 |
| 点击取消后仍有一条完整工具结果 | 取消是协作式，工具边界与缓冲可能有延迟；看 `turn.ended.failed` 和实际工具副作用 | 不能说 cancel 一定回滚内存或撤销已经执行的外部动作 |
| 审批前线程一直显示活跃，刷新后却新开输入不断被拦 | Hub 的 active 是内存标志；查待审批记录是否真存在、陈旧 park 清理与恢复路径 | 不能把内存 phase 当作数据库状态机直接读取 |

## 9. 把这一章缩成可复述的模型

从外向内，接纳入站要过五道门：WS 帧协议与可见性；ChannelManager 队列与 channel 会话锁；WS steer/共享 turn 与后台占用的前置判定；GlobalProcessor 的正文/审批/命令分类与请求装配；AgentManager 的 per-thread 执行锁。离开模型时，Harness chunk 被 history/usage 观察器记账，再被投影成 UI 块；频道负责工具与文本的呈现边界，并发送开始、结束与失败状态。五道门都是真实存在的源码控制点，但大部分共享状态在进程内：多副本部署若不把连接与执行路由到同一进程，应把它当作不可直接假设的边界。

### 一个容易被忽略的兼容层

`project_stream` 还包了一个 `_with_session_auto_approve`：若线程的会话审批策略已经允许某工具，它会在流中续跑而不再次弹卡。这让“HITL 恢复”既有显式点击路径，也有策略驱动的自动恢复路径。排查请求时必须同时看这两种恢复来源，不能见到 `resume_hitl` 就认定是用户按了批准。另外，`AgentManager.stream` 的调用计数作用域在生成器结束前一直有效，它标记“有调用进行中”，与线程级锁的互斥目的不同；读源码时宜把这两者分别用于生命周期统计与并发保护，不把计数误当成取消信号。

## 10. 把链路放到多副本部署中再看一次

前面几节都假设接收帧的连接和执行 Harness 循环的在同一个进程里。这个假设对单机部署成立，却不是无条件的架构定律。旧导读已经指出：WS Hub、`SessionExecutionRegistry` 与正在等待恢复的异步任务保存在进程内；数据库 lease 只用于 channel 与 cron 等特定所有者，不是一个通用分布式队列（`../ai-open-source/octop.md:293`、`:303`）。把这个事实放回链路，可以推出三个具体后果，而不是一句“支持集群”的广告。

第一，连接亲和性影响的不只是推送。用户连到副本甲，入站帧在那里入队并取得该副本的线程锁；若另一个副本同时接受同线程的 HTTP 或渠道请求，它取得的是另一把锁。两边的运行可能都从检查点出发，都调用模型，都试图追加轨迹，最后只有一个结果符合用户以为的“排队”。因此扩容时需要把同一 Agent 的同一线程固定到同一活动执行者，或建立能转交执行的机制；只共享 SQLite 文件、只加一份 Redis 列表都不等于已经解决了运行中的锁、订阅者与取消信号归属。

第二，恢复审批不是“把数据库里的卡片读出来”这么简单。待审批记录可以持久化，别的副本或许能查询和展示，但暂停的图状态、await 点与恢复缓存属于创建暂停的那个进程。若该进程已退出，另一副本仅凭一条待决定记录不能凭空接上原来的图。源码和仓库约束因此提醒：待审批卡片可读，不表示跨副本恢复是通用能力；多实例若要支持，必须由有意的粘滞路由、所有者转发与陈旧记录清理共同保证。

第三，租约与队列解决的是不同问题。lease 保证某个 channel 或 cron 在一个时刻只有一个主张者，能避免两边同时启动同一后台任务；今天网页的一条普通 user_turn 并不因此自动得到全局排序。`ChannelManager` 的内存队列、steer 协调器与 per-thread 锁都依赖于被同一个事件循环消费。把这三者搬到多副本，必须为每种状态设计所有权；若只做进程内防护，就不能同时宣称任意请求可以落到任意副本。

这也给出了 Self 的学习边界：单进程方案可以把这些表、锁与上下文管理器读透，先得到清楚的状态机；确有扩容需求时，再按键选主或转发，并以两副本并发测试来证明，不要因为看到几个 lease 函数就删掉粘滞要求。最实用的检查清单是：同一 `(agent_id, thread_id)` 的两个请求是否一定由同一所有者串行？审批暂停的进程死掉后会发生什么？断线重连是否可能落到没有内存订阅者的副本？每答不清一个，就应把“多副本已支持”从结论退回为待验证假设。

把多副本分析写成可测试的不变量会更有用：同一线程任意两个并发请求，要么在入口被明确拒绝或转为 steer，要么被同一个所有者串行处理；不能出现两条都自称成功的完成事件。测试时不应只看日志里有没有“开始”，而要对比数据库中的消息版本、工具副作用次数与最终事件，并让两个入口同时到达。若只测顺序发送，进程内锁再正确也证明不了路由亲和性；若只测连接重连，则可能漏掉另一边没有共享的取消事件。先证明不变量，再决定是否需要引入外部协调服务，才是从源码出发的扩容顺序。
## 本章自检

<details>
<summary>1. 为什么 WebSocket 帧处理必须在继续 await 之前调用 hub.subscribe？</summary>

`push_to_thread` 对未订阅的连接会直接丢帧。线程上可能已有其他发送者或 steer 接纳在 yield 时推送；提前订阅才能成为这些后续帧的接收者。Hub 不是可靠队列，没有补发能力。
</details>

<details>
<summary>2. ChannelManager 默认有 4 个 worker，为什么同一 Dashboard 线程不会并发跑两次模型？</summary>

worker 在调用 channel.handle_inbound 前取得以 `(channel_id, session_key)` 为键的会话锁。WebSocketChannel 用 `thread:{thread_id}` 作为 debounce key，同线程的两个入站共享该锁；此外频道不批量合并 Dashboard user_turn。更深一层，AgentManager 也以 `(agent_id, thread_id)` 加执行锁。
</details>

<details>
<summary>3. `turn.started` 与 Harness 的第一个 token 之间可能发生哪些事？</summary>

Channel 推 turn.started 与用户帧后，GlobalProcessor.iter_turn_chunks 还要解析入站、检查命令/问题待答/短语、取或建 thread、装配模型与附件等，再进 project_stream 与 AgentManager 锁及 Harness 图。期间可能被 busy 拒绝、被作为 HITL 回答恢复，或根本没有 token 就 hitl_required。
</details>

<details>
<summary>4. 为什么有 `turn.ended` 还需要 `done`？两者能互换吗？</summary>

`done` 是 Dashboard/Harness 协议中的一轮内容终结信号，由 channel 循环/上层生成，供前端结束消息流；`turn.ended` 是 WebSocketChannel 的外层生命周期帧，在 finally 发出，带 turn_id、failed 或 hitl_paused。Steering、重开同一逻辑 turn（turn.resumed）时内部会有多个流边界，因此不能用一个 done 代替整个频道生命周期，也不能只看 turn.ended 判断历史持久化成功。
</details>

<details>
<summary>5. WS 显示“取消成功”后，哪些保证能下结论，哪些不能？</summary>

可由源码支持的是：协调器进入 cancelling、待发 steer 被 discard、向 AgentManager 和 session_executions 发出了取消信号，并会关闭流。不能自动推出：工具副作用已经回滚、checkpoint 完全回退、所有已生成 token 都被撤销、或者底层在接下来一毫秒内停止。需看显式 turn.ended 和具体持久状态。
</details>

## 延伸阅读

- `src/octop/api/routers/chat/ws.py:54–310`：连接、帧类型、入队、取消、弱续流。
- `octop-src/.venv/Lib/site-packages/octop_gateway/manager.py:100–115、275–322、772–880`：队列大小、worker、会话锁、批处理。
- `src/octop/infra/gateway/process/stream_project.py:87–295`：Harness chunk 到 MessageEvent 的投影。
- `src/octop/infra/gateway/ws/ws_channel.py:102–365`：Dashboard 流、steer 续跑、finally 清理。
- 相关章节：[Harness 运行循环](04-agent-harness.md)、[运行时中间件与审批](05-runtime-middleware.md)。
