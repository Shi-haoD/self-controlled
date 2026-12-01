# Self-Controlled 项目阅读报告

> 生成日期：2026-07-23
>
> 扫描对象：仓库根目录中的后端、前端、数据库、Docker、CI/CD、文档和工程配置。
>
> 口径：标记为“事实”的内容来自当前文件；“风险”说明已观察到的偏差；“建议”不代表已经实现。

## 1. 阅读结论

Self-Controlled 不是单一 Vue 页面项目，而是三层系统：

1. FastAPI + PostgreSQL 的业务后端；
2. 基于 vben-admin 5.5.9 私有 fork 的 Vue/pnpm monorepo 前端；
3. PostgreSQL、backend、Nginx frontend 的 Docker Compose 部署层。

前端工程成熟度明显高于业务后端：前端具备四套 UI adapter、共享包、权限路由、请求拦截器、国际化、工具链和文档站；后端已经具备认证、用户、菜单、时区、系统和基础工时接口，但项目、计划、报告、统计路由仍为空文件，部分开发接口和数据边界尚未达到生产安全要求。

## 2. 扫描范围

### 已阅读/分析

- 根：`README.md`、`docker-compose.yml`、Git 忽略和仓库状态；
- 后端：`backend/app` 的 API、core、CRUD、models、schemas、utils；
- 数据库：`backend/sql/database_ddl.sql`、`init_database.py`、数据库说明；
- 前端应用：四个 `apps/web-*`、`apps/backend-mock`、`playground`；
- 前端共享包：`packages/@core`、`packages/effects` 和平铺业务包；
- 工程工具：`frontend/internal`、`scripts`、package/turbo/workspace 配置；
- 部署：两套 Dockerfile、Compose 和多份 Nginx 配置；
- CI/CD：`frontend/.github/workflows`；
- 文档：根、后端、Docker、前端 docs 与 API/数据库文档。

### 排除为源码依据

`node_modules/`、`backend/venv/`、`__pycache__/`、`.pytest_cache/`、`.turbo/`、dist/build、IDE 目录和备份文件不作为项目架构事实来源。

## 3. 系统拓扑

```text
Browser
  │
  ▼
Vue application (web-antd / web-ele / web-naive / web-tdesign / playground)
  │ RequestClient / axios
  ▼
Nginx :8080 ── /api proxy ──► FastAPI :8000
                                  │ SQLAlchemy + psycopg 3
                                  ▼
                              PostgreSQL :5432
```

开发期可用 `apps/backend-mock` 替代真实 FastAPI。生产 Compose 当前构建并发布的是 `playground/dist`，不是某个 `apps/web-*` 业务应用，这是最重要的部署现实之一。

## 4. 前端架构

### 4.1 Monorepo

`frontend/package.json` 定义 `vben-admin-monorepo` 5.5.9，要求 Node.js 20.19+、pnpm 10+，固定 package manager 为 pnpm 10.28.2。Turborepo 负责任务编排，workspace catalog 负责集中依赖版本。

```text
frontend/
├── apps/          四套 UI 应用 + Nitro mock
├── packages/      核心抽象、业务 effects 和公共包
├── internal/      Vite/TS/lint/Tailwind/Node 工具
├── playground/    演示、实验和主要 E2E 场景
├── docs/          VitePress 文档站
└── scripts/       turbo-run、vsh、deploy
```

### 4.2 包层次

- `packages/@core/base`：design、icons、shared、typings；
- `packages/@core/composables`：UI 无关组合式函数；
- `packages/@core/preferences`：偏好管理；
- `packages/@core/ui-kit`：form/layout/menu/popup/tabs/shadcn UI；
- `packages/effects/access`：权限判断、指令和可访问路由生成；
- `packages/effects/request`：RequestClient、拦截器、文件和 SSE；
- `packages/effects/common-ui/hooks/layouts/plugins`：可复用业务 UI 与效果；
- 平铺包：constants、icons、locales、preferences、stores、styles、types、utils。

内部工具提供共享 Vite 配置和插件、lint 预设、TypeScript 配置以及交互式脚本。包依赖应走公开 exports，不应跨包引用私有源码路径。

### 4.3 四套 UI 适配

四个应用分别绑定 Ant Design Vue、Element Plus、Naive UI 和 TDesign。相同业务能力通过以下层次解耦：

