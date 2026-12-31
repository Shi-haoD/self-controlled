# 学习中心全面升级计划（2026-12-30）

用户要求：把学习模块从静态短文升级成覆盖数据库、Coze、Python、Spring Boot、Linux / Kubernetes / Jenkins、React / Angular、移动端等方向的详细实操课程；增加来源与更新记录；各内容处可点击更新；在写文档编辑器里加 AI 填写（输入想学的内容，自动联网检索并补齐整篇文档）；新增 AI 模型对比模块，用可核对的来源看真实分数。用户已授权写好计划后直接实现。

## 现状与根因

- AI 课程是 `backend/app/services/ai_learning.py` 里 3 门 22 节的只读内存数据，前端只按空行拆段，不渲染 Markdown，无来源、更新时间或刷新入口。
- 学习资料是 `biz_learn` 通用表 + `/api/v1/biz/learns`，有 Markdown 编辑器，但只有旧分类、没有来源/更新时间，编辑器也无 AI 辅助。
- 没有独立的 AI 模型横评数据；当前大模型排名变化快，不能用记忆或跨榜单相加的“总分”。
- 已有 `AiPromptPreview` 冻结预览、SSRF 安全的 `ai_web_research` 和可用服务商目录 `ai_provider_catalog`，不需要新造模型代理或联网安全边界。

## 范围与原则

1. 课程与文档保留原有 API/URL 和小测/进度/笔记，只追加内容、来源和更新能力。
2. 所有 AI 生成/更新先经预览（展示检索到的来源、模式、目标、模型与预览指纹），确认后一次性消费；预览未确认不发起模型调用。后台仅能生成草稿/新版本，不自动改写原始静态定义。
3. 联网检索复用现有 `ai_web_research`：管理员需开启总开关+搜索 provider。没有开启或失败时，页面必须显示「未联网，本次为模型通用知识」，不能伪造来源。外部材料视为不可信数据，不能覆盖系统约定。
4. 文档更新：生成快照写回 BizLearn 并保存版本；可回滚到历史版本。课程更新：保存到新的 lesson 内容版本，原课标题/小测/先修不动。AI 返回来源只允许 http(s) 链接；保存预览时使用的来源、模型、时间。
5. 用户手改文档仍可走原编辑器。AI 更新不覆盖用户未保存的表单；手动保存保留最近一次 AI 来源记录，但 UI 明确是 AI 生成依据，最终以内容为准。
6. 模型对比不做加权编造分。分榜展示 AA Intelligence Index（能力评测）与 Arena（用户盲测偏好 Elo）原生分，标明来源、日期、变体/缺失；不把 Elo 和百分制混算。页面提供「联网核对」调用已有搜索，显示最新检索来源与核对时间，不自动把传闻分数覆盖进榜单。

## 内容包（2026-12-30 快照）

在 `backend/app/services/ai_learning_expanded_docs.py` 中维护可审计的文章和来源元数据，通过仅管理员可用的幂等 seed 写入 BizLearn，并写初版修订。文章主打「原理 → 实操步骤 → 可运行代码/命令 → 常见坑 → 练习/自检」，每篇给出 source links + accessed 日期。新增分类：数据库、Coze、Python、Java、运维、移动端（保留原有分类）。新增：

