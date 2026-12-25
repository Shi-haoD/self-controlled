# AI 工具与 MCP 页面重构、Self→Octop 同步修复（2026-12-25）

来源请求：用户 m38177。代码提交：`f7560a64b76fb1c66bfd2f7d9a32c1a4827fcd3f`（`feat(ai): add MCP discovery and secure Octop sync`，11 个文件）。本文记录实现、根因、实机证据和仍未覆盖的边界。

## 1. 用户要求的落地结果

### 1.1 工具与 MCP 页：分类在左、搜索和发现更直接

- `/ai/mcp`（`frontend/playground/src/views/ai/mcp/index.vue`）从横向分类芯片改为固定左侧导航、右侧独立滚动内容。左侧「按状态」（全部工具 / 当前可用 / 需要审批 / 可试运行 / 当前不可用，均来自实时权限计数）与「按用途」（13 个真实工具分组）分开，管理员还会看到「跨应用联动 · Octop 同步」状态入口。
- 右侧持久工具栏保留搜索，支持工具名、标题、说明、所需权限、关联技能/技能包/专家名称及参数。全部工具视图提供快捷任务入口，选中分类后只展示该组工具。卡片保留可用性/原因、审批要求、权限、参数、调用示例、只读试运行与相关技能绑定。
- 每张卡片底部原来铺满的相关技能、技能包、专家改为默认折叠的 `<details>`，摘要显示「关联 技能 N · 技能包 M · 专家 K」，点开才显示具体绑定。这显著减少重复噪音：47 张卡的结果区高度从 6781 降到 5424 px（1440×900），1024×768 从 8476 降到 6713 px，720×900 从 11028 降到 9415 px。
- `frontend/playground/src/api/ai/platform.ts` 增加 Octop 同步类型与 `getOctopSync()` / `runOctopSync()`（180 秒超时）。页面根为 `calc(100dvh - 88px)` 固定工作区，只有左侧分类栏、右侧结果区及同步面板各自内部滚动；没有文档级滚动条或横向溢出。

### 1.2 为什么 Octop 的 MCP 不能用了、数据也不是最新

- 实机 Octop `self_controlled` 连接器只有 `X-MCP-Key`，地址为 `http://self-controlled.internal:8000/api/v1/report/ai-tools/mcp`。Self 的 `mcp_rpc` 在 2026-12-18 起只接受真实登录用户的 JWT，不再把共享静态 key 映射为管理员；因此 Octop 的连接器测试返回 `ok=false,error_type=auth,status_code=401`。12-24 的旧日志还显示连接曾可用（9 个旧工具），是后来认证方式变化后失效。
- Self 24 个技能在 12-25 时启用了 16 个、技能包为 0；Octop 中仍是另外 4 个手动建立的技能包（国研网检索/统计分析、同花顺、代码），3 个主办专家只有旧 `Q52QVQ` 绑定，`mcp_servers=[]`。Self 技能/技能包/专家绑定的增删改只有本地数据库操作，没有任何同步到 Octop 的链路、映射或状态。
- 修复没有恢复共享管理员 key：引入只用于 MCP 的专用集成令牌，并由同步服务把它写入 Octop 加密保存的 `Authorization`，同时移除旧 `X-MCP-Key`。

### 1.3 受控 MCP 连接与可审计同步

