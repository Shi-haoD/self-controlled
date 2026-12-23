<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElMessage, ElMessageBox } from 'element-plus';

import { aiLabApi } from '#/api/ai-lab';
import type {
  AiLabAdapter,
  AiLabComparisonItem,
  AiLabDataset,
  AiLabDatasetDetail,
  AiLabDatasetListItem,
  AiLabMeta,
  AiLabOverview,
  AiLabPreset,
  AiLabRequestPreview,
  AiLabRun,
  AiLabTrainingJob,
  AiLabTrainingOverview,
} from '#/api/ai-lab';

defineOptions({ name: 'LocalAiLab' });

type TabKey = 'overview' | 'models' | 'debug' | 'datasets' | 'training' | 'compare' | 'runs';
const TABS: Array<{ key: TabKey; label: string }> = [
  { key: 'overview', label: '概览' },
  { key: 'models', label: '模型 / 调模' },
  { key: 'debug', label: '参数调试' },
  { key: 'datasets', label: '数据集' },
  { key: 'training', label: '训练任务' },
  { key: 'compare', label: '评测对比' },
  { key: 'runs', label: '运行记录' },
];

const route = useRoute();
const router = useRouter();
const activeTab = computed<TabKey>(() => {
  const tab = String(route.query.tab || 'overview');
  return TABS.some((x) => x.key === tab) ? (tab as TabKey) : 'overview';
});

function setTab(key: TabKey) {
  void router.replace({ path: route.path, query: { ...route.query, tab: key } });
}
function goDiagnostics() { void router.push('/local-ai/api'); }
function goLearn() { void router.push('/local-ai/learn'); }

const loading = ref(true);
const error = ref('');
const overview = ref<AiLabOverview | null>(null);
const meta = ref<AiLabMeta | null>(null);
const presets = ref<AiLabPreset[]>([]);
const runs = ref<AiLabRun[]>([]);
const runTotal = ref(0);
const comparisons = ref<AiLabComparisonItem[]>([]);
const datasets = ref<AiLabDatasetListItem[]>([]);
const training = ref<AiLabTrainingOverview | null>(null);
const busy = ref('');
const allErrors = ref<string[]>([]);

const gateway = computed(() => meta.value?.gateway || overview.value?.gateway || null);
const gatewayOnline = computed(() => gateway.value?.online === true);
const gatewayStateText = computed(() => {
  const state = gateway.value?.state || 'unknown';
  if (gateway.value?.online) return '网关在线';
  return state === 'not_configured' ? '网关未配置' : state === 'offline' ? '网关离线' : '网关未知';
});
const gatewayStateClass = computed(() => gatewayOnline.value ? 'is-ok' : 'is-warn');
const gatewaySupportKeys = computed<string[]>(() => {
  const keys = meta.value?.gateway?.schema?.keys || [];
  return Array.isArray(keys) ? keys : [];
});

const countCards = computed(() => [
  { key: 'presets', label: '参数预设', hint: '可复用参数草稿', tab: 'debug' as TabKey },
  { key: 'runs', label: '运行记录', hint: '单次调试与对照', tab: 'runs' as TabKey },
  { key: 'datasets', label: '数据集', hint: '带不可变版本', tab: 'datasets' as TabKey },
  { key: 'recipes', label: '训练配方', hint: 'LoRA / QLoRA 草稿', tab: 'training' as TabKey },
  { key: 'trainingJobs', label: '训练任务', hint: '真实门禁检查', tab: 'training' as TabKey },
  { key: 'adapters', label: '适配器', hint: '受控测试候选 / 可回滚', tab: 'training' as TabKey },
]);

function errText(e: any, fallback = '操作失败') {
  return e?.message || e?.msg || String(e || '') || fallback;
}
function pretty(v: any) { try { return JSON.stringify(v ?? null, null, 2); } catch { return String(v); } }
function shortText(v: any, n = 120) { const s = String(v || ''); return s.length > n ? s.slice(0, n) + '…' : s; }
const RUN_STATUS: Record<string, string> = { queued: '排队中', running: '运行中', success: '成功', failed: '失败', timed_out: '超时', cancelled: '已取消' };
const JOB_STATUS: Record<string, string> = { draft: '草稿', blocked: '已阻断（未运行）', validating: '校验中', queued: '排队中', running: '运行中', evaluating: '评测中', succeeded: '成功', failed: '失败', cancelled: '已取消', interrupted: '已中断' };
function runText(s?: string) { return RUN_STATUS[s || ''] || s || '未知'; }
function jobText(s?: string) { return JOB_STATUS[s || ''] || s || '未知'; }
function modeText(s?: string) { return s === 'compare' ? '参数对照' : '单次调试'; }
function runClass(s?: string) { return s === 'success' ? 'is-ok' : ['failed', 'timed_out'].includes(s || '') ? 'is-bad' : s === 'cancelled' ? 'is-muted' : 'is-warn'; }
function jobClass(s?: string) { return s === 'succeeded' ? 'is-ok' : ['failed', 'blocked'].includes(s || '') ? 'is-bad' : s === 'cancelled' || s === 'interrupted' ? 'is-muted' : 'is-warn'; }
function asTokens(r: AiLabRun) {
  const u = r.usage || {};
  return u.totalTokens ?? u.total_tokens ?? null;
}

async function loadAll(notify = false) {
  loading.value = true;
  error.value = '';
  allErrors.value = [];
  try {
    // 串行探测：两个接口都会刷新同一份 gateway snapshot，避免并发首次写同一行。
    overview.value = await aiLabApi.getOverview();
    meta.value = await aiLabApi.getMeta();
    initFormDefaults();
    const results = await Promise.allSettled([
      refreshPresets(), refreshRuns(), refreshDatasets(), refreshTraining(), refreshComparisons(),
    ]);
    allErrors.value = results.filter((x) => x.status === 'rejected').map((x: any) => errText(x.reason));
    if (notify) ElMessage.success('AI Lab 已刷新');
  } catch (e) {
    error.value = errText(e, 'AI Lab 加载失败');
  } finally {
    loading.value = false;
  }
}
async function refreshOverviewOnly() {
  try { overview.value = await aiLabApi.getOverview(); } catch { /* 保留已有界面，不把旧值清零 */ }
}
async function refreshPresets() { presets.value = (await aiLabApi.listPresets()).items || []; }
async function refreshRuns() { const r = await aiLabApi.listRuns(200); runs.value = r.items || []; runTotal.value = r.total || 0; }
async function refreshDatasets() { datasets.value = (await aiLabApi.listDatasets()).items || []; }
async function refreshTraining() { training.value = await aiLabApi.getTraining(); }
async function refreshComparisons() { comparisons.value = (await aiLabApi.listComparisons(30)).items || []; }

async function confirmed(message: string, title = '请确认') {
  try { await ElMessageBox.confirm(message, title, { type: 'warning' }); return true; } catch { return false; }
}

// ---------------- 参数调试 ----------------
const debug = reactive({ model: '', systemPrompt: '', userPrompt: '' });
const paramInput = reactive<Record<string, any>>({});
const stopText = ref('');
const presetName = ref('');
const preview = ref<AiLabRequestPreview | null>(null);
const previewError = ref('');

