# AI 功能入口全量审计（v3 计划 `12）

- 审计日期：2026-12-22
- 基线：`git@aca138f`（“docs(plans): approve v3 AI visibility and system refactor plan”）。本文行号均按该 `HEAD`；审计时工作区已有并行 R1 修改（未纳入本表，不作为现状证据）。
- 范围：前端 routes/views/components/api 与后端路由/服务；`12、`0.4、`0.5、`7、R1/R3 验收口径。只读代码审计，未运行系统，未改代码/配置，仅新增本文档。
- 口径：“调用模型”=用户动作会直接或异步发起 LLM 请求（含服务商测试、嵌套委派）；仅保存配置/检索知识/看审计列表记“否”。`R3 的“完整确认快照”指：预览展示实际发送的全部 `messages` + promptHash + 带 TTL 的 DB 持久化 + owner 校验 + 一次性条件消费。基线中没有任何入口达到此标准。

## 0. 结论摘要（先看）

1. **最高危：报告页默认 `local` 分支仍是直发旧 `ai_task`。** `views/report/ai/index.vue:1029` 默认 `engine = 'local'`；同页 local 报告/PPT 直接 `reportApi.taskStart` / `pptApi.genStart` 并带 `providerId/model`（`:319-325、856-865、893-903`），落在 `ai_task.py` 的 `_run_report_task:469` / `_run_ppt_task:1993` / `_run_wecom_task:682`，最终 `report.py:_ai_write:460` 直接发 HTTP。**无预览、无确认、无 `AiRun/AiUsage/AiArtifact` 记录。** `report/ppt/gen` 与所有 PPT 编辑/预览页的 `PptAiDialog`（local 分支）同理。`octop` 分支才有 `prepare→confirm`。
2. **octop 预览不是 R3 的完整确认快照。** `prepare` 只展示 `prompt/dataDigest/model(用户填的 ref)/expiresAt`；实际 system 消息（`_REPORT_RUNTIME_PROMPT` + 数据摘要）未完整外显；没有 `promptHash`，预览/任务存在进程内 `_PREVIEWS/_TASKS` 字典，不是 DB；确认时按当时 provider 重新解析，陈旧/已停用 ref 会**静默回退**到 default/first OpenAI provider。旧 `POST /report/ppt/octop/report` 仍可直接发模型。
3. **“只走可用目录”未实现，且与缓存叠加：** 后端 `/ai/providers`、`/apikey/providers` 全量返回、无 `enabled` 过滤；`/ai/providers/{id}/models`、`/apikey/providers/{pid}/models` 和多个 `.../test` 不校验 `enabled`；`_pick_provider` 对显式 `providerId` 直接按 id 返回，**不查 enabled**。`ModelPicker` 读全量管理接口、localStorage 缓存 5 分钟直接跳过网络、刷新不重拉 `providers`；清理缓存只清 localStorage，不动已挂载组件里的 `groups/providers`。
4. **除 local 报告/PPT 外，仍有多个不经确认或提示词展示就调模型的入口：** `/work/plan` 两处（`/plan/ai`、`/plan/ai-generate`）、`/report/mindmap` 与看板的 `/mindmap/ai`、`/ai/automation` 的 4 个 AI 动作；`/ai/agent` 里评测运行、团队运行、定时创建/启用也没有“确认提示词版本”。评测/团队/定时的 `model` 还是可自由文本，`providerId` 有裸数字输入。
5. **治理外的直连：** 管理员 `/local-ai/chat`、`/local-ai/learn`、`/local-ai/api` 经 Self 的 `/v1/local-ai/gateway/{path}` 直通外部 local gateway；`/ai/console` 用 iframe 打开硬编码 `http://127.0.0.1:11434`（Ollama）。它们不经过 `AiProvider/AiRun/AiUsage`、不显示/冻结任何 Self 提示词、无 Self 审批；`/ai/console` 甚至没有 Self API。前三者仅 superuser；`/ai/console` 是纯前端 iframe，打开即可直连本机 Ollama，没有 Self API 侧的二次校验可依赖。
6. `models/test` 等旁路也会**真的调用模型**：`/ai/settings`、`/ai/manage`、`/ai/mykey` 的测试按钮，以及 `/apikey/providers/{pid}/test` 无 `require_perm`（登录即可）均可打已停用 provider。

## 1. 判定与优先级

- **P0（必须先关/迁）**：报告页 local 默认直发；本地报告/PPT/周报旧 `task/start`；`/report/generate`、`/report/weekly-text`、`/report/ppt/octop/report` 等直发；octop 提示词未进入完整 messages 快照且可静默换商；停用 provider 仍在目录/缓存/显式 `providerId` 可用。
- **P1**：计划/思维导图/自动化无预览确认；评测/团队/定时无确认快照且可自填 model；provider 测试绕过启用态；管理端 local-ai/Ollama 直连。
- **P2（治理面）**：专家/技能/知识/记忆/MCP/WebResearch 等不发模型但可修改提示词、工具集或外部检索；需要统一纳入提示词注册与审计说明。

---

## 2. 对话入口（chat / FAB / 委派 / 运行时）

