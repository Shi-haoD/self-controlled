<script lang="ts" setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';

import { storeToRefs } from 'pinia';

import { useAccessStore } from '@vben/stores';

import { useAiAssistantStore } from '#/store';
import { useRoute, useRouter } from 'vue-router';

import { ElMessage, ElMessageBox } from 'element-plus';

import {
  aiApi,
  type AiConversation,
  type AiExpert,
  type AiExpertSummary,
  type AiMessageStep,
  type AiWorkspaceFile,
} from '#/api/ai';
import {
  aiPlatformApi,
  type AiApproval,
  type AiCitation,
  type AiQuestion,
  type AiQuestionAnswerItem,
  type AiQuestionItem,
  type AiSkill,
  type AiSkillSummary,
} from '#/api/ai/platform';
import { aiPromptApi, type AiChatPreview } from '#/api/ai/prompt';
import PromptPreviewDialog from '#/components/ai-prompt-preview/PromptPreviewDialog.vue';
import { usePromptPreviewGate } from '#/components/ai-prompt-preview/use-prompt-preview';
import { useAvailableModels } from '#/components/model-picker/use-available-models';
import {
  type AiDocumentArtifactInfo,
  artifactOfResult,
  downloadErrorText,
  fmtBytes,
  isSkillUsable,
  quickPromptsOf,
  triggerBlobDownload,
} from '#/views/ai/agent/utils';

interface ChatStep extends AiMessageStep {
  running?: boolean;
  citations?: AiCitation[];
  approvalId?: null | number;
  questionId?: null | number;
  documents?: AiDocumentArtifactInfo[];
}

interface ChatApproval extends AiApproval {
  status: string;
}

interface ChatQuestion extends AiQuestion {
  status: string;
}

interface ChatMsg {
  role: 'assistant' | 'user';
  content: string;
  pending?: boolean;
  error?: boolean;
  steps?: ChatStep[];
  runStatus?: string;
  runError?: string;
  runId?: number;
  approvals?: ChatApproval[];
  questions?: ChatQuestion[];
  expert?: AiExpertSummary | null;
  /** 本次消息是否来自用户确认过的提示词预览。 */
  confirmed?: boolean;
  /** 发送失败后重新查看/发送所需的原始输入。 */
  retryText?: string;
  /** 本次错误要求重新走一遍预览确认（例如 4020/预览已失效）。 */
  retryNeedsPreview?: boolean;
}

interface ModelGroup {
  provider: string;
  models: Array<{ label: string; value: string }>;
}

type SkillOption = AiSkill | AiSkillSummary;
/** 选择「专家默认」时只省略 skillId，由后端按专家的有效绑定集合解析；不会偷偷退化成无技能。 */
const EXPERT_DEFAULT_SKILL = -1;

const accessStore = useAccessStore();
const apiBase =
  (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

const TOOLS_STORAGE_KEY = 'sc-ai-assistant-readonly-tools';
const NEAR_BOTTOM_GAP = 48;
const toolsHint =
  '开启后 AI 可以调用Agent 工具查询数据；关闭后仅进行普通对话，并取消已选专家。';
const EXPERT_AUTO_NOTE = '已自动开启Agent 工具：专家仅支持 Agent 模式。';
const EXPERT_OFF_NOTE =
  '已关闭Agent 工具并取消专家选择：专家仅支持 Agent 模式，当前为普通对话。';
const EXPERT_MISMATCH_NOTE =
  '专家仅支持 Agent 模式。已取消专家选择，当前为普通对话。';

const assistantStore = useAiAssistantStore();
const { open, pendingExpertRequest } = storeToRefs(assistantStore);
const { openAssistant } = assistantStore;
const route = useRoute();
const router = useRouter();
const isChatRoute = computed(
  () => route.path.replace(/\/+$/, '') === '/ai/chat',
);
const assistantModalClass = computed(() =>
  isChatRoute.value
    ? 'sc-ai-assist-modal sc-ai-assist-modal--page'
    : 'sc-ai-assist-modal',
);
let wasChatRoute = false;
function syncChatPageBounds() {
  if (!isChatRoute.value) return;
  const host = document.getElementById('__vben_main_content');
  const top = host ? Math.max(0, Math.round(host.getBoundingClientRect().top)) : 88;
  document.documentElement.style.setProperty('--sc-ai-chat-top', top + 'px');
}
function enterFullScreenChat() {
  void router.push('/ai/chat');
}
function leaveFullScreenChat() {
  void router.push('/ai/agent?tab=overview');
}
watch(
  isChatRoute,
  (isChat) => {
    if (isChat) {
      if (!open.value) openAssistant();
      syncChatPageBounds();
    } else {
      document.documentElement.style.removeProperty('--sc-ai-chat-top');
      if (wasChatRoute && open.value) open.value = false;
    }
    wasChatRoute = isChat;
  },
  { immediate: true, flush: 'post' },
);
onMounted(() => window.addEventListener('resize', syncChatPageBounds));
onBeforeUnmount(() => {
  window.removeEventListener('resize', syncChatPageBounds);
  document.documentElement.style.removeProperty('--sc-ai-chat-top');
});
// 整页保留常驻会话侧栏；悬浮弹窗更紧凑，默认先让出对话宽度，点「历史」再展开。
const pageSidebarOpen = ref(true);
const dialogSidebarOpen = ref(false);
const sidebarOpen = computed({
  get: () => (isChatRoute.value ? pageSidebarOpen.value : dialogSidebarOpen.value),
  set: (value: boolean) => {
    if (isChatRoute.value) pageSidebarOpen.value = value;
    else dialogSidebarOpen.value = value;
  },
});
const mobileHistoryOpen = ref(false);
const {
  catalog: modelCatalog,
  providers: catalogProviders,
  groups: catalogGroups,
  loading: catalogLoading,
  error: catalogError,
  hasModel,
  defaultProviderId,
  defaultModel,
  load: loadAvailableModels,
  refresh: refreshAvailableModels,
} = useAvailableModels({ autoLoad: false });
const conversationsLoaded = ref(false);
const modelKey = ref('');
const conversations = ref<AiConversation[]>([]);
const conversationId = ref<number | undefined>();
const messages = ref<ChatMsg[]>([]);
const input = ref('');
const sending = ref(false);
const loadingConv = ref(false);
const abortCtrl = ref<AbortController | null>(null);
const msgRef = ref<HTMLElement>();
const inputRef = ref<HTMLTextAreaElement>();
const otherOverlayOpen = ref(false);
const showBackToBottom = ref(false);
const autoFollow = ref(true);
const toolsEnabled = ref(readToolsPreference());
interface WorkspaceFileRef {
  path: string;
  name: string;
}
interface WorkspaceFileUsage {
  usageBytes: number;
  quotaBytes: number;
  total: number;
  limit: number;
  truncated: boolean;
}
const WORKSPACE_FILE_ACCEPT =
  '.txt,.md,.csv,.tsv,.json,.jsonl,.xml,.yaml,.yml,.log,.docx,.xlsx,.pptx,.pdf,.png,.jpg,.jpeg,.webp,.gif,.zip';
const WORKSPACE_FILE_TYPES = WORKSPACE_FILE_ACCEPT.split(',').map((ext) =>
  ext.slice(1),
);
const WORKSPACE_FILE_EXTENSIONS = new Set(
  WORKSPACE_FILE_ACCEPT.split(',').map((ext) => ext.slice(1)),
);
const WORKSPACE_FILE_MAX_BYTES = 10 * 1024 * 1024;
const WORKSPACE_FILES_LIMIT = 200;
// 仅保存在当前组件实例内存中（ref），不落 localStorage；文件属于当前对话的下一次输入。
const selectedWorkspaceFiles = ref<WorkspaceFileRef[]>([]);
const workspaceFileDialogOpen = ref(false);
const workspaceFileDraft = ref<WorkspaceFileRef[]>([]);
const workspaceFileItems = ref<AiWorkspaceFile[]>([]);
const workspaceFileUsage = ref<WorkspaceFileUsage | null>(null);
const workspaceFileLoading = ref(false);
const workspaceFileLoadError = ref('');
const workspaceFileQuery = ref('');
const workspaceFileUploading = ref(false);
const workspaceFileUploadError = ref('');
const workspaceFileInputRef = ref<HTMLInputElement>();
let workspaceFilesLoadSeq = 0;
const filteredWorkspaceFiles = computed(() => {
  const query = workspaceFileQuery.value.trim().toLowerCase();
  if (!query) return workspaceFileItems.value;
  return workspaceFileItems.value.filter((file) =>
    file.path.toLowerCase().includes(query),
  );
});
const closedStepGroups = ref<Set<number>>(new Set());
const skillId = ref<null | number>(null);
const skills = ref<AiSkill[]>([]);
const skillsLoading = ref(false);
const skillsError = ref('');
const experts = ref<AiExpert[]>([]);
const expertsLoading = ref(false);
const expertsError = ref('');
const expertId = ref<null | number>(null);
const expertModeNotice = ref('');
const selectedExpert = computed<AiExpert | null>(
  () => experts.value.find((expert) => expert.id === expertId.value) || null,
);
const selectedExpertSummary = computed<AiExpertSummary | null>(() => {
  const expert = selectedExpert.value;
  if (!expert) return null;
  return {
    id: expert.id,
    code: expert.code,
    name: expert.name,
    emoji: expert.emoji,
    version: versionText(expert.version),
  };
});
const selectedExpertPrompts = computed<string[]>(() =>
  selectedExpert.value ? quickPromptsOf(selectedExpert.value.quickPrompts) : [],
);
/**
 * 技能下拉的候选：已选专家时只展示该专家配套且可用的技能；
 * 没有配套清单（旧接口或空数据）时回退到全部可用技能。
 */
const skillOptions = computed<SkillOption[]>(() => {
  const expert = selectedExpert.value;
  const usable = skills.value.filter((skill) => isSkillUsable(skill));
  const rows = expert ? expertSkillRows(expert) : [];
  if (!expert || rows.length === 0) return usable;
  const seen = new Set<number>();
  const options: SkillOption[] = [];
  for (const skill of rows) {
    if (!isSkillUsable(skill) || seen.has(skill.id)) continue;
    seen.add(skill.id);
    options.push(skill);
  }
  return options;
});
const selectedExpertSkillCount = computed(() => {
  const binding = selectedExpert.value?.skillBinding;
  if (!binding) return 0;
  const count = Number(binding.effectiveSkillCount);
  if (Number.isFinite(count)) return count;
  return Array.isArray(binding.effectiveSkills) ? binding.effectiveSkills.length : 0;
});
const expertDefaultSkillLabel = computed(() => {
  const binding = selectedExpert.value?.skillBinding;
  if (binding && binding.configured === false) return '专家默认（未绑定）';
  return `专家默认（${selectedExpertSkillCount.value} 项）`;
});
const downloadingArtifactId = ref<number | null>(null);
const approvalBusyIds = ref<string[]>([]);
const questionBusyIds = ref<string[]>([]);
const questionDrafts = ref<Record<string, string>>({});
const approvalNow = ref(Date.now());
let approvalClock: number | undefined;

const mobileQuery =
  typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    ? window.matchMedia('(max-width: 760px)')
    : null;
const isMobile = ref(mobileQuery?.matches ?? false);

const suggestions = [
  '总结一下本周的工作要点',
  '帮我写一段述职报告开头',
  '根据项目信息生成汇报提纲',
  '我有哪些待办需要优先处理？',
];

const canUse = computed(() => {
  const codes = accessStore.accessCodes || [];
  return codes.includes('ai.chat.view');
});

const modelGroups = computed<ModelGroup[]>(() =>
  catalogGroups.value.map((p) => ({
    provider: p.name || '服务商 ' + p.id,
    models: p.models.map((m) => ({
      label: m.name || m.id,
      value: p.id + '::' + m.id,
    })),
  })),
);

const defaultLabel = computed(() => {
  if (defaultModel.value) {
    const provider = catalogProviders.value.find(
      (p) => p.id === defaultProviderId.value,
    );
    return (
      '默认模型（' +
      (provider?.name || '默认服务商') +
      ' · ' +
      defaultModel.value +
      '）'
    );
  }
  return '默认模型';
});

const modelPlaceholder = computed(() => {
  if (catalogLoading.value) return '正在加载可用模型…';
  if (catalogError.value) return '模型目录加载失败';
  if (!modelGroups.value.length) return '暂无可用模型';
  return '默认模型';
});

const modelNoDataText = computed(() => {
  if (catalogLoading.value) return '正在加载可用模型…';
  if (catalogError.value) return `模型目录加载失败：${catalogError.value}`;
  return '暂无可用模型，请联系管理员启用服务商';
});

/** 服务端目录刷新后清掉已停用/已移除的选择，重新交给后端默认模型。 */
function validateModelSelection() {
  const key = modelKey.value;
  if (!key) return;
  const idx = key.indexOf('::');
  const providerId = idx < 0 ? Number.NaN : Number(key.slice(0, idx));
  const model = idx < 0 ? '' : key.slice(idx + 2);
  if (!Number.isFinite(providerId) || !model || !hasModel(providerId, model)) {
    modelKey.value = '';
  }
}

watch(modelCatalog, validateModelSelection);

async function reloadModels() {
  const ok = await refreshAvailableModels();
  if (ok) ElMessage.success('模型列表已刷新');
  else if (catalogError.value) ElMessage.error(catalogError.value);
}

const fabVisible = computed(() => !open.value && !otherOverlayOpen.value);
const historyTitle = computed(() => {
  const expanded = isMobile.value ? mobileHistoryOpen.value : sidebarOpen.value;
  return expanded ? '收起历史会话' : '展开历史会话';
});
const fabAriaLabel = computed(() =>
  sending.value ? '打开 AI 助手，正在生成' : '打开 AI 助手',
);

function readToolsPreference() {
  try {
    return window.localStorage.getItem(TOOLS_STORAGE_KEY) !== 'false';
  } catch {
    return true;
  }
}

function saveToolsPreference(value: boolean) {
  try {
    window.localStorage.setItem(TOOLS_STORAGE_KEY, value ? 'true' : 'false');
  } catch {
    /* localStorage 不可用时仍保留本次会话内的选择 */
  }
}

watch(sending, (value) => assistantStore.setGenerating(value), { flush: 'sync' });

watch(toolsEnabled, (value) => {
  saveToolsPreference(value);
  if (value) {
    if (expertModeNotice.value === EXPERT_OFF_NOTE) {
      expertModeNotice.value = '';
    }
    void loadSkills();
    return;
  }
  if (expertId.value !== null) {
    expertId.value = null;
    expertModeNotice.value = EXPERT_OFF_NOTE;
    ElMessage.warning(EXPERT_OFF_NOTE);
  }
  if (selectedWorkspaceFiles.value.length > 0 || workspaceFileDialogOpen.value) {
    if (selectedWorkspaceFiles.value.length > 0) {
      ElMessage.warning(
        '已关闭 Agent 工具，工作区文件引用已取消；请重新开启 Agent 工具后再上传或引用。',
      );
    }
    resetWorkspaceFileSelection();
  }
});

watch(expertId, (value, oldValue) => {
  if (value === null) {
    if (oldValue !== null && expertModeNotice.value === EXPERT_AUTO_NOTE) {
      expertModeNotice.value = '';
    }
    return;
  }
  if (toolsEnabled.value) {
    expertModeNotice.value = '';
    return;
  }
  // 专家只在 Agent 模式生效：选择专家时自动开启Agent 工具，绝不发出 expertId + chat。
  toolsEnabled.value = true;
  expertModeNotice.value = EXPERT_AUTO_NOTE;
  ElMessage.warning(EXPERT_AUTO_NOTE);
});

// 专家切换后同步技能：保留新专家仍配套的当前技能，否则采用默认技能；
// 取消专家时若当前技能仍可用则保留，从而恢复全部可用技能。
watch(expertId, (value) => {
  syncSkillForExpert(
    experts.value.find((expert) => expert.id === value) ?? null,
  );
});

function dismissExpertModeNotice() {
  expertModeNotice.value = '';
}

/** 在切换模型、载入或新建会话后再次核对“专家必须处于 Agent 模式”的不变量。 */
function ensureExpertModeConsistent() {
  if (expertId.value === null || toolsEnabled.value) return;
  expertId.value = null;
  expertModeNotice.value = EXPERT_MISMATCH_NOTE;
  ElMessage.warning(EXPERT_MISMATCH_NOTE);
}

function fmtTime(t?: string) {
  if (!t) return '';
  const d = new Date(t);
  if (Number.isNaN(d.getTime())) return t;
  const p = (n: number) => String(n).padStart(2, '0');
  return (
    d.getMonth() +
    1 +
    '/' +
    d.getDate() +
    ' ' +
    p(d.getHours()) +
    ':' +
    p(d.getMinutes())
  );
}

function formatDuration(ms?: number) {
  if (ms == null || !Number.isFinite(ms)) return '—';
  if (ms < 1000) return Math.round(ms) + ' ms';
  if (ms < 60_000) {
    const seconds = ms / 1000;
    return (Number.isInteger(seconds) ? String(seconds) : seconds.toFixed(1)) + ' 秒';
  }
  const minutes = Math.floor(ms / 60_000);
  const seconds = Math.round((ms % 60_000) / 1000);
  return minutes + ' 分 ' + seconds + ' 秒';
}

function prettyValue(value: unknown): string {
  if (value === undefined || value === null) return '';
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (
      (trimmed.startsWith('{') && trimmed.endsWith('}')) ||
      (trimmed.startsWith('[') && trimmed.endsWith(']'))
    ) {
      try {
        return JSON.stringify(JSON.parse(trimmed), null, 2);
      } catch {
        /* 不是 JSON，按原文本展示 */
      }
    }
    return value;
  }
  try {
    return JSON.stringify(value, null, 2) ?? String(value);
  } catch {
    return String(value);
  }
}

function formatStepArgs(args: unknown) {
  return prettyValue(args) || '（无参数）';
}

function formatStepResult(result?: string) {
  if (!result || !result.trim()) return '（无返回内容）';
  return result;
}

function hasStepArgs(step: ChatStep) {
  return step.args !== undefined && step.args !== null;
}

function stepHasResult(step: ChatStep) {
  return step.result !== undefined && step.result !== null;
}

function stepHasDetails(step: ChatStep) {
  return hasStepArgs(step) || stepHasResult(step);
}

function stepState(step: ChatStep): 'error' | 'running' | 'success' | 'unknown' {
  if (step.running) return 'running';
  if (step.ok === false || step.error) return 'error';
  if (step.ok === true) return 'success';
  return 'unknown';
}

function stepStateLabel(step: ChatStep) {
  switch (stepState(step)) {
    case 'running': {
      return '执行中';
    }
    case 'success': {
      return '成功';
    }
    case 'error': {
      return '失败';
    }
    default: {
      return '已返回';
    }
  }
}

function stepStateIcon(step: ChatStep) {
  switch (stepState(step)) {
    case 'success': {
      return '✓';
    }
    case 'error': {
      return '✕';
    }
    default: {
      return '·';
    }
  }
}

function stepErrorText(step: ChatStep) {
  const explicit = (step.error || '').trim();
  if (explicit) return explicit;
  if (step.ok === false && step.result && step.result.trim()) {
    return step.result;
  }
  return '工具执行失败（未返回错误详情）';
}

function stepsState(steps?: ChatStep[]) {
  if (!steps?.length) return 'success';
  if (steps.some((step) => stepState(step) === 'running')) return 'running';
  if (steps.some((step) => stepState(step) === 'error')) return 'error';
  return 'success';
}

function stepsSummary(steps?: ChatStep[]) {
  const list = steps || [];
  const running = list.filter((step) => stepState(step) === 'running').length;
  const failed = list.filter((step) => stepState(step) === 'error').length;
  if (running > 0) return running + ' 个执行中 · 共 ' + list.length + ' 步';
  if (failed > 0) return '共 ' + list.length + ' 步 · ' + failed + ' 步失败';
  return '共 ' + list.length + ' 步已完成';
}

function pendingText(m: ChatMsg) {
  const waitingQuestion = m.questions?.find(
    (question) => questionDisplayStatus(question) === 'pending',
  );
  if (waitingQuestion) {
    return (
      '等待你的回答：' +
      (waitingQuestion.questions[0]?.header ||
        waitingQuestion.questions[0]?.question ||
        '补充信息') +
      '…'
    );
  }
  const waiting = m.approvals?.find(
    (approval) => approvalDisplayStatus(approval) === 'pending',
  );
  if (waiting) {
    return '等待审批：' + (waiting.title || waiting.toolName || '写操作') + '…';
  }
  const running = m.steps?.find((step) => step.running);
  if (running) {
    return '正在执行Agent 工具：' + (running.title || running.name) + '…';
  }
  if (m.steps?.some((step) => stepState(step) === 'error')) {
    return 'Agent 工具执行失败，正在整理回复…';
  }
  if (m.confirmed && !m.content) return '已确认，正在发送…';
  return m.content ? '正在生成回复…' : '正在思考…';
}

function normalizeSteps(raw: unknown): ChatStep[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((item) => item && typeof item === 'object')
    .map((item, index) => {
      const value = item as Record<string, unknown>;
      const rawId = value.id;
      const id =
        typeof rawId === 'number' || typeof rawId === 'string'
          ? rawId
          : 'history-step-' + index;
      const step: ChatStep = {
        id,
        name:
          typeof value.name === 'string' && value.name ? value.name : '工具',
        title:
          typeof value.title === 'string' && value.title
            ? value.title
            : undefined,
        args: value.args,
        result:
          typeof value.result === 'string'
            ? value.result
            : value.result == null
              ? undefined
              : prettyValue(value.result),
        ok: typeof value.ok === 'boolean' ? value.ok : undefined,
        error:
          typeof value.error === 'string' && value.error
            ? value.error
            : undefined,
        durationMs:
          typeof value.durationMs === 'number' &&
          Number.isFinite(value.durationMs)
            ? value.durationMs
            : undefined,
        citations: extractCitations(value.citations, value.result),
        approvalId: numberOrNull(value.approvalId),
        questionId: numberOrNull(value.questionId),
        running: false,
      };
      step.documents = documentsOfStep(step);
      return step;
    });
}

