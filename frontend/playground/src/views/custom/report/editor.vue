<script lang="ts" setup>
/**
 * 自定义报表 · 透视表编辑器
 * 左侧字段池（可拖拽）→ 行 / 列 / 值 三个投放区 → 实时透视预览
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';

import { useRoute, useRouter } from 'vue-router';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';
import { screenApi } from '#/api/screen';

import { buildPivot, fmtNum } from '../screen/pivot-util';
import ScreenAiAssistant from '../screen/screen-ai-assistant.vue';
import ScreenVersionDrawer from '../screen/screen-version-drawer.vue';

const route = useRoute();
const router = useRouter();
const id = computed(() => Number(route.params.id || 0));
const isNew = computed(() => !id.value);

/* ---------------- 左栏折叠 ---------------- */
/** 折叠状态持久化 key（数据表 + 字段池左栏） */
const PANELS_KEY = 'report-editor:panels';
/** 面板可见状态；默认展开，首次进来与改造前表现一致 */
const panels = reactive({ left: true });

function loadPanels() {
  try {
    const raw = localStorage.getItem(PANELS_KEY);
    if (!raw) return;
    const s = JSON.parse(raw);
    if (typeof s?.left === 'boolean') panels.left = s.left;
  } catch {
    /* 解析失败就用默认值 */
  }
}

function savePanels() {
  try {
    localStorage.setItem(PANELS_KEY, JSON.stringify({ left: panels.left }));
  } catch {
    /* 隐私模式等存储异常忽略 */
  }
}

/** 折叠/展开左栏；本页没有 fitScale，宽度交给 flex 自动重排 */
function togglePanel(side: 'left') {
  if (side === 'left') panels.left = !panels.left;
  savePanels();
}

loadPanels();

/** 快捷键：Ctrl/Cmd + [ 折叠或展开左栏（输入框里不劫持） */
function onKeydown(e: KeyboardEvent) {
  const el = e.target as HTMLElement | null;
  if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable)) return;
  const meta = e.ctrlKey || e.metaKey;
  if (!meta) return;
  if (e.key === '[' || e.code === 'BracketLeft') {
    e.preventDefault();
    togglePanel('left');
  }
}

const loading = ref(false);
const saving = ref(false);
/** 服务端快照版本；旧数据没有版本快照时是 0（首次保存会补建 v1，再生成 v2）。 */
const currentVersion = ref(0);
const name = ref('未命名报表');

const conns = ref<any[]>([]);
const tables = ref<any[]>([]);
const connId = ref<number | null>(null);
const table = ref('');
const sql = ref('select * from biz_daily limit 2000');
const columns = ref<string[]>([]);
const rows = ref<any[][]>([]);
const running = ref(false);
const errText = ref('');

type Agg = 'sum' | 'count' | 'avg' | 'max' | 'min';
/** 一个值度量：字段 + 该字段自己的聚合方式（多值时可各不相同） */
type PivotValueCfg = { field: string; agg: Agg };

const bucket = reactive<{ rows: string[]; cols: string[]; values: PivotValueCfg[] }>({
  rows: [],
  cols: [],
  values: [],
});

/** 新加入「值」的默认聚合；改动时同步应用到已配置的值 */
const agg = ref<Agg>('sum');

const AGG_OPTS: { v: Agg; l: string }[] = [
  { v: 'sum', l: '求和' },
  { v: 'count', l: '计数' },
  { v: 'avg', l: '平均' },
  { v: 'max', l: '最大' },
  { v: 'min', l: '最小' },
];
const AGG_LABEL: Record<Agg, string> = {
  sum: '求和',
  count: '计数',
  avg: '平均',
  max: '最大',
  min: '最小',
};
const aggLabelOf = (a?: Agg) => AGG_LABEL[a || 'sum'] || '求和';

// 报表形态：透视表 / 普通明细表
const variant = ref<'pivot' | 'table'>('pivot');
// 普通表要展示的列（按顺序）
const tableCols = ref<string[]>([]);
// 发布到页面上的自定义筛选项
const pageFilters = ref<{ field: string; label: string; control: 'select' | 'input' }[]>([]);
const colComments = ref<Record<string, string>>({});
const schema = ref('');
const mountOpen = ref(false);
const mountForm = reactive({ pid: null as any, title: '', icon: 'lucide:table-2', sort_order: 100 });
const parents = ref<any[]>([]);
const mounting = ref(false);

const dragField = ref('');

// ---- 过滤条件（参考 SmartBI 的「过滤条件」区） ----
type FilterRow = { field: string; op: string; value: string };
const filters = ref<FilterRow[]>([]);
const OPTS = [
  { v: '=', l: '等于' },
  { v: '!=', l: '不等于' },
  { v: '>', l: '大于' },
  { v: '>=', l: '大于等于' },
  { v: '<', l: '小于' },
  { v: '<=', l: '小于等于' },
  { v: 'like', l: '包含' },
  { v: 'notnull', l: '不为空' },
];

function addFilter() {
  filters.value.push({ field: columns.value[0] || '', op: '=', value: '' });
}
function removeFilter(i: number) {
  filters.value.splice(i, 1);
}

const filteredRows = computed(() => {
  const fs = filters.value.filter((f) => f.field && (f.op === 'notnull' || f.value !== ''));
  if (!fs.length) return rows.value;
  return rows.value.filter((r) =>
    fs.every((f) => {
      const idx = columns.value.indexOf(f.field);
      if (idx < 0) return true;
      const v = r[idx];
      if (f.op === 'notnull') return v !== null && v !== undefined && String(v) !== '';
      const s = v === null || v === undefined ? '' : String(v);
      const num = typeof v === 'number' ? Number(f.value) : Number.NaN;
      const both = typeof v === 'number' && !Number.isNaN(num);
      switch (f.op) {
        case '=':
          return both ? v === num : s === f.value;
        case '!=':
          return both ? v !== num : s !== f.value;
        case '>':
          return both ? v > num : s > f.value;
        case '>=':
          return both ? v >= num : s >= f.value;
        case '<':
          return both ? v < num : s < f.value;
        case '<=':
          return both ? v <= num : s <= f.value;
        case 'like':
          return s.includes(f.value);
        default:
          return true;
      }
    }),
  );
});

