# 历史计划（已被取代）：#432 AI 悬浮助手、DeerFlow 取舍、服务器清理与服务器监控

> **已归档**：2026-12-17 晚的新决策和完整计划见 [`2026-12-17-hosts-ai-agent-integration-plan.md`](./2026-12-17-hosts-ai-agent-integration-plan.md)。本文件只保留旧阶段的记录，其中“Phase 2 才引入工具”的结论不再适用。

日期：2026-12-17  
范围：Self Controlled 工作记录系统（后端 FastAPI + PostgreSQL，前端 Vben Admin 5.5.9 playground）

## 1. 目标与验收

- 全站右下角新增悬浮 AI 助手，打开后可对话；消息以 SSE 流式输出；支持新建会话、历史会话、模型选择，先不内置浏览器。
- 对 DeerFlow 与 octop-harness 做源码级对比并给出取舍，不在没有收益的情况下引入更重的独立平台。
- 清理服务器上已不用的 DeerFlow 容器/镜像和 Docker 构建缓存；确认 1Panel 的实际形态，不误删仍在用的东西。
- 参考 1Panel 的监控实现，为系统新增「服务器监控」页面与后端指标采样。

## 2. 引擎对比：DeerFlow 与 octop-harness

| 维度 | DeerFlow 2.3.0-dev（服务器 /opt/deer-flow，容器源码） | octop-harness 1.0.15（octop 容器内置，MIT） |
| --- | --- | --- |
| 形态 | 独立全栈应用：Nginx + Gateway/FastAPI + LangGraph + Next.js + Redis | Python 库，可嵌入现有 FastAPI 进程 |
| 功能 | lead agent、子代理、沙箱文件/命令、MCP、技能、多层记忆、上传/artifact、多渠道、线程隔离、9 层中间件 | HarnessAgent/Manager、ProviderConfig、事件流、工具、skills、memory；需要 self 接自家 provider 与工具 |
| 部署成本 | 后端镜像约 2.9GB、前端镜像约 4.0GB，另有网关/Redis/Nginx 容器，需独立维护 | 依赖 deepagents/langchain/langgraph/langchain-mcp-adapters/octop-browser/octop-memory 等，依赖较重但可以在现有后端中按需使用 |
| 适配度 | 研究型 Agent 平台，功能完整但替换成本高，界面与 self 分离 | 可直接复用 self 的 ai_provider、ai_conversation、ai_message、ai_usage，最适合逐步增强 |
| 结论 | 借鉴其线程目录、沙箱边界、事件流、技能/记忆分层设计；不把 DeerFlow 全栈迁入 self，服务器上不再使用的部署可清理 | 作为 Phase 2 工具型助手的首选候选；Phase 1 不引入，先用 self 现有 SSE，避免依赖和镜像膨胀 |

**取舍理由**：用户当前要先跑通核心（悬浮按钮 + 对话 dialog + SSE）。现有 `/api/v1/ai/chat/stream` 已经具备服务商选择、SSE、消息落库、用量记账，直接复用收益最高；octop-harness 的工具/沙箱/技能能力放到 Phase 2，验证核心交互后再按需引入，且需要把依赖写入 requirements 并评估磁盘。DeerFlow 部署已存在但在 self 中没有依赖，清理不会影响 self。

## 3. AI 悬浮助手

### Phase 1（本次）：核心对话

**前端**
- 新建 `frontend/playground/src/components/ai-assistant/AiAssistant.vue`：右下角悬浮圆钮 + `el-dialog`（可拖拽、宽约 860px、高约 72vh）。
- dialog 内：会话侧栏（可折叠）、消息气泡、极简安全 Markdown 渲染（标题/列表/粗体/行内代码/代码块，统一转义 HTML）、模型下拉、输入区、发送/停止/新会话/复制。
- 复用 `POST /api/ai/chat/stream`（与现有 AI 对话页相同），解析 `data:` 中的 `delta` / `done` / `error`；会话 CRUD 用 `GET/PUT/DELETE /api/ai/conversations`。
- 普通用户没有 `ai.manage.view` 时，服务商列表改走 `/api/apikey/providers`（登录即可、不返回密钥）和 `/api/apikey/providers/default`；admin 仍可看到全部模型。
- 多轮上下文：现有 stream 处理器不读取会话 DB 历史（`_prepare_messages(..., conversation=None)`），前端必须在请求时带上最近的 `history`（不含最新用户消息），否则续聊会丢上下文。
- 挂载：`layouts/basic.vue` 的 `BasicLayout` 没有默认插槽，使用 `#extra` 插槽放入 `<AiAssistant />`，保持 SFC 单根节点（项目约定）。
- 状态：首次打开时懒加载服务商/模型；组件在布局层常驻，关闭 dialog 不丢消息；token 从 `useAccessStore().accessToken` 读取。

**后端**
- Phase 1 不改后端接口；复用 `ai.py` 现有 SSE、会话、用量表。后续如需当前页面上下文，可加轻量系统提示合并（不能覆盖后台配置的 system prompt）。

