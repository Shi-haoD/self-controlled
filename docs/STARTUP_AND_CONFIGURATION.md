# 前后端启动与配置速查

## 1. 环境版本

| 模块 | 环境 | 版本 |
|---|---|---|
| 前端 | Node.js | 22.22.0，最低 20.19.0 |
| 前端 | pnpm | 10.28.2，最低 10.0.0 |
| 后端 | Python | 建议 3.12 |
| 后端 | FastAPI | >= 0.104.0 |
| 后端 | SQLAlchemy | >= 2.0.0 |
| 后端 | PostgreSQL 驱动 | psycopg 3.x |
| 数据库 | PostgreSQL | 16+ |

版本文件：

- `frontend/.node-version`
- `frontend/package.json`
- `frontend/.npmrc`
- `backend/requirements.txt`

## 2. 默认端口

| 服务 | 端口 |
|---|---:|
| FastAPI | 8000 |
| PostgreSQL | 5432 |
| Nitro mock | 5320 |
| playground | 5555 |
| web-antd | 5666 |
| web-ele | 5777 |
| web-naive | 5888 |
| web-tdesign | 5999 |
| Docker 前端 | 8080 |

## 3. 后端启动

### 3.1 安装

```bash
cd backend
python -m venv .venv
```

Windows：

```bash
.venv\Scripts\activate
```

Linux/macOS：

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

### 3.2 配置

配置模板：`backend/.env.example`

实际配置：`backend/.env`

读取代码：`backend/app/core/config.py`

创建配置：

```bash
# Windows
copy .env.example .env

# Linux/macOS
cp .env.example .env
```

后端当前真正读取的变量：

```dotenv
DATABASE_URL=postgresql+psycopg://用户名:密码@localhost:5432/self_controlled
JWT_SECRET=请替换为随机长密钥
JWT_EXPIRE_MINUTES=1440
```

注意：

- `DATABASE_URL` 必填；
- psycopg 3 使用 `postgresql+psycopg://`；
- `JWT_EXPIRE_MINUTES=1440` 表示 24 小时；
- `.env.example` 中的 `HOST`、`PORT`、`DEBUG`、`LOG_LEVEL` 当前没有被 Settings 读取；
- 生产环境不能使用示例密码和示例 JWT secret。

### 3.3 初始化数据库

```bash
python sql/init_database.py
```

相关文件：

- DDL：`backend/sql/database_ddl.sql`
- 初始化脚本：`backend/sql/init_database.py`
- 数据库说明：`backend/sql/DATABASE_README.md`

### 3.4 启动

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

访问地址：

- Swagger：`http://localhost:8000/docs`
- ReDoc：`http://localhost:8000/redoc`
- 登录：`http://localhost:8000/api/v1/auth/login`
- 连通检查：`http://localhost:8000/api/v1/auth/ping`

监听地址由 Uvicorn 命令决定，不是由 `.env` 中的 `HOST`、`PORT` 决定。

## 4. 后端 CORS 配置

配置位置：`backend/app/main.py` 中的 `ALLOWED_ORIGINS`。

当前开发端口未全部加入白名单。前端直接跨域请求 FastAPI 时，可按实际应用加入：

```python
ALLOWED_ORIGINS = [
    "http://localhost:5555",
    "http://localhost:5666",
    "http://localhost:5777",
    "http://localhost:5888",
    "http://localhost:5999",
    "http://localhost:8080",
]
```

通过 Vite `/api` 代理时，浏览器访问的是同源地址，通常不会触发跨域限制。

## 5. 前端启动

### 5.1 安装

```bash
cd frontend
corepack enable
pnpm install
```

### 5.2 真实后端模式：推荐 playground

playground 已配置代理到本地 FastAPI：

- 环境：`frontend/playground/.env.development`
- Vite：`frontend/playground/vite.config.mts`
- 前端端口：5555
- 代理目标：`http://localhost:8000/api`

启动：

```bash
pnpm dev:play
```

访问：`http://localhost:5555`

请求链：

```text
/api/v1/auth/login
→ Vite proxy
→ http://localhost:8000/api/v1/auth/login
```

### 5.3 四套 UI 应用

```bash
pnpm -F @vben/web-antd dev
pnpm -F @vben/web-ele dev
pnpm -F @vben/web-naive dev
pnpm -F @vben/web-tdesign dev
```

也可以运行交互选择器：

```bash
pnpm dev
```

四个 `web-*` 应用当前默认代理到 5320 的 Nitro mock，不是 FastAPI。

