# AI 助手模块

## 1. 功能定位

把本地部署的大模型（llama.cpp + `qwen3-8b`）接入现有管理系统，提供四块能力：

| 页面 | 路由 | 作用 |
|---|---|---|
| AI 对话 | `/ai/chat` | 多轮对话，支持流式输出、历史会话 |
| 配置与测试 | `/ai/settings` | 调节对话参数、预览请求体、一键连通性测试 |
| AI 管理 | `/ai/manage` | API Key 增删改查、默认服务商、用量统计与明细 |
| AI 控制台 | `/ai/console` | 以 iframe 嵌入另一台机器上的 AI 管理平台 `http://127.0.0.1:11434/` |

菜单挂在「AI 助手」下，位置在「概览」之后。

## 2. 页面说明

### 2.1 AI 对话 `/ai/chat`

- **左侧**：会话列表，按更新时间倒序；支持新建、点击切换、悬停删除
- **右侧**：消息气泡（用户靠右、AI 靠左）
- **输入**：`Enter` 发送，`Shift + Enter` 换行
- **流式开关**：默认开启，走 `POST /api/ai/chat/stream`（SSE）
- **底部**：显示本次调用的 token 数与延迟

对话会自动落库：新建会话 → 写入 `ai_conversation`，每轮问答写入两条 `ai_message`，同时写一条 `ai_usage`。

### 2.2 配置与测试 `/ai/settings`

可调参数与上游请求体字段一一对应：

| 界面字段 | 请求体字段 | 默认 |
|---|---|---|
| 系统提示词 | `messages[0].content` | 你是一个乐于助人的助手。 |
| 模型 | `model` | qwen3-8b |
| temperature | `temperature` | 0.8 |
| topP | `top_p` | 0.95 |
| topK | `top_k` | 40 |
| minP | `min_p` | 0.05 |
| repeatPenalty | `repeat_penalty` | 1.1 |
| repeatLastN | `repeat_last_n` | 256 |
| maxTokens | `max_tokens` | 512 |
| 流式 | `stream` | 开 |

- 「保存配置」写入 `ai_config`（单行，id=1），对所有用户生效
- 「请求体预览」实时展示等价的 JSON，方便和 curl 对照
- 「发起测试」调用 `POST /api/ai/providers/{id}/test`，返回延迟、回复、usage，并记入用量的 `test` 场景

### 2.3 AI 管理 `/ai/manage`

- **统计卡片**：请求次数、总 Token（输入/输出）、平均延迟、失败数，支持 7/30/90 天切换
- **API Key 表格**：名称、地址、模型、Key（脱敏为 `sk-live-3a****06ac`）、状态、操作
- **操作**：测试（真实调用一次）、编辑、设为默认、删除
- **新增/编辑表单**：名称、服务地址、API Key、模型、备注、是否默认、是否启用
- **按天用量**：横向条形图（纯 CSS）
- **按模型**：请求数 / token 汇总
- **调用明细**：分页表格，含场景（chat/test）、输入输出 token、延迟、状态

### 2.4 AI 控制台 `/ai/console`

- 用 `<iframe>` 嵌入 `http://127.0.0.1:11434/`（另一台机器上的 AI 管理平台）
- 顶部工具栏：目标地址、刷新、新窗口打开
- 目标站点未设置 `X-Frame-Options`，也未做 frame-busting，可正常嵌入
- 若被嵌入方后续加了安全头，页面会白屏，此时用「新窗口打开」兜底

## 3. 数据流

```
浏览器 ──POST /api/ai/chat──> FastAPI ──按 provider.protocol 调上游──> 模型服务
                                  │
                                  ├─ 写 ai_conversation / ai_message
                                  └─ 写 ai_usage（token、延迟、状态）
```

## 3.1 多协议适配（openai / anthropic）

不同厂商的接口协议不一样，`ai_provider.protocol` 决定走哪条：

| protocol | 请求 | 鉴权 | 响应解析 |
|---|---|---|---|
| `openai` | `POST {base}/v1/chat/completions` | `Authorization: Bearer <key>` | `choices[0].message.content` |
| `anthropic` | `POST {base}/v1/messages` | `x-api-key` + `anthropic-version: 2023-06-01` | `content[]` 里 `type=text` 的块 |

适配层在 `app/core/ai_client.py`，对外抹平成 `(text, usage)`。

**anthropic 的三个坑，都在适配层处理了：**

1. `system` 是顶层字段，不能放在 `messages` 数组里 —— 自动拆出来
2. 思考型模型（GLM / doubao）会先输出 `thinking` 块再输出 `text`，且 thinking 也计入 `max_tokens` —— 拼接时只取 `text`，若正文为空会提示调大 `max_tokens`
3. 流式事件的格式是 `content_block_delta`，只有 `delta.type == 'text_delta'` 才是正文，`thinking_delta` 要丢弃

## 3.2 已接入的服务商

| 名称 | 协议 | 地址 | 模型 |
|---|---|---|---|
| 本地 Qwen3-8B | openai | http://127.0.0.1:11434 | qwen3-8b |
| 火山引擎 GLM | anthropic | https://ark.cn-beijing.volces.com/api/coding | glm-5.3-flash（另有 deepseek-v4-1-flash-261017、doubao-seed-evolving） |
| DeepSeek | openai | https://api.deepseek.com | deepseek-chat |

在「AI 管理」里可以增删、设默认、单独测试；「AI 对话」右上角可随时切换服务商和模型。

> 火山 GLM 是思考型模型，响应 7–12 秒属正常（先思考再作答），前端会提示"正在思考…"。

## 4. 权限与安全

- 所有接口都要求登录（`Authorization: Bearer <token>`），复用现有 JWT 体系
- API Key 在数据库中以明文保存，**接口返回一律脱敏**，只暴露前 10 位和后 4 位
- 编辑时 API Key 留空表示不修改
- 会话按 `user_id` 隔离，跨用户不可见（用量统计目前是全量，便于管理员看总账）

## 5. 扩展点

- 多模型切换：`ai_provider` 可存多条，对话时按 `providerId` 选择，不传则用默认
- 参数透传：`ai_config.extra`（JSONB）会合并进请求体，可加 `stop`、`seed` 等上游支持的字段
- 用量计费：`ai_usage` 已记录全部字段，接计费只需补一张价格表
