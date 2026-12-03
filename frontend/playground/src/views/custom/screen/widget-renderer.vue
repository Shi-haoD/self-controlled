<script lang="ts" setup>
/**
 * 大屏 / 报表组件渲染器
 * 根据 widget.type 渲染 KPI / 柱状 / 折线 / 饼图 / 表格 / 进度 / 文本
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';

import * as echarts from 'echarts';

import { buildPivot, fmtNum } from './pivot-util';

const props = defineProps<{
  widget: any;
  data?: { columns: string[]; rows: any[][]; error?: string } | null;
  dark?: boolean;
  editable?: boolean;
}>();

const chartEl = ref<HTMLElement | null>(null);
let chart: any = null;

const rows = computed<any[][]>(() => props.data?.rows || []);
const columns = computed<string[]>(() => props.data?.columns || []);
const error = computed(() => props.data?.error || props.widget?.sqlError || '');

const dimIndex = computed(() => Number(props.widget?.dimIndex ?? 0));
const valIndex = computed(() => {
  const v = props.widget?.valIndex;
  if (v === undefined || v === null || v === '') {
    // 默认取第一个数值列
    for (let c = 0; c < columns.value.length; c += 1) {
      if (c === dimIndex.value) continue;
      if (rows.value.some((r) => typeof r[c] === 'number')) return c;
    }
    return Math.min(1, Math.max(0, columns.value.length - 1));
  }
  return Number(v);
});

const categories = computed(() =>
  rows.value.map((r) => String(r[dimIndex.value] ?? '')),
);
const values = computed(() =>
  rows.value.map((r) => {
    const v = r[valIndex.value];
    const n = typeof v === 'number' ? v : Number(v);
    return Number.isFinite(n) ? n : 0;
  }),
);

const kpiValue = computed(() => {
  if (!rows.value.length) return '-';
  const first = rows.value[0];
  const v = first[valIndex.value] ?? first[0];
  if (typeof v === 'number') {
    return Number.isInteger(v) ? String(v) : v.toFixed(2);
  }
  return String(v ?? '-');
});

const kpiLabel = computed(() => props.widget?.title || columns.value[valIndex.value] || '');

const maxVal = computed(() => Math.max(1, ...values.value));

const tableRows = computed(() => rows.value.slice(0, Number(props.widget?.pageSize || 100) || 100));

/** 透视表 */
const pivotResult = computed(() => {
  const p = props.widget?.pivot;
  if (!p || (!p.rows?.length && !p.cols?.length && !p.values?.length)) return null;
  return buildPivot(columns.value, rows.value, p);
});

function mergeDeep(base: any, patch: any): any {
  if (!patch || typeof patch !== 'object') return base;
  if (Array.isArray(patch)) return patch;
  const out = { ...base };
  Object.keys(patch).forEach((k) => {
    const bv = base?.[k];
    const pv = patch[k];
    if (pv && typeof pv === 'object' && !Array.isArray(pv) && bv && typeof bv === 'object' && !Array.isArray(bv)) {
      out[k] = mergeDeep(bv, pv);
    } else {
      out[k] = pv;
    }
  });
  return out;
}

function customOption(): any {
  const raw = props.widget?.echartsOption;
  if (!raw) return null;
  if (typeof raw === 'object') return raw;
  try {
    return JSON.parse(String(raw));
  } catch {
    return null;
  }
}