function numberOrNull(value: unknown): null | number {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

function normalizeApproval(raw: unknown): ChatApproval | null {
  if (!raw || typeof raw !== 'object') return null;
  const value = raw as Record<string, unknown>;
  const id = numberOrNull(value.id);
  if (id === null) return null;
  return {
    id,
    runId: numberOrNull(value.runId),
    stepId: numberOrNull(value.stepId),
    conversationId: numberOrNull(value.conversationId),
    userId: numberOrNull(value.userId) ?? undefined,
    toolName: typeof value.toolName === 'string' ? value.toolName : undefined,
    title: typeof value.title === 'string' ? value.title : undefined,
    args: value.args,
    summary: typeof value.summary === 'string' ? value.summary : undefined,
    riskLevel: typeof value.riskLevel === 'string' ? value.riskLevel : undefined,
    status:
      typeof value.status === 'string' && value.status ? value.status : 'pending',
    decidedBy: numberOrNull(value.decidedBy),
    decidedAt: typeof value.decidedAt === 'string' ? value.decidedAt : undefined,
    expiresAt: typeof value.expiresAt === 'string' ? value.expiresAt : undefined,
    reason: typeof value.reason === 'string' ? value.reason : undefined,
    result: value.result,
    createTime: typeof value.createTime === 'string' ? value.createTime : undefined,
    updateTime: typeof value.updateTime === 'string' ? value.updateTime : undefined,
  };
}

function normalizeApprovals(raw: unknown): ChatApproval[] {
  if (!Array.isArray(raw)) return [];
  const list: ChatApproval[] = [];
  for (const item of raw) {
    const approval = normalizeApproval(item);
    if (approval) list.push(approval);
  }
  return list;
}

function normalizeQuestion(raw: unknown): ChatQuestion | null {
  if (!raw || typeof raw !== 'object') return null;
  const value = raw as Record<string, unknown>;
  const id = numberOrNull(value.id);
  if (id === null) return null;
  const items: AiQuestionItem[] = [];
  if (Array.isArray(value.questions)) {
    for (const entry of value.questions) {
      if (!entry || typeof entry !== 'object') continue;
      const row = entry as Record<string, unknown>;
      const question =
        typeof row.question === 'string' ? row.question.trim() : '';
      if (!question) continue;
      const options = Array.isArray(row.options)
        ? row.options
            .filter((option): option is string => typeof option === 'string')
            .map((option) => option.trim())
            .filter(Boolean)
        : undefined;
      items.push({
        question,
        header:
          typeof row.header === 'string' && row.header.trim()
            ? row.header.trim()
            : undefined,
        options: options?.length ? options : undefined,
        multiSelect: row.multiSelect === true || row.multi_select === true,
      });
    }
  }
  if (!items.length) return null;
  return {
    id,
    runId: numberOrNull(value.runId),
    stepId: numberOrNull(value.stepId),
    conversationId: numberOrNull(value.conversationId),
    userId: numberOrNull(value.userId) ?? undefined,
    questions: items,
    status:
      typeof value.status === 'string' && value.status ? value.status : 'pending',
    answer: typeof value.answer === 'string' ? value.answer : null,
    answeredBy: numberOrNull(value.answeredBy),
    answeredAt:
      typeof value.answeredAt === 'string' ? value.answeredAt : undefined,
    expiresAt: typeof value.expiresAt === 'string' ? value.expiresAt : undefined,
    createTime:
      typeof value.createTime === 'string' ? value.createTime : undefined,
    updateTime:
      typeof value.updateTime === 'string' ? value.updateTime : undefined,
  };
}

function normalizeQuestions(raw: unknown): ChatQuestion[] {
  if (!Array.isArray(raw)) return [];
  const list: ChatQuestion[] = [];
  for (const item of raw) {
    const question = normalizeQuestion(item);
    if (question) list.push(question);
  }
  return list;
}

function normalizeCitations(raw: unknown): AiCitation[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter(
      (item): item is Record<string, unknown> =>
        !!item && typeof item === 'object',
    )
    .map((item) => ({ ...item }) as AiCitation)
    .filter(
      (item) =>
        item.title !== undefined ||
        item.source !== undefined ||
        item.docId !== undefined ||
        item.url !== undefined,
    );
}

function extractCitations(direct: unknown, result: unknown): AiCitation[] {
  const fromDirect = normalizeCitations(direct);
  if (fromDirect.length) return fromDirect;
  if (typeof result === 'string' && result.trim()) {
    try {
      const parsed: unknown = JSON.parse(result);
      if (parsed && typeof parsed === 'object') {
        return normalizeCitations((parsed as Record<string, unknown>).citations);
      }
    } catch {
      /* result 不是 JSON，不包含 citations */
    }
    return [];
  }
  if (result && typeof result === 'object') {
    return normalizeCitations((result as Record<string, unknown>).citations);
  }
  return [];
}

function stepCitations(step: ChatStep): AiCitation[] {
  if (step.citations?.length) return step.citations;
  return extractCitations(undefined, step.result);
}

function parseResultObject(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  if (typeof value !== 'string' || !value.trim().startsWith('{')) return null;
  try {
    const parsed: unknown = JSON.parse(value);
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

function documentsOfStep(step: ChatStep): AiDocumentArtifactInfo[] {
  if (step.ok === false || step.error) return [];
  const parsed = parseResultObject(step.result);
  if (!parsed) return [];
  const raw = Array.isArray(parsed.artifacts) ? parsed.artifacts : [parsed];
  const docs: AiDocumentArtifactInfo[] = [];
  for (const item of raw) {
    const doc = artifactOfResult(item);
    if (doc && !docs.some((existing) => existing.artifactId === doc.artifactId)) {
      docs.push(doc);
    }
  }
  return docs;
}

async function downloadDocument(doc: AiDocumentArtifactInfo) {
  if (!doc.artifactId) {
    ElMessage.error('文档缺少下载标识，请刷新会话后重试');
    return;
  }
  if (downloadingArtifactId.value !== null) return;
  downloadingArtifactId.value = doc.artifactId;
  try {
    const blob = await aiApi.downloadArtifact(doc.artifactId);
    if (!(blob instanceof Blob)) {
      throw new Error('服务端未返回文档文件');
    }
    if ((blob.type || '').includes('application/json')) {
      let message = '文档下载失败，请稍后重试';
      try {
        const text = await blob.text();
        try {
          const parsed = JSON.parse(text) as Record<string, unknown>;
          if (typeof parsed.message === 'string' && parsed.message) {
            message = parsed.message;
          } else if (typeof parsed.detail === 'string' && parsed.detail) {
            message = parsed.detail;
          }
        } catch {
          /* 不是 JSON 时使用兜底文案 */
        }
      } catch {
        /* 读取错误响应失败时使用兜底文案 */
      }
      throw new Error(message);
    }
    triggerBlobDownload(blob, doc.filename || 'document');
    ElMessage.success('文档已开始下载');
  } catch (error) {
    ElMessage.error(
      await downloadErrorText(error, '文档下载失败，请稍后重试'),
    );
  } finally {
    downloadingArtifactId.value = null;
  }
}

function citationTitle(citation: AiCitation) {
  if (citation.title) return citation.title;
  if (citation.source) return citation.source;
  if (citation.docId !== undefined && citation.docId !== null) {
    return '知识 #' + citation.docId;
  }
  return '知识片段';
}

function citationMeta(citation: AiCitation) {
  const parts: string[] = [];
  if (citation.source) parts.push(citation.source);
  if (citation.docId !== undefined && citation.docId !== null) {
    parts.push('知识 #' + citation.docId);
  }
  if (citation.chunkIndex !== undefined && citation.chunkIndex !== null) {
    parts.push('片段 #' + citation.chunkIndex);
  }
  return parts.join(' · ');
}

/** 仅 http/https 的 citations[].url 才渲染为外链，拒绝其他协议。 */
function safeCitationUrl(citation: AiCitation): string | undefined {
  const raw = typeof citation.url === 'string' ? citation.url.trim() : '';
  if (!raw) return undefined;
  try {
    const parsed = new URL(raw);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.href;
    }
  } catch {
    /* 非法 URL 退回纯文本标题 */
  }
  return undefined;
}

/** 仅真正带 chunkId 的 R9 知识引用可直达引用片段；旧 docId 引用没有片段。 */
function citationChunkId(citation: AiCitation): number | undefined {
  const value =
    typeof citation.chunkId === 'number' ? citation.chunkId : Number(citation.chunkId);
  return Number.isInteger(value) && value > 0 ? value : undefined;
}

function citationChunkHref(citation: AiCitation): string | undefined {
  const chunkId = citationChunkId(citation);
  return chunkId
    ? router.resolve({
        path: '/ai/agent',
        query: { tab: 'knowledge-sources', chunk: String(chunkId) },
      }).href
    : undefined;
}

function openCitationChunk(citation: AiCitation) {
  const chunkId = citationChunkId(citation);
  if (!chunkId) return;
  open.value = false;
  void router.push({
    path: '/ai/agent',
    query: { tab: 'knowledge-sources', chunk: String(chunkId) },
  });
}

function approvalStatusLabel(status?: string) {
  switch ((status || 'pending').toLowerCase()) {
    case 'approved': {
      return '已批准';
    }
    case 'cancelled': {
      return '已取消';
    }
    case 'executed': {
      return '已执行';
    }
    case 'executing': {
      return '执行中';
    }
    case 'expired': {
      return '已过期';
    }
    case 'failed': {
      return '执行失败';
    }
    case 'pending': {
      return '待批准';
    }
    case 'rejected': {
      return '已拒绝';
    }
    case 'rolled_back': {
      return '已撤销';
    }
    default: {
      return status || '待批准';
    }
  }
}

function approvalStatusRank(status?: string) {
  switch ((status || 'pending').toLowerCase()) {
    case 'approved': {
      return 1;
    }
    case 'executing': {
      return 2;
    }
    case 'cancelled':
    case 'executed':
    case 'expired':
    case 'failed':
    case 'rejected': {
      return 3;
    }
    case 'rolled_back': {
      return 4;
    }
    default: {
      return 0;
    }
  }
}

function approvalTimeMs(value?: string) {
  if (!value) return 0;
  const parsed = new Date(value.replace(' ', 'T')).getTime();
  return Number.isFinite(parsed) ? parsed : 0;
}

function approvalDisplayStatus(approval: ChatApproval) {
  const status = (approval.status || 'pending').toLowerCase();
  if (
    status === 'pending' &&
    approvalTimeMs(approval.expiresAt) > 0 &&
    approvalTimeMs(approval.expiresAt) <= approvalNow.value
  ) {
    return 'expired';
  }
  return status;
}

function canDecideApproval(message: ChatMsg, approval: ChatApproval) {
  const runStatus = (message.runStatus || '').toLowerCase();
  if (runStatus === 'cancelled' || runStatus === 'error') return false;
  return approvalDisplayStatus(approval) === 'pending';
}

function approvalCountdown(approval: ChatApproval) {
  const expiresAt = approvalTimeMs(approval.expiresAt);
  if (!expiresAt) return '';
  const remaining = expiresAt - approvalNow.value;
  if (remaining <= 0) return '已到期';
  const seconds = Math.ceil(remaining / 1000);
  if (seconds < 60) return seconds + ' 秒后到期';
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) {
    return minutes + ' 分 ' + (seconds % 60) + ' 秒后到期';
  }
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return hours + ' 小时 ' + (minutes % 60) + ' 分后到期';
  return Math.floor(hours / 24) + ' 天后到期';
}

function approvalRiskLabel(riskLevel?: string) {
  switch ((riskLevel || '').toLowerCase()) {
    case 'high': {
      return '高风险';
    }
    case 'low': {
      return '低风险';
    }
    case 'medium': {
      return '中风险';
    }
    default: {
      return riskLevel || '风险未知';
    }
  }
}

function approvalStatusHint(approval: ChatApproval) {
  switch (approvalDisplayStatus(approval)) {
    case 'approved': {
      return '已批准，等待工具执行结果…';
    }
    case 'cancelled': {
      return '审批已取消，本次写操作不会执行。';
    }
    case 'executed': {
      return '工具已执行完成。';
    }
    case 'executing': {
      return '工具正在执行…';
    }
    case 'expired': {
      return '审批已过期，本次写操作不会执行。';
    }
    case 'failed': {
      return '工具执行失败。';
    }
    case 'rejected': {
      return '已拒绝，本次写操作不会执行。';
    }
    case 'rolled_back': {
      return '该写操作已撤销。';
    }
    default: {
      return '该工具会修改数据，确认后才会继续执行。';
    }
  }
}

function approvalArgsText(approval: ChatApproval) {
  const text = prettyValue(approval.args);
  if (!text) return '（无参数）';
  if (text.length <= 4000) return text;
  return text.slice(0, 4000) + '\n…（已截断）';
}

function isApprovalBusy(id: number) {
  return approvalBusyIds.value.includes(String(id));
}

function applyApprovalPatch(id: number, patch: Partial<ChatApproval>) {
  for (const message of messages.value) {
    for (const approval of message.approvals || []) {
      if (approval.id !== id) continue;
      const next: Partial<ChatApproval> = { ...patch };
      if (
        next.status &&
        approvalStatusRank(next.status) < approvalStatusRank(approval.status)
      ) {
        delete next.status;
      }
      Object.assign(approval, next);
    }
  }
}

async function decideChatApproval(
  approval: ChatApproval,
  decision: 'approved' | 'rejected',
) {
  if (approval.status !== 'pending' || isApprovalBusy(approval.id)) return;
  const owner = messages.value.find((message) =>
    (message.approvals || []).some((item) => item.id === approval.id),
  );
  if (owner && !canDecideApproval(owner, approval)) return;
  if (approvalDisplayStatus(approval) === 'expired') return;
  approvalBusyIds.value = [...approvalBusyIds.value, String(approval.id)];
  try {
    const saved = normalizeApproval(
      await aiPlatformApi.decideApproval(approval.id, { decision }),
    );
    if (saved) applyApprovalPatch(approval.id, saved);
    approvalNow.value = Date.now();
    ElMessage.success(
      decision === 'approved' ? '已批准，继续执行工具…' : '已拒绝本次操作',
    );
    scrollToBottom();
  } catch (error) {
    const message = errorMessage(error, '审批操作失败');
    if (message.includes('过期')) {
      applyApprovalPatch(approval.id, { status: 'expired' });
    }
    ElMessage.error(message);
  } finally {
    approvalBusyIds.value = approvalBusyIds.value.filter(
      (id) => id !== String(approval.id),
    );
  }
}

function attachHistoryApprovals(
  list: ChatMsg[],
  approvalList: ChatApproval[],
) {
  if (!approvalList.length) return;
  const byStep = new Map<string, ChatMsg>();
  for (const message of list) {
    if (message.role !== 'assistant') continue;
    for (const step of message.steps || []) {
      byStep.set(String(step.id), message);
    }
  }
  for (const approval of approvalList) {
    let target: ChatMsg | undefined;
    if (approval.stepId !== null && approval.stepId !== undefined) {
      target = byStep.get(String(approval.stepId));
    }
    if (
      !target &&
      approval.runId !== null &&
      approval.runId !== undefined
    ) {
      target = list.find(
        (message) =>
          message.role === 'assistant' &&
          message.runId !== undefined &&
          message.runId === approval.runId,
      );
    }
    if (!target) {
      target = [...list].reverse().find((message) => message.role === 'assistant');
    }
    if (!target) continue;
    if (!target.approvals) target.approvals = [];
    if (!target.approvals.some((item) => item.id === approval.id)) {
      target.approvals.push(approval);
    }
    if (approval.stepId !== null && approval.stepId !== undefined) {
      for (const step of target.steps || []) {
        if (String(step.id) === String(approval.stepId)) {
          step.approvalId = approval.id;
        }
      }
    }
  }
}

function questionStatusLabel(status?: string) {
  switch ((status || 'pending').toLowerCase()) {
    case 'answered': {
      return '已回答';
    }
    case 'cancelled': {
      return '已取消';
    }
    case 'expired': {
      return '已过期';
    }
    case 'pending': {
      return '等待回答';
    }
    case 'skipped': {
      return '已跳过';
    }
    default: {
      return status || '等待回答';
    }
  }
}

function questionStatusRank(status?: string) {
  return (status || 'pending').toLowerCase() === 'pending' ? 0 : 1;
}

function questionDisplayStatus(question: ChatQuestion) {
  const status = (question.status || 'pending').toLowerCase();
  if (
    status === 'pending' &&
    approvalTimeMs(question.expiresAt) > 0 &&
    approvalTimeMs(question.expiresAt) <= approvalNow.value
  ) {
    return 'expired';
  }
  return status;
}

function canAnswerQuestion(message: ChatMsg, question: ChatQuestion) {
  const runStatus = (message.runStatus || '').toLowerCase();
  if (
    runStatus === 'cancelled' ||
    runStatus === 'error' ||
    runStatus === 'success'
  ) {
    return false;
  }
  return questionDisplayStatus(question) === 'pending';
}

function questionStatusHint(status: string) {
  switch (status) {
    case 'answered': {
      return '回答已提交，AI 正在继续。';
    }
    case 'cancelled': {
      return '问题已取消，AI 不会继续等待该回答。';
    }
    case 'expired': {
      return '问题已过期，本次不会采用补充回答。';
    }
    case 'skipped': {
      return '你已跳过，AI 会依据现有信息谨慎继续并说明限制。';
    }
    default: {
      return 'AI 需要你补充信息后才能继续，请回答或跳过。';
    }
  }
}

function questionCountdown(question: ChatQuestion) {
  return approvalCountdown({ expiresAt: question.expiresAt } as ChatApproval);
}

function questionKey(questionId: number, questionIndex: number) {
  return String(questionId) + ':' + String(questionIndex);
}

function questionDraft(questionId: number, questionIndex: number) {
  return questionDrafts.value[questionKey(questionId, questionIndex)] || '';
}

function setQuestionDraft(
  questionId: number,
  questionIndex: number,
  value: string,
) {
  questionDrafts.value = {
    ...questionDrafts.value,
    [questionKey(questionId, questionIndex)]: value,
  };
}

function onQuestionInput(
  questionId: number,
  questionIndex: number,
  event: Event,
) {
  const target = event.target as HTMLTextAreaElement | null;
  setQuestionDraft(questionId, questionIndex, target?.value || '');
}

function pickQuestionOption(
  question: ChatQuestion,
  item: AiQuestionItem,
  questionIndex: number,
  option: string,
) {
  const current = questionDraft(question.id, questionIndex);
  if (!item.multiSelect) {
    setQuestionDraft(question.id, questionIndex, option);
    return;
  }
  const selected = current
    .split('、')
    .map((part) => part.trim())
    .filter(Boolean);
  const next = selected.includes(option)
    ? selected.filter((part) => part !== option)
    : [...selected, option];
  setQuestionDraft(question.id, questionIndex, next.join('、'));
}

function isQuestionOptionSelected(
  question: ChatQuestion,
  questionIndex: number,
  option: string,
) {
  return questionDraft(question.id, questionIndex)
    .split('、')
    .map((part) => part.trim())
    .includes(option);
}

function parseQuestionAnswerItems(question: ChatQuestion) {
  if (!question.answer || typeof question.answer !== 'string') return [];
  try {
    const parsed: unknown = JSON.parse(question.answer);
    if (!Array.isArray(parsed)) return [];
    const rows: Array<{ answer: string; questionIndex: number }> = [];
    for (const entry of parsed) {
      if (!entry || typeof entry !== 'object') continue;
      const row = entry as Record<string, unknown>;
      const questionIndex = numberOrNull(row.questionIndex);
      const answer = typeof row.answer === 'string' ? row.answer : '';
      if (questionIndex !== null && answer) rows.push({ questionIndex, answer });
    }
    return rows;
  } catch {
    return [];
  }
}

function questionItemAnswer(question: ChatQuestion, questionIndex: number) {
  return (
    parseQuestionAnswerItems(question).find(
      (item) => item.questionIndex === questionIndex,
    )?.answer || ''
  );
}

function isQuestionBusy(id: number) {
  return questionBusyIds.value.includes(String(id));
}

function applyQuestionPatch(id: number, patch: Partial<ChatQuestion>) {
  for (const message of messages.value) {
    for (const question of message.questions || []) {
      if (question.id !== id) continue;
      const next: Partial<ChatQuestion> = { ...patch };
      if (
        next.status &&
        questionStatusRank(next.status) < questionStatusRank(question.status)
      ) {
        delete next.status;
      }
      Object.assign(question, next);
    }
  }
}

async function submitQuestion(question: ChatQuestion, skipped = false) {
  if (isQuestionBusy(question.id)) return;
  const owner = messages.value.find((message) =>
    (message.questions || []).some((item) => item.id === question.id),
  );
  if (owner && !canAnswerQuestion(owner, question)) return;
  if (questionDisplayStatus(question) !== 'pending') return;
  let answers: AiQuestionAnswerItem[] = [];
  if (!skipped) {
    answers = question.questions
      .map((_, index) => ({
        questionIndex: index,
        answer: questionDraft(question.id, index).trim(),
      }))
      .filter((item) => item.answer);
    if (!answers.length) {
      ElMessage.warning('请填写至少一个回答，或选择跳过');
      return;
    }
  }
  questionBusyIds.value = [...questionBusyIds.value, String(question.id)];
  try {
    const saved = normalizeQuestion(
      await aiPlatformApi.answerQuestion(
        question.id,
        skipped ? { skipped: true } : { answers },
      ),
    );
    if (saved) applyQuestionPatch(question.id, saved);
    approvalNow.value = Date.now();
    ElMessage.success(
      skipped ? '已跳过问题，AI 继续处理…' : '回答已提交，AI 继续处理…',
    );
    scrollToBottom();
  } catch (error) {
    const message = errorMessage(error, '提交回答失败');
    if (message.includes('过期')) {
      applyQuestionPatch(question.id, { status: 'expired' });
    }
    ElMessage.error(message);
  } finally {
    questionBusyIds.value = questionBusyIds.value.filter(
      (id) => id !== String(question.id),
    );
  }
}

function attachHistoryQuestions(list: ChatMsg[], questionList: ChatQuestion[]) {
  if (!questionList.length) return;
  const byStep = new Map<string, ChatMsg>();
  for (const message of list) {
    if (message.role !== 'assistant') continue;
    for (const step of message.steps || []) {
      byStep.set(String(step.id), message);
    }
  }
  for (const question of questionList) {
    let target: ChatMsg | undefined;
    if (question.stepId !== null && question.stepId !== undefined) {
      target = byStep.get(String(question.stepId));
    }
    if (!target && question.runId !== null && question.runId !== undefined) {
      target = list.find(
        (message) =>
          message.role === 'assistant' &&
          message.runId !== undefined &&
          message.runId === question.runId,
      );
    }
    if (!target) {
      target = [...list].reverse().find((message) => message.role === 'assistant');
    }
    if (!target) continue;
    if (!target.questions) target.questions = [];
    if (!target.questions.some((item) => item.id === question.id)) {
      target.questions.push(question);
    }
    if (question.stepId !== null && question.stepId !== undefined) {
      for (const step of target.steps || []) {
        if (String(step.id) === String(question.stepId)) {
          step.questionId = question.id;
        }
      }
    }
  }
}

let skillsRequest: Promise<void> | null = null;
function loadSkills(): Promise<void> {
  if (skillsRequest) return skillsRequest;
  skillsLoading.value = true;
  skillsError.value = '';
  skillsRequest = (async () => {
    try {
      const response = await aiPlatformApi.listSkills({ includeDisabled: 0 });
      const rows: AiSkill[] = Array.isArray(response)
        ? response
        : Array.isArray((response as { items?: AiSkill[] }).items)
          ? (response as { items: AiSkill[] }).items
          : [];
      const usable = rows.filter((skill) => isSkillUsable(skill));
      skills.value = usable;
      if (skillId.value === EXPERT_DEFAULT_SKILL && !selectedExpert.value) {
        skillId.value = null;
      }
      if (
        skillId.value !== null &&
        skillId.value !== EXPERT_DEFAULT_SKILL &&
        !skillOptions.value.some((skill) => skill.id === skillId.value)
      ) {
        skillId.value = null;
        // 已选专家的默认技能若刚被管理员停用，刷新后同步到新的可用配套技能，
        // 而不是只留下“选择技能”占位。用户主动清空（skillId 原为 null）不覆盖。
        if (selectedExpert.value) syncSkillForExpert(selectedExpert.value);
      }
    } catch (error) {
      skillsError.value = errorMessage(error, '加载技能失败');
    } finally {
      skillsLoading.value = false;
      skillsRequest = null;
    }
  })();
  return skillsRequest;
}

function skillLabel(skill: SkillOption) {
  return skill.title + (skill.version ? ' · v' + skill.version : '');
}

function expertSkillRows(expert: AiExpert): AiSkillSummary[] {
  return Array.isArray(expert.skills) ? expert.skills : [];
}

/**
 * 显式 defaultSkillId 优先，其次是配套列表中的 isDefault 技能。
 * 默认技能被停用或不可用时，回退到该专家配套的第一个可用技能；
 * 仅没有配套清单的旧接口保留原始 id，交给后端校验。
 */
function expertDefaultSkillId(expert: AiExpert): null | number {
  const rows = expertSkillRows(expert);
  const raw = expert.defaultSkillId;
  const direct =
    raw === null || raw === undefined || !Number.isFinite(Number(raw))
      ? null
      : Number(raw);
  const flagged = rows.find((skill) => skill.isDefault === true);
  const id = direct ?? flagged?.id ?? null;
  if (rows.length === 0) {
    if (id === null) return null;
    const known = skills.value.find((skill) => skill.id === id);
    if (known && !isSkillUsable(known)) return null;
    return id;
  }
  if (id !== null && skillOptions.value.some((skill) => skill.id === id)) {
    return id;
  }
  return skillOptions.value[0]?.id ?? null;
}

/**
 * 切换/取消专家时同步技能选择：
 * 当前技能仍属于新专家的配套可用技能则保留（手动选择不会被覆盖）；
 * 否则采用默认技能；默认不可用时回退到配套的第一个可用技能。
 * 没有任何可用配套时留空，后端仍按专家白名单拒绝，不会放宽为全量工具。
 */
function syncSkillForExpert(expert: AiExpert | null) {
  if (!expert) {
    if (skillId.value === EXPERT_DEFAULT_SKILL) {
      skillId.value = null;
      return;
    }
    if (
      skillId.value !== null &&
      !skillOptions.value.some((skill) => skill.id === skillId.value)
    ) {
      skillId.value = null;
    }
    return;
  }
  if (skillId.value === EXPERT_DEFAULT_SKILL) return;
  if (
    skillId.value !== null &&
    skillOptions.value.some((skill) => skill.id === skillId.value)
  ) {
    return;
  }
  // R4 的专家默认集合由独立绑定表解析（可含多个技能/技能包）；
  // 这里用哨兵值表示“交给后端专家默认解析”，不擅自退化成某个单技能或全量工具。
  if (expert.skillBinding) {
    skillId.value = EXPERT_DEFAULT_SKILL;
    return;
  }
  const defaultId = expertDefaultSkillId(expert);
  if (defaultId === null) {
    skillId.value = null;
    return;
  }
  if (skillOptions.value.some((skill) => skill.id === defaultId)) {
    skillId.value = defaultId;
    return;
  }
  // 老接口没有配套清单时，defaultSkillId 仍可直接交给后端校验；新接口只发送当前可用配套。
  skillId.value = expertSkillRows(expert).length === 0 ? defaultId : null;
}

function versionText(value: unknown): string | undefined {
  if (typeof value === 'string') {
    const trimmed = value.trim();
    return trimmed || undefined;
  }
  if (typeof value === 'number' && Number.isFinite(value)) {
    return String(value);
  }
  return undefined;
}

function normalizeExpertSummary(raw: unknown): AiExpertSummary | null {
  if (!raw || typeof raw !== 'object') return null;
  const value = raw as Record<string, unknown>;
  const id = numberOrNull(value.id);
  const name = typeof value.name === 'string' ? value.name.trim() : '';
  const code = typeof value.code === 'string' ? value.code.trim() : '';
  if (id === null && !name && !code) return null;
  const summary: AiExpertSummary = {};
  if (id !== null) summary.id = id;
  if (code) summary.code = code;
  if (name) summary.name = name;
  if (typeof value.emoji === 'string' && value.emoji) summary.emoji = value.emoji;
  const version = versionText(value.version);
  if (version) summary.version = version;
  return summary;
}

function expertFromContext(raw: unknown): AiExpertSummary | null {
  let context = raw;
  if (typeof context === 'string') {
    try {
      context = JSON.parse(context);
    } catch {
      return null;
    }
  }
  if (!context || typeof context !== 'object') return null;
  const value = context as Record<string, unknown>;
  return normalizeExpertSummary(
    value.expert ?? value.expertInfo ?? value.expert_info,
  );
}

function expertBadgeName(expert: AiExpertSummary) {
  return [expert.emoji, expert.name || expert.code || 'AI 专家']
    .filter(Boolean)
    .join(' ');
}

function expertBadgeMeta(expert: AiExpertSummary) {
  const parts: string[] = [];
  if (expert.code && expert.code !== expert.name) parts.push(expert.code);
  if (expert.version) parts.push('v' + expert.version);
  return parts.join(' · ');
}

function expertOptionLabel(expert: AiExpert) {
  const emoji = expert.emoji ? expert.emoji + ' ' : '';
  const name = expert.name || expert.code || '未命名专家';
  return emoji + name + (expert.tagline ? ' · ' + expert.tagline : '');
}

let expertsRequest: Promise<void> | null = null;
function loadExperts(): Promise<void> {
  if (expertsRequest) return expertsRequest;
  expertsLoading.value = true;
  expertsError.value = '';
  expertsRequest = (async () => {
    try {
      const response = await aiApi.listExperts();
      const rows: AiExpert[] = Array.isArray(response)
        ? (response as unknown as AiExpert[])
        : Array.isArray((response as { items?: AiExpert[] }).items)
          ? (response as { items: AiExpert[] }).items
          : [];
      const usable = rows.filter(
        (expert) => expert.enabled !== false && expert.enabled !== 0,
      );
      experts.value = usable;
      if (
        expertId.value !== null &&
        !usable.some((expert) => expert.id === expertId.value)
      ) {
        expertId.value = null;
      }
    } catch (error) {
      expertsError.value = errorMessage(error, '加载专家失败');
    } finally {
      expertsLoading.value = false;
      expertsRequest = null;
    }
  })();
  return expertsRequest;
}


function isStepsOpen(index: number) {
  return !closedStepGroups.value.has(index);
}

function toggleSteps(index: number) {
  const next = new Set(closedStepGroups.value);
  if (next.has(index)) next.delete(index);
  else next.add(index);
  closedStepGroups.value = next;
}

function isNearBottom() {
  const el = msgRef.value;
  if (!el) return true;
  return el.scrollHeight - el.scrollTop - el.clientHeight <= NEAR_BOTTOM_GAP;
}

function onMessagesScroll() {
  const el = msgRef.value;
  if (!el) return;
  const near = isNearBottom();
  autoFollow.value = near;
  showBackToBottom.value = !near && el.scrollHeight > el.clientHeight + 8;
}

function scrollToBottom(force = false) {
  nextTick(() => {
    const el = msgRef.value;
    if (!el) return;
    if (!force && !autoFollow.value) return;
    el.scrollTop = el.scrollHeight;
    autoFollow.value = true;
    showBackToBottom.value = false;
  });
}

function backToBottom() {
  autoFollow.value = true;
  scrollToBottom(true);
}

function resizeInput() {
  const el = inputRef.value;
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = Math.min(el.scrollHeight, 132) + 'px';
}

function errorMessage(error: unknown, fallback = '请求失败') {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === 'string' && error) return error;
  if (error && typeof error === 'object' && 'message' in error) {
    const message = (error as { message?: unknown }).message;
    if (typeof message === 'string' && message) return message;
  }
  return fallback;
}

