# Self Controlled 下一阶段：专家 · 文档 · 学习中心 · 新账号 · 样式

日期：2026-12-18　状态：本轮范围已实现、上线并验收　基线：`c2a7082`（P0 + P1/P2 已上线）

## 1. 用户目标与范围

用户要求（2026-12-18）：把 Octop 的专家逻辑以及 harness 运行逻辑的可迁移部分接入 Self Controlled；先导入「小办」专家，之后可以用本项目的专家 + 技能生成各种文档；把「新开账号」写进计划；学习中心新增「AI 开源项目学习」，为 Octop 与 DeerFlow 写完整的运行逻辑、底层支撑、能力文档；过一遍整个项目的样式与 AI 页面操作逻辑，先写完整计划，再按计划实现、验证、上线并提交。

本轮落地五件事：
1. 原生只读专家注册表（首个内置「小办」），版本/来源可追溯；
2. 可下载的文档产物：小办/技能可以在对话内生成 Word、Excel、PPT、PDF、Markdown；
3. 学习中心「AI 开源项目学习」分类及 Octop、DeerFlow 两篇深度文档；
4. 新开账号的开通、首次改密、最小权限和受限账号验收路径；
5. AI 相关页面（运行中心、悬浮助手）的层级、响应式、可访问性和操作反馈修正；其他页面形成问题清单并修安全的小范围样式缺陷。

不碰：Octop 的 admin JWT/密钥、托管连接器、Shell/文件系统工具、私有技能脚本、任意代码执行、原样搬运 LangGraph 依赖。不做向量 RAG、长期记忆、向量索引、多租户组织体系、通用可视化工作流编辑器（列入路线图，不在本轮）。

## 2. 已确认的基线

- P0：原生只读工具循环、`/api/v1/ai/chat/stream`、AiRun/AiRunStep、权限重验与限额。
- P1/P2：版本化技能、权限过滤知识库与 citations、run 筛选/评测、团队顺序只读、定时任务、审批 + 租约 + 栈式回滚。最近测试 49 passed（SQLite）。
- `ai.chat` 现有 view/write/approve；`report.tools.use` 是工具入口；管理员以 superuser 处理。
- AI 悬浮助手的工具/审批/引用已在生产验收；运行中心 `/ai/agent` 六个页签上线。
- 当前缺口：AiRun 只有 skill 的 SSE 临时元数据，没有持久化专家/skill 版本上下文；没有文档产物实体和下载鉴权；知识库只有文本。

### 2.1 小办的 live 证据（不是猜测）

Octop 生产容器为 `guoyan-zhihui:1.0.5-es-templates-picker-scrollfix-457fd52e`，工作目录 `/app`，`/opt/octop/data` 挂载到 `/data/.octop`。`/data/.octop/expert_market/office-automation` 确实存在：manifest.json、SOUL.md、IDENTITY.md、USER.md、avatar.png，以及 docx/xlsx/pptx/pdf/file_reader/news 技能文件。

已从生产只读导出到工作区 `.tmp/xiaoban_core_extract/office-automation/`，关键哈希：
- SOUL.md SHA-256 `1e05490a254dbe7b8f1164eaa52cf05257c8c570b592aa9cef04c93e6c55db4a`（1443 B）
- IDENTITY.md SHA-256 `820229992cb6bae7449c000ac48cee3a76d10d237be943dfe64dc5dd7884e31d`（1345 B）
- manifest.json SHA-256 `b44d1087878d67742c8fc941bc5f8b3361392336b9782ddf3f0bc0e534482e63`（6007 B）

id=`office-automation`，version=`1.0.0`，显示名「小办 · 办公自动化」，6 条快捷提示（Excel 数据处理、编辑 Word 文档、制作 PPT 演示、PDF 提取与处理、整理会议纪要、生成周报日报）。SOUL 的人设是高效、有条理、重视交付；不捏造数据；会议/周报可做。原 SOUL 的 xlsx/docx/pptx/pdf 脚本、file_reader、news、task_examples 定时示例和本地文件路径能力在 Self 中没有等价运行层，不能虚假承诺；本轮改写为真实可用的原生文档工具说明。USER.md 与 IDENTITY.md 内容相同，不作为用户记忆。

## 3. 迁移决策：迁移什么，不迁移什么

