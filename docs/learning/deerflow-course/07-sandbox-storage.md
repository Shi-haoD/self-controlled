# 沙箱、文件与持久化：路径之外的边界

模型说“写到 outputs”，磁盘却在哪里？重连之后，文件、检查点与运行记录各自靠谁记住？本章从虚拟路径、上传发布、artifact 句柄和沙箱租约出发，划清本地文件、计算隔离与持久化的边界。

读 DeerFlow 的文件系统，最容易犯的错误是把四个词当同义词：用户看见的文件、模型使用的路径、沙箱进程能接触的目录、数据库记住的状态。它们有关联，却不是同一份数据。一次写入可能只改了工作区，也可能进入检查点；一次取消可能中止进程，却把已发布的上传留在原处；删除一个沙箱实例更不等于删除该线程的全部产物。把这些区别当作本章的主线，比背目录名更有用。

## 先画分层：四种“记住”不要混为一谈

可以把一次对话涉及的状态分为四层。

| 层 | 典型载体 | 回答的问题 | 不保证什么 |
| --- | --- | --- | --- |
| 线程文件树 | 网关数据目录的 workspace、uploads、outputs | 用户和沙箱现在能读到哪些字节 | 谁有权读，或这些字节已经完成验收 |
| 图状态与检查点 | ThreadState、LangGraph checkpoint | 本轮消息、工具结果、产物路径、上传列表等是什么 | 把任意文件内容都存入数据库 |
| 应用持久化记录 | 运行记录、事件、租约、批次等表或文件 | 哪个 run 存在、谁拥有、能否终态提交 | 自动获得文件系统或模型的信任 |
| 沙箱实例与本地缓存 | provider 管理的容器、VM 或 LocalSandbox 对象 | 用哪个执行环境、哪些进程归它管理 | 目录内容永存，或实例就是权限证明 |

因此“落盘”至少有三种含义。工具写入 outputs 是写文件树；线程检查点记录这条路径或工具返回值是写状态；运行记录把某次执行推进到终态是写数据库。三者可以来自不同事务，不能因为其中一项成功就宣布另外两项也成功。反过来，取消执行后，部分已完成的写入当然可能仍在磁盘上。可靠系统需要幂等、可识别状态，而不是承诺回滚所有副作用。

判断一个功能该放到哪一层，也可以问三个问题。重启网关后必须恢复的、用于决定下一步调度的，应进入持久化记录或检查点；用户需要下载、模型需要读写的，留在线程文件树；可重建且只用于本进程并发协调的对象描述，放在内存，例如本地沙箱缓存和客户端引用计数。本章后面的清理规则，几乎都是这三类数据的不同寿命造成的。

## 真实目录树：从用户与线程推到虚拟路径

先看源码对主机侧目录的说明。以下引自 **backend/packages/harness/deerflow/config/paths.py:201–224**：

~~~python
    Directory layout (host side):
        {base_dir}/
        ├── memory.json
        ├── agents/                 <-- legacy shared layout (read-only fallback)
        │   └── {agent_name}/
        │       ├── config.yaml
        │       ├── SOUL.md  <-- agent personality/identity (injected alongside lead prompt)
        │       └── memory.json
        ├── users/{user_id}/
        │   ├── USER.md       <-- per-user profile (storage/retrieval via the user-profile routes)
        │   ├── agents/...    <-- per-user custom agents (current layout)
        │   ├── skills/...    <-- per-user custom skills
        │   └── threads/
        │       └── {thread_directory_name}/
        │           └── user-data/  <-- mounted as /mnt/user-data/ inside sandbox
        │               ├── workspace/     <-- /mnt/user-data/workspace/
        │               ├── uploads/       <-- /mnt/user-data/uploads/
        │               └── outputs/       <-- /mnt/user-data/outputs/
~~~

这段注释给初学者一条最可靠的阅读路线：先在主机找到某个用户、某个线程的 user-data，再把三个子目录分别映射成模型看到的虚拟路径。workspace 更像可编辑工作面，uploads 来自上传，outputs 是交付位置。它们都归同一线程的数据根，但用途不同，后续清理与展示也未必相同。注意注释上部仍保留 agents 旧共享布局的兼容说明，不能把旧路径当成当前所有用户数据的唯一布局。

