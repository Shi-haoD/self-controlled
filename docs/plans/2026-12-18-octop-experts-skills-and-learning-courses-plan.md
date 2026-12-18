# Self Controlled：Octop 专家/技能包导入与 AI 开源课程化

日期：2026-12-18　状态：已实现并上线　基线：`08edaf5`（小办专家、文档产物、第一版学习中心已上线）；实施提交：`587f5c1`

## 1. 用户目标与差距

用户指出现在的专家功能仍明显弱于 Octop，而且上次只做了 Self 原生改写，没有把 Octop 的 skills 真正导入；同时学习中心的两个 AI 开源项目应变成与「前端 / 后端 / 大数据 / AI」同级的一级目录，每个目录内分章节，从零讲清底层逻辑、运行时中间件、AI 调用逻辑和文件存储规则。

上一轮仅有一条 Self 内置专家 `office-automation` 和 4 条 Self 内置技能，小办只有 1 个通用文档工作流；live Octop 导出却有 3 个专家包、20 个 SKILL.md。仅有两篇总览文章，没有章节结构，也没有讲够运行时和源码细节。本轮正面补这两个差距。

## 2. 事实基线与导入来源

- 合规只读取 `live Octop /data/.octop/expert_market` 导出（不读取 `config.json`、令牌、session、SQLite 等敏感文件）；导出在工作区 `.tmp/octop-market-20261218/expert_market`，不入库、不提交。
- 3 个专家：`office-automation`（小办·办公自动化）、`academic-statistical-analysis`（统计分析专家）、`finance-investment-research`（投研报告专家）。每个有 manifest、SOUL/IDENTITY/USER、6 条 quick prompts 和配套 skills。
- 20 个技能：office 的 docx/xlsx/pptx/pdf/file_reader/news；academic 的 academic-statistical-analysis/biostatistics/data-analysis-workflow/data-analyst-cn/mathgraphs/r-stats/statistics-2；finance 的 ai-stock-analyst/finance-investment-research/finance-research-report/industry-research-analyst/investlog-ai/stock-research-engine/valuation-analysis。
- 关键约束：Self 没有这些技能的原始运行时（Python/R 脚本、文件系统读取、浏览器/联网、AkShare、第三方 MCP、付费 A2M 服务）。Self 有 Native 工具：知识库检索、业务只读查询、文档生成（md/docx/xlsx/pptx/pdf）。移植时应移植**专家人设、技能知识、工作流和诚实的能力边界**，不能把无法执行的脚本提示原封不动塞给模型，更不能让模型假装跑过脚本或查过实时行情。
- 学习源码：Octop `octop-src`（MIT；commit 5a4e4719），DeerFlow `deer-flow-source`（MIT；2.3.0-dev，无 .git 的本地快照）。原有两篇总览保留做「导读」，新增分章课程；不冒充线上部署证明。

## 3. 方案

### 3.1 三专家与 20 个技能真入库

新增静态目录模块 `backend/app/services/ai_octop_catalog.py`，保存从 live manifest 与 SKILL.md 提取的源数据、源哈希、来源、适配说明和原生改写后的指令；不新增运行时依赖/脚本执行入口，不改变工具白名单和用户权限求交。

`ensure_builtin_experts` 和 `ensure_builtins` 改为幂等 seed 全部 3 专家、3 个默认工作流加导入技能（原有 4 个内置技能保留）。新技能使用 `octop_` 命名空间和 `builtin=true`、固定 code，管理员可禁用/编辑；`ensure_builtins` 只在缺失时创建新导入技能，不把管理员已禁用的技能每次启动又打开。数据库旧表新增列不做（`create_all` 不 ALTER）；来源和可用性由静态目录在 API 输出时合并。

技能分三档，必须准确显示：

- **ready / 原生适配**：原技能方法可在 Self 内用已有只读工具和 `generate_document` 完成，输出文档产物；例如 Word / Excel / PPT / PDF 写作规范、投研框架、估值框架。
- **guidance / 方法指导**：可提供分析设计、方法选择、模板、结果解读和报告框架，明确不能在本会话执行 R/Python 计算或访问实时数据；例如统计分析工作流、数据分析方法、行业研究。
- **unavailable / 需外部运行时，默认停用**：file_reader、news、r-stats、biostatistics、mathgraphs、statistics-2、ai-stock-analyst、investlog-ai 等。仍导入目录与能力说明供查看，但 `enabled=false`，不出现在悬浮助手可选技能里，也不能被当作可用工具。

API 新元数据（不落库）：`origin='octop'`、`sourceSlug`、`sourceVersion`、`sourceLicense`、`sourceHash`、`adapter` (`ready`/`guidance`/`unavailable`)、`availabilityLabel`、`limitations`。`GET /ai/skills` 和 `GET /ai/experts` 返回它们；专家返回 `skills` 数组（含默认技能和配套技能，含 enabled 与适配档），`color`、`iconName` 来自 manifest。专家指令和 quick prompts 做 Self 原生改写：无实时数据则要求用户粘贴数据，无脚本执行则只给方法/代码建议并标明未执行。