| Octop 概念 | Self 的原生落地 |
|---|---|
| expert manifest + SOUL/IDENTITY 人设 | `AiExpert` + `AiExpertVersion`：人设、交付规则、快捷提示、来源与哈希；只读注册表 |
| 专家默认办公技能 | 内置只读的 `AiSkill`（如 office 文档工作流），仍走既有 skill allowed_tools 与 run 内约束 |
| octop-harness 的模型→工具→观察循环 | 复用现有 `run_agent_events`：4 轮/每轮 2 工具/总 8 调用、10s 工具超时、16KiB 截断、单用户并发 1；不装 octop-harness/LangGraph |
| skills / 工具清单 | 复用 P1 的版本化技能、allowed_tools 交集、每次执行重开 User 重验；新增文档工具走同一白名单 |
| 会话记忆/中间步骤 | 复用 AiConversation/AiMessage/AiRun/AiRunStep，本轮再持久化 run 的专家与技能快照 |
| 审批/团队/定时 | 复用 P2 的审批→执行→回滚、顺序团队、AiSchedule，不新增平行机制 |
| Octop 文件系统/Shell/浏览器/新闻抓取 | 不迁。没有等价安全边界，不开放任意路径、命令、网络 |
| Octop admin JWT、共享 MCP key | 不迁也不打通；Self 每次请求只认自己的用户和权限，不把 Octop 凭据写入数据库或上下文 |

所谓 harness 逻辑的迁移是**语义和边界**：明确的 system/persona、工具白名单、可观察步骤、失败可回传、上下文有界、证据持久化。不是把第三方运行时或外网连接器装进来。

## 4. 数据模型与接口合同

只增新表（沿用 startup `create_all`，不 ALTER 旧表）。所有新 API 在 `/api/v1/ai`，沿用 success_response code=0 与权限错误 4003/4004。

### 4.1 专家与 run 上下文

`AiExpert`：id、code（唯一）、name、emoji、tagline、description、welcome、instructions、quick_prompts(JSON)、default_skill_code、version、source、source_version、source_hash、enabled、builtin、sort_order、create/update_time。
`AiExpertVersion`：expert_id、version、snapshot(JSON)、create_time；(expert_id, version) 唯一。创建/升级内置专家时写快照，历史不覆写。
`AiRunContext`：run_id 唯一、conversation_id、user_id、expert_code/name/version/hash、skill_id/code/name/version、allowed_tools(JSON)、create_time。run 开始后持久化；以不可变快照解释「哪一版专家+技能+工具集」产生了这次回答。

- `GET /ai/experts`（ai.chat.view）→ `{items,total}`；返回 id、code、name、emoji、tagline、description、welcome、quickPrompts、defaultSkillId、defaultSkillCode、version、source、sourceVersion、builtin → 不返回内部 instructions。
- `POST /ai/chat/stream` 增加 `expertId`。仅 enabled 专家；不存在的 expert → fail_response。用户没有传 skillId 且专家有 default_skill_code 时，后端解析该技能并让本轮 allowed_tools 只来自它；显式 skillId 优先。未知/越权技能仍按旧规则拒绝。
- run_start 增加 `expert` 摘要（id/name/emoji/code/version）；skill 字段保持。`GET /ai/runs/{id}` 与 `GET /ai/conversations/{id}` 的 assistant 消息增加 `context`: `{expert,snapshot skill,allowedTools}`（旧数据为空）。不改变已有 delta/tool_start/tool_result/error/done 字段。
- 管理端不开放专家编辑/导入上传接口（避免把未审核文案直接变系统提示）；下一阶段若要导入，加入管理员审核 + 版本 + 清理预览。

### 4.2 文档产物（用户私有、需鉴权）

`AiArtifact`：id、user_id、conversation_id、run_id、title、filename、format、mime_type、size_bytes、sha256、content(LargeBinary)、create_time。仅所有者（或管理员）可读；不落公开静态目录。每用户 24h 文档数量/总字节上限（计划 40 个、20MiB；服务端强校验）。

- 新只读语义工具 `generate_document`，参数：`format`（docx/xlsx/pptx/pdf/md）、`title`、`content`（Markdown）。返回 JSON：`artifactId`、`filename`、`format`、`mimeType`、`sizeBytes`、`downloadUrl`（逻辑地址 `/api/v1/ai/artifacts/{id}/download`，下载仍需 Authorization）、`note`。
- docx/pptx/pdf 复用 `app/core/exporter.py`；md 写 UTF-8；xlsx 新增基于 openpyxl 的轻量 Markdown 标题+表→工作表映射（没有表格时用两列表「章节 / 内容」，不承诺图表/公式）。
- 内容 1–30000 字符，标题 ≤120，最多生成 3 个文档/run（复用每用户单 run 锁）；产物 ≤5MiB，文件名净化且中文可下载。用 sha256 去重非必需。失败不创建半成品。
- `GET /ai/artifacts?scope=all|mine&limit=` → `{items,total}`（普通用户强制自己，管理员可 all）；`GET /ai/artifacts/{id}/download` 检查登录+所有权（管理员同样只读），输出正确 Content-Type 与 RFC5987 `Content-Disposition: attachment`。
- 文档产出的参数/结果保留在 AiRunStep；刷新仍能找回归档；流式 tool_start/tool_result 出现文档卡片时可点击下载。下载失败有明确中文提示（不是空白页）。
- 文档生成不是业务写操作：不调用问题/主机权限，不审批业务写；但会记录成工具步骤并受上述 auth/配额限制。任何模型输出的 Markdown 只当排版内容，不执行任何公式/宏；xlsx 不写外部链接/宏。

