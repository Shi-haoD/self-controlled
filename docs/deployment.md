# 部署与运维

## 1. 当前架构

```
浏览器
  │  self.example.com / api.example.com
  ▼
阿里云 <SERVER_IP> : 80  (frps，备案绑定在这台)
  │  frp 隧道 :7000
  ▼
云服务器 <SERVER_IP> (Ubuntu 22.04 / 4C4G / 40G)
  ├─ frpc（systemd，开机自启）
  ├─ self_frontend  nginx:stable-alpine  127.0.0.1:8080
  │     ├─ /            → /usr/share/nginx/html（前端 dist）
  │     └─ /api/        → self_backend:8000
  ├─ self_backend   self-backend:1.0     127.0.0.1:8000
  └─ self_postgres  postgres:16-alpine   仅内网 5432
```

端口全部只绑 `127.0.0.1`，公网只开放 22（SSH），业务流量一律走 frp。

## 2. 目录结构（服务器）

```
/opt/self-controlled/
├── .env                       # 数据库密码、JWT 密钥（600 权限）
├── docker-compose.server.yml  # 服务器专用 compose（不是仓库里那份）
├── nginx.frontend.conf        # 前端站点配置
├── backend/                   # 后端源码（构建镜像用）
├── docker/backend/Dockerfile  # 构建文件
├── frontend-dist/             # 前端构建产物（bind mount 给 nginx）
└── backup/                    # 每日数据库 dump（保留 7 天）
```

## 3. 前端部署

### 3.1 本地构建

```powershell
cd C:\gitHub\self-controlled\frontend
pnpm install --frozen-lockfile
# 只构建 playground（项目实际使用的应用，不是 web-ele）
pnpm --filter @vben/playground build
```

构建前必须存在 `playground/.env.production.local`：

```ini
# playground 的接口路径自带 /v1/ 前缀，所以 base 用 /api
VITE_GLOB_API_URL=/api
VITE_ARCHIVER=false
```

### 3.2 上传

```bash
tar czf dist.tgz -C playground/dist .
scp dist.tgz ubuntu@<SERVER_IP>:/tmp/
```

### 3.3 替换（注意顺序）

先解包到临时目录并校验，再用 rsync 原地删除同步。不要重命名或替换 `frontend-dist` 目录本身：它是容器 bind mount，inode 变了会 403。

```bash
cd /opt/self-controlled
rm -rf /tmp/dist-extracted && mkdir -p /tmp/dist-extracted
tar xzf /tmp/dist.tgz -C /tmp/dist-extracted
test -f /tmp/dist-extracted/index.html
rsync -a --delete /tmp/dist-extracted/ frontend-dist/
# nginx 是挂载目录，静态文件替换不需要重启
```

不要用 `cp -r /tmp/dist-extracted/. frontend-dist/`：Vite 的哈希文件名每次构建都不同，旧 chunk 不会被覆盖，会不断累积。2026-12-21 曾因多次复制累积到约 2.4G、60474 个文件并占满磁盘，连带 PostgreSQL 无法写 WAL 而触发恢复。替换后用公网 `index.html` 引用的新入口 hash 验证。

备份先用压缩归档（如 `/opt/self-controlled/backups/frontend-dist-<标记>.tgz`），确认新版本可用后轮换旧备份；旧版旧 chunk 很多时，即使压缩归档也可能每份数百 MB，不要长期累积多份。

## 4. 后端部署

```bash
cd /opt/self-controlled
tar xzf /tmp/backend.tgz -C /opt/self-controlled   # 覆盖 backend/
docker compose -f docker-compose.server.yml build backend
docker compose -f docker-compose.server.yml up -d backend
docker logs -f self_backend
```

启动日志里应能看到：

```
数据表检查/创建完成
INFO: Application startup complete.
```

说明 `ai_*` 等新表已自动补齐。

## 5. nginx 关键配置

