# Self-Controlled 开发与运维指南

> 本文覆盖本仓库的本地开发、前后端联调、质量检查、数据库初始化和容器部署。仓库整体架构请先阅读 [PROJECT_SUMMARY.md](PROJECT_SUMMARY.md) 与根目录 [README.md](../../README.md)。

## 1. 开发前准备

### 1.1 工具

- Node.js：使用 `frontend/.node-version`，当前 workspace 要求 Node.js 20.19 或更高版本；
- pnpm：使用项目指定的 pnpm 10.x，并通过 Corepack 管理；
- Python：后端建议 Python 3.12；
- PostgreSQL：本地安装或使用 Docker Compose；
- Docker：只在容器化运行时需要。

### 1.2 安装前端依赖

```bash
cd frontend
corepack enable
pnpm install
```

workspace 使用 `pnpm-workspace.yaml` 的 catalog 集中管理依赖版本。新增依赖时先在 catalog 声明，再在子包中写 `catalog:`，不要在子包中单独漂移版本。

### 1.3 安装后端依赖

```bash
cd backend
python -m venv .venv
# Windows
.venv\\Scripts\\activate
# Linux/macOS
# source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env
```

`.env` 中至少应配置数据库连接、JWT secret 和有效期。不要提交真实密码、生产 secret 或私有服务地址。

## 2. 启动方式

### 2.1 只启动前端

```bash
cd frontend
pnpm turbo-run dev
# 或指定应用
pnpm -F @vben/web-antd dev
pnpm -F @vben/web-ele dev
pnpm -F @vben/web-naive dev
pnpm -F @vben/web-tdesign dev
```

如果应用使用开发 mock：

```bash
pnpm -F @vben/backend-mock dev
```

如果应用配置为真实 API，则先启动后端或完整 Compose，并检查对应 `.env`、`.env.development` 和 Vite API 地址。端口以 Vite/Nitro 启动输出为准，不要假设所有分支都使用相同端口。

### 2.2 启动真实后端

先确保 PostgreSQL 已启动并且 `DATABASE_URL` 可连接：

```bash
cd backend
python sql/init_database.py
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

初始化脚本负责执行 DDL 和种子数据。默认管理员凭据只适合开发初始化，部署后应立即修改。

### 2.3 启动完整 Docker 栈

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f backend
```

停止：

```bash
docker compose down
```

删除数据库卷会永久删除容器卷中的数据，执行 `docker compose down -v` 前必须确认备份和恢复方案。

## 3. 前端开发约定

### 3.1 新增页面与路由

页面放在目标 app 的 `src/views/`。路由放在该 app 的 `src/router/routes/modules/`，并保证路由 `name` 全局唯一。前端权限模式在路由 meta 中配置角色/权限；后端权限模式还需要同步菜单数据和组件路径。

页面应通过：

- `#/adapter/form` 使用统一表单；
- `#/api/*` 使用业务 API 封装；
- `@vben/common-ui` 使用公共 UI；
- access directive/component 使用权限控制。

不要在共享业务代码中直接导入 `ant-design-vue`、`element-plus`、`naive-ui` 或 `tdesign-vue-next`。

### 3.2 新增接口

建议结构：

```text
apps/web-*/src/api/<domain>.ts       # 前端接口和 DTO
backend/app/api/v1/<domain>.py      # FastAPI 路由
backend/app/schemas/<domain>.py      # 请求/响应模型
backend/app/crud/<domain>.py         # 数据库操作
backend/app/models/<domain>.py       # SQLAlchemy 模型
```

后端路由只负责 HTTP 层编排，复杂逻辑放入 CRUD/服务层，统一使用现有响应格式和认证依赖。

### 3.3 新增 UI 适配

一个新 UI 库通常需要：

1. 新建或复制一个 `apps/web-*` 应用骨架；
2. 替换 package.json 中的 UI 依赖；
3. 实现 `src/adapter/component` 的组件映射；
4. 配置 `src/adapter/form.ts` 的 model 属性和表单规则；
5. 调整 app provider、主题和全局样式；
6. 使用同一套业务页面验证表单、弹窗、菜单、表格、权限和暗色模式。

共享业务代码不应因为新增 UI 库而分叉。

