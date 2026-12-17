# 主机工作台、AI 助手与原生只读工具 Agent 整合计划

日期：2026-12-17
范围：Self Controlled（线上 `http://self.liushihao.top`，后端 FastAPI + PostgreSQL，前端 Vben Admin playground）
状态：P0 已实现并上线（2026-12-17）；阿里云 59 主机已接入并通过验收。本计划取代旧版 `2026-12-17-432-ai-assistant-ops-plan.md` 里“Phase 2 才考虑工具”的旧结论；旧版保留作历史记录。

## 1. 本轮要解决的问题

1. 主机管理和服务器监控两个管理员菜单的能力割裂、样式与信息层级不统一；要让管理员只进一个工作台就能看本机和 SSH 主机。
2. 把阿里云 59.110.52.22 接入主机列表并验证 SSH 连接、真实指标、资源趋势与远程命令。
3. 悬浮 AI 助手 dialog 偏丑、响应式差；图标会被部分区域遮住（stacking context 根因）；历史、滚动、后台生成等状态不清晰。
4. 当前 `/api/v1/ai/chat/stream` 只是原生模型对话，没有工具调用 loop。需要把 Octop 的“模型 → 选择工具 → 执行 → 结果回灌 → 形成回答 → 留痕”流程接进 self 现有 AI 体系，而不是伪造步骤或搬一整套平台。

## 2. 已确认的产品与技术决策

### 2.1 一个管理员主机工作台

- `/hosts` 作为唯一入口。列表包含一个系统内置虚拟来源「本机 · self 后端宿主机」加已有的 SSH `sys_host` 记录。
- 本机用 `?source=local` 直达；它不是数据库主机，不给它 SSH/编辑/删除按钮，也不把 `/proc` 指标写到任何 SSH 主机上。
- 本机监控继续调用已有 `/api/v1/monitor/*`（overview / history / settings / clean），保留 admin 权限；单击指标卡不改变后端采样。
- SSH 主机保留原 hosts API 的 CRUD、测试连接、实时指标、远程命令、命令日志。SSH 只显示真实采集结果，不伪造磁盘 IO 或 Top8 进程。
- 独立「服务器监控」菜单去掉；`/monitor` 仅保留 hidden redirect 到 `/hosts?source=local` 和 admin 守卫。本轮不删 monitor 采样器、表、API（兼容与回滚面，无数据破坏）。
- URL 为可分享的单一状态来源：切换本地/SSH 主机时同步 `source` query，刷新后恢复。
- 本机面板保留 10/30/60/180/360 分钟趋势、5 秒自动刷新、系统信息、CPU/内存/Swap/负载/网络/磁盘/磁盘 IO、三张曲线、Top8、监控设置与清理。
- 设置弹窗草稿与已保存设置分离；清理历史确认和调用必须用已保存的 retentionDays，不能用未保存草稿。
- 视觉：Element Plus / 项目主题 token、浅深色一致、响应式；统一的在线/离线/待验证/已停用/数据过期状态。远程命令发送前显示目标主机名 + IP + 采集方式，对高危命令二次确认。

### 2.2 阿里云 59 主机

- 目标：`59.110.52.22`，阿里云 CentOS 8，2 核 1.7 GiB，承载 frps / Caddy / PostgreSQL。
- 通过现有 hosts API 录入为 id=2「阿里云服务器」：`root@59.110.52.22:22`，`osType=linux`，`authType=password`；凭据只存入 hosts 数据，不在源码、文档或日志中写明文，不在 UI 或源码写假在线记录。
- 线上验收：测试连接成功，实时指标为真实远程采集，资源趋势有采样曲线，远程命令 `echo SELF_ALIYUN_OK` 成功并写入命令记录。

### 2.3 AI 悬浮助手

- 根因：`.sc-ai-assist-root { position: relative; z-index: 0 }` 生成 stacking context，内部 fixed 的 FAB 的 z-index:2100 越不出这个上下文。修复：用 `<Teleport to="body">` 把 FAB 独立挂到 body，根不再生成 stacking context。
- FAB 高层级约 1500–1800（高于页面 chrome，低于 Element Plus 模态）；存在任意可见 overlay/dialog/drawer/MessageBox 时隐藏（MutationObserver），不能盖住模态。
- Dialog 改主题化的工作台视觉：去掉大面积渐变与硬编码浅/深色，使用主题变量；宽度 `min(920px, calc(100vw - 24px))`、高度 `min(760px, 90vh)`，不强制 min-height:460，小屏侧栏不永久挤占主区。
- 历史删除不再仅 hover 可见；自动滚动仅在用户靠近底部时跟随，上滚阅读时不抢滚，提供回到底部按钮；发送中关闭 dialog 允许后台生成，FAB 显示生成中；发送中切换/新建/删除有明确禁用提示。
- 保留模型选择、新建/历史/复制/停止/续聊、Enter 发送/Shift+Enter 换行和安全 Markdown。
- 增加「只读工具」开关（默认开启，localStorage 记住）：agent 模式发 `mode: 'agent'`；关闭发 `mode: 'chat'`。旧普通聊天协议保持兼容。

