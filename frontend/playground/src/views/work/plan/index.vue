<script lang="ts" setup>
/**
 * 工作记录 · 年度计划（R11）
 * 仪表盘 + 筛选列表 + 右侧详情抽屉；AI 一律先冻结预览、再确认生成草案，
 * 仅应用勾选条目，可一键撤销。旧 /plan/ai、/plan/adopt、/plan/ai-generate 已停用。
 */
import type { PlanAiDraft, PlanAiDraftItem, PlanAiKind } from '#/api/plan-ai';

import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue';

import { useAccessStore } from '@vben/stores';
import { ElMessage, ElMessageBox } from 'element-plus';

import { promptApiErrorMessage } from '#/api/ai/prompt';
import { bizApi } from '#/api/biz';
import { planAiApi } from '#/api/plan-ai';
import { requestClient } from '#/api/request';
import PromptPreviewDialog from '#/components/ai-prompt-preview/PromptPreviewDialog.vue';
import { isPreviewExpired, previewSecondsLeft } from '#/components/ai-prompt-preview/prompt-preview';
import ModelPicker from '#/components/model-picker/index.vue';

const accessStore = useAccessStore();
const loading = ref(false);
const years = ref<number[]>([]);
const activeYear = ref<number>(new Date().getFullYear());
const byYear = ref<any[]>([]);
const rows = ref<any[]>([]);
const keyword = ref('');
const resultFilter = ref('');
const categoryFilter = ref('');
const monthFilter = ref<number | string>('');
const options = ref<Record<string, string[]>>({});
const isNarrow = ref(false);

const RESULT_FALLBACK = ['未开始', '未完成', '进行中', '完成', '放弃'];
const resultOptions = computed(() => [
  ...new Set([...(options.value.planResults || []), ...RESULT_FALLBACK]),
]);
const categoryOptions = computed(() => {
  const set = new Set<string>();
  for (const r of rows.value) if (r.category) set.add(String(r.category));
  return [...set];
});
const monthOptions = computed(() =>
  [...new Set(rows.value.map((r) => Number(r.month) || 0).filter(Boolean))].sort(
    (a, b) => Number(a) - Number(b),
  ),
);

function num(value: unknown) {
  const n = Number(value);
  return Number.isFinite(n) ? n : 0;
}
function resultTone(result?: null | string) {
  if (result === '完成') return 'done';
  if (result === '进行中') return 'doing';
  if (result === '放弃') return 'abandon';
  return 'todo';
}
function sortPlan(a: any, b: any) {
  const ma = Number(a.month) || 99;
  const mb = Number(b.month) || 99;
  if (ma !== mb) return ma - mb;
  return Number(a.id || 0) - Number(b.id || 0);
}

async function loadBasics() {
  const [ys, by] = await Promise.all([
    requestClient.get('/plan/years'),
    requestClient.get('/plan/by-year'),
  ]);
  years.value = (ys as any) || [];
  byYear.value = (by as any) || [];
  if (!years.value.includes(activeYear.value)) {
    activeYear.value = years.value[0] ?? new Date().getFullYear();
  }
  if (!years.value.length) years.value = [activeYear.value];
}
async function loadRows() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/biz/plans', {
      params: { page: 1, pageSize: 2000, year: activeYear.value },
    });
    rows.value = (res?.items || [])
      .filter((r: any) => Number(r.year) === Number(activeYear.value))
      .sort(sortPlan);
  } catch (e: any) {
    ElMessage.error(promptApiErrorMessage(e, '加载年度计划失败'));
  } finally {
    loading.value = false;
  }
}
async function switchYear(value: any) {
  activeYear.value = Number(value);
  await loadRows();
}
async function refresh() {
  await loadBasics();
  await loadRows();
}

/* ---------- 仪表盘（只用现有字段，不编造计划 vs 实际） ---------- */
const summary = computed(() => {
  let done = 0;
  let doing = 0;
  let abandoned = 0;
  let todo = 0;
  let hours = 0;
  let withHours = 0;
  let docs = 0;
  for (const r of rows.value) {
    const tone = resultTone(r.result);
    if (tone === 'done') done += 1;
    else if (tone === 'doing') doing += 1;
    else if (tone === 'abandon') abandoned += 1;
    else todo += 1;
    const h = num(r.actual_hours);
    if (h > 0) {
      hours += h;
      withHours += 1;
    }
    if (r.has_doc) docs += 1;
  }
  const total = rows.value.length;
  return {
    total, done, doing, abandoned, todo,
    hours: Math.round(hours * 10) / 10,
    withHours, docs,
    rate: total ? Math.round((done / total) * 100) : 0,
  };
});
const categoryStats = computed(() => {
  const map = new Map<string, { name: string; total: number; done: number }>();
  for (const r of rows.value) {
    const name = r.category || '未分类';
    const hit = map.get(name) || { name, total: 0, done: 0 };
    hit.total += 1;
    if (resultTone(r.result) === 'done') hit.done += 1;
    map.set(name, hit);
  }
  return [...map.values()].sort((a, b) => b.total - a.total);
});
const monthStats = computed(() => {
  const out: Array<{ month: number; total: number; done: number }> = [];
  for (let month = 1; month <= 12; month += 1) {
    const items = rows.value.filter((r) => Number(r.month) === month);
    if (items.length) {
      out.push({ month, total: items.length, done: items.filter((r) => resultTone(r.result) === 'done').length });
    }
  }
  return out;
});
const categoryMax = computed(() => Math.max(1, ...categoryStats.value.map((x) => x.total)));
const monthMax = computed(() => Math.max(1, ...monthStats.value.map((x) => x.total)));
function widthPct(value: number, max: number) {
  return String(Math.round((value / Math.max(1, max)) * 100)) + '%';
}
const visibleRows = computed(() =>
  rows.value.filter((r) => {
    if (resultFilter.value && r.result !== resultFilter.value) return false;
    if (categoryFilter.value && r.category !== categoryFilter.value) return false;
    if (monthFilter.value !== '' && Number(r.month || 0) !== Number(monthFilter.value)) return false;
    const k = keyword.value.trim().toLowerCase();
    if (!k) return true;
    return [r.title, r.category, r.goal, r.remark]
      .filter(Boolean)
      .some((v: unknown) => String(v).toLowerCase().includes(k));
  }),
);
function clearFilters() {
  keyword.value = '';
  resultFilter.value = '';
  categoryFilter.value = '';
  monthFilter.value = '';
}
function rateOf(y: number) {
  const hit = byYear.value.find((x: any) => Number(x.year) === Number(y));
  return hit ? hit.rate : 0;
}

