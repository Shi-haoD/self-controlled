# R10：Octop 上游同步只读审计（v3 第 0 步）

- 审计时间：2026-12-22（Asia/Hong_Kong）。对象：Self C:/gitHub/self-controlled；参照仓 C:/code/Octop。
- 方式：只读 git 对象、实际源码与依赖元数据。没有改 Self/Octop 代码、依赖或配置；没有 fetch/reset/add，没有 commit/deploy，没有运行测试/模型/浏览器，也没有安装软件。唯一写入为本报告。
- 证据约定：Octop 相对路径相对 C:/code/Octop；Self 路径相对 C:/gitHub/self-controlled。以本地源码/行号为准，不把 CHANGELOG 或 commit 标题当作能力证明。

## 0. 结论先行

1. **同步已合入，不是待审的 staged 变更**：当前工作区干净。相对旧基线是 70 个提交、558 个文件、+42431/-5944。它同时包含 octop-harness 版本能力、Octop 网关/控制面、桌面和插件，不能整包合并。
2. **最优先的是 K1：把 R6 的轮次终态、用量诚实度、幂等归属接到 Self 自己的 trace。** 上游 1265a3ea 把 stopped、limit_reached、provider error 等分开，并标 usage_state=known/partial/unknown；Self 目前把大多数非成功终态压成 error，无真实 usage 时又按字符长度估算，两者都需要改口径。
3. **原生断点续跑真实存在但边界窄**：harness 1.0.16 + Octop 策略只恢复「可验证的单个待执行 model 节点」的 LangGraph checkpoint；默认自动次数为 0；瞬时模型失败、未外发部分文本、次数/退避/资源指纹都有约束。Self 现在 checkpointer=false、未传恢复参数。应升级实验、默认关，先手动；不能直接开自动续跑。
4. **R9 是另一条大线**：父子分块、按库配置与护栏、逐页 OCR、FTS/PG 关键词+RRF、诊断 hit-test、网页 Markdown 快照都有价值；但都依赖 Self 现在没有的文档—分块—索引—来源模型。先补基础数据模型 K3，再考虑 K4/K5/K6/K7。
5. **电脑操控、Tailscale、ACP runner、RAGFlow/WeKnora 写入、E2B 自定义沙箱不建议本轮迁/启用**：它们增加宿主权限、真实桌面/私网可达、外部执行/写权限或数据外发，不是 v3 最小闭环的阻塞项。

## 1. 已看状态与基线

| 对象 | 复核结果 |
|---|---|
| Self | HEAD **aca138f1c714b15334a7447ee51b5b43a0638d74**；写本报告前 git status --porcelain=v1 为空。ai-runtime 依赖 pin **octop-harness==1.0.15**（ai-runtime/requirements.txt:58）。 |
| Octop | 分支 **sync/upstream-1.0.3b14**，HEAD **6879914cee073cb4df8ce81f707d9bf8d45d42c0**，2026-12-22 14:04:07 +0800，标题 merge: sync upstream v1.0.3b14；porcelain 为空。 |
| 合并父提交 | 旧基线 **5a4e471951e97090b54bf957f9144fb16ee07381**（2026-12-17 15:02:54 +0800）和 tag v1.0.3b14 解引用后的 **5f4f620c…**（2026-12-21 23:18:24 +0800，release/1.0.3b14 merge）。git cat-file -t v1.0.3b14 是 tag；原 tag 对象为 afa4238a…，不是 commit。 |
| 差异 | 5a4e4719..HEAD：**70 commits（62 非 merge）**，**558 files changed, 42431 insertions, 5944 deletions**。旧计划说 HEAD 仍 5a4e4719、约 549 staged、+42157/-5884，已过时。 |
| 版本 | Octop pyproject.toml:7 project version=**1.0.5**；同文件 :24 要求 **octop-harness[all,cubesandbox-native,remote-backends]>=1.0.16**；:28 **octop-gateway>=1.0.8**。uv.lock:2886–2934 一带锁 gateway 1.0.8、harness 1.0.16。分支/tag 的 1.0.3b14、pyproject 的 1.0.5、harness 1.0.16 是不同版本维度，不能从 tag 名猜已锁版本。 |
| 安装环境 | C:/code/Octop/.venv 的 importlib.metadata：**octop-harness 1.0.16、octop-gateway 1.0.8**；site-packages 有 octop_harness。只读元数据和源码，未运行它。 |

