<script lang="ts" setup>
import type { AiCapabilityState, AiExpert } from '#/api/ai';
import type {
  AiAgentTool,
  AiExpertSkillBinding,
  AiExpertSkillConfigRevision,
  AiSkill,
  AiSkillBindingSkill,
  AiSkillPackage,
  AiSkillSummary,
} from '#/api/ai/platform';

import { computed, nextTick, onMounted, ref } from 'vue';

import { useUserStore } from '@vben/stores';

import { ElMessage } from 'element-plus';

import { aiApi } from '#/api/ai';
import { aiPlatformApi } from '#/api/ai/platform';
import { useAiAssistantStore } from '#/store';

import {
  asItems,
  errText,
  fmtTime,
  isSkillEnabled,
  quickPromptsOf,
  skillAdapterKind,
  skillLimitations,
} from './utils';

defineOptions({ name: 'AiAgentExpertsPanel' });

interface ExpertSkillView {
  allowedTools: string[];
  code: string;
  description: string;
  enabled: boolean;
  isDefault: boolean;
  key: string;
  limitations: string[];
  reason: string;
  state: AiCapabilityState;
  stateLabel: string;
  title: string;
}

interface CapabilityTag {
  label: string;
  reason: string;
  state: AiCapabilityState;
}

interface ExpertCardView {
  capTags: CapabilityTag[];
  code: string;
  description: string;
  emoji: string;
  expert: AiExpert;
  id: number;
  index: number;
  name: string;
  prompts: string[];
  reasons: string[];
  skillBinding: AiExpertSkillBinding | null;
  skills: ExpertSkillView[];
  state: AiCapabilityState;
  statusLabel: string;
  statusSummary: string;
  tagline: string;
  tone: number;
  webResearch: WebResearchView | null;
}

interface ToolView {
  code: string;
  description: string;
  requiresSuperuser: boolean;
  title: string;
  write: boolean;
}

interface WebResearchView {
  label: string;
  reason: string;
  state: AiCapabilityState;
}

interface ConfigPreviewSkill {
  id: number;
  title: string;
  sources: string[];
  allowedTools: string[];
}

interface ConfigPreviewView {
  effectiveSkills: ConfigPreviewSkill[];
  allowedTools: string[];
  warnings: string[];
}

const STATE_LABELS: Record<AiCapabilityState, string> = {
  ready: '可用',
  limited: '仅指引',
  unavailable: '暂不可用',
};

function isCapabilityState(value: unknown): value is AiCapabilityState {
  return value === 'ready' || value === 'limited' || value === 'unavailable';
}

const assistantStore = useAiAssistantStore();
const userStore = useUserStore();
const isAdmin = computed(() => {
  const roles = userStore.userInfo?.roles;
  return Array.isArray(roles) && roles.includes('admin');
});
const loading = ref(false);
const error = ref('');
const rows = ref<AiExpert[]>([]);
const total = ref(0);
const query = ref('');
const detailId = ref<null | number>(null);
const tools = ref<AiAgentTool[]>([]);
const toolsLoading = ref(false);
const toolsError = ref('');

const configOpen = ref(false);
const configLoading = ref(false);
const configError = ref('');
const configSaving = ref(false);
const configExpertId = ref<null | number>(null);
const configExpertName = ref('');
const configPlan = ref<AiExpertSkillBinding | null>(null);
const configRevisions = ref<AiExpertSkillConfigRevision[]>([]);
const configSkills = ref<AiSkill[]>([]);
const configPackages = ref<AiSkillPackage[]>([]);
const configSkillIds = ref<number[]>([]);
const configPackageIds = ref<number[]>([]);

let lastTrigger: HTMLElement | null = null;
let skipFocusRestore = false;

function toSkillView(skill: AiSkillSummary, index: number): ExpertSkillView {
  const enabled = isSkillEnabled(skill);
  const adapter = skillAdapterKind(skill);
  let state: AiCapabilityState;
  let reason = '';
  if (isCapabilityState(skill.state)) {
    state = skill.state;
    reason = (skill.stateReason || '').trim();
  } else if (enabled) {
    switch (adapter) {
      case 'guidance': {
        state = 'limited';
        reason = '仅提供方法指引，不执行代码或实时取数。';

        break;
      }
      case 'ready': {
        state = 'ready';

        break;
      }
      case 'unavailable': {
        state = 'unavailable';
        reason = '需要外部运行环境，当前未启用；不会执行代码或实时取数。';

        break;
      }
      default: {
        state = 'unavailable';
        reason = '尚未确认该技能的执行能力。';
      }
    }
  } else {
    state = 'unavailable';
    reason = '该配套技能当前未启用。';
  }

  let stateLabel: string = STATE_LABELS[state];
  if (state === 'unavailable') {
    if (
      /外部运行|外部环境/.test(reason) ||
      (adapter === 'unavailable' && !enabled)
    ) {
      stateLabel = '需外部运行时 · 未启用';
    } else if (!enabled || /未启用|已停用/.test(reason)) {
      stateLabel = '未启用';
    }
  }

  return {
    key: String(skill.id ?? skill.code ?? index),
    code: skill.code || '',
    title: skill.title || skill.code || `技能 #${skill.id ?? '—'}`,
    description: skill.description || '',
    isDefault: skill.isDefault === true,
    enabled,
    state,
    stateLabel,
    reason,
    limitations: skillLimitations(skill),
    allowedTools: Array.isArray(skill.allowedTools)
      ? skill.allowedTools.filter(
          (code): code is string => typeof code === 'string' && !!code,
        )
      : [],
  };
}

/** 旧后端没有 availability 时的保守回退；不会凭空标成可执行。 */
function resolveAvailability(
  expert: AiExpert,
  skills: ExpertSkillView[],
): { reasons: string[]; state: AiCapabilityState } {
  const server = expert.availability;
  if (server && isCapabilityState(server.state)) {
    return {
      state: server.state,
      reasons: Array.isArray(server.reasons)
        ? server.reasons.filter(
            (item): item is string => typeof item === 'string' && !!item.trim(),
          )
        : [],
    };
  }
  if (expert.enabled === false || expert.enabled === 0) {
    return { state: 'unavailable', reasons: ['该专家当前未启用。'] };
  }
  if (skills.some((skill) => skill.state === 'ready')) {
    return {
      state: 'ready',
      reasons: ['后端未提供实时权限核验，这里仅按技能配置档位显示。'],
    };
  }
  if (skills.some((skill) => skill.state === 'limited')) {
    return {
      state: 'limited',
      reasons: ['当前仅能提供方法或文字指引；后端未提供实时权限核验。'],
    };
  }
  return {
    state: 'unavailable',
    reasons: ['该专家暂无已启用的配套技能，请到 AI 管理检查配置。'],
  };
}

function statusSummaryOf(state: AiCapabilityState): string {
  if (state === 'ready') return '至少一项配套能力当前可用，可以开始专家对话。';
  if (state === 'limited')
    return '当前仅能提供文字或方法指引，不会执行代码或实时取数。';
  return '当前无法开始该专家的对话，请先处理下面的原因。';
}

/** 联网检索真实状态：只按服务端 webResearch 展示，旧后端缺失时不显示。 */
function toWebResearchView(expert: AiExpert): WebResearchView | null {
  const raw = expert.webResearch;
  if (!raw || !isCapabilityState(raw.state)) return null;
  let label: string;
  if (raw.state === 'ready') {
    label = '联网检索可用';
  } else if (raw.state === 'limited') {
    label = '仅网页抓取';
  } else if (!raw.enabled) {
    label = '未启用';
  } else if (!raw.availableToUser) {
    label = '当前账号无权限';
  } else {
    // 总开关已启用、账号有权限，但没有可用的搜索服务或仍不可用。
    label = '需配置';
  }
  return {
    label,
    state: raw.state,
    reason: typeof raw.reason === 'string' ? raw.reason.trim() : '',
  };
}

