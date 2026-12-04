# Self-Controlled 项目导览与代码复核指南

> 生成日期：2026-12-02
>
> 扫描范围：`self-controlled/` 全仓（backend、frontend、docker、sql、scripts、docs、skills、tools）。
>
> 扫描方式：**静态阅读**。后端 56 个 Python 文件（约 10,800 行）、前端 playground 220 个源文件（约 31,000 行，其中 49 个业务页面约 15,500 行）。本文没有启动服务、没有跑前后端测试、没有连数据库，因此运行期结论都标了“需实测”。
>
> 适用对象：项目后期大部分代码由 AI 生成，你现在要从架构到实现完整过一遍，并能自己接手修改。
>
> 三条阅读原则：
>
> 1. **代码是事实，文档是历史。** 仓库里存在多代文档，结论冲突时以源码为准；本文会直接指出冲突。
> 2. **先跑通一条链路，再横向扩散。** 不要从第一个文件顺序读到最后一个文件。
> 3. **每读一块，留下一个证据。** 一条能跑的命令、一个断点、一段测试或一张表结构，比“看过了”可靠。

---

## 0. 先读这一页（10 分钟）

### 0.1 这个项目是什么

一句话：**个人研发工作台账 + 汇报产出工具**。

- 日常记「今天做了什么」：工时、项目、类型、难度、休息；
- 把年度计划、问题/Bug、学习记录、项目链接、项目知识库统一登记；
- 用统计、看板、思维导图把数据变成可汇报的图；
- 让 AI 基于这些数据生成周报 / 月报 / 年终 / 述职 / 企微周报，导出 Word、PDF、PPT；
- 额外带了一套「自定义大屏 / 报表 / 数据连接」和「AI 对话 / 自动化」。

它不是通用 SaaS，很多设计是按“一个人 + 少量同事”的规模做的。理解这一点，就能理解为什么大量页面是单文件大组件、为什么权限只做到“本人 / 管理员”、为什么没有租户和复杂的数据权限。

### 0.2 架构一张图

```text
浏览器
  │
  ▼
Nginx（frontend 容器，监听 8080）
  ├─ /             → playground/dist（Vue SPA，静态文件）
  ├─ /api/...      → FastAPI（生产 nginx 用 rewrite 把 /api/<module>/... 改成 /api/v1/<module>/...）
  │                   ⚠️ 仓库内的 nginx.conf 没有这段 rewrite，见 §0.5 / §7.4
  └─ /uploads/...  → FastAPI 的 StaticFiles（无鉴权、未挂载持久卷）
        │
        ▼
FastAPI（uvicorn，compose 里 1 个 worker：AI 任务状态在进程内存，必须单 worker）
  ├─ 启动时：create_all 建表 + 跑 init_database.py + 起一个进程内定时调度器
  ├─ /api/v1/auth /user /menu /timezone /system /worklog   ← Vben 脚手架 / 遗留
  ├─ /api/v1/biz /admin                                    ← 通用 CRUD（业务主力）
  ├─ /api/v1/report /report/task /export /ppt /dataset /prompt
  ├─ /api/v1/ai /apikey /automation
  ├─ /api/v1/plan /bug /calendar /mindmap /project /custom /connmeta /screen
  └─ SQLAlchemy 2 + psycopg 3
        │
        ▼
PostgreSQL 16
  ├─ sys_*：由 sql/database_ddl.sql 在每次 backend 容器启动时 DROP + CREATE
  ├─ biz_* / ai_* / 等：由 SQLAlchemy 模型 create_all 补齐（没有版本化迁移）
  └─ work_daily / project_info / annual_plan 等旧表：模型还在，仍会被 create_all 建出来，但业务已不用
```

### 0.3 代码分布（先知道力气花在哪）

| 区域 | 规模 | 说明 |
| --- | --- | --- |
| `backend/app` | 56 个 `.py`，约 10.8k 行 | 25 个已注册 router，约 160 个 endpoint 装饰器；`biz.py`、`report.py`、`ai.py`、`ai_task.py` 是四个大头 |
| `frontend/playground/src` | 220 个文件，约 31k 行 | 其中业务页面 49 个、约 15.5k 行；其余是 Vben 框架自带演示、示例和核心组件 |
| `frontend/packages` 等 | 很大 | Vben Admin 5.5.9 的框架代码，不是本项目业务；只挑 4 个包读 |
| 数据库 | 模型约 41 张表 | 实际运行库还会包含 DDL 旧表和路由文件里内联定义的表，以 `\dt` 为准 |
| 文档 | 约 15 份 | 至少三代文档叠加，可信度见 §1.4 |

**结论**：需要你真正过一遍的“业务代码”大约 8k～10k 行前端 + 10k 行后端；其余大部分是框架、示例和历史遗留。

### 0.4 最该先读的 10 个文件

| # | 文件 | 先读它的理由 |
| --- | --- | --- |
| 1 | `README.md` | 项目定位、技术栈、目录、部署入口，10 分钟建立边界 |
| 2 | `docker-compose.yml` | 真实运行拓扑：3 个服务、1 worker、启动命令、卷和环境变量 |
| 3 | `backend/app/main.py` | 所有后端路由的总装配线；看它就知道“有哪些模块、各自挂在哪” |
| 4 | `backend/app/core/deps.py` + `core/perms.py` | 认证与权限的全部真相：JWT 解析、当前用户、权限码、超级管理员 |
| 5 | `backend/app/api/v1/biz.py` | 一套通用 CRUD 覆盖十几个实体，是全站业务页面的底座 |
| 6 | `backend/app/models/biz.py` | 业务表结构；和前端字段声明对照着看 |
| 7 | `frontend/playground/src/main.ts` + `bootstrap.ts` | 前端启动顺序、UI 适配器、Element Plus 的接入点 |
| 8 | `frontend/playground/src/router/guard.ts` + `router/access.ts` | 登录守卫、动态路由生成、菜单来源、自定义大屏注入 |
| 9 | `frontend/playground/src/api/request.ts` | 请求拦截器、统一解包、token 刷新、错误提示 |
| 10 | `frontend/playground/src/components/crud-page/index.vue` | 全站最复杂的组件（1,564 行，Univer 表格内核），先看结构，不要逐行 |

加分项：`backend/app/api/v1/ai_task.py` + `frontend/playground/src/views/report/ai/index.vue`，这是“AI 生成报告”主链路。

### 0.5 四个会直接咬人的问题

| # | 问题 | 证据 | 现在该做什么 |
| --- | --- | --- | --- |
| 1 | **每次后端容器启动都会重建 `sys_*` 表**，用户/角色/菜单/权限被清空并重新播种 | `docker-compose.yml:63` 启动命令执行 `init_database.py`；`backend/sql/database_ddl.sql:9-23` 开头是 `DROP TABLE ... CASCADE` | 不要再让启动路径执行这份 DDL；拆成“首次初始化”与“幂等迁移”两条路径 |
| 2 | **公开注册接口可创建管理员**：角色校验被注释，`role != "user"` 会映射到 `role_id=1` | `backend/app/api/v1/auth.py:52-58`；`backend/app/crud/user.py:56` | 恢复角色白名单校验，或直接关闭公开注册 |
| 3 | **仓库内 nginx 没有 `/api` → `/api/v1` 的 rewrite**，而绝大多数前端请求写的是 `/api/biz/...`、`/api/report/...` | `frontend/nginx.conf:57`、`docker/frontend/nginx.conf:57`；前端 `api/biz.ts:12` 等；`docs/biz-api.md:4` 承认依赖 nginx 重写 | 把生产 nginx 配置纳入仓库并补全模块白名单；或统一改成前端直接写 `/v1/...` |
| 4 | **前端构建可能直接失败**：`report/mindmap` 页面 import 了 `mind-elixir`，但 `playground/package.json` 和 `pnpm-lock.yaml` 里都没有它 | `frontend/playground/src/views/report/mindmap/index.vue:8-10`；`frontend/playground/package.json` 无此依赖 | 先跑 `pnpm install --frozen-lockfile && pnpm build:play` 验证；要么补依赖，要么移除该页引用 |

> 这四件事的优先级高于“把代码读漂亮”。第 1、2 条是数据/权限，第 3、4 条是“能不能部署”。

---

## 1. 项目现状体检

### 1.1 仓库里能确认的事实 ✅

- 后端用 FastAPI + SQLAlchemy 2 + psycopg 3 + PostgreSQL；入口 `backend/app/main.py`，25 个 router 已注册。
- 前端是 Vben Admin 5.5.9 的私有 fork，pnpm + Turborepo monorepo；**真正上线的应用是 `playground`，不是 `apps/web-antd`**。
- 业务页面主要用 Element Plus，壳层和表单适配器用 Ant Design Vue；表格有两套：`crud-page`（Univer）和 `system-table`（vxe-table）。
- 数据库里同时存在三代结构：`sql/database_ddl.sql`（旧 `sys_*`/`work_*`）、SQLAlchemy 模型（`biz_*`/`ai_*` 等）、`sql/ai_tables.sql`（手工留档）。
- AI 支持 OpenAI 兼容与 Anthropic 两类协议；AI 报告/PPT/企微周报是“任务化 + 轮询”的异步模式，任务存在进程内字典。
- Docker Compose 定义 postgres + backend + frontend 三个服务；前端镜像构建 `playground/dist`，nginx 反代 `/api/`。
- 仓库有 `skills/self-controlled`（给 AI 用的维护手册）和 `tools/mcp-self-controlled`（只读 MCP server）。

### 1.2 仓库里**不能**确认的事实 ⚠️

以下内容只在 `docs/deployment.md` 里有描述，仓库里没有对应文件：

- 生产用的 `docker-compose.server.yml`（仓库只有开发版 `docker-compose.yml`）；
- 生产用的 `nginx.frontend.conf`（仓库有 3 份 nginx 配置，但都没有 `/api` → `/api/v1` 重写，也没有 SSE 关缓冲）；
- frp 内网穿透、域名、HTTPS、服务器 `.env`、备份 cron；
- 线上数据库的真实结构与数据；
- CI 是否真的在当前仓库运行（见 §7.4 P2-23）。

**这意味着：这份仓库不是一份“克隆下来就能等价部署”的快照。** 读部署相关代码时，要区分“仓库里的开发编排”和“服务器上的生产编排”。

### 1.3 名义分层 vs 实际分层

`CLAUDE.md` 和 `backend/CLAUDE.md` 写的是标准分层：`api → schema → crud → model → database`。实际代码更像“按功能竖切”：

| 名义规则 | 代码实际 | 后果 |
| --- | --- | --- |
| 路由只做编排，业务在 crud/service | 绝大多数接口在 `api/v1/*.py` 里直接 `db.query`、直接 commit | 单文件很大（report.py 1,081 行、biz.py 1,052 行、ai_task.py 1,012 行） |
| Pydantic schema 校验请求 | `schemas/` 只有 auth、user、worklog 三个；业务接口大量 `body: Dict[str, Any]` | 字段类型、必填、长度基本靠前端和数据库约束 |
| 模型统一放 `models/` | `automation.py` 内联 3 张表、`custom.py` 内联 1 张表 | 找表结构要同时翻 models 和路由文件 |
| 配置统一从 `core/config.py` 读 | `config.py` 只读 `DATABASE_URL` / `JWT_SECRET` / `JWT_EXPIRE_MINUTES`；`main.py`、`auth.py`、`custom.py`、`apikey.py` 直接读 `os.environ` | `DEBUG`、`APP_ENV`、`LOG_LEVEL` 等环境变量实际不生效 |
| DDL 是数据库基线 | 真实业务表由 `create_all` 建；DDL 只有旧表 | 新增字段、升级已有库都没有可靠路径 |
| 所有接口统一 `{code, message, data}` | `worklog` 返回裸 list；PPT/CSV 导出返回文件流 | 前端拦截器对例外要特殊处理 |

