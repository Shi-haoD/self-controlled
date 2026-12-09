<script lang="ts" setup>
/**
 * 统一的「模型选择器」——和 AI 对话页那个下拉一致：
 * 按服务商分组、可搜索、带上下文长度、可刷新模型列表
 */
import { onMounted, ref, watch } from 'vue';

import { message } from 'ant-design-vue';

import { aiApi } from '#/api/ai';
import { MODEL_CACHE_KEY } from './cache';

const props = withDefaults(
  defineProps<{
    providerId?: number | null;
    model?: string;
    size?: 'default' | 'small';
    placeholder?: string;
    disabled?: boolean;
    autoDefault?: boolean;
  }>(),
  {
    providerId: null,
    model: '',
    size: 'small',
    placeholder: '选择模型',
    disabled: false,
    autoDefault: false,
  },
);

const emit = defineEmits<{
  (e: 'update:providerId', v: number | null): void;
  (e: 'update:model', v: string): void;
  (e: 'change', v: { providerId: number | null; model: string }): void;
}>();

interface ModelItem {
  id: string;
  name?: string;
  context?: null | number;
  tags?: string[];
}

const providers = ref<any[]>([]);
const groups = ref<Array<{ id: number; name: string; models: ModelItem[] }>>([]);
const loading = ref(false);
const key = ref('');

const CACHE_KEY = MODEL_CACHE_KEY;

/**
 * 服务商配了「常用模型」(modelsPreset) 就只列这些，
 * 没配就列拉取到的全部候选模型。
 */
function pickModels(p: any, all: ModelItem[]): ModelItem[] {
  const preset: string[] = Array.isArray(p?.modelsPreset) ? p.modelsPreset : [];
  if (!preset.length) return all;
  const byId = new Map(all.map((m) => [m.id, m]));
  const out: ModelItem[] = [];
  for (const id of preset) out.push(byId.get(id) || { id });
  return out;
}

function formatCtx(n?: null | number) {
  if (!n) return '';
  if (n >= 1_000_000) return `${Math.round(n / 1_000_000)}M`;
  if (n >= 1000) return `${Math.round(n / 1000)}K`;
  return String(n);
}

function readCache() {
  try {
    const raw = localStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const obj = JSON.parse(raw);
    if (Date.now() - obj.ts > 5 * 60 * 1000) return null;
    return obj.groups;
  } catch {
    return null;
  }
}

/**
 * 未选择时自动选中模型：
 * 1) 优先「默认服务商」(isDefault) 的默认模型；
 * 2) 否则取第一个有模型的服务商。
 * 这样在 API Key 管理里「设为默认」之后，报告页会跟着变。
 */
function applyDefault() {
  if (!props.autoDefault) return;
  if (props.providerId && props.model) return;
  const def = groups.value.find((x: any) => x.isDefault && x.models.length > 0);
  const g = def || groups.value.find((x) => x.models.length > 0);
  if (!g) return;
  const dm = ((g as any).defaultModel || '').trim();
  const m = (dm && g.models.some((x) => x.id === dm) ? dm : g.models[0]?.id) || '';
  emit('update:providerId', g.id);
  emit('update:model', m);
  emit('change', { providerId: g.id, model: m });
}

function writeCache(g: any) {
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify({ ts: Date.now(), groups: g }));
  } catch {
    /* ignore */
  }
}

async function loadAll(force = false) {
  loading.value = true;
  try {
    if (!force) {
      const cached = readCache();
      if (cached?.length) {
        groups.value = cached;
        syncKey();
        applyDefault();
        return;
      }
    }
    const results = await Promise.all(
      providers.value.map(async (p) => {
        try {
          const res: any = await aiApi.providerModels(p.id, force);
          return { id: p.id, name: p.name, models: res.models || [] };
        } catch {
          return {
            id: p.id,
            name: p.name,
            models: p.model ? [{ id: p.model, name: p.model }] : [],
          };
        }
      }),
    );
    groups.value = results.filter((g) => g.models.length > 0);
    writeCache(groups.value);
    syncKey();
    applyDefault();
    if (force) message.success('模型列表已刷新');
  } finally {
    loading.value = false;
  }
}

function syncKey() {
  if (props.providerId && props.model) key.value = `${props.providerId}::${props.model}`;
  else key.value = '';
}

function onChange(v: string) {
  const [pid, mid] = String(v || '').split('::');
  const providerId = pid ? Number(pid) : null;
  const model = mid || '';
  emit('update:providerId', providerId);
  emit('update:model', model);
  emit('change', { providerId, model });
}

async function refresh() {
  localStorage.removeItem(CACHE_KEY);
  await loadAll(true);
}

watch(() => [props.providerId, props.model], syncKey);

onMounted(async () => {
  try {
    providers.value = (await aiApi.listProviders()) || [];
  } catch {
    providers.value = [];
  }
  await loadAll();
  syncKey();
});
</script>

<template>
  <el-select
    v-model="key"
    class="model-picker"
    :size="size"
    filterable
    clearable
    :disabled="disabled"
    :placeholder="placeholder"
    style="width: 100%"
    @change="onChange"
  >
    <template #prefix>
      <span class="text-xs text-gray-400">模型</span>
    </template>
    <el-option-group
      v-for="g in groups"
      :key="g.id"
      :label="`${g.name} · ${g.models.length} 个`"
    >
      <el-option
        v-for="m in g.models"
        :key="`${g.id}::${m.id}`"
        :label="m.name || m.id"
        :value="`${g.id}::${m.id}`"
      >
        <div class="flex items-center justify-between gap-3">
          <span class="truncate">{{ m.name || m.id }}</span>
          <span class="shrink-0 text-xs text-gray-400">
            {{ m.context ? formatCtx(m.context) : '' }}
          </span>
        </div>
      </el-option>
    </el-option-group>
    <template #footer>
      <div class="flex items-center justify-between px-2 py-1">
        <span class="text-xs text-gray-400">{{ groups.length }} 个服务商</span>
        <el-button link size="small" type="primary" :loading="loading" @click.stop="refresh">
          刷新模型
        </el-button>
      </div>
    </template>
  </el-select>
</template>

<style scoped>
.model-picker :deep(.el-select__wrapper) {
  min-height: 30px;
}
</style>
