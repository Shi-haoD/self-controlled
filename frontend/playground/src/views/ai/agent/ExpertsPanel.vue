<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { aiApi, type AiExpert } from '#/api/ai';
import {
  aiPlatformApi,
  type AiSkill,
  type AiSkillSummary,
} from '#/api/ai/platform';

import {
  asItems,
  errText,
  isSkillEnabled,
  isSkillUsable,
  quickPromptsOf,
  skillAdapterKind,
  skillAdapterLabel,
  skillAdapterTagType,
  skillLimitations,
  skillOriginLabel,
  sourceBriefLabel,
  type AiSkillAdapterKind,
  type TagType,
} from './utils';

defineOptions({ name: 'AiAgentExpertsPanel' });

interface ExpertSkillView {
  key: string;
  code: string;
  title: string;
  description: string;
  isDefault: boolean;
  enabled: boolean;
  usable: boolean;
  adapterKind: AiSkillAdapterKind;
  adapterLabel: string;
  adapterType: TagType;
  limitations: string[];
}

interface ExpertCardView {
  expert: AiExpert;
  skills: ExpertSkillView[];
  hasSkillData: boolean;
  usableCount: number;
  readyCount: number;
  guidanceCount: number;
  disabledCount: number;
  unavailableCount: number;
  originLabels: string[];
  accentStyle?: Record<string, string>;
}

const loading = ref(false);
const error = ref('');
const rows = ref<AiExpert[]>([]);
const total = ref(0);
const skills = ref<AiSkill[]>([]);

const skillTitleById = computed(() => {
  const map = new Map<number, string>();
  for (const skill of skills.value) {
    map.set(skill.id, skill.title || '技能 #' + skill.id);
  }
  return map;
});

function accentStyleOf(color?: null | string): Record<string, string> | undefined {
  const raw = typeof color === 'string' ? color.trim() : '';
  if (!raw) return undefined;
  const safe =
    /^#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(raw) ||
    /^(?:rgb|hsl)a?\([\d\s.,%/-]+\)$/i.test(raw) ||
    /^var\(--[a-z0-9-]+\)$/i.test(raw) ||
    /^[a-z]{3,20}$/i.test(raw);
  return safe ? { '--aiexpert-accent': raw } : undefined;
}

function toSkillView(skill: AiSkillSummary, index: number): ExpertSkillView {
  const enabled = isSkillEnabled(skill);
  return {
    key: String(skill.id ?? skill.code ?? index),
    code: skill.code || '',
    title: skill.title || skill.code || '技能 #' + (skill.id ?? '—'),
    description: skill.description || '',
    isDefault: skill.isDefault === true,
    enabled,
    usable: isSkillUsable(skill),
    adapterKind: skillAdapterKind(skill),
    adapterLabel: skillAdapterLabel(skill),
    adapterType: skillAdapterTagType(skill),
    limitations: skillLimitations(skill),
  };
}

function toCard(expert: AiExpert): ExpertCardView {
  const isList = Array.isArray(expert.skills);
  const list: AiSkillSummary[] = expert.skills ?? [];
  const skillViews = list.map((skill, index) => toSkillView(skill, index));
  const usable = skillViews.filter((skill) => skill.usable);

  const originLabels: string[] = [];
  for (const skill of list) {
    const label = skillOriginLabel(skill.origin);
    if (label && !originLabels.includes(label)) originLabels.push(label);
  }
  if (!originLabels.length) {
    const brief = sourceBriefLabel(expert.source);
    if (brief) originLabels.push(brief);
  }

  return {
    expert,
    skills: skillViews,
    hasSkillData: isList,
    usableCount: usable.length,
    readyCount: skillViews.filter((skill) => skill.adapterKind === 'ready').length,
    guidanceCount: skillViews.filter((skill) => skill.adapterKind === 'guidance').length,
    disabledCount: skillViews.filter((skill) => !skill.enabled).length,
    unavailableCount: skillViews.filter((skill) => skill.adapterKind === 'unavailable').length,
    originLabels,
    accentStyle: accentStyleOf(expert.color),
  };
}

const cards = computed<ExpertCardView[]>(() => rows.value.map((expert) => toCard(expert)));

