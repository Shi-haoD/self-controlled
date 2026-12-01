# Backend 项目指令

## 范围

本目录是 FastAPI 后端，使用 SQLAlchemy 2、psycopg 3、Pydantic 和 PostgreSQL。入口为 `app/main.py`，数据库初始化基线位于 `sql/`。

## 分层规则

- `app/api/v1/`：HTTP 路由、依赖编排和响应；
- `app/schemas/`：Pydantic 请求/响应模型；
- `app/crud/`：数据库访问和领域操作；
- `app/models/`：SQLAlchemy 模型；
- `app/core/`：配置、数据库、依赖和安全；
- `app/utils/`：统一响应、分页等工具；
- `sql/`：DDL、初始化和数据库说明；
- `testPy/`：维护脚本，不等同于自动化测试套件。

## 开发规则

1. 新领域功能按 api → schema → crud → model → DDL 完整落地。
2. 所有需登录的接口显式依赖 `get_current_user` 或更细权限依赖。
3. 密码只保存哈希，不记录明文；JWT secret 只能来自配置。
4. 使用项目统一响应格式；若改变响应契约，同步前端拦截器和 API 文档。
5. 修改 DDL 时同步模型、schema、CRUD、初始化数据和 `sql/DATABASE_README.md`。
6. 当前没有完整 Alembic migration 链；已有数据库升级必须设计迁移和回滚，不能只重跑初始化。

## 已确认的安全/完成度问题

- `app/main.py` 注释称关闭调试，但当前实际为 `debug=True`；Compose 的 `DEBUG=false` 不会自动覆盖该硬编码参数。
- `api/v1/auth.py` 的 `/reset-admin-password` 无鉴权依赖，可把管理员密码重置为 `<ADMIN_PASSWORD>`。
- `api/v1/worklog.py` 的列表和创建接口无当前用户依赖，列表直接 `.all()`，没有分页或用户范围过滤。
- `api/v1/plan.py`、`project.py`、`report.py`、`statistic.py` 当前是 0 字节文件，不应宣称对应 API 已实现。

处理这些问题时先补真实验收，不要通过改文档掩盖现状。

## 本地命令

```bash
python -m venv .venv
pip install -r requirements.txt
python sql/init_database.py
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

## 验证

- 至少执行 Python 编译/导入检查；
- API 改动覆盖成功、未登录、无权限、无效输入和不存在资源；
- 数据库改动在隔离数据库验证初始化、约束、事务和回滚；
- 不对生产库运行初始化、测试数据导入或密码重置。