本次读了计划 §0.6、§5 R5、§6 R6、§7 定位、§9 R9、§10 R10；读了 R6 实际源码 turn.py、processor.py、manager.py、usage_record.py、db/repos/usage.py、迁移 032、已安装 harness protocols/langgraph.py；读了知识库 chunk/index/retrieve/parse/ocr/web/ssrf_guard/service/jobs 等；对高风险功能读提交说明与核心代码。未逐行审完 558 个文件。

## 2. 上游更新摘要：修复 vs 新功能

### 2.1 层与可迁移性

| 层 | 证据 | 判断 |
|---|---|---|
| octop-harness 库能力（独立包） | 14c2a62d bump harness 1.0.16；已安装 octop_harness/protocols/langgraph.py:206 supports_model_resume=True，:208–325 checkpoint 查找、on_model_failure、resume_checkpoint、turn.retrying 与剩余递归预算。 | 断点续跑是库能力 + Octop 控制面策略。只能确认 1.0.16 有；没有装 1.0.15 对比，不能把每个符号断言为新增。 |
| Octop 控制面/网关 | turn.py、processor.py、manager.py、trajectory、usage、migration 032；knowledge jobs/service/index/retrieve/config；hitl。 | 依赖 Octop 线程/轮次库和自身状态；去 Self 要改 AiRun/DTO/生命周期，不是换包得到。 |
| 控制面 UI/产品 | 主题、插件 apps、邀请模板、布局、升级版本显示、context 用量条、桌宠/star 引导等（dashboard/src、desktop）。 | 与 R5/R6/R7/R9 核心不一一对应，优先级低。 |
| 依赖宿主/外部服务的插件 | RAGFlow/WeKnora 写入、Tailscale、电脑操控、ACP runner、E2B-compatible 沙箱、CLS。 | 单独立项和威胁评估，不随大提交顺风车迁入。 |

### 2.2 值得记住的修复（不是新功能）

- **9aaf4908 后端策略绕过修复**（6 files,+289/-16）：src/octop/infra/agents/manager.py 增加 _assert_backend_types_allowed_for_row、_authorized_backend_spec_for_row 并用于 update/start/resolved/reload 等；update 时保留 previous backend；resource_policy.py 把缺省/空 backend 视为 local_shell 检查，堵住清空 backend 逃 allow-list。它是 Octop 自身用户策略模型的修复，不会自动保护 Self。代码见 manager.py 约 1370–1440、1569–1582、4774–4843、5087→5124、5253、5586。
- **a25f8447 浏览器截图路径修复**（5 files,+292/-5）：src/octop/infra/utils/browser_media.py:107–174 resolve_agent_screenshot_path 拒绝 ..、空字节、越界，resolve 后必须仍位于 workspace；agents/middleware/browser_profile.py:64–78 仅 screenshot/snapshot 强制转换并拒错。Self runner 当前没开 browser，不自动受益。
- **79084e14 删除提供商前检查全引用**（21 files,+1027/-56）：api/routers/providers.py:664– 改用 agents/providers/references.py collect_provider_references，覆盖 agent providers/default_model、知识/记忆槽位、proactive-care pins 等；用户首选模型清理而不阻塞。Self 配置结构不同，应借测试/规则，不是自动已有。
- **2f79acc6** 登录失败统一 INVALID_CREDENTIALS（含 LDAP）；**8e660ae5** gateway 对 octet-stream 图片嗅探 MIME；**f76b7de8** 同文档索引串行化；**ceab7124** 图抽取失败 passage 的 180s 超时与重试统计。
- **f93c2b5e** 升级后显示 live 安装版本；**404385bd** 桌面拖动；**c2ca8e33** 浏览器坐标；**79553128** Linux root-home 工作区；**03d3a1e7** sandbox 虚拟根下载预览；**7ff15c70** 重建 embedded runtime；**04271a3e** 去掉 composer 上方重复 token 总数。均为外围稳定性，不是 Self 当前阻塞。
- **同文档索引锁** f76b7de8 的 jobs.py:33–54 用 (event loop,kb_id,doc_id) lock 且取消时等 executor 收尾，是 R9 索引队列必学原则；Self 尚无索引队列。

