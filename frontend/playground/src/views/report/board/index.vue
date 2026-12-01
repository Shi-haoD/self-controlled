<script lang="ts" setup>
/**
 * 汇报中心 · 数据看板
 * 以「记录条数」为主（每天工时基本固定 8h），热力图用 ECharts heatmap + 连续色阶
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';

import { useRouter } from 'vue-router';

import * as echarts from 'echarts';
import { ElMessage } from 'element-plus';

import ModelPicker from '#/components/model-picker/index.vue';
import { requestClient } from '#/api/request';
import { reportApi } from '#/api/report';

const router = useRouter();
const data = ref<any>({});
const loading = ref(false);

const aiOpen = ref(false);
const aiLoading = ref(false);
const aiForm = ref({ topic: '', kind: 'project', year: new Date().getFullYear() });

const pptOpen = ref(false);
const pptLoading = ref(false);
const pptForm = ref<{ name: string; templateId: number | null; model: string }>({
  name: '',
  templateId: null,
  model: '',
});
const templates = ref<any[]>([]);
const pptProviderId = ref<number | null>(null);
const models = ref<string[]>([]);

const instances: Record<string, any> = {};
/** 热力图容器高度（按格子大小自适应） */
const heatHeight = ref(240);
const els: Record<string, any> = {};

/** 统一图表主题：字体基准 14px */
const BASE = {
  textStyle: { fontSize: 14, fontFamily: 'system-ui, -apple-system, "Microsoft YaHei", sans-serif' },
  legend: { textStyle: { fontSize: 13 } },
};

function setEl(key: string, el: any) {
  if (el) els[key] = el;
}

function render(key: string, option: any) {
  const el = els[key];
  if (!el) return;
  if (!instances[key]) instances[key] = echarts.init(el);
  instances[key].setOption({ ...BASE, ...option }, true);
}

const totals = computed(() => data.value?.totals || {});
const oneDim = computed(() => data.value?.oneDim || {});

/* ---------------- 单维 ---------------- */
function projectRankOption() {
  const list = (oneDim.value.projectRankByCount || oneDim.value.projectRank || [])
    .slice(0, 15)
    .reverse();
  return {
    grid: { left: 8, right: 52, top: 8, bottom: 8, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: '{b}: {c} 条' },
    xAxis: { type: 'value', splitLine: { lineStyle: { type: 'dashed' } }, axisLabel: { fontSize: 12 } },
    yAxis: {
      type: 'category',
      data: list.map((x: any) => (x.name.length > 12 ? x.name.slice(0, 12) + '…' : x.name)),
      axisLabel: { fontSize: 12 },
    },
    series: [
      {
        type: 'bar',
        barMaxWidth: 14,
        itemStyle: { color: '#3B82F6', borderRadius: [0, 4, 4, 0] },
        label: { show: true, position: 'right', fontSize: 12, formatter: '{c}' },
        data: list.map((x: any) => x.count),
      },
    ],
  };
}

function weekdayOption() {
  const list = oneDim.value.byWeekday || [];
  return {
    grid: { left: 44, right: 14, top: 20, bottom: 26 },
    tooltip: { trigger: 'axis', formatter: '{b}: {c} 条' },
    xAxis: { type: 'category', data: list.map((x: any) => x.name), axisLabel: { fontSize: 12 } },
    yAxis: { type: 'value', name: '条', nameTextStyle: { fontSize: 12 }, axisLabel: { fontSize: 12 } },
    series: [
      {
        type: 'bar',
        barMaxWidth: 28,
        itemStyle: {
          borderRadius: [4, 4, 0, 0],
          color: (p: any) => (p.dataIndex >= 5 ? '#F59E0B' : '#60A5FA'),
        },
        label: { show: true, position: 'top', fontSize: 12 },
        data: list.map((x: any) => x.count),
      },
    ],
  };
}

function monthTrendOption() {
  const list = oneDim.value.byMonth || [];
  return {
    // legend 移到右上，避免压住 x 轴刻度
    legend: {
      top: 0,
      right: 6,
      itemWidth: 12,
      itemHeight: 8,
      textStyle: { fontSize: 11, color: '#6B7280' },
    },
    grid: { left: 48, right: 16, top: 34, bottom: 26 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: list.map((x: any) => x.month), axisLabel: { fontSize: 12 } },
    yAxis: { type: 'value', name: '条', nameTextStyle: { fontSize: 12 }, axisLabel: { fontSize: 12 } },
    series: [
      {
        name: '记录数',
        type: 'line',
        smooth: true,
        symbolSize: 5,
        lineStyle: { width: 2, color: '#2563EB' },
        areaStyle: { opacity: 0.12 },
        data: list.map((x: any) => x.count),
      },
    ],
  };
}