| # | 入口（页面/组件） | API | 调模型 | 服务商/模型怎么得到 | 提示词显示/确认 | 工具权限与审批 | 审计/交付物 | 绕过与证据 |
|---|---|---|---|---|---|---|---|---|
| C1 | `/ai/chat`（`views/ai/chat/index.vue`）普通对话；前端两路 | `POST /ai/chat`（非流）、`POST /ai/chat/stream`（流式 SSE） | 是 | 页面独立 select；`aiApi.listProviders`→`GET /ai/providers` 全量（无 enabled filter）；默认 `isDefault‖providers[0]`（`chat/index.vue:92-101`）；选模型用 `providerModels`（无启用检查）。请求带 `providerId/model`（`:278-281、307-316`）。后端 `_pick_provider` 显式 id 不查 enabled。 | ❌ 无确认；不展示最终 messages/system。非流 `/ai/chat` 不追加 `AGENT_SYSTEM_PROMPT`（`ai.py:802-840` 附近），流式走 `_agent_chat_stream` 会追加。 | 需 `ai.chat.view`；`/ai/chat/stream` 用 `agent_tool_names`；写工具需 `ai.chat.write` 且在 runtime 审批（`ai_runtime_gateway.py:318-427`）；普通工具默认只读。 | 会话消息落 `AiConversation`；流式 `AiRun` + `AiUsage`；有 artifacts 下载；非流也记 usage（`_record_usage`）。 | **用需 `ai.manage.view` 的 `/ai/providers` 给普通对话选型（`chat:93`）权限错配；全量含停用。** 默认取 `providers[0]` 不筛 enabled（`:94-99`）。 |
| C2 | 全局 FAB `AiAssistant.vue`（挂 `layouts/basic.vue:16,305`，所有页） | `POST /ai/chat/stream`（`AiAssistant.vue:1992`） | 是 | 载入 `aiApi.publicProviders()`（`/apikey/providers` 全量）+ `defaultModel`（`:1619-1620`）；`modelKey` 拆 `providerId::model` 进 `selectedPayload()`（`:1900-1912`）。无 enabled 过滤。 | ❌ 无确认；可打 `mode=agent`、选 skill/专家；实际 system 不显示。 | 同 `/ai/chat/stream`；面板内 `ApprovalsPanel` 审批写工具；`answerQuestion` 提问。 | `AiConversation/AiRun/AiUsage`；`ArtifactsPanel` 可下载；审批列表。 | 缓存/列表无 enabled；显式停用 providerId 被 `_pick_provider` 接收；无确认（R3 建议聊天可选每次确认默认开）。 |
| C3 | C4 只读委派：聊天中模型调用 `ask_agent`/`task` 工具触发的二次模型调用 | 不是独立公开路由；`ai_tools`→`ai_c4._delegate`→`_call_model_sync`（`ai_c4.py:423, 555`） | 是 | `_resolve_delegation_target`：当前 running `AiRun` 会话 provider；停用则明确报错；否则 default enabled；model=run.model‖provider.model（`ai_c4.py:386-420`）。显式关注：**这里基线已做 enabled 拒绝且不换商**。 | ❌ 不展示 `DELEGATION_GUARD/TASK_SYSTEM_PROMPT`；无确认。 | 仅作为工具调用（需 `ai.chat.delegate`）；委派无工具循环、无工具访问（`ai_c4.py:365-383`）。 | 写 `AiDelegation` 审计（prompt/response/model/usage）+ `AiUsage scene=delegate`；一次性答案返回。 | 回归需覆盖：会话 provider 停用→明确失败；不得 fallback；model 为空/未列目录。 |
| C4 | 运行时网关（内部，供 agent runner） | `POST /internal/runtime/model/v1/chat/completions`；`POST /internal/runtime/mcp` | 是 | Bearer runToken→`_authenticate_run`（`ai_runtime_gateway.py:50-97`）；校验 run running、user 匹配；provider 必须 enabled 且 openai 协议；模型取 token ctx；无模型同意清单校验。 | ❌ 不面向用户展示/确认。 | allowed = 令牌 allowed_tools ∩ 当前 `agent_tool_names` − GATED/DISABLED（`:67-75`）；写工具仍创建审批并等 `approved`（`:372-396`）。 | `AiRun`/steps；tool 审批 `AiApproval`；artifacts。 | provider 仅在 token 生成时检查 enabled？网关检查 `provider.enabled==1`，但 `_pick_provider` 在会话起点可给停用 provider；需要 R1 前后双层测试。 |
| C5 | `/ai/console`（`views/ai/console/index.vue`） | 无 Self API；iframe `http://127.0.0.1:11434/`；新窗口 `window.open`（`:4,11-13,49-55`） | 是（外部 Ollama） | 完全由 Ollama 页面选模型；不查 `ai_provider`。 | ❌ 无 Self 预览/记录。 | 无 Self 工具/审批；依赖本机 Ollama 权限。 | ❌ Self 无审计/无 AiRun。 | **管理员旁路：浏览器直连 Ollama；无 Self 权限、使用量、停用/提示词治理。** |

---

## 3. 报告 / PPT / 看板 / 思维导图