// ---- 分页 ----
const page = ref(1);
const pageSize = ref(50);
// 透视表按行键分页；普通表按过滤后的明细行数分页
const pageCount = computed(() => {
  const total = variant.value === 'table' ? filteredRows.value.length : result.value.rowKeys.length;
  return Math.max(1, Math.ceil(total / pageSize.value));
});
watch(columns, () => { page.value = 1; });

const pagedKeys = computed(() => {
  const start = (page.value - 1) * pageSize.value;
  return result.value.rowKeys.slice(start, start + pageSize.value);
});

const result = computed(() => {
  const r = buildPivot(columns.value, filteredRows.value, {
    rows: bucket.rows,
    cols: bucket.cols,
    values: bucket.values.map((v) => ({ field: v.field, agg: v.agg })),
  });
  // 无列维度时不显示「合计」列（否则与末尾合计重复）
  if (!bucket.cols.length) r.colKeys = [];
  // 行按合计值降序，便于阅读
  if (bucket.values.length) {
    r.rowKeys.sort(
      (a, b) =>
        (r.rowTotals[b]?.[activeValue.value] ?? 0) - (r.rowTotals[a]?.[activeValue.value] ?? 0),
    );
  }
  return r;
});

const showTotalCol = computed(() => bucket.cols.length > 0);

// 切形态 / 改过滤 / 改每页条数后，当前页可能越界，夹回最后一页
// 注意：必须放在 result / pageCount 依赖链之后，否则 watch 首次求值会踩到 result 的 TDZ
watch(pageCount, (n) => {
  if (page.value > n) page.value = n;
});

/** 多值度量时，预览显示哪一个（0 起） */
const activeValue = ref(0);
watch(
  () => bucket.values.length,
  (n) => {
    if (activeValue.value >= n) activeValue.value = 0;
  },
);

/** 占比：某个度量的当前值 / 该度量总计 */
const showPct = ref(false);
function pctOf(v: number, vi: number) {
  const total = result.value.grandTotals?.[vi] ?? 0;
  if (!total) return '0%';
  return `${((v / total) * 100).toFixed(1)}%`;
}

/** 条件格式：数值热力（按当前页数值 min~max 映射背景深浅，纯展示不改 spec） */
const heatOn = ref(false);
const heatRange = computed(() => {
  let min = Number.POSITIVE_INFINITY;
  let max = Number.NEGATIVE_INFINITY;
  const take = (v: any) => {
    const n = Number(v);
    if (!Number.isFinite(n) || n === 0) return;
    if (n < min) min = n;
    if (n > max) max = n;
  };
  for (const rk of result.value.rowKeys) {
    const cols = result.value.cells[rk] || {};
    for (const ck of Object.keys(cols)) {
      const arr = cols[ck];
      if (Array.isArray(arr)) arr.forEach(take);
      else take(arr);
    }
  }
  return { min: Number.isFinite(min) ? min : 0, max: Number.isFinite(max) ? max : 0 };
});
/** 数值 → 背景色（青蓝渐变，越深值越大） */
function heatStyle(v: any) {
  if (!heatOn.value) return {};
  const n = Number(v);
  if (!Number.isFinite(n) || n === 0) return {};
  const { min, max } = heatRange.value;
  const span = max - min || 1;
  const t = Math.max(0, Math.min(1, (n - min) / span));
  const alpha = 0.08 + t * 0.42;
  return { background: `rgba(37, 99, 235, ${alpha.toFixed(3)})` };
}

/** 图表视图（纯 CSS 条形，不引额外依赖） */
const chartView = ref(false);
const barRows = computed(() =>
  result.value.rowKeys
    .map((rk) => ({ key: rk, v: result.value.rowTotals[rk]?.[activeValue.value] ?? 0 }))
    .sort((a, b) => b.v - a.v)
    .slice(0, 15),
);
const barMax = computed(() => Math.max(1, ...barRows.value.map((r) => r.v)));

/** 页面筛选项：下拉时取真实候选值 */
async function loadFilterOptions(f: any) {
  if (!connId.value || !f.field) return;
  try {
    const res: any = await requestClient.get(`/custom/conns/${connId.value}/distinct`, {
      params: { table: table.value, column: f.field, limit: 200 },
    });
    f.options = res?.values || [];
    ElMessage.success(`取到 ${f.options.length} 个候选值`);
  } catch (e: any) {
    ElMessage.error(e?.message || '取候选值失败');
  }
}

