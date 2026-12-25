<script lang="ts" setup>
/**
 * 自定义大屏 / 报表 · 可视化编辑器（对齐 SmartBI 仪表盘）
 * 左：数据集（连接 → 表 → 字段）+ 组件库
 * 中：标尺 + 网格 + 对齐参考线画布
 * 右：组件设置（数据 / 样式 / ECharts）+ 画布主题
 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue';

import { useRoute, useRouter } from 'vue-router';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';
import { screenApi } from '#/api/screen';

import WidgetRenderer from './widget-renderer.vue';
import ScreenAiAssistant from './screen-ai-assistant.vue';
import ScreenVersionDrawer from './screen-version-drawer.vue';

const route = useRoute();
const router = useRouter();

const id = computed(() => Number(route.params.id || 0));
const isNew = computed(() => !id.value);

const loading = ref(false);
const saving = ref(false);
/** 服务端快照版本；旧数据没有版本快照时是 0（首次保存会补建 v1，再生成 v2）。 */
const currentVersion = ref(0);
const title = ref('');
const kind = ref<'screen' | 'report'>((route.query.kind as any) || 'screen');
const canvasW = ref(1920);
const canvasH = ref(1080);
const theme = ref<'dark' | 'light'>('dark');
const background = ref('');
const refreshSeconds = ref(0);
const showGrid = ref(true);
const rightTab = ref<'data' | 'style' | 'echarts'>('data');

/* 左侧竖排页签：组件 / 数据 / 图层（对齐 SmartBI 的左栏） */
const leftTab = ref<'comp' | 'data' | 'layer'>('comp');
const compSearch = ref('');
const hoverId = ref('');
const LEFTS = [
  { k: 'comp', icon: '🔳', label: '组件' },
  { k: 'data', icon: '🗄', label: '数据' },
  { k: 'layer', icon: '🗂', label: '图层' },
];

/* ---------------- 左右面板折叠（状态持久化，key: screen-editor:panels） ---------------- */
const PANELS_KEY = 'screen-editor:panels';
const panels = reactive({ left: true, right: true });

/** 恢复上次的折叠状态；存储不可用 / 数据损坏时静默忽略，按默认展开处理 */
function loadPanels() {
  try {
    const raw = window.localStorage.getItem(PANELS_KEY);
    if (!raw) return;
    const saved = JSON.parse(raw) as { left?: boolean; right?: boolean };
    if (typeof saved?.left === 'boolean') panels.left = saved.left;
    if (typeof saved?.right === 'boolean') panels.right = saved.right;
  } catch {
    /* 隐私模式或配额异常：不影响编辑器可用性 */
  }
}

function savePanels() {
  try {
    window.localStorage.setItem(
      PANELS_KEY,
      JSON.stringify({ left: panels.left, right: panels.right }),
    );
  } catch {
    /* 写不进去只影响下次恢复，不阻塞交互 */
  }
}

/**
 * 折叠 / 展开左右栏。
 * 画布列是 flex-1，宽度会自动变化；变化后必须重算 scale，
 * 否则画布按旧宽度缩放，会出现留白或横向滚动条。
 */
function togglePanel(side: 'left' | 'right') {
  panels[side] = !panels[side];
  savePanels();
  void nextTick(() => {
    fitScale();
    // 再等一帧，确保 flex 重新分配宽度后的 clientWidth 已经生效
    requestAnimationFrame(() => fitScale());
  });
}

loadPanels();

type W = any;
const widgets = ref<W[]>([]);
const selectedId = ref<string>('');
const dataMap = reactive<Record<string, any>>({});

const conns = ref<any[]>([]);
const tables = ref<any[]>([]);
const tableFields = ref<string[]>([]);
const activeConn = ref<number | null>(null);
const activeTable = ref('');
const datasetOpen = ref(true);
const fieldLoading = ref(false);

const parents = ref<any[]>([]);
const mountOpen = ref(false);
const mountedMenuId = ref<number | null>(null);
const mountForm = reactive<any>({ pid: null, title: '', icon: 'lucide:layout-dashboard', sort_order: 99 });

const scaling = ref(1);
const wrapEl = ref<HTMLElement | null>(null);
/** 画布本体（canvasW × canvasH，仅 transform 缩放）：双击添加时用它反算可见区域中心 */
const canvasEl = ref<HTMLElement | null>(null);
const rootEl = ref<HTMLElement | null>(null);
/** 整页高度（编辑器吃满视口，不再出现外层滚动条） */
const rootHeight = ref('100%');
/**
 * 自适应相关的延迟任务（fitScale / fitRootHeight）。
 * 之前这些 setTimeout 没有登记，组件快速切换时会在卸载后继续跑，
 * 对已销毁的 DOM / ref 做计算。统一在这里登记，onBeforeUnmount 时清空。
 */
const fitTimers: Array<ReturnType<typeof setTimeout>> = [];
function laterFit(fn: () => void, ms: number) {
  const t = setTimeout(() => {
    const i = fitTimers.indexOf(t);
    if (i >= 0) fitTimers.splice(i, 1);
    fn();
  }, ms);
  fitTimers.push(t);
}
function fitRootHeight() {
  const el = rootEl.value;
  if (!el) return;
  const top = el.getBoundingClientRect().top + window.scrollY;
  const h = Math.max(420, window.innerHeight - top - 4);
  rootHeight.value = h + 'px';
}

const selected = computed<W | null>(() => widgets.value.find((w) => w.id === selectedId.value) || null);

/* ---------------- 撤销 / 重做 ---------------- */
const history = ref<string[]>([]);
const future = ref<string[]>([]);
const MAX_HISTORY = 60;
let snapshotLock = false;

function snap() {
  return JSON.stringify(widgets.value || []);
}
function pushHistory() {
  if (snapshotLock) return;
  const cur = snap();
  if (history.value[history.value.length - 1] === cur) return;
  history.value.push(cur);
  if (history.value.length > MAX_HISTORY) history.value.shift();
  future.value = [];
}
function restore(str: string) {
  snapshotLock = true;
  widgets.value = JSON.parse(str || '[]');
  snapshotLock = false;
  if (!widgets.value.some((w) => w.id === selectedId.value)) selectedId.value = '';
}
function undo() {
  if (history.value.length < 2) return;
  const cur = history.value.pop() as string;
  future.value.push(cur);
  restore(history.value[history.value.length - 1] as string);
}
function redo() {
  if (!future.value.length) return;
  const next = future.value.pop() as string;
  history.value.push(next);
  restore(next);
}
const canUndo = computed(() => history.value.length > 1);
const canRedo = computed(() => future.value.length > 0);

/* ---------------- 图层 ---------------- */
const layersOpen = ref(true);
const layers = computed(() => [...widgets.value].reverse()); // 顶层在上
/** 图层重命名：双击名称进入编辑，回车/失焦提交 */
const renameId = ref('');
function startRename(w: W) {
  renameId.value = w.id;
}
function commitRename(w: W, ev: Event) {
  const el = ev.target as HTMLInputElement | null;
  const next = (el?.value || '').trim();
  renameId.value = '';
  if (!next || next === w.title) return;
  w.title = next;
  pushHistory();
}
function toggleLock(w: W) {
  w.locked = !w.locked;
  pushHistory();
}
function toggleHide(w: W) {
  w.hidden = !w.hidden;
  pushHistory();
}
function layerUp(w: W) {
  const i = widgets.value.findIndex((x) => x.id === w.id);
  if (i < 0 || i === widgets.value.length - 1) return;
  const arr = [...widgets.value];
  [arr[i], arr[i + 1]] = [arr[i + 1] as W, arr[i] as W];
  widgets.value = arr;
  pushHistory();
}
function layerDown(w: W) {
  const i = widgets.value.findIndex((x) => x.id === w.id);
  if (i <= 0) return;
  const arr = [...widgets.value];
  [arr[i], arr[i - 1]] = [arr[i - 1] as W, arr[i] as W];
  widgets.value = arr;
  pushHistory();
}

/* ---------------- 对齐 / 分布 ---------------- */
function align(kind: 'left' | 'hcenter' | 'right' | 'top' | 'vcenter' | 'bottom') {
  const list = selectedId.value
    ? widgets.value.filter((w) => w.id === selectedId.value)
    : widgets.value.slice();
  if (!list.length) return;
  const minX = Math.min(...list.map((w) => w.x));
  const maxX = Math.max(...list.map((w) => w.x + w.w));
  const minY = Math.min(...list.map((w) => w.y));
  const maxY = Math.max(...list.map((w) => w.y + w.h));
  list.forEach((w) => {
    if (kind === 'left') w.x = minX;
    if (kind === 'right') w.x = maxX - w.w;
    if (kind === 'hcenter') w.x = Math.round((minX + maxX) / 2 - w.w / 2);
    if (kind === 'top') w.y = minY;
    if (kind === 'bottom') w.y = maxY - w.h;
    if (kind === 'vcenter') w.y = Math.round((minY + maxY) / 2 - w.h / 2);
  });
  pushHistory();
}

function distribute(axis: 'h' | 'v') {
  const list = [...widgets.value].sort((a, b) => (axis === 'h' ? a.x - b.x : a.y - b.y));
  if (list.length < 3) return ElMessage.info('至少 3 个组件才能等距分布');
  const first = list[0] as W;
  const last = list[list.length - 1] as W;
  const start = axis === 'h' ? first.x + first.w : first.y + first.h;
  const end = axis === 'h' ? last.x : last.y;
  const gap = (end - start) / (list.length - 1);
  let cursor = start;
  list.slice(1, -1).forEach((w) => {
    if (axis === 'h') {
      w.x = Math.round(cursor);
      cursor += gap + w.w;
    } else {
      w.y = Math.round(cursor);
      cursor += gap + w.h;
    }
  });
  pushHistory();
}