**读代码的正确姿势**：不要按“层”找文件，按“功能”找。一个功能通常落在：`api/v1/<feature>.py` + `models/*.py` 里的表 + `frontend/playground/src/views/<domain>/<page>/index.vue` + `frontend/playground/src/api/*.ts`。

### 1.4 文档可信度分级

| 文档 | 可信度 | 说明 |
| --- | --- | --- |
| `README.md` | 高 | 定位、技术栈、启动命令基本准确；但部署命令默认仓库 compose 能直接跑，实际还要看 nginx |
| `docs/README.md` | 中 | 变更记录有价值，但同一次“表格改造”里前后两条互相矛盾（先说 Univer，后说 vxe-table）；`/ppt/`、`/drawnix/` 子应用在仓库里不存在 |
| `docs/reports/project-reading-report.md` | 低（已过期） | 2026-07-23 的快照，称 `report.py`/`plan.py` 是 0 字节；实际 `report.py` 已 40KB、`plan.py` 18KB，只有 `project.py`/`statistic.py` 仍为空 |
| `docs/work-module.md` | 低 | 列的 8 个页面里，`/work/maintain`、`/project/list`、`/project/config` 在当前路由中已不存在/被注释 |
| `docs/system-module.md` | 中 | 字段和接口大致对；但说四页共用 `crud-page`，实际系统管理用 `system-table`（vxe-table） |
| `docs/ai-module.md` | 中偏低 | 还是“本地 Ollama + qwen3-8b + 4 个页面”的版本；现在多了 provider 多协议、API Key、自动化、我的 Key |
| `docs/biz-api.md` | 高 | 通用 CRUD 契约与实现基本一致；并明确写了“前端写 `/api/biz/...`，由 nginx 重写”，是理解路径问题的关键 |
| `docs/deployment.md` | 高（但只代表生产） | frp、nginx rewrite、备份、构建坑都来自真实运维；但第 9 节待办已过时，且和仓库 compose 不是同一份 |
| `docs/STARTUP_AND_CONFIGURATION.md` | 中 | 端口/版本/命令可参考；部分环境变量并未被 `config.py` 读取 |
| `skills/self-controlled/SKILL.md` | 中 | 心智模型、踩坑清单很好；但路径仍是旧布局（`frontend/src/views`、`docker-compose.server.yml`、`nginx.frontend.conf`） |
| `backend/README.md` | 低（脚手架旧文） | 目录树里的 `database_ddl.sql`、`init_database.py`、`test_database.py` 都不在 backend 根目录；Python 3.8 / PG15 也已过时 |
| `docker/README.md` | 低 | 用的是 `admin/work_management` 旧库名和密码占位，与当前 compose 的 `postgres/self_controlled` 不一致 |

> 维护建议：以后每份文档开头加三行：`最后验证日期` / `对应代码版本` / `事实来源文件`。没有这三行的文档，默认当历史资料。

### 1.5 代码热点（改动风险最高的文件）

| 文件 | 规模 | 为什么是热点 |
| --- | --- | --- |
| `frontend/playground/src/components/crud-page/index.vue` | 1,564 行 | Univer 表格内核：加载、渲染、编辑、删除、日期控件、数据校验、自动保存都在里面 |
| `frontend/playground/src/views/custom/screen/editor.vue` | 1,199 行 | 拖拽画布、组件库、SQL 取数、样式、ECharts、菜单挂载 |
| `backend/app/api/v1/report.py` | 1,081 行 | 看板、思维导图、AI 生成、CSV、统计、周报文本，全在一个文件 |
| `backend/app/api/v1/biz.py` | 1,052 行 | 通用 CRUD + 字典 + 统计 + 系统管理，全站业务底座 |
| `backend/app/api/v1/ai_task.py` | 1,012 行 | 报告/企微/PPT 三种异步任务 + 提示词 + 任务状态 |
| `frontend/playground/src/views/report/ai/index.vue` | 948 行 | AI 报告页：任务轮询、格式切换、PPT 模板、数据集、导出 |
| `frontend/playground/src/views/report/board/index.vue` | 829 行 | 8 组 ECharts + KPI + 热力图 + AI/PPT 入口 |
| `frontend/playground/src/views/custom/conn/index.vue` | 808 行 | 数据连接卡片、表浏览、SQL 工作区、Excel 上传 |
| `backend/app/api/v1/automation.py` | 736 行 | 7 种动作、4 种触发器、调度循环、内联 3 张表 |
| `frontend/playground/src/views/work/calendar/index.vue` | 695 行 | 月历、节假日、记录、日程、提醒 |

**读这些文件的策略**：先读顶部注释和 `<template>` 结构，再读 `onMounted` / 主数据函数，最后只读你要改的那一段。不要从第 1 行开始逐行。

---

## 2. 全景架构

### 2.1 部署拓扑

**仓库里的开发编排**（`docker-compose.yml`）：

```text
postgres:16-alpine  (self_postgres, 512MB, volume postgres_data)
   │  健康检查通过后
   ▼
backend (python:3.12-slim, 1GB)
   command: cd /app/sql && python init_database.py && uvicorn ... --workers 1
   # AI 任务状态在进程内存（AI_TASKS），必须单 worker；多 worker 会导致轮询 missing
   │
   ▼
frontend (node:22 构建 → nginx:stable-alpine, 512MB, 8080)
   /            → playground/dist
   /api/        → http://backend:8000（保留 /api 前缀，没有 rewrite）
```

**生产实际**（据 `docs/deployment.md`）：Cloudflare/阿里云 frp → 服务器 127.0.0.1:8080 `self_frontend` → `/api/` rewrite 到 `/api/v1/` → `self_backend`；数据库只绑内网；每天 `pg_dump`。

两个关键差异：

1. **rewrite**：生产有，仓库没有。仓库内三份 nginx（`frontend/nginx.conf`、`docker/frontend/nginx.conf`、`frontend/scripts/deploy/nginx.conf`）都没有 `rewrite ^/api/(...)$ /api/v1/...`；Dockerfile 实际复制的是 `frontend/nginx.conf`。
2. **持久化**：生产前端是 bind mount 目录，后端是镜像；仓库 compose 的 uploads 目录没有卷，容器重建后上传文件丢失。

### 2.2 后端请求生命周期

```text
HTTP
 → CORSMiddleware（允许 CORS_ORIGINS 列表）
 → APIRouter 匹配（prefix 在 main.py include 时确定）
 → Depends(get_db) 打开 Session
 → Depends(get_current_user) 解 JWT、查 sys_user
 → require_perm(...) / _ensure(...) 校验权限码
 → 业务函数：SQLAlchemy 查询 / 写库 / 调 AI / 生成文件
 → success_response / fail_response 包装
 → JSON {code, message, data}

异常路径：
 ValueError → 200 + code 4000
 HTTPException → 原 HTTP 状态码 + code 4003
 其它 Exception → 200 + code 5000（不暴露堆栈）
```

需要记住的三个后果：

- **HTTP 状态码不可靠**：业务错误经常是 200；监控/网关只看状态码会漏报。
- **前端拦截器按 `code` 判断成功**：`defaultResponseInterceptor` 的 `successCode` 是 0，所以 `fail_response` 会进入错误分支。
- **HTTPException 的 code 一律 4003**：403、404、401 都会被前端显示成“无权限/无效凭证”一类文案，排查时要看后端日志或 response 原文。

### 2.3 前端启动、路由与权限

```text
index.html
 → main.ts
   → initPreferences(namespace, overridesPreferences)
   → migrateThemeOnce（清一次历史主题缓存）
   → import('./bootstrap')
      → initComponentAdapter（Ant Design Vue 组件注册给 Vben Form）
      → initSetupVbenForm（modelPropName 适配）
      → createApp
      → setupI18n → initStores(Pinia) → initTimezone
      → registerAccessDirective（v-access）
      → app.use(router)
      → app.use(VueQueryPlugin) → app.use(ElementPlus) → MotionPlugin
      → mount('#app')

router/guard.ts
 → 无 token：跳 /auth/login（core 路由除外）
 → 有 token 且未生成过路由：
     fetchUserInfo() → generateAccess({ roles, routes: accessRoutes })
       → generateAccessible(preferences.app.accessMode = 'frontend', ...)
       → import.meta.glob('../views/**/*.vue') 作为 pageMap
       → 静态路由 modules/*.ts 按角色过滤
       → injectMountedViews() 把 sys_menu 里挂载的自定义大屏补进 /custom
     → setAccessMenus / setAccessRoutes / setIsAccessChecked
     → 重定向到目标页
```

关键认知：

- **菜单是前端静态路由驱动的**（`packages/@core/preferences/src/config.ts` 默认 `accessMode: 'frontend'`，`playground/src/preferences.ts` 没有覆盖）。改 `sys_menu` 不会自动出现在侧边栏；只有“自定义大屏/报表”通过 `access.ts` 的注入逻辑例外。
- **`sys_menu` 目前主要服务于“菜单管理”页面和自定义页面挂载**；`menu/all` 在后端驱动模式下才用于生成菜单。
- **权限码是两套东西**：页面/菜单可见性由路由和角色过滤；按钮级由 `accessStore.accessCodes` + `v-access` / `hasAccessByCodes` 控制。两者都来自 `GET /api/v1/auth/codes`。

### 2.4 Monorepo 分层：只看该看的

```text
frontend/
├── apps/web-antd|web-ele|web-naive|web-tdesign   四套 UI 示例应用（不是本项目生产目标）
├── apps/backend-mock                              Nitro mock（开发可选）
├── packages/@core                                UI 无关核心（设计系统、ui-kit、preferences、composables）
├── packages/effects                               access / request / layouts / common-ui / plugins
├── packages/*                                     constants、icons、locales、stores、styles、types、utils
├── internal/*                                     Vite/TS/lint/Tailwind 工具
├── playground/                                    ★ 本项目真正的业务应用
└── docs/                                          Vben 官方文档站（不是本项目文档）
```

如果你只维护这个项目，**只需要读 4 个框架包**：

| 包 | 为什么读 |
| --- | --- |
| `packages/effects/request` | 请求客户端、拦截器、上传下载、SSE |
| `packages/effects/access` | `generateAccessible`、`useAccess`、`v-access` |
| `packages/@core/preferences` | 主题、布局、accessMode 默认值 |
| `packages/stores` | access store（token/codes/menus）、user store、tabbar |

其他 `packages/@core/ui-kit`、`common-ui`、`layouts` 只需知道“有这个东西”，改业务时按需查。

**UI 混用是事实，不是 bug**：壳层是 Ant Design Vue（Vben 默认），业务页面大量直接写 Element Plus（`el-form`、`el-table`、`ElMessage`），表格又引入 Univer/vxe-table。好处是开发快，代价是包体大、交互风格不统一、暗色主题要分别适配。

### 2.5 数据层：三代同堂