## 5. 新开账号与权限（把这一项写进计划并做成可验证路径）

使用既有的「系统管理 → 用户管理」/管理 API 开通账号（不新造公开注册流程，不开放匿名注册）。标准流程：
1. 管理员用 `/api/v1/biz/admin/users` 创建账号，设置真实姓名与明确角色（禁用/默认角色不许提升为 admin）；账号初始 `must_change_password=True`，移动端/聊天不外传长密码；
2. 首次登录只允许获取自身信息、权限码、改密与退出；必须改密后才能访问业务路由；
3. 最小权限角色：只授予 `ai.chat.view`（调用 AI）、`ai.chat.view` 读取自己的会话、需要的 `study.doc`（学习中心）与 `report.tools.use`（只读工具）。不授予 `ai.chat.write/approve`、`host.*`、`system.*`；不授予 `report.tools.use` 时无任何工具；
4. 新账号的验收：登录 → 被强制改密 → 看 AI 运行中心仅自己的 run/会话 → 专家列表 → 只读工具 → 生成并下载文档 → 负面测试看不到他人会话/未授权工具/未授权 admin 菜单；
5. 加固已有缺口：当前用户依赖必须拒绝 `status != 1` 的禁用账号，权限计算跳过 disabled 角色；登录也拒绝禁用账号。公开注册默认仍维持原有可用性但不给 admin。至少加一个非管理员角色+临时账号的线上验收。

本轮不在计划外承诺外部邀请邮件/SSO/多因素认证；它们在后续路线中，不属于本次改动。

## 6. 前端与 AI 操作逻辑

- 悬浮助手：
  - 新增专家选择（不选 = 普通助手），默认显示 emoji/名称/简介，选择「小办」后可展示 6 条快捷提示；空会话可点击填充，不自动发送；
  - 技能和专家可组合，默认技能在未显式选技能时由后端解析并在历史/run_start 中显示；不要把专家当成权限；
  - 历史与消息显示专家徽标/上下文；文档工具完成后直接展示「文档已生成」卡片 + 下载按钮（fetch blob→保存），失败提示重新生成；
  - 现有审批、工具折叠、citations、删除、后台生成、滚动跟随不能回退；空状态/加载/流式/出错都要有可读提示和无障碍可聚焦。
- AI 运行中心：新增专家可见面板（版本、来源、快捷提示、默认技能、只读说明），运行详情显示专家/技能上下文；增加文档产出列表（范围本人；显示格式、大小、时间、下载）。保持 URL tabs 可分享，窄屏 tab 可横向滚动而不溢出。
- 视觉方向：沿用当前 Vben/Element Plus 主题 token；AI 页避免大面积原始蓝紫渐变、硬编码白底黑字、超大圆角和过密边框；统一间距、文字层级、按钮主次、空态、焦点环、hover/disabled、加载骨架；亮/暗色都要可达对比，<=760px 单列，无横向溢出。
- 全项目样式审查：逐路由检查布局、溢出、间距、对比、可聚焦、暗色和移动端；先记录到 `docs/design/2026-12-18-style-audit.md`（路由/问题/优先级/是否本轮修复），只实施低风险且高收益的样式修正，任何行为改动必须有验证。

## 7. 学习中心「AI 开源项目学习」