### 2.3 新功能（按线归并）

- **会话真实性与恢复 1265a3ea**：轮次终态、usage outcomes/usage_state、trajectory turn、模型 checkpoint 恢复。
- **知识库**：e3566394 子片段+父组预览；741ea88d 按库分层配置、检索护栏、逐页 OCR；c68ee760 关键词/混合 RRF；4589319c 检索诊断/hit-test；9dc30564 网页→Markdown 快照；d9fb8b96 切片/嵌入共享（主为图抽取）；f76b7de8 索引锁；95ed4387 稀疏 XLSX 修复。
- **R7/UI**：aba0637a 只是 IM 后续问答卡片、进度/多选、过期点击（approval_prompt.py、coordinator.py、format.py、store.py 等；基线 format.py 已存在 ASK_USER_TOOL_NAME='ask_user_question' 与 is_ask_action_requests，因此原生审批/问答不是本次才有）；773b041f 压缩后刷新 usage 并加 manual compact；04271a3e 一行重复显示修复。插件主题/邀请/star 不属核心。
- **外部/宿主**：e435ee9b、fbb7a73c、1794f26b 电脑操控/远程桌面/自动安装；20bd3797 Tailscale；55575cfe 增加 DeepSeek Harness ACP runner；1e93b457 E2B-compatible 自定义沙箱（后续 0b53dc38、20f603af、a7946f6c）；a5eec3a5/06b0d3ca CLS；ab634741 RAGFlow/WeKnora ingest_text。
- **管理产品**：01b94ab7 插件 apps、9f6bed49 主题、eba97305 邀请选模板、807d8619 邀请后 star、513e73f5 作者元数据等，不纳入本轮核心。

## 3. 候选台账

### 3.1 R5/R6：会话终态、用量、断点续跑

