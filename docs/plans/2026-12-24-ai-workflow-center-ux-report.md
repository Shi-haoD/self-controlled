# AI 运行中心、报告执行与阅读体验返工验收（2026-12-24）

来源请求：用户 m36136。代码提交：`285ab9c7b55867b8c373733d4e2aab8fc964a2a0`（`feat(ai): simplify AI navigation and report reading workflow`，17 个文件）。本文件记录已实现内容、实机证据及仍未闭合的边界。

## 1. 用户要求的落地结果

### 1.1 AI 对话弹窗缩小，默认不再挤满半页

- `components/ai-assistant/AiAssistant.vue`：浮窗宽度从 920px 级收窄到 `min(720px, calc(100vw - 32px))`，高度 `min(620px, calc(100dvh - 72px))`，最大高度 `calc(100dvh - 40px)`；1440×900 实测 720×620，覆盖率从约 54% 降到约 34%。
- 浮窗默认收起 232px 历史侧栏，需要时点「历史」展开；`/ai/chat` 整页模式仍默认保留侧栏。≤760px 仍是全屏，属于手机端有意行为。
- 浮窗与 `/ai/chat` 仍共用同一个 Pinia 会话、消息和 SSE 状态；「全屏对话 / 返回运行中心」互通，没有另做一套聊天。

### 1.2 去掉重复入口，同时保留旧链接兼容

- `router/routes/modules/ai.ts`：菜单中隐藏「我的 Key」「服务商与用量」「技能包」重复项。`/ai/mykey`、`/ai/manage` 重定向到 `/ai/settings?tab=providers`；`/ai/skill` 重定向到 `/ai/agent?tab=skills&view=packages`。
- `router/routes/modules/report.ts`：汇报中心的旧「提示词管理」菜单隐藏，`/report/prompt` 重定向到 `/ai/agent?tab=prompts`。
- `router/routes/modules/system.ts`：旧 `/system/apikey` 页面重定向到 `/ai/settings?tab=providers`，不再展示两套 Key 管理。
- 旧页面组件文件未删除，仅作为历史兼容保留；侧栏实测不再出现「我的 Key」「服务商与用量」「提示词管理」「技能包」四个重复菜单项。

### 1.3 AI 运行中心：技能包并入技能，导航与总览更好用

- AI 运行中心顶层 tab 去掉独立「技能包」；「技能与专家 → 技能」内部用 `技能 / 技能包` 子视图。`?tab=packages` 旧深链仍打开技能包子视图；`?tab=skills&view=packages` 可直达。
- 总览头部改为任务导向说明，新增 5 个常用操作：开始 AI 对话、生成工作周报/月报、管理提示词、工具与 MCP 目录、模型与服务商。
- 「调用链路与当前状态」「实现与验收证据（开发者）」默认折叠，开发审计信息不再抢占主屏；状态卡、服务商、提示词分层和最近报告仍保留。

### 1.4 报告执行过程自动跟随

- `views/report/ai/index.vue`：给右栏唯一滚动容器加 `rightBodyRef`，监听滚动和新进展。距底 56px 内显示绿色「● 自动跟随」；用户向上滚后暂停，显示「跟随最新 ↓」和浮动「有新进展 · 回到最新 ↓」；回到底部或点击按钮恢复。切换历史任务不自动跟随，确认新任务重新跟随。
- 实机（周报 task `8b807bbe67fb`）：S1 422/422 → 后续 5510/5510 → … 最终 6634/6634，自动跟随保持 green。此前在另一份周报上验证过：人工上滚后按钮变为「跟随最新 ↓」并出现新进展浮钮，点击后恢复跟随。

### 1.5 报告阅读预览重做，并修复窄屏被配置列挤压