async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    const res = await aiApi.listExperts();
    rows.value = asItems(res);
    total.value = typeof res?.total === 'number' ? res.total : rows.value.length;
  } catch (e: unknown) {
    error.value = errText(e, '加载专家列表失败');
    rows.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

async function loadSkills() {
  try {
    const res = await aiPlatformApi.listSkills({ includeDisabled: 1 });
    skills.value = asItems(res);
  } catch {
    // 默认技能名称仅用于展示，失败时仍显示技能编号。
    skills.value = [];
  }
}

function defaultSkillLabel(expert: AiExpert): string {
  const id = expert.defaultSkillId;
  if (id !== null && id !== undefined && Number.isFinite(Number(id))) {
    const matched = expert.skills?.find((skill) => skill.id === Number(id));
    return matched?.title || skillTitleById.value.get(Number(id)) || '技能 #' + id;
  }
  const flagged = expert.skills?.find((skill) => skill.isDefault === true);
  if (flagged) return flagged.title || flagged.code || '技能 #' + flagged.id;
  if (expert.defaultSkillCode) return String(expert.defaultSkillCode);
  return '未设置默认技能';
}

function promptsOf(expert: AiExpert): string[] {
  return quickPromptsOf(expert.quickPrompts);
}

onMounted(() => {
  void load();
  void loadSkills();
});
</script>

<template>
  <section class="aia-panel" aria-label="专家">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">专家</h2>
        <p class="aia-panel-sub">
          当前可用的 AI 专家（只读）。在 AI 助手中可查看专家定位、配套技能、快捷提示和默认技能；显式选择的技能优先。
        </p>
      </div>
      <div class="aia-panel-actions">
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div v-if="error" class="aia-error" role="alert">
      <span>{{ error }}</span>
      <el-button size="small" @click="load">重试</el-button>
    </div>

    <div v-loading="loading" class="aiexpert-wrap">
      <div v-if="!loading && !error && rows.length === 0" class="aia-empty">
        <div class="aia-empty-title">暂无可用专家</div>
        <div class="aia-small">管理员启用专家后，会显示在这里。</div>
      </div>

      <div v-else class="aiexpert-grid">
        <article
          v-for="card in cards"
          :key="card.expert.id"
          class="aiexpert-card"
          :class="{ 'aiexpert-card--accent': !!card.accentStyle }"
          :style="card.accentStyle"
          :data-icon="card.expert.iconName || undefined"
        >
          <header class="aiexpert-head">
            <span class="aiexpert-emoji" aria-hidden="true">{{ card.expert.emoji || '🤖' }}</span>
            <div class="aiexpert-title-wrap">
              <h3 class="aiexpert-title">{{ card.expert.name || card.expert.code || '未命名专家' }}</h3>
              <div class="aiexpert-code aia-mono">{{ card.expert.code || '#' + card.expert.id }}</div>
            </div>
            <div class="aiexpert-tags">
              <el-tag v-if="card.expert.builtin" size="small" type="info" effect="plain">内置</el-tag>
              <el-tag v-if="card.expert.enabled === false || card.expert.enabled === 0" size="small" type="info">未启用</el-tag>
              <el-tag v-else size="small" type="success" effect="plain">可用</el-tag>
            </div>
          </header>

          <p v-if="card.expert.tagline" class="aiexpert-tagline">{{ card.expert.tagline }}</p>
          <p v-if="card.expert.description" class="aiexpert-desc">{{ card.expert.description }}</p>

          <dl class="aiexpert-meta">
            <div>
              <dt>版本</dt>
              <dd>v{{ card.expert.version ?? 1 }}</dd>
            </div>
            <div>
              <dt>来源</dt>
              <dd>{{ card.expert.source || '—' }}</dd>
            </div>
            <div>
              <dt>来源版本</dt>
              <dd>{{ card.expert.sourceVersion || '—' }}</dd>
            </div>
          </dl>

          <div class="aiexpert-field">
            <span class="aiexpert-label">默认技能</span>
            <el-tag size="small" effect="plain" type="primary">{{ defaultSkillLabel(card.expert) }}</el-tag>
          </div>

          <section class="aiexpert-skills" aria-label="配套技能">
            <div class="aiexpert-skills-head">
              <span class="aiexpert-label">配套技能</span>
              <span v-if="card.skills.length" class="aiexpert-skills-count">
                共 {{ card.skills.length }} 个 · 可用 {{ card.usableCount }} 个
              </span>
              <span v-else-if="card.hasSkillData" class="aiexpert-skills-count">暂无配套技能</span>
              <span v-else class="aiexpert-skills-count">配套技能清单暂未返回</span>
            </div>

            <div v-if="card.skills.length" class="aiexpert-skills-summary">
              <span v-if="card.readyCount">原生适配 {{ card.readyCount }}</span>
              <span v-if="card.guidanceCount">方法指导 {{ card.guidanceCount }}</span>
              <span v-if="card.disabledCount">未启用 {{ card.disabledCount }}</span>
              <span v-if="card.unavailableCount">需外部运行时 {{ card.unavailableCount }}</span>
              <span v-if="card.originLabels.length">来源：{{ card.originLabels.join(' · ') }}</span>
            </div>

            <ul v-if="card.skills.length" class="aiexpert-skill-list">
              <li
                v-for="skill in card.skills"
                :key="skill.key"
                class="aiexpert-skill"
                :class="{ 'is-not-usable': !skill.usable }"
              >
                <div class="aiexpert-skill-head">
                  <span class="aiexpert-skill-name" :title="skill.code || undefined">{{ skill.title }}</span>
                  <span class="aiexpert-skill-tags">
                    <el-tag v-if="skill.isDefault" size="small" effect="plain" type="primary">默认</el-tag>
                    <el-tag v-if="!skill.enabled" size="small" effect="plain" type="info">未启用</el-tag>
                    <el-tag
                      v-if="skill.adapterLabel"
                      size="small"
                      effect="plain"
                      :type="skill.adapterType"
                      :title="skill.limitations.length ? skill.limitations.join('；') : undefined"
                    >
                      {{ skill.adapterLabel }}
                    </el-tag>
                  </span>
                </div>
                <p v-if="skill.description" class="aiexpert-skill-desc">{{ skill.description }}</p>
                <p v-if="skill.limitations.length" class="aiexpert-skill-limit">
                  <span class="aiexpert-skill-limit-label">限制</span>
                  <span>{{ skill.limitations.join('；') }}</span>
                </p>
                <p v-else-if="!skill.enabled" class="aiexpert-skill-limit">
                  <span class="aiexpert-skill-limit-label">限制</span>
                  <span>该技能当前未启用，不可选择或运行。</span>
                </p>
              </li>
            </ul>
            <p v-else class="aiexpert-skill-empty">
              {{
                card.hasSkillData
                  ? '该专家暂未配置配套技能。'
                  : '当前后端尚未返回配套技能清单，仅显示默认技能。'
              }}
            </p>
          </section>

          <template v-if="promptsOf(card.expert).length">
            <div class="aiexpert-label">快捷提示</div>
            <ul class="aiexpert-prompts">
              <li v-for="(prompt, idx) in promptsOf(card.expert)" :key="idx" class="aiexpert-prompt">
                {{ prompt }}
              </li>
            </ul>
          </template>

          <blockquote v-if="card.expert.welcome" class="aiexpert-welcome">
            {{ card.expert.welcome }}
          </blockquote>
        </article>
      </div>
    </div>

    <div v-if="!loading && rows.length" class="aia-muted aia-small">共 {{ total }} 位专家</div>
  </section>
</template>

<style scoped>
.aiexpert-wrap {
  min-height: 120px;
}

.aiexpert-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 340px), 1fr));
  gap: 12px;
}