| 候选与建议 | 来源/文件:行 | 层 / Self 现状 | 用户价值 | 安全、成本、工作量 |
|---|---|---|---|---|
| **K1 现在做（先做协议适配）**：轮次终态信封 + 用量诚实度 + 幂等归属 | **1265a3ea**（53 files,+1430/-71）。src/octop/infra/gateway/process/turn.py:16–39 字段；:62–105 finish 区分 done、stopped→aborted/user_cancelled、GraphRecursionError→limit_reached、error 原因 provider_error/stream_chunk_timeout/connection_error/execution_error；设 usage_state unknown/partial/known；:107–112 的 turn 事件剥内部字段。processor.py:1656–1753 保存/终态/用量。usage_record.py:300–341 record_turn_usage；db/repos/usage.py:224–230 expected_turn 比较，旧 finalizer 不覆写下一 turn；migrations/032_turn_result.sql 的 turn_id/outcome_json。 | **Octop 控制面**。Self：ai-runtime/app/runner.py:450–518 只处理 token/usage/tool_call_chunk/tool_result/hitl_required 等、未知事件丢弃；:545–566 末端主要 success/error；backend/app/services/ai_runtime.py:713–768 非成功 done 全落 error，丢 finishReason 区分；:800–811 无 usage 有正文时用字符长度估 tokens（estimated 标志）；models/ai.py:180–217 无 finish reason/outcome/usage_state。 | 高：R6 要求取消/超时/失败/上限各自可见，R5 要未知写未提供而非 0；可解释为何失败、重试还是改预算，不再只剩 error。 | 成本低-中：Self DTO/持久字段、事件映射、UI 文案；无新外部服务。先定语义：partial/unknown 不能折成 0；估算不能冒充真实逐轮 token；旧记录标旧不补造。含幂等写入（同 turn_id/expected_turn 检查、seq 或等价去重）。 |
| **K2 适配后做（默认关，先受控实验）**：模型级断点恢复 | **1265a3ea + 14c2a62d**（harness 1.0.16）。已安装 .venv/Lib/site-packages/octop_harness/protocols/langgraph.py:206 supports_model_resume=True；:208–252 只认可单 pending model、无 interrupt、无任务错误、metadata octop_turn_id/step 一致的 LangGraph checkpoint 并校验期望输入；:254–325 on_model_failure、resume_checkpoint、turn.retrying、剩余递归预算。Octop manager.py:2410–2470：自动重试须 transient_model_failure、未发送部分输出、非 stopped、次数 min(10,max(0,attempts))，缺省 0，还会看模型健康；manual 校验上一 turn owner/thread/can_resume/checkpoint；processor.py:1656–1753 保存字段/owner/指纹；turn.py can_resume。 | **库能力 + Octop 策略**。Self：ai-runtime/app/runner.py:126–174 checkpointer=False、model_retry_enabled=False；:388 直接 agent.stream(chat_request)，无恢复参数；:225–566 自建轮次/工具/超时上限，终点报 error；无 checkpoint/恢复记录。 | 长期高价值：长报告遇到瞬时模型故障少重跑，手动可重试失败轮次。**只是模型 checkpoint，不是任意工具失败恢复、不是 managed agent，也不是 R5 的 S0–S6 阶段恢复。** | 高/中-大工作量：锁精确 harness 升级、checkpoint/事件适配、SSE 幂等、新持久字段、取消/再失败终态、审计；重复模型/工具/计费风险要限次。Octop 资源指纹仅 agent_id/thread_id/user/allowed_tools/skills/mcp_servers/conversation_mode；未含完整提示词/工作区/模型快照，Self 须自己加 hash 冻结，满足 R5「提示词没改且快照有效」。不默认自动、不先上生产。 |

补充：上游 usage_record.py:216–255 UsageTracker、:300–341 按 turn 聚合，无法据此推断每模型轮/每阶段实际 token。若 R5 需每步真实 token，仍须来自逐事件实际 usage，缺失留 NULL，不能从总数分摊。

### 3.2 R9：知识库闭环