| 来源 | 内容 | 何时执行 | 是否可信 |
| --- | --- | --- | --- |
| `backend/sql/database_ddl.sql` | 旧版 `sys_department`、`sys_role`、`sys_user`、`sys_menu`、`work_daily`、`project_info`、`annual_plan` 等 15 张表 + 种子数据 | 每次 backend 容器启动时由 `init_database.py` 执行；Postgres 首次初始化也会挂载执行 | 只覆盖旧表；**开头 DROP TABLE，不能当迁移用** |
| `backend/app/models/*.py` + `main.py` 的 `create_all` | `biz_*`、`ai_*`、`biz_conn`、`biz_auto_*` 等实际业务表 | 每个 worker 启动时执行 | 只建缺失表；**不会改已有列、不会加索引、不会迁移数据** |
| `backend/sql/ai_tables.sql` | AI 5 张表的建表留档 | 手工执行 | 文档性质；真实表由 create_all 建 |

**陷阱一**：`backend/app/core/database.py` 自己 `declarative_base()` 了一个 `Base`，而所有模型用的是 `app/models/base.py` 里的另一个 `Base`。`main.py` 的 `create_all` 用的是后者，所以能建表；但 `database.init_db()` 用的是前者，等于空操作。两套 Base 是隐患。

**陷阱二**：模型字段加了、数据库没加，`create_all` 不会 ALTER。线上表现就是“加字段后接口 500”。必须手工 `ALTER TABLE` 或引入迁移。

**陷阱三**：`database.py` 里 `create_engine(..., echo=True)` 会打印所有 SQL；生产日志量和敏感参数都受影响。

**表的三类**：

1. 真正在用的：`sys_user`、`sys_role`、`sys_department`、`sys_menu`、`biz_daily`、`biz_ledger`、`biz_project`、`biz_plan`、`biz_issue`、`biz_study`、`biz_bug`、`biz_project_info`、`biz_proj_link`、`biz_ppt_doc`、`biz_ppt_template`、`biz_mindmap`、`biz_calendar_event`、`biz_learn`、`biz_conn`、`biz_screen`、`biz_prompt`、`biz_auto_job`、`biz_auto_log`、`biz_rest_day`、`ai_*`、`sys_dict*`。
2. 旧模型仍注册、会被建出来但业务不用的：`work_daily`、`project_info`、`project_statistic`、`annual_plan`、`work_problem`、`work_task`、`report_template`、`sys_message`（自动化还在用）、`sys_permission_code`、`sys_user_role_permission`、`sys_timezone`（时区接口在用）。
3. `project.py`、`statistic.py` 这两个路由文件是 0 字节，但对应模型还在。

### 2.6 权限模型

```text
sys_user.role_id ──► sys_role.role_code / permissions(JSONB)
                          │
                          ▼
             GET /api/v1/auth/codes
                          │
        ┌─────────────────┴──────────────────┐
        ▼                                    ▼
前端 accessStore.accessCodes          后端 require_perm(code) / _ensure(code)
→ v-access / hasAccessByCodes          → 403 + code 4003
→ 按钮显示/隐藏                         → 接口拒绝
```

细节：

- 超级管理员判断是硬编码：`username == "admin"` 或 `role.role_code == "admin"`（`core/perms.py:163-172`）。没有“多超级管理员”概念。
- 权限码格式 `页面.动作`，如 `work.daily.create`；`PERMISSION_TREE` 是唯一清单（`core/perms.py`），但它里面 **`project` 模块出现了两次**，`project.detail` 也重复。静态展开约 **97 个权限码**（98 个动作、去重后 97），与 `docs/permission.md` 写的“53 项”明显不一致。
- `sys_role.data_scope` 字段存在，前端角色页也提供了“数据权限”下拉（`views/system/role/index.vue:21-35`），但后端 **没有任何地方读取 `data_scope`**。真正生效的只有 `BizDaily` 列表里的“admin 看全部 / 其他人看自己”。
- 这是典型的“AI 生成但只完成一半”的功能：UI 看起来完整，后端没实现。

### 2.7 AI 能力链路

```text
ai_provider（name/base_url/api_key/protocol/model/enabled/is_default）
ai_config（system_prompt/temperature/max_tokens...）
        │
        ▼
core/ai_client.py
  ├─ protocol=openai     POST {base}/v1/chat/completions，Bearer
  └─ protocol=anthropic  POST {base}/v1/messages，x-api-key + version
        │  (build_request → call / stream → parse_response)
        ▼
ai.py        /ai/chat、/ai/chat/stream、/ai/conversations、/ai/usage
report.py    /report/generate（同步）
ai_task.py   /report/task/start + /report/task/{id}（异步，进程内 AI_TASKS）
automation.py 定时动作里的 AI 日报/周报
        │
        ▼
ai_conversation / ai_message / ai_usage / ai_api_key / ai_key_audit
```

要点：

- `ai.py` 的 provider Key 是明文存 `ai_provider.api_key`（管理页只返回掩码）；`apikey.py` 另有一套加密 Key 管理，两者不是同一套。
- `ai_task` 的三类任务是 `report` / `wecom` / `ppt`，通过 `_step(tid, ...)` 记录执行步骤，前端 2 秒轮询。
- **任务状态在 `AI_TASKS` 进程内字典里**（`ai_task.py:108`，注释写“单 worker 足够”），所以 uvicorn 必须 `--workers 1`：多 worker 时任务可能在 A worker 创建、轮询打到 B worker，直接返回 `missing`。同理，`automation.py` 的 `scheduler_loop` 每个 worker 都会跑一份，多 worker 会重复执行定时任务。
- AI 失败时会走 `_fallback_markdown` 规则版，前端显示 `aiUsed=false`；这是有意的降级，不是 bug。

### 2.8 自定义大屏 / 报表链路

```text
/custom/conn（数据连接）
  → biz_conn（host/port/db/user/password 加密/advanced）
  → connmeta.py：列连接、表、字段、预览、SQL 执行
       SAFE_SQL 正则只允许 select/with/show/describe/desc/explain
       FORBIDDEN 正则拦 insert/update/delete/drop/alter/...
       ⚠️ 黑名单不覆盖 pg_read_file、dblink 等数据库函数；只读账号才是根治

/custom/screen/edit/:id（大屏编辑器）
  → 画布尺寸 + widgets[]（kpi/bar/line/pie/table/text/progress）
  → 每个 widget 配 conn_id + sql + 维度/指标列
  → screenApi.runSql → POST /api/custom/screens/run → 返回 columns/rows
  → spec 存 biz_screen.spec(JSONB)
  → 预览：custom/view/index.vue 或 widget-renderer.vue → ECharts

挂菜单：
  → POST /api/custom/screens/{sid}/mount → 写 sys_menu
  → 前端刷新后 router/access.ts 的 injectMountedViews()
    GET /custom/screens-mounted → 把条目注入 /custom 路由
```

这是全项目技术密度最高的一块：外部数据库连接、SQL 安全、可视化拖拽、菜单注入都在这里。建议最后读，但读之前先读 `custom.py` 和 `connmeta.py`。

---

## 3. 目录地图（读什么、跳过什么）

| 路径 | 作用 | 优先级 | 备注 |
| --- | --- | --- | --- |
| `README.md` / `CLAUDE.md` | 定位、规则、命令 | P0 | 规则仍有约束力，但数据库基线说法过时 |
| `docker-compose.yml` / `.env.example` | 运行拓扑与环境变量 | P0 | 与生产编排不同，见 §2.1 |
| `backend/app/main.py` | 路由总装配 + lifespan | P0 | 25 个 include，先看这里列模块 |
| `backend/app/core/{config,database,deps,security,perms}.py` | 配置、会话、认证、权限 | P0 | 认证与权限的全部真相 |
| `backend/app/core/{ai_client,exporter}.py` | AI 协议适配、导出 | P1 | 读 AI/导出前必看 |
| `backend/app/api/v1/biz.py` | 通用 CRUD + 字典 + 统计 | P0 | 全站业务底座 |
| `backend/app/api/v1/{report,ai,ai_task}.py` | 汇报/AI/任务 | P1 | 三个大文件，按链路读 |
| `backend/app/api/v1/{custom,connmeta,screen}.py` | 数据连接/大屏 | P2 | 最后读 |
| `backend/app/api/v1/{plan,bug,calendar,mindmap,ppt,export,dataset,prompt,apikey,projlink,project_info}.py` | 各业务域 | P1/P2 | 用到再读 |
| `backend/app/api/v1/{auth,user,menu,timezone,system,worklog}.py` | Vben 脚手架/遗留 | P1（仅 auth/user） | 其余可跳过 |
| `backend/app/api/v1/{project,statistic}.py` | 空文件 | 跳过 | 0 字节，未注册 |
| `backend/app/models/*.py` | 表结构 | P0 | `biz.py` 是必读 |
| `backend/app/models/{worklog,project,plan,notification,report}.py` | 旧模型 | 跳过 | 业务已不用（`SysMessage` 除外） |
| `backend/app/schemas/` | Pydantic 模型 | P2 | 只有 auth/user/worklog |
| `backend/app/crud/` | 数据访问 | P2 | 只有 `user.py` 有内容 |
| `backend/app/utils/response.py` | 统一响应 | P0 | 20 行，必看 |
| `backend/sql/database_ddl.sql` | 旧库 DDL | P1 | 看开头 DROP 和 sys_* 表 |
| `backend/sql/init_database.py` | 初始化脚本 | P0 | 看它如何执行 DDL、逐条 commit |
| `backend/sql/ai_tables.sql` | AI 表留档 | P2 | 手工用 |
| `backend/testPy/` | 维护脚本 | 跳过 | 不是测试套件 |
| `frontend/playground/src/main.ts` / `bootstrap.ts` | 启动 | P0 | 前端入口 |
| `frontend/playground/src/preferences.ts` | 主题/布局覆盖 | P1 | 默认浅色、logo、页脚 |
| `frontend/playground/src/router/{index,guard,access}.ts` | 路由与权限 | P0 | 菜单来源真相 |
| `frontend/playground/src/router/routes/modules/*.ts` | 菜单定义 | P0 | 加页面必改 |
| `frontend/playground/src/api/{request,biz,report}.ts` 等 | 接口封装 | P0 | 请求链 |
| `frontend/playground/src/store/auth.ts` | 登录/登出/用户信息 | P0 | |
| `frontend/playground/src/components/crud-page/` | Univer 表格 | P0（结构） | 改动风险最高 |
| `frontend/playground/src/components/system-table/` | vxe 表格 | P1 | 系统管理 |
| `frontend/playground/src/views/work/` | 工作记录 8 页 | P0 | 最贴近业务 |
| `frontend/playground/src/views/project/` | 项目 4 页 | P1 | |
| `frontend/playground/src/views/report/` | 汇报 8 页 | P1 | |
| `frontend/playground/src/views/ai/` | AI 6 页 | P1 | |
| `frontend/playground/src/views/custom/` | 大屏/报表/连接 | P2 | 最复杂 |
| `frontend/playground/src/views/system/` | 系统管理 5 页 | P1 | |
| `frontend/playground/src/views/learn/` | 学习资料 | P2 | md-editor |
| `frontend/playground/src/views/demos`, `examples` | Vben 演示 | 跳过 | 仅管理员可见，生产应移除 |
| `frontend/playground/src/views/system/*/list.vue`、`data.ts` | 旧 vxe 页面 | 跳过 | 当前用 index.vue |
| `frontend/playground/src/views/work/maintain/` | 维护项目页 | 跳过 | 路由已不在 |
| `frontend/playground/src/views/project/list/` | 项目列表页 | 跳过 | 路由被注释 |
| `frontend/packages/@core/ui-kit`、`common-ui`、`layouts` | 框架 | 按需 | 不要通读 |
| `frontend/apps/web-*` | 四套示例应用 | 跳过 | 不是生产目标 |
| `frontend/docs/` | Vben 文档站 | 跳过 | 不是本项目文档 |
| `skills/self-controlled/` | 给 AI 的维护手册 | P1 | 好用的心智模型，路径有旧版 |
| `tools/mcp-self-controlled/` | 只读 MCP server | P2 | 可用来查库/看接口 |
| `scripts/` | 导入/清洗/生成文档 | P2 | 上线后基本不用 |
| `docs/` | 文档 | P1 | 先看本文和 `deployment.md` |