| # | 入口（页面/组件） | API | 调模型 | 服务商/模型怎么得到 | 提示词显示/确认 | 工具权限与审批 | 审计/交付物 | 绕过与证据 |
|---|---|---|---|---|---|---|---|---|
| R1 | `/report/ai` 页面 `engine='local'`（默认）· 定制报告 | `POST /report/task/start` `{mode:'report',providerId,model,...}` | 是 | 模板 `ModelPicker v-model:provider-id="providerId" v-model:model="model"`（`report/ai/index.vue:1618-1634`）；`providerId/model` 传 `taskStart`（`:893-903`）；留空时 `_ai_write` 走 enabled 的 default→其它启用。`ModelPicker` 用全量 `/ai/providers` + 缓存。 | ❌ 无确认；`_ai_write` 直接拼 `messages=[system:prompt, user:数据]`（`report.py:506-515` 附近），不显示全文/不冻结。 | 无工具循环（纯文本请求），无需 tool 审批；受 `report.ai.view`/`report.tools.use` 等路由权限。 | 任务结果/业务报告；基线 `report.py/ai_task.py` **无 AiRun/AiUsage/AiArtifact 命中**；无 promptHash。 | **`engine=local` 默认（`:1029`）。** 该分支是 R3 重点要移除；`_ai_write` 指定失败后会回退其它 enabled（`report.py:478-497`），无提示。 |
| R2 | 同上 · 定制 PPT（local） | `pptApi.genStart` → `POST /report/task/start` `{mode:'ppt',providerId,model,...}`（`ppt.ts:143-147`） | 是 | 同上 `ModelPicker`（`:856-865`） | ❌ 无确认 | 同 R1；无工具。 | `ai_task._run_ppt_task`（`ai_task.py:1993`）写 `BizPptDoc` 交付物；无 AiRun/AiUsage。 | 同 R1。 |
| R3 | 同上 · 周报/weekly（`mode='wecom'`） | `taskStart({mode:'wecom'?...})`（`report/ai/index.vue:319-325`）→ `ai_task` 任务 | 是 | `providerId/model`（`taskStart` 参数 `:321-322`）；worker `_run_wecom_task:682`→`_ai_write:743`。 | ⚠ 只在 `BizPrompt`/默认模板可改；无确认快照；提示词全文不发前端。 | 无工具。 | `ai_task` 结果；无 AiRun/AiUsage。 | **周报也走 local 直发，不是只有报告/PPT。** |
| R4 | `/report/ai` `engine='octop'` · 报告/PPT | `POST /report/ppt/octop/prepare` → `POST /report/ppt/octop/confirm`（`report/ai/index.vue:1287,1333`） | 是（confirm 后 runtime worker） | 页面上 octop 模型来自 `GET /report/ppt/octop/models`（`:1038,1637-1652`，只列 enabled+openai，`ref=name/model`）；不传 `providerId`。后端 `_resolve_report_runtime_plan` 用 enabled 行解析 ref；未匹配则静默默认 enabled OpenAI（`octop_ppt.py:570-622`）。 | ⚠ `prepare` 有预览：`prompt`(用户模板全文)、`dataDigest`、`model`(ref)、`expiresAt`、`ttlSeconds`（`_public_preview:1564-1610`）。**不含完整 system messages、实际选中的 provider、promptHash**；`_build_octop_preview` 只存 `prompt/dataMd/template/meta` 到 `_PREVIEWS` 进程字典（`:1612-1748`）。confirm 后才拼 `_REPORT_RUNTIME_PROMPT`+数据（`:648-653`）。 | runtime 路径；无用户可配置工具权限，写工具通用审批仍在 runtime gateway。 | `TASKS`/`_PREVIEWS` 在进程内；任务/交付物可见；`octop_ppt.py` 无 `AiRun/AiUsage/promptHash` 命中；审计不持久。 | **无 `promptHash`、无 DB 持久化/条件一次性（`_PREVIEWS` 内存）；预览后停用/改 ref 会静默切 provider；系统段未显示。** `/report/ppt/octop/models` 自身过滤 enabled 但列表仍受 `ModelPicker`缓存无关。 |
| R5 | `/report/ppt/gen`（隐藏菜单，`router/modules/report.ts:32`） | `pptApi.genStart` → `POST /report/task/start` `mode=ppt`（`view:173`） | 是 | **无 ModelPicker/providerId/model**；`_ai_write` 自动选 enabled default→其它。 | ❌ 无确认 | 同 R1。 | 同 R2。 | 默认 local 直发漏洞，用户界面不显型/不显示最终 prompt。 |
| R6 | `PptAiDialog`（`report/ppt/ai-dialog.vue`，在 `report/ppt/index.vue:14`、`ppt/edit/index.vue:12`、`ppt/preview/index.vue:17` 引入） | local：`pptApi.genStart`（`:142-162`→`/report/task/start`）；octop：`pptApi.octopStart`（`:165-177`→`/ppt/octop/start`） | local 是；octop 现 410 不调 | local 分支有 `ModelPicker`（`:295`），传 `providerId/model`；octop 分支只传 `expertId`、不调用 prepare/confirm。 | ❌ local 无确认；octop 分支旧 UI 无预览。 | local 同 R1；octop 410。 | local 同 R2。 | **对话框不是安全路径：默认 local 直接发，octop 分支还调用已下线 `start`（`octop_ppt.py:2061-2067` 返回 410），比 report/ai 页落后。** |
| R7 | `/report/mindmap` 页 AI 生成 & `/report/board` 看板 `genMindmap` | `POST /mindmap/ai` → 再 `POST /biz/mindmaps`（`mindmap/index.vue:278-302`；`board:613-640`） | 是 | 前端只发 `{topic,kind,year}`，不选型；后端 `_pick_provider(db, body.get("providerId"))`→默认；`payload.model = body.model or provider.model`（`mindmap.py:124-...`）。直接 API 可填 `providerId/model`：显式停用仍用 `_pick_provider`。 | ❌ 无预览；system 是硬编码“资深工作总结…只输出 JSON”，user 是拼的 prompt。 | 无工具。受 `report.ai.view`。 | 导图落 `BizMindmap`；无 AiRun/AiUsage；`_usage` 未持久化。 | 未选 provider 的普通点击走默认 enabled；直接 API `providerId` 可绑停用。AI 失败静默回本地树。 |
| R8 | `/report/board` 快速生成 PPT（含 `ModelPicker`） | `POST /biz/pptDocs`（`board:605`） | **否**（前端 `buildSlides` 本地拼；通用 CRUD 保存） | `ModelPicker` 只发 `providerId`（`:795`）无 `model`；`/biz/pptDocs` 是通用表 CRUD（`biz.py:73`），不调模型。`/ai/providers` 全量载入但只是列表文案过滤 `enabled!==0`（`board:580-590`）。 | — | —。 | 仅 PPT 文档保存；无模型调用/无 AiRun。 | **假选型：选模型不生效，providerId 可能被忽略。** 若产品宣称“AI 生成 PPT”，它实际不是模型生成，应移除/改名并加回归。 |
| R9 | 仅 API 的旧直发：`POST /report/generate`（`report.py:544,549`）、`POST /report/weekly-text`（`:988,993`） | `reportApi.generate` / `weeklyText`（`api/report.ts:25,35`）；全前端 grep 无组件调用 | 是（当 `useAI` 等条件） | `providerId/modelOverride` 从 body；`_ai_write`（`report.py:582,1117`）直接发。 | ❌ 无确认/无预览。 | 无工具。 | `_ai_write`；无 AiRun/AiUsage。 | **API-only 绕过仍活**：canonical 前端没有入口≠后端不可调。需 410/迁移或加确认门槛。 |
| R10 | 仅后端的旧 Octop 直发：`POST /report/ppt/octop/report`（`octop_ppt.py:1870-1913`） | 前端 `pptApi.octopReport` 存在（`ppt.ts`）但页面未找到调用 | 是 | `_report_runtime_plan_from_env(payload.model)`→`_resolve_report_runtime_plan`；直接接受 `model` ref，无 prepare/confirm。 | ❌ 无预览。 | 同 runtime。 | `TASKS` in-memory；无 AiRun 命中。 | **旧接口未关闭**，直接以任意 model ref 起 thread。`/ppt/octop/start` 已 410，但 `report` 没下。 |

---

## 4. 计划 / 自动化 / 平台 AI（团队、评测、定时）