function toCard(expert: AiExpert, index: number): ExpertCardView {
  const rawSkills = Array.isArray(expert.skills) ? expert.skills : [];
  const skills = rawSkills.map((skill, i) => toSkillView(skill, i));
  const availability = resolveAvailability(expert, skills);
  const skillBinding = expert.skillBinding ?? null;

  const serverCaps = Array.isArray(expert.capabilities)
    ? expert.capabilities
    : [];
  const capTags: CapabilityTag[] = [];
  if (skillBinding?.configured) {
    for (const cap of skillBinding.effectiveSkills ?? []) {
      if (!isCapabilityState(cap.state) || cap.state === 'unavailable') {
        continue;
      }
      capTags.push({
        label: cap.title || cap.code || `技能 #${cap.id}`,
        state: cap.state,
        reason: cap.stateReason || cap.reason || '',
      });
      if (capTags.length >= 4) break;
    }
  } else if (serverCaps.length > 0) {
    const seen = new Set<string>();
    for (const cap of serverCaps) {
      if (!isCapabilityState(cap.state) || cap.state === 'unavailable') {
        continue;
      }
      const key = cap.skillCode || cap.label;
      if (!key || seen.has(key)) continue;
      seen.add(key);
      capTags.push({
        label: cap.label,
        state: cap.state,
        reason: cap.reason || '',
      });
      if (capTags.length >= 4) break;
    }
  } else {
    // 旧后端：只能从技能适配元数据推导可展示的能力标签。
    for (const skill of skills) {
      if (skill.state === 'unavailable') continue;
      capTags.push({
        label: skill.title,
        state: skill.state,
        reason: skill.reason,
      });
      if (capTags.length >= 4) break;
    }
  }

  return {
    expert,
    index,
    id: expert.id,
    name: expert.name || expert.code || '未命名专家',
    emoji: expert.emoji || '🤖',
    code: expert.code || '',
    tagline: (expert.tagline || '').trim(),
    description: (expert.description || '').trim(),
    state: availability.state,
    statusLabel: STATE_LABELS[availability.state],
    statusSummary: statusSummaryOf(availability.state),
    reasons: availability.reasons,
    skillBinding,
    skills,
    capTags,
    prompts: quickPromptsOf(expert.quickPrompts),
    tone: index % 3,
    webResearch: toWebResearchView(expert),
  };
}

const cards = computed<ExpertCardView[]>(() =>
  rows.value.map((expert, index) => toCard(expert, index)),
);

const filtered = computed<ExpertCardView[]>(() => {
  const needle = query.value.trim().toLowerCase();
  if (!needle) return cards.value;
  return cards.value.filter((card) => {
    const haystack = [
      card.name,
      card.code,
      card.tagline,
      card.description,
      ...card.capTags.map((cap) => cap.label),
      ...card.prompts,
    ]
      .join(' ')
      .toLowerCase();
    return haystack.includes(needle);
  });
});

const detail = computed<ExpertCardView | null>(
  () => cards.value.find((card) => card.id === detailId.value) ?? null,
);

const drawerOpen = computed<boolean>({
  get: () => detail.value !== null,
  set: (value) => {
    if (!value) detailId.value = null;
  },
});

const defaultSkillName = computed(() => {
  const expert = detail.value?.expert;
  if (!expert) return '未指定';
  const binding = expert.skillBinding;
  if (binding?.configured) {
    const bound = binding.boundSkills?.length ?? 0;
    const packages = binding.boundPackages?.length ?? 0;
    const effective =
      binding.effectiveSkillCount ?? binding.effectiveSkills?.length ?? 0;
    return `直绑 ${bound} 项 · ${packages} 个技能包 · 生效 ${effective} 项`;
  }
  if (binding) return '未绑定（按账号授权工具）';
  if (expert.defaultSkillId !== null && expert.defaultSkillId !== undefined) {
    const matched = expert.skills?.find(
      (skill) => skill.id === expert.defaultSkillId,
    );
    if (matched?.title) return matched.title;
  }
  const flagged = expert.skills?.find((skill) => skill.isDefault);
  if (flagged?.title) return flagged.title;
  if (expert.defaultSkillCode) return String(expert.defaultSkillCode);
  return '未指定';
});

const runtimeSummary = computed(() => {
  const runtime = detail.value?.expert.runtime;
  if (!runtime) {
    return {
      known: false,
      label: '未提供',
      engine: '',
      version: '',
      ready: false,
    };
  }
  return {
    known: true,
    label:
      runtime.engine === 'legacy'
        ? '旧版专家循环'
        : runtime.engine || '未知内核',
    engine: runtime.engine || '',
    version: runtime.version || '',
    ready: runtime.ready === true,
  };
});

const detailLimitations = computed<string[]>(() => {
  const seen = new Set<string>();
  const list: string[] = [];
  const binding = detail.value?.skillBinding;
  if (binding?.configured) {
    for (const skill of binding.effectiveSkills ?? []) {
      for (const item of skillLimitations(skill)) {
        if (item && !seen.has(item)) {
          seen.add(item);
          list.push(item);
        }
      }
    }
    return list;
  }
  for (const skill of detail.value?.skills ?? []) {
    for (const item of skill.limitations) {
      if (item && !seen.has(item)) {
        seen.add(item);
        list.push(item);
      }
    }
  }
  return list;
});

const toolMap = computed(() => {
  const map = new Map<string, AiAgentTool>();
  for (const tool of tools.value) {
    if (tool?.name) map.set(tool.name, tool);
  }
  return map;
});

const detailTools = computed<ToolView[]>(() => {
  const seen = new Set<string>();
  const list: ToolView[] = [];
  const binding = detail.value?.skillBinding;
  if (binding?.configured) {
    for (const code of binding.allowedTools ?? []) {
      if (seen.has(code)) continue;
      seen.add(code);
      const meta = toolMap.value.get(code);
      list.push({
        code,
        title: meta?.title || code,
        description: meta?.description || '',
        write: meta?.write === true,
        requiresSuperuser: meta?.requiresSuperuser === true,
      });
    }
    return list;
  }
  for (const skill of detail.value?.skills ?? []) {
    for (const code of skill.allowedTools) {
      if (seen.has(code)) continue;
      seen.add(code);
      const meta = toolMap.value.get(code);
      list.push({
        code,
        title: meta?.title || code,
        description: meta?.description || '',
        write: meta?.write === true,
        requiresSuperuser: meta?.requiresSuperuser === true,
      });
    }
  }
  return list;
});

const sourceHashes = computed<string[]>(() => {
  const hashes = detail.value?.expert.sourceHashes;
  if (!Array.isArray(hashes)) return [];
  return hashes.filter(
    (item): item is string => typeof item === 'string' && !!item,
  );
});