- 结果区改成阅读视图：文档标题 + 周期/字数/阅读时长/格式/AI 撰写元信息、左侧目录（h2/h3，当前标题高亮、点击滚动）、纸张式正文排版；工具栏保留格式切换、编辑正文、复制、下载 MD、保存 PPT、打印/导出 PDF。
- 用独立 `.report-layout / .report-settings-col / .report-main-col` 做响应式：≤1250 隐藏目录，≤900 上方设置/下方报告纵向堆叠。720×900 下 `.report-paper` 从修前的 242px 增到 646px；1024×768 为 486px；1440×900 为 698px + 184px 目录；三个宽度下 `document.documentElement.scrollHeight === innerHeight`，无页面横向溢出。
- 最终纸面样式在深色/浅色 token 下使用 Element CSS 变量；打印仍走既有打印函数。

### 1.6 实机验收发现的报告范围/数据缺陷（本轮一并修复）

1. `_build_digest` 原来无论选择周报、月报都按 `year-01-01 ~ year-12-31` 查询。预览仍是每周提示词，数据却变成全年 714 条。新增 `_digest_range(year, period)` 解析确认区间，表头、统计、BizDaily/BizLedger/BizPlan/BizIssue 与数据集调用统一按该区间；调用方传 `period`。
2. 预览错误地把 `user=None` 传给 `_build_digest`，数据集 `_scope(user)` 异常被静默跳过，导致 `daily_work` / `daily_by_project` 根本没有进入预览数据。现在预览传真实登录用户并带区间；普通用户只统计自己的 BizDaily，管理员看全量（台账等全局资料保持原设计）。
3. 顺手修掉同一块中的旧字段和口径问题：`BizPlan.result`、`BizIssue.status`、用真实工作记录判定替代 `not rest_hours`；去掉不适用于周报的 `总工时/12` 月均指标，改「有工时工作日 N 天」；数据集调用补 `year`。
4. 回归：新增 `backend/tests/test_report_digest_range.py`（3 条）及 helper 断言；最终真机周报预览 3769 字，包含 `daily_work`、`daily_by_project`，显示 11 条记录（工作记录 10）、28.0 小时、7 个项目、4 个有工时工作日；不再出现全年数据。

### 1.7 报告质量门的 3 位小数舍入误判

- 真机周报首轮 S4 报了 `不能追溯到冻结数据的数字：0.607`。原文是合法算式 `17.0 ÷ 28.0 ≈ 0.607，四舍五入到一位小数为 60.7%`。`_rounded_equal` 只允许 1 / 0.1 / 0.01 三种舍入精度，漏了 0.001 / 0.0001。
- `services/ai_report_workflow.py` 扩展可验证精度为 1 / 0.1 / 0.01 / 0.001 / 0.0001（只接受来源于冻结算式的推导数；仍需可复算，胡乱数字 0.608 仍拒绝）。新增 `test_numeric_traceability_accepts_three_decimal_rounded_ratio`。
- 已上线后点击原页「从失败阶段重试」：S4 → S5 → S6 归档完成，未重复消费 preview；最终 `done`、2131 字、4 个章节。

### 1.8 AI 学习课程继续增加

- 新增 `backend/app/services/ai_learning_practice.py`：`ai-workflow-practice`「把 AI 用在真实工作里：报告、知识库与自动化实战」6 节、57 分钟，含每节示例/练习/quiz。
- `ai_learning.py` 将课程版本升为 `2026-12-24.2`，COURSES 共 3 门 22 节（10 + 6 + 6；79 + 53 + 57 分钟）。学习中心下拉实测可读三门课程与各自时长；零基础课仍保留中英术语注释。
- 同步更新 `tests/test_ai_r9_learning.py` 对版本/课程数量/新课程首末节的断言。

## 2. 验证与部署

