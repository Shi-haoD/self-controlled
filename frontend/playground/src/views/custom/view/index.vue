<script lang="ts" setup>
/**
 * 自定义大屏 / 报表 · 展示页（挂到菜单后打开的就是这个页面）
 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue';

import { useRoute, useRouter } from 'vue-router';

import { ElMessage } from 'element-plus';

import { screenApi } from '#/api/screen';

import WidgetRenderer from '../screen/widget-renderer.vue';

const route = useRoute();
const router = useRouter();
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
const refreshSeconds = ref(300);
let timer: any = null;
// 页面筛选项（发布后由报表编辑器定义）
const pageFilters = ref<any[]>([]);
const filterValues = reactive<Record<string, string>>({});
// 画布上的「筛选器」组件（大屏用）：param -> 当前值
const paramValues = reactive<Record<string, string>>({});
const filterWidgets = computed(() => widgets.value.filter((w) => w.type === 'filter' && !w.hidden));
const filterOptions = reactive<Record<string, string[]>>({});

async function loadFilterOptions() {
  await Promise.all(
    filterWidgets.value.map(async (w) => {
      const key = w.id;
      if (!w.filterOptionsSql || w.filterControl === 'input') return;
      try {
        const r: any = await screenApi.runSql({ conn_id: w.conn_id, sql: w.filterOptionsSql, limit: 500 });
        const rows = r?.rows || [];
        filterOptions[key] = rows.map((row: any[]) => String(row[0] ?? '')).filter(Boolean);
      } catch {
        filterOptions[key] = [];
      }
    }),
  );
}

/** 收集所有筛选器当前值，用于替换 SQL 里的 {{param}} */
function currentParams(): Record<string, string> {
  const out: Record<string, string> = { ...paramValues };
  pageFilters.value.forEach((f) => {
    if (filterValues[f.field]) out[f.field] = filterValues[f.field] as string;
  });
  Object.keys(out).forEach((k) => {
    if (out[k] === '' || out[k] === undefined) delete out[k];
  });
  return out;
}

/** 单条 widget 过滤条件是否命中；op 兼容 eq/neq/contains/gt/lt 与编辑器保存的 =/!=/like/</>/notnull */
function matchWidgetFilter(row: any[], columns: string[], f: any): boolean {
  const idx = columns.indexOf(f?.field);
  if (idx < 0) return true; // 字段不存在时不过滤，避免整张表被清空
  const v = row[idx];
  const s = v === null || v === undefined ? '' : String(v);
  const op = String(f?.op || 'eq');
  const want = f?.value ?? '';
  if (op === 'notnull') return s !== '';
  if (op === 'contains' || op === 'like') return s.includes(String(want));
  const both = typeof v === 'number' && String(want) !== '' && !Number.isNaN(Number(want));
  switch (op) {
    case 'eq':
    case '=':
      return both ? v === Number(want) : s === String(want);
    case 'neq':
    case '!=':
      return both ? v !== Number(want) : s !== String(want);
    case 'gt':
    case '>':
      return both ? v > Number(want) : s > String(want);
    case 'gte':
    case '>=':
      return both ? v >= Number(want) : s >= String(want);
    case 'lt':
    case '<':
      return both ? v < Number(want) : s < String(want);
    case 'lte':
    case '<=':
      return both ? v <= Number(want) : s <= String(want);
    default:
      return true;
  }
}

/** 取数后先按 widget 级 filters（保存进 spec 的 w.filters）过滤行，再交给渲染 */
function applyWidgetFilters(map: Record<string, any>) {
  widgets.value.forEach((w) => {
    const d = map?.[w.id];
    const fs = (Array.isArray(w.filters) ? w.filters : []).filter(
      (f: any) =>
        f?.field &&
        (f.op === 'notnull' || (f.value !== '' && f.value !== null && f.value !== undefined)),
    );
    if (!fs.length || !d?.columns || !Array.isArray(d.rows)) return;
    const rows = d.rows.filter((r: any[]) =>
      fs.every((f: any) => matchWidgetFilter(r, d.columns, f)),
    );
    map[w.id] = { ...d, rows, rowCount: rows.length };
  });
}