### 5.4 Mock 模式

```bash
pnpm -F @vben/backend-mock start
```

配置文件：

- `frontend/apps/backend-mock/.env`
- `frontend/apps/backend-mock/package.json`

## 6. 前端接口地址配置

### 6.1 配置变量

```dotenv
VITE_GLOB_API_URL=/api
```

RequestClient 配置位置：

```text
frontend/apps/web-antd/src/api/request.ts
frontend/apps/web-ele/src/api/request.ts
frontend/apps/web-naive/src/api/request.ts
frontend/apps/web-tdesign/src/api/request.ts
frontend/playground/src/api/request.ts
```

每个应用的环境文件：

```text
.env                 通用配置
.env.development     本地开发
.env.production      生产构建
.env.analyze         构建分析
.env.local           本机覆盖，不提交
```

例如 web-antd：

```text
frontend/apps/web-antd/.env.development
frontend/apps/web-antd/.env.production
frontend/apps/web-antd/vite.config.mts
```

### 6.2 web-antd 接真实 FastAPI

修改 `frontend/apps/web-antd/.env.development`：

```dotenv
VITE_PORT=5666
VITE_GLOB_API_URL=/api
VITE_NITRO_MOCK=false
```

修改 `frontend/apps/web-antd/vite.config.mts`：

```ts
proxy: {
  '/api': {
    changeOrigin: true,
    rewrite: (path) => path.replace(/^\/api/, ''),
    target: 'http://localhost:8000/api/v1',
    ws: true,
  },
},
```

请求结果：

```text
/api/auth/login
→ http://localhost:8000/api/v1/auth/login
```

web-ele、web-naive、web-tdesign 配置方式相同，修改各自的 `.env.development` 和 `vite.config.mts`。

### 6.3 生产接口

对应文件：`frontend/apps/<应用>/.env.production`。

前后端同域、Nginx 反代：

```dotenv
VITE_GLOB_API_URL=/api
```

直接访问独立后端域名：

```dotenv
VITE_GLOB_API_URL=https://你的后端域名/api/v1
```

直接跨域时，需要把前端域名加入后端 `ALLOWED_ORIGINS`。当前四个 `web-*` 的生产配置仍指向上游公开 mock，正式构建前必须修改。

## 7. Docker 启动

根目录执行：

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f backend
```

服务：

| 服务 | 端口 |
|---|---:|
| postgres | 5432 |
| backend | 8000 |
| frontend | 8080 |

配置文件：

- `docker-compose.yml`
- `docker/backend/Dockerfile`
- `docker/frontend/Dockerfile`
- `docker/frontend/nginx.conf`

注意：

- 当前前端 Dockerfile 构建的是 `playground/dist`；
- Compose 内的数据库密码和 JWT secret 是示例值；
- Vite 变量是构建期配置，修改后需要重新构建前端；
- 仓库存在多份 Nginx 配置，实际使用文件以 Dockerfile 的 COPY 为准。

停止：

```bash
docker compose down
```

不要随意执行 `docker compose down -v`，它会删除 PostgreSQL 数据卷。

## 8. 推荐启动顺序

### 真实后端

```text
1. 启动 PostgreSQL
2. 配置 backend/.env
3. python sql/init_database.py
4. 启动 FastAPI :8000
5. pnpm dev:play
6. 打开 http://localhost:5555
```

### Mock

```text
1. pnpm -F @vben/backend-mock start
2. 启动任意 web-* 应用
3. 确认 VITE_NITRO_MOCK=true
```

## 9. 常见问题

### 登录 404

确认最终请求是 `/api/v1/auth/login`，检查：

- `VITE_GLOB_API_URL`；
- API 文件使用 `/auth/login` 还是 `/v1/auth/login`；
- Vite proxy 的 target 和 rewrite。

### 仍然请求 mock

将 `VITE_NITRO_MOCK` 改为 `false`，并把 Vite target 从 5320 改到 FastAPI 8000。

### CORS 报错

把当前前端完整来源（域名和端口）加入 `backend/app/main.py` 的 `ALLOWED_ORIGINS`，重启后端。

### 数据库连接失败

检查 PostgreSQL 是否启动，以及：

```dotenv
DATABASE_URL=postgresql+psycopg://用户名:密码@主机:5432/数据库名
```

### 修改配置不生效

- 前端 `.env`：重启 Vite；
- 后端 `.env`：重启 Uvicorn；
- 生产前端环境变量：重新构建静态文件。