| 项 | 结果 |
|---|---|
| 最终后端全量 pytest | 286 passed, 1986 warnings, 317.20s；日志 `.tmp/r12_full_pytest_final_v3.log` |
| 舍入回归 | `tests/test_ai_report_workflow.py` 11 passed；新增 0.607/60.7% 接受、0.608 拒绝断言 |
| 报告范围/权限 | 新增 3 条回归 + 预览传参断言；定向与相邻测试 50 passed |
| Vue 类型检查 | 改动前已有 122 条基线错误；本次触及文件中没有新增错误 |
| 最终前端构建 | 771 files / 40,414,183 B；entry `index-index-x7JHMPkv.js` sha256 `3c169a7f06f6bd747aa060cd8f3b453723be8c37f27e4d92e09703d58f986cf1` |
| 最终前端资产 | `basic-FGeeBR9h.css`、`basic-IW987QS6.css`；后者被 bootstrap chunk 引用 |
| 前端部署 | `.sshtmp/frontend-ai-workflow-center-final.tgz` sha256 `0182eca0…1e898` → MANIFEST_MATCH → nginx reload → public entry/css 校验通过 |
| 后端部署 | `.sshtmp/backend-ai-workflow-center-final.tgz` sha256 `20b4f08d…af334`，备份 `ai-workflow-center-final-backend-20261224224716`；后端容器 docs=200，课程 3/22、区间 helper 已核实 |
| 舍入热修 | `backend-ai-report-rounding.tgz` sha256 `7a13853e…c396dba`；备份 `ai-report-rounding-backend-20261224233106`；`ROUNDING_FIX=True`、docs=200 |
| 浏览器 | 最终 build 带 `?_v=ai-report-final` 硬刷新；1440/1024/720 console 累计 Errors 0 / Warnings 0 |

### 实机证据

- 报告 task `8b807bbe67fb`（run #82 / conv #85 / trace `3a0392b5796f`）：区间 2026-12-21 ~ 2026-12-27，先因 0.607 误判失败，热修后原任务重试 S4–S6 成功；最终标题《研发周报（2026-12-21 ~ 2026-12-27）》，2131 字 4 章节，无全年日期串。
- 1440×900 报告阅读视图截图：`.browser-output/page-2026-12-24T15-45-03-417Z.png`（本地工作区）。其中文档宽 698、目录 184、右栏滚动容器 707 高，header/正文都可见。
- 1440×900 总览截图：`.browser-output/page-2026-12-24T15-50-07-936Z.png`。5 个快捷入口显示、两个开发者折叠区 `open=false`，页面无文档滚动。
- 路由：`?tab=packages` 与 `/ai/skill` 打开技能→技能包；`/ai/agent?tab=prompts` 提示词；`/ai/settings?tab=providers`、`/ai/manage`、`/ai/mykey`、`/system/apikey` 均落到唯一服务商/用量设置；`/report/prompt` 落到运行中心提示词。`?tab=skills` 技能表 24 行。
- 学习中心实机：`#/learn/ai?course=ai-zero-foundations&lesson=embedding-rag`，3 门课程选项（10 节 79 分钟 / 6 节 53 分钟 / 6 节 57 分钟）；1440×900 无页面滚动溢出。

## 3. 仍然存在的边界（不要当成已完成）

1. **AI Lab 真训练/在线推理尚未接通**：只有 `LOCAL_AI_LAB_TEST_TRAINER=1` 的受控测试训练器，网关默认可离线并只显示草稿/预设；真实本地推理网关、真实 LoRA 训练和在线推理还没有生产级闭环。
2. **Octop 上游新变更**只完成了对比审计（R10），高风险/尚未评估的新能力没有整体迁入 Self。
3. **上传 DOCX/PDF 报告模板**仍非真正套用（会在预览/结果给出未套用告警）；PPTX 模板走真实渲染。阅读器重做的是 Markdown 预览，Word/PDF 导出仍走既有渲染，不保证像素级同版面。
4. **报告质量只证明通过本次真实样本**：修复后同一任务重试成功，但长数据/其他报告类型仍可能有新的质量门边界；未宣称任何输入都零失败。
5. **学习中心新增的是课程内容**，交互仍为文本讲解 + 小测/示例，不包含自动运行的真实练习沙箱；AI Lab 与实际练习仍需要人工操作或后续实现。
6. 本轮没有新增浏览器自动化回归套件；浏览器验收为管理员账号手工实机 + 后端 pytest。大范围多用户权限/并发仍需要另外的在线压测。
