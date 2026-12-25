# AI 工作区、产物续改、展示偏好与自定义页面 AI 调整（2026-12-25）

来源请求：用户 m37212。代码提交：`7d2e815eed39b8668457b1df8b6ebefc82a3534f`（`feat(ai): add editable workspace and AI page adjustments`，32 个文件）。本文记录已实现内容、复审修复、实机证据以及仍未闭合的边界。

## 1. 用户要求的落地结果

### 1.1 清晰的 AI 工作区

- 新增 `/ai/workspace` 页面（`views/ai/workspace/index.vue`），侧栏显示「AI 工作区」，总览有快捷入口。页面分区为「文档产物 / 私有文件 / 最近使用」，显示产物总数、可编辑数、版本数、修订记录、私有文件占用与容量。
- 文档产物卡片列出标题、格式、大小、版本、可编辑状态、来源对话/运行；可「查看与改稿」或下载。抽屉（`ArtifactDetailDrawer.vue`）包含：正文、AI 改稿、手动修订、版本历史、修订记录，以及打开报告/PPT 的关联入口（有链接时）。
- 新接口 `GET /api/v1/ai/workspace/hub` 汇总真实产物、版本、私有文件和存储；`GET /api/v1/ai/artifacts` 补充 `versionCount / editable / editMode / editReason / currentRevisionId`。原有私有文件列表与上传（`GET/POST /api/v1/ai/workspace/files`）复用于「私有文件」区。
- 下载统一使用 `GET /api/v1/ai/artifacts/{id}/download` 的最新产物字节，而不是旧的生成文件下载地址。

### 1.2 生成后的产物可以继续对话修改

- 新增 `AiArtifactRevision`（产物版本）与 `AiArtifactEdit`（改稿指令/回复/版本审计）表，原始产物按需补建 v1。新接口包括：
  - `GET /api/v1/ai/artifacts/{id}`：详情、版本、修订记录、来源链接；
  - `GET /api/v1/ai/artifacts/{id}/revisions/{revision_id}`：某个历史版本的正文；
  - `POST .../edit/preview`：冻结完整提示词（`mode=artifact_edit`），不调用模型；
  - `POST .../edit/confirm`：确认后消费一次性预览，调用当前可用模型生成新版本；
  - `POST .../edit/manual`：手动修订，同样产生版本；
  - `POST .../revisions/{revision_id}/restore`：回滚，但保留历史并追加新版本，不删除旧版本。
- 所有写入都带 `expectedRevisionId` / 预览哈希校验；仅 owner 可写，管理员也只读；正文作为不可信数据放在清晰的 system 边界内，不使用 Agent 工具调用。编辑前展示完整提示词，确认前不改产物。
- 编辑器与真实落库一致：文本/Markdown 直接保存；由报告工作流产出的 DOCX/PDF/PPTX 改稿后重渲染，并同步 `AiArtifact`、`AiReportWorkflow.markdown/state`、`BizPptDoc.content/slides/slide_count` 以及相应版本快照。已有 canonical 物理文件（`workflow.state.fileInfo.filePath` / `doc.file_url`）用同目录临时文件 + `os.replace` 原子覆盖；写盘失败时数据库回滚并恢复旧文件。这样旧的 `/api/v1/report/file/{task}` 下载也读到最新内容。二进制 `xlsx` 等没有可重建来源的产物明确只读。
- 大文本限制单次可编辑正文约 30000 字、指令约 4000 字；超出或没有来源时 `editable=false` 并给出 `editReason`。

### 1.3 AI 对话调整 AI 页面展示（报告阅读页）