- 新表（`backend/app/models/ai_octop.py`）：`ai_mcp_integration_token`（名称唯一 `octop`、令牌 SHA-256、提示尾码、Fernet 密文用于再次下发、`scopes=['mcp.read']`、启用/吊销/最近使用）、`ai_octop_link`（受管资源与 Octop 真实 ID、源指纹、状态、错误、时间；`kind` 为 library / package / expert_package / agent）、`ai_octop_sync_state`（单例状态、摘要、连接验证、最近成功/尝试）。三张表由启动时 `create_all` 创建。
- `backend/app/services/ai_octop_sync.py`：随机生成 `scmcp_` 令牌；数据库只存哈希供验证，明文只以对称加密密文保留给连接器更新，不在日志或接口返回中输出。`authenticate_mcp_token` 校验哈希、启用/吊销、scope、用户存在且可用、不是必须改密用户。`backend/app/api/v1/ai_tools.py::_mcp_auth` 只在 JWT 失败后接受该专用令牌；`x-mcp-key` 仍然 401，JWT 路径与权限过滤不变，且仍然禁止通过 MCP 调用 WRITE_TOOL_NAMES 和交互工具。
- 连接器修复：`_verify_connector` GET Octop 自定义 MCP → PATCH 仅 `headers: {Authorization: 'Bearer …', 'X-MCP-Key': null}` → 调 Octop 自身 `/connectors/custom-mcp/test` → 再 GET 并保存验证后的连接状态摘要（仅返回 URL、传输、header 名称等，不含任何令牌值）。首轮测试失败才轮换令牌再试一次。修复了第一版保存到 PATCH 之前状态、导致 UI 仍显示只有 X-MCP-Key 的问题，并新增 `connectorBefore` 作为修复前证据。
- 同步计划以 Self 为唯一源：① 所有共享且启用的 Self 技能汇入受管包「Self · 共享技能库」；② 每个启用的 Self 技能包镜像为「Self · {name}」；③ 每个启用专家按当前有效技能生成「Self · {专家名} · 专家技能」。技能内容按已有名称/描述/指令生成带 frontmatter 的 SKILL.md，slug 为 `sc-<code片段>-<sha1(code)前8>`；描述带 `[self-controlled-sync:kind:key]` 标记。
- `ai_octop_link` 保存自己创建/管理的 Octop 包 ID。更新仅在自己的受管包内增改技能、删除不再需要的 `sc-` 开头的技能；不碰别人手工放进 Octop 的技能和包。仅对之前记录在账本、如今不再需要的受管包调用删除并标 retired，三条专家包/共享库都受账本约束。
- 专家绑定：按 Octop 智能体 `config.expert_source.slug`（回退 `template_name`）匹配 Self `AiExpert.code`。保留它原来的第三方包 ID，移除过期的受管包 ID，再加入新的专家受管包；启用专家还会把 `self_controlled` 加入 `mcp_servers`。无关智能体不修改。
- API（管理员校验后）：`GET /api/v1/ai/octop-sync` 返回配置状态、摘要、连接验证、脱敏令牌状态、账本链接、本地计数、待同步项；`POST /api/v1/ai/octop-sync/run` 执行手动同步。状态分为未配置/未同步/同步中/成功/失败，失败保留中文错误并允许重试；不会把异常堆栈或令牌返回给前端。
- 自动同步：`ai_platform.py` 的技能增/改/删、技能包增/改/删与 `ai_workspace.py` 的专家技能绑定更新成功后调用 `schedule_octop_sync()`；配置了 Octop 密钥且 `SC_OCTOP_SYNC_AUTO` 未显式关闭时，1.2 秒合并延时后后台线程使用真实数据库会话调用同一 `run_sync`。失败写状态并记录服务日志，页面可看到待同步/错误并手动重试。
- 同时给 `backend/app/services/ai_artifact_edit.py` 的原子替换加入 Windows 瞬时 `PermissionError` 重试，消除全量测试中的偶发文件占用失败。

### 1.4 同步后的 Octop 真实状态