/* ---------------- 主题预设（完整一套：背景 / 卡片 / 文字 / 主色 / 调色板） ---------------- */
const THEMES = [
  {
    name: '深蓝科技',
    mode: 'dark',
    bg: 'linear-gradient(135deg, #0B1220 0%, #0F172A 55%, #111C33 100%)',
    panel: 'rgba(15, 23, 42, 0.72)',
    text: '#E2E8F0',
    sub: '#94A3B8',
    accent: '#3B82F6',
    palette: ['#3B82F6', '#22C55E', '#F59E0B', '#EF4444', '#8B5CF6'],
  },
  {
    name: '暗夜紫',
    mode: 'dark',
    bg: 'linear-gradient(135deg, #14061F 0%, #1E1033 60%, #2A1B4A 100%)',
    panel: 'rgba(30, 16, 51, 0.72)',
    text: '#EDE9FE',
    sub: '#A78BFA',
    accent: '#A855F7',
    palette: ['#A855F7', '#F472B6', '#60A5FA', '#34D399', '#FBBF24'],
  },
  {
    name: '墨绿',
    mode: 'dark',
    bg: 'linear-gradient(135deg, #04160F 0%, #06231A 60%, #0A3126 100%)',
    panel: 'rgba(6, 35, 26, 0.72)',
    text: '#D1FAE5',
    sub: '#6EE7B7',
    accent: '#10B981',
    palette: ['#10B981', '#34D399', '#38BDF8', '#A3E635', '#FBBF24'],
  },
  {
    name: '浅色简约',
    mode: 'light',
    bg: 'linear-gradient(135deg, #F8FAFC 0%, #FFFFFF 60%, #F1F5F9 100%)',
    panel: '#FFFFFF',
    text: '#1E293B',
    sub: '#64748B',
    accent: '#2563EB',
    palette: ['#2563EB', '#16A34A', '#F59E0B', '#DC2626', '#7C3AED'],
  },
  {
    name: '暖阳橙',
    mode: 'light',
    bg: 'linear-gradient(135deg, #FFF7ED 0%, #FFFBEB 55%, #FEF3C7 100%)',
    panel: '#FFFFFF',
    text: '#7C2D12',
    sub: '#B45309',
    accent: '#EA580C',
    palette: ['#EA580C', '#F59E0B', '#EAB308', '#84CC16', '#DC2626'],
  },
];

/** 老数据没有 themePreset 时使用的默认深色预设 */
const DEFAULT_PRESET = THEMES[0]!;
const themePreset = ref<any>({ ...DEFAULT_PRESET });

function applyTheme(t: any) {
  theme.value = t.mode === 'light' ? 'light' : 'dark';
  background.value = t.bg;
  themePreset.value = {
    name: t.name,
    bg: t.bg,
    panel: t.panel,
    text: t.text,
    sub: t.sub,
    accent: t.accent,
    palette: [...(t.palette || [])],
  };
  widgets.value.forEach((w) => {
    if (!w.colorLocked) w.color = t.accent;
    w.textColor = t.text;
  });
  pushHistory();
}

/** 组件元数据：w/h 仅新类型标注，实际默认尺寸仍以 SIZE 为准 */
type WidgetTypeMeta = { type: string; name: string; icon: string; w?: number; h?: number; hint?: string };

const TYPES: WidgetTypeMeta[] = [
  { type: 'bar', name: '柱状图', icon: 'bar' },
  { type: 'line', name: '折线图', icon: 'line' },
  { type: 'pie', name: '饼图', icon: 'pie' },
  { type: 'kpi', name: '指标卡', icon: 'kpi' },
  { type: 'table', name: '明细表', icon: 'table' },
  { type: 'pivot', name: '透视表', icon: 'pivot' },
  { type: 'progress', name: '进度榜', icon: 'progress' },
  { type: 'filter', name: '筛选器', icon: 'filter' },
  { type: 'text', name: '文本', icon: 'text' },
  { type: 'barStack', name: '堆叠柱', icon: 'barStack' },
  { type: 'barH', name: '横向条', icon: 'barH' },
  { type: 'area', name: '面积图', icon: 'area' },
  { type: 'scatter', name: '散点图', icon: 'scatter' },
  { type: 'gauge', name: '仪表盘', icon: 'gauge' },
  { type: 'radar', name: '雷达图', icon: 'radar' },
  { type: 'word', name: '词云', icon: 'word' },
  // ↓ 扩充类型：w/h 与下方 SIZE 保持一致（SIZE 是 addWidget / changeType 实际取用的表）
  { type: 'funnel', name: '漏斗图', icon: 'funnel', w: 480, h: 360, hint: '按维度逐级收缩，看转化 / 流失' },
  { type: 'heatmap', name: '热力图', icon: 'heatmap', w: 640, h: 380, hint: '两个维度交叉，值列求和后按颜色深浅展示' },
  { type: 'treemap', name: '矩形树图', icon: 'treemap', w: 640, h: 380, hint: '面积表示大小，适合看构成占比' },
  { type: 'sunburst', name: '旭日图', icon: 'sunburst', w: 480, h: 400, hint: '用前两列构造两层层级，看占比拆分' },
  { type: 'ring', name: '进度环', icon: 'ring', w: 320, h: 320, hint: '值列求和 / 目标值，展示完成率' },
  { type: 'liquid', name: '水位图', icon: 'liquid', w: 320, h: 320, hint: '环形水位模拟（不依赖 echarts-liquidfill）' },
  { type: 'statGroup', name: '多指标卡', icon: 'statGroup', w: 720, h: 160, hint: '一行 3 个 KPI，取前 3 行或前 3 个数值列' },
  { type: 'timeline', name: '时间轴', icon: 'timeline', w: 380, h: 380, hint: '前两列作为时间 + 文本，竖向时间线' },
  { type: 'image', name: '图片', icon: 'image', w: 420, h: 260, hint: '按图片地址铺满，cover 裁切' },
  { type: 'divider', name: '分割线', icon: 'divider', w: 640, h: 120, hint: '标题条 / 分割线，可设左中右对齐' },
];

// 组件库图标（内联 SVG path，24×24，stroke 描边，避免 emoji 在不同系统下样式不一）
const ICONS: Record<string, string[]> = {
  bar: ['M4 20V11', 'M10 20V5', 'M16 20v-6', 'M2 20h20'],
  barStack: ['M4 20V13', 'M4 13V8', 'M10 20V10', 'M10 10V6', 'M16 20v-6', 'M16 14V9', 'M2 20h20'],
  barH: ['M3 6h13', 'M3 12h18', 'M3 18h8'],
  line: ['M3 16l5-6 4 3 6-8', 'M3 21h18'],
  area: ['M3 16l5-6 4 3 6-8v11H3z'],
  pie: ['M12 3a9 9 0 109 9h-9V3z'],
  ring: ['M12 4a8 8 0 108 8', 'M12 9a3 3 0 103 3'],
  scatter: ['M7 16a1.6 1.6 0 100-3.2A1.6 1.6 0 007 16z', 'M12 10a1.6 1.6 0 100-3.2A1.6 1.6 0 0012 10z', 'M17 14a1.6 1.6 0 100-3.2A1.6 1.6 0 0017 14z'],
  gauge: ['M4 17a8 8 0 1116 0', 'M12 17l4-5'],
  radar: ['M12 3l7 5-3 9H8L5 8z', 'M12 8l3.5 2.5-1.5 4.5h-4L8.5 10.5z'],
  word: ['M3 9h4l2 7 3-9 3 9 2-7h4'],
  funnel: ['M3 5h18l-7 8v6l-4-2v-4L3 5z'],
  heatmap: ['M4 4h5v5H4z', 'M11 4h4v5h-4z', 'M17 4h3v5h-3z', 'M4 11h5v5H4z', 'M11 11h4v5h-4z', 'M17 11h3v5h-3z', 'M4 18h5v2H4z', 'M11 18h4v2h-4z'],
  treemap: ['M4 4h9v9H4z', 'M15 4h5v5h-5z', 'M15 11h5v9h-5z', 'M4 15h9v5H4z'],
  sunburst: ['M12 12V3', 'M12 12l6-6', 'M12 12h9', 'M12 12l6 6', 'M12 12v9', 'M12 12l-6 6', 'M12 12H3', 'M12 12L6 6'],
  liquid: ['M12 3s6 6.5 6 10a6 6 0 11-12 0c0-3.5 6-10 6-10z'],
  kpi: ['M4 6h16v12H4z', 'M8 15v-3', 'M12 15V9', 'M16 15v-5'],
  statGroup: ['M3 6h8v12H3z', 'M13 6h8v5h-8z', 'M13 13h8v5h-8z'],
  table: ['M3 5h18v14H3z', 'M3 10h18', 'M9 5v14', 'M15 5v14'],
  pivot: ['M3 5h18v14H3z', 'M3 10h18', 'M10 5v14', 'M14 10v9'],
  progress: ['M4 7h10', 'M4 12h16', 'M4 17h6'],
  filter: ['M3 5h18l-7 8v6l-4-2v-4L3 5z'],
  text: ['M5 6h14', 'M12 6v12', 'M9 18h6'],
  timeline: ['M12 3a9 9 0 100 18 9 9 0 000-18z', 'M12 7v5l3 2'],
  image: ['M3 5h18v14H3z', 'M7 10l3 3 3-4 4 5H7z'],
  divider: ['M3 12h18', 'M6 7h12', 'M6 17h12'],
};
function iconPaths(key: string): string[] {
  return ICONS[key] || ICONS.bar;
}
const SIZE: Record<string, { w: number; h: number }> = {
  bar: { w: 560, h: 340 },
  line: { w: 560, h: 340 },
  pie: { w: 460, h: 340 },
  kpi: { w: 320, h: 170 },
  table: { w: 700, h: 380 },
  pivot: { w: 760, h: 400 },
  progress: { w: 460, h: 300 },
  filter: { w: 320, h: 110 },
  text: { w: 460, h: 110 },
  barStack: { w: 560, h: 340 },
  barH: { w: 560, h: 380 },
  area: { w: 560, h: 340 },
  scatter: { w: 560, h: 340 },
  gauge: { w: 420, h: 340 },
  radar: { w: 460, h: 380 },
  word: { w: 560, h: 340 },
  funnel: { w: 480, h: 360 },
  heatmap: { w: 640, h: 380 },
  treemap: { w: 640, h: 380 },
  sunburst: { w: 480, h: 400 },
  ring: { w: 320, h: 320 },
  liquid: { w: 320, h: 320 },
  statGroup: { w: 720, h: 160 },
  timeline: { w: 380, h: 380 },
  image: { w: 420, h: 260 },
  divider: { w: 640, h: 120 },
};