| # | 入口 | API | 调模型 | 服务商/模型 | 提示词确认 | 工具与审批 | 审计/交付物 | 风险/证据 |
|---|---|---|---|---|---|---|---|---|
| A1 | `/work/plan` “AI 分析并建议计划”（`work/plan/index.vue:287-314`） | `POST /plan/ai`（`plan.py:184`） | 是 | `ModelPicker`（`:578`）→`providerId/model`；后端 `_pick_provider(body.providerId)` **显式 id 不查 enabled**；模型 `body.model or provider.model`；`_build_payload` 用全局 cfg 参数。 | ❌ 无预览；system+硬编码 user prompt 不显示（`plan.py:225-241`）。 | 无工具循环；需 `work.plan.view`。 | 返回建议/`byAI`（`plan.py:251`）；无 AiRun/AiUsage。失败静默规则建议。 | 显式停用 provider 可被直接 API 命中；选型来自全量 `ModelPicker`；无确认。 |
| A2 | `/work/plan` “AI 生成年报计划”（`work/plan/index.vue:250-265,556`） | `POST /plan/ai-generate`（`plan.py:299`） | 是 | `ModelPicker` 必选；`providerId/model`→enabled 链（`plan.py:468-477` 附近）只筛 enabled、无 model 目录校验；失败回退 default→其它 enabled。 | ❌ 无预览；有上一年数据 digest 拼入 prompt，不显示也不冻结。 | 无工具；需 `work.plan.update`（会覆盖计划）。 | 生成 items，调用方 adopt；无 AiRun/AiUsage。 | **会覆盖年度计划却无确认/快照**；model 可任意文本；失败静默换 enabled provider。 |
| A3 | `/ai/automation` 定时自动化（`views/ai/automation/index.vue`；后端 meta 动态表单） | `/ai/automation/jobs` CRUD + `POST /{id}/run`；动作 `ai_daily_digest`/`ai_weekly_digest`/`ai_learn_sync`/`ai_about_sync` | 是（4个 AI 动作） | UI 是裸 `el-input-number` `providerId`（`automation/index.vue:489-495`）；无 model 字段；后端 `_ai_chat(db,prompt,provider_id)`（`automation.py:462`），provider 默认/指定；动作 `:522,536,596,658`、`ACTIONS_IMPL:681`。 | ❌ 无预览；提示词硬编码在各 act 中；无版本/确认。 | 无 AI 工具；定时任务外层的 `report.tools.use`/调度权？需各自路由权限。 | 自动化执行日志/结果；无 AiRun/AiUsage 命中。 | providerId 裸数字，无可用目录；可后台无人触发模型而无确认；非“AI”的其它 jobs 不调模型（见附录）。 |
| A4 | `/ai/agent` → `EvalPanel` 运行评测 | `POST /ai/eval/cases/{case_id}/run`（`ai_platform.py:941`）；payload 有 `model` 可自由文本（`EvalPanel.vue:71,133,406`） | 是 | 后端 `_pick_provider(body.providerId)` 但 UI 无 providerId → 默认；`model = body.model or case.model or provider.model or cfg.model`；显式 `providerId` 可停用。 | ❌ 无确认；`messages=cfg.system_prompt+case.prompt+append_agent_system_prompt`（`:1002-1006`）；不显示实际全文。 | allowed=`agent_tool_names−WRITE_TOOL_NAMES`；若 case.skill_id 再与 skill.allowed_tools 交集（`:981-990`）；无写工具因而不需审批。 | `AiEvalAttempt`（output ≤20000、actualTools/missingTools、run_id）；有 run 记录；无 promptHash。 | **case.model/model 输入自填；无 preview；评测历史可创建 case 但无确认。** |
| A5 | `/ai/agent` → `TeamsPanel` 团队运行 | `POST /ai/teams/{team_id}/run`（`ai_platform.py:1349`）；`runModel` 自由文本（`TeamsPanel.vue:289,568-598,917`） | 是（逐成员） | 无 providerId 字段→`_pick_provider(None)`；`model=payload.model or provider.model or cfg.model`（`:1370`）；显式 API `providerId` 可停用。 | ❌ 无确认；`messages=_prepare_messages+append_agent_system_prompt`（`:1385-1395`）；每个成员追加姓名/角色/instructions/团队指令/前序答案并依次调用（`:1456-1477`），不显示。 | `allowed=list(m.allowedTools)−WRITE_TOOL_NAMES`（`:1413-1414`）；用户级 team lease；无写工具。 | 团队运行结果/逐 member run_id；无提示词快照。 | 团队 prompt 是可编辑的协作指令；可自填 model；无 confirm。 |
| A6 | `/ai/agent` → `SchedulesPanel` 定时 AI 任务 | `GET/POST `/ai/schedules`、PUT/DELETE `/ai/schedules/{id}`、`POST /ai/schedules/{id}/run-now`（`ai_platform.py:1669-1794`） | 是（到点执行/立即运行） | UI `model` 文本输入 + `providerId` 裸 `el-input-number`（`SchedulesPanel.vue:92-107,168-169,500-505`）；`_validate_schedule_provider` 只校验存在、不 enabled（`ai_platform.py:1651-1657`）；`ai_scheduler.py:169-172` 取 provider/model。 | ❌ 创建/启用无预览/确认；消息=`cfg.system_prompt + schedule prompt + append_agent_system_prompt`（`ai_scheduler.py:207-211`）。 | 无技能：全局 allowed∩非 WRITE；（有技能）skill.allowed_tools∩非 WRITE；再次去 WRITE（`ai_scheduler.py:186-206`）；遇审批直接失败“定时任务不允许写操作审批”（`:292-293`）。 | `AiScheduleRun` 记录 status/summary/error；新建会话；可能 AiRun；无 prompt hash。 | 创建时无法看到实际 prompt；调度时 `_pick_provider` 可拿停用 provider（虽然 `_validate...` 当时存在）；无人审批故写工具被移除是正确红线，需保持。 |
| A7 | `/ai/agent` → `ApprovalsPanel/ArtifactsPanel/RunsPanel/KnowledgePanel/MemoryPanel/ExpertsPanel/SkillsPanel`、`WebResearchPanel` | 见附录 API 表 | 否（本身只 CRUD/查看；工具执行可能由其他入口） | — | 可编辑专家/技能 instruction、知识、memory；**不是**提示词注册中心，无版本确认管线。 | `ApprovalsPanel` 审批/回滚（`aiPlatformApi.decideApproval/rollbackApproval`）；技能/团队 allowedTools 是后续运行工具权限来源。 | approvals/artifacts/runs 可查；技能/专家有版本；业务审计表。 | 存在多个未注册 prompt 源：`ai_agent.py:142-152` `AGENT_SYSTEM_PROMPT`；`ai_c4.py:365-383` GUARD；`octop_ppt.py:556-568` `_REPORT_RUNTIME_PROMPT`；`ai_scheduler`/team/eval 拼接；`settings` 可改全局 `AiConfig.system_prompt`；旧 `BizPrompt`。须统一注册/哈希。 |
| A8 | `/ai/mcp` 工具页（`views/ai/mcp/index.vue`） | `GET /report/ai-tools/mcp/tools`、`POST /report/ai-tools/mcp/call`、`GET .../calls` | 否（人工调工具；非模型调用），但可执行 side-effect 只读/写检查 | 无模型 | 无模型提示词 | 需 `report.tools.use`；`mcp_call` 明确拒绝 `name in WRITE_TOOL_NAMES`：“写工具必须经 AI 对话内人工审批执行”（`ai_tools.py:1185-1224`）；再查 `_mcp_allowed_tools`。写工具不可从此处执行。 | `_audit` 落 `BizAiTask mode='mcp'`（tool,args,success,ms）；calls 列表。 | 正确边界：不要因本次改造放松；但只读工具可手工无提示执行，属预期。 |

---

## 5. 服务商测试、管理页面（会发起模型请求）

| # | 入口 | API | 调模型 | 选型 | 提示词 | 审计 | 风险/证据 |
|---|---|---|---|---|---|---|---|
| P1 | `/ai/settings` “配置与测试”（`views/ai/settings/index.vue:57-70,86-108`） | `POST /ai/providers/{id}/test`（`ai.py:433-499`）+ `GET/PUT /ai/config` | 是（test） | `listProviders()` 全量，`def = isDefault‖list[0]` 不筛 enabled（`:68-69`）；test payload `{prompt:testPrompt, model:cfg.value.model}`（`:97-100`）。后端 `row=db.get` 直接 id 不看 enabled（`:456`）；model=body.model or row.model or DEFAULT_MODEL（`:461-462`）。 | **测试 prompt 可编辑并展示，但不确认/不保存为版本**；全局 `system_prompt` 可 PUT /ai/config`（`:499` 附近），无版本/审计/回滚。 | test `_record_usage(scene='test')`（`:475`）；config 修改无审计。 | 可配置全局模型温度等；停用 provider 仍可选测试；仅 `ai.manage.view/update`，非普通用户。 |
| P2 | `/ai/manage` 服务商管理（`views/ai/manage/index.vue:71-138`） | `/ai/providers` CRUD、`/providers/{id}/default`、`test` | 是（test 按钮） | `listProviders` 全量；`testProvider(p.id,{prompt:'ping'})`（`:103-116`）；不重新筛 enabled。set_default 清后端模型缓存但未清前端 localStorage（管理页无 `clearModelCatalogCache`）。 | ‘ping’ 固定/不展示最终请求；不确认。 | 修改 provider CRUD 无专门审计；test 记 AiUsage。 | `/ai/providers` 全量是 `ModelPicker` 的源，简单在 `/ai/providers` 过滤会破普通用户选型；需分开 admin 管理目录与可用目录。 |
| P3 | `/ai/mykey` / `views/system/apikey/index.vue` 及 `provider-panel.vue`（两套近似页） | `/apikey/keys` CRUD、`/keys/{kid}/test`、`/test-raw`、`/keys/{kid}/models`、`/keys/audit`；`/apikey/providers`、`/providers/{pid}/models`、`/providers/{pid}/test`、PUT provider | 是（test、models 拉取 / 或个人 key test） | `/apikey/providers` 全量（`apikey.py:473-479`）；`provider-panel.vue:43` 保存后调用 `clearModelCatalogCache()`（唯一调用点）；但只清 localStorage。`/apikey/providers/{pid}/test` **无任何 require_perm，只 get_current_user**（`apikey.py:584-...`），仍可打停用 provider；`/apikey/providers/{pid}/models` 需 `ai.manage.update`（`:564-574`）但无 enabled 检查。 | 测试 `ping` 不展示；provider 设置可改 default/model/preset（modelsPreset 可能是任意字符串）；无确认。 | `/apikey/keys/audit` 查历史；`test` 是否记 usage 需按实现；无 promptHash。 | **`provider-panel` 的清理不是全链路失效**；管理端与普通用户共用全量 `/apikey/providers`；个人 key 的 test-raw 可自填任意 base/payload。 |
| P4 | 任意登录用户调 `POST /apikey/providers/{pid}/test` | 同上 | 是 | 按 `pid` 取 `AiProvider`，忽略 enabled；用 `p.model` + 'ping'。 | 无 | 返回连接结果；未见 usage?（需复核） | 独立绕过点：UI 只管理页按钮，但 API 权限过宽（登录即可）。R1 应在 API 层测无权限/停用。 |

