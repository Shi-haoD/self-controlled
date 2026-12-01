# 已知风险与偏差

> 这是风险事实的单一来源。状态变化后应与修复代码同一提交更新。

## 高风险

### KR-01 后端调试模式硬编码开启

- 证据：`backend/app/main.py` 中 FastAPI 使用 `debug=True`，注释却写“关闭调试模式”。
- 影响：Compose 的 `DEBUG=false` 不会自动覆盖该构造参数，生产异常可能暴露更多调试信息。
- 验收：改为从配置读取并默认关闭，生产启动检查 `app.debug is False`。

### KR-02 开发密码重置接口无鉴权

- 证据：`backend/app/api/v1/auth.py` 的 `/reset-admin-password` 只有数据库依赖，没有 `get_current_user` 或管理员权限依赖，并重置为 `<ADMIN_PASSWORD>`。
- 影响：可被未认证请求重置/创建管理员。
- 验收：生产移除或环境禁用；开发保留时增加管理员鉴权和显式 feature flag，并测试未认证/普通用户拒绝。

### KR-03 工时接口缺少用户边界

- 证据：`backend/app/api/v1/worklog.py` 的 GET/POST 无当前用户依赖；GET 使用 `.all()`，POST 直接以请求体创建。
- 影响：可能读取所有用户工时或伪造归属，同时没有分页。
- 验收：加入认证、用户/数据范围过滤、分页和越权测试。

### KR-04 示例生产凭据

- 证据：`docker-compose.yml` 包含 PostgreSQL `<DB_PASSWORD>`、示例 JWT secret；初始化逻辑包含 `admin/<ADMIN_PASSWORD>`。
- 影响：直接用于生产会造成凭据泄露。
- 验收：生产由 secret 管理器/外部 env 注入，启动时拒绝示例值，首次登录强制改密。

## 中风险

### KR-05 生产前端构建目标是 playground

- 证据：`docker/frontend/Dockerfile` 执行 `pnpm run build:play`，复制 `/app/playground/dist`。
- 影响：部署产物可能不是预期业务 app。
- 验收：由产品/部署 Owner 明确目标并将构建参数化；镜像内检查页面版本和 API 地址。

### KR-06 Nginx 配置多源且含硬编码域名

- 文件：`docker/frontend/nginx.conf`、`frontend/nginx.conf`、`frontend/scripts/deploy/nginx.conf`。
- 影响：本地、Compose 和生产可能使用不同反代目标。
- 验收：确定唯一生产模板并在容器内输出/验证生效配置。

### KR-07 私有 fork 的 CI 条件仍指向上游

- 证据：`frontend/.github/workflows/*.yml` 多处判断 `github.repository == 'vbenjs/vue-vben-admin'`。
- 影响：CI、构建、发布和安全 workflow 可能在当前仓库完全跳过。
- 验收：改为当前仓库/组织策略，并由真实 workflow run 证明触发。

### KR-08 四个业务路由文件为空

- 证据：`backend/app/api/v1/plan.py`、`project.py`、`report.py`、`statistic.py` 为 0 字节，且 `main.py` 未注册它们。
- 影响：旧文档中的项目、计划、报告、统计接口不能视为已完成。
- 验收：实现并注册后补契约、权限与测试；未实现前文档必须标记计划中。

### KR-09 缺少版本化数据库迁移链

- 证据：仓库以 `database_ddl.sql` 和 `init_database.py` 初始化，未发现完整 Alembic migration 目录。
- 影响：已有数据库升级、回滚和审计依赖人工流程。
- 验收：引入 migration 方案，或建立版本化 SQL 升级/回滚脚本和执行记录。

## 维护规则

- 修复后把对应项标记为 `resolved`，附提交和验证证据；
- 新风险必须包含证据、影响和验收；
- 未验证推测不得进入本文件。
