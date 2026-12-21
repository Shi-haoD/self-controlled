# Self ai-runtime (octop-harness 1.0.15)

Self 的独立、仅内网的 AI 运行时：用真正的 `octop-harness.HarnessAgent` 执行一轮对话，
通过 Self 自己的 OpenAI-compatible 模型网关取模型输出，并通过 run 级 MCP 工具网关调用 Self 工具。
**本服务不实现业务工具、不保存 provider 密钥、不接入 Octop 控制面/JWT。**

状态：本地 12 个端到端测试通过（真 HarnessAgent + fake OpenAI SSE + 真 FastMCP）。
Dockerfile 已提供，但本次 Spike 环境未执行 `docker build`；镜像体积/内存仍须构建后实测。

## Files

```text
Dockerfile, requirements.txt, requirements-dev.txt, .dockerignore, README.md
OCTOP_HARNESS_LICENSE, NOTICE.md
app/main.py      FastAPI 路由 + service bearer + SSE 包装
app/schemas.py   RunRequest 严格校验（extra=forbid）
app/runner.py    每 run 新建 HarnessAgent、事件归一、限额、取消、清理
app/registry.py  进程内 runId -> ActiveRun / cancel
app/config.py    环境变量、真实 importlib.metadata 版本
tests/           fake Self 模型/MCP 网关 + real HarnessAgent 端到端测试
```

## Environment

| 变量 | 必填 | 默认 / 含义 |
|---|---|---|
| `SC_AI_RUNTIME_TOKEN` | 是 | 调用方（Self backend）访问本服务 `Authorization: Bearer` 的 service token；未设置时应用导入即失败 |
| `SELF_API_BASE` | 否 | `http://backend:8000`；模型/MCP 回调都相对于它，不允许尾部 `/` 重复（代码会 rstrip） |
| `SC_AI_RUNTIME_WORKSPACE_ROOT` | 否 | `/data/workspaces`；每 run 在其下创建独立目录 |

`runToken` 是每次 run 的能力令牌，只由请求提供，用于本 run 的模型网关与 MCP 回调；不是上面的 service token，且绝不会写入日志。
`SELF_API_BASE` 必须来自可信环境；**客户端提供的 runToken 会作为 Bearer 发往该地址**。

本地启动（Python 3.12）：

```powershell
cd ai-runtime
python -m pip install -r requirements-dev.txt
$env:SC_AI_RUNTIME_TOKEN='dev-service-token'
python -m uvicorn app.main:app --host 127.0.0.1 --port 8091 --workers 1
```

镜像 / compose：把 `ai-runtime` 仅加入 Self 内部网络（如 `self_network`），不要 publish 8091、不要接 nginx 公网。
Self backend 设 `SC_AI_RUNTIME_URL=http://ai-runtime:8091` 和 `SC_AI_RUNTIME_TOKEN=…`；两者共享 service token。
建议初始 `mem_limit: 512m`、约 1 CPU、单 replica。不要挂载 `docker.sock` 或宿主机敏感目录；B 阶段无需任何卷（除非为 `/data/workspaces` 提供临时卷）。

```bash
docker build -t self-ai-runtime:local ./ai-runtime
docker run --rm --network self_network -e SC_AI_RUNTIME_TOKEN=dev-service-token -e SELF_API_BASE=http://backend:8000 self-ai-runtime:local
```

镜像基于 `python:3.12-slim`，uid/gid 10001 非 root；`requirements.txt` 是 base（无 extras、无 Octop 平台）闭包 95 个发行包的精确固定。
`python:3.12-slim` 是浮动 tag，生产可改为 digest 固定。未做镜像扫描/体积测量；本地 Windows 安装闭包 88.9 MB（含 win32-only），Linux 估计约 70 MB，镜像可能是 250–400 MB 量级（需实测）。

## HTTP contract

除 `GET /healthz` 外，**所有**请求必须带 `Authorization: Bearer <SC_AI_RUNTIME_TOKEN>`；缺/错返回 401。
没有公开 docs/OpenAPI 路由。校验失败 422；同 `runId` 同时活跃返回 409。

### GET /healthz（无 auth）

```json
{"status":"ok","engine":"octop-harness","engineVersion":"1.0.15","service":"self-ai-runtime"}
```

`engineVersion` 来自 `importlib.import_module('octop_harness')` + `importlib.metadata.version('octop-harness')`，没有硬编码。

### POST /v1/runs