---

## 6. 管理员 local-ai 与外部推理旁路

| # | 入口 | API | 调模型 | 模型/提示词 | 确认 | 工具/审批 | 审计/交付物 | 证据 |
|---|---|---|---|---|---|---|---|---|
| L1 | `/local-ai/chat`（管理员） | 前端 `POST {localAiUrl}/v1/chat/completions` → Self `/api/v1/local-ai/gateway/{path:path}` → 外部 gateway | 是 | 模型来自 `/ops-api/models`/页面；`messages` 由页面发送，非 Self prompt 注册。 | ❌ Self 无确认 | 无 Self 工具审批；只 `require_local_ai_admin`=superuser（`local_ai.py:64-72`）。 | 外部 gateway 自己的日志/用量；Self `AiUsage/AiRun` 无。 | `local_ai.py:89-132` 任意方法代理，可转发 `X-Gateway-Authorization` 并由服务端注入 `X-Embed-Token`；`localAiChatStream`（`api/local-ai/index.ts:106-117`）直发。 |
| L2 | `/local-ai/learn`（学习模拟） | `GET /v1/models`、`POST /v1/chat/completions`（`learn/index.vue:392,411`） | 是 | 同 L1；页面模型 | ❌ | 同 L1 | 同 L1 | 同 L1 |
| L3 | `/local-ai/api` 手工 API 测试（管理员） | 任意 `path/method/body` 经 gateway（`presets:19-27` 包括 `/v1/chat/completions`、admin/ops API） | 是（可） | 用户自填 JSON/模型 | ❌ | 只 admin | 不产生 Self 审计 | **最大管理旁路**：任意方法、任意头（`X-Gateway-Authorization`）代理；若 gateway 可达 admin API，等于是管理员“任意脚本”。 |
| L4 | `/local-ai/keys`、settings、usage、logs、model、ops、overview、docs | 各 `/admin/api/*`、`/ops-api/*` 经 gateway；model 下载/切换/重启、config 等 | 否（除 learn/sim；model jobs 非 LLM 对话） | — | — | 只 admin | 外部 gateway 日志 | 不直接调 LLM，但可改外部模型、token、ops 配置，纳入本地 AI 治理边界。 |
| L5 | `/ai/console` | 见 C5 | 是 | 硬编码 Ollama URL | ❌ | 页面无 Self API 校验；能打开 iframe 即直连本机 Ollama。 | Self 无 | 若必须保留，至少显式“不受治理”标注/权限门；新约束应覆盖独立入口清单。 |

> `/local-ai/api`、`/local-ai/chat` 只在管理员进入；普通用户的 ai.chat 对话不得能通过这些外部 gateway。若“所有 AI 都需统一可见性”是硬要求，应把 local-ai 作为外部运行时通过统一 provider 适配，或明确豁免清单。

---

## 7. 非模型 AI 相关页面（配置/知识/工具/附件）——不要漏但判定为“不直接调用”

| 页面/面板 | API（`frontend api` 模块） | 作用 | 审计点 |
|---|---|---|---|
| `/ai/agent` → ExpertsPanel | `aiPlatformApi.listExperts/getAgentTools` + experts CRUD（`platform.ts:478+` 附近） | 专家、提示词、允许工具 | 专家版本有 `AiExpertVersion.snapshot`；无全局提示词注册/预览 hash；修改可能影响下次会话/团队/评测。 |
| `/ai/agent` → SkillsPanel，`/ai/skill` 页 | `/ai/skills`、`skills/{id}/versions`、`/report/ai-tools/skills/check`、`content` | 技能说明 + `allowed_tools` | 技能 allowed_tools 在 eval 与 schedule 参与工具限制；版本存在但不是统一 prompt registry。 |
| `/ai/agent` → KnowledgePanel | `/ai/knowledge` CRUD、`getKnowledge` | 知识库原文 | 检索结果可被 `search_knowledge` 工具带入模型；无单次提示词预览。 |
| `/ai/agent` → MemoryPanel | `/v1/ai/memories` list/delete | 长期记忆 | 可被工具/agent 用；删除属审计事件。 |
| `/ai/agent` → ArtifactsPanel/RunsPanel/ApprovalsPanel | `/ai/runs`、`/ai/approvals` decide/rollback、`/ai/artifacts` 下载 | 审计/回滚/交付物 | 审批回滚与写工具 actions 绑定；不回滚提示词版本（无 prompt hash）。 |
| `/ai/agent` → WebResearchPanel | `/ai/web/config`、providers 保存/test | 网络检索 API key/开关 | 不发 LLM（URL 检索），但影响 `web_fetch` 等工具输出；测试端点只需注意权限。 |
| `/report/prompt` 提示词页面 | `promptApi.list/save/reset` → `/prompt/list` 等 | 旧报告提示词模板 | 是模型输入 prompt 的另一处来源（`BizPrompt`）；无版本/确认；需入 prompt registry。 |
| `/ai/settings` general config | `/ai/config` GET/PUT | 全局 `system_prompt`/模型/温度 | 无版本/审计/回滚；R3 的提示词注册必须迁移这类可变全局 prompt。 |
| `/report/ppt` / `ppt/preview` / `ppt/edit` / `report/board` 菜单 | PPT 文档 CRUD、模板、数据集预览 | 非模型 | 但 `PptAiDialog` 从这些页面弹出（见 R6）。 |
| `/local-ai/model` / ops / usage 等 | 见 L4 | 模型部署/运维 | 不调用 LLM，但可改变 local 模型，是治理边界。 |

