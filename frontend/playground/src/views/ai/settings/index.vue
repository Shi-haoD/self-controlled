<script lang="ts" setup>
import { computed, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { message } from 'ant-design-vue';

import { aiApi, type AiAvailableProvider, type AiConfig } from '#/api/ai';
import { useAvailableModels } from '#/components/model-picker/use-available-models';
import ProviderManage from '../manage/index.vue';
import PersonalPromptSettings from './PersonalPromptSettings.vue';

const route = useRoute();
const router = useRouter();
const activePane = computed(() => (route.query.tab === 'providers' ? 'providers' : 'general'));

function setPane(pane: 'general' | 'providers') {
  if (activePane.value === pane) return;
  const query = { ...route.query };
  if (pane === 'providers') query.tab = 'providers';
  else delete query.tab;
  void router.replace({ path: route.path, query }).catch(() => {});
}

const loading = ref(false);
const saving = ref(false);
const {
  catalog,
  groups: availableProviders,
  loading: catalogLoading,
  error: catalogError,
  defaultProviderId,
  defaultModel,
  hasModel,
  defaultSelection,
  load: loadCatalog,
} = useAvailableModels({ autoLoad: false });
const providerId = ref<null | number>(null);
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
  availableProviders.value.find((p) => p.id === providerId.value),
);
const modelOptions = computed(() => currentProvider.value?.models ?? []);
const providerPlaceholder = computed(() => {
  if (loading.value || catalogLoading.value) return '正在加载可用服务商…';
  if (catalogError.value) return '可用模型目录加载失败';
  if (availableProviders.value.length > 0) return '请选择服务商';
  return '暂无可用服务商';
});
const modelPlaceholder = computed(() => {
  if (loading.value || catalogLoading.value) return '正在加载可用模型…';
  if (catalogError.value) return '模型目录加载失败';
  if (!currentProvider.value) return '请先选择可用的服务商';
  return modelOptions.value.length > 0 ? '请选择模型' : '该服务商暂无可用模型';
});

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

/** 目录刷新后只保留仍由服务端提供的选择，绝不回退到已停用/消失的模型。 */
function reconcileSelection() {
  if (!catalog.value) return;
  const mid = cfg.value.model || '';
  if ((providerId.value !== null || mid) && !hasModel(providerId.value, mid)) {
    providerId.value = null;
    cfg.value.model = '';
  }
}

watch(catalog, reconcileSelection);

/** 已保存的模型仍在可选目录里时沿用，否则采用服务端给出的默认选择。 */
function pickConfigSelection(preferredModel: string) {
  const mid = (preferredModel || '').trim();
  if (mid) {
    const ownsModel = (p?: AiAvailableProvider) =>
      !!p && p.models.some((m) => m.id === mid);
    const current = availableProviders.value.find(
      (p) => p.id === providerId.value,
    );
    const target =
      (ownsModel(current) ? current : undefined) ||
      availableProviders.value.find(
        (p) => p.id === defaultProviderId.value && ownsModel(p),
      ) ||
      availableProviders.value.find((p) => ownsModel(p));
    if (target) {
      providerId.value = target.id;
      cfg.value.model = mid;
      return;
    }
  }
  const def = defaultSelection();
  providerId.value = def?.providerId ?? null;
  cfg.value.model = def?.model ?? '';
}

function onProviderChange() {
  const p = currentProvider.value;
  if (!p) {
    cfg.value.model = '';
    return;
  }
  if (hasModel(p.id, cfg.value.model)) return;
  const preferred =
    p.id === defaultProviderId.value ? defaultModel.value : p.model || '';
  const next = p.models.find((m) => m.id === preferred) || p.models[0];
  cfg.value.model = next?.id || '';
}