**验收**
- 右上任意页面可见悬浮按钮；点击打开 dialog。
- 输入问题能看到流式增量、结束后会话自动出现在历史；切换历史能恢复消息；Enter 发送、Shift+Enter 换行；停止按钮能中断请求。
- Bearer token 失效/无权限时提示错误，不崩溃。
- 不引入新的前端依赖，不引入 octop-harness。

### Phase 2（后续）：工具、记忆、技能
- 引入 octop-harness 进程内 agent（或复用现有 ai_tools/MCP 工具）提供工具调用事件；对话流增加 `tool_call` / `tool_result` 折叠步骤。
- 复用 `ai_conversation` / `ai_message` 存历史，`ai_usage` 记账；workspace 目录 `uploads/agents/<uid>`；skills_dir 使用 `/app/skills`。
- 该阶段再修改 requirements、镜像大小并重新评估服务器资源。

## 4. 服务器清理

**现状（2026-12-17）**：根盘 40G，已用约 35G，可用约 2.7G（93%）。
- DeerFlow：4 个运行容器（deer-flow-nginx/gateway/redis/frontend）+ 镜像 deer-flow-backend（unique 2.902GB）、deer-flow-frontend（unique 3.976GB），加旧 guoyan 镜像共享层。
- Docker build cache 约 1.564GB；旧 guoyan 镜像 tag unique 仅数十 KB，删了收益很小。
- 1Panel 不是 Docker 镜像/容器：服务器上是原生 systemd 服务 `/usr/bin/1panel-core`、`/usr/bin/1panel-agent`，/opt/1panel 约 24K，root 下还有一份 1Panel 备份 tar.gz。

**动作**
1. 先确认 self / octop 无 deer-flow 依赖（compose、env、nginx、源码无引用）。
2. `docker compose`/`docker rm -f` 删除 deer-flow 四个容器，`docker rmi` 删除 deer-flow 两个镜像、`docker volume rm deer-flow_redis-data`（先确认无数据价值）。
3. `docker builder prune -af` 清理构建缓存；保留 self-backend、self-postgres、self_frontend、octop 当前镜像。
4. 1Panel 服务不擅卸：此次只清理明确无用的 Docker 镜像/容器/缓存；如需卸载 1Panel systemd 服务，另行确认。
5. 清理 /tmp 下的部署包（backend-localai.tgz、dist-localai.tgz、test_localai.py 等）和旧日志。

**验收**：可用空间明显增加；self_backend/self_frontend/self_postgres/octop 均正常，线上 http://self.liushihao.top 可访问，AI 对话与本地 AI 模型页仍可用。

## 5. 服务器监控（参考 1Panel）

**1Panel 参考**：`agent/app/service/monitor.go` 用 gopsutil 定时采样 CPU/负载/内存/top5 进程/磁盘与网络 IO，以快照差值除区间得到读写/收发速率；设置项 MonitorStatus/MonitorStoreDays/MonitorInterval/DefaultIO/DefaultNetwork；数据查询按 param/time 返回 date/value。前端 /hosts/monitor 展示曲线并提供保留天数/间隔设置。

**self 方案（不装 gopsutil、不依赖 docker.sock）**
- 后端新增 `backend/app/api/v1/monitor.py` 与模型 `SystemMonitorSample`、`SystemMonitorSetting`：每 30s 采样一次，保留 7 天（可在 10–300s、1–90 天配置）。
- 采集源：宿主 `/proc` 只读挂载到容器 `/host/proc`，backend 加 `pid: host`、`uts: host`。读 `/host/proc/stat`（CPU）、`/host/proc/meminfo`、`/host/proc/loadavg`、`/host/proc/diskstats`、`/host/proc/1/net/dev`（host 网络命名空间）、`/host/proc/<pid>/stat|status` 做 top8 进程（不读 cmdline）；磁盘容量在 `/host/proc/1/root` 不可读时回退 `shutil.disk_usage('/')`。
- 为什么这样：容器默认只能看到容器内 pid/网络；`pid: host` + 读 host proc 才能拿到宿主 CPU/内存/IO 与网络统计，且无需在容器里暴露 Docker socket。`uts: host` 让 hostname 显示真实主机名。已有 `/app/skills` 等项目约定不受影响。
- 数据库表 `sys_monitor_sample`（id, ts, cpu, mem_used, mem_total, load1/5/15, net_up, net_down, disk_read, disk_write, top_json 等），按 ts 建索引；启动后在 lifespan 中创建后台采样任务，采样异常只记日志不拖垮服务。
- API（管理员权限）：`GET /api/v1/monitor/overview` 最新快照 + 系统信息；`GET /api/v1/monitor/history?minutes=60` 历史序列；`GET/PUT /api/v1/monitor/settings`；`POST /api/v1/monitor/clean`。响应统一 success_response。
- 前端：新增「服务器监控」菜单（管理员，`views/monitor/index.vue`）：实时卡片（CPU、内存、负载、磁盘使用率、网络速率、磁盘 IO）、ECharts 折线图、top 进程表、设置面板（保留天数/采样间隔）、手动清理。路由新建 `router/routes/modules/monitor.ts`。
- 部署：服务器 docker-compose.server.yml 的 backend 增加 `pid: host`、`uts: host` 和 `/proc:/host/proc:ro`（注意源路径必须是宿主 `/proc`，写 `/host/proc` 会被 Docker 建成空目录）；修改后重建 backend。前端监控 API 走 `/api/v1/monitor/*`（`/api/` 的 rewrite 白名单不含 monitor），路由模块在 `frontend/playground/src/router/routes/modules/monitor.ts`。

