# Self-Controlled 工时与项目协同管理系统

> 本文是当前代码仓库的工程说明，不是上游项目的 GitHub 宣传页。内容依据仓库中的前端、后端、数据库脚本、Docker 配置和自动化脚本整理；没有在代码中确认的功能不会作为已实现功能描述。

## 1. 项目定位

Self-Controlled 是一个前后端一体化的工时与项目协同管理系统：

- `backend/` 提供 Python/FastAPI REST API、JWT 登录、用户/权限、工时、菜单和系统配置能力。
- `frontend/` 是基于 Vue 3、TypeScript、Vite、Pinia 的 pnpm monorepo，包含四套 UI 应用、一个 Nitro mock 服务、共享组件包、构建工具和文档站。
- `docker/` 与根目录 `docker-compose.yml` 提供 PostgreSQL、FastAPI 后端和 Nginx 前端的容器编排。
- `backend/sql/` 保存数据库 DDL、初始化脚本和数据库维护说明。

当前仓库同时具有两个层次：一是业务系统（登录、用户、工时、项目和系统管理），二是可复用的多 UI 管理后台底座。AI 报告、Redis、Celery、LangChain 等能力在旧 README 中出现过，但当前代码中未发现可作为已完成能力的对应实现，因此不在本说明中承诺。

## 2. 仓库结构

```text
self-controlled/
├── backend/                 # FastAPI 后端与 PostgreSQL 脚本
│   ├── app/
│   │   ├── api/v1/          # 版本化 API 路由
│   │   ├── core/            # 配置、数据库、依赖、认证
│   │   ├── crud/            # 数据库操作
│   │   ├── models/          # SQLAlchemy 模型
│   │   ├── schemas/         # Pydantic 请求/响应模型
│   │   └── utils/           # 分页、统一响应等工具
│   ├── sql/                 # DDL 与初始化数据库脚本
│   ├── testPy/              # 数据库和密码维护脚本
│   ├── requirements.txt
│   └── .env.example
├── frontend/                # Vue 3 pnpm monorepo
│   ├── apps/
│   │   ├── web-antd/        # Ant Design Vue 应用
│   │   ├── web-ele/         # Element Plus 应用
│   │   ├── web-naive/       # Naive UI 应用
│   │   ├── web-tdesign/     # TDesign Vue 应用
│   │   └── backend-mock/    # Nitro/h3 开发 mock 服务
│   ├── packages/             # 共享能力和 UI 无关抽象
│   ├── internal/             # Vite、TS、lint 等工程工具
│   ├── playground/           # 组件与业务实验场
│   ├── docs/                 # VitePress 文档站
│   └── scripts/              # turbo-run、vsh、部署脚本
├── docker/
│   ├── backend/Dockerfile
│   └── frontend/{Dockerfile,nginx.conf}
├── docker-compose.yml        # PostgreSQL + backend + frontend
├── docker-compose.yml.bak    # 历史备份，非默认配置
├── image.png / image-1.png   # 项目图片资源
└── README.md
```

仓库中 `venv/`、`node_modules/`、`__pycache__/`、`.pytest_cache/`、`.turbo/`、构建产物等属于本地生成内容，不应作为源码依赖或提交内容。

## 3. 技术栈

### 3.1 后端

| 层次            | 实现                                 |
| --------------- | ------------------------------------ |
| 语言与运行时    | Python 3.12（Docker 镜像）           |
| Web 框架        | FastAPI + Uvicorn                    |
| 数据校验        | Pydantic / pydantic-settings         |
| ORM             | SQLAlchemy 2.x                       |
| PostgreSQL 驱动 | `psycopg` 3（不是 psycopg2）         |
| 认证            | JWT（python-jose）                   |
| 密码            | passlib/bcrypt                       |
| 数据库          | PostgreSQL 16 Alpine（Compose 默认） |

### 3.2 前端

| 层次   | 实现                                     |
| ------ | ---------------------------------------- |
| 框架   | Vue 3 + TypeScript                       |
| 构建   | Vite + Turborepo                         |
| 状态   | Pinia + 持久化插件                       |
| 路由   | Vue Router，支持前端/后端/混合权限模式   |
| 国际化 | vue-i18n                                 |
| 样式   | Tailwind CSS、各 UI 库样式适配           |
| 网络   | axios 封装的 RequestClient               |
| 测试   | Vitest；Playwright 主要配置在 playground |
| 包管理 | pnpm workspace + catalog                 |

四套 UI 应用分别使用 `ant-design-vue`、`element-plus`、`naive-ui` 和 `tdesign-vue-next`。业务能力优先依赖共享抽象和 adapter，不应直接依赖某一套 UI 库。