| 候选与建议 | 来源/文件:行 | 层 / Self 现状 | 用户价值 | 安全、成本、工作量 |
|---|---|---|---|---|
| **K3 适配后做（R9 基础）**：子片段索引 + 父组 + 同文档串行 | **e3566394**（16 files,+501/-70）：knowledge/chunk.py:84 Unit、:168 units(text,size,overlap)；:195–226 按标题/条目/主题/大小切、保留 shared section；knowledge/index.py:280 semantic_group；dashboard KnowledgeBases/SegmentPreview.tsx:79+。**f76b7de8** jobs.py:33–54 串行锁。 | Octop 知识库控制面。Self models/ai.py:277–290 仅 AiKnowledgeDoc 全文；ai_tools.py:833–866 ILIKE %q% 匹配 title/source/content/tags、preview=content[:300]、citations 仅 docId/title/source；无分块/embedding/page/source/状态。 | R9 要片段级引用/原文可点；小片段召回准、父组给上下文；并发重建不串写。 | 中工作量，必须新增文档/片段/位置/索引状态表与迁移；语义切分、中文边界/大小/overlap 要测。无外部服务。无索引先做 K4/K5 收益有限。 |
| **K4 适配后做（索引后）**：按库分层配置 + 检索护栏 + hit-test | **741ea88d**（20 files,+1804/-122）：knowledge/params.py:11–19 默认 chunk800/overlap120/K8/char_budget6000/vector 等；:21 PDF modes；:194 validate_kb_config；:347 global→KB→override；:371 resolve_kb_config；:328 override 仅查询时校验；Dashboard KnowledgeBaseConfigFields.tsx。**4589319c**（5 files,+959/-26）：knowledge/retrieve.py:47 DiagnosticHit、:81 RetrievalTimings、:101 RetrievalDiagnostics、:136–192 kept/filtered/over_budget/dedup、:194–220 RRF、:337–438 diagnostics/config_override；routers/knowledge_bases.py:1194 POST /{kb_id}/hit-test。 | Octop 控制面。Self 无每库检索参数、字符/条数护栏、诊断、hit-test；只有固定 5 条 ILIKE。 | R9「启用前先检索测试」及可解释失败；能定位阈值/过滤/无嵌入，而不是盲调；字符预算可限上下文成本。 | 先做参数/权限校验，不只搬表单；override 仅当次；ACL/owner；未测试。依赖 K3。小-中工作量；query embedding 仍按真实用量计费，要上限/审计；诊断内容按不可信数据处理防提示注入。 |
| **K5 适配后做（索引后）**：关键词/混合检索 RRF | **c68ee760**（7 files,+759/-80）：knowledge/index.py:121–147 FTS5 虚表+可用性降级/惰性回填；:149 替换索引；:250–304 search_keyword（短词/LIKE fallback、父组聚合）；index.py:316+ 仍在进程内向量；pg_index.py:206–251 tsvector/ILIKE；retrieve.py:194–220 RRF 1/(k+rank) 每组一次；:221–298 vector/keyword/hybrid，阈值仅 vector；params.py:16 默认仍 vector。 | Octop 控制面+存储。Self 无 FTS5/PG 混合索引，现有 ILIKE 只是全文匹配。 | 型号/专有名词/短中文关键词补语义漏召回；混合改善问答命中，默认保留 vector 路径。 | 无新第三方依赖；有索引存储/迁移，嵌入调用要真实计费/上限。非 drop-in：FTS5 可不可用/trigram/unicode，短词或 LIKE 回退可能全表扫描；需 Self 数据 measured P95，停删不召回测试。中工作量。 |
| **K6 适配后做（默认门禁）**：网页→Markdown 快照，来源/刷新 | **9dc30564**（36 files,+1646/-52），pyproject 加 beautifulsoup4>=4.12、markdownify>=1.2.0。knowledge/web.py:21–23 20s/5MiB，:162 normalize_web_url，:237–252 fetch_web_page。utils/ssrf_guard.py:288–332 safe_get_limited 最多 5 次重定向逐跳验证；:242–279 PinnedIPTransport 检查 is_global 且非 multicast；:111–128 只 https/拒私网；service.py:548–569 create_web_document、:571–581 要求 writable KB、:583–599 refresh、:601–664 乐观替换/索引失败回滚；routers add_web_page L1557–1598、refetch L1601–1631。 | Octop 知识库+HTTP worker。Self 无网页快照模型；仅 Tavily 联网搜索，不是同功能。 | R9 需要来源 URL/抓取时间/版本/状态/失败原因/分块预览，可重新抓取。 | 中高风险：需 Self 自己 R1/C3 地址校验，上游代码不是经过渗透证明的 SSRF 防护；DNS/代理/IPv6/重定向要测。用户确认后显式添加/刷新，不自动订阅；只公网 http(s)、限时限字节。新依赖/存储/worker，中工作量。 |
| **K7 观察/按需再做**：逐页 PDF OCR fallback | **741ea88d**。knowledge/parse.py:38–47 乱码/私用区阈值判断，:50–103 逐页抽取标 ocr_needed；:90 per_page。knowledge/ocr.py:81–86 OcrConfig、:127–151 可按需装 pymupdf/rapidocr 等、:268 _MAX_PDF_RENDER_EDGE=2400、:278–396 逐页提取；params.py:21 auto_per_page/text_only/force_ocr。 | Octop 文件解析。Self 无 PDF 导入/OCR/分页模型。 | 混合/扫描 PDF 中文字可读，纯文本抽取为空有价值；保留页码有助引用。 | **高成本/隐私**：本地 OCR CPU/内存+可能装依赖；远端 OCR 会把页面图像发第三方；OCR 关闭/缺依赖时可能仅取干净页，不能静默称全文成功。默认关，明示每页失败原因；页码引用准确性未验。中大工作量。 |
| **K8 不做（外部服务）**：RAGFlow/WeKnora ingest_text | **ab634741**（12 files,+617/-37）；docs/connectors-ragflow.md；plugins ragflow.py:286 _ingest_dataset_id、:326 _start_parse、:356+ ingest。新增 Markdown 文档，若设默认 dataset IDs 限写这些，解析失败仍返回 document_id 但 parse_started=false；WeKnora 同类。 | 外部连接器。Self 没有。 | 把 IM 内容回写知识库，非上传→引用闭环必经。 | 数据外发、远端写权限、共享群误写、外部费用/Auth/健康。应另立 scope 与授权；本轮不做。 |
| **K9 观察**：切片嵌入共享、图超时、稀疏 XLSX | d9fb8b96（16 files,+742/-69）共享语义分段/嵌入（服务搜索+图抽取）；ceab7124（10 files,+100/-11）图抽取 180s 超时，passage 失败计数重试；95ed4387 稀疏单元格位置。 | Octop 图/导入细节。Self 没有图、嵌入、XLSX 知识导入。 | 以后做图/RAG 或扩展导入才有意义。 | 不在本期；图抽取会增模型费用，需超时/限额设计。 |