base_dir 的优先级是构造参数、DEER_FLOW_HOME、项目回退目录 .deer-flow；容器内若有 Docker-out-of-Docker 挂载，还需要 DEER_FLOW_HOST_BASE_DIR 指明 Docker 守护进程所在主机如何看待同一目录，见同一文件 :226–259。用户 ID 与线程 ID 不是可以直接拼接的任意字符串。路径模块会验证或编码，例如把小写线程 ID 保留为目录名，把其他形式编码为带前缀的名字；外部用户标识经安全转换并加入摘要，避免不同原始 ID 撞进同一目录。教学时可以记住“主机路径来自经过规范化的身份”，不要自行用原始 user_id、thread_id 拼路径。

网关在把模型给出的虚拟路径折回主机时，有一道独立检查。**config/paths.py:624–641** 先要求 stripped 恰好等于 mnt/user-data 或以其加斜线开头，因此 mnt/user-dataX 不能冒充；然后对基目录和实际目标都求 resolve，最后用 actual.relative_to(base) 确认包含关系，失败就拒绝路径穿越。这个函数服务于网关侧的主机映射，不应被说成所有沙箱 provider 的唯一挂载实现。provider 自己声明挂载表，工具只处理虚拟路径，正是为了避免每个工具各写一套主机路径。

为什么强调这点？同一虚拟路径在不同 provider 后面可能是不同主机目录，甚至位于远端容器。若工具绕过挂载表，直接把虚拟路径当本地路径打开，在开发机可能偶然能用，部署后必然失真。目录结构是协议的一部分，挂载表是该协议到具体执行环境的适配层。

## SandboxProvider：文件、身份与执行不是同一个对象

**backend/packages/harness/deerflow/sandbox/sandbox_provider.py:106–123** 定义的抽象生命周期很克制：acquire 返回沙箱 ID，acquire_async 把同步获取放到工作线程；真正的文件操作另由 Sandbox 对象提供。:181–195 的 get_scoped 必须是不阻塞的内存查询，默认直接返回 None 而不是猜一个同名实例；调用者拿不到已确认归属的就走规范 acquire。这体现一条原则：持久化的 sandbox_id 是线索，不是所有权凭证。

身份是二元组 user_id、thread_id。**sandbox/identity.py:39–51** 的 derive_sandbox_scope_token 用 sha256(user_id 与 thread_id、冒号连接) 的前 16 位小写十六进制串生成远端范围标识，并把签名固定为关键字参数，避免参数顺序颠倒。它是可复现的名称，不是加密授权令牌；源码明确警告更换分隔符、摘要或截断长度会让既有远端资源找不到。形如 16 位十六进制只验证形状。工具每次调用先通过 sandbox:execute 权限门，才能复用已存 ID 或获取新实例，不能因为检查点里有一个 ID 就认定当前用户有权限。

引用计数决定何时释放，而不是某次 HTTP 请求结束就拆环境。运行中的 lead、子代理、网关文件请求、渠道上传都可能是同一客户端的使用者。进程内 SandboxLeaseManager 持有这些使用者计数，计数归零才走 release；另有跨实例的所有权租约决定哪个网关能回收，两者不能混写。取消一个使用者的命令时，应只发信号给属于该 lease owner 的受管进程，再排空工作；不能误杀同一沙箱里其他委派的任务。进程内 get 不查数据库、不做网络 I/O，持久化和网络访问发生在 acquire 路径，以免阻塞运行事件循环。

### 本地 provider：同一契约下的纯文件适配器

**sandbox/local/local_sandbox_provider.py:38–71** 开宗明义：旧实现给全进程一个 local 单例，无法按线程隔离 user-data 映射；现在按线程产生 LocalSandbox，并保留 thread_id 为空的通用 local 供旧调用和测试使用。:73–84 的 supports_agent_skill_isolation 取决于当前是否允许宿主 bash。如果读取配置失败，它返回 False，不能因读不到策略就把宿主进程当成隔离边界。这句话在安全章节尤其重要。