## 4. 后端架构

### 4.1 启动入口与请求链

后端入口是 `backend/app/main.py`。应用创建 CORS、中间件和 `/api/v1` 路由；数据库连接、认证依赖和安全工具分别位于 `backend/app/core/`。典型请求链为：

```text
HTTP 请求
  → FastAPI 路由（app/api/v1）
  → 认证/当前用户依赖（app/core/deps.py）
  → Pydantic schema 校验（app/schemas）
  → CRUD / SQLAlchemy 模型（app/crud、app/models）
  → PostgreSQL
  → 统一响应（app/utils/response.py）
```

成功与失败响应使用统一结构，具体状态码和业务码以 `backend/app/utils/response.py` 及 API 文档为准。数据库初始化不依赖应用启动时自动建表，而是由 `backend/sql/init_database.py` 执行 DDL 和种子数据。

### 4.2 配置与认证

后端配置主要读取：

- `DATABASE_URL`：PostgreSQL 连接地址；
- `JWT_SECRET`：JWT 签名密钥；
- `JWT_EXPIRE_MINUTES`：令牌有效期。

生产环境必须使用独立随机的 `JWT_SECRET`，不得使用示例值。认证通常包含登录、当前用户信息、刷新令牌、退出登录和权限码读取；详细请求字段以 [backend/app/api/API_DOCUMENTATION.md](backend/app/api/API_DOCUMENTATION.md) 和 [backend/app/api/SYSTEM_API_DOCUMENTATION.md](backend/app/api/SYSTEM_API_DOCUMENTATION.md) 为准。

数据库种子中存在默认管理员账号 `admin/<ADMIN_PASSWORD>` 的历史初始化逻辑。首次部署后必须修改密码，并确认生产数据库不再保留示例凭据。

### 4.3 API 模块

`backend/app/api/v1/` 当前按领域划分为：

- `auth.py`：登录、注册、刷新、退出、权限码和密码相关接口；
- `user.py`：用户信息；
- `menu.py`：菜单获取；
- `worklog.py`：每日工时/工作日志；
- `system.py`：菜单、权限码、时区等系统数据；
- `timezone.py`：时区选项和用户时区；
- `project.py`、`plan.py`、`report.py`、`statistic.py`：领域路由入口，实际完成度以文件内容和 API 文档为准。

新增接口建议遵循 `api → schema → crud → model` 分层，不在路由函数中堆积 SQL、密码处理或复杂业务逻辑。

### 4.4 数据库

数据库定义位于 [backend/sql/database_ddl.sql](backend/sql/database_ddl.sql)，包括用户、部门、角色、权限码、菜单、时区、工作日志、项目、统计、年度计划、问题、通知、报告模板和任务等表。部分字段使用 JSON/JSONB 保存权限、菜单元数据、团队成员或报告内容；具体字段、索引和外键关系以 DDL 为准。

初始化脚本 [backend/sql/init_database.py](backend/sql/init_database.py) 负责读取并执行 DDL、处理初始数据以及密码哈希。修改数据库时应同步更新 DDL、模型、schema、CRUD、初始化数据和数据库说明，不要只修改某一层。

## 5. 前端架构

### 5.1 Workspace 分层

```text
packages/@core/       # UI 无关的核心抽象：design、icons、shared、typings、composables、preferences、ui-kit
packages/effects/     # access、common-ui、hooks、layouts、plugins、request
packages/             # constants、icons、locales、preferences、stores、styles、types、utils
apps/web-*            # 四个 UI 适配应用，保留各自 adapter 与 app 入口
apps/backend-mock     # 开发用 Nitro/h3 mock API
playground            # 独立实验与 E2E 场景
internal               # tsconfig、Vite、lint、Tailwind、Node 工具
```

包之间通过 `package.json` 的公开 exports 引用，不应跨包直接引用 `src` 内部路径。公共且稳定的能力放入 `packages/`；仅一个应用使用的业务页面和适配逻辑保留在对应 `apps/web-*`。

### 5.2 应用启动链

以 `apps/web-antd` 为例：

```text
src/main.ts
  1. 初始化 namespace 与 preferences
  2. 异步加载 src/bootstrap.ts
  3. 初始化组件 adapter 和统一表单
  4. 创建 Vue app
  5. 注册 i18n、Pinia、权限指令、loading、Tippy、Motion
  6. 安装 router 与路由守卫
  7. 挂载 #app 并移除全局 loading
```

`web-ele`、`web-naive`、`web-tdesign` 共享同类业务架构，但在组件注册、表单字段属性、消息服务、主题和样式入口处使用各自适配实现。

### 5.3 UI Adapter

