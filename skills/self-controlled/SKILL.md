---
name: self-controlled
description: 维护「自控工作记录系统」（Vben Admin 5 前端 + FastAPI/PostgreSQL 后端）时使用。覆盖仓库结构、数据模型、接口清单、前端页面、部署与排障配方，以及本项目踩过的坑（Univer 表格、nginx rewrite、镜像内代码、AI 供应商 thinking）。当需要在本仓库改代码、加接口/页面、查数据库、部署上线或排查线上问题时使用。
---

# 自控工作记录系统 · 维护手册

一句话定位：一个**个人研发工作台账 + 汇报产出**系统。日常记「今天做了什么」，系统产出周报/月报/述职、项目看板、数据看板、自定义大屏/报表、PPT。

## 何时用这个 skill

- 要在本仓库新增/修改功能（接口、页面、组件）
- 要查数据（哪张表、字段含义、跑一条 SQL）
- 要部署（前端 dist、后端镜像）
- 线上出问题要看日志/定位
- 要理解某块业务为什么这么设计（尤其是 Univer 表格、权限、AI）

## 三层心智模型

```
① 数据层  FastAPI + SQLAlchemy2 + PostgreSQL16
           backend/app/models/*.py       表定义
           backend/app/api/v1/biz.py     通用 CRUD 注册表（BIZ_ENTITIES）
           backend/app/core/perms.py     权限树（PERMISSION_TREE）

② 业务层  各功能路由 backend/app/api/v1/<feature>.py

③ 展示层  Vben Admin 5 前端（Vue3 + ant-design-vue + Element Plus + Tailwind）
           frontend/playground/src/views/**      页面
           frontend/playground/src/router/routes/modules/*.ts  菜单（静态路由！）
           frontend/playground/src/components/crud-page/index.vue  Univer 表格内核
```

> **关键认知**：菜单是**前端静态路由**驱动（`accessMode = frontend`），新增页面必须改
> `src/router/routes/modules/*.ts`，只写 `sys_menu` 表是不会出现在侧边栏的（自定义大屏/报表是唯一例外，
> 它们通过 `router/access.ts` 的注入逻辑挂载）。

## 仓库地图

| 路径 | 说明 |
| --- | --- |
| `backend/app/main.py` | 应用入口，**所有路由都在这里 include**，看新增模块加没加 |
| `backend/app/api/v1/` | 27 个路由文件，见 `reference/api.md` |
| `backend/app/models/` | 41 张表，见 `reference/db.md` |
| `backend/app/core/perms.py` | 权限码树；新接口要加权限码，否则非 admin 403 |
| `backend/app/core/database.py` | `SessionLocal` / `engine` |
| `frontend/src/views/**` | 页面，见 `reference/frontend.md` |
| `frontend/src/api/*.ts` | 接口封装（统一 `requestClient`） |
| `frontend/src/components/crud-page/index.vue` | 表格内核（Univer），改动风险最高 |
| `frontend/src/router/routes/modules/` | 菜单定义 |
| `docker-compose.server.yml` | 线上编排（backend / frontend / postgres） |
| `nginx.frontend.conf` | 前端静态 + `/api/` 反代，**新增模块要加进 rewrite 白名单** |
| `scripts/gen_skill_docs.py` | 重新生成本 skill 的三个 reference 文档 |
| `skills/self-controlled/reference/*.md` | 自动生成的 API / 数据模型 / 前端页面清单 |

## 常用命令

### 本地开发

```bash
# 后端
cd backend && pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 前端（playground 是生产构建目标）
cd frontend && pnpm install
pnpm dev              # 开发
pnpm build:play       # 生产构建（产物 frontend/playground/dist）
```

### 服务器部署（本项目实际用法）

```bash
# 前端：把 dist 覆盖到挂载目录即可，无需重启
tar -czf dist.tgz -C frontend/playground/dist .
scp dist.tgz <server>:/tmp/ && ssh <server> \
  'rm -rf /opt/self-controlled/frontend-dist/* && tar -xzf /tmp/dist.tgz -C /opt/self-controlled/frontend-dist'

# 后端：代码是打进镜像的，改 .py 必须重新 build（restart 无效！）
cd /opt/self-controlled
docker compose -f docker-compose.server.yml build backend
docker compose -f docker-compose.server.yml up -d backend

# 看日志
docker logs -f --tail=100 self_backend

# 进库
docker exec -it self_postgres psql -U admin -d self_controlled
```

### 重新生成本 skill 的参考文档

