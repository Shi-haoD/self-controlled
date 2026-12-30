# 项目文档收件箱与 DSH 连接包

- 日期：2026-12-30
- 状态：后端、前端、连接包已交付并上线；当前 DSH 会话完成真实 MCP 投递、收件箱确认、文档版本和项目信息回滚验收。
- 代码提交：6a2dcd1ff5bc4827d7d2b65e4f5d5665255a8c6b（`feat(project-intake): add project-scoped document inbox and DSH MCP package`）。
- 用户授权：m40252 / m40268 提出外部 AI 绑定项目的文档投递设想；m40284 明确授权实现并拿当前会话做端到端验收。
- 前端入口：生产 `http://self.liushihao.top` → 项目管理 → **文档收件箱**（`#/project/intake`）；项目信息知识库页头也新增了「文档收件箱」按钮。

## 1. 交付了什么

外部 AI（本轮是 DeepSeek Harness 的一个 profile）使用**项目级连接密钥**经标准 MCP 工具读取一个 Self Controlled 项目的资料缺口，提交 Markdown/文本/Office/PDF 等文档或字段级项目信息修改建议。提交只会进入该项目的「待确认收件箱」，不会直接发布；有项目权限的管理员接受后才形成正式文档版本或应用项目信息修订。

主要能力：

- 项目规则：允许扩展名、必备文档类型、必备项目信息字段、单文件大小（默认 8 MiB，上限 20 MiB）。
- 连接密钥：`scprj_` 前缀、只存 SHA-256、创建/轮换时明文只显示一次；可改名、停用、启用、轮换。连接只绑定创建时选择的项目。
- 待确认收件箱：文档有文件名/类型/大小/SHA-256/文本预览/原文件下载，信息建议有逐字段原值→新值、原因；可接受或带备注拒绝。
- 正式项目文档：同项目 + 同标题 + 同文档类型再提交生成下一个版本，旧版本全部保留且可下载。
- 项目信息修订：接受建议后写入，并记录原值/新值；未发生后续修改时可回滚已应用修订。
- 管理界面：项目列表带缺口/待确认数；收件箱、当前信息、正式文档、修订记录、连接密钥、接收规则。

## 2. 后端实现

新增文件：

- `backend/app/models/project_intake.py`：`ProjectDocSetting`、`ProjectDeliveryLink`、`ProjectIntake`、`ProjectDocument`、`ProjectDocumentVersion`、`ProjectInfoRevision`。
- `backend/app/services/project_intake.py`：规则/缺口、连接认证、文档投递、信息建议、接受/拒绝、版本归档、回滚，以及 MCP 工具调用。
- `backend/app/api/v1/project_intake.py`：管理 API、私有文件下载和 `POST /api/v1/project-intake/mcp`。
- `backend/tests/test_project_intake.py`：9 个定向测试。

接线：`backend/app/main.py` 导入并挂载路由 `/api/v1/project-intake`；仓库 `docker-compose.yml` 为 backend 增加持久卷并挂到 `/app/project-intake-data`。收件箱的暂存与正式版本不放公开的 `/uploads` 静态目录。

### 2.1 数据与状态机

- 投递：`ProjectIntake` 状态 `pending | accepted | rejected`，可选 `clientRequestId` 做同连接幂等；kind 为 `document` 或 `info`。
- 文档：待确认原文件先写 `<PROJECT_INTAKE_DATA_DIR>/staging/<uuid>.<ext>`；接受时校验大小/sha 后移到 `versions/<uuid>.<ext>`，建 `ProjectDocumentVersion`。
- 信息建议：保存 raw before/after 和 effective before/after；接受时比对当前有效值，提交到修订记录，再写入现有 `BizProject` / `BizProjectInfo`。字段白名单为 `project.description`、`info.architecture`、`info.online_url`、`info.svn_url`、`info.local_file`、`info.nginx_conf`、`info.remark`。
- 约束：文档版本 `(document_id, version_no)` 唯一、`intake_id` 唯一，防止并发接受产生重复版本。
- 回滚：只有 applied 的修订可回滚；当前 raw 或有效值已与 after 不同就返回 4009 冲突；回滚只恢复这次实际变化的字段。

