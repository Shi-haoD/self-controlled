<script lang="ts" setup>
/**
 * 概览 · 分析页
 * 全部数据来自日常记录 / 项目 / 问题 / 计划
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';

import * as echarts from 'echarts';

import { bizApi } from '#/api/biz';

const loading = ref(false);
const records = ref<any[]>([]);
const projects = ref<any[]>([]);
const issues = ref<any[]>([]);
const plans = ref<any[]>([]);

const charts: Record<string, any> = {};
const els: Record<string, any> = {};

function setEl(key: string, el: any) {
  if (el) els[key] = el;
}

function render(key: string, option: any) {
  const el = els[key];
  if (!el) return;
  if (!charts[key]) charts[key] = echarts.init(el);
  charts[key].setOption(option, true);
}

/* ---------- 数据计算 ---------- */
const today = new Date();
const monthKey = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`;

/* ---------- 统计区间：默认当月，可切月 / 自定义 ---------- */
const periodMode = ref<'month' | 'range'>('month');
function ym(d: Date) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}
function ymd(d: Date) {
  return `${ym(d)}-${String(d.getDate()).padStart(2, '0')}`;
}
const monthValue = ref(ym(today));
const rangeValue = ref<[string, string]>([
  `${monthKey}-01`,
  ymd(new Date(today.getFullYear(), today.getMonth() + 1, 0)),
]);

const periodRange = computed<[string, string]>(() => {
  if (periodMode.value === 'range' && rangeValue.value) return rangeValue.value;
  const mv = monthValue.value || monthKey;
  const [y, m] = mv.split('-').map(Number);
  const last = new Date(y, m, 0).getDate();
  return [`${mv}-01`, `${mv}-${String(last).padStart(2, '0')}`];
});

const periodLabel = computed(() => {
  if (periodMode.value === 'range' && rangeValue.value) {
    return `${rangeValue.value[0]} ~ ${rangeValue.value[1]}`;
  }
  const [y, m] = (monthValue.value || monthKey).split('-');
  return `${y} 年 ${Number(m)} 月`;
});

function inPeriod(r: any) {
  const d = String(r?.work_date || '').slice(0, 10);
  if (!d) return false;
  const [s, e] = periodRange.value;
  return d >= s && d <= e;
}

/** 纯休息行：只记了休息（没有工作类型、没有工作内容）——不算“一条记录” */
function isRestOnly(r: any): boolean {
  const noType = !String(r?.work_type || '').trim();
  const noContent = !String(r?.content || '').trim();
  const hasRest = Number(r?.rest_hours || 0) > 0 || Boolean(String(r?.rest_type || '').trim());
  return noType && noContent && hasRest;
}

/** 真正的工作记录（排除纯休息行） */
const workRecords = computed(() => records.value.filter((r) => !isRestOnly(r)));

const periodRecords = computed(() => records.value.filter(inPeriod));
const periodWorkRecords = computed(() => workRecords.value.filter(inPeriod));
const monthHours = computed(() =>
  periodWorkRecords.value.reduce((n, r) => n + Number(r.actual_hours || 0), 0),
);
const monthRest = computed(() =>
  periodWorkRecords.value.reduce((n, r) => n + Number(r.rest_hours || 0), 0),
);
const totalHours = computed(() =>
  records.value.reduce((n, r) => n + Number(r.actual_hours || 0), 0),
);
const totalRest = computed(() =>
  records.value.reduce((n, r) => n + Number(r.rest_hours || 0), 0),
);
const projectCount = computed(() => new Set(periodWorkRecords.value.map((r) => r.project).filter(Boolean)).size);
const openIssues = computed(() =>
  issues.value.filter((i) => !['已解决', '已完成', '关闭'].includes(String(i.status || ''))),
);
const planDone = computed(() => {
  const total = plans.value.length;
  if (!total) return 0;
  const done = plans.value.filter((p) => ['完成', '已完成'].includes(String(p.status || ''))).length;
  return Math.round((done / total) * 100);
});

const periodRestHours = computed(() =>
  periodRecords.value.reduce((n, r) => n + Number(r.rest_hours || 0), 0),
);
// 休息天数不含请假（请假单独用「本期请假天数」），避免半天假被重复计一次
const periodRestOnlyHours = computed(() =>
  periodRecords.value.reduce(
    (n, r) => (String(r.rest_type || '').includes('请假') ? n : n + Number(r.rest_hours || 0)),
    0,
  ),
);
const periodLeaveHours = computed(() =>
  periodRecords.value.reduce(
    (n, r) => (String(r.rest_type || '').includes('请假') ? n + Number(r.rest_hours || 0) : n),
    0,
  ),
);
const kpi = computed(() => [
  { label: '本期记录', value: `${periodWorkRecords.value.length} 条`, color: 'text-blue-600' },
  { label: '本期工作天数', value: `${new Set(periodWorkRecords.value.map((r) => r.work_date)).size} 天`, color: 'text-gray-800' },
  {
    label: '本期休息天数',
    value: `${Number((periodRestOnlyHours.value / 8).toFixed(1))} 天`,
    color: 'text-orange-500',
  },
  {
    label: '本期请假',
    value: `${Number((periodLeaveHours.value / 8).toFixed(1))} 天`,
    color: 'text-rose-500',
  },
  { label: '累计记录', value: `${workRecords.value.length} 条`, color: 'text-indigo-600' },
  { label: '本期项目', value: `${projectCount.value} 个`, color: 'text-emerald-600' },
  { label: '待处理问题', value: `${openIssues.value.length} 个`, color: 'text-rose-600' },
]);

/* ---------- 图表 ---------- */
function trendOption() {
  // 按选中区间逐日统计
  const map: Record<string, number> = {};
  for (const r of periodWorkRecords.value) {
    const d = String(r.work_date || '');
    if (!d) continue;
    map[d] = (map[d] || 0) + 1;
  }
  const days: string[] = [];
  const vals: number[] = [];
  const weekends: boolean[] = [];
  const [pStart, pEnd] = periodRange.value;
  const startDate = new Date(`${pStart}T00:00:00`);
  const endDate = new Date(`${pEnd}T00:00:00`);
  const span = Math.max(1, Math.round((endDate.getTime() - startDate.getTime()) / 86400000) + 1);
  for (let i = 0; i < span; i += 1) {
    const d = new Date(startDate.getTime() + i * 86400000);
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    days.push(key.slice(5));
    vals.push(Number(map[key] || 0));
    weekends.push(d.getDay() === 0 || d.getDay() === 6);
  }
  // 7 日移动平均：看整体趋势，抵消单日波动
  const avg = vals.map((_, i) => {
    const from = Math.max(0, i - 6);
    const seg = vals.slice(from, i + 1);
    return Number((seg.reduce((a, b) => a + b, 0) / seg.length).toFixed(1));
  });

  const total = vals.reduce((a, b) => a + b, 0);
  const maxVal = Math.max(...vals);

  return {
    title: {
      text: `共 ${total} 条 · 日均 ${(total / Math.max(1, span)).toFixed(1)} 条 · 最高 ${maxVal} 条`,
      left: 0,
      top: 0,
      textStyle: { fontSize: 12, fontWeight: 'normal', color: '#6B7280' },
    },
    legend: {
      top: 0,
      right: 0,
      itemWidth: 12,
      itemHeight: 8,
      textStyle: { fontSize: 11, color: '#6B7280' },
      data: ['每日记录数', '7 日平均'],
    },
    grid: { left: 44, right: 16, top: 46, bottom: 30 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (ps: any[]) => {
        const idx = ps[0]?.dataIndex ?? 0;
        const n = vals[idx];
        return `${days[idx]}${weekends[idx] ? '（周末）' : ''}<br/>记录 ${n} 条 · 7 日平均 ${avg[idx]} 条`;
      },
    },
    xAxis: {
      type: 'category',
      data: days,
      axisTick: { alignWithLabel: true },
      axisLabel: {
        fontSize: 11,
        interval: 6,
        color: '#9CA3AF',
      },
      axisLine: { lineStyle: { color: '#E5E7EB' } },
    },
    yAxis: {
      type: 'value',
      name: '记录条数',
      nameGap: 12,
      nameTextStyle: { fontSize: 11, color: '#9CA3AF' },
      minInterval: 1,
      splitLine: { lineStyle: { type: 'dashed', color: '#F3F4F6' } },
      axisLabel: { fontSize: 11, color: '#9CA3AF' },
    },
    series: [
      {
        name: '每日记录数',
        type: 'bar',
        data: vals.map((v, i) => ({
          value: v,
          itemStyle: {
            color: weekends[i] ? '#FDBA74' : '#60A5FA',
            borderRadius: [3, 3, 0, 0],
          },
        })),
        barMaxWidth: 16,
        label: {
          show: true,
          position: 'top',
          fontSize: 10,
          color: '#6B7280',
          formatter: (p: any) => (p.value > 0 ? p.value : ''),
        },
        markPoint:
          maxVal > 0
            ? {
                symbolSize: 0,
                label: { show: false },
                data: [{ type: 'max' }],
              }
            : undefined,
      },
      {
        name: '7 日平均',
        type: 'line',
        data: avg,
        smooth: true,
        symbol: 'none',
        lineStyle: { width: 2, color: '#2563EB', type: 'dashed' },
        tooltip: { show: false },
      },
    ],
  };
}

function projectOption() {
  const map: Record<string, number> = {};
  // CHART_WORK_ONLY
  for (const r of periodWorkRecords.value) {
    const p = String(r.project || '').trim();
    if (!p) continue;
    map[p] = (map[p] || 0) + 1;
  }
  const sorted = Object.entries(map).sort((a, b) => b[1] - a[1]).slice(0, 8).reverse();
  return {
    grid: { left: 8, right: 40, top: 10, bottom: 10, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: { type: 'value', splitLine: { lineStyle: { type: 'dashed' } } },
    yAxis: {
      type: 'category',
      data: sorted.map(([k]) => (k.length > 14 ? k.slice(0, 14) + '…' : k)),
      axisLabel: { fontSize: 10 },
    },
    series: [
      {
        type: 'bar',
        data: sorted.map(([, v]) => Number(v.toFixed(1))),
        barMaxWidth: 14,
        itemStyle: { color: '#3B82F6', borderRadius: [0, 3, 3, 0] },
        label: { show: true, position: 'right', fontSize: 10, formatter: '{c} 条' },
      },
    ],
  };
}

function typeOption() {
  const map: Record<string, number> = {};
  // CHART_WORK_ONLY
  for (const r of periodWorkRecords.value) {
    const t = (r.work_type || '').trim();
    if (!t || t === '未分类' || t === '未填写') continue;
    map[t] = (map[t] || 0) + 1;
  }
  return {
    tooltip: { trigger: 'item', formatter: '{b}: {c} 条 ({d}%)' },
    legend: { bottom: 0, textStyle: { fontSize: 10 }, itemWidth: 10, itemHeight: 8 },
    series: [
      {
        type: 'pie',
        radius: ['46%', '70%'],
        center: ['50%', '44%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: '#fff', borderWidth: 2 },
        label: { show: false },
        data: Object.entries(map)
          .sort((a, b) => b[1] - a[1])
          .map(([name, value]) => ({ name, value: Number(value.toFixed(1)) })),
      },
    ],
  };
}

function difficultyOption() {
  const map: Record<string, number> = {};
  // CHART_WORK_ONLY
  for (const r of periodWorkRecords.value) {
    const d = (r.difficulty || '').trim();
    if (!d || d === '未填' || d === '未填写') continue;
    map[d] = (map[d] || 0) + 1;
  }
  const colors: Record<string, string> = {
    简单: '#93C5FD',
    一般: '#FCD34D',
    难: '#F87171',
    从零开始: '#FDBA74',
    特殊任务: '#C4B5FD',
    未填: '#D1D5DB',
  };
  return {
    tooltip: { trigger: 'item', formatter: '{b}: {c} 条 ({d}%)' },
    legend: { bottom: 0, textStyle: { fontSize: 10 }, itemWidth: 10, itemHeight: 8 },
    series: [
      {
        type: 'pie',
        radius: '64%',
        center: ['50%', '44%'],
        itemStyle: { borderColor: '#fff', borderWidth: 2 },
        label: { show: false },
        data: Object.entries(map).map(([name, value]) => ({
          name,
          value,
          itemStyle: { color: colors[name] || '#93C5FD' },
        })),
      },
    ],
  };
}

const recent = computed(() =>
  [...periodRecords.value]
    .sort((a, b) => String(b.work_date || '').localeCompare(String(a.work_date || '')))
    .slice(0, 8),
);

/** 切换统计区间后重绘 */
function onPeriodChange() {
  setTimeout(renderAll, 30);
}

const projectList = computed(() =>
  [...projects.value]
    .sort((a, b) => Number(b.progress || 0) - Number(a.progress || 0))
    .slice(0, 6),
);

function renderAll() {
  render('trend', trendOption());
  render('project', projectOption());
  render('type', typeOption());
  render('difficulty', difficultyOption());
}

function resize() {
  Object.values(charts).forEach((c) => c?.resize?.());
}

async function load() {
  loading.value = true;
  try {
    const [rd, pj, is, pl] = await Promise.all([
      bizApi.list('biz', 'daily', { page: 1, pageSize: 2000 }),
      bizApi.list('biz', 'projects', { page: 1, pageSize: 200 }),
      bizApi.list('biz', 'issues', { page: 1, pageSize: 200 }),
      bizApi.list('biz', 'plans', { page: 1, pageSize: 200 }),
    ]);
    records.value = rd.items || [];
    projects.value = pj.items || [];
    issues.value = is.items || [];
    plans.value = pl.items || [];
    setTimeout(renderAll, 60);
  } catch {
    /* ignore */
  } finally {
    loading.value = false;
  }
}

let ro: any = null;
onMounted(async () => {
  await load();
  ro = new ResizeObserver(() => resize());
  Object.values(els).forEach((el) => el && ro.observe(el));
});

onBeforeUnmount(() => {
  ro?.disconnect();
  Object.values(charts).forEach((c) => c?.dispose?.());
});
</script>

<template>
  <div v-loading="loading" class="flex h-full w-full flex-col gap-2 overflow-auto p-3">
    <!-- 统计区间 -->
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <el-radio-group v-model="periodMode" size="small" @change="onPeriodChange">
        <el-radio-button value="month">按月</el-radio-button>
        <el-radio-button value="range">自定义区间</el-radio-button>
      </el-radio-group>
      <el-date-picker
        v-if="periodMode === 'month'"
        v-model="monthValue"
        type="month"
        size="small"
        value-format="YYYY-MM"
        placeholder="选择月份"
        style="width: 140px"
        @change="onPeriodChange"
      />
      <el-date-picker
        v-else
        v-model="rangeValue"
        type="daterange"
        size="small"
        unlink-panels
        value-format="YYYY-MM-DD"
        start-placeholder="开始"
        end-placeholder="结束"
        style="width: 260px"
        @change="onPeriodChange"
      />
      <span class="text-xs text-gray-400">统计区间：{{ periodLabel }}</span>
      <span class="ml-auto text-xs text-gray-400">
        本期 {{ periodWorkRecords.length }} 条工作记录 · 累计 {{ workRecords.length }} 条
      </span>
    </div>

    <!-- KPI -->
    <div class="grid grid-cols-1 gap-2 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-6">
      <div
        v-for="k in kpi"
        :key="k.label"
        class="rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
      >
        <div class="text-xs text-gray-400">{{ k.label }}</div>
        <div class="mt-0.5 text-xl font-semibold" :class="k.color">{{ k.value }}</div>
      </div>
    </div>

    <!-- 趋势 + 项目 -->
    <div class="grid grid-cols-1 gap-2 xl:grid-cols-3">
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900 xl:col-span-2">
        <div class="mb-0.5 text-sm font-medium text-gray-700 dark:text-gray-200">
          每日记录条数
        </div>
        <div class="mb-1 text-xs text-gray-400">
          柱子＝当天记了几条工作记录（<span class="text-orange-500">橙色=周末</span>），虚线＝7 日平均
        </div>
        <div :ref="(el) => setEl('trend', el)" style="height: 240px"></div>
      </div>
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">项目记录数 Top 8</div>
        <div :ref="(el) => setEl('project', el)" style="height: 240px"></div>
      </div>
    </div>

    <!-- 分布 -->
    <div class="grid grid-cols-1 gap-2 sm:grid-cols-2 md:grid-cols-3">
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">工作类型占比（条数）</div>
        <div :ref="(el) => setEl('type', el)" style="height: 230px"></div>
      </div>
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">难易程度分布</div>
        <div :ref="(el) => setEl('difficulty', el)" style="height: 230px"></div>
      </div>
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 flex items-center text-xs font-medium text-gray-500">
          项目进度
          <span class="ml-auto font-normal text-gray-400">共 {{ projects.length }} 个</span>
        </div>
        <div class="flex flex-col gap-1.5 overflow-auto" style="height: 230px">
          <div v-for="p in projectList" :key="p.id">
            <div class="flex items-center text-xs">
              <span class="truncate">{{ p.name }}</span>
              <span class="ml-auto text-gray-400">{{ p.progress || 0 }}%</span>
            </div>
            <el-progress
              :percentage="Number(p.progress || 0)"
              :stroke-width="6"
              :show-text="false"
              color="#3B82F6"
            />
          </div>
          <div v-if="!projectList.length" class="py-8 text-center text-xs text-gray-400">
            还没有项目
          </div>
        </div>
      </div>
    </div>

    <!-- 最近记录 + 待处理问题 -->
    <div class="grid grid-cols-1 gap-2 xl:grid-cols-3">
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900 xl:col-span-2">
        <div class="mb-1 text-xs font-medium text-gray-500">最近工作记录</div>
        <table class="w-full text-xs">
          <tbody>
            <tr v-for="r in recent" :key="r.id" class="border-b last:border-0 dark:border-gray-800">
              <td class="py-1 pr-2 text-gray-400">{{ r.work_date }}</td>
              <td class="py-1 pr-2">
                <span class="rounded bg-blue-50 px-1 py-0.5 text-[11px] text-blue-700">
                  {{ r.project || '-' }}
                </span>
              </td>
              <td class="truncate py-1 pr-2 text-gray-600 dark:text-gray-300">{{ r.content }}</td>
              <td class="whitespace-nowrap py-1 text-right font-medium text-blue-600">
                {{ r.actual_hours }}h
              </td>
            </tr>
          </tbody>
        </table>
        <div v-if="!recent.length" class="py-8 text-center text-xs text-gray-400">暂无记录</div>
      </div>

      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 flex items-center text-xs font-medium text-gray-500">
          待处理问题
          <span class="ml-auto font-normal text-rose-500">{{ openIssues.length }} 个</span>
        </div>
        <div class="flex flex-col gap-1 overflow-auto" style="max-height: 230px">
          <div
            v-for="i in openIssues.slice(0, 8)"
            :key="i.id"
            class="rounded border px-2 py-1.5 text-xs dark:border-gray-700"
          >
            <div class="flex items-center gap-1">
              <span class="truncate font-medium">{{ i.title }}</span>
              <el-tag v-if="i.severity" size="small" type="danger">{{ i.severity }}</el-tag>
            </div>
            <div class="mt-0.5 flex gap-2 text-gray-400">
              <span>{{ i.project || '未关联项目' }}</span>
              <span v-if="i.status">· {{ i.status }}</span>
            </div>
          </div>
          <div v-if="!openIssues.length" class="py-8 text-center text-xs text-gray-400">
            没有待处理问题 🎉
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