/** 组件库搜索过滤（依赖 TYPES，需放在 TYPES 之后声明） */
const filteredTypes = computed(() =>
  TYPES.filter((t) => !compSearch.value || (t.name || '').includes(compSearch.value)),
);

const guides = reactive<{ v: number[]; h: number[] }>({ v: [], h: [] });

function uid() {
  return `w${Date.now().toString(36)}${Math.floor(Math.random() * 1000)}`;
}

function defaultSql(type: string) {
  if (type === 'kpi' || type === 'gauge') return 'select count(*) as 总数 from biz_daily';
  if (type === 'table' || type === 'pivot') return 'select * from biz_daily order by id desc limit 500';
  if (type === 'word') return 'select project as 项目, count(*) as 条数 from biz_daily group by project order by 条数 desc limit 20';
  // 热力图 / 旭日图需要两个维度 + 一个数值列
  if (type === 'heatmap' || type === 'sunburst') {
    return 'select project as 项目, work_type as 工作类型, sum(actual_hours) as 工时 from biz_daily group by project, work_type order by 工时 desc limit 100';
  }
  // 时间轴：第一列时间、第二列文本
  if (type === 'timeline') {
    return 'select work_date as 日期, project as 项目 from biz_daily order by work_date desc limit 20';
  }
  return 'select project as 项目, count(*) as 条数 from biz_daily group by project order by 条数 desc limit 8';
}

const zoomMode = ref<'auto' | number>('auto');

function fitScale() {
  const el = wrapEl.value;
  if (!el) return;
  if (zoomMode.value !== 'auto') {
    scaling.value = zoomMode.value;
    return;
  }
  const availW = el.clientWidth - 34;
  const availH = el.clientHeight - 34;
  scaling.value = Math.max(0.15, Math.min(availW / canvasW.value, availH / canvasH.value, 1));
}

function setZoom(z: 'auto' | number) {
  zoomMode.value = z;
  fitScale();
}

function onResize() {
  fitScale();
}

/* ---------------- 数据集 ---------------- */
async function loadConns() {
  try {
    const res: any = await requestClient.get('/custom/conns', { params: { page: 1, pageSize: 200 } });
    conns.value = res?.items || res || [];
    if (!activeConn.value && conns.value.length) activeConn.value = conns.value[0]!.id;
  } catch {
    conns.value = [];
  }
}

async function loadTables() {
  if (!activeConn.value) return;
  try {
    const res: any = await requestClient.get(`/custom/conns/${activeConn.value}/tables`);
    tables.value = res?.tables || [];
  } catch {
    tables.value = [];
  }
}

async function pickTable(t: any) {
  activeTable.value = t.name;
  fieldLoading.value = true;
  try {
    const res: any = await requestClient.get(`/custom/conns/${activeConn.value}/preview`, {
      params: { table: t.name, schema: t.schema, limit: 1 },
    });
    tableFields.value = res?.columns || [];
  } catch {
    tableFields.value = [];
  } finally {
    fieldLoading.value = false;
  }
  if (selected.value) {
    selected.value.conn_id = activeConn.value;
    selected.value.sql = `select * from ${t.schema && t.schema !== 'public' ? t.schema + '.' : ''}${t.name} limit 500`;
    await runWidget(selected.value);
  }
}

function addFieldToSql(f: string) {
  if (!selected.value) return;
  const w = selected.value;
  w.sql = w.sql || '';
  w.sql = w.sql.trim() ? `${w.sql.replace(/\s+$/, '')}, ${f}` : `select ${f} from ${activeTable.value} limit 500`;
}

/* ---------------- 组件 ---------------- */
/**
 * 添加组件。
 * 不传 at：按第 n 个组件的网格位置顺排（保持原有单击行为）；
 * 传 at：使用指定画布坐标（双击组件库 -> 可见区域中心）。
 */
function addWidget(type: string, at?: { x: number; y: number }) {
  const n = widgets.value.length;
  const col = n % 3;
  const row = Math.floor(n / 3);
  const size = SIZE[type] || { w: 480, h: 320 };
  const w: W = {
    id: uid(),
    type,
    title: TYPES.find((t) => t.type === type)?.name || type,
    x: at ? at.x : 40 + col * 640,
    y: at ? at.y : 40 + row * 420,
    w: size.w,
    h: size.h,
    conn_id: activeConn.value,
    // 图片 / 分割线不取数
    sql: ['text', 'image', 'divider'].includes(type)
      ? ''
      : activeTable.value
        ? `select * from ${activeTable.value} limit 500`
        : defaultSql(type),
    color: themePreset.value?.accent || '#3B82F6',
    fontSize: type === 'kpi' ? 34 : type === 'statGroup' ? 26 : 12,
    dimIndex: 0,
    valIndex: undefined,
    pageSize: 100,
    pivot: { rows: [], cols: [], values: [] },
    echartsOption: '',
    linkFilter: false,
    linkedField: '',
  };
  // 新增类型自身的默认参数
  if (type === 'ring' || type === 'liquid') w.target = 100;
  if (type === 'divider') w.align = 'left';
  if (type === 'image') w.src = '';
  widgets.value.push(w);
  selectedId.value = w.id;
  pushHistory();
  if (!['text', 'filter', 'image', 'divider'].includes(type)) void runWidget(w);
  return w;
}

/** 双击组件库：把组件放到画布「当前可见区域」的中心（按缩放反算画布坐标） */
function addWidgetAtViewCenter(type: string) {
  const wrap = wrapEl.value;
  const cv = canvasEl.value;
  const size = SIZE[type] || { w: 480, h: 320 };
  if (!wrap || !cv) {
    // 极端情况（画布还没渲染）：退回默认顺排，避免双击没反应
    addWidget(type);
    return;
  }
  const wr = wrap.getBoundingClientRect();
  const cr = cv.getBoundingClientRect();
  const scale = scaling.value || 1;
  // 可视区中心（视口坐标）→ 画布内部坐标；rect 已包含滚动偏移与 transform 缩放
  const cx = (wr.left + wr.clientWidth / 2 - cr.left) / scale;
  const cy = (wr.top + wr.clientHeight / 2 - cr.top) / scale;
  const x = Math.max(0, Math.min(canvasW.value - size.w, Math.round(cx - size.w / 2)));
  const y = Math.max(0, Math.min(canvasH.value - size.h, Math.round(cy - size.h / 2)));
  addWidget(type, { x, y });
}

/**
 * 组件库单击 / 双击区分。
 * 单击：仍是「加到网格顺排位置」，但延后 220ms 再执行，给 dblclick 留出取消窗口；
 *       否则双击会先触发两次 click，一次双击变成加 3 个组件。
 * 双击：只加 1 个，并放到可见区域中心。
 */
let libClickTimer: ReturnType<typeof setTimeout> | null = null;

function onLibClick(type: string) {
  if (libClickTimer) {
    clearTimeout(libClickTimer);
    libClickTimer = null;
    return; // 第二次 click：由 dblclick 统一处理
  }
  libClickTimer = setTimeout(() => {
    libClickTimer = null;
    addWidget(type);
  }, 220);
}

function onLibDblClick(type: string) {
  if (libClickTimer) {
    clearTimeout(libClickTimer);
    libClickTimer = null;
  }
  addWidgetAtViewCenter(type);
}

function clearLibClickTimer() {
  if (libClickTimer) {
    clearTimeout(libClickTimer);
    libClickTimer = null;
  }
}

function changeType(w: W, type: string) {
  if (w.type === type) return;
  w.type = type;
  const size = SIZE[type];
  if (size) {
    if (w.w < 200) w.w = size.w;
    if (w.h < 120) w.h = size.h;
  }
  // 换到新类型时补齐该类型自己的默认参数（不影响老组件的既有行为）
  if ((type === 'ring' || type === 'liquid') && w.target === undefined) w.target = 100;
  if (type === 'divider' && !w.align) w.align = 'left';
  if (type === 'image' && w.src === undefined) w.src = '';
  pushHistory();
}

/** ECharts 快捷覆盖模板（按组件类型，一键填入 echartsOption） */
const ECHARTS_PRESETS: Record<string, string> = {
  bar: '{"series":[{"barWidth":14,"itemStyle":{"borderRadius":[4,4,0,0]}}],"grid":{"left":48,"right":16,"bottom":32}}',
  barStack: '{"series":[{"stack":"total","barWidth":18}],"grid":{"left":48,"right":16,"bottom":32}}',
  barH: '{"series":[{"barWidth":14,"itemStyle":{"borderRadius":[0,4,4,0]}}],"grid":{"left":70,"right":20}}',
  line: '{"series":[{"symbol":"circle","symbolSize":6,"smooth":true}]}',
  area: '{"series":[{"stack":"total","smooth":true,"symbol":"none","areaStyle":{"opacity":0.35}}]}',
  scatter: '{"series":[{"symbolSize":10}]}',
  gauge: '{"series":[{"startAngle":210,"endAngle":-30,"progress":{"show":true},"axisLine":{"lineStyle":{"width":12}}}]}',
  radar: '{"radar":{"splitNumber":4,"axisName":{"fontSize":10}}}',
  pie: '{"series":[{"radius":["45%","70%"]}]}',
};

function applyEchartsPreset() {
  const w = selected.value;
  if (!w) return;
  const t = ECHARTS_PRESETS[w.type];
  if (t) w.echartsOption = t;
}

function select(w: W) {
  selectedId.value = w.id;
  if (w.conn_id) activeConn.value = w.conn_id;
  // 选中组件即切到「数据」页（取数/维度是最高频操作，省一次手动点击）
  rightTab.value = 'data';
}

/**
 * 画布选中的统一入口。
 * 传 null 表示点击空白处取消选中，右侧自动回落到「画布设置」。
 */
function selectWidget(w: W | null) {
  if (w) select(w);
  else selectedId.value = '';
}

/* ---------------- 图表联动（点图筛选其它图） ---------------- */
const linkValue = ref('');

/** 联动的默认字段：原维度列（dimField），否则第一列 */
function defaultLinkedField(w: W) {
  const cols: string[] = dataMap[w.id]?.columns || [];
  return cols[Number(w.dimIndex ?? 0)] || cols[0] || '';
}

function onWidgetPick(w: W, name: string) {
  if (!w?.linkFilter || !name) return;
  linkValue.value = linkValue.value === name ? '' : name;
}