1. core ui-kit 定义 UI 无关组件/表单能力；
2. effects 层提供 access、request、layouts 和 common-ui；
3. 每个 app 的 `src/adapter` 映射具体组件、事件、model prop、消息和弹窗服务；
4. app provider、主题和全局样式处理库特有行为。

因此，“复制一套页面到四个 app”不是首选策略；应先判断业务代码是否可共享，只在 adapter 层保留差异。

### 4.4 启动、路由与权限

典型启动链：初始化 preferences 和 namespace → 动态导入 bootstrap → adapter/form → i18n/Pinia/directives/router/plugins → mount。

`AccessModeType` 在 `frontend/packages/@core/base/typings/src/app.d.ts` 中定义为：

```text
frontend | backend | mixed
```

前端模式按角色过滤静态路由；后端模式把菜单转换为动态路由；混合模式合并来源。access store 和 `v-access` 控制按钮/区域权限。

### 4.5 请求链

共享 RequestClient 基于 axios，实现请求头注入、统一响应解包、认证失效处理、错误提示、上传、下载和 SSE。业务接口应放在 app 的 `src/api`，页面只消费领域 API。

## 5. 后端架构

### 5.1 技术与入口

后端使用 FastAPI、Uvicorn、Pydantic、SQLAlchemy 2、psycopg 3、python-jose 和 bcrypt。`backend/app/main.py` 注册 auth、user、menu、timezone、worklog 和 system 路由。

请求链：

```text
API route → dependency/auth → schema → CRUD/model → PostgreSQL → unified response
```

### 5.2 已有 API

- auth：登录、注册、权限码、ping、退出、刷新、开发密码重置；
- user：当前用户等用户接口；
- menu：菜单；
- timezone：时区选项/读取/设置；
- worklog：基础列表和创建；
- system：系统菜单、权限和时区数据。

`plan.py`、`project.py`、`report.py`、`statistic.py` 当前均为 0 字节，且 `main.py` 未注册它们。因此这些领域在数据库存在表或旧文档有描述，不等于 API 已实现。

### 5.3 已确认的后端风险

- `FastAPI(debug=True)` 与“生产关闭调试”的注释矛盾；
- `/auth/reset-admin-password` 无登录/管理员依赖，可重置为 `<ADMIN_PASSWORD>`；
- worklog GET/POST 无当前用户依赖，GET 直接读取全部记录，且没有分页；
- register 中角色限制代码被注释，并保留 `print(user)`；
- 全局异常统一返回 HTTP 200，以业务码表达错误，调用方和监控必须理解这一约定。

这些问题的详细证据和验收口径统一维护在 `.claude/contracts/known-risks.md`。

## 6. 数据模型与初始化

DDL 涵盖部门、角色、用户、权限码、菜单、用户角色权限映射、时区、工作日志、项目、项目统计、年度计划、问题、通知、报告模板和任务等领域。部分可变结构使用 JSON/JSONB。

Compose 同时把 DDL 挂载到 PostgreSQL init 目录，并在 backend 启动命令中运行 `python init_database.py`。初始化脚本还处理种子数据与密码哈希。该方式适合新库初始化，但不是清晰的已有数据库版本迁移链。

数据库变更必须同时考虑：

- DDL 和约束；
- SQLAlchemy model；
- Pydantic schema；
- CRUD/API；
- 初始化种子；
- 已有数据升级与回滚；
- 文档和前端 DTO。

## 7. 部署现实

### 7.1 Compose

`docker-compose.yml` 定义 PostgreSQL 16、backend 和 frontend 三个服务，使用独立网络和 PostgreSQL volume。backend 等待数据库健康后运行初始化并启动两个 Uvicorn worker。

### 7.2 前端镜像

`docker/frontend/Dockerfile`：

- 使用 Node 22 构建；
- `pnpm install --frozen-lockfile`；
- 运行 `pnpm run build:play`；
- 把 `playground/dist` 复制到 Nginx；
- 文档构建和复制目前被注释；
- 安装 git 的命令也被注释。

因此旧文档中“同时发布 docs 和业务应用”的描述与当前可执行 Dockerfile 不完全一致。

### 7.3 Nginx 与环境变量

仓库存在多份 Nginx 配置且 proxy target 不一致。Compose 给 frontend 容器设置的 `VITE_GLOB_API_URL` 是运行时 environment，但 Vite 变量通常在构建期注入；它不能自动改写已经构建的静态资源或 Nginx `proxy_pass`。部署验证必须查看容器中实际 Nginx 配置和静态产物。