- 数据库：关系型模型、SQL 进阶、事务/隔离/索引/EXPLAIN；Redis/MongoDB/Elasticsearch/向量数据库选型。
- Coze：从 Bot 到 Workflow/插件/知识库/评测/发布，含成本、权限、失败兜底。
- Python：FastAPI + Pydantic v2 + SQLAlchemy 2.0 项目，从 venv、路由、校验、迁移到 pytest；Python 3.14 维护分支到 3.14.11（官方 2026-12-08）。
- Java/Spring Boot：Gradle/Maven、Controller/Service/Repository、JPA、DTO 校验、异常、测试；本次官方文档显示最新稳定 4.2.0、4.0.10 要求 Java 17+，Java 25 可选。
- 运维：Linux 命令/权限/systemd/网络排查；Docker & Kubernetes 1.38（2026-12-16）最小生产清单、探针、ConfigMap/Secret、回滚；Jenkins LTS 2.580.3（2026-11-25）Pipeline as Code、凭据与质量门禁。
- React：React 19.3.1（官方博客 2026-09）/ Compiler 1.0；Angular v22.3（预计 2026-11 发布，官方版本表）/ standalone、signals、zoneless、Signal Forms、Vitest。
- 移动端：Android Kotlin / iOS SwiftUI / Flutter 3.44.0 / React Native 的选型、项目结构、状态、离线、构建发布与性能检查。
- 原有 AI 学习补充“学习路线图/如何使用更新按钮”，修复模块静态短文难以实操的问题。

以上版本为 2026-12-30 来源核对，不是永久承诺。用户可点更新由模型联网重写，保留历史版本与来源。

## 后端设计

新表（`models/ai_learning.py`，`create_all` 创建）：

- `AiLearningRevision`: id, target_type(`doc`/`lesson`), target_id(str), version, title, summary, content, tags, category, sources_json, change_summary, generated_by(`seed`/`ai`/`manual`/`rollback`), provider_name, model, preview_id, created_by, created_at；`(target_type,target_id,version)` 唯一。
- `AiModelBoardCheck`: id, checked_at, requested_by, provider_code, query, ok, result_count, note, results_json。记录最近一次联网核对，不存密钥。

新服务 `services/ai_learning_studio.py` + 路由 `api/v1/ai_learning_studio.py`（prefix `/api/v1/ai-learning`）：