.aiexpert-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 14px 16px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 12px;
  background: var(--el-bg-color-overlay);
}

.aiexpert-card--accent {
  border-top: 2px solid var(--aiexpert-accent, var(--el-color-primary));
  padding-top: 13px;
}

.aiexpert-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 10px;
}

.aiexpert-emoji {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 10px;
  background: var(--el-fill-color-light);
  font-size: 22px;
  line-height: 1;
}

.aiexpert-title-wrap {
  flex: 1 1 140px;
  min-width: 0;
}

.aiexpert-title {
  margin: 0;
  color: var(--el-text-color-primary);
  font-size: 15px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.aiexpert-code {
  margin-top: 2px;
  color: var(--el-text-color-secondary);
  font-size: 11px;
  overflow-wrap: anywhere;
}

.aiexpert-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  max-width: 100%;
}

.aiexpert-tagline {
  margin: 0;
  color: var(--el-text-color-primary);
  font-size: 13px;
  font-weight: 500;
  overflow-wrap: anywhere;
}

.aiexpert-desc {
  margin: 0;
  color: var(--el-text-color-regular);
  font-size: 12px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.aiexpert-meta {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin: 0;
  padding: 8px 0;
  border-top: 1px solid var(--el-border-color-extra-light);
  border-bottom: 1px solid var(--el-border-color-extra-light);
}

.aiexpert-meta dt {
  margin: 0;
  color: var(--el-text-color-secondary);
  font-size: 11px;
}

.aiexpert-meta dd {
  margin: 2px 0 0;
  color: var(--el-text-color-regular);
  font-size: 12px;
  overflow-wrap: anywhere;
}

.aiexpert-field {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.aiexpert-field :deep(.el-tag) {
  max-width: 100%;
  height: auto;
  min-height: 20px;
  white-space: normal;
  overflow-wrap: anywhere;
}

.aiexpert-label {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.aiexpert-skills {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  padding: 8px 10px;
  border: 1px solid var(--el-border-color-extra-light);
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
}

.aiexpert-skills-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 8px;
  min-width: 0;
}

.aiexpert-skills-head .aiexpert-label {
  color: var(--el-text-color-primary);
  font-weight: 600;
}

.aiexpert-skills-count {
  color: var(--el-text-color-secondary);
  font-size: 11px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.aiexpert-skills-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 10px;
  color: var(--el-text-color-secondary);
  font-size: 11px;
  line-height: 1.5;
}

.aiexpert-skills-summary > span {
  min-width: 0;
  overflow-wrap: anywhere;
}

.aiexpert-skill-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}

.aiexpert-skill {
  min-width: 0;
  padding: 6px 8px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  background: var(--el-bg-color-overlay);
}

.aiexpert-skill.is-not-usable {
  border-style: dashed;
}

.aiexpert-skill.is-not-usable .aiexpert-skill-name {
  color: var(--el-text-color-secondary);
}

.aiexpert-skill-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 6px;
  min-width: 0;
}