```nginx
# SSE 必须关缓冲，否则流式变"一坨"
location = /api/ai/chat/stream {
    rewrite ^/api/(ai)/(.*)$ /api/v1/$1/$2 break;
    proxy_pass http://backend:8000;
    proxy_http_version 1.1;
    proxy_set_header Connection '';
    proxy_buffering off;
    proxy_cache off;
    proxy_read_timeout 600s;
}

# 同时兼容 /api/xxx 与 /api/v1/xxx 两种写法
location /api/ {
    rewrite ^/api/(menu|user|auth|system|worklog|timezone|plan|project|report|statistic|ai)/(.*)$ /api/v1/$1/$2 break;
    proxy_pass http://backend:8000;
    proxy_read_timeout 300s;
}

# 运行时配置，不能缓存
location = /_app.config.js {
    add_header Cache-Control "no-store";
}
```

改完执行 `docker compose restart frontend`，并用 `docker exec self_frontend nginx -t` 校验。

## 6. 构建时踩过的坑

| 现象 | 原因 | 处理 |
|---|---|---|
| 拉镜像卡住 10 分钟 | Dockerfile 用了 `docker.m.daocloud.io` 中转 | 改成 `python:3.12-slim`，走腾讯云内网镜像加速 |
| pip 卡在某个 wheel 不动 | 直连 pypi.org 被限速 | Dockerfile 加 `-i https://pypi.tuna.tsinghua.edu.cn/simple` |
| `ERR_PNPM_SYMLINK_FAILED` | pnpm 软链在 Windows 深路径下栈溢出 | 换 `node-linker=hoisted`，或改用已验证的 isolated + 手动补 stub |
| `Cannot find module 'cssnano'` | 生产 postcss 需要它，但没 hoist | 把 `.pnpm/cssnano@*/node_modules/cssnano` 链到根 `node_modules/` |
| `@vben-core/design` 找不到入口 | 内部包没先构建 | 用 `turbo run build --filter=@vben/playground`（会按依赖顺序构建 11 个包） |
| 替换 dist 后 403 | 目录 inode 变了 | 保留目录只清内容，或 restart 容器重新挂载 |

## 7. 备份

`/etc/cron.d/self-backup` 每天 03:00 执行：

```bash
docker exec self_postgres pg_dump -U admin -Fc self_controlled | gzip > /opt/self-controlled/backup/self-$(date +%F).dump.gz
find /opt/self-controlled/backup -name 'self-*.dump.gz' -mtime +7 -delete
```

恢复：

```bash
gunzip -c self-2026-11-17.dump.gz | docker exec -i self_postgres pg_restore -U admin -d self_controlled --clean --if-exists
```

## 8. 常用命令

```bash
cd /opt/self-controlled
docker compose -f docker-compose.server.yml ps
docker logs -f self_backend
docker exec -it self_postgres psql -U admin -d self_controlled
systemctl status frpc
tail -f /var/log/frpc.log
```

## 9. frps 配置与加固

`frps.toml` 至少包含以下内容（token 用随机长串，例如 `openssl rand -hex 32`）：

```toml
bindPort = 7000

# frp 鉴权令牌：必须在 frpc 端配置同样的 token
auth.token = <FRP_TOKEN>
```

> ⚠️ 必须在 frpc 端配置同样的 token，且**不要给 7000 端口对外开放**：安全组/防火墙只放行 frpc 所在服务器的出口 IP。

## 10. 待办

- [ ] HTTPS：frps 未配置 `vhostHTTPSPort`，目前仅 HTTP
- [ ] frps 加固：按第 9 节给 `frps.toml` 补上 `auth.token`（线上目前仍未配置，任何人可连 7000 端口抢域名）
- [ ] 修改默认口令：`admin / CHANGE_ME_ON_FIRST_LOGIN`（占位口令，首次登录后必须立刻修改）
- [ ] 系统管理三页（角色/菜单/部门）仍是 Vben mock 数据，未接真实后端