/* ---------- 详情 / 编辑 / 删除 / 快捷结果 ---------- */
const detailOpen = ref(false);
const detailId = ref<number | null>(null);
const detailRow = computed(() => rows.value.find((r) => r.id === detailId.value) || null);
function openDetail(row: any) {
  detailId.value = row.id;
  detailOpen.value = true;
}

const dialog = ref(false);
const saving = ref(false);
const form = reactive<any>({
  id: null, year: new Date().getFullYear(), month: null, category: '工作计划',
  title: '', node_estimate: '', has_doc: false, goal: '', result: '未开始',
  remark: '', finish_date: null, actual_hours: null, difficulty: '',
});
function openCreate() {
  Object.assign(form, {
    id: null, year: activeYear.value, month: new Date().getMonth() + 1,
    category: '工作计划', title: '', node_estimate: '', has_doc: false,
    goal: '', result: '未开始', remark: '', finish_date: null,
    actual_hours: null, difficulty: '',
  });
  dialog.value = true;
}
function openEdit(row: any) {
  Object.assign(form, {
    id: row.id, year: row.year ?? activeYear.value, month: row.month ?? null,
    category: row.category || '工作计划', title: row.title || '',
    node_estimate: row.node_estimate || '', has_doc: !!row.has_doc,
    goal: row.goal || '', result: row.result || '未开始',
    remark: row.remark || '', finish_date: row.finish_date || null,
    actual_hours: row.actual_hours ?? null, difficulty: row.difficulty || '',
  });
  dialog.value = true;
}
async function saveRow() {
  if (!form.title || !String(form.title).trim()) {
    ElMessage.warning('请填写计划内容');
    return;
  }
  saving.value = true;
  try {
    const body: any = {
      year: Number(form.year) || activeYear.value,
      month: form.month ?? null,
      category: form.category || null,
      title: form.title,
      node_estimate: form.node_estimate || null,
      has_doc: form.has_doc ? 1 : 0,
      goal: form.goal || null,
      result: form.result || '未开始',
      finish_date: form.finish_date || null,
      actual_hours: form.actual_hours ?? null,
      difficulty: form.difficulty || null,
      remark: form.remark || null,
    };
    if (form.id) await bizApi.update('biz', 'plans', form.id, body);
    else await bizApi.create('biz', 'plans', body);
    ElMessage.success('已保存');
    dialog.value = false;
    await refresh();
  } catch (e: any) {
    ElMessage.error(promptApiErrorMessage(e, '保存失败'));
  } finally {
    saving.value = false;
  }
}
async function removeRow(row: any) {
  try {
    await ElMessageBox.confirm('删除计划「' + row.title + '」？删除后不可恢复。', '删除确认', { type: 'warning' });
  } catch { return; }
  try {
    await bizApi.remove('biz', 'plans', row.id);
    ElMessage.success('已删除');
    if (detailId.value === row.id) {
      detailOpen.value = false;
      detailId.value = null;
    }
    await refresh();
  } catch (e: any) {
    ElMessage.error(promptApiErrorMessage(e, '删除失败'));
  }
}
async function quickResult(row: any, value: any) {
  const val = String(value);
  try {
    await bizApi.update('biz', 'plans', row.id, { result: val });
    row.result = val;
    await loadBasics();
  } catch (e: any) {
    ElMessage.error(promptApiErrorMessage(e, '保存失败'));
  }
}
function changeResult(row: any, value: any) { void quickResult(row, value); }