- 分类硬编码新增「AI 开源项目学习」；新增两篇唯一 slug/title 的文档（插入 `biz_learn`，不覆盖用户已有笔记）。
- 文档 1《Octop 深度拆解：专家、技能与 Harness 运行逻辑》：定位/架构分层、expert manifest→SOUL/IDENTITY、技能打包、octop-harness 的循环/工具调度/上下文/状态、与 LangChain/LangGraph 的关系、能力边界与部署依赖、安全边界（审批、沙箱、凭据）以及移植到 Self 的映射。
- 文档 2《DeerFlow 深度拆解：多智能体研究流程与底层支撑》：Tavily/检索/规划/子代理/报告、LangGraph 节点、消息与状态、工具调用与制品、配置依赖、能力与限制、与 Self 专家/团队的关系。
- 两篇都要有：来源版本/文件/许可（Octop 源仓 MIT；DeerFlow 2.3.0-dev root LICENSE MIT；实际部署镜像与源版本差异）、原理图（Markdown 表格/文本框图优先，不依赖不支持的 mermaid 插件）、关键流程、可检查文件路径、术语表。不得声称验证过源码未证实的运行行为。
- 来源文章存仓库 `docs/learning/ai-open-source/`（可审计），发布进库的副本通过幂等 seed 完成；tags 加 `AI开源项目学习`。前端加载现有的 500 条限制无影响。
- 不改学习中心的 MD 渲染为 HTML；不嵌外部脚本/不加载未知远程图片。

## 8. 验收矩阵

| 项 | 验收标准 |
|---|---|
| 专家列表 | 管理员/有 ai.chat.view 的用户 GET 见内置小办版本 1；无权限 4003 |
| 专家调用 | 选择 office-automation 发 agent 请求：SSE run_start.expert 有值；run 详情/会话 context 存 expert+skill 版本；显式 skillId 优先 |
| 文档生成 | 真模型经 generate_document 生成至少 docx 和 md；GET 下载鉴权正确，字节非空，sha256 一致；非所有者拒绝；office 技能 allowed_tools 不泄漏写工具 |
| 回归 | 原有 49 个后端测试 + 新测试全过；普通 chat 不带 expert 仍保持原行为；审批/团队/定时不受影响 |
| 账号 | 临时受限账号：禁用账号 token 被拒；first-login 强制改密；看不到别用户会话；无 tool 权限得不到工具；允许只读工具+文档；清理验收账号 |
| 学习中心 | UI 有新分类、两篇正文能打开且不丢格式；idempotent seed 重复运行只一条；来源/许可/日期完整 |
| 样式 | 全项目审计表已落盘；AI 页面 1440x900 与 720x900 无横向 body/抽屉溢出；light/dark token 正确；console 0 新错误 |
| 交付 | 构建成功、线上冒烟通过、提交推送 GitHub main，计划文档补最终证据 |

## 9. 实施顺序、回滚与风险

1. 后端先加模型/种子/文档工具/API/run context（一个分区，避免与旧 flow 冲突）；
2. 前端并行做 assistant 专家+文档卡与运行中心专家/文档面板（复用 api/ai 类型），保留旧协议；
3. 学习中心两篇文档先写草稿并 seed；样式审计并行收表，最后合并低风险修正；
4. 测试 -> 独立复审 -> 构建 -> 备份 -> 部署 backend/frontend -> 用临时受限账号做线上端到端 -> 清理验收账号/数据（保留文档与内置专家）；
5. 服务器部署前备份；后端只增长新表不改旧列，前端可回滚旧 dist；无外部服务变更；任何失败回滚到 c2a7082 产物。

风险：模型调用文档工具参数过大/超时→设上限并回传错误；xlsx 内容格式不确定→只支持 Markdown 表；旧客户端不传 expertId→不影响；skill 更新后旧 run 的 context 仍能解释所用版本；create_all 只负责新表，生产先 inspect 确认表名未占用。

## 10. 后续路线（本轮不做）

- 专家给管理员上传/编辑 + 审核预览（带来源/许可证/版本 diff）；
- 向量 RAG/文档解析、评测增强、长期记忆；
- 更多审批写工具与外部通知重试；团队并行/团队写权限；
- 完整的账号邀请、邮件、MFA、token 版本吊销。

## 11. 本轮实施记录（2026-12-18 完成）

