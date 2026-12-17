# AI 助手 P1/P2 实施计划（2026-12-17）

> 基线：P0 已交付，HEAD `df9c881`。本计划承接 `2026-12-17-hosts-ai-agent-integration-plan.md` 第 4 节 P1/P2。
> 状态：P1/P2 已实现、独立复审通过并上线（2026-12-18 CST）。目标是把 P0 的只读原生 Agent 扩展为可配置、可评估、可审批、可追溯的工作流；不引入 Octop 平台/管理员 JWT，不允许任意脚本。实施与验收证据见第 9 节。

## 1. 安全红线

- 所有工具以服务端当前用户的权限为准；模型/前端传来的 user_id、allowed_tools、skill 不能提权。每次真正执行仍重算 `agent_tool_names` 并与技能/团队允许工具集取交集。
- 写操作必须先有逐次人工批准（SSE 流内等待），批准前零副作用；未经批准的调用不能执行。执行前重新校验批准记录、用户、工具、规范化参数、过期时间和权限。
- 技能只保存声明式 instructions + allowed_tools，不执行脚本；技能/团队不得扩大用户已有权限。
- 知识检索在 SQL 层按可见性（private 仅 owner；role 同 role；team）过滤，引用返回 docId/title/source。敏感主机凭据（password_enc/key_enc）永不出现在工具/API。
- 延续 P0 限额：4 模型轮/run、每轮 2 call、总 8 call、工具 10s、16KiB 截断、每用户 1 个 running run；写入统一审计并支持撤销。
- 所有新表/列只追加：在 `backend/app/models/ai.py` 追加 ORM 类，启动 `create_all` 建新表；不给旧表加列。旧 chat 行为不变。

## 2. 数据模型（全部追加到 backend/app/models/ai.py）

- `AiSkill`: id, code unique, title, description, instructions Text, allowed_tools JSONB, version int, enabled bool, builtin bool, owner_id nullable int, create_time, update_time。可见：builtin(owner_id null) 或 owner_id==user.id；管理员可管理全部。
- `AiSkillVersion`: id, skill_id index, version, title, description, instructions, allowed_tools JSONB, created_by, create_time。创建即快照 v1；每次更新 version+1 并写快照。
- `AiKnowledgeDoc`: id, title, source, tags, visibility(team/private/role), owner_id, role_id nullable, enabled bool, content Text, create_time, update_time。
- `AiEvalCase`: id, owner_id, name, prompt Text, expected_contains nullable, required_tools JSONB, model nullable, skill_id nullable, enabled bool, create_time, update_time。
- `AiEvalAttempt`: id, case_id index, owner_id, run_id nullable, conversation_id nullable, status(success/error), passed bool, score float, output Text, detail JSONB, latency_ms int, create_time。
- `AiApproval`: id, run_id index, step_id index, user_id, conversation_id, tool_name String64, args JSONB, summary String500, risk_level String20, status String20, decided_by nullable, decided_at nullable, expires_at datetime, reason Text nullable, result Text nullable, create_time, update_time。状态机 pending→approved|rejected|expired|cancelled；approved→executing→executed|failed；executed→rolled_back。
- `AiWriteAction`: id, approval_id unique, run_id index, user_id, tool_name, target_type, target_id int nullable, before_json JSONB, after_json JSONB, undone bool, undone_at nullable, create_time。
- `AiTeam`: id, name, description, instructions Text nullable, members JSONB, builtin bool, enabled bool, owner_id nullable, create_time, update_time。members=[{name, role, instructions, allowedTools:[...]}]，1–4 个，不能含写工具；只为读操作编排。
- `AiSchedule`: id, user_id index, name, prompt Text, skill_id nullable, model nullable, provider_id nullable, schedule_type(interval/daily/weekly), config JSONB, enabled bool, notify bool, last_run_at nullable, next_run_at index, last_status String20, last_message Text nullable, create_time, update_time。
- `AiScheduleRun`: id, schedule_id index, user_id, conversation_id nullable, run_id nullable, status(success/error), summary Text, error Text nullable, create_time。

