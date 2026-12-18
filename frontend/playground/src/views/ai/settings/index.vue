<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { message } from 'ant-design-vue';

import { aiApi, type AiConfig, type AiProvider } from '#/api/ai';

const loading = ref(false);
const saving = ref(false);
const providers = ref<AiProvider[]>([]);
const providerId = ref<number | undefined>();
const cfg = ref<AiConfig>({
  systemPrompt: '你是一个乐于助人的助手。',
  model: 'qwen3-8b',
  temperature: 0.8,
  topP: 0.95,
  topK: 40,
  minP: 0.05,
  repeatPenalty: 1.1,
  repeatLastN: 256,
  maxTokens: 512,
  stream: true,
});

const testPrompt = ref('你好，请用一句话介绍你自己。');
const testing = ref(false);
const testResult = ref<any>(null);
const testError = ref('');

const currentProvider = computed(() =>
  providers.value.find((p) => p.id === providerId.value),
);

const payloadPreview = computed(() =>
  JSON.stringify(
    {
      model: cfg.value.model,
      messages: [
        { role: 'system', content: cfg.value.systemPrompt },
        { role: 'user', content: testPrompt.value },
      ],
      temperature: cfg.value.temperature,
      top_p: cfg.value.topP,
      top_k: cfg.value.topK,
      min_p: cfg.value.minP,
      repeat_penalty: cfg.value.repeatPenalty,
      repeat_last_n: cfg.value.repeatLastN,
      max_tokens: cfg.value.maxTokens,
      stream: false,
    },
    null,
    2,
  ),
);

async function load() {
  loading.value = true;
  try {
    const [list, config] = await Promise.all([
      aiApi.listProviders(),
      aiApi.getConfig(),
    ]);
    providers.value = list;
    cfg.value = { ...cfg.value, ...config };
    const def = list.find((p) => p.isDefault) || list[0];
    providerId.value = def?.id;
  } catch (e: any) {
    message.error(e?.message || '加载配置失败');
  } finally {
    loading.value = false;
  }
}