- [x] 代码与测试
  - 专家与文档：新增 `AiExpert` / `AiExpertVersion` / `AiRunContext` / `AiArtifact` / `AiDocumentUsage`，种子写入 Octop 生产 live 导出的 office-automation「小办」v1.0.0（SOUL 哈希 1e05490a…）；3 个内置技能 + 小办默认「办公文档工作流」；`GET /ai/experts`、`GET /ai/artifacts`、下载鉴权、文档配额账本。`generate_document` 支持 docx/xlsx/pptx/pdf/md，产物只由所有者/管理员下载；对话支持 `expertId`、expert+skill 版本快照与专家文档 UI。
  - 新账号与安全：首次登录强制改密后才可访问业务路由；禁用账号的已有 token 立即失效；禁用/待改密账号不保留 superuser、AI 工具或调度权限；旧共享 `SC_MCP_KEY` 身份映射已停用，MCP 只认真实用户 Bearer JWT 且工具按当前权限过滤；文档配额用只追加账本，删会话不回退额度。
  - 样式与操作：全项目 59 条业务路由审计落盘 `docs/design/2026-12-18-style-audit.md`；本轮修复 6 个 P1 页（`/ai/chat`、`/ai/settings`、`/report/mindmap`、`/learn/docs`、`/local-ai/learn`、`/local-ai/docs`），并在 playground 补 `useElementPlusDesignTokens()`；思维导图跟随偏好切换 MindElixir 官方 `THEME` / `DARK_THEME`；AI 对话/运行中心加专家、文档、可访问性细节。P2 清单留作后续排期，没有声称全部修完。
  - 测试：独立复审 3 条发现全部修复并复审 PASS；后端全量 `pytest` **67 passed, 809 warnings in 52.78s**（SQLite 离线，测试命令：`python -m pytest tests -q -p no:cacheprovider`）。前端 `vue-tsc` 仍有 134 个改动前既有错误，本次改动文件 grep 0 个错误（`app.vue`、`mindmap/index.vue` 也已复核）；`git diff --check` 通过。
- [x] 构建与部署
  - 后端 2026-12-18 上线（复审通过后的 reviewfix 版）：备份 → `docker compose -f docker-compose.server.yml build backend && up -d backend` → `self_backend Up`、`/docs` 200、启动日志无 Traceback；生产 PG 已确认新表与索引（含 `ai_document_usage`、现有 `ai_run` 索引）。
  - 前端最终入口 `http://self.liushihao.top/jse/index-index-DGkSAkf2.js`（206,975 B，SHA-256 `7a0c761efae1c935d04acd3229ef58c6fc5bdbd44c37928e266ae7ac7f6787a5`），dist 742 files / 39,956,104 B；备份、`nginx -t`、reload 后公网 index 200（2486 B）且公网 entry 与本地 hash 一致。回退包：`/opt/self-controlled/backups/frontend-before-ai-expert-themefix-final-20261218142536.tgz`。
- [x] 线上验收与清理
  - 管理员：真模型选用「小办」默认办公技能 → SSE `run_start` 有 `expert` + skill 版本、`tool_start generate_document` → 生成 DOCX 36,953 B，sha256 与实际下载一致、ZIP 有效且含验收 token；run/context 与 assistant 消息快照一致，下载为 `application/vnd.openxmlformats-officedocument.wordprocessingml.document` + nosniff/no-store/attachment。
  - 受限账号：临时角色仅 `ai.chat.view`、`study.doc.view`、`report.tools.use`；首登被强制改密，无写/审批/主机工具，无法读他人 run/artifacts/conversations；真模型成功生成并下载 MD（169 B，sha256 一致）；旧 MCP `tools/list` 只返回权限内工具，`tools/call list_hosts` 被拒绝；禁用账号后旧 token 立即 401。验收账号/角色/会话/文档及配额账本探针已全部清理，基线复核：conversations 10、runs 3、artifacts 0、experts 1、skills 4、learning AI开源 2、users 8、roles 5。
  - 学习中心：`/learn/docs` 出现「AI 开源项目学习」2 篇，Octop / DeerFlow 正文、来源与许可可读；重复 seed 幂等，保留已有学习笔记。
  - 样式最终复核：最终入口 `DGkSAkf2` 下 1440×900 与 720×900 七个重点页（`/ai/agent?tab=experts`、`/ai/chat`、`/ai/settings`、`/report/mindmap`、`/learn/docs`、`/local-ai/learn`、`/local-ai/docs`）无文档级横向溢出、主背景 `rgb(20,22,26)`、可见纯白 (>245) 背景元素 **0**；`--el-bg-color rgb(28,30,35)`，MindElixir `DARK_THEME` 自动生效；切回 light 后 `--el-bg-color rgb(255,255,255)`、MindElixir `Latte`、主背景 `rgb(241,243,246)`，dark→light→dark 的实时切换通过；1440 light 下 8 个 AI 运行中心 tab 均可选且无溢出，最终浏览器 console **0 条消息 / 0 error**。P2 清单与「未全量复测 59 路由」的限制保留在审计 §11。
- [x] 提交/推送
  - 本轮交付提交 **`82d6d541e1e4c5ea72cf98d605b7c5f89c515c04`**（50 files，+6008/-241）：代码、测试、计划、学习文档与审计记录一并提交；随后仅追加本行并推送到 `origin clean-main:main`。推送经临时服务器 SSH 动态转发，未写入仓库或日志。