`backend/app/core/database.py` 需 import 新模型确保 metadata 注册（现已有 AiRun/AiRunStep import 可只扩展名单）。测试的 `Base.metadata.create_all(tables=[...])` 要加新表（至少测试用到的；SQLite 不支持的 JSONB 已有兼容）。

## 3. 权限

- 在 `backend/app/core/perms.py` 的 `ai.chat` actions 追加 `write`, `approve`：原有 view 保持。只有拥有 `ai.chat.write` 且 `report.tools.use`（或 superuser）才看到写工具；superuser 自动拥有全部。批准接口要求 `ai.chat.approve`（或 superuser），且批准人=申请用户（本次强约束，避免越权替别人批准）。
- P1 只读/技能/知识/历史调用最低 `ai.chat.view`；个人资源 owner 校验；管理员可管理全部。知识 team 文档对拥有 ai.chat.view 的登录用户可见；private 仅 owner；role 仅同 role_id（管理员全见）。
- 主机只读工具 `list_hosts`/`host_monitor_status` 仅 superuser 可用（agent_tool_names 里直接排除非管理员）。`list_issues`、`search_knowledge`、`get_knowledge_doc` 对所有有 report.tools.use 的用户。`report.tools.use` 仍为 Agent 工具总闸。

## 4. P1 API（backend/app/api/v1/ai_platform.py，router 前缀 /api/v1/ai，由 main.py include）

全部返回既有 `success_response(data=...)`/`fail_response(message=...,code=...)`；JSON 字段使用 camelCase。请求字段也 camelCase。对 owner/ID 不存在返回 4004 或 4040 风格，不泄露跨用户资源。

- `GET /agent/tools` → `[{name,title,description,write,requiresSuperuser}]`，只列当前用户实际可用工具（来自 agent_tool_names）。
- 技能：`GET /skills?includeDisabled=0`；`POST /skills` {title,description,instructions,allowedTools[],code?,shared?,enabled?}；`PUT /skills/{id}`；`DELETE /skills/{id}`；`GET /skills/{id}/versions`。响应含 `{id,code,title,description,instructions,allowedTools,version,enabled,builtin,ownerId,editable,createTime,updateTime}`。创建默认个人 owner；管理员可 shared=true → owner null/builtin 概念；内置技能不可删除；更新写版本快照。allowedTools 必须存在于工具注册表并且 ⊆ 当前用户可用工具（管理员按全部）；否则 4000。内置 skills 至少 3 个：经营总览简报（原有读/报表工具）、主机健康巡检（list_hosts/host_monitor_status）、知识库研究（search_knowledge/get_knowledge_doc）。
- 知识：`GET /knowledge?q=&limit=&offset=`（当前用户可见，包含 content 长度可控；列表可只回 preview）；`POST /knowledge` {title,content,source?,tags?,visibility?,roleId?,enabled?}；`GET /knowledge/{id}`；`PUT`；`DELETE`。visible SQL 过滤函数必须给 agent search 复用。visibility 默认 private；非管理员指定 role 时 roleId 只能自己的 role_id；team 任意登录者可建。owner 或 admin 才可改删。
- 运行记录：`GET /runs?status=&model=&q=&dateFrom=&dateTo=&limit=30&offset=0&scope=`；默认只本人，管理员可 scope=all。返回 `{items:[{id,conversationId,conversationTitle,status,mode,model,createTime,finishTime,error,latencyMs,stepCount,toolNames,inputPreview,assistantPreview}],total}`。`q` 搜 conversation title/error/step name/tool name（至少 title+error）；status 校验；limit 1–100。`GET /runs/{id}` 本人/管理员：run 字段 + `steps[{id,name,title,args,result,ok,error,durationMs,citations?}]` + `input` + `answer`。citations 从 step.result JSON 的 `citations` 数组解析；旧步骤解析失败忽略。
- 评测：`GET /eval/cases`（本人；管理员 scope=all 可选）；`POST /eval/cases` {name,prompt,expectedContains?,requiredTools?,model?,skillId?}；`PUT /eval/cases/{id}`；`DELETE`；`GET /eval/cases/{id}/attempts`；`POST /eval/cases/{id}/run` 可 body {model?,providerId?}：真实走一次 agent（同 provider/config 逻辑、复用 `run_agent_events`），等待并记录 attempt，返回 attempt。评分确定性：status==success 且必需工具全部实际调用 且 expectedContains（若给出）出现在最终 assistant 输出 → passed=true, score=1，否则 0 + detail 说明缺口。`POST /eval/cases/from-run/{run_id}` {name,expectedContains?,requiredTools?} 从该 run 的 user 输入建立 case。需要为 path 顺序安排避免 `/from-run/{id}` 与 `/{id}` 冲突。overrun 错误以 attempt status=error 记录，不能 500。

