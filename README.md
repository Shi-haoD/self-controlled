<div align="center">

# Self-Controlled

**把工作记录、项目协同和 AI 报告放在一个后台里**

记录工时 → 汇总分析 → 生成周报 / 月报 / PPT，一条链路走完。

[![Vue](https://img.shields.io/badge/Vue-3.x-42b883?logo=vue.js&logoColor=white)](https://vuejs.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791?logo=postgresql&logoColor=white)](https://www.postgresql.org)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](#license)

</div>

---

## ✨ 能做什么

| 模块 | 能力 |
| --- | --- |
| 🗓 **工作记录** | 日历 + 表格双视图，休息日自动判定，支持 Excel 批量导入 |
| 📋 **工作台账** | 缺失功能 / 待办 / 技术债统一登记，支持优先级、来源、状态流转 |
| 📊 **统计分析** | 按项目、类型、难度、紧急度、人员多维统计，热力图看一年记录密度 |
| 🚀 **项目管理** | 项目知识库、看板、项目链接（线上 / 测试 / SVN）、Bug 跟踪 |
| 🤖 **AI 报告** | 周报 / 月报 / 年终 / 述职一键生成，支持 Word、PDF、PPT 导出 |
| 📑 **PPT 生成** | 上传自己的 PPT / Word / PDF 模板，AI 按模板页数与结构填充内容 |
| 📈 **大屏 & 报表** | 拖拽式自定义大屏（图表 / 指标卡 / 透视表 / 筛选器联动），可发布到菜单 |
| 🔌 **数据连接** | 接 PostgreSQL / MySQL 等数据源，在线看表结构、跑 SQL、上传 Excel 建表 |
| ⏰ **自动化** | 定时任务：休息日补记录、工时汇总、台账提醒、AI 日报 / 周报 |
| 🔐 **权限体系** | RBAC 菜单权限 + 接口权限，前后端一致 |

## 🏗 架构

```text
┌──────────────────────────────┐
│  Vue 3 + TypeScript (Vben 5) │  日历 / 台账 / 看板 / 大屏 / 报表编辑器
└───────────────┬──────────────┘
                │  REST (JWT)
┌───────────────▼──────────────┐
│      FastAPI + SQLAlchemy    │  27 个路由模块 · 150+ 接口
│  AI 任务 · 数据连接 · 自动化 │
└───────────────┬──────────────┘
                │
┌───────────────▼──────────────┐
│        PostgreSQL 16         │  40+ 业务表
└──────────────────────────────┘
```

## 🚀 快速开始

```bash
git clone https://github.com/Shi-haoD/self-controlled.git
cd self-controlled

cp .env.example .env          # 填入数据库密码与 JWT 密钥
docker compose up -d --build  # 起 PostgreSQL + 后端 + 前端
# 访问 http://localhost:8080
```

本地开发（前后端分离）：

```bash
# 后端
cd backend && pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 前端
cd frontend && pnpm install && pnpm dev
```

## 🧱 技术栈

| 层 | 选型 |
| --- | --- |
| 前端 | Vue 3 · TypeScript · Vite · Pinia · Element Plus / Ant Design Vue · ECharts · Univer |
| 后端 | Python 3.12 · FastAPI · SQLAlchemy 2 · psycopg3 · Pydantic v2 |
| 数据库 | PostgreSQL 16 |
| AI | OpenAI 兼容接口（火山引擎 / DeepSeek / 本地 Ollama 均可切换） |
| 部署 | Docker Compose · Nginx |

## 📁 目录

```text
self-controlled/
├── backend/app/
│   ├── api/v1/      # 业务路由（记录、项目、报告、大屏、自动化…）
│   ├── models/      # SQLAlchemy 模型
│   ├── core/        # 配置、鉴权、权限
│   └── utils/       # 响应封装、分页、导出
├── frontend/playground/src/
│   ├── views/       # 页面（work / project / report / custom / ai）
│   ├── api/         # 接口封装
│   └── components/
├── docker/          # Dockerfile 与 nginx 配置
├── docs/            # 部署、权限、数据导入说明
├── skills/          # 给 AI 编码助手用的项目技能包
└── tools/           # MCP server（让 AI 直接查库、看接口）
```

## 🤝 给 AI 助手用

仓库自带两个「让 AI 快速上手」的入口：

- **`skills/self-controlled/SKILL.md`** —— 项目心智模型、数据约定、常见改造配方、踩坑清单
- **`tools/mcp-self-controlled`** —— MCP server，可查表结构、跑只读 SQL、看接口列表、tail 容器日志

```bash
python tools/mcp-self-controlled/server.py   # stdio JSON-RPC
```

## 📚 文档

| 文档 | 内容 |
| --- | --- |
| [docs/project-guide.md](docs/project-guide.md) | **项目导览与代码复核指南**：架构、阅读顺序、学习路线、风险与证据 |
| [docs/deployment.md](docs/deployment.md) | 服务器部署与容器编排 |
| [docs/permission.md](docs/permission.md) | 权限模型与菜单配置 |
| [docs/data-import.md](docs/data-import.md) | Excel 记录导入规则 |
| [skills/self-controlled/SKILL.md](skills/self-controlled/SKILL.md) | 开发约定与改造配方 |

## 🔒 安全说明

- 仓库内不含真实数据库口令、服务器地址或 API Key
- 敏感配置统一通过 `.env` 注入，模板见 [.env.example](.env.example)
- 生产部署请自行更换 `JWT_SECRET`、数据库密码与初始管理员口令

## License

MIT
