# 全项目 UI/UX 样式审查报告（2026-12-18）

> **状态（2026-12-18 修后补记）**：§1–§10 是**修复前基线快照**，保留作问题追踪，不代表当前线上状态。本轮已修复其中 6 个 P1 页面，并补全全局 Element Plus / MindElixir 主题桥接；最终线上复核、证据与剩余限制见 **§11**。P2 清单仍在后续排期。

- 审查角色：style-auditor（只读审查；未改业务代码、未部署、未提交）
- 基准：HEAD `c2a7082` + 当前未提交 worktree（本轮 AI 改动）
- 依据：`docs/plans/2026-12-18-ai-expert-doc-learning-style-plan.md` §6 审查要点、§8 验收要求
- 证据格式：仓库相对路径:行号（未逐个写 `C:/gitHub/self-controlled/` 前缀）

## 1. 摘要

- **路由覆盖**：14 个 router module 文件，其中 `demos`、`examples` 是模板页，不计业务。业务路由 **59 条 / 12 组**，全部列入 §3：AI 9、工作 8、项目 4、报告 8、学习 2、本地 AI 11、仪表盘 2、主机 1、自定义 6、系统 5、Vben 2、测试 1。含 5 条 hidden/hideInMenu（`/report/ppt/gen`、`/report/ppt/preview`、`/report/ppt/edit`、`/profile`、`/test/grid`）。另有 `/monitor` 纯 redirect 和 3 个无路由视图（`work/maintain`、`project/config`、`monitor/index`）不计入 59。
- **720×900 实测**：逐个导航覆盖 59 个路由定义（静态路由 + 6 次自定义 `:id` 跳转）。只有 2 页出现真正的断版：`/ai/settings` 为页面级横向溢出（内容 805px > 可视 710px），`/report/mindmap` 为内容被裁剪（导图 1852px 被 `overflow:hidden` 裁掉）。另有 20 页有“元素超出视口”，其中 18 页被表格 / Univer 的内部滚动容器吸收，**不算断版**。
- **静态扫描**：`views` 下 187 个 `.vue`，35 个含 hex 颜色；仅 6 个含 `@media`；2 个有 `focus-visible`；16 个含 `aria-*`；**0 个**含 `:rules=`。`<div @click>` 41 个，其中 40 个没有 role。`bg-white` 但全文件没有 `dark:bg-` 的：0 个。
- **严重级（按页面最高）**：P0 **0**；P1 **6** 页；P2 **29** 页；其余 24 页本次未单列问题。P1：`/ai/chat`、`/ai/settings`、`/report/mindmap`、`/learn/docs`、`/local-ai/learn`、`/local-ai/docs`。
- **最严重**：① 思维导图窄屏初始裁剪（无滚动、有「适应」按钮但未自动调用）；② AI 设置 720 全页横向滚动；③ 学习文档暗色下编辑器仍白底且 720 仅 320px 正文；④ local-ai 的 learn/docs 暗色仍为白底；⑤ AI 对话的操作仅 hover 可见、删除无确认。
- **Console**：整轮 182 条消息、32 个 error、0 warning；32 个 error 全是 local-ai gateway 接口 404（`/api/v1/local-ai/gateway/...`），无 AI 页面新错误。属于环境/数据限制，不是 UI 本次结论。
- **本轮改动初查**：线上是旧版（`/ai/agent` 只有 6 个 tab，实测 686px），源码已是 8 个 tab；新增 `ExpertsPanel.vue`、`ArtifactsPanel.vue` 以 token 为主，未见 P0/P1。`learn/docs` 本轮改动且含 P1。其余问题在基线 `c2a7082` 已存在（§9）。
- **分级**：P0 阻断/数据丢失；P1 关键流程明显受损（断版、暗色失效、易误删）；P2 一致性与打磨。

## 2. 审查范围、方法与限制

### 范围