- 报告阅读页新增「AI 调整页面」抽屉（`views/report/ai/ReportViewAssistant.vue`）。用户可用自然语言改展示，例如「字号调大到 18px、行距 2 倍、隐藏目录」；抽屉有快捷建议、对话历史、当前生效值、变化项和恢复默认。
- 新表 `AiViewPreference` 按 用户 + 页面 持久化。当前页面范围为 `report_reader`，只允许六个白名单字段：`fontSize` 13–22、`lineHeight` 1.5–2.4、`paperWidth` normal/wide、`density` comfortable/compact、`tocVisible`、`theme` default/warm/print。
- 新接口 `/api/v1/ai/view-preferences`（GET/PUT）、`/preview`、`/confirm`：先冻结 `mode=ui_edit` 的完整提示词，用户确认后一次性调用可用模型，模型只允许输出上述偏好 JSON；非法输出由确定性的本地规则兜底（例如本地回复可能返回 `source=local`），无变化时如实提示不改。所有修改都记入该用户历史的 user/assistant 行与 `AiUsage`。
- 实机发现并修复了「偏好已保存但字号不生效」：外层 `.report-paper-body .prose-doc` 已设 18px，但 md-editor-v3 内层 `.md-editor-preview` 自带 16px 覆盖。已在 scoped CSS 里追加 `:deep(.md-editor-preview)` 同用 `--rva-font-size` / `--rva-line-height`。最终构建实测正文段落为 18px / 36px（行高 2），目录隐藏；重置默认后恢复 15px / 27.75px，目录可见。

### 1.4 自定义页面优化与 AI 逻辑

- 版本机制：新增 `BizScreenRevision`（每次写入生成版本快照）和 `AiScreenDraft`（AI 试跑草稿）。`BizScreen` 返回 `version / canEdit / ownerId`；`GET /custom/screens/{sid}/revisions` 查看历史，`POST .../revisions/{rev}/restore` 以新版本回滚；保存带 `expectedVersion` 时冲突返回 4009，旧客户端不传时仍兼容。legacy v0 首次写入补 v1 基线，新写入为 v2。
- 权限已拆细：screen、report、conn 分别按自己 action 的 `custom.*.view/create/update/delete` 校验，并加 owner 归属检查；列表/菜单挂载只显示 owner 可访问的页面，legacy 共享，admin 可管理；`run` 只允许 admin 或有 update 权限，不再让只读操作者借任意 SQL 接口取数。
- SQL 边界：单条 `SELECT/WITH/SHOW/DESCRIBE/EXPLAIN`，阻断写关键字；PostgreSQL 只读事务与 `statement_timeout`（5s），MySQL `START TRANSACTION READ ONLY` + `max_execution_time`；行数/列数/单元字节/总字节限额；异常只回中文通用错误与错误码。
- 参数替换改为上下文安全：数字占位符只有严格数值才允许出现在单引号外；文本只有位于单引号字面量内才替换，并剔除引号/分号/注释符等危险字符；双引号、`$tag$`、注释内的占位符不替换。查看者筛选候选值改由 `preview_screen` 返回 `filterOptions`，只执行已保存合法筛选器的 `filterOptionsSql`，不再调用任意 SQL 的 `/run`。
- 两个编辑器（大屏 `views/custom/screen/editor.vue`、报表 `views/custom/report/editor.vue`）均有「AI 调整」：指令 → 完整提示词预览 → 确认后模型给出受限 JSON patch → 服务端校验能力字段/控件白名单 → 复制候选 spec 真试跑 SQL → 展示摘要、字段级 diff、试跑数据、警告 → 用户点应用才 CAS 落库，生成 `source=ai` 版本；可丢弃草稿。新增版本抽屉可查看和回滚；4009 冲突提示「载入最新版本」。
- 安全限制：AI patch 只允许 `widgets`（add/update/remove，≤20 步且新增≤8）、`name`、`remark`；不允许 theme、任意脚本、HTML/JS 事件，新类型受白名单约束。报表编辑器目前只有单个 widget；它对多组件或改 type 的 patch 会在草稿校验处拒绝并提示去通用大屏编辑器。

### 1.5 独立复审发现并已修复的问题

1. **view 用户可借预览 params 做 SQL 注入**：原文本参数只做字符剔除，`1 union select …` 等可穿过未加引号的占位符。已改为上下文安全替换，并补直接 payload、引号/注释/double-dollar 保留用例；合法文参数仅在单引号内可用。
2. **查看者筛选下拉依赖 update-only 的 /run**：只读用户加载筛选器失败。`preview_screen` 现在从保存的 spec 安全计算 `filterOptions`；前端 `views/custom/view/index.vue` 使用响应里的候选值，不再自行取 SQL。已补 view-only owner 过滤/错误/跳过 input/hidden 的测试。
3. **AI/手动改稿后旧物理文件仍是旧字节**：`ai_artifact_edit` 已同步 canonical 文件，失败回滚数据库与已写文件；PPT/DOCX/PDF 重渲染后同路径返回新内容。已补 md/pptx 的 manual → 失败不改盘 → restore 测试。

