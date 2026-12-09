#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把「本项目用到的技术与关键代码」灌进学习中心（biz_learn 表）。

用法（在服务器上、容器内或本机均可）::

    python scripts/seed_learn_docs.py            # 默认 http://127.0.0.1:8000
    python scripts/seed_learn_docs.py http://self.liushihao.top/api

幂等：按 title 判断，已存在则跳过（加 --force 则更新内容）。
只用标准库，不依赖 requests。
"""
import json
import sys
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("http") else "http://127.0.0.1:8000/api"
FORCE = "--force" in sys.argv
USER = {"username": "admin", "password": "admin123"}


def req(method, path, data=None, token=None):
    url = BASE.rstrip("/") + path
    body = json.dumps(data).encode("utf-8") if data is not None else None
    r = urllib.request.Request(url, data=body, method=method)
    r.add_header("Content-Type", "application/json")
    if token:
        r.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(r, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


DOCS = [
    # ------------------------------------------------------------------ 1
    dict(
        category="项目",
        level="入门",
        title="一图看懂：这个项目到底是怎么搭起来的",
        tags="架构,总览,前后端",
        summary="用一条「记工时」的链路，把浏览器、nginx、FastAPI、PostgreSQL、AI 五层串起来讲一遍。",
        content="""# 一图看懂：这个项目是怎么搭起来的

> 一句话：**一个人的工作记录系统**——每天记工时，系统把它变成看板、报表、周报、PPT。

## 1. 五层结构

```
┌─────────────────────────────────────────────┐
│ 浏览器（Vue 3 单页应用）                      │
│  工作台 / 日历 / 台账 / 看板 / 大屏 / 报表      │
└───────────────┬─────────────────────────────┘
                │ 所有请求都带 Authorization: Bearer <token>
                ▼
┌─────────────────────────────────────────────┐
│ nginx（self_frontend 容器）                  │
│  /            → 静态文件 frontend-dist       │
│  /api/        → 反代后端 8000                │
│  /uploads/    → 反代后端（图片/附件/PPT）      │
└───────────────┬─────────────────────────────┘
                ▼
┌─────────────────────────────────────────────┐
│ FastAPI（self_backend 容器）                 │
│  api/v1/*  27 个路由文件、150+ 接口           │
│  models/*  SQLAlchemy 2 映射 47 张表          │
│  core      鉴权 / 权限码 / 数据库会话          │
└──────┬───────────────────────┬──────────────┘
       │                       │
       ▼                       ▼
┌──────────────┐        ┌────────────────────┐
│ PostgreSQL 16│        │ 大模型（可选）       │
│ self_postgres│        │ 火山 doubao / 本地   │
│ 47 张表       │        │ Qwen / DeepSeek     │
└──────────────┘        └────────────────────┘
```

## 2. 一次「记工时」的完整链路

1. 你在日历点某天 → 弹窗填「4 小时 / 政策法规库 / 编码」
2. 前端 `calendar/index.vue` 调 `POST /api/v1/biz/dailies`
3. nginx 把 `/api/` 转给 `self_backend:8000`
4. FastAPI 先过 `current_user` 依赖（解 token → 查 sys_user）
5. `biz.py` 用 SQLAlchemy 拼 INSERT，写进 `biz_daily`
6. 返回 `{code:0, data:{...}}`，前端刷新当月数据
7. 分析页/看板再各自 `GET` 汇总，用 ECharts 画出来

## 3. 三个「层」的边界

| 层 | 该放什么 | 不该放什么 |
|---|---|---|
| 前端 | 交互、图表、表单校验、缓存 | 业务计算、SQL |
| 后端 | 权限、业务规则、聚合、AI 编排 | 页面样式 |
| 数据库 | 事实数据、约束、索引 | 业务逻辑（存储过程） |

## 4. 为什么这么分

- **前后端分离**：前端打包成静态文件，换版本不用重启后端
- **单一后端容器**：个人系统，一台 2C4G 机器足够
- **数据库独立容器**：备份/迁移只动一个卷

## 5. 继续读

- 前端：`前端：Vben Admin 5 + Vue3 是怎么组织的`
- 后端：`后端：FastAPI + SQLAlchemy 2 的分层`
- 数据：`数据库：47 张表怎么分工`
""",
    ),
    # ------------------------------------------------------------------ 2
    dict(
        category="前端",
        level="进阶",
        title="前端：Vben Admin 5 + Vue 3 是怎么组织的",
        tags="vue3,vite,tailwind,element-plus,echarts,univer",
        summary="说明 Vben 的目录约定、本项目加页面要改哪几个文件、常用组件库各自的职责。",
        content="""# 前端：Vben Admin 5 + Vue 3