每个专家默认技能：office 保留 `builtin_office_documents`；academic 用 `octop_academic_statistical_analysis`（方法工作流）；finance 用 `octop_finance_investment_research`（投研工作流）。默认技能 enabled，allowed_tools 仍只含当前技能所需只读集合，最终与 `agent_tool_names` 及调用时权限求交。

### 3.2 前端专家 / 技能体验

- 专家页每张专家卡展示其完整配套技能（名称、适配标签、默认、停用原因），不再只有一张简介卡；显示原生适配和未启用数量，以及来源/限制。
- 技能页显示导入来源、适配档和限制，停用技能可查看不可选；已有的增删改/版本功能保留。
- AiAssistant 选择专家时显示并采用该专家的默认技能；技能下拉在已选专家时优先展示该专家配套 enabled 技能，切换专家不会默默沿用不相关技能。专家工作流仍强制 agent 模式，不绕过工具权限。
- 保持现有主题 token、响应式、FAB 层级、审批、引用、步骤、停止等交互不变，不引入新依赖。

### 3.3 学习中心：两个一级目录、分章课程

分类与「AI / 前端 / 后端」同级，命名为 `Octop` 和 `DeerFlow`，不再叫「AI 开源项目学习」；原两篇总览迁入各自目录作为导读，保留内容。每项目新增 8 章独立 Markdown（合计 9 篇/项目），每章 4000+ 汉字正文（代码块、表格、Mermaid 图不计），统一结构：本章目标/前置知识 → 全局位置 → 源码走走读与关键函数/调用关系 → 运行机制 → 边界与常见误区 → 自测题 → 资料来源（真实相对路径+行号）。

Octop 章节：①全局架构与代码地图；②WebSocket→GlobalProcessor→Session/Agent 请求链路；③专家包、技能发现与选择注入；④AgentHarness 循环、LangGraph 状态、工具与流投影；⑤运行时中间件：审批、压缩、上下文、记忆、子智能体；⑥模型调用与供应商适配；⑦文件存储/工作区/沙箱/持久化规则；⑧安全、可观测性与二次开发实验。

DeerFlow 章节：①全局架构与代码地图；②Run 生命周期/RunManager/worker/持久化；③Lead Agent 与中间件链；④子智能体与技能；⑤压缩、摘要、run events 与 SSE；⑥模型调用链与工具绑定；⑦沙箱/文件系统/线程状态；⑧多租户安全、可观测性与二次开发。

内容须来自已读源码，不能编造行号或 API；引用原 manifest 的 sources。文件保存在 `docs/learning/octop-course/*.md`、`docs/learning/deerflow-course/*.md` 并各带 manifest（来源、许可证、章节顺序、摘要）。原有 `docs/learning/ai-open-source/*` 保留为导读源（状态注明 legacy 总览），由 seed 脚本迁到新分类。

`scripts/seed_ai_course_docs.py`：admin API 幂等 upsert，doc_url 用 `sc-course://octop/00`… 稳定键；更新旧总览类别/顺序，不重复创建；支持 `--apply` 或明确动作，输出新增/更新数。`scripts/seed_ai_learning_docs.py` 仍可读兼容。

前端 `views/learn/docs/index.vue`：categories 加入 Octop/DeerFlow；课程分类下按 sort_order 展示 9 章，显示第 N 章/共 9 章、上一篇/下一篇、当前位置、阅读目录（保留 MdPreview/MdCatalog）、切换章节滚动到顶部，长内容不破 720px；旧「AI 开源项目学习」分类在前端隐藏（旧数据已迁移）。空课程时有明确提示。

## 4. 验收矩阵

- [x] 后端：3 专家、至少 20 个导入技能入库（应 = 原有4+20 共24内置）；默认技能/配套技能映射不丢；disabled 的原生不假可用。
- [x] 新 API 元数据：origin/adapter/limitations 正确；专家接口不泄露 instructions；既有权限/工具交集不回归。
- [x] SQLite 自动化测试：seed 幂等、技能计数与档位、专家默认与 skills、disabled 技能不会出现在可启用；导入技能仍不会绕过工具 allowlist；前端 typecheck（过滤已有错误）与构建不破。
- [x] 真实上线：admin API 看到 3 专家与 24 技能；悬浮助手中 academic / finance 真模型 smoke（如路径允许）或可复现 SSE 探针不产生假工具调用；选择专家默认技能生效。
- [x] 学习中心：两一级目录，各 9 篇按序章，内容 no placeholder；前后端同尺寸 1440×900/720×900 正常，主题 light/dark 正常，console 0 error；课程切换/目录/上下章验证。
- [x] 清理验收数据；最终 tests、diff --check；文档、提交、推 origin main；线上服务健康。