## 2. 验证与部署

| 项 | 结果 |
|---|---|
| 后端全量测试 | **306 passed, 2336 warnings, 336.07s**；日志 `.tmp/r13_full_pytest_after_fixes.log`（本地 default-workspace） |
| 复审定向回归 | `artifact_edit / param_sql / filter_options / view_preferences` 11 passed；新 `test_ai_screen_assistant.py` 的安全/候选值、`tests/test_ai_platform.py` 的文件同步/回滚用例通过 |
| 新增测试覆盖 | `test_ai_view_preferences.py`（4 条：默认/白名单/跨用户、冻结预览/重放、非法 JSON 兜底、无关请求不改偏好）；`test_ai_screen_assistant.py`（权限、版本、草稿/apply CAS、SQL 边界、上下文注入、候选值）；`test_ai_platform.py` 的 artifact_edit 用例 |
| Vue 类型检查 | `vue-tsc --noEmit --skipLibCheck` 仍有 **122 条既有错误**（与动手前基线相同），修改/新增文件无新错误 |
| 最终构建 | **782 files / 40,557,095 B**；入口 `index-index-CZdZDzNQ.js`，206975 B，sha256 `b3b71239d2db549dac6ae717a6a086162d61dcf21a7876a3514b28daf833dedf` |
| 报告阅读 CSS | `index-Bc8Pn2RX.css`，18147 B，sha256 `96fd5f9d0f2af826acb976acf2a523c3727deb6c84e0a63df931270a493b881a`；包含 md-editor-preview 的 CSS 变量覆盖 |
| 前端补丁 chunk | `screen-ai-assistant-DVYw5Qa7.js`（sha256 `78c13a35…bac78`）与 `screen-ai-assistant-SSj_HZ-L.css`（sha256 `53d4f895…e2c5bc`） |
| 前端归档/部署 | `.sshtmp/frontend-ai-workspace-final.tgz`，12,101,572 B，sha256 `88f18eca16660497ab6cddc6bfce1fa58993c866d380fe2d36a4e660e524ac25`；`MANIFEST_MATCH`，nginx reload，`entry_hash_ok report_css_hash_ok`，docs=200，剩余 5.9G；备份 `frontend-dist-before-ai-workspace-final-*.tgz`，路径见 `/tmp/ai-workspace-final-front-backup.txt` |
| 后端部署 | 归档 `.sshtmp/backend-ai-workspace-artifact-screen.tgz`，备份 `ai-workspace-artifact-screen-backend-20261225055604`，`PYCOMPILE_OK`，compose build/up 成功，docs=200；新表 all True：`ai_artifact_revision, ai_artifact_edit, ai_view_preference, biz_screen_revision, ai_screen_draft` |
| 最终线上 | `?_v=ai-workspace-final` 加载 `index-index-CZdZDzNQ.js`；1440×900/1024×768/720×900 都无文档级滚动/横向溢出；控制台 0 errors 0 warnings |

### 2.1 实机证据