### 4.1 Agent 工具与执行扩展（ai_tools.py / ai_agent.py / ai.py）

- 新只读工具加入 `READONLY_TOOL_NAMES` + TOOLS/TOOL_MAP/DISPATCH：`list_issues`（可选 limit ≤20）、`search_knowledge(query, limit≤5)`、`get_knowledge_doc(doc_id:int)`、`list_hosts`（仅非密钥列：id,name,host,port,username,os_type,enabled,last_status,last_check_at,last_message,remark，绝不返回 *_enc）、`host_monitor_status`（管理员；SystemMonitorSample 最新一条关键指标 + settings 的采样/保留，可带 top_json 截断 ≤8）。每个不过度输出；返回截断继续用 16KiB。
- knowledge 工具 result 顶层 `citations:[{docId,title,source}]`；`_run_tool_sync` 成功返回中透传 `citations`（仅 list，过滤字段白名单）；`run_agent_events` 收到后 `tool_result` 事件带 `citations`。历史详情也按 4 此约定从 result 解析 citations。
- `run_agent_events` 新可选关键字：`extra_instructions: str|None`、`allowed_tool_names: Iterable[str]|None`、`skill_meta: dict|None`。执行前：allowed = agent_tool_names(db,user)；若给 allowed_tool_names 则取交集（skill 不越权）。schemas 从交集生成。调用 `_execute_tool_async(..., allowed_names=交集)`，`_run_tool_sync` 再重算全局权限并与传入交集核验（防越权/模型幻觉调用）。`run_start` 加 `skill: skill_meta or None`。`extra_instructions` 拼接进 system prompt（或由 ai.py 先拼 messages）。
- `/ai/chat/stream` mode=agent 增加 body `skillId`：查可见启用的技能，不存在 4004；将技能 `instructions` 追加 system、allowed_tools 与用户权限取交集传 allowed_tool_names；run_start.skill 携带 `{id,title,code,version}`。旧 chat mode 忽略 skillId 保持原样。普通 agent 未选技能用全部当前用户可用工具。
- P0 的普通 chat/错误 conversationId/steps 历史/并发/取消/每用户唯一 running 不能回归；新增测试覆盖 skill 提权（含allowed_tools含无权工具）、知识跨用户过滤、历史 citations、run 过滤、eval 评分、工具执行重验。

## 5. P2：审批写、团队、定时

### 5.1 写操作审批（必须同一 SSE 流内人工确认）