function initParamInputs(force = false) {
  for (const p of meta.value?.parameters || []) {
    if (force || paramInput[p.key] === undefined) paramInput[p.key] = p.default ?? null;
  }
  stopText.value = paramInput.stop ? (Array.isArray(paramInput.stop) ? paramInput.stop.join('\n') : String(paramInput.stop)) : '';
  if (force) { paramInput.stop = null; }
}
function initFormDefaults() {
  if (!debug.model && meta.value?.modelIds?.length) debug.model = meta.value.modelIds[0] || '';
  if (!compareForm.model && meta.value?.modelIds?.length) compareForm.model = meta.value.modelIds[0] || '';
  if (!recipeForm.baseModel && meta.value?.modelIds?.length) recipeForm.baseModel = meta.value.modelIds[0] || '';
  initParamInputs(false);
}
function buildParams() {
  const out: Record<string, any> = {};
  for (const p of meta.value?.parameters || []) {
    if (gatewayOnline.value && !p.supported) continue;
    if (p.type === 'strlist') {
      const vals = stopText.value.split(/[\n,，]+/).map((x) => x.trim()).filter(Boolean);
      if (vals.length) out[p.key] = vals;
      continue;
    }
    let v = paramInput[p.key];
    if (v === undefined || v === null || v === '') continue;
    if (p.type === 'int') v = Number(v);
    if (p.type === 'float') v = Number(v);
    if (typeof v === 'number' && Number.isNaN(v)) { throw new Error(p.label + ' 需要数值'); }
    out[p.key] = v;
  }
  return out;
}
function debugPayload() {
  return { model: debug.model.trim(), systemPrompt: debug.systemPrompt, userPrompt: debug.userPrompt, params: buildParams() };
}
async function previewDebug() {
  busy.value = 'preview';
  previewError.value = '';
  try {
    preview.value = await aiLabApi.preview(debugPayload());
    ElMessage.success('已生成最终请求预览（尚未发送）');
  } catch (e) {
    previewError.value = errText(e, '预览失败');
    ElMessage.error(previewError.value);
  } finally { busy.value = ''; }
}
async function savePreset() {
  busy.value = 'preset-save';
  try {
    const name = presetName.value.trim() || ('AI Lab 预设 ' + new Date().toLocaleString());
    const p = await aiLabApi.createPreset({ name, model: debug.model.trim(), systemPrompt: debug.systemPrompt, userPrompt: debug.userPrompt, promptTemplate: '', params: buildParams() });
    await refreshPresets();
    presetName.value = '';
    ElMessage.success('已保存预设：' + p.name);
  } catch (e) { ElMessage.error(errText(e, '保存预设失败')); } finally { busy.value = ''; }
}
function applyPreset(p: AiLabPreset) {
  debug.model = p.model || '';
  debug.systemPrompt = p.systemPrompt || '';
  debug.userPrompt = p.userPrompt || '';
  initParamInputs(true);
  for (const [k, v] of Object.entries(p.params || {})) paramInput[k] = v;
  stopText.value = Array.isArray(paramInput.stop) ? paramInput.stop.join('\n') : (paramInput.stop ? String(paramInput.stop) : '');
  preview.value = null;
  previewError.value = '';
  ElMessage.success('已载入预设：' + p.name);
}
async function deletePreset(p: AiLabPreset) {
  if (!(await confirmed('删除预设“' + p.name + '”？此操作不可恢复。', '删除预设'))) return;
  try { await aiLabApi.deletePreset(p.id); await refreshPresets(); ElMessage.success('预设已删除'); } catch (e) { ElMessage.error(errText(e, '删除预设失败')); }
}
async function startDebugRun() {
  if (!gatewayOnline.value) { ElMessage.warning('本地网关离线或未配置，只允许预览草稿，不能执行。'); return; }
  busy.value = 'run';
  try {
    const r = await aiLabApi.createRun(debugPayload());
    ElMessage.success('调试运行已提交，状态以服务端记录为准');
    await refreshRuns(); selectedRun.value = await aiLabApi.getRun(r.id); await refreshOverviewOnly();
    setTab('runs');
  } catch (e) { ElMessage.error(errText(e, '发起调试失败')); } finally { busy.value = ''; }
}

// ---------------- 对照实验 ----------------
interface CompareSetDraft { label: string; paramsJson: string }
const compareForm = reactive<{ name: string; model: string; systemPrompt: string; userPrompt: string; sets: CompareSetDraft[] }>({
  name: '', model: '', systemPrompt: '', userPrompt: '',
  sets: [{ label: 'A', paramsJson: '{\n  "temperature": 0.2\n}' }, { label: 'B', paramsJson: '{\n  "temperature": 0.9\n}' }],
});
function addCompareSet() {
  compareForm.sets.push({ label: '组 ' + (compareForm.sets.length + 1), paramsJson: '{}' });
}
function removeCompareSet(i: number) { if (compareForm.sets.length > 2) compareForm.sets.splice(i, 1); }
function parseCompareSets() {
  return compareForm.sets.map((s) => {
    let obj: any;
    try { obj = JSON.parse(s.paramsJson || '{}'); } catch { throw new Error('参数组 ' + s.label + ' 的 JSON 不合法'); }
    if (obj === null || typeof obj !== 'object' || Array.isArray(obj)) throw new Error('参数组 ' + s.label + ' 必须是 JSON 对象');
    return { label: s.label.trim() || '未命名', params: obj };
  });
}
async function startComparison() {
  try {
    const payload = { name: compareForm.name || undefined, model: compareForm.model.trim(), systemPrompt: compareForm.systemPrompt, userPrompt: compareForm.userPrompt, sets: parseCompareSets() };
    const res = await aiLabApi.createComparison(payload);
    await refreshComparisons();
    ElMessage.success('对照已提交：' + res.comparison.groupKey);
  } catch (e) { ElMessage.error(errText(e, '发起对照失败')); }
}
async function cancelComparison(item: AiLabComparisonItem) {
  if (!(await confirmed('取消这次对照实验及其排队中的运行？成功/已结束的运行不会被改写状态。', '取消对照'))) return;
  try { await aiLabApi.cancelComparison(item.comparison.groupKey); await refreshComparisons(); ElMessage.success('已记录取消请求'); } catch (e) { ElMessage.error(errText(e, '取消失败')); }
}
async function pickWinner(item: AiLabComparisonItem, run: AiLabRun) {
  if (!(await confirmed('将运行 #' + run.id + ' 设为对照赢家并保存为参数预设？', '保存赢家预设'))) return;
  try { const p = await aiLabApi.pickWinner(item.comparison.groupKey, run.id); await refreshComparisons(); await refreshPresets(); await refreshOverviewOnly(); ElMessage.success('赢家已保存为预设：' + p.name); } catch (e) { ElMessage.error(errText(e, '保存赢家失败')); }
}

// ---------------- 数据集 ----------------
const dsForm = reactive({ name: '', description: '', format: 'txt', content: '' });
const datasetDetail = ref<AiLabDatasetDetail | null>(null);
const datasetContent = ref('');
function resetDatasetForm() { dsForm.name = ''; dsForm.description = ''; dsForm.content = ''; }
async function createDataset() {
  busy.value = 'dataset-create';
  try {
    const res = await aiLabApi.createDataset({ name: dsForm.name, description: dsForm.description, format: dsForm.format, content: dsForm.content });
    await refreshDatasets(); await viewDataset(res.dataset.id); resetDatasetForm();
    ElMessage.success('数据集已保存：版本 v' + res.version.version);
  } catch (e) { ElMessage.error(errText(e, '创建数据集失败')); } finally { busy.value = ''; }
}
async function viewDataset(id: number) { try { datasetDetail.value = await aiLabApi.getDataset(id); datasetContent.value = ''; } catch (e) { ElMessage.error(errText(e, '读取数据集失败')); } }
async function appendDatasetVersion() {
  const d = datasetDetail.value?.dataset;
  if (!d) return;
  busy.value = 'dataset-append';
  try {
    const res = await aiLabApi.addDatasetVersion(d.id, { content: datasetContent.value });
    await refreshDatasets(); await viewDataset(d.id); ElMessage.success('已追加不可变版本 v' + res.version.version);
  } catch (e) { ElMessage.error(errText(e, '追加版本失败')); } finally { busy.value = ''; }
}
async function deleteDataset(d: AiLabDataset) {
  if (!(await confirmed('删除数据集“' + d.name + '”及其所有版本？有训练配方引用时服务端会拒绝。', '删除数据集'))) return;
  try { await aiLabApi.deleteDataset(d.id); datasetDetail.value = null; await refreshDatasets(); ElMessage.success('数据集已删除'); } catch (e) { ElMessage.error(errText(e, '删除数据集失败')); }
}

