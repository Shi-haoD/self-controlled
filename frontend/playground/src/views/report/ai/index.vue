<script lang="ts" setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';

import { useAccessStore } from '@vben/stores';
import { useRoute } from 'vue-router';

import { message } from 'ant-design-vue';

import { MdPreview } from 'md-editor-v3';
import 'md-editor-v3/lib/style.css';

import type { AiChatPreview } from '#/api/ai/prompt';
import { promptApiErrorMessage } from '#/api/ai/prompt';
import { normalizeReportViewPrefs, viewPreferenceApi } from '#/api/ai/viewPreference';
import type { ReportViewPreferencesState } from '#/api/ai/viewPreference';
import PromptPreviewDialog from '#/components/ai-prompt-preview/PromptPreviewDialog.vue';
import { isPreviewExpired, previewSecondsLeft } from '#/components/ai-prompt-preview/prompt-preview';
import ModelPicker from '#/components/model-picker/index.vue';
import { useAvailableModels } from '#/components/model-picker/use-available-models';
import { requestClient } from '#/api/request';
import { pptApi } from '#/api/ppt';
import type { OctopPromptPreview, OctopWorkflow } from '#/api/ppt';
import { reportApi } from '#/api/report';
import { useAuthStore } from '#/store';
import ReportWorkflowTimeline from './ReportWorkflowTimeline.vue';
import RunTrace from '../../ai/agent/RunTrace.vue';
import { aiPlatformApi } from '#/api/ai/platform';
import type { AiRunDetail, AiRunTrace } from '#/api/ai/platform';
import ReportViewAssistant from './ReportViewAssistant.vue';