## 1. 技术栈

| 库 | 版本 | 作用 |
|---|---|---|
| Vue | 3.5 | 组合式 API（`<script setup>`） |
| Vite | 6/7 | 开发服务器 + 打包 |
| TypeScript | 5.6+ | 类型 |
| Vben Admin | 5.5.9 | 后台骨架：布局、登录、路由、权限、主题 |
| Tailwind CSS | 3 | 原子样式（本项目几乎所有布局都用它） |
| Element Plus | 2.x | 表单/弹窗/表格/日期选择 |
| ECharts | 5.x | 柱状、折线、饼图、热力图 |
| Univer | 1.5.2 | 类 Excel 表格（台账/日常记录用） |
| md-editor-v3 | 5.x | Markdown 编辑器（学习中心） |
| Pinia | - | 全局状态（token、用户信息、偏好） |

## 2. 目录约定

```
frontend/playground/src/
├── api/            每个后端模块一个文件（biz.ts / calendar.ts / ppt.ts …）
├── components/     跨页面复用：crud-page、attachment-field
├── router/routes/modules/  路由（按业务拆文件）
├── store/          Pinia
└── views/          页面，目录名 ≈ 路由名
    ├── work/      日历 / 日常记录 / 台账 / 问题 / 学习
    ├── project/   项目信息 / 看板 / Bug
    ├── report/    AI 报告 / PPT / 提示词
    ├── custom/    自定义大屏 / 报表
    └── learn/     学习中心
```

## 3. 加一个页面要做三件事

1. `views/xxx/index.vue` 写页面
2. `router/routes/modules/xxx.ts` 加一条路由（`component: () => import('#/views/xxx/index.vue')`）
3. 需要接口时在 `api/xxx.ts` 发包

路由示例：

```ts
{
  path: '/learn/overview',
  name: 'LearnOverview',
  meta: { icon: 'lucide:layers', title: '本项目概览' },
  component: () => import('#/views/learn/overview/index.vue'),
}
```

## 4. 请求封装

`src/api/request.ts` 里导出的 `requestClient` 已经做了：

- 自动加 `Authorization: Bearer <accessToken>`
- 统一解包 `{code, data, message}`，`code !== 0` 时抛错（页面里 `try/catch` 即可）
- 401 时清 token 并跳登录

```ts
const res = await requestClient.get('/biz/options');
const items = await requestClient.get('/biz/dailies', { params: { page: 1, pageSize: 50 } });
```

**注意**：上传文件（multipart）不能用 `requestClient`，它会把 `FormData` 当 JSON 序列化 → 后端 422。
项目里统一用裸 `fetch` + 手动塞 token（见 `api/ppt.ts` 的 `upload`）。

## 5. 常用组件职责

| 组件 | 说明 |
|---|---|
| `components/crud-page` | 基于 Univer 的「Excel 风格」增删改查，被日常记录/台账/问题/学习共用 |
| `components/attachment-field` | 图片 / PDF 附件上传与缩略图 |
| `el-table / el-dialog / el-form` | 常规列表与表单 |

## 6. 打包部署

```bash
cd frontend/playground
node ../node_modules/vite/bin/vite.js build --mode production
tar -czf dist.tgz -C dist .
# 传到服务器解压覆盖 /opt/self-controlled/frontend-dist
```

nginx 只挂静态目录，所以**前端换版不需要重启任何容器**（刷新页面即可）。
""",
    ),
    # ------------------------------------------------------------------ 3
    dict(
        category="后端",
        level="进阶",
        title="后端：FastAPI + SQLAlchemy 2 的分层",
        tags="fastapi,sqlalchemy,pydantic,jwt,权限",
        summary="从 main.py 注册路由讲到依赖注入、权限码、统一响应格式。",
        content="""# 后端：FastAPI + SQLAlchemy 2

## 1. 技术栈

| 库 | 作用 |
|---|---|
| FastAPI | HTTP 框架（自动 OpenAPI 文档 `/docs`） |
| SQLAlchemy 2.0 | ORM，声明式模型 |
| psycopg 3 | PostgreSQL 驱动 |
| Pydantic | 请求/响应校验 |
| APScheduler | 定时任务（自动化填报） |
| httpx | 调大模型（超时/重试可控） |
| python-pptx | 生成 PPT |
| pypdf / openpyxl | 解析 PDF / Excel |
| LibreOffice | pptx→PDF→图片（PPT 预览） |