async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    const res = await aiApi.listExperts();
    const items = Array.isArray(res?.items) ? res.items : [];
    rows.value = items;
    total.value = typeof res?.total === 'number' ? res.total : items.length;
    if (
      detailId.value !== null &&
      !items.some((expert) => expert.id === detailId.value)
    ) {
      detailId.value = null;
    }
  } catch (error_: unknown) {
    error.value = errText(error_, '加载专家列表失败');
    rows.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

async function loadTools() {
  if (toolsLoading.value) return;
  toolsLoading.value = true;
  toolsError.value = '';
  try {
    const res = await aiPlatformApi.getAgentTools();
    tools.value = Array.isArray(res) ? res : [];
  } catch (error_: unknown) {
    tools.value = [];
    toolsError.value = errText(error_, '工具说明暂时无法读取');
  } finally {
    toolsLoading.value = false;
  }
}

function localConfigReason(skill: AiSkill | AiSkillBindingSkill): string {
  if ('usable' in skill && skill.usable === false) {
    return String(skill.reason || '当前账号无权使用该技能').trim();
  }
  if (!isSkillEnabled(skill)) return '技能已停用';
  if (skillAdapterKind(skill) === 'unavailable') {
    return '依赖的外部运行时尚未接入';
  }
  return '';
}

const configPreview = computed<ConfigPreviewView>(() => {
  const map = new Map<number, ConfigPreviewSkill>();
  const warnings: string[] = [];
  const addWarning = (text: string) => {
    if (text && !warnings.includes(text)) warnings.push(text);
  };
  const addSkill = (
    skill: AiSkill | AiSkillBindingSkill,
    source: string,
  ) => {
    const existing = map.get(skill.id);
    if (existing) {
      if (!existing.sources.includes(source)) existing.sources.push(source);
      return;
    }
    map.set(skill.id, {
      id: skill.id,
      title: skill.title || skill.code || `技能 #${skill.id}`,
      sources: [source],
      allowedTools: Array.isArray(skill.allowedTools)
        ? [...skill.allowedTools]
        : [],
    });
  };
  const skillsById = new Map(
    configSkills.value.map((skill) => [skill.id, skill]),
  );
  const packagesById = new Map(
    configPackages.value.map((pkg) => [pkg.id, pkg]),
  );
  for (const id of configSkillIds.value) {
    const skill = skillsById.get(id);
    if (!skill) {
      addWarning('有一个已选技能当前不可用，已忽略。');
      continue;
    }
    const reason = localConfigReason(skill);
    if (reason) {
      addWarning(
        `技能「${skill.title || skill.code || id}」已忽略：${reason}`,
      );
      continue;
    }
    addSkill(skill, '专家直绑');
  }
  for (const id of configPackageIds.value) {
    const pkg = packagesById.get(id);
    if (!pkg) {
      addWarning('有一个已选技能包当前不可用，已忽略。');
      continue;
    }
    if (pkg.enabled === false) {
      addWarning(`技能包「${pkg.name}」已停用，已忽略。`);
      continue;
    }
    const members = Array.isArray(pkg.skills) ? pkg.skills : [];
    let added = 0;
    for (const member of members) {
      const reason = localConfigReason(member);
      if (reason) {
        addWarning(
          `技能「${member.title || member.code || member.id}」已忽略：${reason}`,
        );
        continue;
      }
      addSkill(member, `技能包「${pkg.name}」`);
      added += 1;
    }
    if (added === 0) {
      addWarning(`技能包「${pkg.name}」没有可用技能，已忽略。`);
    }
  }
  const effectiveSkills = [...map.values()];
  const allowedSet = new Set<string>();
  for (const skill of effectiveSkills) {
    for (const tool of skill.allowedTools) allowedSet.add(tool);
  }
  const allowedTools = [...allowedSet];
  if (effectiveSkills.length === 0) {
    addWarning(
      '此专家当前没有可用技能；保存后该专家将不可用，不会退回全部工具。',
    );
  } else if (allowedTools.length === 0) {
    addWarning('生效技能没有声明可用工具，本轮将不携带工具。');
  }
  return { effectiveSkills, allowedTools, warnings };
});

function syncConfigSelection() {
  configSkillIds.value = (configPlan.value?.boundSkills ?? []).map(
    (skill) => skill.id,
  );
  configPackageIds.value = (configPlan.value?.boundPackages ?? []).map(
    (pkg) => pkg.id,
  );
}

async function loadSkillConfig(expertId: number) {
  configLoading.value = true;
  configError.value = '';
  try {
    const [bindingRes, skillsRes, packagesRes] = await Promise.all([
      aiPlatformApi.getExpertSkills(expertId),
      aiPlatformApi.listSkills({ includeDisabled: 1 }),
      aiPlatformApi.listSkillPackages({ includeDisabled: 1 }),
    ]);
    configPlan.value = bindingRes.skillBinding ?? null;
    configRevisions.value = Array.isArray(bindingRes.revisions)
      ? bindingRes.revisions
      : [];
    configSkills.value = asItems(skillsRes);
    configPackages.value = asItems(packagesRes);
    syncConfigSelection();
  } catch (error_: unknown) {
    configError.value = errText(error_, '加载专家技能配置失败');
  } finally {
    configLoading.value = false;
  }
}

async function reloadSkillConfig() {
  if (configExpertId.value !== null) {
    await loadSkillConfig(configExpertId.value);
  }
}

async function openSkillConfig(card: ExpertCardView) {
  configExpertId.value = card.id;
  configExpertName.value = card.name;
  configPlan.value = null;
  configRevisions.value = [];
  configSkills.value = [];
  configPackages.value = [];
  configSkillIds.value = [];
  configPackageIds.value = [];
  configError.value = '';
  configOpen.value = true;
  await loadSkillConfig(card.id);
}

async function saveSkillConfig() {
  if (configExpertId.value === null || configSaving.value) return;
  configSaving.value = true;
  try {
    const res = await aiPlatformApi.saveExpertSkills(configExpertId.value, {
      skillIds: [...configSkillIds.value],
      packageIds: [...configPackageIds.value],
    });
    configPlan.value = res.skillBinding ?? null;
    configRevisions.value = Array.isArray(res.revisions)
      ? res.revisions
      : [];
    syncConfigSelection();
    await load();
    ElMessage.success('专家技能配置已保存');
  } catch (error_: unknown) {
    ElMessage.error(errText(error_, '保存专家技能配置失败'));
  } finally {
    configSaving.value = false;
  }
}

function canStart(card: ExpertCardView): boolean {
  return card.state !== 'unavailable';
}

function startTitle(card: ExpertCardView): string | undefined {
  if (!canStart(card)) return card.reasons[0] || '当前暂不可用，不能开始对话。';
  if (assistantStore.generating) {
    return 'AI 助手正在生成回复；点击后会提示，并保留当前专家与对话。';
  }
  return undefined;
}

function startChat(card: ExpertCardView, prompt?: string) {
  if (!canStart(card)) {
    ElMessage.warning(card.reasons[0] || '该专家当前不可用，未能开始对话。');
    return;
  }
  const result = assistantStore.startExpertChat(card.id, prompt);
  if (result === 'busy') {
    ElMessage.warning(
      'AI 助手正在生成回复，已保留当前专家与对话；请先停止生成，再开始专家对话。',
    );
    return;
  }
  if (result === 'invalid') {
    ElMessage.error('专家标识无效，无法开始对话。');
    return;
  }
  if (detailId.value === card.id) {
    skipFocusRestore = true;
    detailId.value = null;
  }
}

function openDetail(card: ExpertCardView) {
  lastTrigger =
    document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null;
  skipFocusRestore = false;
  detailId.value = card.id;
}

function onDrawerClosed() {
  if (skipFocusRestore) {
    skipFocusRestore = false;
    lastTrigger = null;
    return;
  }
  const target = lastTrigger;
  lastTrigger = null;
  if (target && document.contains(target)) {
    void nextTick(() => target.focus());
  }
}

onMounted(() => {
  void load();
  void loadTools();
});
</script>

<template>
  <section class="aiexpert-panel" aria-labelledby="aiexpert-heading">
    <header class="aiexpert-head">
      <div class="aiexpert-head__copy">
        <h2 id="aiexpert-heading">专家</h2>
        <p>按任务定位和真实能力状态，选择一位专家开始有边界的对话。</p>
      </div>
      <label class="aiexpert-search">
        <svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true">
          <path
            d="M8.7 3.2a5.5 5.5 0 1 0 3.45 9.79l3.28 3.28a.8.8 0 0 0 1.13-1.13l-3.28-3.28A5.5 5.5 0 0 0 8.7 3.2Zm0 1.6a3.9 3.9 0 1 1 0 7.8 3.9 3.9 0 0 1 0-7.8Z"
            fill="currentColor"
          />
        </svg>
        <span class="aiexpert-sr">搜索专家</span>
        <input
          v-model="query"
          class="aiexpert-search__input"
          type="search"
          autocomplete="off"
          placeholder="搜索专家名称或能力"
        />
      </label>
    </header>

    <div class="aiexpert-subbar">
      <p class="aiexpert-count" role="status" aria-live="polite">
        <template v-if="query.trim()">
          匹配 {{ filtered.length }} / {{ cards.length }} 位专家
        </template>
        <template v-else>共 {{ total }} 位专家</template>
        <span v-if="assistantStore.generating" class="aiexpert-busy">
          · AI 助手正在生成回复
        </span>
      </p>
      <button
        type="button"
        class="aiexpert-ghost-btn"
        :disabled="loading"
        @click="load"
      >
        {{ loading ? '刷新中…' : '刷新' }}
      </button>
    </div>

    <div
      v-if="loading && cards.length === 0"
      class="aiexpert-skeletons"
      role="status"
      aria-live="polite"
    >
      <span class="aiexpert-sr">正在加载专家列表…</span>
      <div v-for="n in 3" :key="n" class="aiexpert-skeleton" aria-hidden="true">
        <div class="aiexpert-skeleton__row">
          <span
            class="aiexpert-skeleton__line aiexpert-skeleton__line--icon"
          ></span>
          <span
            class="aiexpert-skeleton__line aiexpert-skeleton__line--title"
          ></span>
        </div>
        <span class="aiexpert-skeleton__line"></span>
        <span
          class="aiexpert-skeleton__line aiexpert-skeleton__line--short"
        ></span>
        <div class="aiexpert-skeleton__row">
          <span
            class="aiexpert-skeleton__line aiexpert-skeleton__line--chip"
          ></span>
          <span
            class="aiexpert-skeleton__line aiexpert-skeleton__line--chip"
          ></span>
        </div>
      </div>
    </div>

    <div v-else-if="error" class="aiexpert-state" role="alert">
      <div class="aiexpert-state__mark" aria-hidden="true">!</div>
      <h3>专家列表加载失败</h3>
      <p>{{ error }}</p>
      <button type="button" class="aiexpert-primary" @click="load">
        重新加载
      </button>
    </div>

    <div v-else-if="cards.length === 0" class="aiexpert-state" role="status">
      <div class="aiexpert-state__mark" aria-hidden="true">∅</div>
      <h3>还没有可展示的专家</h3>
      <p>管理员启用专家后，会出现在这里。</p>
      <button type="button" class="aiexpert-ghost-btn" @click="load">
        刷新列表
      </button>
    </div>

    <div v-else-if="filtered.length === 0" class="aiexpert-state" role="status">
      <div class="aiexpert-state__mark" aria-hidden="true">⌕</div>
      <h3>没有匹配这位专家的结果</h3>
      <p>试试更短的名称、领域或能力关键词。</p>
      <button type="button" class="aiexpert-ghost-btn" @click="query = ''">
        清空搜索
      </button>
    </div>

    <ul
      v-else
      class="aiexpert-grid"
      aria-label="专家列表"
      :aria-busy="loading ? 'true' : undefined"
    >
      <li v-for="card in filtered" :key="card.id" class="aiexpert-grid__item">
        <article
          class="aiexpert-card"
          :class="`aiexpert-tone-${card.tone}`"
          :aria-labelledby="`aiexpert-name-${card.id}`"
        >
          <div class="aiexpert-card__top">
            <span class="aiexpert-icon" aria-hidden="true">{{
              card.emoji
            }}</span>
            <h3 :id="`aiexpert-name-${card.id}`" class="aiexpert-card__name">
              {{ card.name }}
            </h3>
            <span
              class="aiexpert-status"
              :class="`is-${card.state}`"
              :title="card.reasons[0] || undefined"
            >
              <span class="aiexpert-status__dot" aria-hidden="true"></span>
              <span>{{ card.statusLabel }}</span>
            </span>
          </div>

          <p v-if="card.tagline" class="aiexpert-card__tagline">
            {{ card.tagline }}
          </p>
          <p v-if="card.description" class="aiexpert-card__desc">
            {{ card.description }}
          </p>

          <ul
            v-if="card.capTags.length > 0"
            class="aiexpert-card__caps"
            aria-label="能力标签"
          >
            <li
              v-for="(cap, ci) in card.capTags"
              :key="ci"
              class="aiexpert-cap"
              :title="cap.reason || undefined"
            >
              <span
                class="aiexpert-cap__dot"
                :class="`is-${cap.state}`"
                aria-hidden="true"
              ></span>
              {{ cap.label }}
            </li>
          </ul>
          <p v-else class="aiexpert-card__nocaps">当前没有已启用的能力</p>

          <p
            v-if="card.webResearch"
            class="aiexpert-web"
            :class="`is-${card.webResearch.state}`"
            :title="card.webResearch.reason || undefined"
          >
            <span class="aiexpert-web__dot" aria-hidden="true"></span>
            <span class="aiexpert-web__label">联网检索</span>
            <span class="aiexpert-web__value">{{ card.webResearch.label }}</span>
          </p>

          <p
            v-if="card.skillBinding"
            class="aiexpert-binding-summary"
            :title="card.skillBinding.warnings?.join('；') || undefined"
          >
            <span>技能 <b>{{ card.skillBinding.boundSkills?.length ?? 0 }}</b></span>
            <span>技能包 <b>{{ card.skillBinding.boundPackages?.length ?? 0 }}</b></span>
            <span>生效 <b>{{ card.skillBinding.effectiveSkillCount ?? card.skillBinding.effectiveSkills?.length ?? 0 }}</b></span>
            <span v-if="(card.skillBinding.warnings?.length ?? 0) > 0" class="is-warning">
              {{ card.skillBinding.warnings?.length }} 条提示
            </span>
          </p>

          <footer class="aiexpert-card__footer">
            <button
              type="button"
              class="aiexpert-link"
              aria-haspopup="dialog"
              :aria-label="`查看 ${card.name} 的完整能力`"
              :aria-expanded="detailId === card.id ? 'true' : 'false'"
              @click="openDetail(card)"
            >
              查看能力<span aria-hidden="true"> →</span>
            </button>
            <button
              type="button"
              class="aiexpert-primary"
              :disabled="!canStart(card)"
              :title="startTitle(card)"
              :aria-label="`开始与 ${card.name} 对话`"
              @click="startChat(card)"
            >
              开始对话
            </button>
          </footer>
        </article>
      </li>
    </ul>

    <el-drawer
      v-model="drawerOpen"
      class="aiexpert-drawer"
      modal-class="aia-drawer-overlay aiexpert-drawer-overlay"
      size="620px"
      :title="detail ? `${detail.name} · 专家详情` : '专家详情'"
      :close-on-press-escape="true"
      @closed="onDrawerClosed"
    >
      <div v-if="detail" class="aiexpert-detail">
        <header
          class="aiexpert-detail__hero"
          :class="`aiexpert-tone-${detail.tone}`"
        >
          <span class="aiexpert-icon aiexpert-icon--lg" aria-hidden="true">{{
            detail.emoji
          }}</span>
          <div class="aiexpert-detail__identity">
            <h2>{{ detail.name }}</h2>
            <p>{{ detail.tagline || detail.code || '专家详情' }}</p>
          </div>
        </header>

        <div class="aiexpert-detail__body">
          <div
            class="aiexpert-availability"
            :class="`is-${detail.state}`"
            role="status"
          >
            <div class="aiexpert-availability__head">
              <span class="aiexpert-status" :class="`is-${detail.state}`">
                <span class="aiexpert-status__dot" aria-hidden="true"></span>
                <span>{{ detail.statusLabel }}</span>
              </span>
              <span>{{ detail.statusSummary }}</span>
            </div>
            <ul v-if="detail.reasons.length > 0" class="aiexpert-reasons">
              <li v-for="(reason, i) in detail.reasons" :key="i">
                {{ reason }}
              </li>
            </ul>
          </div>

          <section
            class="aiexpert-section"
            aria-labelledby="aiexpert-work-title"
          >
            <h3 id="aiexpert-work-title">工作方式</h3>
            <p class="aiexpert-lead">
              {{
                detail.description ||
                detail.tagline ||
                '还没有填写专家的工作说明。'
              }}
            </p>
            <blockquote v-if="detail.expert.welcome" class="aiexpert-welcome">
              {{ detail.expert.welcome }}
            </blockquote>
            <dl class="aiexpert-facts">
              <div>
                <dt>默认技能</dt>
                <dd>{{ defaultSkillName }}</dd>
              </div>
              <div>
                <dt>当前内核</dt>
                <dd>
                  {{ runtimeSummary.label
                  }}<template v-if="runtimeSummary.version">
                    · {{ runtimeSummary.version }}
                  </template>
                </dd>
              </div>
              <div v-if="detail.webResearch">
                <dt>联网检索</dt>
                <dd>
                  <span
                    class="aiexpert-web aiexpert-web--fact"
                    :class="`is-${detail.webResearch.state}`"
                  >
                    <span class="aiexpert-web__dot" aria-hidden="true"></span>
                    <span class="aiexpert-web__value">
                      {{ detail.webResearch.label }}
                    </span>
                  </span>
                </dd>
              </div>
            </dl>
            <p v-if="detail.expert.runtime" class="aiexpert-runtime-note">
              运行内核状态：{{
                runtimeSummary.ready ? '已就绪' : '未就绪'
              }}。引擎信息来自服务端； legacy 表示仍使用旧版专家循环，不代表
              octop-harness 已接入。
            </p>
            <p v-else class="aiexpert-runtime-note">
              服务端未返回运行内核信息，无法确认当前执行引擎。
            </p>
          </section>

          <section
            class="aiexpert-section"
            aria-labelledby="aiexpert-limits-title"
          >
            <h3 id="aiexpert-limits-title">能力与限制</h3>
            <ul class="aiexpert-limits">
              <li v-if="detail.webResearch">
                {{ detail.webResearch.label
                }}<template v-if="detail.webResearch.reason">
                  ：{{ detail.webResearch.reason }}
                </template>
              </li>
              <li>
                只有“可用”的技能才会执行；标为“仅指引”的技能只给方法，不执行代码或实时取数。
              </li>
              <li>在助手里关闭工具开关后，即使技能可用，也不会调用工具。</li>
              <li v-for="(limit, i) in detailLimitations" :key="i">
                {{ limit }}
              </li>
            </ul>
          </section>

          <section
            v-if="detail.skillBinding"
            class="aiexpert-section"
            aria-labelledby="aiexpert-binding-title"
          >
            <div class="aiexpert-binding-head">
              <div>
                <h3 id="aiexpert-binding-title">专家默认技能</h3>
                <p class="aiexpert-section-note">
                  选择“专家默认”时按这里的绑定生效：先直绑技能，再按顺序加入启用技能包的成员，最后按技能 id 去重。
                </p>
              </div>
              <button
                v-if="isAdmin"
                type="button"
                class="aiexpert-ghost-btn"
                @click="openSkillConfig(detail)"
              >
                配置技能
              </button>
            </div>

            <template v-if="detail.skillBinding.configured">
              <p class="aiexpert-binding-counts">
                <span>直绑 <b>{{ detail.skillBinding.boundSkills?.length ?? 0 }}</b></span>
                <span>技能包 <b>{{ detail.skillBinding.boundPackages?.length ?? 0 }}</b></span>
                <span>生效 <b>{{ detail.skillBinding.effectiveSkillCount ?? detail.skillBinding.effectiveSkills?.length ?? 0 }}</b></span>
                <span v-if="detail.skillBinding.bindingVersion">绑定 v{{ detail.skillBinding.bindingVersion }}</span>
              </p>

              <ul v-if="(detail.skillBinding.effectiveSkills?.length ?? 0) > 0" class="aiexpert-binding-list">
                <li v-for="skill in detail.skillBinding.effectiveSkills" :key="skill.id">
                  <div class="aiexpert-binding-row">
                    <span class="aiexpert-binding-name">{{ skill.title || skill.code || `技能 #${skill.id}` }}</span>
                    <span v-for="source in skill.sources || []" :key="source" class="aiexpert-mini">{{ source }}</span>
                    <span v-if="skill.state" class="aiexpert-status is-small" :class="`is-${skill.state}`">
                      <span class="aiexpert-status__dot" aria-hidden="true"></span>
                      <span>{{ skill.state === 'ready' ? '可执行' : skill.state === 'limited' ? '仅指引' : '不可用' }}</span>
                    </span>
                  </div>
                  <p v-if="skill.stateReason" class="aiexpert-reason">{{ skill.stateReason }}</p>
                </li>
              </ul>
              <p v-else class="aiexpert-reason">当前没有可用技能，专家不可开始对话；不会回退到全部工具。</p>

              <div v-if="(detail.skillBinding.boundPackages?.length ?? 0) > 0" class="aiexpert-binding-sub">
                <h4>绑定的技能包</h4>
                <ul class="aiexpert-binding-packages">
                  <li v-for="pkg in detail.skillBinding.boundPackages" :key="pkg.id">
                    <span class="aiexpert-binding-name">{{ pkg.name || pkg.code }}</span>
                    <span class="aiexpert-mini">{{ pkg.enabled === false ? '已停用' : '已启用' }}</span>
                    <span v-if="pkg.skills?.length" class="aiexpert-binding-pkg-members">{{ pkg.skills.map((item) => item.title || item.code).join('、') }}</span>
                  </li>
                </ul>
              </div>

              <div v-if="(detail.skillBinding.ignoredSkills?.length ?? 0) + (detail.skillBinding.ignoredPackages?.length ?? 0) > 0" class="aiexpert-binding-sub">
                <h4>已忽略（不可用）</h4>
                <ul class="aiexpert-binding-ignored">
                  <li v-for="skill in detail.skillBinding.ignoredSkills" :key="`skill-${skill.id}`">
                    {{ skill.title || skill.code }}：{{ skill.reason || '不可用' }}
                  </li>
                  <li v-for="pkg in detail.skillBinding.ignoredPackages" :key="`pkg-${pkg.id}`">
                    {{ pkg.name || pkg.code }}：{{ pkg.reason || '不可用' }}
                  </li>
                </ul>
              </div>

              <ul v-if="(detail.skillBinding.warnings?.length ?? 0) > 0" class="aiexpert-binding-warnings">
                <li v-for="(warning, wi) in detail.skillBinding.warnings" :key="wi">{{ warning }}</li>
              </ul>
            </template>
            <p v-else class="aiexpert-section-note">
              尚未设置显式技能绑定，当前按旧方式使用账号已授权的 Agent 工具。
              <template v-if="isAdmin">管理员可点“配置技能”设置专家默认技能。</template>
            </p>
          </section>

          <section
            v-if="!detail.skillBinding?.configured"
            class="aiexpert-section"
            aria-labelledby="aiexpert-skills-title"
          >
            <h3 id="aiexpert-skills-title">配套技能目录</h3>
            <p class="aiexpert-section-note">
              状态按当前账号、模型服务商与执行环境实时计算。
            </p>
            <ul v-if="detail.skills.length > 0" class="aiexpert-skills">
              <li v-for="skill in detail.skills" :key="skill.key">
                <div class="aiexpert-skills__top">
                  <span class="aiexpert-skills__title">{{ skill.title }}</span>
                  <span v-if="skill.isDefault" class="aiexpert-mini">默认</span>
                  <span
                    class="aiexpert-status is-small"
                    :class="`is-${skill.state}`"
                  >
                    <span
                      class="aiexpert-status__dot"
                      aria-hidden="true"
                    ></span>
                    <span>{{ skill.stateLabel }}</span>
                  </span>
                </div>
                <p v-if="skill.description" class="aiexpert-skills__desc">
                  {{ skill.description }}
                </p>
                <p v-if="skill.reason" class="aiexpert-reason">
                  {{ skill.reason }}
                </p>
              </li>
            </ul>
            <p v-else class="aiexpert-section-note">该专家没有配套技能记录。</p>
          </section>

          <section
            class="aiexpert-section"
            aria-labelledby="aiexpert-tools-title"
          >
            <h3 id="aiexpert-tools-title">可用工具与权限</h3>
            <p class="aiexpert-section-note">
              这里列出当前专家默认技能声明的工具范围。只有在技能为“可用”、账号有权限且助手工具开关开启时才会调用；
              “仅指引”不会调用工具。
            </p>
            <p v-if="toolsError" class="aiexpert-tools-error">
              工具说明暂时无法读取，以下只显示技能声明的工具标识。
            </p>
            <ul v-if="detailTools.length > 0" class="aiexpert-tools">
              <li v-for="tool in detailTools" :key="tool.code">
                <div class="aiexpert-tools__top">
                  <strong>{{ tool.title }}</strong>
                  <code>{{ tool.code }}</code>
                </div>
                <p v-if="tool.description" class="aiexpert-tools__desc">
                  {{ tool.description }}
                </p>
                <div class="aiexpert-tool-badges">
                  <span
                    class="aiexpert-tool-badge"
                    :class="{ 'is-write': tool.write }"
                  >
                    {{ tool.write ? '写操作' : '只读' }}
                  </span>
                  <span
                    v-if="tool.requiresSuperuser"
                    class="aiexpert-tool-badge is-write"
                  >
                    需超级管理员
                  </span>
                </div>
              </li>
            </ul>
            <p v-else-if="toolsLoading" class="aiexpert-section-note">
              正在读取工具说明…
            </p>
            <p v-else class="aiexpert-section-note">
              该专家当前技能绑定未声明工具。
            </p>
          </section>

          <section
            v-if="detail.prompts.length > 0"
            class="aiexpert-section"
            aria-labelledby="aiexpert-prompts-title"
          >
            <h3 id="aiexpert-prompts-title">快捷提示</h3>
            <p class="aiexpert-section-note">
              点击会把提示填入助手输入框，不覆盖已有草稿，也不会自动发送。
            </p>
            <ul class="aiexpert-prompts">
              <li v-for="(prompt, pi) in detail.prompts" :key="pi">
                <button
                  type="button"
                  class="aiexpert-prompt"
                  :disabled="!canStart(detail)"
                  :aria-label="`用这条快捷提示开始：${prompt}`"
                  @click="startChat(detail, prompt)"
                >
                  <span>{{ prompt }}</span>
                  <span aria-hidden="true">↗</span>
                </button>
              </li>
            </ul>
          </section>

          <details class="aiexpert-source">
            <summary>来源与版本</summary>
            <dl class="aiexpert-source__list">
              <div>
                <dt>专家版本</dt>
                <dd>{{ detail.expert.version || '—' }}</dd>
              </div>
              <div>
                <dt>来源</dt>
                <dd>{{ detail.expert.source || '—' }}</dd>
              </div>
              <div>
                <dt>来源版本</dt>
                <dd>{{ detail.expert.sourceVersion || '—' }}</dd>
              </div>
              <div>
                <dt>运行内核</dt>
                <dd>
                  <template v-if="runtimeSummary.known">
                    {{ runtimeSummary.engine || '—'
                    }}<template v-if="runtimeSummary.version">
                      / {{ runtimeSummary.version }}
                    </template>
                    （{{ runtimeSummary.ready ? '已就绪' : '未就绪' }}）
                  </template>
                  <template v-else>后端未提供</template>
                </dd>
              </div>
              <div v-if="detail.expert.code">
                <dt>专家代码</dt>
                <dd>
                  <code>{{ detail.expert.code }}</code>
                </dd>
              </div>
              <div v-if="detail.expert.builtin !== undefined">
                <dt>专家类型</dt>
                <dd>{{ detail.expert.builtin ? '内置专家' : '自定义专家' }}</dd>
              </div>
              <div v-if="detail.expert.sourceHash">
                <dt>内容哈希</dt>
                <dd>
                  <code>{{ detail.expert.sourceHash }}</code>
                </dd>
              </div>
              <div v-if="sourceHashes.length > 0">
                <dt>来源哈希</dt>
                <dd>
                  <code v-for="(hash, hi) in sourceHashes" :key="hi">{{
                    hash
                  }}</code>
                </dd>
              </div>
            </dl>
          </details>
        </div>

        <footer class="aiexpert-detail__footer">
          <button
            type="button"
            class="aiexpert-ghost-btn"
            @click="detailId = null"
          >
            返回专家列表
          </button>
          <button
            type="button"
            class="aiexpert-primary"
            :disabled="!canStart(detail)"
            :title="startTitle(detail)"
            @click="startChat(detail)"
          >
            开始对话
          </button>
        </footer>
      </div>
    </el-drawer>

    <el-dialog
      v-model="configOpen"
      append-to-body
      :close-on-click-modal="false"
      modal-class="aia-dialog-overlay"
      width="min(780px, 96vw)"
      :title="`配置技能 · ${configExpertName || '专家'}`"
    >
      <div class="aiexpert-config">
        <p class="aiexpert-section-note">
          这里配置的是“专家默认”技能绑定，不改动专家人设与系统提示词。保存后影响下一次对话，已有运行快照不会改变。
        </p>
        <p v-if="configPlan && !configPlan.configured" class="aiexpert-config__notice">
          当前尚未显式绑定（旧方式按账号授权工具运行）。若直接保存空选择，该专家会变为不可用，不会退回全部工具。
        </p>

        <div v-if="configLoading" class="aiexpert-config__state">正在读取技能配置…</div>
        <div v-else-if="configError" class="aiexpert-config__error">
          <span>{{ configError }}</span>
          <button type="button" class="aiexpert-ghost-btn" @click="reloadSkillConfig">重试</button>
        </div>
        <template v-else>
          <div class="aiexpert-config__field">
            <label for="aiexpert-config-skills">直绑技能（{{ configSkillIds.length }}）</label>
            <el-select
              id="aiexpert-config-skills"
              v-model="configSkillIds"
              multiple
              filterable
              clearable
              collapse-tags
              collapse-tags-tooltip
              placeholder="选择要直接绑定的技能"
              style="width: 100%"
            >
              <el-option
                v-for="skill in configSkills"
                :key="skill.id"
                :label="(skill.title || skill.code || (`技能 #${skill.id}`)) + (isSkillEnabled(skill) ? '' : '（已停用）')"
                :value="skill.id"
              />
            </el-select>
          </div>
          <div class="aiexpert-config__field">
            <label for="aiexpert-config-packages">技能包（{{ configPackageIds.length }}）</label>
            <el-select
              id="aiexpert-config-packages"
              v-model="configPackageIds"
              multiple
              filterable
              clearable
              collapse-tags
              collapse-tags-tooltip
              placeholder="选择要加入的技能包"
              style="width: 100%"
            >
              <el-option
                v-for="pkg in configPackages"
                :key="pkg.id"
                :label="(pkg.name || pkg.code || (`技能包 #${pkg.id}`)) + (pkg.enabled === false ? '（已停用）' : '')"
                :value="pkg.id"
              />
            </el-select>
          </div>

          <div class="aiexpert-config__preview" aria-live="polite">
            <div class="aiexpert-config__preview-head">
              <strong>按当前选择预估</strong>
              <span class="aiexpert-mini">生效技能 {{ configPreview.effectiveSkills.length }} 项</span>
            </div>
            <p class="aiexpert-section-note">
              保存后会由服务端按当前账号权限和环境重新计算，并把绑定版本写入下一次运行快照。
            </p>

            <ul v-if="configPreview.effectiveSkills.length > 0" class="aiexpert-binding-list">
              <li v-for="skill in configPreview.effectiveSkills" :key="skill.id">
                <div class="aiexpert-binding-row">
                  <span class="aiexpert-binding-name">{{ skill.title }}</span>
                  <span v-for="source in skill.sources" :key="source" class="aiexpert-mini">{{ source }}</span>
                </div>
              </li>
            </ul>
            <p v-else class="aiexpert-reason">当前选择没有可用技能；保存后专家不可用，不会回退全部工具。</p>

            <div class="aiexpert-config__tools">
              <span class="aiexpert-config__tools-label">合并可用工具（{{ configPreview.allowedTools.length }}）</span>
              <div v-if="configPreview.allowedTools.length > 0" class="aiexpert-tool-badges">
                <span v-for="code in configPreview.allowedTools" :key="code" class="aiexpert-tool-badge">
                  {{ toolMap.get(code)?.title || code }}
                </span>
              </div>
              <span v-else class="aiexpert-section-note">无</span>
            </div>

            <ul v-if="configPreview.warnings.length > 0" class="aiexpert-binding-warnings">
              <li v-for="(warning, wi) in configPreview.warnings" :key="wi">{{ warning }}</li>
            </ul>
          </div>

          <p v-if="configPlan?.configured && configPlan.bindingVersion" class="aiexpert-section-note">
            当前已保存绑定：v{{ configPlan.bindingVersion }}
          </p>
          <details v-if="configRevisions.length > 0" class="aiexpert-config__revisions">
            <summary>配置修订记录（{{ configRevisions.length }}）</summary>
            <ul>
              <li v-for="rev in configRevisions" :key="rev.id">
                v{{ rev.version ?? '—' }} · {{ fmtTime(rev.createTime) || '—' }}
                <template v-if="rev.changedBy"> · 操作者 #{{ rev.changedBy }}</template>
              </li>
            </ul>
          </details>
        </template>
      </div>
      <template #footer>
        <div class="aiexpert-config__footer">
          <button type="button" class="aiexpert-ghost-btn" :disabled="configSaving" @click="configOpen = false">取消</button>
          <button
            type="button"
            class="aiexpert-primary"
            :disabled="configLoading || !!configError || configSaving"
            @click="saveSkillConfig"
          >
            {{ configSaving ? '保存中…' : '保存技能配置' }}
          </button>
        </div>
      </template>
    </el-dialog>
  </section>
</template>

<style>
.aiexpert-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
  color: var(--el-text-color-primary);
}

