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
  /** 主题预设：{ panel, text, sub, accent, palette } */
  themePreset?: any;
  /** 联动筛选值（为空表示未联动） */
  linkValue?: string;
}>();

const emit = defineEmits<{ (e: 'pick', name: string): void }>();

const chartEl = ref<HTMLElement | null>(null);
let chart: any = null;

const rawRows = computed<any[][]>(() => props.data?.rows || []);
const columns = computed<string[]>(() => props.data?.columns || []);
const error = computed(() => props.data?.error || props.widget?.sqlError || '');

const dimIndex = computed(() => Number(props.widget?.dimIndex ?? 0));

/* ---------------- 联动筛选：在 SQL 结果上做客户端过滤 ---------------- */
const linkValue = computed(() => String(props.linkValue ?? ''));
const linkField = computed(() => String(props.widget?.linkedField ?? '').trim());
/** 联动字段在结果列中的下标；未配置时回落到维度列 / 第一列 */
const linkColIndex = computed(() => {
  if (linkField.value) return columns.value.indexOf(linkField.value);
  return Number(props.widget?.dimIndex ?? 0);
});

/** 过滤后的结果行（所有渲染都基于它） */
const rows = computed<any[][]>(() => {
  const v = linkValue.value;
  if (!v) return rawRows.value;
  const ci = linkColIndex.value;
  // 字段不存在（或越界）时不做过滤，避免把组件全部筛空
  if (ci < 0 || ci >= columns.value.length) return rawRows.value;
  return rawRows.value.filter((r) => String(r[ci] ?? '') === v);
});

const filteredEmpty = computed(() => !!linkValue.value && columns.value.length > 0 && rows.value.length === 0);

/** 表格 / 列表行点击：取联动字段的值抛给编辑器 */
function pickRow(r: any[]) {
  const i = linkColIndex.value;
  if (i < 0 || i >= r.length) return;
  const v = r[i];
  if (v !== undefined && v !== null && String(v) !== '') emit('pick', String(v));
}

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

/* ---------------- 主题预设取色 ---------------- */
const palette = computed<string[]>(() => {
  const p = props.themePreset?.palette;
  return Array.isArray(p) && p.length ? p : ['#3B82F6', '#22C55E', '#F59E0B', '#EF4444', '#8B5CF6'];
});

function num(v: any): number {
  const n = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(n) ? n : 0;
}