附录 API 复核锚点：`api/ai/index.ts:257-373`；`api/ai/platform.ts:428-518`；`api/report.ts:8-58`；`api/ppt.ts:90-223`；`api/ai-tools.ts:26-49`；`api/local-ai/index.ts:20,106,197-217`；`api/ai/automation` 由 automation/index.vue:78-89,159-231` 直接 requestClient。

---

## 8. 关键缺口明细（可执行修复/验收）

### G1. `ModelPicker` + 服务商停用/目录（R1）

- **后端全量**：`ai.py:213-217` `GET /ai/providers` 只依赖 `ai.manage.view`，`db.query(AiProvider).all()` 无 enabled filter；`apikey.py:473-479` `GET /apikey/providers` 同样全量（普通登录即可）。R1 要新增“可选目录”只返回 `enabled==1`，管理页另走管理目录（并保护 apiKey 等字段）；不能仅前端 filter。
- **模型目录无启用校验**：`ai.py:349-...` `GET /providers/{provider_id}/models` 在 `refresh=false` 时先读 `_MODEL_CACHE`（`:364`）再按 id 取 row（`:369`）；即使已停用也会返回缓存历史模型。没有 enabled 判断。`apikey.py:564-583` 的 `fetch_provider_models` 也只按 pid 查、拉取并写回。测试 `ai.py:433-499` 不查 enabled；`apikey.py:584` 测试更是无 require_perm。**直接调用停用 `/models` 仍成功**（R1 明确负例）。
- **显式 `providerId` 不受 enabled 约束**：`ai.py:107-127` `_pick_provider` `if provider_id: …if p: return p`（无 enabled）；仅未指定时查 enabled default/first。被 `/ai/chat`、`/ai/settings` test、`/plan/ai`、`/mindmap/ai`、评测 `run_eval_case:974`、团队 `run_team:1367`、`_validate_schedule_provider`、AI settings 等共用。聊天页/ModelPicker 传的 `providerId` 可命中停用；需统一“显式绑定失效=明确 4xx，不换商/不保留旧值”。同时 `_ai_write` 与 `plan/ai-generate` 失败后会切其它 provider —— 与“不能悄悄换商”冲突（虽然它们不直接用 disabled id）。
- **前端持久缓存**：`components/model-picker/cache.ts:5-13` localStorage `ai-model-catalog-v2`；`index.vue:72-82` `readCache` 5 分钟有效；`:111-122` `loadAll(force=false)` 只要 `cached?.length` 就直接 `groups.value=cached`，不再调用 `/ai/providers/{id}/models`。`:161-165` `refresh()` remove localStorage 后 `loadAll(true)` **但不重拉 `providers.value`**（`:170` 仅 onMounted）。停用 provider 在被某页面挂载后可以一直留在 groups；清理缓存也不会通知已挂载实例；`provider-panel.vue:43` `clearModelCatalogCache()` 是唯一调用。
- **非 `ModelPicker` 的同类列表**：`views/ai/chat/index.vue:92-101` 自行 `listProviders` 后选 `isDefault‖first`，无 enabled 过滤，只有 `loadProviders()` 初始化；`settings:57-70` 选 `isDefault‖list[0]`；`board:580-590` 取 `/ai/providers` 过滤 `enabled!==0` 只用于显示（且模型调用本就不发生）；FAB `AiAssistant:1619-1620` 用 `publicProviders`/`defaultModel`；`report/ai`、`work/plan`、`ppt/ai-dialog` 的 `ModelPicker` 都吃旧缓存。
- **验收测试**：停用 p 后，聊天页/FAB/报告 `report/ai`/PPT 弹窗/`work/plan` 两处/评测-团队-定时/自动化均不可选 p；`localStorage` 手填旧 catalog 仍在也必须被服务端拒；`/ai/providers`、`/apikey/providers` 不出 p；直接 `GET /api/v1/ai/providers/{p}/models`（含 `refresh=false` 缓存）和 `POST .../test` 被明确拒（例如 409/4004）；重新启用后（刷页面）立即能看到；用已停用 p 的 `providerId` 直接调 `/ai/chat/stream`、`/plan/ai`、`/mindmap/ai`、评测/团队/定时等返回明确错误、不悄悄切 p；新启 p 无缓存陈旧条目。

### G2. 报告/PPT 保持一个 runtime + 强制预览（R3）

- 最小步骤：① 关掉 `report/ai` 的默认 local 分支或将其隐藏在 feature flag 下（`engine='local'` 是默认），② 移除/迁移 `report/ppt/gen` 与 `PptAiDialog` 的 local `genStart` 调用（或统一调 `prepare/confirm`），③ 对所有 `/report/task/start` 的 AI 用途拒绝/返回明确迁移错误；`/report/generate`、`/report/weekly-text`、`/report/ppt/octop/report` 同样迁 runtime 或 410；④ `/ppt/octop/start` 保持 410。
- 新统一预览必须：构建**实际** `messages`（system `_REPORT_RUNTIME_PROMPT` + 数据摘要 + user/template + expert/skill/team 追加）并展示完整文本/摘要；`promptHash` 绑定内容；`previewId` DB 表 + owner + expiresAt；确认用条件更新（`used=false`→true）且校验 owner；过期/重放/换人/改数据/换模型/服务商停用全部明确失败。当前 `_PREVIEWS` 纯进程字典、`_TASKS` 进程内、`_public_preview` 不含 system/provider/hash → R3 必须改。
- **octop 解析回退**：`_resolve_report_runtime_plan` `ref` 未匹配时 `chosen = enabled 默认/第一个 OpenAI`（`octop_ppt.py:592-603`）；应改为“请求的 ref 找不到/已停用 → 明确报错，不换商”。此点尤其要在 preview 后、确认前停用场景加回归。
- **提示词全链登记**：把 `AiConfig.system_prompt`、`AGENT_SYSTEM_PROMPT`、`REPORT_RUNTIME_PROMPT`、`DELEGATION_GUARD/TASK_SYSTEM_PROMPT`、agent/team/skill instructions、`report/user prompt`、`BizPrompt` 等注册为可版本化条目并在预览中可追溯；目前是散落可编辑/硬编码。

### G3. 计划/导图/自动化也需要门槛（R1/R3 扩展面）

- `/plan/ai` 和 `/mindmap/ai` 后端都调用 `_pick_provider(body.providerId)`，不走 enabled filter；虽前端不传 `providerId`（导图）仍可 API 直传。建议迁统一 runtime 或加 `preview/confirm`；若暂留，至少给共享 `_pick_provider`加 enabled 约束并移除“未选=default 悄悄换商”的歧义。
- `/plan/ai-generate` 会覆盖年度计划，无确认/无 promptHash；应至少预览方案后确认。
- `/ai/automation` 的 `providerId` 裸数字；需要给 4 个动作增加可用服务商/模型选择器和提示词预览确认，或改由共享 scheduler 的确认模型。
- 评测/团队/定时的 `model` 文本：应只允许 `/ai/providers/{id}/models` 的同意清单（服务端校验），不要接受任意字符串；`providerId` 不应 UI 手填裸 id。评测/团队至少运行前展示将发完整 messages + hash 的预览；定时创建/启用前确认提示词版本（R3 明示）。

### G4. 审批/审计不得回退

- 运行时网关的写工具审批（`ai_runtime_gateway.py:372-396`）必须继续：`_create_approval`→等待 `approved`；`agent_tool_names` 将 `WRITE_TOOL_NAMES`（含 `create_issue/update_issue_status/write_file/edit_file/execute/memory_save/cronjob_*`）按 `ai.chat.write` 过滤（`ai_agent.py:238-270,512-515`）。
- 定时调度**无审批**：`ai_scheduler.py:186-206` 去写工具；遇 `approval_required` 直接失败（`:292-293`）。别为统一提示词预览把写工具重新暴露给定时任务。
- `/ai/mcp` 手工工具拒绝写工具（`ai_tools.py:1185-1224`）并记 `BizAiTask mode=mcp`；保持。
- 审计覆盖：目前 `ai_task`/`report`/`plan`/`mindmap`/`automation` 均无 `AiRun/AiUsage` 写入（基线 grep 0）；迁移到 runtime 后自然补 `AiRun`/`AiUsage`，但旧间接路径仍应记或关闭。报告/PPT交付物在 `BizReport`/`BizPptDoc`，不能以“文件在”替代提示词/模型/工具审批审计。
- `ai_c4` 已拒绝会话 provider 停用 (`ai_c4.py:386-415`)，保留并为“停用后委派”加回归；`ai_runtime_gateway` provider enabled 校验（`:78-84`）保留；不要在两处重复引入静默回退。

### G5. 本地 AI / Ollama（治理边界）

- `/local-ai/*` 管理员接口全部经外部 gateway：`local_ai.py:89-132` 中任意 path 代理、可选 `X-Gateway-Authorization` 抄送、自动注入 `X-Embed-Token`；没有 Self `AiUsage/AiRun`，没有 prompt snapshot/审批。`/local-ai/api` 可直接任意 path/method/body，是最明确的绕过。若新规则“所有模型调用走管理员可用目录+统一 runtime”，则至少要对 `/local-ai/chat`、`/local-ai/learn`、`/local-ai/api` 做显式豁免声明/关停，或加回到统一目录的适配；不能只改 `ai_provider`。
- `/ai/console` (iframe 127.0.0.1:11434) 无 Self API，可能不经过后端服务器（在管理员浏览器直连本机），必须单独处理（移除/改 iframe 到受控代理/标豁免）。
- 另注意：local-ai 页面服务端代理会原样转发请求；若产品希望“停用后不能推理”，外部 gateway 的模型停用/重启不在 `ai_provider.enabled` 中，必须明确两套治理是否合并。

---

## 9. 需要补的回归用例矩阵（建议落到 tests）

### R1 停用/目录/缓存（最高优先）
1. 建 enabled p1(default)、p2(enabled=0)；`GET /ai/providers`（admin）仍见 p2（管理用途），但用户可用列表必须只 p1。新可用目录不返回 p2 的任何字段。
2. 各 UI/接口（chat、FAB、settings、manage、mykey provider-panel、report/ai、ai-dialog、report/ppt/gen、board、plan 两处、mindmap、team/eval/schedule、automation、local-ai 无 Self）停用 p 后检查：不可选、不可自动默认、无缓存命中。
3. 手填 localStorage `ai-model-catalog-v2` 中 p2 仍显示同；浏览器刷新/硬刷新；`ModelPicker.refresh()`、切页、重新挂载，都不能选 p2/不调 p2。
4. 直接 `GET /ai/providers/{p2}/models`（含 `refresh=false` 先热缓存）→拒绝；`POST /ai/providers/{p2}/test`、`POST /apikey/providers/{p2}/models`、`POST /apikey/providers/{p2}/test`（普通登录）→拒绝。
5. 停用后用旧 providerId 调 `/ai/chat` 非流/流、`/ai/chat/stream`、`/plan/ai`、`/mindmap/ai`、`/ai/eval/cases/{id}/run`、`/ai/teams/{id}/run`、`/ai/schedules` run-now、`ai_task`/`_ai_write`→明确错误，不能回退另一个供应商；绑定 provider 的旧会话同样。
6. 重新启用 p（重新登录/刷页面），模型列表立即恢复；管理页设置默认后，不重启服务即生效（清后端 `_MODEL_CACHE` 与所有前端缓存）。
7. 测试 `/ai/providers` 的 `ai.manage.view` 与 `/ai/chat` 的 `ai.chat.view` 权限分离：普通 `ai.chat.view` 用户不应因调管理列表而空白/403。

### R3 预览/确认/重放
8. `report/ai` 默认动作不再走 local：点“生成报告/PPT/周报”必须有 preview 而不是 `/report/task/start`；`report/ppt/gen`、`PptAiDialog` local 分支同样。
9. preview 返回内容 = 确认后实际发给模型的 `messages` 全量（含 system `_REPORT_RUNTIME_PROMPT`、数据摘要、模板、专家/技能）；`promptHash` 在 DB；TTL 过期拒绝；确认后二次用同一 previewId 拒绝；不同用户使用 previewId 拒绝；改数据/模板/模型后旧 preview 拒绝。
10. 预览时选 pA，确认前停用 pA → 明确报错，不能悄悄用 pB（当前 `_resolve_report_runtime_plan` 会 fallback，必须补测试）。旧 `model ref` 找不到也必须报错。
11. 旧 `/report/task/start`（report/ppt/wecom）、`/report/generate`、`/report/weekly-text`、`/report/ppt/octop/report` 直发返回迁移错误/需 preview token；`/ppt/octop/start` 仍 410。
12. 重启/多 worker 后 preview 仍可正确校验（DB，不是 `_PREVIEWS` 内存）；同时确认一次性 CAS/事务防并发双消费。
13. 定时创建/启用需要冻结提示词版本（创建、启用、下次 tick 验证）；`eval/team` 至少预览；聊天每次确认可开关（默认开建议）。
14. `/plan/ai-generate` 的年度计划覆盖前预览确认；`/plan/ai`/`mindmap/ai`/automation 若未先迁移，至少停用 providerId 负例与提示词可见性测试。

### 审批/审计/遗漏面
15. 写工具路径保持：会话说 `ai.chat.write` 的 agent 发起 `write_file/edit_file/execute/memory_save/cronjob_*` → 必须 `ai_approval` 等待并 `approved` 才执行；拒绝/超时/重放不得执行；`/ai/mcp/call` 写工具仍 4003；定时去写工具、遇审批失败。
16. 迁移后每个模型入口有 `AiRun`（runId、model、provider）与 `AiUsage`；报告交付物有审计；禁止“只在任务结果里有”。
17. `ai_c4`：会话 provider 停用 → 明确错误、不换商；default enabled 下委派成功并有 `AiDelegation`+`AiUsage`。
18. `ai_runtime_gateway`：停用 provider → 拒；token allowed_tools 过期/越权 → 拒；与当前 `agent_tool_names`交集（权限撤销后立即失效）。
19. `/plan`、`/mindmap`、`/automation` 无拒绝 silently rule fallback 的“成功返回”误导：模型失败应明确提示/不影响“byAI=false”标记（已有部分 byAI 可观测）。
20. `local-ai` 管理员非 superuser 被拒（`require_local_ai_admin`）；`/ai/console` 如果保留，至少权限/来源警示与独立豁免记录。

---

## 10. 入口速查索引（“会选模型”的全部用户可达形态）

**显式选择 provider/model（UI 或 API 可指定）**
- 聊天 `/ai/chat`：自建 select → `/ai/chat`/`/ai/chat/stream`。
- FAB `AiAssistant`：`modelKey` → `/ai/chat/stream`。
- `/report/ai`：`ModelPicker`（local 报告/PPT/周报）→ `/report/task/start`；octop 模型 ref → `octop/models` + `prepare/confirm`。
- `PptAiDialog`（我的 PPT/编辑/预览）：`ModelPicker`（local）→ `genStart`；octop 旧 `start` 410。
- `/work/plan`：`genProviderId/genForm.model` → `/plan/ai-generate`；`aiProviderId/aiForm.model` → `/plan/ai`。
- `/ai/agent` 评测：`form.model` 文本 → `/eval/cases/{id}/run`（无 provider 字段，API 可填 providerId）。
- `/ai/agent` 团队：`runModel` 文本 → `/teams/{id}/run`（无 provider 字段）。
- `/ai/agent` 定时：`model` 文本 + `providerId` 数字 → `/ai/schedules` CRUD/run-now + scheduler。
- `/ai/automation`：`providerId` 数字 → 4 个 AI 动作（无 model 字段）。
- `/ai/settings`（test model）→ `/ai/providers/{id}/test`；`/ai/manage` → `test`。
- `/ai/mykey` / `system/apikey`：provider-panel 保存/默认/启停/模型预设（影响后续目录）；测试 `/apikey/providers/{pid}/test`；个人 key `/apikey/keys/{kid}/test`、`/test-raw`。
- `/local-ai/chat`、`/local-ai/learn`、`/local-ai/api`：外部 gateway 模型选择；`/ai/console` 的 Ollama 自选。
- 仅 API 的直发可指定 `providerId/model`：`/report/task/start`、`/report/generate`、`/report/weekly-text`、`/report/ppt/octop/report`、`/plan/ai-generate`、`/plan/ai`、`/mindmap/ai`。
- 嵌套：`ai_c4` 委派（读当前 run provider/model；不新增用户入口）。

**不选择但会自动选真模型（默认路径）**
- `/report/ppt/gen` → `/report/task/start`，默认 enabled（`_ai_write`）；`/report/board` 的 mindmap → `/mindmap/ai` 默认；board 的“AI 生成 PPT”UI 实际不调模型（ModelPicker 无效）。
- `/report/ai` local 留空 → `_ai_write` 默认；`/report/mindmap` 页 → `/mindmap/ai` 默认；`/ai/agent` 各运行。
- `/ai/settings` `def` → 可能停用；`/ai/chat` 的 `loadProviders` `isDefault‖first` → 可能停用。
- `local-ai` 其它运维：不调 LLM。

**不计为模型入口**
- 技能、专家、知识、记忆、MCP 工具页、审批、Artifacts、Runs 浏览、WebResearch 配置、`/report/prompt` 模板编辑、PPT 文档/模板/数据集 CRUD、截图下载、usage/logs、local-ai model/ops/keys/settings/usage/logs/overview/docs（除非执行 learn/chat/api 测试）。

---

## 11. 复现/证据阅读顺序（建议审查者照此核）

1. `docs/plans/2026-12-22-ai-prompt-visibility-and-configuration-plan.md` `12` L417-428、`0.4` L37-48、`0.5` L50-63、`7` L281-322、R1`2` L100-116、R3`3` L118-155。
2. 前端：`views/report/ai/index.vue:1029`（默认 local）→ `:893-903`（报告）→ `:856-865`（PPT）→ `:319-325`（周报）；`api/ppt.ts:143-147`；`views/report/ppt/ai-dialog.vue:142-177,295`；`views/report/ppt/gen/index.vue:173`。
3. 后端口径：`backend/app/api/v1/report.py:460-520`（`_ai_write` + fallback）→ `ai_task.py:469,682,1993`；`octop_ppt.py:570-653`（preview/runtime system）；`:1564-1610`、`:1612-1748`、`:1753`、`:1763`、`:1870`、`:1915-1946`、`:2061-2067`。
4. 选型/缓存：`backend/app/api/v1/ai.py:107-127,213-217,349-374,433-499`；`apikey.py:473-479,564-...`；`frontend/.../model-picker/cache.ts:5-13`；`model-picker/index.vue:72-82,111-122,161-172`；`provider-panel.vue:43`。
5. 计划/导图/平台：`plan.py:184-...`（`_pick_provider`＋`_upstream_chat`）、`plan.py:299-...`；`mindmap.py:124-...`；`ai_platform.py:941-1091,1349-1580,1651-1657,1682-1794`；`ai_scheduler.py:150-245,292-313`；`automation.py:462,522-681`。
6. 审批/runtime：`ai_agent.py:142-152,238-270`；`ai_runtime_gateway.py:50-97,105-190,318-427`；`ai_tools.py:1185-1224`；`ai_c4.py:386-420,423,555`。
7. local-ai：`local_ai.py:64-132`；`api/local-ai/index.ts:20,106-117`；`views/local-ai/chat/index.vue:161`，`learn/index.vue:392-411`，`api/index.vue:19-27`；`views/ai/console/index.vue:4,11-13,49-55`。

---

## 12. 建议的实现切片（仅基于本审计，不改本文代码）

- **切片 A（R1，先落）**：新增后端“可用 provider/model 目录”并把 `_pick_provider` 的显式 id→enabled 校验、`/models` 缓存与 `/test` 权限统一；`ModelPicker` 改读可用目录（普通 `ai.chat.view` 可用）；删除/绕过 localStorage 为权威逻辑（或加版本+服务端 `updatedAt`）；所有前端全量 `listProviders` 列表按 `enabled` 过滤并对失效 provider 明文报错（不要自动 fallback）；逐入口补 G1 回归。
- **切片 B（R3）**：报告/PPT/周报全部并入一个 runtime 入口，DB preview（messages+hash+TTL+owner+一次性）；`report/ai` local、`ppt/gen`、`PptAiDialog` local、旧 `task/start`/`generate`/`weekly-text`/`octop/report` 改迁移错误/410；修 octop ref fallback；补 G2 回归。
- **切片 C（扩展面）**：计划/导图/自动化接统一预确认或明确豁免；评测/团队/定时选模型走同意清单+预览，定时启停确认；补 G3 回归。
- **切片 D（豁免台账）**：`/local-ai/*`、`/ai/console` 明示豁免/改代理或统一网关；`/prompt`、Experts/Skills/全局 `system_prompt` 注册；补 G4/G5 回归。
