<script setup lang="ts">
/**
 * Univer 最小测试页 v2：把每一步都打日志，并提供「不用单元格编辑器」的保存通道，
 * 用来判断到底是 ①双击没进编辑态 ②进了但键盘事件被拦 ③值没进模型 ④保存接口没落库。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';

import { createUniver, LocaleType, mergeLocales } from '@univerjs/presets';
import { UniverSheetsCorePreset } from '@univerjs/preset-sheets-core';
import UniverPresetSheetsCoreZhCN from '@univerjs/preset-sheets-core/locales/zh-CN';
import '@univerjs/preset-sheets-core/lib/index.css';

import { requestClient } from '#/api/request';

const host = ref<HTMLDivElement | null>(null);
const logBox = ref<HTMLDivElement | null>(null);
const logs = ref<string[]>([]);
const pill = ref('idle');
const selRow = ref(0);
const selID = ref<number | null>(null);
const editText = ref('');
const keyCount = ref(0);

const selLabel = computed(() => `第 ${selRow.value} 行${selID.value ? ' · ID ' + selID.value : ''}`);

let univerAPI: any = null;
let dispose: any = null;
let rows: any[] = [];
const richCells = new Map<string, string>();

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
    return '[unstringifiable: ' + String(e?.message || e).slice(0, 40) + ']';
  }
}

function log(msg: string) {
  // eslint-disable-next-line no-console
  console.log('[t] ' + msg);
  const t = new Date().toLocaleTimeString('zh-CN', { hour12: false });
  logs.value = [...logs.value.slice(-79), t + ' ' + msg];
  nextTick(() => {
    if (logBox.value) logBox.value.scrollTop = logBox.value.scrollHeight;
  });
}

function sheet() {
  return univerAPI?.getActiveWorkbook()?.getActiveSheet?.();
}
function activeCell() {
  const r = sheet()?.getSelection()?.getActiveRange?.();
  return r ? { row: Number(r.getRow()), col: Number(r.getColumn()) } : { row: -1, col: -1 };
}

/** Univer 1.5：编辑过的单元格会变成富文本（doc），正文在 body.dataStream 里，v 是空的 */
function cellText(cell: any): string {
  if (!cell) return '';
  const cand =
    cell?.p?.body?.dataStream ??
    cell?.s?.body?.dataStream ??
    cell?.v ??
    cell?.body?.dataStream ??
    '';
  return String(cand).replace(/[\r\n]+$/g, '').replace(/\r/g, '');
}

function readRow(rowIdx: number) {
  const maxR = sheet()?.getMaxRows?.() ?? 0;
  if (!(rowIdx >= 0 && rowIdx < maxR)) return { id: null, text: '' };
  const v = sheet()?.getRange(rowIdx, 0, 1, 2)?.getValues?.()?.[0] || [];
  return { id: Number(v[0]) || null, text: String(v[1] ?? '') };
}

async function loadRows() {
  const res: any = await requestClient.get('/biz/ledgers', { params: { page: 1, pageSize: 100 } });
  rows = res?.items || res?.data?.items || [];
  log('载入 ' + rows.length + ' 条');
}

async function put(id: number, title: string, from: string) {
  if (!id) {
    log('✗ 保存中止：没有 ID');
    return;
  }
  pill.value = 'saving';
  const body = { title };
  log('→ PUT ' + from + ' id=' + id + ' body=' + JSON.stringify(body));
  try {
    const res: any = await requestClient.put('/biz/ledgers/' + id, body);
    const ok = res?.code === 0 || res?.data?.id || res?.id;
    pill.value = ok ? 'saved' : 'fail';
    log('← RES ' + from + ' ' + JSON.stringify(res).slice(0, 160));
  } catch (e: any) {
    pill.value = 'fail';
    log('✗ PUT FAIL ' + from + ' ' + String(e?.message || e).slice(0, 160));
  }
}

/** 用单元格值保存当前选中行（不依赖编辑器） */
async function saveSelected() {
  const { id, text } = readRow(selRow.value);
  log('保存选中行 row=' + selRow.value + ' 读到的值=' + JSON.stringify({ id, text }));
  await put(id, text, 'grid');
}

/** 用输入框内容保存当前选中行（完全绕开 Univer 编辑器） */
async function saveFromInput() {
  log('保存输入框 row=' + selRow.value + ' text=' + JSON.stringify(editText.value));
  await put(selID.value as number, editText.value, 'input');
}

/** 程序化写单元格再保存（验证模型→接口链路） */
async function writeAndSave() {
  const row = selRow.value;
  const val = editText.value || 'WRITE_' + Date.now().toString().slice(-5);
  sheet()?.getRange(row, 1, 1, 1)?.setValue?.({ v: val });
  log('程序写入 row=' + row + ' 值=' + val + '；300ms 后保存');
  setTimeout(async () => {
    const { id, text } = readRow(row);
    log('写入后读回=' + JSON.stringify({ id, text }));
    await put(id, text, 'written');
  }, 300);
}

function syncSelection() {
  const c = activeCell();
  selRow.value = c.row;
  const { id, text } = readRow(c.row);
  selID.value = id || null;
  if (c.row > 0) editText.value = text;
}