/** 词云：取前 20 行，按数值映射字号（纯 HTML/CSS，不引入新依赖） */
const wordItems = computed(() => {
  const list = rows.value.slice(0, 20);
  const vals = list.map((r) => num(r[valIndex.value]));
  const max = Math.max(1, ...vals);
  const min = list.length ? Math.min(...vals) : 0;
  const span = Math.max(1, max - min);
  return list.map((r, i) => {
    const value = vals[i] ?? 0;
    return {
      text: String(r[dimIndex.value] ?? ''),
      value,
      size: Math.round(12 + ((value - min) / span) * 22),
      color: palette.value[i % palette.value.length]!,
    };
  });
});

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
  const tp = props.themePreset || {};
  const type = props.widget?.type;
  const accent = props.widget?.color || tp.accent || '#3B82F6';
  const axisColor = tp.sub || (props.dark ? '#94A3B8' : '#6B7280');
  const splitColor = props.dark ? 'rgba(148,163,184,.2)' : '#F1F5F9';
  const override = customOption();
  const wrap = (base: any) => (override ? mergeDeep(base, override) : base);

  const categoryAxis = {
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
  };
  const valueAxis = {
    type: 'value',
    axisLabel: { color: axisColor, fontSize: 10 },
    splitLine: { lineStyle: { color: splitColor } },
  };

  if (type === 'pie') {
    const base = {
      color: palette.value,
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
    return wrap(base);
  }

  /* 仪表盘：取第一行第一列数值 */
  if (type === 'gauge') {
    const first = rows.value[0] || [];
    const raw = first[0];
    const firstIsNum = raw !== undefined && raw !== null && Number.isFinite(Number(raw));
    const v = firstIsNum ? num(raw) : num(first[valIndex.value] ?? raw);
    const max = Math.max(100, Math.ceil((v * 1.2) / 10) * 10);
    const base = {
      series: [
        {
          type: 'gauge',
          min: 0,
          max,
          progress: { show: true, width: 12, itemStyle: { color: accent } },
          axisLine: {
            lineStyle: { width: 12, color: [[1, props.dark ? 'rgba(148,163,184,.2)' : '#E2E8F0']] },
          },
          axisTick: { show: false },
          splitLine: { length: 8, lineStyle: { color: axisColor } },
          axisLabel: { color: axisColor, fontSize: 9, distance: 14 },
          pointer: { itemStyle: { color: accent } },
          anchor: { show: true, itemStyle: { color: accent } },
          detail: {
            fontSize: 22,
            color: accent,
            offsetCenter: [0, '66%'],
            formatter: (n: number) => fmtNum(n),
          },
          title: { show: false },
          data: [{ value: v, name: props.widget?.title || '' }],
        },
      ],
    };
    return wrap(base);
  }

  /* 雷达：取前若干行，indicator 用维度列（默认第一列）名 */
  if (type === 'radar') {
    const list = rows.value.slice(0, 8);
    const maxV = Math.max(1, ...list.map((r) => num(r[valIndex.value])));
    const base = {
      color: palette.value,
      tooltip: { trigger: 'item' },
      radar: {
        indicator: list.map((r) => ({ name: String(r[dimIndex.value] ?? ''), max: maxV })),
        radius: '62%',
        center: ['50%', '52%'],
        axisName: { color: axisColor, fontSize: 9 },
        axisLine: { lineStyle: { color: splitColor } },
        splitLine: { lineStyle: { color: splitColor } },
        splitArea: {
          areaStyle: {
            color: props.dark ? ['rgba(255,255,255,.02)', 'rgba(255,255,255,.05)'] : ['#FFFFFF', '#F8FAFC'],
          },
        },
      },
      series: [
        {
          type: 'radar',
          symbolSize: 4,
          lineStyle: { color: accent, width: 2 },
          itemStyle: { color: accent },
          areaStyle: { opacity: 0.25 },
          data: [
            {
              value: list.map((r) => num(r[valIndex.value])),
              name: props.widget?.title || '指标',
            },
          ],
        },
      ],
    };
    return wrap(base);
  }

  /* 堆叠柱：数值列各成一条 series，全部 stack: 'total' */
  if (type === 'barStack') {
    const stackCols = columns.value
      .map((c, i) => ({ c, i }))
      .filter(({ i }) => i !== dimIndex.value && rows.value.some((r) => typeof r[i] === 'number'))
      .slice(0, 5);
    const seriesCols = stackCols.length
      ? stackCols
      : [{ c: columns.value[valIndex.value] || '数值', i: valIndex.value }];
    const base = {
      color: palette.value,
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      ...(seriesCols.length > 1
        ? { legend: { top: 0, textStyle: { color: axisColor, fontSize: 10 } } }
        : {}),
      grid: {
        left: 48,
        right: 18,
        top: seriesCols.length > 1 ? 36 : 26,
        bottom: 30,
        containLabel: true,
      },
      xAxis: categoryAxis,
      yAxis: valueAxis,
      series: seriesCols.map((sc) => ({
        name: sc.c || '数值',
        type: 'bar',
        stack: 'total',
        barMaxWidth: 28,
        data: rows.value.map((r) => num(r[sc.i])),
      })),
    };
    return wrap(base);
  }

  const isLine = type === 'line' || type === 'area';
  const isH = type === 'barH';
  const isScatter = type === 'scatter';
  const base = {
    color: [accent],
    tooltip: { trigger: 'axis' },
    grid: { left: isH ? 78 : 48, right: 18, top: 26, bottom: 30, containLabel: true },
    xAxis: isH ? { ...valueAxis } : categoryAxis,
    yAxis: isH ? { ...categoryAxis, axisLabel: { ...categoryAxis.axisLabel, rotate: 0 } } : valueAxis,
    series: [
      {
        type: isLine ? 'line' : isScatter ? 'scatter' : 'bar',
        data: values.value,
        ...(isLine ? { smooth: true, lineStyle: { width: 2 } } : {}),
        ...(isScatter ? { symbolSize: 9 } : {}),
        ...(type === 'area' ? { areaStyle: { opacity: 0.28 } } : {}),
        ...(isLine || isScatter
          ? {}
          : {
              barMaxWidth: 28,
              itemStyle: { borderRadius: isH ? [0, 4, 4, 0] : [4, 4, 0, 0] },
            }),
      },
    ],
  };
  return wrap(base);
}