function typeBarOption() {
  const list = (oneDim.value.byType || []).slice(0, 10);
  return {
    grid: { left: 8, right: 48, top: 8, bottom: 8, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: '{b}: {c} 条' },
    xAxis: { type: 'value', splitLine: { lineStyle: { type: 'dashed' } }, axisLabel: { fontSize: 12 } },
    yAxis: {
      type: 'category',
      data: list.map((x: any) => x.name).reverse(),
      axisLabel: { fontSize: 12 },
    },
    series: [
      {
        type: 'bar',
        barMaxWidth: 14,
        itemStyle: { color: '#8B5CF6', borderRadius: [0, 4, 4, 0] },
        label: { show: true, position: 'right', fontSize: 12, formatter: '{c}' },
        data: list.map((x: any) => x.count).reverse(),
      },
    ],
  };
}

function difficultyPieOption() {
  const list = oneDim.value.byDifficulty || [];
  return {
    tooltip: { trigger: 'item', formatter: '{b}: {c} 条 ({d}%)' },
    legend: { bottom: 0, itemWidth: 12, itemHeight: 9, textStyle: { fontSize: 12 } },
    series: [
      {
        type: 'pie',
        radius: ['42%', '66%'],
        center: ['50%', '44%'],
        itemStyle: { borderColor: '#fff', borderWidth: 2 },
        label: { show: false },
        data: list.map((x: any) => ({ name: x.name, value: x.count })),
      },
    ],
  };
}

function urgencyPieOption() {
  const list = oneDim.value.byUrgency || [];
  const colors: Record<string, string> = { 低: '#34D399', 中: '#FBBF24', 高: '#F87171' };
  return {
    tooltip: { trigger: 'item', formatter: '{b}: {c} 条 ({d}%)' },
    legend: { bottom: 0, itemWidth: 12, itemHeight: 9, textStyle: { fontSize: 12 } },
    series: [
      {
        type: 'pie',
        radius: '62%',
        center: ['50%', '44%'],
        itemStyle: { borderColor: '#fff', borderWidth: 2 },
        label: { show: false },
        data: list.map((x: any) => ({
          name: x.name,
          value: x.count,
          itemStyle: { color: colors[x.name] },
        })),
      },
    ],
  };
}

function restTypeOption() {
  const list = (oneDim.value.byRest || []).filter((x: any) => x.name !== '未填');
  return {
    grid: { left: 8, right: 48, top: 8, bottom: 8, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: '{b}: {c} 条' },
    xAxis: { type: 'value', splitLine: { lineStyle: { type: 'dashed' } }, axisLabel: { fontSize: 12 } },
    yAxis: {
      type: 'category',
      data: list.map((x: any) => x.name).reverse(),
      axisLabel: { fontSize: 12 },
    },
    series: [
      {
        type: 'bar',
        barMaxWidth: 14,
        itemStyle: { color: '#FB923C', borderRadius: [0, 4, 4, 0] },
        label: { show: true, position: 'right', fontSize: 12, formatter: '{c}' },
        data: list.map((x: any) => x.count).reverse(),
      },
    ],
  };
}

/* ---------------- 多维 ---------------- */
/** 日历热力图：ECharts heatmap + 连续色阶；没有记录（0/空）的格子不渲染 */
const weekdayCats = ['一', '二', '三', '四', '五', '六', '日'];