.aiexpert-skill-name {
  flex: 1 1 110px;
  min-width: 0;
  color: var(--el-text-color-primary);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.aiexpert-skill-tags {
  display: inline-flex;
  flex: 0 1 auto;
  flex-wrap: wrap;
  align-items: center;
  gap: 3px;
  max-width: 100%;
  min-width: 0;
}

.aiexpert-skill-tags :deep(.el-tag) {
  max-width: 100%;
  height: auto;
  min-height: 20px;
  padding: 1px 6px;
  line-height: 1.35;
  white-space: normal;
  overflow-wrap: anywhere;
}

.aiexpert-skill-desc {
  margin: 3px 0 0;
  color: var(--el-text-color-regular);
  font-size: 12px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.aiexpert-skill-limit {
  display: flex;
  gap: 6px;
  margin: 3px 0 0;
  color: var(--el-text-color-secondary);
  font-size: 11px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.aiexpert-skill-limit > span:last-child {
  min-width: 0;
  overflow-wrap: anywhere;
}

.aiexpert-skill-limit-label {
  flex: 0 0 auto;
  color: var(--el-text-color-regular);
  font-weight: 600;
}

.aiexpert-skill-empty {
  margin: 0;
  color: var(--el-text-color-secondary);
  font-size: 11px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.aiexpert-prompts {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.aiexpert-prompt {
  padding: 6px 9px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
  color: var(--el-text-color-regular);
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.aiexpert-welcome {
  margin: 0;
  padding: 8px 10px;
  border-left: 2px solid var(--el-color-primary-light-5);
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

@media (max-width: 520px) {
  .aiexpert-meta {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