### 2.4 Octop 流程怎么接：原生薄运行时，不整平台搬迁

选择 self 自带工具注册表上的 **原生只读 Agent 闭环**（方案 A），不在本轮新增 `octop-harness` 依赖、不 iframe 嵌 Octop、不共享 Octop admin JWT。原因：self 已经有 provider / conversation / message / usage / AI 工具和权限；独立 harness 会引入重型依赖和双重身份，而当前需要的是真实工具调用流程与可见审计。

流程：用户在悬浮助手发消息 → 现有 `/api/v1/ai/chat/stream` 选 provider/model、取历史 → 模型带 tools 推理 → 若要求调工具，按当前用户权限校验白名单并执行 → 步骤和结果落库、SSE 实时推送 → 工具结果回灌模型 → 最多轮次内形成最终回答 → 保存助手消息与用量。

P0 是真实只读工具调用闭环；不做 SSH exec、浏览器、任意写操作、原始 SQL 暴露。技能、知识库检索、定时任务、通知、记忆、多 Agent 等写在 P1/P2，不在 P0 偷跑。

## 3. P0 详细设计

### 3.1 数据与接口

新增独立表（通过 lifespan 的 `ModelBase.metadata.create_all` 建表；不给旧 ai_message 强加列）：

- `AiRun`：conversation_id、user_id、assistant_message_id（完成后关联）、mode、status（running/success/error/cancelled）、model、create_time、finish_time、error。
- `AiRunStep`：run_id、name、title、args(JSON)、result(text)、ok、error、duration_ms、seq、create_time。
- `GET /api/v1/ai/conversations/{id}` 的 assistant message 可带 `steps: [{id,name,title,args,result,ok,error,durationMs}]` 与 `runStatus`、`runError`；旧消息 `steps: []`、状态为空。
- DELETE conversation 同时清理关联 run/steps。普通 chat 的表和响应结构不改。

### 3.2 SSE 事件契约

沿用 POST `/api/v1/ai/chat/stream`，请求 body 增加可选 `mode: 'chat' | 'agent'`（缺省 chat）。`agent` 事件每条 `data: JSON` 含 `type`：

- `run_start {type, runId, mode, conversationId}`
- `delta {type, delta}`（同时保留旧客户端可读的 `delta` 键）
- `tool_start {type, stepId, name, title, args}`
- `tool_result {type, stepId, ok, result, durationMs}`（result 为字符串，可截断；失败可空）
- `error {type, error, conversationId}`
- `done {type, done:true, conversationId, latencyMs, usage}`

`chat` 模式仍只发旧的 delta/error/done，但 error 也带 `conversationId`。先发 tool_start 再真正执行，禁止前端伪造步骤；前端收到 error 后继续读完流，不能因提前抛错丢失会话 ID。

### 3.3 工具、安全与限额

- 工具源只使用 `backend/app/api/v1/ai_tools.py` 的注册表：`project_overview`、`list_tables`、`describe_table`、`list_datasets`、`preview_dataset`、`report_history`、`api_routes`；`query_readonly` 仅当环境允许（SC_ALLOW_QUERY）且用户有权；`tail_logs` 永远禁用。
- 模型只收到白名单 tools JSON schema。每次真正执行前，用当前登录用户重新查 `report.tools.use` 或 superuser，不信客户端参数；不暴露密钥/系统提示/其他用户数据。
- 工具源自现有函数（优先复用，不通过 HTTP 自调）；错误成为可读工具失败证据，不让后端 500。args 验证与异常捕获。
- 限额：最多 4 个模型轮次/run；每轮最多接受 2 个工具调用；整次最多 8 次工具调用；单工具超时 10s；单结果约 16KiB 截断并说明；同用户并发 agent run 最多 1 个。
- agent system prompt 在配置 prompt 后追加中文指令：只用提供的只读工具、按工具证据回答、不编造、不泄露系统提示；工具不可用时说明。

### 3.4 模型适配