function renderChart() {
  if (!chartEl.value) return;
  if (!chart) {
    chart = echarts.init(chartEl.value);
    // 点图联动：把点击项 name 抛给编辑器（仅类目型图表有意义）
    chart.on('click', (p: any) => {
      const clickable = ['bar', 'line', 'pie', 'barStack', 'barH', 'area', 'scatter'];
      if (!clickable.includes(String(props.widget?.type))) return;
      const n = p?.name ?? p?.data?.name ?? '';
      if (n !== undefined && n !== null && String(n) !== '') emit('pick', String(n));
    });
  }
  chart.setOption(buildOption(), true);
  chart.resize();
}

const needChart = computed(() =>
  ['bar', 'line', 'pie', 'barStack', 'barH', 'area', 'scatter', 'gauge', 'radar'].includes(
    String(props.widget?.type),
  ),
);

watch(
  () => [
    props.data,
    props.linkValue,
    props.themePreset,
    props.widget?.type,
    props.widget?.color,
    props.widget?.dimIndex,
    props.widget?.valIndex,
    props.widget?.linkedField,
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
  ro?.disconnect?.();
  ro = null;
  if (el) {
    ro = new ResizeObserver(() => chart?.resize?.());
    ro.observe(el);
  } else {
    // 组件类型切到非图表时销毁实例，避免复用已脱离 DOM 的旧实例
    chart?.dispose?.();
    chart = null;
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
      <span
        v-if="linkValue && columns.length && linkColIndex >= 0"
        class="shrink-0 rounded bg-amber-100 px-1 text-[9px] text-amber-700 dark:bg-amber-500/20 dark:text-amber-300"
      >
        联动 {{ linkValue }}
      </span>
      <span v-if="data?.rowCount !== undefined" class="ml-auto shrink-0 text-[10px] opacity-50">
        {{ data?.rowCount }} 行
      </span>
    </div>

    <div v-if="error" class="m-2 rounded border border-rose-200 bg-rose-50 px-2 py-1 text-[11px] text-rose-600">
      {{ error }}
    </div>

    <div v-if="filteredEmpty" class="mx-2 mt-1 rounded bg-amber-50 px-2 py-1 text-[10px] text-amber-600">
      联动「{{ linkValue }}」无匹配数据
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
        class="flex cursor-pointer items-center gap-2 text-[11px] hover:opacity-70"
        :class="dark ? 'text-slate-300' : 'text-gray-600'"
        @click.stop="emit('pick', c)"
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

    <!-- 词云：HTML/CSS 渲染，按数值调字号，不引入新依赖 -->
    <div
      v-else-if="widget.type === 'word'"
      class="flex min-h-0 flex-1 flex-wrap content-center items-center justify-center gap-x-2 gap-y-1 overflow-hidden px-2"
    >
      <span
        v-for="(it, i) in wordItems"
        :key="it.text + i"
        class="cursor-pointer leading-none transition hover:opacity-70"
        :style="{ color: it.color, fontSize: `${it.size}px` }"
        :title="`${it.text}：${it.value}`"
        @click.stop="emit('pick', it.text)"
      >
        {{ it.text }}
      </span>
      <div v-if="!wordItems.length" class="py-6 text-center text-[11px] opacity-50">没有数据</div>
    </div>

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
          <tr v-for="(r, ri) in tableRows" :key="ri" class="cursor-pointer hover:bg-black/5" @click.stop="pickRow(r)">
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