## 2. 目录结构

```
backend/app/
├── main.py          创建 app、注册所有 router、启动调度器
├── core/
│   ├── config.py    配置（环境变量）
│   ├── database.py  引擎、SessionLocal、Base
│   ├── deps.py      get_db / get_current_user / require_perm
│   └── perms.py     权限码树（PERMISSION_TREE）
├── models/          SQLAlchemy 模型：user.py / biz.py / ai.py
├── api/v1/          路由：auth / biz / calendar / bug / report / ppt /
│                    screen / dataset / connmeta / prompt / automation …
└── utils/response.py  success_response / fail_response
```

## 3. 统一响应

```python
success_response(data=None, message="操作成功")   # {"code":0,"data":…,"message":"…"}
fail_response(message="…", code=4000)            # {"code":4000,"data":null,"message":"…"}
```

前端 `requestClient` 只认 `code === 0` 为成功。

## 4. 鉴权与权限

```python
@router.post("/biz/dailies", dependencies=[Depends(require_perm("work.daily.create"))])
async def create_daily(body: dict, db=Depends(get_db), current_user=Depends(get_current_user)):
    ...
```

- `get_current_user` 解 JWT → 查 `sys_user` → 返回用户对象
- `require_perm("xxx")` 查该用户角色下的权限码（`sys_permission_code` + `sys_user_role_permission`）
- 权限码在 `core/perms.py` 的 `PERMISSION_TREE` 里声明，形如 `report.prompt.update`

**踩坑**：新增权限码必须同时加进 `PERMISSION_TREE`，否则 admin 也拿不到 → 403「无权限：xxx」。

## 5. 通用 CRUD（少写重复代码）

`api/v1/biz.py` 里有一层「表名 → 模型」的通用实现：

```python
@router.get("/biz/{module}")
async def list_items(module: str, page: int = 1, pageSize: int = 50, ...):
    model = MODELS[module]      # module 即表名后段：dailies / ledgers / learns …
    ...
```

前端因此可以只写一句 `bizApi.list('biz', 'learns', {...})` 就完成查询。

## 6. 长任务（AI 报告 / PPT 生成）

不做流式，用「任务 + 步骤」模型：

1. `POST /api/v1/report/task/start` → 立刻返回 `taskId`
2. 后台线程跑，每步 `_step(tid, "调模型", "ok", 文本)`
3. 前端每 800ms `GET /api/v1/report/task/{tid}` 拉步骤，渲染时间线

> 因为任务存在进程内字典 `AI_TASKS`，后端只能 `--workers 1`（多进程会查不到任务）。

## 7. 常见问题

| 现象 | 原因 |
|---|---|
| 改代码重启容器不生效 | 代码打进镜像，必须 `docker compose build backend` |
| 500 且日志 `column must appear in GROUP BY` | `func.to_char()` 与 `group_by` 生成两个占位符，改用 `func.date_trunc` |
| 事务 aborted 后续全 500 | 某次查询异常后没 `db.rollback()` |
""",
    ),
    # ------------------------------------------------------------------ 4
    dict(
        category="后端",
        level="进阶",
        title="数据库：47 张表怎么分工",
        tags="postgresql,建模,索引,json",
        summary="按系统/AI/业务三类梳理表结构，重点是 biz_* 这批事实表。",
        content="""# 数据库：47 张表的分工

PostgreSQL 16，库名 `self_controlled`，全部在 `public` schema。

## 1. 系统表（sys_*，12 张）

| 表 | 说明 |
|---|---|
| `sys_user` | 用户（username / password_hash / real_name / dept_id / role_id） |
| `sys_role` / `sys_user_role_permission` | 角色与权限关联 |
| `sys_permission_code` | 权限码字典（`report.ai.view` 这种） |
| `sys_menu` | 左侧菜单树（含自定义报表发布出来的菜单） |
| `sys_department` | 部门 |
| `sys_dict` / `sys_dict_item` | 通用字典 |
| `sys_message` | 站内消息 |
| `sys_timezone` | 时区 |

## 2. AI 相关（ai_*，7 张）

