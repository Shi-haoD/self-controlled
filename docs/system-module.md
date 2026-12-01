# 系统管理模块

从 Vben 的演示页替换为真实 CRUD，四个页面全部对接现有 `sys_*` 表。

| 页面 | 路由 | 表 |
|---|---|---|
| 用户管理 | `/system/user` | `sys_user` |
| 角色管理 | `/system/role` | `sys_role` |
| 菜单管理 | `/system/menu` | `sys_menu` |
| 部门管理 | `/system/dept` | `sys_department` |

## 统一的通用 CRUD

四个页面共用 `crud-page` 组件，接口前缀为 `admin`：

```
GET    /api/v1/admin/{entity}?page&pageSize&keyword
GET    /api/v1/admin/{entity}/{id}
POST   /api/v1/admin/{entity}
PUT    /api/v1/admin/{entity}/{id}
DELETE /api/v1/admin/{entity}/{id}
```

`entity` 取值：`users` / `roles` / `menus` / `depts`。

## 1. 用户管理

| 字段 | 库字段 | 说明 |
|---|---|---|
| 账号 | username | 唯一，必填 |
| 密码 | password | **只写不读**，新增不填默认 `123456` |
| 姓名 | real_name | 必填，留空时取账号 |
| 邮箱 / 手机号 | email / phone | |
| 部门ID / 角色ID | dept_id / role_id | 关联 `sys_department` / `sys_role` |
| 职位 | position | |
| 状态 | status | 1 启用 / 0 停用 |

安全处理：
- 密码用 `bcrypt` 加密后存储（哈希以 `$2b$12$` 开头）
- 列表和详情接口**永不返回 password 字段**（`HIDDEN_FIELDS` 过滤）
- 改密走 `PUT`，body 里带 `password` 才更新
- 另提供 `POST /api/v1/admin/users/{id}/password` 用于重置

## 2. 角色管理

`role_name`、`role_code`（唯一）、`role_desc`、`data_scope`（personal/dept/all）、`status`。

`role_code` 会被登录接口读取，作为用户的 `roles` 返回给前端做权限判断。

## 3. 菜单管理

`name`、`path`、`component`、`icon`、`type`（catalog/menu/button/link/embedded）、`pid`、`sort_order`、`status`、`auth_code`。

另提供树形接口：

```
GET /api/v1/admin/menus/tree
```

按 `pid` 组装成 `children` 嵌套结构，用于后续做动态菜单或权限树。

## 4. 部门管理

`dept_name`、`dept_code`（唯一）、`parent_id`、`dept_level`、`dept_desc`、`manager_id`、`sort_order`、`status`。

部门是树形结构（`parent_id` 自关联），用户通过 `dept_id` 归属。

## 与业务页面的关系

- 日常记录、学习记录按 `user_id` 隔离，用户来源就是用户管理
- 登录返回的 `roles` 来自 `sys_role.role_code`
- `admin` 账号被视为管理员：可见全部人的日常记录与学习记录，并可用全局统计

## 四个页面之间的联通

之前四个页面各自为政、直接显示 `dept_id=1`、`role_id=6` 这种裸 ID，等于没打通。现在：

### 用户 ↔ 角色 / 部门

- 列表新增「角色」「部门」两列，显示**名称**而不是 ID
- 编辑表单里角色、部门改成**下拉选择**（数据来自 `/admin/options`），不再手填 ID
- 后端列表自动 join 出 `roleName / roleCode / deptName`

### 角色 ↔ 用户 / 权限

- 角色列表新增「用户数」「权限数」两列
- 每行有「用户 N」按钮，点开弹窗列出该角色下的所有用户（账号/姓名/邮箱/状态）
- 「授权」按钮打开权限树，保存到 `sys_role.permissions`

### 部门 ↔ 用户 / 上级

- 部门列表新增「成员数」「上级部门」「负责人」三列
- 编辑表单里上级部门、负责人改成下拉选择
- 每行有「成员 N」按钮，点开弹窗列出该部门下的成员
- 另有 `GET /admin/depts/tree` 返回带 `userCount` 的部门树

### 菜单 ↔ 上级菜单

- 列表新增「上级菜单」列
- 编辑表单里上级菜单改成下拉选择（顶级为“（顶级菜单）”）

## 关联接口

| 接口 | 用途 |
|---|---|
| `GET /admin/options` | 角色/部门/用户/菜单四组下拉数据（label+value） |
| `GET /admin/depts/tree` | 部门树（含成员数） |
| `GET /admin/roles/{id}/users` | 某角色下的用户 |
| `GET /admin/depts/{id}/users` | 某部门下的成员 |
| `GET /admin/menus/tree` | 菜单树 |

## 验证记录

| 操作 | 结果 |
|---|---|
| 用户列表（7 条种子数据） | 200，密码不出现在响应里，带 roleName/deptName |
| 新增用户 `testai` | 200，库中密码为 `$2b$12$...` |
| 用新账号登录 | 200，拿到 accessToken |
| 删除用户 | 200，DB 剩余 6 条 |
| 角色列表 | 200，带 userCount/permCount（admin 角色 53 项权限） |
| 角色下的用户 | 200，`viewer` → `viewer01` |
| 部门列表 | 200，带 userCount/parentName/managerName |
| 部门下的成员 | 200，技术部 → admin/zhangsan/lisi… |
| 菜单树接口 | 200 |
| 前端实测 | 用户列表显示「普通员工 / 技术部」，不再是 6 / 1 |
