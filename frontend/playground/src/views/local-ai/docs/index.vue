<script lang="ts" setup>
import { CARD_CLASS } from '../utils';

const base = 'http://ai.liushihao.top';

const endpoints = [
  { method: 'POST', path: '/v1/chat/completions', desc: 'OpenAI 兼容对话接口，支持 stream 流式输出', scope: 'chat' },
  { method: 'GET', path: '/v1/models', desc: '列出当前可用模型', scope: 'models' },
  { method: 'GET', path: '/api/me', desc: '查询当前密钥信息、余额与今日用量', scope: '任意有效密钥' },
  { method: 'GET', path: '/api/me/usage', desc: '查询当前密钥近 14 天用量', scope: '任意有效密钥' },
  { method: 'GET', path: '/api/sessions', desc: '查询对话会话列表', scope: '登录会话 / 管理员' },
  { method: 'POST', path: '/api/sessions', desc: '保存对话会话', scope: '登录会话 / 管理员' },
  { method: 'GET', path: '/api/sessions/{id}', desc: '读取单个会话', scope: '登录会话 / 管理员' },
  { method: 'DELETE', path: '/api/sessions/{id}', desc: '删除会话', scope: '登录会话 / 管理员' },
];

const errors = [
  { code: '401 unauthorized', text: '未授权：缺少或无效的 API 密钥 / 登录已过期' },
  { code: '403 forbidden_scope', text: '当前密钥没有访问该接口的权限范围' },
  { code: '404 not_found', text: '接口或资源不存在' },
  { code: '429 rate_limited', text: '超过每分钟限流，请稍后重试' },
  { code: '余额不足', text: '密钥余额不足，请在「API 密钥」页充值或联系管理员' },
  { code: '502 bad_gateway', text: '上游推理引擎不可用，请检查引擎是否启动' },
];

const curlChat = `curl ${base}/v1/chat/completions \\
  -H "Authorization: Bearer sk-live-你的密钥" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "qwen3-8b",
    "messages": [{"role": "user", "content": "用一句话介绍你自己"}],
    "stream": false,
    "max_tokens": 256,
    "temperature": 0.7
  }'`;

const pythonChat = `import requests

resp = requests.post(
    "${base}/v1/chat/completions",
    headers={
        "Authorization": "Bearer sk-live-你的密钥",
        "Content-Type": "application/json",
    },
    json={
        "model": "qwen3-8b",
        "messages": [{"role": "user", "content": "用一句话介绍你自己"}],
        "stream": False,
        "max_tokens": 256,
    },
    timeout=120,
)
data = resp.json()
print(data["choices"][0]["message"]["content"])`;

const nodeChat = `const resp = await fetch("${base}/v1/chat/completions", {
  method: "POST",
  headers: {
    Authorization: "Bearer sk-live-你的密钥",
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    model: "qwen3-8b",
    messages: [{ role: "user", content: "用一句话介绍你自己" }],
    stream: false,
    max_tokens: 256,
  }),
});
const data = await resp.json();
console.log(data.choices[0].message.content);`;
</script>