| 表 | 说明 |
|---|---|
| `ai_provider` | 服务商（火山 / 本地 Qwen / DeepSeek），含 base_url、model、启用状态 |
| `ai_api_key` | 用户的 key（加密存） |
| `ai_config` | 全局 AI 配置 |
| `ai_conversation` / `ai_message` | 会话与消息（AI 助手页） |
| `ai_usage` / `ai_key_audit` | 用量与调用审计 |

## 3. 业务事实表（biz_*，22 张）

### 核心四张

| 表 | 一行代表 | 关键列 |
|---|---|---|
| `biz_daily` | 某天某项目干了多久 | `work_date / project / actual_hours / rest_hours / rest_type / content / attachments(JSON)` |
| `biz_ledger` | 一条待办/缺失功能 | `record_date / project / title / category / priority / status / source / detail` |
| `biz_project` | 一个项目 | `name / status / owner / dept / owner_ids(JSON) / dept_ids(JSON) / sort_order / start_date / end_date` |
| `biz_project_info` | 项目的扩展档案 | `svn_url / git_url / env_url / db_info / accounts / sort_order` |

### 计划与问题

`biz_plan`（计划）、`biz_issue`（问题记录）、`biz_bug`（Bug 单，含 severity/priority/assignee）、`biz_maintain`（维护记录）、`biz_learn`（学习资料 / 学习中心文档）、`biz_study`、`biz_mindmap`。

### 日历与假期

| 表 | 说明 |
|---|---|
| `biz_calendar_event` | 自定义日程（提醒、会议） |
| `biz_rest_day` | 特殊休息日：法定节假日 / 补班（`rest_type`、`hours`） |
| `biz_leave_quota` | 假期额度：`username / year / annual_hours / welfare_hours / comp_hours` |

### 报告与展示

| 表 | 说明 |
|---|---|
| `biz_ppt_template` | PPT 模板（`file_url` + `slides_json` 结构） |
| `biz_ppt_doc` | 生成的 PPT 文档（`slides` 是 PPTist 数组） |
| `biz_prompt` | 5 类报告提示词（周报/月报/年终/述职/企微） |
| `biz_screen` | 自定义大屏（`layout_json` 存组件布局） |
| `biz_conn` | 数据连接（SmartBI 风格：host/port/db/账号） |
| `biz_auto_job` / `biz_auto_log` | 自动化任务与执行日志 |
| `biz_proj_link` | 项目相关链接 |

## 4. 几个建模约定

1. **休息行不算项目**：`rest_hours > 0 且 content 为空` 的记录，`project/work_type/difficulty/urgency` 必须为 NULL，否则统计口径会串。8 小时 = 1 天。
2. **多选字段存 JSON 字符串**：`owner_ids` / `dept_ids` / `attachments` 都是 TEXT 里存 JSON 数组，读取时 `json.loads` 还原，展示用的 `owner` / `dept` 名称串由 `_sync_project_names()` 回写。
3. **排序字段**：`biz_project.sort_order`（0 或 NULL 排最后），所有项目下拉统一按它排。
4. **软状态而非删除**：项目有 `已废弃` 状态，仍保留在库里，只是下拉里隐藏。

## 5. 常用 SQL

```sql
-- 本月各项目工时
select project, sum(actual_hours) h
from biz_daily
where extract(year from work_date)=2026 and extract(month from work_date)=12
  and coalesce(rest_hours,0)=0
group by project order by h desc;

-- 待处理台账（未解决在前）
select id, record_date, title, status from biz_ledger
order by (status in ('已解决','已完成','关闭')) asc, record_date asc;

-- 备份
pg_dump -U admin self_controlled | gzip > self-$(date +%F).dump.gz
```
""",
    ),
    # ------------------------------------------------------------------ 5
    dict(
        category="前端",
        level="高级",
        title="关键代码①：crud-page 与 Univer 富文本保存",
        tags="univer,富文本,事件,save",
        summary="这个组件踩了 10 多个坑才稳定：富文本单元格、编辑期回写、整行提交、ID 隐藏列。",
        content="""# 关键代码①：crud-page 与 Univer 富文本保存

文件：`frontend/playground/src/components/crud-page/index.vue`

日常记录、工作台账、问题记录、学习记录四个页面共用它，本质是「Excel 表格 + 直接改库」。

## 1. 结构

```
Univer 表格
 ├─ 第 0 列：隐藏的 ID（删除/更新靠它定位记录）
 ├─ 第 1..n 列：业务字段（日期/项目/工时/…）
 ├─ 双击「长文本列」→ 弹窗编辑（title/detail/content）
 └─ 双击「附件列」→ 附件上传弹窗
```

