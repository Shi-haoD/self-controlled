<script lang="ts" setup>
/**
 * 自定义大屏 / 报表 · 展示页（挂到菜单后打开的就是这个页面）
 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue';

import { useRoute } from 'vue-router';

import { ElMessage } from 'element-plus';

import { screenApi } from '#/api/screen';

import WidgetRenderer from '../screen/widget-renderer.vue';

const route = useRoute();
const id = computed(() => Number(route.params.id || 0));

const loading = ref(true);
const name = ref('');
const kind = ref<'screen' | 'report'>('screen');
const canvasW = ref(1920);
const canvasH = ref(1080);
const theme = ref<'dark' | 'light'>('dark');
const background = ref('');
const widgets = ref<any[]>([]);
const dataMap = reactive<Record<string, any>>({});
const scale = ref(1);
const wrap = ref<HTMLElement | null>(null);
const err = ref('');
// 页面筛选项（发布后由报表编辑器定义）
const pageFilters = ref<any[]>([]);
const filterValues = reactive<Record<string, string>>({});

const filteredData = (w: any) => {
  const d = dataMap[w.id];
  if (!d || w.type !== 'table' || !pageFilters.value.length) return d;
  const active = pageFilters.value.filter((f) => filterValues[f.field]);
  if (!active.length) return d;
  const idx = (d.columns || []).indexOf(active[0].field);
  const rows = (d.rows || []).filter((r: any[]) =>
    active.every((f) => {
      const i = (d.columns || []).indexOf(f.field);
      return i >= 0 && String(r[i] ?? '').includes(filterValues[f.field]!);
    }),
  );
  void idx;
  return { ...d, rows, rowCount: rows.length };
};

const isScreen = computed(() => kind.value === 'screen');

const canvasStyle = computed(() => {
  if (!isScreen.value) {
    return {};
  }
  return {
    width: `${canvasW.value}px`,
    height: `${canvasH.value}px`,
    transform: `scale(${scale.value})`,
    transformOrigin: 'top left',
    background:
      background.value || (theme.value === 'dark' ? 'linear-gradient(160deg,#0B1220,#111C33 60%,#0B1220)' : '#FFFFFF'),
  };
});

function fit() {
  if (!isScreen.value) return;
  const el = wrap.value;
  if (!el) return;
  scale.value = Math.min(el.clientWidth / canvasW.value, el.clientHeight / canvasH.value);
}

function onResize() {
  fit();
}

async function load() {
  if (!id.value) {
    err.value = '缺少页面 id';
    loading.value = false;
    return;
  }
  try {
    const [detail, data]: any = await Promise.all([screenApi.detail(id.value), screenApi.preview(id.value)]);
    name.value = detail.name;
    kind.value = detail.kind || 'screen';
    canvasW.value = detail.width || 1920;
    canvasH.value = detail.height || 1080;
    theme.value = detail.spec?.theme || (kind.value === 'screen' ? 'dark' : 'light');
    background.value = detail.spec?.background || '';
    widgets.value = detail.spec?.widgets || [];
    pageFilters.value = detail.spec?.filters || [];
    Object.assign(dataMap, data?.widgets || {});
    if (data?.error && !Object.keys(data.widgets || {}).length) err.value = data.error;
    await nextTick();
    setTimeout(fit, 80);
  } catch (e: any) {
    err.value = e?.response?.data?.message || e?.message || '加载失败';
  } finally {
    loading.value = false;
  }
}

let timer: any = null;
onMounted(async () => {
  window.addEventListener('resize', onResize);
  await load();
  // 每 5 分钟自动刷新数据
  timer = setInterval(load, 300_000);
});

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize);
  if (timer) clearInterval(timer);
});
</script>

<template>
  <div ref="wrap" class="relative h-full min-h-0 w-full overflow-hidden" :class="isScreen ? '' : 'overflow-auto'">
    <div v-if="err" class="flex h-full items-center justify-center text-sm text-rose-500">{{ err }}</div>

    <!-- 大屏：固定画布等比缩放 -->
    <template v-else-if="isScreen">
      <div
        class="flex h-full w-full items-center justify-center overflow-hidden"
        :style="{ background: theme === 'dark' ? '#0B1220' : '#F8FAFC' }"
      >
        <div
          class="relative"
          :style="{ width: `${canvasW * scale}px`, height: `${canvasH * scale}px` }"
        >
          <div class="absolute top-0 left-0 origin-top-left shadow-lg" :style="canvasStyle">
            <div
              v-for="w in widgets"
              :key="w.id"
              class="absolute overflow-hidden rounded border"
              :class="theme === 'dark' ? 'border-white/10' : 'border-gray-200'"
              :style="{
                left: `${w.x}px`,
                top: `${w.y}px`,
                width: `${w.w}px`,
                height: `${w.h}px`,
                background: theme === 'dark' ? 'rgba(255,255,255,0.03)' : '#fff',
              }"
            >
              <WidgetRenderer :widget="w" :data="dataMap[w.id]" :dark="theme === 'dark'" />
            </div>
          </div>
        </div>
      </div>
    </template>

    <!-- 报表：流式布局 -->
    <template v-else>
      <div v-loading="loading" class="mx-auto w-full max-w-[1400px] p-4">
        <div class="mb-3 flex items-center gap-2">
          <span class="text-base font-medium">{{ name }}</span>
          <el-tag size="small" type="warning">报表</el-tag>
          <el-button size="small" class="ml-auto" @click="load">刷新</el-button>
        </div>
        <div v-if="!widgets.length" class="py-10 text-center text-sm text-gray-400">该报表还没有组件</div>
        <!-- 页面筛选项 -->
        <div
          v-if="pageFilters.length"
          class="mb-3 flex flex-wrap items-end gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
        >
          <div v-for="f in pageFilters" :key="f.field" class="flex flex-col gap-1">
            <span class="text-[11px] text-gray-500">{{ f.label || f.field }}</span>
            <el-input
              v-model="filterValues[f.field]"
              size="small"
              style="width: 160px"
              clearable
              :placeholder="`筛选 ${f.label || f.field}`"
            />
          </div>
          <el-button size="small" text @click="Object.keys(filterValues).forEach((k) => (filterValues[k] = ''))">
            清空
          </el-button>
        </div>
        <div class="grid grid-cols-1 gap-3 lg:grid-cols-2">
          <div
            v-for="w in widgets"
            :key="w.id"
            class="overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
            :class="w.w >= 900 ? 'lg:col-span-2' : ''"
            :style="{ minHeight: `${Math.max(160, Math.round(w.h * 0.85))}px` }"
          >
            <WidgetRenderer :widget="w" :data="filteredData(w)" :dark="false" />
          </div>
        </div>
        <div class="mt-3 text-center text-[11px] text-gray-400">
          {{ widgets.length }} 个组件 · 数据每 5 分钟自动刷新
        </div>
      </div>
    </template>
  </div>
</template>