```json
{
  "runToken": "<per-run capability token>",
  "runId": 123, "userId": 7, "traceId": "trace-...",
  "modelAlias": "self-runtime",
  "systemPrompt": "<optional instruction>",
  "messages": [{"role":"user","content":"..."},{"role":"assistant","content":"..."}],
  "allowedTools": ["project_overview"],
  "maxModelRounds": 4, "maxToolCalls": 8, "timeoutSeconds": 300
}
```

- 必需字段：`runToken, runId, userId, traceId`；`runId/userId > 0`；`traceId` 非空且无控制字符。
- `modelAlias` 默认 `self-runtime`；`systemPrompt` 可空/可省；`messages` 只能是 `role: user|assistant`，仅 `role+content` 两字段（不接收 system/tool 消息）；`allowedTools` 默认 `[]`。
- `allowedTools` 是**不带** `self_` 前缀的 Self 工具名；`self_` 前缀会被 422 拒绝。结果去重。`maxModelRounds>=1` 默认 4；`maxToolCalls>=0` 默认 8；`timeoutSeconds>=1` 默认 300，覆盖从 run 开始起包括 HarnessAgent 构造在内的整个 run。
- 请求体 `extra=forbid`：拼错的字段会被拒绝，避免悄悄扩大权限。

响应是 `text/event-stream`，每次 `data: <压缩 JSON>\n\n`；无 `[DONE]` 标记。事件：

```text
{"type":"started","engine":"octop-harness","engineVersion":"1.0.15","traceId":"trace-..."}
{"type":"delta","delta":"<text>"}
{"type":"usage","inputTokens":11,"outputTokens":3,"totalTokens":14,"cachedInputTokens":0}
{"type":"error","message":"..."}
{"type":"done","status":"success","finishReason":"complete"}
```

- `started` 在校验/注册后、HarnessAgent 构造**前**发出（构造约 6 秒，期间只有 SSE heartbeat 由代理另定）。
- `usage` 是**每次模型调用的增量**，一条 `usage` 事件对应一次模型轮次；调用方自行累加。本服务不追加最终累积 usage。
- 正常流自然结束且至少一次 model usage → 仅 `done` (`status: success`, `finishReason: complete`)。
- 任何失败之前发出一个 `error`，最后一个事件一定是 `done`：`status:error` 且 `finishReason` 为 `limit`（模型轮次/工具调用额度用尽）、`timeout`、或 `error`（异常/取消）。取消的 finishReason 仍是 `error`。
- 原始 `state_snapshot/state_update/reasoning/tool_call_chunk/tool_result` 等不转发；工具审计由 Self MCP/模型网关负责。

### POST /v1/runs/{runId}/cancel

带 service auth；查进程内活跃 run，调用 HarnessAgent.cancel(threadId) 并返回 `{"ok":true}`。不存在/已结束同样 200，幂等。

## Runtime internals / security boundary

每次 `POST /v1/runs` 都新建 HarnessAgent（不复用），核心配置在 `app/runner.py:build_harness_config`：

```python
ProviderConfig(id='selfgw', base_url=f'{SELF_API_BASE}/api/v1/ai/internal/runtime/model/v1',
               api_key=runToken, stream_usage=True, models=[ModelConfig(id=modelAlias, context_window=100000, max_output_tokens=4096)])
default_model='selfgw/' + modelAlias
mcp_server_configs={'self': {'transport': 'streamable_http',
    'url': f'{SELF_API_BASE}/api/v1/ai/internal/runtime/mcp', 'headers': {'Authorization': f'Bearer {runToken}'}}}
```

调用 `agent.stream(ChatRequest(messages=[role/content...], thread_id=<uuid>, mcp_servers=['self'], skills=[], allowed_tools=['self_'+name...]))`。本服务只使用 OpenAI chat completions 协议（`/chat/completions`，含 `tools`、流式 tool_calls、`stream_options.include_usage`）。