async function reloadData() {
  if (!id.value) return;
  try {
    const data: any = await screenApi.preview(id.value, { params: currentParams() });
    const map = data?.widgets || {};
    applyWidgetFilters(map);
    Object.assign(dataMap, map);
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '刷新失败');
  }
}

/** 把报表里的表格组件导成 CSV（Excel 可直接打开，带 BOM 防乱码） */
function exportCsv() {
  const tables = widgets.value.filter((w) => ['table', 'pivot'].includes(w.type));
  if (!tables.length) return ElMessage.info('没有可导出的表格组件');
  const lines: string[] = [];
  tables.forEach((w) => {
    const d = dataMap[w.id];
    if (!d?.columns?.length) return;
    lines.push(`# ${w.title || w.type}`);
    lines.push((d.columns as string[]).map((c) => `"${String(c).replace(/"/g, '""')}"`).join(','));
    (d.rows || []).forEach((r: any[]) => {
      lines.push(r.map((v) => `"${String(v ?? '').replace(/"/g, '""')}"`).join(','));
    });
    lines.push('');
  });
  if (!lines.length) return ElMessage.info('表格还没有数据');
  const blob = new Blob([`\uFEFF${lines.join('\r\n')}`], { type: 'text/csv;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `${name.value || 'report'}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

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
    const detail: any = await screenApi.detail(id.value);
    name.value = detail.name;
    kind.value = detail.kind || 'screen';
    canvasW.value = detail.width || 1920;
    canvasH.value = detail.height || 1080;
    theme.value = detail.spec?.theme || (kind.value === 'screen' ? 'dark' : 'light');
    background.value = detail.spec?.background || '';
    widgets.value = detail.spec?.widgets || [];
    pageFilters.value = detail.spec?.filters || [];
    const rs = detail.spec?.refreshSeconds;
    refreshSeconds.value = rs === undefined || rs === null ? 300 : Number(rs) || 0;
    if (!Object.keys(initialized).length) {
      widgets.value
        .filter((w) => w.type === 'filter')
        .forEach((w) => {
          initialized[w.id] = true;
          if (w.filterParam) paramValues[w.filterParam] = w.filterDefault || '';
        });
      pageFilters.value.forEach((f) => (filterValues[f.field] = ''));
    }
    await loadFilterOptions();
    await reloadData();
    await nextTick();
    setTimeout(fit, 80);
    startTimer();
  } catch (e: any) {
    err.value = e?.response?.data?.message || e?.message || '加载失败';
  } finally {
    loading.value = false;
  }
}

const initialized: Record<string, boolean> = {};

function startTimer() {
  if (timer) clearInterval(timer);
  timer = null;
  if (refreshSeconds.value > 0) {
    timer = setInterval(() => {
      void reloadData();
    }, refreshSeconds.value * 1000);
  }
}

function jumpTo(w: any) {
  const u = String(w?.jumpUrl || '').trim();
  if (!u) return;
  if (/^https?:\/\//i.test(u)) window.open(u, '_blank');
  else router.push(u);
}

onMounted(async () => {
  window.addEventListener('resize', onResize);
  await load();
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
              v-show="!w.hidden"
              class="absolute overflow-hidden rounded border"
              :class="[theme === 'dark' ? 'border-white/10' : 'border-gray-200', w.jumpUrl ? 'cursor-pointer' : '']"
              @click="jumpTo(w)"
              :style="{
                left: `${w.x}px`,
                top: `${w.y}px`,
                width: `${w.w}px`,
                height: `${w.h}px`,
                background: theme === 'dark' ? 'rgba(255,255,255,0.03)' : '#fff',
              }"
            >
              <!-- 筛选器：真实可交互 -->
              <div v-if="w.type === 'filter'" class="flex h-full flex-col justify-center gap-1 px-3">
                <div class="text-[11px]" :class="theme === 'dark' ? 'text-slate-300' : 'text-gray-500'">
                  {{ w.filterLabel || w.title || '筛选条件' }}
                </div>
                <select
                  v-if="w.filterControl !== 'input'"
                  :value="paramValues[w.filterParam] || ''"
                  class="w-full rounded border px-2 py-1 text-xs"
                  :class="theme === 'dark' ? 'border-white/15 bg-[#132038] text-slate-100' : 'border-gray-200 bg-white text-gray-700'"
                  @change="paramValues[w.filterParam] = ($event.target as HTMLSelectElement).value; reloadData()"
                >
                  <option value="">全部</option>
                  <option v-for="o in filterOptions[w.id] || []" :key="o" :value="o">{{ o }}</option>
                </select>
                <input
                  v-else
                  :value="paramValues[w.filterParam] || ''"
                  class="w-full rounded border px-2 py-1 text-xs"
                  :class="theme === 'dark' ? 'border-white/15 bg-[#132038] text-slate-100' : 'border-gray-200 bg-white text-gray-700'"
                  :placeholder="w.filterDefault || '输入后回车'"
                  @keyup.enter="paramValues[w.filterParam] = ($event.target as HTMLInputElement).value; reloadData()"
                />
              </div>
              <WidgetRenderer v-else :widget="w" :data="dataMap[w.id]" :dark="theme === 'dark'" />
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
          <el-button size="small" @click="exportCsv">导出 CSV</el-button>
        </div>
        <div v-if="!widgets.length" class="py-10 text-center text-sm text-gray-400">该报表还没有组件</div>
        <!-- 页面筛选项 -->
        <div
          v-if="pageFilters.length"
          class="mb-3 flex flex-wrap items-end gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
        >
          <div v-for="f in pageFilters" :key="f.field" class="flex flex-col gap-1">
            <span class="text-[11px] text-gray-500">{{ f.label || f.field }}</span>
            <el-select
              v-if="f.control === 'select'"
              v-model="filterValues[f.field]"
              size="small"
              style="width: 180px"
              clearable
              filterable
              placeholder="全部"
            >
              <el-option v-for="o in f.options || []" :key="o" :label="o" :value="o" />
            </el-select>
            <el-input
              v-else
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
            :class="[w.w >= 900 ? 'lg:col-span-2' : '', w.jumpUrl ? 'cursor-pointer' : '']"
            @click="jumpTo(w)"
            :style="{ minHeight: `${Math.max(160, Math.round(w.h * 0.85))}px` }"
          >
            <div v-if="w.type === 'filter'" class="flex flex-col gap-1 p-3">
              <span class="text-[11px] text-gray-500">{{ w.filterLabel || w.title }}</span>
              <select
                v-if="w.filterControl !== 'input'"
                :value="paramValues[w.filterParam] || ''"
                class="w-full rounded border border-gray-200 px-2 py-1 text-xs"
                @change="paramValues[w.filterParam] = ($event.target as HTMLSelectElement).value; reloadData()"
              >
                <option value="">全部</option>
                <option v-for="o in filterOptions[w.id] || []" :key="o" :value="o">{{ o }}</option>
              </select>
              <input
                v-else
                :value="paramValues[w.filterParam] || ''"
                class="w-full rounded border border-gray-200 px-2 py-1 text-xs"
                @keyup.enter="paramValues[w.filterParam] = ($event.target as HTMLInputElement).value; reloadData()"
              />
            </div>
            <WidgetRenderer v-else :widget="w" :data="filteredData(w)" :dark="false" />
          </div>
        </div>
        <div class="mt-3 text-center text-[11px] text-gray-400">
          {{ widgets.length }} 个组件 · {{ refreshSeconds > 0 ? `每 ${refreshSeconds} 秒自动刷新` : '自动刷新已关闭' }}
        </div>
      </div>
    </template>
  </div>
</template>