本地映射的构造在 **local_sandbox_provider.py:350–381**：/mnt/user-data 父路径指向线程 user-data，下面是 workspace、uploads、outputs 三个具体映射，另有 /mnt/acp-workspace；它们标记为可写。更长的子路径优先匹配，所以列父目录和写具体文件都一致。provider 还会构建只读的技能投影挂载，并拒绝与保留前缀冲突的自定义挂载。不要把这个映射表理解成操作系统安全边界：LocalSandbox 是受约束的文件操作实现，不是内核命名空间。官方指南强调本地 provider 只提供文件能力；要执行代理 shell 命令，需要配置单独的 execution provider，宿主 bash 的可用性还受额外开关与检查约束。把“逻辑路径改写成线程目录”误讲成“任意命令都被容器隔离”，是源码课程里必须避免的漏讲。

缓存也同样不是永久存储。**local_sandbox_provider.py:525–554** 在锁内比较映射，映射变化就重建对象；改用 OrderedDict 的 move_to_end 和默认上限 256 做最近使用淘汰。:579–588 的 release 故意为空：本地对象没有容器资源要销毁，保留缓存可让跨轮的文件反向解析提示继续使用，网关的 SandboxMiddleware 因此不在每轮结束释放它；只有淘汰、reset 或 shutdown 会丢对象。即便对象丢了，线程文件仍在磁盘，下一次 acquire 重建映射即可找到。这个例子完美说明“释放运行句柄”“驱逐缓存”“删除文件”是三件事。

## 上传：完整发布，拒绝覆盖，删除有边界

上传最容易只看成 multipart 保存。源码实际考虑的是并发、可见性和宿主-沙箱两份副本。**backend/docs/FILE_UPLOAD.md:25–38** 说明默认批次最多 10 个文件、单文件 50 MiB、总量 100 MiB，超限返回 413；取消上传会清理本次创建的文件，但已在进行的转换操作要完成后再释放租约。保留的 .upload 临时命名会先验整批拒绝，包含末尾点、空格或冒号别名、大小写变体等平台混淆；不安全名字可能被跳过并在结构化结果报告，HTTP 200 不代表每个文件都成功，调用者必须逐项读 files 与 skipped_files。

发布规则在 **backend/packages/harness/deerflow/uploads/AGENTS.md:18–36** 中概括得更直接：新名字不能覆盖已有上传，先写 staging 再发布终名；用原子 no-replace link 竞争，输了的重试加后缀。源文件只打开并捕获一次，重试读该私有捕获，避免重试期间用户把调用者的路径换成另一份内容。发布不复制源权限位，源时间戳在发布后设置，检查绑定打开的描述符。这样另一个线程读到的名字要么不存在，要么已是一份完整字节；不会读到只复制了一半却被当作正式文件的上传。

转换是另一条可选支路。**FILE_UPLOAD.md:137–153** 指出 auto_convert_documents 默认 false，因为不可信 Office 或 PDF 在网关中解析会增加攻击面。打开后，Markdown companion 与原文件同目录；归属证明不靠同名，而在挂载范围外的 upload-companions 记录中保存源文件、伴生文件及身份信息。时间戳匹配只能帮助识别普通编辑，写入者有权限时还可恢复时间戳，因此它不等于内容完整性或可信认证。没有记录的遗留伴生文件不作大纲依据。安全讨论里应把“解析可选”“归属可核对”和“内容可信”分开。

模型上下文并不每轮带全部历史文件。同一个文档 :155–180 说明上传中间件只把当前 HumanMessage.additional_kwargs.files 注入当前上传清单，历史文件通过列文件工具按需查；历史列表另有快照游标与变化错误，游标不是授权令牌。文件副本也有所有权：先把线程目录作为网关权威副本，远端 provider 需要同步，跨挂载共享等配置可跳过某些同步，代价是错误配置下沙箱看不到或看到旧副本。因此“上传成功”应再分清网关已保存，以及执行环境是否可见，不应只看一个总成功标志。

## Artifact：路径、句柄、交付与共享是四种东西