**实际实现补充（2026-12-17）**：top 进程为 8 个；设置表 `sys_monitor_setting` 存 interval / retention_days；前端 6 张指标卡 + 3 张 ECharts 曲线（CPU/内存、网络、磁盘 IO）；已实测宿主机名 VM-0-4-ubuntu、CPU/内存/负载/磁盘/网络速率/磁盘 IO 与 Top8 均有数据，设置保存与清理历史接口正常。

**验收**：管理员打开菜单看到与 `top`/`free` 量级一致的宿主指标和曲线；非管理员 403；重启 backend 后恢复采样。

## 6. 实施顺序与风险
1. 写计划（本文件）并提交。
2. Phase 1 悬浮助手（前端）+ 构建部署 + 浏览器验证。
3. 服务器清理（删 DeerFlow 容器/镜像、builder prune、/tmp），复核 self 服务。
4. 服务器监控（后端模型/采集/接口 + 前端页面 + compose 挂载），重建部署并验证。
5. 更新文档、提交推送；验证前端与后端接口。

风险与边界：
- `pid: host` 会暴露宿主进程视角给管理员监控接口，接口必须管理员校验，且不返回命令行等敏感参数（当前仅读 stat/status，不读 cmdline）。
- 网络指标使用 host PID 1 的 netns，避免只采到容器 veth；若服务器内核限制读取，退回容器网卡并注明。
- 服务器只有 4C4G，采样与历史查询要索引+限流，避免大范围全表扫描。
- 删除 DeerFlow 前再次确认无依赖；1Panel 未确认前不卸载。

## 7. 实施进展（2026-12-17）
- 已完成：Phase 1 悬浮 AI 助手（`AiAssistant.vue` 挂入 `layouts/basic.vue` 的 `#extra` 插槽），流式对话、停止、复制、历史会话、模型选择、多轮 history 均已验证；修复默认模型错误使用旧火山模型的问题（`ai.py` 改为 `body.model or provider.model or cfg.model`），提交 `1c69b7b`。
- 已完成：服务器监控后端/前端/部署（见第 5 节），线上已验证。
- 已完成：服务器清理（2026-12-17）。删除 DeerFlow 4 个容器（frontend/gateway/nginx/redis）、2 个镜像（deer-flow-backend 2.9GB、deer-flow-frontend 3.98GB）、deer-flow_redis-data 卷；docker builder prune -af 释放 1.602GB；移除未使用的 deer-flow/1panel 等网络；清理 /tmp 中旧部署包。根盘由 36G/40G（94%）降至 28G/40G（74%，可用 10G）。1Panel systemd 服务 inactive，未卸载。self_backend/self_frontend/self_postgres/octop 均正常，self.liushihao.top 200。
- 已完成：每周技能文档与 Octop 知识库同步。新增 `scripts/sync_skill_kb.py`（本地生成 + 上传 + 远端执行）与 `scripts/sync_octop_kb.py`（容器内按文件名更新/创建知识库文档并回读校验）；`gen_skill_docs.py` 生成 194 个 API 路由、46 张表、33 个页面、9 个数据集、35 个权限模块、9 个 MCP 工具。Octop 知识库 D1G6HF 共 7 篇文档全部校验 ok（updated 0 / skipped 7）。提交 `d920f08`。已创建每周定时任务（周五 22:00 Asia/Shanghai）自动执行。
- 已完成：主机管理（`/hosts`，管理员菜单「主机管理」）。后端 `backend/app/models/host.py`（`sys_host`、`sys_host_command_log`）、`backend/app/api/v1/hosts.py`（CRUD、测试连接、实时指标、远程命令、命令日志，paramiko SSH，linux/windows 采集，凭据 Fernet 加密），依赖新增 `paramiko>=3.4.0`；前端 `views/hosts/index.vue` + `api/hosts/index.ts` + 路由模块。已验证腾讯云服务器主机（id=1，ubuntu SSH key）：测试连接、指标自刷新、图表、编辑留空密钥、远程命令 `uptime` 均正常。
- 待办：补充用户 Windows 电脑主机（需提供地址/用户名/认证方式或是否可通过 SSH）；知识库体系进一步迁移到 self（当前以 self skills 为源同步到 Octop KB）；Windows 主机采集/命令尚未实机验证。