function notifySendingBlock(action: string) {
  ElMessage.warning('正在生成回复，请先停止后再' + action + '。');
}

function toggleHistory() {
  if (isMobile.value) mobileHistoryOpen.value = !mobileHistoryOpen.value;
  else sidebarOpen.value = !sidebarOpen.value;
}

async function loadConversations() {
  try {
    conversations.value = (await aiApi.listConversations()) || [];
  } catch {
    conversations.value = [];
  }
}

async function ensureLoaded() {
  // 可用模型目录不做长期缓存：每次打开都重新向服务端确认，管理员停用后立即生效。
  const [catalogOk] = await Promise.all([
    loadAvailableModels(),
    conversationsLoaded.value
      ? Promise.resolve()
      : loadConversations().then(() => {
          conversationsLoaded.value = true;
        }),
  ]);
  if (!catalogOk && catalogError.value) {
    ElMessage.error(catalogError.value || '加载 AI 助手失败');
  }
}

function stop() {
  abortCtrl.value?.abort();
}

function newConversation() {
  if (sending.value) {
    notifySendingBlock('新建会话');
    return;
  }
  if (loadingConv.value) {
    ElMessage.info('会话正在加载，请稍候');
    return;
  }
  conversationId.value = undefined;
  messages.value = [];
  closedStepGroups.value = new Set();
  mobileHistoryOpen.value = false;
  input.value = '';
  autoFollow.value = true;
  showBackToBottom.value = false;
  expertModeNotice.value = '';
  resetWorkspaceFileSelection();
  ensureExpertModeConsistent();
  nextTick(() => {
    resizeInput();
    inputRef.value?.focus();
  });
}

async function selectConversation(c: AiConversation) {
  if (sending.value) {
    notifySendingBlock('切换会话');
    return;
  }
  if (loadingConv.value) return;
  loadingConv.value = true;
  try {
    const d = await aiApi.getConversation(c.id);
    const approvals = normalizeApprovals(
      (d as unknown as { approvals?: unknown }).approvals,
    );
    const questions = normalizeQuestions(
      (d as unknown as { questions?: unknown }).questions,
    );
    conversationId.value = c.id;
    // 文件引用只属于原对话的输入，切到别的会话后不再沿用。
    resetWorkspaceFileSelection();
    const restored: ChatMsg[] = (d.messages || [])
      .filter((m) => m.role === 'user' || m.role === 'assistant')
      .map((m) => {
        const raw = m as unknown as Record<string, unknown>;
        const runId = numberOrNull(raw.runId);
        return {
          role: m.role as 'assistant' | 'user',
          content: m.content || '',
          steps: normalizeSteps(m.steps),
          runStatus: typeof m.runStatus === 'string' ? m.runStatus : undefined,
          runError:
            typeof m.runError === 'string' && m.runError
              ? m.runError
              : undefined,
          runId: runId !== null && runId > 0 ? runId : undefined,
          expert: expertFromContext(raw.context),
          approvals: [],
          questions: [],
        };
      });
    attachHistoryApprovals(restored, approvals);
    attachHistoryQuestions(restored, questions);
    messages.value = restored;
    closedStepGroups.value = new Set();
    mobileHistoryOpen.value = false;
    autoFollow.value = true;
    showBackToBottom.value = false;
    expertModeNotice.value = '';
    ensureExpertModeConsistent();
    scrollToBottom(true);
  } catch (e: unknown) {
    ElMessage.error(errorMessage(e, '加载会话失败'));
  } finally {
    loadingConv.value = false;
  }
}

async function removeConversation(c: AiConversation) {
  if (sending.value) {
    notifySendingBlock('删除会话');
    return;
  }
  if (loadingConv.value) return;
  try {
    await ElMessageBox.confirm(
      '删除会话「' + (c.title || '未命名对话') + '」？',
      '删除会话',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
      },
    );
  } catch {
    return;
  }
  try {
    await aiApi.deleteConversation(c.id);
    if (conversationId.value === c.id) newConversation();
    await loadConversations();
    ElMessage.success('已删除');
  } catch (e: unknown) {
    ElMessage.error(errorMessage(e, '删除失败'));
  }
}

/**
 * 释放工作区文件引用（仅内存 ref）：新建 / 切换对话、关闭 Agent 工具后都不再沿用。
 */
function resetWorkspaceFileSelection() {
  workspaceFilesLoadSeq += 1;
  workspaceFileLoading.value = false;
  selectedWorkspaceFiles.value = [];
  workspaceFileDraft.value = [];
  workspaceFileDialogOpen.value = false;
  workspaceFileUploadError.value = '';
  workspaceFileLoadError.value = '';
}

/**
 * 引用文件的说明只追加一次，用户消息气泡与 /ai/chat/stream 的 content 共用同一结果。
 */
function appendWorkspaceFilesToContent(text: string, files: WorkspaceFileRef[]) {
  if (!files.length) return text;
  const lines = files.map((file) => '- ' + file.path).join('\n');
  return (
    text +
    '\n\n[工作区文件]\n请使用 read_file 等工具读取以下私有工作区文件：\n' +
    lines
  );
}

async function loadWorkspaceFiles() {
  const seq = ++workspaceFilesLoadSeq;
  workspaceFileLoading.value = true;
  workspaceFileLoadError.value = '';
  try {
    const data = await aiApi.listWorkspaceFiles({ limit: WORKSPACE_FILES_LIMIT });
    if (seq !== workspaceFilesLoadSeq) return;
    workspaceFileItems.value = Array.isArray(data?.items) ? data.items : [];
    workspaceFileUsage.value = {
      usageBytes: Number(data?.usageBytes) || 0,
      quotaBytes: Number(data?.quotaBytes) || 0,
      total: Number(data?.total) || workspaceFileItems.value.length,
      limit: Number(data?.limit) || WORKSPACE_FILES_LIMIT,
      truncated: Boolean(data?.truncated),
    };
  } catch (e: unknown) {
    if (seq !== workspaceFilesLoadSeq) return;
    workspaceFileLoadError.value = errorMessage(e, '工作区文件加载失败');
  } finally {
    if (seq === workspaceFilesLoadSeq) workspaceFileLoading.value = false;
  }
}

function openWorkspaceFileDialog() {
  if (!toolsEnabled.value) {
    ElMessage.warning('开启 Agent 工具后才能上传或引用工作区文件。');
    return;
  }
  // 弹窗内编辑的是草稿：取消 / 关闭不改变已确认的引用，确认后才写回。
  workspaceFileDraft.value = selectedWorkspaceFiles.value.map((file) => ({ ...file }));
  workspaceFileQuery.value = '';
  workspaceFileUploadError.value = '';
  workspaceFileDialogOpen.value = true;
  void loadWorkspaceFiles();
}

function onWorkspaceFileDialogClosed() {
  workspaceFileUploadError.value = '';
  workspaceFileDraft.value = [];
}

function isWorkspaceFileDraftSelected(path: string) {
  return workspaceFileDraft.value.some((file) => file.path === path);
}

function toggleWorkspaceFileDraft(file: AiWorkspaceFile) {
  const index = workspaceFileDraft.value.findIndex(
    (item) => item.path === file.path,
  );
  if (index >= 0) workspaceFileDraft.value.splice(index, 1);
  else workspaceFileDraft.value.push({ path: file.path, name: file.name });
}

function confirmWorkspaceFileSelection() {
  selectedWorkspaceFiles.value = workspaceFileDraft.value.map((file) => ({
    ...file,
  }));
  workspaceFileDialogOpen.value = false;
}

function removeSelectedWorkspaceFile(path: string) {
  selectedWorkspaceFiles.value = selectedWorkspaceFiles.value.filter(
    (file) => file.path !== path,
  );
}

function onWorkspaceFileUploadClick() {
  if (workspaceFileUploading.value) return;
  workspaceFileInputRef.value?.click();
}

async function onWorkspaceFileInputChange(event: Event) {
  const inputEl = event.target as HTMLInputElement | null;
  const file = inputEl?.files?.[0] || null;
  // 立刻清空 value，允许再次选择同名文件。
  if (inputEl) inputEl.value = '';
  if (!file || workspaceFileUploading.value) return;
  workspaceFileUploadError.value = '';
  const name = file.name || '文件';
  const dot = name.lastIndexOf('.');
  const ext = dot >= 0 ? name.slice(dot + 1).toLowerCase() : '';
  if (!WORKSPACE_FILE_EXTENSIONS.has(ext)) {
    workspaceFileUploadError.value =
      '不支持的文件类型「' +
      (ext ? '.' + ext : '无扩展名') +
      '」，支持：' +
      WORKSPACE_FILE_TYPES.join('、') +
      '。';
    return;
  }
  if (file.size > WORKSPACE_FILE_MAX_BYTES) {
    workspaceFileUploadError.value =
      '文件「' +
      name +
      '」为 ' +
      fmtBytes(file.size) +
      '，超过单个文件 10 MiB 上限，请压缩或拆分后重试。';
    return;
  }
  workspaceFileUploading.value = true;
  try {
    const saved = await aiApi.uploadWorkspaceFile(file);
    ElMessage.success(
      saved.replaced ? '已覆盖同名文件：' + saved.path : '已上传：' + saved.path,
    );
    await loadWorkspaceFiles();
    const uploaded: AiWorkspaceFile = {
      path: saved.path,
      name: saved.name || saved.path,
      bytes: Number(saved.bytes) || file.size,
      updatedAt: saved.updatedAt || '',
    };
    // 即使刷新列表失败，也把刚上传的文件并入列表（同路径替换），保证可勾选。
    workspaceFileItems.value = [
      uploaded,
      ...workspaceFileItems.value.filter((item) => item.path !== uploaded.path),
    ];
    const query = workspaceFileQuery.value.trim().toLowerCase();
    if (query && !uploaded.path.toLowerCase().includes(query)) {
      workspaceFileQuery.value = '';
    }
    if (!workspaceFileDialogOpen.value) return;
    if (!isWorkspaceFileDraftSelected(uploaded.path)) {
      workspaceFileDraft.value.push({ path: uploaded.path, name: uploaded.name });
    }
  } catch (e: unknown) {
    workspaceFileUploadError.value = errorMessage(e, '上传失败，请稍后重试');
  } finally {
    workspaceFileUploading.value = false;
  }
}

function selectedPayload(): Record<string, any> {
  const key = modelKey.value;
  if (!key) return {};
  const idx = key.indexOf('::');
  if (idx < 0) return {};
  const providerId = Number(key.slice(0, idx));
  return {
    ...(Number.isFinite(providerId) ? { providerId } : {}),
    model: key.slice(idx + 2),
  };
}

const confirmChat = ref(true);
let promptPreferencesSeq = 0;

/** 读取当前用户的提示词偏好；读取失败时保守地要求发送前确认。 */
async function loadPromptPreferences() {
  const seq = ++promptPreferencesSeq;
  try {
    const prefs = await aiPromptApi.getPromptPreferences();
    if (seq !== promptPreferencesSeq) return;
    confirmChat.value = prefs?.confirmChat !== false;
  } catch {
    if (seq === promptPreferencesSeq) confirmChat.value = true;
  }
}

/** 按发送时的实时编辑态构造 /ai/chat/preview 与 /ai/chat/stream 共用的完整请求体。 */
function buildAssistantSendRequest(rawText: string): Record<string, any> {
  const mode: 'agent' | 'chat' = toolsEnabled.value ? 'agent' : 'chat';
  const expertForRun = mode === 'agent' ? expertId.value : null;

  const history = messages.value
    .filter(
      (m) =>
        (m.role === 'user' || m.role === 'assistant') &&
        m.content &&
        !m.error &&
        !m.pending,
    )
    .slice(-20)
    .map((m) => ({ role: m.role, content: m.content }));

  // 本次发送引用工作区文件：气泡与 /ai/chat/stream 的 content 使用同一份 sendText。
  const workspaceFilesForRun = selectedWorkspaceFiles.value.map((file) => ({
    ...file,
  }));
  const sendText = appendWorkspaceFilesToContent(rawText, workspaceFilesForRun);
  const payload: Record<string, any> = {
    content: sendText,
    history,
    ...selectedPayload(),
    mode,
  };
  if (conversationId.value) payload.conversationId = conversationId.value;
  if (expertForRun !== null) payload.expertId = expertForRun;
  if (mode === 'agent' && skillId.value !== null && skillId.value !== EXPERT_DEFAULT_SKILL) {
    payload.skillId = skillId.value;
  }
  return payload;
}

/** 预览与确认期间只读取冻结的请求体；输入/模型/上下文变化会让 gate 自动失效。 */
function currentAssistantPreviewPayload(): Record<string, any> | null {
  if (sending.value || loadingConv.value) return null;
  const text = input.value.trim();
  if (!text) return null;
  return buildAssistantSendRequest(text);
}

/** 发送前的最后防线：专家/工作区文件仅属于 Agent 模式，不静默降级。 */
function validateAssistantSend(): boolean {
  if (loadingConv.value) {
    ElMessage.info('会话正在加载，请稍候');
    return false;
  }
  const mode: 'agent' | 'chat' = toolsEnabled.value ? 'agent' : 'chat';
  if (mode === 'chat' && expertId.value !== null) {
    expertId.value = null;
    expertModeNotice.value = EXPERT_MISMATCH_NOTE;
    ElMessage.warning(
      '专家仅支持 Agent 模式，本次未发送；已取消专家选择，请确认后重试。',
    );
    return false;
  }
  if (mode === 'chat' && selectedWorkspaceFiles.value.length > 0) {
    resetWorkspaceFileSelection();
    ElMessage.warning(
      '工作区文件仅在 Agent 模式下可引用，本次未发送；请重新开启 Agent 工具后再试。',
    );
    return false;
  }
  expertModeNotice.value = '';
  return true;
}

const {
  dialogOpen: promptPreviewOpen,
  preview: promptPreviewData,
  loading: promptPreviewLoading,
  error: promptPreviewError,
  expired: promptPreviewExpired,
  secondsLeft: promptPreviewSecondsLeft,
  hasPendingPreview,
  openPreview: openPromptPreview,
  retry: retryPromptPreview,
  confirm: confirmPromptPreview,
} = usePromptPreviewGate({
  getPayload: currentAssistantPreviewPayload,
  onConfirm: handleConfirmedAssistantSend,
  errorFallback: '生成提示词预览失败，请稍后重试',
});

async function send() {
  const text = input.value.trim();
  if (!text || sending.value) return;
  if (!validateAssistantSend()) return;
  if (confirmChat.value) {
    // 开启发送前确认：先展示服务端生成的预览，用户显式确认前不发送。
    await openPromptPreview();
    return;
  }
  // 关闭确认时保持原有直接发送，但仍可随时点“查看本次将发送”预览并确认。
  await performSend(buildAssistantSendRequest(text), null);
}

async function viewCurrentPromptPreview() {
  if (sending.value) return;
  const text = input.value.trim();
  if (!text) {
    ElMessage.info('请先输入内容，再查看本次将发送的提示词');
    return;
  }
  if (!validateAssistantSend()) return;
  await openPromptPreview();
}

/** 在确认弹窗里改写“本次用户提示词”：只影响本次，随后强制重新预览并得到新指纹。 */
async function handlePromptPreviewTextEdit(text: string) {
  input.value = text;
  await openPromptPreview({ force: true });
  await nextTick();
  resizeInput();
}

function handleConfirmedAssistantSend(
  payload: Record<string, any>,
  preview: AiChatPreview,
) {
  return performSend(payload, preview);
}