## 2. 三个必须知道的 Univer 坑

### 坑 1：编辑过的单元格会变成「富文本」

用户按 F2 或双击编辑后，单元格不再是 `{v: '文字'}`，而是：

```json
{ "v": null, "t": 1,
  "s": { "id": "INTERNAL_EDITOR_DOCS_NORMAL",
         "body": { "dataStream": "真正的文字" } } }
```

`getValues()` 读到的是空字符串 → 保存时提交空标题 → 后端报「事项不能为空」。

**解法**：统一用 `cellTextOf()` 取值

```ts
const cellTextOf = (cell: any): string => {
  const c = cell ?? {};
  const raw =
    c?.p?.body?.dataStream ?? c?.s?.body?.dataStream ?? c?.v ?? c?.body?.dataStream ?? '';
  return String(raw).replace(/\\r?\\n$/, '');
};
```

### 坑 2：编辑期间不能回写表格

保存后如果立刻「把值写回单元格模型」，会打断用户正在用的编辑器。所以：

```ts
if (editingOpen) return;           // applyCellColors / flushDirtyCells / scheduleRestyle 开头
```

并且用一个时间窗跳过刚保存的行：

```ts
const justSaved = new Map<number, number>();   // id -> 时间戳
if (Date.now() - (justSaved.get(id) || 0) < 2500) continue;
```

### 坑 3：值变化事件的参数是「嵌套结构」

`SheetValueChanged` 的 `payload.params.cellValue` 形如 `{row: {col: {v: …}}}`，不是 `{row, column, value}`。

```ts
const cv = outer?.payload?.params?.cellValue;
Object.entries(cv || {}).forEach(([r, cols]) =>
  Object.entries(cols || {}).forEach(([c, cell]: any) =>
    put(Number(r), Number(c), cellTextOf(cell))));
```

## 3. 保存策略：编辑结束 → 整行 PUT

```ts
// 1) 记录开始编辑的行
SheetEditStarted → editingRow = params.row

// 2) 编辑结束（回车/失焦）→ 立刻保存
SheetEditEnded → saveRowNow(editingRow)

// 3) 整行提交（不做「只发改动字段」的差异比对）
const body = {}; fields.forEach(f => body[f.key] = readCell(row, f));
await bizApi.update(module, name, id, body);

// 4) Ctrl+S 也能立即保存
window.addEventListener('keydown', onCtrlS, true);
```

**为什么不做差异比对**：早期版本用「和上次快照对比」，一旦快照更新时机错了就会静默不提交，用户看到「已保存」但库里没变。整行提交最笨但最稳。

## 4. 其他细节

| 细节 | 做法 |
|---|---|
| 必填校验 | 前端空值提示「xxx 不能为空，已忽略这次修改」，后端也校验（返回 `code:4003`）|
| 行内下拉 | Univer 数据校验 + 自定义模板，选项来自 `/biz/options` |
| 已解决整行标绿 | `applyCellColors()` 里判断状态，`setValue({s:{bg:{rgb:'#E8F8EE'}}})` |
| 自动排序 | 保存后 1.2s `load()` 重排（未解决在前，已解决在后）|
| 删除 | 靠隐藏 ID 列 → `bizApi.remove()` |

## 5. 调试技巧

URL 带 `?griddebug` 会打开右下角红色面板，显示最近 30 条内部日志（`saveRowNow row/id`、`ok id/keys`、`rich r/c/v`）。
线上排查「改了没保存」这类问题非常有用。
""",
    ),
    # ------------------------------------------------------------------ 6
    dict(
        category="AI",
        level="高级",
        title="关键代码②：AI 调用链与多服务商兜底",
        tags="llm,httpx,火山,doubao,提示词",
        summary="为什么要手动拼 payload、thinking 开关、超时，以及报告任务是怎么一步步跑完的。",
        content="""# 关键代码②：AI 调用链与多服务商兜底

文件：`backend/app/api/v1/report.py`、`ai_task.py`

## 1. 服务商抽象

`ai_provider` 表里存了多家：

| 名称 | base_url | 备注 |
|---|---|---|
| 火山引擎 Doubao | `https://ark.cn-beijing.volces.com/api/v3` | OpenAI 兼容协议 |
| 本地 Qwen | `http://ai.liushihao.top/v1` | 自建网关 |

调用时按「用户指定 → 默认 → 依次兜底」的顺序试。

## 2. 三个真实坑