- 写工具（`WRITE_TOOL_NAMES`）：`create_issue`（title 必填，category/severity/project/remark 可选；写 BizIssue，reporter=当前用户 real_name 或 username，status=待处理，found_date=今天）与 `update_issue_status`（issue_id、status；状态限 待处理/处理中/已解决/已关闭）。TOOLS 标 `write:true`；`agent_tool_names` 仅在 ai.chat.write 且 report.tools.use/superuser 时加入。
- 在 run_agent_events 执行 write 调用时：validate_tool_args → _create_step → yield `tool_start`；写 AiApproval(pending, expires_at=now+180s, args=规范化 args, summary 简短中文说明目标) → yield `approval_required {approvalId,stepId,name,title,args,summary,riskLevel,expiresAt}`；然后异步轮询 DB（首选轻量 await asyncio.sleep(0.3–0.5s)）等待 decision 至 180s。API：`GET /ai/approvals?status=&scope=`，`POST /ai/approvals/{id}/decision {decision:"approved"|"rejected",reason?}`，`POST /ai/approvals/{id}/rollback`。decision 必须 owner 且有 ai.chat.approve；只有 pending 可决；过期标 expired 并 409/4000。等待方收到 approved 后 yield `approval_resolved {approvalId,status}`，再调用 `_execute_tool_async(...,approval_id=appr_id)`。拒绝/过期/取消不得执行，用 tool_result ok=false 将原因回灌模型继续收尾。
- `_run_tool_sync` 对写工具：必须收到 approval_id；新 Session 行锁 AiApproval，检查 owner、tool_name、状态 approved、canonical args 一致、expires_at 未过期、ai.chat.write+approval 权限；通过后置 executing 并 flush；在**同一事务**中调用写工具、写 AiWriteAction、更新 approval=executed 并 commit。失败 rollback 并将 approval 标 failed；审计沿用 _audit/新增审计。禁止任何路径绕过审批直接写。
- 回滚（手动端点，owner 或 superuser）：AiWriteAction。create_issue→仅当目标行仍存在且关键字段匹配 after_json 时删除；update_issue_status→检查当前 status==after 后恢复 before；成功置 undone=true、approval=rolled_back。若记录已被别人修改，返回冲突提示（不覆盖）。重复撤销 4000。
- 流断开/取消：_finalize 将 run 的 pending/executing（执行线程可能未完 → 保守置 cancelled 或将 executing 按实际）全部及时收尾，不留下永久 pending。时间到自动 expired。无审批不执行。

### 5.2 团队级多 Agent（声明式、只读）

- API：`GET /ai/teams`（builtin + 本人 + 管理员全部），`POST/PUT/DELETE /ai/teams`，校验 1–4 members，name/role 必填，instructions≤4000，allowedTools ⊆ 只读工具∪知识∪主机工具且 ⊆ 创建者当前可用（管理员全集），不得含写工具。内置示例队「经营×运维联合巡检」：经营分析师（原报表/数据集/历史工具）→主机运维（list_hosts/host_monitor_status）→知识研究员（knowledge tools）→首席综合（无工具，或可读工具）。
- `POST /ai/teams/{id}/run` body {content,conversationId?,model?,providerId?} → SSE。逐成员顺序执行：每位用 `run_agent_events`，allowed_tool_names=该成员 allowedTools，allowed 与该用户全局可用取交集，extra_instructions 含团队总 instructions + 该成员 name/role/instructions + 前面成员结果；每位成员各写一个 AiRun（复用 run 状态），首成员 user_content=content，后续 user_content 传 "" 但 _finalize_run 不为空时写消息（可加 persist 参数）；assistant 输出建议加 `【成员名】` 前缀或以 SSE member 标记让 UI 区分。事件流：顶层带 memberIndex/memberName 扩展，保留 run_start/delta/tool_start/tool_result/error/done；可加 `team_start`{teamId,teamName,conversationId,members}、`member_start`、`member_done`、`team_done`。任一成员 error/busy/取消则终止并 team_done/error，不留 running。每个 team run 可新建/指定本用户 conversation；不复用同一 conversation 多个并发 run；团队 run 仍受每用户 running 限制。不得出现写工具/审批暂停。
- 前端：AI 运行中心「团队」页可建/改/删/运行，运行对话框显示流式成员进度与最终结果；或在对话中提供入口。可以照 AiAssistant SSE 读取器写简单专页。

### 5.3 定时任务与通知