async function performSend(
  payload: Record<string, any>,
  preview: AiChatPreview | null,
) {
  if (sending.value) return;
  const sendText = String(payload.content ?? '');
  const mode: 'agent' | 'chat' = payload.mode === 'agent' ? 'agent' : 'chat';
  const expertSummaryForRun =
    mode === 'agent' ? selectedExpertSummary.value : null;
  const rawText = input.value.trim();
  messages.value.push({
    role: 'user',
    content: sendText,
    retryText: rawText,
  });
  const aIdx = messages.value.length;
  messages.value.push({
    role: 'assistant',
    content: '',
    pending: true,
    confirmed: !!preview,
    steps: [],
    expert: expertSummaryForRun,
    approvals: [],
  });
  input.value = '';
  nextTick(resizeInput);
  sending.value = true;
  autoFollow.value = true;
  showBackToBottom.value = false;
  scrollToBottom(true);
  const workspaceFilesForRun = selectedWorkspaceFiles.value.map((file) => ({
    ...file,
  }));
  const ctrl = new AbortController();
  abortCtrl.value = ctrl;
  let streamAccepted = false;

  try {
    const resp = await fetch(apiBase + '/ai/chat/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + (accessStore.accessToken || ''),
      },
      // 确认后只附上冻结预览的 ID 与哈希；服务端按快照发送，不重新构造提示词。
      body: JSON.stringify(
        preview
          ? {
              ...payload,
              previewId: preview.previewId,
              previewHash: preview.previewHash,
            }
          : payload,
      ),
      signal: ctrl.signal,
    });

    if (!resp.ok) {
      let detail = '';
      try {
        const raw = await resp.text();
        try {
          const j = JSON.parse(raw);
          detail =
            typeof j?.message === 'string'
              ? j.message
              : typeof j?.detail === 'string'
                ? j.detail
                : '';
        } catch {
          detail = raw.slice(0, 300);
        }
      } catch {
        /* ignore */
      }
      if (resp.status === 401) detail = '登录已过期，请刷新页面重新登录';
      if (resp.status === 403) {
        detail = detail || '没有使用 AI 对话的权限（需要 ai.chat.view）';
      }
      throw new Error(detail || '服务端返回 ' + resp.status);
    }

    const ct = resp.headers.get('content-type') || '';
    if (!ct.includes('text/event-stream')) {
      let j: any = null;
      try {
        j = await resp.json();
      } catch {
        /* ignore */
      }
      throw new Error(
        (typeof j?.message === 'string' && j.message) || '服务端未返回流式响应',
      );
    }
    if (!resp.body) throw new Error('当前浏览器不支持流式响应');
    streamAccepted = true;

    // 请求已被服务端接受：清空随本次请求发送的引用（生成期间新选的文件保留）。
    if (workspaceFilesForRun.length > 0) {
      const sentPaths = new Set(workspaceFilesForRun.map((file) => file.path));
      selectedWorkspaceFiles.value = selectedWorkspaceFiles.value.filter(
        (file) => !sentPaths.has(file.path),
      );
      workspaceFileDraft.value = workspaceFileDraft.value.filter(
        (file) => !sentPaths.has(file.path),
      );
      // 清理已发送的文件引用；重试不再自动携带它们，避免静默丢失引用。
      const retryUserMessage = messages.value[aIdx - 1];
      if (retryUserMessage) retryUserMessage.retryText = undefined;
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let acc = '';
    let streamError = '';

    const appendDelta = (value: unknown) => {
      if (typeof value !== 'string' || !value) return;
      acc += value;
      const current = messages.value[aIdx];
      if (current) current.content = acc;
      scrollToBottom();
    };

    const handleEvent = (obj: any) => {
      if (!obj || typeof obj !== 'object') return;
      const type = typeof obj.type === 'string' ? obj.type : '';
      // 从任意事件记录会话 ID（包括 error）；收到 error 后继续读流，避免漏掉 done 的 ID。
      if (obj.conversationId !== undefined && obj.conversationId !== null) {
        const nextId = Number(obj.conversationId);
        if (Number.isFinite(nextId)) conversationId.value = nextId;
      }

      // 旧版 /ai/chat/stream 的 data JSON 没有 type 字段。
      if (!type) {
        if (obj.error) {
          const message = String(obj.error);
          streamError = message;
          const current = messages.value[aIdx];
          if (current) {
            current.error = true;
            current.runStatus = 'error';
            current.runError = message;
          }
          return;
        }
        appendDelta(obj.delta);
        if (obj.done && obj.conversationId) {
          const nextId = Number(obj.conversationId);
          if (Number.isFinite(nextId)) conversationId.value = nextId;
        }
        return;
      }

      switch (type) {
        case 'run_start': {
          const current = messages.value[aIdx];
          if (current) {
            current.runStatus = 'running';
            const runId = numberOrNull(obj.runId);
            if (runId !== null && runId > 0) current.runId = runId;
            const expert =
              normalizeExpertSummary(obj.expert) ?? expertFromContext(obj);
            if (expert) current.expert = expert;
          }
          break;
        }
        case 'delta': {
          appendDelta(obj.delta);
          break;
        }
        case 'tool_start': {
          const current = messages.value[aIdx];
          if (!current) break;
          if (obj.stepId === undefined || obj.stepId === null) break;
          if (!current.steps) current.steps = [];
          current.steps.push({
            id: obj.stepId,
            name:
              typeof obj.name === 'string' && obj.name ? obj.name : '工具',
            title:
              typeof obj.title === 'string' && obj.title
                ? obj.title
                : undefined,
            args: obj.args,
            documents: [],
            running: true,
          });
          scrollToBottom();
          break;
        }
        case 'tool_result': {
          const current = messages.value[aIdx];
          const step = current?.steps?.find(
            (item) => String(item.id) === String(obj.stepId),
          );
          if (!step) break;
          step.running = false;
          step.ok = typeof obj.ok === 'boolean' ? obj.ok : undefined;
          step.result =
            typeof obj.result === 'string'
              ? obj.result
              : obj.result == null
                ? undefined
                : prettyValue(obj.result);
          step.durationMs =
            typeof obj.durationMs === 'number' ? obj.durationMs : undefined;
          if (typeof obj.error === 'string') step.error = obj.error;
          step.citations = extractCitations(obj.citations, step.result);
          const approvalId = numberOrNull(obj.approvalId);
          if (approvalId !== null) step.approvalId = approvalId;
          const questionId = numberOrNull(obj.questionId);
          if (questionId !== null) step.questionId = questionId;
          step.documents = documentsOfStep(step);
          scrollToBottom();
          break;
        }
        case 'question_required': {
          const current = messages.value[aIdx];
          if (!current) break;
          const question = normalizeQuestion({
            id: obj.questionId,
            stepId: obj.stepId,
            runId: obj.runId ?? current.runId,
            conversationId: obj.conversationId ?? conversationId.value,
            questions: obj.questions,
            expiresAt: obj.expiresAt,
            status: 'pending',
          });
          if (!question) break;
          if (!current.questions) current.questions = [];
          const existingQuestion = current.questions.find(
            (item) => item.id === question.id,
          );
          if (existingQuestion) {
            Object.assign(existingQuestion, {
              ...question,
              status: existingQuestion.status || question.status,
              answer: existingQuestion.answer ?? question.answer,
            });
          } else {
            current.questions.push(question);
          }
          const questionStep = current.steps?.find(
            (item) => String(item.id) === String(obj.stepId),
          );
          if (questionStep) questionStep.questionId = question.id;
          approvalNow.value = Date.now();
          scrollToBottom();
          break;
        }
        case 'question_resolved': {
          const answeredId = numberOrNull(obj.questionId);
          if (
            answeredId === null ||
            typeof obj.status !== 'string' ||
            !obj.status
          ) {
            break;
          }
          const patch: Partial<ChatQuestion> = { status: obj.status };
          if (typeof obj.answer === 'string' || obj.answer === null) {
            patch.answer = obj.answer;
          }
          applyQuestionPatch(answeredId, patch);
          approvalNow.value = Date.now();
          break;
        }
        case 'approval_required': {
          const current = messages.value[aIdx];
          if (!current) break;
          const approval = normalizeApproval({
            id: obj.approvalId,
            stepId: obj.stepId,
            runId: obj.runId ?? current.runId,
            conversationId: obj.conversationId ?? conversationId.value,
            toolName: obj.name,
            title: obj.title,
            args: obj.args,
            summary: obj.summary,
            riskLevel: obj.riskLevel,
            expiresAt: obj.expiresAt,
            status: 'pending',
          });
          if (!approval) break;
          if (!current.approvals) current.approvals = [];
          const existing = current.approvals.find(
            (item) => item.id === approval.id,
          );
          if (existing) Object.assign(existing, approval);
          else current.approvals.push(approval);
          const approvalStep = current.steps?.find(
            (item) => String(item.id) === String(obj.stepId),
          );
          if (approvalStep) approvalStep.approvalId = approval.id;
          approvalNow.value = Date.now();
          scrollToBottom();
          break;
        }
        case 'approval_resolved': {
          const approvalId = numberOrNull(obj.approvalId);
          if (
            approvalId === null ||
            typeof obj.status !== 'string' ||
            !obj.status
          ) {
            break;
          }
          applyApprovalPatch(approvalId, { status: obj.status });
          approvalNow.value = Date.now();
          break;
        }
        case 'error': {
          const message =
            typeof obj.error === 'string' && obj.error
              ? obj.error
              : '请求出错';
          streamError = message;
          const current = messages.value[aIdx];
          if (current) {
            current.error = true;
            current.runStatus = 'error';
            current.runError = message;
          }
          // error 之后服务端仍会发带 conversationId 的 done；继续读流，避免重试重复建会话。
          break;
        }
        case 'done': {
          if (obj.conversationId !== undefined && obj.conversationId !== null) {
            const nextId = Number(obj.conversationId);
            if (Number.isFinite(nextId)) conversationId.value = nextId;
          }
          const current = messages.value[aIdx];
          if (current && !streamError) current.runStatus = 'success';
          break;
        }
        default: {
          // 协议约定之外的新事件类型直接忽略，避免影响当前消息。
          break;
        }
      }
    };

    const handleBlock = (block: string) => {
      for (const rawLine of block.split('\n')) {
        const line = rawLine.trimStart();
        if (!line.startsWith('data:')) continue;
        const raw = line.slice(5).trim();
        if (!raw || raw === '[DONE]') continue;
        let obj: any;
        try {
          obj = JSON.parse(raw);
        } catch {
          continue;
        }
        handleEvent(obj);
      }
    };

    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        buffer = buffer.replace(/\r/g, '');
        const parts = buffer.split('\n\n');
        buffer = parts.pop() ?? '';
        for (const part of parts) handleBlock(part);
      }
      buffer += decoder.decode();
      buffer = buffer.replace(/\r/g, '').trim();
      if (buffer) handleBlock(buffer);
    } finally {
      try {
        reader.releaseLock();
      } catch {
        /* ignore */
      }
    }

    const current = messages.value[aIdx];
    if (current) {
      current.pending = false;
      if (!acc && !streamError) current.content = '（没有返回内容）';
      for (const step of current.steps || []) {
        if (step.running) {
          step.running = false;
          step.ok = false;
          step.error = step.error || '未收到工具执行结果';
        }
      }
      for (const question of current.questions || []) {
        if ((question.status || 'pending').toLowerCase() === 'pending') {
          question.status = 'cancelled';
        }
      }
      if (streamError) {
        current.error = true;
        current.runStatus = 'error';
        current.runError = current.runError || streamError;
      } else {
        current.runStatus = 'success';
      }
    }
    await loadConversations();
  } catch (e: unknown) {
    const current = messages.value[aIdx];
    const aborted =
      (e instanceof Error && e.name === 'AbortError') || ctrl.signal.aborted;
    if (current) {
      current.pending = false;
      for (const step of current.steps || []) {
        if (step.running) {
          step.running = false;
          step.ok = false;
          step.error =
            step.error ||
            (aborted ? '已停止生成' : '请求中断，未收到工具执行结果');
        }
      }
      if (aborted) {
        current.runStatus = 'cancelled';
        for (const approval of current.approvals || []) {
          if ((approval.status || 'pending').toLowerCase() === 'pending') {
            approval.status = 'cancelled';
          }
        }
        if (!current.content) current.content = '已停止生成';
      } else {
        const message = errorMessage(e);
        const needsPreviewAgain =
          !streamAccepted &&
          (preview !== null ||
            confirmChat.value ||
            /预览|4020|4009/.test(message));
        const actionableMessage =
          needsPreviewAgain && !message.includes('重新查看并发送')
            ? `${message} 请点击消息下方的「重新查看并发送」重新预览并确认后再发送。`
            : message;
        current.error = true;
        current.runStatus = 'error';
        current.retryNeedsPreview = needsPreviewAgain;
        current.runError = current.runError || actionableMessage;
      }
      for (const question of current.questions || []) {
        if ((question.status || 'pending').toLowerCase() === 'pending') {
          question.status = 'cancelled';
        }
      }
    } else {
      ElMessage.error(errorMessage(e, '发送失败'));
    }
  } finally {
    const current = messages.value[aIdx];
    if (current) current.pending = false;
    sending.value = false;
    abortCtrl.value = null;
    scrollToBottom();
  }
}

function retryInputForAssistantMessage(index: number): string | null {
  if (index !== messages.value.length - 1) return null;
  const message = messages.value[index];
  if (!message || message.role !== 'assistant' || !message.error) return null;
  const userMessage = messages.value[index - 1];
  if (!userMessage || userMessage.role !== 'user' || !userMessage.retryText) {
    return null;
  }
  return userMessage.retryText;
}

function canRetryAssistantSend(index: number): boolean {
  return !!retryInputForAssistantMessage(index);
}

async function retryFailedAssistantSend(index: number) {
  const text = retryInputForAssistantMessage(index);
  if (!text || sending.value || loadingConv.value) return;
  const needsPreview =
    confirmChat.value || !!messages.value[index]?.retryNeedsPreview;
  messages.value.splice(index - 1, 2);
  input.value = text;
  await nextTick();
  resizeInput();
  if (needsPreview) {
    if (!validateAssistantSend()) return;
    await openPromptPreview();
    return;
  }
  await send();
}

function onSendClick() {
  if (sending.value) stop();
  else send();
}

function onKeydown(e: KeyboardEvent) {
  const composing =
    e.isComposing || (e as any).keyCode === 229 || (e as any).which === 229;
  if (e.key === 'Enter' && !e.shiftKey && !composing) {
    e.preventDefault();
    if (!sending.value) send();
  }
}

function onInput() {
  resizeInput();
}

function useSuggestion(s: string) {
  input.value = s;
  nextTick(() => {
    resizeInput();
    inputRef.value?.focus();
  });
}