### 2.2 API 与 MCP

常规 API（需登录；查看用 `project.detail.view`，写入用 `project.detail.update`）：

- `GET /projects`、`GET /projects/{id}`：项目列表/收件箱工作区（设置、连接、文档、修订、缺口、待确认数）。
- `PUT /projects/{id}/settings`。
- `POST /projects/{id}/links`、`POST /links/{id}/rotate`、`PATCH /links/{id}`：创建/轮换/改名或启停连接；新建和轮换返回仅此一次的明文令牌。
- `GET /inbox?projectId=&status=&limit=`、`POST /inbox/{id}/accept`、`POST /inbox/{id}/reject`。
- `GET /inbox/{id}/file`、`GET /doc-versions/{id}/download`：只给有项目查看权限的登录用户，私有文件不挂在静态 /uploads。
- `POST /info-revisions/{id}/rollback`。

外部 MCP 端点只接受 `Authorization: Bearer scprj_...`，不接受管理员 JWT，也不能用常规 API 的 cookie；工具按令牌的 link.project_id 限定项目：

- `get_project_gaps`：项目、规则、缺口、当前有效信息、已有文档元数据。
- `submit_project_document`：title、docType、filename、contentText 或 contentBase64、summary、changeNote、clientRequestId。
- `propose_project_info_update`：changes 数组（field、value、reason），只接受白名单字段。
- `get_submission_status`：按 intakeId 或 clientRequestId 查自己的投递。

JSON-RPC 支持 initialize、ping、tools/list、tools/call、通知与批量请求；工具错误为 isError，业务错误码保留，未预期异常会 rollback 并写日志，不把堆栈/key 返回外部。没有暴露 admin、审批或任意 SQL 的工具。

### 2.3 独立复审后的修正

- no-op 信息字段不再放进 before 快照，回滚不会被未改字段覆盖后续值。
- 项目信息的 CAS 改为比较 effective 值（包含 info 列为空时回退到 BizProject 字段的情况），避免旧提案覆盖之后通过普通 biz API 改过的有效值。
- accept/reject/rollback 在拿到 project 行锁后 refresh 复查 pending/状态；数据库唯一约束兜底并发版本号冲突。
- 文档投递先验证 summary/changeNote 等字段再写 staging；非幂等成功前异常会回滚并清理暂存文件，避免无效请求耗盘。

## 3. 前端实现

新增 `frontend/playground/src/api/projectIntake.ts`、`frontend/playground/src/views/project/intake/index.vue`；修改 `frontend/playground/src/router/routes/modules/work.ts`（`/project/intake`，标题「文档收件箱」）和 `frontend/playground/src/views/project/info/index.vue`（页头入口按钮）。

页面显示项目缺口与完成度、审核卡片（预览/下载/接受/拒绝）、正式文档与版本列表、信息修订回滚、连接密钥一次性展示与启停轮换、接收规则。1440 宽为左侧项目列表 + 右侧工作区；≤900 切为上下布局，`.ik-body` 自己滚动，无全局文档滚动。请求沿用现有 requestClient 拦截器；下载用带认证的 blob。

前端构建：785 files / 40,693,261 bytes，entry `index-index-pgNrSrN0.js`（206,975 bytes，SHA-256 `e4e4a5628bd2e5baa229f0840a4fe1bc763a36c5678d75ba9d4396ecf52e86f5`）；归档 `.sshtmp/frontend-project-intake.tgz`（SHA-256 `3dbb3faee85e279e6f6d7f330ca83606b25cd9a68b9aadb619f86f72bce50e63`）。

## 4. DSH 连接包与是否需要自研插件