const apiBase =
  (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

/**
 * 与 api/ppt.ts 的 currentToken() 取法一致（那边未导出，这里内联复用）：
 * requestClient 只在 axios 拦截器里加 token，裸 fetch 必须自己带。
 */
function currentToken(): string {
  try {
    const t = (useAccessStore() as any)?.accessToken;
    if (t) return t;
  } catch {
    /* ignore */
  }
  return localStorage.getItem('accessToken') || '';
}

const today = new Date();
/** 本地时区的 YYYY-MM-DD（避免 toISOString 的 UTC 偏移） */
const fmt = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

const type = ref('monthly');
const start = ref(fmt(new Date(today.getFullYear(), today.getMonth(), 1)));
const end = ref(fmt(today));
const extra = ref('');
const loading = ref(false);
const result = ref<any>(null);

/* ---------------- 企微周报 ---------------- */
const weeklyLoading = ref(false);
const weeklyText = ref('');
const weeklyPeriod = ref('');
const weeklyByAI = ref(false);
const weeklyAiError = ref('');
const weeklySteps = ref<any[]>([]);
const weeklyFormat = ref<'docx' | 'md' | 'pdf' | 'pptx'>('md');

/* ---------------- 任务执行过程 ---------------- */
const steps = ref<any[]>([]);
const taskStatus = ref('');
const format = ref<'docx' | 'md' | 'pdf' | 'pptx'>('md');
const advOpen = ref(false);
const advSummary = computed(() => {
  const who = octopModel.value || '专家默认';
  return extra.value ? `${who} · 有补充要求` : who;
});
const think = ref(false); // 深度思考（推理模型会先思考，慢）
const FORMATS = [
  { value: 'md', label: 'Markdown' },
  { value: 'docx', label: 'Word' },
  { value: 'pptx', label: 'PPT' },
  { value: 'pdf', label: 'PDF' },
];
const stepTimer = ref<any>(null);

/* ---------------- PPT 模板 / 数据集（生成格式选 PPT 时才用） ---------------- */
const pptTemplates = ref<any[]>([]);
const pptTemplateId = ref<any>(undefined);
const dsList = ref<any[]>([]);
const dsSel = ref<string[]>(['daily_work', 'daily_by_project']);
const pptUploading = ref(false);
const pptOut = ref<any>(null);

function onRightTab(key: string) {
  rightTab.value = key as any;
  if (key === 'steps' && (pptRunning.value || stepsRunning.value)) {
    autoFollow.value = true;
    hasNewSteps.value = false;
    scrollStepsToBottom(false);
  }
  // 点「报告预览」时，如果已有 docId 但还没预览图，自动补拉
  if (key === 'result' && pptOpen.value && pptDocId.value && !pptPages.value.length) {
    void loadDocSlides(pptDocId.value);
  }
}

async function loadDocSlides(id: number) {
  for (let i = 0; i < 4; i++) {
    try {
      const r: any = await pptApi.docSlides(id);
      const pages = r?.pages || r?.images || (r?.slides || []).map((x: any) => x.url || x);
      if (pages?.length) {
        pptPages.value = pages;
        pptPageCount.value = r?.count || pages.length;
        return;
      }
    } catch {
      /* 继续重试 */
    }
    await new Promise((res) => setTimeout(res, 5000));
  }
}

async function loadPptMeta() {
  try {
    const r: any = await requestClient.get('/biz/pptTemplates', { params: { page: 1, pageSize: 100 } });
    const body = r?.data ?? r;
    pptTemplates.value = body?.items ?? body?.rows ?? (Array.isArray(body) ? body : []);
  } catch {
    pptTemplates.value = [];
  }
  try {
    const d: any = await pptApi.datasets();
    dsList.value = Array.isArray(d) ? d : (d?.data ?? []);
  } catch {
    dsList.value = [];
  }
}

async function uploadPptTemplate(ev: Event) {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  pptUploading.value = true;
  try {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('name', file.name.replace(/\.[^.]+$/, ''));
    // 裸 fetch 发 FormData（与 api/ppt.ts 的 upload 一致）：requestClient 默认带
    // Content-Type: application/json（packages/effects/request/.../request-client.ts:62），
    // FormData 会被按 JSON 处理，后端按 multipart 解析直接 422；裸 fetch 由浏览器生成带 boundary 的 header。
    // 路径同 api/ppt.ts：后端只有 /api/v1/ppt/upload（backend/app/api/v1/ppt.py 的 @router.post("/upload")）。
    const resp = await fetch(`${apiBase}/ppt/upload`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${currentToken()}` },
      body: fd,
    });
    if (resp.status === 401) {
      try {
        await useAuthStore().logout();
      } catch {
        /* ignore */
      }
      throw new Error('登录已过期，请重新登录后再上传');
    }
    const body: any = await resp.json().catch(() => ({}));
    if (!resp.ok || body.code !== 0) {
      throw new Error(body?.message || `上传失败 ${resp.status}`);
    }
    const id = body?.data?.id;
    await loadPptMeta();
    if (id) pptTemplateId.value = id;
    message.success('模板已上传');
  } catch (e: any) {
    message.error(e?.message || '上传失败');
  } finally {
    pptUploading.value = false;
    input.value = '';
  }
}

// 执行过程步骤的展开/收起（key 形如 'r0' / 'w2'）
const openStep = ref<Record<string, boolean>>({});
function toggleStep(key: string) {
  openStep.value = { ...openStep.value, [key]: !openStep.value[key] };
}

/** 折叠时的单行预览：取详情第一行，最多 48 字 */
function stepPreview(detail: any) {
  const t = String(detail || '').replace(/\s+/g, ' ').trim();
  return t.length > 48 ? t.slice(0, 48) + '…' : t;
}
/** 详情字数（提示词/数据很长，给个量级提示） */
function detailLen(detail: any) {
  const n = String(detail || '').length;
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k 字` : `${n} 字`;
}
function allStepsOpen() {
  const keys = stepsShown.value.map((_: any, i: number) => stepKeyPrefix.value + i);
  const anyClosed = keys.some((k: string) => !openStep.value[k]);
  const next: Record<string, boolean> = {};
  keys.forEach((k: string) => (next[k] = anyClosed));
  openStep.value = next;
}
async function copyText(t: string, tip = '已复制') {
  try {
    await navigator.clipboard.writeText(String(t || ''));
    message.success(tip);
  } catch {
    message.warning('复制失败，请手动选中复制');
  }
}
function copySteps() {
  const lines = stepsShown.value.map(
    (s: any) => `[${s.at || ''}] ${s.text || ''}${s.detail ? '\n' + String(s.detail) : ''}`,
  );
  copyText(lines.join('\n\n'), '执行过程已复制');
}

const stepIcon = (s: string) =>
  s === 'error' ? '✕' : s === 'warn' ? '!' : s === 'run' ? '◐' : '✓';
const stepClass = (s: string) =>
  s === 'error'
    ? 'text-rose-600'
    : s === 'warn'
      ? 'text-amber-600'
      : s === 'run'
        ? 'text-blue-600 animate-pulse'
        : 'text-emerald-600';

function stopPoll() {
  if (stepTimer.value) {
    clearInterval(stepTimer.value);
    stepTimer.value = null;
  }
}

// 离开页面时停掉轮询，否则定时器仍在后台请求任务状态
onBeforeUnmount(() => {
  stopPoll();
});

/** 轮询任务，onStep 每轮回调，onDone 拿到结果 */
async function pollTask(
  id: string,
  target: typeof steps,
  onDone: (d: any) => void,
  onFail?: (msg: string) => void,
) {
  stopPoll();
  return new Promise<void>((resolve) => {
    stepTimer.value = setInterval(async () => {
      try {
        const d: any = await reportApi.taskGet(id);
        if (d?.steps) target.value = d.steps;
        taskStatus.value = d?.status || '';
        if (d?.status === 'done') {
          stopPoll();
          taskStatus.value = 'done';
          target.value = d.steps || target.value;
          onDone(d);
          resolve();
        } else if (d?.status === 'error' || d?.status === 'missing') {
          stopPoll();
          taskStatus.value = 'error';
          onFail?.(d?.error || '生成失败');
          resolve();
        }
      } catch {
        /* 网络抖动继续轮询 */
      }
    }, 800);
  });
}

async function genWeekly() {
  activeMode.value = 'wecom';
  pptOpen.value = false; // 切到企微周报时收起 PPT 面板，避免覆盖不掉
  rightTab.value = 'steps';
  weeklyLoading.value = true;
  weeklySteps.value = [];
  weeklyText.value = '';
  weeklyDoc.value = null;
  weeklyByAI.value = false;
  weeklyAiError.value = '';
  try {
    const r: any = await reportApi.taskStart({
      mode: 'wecom',
      providerId: providerId.value || undefined,
      model: model.value || undefined,
      format: weeklyFormat.value,
      think: think.value ? 1 : 0,
    });
    await pollTask(
      r.id,
      weeklySteps,
      (d) => {
        weeklyText.value = d.content || '';
        weeklyDoc.value = { ...d, taskId: r.id };
        weeklyPeriod.value = d.period || '';
        weeklyByAI.value = !!d.aiUsed;
        message.success(`已生成（${d.period || ''}）${d.aiUsed ? ' · AI 润色' : ''}`);
        if (weeklyFormat.value !== 'md' && weeklyText.value) {
          void exportText(weeklyFormat.value, weeklyText.value, '企微周报 ' + (d.period || ''));
        } else {
          rightTab.value = 'result';
        }
        void loadHistory(true);
      },
      (m) => {
        weeklyAiError.value = m;
        message.error(m);
      },
    );
  } catch (e: any) {
    message.error(e?.response?.data?.message || '生成失败');
  } finally {
    weeklyLoading.value = false;
  }
}

/** 把纯文本或 markdown 按所选格式导出 */
async function exportText(f: 'docx' | 'pdf' | 'pptx', text: string, title: string) {
  try {
    await reportApi.exportReport({ format: f, template: template.value, title, markdown: text });
    message.success(`已导出 ${f.toUpperCase()}`);
  } catch (e: any) {
    message.error(e?.message || '导出失败');
  }
}

/** 服务端已生成真实文件：直接下载，不再用前端 Markdown 重复导出 */
async function downloadReportFile(d: any): Promise<boolean> {
  const out = d?.output || d || {};
  const url = out.downloadUrl || d?.downloadUrl || '';
  if (!url) return false;
  const name = out.fileName || d?.fileName || ('AI 报告.' + (out.format || d?.format || 'docx'));
  try {
    await pptApi.genDownload(url, name);
    message.success('已下载 ' + name);
    return true;
  } catch (e: any) {
    message.error(e?.message || '下载失败');
    return false;
  }
}

/** 下载当前预览格式；若当前格式不是服务端已生成的格式，则按 Markdown 重新导出 */
async function downloadCurrent() {
  const r: any = result.value;
  if (!r) return;
  const fmt = previewFmt.value;
  if (fmt === 'md') {
    downloadMd();
    return;
  }
  if (r.downloadUrl && String(r.format || '').toLowerCase() === fmt) {
    await downloadReportFile(r);
    return;
  }
  await exportText(fmt as any, r.markdown || '', (r.title || typeLabel.value + '报告') + ' ' + (r.period || ''));
}

async function copyWeekly() {
  try {
    await navigator.clipboard.writeText(weeklyText.value);
    message.success('已复制，可直接粘到企业微信');
  } catch {
    message.error('复制失败，请手动全选复制');
  }
}
const digest = computed(() => (result.value as any)?.digest || (result.value as any)?.brief || {});

/** 按报告类型给出默认区间：述职/年终 = 整年不跨年 */
function rangeOf(k: string): [string, string] {
  const now = new Date();
  const y = now.getFullYear();
  if (k === 'weekly') {
    const dow = (now.getDay() + 6) % 7; // 周一=0
    const mon = new Date(y, now.getMonth(), now.getDate() - dow);
    const sun = new Date(mon.getFullYear(), mon.getMonth(), mon.getDate() + 6);
    return [fmt(mon), fmt(sun)];
  }
  if (k === 'monthly') {
    const first = new Date(y, now.getMonth(), 1);
    const last = new Date(y, now.getMonth() + 1, 0);
    return [fmt(first), fmt(last)];
  }
  // 年终总结 / 述职：本年 1/1 - 12/31，固定整年
  return [`${y}-01-01`, `${y}-12-31`];
}

const QUICK_RANGES = [
  { key: 'thisWeek', label: '本周' },
  { key: 'lastWeek', label: '上周' },
  { key: 'thisMonth', label: '本月' },
  { key: 'lastMonth', label: '上月' },
  { key: 'thisYear', label: '本年' },
];

const ymd = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

function applyQuick(k: string) {
  const now = new Date();
  const y = now.getFullYear();
  const m = now.getMonth();
  const day = now.getDay() || 7;
  if (k === 'thisWeek') {
    const mon = new Date(now);
    mon.setDate(now.getDate() - day + 1);
    const sun = new Date(mon);
    sun.setDate(mon.getDate() + 6);
    start.value = ymd(mon);
    end.value = ymd(sun);
    return;
  }
  if (k === 'lastWeek') {
    const mon = new Date(now);
    mon.setDate(now.getDate() - day - 6);
    const sun = new Date(mon);
    sun.setDate(mon.getDate() + 6);
    start.value = ymd(mon);
    end.value = ymd(sun);
    return;
  }
  if (k === 'thisMonth') {
    start.value = ymd(new Date(y, m, 1));
    end.value = ymd(new Date(y, m + 1, 0));
    return;
  }
  if (k === 'lastMonth') {
    start.value = ymd(new Date(y, m - 1, 1));
    end.value = ymd(new Date(y, m, 0));
    return;
  }
  start.value = `${y}-01-01`;
  end.value = `${y}-12-31`;
}

function applyTypeRange(k: string) {
  const [a, b] = rangeOf(k);
  start.value = a;
  end.value = b;
}

watch(type, (k) => applyTypeRange(k));

const providerId = ref<number | null>(null);
const model = ref('');

const {
  providers: availableProviders,
  defaultProviderId,
  defaultModel: availableDefaultModel,
  load: loadAvailableModels,
} = useAvailableModels({ autoLoad: false });

const defModel = computed<{ providerId: null | number; providerName: string; model: string }>(() => {
  if (!availableDefaultModel.value) {
    return { providerId: null, providerName: '', model: '' };
  }
  const provider = availableProviders.value.find((p) => p.id === defaultProviderId.value);
  return {
    providerId: defaultProviderId.value,
    providerName: provider?.name || '',
    model: availableDefaultModel.value,
  };
});

const modelLabel = computed(() => {
  if (model.value) return model.value;
  if (defModel.value.model) {
    return `${defModel.value.providerName || '默认服务商'} · ${defModel.value.model}（默认）`;
  }
  return '默认模型（后端配置）';
});

const usingDefault = computed(() => !model.value && !!defModel.value.model);

/** 从服务端可用目录读取默认模型（目录刷新时由 computed 自动跟随） */
async function loadDefaultModel() {
  await loadAvailableModels();
}

/** 清空自定义选择，回到服务端默认模型 */
function useDefaultModel() {
  providerId.value = null;
  model.value = '';
}

const statCards = computed(() => {
  const d: any = digest.value || {};
  return [
    { label: '记录', value: `${d.records ?? 0} 条` },
    { label: '工时', value: `${d.hours ?? d.actualHours ?? 0}h` },
    { label: '未关闭问题', value: `${d.issues?.open ?? 0} 条` },
    { label: '学习', value: `${d.study?.hours ?? 0}h` },
    { label: '计划完成', value: `${d.plans?.done ?? 0}/${d.plans?.total ?? 0}` },
    { label: '项目数', value: `${(d.topProjects || []).length || 0}` },
  ];
});

onMounted(() => {
  void loadDefaultModel();
});

const START_TIPS = [
  { icon: '📅', title: '先选区间', desc: '本周 / 本月 / 本年快速切换' },
  { icon: '🎛️', title: '再调格式', desc: 'Markdown 看，Word/PPT/PDF 导出' },
  { icon: '🤖', title: '可接专家', desc: '生成方式里选 octop 专家（非必填）' },
];

const typeLabel = computed(() => types.find((t) => t.key === type.value)?.label || '');

const RIGHT_TABS = computed(() => [
  { key: 'steps', label: '执行过程', icon: '⚡' },
  { key: 'result', label: activeMode.value === 'wecom' ? '企微周报' : '报告预览', icon: '📄' },
  { key: 'history', label: '历史记录', icon: '🕘' },
]);

const types = [
  { key: 'weekly', label: '周报' },
  { key: 'monthly', label: '月报' },
  { key: 'yearly', label: '年终总结' },
  { key: '述职', label: '述职报告' },
];

/** 极简 Markdown -> HTML（标题/列表/粗体/段落） */
function md2html(md: string) {
  const esc = (s: string) =>
    s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const lines = (md || '').split('\n');
  const out: string[] = [];
  let inList = false;
  for (const raw of lines) {
    const line = raw.trimEnd();
    if (/^###\s+/.test(line)) {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push(`<h3>${esc(line.replace(/^###\s+/, ''))}</h3>`);
    } else if (/^##\s+/.test(line)) {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push(`<h2>${esc(line.replace(/^##\s+/, ''))}</h2>`);
    } else if (/^#\s+/.test(line)) {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push(`<h1>${esc(line.replace(/^#\s+/, ''))}</h1>`);
    } else if (/^[-*]\s+/.test(line)) {
      if (!inList) { out.push('<ul>'); inList = true; }
      out.push(`<li>${esc(line.replace(/^[-*]\s+/, ''))}</li>`);
    } else if (line === '') {
      if (inList) { out.push('</ul>'); inList = false; }
    } else {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push(`<p>${esc(line)}</p>`);
    }
  }
  if (inList) out.push('</ul>');
  return out
    .join('\n')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
}

const html = computed(() => md2html(result.value?.markdown || ''));
/* ---------------- 报告阅读预览 ---------------- */
const reportArticleRef = ref<HTMLElement | null>(null);
const activeHeading = ref(0);
const reportRawMd = computed(() => String(result.value?.markdown || '').replace(/\r\n/g, '\n'));
const reportBodyMd = computed(() => reportRawMd.value.replace(/^\s*#\s+[^\n]+\n+/, ''));
const reportDocTitle = computed(() => {
  const first = reportRawMd.value.match(/^\s*#\s+([^\n]+)/)?.[1]?.trim();
  return String(result.value?.title || first || '未命名报告');
});
const reportHeadings = computed(() => {
  const out: Array<{ level: 2 | 3; text: string }> = [];
  let fence = false;
  for (const line of reportBodyMd.value.split('\n')) {
    if (/^\s*\`\`\`/.test(line)) { fence = !fence; continue; }
    if (fence) continue;
    const m = line.match(/^(#{2,3})\s+(.+?)\s*#*\s*$/);
    if (m) out.push({ level: m[1]!.length as 2 | 3, text: m[2]!.replace(/\*\*/g, '').replace(/\`/g, '').trim() });
  }
  return out;
});
const reportWordCount = computed(() => reportRawMd.value.replace(/\s+/g, '').length);
const reportReadMinutes = computed(() => Math.max(1, Math.ceil(reportWordCount.value / 420)));
function scrollToHeading(index: number) {
  const root = reportArticleRef.value;
  if (!root) return;
  const node = root.querySelectorAll('h2, h3')[index] as HTMLElement | undefined;
  if (!node) return;
  activeHeading.value = index;
  node.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
function updateReportActiveHeading() {
  const el = rightBodyRef.value;
  const root = reportArticleRef.value;
  if (!el || !root || rightTab.value !== 'result' || editMode.value) return;
  const nodes = root.querySelectorAll('h2, h3');
  let active = 0;
  nodes.forEach((n, i) => { if (n.getBoundingClientRect().top <= el.getBoundingClientRect().top + 96) active = i; });
  activeHeading.value = active;
}

const rightTab = ref<'result' | 'steps' | 'history'>('steps');
/** 右栏当前展示的是「报告」还是「企微周报」 */
const activeMode = ref<'report' | 'wecom'>('report');
const weeklyDoc = ref<any>(null);

/* ---------------- 阅读页 AI 展示偏好 ---------------- */
const reportViewState = ref<ReportViewPreferencesState | null>(null);
const reportViewLoading = ref(false);
const reportViewError = ref('');
const reportViewAssistantOpen = ref(false);
let reportViewLoadSeq = 0;
const reportViewPrefs = computed(() => normalizeReportViewPrefs(reportViewState.value?.prefs ?? null));
const reportReaderClasses = computed(() => {
  const p = reportViewPrefs.value;
  return [
    `is-width-${p.paperWidth}`,
    `is-density-${p.density}`,
    `is-theme-${p.theme}`,
    { 'is-toc-hidden': !p.tocVisible || reportHeadings.value.length === 0 },
  ];
});
const reportReaderStyle = computed<Record<string, string>>(() => ({
  '--rva-font-size': `${reportViewPrefs.value.fontSize}px`,
  '--rva-line-height': String(reportViewPrefs.value.lineHeight),
}));
async function loadReportViewPreferences() {
  const seq = ++reportViewLoadSeq;
  reportViewLoading.value = true;
  reportViewError.value = '';
  try {
    const next = await viewPreferenceApi.getState();
    if (seq !== reportViewLoadSeq) return;
    reportViewState.value = next;
  } catch (error) {
    if (seq !== reportViewLoadSeq) return;
    reportViewError.value = promptApiErrorMessage(error, '加载展示偏好失败，请重试');
  } finally {
    if (seq === reportViewLoadSeq) reportViewLoading.value = false;
  }
}
function applyReportViewState(next: ReportViewPreferencesState) {
  reportViewState.value = next;
  reportViewError.value = '';
}
onMounted(() => {
  void loadReportViewPreferences();
});
onBeforeUnmount(() => {
  reportViewLoadSeq += 1;
});

// ---- 历史记录 ----
const histList = ref<any[]>([]);
const histLoading = ref(false);
const histTotal = ref(0);
const histPage = ref(1);
const histPageSize = ref(10);
const histQ = ref('');
const histMode = ref('');
const histStatus = ref('');
const histDetail = ref<any>(null);
const histDetailLoading = ref(false);
const HIST_MODES = [
  { value: '', label: '全部' },
  { value: 'report', label: '报告' },
  { value: 'wecom', label: '企微周报' },
  { value: 'ppt', label: 'PPT' },
];

/** 右栏「过程」列表：报告看 steps，企微看 weeklySteps */
const rootRef = ref<HTMLElement | null>(null);
const rootH = ref(0);
function fitHeight() {
  const el = rootRef.value;
  if (!el) return;
  const top = el.getBoundingClientRect().top;
  rootH.value = Math.max(480, Math.floor(window.innerHeight - top - 12));
}
onMounted(() => {
  fitHeight();
  window.addEventListener('resize', fitHeight);
});
onBeforeUnmount(() => window.removeEventListener('resize', fitHeight));

const stepsShown = computed(() => (activeMode.value === 'wecom' ? weeklySteps.value : steps.value));
const stepKeyPrefix = computed(() => (activeMode.value === 'wecom' ? 'w' : 'r'));
const stepsRunning = computed(() => (activeMode.value === 'wecom' ? weeklyLoading.value : loading.value));
const stepsStatus = computed(() => (activeMode.value === 'wecom' ? (weeklyLoading.value ? 'run' : weeklyDoc.value ? 'done' : weeklyAiError.value ? 'error' : '') : taskStatus.value));
const wecomText = computed(() => weeklyDoc.value?.content || weeklyText.value || '');

function histModeLabel(m: string) {
  return HIST_MODES.find((x) => x.value === m)?.label || m || '报告';
}
function histSourceLabel(src: string) {
  if (!src) return '';
  if (src.startsWith('db')) return '提示词库';
  if (src === 'custom') return '本次自定义';
  return '内置默认';
}

async function loadHistory(reset = false) {
  if (reset) histPage.value = 1;
  histLoading.value = true;
  try {
    const r: any = await reportApi.taskHistory({
      mode: histMode.value || undefined,
      status: histStatus.value || undefined,
      q: histQ.value || undefined,
      page: histPage.value,
      page_size: histPageSize.value,
    });
    histList.value = (r.items || r.data?.items || []) as any[];
    histTotal.value = (r.total ?? r.data?.total ?? histList.value.length) as number;
  } catch (e: any) {
    message.error(e?.response?.data?.message || '历史记录加载失败');
  } finally {
    histLoading.value = false;
  }
}

async function loadOctopPages(tid?: string) {
  if (!tid) return;
  try {
    const d: any = await pptApi.octopTask(tid);
    const docId = Number(d?.docId || 0);
    if (!docId) return;
    pptDocId.value = docId;
    const r: any = await pptApi.docSlides(docId);
    const pages = r?.pages || r?.images || (r?.slides || []).map((x: any) => x.url || x);
    if (pages?.length) {
      pptPages.value = pages;
      pptPageCount.value = r?.count || pages.length;
    }
  } catch {
    /* 忽略 */
  }
}

async function openHistory(it: any) {
  histDetailLoading.value = true;
  histDetail.value = null;
  pptWorkflow.value = null;
  pptRunTrace.value = null;
  pptRunDetail.value = null;
  pptRunTraceError.value = '';
  pptRetrying.value = false;
  // 先收起 octop 面板：否则普通报告的渲染条件（!pptOpen）不满足，预览会空白
  pptOpen.value = false;
  // 打开历史记录时丢弃尚未确认的提示词预览，避免旧预览盖住历史过程
  resetFollow(false);
  pptPreview.value = null;
  pptPreparing.value = false;
  pptConfirming.value = false;
  pptPreviewDialogOpen.value = false;
  pptPreviewError.value = '';
  // octop 专家任务
  if (it?.kind === 'octop' || it?.octopTaskId) {
    const tid = it?.octopTaskId || it?.taskId || '';
    activeMode.value = 'report';
    pptSteps.value = it?.steps || [];
    pptTaskId.value = tid;
    pptRunning.value = it?.status === 'running' || it?.status === 'running_stale';
    pptDocId.value = Number(it?.docId || 0) || null;
    pptTitle.value = it?.title || 'octop 专家';
    histDetail.value = { ...it, promptSource: it?.promptSource || '提示词库' };
    histDetailLoading.value = false;
    try {
      const d: any = await pptApi.octopTask(tid);
      pptWorkflow.value = d?.workflow || null;
      if (d?.title) pptTitle.value = String(d.title);
      void loadPptRunTrace();
      pptSteps.value = d?.steps || pptSteps.value;
      if (d?.prompt) pptPrompt.value = String(d.prompt);
      pptRunning.value = String(d?.status || '') === 'running';
      const out = d?.output || {};
      const md = String(out.markdown || '');
      const kind = String(d?.kind || '');
      octopKind.value = kind === 'ppt' ? 'ppt' : 'report';
      if (kind === 'report' || md) {
        // 文字报告：直接落到报告预览
        pptOpen.value = false;
        result.value = {
          markdown: md,
          period: it?.period || d?.period || d?.workflow?.snapshot?.entry?.payload?.period || '',
          title: it?.title || d?.title || '',
          aiUsed: true,
          taskId: tid,
          fromHistory: true,
          format: out.format || d?.format || 'md',
          downloadUrl: out.downloadUrl || d?.downloadUrl || '',
          fileName: out.fileName || d?.fileName || '',
        } as any;
        editMd.value = md;
        previewFmt.value = (out.format || d?.format || 'md') as any;
        // 新的报告工作流要留在可展开的 S0–S6 过程；旧记录仍可直接看正文。
        rightTab.value = pptWorkflow.value ? 'steps' : 'result';
        if (!md) message.warning('这条记录没有保存正文（旧数据），只能看执行过程');
      } else {
        pptOpen.value = true;
        pptDocId.value = Number(d?.docId || out.docId || it?.docId || 0) || pptDocId.value;
        rightTab.value = 'steps';
        void loadOctopPages(tid);
      }
    } catch {
      pptOpen.value = true;
      rightTab.value = 'steps';
    }
    message.success(pptOpen.value ? '已载入 octop 执行过程' : '已载入报告正文');
    return;
  }
  rightTab.value = 'result';
  try {
    const r: any = await reportApi.taskGet(it.taskId);
    const d = r?.data || r;
    const isWecom =
      it.mode === 'wecom' || /wecom/i.test(String(d?.promptKey || '')) || /wecom/i.test(String(it.kind || ''));
    activeMode.value = isWecom ? 'wecom' : 'report';
    if (activeMode.value === 'wecom') {
      weeklyDoc.value = { ...d, taskId: it.taskId, title: it.title, createdAt: it.createdAt };
      weeklyText.value = d?.content || '';
      weeklyPeriod.value = d?.period || it.period || '';
      weeklySteps.value = d?.steps || [];
      weeklyByAI.value = !!d?.aiUsed;
    } else {
      result.value = {
        markdown: d?.content || '',
        period: d?.period || it.period || '',
        title: it.title || '',
        aiUsed: !!d?.aiUsed,
        taskId: it.taskId,
        fromHistory: true,
        format: d?.format || 'md',
        downloadUrl: d?.output?.downloadUrl || '',
        fileName: d?.output?.fileName || '',
      };
      editMd.value = d?.content || '';
      previewFmt.value = (d?.format || 'md') as any;
      steps.value = d?.steps || [];
    }
    histDetail.value = { ...it, ...d, promptSource: d?.promptSource || it.promptSource || '' };
    message.success('已载入历史记录');
  } catch (e: any) {
    message.error(e?.response?.data?.message || '详情加载失败');
  } finally {
    histDetailLoading.value = false;
  }
}

watch(rightTab, (v) => {
  if (v === 'history' && !histList.value.length) void loadHistory(true);
});
const previewFmt = ref<'docx' | 'md' | 'pdf' | 'pptx'>('md');
const editMode = ref(false);
const editMd = ref('');

function switchFmt(f: 'docx' | 'md' | 'pdf' | 'pptx') {
  previewFmt.value = f;
}

function applyEdit() {
  if (result.value) result.value.markdown = editMd.value;
}

async function saveToPpt() {
  if (!result.value?.markdown) return;
  try {
    const r: any = await requestClient.post('/report/save-doc', {
      title: `${type.value}报告 ${result.value.period || ''}`.trim(),
      markdown: result.value.markdown,
      period: result.value.period,
    });
    message.success(`已保存到「我的 PPT」：${r?.name || ''}（${r?.slideCount || 0} 页）`);
  } catch (e: any) {
    message.error('保存失败：' + (e?.message || '未知错误'));
  }
}

/** 导出模板 */
const template = ref<'color' | 'formal' | 'simple'>('simple');
const templates = [
  { value: 'simple', label: '简约（无封面）' },
  { value: 'formal', label: '正式（含封面）' },
  { value: 'color', label: '彩色（含封面）' },
];
const exporting = ref('');

async function doExport(format: 'docx' | 'pdf' | 'pptx') {
  if (!result.value) return;
  exporting.value = format;
  try {
    await reportApi.exportReport({
      format,
      template: template.value,
      title: `${type.value}报告 ${result.value.period}`,
      markdown: result.value.markdown || '',
    });
    message.success(`已导出 ${format.toUpperCase()}`);
  } catch (e: any) {
    message.error(e?.message || '导出失败');
  } finally {
    exporting.value = '';
  }
}

async function generate() {
  if (octopBusy.value) return;
  activeMode.value = 'report';
  rightTab.value = 'steps';
  pptOpen.value = false;

  // 报告与 PPT 统一走 octop runtime：先生成冻结预览，用户确认后才创建任务。
  // 不再保留默认本地模型直接 taskStart / genStart 的绕过分支。
  octopKind.value = format.value === 'pptx' ? 'ppt' : 'report';
  if (!pptExperts.value.length) await loadPptOptions();
  if (format.value === 'pptx') {
    await preparePptPreview();
    return;
  }
  await prepareReportPreview();
}

/** 打开打印窗口：A4 样式，直接"另存为 PDF" */
function printPdf() {
  if (!result.value) return;
  const title = `${type.value}报告 ${result.value.period}`;
  const w = window.open('', '_blank');
  if (!w) return;
  w.document.write(`
    <html><head><meta charset="utf-8"><title>${title}</title>
    <style>
      @page { size: A4; margin: 18mm 16mm; }
      body{font-family:"Microsoft YaHei","PingFang SC",sans-serif;color:#0f172a;line-height:1.75;font-size:14px}
      h1{font-size:22px;border-bottom:2px solid #2b6cf6;padding-bottom:8px;margin:0 0 16px}
      h2{font-size:16px;margin:18px 0 8px;color:#1e293b}
      h3{font-size:14px;margin:12px 0 6px}
      ul{margin:6px 0 6px 20px;padding:0}
      li{margin:3px 0}
      .meta{color:#64748b;font-size:12px;margin-bottom:18px}
      .kpi{display:flex;gap:12px;margin:12px 0 18px}
      .kpi div{flex:1;border:1px solid #e2e8f0;border-radius:8px;padding:8px;text-align:center}
      .kpi b{display:block;font-size:18px;color:#2b6cf6}
      .kpi span{font-size:11px;color:#64748b}
    </style></head><body>
    <h1>${title}</h1>
    <div class="meta">生成时间：${new Date().toLocaleString('zh-CN')} · 数据区间 ${result.value.period}${result.value.aiUsed ? ' · AI 撰写' : ' · 数据模板'}</div>
    <div class="kpi">
      <div><b>${digest.value.records ?? 0}</b><span>工作记录</span></div>
      <div><b>${digest.value.actualHours ?? 0}h</b><span>实际工时</span></div>
      <div><b>${digest.value.issues?.open ?? 0}</b><span>未关闭问题</span></div>
      <div><b>${digest.value.study?.hours ?? 0}h</b><span>学习时长</span></div>
    </div>
    ${html.value}
    </body></html>`);
  w.document.close();
  w.focus();
  setTimeout(() => w.print(), 500);
}

function downloadMd() {
  if (!result.value) return;
  const blob = new Blob([result.value.markdown], { type: 'text/markdown;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `${type.value}报告-${result.value.period}.md`;
  a.click();
  URL.revokeObjectURL(a.href);
}

function downloadWeekly() {
  const text = wecomText.value;
  if (!text) return;
  const blob = new Blob([text], { type: 'text/markdown;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `企微周报-${weeklyPeriod.value || ''}.md`;
  a.click();
  URL.revokeObjectURL(a.href);
}

function printWeekly() {
  const text = wecomText.value;
  if (!text) return;
  const title = `企微周报 ${weeklyPeriod.value || ''}`;
  const w = window.open('', '_blank');
  if (!w) return;
  const safe = text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  w.document.write(`
    <html><head><meta charset="utf-8"><title>${title}</title>
    <style>
      @page { size: A4; margin: 18mm 16mm; }
      body{font-family:"Microsoft YaHei","PingFang SC",sans-serif;color:#0f172a;font-size:14px;line-height:1.8}
      pre{white-space:pre-wrap;word-break:break-word;font-family:inherit;margin:0}
      .meta{color:#64748b;font-size:12px;margin:0 0 14px}
    </style></head><body>
    <div class="meta">生成时间：${new Date().toLocaleString('zh-CN')} · 统计区间 ${weeklyPeriod.value || ''}${weeklyByAI.value ? ' · AI 润色' : ''}</div>
    <pre>${safe}</pre>
    </body></html>`);
  w.document.close();
  w.focus();
  setTimeout(() => w.print(), 500);
}

async function copyMd() {
  if (!result.value) return;
  await navigator.clipboard.writeText(result.value.markdown);
  message.success('已复制到剪贴板');
}

// ── 用模板生成 PPT（在 AI 报告页内执行，过程/结果都在右栏）────────────────
const route = useRoute();
const pptOpen = ref(false);
const octopKind = ref<'ppt' | 'report'>('ppt');
const pptDatasets = ref<string[]>(['daily_by_project', 'daily_by_month', 'ledger', 'plan', 'issue', 'daily_by_type', 'study']);
const pptExpert = ref('');
const octopModel = ref('');
const octopModels = ref<any[]>([]);
async function loadOctopModels() {
  if (octopModels.value.length) return;
  try {
    const r: any = await requestClient.get('/report/ppt/octop/models', { timeout: 30_000 });
    octopModels.value = (r?.items || r || []).filter((m: any) => m?.ref);
  } catch {
    /* ignore */
  }
}
const pptAuthor = ref('刘世豪 · 前端开发');
const pptExperts = ref<any[]>([]);
const pptRunning = ref(false);
const pptFailed = ref(false);
const pptErrorText = ref('');
const pptQc = ref<string[]>([]);
const pptStartAt = ref(0);
const pptSteps = ref<any[]>([]);
const pptWorkflow = ref<OctopWorkflow | null>(null);
const pptRetrying = ref(false);
const pptRunTrace = ref<AiRunTrace | null>(null);
const pptRunDetail = ref<AiRunDetail | null>(null);
const pptRunTraceLoading = ref(false);
const pptRunTraceError = ref('');

/** 读取同一 run 的持久化逐轮事件；旧的仅步骤记录由 RunTrace 明确标注。 */
async function loadPptRunTrace() {
  const rid = Number(pptWorkflow.value?.runId || 0);
  if (!rid) {
    pptRunTrace.value = null;
    pptRunDetail.value = null;
    pptRunTraceError.value = '';
    return;
  }
  if (pptRunTraceLoading.value) return;
  pptRunTraceLoading.value = true;
  pptRunTraceError.value = '';
  try {
    const d = await aiPlatformApi.getRun(rid);
    if (Number(pptWorkflow.value?.runId || 0) !== rid) return;
    pptRunDetail.value = d;
    pptRunTrace.value = d.trace || null;
  } catch (e: any) {
    pptRunTraceError.value = e?.response?.data?.message || e?.message || '逐轮执行轨迹加载失败';
  } finally {
    pptRunTraceLoading.value = false;
  }
}
const pptPrompt = ref('');
// 两阶段：预览只展示服务端组装的最终内容，确认后才创建/启动任务
const promptOpen = ref(true);
const pptPreview = ref<OctopPromptPreview | null>(null);
const pptPreviewDialogOpen = ref(false);
const pptPreviewError = ref('');
const pptPreparing = ref(false);
const pptConfirming = ref(false);
const octopBusy = computed(() => pptPreparing.value || pptConfirming.value || pptRunning.value);
function fmtPreviewTime(sec?: number) {
  if (!sec) return '';
  const d = new Date(sec * 1000);
  const pad = (n: number) => String(n).padStart(2, '0');
  return pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
}

// 报告 / PPT 预览映射为聊天共用的 AiChatPreview，以便复用同一个确认对话框。
// manifest 是服务端冻结的完整内容：分层消息、工具、排除项、限制和告警。
const reportPreviewForDialog = computed<AiChatPreview | null>(() => {
  const p = pptPreview.value;
  const m = p?.manifest;
  if (!p || !m) return null;
  const messages = m.messages ?? p.messages ?? [];
  const tools = m.tools ?? p.tools ?? [];
  const allowedToolNames = m.allowedToolNames ?? p.allowedToolNames ?? [];
  const warnings = m.warnings ?? p.warnings ?? [];
  const provider = p.providerName || m.providerName || octopModels.value.find((x: any) => x.ref === p.model)?.provider || '';
  const modelName = p.resolvedModel || m.resolvedModel || p.model || '';
  const expertName = pptExperts.value.find((e: any) => e.id === p.expertId)?.name || p.expertId;
  return {
    previewId: p.previewId,
    previewHash: p.previewHash,
    mode: m.mode || p.mode || p.kind,
    engine: m.engine || p.engine || 'octop-harness',
    // 服务端解析出的服务商/模型是权威值；没有时再回退旧模型列表。
    providerName: provider || '—',
    model: modelName,
    messages,
    messageCount: m.messageCount ?? p.messageCount ?? messages.length,
    totalChars: m.totalChars ?? p.totalChars ?? messages.reduce((n, item) => n + (item.chars || 0), 0),
    params: m.params ?? p.params ?? {},
    allowedToolNames,
    tools,
    toolCount: m.toolCount ?? p.toolCount ?? tools.length,
    excludedTools: m.excludedTools ?? p.excludedTools ?? [],
    limits: m.limits ?? p.limits ?? {},
    warnings,
    expert: p.expertId ? { name: expertName, code: p.expertId } : null,
    createdAt: fmtPreviewTime(p.createdAt),
    expiresAt: fmtPreviewTime(p.expiresAt),
    expiresAtEpoch: p.expiresAt,
    ttlSeconds: p.ttlSeconds,
    confirmRequired: true,
  };
});
const pptPreviewNow = ref(Date.now());
let pptPreviewTimer: any = null;
const reportPreviewExpired = computed(() => isPreviewExpired(reportPreviewForDialog.value, pptPreviewNow.value));
const reportPreviewSecondsLeft = computed(() => previewSecondsLeft(reportPreviewForDialog.value, pptPreviewNow.value));
watch(
  () => !!pptPreview.value,
  (hasPreview) => {
    if (pptPreviewTimer) {
      clearInterval(pptPreviewTimer);
      pptPreviewTimer = null;
    }
    if (hasPreview) {
      pptPreviewNow.value = Date.now();
      pptPreviewTimer = setInterval(() => {
        pptPreviewNow.value = Date.now();
      }, 1000);
    }
  },
);
const pptTaskId = ref('');
const pptDocId = ref<number | null>(null);
const pptPages = ref<string[]>([]);
const pptPageCount = ref(0);
const pptTitle = ref('');
let pptTimer: any = null;
const pptDatasetOptions = [
  { value: 'daily_by_project', label: '项目工时' },
  { value: 'daily_by_month', label: '月度趋势' },
  { value: 'ledger', label: '工作台账' },
  { value: 'plan', label: '年度计划' },
  { value: 'issue', label: '问题记录' },
  { value: 'daily_by_type', label: '工作类型' },
  { value: 'study', label: '学习投入' },
];

function togglePptDataset(v: string) {
  const i = pptDatasets.value.indexOf(v);
  if (i >= 0) {
    if (pptDatasets.value.length > 1) pptDatasets.value.splice(i, 1);
  } else {
    pptDatasets.value.push(v);
  }
}

async function loadPptOptions(force = false) {
  try {
    const [tpls, exps] = await Promise.all([
      requestClient.get<any>('/biz/pptTemplates', { params: { page: 1, pageSize: 100 } }),
      pptApi.octopExperts(),
    ]);
    pptTemplates.value = (tpls?.items || tpls?.rows || []).filter((t: any) => t.file_url);
    const list = Array.isArray(exps) ? exps : (exps as any)?.items || [];
    pptExperts.value = [...list].sort((a: any, b: any) => (a.kind === 'agent' ? 0 : 1) - (b.kind === 'agent' ? 0 : 1));
    // 默认优先「小办」（用户指定），其次报告类专家
    const keep = pptExperts.value.some((e: any) => e.id === pptExpert.value);
    if (!keep) {
      const pref =
        pptExperts.value.find((e: any) => /小办/.test(e.name)) ||
        pptExperts.value.find((e: any) => /报告|主笔|投研/.test(e.name) && e.usable !== false) ||
        pptExperts.value[0];
      if (pref) pptExpert.value = pref.id;
    }
    if (!pptExperts.value.some((e: any) => e.id === pptExpert.value)) {
      pptExpert.value = pptExperts.value[0]?.id || '';
    }
  } catch {
    /* 忽略 */
  }
}

function openPptMode(templateId?: number | string | null) {
  format.value = 'pptx';
  if (templateId != null) pptTemplateId.value = Number(templateId);
  rightTab.value = 'steps';
  if (!pptTemplates.value.length) void loadPptOptions();
}

let pptTickCount = 0;
async function pollPpt() {
  if (!pptTaskId.value) return;
  pptTickCount += 1;
  if (pptTickCount > 450 && pptRunning.value) {
    pptRunning.value = false;
    pptFailed.value = false;
    clearInterval(pptTimer);
    pptTimer = null;
    message.warning('任务超过 15 分钟仍未返回，已停止轮询；可点历史记录查看结果');
    return;
  }
  try {
    const d = await pptApi.octopTask(pptTaskId.value);
    pptWorkflow.value = (d as any)?.workflow || null;
    void loadPptRunTrace();
    if (d?.kind) octopKind.value = String(d.kind) === 'ppt' ? 'ppt' : 'report';
    if (!pptStartAt.value && d?.startedAt) pptStartAt.value = Number(d.startedAt);
    pptSteps.value = d?.steps || [];
    if (d?.prompt) pptPrompt.value = String(d.prompt);
    if (['done', 'failed', 'error'].includes(String(d?.status))) {
      clearInterval(pptTimer);
      pptTimer = null;
      pptRunning.value = false;
      localStorage.removeItem('sc_ppt_task');
      if (['failed', 'error'].includes(String(d?.status))) {
        pptFailed.value = true;
        pptErrorText.value = String(d?.error || '');
        message.error(d?.error || '生成失败');
        return;
      }
      pptFailed.value = false;
      pptQc.value = Array.isArray(d?.qc) ? d.qc : [];
      const out = d?.output || {};
      // 文字报告（octop 专家写 Markdown）：直接落到报告预览
      if (octopKind.value === 'report' || String(d?.kind || '') === 'report') {
        const md = String(out.markdown || out.content || '');
        if (md) {
          result.value = {
            type: type.value,
            period: `${start.value} ~ ${end.value}`,
            markdown: md,
            aiUsed: true,
            digest: {},
            format: out.format || format.value,
            downloadUrl: out.downloadUrl || '',
            fileName: out.fileName || '',
          };
          editMd.value = md;
          previewFmt.value = (out.format || format.value) as any;
          pptOpen.value = false;
          message.success('专家已生成报告');
          if (format.value !== 'md') {
            if (out.downloadUrl) {
              void downloadReportFile(d);
            } else {
              message.warning('专家未产出该格式文件，可在下方重新导出');
            }
          }
          return;
        }
      }
      const docId = d?.docId ?? out.docId ?? 0;
      pptDocId.value = Number(docId) || null;
      pptTitle.value = d?.title || out.title || pptTitle.value;
      if (Array.isArray(d?.previews) && d.previews.length) {
        pptPages.value = d.previews;
        pptPageCount.value = d?.pageCount || d.previews.length;
      }
      // 预览图要现场转换，给几次重试
      for (let i = 0; i < 4 && pptDocId.value; i++) {
        try {
          const r = await pptApi.docSlides(pptDocId.value);
          const pages = r?.pages || r?.images || (r?.slides || []).map((x: any) => x.url || x);
          if (pages?.length) {
            pptPages.value = pages;
            pptPageCount.value = r?.count || pages.length;
            break;
          }
        } catch {
          /* 继续重试 */
        }
        await new Promise((res) => setTimeout(res, 6000));
      }
      message.success('PPT 已生成，可在「我的 PPT」里继续编辑');
    }
  } catch (e: any) {
    const msg = String(e?.message || '');
    if (/不存在|过期|4004|404|not found|已失效/i.test(msg)) {
      clearInterval(pptTimer);
      pptTimer = null;
      pptRunning.value = false;
      localStorage.removeItem('sc_ppt_task');
      message.warning('任务已失效（后端重启会中断），请重新点「开始生成 PPT」');
    }
  }
}

/** 仅重试已失败/中断的持久化报告工作流；不会重新消费预览，也不会重跑已完成阶段。 */
async function retryPptWorkflow() {
  if (!pptTaskId.value || pptRetrying.value) return;
  pptRetrying.value = true;
  try {
    await pptApi.octopTaskRetry(pptTaskId.value);
    pptFailed.value = false;
    pptErrorText.value = '';
    pptRunning.value = true;
    pptTickCount = 0;
    if (pptTimer) clearInterval(pptTimer);
    pptTimer = setInterval(pollPpt, 2000);
    void pollPpt();
  } catch (e: any) {
    message.error(e?.response?.data?.message || e?.message || '重试失败，请稍后再试');
  } finally {
    pptRetrying.value = false;
  }
}

async function resetOctopPreviewState(kind: 'ppt' | 'report') {
  octopKind.value = kind;
  pptPreparing.value = true;
  pptOpen.value = false;
  pptPreview.value = null;
  pptPreviewError.value = '';
  pptPrompt.value = '';
  pptSteps.value = [];
  pptWorkflow.value = null;
  pptRunTrace.value = null;
  pptRunDetail.value = null;
  pptRunTraceError.value = '';
  pptRetrying.value = false;
  pptTaskId.value = '';
  pptDocId.value = null;
  pptPages.value = [];
  pptPageCount.value = 0;
  pptFailed.value = false;
  pptErrorText.value = '';
  pptQc.value = [];
  promptOpen.value = true;
  pptTickCount = 0;
  if (pptTimer) clearInterval(pptTimer);
  pptTimer = null;
  rightTab.value = 'steps';
  activeMode.value = 'report';
}

/** 预览失败或确认失败时的可操作错误：重新查看会生成新的预览指纹。 */
function octopPreviewError(e: any, fallback: string) {
  return e?.response?.data?.message || e?.message || fallback;
}

async function requestOctopPreview(kind: 'ppt' | 'report', payload: Record<string, any>) {
  // octopBusy 包含 preparing/confirming/running：生成或确认过程中不重复请求。
  if (octopBusy.value) return;
  resetOctopPreviewState(kind);
  // 先打开共用确认对话框显示 loading；请求失败时保留重试入口，绝不直接创建任务。
  pptPreviewDialogOpen.value = true;
  void loadOctopModels();
  try {
    const p = await pptApi.octopPrepare({ kind, ...payload });
    // 报告/PPT 必须拿到服务端冻结的 manifest 与 previewHash；缺一不可确认。
    if (!p?.previewId || !p?.previewHash || !p?.manifest?.messages) {
      throw new Error('提示词预览响应不完整，请重新查看');
    }
    pptPreview.value = p;
    pptPrompt.value = String(p.prompt || '');
    promptOpen.value = true;
  } catch (e: any) {
    const msg = octopPreviewError(e, '生成提示词预览失败，请重试');
    pptPreviewError.value = msg;
    message.error(msg);
  } finally {
    pptPreparing.value = false;
  }
}

async function prepareReportPreview() {
  await requestOctopPreview('report', {
    title: typeLabel.value + ' ' + start.value + ' ~ ' + end.value,
    reportKind: type.value,
    year: Number((end.value || '').slice(0, 4)) || new Date().getFullYear(),
    period: start.value + ' ~ ' + end.value,
    datasets: dsSel.value?.length ? dsSel.value : pptDatasets.value,
    expertId: pptExpert.value || undefined,
    templateId: pptTemplateId.value || undefined,
    model: octopModel.value || undefined,
    extra: extra.value || '',
    format: format.value,
  });
}

async function preparePptPreview() {
  await requestOctopPreview('ppt', {
    templateId: pptTemplateId.value || undefined,
    title: typeLabel.value + ' ' + end.value,
    year: Number((end.value || '').slice(0, 4)) || new Date().getFullYear(),
    period: start.value + ' ~ ' + end.value,
    datasets: dsSel.value?.length ? dsSel.value : pptDatasets.value,
    expertId: pptExpert.value || undefined,
    model: octopModel.value || undefined,
    author: pptAuthor.value || undefined,
    extra: extra.value || '',
  });
}

/** 只按当前配置重新生成预览；新 previewId/previewHash 替代旧确认，旧指纹不可发送。 */
async function retryOctopPreview() {
  if (octopBusy.value) return;
  if (octopKind.value === 'ppt') await preparePptPreview();
  else await prepareReportPreview();
}

async function handlePptPreviewTextEdit(text: string) {
  if (octopBusy.value || pptConfirming.value) return;
  extra.value = text;
  await retryOctopPreview();
}

async function confirmOctopPreview() {
  const p = pptPreview.value;
  if (!p || pptConfirming.value || pptPreparing.value || pptRunning.value) return;
  if (!p.previewHash || !p.manifest?.messages) {
    pptPreviewError.value = '提示词预览不完整，请重新查看并确认';
    return;
  }
  if (reportPreviewExpired.value) {
    pptPreviewError.value = '本次提示词预览已过期，请重新查看并确认';
    return;
  }
  const kind = p.kind;
  pptPreviewError.value = '';
  pptConfirming.value = true;
  try {
    // 确认一次性消费预览：previewId 与 previewHash 必须成对提交，不再使用裸 previewId。
    const r: any = await pptApi.octopConfirm({ previewId: p.previewId, previewHash: p.previewHash });
    const tid = r?.taskId || r?.id || r?.data?.taskId || r?.data?.id;
    if (!tid) throw new Error('任务创建失败，请重新查看并确认');
    octopKind.value = kind;
    pptPrompt.value = String(p.prompt || '');
    pptPreview.value = null;
    pptPreviewDialogOpen.value = false;
    pptTaskId.value = String(tid);
    pptStartAt.value = Math.floor(Date.now() / 1000);
    pptRunning.value = true;
    pptFailed.value = false;
    pptErrorText.value = '';
    pptQc.value = [];
    pptSteps.value = [];
    pptWorkflow.value = null;
    pptRunTrace.value = null;
    pptRunDetail.value = null;
    pptRunTraceError.value = '';
    pptRetrying.value = false;
    pptDocId.value = null;
    pptPages.value = [];
    pptPageCount.value = 0;
    pptOpen.value = true;
    rightTab.value = 'steps';
    promptOpen.value = true;
    pptTickCount = 0;
    resetFollow(true);
    if (kind === 'ppt') {
      localStorage.setItem('sc_ppt_task', String(tid));
      localStorage.setItem('sc_ppt_task_at', String(Date.now()));
    }
    if (pptTimer) clearInterval(pptTimer);
    pptTimer = setInterval(pollPpt, 2000);
    void pollPpt();
  } catch (e: any) {
    // 确认失败时保留对话框和已展示的冻结快照；错误分支会提供“重新查看”入口。
    const msg = octopPreviewError(e, '发送给专家失败，请重新查看并确认');
    pptPreviewError.value = msg;
    message.error(msg);
  } finally {
    pptConfirming.value = false;
  }
}

function cancelOctopPreview() {
  if (pptConfirming.value || pptRunning.value) return;
  pptPreviewDialogOpen.value = false;
  pptPreview.value = null;
  pptPreviewError.value = '';
  pptPrompt.value = '';
  promptOpen.value = true;
  message.info('已取消，未发送给专家');
}

/** v-model 关闭对话框：取消未发送；确认中忽略关闭，避免误以为已取消。 */
function handlePptPreviewVisibility(open: boolean) {
  if (open) {
    pptPreviewDialogOpen.value = true;
    return;
  }
  if (pptConfirming.value || pptRunning.value) return;
  cancelOctopPreview();
}

function downloadPpt() {
  if (!pptDocId.value) return;
  void pptApi.docDownload(pptDocId.value, `${pptTitle.value || 'ppt'}.pptx`);
}


/* ---------------- 执行过程的自动跟随 ---------------- */
const rightBodyRef = ref<HTMLElement | null>(null);
const autoFollow = ref(true);
const hasNewSteps = ref(false);
const followSignature = computed(() => {
  const wf: any = pptWorkflow.value;
  return [
    wf?.stageKey || '',
    wf?.status || '',
    wf?.updatedAt || '',
    (wf?.stages || []).map((s: any) => `${s.key}:${s.status}:${(s.events || []).length}:${(s.outputText || '').length}`).join(','),
    pptRunTrace.value?.events?.length || 0,
    pptSteps.value.length,
  ].join('|');
});
function scrollStepsToBottom(smooth = false) {
  void nextTick(() => {
    const el = rightBodyRef.value;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' });
  });
}
function resetFollow(follow = true) {
  autoFollow.value = follow;
  hasNewSteps.value = false;
  if (follow) scrollStepsToBottom(false);
}
function onRightBodyScroll() {
  const el = rightBodyRef.value;
  if (!el) return;
  if (rightTab.value === 'result') updateReportActiveHeading();
  if (rightTab.value !== 'steps') return;
  const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight <= 56;
  if (atBottom) {
    autoFollow.value = true;
    hasNewSteps.value = false;
  } else if (pptRunning.value || stepsRunning.value) {
    autoFollow.value = false;
    hasNewSteps.value = true;
  }
}
function resumeFollow() {
  autoFollow.value = true;
  hasNewSteps.value = false;
  scrollStepsToBottom(true);
}
function toggleFollow() {
  if (autoFollow.value) {
    autoFollow.value = false;
    if (pptRunning.value || stepsRunning.value) hasNewSteps.value = true;
  } else {
    resumeFollow();
  }
}
watch(followSignature, () => {
  if (rightTab.value !== 'steps' || !(pptRunning.value || stepsRunning.value)) return;
  if (autoFollow.value) scrollStepsToBottom(false);
  else hasNewSteps.value = true;
});

onBeforeUnmount(() => {
  if (pptTimer) clearInterval(pptTimer);
  if (pptPreviewTimer) {
    clearInterval(pptPreviewTimer);
    pptPreviewTimer = null;
  }
});

onMounted(async () => {
  applyTypeRange(type.value);
  void loadPptMeta();
  // 拉取模型列表用于确认弹窗展示服务商名称；不阻塞首屏。
  void loadOctopModels();
  // 首屏就加载可用专家，避免首次打开时显示已下线的旧默认值。
  void loadPptOptions();
  // 从 AI 运行总览的最近报告直达：按持久化 taskId 重开同一份过程。
  const linkedTask = Array.isArray(route.query.task) ? route.query.task[0] : route.query.task;
  if (linkedTask) {
    await openHistory({ kind: 'octop', octopTaskId: String(linkedTask) });
    return;
  }
  const tpl = route.query.pptTemplate;
  if (tpl) {
    void loadPptOptions();
    openPptMode(Number(tpl));
  }
  // 上次没跑完的 PPT 任务：回到页面继续看过程
  const last = localStorage.getItem('sc_ppt_task');
  if (last) {
    // 先校验一次：任务已结束或已失效就不要把界面锁在「生成中」
    let d0: any = null;
    try {
      d0 = await pptApi.octopTask(last);
    } catch {
      d0 = null;
    }
    if (d0) {
      pptWorkflow.value = d0.workflow || null;
      void loadPptRunTrace();
      if (d0.kind) octopKind.value = String(d0.kind) === 'ppt' ? 'ppt' : 'report';
      if (d0.prompt) pptPrompt.value = String(d0.prompt);
    }
    const st0 = String(d0?.status || '').toLowerCase();
    if (!d0 || ['done', 'failed', 'error'].includes(st0)) {
      localStorage.removeItem('sc_ppt_task');
      if (d0) {
        pptOpen.value = octopKind.value === 'ppt';
        pptTaskId.value = last;
        pptSteps.value = d0.steps || [];
        pptFailed.value = ['failed', 'error'].includes(st0);
        pptErrorText.value = String(d0.error || '');
        // 刷新后仍先回到持久化过程；展示成品由用户主动切换「结果」。
        rightTab.value = 'steps';
      }
    } else {
      pptOpen.value = octopKind.value === 'ppt';
      pptTaskId.value = last;
      pptRunning.value = true;
      rightTab.value = 'steps';
      void loadPptOptions();
      pptTimer = setInterval(pollPpt, 2000);
      void pollPpt();
    }
  }
});
</script>

<template>
  <div ref="rootRef" class="report-layout flex gap-4 p-4" :style="{ height: rootH ? rootH + 'px' : 'calc(100vh - 96px)' }">
    <!-- 左侧配置 -->
    <div class="report-settings-col flex h-full w-[380px] shrink-0 flex-col gap-4">
      <div class="min-h-0 flex-1 overflow-y-auto pr-1">
      <div class="rounded-2xl bg-white p-5 shadow-sm ring-1 ring-gray-200/60 dark:bg-gray-900 dark:ring-gray-700/60">
        <div class="mb-4 flex items-center gap-2">
          <span class="flex h-6 w-6 items-center justify-center rounded-md bg-primary/10 text-[13px] text-primary">✦</span>
          <h3 class="text-sm font-semibold">生成设置</h3>
          <span class="ml-auto rounded-full bg-primary/10 px-2 py-0.5 text-[11px] text-primary">{{ typeLabel }}</span>
        </div>

        <label class="mb-1.5 block text-[11px] font-medium text-gray-400">报告类型</label>
        <div class="mb-4 grid grid-cols-4 gap-1 rounded-xl bg-gray-100/80 p-1 dark:bg-gray-800">
          <button
            v-for="t in types"
            :key="t.key"
            class="rounded-lg px-1 py-2 text-xs transition"
            :class="
              type === t.key
                ? 'bg-white font-medium text-primary shadow-sm dark:bg-gray-700 dark:text-blue-300'
                : 'text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-200'
            "
            @click="type = t.key"
          >
            {{ t.label }}
          </button>
        </div>

        <div class="grid grid-cols-2 gap-2">
          <div>
            <label class="mb-1.5 block text-[11px] font-medium text-gray-400">开始</label>
            <input
              v-model="start"
              type="date"
              class="w-full rounded border bg-transparent p-1.5 text-xs dark:border-gray-600"
            />
          </div>
          <div>
            <label class="mb-1.5 block text-[11px] font-medium text-gray-400">结束</label>
            <input
              v-model="end"
              type="date"
              class="w-full rounded border bg-transparent p-1.5 text-xs dark:border-gray-600"
            />
          </div>
        </div>

        <div class="mt-1 flex items-center gap-1 text-[11px] text-gray-400">
          <span>区间：{{ start }} ~ {{ end }}</span>
          <span v-if="type === '述职' || type === 'yearly'" class="text-amber-600">整年</span>
        </div>
        <div class="mt-2 flex flex-wrap gap-1">
          <button
            v-for="q in QUICK_RANGES"
            :key="q.key"
            class="rounded-full border px-2 py-0.5 text-[11px] text-gray-500 transition hover:border-primary hover:bg-primary/5 hover:text-primary dark:border-gray-600 dark:text-gray-400"
            @click="applyQuick(q.key)"
          >
            {{ q.label }}
          </button>
        </div>

        <div class="my-4 border-t border-dashed border-gray-200 dark:border-gray-700"></div>
        <label class="mb-1.5 block text-[11px] font-medium text-gray-400">生成格式</label>
        <div class="grid grid-cols-4 gap-1 rounded-lg bg-gray-100 p-1 dark:bg-gray-800">
          <button
            v-for="f in FORMATS"
            :key="f.value"
            class="rounded-lg px-1 py-2 text-xs transition"
            :class="
              format === f.value
                ? 'bg-white font-medium text-primary shadow-sm dark:bg-gray-700 dark:text-blue-300'
                : 'text-gray-500 hover:text-gray-700 dark:text-gray-400'
            "
            @click="format = f.value as any"
          >
            {{ f.label }}
          </button>
        </div>
        <div class="mt-1 text-[11px] text-gray-400">
          {{ format === 'md' ? '只在页面展示，不自动导出文件' : '生成完成后自动下载该格式文件' }}
        </div>

        <!-- 模板 + 数据 + 汇报人：任何报告类型 / 任何格式都可以选（不选 = 不用模板） -->
        <div class="mt-3">
          <div class="mb-1 mt-3 flex items-center justify-between">
            <span class="text-xs text-gray-500">模板（可不选，任何格式可用）</span>
            <label class="cursor-pointer text-[11px] text-primary hover:underline">
              {{ pptUploading ? '上传中…' : '上传模板' }}
              <input
                type="file"
                class="hidden"
                @change="uploadPptTemplate"
              />
            </label>
          </div>
          <el-select v-model="pptTemplateId" size="small" filterable placeholder="不选 = 不用模板" class="w-full">
            <el-option label="不选（不用模板）" :value="0" />
            <el-option v-for="t in pptTemplates" :key="t.id" :label="t.name" :value="t.id" />
          </el-select>

          <div class="mb-1 mt-3 flex items-center justify-between text-xs text-gray-500">
            <span>数据（可多选）</span>
            <span class="text-[10px] text-gray-400">生成时会喂给模型/专家</span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="d in pptDatasetOptions"
              :key="d.value"
              type="button"
              class="rounded-full border px-2 py-0.5 text-[11px] transition"
              :class="pptDatasets.includes(d.value) ? 'border-emerald-500 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300' : 'border-gray-200 text-gray-500 dark:border-gray-600'"
              @click="togglePptDataset(d.value)"
            >
              {{ d.label }}
            </button>
          </div>

          <div class="mb-1 mt-3 text-xs text-gray-500">汇报人（可选）</div>
          <el-input v-model="pptAuthor" size="small" placeholder="如：刘世豪 · 前端开发" />
        </div>

        <!-- 报告 / PPT 统一走 octop 专家：不再提供本地模型直接生成入口 -->
        <div class="mb-1 mt-4 flex items-center justify-between">
          <span class="text-[11px] font-medium text-gray-400">生成方式</span>
          <span class="text-[10px] text-gray-400">octop 专家 · 发送前先确认</span>
        </div>
        <div
          class="mt-2 space-y-2 rounded-lg border border-emerald-200 bg-emerald-50/40 p-2 dark:border-emerald-800 dark:bg-emerald-900/10"
        >
          <div class="flex items-center gap-1 text-[11px] font-medium text-gray-400">
            <span>专家</span>
            <span class="cursor-pointer text-emerald-600 hover:underline" @click="loadPptOptions(true)">刷新</span>
          </div>
          <el-select
            v-model="pptExpert"
            size="small"
            filterable
            placeholder="选专家"
            class="w-full"
            @visible-change="(v: boolean) => v && loadPptOptions(true)"
          >
            <el-option v-for="e in pptExperts" :key="e.id" :label="e.name" :value="e.id">
              <div class="flex items-center gap-1.5">
                <span class="text-xs">{{ e.name }}</span>
                <span
                  class="rounded px-1 text-[10px]"
                  :class="e.kind === 'agent' ? 'bg-emerald-100 text-emerald-700' : 'bg-gray-100 text-gray-500'"
                >{{ e.kind === 'agent' ? '已建' : '预设' }}</span>
                <span v-if="e.usable === false" class="rounded bg-amber-100 px-1 text-[10px] text-amber-700">
                  需在 octop 内用
                </span>
              </div>
              <div class="truncate text-[10px] text-gray-400">{{ e.desc }}</div>
            </el-option>
          </el-select>
          <div class="text-[10px] leading-4 text-gray-400">
            octop 专家基于真实工作数据撰写。点击「生成报告」后先查看完整提示词预览，确认后才会发送；取消不会发送。文字报告约 1-3 分钟，PPT 约 8-15 分钟。
          </div>
        </div>


        <div class="mt-4">
        <div class="mt-3 overflow-hidden rounded-md border dark:border-gray-700">
          <button
            type="button"
            class="flex w-full items-center justify-between px-2 py-1.5 text-left text-xs transition hover:bg-gray-50 dark:hover:bg-gray-800"
            @click="advOpen = !advOpen"
          >
            <span class="text-gray-600 dark:text-gray-300">高级设置</span>
            <span class="flex items-center gap-2 text-[11px] text-gray-400">
              <span class="max-w-[150px] truncate">{{ advSummary }}</span>
              <span class="transition" :class="advOpen ? 'rotate-180' : ''">▾</span>
            </span>
          </button>
          <div v-show="advOpen" class="border-t px-2 pb-2 dark:border-gray-700">
            <label class="mb-1 mt-2 block text-xs text-gray-500">模型（专家用哪个模型）</label>
            <el-select
              v-model="octopModel"
              size="small"
              clearable
              filterable
              placeholder="不选 = 用专家默认模型"
              class="w-full"
              @visible-change="(v: boolean) => v && loadOctopModels()"
            >
              <el-option
                v-for="m in octopModels"
                :key="m.ref"
                :label="`${m.label} · ${m.provider}`"
                :value="m.ref"
              />
            </el-select>
            <div class="mt-1 text-[11px] text-gray-400">
              当前：{{ octopModel || '专家默认（由 expert 自身配置决定）' }}
            </div>

            <label class="mb-1 mt-3 block text-xs text-gray-500">补充要求（可选）</label>
            <textarea
              v-model="extra"
              rows="3"
              class="w-full resize-none rounded border bg-transparent p-2 text-xs dark:border-gray-600"
              placeholder="例如：重点突出 AI 能力和项目管理；语气正式；面向部门领导"
            ></textarea>
          </div>
        </div>
        </div>

        <button
          class="mt-4 flex w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-blue-600 to-indigo-600 px-4 py-2.5 text-sm font-medium text-white shadow-sm shadow-blue-600/20 transition hover:from-blue-700 hover:to-indigo-700 disabled:opacity-60"
          :disabled="loading || octopBusy"
          @click="generate"
        >
          <span v-if="loading || octopBusy" class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white/40 border-t-white"></span>
          {{ pptPreparing ? '正在准备提示词预览…' : pptConfirming ? '正在发送给专家…' : loading ? '生成中…（约 10-30 秒）' : pptRunning ? '专家生成中…' : '生成报告' }}
        </button>


        <button
          class="mt-2 flex w-full items-center justify-center gap-1 rounded-lg border border-primary/60 px-4 py-2 text-sm text-primary transition hover:bg-primary/5 disabled:opacity-50 dark:border-blue-500"
          :disabled="weeklyLoading"
          @click="genWeekly"
        >
          <span v-if="weeklyLoading" class="animate-pulse">生成中…</span>
          <span v-else>企微周报</span>
        </button>


        <details class="mt-2 rounded-lg border p-2 text-xs dark:border-gray-700">
          <summary class="cursor-pointer select-none text-[11px] text-gray-500">企微周报模型设置（可选，仅影响企微周报）</summary>
          <label class="mb-1 mt-2 block text-xs text-gray-500">模型（仅企微周报）</label>
          <ModelPicker v-model:provider-id="providerId" v-model:model="model" placeholder="不选就用服务端默认模型" />
          <div class="mt-1 text-[11px] text-gray-400">
            当前：{{ modelLabel }}
            <span v-if="usingDefault" class="ml-1 text-emerald-500">（跟随默认，默认模型由服务端配置决定）</span>
            <el-button v-if="model" size="small" link type="primary" class="ml-1" @click="useDefaultModel">改回默认</el-button>
          </div>
          <button type="button" class="mt-3 flex w-full items-center gap-2 text-left" @click="think = !think">
            <span
              class="relative h-4 w-8 shrink-0 rounded-full transition-colors"
              :class="think ? 'bg-primary' : 'bg-gray-300 dark:bg-gray-600'"
            >
              <span
                class="absolute top-0.5 h-3 w-3 rounded-full bg-white shadow transition-all"
                :class="think ? 'left-[18px]' : 'left-0.5'"
              ></span>
            </span>
            <span class="text-[11px]" :class="think ? 'text-primary' : 'text-gray-500'">
              深度思考 <span class="text-gray-400">（仅企微周报，较慢）</span>
            </span>
          </button>
        </details>

        <div class="mt-3 rounded-lg border p-2 dark:border-gray-700">
          <div class="mb-2 text-xs font-medium text-gray-500">导出（可选模板）</div>
          <select
            v-model="template"
            class="mb-2 w-full rounded border bg-transparent p-1.5 text-xs dark:border-gray-600"
          >
            <option v-for="t in templates" :key="t.value" :value="t.value">
              {{ t.label }}
            </option>
          </select>
          <div class="flex gap-2">
            <button
              class="flex-1 rounded border px-2 py-1.5 text-xs disabled:opacity-40 dark:border-gray-600"
              :disabled="!result || !!exporting"
              @click="doExport('docx')"
            >
              {{ exporting === 'docx' ? '…' : 'Word' }}
            </button>
            <button
              class="flex-1 rounded border px-2 py-1.5 text-xs disabled:opacity-40 dark:border-gray-600"
              :disabled="!result || !!exporting"
              @click="doExport('pptx')"
            >
              {{ exporting === 'pptx' ? '…' : 'PPT' }}
            </button>
            <button
              class="flex-1 rounded border px-2 py-1.5 text-xs disabled:opacity-40 dark:border-gray-600"
              :disabled="!result || !!exporting"
              @click="doExport('pdf')"
            >
              {{ exporting === 'pdf' ? '…' : 'PDF' }}
            </button>
          </div>
        </div>
      </div>

      </div>
      <div
        v-if="result"
        class="shrink-0 rounded-lg border bg-white p-3 dark:border-gray-700 dark:bg-gray-900"
      >
        <div class="mb-2 flex items-center justify-between">
          <span class="text-sm font-medium">数据摘要</span>
          <span
            class="rounded-full px-2 py-0.5 text-[11px]"
            :class="result.aiUsed ? 'bg-emerald-50 text-emerald-600' : 'bg-amber-50 text-amber-600'"
          >
            {{ result.aiUsed ? 'AI 撰写' : '数据模板' }}
          </span>
        </div>
<div v-if="!digest.records && !digest.hours" class="rounded-md bg-gray-50 px-2 py-2 text-[11px] leading-relaxed text-gray-400 dark:bg-gray-800">
           此记录没有保存数据摘要统计；新生成的报告会带「记录 / 工时 / 问题 / 学习 / 计划」统计。
        </div>
        <div v-else class="grid grid-cols-2 gap-1.5">
          <div v-for="c in statCards" :key="c.label" class="rounded-md bg-gray-50 px-2 py-1.5 dark:bg-gray-800">
            <div class="text-[10px] text-gray-400">{{ c.label }}</div>
            <div class="text-xs font-semibold text-gray-700 dark:text-gray-200">{{ c.value }}</div>
          </div>
        </div>
        <div class="mt-2 text-[11px] text-gray-400">区间：{{ result.period }}</div>
      </div>
    </div>


    <!-- 右侧预览 -->
    <div class="report-main-col relative flex h-full min-w-0 flex-1 flex-col overflow-hidden rounded-2xl bg-white shadow-sm ring-1 ring-gray-200/60 dark:bg-gray-900 dark:ring-gray-700/60">
      <div class="flex flex-wrap items-center gap-2 border-b border-gray-100 px-4 py-3 dark:border-gray-700">
        <div class="flex items-center gap-1 rounded-xl bg-gray-100/80 p-1 text-xs dark:bg-gray-800">
          <button
            v-for="tab in RIGHT_TABS"
            :key="tab.key"
            class="flex items-center gap-1 rounded-lg px-3.5 py-1.5 transition"
            :class="
              rightTab === tab.key
                ? 'bg-white font-medium text-primary shadow-sm dark:bg-gray-700 dark:text-blue-300'
                : 'text-gray-500 hover:text-gray-700 dark:text-gray-400'
            "
            @click="onRightTab(tab.key)"
          >
            <span class="text-[11px]">{{ tab.icon }}</span>
            {{ tab.label }}
            <span v-if="tab.key === 'steps' && stepsRunning" class="animate-pulse text-[10px] text-blue-500">●</span>
          </button>
        </div>
        <span v-if="rightTab === 'result' && activeMode === 'report' && result" class="text-xs text-gray-400">{{ result.period }}</span>
        <span v-if="rightTab === 'result' && activeMode === 'wecom' && wecomText" class="text-xs text-gray-400">{{ weeklyPeriod }}</span>
        <div class="ml-auto flex flex-wrap gap-2">
          <button
            v-if="rightTab === 'steps' && (pptRunning || stepsRunning || pptWorkflow || pptTaskId)"
            type="button"
            class="rounded-full border px-2.5 py-1 text-[11px] transition"
            :class="autoFollow ? 'border-emerald-200 bg-emerald-50 text-emerald-700' : 'border-gray-200 text-gray-500 hover:bg-gray-50 dark:border-gray-600 dark:text-gray-300'"
            :title="autoFollow ? '点击暂停自动跟随' : '回到执行过程最新位置并继续跟随'"
            @click="toggleFollow"
          >
            {{ autoFollow ? '● 自动跟随' : '跟随最新 ↓' }}
          </button>
          <template v-if="rightTab === 'result' && activeMode === 'wecom' && !pptOpen">
            <button class="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs text-gray-600 transition hover:bg-gray-50 disabled:opacity-40 dark:border-gray-600 dark:text-gray-300" :disabled="!wecomText" @click="copyWeekly">
              复制
            </button>
            <button class="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs text-gray-600 transition hover:bg-gray-50 disabled:opacity-40 dark:border-gray-600 dark:text-gray-300" :disabled="!wecomText" @click="downloadWeekly">
              下载 .md
            </button>
            <button class="rounded-lg bg-primary px-3 py-1.5 text-xs text-white shadow-sm transition hover:opacity-90 disabled:opacity-40" :disabled="!wecomText" @click="printWeekly">
              打印 / 导出 PDF
            </button>
          </template>
          <template v-else-if="rightTab === 'result' && !pptOpen">
            <button class="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs text-gray-600 transition hover:bg-gray-50 disabled:opacity-40 dark:border-gray-600 dark:text-gray-300" :disabled="!result" @click="copyMd">
              复制
            </button>
            <button class="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs text-gray-600 transition hover:bg-gray-50 disabled:opacity-40 dark:border-gray-600 dark:text-gray-300" :disabled="!result" @click="saveToPpt">
              保存到我的 PPT
            </button>
            <button class="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs text-gray-600 transition hover:bg-gray-50 disabled:opacity-40 dark:border-gray-600 dark:text-gray-300" :disabled="!result" @click="downloadMd">
              下载 .md
            </button>
            <button class="rounded-lg bg-primary px-3 py-1.5 text-xs text-white shadow-sm transition hover:opacity-90 disabled:opacity-40" :disabled="!result" @click="printPdf">
              打印 / 导出 PDF
            </button>
            <button
              v-if="pptOut"
              class="rounded bg-emerald-600 px-3 py-1 text-xs text-white"
              @click="pptApi.genDownload(pptOut.downloadUrl, pptOut.fileName)"
            >
              下载 PPT{{ pptOut.pageCount ? `（${pptOut.pageCount} 页）` : '' }}
            </button>
          </template>
        </div>
      </div>

      <div ref="rightBodyRef" class="min-h-0 flex-1 overflow-auto p-5" @scroll.passive="onRightBodyScroll">
        <!-- 执行过程 -->
        <!-- PPT 执行过程 -->
        <div
          v-if="rightTab === 'steps' && (pptOpen || pptSteps.length || pptTaskId || pptPreview || pptWorkflow)"
          class="mb-3"
        >
          <div class="mb-3 rounded-xl bg-white ring-1 ring-gray-200/70 dark:bg-gray-900 dark:ring-gray-700/60">
            <div class="flex flex-wrap items-center gap-2 border-b px-3 py-2 dark:border-gray-700">
              <span class="text-xs font-medium text-gray-600 dark:text-gray-300">{{ octopKind === 'report' ? '报告执行过程' : 'PPT 生成过程（octop 专家）' }}</span>
              <span v-if="pptPreview" class="rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-700">待确认 · 尚未发送</span>
              <span v-if="pptRunning" class="animate-pulse text-[11px] font-medium text-blue-600">进行中…</span>
              <span v-if="pptFailed" class="rounded bg-rose-50 px-1.5 py-0.5 text-[11px] font-medium text-rose-700">生成失败</span>
              <span v-if="pptQc.length" class="rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-700" :title="pptQc.join('；')">
                自检 {{ pptQc.length }} 项待改
              </span>
              <span v-if="pptTaskId" class="text-[11px] text-gray-400">任务 {{ pptTaskId }}</span>
              <span v-if="pptWorkflow" class="text-[11px] text-gray-400">
                {{ pptWorkflow.stageKey || '—' }} · {{ pptWorkflow.stageTitle || '等待服务端记录阶段' }}
              </span>
              <span v-if="pptFailed && !pptWorkflow" class="rounded bg-rose-50 px-1.5 py-0.5 text-[11px] font-medium text-rose-700">旧记录 · 无完整过程</span>
              <div class="ml-auto text-[11px] text-gray-400">
                {{ pptPreview ? '尚未发送' : pptTaskId ? (pptWorkflow ? '阶段与用量来自服务端持久化记录' : '旧记录 · 无完整过程') : '尚未开始' }}
              </div>
            </div>
            <div v-if="pptPrompt" class="border-b px-3 py-2 dark:border-gray-700">
              <div class="flex items-center gap-2">
                <span class="text-[11px] font-medium text-gray-600 dark:text-gray-300">{{ pptPreview ? '将发送给专家的完整提示词（请核对）' : '本次实际发送的完整提示词（冻结快照）' }}</span>
                <span class="text-[11px] text-gray-400">{{ pptPrompt.length }} 字</span>
                <button class="ml-auto text-[11px] text-primary hover:underline" @click="promptOpen = !promptOpen">
                  {{ promptOpen ? '收起' : '展开查看全文' }}
                </button>
              </div>
              <pre v-if="promptOpen" class="mt-1 max-h-[520px] overflow-auto whitespace-pre-wrap break-words rounded bg-gray-50 p-2 text-[11px] leading-5 text-gray-600 dark:bg-gray-800 dark:text-gray-300">{{ pptPrompt }}</pre>
            </div>
            <div v-if="pptPreview" class="px-3 py-2 text-[11px] text-gray-400">
              确认并发送后，这里会按 S0–S6 显示真实阶段、输入来源、模型输出与质量门。
            </div>
            <div v-else-if="pptTaskId && !pptWorkflow && pptSteps.length" class="px-3 py-2 text-[11px] text-gray-500">
              <div class="font-medium text-amber-700">旧记录 · 无完整过程</div>
              <div class="mt-0.5 text-gray-400">该任务早于持久化工作流，只保留了简略步骤；无法恢复每一步的完整输入、输出与质量检查。</div>
              <details class="mt-1.5">
                <summary class="cursor-pointer text-gray-500">展开旧任务的简略步骤（{{ pptSteps.length }} 条）</summary>
                <div class="mt-1 space-y-1">
                  <div v-for="(s, i) in pptSteps" :key="i" class="flex items-start gap-2 rounded px-1.5 py-1 text-[11px] leading-5">
                    <span class="mt-1 h-1.5 w-1.5 shrink-0 rounded-full" :class="['failed', 'fail', 'error'].includes(String(s.status)) ? 'bg-rose-500' : s.status === 'warn' ? 'bg-amber-500' : s.status === 'run' ? 'animate-pulse bg-blue-500' : 'bg-emerald-500'"></span>
                    <span class="text-gray-700 dark:text-gray-200">{{ s.title }}</span>
                    <span v-if="s.detail" class="ml-auto max-w-[55%] text-[10px] text-gray-400">{{ s.detail }}</span>
                  </div>
                </div>
              </details>
            </div>
            <div v-else-if="pptTaskId && !pptWorkflow && !pptSteps.length && !pptRunning && !pptFailed" class="px-3 py-3 text-[11px] text-gray-400">
              旧记录没有可恢复的完整执行过程。
            </div>
            <div v-else-if="pptFailed && !pptWorkflow" class="px-3 py-2 text-[11px] text-rose-700">
              <div>生成失败：{{ pptErrorText || '没有产出可用文件' }}</div>
              <button class="mt-1 rounded border border-rose-300 px-2 py-0.5 text-[11px] text-rose-700 hover:bg-rose-100" @click="generate">重新生成（需再次确认）</button>
            </div>
            <div v-else-if="pptRunning && !pptWorkflow" class="px-3 py-2 text-[11px] text-gray-500">
              正在等待服务端写入阶段记录；页面只展示真实的已保存事件。
            </div>
            <div v-else-if="!pptPreview && !pptTaskId" class="px-3 py-6 text-center text-[11px] text-gray-400">
              左侧选好设置点「生成报告」，这里会显示真实阶段与执行证据。
            </div>
          </div>
          <ReportWorkflowTimeline v-if="pptWorkflow" :workflow="pptWorkflow" :retrying="pptRetrying" @retry="retryPptWorkflow" />

          <section v-if="pptWorkflow" class="mt-3 border-t border-gray-200 pt-3 dark:border-gray-700">
            <RunTrace v-if="pptRunTrace" :trace="pptRunTrace" :run="pptRunDetail" />
            <div v-if="pptRunTraceLoading && !pptRunTrace" class="mt-2 text-[11px] text-gray-400">正在加载逐轮执行轨迹…</div>
            <div v-else-if="pptRunTraceError" class="mt-2 text-[11px] text-rose-600">逐轮执行轨迹加载失败：{{ pptRunTraceError }}</div>
            <div v-else-if="!pptRunTrace && !pptRunTraceLoading" class="mt-2 text-[11px] text-gray-400">这条运行未返回逐轮事件记录。</div>
          </section>
        </div>

        <!-- PPT 结果 -->
        <div v-if="rightTab === 'result' && pptOpen" class="space-y-3">
          <div v-if="pptPages.length" class="rounded-xl border bg-white p-3 dark:border-gray-700 dark:bg-gray-900">
            <div class="mb-2 flex items-center gap-2">
              <span class="text-sm font-medium">{{ pptTitle || '生成的 PPT' }}</span>
              <span class="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] text-emerald-600">{{ pptPageCount }} 页</span>
              <el-button v-if="pptDocId" size="small" type="success" class="ml-auto" @click="downloadPpt">下载 PPT</el-button>
            </div>
            <div class="grid gap-2 md:grid-cols-2">
              <img v-for="(u, i) in pptPages" :key="i" :src="u" class="w-full rounded border dark:border-gray-700" loading="lazy" alt="" />
            </div>
          </div>
          <div v-else class="rounded-xl border bg-white py-16 text-center text-xs text-gray-400 dark:border-gray-700 dark:bg-gray-900">
            {{ pptDocId ? '预览图生成中，请稍候（首次约 10-30 秒）' : 'PPT 还没生成，先在左侧「用模板生成 PPT」里开始' }}
          </div>
        </div>

        <div
          v-if="rightTab === 'steps' && !pptOpen && !pptSteps.length && !pptTaskId && !pptPreview"
          class="rounded-xl bg-white ring-1 ring-gray-200/70 dark:bg-gray-900 dark:ring-gray-700/60"
        >
          <div class="flex items-center gap-2 border-b px-3 py-2 dark:border-gray-700">
            <span class="text-xs font-medium text-gray-600 dark:text-gray-300">
              {{ activeMode === 'wecom' ? '企微周报执行过程' : 'AI 执行过程' }}
            </span>
            <span v-if="stepsRunning" class="animate-pulse text-[11px] text-blue-600">进行中…</span>
            <span v-else-if="stepsStatus === 'done'" class="text-[11px] text-emerald-600">已完成</span>
            <span v-else-if="stepsStatus === 'error'" class="text-[11px] text-rose-600">失败</span>
            <span class="text-[11px] text-gray-400">共 {{ stepsShown.length }} 步</span>
            <div class="ml-auto flex items-center gap-1">
              <el-button v-if="stepsShown.length" size="small" link @click="allStepsOpen()">
                {{ stepsShown.every((s: any, i: number) => openStep[stepKeyPrefix + i]) ? '全部收起' : '全部展开' }}
              </el-button>
              <el-button v-if="stepsShown.length" size="small" link @click="copySteps()">复制过程</el-button>
            </div>
          </div>

          <div class="space-y-1 p-2">
            <div v-for="(s, i) in stepsShown" :key="i">
              <div
                class="flex items-start gap-2 rounded px-1.5 py-1 text-[11px] leading-5"
                :class="s.detail ? 'cursor-pointer select-none hover:bg-gray-100 dark:hover:bg-gray-700/40' : ''"
                @click="s.detail && toggleStep(stepKeyPrefix + i)"
              >
                <span :class="stepClass(s.state)" class="mt-0.5 w-3 shrink-0">{{ stepIcon(s.state) }}</span>
                <span class="w-14 shrink-0 font-mono text-gray-400">{{ s.at }}</span>
                <span class="min-w-0 flex-1">
                  <span class="font-medium text-gray-700 dark:text-gray-200">{{ s.text }}</span>
                  <span v-if="s.detail && !openStep[stepKeyPrefix + i]" class="ml-1 text-gray-400">
                    · {{ stepPreview(s.detail) }}
                  </span>
                </span>
                <span v-if="s.detail" class="shrink-0 text-[10px] text-gray-400">
                  {{ openStep[stepKeyPrefix + i] ? detailLen(s.detail) + ' · 收起' : detailLen(s.detail) + ' · 展开' }}
                </span>
              </div>

              <div
                v-if="s.detail && openStep[stepKeyPrefix + i]"
                class="ml-[68px] mt-1 mb-1 overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
              >
                <div class="flex items-center gap-2 border-b bg-gray-50 px-2 py-1 dark:border-gray-700 dark:bg-gray-800">
                  <span class="text-[10px] text-gray-400">{{ s.text }} · 详情</span>
                  <el-button class="ml-auto" size="small" link @click.stop="copyText(s.detail, '已复制')">复制</el-button>
                </div>
                <pre
                  class="max-h-72 overflow-auto whitespace-pre-wrap break-all px-2.5 py-2 font-mono text-[11px] leading-5 text-gray-600 dark:text-gray-300"
                >{{ s.detail }}</pre>
              </div>
            </div>

            <div v-if="!stepsShown.length" class="flex flex-col items-center gap-4 px-6 py-12 text-center">
              <div class="flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-blue-50 to-indigo-50 text-2xl shadow-sm dark:from-gray-700 dark:to-gray-800">⚡</div>
              <div>
                <div class="text-sm font-medium text-gray-700 dark:text-gray-200">
                  {{ activeMode === 'wecom' ? '点左侧「企微周报」开始生成' : '选好类型和时间范围，点「生成报告」' }}
                </div>
                <div class="mt-1 text-[11px] text-gray-400">每步都会实时展开：提示词全文 · 投喂数据 · 模型思考 · token 用量</div>
              </div>
              <div class="grid w-full max-w-md grid-cols-3 gap-2 text-left">
                <div
                  v-for="tip in START_TIPS"
                  :key="tip.title"
                  class="rounded-xl bg-gray-50 px-3 py-2.5 ring-1 ring-gray-100 transition hover:bg-white hover:shadow-sm dark:bg-gray-800 dark:ring-gray-700"
                >
                  <div class="text-[13px]">{{ tip.icon }}</div>
                  <div class="mt-1 text-[11px] font-medium text-gray-600 dark:text-gray-300">{{ tip.title }}</div>
                  <div class="mt-0.5 text-[10px] leading-4 text-gray-400">{{ tip.desc }}</div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div
          v-if="rightTab === 'result' && activeMode === 'wecom' && !pptOpen"
          class="flex h-full flex-col"
        >
          <div v-if="!wecomText" class="py-20 text-center text-sm text-gray-400">
            <template v-if="weeklyLoading">正在生成，切到「执行过程」看进度</template>
            <template v-else>
              点左侧「企微周报」生成<br />
              <span class="text-xs">结果是纯文本，直接复制粘贴到企业微信</span>
            </template>
          </div>
          <template v-else>
            <div class="mb-2 flex flex-wrap items-center gap-2 text-[11px] text-gray-400">
              <el-tag v-if="weeklyByAI" size="small" type="success">AI 润色</el-tag>
              <el-tag v-else size="small" type="info">按本周数据生成</el-tag>
              <span>统计区间：{{ weeklyPeriod || '本周' }}</span>
              <span v-if="weeklyDoc?.promptSource" class="text-gray-400">提示词：{{ histSourceLabel(weeklyDoc.promptSource) }}</span>
              <span class="ml-auto">可直接在下面修改，再复制</span>
            </div>
            <textarea
              v-model="weeklyText"
              class="min-h-[300px] w-full flex-1 resize-none rounded-lg border p-3 font-mono text-[13px] leading-6 dark:border-gray-600 dark:bg-gray-800"
              spellcheck="false"
            ></textarea>
          </template>
        </div>

        <div
          v-else-if="rightTab === 'result' && !result && !pptOpen"
          class="py-20 text-center text-sm text-gray-400"
        >
          <template v-if="loading">AI 正在撰写，切到「AI 执行过程」看进度</template>
          <template v-else>
            左侧选择报告类型和时间范围，点「生成报告」<br />
            <span class="text-xs">AI 会读取工作数据，写成周报/月报/述职，可直接打印成 PDF</span>
          </template>
        </div>
        <template v-else-if="rightTab === 'result' && result && !pptOpen">
          <!-- 阅读工具栏：格式切换、编辑入口与稿件信息 -->
          <div class="report-toolbar">
            <div class="report-format-group" role="group" aria-label="预览格式">
              <button
                v-for="f in FORMATS"
                :key="f.value"
                type="button"
                class="report-format-btn"
                :class="{ 'is-active': previewFmt === f.value }"
                @click="switchFmt(f.value)"
              >
                {{ f.label }}
              </button>
            </div>
            <button type="button" class="report-edit-btn" @click="editMode = !editMode">
              {{ editMode ? '完成编辑' : '编辑内容' }}
            </button>
            <button
              type="button"
              class="report-edit-btn report-ai-view-btn"
              :disabled="editMode"
              :title="editMode ? '完成编辑后可调整阅读样式' : '用对话调整字号、行距、页面宽度等展示偏好，不会修改报告正文'"
              aria-haspopup="dialog"
              @click="reportViewAssistantOpen = true"
            >
              <span aria-hidden="true">✦</span> AI 调整页面
            </button>
            <span v-if="!editMode" class="report-toolbar-hint">可直接编辑 Markdown，改完自动生效</span>
            <span v-else class="report-toolbar-hint is-editing">编辑中 · 标题用 ##，改完点「完成编辑」回到排版预览</span>
            <span v-if="!editMode" class="report-toolbar-count">{{ reportWordCount }} 字<span v-if="reportHeadings.length"> · {{ reportHeadings.length }} 个章节</span></span>
          </div>

          <!-- Word / PPT / PDF：浏览器无法内嵌，给下载 + 大纲 -->
          <div v-if="previewFmt !== 'md'" class="report-format-note">
            已按 {{ previewFmt.toUpperCase() }} 生成，点右上角「打印 / 导出 PDF」或下方按钮下载；下方是它的内容大纲（可编辑）。
            <button type="button" class="report-inline-link" @click="downloadCurrent()">
              下载 {{ previewFmt.toUpperCase() }}
            </button>
          </div>

          <!-- Markdown 编辑：整块编辑区，避免窄行高度频繁跳动 -->
          <div v-if="editMode" class="report-edit-box">
            <div class="report-edit-boxhead">
              <span>Markdown 源稿</span>
              <span>支持标题、列表、表格、引用；保存后自动重新渲染</span>
            </div>
            <textarea
              v-model="editMd"
              class="report-edit-textarea"
              spellcheck="false"
              @input="applyEdit"
            ></textarea>
          </div>

          <!-- 阅读预览：纸张排版 + 章节目录 + 元信息 -->
          <div v-else class="report-reader" :class="reportReaderClasses" :style="reportReaderStyle">
            <aside v-if="reportHeadings.length && reportViewPrefs.tocVisible" class="report-toc" aria-label="报告目录">
              <div class="report-toc-label">目录</div>
              <nav class="report-toc-list">
                <button
                  v-for="(h, i) in reportHeadings"
                  :key="i"
                  type="button"
                  class="report-toc-item"
                  :class="['report-toc-level-' + h.level, { 'is-active': activeHeading === i }]"
                  :title="h.text"
                  @click="scrollToHeading(i)"
                >
                  {{ h.text }}
                </button>
              </nav>
              <div class="report-toc-foot">{{ reportWordCount }} 字<br />约 {{ reportReadMinutes }} 分钟读完</div>
            </aside>

            <article class="report-paper">
              <header class="report-paper-head">
                <div class="report-paper-kicker">
                  <span>AI 辅助生成报告</span>
                  <span v-if="result.fromHistory" class="report-paper-chip">历史记录</span>
                  <span v-else class="report-paper-chip is-fresh">新生成</span>
                </div>
                <h1 class="report-paper-title">{{ reportDocTitle }}</h1>
                <div class="report-paper-meta">
                  <span v-if="result.period">{{ result.period }}</span>
                  <span>{{ reportWordCount }} 字</span>
                  <span>约 {{ reportReadMinutes }} 分钟</span>
                  <span>{{ previewFmt === 'md' ? 'Markdown 排版' : previewFmt.toUpperCase() + ' 稿件' }}</span>
                  <span>{{ result.aiUsed ? 'AI 撰写' : '数据模板' }}</span>
                </div>
              </header>
              <div ref="reportArticleRef" class="report-paper-body">
                <MdPreview
                  :model-value="reportBodyMd"
                  preview-theme="github"
                  class="report-body prose-doc"
                />
              </div>
              <footer class="report-paper-foot">
                <span>本报告由 AI 辅助生成，数字与结论请以原始记录为准。</span>
                <span v-if="result.taskId">任务 {{ String(result.taskId).slice(0, 12) }}</span>
              </footer>
            </article>
          </div>
        </template>

        <!-- 历史记录 -->
        <div v-if="rightTab === 'history'" class="space-y-3">
          <div class="flex flex-wrap items-center gap-2">
            <div class="flex items-center gap-1 rounded-lg bg-gray-100 p-1 text-xs dark:bg-gray-800">
              <button
                v-for="m in HIST_MODES"
                :key="m.value"
                class="rounded-md px-2.5 py-1 transition"
                :class="
                  histMode === m.value
                    ? 'bg-white font-medium text-primary shadow-sm dark:bg-gray-700 dark:text-blue-300'
                    : 'text-gray-500 hover:text-gray-700 dark:text-gray-400'
                "
                @click="histMode = m.value; loadHistory(true)"
              >
                {{ m.label }}
              </button>
            </div>
            <el-input
              v-model="histQ"
              placeholder="搜标题 / 区间 / 正文"
              clearable
              size="small"
              style="width: 220px"
              @keyup.enter="loadHistory(true)"
              @clear="loadHistory(true)"
            />
            <el-select v-model="histStatus" size="small" placeholder="全部状态" style="width: 120px" @change="loadHistory(true)">
              <el-option label="全部状态" value="" />
              <el-option label="已完成" value="done" />
              <el-option label="失败" value="error" />
            </el-select>
            <button class="rounded border px-2 py-1 text-xs dark:border-gray-600" @click="loadHistory(true)">查询</button>
            <span class="text-[11px] text-gray-400">共 {{ histTotal }} 条</span>
            <span class="ml-auto text-[11px] text-gray-400">点任意一条可在右侧重新打开</span>
          </div>

          <div v-if="histLoading" class="py-16 text-center text-sm text-gray-400">加载中…</div>
          <div v-else-if="!histList.length" class="py-16 text-center text-sm text-gray-400">
            还没有历史记录<br />
            <span class="text-xs">生成过的报告 / 企微周报 / PPT 都会自动记在这里，服务器重启也不会丢</span>
          </div>
          <div v-else class="space-y-2">
            <div
              v-for="it in histList"
              :key="it.taskId"
              class="group cursor-pointer rounded-xl border bg-white p-3 transition hover:border-primary/60 hover:shadow-sm dark:border-gray-700 dark:bg-gray-900"
              @click="openHistory(it)"
            >
              <div class="flex flex-wrap items-center gap-2">
                <span
                  class="rounded px-1.5 py-0.5 text-[11px]"
                  :class="it.mode === 'wecom' ? 'bg-emerald-50 text-emerald-700' : it.mode === 'ppt' ? 'bg-violet-50 text-violet-700' : 'bg-blue-50 text-blue-700'"
                >{{ histModeLabel(it.mode) }}</span>
                <span class="min-w-0 flex-1 truncate text-[13px] font-medium">{{ it.title }}</span>
                <span
                  class="text-[11px]"
                  :class="it.status === 'error' ? 'text-rose-600' : it.status === 'running' ? 'text-amber-600' : 'text-emerald-600'"
                >{{ it.status === 'error' ? '失败' : it.status === 'running' ? '生成中' : '已完成' }}</span>
                <span v-if="it.hasWorkflow" class="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] text-emerald-700">S0–S6 持久化过程</span>
                <span v-else class="rounded bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-700">旧记录 · 无完整过程</span>
              </div>
              <div class="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-gray-400">
                <span>{{ it.createdAt }}</span>
                <span>{{ it.period || '—' }}</span>
                <span v-if="it.chars">{{ it.chars }} 字</span>
                <span v-if="it.promptSource">提示词：{{ histSourceLabel(it.promptSource) }}</span>
                <span v-if="it.aiModel" class="truncate">{{ it.aiModel }}</span>
                <span v-if="it.durationMs">耗时 {{ Math.round(it.durationMs / 1000) }}s</span>
                <span v-if="it.hasFile" class="text-emerald-600">有导出文件</span>
                <span v-if="it.stageKey">{{ it.stageKey }} · {{ it.stageTitle || '' }}</span>
              </div>
            </div>
          </div>

          <div v-if="histTotal > histPageSize" class="flex items-center justify-center gap-2 pt-2">
            <button
              class="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs text-gray-600 transition hover:bg-gray-50 disabled:opacity-40 dark:border-gray-600 dark:text-gray-300"
              :disabled="histPage <= 1"
              @click="histPage--; loadHistory()"
            >
              上一页
            </button>
            <span class="text-[11px] text-gray-400">{{ histPage }} / {{ Math.max(1, Math.ceil(histTotal / histPageSize)) }}</span>
            <button
              class="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs text-gray-600 transition hover:bg-gray-50 disabled:opacity-40 dark:border-gray-600 dark:text-gray-300"
              :disabled="histPage * histPageSize >= histTotal"
              @click="histPage++; loadHistory()"
            >
              下一页
            </button>
          </div>
        </div>
        <button
          v-if="rightTab === 'steps' && !autoFollow && hasNewSteps"
          type="button"
          class="absolute bottom-4 left-1/2 z-10 -translate-x-1/2 rounded-full bg-primary px-4 py-2 text-xs font-medium text-white shadow-lg"
          @click="resumeFollow"
        >
          有新进展 · 回到最新 ↓
        </button>
      </div>
    </div>

  <ReportViewAssistant
    v-model="reportViewAssistantOpen"
    :state="reportViewState"
    :loading="reportViewLoading"
    :load-error="reportViewError"
    @saved="applyReportViewState"
    @retry-load="loadReportViewPreferences"
  />

  <PromptPreviewDialog
    :model-value="pptPreviewDialogOpen"
    :preview="reportPreviewForDialog"
    :loading="pptPreparing"
    :confirming="pptConfirming"
    :error="pptPreviewError"
    :expired="reportPreviewExpired"
    :seconds-left="reportPreviewSecondsLeft"
    edit-label="本次附加要求（可选）"
    edit-allow-empty
    :edit-value="extra"
    @update:model-value="handlePptPreviewVisibility"
    @confirm="confirmOctopPreview"
    @retry="retryOctopPreview"
    @repreview="handlePptPreviewTextEdit"
  />
  </div>

</template>

<style scoped>
.report-body :deep(h1) {
  font-size: 22px;
  font-weight: 600;
  margin: 0 0 16px;
  padding-bottom: 8px;
  border-bottom: 2px solid #2b6cf6;
}
.report-body :deep(h2) {
  font-size: 16px;
  font-weight: 600;
  margin: 18px 0 8px;
}
.report-body :deep(h3) {
  font-size: 14px;
  font-weight: 600;
  margin: 12px 0 6px;
}
.report-body :deep(p) {
  margin: 6px 0;
  line-height: 1.85;
}
.report-body :deep(ul) {
  margin: 6px 0 6px 20px;
  padding: 0;
  list-style: disc;
}
.report-body :deep(li) {
  margin: 3px 0;
  line-height: 1.8;
}

.prose-doc {
  max-width: 860px;
  line-height: 1.85;
  font-size: 13.5px;
}
.prose-doc :deep(h1) {
  margin: 18px 0 10px;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--el-border-color-lighter, #eeeef2);
  font-size: 20px;
  font-weight: 650;
}
.prose-doc :deep(h2) {
  margin: 22px 0 8px;
  font-size: 16px;
  font-weight: 650;
  color: var(--el-color-primary, #4f6ef7);
}
.prose-doc :deep(h3) {
  margin: 16px 0 6px;
  font-size: 14px;
  font-weight: 600;
}
.prose-doc :deep(p) {
  margin: 8px 0;
}
.prose-doc :deep(p),
.prose-doc :deep(li),
.prose-doc :deep(td) {
  word-break: normal;
  overflow-wrap: break-word;
}
.prose-doc :deep(strong) {
  color: var(--el-text-color-primary, #111827);
}
.prose-doc :deep(ul),
.prose-doc :deep(ol) {
  margin: 6px 0 10px;
  padding-left: 20px;
}
.prose-doc :deep(li) {
  margin: 4px 0;
}
.prose-doc :deep(blockquote) {
  margin: 10px 0;
  padding: 6px 12px;
  border-left: 3px solid var(--el-color-primary-light-5, #a9b6ff);
  border-radius: 0 6px 6px 0;
  background: var(--el-color-primary-light-9, #f5f7ff);
  color: var(--el-text-color-regular, #4b5563);
}
.prose-doc :deep(table) {
  width: 100%;
  margin: 12px 0;
  border-collapse: collapse;
  font-size: 12.5px;
}
.prose-doc :deep(th),
.prose-doc :deep(td) {
  padding: 6px 10px;
  border: 1px solid var(--el-border-color-lighter, #eeeef2);
}
.prose-doc :deep(th) {
  background: var(--el-fill-color-light, #f7f8fa);
  font-weight: 600;
}
.prose-doc :deep(code) {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--el-fill-color, #f2f3f5);
  font-size: 12px;
}

/* ---------- 报告阅读预览（纸张排版 + 章节目录） ---------- */
.report-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}
.report-format-group {
  display: inline-flex;
  gap: 2px;
  padding: 3px;
  border-radius: 10px;
  background: var(--el-fill-color-light, #f3f4f6);
}
.report-format-btn {
  padding: 5px 10px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--el-text-color-secondary, #6b7280);
  font-size: 12px;
  white-space: nowrap;
  cursor: pointer;
}
.report-format-btn.is-active {
  background: var(--el-bg-color, #fff);
  color: var(--el-color-primary, #409eff);
  font-weight: 600;
  box-shadow: 0 1px 2px rgb(16 24 40 / 8%);
}
.report-edit-btn {
  padding: 5px 10px;
  border: 1px solid var(--el-border-color, #e5e7eb);
  border-radius: 8px;
  background: var(--el-bg-color, #fff);
  color: var(--el-text-color-regular, #374151);
  font-size: 12px;
  cursor: pointer;
}
.report-edit-btn:hover {
  border-color: var(--el-color-primary-light-5, #a0cfff);
  color: var(--el-color-primary, #409eff);
}
.report-toolbar-hint {
  font-size: 11px;
  color: var(--el-text-color-secondary, #9ca3af);
}
.report-toolbar-hint.is-editing {
  color: #b45309;
}
.report-toolbar-count {
  margin-left: auto;
  font-size: 11px;
  color: var(--el-text-color-secondary, #9ca3af);
  white-space: nowrap;
}
.report-format-note {
  margin-bottom: 12px;
  padding: 8px 12px;
  border-radius: 10px;
  background: var(--el-color-primary-light-9, #eff6ff);
  color: var(--el-color-primary, #1d4ed8);
  font-size: 12px;
  line-height: 1.6;
}
.report-inline-link {
  margin-left: 6px;
  border: 0;
  background: none;
  color: inherit;
  text-decoration: underline;
  cursor: pointer;
}
.report-edit-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter, #e5e7eb);
  border-radius: 14px;
  background: var(--el-bg-color, #fff);
}
.report-edit-boxhead {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 12px;
  color: var(--el-text-color-secondary, #6b7280);
  font-size: 11px;
}
.report-edit-boxhead span:first-child {
  color: var(--el-text-color-regular, #374151);
  font-weight: 600;
}
.report-edit-textarea {
  width: 100%;
  height: 60vh;
  min-height: 320px;
  padding: 12px;
  resize: vertical;
  border: 1px solid var(--el-border-color-lighter, #e5e7eb);
  border-radius: 10px;
  background: var(--el-fill-color-blank, #fbfcfe);
  color: var(--el-text-color-regular, #1f2937);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 13px;
  line-height: 1.75;
}
.report-reader {
  --rva-paper-inline: 30px;
  --rva-toc-col: 184px;
  display: grid;
  grid-template-columns: var(--rva-toc-col) minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}
.report-toc {
  position: sticky;
  top: 0;
  align-self: start;
  padding: 2px 0 8px;
}
.report-toc-label {
  margin-bottom: 8px;
  color: var(--el-text-color-secondary, #9ca3af);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.12em;
}
.report-toc-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  border-left: 2px solid var(--el-border-color-lighter, #eef0f4);
}
.report-toc-item {
  display: block;
  width: 100%;
  margin-left: -2px;
  padding: 6px 8px 6px 10px;
  overflow: hidden;
  border: 0;
  border-left: 2px solid transparent;
  border-radius: 0 6px 6px 0;
  background: transparent;
  color: var(--el-text-color-secondary, #6b7280);
  font-size: 12px;
  line-height: 1.45;
  text-align: left;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
}
.report-toc-item:hover {
  background: var(--el-color-primary-light-9, #f5f7ff);
  color: var(--el-color-primary, #409eff);
}
.report-toc-item.is-active {
  border-left-color: var(--el-color-primary, #409eff);
  background: var(--el-color-primary-light-9, #f5f7ff);
  color: var(--el-color-primary, #409eff);
  font-weight: 600;
}
.report-toc-level-3 {
  padding-left: 22px;
  font-size: 11.5px;
}
.report-toc-foot {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--el-border-color-lighter, #eef0f4);
  color: var(--el-text-color-secondary, #9ca3af);
  font-size: 11px;
  line-height: 1.7;
}
.report-paper {
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--el-border-color-lighter, #e8ebf1);
  border-radius: 16px;
  background: var(--el-bg-color, #fff);
  box-shadow: 0 1px 2px rgb(16 24 40 / 4%), 0 16px 36px -28px rgb(16 24 40 / 35%);
}
.report-paper-head {
  padding: 24px var(--rva-paper-inline) 18px;
  border-bottom: 1px solid var(--el-border-color-lighter, #eef0f4);
  background: linear-gradient(135deg, var(--el-color-primary-light-9, #f8faff) 0%, var(--el-bg-color, #fff) 62%);
}
.report-paper-kicker {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  color: var(--el-text-color-secondary, #6b7280);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
}
.report-paper-chip {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--el-fill-color-light, #f3f4f6);
  color: var(--el-text-color-secondary, #6b7280);
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0;
}
.report-paper-chip.is-fresh {
  background: #ecfdf5;
  color: #047857;
}
.report-paper-title {
  margin: 8px 0 10px;
  color: var(--el-text-color-primary, #111827);
  font-size: 24px;
  font-weight: 650;
  line-height: 1.35;
  letter-spacing: -0.01em;
  overflow-wrap: anywhere;
}
.report-paper-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
  color: var(--el-text-color-secondary, #6b7280);
  font-size: 11.5px;
}
.report-paper-meta span {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}
.report-paper-meta span + span::before {
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: var(--el-border-color, #d1d5db);
  content: '';
}
.report-paper-body {
  padding: 8px var(--rva-paper-inline) 22px;
}
.report-paper-body .prose-doc {
  max-width: none;
  font-size: var(--rva-font-size, 15px);
  line-height: var(--rva-line-height, 1.85);
}
/* md-editor-v3 的内层预览容器自带 16px 字号；不覆盖会把正文的字号偏好挡住。 */
.report-paper-body .prose-doc :deep(.md-editor-preview) {
  font-size: var(--rva-font-size, 15px);
  line-height: var(--rva-line-height, 1.85);
}
.report-paper-body .prose-doc :deep(h2) {
  margin: 28px 0 10px;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--el-border-color-lighter, #eef0f4);
  color: var(--el-text-color-primary, #111827);
  font-size: calc(var(--rva-font-size, 15px) + 2px);
  font-weight: 650;
  line-height: 1.35;
  scroll-margin-top: 20px;
}
.report-paper-body .prose-doc :deep(h3) {
  margin: 18px 0 6px;
  color: var(--el-text-color-primary, #1f2937);
  font-size: calc(var(--rva-font-size, 15px) + 0.5px);
  font-weight: 600;
  line-height: 1.45;
  scroll-margin-top: 20px;
}
.report-paper-body .prose-doc :deep(p) {
  margin: 10px 0;
  color: var(--el-text-color-regular, #374151);
  line-height: var(--rva-line-height, 1.85);
}
.report-paper-body .prose-doc :deep(li) {
  margin: 5px 0;
  color: var(--el-text-color-regular, #374151);
  line-height: var(--rva-line-height, 1.85);
}
.report-paper-body .prose-doc :deep(table) {
  font-size: calc(var(--rva-font-size, 15px) - 1.5px);
}
.report-paper-body .prose-doc :deep(th) {
  background: var(--el-fill-color-light, #f7f8fa);
}
.report-paper-body .prose-doc :deep(blockquote) {
  border-radius: 0 8px 8px 0;
}
.report-paper-foot {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 16px;
  padding: 12px var(--rva-paper-inline);
  border-top: 1px solid var(--el-border-color-lighter, #eef0f4);
  background: var(--el-fill-color-lighter, #fafbfc);
  color: var(--el-text-color-secondary, #9ca3af);
  font-size: 11px;
}
/* ---------------- AI 调整页面：阅读展示偏好 ---------------- */
.report-ai-view-btn {
  border-color: var(--el-color-primary-light-7, #c6e2ff);
  background: var(--el-color-primary-light-9, #ecf5ff);
  color: var(--el-color-primary, #409eff);
  font-weight: 500;
}
.report-ai-view-btn:hover:not(:disabled) {
  border-color: var(--el-color-primary, #409eff);
  background: var(--el-color-primary-light-9, #ecf5ff);
  color: var(--el-color-primary, #409eff);
}
.report-ai-view-btn:focus-visible {
  outline: 2px solid var(--el-color-primary-light-5, #a0cfff);
  outline-offset: 1px;
}
.report-ai-view-btn:disabled {
  border-color: var(--el-border-color-lighter, #e5e7eb);
  background: transparent;
  color: var(--el-text-color-secondary, #9ca3af);
  cursor: not-allowed;
  opacity: 0.6;
}
.report-reader.is-width-wide {
  --rva-paper-inline: 24px;
  --rva-toc-col: 152px;
}
.report-reader.is-toc-hidden {
  grid-template-columns: minmax(0, 1fr);
}
/* 紧凑密度：压缩留白，不变动正文字号 */
.report-reader.is-density-compact .report-paper-head {
  padding-top: 16px;
  padding-bottom: 12px;
}
.report-reader.is-density-compact .report-paper-title {
  margin-top: 6px;
  margin-bottom: 8px;
}
.report-reader.is-density-compact .report-paper-body {
  padding-top: 4px;
  padding-bottom: 14px;
}
.report-reader.is-density-compact .report-paper-body .prose-doc :deep(h2) {
  margin-top: 20px;
  margin-bottom: 8px;
}
.report-reader.is-density-compact .report-paper-body .prose-doc :deep(h3) {
  margin-top: 12px;
  margin-bottom: 4px;
}
.report-reader.is-density-compact .report-paper-body .prose-doc :deep(p) {
  margin-top: 6px;
  margin-bottom: 6px;
}
.report-reader.is-density-compact .report-paper-body .prose-doc :deep(li) {
  margin-top: 2px;
  margin-bottom: 2px;
}
.report-reader.is-density-compact .report-paper-body .prose-doc :deep(table th),
.report-reader.is-density-compact .report-paper-body .prose-doc :deep(table td) {
  padding-top: 4px;
  padding-bottom: 4px;
}
.report-reader.is-density-compact .report-paper-foot {
  padding-top: 8px;
  padding-bottom: 8px;
}
.report-paper-body .prose-doc :deep(td),
.report-paper-body .prose-doc :deep(th) {
  line-height: var(--rva-line-height, 1.85);
}
/* 暖色纸张：长期阅读时的米色纸张和暖棕文字 */
.report-reader.is-theme-warm {
  --el-bg-color: #fbf4e4;
  --el-text-color-primary: #3f2f1f;
  --el-text-color-regular: #594733;
  --el-text-color-secondary: #806b53;
  --el-border-color: #d7c3a2;
  --el-border-color-lighter: #e7d7ba;
  --el-fill-color-light: #f2e5cb;
  --el-fill-color-lighter: #f9f0df;
  --el-color-primary: #9a5c23;
  --el-color-primary-light-5: #c79a68;
  --el-color-primary-light-7: #e3c9a6;
  --el-color-primary-light-9: #f6e8cf;
}
.report-reader.is-theme-warm .report-paper {
  border-color: #e3d1b4;
  background: #fbf4e4;
  box-shadow: 0 1px 2px rgb(92 64 24 / 5%), 0 16px 36px -28px rgb(92 64 24 / 35%);
}
.report-reader.is-theme-warm .report-paper-head {
  border-bottom-color: #e7d5b7;
  background: linear-gradient(135deg, #f6e5c8 0%, #fbf4e4 70%);
}
.report-reader.is-theme-warm .report-paper-chip.is-fresh {
  background: #edf2d9;
  color: #55672d;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc {
  color: #4e3c29;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(strong) {
  color: #3f2d1b;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(a) {
  color: #8a4f1d;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(blockquote) {
  border-left-color: #bd8d55;
  background: #f3e4ca;
  color: #6b5338;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(hr) {
  border-color: #e1cfb0;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(pre) {
  border: 1px solid #e3d0ad;
  background: #f1e3ca;
  color: #4b3823;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(code) {
  border-radius: 4px;
  background: #f1e2c8;
  color: #7a4a22;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(pre code) {
  background: transparent;
  color: inherit;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(th),
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(td) {
  border-color: #e3d1b4;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(th) {
  background: #f1e2c8;
  color: #4a3723;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(tr:nth-child(2n)) {
  background: #f7ecd7;
}
.report-reader.is-theme-warm .report-paper-body .prose-doc :deep(mark) {
  background: #ecd9a8;
  color: #4a3723;
}
/* 黑白打印：去掉彩色底纹和阴影，保留清晰的黑白层次 */
.report-reader.is-theme-print {
  --el-bg-color: #ffffff;
  --el-text-color-primary: #111111;
  --el-text-color-regular: #222222;
  --el-text-color-secondary: #555555;
  --el-border-color: #9ca3af;
  --el-border-color-lighter: #d1d5db;
  --el-fill-color-light: #f3f3f3;
  --el-fill-color-lighter: #fafafa;
  --el-color-primary: #222222;
  --el-color-primary-light-5: #777777;
  --el-color-primary-light-7: #aaaaaa;
  --el-color-primary-light-9: #f3f3f3;
}
.report-reader.is-theme-print .report-paper {
  border-color: #bdbdbd;
  background: #ffffff;
  box-shadow: none;
}
.report-reader.is-theme-print .report-paper-head {
  border-bottom-color: #bdbdbd;
  background: #ffffff;
}
.report-reader.is-theme-print .report-paper-chip,
.report-reader.is-theme-print .report-paper-chip.is-fresh {
  border: 1px solid #bdbdbd;
  background: #f3f3f3;
  color: #333333;
}
.report-reader.is-theme-print .report-paper-body .prose-doc {
  color: #111111;
}
.report-reader.is-theme-print .report-paper-body .prose-doc :deep(a) {
  color: #111111;
  text-decoration: underline;
}
.report-reader.is-theme-print .report-paper-body .prose-doc :deep(blockquote) {
  border-left-color: #9ca3af;
  background: #f5f5f5;
  color: #333333;
}
.report-reader.is-theme-print .report-paper-body .prose-doc :deep(hr) {
  border-color: #bdbdbd;
}
.report-reader.is-theme-print .report-paper-body .prose-doc :deep(pre) {
  border: 1px solid #bdbdbd;
  background: #f5f5f5;
  color: #111111;
}
.report-reader.is-theme-print .report-paper-body .prose-doc :deep(code) {
  background: #eeeeee;
  color: #111111;
}
.report-reader.is-theme-print .report-paper-body .prose-doc :deep(pre code) {
  background: transparent;
  color: inherit;
}
.report-reader.is-theme-print .report-paper-body .prose-doc :deep(th),
.report-reader.is-theme-print .report-paper-body .prose-doc :deep(td) {
  border-color: #bdbdbd;
}
.report-reader.is-theme-print .report-paper-body .prose-doc :deep(th) {
  background: #ececec;
  color: #111111;
}
.report-reader.is-theme-print .report-paper-body .prose-doc :deep(tr:nth-child(2n)) {
  background: #f5f5f5;
}
.report-reader.is-theme-print .report-paper-body .prose-doc :deep(mark) {
  background: #e5e5e5;
  color: #111111;
}

@media (max-width: 1250px) {
  .report-reader {
    grid-template-columns: minmax(0, 1fr);
  }
  .report-toc {
    display: none;
  }
}
@media (max-width: 900px) {
  .report-layout {
    flex-direction: column;
    gap: 0.75rem;
    overflow: hidden;
    padding: 0.75rem;
  }
  .report-settings-col {
    width: 100%;
    height: auto;
    max-height: 36%;
    min-height: 0;
    flex: 0 1 auto;
  }
  .report-main-col {
    width: 100%;
    height: auto;
    min-height: 0;
    flex: 1 1 0%;
  }
}
@media (max-width: 760px) {
  .report-paper-head {
    padding: 18px 16px 14px;
  }
  .report-paper-title {
    font-size: 20px;
  }
  .report-paper-body {
    padding: 6px 16px 18px;
  }
  .report-paper-foot {
    padding: 10px 16px;
  }
  .report-toolbar-count {
    margin-left: 0;
  }
  .report-edit-textarea {
    height: 50vh;
  }
}
</style>
