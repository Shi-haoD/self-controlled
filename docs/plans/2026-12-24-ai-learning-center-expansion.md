# AI Lab 单标签修复、AI 学习中心扩充与学习资料迁移（2026-12-24）

来源请求：用户 m35432。代码提交：`bae28e9a79126a153b23cb416f8884a4b72f36ab`。

## 1. AI Lab 左侧切换不再重复开标签

- 原因：`LocalAiLab` 路由没有声明 `meta.fullPathKey:false`，顶部 tabs 默认用含 query 的 fullPath 做 key，因此 `?tab=overview/models/debug/...` 每次都新开一个标签。
- 修改：`frontend/playground/src/router/routes/modules/local-ai.ts` 的 `LocalAiLab` meta 增加 `fullPathKey:false`。
- 已验证：旧版本遗留 3 个 AI Lab 标签在强制刷新后自动收敛为 1 个；依次点 概览/模型/调模/参数调试/数据集/训练任务/评测对比/运行记录/概览，顶部 AI Lab 标签数依次保持 1/1/1/1/1/1/1，URL 的 `?tab=` 正常变化，浏览器 console 0。
- 注意：验收时必须用新的 `?_v=` 查询强制进入新文档（已在部署后用 `?_v=ai-learning-expand-2` 确认加载 `index-index-IAcHHYYS.js`）；只改 hash 会复用旧的 JS 文档。

## 2. 提示词页滚动条收敛为一个外层滚动

- 修改 `frontend/playground/src/views/ai/agent/PromptPanel.vue`：移除 `.prompt-workspace` 的固定高度，去掉 `.prompt-list`、`.prompt-detail`、`.prompt-diff`、`.prompt-rev-details pre` 的内部高度上限与 overflow。
- 结果：提示词列表和详情作为一个整体随 `.aia-panel-area` 滚动，不再出现列表/详情/差异/版本四个独立滚动条；展开“与默认差异”并刷新版本历史后仍只有 `.aia-panel-area` 一个滚动容器。
- 1440×900 / 1024×768 / 720×900：document scrollHeight 分别为 900 / 768 / 900，等于 innerHeight；console 0。

## 3. AI 学习中心：新增零基础课程（共两门 16 节）

- 新增 `backend/app/services/ai_learning_beginner.py`：`ai-zero-foundations`（零基础 AI 入门：先听懂英语词，再看懂原理），10 节、79 分钟、6233 字正文，包含 AI/ML/DL/LLM、next token、Token 与上下文、temperature/top_p/top_k、Prompt 角色、API/JSON/HTTP/SSE、Embedding/RAG、LoRA/QLoRA/量化、Tool/Agent/MCP、英语术语回顾与六个误区；每节含例子、AI Lab/资料练习入口和 2 题小测。
- `backend/app/services/ai_learning.py`：引入 BEGINNER_COURSE，COURSES 现在为 `ai-zero-foundations` + `local-ai-foundations`，COURSE_VERSION 升级为 `2026-12-24.1`，总计 16 节。
- 前端 `views/learn/ai/index.vue` 增加课程下拉选择（`#lc-course-select`）、跨课程先修查找与 `?course=...&lesson=...` 深链。选择新课程后 URL 为 `#/learn/ai?course=ai-zero-foundations&lesson=ai-landscape`，强制刷新仍停在所选课程与第 1 节；进度为 0/16，侧栏显示 10 节 / 79 分钟。
- 后端测试 `tests/test_ai_r9_learning.py` 更新为 2 门课程、16 节、零基础首课及英语术语内容校验；完整 pytest 281 passed，1982 warnings，422.33s。

## 4. 学习资料：新增 10 篇零基础 AI 长文（DB 数据）

通过管理员 API 写入 `/api/v1/biz/learns`，category=AI、is_pinned=true。写后总数 57 篇，其中 AI 14 篇（旧 4 + 新 10）；按 sort_order 降序排列，新文位于最前。