function clearLink() {
  linkValue.value = '';
}

function removeWidget(w: W) {
  widgets.value = widgets.value.filter((x) => x.id !== w.id);
  if (selectedId.value === w.id) selectedId.value = '';
  pushHistory();
}

function duplicateWidget(w: W) {
  const copy = { ...w, id: uid(), x: w.x + 30, y: w.y + 30 };
  widgets.value.push(copy);
  selectedId.value = copy.id;
  pushHistory();
}

function bringFront(w: W) {
  widgets.value = [...widgets.value.filter((x) => x.id !== w.id), w];
}

/* ---------------- 拖拽 / 缩放 / 对齐 ---------------- */
const drag = reactive({ on: false, mode: '', startX: 0, startY: 0, orig: { x: 0, y: 0, w: 0, h: 0 } });
const SNAP = 6;
/** 拖拽吸附开关（关闭后不产生对齐参考线，也不吸附；网格背景独立控制） */
const snapEnabled = ref(true);

function snapLines(w: W, nx: number, ny: number) {
  const vlines: number[] = [];
  const hlines: number[] = [];
  if (!snapEnabled.value) return { vlines, hlines };
  const candV: number[] = [Math.round(canvasW.value / 2)];
  const candH: number[] = [Math.round(canvasH.value / 2)];
  widgets.value.forEach((o) => {
    if (o.id === w.id) return;
    candV.push(o.x, o.x + o.w / 2, o.x + o.w);
    candH.push(o.y, o.y + o.h / 2, o.y + o.h);
  });
  let outX = nx;
  let outY = ny;
  candV.forEach((c) => {
    [nx, nx + w.w / 2, nx + w.w].forEach((edge) => {
      if (Math.abs(edge - c) <= SNAP) {
        outX = Math.round(c - (edge - nx));
        vlines.push(c);
      }
    });
  });
  candH.forEach((c) => {
    [ny, ny + w.h / 2, ny + w.h].forEach((edge) => {
      if (Math.abs(edge - c) <= SNAP) {
        outY = Math.round(c - (edge - ny));
        hlines.push(c);
      }
    });
  });
  guides.v = [...new Set(vlines)];
  guides.h = [...new Set(hlines)];
  return { x: outX, y: outY };
}

function maybeDrag(e: PointerEvent, w: W) {
  if (w.locked) return;
  const el = e.target as HTMLElement | null;
  if (el && el.closest('button,a,input,textarea,.el-select,.el-input,.el-input-number,.el-switch')) return;
  startDrag(e, w, 'move');
}

function startDrag(ev: PointerEvent, w: W, mode: 'move' | 'resize') {
  ev.preventDefault();
  ev.stopPropagation();
  select(w);
  bringFront(w);
  drag.on = true;
  drag.mode = mode;
  drag.startX = ev.clientX;
  drag.startY = ev.clientY;
  drag.orig = { x: w.x, y: w.y, w: w.w, h: w.h };
  window.addEventListener('pointermove', onDragMove);
  window.addEventListener('pointerup', endDrag);
}

function onDragMove(ev: PointerEvent) {
  if (!drag.on || !selected.value) return;
  const dx = (ev.clientX - drag.startX) / scaling.value;
  const dy = (ev.clientY - drag.startY) / scaling.value;
  const w = selected.value;
  if (drag.mode === 'move') {
    let nx = Math.max(0, Math.min(canvasW.value - w.w, drag.orig.x + dx));
    let ny = Math.max(0, Math.min(canvasH.value - w.h, drag.orig.y + dy));
    const s = snapLines(w, nx, ny);
    nx = Math.max(0, Math.min(canvasW.value - w.w, s.x));
    ny = Math.max(0, Math.min(canvasH.value - w.h, s.y));
    w.x = Math.round(nx);
    w.y = Math.round(ny);
  } else {
    w.w = Math.round(Math.max(120, Math.min(canvasW.value - w.x, drag.orig.w + dx)));
    w.h = Math.round(Math.max(80, Math.min(canvasH.value - w.y, drag.orig.h + dy)));
  }
}

function endDrag() {
  drag.on = false;
  guides.v = [];
  guides.h = [];
  window.removeEventListener('pointermove', onDragMove);
  window.removeEventListener('pointerup', endDrag);
  pushHistory();
}

/* ---------------- 取数 ---------------- */
async function runWidget(w: W) {
  if (!w.sql?.trim()) return;
  try {
    const res: any = await screenApi.runSql({ conn_id: w.conn_id, sql: w.sql, limit: 2000 });
    dataMap[w.id] = res;
    w.sqlError = '';
    // 联动字段默认值：原维度列（dimField），没有维度列时取第一列
    const cols: string[] = res?.columns || [];
    if (!w.linkedField && cols.length) w.linkedField = cols[Number(w.dimIndex ?? 0)] || cols[0];
  } catch (e: any) {
    w.sqlError = e?.response?.data?.message || e?.message || '查询失败';
    dataMap[w.id] = { columns: [], rows: [], error: w.sqlError };
  }
}

async function runAll() {
  await Promise.all(widgets.value.filter((w) => w.sql?.trim()).map((w) => runWidget(w)));
  ElMessage.success('已刷新数据');
}

/* ---------------- 保存 / 挂载 ---------------- */
async function save() {
  saving.value = true;
  try {
    const payload: any = {
      name: title.value?.trim() || '未命名',
      kind: kind.value,
      width: canvasW.value,
      height: canvasH.value,
      spec: {
        widgets: widgets.value,
        theme: theme.value,
        themePreset: themePreset.value,
        background: background.value || undefined,
        showGrid: showGrid.value,
        refreshSeconds: refreshSeconds.value,
      },
    };
    if (isNew.value) {
      const r: any = await screenApi.create(payload);
      currentVersion.value = Number(r?.version ?? 1) || 1;
      mountedMenuId.value = r?.menu_id ?? null;
      ElMessage.success('已创建');
      router.replace(`/custom/screen/edit/${r.id}`);
    } else {
      // 和 AI 应用、回滚共用同一个服务端版本 CAS：如果别人先保存了，返回 4009。
      const r: any = await screenApi.update(id.value, {
        ...payload,
        expectedVersion: currentVersion.value,
      });
      currentVersion.value = Number(r?.version ?? currentVersion.value + 1);
      ElMessage.success('已保存');
    }
  } catch (e: any) {
    const code = Number(e?.response?.data?.code ?? e?.code ?? 0);
    const message = e?.response?.data?.message || e?.message || '保存失败';
    if (code === 4009) {
      try {
        await ElMessageBox.confirm(
          `${message}。是否载入最新版本？当前未保存的修改将被覆盖。`,
          '保存冲突',
          {
            type: 'warning',
            confirmButtonText: '载入最新版本',
            cancelButtonText: '继续编辑',
          },
        );
        await load();
      } catch {
        // 用户选择继续编辑：保留画布，保存时会再次进行版本校验。
      }
    } else {
      ElMessage.error(message);
    }
  } finally {
    saving.value = false;
  }
}

async function doMount() {
  if (isNew.value) {
    ElMessage.warning('请先保存，再挂到菜单');
    return;
  }
  try {
    const res: any = await screenApi.mount(id.value, {
      pid: mountForm.pid,
      title: mountForm.title || title.value,
      icon: mountForm.icon,
      sort_order: mountForm.sort_order,
    });
    mountedMenuId.value = res?.menu_id || null;
    mountOpen.value = false;
    ElMessage.success('已挂到左侧菜单，刷新页面即可看到');
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '挂载失败');
  }
}

async function unmount() {
  try {
    await screenApi.unmount(id.value);
    mountedMenuId.value = null;
    ElMessage.success('已从菜单移除');
  } catch (e: any) {
    ElMessage.error(e?.message || '移除失败');
  }
}

function openPreview() {
  if (isNew.value) {
    ElMessage.warning('请先保存');
    return;
  }
  window.open(`/#/custom/view/${id.value}`, '_blank');
}

async function load() {
  loading.value = true;
  try {
    if (!isNew.value) {
      const r: any = await screenApi.detail(id.value);
      currentVersion.value = Number(r.version ?? 0) || 0;
      title.value = r.name;
      kind.value = r.kind || 'screen';
      canvasW.value = r.width || 1920;
      canvasH.value = r.height || 1080;
      const spec = r.spec || {};
      widgets.value = (spec.widgets || []).map((w: any) => ({ ...w }));
      theme.value = spec.theme || (kind.value === 'screen' ? 'dark' : 'light');
      // 老数据没有 themePreset 时用默认深色预设（向后兼容）
      themePreset.value = spec.themePreset ? { ...DEFAULT_PRESET, ...spec.themePreset } : { ...DEFAULT_PRESET };
      background.value = spec.background || '';
    refreshSeconds.value = Number(spec.refreshSeconds ?? 0) || 0;
      showGrid.value = spec.showGrid !== false;
      mountedMenuId.value = r.menu_id || null;
      if (widgets.value.length) {
        activeConn.value = widgets.value[0].conn_id || activeConn.value;
      }
      // 打开就先把数据拉一遍（否则画布上全是「暂无数据」）
      if (widgets.value.some((w) => w.sql)) {
        await runAll();
      }
    } else {
      canvasW.value = kind.value === 'screen' ? 1920 : 1200;
      canvasH.value = kind.value === 'screen' ? 1080 : 900;
      theme.value = kind.value === 'screen' ? 'dark' : 'light';
      themePreset.value = { ...(kind.value === 'screen' ? DEFAULT_PRESET : THEMES[3]!) };
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '加载失败');
  } finally {
    loading.value = false;
    history.value = [snap()];
    future.value = [];
    laterFit(fitScale, 60);
  }
}

async function loadParents() {
  try {
    parents.value = (await screenApi.parents()) as any[];
  } catch {
    parents.value = [];
  }
}

async function backToList() {
  await router.push(kind.value === 'report' ? '/custom/report' : '/custom/screen');
}

