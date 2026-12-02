# 文档目录

本目录记录「工时与项目协同管理系统」的功能设计与实现细节。

**初次接手或要复核 AI 生成代码，请先读 [project-guide.md](./project-guide.md)**：项目架构、阅读顺序、学习路线、风险清单与证据索引都在里面。其余文档按需查阅，注意部分文档已与当前代码漂移。

| 文档 | 内容 |
|---|---|
| [project-guide.md](./project-guide.md) | **项目导览与代码复核指南（先读）**：架构、主线链路、学习路线、43 项复核清单、P0/P1/P2 问题与证据 |
| [data-import.md](./data-import.md) | 从 工作记录.xlsx 导入历史数据：字段映射、条数、重跑方式 |
| [report-module.md](./report-module.md) | 汇报中心：ECharts 看板、思维导图、AI 报告、PDF/CSV 导出 |
| [report-export.md](./report-export.md) | 报告导出 Word/PDF/PPT、三个模板、接口与实现 |
| [permission.md](./permission.md) | 权限体系：按钮级控制、角色授权、双端校验 |
| [work-module.md](./work-module.md) | 工作记录模块：8 个业务页面与 Excel 的对应关系 |
| [system-module.md](./system-module.md) | 系统管理：用户 / 角色 / 菜单 / 部门 |
| [biz-api.md](./biz-api.md) | 业务接口文档（通用 CRUD、字典、统计） |
| [biz-database.md](./biz-database.md) | 业务表结构 |
| [ai-module.md](./ai-module.md) | AI 助手模块：页面结构、交互、数据流 |
| [ai-api.md](./ai-api.md) | AI 相关后端接口文档（含 curl 示例） |
| [ai-database.md](./ai-database.md) | AI 模块数据库表结构 |
| [deployment.md](./deployment.md) | 部署与运维（Docker、nginx、frp） |

## 变更记录

### 2026-11 · 表格换 Univer + 白板/PPT 子应用

- 表格组件换成 **Univer 1.5.2**（Apache-2.0，Luckysheet 团队新版）：公式栏、工具栏、冻结表头、列宽拖拽、区域选择、撤销重做
  - 保存策略：`SheetValueChanged` 事件 → 读回整表 → 与内存数据 diff → 只提交变化字段（粘贴/撤销也能覆盖）
  - 踩坑：vben 的 `worker.format` 是 iife，Univer worker 需 es 格式 → 不启用 worker（`workerURL: ''`）
- 子应用：`/drawnix/`（思维画板）+ `/ppt/`（PPTist 编辑器），nginx 增加 `^~ /ppt/`、`^~ /drawnix/` 独立单页回退
- 报告新增 Word/PDF/PPT 导出（服务端 python-docx / reportlab / python-pptx）


### 2026-11 · 表格换 vxe-table + 模型下拉 + 报告导出

- 表格改用 **vxe-table**（经 vben `useVbenVxeGrid` 封装）：列宽拖拽、单元格编辑、右键菜单、虚拟滚动、不分页
- 筛选与按钮全部改成 **Element Plus**（`el-form` 带 label、`el-select`、`el-date-picker`）
- AI 对话模型选择改成一个分组下拉：自动读取各服务商 `/v1/models`（火山 30 个、DeepSeek 2 个），5 分钟缓存 + 手动刷新
- 报告支持导出 **Word / PDF / PPT**，三个模板，见 [report-export.md](./report-export.md)
- 项目列表与维护项目合并（48 个项目），移除「维护项目」菜单
- 日常记录导入补日期向下填充（合并单元格）


### 2026-11 · 导入 Excel 历史数据

- 新增 `scripts/xlsx_clean.py`（清洗 openpyxl 不兼容的 dataValidation 属性）
- 新增 `scripts/import_worklog.py`（解析 10 个 sheet → 生成 SQL）
- 导入结果：日常记录 523、维护项目 36、年度计划 81、问题/Bug 11、学习记录 1
- 列长度修复：`biz_issue.title` / `biz_plan.title` / `biz_daily.content` 改为 TEXT
- 看板「工时达成率」改为只在填了预计工时的记录上计算

### 2026-11 · 默认浅色主题

- `playground/src/preferences.ts` 覆盖 `theme.mode = 'light'`（vben 默认是 dark）
- `main.ts` 加一次性迁移：首次加载清掉历史 `preferences*` 缓存，让浅色生效；之后用户手动切换的主题会被保留
- 右上角仍保留明暗切换按钮

### 2026-11 · AI 对话升级 + 多协议接入

- **后端**：新增 `app/core/ai_client.py`，支持 `openai` 与 `anthropic` 两套协议
  - `ai_provider` 新增 `protocol` 列（已迁移）
  - 对话、流式、连通性测试、AI 报告全部走适配层