### 7.4 凭据

Compose 中存在示例 PostgreSQL 密码、示例 JWT secret 和默认管理员逻辑。它们只能用于本地初始化，生产需要外部 secret 管理、启动拒绝示例值和首次改密流程。

## 8. CI/CD 状态

`frontend/.github/workflows` 的 CI、build、deploy、CodeQL、release 等多个 job 使用：

```text
github.repository == 'vbenjs/vue-vben-admin'
```

当前仓库是私有 fork 时，这些 job 可能全部跳过。因此“workflow 文件存在”不能作为“CI 正在保护当前分支”的证据。需要修改仓库条件、配置 secrets，并以真实 workflow run 验证。

## 9. 已实现与未确认能力

### 源码可确认

- JWT 登录、刷新、退出和用户信息；
- 菜单、权限码、时区和系统数据；
- 基础工时列表与创建；
- 多 UI 管理后台、动态路由、权限指令；
- 统一请求、上传/下载/SSE 基础设施；
- PostgreSQL 初始化和 Docker Compose 拓扑。

### 未完成或不可作为已实现承诺

- project/plan/report/statistic 后端 API；
- 完整安全的数据范围和 RBAC 落地；
- Redis、Celery；
- AI/LangChain；
- 自动生成 PPT/PDF/Word/Excel 报告；
- 完整版本化数据库 migration；
- 当前私有 fork 可工作的 CI/CD。

## 10. 优先级建议

### P0：安全和生产底线

1. 关闭/配置化 FastAPI debug；
2. 移除或保护开发密码重置接口；
3. 给 worklog 增加认证、数据范围和分页；
4. 移除示例生产 secret 并强制改密；
5. 明确生产前端构建目标和唯一 Nginx 配置。

### P1：工程闭环

1. 恢复私有 fork CI；
2. 引入数据库 migration；
3. 为后端建立 pytest API/权限测试；
4. 建立四 UI adapter 的共享 smoke 套件；
5. 统一 API 文档与实际路由。

### P2：业务扩展

按 project → plan → statistic → report 的依赖关系实现空路由；每个领域采用全栈切片交付，不先堆页面或只建表。

## 11. 新成员阅读路径

1. `README.md`：系统边界；
2. `CLAUDE.md`：工程规则；
3. `docker-compose.yml`：运行拓扑；
4. `backend/app/main.py`、core 和 auth：后端入口与认证；
5. `backend/sql/database_ddl.sql`：业务数据模型；
6. `frontend/apps/web-antd/src/main.ts`、bootstrap、adapter：前端启动与 UI 适配；
7. `frontend/packages/effects/access`：权限；
8. `frontend/packages/effects/request`：网络；
9. `frontend/package.json`、`turbo.json`、`pnpm-workspace.yaml`：工具链；
10. `.claude/contracts/known-risks.md`：不要重复踩坑。

## 12. Agent 资产

本次为后续 Claude 开发新增：

- 根、frontend、backend 三层 `CLAUDE.md`；
- `.claude/PROJECT-MEMORY.md` 稳定知识索引；
- `.claude/contracts/` 的项目上下文、验收契约和风险清单；
- `.claude/skills/` 的 fullstack、UI adapter、backend/database、deploy verify 四个开发 skill。

这些资产不自动修改代码、CI、权限或 PUA runtime，也不调用 PUA router。它们只在项目范围内提供行为和验证约束。

## 13. 证据索引

- 后端入口：`backend/app/main.py`
- 后端认证：`backend/app/api/v1/auth.py`
- 工时接口：`backend/app/api/v1/worklog.py`
- 空领域路由：`backend/app/api/v1/{plan,project,report,statistic}.py`
- 数据库：`backend/sql/database_ddl.sql`、`backend/sql/init_database.py`
- 前端命令/版本：`frontend/package.json`
- 权限类型：`frontend/packages/@core/base/typings/src/app.d.ts`
- 前端容器：`docker/frontend/Dockerfile`
- 完整栈：`docker-compose.yml`
- CI 条件：`frontend/.github/workflows/*.yml`
- 风险验收：`.claude/contracts/known-risks.md`

---

报告状态：基于当前仓库的静态阅读已完成；未运行完整应用、数据库和 Docker 集成测试，因此运行时结论应在具体开发或部署任务中按验收契约再次验证。
