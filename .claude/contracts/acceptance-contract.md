# 项目验收契约

> 本文件定义验收口径，不代表所有命令每次都必须运行。按改动范围选择，并在交付中明确实际执行与跳过项。

## 通用验收

- 需求行为可由用户或测试观察；
- 修改范围与架构分层一致；
- 没有引入明文 secret、默认生产密码或生成目录文件；
- 相关文档、API 契约和数据库定义同步；
- Git diff 只包含预期文件；
- 已知失败和未运行项明确披露。

## 文档与 Agent 资产

```bash
git status --short
git diff --check
```

另外检查：Markdown 相对链接、CLAUDE 指令无冲突、Skill frontmatter 包含 `name` 与单行 `description`、技能目录名与 name 一致。

## 前端

从 `frontend/` 按需运行：

```bash
pnpm check:type
pnpm lint
pnpm test:unit
pnpm build
```

局部改动可使用 `pnpm -F <workspace> <script>`。adapter 改动必须做目标 UI 的运行时 smoke；共享包改动需要覆盖直接依赖它的 app。

## 后端

从 `backend/` 按需运行：

```bash
python -m compileall app sql
python -c "from app.main import app; print(app.title)"
```

若已有 pytest 测试则运行相关测试。API 变更至少验证：成功、无 token、无权限、无效输入和不存在资源。不要用生产数据库跑测试。

## 数据库

- 在一次性/隔离 PostgreSQL 上执行 `python sql/init_database.py`；
- 验证约束、索引、种子数据和重复执行行为；
- 对已有数据设计升级与回滚，不把重建数据库当 migration；
- 删除卷、重置密码或导入真实数据必须单独确认。

## Docker 与 Nginx

```bash
docker compose config
docker compose build
docker compose up -d
docker compose ps
```

运行时至少检查：frontend 页面、backend 健康/连通接口、登录、一个受保护接口、Nginx `/api` 反代和 backend 日志。当前前端镜像发布 playground，此项应作为部署偏差检查而不是默认正确性。

## CI、权限与发布

CI workflow、权限策略、生产配置和发布链路修改属于高风险。Agent 可以运行本地校验并给出 `candidate_complete`，最终 `verified` 需要外部 CI、verifier 或用户确认。

## 交付证据格式

```text
claim: 声明
command/check: 实际命令或检查
result: exit code + 关键输出
missing: 未验证项
status: candidate_complete | verified | blocked
```