## 4. 数据库和后端变更

修改数据库时按以下顺序检查：

1. 修改 `backend/sql/database_ddl.sql`；
2. 更新或新增 SQLAlchemy model；
3. 更新 Pydantic schema；
4. 更新 CRUD 和 API；
5. 更新 `init_database.py` 的种子/兼容逻辑；
6. 更新 `backend/sql/DATABASE_README.md` 和 API 文档；
7. 在干净数据库上执行初始化；
8. 在已有数据库副本上验证升级和回滚。

当前仓库主要依赖 DDL 初始化，没有明确的 Alembic migration 链，因此不能把“修改 DDL”当作对已有生产数据库的自动升级。

认证相关改动必须验证：登录、当前用户、刷新 token、退出、密码哈希、权限码、过期 token 和无权限响应。生产 JWT secret 不得复用开发值。

## 5. 质量检查

在 `frontend/` 执行：

```bash
pnpm lint
pnpm check:type
pnpm check
pnpm test:unit
pnpm build
```

改动 playground 或 E2E 时，按其 package script 启动应用后再运行 Playwright。后端目前包含维护/查询脚本，若新增 pytest 测试，应明确测试数据库和测试数据隔离方式。

提交前 lefthook 可能自动执行格式化、ESLint、Stylelint、workspace 文件更新和 commitlint。规范提交格式使用：

```text
feat(scope): add feature
fix(scope): correct behavior
```

## 6. Docker 部署检查

部署前确认：

- Compose 使用的 backend/frontend Dockerfile 路径正确；
- PostgreSQL 使用持久化 volume；
- frontend 构建产物是目标 app，而不是误用 playground；
- Nginx 使用的配置文件是明确的唯一版本；
- `proxy_pass` 指向当前环境的 backend；
- CORS、Vite 构建时 API 地址和 Nginx 运行时反代地址一致；
- `/health`、登录和需要认证的 API 均能访问；
- 管理员密码、JWT secret、数据库密码已经更换。

仓库同时存在根/前端脚本/容器目录下的多份 Nginx 和部署文件。执行历史脚本前应先检查其相对路径、镜像名和构建上下文；不要把旧脚本当作当前部署契约。

## 7. 常见问题

### 核心包修改后开发页面未变化

重新构建相关 workspace 包，或重启 dev server。确认 package exports 和 development 条件指向的是当前源码/构建产物。

### 菜单或权限不生效

检查 access mode、后端返回的菜单名称和组件路径、路由 name 是否重复、access store 是否获得权限码。重复 route name 可能导致更新已有路由，而不是新增路由。

### 登录失败

确认后端已启动、数据库已初始化、前端 API 地址正确、CORS 允许当前来源，并检查浏览器 Network 中的 `/auth/login` 响应。

### Docker 能启动但 API 502

进入 frontend 容器检查实际加载的 Nginx 配置，核对 `proxy_pass`、Compose 服务名、端口和 backend 日志。不要只检查 Vite 的 `VITE_*` 变量：Nginx 反代地址可能是另一套配置中的常量。

### 类型检查在 IDE 通过但命令失败

以 `pnpm check:type` 的 `vue-tsc --noEmit` 结果为准。IDE tsserver 与 workspace 的构建配置不一定完全相同。

### GitHub Actions 不执行

检查 workflow 是否仍写死上游仓库名条件、分支条件和上游 secrets。私有 fork 需要重新设置触发条件、凭据和部署目标。

## 8. 交付前清单

- [ ] 前后端 API 文档已同步；
- [ ] 数据库 DDL、模型、schema、CRUD 和初始化数据一致；
- [ ] 四套 UI 中至少验证目标业务 app 和 adapter；
- [ ] `pnpm lint`、类型检查、相关测试和构建通过；
- [ ] Docker Compose 配置已展开检查；
- [ ] Nginx 反代、CORS、健康检查和真实登录已验证；
- [ ] 生产 secret、密码和数据库备份策略已确认；
- [ ] 未把 `venv`、`node_modules`、构建产物或私密 `.env` 提交。

---

本文是当前仓库的开发说明；当脚本或配置变更时，应优先更新本文和根目录 README，避免继续沿用上游 GitHub 文档。
