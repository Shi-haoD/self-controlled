# Self-Controlled 项目完整总结

> 本文是仓库级工程总结。完整说明以根目录 [README.md](../../README.md) 为准；本文按开发者阅读顺序补充前端 monorepo、后端服务、数据库和部署之间的关系。

## 1. 系统边界

```text
浏览器
  ↓
frontend/apps/web-*（Vue 3 + Vite，四套 UI 实现）
  ↓ axios / RequestClient
Nginx（Docker 前端容器，可反代 /api）
  ↓
backend/app（FastAPI + JWT）
  ↓ SQLAlchemy + psycopg 3
PostgreSQL 16
```

开发阶段可以将真实后端替换为 `frontend/apps/backend-mock`；实验和组件验证使用 `frontend/playground`。`frontend/docs` 是 VitePress 文档站，不是业务 API 服务。

## 2. 前端四套应用

| 应用 | UI 库 | 作用 |
|---|---|---|
| `frontend/apps/web-antd` | ant-design-vue | Ant Design 业务应用 |
| `frontend/apps/web-ele` | element-plus | Element Plus 业务应用 |
| `frontend/apps/web-naive` | naive-ui | Naive UI 业务应用 |
| `frontend/apps/web-tdesign` | tdesign-vue-next | TDesign 业务应用 |
| `frontend/apps/backend-mock` | Nitro/h3 | 开发期 API mock |
| `frontend/playground` | 共享组件与适配器 | 实验、演示和 E2E 场景 |

四个 `web-*` 应用共享页面开发模式、权限、请求、布局和工具包；具体 UI 组件由各自 `src/adapter/` 注册。共享业务代码不能直接导入某一 UI 库，否则会破坏多主题复用。

## 3. 前端包层次

- `packages/@core/`：跨 UI 的基础抽象，包括 design、icons、shared、typings、composables、preferences 和 form/layout/menu/popup/tabs/shadcn UI kit。
- `packages/effects/`：可组合业务能力，包括 access、common-ui、hooks、layouts、plugins 和 request。
- `packages/` 平铺包：constants、icons、locales、preferences、stores、styles、types、utils。
- `internal/`：共享 TypeScript 配置、Vite 配置和插件、Tailwind 配置、Node 工具以及 ESLint/Prettier/Stylelint/Commitlint 预设。
- `scripts/`：`turbo-run` 交互式任务选择器、`vsh` 质量检查工具和部署脚本。

包通过 `package.json` 的公开 exports 互相引用。新增公共能力时，应先判断它是 UI 无关核心能力、可复用效果包，还是单一 app 的业务代码。

## 4. 前端运行流程

应用入口通常按以下顺序执行：

1. `main.ts` 计算应用 namespace 并初始化 preferences；
2. 异步加载 `bootstrap.ts`，避免启动逻辑阻塞主入口；
3. 初始化组件 adapter 和统一表单；
4. 创建 Vue app，注册 i18n、Pinia、loading、权限指令、Tippy、Motion；
5. 安装 router 和路由守卫；
6. 挂载应用，移除全局 loading。

路由支持 `frontend`、`backend` 和 `mixed` 三种 access mode。前端模式读取静态模块路由并按角色过滤；后端模式把服务器菜单转换为动态路由；混合模式合并两种来源。权限码由 access store 管理，页面可使用 `v-access` 或访问控制组件控制按钮和区域。

请求层位于 `frontend/packages/effects/request`，提供 axios `RequestClient`、认证/语言请求头、响应解包、401 刷新、错误提示，以及文件上传、下载和 SSE 扩展。应用接口封装放在各 app 的 `src/api/`，页面不应自行散落请求实现。

## 5. 后端模块

- `backend/app/main.py`：FastAPI 应用入口、CORS 和路由注册。
- `backend/app/api/v1/`：auth、user、menu、worklog、timezone、system，以及 project/plan/report/statistic 等领域路由。
- `backend/app/core/`：配置、数据库、依赖注入、安全和 JWT。
- `backend/app/models/`：SQLAlchemy 表模型。
- `backend/app/schemas/`：Pydantic 输入输出模型。
- `backend/app/crud/`：数据库访问与领域 CRUD。
- `backend/app/utils/`：分页和统一响应。
- `backend/app/sql/`：DDL、初始化脚本和数据库说明。
- `backend/testPy/`：密码检查、导入数据、DDL 执行和查询等维护脚本，不等同于完整自动化测试套件。

主要配置是 `DATABASE_URL`、`JWT_SECRET` 和 `JWT_EXPIRE_MINUTES`。生产环境应替换 secret、数据库密码和初始化管理员密码。后端驱动使用 `psycopg` 3，旧文档中出现的 psycopg2 描述已经过时。

## 6. 数据库

数据库由 `backend/sql/database_ddl.sql` 定义，涉及：部门、角色、用户、权限码、菜单、用户角色权限映射、时区、工作日志、项目、项目统计、年度计划、问题、通知、报告模板和任务等领域。权限、菜单元数据、团队成员和报告内容部分使用 JSON/JSONB。

初始化通过 `backend/sql/init_database.py` 完成，而不是依赖 FastAPI 启动时自动迁移。修改表结构必须同步检查 DDL、SQLAlchemy model、Pydantic schema、CRUD、API 和种子数据；当前仓库没有明确的 Alembic 版本迁移流程，因此必须手工记录并先备份数据库。

## 7. 容器拓扑

根 `docker-compose.yml` 组织三个服务：

- PostgreSQL：保存业务数据；
- backend：构建 `docker/backend/Dockerfile`，监听容器 8000；
- frontend：构建 `docker/frontend/Dockerfile`，由 Nginx 提供静态前端并反代 API。

仓库中存在多份 Nginx 配置，必须确认实际部署使用的文件：`docker/frontend/nginx.conf`、`frontend/nginx.conf` 和 `frontend/scripts/deploy/nginx.conf` 的反代目标并不完全一致。生产部署不要直接照搬旧文档中的域名，先核对当前环境和 Compose 网络。

## 8. 当前状态边界

代码中可以确认的是 Vue/FastAPI/PostgreSQL 工作流、登录权限、工时和系统管理基础能力，以及多 UI 管理后台底座。旧宣传文本提到的 Redis、Celery、AI 大模型、LangChain、自动 PPT/PDF/Word/Excel 报告等，在当前源码中没有形成可验证的完整实现，后续如开发应单独补充依赖、配置、接口和测试。

CI/CD 文件仍可能保留上游仓库判断和上游 secrets；私有 fork 使用前必须重新检查。部分前端本地 Docker 脚本和 Dockerfile 路径也存在多套历史实现，执行前应打开脚本确认，不能仅依据旧 README。

## 9. 推荐入口

- 总览和准确的启动/部署命令： [根 README](../../README.md)
- 后端接口： [API_DOCUMENTATION.md](../../backend/app/api/API_DOCUMENTATION.md)
- 系统接口： [SYSTEM_API_DOCUMENTATION.md](../../backend/app/api/SYSTEM_API_DOCUMENTATION.md)
- 数据库说明： [DATABASE_README.md](../../backend/sql/DATABASE_README.md)
- 前端包与脚本： [frontend/package.json](../package.json)、[pnpm-workspace.yaml](../pnpm-workspace.yaml)、[turbo.json](../turbo.json)
