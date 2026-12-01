# Project Memory Index

> 这是团队可提交的项目级稳定知识索引。它不同于 Claude 用户目录下的自动 memory：这里只保存会影响后续工程决策、且不适合每次重新扫描的高层事实。事实变化时应与代码同一提交更新。

## 核心事实

- 系统边界：FastAPI 后端 + Vue/pnpm monorepo 前端 + PostgreSQL + Docker Compose。
- 前端底座：vben-admin 5.5.9 私有 fork，四套 UI app 通过 adapter 复用业务能力。
- 后端驱动：psycopg 3；旧文档中的 psycopg2 描述已过时。
- 数据库演进：当前以 DDL 初始化为主，没有完整的版本化 migration 链。
- 生产容器前端：当前构建和发布 `playground/dist`，不是 `web-antd/dist`。
- CI：多个 GitHub workflow 仍以 `vbenjs/vue-vben-admin` 作为仓库条件，私有 fork 不能假设 CI 正常运行。

## 权威入口

- 项目总览：`README.md`
- Agent 规则：`CLAUDE.md`、`frontend/CLAUDE.md`、`backend/CLAUDE.md`
- 项目阅读报告：`docs/reports/project-reading-report.md`
- 风险清单：`.claude/contracts/known-risks.md`
- 验收契约：`.claude/contracts/acceptance-contract.md`
- 数据库基线：`backend/sql/database_ddl.sql`
- 前端命令：`frontend/package.json`
- 完整栈：`docker-compose.yml`

## 维护规则

- 不在这里复制大段源码、命令输出或短期任务状态。
- 风险细节只放 `known-risks.md`，本文件只做索引。
- 代码事实变化后同步更新相关 CLAUDE、报告和风险文件，避免记忆漂移。