### 3.3 R7、安全修复与高风险（观察/不迁）

| 候选与建议 | 来源/文件:行 | 层 / Self 现状 | 价值 / 安全成本 |
|---|---|---|---|
| **K10 适配小规则，不搬 IM 模块**：HITL 过期/后续问答 | **aba0637a**（18 files,+788/-53），hitl/approval_prompt.py +128、coordinator.py +87、format.py +63、store.py +19、gateway/process/processor 等。提交说明：点击须匹配 active question；/new、/stop、/cancel 令 open pause 过期；多选/进度 fallback。**基线 5a4e4719 已有 hitl/format.py:14 ASK_USER_TOOL_NAME='ask_user_question'、is_ask_action_requests 等，原生审批/问答不是本轮新增。** | 控制面 HITL；Self 有 AiApproval/AiQuestion（models/ai.py:326–346,438–456）、自建审批问答卡片/轮询（services/ai_runtime.py:256–377）；但 ai-runtime/app/runner.py:450–518 hitl_required→error，:515–518 不支持交互输入，未接原生 HITL。 | 值得把 pendingId 匹配、旧卡片失效等规则用于 Self；无需引入 Octop IM/gateway 表。是否接原生 HITL/如何与现有 DB 存一份 trace 是架构选择；中工作量。 |
| **K11 适配独立小修**：提供商删除前引用检查 | **79084e14**；api/routers/providers.py:664–700、agents/providers/references.py。 | Octop provider+配置。Self 有自身 provider 模型，未全查它是否已有保护。 | 防删除/停用后知识槽位、默认模型悬空；值得 R7 添加引用检查和测试；小改。 |
| **H1 明确不建议迁/启用**：电脑操控/远程桌面 | e435ee9b（59 files,+3430/-27）、fbb7a73c（30 files,+1430/-37）、1794f26b（36 files,+1049/-98）。control/computer_use.py:49 执行 npm install -g；:285–371 安装；:444+ takeover 状态 OCTOP_HOME/run/computer-use.json；control/ocu_launch.py:131–152 设 DISPLAY/DBUS/XDG；新 control/computer_use_session.py 持久 runtime。 | 代理通过 MCP 看屏/鼠标键盘/开应用；宿主权限、屏幕内容/凭据、不可撤销操作、全局 npm 安装/供应链风险。Self 默认禁了相关工具。 | 三连修自动安装/UX/生命周期未消除本质权限；非最小闭环必需。**不做**；要单独授权、沙箱、审计才评审。 |
| **H2 明确不建议本轮迁**：Tailscale 插件 | **20bd3797**（56 files,+4352/-42）。tailscale/download.py:23–24 官方 CDN、:129–188 下载并校验 .sha256；daemon.py:80 启 tailscaled、:150 run_cli、:204 userspace up；manager.py 登录+owner lease；ssh_config.py 写 SSH config/skill，暴露私网。 | 管理员 opt-in 宿主网络插件。 | 改变入/出网边界、长驻节点身份、OAuth、后台上网、供应链；代理可触私网。仅独立评审，不属 R9 普通网页抓取。 |
| **H3 明确不建议本轮迁**：ACP DeepSeek Harness runner 等 | **55575cfe**（15 files,+93/-2）：agents/settings/acp_host.py:232–253 deepseek_harness: command dsh,args acp，npm install -g @deepseek-ai/dsh@latest；:314–332 argv/probe；settings/acp.py:109–112 默认 runner。基线已有其它 ACP runner。 | 宿主外部 CLI/托管代理层，不是 harness 内部模型调用；Self 走自有 runtime。 | 本机高权限执行、文件编辑、外部费用/版本漂移/供应链；非必需，**不做**。 |
| **H4 不迁**：E2B-compatible 自定义沙箱 | 1e93b457（25 files,+1856/-33）、20f603af、0b53dc38、a7946f6c。 | 可选外部执行后端及凭据/SDK。 | 代码/数据出境、外部计费、运维成本；Self 已有自身工具边界，本轮无需。 |
| **H5 不做**：插件 apps/themes、邀请模板、star、CLS | 01b94ab7（52 files,+4652/-176）、9f6bed49（36 files,+3381/-67）、eba97305、807d8619、a5eec3a5、06b0d3ca 等。 | Octop UI/管理面、外部观测服务。 | 与核心闭环无关，投入大；CLS 另有日志外发。安全未深审，不作保证。观察/不做。 |