| 名称 | 是什么 | 如何被使用 | 不应误解为 |
| --- | --- | --- | --- |
| ThreadState.artifacts | 产物路径字符串列表 | 前端展示、共享产物回执合并 | 所有文件的索引，也不是密钥授权 |
| tool_artifacts | 工具结果引用的确定性短句柄及原始引用 | 模型跨压缩仍可解析文件、URL 或远端任务 | URL 可访问性或文件存在性证明 |
| present_shared_artifact | 从同用户另一线程 outputs 验证并复制到当前线程 | 显式交付已确认字节 | 把对象 URL 当权限边界，或覆盖已有文件 |
| uploads 与 artifacts 文件本身 | 真实磁盘字节 | 下载、继续处理、对外交付 | 因为状态里出现路径就一定是受信文件 |

先看工具句柄。模型读了一份很长报告，随后上下文压缩把繁琐输出变成摘要；如果摘要丢掉精确文件名，后面再让脚本处理就凭记忆猜。**backend/packages/harness/deerflow/tools/artifact_registry.py:106–118** 的 generate_handle 用线程、工具调用和引用序号构造确定性种子，取 sha256 前 8 位加 art_ 前缀。注释说明短哈希是标识符，不是凭据；消息 ID 区分跨回合复用的 provider 调用 ID，压缩后仍可保持稳定，所以同一引用可重新找到句柄。

**agents/middlewares/artifact_capture_middleware.py:87–128** 在 before_model 扫描尚未处理的 ToolMessage，把引用抽成 ArtifactEntry，记录线程、产物类型、显示名、real_ref 等；每个结果以消息和出现次数形成处理标记，避免轮轮重复；达到 max_entries 时追加裁剪指令，由 reducer 合并。它是模型调用前的状态钩子，不把原 ToolMessage 包成 Command，以免破坏工具返回契约。:137–198 还会扫描后续 AI 消息的 tool_call 参数，标出哪些句柄被消费，供投影显示；未解析的句柄有一次重试，不存在的最终稳定为已处理，防止每轮空转。

到了工具执行前，**artifact_resolution_middleware.py:61–101** 才把参数里的 art_ 句柄替换回真实引用。若出现未知或过期句柄，直接返回结构化错误 ToolMessage，不调用原工具，并在文案里提示句柄只在本地 agent 有效、不要猜替代引用。替换发生在本次请求的参数副本上，不是改写历史里的模型输出。自然语言摘要即使失真，保存下来的结构化引用与限定在本线程的解析规则仍可工作。这不是允许任意 URL 变成新权限：解析回原字符串只解释引用，真正执行下载、读文件仍须过工具原有的授权边界。

再看面向用户的交付。**tools/artifact_handoff.py:23–83** 限制共享源为 POSIX 常规文件、最多 2 MiB，路径必须留在源线程的 /mnt/user-data/outputs；用目录描述符逐级 O_NOFOLLOW 打开，拒绝符号链接改写目标，再用前后 stat 检查同一次读取期间文件没变形。:88–105 将实际字节 sha256 与调用者期望摘要比对，还验证目标 outputs 目录属于当前线程和当前用户。发布先在目录内写临时文件、flush、fsync，再在目录锁和 no-replace link 下放到终名；若文件已存在不会被替换，字节或元数据变化会保留旧文件并报错。:150–170 的 present_shared_artifact 在成功后才会把路径并入当前线程 artifacts。这是“显式交付”而不是“打开旧线程目录随便读”的理由。

另外不要把这套本地产物处理与远端快照协议混淆。sandbox/artifact_snapshot.py:16–18、131–183 为支持相应能力声明的 provider 提供有界读写与发布：最大 2 MiB，每块 49152 字节，描述符限定、拒绝链接与硬链接计数异常，跨块核对文件身份；远端错误不把路径或 shell 诊断原样回给任务。它解决的是“怎样安全取回或投放字节”，不意味着所有 provider 都自动实现，也不意味着网关能删除任意远端文件。读源码时应先看 provider 能力声明和调用路径，再判断某个部署是否启用。

