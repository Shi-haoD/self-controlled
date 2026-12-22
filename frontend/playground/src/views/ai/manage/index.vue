<script lang="ts" setup>
import { onMounted, reactive, ref } from 'vue';

import { message, Modal } from 'ant-design-vue';

import { aiApi, type AiProvider } from '#/api/ai';
import { invalidateAvailableModels } from '#/components/model-picker/use-available-models';

const providers = ref<AiProvider[]>([]);
const loading = ref(false);

// ---------------- 服务商表单 ----------------
const showForm = ref(false);
const editingId = ref<number | null>(null);
const form = reactive({
  name: '',
  baseUrl: 'http://127.0.0.1:11434',
  apiKey: '',
  model: 'qwen3-8b',
  protocol: 'openai',
  remark: '',
  isDefault: false,
  enabled: true,
});

function resetForm() {
  form.name = '';
  form.baseUrl = 'http://127.0.0.1:11434';
  form.apiKey = '';
  form.model = 'qwen3-8b';
  form.protocol = 'openai';
  form.remark = '';
  form.isDefault = false;
  form.enabled = true;
  editingId.value = null;
}

function openCreate() {
  resetForm();
  showForm.value = true;
}

function openEdit(p: AiProvider) {
  editingId.value = p.id;
  form.name = p.name;
  form.baseUrl = p.baseUrl;
  form.apiKey = '';
  form.model = p.model;
  form.protocol = p.protocol || 'openai';
  form.remark = p.remark || '';
  form.isDefault = p.isDefault;
  form.enabled = p.enabled;
  showForm.value = true;
}

async function saveProvider() {
  if (!form.name) return message.warning('请填写名称');
  if (!editingId.value && !form.apiKey) return message.warning('请填写 API Key');
  const body: Record<string, any> = {
    name: form.name,
    baseUrl: form.baseUrl,
    model: form.model,
    protocol: form.protocol,
    remark: form.remark,
    isDefault: form.isDefault,
    enabled: form.enabled,
  };
  if (form.apiKey) body.apiKey = form.apiKey;

  try {
    if (editingId.value) {
      await aiApi.updateProvider(editingId.value, body);
    } else {
      await aiApi.createProvider(body);
    }
    invalidateAvailableModels();
    message.success('保存成功');
    showForm.value = false;
    await loadProviders();
  } catch (e: any) {
    message.error(e?.message || '保存失败');
  }
}

async function removeProvider(p: AiProvider) {
  Modal.confirm({
    title: '确认删除',
    content: `确定删除服务商「${p.name}」吗？`,
    onOk: async () => {
      await aiApi.deleteProvider(p.id);
      invalidateAvailableModels();
      message.success('已删除');
      await loadProviders();
    },
  });
}

async function setDefault(p: AiProvider) {
  await aiApi.setDefaultProvider(p.id);
  invalidateAvailableModels();
  await loadProviders();
}

// ---------------- 测试 ----------------
const testPanel = ref<{ name: string; ok: boolean; latencyMs: number; reply?: string; error?: string } | null>(null);

async function testProvider(p: AiProvider) {
  testPanel.value = { name: p.name, ok: false, latencyMs: 0 };
  try {
    const res = await aiApi.testProvider(p.id, { prompt: 'ping' });
    testPanel.value = {
      name: p.name,
      ok: true,
      latencyMs: res.latencyMs,
      reply: res.reply,
    };
  } catch (e: any) {
    testPanel.value = { name: p.name, ok: false, latencyMs: 0, error: e?.message || String(e) };
  }
  await loadUsage();
}

// ---------------- 用量 ----------------
const days = ref(30);
const summary = ref<any>(null);
const logs = ref<any>({ total: 0, items: [] });
const page = ref(1);
const pageSize = 10;

async function loadProviders() {
  loading.value = true;
  try {
    providers.value = await aiApi.listProviders();
  } finally {
    loading.value = false;
  }
}

async function loadUsage() {
  const [s, l] = await Promise.all([
    aiApi.usageSummary(days.value),
    aiApi.usageLogs({ page: page.value, pageSize }),
  ]);
  summary.value = s;
  logs.value = l;
}

function changeDays(d: number) {
  days.value = d;
  page.value = 1;
  loadUsage();
}

function changePage(p: number) {
  page.value = p;
  loadUsage();
}

onMounted(async () => {
  await loadProviders();
  await loadUsage();
});
</script>