function heatmapOption() {
  // 近一年日历热力：一格 = 一天；无记录的格子画成浅灰（不计入统计）
  const days = data.value?.heatmap || [];
  const map = new Map<string, number>();
  for (const d of days) {
    const c = Number(d.count ?? 0);
    if (Number.isFinite(c) && c > 0) map.set(d.date, c);
  }

  const end = new Date();
  const start = new Date();
  start.setDate(start.getDate() - 364);
  const offset = (start.getDay() + 6) % 7; // 对齐到周一
  start.setDate(start.getDate() - offset);

  const totalDays = Math.round((end.getTime() - start.getTime()) / 86400000) + 1;
  const weekCount = Math.ceil(totalDays / 7);

  const cells: any[] = [];
  const cellDates: string[] = [];
  const monthTicks: Array<[number, string]> = [];
  let lastMonth = -1;
  let activeDays = 0;
  let maxCount = 0;

  for (let i = 0; i < totalDays; i += 1) {
    const d = new Date(start.getTime() + i * 86400000);
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    const week = Math.floor(i / 7);
    const dow = (d.getDay() + 6) % 7;
    if (dow === 0 && d.getMonth() !== lastMonth) {
      lastMonth = d.getMonth();
      monthTicks.push([week, `${d.getMonth() + 1}月`]);
    }
    const v = map.get(key) ?? 0;
    cells.push([week, dow, v]);
    cellDates.push(key);
    if (v > 0) {
      activeDays += 1;
      maxCount = Math.max(maxCount, v);
    }
  }

  // HEAT_V2：留出标签宽度后让网格自适应铺满，避免右侧空白 / 标签被压
  const HEAT_LEFT = 6;
  const availW = (els.heatmap?.clientWidth || 1100) - HEAT_LEFT - 12;
  const CELL = Math.max(8, Math.min(40, Math.floor(availW / weekCount)));
  heatHeight.value = 7 * CELL + 92;
  const plotHeight = 7 * CELL;

  return {
    title: {
      text: `近一年 ${activeDays} 天有记录 · 单日最多 ${maxCount} 条`,
      left: 0,
      top: 0,
      textStyle: { fontSize: 12, fontWeight: 'normal', color: '#9CA3AF' },
    },
    tooltip: {
      formatter: (p: any) => {
        const dt = cellDates[p.dataIndex] ?? '';
        const n = Number(p.data[2] || 0);
        const wd = ['一', '二', '三', '四', '五', '六', '日'][p.data[1]];
        return `${dt}（周${wd}）<br/>${n > 0 ? `记录 ${n} 条` : '无记录'}`;
      },
    },
    grid: { left: HEAT_LEFT, right: 8, top: 40, height: plotHeight },
    xAxis: {
      type: 'value',
      min: 0,
      max: weekCount,
      interval: 1,
      splitLine: { show: false },
      axisTick: { show: false },
      axisLine: { show: false },
      axisLabel: {
        fontSize: 11,
        color: '#9CA3AF',
        interval: 0,
        hideOverlap: false,
        formatter: (val: number) => {
          const hit = monthTicks.find((t) => t[0] === val);
          return hit ? hit[1] : '';
        },
      } as any,
    },
    yAxis: {
      type: 'category',
      data: weekdayCats,
      inverse: true,
      splitLine: { show: false },
      axisTick: { show: false },
      axisLine: { show: false },
      axisLabel: { show: false },
    },
    visualMap: {
      type: 'piecewise',
      orient: 'horizontal',
      left: 'center',
      bottom: 0,
      itemWidth: 11,
      itemHeight: 11,
      itemGap: 8,
      textStyle: { fontSize: 11, color: '#9CA3AF' },
      outOfRange: { color: '#EBEDF0' },
      pieces: [
        { min: 4, max: 99999, label: '4 条以上', color: '#196127' },
        { min: 3, max: 3, label: '3 条', color: '#239A3B' },
        { min: 2, max: 2, label: '2 条', color: '#7BC96F' },
        { min: 1, max: 1, label: '1 条', color: '#C6E48B' },
        { value: 0, label: '无记录', color: '#EBEDF0' },
      ],
    },
    series: [
      {
        type: 'heatmap',
        data: cells,
        itemStyle: { borderColor: '#FFFFFF', borderWidth: 1.5, borderRadius: 2.5 },
        emphasis: { itemStyle: { borderColor: '#111827', borderWidth: 1, opacity: 1 } },
      },
    ],
  };
}

function treemapOption() {
  const tree = (data.value?.treemap || []).filter((t: any) => Number(t.count) > 0);
  return {
    tooltip: { formatter: (p: any) => `${p.name}: ${p.value} 条` },
    series: [
      {
        type: 'treemap',
        roam: false,
        nodeClick: false,
        breadcrumb: { show: false },
        label: { fontSize: 12, overflow: 'truncate' },
        data: tree.map((t: any) => ({ name: t.name, value: t.count || 0 })),
      },
    ],
  };
}