## 账本放在哪：数据库、检查点、事件各司其职

**config.example.yaml:2933–2995** 的配置注释给出很实用的三个概念。database.backend 可选 memory、sqlite、postgres：memory 不做持久化，sqlite 面向单机，postgres 面向多实例。省略或空 database 默认是 sqlite，数据目录示例为 .deer-flow/data，同一个 deerflow.db 可同时承担 checkpointer、Store 和应用数据，并采用 WAL。这里说的是默认配置与职责，不是声称每一张表、每个 event backend 都强制放进这一文件；事件等仍有自己的 backend 配置。:2948–3050 也可见实际 SQLite 默认段。

若另有独立 legacy checkpointer 或 Store 配置，它优先于 database 中对应的角色；database 仍可为应用记录服务。源码注释还警示，PostgreSQL 的 schema 设置只是创建新表并设定 search_path，不会迁移旧数据。更换 schema 后若忘记搬 checkpoints、checkpoint_blobs、checkpoint_writes、checkpoint_migrations、store、store_migrations 以及 alembic_version 等依赖，重启可能看到空检查点或重放迁移。这个旧账本没有消失；它只是不再被新连接读到。运维排障时先确定“哪个库、哪个 schema、哪个角色”比直接问为什么历史对话空了更有效。

应用记录要解决并发所有权。persistence/AGENTS.md:66–85 概括了要义：扫描候选不会授予执行权，拿到行锁后要重新检查状态和租约，以数据库时钟判断是否过期；受 owner 约束的写必须同时满足 owner 和 live lease；续租只改到期时间，不碰 updated_at，也不能覆盖穿插进来的取消。持久化记录写 JSON 用同一套安全编码，避免 SQLite 接受而 PostgreSQL jsonb 拒绝的 NaN、Infinity。锁策略也因方言不同：SQLite 的写事务会锁整个库，不能拿它包住慢速文件或网络工作；PostgreSQL 才可用行级跳过已锁行等策略。课程不必要求读者马上会写 repository，但应该知道这些约束正说明“记录运行成功”是受所有权保护的提交，不是覆盖一个字符串。

## 清理：删哪些，不删哪些，如果中途失败怎么办

把清理写成清单而不是“调用 shutdown 就干净了”，更接近源码。

| 动作 | 立即影响 | 不应推出什么 |
| --- | --- | --- |
| 取消当前工具命令 | 向属于该 owner 的运行进程发信号，再排空 | 已发布文件、数据库运行记录自动消失 |
| 释放进程内沙箱引用 | 使用者计数减一，归零才可能回收实例 | 每次对话结束都删线程目录 |
| 本地 LRU 淘汰或 reset | 丢掉内存中的 LocalSandbox 对象 | 主机 workspace、uploads、outputs 被删 |
| 删除某个上传 | 处理主机文件与远端副本的边界，原文件删除不等于伴生文件删除 | 所有引用同一文件的历史消息或共享副本被删 |
| 删除线程 | 由线程生命周期统一处理检查点、目录、远端存储等 | 可静默跳过远端删除失败并宣称完成 |
| 清理失败 | 保留可重试证据或资源注册，重试/排障 | 应通过吞异常来维持一个漂亮的成功响应 |

两个源码细节值得记住。其一，本地 release 不删文件，也不会主动清缓存，原因和寿命已如上文。其二，远端 provider 在 SandboxProvider:197–211 暴露 delete_thread_upload 与 delete_thread_storage 钩子：线程删除时，provider 可能持有主机目录之外的副本，这些副本删除失败应向外报告，使删除可重试，而不是把数据库行删了就遗忘资源。网关与 providers 各有职责，不能凭本地开发看到的同一目录推断远端也只需删主机文件。“删除动作可重试”还要配合幂等和所有权检查，避免两次删除碰到新创建的同一名字资源。

## 从源码到本地实验，再到 Self 的取舍