function buildOption() {
  const color = props.widget?.color || '#3B82F6';
  const type = props.widget?.type;
  const axisColor = props.dark ? '#94A3B8' : '#6B7280';
  const splitColor = props.dark ? 'rgba(148,163,184,.2)' : '#F1F5F9';
  const override = customOption();

  if (type === 'pie') {
    const base = {
      color: [color, '#22C55E', '#F59E0B', '#EF4444', '#8B5CF6', '#06B6D4', '#EC4899', '#84CC16'],
      tooltip: { trigger: 'item' },
      legend: { bottom: 0, textStyle: { color: axisColor, fontSize: 10 } },
      series: [
        {
          type: 'pie',
          radius: ['38%', '62%'],
          center: ['50%', '48%'],
          label: { color: axisColor, fontSize: 11, formatter: '{b} {d}%' },
          data: categories.value.map((c, i) => ({ name: c, value: values.value[i] })),
        },
      ],
    };
    return override ? mergeDeep(base, override) : base;
  }

  const isLine = type === 'line';
  const base = {
    color: [color],
    tooltip: { trigger: 'axis' },
    grid: { left: 48, right: 18, top: 26, bottom: 30, containLabel: true },
    xAxis: {
      type: 'category',
      data: categories.value,
      axisLabel: {
        color: axisColor,
        fontSize: 10,
        interval: 0,
        rotate: categories.value.length > 6 ? 30 : 0,
        hideOverlap: true,
      },
      axisLine: { lineStyle: { color: splitColor } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      axisLabel: { color: axisColor, fontSize: 10 },
      splitLine: { lineStyle: { color: splitColor } },
    },
    series: [
      {
        type: isLine ? 'line' : 'bar',
        data: values.value,
        smooth: isLine,
        areaStyle: isLine ? { opacity: 0.12 } : undefined,
        barMaxWidth: 28,
        itemStyle: { borderRadius: isLine ? 0 : [4, 4, 0, 0] },
      },
    ],
  };
  return override ? mergeDeep(base, override) : base;
}

function renderChart() {
  if (!chartEl.value) return;
  if (!chart) chart = echarts.init(chartEl.value);
  chart.setOption(buildOption(), true);
  chart.resize();
}

const needChart = computed(() => ['bar', 'line', 'pie'].includes(String(props.widget?.type)));

watch(
  () => [
    props.data,
    props.widget?.type,
    props.widget?.color,
    props.widget?.dimIndex,
    props.widget?.valIndex,
    props.widget?.echartsOption,
    props.dark,
  ],
  async () => {
    if (!needChart.value) return;
    await nextTick();
    renderChart();
  },
  { deep: true },
);

// 首次挂载
nextTick(() => {
  if (needChart.value) renderChart();
});

let ro: any = null;
watch(chartEl, (el) => {
  if (el) {
    ro?.disconnect?.();
    ro = new ResizeObserver(() => chart?.resize?.());
    ro.observe(el);
  }
});

onBeforeUnmount(() => {
  ro?.disconnect?.();
  chart?.dispose?.();
  chart = null;
});
</script>

<template>
  <div class="flex h-full w-full flex-col overflow-hidden">
    <div
      v-if="widget.type !== 'text'"
      class="flex h-7 shrink-0 items-center gap-1 border-b px-2.5"
      :class="dark ? 'border-white/10 text-slate-200' : 'border-gray-100 text-gray-600'"
    >
      <span class="truncate text-xs font-medium" :style="{ fontSize: `${widget.fontSize || 12}px` }">
        {{ widget.title || '未命名组件' }}
      </span>
      <span v-if="data?.rowCount !== undefined" class="ml-auto shrink-0 text-[10px] opacity-50">
        {{ data?.rowCount }} 行
      </span>
    </div>

    <div v-if="error" class="m-2 rounded border border-rose-200 bg-rose-50 px-2 py-1 text-[11px] text-rose-600">
      {{ error }}
    </div>

    <!-- KPI -->
    <div v-if="widget.type === 'kpi'" class="flex flex-1 flex-col items-center justify-center">
      <div class="font-semibold" :style="{ color: widget.color || '#2563EB', fontSize: `${widget.fontSize || 34}px` }">
        {{ kpiValue }}<span class="ml-1 text-sm opacity-60">{{ widget.unit || '' }}</span>
      </div>
      <div class="text-[11px] opacity-60">{{ kpiLabel }}</div>
    </div>

    <!-- 进度条 -->
    <div v-else-if="widget.type === 'progress'" class="flex flex-1 flex-col justify-center gap-1 px-3">
      <div
        v-for="(c, i) in categories.slice(0, 6)"
        :key="c + i"
        class="flex items-center gap-2 text-[11px]"
        :class="dark ? 'text-slate-300' : 'text-gray-600'"
      >
        <span class="w-[38%] truncate" :title="c">{{ c }}</span>
        <div class="h-2 flex-1 overflow-hidden rounded" :class="dark ? 'bg-white/10' : 'bg-gray-100'">
          <div
            class="h-full rounded"
            :style="{ width: `${(values[i] / maxVal) * 100}%`, backgroundColor: widget.color || '#3B82F6' }"
          ></div>
        </div>
        <span class="w-12 shrink-0 text-right">{{ values[i] }}</span>
      </div>
    </div>

    <!-- 筛选器（编辑态只展示控件外形；运行时由预览页接管取值） -->
    <div v-else-if="widget.type === 'filter'" class="flex flex-1 flex-col justify-center gap-1 px-3">
      <div class="text-[11px] opacity-60">{{ widget.filterLabel || widget.title || '筛选条件' }}</div>
      <select
        v-if="widget.filterControl !== 'input'"
        class="w-full rounded border px-2 py-1 text-xs"
        :class="dark ? 'border-white/15 bg-white/5 text-slate-200' : 'border-gray-200 bg-white text-gray-700'"
      >
        <option>{{ widget.filterDefault || '全部' }}</option>
      </select>
      <input
        v-else
        class="w-full rounded border px-2 py-1 text-xs"
        :class="dark ? 'border-white/15 bg-white/5 text-slate-200' : 'border-gray-200 bg-white text-gray-700'"
        :placeholder="widget.filterDefault || '输入筛选值'"
      />
      <div class="text-[10px] opacity-40">参数名：{{ widget.filterParam || '未设置' }}</div>
    </div>

    <!-- 图表 -->
    <div v-else-if="needChart" ref="chartEl" class="min-h-0 flex-1"></div>

    <!-- 透视表 -->
    <div v-else-if="widget.type === 'pivot'" class="min-h-0 flex-1 overflow-auto px-1 pb-1">
      <table v-if="pivotResult" class="w-full border-collapse text-[11px]">
        <thead class="sticky top-0" :class="dark ? 'bg-white/5 text-slate-300' : 'bg-gray-50 text-gray-500'">
          <tr>
            <th class="border px-1.5 py-1 text-left font-normal" :class="dark ? 'border-white/10' : 'border-gray-200'">
              {{ (widget.pivot?.rows || []).join(' / ') || '合计' }}
            </th>
            <th
              v-for="ck in pivotResult.colKeys"
              :key="ck"
              class="border px-1.5 py-1 text-right font-normal whitespace-nowrap"
              :class="dark ? 'border-white/10' : 'border-gray-200'"
            >
              {{ ck }}
            </th>
            <th
              class="border px-1.5 py-1 text-right font-normal"
              :class="dark ? 'border-white/10' : 'border-gray-200'"
            >
              合计
            </th>
          </tr>
        </thead>
        <tbody :class="dark ? 'text-slate-300' : 'text-gray-700'">
          <tr v-for="rk in pivotResult.rowKeys" :key="rk">
            <td class="border px-1.5 py-1 whitespace-nowrap" :class="dark ? 'border-white/10' : 'border-gray-200'">
              {{ rk }}
            </td>
            <td
              v-for="ck in pivotResult.colKeys"
              :key="ck"
              class="border px-1.5 py-1 text-right"
              :class="dark ? 'border-white/10' : 'border-gray-200'"
            >
              {{ fmtNum(pivotResult.cells[rk]?.[ck]?.[0] ?? 0) }}
            </td>
            <td
              class="border px-1.5 py-1 text-right font-medium"
              :class="dark ? 'border-white/10' : 'border-gray-200'"
            >
              {{ fmtNum(pivotResult.rowTotals[rk]?.[0] ?? 0) }}
            </td>
          </tr>
          <tr v-if="!pivotResult.rowKeys.length">
            <td :colspan="(pivotResult.colKeys.length || 1) + 2" class="py-6 text-center opacity-50">没有数据</td>
          </tr>
          <tr v-else class="font-medium">
            <td class="border px-1.5 py-1" :class="dark ? 'border-white/10' : 'border-gray-200'">合计</td>
            <td
              v-for="ck in pivotResult.colKeys"
              :key="ck"
              class="border px-1.5 py-1 text-right"
              :class="dark ? 'border-white/10' : 'border-gray-200'"
            >
              {{ fmtNum(pivotResult.colTotals[ck]?.[0] ?? 0) }}
            </td>
            <td class="border px-1.5 py-1 text-right" :class="dark ? 'border-white/10' : 'border-gray-200'">
              {{ fmtNum(pivotResult.grandTotals[0] ?? 0) }}
            </td>
          </tr>
        </tbody>
      </table>
      <div v-else class="py-6 text-center text-[11px] opacity-50">请在右侧配置行 / 列 / 值字段</div>
    </div>

    <!-- 表格 -->
    <div v-else-if="widget.type === 'table'" class="min-h-0 flex-1 overflow-auto px-2 pb-1">
      <table class="w-full text-[11px]">
        <thead class="sticky top-0" :class="dark ? 'bg-white/5 text-slate-300' : 'bg-gray-50 text-gray-500'">
          <tr>
            <th
              v-for="(c, i) in columns"
              :key="i"
              class="whitespace-nowrap border-b px-1.5 py-1 text-left font-normal"
              :class="dark ? 'border-white/10' : 'border-gray-100'"
            >
              {{ c }}
            </th>
          </tr>
        </thead>
        <tbody :class="dark ? 'text-slate-300' : 'text-gray-600'">
          <tr v-for="(r, ri) in tableRows" :key="ri">
            <td
              v-for="(c, ci) in r"
              :key="ci"
              class="max-w-[260px] truncate border-b px-1.5 py-1"
              :class="dark ? 'border-white/5' : 'border-gray-50'"
              :title="String(c ?? '')"
            >
              {{ c ?? '' }}
            </td>
          </tr>
          <tr v-if="!tableRows.length">
            <td :colspan="columns.length || 1" class="py-6 text-center opacity-50">没有数据</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 文本 -->
    <div
      v-else-if="widget.type === 'text'"
      class="flex flex-1 items-center justify-center whitespace-pre-wrap px-3 text-center"
      :style="{ color: widget.color || (dark ? '#E2E8F0' : '#111827'), fontSize: `${widget.fontSize || 16}px` }"
    >
      {{ widget.title || '双击编辑文本' }}
    </div>
  </div>
</template>