### 坑 1：`/api/coding` 不是 OpenAI 协议

火山那个 `ANTHROPIC_BASE_URL=https://ark.cn-beijing.volces.com/api/coding` 是 **Anthropic 协议**入口，用 OpenAI 的 `/chat/completions` 打会 404。

正确地址是 `https://ark.cn-beijing.volces.com/api/v3`，接口 `/chat/completions`。

### 坑 2：豆包默认开「深度思考」，一次要 2–4 分钟

```python
payload["thinking"] = {"type": "disabled"}   # 默认关掉
```

需要思考时前端勾选，传 `enable`，并把耗时步骤展示成「模型思考」可展开节点。
实测：关思考 8 秒出 1469 字；开思考 2 分 38 秒。

### 坑 3：模型名不能乱套

早期实现把「用户指定的模型名」套到所有兜底服务商上 → 一路 400/404。
现在只有当服务商就是用户指定的那家时才用指定模型名，其余用各自的默认模型。

## 3. 报告任务模型

```
POST /report/task/start  → {taskId}
   ├─ 线程: 取数据 → 组织提示词 → 调模型 → 渲染 → _finish
   └─ 每步 _step(tid, name, status, detail)
GET  /report/task/{tid}  → {status, steps[], result, thinking}
```

前端 800ms 轮询，步骤可展开看思考内容；完成后自动切到「报告预览」标签，可编辑 Markdown 再保存成 PPT。

## 4. 提示词管理

- 5 类：周报 / 月报 / 年终总结 / 述职报告 / 企微周报
- 存在 `biz_prompt` 表，页面 `/report/prompt` 可编辑、可恢复默认
- 代码里 `get_prompt_text(db, kind) or DEFAULT_PROMPTS[kind]` 兜底

## 5. 图表与 PPT 生成

```python
from pptx.chart.data import CategoryChartData
chart_data = CategoryChartData()
chart_data.categories = [r.name for r in rows]
chart_data.add_series("工时", [r.hours for r in rows])
slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, w, h, chart_data)
```

- 数据来自 `dataset.py` 的 7 个内置数据集（按项目/按月/台账/计划…）
- 生成后用 LibreOffice 转成逐页图片，列表里可预览

## 6. 成本与稳定性

- 连接超时 8s，整体 120s；失败自动换下一家
- 单次 `max_tokens` 2000（重试 4200）
- 所有调用写 `ai_usage`，页面可查用量
""",
    ),
    # ------------------------------------------------------------------ 7
    dict(
        category="大数据",
        level="高级",
        title="关键代码③：自定义大屏与报表的取数逻辑",
        tags="sql,透视表,参数化,echarts",
        summary="外部数据源怎么连、SQL 参数怎么防注入、透视表在前端怎么算。",
        content="""# 关键代码③：自定义大屏与报表

文件：`backend/app/api/v1/connmeta.py`、`screen.py`；`frontend/src/views/custom/{screen,report}`

## 1. 数据连接（SmartBI 风格）

`biz_conn` 存连接信息（host/port/db/user/password/driver）。后端用 SQLAlchemy 动态建引擎：

```python
eng = create_engine(f"postgresql+psycopg://{u}:{p}@{h}:{port}/{db}", pool_pre_ping=True)
```

- 列表接口带回表注释 `obj_description(oid)`、字段注释（335 条已有注释）
- `/custom/conns/{cid}/distinct?table=&column=` 给筛选项取候选值

## 2. SQL 安全

- 表名/列名必须匹配 `^[A-Za-z_][A-Za-z0-9_]*$` 才拼进 SQL
- 参数占位用 `{{param}}` 模板，取数时：

```python
sql = sql.replace("{{" + k + "}}", str(v))   # 值做类型校验后再替换
```

- 禁止 DML：正则拦 `insert|update|delete|drop|alter|truncate`

## 3. 透视表算法（前端）

`frontend/src/views/custom/report/editor.vue`

```
bucket = { rows: [字段], cols: [字段], values: [{field, agg}] }
遍历原始行 →
  rowKey = rows.map(取值).join(' / ')
  colKey = cols.map(取值).join(' / ')
  cells[rowKey][colKey][valueIndex] += 数值
```

- 支持多度量（`activeValue` 切换显示）
- 占比：`值 / 总计`
- 图表视图：纯 CSS 条形（前 15 名），不引第三方图库
- 导出 CSV：加 BOM + CRLF，Excel 打开不乱码

## 4. 大屏渲染