- API：`GET /ai/schedules` 本人（管理员 scope=all）；`POST /ai/schedules` {name,prompt,scheduleType:interval|daily|weekly,intervalMinutes?,time?,weekday?,skillId?,model?,providerId?,notify?}；`PUT`；`DELETE`；`POST /ai/schedules/{id}/run-now`；`GET /ai/schedules/{id}/runs`。字段校验：interval 5–1440 分钟，daily/weekly time HH:MM，weekday 0–6。创建/修改计算 `next_run_at`。
- `backend/app/services/ai_scheduler.py`：`compute_next_run`、`async tick(session_factory)`、`async scheduler_loop(session_factory)`，main lifespan create_task（与 automation/monitor 同处）。每 30–60 秒 tick：enabled 且 next_run_at<=now；用条件 UPDATE（id + expected next_run_at）原子 claim 避免多 worker 重复；再 async 执行。重新计算 next_run_at 基于本次 now。
- 运行时创建独立新会话（title 含「[定时] 名称」），复用 provider/config 与 run_agent_events（skill 支持），allowed tools 默认只读（**不含写工具**；定时无人审批）。成功后写 AiScheduleRun(status success, conversation_id, run_id, summary=最终回答≤4000 chars)；失败/异常写 status error+error，不能让调度循环退出。始终更新 schedule.last_run_at/last_status/last_message/next_run_at。即使 notify=false 不写消息。
- notify=true 时写 SysMessage(receiver_id=schedule.user_id, sender_id=1, title=`[AI 定时] {name}`, content=结果摘要或错误摘要≤4000, msg_type="ai_schedule", priority="normal", related_id=schedule.id, related_type="ai_schedule")。同一 schedule 一次 tick 只产生一条通知，不无限重复。UI 需能看 schedule 列表、运行记录、启停/立即运行。

## 6. 前端交付

- `frontend/playground/src/api/ai/platform.ts`（或等价）：类型与 `requestClient` 调用封装上述 API；不破坏旧 `api/ai/index.ts`。
- 新路由 `/ai/agent` name 唯一 `AiAgentCenter`，标题「AI 运行中心」，icon lucide 适合，route order 放 AI 子菜单靠前。页面用 Element Plus + 既有样式，响应式：顶部 tabs：运行记录、评测集、技能、知识库、团队、审批与定时（可合并为 6 个 tabs）。UI 有 loading/empty/error 提示，所有删除二次确认，禁用态/提交防重复。
- 运行记录：状态/模型/关键词筛选；行显示标题/状态/模型/时间/耗时/工具数，展开或 drawer 显示 steps（含引用 citations 块）、输入/输出；「用此运行建评测用例」弹窗或按钮。评测：用例表格+新建/编辑/删除+运行（await 完成后刷新 attempts，显示 passed/score/缺失工具）；显示 attempt 结果。技能：列表+新建/编辑+查看版本+工具 checkbox（来自 /agent/tools）；内置不可删；可启用/禁用。知识：列表+搜索+新建/编辑+内容预览，visibility 英文映射中文；删除需确认。团队：列表+编辑器（成员动态 1–4，工具 checkbox 只读）+运行（stream 显示进度）。审批：列表状态/时间/摘要，执行后可撤销按钮；定时：列表/新建编辑/启停/立即运行/运行记录。
- `AiAssistant.vue`：当启用只读工具 mode=agent 时增加技能下拉（加载 /ai/skills enabled；默认「不使用技能」），发送 body 带 `skillId`。tool step 渲染 citations 来源列表。处理 `approval_required`：在消息中显示待批准卡片（工具名、风险说明、摘要参数、到期倒计时/说明）+「批准」「拒绝」按钮，POST /ai/approvals/{id}/decision；按钮防双击、结果状态显示（approved/rejected/expired/cancelled/executed/failed/rolled_back）；approval_resolved 更新；收到错误/拒绝不要中断流读取。不得破坏已有分享/历史/停止/滚动。
- 尽量不额外引第三方依赖，复用现有 Element Plus、lucide 图标（import 或 vben Icon）。颜色用主题 token / tailwind，浅深可读。

## 7. 测试与验收

- backend pytest（SQLite）新增覆盖：技能 CRUD 版本/权限/不允许越权工具；知识可见性过滤（private 跨用户、role、team）与 citations；run 筛选/详情脱敏；eval 评分（通过、缺工具、expected 不匹配、error attempt）；新只读工具权限与结果脱敏；审批默认不执行、批准后执行、拒绝/过期不执行、重试/重复决定、跨用户拒绝、参数篡改、提交失败回滚；写操作 undo 冲突；团队限制与顺序编排；schedule due/next_run/atomic claim/通知。对无网络 LLM 用 monkeypatch/stub stream 测试。全部既有 28 项继续通过。
- build：前端 production build，后端 Python compile。部署：backend tar 上传/备份/镜像 build+up，前端 dist 备份+cp+nginx reload。线上发现真实数据、真实接口验收（不输出敏感 token/密码）。
- 真实线上验收：旧 `/hosts`、AiAssistant 旧 chat/agent 回归；新 /ai/agent 页面各 tab；管理员新建/编辑技能、知识、评测（可跑一次低成本模型评測）、团队（可跑一次）、schedule（可设 interval 并 run-now，看通知）；agent 工具写操作必须验证无审批不执行、拒绝不执行，只有显式批准才允许在一个安全的测试 issue 上验证并立即撤销（撤销后数据消失）。不要批准任何高风险操作。
- 文档：在本文件追加实施进展和证据；必要时更新旧计划状态。全部完成后 git commit + push origin clean-main:main（服务器直连 GitHub 不稳时沿用已验证的 ssh -D SOCKS 临时转发，用完关闭并清理日志）；汇报残留限制。