function sankeyOption() {
  const s = data.value?.sankey || { nodes: [], links: [] };
  return {
    tooltip: { trigger: 'item' },
    series: [
      {
        type: 'sankey',
        data: s.nodes.map((n: any) => ({ name: n.name })),
        links: s.links.map((l: any) => ({ source: l.source, target: l.target, value: l.value })),
        label: { fontSize: 11 },
        lineStyle: { color: 'gradient', curveness: 0.5, opacity: 0.3 },
      },
    ],
  };
}

function matrixOption() {
  const m = data.value?.matrix || { months: [], projects: [], counts: [] };
  const cells = (m.counts || []).filter((c: any[]) => Number(c[2]) > 0);
  const maxV = Math.max(1, ...cells.map((c: any[]) => Number(c[2])));
  return {
    grid: { left: 110, right: 20, top: 34, bottom: 40 },
    tooltip: { formatter: (p: any) => `${p.data[1]} / ${p.data[0]}: ${p.data[2]} 条` },
    xAxis: { type: 'category', data: m.months, axisLabel: { fontSize: 11, rotate: 40 } },
    yAxis: { type: 'category', data: m.projects, axisLabel: { fontSize: 11 } },
    visualMap: {
      min: 1,
      max: maxV,
      orient: 'horizontal',
      right: 8,
      top: 0,
      itemWidth: 12,
      itemHeight: 70,
      textStyle: { fontSize: 11, color: '#6B7280' },
      inRange: { color: ['#DBEAFE', '#60A5FA', '#2563EB', '#1E3A8A'] },
    },
    series: [
      { type: 'heatmap', data: cells.map((c: any[]) => [c[1], c[0], c[2]]), itemStyle: { borderRadius: 2 } },
    ],
  };
}

function crossOption() {
  const raw = data.value?.cross || {};
  const bad = (k: string) => !k || k.startsWith('未填');
  const diffs = Object.keys(raw).filter((k) => !bad(k));
  const cross: Record<string, any> = {};
  for (const d of diffs) {
    const inner: Record<string, number> = {};
    for (const [u, v] of Object.entries(raw[d] || {})) {
      if (!bad(u)) inner[u] = Number(v);
    }
    if (Object.keys(inner).length) cross[d] = inner;
  }
  const urgs = [...new Set(Object.values(cross).flatMap((x: any) => Object.keys(x)))];
  return {
    grid: { left: 50, right: 20, top: 34, bottom: 30 },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    legend: { top: 0, itemWidth: 12, itemHeight: 9, textStyle: { fontSize: 12 } },
    xAxis: { type: 'category', data: diffs, axisLabel: { fontSize: 12 } },
    yAxis: { type: 'value', name: '条', nameTextStyle: { fontSize: 12 }, axisLabel: { fontSize: 12 } },
    series: urgs.map((u) => ({
      name: u,
      type: 'bar',
      stack: 'total',
      barMaxWidth: 36,
      data: diffs.map((d) => Number((cross[d] || {})[u] || 0)),
    })),
  };
}

function renderAll() {
  render('projectRank', projectRankOption());
  render('weekday', weekdayOption());
  render('monthTrend', monthTrendOption());
  render('typeBar', typeBarOption());
  render('difficultyPie', difficultyPieOption());
  render('urgencyPie', urgencyPieOption());
  render('restType', restTypeOption());
  render('heatmap', heatmapOption());
  render('treemap', treemapOption());
  render('sankey', sankeyOption());
  render('matrix', matrixOption());
  render('cross', crossOption());
}

function resize() {
  Object.values(instances).forEach((i) => i?.resize?.());
}

/* ---------- 统计区间：默认本年 ---------- */
const boardMode = ref<'year' | 'month' | 'range'>('year');
const boardYear = ref(new Date().getFullYear());
const boardMonth = ref<string>(`${new Date().getFullYear()}-${String(new Date().getMonth() + 1).padStart(2, '0')}`);
const boardRange = ref<[string, string]>([
  `${new Date().getFullYear()}-01-01`,
  `${new Date().getFullYear()}-12-31`,
]);

function pad2(n: number) {
  return String(n).padStart(2, '0');
}

const boardRangeResolved = computed<[string, string]>(() => {
  if (boardMode.value === 'year') {
    return [`${boardYear.value}-01-01`, `${boardYear.value}-12-31`];
  }
  if (boardMode.value === 'month') {
    const [y, m] = boardMonth.value.split('-').map(Number);
    const last = new Date(y, m, 0).getDate();
    return [`${y}-${pad2(m)}-01`, `${y}-${pad2(m)}-${pad2(last)}`];
  }
  return boardRange.value;
});