// ---------------- 训练任务 ----------------
const TRAINER_DEFAULT_JSON = JSON.stringify({ rank: 16, alpha: 32, learning_rate: 0.0002, epochs: 3, max_seq_len: 1024, batch_size: 1, gradient_accumulation: 8, warmup_ratio: 0.03, dropout: 0.05, quantization_bits: 4 }, null, 2);
const recipeForm = reactive<{ name: string; method: string; baseModel: string; datasetId: number | null; paramsJson: string; notes: string }>({
  name: '', method: 'lora', baseModel: '', datasetId: null, paramsJson: TRAINER_DEFAULT_JSON, notes: '',
});
function datasetById(id: number | null) { return datasets.value.find((x) => x.dataset.id === id) || null; }
async function createRecipe() {
  busy.value = 'recipe-create';
  try {
    let params: any;
    try { params = JSON.parse(recipeForm.paramsJson || '{}'); } catch { throw new Error('训练参数 JSON 不合法'); }
    if (params === null || typeof params !== 'object' || Array.isArray(params)) throw new Error('训练参数必须是 JSON 对象');
    const payload: any = { name: recipeForm.name, method: recipeForm.method, baseModel: recipeForm.baseModel, datasetId: recipeForm.datasetId, params, notes: recipeForm.notes };
    const r = await aiLabApi.createRecipe(payload);
    await refreshTraining();
    recipeForm.name = ''; recipeForm.notes = '';
    ElMessage.success('训练配方草稿已保存：' + r.name);
  } catch (e) { ElMessage.error(errText(e, '保存训练配方失败')); } finally { busy.value = ''; }
}
async function submitTraining(r: any) {
  if (!(await confirmed('提交训练配方“' + r.name + '”的门禁检查。无可用训练器时会明确记录 blocked，不会伪造成运行中。继续？', '提交训练'))) return;
  busy.value = 'training-' + r.id;
  try { const j = await aiLabApi.createTrainingJob(r.id); await refreshTraining(); if (j.status === 'queued') await pollTraining(j.id); await refreshOverviewOnly(); ElMessage.success(j.status === 'blocked' ? '训练器不可用：已如实记录 blocked（未运行）' : '训练任务已排队，状态与评测以服务端记录为准'); }
  catch (e) { ElMessage.error(errText(e, '提交训练失败')); } finally { busy.value = ''; }
}
async function cancelTraining(job: AiLabTrainingJob) {
  if (!(await confirmed('取消这个训练任务？', '取消训练任务'))) return;
  try { await aiLabApi.cancelTrainingJob(job.id); await refreshTraining(); ElMessage.success('已记录取消请求'); } catch (e) { ElMessage.error(errText(e, '取消训练失败')); }
}

async function pollTraining(jobId: number) {
  for (let i = 0; i < 12; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 500));
    try { await refreshTraining(); } catch { return; }
    const current = training.value?.jobs?.find((x) => x.id === jobId);
    if (!current || !['validating', 'queued', 'running', 'evaluating'].includes(current.status)) break;
  }
  await refreshOverviewOnly();
}

async function retryTraining(job: AiLabTrainingJob) {
  if (!(await confirmed('重试这个训练任务？会从已有数据集版本重新执行受控测试流程（再次尝试），不会复用伪成功状态。', '重试训练任务'))) return;
  busy.value = 'training-retry-' + job.id;
  try {
    await aiLabApi.retryTrainingJob(job.id);
    await refreshTraining();
    await pollTraining(job.id);
    await refreshOverviewOnly();
    ElMessage.success('训练任务已重新排队，以服务端最新状态为准');
  } catch (e) { ElMessage.error(errText(e, '重试训练失败')); } finally { busy.value = ''; }
}

async function publishAdapter(job: AiLabTrainingJob) {
  if (!(await confirmed('将这个通过留出评测的候选发布为受控测试适配器？只会登记到 AI Lab 注册表，不会加载或更改真实网关模型，可一键回滚。', '发布受控测试适配器'))) return;
  busy.value = 'training-publish-' + job.id;
  try {
    const a = await aiLabApi.publishTrainingAdapter(job.id);
    await refreshTraining();
    await refreshOverviewOnly();
    ElMessage.success('已发布受控测试适配器：' + a.name + '（仅 AI Lab 注册表）');
  } catch (e) { ElMessage.error(errText(e, '发布适配器失败')); } finally { busy.value = ''; }
}

async function rollbackAdapter(a: AiLabAdapter) {
  if (!(await confirmed('一键回滚适配器“' + a.name + '”？它会不再启用，并记录 rolledBackAt；不会修改真实网关模型。', '回滚受控测试适配器'))) return;
  busy.value = 'adapter-rollback-' + a.id;
  try {
    await aiLabApi.rollbackTrainingAdapter(a.id);
    await refreshTraining();
    await refreshOverviewOnly();
    ElMessage.success('已回滚发布：适配器不再启用');
  } catch (e) { ElMessage.error(errText(e, '回滚适配器失败')); } finally { busy.value = ''; }
}

// ---------------- 运行记录 ----------------
const selectedRun = ref<AiLabRun | null>(null);
const runFilterStatus = ref('');
const runQuery = ref('');
const filteredRuns = computed(() => runs.value.filter((r) => {
  if (runFilterStatus.value && r.status !== runFilterStatus.value) return false;
  const q = runQuery.value.trim().toLowerCase();
  if (!q) return true;
  return [r.label, r.userPrompt, r.model, r.status, r.answer, '#' + r.id].some((x) => String(x || '').toLowerCase().includes(q));
}));
function showRun(r: AiLabRun) { selectedRun.value = r; }
async function refreshSelectedRun() {
  if (!selectedRun.value) return;
  try { selectedRun.value = await aiLabApi.getRun(selectedRun.value.id); } catch (e) { ElMessage.error(errText(e, '刷新运行失败')); }
}
async function cancelLabRun(r: AiLabRun) {
  if (!(await confirmed('取消运行 #' + r.id + '？系统会记录取消请求；不会自动重试。', '取消运行'))) return;
  try { const res = await aiLabApi.cancelRun(r.id); await refreshRuns(); selectedRun.value = res.run; await refreshComparisons(); ElMessage.success('已记录取消请求'); } catch (e) { ElMessage.error(errText(e, '取消运行失败')); }
}

onMounted(async () => { await loadAll(); });
</script>