/** 导出当前透视结果为 CSV（多值度量并列展开） */
function exportCsv() {
  const metricHead = (v: PivotValueCfg) => `${v.field}·${aggLabelOf(v.agg)}`;
  const noCol = !result.value.colKeys.length;
  const head: string[] = [bucket.rows.join(' / ') || '全部'];
  result.value.colKeys.forEach((ck) =>
    bucket.values.forEach((v) => head.push(`${ck} · ${metricHead(v)}`)),
  );
  if (noCol) bucket.values.forEach((v) => head.push(metricHead(v)));
  if (showTotalCol.value) bucket.values.forEach((v) => head.push(`合计 · ${metricHead(v)}`));
  const lines = [head.map((h) => `"${h}"`).join(',')];
  result.value.rowKeys.forEach((rk) => {
    const row: any[] = [rk];
    result.value.colKeys.forEach((ck) =>
      bucket.values.forEach((_, vi) => row.push(result.value.cells[rk]?.[ck]?.[vi] ?? 0)),
    );
    // 无列维度时，正文展示的就是行合计，导出同样用行合计
    if (noCol) bucket.values.forEach((_, vi) => row.push(result.value.rowTotals[rk]?.[vi] ?? 0));
    if (showTotalCol.value) bucket.values.forEach((_, vi) => row.push(result.value.rowTotals[rk]?.[vi] ?? 0));
    lines.push(row.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(','));
  });
  const blob = new Blob([`\uFEFF${lines.join('\r\n')}`], { type: 'text/csv;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `${name.value || 'report'}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}
/** 下载文本文件（带 BOM，Excel 中文不乱码） */
function downloadBlob(content: string, filename: string, mime: string) {
  const blob = new Blob([`\uFEFF${content}`], { type: mime });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}
function xmlEsc(v: any) {
  return String(v ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/** 普通表每列的数值范围（用于数值热力） */
const plainColRanges = computed(() => {
  const m: Record<string, { min: number; max: number }> = {};
  for (const c of tableCols.value) {
    const idx = columns.value.indexOf(c);
    if (idx < 0) continue;
    let min = Number.POSITIVE_INFINITY;
    let max = Number.NEGATIVE_INFINITY;
    for (const r of filteredRows.value) {
      const n = Number(r[idx]);
      if (Number.isFinite(n) && r[idx] !== null && r[idx] !== '') {
        if (n < min) min = n;
        if (n > max) max = n;
      }
    }
    if (Number.isFinite(min)) m[c] = { min, max };
  }
  return m;
});
function plainHeat(c: string, v: any) {
  if (!heatOn.value) return {};
  const r = plainColRanges.value[c];
  if (!r) return {};
  const n = Number(v);
  if (!Number.isFinite(n) || v === null || v === '') return {};
  const span = r.max - r.min || 1;
  const t = Math.max(0, Math.min(1, (n - r.min) / span));
  return { background: `rgba(37, 99, 235, ${(0.06 + t * 0.34).toFixed(3)})` };
}

/** 导出 Excel（SpreadsheetML，单表；透视导出全部行 + 合计行） */
function exportXls() {
  const rows: any[][] = [];
  if (variant.value === 'table') {
    rows.push(['#', ...tableCols.value]);
    filteredRows.value.forEach((r, ri) => {
      rows.push([ri + 1, ...tableCols.value.map((c) => r[columns.value.indexOf(c)])]);
    });
  } else {
    const metricHead = (v: PivotValueCfg) => `${v.field}·${aggLabelOf(v.agg)}`;
    const noCol = !result.value.colKeys.length;
    const head: any[] = [bucket.rows.join(' / ') || '全部'];
    result.value.colKeys.forEach((ck) =>
      bucket.values.forEach((v) => head.push(`${ck} · ${metricHead(v)}`)),
    );
    if (noCol) bucket.values.forEach((v) => head.push(metricHead(v)));
    if (showTotalCol.value) bucket.values.forEach((v) => head.push(`合计 · ${metricHead(v)}`));
    rows.push(head);
    result.value.rowKeys.forEach((rk) => {
      const row: any[] = [rk];
      result.value.colKeys.forEach((ck) =>
        bucket.values.forEach((_, vi) => row.push(result.value.cells[rk]?.[ck]?.[vi] ?? 0)),
      );
      if (noCol) bucket.values.forEach((_, vi) => row.push(result.value.rowTotals[rk]?.[vi] ?? 0));
      if (showTotalCol.value) {
        bucket.values.forEach((_, vi) => row.push(result.value.rowTotals[rk]?.[vi] ?? 0));
      }
      rows.push(row);
    });
    const tr: any[] = ['合计'];
    if (!noCol) {
      result.value.colKeys.forEach((ck) =>
        bucket.values.forEach((_, vi) => tr.push(result.value.colTotals?.[ck]?.[vi] ?? 0)),
      );
    } else {
      bucket.values.forEach((_, vi) => tr.push(result.value.grandTotals?.[vi] ?? 0));
    }
    if (showTotalCol.value) {
      bucket.values.forEach((_, vi) => tr.push(result.value.grandTotals?.[vi] ?? 0));
    }
    rows.push(tr);
  }
  const body = rows
    .map((r) => {
      const cells = r
        .map((v) => {
          const isNum = typeof v === 'number' && Number.isFinite(v);
          return isNum
            ? `<Cell><Data ss:Type="Number">${v}</Data></Cell>`
            : `<Cell><Data ss:Type="String">${xmlEsc(v)}</Data></Cell>`;
        })
        .join('');
      return `<Row>${cells}</Row>`;
    })
    .join('');
  const sheetName = xmlEsc((name.value || 'report').slice(0, 28));
  const xml =
    '<?xml version="1.0" encoding="UTF-8"?>' +
    '<?mso-application progid="Excel.Sheet"?>' +
    '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">' +
    `<Worksheet ss:Name="${sheetName}"><Table>${body}</Table></Worksheet></Workbook>`;
  downloadBlob(xml, `${name.value || 'report'}.xls`, 'application/vnd.ms-excel');
  ElMessage.success(`已导出 Excel（${rows.length} 行）`);
}


// 普通表分页数据
const plainRows = computed(() => {
  const start = (page.value - 1) * pageSize.value;
  return filteredRows.value.slice(start, start + pageSize.value);
});
const fmtCell = (v: any) => (v === null || v === undefined ? '' : String(v));

/** 透视表展示的度量列；未配置值时占位一列，避免表头/表体错位 */
const pivotMetrics = computed<PivotValueCfg[]>(() =>
  bucket.values.length ? bucket.values : [{ field: '值', agg: agg.value }],
);
const metricCount = computed(() => pivotMetrics.value.length);
const pivotColspan = computed(
  () =>
    1 +
    result.value.colKeys.length * metricCount.value +
    (showTotalCol.value ? metricCount.value : 0),
);

const unusedFields = computed(() =>
  columns.value.filter(
    (c) =>
      !bucket.rows.includes(c) &&
      !bucket.cols.includes(c) &&
      !bucket.values.some((v) => v.field === c),
  ),
);

async function loadConns() {
  try {
    const res: any = await requestClient.get('/custom/conns', { params: { page: 1, pageSize: 200 } });
    conns.value = res?.items || res || [];
    if (!connId.value && conns.value.length) connId.value = conns.value[0]!.id;
  } catch {
    conns.value = [];
  }
}

async function loadTables() {
  if (!connId.value) return;
  try {
    const res: any = await requestClient.get(`/custom/conns/${connId.value}/tables`);
    tables.value = res?.tables || [];
  } catch {
    tables.value = [];
  }
}

function useTable(t: any) {
  table.value = t.name;
  schema.value = t.schema || '';
  sql.value = `select * from ${t.schema && t.schema !== 'public' ? t.schema + '.' : ''}${t.name} limit 2000`;
  // 换表时清掉上一张表的维度/过滤，避免字段不存在导致 0 行
  bucket.rows = [];
  bucket.cols = [];
  bucket.values = [];
  filters.value = [];
  pageFilters.value = [];
  void loadColumns();
  void run();
}

async function loadColumns() {
  if (!connId.value || !table.value) return;
  try {
    const r: any = await requestClient.get(`/custom/conns/${connId.value}/columns`, {
      params: { table: table.value, schema: schema.value || undefined },
    });
    const map: Record<string, string> = {};
    for (const c of r?.columns || []) map[c.name] = c.comment || '';
    colComments.value = map;
  } catch {
    colComments.value = {};
  }
}

const colLabel = (c: string) => (colComments.value[c] ? `${c}（${colComments.value[c]}）` : c);

async function run() {
  if (!sql.value.trim()) return;
  running.value = true;
  errText.value = '';
  try {
    const res: any = await screenApi.runSql({ conn_id: connId.value, sql: sql.value, limit: 5000 });
    columns.value = res?.columns || [];
    rows.value = res?.rows || [];
    if (res?.error) errText.value = res.error;
    // 从 SQL 反推表名，补上字段中文注释
    if (!table.value) {
      const m = sql.value.match(/from\s+([\w]+)\.?([\w]+)?/i);
      if (m) {
        const a = m[1]!;
        const b = m[2];
        if (b) {
          schema.value = a;
          table.value = b;
        } else {
          table.value = a;
        }
      }
    }
    if (table.value) void loadColumns();
    if (!tableCols.value.length) tableCols.value = [...columns.value];
    // 默认配置：挑基数适中的文本列做行，第一个数值列做值
    if (!bucket.rows.length) {
      const pick = columns.value.find((c, i) => {
        const set = new Set(rows.value.map((r) => String(r[i])));
        return set.size > 1 && set.size <= 60 && rows.value.some((r) => typeof r[i] === 'string');
      });
      bucket.rows = [pick || columns.value[0]!].filter(Boolean) as string[];
    }
    if (!bucket.values.length) {
      // 选「度量列」：排除 id 类主键/外键，优先名字像度量且总和不为 0
      let best = -1;
      let bestScore = -1;
      columns.value.forEach((c, i) => {
        if (/^id$/i.test(c) || /_id$/i.test(c)) return;
        const nums = rows.value.map((r) => r[i]).filter((v) => typeof v === 'number');
        if (!nums.length) return;
        const sum = nums.reduce((a, b) => a + Math.abs(Number(b)), 0);
        if (sum === 0) return;
        const nameBonus = /hours|amount|count|qty|num|price|时长|工时/i.test(c) ? 1e6 : 0;
        const score = nameBonus + sum;
        if (score > bestScore) {
          bestScore = score;
          best = i;
        }
      });
      if (best >= 0) bucket.values = [{ field: columns.value[best]!, agg: agg.value }];
    }
  } catch (e: any) {
    errText.value = e?.response?.data?.message || e?.message || '查询失败';
    columns.value = [];
    rows.value = [];
  } finally {
    running.value = false;
  }
}

function onDrop(target: 'rows' | 'cols' | 'values') {
  const f = dragField.value;
  if (!f) return;
  // 从「值」拖到别处再拖回来时，保留原来的聚合方式
  const prevAgg = bucket.values.find((x) => x.field === f)?.agg;
  removeField(f);
  if (target === 'rows') bucket.rows.push(f);
  else if (target === 'cols') bucket.cols.push(f);
  else bucket.values.push({ field: f, agg: prevAgg ?? agg.value });
  dragField.value = '';
}

function removeField(f: string) {
  bucket.rows = bucket.rows.filter((x) => x !== f);
  bucket.cols = bucket.cols.filter((x) => x !== f);
  bucket.values = bucket.values.filter((x) => x.field !== f);
}

function removeValue(f: string) {
  bucket.values = bucket.values.filter((x) => x.field !== f);
}

function move(f: string, target: 'rows' | 'cols' | 'values') {
  removeField(f);
  if (target === 'rows') bucket.rows.push(f);
  else if (target === 'cols') bucket.cols.push(f);
  else bucket.values.push({ field: f, agg: agg.value });
}

async function save() {
  if (variant.value === 'pivot' && !bucket.values.length && !bucket.rows.length) {
    ElMessage.warning('至少配置行维度或值');
    return;
  }
  if (variant.value === 'table' && !tableCols.value.length) {
    ElMessage.warning('请先选择要显示的列');
    return;
  }
  saving.value = true;
  try {
    const widget: any =
      variant.value === 'pivot'
        ? {
            id: 'pivot1',
            type: 'pivot',
            title: name.value,
            x: 0,
            y: 0,
            w: 1200,
            h: 640,
            conn_id: connId.value,
            sql: sql.value,
            pivot: {
              rows: bucket.rows,
              cols: bucket.cols,
              values: bucket.values.map((v) => ({ field: v.field, agg: v.agg })),
            },
            heat: heatOn.value,
            filters: filters.value,
          }
        : {
            id: 'table1',
            type: 'table',
            title: name.value,
            x: 0,
            y: 0,
            w: 1200,
            h: 640,
            conn_id: connId.value,
            sql: sql.value,
            table: { cols: tableCols.value, pageSize: pageSize.value },
            filters: filters.value,
          };
    const payload: any = {
      name: name.value?.trim() || '未命名报表',
      kind: 'report',
      width: 1200,
      height: 800,
      spec: {
        widgets: [widget],
        theme: 'light',
        variant: variant.value,
        filters: pageFilters.value,
      },
    };
    if (isNew.value) {
      const r: any = await screenApi.create(payload);
      currentVersion.value = Number(r?.version ?? 1) || 1;
      ElMessage.success('已创建');
      router.replace(`/custom/report/edit/${r.id}`);
    } else {
      // 与通用编辑器、AI 应用共用服务端版本 CAS；冲突返回 4009。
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
        // 继续编辑：保留输入内容。
      }
    } else {
      ElMessage.error(message);
    }
  } finally {
    saving.value = false;
  }
}

async function load() {
  loading.value = true;
  try {
    if (!isNew.value) {
      const r: any = await screenApi.detail(id.value);
      currentVersion.value = Number(r.version ?? 0) || 0;
      name.value = r.name;
      variant.value = r.spec?.variant || 'pivot';
      pageFilters.value = r.spec?.filters || [];
      const w = (r.spec?.widgets || [])[0];
      if (w) {
        connId.value = w.conn_id || connId.value;
        sql.value = w.sql || sql.value;
        bucket.rows = w.pivot?.rows || [];
        bucket.cols = w.pivot?.cols || [];
        bucket.values = (w.pivot?.values || []).map((v: any) => ({
          field: v.field,
          agg: (v.agg || 'sum') as Agg,
        }));
        agg.value = (w.pivot?.values?.[0]?.agg || 'sum') as Agg;
        heatOn.value = !!w.heat;
        tableCols.value = w.table?.cols || [];
        if (w.table?.pageSize) pageSize.value = w.table.pageSize;
        await run();
      }
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

async function openMount() {
  try {
    const r: any = await screenApi.parents();
    parents.value = Array.isArray(r) ? r : (r?.items ?? []);
  } catch {
    parents.value = [];
  }
  mountForm.title = name.value;
  mountOpen.value = true;
}

async function doMount() {
  mounting.value = true;
  try {
    await screenApi.mount(id.value, {
      pid: mountForm.pid,
      title: mountForm.title || name.value,
      icon: mountForm.icon,
      sort_order: mountForm.sort_order,
    });
    ElMessage.success('已发布到左侧菜单，刷新页面后可见');
    mountOpen.value = false;
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '发布失败');
  } finally {
    mounting.value = false;
  }
}

onMounted(async () => {
  window.addEventListener('keydown', onKeydown);
  await loadConns();
  await loadTables();
  await load();
  if (!rows.value.length) await run();
});

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown);
});
</script>

<template>
  <div v-loading="loading" class="flex h-full min-h-0 w-full flex-col gap-2 p-2">
    <!-- 顶栏 -->
    <div class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-1.5 dark:border-gray-700 dark:bg-gray-900">
      <el-button size="small" text @click="router.push('/custom/report')">← 返回</el-button>
      <el-input v-model="name" size="small" style="width: 200px" placeholder="报表名称" />
      <el-radio-group v-model="variant" size="small">
        <el-radio-button value="pivot">透视表</el-radio-button>
        <el-radio-button value="table">普通表</el-radio-button>
      </el-radio-group>
      <el-select v-model="connId" size="small" style="width: 170px" @change="loadTables">
        <el-option v-for="c in conns" :key="c.id" :label="c.name" :value="c.id" />
      </el-select>
      <el-button size="small" :loading="running" @click="run">取数</el-button>
      <div class="ml-auto flex gap-1.5">
        <template v-if="!isNew">
          <ScreenAiAssistant
            :screen-id="id"
            :version="currentVersion"
            kind="report"
            single-widget-only
            :expected-widget-type="variant"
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
        <el-button size="small" @click="openMount">发布到菜单</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
      </div>
    </div>

    <div class="flex min-h-0 flex-1 gap-2">
      <!-- 左：表 + 字段池（可折叠，状态存 localStorage） -->
      <div v-show="panels.left" class="flex w-[220px] shrink-0 flex-col gap-2 overflow-hidden">
        <div class="max-h-[240px] overflow-auto rounded-lg border bg-white p-1.5 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-1 flex items-center text-xs font-medium">
            数据表
            <button
              class="ml-auto flex h-4 w-4 shrink-0 items-center justify-center rounded text-gray-400 transition hover:bg-gray-100 hover:text-primary dark:hover:bg-gray-800"
              title="收起左栏 (Ctrl+[)"
              @click="togglePanel('left')"
            >
              <svg viewBox="0 0 24 24" fill="none" class="h-3.5 w-3.5" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M15 18l-6-6 6-6" />
              </svg>
            </button>
          </div>
          <div
            v-for="t in tables"
            :key="t.schema + '.' + t.name"
            class="cursor-pointer truncate rounded px-1.5 py-1 text-[11px] hover:bg-blue-50 dark:hover:bg-gray-800"
            :class="table === t.name ? 'bg-blue-50 font-medium text-blue-600' : ''"
            :title="t.comment || t.name"
            @click="useTable(t)"
          >
            {{ t.type === '视图' ? '👁' : '▤' }} {{ t.name }}
            <span v-if="t.comment" class="text-gray-400">· {{ t.comment }}</span>
          </div>
        </div>
        <div class="flex min-h-0 flex-1 flex-col rounded-lg border bg-white p-1.5 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-1 text-xs font-medium">字段（拖到右侧）</div>
          <div class="min-h-0 flex-1 overflow-auto">
            <div
              v-for="c in unusedFields"
              :key="c"
              class="mb-1 cursor-grab truncate rounded border px-1.5 py-1 text-[11px] hover:border-primary dark:border-gray-700"
              :title="colComments[c] || c"
              draggable="true"
              @dragstart="dragField = c"
              @dblclick="move(c, variant === 'table' ? 'rows' : 'rows')"
            >
              {{ c }}
              <span v-if="colComments[c]" class="text-gray-400"> · {{ colComments[c] }}</span>
            </div>
            <div v-if="!unusedFields.length" class="text-[11px] text-gray-400">先「取数」获取字段</div>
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
        <span class="text-[10px] tracking-[2px]" style="writing-mode: vertical-rl">字段</span>
      </button>

      <!-- 中：SQL + 投放区 + 预览 -->
      <div class="flex min-h-0 min-w-0 flex-1 flex-col gap-2 overflow-hidden">
        <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
          <el-input v-model="sql" type="textarea" :rows="2" size="small" placeholder="select ..." />
          <div class="mt-1 flex items-center gap-2 text-[11px] text-gray-400">
            <span>{{ rows.length }} 行 · {{ columns.length }} 列</span>
            <span v-if="errText" class="text-rose-500">{{ errText }}</span>
            <span class="ml-auto">新增值聚合：</span>
            <el-select v-model="agg" size="small" style="width: 90px">
              <el-option v-for="o in AGG_OPTS" :key="o.v" :label="o.l" :value="o.v" />
            </el-select>
          </div>
        </div>

        <div v-if="variant === 'pivot'" class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-1.5 flex items-center gap-2 text-xs font-medium">
            设置
            <span class="text-[11px] font-normal text-gray-400">把左侧字段拖到下面，或双击字段加到行维度</span>
            <el-button class="ml-auto" size="small" text type="danger" @click="bucket.rows = []; bucket.cols = []; bucket.values = []">清空</el-button>
          </div>
          <div class="flex flex-col gap-1.5">
            <div
              v-for="b in [
                { key: 'rows', label: '行维度', hint: '分组的维度，可多层' },
                { key: 'cols', label: '列维度', hint: '横向展开的维度' },
                { key: 'values', label: '值', hint: '要汇总的数值列' },
              ]"
              :key="b.key"
              class="flex min-h-[42px] items-center gap-2 rounded border border-dashed px-2 py-1"
              :class="
                b.key === 'rows'
                  ? 'border-blue-300 bg-blue-50/50 dark:border-blue-800 dark:bg-blue-900/10'
                  : b.key === 'cols'
                    ? 'border-emerald-300 bg-emerald-50/50 dark:border-emerald-800 dark:bg-emerald-900/10'
                    : 'border-amber-300 bg-amber-50/50 dark:border-amber-800 dark:bg-amber-900/10'
              "
              @dragover.prevent
              @drop="onDrop(b.key as any)"
            >
              <div class="w-24 shrink-0">
                <div class="text-[11px] font-medium text-gray-600 dark:text-gray-300">{{ b.label }}</div>
                <div class="truncate text-[10px] text-gray-400">{{ b.hint }}</div>
              </div>
              <div class="flex flex-1 flex-wrap items-center gap-1">
                <template v-if="b.key === 'values'">
                  <span
                    v-for="f in bucket.values"
                    :key="f.field"
                    class="flex cursor-move items-center gap-1 rounded bg-white px-1.5 py-0.5 text-[11px] shadow-sm dark:bg-gray-800"
                    draggable="true"
                    @dragstart="dragField = f.field"
                  >
                    {{ colLabel(f.field) }}
                    <el-select
                      :model-value="f.agg"
                      size="small"
                      style="width: 76px"
                      @change="(v: any) => (f.agg = v)"
                      @dragstart.stop.prevent
                    >
                      <el-option v-for="o in AGG_OPTS" :key="o.v" :label="o.l" :value="o.v" />
                    </el-select>
                    <a class="text-gray-400 hover:text-rose-500" @click="removeValue(f.field)">×</a>
                  </span>
                </template>
                <template v-else>
                  <span
                    v-for="f in (bucket as any)[b.key]"
                    :key="f"
                    class="flex cursor-move items-center gap-1 rounded bg-white px-1.5 py-0.5 text-[11px] shadow-sm dark:bg-gray-800"
                    draggable="true"
                    @dragstart="dragField = f"
                  >
                    {{ colLabel(f) }}
                    <a class="text-gray-400 hover:text-rose-500" @click="removeField(f)">×</a>
                  </span>
                </template>
                <span v-if="!(bucket as any)[b.key].length" class="text-[11px] text-gray-400">拖字段到这里</span>
              </div>
            </div>
          </div>
        </div>

        <!-- 普通表：选择要展示的列 -->
        <div v-if="variant === 'table'" class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-1 flex items-center gap-2">
            <span class="text-[11px] font-medium">显示列</span>
            <span class="text-[11px] text-gray-400">勾选要展示的字段，顺序即表格列顺序</span>
            <el-button class="ml-auto" size="small" text @click="tableCols = [...columns]">全选</el-button>
            <el-button size="small" text @click="tableCols = []">清空</el-button>
          </div>
          <div class="flex flex-wrap gap-1.5">
            <el-checkbox
              v-for="c in columns"
              :key="c"
              :model-value="tableCols.includes(c)"
              size="small"
              @change="(v: any) => (tableCols = v ? [...tableCols, c] : tableCols.filter((x) => x !== c))"
            >
              {{ c }}<span v-if="colComments[c]" class="text-gray-400">（{{ colComments[c] }}）</span>
            </el-checkbox>
          </div>
        </div>

        <!-- 页面筛选项（发布后显示在页面上） -->
        <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-1 flex items-center gap-2">
            <span class="text-[11px] font-medium">页面筛选项</span>
            <span class="text-[11px] text-gray-400">发布到菜单后，页面上会出现这些筛选控件</span>
            <el-button
              class="ml-auto"
              size="small"
              text
              @click="
                pageFilters.push({
                  field: columns.find((c) => !/^id$|_id$/.test(c)) || columns[0] || '',
                  label: colComments[columns.find((c) => !/^id$|_id$/.test(c)) || columns[0] || ''] || '筛选',
                  control: 'select',
                })
              "
            >
              + 添加筛选项
            </el-button>
            <el-button v-if="pageFilters.length" size="small" text type="danger" @click="pageFilters = []">清空</el-button>
          </div>
          <div v-if="!pageFilters.length" class="py-1 text-[11px] text-gray-400">无筛选项</div>
          <div v-for="(f, i) in pageFilters" :key="i" class="mb-1 flex flex-wrap items-center gap-1.5">
            <el-select v-model="f.field" size="small" style="width: 170px" filterable @change="f.label = colComments[f.field] || f.field">
              <el-option v-for="c in columns" :key="c" :label="colLabel(c)" :value="c" />
            </el-select>
            <el-input v-model="f.label" size="small" style="width: 130px" placeholder="显示名称" />
            <el-select v-model="f.control" size="small" style="width: 100px">
              <el-option label="下拉选择" value="select" />
              <el-option label="文本输入" value="input" />
            </el-select>
            <el-button
              v-if="f.control === 'select'"
              size="small"
              text
              type="primary"
              @click="loadFilterOptions(f)"
            >
              取候选值（{{ (f.options || []).length }}）
            </el-button>
            <a class="text-[11px] text-gray-400 hover:text-rose-500" @click="pageFilters.splice(i, 1)">删除</a>
          </div>
        </div>
        <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-1 flex items-center gap-2">
            <span class="text-[11px] font-medium">过滤条件</span>
            <span class="text-[11px] text-gray-400">在透视前先过滤原始数据</span>
            <el-button class="ml-auto" size="small" text @click="addFilter">+ 添加条件</el-button>
            <el-button v-if="filters.length" size="small" text type="danger" @click="filters = []">清空</el-button>
          </div>
          <div v-if="!filters.length" class="py-1 text-[11px] text-gray-400">无过滤条件</div>
          <div v-for="(f, i) in filters" :key="i" class="mb-1 flex flex-wrap items-center gap-1.5">
            <el-select v-model="f.field" size="small" style="width: 150px" filterable>
              <el-option v-for="c in columns" :key="c" :label="c" :value="c" />
            </el-select>
            <el-select v-model="f.op" size="small" style="width: 100px">
              <el-option v-for="o in OPTS" :key="o.v" :label="o.l" :value="o.v" />
            </el-select>
            <el-input
              v-if="f.op !== 'notnull'"
              v-model="f.value"
              size="small"
              style="width: 160px"
              placeholder="值"
            />
            <a class="text-[11px] text-gray-400 hover:text-rose-500" @click="removeFilter(i)">删除</a>
          </div>
        </div>

        <!-- 普通表工具条 -->
        <div
          v-if="variant === 'table'"
          class="flex items-center gap-3 rounded-lg border bg-white px-2 py-1 text-[11px] dark:border-gray-700 dark:bg-gray-900"
        >
          <el-checkbox v-model="heatOn" size="small">数值热力</el-checkbox>
          <el-button class="ml-auto" size="small" text @click="exportCsv">导出 CSV</el-button>
          <el-button size="small" text @click="exportXls">导出 Excel</el-button>
        </div>

        <!-- 普通表预览 -->
        <div
          v-if="variant === 'table'"
          class="min-h-0 flex-1 overflow-auto rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
        >
          <table class="w-full border-collapse text-[11px]">
            <thead class="sticky top-0 bg-gray-50 text-gray-500">
              <tr>
                <th class="border px-2 py-1 text-left font-normal">#</th>
                <th v-for="c in tableCols" :key="c" class="border px-2 py-1 text-left font-normal">
                  {{ c }}<span v-if="colComments[c]" class="text-gray-400"> · {{ colComments[c] }}</span>
                </th>
              </tr>
            </thead>
            <tbody class="text-gray-700">
              <tr v-for="(r, ri) in plainRows" :key="ri">
                <td class="border px-2 py-1 text-gray-400">
                  {{ (page - 1) * pageSize + ri + 1 }}
                </td>
                <td
                  v-for="c in tableCols"
                  :key="c"
                  class="border px-2 py-1"
                  :style="plainHeat(c, r[columns.indexOf(c)])"
                >
                  {{ fmtCell(r[columns.indexOf(c)]) }}
                </td>
              </tr>
              <tr v-if="!tableCols.length">
                <td class="py-8 text-center text-gray-400">勾选上方「显示列」后预览</td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- 透视表工具条 -->
        <div
          v-if="variant === 'pivot'"
          class="flex flex-wrap items-center gap-3 rounded-lg border bg-white px-2 py-1 text-[11px] dark:border-gray-700 dark:bg-gray-900"
        >
          <el-checkbox v-model="showPct" size="small">显示占比</el-checkbox>
          <el-checkbox v-model="chartView" size="small">图表视图</el-checkbox>
        <el-checkbox v-model="heatOn" size="small">数值热力</el-checkbox>
          <span v-if="bucket.values.length > 1" class="text-gray-400">图表/排序：</span>
          <el-radio-group v-if="bucket.values.length > 1" v-model="activeValue" size="small">
            <el-radio-button v-for="(v, vi) in bucket.values" :key="v.field" :value="vi">
              {{ v.field }}
            </el-radio-button>
          </el-radio-group>
          <el-button class="ml-auto" size="small" text @click="exportCsv">导出 CSV</el-button>
          <el-button size="small" text @click="exportXls">导出 Excel</el-button>
        </div>

        <!-- 图表视图：CSS 条形 -->
        <div
          v-if="variant === 'pivot' && chartView"
          class="min-h-0 flex-1 overflow-auto rounded-lg border bg-white p-3 dark:border-gray-700 dark:bg-gray-900"
        >
          <div v-for="b in barRows" :key="b.key" class="mb-1.5">
            <div class="flex items-center justify-between text-[11px] text-gray-600 dark:text-gray-300">
              <span class="truncate">{{ b.key }}</span>
              <span class="ml-2 shrink-0 tabular-nums">{{ fmtNum(b.v) }}</span>
            </div>
            <div class="mt-0.5 h-2 w-full rounded bg-gray-100 dark:bg-gray-800">
              <div
                class="h-2 rounded bg-[#2563EB]"
                :style="{ width: `${Math.max(2, (b.v / barMax) * 100)}%` }"
              />
            </div>
          </div>
          <div v-if="!barRows.length" class="py-8 text-center text-[11px] text-gray-400">
            配置行维度与值后显示图表
          </div>
        </div>

        <div
          v-else-if="variant === 'pivot'"
          class="min-h-0 flex-1 overflow-auto rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
        >
          <table class="w-full border-collapse text-[11px]">
            <thead class="sticky top-0 bg-gray-50 text-gray-500">
              <!-- 有列维度：第一行按列维度分组（每组跨所有度量），第二行列出各度量 -->
              <tr v-if="result.colKeys.length">
                <th rowspan="2" class="border px-2 py-1 text-left font-normal">
                  {{ bucket.rows.join(' / ') || '全部' }}
                </th>
                <th
                  v-for="ck in result.colKeys"
                  :key="ck"
                  :colspan="metricCount"
                  class="border px-2 py-1 text-center font-normal"
                >
                  {{ ck }}
                </th>
                <th
                  v-if="showTotalCol"
                  :colspan="metricCount"
                  class="border px-2 py-1 text-center font-normal"
                >
                  合计
                </th>
              </tr>
              <tr v-if="result.colKeys.length">
                <template v-for="ck in result.colKeys" :key="ck">
                  <th
                    v-for="(v, vi) in pivotMetrics"
                    :key="ck + '-' + vi"
                    class="border px-2 py-1 text-right font-normal"
                  >
                    {{ colLabel(v.field) }} · {{ aggLabelOf(v.agg) }}
                  </th>
                </template>
                <template v-if="showTotalCol">
                  <th
                    v-for="(v, vi) in pivotMetrics"
                    :key="'total-' + vi"
                    class="border px-2 py-1 text-right font-normal"
                  >
                    {{ colLabel(v.field) }} · {{ aggLabelOf(v.agg) }}
                  </th>
                </template>
              </tr>
              <tr v-else>
                <th class="border px-2 py-1 text-left font-normal">
                  {{ bucket.rows.join(' / ') || '全部' }}
                </th>
                <th
                  v-for="(v, vi) in pivotMetrics"
                  :key="'metric-' + vi"
                  class="border px-2 py-1 text-right font-normal"
                >
                  {{ colLabel(v.field) }} · {{ aggLabelOf(v.agg) }}
                </th>
              </tr>
            </thead>
            <tbody class="text-gray-700">
              <tr v-for="rk in pagedKeys" :key="rk">
                <td class="border px-2 py-1">{{ rk }}</td>
                <template v-if="result.colKeys.length">
                  <template v-for="ck in result.colKeys" :key="ck">
                    <td
                      v-for="(v, vi) in pivotMetrics"
                      :key="ck + '-' + vi"
                      class="border px-2 py-1 text-right"
                      :style="heatStyle(result.cells[rk]?.[ck]?.[vi])"
                    >
                      {{ fmtNum(result.cells[rk]?.[ck]?.[vi] ?? 0) }}
                      <span v-if="showPct" class="ml-1 text-gray-400">
                        ({{ pctOf(result.cells[rk]?.[ck]?.[vi] ?? 0, vi) }})
                      </span>
                    </td>
                  </template>
                  <template v-if="showTotalCol">
                    <td
                      v-for="(v, vi) in pivotMetrics"
                      :key="'total-' + vi"
                      class="border px-2 py-1 text-right font-medium"
                      :style="heatStyle(result.rowTotals[rk]?.[vi])"
                    >
                      {{ fmtNum(result.rowTotals[rk]?.[vi] ?? 0) }}
                      <span v-if="showPct" class="ml-1 text-gray-400">
                        ({{ pctOf(result.rowTotals[rk]?.[vi] ?? 0, vi) }})
                      </span>
                    </td>
                  </template>
                </template>
                <template v-else>
                  <td
                    v-for="(v, vi) in pivotMetrics"
                    :key="'metric-' + vi"
                    class="border px-2 py-1 text-right font-medium"
                    :style="heatStyle(result.rowTotals[rk]?.[vi])"
                  >
                    {{ fmtNum(result.rowTotals[rk]?.[vi] ?? 0) }}
                    <span v-if="showPct" class="ml-1 text-gray-400">
                      ({{ pctOf(result.rowTotals[rk]?.[vi] ?? 0, vi) }})
                    </span>
                  </td>
                </template>
              </tr>
              <tr v-if="!result.rowKeys.length">
                <td :colspan="pivotColspan" class="py-8 text-center text-gray-400">
                  配置行/列/值后显示透视结果
                </td>
              </tr>
              <tr v-else class="bg-gray-50 font-medium">
                <td class="border px-2 py-1">合计</td>
                <template v-if="result.colKeys.length">
                  <template v-for="ck in result.colKeys" :key="ck">
                    <td
                      v-for="(v, vi) in pivotMetrics"
                      :key="ck + '-' + vi"
                      class="border px-2 py-1 text-right"
                    >
                      {{ fmtNum(result.colTotals[ck]?.[vi] ?? 0) }}
                    </td>
                  </template>
                  <template v-if="showTotalCol">
                    <td
                      v-for="(v, vi) in pivotMetrics"
                      :key="'total-' + vi"
                      class="border px-2 py-1 text-right"
                    >
                      {{ fmtNum(result.grandTotals[vi] ?? 0) }}
                    </td>
                  </template>
                </template>
                <template v-else>
                  <td
                    v-for="(v, vi) in pivotMetrics"
                    :key="'metric-' + vi"
                    class="border px-2 py-1 text-right"
                  >
                    {{ fmtNum(result.grandTotals[vi] ?? 0) }}
                  </td>
                </template>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- 分页条 -->
        <div class="flex items-center gap-2 rounded-lg border bg-white px-2 py-1 dark:border-gray-700 dark:bg-gray-900">
          <span class="text-[11px] text-gray-400">
            <template v-if="variant === 'pivot'">
              共 {{ result.rowKeys.length }} 行{{ filters.length ? '（已过滤）' : '' }}
            </template>
            <template v-else>共 {{ filteredRows.length }} 行{{ filters.length ? '（已过滤）' : '' }}</template>
          </span>
          <div class="ml-auto flex items-center gap-1.5">
            <el-select v-model="pageSize" size="small" style="width: 92px" @change="page = 1">
              <el-option :label="'每页 20'" :value="20" />
              <el-option :label="'每页 50'" :value="50" />
              <el-option :label="'每页 100'" :value="100" />
              <el-option :label="'每页 200'" :value="200" />
            </el-select>
            <el-button size="small" :disabled="page <= 1" @click="page--">上一页</el-button>
            <span class="text-[11px]">第 {{ page }} / {{ pageCount }} 页</span>
            <el-button size="small" :disabled="page >= pageCount" @click="page++">下一页</el-button>
          </div>
        </div>
      </div>
    </div>

    <!-- 发布到菜单 -->
    <el-dialog v-model="mountOpen" title="发布到左侧菜单" width="520px" append-to-body>
      <el-form label-width="90px" size="small">
        <el-form-item label="父级菜单">
          <el-select v-model="mountForm.pid" clearable filterable placeholder="顶级（不选则为一级菜单）" style="width: 100%">
            <el-option v-for="p in parents" :key="p.id" :label="p.label" :value="p.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="菜单名称">
          <el-input v-model="mountForm.title" placeholder="菜单显示名" />
        </el-form-item>
        <el-form-item label="图标">
          <el-input v-model="mountForm.icon" placeholder="lucide:table-2" />
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="mountForm.sort_order" :min="0" :max="999" size="small" />
        </el-form-item>
        <el-alert type="info" :closable="false" title="写入 sys_menu，路径 /custom/view/{id}，刷新页面后左侧出现；请先「保存」再发布" />
      </el-form>
      <template #footer>
        <el-button size="small" @click="mountOpen = false">取消</el-button>
        <el-button size="small" type="primary" :loading="mounting" @click="doMount">确定发布</el-button>
      </template>
    </el-dialog>
  </div>
</template>
