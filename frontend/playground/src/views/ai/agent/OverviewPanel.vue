<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import { aiPlatformApi } from '#/api/ai/platform';
import type {
  AiOverview,
  AiOverviewNode,
  AiOverviewRecentReport,
} from '#/api/ai/platform';

import { errText } from './utils';

defineOptions({ name: 'AiAgentOverviewPanel' });

const router = useRouter();
const loading = ref(false);
const error = ref('');
const data = ref<AiOverview | null>(null);
const activeKey = ref('runtime');

const allNodes = computed<AiOverviewNode[]>(() => {
  if (!data.value) return [];
  const a = data.value.architecture;
  return [...a.chain, ...a.tools, ...a.side];
});
const activeNode = computed<AiOverviewNode | null>(() => {
  return allNodes.value.find((n) => n.key === activeKey.value) || null;
});

async function load() {
  loading.value = true;
  error.value = '';
  try {
    data.value = await aiPlatformApi.getOverview();
    if (!allNodes.value.some((n) => n.key === activeKey.value)) {
      activeKey.value = allNodes.value[0]?.key || 'runtime';
    }
  } catch (e) {
    error.value = errText(e, '加载 AI 运行总览失败');
  } finally {
    loading.value = false;
  }
}

function openTab(tab: string) {
  void router.push({ path: '/ai/agent', query: { tab } });
}

function openReport(task: AiOverviewRecentReport) {
  void router.push({ path: '/report/ai', query: { task: task.taskId } });
}

const REPORT_STATE_TEXT: Record<string, string> = {
  done: '已完成',
  failed: '失败',
  interrupted: '已中断',
  running: '运行中',
  cancelled: '已取消',
};

function reportStateText(status?: string) {
  return REPORT_STATE_TEXT[status || ''] || status || '未提供';
}

function nodeStateText(node: AiOverviewNode) {
  if (node.enabled) return '已启用';
  if (node.state === 'disabled') return '未配置';
  if (node.state === 'error') return '不可用';
  return '未启用';
}

function nodeStateClass(node: AiOverviewNode) {
  return node.enabled ? 'is-ok' : 'is-off';
}

function goPrompts() {
  openTab('prompts');
}

function goSettings() {
  void router.push('/ai/settings');
}