function escHtml(s: string) {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function renderInline(escaped: string) {
  return escaped
    .split(/(`[^`]+`)/g)
    .map((part) => {
      if (part.length > 1 && part.startsWith('`') && part.endsWith('`')) {
        return '<code class="inline-code">' + part.slice(1, -1) + '</code>';
      }
      return part.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    })
    .join('');
}

/** 极简安全 Markdown：先转义 HTML，再支持标题/列表/粗体/行内代码/代码块。 */
function md2html(md: string) {
  const blocks = (md || '').replace(/\r\n/g, '\n').split('```');
  let out = '';
  blocks.forEach((block, i) => {
    if (i % 2 === 1) {
      const code = block.replace(/^[a-zA-Z0-9_+-]*[ \t]*\n/, '');
      out +=
        '<pre class="code-block"><code>' + escHtml(code) + '</code></pre>';
      return;
    }
    const lines = block.split('\n');
    let inList = false;
    for (const raw of lines) {
      const line = raw.trimEnd();
      if (/^###\s+/.test(line)) {
        if (inList) {
          out += '</ul>';
          inList = false;
        }
        out += '<h4>' + renderInline(escHtml(line.replace(/^###\s+/, ''))) + '</h4>';
      } else if (/^##\s+/.test(line)) {
        if (inList) {
          out += '</ul>';
          inList = false;
        }
        out += '<h3>' + renderInline(escHtml(line.replace(/^##\s+/, ''))) + '</h3>';
      } else if (/^#\s+/.test(line)) {
        if (inList) {
          out += '</ul>';
          inList = false;
        }
        out += '<h2>' + renderInline(escHtml(line.replace(/^#\s+/, ''))) + '</h2>';
      } else if (/^[-*]\s+/.test(line)) {
        if (!inList) {
          out += '<ul>';
          inList = true;
        }
        out += '<li>' + renderInline(escHtml(line.replace(/^[-*]\s+/, ''))) + '</li>';
      } else if (line === '') {
        if (inList) {
          out += '</ul>';
          inList = false;
        }
      } else {
        if (inList) {
          out += '</ul>';
          inList = false;
        }
        out += '<p>' + renderInline(escHtml(line)) + '</p>';
      }
    }
    if (inList) out += '</ul>';
  });
  return out;
}

async function copyText(text: string) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.top = '-1000px';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }
    ElMessage.success('已复制');
  } catch {
    ElMessage.warning('复制失败，请手动选择文本');
  }
}

function isVisibleInPage(el: Element) {
  if (!el.isConnected) return false;
  let node: Element | null = el;
  while (node) {
    if (node instanceof HTMLElement && node.hidden) return false;
    const style = window.getComputedStyle(node);
    if (
      style.display === 'none' ||
      style.visibility === 'hidden' ||
      style.visibility === 'collapse' ||
      style.opacity === '0'
    ) {
      return false;
    }
    if (node === document.body) break;
    node = node.parentElement;
  }
  return true;
}

const OTHER_OVERLAY_SELECTOR = [
  '.el-overlay',
  '.el-overlay-dialog',
  '.el-overlay-message-box',
  '.el-message-box',
  '.el-message-box__wrapper',
  '.el-dialog',
  '.el-dialog__wrapper',
  '.el-drawer',
  '.el-drawer__wrapper',
  '.el-image-viewer__wrapper',
].join(', ');

function hasOtherElementPlusOverlay() {
  if (typeof document === 'undefined') return false;
  const nodes = document.querySelectorAll<HTMLElement>(OTHER_OVERLAY_SELECTOR);
  for (const el of nodes) {
    if (
      el.closest(
        '.sc-ai-assist-modal, .sc-ai-assist-dialog, .sc-ai-file-modal, .sc-ai-file-dialog',
      )
    )
      continue;
    if (isVisibleInPage(el)) return true;
  }
  return false;
}

function refreshOtherOverlayState() {
  otherOverlayOpen.value = hasOtherElementPlusOverlay();
}

let overlayObserver: MutationObserver | null = null;

function startOverlayObserver() {
  if (
    overlayObserver ||
    typeof MutationObserver === 'undefined' ||
    typeof document === 'undefined' ||
    !document.body
  ) {
    return;
  }
  refreshOtherOverlayState();
  overlayObserver = new MutationObserver(() => refreshOtherOverlayState());
  overlayObserver.observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ['style', 'class', 'hidden', 'aria-hidden'],
  });
}

function stopOverlayObserver() {
  overlayObserver?.disconnect();
  overlayObserver = null;
}

function handleMobileQueryChange(event: MediaQueryList | MediaQueryListEvent) {
  isMobile.value = event.matches;
  mobileHistoryOpen.value = false;
}

let notifiedExpertErrorToken: null | number = null;

/** 打开对话框或收到专家入口请求时，等专家与技能清单都加载后再同步选择。 */
async function loadDialogData() {
  await ensureLoaded();
  if (!open.value) return;
  await Promise.all([
    loadExperts(),
    toolsEnabled.value || pendingExpertRequest.value
      ? loadSkills()
      : Promise.resolve(),
    loadPromptPreferences(),
  ]);
}

/**
 * 应用 ExpertsPanel 通过 store 发来的专家选择：工具先开、专家只配 Agent 模式，
 * 并沿用现有默认技能同步逻辑。加载中/生成中不静默修改当前上下文。
 */
function applyPendingExpertRequest() {
  const request = pendingExpertRequest.value;
  if (!request || !open.value) return;
  if (sending.value || loadingConv.value) {
    assistantStore.clearExpertRequest(request.token);
    ElMessage.warning(
      sending.value
        ? '正在生成回复，已保留当前专家与对话；请先停止生成，再重新开始对话。'
        : '会话正在加载，已保留当前专家；请稍后再开始对话。',
    );
    return;
  }
  if (expertsError.value) {
    if (notifiedExpertErrorToken !== request.token) {
      notifiedExpertErrorToken = request.token;
      ElMessage.error('专家列表加载失败，暂时无法带入专家；请重试。');
    }
    return;
  }
  const target = experts.value.find((expert) => expert.id === request.expertId);
  if (!target || target.availability?.state === 'unavailable') {
    assistantStore.clearExpertRequest(request.token);
    ElMessage.warning(
      target?.availability?.reasons?.[0] ||
        '该专家当前不可用或已停用，未能开始对话。',
    );
    return;
  }
  // 先开启工具（保留用户后续可关闭的开关），再选中专家，绝不发出 expert + chat。
  if (!toolsEnabled.value) toolsEnabled.value = true;
  expertModeNotice.value = '';
  expertId.value = target.id;
  syncSkillForExpert(target);
  if (request.prompt) {
    // 快捷提示只填入输入框，不自动发送；已有草稿保留，由用户决定何时发送。
    const draft = input.value.trimEnd();
    input.value = draft ? draft + '\n' + request.prompt : request.prompt;
    nextTick(() => {
      resizeInput();
      inputRef.value?.focus();
    });
  }
  assistantStore.clearExpertRequest(request.token);
  notifiedExpertErrorToken = null;
}

async function handlePendingExpertRequest() {
  await loadDialogData();
  if (!open.value) return;
  applyPendingExpertRequest();
}

watch(open, async (visible) => {
  if (!visible) {
    mobileHistoryOpen.value = false;
    // 主对话关闭时一并关闭文件弹窗，避免留下孤立的 overlay。
    workspaceFileDialogOpen.value = false;
    return;
  }
  await loadDialogData();
  if (!open.value) return;
  applyPendingExpertRequest();
  await nextTick();
  autoFollow.value = true;
  scrollToBottom(true);
  inputRef.value?.focus();
});

watch(
  () => pendingExpertRequest.value?.token,
  (token) => {
    if (token !== undefined) void handlePendingExpertRequest();
  },
);

function onDialogOpened() {
  scrollToBottom(true);
  inputRef.value?.focus();
}

onMounted(() => {
  // 直接打开 /ai/chat 时，isChatRoute 的 immediate watcher 会先于这里的 open watcher 注册把 open 置为 true，
  // 因而不会再触发 open 的加载；这里为整页首屏补上同一套服务端目录与历史加载。
  if (isChatRoute.value && open.value) {
    void loadDialogData();
  } else {
    void loadPromptPreferences();
  }
  startOverlayObserver();
  if (mobileQuery) {
    isMobile.value = mobileQuery.matches;
    mobileQuery.addEventListener('change', handleMobileQueryChange);
  }
  approvalClock = window.setInterval(() => {
    approvalNow.value = Date.now();
  }, 1000);
});

onBeforeUnmount(() => {
  // 单实例助手卸载后不留下“生成中”或待应用选择，避免下次挂载误判。
  assistantStore.setGenerating(false);
  assistantStore.clearExpertRequest();
  open.value = false;
  workspaceFileDialogOpen.value = false;
  abortCtrl.value?.abort();
  stopOverlayObserver();
  mobileQuery?.removeEventListener('change', handleMobileQueryChange);
  if (approvalClock !== undefined) window.clearInterval(approvalClock);
});
</script>

<template>
  <div v-if="canUse" class="sc-ai-assist-root">
    <Teleport to="body">
      <button
        v-show="fabVisible"
        class="sc-ai-fab"
        type="button"
        :title="sending ? '打开 AI 助手（正在生成）' : '打开 AI 助手'"
        :aria-label="fabAriaLabel"
        @click="openAssistant"
      >
        <span class="sc-ai-fab-mark" aria-hidden="true">AI</span>
        <span class="sc-ai-fab-text">AI 助手</span>
        <span v-if="sending" class="sc-ai-fab-busy">
          <i class="sc-ai-fab-busy-dot" aria-hidden="true"></i>
          生成中
        </span>
      </button>
    </Teleport>

    <el-dialog
      v-model="open"
      class="sc-ai-assist-dialog"
      :modal-class="assistantModalClass"
      width="min(720px, calc(100vw - 32px))"
      :draggable="!isChatRoute"
      append-to-body
      :show-close="!isChatRoute"
      :close-on-click-modal="false"
      :close-on-press-escape="!isChatRoute && !workspaceFileDialogOpen"
      @opened="onDialogOpened"
    >
      <template #header>
        <div class="sc-ai-head">
          <span class="sc-ai-head-logo" aria-hidden="true">AI</span>
          <div class="sc-ai-head-copy">
            <h2 class="sc-ai-head-title">AI 助手</h2>
            <p class="sc-ai-head-sub">随时提问，支持多轮对话与流式回答</p>
          </div>
          <span v-if="sending" class="sc-ai-head-busy">
            <i class="sc-ai-head-busy-dot" aria-hidden="true"></i>
            生成中
          </span>
          <button
            v-if="!isChatRoute"
            class="sc-ai-head-action"
            type="button"
            title="在整页中继续当前对话"
            @click="enterFullScreenChat"
          >
            全屏对话
          </button>
          <button
            v-else
            class="sc-ai-head-action"
            type="button"
            title="返回 AI 运行中心"
            @click="leaveFullScreenChat"
          >
            返回运行中心
          </button>
        </div>
      </template>

      <div class="sc-ai-body">
        <div
          v-if="mobileHistoryOpen"
          class="sc-ai-side-backdrop"
          aria-hidden="true"
          @click="mobileHistoryOpen = false"
        ></div>

        <aside
          class="sc-ai-side"
          :class="{
            'is-collapsed': !sidebarOpen,
            'is-mobile-open': mobileHistoryOpen,
          }"
          aria-label="历史会话"
        >
          <div class="sc-ai-side-head">
            <span class="sc-ai-side-head-title">历史会话</span>
            <span class="sc-ai-side-count">{{ conversations.length }}</span>
            <button
              class="sc-ai-side-close"
              type="button"
              title="收起历史会话"
              aria-label="收起历史会话"
              @click="mobileHistoryOpen = false"
            >
              ×
            </button>
          </div>

          <div class="sc-ai-conv-list">
            <div v-if="!conversations.length" class="sc-ai-side-empty">
              暂无历史会话
            </div>
            <div
              v-for="c in conversations"
              :key="c.id"
              class="sc-ai-conv"
              :class="{
                active: c.id === conversationId,
                'is-disabled': sending || loadingConv,
              }"
            >
              <button
                class="sc-ai-conv-main"
                type="button"
                :aria-current="c.id === conversationId ? 'true' : undefined"
                :aria-disabled="sending || loadingConv ? 'true' : 'false'"
                :title="
                  sending
                    ? '正在生成，停止后可切换会话'
                    : c.title || '未命名对话'
                "
                @click="selectConversation(c)"
              >
                <span class="sc-ai-conv-title">
                  {{ c.title || '未命名对话' }}
                </span>
                <span class="sc-ai-conv-meta">
                  {{ fmtTime(c.updateTime) }} · {{ c.messageCount || 0 }} 条
                </span>
              </button>
              <button
                class="sc-ai-conv-del"
                type="button"
                :title="'删除会话：' + (c.title || '未命名对话')"
                :aria-label="'删除会话：' + (c.title || '未命名对话')"
                :disabled="sending || loadingConv"
                @click.stop="removeConversation(c)"
              >
                <svg
                  viewBox="0 0 24 24"
                  width="14"
                  height="14"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.8"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                >
                  <path d="M3 6h18" />
                  <path d="M8 6V4.5A1.5 1.5 0 0 1 9.5 3h5A1.5 1.5 0 0 1 16 4.5V6" />
                  <path d="M19 6l-1 13.5A1.5 1.5 0 0 1 16.5 21h-9A1.5 1.5 0 0 1 6 19.5L5 6" />
                  <path d="M10 10v7M14 10v7" />
                </svg>
              </button>
            </div>
          </div>

          <button
            class="sc-ai-new-btn"
            type="button"
            :disabled="sending || loadingConv"
            :title="sending ? '正在生成，停止后可新建会话' : '新建会话'"
            @click="newConversation"
          >
            <span aria-hidden="true">＋</span>
            <span>新建会话</span>
          </button>
        </aside>

        <section class="sc-ai-main">
          <div class="sc-ai-toolbar">
            <div class="sc-ai-toolbar-main">
              <button
                class="sc-ai-tool-btn sc-ai-history-btn"
                type="button"
                :title="historyTitle"
                :aria-label="historyTitle"
                :aria-expanded="
                  (isMobile ? mobileHistoryOpen : sidebarOpen) ? 'true' : 'false'
                "
                @click="toggleHistory"
              >
                <span>历史</span>
                <span class="sc-ai-tool-count">{{ conversations.length }}</span>
              </button>

              <el-select
                v-model="modelKey"
                size="small"
                class="sc-ai-model-select"
                :placeholder="modelPlaceholder"
                aria-label="选择模型"
                popper-class="sc-ai-assist-popper"
                :loading="catalogLoading"
                :no-data-text="modelNoDataText"
                @change="ensureExpertModeConsistent"
              >
                <el-option
                  v-if="defaultModel"
                  :label="defaultLabel"
                  value=""
                />
                <el-option-group
                  v-for="g in modelGroups"
                  :key="g.provider"
                  :label="g.provider"
                >
                  <el-option
                    v-for="m in g.models"
                    :key="m.value"
                    :label="m.label"
                    :value="m.value"
                  />
                </el-option-group>
                <template #footer>
                  <div
                    class="flex items-center justify-between gap-2 px-2 py-1 text-xs"
                  >
                    <span
                      v-if="catalogError"
                      class="truncate text-red-500"
                      :title="catalogError"
                    >
                      加载失败：{{ catalogError }}
                    </span>
                    <span v-else class="text-gray-400">
                      {{ catalogGroups.length }} 个可用服务商
                    </span>
                    <button
                      type="button"
                      class="shrink-0 underline disabled:opacity-50"
                      :disabled="catalogLoading"
                      @click.stop="reloadModels"
                    >
                      {{ catalogError ? '重试' : '刷新模型' }}
                    </button>
                  </div>
                </template>
              </el-select>

              <el-select
                v-model="expertId"
                size="small"
                class="sc-ai-model-select sc-ai-expert-select"
                placeholder="普通助手（不使用专家）"
                aria-label="选择 AI 专家"
                popper-class="sc-ai-assist-popper"
                :loading="expertsLoading"
                :disabled="sending || loadingConv"
                :title="
                  expertsError ||
                  (toolsEnabled
                    ? '选择 AI 专家'
                    : '选择专家将自动开启Agent 工具（专家仅支持 Agent 模式）')
                "
              >
                <el-option label="普通助手（不使用专家）" :value="null" />
                <el-option
                  v-for="e in experts"
                  :key="e.id"
                  :label="expertOptionLabel(e)"
                  :value="e.id"
                />
                <template #empty>
                  <div class="sc-ai-skill-empty">
                    <template v-if="expertsLoading">正在加载专家…</template>
                    <template v-else-if="expertsError">{{ expertsError }}</template>
                    <template v-else>暂无可用专家</template>
                  </div>
                </template>
              </el-select>
              <span
                v-if="expertsError"
                class="sc-ai-skill-error"
                :title="expertsError"
              >
                专家加载失败
                <button type="button" @click="loadExperts">重试</button>
              </span>

              <el-select
                v-if="toolsEnabled"
                v-model="skillId"
                size="small"
                class="sc-ai-model-select sc-ai-skill-select"
                :placeholder="selectedExpert ? expertDefaultSkillLabel : '选择技能'"
                aria-label="选择技能（Agent 模式）"
                popper-class="sc-ai-assist-popper"
                :disabled="sending || loadingConv"
                :title="
                  skillsError ||
                  (selectedExpert
                    ? '技能（专家默认集合，或选单个技能覆盖）'
                    : '技能（Agent 模式）')
                "
              >
                <el-option
                  v-if="selectedExpert"
                  :label="expertDefaultSkillLabel"
                  :value="EXPERT_DEFAULT_SKILL"
                  :disabled="
                    selectedExpert.skillBinding?.configured !== false &&
                    selectedExpertSkillCount === 0
                  "
                />
                <el-option v-else label="不使用技能" :value="null" />
                <el-option
                  v-for="s in skillOptions"
                  :key="s.id"
                  :label="skillLabel(s)"
                  :value="s.id"
                />
                <template #empty>
                  <div class="sc-ai-skill-empty">
                    <template v-if="skillsLoading">正在加载技能…</template>
                    <template v-else-if="skillsError">{{
                      skillsError
                    }}</template>
                    <template
                      v-else-if="
                        selectedExpert &&
                        Array.isArray(selectedExpert.skills) &&
                        selectedExpert.skills.length > 0
                      "
                      >该专家暂无可用配套技能</template
                    >
                    <template v-else>暂无可用技能</template>
                  </div>
                </template>
              </el-select>
              <span
                v-if="toolsEnabled && skillsError"
                class="sc-ai-skill-error"
                :title="skillsError"
              >
                技能加载失败
                <button type="button" @click="loadSkills">重试</button>
              </span>
            </div>

            <div class="sc-ai-toolbar-actions">
              <span
                class="sc-ai-tools-toggle"
                :class="{ 'is-on': toolsEnabled }"
                :title="toolsHint"
              >
                <el-switch
                  v-model="toolsEnabled"
                  size="small"
                  aria-label="Agent 工具"
                />
                <span class="sc-ai-tools-label">Agent 工具</span>
              </span>
              <button
                class="sc-ai-tool-btn sc-ai-tool-new"
                type="button"
                :disabled="sending || loadingConv"
                :title="sending ? '正在生成，停止后可新建会话' : '新建会话'"
                @click="newConversation"
              >
                <span aria-hidden="true">＋</span>
                <span>新对话</span>
              </button>
            </div>
          </div>

          <div
            v-if="expertModeNotice"
            class="sc-ai-mode-note"
            role="status"
            aria-live="polite"
          >
            <span class="sc-ai-mode-note-text">{{ expertModeNotice }}</span>
            <button
              type="button"
              class="sc-ai-mode-note-close"
              aria-label="关闭专家模式提示"
              @click="dismissExpertModeNotice"
            >
              ×
            </button>
          </div>

          <div v-if="sending" class="sc-ai-busy-note" role="status">
            <span class="sc-ai-spinner" aria-hidden="true"></span>
            <span>
              正在生成回复，暂时不能切换、新建或删除会话；可先停止生成。
            </span>
          </div>

          <div class="sc-ai-messages-wrap">
            <div
              ref="msgRef"
              class="sc-ai-messages"
              tabindex="0"
              aria-label="对话消息"
              @scroll="onMessagesScroll"
            >
              <div v-if="!messages.length" class="sc-ai-empty">
                <div
                  class="sc-ai-empty-logo"
                  :class="{ 'is-expert': !!selectedExpert }"
                  aria-hidden="true"
                >
                  {{ selectedExpert?.emoji || 'AI' }}
                </div>
                <template v-if="selectedExpert">
                  <h3 class="sc-ai-empty-title">{{ selectedExpert.name }}</h3>
                  <p v-if="selectedExpert.tagline" class="sc-ai-expert-tagline">
                    {{ selectedExpert.tagline }}
                  </p>
                  <p class="sc-ai-empty-desc">
                    {{
                      selectedExpert.welcome ||
                      selectedExpert.description ||
                      '在下方输入你的需求，开始与专家对话。'
                    }}
                  </p>
                  <template v-if="selectedExpertPrompts.length">
                    <div class="sc-ai-expert-prompts">
                      <button
                        v-for="(prompt, pi) in selectedExpertPrompts"
                        :key="'expert-prompt-' + pi"
                        class="sc-ai-suggest sc-ai-expert-prompt"
                        type="button"
                        @click="useSuggestion(prompt)"
                      >
                        {{ prompt }}
                      </button>
                    </div>
                    <p class="sc-ai-expert-prompts-hint">
                      点击问题仅填入输入框，可修改后发送
                    </p>
                  </template>
                </template>
                <template v-else>
                  <h3 class="sc-ai-empty-title">有什么可以帮你？</h3>
                  <p class="sc-ai-empty-desc">
                    工作记录、项目信息、述职报告都可以直接问；需要查数据时可以使用Agent 工具。
                  </p>
                  <div class="sc-ai-suggests">
                    <button
                      v-for="s in suggestions"
                      :key="s"
                      class="sc-ai-suggest"
                      type="button"
                      @click="useSuggestion(s)"
                    >
                      {{ s }}
                    </button>
                  </div>
                </template>
              </div>

              <div
                v-for="(m, i) in messages"
                :key="i"
                class="sc-ai-row"
                :class="m.role"
              >
                <div
                  v-if="m.role === 'assistant'"
                  class="sc-ai-ava"
                  aria-hidden="true"
                >
                  AI
                </div>
                <div class="sc-ai-msg-wrap">
                  <div
                    v-if="m.role === 'assistant' && m.expert"
                    class="sc-ai-expert-badge"
                  >
                    <span class="sc-ai-expert-badge-name">{{
                      expertBadgeName(m.expert)
                    }}</span>
                    <span
                      v-if="expertBadgeMeta(m.expert)"
                      class="sc-ai-expert-badge-meta"
                    >
                      {{ expertBadgeMeta(m.expert) }}
                    </span>
                  </div>

                  <section
                    v-if="m.steps && m.steps.length"
                    class="sc-ai-steps"
                    aria-label="工具步骤"
                  >
                    <button
                      type="button"
                      class="sc-ai-steps-toggle"
                      :class="'is-' + stepsState(m.steps)"
                      :aria-expanded="isStepsOpen(i) ? 'true' : 'false'"
                      @click="toggleSteps(i)"
                    >
                      <span
                        class="sc-ai-steps-chevron"
                        :class="{ 'is-open': isStepsOpen(i) }"
                        aria-hidden="true"
                      >
                        ›
                      </span>
                      <span class="sc-ai-steps-title">Agent 工具步骤</span>
                      <span class="sc-ai-steps-summary">
                        {{ stepsSummary(m.steps) }}
                      </span>
                      <span
                        v-if="stepsState(m.steps) === 'running'"
                        class="sc-ai-spinner"
                        aria-hidden="true"
                      ></span>
                    </button>

                    <div v-show="isStepsOpen(i)" class="sc-ai-steps-body">
                      <ol class="sc-ai-step-list">
                        <li
                          v-for="(s, si) in m.steps || []"
                          :key="String(s.id) + '-' + si"
                          class="sc-ai-step"
                          :class="'is-' + stepState(s)"
                        >
                          <div class="sc-ai-step-head">
                            <span
                              v-if="stepState(s) === 'running'"
                              class="sc-ai-spinner"
                              aria-hidden="true"
                            ></span>
                            <span
                              v-else
                              class="sc-ai-step-icon"
                              aria-hidden="true"
                            >
                              {{ stepStateIcon(s) }}
                            </span>
                            <span class="sc-ai-step-title">
                              {{ s.title || s.name }}
                            </span>
                            <span class="sc-ai-step-state">
                              {{ stepStateLabel(s) }}
                            </span>
                            <span class="sc-ai-step-duration">
                              耗时 {{ formatDuration(s.durationMs) }}
                            </span>
                          </div>

                          <div
                            v-if="s.title && s.name && s.title !== s.name"
                            class="sc-ai-step-name"
                          >
                            {{ s.name }}
                          </div>

                          <div
                            v-if="stepState(s) === 'error'"
                            class="sc-ai-step-error"
                            role="alert"
                          >
                            {{ stepErrorText(s) }}
                          </div>

                          <details
                            v-if="stepHasDetails(s)"
                            class="sc-ai-step-detail"
                          >
                            <summary>查看参数与结果</summary>
                            <div class="sc-ai-step-panels">
                              <div
                                v-if="hasStepArgs(s)"
                                class="sc-ai-step-panel"
                              >
                                <div class="sc-ai-step-panel-label">参数</div>
                                <pre class="sc-ai-step-pre">{{
                                  formatStepArgs(s.args)
                                }}</pre>
                              </div>
                              <div
                                v-if="stepHasResult(s)"
                                class="sc-ai-step-panel"
                              >
                                <div class="sc-ai-step-panel-label">结果</div>
                                <pre class="sc-ai-step-pre">{{
                                  formatStepResult(s.result)
                                }}</pre>
                              </div>
                            </div>
                          </details>

                          <template v-if="s.documents?.length">
                            <div
                              v-for="doc in s.documents"
                              :key="String(s.id) + '-doc-' + doc.artifactId"
                              class="sc-ai-doc-card"
                            >
                              <div class="sc-ai-doc-icon" aria-hidden="true">
                                {{ (doc.format || 'DOC').toUpperCase() }}
                              </div>
                              <div class="sc-ai-doc-main">
                                <div class="sc-ai-doc-title">
                                  {{ doc.title || doc.filename || '生成的文档' }}
                                </div>
                                <div class="sc-ai-doc-meta">
                                  <span v-if="doc.format">{{
                                    doc.format.toUpperCase()
                                  }}</span>
                                  <span
                                    v-if="typeof doc.sizeBytes === 'number'"
                                  >{{ fmtBytes(doc.sizeBytes) }}</span>
                                  <span v-if="doc.filename">{{
                                    doc.filename
                                  }}</span>
                                </div>
                                <div v-if="doc.note" class="sc-ai-doc-note">
                                  {{ doc.note }}
                                </div>
                              </div>
                              <button
                                type="button"
                                class="sc-ai-doc-download"
                                :disabled="
                                  !doc.artifactId ||
                                  downloadingArtifactId !== null
                                "
                                @click="downloadDocument(doc)"
                              >
                                {{
                                  downloadingArtifactId === doc.artifactId
                                    ? '下载中…'
                                    : '下载文件'
                                }}
                              </button>
                            </div>
                          </template>

                          <div
                            v-if="stepCitations(s).length"
                            class="sc-ai-citations"
                          >
                            <div class="sc-ai-citations-title">引用来源</div>
                            <ul class="sc-ai-citations-list">
                              <li
                                v-for="(citation, ci) in stepCitations(s)"
                                :key="String(s.id) + '-citation-' + ci"
                                class="sc-ai-citation"
                              >
                                <a
                                  v-if="safeCitationUrl(citation)"
                                  class="sc-ai-citation-title sc-ai-citation-link"
                                  :href="safeCitationUrl(citation)"
                                  target="_blank"
                                  rel="noopener noreferrer"
                                >
                                  {{ citationTitle(citation) }}
                                </a>
                                <a
                                  v-else-if="citationChunkHref(citation)"
                                  class="sc-ai-citation-title sc-ai-citation-link"
                                  :href="citationChunkHref(citation)"
                                  :title="'打开引用片段原文'"
                                  @click.prevent="openCitationChunk(citation)"
                                >
                                  {{ citationTitle(citation) }}
                                </a>
                                <span v-else class="sc-ai-citation-title">
                                  {{ citationTitle(citation) }}
                                </span>
                                <span
                                  v-if="citationMeta(citation)"
                                  class="sc-ai-citation-meta"
                                >
                                  {{ citationMeta(citation) }}
                                </span>
                              </li>
                            </ul>
                          </div>
                        </li>
                      </ol>
                    </div>
                  </section>

                  <section
                    v-if="m.role === 'assistant' && m.questions?.length"
                    class="sc-ai-questions"
                    aria-label="AI 向用户提问"
                  >
                    <article
                      v-for="q in m.questions || []"
                      :key="'question-' + q.id"
                      class="sc-ai-question"
                      :class="'is-' + questionDisplayStatus(q)"
                    >
                      <div class="sc-ai-question-head">
                        <span class="sc-ai-question-mark" aria-hidden="true">?</span>
                        <div class="sc-ai-question-heading">
                          <div class="sc-ai-question-title">
                            {{ q.questions[0]?.header || 'AI 需要你补充信息' }}
                          </div>
                          <div class="sc-ai-question-sub">ask_user_question</div>
                        </div>
                        <span class="sc-ai-question-status">
                          {{ questionStatusLabel(questionDisplayStatus(q)) }}
                        </span>
                      </div>
                      <p class="sc-ai-question-hint">
                        {{ questionStatusHint(questionDisplayStatus(q)) }}
                      </p>
                      <div
                        v-for="(item, qi) in q.questions"
                        :key="q.id + '-item-' + qi"
                        class="sc-ai-question-item"
                      >
                        <div class="sc-ai-question-text">
                          {{ qi + 1 }}. {{ item.question }}
                          <span v-if="item.multiSelect" class="sc-ai-question-multi">可多选</span>
                        </div>
                        <template v-if="canAnswerQuestion(m, q)">
                          <div
                            v-if="item.options?.length"
                            class="sc-ai-question-options"
                            role="group"
                            :aria-label="item.question + ' 的选项'"
                          >
                            <button
                              v-for="option in item.options"
                              :key="option"
                              type="button"
                              class="sc-ai-question-option"
                              :class="{
                                'is-selected': isQuestionOptionSelected(q, qi, option),
                              }"
                              :aria-pressed="
                                isQuestionOptionSelected(q, qi, option) ? 'true' : 'false'
                              "
                              :disabled="isQuestionBusy(q.id)"
                              @click="pickQuestionOption(q, item, qi, option)"
                            >
                              {{ option }}
                            </button>
                          </div>
                          <textarea
                            class="sc-ai-question-input"
                            :value="questionDraft(q.id, qi)"
                            :aria-label="item.question"
                            :placeholder="
                              item.multiSelect
                                ? '可多选上方选项，或输入补充回答…'
                                : '输入你的回答…'
                            "
                            :disabled="isQuestionBusy(q.id)"
                            rows="2"
                            @input="onQuestionInput(q.id, qi, $event)"
                          ></textarea>
                        </template>
                        <div
                          v-else-if="questionDisplayStatus(q) === 'answered'"
                          class="sc-ai-question-answer"
                        >
                          <span class="sc-ai-question-answer-label">你的回答</span>
                          <span class="sc-ai-question-answer-text">
                            {{ questionItemAnswer(q, qi) || '（未回答）' }}
                          </span>
                        </div>
                      </div>
                      <div
                        v-if="canAnswerQuestion(m, q)"
                        class="sc-ai-question-actions"
                      >
                        <button
                          type="button"
                          class="sc-ai-question-btn is-submit"
                          :disabled="isQuestionBusy(q.id)"
                          :aria-busy="isQuestionBusy(q.id) ? 'true' : 'false'"
                          @click="submitQuestion(q, false)"
                        >
                          {{ isQuestionBusy(q.id) ? '提交中…' : '提交回答' }}
                        </button>
                        <button
                          type="button"
                          class="sc-ai-question-btn is-skip"
                          :disabled="isQuestionBusy(q.id)"
                          @click="submitQuestion(q, true)"
                        >
                          跳过
                        </button>
                      </div>
                      <div class="sc-ai-question-meta">
                        <span v-if="q.expiresAt && questionDisplayStatus(q) === 'pending'">
                          有效期至 {{ fmtTime(q.expiresAt) }}
                          <template v-if="questionCountdown(q)">
                            · {{ questionCountdown(q) }}
                          </template>
                        </span>
                        <span v-if="q.answeredAt">
                          回答时间 {{ fmtTime(q.answeredAt) }}
                        </span>
                      </div>
                    </article>
                  </section>

                  <section
                    v-if="m.role === 'assistant' && m.approvals?.length"
                    class="sc-ai-approvals"
                    aria-label="写操作审批"
                  >
                    <article
                      v-for="approval in m.approvals || []"
                      :key="'approval-' + approval.id"
                      class="sc-ai-approval"
                      :class="'is-' + approvalDisplayStatus(approval)"
                    >
                      <div class="sc-ai-approval-head">
                        <span class="sc-ai-approval-mark" aria-hidden="true"
                          >!</span
                        >
                        <div class="sc-ai-approval-heading">
                          <div class="sc-ai-approval-title">
                            {{
                              approval.title ||
                              approval.toolName ||
                              '写操作审批'
                            }}
                          </div>
                          <div class="sc-ai-approval-sub">
                            <span
                              v-if="approval.toolName"
                              class="sc-ai-approval-tool"
                              >{{ approval.toolName }}</span
                            >
                            <span
                              class="sc-ai-approval-risk"
                              :class="
                                'is-' +
                                (approval.riskLevel || 'unknown').toLowerCase()
                              "
                              >{{ approvalRiskLabel(approval.riskLevel) }}</span
                            >
                          </div>
                        </div>
                        <span class="sc-ai-approval-status">
                          {{
                            approvalStatusLabel(
                              approvalDisplayStatus(approval),
                            )
                          }}
                        </span>
                      </div>

                      <p
                        v-if="approval.summary"
                        class="sc-ai-approval-summary"
                      >
                        {{ approval.summary }}
                      </p>
                      <p class="sc-ai-approval-hint">
                        {{ approvalStatusHint(approval) }}
                      </p>
                      <details
                        v-if="
                          approval.args !== undefined &&
                          approval.args !== null
                        "
                        class="sc-ai-approval-details"
                      >
                        <summary>
                          查看调用参数（{{ approval.toolName || '工具' }}）
                        </summary>
                        <pre class="sc-ai-approval-args">{{
                          approvalArgsText(approval)
                        }}</pre>
                      </details>
                      <div class="sc-ai-approval-meta">
                        <span v-if="approval.expiresAt">
                          有效期至 {{ fmtTime(approval.expiresAt) }}
                          <template v-if="approvalCountdown(approval)">
                            · {{ approvalCountdown(approval) }}
                          </template>
                        </span>
                        <span v-if="approval.decidedAt">
                          审批时间 {{ fmtTime(approval.decidedAt) }}
                        </span>
                        <span v-if="approval.decidedBy">
                          审批人 #{{ approval.decidedBy }}
                        </span>
                      </div>
                      <div
                        v-if="approval.reason"
                        class="sc-ai-approval-reason"
                      >
                        原因：{{ approval.reason }}
                      </div>
                      <div
                        v-if="
                          canDecideApproval(m, approval)
                        "
                        class="sc-ai-approval-actions"
                      >
                        <button
                          type="button"
                          class="sc-ai-approval-btn is-approve"
                          :disabled="isApprovalBusy(approval.id)"
                          :aria-busy="
                            isApprovalBusy(approval.id) ? 'true' : 'false'
                          "
                          @click="decideChatApproval(approval, 'approved')"
                        >
                          {{
                            isApprovalBusy(approval.id)
                              ? '提交中…'
                              : '批准执行'
                          }}
                        </button>
                        <button
                          type="button"
                          class="sc-ai-approval-btn is-reject"
                          :disabled="isApprovalBusy(approval.id)"
                          :aria-busy="
                            isApprovalBusy(approval.id) ? 'true' : 'false'
                          "
                          @click="decideChatApproval(approval, 'rejected')"
                        >
                          拒绝
                        </button>
                      </div>
                    </article>
                  </section>

                  <div
                    class="sc-ai-msg"
                    :class="{ 'is-error': m.error || m.runStatus === 'error' }"
                  >
                    <div v-if="m.role === 'user'" class="sc-ai-user-text">
                      {{ m.content }}
                    </div>
                    <template v-else>
                      <div
                        v-if="m.content"
                        class="sc-ai-md"
                        v-html="md2html(m.content)"
                      ></div>
                      <div
                        v-if="m.pending"
                        class="sc-ai-typing"
                        role="status"
                      >
                        <span class="sc-ai-typing-dots" aria-hidden="true">
                          <i></i><i></i><i></i>
                        </span>
                        <span>{{ pendingText(m) }}</span>
                      </div>
                      <div
                        v-if="m.runStatus === 'error' && m.runError"
                        class="sc-ai-run-error"
                        role="alert"
                      >
                        {{ m.runError }}
                      </div>
                    </template>
                  </div>

                  <div
                    v-if="(m.content && !m.pending) || canRetryAssistantSend(i)"
                    class="sc-ai-msg-actions"
                  >
                    <button
                      v-if="m.content && !m.pending"
                      class="sc-ai-copy"
                      type="button"
                      aria-label="复制消息内容"
                      @click="copyText(m.content)"
                    >
                      复制
                    </button>
                    <button
                      v-if="canRetryAssistantSend(i)"
                      class="sc-ai-copy sc-ai-retry"
                      type="button"
                      :disabled="sending || loadingConv"
                      @click="retryFailedAssistantSend(i)"
                    >
                      {{
                        confirmChat || m.retryNeedsPreview
                          ? '重新查看并发送'
                          : '重新发送'
                      }}
                    </button>
                  </div>
                </div>
                <div
                  v-if="m.role === 'user'"
                  class="sc-ai-ava is-user"
                  aria-hidden="true"
                >
                  我
                </div>
              </div>
            </div>

            <button
              v-show="showBackToBottom"
              class="sc-ai-back-bottom"
              type="button"
              @click="backToBottom"
            >
              <span aria-hidden="true">↓</span>
              回到底部
            </button>
          </div>

          <!-- 工作区文件：composer 上方的引用入口与已选 chips（仅当前输入使用） -->
          <div class="sc-ai-workspace-bar">
            <div class="sc-ai-workspace-bar-head">
              <button
                class="sc-ai-workspace-trigger"
                type="button"
                :disabled="!toolsEnabled"
                :title="
                  toolsEnabled
                    ? '选择或上传工作区文件'
                    : '开启 Agent 工具后才能上传或引用工作区文件'
                "
                aria-label="打开工作区文件选择与上传"
                aria-haspopup="dialog"
                :aria-describedby="
                  toolsEnabled ? undefined : 'sc-ai-workspace-disabled-hint'
                "
                @click="openWorkspaceFileDialog"
              >
                <svg
                  class="sc-ai-workspace-icon"
                  viewBox="0 0 24 24"
                  width="15"
                  height="15"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.8"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                  focusable="false"
                >
                  <path
                    d="M21.44 11.05l-8.49 8.49a5.5 5.5 0 0 1-7.78-7.78l8.49-8.49a3.5 3.5 0 0 1 4.95 4.95l-8.49 8.49a1.5 1.5 0 0 1-2.12-2.12l7.78-7.78"
                  />
                </svg>
                <span>工作区文件</span>
                <span
                  v-if="selectedWorkspaceFiles.length > 0"
                  class="sc-ai-workspace-count"
                  aria-hidden="true"
                >
                  {{ selectedWorkspaceFiles.length }}
                </span>
              </button>
              <span
                v-if="!toolsEnabled"
                id="sc-ai-workspace-disabled-hint"
                class="sc-ai-workspace-disabled"
              >
                开启 Agent 工具后可上传或引用工作区文件
              </span>
              <span
                v-else-if="selectedWorkspaceFiles.length > 0"
                class="sc-ai-workspace-tip"
              >
                仅用于当前对话的本次输入，发送后自动清空引用。
              </span>
            </div>
            <ul
              v-if="selectedWorkspaceFiles.length > 0"
              class="sc-ai-workspace-chips"
              aria-label="已引用的工作区文件"
            >
              <li
                v-for="file in selectedWorkspaceFiles"
                :key="file.path"
                class="sc-ai-workspace-chip"
              >
                <span class="sc-ai-workspace-chip-text">
                  <span class="sc-ai-workspace-chip-name">{{ file.name }}</span>
                  <span class="sc-ai-workspace-chip-path">{{ file.path }}</span>
                </span>
                <button
                  class="sc-ai-workspace-chip-remove"
                  type="button"
                  :aria-label="'移除工作区文件 ' + file.path"
                  :title="'移除 ' + file.path"
                  @click="removeSelectedWorkspaceFile(file.path)"
                >
                  <svg
                    viewBox="0 0 24 24"
                    width="12"
                    height="12"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="2"
                    stroke-linecap="round"
                    aria-hidden="true"
                    focusable="false"
                  >
                    <path d="M6 6l12 12M18 6L6 18" />
                  </svg>
                </button>
              </li>
            </ul>
          </div>

          <div class="sc-ai-composer">
            <textarea
              ref="inputRef"
              v-model="input"
              class="sc-ai-input"
              rows="1"
              aria-label="输入消息"
              placeholder="输入问题，Enter 发送，Shift + Enter 换行"
              @input="onInput"
              @keydown="onKeydown"
            ></textarea>
            <button
              class="sc-ai-preview-open"
              type="button"
              :disabled="sending || loadingConv || !input.trim()"
              title="查看本次将发送的完整提示词，不会发送消息"
              @click="viewCurrentPromptPreview"
            >
              查看本次将发送
            </button>
            <button
              class="sc-ai-send"
              type="button"
              :class="{ 'is-stop': sending }"
              :disabled="!sending && (loadingConv || !input.trim())"
              :title="sending ? '停止生成' : '发送（Enter）'"
              @click="onSendClick"
            >
              {{ sending ? '停止' : '发送' }}
            </button>
          </div>
          <div class="sc-ai-hint">
            <span>
              Enter 发送 · Shift + Enter 换行 · 发送前确认：{{
                confirmChat ? '开启' : '关闭'
              }}
            </span>
            <span
              v-if="hasPendingPreview && !sending"
              class="sc-ai-preview-pending"
              role="status"
            >
              预览已生成，尚未发送。
              <button
                type="button"
                class="sc-ai-preview-link"
                @click="viewCurrentPromptPreview"
              >
                查看并确认
              </button>
            </span>
            <span v-if="sending" class="sc-ai-hint-busy">
              可关闭窗口，生成会继续
            </span>
            <span v-else-if="loadingConv">加载会话中…</span>
          </div>
        </section>
      </div>
    </el-dialog>

    <el-dialog
      v-model="workspaceFileDialogOpen"
      class="sc-ai-file-dialog"
      modal-class="sc-ai-file-modal"
      width="min(640px, calc(100vw - 32px))"
      title="工作区文件"
      append-to-body
      align-center
      :close-on-click-modal="false"
      @closed="onWorkspaceFileDialogClosed"
    >
      <div class="sc-ai-workspace-dialog">
        <p class="sc-ai-workspace-dialog-desc">
          上传或选择当前账号私有工作区中的文件。确认引用后，文件路径会随下一条消息发送，AI 通过 Agent 工具读取内容。
        </p>
        <p v-if="!toolsEnabled" class="sc-ai-workspace-alert" role="status">
          Agent 工具已关闭，无法上传或引用工作区文件；请开启后再试。
        </p>

        <div class="sc-ai-workspace-upload">
          <input
            ref="workspaceFileInputRef"
            class="sc-ai-workspace-file-input"
            type="file"
            tabindex="-1"
            aria-hidden="true"
            :accept="WORKSPACE_FILE_ACCEPT"
            @change="onWorkspaceFileInputChange"
          />
          <button
            type="button"
            class="sc-ai-workspace-upload-btn"
            :disabled="workspaceFileUploading || !toolsEnabled"
            :aria-busy="workspaceFileUploading"
            aria-label="上传文件到工作区"
            @click="onWorkspaceFileUploadClick"
          >
            <span
              v-if="workspaceFileUploading"
              class="sc-ai-workspace-spinner"
              aria-hidden="true"
            ></span>
            {{ workspaceFileUploading ? '上传中…' : '上传文件' }}
          </button>
          <span class="sc-ai-workspace-upload-note">
            单个文件，最大 10 MiB；支持 txt、md、pdf、docx、xlsx、png、zip 等格式（上传到工作区根目录）。
          </span>
        </div>
        <p
          v-if="workspaceFileUploadError"
          class="sc-ai-workspace-alert"
          role="alert"
        >
          {{ workspaceFileUploadError }}
        </p>

        <div class="sc-ai-workspace-meta">
          <span v-if="workspaceFileUsage" class="sc-ai-workspace-quota">
            存储用量：{{ fmtBytes(workspaceFileUsage.usageBytes) }} /
            {{ fmtBytes(workspaceFileUsage.quotaBytes) }}
          </span>
          <span v-else class="sc-ai-workspace-quota">存储用量：—</span>
          <span class="sc-ai-workspace-draft-count">
            已勾选 {{ workspaceFileDraft.length }} 个
          </span>
        </div>
        <input
          v-model="workspaceFileQuery"
          class="sc-ai-workspace-search"
          type="search"
          aria-label="按路径搜索工作区文件"
          placeholder="按路径搜索，例如 notes/"
        />

        <div class="sc-ai-workspace-list-wrap">
          <p
            v-if="workspaceFileLoading && workspaceFileItems.length === 0"
            class="sc-ai-workspace-state"
            role="status"
          >
            <span class="sc-ai-workspace-spinner" aria-hidden="true"></span>
            正在加载工作区文件…
          </p>
          <div
            v-else-if="workspaceFileLoadError && workspaceFileItems.length === 0"
            class="sc-ai-workspace-state sc-ai-workspace-error"
            role="alert"
          >
            <p>{{ workspaceFileLoadError }}</p>
            <button
              type="button"
              class="sc-ai-workspace-btn"
              :disabled="workspaceFileLoading"
              @click="loadWorkspaceFiles"
            >
              {{ workspaceFileLoading ? '重试中…' : '重试' }}
            </button>
          </div>
          <p
            v-else-if="workspaceFileItems.length === 0"
            class="sc-ai-workspace-state"
          >
            工作区暂无文件，可先上传一个。
          </p>
          <template v-else>
            <div
              v-if="workspaceFileLoadError"
              class="sc-ai-workspace-inline-error"
              role="alert"
            >
              <span>{{ workspaceFileLoadError }}</span>
              <button
                type="button"
                class="sc-ai-workspace-btn"
                :disabled="workspaceFileLoading"
                @click="loadWorkspaceFiles"
              >
                {{ workspaceFileLoading ? '重试中…' : '重试' }}
              </button>
            </div>
            <p
              v-if="workspaceFileLoading"
              class="sc-ai-workspace-status"
              role="status"
            >
              <span class="sc-ai-workspace-spinner" aria-hidden="true"></span>
              正在刷新工作区文件…
            </p>
            <ul
              v-if="filteredWorkspaceFiles.length > 0"
              class="sc-ai-workspace-list"
              aria-label="工作区文件列表"
            >
              <li v-for="file in filteredWorkspaceFiles" :key="file.path">
                <label
                  class="sc-ai-workspace-row"
                  :class="{
                    'is-selected': isWorkspaceFileDraftSelected(file.path)
                  }"
                >
                  <input
                    class="sc-ai-workspace-check"
                    type="checkbox"
                    :checked="isWorkspaceFileDraftSelected(file.path)"
                    :aria-label="'选择文件 ' + file.path"
                    @change="toggleWorkspaceFileDraft(file)"
                  />
                  <span class="sc-ai-workspace-row-main">
                    <span class="sc-ai-workspace-row-path">{{ file.path }}</span>
                    <span class="sc-ai-workspace-row-meta">
                      <span>{{ fmtBytes(file.bytes) }}</span>
                      <span aria-hidden="true">·</span>
                      <span :title="file.updatedAt">
                        更新于 {{ fmtTime(file.updatedAt) }}
                      </span>
                    </span>
                  </span>
                </label>
              </li>
            </ul>
            <p v-else class="sc-ai-workspace-state">
              没有匹配「{{ workspaceFileQuery.trim() }}」的文件。
            </p>
            <p
              v-if="workspaceFileUsage?.truncated"
              class="sc-ai-workspace-truncated"
            >
              共 {{ workspaceFileUsage.total }} 个文件，当前仅加载前 {{ workspaceFileItems.length }} 个；可输入路径筛选已加载文件。
            </p>
          </template>
        </div>
      </div>
      <template #footer>
        <div class="sc-ai-workspace-footer">
          <span class="sc-ai-workspace-footer-count">
            已选 {{ workspaceFileDraft.length }} 个文件
          </span>
          <div class="sc-ai-workspace-footer-actions">
            <button
              type="button"
              class="sc-ai-workspace-btn"
              @click="workspaceFileDialogOpen = false"
            >
              取消
            </button>
            <button
              type="button"
              class="sc-ai-workspace-btn is-primary"
              :disabled="workspaceFileUploading || !toolsEnabled"
              @click="confirmWorkspaceFileSelection"
            >
              引用所选文件 ({{ workspaceFileDraft.length }})
            </button>
          </div>
        </div>
      </template>
    </el-dialog>

    <PromptPreviewDialog
      v-model="promptPreviewOpen"
      :preview="promptPreviewData"
      :loading="promptPreviewLoading"
      :error="promptPreviewError"
      :expired="promptPreviewExpired"
      :seconds-left="promptPreviewSecondsLeft"
      edit-label="本次用户提示词"
      :edit-value="input.trim()"
      @repreview="handlePromptPreviewTextEdit"
      @confirm="confirmPromptPreview"
      @retry="retryPromptPreview"
    />
  </div>
</template>

<style>
/* 根节点不建立 stacking context；FAB 通过 Teleport 直接挂在 body 上。 */
.sc-ai-assist-root {
  display: contents;
}

.sc-ai-fab,
.sc-ai-assist-modal,
.sc-ai-file-modal,
.sc-ai-file-dialog,
.sc-ai-assist-popper {
  --sc-ai-bg: var(--el-bg-color);
  --sc-ai-panel: var(--el-fill-color-lighter);
  --sc-ai-soft: var(--el-fill-color-light);
  --sc-ai-hover: var(--el-fill-color-light);
  --sc-ai-text: var(--el-text-color-primary);
  --sc-ai-text-2: var(--el-text-color-regular);
  --sc-ai-text-muted: var(--el-text-color-regular);
  --sc-ai-border: var(--el-border-color-lighter);
  --sc-ai-border-strong: var(--el-border-color);
  --sc-ai-primary: var(--el-color-primary);
  --sc-ai-on-primary: var(--el-color-white);
  --sc-ai-danger: var(--el-color-danger);
  --sc-ai-success: var(--el-color-success);
  --sc-ai-warning: var(--el-color-warning);
  --sc-ai-code-bg: var(--el-fill-color-light);
  --sc-ai-primary-soft: color-mix(
    in srgb,
    var(--sc-ai-primary) 10%,
    var(--sc-ai-bg)
  );
  --sc-ai-danger-soft: color-mix(
    in srgb,
    var(--sc-ai-danger) 11%,
    var(--sc-ai-bg)
  );
  --sc-ai-success-soft: color-mix(
    in srgb,
    var(--sc-ai-success) 12%,
    var(--sc-ai-bg)
  );
  --sc-ai-warning-soft: color-mix(
    in srgb,
    var(--sc-ai-warning) 12%,
    var(--sc-ai-bg)
  );
  --sc-ai-danger-ink: color-mix(
    in srgb,
    var(--sc-ai-danger) 70%,
    var(--sc-ai-text)
  );
  --sc-ai-success-ink: color-mix(
    in srgb,
    var(--sc-ai-success) 58%,
    var(--sc-ai-text)
  );
  --sc-ai-radius: 18px;
  --sc-ai-shadow-dialog:
    0 24px 64px rgb(0 0 0 / 20%), 0 2px 8px rgb(0 0 0 / 8%);
  --sc-ai-shadow-small: 0 4px 14px rgb(0 0 0 / 12%);
  --sc-ai-shadow-fab: 0 10px 26px
    color-mix(in srgb, var(--sc-ai-primary) 32%, transparent);
  color-scheme: light;
}

/* playground 没有加载 Element Plus dark css-vars，因此按项目的 html.dark 约定覆写局部 token。 */
html.dark .sc-ai-fab,
html.dark .sc-ai-assist-modal,
html.dark .sc-ai-file-modal,
html.dark .sc-ai-file-dialog,
html.dark .sc-ai-assist-popper {
  --sc-ai-bg: hsl(var(--popover));
  --sc-ai-panel: hsl(var(--accent-lighter));
  --sc-ai-soft: hsl(var(--accent));
  --sc-ai-hover: hsl(var(--accent-hover));
  --sc-ai-text: hsl(var(--foreground));
  --sc-ai-text-2: hsl(var(--foreground) / 82%);
  --sc-ai-text-muted: hsl(var(--muted-foreground));
  --sc-ai-border: hsl(var(--border) / 70%);
  --sc-ai-border-strong: hsl(var(--border));
  --sc-ai-primary: hsl(var(--primary));
  --sc-ai-on-primary: hsl(var(--primary-foreground));
  --sc-ai-danger: hsl(var(--destructive));
  --sc-ai-success: hsl(var(--success));
  --sc-ai-warning: hsl(var(--warning));
  --sc-ai-code-bg: hsl(var(--background-deep));
  color-scheme: dark;
}

.sc-ai-fab {
  position: fixed;
  right: 26px;
  bottom: 30px;
  z-index: 1700;
  display: inline-flex;
  gap: 8px;
  align-items: center;
  height: 48px;
  padding: 0 16px 0 8px;
  font-family: inherit;
  font-size: 14px;
  font-weight: 600;
  line-height: 1;
  color: var(--sc-ai-on-primary);
  white-space: nowrap;
  cursor: pointer;
  background: var(--sc-ai-primary);
  border: 1px solid transparent;
  border-radius: 999px;
  box-shadow: var(--sc-ai-shadow-fab), 0 2px 6px rgb(0 0 0 / 14%);
  transition:
    transform 0.18s ease,
    box-shadow 0.18s ease,
    filter 0.18s ease;
}

.sc-ai-fab:hover {
  filter: brightness(1.04);
  transform: translateY(-2px);
}

.sc-ai-fab:active {
  transform: translateY(0);
}

.sc-ai-fab:focus-visible {
  outline: 3px solid color-mix(in srgb, var(--sc-ai-primary) 55%, transparent);
  outline-offset: 3px;
}

.sc-ai-fab-mark {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  font-size: 12px;
  font-weight: 800;
  color: var(--sc-ai-text);
  background: var(--sc-ai-bg);
  border-radius: 50%;
}

.sc-ai-fab-text {
  letter-spacing: 0.01em;
}

.sc-ai-fab-busy {
  display: inline-flex;
  gap: 4px;
  align-items: center;
  padding-left: 8px;
  margin-left: 2px;
  font-size: 12px;
  font-weight: 500;
  color: inherit;
  border-left: 1px solid color-mix(in srgb, currentColor 35%, transparent);
}

.sc-ai-fab-busy-dot {
  width: 6px;
  height: 6px;
  background: currentColor;
  border-radius: 50%;
  animation: sc-ai-pulse 1.1s ease-in-out infinite;
}

/* 所有自定义按钮、折叠标题均提供可见键盘焦点环。 */
.sc-ai-assist-modal :where(button, a[href], summary, [tabindex]:not([tabindex='-1'])):focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-assist-modal :where(button:disabled, [aria-disabled='true']) {
  cursor: not-allowed;
}

.sc-ai-assist-modal .el-dialog {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  width: min(720px, calc(100vw - 32px)) !important;
  max-width: calc(100vw - 32px) !important;
  height: min(620px, calc(100dvh - 72px));
  max-height: calc(100dvh - 40px);
  padding: 0;
  margin: clamp(16px, 7vh, 64px) auto !important;
  overflow: hidden;
  color: var(--sc-ai-text);
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: var(--sc-ai-radius);
  box-shadow: var(--sc-ai-shadow-dialog);
}

/* /ai/chat 使用同一个 AiAssistant 实例的整页形态；不复制会话状态。 */
.sc-ai-assist-modal--page {
  padding: 0 !important;
  overflow: hidden !important;
  /* /ai/chat 是整页路由，不是模态弹窗：让未覆盖的顶栏/页签仍能接收点击。
     弹窗自身恢复 pointer-events，避免透明遮罩吞掉离开对话的导航点击。 */
  pointer-events: none !important;
  background: transparent !important;
  backdrop-filter: none !important;
}

.sc-ai-assist-modal--page .el-overlay-dialog {
  padding: 0 !important;
  overflow: hidden !important;
}

.sc-ai-assist-modal--page .el-dialog {
  position: fixed;
  top: var(--sc-ai-chat-top, 88px);
  right: 0;
  bottom: 0;
  left: 0;
  width: 100vw !important;
  max-width: none !important;
  height: auto !important;
  max-height: none !important;
  margin: 0 !important;
  border: 0;
  border-radius: 0;
  box-shadow: none;
  pointer-events: auto !important;
}

.sc-ai-assist-modal .el-dialog__header {
  flex: 0 0 auto;
  padding: 16px 20px 14px;
  margin: 0;
  border-bottom: 1px solid var(--sc-ai-border);
}

.sc-ai-assist-modal .el-dialog__headerbtn {
  top: 16px;
  right: 16px;
  width: 32px;
  height: 32px;
  background: transparent;
  border-radius: 8px;
  transition: background 0.15s ease;
}

.sc-ai-assist-modal .el-dialog__headerbtn:hover {
  background: var(--sc-ai-soft);
}

.sc-ai-assist-modal .el-dialog__headerbtn .el-dialog__close {
  font-size: 18px;
  color: var(--sc-ai-text-muted);
}

.sc-ai-assist-modal .el-dialog__headerbtn:hover .el-dialog__close {
  color: var(--sc-ai-text);
}

.sc-ai-assist-modal .el-dialog__headerbtn:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-assist-modal .el-dialog__body {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  padding: 0;
  overflow: hidden;
}

.sc-ai-head {
  display: flex;
  gap: 10px;
  align-items: center;
  min-width: 0;
  padding-right: 34px;
}

.sc-ai-head-logo {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.02em;
  color: var(--sc-ai-text);
  background: var(--sc-ai-primary-soft);
  border: 1px solid color-mix(in srgb, var(--sc-ai-primary) 26%, var(--sc-ai-border));
  border-radius: 10px;
}

.sc-ai-head-copy {
  flex: 1;
  min-width: 0;
}

.sc-ai-head-title {
  margin: 0;
  font-size: 16px;
  font-weight: 650;
  line-height: 1.3;
  color: var(--sc-ai-text);
}

.sc-ai-head-sub {
  margin: 2px 0 0;
  font-size: 12px;
  line-height: 1.4;
  color: var(--sc-ai-text-muted);
}

.sc-ai-head-busy {
  display: inline-flex;
  flex: 0 0 auto;
  gap: 5px;
  align-items: center;
  padding: 3px 9px;
  margin-left: auto;
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.4;
  color: var(--sc-ai-text-2);
  white-space: nowrap;
  background: var(--sc-ai-warning-soft);
  border: 1px solid color-mix(in srgb, var(--sc-ai-warning) 30%, var(--sc-ai-border));
  border-radius: 999px;
}

.sc-ai-head-action {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  height: 28px;
  padding: 0 10px;
  margin-left: 8px;
  font-family: inherit;
  font-size: 12px;
  font-weight: 500;
  line-height: 1;
  color: var(--sc-ai-text-2);
  white-space: nowrap;
  cursor: pointer;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 999px;
}

.sc-ai-head-copy + .sc-ai-head-action {
  margin-left: auto;
}

.sc-ai-head-action:hover {
  color: var(--sc-ai-text);
  background: var(--sc-ai-soft);
}

.sc-ai-head-action:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-head-busy-dot {
  width: 6px;
  height: 6px;
  background: var(--sc-ai-warning);
  border-radius: 50%;
  animation: sc-ai-pulse 1.1s ease-in-out infinite;
}

.sc-ai-body {
  position: relative;
  display: flex;
  flex: 1;
  min-height: 0;
  overflow: hidden;
  background: var(--sc-ai-bg);
}

.sc-ai-side {
  display: flex;
  flex: 0 0 232px;
  flex-direction: column;
  min-width: 0;
  background: var(--sc-ai-panel);
  border-right: 1px solid var(--sc-ai-border);
}

.sc-ai-side.is-collapsed {
  display: none;
}

.sc-ai-side-head {
  display: flex;
  flex: 0 0 auto;
  gap: 6px;
  align-items: center;
  padding: 14px 12px 8px 14px;
}

.sc-ai-side-head-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--sc-ai-text-2);
}