- **工具授权 fail-closed**：`allowed_tools` 总是显式传入（即使空列表），只含本次 `self_<allowedTools>`；`tools_disabled` 再禁用内置文件系统/执行/网页/桌面等工具作纵深防御。模型伪造 builtin 调用会被 Harness 的 ToolsFilterMiddleware 拒绝，不执行；但模型仍可能看到拒绝的 ToolMessage 后继续。安全决定仍以 Self 网关每次校验为准。
- 禁用 memory/session_log/todos/web_search/pii/media_offload/summarization/model_retry/subagents/acp/team/ask_user/tool_guard/bootstrap；`backend={'type':'state'}`, `checkpointer=False`, `default_timezone='Asia/Shanghai'`。
- 无跨 run 持久化：Self 每次传历史 `messages`；`thread_id` 为新 uuid，仅用于本次 stream/cancel。
- workspace = `<root>/<userId>/run-<runId>-<thread_id[:12]>`，绝对路径、每 run 独立。结束后 `rmtree`，空 userId 父目录尽力 rmdir。构造中途被取消/超时时，同步构造函数不可中断：后台等构造完，`agent.cancel`+`aclose` 后再释放 run slot / 清目录。
- `_pump` 是唯一迭代/关闭 `agent.stream()` 的 asyncio task；SSE request generator 只消费 queue。这样客户端断开触发 FastAPI generator cancel 时不会跨 Task 重置 Harness 的 `session_header_scope` ContextVar。取消/断开在 finally 中 shield 清理，仍受时限和异步清理兜底。
- active registry 是**进程内**内存态；必须 `--workers 1`，多 replica 时 Self 的 cancel 必须粘到持有 run 的实例（或后续外置 registry/队列）。当前无跨重启恢复。
- 错误文本会 redact runToken/Bearer/api_key 并截到 1000 字符；请不要在日志额外打印请求体/token。
- 工具调用限额：按 `tool_call_chunk` 的非空 `id`（并用 `tool_result.tool_call_id` 去重）统计唯一调用；超过 `maxToolCalls` 立即 cancel。模型轮次按 `usage` 事件数量计；超过 `maxModelRounds` 也立即 cancel。到限时可能已发出模型/tool 请求，由网关拒绝/审计。

## Known limitations / risks

- **取消是协作式、非事务**：HarnessAgent.cancel 很快结束本地 stream，但已经派发给 MCP/模型上游的请求不会自动中止。上游网关必须读自己 DB 的 run 状态（running/cancel 标记/token expiry/用户权限）并拒绝迟到请求；有副作用的工具不能依赖客户端取消。B 阶段只开只读工具。
- 每 run 新 HarnessAgent 实测冷构造约 6.2–7.5 秒；token 位于构造时固定的 MCP headers / provider api_key，因此不能安全复用同一个 agent 跨 run。
- 本地同进程 spike：HarnessAgent 构造前 RSS≈120 MB → 构造后≈181 MB → 多轮后≈189 MB；aclose 后未回落。数值来自 Windows 进程 peak_wset，不是 Docker cgroup。`mem_limit:512m` 是起点，上生产前必须压测。
- 流式 chat + runtime 回调 MCP 需要在同一单 worker asyncio loop 下承受并发；自旋/长工具会占住请求。尚无真实 provider、Postgres、多 replica、LLM 超时/runtime crash 的恢复测试。
- 单 run slot 直到清理完成才释放；构造中取消需等后台 build 完毕（实测约数秒），期间重复 runId 是 409。
- 仅测 fake OpenAI-compatible（chat completions）与真 FastMCP；未测 Anthropic/Responses API、真实 provider key、Docker build、镜像大小/漏洞扫描。依赖固定在 Linux CPython 3.12 x86_64 的当前测试环境；换架构须重新验证 wheel。
- `SELF_API_BASE` 必须可信且在内网；模型网关与 MCP 网关由 Self 实现并负责 run token/用户权限/只读策略校验。runtime 不替代网关鉴权。

## Tests / measured evidence

在当前 Windows Spike 环境用现成 venv（octop-harness 1.0.15, fastapi 0.138.2, uvicorn 0.49.0, pydantic 2.13.4, httpx 0.28.1, mcp 1.28.1, langchain-openai 1.3.3, pytest 9.1.1）：

```powershell
$env:PYTHONUTF8='1'
C:\Users\lsh99\Documents\deepseek-harness\default-workspace\octop-src\.venv\Scripts\python.exe -m pytest tests/test_runtime.py -q -s
# 12 passed, 14 warnings in 45.53s
```

测试启动真实 uvicorn + 真 HarnessAgent，只把 Self 两个上游用本地 FastMCP streamable HTTP / fake OpenAI SSE 代替，检查：健康检查版本；service auth 与严格校验；真流 delta/增量 usage；allowed MCP tool 成功与授权头；builtin 与未授权工具不执行；模型轮次/工具次数限额；timeout（含构造耗时，10.05s 量级离场）；MCP 慢工具时取消（约 0.03s 返回）；未知 run 取消幂等；构造中客户端断开清理（约 0.72s）；重复 active runId 409。

测试重点是连接断开/取消后释放 active slot 与工作目录；本地集成环境未跑 Docker。
