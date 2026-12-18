# 07 文件与存储：工作区、会话、上传和沙箱各归谁管

模型回答写进哪里，用户上传的图片又放在哪里，删掉一个专家是否就清空一切？这一章把 Octop 的数据库、工作区文件、会话检查点和可选沙箱分开，依据源码说明路径规则、容量限制与隔离边界。

> 本章仍以 `octop-src` 为根：Octop 主干代码在 `src/octop/`，运行时 `octop_harness` 与可选沙箱在 `.venv/Lib/site-packages/`。重点阅读 `src/octop/infra/backend/resolver.py`、`src/octop/infra/agents/workspace/dir.py`、`src/octop/api/routers/uploads.py`、`src/octop/infra/db/pool.py` 与 `octop_harness/backends/workspace.py`、`docker_sandbox.py`。本章是静态核对，不是数据保留或删除验收。

## 先把“存储”分成四本账

“文件存在哪里”不能只有一个答案。同一个助手看似连续的体验，背后至少有四类持久化对象，它们的生命周期、访问入口和清理方式并不相同。把它们混在一起，会导致备份遗漏、删除不彻底或误以为所有文件都在工作区里。

| 账本 | 典型内容 | 所在位置与入口 | 关键事实 |
| --- | --- | --- | --- |
| 控制面数据库 | 用户、Agent 记录、线程、消息投影、任务、配置 | Octop 的 SQLite 或 PostgreSQL；`src/octop/infra/db/` 与各仓库 | 管理关系与状态，不是 Agent 文件工具的普通目录 |
| Agent 内容工作区 | `SOUL.md`、技能、用户上传附件、工具生成文件 | 由 `BackendWorkspace` 背后的后端读写；本地、挂载或远端实现不同 | 路径是后端语义，不等于宿主机上唯一的绝对目录 |
| 宿主运行时持久化 | 图 checkpoint、记忆数据库或 JSONL、会话日志 | 真实文件句柄或数据库由宿主管理，通常位于工作区系统目录或记忆后端 | `BackendWorkspace` 文档明确把需要数据库语义的持久化排除出普通文件门面 |
| 沙箱内部文件系统 | 容器里的技能、工具产物与命令写入 | Docker 后端的容器文件系统 | 可能使用相同绝对路径字符串，却与宿主工作区是两份树，不自动共享 |

`octop_harness/backends/workspace.py:1-11` 的模块说明非常有辨识度：L1 的 Agent 可见或使用的文件都通过 `BackendWorkspace`；但记忆数据库、日志、JSONL 对话与 checkpoint 等需要真实操作系统文件描述符或数据库语义的本地持久化，明确不在这层普通文件门面内。所以不能因为二者都在工作区目录下，就假定用同一个 `Path.write_text` 读写它们。Octop 的仓库约定是：工作区**内容文件**走 `agent.workspace`，不要直接操作 `~/.octop/agents/<id>/`；内部系统文件则有宿主自己的路径助手。

数据流可先概括为下面的关系；箭头表达读写关系，不表示这些地方共用同一个文件系统。

```mermaid
flowchart LR
    U["浏览器或 IM 上传"] --> A["uploads 路由与 inbound_store"]
    A --> W["BackendWorkspace 门面"]
    W --> B1["本地/挂载后端"]
    W --> B2["远端对象存储等后端"]
    W --> B3["Docker 等沙箱后端"]
    T["Agent 工具与技能读取"] --> W
    H["HarnessAgent 图运行"] --> C["Checkpoint 存储"]
    H --> M["记忆与 JSONL"]
    I["Octop 线程/消息服务"] --> D["SQLite 或 PostgreSQL"]
    D --> I
    W -. "普通内容文件" .-> H
```

## 工作区里的两套命名：可见内容与系统文件

在 Octop 默认工作区中，系统文件前缀由 `src/octop/infra/agents/workspace/dir.py:37` 的 `DEFAULT_SYSTEM_FILES_PATH = ".octop"` 定义。`host_system_dir()` 在该配置存在时返回 `workspace_dir / prefix`，没有前缀才回工作区根（同文件 `:883-885`）。因此读源码时必须区分工作区根的 `skills/`、根下的 `.octop/skills/`、以及运行时 checkpointer 自己管理的数据库。