const boardLabel = computed(() => {
  if (boardMode.value === 'year') return `${boardYear.value} 年`;
  if (boardMode.value === 'month') {
    const [y, m] = boardMonth.value.split('-');
    return `${y} 年 ${Number(m)} 月`;
  }
  return `${boardRange.value?.[0] || ''} ~ ${boardRange.value?.[1] || ''}`;
});

async function load() {
  loading.value = true;
  try {
    const [start, end] = boardRangeResolved.value;
    const res: any = await reportApi.analytics({ start, end });
    data.value = res || {};
    setTimeout(renderAll, 80);
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

/* ---------------- 生成 PPT ---------------- */
const SLIDE_W = 1000;

function txt(id: string, content: string, top: number, size: number, color = '#333333', height = 90) {
  return {
    type: 'text',
    id,
    left: 80,
    top,
    width: SLIDE_W - 160,
    height,
    rotate: 0,
    content,
    defaultFontName: '',
    defaultColor: color,
    lineHeight: 1.5,
    wordSpace: 0,
    paragraphSpace: 6,
    vertical: false,
    textType: size >= 40 ? 'title' : 'content',
  };
}

function buildSlides(topic: string) {
  const t = totals.value;
  const od = oneDim.value;
  const top = (od.projectRankByCount || od.projectRank || []).slice(0, 8);
  const types = (od.byType || []).slice(0, 6);
  const months = (od.byMonth || []).slice(-6);
  let n = 0;
  const id = () => `el-${Date.now()}-${n++}`;
  const slide = (els: any[], bg = '#FFFFFF') => ({
    id: `slide-${Date.now()}-${n++}`,
    elements: els,
    background: { type: 'solid', color: bg },
  });

  return [
    slide(
      [
        txt(id(), `<p style="text-align:center">${topic}</p>`, 180, 44, '#1F2937', 120),
        txt(id(), `<p style="text-align:center;color:#6B7280">2026 年度工作总结 · 生成于 ${new Date().toLocaleDateString()}</p>`, 320, 18, '#6B7280', 60),
      ],
      '#F8FAFC',
    ),
    slide([
      txt(id(), '<p>数据概览</p>', 80, 32),
      txt(id(), `<p>记录总数：${t.records ?? 0} 条</p><p>有记录天数：${t.days ?? 0} 天</p><p>覆盖项目：${t.projects ?? 0} 个</p>`, 200, 22),
    ]),
    slide([
      txt(id(), '<p>项目投入 Top8（按记录数）</p>', 80, 32),
      txt(id(), top.map((x: any) => `<p>${x.name}：${x.count} 条</p>`).join(''), 190, 20),
    ]),
    slide([
      txt(id(), '<p>工作类型分布</p>', 80, 32),
      txt(id(), types.map((x: any) => `<p>${x.name}：${x.count} 条</p>`).join(''), 190, 20),
    ]),
    slide([
      txt(id(), '<p>近半年记录趋势</p>', 80, 32),
      txt(id(), months.map((x: any) => `<p>${x.month}：${x.count} 条</p>`).join(''), 190, 20),
    ]),
    slide([
      txt(id(), '<p style="text-align:center">谢谢</p>', 220, 40, '#1F2937', 100),
    ]),
  ];
}

async function openPptDialog() {
  pptForm.value.name = `${new Date().getFullYear()} 年度工作汇报`;
  pptOpen.value = true;
  try {
    const [tplRes, provRes] = await Promise.all([
      requestClient.get('/biz/pptTemplates', { params: { page: 1, pageSize: 200 } }),
      requestClient.get('/ai/providers'),
    ]);
    templates.value = (tplRes as any)?.items || [];
    const rows = (provRes as any)?.items || provRes || [];
    models.value = rows
      .filter((p: any) => p.enabled !== 0)
      .map((p: any) => `${p.name} · ${p.model}`)
      .slice(0, 30);
  } catch {
    /* 忽略 */
  }
}

async function generatePpt() {
  pptLoading.value = true;
  try {
    const topic = pptForm.value.name || '年度工作汇报';
    const slides = buildSlides(topic);
    const body: any = {
      name: topic,
      slides: JSON.stringify(slides),
      slide_count: slides.length,
      source: 'ai',
      template_id: pptForm.value.templateId,
    };
    const res: any = await requestClient.post('/biz/pptDocs', { ...body, providerId: pptProviderId.value });
    const id = res?.data?.id ?? res?.id;
    pptOpen.value = false;
    ElMessage.success('已生成，正在打开编辑器');
    router.push({ path: '/report/ppt/edit', query: { id } });
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '生成失败');
  } finally {
    pptLoading.value = false;
  }
}

/** AI 生成思维导图 */
async function genMindmap() {
  aiLoading.value = true;
  try {
    const res: any = await requestClient.post(
      '/mindmap/ai',
      { topic: aiForm.value.topic, kind: aiForm.value.kind, year: aiForm.value.year },
      { timeout: 180_000 },
    );
    const d = res?.data || {};
    const name = aiForm.value.topic || `${aiForm.value.year} 年度工作总结`;
    await requestClient.post('/biz/mindmaps', {
      name,
      kind: 'ai',
      data: JSON.stringify(d.data || {}),
      description: d.byAI ? 'AI 生成' : '按工作数据生成',
    });
    ElMessage.success(d.byAI ? 'AI 已生成' : '已按真实数据生成');
    aiOpen.value = false;
    router.push('/report/mindmap');
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '生成失败');
  } finally {
    aiLoading.value = false;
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
  Object.values(instances).forEach((i) => i?.dispose?.());
});
</script>