/* ---------- 导出 ---------- */
const exporting = ref(false);
async function exportExcel() {
  exporting.value = true;
  try {
    const token = accessStore.accessToken;
    const base = (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';
    const resp = await fetch(base + '/plan/export', {
      headers: token ? { Authorization: 'Bearer ' + token } : {},
    });
    if (!resp.ok) throw new Error('导出失败 HTTP ' + resp.status);
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = '年度计划.xlsx';
    a.click();
    URL.revokeObjectURL(url);
    ElMessage.success('已导出（每年一个 sheet）');
  } catch (e: any) {
    ElMessage.error(e?.message || '导出失败');
  } finally {
    exporting.value = false;
  }
}

/* ---------- AI：冻结预览 → 确认 → 审核草案 → 勾选应用 → 撤销 ---------- */
const aiOpen = ref(false);
const aiKind = ref<PlanAiKind>('advice');
const aiYear = ref<number>(new Date().getFullYear());
const aiSourceYear = ref<number>(new Date().getFullYear() - 1);
const aiProviderId = ref<null | number>(null);
const aiModel = ref('');
const aiMulti = ref(true);
const aiLoading = ref(false);
const preview = ref<any | null>(null);
const previewOpen = ref(false);
const previewError = ref('');
const previewConfirming = ref(false);
const nowMs = ref(Date.now());
let clock: ReturnType<typeof setInterval> | undefined;
const previewExpired = computed(() => isPreviewExpired(preview.value, nowMs.value));
const previewSeconds = computed(() => previewSecondsLeft(preview.value, nowMs.value));
const draft = ref<PlanAiDraft | null>(null);
const draftOpen = ref(false);
const draftLoading = ref(false);
const applying = ref(false);
const undoing = ref(false);
const selectedKeys = ref<string[]>([]);
const drafts = ref<PlanAiDraft[]>([]);
const historyOpen = ref(false);

function kindLabel(kind?: string) {
  return kind === 'generate' ? 'AI 生成下一年草案' : 'AI 年度建议';
}
function draftActionLabel(action?: string) {
  if (action === 'new') return '新增';
  if (action === 'update') return '修改';
  return '保留（无变化）';
}
function draftStatusLabel(status?: string) {
  if (status === 'draft') return '待审核';
  if (status === 'applied') return '已应用';
  if (status === 'undone') return '已撤销';
  return status || '未知';
}
function fieldLabel(field: string) {
  const map: Record<string, string> = {
    title: '计划内容', month: '月份', category: '类别', goal: '目标',
    node_estimate: '时间节点', difficulty: '难度',
  };
  return map[field] || field;
}
function valueText(value: unknown) {
  if (value === null || value === undefined || value === '') return '空';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}
function draftTone(action?: string) {
  if (action === 'new') return 'new';
  if (action === 'update') return 'update';
  return 'keep';
}
function openAi(kind: PlanAiKind) {
  aiKind.value = kind;
  aiYear.value = kind === 'generate' ? activeYear.value + 1 : activeYear.value;
  aiSourceYear.value = aiYear.value - 1;
  aiProviderId.value = null;
  aiModel.value = '';
  aiMulti.value = true;
  preview.value = null;
  previewError.value = '';
  previewOpen.value = false;
  aiOpen.value = true;
}
async function runPlanPreview(fromDialog = false) {
  if (!aiYear.value || Number.isNaN(Number(aiYear.value))) {
    ElMessage.warning('请填写目标年份');
    return;
  }
  aiLoading.value = true;
  previewError.value = '';
  preview.value = null;
  previewOpen.value = true;
  try {
    preview.value = await planAiApi.preview({
      kind: aiKind.value,
      year: Number(aiYear.value),
      sourceYear: Number(aiSourceYear.value),
      multiDim: aiMulti.value,
      providerId: aiProviderId.value || undefined,
      model: aiModel.value || undefined,
    });
    nowMs.value = Date.now();
  } catch (e: any) {
    const msg = promptApiErrorMessage(e, '生成提示词预览失败');
    previewError.value = msg;
    if (!fromDialog) ElMessage.error(msg);
  } finally {
    aiLoading.value = false;
  }
}
async function confirmPlanPreview() {
  if (!preview.value) return;
  if (previewExpired.value) {
    previewError.value = '预览已过期，请重新生成预览';
    return;
  }
  previewConfirming.value = true;
  previewError.value = '';
  try {
    const result = await planAiApi.confirm({
      previewId: preview.value.previewId,
      previewHash: preview.value.previewHash,
      mode: preview.value.mode,
    });
    previewOpen.value = false;
    aiOpen.value = false;
    draft.value = result;
    selectedKeys.value = result.items.filter((it) => it.action !== 'keep').map((it) => it.key);
    draftOpen.value = true;
    ElMessage.success('已生成 AI 草案；尚未写入年度计划，请勾选后应用');
    await loadDrafts();
    try { draft.value = await planAiApi.getDraft(result.id); } catch { /* 保留 confirm 返回的草案 */ }
  } catch (e: any) {
    previewError.value = promptApiErrorMessage(e, '确认预览失败');
  } finally {
    previewConfirming.value = false;
  }
}
async function loadDrafts() {
  try {
    const res = await planAiApi.listDrafts();
    drafts.value = res?.items || [];
  } catch { drafts.value = []; }
}
async function openHistory() {
  historyOpen.value = true;
  await loadDrafts();
}
async function showDraft(id: number) {
  draftLoading.value = true;
  try {
    const d = await planAiApi.getDraft(id);
    draft.value = d;
    selectedKeys.value = d.status === 'draft' ? d.items.filter((it) => it.action !== 'keep').map((it) => it.key) : [];
    draftOpen.value = true;
    historyOpen.value = false;
  } catch (e: any) {
    ElMessage.error(promptApiErrorMessage(e, '加载草案失败'));
  } finally {
    draftLoading.value = false;
  }
}
function openDraftHistoryItem(d: PlanAiDraft) { void showDraft(d.id); }
const actionableKeys = computed(() => (draft.value?.items || []).filter((it) => it.action !== 'keep').map((it) => it.key));
const allActionableSelected = computed(() => actionableKeys.value.length > 0 && actionableKeys.value.every((k) => selectedKeys.value.includes(k)));
function toggleKey(key: string, checked: boolean) {
  if (checked) {
    if (!selectedKeys.value.includes(key)) selectedKeys.value.push(key);
  } else {
    selectedKeys.value = selectedKeys.value.filter((k) => k !== key);
  }
}
function onDraftCheck(it: PlanAiDraftItem, val: unknown) { toggleKey(it.key, Boolean(val)); }
function toggleAllActionable(checked: boolean) {
  selectedKeys.value = checked ? [...actionableKeys.value] : [];
}
function onToggleAll(val: unknown) { toggleAllActionable(Boolean(val)); }
async function applySelected() {
  if (!draft.value) return;
  const allowed = new Set(actionableKeys.value);
  const keys = selectedKeys.value.filter((k) => allowed.has(k));
  if (!keys.length) {
    ElMessage.warning('请先勾选要应用的新增或更新条目');
    return;
  }
  try {
    await ElMessageBox.confirm(
      '只会写入你勾选的 ' + keys.length + ' 条；未勾选与保留项不会改动。应用后可以撤销。',
      '应用 AI 计划草案', { type: 'warning' },
    );
  } catch { return; }
  applying.value = true;
  try {
    const res = await planAiApi.apply(draft.value.id, keys);
    draft.value = res;
    selectedKeys.value = [];
    ElMessage.success('已应用所选 ' + keys.length + ' 条；未选条目保持不变');
    activeYear.value = res.year;
    await refresh();
    await loadDrafts();
  } catch (e: any) {
    ElMessage.error(promptApiErrorMessage(e, '应用草案失败'));
  } finally {
    applying.value = false;
  }
}
async function undoDraft() {
  if (!draft.value) return;
  try {
    await ElMessageBox.confirm('一键撤销会删除该草案新建的计划并恢复被修改的原计划；之后若有手动修改会拒绝覆盖。', '撤销 AI 草案', { type: 'warning' });
  } catch { return; }
  undoing.value = true;
  try {
    const res = await planAiApi.undo(draft.value.id);
    draft.value = res;
    selectedKeys.value = [];
    ElMessage.success('已撤销本次 AI 草案');
    activeYear.value = res.year;
    await refresh();
    await loadDrafts();
  } catch (e: any) {
    ElMessage.error(promptApiErrorMessage(e, '撤销失败'));
  } finally {
    undoing.value = false;
  }
}
function handleResize() { isNarrow.value = window.innerWidth < 780; }
onMounted(async () => {
  window.addEventListener('resize', handleResize);
  handleResize();
  clock = setInterval(() => { nowMs.value = Date.now(); }, 1000);
  await loadBasics();
  await Promise.all([loadRows(), loadDrafts()]);
  try { options.value = await bizApi.options(); } catch { options.value = {}; }
});
onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize);
  if (clock !== undefined) clearInterval(clock);
});
</script>