```bash
python scripts/gen_skill_docs.py
# {"api_routes": 170, "tables": 43, "pages": 33, "datasets": 7, "perm_modules": 34, "mcp_tools": 9}
python scripts/gen_skill_docs.py --check   # 文档与代码不一致时 exit 2
```

## 数据模型速查（最常用的几张）

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `biz_daily` | 日常记录（工作 + 休息都在这里） | `work_date`、`project`、`content`、`work_type`、`actual_hours`、`rest_type`、`rest_hours`、`user_id` |
| `biz_ledger` | 工作台账（缺失功能/待办） | `record_date`、`title`、`category`、`priority`、`status`、`source` |
| `biz_project` | 项目 | `name`、`status`、`priority`、`progress`、`start_date`、`end_date`、`sort_order` |
| `biz_plan` | 年度计划 | `year`、`month`、`category`、`content`、`result`、`actual_hours` |
| `biz_issue` | 问题/Bug | `title`、`category`、`severity`、`status`、`reporter` |
| `biz_conn` | 数据连接（对标 SmartBI） | `name`、`db_type`、`host`、`port`、`db_name`、`username`、`password`(Fernet)、`advanced` |
| `biz_screen` | 自定义大屏/报表 | `name`、`kind`(screen/report)、`conn_id`、`spec`(JSONB)、`menu_id` |
| `biz_auto_job` | 自动化任务 | `trigger_type`、`condition_type`、`action_type`、`*_config` |
| `biz_prompt` | AI 提示词（可改） | `key`、`name`、`content` |
| `biz_ppt_doc` / `biz_ppt_template` | PPT 文档 / 模板 | `slides`(JSON)、`template_id` |

**休息行的约定**（重要）：`biz_daily` 里纯休息记录 = `rest_hours > 0` 且 `content` 为空；
这类行 **`project/work_type/difficulty/urgency` 必须为 NULL**，统计时要排除，否则会冒出一堆「未填写」。
统计口径：**8 小时 = 1 天**，`rest_days = sum(rest_hours)/8`。

## 典型任务配方

### 新增一个业务接口

1. 在 `backend/app/models/` 加模型（继承 `Base`），`main.py` 的 lifespan 里 `create_all` 会自动建表
2. 在 `backend/app/api/v1/<feature>.py` 写 router
3. `backend/app/main.py`：`from app.api.v1 import ... <feature>` + `app.include_router(feature.router, prefix="/api/v1/<feature>", tags=[...])`
4. 若需要权限：`core/perms.py` 加权限码，接口内 `require_perm("xxx.yyy")`（**只传 1 个参数**）
5. `nginx.frontend.conf` 的 rewrite 白名单加模块名（否则线上 404）
6. 重新 build 后端镜像

### 新增一个页面 + 菜单

1. `frontend/src/views/<module>/<page>/index.vue`
2. `frontend/src/router/routes/modules/<module>.ts` 加 `{ path, name, meta:{icon,title}, component: () => import('#/views/...') }`
3. `frontend/src/api/<module>.ts` 里用 `requestClient` 封装接口
4. 构建 + 覆盖 dist

### 表格类页面（日常记录/台账/项目列表/问题/学习）

都复用 `components/crud-page/index.vue`，传 `fields` 描述即可。改这个组件要极其小心：

- 它是 **Univer 网格**，不是普通表格；`setValue({v,s})` 是**合并**样式，清样式要显式传 `null`
- 隐藏 ID 列：`hideColumn(0)`，字段索引要 `-1`
- 删除检测靠轮询 `verifyRows()`，有安全阀（缺失 >3 行或 >30% 就不删，防渲染异常误删数据）
- **不要在值变更事件里 setValue**，会死循环；需要改样式用 `scheduleRestyle()` 防抖

### 查数据（不想开 psql）

用同仓库的 MCP server（见下），或：

```bash
docker exec self_postgres psql -U admin -d self_controlled -c "select work_date, project, actual_hours from biz_daily order by work_date desc limit 5;"
```

### AI 相关

- 供应商配置在 `ai_provider` 表（`base_url`/`model`/`enabled`/`is_default`）
- OpenAI 兼容地址必须是 `.../v3`（火山）；`/api/coding` 是 Anthropic 协议入口，用不了
- 豆包/GLM 默认「深度思考」会几分钟不出结果 → 请求里 `"thinking": {"type":"disabled"}`，除非用户要思考过程
- 任务型接口（报告/PPT）是 `POST /api/v1/report/task/start` + 轮询 `GET /api/v1/report/task/{id}`，步骤通过 `_step()` 记录