## 5. 不做 / 诚实边界

- 不执行 Octop skill 的原 Python/R 脚本，不访问本机任意文件，不联网查行情，不接入付费 A2M 或第三方 MCP，不把 Octop JWT 或密钥引入 Self。
- 原技能里的脚本/模板/许可证说明属于来源记录。没有自行审计专业内容许可，不将付费/来源受限素材重新发布；本仓库只保留必要的原生改写指令，来源 manifest 字段与限制可追溯。
- 不删除旧总览内容、不破坏已有用户会话/知识库；本轮只迁移学习中心两篇 docs 并新增章节。
- 不新增向量检索、多 Agent 自动编排、附件二进制解析等更后阶段能力。

## 6. 实施记录（2026-12-18）

### 交付内容

- 静态导入目录：新增 `backend/app/services/ai_octop_catalog.py`，固化 3 个专家、20 个导入技能及其原生改写指令、限制、来源哈希与三档可用性；未执行任何 Octop 脚本，未引入 JWT、密钥或付费服务。
- 后端：`ai_experts.py`、`ai_platform.py`、`ai.py` 合并导入元数据并返回专家配套技能；24 个内置技能中 16 个启用、4 个 ready、8 个 guidance、8 个 unavailable（默认停用）。管理员不可启用 unavailable；默认技能被停用或不可用时，按专家配套顺序回退第一个可用技能，仍与当前用户工具 allowlist 求交。新增 `test_octop_catalog.py` 并扩充 `test_ai_platform.py`。
- 前端：ExpertsPanel 展示每个专家的配套技能与适配/停用信息；SkillsPanel 展示适配、来源、限制；AiAssistant 选择专家时联动默认/首个可用配套技能，失效技能重载时也同步有效回退；学习中心改用 Octop、DeerFlow 一级目录和分章阅读器。
- 课程：`docs/learning/octop-course/` 与 `docs/learning/deerflow-course/` 各 8 章新章 + manifest，连旧导读每项目 9 篇。Octop 正文 37,233 汉字、全文 112,892 字符；DeerFlow 正文 42,484 汉字、全文 93,895 字符。来源、MIT 许可、快照版本与真实行号引用已校验，未把静态源码阅读当作运行时实证。
- 种子：`scripts/seed_ai_course_docs.py` 使用稳定 sc-course URL，幂等且不删除内容。生产 dry-run 计划 create16/update2；实际 apply 后再次 dry-run 为 unchanged18，全站 docs 47、Octop 9、DeerFlow 9。

### 验证与上线

- 全量后端测试（SQLite）：**74 passed, 929 warnings in 97.85s**，含默认技能停用回退与 unavailable 禁启用回归；`py_compile` 通过；`git diff --check` 通过。前端 vue-tsc 仍只有既有基线错误，改动文件无新增诊断；生产 Vite build 成功（742 files）。
- 后端最终部署：`.sshtmp/backend-octop-fallback.tgz`（56,071 B）；生产自测四文件与本地 sha256 一致，`ai.py` adabe67d…、`ai_platform.py` 62dc3d06…；Docker rebuild/up 成功、self_backend Up、docs/public 200。
- 前端最终部署：`index-index-BZIQ9nlP.js`（206,975 B，sha256 5b5fcdbc…）；nginx reload 成功、公网 index/js 200 且入口 hash 一致。上一轮 Octop 导入与 seed 已在线。
- 线上 API/模型验收：3 专家、24 技能（16 enabled）及元数据正确；academic/finance 真模型默认技能 smoke 成功（临时会话 30/31 已删）。停用 academic 默认技能 13 后，后端自动回退到 `octop_data_analysis_workflow`（id15），真模型 run25/conv32 成功且 allowedTools 10 项 ⊆ 回退技能允许集合、无写工具/tail_logs（run/conv 已删）。unavailable 技能启用 API 返回 code4000。
- 浏览器验收：1440×900 与 720×900 无文档级横向溢出；真实 light/dark 切换背景正常、console 0 error；两分类各 9 篇、分章导航、目录、上下章正常；悬浮助手选择 academic/finance 自动显示各自默认配套技能。验收临时会话 30、31、32 已清理，剩余会话为原有用量 [1,2,3,4,5,6,7,9,10,11]。
- 复核：独立只读复审 PASS；对于非阻断的 UI 失效技能重载回退提示亦已补齐。已知边界沿用 §5，未声称覆盖外部脚本或实时行情。

### 交付提交

- 实施提交：`587f5c1` — feat(ai): import Octop experts and skills, add source-grounded courses（33 files，+6415/-201，含课程、后端、前端、测试与本计划）。
- 本轮文档提交回填该 hash；推送与远端核验见最终交付回复。