- **AI 工作区**：`/ai/workspace` 实机显示 19 个文档产物（14 个可编辑）、0 个私有文件、0% 容量；抽屉第一份周报为 md、可编辑、版本 1。用 `artifact 13`（D 运行时验收 1222-035345，635 B）输入「仅在文末另起一行添加“AI 复核：已确认。”，不要改动原文其余任何字符、标题或数字。」→ `artifact_edit` 完整提示词预览（2 条 726 字符）→ 确认后生成 v2（276 字，sha256 `fd98f853…`）。`/api/v1/ai/artifacts/13/download` 返回 660 B，内容与新版本完全一致并以附加行结尾。版本历史显示 v2 AI / v1 original，随后「恢复到此版本」→ v3 `rollback` 回到原 265 字，历史未被删除，修订记录保留 1 条 AI 改稿记录。
- **阅读页 AI 展示偏好**：真实提示词预览指纹 `e232afb598775ae0…`，确认后 AI 返回并保存 `{fontSize:18,lineHeight:2,paperWidth:"normal",density:"comfortable",tocVisible:false,theme:"default"}`，抽屉显示「已应用并保存 3 项调整」，历史 2 条其中 assistant `id=c985f3e5ce2542a5`。修复后硬刷新实测 `.report-reader` 带 `is-toc-hidden`，`p` 的 computed style 为 `18px / 36px`，目录不存在；测试后已用 PUT 恢复默认 `{15,1.85,"normal","comfortable",true,"default"}`，重新加载确认 15px / 27.75px、目录显示（历史仍保留 2 条验收记录）。
- **自定义页面 AI**：实机编辑 screen1「工作概览大屏」（3 个 widget），把 KPI 标题「指标卡」→「工作记录总数」、颜色 `#3B82F6`→`#10B981`、其他不动。提示词预览为 `screen_ai` 模式（2 条 14061 字，指纹 `535a9dfd1030e1ac…`），确认后草稿只 diff 到 `wmx357xc0177`，试跑三个组件成功（KPI 1 行 736，bar 10 行，table 20 行截断）。应用后 v2（v1 为自动补的 legacy 基线）→ 版本抽屉回滚 v1 → v3 `rollback`，页面 spec 恢复原 title/color。实机发现 legacy v0 的确认文案写成「v1」而实际写入 v2，前端 `predictedVersion` 已改为 `current>0 ? current+1 : 2` 并编入最终构建。
- **布局/稳定性**：最终构建 1440×900 报告阅读 paper 698 + 目录 184；1024×768 paper 486、目录隐藏；720×900 报告列与设置列纵向堆叠，paper 646，三档 `document.documentElement.scrollWidth/scrollHeight === innerWidth/innerHeight`，唯一的右栏滚动容器在 1440/1024 高约 707/537 px。截图 `.browser-output/page-2026-12-25T00-28-54-231Z.png`（1440×900）与 `.browser-output/page-2026-12-25T00-28-57-914Z.png`（720×900）。最终构建还快速打开了 `/custom/screen/edit/1`（`AI 调整` 与版本入口存在、无页面溢出）与 `/ai/workspace`（19 文档产物、私有文件区正常）。
- **验收遗留数据**：`artifact 13` 保留 v2 测试修改与 v3 回滚版本；screen1 保留 v1 基线、v2 AI、v3 回滚；`report_reader` 展示偏好已重置默认，AI 历史的 2 条验收记录仍在。均属于版本/审计记录，不是配置残留。

## 3. 仍存在的边界（不要当成已完成）

- 产物改稿与页面展示偏好目前采用「冻结完整提示词 → 用户确认 → 一次性调用 → 版本/审计」链路；**未接入 AiApproval 审批队列**，也不支持后台长时改稿任务。每次只做一条指令，不做跨多轮自由聊天/自主多工具改稿；改稿历史只作审计可查。
- 「用对话调 AI 页面展示」目前只覆盖报告阅读页的六项阅读偏好（字号/行距/纸宽/密度/目录/主题）；不是整个 AI 运行中心所有页面都能被自然语言改布局或改功能。
- 自定义页面的 AI patch 只作用于大屏/报表 spec 的受限字段；不生成任意前端代码、不改主题、不碰连接凭据。报表编辑器只承载单个 widget，多组件/改 type 会被拦截并要求去大屏通用编辑器；未接 AiApproval，当前凭 preview 确认 + 草稿显式应用 + 版本 CAS 保障。
- 自定义页面 SQL 仍**没有表级白名单或列级脱敏**；只做到权限/只读事务/超时/行数限额/参数上下文防注入。连接本身能看的数据范围仍依赖数据库账号与连接配置。legacy 页面共享模型与首次写入补基线是兼容策略，非按用户精细共享。
- 后台自动化测试覆盖了权限和失败路径；真实线上只用了管理员账号走 UI，没有用真实非管理员账号复测只读筛选/禁止编辑。二进制文件（DOCX/PDF/PPTX）改稿重写与失败恢复由单元测试验证，线上实机改稿验证的是 Markdown 产物；未验证重生成后的 PPT 版式视觉保真（PPT slides 由 Markdown 重解析而不是保留 PPTist 人工手改）。
- 验证基线仍有 122 条既有 Vue 类型错误（本次没有新增），项目没有因此变得完全类型干净。