业务代码通过 `src/adapter/`、`@vben/common-ui`、`@vben-core/ui-kit` 使用抽象 API：

- `adapter/component`：把 Input、Select、DatePicker、Modal、Upload 等组件映射到具体 UI 库；
- `adapter/form.ts`：统一表单 schema、校验和 model 属性名；
- `adapter/vxe-table.ts`：统一表格、表单和单元格渲染器；
- `common-ui` 与 `ui-kit`：提供跨应用的布局、菜单、弹窗、标签页、图标和表单能力。

新增页面时优先使用 adapter，不直接在共享业务代码中导入 `ant-design-vue`、`element-plus` 等具体库。这样同一业务模块可以在多个 UI 应用中复用。

### 5.4 路由与权限

权限模式由 `preferences.app.accessMode` 控制：

| 模式       | 路由来源                          |
| ---------- | --------------------------------- |
| `frontend` | 前端静态模块路由，按角色/权限过滤 |
| `backend`  | 后端菜单转换为动态路由            |
| `mixed`    | 前端静态路由与后端菜单合并        |

路由守卫负责登录态检查、动态路由生成、页面加载进度和已加载路径管理。权限码由 access store 保存，页面可使用 `v-access` 或访问控制组件隐藏按钮/区域。新增菜单必须同时考虑路由名称唯一性、组件路径、keep-alive 名称和权限码。

### 5.5 请求层

共享请求包提供 `RequestClient` 及文件上传、下载、SSE 能力。应用层通常维护带认证的 `requestClient` 和基础请求客户端。拦截器负责注入 Bearer token 与语言、解包统一响应、处理 401 刷新令牌/退出登录和错误提示。业务 API 应放在对应应用的 `src/api/`，不要在页面中散落 axios 调用。

## 6. 本地开发

### 6.1 前置条件

- Node.js：以 `frontend/.node-version` 和 workspace `engines` 为准（当前要求 Node.js 20.19+）；
- pnpm：使用项目指定的 pnpm 10.x；
- Python：后端建议 Python 3.12；
- PostgreSQL：本地安装或使用 Docker Compose；
- Docker：仅在容器化运行时需要。

### 6.2 前端

```bash
cd frontend
corepack enable
pnpm install
pnpm turbo-run dev
```

也可以直接指定 workspace：

```bash
pnpm -F @vben/web-antd dev
pnpm -F @vben/web-ele dev
pnpm -F @vben/web-naive dev
pnpm -F @vben/web-tdesign dev
pnpm -F @vben/backend-mock dev
```

典型端口由各 app 的 Vite/Nitro 配置决定，启动前应以终端输出和 `.env.*` 为准；不要仅依据旧文档中的端口表判断。使用 mock API 时先启动 `backend-mock`，使用真实 API 时配置对应的 `VITE_*API*` 变量。

新增依赖必须先写入 `frontend/pnpm-workspace.yaml` 的 `catalog`，子包 `package.json` 使用 `catalog:` 引用，随后重新执行 `pnpm install`。

### 6.3 后端

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env  # Windows；Linux/macOS 使用 cp
```

准备可用的 PostgreSQL 和 `DATABASE_URL` 后执行：

```bash
python sql/init_database.py
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

初始化脚本的实际工作目录要求以 `backend/sql/DATABASE_README.md` 为准；如果从其他目录执行，应确认脚本中的相对路径和环境变量都能解析。