## 8. 交付顺序

1. 数据模型/权限/工具基础 P1 → 单测 → 前端基础 API/页面。
2. 审批写工具/撤销 → 团队 → 定时/通知 → 单测。
3. 前端 assistant 技能引用审批与运行中心 UI → typecheck/build。
4. 代码复审 → 修复 → 构建部署 → 线上验收 → 文档/commit/push。

## 9. 实施与验收证据（2026-12-18 CST）

> 交付提交：`1fc589c`（P1/P2 实现、测试、计划与验收证据，已推送 main）。

### 9.1 落地范围

- 后端新增 `backend/app/api/v1/ai_platform.py`（技能/知识/运行记录/评测/团队/定时 API）、`backend/app/api/v1/ai_control.py`（审批决策/回滚）、`backend/app/services/ai_scheduler.py`（lifespan 调度、条件 UPDATE 原子 claim、写入 SysMessage 通知）；扩展 `backend/app/api/v1/ai.py`、`ai_tools.py`、`backend/app/services/ai_agent.py`、`backend/app/models/ai.py`、`backend/app/core/database.py`、`perms.py` 与 `main.py`。
- 模型 diff 只追加新类：10 张业务表 `AiSkill/AiSkillVersion/AiKnowledgeDoc/AiEvalCase/AiEvalAttempt/AiApproval/AiWriteAction/AiTeam/AiSchedule/AiScheduleRun`，加上复审后新增的 2 张并发租约表 `AiApprovalLease/AiRunLease`；没有改动既有表列。新表由应用启动 create_all 创建（未使用 Alembic 迁移）。
- 实际落地的写工具是 `create_issue` 与 `update_issue_status`，只在拥有 `ai.chat.write` 和 `report.tools.use`（或 superuser）时出现；写调用先生成审批并等待人工决策，批准前零副作用。批准/回滚还要求本人且拥有 `ai.chat.approve`；拒绝、过期、取消都不执行写操作。
- 并发与恢复围栏：审批执行签发 `AiApprovalLease`，提交前按 token 条件迁移；超时/取消有收尾围栏；超时和写线程已提交的竞态会重读真实结果，不把成功写误报为失败；`claim_run` 回收崩溃 run 的 pending/approved/executing 审批与租约，不覆盖已 executed；团队全过程持有用户级 `AiRunLease`，成员间不释放名额；含写审计的会话禁止删除并返回 409。
- `update_issue_status` 回滚恢复完整 before 快照（包括 update_time），原线上复验中先 update 再 create 时的时间戳冲突已修复并验证 LIFO 栈式回滚。create 回滚需目标问题仍与 after 快照一致，否则返回 409、不覆盖人工改动。
- 前端新增 `/ai/agent` 的「AI 运行中心」与 `api/ai/platform.ts`，六个页签：运行记录、评测集、技能、知识库、团队、审批与定时；悬浮助手接入技能选择、citations、`approval_required/approval_resolved` 卡片与审批历史恢复。

### 9.2 自动化、复审与构建