### 3.1 必须读（约 14 个文件）

`README.md`、`docker-compose.yml`、`backend/app/main.py`、`core/deps.py`、`core/perms.py`、`core/security.py`、`utils/response.py`、`api/v1/biz.py`、`models/biz.py`、`frontend/playground/src/main.ts`、`bootstrap.ts`、`router/guard.ts`、`router/access.ts`、`api/request.ts`。

### 3.2 可跳过的死代码 / 遗留

- 后端：`api/v1/project.py`、`statistic.py`（0 字节）；`worklog.py`（双 prefix、无鉴权、非统一响应，实际没在用）；`crud/project.py`、`crud/worklog.py`（0 字节）；`schemas/common.py`、`utils/pagination.py`（0 字节）。
- 后端模型：`worklog.py`、`project.py`、`plan.py`、`notification.py`（除 `SysMessage`）、`report.py`。
- 前端：`views/demos/**`、`views/examples/**`、`views/system/{role,menu,dept}/list.vue` + `data.ts`、`views/project/list/**`、`views/work/maintain/**`。
- 框架：`packages/@core/ui-kit`、`packages/effects/common-ui`、`layouts` 的内部实现；`apps/web-*`；`frontend/docs`。

> 跳过不等于删除。删之前先确认真实路由/引用；这份清单只帮你省时间。

---

## 4. 三条主线，跟一遍就懂

### 4.1 主线一：登录 → 用户信息 → 权限码 → 菜单

按顺序打开：

1. `frontend/playground/src/views/_core/authentication/login.vue`：登录表单 → `authStore.authLogin`。
2. `frontend/playground/src/store/auth.ts`：`loginApi` → 存 token → 并行 `fetchUserInfo` + `getAccessCodesApi`。
3. `frontend/playground/src/api/core/auth.ts`：`POST /v1/auth/login`、`GET /v1/auth/codes`。
4. `backend/app/api/v1/auth.py`：`login` 校验用户 → `create_access_token(subject=user.id)` → 返回 `accessToken`。
5. `backend/app/core/deps.py`：`get_current_user` 解 JWT、`int(sub)`、查 `sys_user`。
6. `backend/app/api/v1/user.py`：`/user/info` 返回 `realName` + `roles=[role_code]`。
7. `backend/app/core/perms.py`：`get_user_permissions` 读 `role.permissions`，超级管理员返回全部。
8. `frontend/playground/src/router/guard.ts` → `access.ts`：生成可访问路由和菜单。
9. `frontend/playground/src/views/system/role/index.vue`：权限树授权，`PUT /admin/roles/{id}/permissions`。
10. `backend/app/api/v1/biz.py:904-963`：权限树的读写接口。

**要观察的点**：

- token 存在哪、刷新逻辑（`api/request.ts` 的 `doRefreshToken`）；后端 refresh 只接受仍有效的 access token。
- `roles` 只返回一个 `role_code`，不是多角色。
- 菜单来自静态路由；`sys_menu` 改了不起作用。
- 权限码是“页面.动作”，前端按钮用 `hasAccessByCodes([...])`。

**动手练习**：新建一个 `viewer` 用户，登录后确认侧边栏只剩工作记录/汇报中心，直接访问 `/system/user` 应 403；用 curl 不带 token 调 `/api/v1/biz/daily` 应 401。

### 4.2 主线二：日常记录（最典型的 CRUD + 表格）

```text
/work/daily（路由）
 → views/work/daily/index.vue（fields 声明）
 → components/crud-page/index.vue（Univer 初始化 + load）
 → api/biz.ts: list('biz','daily', params)
 → GET /api/biz/daily
 → （nginx rewrite）GET /api/v1/biz/daily
 → api/v1/biz.py: list_items
      _ensure(work.daily.view)
      _list_entity → _apply_filters（普通用户 user_id 过滤）
      _dict → success_response({total,page,pageSize,items})
 → 回填 Univer 网格

保存：
单元格编辑 → Univer SheetValueChanged → scheduleSync 防抖
 → 读回整表 → 与 rows 做 diff → bizApi.update('biz','daily', id, changed)
 → PUT /api/biz/daily/{id}
 → update_item：_coerce 类型转换 → 重算 diff_hours → commit → _dict
```

**Univer 关键机制**（`crud-page`）：

- 隐藏 ID 列（`hideColumn(0)`），日期列双击弹原生日期控件，下拉用数据校验；
- `setValue({v, s})` 是**合并样式**，清样式要显式传 `null`；
- 不要在值变更事件里 `setValue`，会死循环；样式更新用 `scheduleRestyle()` 防抖；
- 删除有安全阀：缺失行数比例过高时跳过自动删除（`verifyRows`），右键删除走精确 ID；
- 加载固定 `pageSize: 3000`，客户端排序；数据量再大要改服务端分页。

**要观察的点**：

- 新增时后端自动写 `user_id/user_name`、重算 `diff_hours`；前端不传这些。
- 列表按 `user_id` 过滤，但 `PUT`/`DELETE` **没有做归属校验**（见 §7.4 P1-7）。
- `crud-page` 的 props 里没有 `pageSize`/`minWidth`/`span`/`allowEmpty`，但多个页面在传；这些属性被忽略（见 P2-17）。
- 休息行约定：`rest_hours > 0` 且 `content` 为空时，`project/work_type/difficulty/urgency` 应为 NULL，否则统计出现“未填写”。

**动手练习**：用两个用户各建一条记录，用 B 的 token 直接 `PUT` A 的记录 ID，观察是否成功；把一条记录的 `work_type` 置空再查统计，观察“未填写”口径。

### 4.3 主线三：AI 报告（异步任务 + AI + 导出）

```text
/report/ai
 → reportApi.taskStart({ mode:'report', type, start, end, format, model, extra })
 → POST /api/report/task/start
 → ai_task.task_start：_new_task → asyncio.create_task(_run_report_task)
      _step(tid, "取数") → _data_digest(db, start, end, is_admin, user_id)
      _step(tid, "生成") → _ai_write(prompt, digest, db, provider_id, model)
           → 选 provider（默认/指定） → core/ai_client.call（openai/anthropic）
           → 失败则 _fallback_markdown(kind, digest)
      _finish(tid, status='done', content=markdown)
 → 前端 2s 轮询 GET /api/report/task/{tid}
 → 渲染 Markdown → 可导出 docx/pdf/pptx
      → reportApi.exportReport → fetch POST /api/report/export
      → core/exporter：python-docx / reportlab / python-pptx
 → 或 save-doc → POST /api/report/save-doc → biz_ppt_doc
```

**要观察的点**：

- `AI_TASKS` 是进程内字典（TTL 1 小时），重启丢失；必须单 worker，多 worker 下轮询可能落到另一个 worker。
- `_data_digest` 的 `is_admin` 判断是 `username == "admin"`，不是角色。
- `_ai_write` 的 provider 选择、协议差异、thinking 参数、失败降级。
- 导出接口只校验 `report.ai.view`，不校验数据归属（导出内容来自当前用户还是全部，取决于生成时的 digest）。
- PPT 生成是 `mode='ppt'`，和 AI 报告共用任务框架。

**动手练习**：启动任务后立刻重启后端，观察轮询结果；把 provider 改成错误 key，观察降级和 `aiUsed` 字段；导出三种格式各一次，检查中文/表格/页数。

### 4.4 选读：自定义大屏

按 `custom/conn/index.vue` → `api/screen.ts` → `backend/custom.py` → `connmeta.py` → `screen.py` → `custom/screen/editor.vue` → `widget-renderer.vue` 的顺序读。重点看：

- 连接密码加解密（`custom.py` 的 `_enc/_dec`）；
- SQL 只读校验（`connmeta.py` 的 `SAFE_SQL/FORBIDDEN`）；
- `spec` JSONB 的结构（`screen.ts` 的 `ScreenSpec`）；
- 挂菜单后如何注入前端路由（`router/access.ts` 的 `injectMountedViews`）。

---

## 5. 模块地图

