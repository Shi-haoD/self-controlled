<script lang="ts" setup>
import { computed, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { useUserStore } from '@vben/stores';

import ApprovalsPanel from './ApprovalsPanel.vue';
import ArtifactsPanel from './ArtifactsPanel.vue';
import EvalPanel from './EvalPanel.vue';
import ExpertsPanel from './ExpertsPanel.vue';
import KnowledgePanel from './KnowledgePanel.vue';
import KnowledgeSourcesPanel from './KnowledgeSourcesPanel.vue';
import MemoryPanel from './MemoryPanel.vue';
import OverviewPanel from './OverviewPanel.vue';
import PromptPanel from './PromptPanel.vue';
import RunsPanel from './RunsPanel.vue';
import SchedulesPanel from './SchedulesPanel.vue';
import SkillPackagesPanel from './SkillPackagesPanel.vue';
import SkillsPanel from './SkillsPanel.vue';
import TeamsPanel from './TeamsPanel.vue';
import WebResearchPanel from './WebResearchPanel.vue';

import './agent.css';

defineOptions({ name: 'AiAgentCenter' });

type AgentTab =
  | 'artifacts'
  | 'eval'
  | 'experts'
  | 'governance'
  | 'knowledge'
  | 'knowledge-sources'
  | 'memory'
  | 'overview'
  | 'prompts'
  | 'runs'
  | 'skills'
  | 'teams'
  | 'web';

const userStore = useUserStore();
const isAdmin = computed(() => {
  const roles = userStore.userInfo?.roles;
  return Array.isArray(roles) && roles.includes('admin');
});

const allTabs: Array<{ key: AgentTab; label: string }> = [
  { key: 'overview', label: '总览' },
  { key: 'runs', label: '运行记录' },
  { key: 'memory', label: '记忆' },
  { key: 'eval', label: '评测集' },
  { key: 'skills', label: '技能' },
  { key: 'experts', label: '专家' },
  { key: 'prompts', label: '提示词' },
  { key: 'knowledge', label: '知识库' },
  { key: 'knowledge-sources', label: '知识源/RAG' },
  { key: 'artifacts', label: '文档' },
  { key: 'teams', label: '团队' },
  { key: 'governance', label: '审批与定时' },
  { key: 'web', label: '联网研究' },
];

const tabs = computed(() =>
  allTabs.filter((tab) => tab.key !== 'web' || isAdmin.value),
);

type AgentTabGroup = {
  key: string;
  label: string;
  tabs: AgentTab[];
};

const tabGroups = computed<AgentTabGroup[]>(() => {
  const available = new Set(tabs.value.map((tab) => tab.key));
  return (
    [
      { key: 'operations', label: '运行与评测', tabs: ['overview', 'runs', 'eval'] },
      { key: 'capabilities', label: '技能与专家', tabs: ['skills', 'experts', 'prompts'] },
      { key: 'knowledge', label: '知识与产出', tabs: ['knowledge', 'knowledge-sources', 'memory', 'artifacts'] },
      { key: 'collaboration', label: '团队与治理', tabs: ['teams', 'governance', 'web'] },
    ] as Array<{ key: string; label: string; tabs: AgentTab[] }>
  )
    .map((group) => ({ ...group, tabs: group.tabs.filter((key) => available.has(key)) }))
    .filter((group) => group.tabs.length > 0);
});

const route = useRoute();
const router = useRouter();

function tabFromQuery(value: unknown): AgentTab {
  // 旧书签 ?tab=packages 统一落到「技能」页的「技能包」子视图。
  if (value === 'packages') return 'skills';
  return tabs.value.some((t) => t.key === value) ? (value as AgentTab) : 'overview';
}

const activeTab = ref<AgentTab>(tabFromQuery(route.query.tab));
const skillView = ref<'skills' | 'packages'>(
  route.query.tab === 'packages' || route.query.view === 'packages' ? 'packages' : 'skills',
);
const governanceTab = ref<'approvals' | 'schedules'>('approvals');
const refreshKey = ref(0);

const activeGroup = computed(
  () => tabGroups.value.find((group) => group.tabs.includes(activeTab.value)) ?? tabGroups.value[0],
);

const activeGroupTabs = computed(() =>
  tabs.value.filter((tab) => activeGroup.value?.tabs.includes(tab.key)),
);

watch(
  () => route.query.tab,
  (value) => {
    if (value !== undefined) {
      activeTab.value = tabFromQuery(value);
      if (value === 'packages' || value === 'skills') {
        skillView.value = value === 'packages' || route.query.view === 'packages' ? 'packages' : 'skills';
      }
    }
  },
);

watch(
  () => route.query.view,
  (value) => {
    // 旧地址 ?tab=packages 没有 view 参数，初始进入时不能被当成「切回单技能」。
    if (activeTab.value === 'skills' && route.query.tab !== 'packages') {
      skillView.value = value === 'packages' ? 'packages' : 'skills';
    }
  },
);

watch(isAdmin, (admin) => {
  if (!admin && activeTab.value === 'web') {
    activeTab.value = 'runs';
  }
});

function selectTab(key: AgentTab) {
  activeTab.value = key;
  const query: Record<string, any> = { ...route.query, tab: key };
  if (key === 'skills') {
    skillView.value = 'skills';
    delete query.view;
  } else {
    delete query.view;
  }
  if (route.query.tab !== key || route.query.view) {
    void router.replace({ path: route.path, query }).catch(() => {});
  }
}

function selectSkillView(view: 'skills' | 'packages') {
  skillView.value = view;
  const query: Record<string, any> = { ...route.query, tab: 'skills' };
  if (view === 'packages') query.view = 'packages';
  else delete query.view;
  void router.replace({ path: route.path, query }).catch(() => {});
}

function selectGroup(key: string) {
  const group = tabGroups.value.find((item) => item.key === key);
  if (!group || group.tabs.includes(activeTab.value)) return;
  selectTab(group.tabs[0]!);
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
          <h1>AI 运行中心</h1>
          <p>从一个地方看清运行状态，管理专家与技能、知识库、提示词和治理任务。</p>
        </div>
        <div class="aia-hero-actions">
          <button type="button" class="aia-quick" @click="router.push('/ai/chat')">开始对话</button>
          <button type="button" class="aia-quick" @click="router.push('/report/ai')">生成报告</button>
          <button type="button" class="aia-quick" @click="router.push('/ai/mcp')">工具目录</button>
          <button type="button" class="aia-quick" @click="router.push({ path: '/ai/settings', query: { tab: 'providers' } })">模型与服务商</button>
          <el-button size="small" @click="refreshCurrent">刷新当前页</el-button>
        </div>
      </header>

      <div class="aia-nav">
        <div class="aia-group-tabs" role="group" aria-label="AI 运行中心分组">
          <button
            v-for="group in tabGroups"
            :key="group.key"
            type="button"
            class="aia-group-tab"
            :class="{ 'is-active': activeGroup?.key === group.key }"
            :aria-pressed="activeGroup?.key === group.key ? 'true' : 'false'"
            @click="selectGroup(group.key)"
          >
            {{ group.label }}
          </button>
        </div>
        <nav class="aia-tabs" role="tablist" aria-label="AI 运行中心导航">
          <button
            v-for="tab in activeGroupTabs"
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
      </div>

      <div class="aia-panel-area">
        <OverviewPanel
          v-if="activeTab === 'overview'"
          :key="'overview-' + refreshKey"
        />
        <RunsPanel
          v-else-if="activeTab === 'runs'"
          :key="'runs-' + refreshKey"
          @open-eval="selectTab('eval')"
        />
        <MemoryPanel
          v-else-if="activeTab === 'memory'"
          :key="'memory-' + refreshKey"
        />
        <EvalPanel v-else-if="activeTab === 'eval'" :key="'eval-' + refreshKey" />
        <div v-else-if="activeTab === 'skills'" class="aia-skill-view">
          <div class="aia-subtabs" role="tablist" aria-label="技能与技能包">
            <button type="button" role="tab" class="aia-subtab" :class="{ 'is-active': skillView === 'skills' }" :aria-selected="skillView === 'skills' ? 'true' : 'false'" @click="selectSkillView('skills')">技能</button>
            <button type="button" role="tab" class="aia-subtab" :class="{ 'is-active': skillView === 'packages' }" :aria-selected="skillView === 'packages' ? 'true' : 'false'" @click="selectSkillView('packages')">技能包</button>
            <span class="aia-skill-hint">{{ skillView === 'packages' ? '把多个技能按顺序组合成一个能力包，再绑定给专家。' : '单个可启用的技能；技能包用于把多个技能组合给专家。' }}</span>
          </div>
          <SkillsPanel v-if="skillView === 'skills'" :key="'skills-' + refreshKey" />
          <SkillPackagesPanel v-else :key="'packages-' + refreshKey" />
        </div>
        <ExpertsPanel v-else-if="activeTab === 'experts'" :key="'experts-' + refreshKey" />
        <PromptPanel v-else-if="activeTab === 'prompts'" :key="'prompts-' + refreshKey" />
        <KnowledgePanel
          v-else-if="activeTab === 'knowledge'"
          :key="'knowledge-' + refreshKey"
        />
        <KnowledgeSourcesPanel
          v-else-if="activeTab === 'knowledge-sources'"
          :key="'knowledge-sources-' + refreshKey"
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
        <WebResearchPanel
          v-else-if="activeTab === 'web' && isAdmin"
          :key="'web-' + refreshKey"
        />
      </div>
    </div>
  </div>
</template>
