# AI 接口文档

- 统一前缀：`/api/v1/ai`
- 统一响应：`{ "code": 0, "data": ..., "message": "ok" }`，`code != 0` 表示业务失败
- 鉴权：除登录外全部接口需要 `Authorization: Bearer <accessToken>`
- 线上访问：前端同源走 `/api/ai/...`，nginx 会重写为 `/api/v1/ai/...`

> 说明：下文的 `BASE` 指 `http://self.example.com`（或 `http://127.0.0.1:8000` 直连后端）。

---

## 0. 登录拿 Token

```bash
TOKEN=$(curl -s -X POST $BASE/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"<ADMIN_PASSWORD>"}' \
  | grep -o '"accessToken":"[^"]*"' | cut -d'"' -f4)
```

---

## 1. 服务商 / API Key

### 1.1 列表 `GET /ai/providers`

```bash
curl -s $BASE/api/v1/ai/providers -H "Authorization: Bearer $TOKEN"
```

```json
{
  "code": 0,
  "data": [
    {
      "id": 1,
      "name": "本地 Qwen3-8B",
      "baseUrl": "http://127.0.0.1:11434",
      "apiKeyMask": "sk-live-3a****06ac",
      "model": "qwen3-8b",
      "enabled": true,
      "isDefault": true,
      "remark": "llama.cpp 部署",
      "createTime": "2026-11-17 17:32:00"
    }
  ],
  "message": "操作成功"
}
```

### 1.2 新增 `POST /ai/providers`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| name | string | 是 | 唯一名称 |
| baseUrl | string | 否 | 默认 `http://127.0.0.1:11434`，**不带 /v1** |
| apiKey | string | 是 | 上游密钥 |
| model | string | 否 | 默认 `qwen3-8b` |
| isDefault | bool | 否 | 设为默认，会自动取消其他默认 |
| enabled | bool | 否 | 默认 true |
| remark | string | 否 | 备注 |

```bash
curl -s -X POST $BASE/api/v1/ai/providers \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"本地 Qwen3-8B","baseUrl":"http://127.0.0.1:11434","apiKey":"sk-live-xxx","model":"qwen3-8b","isDefault":true}'
```

### 1.3 修改 `PUT /ai/providers/{id}`

字段同上；`apiKey` 传空表示不修改。

### 1.4 删除 `DELETE /ai/providers/{id}`

### 1.5 设为默认 `POST /ai/providers/{id}/default`

### 1.6 连通性测试 `POST /ai/providers/{id}/test`

会真发一次 32 token 的请求，并写入用量的 `test` 场景。

```bash
curl -s -X POST $BASE/api/v1/ai/providers/1/test \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"prompt":"你好","model":"qwen3-8b"}'
```

```json
{
  "code": 0,
  "data": {
    "ok": true,
    "latencyMs": 860,
    "reply": "你好！我是本地部署的 AI 助手。",
    "model": "qwen3-8b",
    "usage": { "prompt_tokens": 12, "completion_tokens": 18, "total_tokens": 30 }
  },
  "message": "连接成功"
}
```

失败时返回 `code: 5001`，`message` 里带上游错误片段。

---

## 2. 全局配置

### 2.1 读取 `GET /ai/config`

```json
{
  "code": 0,
  "data": {
    "systemPrompt": "你是一个乐于助人的助手。",
    "model": "qwen3-8b",
    "temperature": 0.8,
    "topP": 0.95,
    "topK": 40,
    "minP": 0.05,
    "repeatPenalty": 1.1,
    "repeatLastN": 256,
    "maxTokens": 512,
    "stream": true,
    "extra": {}
  },
  "message": "操作成功"
}
```

首次访问若无记录会自动创建默认行。

### 2.2 保存 `PUT /ai/config`

只传需要改的字段即可（驼峰命名，与上表一致）。

```bash
curl -s -X PUT $BASE/api/v1/ai/config \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"temperature":0.6,"maxTokens":1024}'
```

---

## 3. 对话

### 3.1 非流式 `POST /ai/chat`