.sc-ai-side-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 18px;
  padding: 0 6px;
  font-size: 11px;
  line-height: 1;
  color: var(--sc-ai-text-2);
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: 999px;
}

.sc-ai-side-close {
  display: none;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  padding: 0;
  margin-left: auto;
  font-size: 18px;
  line-height: 1;
  color: var(--sc-ai-text-muted);
  cursor: pointer;
  background: transparent;
  border: 0;
  border-radius: 7px;
}

.sc-ai-side-close:hover {
  color: var(--sc-ai-text);
  background: var(--sc-ai-soft);
}

.sc-ai-conv-list {
  flex: 1;
  min-height: 0;
  padding: 0 8px;
  overflow-y: auto;
  overscroll-behavior: contain;
}

.sc-ai-side-empty {
  padding: 26px 8px;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--sc-ai-text-muted);
  text-align: center;
}

.sc-ai-conv {
  display: flex;
  gap: 4px;
  align-items: stretch;
  padding-right: 4px;
  margin-bottom: 4px;
  border: 1px solid transparent;
  border-radius: 10px;
  transition:
    background 0.14s ease,
    border-color 0.14s ease;
}

.sc-ai-conv:hover {
  background: var(--sc-ai-soft);
}

.sc-ai-conv.active {
  background: var(--sc-ai-primary-soft);
  border-color: color-mix(in srgb, var(--sc-ai-primary) 24%, var(--sc-ai-border));
}

.sc-ai-conv.is-disabled {
  opacity: 0.62;
}

.sc-ai-conv-main {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  padding: 8px 4px 8px 10px;
  font: inherit;
  color: var(--sc-ai-text);
  text-align: left;
  cursor: pointer;
  background: transparent;
  border: 0;
  border-radius: 8px;
}

.sc-ai-conv-main:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: -2px;
}

.sc-ai-conv.is-disabled .sc-ai-conv-main {
  cursor: not-allowed;
}

.sc-ai-conv-title {
  display: block;
  overflow: hidden;
  font-size: 13px;
  font-weight: 500;
  color: var(--sc-ai-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sc-ai-conv-meta {
  display: block;
  overflow: hidden;
  font-size: 11.5px;
  line-height: 1.4;
  color: var(--sc-ai-text-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 删除按钮始终可见（触屏设备没有 hover）。 */
.sc-ai-conv-del {
  display: inline-flex;
  flex: 0 0 auto;
  align-self: center;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  padding: 0;
  color: var(--sc-ai-text-muted);
  cursor: pointer;
  background: transparent;
  border: 0;
  border-radius: 7px;
  opacity: 1;
  transition:
    background 0.14s ease,
    color 0.14s ease;
}

.sc-ai-conv-del:hover:not(:disabled) {
  color: var(--sc-ai-danger-ink);
  background: var(--sc-ai-danger-soft);
}

.sc-ai-conv-del:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 1px;
}

.sc-ai-conv-del:disabled {
  cursor: not-allowed;
  opacity: 0.4;
}

.sc-ai-new-btn {
  display: flex;
  flex: 0 0 auto;
  gap: 5px;
  align-items: center;
  justify-content: center;
  margin: 8px;
  padding: 9px 10px;
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--sc-ai-text-2);
  cursor: pointer;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 10px;
  transition:
    border-color 0.14s ease,
    background 0.14s ease;
}

.sc-ai-new-btn:hover:not(:disabled) {
  color: var(--sc-ai-text);
  background: var(--sc-ai-soft);
  border-color: color-mix(in srgb, var(--sc-ai-primary) 45%, var(--sc-ai-border-strong));
}

.sc-ai-new-btn:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-new-btn:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.sc-ai-main {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  background: var(--sc-ai-bg);
}

.sc-ai-toolbar {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: wrap;
  gap: 8px 10px;
  align-items: center;
  padding: 10px 16px;
  background: var(--sc-ai-bg);
  border-bottom: 1px solid var(--sc-ai-border);
}

.sc-ai-toolbar-main {
  display: flex;
  flex: 1 1 250px;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  min-width: 0;
}

.sc-ai-toolbar-actions {
  display: flex;
  flex: 0 0 auto;
  gap: 10px;
  align-items: center;
  margin-left: auto;
}

.sc-ai-tool-btn {
  display: inline-flex;
  flex: 0 0 auto;
  gap: 6px;
  align-items: center;
  justify-content: center;
  height: 32px;
  padding: 0 10px;
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 500;
  line-height: 1;
  color: var(--sc-ai-text-2);
  white-space: nowrap;
  cursor: pointer;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 8px;
  transition:
    background 0.14s ease,
    border-color 0.14s ease,
    color 0.14s ease;
}

.sc-ai-tool-btn:hover:not(:disabled) {
  color: var(--sc-ai-text);
  background: var(--sc-ai-soft);
}

.sc-ai-tool-btn:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 1px;
}

.sc-ai-tool-btn:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.sc-ai-tool-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  font-size: 11px;
  font-weight: 500;
  color: var(--sc-ai-text-2);
  background: var(--sc-ai-soft);
  border-radius: 999px;
}

.sc-ai-tool-new {
  color: var(--sc-ai-text);
  background: var(--sc-ai-primary-soft);
  border-color: transparent;
}

.sc-ai-tool-new:hover:not(:disabled) {
  background: color-mix(in srgb, var(--sc-ai-primary) 17%, var(--sc-ai-bg));
  border-color: color-mix(in srgb, var(--sc-ai-primary) 28%, var(--sc-ai-border));
}

.sc-ai-toolbar-main .sc-ai-model-select {
  flex: 1 1 150px;
  width: auto;
  min-width: 0;
  max-width: 340px;
}