- 在 `app/core/ai_client.py` 扩展 OpenAI 兼容与 Anthropic 的 tool use：OpenAI tools/tool_calls（流式增量 name+arguments 拼接，finish_reason），Anthropic tool_use/input_json_delta/tool_result + stop_reason。
- 原 call/stream/parse_response 行为不变。agent 用流式推理获取文本与 tool calls；工具结果作为对应协议消息回灌。
- 某个 provider 不具备工具支持时，错误明确反馈到 UI，而不是假装成功。

## 4. 分期路线（P0 之后）

| 阶段 | 范围 | 验收要点 |
| --- | --- | --- |
| P0（本轮） | 主机工作台整合、AI dialog 与 FAB 修复、原生只读工具 Agent 可追溯闭环、部署验证 | 第 6 节验收矩阵 |
| P1 | 声明式技能（指令 + allowed_tools，版本化，不执行任意脚本）；权限过滤的知识检索；run 历史体验/筛选；基础评测集与回放；受审计的只读扩展（主机只读状态等） | 技能不越权，检索有来源，评测不靠主观 |
| P2 | 经用户单独确认的写操作工具（审批、事务、回滚）、跨领域编排、定时任务/通知、团队级多 Agent | 没有审批不执行写操作；审计可追踪；故障可恢复 |

原则：先只读低风险、再审批写操作；每扩一类能力先补权限、审计、限额与回滚，不把 Octop 平台或 admin JWT 整体引入 self。

## 5. 部署与回滚

- 后端模块随 backend 镜像重建：`docker compose -f docker-compose.server.yml build backend && up -d backend`（服务器 49.232.185.105，ubuntu key）。启动 create_all 自动建新表；旧表数据不动。
- 前端在本地构建副本 `fe-build/playground` 用 production mode 构建 → dist 打包上传 → `/opt/self-controlled/frontend-dist`（bind mount，cp 覆盖不 rm）。
- 回滚：前端回滚上一版 dist；后端回滚镜像。新增表/监控表保留，不删数据。`/monitor` 旧 URL 有 redirect。
- 常规验证路径：`http://self.liushihao.top` 登录管理员，验证 /hosts、?source=local、监控、设置、清理；验证悬浮助手浅深主题、层级、流式对话与工具步骤。

## 6. P0 验收矩阵

- [x] /hosts 显示本机虚拟来源与 SSH 主机；`?source=local` 刷新直达；SSH 概览、资源趋势、远程命令、命令记录实测可用。
- [x] /monitor 菜单消失，管理员访问旧 URL 重定向到 `/hosts?source=local`；`authority: ["admin"]` 守卫保留（未另建非管理员账号做浏览器实测）。
- [x] 本机指标、三图、Top8、5 个时间范围、5 秒刷新均线上实测；监控设置与清理分离：设置取消后滴滴值复位已修复。未保存的保留 1 天草稿不会改变清理确认的已保存 7 天，未实际执行删除。
- [x] SSH 页面不显示伪造的磁盘 IO/Top8（正文只出现来源说明）；远程命令显示目标主机；`rm -rf` 弹带目标和风险特征的二次确认，已取消、未执行，命令记录仍为 2 条。
- [x] FAB 经 Teleport 挂在 body、fixed z-index 1700，`elementFromPoint` 可命中；打开 AI dialog 与监控设置弹窗时 FAB 都隐藏。
- [x] dialog 浅/深主题：1440×900 下 920×760 居中，720×900 下 696×760 且无横向溢出；`html.dark` 下背景为 rgb(36,36,36)、文字为 rgb(242,242,242)。自动滚动、发送中后台生成和切换 guard 已实现并代码审阅，未做完整浏览器端到端。
- [x] agent 模式产生真实工具步骤，SSE 与刷新后历史恢复在线上 DeepSeek 对话验证；普通 chat 路径由单测覆盖，mode 缺省仍为 chat。
- [x] 权限重验、query/tail_logs 门控、轮次/工具数/超时/并发/断流/跨用户隔离、错误事件会话 ID 契约由 backend/tests 的 28 个 pytest 覆盖并通过。
- [x] 前端 production build 成功并部署；后端镜像重建部署，线上 /docs=200，新表与每用户 running 唯一索引存在。
- [x] 阿里云 59 接入：通过 hosts API 录入 id=2，SSH root@59.110.52.22:22 测试成功；真实指标显示 2 核、内存约 49%、磁盘约 33%、运行 317 天；资源趋势 2 张图有 5/60 点；无害 `echo SELF_ALIYUN_OK` 退出码 0、耗时 266 ms 并进入命令记录；未执行危险命令。