.aiexpert-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 20px;
  min-width: 0;
}

.aiexpert-head__copy {
  min-width: 0;
}

.aiexpert-head h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 650;
  line-height: 1.35;
  letter-spacing: -0.01em;
}

.aiexpert-head__copy p {
  margin: 3px 0 0;
  color: var(--el-text-color-secondary);
  font-size: 12.5px;
  line-height: 1.6;
}

.aiexpert-search {
  display: flex;
  align-items: center;
  gap: 7px;
  flex: 0 1 260px;
  min-width: 0;
  max-width: 100%;
  height: 34px;
  padding: 0 10px;
  border: 1px solid var(--el-border-color);
  border-radius: 9px;
  background: var(--el-fill-color-blank);
  color: var(--el-text-color-placeholder);
  box-sizing: border-box;
  transition:
    border-color 0.18s ease,
    box-shadow 0.18s ease;
}

.aiexpert-search:focus-within {
  border-color: var(--el-color-primary);
  box-shadow: 0 0 0 2px var(--el-color-primary-light-9);
}

.aiexpert-search__input {
  width: 100%;
  min-width: 0;
  padding: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--el-text-color-primary);
  font: inherit;
  font-size: 13px;
  line-height: 1.5;
}

.aiexpert-search__input::placeholder {
  color: var(--el-text-color-placeholder);
}