| 域 | 前端页面 / 路由 | 后端路由 / 文件 | 主要表 | 说明 |
| --- | --- | --- | --- | --- |
| 概览 | `/analytics`、`/workspace` | `biz/stats/*` | 聚合 | 从 Vben 演示页改成真实数据；`views/dashboard/*` |
| 工作记录 | `/work/calendar` | `calendar.py` | `biz_calendar_event`、`biz_daily` | 节假日用 `chinese_calendar`；全局提醒轮询 |
| 工作记录 | `/work/daily` | `biz.py` entity `daily` | `biz_daily` | Univer 表格；自动算 `diff_hours` |
| 工作记录 | `/work/ledger` | `biz.py` entity `ledgers` | `biz_ledger` | 缺失功能/待办；多选负责人 |
| 工作记录 | `/work/plan` | `plan.py` + `biz.py` entity `plans` | `biz_plan` | 按年拆分、导出多 sheet、AI 建议/采纳 |
| 工作记录 | `/work/issue` | `biz.py` entity `issues` | `biz_issue` | 问题登记 + 根因/整改 |
| 工作记录 | `/work/study` | `biz.py` entity `studies` | `biz_study` | 学习记录 |
| 工作记录 | `/work/config` | `biz.py` 字典接口 | `sys_dict`、`sys_dict_item` | 下拉候选 + 颜色 |
| 工作记录 | `/work/stats` | `biz/stats/work` | 聚合 | 按项目/类型/难度/人员/日期 |
| 项目管理 | `/project/board` | `bug.py:/project-board`、`project_info.py:/detail/{id}`、`biz/projects` | `biz_project`、`biz_bug`、`biz_daily` | 项目周期/工时/Bug/进度一览 |
| 项目管理 | `/project/links` | `projlink.py` | `biz_proj_link` | 线上/测试/SVN 链接 |
| 项目管理 | `/project/info` | `project_info.py` | `biz_project_info`、`biz_project` | 知识库 + 附件上传 + 拖拽排序 |
| 项目管理 | `/project/bug` | `bug.py` | `biz_bug` | 状态流转 + 附件 + 看板 |
| 汇报中心 | `/report/board` | `report.py:/dashboard`、`/analytics` | 聚合 | 8 组 ECharts + KPI + 热力图 |
| 汇报中心 | `/report/mindmap` | `report.py:/mindmap` + `biz/mindmaps` | `biz_mindmap` | mind-elixir 编辑器；四类视图 + AI |
| 汇报中心 | `/report/ppt`（+ gen/preview/edit） | `ppt.py` + `biz/pptDocs`、`biz/pptTemplates` | `biz_ppt_doc`、`biz_ppt_template` | 模板上传/解析/生成/预览 |
| 汇报中心 | `/report/ai` | `ai_task.py` + `report.py` + `export.py` | `ai_usage`、`biz_ppt_doc` | 任务轮询 + 导出 |
| 汇报中心 | `/report/prompt` | `prompt.py` | `biz_prompt` | 提示词可改、可重置 |
| AI 助手 | `/ai/chat` | `ai.py` | `ai_conversation`、`ai_message`、`ai_usage` | SSE 流式 + 会话管理 |
| AI 助手 | `/ai/mykey` | `apikey.py`（private） | `ai_api_key`、`ai_key_audit` | 个人 Key |
| AI 助手 | `/ai/settings` | `ai/config`、`ai/providers/{id}/test` | `ai_config`、`ai_provider` | 参数 + 连通性 |
| AI 助手 | `/ai/manage` | `ai.py` providers/usage | `ai_provider`、`ai_usage` | 管理员的 Key/用量 |
| AI 助手 | `/ai/console` | 无 | 无 | iframe `http://127.0.0.1:11434/`，占位/遗留 |
| AI 助手 | `/ai/automation` | `automation.py` | `biz_auto_job`、`biz_auto_log`、`biz_rest_day`、`sys_message` | 7 种动作 + 调度 |
| 学习中心 | `/learn/docs` | `biz/learns` | `biz_learn` | md-editor 编辑/预览 |
| 系统管理 | `/system/user` | `biz.py` `admin/users` + `/admin/options` | `sys_user` | system-table（vxe） |
| 系统管理 | `/system/role` | `biz.py` `admin/roles` + 权限树 | `sys_role` | 授权弹窗 |
| 系统管理 | `/system/menu` | `biz.py` `admin/menus` + `menu.py` | `sys_menu` | 与静态路由解耦 |
| 系统管理 | `/system/dept` | `biz.py` `admin/depts` | `sys_department` | 部门树 |
| 系统管理 | `/system/apikey` | `apikey.py`（public） | `ai_api_key` | 与 `/ai/mykey` 页面高度重复 |
| 自定义页面 | `/custom/conn` | `custom.py` + `connmeta.py` | `biz_conn` | 连接管理 + 表浏览 + SQL |
| 自定义页面 | `/custom/screen` | `screen.py` | `biz_screen` | 大屏列表/编辑器 |
| 自定义页面 | `/custom/report` | `screen.py` | `biz_screen` | 报表列表/编辑器 |
| 自定义页面 | `/custom/view/:id` | `screen.py:/preview` | `biz_screen` | 预览/挂菜单后访问 |
| 平台/遗留 | 无直接页面 | `auth.py`、`user.py`、`menu.py`、`system.py`、`timezone.py` | `sys_*` | Vben 脚手架；只保留 auth/user |
| 平台/遗留 | 无 | `worklog.py` | `work_daily` | 双 prefix + 无鉴权，未在用 |

---

## 6. 学习路线：从哪学、学什么

### 6.0 前置知识

| 主题 | 需要程度 | 项目里的“教材” |
| --- | --- | --- |
| Vue 3 `<script setup>`、`ref/computed/watch` | 必须 | `views/work/daily/index.vue`（47 行，最小页面） |
| Vue Router（静态路由、动态路由） | 必须 | `router/routes/modules/work.ts`、`router/guard.ts` |
| Pinia | 必须 | `store/auth.ts`、`packages/stores` |
| TypeScript 基础 | 必须 | 所有 `.ts`；看不懂类型时先查 `packages/types` |
| axios / 拦截器 | 必须 | `api/request.ts`、`packages/effects/request` |
| Element Plus | 必须 | 业务页面全部在用 |
| Ant Design Vue | 了解 | 壳层、Vben 表单/弹窗；`adapter/component` |
| Vben 的 access/adapter | 必须 | `router/access.ts`、`packages/effects/access` |
| Univer API | 改表格才学 | `components/crud-page/index.vue`；官方文档 |
| ECharts | 改图表才学 | `views/report/board/index.vue` |
| FastAPI（Depends、APIRouter、lifespan） | 必须 | `main.py`、`core/deps.py` |
| SQLAlchemy 2（Session、Column、JSONB） | 必须 | `models/biz.py`、`api/v1/biz.py` |
| PostgreSQL（索引、事务、JSONB） | 必须 | `sql/database_ddl.sql` |
| JWT / bcrypt / RBAC | 必须 | `core/security.py`、`core/perms.py` |
| SSE / StreamingResponse | 改 AI 才学 | `ai.py:/chat/stream`、`ai/chat/index.vue` |
| python-docx / reportlab / python-pptx | 改导出才学 | `core/exporter.py` |
| Docker Compose / Nginx | 部署才学 | `docker-compose.yml`、`docs/deployment.md` |
| pnpm workspace / Turborepo | 改构建才学 | `frontend/package.json`、`turbo.json` |

### 6.1 阶段 0：跑起来并观察（0.5～1 天）

**读**：`README.md`、`.env.example`、`docker-compose.yml`、`docs/STARTUP_AND_CONFIGURATION.md`。

**做**：

```powershell
# 后端（在仓库根目录执行；需要本机 PostgreSQL 或先用 Docker 起库）
cd .\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PYTHONPATH = (Resolve-Path .).Path
cd sql
python init_database.py
cd ..
$env:DATABASE_URL = "postgresql+psycopg://postgres:<密码>@localhost:5432/self_controlled"
$env:JWT_SECRET = "<随机串>"
uvicorn app.main:app --reload --port 8000
```

```powershell
# 前端
cd .\frontend
pnpm install
pnpm dev:play        # 或 pnpm dev，然后选 playground
```

**观察**：

- `http://localhost:8000/docs` 的接口清单，和 `main.py` 的 include 对得上吗？
- 登录后浏览器 DevTools → Network：`/api/v1/auth/login`、`/api/v1/user/info`、`/api/v1/auth/codes`、`/api/v1/menu/all` 各返回什么？
- 业务页面的请求是 `/api/biz/...` 还是 `/api/v1/biz/...`？如果 404，就是 §0.5 第 3 条。
- 数据库里 `\dt` 看到哪些表？哪些是 DDL 的、哪些是 create_all 的？

**过关标准**：能用 admin 登录、能打开 `/work/daily` 并新增一条记录、能在 `/docs` 找到 `/api/v1/biz/daily`。

### 6.2 阶段 1：骨架（1～2 天）

**读**：`backend/app/main.py`、`core/{config,database,deps,security,perms}.py`、`utils/response.py`、`api/v1/auth.py`、`user.py`；前端 `main.ts`、`bootstrap.ts`、`preferences.ts`、`router/{guard,access}.ts`、`api/request.ts`、`store/auth.ts`。

**学**：FastAPI 依赖注入、JWT、统一响应、Vben 启动链、静态路由 + accessMode、请求拦截器。

**练**：

- 给 `auth.py` 加一个 `/me` 接口，返回当前用户 + 权限码数量；前端在 `api/core/auth.ts` 加调用。
- 画一张“登录一次发生了哪些请求”的时序图（手画即可）。
- 把 `debug=True` 改成 `settings.DEBUG`，并让 `config.py` 读取 `DEBUG`（先别提交，作为练习）。

**过关标准**：能不看代码说出 token 从哪来、存哪、怎么带到请求头、失效后怎么刷新；能说出 `accessMode` 三种模式的区别。

### 6.3 阶段 2：通用 CRUD + 表格（2～3 天）

**读**：`api/v1/biz.py`（重点 `BIZ_ENTITIES`、`_apply_filters`、`_register`、`_ensure`）、`models/biz.py`、`frontend/playground/src/api/biz.ts`、`components/crud-page/index.vue`（先读 props + `load` + `renderSheet` + `verifyRows`）、`views/work/daily/index.vue`、`views/work/ledger/index.vue`。

**学**：一套 CRUD 如何覆盖多实体、字段类型转换 `_coerce`、按用户过滤、Univer 的读写/样式/删除安全阀。

**练**：

- 给 `BIZ_ENTITIES` 加一个实体（比如 `notes`），建模型、建表、加权限码、加页面、加路由。完整走一遍，记录每一步改了哪些文件。
- 用 curl 跑一遍 list/detail/create/update/delete，观察 `code` 和 HTTP 状态码。
- 把 `crud-page` 的 `pageSize: 3000` 改成 50，观察是否分页（大概率没有，因为组件没消费这个 prop）。

**过关标准**：能解释 `ENTITY_PERM` 的作用、`_ensure` 和 `require_perm` 的区别、Univer 删除为什么需要安全阀。

### 6.4 阶段 3：业务域逐个过（3～4 天）

按这个顺序，每天 1～2 个域：

1. **日历**：`calendar.py` + `views/work/calendar`。学 `chinese_calendar`、月视图、提醒。
2. **年度计划**：`plan.py` + `views/work/plan`。学多 sheet 导出、AI 建议/采纳。
3. **问题/学习/台账**：三个 `crud-page` 薄页面。学字段声明和字典下拉。
4. **项目看板/信息/链接/Bug**：`bug.py`、`project_info.py`、`projlink.py`。学聚合查询、附件上传、状态流转。
5. **汇报中心**：`report.py` + `views/report/{board,mindmap,ppt}`。学 ECharts、mind-elixir、模板解析。
6. **AI 报告**：`ai_task.py` + `views/report/ai`。学异步任务、轮询、导出。
7. **AI 对话/Key/配置**：`ai.py`、`apikey.py`、`views/ai/*`。学 SSE、provider、Key 加密。

**练**：每个域挑一个接口，用 curl 跑成功 + 未登录 + 无权限 + 非法输入四种情况，记录结果。遇到 403/200 的差异，回到 §2.2。

**过关标准**：能画出一张“页面 → API → 表”的映射表；能指出该域里至少一个 AI 生成留下的半成品。

### 6.5 阶段 4：AI 与导出（2 天）

**读**：`core/ai_client.py`、`ai.py`（chat/stream）、`ai_task.py`（三种 runner）、`core/exporter.py`、`export.py`、`views/report/ai`、`views/ai/chat`。

**学**：OpenAI/Anthropic 协议差异、SSE、thinking 参数、降级策略、docx/pdf/pptx 生成。

**练**：写一个最小脚本，用 `ai_client.call` 直接调一个 provider；再写一个 pytest，mock httpx 返回，断言 `parse_response` 对两种协议都能解析。

**过关标准**：能解释为什么 AI 任务在多 worker 下会“missing”；能说出三种导出各自用的库和入口函数。

### 6.6 阶段 5：自定义页面（2 天）

**读**：`custom.py`、`connmeta.py`、`screen.py`、`api/screen.ts`、`views/custom/conn`、`views/custom/screen/editor.vue`、`widget-renderer.vue`。

**学**：外部数据库连接、SQL 只读校验、JSONB spec、拖拽画布、ECharts 渲染、菜单注入。

**练**：建一个 PostgreSQL 连接 → 浏览表 → 跑一条 `select` → 建一个只有 KPI + 柱状图的大屏 → 挂到菜单 → 刷新侧边栏确认出现。

**过关标准**：能指出 SQL 校验的黑名单缺口；能解释 `spec` 的最小结构；能说出挂菜单后前端为什么能显示。

### 6.7 阶段 6：系统管理 + 部署 + 数据（2 天）

**读**：`views/system/{user,role,menu,dept,apikey}`、`biz.py` 的 admin 部分、`menu.py`、`sql/init_database.py`、`database_ddl.sql`、`docker/*`、`docs/deployment.md`。