目录 `tools/dsh-project-intake/` 包含可直接安装的纯配置 bundle（`bundle/package.json`、`bundle/cordis.patch.yml`、locale、README、icon）、`workspace-AGENTS.snippet.md`、`workspace-skill/SKILL.md` 和总体 README。

结论：**首版不需要开发自定义 DSH Host 插件**。复用官方 `@deepseek-ai/dsh-mcp-client` 即可，serverName 为 `sc_project`，远程 streamable-http 指向 `http://self.liushihao.top/api/v1/project-intake/mcp`。认证头使用 DSH credentials 模板引用 `SC_PROJECT_TOKEN`，不把密钥写进 bundle、提示词或 Git。

本轮在当前桌面 profile 已经：

- 把项目连接 token 合并到 DSH 本地凭据（只新增 `SC_PROJECT_TOKEN`，没有改动其他凭据），不在这里或仓库记录原值。
- 安装 `@local/self-controlled-project-intake` 1.0.0（plugin_manager 显示 installed=true、enabled=true）。当前会话已实际出现并调用 `mcp__sc_project__get_project_gaps`、`submit_project_document`、`propose_project_info_update`、`get_submission_status`。
- 按连接包给当前默认工作区新增 `AGENTS.md` 规则和 `.dsh/skills/self-controlled-project/SKILL.md`，新会话可见。用户可移除这些本地文件或在 Self Controlled 页面停用/轮换连接。

MCP 只提供可被模型调用的工具，不会强制每轮自动运行；这里用 bundle + 工作区规则实现「模型按约定主动检查并投递」的半自动流程。本轮在真实 DSH 会话中通过显式工具调用完成验收，**没有实现/声称每轮结束自动抽取产物的强制钩子**。若以后要求严格自动触发，需要再加薄 DSH durable event 插件，这一版不引入该预发布 API 的维护面。

多项目需要不同的 serverName/凭据引用或不同 profile，因为一份凭据绑定一个项目。

## 5. 生产验收记录（项目 #43）

绑定项目：`43 / P040 / self-controlled学习项目开发-python+vue3+psql`。连接 link #1「当前 DSH 会话验收 2026-12-30」，前缀 `scprj_`，只在管理页创建时显示一次。

通过当前 DSH 会话的真实 MCP 工具提交，并由管理员在 `/project/intake` 的 Element Plus 二次确认框逐条确认：

| 项目资料 | 收件箱 | 结果 |
| --- | --- | --- |
| 项目说明 | #1、#2 被拒（初稿文字有误，备注说明原因）；#6 接受 | 文档 #1，v1，7,137 B，SHA 5be4b7fb… |
| 架构说明 | #3 接受 | 文档 #2，v1，13,393 B，SHA d761e2f6… |
| 部署说明 | #4 接受 | 文档 #3，v1，10,314 B，SHA 43c3068d… |
| 测试报告 | #7 接受 v1；#9 接受 v2 | 文档 #4，当前 v2，版本 #5 / #4，详见下 |
| 项目架构信息 | #5 接受 | 修订 #1，已应用，`info.architecture` 从 [] 变为 9 条层次总览 |
| 临时项目备注 | #8 接受 → UI 回滚 | 修订 #2 已回滚，`info.remark` 回到空串 |

最终 API/MCP 状态：待确认 0；正式文档 4（当前分别 v1、v1、v1、v2）；缺口 complete=true，文档 4/4、信息 3/3，missingDocTypes=[]、missingInfoFields=[]。所有下载通过认证后返回 200，字节/SHA-256 与提交原文一致（v1 与 v2 都逐字节比对）。

测试报告 v1：收件箱 #7 → 版本 #4，9,825 B，SHA e9d931cf3dbf70903e17ee5a51fc65595f9abfbb8f384b4975a5802031c93f8a。v2：收件箱 #9 → 版本 #5，11,395 B，SHA 92bb6a66720ea2ce620dd24f0a856fe0f65d8e5833e5ab9f716c6c6d94083dc7；相同标题/类型没有覆盖 v1，UI 显示「当前 v2 · 共 2 个版本」，两个版本都可下载。v2 补充了缺口闭环与回滚实测。