.aiexpert-subbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 12px;
  min-height: 30px;
}

.aiexpert-count {
  margin: 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.6;
}

.aiexpert-busy {
  color: var(--el-color-warning);
}

.aiexpert-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.aiexpert-grid__item {
  display: flex;
  min-width: 0;
}

.aiexpert-tone-0 {
  --aiexpert-tone: var(--el-color-primary);
  --aiexpert-tone-soft: var(--el-color-primary-light-9);
}

.aiexpert-tone-1 {
  --aiexpert-tone: var(--el-color-success);
  --aiexpert-tone-soft: var(--el-color-success-light-9);
}

.aiexpert-tone-2 {
  --aiexpert-tone: var(--el-color-warning);
  --aiexpert-tone-soft: var(--el-color-warning-light-9);
}

.aiexpert-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  width: 48px;
  height: 48px;
  border-radius: 14px;
  background: var(--aiexpert-tone-soft, var(--el-color-primary-light-9));
  color: var(--aiexpert-tone, var(--el-color-primary));
  font-size: 25px;
  line-height: 1;
  user-select: none;
}

.aiexpert-icon--lg {
  width: 56px;
  height: 56px;
  border-radius: 16px;
  font-size: 29px;
}

.aiexpert-card {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  gap: 10px;
  width: 100%;
  min-width: 0;
  padding: 20px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 16px;
  background: var(--el-bg-color);
  box-sizing: border-box;
  transition:
    border-color 0.18s ease,
    box-shadow 0.18s ease,
    transform 0.18s ease;
}