async function load(force = true) {
  loading.value = true;
  try {
    const config = await aiApi.getConfig();
    cfg.value = { ...cfg.value, ...config };
    const preferredModel = String(cfg.value.model || '');
    if (!(await loadCatalog(force))) {
      message.error(catalogError.value || '可用模型目录加载失败');
      return;
    }
    pickConfigSelection(preferredModel);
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
  if (!providerId.value || !cfg.value.model) {
    message.warning('请先选择可用的服务商和模型');
    return;
  }
  if (!hasModel(providerId.value, cfg.value.model)) {
    message.warning('所选服务商或模型已不可用，请重新选择');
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

onMounted(() => void load());
</script>

<template>
  <div class="ai-settings-shell">
    <div class="ai-settings-nav" role="tablist" aria-label="AI 设置分区">
      <button
        type="button"
        role="tab"
        class="ai-settings-tab"
        :class="{ 'is-active': activePane === 'general' }"
        :aria-selected="activePane === 'general' ? 'true' : 'false'"
        @click="setPane('general')"
      >
        对话参数
      </button>
      <button
        type="button"
        role="tab"
        class="ai-settings-tab"
        :class="{ 'is-active': activePane === 'providers' }"
        :aria-selected="activePane === 'providers' ? 'true' : 'false'"
        @click="setPane('providers')"
      >
        服务商与用量
      </button>
      <span class="ai-settings-nav-hint">模型与默认参数只管对话；服务商 Key、启停和用量在第二个分区。</span>
    </div>
    <div class="ai-settings-body">
      <div
        v-show="activePane === 'general'"
        v-loading="loading"
        class="ai-settings-page flex min-w-0 gap-3"
      >
    <!-- 参数区 -->
    <div
      class="ai-settings-main min-w-0 flex-1 rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900"
    >
      <PersonalPromptSettings />

      <h3 class="mb-3 text-base font-medium">对话参数</h3>

      <label class="mb-1 block text-xs text-gray-500">服务商</label>
      <select
        v-model="providerId"
        class="mb-3 w-full rounded-md border bg-transparent p-2 text-sm dark:border-gray-600"
        :disabled="!availableProviders.length"
        @change="onProviderChange"
      >
        <option v-if="providerId === null" :value="null" disabled>
          {{ providerPlaceholder }}
        </option>
        <option v-for="p in availableProviders" :key="p.id" :value="p.id">
          {{ p.name }}（{{ p.model }}）
        </option>
      </select>
      <p
        v-if="catalogError"
        class="mb-3 text-xs text-red-600 dark:text-red-400"
      >
        可用模型目录加载失败：{{ catalogError }}
        <button
          type="button"
          class="ml-1 underline disabled:opacity-50"
          :disabled="loading"
          @click="load()"
        >
          重试
        </button>
      </p>
      <p
        v-else-if="
          !loading && !catalogLoading && catalog && !availableProviders.length
        "
        class="mb-3 text-xs text-amber-600 dark:text-amber-400"
      >
        暂无可用服务商，请先到「AI 管理」启用并完成配置。
      </p>

      <label class="mb-1 block text-xs text-gray-500">系统提示词</label>
      <textarea
        v-model="cfg.systemPrompt"
        rows="3"
        class="mb-3 w-full resize-none rounded-md border bg-transparent p-2 text-sm dark:border-gray-600"
      ></textarea>

      <label class="mb-1 block text-xs text-gray-500">模型</label>
      <select
        v-model="cfg.model"
        class="mb-3 w-full rounded-md border bg-transparent p-2 text-sm dark:border-gray-600"
        :disabled="!currentProvider || !modelOptions.length"
      >
        <option v-if="modelOptions.length === 0" :value="''" disabled>
          {{ modelPlaceholder }}
        </option>
        <option v-for="m in modelOptions" :key="m.id" :value="m.id">
          {{ m.name || m.id }}
        </option>
      </select>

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
          @click="load()"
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
        <div>当前服务商：{{ currentProvider?.name || '-' }}</div>
        <div class="mt-1">协议：{{ currentProvider?.protocol || '-' }}</div>
        <div class="mt-1">当前模型：{{ cfg.model || '-' }}</div>
      </div>
    </div>
  </div>
  <ProviderManage v-if="activePane === 'providers'" />
  </div>
</div>
</template>

<style scoped>
.ai-settings-shell {
  box-sizing: border-box;
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  gap: 10px;
  height: calc(100vh - 88px);
  height: calc(100dvh - 88px);
  min-width: 0;
  padding: 12px;
}

.ai-settings-nav {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}

.ai-settings-tab {
  padding: 6px 14px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 999px;
  color: var(--el-text-color-regular, #606266);
  font-size: 13px;
  cursor: pointer;
}

.ai-settings-tab.is-active {
  border-color: var(--el-color-primary, #409eff);
  background: var(--el-color-primary-light-9, #ecf5ff);
  color: var(--el-color-primary, #409eff);
  font-weight: 600;
}

.ai-settings-nav-hint {
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
}

.ai-settings-body {
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}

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
