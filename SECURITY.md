# 上线前安全检查

生产部署前必须逐项完成：

1. **修改 admin 初始口令**：通过 `INIT_ADMIN_PASSWORD` 设置强口令，或首次登录后立即修改；绝不能保留 `CHANGE_ME_ON_FIRST_LOGIN`。
2. **设置 `JWT_SECRET`**：在 `.env` 中用 `openssl rand -hex 32` 生成，禁止使用默认值 `dev-secret`。
3. **上传目录挂卷**：backend 必须挂载 `uploads_data:/app/uploads`，否则重建容器会丢失附件。
4. **限制上传大小**：在 Nginx 配置 `client_max_body_size`（如 `20m`），防止超大文件打满磁盘。
5. **不要把 5432/7000 暴露公网**：PostgreSQL 只绑 `127.0.0.1` 或内网；frps 7000 不对全网开放，安全组只放行 frpc 来源 IP。

> 详细部署步骤见 [docs/deployment.md](docs/deployment.md)。