/* ---------------- 计算样式 ---------------- */
const canvasStyle = computed(() => {
  const base =
    background.value ||
    (theme.value === 'dark' ? 'linear-gradient(160deg,#0B1220,#111C33 60%,#0B1220)' : 'none');
  const grids =
    'linear-gradient(to right, rgba(148,163,184,.13) 1px, transparent 1px),linear-gradient(to bottom, rgba(148,163,184,.13) 1px, transparent 1px)';
  const layers: string[] = [];
  const sizes: string[] = [];
  if (base && base !== 'none') {
    layers.push(base);
    sizes.push('auto');
  }
  if (showGrid.value) {
    layers.push(grids);
    sizes.push('20px 20px,20px 20px');
  }
  return {
    width: `${canvasW.value}px`,
    height: `${canvasH.value}px`,
    transform: `scale(${scaling.value})`,
    transformOrigin: 'top left',
    backgroundColor: theme.value === 'dark' ? '#0B1220' : '#FFFFFF',
    backgroundImage: layers.length ? layers.join(',') : 'none',
    backgroundSize: sizes.length ? sizes.join(',') : 'auto',
  };
});

const rulerMarks = computed(() => {
  const out: number[] = [];
  for (let x = 0; x <= canvasW.value; x += 200) out.push(x);
  return out;
});
const rulerMarksY = computed(() => {
  const out: number[] = [];
  for (let y = 0; y <= canvasH.value; y += 200) out.push(y);
  return out;
});

// ---- 数据集（模板 SQL）选择，对应 SmartBI 的「选择业务数据集」 ----
const dsOpen = ref(false);
const dsKeyword = ref('');
const DS_TEMPLATES: Array<{ code: string; name: string; desc: string; sql: string }> = [
  {
    code: 'daily_work',
    name: '工作记录明细',
    desc: '日常记录逐条明细（日期/项目/内容/类型/工时）',
    sql: "select work_date, project, content, work_type, actual_hours from biz_daily where content <> '' order by work_date desc limit 500",
  },
  {
    code: 'daily_by_project',
    name: '按项目汇总工时',
    desc: '项目 / 记录数 / 工时',
    sql: "select project, count(*) as cnt, round(sum(actual_hours)::numeric, 1) as hours from biz_daily where content <> '' and project is not null group by project order by cnt desc",
  },
  {
    code: 'daily_by_month',
    name: '按月工时趋势',
    desc: '月份 / 记录数 / 工时',
    sql: "select to_char(work_date, 'YYYY-MM') as month, count(*) as cnt, round(sum(actual_hours)::numeric, 1) as hours from biz_daily where content <> '' group by 1 order by 1",
  },
  {
    code: 'ledger',
    name: '工作台账',
    desc: '日期 / 项目 / 事项 / 状态',
    sql: 'select record_date, project, title, status, priority from biz_ledger order by record_date desc limit 500',
  },
  {
    code: 'plan',
    name: '年度计划执行',
    desc: '月份 / 类别 / 计划内容 / 结果',
    sql: 'select month, category, content, result, actual_hours from biz_plan order by month, id limit 500',
  },
  {
    code: 'issue',
    name: '问题记录',
    desc: '类别 / 内容 / 严重程度 / 状态',
    sql: 'select category, title, severity, status from biz_issue order by id desc limit 500',
  },
  {
    code: 'project',
    name: '项目进度',
    desc: '项目 / 状态 / 进度 / 工时',
    sql: 'select name, status, progress, actual_hours from biz_project order by actual_hours desc limit 500',
  },
];
const dsItems = computed(() =>
  DS_TEMPLATES.filter((d) =>
    !dsKeyword.value
      ? true
      : (d.name + d.code + d.desc).toLowerCase().includes(dsKeyword.value.toLowerCase()),
  ),
);

function openDatasets() {
  dsOpen.value = true;
}

function pickDataset(d: { name: string; sql: string }) {
  if (!selected.value) {
    ElMessage.warning('请先在画布上选中一个组件');
    return;
  }
  selected.value.sql = d.sql;
  dsOpen.value = false;
  ElMessage.success(`已套用数据集：${d.name}`);
  runWidget(selected.value);
}

function onKeydown(ev: KeyboardEvent) {
  const tag = (ev.target as HTMLElement)?.tagName?.toLowerCase();
  if (tag === 'input' || tag === 'textarea' || (ev.target as HTMLElement)?.isContentEditable) return;
  const meta = ev.ctrlKey || ev.metaKey;
  // Ctrl/Cmd + [ / ]：折叠 / 展开左右栏（与常见 IDE 的侧栏快捷键一致）
  if (meta && (ev.key === '[' || ev.key === ']')) {
    ev.preventDefault();
    togglePanel(ev.key === '[' ? 'left' : 'right');
    return;
  }
  if (meta && ev.key.toLowerCase() === 'z' && !ev.shiftKey) {
    ev.preventDefault();
    undo();
    return;
  }
  if ((meta && ev.key.toLowerCase() === 'y') || (meta && ev.shiftKey && ev.key.toLowerCase() === 'z')) {
    ev.preventDefault();
    redo();
    return;
  }
  if (meta && ev.key.toLowerCase() === 'd') {
    ev.preventDefault();
    if (selected.value) duplicateWidget(selected.value);
    return;
  }
  if (ev.key === 'Delete' || ev.key === 'Backspace') {
    if (selected.value) {
      ev.preventDefault();
      removeWidget(selected.value);
    }
  }
}

onMounted(async () => {
  window.addEventListener('resize', onResize);
  window.addEventListener('keydown', onKeydown);
  window.addEventListener('resize', fitRootHeight);
  await Promise.all([loadConns(), loadParents()]);
  await load();
  await loadTables();
  laterFit(fitScale, 120);
  laterFit(fitRootHeight, 60);
  laterFit(fitRootHeight, 400);
});

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize);
  window.removeEventListener('keydown', onKeydown);
  window.removeEventListener('resize', fitRootHeight);
  clearLibClickTimer();
  // 清掉还没执行的自适应任务，避免卸载后继续操作已销毁的 DOM
  while (fitTimers.length) {
    clearTimeout(fitTimers.pop()!);
  }
  endDrag();
});
</script>