- **接入服务商**：本地 Qwen3-8B（openai）、火山引擎 GLM（anthropic）、DeepSeek（openai）
- **前端对话页重做**：头像气泡、Markdown 渲染、代码块、服务商/模型切换、停止生成、重答、复制、会话改名/删除、示例提示、token 与耗时统计
- **AI 管理页**：新增「协议」列与协议下拉

### 2026-11 · 系统管理四页联通

- **后端**：列表补充关联字段（`roleName/deptName/userCount/permCount/parentName/managerName`）
- **新接口**：`/admin/options`、`/admin/depts/tree`、`/admin/roles/{id}/users`、`/admin/depts/{id}/users`
- **前端**
  - 用户管理：角色/部门改为下拉，列表显示名称
  - 角色管理：新增用户数/权限数，「用户 N」弹窗查看该角色成员
  - 部门管理：新增成员数/上级/负责人，「成员 N」弹窗查看成员
  - 菜单管理：上级菜单改为下拉
  - `crud-page` 支持 `optionItems`（id 型下拉）与 `showInForm`（只读列）
- **nginx**：`index.html` 改为 `no-store`，避免发版后还引用旧 hash 的 js

### 2026-11 · 汇报中心（可视化 + AI 成文）

- **菜单调整**：工作记录 / 项目管理（独立一级）/ 汇报中心（新增）
- **后端**：新增 `app/api/v1/report.py`
  - `GET /report/dashboard` 看板数据（12 个月趋势、项目 Top10、类型占比、星期分布、计划完成、问题分布、学习分类、项目进度）
  - `GET /report/mindmap?kind=` 四类思维导图数据
  - `POST /report/generate` AI 写周报/月报/年终/述职，失败自动用数据模板兜底
  - `GET /report/export/{entity}` CSV 导出（带 BOM）
- **前端**
  - `ChartPanel`（封装 `@vben/plugins/echarts`，支持导出 PNG）
  - `MindMap`（CSS 树，可折叠，可打印成 PDF）
  - 数据看板 8 张图 + 6 个 KPI
  - AI 报告页：类型/区间/补充要求 → Markdown 预览 → 打印 PDF / 下载 .md / 复制
  - 各列表页新增「导出 CSV」
- **权限**：新增 `report.board/mindmap/ai` 三个页面权限

### 2026-11 · 按钮级权限

- **后端**
  - 新增 `app/core/perms.py`：53 个权限码的权限树 + `require_perm` 依赖 + 角色权限解析
  - `/api/v1/auth/codes` 改为返回当前角色真实权限码
  - 通用 CRUD、统计、字典、AI、系统管理接口全部加权限校验（403 + `code:4003`）
  - 新增 `GET /admin/permissions/tree`、`GET/PUT /admin/roles/{id}/permissions`
- **前端**
  - 角色管理页新增「授权」弹窗：三级权限树、模块/页面半选、搜索、全选/清空、实时计数
  - `crud-page` 支持 `perm-page`，新增/编辑/删除按钮按权限渲染
  - 无查看权限时列表显示「无权限」占位，不弹错误
- **数据**：admin 角色写入 53 项；新增 `viewer` 只读角色与 `viewer01` 测试账号

### 2026-11 · 业务模块 + 系统管理

- **后端**
  - 新增 `app/models/biz.py`（6 张业务表 + 2 张字典表）
  - 新增 `app/api/v1/biz.py`：一套通用 CRUD 覆盖 10 个实体，外加字典、下拉选项、三组统计接口
  - `app/main.py` 挂载 `/api/v1`，`app/core/database.py` 注册模型以便自动建表
- **前端**（`playground`）
  - 新增通用组件 `components/crud-page`，10 个页面复用
  - 新增「工作记录」菜单：日常记录、维护项目、年度计划、问题/Bug、学习记录、工作统计
  - 新增「项目」菜单：项目列表、项目配置
  - 「系统管理」由 Vben 演示页替换为真实 CRUD，并新增「用户管理」
- **数据库**：`biz_daily / biz_maintain / biz_project / biz_plan / biz_issue / biz_study / sys_dict / sys_dict_item`

### 2026-11 · AI 能力

- 后端新增 `app/models/ai.py`、`app/api/v1/ai.py`，挂载 `/api/v1/ai`
- 前端新增「AI 助手」菜单：AI 对话、配置与测试、AI 管理、AI 控制台（iframe）
- 数据库新增 5 张 `ai_*` 表
- 对接本地 `qwen3-8b`（`http://127.0.0.1:11434/v1/chat/completions`）

## 快速验证

```bash
# 登录
TOKEN=$(curl -s -X POST http://self.example.com/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"<ADMIN_PASSWORD>"}' | grep -o '"accessToken":"[^"]*"' | cut -d'"' -f4)

# 业务数据
curl -s http://self.example.com/api/biz/daily -H "Authorization: Bearer $TOKEN"

# 统计看板
curl -s http://self.example.com/api/biz/stats/overview -H "Authorization: Bearer $TOKEN"

# AI 对话
curl -s -X POST http://self.example.com/api/ai/chat \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"content":"你好"}'
```