<template>
  <div class="ailab-page">
    <aside class="ailab-side">
      <div class="ailab-side-title">
        <div class="ailab-kicker">ADMIN · LOCAL AI LAB</div>
        <strong>AI Lab 本地实验台</strong>
        <p>真实探测 · 参数草稿 · 数据与训练门禁</p>
      </div>
      <nav class="ailab-nav" aria-label="AI Lab 导航">
        <button v-for="(t, i) in TABS" :key="t.key" class="ailab-navbtn" :class="{ 'is-active': activeTab === t.key }" :aria-current="activeTab === t.key ? 'page' : undefined" @click="setTab(t.key)">
          <span class="ailab-navno">{{ String(i + 1).padStart(2, '0') }}</span><span>{{ t.label }}</span>
        </button>
      </nav>
      <div class="ailab-side-links">
        <button class="ailab-textlink" @click="goDiagnostics">旧网关原始诊断 →</button>
        <button class="ailab-textlink" @click="goLearn">AI 学习中心 →</button>
      </div>
      <p class="ailab-side-note">仅管理员。所有预设、运行、数据集、配方、任务与适配器记录都落在 Self 数据库；未记录的字段不会伪装成 0。</p>
    </aside>

    <main class="ailab-main">
      <header class="ailab-head">
        <div>
          <h1>AI Lab 本地模型实验台</h1>
          <p>先看真实网关声明，再做参数草稿、对照与训练门禁；离线不会创建成功的假记录。</p>
        </div>
        <div class="ailab-head-actions">
          <span class="ailab-pill" :class="gatewayStateClass">{{ gatewayStateText }}</span>
          <el-button size="small" :loading="loading" @click="loadAll(true)">刷新全部</el-button>
        </div>
      </header>

      <div v-if="error" class="ailab-error" role="alert">
        <strong>AI Lab 暂时加载失败</strong><p>{{ error }}</p>
        <el-button size="small" @click="loadAll()">重试</el-button>
      </div>
      <div v-else-if="loading && !overview" class="ailab-loading">正在读取真实网关状态与实验记录…</div>

      <template v-if="overview && meta">
        <div class="ailab-banner" :class="gatewayOnline ? 'is-ok' : 'is-warn'">
          <strong>{{ gatewayOnline ? '本地网关在线' : '本地网关不可执行' }}</strong>
          <span>{{ gateway?.reason || '尚未探测' }}</span>
          <span v-if="gateway?.lastOnlineAt" class="ailab-banner-meta">上次在线：{{ gateway.lastOnlineAt }}</span>
        </div>
        <div v-if="allErrors.length" class="ailab-warn">部分列表加载失败：{{ allErrors.join('；') }}</div>

        <div class="ailab-scroll">
          <!-- 概览 -->
          <section v-if="activeTab === 'overview'" class="ailab-view" aria-label="AI Lab 概览">
            <div class="ailab-panel">
              <div class="ailab-panel-head"><div><h2>实验台状态</h2><p>所有数字来自当前账号的 Self 数据；网关是否在线来自刚刚的探测。</p></div><el-button size="small" :loading="loading" @click="loadAll(true)">刷新</el-button></div>
              <div class="ailab-stats">
                <button v-for="c in countCards" :key="c.key" class="ailab-stat" @click="setTab(c.tab)">
                  <span>{{ c.label }}</span><strong>{{ overview.counts[c.key] || 0 }}</strong><small>{{ c.hint }} →</small>
                </button>
              </div>
              <div class="ailab-two">
                <div class="ailab-card">
                  <h3>网关与训练门禁</h3>
                  <p><span class="ailab-pill" :class="gatewayStateClass">{{ gatewayStateText }}</span> {{ gateway?.reason || '未提供原因' }}</p>
                  <p v-if="!gatewayOnline" class="ailab-muted">离线边界：可编辑/保存参数预设、数据集版本和训练配方草稿；不会提交运行、不会新建伪成功记录。</p>
                  <p><strong>训练器：</strong>{{ training?.trainer?.available ? '已声明可用' : '不可用（不会创建运行中任务）' }}</p>
                  <p class="ailab-muted">{{ training?.trainer?.reason || overview.trainer?.reason }}</p>
                </div>
                <div class="ailab-card">
                  <h3>从这里开始</h3>
                  <ul class="ailab-guide">
                    <li><button class="ailab-textlink" @click="setTab('models')">模型 / 调模</button>：查看网关真实返回的模型 id 与参数支持。</li>
                    <li><button class="ailab-textlink" @click="setTab('debug')">参数调试</button>：先看最终请求预览，再决定是否发起单次运行或保存预设。</li>
                    <li><button class="ailab-textlink" @click="setTab('datasets')">数据集 → 训练配方 → 训练门禁</button>：离线也可以保存草稿与不可变版本。</li>
                    <li><button class="ailab-textlink" @click="setTab('compare')">评测对比</button>：在网关在线时用受控对照比较参数效果并保存赢家预设。</li>
                  </ul>
                </div>
              </div>
            </div>

            <div class="ailab-panel">
              <div class="ailab-panel-head"><div><h2>最近运行</h2><p>来自本项目当前账号的 AI Lab 运行记录；没有记录就显示空状态。</p></div><el-button size="small" @click="setTab('runs')">全部运行 →</el-button></div>
              <div v-if="!overview.recentRuns.length" class="ailab-empty">还没有 AI Lab 运行。网关离线时不会创建伪运行。</div>
              <div v-for="r in overview.recentRuns" :key="r.id" class="ailab-listrow" @click="showRun(r); setTab('runs')">
                <span class="ailab-pill" :class="runClass(r.status)">{{ runText(r.status) }}</span>
                <strong>#{{ r.id }}</strong><span>{{ modeText(r.mode) }}</span>
                <span class="ailab-muted">{{ shortText(r.userPrompt, 65) }}</span>
                <span class="ailab-muted">{{ r.createdAt }}</span>
                <span>{{ r.latencyMs || 0 }} ms</span>
              </div>
            </div>

            <details class="ailab-details">
              <summary>诊断折叠：旧本地网关原始页与历史入口</summary>
              <p>原始 API 测试页面仍以只读诊断入口保留在 <code>/local-ai/api</code>；它走旧网关代理，失败是真实失败，不参与 AI Lab 记录。</p>
              <el-button size="small" @click="goDiagnostics">打开旧网关原始诊断</el-button>
            </details>
          </section>

          <!-- 模型 / 调模 -->
          <section v-if="activeTab === 'models'" class="ailab-view" aria-label="模型与调模">
            <div class="ailab-panel">
              <div class="ailab-panel-head"><div><h2>模型 / 调模</h2><p>只展示网关通过 /v1/models、/props 真实返回的模型和参数支持；不从模型名称猜测能力。</p></div></div>
              <div v-if="!gatewayOnline" class="ailab-empty">
                网关当前不可用，因此无法确认已加载模型。<br />
                可编辑的参数范围只是下方“离线草稿”，不代表网关声明支持。恢复在线后刷新本页再查看真实模型。
              </div>
              <div v-if="meta.modelIds.length" class="ailab-chips">
                <code v-for="id in meta.modelIds" :key="id" class="ailab-chip">{{ id }}</code>
              </div>
              <div v-else class="ailab-empty">没有可确认的已加载模型（模型列表为空）。</div>
              <div class="ailab-two">
                <div class="ailab-card">
                  <h3>网关声明的参数支持（{{ gatewaySupportKeys.length }}）</h3>
                  <p v-if="!gatewaySupportKeys.length" class="ailab-muted">没有收到网关参数 schema。参数调试里看到的是离线草稿范围，不是声明支持。</p>
                  <ul v-else class="ailab-simplelist"><li v-for="k in gatewaySupportKeys" :key="k"><code>{{ k }}</code></li></ul>
                  <p class="ailab-muted" v-if="meta.gateway?.schema?.nCtx">真实 n_ctx：{{ meta.gateway.schema.nCtx }}（来源：{{ meta.gateway.schema.source || '网关 /props' }}）</p>
                </div>
                <div class="ailab-card">
                  <h3>模型管理与资源</h3>
                  <p>没有发出任何模型载入、卸载或重启请求；当前网关未向 Self 声明可验证的管理接口，不能确认影响范围，因此不显示会执行的按钮。</p>
                  <p class="ailab-muted">资源占用估算缺失时显示“未提供”，不会编造显存/速度数字。需要网关的真实模型信息后才会显示。</p>
                </div>
              </div>
              <details v-if="gateway?.schema" class="ailab-details">
                <summary>网关 schema 原始快照</summary><pre>{{ pretty(gateway.schema) }}</pre>
              </details>
            </div>
          </section>

          <!-- 参数调试 -->
          <section v-if="activeTab === 'debug'" class="ailab-view" aria-label="参数调试">
            <div class="ailab-panel">
              <div class="ailab-panel-head"><div><h2>参数调试</h2><p>左边是草稿，右边只是最终请求预览，均未发送；只有点击运行才可能产生真实记录。网关离线时运行按钮禁用。</p></div></div>
              <div class="ailab-debuggrid">
                <div>
                  <div class="ailab-field"><span>模型 id</span><el-input v-model="debug.model" placeholder="来自网关 /v1/models；离线可填草稿 id" /></div>
                  <div class="ailab-field"><span>系统提示词（独立）</span><el-input v-model="debug.systemPrompt" type="textarea" :rows="3" placeholder="可为空；与用户提示词分开编辑" /></div>
                  <div class="ailab-field"><span>用户提示词</span><el-input v-model="debug.userPrompt" type="textarea" :rows="5" placeholder="请输入本次要发送的内容" /></div>
                  <details class="ailab-details" open>
                    <summary>参数草稿（{{ meta.parameters.length }} 项，每项有范围与风险说明）</summary>
                    <div class="ailab-paramgrid">
                      <div v-for="p in meta.parameters" :key="p.key" class="ailab-paramcard" :class="{ 'is-unsupported': gatewayOnline && !p.supported }">
                        <div class="ailab-paramhead"><strong>{{ p.label }}</strong><code>{{ p.key }}</code><span class="ailab-pill" :class="p.supported ? 'is-ok' : 'is-muted'">{{ p.supported ? '网关已声明' : (gatewayOnline ? '未声明 · 禁用' : '离线草稿') }}</span></div>
                        <el-input v-if="p.type === 'strlist'" v-model="stopText" size="small" placeholder="用逗号或换行分隔；最多 4 条" />
                        <el-input-number v-else v-model="paramInput[p.key]" size="small" :controls="false" :min="p.min" :max="p.max" :step="p.step || 1" :disabled="gatewayOnline && !p.supported" />
                        <p><b>是什么：</b>{{ p.what }}</p>
                        <p><b>调高 / 调低：</b>{{ p.direction }}</p>
                        <p class="ailab-muted"><b>范围：</b>{{ p.min }}–{{ p.max }} · {{ p.guide }}</p>
                        <p class="ailab-risk"><b>风险：</b>{{ p.risk }}</p>
                      </div>
                    </div>
                  </details>
                  <div class="ailab-actions">
                    <el-button :loading="busy === 'preview'" @click="previewDebug">预览最终请求</el-button>
                    <el-button type="primary" :loading="busy === 'run'" :disabled="!gatewayOnline" @click="startDebugRun">开始单次调试</el-button>
                  </div>
                  <div class="ailab-savepreset"><el-input v-model="presetName" placeholder="预设名称（可空）" /><el-button :loading="busy === 'preset-save'" @click="savePreset">保存为预设</el-button></div>
                  <details class="ailab-details" v-if="presets.length">
                    <summary>我的预设（{{ presets.length }}）</summary>
                    <div v-for="p in presets" :key="p.id" class="ailab-listrow">
                      <strong>{{ p.name }}</strong><span class="ailab-muted">{{ p.model }}</span><span class="ailab-muted">{{ p.updatedAt || p.createdAt }}</span>
                      <el-button size="small" @click="applyPreset(p)">载入</el-button>
                      <el-button size="small" text type="danger" @click="deletePreset(p)">删除</el-button>
                    </div>
                  </details>
                </div>
                <div class="ailab-previewpane">
                  <h3>最终请求预览</h3>
                  <div v-if="previewError" class="ailab-error"><p>{{ previewError }}</p></div>
                  <div v-else-if="!preview" class="ailab-empty">点击“预览最终请求”查看会话消息、继承后的参数、上下文粗估和截断警告。这里不会发送。</div>
                  <template v-else>
                    <p class="ailab-pills"><span class="ailab-pill">尚未发送</span><span class="ailab-pill">继承 {{ Object.keys(preview.params || {}).length }} 个参数</span><span class="ailab-pill" :class="preview.estimates.willTruncate ? 'is-warn' : 'is-ok'">粗估 {{ preview.estimates.promptTokens }} token</span></p>
                    <p class="ailab-muted">上下文预算 {{ preview.estimates.contextWindow }} · 预留输出 {{ preview.estimates.reservedOutputTokens }} · {{ preview.estimates.method }} · {{ preview.estimates.willTruncate ? '将截断' : '不截断' }}</p>
                    <div v-for="(w, i) in preview.warnings" :key="i" class="ailab-warn">{{ w }}</div>
                    <details class="ailab-details" open><summary>requestBody（最终发送）</summary><pre>{{ pretty(preview.requestBody) }}</pre></details>
                    <details class="ailab-details" open><summary>最终消息（{{ preview.messages.length }} 条）</summary><div v-for="(m, i) in preview.messages" :key="i" class="ailab-msg"><strong>{{ m.role }}</strong><pre>{{ m.content }}</pre></div></details>
                  </template>
                </div>
              </div>
            </div>
          </section>

          <!-- 数据集 -->
          <section v-if="activeTab === 'datasets'" class="ailab-view" aria-label="AI Lab 数据集">
            <div class="ailab-panel">
              <div class="ailab-panel-head"><div><h2>数据集与不可变版本</h2><p>支持 txt / md（空行分条）、chat（每行 messages 数组）、instruct（每行 instruction/output）。重复与超长会提示；保存即可离线使用。</p></div><el-button size="small" @click="refreshDatasets()">刷新</el-button></div>
              <div class="ailab-two">
                <div class="ailab-card">
                  <h3>新建数据集（v1）</h3>
                  <div class="ailab-field"><span>名称</span><el-input v-model="dsForm.name" placeholder="例如：客服对话样例" /></div>
                  <div class="ailab-field"><span>格式</span>
                    <el-select v-model="dsForm.format" style="width: 160px"><el-option label="txt" value="txt" /><el-option label="md" value="md" /><el-option label="chat" value="chat" /><el-option label="instruct" value="instruct" /></el-select>
                  </div>
                  <div class="ailab-field"><span>说明（可选）</span><el-input v-model="dsForm.description" placeholder="来源、用途、版本变化" /></div>
                  <div class="ailab-field"><span>内容</span><el-input v-model="dsForm.content" type="textarea" :rows="6" placeholder="粘贴内容；txt/md 用空行分条；chat/instruct 每行一个 JSON 对象" /></div>
                  <el-button type="primary" :loading="busy === 'dataset-create'" @click="createDataset">保存数据集</el-button>
                  <p class="ailab-muted">未做无依据的清洗；只做可见的格式校验、去重、长样例警告与 train/valid/test 划分估算。校验后才会保存为可训练版本。</p>
                </div>
                <div class="ailab-card">
                  <h3>我的数据集（{{ datasets.length }}）</h3>
                  <div v-if="!datasets.length" class="ailab-empty">还没有数据集。</div>
                  <div v-for="item in datasets" :key="item.dataset.id" class="ailab-listrow">
                    <strong>{{ item.dataset.name }}</strong><span class="ailab-pill is-muted">{{ item.dataset.format }} · v{{ item.dataset.latestVersion }}</span>
                    <span class="ailab-muted">{{ item.latest?.itemCount || 0 }} 条 · {{ item.latest?.totalChars || 0 }} 字</span>
                    <el-button size="small" @click="viewDataset(item.dataset.id)">查看版本</el-button>
                    <el-button size="small" text type="danger" @click="deleteDataset(item.dataset)">删除</el-button>
                  </div>
                </div>
              </div>
              <div v-if="datasetDetail" class="ailab-card">
                <h3>{{ datasetDetail.dataset.name }} · v{{ datasetDetail.dataset.latestVersion }} · {{ datasetDetail.dataset.format }}</h3>
                <p class="ailab-muted">内容哈希 {{ datasetDetail.latest?.contentHash || '未提供' }} · 状态 {{ datasetDetail.latest?.status || '未提供' }}</p>
                <div v-for="v in datasetDetail.versions" :key="v.id" class="ailab-version">
                  <div class="ailab-listrow"><strong>v{{ v.version }}</strong><span class="ailab-pill is-ok">{{ v.status }}</span><span>{{ v.itemCount }} 条</span><span>{{ v.totalChars }} 字 · 约 {{ v.tokenEstimate || '未提供' }} token</span><span class="ailab-muted">{{ v.createdAt }}</span></div>
                  <div v-for="(w, i) in v.warnings || []" :key="i" class="ailab-warn">{{ w }}</div>
                  <p class="ailab-muted">划分：{{ pretty(v.stats?.splits) }} · 原始 {{ v.stats?.rawItems ?? '未提供' }} 条 · 重复 {{ v.stats?.duplicateCount ?? '未提供' }} 条</p>
                  <details v-if="v.items?.length" class="ailab-details"><summary>样例预览（前 {{ v.itemsShown || v.items.length }} 条）</summary><pre>{{ pretty(v.items) }}</pre></details>
                </div>
                <details v-if="datasetDetail.latest?.items?.length" class="ailab-details"><summary>最新版样例全文</summary><pre>{{ pretty(datasetDetail.latest.items) }}</pre></details>
                <div class="ailab-field"><span>追加新版本（内容变化才需要）</span><el-input v-model="datasetContent" type="textarea" :rows="4" placeholder="粘贴新版本内容；旧版本不可修改" /><el-button :loading="busy === 'dataset-append'" @click="appendDatasetVersion">保存为新版本</el-button></div>
              </div>
            </div>
          </section>

          <!-- 训练任务 -->
          <section v-if="activeTab === 'training'" class="ailab-view" aria-label="AI Lab 训练任务">
            <div class="ailab-panel">
              <div class="ailab-panel-head"><div><h2>训练任务（真实门禁）</h2><p>显式开启受控测试 trainer 时可以演练：数据校验 → 受控训练 → checkpoint → 留出评测 → 发布 / 回滚。它不执行真实 GPU 训练，评测为合成值，不代表模型质量。</p></div><el-button size="small" @click="refreshTraining()">刷新</el-button></div>
              <div class="ailab-error" v-if="!training?.trainer?.available"><strong>训练器不可用</strong><p>{{ training?.trainer?.reason || '未提供原因' }}</p></div>
              <div class="ailab-warn" v-else-if="training?.trainer?.isTest"><strong>受控测试 trainer 已启用（仅流程验收）</strong><p>{{ training?.trainer?.reason }}</p><p>发布的适配器只登记在 AI Lab 注册表，不加载到模型网关；可一键回滚。</p></div>
              <div class="ailab-two">
                <div class="ailab-card">
                  <h3>新建 LoRA / QLoRA 配方草稿</h3>
                  <div class="ailab-field"><span>配方名称</span><el-input v-model="recipeForm.name" placeholder="例如：客服问答 LoRA v1" /></div>
                  <div class="ailab-field"><span>方法</span><el-select v-model="recipeForm.method" style="width: 160px"><el-option label="LoRA" value="lora" /><el-option label="QLoRA" value="qlora" /></el-select></div>
                  <div class="ailab-field"><span>基础模型（可为草稿）</span><el-input v-model="recipeForm.baseModel" placeholder="建议用网关真实 model id；离线可保留草稿" /></div>
                  <div class="ailab-field"><span>数据集</span>
                    <el-select v-model="recipeForm.datasetId" placeholder="选择当前账号的数据集" style="width: 100%"><el-option v-for="item in datasets" :key="item.dataset.id" :label="item.dataset.name + ' · v' + item.dataset.latestVersion" :value="item.dataset.id" /></el-select>
                  </div>
                  <p class="ailab-muted">将使用所选数据集的最新版本：{{ datasetById(recipeForm.datasetId)?.dataset?.latestVersion ?? '未选择' }}。没有留出集的数据集会在评测阶段失败并说明原因。</p>
                  <div class="ailab-field"><span>训练参数（JSON；范围由 /training 的 trainer.state 提供）</span><el-input v-model="recipeForm.paramsJson" type="textarea" :rows="8" /></div>
                  <div class="ailab-field"><span>备注（可选）</span><el-input v-model="recipeForm.notes" placeholder="只作为草稿说明，不代表开始训练" /></div>
                  <el-button type="primary" :loading="busy === 'recipe-create'" @click="createRecipe">保存训练配方草稿</el-button>
                </div>
                <div class="ailab-card">
                  <h3>训练配方（{{ training?.recipes?.length || 0 }}）</h3>
                  <div v-if="!training?.recipes?.length" class="ailab-empty">还没有训练配方草稿。</div>
                  <div v-for="r in training?.recipes || []" :key="r.id" class="ailab-recipe">
                    <div class="ailab-listrow"><strong>{{ r.name }}</strong><span class="ailab-pill is-muted">{{ r.method }} · v{{ r.datasetVersion }}</span><span class="ailab-muted">{{ r.baseModel || '未填写模型' }}</span></div>
                    <p class="ailab-muted">数据集 #{{ r.datasetId }} · {{ pretty(r.params) }}</p>
                    <el-button size="small" :loading="busy === 'training-' + r.id" @click="submitTraining(r)">提交训练门禁检查</el-button>
                  </div>
                </div>
              </div>
              <div class="ailab-card">
                <h3>训练任务（{{ training?.jobs?.length || 0 }}）</h3>
                <div v-if="!training?.jobs?.length" class="ailab-empty">还没有训练任务；没有训练器时提交只会得到 blocked 的真实门禁日志。</div>
                <div v-for="j in training?.jobs || []" :key="j.id" class="ailab-job">
                  <div class="ailab-listrow"><strong>#{{ j.id }}</strong><span class="ailab-pill" :class="jobClass(j.status)">{{ jobText(j.status) }}</span><span>配方 #{{ j.recipeId }}</span><span>尝试 {{ j.attempts }} 次</span><span class="ailab-muted">{{ j.createdAt }}</span></div>
                  <p v-if="j.blockedReason" class="ailab-risk">阻断原因：{{ j.blockedReason }}</p>
                  <p v-if="j.error" class="ailab-risk">{{ j.error }}</p>
                  <div v-if="j.progress?.steps?.length" class="ailab-progress">
                    <div v-for="s in j.progress.steps" :key="s.key" class="ailab-step" :class="{ 'is-done': s.status === 'done' }">
                      <div><strong>{{ s.status === 'done' ? '✓' : '…' }} {{ s.title }}</strong> <span class="ailab-pill is-muted">{{ s.status }}</span></div>
                      <p v-if="s.done">{{ s.done }}</p>
                      <p v-if="s.what" class="ailab-muted">做什么：{{ s.what }}</p>
                      <p v-if="s.why" class="ailab-muted">为什么：{{ s.why }}</p>
                      <p v-if="s.next" class="ailab-muted">下一步：{{ s.next }}</p>
                    </div>
                  </div>
                  <div v-if="j.metrics?.evaluation" class="ailab-eval"><strong>留出评测（合成，不代表模型质量）：</strong> {{ j.metrics.evaluation.holdoutCount }} 条 · 基线 {{ j.metrics.evaluation.baseline?.score }} → 候选 {{ j.metrics.evaluation.candidate?.score }} · {{ j.metrics.evaluation.passed ? '通过' : '未通过' }} · {{ j.metrics.evaluation.metricName }}</div>
                  <p v-if="j.checkpointSha256" class="ailab-muted">checkpoint <code>{{ j.checkpointSha256.slice(0, 16) }}…</code> · {{ j.checkpointPath }}</p>
                  <details class="ailab-details"><summary>步骤进度 / 合成评测样例 / 日志 / 指标（真实返回；缺失字段为未提供）</summary><pre>{{ pretty(j.progress) }}</pre><pre>{{ pretty(j.metrics) }}</pre><pre>{{ pretty(j.logs) }}</pre></details>
                  <div class="ailab-actions">
                    <el-button v-if="['queued','running'].includes(j.status)" size="small" @click="cancelTraining(j)">取消训练</el-button>
                    <el-button v-if="['failed','cancelled','interrupted'].includes(j.status)" size="small" :loading="busy === 'training-retry-' + j.id" @click="retryTraining(j)">重试</el-button>
                    <el-button v-if="j.status === 'succeeded'" size="small" type="primary" :loading="busy === 'training-publish-' + j.id" @click="publishAdapter(j)">发布为测试适配器</el-button>
                  </div>
                </div>
              </div>
              <div class="ailab-card">
                <h3>AI Lab 适配器（{{ training?.adapters?.length || 0 }}）</h3>
                <div v-if="!training?.adapters?.length" class="ailab-empty">还没有适配器。只有通过留出评测并在你确认发布后，才会出现受控测试适配器；不会更改真实网关模型。</div>
                <div v-for="a in training?.adapters || []" :key="a.id" class="ailab-job">
                  <div class="ailab-listrow"><strong>{{ a.name }}</strong><span class="ailab-pill" :class="a.isActive ? 'is-ok' : 'is-muted'">{{ a.isActive ? '当前启用' : a.status }}</span><span class="ailab-muted">{{ a.baseModel }}</span><span>任务 #{{ a.trainingJobId || '未提供' }}</span></div>
                  <p v-if="a.checkpointSha256" class="ailab-muted">checkpoint <code>{{ a.checkpointSha256.slice(0, 16) }}…</code></p>
                  <p v-if="a.metrics?.evaluation" class="ailab-muted">合成评测：基线 {{ a.metrics.evaluation.baseline?.score }} → 候选 {{ a.metrics.evaluation.candidate?.score }} · {{ a.metrics.evaluation.passed ? '通过' : '未通过' }} · 仅 AI Lab 注册表，未加载到网关</p>
                  <el-button v-if="a.isActive" size="small" type="danger" plain :loading="busy === 'adapter-rollback-' + a.id" @click="rollbackAdapter(a)">一键回滚</el-button>
                </div>
              </div>
            </div>
          </section>

          <!-- 评测对比 -->
          <section v-if="activeTab === 'compare'" class="ailab-view" aria-label="参数对照">
            <div class="ailab-panel">
              <div class="ailab-panel-head"><div><h2>评测对比</h2><p>2–{{ meta.limits.maxCompareSets }} 组参数在同一提示词上串行运行；结果、用量、错误与赢家都来自真实运行记录。</p></div></div>
              <div class="ailab-card">
                <div class="ailab-field"><span>对照名称</span><el-input v-model="compareForm.name" placeholder="例如：温度 0.2 vs 0.9" /></div>
                <div class="ailab-field"><span>模型 id</span><el-input v-model="compareForm.model" placeholder="网关返回的真实模型 id" /></div>
                <div class="ailab-field"><span>系统提示词</span><el-input v-model="compareForm.systemPrompt" type="textarea" :rows="2" /></div>
                <div class="ailab-field"><span>共同用户提示词</span><el-input v-model="compareForm.userPrompt" type="textarea" :rows="3" placeholder="所有对照共享这一段提示词" /></div>
                <div v-for="(s, i) in compareForm.sets" :key="i" class="ailab-compareset">
                  <el-input v-model="s.label" placeholder="标签" style="width: 130px" />
                  <el-input v-model="s.paramsJson" type="textarea" :rows="2" placeholder="参数 JSON 对象" />
                  <el-button size="small" text type="danger" :disabled="compareForm.sets.length <= 2" @click="removeCompareSet(i)">移除</el-button>
                </div>
                <div class="ailab-actions"><el-button size="small" :disabled="compareForm.sets.length >= meta.limits.maxCompareSets" @click="addCompareSet">＋ 加一组</el-button><el-button type="primary" :disabled="!gatewayOnline" @click="startComparison">发起对照</el-button></div>
                <p v-if="!gatewayOnline" class="ailab-warn">本地网关离线：无法发起对照，也不会创建排队记录或伪结果。让网关在线后刷新再试。</p>
              </div>

              <div class="ailab-panel-head"><div><h2>对照结果（{{ comparisons.length }}）</h2></div><el-button size="small" @click="refreshComparisons()">刷新</el-button></div>
              <div v-if="!comparisons.length" class="ailab-empty">还没有对照实验。</div>
              <div v-for="item in comparisons" :key="item.comparison.groupKey" class="ailab-card">
                <div class="ailab-listrow"><strong>{{ item.comparison.name || '未命名对照' }}</strong><span class="ailab-pill" :class="runClass(item.comparison.status === 'completed' ? 'success' : item.comparison.status)">{{ runText(item.comparison.status) }}</span><span class="ailab-muted">{{ item.comparison.groupKey }}</span><span class="ailab-muted">{{ item.comparison.createdAt }}</span>
                  <el-button v-if="['queued','running'].includes(item.comparison.status)" size="small" @click="cancelComparison(item)">取消对照</el-button>
                </div>
                <div class="ailab-cmpgrid">
                  <div v-for="r in item.runs" :key="r.id" class="ailab-cmpcard">
                    <div><strong>{{ r.label || ('#' + r.id) }}</strong> <span class="ailab-pill" :class="runClass(r.status)">{{ runText(r.status) }}</span></div>
                    <code>{{ pretty(r.params) }}</code>
                    <p class="ailab-muted">耗时 {{ r.latencyMs || 0 }} ms · 输入 {{ r.usage?.promptTokens ?? '未提供' }} / 输出 {{ r.usage?.completionTokens ?? '未提供' }} · token/s {{ r.tokensPerSec ?? '未提供' }}</p>
                    <p v-if="r.error" class="ailab-risk">{{ r.error }}</p>
                    <pre>{{ r.answer || '(无可见输出)' }}</pre>
                    <el-button v-if="r.status === 'success'" size="small" @click="pickWinner(item, r)">设为赢家并保存预设</el-button>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <!-- 运行记录 -->
          <section v-if="activeTab === 'runs'" class="ailab-view" aria-label="AI Lab 运行记录">
            <div class="ailab-panel">
              <div class="ailab-panel-head"><div><h2>运行记录（{{ runTotal }}）</h2><p>单次调试和参数对照都在这里；实际状态、用量与错误来自服务端。</p></div><el-button size="small" @click="refreshRuns()">刷新</el-button></div>
              <div class="ailab-filters">
                <el-select v-model="runFilterStatus" style="width: 150px"><el-option label="全部状态" value="" /><el-option label="排队中" value="queued" /><el-option label="运行中" value="running" /><el-option label="成功" value="success" /><el-option label="失败" value="failed" /><el-option label="超时" value="timed_out" /><el-option label="已取消" value="cancelled" /></el-select>
                <el-input v-model="runQuery" placeholder="搜索标题 / 提示词 / 模型 / 状态" clearable />
                <span class="ailab-muted">显示 {{ filteredRuns.length }} 条</span>
              </div>
              <div v-if="!runs.length" class="ailab-empty">还没有运行记录。网关离线时不会创建伪运行。</div>
              <div v-else-if="!filteredRuns.length" class="ailab-empty">没有匹配的运行记录。</div>
              <div v-for="r in filteredRuns" :key="r.id" class="ailab-runrow" :class="{ 'is-selected': selectedRun?.id === r.id }" @click="showRun(r)">
                <span class="ailab-pill" :class="runClass(r.status)">{{ runText(r.status) }}</span>
                <strong>#{{ r.id }} · {{ modeText(r.mode) }}</strong>
                <span>{{ shortText(r.label || r.userPrompt, 70) }}</span>
                <span class="ailab-muted">{{ r.model }} · {{ r.createdAt }}</span>
                <span>{{ r.latencyMs || 0 }} ms</span><span class="ailab-muted">tokens {{ asTokens(r) ?? '未提供' }}</span>
                <el-button size="small" text @click.stop="showRun(r)">查看</el-button>
              </div>

              <div v-if="selectedRun" class="ailab-card ailab-rundetail">
                <div class="ailab-listrow"><h3>运行 #{{ selectedRun.id }} · {{ modeText(selectedRun.mode) }}</h3><span class="ailab-pill" :class="runClass(selectedRun.status)">{{ runText(selectedRun.status) }}</span><el-button size="small" @click="refreshSelectedRun">刷新这条</el-button><el-button v-if="['queued','running'].includes(selectedRun.status)" size="small" @click="cancelLabRun(selectedRun)">取消运行</el-button></div>
                <p class="ailab-muted">模型 {{ selectedRun.model }} · 创建 {{ selectedRun.createdAt }} · 开始 {{ selectedRun.startedAt || '未提供' }} · 结束 {{ selectedRun.finishedAt || '未提供' }}</p>
                <p>耗时 {{ selectedRun.latencyMs || 0 }} ms · TTFT {{ selectedRun.ttftMs ?? '未提供' }} · 输出速度 {{ selectedRun.tokensPerSec ?? '未提供' }} token/s · finishReason {{ selectedRun.finishReason || '未提供' }}</p>
                <div class="ailab-two">
                  <div><h4>发送的请求</h4><pre>{{ pretty(selectedRun.request) }}</pre></div>
                  <div><h4>结果</h4><p v-if="selectedRun.error" class="ailab-risk">{{ selectedRun.error }}</p><pre>{{ selectedRun.answer || '(无可见输出)' }}</pre><details class="ailab-details"><summary>用量 / 内部推理字段（未返回则显示空）</summary><pre>{{ pretty(selectedRun.usage) }}</pre><pre>{{ selectedRun.reasoning || '未提供' }}</pre></details></div>
                </div>
              </div>
            </div>
          </section>
        </div>
      </template>
    </main>
  </div>
