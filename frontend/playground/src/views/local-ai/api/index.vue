<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { ElMessage } from 'element-plus';

import { localAiGet, localAiRaw } from '#/api/local-ai';

import { CARD_CLASS } from '../utils';

const method = ref('GET');
const path = ref('/v1/models');
const key = ref('');
const body = ref('');
const sending = ref(false);
const result = ref<{ status: number; statusText: string; text: string; ms: number } | null>(null);
const keys = ref<any[]>([]);
const activeTab = ref('test');

const presets = [
  { label: 'GET /v1/models', path: '/v1/models', method: 'GET' },
  { label: 'POST /v1/chat/completions', path: '/v1/chat/completions', method: 'POST' },
  { label: 'GET /api/me', path: '/api/me', method: 'GET' },
  { label: 'GET /admin/api/overview', path: '/admin/api/overview', method: 'GET' },
  { label: 'GET /ops-api/status', path: '/ops-api/status', method: 'GET' },
];

const pretty = computed(() => {
  if (!result.value) return '';
  try {
    return JSON.stringify(JSON.parse(result.value.text), null, 2);
  } catch {
    return result.value.text;
  }
});

const curlText = computed(() => {
  const parts = ["curl -X " + method.value, "'http://ai.liushihao.top" + (path.value.startsWith('/v1') || path.value.startsWith('/api') || path.value.startsWith('/ops-api') || path.value.startsWith('/admin') ? path.value : path.value) + "'"];
  parts.push("-H 'Authorization: Bearer <你的密钥>'");
  if (method.value !== 'GET') {
    parts.push("-H 'Content-Type: application/json'");
    if (body.value.trim()) parts.push("-d '" + body.value.replace(/'/g, "'\\''") + "'");
  }
  return parts.join(' \\\n  ');
});

const pythonText = computed(() => {
  return [
    'import requests',
    '',
    'resp = requests.' + method.value.toLowerCase() + '(',
    "    'http://ai.liushihao.top" + path.value + "',",
    "    headers={'Authorization': 'Bearer <你的密钥>', 'Content-Type': 'application/json'},",
    ...(method.value === 'GET' ? [] : ['    json=' + (body.value.trim() || '{}') + ',']),
    '    timeout=120,',
    ')',
    'print(resp.status_code)',
    'print(resp.text)',
  ].join('\n');
});

const nodeText = computed(() => {
  return [
    'const resp = await fetch(' + JSON.stringify('http://ai.liushihao.top' + path.value) + ', {',
    '  method: ' + JSON.stringify(method.value) + ',',
    "  headers: { Authorization: 'Bearer <你的密钥>', 'Content-Type': 'application/json' },",
    ...(method.value === 'GET' ? [] : ['  body: ' + JSON.stringify(body.value.trim() || '{}') + ',']),
    '});',
    'console.log(resp.status, await resp.text());',
  ].join('\n');
});

function applyPreset(p: any) {
  path.value = p.path;
  method.value = p.method;
  if (p.path === '/v1/chat/completions') {
    body.value = JSON.stringify(
      { model: 'qwen3-8b', messages: [{ role: 'user', content: '你好' }], stream: false, max_tokens: 128 },
      null,
      2,
    );
  } else {
    body.value = '';
  }
}

async function send() {
  if (!path.value.trim()) return ElMessage.warning('请输入路径');
  if (method.value !== 'GET' && body.value.trim()) {
    try {
      JSON.parse(body.value);
    } catch {
      return ElMessage.warning('请求体不是合法的 JSON');
    }
  }
  sending.value = true;
  result.value = null;
  try {
    result.value = await localAiRaw(path.value.trim(), { method: method.value, body: body.value, key: key.value });
  } catch (e: any) {
    ElMessage.error(e?.message || '请求失败');
  } finally {
    sending.value = false;
  }
}

function copy(text: string) {
  navigator.clipboard?.writeText(text).then(
    () => ElMessage.success('已复制'),
    () => ElMessage.warning('复制失败'),
  );
}

onMounted(async () => {
  applyPreset(presets[0]);
  try {
    const k: any = await localAiGet('/admin/api/keys');
    keys.value = Array.isArray(k) ? k : [];
  } catch {
    keys.value = [];
  }
});
</script>

<template>
  <div class="h-full overflow-y-auto p-4">
    <div class="mb-3">
      <div class="text-lg font-semibold">API 测试</div>
      <div class="text-xs text-gray-400">通过 self 后端代理调试本地 AI 网关接口</div>
    </div>

    <el-tabs v-model="activeTab" class="mb-2">
      <el-tab-pane label="请求调试" name="test">
        <div :class="CARD_CLASS" class="mb-3">
          <div class="mb-2 flex flex-wrap gap-2">
            <el-button v-for="p in presets" :key="p.label" size="small" @click="applyPreset(p)">{{ p.label }}</el-button>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <el-select v-model="method" style="width: 100px">
              <el-option label="GET" value="GET" />
              <el-option label="POST" value="POST" />
              <el-option label="PUT" value="PUT" />
              <el-option label="DELETE" value="DELETE" />
            </el-select>
            <el-input v-model="path" placeholder="/v1/models" style="flex: 1; min-width: 240px" />
            <el-select v-model="key" placeholder="使用管理员身份（可选密钥）" clearable style="width: 220px">
              <el-option label="管理员身份" value="" />
              <el-option v-for="k in keys" :key="k.id" :label="k.name" :value="k.plain" />
            </el-select>
            <el-button type="primary" :loading="sending" @click="send">发送请求</el-button>
          </div>
          <div v-if="method !== 'GET'" class="mt-3">
            <div class="mb-1 text-xs text-gray-400">请求体（JSON）</div>
            <el-input v-model="body" type="textarea" :rows="8" placeholder='{"model":"qwen3-8b","messages":[{"role":"user","content":"你好"}]}' class="font-mono" />
          </div>
        </div>

        <div v-if="result" :class="CARD_CLASS">
          <div class="mb-2 flex flex-wrap items-center gap-2">
            <el-tag :type="result.status >= 200 && result.status < 300 ? 'success' : 'danger'">{{ result.status }} {{ result.statusText }}</el-tag>
            <span class="text-xs text-gray-400">耗时 {{ result.ms }} ms</span>
            <el-button size="small" class="ml-auto" @click="copy(pretty)">复制响应</el-button>
            <el-button size="small" @click="copy(curlText)">复制 cURL</el-button>
          </div>
          <pre class="max-h-[420px] overflow-auto rounded bg-gray-50 p-3 text-xs leading-relaxed dark:bg-gray-800">{{ pretty }}</pre>
        </div>
      </el-tab-pane>

      <el-tab-pane label="调用示例" name="examples">
        <div class="grid gap-3 xl:grid-cols-3">
          <div :class="CARD_CLASS">
            <div class="mb-2 flex items-center"><span class="font-medium">cURL</span><el-button link size="small" class="ml-auto" @click="copy(curlText)">复制</el-button></div>
            <pre class="overflow-auto whitespace-pre-wrap break-all text-xs">{{ curlText }}</pre>
          </div>
          <div :class="CARD_CLASS">
            <div class="mb-2 flex items-center"><span class="font-medium">Python</span><el-button link size="small" class="ml-auto" @click="copy(pythonText)">复制</el-button></div>
            <pre class="overflow-auto whitespace-pre-wrap break-all text-xs">{{ pythonText }}</pre>
          </div>
          <div :class="CARD_CLASS">
            <div class="mb-2 flex items-center"><span class="font-medium">Node.js</span><el-button link size="small" class="ml-auto" @click="copy(nodeText)">复制</el-button></div>
            <pre class="overflow-auto whitespace-pre-wrap break-all text-xs">{{ nodeText }}</pre>
          </div>
        </div>
        <el-alert class="mt-3" type="info" :closable="false" show-icon title="外部调用请使用公网地址 http://ai.liushihao.top 或你配置的网关域名，并携带在「API 密钥」中创建的密钥。" />
      </el-tab-pane>
    </el-tabs>
  </div>
</template>