- 首次实机同步后：连接器 `headers` 只剩 `Authorization`，`enabled=true`、`transport=streamable_http`；Octop `/api/connectors/custom-mcp/test` 返回 `ok=true`、28 个工具。工具包括 `project_overview/list_tables/describe_table/list_datasets/preview_dataset/report_history/query_readonly/api_routes/list_issues/search_knowledge/get_knowledge_doc/list_hosts/host_monitor_status/generate_document/ls/read_file/glob/grep/current_time/write_todos/send_file_to_user/memory_search/memory_get/agent_list/ask_agent/task/cronjob_list/cronjob_get`。其中 `query_readonly` 来自现有部署环境开关（既有能力），审批写工具仍不会被 MCP 直接调用。
- 4 个受管包：`RWEFGZ`「Self · 共享技能库」16 个技能；`7MNQX5`「Self · 小办 · 办公自动化 · 专家技能」1 个；`WKCTYZ`「Self · 统计分析专家 · 专家技能」1 个；`QVJM2S`「Self · 投研报告专家 · 专家技能」1 个。
- 三位专家的真实绑定：`WNKMRS`（office-automation）→ `[Q52QVQ,7MNQX5]`，`EMVWVD`（academic-statistical-analysis）→ `[Q52QVQ,WKCTYZ]`，`XP3SZ3`（finance-investment-research）→ `[QVJM2S]`；三者 `mcp_servers` 均为 `[self_controlled]`。原有 4 个 Octop 第三方/旧包 `V4A9A3`(6)、`Q52QVQ`(9)、`5A4CM9`(1)、`PCR8DY`(1) 全部保留，无关智能体未修改。
- 自动同步实机验证：通过管理员 API 新建临时共享启用技能 id=30 `r14-autosync-probe` 后，无须点手动按钮，状态在约 6 秒内变为 success，`lastSuccessAt=2026-12-25 17:47:51`、`summary.librarySkills=17`；Octop 真实包 `RWEFGZ` 的 `skill_count=17` 且 slug 包含 `sc-r14-autosync-probe-1c9adc93`。将临时技能改为非共享/停用后删除，自动同步把库恢复为 16，`lastSuccessAt=2026-12-25 17:56:08`；再次读取 Octop 真实包为 16、探针 slug 不存在，连接器测试仍 `ok=true`、28 工具。探针技能已从 Self 删除。
- UI 同步面板（仅管理员）现在显示真实成功状态、上次成功/最近尝试、受管包和专家计数、MCP 工具数、连接器地址/传输/请求头/验证结果、脱敏令牌尾码与范围、7 条受管资源链接以及「刷新状态」「立即同步到 Octop」按钮。最终实机中已同步 4 个受管包、3 个专家、28 工具、待同步 0；连接器显示 `凭据请求头 Authorization` 且验证通过。

## 2. 测试、构建与部署

| 项 | 结果 |
|---|---|
| 新增后端测试 | `backend/tests/test_ai_octop_sync.py` 4 条：专用令牌哈希/加密/轮换/撤销、只在 MCP 生效且仍拒绝 x-mcp-key、状态与权限、同步创建/保留第三方/清理过期自管资源/专家绑定、幂等、错误记录及修复后的连接器后置状态。定向 4 passed；连接器状态修复后再次 4 passed（4.26s）。 |
| 最终全量回归 | **310 passed, 2369 warnings, 321.38s**；exit 0；日志 `C:/Users/lsh99/Documents/deepseek-harness/default-workspace/.tmp/r14_full_pytest_final.log`。 |
| 类型检查 | `vue-tsc --noEmit --skipLibCheck`：全仓 122 条既有错误（与基线一致），新增/改动的 MCP 文件无错误。 |
| 最终前端构建 | Vite production，耗时约 3 分钟：**782 files / 40,595,618 B**；入口 `index-index-COnz29tf.js` 206,975 B，sha256 `f734052ce2be2de1585d5725a140416d38e5eca1120e85274423fd62b3b12ccd`；MCP chunk `index-txO6R0J9.js` 29,825 B sha256 `13faa84d08524724a09e097caaa5a817555cee29f88ce15712ea5382d5d23771`；MCP CSS `index-c7vHxBrT.css` 28,725 B sha256 `369085a3d37bb56236599989de188167d61dea908872932b924bf9448a02f6ea`。 |
| 归档/部署 | 最终归档 `.sshtmp/frontend-ai-mcp-discovery-final.tgz` 12,110,469 B sha256 `94c6fd0010bb6bf5d819cf4267559ba1d1032730f0679df292237012c73f9025`；`MANIFEST_MATCH`、nginx syntax/reload、入口与 MCP chunk/CSS 线上 sha 一致、docs=200、磁盘 5.8G；备份 `frontend-dist-before-ai-mcp-discovery-final-*.tgz` 路径在 `/tmp/ai-mcp-discovery-final-front-backup.txt`。后端部署已成功：三张新表 all True（`ai_mcp_integration_token/ai_octop_link/ai_octop_sync_state`）、`/octop-sync` 路由注册、`PYCOMPILE_OK`、compose build/up、docs=200；连接器状态修复以 `.sshtmp/backend-ai-octop-connector-after.tgz` 增量部署（服务文件 sha256 `21d421f604bd556aba1de9484d3bc35f270861cec395373f261b54cd54b9ac27`）。 |
| 线上最终加载 | `?_v=ai-mcp-discovery-final#/ai/mcp` 引用 `index-index-COnz29tf.js`；标题 `MCP 服务 - Self Controlled`；47 张工具卡、13 个可展开关联组默认关闭、0 errors / 0 warnings。 |

