# 学习中心升级交付与验收（2026-12-31）

对应需求：把学习模块从静态短文升级为详细、可实操、可更新且可追溯的学习内容；增加 AI 模型对比、学习文档 AI 填写、课程 AI 更新与来源版本。需求已授权，计划见同目录的 2026-12-30-ai-learning-upgrade.md。

## 交付结论

- 学习资料新增 6 个分类入口（数据库、Coze、Python、Java、运维、移动端）与 11 篇带来源的长文；全部上线并写入历史版本。
- 学习文档支持「AI 更新内容」、编辑器「AI 填写整篇文档」、来源/更新时间展示、内容版本抽屉与回滚。
- 课程页改为 Markdown 安全渲染，可查看每节来源和内容版本，并支持「AI 补充更新本节」/回滚；静态小测、进度、笔记不受影响。
- 新增 /learn/models：「AI 模型对比」按 AA Intelligence Index、Arena Elo、AA-LCR 三个独立口径展示原始分与来源；管理员可联网核对并把检索结果作为线索记录，不自动覆盖分数。
- 线上现为可用状态；为验收临时打开的 web 总开关与 searchfree provider 已关闭，避免继续使用不稳定的免费搜索。

## 实际接口与数据

学习升级路由挂在 /api/v1/ai-learning/studio：

- GET status（模型可用性、联网状态、本人权限、分类）；GET docs-meta；GET revisions/{kind}/{target_id}；POST revisions/{kind}/{target_id}/rollback。
- POST preview → 冻结完整提示词与检索来源，返回 previewId/previewHash；POST confirm {previewId,previewHash} → 一次性校验/消费后生成并保存新版本。预览 mode=learning_content，TTL 1800 秒，绑定用户、哈希与用途。
- GET model-board；POST model-board/refresh {query}（管理员，联网时才可用）；POST seed-curated（仅管理员，幂等）。

新表（create_all 自建）：

- ai_learning_revision：target_type(doc/lesson)、target_id、version、title/summary/content/category/tags、sources_json、change_summary、generated_by(seed/ai/rollback)、provider_name/model、preview_id、created_by/created_at；同目标版本唯一。
- ai_model_board_check：checked_at/requested_by/provider_code/query/ok/result_count/note/results_json。

幂等 seed 以 doc_url = sc-learning://docs/<slug> 关联 11 篇精选文档；已存在的用户手工正文不会被覆盖，只有「当前正文与 seed 最新版本相同」的旧格式稿才会生成格式修订版本。

## 内容包与榜单快照

线上 BizLearn 共 68 篇，新增长文 id 63–73：

| id | 分类 | 标题 |
|---|---|---|
| 63 | 数据库 | 关系型数据库实操：从表设计到 SQL 调优 |
| 64 | 数据库 | 非关系型数据库选型与实战：Redis、MongoDB、Elasticsearch、向量库 |
| 65 | Coze | Coze 实操：从一句话 Bot 到可维护的工作流 |
| 66 | Python | Python + FastAPI 项目实操：校验、数据库、迁移与测试 |
| 67 | Java | Java + Spring Boot 项目实操：从 Controller 到 JPA 测试 |
| 68 | 运维 | Linux 命令与排障手册：文件、权限、进程、systemd、网络 |
| 69 | 运维 | Docker 与 Kubernetes 实操：镜像、发布、探针、配置与回滚 |
| 70 | 运维 | Jenkins 实操：声明式 Pipeline、凭据、制品与质量门禁 |
| 71 | 前端 | React 19 实战：组件、状态、数据获取与测试 |
| 72 | 前端 | Angular 实战：standalone 组件、Signals、路由与 HttpClient |
| 73 | 移动端 | 移动端开发实战：Kotlin、SwiftUI、Flutter 与 React Native 怎么选 |

正文统一为「原理 → 实操步骤 → 代码/命令 → 常见坑 → 练习」，来源包含官方文档与发布日期/访问日期 2026-12-30。部分来源是访问当日状态，不是永久版本保证。

模型榜单是 2026-12-30 标注来源的快照（MODEL_BOARD version 2026-12-30.1），不把不同刻度相加：

- Artificial Analysis Intelligence Index v5.1.1（2026-12-27）：Claude Opus 5.6（Max）65.2、Claude Fable 5.2 61.9、GPT-6.3 Astra 61.5、Gemini 4 Neon 59.4。
- LMArena overall Elo（2026-12-21～27 周期）：GPT-6.3 Astra（Max）1552、Gemini 4 Carbon（High）1529、Gemini 4 Argon（High）1523、Gemini 4 Neon（xHigh）1518、Muse Wonder（Max）1514、Claude Fable 5.2（Max）1505.3。
- AA-LCR：Kimi K3 88.7%、Step 5 Preview 88.3%、Kimi K3.1 Pro 86.3%。

