# Self-Controlled 项目指令

## 项目定位

这是一个前后端一体化的工时与项目协同系统：

- `backend/`：FastAPI + SQLAlchemy 2 + psycopg 3 + PostgreSQL；
- `frontend/`：Vue 3 + TypeScript + Vite 的 pnpm/Turborepo monorepo；
- `docker/` 与 `docker-compose.yml`：PostgreSQL、backend、Nginx frontend 的容器部署。

完整架构见 `README.md` 和 `docs/reports/project-reading-report.md`。本文件只保存对 Agent 有直接约束力的规则。

## 工作前必读

根据改动范围读取：

- 前端任务：`frontend/CLAUDE.md`；
- 后端或数据库任务：`backend/CLAUDE.md`；
- 部署/CI/安全任务：`.claude/contracts/known-risks.md`；
- 验收任务：`.claude/contracts/acceptance-contract.md`；
- 稳定项目知识索引：`.claude/PROJECT-MEMORY.md`。

不要读取或修改生成目录中的副本：`node_modules/`、`venv/`、`__pycache__/`、`dist/`、`.turbo/`、`.vite/`。

## 架构不变量

1. 前端共享业务能力通过 `packages/@core`、`packages/effects` 和公开 package exports 复用；不要跨包导入另一个包的私有 `src` 路径。
2. 四套 UI 应用的具体组件差异收敛到各 app 的 `src/adapter/`、provider、主题和样式入口；共享业务代码不要直接绑定某一 UI 库。
3. 后端变更遵循 `api → schema → crud → model → database` 分层；路由不承载裸 SQL、密码实现或大段领域逻辑。
4. 数据库结构以 `backend/sql/database_ddl.sql` 为初始化基线。修改表结构必须同步 model、schema、CRUD、API、初始化脚本和文档。
5. API 契约变更必须同步前端 `src/api/`、统一响应处理和接口文档。
6. 未在源码中确认的 Redis、Celery、AI/LangChain、自动报告等能力只能标记为“计划/未确认”，不能写成已实现。

## 禁止事项

- 不提交真实 `.env`、JWT secret、数据库密码、token 或生产私有地址。
- 不把 `admin/<ADMIN_PASSWORD>` 或 Compose 示例密码当作生产凭据。
- 不为“让验证通过”而修改测试、评分器、CI gate 或验收口径；若这些资产本身需要修改，先说明理由与影响。
- 不执行 `docker compose down -v`、删除数据库、重置生产密码、发布、推送或外部部署，除非用户明确授权。
- 不将 `frontend/docs` 当作 Agent 报告目录；该目录属于 VitePress 站点。Agent 工程报告放在根 `docs/reports/`。
- 不在项目 skill 中调用或加载 `pua`/`pua:pua` router，避免递归加载。

## 常用命令

前端命令从 `frontend/` 执行：

```bash
pnpm install
pnpm dev
pnpm lint
pnpm check:type
pnpm test:unit
pnpm build
```

后端命令从 `backend/` 执行：

```bash
python -m venv .venv
pip install -r requirements.txt
python sql/init_database.py
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

完整栈从仓库根执行：

```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs -f backend
```

## 验证矩阵

- 纯文档：检查链接、事实来源、Git diff；无需运行应用测试。
- 前端 TS/Vue：至少运行受影响 workspace 的 typecheck；跨包或构建配置改动再运行 lint/build。
- 后端 Python：至少做导入/编译检查和相关 API 测试；涉及数据库时使用隔离数据库验证。
- 数据库：在干净数据库验证初始化，并在已有数据副本验证升级；禁止直接拿生产库试验。
- Docker/Nginx：运行 `docker compose config`、镜像构建、健康检查、登录和一个受保护接口。
- CI/权限/发布：仅给出候选通过结论，保留外部 verifier 或用户最终批准。

交付时列出实际运行的命令、结果、未运行项和剩余风险。没有证据时使用“候选完成”，不要写“已完全验证”。