.aiexpert-card:hover,
.aiexpert-card:focus-within {
  border-color: var(--el-color-primary-light-7);
  box-shadow: var(--aia-shadow-card);
  transform: translateY(-1px);
}

.aiexpert-card__top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
  min-width: 0;
}

.aiexpert-card__name {
  flex: 1 1 96px;
  min-width: 0;
  margin: 0;
  font-size: 16px;
  font-weight: 650;
  line-height: 1.4;
  overflow-wrap: anywhere;
}

.aiexpert-card__tagline {
  display: -webkit-box;
  margin: 2px 0 0;
  overflow: hidden;
  color: var(--el-text-color-primary);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.55;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 1;
  line-clamp: 1;
}

.aiexpert-card__desc {
  display: -webkit-box;
  margin: -3px 0 0;
  overflow: hidden;
  color: var(--el-text-color-secondary);
  font-size: 12.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
}

.aiexpert-card__caps {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
  min-height: 26px;
  margin: 2px 0 0;
  padding: 0;
  list-style: none;
}

.aiexpert-cap {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 100%;
  padding: 2px 8px;
  border: 1px solid var(--el-border-color-extra-light);
  border-radius: 6px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-regular);
  font-size: 11.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
  box-sizing: border-box;
}

.aiexpert-cap__dot,
.aiexpert-status__dot {
  display: inline-block;
  flex: 0 0 auto;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--el-text-color-secondary);
}

.aiexpert-cap__dot.is-ready {
  background: var(--el-color-success);
}

.aiexpert-cap__dot.is-limited {
  background: var(--el-color-warning);
}

.aiexpert-card__nocaps {
  margin: 2px 0 0;
  color: var(--el-text-color-placeholder);
  font-size: 12px;
}