## 4. 对应 v3 的 R5 / R6 / R7 / R9

| v3 要求 | 上游可借 | 不可混同，Self 仍须自建 |
|---|---|---|
| **R5** 报告 S0–S6：每步状态/错误/真实 usage/提示词快照/可失败重试、未知不写 0 | 1265a3ea 的终态原因、usage_state、幂等 turn 归属、trajectory turn，可用于 R5 步骤状态和用量诚实度；turn.retrying 提供真实重试可见。 | **turn resume 不等于报告阶段续跑**。Octop 无 S0–S6 报告工作流；不能把总 usage 分摊每步；Self 当前字符估算不能当实测。提示词 hash/TTL/一次确认/快照有效性由 Self 做。 |
| **R6** 一权威 trace、轮次/工具/审批问答/理由/预算/工作区，实时历史同视图 | turn 状态分类、逐 turn 持久化、trajectory turn、恢复的 waiting/resuming 信息；hitl 基线可参考。 | Self 仍需 AiRunEvent/统一表/seq 幂等/DTO 投影、工作区 diff、reasoning 摘要字段、完整 queued→…状态。上游未证明提供每模型轮真实 token，也不证明其思考/工作区详情已满足 R6。 |
| **R7** 统一体验、运行中心、能力注册表、提示词分层、MCP/Skills | provider 删除全引用检查；HITL pendingId/过期规则；context 压缩后 usage 刷新可参考。 | 插件/主题/布局/邀请/star 不是 v3 R7 替代；Self 保留自身审批问答/DB，不要重复造 Octop 前端。是否接原生 HITL 要先统一 trace。 |
| **R9** 资料→解析→预览→启用→检索测试→引用；来源/状态/失败、停删不召回、个人隔离、费用 | K3–K7 是服务端知识基础：父子段、配置/护栏、混合 RRF、hit-test 诊断、网页快照、可选 OCR。 | Self 要从零有文档/分块/嵌入/索引状态/来源/worker/审计；上游材料未覆盖课程、服务端笔记/收藏/错题/学习回链，亦未证明 PDF 页码坐标引用或提示注入防护；R9 学习层自建。 |