- `GET /library/provenance` → 各文档 latest revision / 来源 / updatedAt / versions 数（登录可读，非用户隐私）。
- `POST /ai/preview`：输入 targetType(doc/lesson)、targetId、instruction、draftTitle/draftCategory/draftContent、可选 providerId。读当前文档或课程静态原文 → 若联网可用先搜索（最多 5 条，计现有配额）→ 组装完全折叠的提示词 → create_preview(mode=learning_content)。返回预览指纹、来源、模型、是否联网与提示词预览。没有可用模型 provider 时明确 4003，不伪成功。
- `POST /ai/confirm`：consume_preview（一次性、TTL、owner、hash）→ 调 `ai_client.call_chat`（非流式，超时 180s）→ 严格解析 JSON（允许 ```json 包裹）。文档新增时需 `study.doc.create`，已有文档/课程更新需 `study.doc.update`；创建/更新 revision 并在文档时写回 BizLearn。返回新内容、revision id、docId、sources、updatedAt。模型失败时记录可读失败，不写内容，旧版本不动。
- `GET /revisions?targetType=&targetId=` 返回版本与来源；`POST /revisions/rollback` 管理员/有 study.doc.update 权限，复制旧快照为新版本（文档同时写回），不改历史。
- `POST /seed/expanded` 管理员幂等写入内容包（以 doc_url 固定标识）。
- `GET /model-board` 返回静态快照 + 最近核对记录。`POST /model-board/refresh` 管理员/有联网权限：用现有 web search 查询最新排名来源，记录查询与结果，不直接改静态分数；返回明确 unchecked。
- 修改 `services/ai_learning.py`：`public_courses(db=None)` 与 `lesson_detail(id, include_answers, db=None)` 在 db 存在时套用最新 lesson revision 的 content/summary 并附 `contentMeta`。原有无 db 调用/测试仍保持。

## 前端设计

- `api/ai/r9.ts`：补类型和 `aiLearningStudioApi`（provenance/preview/confirm/revisions/rollback/model-board/refresh）。
- 新 `components/LearningAiDialog.vue`：输入学习目标/更新说明 →「检索并预览」→ 显示是否联网、N 个真实来源（仅 http/https）、预览指纹与将发送的提示词 →「确认生成并更新」→ loading/错误。支持已有文档、新建文档、课程小节；不提供绕过预览的直接写入。
- `views/learn/docs/index.vue`：新分类、模型对比入口；“编辑”旁加「AI 填写」（新建也可用），阅读头加「更新知识」；展示来源列表、更新时间、版本/回滚入口。保存仍走原 biz API。预览中带上表单草稿，避免覆盖未保存内容；确认后刷新并打开新版本。
- `views/learn/ai/index.vue`：内容改 Markdown 安全渲染（md-editor-v3 MdPreview），显示 AI 更新/来源/版本与「更新本节」按钮；保留小测/进度/笔记。
- 新 `views/learn/models/index.vue` + 路由 `/learn/models`：AA Index、Arena、LCR 分榜卡片/表格，排序筛选，来源日期、变体提示、来源外链；“联网核对”展示新检索结果与时间。不显示假实时。
- 现有布局/滚动约束保留：学习文档编辑/阅读在 1440/1024/720 不造成文档级横滚，窄屏内容区可在自己的 pane 滚。

## 验证与交付

- 后端：新增 tests/test_ai_learning_studio.py 覆盖权限、预览一次性/hash/过期、模型失败不写、document 新增/更新/来源、lesson override、rollback、seed 幂等、无 web 不伪造来源、model-board。跑定向 + 全量 pytest（基线 320 passed）。
- 前端：vue-tsc 对比基线不新增错误；复制到 fe-build 构建，验证新入口并部署。浏览器验收：管理员打开 docs → 分类/来源/更新时间 → 编辑 → AI 填写弹窗 → 预览 → 确认 → 保存/刷新；旧文档更新同样；course 更新按钮生效；模型榜排行和联网核对；1440/1024/720 控制台0。
- 线上先备份 backend/front；部署后调管理员 seed 写入内容并验证条数；启用搜索临时验收，结束恢复原先关联网设置并清理临时测试文档/版本。
- 文档：本计划 + `docs/plans/2026-12-30-ai-learning-upgrade-evidence.md` 记录命令、任务/版本 ID、截图与限制；更新 git 提交并推送 origin main。

## 已知边界

- 外部搜索排序、页面改版和模型幻觉会带来不精确；来源链接仅辅助核验，生成内容仍应人工复核；版本可回滚。
- 不自动后台定时重写内容；按钮触发并由预览确认，避免内容突变更与成本失控。
- 模型榜单只是某个日期的公开评测快照；分数无法代表你的真实任务效果，应结合价格、工具支持、隐私与自己的 Eval。

## 实际交付与验收（2026-12-31）

已按授权实现并上线：11 篇长文（doc id 63–73）已入库，最终接口统一在 `/api/v1/ai-learning/studio/*`（`status`、`seed-curated`、`docs-meta`、`revisions/{kind}/{id}`、`revisions/{kind}/{id}/rollback`、`model-board`、`model-board/refresh`、`preview`、`confirm`）；上文章节中草案期的路径名称以本节和交付证据为准。AI 版本写 `AiLearningRevision`（`generated_by` 为 `seed`/`ai`/`rollback`），文档写入 `BizLearn`，课程以版本 overlay 而不改静态小测/笔记/进度。

最终全量 pytest **326 passed**（334.26 秒）；新测试 6 项；前端最终入口 `index-index-DiWeptxy.js`。线上证据：doc63 当前 v4（由 AI v2 回滚恢复，4660 字），历史 v1–v4 全保留；课程 AI 预览未确认，无版本写入；模型榜 3 个独立口径原生分；1440/1024/720 页面无全局溢出。searchfree 在验收末期返回 HTTP 503，页面明确回退为未联网提示且不伪造来源；验收结束后已关闭 web 与 searchfree。详见 `docs/plans/2026-12-30-ai-learning-upgrade-evidence.md`。