/* 联网检索状态：一行小字号文案，长中文在窄卡片内可换行。 */
.aiexpert-web {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 3px 6px;
  min-width: 0;
  margin: 0;
  color: var(--el-text-color-secondary);
  font-size: 11.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.aiexpert-web__dot {
  display: inline-block;
  flex: 0 0 auto;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--el-text-color-placeholder);
}

.aiexpert-web__label {
  color: var(--el-text-color-secondary);
}

.aiexpert-web__value {
  min-width: 0;
  color: var(--el-text-color-regular);
  font-weight: 600;
  overflow-wrap: anywhere;
}

.aiexpert-web.is-ready .aiexpert-web__dot {
  background: var(--el-color-success);
}

.aiexpert-web.is-ready .aiexpert-web__value {
  color: var(--el-color-success);
}

.aiexpert-web.is-limited .aiexpert-web__dot {
  background: var(--el-color-warning);
}

.aiexpert-web.is-limited .aiexpert-web__value {
  color: var(--el-color-warning);
}

.aiexpert-web--fact {
  display: inline-flex;
  font-size: inherit;
  line-height: 1.65;
}

.aiexpert-status {
  display: inline-flex;
  align-items: center;
  flex: 0 0 auto;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-primary);
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.55;
  white-space: nowrap;
}

.aiexpert-status.is-small {
  padding: 1px 7px;
  font-size: 11px;
}

.aiexpert-status.is-ready {
  background: var(--el-color-success-light-9);
}

.aiexpert-status.is-ready .aiexpert-status__dot {
  background: var(--el-color-success);
}

.aiexpert-status.is-limited {
  background: var(--el-color-warning-light-9);
}

.aiexpert-status.is-limited .aiexpert-status__dot {
  background: var(--el-color-warning);
}

.aiexpert-status.is-unavailable {
  color: var(--el-text-color-secondary);
}

.aiexpert-card__footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: auto;
  padding-top: 12px;
  border-top: 1px solid var(--el-border-color-extra-light);
}

.aiexpert-link,
.aiexpert-primary,
.aiexpert-ghost-btn,
.aiexpert-prompt {
  font-family: inherit;
  font-size: 13px;
  cursor: pointer;
  border-radius: 8px;
  box-sizing: border-box;
}

.aiexpert-link {
  padding: 6px 5px;
  border: 0;
  background: transparent;
  color: var(--el-color-primary);
  font-weight: 550;
  line-height: 1.4;
}

.aiexpert-link:hover {
  text-decoration: underline;
  text-underline-offset: 3px;
}

.aiexpert-primary {
  min-height: 32px;
  padding: 5px 13px;
  border: 1px solid transparent;
  background: var(--el-color-primary);
  color: var(--el-color-white);
  font-weight: 600;
  line-height: 1.4;
  transition:
    background-color 0.18s ease,
    opacity 0.18s ease;
}

.aiexpert-primary:hover:not(:disabled) {
  background: var(--el-color-primary-light-3);
}

.aiexpert-primary:active:not(:disabled) {
  background: var(--el-color-primary-dark-2);
}

.aiexpert-primary:disabled,
.aiexpert-link:disabled,
.aiexpert-ghost-btn:disabled,
.aiexpert-prompt:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.aiexpert-ghost-btn {
  min-height: 30px;
  padding: 4px 11px;
  border: 1px solid var(--el-border-color);
  background: var(--el-fill-color-blank);
  color: var(--el-text-color-regular);
  font-weight: 500;
  line-height: 1.4;
  transition:
    border-color 0.18s ease,
    color 0.18s ease,
    background-color 0.18s ease;
}

.aiexpert-ghost-btn:hover:not(:disabled) {
  border-color: var(--el-color-primary-light-5);
  color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}

.aiexpert-panel :where(button, summary, input):focus-visible,
.aiexpert-drawer :where(button, summary, input):focus-visible,
.aiexpert-drawer-overlay :where(button):focus-visible {
  outline: 2px solid var(--aia-focus-ring, var(--el-color-primary));
  outline-offset: 2px;
}

.aiexpert-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 34px 20px;
  border: 1px dashed var(--el-border-color);
  border-radius: 14px;
  background: var(--el-bg-color);
  text-align: center;
}

.aiexpert-state__mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-secondary);
  font-size: 20px;
  font-weight: 600;
}

.aiexpert-state h3 {
  margin: 3px 0 0;
  font-size: 14.5px;
  font-weight: 600;
}