- 后端最终全量 `49 passed, 481 warnings in 32.52s`（Python 3.12，离线 SQLite；含 P0 原有 28 项与 P1/P2 新增 21 项）。`py_compile`、`git diff --check` 通过。测试覆盖权限/SQL 可见性/引用、技能和团队越权、审批竞态、超时/取消、stale run、栈式回滚、调度权限复核等。
- 前端改动文件定向 typecheck 0 个新增错误（仓库全量 typecheck 的 134 个错误是既有无关项）；production build 成功，线上入口 `index-index-AWWyRbPr.js`（206875 B）已加载。独立只读复审：前端 7/7 通过；后端两轮复审最终通过（含超时已提交成功归一与 stale 审批/租约围栏）。
- 部署：后端 10 个文件打包上传、备份，再在服务器执行 `docker compose -f docker-compose.server.yml build backend && up -d backend`；前端 dist 备份后 cp 到 `/opt/self-controlled/frontend-dist`，`nginx -t && reload`。线上 `/docs` 与站点 200、Uvicorn startup complete、无 Traceback/ERROR；生产 PostgreSQL 已建所有新表与租约索引。

### 9.3 线上真实验收（验收数据已清理）

- 知识与技能：创建验收知识文档与知识检索技能（改过一次，多版本快照为 v2）；真实 `deepseek-chat` 和 skillId 的 agent SSE 返回 run_start.skill、search_knowledge 的 tool_start/tool_result/citations；run detail 与 conversation 历史恢复 citations。
- 评测：从真实 run 建用例并修改必需工具/skill 后跑真实评测，attempt 通过、得分 1.0；缺少必需工具/输出不匹配的评分路径由单测覆盖。
- 写审批：真实模型依次触发 create→update，批准执行，先回滚 update 再回滚 create 成功、问题消失。首次验收发现 update 回滚推进 update_time 导致更早 create 无法回滚，已修复并线上栈式复验；拒绝场景确认 SSE tool_result 失败、issue 未创建。
- 悬浮助手 UI：选择知识技能后真实检索，展示工具步骤与引用；真实 create_issue 卡片待批准，点「批准执行」后生成成功、步骤成功、卡变已执行并创建问题；到审批中心点「回滚」二次确认成功，审批已撤销、问题 GET 返回 4004；整页刷新后从历史恢复该会话，审批卡仍显示已撤销，console 0 error。
- 团队：真模型完成检索→总结，SSE team_start/member_start/member_done/team_done 正常；API 团队 run 10/11、UI 团队 run 13/14 的成员顺序、工具步骤、最终结果和会话落库均通过。
- 定时：创建 5 分钟任务并绑定检索技能，run-now 成功；30 秒调度循环随后自动 tick 成功、next_run_at 推进、产出新会话与 run；`sys_message` 存在对应 ai_schedule 通知；UI 记录/启停可用，验收后停用并删除。
- AI 运行中心六页：运行记录筛选/详情与 citations、评测结果 dialog、技能版本 dialog、知识搜索、团队编辑与运行、审批详情/回滚、定时任务运行记录 dialog 均实际操作验证；清理后六页空态与三种内置技能/内置团队正常，console 0 error。
- 验收清理：公开 API 删除验收知识/技能/评测/团队/定时任务及无审计会话；6 个带审计的验收会话在单事务内清理 approvals/write_actions/runs/steps/messages/conversations 与 2 条定时通知，删除前备份相关表到服务器 `/opt/self-controlled/backups/db-before-aip1p2-accept-cleanup-20261218-020919.dump`。清理后恢复基线：会话 10、历史 P0 run 1、审批 0、技能 3（内置）、知识 0、评测用例 0、团队 1（内置）、定时任务 0；验收真实模型用量仍计入 ai_usage（无 conversation id 可归属，未删）。

### 9.4 已知限制与回滚面

- 自动化测试用 SQLite，未做真实 PostgreSQL 多 worker 并发/故障注入压测；租约、条件 UPDATE、部分唯一索引已在生产 PG 建表并单 worker 真实验收，这是当前残余风险。
- 未另建受限非管理员账号做线上 UI 验证；跨用户、角色可见性、越权与权限重验由单测和复审覆盖。
- 新表靠应用启动 create_all，无 Alembic 迁移；回滚后端/前端后旧代码会忽略新表。需彻底回退时可恢复服务器上的后端构建/前端 dist 备份，再决定是否保留新表。
- 写操作目前仅问题创建/状态更新；回滚以快照比对为准，遇到人工并发修改会拒绝覆盖并要求人工处理。