| 对象 | 默认或兼容位置 | 写入与读取规则 |
| --- | --- | --- |
| 标准系统目录 | `{workspace}/.octop/` 下有技能、子智能体、会话相关系统树 | `BackendWorkspace.system_rel()` 把逻辑系统路径映射到内部前缀；正常写只用标准位置（`octop_harness/backends/workspace.py:511-534`） |
| 旧版工作区根布局 | 工作区根 `skills/`、`agents/` | `system_read_roots()` 在配置前缀时先返回旧根、再返回标准根，供读取合并时让标准树在 slug 或名冲突上胜出；不是鼓励双写 |
| 旧版认证目录 | 工作区根 `.octop-auth` | `agent_auth_dir()` 在旧目录非空且标准 `.octop/auth` 为空时回退旧目录，否则用标准 `prefix/auth`；因此不能把旧目录当成仍在使用的唯一位置（`src/octop/infra/agents/workspace/dir.py:888-902`） |
| 图 checkpoint | 默认兜底为宿主系统目录下 `checkpoints.sqlite`；启用记忆集成时可能复用 Memory 实例 | 实际解析顺序见 `octop_harness/agent.py:2146-2180`；配置可以显式提供实例或关闭 |
| 对话或记忆 JSONL | 记忆运行时支持 `system/sessions` 作为默认 JSONL 目录 | `octop_harness/memory/runtime.py` 中按会话日志开关装配；是否开启及实际文件保留取决于配置，不能从目录存在推断开启 |

把旧版目录保留为“读取兼容”很重要：它解释了为什么升级后的线程仍可能读到原先根下的技能，却又不会把新安装的技能重新写回两边。做存储迁移时最大的错误，是看见旧目录非空就判断它仍是权威写入点，或者手动同时写两处，最后在冲突时得到不确定结果。源码明确写出标准前缀优先的合并语义（第 521 至 534 行），应按层处理而不是自行发明复制规则。

这里的“默认工作区在哪”还要留给部署配置回答。Docker 后端文档说 Octop 默认工作区是 `{OCTOP_HOME}/agents/<id>/`，但强调实际是宿主传入的值，不是运行时硬编码（`octop_harness/backends/docker_sandbox.py:3-12`）。所以准备备份脚本时不能只抄一个目录模板；应先读配置与 Agent 持久化的工作区值，并检查它指向的是否是挂载或远端后端。

## 源码走读一：默认后端为什么分 Windows 与 POSIX

`src/octop/infra/backend/resolver.py:24-31` 给出默认后端的构造：

```python
if os.name == "nt":
    return {
        "type": "local_shell",
        "root_dir": str(workspace_dir.resolve()),
        "virtual_mode": True,
    }
return dict(DEFAULT_BACKEND_SPEC)
```

文件开头的说明解释了原因：POSIX 上这与 Harness 的 `DEFAULT_BACKEND_SPEC` 一致，是宿主根起的虚拟路径；Harness 随后用 composite 挂上 artifacts 根。但 Windows 上根 `/` 会落到进程当前盘符的根，常常不是工作区所在盘，于是 deepagents 的虚拟路径检查会把工作区路径判成“在根目录之外”，表现为全部路径报 `outside root directory`。因此 Windows 默认把 `local_shell` 的 `root_dir` 限制到解析后的工作区，并继续启用虚拟模式。