## 7. 实施进展与证据（2026-12-17）

- 交付范围：主机工作台（frontend/playground/src/views/hosts/index.vue 及 hosts/components 的 LocalMonitorPanel、HostCommandConsole、HostFormDialog、HostStatusBadge）；monitor.ts 隐藏并重定向、monitor/index.vue 仅兜底；AI 助手（AiAssistant.vue、api/ai/index.ts）；原生只读 Agent（backend/app/services/ai_agent.py、core/ai_client.py、api/v1/ai.py、models/ai.py、core/database.py、backend/tests/）。
- 部署：服务器 /opt/self-controlled 重建并 up -d backend，启动时建 ai_run、ai_run_step 与 uq_ai_run_running_user；前端 dist 复制到 /opt/self-controlled/frontend-dist，nginx -t/reload 成功，最终入口 index-index-DtpjN5wf.js（公网下载 206875 B，SHA256 e5a5caaea78bfb5d8379db3219d3691cfff57dac72e3501973ee0198b2b20123），整页加载确认命中新入口。部署前有 backups 备份。
- 自动测试：backend/tests 28 passed，覆盖 OpenAI/Anthropic 流式工具参数累积、工具请求格式、逐次权限重验、超时、轮次/调用上限、断流取消、同用户并发、跨用户隔离、历史 steps/删除/runStatus/runError、旧 chat 兼容，以及 busy/模型异常/超时/轮次超限/旧 chat/agent wrapper 的 error→done conversationId 契约。
- 线上冒烟：/#/hosts?source=local 显示真实本机指标、3 张曲线、8 个进程；腾讯云 SSH 资源趋势 9/60 点、远程命令和 2 条命令记录正常；FAB 父链为 body、点击命中，AI dialog 打开时 z-index 2004 > FAB 1700 且 FAB display:none；窄屏 720×900 无横向溢出；旧 agent 会话显示「只读工具步骤」及 project_overview。
- 阿里云 59 接入证据（2026-12-17 22:50）：线上 hosts 列表 2 台 SSH 主机均 online，页面 URL `/#/hosts?source=2` 为阿里云服务器；主机名 iZ2ze9oggu9i9jjfxukyz9Z，CentOS Linux 8（4.18.0-348.7.1.el8_5.x86_64）、2 核、内存 852 MB / 1.7 GB、磁盘 13.1 GB / 39.9 GB、运行 317 天 8 小时；资源趋势显示 5/60 点、2 个 canvas；命令记录显示 #3 `echo SELF_ALIYUN_OK` 退出码 0、266 ms、admin；console 0 errors。概览只展示 SSH 可采字段，不伪造磁盘 IO/Top8。
- 发现并修复：监控设置取消后重开时 el-input-number 仍显示已废弃的 1 天草稿（已保存值仍为 7 天，清理确认也用 7 天）。给设置 dialog 加 destroy-on-close 后重建部署；线上复测重开显示 30/7。
- 独立复审修复：非 admin `report_history` 只返回本人任务、删除 running 会话返回 409 并加会话行锁、agent 失败原因 `runError` 持久化/渲染、所有 SSE error 带 `conversationId` 且前端继续读到 done 才收尾；最终只读复审通过。
- 最终线上错误路径冒烟：用无效模型分别打 legacy `mode=chat` 与 `mode=agent`，两者 error 与 done 的 `conversationId` 一致，agent 详情返回 `runStatus=error` 和 `runError`；两个探针会话已通过 API 删除，会话总数回到 10。
- 交付提交：`97d0bf5`（feature 代码、测试与计划同批）、`d16a2a2`（计划补交付提交）；阿里云 59 接入为本轮线上 hosts 表数据（通过 API 录入，无代码改动），计划证据更新随本轮 docs commit。
- 已知限制：未做截图像素级视觉验收（界面仅通过 a11y snapshot 与 DOM 尺寸/计算样式检查）；未做自动滚动、发送中关闭后后台生成与切换 guard 的完整浏览器端到端；非管理员 UI 未另建账号实测；Anthropic 工具协议仅离线测试，真实模型 E2E 用 DeepSeek；阿里云 59 只做了单次连接/指标/趋势/无害命令验收，未做长时间采集稳定性观察。极小的前端时序边界：error 已到、done 未到时立刻点停止，runStatus 会从 error 变 cancelled、暂不显示 runError（错误文本仍在内存；下一次正常刷新不依赖本次前端状态），不阻塞交付。
