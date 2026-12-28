<script lang="ts" setup>
/**
 * Excel 风格表格 —— Univer（dream-num/univer，Apache-2.0）
 * 真正的电子表格引擎：公式栏、单元格编辑、区域选择、复制粘贴、
 * 列宽拖拽、冻结、右键菜单、撤销重做
 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, useAttrs } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { useAccess } from '@vben/access';
import { useAccessStore } from '@vben/stores';

import { bizApi } from '#/api/biz';
import AttachmentField from '#/components/attachment-field/index.vue';

export interface FieldDef {
  key: string;
  label: string;
  type?: 'date' | 'number' | 'select' | 'switch' | 'text' | 'textarea';
  optionsKey?: string;
  options?: string[];
  required?: boolean;
  showInTable?: boolean;
  showInForm?: boolean;
  width?: any;
  placeholder?: string;
  /** select 是否允许多选（单元格里可用「、」分隔多个值） */
  multiple?: boolean;
  defaultValue?: any;
}

const props = withDefaults(
  defineProps<{
    title: string;
    entity: string;
    prefix?: string;
    fields: FieldDef[];
    options?: Record<string, string[]>;
    keywordSearch?: boolean;
    filters?: FieldDef[];
    dateField?: string;
    /** 附件列（字段名），双击该列弹出附件上传框 */
    attachmentField?: string;
  /** 这些列改用「双击弹窗」编辑（Univer 原地追加编辑时模型不提交，改弹窗保证可靠保存） */
  longTextFields?: string[];
    permPage?: string;
    optionItems?: Record<string, Array<{ label: string; value: any }>>;
    /** 排序字段（第一个为主键，倒序；例如 ['category','found_date']） */
    sortKeys?: string[];
    /** 保存后自动重新排序（按后端返回顺序重排整表） */
    autoSort?: boolean;
    /** 已解决 / 已完成的记录整行标绿 */
    toneResolved?: boolean;
  }>(),
  {
    prefix: 'biz',
    options: () => ({}),
    keywordSearch: true,
    filters: () => [],
    permPage: '',
    optionItems: () => ({}),
    sortKeys: () => [],
    autoSort: false,
    toneResolved: false,
  },
);

const { hasAccessByCodes } = useAccess();
const canCreate = computed(() => !props.permPage || hasAccessByCodes([`${props.permPage}.create`]));
const canDelete = computed(() => !props.permPage || hasAccessByCodes([`${props.permPage}.delete`]));
const canUpdate = computed(() => !props.permPage || hasAccessByCodes([`${props.permPage}.update`]));

const host = ref<HTMLElement>();
/**
 * bindEvents 里注册的全局事件（document / window / Univer 容器）统一登记在这里，
 * 由 onBeforeUnmount 逐条撤销。之前这些监听从来没解绑过：离开表格页后，
 * 在别的页面点一下还可能触发这里的「删除选中行」「插入行」逻辑。
 */
const boundCleanups: Array<() => void> = [];
/** bindEvents 只绑定一次：initUniver 在某些情况下会重入，重复绑定会叠加事件 */
let eventsBound = false;
const rows = ref<any[]>([]);
const total = ref(0);
const loading = ref(false);
const libLoading = ref(true);
const libError = ref('');
const denied = ref(false);
const keyword = ref('');
const filterValues = reactive<Record<string, any>>({});
const dateRange = ref<[string, string] | null>(null);

/** 年份快捷筛选：选了年份就把日期区间设成该年 1/1 ~ 12/31 */
const yearQuick = ref<number | ''>('');
const yearChoices = computed(() => {
  const base = new Date().getFullYear();
  return Array.from(new Set([base + 1, base, base - 1, base - 2])).sort(
    (a, b) => b - a,
  );
});
function applyYear(v: number | '') {
  if (!v) {
    dateRange.value = null;
  } else {
    dateRange.value = [`${v}-01-01`, `${v}-12-31`];
  }
  search();
}
const hostHeight = ref(560);

const tableFields = computed(() =>
  props.fields.filter((f) => f.showInTable !== false),
);

// 附件列在表格里只是计数文本（📎1 文件1），不是数据库存储值。
// 该列只允许通过附件弹框的 saveAttach（传附件数组）保存；整行自动保存时必须跳过，
// 否则 String(record.attachments) 与显示文本永远不相等，会把计数文本写回 attachments。
function isAttachmentField(field: any) {
  return !!props.attachmentField && field?.key === props.attachmentField;
}

let univerAPI: any = null;

/* ---------------- 日期列：双击弹出原生日期控件 ---------------- */
const datePicker = reactive({
  visible: false,
  x: 0,
  y: 0,
  row: -1,
  col: -1,
  value: '' as any,
  guardUntil: 0,
  openedAt: 0,
});

/** 失焦关闭：刚打开时忽略（Univer 会抢焦点），避免一闪而过 */
function onPickerBlur() {
  if (Date.now() - datePicker.openedAt < 500) return;
  closeDatePicker();
}

function activeCellPos(): { row: number; col: number } | null {
  try {
    const sheet = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
    if (!sheet) return null;
    const range = sheet.getSelection?.()?.getActiveRange?.() ?? sheet.getActiveRange?.();
    const row = range?.getRow?.() ?? range?.row;
    const col = range?.getColumn?.() ?? range?.col;
    if (typeof row === 'number' && typeof col === 'number') return { row, col };
    return null;
  } catch {
    return null;
  }
}

/** 点击浮层外部就关闭 */
function closePickerOnOutside(ev: Event) {
  if (!datePicker.visible) return;
  const el = document.querySelector('.datePickerWrap');
  if (el && ev.target instanceof Node && el.contains(ev.target)) return;
  closeDatePicker();
}

function closePickerOnEsc(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && datePicker.visible) closeDatePicker();
}

function closeDatePicker() {
  datePicker.visible = false;
  datePicker.guardUntil = Date.now() + 500;
  try {
    (document.activeElement as HTMLElement | null)?.blur?.();
  } catch {
    /* ignore */
  }
}

/** 计算浮层位置：优先鼠标点，其次当前单元格，最后落到表格左上角；始终限制在可视区内 */
function resolvePickerPos(ev: MouseEvent): { x: number; y: number } {
  const W = 190;
  const H = 46;
  const maxX = Math.max(8, window.innerWidth - W - 8);
  const maxY = Math.max(8, window.innerHeight - H - 8);

  let x = Number(ev?.clientX);
  let y = Number(ev?.clientY);

  if (!Number.isFinite(x) || !Number.isFinite(y) || (x === 0 && y === 0)) {
    // 没有鼠标坐标（键盘/程序触发）：用当前单元格的位置
    let rect: any = null;
    try {
      const sheet = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
      const range = sheet?.getSelection?.()?.getActiveRange?.();
      rect = range?.getCellRect?.() ?? null;
    } catch {
      rect = null;
    }
    if (rect && Number.isFinite(rect.left) && Number.isFinite(rect.top)) {
      x = rect.left;
      y = rect.top + (rect.height || 0);
    } else {
      const hostEl = host.value as HTMLElement | null;
      const hr = hostEl?.getBoundingClientRect();
      x = (hr?.left ?? 80) + 80;
      y = (hr?.top ?? 120) + 60;
    }
  }

  return {
    x: Math.min(Math.max(8, x), maxX),
    y: Math.min(Math.max(8, y), maxY),
  };
}

/* ---------------- 附件（图片 / PDF） ---------------- */
const ltDialog = reactive({ visible: false, id: 0 as any, title: '', key: '', value: '', saving: false });
const attachDialog = reactive({
  visible: false,
  row: 0,
  id: null as null | number,
  title: '',
  list: [] as any[],
  saving: false,
});

function openAttach(rowIdx: number) {
  const idx = rowIdx - 1;
  const rec = rows.value[idx];
  if (!rec) return;
  attachDialog.row = rowIdx;
  attachDialog.id = rec.id;
  attachDialog.title = `${rec.work_date || ''} ${rec.project || ''}`.trim() || `第 ${rowIdx} 行`;
  let arr: any[] = [];
  const raw = (rec as any).attachments;
  if (Array.isArray(raw)) arr = [...raw];
  else if (typeof raw === 'string' && raw.trim().startsWith('[')) {
    try {
      arr = JSON.parse(raw);
    } catch {
      arr = [];
    }
  }
  attachDialog.list = arr;
  attachDialog.visible = true;
}

async function saveAttach() {
  if (!attachDialog.id) return;
  attachDialog.saving = true;
  try {
    await bizApi.update(props.prefix, props.entity, attachDialog.id, {
      attachments: attachDialog.list,
    });
    const idx = attachDialog.row - 1;
    if (rows.value[idx]) (rows.value[idx] as any).attachments = [...attachDialog.list];
    const sheet = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
    const col = (props.attachmentField ? tableFields.value.findIndex((f) => f.key === props.attachmentField) : -1) + 1;
    if (sheet && col > 0) {
      sheet.getRange?.(attachDialog.row, col, 1, 1)?.setValue?.(attachCountText(attachDialog.list));
    }
    attachDialog.visible = false;
    ElMessage.success('附件已保存');
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败');
  } finally {
    attachDialog.saving = false;
  }
}

function attachCountText(list: any[]) {
  if (!list?.length) return '';
  const img = list.filter((x) => x.type === 'image').length;
  const pdf = list.filter((x) => x.type === 'pdf').length;
  const doc = list.length - img - pdf;
  const parts = [];
  if (img) parts.push(`图${img}`);
  if (pdf) parts.push(`PDF${pdf}`);
  if (doc) parts.push(`文件${doc}`);
  return `📎${list.length} ${parts.join('·')}`;
}


function openLongText(pos: any) {
  const field = tableFields.value.find((f: any) => f.key === pos.key);
  if (!field) return false;
  const row = rows.value[pos.row];
  if (!row) return false;
  ltDialog.visible = true;
  ltDialog.id = row.id;
  ltDialog.key = field.key;
  ltDialog.title = field.label || field.key;
  ltDialog.value = String(row[field.key] ?? '');
  return true;
}

async function saveLongText() {
  if (!ltDialog.id) return;
  ltDialog.saving = true;
  try {
    await bizApi.update(props.entity.module, props.entity.name, ltDialog.id, {
      [ltDialog.key]: ltDialog.value,
    } as any);
    const record = rows.value.find((r: any) => String(r.id) === String(ltDialog.id));
    if (record) (record as any)[ltDialog.key] = ltDialog.value;
    lastSent.set(ltDialog.id, { ...(lastSent.get(ltDialog.id) || {}), [ltDialog.key]: ltDialog.value } as any);
    justSaved.set(Number(ltDialog.id), Date.now());
    dbg('longText saved id=' + ltDialog.id + ' ' + ltDialog.key + '=' + ltDialog.value.slice(-12));
    ElMessage.success('已保存');
    ltDialog.visible = false;
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e?.message || e));
  } finally {
    ltDialog.saving = false;
  }
}