### 2.1 布局与交互实机证据

- 1440×900：文档 1440×900、无页面滚动/横向溢出；侧栏 236 px，主区 1094 px，结果区 `scrollHeight 5424 / clientHeight 583` 独立滚动；左侧状态计数为 47/38/9/23/9。搜索 `搜索知识库` 得 1 张 `search_knowledge`，清空回 47；左侧点「知识库」只显示 2 张（搜索知识库、读取知识文档）。
- 1024×768：文档 1024×768，侧栏 210 px、主区 720 px，结果区 6713/448 独立滚动，侧栏 1039/562 独立滚动。
- 720×900：文档 720×900，分类仍固定在左（176 px）、主区 520 px、结果区 9415/547 独立滚动，滚到底最后一张工具卡完全可见；点知识库得到 2 张；`side.scrollHeight/clientHeight=912/666`。
- 1440 最终截图 `.browser-output/page-2026-12-25T10-00-02-707Z.png`；1024 为 `.browser-output/page-2026-12-25T10-01-59-896Z.png`；720 为 `.browser-output/page-2026-12-25T10-05-54-014Z.png`（均在本地 default-workspace `.browser-output`）。管理员同步面板的实机截图见 `.browser-output/page-2026-12-25T08-55-17-665Z.png`（面板 UI 未改，最终构建重新打开并核对文字）。

## 3. 仍未覆盖的边界

- 同步是 **Self → Octop 单向**，对象仅限共享且启用的技能、Self 技能包及启用专家的当前有效技能；私有/停用技能、提示词、记忆、定时任务、知识与私有文件不镜像。Octop 侧直接手工改的内容不会反向写回 Self，也不会被检测为冲突；下一次 Self 变更或手动同步会把受管包覆盖回以 Self 为准。
- 自动触发是进程内的 1.2 秒合并延时线程，不是持久任务队列；若服务在触发后立即退出、或 Octop 当时不可用，状态会保留 error/pending，需要管理员点再次同步。无周期性外部漂移巡检。
- 保留 Octop 原有 4 个第三方/旧包和原绑定，不自动清理；例如专家的旧 `Q52QVQ` 仍然在。若需要移除旧包绑定，需管理员另行确认。
- 当前只有一个绑定到 `OCTOP_USER_ID` 的全局集成令牌，范围为 MCP 只读；所有 Octop 专家共用同一 MCP 可见工具集，不能按单个 Octop 专家进一步限权。尚无单独的手动轮换/吊销按钮（同步测试失败会轮换；禁用/吊销字段与哈希验证已实现）。
- Self 的 `shared=true` 沿用 builtin 语义（共享管理员技能不能直接用普通删除接口移除，需先取消共享）；不影响同步，但属于既有数据模型的语义边界。
- 本次只做了管理员线上主路径的实测，没有对全部角色逐一在真实 Octop 对话里做端到端权限负向验收；工具级权限拒绝、令牌停用、x-mcp-key 拒绝由自动化测试覆盖。