- 读了 `frontend/playground/src/router/routes/modules/*.ts` 全部 14 个文件（dashboard、vben、demos、examples、system、custom、work、test、learn、report、local-ai、hosts、monitor、ai），与对应 59 个业务路由的 views；另有本轮新增的 `views/ai/agent/ExpertsPanel.vue`、`ArtifactsPanel.vue` 及 `components/ai-assistant/AiAssistant.vue` 的静态审阅。
- 专项：AI 页面（AiAssistant、views/ai/agent/*）、learning docs（`views/learn/docs`、`views/local-ai/docs`、`views/local-ai/learn`）。
- 不审：demos/examples 模板页、登录/错误页、组件库自身、后端。
- 静态扫描覆盖所有 views 文件；深读只聚焦有证据的片段，不是逐行通读。

### 方法

- 路由计数：解析 TS 路由树的叶节点 component；排除模板模块。页面表按路由逐条填。
- 浏览器 720×900：hash 导航，等待 1.0–1.3s，读 `documentElement.scrollWidth`、`innerWidth`、`clientWidth`、主滚动容器；枚举 `getBoundingClientRect().right > innerWidth` 的元素的 `overflow` 祖先，区分 inScroll / clipped。`clientWidth` 为 710 时是竖滚动条占 10px，比较用 clientWidth。
- 暗色：仅 `documentElement.classList.add('dark')` 后读 `getComputedStyle`（读后移除），不改用户设置；不产生写请求。
- 全量 console 收集与静态 grep（hex、@media、aria、focus-visible、:rules、div@click、z-index、dialog 宽度）。
- 只读：未提交表单、未发 AI 请求、未删改数据；浏览器里读过项目自带的只读列表（如 `/api/custom/screens?kind=screen`）。

### 限制

- **没有截图或像素级结论**；结论来自 DOM 量测、computed style 与源码行号，非截图判断。
- **未做 1440×900 全量量测**（§8 的 1440 验收仍需补）；未打开 dialog/drawer 实测，dialog 固定宽度为源码结论。
- 线上是旧部署：`/ai/agent` 线上 6 tab，源码 8 tab；新 tab / Experts / Artifacts 只做了源码审。部署后应重跑 720。
- 未用 axe / Lighthouse / 读屏器；未计算对比度比值，仅标记固定色风险。
- local-ai gateway 大量 404（32 个 console error）使这些页的数据加载态不可信；这是环境/接口缺失，不是 UI defect。
- “未发现”的页面为浅查 + 720 量测，不等于无缺陷。未执行 build/lint/test。

## 3. 按模块页面清单（59 条业务路由）

级别 = 本页最高严重级（P0 未发现；— = 720 无溢出且未单列问题）。每页一行；行号基于当前 worktree。

### 3.1 AI（9）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| AiChat | /ai/chat | 侧栏写死 w-56、无断点；改名/删除仅 hover 可见且是 span；删除无确认；复制/重发 hover-only；textarea 无 label | views/ai/chat/index.vue:386-389,400-415,218-226,540-553,562-568 | P1 | <=760 侧栏改抽屉；动作常显并改 button；ElMessageBox.confirm 删除；补 aria-label |
| AiAgentCenter | /ai/agent | 8 个 tab（源码，线上仍是旧 6 个）；tab 已 overflow-x:auto；表格走内部横滚；6 个面板 0 个 :rules，仅 toast 校验 | views/ai/agent/index.vue:88-101; agent.css:101-108,237; EvalPanel.vue:121-125 | P2 | 保留横滚并加可聚焦 tab；表单补 rules 与字段 aria-label |
| AiMyKey | /ai/mykey | 720 表格内部横滚，无页面溢出；两个 dialog 写死 680px/560px | views/ai/mykey/index.vue:366,433 | P2 | width 改 min(680px,96vw)，同 560 |
| AiSettings | /ai/settings | 720 文档 scrollWidth 805 > clientWidth 710；根 flex 的 overflow-y:auto 兜底出横滚；w-[420px] shrink-0；loading 未用；label 无 for；save 无 loading/try-catch | views/ai/settings/index.vue:8,56-74,100,103,183 | P1 | <=900 改单列；左栏 min-w-0；右栏 w-full；接 v-loading；label for/id |
| AiManage | /ai/manage | 720 实测无溢出；未发现需单列的问题（浅查） | — | — | — |
| AiConsole | /ai/console | 720 实测无溢出；未发现需单列的问题（浅查） | — | — | — |
| AiMcpServer | /ai/mcp | el-drawer size=620px 写死 | views/ai/mcp/index.vue:335 | P2 | size 改 min(620px,96vw) |
| AiSkillDocs | /ai/skill | 720 实测无溢出（浅查） | — | — | — |
| AiAutomation | /ai/automation | dialog 写死 660px/460px | views/ai/automation/index.vue:457,508 | P2 | width 改 min(px,96vw) |

### 3.2 工作（8）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| 工作台历 | /work/calendar | 3 个 div@click 无 role（全局 41 个 div@click 中 40 个无 role） | views/work/calendar/index.vue（3 处） | P2 | 改 button/加 role=tabindex/keydown |
| 日报 | /work/daily | Univer 工具栏 766>720，由 Univer 内部滚动吸收 | 720 probe | P2 | 保留，可在窄屏收工具栏 |
| 台账 | /work/ledger | Univer 同日报：工具栏 766>720，内部滚动吸收 | 720 probe | P2 | 同上 |
| 计划 | /work/plan | 表格 min-w-[1560px]，720 需横向滚动约 850px | views/work/plan/index.vue:407 | P2 | 收缩列/窄屏卡片化；固定首列 |
| 问题 | /work/issue | Univer 工具栏 766>720，内部滚动吸收 | 720 probe | P2 | 同上 |
| 学习 | /work/study | Univer 工具栏 776>720，内部滚动吸收 | 720 probe | P2 | 同上 |
| 工作配置 | /work/config | 状态徽章用 26 个 hex 内联色（bg/fg 固定），不随主题 token | views/work/config/index.vue:32-33,152-153 | P2 | 改用 --el-* / color-mix；暗色对比度复核 |
| 工作统计 | /work/stats | ECharts 系列色写死 hex，不随主题切换 | views/work/stats/index.vue:64-67 | P2 | 从 CSS 变量取色，暗色换色板 |

### 3.3 项目（4）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| 项目看板 | /project/board | dialog 写死 760px | views/project/board/index.vue:450 | P2 | 改 min(px,96vw) |
| 项目链接 | /project/links | 720 表格 1167px 走内部横滚；dialog 640px 写死 | views/project/links/index.vue:176; 720 probe | P2 | 固定列精简；dialog 改 min() |
| 项目信息 | /project/info | 720 表格 1609px，页内需大幅横滚；dialog 820px 写死 | views/project/info/index.vue:846; 720 probe | P2 | 缩减列或窄屏卡片；dialog min() |
| Bug 管理 | /project/bug | 状态颜色表用 hex 内联（bg/text/dot） | views/project/bug/index.vue:23-26 | P2 | 改 token/深色调整 |

### 3.4 报告（8）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| 报告看板 | /report/board | ECharts textStyle/axis 固定 #6B7280/#9CA3AF/#E5E7EB，暗色可能低对比 | views/report/board/index.vue:79,100,118,130 | P2 | 主题感知色板 |
| 思维导图 | /report/mindmap | 720 初始 .me-nodes 1852px 被 overflow:hidden 裁剪，无滚动；toCenter 不缩放；有「适应」按钮才可恢复 | views/report/mindmap/index.vue:100-117,226-228,347,397-406 | P1 | mount/Resize 后 scaleFit；或允许滚动；列表行改 button |
| PPT 工作台 | /report/ppt | 720 无溢出；未发现单列问题 | — | — | — |
| PPT 生成 | /report/ppt/gen | 720 无溢出；隐藏路由 | — | — | — |
| PPT 预览 | /report/ppt/preview | 720 无溢出；隐藏路由 | — | — | — |
| PPT 编辑 | /report/ppt/edit | 720 无溢出；隐藏路由 | — | — | — |
| AI 报告 | /report/ai | 导出 HTML 预览固定浅色（#0f172a 等）；属文档产物，可接受但暗色下突兀 | views/report/ai/index.vue:950-956 | P2 | 注明为文档预览；外框用主题 token |
| AI 提示词 | /report/prompt | 720 无溢出；未发现单列问题 | — | — | — |

### 3.5 学习（2）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| 项目概览 | /learn/overview | 720 无溢出；未发现单列问题 | — | — | — |
| 学习文档 | /learn/docs | 暗色下 md-editor 仍 rgb(255,255,255) 白底；未传 theme；三栏固定 128+240→正文 320px@720（实测）；标题 truncate 无 title；label 无 for | views/learn/docs/index.vue:226-243,257,274,298-303,327-333,391-396 | P1 | 传 :theme=dark 或跟随 useDark；<900 收侧栏；title 属性 |

### 3.6 本地 AI（11）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| 本地 AI 总览 | /local-ai/overview | 720 表格头部 853 由 el-table 内部横滚吸收 | 720 probe | P2 | 保留，可收列 |
| 本地 AI 对话 | /local-ai/chat | 720 无溢出；1 个 div@click 无 role（聚合项） | 720 probe | — | — |
| 本地 AI 密钥 | /local-ai/keys | 720 表格 1217px 内部横滚；dialog 760px 写死 | views/local-ai/keys/index.vue:291; 720 probe | P2 | dialog min(); 表列精简 |
| 本地 AI 用量 | /local-ai/usage | 720 无溢出 | — | — | — |
| 本地 AI 日志 | /local-ai/logs | 720 表格 997px 内部横滚 | 720 probe | P2 | 保留 |
| 本地 AI API | /local-ai/api | 720 无溢出 | — | — | — |
| 本地 AI 设置 | /local-ai/settings | 720 无溢出 | — | — | — |
| 本地 AI 模型 | /local-ai/model | 720 无溢出 | — | — | — |
| 本地 AI 运维 | /local-ai/ops | 720 无溢出 | — | — | — |
| AI 学习路线 | /local-ai/learn | 暗色下 .learnnav/.wkcard 仍背景 #fff（运行时计算值 rgb(255,255,255)）；无 dark 覆盖；@media 900 存在 | views/local-ai/learn/index.vue:1041,1069,1101 | P1 | CSS 颜色改 var(--el-bg-color) 等并测暗色 |
| AI 文档 | /local-ai/docs | 暗色下 .docs-main/.docs-toc 仍 #fff 白底（运行时已确认）；无 dark 覆盖；@media 900 隐藏侧栏 | views/local-ai/docs/index.vue:489-496,519-521,528-529 | P1 | 同上，改 token |

### 3.7 仪表盘（2）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| 数据分析 | /analytics | ECharts textStyle 固定 #6B7280 等、axis #E5E7EB；暗色可能低对比 | views/dashboard/analytics/index.vue:181-210 | P2 | 主题感知色板 |
| 工作台 | /workspace | 720 无溢出；未发现单列问题 | — | — | — |

### 3.8 主机（1）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| 主机监控 | /hosts | 正向样例：大量使用 --el-* token + :global(html.dark)，@media 1279/900/640，aria 完善；720 无溢出 | views/hosts/index.vue:1095-1116,1973-1994 | — | 保持；可作为其他页改装范本 |

### 3.9 自定义（6）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| 数据源连接 | /custom/conn | dialog 写死 720px/780px；2 个 div@click 无 role | views/custom/conn/index.vue:656,741 | P2 | dialog 改 min(…,96vw)；click 改 button |
| 大屏列表 | /custom/screen | 720 无溢出；未发现单列问题 | — | — | — |
| 报表列表 | /custom/report | 720 无溢出；未发现单列问题 | — | — | — |
| 大屏编辑 | /custom/screen/edit/:id | 编辑器 72KB、64 hex（画布主题有意）；6 个 div@click 无 role；无 @media；720 无溢出但桌面工作台密度高 | views/custom/screen/editor.vue（6 处 @click） | P2 | 关键点击区改 button；补提示/键盘 |
| 报表编辑 | /custom/report/edit/:id | 报表编辑工作台；720 无溢出；依赖鼠标拖拽无键盘替代（未深查） | views/custom/report/editor.vue | P2 | 补键盘/ARIA 说明；窄屏提示用桌面 |
| 数据视图 | /custom/view/:id | 多处 11px 小字；720 表格 734px 内部横滚 | views/custom/view/index.vue:301,346,381,401; 720 probe | P2 | 正文至少 12px |

### 3.10 系统（5）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| 用户管理 | /system/user | 720 表头 1054px 由 vxe 内部横滚吸收；无页面溢出 | 720 probe | — | — |
| 角色管理 | /system/role | 720 表头 1101px 内部横滚；2 个 div@click 无 role | 720 probe | P2 | click 改 button |
| 部门管理 | /system/dept | 720 表头 994px 内部横滚 | 720 probe | — | — |
| 菜单管理 | /system/menu | 720 无溢出；未发现单列问题 | — | — | — |
| API Key 管理 | /system/apikey | 720 el-table 头部 961px 内部横滚 | 720 probe | P2 | 保留 |

### 3.11 Vben（2）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| 关于 | /about | 720 无溢出；Vben 上游页面未深查 | — | — | — |
| 个人中心 | /profile | 720 无溢出；隐藏路由；Vben 上游页面未深查 | — | — | — |

### 3.12 测试（1）

| 页面 | 路径 | 发现 | 证据 | 级 | 建议 |
|---|---|---|---|---|---|
| Univer 测试 | /test/grid | 隐藏测试路由仍在生产路由表；Univer 工具栏 764>720 内部滚动 | router/routes/modules/test.ts; 720 probe | P2 | 生产环境移除或禁用该测试页 |

## 4. Top 10 优先修复清单

| # | 级 | 修复项 | 为什么 | 可执行改法 |
|---|---|---|---|---|
| 1 | P1 | `/report/mindmap` 初始自动适应 | 720 时 `.map-canvas` 460px、`.me-nodes` 1852px，被 `overflow:hidden` 裁掉；`toCenter()` 只平移，实测 transform matrix(1,0,0,1,-650.5,0.5)；只能手点「适应」 | `views/report/mindmap/index.vue:100-117` 后调用 `scaleFit()`；加 `ResizeObserver` 再 fit；或允许容器横滚（:397-406）。顺带把 :322-332 行点击区改 button |
| 2 | P1 | `/ai/settings` 窄屏单列 | 720 时 document scrollWidth 805 > clientWidth 710；`w-[420px] shrink-0` 撑出，根 `overflow-y:auto` 令整页横向可滚 | `views/ai/settings/index.vue:8,56-74`：`@media (max-width:900px)` 改一列，左栏 `w-full`、`min-w-0`；并补 `v-loading` / 保存 `try/catch` |
| 3 | P1 | `/learn/docs` 暗色 + 三栏收缩 | 暗色下 md-editor bg `rgb(255,255,255)`（未传 theme）；720 实测列宽 [128,240,320]，正文只剩 320px | `views/learn/docs/index.vue:391-396` 传 `:theme`（md-editor-v3 `theme: 'light'\|'dark'`，d.ts:908）；:257,274 窄屏折叠；:303 加 title |
| 4 | P1 | local-ai learn/docs 暗色 token | 两个文件固定 `#fff`；html.dark 下实测 `.learnnav` / `.docs-main` 仍 rgb(255,255,255) | `views/local-ai/learn/index.vue:1041,1069`、`views/local-ai/docs/index.vue:496,519-521` 改 `var(--el-bg-color)` 等 token 或 `:global(html.dark)` 覆盖 |
| 5 | P1 | `/ai/chat` 可发现性/防误删 | 改/删等 span 仅 `group-hover:flex`（触屏不可见、键盘不可达）；删除无确认；侧栏 w-56 固定 | `views/ai/chat/index.vue:410,543` 改常显 `<button aria-label>`；:218-226 删除加 `ElMessageBox.confirm`；:386-389 <760 折叠侧栏 |
| 6 | P2 | 全局表单校验与错误态 | 187 个 view 无一个 `:rules=`，仅 toast（如 `views/ai/agent/EvalPanel.vue:121-125`）；保存无 loading 护栏 | 用 `el-form :model :rules` + `formRef.validate()`，提交 loading、失败 catch、错误文本与 `aria-describedby` 绑定 |
| 7 | P2 | 可点击 div 键盘化 | 41 个 `div @click` 中 40 个无 role/keydown；最高 `views/custom/screen/editor.vue` 6 个、`views/work/calendar/index.vue` 3 个、`views/report/ai/index.vue` 3 个 | 改 `<button type="button">`；无法换标签则 `role=button tabindex=0` + Enter/Space + focus 样式 |
| 8 | P2 | 固定宽 dialog | 多个弹层写死 px，窄屏可能溢出 | `ai/mcp:335`(620)、`ai/mykey:366,433`(680/560)、`project/board:450`(760)、`project/links:176`(640)、`custom/conn:656,741`(720/780)、`project/info:846`(820)、`local-ai/keys:291`(760)、`ai/automation:457,508`(660/460)；改 `min(Npx,96vw)`（新 agent 面板已这样写） |
| 9 | P2 | ECharts 硬编码色板 | `report/board:79,100,118,130`、`dashboard/analytics:181-210`、`work/stats:64-67` 固定灰/蓝，暗色下可能低对比 | `getComputedStyle` 取 `--el-text-color-*`，主题切换后 `setOption`；或 ECharts 自定义 theme |
| 10 | P2 | 宽表与小字 | `work/plan:407` 1560px、`project/info` 1609px、`project/links` 1167px、`local-ai/keys` 1217px；`custom/view:301,346,381,401` 11px | 表格内部横滚可保留；固定首列、隐藏次要列、<900 卡片化/列选择；正文小字 >=12px |

其余也值得排期：全局 `z-index:4000 !important`（§8）；`learn/docs` 的 label 无 for；`ArtifactsPanel.vue:185` 的 `el-pagination small` 是 Element Plus deprecated 属性；`/test/grid` 隐藏测试路由仍在生产路由表；`/report/ai` 文档预览固定浅色（属导出文档，可不改）。

## 5. 暗色专项

运行时确认（临时给 `html` 加 `.dark`，读 computed style）：

| 页面 | 证据 | 结论 |
|---|---|---|
| `/learn/docs` | `.md-editor` bg rgb(255,255,255)、preview text rgb(31,35,40)；`views/learn/docs/index.vue:391-396` 未传 theme | 暗色仍白底编辑器；md-editor-v3 的 CSS 只认 `[data-theme=dark]`，`theme` 类型只有 light/dark（node_modules d.ts:908） |
| `/local-ai/learn` | `.learnnav` bg rgb(255,255,255)，`.learnitem` #2b6cf6 on #eef4ff / #4e5969；`views/local-ai/learn/index.vue:1041,1069` | 暗色下白底（字仍可读），无 html.dark 覆写 |
| `/local-ai/docs` | `.docs-main` bg rgb(255,255,255)、color rgb(29,33,41)；`views/local-ai/docs/index.vue:489-496,519-521,528-529` | 暗色下白底；warning 底 #fff8f2/#fff5f5 也固定 |

静态风险（未算对比度 ratio，只按硬编码判断）：

- ECharts 色：`views/report/board/index.vue:79,100,118,130`（#3B82F6/#F59E0B/#60A5FA/#6B7280/#2563EB）、`views/dashboard/analytics/index.vue:181,188,208,210`（#6B7280/#9CA3AF/#E5E7EB）、`views/work/stats/index.vue:64-67`。
- 徽章/状态映射：`views/work/config/index.vue:32-33,152-153`（26 个 hex）、`views/project/bug/index.vue:23-26`（bg/text/dot）。建议用 `--el-*` 或 `color-mix()`，暗色重新给对比度。
- `views/report/ai/index.vue:950-956` 的 HTML 预览固定浅色（#0f172a 等）属导出文档产物，可接受，别当 bug；`views/custom/screen/editor.vue:267-270` 的深色画布 schema 是有意的。

正向：全 views 没有“有 bg-white 却没有任何 dark:bg-”的文件；`views/hosts/index.vue:1095-1116` 使用 `var(--el-*)` + `:global(html.dark)`，并配 `@media 1279/900/640`（:1973-1994），可作为其他页改造样例。

## 6. 响应式专项

- 720×900 全量结果：59 条路由中只有 2 页出现真实断版（下列 2 页）；没有其他 document 级横向滚动。共 20 条探到元素 right>720，余下 18 条由表格/Univer 内部 `overflow:auto` 吸收。
- **真页面溢出 1 — `/ai/settings`**：`views/ai/settings/index.vue:8` 根 `flex h-full gap-3 overflow-y-auto p-3`（overflow-y:auto 使 x 也 auto）内含 `w-[420px] shrink-0`（:56-74）；720 时 `scrollWidth 805`、`clientWidth 710`，标题/textarea 等 7 个元素 right>720。修：≤900 换列 + `min-w-0`。
- **真裁剪 2 — `/report/mindmap`**：`.map-container` overflow hidden，`clientWidth 460`、`scrollWidth 1202`、`.me-nodes` 宽 1852、right 1442.5，49 个超界元素 0 个可滚；`toCenter()` 仅 transform 平移。修：`scaleFit()` + ResizeObserver。
- **内部横滚（可接受，不算断版）**：`/work/plan` 表 1560、`/project/info` 1609、`/project/links` 1167、`/local-ai/keys` 1217、`/system/role` 1101、`/system/user` 1054、`/local-ai/logs` 997、`/system/apikey` 961、`/ai/mykey` 961、`/ai/agent` 1000、`/local-ai/overview` 853、`/custom/view/1` 734、`/system/dept` 994；`/work/daily`,`ledger`,`issue`,`study`,`/test/grid` 的 Univer 工具栏 764–776 也由内部窗格消化。
- 断点覆盖极低：187 个 view 仅 6 个含 `@media`。`views/learn/docs/index.vue` 整个文件无 @media，720 实测 [128,240,320] 三栏、正文 320px（无横溢但很窄）；`views/local-ai/learn`:1101 与 `views/local-ai/docs`:528-529 有 900 断点，不能因为暗色问题把它们一起说成没有断点。
- 固定宽 dialog 清单见 Top 8；未打开实测。
- 1440×900 未全量量测；§8 要求的 1440 验收不能据本报告打勾。

## 7. 可访问性专项

- 可见 focus：全 views 仅 2 个文件有 focus-visible（含 `views/ai/agent/agent.css:134` 的 .aia-tab）；多数可点元素无 focus 样式。
- 可点击 div：41 个 `<div @click>` 中 40 个无 role；Top 3：`views/custom/screen/editor.vue` 6、`views/work/calendar/index.vue` 3、`views/report/ai/index.vue` 3；另有 `system/role` 2、`custom/conn` 2、`custom/screen/widget-renderer` 2、`report/ppt` 2。全部应改 button 或补 role/tabindex/键盘。
- Tabs：`views/ai/agent/index.vue:88-101` 已有 role=tab / aria-selected / aria-label，但无 id、`aria-controls`、`tabpanel` 对应；8 个 panel（:104-152）建议补齐，并加左右箭头键盘。
- 表单标签：`views/learn/docs/index.vue:365-387` 的 label 无 for；`views/ai/settings/index.vue` 的 label/输入无 for 关联；`views/ai/chat/index.vue:562-568` textarea 无 label。
- 交互可见性/点击区：`views/ai/chat/index.vue:410,543` `hidden group-hover:flex` 在触屏不可发现；`views/custom/view/index.vue:301,346,381,401` 用 11px 小字；建议 >=12px、点击区 >=24px。
- 对比度未量化：本报告不声称任何具体对比度数值；只标记了固定 #6B7280/#9CA3AF 等暗色风险。
- 正向：`views/hosts/index.vue` 有 13 处 aria；`views/ai/agent/index.vue` 的 tab 有 aria-selected 和 focus-visible；本轮新增的 Experts/Artifacts 面板有 section aria-label、v-loading、空态（`ExpertsPanel.vue:70,88-92`；`ArtifactsPanel.vue:107,133,168-173`）。

## 8. 操作逻辑、状态与其他横切问题

- **表单验证**：全 views 0 处 `:rules=`；AI agent 面板（如 `views/ai/agent/EvalPanel.vue:121-125`）只靠 toast；`views/ai/settings/index.vue:100-103,183` 保存无 loading、无 catch。建议 el-form rules + 提交态 + 错误态。
- **误点击/无反馈**：`views/ai/chat/index.vue:218-226` 删除无二次确认；:410/:543 hover-only 操作（触屏不可见）；本轮新面板已有 loading/disabled/空态，可作为模板。
- **全局 z-index !important**：`components/crud-page/index.vue:2854` 在未 scoped 的 `<style>` 里把所有 `.el-date-picker__popper, .el-picker__popper, .el-popper.is-pure` 设成 `z-index:4000 !important`（注释 2850 说为了盖住 Univer 画布）。这会让 popper 压过 modal/drawer 的层级；应只对目标日期选择器用 `popper-class` 局部处理，或提升 Univer 的容器而不是全局所有 popper。
- **截断**：`views/learn/docs/index.vue:303` h1 truncate 无 title；可补 `title` 或允许换行。
- **状态**：全量 console 的 32 个 404 均来自 local-ai gateway（例如 `/api/v1/local-ai/gateway/admin/api/usage`、`/api/v1/local-ai/gateway/ops-api/sysinfo`），页面数据空态不可信；不是样式 bug。
- **无系统级 404 检查**：除 console 之外未做链接巡检。

## 9. 既有非本轮造成 / 本轮改动范围

判定：`git status` 相对 HEAD `c2a7082`（上一提交 `1fc589c`）。本轮改动的 frontend 文件：`api/ai/index.ts`、`api/ai/platform.ts`、`components/ai-assistant/AiAssistant.vue`、`views/ai/agent/RunsPanel.vue`、`agent.css`、`agent/index.vue`、`utils.ts`、`views/learn/docs/index.vue`；untracked 新增 `views/ai/agent/ArtifactsPanel.vue`、`ExpertsPanel.vue`，另加 plan 与 docs/learning（后端文件略）。

- **本轮范围**：`/learn/docs` 本轮被改，该页 P1（md-editor 暗色、三栏挤压）需优先回归 — 不能只归因于既有基线；`AiAssistant.vue`、`agent.css`、`ai/agent/index.vue`、`RunsPanel.vue`、新增两面板经源码审阅未见 P0/P1。
- **既有非本轮**：除 learn/docs 之外的全部 P1（`/ai/chat`、`/ai/settings`、`/report/mindmap`、`/local-ai/learn`、`/local-ai/docs`）以及所有 P2（含各页固定宽 dialog、硬编码图表色、40 个 div@click、全局 z-index 4000）都在 `c2a7082` 基线已有。
- **本轮新增代码的残留 P2**：`ArtifactsPanel.vue:185` 用了已弃用 `el-pagination ... small` 属性；AI agent 的 8 tab 无 aria-controls/tabpanel（`agent/index.vue:88-101`）。
- **未在浏览器验证本轮新页**：线上仍是 tab 数 6 的旧版，所以新 8 tab、ExpertsPanel、ArtifactsPanel 仅源码结论；部署后请按 §8 复测 720/1440 与暗色。

## 10. 与计划 §8 验收的关系（修复前基线；修后结论见 §11）

- 全项目审计表已落盘：本文件 §3（59 条）。
- 1440×900 与 720×900 无 body/抽屉溢出：720 测了（59 路由），有 2 个 P1 未过；1440 未量测、drawer 未开弹层实测。
- light/dark token 正确：未通过 — learn/docs、local-ai learn/docs 有运行时白底；图表/徽章固定色有风险。
- console 0 新错误：AI 页无新错误；local-ai gateway 全部 32 个 404 为旧环境问题，不能算本次回归。

— 报告完 —

## 11. 修后复核（2026-12-18，最终线上入口 `index-index-DGkSAkf2.js`）

> 这一节才是修后结论。§1–§10 的「未通过 / 未量测」是改造前的历史记录，不要当作当前状态。

- **根因与全局修复**：`frontend/playground/src/app.vue` 原来只调用 `useAntdDesignTokens()`，没有调用 Vben 已有的 `useElementPlusDesignTokens()`；即使真实暗色已设置 `html.dark`，根上 `--el-bg-color` 仍是 `#fff`。本轮在 app.vue 补上官方 hook（创建 `style#__vben_design_styles__`），所有 Element Plus 控件随主题切换；`/report/mindmap` 再使用 MindElixir 自带 `DARK_THEME` / `THEME`，并由 `watch(isDark)` 实时切换。全局 hook 不引入新依赖。
- **P1 关闭范围**：`/ai/chat`（窄屏侧栏、删除确认、动作可见性和键盘可达）、`/ai/settings`（≤900 单列、无页面级横溢、loading/错误处理）、`/report/mindmap`（初始 scale-fit + resize + 缩放下限）、`/learn/docs`（md-editor 真实 theme、窄屏列收缩）、`/local-ai/learn`、`/local-ai/docs`（颜色改主题 token 并测 dark）。原审计的 P2（剩余硬编码图表色、固定宽弹层、可点击 div、全局 popper z-index、表单 rules 等）没有宣称全部做完，保留为后续排期。
- **最终暗色核对（1440×900 与 720×900）**：七个重点页 `/ai/agent?tab=experts`、`/ai/chat`、`/ai/settings`、`/report/mindmap`、`/learn/docs`、`/local-ai/learn`、`/local-ai/docs` 全部 `mainBg = rgb(20,22,26)`；可见元素中没有纯白背景（RGB 三通道 ≥245 的数量 0，修前分别为 0/2/0/14/5/0/0）；`document.scrollWidth == clientWidth`（有滚动条时 710≤720，其余 720/1440），无文档级横向溢出。`--el-bg-color = rgb(28,30,35)`、`--el-fill-color-blank = rgb(28,30,35)`、`--el-text-color-primary = rgb(242,242,242)`；mindmap 的 `window.__mm.theme.name === "Dark"`，容器 `--bgcolor #252526`，节点白底数量 0（修前 12–13）。
- **light 仍正常**：切回 light 后 `html.dark` 移除、`--el-bg-color = rgb(255,255,255)`，mindmap 主题为 `Latte`（背景 `rgb(246,246,246)`，节点白底恢复）；720×900 七个重点页 `mainBg = rgb(241,243,246)` 且无页面横溢。实测切换按钮 dark→light→dark 时 `mindTheme` 为 `Dark → Latte → Dark`、`--el-bg-color` 同步变化；1440 light 下八个运行中心 tab（运行记录/评测集/技能/专家/知识库/文档/团队/审批与定时）均可选择、`scrollWidth = clientWidth = 1440`。
- **最终入口与 Console**：公网硬加载确认模块脚本为 `http://self.liushihao.top/jse/index-index-DGkSAkf2.js`（206,975 B，SHA-256 `7a0c761efae1c935d04acd3229ef58c6fc5bdbd44c37928e266ae7ac7f6787a5`），与本地 dist 一致；以上完整 sweep 结束及最终停在小办专家页时浏览器 console 均 **0 messages / 0 errors / 0 warnings**。最终浏览器停在 1440×900、light、`#/ai/agent?tab=experts`，小办专家卡片可见。
- **限制（未夸大为已验证）**：全项目 59 路由的修前审计（§3）没有在修后重新全量走一遍；修后只做了上述七页两尺寸 + 八 tab + 主题切换的运行时复核。背景白色计数是 DOM/computed-style 量测，并非像素截图或对比度比例计算（报告 §2 的截图限制仍成立）。修复没有新增外部依赖、没改后端 schema；后端 67 tests passed 见指定计划 §11。

— §11 修后复核完 —
