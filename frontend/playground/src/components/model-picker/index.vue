<script lang="ts" setup>
/**
 * 统一的「模型选择器」——选项只来自后端过滤后的可用模型目录
 * （GET /ai/providers/available）：按服务商分组、可搜索、带上下文长度。
 * 不使用 localStorage 缓存；每次挂载/刷新/目录失效都会重新请求后端。
 */
import { computed, onMounted, ref, watch } from 'vue';

import { message } from 'ant-design-vue';

import { useAvailableModels } from './use-available-models';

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

const {
  catalog,
  groups,
  loading,
  error,
  hasModel,
  defaultSelection,
  refresh: refreshCatalog,
} = useAvailableModels();

const key = ref('');

function formatCtx(n?: null | number) {
  if (!n) return '';
  if (n >= 1_000_000) return `${Math.round(n / 1_000_000)}M`;
  if (n >= 1000) return `${Math.round(n / 1000)}K`;
  return String(n);
}

const placeholderText = computed(() => {
  if (groups.value.length > 0) return props.placeholder;
  if (loading.value) return '正在加载模型…';
  if (error.value) return '模型加载失败，请重试';
  return '暂无可用模型';
});

const noDataText = computed(() => {
  if (loading.value) return '正在加载可用模型…';
  if (error.value) return `加载失败：${error.value}`;
  return '暂无可用模型，请联系管理员启用服务商';
});

function syncKey() {
  if (props.providerId !== null && props.providerId !== undefined && props.model) {
    key.value = `${props.providerId}::${props.model}`;
  } else {
    key.value = '';
  }
}

/** 清掉已失效的选择，并同步通知父组件的 v-model。 */
function clearSelection() {
  key.value = '';
  emit('update:providerId', null);
  emit('update:model', '');
  emit('change', { providerId: null, model: '' });
}

/** 未选择时自动选中后端给出的默认模型（或第一个有模型的服务商）。 */
function applyDefault() {
  if (!props.autoDefault) return;
  const def = defaultSelection();
  if (!def) return;
  key.value = `${def.providerId}::${def.model}`;
  emit('update:providerId', def.providerId);
  emit('update:model', def.model);
  emit('change', { providerId: def.providerId, model: def.model });
}

/**
 * 每次目录更新（首次加载、手动刷新、管理端保存后的自动刷新）都校验当前选择：
 * 若服务商或模型已不在服务端返回的可用目录里，就清空选择并通知父组件。
 */
function handleCatalogChange() {
  const pid = props.providerId ?? null;
  const mid = props.model || '';
  const hasSelection = pid !== null || !!mid;
  if (hasSelection && !hasModel(pid, mid)) {
    clearSelection();
    if (props.autoDefault) applyDefault();
    return;
  }
  if (!hasSelection && props.autoDefault) {
    applyDefault();
    return;
  }
  syncKey();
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
  const ok = await refreshCatalog();
  if (ok) message.success('模型列表已刷新');
  else message.error('模型列表刷新失败，请重试');
}

function onVisibleChange(visible: boolean) {
  // 下拉每次重新打开都拉取目录：弹窗中的选择器通常不会重新挂载。
  if (visible) void refreshCatalog();
}

watch(() => [props.providerId, props.model], syncKey);
watch(catalog, handleCatalogChange);

onMounted(() => {
  // 首次加载完成后由上面的 catalog watcher 校验/补默认值；这里只需同步展示值。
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
    :placeholder="placeholderText"
    :no-data-text="noDataText"
    style="width: 100%"
    @change="onChange"
    @visible-change="onVisibleChange"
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
      <div class="flex items-center justify-between gap-2 px-2 py-1">
        <span
          v-if="error"
          class="truncate text-xs text-red-500"
          :title="error"
        >
          加载失败：{{ error }}
        </span>
        <span v-else class="text-xs text-gray-400">{{ groups.length }} 个服务商</span>
        <el-button link size="small" type="primary" :loading="loading" @click.stop="refresh">
          {{ error ? '重试' : '刷新模型' }}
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