const __attrs = useAttrs();
function longTextKeys(): string[] {
  // 内置：标题/详细说明这类长文本列，双击一律走弹窗（只 PUT 这一个字段，最可靠）
  const builtin = ['title', 'detail', 'content', 'description'];
  const raw2: any = (props as any).longTextFields ?? (__attrs as any).longTextFields;
  if (Array.isArray(raw2)) return [...builtin, ...raw2.map((x) => String(x))];
  if (typeof raw2 === 'string') return [...builtin, ...raw2.replace(/[\[\]'"\s]/g, '').split(',').filter(Boolean)];
  return builtin;
}

function tryOpenDatePicker(ev: MouseEvent) {
  if (Date.now() < datePicker.guardUntil) return;
  const pos = activeCellPos();
  if (!pos || pos.row < 1) return;
  // 第 0 列是隐藏的 ID 列，字段索引要减 1
  const fieldIdx = pos.col - 1;
  if (fieldIdx < 0) return;
  const field = tableFields.value[fieldIdx];
  if (longTextKeys().includes(String(field?.key || ''))) {
    return openLongText(pos);
  }
  if (props.attachmentField && field?.key === props.attachmentField) {
    openAttach(pos.row);
    return;
  }
  if (!field || field.type !== 'date') return;
  let cur = '';
  try {
    const sheet = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
    cur = String(sheet?.getRange?.(pos.row, pos.col, 1, 1)?.getValue?.() ?? '');
  } catch {
    cur = '';
  }
  datePicker.value = cur && /^\d{4}-\d{2}-\d{2}$/.test(cur) ? cur : '';
  datePicker.row = pos.row;
  datePicker.col = pos.col;
  const pos2 = resolvePickerPos(ev);
  datePicker.x = pos2.x;
  datePicker.y = pos2.y;
  datePicker.visible = true;
  datePicker.openedAt = Date.now();
  nextTick(() => {
    const el = document.querySelector('.datePickerWrap') as HTMLInputElement | null;
    if (!el) return;
    // 直接挂原生事件，避免模板表达式在编译后失效
    el.onchange = () => applyDate(el.value);
    el.oninput = () => {
      if (/^\d{4}-\d{2}-\d{2}$/.test(el.value)) applyDate(el.value);
    };
    try {
      el.focus();
      (el as any).showPicker?.();
    } catch {
      /* ignore */
    }
  });
}

function onPickerChange(ev: Event) {
  const el = ev.target as HTMLInputElement;
  applyDate(el?.value);
}

function applyDate(v: any) {
  const val = String(v || '').trim();
  const { row, col } = datePicker;
  closeDatePicker();
  if (!val || row < 0 || col < 0) return;
  try {
    const sheet = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
    sheet?.getRange?.(row, col, 1, 1)?.setValue?.(val);
  } catch (e) {
    console.warn('写入日期失败', e);
  }
}

let univer: any = null;
let univerBox: HTMLElement | null = null;
let currentSheetId = '';
let muting = false;
let suppressCreateUntil = 0;

/* ---------------- 初始化 Univer ---------------- */

async function initUniver() {
  // 同一个实例只有在「host 里已经有 Univer DOM」时才算可复用；
  // 否则说明上次卸载时容器已被销毁（切页面再回来），必须重建，不能直接 return。
  if (univerAPI && host.value?.querySelector('[class*="univer"]')) return;
  if (univerAPI && !host.value?.querySelector('[class*="univer"]')) {
    try {
      univer?.dispose?.();
    } catch {
      /* ignore */
    }
    univer = null;
    univerAPI = null;
  }
  if (host.value) host.value.innerHTML = '';
  // Univer 必须挂到一个「Vue 不认识的」子节点上：如果直接以 host 为容器，
  // Univer 会往 host 里插一堆 DOM，切页面时 Vue 卸载节点就会抛
  // NotFoundError: Failed to execute 'removeChild'，导致后续页面空白。
  const box = document.createElement('div');
  box.style.width = '100%';
  box.style.height = '100%';
  box.style.minHeight = '0';
  box.setAttribute('data-univer-box', '1');
  if (host.value) host.value.appendChild(box);
  univerBox = box;
  libLoading.value = true;
  libError.value = '';
  try {
    const [
      { createUniver, LocaleType, mergeLocales },
      { UniverSheetsCorePreset },
      { UniverSheetsDataValidationPlugin },
      { UniverSheetsDataValidationUIPlugin },
    ] = await Promise.all([
      import('@univerjs/presets'),
      import('@univerjs/preset-sheets-core'),
      import('@univerjs/sheets-data-validation'),
      import('@univerjs/sheets-data-validation-ui'),
      import('@univerjs/sheets-data-validation/facade'),
      import('@univerjs/preset-sheets-core/lib/index.css'),
    ]);
    let zhCN: any = {};
    try {
      const mod: any = await import('@univerjs/preset-sheets-core/locales/zh-CN');
      zhCN = mod.default || mod;
    } catch {
      /* 语言包缺失就用空对象 */
    }
    // 不引入 worker：vben 的 vite 配置里 worker.format 是 iife，Univer worker 需要 es 格式会构建失败
    const workerURL = '';

    const res = createUniver({
      locale: LocaleType.ZH_CN,
      locales: zhCN ? { zhCN: mergeLocales(zhCN) } : undefined,
      presets: [
        UniverSheetsCorePreset({
          container: (univerBox || host.value) as HTMLElement,
          workerURL,
        }),
        { plugins: [UniverSheetsDataValidationPlugin, UniverSheetsDataValidationUIPlugin] },
      ],
    });
    univerAPI = res.univerAPI;
    univer = res.univer;
    (window as any).__univerAPI = univerAPI;
    bindEvents();
  } catch (e: any) {
    libError.value = e?.message || String(e);
    ElMessage.error(`表格引擎加载失败：${libError.value}`);
  } finally {
    libLoading.value = false;
  }
}

let syncTimer: any = null;

/** 值变化后把整张表读回来，和内存数据比对，只提交有变化的字段 */

/** 检查表格里是否少了某些行（用户右键删行时不会触发值变更事件） */
let verifyTimer: any = null;
let lastIdRowCount = 0;
const filledAfter = new Set<string>();
const missingHits = new Map<number, number>();

/** 给新插入的行补当天日期：只看「上一行是数据行」或「这一行已经有内容」 */
function fillDateForNewRows(ws: any) {
  try {
    const fields = tableFields.value;
    const dateIdx = fields.findIndex((f) => f.type === 'date');
    if (dateIdx < 0) return;
    const maxRows = Number(ws.getMaxRows?.() || 0);
    const rowCount = Math.min(Math.max(rows.value.length + 40, 5), Math.max(maxRows - 1, 1));
    const ids: any[][] = ws.getRange(1, 0, rowCount, 1).getValues() || [];
    const dates: any[][] = ws.getRange(1, dateIdx + 1, rowCount, 1).getValues() || [];
    const t = new Date();
    const today = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`;
    // 和已有行一致的基础样式（垂直居中、不换行、12 号字）
    const bodyStyle = { vt: 2, tb: 1, fs: 12, bg: null, ht: null, cl: null, bl: null };
    for (let i = 0; i < ids.length; i += 1) {
      const id = ids[i]?.[0];
      if (id !== '' && id !== null && id !== undefined) continue; // 已有记录，跳过
      const prevId = i > 0 ? ids[i - 1]?.[0] : '';
      const prevIsData = prevId !== '' && prevId !== null && prevId !== undefined;
      if (!prevIsData && i !== 0) continue;
      // 每一条记录后面只补一次，避免「删掉的新行又被自动补回来」
      const key = String(prevId);
      if (filledAfter.has(key)) continue;

      if (String(dates[i]?.[0] ?? '').trim() === '') {
        ws.getRange(i + 1, dateIdx + 1, 1, 1).setValue({ v: today, s: bodyStyle });
      }
      fields.forEach((f, fi) => {
        if (f.type === 'date') return;
        if (f.defaultValue === undefined || f.defaultValue === '') return;
        const col = fi + 1;
        try {
          const cur = ws.getRange(i + 1, col, 1, 1).getValue?.();
          if (cur === '' || cur === null || cur === undefined) {
            ws.getRange(i + 1, col, 1, 1).setValue({ v: String(f.defaultValue), s: bodyStyle });
          }
        } catch {
          /* ignore */
        }
      });
      filledAfter.add(key);
    }
  } catch {
    /* ignore */
  }
}


/** 核对行：检测「插入」补日期，检测「删除」删记录（连续命中两次才删） */
async function verifyRows(force = false) {
  if (!univerAPI || muting) return;
  try {
    const ws = univerAPI.getActiveWorkbook?.()?.getActiveSheet?.();
    if (!ws) return;
    const known = rows.value.filter((r: any) => r?.id).map((r: any) => Number(r.id));
    if (!known.length) return;
    const maxRows = Number(ws.getMaxRows?.() || 0);
    const want = Math.min(Math.max(rows.value.length + 40, 5), Math.max(maxRows - 1, 1));
    const raw: any[] = (ws.getRange(1, 0, want, 1).getValues() || []).map((r: any[]) => r[0]);
    const ids = raw
      .filter((v) => v !== '' && v !== null && v !== undefined)
      .map((v) => Number(v));
    if (!ids.length) return;
    const present = new Set(ids);

    // —— 插入检测：每次核对都补齐新行的日期 ——
    try {
      // AUTOFILL_REMOVED：不再自动给空行补值（否则删掉的行会自己回来）
    } catch {
      /* ignore */
    }

    // —— 删除检测（连续两次命中才执行，避免渲染抖动误删）——
    // AUTOCREATE_DISABLED：删除只走右键菜单的精确路径，这里不再推断
    const missing: number[] = [];
    void present;
    if (!missing.length) {
      missingHits.clear();
      return;
    }
    // 安全阀：缺失比例过高 / 缺失过多，几乎肯定是表格没渲染完，绝不自动删
    if (ids.length === 0 || (missing.length > 3 && missing.length / known.length > 0.6)) {
      missingHits.clear();
      console.warn('[grid] 行数对不上，疑似渲染异常，已跳过自动删除', {
        missing: missing.length,
        known: known.length,
        present: ids.length,
      });
      return;
    }
    for (const id of missing) missingHits.set(id, (missingHits.get(id) || 0) + 1);
    const confirmed = force ? missing : missing.filter((id) => (missingHits.get(id) || 0) >= 2);
    if (!confirmed.length) return;

    const delSet = new Set(confirmed);
    missingHits.clear();
    muting = true;
    try {
      // 先在本地移除，避免整表重载把用户没保存的新行冲掉
      rows.value = rows.value.filter((r: any) => !delSet.has(Number(r.id)));
      for (const id of confirmed) {
        try {
          await bizApi.remove(props.prefix, props.entity, id);
        } catch (e: any) {
          ElMessage.error(e?.response?.data?.message || '删除失败');
        }
      }
      total.value = Math.max(0, total.value - confirmed.length);
      ElMessage.success(`已删除 ${confirmed.length} 行`);
    } finally {
      muting = false;
    }
  } catch {
    /* ignore */
  }
}

(window as any).__verifyRows = (f = true) => verifyRows(f);

function scheduleVerify() {
  clearTimeout(verifyTimer);
  verifyTimer = setTimeout(() => verifyRows(), 600);
}

/** Ctrl+S 立即把表格里的改动全量落库（兜底：某些场景 EditEnded 不触发） */
function onCtrlS(ev: KeyboardEvent) {
  if ((ev.ctrlKey || ev.metaKey) && (ev.key === 's' || ev.key === 'S')) {
    ev.preventDefault();
    void flushDirtyCells();
  }
}

function scheduleSync() {
  // 不再因 muting 丢弃本次变更（重绘期间也要把 dirty 标记和定时器排上）
  dirtyPending = true;
  markSave('dirty');
  clearTimeout(syncTimer);
  syncTimer = setTimeout(syncFromSheet, 150);
}

/** 当前选区所在列区间（0 基，含隐藏 ID 列）：用于判断「是不是用户真的清空了这一格」 */
let editCols: [number, number] | null = null;
function currentEditCols(): [number, number] | null {
  try {
    const r: any = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.()?.getSelection?.()?.getActiveRange?.();
    if (!r) return null;
    const s = r.startColumn ?? r.startCol;
    const e = r.endColumn ?? r.endCol;
    if (typeof s !== 'number' || typeof e !== 'number') return null;
    return [Math.min(s, e), Math.max(s, e)];
  } catch {
    return null;
  }
}

/**
 * 单元格取值归一化：
 * 1. 统一换行符（\r\n / \r → \n），避免存进去的文本在老浏览器/接口里含控制字符
 * 2. 去掉首尾空白（含 \u3000 全角空格、\n\t），但保留中间的空格与换行
 * 3. 数字列：空 → null，无法解析 → null（不再产生 NaN，NaN 会让接口 422/500）
 * 这样「内容里有空格或换行」不会再导致保存失败。
 */
const INVALID_CELL = Symbol('invalid-cell');

function normalizeCellValue(raw: any, type?: string): any {
  if (raw === undefined || raw === null) return null;
  if (type === 'number') {
    if (String(raw).trim() === '') return null;
    // 允许「1 2」「1,000」「1 000」这类带空格/千分位的输入
    const cleaned = String(raw).replace(/[\s\u3000]/g, '').replace(/,/g, '');
    const n = Number(cleaned);
    // 解析不出来时返回 INVALID_CELL：调用方跳过该字段，
    // 绝不能写 null —— 否则会把库里原本的值清空（用户看到的就是「没存上」）
    return Number.isFinite(n) ? n : INVALID_CELL;
  }
  const s = String(raw).replace(/\r\n?/g, '\n');
  const trimmed = s.replace(/^[\s\u3000]+|[\s\u3000]+$/g, '');
  return trimmed;
}

/**
 * 兜底落库：只把「表格里有值且和内存不一致」的单元格 PUT 上去。
 * 不删行、不建档、不弹提示、不 reload —— 纯粹防止某些编辑（例如数据验证下拉、
 * 输入法直接提交）没有触发 SheetValueChanged 而丢改动。
 */
/** 收集「表格里有值、内存里还没有」的改动（纯读，不改状态） */
function collectDirtyChanges(): Array<{ id: number; body: Record<string, any> }> {
  const out: Array<{ id: number; body: Record<string, any> }> = [];
  if (!univerAPI) return out;
  const fields = tableFields.value;
  let values: any[][] = [];
  try {
    const wb = univerAPI.getActiveWorkbook?.();
    const ws = wb?.getActiveSheet?.();
    if (!ws) return out;
    const maxRows2 = Number(ws.getMaxRows?.() || 100000);
    const wantRows = Math.min(rows.value.length + 2, Math.max(maxRows2, 1));
    const maxCols2 = Number(ws.getMaxColumns?.() || 1000);
    const wantCols = Math.min(fields.length + 1, Math.max(maxCols2, 1));
    values = ws.getRange(0, 0, wantRows, wantCols).getValues() || [];
  } catch {
    return out;
  }
  const ed = openEditorValue();
  const byId = new Map<number, any>();
  rows.value.forEach((r: any) => {
    if (r?.id) byId.set(Number(r.id), r);
  });
  for (let i = 1; i < values.length; i += 1) {
    const line = values[i] || [];
    const idRaw = line[0];
    const id = idRaw === '' || idRaw === null || idRaw === undefined ? null : Number(idRaw);
    const record = id ? byId.get(id) : null;
    if (!record) continue;
    // 刚被 saveRowNow 写过的行：跳过，避免旧模型值把库改回去
    {
      const ts2 = justSaved.get(Number(record.id));
      if (ts2 && Date.now() - ts2 < 2500) continue;
    }
    const body: Record<string, any> = {};
    fields.forEach((f: any, c: number) => {
      if (f.readonly || isAttachmentField(f)) return;
      let rawCell = line[c + 1];
      if (ed && ed.row === i && ed.col === c + 1) rawCell = ed.value;
      const v = normalizeCellValue(rawCell, f.type);
      if (v === INVALID_CELL) return;
      const old = record[f.key] === null || record[f.key] === undefined ? '' : String(record[f.key]);
      const nv = v === null ? '' : String(v);
      if (nv === '' || old === nv) return;
      body[f.key] = v;
    });
    if (Object.keys(body).length) out.push({ id: Number(record.id), body });
  }
  return out;
}

async function flushDirtyCells() {
  if (editingOpen) return;
  // 不再被 muting 挡住：重绘期间用户可能刚改完并已失焦，挡住就会出现「显示已保存但没落库」
  if (!univerAPI) return;
  const fields = tableFields.value;
  let values: any[][] = [];
  try {
    const wb = univerAPI.getActiveWorkbook?.();
    const ws = wb?.getActiveSheet?.();
    if (!ws) return;
    const maxRows2 = Number(ws.getMaxRows?.() || 100000);
    const wantRows = Math.min(rows.value.length + 2, Math.max(maxRows2, 1));
    const maxCols2 = Number(ws.getMaxColumns?.() || 1000);
    const wantCols = Math.min(fields.length + 1, Math.max(maxCols2, 1));
    values = ws.getRange(0, 0, wantRows, wantCols).getValues() || [];
  } catch {
    return;
  }
  const ed = openEditorValue();
  const byId = new Map<number, any>();
  rows.value.forEach((r: any) => {
    if (r?.id) byId.set(Number(r.id), r);
  });
  for (let i = 1; i < values.length; i += 1) {
    const line = values[i] || [];
    const idRaw = line[0];
    const id = idRaw === '' || idRaw === null || idRaw === undefined ? null : Number(idRaw);
    const record = id ? byId.get(id) : null;
    if (!record) continue;
    // 刚被 saveRowNow 写过的行：跳过，避免旧模型值把库改回去
    {
      const ts2 = justSaved.get(Number(record.id));
      if (ts2 && Date.now() - ts2 < 2500) continue;
    }
    // 这一行刚被 saveRowNow 写过：模型可能还没刷新，别把旧值当改动写回库
    const ts = justSaved.get(Number(record.id));
    if (ts && Date.now() - ts < 2500) continue;
    const body: Record<string, any> = {};
    const changed: Array<{ key: string; prev: any }> = [];
    fields.forEach((f: any, c: number) => {
      if (f.readonly || isAttachmentField(f)) return;
      let rawCell = line[c + 1];
      if (ed && ed.row === i && ed.col === c + 1) rawCell = ed.value;
      const v = normalizeCellValue(rawCell, f.type);
      if (v === INVALID_CELL) return;
      const base = lastSent.get(Number(record.id)) || record;
      const old = base[f.key] === null || base[f.key] === undefined ? '' : String(base[f.key]);
      const nv = v === null ? '' : String(v);
      // 只处理「表格填了值」的情况；表格为空一律当成渲染/清空残留，不动数据库
      if (nv === '' || old === nv) return;
      body[f.key] = v;
      changed.push({ key: f.key, prev: record[f.key] });
    });
    if (Object.keys(body).length) {
      pendingSaves += 1;
      try {
        markSave('saving');
        await bizApi.update(props.prefix, props.entity, record.id, body);
        console.info('[grid] flush PUT ok', record.id);
        dbg('flush ok id=' + record.id + ' keys=' + Object.keys(body).join(','));
        changed.forEach((c) => {
          record[c.key] = body[c.key];
        });
        markSave('saved');
        dirtyPending = false;
      } catch (e) {
        // 失败不回写内存，下一轮仍会重试；状态标红让调用方知道没成功
        markSave('error');
        console.warn('[grid] 兜底保存失败', e);
      }
    }
  }
}

/**
 * 立即保存一行（不比对内容，只要表格里有值就写）。
 * 触发时机：单元格编辑结束（回车 / 失焦 / 点别处）。
 * - 非空值一律 PUT（不再和内存比，避免"内存已含新值→判定无变化→不落库"）
 * - 空值只在「用户正在编辑这一列」时才写空，避免表格渲染空档误清库
 */

/**
 * 若编辑器还开着（回车没被 Univer 消费掉的情形），把编辑器里的文字读出来。
 * 返回 { row, col, value }：row/col 是当前活动单元格（绝对行列）。
 */
function openEditorValue(): { row: number; col: number; value: string } | null {
  try {
    const root = document.querySelector('.univer-container') || document.body;
    const el = root.querySelector(
      'input[class*="editor"], textarea[class*="editor"], [class*="editor-container"] input, [class*="editor-container"] textarea',
    ) as HTMLInputElement | HTMLTextAreaElement | null;
    if (!el || typeof el.value !== 'string') return null;
    const ar: any = univerAPI
      ?.getActiveWorkbook?.()
      ?.getActiveSheet?.()
      ?.getSelection?.()
      ?.getActiveRange?.();
    const row = Number(ar?.getRow?.());
    const col = Number(ar?.getColumn?.());
    if (!Number.isFinite(row) || !Number.isFinite(col)) return null;
    return { row, col, value: el.value };
  } catch {
    return null;
  }
}

/**
 * 直接监听编辑器的 DOM 输入事件，把「正在输入的文字」记进 typedCells。
 * 不依赖 Univer 的 SheetValueChanged 参数结构（不同版本参数形状不一致，容易取不到值）。
 */
function onEditorBlurCapture() {
  try {
    const root = document.querySelector('.univer-container') || document.body;
    const el = root.querySelector(
      'input[class*="editor"], textarea[class*="editor"], [class*="editor-container"] input, [class*="editor-container"] textarea',
    ) as any;
    const pos = activeCellPos();
    dbg('blur r=' + (pos?.row ?? '?') + ' c=' + (pos?.col ?? '?') + ' v=' + String(el?.value ?? '-').slice(0, 20));
  } catch {
    /* ignore */
  }
}

function onEditorInputCapture() {
  try {
    const root = document.querySelector('.univer-container') || document.body;
    const el = root.querySelector(
      'input[class*="editor"], textarea[class*="editor"], [class*="editor-container"] input, [class*="editor-container"] textarea',
    ) as HTMLInputElement | HTMLTextAreaElement | null;
    if (!el || typeof el.value !== 'string') return;
    const ar: any = univerAPI
      ?.getActiveWorkbook?.()
      ?.getActiveSheet?.()
      ?.getSelection?.()
      ?.getActiveRange?.();
    const rr = Number(ar?.getRow?.());
    const cc = Number(ar?.getColumn?.());
    if (!Number.isFinite(rr) || !Number.isFinite(cc)) return;
    if (!typedCells.has(rr)) typedCells.set(rr, new Map());
    typedCells.get(rr)!.set(cc, el.value);
    dbg('input r=' + rr + ' c=' + cc + ' v=' + el.value.slice(0, 20) + ' tag=' + el.tagName);
  } catch {
    /* 忽略 */
  }
}

async function saveRowNow(rowIdx: number, editRange: [number, number] | null, attempt = 0) {
  if (!univerAPI) return;
  let ws: any = null;
  try {
    ws = univerAPI.getActiveWorkbook?.()?.getActiveSheet?.();
  } catch {
    return;
  }
  if (!ws) return;
  const readLine = () => {
    try {
      return (
        ws.getRange(rowIdx, 0, 1, tableFields.value.length + 1).getValues()?.[0] ||
        []
      );
    } catch {
      return [];
    }
  };
  let line: any[] = readLine();
  if (!line.length) return;
  // 编辑器还开着 → 用编辑器里的文字覆盖（回车被吞时模型里还是旧值）
  const ed = openEditorValue();
  if (ed && ed.row === rowIdx && ed.col >= 0 && ed.col < line.length) {
    line[ed.col] = ed.value;
  }
  // 用事件里记下的新值覆盖（比 getValues 更权威，解决"回车后读到的还是旧值"）
  const typed = typedCells.get(rowIdx);
  if (typed) {
    typed.forEach((v, c) => {
      if (c >= 0 && c < line.length) line[c] = v;
    });
  }
  // 编辑态刚结束时，Univer 可能还没把编辑器里的文字写回单元格，
  // 此时直接读会读到空串 → 整行缺字段 → 库里那列永远不改。
  // 策略：若「正在编辑的那一列」读出来是空、而内存里这一列有值，先等一会儿重读（最多两次）。
  if (editRange && attempt < 2) {
    const cIdx = Math.max(
      0,
      Math.min(tableFields.value.length - 1, editRange[0] - 1),
    );
    const watched: any = tableFields.value[cIdx];
    const cellVal = line[cIdx + 1];
    const isEmpty =
      cellVal === '' || cellVal === null || cellVal === undefined;
    const rec: any = rows.value.find(
      (r: any) => Number(r.id) === Number(line[0]),
    );
    if (isEmpty && watched && rec && rec[watched.key] != null && rec[watched.key] !== '') {
      await new Promise((r) => setTimeout(r, 250));
      return saveRowNow(rowIdx, editRange, attempt + 1);
    }
  }
  const idRaw = line[0];
  const id = idRaw === '' || idRaw === null || idRaw === undefined ? null : Number(idRaw);
  dbg('saveRowNow row=' + rowIdx + ' id=' + (id ?? 'null'));
  if (!id) {
    console.warn('[grid] saveRowNow: 该行没有 ID，跳过', rowIdx);
    return;
  }
  const record = rows.value.find((r: any) => Number(r.id) === id);
  if (!record) {
    console.warn('[grid] saveRowNow: rows 里找不到 id=', id);
    return;
  }
  const body: Record<string, any> = {};
  const missing: string[] = [];
  tableFields.value.forEach((f: any, c: number) => {
    if (f.readonly || isAttachmentField(f)) return;
    const v = normalizeCellValue(line[c + 1], f.type);
    if (v === INVALID_CELL) return;
    const inEdit = !!editRange && c + 1 >= editRange[0] && c + 1 <= editRange[1];
    if (v === null || v === '') {
      if (inEdit) {
        body[f.key] = f.type === 'number' ? null : '';
        return;
      }
      // 表格这一格读不到值，但内存里本来就有：把原值带上，
      // 保证每次 PUT 都是「整行」，不会因为少一个字段让这列永远不更新。
      const old: any = (record as any)?.[f.key];
      if (old != null && old !== '') {
        body[f.key] = f.type === 'number' ? Number(old) : String(old);
      } else {
        missing.push(f.key);
      }
      return;
    }
    body[f.key] = v;
  });
  if (missing.length) {
    console.warn('[grid] saveRowNow: 这些列读不到值（按空处理）', id, missing);
  }
  if (!Object.keys(body).length) {
    console.info('[grid] saveRowNow: 没有可写字段', id);
    return;
  }
  pendingSaves += 1;
  markSave('saving');
  try {
    await bizApi.update(props.prefix, props.entity, id, body);
    Object.assign(record, body);
    markLastSent(id, body);
    markSave('saved');
    dirtyPending = false;
    typedCells.delete(rowIdx);
    justSaved.set(id, Date.now());
    // 把「已保存的值」写回单元格模型：Univer 有时没把编辑器内容提交进模型，
    // 模型里仍是旧值，紧接着 syncFromSheet 会把旧值当成"改动"再 PUT 一次，把库改回去。
    try {
      tableFields.value.forEach((f: any, c: number) => {
        if (f.readonly) return;
        if (!(f.key in body)) return;
        const want = body[f.key];
        if (want === null || want === undefined) return;
        const cur = ws.getRange(rowIdx, c + 1, 1, 1)?.getValue?.();
        if (String(cur ?? '') !== String(want)) {
          ws.getRange(rowIdx, c + 1, 1, 1).setValue({ v: want });
        }
      });
    } catch {
      /* 写回失败不影响已完成的保存 */
    }
    console.info('[grid] saveRowNow ok', id, body);
    dbg('ok id=' + id + ' title=' + String((body as any).title ?? '').slice(-12) + ' keys=' + Object.keys(body).join(','));
  } catch (e: any) {
    markSave('error');
    console.error('[grid] saveRowNow failed', id, body, e);
    dbg('FAIL id=' + id);
    ElMessage.error(e?.response?.data?.message || `保存失败（行 ${id}）`);
  } finally {
    pendingSaves = Math.max(0, pendingSaves - 1);
  }
}

async function syncFromSheet() {
  try {
    await syncFromSheetInner();
  } finally {
    if (saveState.value === 'dirty' || saveState.value === 'saving') {
      markSave(pendingSaves > 0 ? 'saving' : 'saved');
    }
    dirtyPending = false;
  }
}

async function syncFromSheetInner() {
  if (!univerAPI) return;
  if (muting) {
    // 正在重绘/回写单元格，稍后重试，避免这次编辑被丢掉
    window.setTimeout(() => { syncFromSheet(); }, 300);
    return;
  }
  dirtyPending = false;
  console.info('[grid] syncFromSheet start');
  const fields = tableFields.value;
  let values: any[][] = [];
  let wsRef: any = null;
  try {
    const wb = univerAPI.getActiveWorkbook?.();
    const ws = wb?.getActiveSheet?.();
    if (!ws) return;
    wsRef = ws;
    // 多读几行，便于发现「被删掉的行」
    const maxRows2 = Number(ws.getMaxRows?.() || 100000);
    const wantRows = Math.min(rows.value.length + 40, Math.max(maxRows2, 1));
    const maxCols2 = Number(ws.getMaxColumns?.() || 1000);
    const wantCols = Math.min(fields.length + 1, Math.max(maxCols2, 1));
    values = ws.getRange(0, 0, wantRows, wantCols).getValues() || [];
  } catch (e) {
    console.warn('读取表格数据失败', e);
    return;
  }

  const byId = new Map<number, any>();
  rows.value.forEach((r: any) => {
    if (r?.id) byId.set(Number(r.id), r);
  });

  // AUTO_CREATE：右键插入的新行，内容够了就自动建档
  const pendingCreate: Array<{ row: number; body: Record<string, any> }> = [];
  const seen = new Set<number>();
  const deletions: number[] = [];
  // 记录本次保存是否有真实改动，用于 autoSort 后重排
  const changedAny: Record<string, any> = {};
  let createdAny = 0;

  for (let i = 1; i < values.length; i += 1) {
    const line = values[i] || [];
    const idRaw = line[0];
    const id = idRaw === '' || idRaw === null || idRaw === undefined ? null : Number(idRaw);
    const record = id ? byId.get(id) : null;

    if (!id) {
      // 顶部「+ 新增一行」产生的行：把输入同步回内存，供「保存新增」使用
      const localNew = rows.value[i];
      if (localNew && localNew.__new) {
        fields.forEach((f, c) => {
          if (isAttachmentField(f)) return;
          const raw = line[c + 1];
          const val = raw === undefined || raw === null ? '' : String(raw);
          if (f.type === 'number') localNew[f.key] = val === '' ? null : Number(val);
          else localNew[f.key] = val;
        });
        continue;
      }
      const body: Record<string, any> = {};
      let filled = 0;
      fields.forEach((f, c) => {
        const raw = line[c + 1];
        const norm = normalizeCellValue(raw, f.type);
        if (norm === null || norm === '') return;
        body[f.key] = norm;
        filled += 1;
      });
      const requiredOk = (props.fields as any[])
        .filter((f) => f.required)
        .every((f) => body[f.key] !== undefined && body[f.key] !== '');
      if (Date.now() < suppressCreateUntil) continue;
      // AUTOCREATE_DISABLED：插入行由右键菜单精确建档，这里不再自动创建
      void requiredOk;
      void filled;
      void pendingCreate;
      continue;
    }

    if (id && record) {
      if (seen.has(id)) continue;
      seen.add(id);
      if (!canUpdate.value) continue;
      const body: Record<string, any> = {};
      const changed: Array<{ key: string; prev: any }> = [];
      const skipped: string[] = [];
      fields.forEach((f, c) => {
        if (isAttachmentField(f)) return;
        const raw = line[c + 1];
        const v = normalizeCellValue(raw, f.type);
        if (v === INVALID_CELL) {
          // 数字列里填了非数字（如 "abc"）：保留库里原值，只提示，不落库
          skipped.push(`${String((f as any).label || f.key)} 只能填数字`);
          return;
        }
        const old = record[f.key] === null || record[f.key] === undefined ? '' : String(record[f.key]);
        const nv = v === null ? '' : String(v);
        if (old !== nv) {
          // 必填字段为空：只有「用户确实清空了这一列」才提示；
          // 其它情况（表格没渲染全 / 上一次渲染残留 / 内存与表格不同步）一律静默忽略，
          // 避免「改别的格子却报必填不能为空」这种误报。
          if ((f as any).required && String(nv).trim() === '') {
            const touched = !!editCols && c + 1 >= editCols[0] && c + 1 <= editCols[1];
            if (touched) {
              skipped.push(`${String((f as any).label || f.key)} 不能为空`);
            } else {
              // 自动把内存里的真实值写回表格，修掉「表格空白但库里有值」的错位
              try {
                muting = true;
                wsRef?.getRange?.(i, c + 1, 1, 1)?.setValue?.({ v: record[f.key] ?? '' });
              } catch {
                /* ignore */
              } finally {
                muting = false;
              }
            }
            return;
          }
          body[f.key] = v;
          changed.push({ key: f.key, prev: record[f.key] });
        }
      });
      if (skipped.length) {
        ElMessage.warning(`已忽略：${skipped.join('、')}`);
      }
      if (props.entity === 'daily' && body.rest_type !== undefined) {
        const auto = REST_HOURS[String(body.rest_type || '').trim()];
        if (auto !== undefined && Number(record.rest_hours ?? 0) !== auto) {
          body.rest_hours = auto;
          changed.push({ key: 'rest_hours', prev: record.rest_hours });
        }
      }
      if (Object.keys(body).length) {
        pendingSaves += 1;
        try {
          markSave('saving');
          console.info('[grid] PUT', props.entity, record.id, body);
          await bizApi.update(props.prefix, props.entity, record.id, body);
          console.info('[grid] PUT ok', record.id);
          // 只有服务端确认成功才把新值写回内存（否则下次比较会误判为"已保存"）
          changed.forEach((c) => {
            record[c.key] = body[c.key];
          });
          markLastSent(Number(record.id), body);
          markSave('saved');
          changedAny[String(record.id)] = body;
        } catch (e: any) {
          markSave('error');
          ElMessage.error(e?.response?.data?.message || '保存失败');
        } finally {
          pendingSaves = Math.max(0, pendingSaves - 1);
        }
      }
    }
  }

  // 插入行自动建档：调接口 + 回填 ID，不重载整表
  if (pendingCreate.length) {
    muting = true;
    try {
      const ws2 = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
      let created = 0;
      for (const item of pendingCreate) {
        try {
          const res: any = await bizApi.create(props.prefix, props.entity, item.body);
          if (res?.id && ws2) {
            ws2.getRange(item.row, 0, 1, 1).setValue(res.id);
            rows.value = [
              { id: res.id, ...item.body } as any,
              ...rows.value,
            ];
          }
          created += 1;
        } catch (e: any) {
          ElMessage.error(e?.response?.data?.message || '新增失败');
        }
      }
      if (created) {
        total.value += created;
        createdAny += created;
        ElMessage.success('已自动新增 ' + created + ' 行');
      }
    } finally {
      setTimeout(() => {
        muting = false;
      }, 200);
    }
  }

  // 删除检测统一交给 verifyRows（这里不再整表重载，避免把删掉的行又刷回来）

  // 台账类：保存后按后端排序规则重排（待处理/日期较远的在前，已解决的沉底）
  // 注意：重排会整表重渲染，如果用户此刻正在编辑其它单元格，那次编辑会被覆盖掉。
  // 所以这里延迟更久，并且发现仍在编辑中就一直往后推，直到用户离开编辑态。
  if (props.autoSort && (Object.keys(changedAny).length || createdAny)) {
    clearTimeout(sortTimer);
    const trySort = (delay: number) => {
      sortTimer = setTimeout(() => {
        const editing = !!document.querySelector(
          '.univer-editor-container input, .univer-editor-container textarea',
        );
        // 还有未同步的编辑 / 用户仍在编辑：推迟，避免整表重渲染吃掉这次修改
        if (editing || syncTimer) {
          trySort(600);
          return;
        }
        sortTimer = null;
        load();
      }, delay);
    };
    trySort(1200);
  }

  // 收尾：无论这次有没有真正写库，状态都要收敛，别让界面一直停在「待保存…」
  if (saveState.value === 'dirty' || saveState.value === 'saving') {
    markSave(pendingSaves > 0 ? 'saving' : 'saved');
  }
}

let sortTimer: any = null;
/** 容器内事件延迟绑定用的定时器（卸载时要清掉，否则 800ms 后仍会往已卸载的节点上绑事件） */
let hostBindTimer: any = null;

/* 容器（Univer host）上的监听：用具名函数，卸载时可精确移除 */
function onHostDblClick(ev: Event) {
  tryOpenDatePicker(ev as MouseEvent);
}
function onHostClick() {
  scheduleVerify();
}
function onHostKeyup() {
  scheduleVerify();
}
function onHostContextMenu() {
  setTimeout(() => scheduleVerify(), 2500);
}


let restyleTimer: any = null;
let restyling = false;

/** 新行补齐格式：只补行高/日期，加防重入，避免 setValue → 事件 → setValue 死循环 */
function scheduleRestyle() {
  clearTimeout(restyleTimer);
  restyleTimer = setTimeout(() => {
    if (editingOpen) {
      // 编辑结束后会再触发一次，这里直接放弃本次
      scheduleRestyle();
      return;
    }
    if (restyling || muting) return;
    restyling = true;
    muting = true;
    try {
      // AUTOFILL_REMOVED：插入行由右键菜单精确建档，这里不做任何补值
    } catch {
      /* ignore */
    } finally {
      setTimeout(() => {
        muting = false;
        restyling = false;
      }, 200);
    }
  }, 700);
}

/** 右键菜单点了「删除…」后立即核对一次（不等轮询） */
function forceDeleteCheck() {
  setTimeout(() => verifyRows(true), 400);
  setTimeout(() => verifyRows(true), 1200);
}

/* ---------- 右键菜单：精确处理插入 / 删除（不靠轮询猜测） ---------- */
function selRange() {
  try {
    const sheet = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
    const range = sheet?.getSelection?.()?.getActiveRange?.();
    if (!range) return null;
    return { sheet, startRow: range.getRow(), endRow: range.getLastRow() };
  } catch {
    return null;
  }
}

function selIds(): number[] {
  const r = selRange();
  if (!r) return [];
  const ids: number[] = [];
  for (let i = r.startRow; i <= r.endRow; i += 1) {
    try {
      const n = Number(r.sheet.getRange(i, 0, 1, 1).getValue?.());
      if (n) ids.push(n);
    } catch {
      /* ignore */
    }
  }
  return ids;
}

/** 右键删除：提前记住要删的 ID，删除后直接删库并重载（刷新不会回来） */
async function deleteByIds(ids: number[]) {
  if (!ids.length || !canDelete.value) return;
  muting = true;
  try {
    for (const id of ids) {
      try {
        await bizApi.remove(props.prefix, props.entity, id);
      } catch (e: any) {
        ElMessage.error(e?.response?.data?.message || '删除失败');
      }
    }
    ElMessage.success(`已删除 ${ids.length} 行`);
  } finally {
    setTimeout(() => {
      muting = false;
    }, 300);
  }
  await load();
}

/** 右键插入：给新行补日期+默认值，并立刻建档（刷新不丢） */
async function createInsertedRow(rowIndex: number) {
  if (!canCreate.value) return;
  await new Promise((r) => setTimeout(r, 260));
  const sheet = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
  if (!sheet) return;
  let curId: any = '';
  try {
    curId = sheet.getRange(rowIndex, 0, 1, 1).getValue?.();
  } catch {
    return;
  }
  if (curId !== '' && curId !== null && curId !== undefined) return; // 已经有记录了
  const fields = tableFields.value;
  const dateIdx = fields.findIndex((f) => f.type === 'date');
  const t = new Date();
  const today = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`;
  const bodyStyle = { vt: 2, tb: 1, fs: 12, bg: null, ht: null, cl: null, bl: null };
  if (dateIdx >= 0) {
    const cur = sheet.getRange(rowIndex, dateIdx + 1, 1, 1).getValue?.();
    if (cur === '' || cur === null || cur === undefined) {
      sheet.getRange(rowIndex, dateIdx + 1, 1, 1).setValue({ v: today, s: bodyStyle });
    }
  }
  const body: Record<string, any> = {};
  fields.forEach((f, fi) => {
    if (isAttachmentField(f)) return;
    let v: any = '';
    try {
      v = sheet.getRange(rowIndex, fi + 1, 1, 1).getValue?.();
    } catch {
      v = '';
    }
    const s = v === null || v === undefined ? '' : String(v).trim();
    if (s !== '') body[f.key] = f.type === 'number' ? Number(s) : s;
  });
  (props.fields as any[]).forEach((f) => {
    const cur = body[f.key];
    if (f.required && (cur === undefined || cur === '' || cur === null)) body[f.key] = '待填写';
  });
  if (!Object.keys(body).length) return;
  suppressCreateUntil = Date.now() + 2000;
  try {
    const res: any = await bizApi.create(props.prefix, props.entity, body);
    if (res?.id) {
      sheet.getRange(rowIndex, 0, 1, 1).setValue({ v: res.id, s: bodyStyle });
      rows.value = [{ id: res.id, ...body } as any, ...rows.value];
      total.value += 1;
      ElMessage.success('已新增一行（可继续修改）');
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '新增失败');
  }
}

/** 撤销 bindEvents 里登记的全部监听（重复绑定前 / 组件卸载时都要调用） */
function releaseBindings() {
  try {
    document.removeEventListener('input', onEditorInputCapture, true);
    document.removeEventListener('keyup', onEditorInputCapture, true);
  } catch {
    /* ignore */
  }
  while (boundCleanups.length) {
    const fn = boundCleanups.pop();
    try {
      fn?.();
    } catch {
      /* 单个清理失败不影响其余清理 */
    }
  }
}

function bindEvents() {
  if (!univerAPI) return;
  // 重复调用（Univer 重建或初始化重试）时先撤掉上一轮监听：
  // 既不叠加事件（否则右键「删除行」会被触发两次），也不会绑到已废弃的节点上
  if (eventsBound) releaseBindings();
  eventsBound = true;
  try {
    univerAPI.addEvent(univerAPI.Event.SheetValueChanged, (params: any) => {
      try {
        const pp: any = params?.params ?? params ?? {};
        dbg('valueChanged keys=' + Object.keys(pp).join(',') + ' r=' + (pp.row ?? pp.rowIndex ?? '?') + ' c=' + (pp.column ?? pp.col ?? '?') + ' v=' + String(pp.value ?? pp.newValue ?? '').slice(0, 20));
      } catch (e: any) {
        dbg('valueChanged err ' + String(e?.message || e).slice(0, 40));
      }
      editCols = currentEditCols();
      editingOpen = false;
      // 记下「刚被改的单元格新值」：Univer 的事件早于把值写回模型，
      // 稍后读 getValues() 可能还是旧值 → 直接保存会把改动写回旧值。
      try {
        // Univer 1.5：参数形如 { payload: {...}, effectedRanges: [...] }，
        // 真实的新值在 payload 里（不同版本字段名不同，这里逐个兜底）。
        const outer: any = params?.params ?? params ?? {};
        // Univer 1.5 的 SheetValueChanged 结构：
        //   { payload: { id: 'sheet.mutation.set-range-values', type, params: { unitId, subUnitId, cellValue } },
        //     effectedRanges: [...] }
        // 真正的新值在 payload.params.cellValue 里。
        const pl: any = outer?.payload ?? outer ?? {};
        const mp: any = pl?.params ?? pl;
        const cv: any = mp?.cellValue ?? mp?.cellValues ?? null;
        let got = 0;
        const put = (r: any, c: any, v: any) => {
          const rr0 = Number(r);
          const cc0 = Number(c);
          if (!Number.isFinite(rr0) || !Number.isFinite(cc0)) return;
          if (!typedCells.has(rr0)) typedCells.set(rr0, new Map());
          typedCells.get(rr0)!.set(cc0, v);
          got += 1;
          dbg('typed r=' + rr0 + ' c=' + cc0 + ' v=' + String(v ?? '').slice(0, 20));
        };
        if (cv && typeof cv === 'object') {
          // 形式 A：{ row: { col: {v} | 'text' } }
          for (const rk of Object.keys(cv)) {
            const colsObj: any = (cv as any)[rk];
            if (!colsObj || typeof colsObj !== 'object') continue;
            for (const ck of Object.keys(colsObj)) {
              const cell: any = colsObj[ck];
              const v = cell && typeof cell === 'object' ? cellTextOf(cell) : cell;
              put(rk, ck, v);
            }
          }
        }
        if (!got) {
          const er: any = (outer?.effectedRanges || params?.effectedRanges || [])[0];
          let rr = Number(pl?.row ?? pl?.rowIndex ?? er?.startRow);
          let cc = Number(pl?.column ?? pl?.col ?? er?.startColumn);
          let vv = pl?.value ?? pl?.newValue;
          if (!Number.isFinite(vv as any) && Number.isFinite(rr) && Number.isFinite(cc)) {
            try {
              vv = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.()?.getRange?.(rr, cc, 1, 1)?.getValue?.();
            } catch {
              /* ignore */
            }
          }
          if (Number.isFinite(rr) && Number.isFinite(cc)) put(rr, cc, vv);
          else dbg('typed skipped r=' + rr + ' c=' + cc);
        }
      } catch {
        /* 事件结构不匹配时忽略，退回读单元格 */
      }
      // 用户又在编辑：取消还没执行的「保存后重排」，避免重渲染把这次编辑冲掉
      if (sortTimer) {
        clearTimeout(sortTimer);
        sortTimer = null;
      }
      scheduleSync();
    });
    // 记录编辑态：还在编辑格子里就刷新页面，值根本没提交，必须拦一下
    try {
      univerAPI.addEvent(univerAPI.Event.SheetEditStarted, () => {
        editingOpen = true;
        try {
          const sh: any = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
          const ar: any = sh?.getSelection?.()?.getActiveRange?.();
          const rr = Number(ar?.getRow?.());
          const cc = Number(ar?.getColumn?.());
          dbg('editStarted row=' + rr + ' col=' + cc + ' val=' + String(sh?.getRange?.(rr, cc, 1, 1)?.getValue?.() ?? '').slice(0, 20));
        } catch (e: any) {
          dbg('editStarted err ' + String(e?.message || e).slice(0, 40));
        }
        // 记录「正在编辑哪一行」：EditEnded 触发时选区可能已经移走/回到表头，不能现取
        try {
          const ar: any = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.()?.getSelection?.()?.getActiveRange?.();
          editingRow = typeof ar?.getRow?.() === 'number' ? ar.getRow() : -1;
        } catch {
          editingRow = -1;
        }
      });
      univerAPI.addEvent(univerAPI.Event.SheetEditEnded, () => {
        editingOpen = false;
        // ===== 精简保存模式（?simpleedit=1）：只把「刚编辑的那一列」PUT 回去 =====
        if (SIMPLE_EDIT) {
          const rowIdxS = editingRow;
          const colIdxS = editCols && editCols.length ? editCols[0] : -1;
          setTimeout(async () => {
            try {
              const sh: any = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
              const row: any[] = sh.getRange(rowIdxS, 0, 1, tableFields.value.length + 1).getValues()?.[0] || [];
              const idS = Number(row[0]);
              const fS: any = tableFields.value[colIdxS - 1];
              if (!Number.isFinite(idS) || idS <= 0 || !fS) {
                dbg('simple skip id=' + idS + ' field=' + (fS?.key || '-'));
                return;
              }
              const val = row[colIdxS];
              dbg('simple PUT id=' + idS + ' ' + fS.key + '=' + String(val ?? '').slice(0, 20));
              const res: any = await bizApi.update(props.entity.module, props.entity.name, idS, {
                [fS.key]: typeof val === 'number' ? val : String(val ?? ''),
              } as any);
              dbg('simple RES ' + JSON.stringify(res).slice(0, 160));
            } catch (e: any) {
              dbg('simple FAIL ' + String(e?.message || e).slice(0, 160));
            }
          }, 400);
          return;
        }
        try {
          const sh2: any = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
          const ar2: any = sh2?.getSelection?.()?.getActiveRange?.();
          const r2 = Number(ar2?.getRow?.());
          const c2 = Number(ar2?.getColumn?.());
          const tv = typedCells.get(r2)?.get(c2);
          const ev = openEditorValue();
          dbg('editEnded row=' + r2 + ' col=' + c2 + ' model=' + String(sh2?.getRange?.(r2, c2, 1, 1)?.getValue?.() ?? '').slice(0, 20) + ' typed=' + String(tv ?? '-').slice(0, 20) + ' editor=' + String(ev ?? '-').slice(0, 20));
        } catch (e: any) {
          dbg('editEnded err ' + String(e?.message || e).slice(0, 40));
        }
        // 退出编辑（回车 / 失焦）立即把这一行写库，**不做内容比对**
        // 用 setTimeout(0) 让 Univer 先把值提交到模型里，再读单元格
        const r: any = (() => {
          try {
            const ar: any = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.()?.getSelection?.()?.getActiveRange?.();
            return ar?.getRow?.() ?? null;
          } catch {
            return null;
          }
        })();
        const cols = currentEditCols();
        // 优先用「编辑开始时记下的行」，其次用当下的选区行（>0 才是数据行）
        const rowIdx = editingRow > 0 ? editingRow : typeof r === 'number' && r > 0 ? r : null;
        window.setTimeout(() => {
          if (rowIdx !== null) void saveRowNow(rowIdx, cols);
          // 兜底：万一这一行被前面的判断跳过，交给 5 秒轮询再对一次快照
          dirtyPending = false;
        }, 0);
      });
    } catch {
      /* 老版本 Univer 没有这两个事件，忽略 */
    }
    document.addEventListener('input', onEditorInputCapture, true);
    document.addEventListener('focusout', onEditorBlurCapture, true);
    document.addEventListener('keyup', onEditorInputCapture, true);
    univerAPI.addEvent(univerAPI.Event.SelectionChanged, () => {
      scheduleVerify();
      // 列宽拖拽没有专门事件：选中/点击变化时顺便对比并节流保存
      persistColumnWidths();
    });
    // 日期浮层：点外部 / Esc / 滚轮 / 滚动 都关闭
    // —— 命名后登记清理函数，卸载时逐条 removeEventListener（原来是匿名箭头，无法解绑）——
    const onScrollClosePicker = () => {
      if (datePicker.visible) closeDatePicker();
    };
    const onUniverMenuClick = (ev: Event) => {
      const el = ev.target as HTMLElement | null;
      const txt = (el?.innerText || '').trim();
      if (/^删除(选中)?行/.test(txt)) {
        const ids = selIds();
        if (ids.length) deleteByIds(ids);
      } else if (/^在上方插入|^在下方插入/.test(txt)) {
        const r = selRange();
        if (r) createInsertedRow(r.startRow);
      }
    };
    document.addEventListener('mousedown', closePickerOnOutside, true);
    document.addEventListener('keydown', closePickerOnEsc, true);
    document.addEventListener('wheel', closePickerOnOutside, true);
    window.addEventListener('scroll', onScrollClosePicker, true);
    // 捕获右键菜单里的「删除」点击（Univer 菜单是它自己的 DOM）
    document.addEventListener('click', onUniverMenuClick, true);
    boundCleanups.push(() => {
      document.removeEventListener('mousedown', closePickerOnOutside, true);
      document.removeEventListener('keydown', closePickerOnEsc, true);
      document.removeEventListener('wheel', closePickerOnOutside, true);
      window.removeEventListener('scroll', onScrollClosePicker, true);
      document.removeEventListener('click', onUniverMenuClick, true);
    });
    // 双击日期列 → 弹出日期选择框（容器内的监听同样要能解绑）
    hostBindTimer = setTimeout(() => {
      const h = host.value as HTMLElement | null;
      if (!h) return;
      h.addEventListener('dblclick', onHostDblClick, true);
      h.addEventListener('click', onHostClick, true);
      h.addEventListener('keyup', onHostKeyup, true);
      h.addEventListener('contextmenu', onHostContextMenu, true);
      boundCleanups.push(() => {
        h.removeEventListener('dblclick', onHostDblClick, true);
        h.removeEventListener('click', onHostClick, true);
        h.removeEventListener('keyup', onHostKeyup, true);
        h.removeEventListener('contextmenu', onHostContextMenu, true);
      });
    }, 800);
  } catch (e) {
    console.warn('Univer 事件绑定失败', e);
  }
}

/* ---------------- 数据 ---------------- */

function px(v: any, fallback = 130): number {
  if (typeof v === 'number') return v;
  if (typeof v === 'string') {
    const n = Number.parseInt(v, 10);
    if (!Number.isNaN(n)) return n;
  }
  return fallback;
}

function optionsOf(f: FieldDef): string[] {
  if (f.options) return f.options;
  if (f.optionsKey) return props.options[f.optionsKey] || [];
  return [];
}

function selectOptions(f: FieldDef): string[] {
  const items = props.optionItems?.[f.optionsKey || ''];
  if (items?.length) return items.map((i) => String(i.value));
  return optionsOf(f);
}

/** 布局持久化：列宽 / 行高存 localStorage，下次进入沿用 */
const LAYOUT_KEY = () => `grid-layout:v2:${props.entity}`;

function loadLayout(): any {
  try {
    const raw = localStorage.getItem(LAYOUT_KEY());
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function saveLayout() {
  try {
    const wb = univerAPI?.getActiveWorkbook?.();
    const sh = wb?.getActiveSheet?.();
    if (!sh) return;
    const snap = wb.save?.();
    const sheetData = snap?.sheets?.[currentSheetId] || Object.values(snap?.sheets || {})[0];
    if (!sheetData) return;
    const layout = { columnData: sheetData.columnData || {}, rowData: sheetData.rowData || {} };
    localStorage.setItem(LAYOUT_KEY(), JSON.stringify(layout));
  } catch {
    /* ignore */
  }
}

/** 列宽持久化：按实体存「列索引 → 像素宽」，重建表格时套用 */
const GRID_WIDTHS_KEY = () => `grid-widths:${props.entity}`;
let widthsTimer: any = null;
let lastWidthsJson = '';

function loadGridWidths(): Record<string, number> | null {
  try {
    const raw = localStorage.getItem(GRID_WIDTHS_KEY());
    if (!raw) return null;
    const obj = JSON.parse(raw);
    return obj && typeof obj === 'object' ? obj : null;
  } catch {
    return null;
  }
}

function saveGridWidths(widths: Record<string, number>) {
  try {
    const json = JSON.stringify(widths);
    localStorage.setItem(GRID_WIDTHS_KEY(), json);
    lastWidthsJson = json;
  } catch {
    /* ignore */
  }
}

/** 当前表格的列宽快照（按列索引）；getColumnWidth 不可用时退回 wb.save() 快照，且只读一次 */
function readGridWidths(): Record<string, number> | null {
  try {
    const wb = univerAPI?.getActiveWorkbook?.();
    const sh = wb?.getActiveSheet?.();
    if (!sh) return null;
    // 只关心真实存在的列（隐藏 ID 列 + 字段列），避免遍历 Univer 的空白列
    const count = Math.max(tableFields.value.length + 1, 8);
    let useGetter = typeof sh.getColumnWidth === 'function';
    let snap: any = null;
    const sheetSnapshot = () => {
      if (!snap) {
        try {
          const s = wb?.save?.();
          snap = s?.sheets?.[currentSheetId] || Object.values(s?.sheets || {})[0] || null;
        } catch {
          snap = null;
        }
      }
      return snap;
    };
    const out: Record<string, number> = {};
    for (let i = 0; i < count; i += 1) {
      let w = 0;
      if (useGetter) {
        try {
          const v = Number(sh.getColumnWidth(i));
          if (Number.isFinite(v) && v > 0) w = Math.round(v);
          else useGetter = false;
        } catch {
          useGetter = false;
        }
      }
      if (!w) {
        const v = Number(sheetSnapshot()?.columnData?.[i]?.w);
        if (Number.isFinite(v) && v > 0) w = Math.round(v);
      }
      if (w > 0) out[String(i)] = w;
    }
    return Object.keys(out).length ? out : null;
  } catch {
    return null;
  }
}

/** 对比并落盘列宽：默认 1.2s 节流；immediate=true 立即写（卸载时用） */
function persistColumnWidths(immediate = false) {
  if (!univerAPI) return;
  const widths = readGridWidths();
  if (!widths) return;
  if (JSON.stringify(widths) === lastWidthsJson) return;
  if (immediate) {
    saveGridWidths(widths);
    return;
  }
  clearTimeout(widthsTimer);
  widthsTimer = setTimeout(() => saveGridWidths(widths), 1200);
}

/** 把 localStorage 里的列宽应用到当前工作表（createWorkbook 之后再兜底一次） */
function applyGridWidths() {
  try {
    const sh = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
    if (!sh || typeof sh.setColumnWidth !== 'function') return;
    const saved = loadGridWidths();
    if (!saved) return;
    Object.entries(saved).forEach(([k, v]) => {
      const idx = Number(k);
      const w = Number(v);
      if (!Number.isFinite(idx) || idx < 0 || idx > tableFields.value.length) return;
      if (!Number.isFinite(w) || w < 20) return;
      try {
        sh.setColumnWidth(idx, w);
      } catch {
        /* ignore */
      }
    });
  } catch {
    /* ignore */
  }
}

/** 视觉宽度：中文算 2，英文算 1 */
function visualLen(t: string): number {
  return Array.from(t || '').reduce(
    (n, ch) => n + (/[\u4e00-\u9fa5\u3000-\u303f\uff00-\uffef]/.test(ch) ? 2 : 1),
    0,
  );
}

/** 计算一列的自动宽度（px）：表头和内容取最大，夹在 100~420 之间 */
/** 字段显式宽度（"120px" / 120），没配就自动算 */
function widthOf(field: FieldDef, values: string[]): number {
  const raw = (field as any).width;
  if (raw !== undefined && raw !== null && raw !== '') {
    const n = Number(String(raw).replace(/[^\d.]/g, ''));
    if (Number.isFinite(n) && n > 40) return n;
  }
  return autoWidth(field, values);
}

function autoWidth(field: FieldDef, values: string[]): number {
  const head = visualLen(field.label) + 3;
  let max = head;
  // 只统计前 200 行，够用了，避免大数据量卡顿
  for (let i = 0; i < Math.min(values.length, 200); i += 1) {
    const len = visualLen(values[i] || '');
    if (len > max) max = len;
    if (max > 60) {
      max = 60;
      break;
    }
  }
  const px = Math.round(max * 7.2 + 26);
  return Math.max(100, Math.min(420, px));
}

/** 计算某行需要的高度：按各列宽度算出行数，取最大 */
function autoRowHeight(values: string[], widths: number[]): number {
  let lines = 1;
  values.forEach((v, i) => {
    const text = v || '';
    if (!text) return;
    const usable = Math.max(40, (widths[i] || 120) - 14);
    const perLine = Math.max(4, Math.floor(usable / 7.2));
    const need = Math.ceil(visualLen(text) / perLine);
    if (need > lines) lines = need;
  });
  return Math.min(120, Math.max(30, lines * 21 + 8));
}

/** 条件着色规则（复制 Excel 里的“颜色标记”） */
const COLOR_RULES: Record<string, Record<string, string>> = {
  is_complete: { 是: '#DCFCE7', 否: '#FEE2E2' },
  difficulty: {
    '简单': '#DCEEFE',
    '一般': '#FFF3D6',
    '难': '#FFD9D6',
    '从零开始': '#FFE4C4',
    '特殊任务': '#E4E4FB',
  },
  urgency: { '低': '#DCFCE7', '中': '#FEF3C7', '高': '#FECACA' },
  work_type: {
    'bug修复': '#FECACA',
    '新增需求': '#DBEAFE',
    '维护任务': '#DCFCE7',
    '学习': '#E0F2FE',
    '文档编辑': '#F3E8FF',
    '需求变更': '#FDE68A',
    '附加需求': '#E5E7EB',
    '其他非代码需求': '#E5E7EB',
    '新增项目开发': '#CFFAFE',
    '未解决': '#FCA5A5',
  },
  status: {
    '已完成': '#DCFCE7',
    '进行中': '#DBEAFE',
    '暂停': '#FECACA',
    '规划中': '#F3F4F6',
    '已解决': '#DCFCE7',
    '处理中': '#FEF3C7',
    '待处理': '#FECACA',
  },
  severity: { '致命': '#FCA5A5', '严重': '#FDBA74', '一般': '#FEF08A', '轻微': '#DCFCE7' },
  priority: { '高': '#FECACA', '中': '#FEF3C7', '低': '#DCFCE7' },
};

function cellStyle(field: FieldDef, value: any): any {
  const key = String(value ?? '').trim();
  // 优先用字典里配的颜色（配置项页面可改）
  const dictColors = (props.options as any)?._colors?.[field.optionsKey || ''];
  if (dictColors && key) {
    const c = dictColors[key];
    if (c && (c.bg || c.fg)) {
      const style: any = {};
      if (c.bg) style.bg = { rgb: c.bg };
      if (c.fg) style.cl = { rgb: c.fg };
      return style;
    }
  }
  // 兜底：内置的语义色
  const rules = COLOR_RULES[field.key];
  if (!rules) return null;
  const bg = rules[key];
  return bg ? { bg: { rgb: bg } } : null;
}

function buildSnapshot() {
  const fields = tableFields.value;
  const cellData: Record<string, any> = {};
  const columnData: Record<string, any> = {};

  const headStyle = {
    bl: 1,
    bg: { rgb: '#F1F5F9' },
    cl: { rgb: '#334155' },
    vt: 2,
    ht: 1,
    fs: 12,
    
  };
  const bodyStyle = { vt: 2, tb: 1, fs: 12 };

  cellData[0] = {};
  const widths: number[] = [];
  // 第 0 列存记录 ID（隐藏），用于识别「哪一行被删了」
  cellData[0][0] = { v: 'ID', s: headStyle };
  widths[0] = 70;
  columnData[0] = { w: 70, hd: 1 };

  fields.forEach((f, i) => {
    const c = i + 1;
    cellData[0][c] = { v: f.label, s: headStyle };
    const columnValues = rows.value.map((r) => String(r[f.key] ?? ''));
    const w = widthOf(f, columnValues);
    widths[c] = w;
    columnData[c] = { w };
  });

  // 套用用户拖拽调整过的列宽（grid-widths:<entity>，键为列索引）
  const savedWidths = loadGridWidths();
  if (savedWidths) {
    Object.entries(savedWidths).forEach(([k, v]) => {
      const idx = Number(k);
      const w = Number(v);
      if (!Number.isFinite(idx) || !Number.isFinite(w) || w <= 0) return;
      if (!columnData[idx]) return;
      columnData[idx].w = Math.max(40, Math.min(800, w));
      if (idx < widths.length) widths[idx] = columnData[idx].w;
    });
  }

  const rowData: Record<string, any> = {};
  rows.value.forEach((r, i) => {
    const rowKey = i + 1;
    cellData[rowKey] = {};
    const rowValues: string[] = [];
    cellData[rowKey][0] = { v: r.id ?? '', s: { ...bodyStyle, fs: 10, cl: { rgb: '#94A3B8' } } };
    rowValues[0] = r.id === null || r.id === undefined ? '' : String(r.id);
    fields.forEach((f, i) => {
      const c = i + 1;
      // 附件列：显示「📎 N（图x PDFy）」，双击单元格打开上传框
      if (props.attachmentField && f.key === props.attachmentField) {
        let list: any[] = [];
        const raw = (r as any)[f.key];
        if (Array.isArray(raw)) list = raw;
        else if (typeof raw === 'string' && raw.trim().startsWith('[')) {
          try {
            list = JSON.parse(raw);
          } catch {
            list = [];
          }
        }
        rowValues[c] = String(list.length || '');
        cellData[rowKey][c] = {
          v: list.length ? attachCountText(list) : '',
          s: { ...bodyStyle, cl: list.length ? { rgb: '#2563EB' } : null },
        };
        return;
      }
      const v = r[f.key];
      rowValues[c] = v === null || v === undefined ? '' : String(v);
      // 空单元格也写样式，保证整列上下居中
      if (v === null || v === undefined || v === '') {
        cellData[rowKey][c] = { v: '', s: bodyStyle };
        return;
      }
      const extra = cellStyle(f, v);
      cellData[rowKey][c] = extra ? { v, s: { ...bodyStyle, ...extra } } : { v, s: bodyStyle };
    });
    // 行高按内容换行行数自适应
    rowData[rowKey] = { h: autoRowHeight(rowValues, widths) };
  });

  // 合并用户手动调整过的行高（列宽已由 grid-widths 单独持久化并套用）
  const saved = loadLayout();
  if (saved?.rowData) {
    Object.assign(rowData, saved.rowData);
  }

  const sheetId = `sheet-${props.entity}`;
  currentSheetId = sheetId;
  return {
    id: `wb-${props.entity}`,
    name: props.title,
    sheetOrder: [sheetId],
    sheets: {
      [sheetId]: {
        id: sheetId,
        name: props.title.slice(0, 12),
        rowCount: Math.max(rows.value.length + 30, 60),
        columnCount: Math.max(fields.length + 1, 8),
        cellData,
        columnData,
        rowData,
        freeze: { xSplit: 0, ySplit: 1, startRow: 1, startColumn: 0 },
        defaultRowHeight: 38,
        defaultColumnWidth: 120,
        zoomRatio: 1,
      },
    },
  };
}

async function renderSheet() {
  await nextTick();
  if (!univerAPI || !host.value) return;
  muting = true;
  try {
    try {
      univerAPI.disposeUnit?.(`wb-${props.entity}`);
    } catch {
      /* ignore */
    }
    filledAfter.clear();
    univerAPI.createWorkbook(buildSnapshot());
    try {
      const sh0 = univerAPI.getActiveWorkbook?.()?.getActiveSheet?.();
      sh0?.hideColumn?.(0);
    } catch {
      /* ignore */
    }
    // 快照里的 columnData 之外再兜底套一次，兼容不同版本的创建/列宽时序
    applyGridWidths();
    // 以渲染后的宽度为基线：只有用户真正拖动列宽后才落盘，避免默认宽度被固化
    const renderedWidths = readGridWidths();
    lastWidthsJson = renderedWidths ? JSON.stringify(renderedWidths) : '';
    applyValidations();
    applyCellColors();
  } catch (e: any) {
    ElMessage.error(e?.message || '渲染失败');
  } finally {
    setTimeout(() => {
      muting = false;
    }, 120);
  }
}

/** 给单元格上色：用 setValue({v, s}) 这条官方文档里的路径 */
function applyCellColors() {
  // 正在编辑时绝不回写任何单元格：Univer 会把编辑器里的内容丢弃、退回模型旧值，
  // 表现就是「输完回车没保存 / 界面闪回旧值」。
  if (editingOpen) {
    dbg('applyCellColors skipped (editing)');
    return;
  }
  try {
    const wb = univerAPI?.getActiveWorkbook?.();
    const sh = wb?.getActiveSheet?.();
    if (!sh) return;
    const fields = tableFields.value;
    let applied = 0;

    // 按「表格里实际的行」上色，而不是按内存里的记录：
    // 这样右键插入的新行也会自动带上同样的配色格式
    const maxRows = Number(sh.getMaxRows?.() || rows.value.length + 30);
    const rowCount = Math.max(rows.value.length + 20, 2);
    const values: any[][] =
      sh.getRange(0, 0, Math.min(rowCount, maxRows), fields.length + 1).getValues() || [];

    // 台账类：已解决 / 已完成的记录整行标绿（先铺底，再让状态列自己的颜色覆盖上去）
    if (props.toneResolved) {
      const statusIdx = fields.findIndex((f) => f.key === 'status');
      if (statusIdx >= 0) {
        const DONE = new Set(['已解决', '已完成', '关闭', '已关闭', '完成']);
        const ROW_GREEN = '#E8F8EE';
        for (let r = 1; r < values.length; r += 1) {
          const line = values[r] || [];
          const st = String(line[statusIdx + 1] ?? '').trim();
          if (!DONE.has(st)) continue;
          for (let c = 1; c <= fields.length; c += 1) {
            const v = line[c];
            if (v === null || v === undefined || String(v).trim() === '') continue;
            sh.getRange(r, c, 1, 1).setValue({
              v,
              s: { vt: 2, tb: 1, fs: 12, bg: { rgb: ROW_GREEN } },
            });
          }
        }
      }
    }

    fields.forEach((f, idx) => {
      const col = idx + 1;
      const hasRule = !!COLOR_RULES[f.key] || !!(props.options as any)?._colors?.[f.optionsKey || ''];
      if (!hasRule) return;
      for (let r = 1; r < values.length; r += 1) {
        const line = values[r] || [];
        const v = line[col];
        if (v === null || v === undefined || v === '') continue;
        const style = cellStyle(f, String(v));
        if (!style) continue;
        const s2: any = { vt: 2, tb: 1, fs: 12 };
        if (style.bg) s2.bg = style.bg;
        if (style.cl) s2.cl = style.cl;
        sh.getRange(r, col, 1, 1).setValue({ v, s: s2 });
        applied += 1;
      }
    });
    console.info(`[grid] 已着色 ${applied} 个单元格`);
  } catch (e) {
    console.warn('单元格着色失败', e);
  }
}

/** 新插入的空行：复制上一行的行高（以及统一的基础样式），保证看起来一致 */
/** 给新插入的行补上当天日期（只处理已经有内容、且日期为空的行） */
function autoFillToday() {
  try {
    const sh = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
    if (!sh) return;
    const fields = tableFields.value;
    const dateIdx = fields.findIndex((f) => f.type === 'date');
    if (dateIdx < 0) return;
    const maxRows = Number(sh.getMaxRows?.() || 0);
    const maxCols = Number(sh.getMaxColumns?.() || 0);
    const rowCount = Math.min(Math.max(rows.value.length + 25, 3), maxRows);
    const colCount = Math.min(fields.length + 1, maxCols);
    const values: any[][] = sh.getRange(0, 0, rowCount, colCount).getValues() || [];
    const t = new Date();
    const today = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`;
    for (let r = 1; r < values.length; r += 1) {
      const line = values[r] || [];
      const id = line[0];
      if (id !== '' && id !== null && id !== undefined) continue;
      const dateVal = line[dateIdx + 1];
      if (dateVal !== '' && dateVal !== null && dateVal !== undefined) continue;
      // 必须已经有其它内容，才认为是「用户新插入并开始填写的行」
      const hasContent = fields.some((_f, i) => {
        if (i === dateIdx) return false;
        const v = line[i + 1];
        return v !== '' && v !== null && v !== undefined && String(v).trim() !== '';
      });
      if (!hasContent) continue;
      sh.getRange(r, dateIdx + 1, 1, 1).setValue(today);
    }
  } catch {
    /* ignore */
  }
}

function normalizeInsertedRows() {
  try {
    const sh = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
    if (!sh) return;
    const maxRows = Number(sh.getMaxRows?.() || 0);
    if (!maxRows) return;
    const fields = tableFields.value;
    const rowCount = Math.min(Math.max(rows.value.length + 25, 3), maxRows);
    const values: any[][] = sh.getRange(0, 0, rowCount, 1).getValues() || [];
    for (let r = 1; r < Math.min(values.length, maxRows - 1); r += 1) {
      const id = values[r]?.[0];
      if (id !== '' && id !== null && id !== undefined) continue;
      // 空行：沿用上一行行高
      let prevH = 0;
      try {
        prevH = Number(sh.getRowHeight?.(r - 1) || 0);
      } catch {
        prevH = 0;
      }
      if (prevH > 0) {
        try {
          sh.setRowHeight?.(r, prevH);
        } catch {
          /* ignore */
        }
      }
      // 顺手把基础字号/换行样式补齐（下拉列还会被 applyCellColors 二次上色）
      for (let c = 1; c <= fields.length; c += 1) {
        const v = sh.getRange(r, c, 1, 1).getValue?.() ?? '';
        if (v === '' || v === null || v === undefined) continue;
        sh.getRange(r, c, 1, 1).setValue({ v, s: { vt: 2, tb: 1, fs: 12 } });
      }
    }
  } catch {
    /* ignore */
  }
}

function applyValidations() {
  try {
    const wb = univerAPI?.getActiveWorkbook?.();
    const sh = wb?.getActiveSheet?.();
    if (!sh) return;
    const rowCount = rows.value.length;
    if (rowCount < 1) return;
    tableFields.value.forEach((f, idx) => {
      const col = idx + 1;
      if (f.type !== 'select') return;
      // 列表 = 字典选项 + 当前列里已有的历史值（避免旧数据不在选项里被当成非法值）
      const current = rows.value
        .map((r: any) => String(r?.[f.key] ?? '').trim())
        .filter((x: string) => x !== '');
      const list = Array.from(new Set([...selectOptions(f).filter((x) => x !== ''), ...current]));
      if (!list.length) return;
      // allowInvalid 必须为 true：Univer 在 allowInvalid=false 时会**拒绝写入**并弹英文错误框
      // （sheets-data-validation.list.error），表现为「改了没保存」。多选列存的是「A、B」也不在列表里。
      const rule = univerAPI
        .newDataValidation()
        .requireValueInList(list, false, !!f.multiple)
        .setAllowInvalid(true)
        .setAllowBlank(true)
        .build();
      sh.getRange(1, col, rowCount, 1).setDataValidation(rule);
    });
  } catch (e) {
    console.warn('数据验证设置失败', e);
  }
}

async function load() {
  loading.value = true;
  try {
    const params: Record<string, any> = { page: 1, pageSize: 3000 };
    if (keyword.value) params.keyword = keyword.value;
    for (const [k, v] of Object.entries(filterValues)) {
      if (v !== '' && v !== undefined && v !== null) params[k] = v;
    }
    if (props.dateField && dateRange.value?.length === 2) {
      params.dateFrom = dateRange.value[0];
      params.dateTo = dateRange.value[1];
    }
    const res = await bizApi.list(props.prefix, props.entity, params);
    let items = res.items || [];
    const keys: string[] = props.sortKeys || [];
    if (keys.length) {
      items = [...items].sort((a: any, b: any) => {
        for (const k of keys) {
          const av = String(a?.[k] ?? '');
          const bv = String(b?.[k] ?? '');
          if (av === bv) continue;
          // 倒序：2026 年的类别排在 2025 前面
          return bv.localeCompare(av, 'zh-CN');
        }
        return Number(b?.id || 0) - Number(a?.id || 0);
      });
    }
    rows.value = items;
    rebuildLastSent();
    total.value = res.total || 0;
    denied.value = false;
    await renderSheet();
  } catch (e: any) {
    const msg = e?.response?.data?.message || e?.message || '';
    if (String(msg).includes('无权限')) {
      denied.value = true;
      rows.value = [];
      total.value = 0;
    } else {
      ElMessage.error(msg || '加载失败');
    }
  } finally {
    loading.value = false;
  }
}

/* ---------------- 交互 ---------------- */

/** 休息类型 → 自动休息小时（只对双休/单休自动补 8 小时，其余手动） */
const REST_HOURS: Record<string, number> = {
  '双休': 8,
  '单休': 8,
  '不休息': 0,
  '补班': 0,
  '加班': 0,
};



async function addRow() {
  if (!canCreate.value) return ElMessage.warning('无权限新增');
  // 直接用「插入行」的同一套逻辑：补日期+默认值 → 立刻建档，不用再点保存
  const body: Record<string, any> = {};
  for (const f of tableFields.value) {
    if (f.defaultValue !== undefined && f.defaultValue !== '') body[f.key] = f.defaultValue;
  }
  const dateField = tableFields.value.find((f) => f.type === 'date');
  if (dateField && !body[dateField.key]) {
    const t = new Date();
    body[dateField.key] = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`;
  }
  (props.fields as any[]).forEach((f) => {
    const cur = body[f.key];
    if (f.required && (cur === undefined || cur === '' || cur === null)) body[f.key] = '待填写';
  });
  suppressCreateUntil = Date.now() + 2500;
  try {
    const res: any = await bizApi.create(props.prefix, props.entity, body);
    if (res?.id) {
      ElMessage.success('已新增一行，直接改就行');
      await load();
      try {
        const sh = univerAPI?.getActiveWorkbook?.()?.getActiveSheet?.();
        sh?.scrollToCell?.(1, 0);
      } catch {
        /* ignore */
      }
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '新增失败');
  }
}

/** 工具栏「删除选中行」：不依赖右键菜单，选中哪行删哪行 */
async function deleteSelectedRows() {
  const ids = selIds();
  if (!ids.length) return ElMessage.warning('请先选中要删除的行');
  try {
    await deleteByIds(ids);
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

const newRowCount = computed(() => rows.value.filter((r: any) => r.__new).length);
const hasNewRows = computed(() => newRowCount.value > 0);

async function saveNewRows() {
  suppressCreateUntil = Date.now() + 4000;
  const news = rows.value.filter((r) => r.__new);
  if (!news.length) return ElMessage.info('没有待保存的新行');
  let ok = 0;
  for (const row of news) {
    const body: Record<string, any> = {};
    for (const f of tableFields.value) {
      if (isAttachmentField(f)) continue;
      const v = row[f.key];
      if (v !== undefined && v !== null && v !== '') body[f.key] = v;
    }
    if (!Object.keys(body).length) continue;
    const missing = props.fields.find((f) => f.required && !body[f.key]);
    if (missing) return ElMessage.warning(`「${missing.label}」是必填项`);
    try {
      await bizApi.create(props.prefix, props.entity, body);
      ok += 1;
    } catch (e: any) {
      ElMessage.error(e?.response?.data?.message || '保存失败');
    }
  }
  if (ok) ElMessage.success(`已新增 ${ok} 行`);
  await load();
}

function search() {
  load();
}

function resetFilter() {
  keyword.value = '';
  for (const k of Object.keys(filterValues)) delete filterValues[k];
  dateRange.value = null;
  yearQuick.value = '';
  load();
}

function fitWidth() {
  try {
    localStorage.removeItem(LAYOUT_KEY());
    // 自适应后清掉持久化列宽，避免旧宽度覆盖新计算值
    localStorage.removeItem(GRID_WIDTHS_KEY());
  } catch {
    /* ignore */
  }
  lastWidthsJson = '';
  renderSheet();
}

/** 按中国法定节假日表补休息日：每个非工作日补一行空行（周末=周六周日两行） */
async function autoFillRest() {
  try {
    const { reportApi } = await import('#/api/report');
    const year = new Date().getFullYear();
    const res: any = await reportApi.holidays(year);
    const days = (res?.days || []) as Array<{
      date: string;
      holiday: boolean;
      weekend: boolean;
      name: string;
    }>;
    // 只补今天及以前的休息日，避免把未来日期也铺满
    const today = new Date().toISOString().slice(0, 10);
    const restDays = days.filter((d) => (d.holiday || d.weekend) && d.date <= today);
    if (!restDays.length) return ElMessage.info('没有可补的休息日');

    const existing = new Set(rows.value.map((r) => String(r.work_date || '')));
    const toAdd = restDays.filter((d) => !existing.has(d.date));
    if (!toAdd.length) return ElMessage.success('休息日已经补齐了');

    const go = await ElMessageBox.confirm(
      `将补 ${toAdd.length} 行休息日（${year} 年周末 + 法定假日），休息类型自动设为「双休」，休息时间 8 小时。继续吗？`,
      '补休息日',
      { type: 'info' },
    ).catch(() => null);
    if (!go) return;

    let ok = 0;
    for (const d of toAdd) {
      try {
        await bizApi.create(props.prefix, props.entity, {
          work_date: d.date,
          rest_type: '双休',
          rest_hours: 8,
          content: d.name ? `${d.name}` : '',
        });
        ok += 1;
      } catch {
        /* 跳过 */
      }
    }
    ElMessage.success(`已补 ${ok} 行休息日`);
    await load();
  } catch (e: any) {
    ElMessage.error(e?.message || '补休息日失败');
  }
}

async function exportCsv() {
  try {
    const { reportApi } = await import('#/api/report');
    await reportApi.downloadCsv(props.entity);
    ElMessage.success('已导出 CSV');
  } catch (e: any) {
    ElMessage.error(e?.message || '导出失败');
  }
}

/* ---------------- SheetJS 导入/导出 ---------------- */

async function ensureXlsx(): Promise<any> {
  const w = window as any;
  if (w.XLSX) return w.XLSX;
  await new Promise<void>((resolve, reject) => {
    const el = document.createElement('script');
    el.src = '/vendor/xlsx/xlsx.full.min.js';
    el.onload = () => resolve();
    el.onerror = () => reject(new Error('SheetJS 加载失败'));
    document.head.appendChild(el);
  });
  return w.XLSX;
}

async function exportExcel() {
  try {
    const XLSX = await ensureXlsx();
    const fields = tableFields.value;
    const aoa: any[][] = [fields.map((f) => f.label)];
    // 与 CSV 导出保持同口径：日常记录默认不含纯休息行（有休息时长且无工作内容）
    const isRestOnly = (r: any) =>
      Number(r.rest_hours || 0) > 0 && !String(r.content || '').trim();
    const exportRows =
      props.entity === 'daily' ? rows.value.filter((r: any) => !isRestOnly(r)) : rows.value;
    for (const r of exportRows) {
      aoa.push(
        fields.map((f) => {
          const v = r[f.key];
          if (v === null || v === undefined) return '';
          return f.type === 'number' ? Number(v) : String(v);
        }),
      );
    }
    const ws = XLSX.utils.aoa_to_sheet(aoa);
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, '数据');
    XLSX.writeFile(wb, `${props.title}-${new Date().toISOString().slice(0, 10)}.xlsx`);
    ElMessage.success(
      props.entity === 'daily'
        ? `已导出 Excel（${exportRows.length} 行，不含休息行）`
        : '已导出 Excel',
    );
  } catch (e: any) {
    ElMessage.error(e?.message || '导出失败');
  }
}

function calcHeight() {
  hostHeight.value = Math.max(360, window.innerHeight - 250);
}
function onResize() {
  calcHeight();
}

/** 表格区域是否有焦点（Univer 的输入焦点落在容器内部的节点上） */
function tableFocused(): boolean {
  const el = host.value as HTMLElement | null;
  const active = document.activeElement;
  if (!el || !active) return false;
  return el === active || el.contains(active);
}

let pollTimer: any = null;
/** 单元格是否处于编辑态（用于离开页面前保护） */
let editingOpen = false;
/** 正在飞行中的保存请求数 */
let pendingSaves = 0;
/** 正在编辑的行号（SheetEditStarted 时记录；EditEnded 时选区可能已回到表头） */
let editingRow = -1;
/** 事件里记录的最新单元格值：rowIdx → (colIdx → value)，保存时优先使用 */
const typedCells = new Map<number, Map<number, any>>();
/** 刚保存成功的行：id → 时间戳；此时不允许「表格→库」的方向再写回去 */
const justSaved = new Map<number, number>();

/** 调试面板：URL 带 ?griddebug=1 或 #...griddebug 时，右上角显示最近 10 条保存日志 */
const SIMPLE_EDIT = /simpleedit/.test(location.href);
const DBG_ON =
  (typeof location !== 'undefined' && /griddebug/.test(location.href)) || false;
const dbgLines = ref<string[]>([]);
/** 日志用的安全序列化：循环引用/异常都不会抛，避免日志把事件处理打断 */
/** Univer 1.5：编辑后的单元格是富文本，正文在 body.dataStream，v 为空 */
function cellTextOf(cell: any): string {
  if (!cell) return '';
  const cand =
    cell?.p?.body?.dataStream ??
    cell?.s?.body?.dataStream ??
    cell?.v ??
    cell?.body?.dataStream ??
    '';
  return String(cand).replace(/[\r\n]+$/g, '').replace(/\r/g, '');
}

function safeJson(v: any, max = 200): string {
  try {
    const seen = new WeakSet();
    const s = JSON.stringify(v, (k, val) => {
      if (typeof val === 'object' && val !== null) {
        if (seen.has(val)) return '[circular]';
        seen.add(val);
      }
      return val;
    });
    return (s || '').slice(0, max);
  } catch (e: any) {
    return '[unstringifiable]';
  }
}

function dbg(msg: string) {
  // 始终打到控制台（F12 Console 筛 [grid] 即可看到全过程）
  try {
    // eslint-disable-next-line no-console
    console.log('[grid] ' + msg);
  } catch {
    /* ignore */
  }
  if (!DBG_ON) return;
  const t = new Date().toLocaleTimeString('zh-CN', { hour12: false });
  dbgLines.value = [...dbgLines.value.slice(-29), `${t} ${msg}`];
}
let dirtyPending = false;
/**
 * 「已经成功写进数据库的快照」：按 id 记录服务端确认过的字段值。
 * 不再拿 rows.value 当比对基准（它会被 load()/乐观写入改掉，导致误判"没变化"）。
 */
const lastSent = new Map<number, Record<string, any>>();
function rebuildLastSent() {
  lastSent.clear();
  rows.value.forEach((r: any) => {
    if (r?.id) lastSent.set(Number(r.id), { ...r });
  });
}
function markLastSent(id: number, body: Record<string, any>) {
  const cur = lastSent.get(Number(id)) || {};
  lastSent.set(Number(id), { ...cur, ...body });
}
/** 保存状态：idle 无改动 / dirty 待保存 / saving 保存中 / saved 已保存 / error 失败 */
const saveState = ref<'idle' | 'dirty' | 'saving' | 'saved' | 'error'>('idle');
const lastSaveAt = ref('');
function markSave(state: 'idle' | 'dirty' | 'saving' | 'saved' | 'error') {
  saveState.value = state;
  if (state === 'saved') {
    const d = new Date();
    const p2 = (n: number) => (n < 10 ? '0' + n : String(n));
    lastSaveAt.value = p2(d.getHours()) + ':' + p2(d.getMinutes()) + ':' + p2(d.getSeconds());
  }
  // 便于排查：控制台会打印每一步
  console.info('[grid] saveState =', state, new Date().toLocaleTimeString());
}

/** 切走窗口（切标签页/切应用）时立刻落库，避免用户回来就刷新导致丢改动 */
function onWindowBlur() {
  if (dirtyPending) {
    clearTimeout(syncTimer);
    syncTimer = null;
    syncFromSheet();
  }
}

function onBeforeUnload(e: BeforeUnloadEvent) {
  // 页面正在卸载：用 keepalive 请求把「表格里有值但内存没同步」的改动最后发一次，
  // 这条路径不依赖防抖/事件，刷新也不会丢（keepalive 保证请求在卸载后继续）
  try {
    const list = collectDirtyChanges();
    if (list.length) {
      const token = (useAccessStore() as any)?.accessToken || localStorage.getItem('accessToken') || '';
      list.forEach((item) => {
        try {
          fetch(`/api/v1/${props.prefix}/${props.entity}/${item.id}`, {
            method: 'PUT',
            keepalive: true,
            headers: {
              'Content-Type': 'application/json',
              ...(token ? { Authorization: `Bearer ${token}` } : {}),
            },
            body: JSON.stringify(item.body),
          });
          console.info('[grid] unload PUT', item.id, item.body);
        } catch {
          /* ignore */
        }
      });
    }
  } catch {
    /* ignore */
  }
  if (editingOpen || pendingSaves > 0 || dirtyPending) {
    e.preventDefault();
    // 有未提交的编辑 / 未完成的保存：让浏览器弹「确定离开？」给用户一次机会
    e.returnValue = '还有改动没有保存完成，确定离开吗？';
    return e.returnValue;
  }
  return undefined;
}

onMounted(async () => {
  calcHeight();
  await initUniver();
  await load();
  window.addEventListener('keydown', onCtrlS, true);
  window.addEventListener('resize', onResize);
  window.addEventListener('beforeunload', onBeforeUnload);
  window.addEventListener('blur', onWindowBlur);
  // 兜底：每 5 秒核对一次行数，防止右键删行没有事件可捕获。
  // 页面隐藏或表格无焦点时直接跳过，避免在别的页面/后台标签页里白跑 verifyRows。
  clearInterval(pollTimer);
  pollTimer = setInterval(() => {
    if (document.visibilityState !== 'visible' || !tableFocused()) return;
    verifyRows();
    // 每 5 秒对比一次列宽（拖拽后没有专门的列宽事件），有变化才节流落盘
    persistColumnWidths();
    // 兜底：某些编辑（数据验证下拉、输入法直接提交）不会触发 SheetValueChanged，
    // 这里把「表格有值但内存没同步」的单元格补一次 PUT，避免刷新后丢失
    flushDirtyCells();
  }, 2000);
});

onBeforeUnmount(() => {
  // 只做最小的收尾：清定时器 + 移除 resize 监听。
  // 不要 dispose Univer、不要 remove 它的容器、不要清引用 ——
  // 这些操作会和 Vue 的卸载流程打架。
  clearInterval(pollTimer);
  clearTimeout(verifyTimer);
  persistColumnWidths(true);
  clearTimeout(widthsTimer);
  // 之前遗漏的三个排期定时器：不清会在页面销毁后继续跑（sortTimer 还会递归排期并再次 load）
  clearTimeout(syncTimer);
  clearTimeout(sortTimer);
  clearTimeout(restyleTimer);
  clearTimeout(hostBindTimer);
  window.removeEventListener('keydown', onCtrlS, true);
  window.removeEventListener('resize', onResize);
  window.removeEventListener('beforeunload', onBeforeUnload);
  window.removeEventListener('blur', onWindowBlur);
  // 撤销 bindEvents 里注册的全局/容器事件，避免离开表格页后还能被别处点击触发
  releaseBindings();
});
</script>

<template>
  <div class="flex h-full w-full min-w-0 flex-col gap-1 p-0">
    <el-form
      class="crud-toolbar w-full rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
      :inline="true"
      size="small"
      label-width="auto"
      @submit.prevent
    >
      <el-form-item :label="title">
        <span class="text-xs text-gray-400">共 {{ total }} 条</span>
      </el-form-item>

      <el-form-item v-if="keywordSearch" label="关键字">
        <el-input
          v-model="keyword"
          placeholder="内容 / 项目"
          clearable
          style="width: 150px"
          @keyup.enter="search"
        />
      </el-form-item>

      <el-form-item v-for="f in filters" :key="f.key" :label="f.label">
        <el-select
          v-model="filterValues[f.key]"
          placeholder="全部"
          clearable
          filterable
          style="width: 150px"
          @change="search"
        >
          <el-option v-for="o in optionsOf(f)" :key="o" :label="o" :value="o" />
        </el-select>
      </el-form-item>

      <el-form-item v-if="dateField" label="日期区间">
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          start-placeholder="开始"
          end-placeholder="结束"
          style="width: 230px"
        />
      </el-form-item>

      <el-form-item v-if="dateField" label="年份">
        <el-select
          v-model="yearQuick"
          placeholder="全部年份"
          clearable
          style="width: 110px"
          @change="applyYear"
        >
          <el-option
            v-for="y in yearChoices"
            :key="y"
            :label="`${y} 年`"
            :value="y"
          />
        </el-select>
      </el-form-item>

      <el-form-item>
        <el-button type="primary" @click="search">查询</el-button>
        <el-button @click="resetFilter">重置</el-button>
      </el-form-item>

      <el-form-item class="float-right">
        <span
          class="mr-2 inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs"
          :class="{
            'bg-gray-100 text-gray-500': saveState === 'idle',
            'bg-amber-50 text-amber-700': saveState === 'dirty',
            'bg-blue-50 text-blue-700': saveState === 'saving',
            'bg-emerald-50 text-emerald-700': saveState === 'saved',
            'bg-rose-50 text-rose-700': saveState === 'error',
          }"
          :title="saveState === 'saved' ? `最近保存：${lastSaveAt}` : '编辑后会自动保存到数据库'"
        >
          <span
            class="inline-block h-1.5 w-1.5 rounded-full"
            :class="{
              'bg-gray-400': saveState === 'idle',
              'bg-amber-500': saveState === 'dirty',
              'bg-blue-500': saveState === 'saving',
              'bg-emerald-500': saveState === 'saved',
              'bg-rose-500': saveState === 'error',
            }"
          />
          <template v-if="saveState === 'idle'">已同步</template>
          <template v-else-if="saveState === 'dirty'">待保存…</template>
          <template v-else-if="saveState === 'saving'">保存中…</template>
          <template v-else-if="saveState === 'saved'">已保存 {{ lastSaveAt }}</template>
          <template v-else>保存失败</template>
        </span>
        <el-button v-if="canCreate" type="primary" @click="addRow">+ 新增一行</el-button>
        <el-button v-if="canDelete" type="danger" plain @click="deleteSelectedRows">删除选中行</el-button>
        <el-button @click="fitWidth">列宽自适应</el-button>
        <el-button v-if="entity === 'daily'" type="success" plain @click="autoFillRest">
          补休息日
        </el-button>
        <el-button v-if="prefix === 'biz'" @click="exportCsv">导出 CSV</el-button>
        <el-button v-if="prefix === 'biz'" type="warning" plain @click="exportExcel">
          导出 Excel
        </el-button>
      </el-form-item>
    </el-form>

    <div class="crud-table relative min-h-0 w-full min-w-0 flex-1 overflow-hidden rounded-lg border dark:border-gray-700">
      <div
        v-show="!denied && !libError"
        ref="host"
        :style="{ height: `${hostHeight}px`, width: '100%' }"
      ></div>

      <div
        v-if="libLoading"
        class="absolute inset-0 flex items-center justify-center bg-white text-xs text-gray-400 dark:bg-gray-900"
      >
        正在加载表格引擎…
      </div>
      <div
        v-else-if="libError"
        class="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-white text-xs text-red-500 dark:bg-gray-900"
      >
        <span>表格引擎加载失败</span>
        <span class="text-gray-400">{{ libError }}</span>
      </div>
      <div v-if="denied" class="py-16 text-center text-gray-400">
        🔒 当前账号没有查看「{{ title }}」的权限
      </div>
    </div>

    <!-- 日期选择浮层（原生日期控件，双击日期格弹出） -->
    <input
      v-if="datePicker.visible"
      class="datePickerWrap"
      type="date"
      :value="datePicker.value"
      :style="{
        position: 'fixed',
        left: datePicker.x + 'px',
        top: datePicker.y + 'px',
        zIndex: 4000,
        width: '170px',
        padding: '4px 6px',
        fontSize: '13px',
        border: '1px solid #93C5FD',
        borderRadius: '6px',
        background: '#fff',
        boxShadow: '0 6px 18px rgba(0,0,0,0.15)',
      }"
      @change="onPickerChange"
      @blur="onPickerBlur()"
      @keydown.esc="closeDatePicker()"
    />

<div class="flex items-center justify-between px-1 text-xs text-gray-400">
      <span>
        共 {{ total }} 条 · 双击单元格编辑 · 顶部公式栏 · 拖选区域复制粘贴 · 列宽可拖拽
      </span>
      <span>Ctrl+Z 撤销 · Ctrl+C/V 与 Excel 互通</span>
    </div>

    <!-- 附件（图片 / PDF）。必须放在根 div 内部：放到根节点外面会让组件变成
         多根节点（Fragment），上层 Transition/KeepAlive 卸载时出错，
         表现为「离开表格页后所有页面空白」 -->
    <el-dialog v-model="attachDialog.visible" :title="`附件 · ${attachDialog.title}`" width="560px" append-to-body>
      <AttachmentField v-model="attachDialog.list" />
      <div class="mt-2 text-[11px] text-gray-400">
        支持图片、PDF、Office 文档、txt/md/csv 与压缩包，单个不超过 20MB；双击单元格可再次打开。
      </div>
      <template #footer>
        <el-button @click="attachDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="attachDialog.saving" @click="saveAttach">保存</el-button>
      </template>
    </el-dialog>
    <!-- 长文本编辑弹窗（缺失功能/详细说明等）：双击打开，避免 Univer 原地编辑不回写模型 -->
    <el-dialog v-model="ltDialog.visible" :title="'编辑 · ' + ltDialog.title" width="620px" append-to-body>
      <el-input v-model="ltDialog.value" type="textarea" :rows="8" resize="vertical" placeholder="请输入内容" />
      <template #footer>
        <el-button @click="ltDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="ltDialog.saving" @click="saveLongText">保存</el-button>
      </template>
    </el-dialog>
      <div
      v-if="DBG_ON"
      class="pointer-events-none fixed right-2 bottom-2 z-[3000] max-h-[240px] w-[420px] overflow-hidden rounded-md border border-red-300 bg-white/95 p-2 font-mono text-[11px] leading-4 text-gray-700 shadow-lg dark:border-red-700 dark:bg-gray-900/95 dark:text-gray-200"
    >
      <div class="mb-1 font-sans text-xs font-semibold text-red-600">grid debug</div>
      <div v-for="(l, i) in dbgLines" :key="i">{{ l }}</div>
    </div>
  </div>
</template>

<style>
/* 日期面板浮在表格之上（Univer 画布 z-index 较高） */
.el-date-picker__popper,
.el-picker__popper,
.el-popper.is-pure {
  z-index: 4000 !important;
}
.datePickerWrap {
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.12);
  border-radius: 6px;
}

/* Univer 容器铺满 */
.univer-container {
  height: 100%;
}

/* 移动端：筛选/操作按钮换行显示，工具栏不撑破页面 */
@media (max-width: 768px) {
  .el-form--inline.crud-toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    overflow-x: auto;
  }

  /* Univer 画布在窄屏可横向滚动 */
  .crud-table {
    overflow-x: auto;
    overflow-y: hidden;
  }

  .el-form--inline.crud-toolbar .el-form-item {
    margin-right: 8px;
    margin-bottom: 6px;
    max-width: 100%;
  }

  /* 操作按钮组在窄屏内换行，而不是横向撑破工具栏 */
  .el-form--inline.crud-toolbar .el-form-item__content {
    flex-wrap: wrap;
    gap: 6px;
  }

  .el-form--inline.crud-toolbar .float-right {
    float: none;
    margin-left: 0;
  }
}
</style>