.aiexpert-state p {
  max-width: 48ch;
  margin: 0 0 6px;
  color: var(--el-text-color-secondary);
  font-size: 12.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.aiexpert-skeletons {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}

.aiexpert-skeleton {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  padding: 20px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 16px;
  background: var(--el-bg-color);
}

.aiexpert-skeleton__row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.aiexpert-skeleton__line {
  display: block;
  width: 100%;
  height: 11px;
  border-radius: 5px;
  background: linear-gradient(
    90deg,
    var(--el-fill-color-light) 25%,
    var(--el-fill-color-lighter) 37%,
    var(--el-fill-color-light) 63%
  );
  background-size: 400% 100%;
  animation: aiexpert-shimmer 1.4s ease infinite;
}

.aiexpert-skeleton__line--icon {
  width: 48px;
  height: 48px;
  border-radius: 14px;
  flex: 0 0 auto;
}

.aiexpert-skeleton__line--title {
  width: 42%;
  height: 16px;
}

.aiexpert-skeleton__line--short {
  width: 68%;
}

.aiexpert-skeleton__line--chip {
  width: 86px;
  height: 22px;
  border-radius: 6px;
}

@keyframes aiexpert-shimmer {
  0% {
    background-position: 100% 50%;
  }
  100% {
    background-position: 0 50%;
  }
}

.aiexpert-sr {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  padding: 0;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

/* Drawer is teleported to body, so these rules stay global and namespaced. */
.aiexpert-drawer {
  background: var(--el-bg-color);
  color: var(--el-text-color-primary);
}

.aiexpert-drawer .el-drawer__header {
  margin-bottom: 0;
  padding: 16px 22px;
  border-bottom: 1px solid var(--el-border-color-lighter);
  color: var(--el-text-color-primary);
  font-size: 14px;
  font-weight: 600;
  line-height: 1.5;
}

.aiexpert-drawer .el-drawer__body {
  padding: 0;
  overflow: auto;
  background: var(--el-bg-color);
  color: var(--el-text-color-primary);
}

.aiexpert-detail {
  display: flex;
  flex-direction: column;
  min-height: 100%;
  box-sizing: border-box;
}

.aiexpert-detail__hero {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
  padding: 20px 22px;
  border-bottom: 1px solid var(--el-border-color-extra-light);
}

.aiexpert-detail__identity {
  min-width: 0;
}

.aiexpert-detail__identity h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 650;
  line-height: 1.35;
  overflow-wrap: anywhere;
}

.aiexpert-detail__identity p {
  margin: 3px 0 0;
  color: var(--el-text-color-secondary);
  font-size: 13px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.aiexpert-detail__body {
  display: flex;
  flex-direction: column;
  gap: 20px;
  padding: 20px 22px 24px;
  min-width: 0;
}

.aiexpert-availability {
  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
  padding: 11px 12px;
  border-radius: 10px;
  background: var(--el-fill-color-light);
  font-size: 12.5px;
  line-height: 1.65;
}

.aiexpert-availability.is-ready {
  background: var(--el-color-success-light-9);
}

.aiexpert-availability.is-limited {
  background: var(--el-color-warning-light-9);
}

.aiexpert-availability__head {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 6px 8px;
  color: var(--el-text-color-regular);
}

.aiexpert-reasons {
  margin: 0;
  padding-left: 18px;
  color: var(--el-text-color-regular);
  overflow-wrap: anywhere;
}

.aiexpert-section {
  min-width: 0;
  padding-top: 18px;
  border-top: 1px solid var(--el-border-color-extra-light);
}

.aiexpert-section h3 {
  margin: 0 0 8px;
  color: var(--el-text-color-primary);
  font-size: 14.5px;
  font-weight: 650;
  line-height: 1.45;
}

.aiexpert-section-note {
  margin: 0 0 8px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.aiexpert-lead {
  margin: 0;
  color: var(--el-text-color-regular);
  font-size: 13.5px;
  line-height: 1.8;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.aiexpert-welcome {
  margin: 10px 0 0;
  padding: 9px 12px;
  border-left: 3px solid var(--el-color-primary-light-5);
  border-radius: 0 8px 8px 0;
  background: var(--el-fill-color-lighter);
  color: var(--el-text-color-regular);
  font-size: 12.5px;
  line-height: 1.75;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.aiexpert-facts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 8px 18px;
  margin: 12px 0 0;
}

.aiexpert-facts dt {
  color: var(--el-text-color-secondary);
  font-size: 11.5px;
  line-height: 1.6;
}

.aiexpert-facts dd {
  margin: 2px 0 0;
  color: var(--el-text-color-primary);
  font-size: 12.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.aiexpert-runtime-note {
  margin: 10px 0 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.aiexpert-limits {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin: 0;
  padding-left: 18px;
  color: var(--el-text-color-regular);
  font-size: 12.5px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.aiexpert-skills,
.aiexpert-tools,
.aiexpert-prompts {
  display: flex;
  flex-direction: column;
  gap: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}

.aiexpert-skills > li,
.aiexpert-tools > li {
  min-width: 0;
  padding: 11px 0;
  border-bottom: 1px solid var(--el-border-color-extra-light);
}

.aiexpert-skills > li:first-child,
.aiexpert-tools > li:first-child {
  padding-top: 4px;
}

.aiexpert-skills > li:last-child,
.aiexpert-tools > li:last-child {
  padding-bottom: 0;
  border-bottom: 0;
}

.aiexpert-skills__top,
.aiexpert-tools__top {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 6px 8px;
  min-width: 0;
}

.aiexpert-skills__title {
  flex: 1 1 150px;
  min-width: 0;
  color: var(--el-text-color-primary);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.aiexpert-mini {
  padding: 1px 6px;
  border: 1px solid var(--el-color-primary-light-7);
  border-radius: 5px;
  color: var(--el-color-primary);
  font-size: 10.5px;
  line-height: 1.6;
  white-space: nowrap;
}

.aiexpert-skills__desc,
.aiexpert-tools__desc {
  margin: 5px 0 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.aiexpert-reason {
  margin: 5px 0 0;
  color: var(--el-text-color-regular);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.aiexpert-tools-error {
  margin: 0 0 6px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.65;
}

.aiexpert-tools__top strong {
  flex: 1 1 150px;
  min-width: 0;
  color: var(--el-text-color-primary);
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.aiexpert-tools__top code,
.aiexpert-source__list code {
  color: var(--el-text-color-secondary);
  font-family: var(--el-font-family-mono, monospace);
  font-size: 11px;
  overflow-wrap: anywhere;
  word-break: break-all;
}

.aiexpert-tool-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 5px;
}

.aiexpert-tool-badge {
  padding: 1px 6px;
  border-radius: 5px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-regular);
  font-size: 10.5px;
  line-height: 1.65;
}

.aiexpert-tool-badge.is-write {
  background: var(--el-color-danger-light-9);
  color: var(--el-color-danger);
}

.aiexpert-prompts {
  gap: 7px;
}

.aiexpert-prompt {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  padding: 8px 11px;
  border: 1px solid var(--el-border-color-lighter);
  background: var(--el-fill-color-lighter);
  color: var(--el-text-color-regular);
  text-align: left;
  font-size: 12.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
  white-space: normal;
  transition:
    border-color 0.18s ease,
    background-color 0.18s ease;
}

.aiexpert-prompt:hover:not(:disabled) {
  border-color: var(--el-color-primary-light-5);
  background: var(--el-color-primary-light-9);
}

.aiexpert-prompt > span:last-child {
  flex: 0 0 auto;
  color: var(--el-color-primary);
}

.aiexpert-source {
  min-width: 0;
  padding-top: 15px;
  border-top: 1px solid var(--el-border-color-extra-light);
}

.aiexpert-source > summary {
  width: fit-content;
  border-radius: 4px;
  color: var(--el-text-color-regular);
  font-size: 13px;
  font-weight: 550;
  line-height: 1.5;
  cursor: pointer;
}

.aiexpert-source > summary:hover {
  color: var(--el-color-primary);
}

.aiexpert-source__list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 12px 0 0;
  padding: 11px 12px;
  border-radius: 9px;
  background: var(--el-fill-color-lighter);
}

.aiexpert-source__list > div {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  gap: 10px;
  min-width: 0;
}

.aiexpert-source__list dt {
  color: var(--el-text-color-secondary);
  font-size: 11.5px;
  line-height: 1.75;
}

.aiexpert-source__list dd {
  min-width: 0;
  margin: 0;
  color: var(--el-text-color-regular);
  font-size: 11.5px;
  line-height: 1.75;
  overflow-wrap: anywhere;
}

.aiexpert-source__list dd code {
  display: block;
}

.aiexpert-detail__footer {
  position: sticky;
  bottom: 0;
  z-index: 2;
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
  margin-top: auto;
  padding: 12px 22px;
  border-top: 1px solid var(--el-border-color-lighter);
  background: var(--el-bg-color);
}

@media (max-width: 1199.98px) {
  .aiexpert-grid,
  .aiexpert-skeletons {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 719.98px) {
  .aiexpert-head {
    align-items: stretch;
  }

  .aiexpert-search {
    flex: 1 1 100%;
    width: 100%;
  }

  .aiexpert-grid,
  .aiexpert-skeletons {
    grid-template-columns: minmax(0, 1fr);
  }

  .aiexpert-card {
    padding: 18px;
  }

  .aiexpert-drawer {
    width: 100% !important;
    max-width: 100vw;
  }

  .aiexpert-drawer .el-drawer__header {
    padding: 14px 16px;
  }

  .aiexpert-detail__hero {
    padding: 16px;
  }

  .aiexpert-detail__body {
    padding: 16px;
    gap: 18px;
  }

  .aiexpert-detail__footer {
    padding: 10px 16px;
  }

  .aiexpert-detail__footer > button {
    flex: 1 1 auto;
  }
}

@media (prefers-reduced-motion: reduce) {
  .aiexpert-panel *,
  .aiexpert-drawer-overlay * {
    scroll-behavior: auto !important;
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.01ms !important;
  }

  .aiexpert-card:hover,
  .aiexpert-card:focus-within {
    transform: none;
  }
}

/* R4：专家默认技能绑定、分组抽屉与管理员配置弹窗 */
.aiexpert-binding-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 9px;
  margin: 9px 0 0;
  padding: 7px 10px;
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.aiexpert-binding-summary b {
  color: var(--el-text-color-primary);
  font-weight: 650;
}

.aiexpert-binding-summary .is-warning {
  color: var(--el-color-warning);
}

.aiexpert-binding-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.aiexpert-binding-head h3 {
  margin: 0;
}

.aiexpert-binding-head .aiexpert-ghost-btn {
  flex: none;
}

.aiexpert-binding-counts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 10px 0 0;
}

.aiexpert-binding-counts > span {
  padding: 3px 8px;
  border-radius: 999px;
  background: var(--el-fill-color-lighter);
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.aiexpert-binding-list,
.aiexpert-binding-packages,
.aiexpert-binding-ignored {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin: 10px 0 0;
  padding: 0;
  list-style: none;
}

.aiexpert-binding-list > li {
  padding: 8px 10px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
}

.aiexpert-binding-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.aiexpert-binding-name {
  color: var(--el-text-color-primary);
  font-size: 13px;
  font-weight: 600;
}

.aiexpert-binding-packages > li,
.aiexpert-binding-ignored > li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  color: var(--el-text-color-regular);
  font-size: 12px;
  line-height: 1.6;
}

.aiexpert-binding-pkg-members {
  flex-basis: 100%;
  color: var(--el-text-color-secondary);
  font-size: 11.5px;
}

.aiexpert-binding-sub {
  margin-top: 14px;
}

.aiexpert-binding-sub h4 {
  margin: 0;
  color: var(--el-text-color-secondary);
  font-size: 12.5px;
}

.aiexpert-binding-warnings {
  margin: 10px 0 0;
  padding: 8px 12px 8px 26px;
  border-radius: 8px;
  background: var(--el-color-warning-light-9);
  color: var(--el-text-color-regular);
  font-size: 12.5px;
  line-height: 1.7;
}

.aiexpert-config {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-height: 70vh;
  padding-right: 4px;
  overflow: auto;
}

.aiexpert-config__field label {
  display: block;
  margin-bottom: 6px;
  color: var(--el-text-color-primary);
  font-size: 13px;
  font-weight: 600;
}

.aiexpert-config__notice {
  margin: 0;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--el-color-info-light-9);
  color: var(--el-text-color-regular);
  font-size: 12.5px;
  line-height: 1.6;
}

.aiexpert-config__state {
  padding: 24px 0;
  color: var(--el-text-color-secondary);
  text-align: center;
}

.aiexpert-config__error {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--el-color-danger);
  font-size: 13px;
}

.aiexpert-config__preview {
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;
}

.aiexpert-config__preview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 3px;
}

.aiexpert-config__tools {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 10px;
}

.aiexpert-config__tools-label {
  font-size: 12.5px;
  font-weight: 600;
}

.aiexpert-config__revisions summary {
  color: var(--el-text-color-secondary);
  font-size: 12.5px;
  cursor: pointer;
}

.aiexpert-config__revisions ul {
  max-height: 120px;
  margin: 6px 0 0;
  padding-left: 18px;
  overflow: auto;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.7;
}

.aiexpert-config__footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

@media (max-width: 719.98px) {
  .aiexpert-binding-head {
    flex-direction: column;
  }

  .aiexpert-config {
    max-height: 68vh;
  }
}

</style>