<template>
  <div
    ref="rootEl"
    v-loading="loading"
    class="flex min-h-0 w-full flex-col gap-2 overflow-hidden p-2"
    :style="{ height: rootHeight }"
  >
    <!-- 顶栏 -->
    <div class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-1.5 dark:border-gray-700 dark:bg-gray-900">
      <el-button size="small" text @click="backToList">← 返回</el-button>
      <el-input v-model="title" size="small" style="width: 200px" placeholder="名称" />
      <el-tag size="small" :type="kind === 'screen' ? 'primary' : 'success'">{{ kind === 'screen' ? '大屏' : '报表' }}</el-tag>
      <span class="text-xs text-gray-400">{{ canvasW }}×{{ canvasH }}</span>
      <el-tag v-if="linkValue" size="small" type="warning" closable @close="clearLink">
        联动：{{ linkValue }}
      </el-tag>
      <div class="ml-auto flex flex-wrap items-center gap-1.5">
        <el-tooltip content="撤销 (Ctrl+Z)" placement="bottom">
          <el-button size="small" :disabled="!canUndo" @click="undo">↶</el-button>
        </el-tooltip>
        <el-tooltip content="重做 (Ctrl+Y)" placement="bottom">
          <el-button size="small" :disabled="!canRedo" @click="redo">↷</el-button>
        </el-tooltip>
        <el-dropdown trigger="click" @command="align">
          <el-button size="small">对齐 ▾</el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="left">左对齐</el-dropdown-item>
              <el-dropdown-item command="hcenter">水平居中</el-dropdown-item>
              <el-dropdown-item command="right">右对齐</el-dropdown-item>
              <el-dropdown-item command="top" divided>顶对齐</el-dropdown-item>
              <el-dropdown-item command="vcenter">垂直居中</el-dropdown-item>
              <el-dropdown-item command="bottom">底对齐</el-dropdown-item>
              <el-dropdown-item command="__dh" divided @click="distribute('h')">水平等距</el-dropdown-item>
              <el-dropdown-item command="__dv" @click="distribute('v')">垂直等距</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <el-dropdown trigger="click">
          <el-button size="small">主题 ▾</el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item v-for="t in THEMES" :key="t.name" @click="applyTheme(t)">
                <span class="mr-1.5 inline-flex items-center gap-0.5 align-middle">
                  <span
                    class="inline-block h-3 w-3 rounded-sm border border-black/10 dark:border-white/20"
                    :style="{ background: t.bg }"
                    title="背景"
                  ></span>
                  <span
                    class="inline-block h-3 w-3 rounded-sm border border-black/10 dark:border-white/20"
                    :style="{ background: t.panel }"
                    title="卡片"
                  ></span>
                  <span
                    class="inline-block h-3 w-3 rounded-sm border border-black/10 dark:border-white/20"
                    :style="{ background: t.accent }"
                    title="主色"
                  ></span>
                </span>
                <span class="align-middle">{{ t.name }}</span>
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <template v-if="!isNew">
          <ScreenAiAssistant
            :screen-id="id"
            :version="currentVersion"
            :kind="kind"
            @changed="load"
            @reload="load"
          />
          <ScreenVersionDrawer
            :screen-id="id"
            :version="currentVersion"
            @reload="load"
            @restored="load"
          />
        </template>
        <el-button size="small" @click="runAll">刷新数据</el-button>
        <el-button size="small" @click="openPreview">预览</el-button>
        <el-button size="small" @click="mountOpen = true">挂到菜单</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
      </div>
    </div>

    <div class="flex min-h-0 flex-1 gap-2">
      <!-- 左：竖排页签 + 面板（可折叠，状态存 localStorage） -->
      <div
        v-show="panels.left"
        class="flex shrink-0 overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
      >
        <div class="flex w-14 shrink-0 flex-col items-center gap-1 border-r border-gray-200 bg-gray-50/70 py-2 dark:border-gray-700 dark:bg-gray-800/40">
          <button
            v-for="s in LEFTS"
            :key="s.k"
            class="flex w-12 flex-col items-center gap-0.5 rounded py-1.5 text-[10px] transition"
            :class="leftTab === s.k ? 'bg-primary/10 font-medium text-primary' : 'text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-800'"
            @click="leftTab = s.k as any"
          >
            <span class="text-base leading-4">{{ s.icon }}</span>
            <span>{{ s.label }}</span>
          </button>
        </div>

        <div class="flex min-h-0 w-[220px] flex-col">
          <div class="flex items-center gap-1 border-b border-gray-200 px-2 py-1.5 text-xs font-semibold dark:border-gray-700">
            {{ leftTab === 'comp' ? '组件库' : leftTab === 'data' ? '数据集' : '图层' }}
            <span class="text-[10px] font-normal text-gray-400">{{ leftTab === 'comp' ? TYPES.length : leftTab === 'layer' ? widgets.length : '' }}</span>
            <div class="ml-auto flex items-center gap-1">
              <el-button v-if="leftTab === 'data'" link size="small" @click="openDatasets">选数据集</el-button>
              <button
                class="flex h-5 w-5 shrink-0 items-center justify-center rounded text-gray-400 transition hover:bg-gray-100 hover:text-primary dark:hover:bg-gray-800"
                title="收起左栏 (Ctrl+[)"
                @click="togglePanel('left')"
              >
                <svg viewBox="0 0 24 24" fill="none" class="h-4 w-4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M15 18l-6-6 6-6" />
                </svg>
              </button>
            </div>
          </div>

          <!-- 组件库 -->
          <div v-if="leftTab === 'comp'" class="flex min-h-0 flex-1 flex-col p-1.5">
            <el-input v-model="compSearch" size="small" placeholder="搜索组件" clearable class="mb-1.5" />
            <div class="grid min-h-0 flex-1 grid-cols-2 content-start gap-1.5 overflow-auto">
              <button
                v-for="t in filteredTypes"
                :key="t.type"
                class="group flex flex-col items-center gap-1 rounded-lg border border-gray-200 bg-white px-1 py-2 text-[11px] transition hover:-translate-y-0.5 hover:border-primary hover:shadow-sm dark:border-gray-700 dark:bg-gray-900"
                :title="t.hint || t.name"
                @click="onLibClick(t.type)"
                @dblclick="onLibDblClick(t.type)"
              >
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  class="h-5 w-5 text-gray-500 group-hover:text-primary dark:text-gray-400"
                  stroke="currentColor"
                  stroke-width="1.6"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <path v-for="(d, i) in iconPaths(t.icon)" :key="i" :d="d" />
                </svg>
                <span class="truncate text-gray-600 group-hover:text-primary dark:text-gray-300">{{ t.name }}</span>
              </button>
            </div>
            <div class="mt-1 border-t border-gray-200 pt-1 text-[10px] leading-4 text-gray-400 dark:border-gray-700">
              单击加到画布 · 双击加到可见区域中心 · 拖标题移动
            </div>
          </div>

          <!-- 数据集 -->
          <div v-else-if="leftTab === 'data'" class="flex min-h-0 flex-1 flex-col gap-1.5 p-1.5">
            <el-select v-model="activeConn" size="small" placeholder="选择连接" @change="loadTables">
              <el-option v-for="c in conns" :key="c.id" :label="c.name" :value="c.id" />
            </el-select>
            <div
              class="min-h-0 flex-1 overflow-y-auto rounded border border-gray-200 dark:border-gray-700"
              :style="{ maxHeight: 'calc(100vh - 300px)' }"
            >
              <div
                v-for="t in tables"
                :key="t.schema + '.' + t.name"
                class="flex cursor-pointer items-center gap-1 px-1.5 py-1 text-[11px] hover:bg-blue-50 dark:hover:bg-gray-800"
                :class="activeTable === t.name ? 'bg-blue-50 font-medium text-blue-600 dark:bg-gray-800' : ''"
                @click="pickTable(t)"
              >
                <span class="opacity-60">{{ t.type === '视图' ? '👁' : '▤' }}</span>
                <span class="truncate">{{ t.name }}</span>
                <span v-if="t.comment" class="ml-auto max-w-[70px] truncate text-[10px] text-gray-400">{{ t.comment }}</span>
              </div>
              <div v-if="!tables.length" class="p-2 text-center text-[11px] text-gray-400">没有表</div>
            </div>
            <div v-if="activeTable" class="max-h-[200px] overflow-y-auto rounded border border-gray-200 p-1 dark:border-gray-700">
              <div class="mb-1 px-1 text-[10px] text-gray-400">{{ activeTable }} · 字段（点一下加到 SQL）</div>
              <div
                v-for="f in tableFields"
                :key="f"
                class="cursor-pointer truncate rounded px-1 py-0.5 text-[11px] hover:bg-gray-100 dark:hover:bg-gray-800"
                @click="addFieldToSql(f)"
              >
                {{ f }}
              </div>
              <div v-if="fieldLoading" class="text-[10px] text-gray-400">读取字段…</div>
            </div>
          </div>

          <!-- 图层 -->
          <div v-else class="min-h-0 flex-1 overflow-auto p-1">
            <div
              v-for="w in layers"
              :key="'ly' + w.id"
              class="group flex cursor-pointer items-center gap-1 rounded px-1 py-1 text-[11px]"
              :class="selectedId === w.id ? 'bg-blue-50 text-blue-600 dark:bg-gray-800' : 'hover:bg-gray-100 dark:hover:bg-gray-800'"
              @click="select(w)"
            >
              <span class="opacity-60">{{ TYPES.find((t) => t.type === w.type)?.icon || '▫' }}</span>
              <input
                v-if="renameId === w.id"
                :value="w.title"
                class="w-full min-w-0 rounded border px-1 text-[11px] dark:border-gray-600 dark:bg-gray-800"
                @click.stop
                @keyup.enter="(e) => commitRename(w, e)"
                @blur="(e) => commitRename(w, e)"
                @keyup.esc="renameId = ''"
              />
              <span
                v-else
                class="truncate"
                :class="w.hidden ? 'line-through opacity-50' : ''"
                :title="w.title || w.type"
                @dblclick.stop="startRename(w)"
                >{{ w.title || w.type }}</span
              >
              <span class="ml-auto flex shrink-0 items-center gap-0.5 opacity-0 group-hover:opacity-100">
                <button :title="w.locked ? '解锁' : '锁定'" @click.stop="toggleLock(w)">{{ w.locked ? '🔒' : '🔓' }}</button>
                <button :title="w.hidden ? '显示' : '隐藏'" @click.stop="toggleHide(w)">{{ w.hidden ? '🚫' : '👁' }}</button>
                <button title="上移" @click.stop="layerUp(w)">↑</button>
                <button title="下移" @click.stop="layerDown(w)">↓</button>
              </span>
            </div>
            <div v-if="!widgets.length" class="p-2 text-center text-[11px] text-gray-400">还没有组件</div>
          </div>
        </div>
      </div>

      <!-- 左栏收起后的展开条（折叠后保留一个可点的窄条，避免「藏起来找不回」） -->
      <button
        v-if="!panels.left"
        class="group flex w-6 shrink-0 flex-col items-center justify-center gap-2 rounded-lg border bg-white py-2 text-gray-400 transition hover:border-primary hover:text-primary dark:border-gray-700 dark:bg-gray-900"
        title="展开左栏 (Ctrl+[)"
        @click="togglePanel('left')"
      >
        <svg viewBox="0 0 24 24" fill="none" class="h-4 w-4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M9 18l6-6-6-6" />
        </svg>
        <span class="text-[10px] tracking-[2px]" style="writing-mode: vertical-rl">左栏</span>
      </button>

      <!-- 中：画布（缩放条挂在 wrapEl 内，不会被左栏折叠带走） -->
      <div
        ref="wrapEl"
        class="relative flex min-h-0 min-w-0 flex-1 items-center justify-center overflow-auto rounded-lg border bg-gray-100 p-4 dark:border-gray-700 dark:bg-gray-800"
        @click.self="selectWidget(null)"
      >
        <!-- 底部浮动缩放条 -->
        <div class="pointer-events-auto absolute bottom-3 left-1/2 z-10 flex -translate-x-1/2 items-center gap-1 rounded-full border border-gray-200 bg-white/95 px-2 py-1 text-[11px] shadow-md dark:border-gray-700 dark:bg-gray-900/95">
          <button class="rounded px-1.5 hover:bg-gray-100 dark:hover:bg-gray-800" title="缩小" @click="setZoom(Math.max(0.25, Math.round((scaling - 0.1) * 100) / 100))">−</button>
          <span class="w-10 text-center tabular-nums">{{ Math.round(scaling * 100) }}%</span>
          <button class="rounded px-1.5 hover:bg-gray-100 dark:hover:bg-gray-800" title="放大" @click="setZoom(Math.min(2, Math.round((scaling + 0.1) * 100) / 100))">＋</button>
          <span class="mx-1 h-3 w-px bg-gray-200 dark:bg-gray-700"></span>
          <button class="rounded px-1.5" :class="zoomMode === 'auto' ? 'text-primary font-medium' : 'hover:bg-gray-100 dark:hover:bg-gray-800'" @click="setZoom('auto' as any)">自适应</button>
          <button class="rounded px-1.5" :class="zoomMode === 1 ? 'text-primary font-medium' : 'hover:bg-gray-100 dark:hover:bg-gray-800'" @click="setZoom(1 as any)">100%</button>
        </div>

        <div
          class="relative"
          :style="{ width: `${canvasW * scaling}px`, height: `${canvasH * scaling}px` }"
        >
          <!-- 标尺 -->
          <div class="absolute -top-3 left-0 h-3 text-[9px] text-gray-400" :style="{ width: `${canvasW * scaling}px` }">
            <span
              v-for="m in rulerMarks"
              :key="'x' + m"
              class="absolute -translate-x-1/2"
              :style="{ left: `${m * scaling}px` }"
            >
              {{ m }}
            </span>
          </div>
          <div class="absolute top-0 -left-3 w-3 text-[9px] text-gray-400" :style="{ height: `${canvasH * scaling}px` }">
            <span
              v-for="m in rulerMarksY"
              :key="'y' + m"
              class="absolute -translate-y-1/2"
              :style="{ top: `${m * scaling}px` }"
            >
              {{ m }}
            </span>
          </div>

          <!-- 画布本体：点空白处（事件目标是画布自身）取消选中 -->
          <div
            ref="canvasEl"
            class="absolute top-0 left-0 origin-top-left shadow-lg"
            :style="canvasStyle"
            @click="selectWidget(null)"
          >
            <!-- 对齐参考线 -->
            <div
              v-for="v in guides.v"
              :key="'gv' + v"
              class="pointer-events-none absolute top-0 bottom-0 w-px bg-fuchsia-400"
              :style="{ left: `${v}px` }"
            ></div>
            <div
              v-for="hh in guides.h"
              :key="'gh' + hh"
              class="pointer-events-none absolute right-0 left-0 h-px bg-fuchsia-400"
              :style="{ top: `${hh}px` }"
            ></div>

            <div
              v-for="w in widgets"
              :key="w.id"
              v-show="!w.hidden"
              class="absolute overflow-hidden rounded border"
              :class="selectedId === w.id ? 'border-blue-500 ring-2 ring-blue-400/40' : theme === 'dark' ? 'border-white/10' : 'border-gray-200'"
              :style="{
                left: `${w.x}px`,
                top: `${w.y}px`,
                width: `${w.w}px`,
                height: `${w.h}px`,
                background: themePreset.panel || (theme === 'dark' ? 'rgba(255,255,255,0.03)' : 'rgba(255,255,255,0.9)'),
                cursor: w.locked ? 'not-allowed' : 'default',
              }"
              @click.stop="!w.locked && select(w)"
              @mouseenter="hoverId = w.id"
              @mouseleave="hoverId = ''"
            >
              <!-- 标题栏（常显）；类型切换与操作 hover 才出现，悬浮在卡片上方不占高度 -->
              <div
                class="flex h-6 items-center gap-1 border-b border-black/5 px-1.5 text-[11px] dark:border-white/10"
                :class="theme === 'dark' ? 'bg-white/[0.07] text-slate-200' : 'bg-gray-100/90 text-gray-600'"
              >
                <span
                  class="cursor-move px-0.5 opacity-60"
                  :class="w.locked ? 'opacity-20' : ''"
                  title="拖动"
                  @pointerdown="(e) => !w.locked && startDrag(e, w, 'move')"
                >⠿</span>
                <span class="truncate font-medium" :title="w.title">{{ w.title || TYPES.find((t) => t.type === w.type)?.name }}</span>
                <span class="ml-auto shrink-0 text-[10px] opacity-60">{{ TYPES.find((t) => t.type === w.type)?.icon }}</span>
              </div>

              <div
                v-show="hoverId === w.id || selectedId === w.id"
                class="absolute -top-7 left-0 z-10 flex h-6 items-center gap-0.5 rounded border border-gray-200 bg-white px-1 shadow-sm dark:border-gray-600 dark:bg-gray-800"
                @mouseenter="hoverId = w.id"
              >
                <span
                  class="cursor-move px-0.5"
                  :class="w.locked ? 'opacity-30' : ''"
                  title="拖动"
                  @pointerdown="(e) => !w.locked && startDrag(e, w, 'move')"
                >⠿</span>
                <button
                  v-for="t in TYPES"
                  :key="t.type"
                  class="rounded px-1 text-[11px] leading-5"
                  :class="w.type === t.type ? 'bg-blue-500 text-white' : 'hover:bg-blue-100'"
                  :title="t.name"
                  @click.stop="changeType(w, t.type)"
                >
                  {{ t.icon }}
                </button>
                <span class="ml-auto flex items-center gap-1 pr-1 text-[10px]">
                  <span v-if="w.locked" title="已锁定">🔒</span>
                  <a class="cursor-pointer hover:text-blue-500" @click.stop="duplicateWidget(w)">复制</a>
                  <a class="cursor-pointer hover:text-rose-500" @click.stop="removeWidget(w)">删</a>
                </span>
              </div>
              <div class="absolute inset-x-0 bottom-0 top-6 overflow-hidden">
                <WidgetRenderer
                  :widget="w"
                  :data="dataMap[w.id]"
                  :dark="theme === 'dark'"
                  :theme-preset="themePreset"
                  :link-value="w.linkFilter ? '' : linkValue"
                  @pick="(n) => onWidgetPick(w, n)"
                />
              </div>
              <div
                v-if="!w.locked"
                class="absolute right-0 bottom-0 h-3 w-3 cursor-se-resize"
                :class="theme === 'dark' ? 'bg-white/30' : 'bg-gray-300'"
                @pointerdown="(e) => startDrag(e, w, 'resize')"
              ></div>
            </div>

            <div v-if="!widgets.length" class="absolute inset-0 flex items-center justify-center text-sm text-gray-400">
              从左侧「组件库」添加组件，或点数据集里的表直接出图
            </div>

          </div>
        </div>
      </div>

      <!-- 右栏收起后的展开条 -->
      <button
        v-if="!panels.right"
        class="group flex w-6 shrink-0 flex-col items-center justify-center gap-2 rounded-lg border bg-white py-2 text-gray-400 transition hover:border-primary hover:text-primary dark:border-gray-700 dark:bg-gray-900"
        title="展开右栏 (Ctrl+])"
        @click="togglePanel('right')"
      >
        <svg viewBox="0 0 24 24" fill="none" class="h-4 w-4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M15 18l-6-6 6-6" />
        </svg>
        <span class="text-[10px] tracking-[2px]" style="writing-mode: vertical-rl">属性</span>
      </button>

      <!-- 右：设置（可折叠，状态存 localStorage） -->
      <div
        v-show="panels.right"
        class="flex w-[300px] shrink-0 flex-col overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
      >
        <div class="flex shrink-0 border-b text-xs dark:border-gray-700">
          <button
            v-for="(t, k) in { data: '数据', style: '样式', echarts: 'ECharts' }"
            :key="k"
            class="flex-1 py-1.5"
            :class="rightTab === k ? 'border-b-2 border-blue-500 font-medium text-blue-600' : 'text-gray-500'"
            @click="rightTab = k as any"
          >
            {{ t }}
          </button>
          <button
            class="flex w-7 shrink-0 items-center justify-center text-gray-400 transition hover:bg-gray-100 hover:text-primary dark:hover:bg-gray-800"
            title="收起右栏 (Ctrl+])"
            @click="togglePanel('right')"
          >
            <svg viewBox="0 0 24 24" fill="none" class="h-4 w-4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <path d="M9 18l6-6-6-6" />
            </svg>
          </button>
        </div>

        <div class="min-h-0 flex-1 overflow-auto p-2">
          <template v-if="selected">
            <el-form label-position="top" size="small">
              <!-- 数据 -->
              <template v-if="rightTab === 'data'">
                <el-form-item label="标题">
                  <el-input v-model="selected.title" />
                </el-form-item>

                <!-- 筛选器：自身不取数，只提供参数 -->
                <template v-if="selected.type === 'filter'">
                  <el-form-item label="显示名">
                    <el-input v-model="selected.filterLabel" placeholder="如：项目" />
                  </el-form-item>
                  <el-form-item label="参数名">
                    <el-input v-model="selected.filterParam" placeholder="如：project（SQL 里写 {{project}}）" />
                  </el-form-item>
                  <el-form-item label="控件">
                    <el-select v-model="selected.filterControl" size="small">
                      <el-option label="下拉选择" value="select" />
                      <el-option label="文本输入" value="input" />
                    </el-select>
                  </el-form-item>
                  <el-form-item label="默认值">
                    <el-input v-model="selected.filterDefault" placeholder="留空表示全部" />
                  </el-form-item>
                  <el-form-item label="候选值 SQL">
                    <el-input
                      v-model="selected.filterOptionsSql"
                      type="textarea"
                      :rows="3"
                      placeholder="select distinct project from biz_daily where project is not null"
                    />
                  </el-form-item>
                  <div class="mb-2 text-[11px] text-gray-400">
                    其它组件的 SQL 里写 <code v-text="'{{' + (selected.filterParam || 'param') + '}}'"></code>。
                    文本值请放在单引号内（如 <code v-text="'\'' + '{{' + (selected.filterParam || 'param') + '}}' + '\''"></code>）；
                    单引号外仅支持数字，避免 SQL 注入。
                  </div>
                </template>

                <template v-else>
                  <el-form-item label="数据连接">
                    <el-select v-model="selected.conn_id" style="width: 100%">
                      <el-option v-for="c in conns" :key="c.id" :label="c.name" :value="c.id" />
                    </el-select>
                  </el-form-item>
                  <el-form-item label="SQL（只读）">
                    <el-input v-model="selected.sql" type="textarea" :rows="5" />
                  </el-form-item>
                  <div class="mb-2 flex items-center gap-2">
                    <el-button size="small" type="primary" plain @click="runWidget(selected)">试跑</el-button>
                    <span class="text-[11px] text-gray-400">
                      {{ dataMap[selected.id]?.rowCount ?? 0 }} 行
                      {{ dataMap[selected.id]?.elapsedMs ? `· ${dataMap[selected.id].elapsedMs}ms` : '' }}
                    </span>
                  </div>
                </template>
                <div v-if="selected.type === 'kpi'" class="grid grid-cols-2 gap-1">
                  <el-form-item label="取值列">
                    <el-input-number v-model="selected.valIndex" :min="0" size="small" controls-position="right" />
                  </el-form-item>
                  <el-form-item label="单位">
                    <el-input v-model="selected.unit" size="small" placeholder="h / 条" />
                  </el-form-item>
                </div>

                <!-- 新增：进度环 / 水位图的目标值（值列求和 / target） -->
                <div v-if="['ring', 'liquid'].includes(selected.type)">
                  <el-form-item label="目标值（求和 / 目标 = 进度）">
                    <el-input-number v-model="selected.target" :min="1" size="small" controls-position="right" />
                  </el-form-item>
                  <div class="mb-2 text-[11px] text-gray-400">
                    进度 = 数值列求和 / 目标值；超出 100% 时环只画满一圈，文字仍显示真实百分比。
                  </div>
                </div>

                <!-- 新增：图片地址 -->
                <div v-if="selected.type === 'image'">
                  <el-form-item label="图片地址">
                    <el-input v-model="selected.src" placeholder="https://… 或 /static/a.png" />
                  </el-form-item>
                  <div class="mb-2 text-[11px] text-gray-400">渲染为铺满容器（object-fit: cover）。</div>
                </div>

                <!-- 新增：分割线 / 标题条的文案与对齐 -->
                <div v-if="selected.type === 'divider'" class="grid grid-cols-2 gap-1">
                  <el-form-item label="标题文案">
                    <el-input v-model="selected.title" size="small" placeholder="如：本月概览" />
                  </el-form-item>
                  <el-form-item label="对齐">
                    <el-select v-model="selected.align" size="small">
                      <el-option label="左对齐" value="left" />
                      <el-option label="居中" value="center" />
                      <el-option label="右对齐" value="right" />
                    </el-select>
                  </el-form-item>
                </div>

                <div
                  v-if="['bar', 'barStack', 'barH', 'line', 'area', 'pie', 'scatter', 'gauge', 'radar', 'word', 'progress', 'funnel', 'heatmap', 'treemap', 'sunburst', 'ring', 'liquid', 'timeline', 'statGroup'].includes(selected.type)"
                  class="grid grid-cols-2 gap-1"
                >
                  <el-form-item label="维度列">
                    <el-select v-model="selected.dimIndex" size="small">
                      <el-option v-for="(c, i) in dataMap[selected.id]?.columns || []" :key="c" :label="c" :value="i" />
                    </el-select>
                  </el-form-item>
                  <el-form-item label="数值列">
                    <el-select v-model="selected.valIndex" size="small">
                      <el-option v-for="(c, i) in dataMap[selected.id]?.columns || []" :key="c" :label="c" :value="i" />
                    </el-select>
                  </el-form-item>
                </div>

                <!-- 新增：热力图第二维度（默认自动取第一个非数值列；留空即单行退化） -->
                <div v-if="selected.type === 'heatmap'">
                  <el-form-item label="第二维度列（热力图 Y 轴）">
                    <el-select v-model="selected.dim2Index" size="small" clearable placeholder="自动：第一个非数值列">
                      <el-option
                        v-for="(c, i) in dataMap[selected.id]?.columns || []"
                        :key="'d2' + c"
                        :label="c"
                        :value="i"
                      />
                    </el-select>
                  </el-form-item>
                </div>

                <div v-if="['table'].includes(selected.type)">
                  <el-form-item label="最多行数">
                    <el-input-number v-model="selected.pageSize" :min="5" :max="1000" size="small" controls-position="right" />
                  </el-form-item>
                </div>
                <div v-if="selected.type === 'pivot'">
                  <el-form-item label="行维度">
                    <el-select v-model="selected.pivot.rows" multiple size="small" style="width: 100%">
                      <el-option v-for="c in dataMap[selected.id]?.columns || []" :key="c" :label="c" :value="c" />
                    </el-select>
                  </el-form-item>
                  <el-form-item label="列维度">
                    <el-select v-model="selected.pivot.cols" multiple size="small" style="width: 100%">
                      <el-option v-for="c in dataMap[selected.id]?.columns || []" :key="c" :label="c" :value="c" />
                    </el-select>
                  </el-form-item>
                  <el-form-item label="数值字段">
                    <el-select v-model="selected.pivot.values" multiple size="small" style="width: 100%">
                      <el-option v-for="c in dataMap[selected.id]?.columns || []" :key="c" :label="c" :value="{ field: c, agg: 'sum' }" />
                    </el-select>
                  </el-form-item>
                </div>
                <div v-if="selected.type !== 'filter'" class="rounded bg-gray-50 p-2 text-[11px] text-gray-500 dark:bg-gray-800">
                  字段：{{ (dataMap[selected.id]?.columns || []).join(' / ') || '（试跑后显示）' }}
                </div>
              </template>

              <!-- 样式 -->
              <template v-else-if="rightTab === 'style'">
                <el-form-item label="位置与尺寸">
                  <div class="grid w-full grid-cols-2 gap-1">
                    <el-input-number v-model="selected.x" :min="0" size="small" controls-position="right" />
                    <el-input-number v-model="selected.y" :min="0" size="small" controls-position="right" />
                    <el-input-number v-model="selected.w" :min="120" size="small" controls-position="right" />
                    <el-input-number v-model="selected.h" :min="80" size="small" controls-position="right" />
                  </div>
                </el-form-item>
                <el-form-item label="主色 / 字号">
                  <el-color-picker v-model="selected.color" size="small" />
                </el-form-item>
                <el-form-item label="字号">
                  <el-input-number v-model="selected.fontSize" :min="10" :max="72" size="small" controls-position="right" />
                </el-form-item>
                <el-form-item label="标题字号">
                  <el-input-number v-model="selected.titleSize" :min="10" :max="48" size="small" controls-position="right" />
                </el-form-item>
                <el-divider class="!my-2" />
                <el-form-item label="作为联动筛选器">
                  <div class="flex w-full items-center gap-2">
                    <el-switch v-model="selected.linkFilter" size="small" />
                    <span class="text-[11px] text-gray-400">点击该项即筛选其它组件</span>
                  </div>
                </el-form-item>
                <el-form-item label="联动字段">
                  <el-input
                    v-model="selected.linkedField"
                    size="small"
                    :placeholder="defaultLinkedField(selected) || '默认取维度列 / 第一列'"
                  />
                </el-form-item>
                <div class="mb-2 rounded bg-gray-50 p-2 text-[11px] leading-4 text-gray-500 dark:bg-gray-800">
                  联动值：<span class="font-medium text-amber-600">{{ linkValue || '未选择' }}</span>
                  <el-button v-if="linkValue" link size="small" type="primary" @click="clearLink">清除</el-button>
                  <div class="mt-0.5">其它组件只保留「联动字段 = 联动值」的行；字段不存在时不做过滤。</div>
                </div>
                <el-form-item label="点击跳转链接">
                  <el-input
                    v-model="selected.jumpUrl"
                    size="small"
                    placeholder="/work/daily 或 https://…（留空不跳转）"
                  />
                </el-form-item>
              </template>

              <!-- ECharts -->
              <template v-else>
                <div class="mb-1 text-[11px] text-gray-500">
                  可覆盖任意 ECharts option（JSON），例如 series / xAxis / grid / legend / tooltip
                </div>
                <div class="mb-1">
                  <el-button size="small" plain :disabled="!ECHARTS_PRESETS[selected.type]" @click="applyEchartsPreset">
                    一键填入「{{ selected.type }}」推荐样式
                  </el-button>
                </div>
                <el-input
                  v-model="selected.echartsOption"
                  type="textarea"
                  :rows="14"
                  placeholder='{"series":[{"type":"bar","barWidth":12}],"grid":{"left":60}}'
                />
                <div class="mt-2 flex gap-2">
                  <el-button size="small" @click="selected.echartsOption = ''">清空</el-button>
                  <el-button size="small" type="primary" plain @click="runWidget(selected)">重新渲染</el-button>
                </div>
              </template>
            </el-form>
          </template>

          <!-- 未选中：画布设置 -->
          <template v-else>
            <div class="mb-2 text-xs font-medium">画布设置</div>
            <el-form label-position="top" size="small">
              <el-form-item label="尺寸">
                <div class="flex gap-1">
                  <el-input-number v-model="canvasW" :min="320" size="small" controls-position="right" />
                  <el-input-number v-model="canvasH" :min="240" size="small" controls-position="right" />
                </div>
              </el-form-item>
              <el-form-item label="主题">
                <el-radio-group v-model="theme" size="small">
                  <el-radio-button value="dark">深色</el-radio-button>
                  <el-radio-button value="light">浅色</el-radio-button>
                </el-radio-group>
              </el-form-item>
              <el-form-item label="网格">
                <el-switch v-model="showGrid" />
              </el-form-item>
              <el-form-item label="拖拽吸附">
                <el-switch v-model="snapEnabled" />
                <span class="ml-2 text-[11px] text-gray-400">关闭后拖动不吸附对齐线</span>
              </el-form-item>
              <el-form-item label="背景（CSS）">
                <el-input v-model="background" placeholder="linear-gradient(...) 或 #0B1220" />
              </el-form-item>
              <el-form-item label="自动刷新（秒，0=关闭）">
                <el-input-number v-model="refreshSeconds" :min="0" :max="86400" size="small" controls-position="right" />
                <span class="ml-2 text-[11px] text-gray-400">发布后按这个间隔重新取数，默认 0（只有手动刷新）</span>
              </el-form-item>
              <div v-if="mountedMenuId" class="rounded bg-emerald-50 p-2 text-center text-[11px] text-emerald-700">
                已挂到菜单 #{{ mountedMenuId }}
                <el-button link size="small" type="danger" @click="unmount">移除</el-button>
              </div>
            </el-form>
          </template>
        </div>
      </div>
    </div>

    <!-- 挂载菜单 -->
    <el-dialog v-model="mountOpen" title="挂到左侧菜单" width="520px" append-to-body>
      <el-form label-width="90px" size="small">
        <el-form-item label="父级菜单">
          <el-select v-model="mountForm.pid" clearable filterable placeholder="顶级（不选则为一级菜单）" style="width: 100%">
            <el-option v-for="p in parents" :key="p.id" :label="p.label" :value="p.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="菜单名称">
          <el-input v-model="mountForm.title" :placeholder="title" />
        </el-form-item>
        <el-form-item label="图标">
          <el-input v-model="mountForm.icon" placeholder="lucide:layout-dashboard" />
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="mountForm.sort_order" :min="0" :max="999" size="small" />
        </el-form-item>
        <el-alert type="info" :closable="false" title="写入 sys_menu，路径 /custom/view/{id}，刷新页面后左侧出现" />
      </el-form>
      <template #footer>
        <el-button size="small" @click="mountOpen = false">取消</el-button>
        <el-button size="small" type="primary" @click="doMount">确定挂载</el-button>
      </template>
    </el-dialog>

    <!-- 选择数据集（参考 SmartBI「选择业务数据集」） -->
    <el-dialog v-model="dsOpen" title="选择数据集" width="720px" append-to-body>
      <el-input
        v-model="dsKeyword"
        size="small"
        placeholder="输入关键字过滤"
        clearable
        class="mb-2"
        style="width: 260px"
      />
      <el-table :data="dsItems" size="small" height="320" @row-click="pickDataset">
        <el-table-column prop="name" label="名称" width="180" />
        <el-table-column prop="code" label="代码" width="150" />
        <el-table-column prop="desc" label="说明" />
      </el-table>
      <template #footer>
        <span class="mr-auto text-[11px] text-gray-400">点击一行即把该数据集的 SQL 套到当前选中组件</span>
        <el-button size="small" @click="dsOpen = false">取消</el-button>
      </template>
    </el-dialog>
  </div>
</template>