## 验收证据

- 后端全量（最终代码）：C:/code/Octop/.venv/Scripts/python.exe -m pytest tests -q -p no:cacheprovider，326 passed，2511 warnings，334.26 秒，exit 0。日志 default-workspace/.tmp/learning_upgrade_pytest_final2.log。基线 320 → 326（新增 tests/test_ai_learning_studio.py 6 项）。
- 新测试覆盖：seed 幂等/手工编辑不被覆盖、权限、AI 冻结预览、防伪造来源、一次性确认、文档新版本/回滚、课程 overlay/回滚、无联网提示、模型失败不改内容、三个榜单独立展示/admin 联网核对。
- 前端构建成功：789 文件 / 40,743,177 字节；最终入口 index-index-DiWeptxy.js，sha256 57b6288db576e7d6b8c4e2991c804fc717a7f2eb10346466653b37a3dd984eaa。vue-tsc 只有既有基线错误，新文件无新增错误。
- 已部署：后端备份 /opt/self-controlled/backups/ai-learning-upgrade-fix3-backend-20261231085916；前端归档归入 /opt/self-controlled/backups/frontend-dist-before-ai-learning-upgrade-fix3-*.tgz；nginx reload、公网入口哈希一致。
- 线上 seed：首次 POST seed-curated 返回 created=11、revisions=11。精选 Markdown 曾发现 40 处错误代码围栏和 HTML code 标签；修复原文后 seed 追加格式修订（线上修复请求返回 refreshed=10 等；doc63 当时已有回滚版本，所以保留其历史），最终 11 篇正文均无 literal <code> 标签/错误语言标注。
- 线上文档：doc63 关系型数据库实操，初始 v1 为 seed（2715 字），AI v2 为 4660 字/带 EXPLAIN 分析清单；回滚 v3 到 v1、再回滚 v4 到 v2，当前 v4 4660 字且历史四个版本都保留。GET revisions/doc/63 返回 4 个版本（v4 rollback / v3 rollback / v2 ai / v1 seed）。
- AI 文档更新成功样本：POST preview with doc63 → searchfree 返回 5 条真实网页结果并纳入 sources；确认后 8.1 秒，返回 DeepSeek / deepseek-chat，usage prompt 3477 / completion 2606 / total 6083，生成 v2 并保存 5 个来源。重复 confirm 同一 preview 被 code 4009 拒绝。
- 课程 AI 预览：lesson ai-landscape 冻结提示词并返回 creating=true、课程小测不会改写的警告；该次未确认，因此 /revisions/lesson/ai-landscape 仍为空，证明预览不改内容。
- 模型榜联网核对：POST model-board/refresh {query: Artificial Analysis Intelligence Index latest leaderboard 2026} 成功返回 5 条结果并记录 lastCheck=2026-12-31T04:46:07.293556；三个原生榜分数保持不变，来源只作为人工核对线索。
- UI 1440×900：docs 展示正常 Markdown（pre/code、表格/列表/行内代码），顶部来源/版本信息、版本抽屉含回滚按钮；AI 更新弹窗走预览阶段，可返回修改；编辑器「AI 填写整篇文档」入口可见。课程页 MdPreview、来源/版本、AI 补充更新本节弹窗可用。模型榜三个独立 tab 切换后数值正确，控制台 0 errors / 0 warnings。
- 响应式 DOM 实测：docs 1024×768 与 720×900、courses 1440×900 与 720×900 文档本体不滚动，只在内部内容 pane 滚动。models 页 1440/1024/720 的 document/body scrollHeight 等于视口且无横向溢出，.models-page 内部 ov=auto 可滚到底；最后内容可见。

## 已知边界与安全约束

- searchfree 为免费第三方，最终验收阶段返回 HTTP 503；此时预览会明确提示「联网检索暂时失败：搜索服务返回 HTTP 503；本次基于模型已有知识生成，请核对版本、链接与命令」，不伪造新来源，并用 warning 告知沿用的旧来源未重新核验。线上联网开关已关闭，要继续联网生成须管理员在 AI 设置中开启总开关和可用 provider。
- 模型输出与外部网页都是不可信数据：来源只能来自本次冻结的检索结果；AI 生成的质量仍需人工复核，页面保留版本可回滚。
- 联网核对不会自动改榜单分数；榜单是日期快照，非所有任务的绝对能力。后续更新需管理员再次刷新或手动改精选数据。
- 学习内容生成当前没有单独的每日生成次数限制/后台自动刷新计划；它复用现有联网检索能力和冻结预览确认，运营上建议按需触发。
- 现有 AI 课程静态小测、进度、笔记逻辑不变；更新只覆盖该节显示内容的新版本。