| id | sort | 标题 | 正文字数 |
|---|---|---|---|
| 62 | 300 | AI 零基础学习地图：先读这一篇（英语差也能懂） | 1882 |
| 61 | 299 | AI 英语术语词典（零基础版 · 60+ 词） | 3894 |
| 60 | 298 | Prompt 从零到能用：五段式与可验证改写 | 1720 |
| 59 | 297 | API / JSON / HTTP / SSE 速查 | 2560 |
| 58 | 296 | 本地大模型部署与量化：GGUF、显存、KV Cache | 1810 |
| 57 | 295 | RAG 知识库从入门到会用：Embedding、Chunk、检索与引用 | 1762 |
| 56 | 294 | LoRA / QLoRA / 微调与评测：从数据到发布、回滚 | 1757 |
| 55 | 293 | 8 周 AI 学习路线与实验手册 | 1543 |
| 54 | 292 | AI 报错排查手册与验收清单 | 1796 |
| 53 | 291 | 旧 AI 学习中心 10 个主题的迁移索引 | 1497 |

- 内容覆盖：英文术语的音读近似/中文/大白话、术语间关系、五段式 Prompt、API/JSON/HTTP/SSE 状态码、GGUF/量化/KV Cache、RAG/Embedding/Chunk/引用、LoRA/QLoRA/评测、8 周路线、报错排查和旧学习中心 10 个 tab 的迁移索引。
- 原有 4 篇短 AI 资料保留不删除。新资料和原有 46 篇其它分类仍可正常展示；文档页从列表点击新文章、术语词典表格可读（英语、中文、大白话），UI 与 API 都确认 AI=14、总=57。
- 来源：此 10 篇是线上数据库记录（不是代码种子），上述 ids/sort 为线上实际值；本文保留完整标题与字数便于后续审计。

## 5. 部署与验证

- 后端：`.sshtmp/backend-ai-r12-beginner.tgz` sha256 `5d9d1ee5fcafa5430982de847e06fda4ac1aad6d3502dee03bbf1f19f41658e2`；部署备份 `/opt/self-controlled/backups/ai-r12-beginner-backend-20261224115937`；健康文档 200；`/api/v1/ai-learning/courses` 返回 version 2026-12-24.1、两门课程（10/6 节）。
- 前端：`frontend-ai-learning-expand.tgz` sha256 `88e83967ca1b9db713af7c42240144d1d5c91fe1804f757c315b15e3cb90b114`；入口 `index-index-IAcHHYYS.js` sha256 `310b9accb8a04a004ed1275c9667be2077b5aaeec69810381c1d9abe2edfdb30`；MANIFEST_MATCH、nginx reload、public entry/chunks 校验通过。
- 浏览器 1440×900：学习资料 AI 14 篇且新文按阅读顺序置顶；点开“AI 英语术语词典…60+ 词”确认渲染。学习中心可选 2 门课，零基础首课内容、英文注释、小测可见，刷新深链保留。1024×768 与 720×900：学习中心/学习资料 document scrollHeight 等于 innerHeight，无水平溢出，console 0。
- Vue 类型检查：122 条既有基线错误，本次触及文件零新增错误（日志 `.tmp/r12_vue_tsc.log`）。
- 构建日志 `.tmp/r12_vite_build.log`：771 files / 40,395,384 B。完整测试日志 `.tmp/r12_full_pytest.log`：281 passed。

## 6. 边界

- 这次只新增了课程与静态学习资料，没有改模型能力评分/训练逻辑。
- 旧 `/local-ai/learn` 旧的独立学习页面已经不再作为路由入口（此前已重定向/改为新学习中心入口）；旧知识点用学习资料中的 10 篇长文和新课程覆盖。
- 既有重复的 AI Lab 标签属于旧会话状态；进入新版本后会按路由 fullPathKey=false 清理回一个（本次已实测）。