若要在自己环境观察这套边界，优先做低风险、不调用付费模型的实验。只读配置，确认 DEER_FLOW_HOME 指向哪里，打印 owner context 下解析的目录与挂载表；创建一个线程，分别向 workspace、uploads、outputs 写测试文件，检查主机路径和虚拟路径的一一对应；用包含 ../ 的代理路径请求，观察边界校验拒绝，而不是声称某些白名单清理脚本证明安全。重连后比较文件与 ThreadState.artifacts，再查对应 run 记录。若要测试上传，使用小文本和刻意重复的文件名，核对“不覆盖、新后缀、跳过项”的输出；不要用不可信文档测试自动转换，更不要把真实凭据放入 sandbox.environment 或环境变量。最后可释放一次内存引用，确认文件仍在，再在专用临时线程验证删除路径，避免把生产数据线程当实验对象。

对 Self 学习中心的可迁移经验有四条。第一，把逻辑路径契约独立于 provider，有一个挂载解析点，错误翻译回虚拟路径，避免模型看到主机位置。第二，上传与产物交付都先暂存、完成后原子发布，且不覆盖既有同名内容；这是可测试的好模式。第三，用引用句柄保存跨压缩的定位信息，但明确它是数据，真正访问仍授权。第四，分别设计进程生命周期、缓存与数据删除，提供幂等清理和失败重试。不要照搬的是：把所有“文件工具”误认作强隔离；在未核实配置情况下承诺同 SQLite 多副本安全；或把本项目的默认路径当成 Self 自己的规范。Self 可以借鉴分层和验收方式，具体边界应由它自己的威胁模型、存储后端与部署拓扑决定。

**本章自检**

<details>
<summary>1. 为什么主机路径解析函数不能当成所有沙箱 provider 的唯一挂载实现？</summary>

它服务网关侧从 /mnt/user-data 到本线程主机 user-data 的解析；provider 自己声明挂载表，工具只认虚拟路径。远端 provider 的目录甚至不在网关主机，因此应核对 provider 契约而非假设同一种实现。

</details>

<details>
<summary>2. 本地 provider 的 release 为空，是否意味着释放接口失效？文件何时会真的被删除？</summary>

不是。本地对象没有远端资源要销毁，保留缓存可让反向解析提示跨轮使用，SandboxMiddleware 不每轮调用它。LRU 淘汰、reset 或 shutdown 只是丢对象，不删线程文件；真正删除线程文件由线程删除或显式清理完成，并受生命周期规则约束。

</details>

<details>
<summary>3. 上传返回 HTTP 200，为什么还不能说每个文件都可用？</summary>

保留名会先验整批拒绝，其他不安全名字可被跳过并在 skipped_files 报告；混合批次可以整体成功但含跳过项。此外网关保存、远端同步、自动转换是不同步骤，必须按响应字段和配置分别核对。

</details>

<details>
<summary>4. 工具句柄 art_xxxxxxxx 能否代替用户授权，或用于访问别的线程的产物？</summary>

不能。它由线程、调用等生成，是短标识而非凭据，且只在本 agent 的已有工具引用中解析。目标文件是否可读、工具是否被允许，仍由原权限与路径规则决定。跨线程正式交付要经过 present_shared_artifact 的归属、摘要和字节验证。

</details>

<details>
<summary>5. 为什么删掉一个运行的沙箱容器，仍不能保证该线程的数据全部删除？</summary>

容器只是执行环境；主机线程目录、检查点与应用记录分别存在，provider 也可能有主机之外的副本。取消、释放引用、缓存淘汰、删上传与删线程影响不同的数据，远端删除还可能失败并需要重试。

</details>

**延伸阅读**

- 源码根的 backend/docs/FILE_UPLOAD.md：上传限额、发布、伴生文件、同步与删除。
- 源码根的 backend/packages/harness/deerflow/sandbox/AGENTS.md：虚拟路径、身份、租约、取消和环境策略。
- 源码根的 backend/docs/THREAD_LIFECYCLE.md 与 backend/docs/checkpoint-retention-contract.md：线程生命周期和检查点保留。
- 源码根的 backend/packages/harness/deerflow/persistence/AGENTS.md：数据库方言、锁、租约与受所有权保护的写。
- 本课程上一章「模型调用」与下一章「安全实践」：理解工具调用回执和多租户信任边界。