**学**：权限树、部门树、菜单同步、数据库初始化、Docker/Nginx、备份恢复。

**练**：在隔离库跑两次 `init_database.py`，观察第二次的行为；用 `docker compose config` 检查环境变量；用 `pg_dump` 备份再恢复一次。

**过关标准**：能解释为什么重启后用户消失；能说出生产 nginx 需要哪条 rewrite；能独立完成一次“改后端 → build → up → 验证”。

### 6.8 如果只有 2 天 / 1 周

- **2 天**：阶段 0 + 阶段 1 + 阶段 2 的 `daily` 链路 + 阶段 6 的部署风险。目标是“能安全地改一个小功能，不踩数据/权限坑”。
- **1 周**：阶段 0～3 + 阶段 5 的只读理解 + §7 的问题清单。目标是“能接手维护，知道哪里不能碰”。
- **2 周**：全部阶段 + 至少补 3 个测试 + 修掉 §7.4 的 2 个 P0。

### 6.9 大文件阅读法

**读 1,000 行的 Vue 文件**：

1. 先读 `<template>` 的顶层结构（有哪几个区、哪些弹窗、哪些表格）；
2. 再读 `<script setup>` 顶部的 `ref/reactive`（页面有哪些状态）；
3. 找 `onMounted` / `load` / `fetch`（数据从哪来）；
4. 找保存/删除/导出函数（副作用在哪）；
5. 找 `watch/computed`（隐式联动）；
6. 最后才看样式，除非你在调布局。

**读 1,000 行的 FastAPI 文件**：

1. 顶部 docstring + imports（依赖了哪些模型/工具）；
2. 常量、工具函数、正则（往往藏着业务规则）；
3. 按 `@router` 装饰器扫一遍 endpoint 清单；
4. 每个 endpoint 看 `Depends`（权限）、查询、commit、异常/降级；
5. 标出“跨文件 import”（比如 `ai_task` 反向 import `report`），这些是耦合点。

### 6.10 读完自测 15 题

1. 前端菜单来自哪里？为什么改 `sys_menu` 不生效？
2. 新增一个页面要改哪几个文件？新增一个业务接口要改哪几个文件？
3. 权限码怎么组成？前端和后端各在哪校验？
4. 为什么普通用户列表只看自己，但可能改到别人的记录？怎么修？
5. 服务重启后 AI 任务为什么丢？多 worker 下除了 missing 还有什么问题？
6. 为什么给模型加字段后接口会 500？
7. 为什么 `sys_*` 用户重启会消失？怎么改？
8. 生产 nginx 需要哪条 rewrite？仓库里为什么没有？
9. `data_scope` 为什么没用？现在真正的数据范围判断在哪？
10. Univer 表格的保存链路？删除安全阀是什么？
11. 报告导出三种格式分别用什么库、入口在哪？
12. 自定义大屏的 SQL 在哪执行？只读校验有什么缺口？
13. 前端构建为什么可能失败？缺哪个依赖？
14. `crud-page` 和 `system-table` 的区别？为什么有两套？
15. 文档与代码冲突时以谁为准？举 3 个例子。

---

## 7. 复核方法论（针对 AI 生成代码）

### 7.1 五步法

1. **跑**：先建立可运行基线。`git status` 干净、依赖装好、后端能起、前端能 build、能登录。没有基线，后面的判断都不可靠。
2. **追**：任选一个用户可见功能，从页面追到表：路由 → 页面 → API 封装 → 路由函数 → 权限依赖 → ORM 查询 → 表。只追一条，追到底。
3. **对照**：把代码和它声称的东西对照：注释、文档、接口文档、UI 文案。AI 代码最常见的偏差就在这。
4. **攻击**：按“无 token、错角色、别人的 ID、空值、超长、重复提交、并发、重启”八种方式打一遍。不要只走 happy path。
5. **固化**：每确认一个行为，留一个测试或一条 checklist；每发现一个偏差，写进问题清单并标证据。

### 7.2 AI 生成代码的 8 个典型症状

| 症状 | 本项目实例 |
| --- | --- |
| 注释与实现相反 | `main.py:57-61` 注释“关闭调试”，实际 `debug=True` |
| 同一功能两套实现 | `ai/mykey` 与 `system/apikey`；`crud-page` 与 `system-table`；`worklog` 与 `biz/daily` |
| 只写 happy path | 大量接口没有空值、越权、失败分支；`body: Dict[str, Any]` 代替 schema |
| 复制粘贴后参数名不一致 | `report/ai/index.vue:79` 调 `/ppt/templates/upload`，后端只有 `/ppt/upload` |
| 大量 `any` / `Dict` | 前端接口返回 `any`，后端请求体 `Dict[str, Any]`，类型系统基本失效 |
| 进程内全局状态 | `AI_TASKS`、`scheduler_loop`、`LAST_AI_THINKING`，忽略多 worker/重启 |
| 硬编码地址/密钥/路径 | `ai/console` 的 `127.0.0.1:11434`；`custom.py` 的默认加密 key；`Dockerfile` 的 daocloud 镜像 |
| 生成脚本/文档解析脆弱 | `gen_skill_docs.py` 的正则漏掉 AI 页面；`reference/frontend.md` 只有 32 页 |

### 7.3 复核清单（43 项）

#### A. 安全与权限

- [ ] A1 每个新接口都有 `get_current_user` 或 `require_perm`，没有裸奔接口。
- [ ] A2 权限码在 `PERMISSION_TREE` 中，前端按钮用同一个码。
- [ ] A3 列表、详情、更新、删除、导出都做了数据归属校验（不只列表）。
- [ ] A4 没有 `username == "admin"` 之外的隐藏超级权限；没有多角色假设。
- [ ] A5 日志不打印 Authorization、token、密码哈希、用户对象。
- [ ] A6 公开注册/重置密码/开发接口默认关闭，且有环境开关。
- [ ] A7 上传文件有类型、大小、文件名净化；`/uploads` 是否需要鉴权。
- [ ] A8 SQL 执行/外部连接只读、有超时/行数限制、危险函数黑名单。
- [ ] A9 `debug`、CORS、异常响应不泄露内部信息。
- [ ] A10 前端 `v-html` 有转义；下载/SSE 带 token；没有把 key 写进前端。

#### B. 数据与一致性

- [ ] B1 DDL、模型、实际库三者一致；新增列有 ALTER/迁移。
- [ ] B2 启动建表幂等；多 worker 并发不冲突。
- [ ] B3 重启不会 DROP/重建业务数据。
- [ ] B4 事务边界清晰，失败会 rollback，错误响应统一。
- [ ] B5 唯一约束/外键与业务假设一致（`biz_project.name`、`sys_user.username` 等）。
- [ ] B6 JSONB/Text-JSON 字段读写兼容（字符串 vs 对象）。
- [ ] B7 时间字段时区统一（`datetime.now` vs `datetime.utcnow`）。
- [ ] B8 统计口径一致（休息行、8 小时=1 天、`diff_hours`）。

#### C. API 契约

- [ ] C1 前端路径与后端 prefix 一致（`/api/v1` vs `/api` + rewrite）。
- [ ] C2 所有接口遵守 `{code, message, data}`，例外有文档。
- [ ] C3 分页参数/返回结构一致（`page/pageSize/total/items`）。
- [ ] C4 错误码有语义（4003/4004/5000），前端能区分。
- [ ] C5 请求体有 Pydantic schema 或至少显式字段白名单。
- [ ] C6 OpenAPI 可用，路由无重复/冲突（`/admin/menus` vs `/menu/*`）。

#### D. 前端

- [ ] D1 路由 `name` 唯一，`component` 路径存在，`hideInMenu` 正确。
- [ ] D2 菜单单一事实源：静态路由 vs `sys_menu` 的边界清楚。
- [ ] D3 权限码与按钮/页面一致；无权限时是占位而不是报错。
- [ ] D4 `crud-page` 的 props/FieldDef 都被真正消费（`pageSize`、`minWidth`、`span`、`allowEmpty`）。
- [ ] D5 Univer 事件不会死循环；删除安全阀有效；粘贴/撤销能保存。
- [ ] D6 请求 baseURL 与运行时配置（`_VBEN_ADMIN_PRO_APP_CONF_`）一致。
- [ ] D7 loading/错误/空态/权限 denied 都有处理。
- [ ] D8 大组件可拆分；重复页面（mykey/apikey、role/list）可合并。
- [ ] D9 暗色主题、Element Plus 与 AntD 样式不冲突。

#### E. 异步 / AI

- [ ] E1 进程内状态（`AI_TASKS`、scheduler、缓存）与多 worker 兼容。
- [ ] E2 任务有超时、取消、清理、重试；失败可观测。
- [ ] E3 provider 选择、key 解密、协议差异、thinking 参数正确。
- [ ] E4 SSE 在 nginx 下不缓冲，超时/abort 正常。
- [ ] E5 导出文件有清理；下载不越权。

#### F. 部署 / 运维

- [ ] F1 仓库 compose/nginx 与生产配置同源，纳入版本管理。
- [ ] F2 uploads、数据库、备份有持久化与恢复演练。
- [ ] F3 健康检查、日志、监控、告警；启动失败不阻塞。
- [ ] F4 CI 在当前仓库真的运行；build/test 有门禁。
- [ ] F5 环境变量与 `config.py` 读取一致（`DEBUG/APP_ENV/LOG_LEVEL/INIT_ADMIN_PASSWORD`）。

### 7.4 已发现的问题清单

> 级别：P0 = 会造成数据/权限/部署事故；P1 = 功能或安全明显受损；P2 = 维护性/一致性/体验问题。
> 标记：✅ 已静态确认；⚠️ 静态推断，需实测。