同文件第 34 至 66 行的 `windows_neutralize_host_root()` 则处理另一种输入：仪表盘把“宿主根”保存成 `/`、`\` 或 `C:/` 这类根标记时，在 Windows 把本地或 filesystem 规格的 `root_dir` 改写为工作区。它**只**动顶层本地规格或 composite 的 `default`，不改用户显式选择的路由子后端；显式的真实子目录（例如 `D:/octop-data`）也不是这个 sentinel，不会被重写。这段代码告诉我们：Windows 路径不是简单替换斜杠就完，虚拟根、进程盘符和用户显式挂载必须区分。

这段兼容并不只影响界面显示。对上层而言，“相对路径正常”可能恰恰依赖 Windows 的默认根改写；自建调用若绕过 `resolver` 自行构造 `local_shell`，就可能在不同盘符机器上遇到同一个错误。可以迁移的是“为默认值做 OS 特判、测试 Windows 和 POSIX、在解析层集中改而不是每个工具里改”的设计；不必连每一条具体的宿主根哨兵规则都照抄。

## 路径边界：约束的是相对解析，不是所有绝对路径

读 `BackendWorkspace.resolve_path()`（`octop_harness/backends/workspace.py:601-637`）比读一句“沙箱保护工作区”可靠。它先按首字符分流：以 `~` 开头的路径会 `expanduser().resolve()`；以 `/` 开头的路径先加系统前缀映射，再走后端的绝对路径解析；其余相对路径会先映射系统文件前缀，非沙箱后端则拼到 `workspace_dir` 后 `resolve()`，再以 `Path.relative_to()` 确认仍在工作区，否则抛 `PermissionError("path ... is outside workspace ...")`。

因此“相对路径不能靠 `..` 逃逸”是有源码依据的；但不能扩大为“所有绝对路径都被工作区关住”。绝对路径按后端的 `virtual_mode`、`root_dir` 或远端挂载解释，`~` 还会展开为用户主目录路径。默认 POSIX 后端本身就是宿主根起的虚拟路径，Windows 默认才收窄到工作区。真正的工具执行隔离还取决于后端类型：模块开头 `:29-32` 明确指出，shell 对齐是另一条路径；只有 Linux、虚拟模式、非宿主 `root_dir` 且可使用 `bwrap` 等条件才可能形成目录 jail，其余 `HarnessLocalShellBackend` 更多是保守地翻译路径并从宿主工作区运行。把文件 API 检查当成进程级沙箱，会严重高估隔离。

系统前缀的映射也发生在路径解析层，而不是每个工具单独记得加 `.octop`。例如相同逻辑路径可能按前缀保存；读写助手还会查旧布局以兼容历史数据。安全的做法是所有内容 I/O 都经过同一门面与它配置的后端，而不是某个路由自己用字符串拼接目录后 `open()`。这也解释了为什么 Octop 的 `AGENTS.md` 把“不要按 backend 类型或 `virtual_mode` 在各路由里分支”列为边界：路径规则属于统一层，而不是 UI 层。

## 源码走读二：上传怎样落到 `inbound/`，又为什么带时间戳

上传路由 `src/octop/api/routers/uploads.py:59-87` 先通过 `current_user` 与 `require_running_workspace(agent_id, ...)` 取得运行中的工作区；读取 `server.services.config.max_upload_bytes`，缺失时退回 `upload_mb_to_bytes(DEFAULT_MAX_UPLOAD_MB)`，然后把有上限读取的字节、文件名与媒体类型交给 `save_attachment()`。默认上传上限常量在 `src/octop/config.py:17` 是 100 MB；`config.py` 还限制可配置范围，但具体部署值以运行时配置为准。

`src/octop/api/common/attachments.py:52-68` 的 `save_attachment()` 有一个容易误读的细节：它接收 `owner_id`，函数体却显式 `del owner_id`，注释说访问控制在下载时的 JWT 与 Agent 范围检查。随后调用 `write_inbound()`，返回 `StoredAttachment`，其中 `data_path` 是工作区相对路径。源码把“上传时是哪个用户”与“这份文件之后谁能下载”分成两个检查点；不要据此说保存附件没有归属，但也不能仅凭 `owner_id` 字段就认为它具有独立的数据级访问控制。

具体落盘在 `src/octop/infra/gateway/media/inbound_store.py:436-459`：

```python
"""Persist bytes under ``inbound/{unix_ts}_{original}``."""
validate_inbound_size(data, max_bytes=max_bytes)
normalized_type = validate_inbound_media_type(media_type, filename)
display_name = sanitize_inbound_filename(filename)
if not Path(display_name).suffix:
    display_name = f"{display_name}{inbound_extension(display_name, normalized_type)}"