.sc-ai-assist-modal .sc-ai-model-select .el-select__wrapper {
  min-height: 32px;
  padding: 3px 10px;
  font-size: 12.5px;
  color: var(--sc-ai-text);
  background: var(--sc-ai-soft);
  border-radius: 8px;
  box-shadow: 0 0 0 1px var(--sc-ai-border-strong) inset;
}

.sc-ai-assist-modal .sc-ai-model-select .el-select__wrapper:hover {
  box-shadow: 0 0 0 1px
    color-mix(in srgb, var(--sc-ai-primary) 55%, var(--sc-ai-border-strong)) inset;
}

.sc-ai-assist-modal .sc-ai-model-select .el-select__wrapper.is-focused {
  box-shadow:
    0 0 0 1px var(--sc-ai-primary) inset,
    0 0 0 3px color-mix(in srgb, var(--sc-ai-primary) 16%, transparent);
}

.sc-ai-assist-modal .sc-ai-model-select .el-select__selected-item {
  color: var(--sc-ai-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sc-ai-assist-modal .sc-ai-model-select .el-select__placeholder {
  color: var(--sc-ai-text);
}

.sc-ai-assist-modal .sc-ai-model-select .el-select__caret {
  font-size: 14px;
  color: var(--sc-ai-text-muted);
}

.sc-ai-tools-toggle {
  display: inline-flex;
  flex: 0 0 auto;
  gap: 6px;
  align-items: center;
  font-size: 12.5px;
  color: var(--sc-ai-text-2);
  white-space: nowrap;
  user-select: none;
}

.sc-ai-tools-toggle.is-on .sc-ai-tools-label {
  color: var(--sc-ai-text);
}

.sc-ai-tools-toggle .el-switch {
  --el-switch-on-color: var(--sc-ai-primary);
  --el-switch-off-color: var(--sc-ai-border-strong);
}

.sc-ai-assist-popper.el-popper {
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: 10px;
  box-shadow: var(--sc-ai-shadow-small);
}

.sc-ai-assist-popper .el-popper__arrow::before {
  background: var(--sc-ai-bg);
  border-color: var(--sc-ai-border);
}

.sc-ai-assist-popper .el-select-dropdown {
  background: transparent;
}

.sc-ai-assist-popper .el-select-dropdown__item {
  font-size: 13px;
  color: var(--sc-ai-text-2);
}

.sc-ai-assist-popper .el-select-dropdown__item:hover,
.sc-ai-assist-popper .el-select-dropdown__item.is-hovering {
  color: var(--sc-ai-text);
  background: var(--sc-ai-soft);
}

.sc-ai-assist-popper .el-select-dropdown__item.is-selected {
  font-weight: 600;
  color: var(--sc-ai-text);
  background: var(--sc-ai-primary-soft);
}

.sc-ai-assist-popper .el-select-group__title {
  font-size: 12px;
  color: var(--sc-ai-text-muted);
}

.sc-ai-mode-note {
  display: flex;
  flex: 0 0 auto;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  padding: 7px 16px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--sc-ai-text-2);
  background: var(--sc-ai-primary-soft);
  border-bottom: 1px solid
    color-mix(in srgb, var(--sc-ai-primary) 24%, var(--sc-ai-border));
}

.sc-ai-mode-note-text {
  min-width: 0;
  overflow-wrap: anywhere;
}

.sc-ai-mode-note-close {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  font: inherit;
  font-size: 16px;
  line-height: 1;
  color: var(--sc-ai-text-muted);
  cursor: pointer;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 6px;
}

.sc-ai-mode-note-close:hover {
  color: var(--sc-ai-text);
  background: var(--sc-ai-soft);
}

.sc-ai-mode-note-close:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-busy-note {
  display: flex;
  flex: 0 0 auto;
  gap: 8px;
  align-items: center;
  padding: 7px 16px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--sc-ai-text-2);
  background: var(--sc-ai-warning-soft);
  border-bottom: 1px solid
    color-mix(in srgb, var(--sc-ai-warning) 28%, var(--sc-ai-border));
}

.sc-ai-busy-note .sc-ai-spinner {
  color: var(--sc-ai-warning);
}

.sc-ai-spinner {
  box-sizing: border-box;
  display: inline-block;
  flex: 0 0 auto;
  width: 14px;
  height: 14px;
  border: 2px solid color-mix(in srgb, currentColor 25%, transparent);
  border-top-color: currentColor;
  border-radius: 50%;
  animation: sc-ai-spin 0.8s linear infinite;
}

.sc-ai-messages-wrap {
  position: relative;
  display: flex;
  flex: 1;
  min-height: 0;
}

.sc-ai-messages {
  flex: 1;
  min-width: 0;
  padding: 20px 20px 14px;
  overflow-y: auto;
  outline: none;
  overscroll-behavior: contain;
}

.sc-ai-messages:focus-visible {
  box-shadow: inset 0 0 0 2px
    color-mix(in srgb, var(--sc-ai-primary) 55%, transparent);
}

.sc-ai-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 100%;
  padding: 24px 12px;
  text-align: center;
}

.sc-ai-empty-logo {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  height: 52px;
  margin-bottom: 14px;
  font-size: 16px;
  font-weight: 800;
  color: var(--sc-ai-text);
  background: var(--sc-ai-primary-soft);
  border: 1px solid color-mix(in srgb, var(--sc-ai-primary) 24%, var(--sc-ai-border));
  border-radius: 16px;
}

.sc-ai-empty-title {
  margin: 0;
  font-size: 18px;
  font-weight: 650;
  line-height: 1.35;
  color: var(--sc-ai-text);
}

.sc-ai-empty-desc {
  max-width: 440px;
  margin: 6px 0 0;
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--sc-ai-text-muted);
}

.sc-ai-suggests {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  width: min(560px, 100%);
  margin-top: 16px;
}

.sc-ai-suggest {
  padding: 10px 12px;
  font-family: inherit;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--sc-ai-text-2);
  text-align: left;
  cursor: pointer;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: 10px;
  transition:
    background 0.14s ease,
    border-color 0.14s ease;
}

.sc-ai-suggest:hover {
  color: var(--sc-ai-text);
  background: var(--sc-ai-primary-soft);
  border-color: color-mix(in srgb, var(--sc-ai-primary) 28%, var(--sc-ai-border));
}

.sc-ai-suggest:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-row {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  margin-bottom: 16px;
}

.sc-ai-row:last-child {
  margin-bottom: 0;
}

.sc-ai-row.user {
  justify-content: flex-end;
}

.sc-ai-ava {
  display: inline-flex;
  flex: 0 0 30px;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  margin-top: 2px;
  font-size: 11px;
  font-weight: 700;
  color: var(--sc-ai-text);
  background: var(--sc-ai-primary-soft);
  border: 1px solid color-mix(in srgb, var(--sc-ai-primary) 22%, var(--sc-ai-border));
  border-radius: 10px;
}

.sc-ai-ava.is-user {
  color: var(--sc-ai-text-2);
  background: var(--sc-ai-soft);
  border-color: var(--sc-ai-border);
}

.sc-ai-msg-wrap {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  min-width: 0;
  max-width: 84%;
}

.sc-ai-row.assistant .sc-ai-msg-wrap {
  flex: 1;
  align-items: stretch;
  max-width: 100%;
}

.sc-ai-msg {
  box-sizing: border-box;
  padding: 12px 14px;
  overflow-wrap: anywhere;
  font-size: 13.5px;
  line-height: 1.75;
  color: var(--sc-ai-text);
  background: var(--sc-ai-panel);
  border: 1px solid var(--sc-ai-border);
  border-radius: 4px 14px 14px 14px;
}

.sc-ai-row.user .sc-ai-msg {
  max-width: 100%;
  background: var(--sc-ai-primary-soft);
  border-color: color-mix(in srgb, var(--sc-ai-primary) 24%, var(--sc-ai-border));
  border-radius: 14px 4px 14px 14px;
}

.sc-ai-msg.is-error {
  background: var(--sc-ai-danger-soft);
  border-color: color-mix(in srgb, var(--sc-ai-danger) 65%, var(--sc-ai-border));
}

.sc-ai-run-error {
  margin-top: 2px;
  color: var(--sc-ai-danger);
  font-size: 12.5px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.sc-ai-md + .sc-ai-run-error {
  margin-top: 10px;
}

.sc-ai-user-text {
  white-space: pre-wrap;
}

.sc-ai-md > :first-child {
  margin-top: 0;
}

.sc-ai-md > :last-child {
  margin-bottom: 0;
}

.sc-ai-md p {
  margin: 0 0 8px;
}

.sc-ai-md h2,
.sc-ai-md h3,
.sc-ai-md h4 {
  margin: 10px 0 6px;
  font-weight: 650;
  line-height: 1.4;
  color: var(--sc-ai-text);
}

.sc-ai-md h2 {
  font-size: 15px;
}

.sc-ai-md h3 {
  font-size: 14px;
}

.sc-ai-md h4 {
  font-size: 13.5px;
}

.sc-ai-md ul {
  padding-left: 20px;
  margin: 0 0 8px;
}

.sc-ai-md li {
  margin: 2px 0;
}

.sc-ai-md code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.sc-ai-md .code-block {
  box-sizing: border-box;
  max-width: 100%;
  max-height: 360px;
  padding: 10px 12px;
  margin: 8px 0;
  overflow: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.6;
  color: var(--sc-ai-text);
  white-space: pre;
  tab-size: 2;
  background: var(--sc-ai-code-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: 8px;
}

.sc-ai-md .code-block code {
  font-family: inherit;
}

.sc-ai-md .inline-code {
  padding: 1px 5px;
  font-size: 0.92em;
  color: var(--sc-ai-text);
  background: var(--sc-ai-soft);
  border: 1px solid var(--sc-ai-border);
  border-radius: 4px;
}

.sc-ai-typing {
  display: flex;
  gap: 8px;
  align-items: center;
  padding: 2px 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--sc-ai-text-muted);
}

.sc-ai-md + .sc-ai-typing {
  margin-top: 6px;
}

.sc-ai-typing-dots {
  display: inline-flex;
  gap: 3px;
  align-items: center;
}

.sc-ai-typing-dots i {
  width: 5px;
  height: 5px;
  background: currentColor;
  border-radius: 50%;
  animation: sc-ai-bounce 1.2s ease-in-out infinite;
}

.sc-ai-typing-dots i:nth-child(2) {
  animation-delay: 0.15s;
}

.sc-ai-typing-dots i:nth-child(3) {
  animation-delay: 0.3s;
}

@keyframes sc-ai-bounce {
  0%,
  60%,
  100% {
    opacity: 0.35;
    transform: translateY(0);
  }

  30% {
    opacity: 1;
    transform: translateY(-4px);
  }
}

@keyframes sc-ai-spin {
  to {
    transform: rotate(360deg);
  }
}

@keyframes sc-ai-pulse {
  0%,
  100% {
    opacity: 0.35;
  }

  50% {
    opacity: 1;
  }
}

.sc-ai-steps {
  box-sizing: border-box;
  width: 100%;
  margin-bottom: 8px;
  overflow: hidden;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: 12px;
}

.sc-ai-steps-toggle {
  display: flex;
  gap: 8px;
  align-items: center;
  width: 100%;
  padding: 8px 10px;
  font: inherit;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.5;
  color: var(--sc-ai-text-2);
  text-align: left;
  cursor: pointer;
  background: transparent;
  border: 0;
}

.sc-ai-steps-toggle:hover {
  background: var(--sc-ai-soft);
}

.sc-ai-steps-toggle:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: -2px;
}

.sc-ai-steps-chevron {
  display: inline-block;
  flex: 0 0 auto;
  color: var(--sc-ai-text-muted);
  transition: transform 0.15s ease;
}

.sc-ai-steps-chevron.is-open {
  transform: rotate(90deg);
}

.sc-ai-steps-title {
  flex: 0 0 auto;
  font-weight: 600;
  color: var(--sc-ai-text);
}

.sc-ai-steps-summary {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--sc-ai-text-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sc-ai-steps-toggle.is-error .sc-ai-steps-summary {
  color: var(--sc-ai-danger-ink);
}

.sc-ai-steps-toggle .sc-ai-spinner {
  color: var(--sc-ai-primary);
}

.sc-ai-steps-body {
  padding: 0 10px 8px;
  border-top: 1px solid var(--sc-ai-border);
}

.sc-ai-step-list {
  padding: 0;
  margin: 0;
  list-style: none;
}

.sc-ai-step {
  padding: 8px 0;
  border-bottom: 1px dashed var(--sc-ai-border);
}

.sc-ai-step:last-child {
  padding-bottom: 0;
  border-bottom: 0;
}

.sc-ai-step-head {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
  align-items: center;
}

.sc-ai-step-head > .sc-ai-spinner {
  color: var(--sc-ai-primary);
}

.sc-ai-step-icon {
  display: inline-flex;
  flex: 0 0 18px;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  font-size: 11px;
  font-weight: 700;
  color: var(--sc-ai-text-2);
  background: var(--sc-ai-soft);
  border-radius: 50%;
}

.sc-ai-step.is-success .sc-ai-step-icon {
  color: var(--sc-ai-success-ink);
  background: var(--sc-ai-success-soft);
}

.sc-ai-step.is-error .sc-ai-step-icon {
  color: var(--sc-ai-danger-ink);
  background: var(--sc-ai-danger-soft);
}

.sc-ai-step-title {
  flex: 1 1 120px;
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--sc-ai-text);
}

.sc-ai-step-state {
  flex: 0 0 auto;
  padding: 1px 6px;
  font-size: 11px;
  line-height: 1.5;
  color: var(--sc-ai-text-2);
  background: var(--sc-ai-soft);
  border-radius: 999px;
}

.sc-ai-step.is-success .sc-ai-step-state {
  color: var(--sc-ai-success-ink);
  background: var(--sc-ai-success-soft);
}

.sc-ai-step.is-error .sc-ai-step-state {
  color: var(--sc-ai-danger-ink);
  background: var(--sc-ai-danger-soft);
}

.sc-ai-step-duration {
  flex: 0 0 auto;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--sc-ai-text-muted);
  white-space: nowrap;
}

.sc-ai-step-name {
  margin: 2px 0 0 26px;
  overflow-wrap: anywhere;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
  color: var(--sc-ai-text-muted);
}

.sc-ai-step-error {
  max-height: 180px;
  padding: 6px 8px;
  margin-top: 6px;
  overflow: auto;
  font-size: 12px;
  line-height: 1.6;
  color: var(--sc-ai-danger-ink);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  background: var(--sc-ai-danger-soft);
  border-left: 2px solid var(--sc-ai-danger);
  border-radius: 4px;
}

.sc-ai-step-detail {
  margin-top: 6px;
  margin-left: 26px;
}

.sc-ai-step-detail > summary {
  display: inline-block;
  font-size: 12px;
  line-height: 1.6;
  color: var(--sc-ai-text-2);
  cursor: pointer;
  user-select: none;
}

.sc-ai-step-detail > summary:hover {
  color: var(--sc-ai-text);
}

.sc-ai-step-detail > summary:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
  border-radius: 4px;
}

.sc-ai-step-panels {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 6px;
}

.sc-ai-step-panel-label {
  margin-bottom: 3px;
  font-size: 11px;
  font-weight: 600;
  color: var(--sc-ai-text-muted);
}

.sc-ai-step-pre {
  box-sizing: border-box;
  max-width: 100%;
  max-height: 200px;
  padding: 8px 10px;
  margin: 0;
  overflow: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--sc-ai-text-2);
  white-space: pre;
  tab-size: 2;
  background: var(--sc-ai-code-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: 8px;
  overscroll-behavior: contain;
}

.sc-ai-msg-actions {
  display: flex;
  gap: 6px;
  margin-top: 4px;
  padding: 0 2px;
}

.sc-ai-copy {
  display: inline-flex;
  gap: 4px;
  align-items: center;
  padding: 2px 6px;
  font: inherit;
  font-size: 12px;
  line-height: 1.4;
  color: var(--sc-ai-text-muted);
  cursor: pointer;
  background: transparent;
  border: 0;
  border-radius: 6px;
}

.sc-ai-copy:hover {
  color: var(--sc-ai-text);
  background: var(--sc-ai-soft);
}

.sc-ai-copy:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 1px;
}

.sc-ai-back-bottom {
  position: absolute;
  bottom: 12px;
  left: 50%;
  z-index: 1;
  display: inline-flex;
  gap: 4px;
  align-items: center;
  height: 30px;
  padding: 0 12px;
  font: inherit;
  font-size: 12px;
  line-height: 1;
  color: var(--sc-ai-text-2);
  white-space: nowrap;
  cursor: pointer;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 999px;
  box-shadow: var(--sc-ai-shadow-small);
  transform: translateX(-50%);
}

.sc-ai-back-bottom:hover {
  color: var(--sc-ai-text);
  border-color: var(--sc-ai-primary);
}

.sc-ai-back-bottom:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-composer {
  display: flex;
  flex: 0 0 auto;
  gap: 8px;
  align-items: flex-end;
  padding: 12px 16px 8px;
  background: var(--sc-ai-bg);
  border-top: 1px solid var(--sc-ai-border);
}

.sc-ai-input {
  box-sizing: border-box;
  flex: 1;
  min-width: 0;
  min-height: 40px;
  max-height: 132px;
  padding: 9px 12px;
  overflow-y: auto;
  font: inherit;
  font-size: 13.5px;
  line-height: 1.5;
  color: var(--sc-ai-text);
  resize: none;
  outline: none;
  background: var(--sc-ai-soft);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 12px;
  transition:
    border-color 0.14s ease,
    box-shadow 0.14s ease,
    background 0.14s ease;
}

.sc-ai-input::placeholder {
  color: var(--sc-ai-text-muted);
}

.sc-ai-input:hover {
  border-color: color-mix(in srgb, var(--sc-ai-primary) 42%, var(--sc-ai-border-strong));
}

.sc-ai-input:focus {
  background: var(--sc-ai-bg);
  border-color: var(--sc-ai-primary);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--sc-ai-primary) 16%, transparent);
}

.sc-ai-send {
  flex: 0 0 auto;
  height: 40px;
  padding: 0 18px;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  color: var(--sc-ai-on-primary);
  white-space: nowrap;
  cursor: pointer;
  background: var(--sc-ai-primary);
  border: 1px solid transparent;
  border-radius: 12px;
  transition:
    filter 0.14s ease,
    background 0.14s ease;
}

.sc-ai-send:hover:not(:disabled) {
  filter: brightness(1.04);
}

.sc-ai-send:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-send:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.sc-ai-send.is-stop {
  color: var(--sc-ai-danger-ink);
  background: var(--sc-ai-danger-soft);
  border-color: color-mix(in srgb, var(--sc-ai-danger) 40%, var(--sc-ai-border));
}

.sc-ai-hint {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: wrap;
  gap: 4px 12px;
  justify-content: space-between;
  padding: 0 16px 10px;
  font-size: 11.5px;
  line-height: 1.4;
  color: var(--sc-ai-text-muted);
  background: var(--sc-ai-bg);
}

.sc-ai-hint-busy {
  color: var(--sc-ai-text-2);
}

.sc-ai-side-backdrop {
  display: none;
}


/* 技能选择（AI Agent 模式） */
.sc-ai-toolbar-main .sc-ai-skill-select {
  flex: 1 1 130px;
  max-width: 280px;
}

.sc-ai-skill-empty {
  padding: 8px 12px;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--sc-ai-text-muted);
  text-align: center;
}

.sc-ai-skill-error {
  display: inline-flex;
  flex: 0 0 auto;
  gap: 4px;
  align-items: center;
  font-size: 12px;
  color: var(--sc-ai-danger-ink);
  white-space: nowrap;
}

.sc-ai-skill-error button {
  padding: 0;
  font: inherit;
  color: inherit;
  text-decoration: underline;
  cursor: pointer;
  background: none;
  border: 0;
  border-radius: 3px;
}

.sc-ai-skill-error button:hover {
  text-decoration: none;
}

.sc-ai-skill-error button:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

/* 知识库引用来源 */
.sc-ai-citations {
  padding-top: 8px;
  margin-top: 8px;
  border-top: 1px dashed var(--sc-ai-border);
}

.sc-ai-citations-title {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--sc-ai-text-muted);
  letter-spacing: 0.02em;
}

.sc-ai-citations-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0;
  margin: 6px 0 0;
  list-style: none;
}

.sc-ai-citation {
  display: inline-flex;
  flex-direction: column;
  gap: 2px;
  max-width: 100%;
  padding: 5px 8px;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: 8px;
}

.sc-ai-citation-title,
.sc-ai-citation-meta {
  line-height: 1.4;
  overflow-wrap: anywhere;
}

.sc-ai-citation-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--sc-ai-text);
}

.sc-ai-citation-meta {
  font-size: 11px;
  color: var(--sc-ai-text-muted);
}

.sc-ai-citation-link {
  color: var(--sc-ai-primary);
  text-decoration: underline;
  text-underline-offset: 2px;
  cursor: pointer;
}

.sc-ai-citation-link:hover,
.sc-ai-citation-link:focus-visible {
  text-decoration-thickness: 2px;
}

/* 写操作审批卡片 */
.sc-ai-approvals {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 8px;
}

.sc-ai-approval {
  padding: 10px 12px;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 12px;
}

.sc-ai-approval.is-pending {
  background: color-mix(in srgb, var(--sc-ai-warning) 6%, var(--sc-ai-bg));
  border-color: color-mix(
    in srgb,
    var(--sc-ai-warning) 45%,
    var(--sc-ai-border)
  );
}

.sc-ai-approval.is-approved,
.sc-ai-approval.is-executing {
  border-color: color-mix(
    in srgb,
    var(--sc-ai-primary) 32%,
    var(--sc-ai-border)
  );
}

.sc-ai-approval.is-executed {
  background: color-mix(in srgb, var(--sc-ai-success) 5%, var(--sc-ai-bg));
  border-color: color-mix(
    in srgb,
    var(--sc-ai-success) 35%,
    var(--sc-ai-border)
  );
}

.sc-ai-approval.is-failed,
.sc-ai-approval.is-rejected {
  border-color: color-mix(
    in srgb,
    var(--sc-ai-danger) 38%,
    var(--sc-ai-border)
  );
}

.sc-ai-approval-head {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 8px;
  align-items: flex-start;
}

.sc-ai-approval-mark {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  font-size: 13px;
  font-weight: 800;
  color: color-mix(in srgb, var(--sc-ai-warning) 70%, var(--sc-ai-text));
  background: var(--sc-ai-warning-soft);
  border-radius: 50%;
}

.sc-ai-approval-heading {
  flex: 1 1 140px;
  min-width: 0;
}

.sc-ai-approval-title {
  font-size: 13px;
  font-weight: 600;
  line-height: 1.45;
  color: var(--sc-ai-text);
  overflow-wrap: anywhere;
}

.sc-ai-approval-sub {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  align-items: center;
  margin-top: 3px;
}

.sc-ai-approval-tool {
  padding: 1px 5px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  color: var(--sc-ai-text-muted);
  background: var(--sc-ai-soft);
  border-radius: 5px;
}

.sc-ai-approval-risk {
  padding: 1px 6px;
  font-size: 11px;
  font-weight: 600;
  color: color-mix(in srgb, var(--sc-ai-warning) 68%, var(--sc-ai-text));
  background: var(--sc-ai-warning-soft);
  border-radius: 999px;
}

.sc-ai-approval-risk.is-low {
  color: var(--sc-ai-success-ink);
  background: var(--sc-ai-success-soft);
}

.sc-ai-approval-risk.is-high {
  color: var(--sc-ai-danger-ink);
  background: var(--sc-ai-danger-soft);
}

.sc-ai-approval-status {
  flex: 0 0 auto;
  padding: 2px 8px;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--sc-ai-text-2);
  white-space: nowrap;
  background: var(--sc-ai-soft);
  border-radius: 999px;
}

.sc-ai-approval.is-pending .sc-ai-approval-status,
.sc-ai-approval.is-executing .sc-ai-approval-status {
  color: color-mix(in srgb, var(--sc-ai-warning) 68%, var(--sc-ai-text));
  background: var(--sc-ai-warning-soft);
}

.sc-ai-approval.is-approved .sc-ai-approval-status {
  color: var(--sc-ai-text);
  background: var(--sc-ai-primary-soft);
}

.sc-ai-approval.is-executed .sc-ai-approval-status {
  color: var(--sc-ai-success-ink);
  background: var(--sc-ai-success-soft);
}

.sc-ai-approval.is-failed .sc-ai-approval-status,
.sc-ai-approval.is-rejected .sc-ai-approval-status {
  color: var(--sc-ai-danger-ink);
  background: var(--sc-ai-danger-soft);
}

.sc-ai-approval-summary {
  margin: 8px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--sc-ai-text);
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.sc-ai-approval-hint {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--sc-ai-text-2);
}

.sc-ai-approval-details {
  margin-top: 8px;
  font-size: 12px;
}

.sc-ai-approval-details > summary {
  font-weight: 500;
  color: var(--sc-ai-text-2);
  cursor: pointer;
  border-radius: 4px;
}

.sc-ai-approval-details > summary:hover {
  color: var(--sc-ai-text);
}