| ID | 级别 | 问题 | 证据 | 影响 / 建议 |
| --- | --- | --- | --- | --- |
| P0-1 | P0 ✅ | 每次 backend 容器启动执行 `init_database.py`，DDL 开头 `DROP TABLE sys_* CASCADE` | `docker-compose.yml:63`；`sql/database_ddl.sql:9-23` | 用户/角色/菜单/权限被清空并重新播种；重启即丢账号。拆成“首次初始化”与“幂等迁移”，启动路径禁止 DROP |
| P0-2 | P0 ✅ | 公开 `/auth/register` 可创建管理员：角色校验被注释，`role != "user"` → `role_id=1` | `auth.py:52-58`；`crud/user.py:56` | 任何人可注册 admin。恢复白名单或关闭注册；加测试：`role=admin` 必须 403 |
| P0-3 | P0 ✅ | `FastAPI(debug=True)` 硬编码，`DEBUG` 环境变量不生效 | `main.py:61`；`config.py` 只有 3 个字段 | 生产暴露异常细节/调试接口。改为 `settings.DEBUG`，默认 False，启动断言 |
| P0-4 | P0 ⚠️ | 仓库内 nginx 没有 `/api` → `/api/v1` rewrite；前端大量请求是 `/api/biz/...` | `frontend/nginx.conf:57`；`api/biz.ts:12`；`docs/biz-api.md:4` 承认依赖重写 | 干净部署业务接口 404。把生产 nginx 纳入仓库并补全模块白名单，或统一前端写 `/v1/...` |
| P0-5 | P0 ⚠️ | `report/mindmap` 引用 `mind-elixir`，但 `package.json`/lockfile 没有 | `views/report/mindmap/index.vue:8-10`；`playground/package.json` | `pnpm build:play` 可能直接失败。先跑 build 验证，补依赖或移除引用 |
| P0-6 | P0 ✅ | `deps.py` 打印 Authorization/token/payload；`user.py` 打印用户对象（含密码哈希） | `core/deps.py:38-64`；`api/v1/user.py:13` | JWT/密码哈希进日志。删除 print，改结构化日志且脱敏 |
| P1-7 | P1 ✅ | 数据范围只作用于列表读：`PUT/DELETE` 按 ID 直接操作，不校验归属；CSV 导出不按用户过滤 | `biz.py:406-477`；`report.py:583-587` | 越权改/删他人记录、导出全部数据。写操作前查 `user_id`，导出加范围 |
| P1-8 | P1 ✅ | AI 任务状态在进程内 `AI_TASKS`，注释写“单 worker”，必须单 worker 运行；scheduler 每个 worker 都跑 | `ai_task.py:106-108`；`automation.py:718`；`docker-compose.yml:70`（`--workers 1`） | 多 worker 时轮询 `missing`、任务丢失、定时任务重复。保持 `--workers 1` 或改 DB/Redis |
| P1-9 | P1 ✅ | `/uploads` 无鉴权静态挂载；compose 没有 uploads 卷 | `main.py:66-67`；`docker-compose.yml` 只有 postgres_data | 附件可被猜路径下载；容器重建后文件丢失。加鉴权/签名 URL/持久卷 |
| P1-10 | P1 ✅ | 数据库无版本化迁移；`create_all` 不改已有列；DDL 与模型双源 | `main.py:40`；`database.py:51-53` | 加字段 500、升级靠手工。引入 Alembic 或版本化 SQL 升级脚本 |
| P1-11 | P1 ✅ | `worklog.py` 路由双 prefix（`/api/v1/worklog/worklog`）、无鉴权、返回裸 list | `worklog.py:8-17`；`main.py:121` | 遗留接口，若被调用可读全部工时。删除或修复 |
| P1-12 | P1 ✅ | Key/连接密码加密自造：`apikey.py` XOR+HMAC；`custom.py` Fernet 失败回退 base64，默认 key 固定 | `apikey.py:27-52`；`custom.py:46-58` | 密钥管理不合规。统一用 KMS/环境密钥 + 标准库，禁止回退 |
| P1-13 | P1 ✅ | 业务接口普遍 `body: Dict[str, Any]`，无 schema；`crud` 层基本空 | `biz.py:363-406`；`schemas/` 仅 3 个文件 | 类型/长度/必填靠前端和 DB；AI 生成代码最容易在这里留坑。先补核心实体 schema |
| P1-14 | P1 ✅ | 文档与代码多处漂移（详见 §1.4） | `docs/README.md:25-36`；`docs/reports/project-reading-report.md:131`；`skills/self-controlled/SKILL.md:47-52` | 误导后续 AI/人。建立“单一事实源”，旧文档标注过期 |
| P2-15 | P2 ✅ | `report/ai/index.vue` 调 `/ppt/templates/upload`，后端只有 `/ppt/upload` | `views/report/ai/index.vue:79`；`ppt.py:218` | 模板上传 404。统一路径 |
| P2-16 | P2 ✅ | `ppt.reanalyze` 对所有类型都调 `_analyze_pptx` | `ppt.py:338` | docx/pdf 重新解析失败。按 `kind` 调 `_analyze_any` |
| P2-17 | P2 ✅ | `crud-page` 不消费 `pageSize/minWidth/span/allowEmpty`；固定加载 3000 行 | `crud-page/index.vue:31-55`、`:1151`；`views/work/daily/index.vue:45` | 数据量大会卡；字段宽度声明失效。补 props 或删掉无效声明 |
| P2-18 | P2 ✅ | `sys_role.data_scope` 有 UI、无后端实现；数据范围只有 `username=="admin"` | `models/user.py:33`；`views/system/role/index.vue:21-35`；`report.py:56` | 安全假象。实现或移除 UI |
| P2-19 | P2 ✅ | 权限树 `project` 模块重复、`project.detail` 重复；文档说 53 项，静态展开约 97 项 | `core/perms.py:34-44`、`:87-93`；`docs/permission.md:17` | 授权页可能出现重复项/半选异常。去重并生成唯一清单 |
| P2-20 | P2 ✅ | 前端仍挂 `demos`/`examples` 菜单（仅 admin 可见）；`/ai/console` 是 localhost iframe；`mykey` 与 `apikey` 重复 | `router/routes/modules/{demos,examples}.ts`；`views/ai/console/index.vue:4` | 生产体验/维护成本。移除演示菜单，合并重复页 |
| P2-21 | P2 ✅ | `database.py` 第二套 `Base`，`init_db()` 实际空操作；`echo=True` 打印 SQL | `database.py:8`、`:18`、`:51-53`；`models/base.py:3` | 误导后续开发；日志噪音。统一 Base，echo 从配置读 |
| P2-22 | P2 ✅ | `init_database.py` 逐条 commit、失败继续，最后才退出 1 | `init_database.py:192-251` | 部分初始化状态；容器启动失败。改为事务化/幂等，失败快速退出 |
| P2-23 | P2 ✅ | CI workflow 条件仍指向上游 `vbenjs/vue-vben-admin` | `frontend/.github/workflows/ci.yml:20` 等 | 当前仓库 CI 可能全部跳过。改条件并用真实 run 验证 |
| P2-24 | P2 ✅ | `system.py`/`menu.py`/`timezone.py` 与 Vben 脚手架重复；`worklog` 死代码 | `api/v1/system.py`、`menu.py`、`timezone.py` | 两套菜单/权限/时区实现，容易改错。保留一套 |
| P2-25 | P2 ✅ | 登录不更新 `last_login`；`get_current_user` 不校验 `status` | `auth.py:23-42`；`deps.py:51-62`；`models/user.py:20` | 禁用用户仍可用旧 token；审计缺失。补状态校验与登录时间 |
| P2-26 | P2 ✅ | `connmeta` 只读校验是黑名单，未覆盖 `pg_read_file`/`dblink` 等 | `connmeta.py:18-21` | 有 `custom.conn.view` 且连接账号权限足够时，可借 SQL 读取 DB 服务器文件。数据库侧只读账号 + 函数白名单 |
| P2-27 | P2 ✅ | 前端依赖冗余（`bytemd`、`jspreadsheet-ce`、`jsuites` 声明但基本不用） | `playground/package.json:32-75` | 包体/安装时间。清理依赖 |
| P2-28 | P2 ✅ | `backend/README.md`、`docker/README.md` 是旧脚手架/旧库名 | `backend/README.md:58-61`；`docker/README.md:30` | 误导部署。重写或标注过期 |

### 7.5 可以先不看的代码

- 0 字节文件：`api/v1/project.py`、`api/v1/statistic.py`、`crud/project.py`、`crud/worklog.py`、`schemas/common.py`、`utils/pagination.py`。
- 旧模型：`models/worklog.py`、`project.py`、`plan.py`、`notification.py`、`report.py`（`SysMessage` 除外）。
- Vben 脚手架接口：`system.py`、`menu.py`（除非调菜单）、`timezone.py`（除非调时区）。
- 前端演示：`views/demos/**`、`views/examples/**`、`views/_core/**`（登录页除外）。
- 前端旧页面：`views/system/*/list.vue`、`data.ts`、`views/project/list/**`、`views/work/maintain/**`。
- 框架包：`@core/ui-kit`、`common-ui`、`layouts` 的内部实现；`apps/web-*`；`frontend/docs`。

### 7.6 测试补齐建议

当前仓库几乎没有业务测试：

- 后端 `backend/testPy/` 是维护脚本，不是测试套件；
- 前端只有 Vben 框架自带的 `__tests__` 和 `playground/__tests__/e2e/auth-login.spec.ts`。

优先级从高到低：

1. **权限/越权测试**（后端 pytest + TestClient）：未登录、普通用户、admin、跨用户 ID。
2. **通用 CRUD 契约测试**：每个实体 list/create/update/delete，字段类型转换，空值。
3. **初始化/重启测试**：连续启动两次，断言 `sys_user` 不丢（当前会失败，正好证明 P0-1）。
4. **AI 任务测试**：mock `ai_client`，断言任务状态流转、失败降级、TTL。
5. **导出测试**：docx/pdf/pptx 生成成功、中文不乱码、文件名正确。
6. **前端单测**：`md2html`、`_coerce` 类似的纯函数、路由生成、权限判断。
7. **E2E smoke**：登录 → 新建日常记录 → 生成报告 → 导出。
8. **契约扫描**：写一个脚本，从 FastAPI `app.routes` 导出路径，和前端 `requestClient` 字符串比对，提前发现 404。

测试库建议用一次性 PostgreSQL（Docker 或 testcontainers），不要拿生产库；SQLite 对 JSONB/`ON CONFLICT` 等支持不足，只适合纯逻辑。

### 7.7 修复顺序（建议）

**第 1 周：止血**

1. 启动路径移除 `init_database.py`，或改成“表已存在则跳过”的幂等脚本；禁止 `DROP TABLE`。
2. 关闭公开注册或恢复角色白名单；加越权测试。
3. `debug=False`、删 print、日志脱敏。
4. 把生产 compose/nginx 纳入仓库；补 `/api` rewrite 白名单与 SSE 配置。
5. 修 `mind-elixir` 依赖，跑通 `pnpm build:play`。

**第 2 周：数据边界**

6. 所有写操作/导出加 `user_id`/数据范围校验。
7. uploads 加鉴权 + 持久卷。
8. Key/连接密码统一加密方案，去掉固定默认 key。
9. AI 任务/调度器改 DB 或强制单 worker。

**第 3 周：单一事实源**

10. 引入 Alembic 或版本化 SQL；DDL 只保留“首次建库”。
11. 统一 API base（`/api/v1`），删除对 nginx rewrite 的隐式依赖。
12. 修权限树重复项；生成真实权限清单。
13. 旧文档标注过期，`docs/README` 只保留可信入口。

**第 4 周起：体验与重构**

14. 拆分 `crud-page`、`screen/editor`、`report/ai`；先抽纯函数再抽组件。
15. 合并 `mykey`/`apikey`；移除 demo/examples 菜单。
16. 补 §7.6 的测试。
17. 统一 UI 库策略（至少新页面只用一种）。

---

## 8. 常用命令与排障

### 8.1 本地开发

```powershell
# 后端（在仓库根目录执行）
cd .\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 初始化（注意 PYTHONPATH，脚本在 sql/ 下）
$env:PYTHONPATH = (Resolve-Path .).Path
cd sql
python init_database.py

# 启动
cd ..
$env:DATABASE_URL = "postgresql+psycopg://postgres:<密码>@localhost:5432/self_controlled"
$env:JWT_SECRET = "<openssl rand -hex 32>"
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

```powershell
# 前端
cd .\frontend
pnpm install
pnpm dev:play
```

- Swagger：`http://localhost:8000/docs`
- 前端 dev：`http://localhost:5555`
- dev 代理：`/api` → `http://localhost:8000/api`（去掉 `/api` 再拼 `/api`）

### 8.2 Docker

```powershell
cd <仓库根>
copy .env.example .env
# 编辑 .env：POSTGRES_PASSWORD / JWT_SECRET / CORS_ORIGINS
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs -f backend
```

> 警告：当前 compose 会在 backend 启动时执行 `init_database.py`，从而 DROP/重建 `sys_*`。在含有真实用户的库上执行前，先读 §7.4 P0-1。