</template>

<style scoped>
.ailab-page { box-sizing: border-box; display: flex; gap: 14px; height: calc(100vh - 88px); height: calc(100dvh - 88px); width: 100%; max-width: 1680px; margin: 0 auto; padding: 16px; overflow: hidden; color: var(--el-text-color-primary); }
.ailab-side { flex: 0 0 214px; display: flex; flex-direction: column; gap: 12px; min-height: 0; overflow-y: auto; padding: 14px; border: 1px solid var(--el-border-color-light); border-radius: 14px; background: var(--el-bg-color); }
.ailab-kicker { color: var(--el-color-primary); font-size: 11px; font-weight: 700; letter-spacing: .08em; }
.ailab-side-title strong { display: block; margin-top: 5px; font-size: 18px; }
.ailab-side-title p { margin: 5px 0 0; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.5; }
.ailab-nav { display: flex; flex-direction: column; gap: 4px; }
.ailab-navbtn { display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 9px; border: 0; border-radius: 8px; background: transparent; color: var(--el-text-color-regular); font-size: 13px; text-align: left; cursor: pointer; }
.ailab-navbtn:hover { background: var(--el-fill-color-light); }
.ailab-navbtn.is-active { background: var(--el-color-primary-light-9); color: var(--el-color-primary); font-weight: 700; }
.ailab-navno { width: 20px; color: var(--el-text-color-placeholder); font-family: monospace; font-size: 11px; }
.ailab-side-links { display: flex; flex-direction: column; gap: 5px; padding-top: 8px; border-top: 1px solid var(--el-border-color-lighter); }
.ailab-textlink { padding: 0; border: 0; background: transparent; color: var(--el-color-primary); font-size: 12px; text-align: left; cursor: pointer; }
.ailab-side-note { margin: 0; color: var(--el-text-color-secondary); font-size: 11px; line-height: 1.6; }
.ailab-main { display: flex; flex: 1 1 auto; flex-direction: column; gap: 9px; min-width: 0; min-height: 0; }
.ailab-head { display: flex; flex: 0 0 auto; align-items: start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.ailab-head h1 { margin: 0; font-size: 22px; line-height: 1.25; }
.ailab-head p { margin: 5px 0 0; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.6; }
.ailab-head-actions { display: flex; align-items: center; gap: 8px; }
.ailab-pill { display: inline-flex; align-items: center; padding: 2px 7px; border: 1px solid var(--el-border-color-light); border-radius: 999px; font-size: 11px; line-height: 1.5; white-space: nowrap; }
.ailab-pill.is-ok { border-color: var(--el-color-success-light-5); background: var(--el-color-success-light-9); color: var(--el-color-success); }
.ailab-pill.is-warn { border-color: var(--el-color-warning-light-5); background: var(--el-color-warning-light-9); color: var(--el-color-warning); }
.ailab-pill.is-bad { border-color: var(--el-color-danger-light-5); background: var(--el-color-danger-light-9); color: var(--el-color-danger); }
.ailab-pill.is-muted { color: var(--el-text-color-secondary); background: var(--el-fill-color-light); }
.ailab-banner { display: flex; flex: 0 0 auto; flex-wrap: wrap; align-items: center; gap: 8px; padding: 8px 11px; border: 1px solid; border-radius: 9px; font-size: 12px; }
.ailab-banner.is-ok { border-color: var(--el-color-success-light-5); background: var(--el-color-success-light-9); }
.ailab-banner.is-warn { border-color: var(--el-color-warning-light-5); background: var(--el-color-warning-light-9); }
.ailab-banner-meta { margin-left: auto; color: var(--el-text-color-secondary); }
.ailab-error, .ailab-warn { padding: 8px 10px; border: 1px solid var(--el-color-danger-light-5); border-radius: 8px; background: var(--el-color-danger-light-9); color: var(--el-color-danger); font-size: 12px; line-height: 1.6; }
.ailab-warn { border-color: var(--el-color-warning-light-5); background: var(--el-color-warning-light-9); color: var(--el-color-warning-dark-2); }
.ailab-error p, .ailab-warn p { margin: 2px 0; }
.ailab-loading, .ailab-empty { padding: 18px; color: var(--el-text-color-secondary); font-size: 13px; line-height: 1.7; text-align: center; }
.ailab-scroll { flex: 1 1 auto; min-height: 0; min-width: 0; overflow-x: hidden; overflow-y: auto; overscroll-behavior: contain; padding-right: 3px; padding-bottom: 20px; scrollbar-width: thin; }
.ailab-view { display: flex; flex-direction: column; gap: 12px; }
.ailab-panel { display: flex; flex-direction: column; gap: 11px; padding: 14px; border: 1px solid var(--el-border-color-light); border-radius: 14px; background: var(--el-bg-color); }
.ailab-panel-head { display: flex; align-items: start; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.ailab-panel-head h2 { margin: 0; font-size: 17px; }
.ailab-panel-head p { margin: 4px 0 0; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.6; }
.ailab-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); gap: 8px; }
.ailab-stat { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 11px; border: 1px solid var(--el-border-color-light); border-radius: 10px; background: var(--el-fill-color-lighter); color: var(--el-text-color-primary); text-align: left; cursor: pointer; }
.ailab-stat:hover { border-color: var(--el-color-primary-light-5); background: var(--el-color-primary-light-9); }
.ailab-stat span { color: var(--el-text-color-secondary); font-size: 12px; }
.ailab-stat strong { font-size: 24px; line-height: 1.2; }
.ailab-stat small { color: var(--el-text-color-secondary); font-size: 11px; }
.ailab-two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.ailab-card { min-width: 0; padding: 12px; border: 1px solid var(--el-border-color-lighter); border-radius: 11px; background: var(--el-bg-color-page); }
.ailab-card h3 { margin: 0 0 7px; font-size: 14px; }
.ailab-card h4 { margin: 0 0 4px; font-size: 13px; }
.ailab-card p { margin: 5px 0; font-size: 12px; line-height: 1.65; }
.ailab-card pre, .ailab-panel pre { max-width: 100%; max-height: 420px; overflow: auto; padding: 9px; border-radius: 8px; background: var(--el-fill-color-dark); color: var(--el-text-color-primary); font-size: 11px; line-height: 1.55; white-space: pre-wrap; overflow-wrap: anywhere; }
.ailab-muted { color: var(--el-text-color-secondary); }
.ailab-risk { color: var(--el-color-danger); }
.ailab-guide { margin: 0; padding-left: 18px; color: var(--el-text-color-regular); font-size: 12px; line-height: 1.8; }
.ailab-guide .ailab-textlink { display: inline; font-size: 12px; }
.ailab-simplelist { margin: 4px 0; padding-left: 18px; font-size: 12px; line-height: 1.7; }
.ailab-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.ailab-chip { padding: 3px 7px; border-radius: 6px; background: var(--el-fill-color-light); font-size: 12px; }
.ailab-listrow { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; min-width: 0; padding: 7px 2px; border-bottom: 1px solid var(--el-border-color-lighter); font-size: 12px; }
.ailab-listrow:last-child { border-bottom: 0; }
.ailab-listrow strong { font-size: 12px; }
.ailab-listrow .el-button { margin-left: 0; }
.ailab-listrow > .el-button:first-of-type { margin-left: auto; }
.ailab-details { border: 1px solid var(--el-border-color-lighter); border-radius: 8px; padding: 8px 10px; }
.ailab-details summary { cursor: pointer; font-size: 12px; font-weight: 600; line-height: 1.6; }
.ailab-details[open] summary { margin-bottom: 5px; }
.ailab-details pre { margin: 5px 0; }
.ailab-field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 9px; font-size: 12px; }
.ailab-field > span { font-weight: 600; }
.ailab-debuggrid { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, .85fr); gap: 14px; align-items: start; }
.ailab-previewpane { min-width: 0; padding: 11px; border: 1px solid var(--el-border-color-lighter); border-radius: 10px; background: var(--el-fill-color-lighter); }
.ailab-previewpane h3 { margin: 0 0 7px; font-size: 14px; }
.ailab-paramgrid { display: grid; grid-template-columns: repeat(auto-fit, minmax(215px, 1fr)); gap: 7px; margin-top: 8px; }
.ailab-paramcard { padding: 8px; border: 1px solid var(--el-border-color-lighter); border-radius: 8px; background: var(--el-bg-color); font-size: 11px; line-height: 1.55; }
.ailab-paramcard.is-unsupported { opacity: .62; }
.ailab-paramhead { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-bottom: 5px; }
.ailab-paramcard p { margin: 3px 0; }
.ailab-actions { display: flex; gap: 8px; flex-wrap: wrap; margin: 9px 0; }
.ailab-savepreset { display: flex; align-items: center; gap: 8px; margin: 7px 0; }
.ailab-pills { display: flex; flex-wrap: wrap; gap: 5px; }
.ailab-msg { margin: 5px 0; padding: 5px 0; border-top: 1px dashed var(--el-border-color); }
.ailab-msg strong { font-size: 11px; text-transform: uppercase; }
.ailab-msg pre { margin: 3px 0 0; }
.ailab-version, .ailab-recipe, .ailab-job, .ailab-compareset { padding: 7px 0; }
.ailab-progress { display: flex; flex-direction: column; gap: 6px; margin: 6px 0 8px; }
.ailab-step { padding: 7px 9px; border-left: 3px solid var(--el-color-warning-light-5); border-radius: 6px; background: var(--el-fill-color-light); }
.ailab-step.is-done { border-left-color: var(--el-color-success-light-5); }
.ailab-step p { margin: 3px 0; }
.ailab-eval { padding: 7px 9px; border: 1px solid var(--el-color-primary-light-7); border-radius: 7px; background: var(--el-color-primary-light-9); font-size: 12px; line-height: 1.6; }
.ailab-compareset { display: grid; grid-template-columns: 130px minmax(0, 1fr) auto; align-items: start; gap: 6px; }
.ailab-compareset > .el-input:first-child { width: 130px; }
.ailab-cmpgrid { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 8px; margin-top: 7px; }
.ailab-cmpcard { min-width: 0; padding: 9px; border: 1px solid var(--el-border-color-lighter); border-radius: 8px; background: var(--el-bg-color); }
.ailab-cmpcard p { margin: 4px 0; font-size: 12px; }
.ailab-cmpcard code { display: block; font-size: 11px; white-space: pre-wrap; }
.ailab-filters { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; }
.ailab-filters .el-input { width: min(340px, 100%); }
.ailab-runrow { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; padding: 8px 6px; border-bottom: 1px solid var(--el-border-color-lighter); border-radius: 7px; font-size: 12px; cursor: pointer; }
.ailab-runrow:hover { background: var(--el-fill-color-light); }
.ailab-runrow.is-selected { background: var(--el-color-primary-light-9); }
.ailab-runrow strong { font-size: 12px; }
.ailab-rundetail { margin-top: 9px; }
@media (max-width: 1000px) {
  .ailab-page { gap: 9px; padding: 10px; }
  .ailab-side { flex-basis: 182px; padding: 10px; }
  .ailab-two, .ailab-debuggrid { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 760px) {
  .ailab-page { flex-direction: column; gap: 8px; padding: 10px; }
  .ailab-side { flex: 0 0 auto; max-height: none; padding: 8px 10px; gap: 7px; overflow: visible; }
  .ailab-side-title p, .ailab-side-note { display: none; }
  .ailab-side-title strong { display: inline; margin-right: 7px; font-size: 15px; }
  .ailab-kicker { display: none; }
  .ailab-side-links { display: none; }
  .ailab-nav { flex-direction: row; flex-wrap: nowrap; overflow-x: auto; gap: 5px; }
  .ailab-navbtn { flex: 0 0 auto; width: auto; padding: 6px 9px; font-size: 12px; }
  .ailab-navno { display: none; }
  .ailab-head h1 { font-size: 18px; }
  .ailab-compareset { grid-template-columns: 1fr; }
  .ailab-paramgrid { grid-template-columns: minmax(0, 1fr); }
}
</style>