.sc-ai-approval-details > summary:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-approval-args {
  padding: 8px 10px;
  margin: 6px 0 0;
  max-height: 220px;
  overflow: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--sc-ai-text);
  overflow-wrap: anywhere;
  white-space: pre-wrap;
  background: var(--sc-ai-code-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: 8px;
}

.sc-ai-approval-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-top: 8px;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--sc-ai-text-muted);
}

.sc-ai-approval-reason {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.55;
  color: var(--sc-ai-text-2);
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.sc-ai-approval-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}

.sc-ai-approval-btn {
  height: 30px;
  padding: 0 12px;
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--sc-ai-text);
  cursor: pointer;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 8px;
  transition:
    filter 0.14s ease,
    background 0.14s ease;
}

.sc-ai-approval-btn.is-approve {
  color: var(--sc-ai-on-primary);
  background: var(--sc-ai-primary);
  border-color: var(--sc-ai-primary);
}

.sc-ai-approval-btn.is-reject {
  color: var(--sc-ai-danger-ink);
  background: var(--sc-ai-bg);
  border-color: color-mix(
    in srgb,
    var(--sc-ai-danger) 40%,
    var(--sc-ai-border)
  );
}

.sc-ai-approval-btn:hover:not(:disabled) {
  filter: brightness(1.04);
}

.sc-ai-approval-btn:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-approval-btn:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

/* 交互提问卡片 */
.sc-ai-questions {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 8px;
}

.sc-ai-question {
  padding: 12px 14px;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 12px;
}

.sc-ai-question.is-pending {
  background: color-mix(in srgb, var(--sc-ai-primary) 5%, var(--sc-ai-bg));
  border-color: color-mix(
    in srgb,
    var(--sc-ai-primary) 45%,
    var(--sc-ai-border)
  );
}

.sc-ai-question.is-answered {
  border-color: color-mix(
    in srgb,
    var(--sc-ai-success) 35%,
    var(--sc-ai-border)
  );
}

.sc-ai-question.is-skipped,
.sc-ai-question.is-expired,
.sc-ai-question.is-cancelled {
  background: var(--sc-ai-soft);
}

.sc-ai-question-head {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 8px;
  align-items: flex-start;
}

.sc-ai-question-mark {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  font-size: 13px;
  font-weight: 800;
  color: var(--sc-ai-primary);
  background: var(--sc-ai-primary-soft);
  border-radius: 50%;
}

.sc-ai-question-heading {
  flex: 1 1 140px;
  min-width: 0;
}

.sc-ai-question-title {
  font-size: 13px;
  font-weight: 600;
  line-height: 1.45;
  color: var(--sc-ai-text);
  overflow-wrap: anywhere;
}

.sc-ai-question-sub {
  margin-top: 2px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  color: var(--sc-ai-text-muted);
}

.sc-ai-question-status {
  flex: 0 0 auto;
  padding: 2px 8px;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--sc-ai-text-2);
  white-space: nowrap;
  background: var(--sc-ai-soft);
  border-radius: 999px;
}

.sc-ai-question.is-pending .sc-ai-question-status {
  color: var(--sc-ai-primary);
  background: var(--sc-ai-primary-soft);
}

.sc-ai-question.is-answered .sc-ai-question-status {
  color: var(--sc-ai-success-ink);
  background: var(--sc-ai-success-soft);
}

.sc-ai-question-hint {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--sc-ai-text-2);
}

.sc-ai-question-item {
  margin-top: 10px;
}

.sc-ai-question-text {
  font-size: 13px;
  font-weight: 500;
  line-height: 1.6;
  color: var(--sc-ai-text);
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.sc-ai-question-multi {
  display: inline-block;
  padding: 0 5px;
  margin-left: 4px;
  font-size: 11px;
  font-weight: 500;
  color: var(--sc-ai-text-2);
  background: var(--sc-ai-soft);
  border-radius: 5px;
}

.sc-ai-question-options {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 7px;
}

.sc-ai-question-option {
  max-width: 100%;
  min-height: 28px;
  padding: 4px 10px;
  font-family: inherit;
  font-size: 12px;
  line-height: 1.45;
  color: var(--sc-ai-text);
  text-align: left;
  overflow-wrap: anywhere;
  cursor: pointer;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: 8px;
}

.sc-ai-question-option:hover:not(:disabled) {
  background: var(--sc-ai-soft);
}

.sc-ai-question-option.is-selected {
  font-weight: 600;
  background: var(--sc-ai-primary-soft);
  border-color: var(--sc-ai-primary);
}

.sc-ai-question-option:focus-visible,
.sc-ai-question-btn:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-question-option:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.sc-ai-question-input {
  box-sizing: border-box;
  display: block;
  width: 100%;
  min-height: 56px;
  padding: 8px 10px;
  margin-top: 7px;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.55;
  color: var(--sc-ai-text);
  resize: vertical;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 8px;
}

.sc-ai-question-input::placeholder {
  color: var(--sc-ai-text-muted);
}

.sc-ai-question-input:focus {
  border-color: var(--sc-ai-primary);
  outline: 2px solid color-mix(in srgb, var(--sc-ai-primary) 32%, transparent);
  outline-offset: 1px;
}

.sc-ai-question-input:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.sc-ai-question-answer {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
  align-items: baseline;
  padding: 7px 10px;
  margin-top: 6px;
  font-size: 12.5px;
  line-height: 1.55;
  background: var(--sc-ai-soft);
  border-radius: 8px;
}

.sc-ai-question-answer-label {
  flex: 0 0 auto;
  font-size: 11.5px;
  color: var(--sc-ai-text-muted);
}

.sc-ai-question-answer-text {
  color: var(--sc-ai-text);
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.sc-ai-question-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}

.sc-ai-question-btn {
  height: 30px;
  padding: 0 12px;
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--sc-ai-text);
  cursor: pointer;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 8px;
}

.sc-ai-question-btn.is-submit {
  color: var(--sc-ai-on-primary);
  background: var(--sc-ai-primary);
  border-color: var(--sc-ai-primary);
}

.sc-ai-question-btn.is-skip {
  color: var(--sc-ai-text-2);
}

.sc-ai-question-btn:hover:not(:disabled) {
  filter: brightness(1.04);
}

.sc-ai-question-btn:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.sc-ai-question-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-top: 8px;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--sc-ai-text-muted);
}

@media (max-width: 760px) {
  .sc-ai-question {
    padding: 10px;
  }
}

/* 专家选择与身份徽标 */
.sc-ai-toolbar-main .sc-ai-expert-select {
  flex: 1 1 180px;
  max-width: 320px;
}

.sc-ai-empty-logo.is-expert {
  font-size: 24px;
  line-height: 1;
}

.sc-ai-expert-tagline {
  margin: 6px 0 0;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--sc-ai-primary);
  overflow-wrap: anywhere;
}

.sc-ai-expert-prompts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: center;
  width: min(640px, 100%);
  margin-top: 16px;
}

.sc-ai-expert-prompts .sc-ai-expert-prompt {
  flex: 0 1 auto;
  width: auto;
  max-width: 100%;
}

.sc-ai-expert-prompts-hint {
  margin: 8px 0 0;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--sc-ai-text-muted);
}

.sc-ai-expert-badge {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  align-self: flex-start;
  width: fit-content;
  max-width: 100%;
  padding: 2px 9px;
  margin-bottom: 6px;
  font-size: 11.5px;
  line-height: 1.5;
  background: var(--sc-ai-primary-soft);
  border: 1px solid color-mix(in srgb, var(--sc-ai-primary) 24%, var(--sc-ai-border));
  border-radius: 999px;
}

.sc-ai-expert-badge-name {
  font-weight: 600;
  color: var(--sc-ai-text);
  overflow-wrap: anywhere;
}

.sc-ai-expert-badge-meta {
  font-size: 11px;
  color: var(--sc-ai-text-muted);
}

/* generate_document 文档卡片 */
.sc-ai-doc-card {
  display: flex;
  gap: 10px;
  align-items: center;
  padding: 10px 12px;
  margin-top: 10px;
  background: color-mix(in srgb, var(--sc-ai-primary) 5%, var(--sc-ai-bg));
  border: 1px solid color-mix(in srgb, var(--sc-ai-primary) 22%, var(--sc-ai-border));
  border-radius: 12px;
}

.sc-ai-doc-icon {
  display: inline-flex;
  flex: 0 0 40px;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  overflow: hidden;
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--sc-ai-primary);
  background: var(--sc-ai-primary-soft);
  border-radius: 10px;
}

.sc-ai-doc-main {
  flex: 1 1 auto;
  min-width: 0;
}

.sc-ai-doc-title {
  font-size: 13px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--sc-ai-text);
  overflow-wrap: anywhere;
}

.sc-ai-doc-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 8px;
  margin-top: 3px;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--sc-ai-text-muted);
}

.sc-ai-doc-meta span {
  overflow-wrap: anywhere;
}

.sc-ai-doc-note {
  margin-top: 4px;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--sc-ai-text-2);
}

.sc-ai-doc-download {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  min-height: 32px;
  padding: 0 12px;
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--sc-ai-on-primary);
  white-space: nowrap;
  cursor: pointer;
  background: var(--sc-ai-primary);
  border: 1px solid transparent;
  border-radius: 8px;
  transition: filter 0.14s ease;
}

.sc-ai-doc-download:hover:not(:disabled) {
  filter: brightness(1.04);
}

.sc-ai-doc-download:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-doc-download:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

@media (max-width: 760px) {
  .sc-ai-toolbar-main {
    flex-wrap: wrap;
  }

  .sc-ai-approval {
    padding: 10px;
  }
}

@media (max-width: 760px) {
  .sc-ai-side {
    position: absolute;
    inset: 0 auto 0 0;
    z-index: 3;
    display: none;
    flex-basis: auto;
    width: min(300px, 86vw);
    border-right: 1px solid var(--sc-ai-border);
    box-shadow: 12px 0 32px rgb(0 0 0 / 20%);
  }

  .sc-ai-side.is-mobile-open,
  .sc-ai-side.is-collapsed.is-mobile-open {
    display: flex;
  }

  .sc-ai-side-backdrop {
    position: absolute;
    inset: 0;
    z-index: 2;
    display: block;
    background: var(--el-overlay-color-lighter);
  }

  .sc-ai-side-close {
    display: inline-flex;
  }

  .sc-ai-toolbar {
    gap: 8px;
    padding: 8px 12px;
  }

  .sc-ai-toolbar-main {
    flex-basis: 100%;
  }

  .sc-ai-toolbar-actions {
    flex: 1 1 100%;
    justify-content: space-between;
    margin-left: 0;
  }

  .sc-ai-toolbar-main .sc-ai-model-select {
    max-width: none;
  }

  .sc-ai-mode-note,
  .sc-ai-busy-note {
    padding: 7px 12px;
  }

  .sc-ai-messages {
    padding: 16px 14px 12px;
  }

  .sc-ai-msg-wrap {
    max-width: 92%;
  }

  .sc-ai-composer {
    padding: 10px 12px 6px;
  }

  .sc-ai-hint {
    padding: 0 12px 8px;
  }

  .sc-ai-head {
    padding-right: 30px;
  }

  .sc-ai-head-sub {
    display: none;
  }

  .sc-ai-fab {
    right: 14px;
    bottom: 18px;
    height: 44px;
    padding: 0 14px 0 6px;
  }

  .sc-ai-fab-mark {
    width: 30px;
    height: 30px;
  }
}

@media (max-width: 560px) {
  .sc-ai-suggests {
    grid-template-columns: minmax(0, 1fr);
  }

  .sc-ai-expert-prompts {
    flex-direction: column;
    align-items: stretch;
  }

  .sc-ai-expert-prompts .sc-ai-expert-prompt {
    width: 100%;
  }

  .sc-ai-doc-card {
    flex-wrap: wrap;
  }

  .sc-ai-doc-main {
    flex: 1 1 calc(100% - 50px);
  }

  .sc-ai-doc-download {
    width: 100%;
  }
}

/* 工作区文件入口、chips 与文件选择弹窗（沿用主题 token，随深浅主题切换）。 */
.sc-ai-file-modal :where(button, input, [tabindex]:not([tabindex='-1'])):focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-file-modal :where(button:disabled, [aria-disabled='true']) {
  cursor: not-allowed;
}

.sc-ai-workspace-bar {
  display: flex;
  flex: 0 0 auto;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 8px 16px 0;
  background: var(--sc-ai-bg);
}

.sc-ai-workspace-bar-head {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  align-items: center;
  min-width: 0;
}

.sc-ai-workspace-trigger {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  height: 28px;
  padding: 0 9px;
  font: inherit;
  font-size: 12px;
  font-weight: 500;
  line-height: 1;
  color: var(--sc-ai-text-2);
  cursor: pointer;
  background: var(--sc-ai-soft);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 8px;
  transition:
    border-color 0.14s ease,
    color 0.14s ease,
    background 0.14s ease;
}

.sc-ai-workspace-trigger:hover:not(:disabled) {
  color: var(--sc-ai-text);
  border-color: var(--sc-ai-primary);
}

.sc-ai-workspace-trigger:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.sc-ai-workspace-icon {
  flex: 0 0 auto;
}

.sc-ai-workspace-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  font-size: 11px;
  font-weight: 600;
  line-height: 1;
  color: var(--sc-ai-primary);
  background: var(--sc-ai-primary-soft);
  border-radius: 999px;
}

.sc-ai-workspace-disabled {
  padding: 3px 7px;
  font-size: 11.5px;
  line-height: 1.4;
  color: var(--sc-ai-text);
  background: var(--sc-ai-warning-soft);
  border-radius: 6px;
}

.sc-ai-workspace-tip {
  font-size: 11.5px;
  line-height: 1.4;
  color: var(--sc-ai-text-muted);
}

.sc-ai-workspace-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0;
  margin: 0;
  list-style: none;
}

.sc-ai-workspace-chip {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  min-width: 0;
  max-width: 100%;
  padding: 4px 4px 4px 9px;
  background: var(--sc-ai-primary-soft);
  border: 1px solid
    color-mix(in srgb, var(--sc-ai-primary) 24%, var(--sc-ai-border));
  border-radius: 9px;
}

.sc-ai-workspace-chip-text {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.sc-ai-workspace-chip-name {
  max-width: 240px;
  overflow: hidden;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.35;
  color: var(--sc-ai-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sc-ai-workspace-chip-path {
  max-width: 240px;
  overflow: hidden;
  font-size: 10.5px;
  line-height: 1.35;
  color: var(--sc-ai-text-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sc-ai-workspace-chip-remove {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  color: var(--sc-ai-text-muted);
  cursor: pointer;
  background: transparent;
  border: 0;
  border-radius: 6px;
}

.sc-ai-workspace-chip-remove:hover {
  color: var(--sc-ai-danger-ink);
  background: var(--sc-ai-danger-soft);
}

.sc-ai-workspace-chip-remove:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 1px;
}

.sc-ai-file-modal .el-dialog {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  width: min(640px, calc(100vw - 32px)) !important;
  max-width: calc(100vw - 32px) !important;
  max-height: min(760px, calc(100vh - 32px));
  max-height: min(760px, calc(100dvh - 32px));
  margin: 16px auto !important;
  padding: 0;
  overflow: hidden;
  color: var(--sc-ai-text);
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: var(--sc-ai-radius);
  box-shadow: var(--sc-ai-shadow-dialog);
}

.sc-ai-file-modal .el-dialog__header {
  flex: 0 0 auto;
  padding: 16px 20px 12px;
  margin: 0;
  border-bottom: 1px solid var(--sc-ai-border);
}

.sc-ai-file-modal .el-dialog__title {
  font-size: 15px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--sc-ai-text);
}

.sc-ai-file-modal .el-dialog__headerbtn {
  top: 12px;
  right: 12px;
  width: 32px;
  height: 32px;
  background: transparent;
  border-radius: 8px;
  transition: background 0.15s ease;
}

.sc-ai-file-modal .el-dialog__headerbtn:hover {
  background: var(--sc-ai-soft);
}

.sc-ai-file-modal .el-dialog__headerbtn .el-dialog__close {
  font-size: 18px;
  color: var(--sc-ai-text-muted);
}

.sc-ai-file-modal .el-dialog__headerbtn:hover .el-dialog__close {
  color: var(--sc-ai-text);
}

.sc-ai-file-modal .el-dialog__headerbtn:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-file-modal .el-dialog__body {
  flex: 1;
  min-height: 0;
  padding: 14px 20px;
  overflow-y: auto;
  color: var(--sc-ai-text);
}

.sc-ai-file-modal .el-dialog__footer {
  flex: 0 0 auto;
  padding: 12px 20px 14px;
  background: var(--sc-ai-bg);
  border-top: 1px solid var(--sc-ai-border);
}

.sc-ai-workspace-dialog {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
}

.sc-ai-workspace-dialog-desc {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--sc-ai-text-2);
}

.sc-ai-workspace-upload {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  align-items: center;
}

.sc-ai-workspace-file-input {
  display: none;
}

.sc-ai-workspace-upload-btn,
.sc-ai-workspace-btn {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  justify-content: center;
  min-height: 32px;
  padding: 0 12px;
  font: inherit;
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.2;
  color: var(--sc-ai-text);
  cursor: pointer;
  background: var(--sc-ai-soft);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 8px;
  transition:
    border-color 0.14s ease,
    background 0.14s ease;
}

.sc-ai-workspace-upload-btn:hover:not(:disabled),
.sc-ai-workspace-btn:hover:not(:disabled) {
  background: var(--sc-ai-primary-soft);
  border-color: var(--sc-ai-primary);
}

.sc-ai-workspace-upload-btn:disabled,
.sc-ai-workspace-btn:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.sc-ai-workspace-btn.is-primary {
  color: var(--sc-ai-on-primary);
  background: var(--sc-ai-primary);
  border-color: transparent;
}

.sc-ai-workspace-btn.is-primary:hover:not(:disabled) {
  background: var(--sc-ai-primary);
  border-color: transparent;
  filter: brightness(1.04);
}

.sc-ai-workspace-upload-note {
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--sc-ai-text-muted);
}

.sc-ai-workspace-spinner {
  display: inline-block;
  flex: 0 0 auto;
  width: 12px;
  height: 12px;
  border: 2px solid currentColor;
  border-right-color: transparent;
  border-radius: 50%;
  animation: sc-ai-workspace-spin 0.8s linear infinite;
}

@keyframes sc-ai-workspace-spin {
  to {
    transform: rotate(360deg);
  }
}

.sc-ai-workspace-alert,
.sc-ai-workspace-inline-error {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  align-items: center;
  padding: 7px 10px;
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--sc-ai-danger-ink);
  overflow-wrap: anywhere;
  background: var(--sc-ai-danger-soft);
  border: 1px solid
    color-mix(in srgb, var(--sc-ai-danger) 30%, var(--sc-ai-border));
  border-radius: 8px;
}

.sc-ai-workspace-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  line-height: 1.5;
  color: var(--sc-ai-text-2);
}

.sc-ai-workspace-draft-count {
  color: var(--sc-ai-text-muted);
}

.sc-ai-workspace-search {
  box-sizing: border-box;
  width: 100%;
  height: 34px;
  padding: 0 11px;
  font: inherit;
  font-size: 12.5px;
  color: var(--sc-ai-text);
  outline: none;
  background: var(--sc-ai-soft);
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 8px;
  transition:
    border-color 0.14s ease,
    box-shadow 0.14s ease,
    background 0.14s ease;
}

.sc-ai-workspace-search::placeholder {
  color: var(--sc-ai-text-muted);
}

.sc-ai-workspace-search:focus {
  background: var(--sc-ai-bg);
  border-color: var(--sc-ai-primary);
  box-shadow: 0 0 0 3px
    color-mix(in srgb, var(--sc-ai-primary) 16%, transparent);
}

.sc-ai-workspace-list-wrap {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 140px;
}

.sc-ai-workspace-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 0;
  margin: 0;
  list-style: none;
}

.sc-ai-workspace-row {
  display: flex;
  gap: 9px;
  align-items: flex-start;
  padding: 8px 10px;
  cursor: pointer;
  background: var(--sc-ai-bg);
  border: 1px solid var(--sc-ai-border);
  border-radius: 10px;
  transition:
    background 0.14s ease,
    border-color 0.14s ease;
}

.sc-ai-workspace-row:hover {
  background: var(--sc-ai-soft);
}

.sc-ai-workspace-row.is-selected {
  background: var(--sc-ai-primary-soft);
  border-color: color-mix(
    in srgb,
    var(--sc-ai-primary) 38%,
    var(--sc-ai-border)
  );
}

.sc-ai-workspace-check {
  flex: 0 0 auto;
  width: 15px;
  height: 15px;
  margin: 2px 0 0;
  accent-color: var(--sc-ai-primary);
  cursor: pointer;
}

.sc-ai-workspace-row-main {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.sc-ai-workspace-row-path {
  font-size: 13px;
  font-weight: 500;
  line-height: 1.45;
  color: var(--sc-ai-text);
  overflow-wrap: anywhere;
}

.sc-ai-workspace-row-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 6px;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--sc-ai-text-muted);
}

.sc-ai-workspace-state {
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: center;
  justify-content: center;
  min-height: 120px;
  padding: 18px 12px;
  margin: 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--sc-ai-text-muted);
  text-align: center;
}

.sc-ai-workspace-state p {
  margin: 0;
}

.sc-ai-workspace-error {
  color: var(--sc-ai-danger-ink);
  background: var(--sc-ai-danger-soft);
  border: 1px solid
    color-mix(in srgb, var(--sc-ai-danger) 30%, var(--sc-ai-border));
  border-radius: 10px;
}

.sc-ai-workspace-status {
  display: flex;
  gap: 6px;
  align-items: center;
  margin: 0;
  font-size: 11.5px;
  color: var(--sc-ai-text-muted);
}

.sc-ai-workspace-truncated {
  margin: 0;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--sc-ai-text-muted);
}

.sc-ai-workspace-footer {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  align-items: center;
  justify-content: space-between;
}

.sc-ai-workspace-footer-count {
  font-size: 12px;
  color: var(--sc-ai-text-muted);
}

.sc-ai-workspace-footer-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-left: auto;
}

@media (max-width: 760px) {
  .sc-ai-workspace-bar {
    padding: 8px 12px 0;
  }

  .sc-ai-workspace-tip {
    display: none;
  }
}

@media (max-width: 560px) {
  .sc-ai-workspace-chip-name,
  .sc-ai-workspace-chip-path {
    max-width: 160px;
  }

  .sc-ai-file-modal .el-dialog__header {
    padding: 14px 16px 10px;
  }

  .sc-ai-file-modal .el-dialog__body {
    padding: 12px 16px;
  }

  .sc-ai-file-modal .el-dialog__footer {
    padding: 10px 16px;
  }

  .sc-ai-workspace-footer-actions {
    width: 100%;
  }

  .sc-ai-workspace-footer-actions .sc-ai-workspace-btn {
    flex: 1 1 auto;
  }
}


/* 发送前提示词预览：与输入区同高的次级操作，及“尚未发送”的待确认提示。 */
.sc-ai-preview-open {
  flex: 0 0 auto;
  height: 40px;
  padding: 0 12px;
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--sc-ai-text-2);
  white-space: nowrap;
  cursor: pointer;
  background: transparent;
  border: 1px solid var(--sc-ai-border-strong);
  border-radius: 12px;
  transition:
    color 0.14s ease,
    background 0.14s ease,
    border-color 0.14s ease;
}

.sc-ai-preview-open:hover:not(:disabled) {
  color: var(--sc-ai-text);
  background: var(--sc-ai-soft);
  border-color: var(--sc-ai-primary);
}

.sc-ai-preview-open:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
}

.sc-ai-preview-open:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.sc-ai-preview-pending {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 2px 4px;
  align-items: center;
  font-weight: 500;
  color: var(--sc-ai-primary);
}

.sc-ai-preview-link {
  padding: 0;
  font: inherit;
  color: var(--sc-ai-primary);
  text-decoration: underline;
  cursor: pointer;
  background: transparent;
  border: 0;
}

.sc-ai-preview-link:focus-visible {
  outline: 2px solid var(--sc-ai-primary);
  outline-offset: 2px;
  border-radius: 3px;
}

.sc-ai-retry {
  font-weight: 500;
  color: var(--sc-ai-primary);
}

.sc-ai-retry:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

@media (prefers-reduced-motion: reduce) {
  .sc-ai-fab,
  .sc-ai-steps-chevron,
  .sc-ai-spinner,
  .sc-ai-workspace-spinner,
  .sc-ai-typing-dots i,
  .sc-ai-fab-busy-dot,
  .sc-ai-head-busy-dot {
    transition: none;
    animation: none;
  }
}

/* 窄屏下 FAB 会话和文件选择弹窗都使用整屏，避免从视口外开始或在屏幕中部截断。 */
@media (max-width: 760px) {
  .sc-ai-assist-modal:not(.sc-ai-assist-modal--page) .el-dialog,
  .sc-ai-file-modal .el-dialog {
    width: 100vw !important;
    max-width: 100vw !important;
    height: 100vh;
    height: 100dvh;
    max-height: 100dvh;
    margin: 0 !important;
    border: 0;
    border-radius: 0;
  }
}
</style>