async function save() {
  if (saving.value) return;
  saving.value = true;
  try {
    await aiApi.saveConfig({ ...cfg.value });
    message.success('配置已保存');
  } catch (e: any) {
    message.error(e?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function runTest() {
  if (!providerId.value) {
    message.warning('请先在 AI 管理里添加一个服务商');
    return;
  }
  testing.value = true;
  testError.value = '';
  testResult.value = null;
  try {
    testResult.value = await aiApi.testProvider(providerId.value, {
      prompt: testPrompt.value,
      model: cfg.value.model,
    });
  } catch (e: any) {
    testError.value = e?.message || String(e);
  } finally {
    testing.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div
    v-loading="loading"
    class="ai-settings-page flex h-full min-w-0 gap-3 overflow-y-auto p-3"
  >
    <!-- 参数区 -->
    <div
      class="ai-settings-main min-w-0 flex-1 rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900"
    >
      <h3 class="mb-3 text-base font-medium">对话参数</h3>

      <label class="mb-1 block text-xs text-gray-500">服务商</label>
      <select
        v-model="providerId"
        class="mb-3 w-full rounded-md border bg-transparent p-2 text-sm dark:border-gray-600"
      >
        <option v-for="p in providers" :key="p.id" :value="p.id">
          {{ p.name }}（{{ p.model }}）
        </option>
        <option v-if="providers.length === 0" :value="undefined">
          暂无服务商，请先到「AI 管理」添加
        </option>
      </select>

      <label class="mb-1 block text-xs text-gray-500">系统提示词</label>
      <textarea
        v-model="cfg.systemPrompt"
        rows="3"
        class="mb-3 w-full resize-none rounded-md border bg-transparent p-2 text-sm dark:border-gray-600"
      ></textarea>

      <label class="mb-1 block text-xs text-gray-500">模型</label>
      <input
        v-model="cfg.model"
        class="mb-3 w-full rounded-md border bg-transparent p-2 text-sm dark:border-gray-600"
      />

      <div class="grid grid-cols-2 gap-3">
        <div v-for="item in [
          { k: 'temperature', label: 'temperature', min: 0, max: 2, step: 0.05 },
          { k: 'topP', label: 'top_p', min: 0, max: 1, step: 0.01 },
          { k: 'topK', label: 'top_k', min: 0, max: 200, step: 1 },
          { k: 'minP', label: 'min_p', min: 0, max: 1, step: 0.01 },
          { k: 'repeatPenalty', label: 'repeat_penalty', min: 0, max: 3, step: 0.05 },
          { k: 'repeatLastN', label: 'repeat_last_n', min: 0, max: 2048, step: 16 },
          { k: 'maxTokens', label: 'max_tokens', min: 1, max: 8192, step: 16 },
        ]" :key="item.k">
          <label class="mb-1 block text-xs text-gray-500">{{ item.label }}</label>
          <input
            v-model.number="(cfg as any)[item.k]"
            type="number"
            :min="item.min"
            :max="item.max"
            :step="item.step"
            class="w-full rounded-md border bg-transparent p-2 text-sm dark:border-gray-600"
          />
        </div>
      </div>

      <label class="mt-3 flex cursor-pointer items-center gap-2 text-sm">
        <input v-model="cfg.stream" type="checkbox" /> 默认使用流式输出
      </label>

      <div class="mt-4 flex gap-2">
        <button
          type="button"
          class="rounded-md bg-primary px-4 py-1.5 text-sm text-white disabled:opacity-50"
          :disabled="saving"
          @click="save"
        >
          {{ saving ? '保存中…' : '保存配置' }}
        </button>
        <button
          type="button"
          class="rounded-md border px-4 py-1.5 text-sm disabled:opacity-50 dark:border-gray-600"
          :disabled="loading"
          @click="load"
        >
          重新加载
        </button>
      </div>

      <h3 class="mb-2 mt-5 text-xs text-gray-500">请求体预览（等价 curl 参数）</h3>
      <pre
        class="max-h-56 overflow-auto rounded-md bg-gray-50 p-3 text-xs dark:bg-gray-800"
        >{{ payloadPreview }}</pre
      >
    </div>

    <!-- 测试区 -->
    <div
      class="ai-settings-test w-[420px] max-w-full shrink-0 rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900"
    >
      <h3 class="mb-3 text-base font-medium">连通性测试</h3>
      <p class="mb-2 text-xs text-gray-500">
        会真实调用一次上游模型，结果写入用量的 test 场景。
      </p>

      <textarea
        v-model="testPrompt"
        rows="3"
        class="mb-3 w-full resize-none rounded-md border bg-transparent p-2 text-sm dark:border-gray-600"
      ></textarea>

      <button
        type="button"
        class="rounded-md bg-primary px-4 py-1.5 text-sm text-white disabled:opacity-50"
        :disabled="testing"
        @click="runTest"
      >
        {{ testing ? '测试中…' : '发起测试' }}
      </button>

      <div
        v-if="testResult"
        class="mt-4 rounded-md border border-green-300 bg-green-50 p-3 text-sm dark:border-green-800 dark:bg-green-950"
      >
        <div class="mb-1 font-medium text-green-700 dark:text-green-400">
          ✅ 连接成功
        </div>
        <div class="text-xs text-gray-500">
          模型：{{ testResult.model }} · 延迟：{{ testResult.latencyMs }} ms
        </div>
        <div class="mt-2 whitespace-pre-wrap">{{ testResult.reply }}</div>
        <pre
          class="mt-2 overflow-auto rounded bg-white/60 p-2 text-xs dark:bg-black/30"
          >{{ JSON.stringify(testResult.usage, null, 2) }}</pre
        >
      </div>

      <div
        v-if="testError"
        class="mt-4 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-600 dark:border-red-800 dark:bg-red-950 dark:text-red-400"
      >
        ❌ {{ testError }}
      </div>

      <div class="mt-6 border-t pt-4 text-xs text-gray-500 dark:border-gray-700">
        <div>当前服务商：{{ currentProvider?.baseUrl || '-' }}</div>
        <div class="mt-1">Key：{{ currentProvider?.apiKeyMask || '-' }}</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
@media (max-width: 900px) {
  .ai-settings-page {
    flex-direction: column;
  }

  .ai-settings-main {
    flex: 0 0 auto;
    width: 100%;
  }

  .ai-settings-test {
    width: 100%;
  }
}
</style>