<template>
  <div class="plan-page">
    <div class="plan-shell">
      <header class="plan-head">
        <div class="plan-head-copy">
          <span class="plan-eyebrow">WORK PLAN · {{ activeYear }}</span>
          <h1>年度计划</h1>
          <p>按季度与状态筛选、查看详情、导出 Excel；AI 先生成冻结预览，确认后只生成草案，勾选应用，可一键撤销。</p>
        </div>
        <div class="plan-head-actions">
          <el-button :loading="loading" @click="refresh">刷新</el-button>
          <el-button :loading="exporting" @click="exportExcel">导出 Excel</el-button>
          <el-button @click="openHistory">AI 草案（{{ drafts.length }}）</el-button>
          <el-button @click="openAi('advice')">AI 年度建议</el-button>
          <el-button @click="openAi('generate')">AI 生成下一年</el-button>
          <el-button type="primary" @click="openCreate">新增计划</el-button>
        </div>
      </header>

      <div class="plan-yearbar">
        <div class="plan-year-chips" role="group" aria-label="年度计划年份">
          <button v-for="year in years" :key="year" type="button" :class="['plan-year-chip', { 'is-active': Number(year) === Number(activeYear) }]" @click="switchYear(year)">
            <b>{{ year }}</b><small>{{ rateOf(year) }}%</small>
          </button>
        </div>
        <span class="plan-count">当前年度 {{ rows.length }} 条 · 筛选后 {{ visibleRows.length }} 条</span>
      </div>

      <div class="plan-scroll">
        <section class="plan-stats" aria-label="年度计划概览">
          <div class="plan-stat plan-stat-main">
            <span class="plan-stat-label">年度计划</span>
            <strong>{{ summary.total }}</strong>
            <span class="plan-stat-sub">{{ summary.done }} 已完成 · {{ summary.rate }}%</span>
            <div class="plan-progress"><i :style="{ width: summary.rate + '%' }"></i></div>
          </div>
          <div class="plan-stat"><span class="plan-stat-label">已完成</span><strong>{{ summary.done }}</strong><span class="plan-stat-sub">进行中 {{ summary.doing }} · 待推进 {{ summary.todo }}</span></div>
          <div class="plan-stat"><span class="plan-stat-label">实际工时</span><strong>{{ summary.hours }}</strong><span class="plan-stat-sub">{{ summary.withHours }} 条有实际工时记录</span></div>
          <div class="plan-stat"><span class="plan-stat-label">已有文档</span><strong>{{ summary.docs }}</strong><span class="plan-stat-sub">放弃 {{ summary.abandoned }} · 共 {{ summary.total }} 条</span></div>
        </section>

        <section class="plan-dashboard">
          <div class="plan-panel plan-panel-category">
            <div class="plan-panel-head"><h2>按类别</h2><span>只统计当前年度</span></div>
            <div v-if="categoryStats.length" class="plan-bars">
              <div v-for="cat in categoryStats" :key="cat.name" class="plan-bar-row">
                <span class="plan-bar-name" :title="cat.name">{{ cat.name }}</span>
                <div class="plan-bar-track"><i :style="{ width: widthPct(cat.total, categoryMax) }"></i></div>
                <span class="plan-bar-value">{{ cat.total }} 条 / 完成 {{ cat.done }}</span>
              </div>
            </div>
            <p v-else class="plan-muted">当年暂无类别数据。</p>
          </div>
          <div class="plan-panel plan-panel-month">
            <div class="plan-panel-head"><h2>按月分布</h2><span>条数 · 完成</span></div>
            <div v-if="monthStats.length" class="plan-month-grid">
              <div v-for="m in monthStats" :key="m.month" class="plan-month-cell">
                <span class="plan-month-num">{{ m.month }} 月</span>
                <div class="plan-month-bar"><i :style="{ height: widthPct(m.total, monthMax) }"></i></div>
                <span class="plan-month-value">{{ m.total }} / {{ m.done }}</span>
              </div>
            </div>
            <p v-else class="plan-muted">当年暂无月份数据。</p>
          </div>
        </section>

        <section class="plan-filterbar" aria-label="筛选计划">
          <el-input v-model="keyword" placeholder="搜索计划内容 / 目标 / 备注" clearable class="plan-filter-keyword" />
          <el-select v-model="categoryFilter" placeholder="全部类别" clearable class="plan-filter-select">
            <el-option v-for="c in categoryOptions" :key="c" :label="c" :value="c" />
          </el-select>
          <el-select v-model="monthFilter" placeholder="全部月份" clearable class="plan-filter-select">
            <el-option v-for="m in monthOptions" :key="m" :label="m + ' 月'" :value="m" />
          </el-select>
          <el-select v-model="resultFilter" placeholder="全部状态" clearable class="plan-filter-select">
            <el-option v-for="r in resultOptions" :key="r" :label="r" :value="r" />
          </el-select>
          <el-button text type="primary" @click="clearFilters">清除筛选</el-button>
          <span class="plan-count">显示 {{ visibleRows.length }} 条</span>
        </section>

        <section class="plan-list" v-loading="loading">
          <el-empty v-if="!loading && !visibleRows.length" :description="rows.length ? '没有符合筛选条件的计划' : '这个年度还没有计划'">
            <el-button v-if="!rows.length" type="primary" @click="openCreate">新增第一条计划</el-button>
          </el-empty>
          <div v-for="row in visibleRows" :key="row.id" class="plan-row" role="button" tabindex="0" @click="openDetail(row)" @keydown.enter="openDetail(row)">
            <div class="plan-row-main">
              <div class="plan-row-title">{{ row.title || '（未填写内容）' }}</div>
              <div class="plan-row-tags">
                <span :class="['plan-pill', 'is-' + resultTone(row.result)]">{{ row.result || '未开始' }}</span>
                <span v-if="row.category" class="plan-tag">{{ row.category }}</span>
                <span v-if="row.month" class="plan-tag">{{ row.month }} 月</span>
                <span v-if="row.actual_hours !== null && row.actual_hours !== undefined" class="plan-tag">实际 {{ row.actual_hours }} 小时</span>
                <span v-if="row.has_doc" class="plan-tag">有文档</span>
              </div>
              <div class="plan-row-sub">{{ row.goal || row.remark || '未填写目标' }}</div>
            </div>
            <div class="plan-row-actions" @click.stop>
              <el-select :model-value="row.result || '未开始'" size="small" class="plan-row-result" aria-label="快捷修改状态" @change="(value: any) => changeResult(row, value)">
                <el-option v-for="r in resultOptions" :key="r" :label="r" :value="r" />
              </el-select>
              <el-button link type="primary" @click="openDetail(row)">详情 →</el-button>
            </div>
          </div>
        </section>
      </div>
    </div>

    <el-drawer v-model="detailOpen" title="计划详情" :size="isNarrow ? '100%' : '540px'" class="plan-drawer" append-to-body>
      <div v-if="detailRow" class="plan-detail">
        <div class="plan-row-tags">
          <span :class="['plan-pill', 'is-' + resultTone(detailRow.result)]">{{ detailRow.result || '未开始' }}</span>
          <span class="plan-tag">{{ detailRow.category || '未分类' }}</span>
          <span class="plan-tag">{{ detailRow.year }} 年{{ detailRow.month ? ' · ' + detailRow.month + ' 月' : '' }}</span>
        </div>
        <h2>{{ detailRow.title }}</h2>
        <dl class="plan-kv">
          <div><dt>目标</dt><dd>{{ detailRow.goal || '未填写' }}</dd></div>
          <div><dt>时间节点</dt><dd>{{ detailRow.node_estimate || '未填写' }}</dd></div>
          <div><dt>难度</dt><dd>{{ detailRow.difficulty || '未填写' }}</dd></div>
          <div><dt>实际工时</dt><dd>{{ detailRow.actual_hours ?? '未填写' }} 小时</dd></div>
          <div><dt>完成日期</dt><dd>{{ detailRow.finish_date || '未填写' }}</dd></div>
          <div><dt>文档</dt><dd>{{ detailRow.has_doc ? '已关联' : '无' }}</dd></div>
          <div><dt>备注</dt><dd>{{ detailRow.remark || '未填写' }}</dd></div>
        </dl>
        <div class="plan-detail-actions">
          <el-button @click="openEdit(detailRow)">编辑</el-button>
          <el-button type="danger" plain @click="removeRow(detailRow)">删除</el-button>
        </div>
      </div>
    </el-drawer>

    <el-dialog v-model="dialog" :title="form.id ? '编辑年度计划' : '新增年度计划'" width="min(760px, calc(100vw - 24px))" :close-on-click-modal="false" append-to-body class="plan-dialog" modal-class="plan-dialog-overlay">
      <div class="plan-form-grid">
        <label class="plan-field"><span>年份</span><el-input-number v-model="form.year" :min="2000" :max="2100" /></label>
        <label class="plan-field"><span>月份（可选）</span><el-select v-model="form.month" clearable placeholder="不限"><el-option v-for="m in 12" :key="m" :label="m + ' 月'" :value="m" /></el-select></label>
        <label class="plan-field"><span>类别</span><el-input v-model="form.category" placeholder="例如：工作计划 / 项目推进" /></label>
        <label class="plan-field"><span>状态</span><el-select v-model="form.result"><el-option v-for="r in resultOptions" :key="r" :label="r" :value="r" /></el-select></label>
        <label class="plan-field plan-field-wide"><span>计划内容（必填）</span><el-input v-model="form.title" maxlength="200" show-word-limit placeholder="计划要完成的事情" /></label>
        <label class="plan-field plan-field-wide"><span>目标</span><el-input v-model="form.goal" type="textarea" :rows="3" placeholder="可衡量的目标或验收标准" /></label>
        <label class="plan-field"><span>时间节点</span><el-input v-model="form.node_estimate" placeholder="例如：Q2 / 6 月底" /></label>
        <label class="plan-field"><span>难度</span><el-input v-model="form.difficulty" placeholder="例如：中 / 高" /></label>
        <label class="plan-field"><span>完成日期</span><el-date-picker v-model="form.finish_date" type="date" value-format="YYYY-MM-DD" placeholder="可选" style="width: 100%" /></label>
        <label class="plan-field"><span>实际工时</span><el-input-number v-model="form.actual_hours" :min="0" :precision="1" :step="0.5" style="width: 100%" /></label>
        <label class="plan-field plan-field-wide"><span>备注</span><el-input v-model="form.remark" type="textarea" :rows="2" placeholder="可选" /></label>
        <label class="plan-field plan-check"><el-checkbox v-model="form.has_doc">已关联文档</el-checkbox></label>
      </div>
      <template #footer>
        <el-button @click="dialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveRow">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="aiOpen" :title="kindLabel(aiKind)" width="min(760px, calc(100vw - 24px))" append-to-body class="plan-dialog" modal-class="plan-dialog-overlay">
      <div class="plan-ai-form">
        <el-alert type="info" :closable="false" show-icon title="先生成冻结预览，确认后才会调用模型；确认后生成的是草案，仍需你勾选并应用，不会直接覆盖年度计划。" />
        <div class="plan-form-grid">
          <label class="plan-field"><span>目标年份</span><el-input-number v-model="aiYear" :min="2000" :max="2100" /></label>
          <label class="plan-field"><span>{{ aiKind === 'generate' ? '参考源年份' : '参考年份' }}</span><el-input-number v-model="aiSourceYear" :min="2000" :max="2100" :disabled="aiKind !== 'generate'" /></label>
          <div class="plan-field plan-field-wide"><span>模型（可选；不选使用默认可用服务商）</span><ModelPicker v-model:providerId="aiProviderId" v-model:model="aiModel" /></div>
          <label class="plan-field plan-check"><el-checkbox v-model="aiMulti">综合多维度生成建议</el-checkbox></label>
        </div>
        <details class="plan-ai-note"><summary>查看本次 AI 流程说明</summary><p>预览包含将发送的全部消息与真实解析后的模型；确认只消耗这份冻结快照一次。输出先成为草案：新增 = 目标年度尚无的新条目，修改 = 标题一致但字段不同，保留 = 无变化。应用时只会写入勾选的 new / update 项；应用后可以一键撤销。</p></details>
      </div>
      <template #footer>
        <el-button @click="aiOpen = false">取消</el-button>
        <el-button type="primary" :loading="aiLoading" @click="runPlanPreview(false)">生成冻结预览</el-button>
      </template>
    </el-dialog>

    <PromptPreviewDialog
      v-model="previewOpen"
      :preview="preview"
      :loading="aiLoading"
      :confirming="previewConfirming"
      :error="previewError"
      :expired="previewExpired"
      :seconds-left="previewSeconds"
      @confirm="confirmPlanPreview"
      @retry="runPlanPreview(true)"
      @repreview="runPlanPreview(true)"
    />

    <el-dialog v-model="draftOpen" :title="draft ? kindLabel(draft.kind) + ' · 草案审核' : '草案审核'" width="min(900px, calc(100vw - 24px))" append-to-body class="plan-dialog plan-draft-dialog" modal-class="plan-dialog-overlay">
      <div v-if="draft" v-loading="draftLoading" class="plan-draft">
        <div class="plan-draft-head">
          <div class="plan-draft-headline">
            <span :class="['plan-pill', 'is-' + (draft.status === 'applied' ? 'done' : draft.status === 'undone' ? 'abandon' : 'todo')]">{{ draftStatusLabel(draft.status) }}</span>
            <span class="plan-tag">{{ draft.year }} 年</span>
            <span class="plan-tag">{{ draft.providerName || '默认服务商' }} / {{ draft.model || '—' }}</span>
            <span class="plan-tag">生成于 {{ draft.createdAt || '—' }}</span>
          </div>
          <div class="plan-draft-counts">
            <span class="is-new"><b>{{ draft.counts?.new ?? 0 }}</b> 新增</span>
            <span class="is-update"><b>{{ draft.counts?.update ?? 0 }}</b> 修改</span>
            <span class="is-keep"><b>{{ draft.counts?.keep ?? 0 }}</b> 保留</span>
          </div>
        </div>
        <el-alert v-if="draft.status === 'draft'" type="warning" :closable="false" show-icon title="草案尚未写入年度计划。只会应用你勾选的新增 / 修改项，保留项和未勾选项不会改动。" />
        <el-alert v-else-if="draft.status === 'applied'" type="success" :closable="false" show-icon :title="'已应用 ' + (draft.applied?.created ?? 0) + ' 条新增、' + (draft.applied?.updated ?? 0) + ' 条修改；可以一键撤销。'" />
        <el-alert v-else-if="draft.status === 'undone'" type="info" :closable="false" show-icon :title="'已撤销：恢复 ' + (draft.restored ?? 0) + ' 条、删除 ' + (draft.removed ?? 0) + ' 条草案新增。'" />
        <div v-if="draft.warnings && draft.warnings.length" class="plan-draft-warnings">
          <p v-for="(w, wi) in draft.warnings" :key="wi">⚠ {{ w }}</p>
        </div>
        <div v-if="draft.status === 'draft'" class="plan-draft-toolbar">
          <el-checkbox :model-value="allActionableSelected" @change="onToggleAll">全选可应用项</el-checkbox>
          <span>已选 {{ selectedKeys.length }} 条；共 {{ draft.items.length }} 条 · 原计划 {{ draft.beforeCount }} 条</span>
        </div>
        <div class="plan-draft-list">
          <div v-for="it in draft.items" :key="it.key" :class="['plan-draft-item', 'is-' + draftTone(it.action), { 'is-selected': selectedKeys.includes(it.key) }]">
            <el-checkbox :model-value="selectedKeys.includes(it.key)" :disabled="it.action === 'keep' || draft.status !== 'draft'" @change="(val: any) => onDraftCheck(it, val)" aria-label="选择该草案条目" />
            <div class="plan-draft-item-body">
              <div class="plan-draft-item-head">
                <span :class="['plan-pill', 'is-' + draftTone(it.action)]">{{ draftActionLabel(it.action) }}</span>
                <strong>{{ it.title }}</strong>
                <span class="plan-draft-key">{{ it.key }}</span>
              </div>
              <div class="plan-draft-meta">
                <span v-if="it.category">{{ it.category }}</span>
                <span v-if="it.month">{{ it.month }} 月</span>
                <span v-if="it.node_estimate">节点：{{ it.node_estimate }}</span>
                <span v-if="it.difficulty">难度：{{ it.difficulty }}</span>
              </div>
              <div v-if="it.changes && it.changes.length" class="plan-draft-changes">
                <div v-for="ch in it.changes" :key="ch.field">
                  <span class="plan-draft-field">{{ fieldLabel(ch.field) }}</span>
                  <del>{{ valueText(ch.from) }}</del>
                  <span aria-hidden="true">→</span>
                  <ins>{{ valueText(ch.to) }}</ins>
                </div>
              </div>
              <p v-if="it.beforeTitle && it.beforeTitle !== it.title" class="plan-draft-reason">原计划标题：{{ it.beforeTitle }}</p>
              <p v-if="it.reason" class="plan-draft-reason">理由：{{ it.reason }}</p>
              <p v-if="it.goal" class="plan-draft-goal">目标：{{ it.goal }}</p>
            </div>
          </div>
        </div>
        <details class="plan-draft-details">
          <summary>查看生成用量、冻结数据摘要与写入前快照</summary>
          <p>提示词 {{ draft.promptChars }} 字符 · 用法 {{ JSON.stringify(draft.usage) }} · 摘要 {{ JSON.stringify(draft.digest) }}</p>
          <pre v-if="draft.beforeSnapshot">{{ JSON.stringify(draft.beforeSnapshot, null, 2) }}</pre>
        </details>
        <div class="plan-draft-foot">
          <el-button @click="draftOpen = false">关闭</el-button>
          <el-button v-if="draft.status === 'draft'" type="primary" :loading="applying" :disabled="!selectedKeys.length" @click="applySelected">应用所选（{{ selectedKeys.length }}）</el-button>
          <el-button v-if="draft.status === 'applied'" type="danger" plain :loading="undoing" @click="undoDraft">一键撤销</el-button>
        </div>
      </div>
      <el-empty v-else description="暂无草案" />
    </el-dialog>

    <el-dialog v-model="historyOpen" title="AI 计划草案历史" width="min(880px, calc(100vw - 24px))" append-to-body class="plan-dialog plan-history-dialog" modal-class="plan-dialog-overlay">
      <div v-loading="draftLoading" class="plan-history-list">
        <el-empty v-if="!drafts.length" description="还没有 AI 草案。可从「AI 年度建议」或「AI 生成下一年」开始。" />
        <div v-for="d in drafts" :key="d.id" class="plan-history-row" role="button" tabindex="0" @click="openDraftHistoryItem(d)" @keydown.enter="openDraftHistoryItem(d)">
          <div class="plan-history-main">
            <b>{{ kindLabel(d.kind) }} · {{ d.year }} 年</b>
            <span>{{ d.providerName || '默认服务商' }} / {{ d.model || '—' }} · {{ d.createdAt || '—' }}</span>
            <small>新增 {{ d.counts?.new ?? 0 }} · 修改 {{ d.counts?.update ?? 0 }} · 保留 {{ d.counts?.keep ?? 0 }} · 原计划 {{ d.beforeCount }} 条</small>
          </div>
          <div class="plan-history-side">
            <span class="plan-pill" :class="d.status === 'applied' ? 'is-done' : d.status === 'undone' ? 'is-abandon' : 'is-todo'">{{ draftStatusLabel(d.status) }}</span>
            <span>查看 →</span>
          </div>
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<style>
.plan-page {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  height: calc(100vh - 88px);
  height: calc(100dvh - 88px);
  min-height: 0;
  overflow: hidden;
  padding: 16px 20px 0;
}
.plan-shell {
  width: 100%;
  max-width: 1680px;
  margin: 0 auto;
  min-height: 0;
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.plan-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; flex-wrap: wrap; flex: 0 0 auto; }
.plan-eyebrow { display: block; font-size: 11px; font-weight: 700; letter-spacing: .08em; color: var(--el-color-primary); margin-bottom: 2px; }
.plan-head h1 { margin: 0; font-size: 24px; line-height: 1.25; color: var(--el-text-color-primary); }
.plan-head p { margin: 5px 0 0; font-size: 12px; color: var(--el-text-color-secondary); max-width: 760px; line-height: 1.6; }
.plan-head-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: flex-end; }
.plan-head-actions .el-button + .el-button { margin-left: 0; }
.plan-yearbar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; flex: 0 0 auto; }
.plan-year-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.plan-year-chip { display: inline-flex; align-items: center; gap: 8px; border: 1px solid var(--el-border-color); background: var(--el-bg-color); border-radius: 8px; padding: 5px 12px; cursor: pointer; color: var(--el-text-color-regular); font-size: 12px; }
.plan-year-chip b { font-size: 13px; }
.plan-year-chip small { color: var(--el-text-color-secondary); font-size: 11px; }
.plan-year-chip.is-active { border-color: var(--el-color-primary); background: var(--el-color-primary-light-9); color: var(--el-color-primary); }
.plan-count { font-size: 12px; color: var(--el-text-color-secondary); white-space: nowrap; }
.plan-scroll { flex: 1 1 auto; min-height: 0; overflow-y: auto; overflow-x: hidden; overscroll-behavior: contain; display: flex; flex-direction: column; gap: 12px; padding-bottom: 24px; scrollbar-width: thin; }
.plan-stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; flex: 0 0 auto; }
.plan-stat { border: 1px solid var(--el-border-color-lighter); border-radius: 12px; padding: 14px 16px; background: var(--el-bg-color-overlay); display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.plan-stat-main { border-left: 4px solid var(--el-color-primary); }
.plan-stat-label { font-size: 12px; color: var(--el-text-color-secondary); }
.plan-stat strong { font-size: 28px; line-height: 1.15; font-weight: 750; color: var(--el-text-color-primary); }
.plan-stat-sub { font-size: 12px; color: var(--el-text-color-secondary); line-height: 1.5; }
.plan-progress { height: 5px; border-radius: 99px; background: var(--el-fill-color); overflow: hidden; margin-top: 4px; }
.plan-progress i { display: block; height: 100%; background: var(--el-color-primary); border-radius: inherit; }
.plan-dashboard { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr); gap: 12px; flex: 0 0 auto; }
.plan-panel { border: 1px solid var(--el-border-color-lighter); border-radius: 12px; padding: 14px 16px; background: var(--el-bg-color-overlay); min-width: 0; }
.plan-panel-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 10px; }
.plan-panel-head h2 { margin: 0; font-size: 14px; }
.plan-panel-head span { font-size: 11px; color: var(--el-text-color-secondary); }
.plan-bars { display: flex; flex-direction: column; gap: 8px; max-height: 210px; overflow-y: auto; padding-right: 2px; }
.plan-bar-row { display: grid; grid-template-columns: 108px minmax(0, 1fr) auto; align-items: center; gap: 10px; font-size: 12px; }
.plan-bar-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--el-text-color-regular); }
.plan-bar-track { height: 9px; border-radius: 99px; background: var(--el-fill-color-light); overflow: hidden; }
.plan-bar-track i { display: block; height: 100%; border-radius: inherit; background: var(--el-color-primary); }
.plan-bar-value { color: var(--el-text-color-secondary); white-space: nowrap; font-size: 11px; }
.plan-month-grid { display: flex; align-items: flex-end; gap: 6px; height: 220px; padding: 8px 2px 0; overflow-x: auto; }
.plan-month-cell { min-width: 42px; flex: 1 1 0; height: 100%; display: flex; flex-direction: column; justify-content: flex-end; align-items: center; gap: 5px; font-size: 11px; color: var(--el-text-color-secondary); }
.plan-month-bar { width: 100%; flex: 1; display: flex; align-items: flex-end; background: var(--el-fill-color-light); border-radius: 5px; overflow: hidden; }
.plan-month-bar i { width: 100%; min-height: 4px; background: var(--el-color-primary); border-radius: 5px 5px 0 0; display: block; }
.plan-month-value { white-space: nowrap; font-size: 11px; }
.plan-muted { margin: 0; color: var(--el-text-color-secondary); font-size: 12px; }
.plan-filterbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; border: 1px solid var(--el-border-color-lighter); border-radius: 12px; padding: 10px 12px; background: var(--el-bg-color-overlay); flex: 0 0 auto; }
.plan-filterbar .el-button + .el-button { margin-left: 0; }
.plan-filterbar .plan-filter-keyword { width: 270px; max-width: 100%; flex: 0 0 270px; }
.plan-filterbar .plan-filter-select { width: 128px; flex: 0 0 128px; }
.plan-list { display: flex; flex-direction: column; gap: 8px; min-height: 120px; }
.plan-row { display: flex; align-items: center; justify-content: space-between; gap: 14px; border: 1px solid var(--el-border-color-lighter); border-radius: 10px; padding: 11px 14px; background: var(--el-bg-color-overlay); cursor: pointer; transition: border-color .15s, box-shadow .15s; }
.plan-row:hover { border-color: var(--el-color-primary); box-shadow: 0 3px 12px rgba(0, 0, 0, .04); }
.plan-row:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: 2px; }
.plan-row-main { min-width: 0; flex: 1 1 auto; display: flex; flex-direction: column; gap: 5px; }
.plan-row-title { font-size: 14px; font-weight: 600; color: var(--el-text-color-primary); overflow-wrap: anywhere; line-height: 1.45; }
.plan-row-tags { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.plan-row-sub { color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.plan-row-actions { display: flex; align-items: center; gap: 5px; flex: 0 0 auto; }
.plan-row-actions .el-button + .el-button { margin-left: 0; }
.plan-row-result { width: 112px; flex: 0 0 auto; }
.plan-tag { display: inline-flex; align-items: center; border-radius: 4px; padding: 1px 6px; font-size: 11px; line-height: 1.7; color: var(--el-text-color-secondary); background: var(--el-fill-color-light); border: 1px solid var(--el-border-color-lighter); }
.plan-pill { display: inline-flex; align-items: center; border-radius: 99px; padding: 1px 8px; font-size: 11px; line-height: 1.7; font-weight: 600; white-space: nowrap; border: 1px solid transparent; background: var(--el-fill-color-light); color: var(--el-text-color-secondary); }
.plan-pill.is-done { background: #e8f8ef; color: #16794c; border-color: #b4e1c6; }
.plan-pill.is-doing { background: #eaf3ff; color: #2563b0; border-color: #b9d5fa; }
.plan-pill.is-abandon { background: #f3f4f6; color: #6b7280; border-color: #d6dbe1; }
.plan-pill.is-todo { background: #fff5df; color: #94600d; border-color: #f1d798; }
.plan-pill.is-new { background: #e8f8ef; color: #16794c; border-color: #b4e1c6; }
.plan-pill.is-update { background: #eaf3ff; color: #2563b0; border-color: #b9d5fa; }
.plan-detail { display: flex; flex-direction: column; gap: 12px; }
.plan-detail h2 { font-size: 20px; margin: 0; line-height: 1.45; overflow-wrap: anywhere; }
.plan-kv { margin: 0; display: grid; gap: 0; }
.plan-kv > div { display: grid; grid-template-columns: 92px minmax(0, 1fr); gap: 10px; border-bottom: 1px solid var(--el-border-color-lighter); padding: 9px 0; font-size: 13px; }
.plan-kv dt { color: var(--el-text-color-secondary); }
.plan-kv dd { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.6; }
.plan-detail-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.plan-form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.plan-field { display: flex; flex-direction: column; gap: 5px; min-width: 0; font-size: 12px; color: var(--el-text-color-regular); }
.plan-field-wide { grid-column: 1 / -1; }
.plan-field .el-select, .plan-field .el-input-number { width: 100%; }
.plan-field > span { font-size: 12px; color: var(--el-text-color-secondary); }
.plan-check { align-self: end; padding: 4px 0; }
.plan-ai-form { display: flex; flex-direction: column; gap: 12px; }
.plan-ai-note { font-size: 12px; color: var(--el-text-color-secondary); }
.plan-ai-note summary { cursor: pointer; }
.plan-ai-note p { margin: 6px 0 0; line-height: 1.7; }
.plan-dialog-overlay .el-dialog { display: flex; flex-direction: column; max-height: calc(100dvh - 32px); margin: 16px auto !important; overflow: hidden; }
.plan-dialog-overlay .el-dialog__header { flex: 0 0 auto; }
.plan-dialog-overlay .el-dialog__body { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; }
.plan-dialog-overlay .el-dialog__footer { flex: 0 0 auto; }
.plan-draft { display: flex; flex-direction: column; gap: 12px; }
.plan-draft-head { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 10px; }
.plan-draft-headline { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.plan-draft-counts { display: flex; flex-wrap: wrap; gap: 12px; color: var(--el-text-color-secondary); font-size: 12px; }
.plan-draft-counts b { font-size: 18px; color: var(--el-text-color-primary); margin-right: 2px; }
.plan-draft-warnings { border: 1px solid #f1d798; background: #fffaf0; border-radius: 8px; color: #7a520b; padding: 8px 12px; font-size: 12px; line-height: 1.6; }
.plan-draft-warnings p { margin: 2px 0; }
.plan-draft-toolbar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; font-size: 12px; color: var(--el-text-color-secondary); }
.plan-draft-list { display: flex; flex-direction: column; gap: 8px; }
.plan-draft-item { display: flex; align-items: flex-start; gap: 10px; border: 1px solid var(--el-border-color-lighter); border-radius: 10px; padding: 10px 12px; background: var(--el-bg-color); }
.plan-draft-item.is-selected { border-color: var(--el-color-primary); background: var(--el-color-primary-light-9); }
.plan-draft-item.is-keep { opacity: .78; }
.plan-draft-item-body { min-width: 0; flex: 1 1 auto; display: flex; flex-direction: column; gap: 5px; }
.plan-draft-item-head { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.plan-draft-item-head strong { font-size: 13px; overflow-wrap: anywhere; }
.plan-draft-key { margin-left: auto; font-size: 11px; color: var(--el-text-color-placeholder); white-space: nowrap; }
.plan-draft-meta { display: flex; flex-wrap: wrap; gap: 4px 10px; font-size: 12px; color: var(--el-text-color-secondary); }
.plan-draft-changes { display: flex; flex-direction: column; gap: 3px; font-size: 12px; line-height: 1.55; }
.plan-draft-changes > div { display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px; }
.plan-draft-field { color: var(--el-text-color-secondary); white-space: nowrap; }
.plan-draft-changes del { color: #a94442; text-decoration: line-through; overflow-wrap: anywhere; }
.plan-draft-changes ins { color: #16794c; text-decoration: none; background: #e8f8ef; padding: 0 3px; border-radius: 3px; overflow-wrap: anywhere; }
.plan-draft-reason, .plan-draft-goal { margin: 0; font-size: 12px; line-height: 1.55; color: var(--el-text-color-secondary); overflow-wrap: anywhere; }
.plan-draft-details { font-size: 12px; color: var(--el-text-color-secondary); }
.plan-draft-details summary { cursor: pointer; }
.plan-draft-details pre { background: var(--el-fill-color-light); border-radius: 8px; padding: 10px; max-height: 280px; overflow: auto; font-size: 11px; white-space: pre-wrap; word-break: break-word; }
.plan-draft-foot { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 8px; }
.plan-history-list { display: flex; flex-direction: column; gap: 8px; min-height: 120px; max-height: 56vh; overflow-y: auto; }
.plan-history-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; border: 1px solid var(--el-border-color-lighter); border-radius: 9px; padding: 10px 12px; cursor: pointer; }
.plan-history-row:hover { border-color: var(--el-color-primary); }
.plan-history-main { display: flex; flex-direction: column; gap: 3px; min-width: 0; font-size: 12px; color: var(--el-text-color-secondary); }
.plan-history-main b { font-size: 13px; color: var(--el-text-color-primary); overflow-wrap: anywhere; }
.plan-history-main small { font-size: 11px; color: var(--el-text-color-placeholder); }
.plan-history-side { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; font-size: 12px; color: var(--el-color-primary); white-space: nowrap; }
.plan-drawer .el-drawer__body { padding: 14px 20px 24px; overflow-y: auto; }
@media (max-width: 1100px) {
  .plan-dashboard { grid-template-columns: 1fr; }
}
@media (max-width: 900px) {
  .plan-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .plan-row { flex-wrap: wrap; align-items: flex-start; }
  .plan-row-actions { width: 100%; justify-content: flex-end; }
}
@media (max-width: 760px) {
  .plan-page { padding: 12px 12px 0; }
  .plan-head h1 { font-size: 21px; }
  .plan-head-actions { justify-content: flex-start; }
  .plan-head-actions .el-button { flex: 0 1 auto; }
  .plan-head p { font-size: 11px; }
  .plan-dashboard { grid-template-columns: 1fr; }
  .plan-bar-row { grid-template-columns: 86px minmax(0, 1fr); }
  .plan-bar-value { grid-column: 2; }
  .plan-filterbar .plan-filter-keyword { width: 100%; flex: 1 1 100%; }
  .plan-filterbar .plan-filter-select { flex: 1 1 120px; width: auto; }
  .plan-row { padding: 10px 12px; }
  .plan-form-grid { grid-template-columns: 1fr; }
  .plan-dialog-overlay .el-dialog { width: 100vw !important; max-width: 100vw !important; height: 100dvh; max-height: 100dvh !important; margin: 0 !important; border-radius: 0; }
  .plan-dialog-overlay .el-dialog__body { padding: 12px 14px; }
  .plan-dialog-overlay .el-dialog__header { padding: 14px 16px 8px; }
  .plan-dialog-overlay .el-dialog__footer { padding: 10px 14px 14px; }
  .plan-kv > div { grid-template-columns: 80px minmax(0, 1fr); }
  .plan-history-row { align-items: flex-start; flex-direction: column; }
  .plan-history-side { flex-direction: row; align-items: center; }
}
@media (max-width: 520px) {
  .plan-stats { grid-template-columns: 1fr; }
  .plan-month-grid { height: 190px; }
}
</style>