`frontend/src/views/custom/screen/editor.vue`（1000+ 行）

| 能力 | 实现 |
|---|---|
| 26 种组件 | KPI / 柱 / 折线 / 饼 / 漏斗 / 热力 / 树图 / 表格 / 图片 / 文本 / 筛选器 … |
| 拖拽缩放 | 绝对定位 + 8 个手柄 + 吸附对齐线 |
| 撤销重做 | `history/future` 数组存快照，`Ctrl+Z / Ctrl+Y` |
| 图层 | 侧栏列表，可显隐、锁定、上移下移 |
| 主题 | 5 套预设，一键换背景/配色 |
| 筛选器联动 | 组件里配 `param`，预览时 `preview(id, {params})` |

## 5. 预览接口

```python
POST /api/v1/custom/screens/{id}/preview
body: {"params": {"dept": "技术部"}}
→ {"data": {"kpi": 682, "bar": [...], "table": [...]}}
```

## 6. 值得记住的两条

1. **聚合口径要写死在一个地方**（如「休息行不算工时」），否则大屏、报表、分析页三个地方各算一遍必然不一致。
2. **前端算透视、后端只给明细**：几十万行以内够用，且筛选/换维度不用来回请求。
""",
    ),
    # ------------------------------------------------------------------ 8
    dict(
        category="后端",
        level="进阶",
        title="部署与运维：Docker Compose + nginx",
        tags="docker,nginx,备份,部署",
        summary="三个容器怎么起、前端怎么发、后端为什么要 build、备份在哪。",
        content="""# 部署与运维

## 1. 三个容器

| 容器 | 镜像 | 作用 |
|---|---|---|
| `self_postgres` | postgres:16 | 数据库，数据卷持久化 |
| `self_backend` | 本地 build | FastAPI（代码在镜像里，**不是挂载**） |
| `self_frontend` | nginx | 静态站点 + 反代 `/api/`、`/uploads/` |

## 2. 发布一套改动

```bash
# 后端
cd /opt/self-controlled
sudo docker compose -f docker-compose.server.yml build backend
sudo docker compose -f docker-compose.server.yml up -d backend

# 前端（本地构建后上传 dist）
node node_modules/vite/bin/vite.js build --mode production
tar -czf dist.tgz -C dist .
# 上传后在服务器：
sudo cp -r /tmp/dist/. /opt/self-controlled/frontend-dist/
```

**注意**：`/opt/self-controlled/frontend-dist` 是 nginx 的 bind-mount，
`rm -rf` 它会让站点直接 403、容器报错，只能覆盖。

## 3. nginx 关键配置

```nginx
location / {
    root /usr/share/nginx/html;      # 指向 frontend-dist
    try_files $uri $uri/ /index.html; # 前端 history 路由
}
location /api/ {
    rewrite ^/api/(?!v1/)(.*)$ /api/v1/$1 break;   # 兼容不带 v1 的调用
    proxy_pass http://backend:8000;
}
location /uploads/ {
    proxy_pass http://backend:8000/uploads/;
}
```

## 4. 备份

- 每天 03:00 自动 `pg_dump` 到 `/opt/self-controlled/backup/self-YYYY-MM-DD.dump.gz`（约 100KB）
- 格式是 **PGDMP 自定义格式**，不能 `zcat | grep`；恢复用 `pg_restore`

```bash
pg_restore -U admin -d self_controlled --clean --if-exists self-2026-12-01.dump.gz
```

## 5. 排查入口

```bash
docker logs -f self_backend          # 后端（SQL 全量打印，INFO 级）
docker exec -it self_postgres psql -U admin -d self_controlled
curl -s localhost:8000/api/v1/health
```

## 6. 环境变量（docker-compose）

| 变量 | 说明 |
|---|---|
| `POSTGRES_PASSWORD` | 必填，否则 compose 直接报错 |
| `JWT_SECRET` | 必填 |
| `UPLOAD_DIR` | 默认 `/app/uploads`（挂卷） |
| `ALLOW_RESET_ADMIN` | 是否允许 `/reset-admin-password` |

## 7. 上线检查清单

1. 后端 `build` 有输出 `Image self-backend:1.0 Built`
2. `docker ps` 三个容器都是 `Up`
3. 首页能打开、登录成功
4. 抽 3 个页面看有没有 console 报错
5. 数据条数与发布前一致（`select count(*) from biz_daily`）
""",
    ),
    # ------------------------------------------------------------------ 9
    dict(
        category="项目",
        level="高级",
        title="踩坑记录：这个项目真实踩过的 10 个坑",
        tags="踩坑,vue,univer,sqlalchemy,nginx",
        summary="每一个都上过线、都让用户看见过报错，记下来避免重复踩。",
        content="""# 踩坑记录：10 个真实事故