### 8.3 数据库

```powershell
# compose 默认用户是 postgres，库名 self_controlled
docker exec -it self_postgres psql -U postgres -d self_controlled

# 看表
\dt
# 看表结构
\d biz_daily
# 看行数
select count(*) from biz_daily;
```

> `docs/deployment.md` 用的是 `admin` 用户，和仓库 compose 的 `postgres` 不同；以实际 `.env` 为准。

### 8.4 重新生成 AI 参考文档 / MCP

```powershell
cd <仓库根>
python scripts\gen_skill_docs.py
# 输出 {"api_routes": ..., "tables": ..., "pages": ...}
```

> 这个脚本用正则扫描，`reference/frontend.md` 会漏掉 `name` 在 `path` 之前的页面（AI 模块），`api.md` 也不会展开 `worklog.py` 的 router prefix。**把它当索引用，不要当契约。**

```powershell
python tools\mcp-self-controlled\server.py
# 另开终端自测
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | python tools\mcp-self-controlled\server.py
```

### 8.5 症状 → 原因 → 处理

| 症状 | 最可能的原因 | 处理 |
| --- | --- | --- |
| 业务页全部 404，登录正常 | 前端 `/api/biz/...` 没有 rewrite 到 `/api/v1/...`；本地 dev 也一样 | 补 nginx rewrite 或 vite proxy rewrite。注意 auth 路径本身已带 `/v1`，不要直接改全局 baseURL 造成 `/v1/v1` |
| 重启 backend 后账号没了 | `init_database.py` 的 DDL DROP `sys_*` | 停用启动初始化，恢复数据 |
| 加字段后接口 500 | 模型有列、库没有；`create_all` 不 ALTER | `ALTER TABLE` 或迁移 |
| AI 任务轮询 `missing` | 多 worker + 进程内 `AI_TASKS` | `--workers 1` 或改共享存储 |
| 流式对话像“一次性吐完” | nginx `proxy_buffering` 未关 | 加 SSE location，`proxy_buffering off` |
| 上传后刷新 404 | uploads 在容器可写层，重建丢失；或路径没挂载 | 加 volume，检查 `UPLOAD_DIR` |
| 菜单改了不显示 | 菜单由静态路由驱动 | 改 `router/routes/modules/*.ts` |
| 无权限但按钮还在 | 前端权限码与后端不一致 / 未刷新 codes | 对照 `PERMISSION_TREE`，重新登录 |
| 改 `.py` 后接口没变 | 后端代码打进镜像，restart 不重建 | `docker compose build backend && up -d` |
| `pnpm build:play` 报找不到模块 | 依赖缺失（如 `mind-elixir`） | 补依赖或移除引用 |
| Docker 拉镜像卡住 | Dockerfile 用 `docker.m.daocloud.io` | 改官方镜像 + 本机 mirror |
| Windows 下 pnpm 安装失败 | 深路径软链 | `.npmrc` 设 `node-linker=hoisted` |
| 登录后白屏/无限跳转 | token 失效循环、路由 name 冲突、base 路径 | 看 console/network，检查 `guard.ts` |

### 8.6 改动验收矩阵

| 改动类型 | 最小验证 |
| --- | --- |
| 纯文档 | 链接、事实来源、`git diff --check` |
| 后端接口 | `python -m compileall app`；成功/未登录/无权限/非法输入/不存在资源；相关 pytest |
| 数据库 | 隔离库跑两次初始化；约束/索引/种子；升级与回滚 |
| 前端 TS/Vue | 受影响 workspace 的 `typecheck`；跨包加 `lint/build` |
| 表格组件 | 目标 UI 的增删改查、粘贴、撤销、删除安全阀、暗色 |
| Docker/Nginx | `docker compose config`；build；页面/登录/受保护接口/SSE/日志 |
| AI/导出 | mock 上游；成功/失败降级；三种格式打开检查 |
| 权限/CI/发布 | 本地候选结论 + 外部 verifier 确认；不要自签“已验证” |

---

## 9. 建议的下一步

1. **先做一次“仓库归真”**：把服务器上的 `docker-compose.server.yml`、`nginx.frontend.conf`、`.env.example`（脱敏）拿回仓库；删掉仓库里三份互相矛盾的 nginx 中的两份。
2. **再做一个“启动安全”改造**：`init_database.py` 只负责首次初始化；迁移用 Alembic 或 `sql/migrations/*.sql`；启动不再 DROP。
3. **然后做“权限与数据边界”**：写操作归属校验、导出范围、`data_scope` 落地或删除 UI。
4. **补最小测试集**：权限、CRUD、初始化、AI 任务、导出，各 3～5 个用例。
5. **最后才重构大组件**：先把纯函数抽出来（`md2html`、`_coerce`、`parse_markdown`、`fitWidth`），再拆组件。
6. **文档策略**：`docs/` 只留“已验证”的文档；历史报告移到 `docs/reports/archive/`；每份文档加验证日期和源码锚点。

---

## 10. 术语表

| 术语 | 含义 |
| --- | --- |
| RBAC | 基于角色的访问控制；本项目是“角色 → 权限码 → 按钮/接口” |
| JWT | JSON Web Token；登录后放在 `Authorization: Bearer` |
| SSE | Server-Sent Events；AI 流式输出用的 `text/event-stream` |
| ORM | 对象关系映射；本项目用 SQLAlchemy 2 |
| JSONB | PostgreSQL 的二进制 JSON 类型；`sys_role.permissions`、`biz_screen.spec` 在用 |
| DTO / Schema | 请求/响应数据结构；本项目 Pydantic schema 很少 |
| Adapter | 适配层；Vben 用来把具体 UI 库组件映射成通用表单/弹窗 |
| Monorepo | 单仓库多包；pnpm workspace + Turborepo |
| Catalog | pnpm 的集中依赖版本表 |
| Univer | 电子表格引擎；`crud-page` 的内核 |
| vxe-table | 另一套表格库；`system-table` 在用 |
| Provider | AI 服务商；`ai_provider` |
| Protocol | `openai` / `anthropic` 两种上游协议 |
| Thinking | 部分模型的“深度思考”输出；默认关闭以免等待过久 |
| TTL | 过期时间；`AI_TASKS` 1 小时 |
| Worker | uvicorn 进程；compose 起 1 个（AI 任务状态在进程内存，必须单 worker） |

---

## 附录 A：关键文件索引

| 文件 | 一句话 |
| --- | --- |
| `backend/app/main.py` | 路由总装配、lifespan 建表、调度器启动、CORS、全局异常 |
| `backend/app/core/config.py` | 只读 DATABASE_URL/JWT 的极简配置 |
| `backend/app/core/database.py` | engine、SessionLocal、第二套 Base（陷阱） |
| `backend/app/core/deps.py` | JWT → 当前用户；含调试 print |
| `backend/app/core/perms.py` | 权限树、`require_perm`、超级管理员判断 |
| `backend/app/core/security.py` | bcrypt + JWT 生成 |
| `backend/app/core/ai_client.py` | OpenAI/Anthropic 协议适配 |
| `backend/app/core/exporter.py` | Markdown → docx/pdf/pptx |
| `backend/app/api/v1/biz.py` | 通用 CRUD、字典、统计、系统管理 |
| `backend/app/api/v1/report.py` | 看板、思维导图、AI 报告、CSV、统计 |
| `backend/app/api/v1/ai_task.py` | 报告/企微/PPT 异步任务 |
| `backend/app/api/v1/ai.py` | provider/config/chat/stream/conversations/usage |
| `backend/app/api/v1/custom.py` | 数据连接管理 + 加密 |
| `backend/app/api/v1/connmeta.py` | 表/字段/预览/SQL 执行 |
| `backend/app/api/v1/screen.py` | 大屏/报表 CRUD + 运行 + 挂菜单 |
| `backend/app/api/v1/automation.py` | 自动化任务 + 调度循环 |
| `backend/app/models/biz.py` | 业务表定义 |
| `backend/sql/database_ddl.sql` | 旧库 DDL（含 DROP） |
| `backend/sql/init_database.py` | 启动初始化脚本 |
| `frontend/playground/src/main.ts` | preferences + bootstrap |
| `frontend/playground/src/bootstrap.ts` | 组件适配、Pinia、Element Plus、router |
| `frontend/playground/src/router/guard.ts` | 登录守卫、动态路由 |
| `frontend/playground/src/router/access.ts` | `generateAccess` + 自定义大屏注入 |
| `frontend/playground/src/api/request.ts` | 请求拦截器、token、错误 |
| `frontend/playground/src/store/auth.ts` | 登录/登出/用户信息 |
| `frontend/playground/src/components/crud-page/index.vue` | Univer 表格内核 |
| `frontend/playground/src/components/system-table/index.vue` | vxe 系统表格 |
| `frontend/playground/src/views/report/ai/index.vue` | AI 报告页 |
| `frontend/playground/src/views/custom/screen/editor.vue` | 大屏编辑器 |
| `docker-compose.yml` | 开发编排 |
| `docker/frontend/Dockerfile` | 前端构建 + nginx |
| `docs/deployment.md` | 生产部署事实来源 |

## 附录 B：证据索引（文件:行）

- 启动初始化 + DROP：`docker-compose.yml:63`，`backend/sql/database_ddl.sql:9-23`
- 调试模式：`backend/app/main.py:61`
- 注册提权：`backend/app/api/v1/auth.py:52-58`，`backend/app/crud/user.py:56`
- 日志泄露：`backend/app/core/deps.py:38-64`，`backend/app/api/v1/user.py:13`
- 列表作用域 / 写操作无归属：`backend/app/api/v1/biz.py:214-218`、`:406-477`
- CSV 导出无范围：`backend/app/api/v1/report.py:583-587`
- AI 任务进程内：`backend/app/api/v1/ai_task.py:106-108`
- 调度器每 worker：`backend/app/api/v1/automation.py:718`，`backend/app/main.py:45-48`
- uploads 静态无鉴权：`backend/app/main.py:66-67`
- 双 Base：`backend/app/core/database.py:18`，`backend/app/models/base.py:3`
- nginx 无 rewrite：`frontend/nginx.conf:57`，`docker/frontend/nginx.conf:57`
- 前端调用前缀：`frontend/playground/src/api/biz.ts:12`，`frontend/playground/src/views/ai/chat/index.vue:293`
- mind-elixir 缺失：`frontend/playground/src/views/report/mindmap/index.vue:8-10`
- PPT 路径不一致：`frontend/playground/src/views/report/ai/index.vue:79`，`backend/app/api/v1/ppt.py:218`
- reanalyze 固定 pptx：`backend/app/api/v1/ppt.py:338`
- `crud-page` 固定 3000：`frontend/playground/src/components/crud-page/index.vue:1151`
- data_scope 假实现：`backend/app/models/user.py:33`，`frontend/playground/src/views/system/role/index.vue:21-35`
- 权限树重复：`backend/app/core/perms.py:34-44`、`:87-93`
- CI 上游条件：`frontend/.github/workflows/ci.yml:20`
- 文档漂移：`docs/README.md:25-36`，`docs/reports/project-reading-report.md:131`，`skills/self-controlled/SKILL.md:47-52`

---

> 本文状态：**静态阅读完成**，未运行服务、数据库、Docker 和前端构建。标 ✅ 的结论来自源码文本；标 ⚠️ 的结论需要按 §8 的命令实测后再升级为“已验证”。
