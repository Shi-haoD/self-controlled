# 业务接口文档

统一前缀：`/api/v1`，响应体 `{ code, data, message }`，全部需要登录。
前端调用时写 `/api/biz/...`，由 nginx 重写为 `/api/v1/biz/...`。

## 一、通用 CRUD

业务实体与系统实体共用一套实现，只是前缀不同。

### 1.1 列表

```
GET /api/v1/{prefix}/{entity}
```

| 参数 | 说明 |
|---|---|
| page / pageSize | 分页，pageSize 最大 200 |
| keyword | 关键字，在实体预设的检索列上 LIKE |
| 任意列名 | 精确过滤，如 `status=进行中`、`year=2026` |
| dateFrom / dateTo | 日期区间，作用于该实体的主日期列 |
| orderBy / orderDir | 排序字段与方向 |

响应：

```json
{ "code": 0, "data": { "total": 2, "page": 1, "pageSize": 10, "items": [ … ] } }
```

### 1.2 详情 / 新增 / 修改 / 删除

```
GET    /api/v1/{prefix}/{entity}/{id}
POST   /api/v1/{prefix}/{entity}
PUT    /api/v1/{prefix}/{entity}/{id}
DELETE /api/v1/{prefix}/{entity}/{id}
```

`POST/PUT` 的 body 直接是字段对象，未识别的字段会被忽略，空字符串按 NULL 处理。

### 1.3 实体清单

`prefix=biz`：

| entity | 含义 | 主日期列 | 检索列 |
|---|---|---|---|
| daily | 日常记录 | work_date | content, project, work_type |
| maintains | 维护项目 | — | name, remark, online_url |
| projects | 项目 | start_date | name, code, owner, tags |
| plans | 年度计划 | — | title, goal, remark |
| issues | 问题/Bug | found_date | title, project, root_cause |
| studies | 学习记录 | study_date | title, category, remark |

`prefix=admin`：

| entity | 含义 |
|---|---|
| users | 用户 |
| roles | 角色 |
| menus | 菜单 |
| depts | 部门 |

### 1.4 特殊行为

- `daily`：新增时自动补 `user_id/user_name`，并计算 `diff_hours = actual_hours - plan_hours`
- `users`：`password` 只写不读，bcrypt 加密；不填默认 `123456`
- `daily`/`studies`：非 `admin` 用户只能看到自己的数据

### 1.5 示例

```bash
TOKEN=$(curl -s -X POST http://self.example.com/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"<ADMIN_PASSWORD>"}' | grep -o '"accessToken":"[^"]*"' | cut -d'"' -f4)

# 新增一条日常记录
curl -s -X POST http://self.example.com/api/biz/daily \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"work_date":"2026-11-17","project":"知识中心中文版","content":"联调","plan_hours":8,"actual_hours":6.5,"work_type":"新增需求"}'

# 查询该人的 11 月记录
curl -s "http://self.example.com/api/biz/daily?dateFrom=2026-11-01&dateTo=2026-11-30&project=知识中心中文版" \
  -H "Authorization: Bearer $TOKEN"
```

## 二、下拉选项聚合

```
GET /api/v1/biz/options
```

返回所有下拉候选，字典优先、缺省回落内置值：

```json
{
  "projects": ["知识中心中文版", "综合版(2024重构)"],
  "workTypes": ["维护任务", "新增需求", "bug修复"],
  "difficulties": ["简单", "一般", "困难", "从零开始"],
  "urgencies": ["低", "中", "高"],
  "planCategories": ["学习计划", "工作计划", "个人计划"],
  "planResults": ["未开始", "进行中", "完成", "放弃"],
  "issueStatus": ["待处理", "处理中", "已解决", "已关闭", "重复"],
  "issueSeverities": ["致命", "严重", "一般", "轻微"],
  "issueCategories": ["功能", "性能", "界面", "数据", "安全", "其他"],
  "projectStatus": ["规划中", "进行中", "已完成", "暂停"],
  "maintainStatus": ["维护中", "暂停", "已归档"]
}
```

## 三、项目配置（字典）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/biz/dicts` | 字典类型列表（带 itemCount） |
| POST | `/biz/dicts` | 新增 `{name, code, remark}` |
| DELETE | `/biz/dicts/{id}` | 删除字典及其选项 |
| GET | `/biz/dicts/{code}/items` | 某字典的选项 |
| POST | `/biz/dict-items` | 新增 `{dict_code, label, value, sort}` |
| PUT | `/biz/dict-items/{id}` | 修改选项 |
| DELETE | `/biz/dict-items/{id}` | 删除选项 |

字典编码约定：`work_type`、`difficulty`、`urgency`、`plan_category`、`plan_result`、`issue_status`、`issue_severity`、`issue_category`、`project_status`、`maintain_status`。

## 四、统计

### 4.1 工作统计

```
GET /api/v1/biz/stats/work?date_from=&date_to=&group_by=project
```

`group_by` 可选：`project` / `workType` / `user` / `difficulty` / `urgency`。

```json
{
  "code": 0,
  "data": {
    "total": { "records": 2, "planHours": 12, "actualHours": 11.5, "restHours": 1,
               "diffHours": -0.5, "avgPerRecord": 5.75 },
    "groups": [{ "name": "知识中心中文版", "plan": 8, "actual": 6.5, "count": 1 }],
    "byDay": [{ "day": "2026-11-16", "hours": 5 }],
    "byMonth": [{ "month": "2026-11", "hours": 11.5 }]
  }
}
```

### 4.2 全局看板

```
GET /api/v1/biz/stats/overview
```

返回 `projects / projectsActive / maintains / issuesOpen / issuesTotal / plansThisYear / plansDone / studyHours / monthHours / dailyRecords / users`。

### 4.3 年度计划统计

```
GET /api/v1/biz/stats/plan?year=2026
```

返回完成率、按月、按类别、按结果分布。

## 五、系统管理扩展

```
GET /api/v1/admin/menus/tree           # 菜单树
POST /api/v1/admin/users/{id}/password # 重置密码 {password}
```

## 六、错误码

| code | 含义 |
|---|---|
| 0 | 成功 |
| 4000 | 参数缺失 |
| 4001 | 唯一约束冲突 / 保存失败 |
| 4004 | 资源不存在或未知实体 |
| 5000 | 服务端未捕获异常 |