stored_name = build_timestamped_inbound_name(display_name)
path = await _unique_inbound_path(workspace, stored_name)
await workspace.aupload_bytes(path, data)
```

`sanitize_inbound_filename()` 在同文件 `:396-404` 取路径最后一个片段、把危险字符替换为下划线、去掉首尾空白与点，最长 180 字符并保留后缀，空名回退 `upload.bin`；它保留中文等显示名称。时间戳负责让不同时间的同名上传有不同名字；`_unique_inbound_path()` 对仍存在的冲突依次尝试 `stem-2`、`stem-3` 等，直至 999，不静默覆盖。规则的有效前提还包括前一步的媒体类型验证与大小检查；只复制改名函数而不检查类型、上限或路径边界，会漏掉整条防线。

路由还会在保存后调用 registry 的 `schedule_workspace_archive(agent_id)`（如果该环境提供）。这说明**一次上传可能触发异步工作区归档**，因此“写文件”与“备份已经完成”不是同步同义；源码读到的是调度入口，归档延迟、失败和保留天数不在本章审计范围。预览与下载链接由 `dashboard_inbound_preview_url()` 按媒体类型生成，指向受 JWT 保护的 Agent 媒体预览或工作区下载路径（`src/octop/api/common/attachments.py:35-49`）；这些是给仪表盘 UI 的 URL，注释明确说“not for LLM”。模型若需要读取，仍应通过可用的工作区工具按其路径处理。

## 数据库：控制面的一致性与 SQLite 的取舍

`src/octop/config.py:45-46` 的默认驱动是 `sqlite`，文件名 `octop.db`；同时也支持 PostgreSQL（`src/octop/infra/db/pool.py:1-32` 的 `DatabasePool` 协议）。物理布局不同，表结构则由成对的 SQLite 与 PostgreSQL 迁移维护。读取 `src/octop/infra/db/migrations/` 可见编号到 034 的迁移文件；这只证明快照内有一组迁移文件，不等于某个运行实例的 schema 版本，也不等于所有历史迁移都可在任意时刻重复运行。

SQLite 连接并不简单地“每次查询新开一个连接”。`SqlitePool` 文档直接称它为 `Single shared SQLite connection guarded by an RLock`（`src/octop/infra/db/pool.py:35-63`），并设置 `check_same_thread=False`、`isolation_level=None`、`PRAGMA busy_timeout=30000`、`foreign_keys=ON`、`journal_mode=WAL`。新文件在 POSIX 创建时 `chmod 0o600`；Windows 上 `synchronous=NORMAL`，其他平台保持默认 FULL。源码注释说明这是为了减少 Windows 上每条自动提交都 fsync 的成本，但同时也承认系统崩溃可能丢最后事务。这些是配置事实，不是对备份和耐久性的保证。

事务实现用 `BEGIN IMMEDIATE` 先拿写锁，异常时 `ROLLBACK`（`src/octop/infra/db/pool.py:76-92` 附近）。注释指出，如果先读后写、发起时才争取写锁，另一个连接可能已在中间提交，随后 SQLite 会立刻报 `SQLITE_BUSY_SNAPSHOT`，不让它按 busy timeout 等待。先占写锁让竞争方等待、成功后统一提交，是此处在 SQLite 并发场景下选择的具体策略。对开发和二次维护的意义是：不能随手绕过事务边界执行多步写入，也不能以为把 timeout 设大就自动解决所有写冲突。

读文件还有一套独立的返回约定。`BackendWorkspace` 的类文档写明 `read_text` 与 `exists` 是故障时软返回，而 `write_text` 与 `upload_bytes` 会抛异常（`octop_harness/backends/workspace.py:481-485`）。因此，读到 `None` 可能表示文件不存在、读取失败或后端不支持，并不总能区分；写入失败却不能静默忽略。二次开发时应沿用异步接口的 `await adownload_bytes` 或 `aread_text` 并处理异常，而不是把“没读到”当成空内容再覆盖写回；这也是为什么章末自检强调先判断返回语义，再决定重试或报错。若代码需要区分远端延迟与真正缺失，应查对应后端能力或补充显式状态，而不能在宿主层凭猜测把 `None` 改成空字符串。

控制面库保存聊天历史读模型。例如 `src/octop/infra/db/migrations/010_thread_message_projection.sql:7-27` 建立 `thread_messages`：以 `thread_id` 外键关联线程，并有 `seq`、`role`、`message_json`、`created_at`，线程删除时可级联；同迁移还建立线程历史投影状态表。它是数据库里的消息归档与 UI 投影来源之一，不是 LangGraph checkpoint 表。图执行的状态恢复靠 checkpointer；页面读历史则可能来自这些消息归档与投影。排查“模型记得刚才工具结果，但刷新后 UI 少了一条”或反向现象时，应沿两条链路分别查，而不能先断言数据库丢了。

## 会话与 checkpoint：同一工作区，不等于同一份状态

`HarnessAgent._resolve_checkpointer()` 的解析顺序写在 `octop_harness/agent.py:2146-2163`：配置是 `False` 就明确关闭；是实例就使用它；启用记忆集成并构建了 Memory 时，复用 Memory 这个 checkpointer；否则退回 `AsyncSqliteSaver`，路径是 `_host_system_dir() / "checkpoints.sqlite"`。默认路径创建目录并在失败时记 warning、返回 `None`，此时上层可能退回内存默认。因此不能把 checkpoint 当作无条件存在的持久文件。

图 checkpoint 与聊天记录的作用不同：前者供同一 thread 的暂停点恢复、状态续跑，后者是带 SQL 序号的展示或归档读模型。`HarnessAgent` 另外提供针对 thread 的 history、删除等宿主接口；删除 checkpoint 的操作在 `octop_harness/agent.py:884-926` 附近按 saver 能力分支，可能不支持删除并抛 `NotImplementedError`。学习时要特别关注这种“接口存在但 saver 能力不保证”的声明，不要在清理脚本里假设所有存储都支持同一种删除语义。

记忆与会话日志有独立的运行时配置。`octop_harness/memory/runtime.py` 根据 `memory_enabled`、`session_log_enabled`、`memory_jsonl_enabled` 决定是 JSONL、记忆服务、两者或都不启用；默认 JSONL 目录在系统 `sessions` 路径下。也就是说，一个 Agent 可能只有 JSONL 记录，也可能只有 Memory，或两者都有；本章不假定任一部署采用默认组合。若要备份、出清或审计，应先看这些开关，而不是凭扩展名或目录名探测。

## Docker 沙箱：相同路径文本，两套文件树

可选 Docker 后端在 `octop_harness/backends/docker_sandbox.py:1-32` 的文档中给出了最清楚的边界：宿主 `workspace_dir` 供会话、记忆、checkpoint 等宿主持久化使用；容器内部默认用相同的绝对路径字符串作为 Agent 可见文件根，也可由显式 `workspace_path` 覆盖，否则退回 `/workspace`。`ls`、`read`、`write`、`execute` 通过 Docker Python SDK 的 `exec_run`、`put_archive`、`get_archive` 等操作容器，**不会自动把宿主目录 bind-mount 进容器**。因此，同名路径可能是两个文件系统；在宿主机直接改容器里的 `SOUL.md`，并不自动更新容器内的那份。

| 关注点 | Docker 后端的源码事实 | 不能推出的结论 |
| --- | --- | --- |
| 启用条件 | 需要可选的 `[docker]` 扩展 | 默认本地 Agent 不会自动进容器 |
| 隔离对象 | 命名由 scope 决定：`agent` 为 `{prefix}_agent_{agent_id}`，`user` 为该用户多专家共享，`fixed` 用给定 `sandbox_id` | `agent` 模式不代表全平台强多租户隔离，`user` 模式还可能刻意共享 |
| 创建与关闭 | 缺失容器会创建；`close()` 或删除专家**不**移除容器 | 删专家不等于自动释放其沙箱文件 |
| 显式销毁 | `destroy` 停止并移除容器，容器文件系统随之消失（没有命名卷） | 只要卸载应用或删 Agent 记录，残留容器就消失 |
| 自定义卷 | `volumes` 原样传给用户配置的挂载 | 删除容器不会自动清理外部卷或你配置的共享数据 |

这里的 `sandbox_scope` 和 `sandbox_prefix` 不是“所有工具永远同一权限”的说明，而是容器命名与共享策略。一个团队若为了省资源选 user scope，就要接受多个专家在同一容器文件系统里运行并互相看见内容的后果；若使用固定的 `sandbox_id`，则需要在应用层验证谁能连接到该固定容器。Docker 给出的是进程与文件系统边界之一，不等于审批、凭据、SSRF 或提示注入这些其他安全边界的总解决方案。第八章会把它们放回整体安全模型。

## 清理与隔离：哪些有明确入口，哪些不能承诺

源码至少给出了几种不同的清理或失效路径，它们不能互相代替。第一，数据库外键级联：消息投影表在线程删除时可由数据库删掉关联行，这是同一数据库内的事务规则。第二，图 checkpoint 的删除是 `HarnessAgent` 对 saver 的单独调用，并非删除线程表时的自动动作，而且 saver 能力不一定支持。第三，Docker 容器只由显式 `destroy` 移除，关闭或删除专家不保证清掉。第四，工作区归档由上传等写入后的调度触发，其完成与否是异步状态，不是删除入口。第五，记忆 JSONL 或 Memory 可能有独立开关与生命周期。

因此，**本快照的源码不足以支持“删除一个 Agent 就自动清空所有存储副本”的一句话结论**。要清理一个真实部署，应列出该 Agent 的记录、工作区后端内容、checkpoint、记忆、轨迹与可能的 Docker 容器并逐项检查；远端对象存储和挂载卷是否删副本，还要核对具体后端与部署策略。本章只核对了这些公开入口及其注释，没有执行删除，也没有审计所有备份系统、归档保留期或清理任务。若某个部署没有启用记忆 JSONL，就不能说它一定会生成相应文件；若使用了显式远端存储，也不能用本地目录的“删了就没了”推断远端对象已清空。

隔离也分层：数据库权限保护控制面，HTTP 鉴权保护预览与下载，工作区相对路径解析保护根内路由，Docker 文件系统隔离执行环境，工具审批限制高影响动作。任何一层都不能替代另一层。例如相对路径检查只解决“`..` 是否逃出工作区”，它不阻止绝对路径按后端配置访问、不阻止 `execute` 在宿主本地运行命令，也不验证读取到的文件内容是否可信。给 Self 的迁移者是这些边界声明，而不是一条笼统的“放在工作区里所以安全”。

## 本章自检

<details>
<summary>1. `.octop/skills` 与工作区根 `skills/` 同时存在时，快照按什么规则处理？</summary>

标准系统前缀是 `.octop`。`system_read_roots()` 会先给旧根、再给标准根，让合并读取时标准目标在同名冲突中胜出；写通过 `system_rel()` 只去标准位置，不是双写。旧布局为兼容读取而保留，见 `octop_harness/backends/workspace.py:511-534`。
</details>

<details>
<summary>2. `BackendWorkspace.resolve_path()` 会拒绝一切绝对路径吗？为什么本地后端不能当作强沙箱？</summary>

不会。它拒绝的是相对路径解析后越出工作区的情形；`/` 开头交给后端的 virtual 根或映射，`~` 可展开为主目录。默认 POSIX 后端是宿主根起的；模块说明还说 shell jail 需要 Linux、虚拟模式、非宿主根与 `bwrap` 等条件，否则从宿主工作区运行并做保守路径翻译，见 `octop_harness/backends/workspace.py:29-32`、`:601-637`。
</details>

<details>
<summary>3. 上传附件后为什么不应假设“立刻有备份、原文件不会覆盖”？</summary>

`write_inbound()` 把内容写到 `inbound/{unix_ts}_{sanitized_name}`，时间戳加存在性探测保证同名冲突用 `-2` 等后缀避开，并由 `aupload_bytes` 保存（`src/octop/infra/gateway/media/inbound_store.py:436-459`）。路由随后才调用异步 `schedule_workspace_archive(agent_id)`（`src/octop/api/routers/uploads.py:83-87`），调用不等于完成；归档与保留策略需另查。
</details>

<details>
<summary>4. SQLite 的 30 秒 busy timeout、WAL 和 `BEGIN IMMEDIATE` 分别解决什么，不能说成什么保证？</summary>

busy_timeout 设置等锁预算；WAL 是日志模式；`BEGIN IMMEDIATE` 在事务开始就拿写锁，避免先读后写升级锁时立即遭遇 `SQLITE_BUSY_SNAPSHOT`。它们都不保证系统崩溃不丢最后事务，也不代表可以绕过事务做多步写入；源码见 `src/octop/infra/db/pool.py:40-63`、`:76-92`。
</details>

<details>
<summary>5. Docker 沙箱和宿主工作区使用同一绝对路径字符串，为什么改宿主的 SOUL.md 不一定影响容器？删专家会自动清容器吗？</summary>

文档说宿主树与容器树不自动 bind-mount，容器内的同名路径是另一份文件系统，文件操作通过 Docker SDK 进行。`close()` 或删除专家不移除容器，只有显式 `destroy` 才停止并移除；删除容器也不会自动清除外部配置卷，见 `octop_harness/backends/docker_sandbox.py:3-28`。
</details>

## 延伸阅读

- `src/octop/infra/backend/resolver.py`：默认后端、Windows 根收窄与 named/composite 引用如何展开。
- `octop_harness/backends/workspace.py:1-32`、`:481-637`：先读门面文档和路径解析，再回看各文件 API；注意哪些是 fail-soft、哪些会抛异常。
- `src/octop/api/routers/uploads.py`、`src/octop/infra/gateway/media/inbound_store.py:396-459`：把 HTTP 限额、命名、类型验证与写入串起来。
- `src/octop/infra/db/pool.py` 与 `src/octop/infra/db/migrations/010_thread_message_projection.sql`：区分控制面事务与普通工作区文件。
- `octop_harness/agent.py:2146-2205`、`octop_harness/backends/docker_sandbox.py:1-32`：对照宿主 checkpoint 与容器文件系统的不同生命周期。
- 回到[第 05 章](05-runtime-middleware.md)理解记忆与会话日志何时启用，再读[第 08 章](08-security-practice.md)的安全边界。