<template>
  <div class="h-full overflow-y-auto p-4">
    <div class="mb-3">
      <div class="text-lg font-semibold">使用文档</div>
      <div class="text-xs text-gray-400">本地 AI 网关的接入方式、接口与错误码</div>
    </div>

    <div :class="CARD_CLASS" class="mb-3">
      <div class="mb-2 font-medium">快速开始</div>
      <ol class="list-decimal space-y-1 pl-5 text-sm leading-relaxed">
        <li>在「API 密钥」页新建一个密钥，记下明文（只显示一次，请妥善保存）。</li>
        <li>使用 OpenAI 兼容协议调用 <code class="rounded bg-gray-100 px-1 dark:bg-gray-800">{{ base }}/v1/chat/completions</code>。</li>
        <li>把模型的 <code class="rounded bg-gray-100 px-1 dark:bg-gray-800">model</code> 填为当前加载的模型名（在「模型信息」页查看）。</li>
        <li>需要流式输出时把 <code class="rounded bg-gray-100 px-1 dark:bg-gray-800">stream</code> 设为 <code>true</code>，按 SSE 逐行解析 <code>data:</code>。</li>
      </ol>
    </div>

    <div class="mb-3 grid gap-3 xl:grid-cols-2">
      <div :class="CARD_CLASS">
        <div class="mb-2 font-medium">对话接口示例 · cURL</div>
        <pre class="overflow-auto whitespace-pre-wrap break-all rounded bg-gray-50 p-2 text-[11px] dark:bg-gray-800">{{ curlChat }}</pre>
      </div>
      <div class="space-y-3">
        <div :class="CARD_CLASS">
          <div class="mb-2 font-medium">Python</div>
          <pre class="overflow-auto whitespace-pre-wrap break-all rounded bg-gray-50 p-2 text-[11px] dark:bg-gray-800">{{ pythonChat }}</pre>
        </div>
        <div :class="CARD_CLASS">
          <div class="mb-2 font-medium">Node.js</div>
          <pre class="overflow-auto whitespace-pre-wrap break-all rounded bg-gray-50 p-2 text-[11px] dark:bg-gray-800">{{ nodeChat }}</pre>
        </div>
      </div>
    </div>

    <div :class="CARD_CLASS" class="mb-3">
      <div class="mb-2 font-medium">接口列表</div>
      <el-table :data="endpoints" size="small">
        <el-table-column label="方法" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.method === 'GET' ? 'success' : row.method === 'DELETE' ? 'danger' : 'primary'" effect="plain">{{ row.method }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="路径" min-width="200">
          <template #default="{ row }"><code class="text-xs">{{ row.path }}</code></template>
        </el-table-column>
        <el-table-column prop="desc" label="说明" min-width="220" />
        <el-table-column prop="scope" label="权限" width="140" />
      </el-table>
    </div>

    <div class="mb-3 grid gap-3 xl:grid-cols-2">
      <div :class="CARD_CLASS">
        <div class="mb-2 font-medium">鉴权与权限范围</div>
        <ul class="list-disc space-y-1 pl-5 text-sm leading-relaxed">
          <li>请求头 <code class="rounded bg-gray-100 px-1 dark:bg-gray-800">Authorization: Bearer &lt;密钥&gt;</code>，也兼容 <code>X-API-Key</code>。</li>
          <li><b>chat</b>：调用 /v1/chat/completions 对话。</li>
          <li><b>models</b>：读取模型列表。</li>
          <li><b>usage</b>：查询用量与密钥信息。</li>
          <li><b>ops</b>：访问运维接口（谨慎授予）。</li>
          <li>密钥可设置日 Token 限额、余额与过期时间；余额按 Token 用量计费。</li>
        </ul>
      </div>
      <div :class="CARD_CLASS">
        <div class="mb-2 font-medium">流式输出（SSE）</div>
        <ul class="list-disc space-y-1 pl-5 text-sm leading-relaxed">
          <li>请求设置 <code>stream: true</code>，响应类型为 <code>text/event-stream</code>。</li>
          <li>每行以 <code>data:</code> 开头，内容为 JSON，文本在 <code>choices[0].delta.content</code>。</li>
          <li>以 <code>data: [DONE]</code> 结束。</li>
          <li>若 nginx 代理包含 SSE，需要关闭缓冲（<code>X-Accel-Buffering: no</code>），并适当增大代理超时。</li>
        </ul>
      </div>
    </div>

    <div :class="CARD_CLASS">
      <div class="mb-2 font-medium">常见错误</div>
      <el-table :data="errors" size="small">
        <el-table-column label="错误" width="200">
          <template #default="{ row }"><code class="text-xs text-rose-600">{{ row.code }}</code></template>
        </el-table-column>
        <el-table-column prop="text" label="说明" />
      </el-table>
    </div>
  </div>
</template>