<template>
  <div class="h-full space-y-3 overflow-y-auto p-3">
    <!-- 统计卡片 -->
    <div class="grid grid-cols-4 gap-3">
      <div
        class="rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900"
      >
        <div class="text-xs text-gray-500">请求次数</div>
        <div class="mt-1 text-2xl font-semibold">
          {{ summary?.total?.requests ?? 0 }}
        </div>
        <div class="mt-1 text-xs text-red-500">
          失败 {{ summary?.total?.errors ?? 0 }}
        </div>
      </div>
      <div
        class="rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900"
      >
        <div class="text-xs text-gray-500">总 Tokens</div>
        <div class="mt-1 text-2xl font-semibold">
          {{ summary?.total?.totalTokens ?? 0 }}
        </div>
        <div class="mt-1 text-xs text-gray-400">
          输入 {{ summary?.total?.promptTokens ?? 0 }} / 输出
          {{ summary?.total?.completionTokens ?? 0 }}
        </div>
      </div>
      <div
        class="rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900"
      >
        <div class="text-xs text-gray-500">平均延迟</div>
        <div class="mt-1 text-2xl font-semibold">
          {{ summary?.total?.avgLatencyMs ?? 0 }} <span class="text-sm">ms</span>
        </div>
      </div>
      <div
        class="rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900"
      >
        <div class="text-xs text-gray-500">统计区间</div>
        <div class="mt-2 flex gap-1">
          <button
            v-for="d in [7, 30, 90]"
            :key="d"
            class="rounded border px-2 py-1 text-xs dark:border-gray-600"
            :class="days === d ? 'bg-primary text-white' : ''"
            @click="changeDays(d)"
          >
            {{ d }} 天
          </button>
        </div>
      </div>
    </div>

    <!-- 服务商 -->
    <div
      class="rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900"
    >
      <div class="mb-3 flex items-center justify-between">
        <h3 class="text-base font-medium">API Key / 服务商</h3>
        <button
          class="rounded-md bg-primary px-3 py-1.5 text-sm text-white"
          @click="openCreate"
        >
          + 新增
        </button>
      </div>

      <table class="w-full text-sm">
        <thead class="text-left text-xs text-gray-500">
          <tr>
            <th class="py-2">名称</th>
            <th>地址</th>
            <th>协议</th>
            <th>模型</th>
            <th>Key</th>
            <th>状态</th>
            <th class="text-right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="p in providers"
            :key="p.id"
            class="border-t dark:border-gray-700"
          >
            <td class="py-2">
              {{ p.name }}
              <span
                v-if="p.isDefault"
                class="ml-1 rounded bg-blue-100 px-1 text-xs text-blue-600 dark:bg-blue-900 dark:text-blue-300"
                >默认</span
              >
            </td>
            <td class="text-xs text-gray-500">{{ p.baseUrl }}</td>
            <td>
              <span class="rounded bg-gray-100 px-1 text-xs dark:bg-gray-800">{{ p.protocol }}</span>
            </td>
            <td>{{ p.model }}</td>
            <td class="font-mono text-xs">{{ p.apiKeyMask }}</td>
            <td>
              <span :class="p.enabled ? 'text-green-600' : 'text-gray-400'">
                {{ p.enabled ? '启用' : '停用' }}
              </span>
            </td>
            <td class="space-x-2 text-right text-xs">
              <button class="text-blue-600" @click="testProvider(p)">测试</button>
              <button class="text-blue-600" @click="openEdit(p)">编辑</button>
              <button
                v-if="!p.isDefault"
                class="text-blue-600"
                @click="setDefault(p)"
              >
                设默认
              </button>
              <button class="text-red-500" @click="removeProvider(p)">删除</button>
            </td>
          </tr>
          <tr v-if="providers.length === 0">
            <td colspan="6" class="py-6 text-center text-gray-400">
              还没有服务商，点击右上角「新增」添加 API Key
            </td>
          </tr>
        </tbody>
      </table>

      <!-- 新增/编辑表单 -->
      <div
        v-if="showForm"
        class="mt-4 rounded-md border bg-gray-50 p-3 dark:border-gray-700 dark:bg-gray-800"
      >
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="mb-1 block text-xs text-gray-500">名称 *</label>
            <input
              v-model="form.name"
              class="w-full rounded border bg-transparent p-2 text-sm dark:border-gray-600"
              placeholder="本地 Qwen3-8B"
            />
          </div>
          <div>
            <label class="mb-1 block text-xs text-gray-500">服务地址</label>
            <input
              v-model="form.baseUrl"
              class="w-full rounded border bg-transparent p-2 text-sm dark:border-gray-600"
            />
          </div>
          <div>
            <label class="mb-1 block text-xs text-gray-500">
              API Key {{ editingId ? '（留空则不修改）' : '*' }}
            </label>
            <input
              v-model="form.apiKey"
              type="password"
              class="w-full rounded border bg-transparent p-2 text-sm dark:border-gray-600"
              placeholder="sk-live-..."
            />
          </div>
          <div>
            <label class="mb-1 block text-xs text-gray-500">模型</label>
            <input
              v-model="form.model"
              class="w-full rounded border bg-transparent p-2 text-sm dark:border-gray-600"
            />
          </div>
          <div>
            <label class="mb-1 block text-xs text-gray-500">协议</label>
            <select
              v-model="form.protocol"
              class="w-full rounded border bg-transparent p-2 text-sm dark:border-gray-600"
            >
              <option value="openai">openai（/v1/chat/completions）</option>
              <option value="anthropic">anthropic（/v1/messages）</option>
            </select>
          </div>
          <div class="col-span-2">
            <label class="mb-1 block text-xs text-gray-500">备注</label>
            <input
              v-model="form.remark"
              class="w-full rounded border bg-transparent p-2 text-sm dark:border-gray-600"
            />
          </div>
        </div>
        <div class="mt-3 flex items-center gap-4 text-sm">
          <label class="flex items-center gap-1">
            <input v-model="form.isDefault" type="checkbox" /> 设为默认
          </label>
          <label class="flex items-center gap-1">
            <input v-model="form.enabled" type="checkbox" /> 启用
          </label>
          <div class="ml-auto flex gap-2">
            <button
              class="rounded border px-3 py-1.5 dark:border-gray-600"
              @click="showForm = false"
            >
              取消
            </button>
            <button
              class="rounded bg-primary px-3 py-1.5 text-white"
              @click="saveProvider"
            >
              保存
            </button>
          </div>
        </div>
      </div>

      <!-- 测试结果 -->
      <div
        v-if="testPanel"
        class="mt-3 rounded-md border p-3 text-sm"
        :class="
          testPanel.ok
            ? 'border-green-300 bg-green-50 dark:border-green-800 dark:bg-green-950'
            : 'border-red-300 bg-red-50 dark:border-red-800 dark:bg-red-950'
        "
      >
        <div class="font-medium">
          {{ testPanel.ok ? '✅' : '❌' }} {{ testPanel.name }}
          <span v-if="testPanel.ok" class="text-xs text-gray-500"
            >{{ testPanel.latencyMs }} ms</span
          >
        </div>
        <div class="mt-1 whitespace-pre-wrap text-xs">
          {{ testPanel.reply || testPanel.error }}
        </div>
      </div>
    </div>

    <!-- 按天 / 按模型 -->
    <div class="grid grid-cols-2 gap-3">
      <div
        class="rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900"
      >
        <h3 class="mb-2 text-sm font-medium">按天用量</h3>
        <div class="max-h-48 space-y-1 overflow-y-auto text-xs">
          <div
            v-for="d in summary?.byDay || []"
            :key="d.day"
            class="flex items-center gap-2"
          >
            <span class="w-20 text-gray-500">{{ d.day }}</span>
            <div class="h-2 flex-1 rounded bg-gray-100 dark:bg-gray-800">
              <div
                class="h-2 rounded bg-primary"
                :style="{
                  width: `${Math.min(100, (d.tokens / Math.max(1, summary?.total?.totalTokens || 1)) * 100)}%`,
                }"
              ></div>
            </div>
            <span class="w-16 text-right">{{ d.tokens }}</span>
          </div>
          <div v-if="!summary?.byDay?.length" class="py-4 text-center text-gray-400">
            暂无数据
          </div>
        </div>
      </div>

      <div
        class="rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900"
      >
        <h3 class="mb-2 text-sm font-medium">按模型</h3>
        <div class="max-h-48 space-y-1 overflow-y-auto text-xs">
          <div
            v-for="m in summary?.byModel || []"
            :key="m.model"
            class="flex justify-between border-b py-1 dark:border-gray-800"
          >
            <span>{{ m.model }}</span>
            <span class="text-gray-500"
              >{{ m.requests }} 次 / {{ m.tokens }} tokens</span
            >
          </div>
          <div v-if="!summary?.byModel?.length" class="py-4 text-center text-gray-400">
            暂无数据
          </div>
        </div>
      </div>
    </div>

    <!-- 明细 -->
    <div
      class="rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900"
    >
      <h3 class="mb-2 text-sm font-medium">调用明细</h3>
      <table class="w-full text-xs">
        <thead class="text-left text-gray-500">
          <tr>
            <th class="py-2">时间</th>
            <th>服务商</th>
            <th>模型</th>
            <th>场景</th>
            <th class="text-right">输入</th>
            <th class="text-right">输出</th>
            <th class="text-right">延迟</th>
            <th>状态</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="r in logs.items"
            :key="r.id"
            class="border-t dark:border-gray-800"
          >
            <td class="py-1.5">{{ r.createTime }}</td>
            <td>{{ r.providerName }}</td>
            <td>{{ r.model }}</td>
            <td>{{ r.scene }}</td>
            <td class="text-right">{{ r.promptTokens }}</td>
            <td class="text-right">{{ r.completionTokens }}</td>
            <td class="text-right">{{ r.latencyMs }} ms</td>
            <td>
              <span :class="r.status === 'success' ? 'text-green-600' : 'text-red-500'">
                {{ r.status }}
              </span>
            </td>
          </tr>
          <tr v-if="!logs.items?.length">
            <td colspan="8" class="py-6 text-center text-gray-400">暂无记录</td>
          </tr>
        </tbody>
      </table>
      <div class="mt-3 flex items-center justify-between text-xs text-gray-500">
        <span>共 {{ logs.total }} 条</span>
        <div class="flex gap-2">
          <button
            class="rounded border px-2 py-1 disabled:opacity-40 dark:border-gray-600"
            :disabled="page <= 1"
            @click="changePage(page - 1)"
          >
            上一页
          </button>
          <span>第 {{ page }} 页</span>
          <button
            class="rounded border px-2 py-1 disabled:opacity-40 dark:border-gray-600"
            :disabled="page * pageSize >= logs.total"
            @click="changePage(page + 1)"
          >
            下一页
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
