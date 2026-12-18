<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { aiApi, type AiExpert } from '#/api/ai';
import { aiPlatformApi, type AiSkill } from '#/api/ai/platform';

import { asItems, errText, quickPromptsOf } from './utils';

defineOptions({ name: 'AiAgentExpertsPanel' });

const loading = ref(false);
const error = ref('');
const rows = ref<AiExpert[]>([]);
const total = ref(0);
const skills = ref<AiSkill[]>([]);

const skillTitleById = computed(() => {
  const map = new Map<number, string>();
  for (const skill of skills.value) map.set(skill.id, skill.title || '技能 #' + skill.id);
  return map;
});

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
    return skillTitleById.value.get(Number(id)) || '技能 #' + id;
  }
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
          当前可用的 AI 专家（只读）。在 AI 助手中可查看专家定位、快捷提示和默认技能；显式选择的技能优先。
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
        <article v-for="expert in rows" :key="expert.id" class="aiexpert-card">
          <header class="aiexpert-head">
            <span class="aiexpert-emoji" aria-hidden="true">{{ expert.emoji || '🤖' }}</span>
            <div class="aiexpert-title-wrap">
              <h3 class="aiexpert-title">{{ expert.name || expert.code || '未命名专家' }}</h3>
              <div class="aiexpert-code aia-mono">{{ expert.code || '#' + expert.id }}</div>
            </div>
            <div class="aiexpert-tags">
              <el-tag v-if="expert.builtin" size="small" type="info" effect="plain">内置</el-tag>
              <el-tag v-if="expert.enabled === false || expert.enabled === 0" size="small" type="info">未启用</el-tag>
              <el-tag v-else size="small" type="success" effect="plain">可用</el-tag>
            </div>
          </header>

          <p v-if="expert.tagline" class="aiexpert-tagline">{{ expert.tagline }}</p>
          <p v-if="expert.description" class="aiexpert-desc">{{ expert.description }}</p>

          <dl class="aiexpert-meta">
            <div>
              <dt>版本</dt>
              <dd>v{{ expert.version ?? 1 }}</dd>
            </div>
            <div>
              <dt>来源</dt>
              <dd>{{ expert.source || '—' }}</dd>
            </div>
            <div>
              <dt>来源版本</dt>
              <dd>{{ expert.sourceVersion || '—' }}</dd>
            </div>
          </dl>

          <div class="aiexpert-field">
            <span class="aiexpert-label">默认技能</span>
            <el-tag size="small" effect="plain" type="primary">{{ defaultSkillLabel(expert) }}</el-tag>
          </div>

          <template v-if="promptsOf(expert).length">
            <div class="aiexpert-label">快捷提示</div>
            <ul class="aiexpert-prompts">
              <li v-for="(prompt, idx) in promptsOf(expert)" :key="idx" class="aiexpert-prompt">
                {{ prompt }}
              </li>
            </ul>
          </template>

          <blockquote v-if="expert.welcome" class="aiexpert-welcome">
            {{ expert.welcome }}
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
}

.aiexpert-label {
  color: var(--el-text-color-secondary);
  font-size: 12px;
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