function goChat() {
  void router.push('/ai/chat');
}
function goWorkspace() {
  void router.push('/ai/workspace');
}
function goReport() {
  void router.push('/report/ai');
}
function goTools() {
  void router.push('/ai/mcp');
}
function goProviders() {
  void router.push({ path: '/ai/settings', query: { tab: 'providers' } });
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="aia-panel aiov" aria-label="AI 运行总览">
    <header class="aiov-head">
      <div>
        <h2>AI 运行总览</h2>
        <p>先看有哪些事可做，再看真实运行状态；所有数字来自当前服务端配置与数据库。</p>
      </div>
      <el-button size="small" :loading="loading" @click="load">刷新总览</el-button>
    </header>

    <div v-if="error" class="aiov-error" role="alert">
      <strong>总览加载失败</strong>
      <p>{{ error }}</p>
      <el-button size="small" @click="load">重试</el-button>
    </div>
    <div v-else-if="loading && !data" class="aiov-loading">正在读取真实运行状态…</div>

    <template v-if="data">
      <p class="aiov-generated">
        生成于 {{ data.generatedAt }} · {{ data.viewer.isAdmin ? '管理员视图：全局状态与服务商配置' : '普通用户视图：仅显示你的用量与权限' }}
        <template v-if="!data.viewer.isAdmin"> · 服务商配置卡仅管理员可见</template>
      </p>

      <section class="aiov-actions" aria-label="常用操作">
        <button type="button" class="aiov-action is-primary" @click="goChat">
          <strong>开始 AI 对话</strong>
          <span>向专家提问，查看实时过程并确认审批</span>
        </button>
        <button type="button" class="aiov-action" @click="goWorkspace">
          <strong>AI 工作区</strong>
          <span>查看 AI 产物、版本修订与私有文件</span>
        </button>
        <button type="button" class="aiov-action" @click="goReport">
          <strong>生成工作周报 / 月报</strong>
          <span>先核对提示词，再按 S0–S6 查看真实过程</span>
        </button>
        <button type="button" class="aiov-action" @click="goPrompts">
          <strong>管理提示词</strong>
          <span>调整业务模板与平台约定，保留版本记录</span>
        </button>
        <button type="button" class="aiov-action" @click="goTools">
          <strong>工具与 MCP 目录</strong>
          <span>查看工具权限、审批要求并试运行只读工具</span>
        </button>
        <button type="button" class="aiov-action" @click="goProviders">
          <strong>模型与服务商</strong>
          <span>维护 Key、默认模型与用量</span>
        </button>
      </section>

      <section class="aiov-status-grid" aria-label="顶部状态">
        <article class="aiov-status" :class="data.runtime.ready ? 'is-ok' : 'is-off'">
          <span class="aiov-status-label">运行内核</span>
          <strong>{{ data.runtime.label }}</strong>
          <span class="aiov-status-sub">v{{ data.runtime.version || '未提供' }} · {{ data.runtime.ready ? '健康检查通过' : '未就绪' }}</span>
          <p>{{ data.runtime.message }}</p>
          <p v-if="!data.runtime.ready" class="aiov-repair">{{ data.runtime.repairHint }}</p>
          <button v-if="!data.runtime.ready" type="button" class="aiov-link" @click="goSettings">检查 AI 设置 →</button>
        </article>
        <article class="aiov-status">
          <span class="aiov-status-label">默认服务商 / 模型</span>
          <strong>{{ data.providerSummary.defaultProviderName || '未配置' }}</strong>
          <span class="aiov-status-sub">{{ data.providerSummary.defaultModel || '未提供' }}</span>
          <p>只从已启用、配置完整的服务商目录选取。</p>
          <button v-if="!data.providerSummary.defaultProviderName" type="button" class="aiov-link" @click="goSettings">去配置服务商 →</button>
        </article>
        <article class="aiov-status" :class="data.providerSummary.availableCount > 0 ? 'is-ok' : 'is-off'">
          <span class="aiov-status-label">可用服务商</span>
          <strong>{{ data.providerSummary.availableCount }}</strong>
          <span class="aiov-status-sub">
            已启用 {{ data.providerSummary.enabledCount }}<template v-if="data.providerSummary.totalCount !== null"> · 全部 {{ data.providerSummary.totalCount }} 个（含停用）</template>
          </span>
          <p>停用或配置不完整的服务商不会进入模型选择。</p>
          <button v-if="data.providerSummary.availableCount === 0" type="button" class="aiov-link" @click="goSettings">修复服务商配置 →</button>
        </article>
        <article class="aiov-status">
          <span class="aiov-status-label">启用专家</span>
          <strong>{{ data.stats.enabledExperts }}</strong>
          <span class="aiov-status-sub">提示词已改 {{ data.stats.modifiedPromptCount }} / {{ data.stats.totalPromptCount }}</span>
          <button type="button" class="aiov-link" @click="openTab('experts')">查看专家 →</button>
        </article>
        <article class="aiov-status" :class="data.stats.reportFailed ? 'is-warn' : ''">
          <span class="aiov-status-label">报告任务（已记录）</span>
          <strong>运行中 {{ data.stats.reportRunning }} · 失败 {{ data.stats.reportFailed }}</strong>
          <span class="aiov-status-sub">完成 {{ data.stats.reportDone }} · 共 {{ data.reports.total }}</span>
          <p>失败/中断任务可进入报告详情重试。</p>
        </article>
        <article class="aiov-status">
          <span class="aiov-status-label">近 {{ data.usage.days }} 天我的用量</span>
          <strong>{{ data.usage.totalTokens.toLocaleString() }} token</strong>
          <span class="aiov-status-sub">{{ data.usage.calls }} 次 · 输入 {{ data.usage.promptTokens.toLocaleString() }} · 输出 {{ data.usage.completionTokens.toLocaleString() }}</span>
          <p>待审批 {{ data.stats.pendingApprovals === null ? '未提供' : data.stats.pendingApprovals }} 条 · 产物 {{ data.stats.artifactCount === null ? '未提供' : data.stats.artifactCount }} 个</p>
        </article>
      </section>

      <details class="aiov-card aiov-fold">
        <summary class="aiov-fold-summary">
          <div>
            <strong>调用链路与当前状态</strong>
            <small>点任一节点查看真实启用状态。主链路、内部工具出口、审批与交付旁路分开显示。</small>
          </div>
          <span class="aiov-fold-hint">展开诊断 →</span>
        </summary>
        <div class="aiov-fold-body">
        <div class="aiov-flow" aria-label="主调用链路">
          <template v-for="(node, idx) in data.architecture.chain" :key="node.key">
            <button
              type="button"
              class="aiov-node"
              :class="[nodeStateClass(node), { 'is-selected': activeKey === node.key }]"
              :aria-pressed="activeKey === node.key ? 'true' : 'false'"
              @click="activeKey = node.key"
            >
              <span class="aiov-node-title">{{ node.title }}</span>
              <span class="aiov-node-state">{{ nodeStateText(node) }}</span>
              <span class="aiov-node-detail">{{ node.detail }}</span>
            </button>
            <span v-if="idx < data.architecture.chain.length - 1" class="aiov-arrow" aria-hidden="true">→</span>
          </template>
        </div>

        <div class="aiov-branches">
          <div>
            <h4>内部 MCP 工具出口</h4>
            <div class="aiov-branch-list">
              <button
                v-for="node in data.architecture.tools"
                :key="node.key"
                type="button"
                class="aiov-node is-compact"
                :class="[nodeStateClass(node), { 'is-selected': activeKey === node.key }]"
                :aria-pressed="activeKey === node.key ? 'true' : 'false'"
                @click="activeKey = node.key"
              >
                <span class="aiov-node-title">{{ node.title }}</span>
                <span class="aiov-node-state">{{ nodeStateText(node) }}</span>
                <span class="aiov-node-detail">{{ node.detail }}</span>
              </button>
            </div>
          </div>
          <div>
            <h4>旁路：人工审批 · 审计 · 交付物</h4>
            <div class="aiov-branch-list">
              <button
                v-for="node in data.architecture.side"
                :key="node.key"
                type="button"
                class="aiov-node is-compact"
                :class="[nodeStateClass(node), { 'is-selected': activeKey === node.key }]"
                :aria-pressed="activeKey === node.key ? 'true' : 'false'"
                @click="activeKey = node.key"
              >
                <span class="aiov-node-title">{{ node.title }}</span>
                <span class="aiov-node-state">{{ nodeStateText(node) }}</span>
                <span class="aiov-node-detail">{{ node.detail }}</span>
              </button>
            </div>
          </div>
        </div>

        <div v-if="activeNode" class="aiov-node-detail-box" aria-live="polite">
          <div>
            <span class="aiov-kicker">已选节点</span>
            <strong>{{ activeNode.title }}</strong>
            <span class="aiov-badge" :class="nodeStateClass(activeNode)">{{ nodeStateText(activeNode) }}</span>
          </div>
          <p>{{ activeNode.detail }}</p>
          <p class="aiov-muted">状态字段：enabled={{ activeNode.enabled }} · state={{ activeNode.state }}</p>
        </div>
        <p v-if="data.runtime.ready" class="aiov-muted">运行内核健康；真实轮次与工具/审批事件可在运行记录的“逐轮真实执行轨迹”或报告 S0–S6 中查看。</p>
        </div>
      </details>

      <section v-if="data.viewer.isAdmin" class="aiov-card">
        <header class="aiov-card-head">
          <div>
            <h3>模型服务商</h3>
            <p>启用状态、模型数、默认标记和引用范围。停用服务商仍列在这里（含火山）但明确标灰“停用 / 不可用”，不会进入模型选择。</p>
          </div>
          <el-button size="small" @click="openTab('web')">联网研究 →</el-button>
        </header>
        <p v-if="!data.providers.length" class="aiov-empty">还没有配置任何服务商。</p>
        <div v-else class="aiov-provider-grid">
          <article v-for="p in data.providers" :key="p.id" class="aiov-provider" :class="{ 'is-disabled': !p.available }">
            <div class="aiov-provider-head">
              <strong>{{ p.name }}</strong>
              <span class="aiov-badge" :class="p.available ? 'is-ok' : 'is-off'">{{ p.available ? '可用' : (p.enabled ? '不可用' : '已停用') }}</span>
              <span v-if="p.isDefault" class="aiov-badge is-default">默认</span>
            </div>
            <p class="aiov-provider-line">协议 {{ p.protocol }} · 主模型 {{ p.model }} · 模型 {{ p.modelCount }} 个</p>
            <p v-if="!p.available" class="aiov-repair">{{ p.availabilityReason }}</p>
            <button v-if="!p.available" type="button" class="aiov-link" @click="goSettings">去 AI 设置修复 →</button>
            <p class="aiov-muted">最后检查：{{ p.lastCheckedAt || p.lastCheckedNote }}</p>
            <details>
              <summary>模型清单（{{ p.modelCount }}）</summary>
              <p class="aiov-models">{{ p.models.join('、') || '未提供' }}</p>
            </details>
            <p class="aiov-muted">
              {{ p.referencedBy.length ? '当前被引用于：' + p.referencedBy.join(' / ') : '当前没有页面引用这个服务商。' }}
            </p>
          </article>
        </div>
      </section>

      <details class="aiov-card aiov-fold">
        <summary class="aiov-fold-summary">
          <div>
            <strong>实现与验收证据（开发者）</strong>
            <small>已上线 {{ data.registry.features.length }} 项，仍有 {{ data.registry.gaps.length }} 项边界未闭合；查看提交号、验收日期与限制。</small>
          </div>
          <span class="aiov-fold-hint">展开证据 →</span>
        </summary>
        <div class="aiov-fold-body">
        <div class="aiov-gap-box">
          <h4>仍未支持 / 仍存在（{{ data.registry.gaps.length }}）</h4>
          <ul>
            <li v-for="gap in data.registry.gaps" :key="gap.key">
              <span class="aiov-badge is-warn">{{ gap.state }}</span>
              <strong>{{ gap.title }}</strong>
              <span>{{ gap.detail }}</span>
            </li>
          </ul>
        </div>

        <div class="aiov-feature-grid">
          <article v-for="f in data.registry.features" :key="f.key" class="aiov-feature">
            <div class="aiov-feature-head">
              <span class="aiov-key">{{ f.key }}</span>
              <strong>{{ f.title }}</strong>
              <span class="aiov-badge is-ok">{{ f.stateLabel }}</span>
            </div>
            <p>{{ f.summary }}</p>
            <p class="aiov-evidence">{{ f.evidence }}</p>
            <div class="aiov-feature-meta">
              <span>验收 {{ f.evidenceDate }}</span>
              <span>代码 <code>{{ f.commit }}</code></span>
              <span v-if="f.docsCommit">记录 <code>{{ f.docsCommit }}</code></span>
            </div>
            <ul v-if="f.limits?.length" class="aiov-limits">
              <li v-for="lim in f.limits" :key="lim">{{ lim }}</li>
            </ul>
          </article>
        </div>
        </div>
      </details>

      <section class="aiov-card">
        <header class="aiov-card-head">
          <div>
            <h3>提示词分层</h3>
            <p>L0 固定安全护栏只读，L1 平台约定与 L2 业务模板可编辑；每次发送使用已确认快照，不在总览直接改。</p>
          </div>
          <el-button size="small" @click="goPrompts">查看提示词与版本 →</el-button>
        </header>
        <div class="aiov-layer-grid">
          <article v-for="layer in data.prompts.layers" :key="layer.layer" class="aiov-layer">
            <span class="aiov-key">{{ layer.layer }}</span>
            <strong>{{ layer.label }}</strong>
            <p>{{ layer.count }} 个 · {{ layer.editable ? '管理员可改' : '只读' }} · 已自定义 {{ layer.customCount }} · 使用中 {{ layer.inUseCount }}</p>
            <span class="aiov-muted">共 {{ layer.totalChars }} 字</span>
          </article>
        </div>
        <details class="aiov-prompt-list">
          <summary>查看 {{ data.prompts.items.length }} 个提示词注册项（版本 / 字数）</summary>
          <div class="aiov-prompt-rows">
            <div v-for="p in data.prompts.items" :key="p.key">
              <code>{{ p.key }}</code>
              <span>{{ p.title }}</span>
              <span>{{ p.layer }} · v{{ p.version }} · {{ p.chars }} 字</span>
              <span class="aiov-badge" :class="p.custom ? 'is-warn' : ''">{{ p.custom ? '已自定义' : '默认' }}</span>
            </div>
          </div>
        </details>
      </section>

      <section class="aiov-card">
        <header class="aiov-card-head">
          <div>
            <h3>最近报告任务 · S0–S6 可点入</h3>
            <p>取自 AiReportWorkflow 持久化状态。点击打开完整执行过程，失败/中断可在那里重试。</p>
          </div>
          <el-button size="small" @click="router.push('/report/ai')">打开 AI 报告 →</el-button>
        </header>
        <p v-if="!data.reports.recent.length" class="aiov-empty">还没有持久化的报告任务。</p>
        <ul v-else class="aiov-report-list">
          <li v-for="task in data.reports.recent" :key="task.taskId">
            <div class="aiov-report-main">
              <strong>{{ task.title }}</strong>
              <span class="aiov-badge" :class="task.status === 'done' ? 'is-ok' : (task.status === 'running' ? 'is-warn' : 'is-off')">{{ reportStateText(task.status) }}</span>
              <span v-if="task.retryable" class="aiov-badge is-warn">可重试</span>
            </div>
            <p class="aiov-muted">
              {{ task.createdAt || '未提供时间' }} · {{ task.reportKind || 'report' }} / {{ task.format || '未提供' }} · {{ task.stageKey || '—' }} {{ task.stageTitle || '' }}
              <template v-if="task.runId"> · run #{{ task.runId }}</template>
            </p>
            <p v-if="task.error" class="aiov-repair">{{ task.error }}</p>
            <button type="button" class="aiov-link" @click="openReport(task)">查看执行过程（S0–S6）→</button>
          </li>
        </ul>
      </section>
    </template>
  </section>
</template>

<style scoped>
.aiov { display:flex; flex-direction:column; gap:14px; min-width:0; }
.aiov-head, .aiov-card-head { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; flex-wrap:wrap; }
.aiov h2 { margin:0 0 4px; font-size:20px; }
.aiov h3 { margin:0 0 4px; font-size:16px; }
.aiov h4 { margin:0 0 8px; font-size:13px; }
.aiov p { margin:0; }
.aiov-head p, .aiov-card-head p, .aiov-muted { color:#64748b; font-size:12px; line-height:1.6; }
.aiov-generated { color:#64748b; font-size:12px; }
.aiov-loading, .aiov-empty { padding:24px; text-align:center; color:#64748b; }
.aiov-error { border:1px solid #fca5a5; background:#fef2f2; border-radius:10px; padding:14px; color:#991b1b; }
.aiov-actions { display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:10px; }
.aiov-action { display:flex; flex-direction:column; gap:3px; align-items:flex-start; text-align:left; border:1px solid #dbe3ee; border-radius:12px; padding:11px 13px; background:#fff; cursor:pointer; color:#0f172a; transition:border-color .15s, box-shadow .15s, transform .15s; }
.aiov-action:hover { border-color:#60a5fa; box-shadow:0 4px 14px -8px rgba(37,99,235,.45); transform:translateY(-1px); }
.aiov-action.is-primary { background:linear-gradient(135deg,#2563eb,#4f7cf7); border-color:#2563eb; color:#fff; }
.aiov-action strong { font-size:13px; }
.aiov-action span { font-size:11.5px; line-height:1.55; color:#64748b; }
.aiov-action.is-primary span { color:#dbeafe; }
.aiov-fold { padding:0; }
.aiov-fold-summary { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:14px 16px; cursor:pointer; list-style:none; }
.aiov-fold-summary::-webkit-details-marker { display:none; }
.aiov-fold-summary strong { font-size:15px; }
.aiov-fold-summary small { display:block; margin-top:3px; color:#64748b; font-size:12px; font-weight:400; }
.aiov-fold-hint { flex:0 0 auto; color:#2563eb; font-size:12px; }
.aiov-fold-body { padding:0 16px 16px; }
.aiov-status-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(280px,1fr)); gap:10px; }
.aiov-status { min-width:0; border:1px solid #e2e8f0; border-left:4px solid #64748b; border-radius:10px; padding:12px 14px; background:#fff; }
.aiov-status.is-ok { border-left-color:#16a34a; }
.aiov-status.is-off { border-left-color:#dc2626; }
.aiov-status.is-warn { border-left-color:#d97706; }
.aiov-status-label { display:block; color:#64748b; font-size:12px; margin-bottom:3px; }
.aiov-status strong { display:block; font-size:17px; overflow-wrap:anywhere; }
.aiov-status-sub { display:block; font-size:12px; color:#475569; margin-top:2px; overflow-wrap:anywhere; }
.aiov-status p { font-size:12px; color:#64748b; margin-top:5px; }
.aiov-repair { color:#b45309 !important; overflow-wrap:anywhere; }
.aiov-card { border:1px solid #e2e8f0; border-radius:12px; background:#fff; padding:16px; min-width:0; }
.aiov-flow { display:flex; align-items:stretch; gap:8px; flex-wrap:wrap; margin-top:12px; }
.aiov-node { flex:1 1 150px; min-width:0; text-align:left; border:1px solid #cbd5e1; background:#f8fafc; border-radius:10px; padding:10px; cursor:pointer; display:flex; flex-direction:column; gap:4px; }
.aiov-node:hover, .aiov-node:focus-visible { border-color:#2563eb; outline:none; }
.aiov-node.is-selected { box-shadow:0 0 0 2px #93c5fd; border-color:#2563eb; background:#eff6ff; }
.aiov-node.is-compact { flex:none; width:100%; }
.aiov-node-title { font-size:13px; font-weight:600; color:#0f172a; overflow-wrap:anywhere; }
.aiov-node-state { font-size:12px; font-weight:600; }
.aiov-node.is-ok .aiov-node-state { color:#15803d; }
.aiov-node.is-off .aiov-node-state { color:#b91c1c; }
.aiov-node-detail { font-size:11px; color:#64748b; line-height:1.5; overflow-wrap:anywhere; }
.aiov-arrow { display:flex; align-items:center; color:#94a3b8; font-size:20px; }
.aiov-branches { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:14px; margin-top:14px; }
.aiov-branch-list { display:flex; flex-direction:column; gap:7px; }
.aiov-node-detail-box { margin-top:12px; border:1px solid #bfdbfe; border-radius:10px; padding:12px; background:#eff6ff; }
.aiov-node-detail-box > div { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
.aiov-node-detail-box p { margin-top:5px; font-size:12px; color:#334155; }
.aiov-kicker { font-size:11px; color:#64748b; }
.aiov-badge { display:inline-block; border:1px solid #cbd5e1; border-radius:999px; padding:1px 8px; font-size:11px; line-height:1.7; white-space:nowrap; }
.aiov-badge.is-ok { color:#166534; background:#f0fdf4; border-color:#86efac; }
.aiov-badge.is-off { color:#991b1b; background:#fef2f2; border-color:#fca5a5; }
.aiov-badge.is-warn, .aiov-badge.is-default { color:#92400e; background:#fffbeb; border-color:#fcd34d; }
.aiov-link { border:0; background:none; color:#2563eb; padding:0; cursor:pointer; font-size:12px; width:max-content; }
.aiov-link:hover { text-decoration:underline; }
.aiov-provider-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:10px; margin-top:10px; }
.aiov-provider { border:1px solid #e2e8f0; border-radius:10px; padding:12px; min-width:0; }
.aiov-provider.is-disabled { background:#f1f5f9; border-style:dashed; }
.aiov-provider-head { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
.aiov-provider-line { font-size:12px; color:#334155; margin-top:6px; overflow-wrap:anywhere; }
.aiov-provider details { margin-top:8px; font-size:12px; }
.aiov-models { margin-top:5px; color:#475569; overflow-wrap:anywhere; }
.aiov-gap-box { margin-top:10px; border:1px solid #fcd34d; background:#fffbeb; border-radius:10px; padding:12px; }
.aiov-gap-box ul, .aiov-limits { margin:0; padding-left:18px; }
.aiov-gap-box li { font-size:12px; line-height:1.7; color:#713f12; overflow-wrap:anywhere; }
.aiov-gap-box li span:last-child { margin-left:5px; }
.aiov-feature-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:10px; margin-top:12px; }
.aiov-feature { border:1px solid #e2e8f0; border-radius:10px; padding:12px; min-width:0; }
.aiov-feature-head { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
.aiov-feature > p { margin-top:6px; font-size:12px; line-height:1.65; color:#475569; overflow-wrap:anywhere; }
.aiov-evidence { color:#334155 !important; }
.aiov-feature-meta { display:flex; flex-wrap:wrap; gap:5px 10px; margin-top:7px; color:#64748b; font-size:11px; }
.aiov-feature-meta code, .aiov-key { font-family:ui-monospace, SFMono-Regular, Menlo, monospace; }
.aiov-key { display:inline-block; padding:1px 6px; border-radius:4px; background:#e0e7ff; color:#3730a3; font-size:11px; }
.aiov-limits { margin-top:6px; font-size:12px; color:#92400e; }
.aiov-layer-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:10px; margin-top:10px; }
.aiov-layer { border:1px solid #e2e8f0; border-radius:10px; padding:10px; min-width:0; }
.aiov-layer strong { margin-left:6px; }
.aiov-layer p { margin-top:5px; font-size:12px; color:#475569; }
.aiov-prompt-list { margin-top:12px; font-size:12px; }
.aiov-prompt-list summary { cursor:pointer; color:#2563eb; }
.aiov-prompt-rows { display:flex; flex-direction:column; gap:5px; margin-top:8px; }
.aiov-prompt-rows > div { display:flex; gap:8px; flex-wrap:wrap; align-items:center; padding:5px 7px; border:1px solid #e2e8f0; border-radius:6px; }
.aiov-prompt-rows > div > span:nth-child(3) { color:#64748b; }
.aiov-report-list { list-style:none; padding:0; margin:10px 0 0; display:flex; flex-direction:column; gap:8px; }
.aiov-report-list li { border:1px solid #e2e8f0; border-radius:10px; padding:10px 12px; }
.aiov-report-main { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
.aiov-report-main strong { overflow-wrap:anywhere; }
@media (max-width: 900px) {
  .aiov-branches { grid-template-columns:1fr; }
  .aiov-arrow { display:none; }
  .aiov-status-grid { grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); }
  .aiov-actions { grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); }
  .aiov-feature-grid, .aiov-provider-grid { grid-template-columns:1fr; }
}
@media (max-width: 640px) {
  .aiov-head, .aiov-card-head { flex-direction:column; }
  .aiov-status-grid { grid-template-columns:1fr; }
}
</style>