| 字段 | 类型 | 说明 |
|---|---|---|
| content | string | 本轮用户输入，必填 |
| conversationId | int | 传了则续聊该会话，不传则新建 |
| providerId | int | 指定服务商，不传用默认 |
| model | string | 覆盖模型 |
| systemPrompt | string | 覆盖系统提示词（不落库） |
| history | array | 无 conversationId 时可传入的历史 `[{role,content}]` |
| overrides | object | 覆盖 temperature/topP/topK/minP/repeatPenalty/repeatLastN/maxTokens |

```bash
curl -s -X POST $BASE/api/v1/ai/chat \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"content":"用一句话介绍你自己"}'
```

```json
{
  "code": 0,
  "data": {
    "conversationId": 2,
    "content": "我是一个乐于助人、随时准备为您解答问题的智能助手。",
    "model": "qwen3-8b",
    "latencyMs": 1200,
    "usage": {
      "prompt_tokens": 29,
      "completion_tokens": 17,
      "total_tokens": 46
    },
    "providerName": "本地 Qwen3-8B"
  },
  "message": "ok"
}
```

### 3.2 流式 `POST /ai/chat/stream`

同样的请求体，响应 `text/event-stream`：

```
data: {"delta": "你"}
data: {"delta": "好"}
data: {"done": true, "conversationId": 3, "latencyMs": 4152, "usage": {"total_tokens": 112}}
```

- 出错时推 `data: {"error": "..."}` 然后结束
- 流式下上游若不带 `usage`，后端按字符数估算并标记 `estimated: true`
- nginx 对该路径单独配置了 `proxy_buffering off`，否则会攒成一坨才吐出来

```bash
curl -N -X POST $BASE/api/v1/ai/chat/stream \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"content":"讲个笑话"}'
```

---

## 4. 会话

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/ai/conversations` | 当前用户会话列表（最多 100 条） |
| GET | `/ai/conversations/{id}` | 会话详情 + 全部消息 |
| PUT | `/ai/conversations/{id}` | 重命名 `{"title":"xxx"}` |
| DELETE | `/ai/conversations/{id}` | 删除会话及其消息 |

列表返回：

```json
{ "code": 0, "data": [{ "id": 3, "title": "用三句话介绍一下…", "model": "qwen3-8b", "messageCount": 2, "updateTime": "2026-11-17 17:34" }] }
```

---

## 5. 用量

### 5.1 总览 `GET /ai/usage/summary?days=30`

```json
{
  "code": 0,
  "data": {
    "days": 30,
    "total": {
      "requests": 3,
      "promptTokens": 73,
      "completionTokens": 137,
      "totalTokens": 210,
      "avgLatencyMs": 2458,
      "errors": 0
    },
    "byDay": [{ "day": "2026-11-17", "requests": 3, "tokens": 210 }],
    "byModel": [{ "model": "qwen3-8b", "requests": 3, "tokens": 210 }]
  }
}
```

### 5.2 明细 `GET /ai/usage/logs?page=1&pageSize=20`

```json
{
  "code": 0,
  "data": {
    "total": 3,
    "page": 1,
    "pageSize": 20,
    "items": [
      {
        "id": 3,
        "providerName": "本地 Qwen3-8B",
        "model": "qwen3-8b",
        "scene": "chat",
        "promptTokens": 15,
        "completionTokens": 97,
        "totalTokens": 112,
        "latencyMs": 4152,
        "status": "success",
        "errorMsg": null,
        "createTime": "2026-11-17 17:34:58"
      }
    ]
  }
}
```

---

## 6. 错误码约定

| code | 含义 |
|---|---|
| 0 | 成功 |
| 4000 | 参数缺失 / 非法 |
| 4001 | 名称重复 |
| 4002 | 没有可用服务商 |
| 4004 | 资源不存在 |
| 5001 | 连通性测试失败 |
| 5002 | 对话调用上游失败 |
| 5000 | 服务端未捕获异常（全局兜底） |

HTTP 状态码统一 200，错误通过 `code` 表达——与现有接口保持一致。