回滚实测：接受 #8 后当前 `info.remark` 为临时值、修订 #2 applied；点「回滚」→「确认回滚」→ `POST /info-revisions/2/rollback` 200；随后修订 #2 为 rolled_back（2026-12-30T20:42:51），remark 恢复空串；修订 #1 和 9 条 architecture 保持 applied。缺口仍 complete=true，pending=0。

浏览器检查：1440×900、1024×768、720×900 的页面文档宽高分别等于视口，无全局滚动；桌面在 `.ik-main` 内滚，720 在 `.ik-body` 内滚并能到「接收规则」末尾。1440 正式文档页截图 `.browser-output/page-2026-12-30T12-59-42-611Z.png`（工作目录下）。浏览器核心 API 无非 2xx；console 的少量错误来自外部 iconify 图标 CDN 连接重置，非收件箱功能脚本错误。

## 6. 测试、构建与部署

- 定向：`pytest tests/test_project_intake.py -q` → 9 passed（并发唯一约束和 staging 泄漏也覆盖）；提交前复跑 9 passed、py_compile 通过。
- 全量：`pytest tests -q -p no:cacheprovider` → **320 passed, 2439 warnings, 314.32s**（日志 `.tmp/project_intake_full_pytest.log`）；新增 9 测试。
- 前端：同步 repo src 到 fe-build 镜像后 Vite production build exit 0；资产 785 files / 40,693,261 B，入口与归档 SHA 见 §3。vue-tsc 原有 122 条基线错误，新建/改动文件无新增。
- 后端部署：`.sshtmp/backend-project-intake.tgz`（SHA c2aea8e7…）上传；备份 `/opt/self-controlled/backups/project-intake-backend-20261230170822`；copy 到 `/opt/self-controlled/backend` → py_compile → compose build/up。check：数据目录可写、8 张项目表存在、MCP 路由注册、health/docs 200；备份指针 `/tmp/project-intake-backend-last-backup.txt`。
- 生产 compose：在 backend 增加 `/opt/self-controlled/project-intake:/app/project-intake-data`，实际验证目录可写、挂载成功，未动其他容器卷。
- 前端部署：rsync --delete 到 nginx 提供目录、manifest 匹配、入口 hash 校验、nginx -t/reload；旧 dist 备份指针 `/tmp/project-intake-front-backup.txt`。
- 泄漏检查：对 617 个工作区文件（13.9 MB 变更范围）用实际节点令牌做包含检查，没有命中；仓库、文档和 bundle 不含真实项目令牌。验收 state 位于工作区 `.tmp/`，只保存本地证据，不入库。

## 7. 限制与后续

- 生产仍为 HTTP。连接令牌在传输中为明文 Bearer，只应在受信网络使用；上 HTTPS 后把 bundle 的 URL 改为 https 并重新安装/刷新连接。没有实现令牌过期时间，但有启用/停用/轮换/删除失效。
- 当前权限模型沿用 Self Controlled 现有项目权限（`project.detail.view/update`），不是细粒度按项目成员授权；没有新增按连接区分只可文档/只可信息的 scope。
- MCP 对已有项目的读取限于缺口、当前项目信息和文档元数据，不开放任意文档读取、SQL 或文件系统。文件不扫描病毒；上传大小/扩展名/内容长度有校验。
- 没有开发事件触发的自定义 DSH 插件；AGENTS.md 规则是行为约定，不是强制钩子。当前工具是一次真实会话的主动调用验收，不是无人值守多租户压测。
- 没有独立 Alembic 迁移；沿用项目 create_all 启动建表方式。新增 volume 在开发 compose 和生产 compose 已分别添加。
- 项目 #43 的验收数据保留为实际项目资料和审计记录（正式文档 4 份、已回滚修订 1 条等），没有测试脚本残留。