### 6.4 完整栈

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f backend
```

停止服务：

```bash
docker compose down
# 连同数据库卷一起删除前请确认，因为这会丢失数据库数据：
# docker compose down -v
```

## 7. 常用质量命令

在 `frontend/` 目录执行：

| 命令              | 作用                                     |
| ----------------- | ---------------------------------------- |
| `pnpm dev`        | 启动开发任务选择器/开发服务              |
| `pnpm build`      | 运行 workspace 构建                      |
| `pnpm build:play` | 构建 playground                          |
| `pnpm build:docs` | 构建 VitePress 文档                      |
| `pnpm lint`       | ESLint、Stylelint、Prettier 等检查       |
| `pnpm format`     | 自动格式化                               |
| `pnpm check`      | 类型、循环依赖、依赖关系、拼写等质量检查 |
| `pnpm check:type` | vue-tsc 类型检查                         |
| `pnpm test:unit`  | Vitest 单元测试                          |
| `pnpm test:e2e`   | Turborepo E2E 任务                       |
| `pnpm publint`    | 检查 workspace 包发布配置                |
| `pnpm clean`      | 清理构建产物                             |
| `pnpm changeset`  | 创建变更集                               |
| `pnpm commit`     | 使用 czg 创建规范提交                    |

提交前 lefthook 会执行 workspace 文件同步、格式化、ESLint/Stylelint 修复和 commitlint。核心包改动后，如果本地使用 stub/dist，需要重新构建相关包或重启开发服务。

## 8. Docker 与部署

### 8.1 文件职责

| 文件                         | 职责                                           |
| ---------------------------- | ---------------------------------------------- |
| `docker/backend/Dockerfile`  | 构建 Python/FastAPI 镜像                       |
| `docker/frontend/Dockerfile` | 构建前端静态资源并由 Nginx 提供服务            |
| `docker/frontend/nginx.conf` | 容器内 SPA 回退、健康检查和 API 反代           |
| `docker-compose.yml`         | PostgreSQL、backend、frontend 联合运行         |
| `frontend/scripts/deploy/*`  | 前端仓库内部的构建/部署脚本和另一份 Nginx 配置 |

前端是编译时注入环境变量、运行时由 Nginx 提供静态文件；Nginx 的 `proxy_pass` 是运行时反代地址。部署到新环境时必须同时检查 Vite 构建变量、Nginx 反代地址、CORS 白名单和 Compose 网络名。

### 8.2 部署前检查

1. 修改生产 `JWT_SECRET`、数据库密码和管理员密码；
2. 确认 `DATABASE_URL` 指向持久化 PostgreSQL；
3. 检查 `docker/frontend/nginx.conf` 的后端地址是否适合当前环境；
4. 检查 frontend 构建产物到底来自目标 app 或 playground；
5. 确认 `docker compose config` 展开的环境变量正确；
6. 构建后访问 `/health`、登录接口和一个需要认证的业务接口；
7. 检查数据库卷、日志、备份和回滚方案。

## 9. 当前已知差异与风险

这些问题是仓库现状说明，不代表已经修复：

- 旧 README 把 Redis、Celery、AI/LangChain、自动报告和多种导出格式写成已实现能力，但当前源码未能完整对应；
- 仓库存在多份 Nginx 配置，反代目标不完全一致，应明确生产配置的唯一来源；
- 部分本地部署脚本的 Dockerfile 路径、镜像名或镜像源与实际目录存在不一致，执行前应打开脚本核对；
- GitHub Actions 中仍可能保留上游仓库名称判断，私有 fork 的 CI/CD 需要重新确认触发条件和 secrets；
- Compose 传入的某些运行环境变量未必被后端配置对象读取，修改配置前应以 `backend/app/core/config.py` 为准；
- 默认管理员凭据只能用于初始化/开发，生产必须替换；
- 数据库初始化以脚本和 DDL 为主，当前没有像 Alembic 那样明确的版本化 migration 流程，表结构变更必须人工留痕并做好备份。

## 10. 推荐阅读顺序

1. [docker-compose.yml](docker-compose.yml)、[docker/README.md](docker/README.md)：了解完整运行拓扑；
2. [backend/app/main.py](backend/app/main.py)、[backend/app/core/config.py](backend/app/core/config.py)：了解后端启动与配置；
3. [backend/app/api/v1/auth.py](backend/app/api/v1/auth.py)、[backend/app/api/v1/worklog.py](backend/app/api/v1/worklog.py)：了解认证和业务接口；
4. [backend/sql/database_ddl.sql](backend/sql/database_ddl.sql)：了解数据结构；
5. `frontend/apps/web-antd/src/main.ts`、`bootstrap.ts`、`app.vue`：了解前端启动；
6. `frontend/apps/web-antd/src/adapter/`：了解多 UI 适配；
7. `frontend/packages/effects/access/` 和应用 router：了解权限路由；
8. `frontend/packages/effects/request/`：了解请求拦截器；
9. `frontend/internal/vite-config/`、`frontend/turbo.json`：了解构建任务；
10. `frontend/docs/` 和各模块 README：阅读具体包的 API 约定。

## 11. 文档与代码变更原则

- 文档只描述已经在当前仓库确认的行为；规划功能用“计划/待实现”标记。
- 修改 API 时同步更新 schema、前端 API 封装和对应 API 文档。
- 修改数据库时同步更新 DDL、模型、初始化脚本和数据库说明，并先备份数据。
- 修改 UI 适配时优先保持共享业务代码不变，只改对应 app 的 adapter、主题和入口。
- 不把密码、JWT secret、生产数据库连接串和私有域名写入 Git。
- 提交前运行与改动范围匹配的 `lint`、`check:type`、单元测试和构建；部署改动还要验证 Compose、健康检查和真实登录流程。

---

本文件替换了原先面向上游 GitHub 的宣传式 README，作为 Self-Controlled 当前仓库的工程总览。具体接口和字段以源代码为最终依据。
