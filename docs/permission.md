# 权限体系（按钮级）

目标：权限控制到**按钮**粒度，同时让管理员好操作——一个角色一张权限树，勾选即生效。

## 1. 设计

- 权限码格式：`模块.页面.动作`，例如 `work.daily.create`
- 角色持有权限码集合，存 `sys_role.permissions`（JSONB 数组）
- 用户通过 `sys_user.role_id` 绑定角色
- 超级管理员（`role_code=admin` 或 `username=admin`）自动拥有全部权限
- 前端与后端**双重校验**：前端隐藏按钮，后端拒绝请求

```
sys_user ──role_id──> sys_role ──permissions(JSONB)──> [work.daily.view, work.daily.create, ...]
```

## 2. 权限清单（53 项）

| 模块 | 页面 | 动作 |
|---|---|---|
| 工作记录 | 日常记录 `work.daily` | 查看 / 新增 / 编辑 / 删除 |
| | 维护项目 `work.maintain` | 查看 / 新增 / 编辑 / 删除 |
| | 年度计划 `work.plan` | 查看 / 新增 / 编辑 / 删除 |
| | 问题/Bug `work.issue` | 查看 / 新增 / 编辑 / 删除 |
| | 学习记录 `work.study` | 查看 / 新增 / 编辑 / 删除 |
| | 工作统计 `work.stats` | 查看 |
| 项目 | 项目列表 `project.list` | 查看 / 新增 / 编辑 / 删除 |
| | 项目配置 `project.config` | 查看 / 配置管理 |
| AI 助手 | AI 对话 `ai.chat` | 查看 |
| | 配置与测试 `ai.settings` | 查看 / 编辑 |
| | AI 管理 `ai.manage` | 查看 / 新增 / 编辑 / 删除 |
| | AI 控制台 `ai.console` | 查看 |
| 系统管理 | 用户管理 `system.user` | 查看 / 新增 / 编辑 / 删除 / 重置密码 |
| | 角色管理 `system.role` | 查看 / 新增 / 编辑 / 删除 / 分配权限 |
| | 菜单管理 `system.menu` | 查看 / 新增 / 编辑 / 删除 |
| | 部门管理 `system.dept` | 查看 / 新增 / 编辑 / 删除 |

清单的唯一来源是后端 `app/core/perms.py` 的 `PERMISSION_TREE`，新增页面时改这里即可。

## 3. 后端校验

### 3.1 通用 CRUD

`app/api/v1/biz.py` 里所有通用接口在入口处调用：

```python
_ensure(db, current_user, f"{ENTITY_PERM[entity]}.create")   # 新增
_ensure(db, current_user, f"{ENTITY_PERM[entity]}.update")   # 修改
_ensure(db, current_user, f"{ENTITY_PERM[entity]}.delete")   # 删除
_ensure(db, current_user, f"{ENTITY_PERM[entity]}.view")     # 列表/详情
```

`ENTITY_PERM` 把实体映射到权限页面码，例如 `daily -> work.daily`。

### 3.2 专用接口

用 FastAPI 依赖注入直接挂在路由上：

```python
@router.get("/biz/stats/work", dependencies=[Depends(require_perm("work.stats.view"))])
@router.put("/admin/roles/{role_id}/permissions",
            dependencies=[Depends(require_perm("system.role.assign"))])
```

### 3.3 无权限时的响应

`HTTPException(403)` 被全局处理器转成业务格式，HTTP 403 + body：

```json
{ "code": 4003, "data": null, "message": "无权限：work.daily.create" }
```

## 4. 前端控制

### 4.1 权限码来源

登录后前端调用 `GET /api/v1/auth/codes`，返回当前角色拥有的全部权限码，存进 Vben 的 `accessStore.accessCodes`。

### 4.2 按钮级

通用组件 `crud-page` 接收 `perm-page`，内部用 `useAccess().hasAccessByCodes()` 计算：

| 按钮 | 权限码 | 无权限时 |
|---|---|---|
| + 新增 | `{permPage}.create` | 按钮不渲染 |
| 编辑 | `{permPage}.update` | 文字按钮不渲染 |
| 删除 | `{permPage}.delete` | 文字按钮不渲染 |
| 授权（角色页） | `system.role.assign` | 不渲染 |

没有查看权限时，列表接口返回 403，页面显示「🔒 当前账号没有查看「X」的权限」，不弹错误提示。

所有写操作在 JS 层再拦一道（防止绕过隐藏按钮直接调用方法）。

### 4.3 任意位置的按钮

Vben 自带指令，可直接用在模板上：

```html
<button v-access:code="['work.daily.create']">新增</button>
```

## 5. 怎么给角色授权（日常操作）

1. 系统管理 → 角色管理 → 找到角色 → 点「授权」
2. 弹窗里是三级树：模块 → 页面 → 动作（查看/新增/编辑/删除）
3. 支持：
   - 模块级勾选（自动全选/取消该模块所有动作，半选状态可见）
   - 页面级勾选
   - 单个动作勾选
   - 顶部搜索（按页面名或权限码）
   - 一键全选 / 清空
   - 右上角实时显示「已选 N / 53 项」
4. 保存后，对应角色下的用户**重新登录**即生效（前端缓存了权限码）

## 6. 验证记录

| 账号 | 角色 | 权限码 | 行为 |
|---|---|---|---|
| `admin` | 超级管理员 | 53 项 | 全部接口 200，页面按钮齐全 |
| `viewer01` | 只读用户 | 3 项（daily.view / stats.view / project.list.view） | `GET /biz/daily` 200、`POST /biz/daily` **403**、`GET /admin/users` **403**；页面无「新增/编辑/删除」 |

前端实测：viewer01 登录后，日常记录页只有查询和筛选，没有新增按钮、没有操作列。

## 7. 扩展方式

新增一个业务页面时，三处改动：

1. `app/core/perms.py` 的 `PERMISSION_TREE` 加页面与动作
2. `app/api/v1/biz.py` 的 `ENTITY_PERM` 加映射（如果走通用 CRUD）
3. 前端页面给 `crud-page` 传 `perm-page="xxx.yyy"`

角色授权页会自动出现新权限项，无需改前端。