<template>
  <div v-loading="loading" class="flex h-full w-full min-w-0 flex-col gap-2 overflow-auto p-2">
    <!-- KPI -->
    <div class="flex flex-wrap items-stretch gap-2">
      <div class="min-w-[150px] flex-1 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="text-xs text-gray-400">记录总数</div>
        <div class="text-xl font-semibold text-blue-600">{{ totals.records ?? 0 }} 条</div>
      </div>
      <div class="min-w-[150px] flex-1 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="text-xs text-gray-400">有记录天数</div>
        <div class="text-xl font-semibold">{{ totals.days ?? 0 }} 天</div>
      </div>
      <div class="min-w-[150px] flex-1 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="text-xs text-gray-400">覆盖项目</div>
        <div class="text-xl font-semibold text-emerald-600">{{ totals.projects ?? 0 }} 个</div>
      </div>
      <div class="min-w-[150px] flex-1 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="text-xs text-gray-400">日程 / 提醒</div>
        <div class="text-xl font-semibold">{{ data.rest?.total ?? 0 }}</div>
      </div>
      <div class="flex shrink-0 flex-wrap items-center gap-2">
        <el-radio-group v-model="boardMode" size="small" @change="load">
          <el-radio-button value="year">按年</el-radio-button>
          <el-radio-button value="month">按月</el-radio-button>
          <el-radio-button value="range">区间</el-radio-button>
        </el-radio-group>
        <el-select v-if="boardMode === 'year'" v-model="boardYear" size="small" style="width: 100px" @change="load">
          <el-option v-for="y in [2024, 2025, 2026, 2027]" :key="y" :label="`${y} 年`" :value="y" />
        </el-select>
        <el-date-picker
          v-else-if="boardMode === 'month'"
          v-model="boardMonth"
          type="month"
          size="small"
          value-format="YYYY-MM"
          style="width: 130px"
          @change="load"
        />
        <el-date-picker
          v-else
          v-model="boardRange"
          type="daterange"
          size="small"
          unlink-panels
          value-format="YYYY-MM-DD"
          start-placeholder="开始"
          end-placeholder="结束"
          style="width: 250px"
          @change="load"
        />
        <span class="text-xs text-gray-400">{{ boardLabel }}</span>
        <el-button size="small" type="primary" @click="openPptDialog">生成 PPT</el-button>
        <el-button size="small" type="primary" plain @click="aiOpen = true">AI 生成思维导图</el-button>
      </div>
    </div>

    <div class="mt-1 text-xs font-medium text-gray-400">单维指标（按记录条数）</div>
    <div class="grid grid-cols-1 gap-2 xl:grid-cols-3">
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">项目记录数 Top15</div>
        <div :ref="(el) => setEl('projectRank', el)" style="height: 300px"></div>
      </div>
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">每周几记录数</div>
        <div :ref="(el) => setEl('weekday', el)" style="height: 300px"></div>
      </div>
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">每月记录数</div>
        <div :ref="(el) => setEl('monthTrend', el)" style="height: 300px"></div>
      </div>
    </div>

    <div class="grid grid-cols-1 gap-2 xl:grid-cols-4">
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">工作类型（条数）</div>
        <div :ref="(el) => setEl('typeBar', el)" style="height: 260px"></div>
      </div>
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">难易程度占比</div>
        <div :ref="(el) => setEl('difficultyPie', el)" style="height: 260px"></div>
      </div>
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">紧急程度占比</div>
        <div :ref="(el) => setEl('urgencyPie', el)" style="height: 260px"></div>
      </div>
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">休息类型（天数）</div>
        <div :ref="(el) => setEl('restType', el)" style="height: 260px"></div>
      </div>
    </div>

    <div class="mt-2 text-xs font-medium text-gray-400">多维分析</div>

    <!-- 热力图：整行铺满 -->
    <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
      <div class="mb-1 text-xs font-medium text-gray-500">近一年每天记录数（一格=一天，灰色=当天没记录）</div>
      <div class="flex items-stretch">
        <div class="flex flex-col justify-between text-[11px] leading-none text-gray-400" :style="{ height: heatHeight + 'px', width: '22px', paddingTop: '40px', paddingBottom: '52px', boxSizing: 'border-box' }">
          <span v-for="w in ['一', '二', '三', '四', '五', '六', '日']" :key="w" class="text-center">{{ w }}</span>
        </div>
        <div class="min-w-0 flex-1" :ref="(el) => setEl('heatmap', el)" :style="{ height: heatHeight + 'px' }"></div>
      </div>
    </div>

    <div class="grid grid-cols-1 gap-2 xl:grid-cols-2">
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">项目占比（条数）</div>
        <div :ref="(el) => setEl('treemap', el)" style="height: 300px"></div>
      </div>
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">项目 → 工作类型</div>
        <div :ref="(el) => setEl('sankey', el)" style="height: 300px"></div>
      </div>
    </div>

    <div class="grid grid-cols-1 gap-2 xl:grid-cols-2">
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">项目 × 月份 记录数</div>
        <div :ref="(el) => setEl('matrix', el)" style="height: 340px"></div>
      </div>
      <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <div class="mb-1 text-xs font-medium text-gray-500">难度 × 紧急程度 记录数</div>
        <div :ref="(el) => setEl('cross', el)" style="height: 340px"></div>
      </div>
    </div>

    <!-- 生成 PPT -->
    <el-dialog v-model="pptOpen" title="生成 PPT" width="520px" draggable append-to-body>
      <el-form label-width="90px" size="small">
        <el-form-item label="标题">
          <el-input v-model="pptForm.name" />
        </el-form-item>
        <el-form-item label="模板">
          <el-select v-model="pptForm.templateId" clearable placeholder="选一个模板（可选）" style="width: 100%">
            <el-option v-for="t in templates" :key="t.id" :label="t.name" :value="t.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="模型">
          <ModelPicker v-model:provider-id="pptProviderId" v-model:model="pptForm.model" placeholder="选模型（可选，留空用规则生成）" />
        </el-form-item>
      </el-form>
      <div class="rounded bg-gray-50 px-3 py-2 text-xs text-gray-500 dark:bg-gray-800">
        会把看板里的真实数据（记录数、项目、类型、月份）写进 PPT，生成后直接进编辑器可改。
      </div>
      <template #footer>
        <el-button size="small" @click="pptOpen = false">取消</el-button>
        <el-button size="small" type="primary" :loading="pptLoading" @click="generatePpt">生成</el-button>
      </template>
    </el-dialog>

    <!-- AI 生成思维导图 -->
    <el-dialog v-model="aiOpen" title="AI 生成思维导图" width="480px" draggable append-to-body>
      <el-form label-width="80px" size="small">
        <el-form-item label="主题">
          <el-input v-model="aiForm.topic" placeholder="如：2026 年度工作总结" />
        </el-form-item>
        <el-form-item label="数据">
          <el-radio-group v-model="aiForm.kind">
            <el-radio-button value="project">按项目</el-radio-button>
            <el-radio-button value="year">按月份</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="年份">
          <el-input-number v-model="aiForm.year" :min="2020" :max="2035" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="aiOpen = false">取消</el-button>
        <el-button size="small" type="primary" :loading="aiLoading" @click="genMindmap">生成</el-button>
      </template>
    </el-dialog>
  </div>
</template>