横切原则：涉及文件/权限时无论是否升级都先吸收 9aaf4908（空 backend 不能绕过 allow-list）、a25f8447（resolve 后仍须在允许根）、79084e14（删前全引用）、f76b7de8（同文档串行/取消收尾）的测试与自建代码；上游修过≠Self 已安全。

## 5. 需要用户选择的候选项

1. 是否批准 **K1** 为 v3 首项小改适配（终态原因、真实/未知/估算 usage 标识、turn 幂等审计），先不整体升级 UI。建议：是。
2. 是否为 **K2** 投入 harness 1.0.16 的受控升级与实验：手动续跑先行、自动重试默认 0，还是暂不升级。建议：锁版本、独立分支、先实验默认关，并设模型费用上限。用户需确认升级窗口和自动/手动策略。
3. 是否先投入 **K3 文档/分块/索引基础**；没有它，K4/K5 只能演示或停在 ILIKE。建议顺序 K1→K2 实验/或并行 K3→K4→K5→K6/K7。
4. 网页快照 **K6**：只公网 https、用户显式添加/刷新、不自动订阅？允许域名/内网例外（建议无）；如何采用 R1/C3 SSRF 校验。
5. OCR **K7**：第一阶段是否只支持可抽取文本 PDF，扫描页明确失败；如开只本地还是允许远端（隐私/费用不同）？建议默认关、按库开。
6. 高风险是否明确本轮排除：电脑操控、Tailscale、ACP、RAGFlow/WeKnora 写入、E2B 自定义沙箱？建议全部排除、后续单独评审，不搭顺风车。
7. R7 HITL：保留 Self 自有审批问答 UI/DB，补原生 runtime 事件/恢复接入（建议）；还是迁 Octop HITL 机制（更大成本/风险）。

## 6. 未核实项 / 审计边界

- 未运行测试、lint、迁移、构建、浏览器或模型；所有建议是实施方向，不是已验证集成。未联网访问 PR/issue/release。
- 未证明 1.0.15 无相关断点续跑细节：只读安装的 1.0.16；升级前应隔离对比旧/新 wheel API/事件并做回滚预案。
- 发布版本标签关系待确认：tag v1.0.3b14、pyproject 1.0.5、harness1.0.16 共存，打包依据不明；importlib.metadata 不等于所有入口同环境。
- 未验证 schema 032/知识库迁移、SQLite/Postgres 双路径、旧数据兼容/回滚、实际升级安装。
- 没有证明每模型轮次真实 usage 可独立取到；turn 聚合 model_calls/input/output token 不是逐轮实测。上游也没有证明可满足 R5 每阶段 usage。
- 知识库效果未测：父组/语义切分质量、中文 FTS/LIKE 回退性能、embedding 大小/费用、停删不召回、OCR 页码/坐标引用真实性、JS 动态页/占位页、动态重定向等。SSRF 只阅读代码，未做 DNS rebinding/代理/IPv6 渗透测试。
- 安全修复仅读相关 diff，未全追所有调用方；插件/桌面/主题安全未全审。Self 的估算 usage 是否有 UI 明确标估算/对报告的影响未全追到 UI；不能说已验证其诚实地展示。Self 其他 provider 引用保护未全查。
- 写报告前 Self/Octop tracked 工作区都干净；唯一新增应为该报告。收到本审计后上游仍可能有他人改动，本报告只对应上述 SHA。

**最终建议**：先做 K1（R6 终态/用量诚实度/幂等），K2 锁 harness 1.0.16 独立实验且默认关；R9 先 K3，再 K4/K5/K6；OCR 许可后做。高风险外部插件与宿主授权不进入本轮。
