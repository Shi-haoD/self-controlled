<script lang="ts" setup>
import { ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import ApprovalsPanel from './ApprovalsPanel.vue';
import ArtifactsPanel from './ArtifactsPanel.vue';
import EvalPanel from './EvalPanel.vue';
import ExpertsPanel from './ExpertsPanel.vue';
import KnowledgePanel from './KnowledgePanel.vue';
import RunsPanel from './RunsPanel.vue';
import SchedulesPanel from './SchedulesPanel.vue';
import SkillsPanel from './SkillsPanel.vue';
import TeamsPanel from './TeamsPanel.vue';

import './agent.css';

defineOptions({ name: 'AiAgentCenter' });

type AgentTab =
  | 'artifacts'
  | 'eval'
  | 'experts'
  | 'governance'
  | 'knowledge'
  | 'runs'
  | 'skills'
  | 'teams';

const tabs: Array<{ key: AgentTab; label: string }> = [
  { key: 'runs', label: '运行记录' },
  { key: 'eval', label: '评测集' },
  { key: 'skills', label: '技能' },
  { key: 'experts', label: '专家' },
  { key: 'knowledge', label: '知识库' },
  { key: 'artifacts', label: '文档' },
  { key: 'teams', label: '团队' },
  { key: 'governance', label: '审批与定时' },
];

const route = useRoute();
const router = useRouter();

function tabFromQuery(value: unknown): AgentTab {
  return tabs.some((t) => t.key === value) ? (value as AgentTab) : 'runs';
}

const activeTab = ref<AgentTab>(tabFromQuery(route.query.tab));
const governanceTab = ref<'approvals' | 'schedules'>('approvals');
const refreshKey = ref(0);

watch(
  () => route.query.tab,
  (value) => {
    if (value !== undefined) activeTab.value = tabFromQuery(value);
  },
);

function selectTab(key: AgentTab) {
  activeTab.value = key;
  if (route.query.tab !== key) {
    void router.replace({ path: route.path, query: { ...route.query, tab: key } }).catch(() => {});
  }
}

function selectGovernance(key: 'approvals' | 'schedules') {
  governanceTab.value = key;
}

function refreshCurrent() {
  refreshKey.value += 1;
}
</script>

<template>
  <div class="aia-page">
    <div class="aia-inner">
      <header class="aia-hero">
        <div>
          <div class="aia-eyebrow">AI Assistant · Control Center</div>
          <h1>AI 运行中心</h1>
          <p>查看运行记录与评测结果，管理技能、专家、知识库、文档、团队，以及审批与定时任务。</p>
        </div>
        <div class="aia-hero-actions">
          <el-button size="small" @click="refreshCurrent">刷新当前页</el-button>
        </div>
      </header>

      <nav class="aia-tabs" role="tablist" aria-label="AI 运行中心导航">
        <button
          v-for="tab in tabs"
          :key="tab.key"
          type="button"
          role="tab"
          class="aia-tab"
          :class="{ 'is-active': activeTab === tab.key }"
          :aria-selected="activeTab === tab.key ? 'true' : 'false'"
          @click="selectTab(tab.key)"
        >
          {{ tab.label }}
        </button>
      </nav>

      <div class="aia-panel-area">
        <RunsPanel
          v-if="activeTab === 'runs'"
          :key="'runs-' + refreshKey"
          @open-eval="selectTab('eval')"
        />
        <EvalPanel v-else-if="activeTab === 'eval'" :key="'eval-' + refreshKey" />
        <SkillsPanel v-else-if="activeTab === 'skills'" :key="'skills-' + refreshKey" />
        <ExpertsPanel v-else-if="activeTab === 'experts'" :key="'experts-' + refreshKey" />
        <KnowledgePanel
          v-else-if="activeTab === 'knowledge'"
          :key="'knowledge-' + refreshKey"
        />
        <ArtifactsPanel
          v-else-if="activeTab === 'artifacts'"
          :key="'artifacts-' + refreshKey"
        />
        <TeamsPanel v-else-if="activeTab === 'teams'" :key="'teams-' + refreshKey" />
        <div v-else-if="activeTab === 'governance'" class="aia-governance">
          <div class="aia-subtabs" role="tablist" aria-label="审批与定时">
            <button
              type="button"
              role="tab"
              class="aia-subtab"
              :class="{ 'is-active': governanceTab === 'approvals' }"
              :aria-selected="governanceTab === 'approvals' ? 'true' : 'false'"
              @click="selectGovernance('approvals')"
            >
              审批
            </button>
            <button
              type="button"
              role="tab"
              class="aia-subtab"
              :class="{ 'is-active': governanceTab === 'schedules' }"
              :aria-selected="governanceTab === 'schedules' ? 'true' : 'false'"
              @click="selectGovernance('schedules')"
            >
              定时任务
            </button>
          </div>
          <ApprovalsPanel
            v-if="governanceTab === 'approvals'"
            :key="'approvals-' + refreshKey"
          />
          <SchedulesPanel
            v-else
            :key="'schedules-' + refreshKey"
          />
        </div>
      </div>
    </div>
  </div>
</template>