## 踩过的坑（血泪版）

| 现象 | 根因 | 正确做法 |
| --- | --- | --- |
| 改了 .py 但接口还是 404 | 后端代码**打进镜像**，`docker restart` 不生效 | `docker compose build backend && up -d backend` |
| 新模块线上 404 | nginx `/api/` rewrite 白名单没加 | 改 `nginx.frontend.conf` 后 `docker exec self_frontend nginx -s reload` |
| 加字段后接口 500 | 模型加了列但库里没有 | `ALTER TABLE ... ADD COLUMN` 或临时删掉模型字段 |
| 数据被删了 | 表格删除检测阈值过松 | 用 `verifyRows` 的安全阀；改前先 `pg_dump --data-only -t <table>` |
| 统计里全是「未填写」 | 休息行带了 work_type/难度 | 清洗：`UPDATE biz_daily SET project=NULL, work_type=NULL, difficulty=NULL, urgency=NULL WHERE rest_hours>0 AND coalesce(content,'')=''` |
| 自定义大屏挂菜单不显示 | 菜单是静态路由 | 走 `router/access.ts` 注入（已实现 `GET /custom/screens-mounted`） |
| 改文件后代码乱码 | PowerShell `Set-Content` 覆盖 UTF-8 无 BOM 文件 | 用编辑器/`[System.IO.File]::WriteAllText(..., UTF8Encoding($false))` |
| 分组查询报 GroupingError | `func.to_char()` 在 SELECT/GROUP BY 生成了两个占位符 | 用 `func.date_trunc(text("'month'"), col)` |

## 安全约定

- 仓库里**不允许**出现真实域名、内网 IP、密码、token；一律用 `<DB_PASSWORD>`、`api.example.com` 之类占位符
- 真实配置只放服务器 `.env`（已被 `.gitignore` 忽略）
- `POST /auth/reset-admin-password` 需要 `ALLOW_RESET_ADMIN=1` 才生效

## 参考文档（自动生成，改动后重跑脚本）

- [`reference/api.md`](reference/api.md) —— 170 个接口
- [`reference/db.md`](reference/db.md) —— 43 张表
- [`reference/frontend.md`](reference/frontend.md) —— 33 个页面
- [`reference/datasets.md`](reference/datasets.md) —— 7 个内置数据集（AI 报告 / PPT / MCP 共用口径）
- [`reference/perms.md`](reference/perms.md) —— 34 个权限模块及动作
- [`reference/mcp-tools.md`](reference/mcp-tools.md) —— MCP 9 个工具与安全默认值

## 配套 MCP Server

`tools/mcp-self-controlled/server.py`（v2.0.0，纯标准库，Python 3.8+，无第三方依赖）。

### 设计原则

1. **业务数据不做裸 SQL**：数据集/历史/概览走应用 API（`SC_API_BASE` + `SC_API_TOKEN`），鉴权与数据域交给后端，不在 MCP 里重写口径。
2. **SQL 只是兜底**：`query_readonly` 默认关闭，开了也必须用只读库角色 `mcp_ro`，单条语句、关键字黑名单、敏感表/列拒绝、行数封顶。
3. **传输按 MCP 规范**：stdio 默认**换行分隔 JSON**（JSONL）；`SC_TRANSPORT=frame` 才是旧式 `Content-Length` 分帧。
4. **每次调用留痕**：审计写 `~/.sc-mcp/audit.jsonl`，参数只记 sha1 前 12 位。

### 工具

| 工具 | 需要什么 | 说明 |
| --- | --- | --- |
| `project_overview` | 无 | 仓库结构、文档索引、常用命令 |
| `list_tables` | 只读库 | 表清单 + 估算行数（敏感表隐藏） |
| `describe_table` | 只读库 | 字段/类型/中文注释（敏感列隐藏） |
| `list_datasets` | `SC_API_TOKEN` | 7 个内置数据集元数据 |
| `preview_dataset` | `SC_API_TOKEN` | 按 code/时间范围取数据集样本（走 `/dataset/preview`） |
| `report_history` | `SC_API_TOKEN` | AI 报告 / 企微周报 / PPT 生成历史 |
| `query_readonly` | `SC_ALLOW_QUERY=1` + 只读库 | 只读 SQL，最多 200 行（上限 500） |
| `api_routes` | 无 | 后端接口清单 |
| `tail_logs` | `SC_ALLOW_LOGS=1` | 后端最近的日志（自动脱敏 sk-/ark-/Bearer/password） |

### 接入示例