## 1. Vue 单文件组件必须是「单根节点」

给页面加 `<el-dialog>` 时写在了根 `<div>` 外面 → 组件变成多根 Fragment →
Vben 的 `<Transition>/<KeepAlive>` 卸载时报错，**整个站点白屏**（URL 正常、控制台无错）。

> 同一类事故踩了两次：登录页被压成 253px 宽、进过表格页后全站白屏。
> 规则：**SFC 模板最外层只能有一个元素**，弹窗放里面。

## 2. Univer 富文本单元格

见「crud-page」那篇：编辑过的格 `v` 为空，正文在 `s.body.dataStream`。

## 3. `hideColumn` 会抛异常并打断后续代码

`sheet.hideColumn(0)` 在 Univer 1.5 会抛 `e.getRange is not a function`，
写在 `onMounted` 前面会让后面的事件监听全都没绑上（表现为「表格完全改不了」）。
→ 移到监听器绑定之后，并 try/catch。

## 4. 后端代码在镜像里，不是挂载

改完 `.py` 只 `docker restart` 不生效，必须 `docker compose build backend && up -d backend`。

## 5. `rm -rf` nginx 的 bind-mount 目录 = 站点 403

`/opt/self-controlled/frontend-dist` 只能 `cp -r` 覆盖。

## 6. SQLAlchemy `func.to_char` + GROUP BY 报错

```python
func.to_char(BizDaily.work_date, "YYYY-MM")   # 生成两个占位符
```
报 `column "biz_daily.work_date" must appear in the GROUP BY clause`。
→ 改用 `func.date_trunc(text("'month'"), BizDaily.work_date)`。

## 7. 事务 aborted 后所有查询全挂

一次查询异常（如上面的 GROUP BY）会让 PostgreSQL 事务进入 aborted 状态，
后面所有 SQL 都报 `InFailedSqlTransaction`。
→ 在可能失败的 `try` 里加 `db.rollback()`。

## 8. 表单发「小时」后端存「天」

假期设置：前端表单用 `*_days`，保存时却发 `*_hours` 且取不到值 →
`Number(undefined) || 0` → 三项全变 0。用户看到的是「保存无效」。
→ 前后端字段名必须一一对齐，改一半最容易出这种问题。

## 9. 上传文件走统一请求封装 → 422

`requestClient` 会把 `FormData` 当 JSON 序列化，后端收到 `field required`。
→ multipart 用裸 `fetch` + 手动 `Authorization`。

## 10. 每次后端启动都跑 init 脚本会清库

`init_database.py` 里的 DDL 开头是 `DROP TABLE ... CASCADE`。
如果启动命令里带 `python init_database.py &&`，**每次重启都会清空业务表**。
→ 现已改成独立 `init` profile + 「有数据就跳过」的闸门。

## 附：安全三件事

1. 公开注册接口不能允许传 `role=admin`（曾经可以提权）
2. 仓库里不能出现真实域名/口令/API key（已整体脱敏并重写历史）
3. 反向代理只放行明确的 `/api/xxx` 前缀，别用通配
""",
    ),
]


# 这 9 篇全部归到「项目」分类：它们讲的都是本项目的技术、知识与关键代码，
# 具体属于前端/后端/AI 之类写在 tags 里，避免在学习资料页被拆散到各处。
for _d in DOCS:
    _d["category"] = "项目"


def main():
    tok = req("POST", "/v1/auth/login", USER)["data"]["accessToken"]
    existing = req("GET", "/v1/biz/learns?page=1&pageSize=1000", token=tok)
    titles = {d.get("title"): d.get("id") for d in (existing.get("items") or [])}
    created = updated = skipped = 0
    for d in DOCS:
        if d["title"] in titles:
            if not FORCE:
                skipped += 1
                continue
            req("PUT", f"/v1/biz/learns/{titles[d['title']]}", d, token=tok)
            updated += 1
        else:
            req("POST", "/v1/biz/learns", d, token=tok)
            created += 1
    print(json.dumps({"created": created, "updated": updated, "skipped": skipped}, ensure_ascii=False))


if __name__ == "__main__":
    main()