onMounted(async () => {
  log('开始初始化');
  await loadRows();

  const { univer, univerAPI: api } = createUniver({
    locale: LocaleType.ZH_CN,
    locales: { [LocaleType.ZH_CN]: mergeLocales(UniverPresetSheetsCoreZhCN) },
    presets: [UniverSheetsCorePreset({ container: host.value as HTMLDivElement })],
  });
  univerAPI = api;
  dispose = univer.dispose;
  log('createUniver 完成');

  const cd: any = { 0: { 0: { v: 'ID' }, 1: { v: '内容（只改这一列）' } } };
  rows.forEach((r: any, i: number) => {
    cd[i + 1] = { 0: { v: String(r.id) }, 1: { v: String(r.title ?? '') } };
  });
  const wb = api.createWorkbook({
    id: 'wb-test2',
    sheets: {
      'sheet-test2': {
        id: 'sheet-test2',
        name: '测试',
        cellData: cd,
        columnData: { 0: { w: 60, hd: 1 }, 1: { w: 760 } },
        rowCount: rows.length + 30,
        columnCount: 2,
      },
    },
  });
  log('createWorkbook 完成，行数=' + rows.length);

  api.addEvent(api.Event.SelectionChanged, () => {
    syncSelection();
    log('SelectionChanged row=' + selRow.value + ' col=' + activeCell().col + ' active=' + (document.activeElement?.tagName || '-'));
  });
  api.addEvent(api.Event.BeforeSheetEditStart, (p: any) => {
    log('BeforeEditStart ' + safeJson(p?.params || p, 120));
  });
  api.addEvent(api.Event.SheetEditStarted, () => {
    const c = activeCell();
    log('EditStarted row=' + c.row + ' col=' + c.col + ' 值=' + readRow(c.row).text.slice(0, 20));
  });
  api.addEvent(api.Event.SheetEditEnded, () => {
    const c = activeCell();
    log('EditEnded row=' + c.row + ' col=' + c.col);
    setTimeout(() => {
      const raw = readRow(c.row);
      const rich = richCells.get(c.row + ':' + c.col);
      const text = rich !== undefined && rich !== '' ? rich : raw.text;
      log('EditEnded+300ms 读回 grid=' + JSON.stringify(raw) + ' rich=' + JSON.stringify(rich) + ' → 用=' + JSON.stringify(text));
      if (c.col === 1 && raw.id) put(raw.id, text, 'edit');
    }, 300);
  });
  api.addEvent(api.Event.SheetValueChanged, (p: any) => {
    log('ValueChanged 原始=' + safeJson(p, 200));
    try {
      const cv = p?.payload?.params?.cellValue || p?.params?.cellValue || {};
      for (const rk of Object.keys(cv)) {
        const rowMap = cv[rk] || {};
        for (const ck of Object.keys(rowMap)) {
          const txt = cellText(rowMap[ck]);
          richCells.set(Number(rk) + ':' + Number(ck), txt);
          log('rich r=' + rk + ' c=' + ck + ' v=' + txt.slice(0, 24));
        }
      }
    } catch (e: any) {
      log('解析 cellValue 失败 ' + String(e?.message || e));
    }
  });

  // 文档级监听：判断键盘事件到底有没有到页面
  document.addEventListener(
    'keydown',
    (e) => {
      keyCount.value += 1;
      const ae = document.activeElement as any;
      log('keydown key=' + e.key + ' ctrl=' + e.ctrlKey + ' target=' + (e.target as any)?.tagName + ' active=' + (ae?.tagName || '-') + (ae?.className ? '.' + String(ae.className).split(' ')[0] : ''));
    },
    true,
  );
  document.addEventListener(
    'dblclick',
    (e) => {
      const c = activeCell();
      log('dblclick 坐标=' + Math.round(e.clientX) + ',' + Math.round(e.clientY) + ' 当时选中=' + c.row + ',' + c.col + ' target=' + (e.target as any)?.tagName);
    },
    true,
  );
  // 隐藏 ID 列：放到监听器绑定之后并 try/catch，避免异常打断初始化
  try {
    const sheetFacade: any = api.getActiveWorkbook().getActiveSheet();
    sheetFacade?.hideColumn?.(0);
    log('hideColumn(0) 成功');
  } catch (e: any) {
    log('hideColumn 失败（不影响编辑）：' + String(e?.message || e).slice(0, 80));
  }

  syncSelection();
  log('就绪：双击「内容」列看是否有 EditStarted；也可以选中行后用上方输入框改、点保存');
});

onBeforeUnmount(() => {
  try {
    dispose?.();
  } catch {
    /* ignore */
  }
});
</script>

<template>
  <div class="flex h-full flex-col gap-2 p-3">
    <div class="flex flex-wrap items-center gap-3">
      <span class="text-base font-semibold">Univer 测试页 v2</span>
      <span class="rounded px-2 py-0.5 text-xs" :class="{
        'bg-gray-100 text-gray-600': pill === 'idle',
        'bg-blue-100 text-blue-700': pill === 'saving',
        'bg-emerald-100 text-emerald-700': pill === 'saved',
        'bg-red-100 text-red-700': pill === 'fail',
      }">{{ pill }}</span>
      <span class="text-xs text-gray-500">{{ selLabel }}</span>
      <span class="text-xs text-gray-400">按键计数 {{ keyCount }}</span>
    </div>

    <div class="flex flex-wrap items-center gap-2 rounded bg-gray-50 p-2">
      <span class="text-xs text-gray-600">不经过单元格编辑器，直接用下面这个框改当前行：</span>
      <el-input v-model="editText" class="!w-[420px]" placeholder="选中某一行后，这里显示它的「内容」" />
      <el-button type="primary" size="small" @click="saveFromInput">保存到当前行</el-button>
      <el-button size="small" @click="saveSelected">用单元格值保存</el-button>
      <el-button size="small" @click="writeAndSave">程序写入并保存</el-button>
    </div>

    <div ref="host" class="min-h-[320px] flex-1 rounded border border-gray-200"></div>

    <div ref="logBox" class="h-[190px] overflow-auto rounded bg-gray-900 p-2 font-mono text-[11px] leading-4 text-emerald-300">
      <div v-for="(l, i) in logs" :key="i">{{ l }}</div>
    </div>
  </div>
</template>