```json
{
  "mcpServers": {
    "self-controlled": {
      "command": "python",
      "args": ["C:/gitHub/self-controlled/tools/mcp-self-controlled/server.py"],
      "env": {
        "SC_API_BASE": "http://your-server:8000",
        "SC_API_TOKEN": "<登录后拿到的 accessToken>",
        "SC_SSH_HOST": "your-server-ip",
        "SC_SSH_USER": "ubuntu",
        "SC_SSH_KEY": "C:/path/to/key.pem",
        "SC_DOCKER": "sudo docker",
        "SC_PG_USER": "mcp_ro",
        "SC_PG_PASSWORD": "<只读角色密码>"
      }
    }
  }
}
```

### 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `SC_REPO` | 脚本上两级 | 仓库根目录 |
| `SC_TRANSPORT` | `jsonl` | 生产/客户端用默认；`frame` 只给旧脚本 |
| `SC_API_BASE` / `SC_API_TOKEN` | 空 | 应用 API 地址与访问令牌（数据集/历史工具需要） |
| `SC_SSH_HOST` / `SC_SSH_USER` / `SC_SSH_KEY` / `SC_SSH_PORT` | 空 / ubuntu / 空 / 22 | 设置后远程执行 docker |
| `SC_DOCKER` | `sudo docker` | 远程需要 sudo 时保持默认 |
| `SC_PG_CONT` / `SC_BE_CONT` | `self_postgres` / `self_backend` | 容器名 |
| `SC_DB` / `SC_PG_USER` / `SC_PG_PASSWORD` | `self_controlled` / `mcp_ro` / 空 | 只读角色，**不要**用 `admin` |
| `SC_ALLOW_QUERY` / `SC_ALLOW_LOGS` | 关闭 | 显式开启 SQL / 日志工具 |
| `SC_MAX_ROWS` | 200（上限 500） | `query_readonly` 行数封顶 |
| `SC_AUDIT_FILE` | `~/.sc-mcp/audit.jsonl` | 审计日志 |

只读角色建法（服务器执行一次）：

```sql
CREATE ROLE mcp_ro LOGIN PASSWORD '<强密码>';
GRANT CONNECT ON DATABASE self_controlled TO mcp_ro;
GRANT USAGE ON SCHEMA public TO mcp_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO mcp_ro;
-- 再逐表 REVOKE 敏感表：ai_provider / ai_api_key / ai_config / ai_key_audit / sys_user / sys_user_role / biz_conn
```

### 自测

```bash
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' | python tools/mcp-self-controlled/server.py
```

## 数据口径（做分析前必看）

| 口径 | 规则 | 代码位置 |
| --- | --- | --- |
| 1 天 | **8 小时**（`rest_hours/8`、`actual_hours/8`），展示保留 1 位小数 | 全站约定 |
| 休息行 | `rest_hours > 0 且 content 为空` → `project/work_type/difficulty/urgency` 必须 NULL；统计工时要排除 | `crud-page`、`export_csv` |
| 「本期工作天数」 | 该期 `actual_hours` 之和 ÷ 8 | `report.py` analytics |
| 「本期休息天数」 | 该期 `rest_hours` 之和 ÷ 8 | 同上 |
| 项目排序 | 一律 `project_order_key()`：`(sort_order IS NULL) OR sort_order = 0` → `sort_order` → `id` | `backend/app/api/v1/biz.py` |
| 假期额度 | 年假/福利假按年（1 月 1 日重置）、调休按「加班累计 + 手动调整 − 已用」，单位天（最小 0.5） | `calendar.py` `_leave_summary` |
| 数据域 | 当前用 `username == "admin"` 判定管理员，非管理员只看自己的记录；`sys_role.data_scope` **尚未实现** | `dataset.py _scope()` |
| 记录数 | 工时统计排除休息行；`biz_daily` 总量包含休息行 | 各接口分别说明 |

## AI 相关模块的边界（重要）

- **AI 报告 / 企微周报 / PPT 生成**都在后端进程内完成（`ai_task.py` 任务 + 步骤），不是 MCP 客户端。
- 想让模型「调用工具」需要先给 `ai_client.build_request/parse_response` 加 `tools`/`tool_calls` 支持；当前没有，所以**不要**在页面里宣称「工具调用」。
- 页面上的「AI 执行过程」来自 `_step()` 上报（提示词全文、数据摘要、token、耗时、思考），这就是当前可观测性的全部。
- 新增数据源优先走 `dataset.py` 的 `DATASETS`，AI 报告、PPT、MCP `preview_dataset` 会自动共用。
