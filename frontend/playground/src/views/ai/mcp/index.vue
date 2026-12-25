<script lang="ts" setup>
import { computed, nextTick, onMounted, ref } from 'vue';

import { ElMessage } from 'element-plus';

import {
  aiPlatformApi,
  type AiOctopSyncLink,
  type AiOctopSyncStatus,
  type AiToolCatalog,
  type AiToolCatalogGroup,
  type AiToolCatalogTool,
  type AiToolTrialResult,
} from '#/api/ai/platform';

defineOptions({ name: 'AiMcpServer' });

const loading = ref(false);
const refreshing = ref(false);
const error = ref('');
const catalog = ref<AiToolCatalog | null>(null);
const query = ref('');
const activeKey = ref('all');
const searchInput = ref<HTMLInputElement | null>(null);
const resultsEl = ref<HTMLElement | null>(null);

const trialOpen = ref('');
const trialInput = ref<Record<string, string>>({});
const trialBusy = ref('');
const trialResults = ref<Record<string, AiToolTrialResult | undefined>>({});
const trialErrors = ref<Record<string, string>>({});

const syncStatus = ref<AiOctopSyncStatus | null>(null);
const syncLoading = ref(false);
const syncRunning = ref(false);
const syncError = ref('');

const GROUP_GLYPHS: Record<string, string> = {
  data: '▦', knowledge: '◇', hosts: '◉', workspace: '▤', documents: '▣',
  sandbox: '▶', web: '◎', memory: '◈', delegation: '⇢', schedule: '◷',
  write: '✎', interaction: '↔', gated: '⊘',
};

const VIEW_DEFS = [
  { key: 'all', label: '全部工具', glyph: '⌘', tone: 'blue', desc: '从全部能力组中查找；这里只展示当前账号真实可用的目录与限制。' },
  { key: 'available', label: '当前可用', glyph: '●', tone: 'green', desc: '权限、开关与运行前提都已就绪，可以直接在 AI 对话中使用。' },
  { key: 'approval', label: '需要审批', glyph: '!', tone: 'amber', desc: '写文件、执行代码或提交变更前会停在人工确认，不会静默执行。' },
  { key: 'trial', label: '可试运行', glyph: '▷', tone: 'violet', desc: '管理员可在本页用只读示例参数试运行，不绕过权限或审批。' },
  { key: 'unavailable', label: '当前不可用', glyph: '○', tone: 'gray', desc: '查看还缺什么权限、开关或运行前提，处理后即可使用。' },
];

const TASK_GUIDES = [
  { key: 'data', label: '看业务数据', hint: '项目进展、问题与数据集', glyph: '▦' },
  { key: 'knowledge', label: '查知识库', hint: '检索片段与引用来源', glyph: '◇' },
  { key: 'documents', label: '生成并交付文档', hint: 'Word、表格与报告', glyph: '▣' },
  { key: 'web', label: '联网研究', hint: '抓取网页与搜索', glyph: '◎' },
  { key: 'sandbox', label: '执行数据分析', hint: '隔离 Python 沙箱', glyph: '▶' },
  { key: 'memory', label: '查看长期记忆', hint: '自己的偏好与事实', glyph: '◈' },
];

const SYNC_ORDER: Record<string, number> = { library: 0, package: 1, expert_package: 2, agent: 3 };

const groupByKey = computed<Record<string, AiToolCatalogGroup>>(() => {
  const out: Record<string, AiToolCatalogGroup> = {};
  for (const item of catalog.value?.groups || []) out[item.key] = item;
  return out;
});

const groupLabel = (key: string) => groupByKey.value[key]?.label || key;
const groupGlyph = (key: string) => GROUP_GLYPHS[key] || '•';
const taskGuides = computed(() => TASK_GUIDES.filter((item) => Boolean(groupByKey.value[item.key])));

function matchesView(tool: AiToolCatalogTool, key = activeKey.value) {
  if (key === 'all') return true;
  if (key === 'available') return tool.available;
  if (key === 'approval') return tool.requiresApproval;
  if (key === 'trial') return tool.trialEligible;
  if (key === 'unavailable') return !tool.available;
  if (key.startsWith('group:')) return tool.group === key.slice(6);
  return true;
}

const viewOptions = computed(() => VIEW_DEFS.map((item) => ({
  ...item,
  count: (catalog.value?.tools || []).filter((tool) => matchesView(tool, item.key)).length,
})));

const syncMeta = computed(() => {
  const s = syncStatus.value;
  if (!s) return { label: '读取中', cls: 'idle', hint: '正在读取 Octop 联动状态' };
  if (!s.configured) return { label: '未配置同步', cls: 'off', hint: '后端尚未配置 Octop 连接密钥' };
  if (syncRunning.value || s.status === 'syncing') return { label: '正在同步', cls: 'busy', hint: '正在更新受管技能包与 MCP 连接' };
  if (s.status === 'error') return { label: '同步异常', cls: 'error', hint: s.message || '上次同步失败，请查看原因后重试' };
  if (s.pending > 0 || s.status === 'never') return { label: '待同步 ' + s.pending + ' 项', cls: 'warn', hint: 'Self 侧有更新，尚未写入 Octop' };
  if (s.status === 'success') return { label: '已同步', cls: 'ok', hint: 'Octop 正在使用最新镜像与连接' };
  return { label: '待同步', cls: 'warn', hint: '' };
});

const viewMeta = computed(() => {
  const key = activeKey.value;
  if (key.startsWith('group:')) {
    const group = groupByKey.value[key.slice(6)];
    return { title: group?.label || '工具分类', desc: group?.description || '' };
  }
  const def = VIEW_DEFS.find((item) => item.key === key);
  return { title: def?.label || '全部工具', desc: def?.desc || '' };
});

function searchText(tool: AiToolCatalogTool) {
  const relations = [
    ...(tool.relatedSkills || []), ...(tool.relatedPackages || []), ...(tool.relatedExperts || []),
  ].map((item) => [item.title, item.name, item.code].filter(Boolean).join(' ')).join(' ');
  const args = (tool.args || []).map((arg) => [arg.name, arg.description, arg.desc].filter(Boolean).join(' ')).join(' ');
  return [tool.name, tool.title, tool.description, tool.requiredPermission, tool.kind, groupLabel(tool.group), relations, args]
    .join(' ').toLowerCase();
}

const visibleTools = computed(() => {
  const q = query.value.trim().toLowerCase();
  return (catalog.value?.tools || []).filter((tool) => {
    if (!matchesView(tool)) return false;
    return !q || searchText(tool).includes(q);
  });
});

const visibleGroups = computed(() => (catalog.value?.groups || [])
  .map((group) => ({ ...group, tools: visibleTools.value.filter((tool) => tool.group === group.key) }))
  .filter((group) => group.tools.length > 0));

const searchActive = computed(() => Boolean(query.value.trim()));
const hasFilter = computed(() => searchActive.value || activeKey.value !== 'all');
const visibleCountText = computed(() => '显示 ' + visibleTools.value.length + ' / ' + (catalog.value?.tools.length || 0) + ' 个工具');

function selectView(key: string) {
  activeKey.value = key;
  void nextTick(() => resultsEl.value?.scrollTo({ top: 0, behavior: 'auto' }));
}
function clearSearch() {
  query.value = '';
  void nextTick(() => searchInput.value?.focus());
}
function clearFilters() {
  query.value = '';
  activeKey.value = 'all';
}
function focusSearch() {
  searchInput.value?.focus();
}
function stateText(tool: AiToolCatalogTool) {
  if (!tool.available) return '当前不可用';
  if (tool.requiresApproval) return '可用 · 需审批';
  return '当前可用';
}
function stateClass(tool: AiToolCatalogTool) {
  if (!tool.available) return 'is-off';
  return tool.requiresApproval ? 'is-warn' : 'is-ok';
}
function pretty(value: unknown) {
  try { return JSON.stringify(value ?? {}, null, 2); } catch { return String(value); }
}
function argLabel(arg: any) {
  return (arg.name || arg.key || '参数') + (arg.required ? '（必填）' : '');
}
function relationLabel(item: { code?: string; title?: string; name?: string; id: number }) {
  return item.title || item.name || item.code || ('#' + item.id);
}
function relationSummary(tool: AiToolCatalogTool) {
  const parts: string[] = [];
  if (tool.relatedSkills?.length) parts.push('技能 ' + tool.relatedSkills.length);
  if (tool.relatedPackages?.length) parts.push('技能包 ' + tool.relatedPackages.length);
  if (tool.relatedExperts?.length) parts.push('专家 ' + tool.relatedExperts.length);
  return parts.join(' · ');
}
async function copyExample(tool: AiToolCatalogTool) {
  try {
    await navigator.clipboard.writeText(pretty(tool.example || {}));
    ElMessage.success('已复制 ' + tool.name + ' 的调用示例');
  } catch {
    ElMessage.warning('浏览器未授权剪贴板，请展开参数后手动复制');
  }
}

function toggleTrial(tool: AiToolCatalogTool) {
  if (trialOpen.value === tool.name) { trialOpen.value = ''; return; }
  trialOpen.value = tool.name;
  if (trialInput.value[tool.name] === undefined) trialInput.value[tool.name] = pretty(tool.example || {});
}

async function runTrial(tool: AiToolCatalogTool) {
  if (!tool.trialEligible || trialBusy.value) return;
  let args: Record<string, unknown>;
  try {
    const parsed = JSON.parse(trialInput.value[tool.name] || '{}');
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('必须是 JSON 对象');
    args = parsed as Record<string, unknown>;
  } catch (e: any) {
    trialErrors.value[tool.name] = '参数不是合法 JSON 对象：' + (e?.message || String(e));
    return;
  }
  trialBusy.value = tool.name;
  trialErrors.value[tool.name] = '';
  trialResults.value[tool.name] = undefined;
  try {
    trialResults.value[tool.name] = await aiPlatformApi.trialTool({ name: tool.name, args });
  } catch (e: any) {
    trialErrors.value[tool.name] = e?.message || '试运行失败（权限、参数或服务异常）';
  } finally {
    trialBusy.value = '';
  }
}
function trialResultText(result: AiToolTrialResult | undefined) {
  if (!result) return '';
  if (result.result) {
    try { return JSON.stringify(JSON.parse(result.result), null, 2); } catch { return result.result; }
  }
  return '';
}

async function loadCatalog() {
  if (!catalog.value) loading.value = true;
  error.value = '';
  try {
    catalog.value = await aiPlatformApi.getToolCatalog();
  } catch (e: any) {
    error.value = e?.message || '工具目录加载失败';
  } finally {
    loading.value = false;
  }
}
async function loadSync() {
  if (!catalog.value?.viewer.isAdmin) return;
  syncLoading.value = true;
  try {
    syncStatus.value = await aiPlatformApi.getOctopSync();
    syncError.value = '';
  } catch (e: any) {
    syncError.value = e?.message || 'Octop 同步状态读取失败';
  } finally {
    syncLoading.value = false;
  }
}
async function refreshAll() {
  refreshing.value = true;
  try {
    await loadCatalog();
    if (catalog.value?.viewer.isAdmin) await loadSync();
  } finally {
    refreshing.value = false;
  }
}
async function runSync() {
  if (syncRunning.value || !syncStatus.value?.configured) return;
  syncRunning.value = true;
  syncError.value = '';
  try {
    syncStatus.value = await aiPlatformApi.runOctopSync();
    const count = syncStatus.value.summary?.matchedAgents ?? 0;
    ElMessage.success('已同步到 Octop：受管技能包与 MCP 连接已更新，并匹配 ' + count + ' 个专家智能体');
  } catch (e: any) {
    syncError.value = e?.message || '同步到 Octop 失败';
    await loadSync();
  } finally {
    syncRunning.value = false;
  }
}

const syncLinks = computed<AiOctopSyncLink[]>(() => [...(syncStatus.value?.links || [])]
  .sort((a, b) => (SYNC_ORDER[a.kind] ?? 9) - (SYNC_ORDER[b.kind] ?? 9) || a.id - b.id));
const connector = computed<Record<string, any> | null>(() => syncStatus.value?.connectorVerification?.connector || null);
const verified = computed(() => Boolean(syncStatus.value?.connectorVerification?.ok));
const syncMessage = computed(() => syncStatus.value?.message || '');
const lastSummary = computed<Record<string, any>>(() => syncStatus.value?.summary || {});
const token = computed(() => syncStatus.value?.token || null);

function syncLinkLabel(link: AiOctopSyncLink) {
  return link.kind === 'library' ? '共享技能库' : link.kind === 'package' ? '技能包' : link.kind === 'expert_package' ? '专家技能包' : link.kind === 'agent' ? '专家智能体' : link.kind;
}
function syncLinkKey(link: AiOctopSyncLink) {
  return link.kind === 'library' ? '全部共享启用技能' : link.localKey;
}
function syncLinkClass(status: string) {
  return status === 'synced' ? 'is-ok' : status === 'error' ? 'is-error' : status === 'retired' ? 'is-off' : 'is-warn';
}
function syncLinkStatus(status: string) {
  return status === 'synced' ? '已同步' : status === 'error' ? '异常' : status === 'retired' ? '已移除' : status;
}
function tokenScopeText() {
  return (token.value?.scopes || []).join(' · ') || '仅 MCP 只读端点';
}
function headerNamesText() {
  const names = connector.value?.headerNames || [];
  return names.length ? names.join(' / ') : '—';
}

onMounted(async () => {
  await loadCatalog();
  if (catalog.value?.viewer.isAdmin) await loadSync();
});
</script>

<template>
  <div class="aitc-page">
    <div class="aitc-shell">
      <header class="aitc-head">
        <div class="aitc-head-copy">
          <span class="aitc-eyebrow">AI 工具 · MCP 能力目录</span>
          <h1>找到合适的工具，再做下一步</h1>
          <p>左侧按用途分类，右侧查看当前账号真能用的能力、限制与调用方式。目录来自实时权限、开关与技能绑定。</p>
        </div>
        <div class="aitc-head-actions">
          <span class="aitc-viewer" v-if="catalog">{{ catalog.viewer.username }} · {{ catalog.viewer.isAdmin ? '管理员' : '个人账号' }}</span>
          <button class="aitc-btn" type="button" :disabled="refreshing" @click="refreshAll">
            {{ refreshing ? '刷新中…' : '刷新目录' }}
          </button>
        </div>
      </header>

      <div v-if="loading && !catalog" class="aitc-state">正在读取当前账号的真实工具能力…</div>
      <div v-else-if="error && !catalog" class="aitc-state aitc-error">
        <strong>工具目录加载失败</strong>
        <span>{{ error }}</span>
        <button class="aitc-btn" type="button" @click="refreshAll">重试</button>
      </div>

      <div v-else-if="catalog" class="aitc-layout">
        <aside class="aitc-side" aria-label="工具分类与筛选">
          <div class="aitc-side-scroll">
            <div class="aitc-side-title">
              <span>浏览与筛选</span>
              <button v-if="hasFilter" type="button" class="aitc-linkbtn" @click="clearFilters">重置</button>
            </div>

            <section class="aitc-side-section" aria-label="按可用状态筛选">
              <div class="aitc-side-label">按状态</div>
              <button
                v-for="item in viewOptions" :key="item.key" type="button" class="aitc-nav-item"
                :class="['tone-' + item.tone, { 'is-active': activeKey === item.key }]"
                @click="selectView(item.key)"
              >
                <span class="aitc-nav-glyph">{{ item.glyph }}</span>
                <span class="aitc-nav-text">{{ item.label }}</span>
                <span class="aitc-nav-count">{{ item.count }}</span>
              </button>
            </section>

            <section class="aitc-side-section" aria-label="按用途分类">
              <div class="aitc-side-label">按用途</div>
              <button
                v-for="group in catalog.groups" :key="group.key" type="button" class="aitc-nav-item is-group"
                :class="{ 'is-active': activeKey === ('group:' + group.key) }"
                @click="selectView('group:' + group.key)"
              >
                <span class="aitc-nav-glyph">{{ groupGlyph(group.key) }}</span>
                <span class="aitc-nav-text">{{ group.label }}</span>
                <span class="aitc-nav-count">{{ group.available }}/{{ group.total }}</span>
              </button>
            </section>

            <section v-if="catalog.viewer.isAdmin" class="aitc-side-section" aria-label="Octop 同步">
              <div class="aitc-side-label">跨应用联动</div>
              <button
                type="button" class="aitc-nav-item is-sync"
                :class="{ 'is-active': activeKey === 'octop' }" @click="selectView('octop')"
              >
                <span class="aitc-sync-dot" :class="'is-' + syncMeta.cls"></span>
                <span class="aitc-nav-text">Octop 同步</span>
                <span class="aitc-nav-count">{{ syncMeta.label }}</span>
              </button>
            </section>

            <div class="aitc-side-help">
              <strong>怎么用？</strong>
              <p>先在左侧选一个用途，或在右侧搜索工具名 / 描述。卡片上的「需审批」会在执行前请你确认；波浪标记是可试运行的只读工具。</p>
            </div>
          </div>
        </aside>

        <main class="aitc-main">
          <template v-if="activeKey !== 'octop'">
            <div class="aitc-main-head">
              <div>
                <h2>{{ viewMeta.title }}</h2>
                <p>{{ viewMeta.desc }}</p>
              </div>
              <div class="aitc-head-stats">
                <span class="aitc-head-stat is-green"><b>{{ catalog.metrics.available }}</b> 可用</span>
                <span class="aitc-head-stat is-amber"><b>{{ catalog.metrics.needsApproval }}</b> 需审批</span>
                <span class="aitc-head-stat is-violet"><b>{{ catalog.metrics.trialReady }}</b> 可试运行</span>
                <span class="aitc-head-stat is-gray"><b>{{ catalog.metrics.unavailable }}</b> 不可用</span>
              </div>
            </div>

            <div class="aitc-toolbar">
              <label class="aitc-search">
                <span class="aitc-search-icon">⌕</span>
                <input
                  ref="searchInput" v-model="query" type="search" autocomplete="off"
                  placeholder="搜索工具名、用途、权限或技能（例如：知识库、生成文档、审批）…"
                  aria-label="搜索工具"
                />
                <button v-if="query" type="button" class="aitc-search-clear" @click="clearSearch">清空</button>
              </label>
              <span class="aitc-count">{{ visibleCountText }}</span>
            </div>

            <div v-if="error" class="aitc-inline-error">{{ error }}</div>

            <div ref="resultsEl" class="aitc-results" aria-live="polite">
              <section v-if="activeKey === 'all' && !searchActive && taskGuides.length" class="aitc-guides" aria-label="按任务快速开始">
                <div class="aitc-guides-title">我想做什么？</div>
                <div class="aitc-guide-grid">
                  <button v-for="item in taskGuides" :key="item.key" type="button" class="aitc-guide" @click="selectView('group:' + item.key)">
                    <span class="aitc-guide-glyph">{{ item.glyph }}</span>
                    <span><strong>{{ item.label }}</strong><small>{{ item.hint }}</small></span>
                    <span class="aitc-guide-arrow">→</span>
                  </button>
                </div>
              </section>

              <div v-if="!visibleGroups.length" class="aitc-empty">
                <div class="aitc-empty-glyph">⌕</div>
                <strong>没有找到匹配的工具</strong>
                <p v-if="searchActive">试试更短的关键词，例如「知识」「文档」「数据」或工具英文名。</p>
                <p v-else>当前筛选下没有工具，可以查看全部工具或切换其他分类。</p>
                <div class="aitc-empty-actions">
                  <button type="button" class="aitc-btn" @click="clearFilters">查看全部工具</button>
                  <button type="button" class="aitc-btn is-primary" @click="focusSearch">聚焦搜索</button>
                </div>
              </div>

              <section v-for="group in visibleGroups" :key="group.key" class="aitc-group" :aria-label="group.label">
                <header class="aitc-group-head">
                  <div class="aitc-group-title">
                    <span class="aitc-group-glyph">{{ groupGlyph(group.key) }}</span>
                    <div><h3>{{ group.label }}</h3><p>{{ group.description }}</p></div>
                  </div>
                  <span class="aitc-group-meta">当前可用 {{ group.available }} / {{ group.total }}</span>
                </header>

                <div class="aitc-tools">
                  <article v-for="tool in group.tools" :key="tool.name" class="aitc-tool" :class="{ 'is-unavailable': !tool.available }">
                    <div class="aitc-tool-head">
                      <span class="aitc-tool-glyph" :class="stateClass(tool)">{{ tool.isWrite ? '✎' : tool.interactive ? '↔' : GROUP_GLYPHS[tool.group] || '•' }}</span>
                      <div class="aitc-tool-title">
                        <h4>{{ tool.title }}</h4>
                        <code>{{ tool.name }}</code>
                      </div>
                      <span class="aitc-state-pill" :class="stateClass(tool)">{{ stateText(tool) }}</span>
                    </div>
                    <p class="aitc-tool-desc">{{ tool.description }}</p>
                    <div class="aitc-tags">
                      <span v-if="tool.isWrite" class="aitc-tag is-write">写操作</span>
                      <span v-if="tool.requiresApproval" class="aitc-tag is-amber">需人工审批</span>
                      <span v-if="tool.interactive" class="aitc-tag is-violet">需要你回答</span>
                      <span v-if="tool.trialEligible" class="aitc-tag is-green">可只读试运行</span>
                      <span v-if="tool.requiredPermission" class="aitc-tag">权限 {{ tool.requiredPermission }}</span>
                    </div>
                    <p v-if="!tool.available && tool.availabilityReason" class="aitc-reason is-warn">{{ tool.availabilityReason }}</p>
                    <details v-if="tool.relatedSkills?.length || tool.relatedPackages?.length || tool.relatedExperts?.length" class="aitc-relations">
                      <summary>关联 {{ relationSummary(tool) }}</summary>
                      <div class="aitc-related">
                        <div v-if="tool.relatedSkills?.length"><b>相关技能</b><span v-for="item in tool.relatedSkills" :key="'s' + item.id">{{ relationLabel(item) }}</span></div>
                        <div v-if="tool.relatedPackages?.length"><b>技能包</b><span v-for="item in tool.relatedPackages" :key="'p' + item.id">{{ relationLabel(item) }}</span></div>
                        <div v-if="tool.relatedExperts?.length"><b>专家</b><span v-for="item in tool.relatedExperts" :key="'e' + item.id">{{ relationLabel(item) }}</span></div>
                      </div>
                    </details>
                    <div class="aitc-tool-actions">
                      <details class="aitc-details">
                        <summary>参数与调用示例（{{ tool.args?.length || 0 }} 项）</summary>
                        <div class="aitc-details-body">
                          <div v-if="tool.args?.length" class="aitc-args">
                            <div v-for="arg in tool.args" :key="arg.name || String(arg.key || 'arg')" class="aitc-arg">
                              <code>{{ argLabel(arg) }}</code><span>{{ arg.description || arg.desc || '—' }}</span>
                              <em v-if="arg.type || arg.enum || arg.enums">{{ arg.type || '' }}{{ (arg.enum || arg.enums || []).length ? ' · ' + (arg.enum || arg.enums || []).join(' / ') : '' }}</em>
                            </div>
                          </div>
                          <div v-else class="aitc-noargs">此工具不需要参数。</div>
                          <pre class="aitc-code">{{ pretty(tool.example || {}) }}</pre>
                          <button type="button" class="aitc-btn is-small" @click="copyExample(tool)">复制调用示例</button>
                        </div>
                      </details>
                      <button v-if="tool.trialEligible" type="button" class="aitc-btn is-small is-primary" @click="toggleTrial(tool)">
                        {{ trialOpen === tool.name ? '收起试运行' : '只读试运行' }}
                      </button>
                    </div>
                    <div v-if="tool.trialEligible && trialOpen === tool.name" class="aitc-trial">
                      <div class="aitc-trial-head"><strong>试运行参数 JSON</strong><span>使用你当前账号的真实权限与配额，不会自动批准写操作。</span></div>
                      <textarea v-model="trialInput[tool.name]" rows="5" spellcheck="false" :aria-label="tool.name + ' 试运行参数'"></textarea>
                      <div class="aitc-trial-actions">
                        <button type="button" class="aitc-btn is-small is-primary" :disabled="trialBusy === tool.name" @click="runTrial(tool)">{{ trialBusy === tool.name ? '执行中…' : '执行只读试运行' }}</button>
                        <span v-if="tool.trialReason" class="aitc-trial-note">{{ tool.trialReason }}</span>
                      </div>
                      <div v-if="trialErrors[tool.name]" class="aitc-trial-error">{{ trialErrors[tool.name] }}</div>
                      <div v-if="trialResults[tool.name]" class="aitc-trial-result" :class="{ 'is-failed': !trialResults[tool.name]?.ok }">
                        <div><strong>{{ trialResults[tool.name]?.ok ? '试运行成功' : '试运行未通过' }}</strong><span>{{ trialResults[tool.name]?.durationMs }} ms</span></div>
                        <p v-if="trialResults[tool.name]?.error">{{ trialResults[tool.name]?.error }}</p>
                        <pre v-if="trialResultText(trialResults[tool.name])" class="aitc-code">{{ trialResultText(trialResults[tool.name]) }}</pre>
                      </div>
                    </div>
                  </article>
                </div>
              </section>

              <footer v-if="catalog.sources" class="aitc-sources">
                <p>{{ catalog.sources.notice }}</p>
                <details><summary>目录来源与判定口径</summary>
                  <ul><li>{{ catalog.sources.definitions }}</li><li>{{ catalog.sources.availability }}</li><li>{{ catalog.sources.bindings }}</li></ul>
                </details>
                <span>生成时间：{{ catalog.generatedAt }}</span>
              </footer>
            </div>
          </template>

          <section v-else class="aitc-sync-panel" aria-label="Octop 同步">
            <div class="aitc-sync-top">
              <div>
                <span class="aitc-eyebrow">Cross-app sync</span>
                <h2>Octop 同步与 MCP 连接</h2>
                <p>Self 是技能与技能包的源。同步只更新受管资源，保留 Octop 原有第三方技能包、专家与其他绑定。</p>
              </div>
              <div class="aitc-sync-actions">
                <button type="button" class="aitc-btn" :disabled="syncLoading" @click="loadSync">{{ syncLoading ? '读取中…' : '刷新状态' }}</button>
                <button type="button" class="aitc-btn is-primary" :disabled="syncRunning || !syncStatus?.configured" @click="runSync">
                  {{ syncRunning ? '正在同步…' : '立即同步到 Octop' }}
                </button>
              </div>
            </div>

            <div v-if="syncError" class="aitc-inline-error"><strong>操作失败</strong> {{ syncError }}</div>

            <div v-if="syncLoading && !syncStatus" class="aitc-state aitc-sync-state">正在读取同步状态…</div>
            <div v-else-if="!syncStatus" class="aitc-state aitc-sync-state">
              <strong>暂时无法读取同步状态</strong>
              <span>请点击右上角「刷新状态」重试。</span>
            </div>
            <div v-else class="aitc-sync-scroll">
              <div class="aitc-sync-banner" :class="'is-' + syncMeta.cls">
                <div class="aitc-sync-badge"><span class="aitc-sync-dot" :class="'is-' + syncMeta.cls"></span>{{ syncMeta.label }}</div>
                <div>
                  <strong>{{ syncMessage || syncMeta.hint }}</strong>
                  <p v-if="syncStatus.lastSuccessAt">上次成功：{{ syncStatus.lastSuccessAt }}<template v-if="syncStatus.lastAttemptAt"> · 最近尝试：{{ syncStatus.lastAttemptAt }}</template></p>
                  <p v-else-if="syncStatus.lastAttemptAt">最近尝试：{{ syncStatus.lastAttemptAt }}，还没有成功记录。</p>
                  <p v-if="syncStatus.message && syncMeta.label !== '同步异常'" class="aitc-sync-sub">{{ syncMeta.hint }}</p>
                </div>
                <span v-if="syncStatus.pending > 0" class="aitc-sync-pending">{{ syncStatus.pending }} 项待同步</span>
              </div>

              <div v-if="!syncStatus.configured" class="aitc-callout is-warn">
                后端尚未配置 Octop 连接所需的密钥。配置完成后，管理员可在这里发起同步；此时不会展示或传输任何凭据。
              </div>
              <div v-else-if="!syncStatus.autoSync" class="aitc-callout">
                已配置手动同步。创建/更新技能、技能包或专家技能绑定后，请点击「立即同步到 Octop」。
              </div>
              <div v-else class="aitc-callout is-ok">
                自动同步已开启：Self 侧技能、技能包与专家绑定更新后会安排后台同步；也可以随时在这里手动立即同步。
              </div>

              <div class="aitc-sync-metrics">
                <article class="aitc-sync-metric">
                  <span>共享且启用的技能</span><strong>{{ syncStatus.local.sharedEnabledSkills }}</strong>
                  <small>来自 Self 当前全部技能（共 {{ syncStatus.local.totalSkills }} 个）</small>
                </article>
                <article class="aitc-sync-metric">
                  <span>将镜像的受管包</span><strong>{{ syncStatus.local.desiredPackages }}</strong>
                  <small>共享技能库 + {{ syncStatus.local.enabledPackages }} 个启用技能包 + 专家有效技能包</small>
                </article>
                <article class="aitc-sync-metric">
                  <span>匹配的专家智能体</span><strong>{{ lastSummary.matchedAgents ?? '—' }}</strong>
                  <small>启用专家 {{ syncStatus.local.enabledExperts }} / {{ syncStatus.local.experts }}，按 expert_source 匹配</small>
                </article>
                <article class="aitc-sync-metric">
                  <span>最新 MCP 工具数</span><strong>{{ syncStatus.connectorVerification?.toolCount ?? lastSummary.mcpToolCount ?? '—' }}</strong>
                  <small>Octop 通过专用只读令牌连接 Self MCP 端点</small>
                </article>
              </div>

              <div v-if="syncStatus.pendingItems?.length" class="aitc-sync-card">
                <div class="aitc-sync-card-head"><h3>待同步项目</h3><span>{{ syncStatus.pending }} 项</span></div>
                <ul class="aitc-pending-list"><li v-for="item in syncStatus.pendingItems" :key="item">{{ item }}</li></ul>
              </div>

              <div class="aitc-sync-grid">
                <section class="aitc-sync-card">
                  <div class="aitc-sync-card-head"><h3>MCP 连接器</h3><span class="aitc-state-pill" :class="verified ? 'is-ok' : 'is-warn'">{{ verified ? '连接已验证' : '尚未验证' }}</span></div>
                  <p class="aitc-card-lead">自控工作记录数据 <code>self_controlled</code></p>
                  <dl class="aitc-kv">
                    <div><dt>地址</dt><dd>{{ connector?.url || '—' }}</dd></div>
                    <div><dt>传输</dt><dd>{{ connector?.transport || 'streamable_http' }}</dd></div>
                    <div><dt>凭据请求头</dt><dd>{{ headerNamesText() }}<em v-if="connector?.hasAuthorization === false">（还需同步修复）</em></dd></div>
                    <div><dt>启用状态</dt><dd>{{ connector?.found ? (connector?.enabled ? '已启用' : '已停用') : '未找到连接器' }}</dd></div>
                    <div><dt>最近验证</dt><dd>{{ verified ? '通过 · HTTP ' + (syncStatus.connectorVerification?.statusCode || 200) + ' · ' + (syncStatus.connectorVerification?.toolCount ?? 0) + ' 个工具' : '等待同步与验证' }}</dd></div>
                  </dl>
                  <p v-if="syncStatus.token?.exists" class="aitc-token-note">专用令牌 <code>{{ syncStatus.token.hint || '已配置' }}</code> · 范围 {{ tokenScopeText() }} · {{ syncStatus.token.enabled ? '有效' : '已停用' }}<template v-if="syncStatus.token.lastUsedAt"> · 最近使用 {{ syncStatus.token.lastUsedAt }}</template></p>
                </section>

                <section class="aitc-sync-card">
                  <div class="aitc-sync-card-head"><h3>同步规则与边界</h3></div>
                  <ul class="aitc-rules">
                    <li><b>共享启用技能</b>汇入「Self · 共享技能库」，更换内容会更新同名受管技能。</li>
                    <li><b>Self 技能包</b>镜像为独立的「Self · …」受管包，并镜像到绑定该包的专家。</li>
                    <li><b>专家技能</b>按 Self 当前生效的技能生成专家包，保留 Octop 原有的第三方包绑定。</li>
                    <li><b>MCP 连接</b>由同步服务写入新的 Authorization 并移除旧 X-MCP-Key；令牌只在 Self 哈希保存，在 Octop 侧加密保存。</li>
                    <li>仅删除本服务创建的受管包中不再需要的 <code>sc-</code> 技能；第三方技能与无关智能体保持不动。</li>
                  </ul>
                </section>
              </div>

              <section class="aitc-sync-card">
                <div class="aitc-sync-card-head"><h3>受管资源与同步链接</h3><span>{{ syncLinks.length }} 条</span></div>
                <div v-if="!syncLinks.length" class="aitc-sync-empty">还没有同步链接。点击「立即同步到 Octop」后，这里会显示受管技能包与专家智能体的映射。</div>
                <div v-else class="aitc-link-list">
                  <div v-for="link in syncLinks" :key="link.id" class="aitc-link-row">
                    <span class="aitc-link-kind" :class="'kind-' + link.kind">{{ syncLinkLabel(link) }}</span>
                    <div class="aitc-link-main">
                      <strong>{{ syncLinkKey(link) }}</strong>
                      <small>远端 {{ link.remoteName || link.remoteId || '—' }} · {{ link.localHash ? '源指纹 ' + link.localHash.slice(0, 10) : '未同步内容' }}</small>
                    </div>
                    <span class="aitc-state-pill" :class="syncLinkClass(link.status)">{{ syncLinkStatus(link.status) }}</span>
                    <span class="aitc-link-time">{{ link.lastSyncedAt || '—' }}</span>
                    <span v-if="link.error" class="aitc-link-error">{{ link.error }}</span>
                  </div>
                </div>
              </section>

              <p class="aitc-foot-note">联动只负责把 Self 的共享能力镜像到 Octop 并恢复受控 MCP 连接。不会把任何 API Key、JWT、数据库内容或用户私有文件发送到 Octop。</p>
            </div>
          </section>
        </main>
      </div>
    </div>
  </div>
</template>

<style scoped>
.aitc-page {
  box-sizing: border-box;
  height: calc(100dvh - 88px);
  overflow: hidden;
  padding: 16px 18px 0;
  background: var(--el-bg-color-page, #f5f7fa);
  color: var(--el-text-color-primary);
}
.aitc-shell { display: flex; flex-direction: column; height: 100%; min-height: 0; gap: 12px; }
.aitc-head { display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; flex-wrap: wrap; flex-shrink: 0; }
.aitc-eyebrow { display: inline-block; font-size: 11px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--el-color-primary); margin-bottom: 4px; }
.aitc-head h1 { margin: 0; font-size: 22px; letter-spacing: -.02em; line-height: 1.35; }
.aitc-head p { margin: 4px 0 0; max-width: 860px; color: var(--el-text-color-secondary); font-size: 13px; line-height: 1.6; }
.aitc-head-actions { display: flex; align-items: center; gap: 10px; padding-bottom: 3px; }
.aitc-viewer { font-size: 12px; color: var(--el-text-color-secondary); }
.aitc-btn { border: 1px solid var(--el-border-color); background: var(--el-bg-color); color: var(--el-text-color-regular); border-radius: 9px; padding: 7px 12px; font-size: 13px; cursor: pointer; transition: all .15s; white-space: nowrap; }
.aitc-btn:hover:not(:disabled) { border-color: var(--el-color-primary-light-5); color: var(--el-color-primary); }
.aitc-btn:disabled { opacity: .55; cursor: not-allowed; }
.aitc-btn.is-primary { background: var(--el-color-primary); border-color: var(--el-color-primary); color: #fff; }
.aitc-btn.is-primary:hover:not(:disabled) { background: var(--el-color-primary-light-3); color: #fff; }
.aitc-btn.is-small { padding: 5px 9px; font-size: 12px; border-radius: 8px; }
.aitc-linkbtn { border: 0; background: transparent; color: var(--el-color-primary); cursor: pointer; font-size: 12px; padding: 0; }
.aitc-state { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; padding: 64px 20px; color: var(--el-text-color-secondary); font-size: 13px; border: 1px dashed var(--el-border-color); border-radius: 16px; background: var(--el-bg-color); }
.aitc-state.aitc-error { color: var(--el-color-danger); }
.aitc-state .aitc-btn { align-self: center; }
.aitc-layout { display: grid; grid-template-columns: 236px minmax(0, 1fr); gap: 14px; min-height: 0; flex: 1; padding-bottom: 16px; }
.aitc-side { min-height: 0; min-width: 0; overflow: hidden; background: var(--el-bg-color); border: 1px solid var(--el-border-color-lighter); border-radius: 16px; box-shadow: 0 1px 3px rgb(15 23 42 / 4%); }
.aitc-side-scroll { height: 100%; overflow-y: auto; overscroll-behavior: contain; padding: 13px 10px 16px; box-sizing: border-box; }
.aitc-side-title { display: flex; align-items: center; justify-content: space-between; padding: 0 5px 10px; font-weight: 700; font-size: 14px; }
.aitc-side-section + .aitc-side-section { margin-top: 14px; }
.aitc-side-label { padding: 0 6px 6px; font-size: 11px; font-weight: 700; letter-spacing: .05em; color: var(--el-text-color-secondary); }
.aitc-nav-item { width: 100%; border: 0; background: transparent; border-radius: 10px; display: flex; align-items: center; gap: 8px; padding: 7px 8px; margin: 1px 0; color: var(--el-text-color-regular); font-size: 13px; line-height: 1.4; text-align: left; cursor: pointer; transition: background .12s; }
.aitc-nav-item:hover { background: var(--el-fill-color-light); }
.aitc-nav-item.is-active { background: var(--el-color-primary-light-9); color: var(--el-color-primary); font-weight: 700; }
.aitc-nav-glyph { flex: 0 0 23px; width: 23px; height: 23px; display: inline-flex; align-items: center; justify-content: center; border-radius: 7px; font-size: 13px; background: var(--el-fill-color-light); color: var(--el-text-color-secondary); }
.aitc-nav-item.is-active .aitc-nav-glyph { background: var(--el-color-primary-light-7); color: var(--el-color-primary); }
.aitc-nav-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.aitc-nav-count { margin-left: auto; padding-left: 5px; font-size: 11px; font-weight: 500; color: var(--el-text-color-secondary); white-space: nowrap; }
.aitc-nav-item.is-active .aitc-nav-count { color: var(--el-color-primary); }
.aitc-nav-item.is-sync .aitc-nav-count { font-size: 10px; }
.aitc-side-help { margin: 18px 4px 0; padding: 11px; border-radius: 11px; background: var(--el-fill-color-lighter); color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.65; }
.aitc-side-help strong { color: var(--el-text-color-regular); }
.aitc-side-help p { margin: 4px 0 0; }
.aitc-sync-dot { display: inline-block; flex: 0 0 8px; width: 8px; height: 8px; border-radius: 50%; background: var(--el-color-info); margin: 0 8px; }
.aitc-sync-dot.is-ok { background: var(--el-color-success); }
.aitc-sync-dot.is-warn { background: var(--el-color-warning); }
.aitc-sync-dot.is-error { background: var(--el-color-danger); }
.aitc-sync-dot.is-busy { background: var(--el-color-primary); animation: pulse 1.2s ease-in-out infinite; }
.aitc-sync-dot.is-idle { background: var(--el-color-info-light-3); }
.aitc-sync-dot.is-off { background: var(--el-color-info-light-3); }
.aitc-main { min-width: 0; min-height: 0; display: flex; flex-direction: column; gap: 10px; }
.aitc-main-head { display: flex; justify-content: space-between; align-items: flex-end; gap: 12px; flex-wrap: wrap; flex-shrink: 0; }
.aitc-main-head h2 { margin: 0; font-size: 19px; line-height: 1.4; }
.aitc-main-head p { margin: 3px 0 0; font-size: 12.5px; color: var(--el-text-color-secondary); line-height: 1.5; }
.aitc-head-stats { display: flex; gap: 6px; flex-wrap: wrap; }
.aitc-head-stat { display: inline-flex; align-items: center; gap: 4px; border-radius: 999px; padding: 4px 9px; font-size: 11px; background: var(--el-fill-color-light); color: var(--el-text-color-secondary); white-space: nowrap; }
.aitc-head-stat b { font-size: 12px; color: var(--el-text-color-primary); }
.aitc-head-stat.is-green b { color: var(--el-color-success); }
.aitc-head-stat.is-amber b { color: var(--el-color-warning-dark-2); }
.aitc-head-stat.is-violet b { color: var(--el-color-primary); }
.aitc-toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; flex-shrink: 0; }
.aitc-search { flex: 1; min-width: 240px; display: flex; align-items: center; gap: 7px; height: 38px; padding: 0 11px; border-radius: 11px; border: 1px solid var(--el-border-color); background: var(--el-bg-color); box-sizing: border-box; }
.aitc-search:focus-within { border-color: var(--el-color-primary); box-shadow: 0 0 0 2px var(--el-color-primary-light-8); }
.aitc-search-icon { font-size: 20px; line-height: 1; color: var(--el-text-color-secondary); }
.aitc-search input { flex: 1; min-width: 0; border: 0; outline: 0; background: transparent; color: var(--el-text-color-primary); font-size: 13px; }
.aitc-search input::placeholder { color: var(--el-text-color-placeholder); }
.aitc-search-clear { border: 0; background: transparent; color: var(--el-color-primary); cursor: pointer; font-size: 12px; }
.aitc-count { color: var(--el-text-color-secondary); font-size: 12px; white-space: nowrap; }
.aitc-inline-error { border-radius: 10px; border: 1px solid var(--el-color-danger-light-5); background: var(--el-color-danger-light-9); color: var(--el-color-danger-dark-2); padding: 8px 12px; font-size: 12px; }
.aitc-results { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 0 5px 18px 1px; }
.aitc-guides { margin-bottom: 14px; padding: 12px 13px 13px; border-radius: 14px; border: 1px solid var(--el-color-primary-light-8); background: linear-gradient(135deg, var(--el-color-primary-light-9), var(--el-bg-color) 66%); }
.aitc-guides-title { margin-bottom: 8px; font-size: 12px; font-weight: 700; color: var(--el-color-primary); }
.aitc-guide-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 7px; }
.aitc-guide { border: 1px solid var(--el-border-color-lighter); border-radius: 10px; background: var(--el-bg-color); padding: 8px 9px; display: flex; align-items: center; gap: 8px; text-align: left; cursor: pointer; color: var(--el-text-color-primary); transition: all .14s; }
.aitc-guide:hover { border-color: var(--el-color-primary-light-5); transform: translateY(-1px); box-shadow: 0 4px 12px rgb(15 23 42 / 6%); }
.aitc-guide-glyph { flex: 0 0 28px; height: 28px; display: inline-flex; align-items: center; justify-content: center; border-radius: 8px; background: var(--el-color-primary-light-8); color: var(--el-color-primary); font-size: 14px; }
.aitc-guide strong { display: block; font-size: 12px; line-height: 1.4; }
.aitc-guide small { display: block; margin-top: 1px; font-size: 10.5px; color: var(--el-text-color-secondary); }
.aitc-guide-arrow { margin-left: auto; color: var(--el-color-primary); font-size: 14px; }
.aitc-group + .aitc-group { margin-top: 16px; }
.aitc-group-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 8px; }
.aitc-group-title { display: flex; align-items: flex-start; gap: 9px; min-width: 0; }
.aitc-group-glyph { flex: 0 0 33px; width: 33px; height: 33px; display: inline-flex; align-items: center; justify-content: center; border-radius: 10px; background: var(--el-color-primary-light-9); color: var(--el-color-primary); font-size: 16px; }
.aitc-group-head h3 { margin: 0; font-size: 15px; line-height: 1.5; }
.aitc-group-head p { margin: 0; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.55; }
.aitc-group-meta { flex-shrink: 0; font-size: 11px; color: var(--el-text-color-secondary); padding-top: 4px; }
.aitc-tools { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 11px; align-items: start; }
.aitc-tool { display: flex; flex-direction: column; gap: 8px; min-width: 0; padding: 13px; border: 1px solid var(--el-border-color-lighter); border-radius: 14px; background: var(--el-bg-color); transition: border-color .14s, box-shadow .14s; }
.aitc-tool:hover { border-color: var(--el-color-primary-light-7); box-shadow: 0 4px 15px rgb(15 23 42 / 5%); }
.aitc-tool.is-unavailable { background: var(--el-fill-color-lighter); }
.aitc-tool-head { display: flex; align-items: flex-start; gap: 8px; }
.aitc-tool-glyph { flex: 0 0 30px; width: 30px; height: 30px; display: inline-flex; align-items: center; justify-content: center; border-radius: 9px; font-size: 14px; background: var(--el-fill-color-light); color: var(--el-text-color-secondary); }
.aitc-tool-glyph.is-ok { color: var(--el-color-success-dark-2); background: var(--el-color-success-light-9); }
.aitc-tool-glyph.is-warn { color: var(--el-color-warning-dark-2); background: var(--el-color-warning-light-9); }
.aitc-tool-title { flex: 1; min-width: 0; }
.aitc-tool-title h4 { margin: 0; font-size: 13.5px; line-height: 1.45; font-weight: 700; }
.aitc-tool-title code { display: block; margin-top: 1px; color: var(--el-text-color-secondary); font-size: 11px; overflow-wrap: anywhere; }
.aitc-state-pill { flex-shrink: 0; display: inline-block; border-radius: 999px; padding: 3px 7px; font-size: 10.5px; line-height: 1.45; white-space: nowrap; background: var(--el-fill-color-light); color: var(--el-text-color-secondary); }
.aitc-state-pill.is-ok { background: var(--el-color-success-light-9); color: var(--el-color-success-dark-2); }
.aitc-state-pill.is-warn { background: var(--el-color-warning-light-9); color: var(--el-color-warning-dark-2); }
.aitc-state-pill.is-off { background: var(--el-fill-color); color: var(--el-text-color-secondary); }
.aitc-state-pill.is-error { background: var(--el-color-danger-light-9); color: var(--el-color-danger-dark-2); }
.aitc-tool-desc { margin: 0; color: var(--el-text-color-regular); font-size: 12.5px; line-height: 1.6; }
.aitc-tags { display: flex; flex-wrap: wrap; gap: 4px; }
.aitc-tag { display: inline-block; border-radius: 5px; padding: 2px 5px; font-size: 10.5px; line-height: 1.5; background: var(--el-fill-color-light); color: var(--el-text-color-secondary); word-break: break-all; }
.aitc-tag.is-write { background: var(--el-color-danger-light-9); color: var(--el-color-danger-dark-2); }
.aitc-tag.is-amber { background: var(--el-color-warning-light-9); color: var(--el-color-warning-dark-2); }
.aitc-tag.is-violet { background: var(--el-color-primary-light-9); color: var(--el-color-primary); }
.aitc-tag.is-green { background: var(--el-color-success-light-9); color: var(--el-color-success-dark-2); }
.aitc-reason { margin: 0; font-size: 11.5px; line-height: 1.55; color: var(--el-text-color-secondary); }
.aitc-reason.is-warn { color: var(--el-color-warning-dark-2); }
.aitc-relations { border-top: 1px dashed var(--el-border-color-lighter); padding-top: 7px; }
.aitc-relations summary { cursor: pointer; font-size: 10.5px; font-weight: 600; color: var(--el-text-color-secondary); user-select: none; }
.aitc-relations[open] summary { margin-bottom: 4px; }
.aitc-related { display: flex; flex-direction: column; gap: 3px; }
.aitc-related > div { display: flex; align-items: baseline; gap: 4px; flex-wrap: wrap; }
.aitc-related b { flex-shrink: 0; font-size: 10.5px; font-weight: 600; color: var(--el-text-color-secondary); }
.aitc-related span { display: inline-block; font-size: 10.5px; border-radius: 4px; padding: 1px 4px; background: var(--el-fill-color-light); color: var(--el-text-color-regular); }
.aitc-tool-actions { display: flex; gap: 7px; flex-wrap: wrap; align-items: center; margin-top: auto; padding-top: 2px; }
.aitc-details { flex: 1; min-width: 0; }
.aitc-details summary { cursor: pointer; color: var(--el-color-primary); font-size: 11.5px; line-height: 1.8; user-select: none; }
.aitc-details-body { margin-top: 7px; border: 1px solid var(--el-border-color-lighter); border-radius: 9px; padding: 9px; background: var(--el-fill-color-lighter); }
.aitc-args { display: flex; flex-direction: column; gap: 5px; }
.aitc-arg { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 7px; font-size: 11px; line-height: 1.55; }
.aitc-arg code { font-size: 11px; color: var(--el-color-primary); font-weight: 600; }
.aitc-arg em { font-style: normal; color: var(--el-text-color-secondary); font-size: 10.5px; }
.aitc-noargs { font-size: 11px; color: var(--el-text-color-secondary); }
.aitc-code { margin: 7px 0; max-height: 240px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; border-radius: 7px; padding: 8px; background: var(--el-bg-color); color: var(--el-text-color-regular); font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; line-height: 1.55; }
.aitc-trial { border-top: 1px dashed var(--el-border-color); padding-top: 9px; }
.aitc-trial-head { display: flex; flex-direction: column; gap: 2px; margin-bottom: 6px; }
.aitc-trial-head strong { font-size: 12px; }
.aitc-trial-head span { font-size: 11px; color: var(--el-text-color-secondary); line-height: 1.5; }
.aitc-trial textarea { box-sizing: border-box; width: 100%; border: 1px solid var(--el-border-color); border-radius: 8px; padding: 8px; resize: vertical; min-height: 96px; background: var(--el-bg-color); color: var(--el-text-color-primary); font-family: ui-monospace, Consolas, monospace; font-size: 11px; line-height: 1.5; outline: 0; }
.aitc-trial textarea:focus { border-color: var(--el-color-primary); }
.aitc-trial-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 6px; }
.aitc-trial-note { font-size: 11px; color: var(--el-text-color-secondary); }
.aitc-trial-error { margin-top: 6px; border-radius: 7px; padding: 7px 8px; background: var(--el-color-danger-light-9); color: var(--el-color-danger-dark-2); font-size: 11.5px; line-height: 1.55; }
.aitc-trial-result { margin-top: 7px; border-radius: 8px; padding: 8px; background: var(--el-color-success-light-9); }
.aitc-trial-result.is-failed { background: var(--el-color-danger-light-9); }
.aitc-trial-result > div { display: flex; justify-content: space-between; gap: 8px; font-size: 11.5px; }
.aitc-trial-result span { color: var(--el-text-color-secondary); }
.aitc-trial-result p { margin: 5px 0 0; font-size: 11.5px; color: var(--el-color-danger-dark-2); line-height: 1.5; }
.aitc-empty { display: flex; flex-direction: column; align-items: center; gap: 6px; border: 1px dashed var(--el-border-color); border-radius: 15px; padding: 40px 16px; text-align: center; background: var(--el-bg-color); }
.aitc-empty-glyph { font-size: 31px; line-height: 1; color: var(--el-text-color-placeholder); }
.aitc-empty strong { font-size: 14px; }
.aitc-empty p { margin: 0; font-size: 12px; color: var(--el-text-color-secondary); line-height: 1.6; }
.aitc-empty-actions { display: flex; gap: 8px; margin-top: 6px; }
.aitc-sources { margin-top: 15px; border-top: 1px solid var(--el-border-color-lighter); padding: 10px 2px 0; color: var(--el-text-color-secondary); font-size: 11px; line-height: 1.6; }
.aitc-sources p { margin: 0 0 3px; }
.aitc-sources details { margin: 3px 0; }
.aitc-sources summary { cursor: pointer; }
.aitc-sources ul { margin: 4px 0 0; padding-left: 18px; }
.aitc-sync-panel { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 10px; }
.aitc-sync-top { display: flex; align-items: flex-end; justify-content: space-between; gap: 14px; flex-wrap: wrap; flex-shrink: 0; }
.aitc-sync-top h2 { margin: 0; font-size: 21px; line-height: 1.35; }
.aitc-sync-top p { margin: 4px 0 0; color: var(--el-text-color-secondary); font-size: 12.5px; line-height: 1.6; }
.aitc-sync-actions { display: flex; gap: 8px; }
.aitc-sync-state { flex: 1; }
.aitc-sync-scroll { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 1px 4px 18px 1px; display: flex; flex-direction: column; gap: 11px; }
.aitc-sync-banner { display: flex; align-items: flex-start; gap: 12px; border-radius: 14px; padding: 13px 15px; border: 1px solid var(--el-border-color-light); background: var(--el-bg-color); }
.aitc-sync-banner.is-ok { border-color: var(--el-color-success-light-7); background: var(--el-color-success-light-9); }
.aitc-sync-banner.is-warn { border-color: var(--el-color-warning-light-7); background: var(--el-color-warning-light-9); }
.aitc-sync-banner.is-error { border-color: var(--el-color-danger-light-6); background: var(--el-color-danger-light-9); }
.aitc-sync-banner.is-busy { border-color: var(--el-color-primary-light-7); background: var(--el-color-primary-light-9); }
.aitc-sync-badge { display: inline-flex; align-items: center; flex-shrink: 0; font-size: 12px; font-weight: 700; white-space: nowrap; padding-top: 1px; }
.aitc-sync-badge .aitc-sync-dot { margin-left: 0; }
.aitc-sync-banner strong { display: block; font-size: 13.5px; line-height: 1.5; }
.aitc-sync-banner p { margin: 2px 0 0; font-size: 11.5px; color: var(--el-text-color-secondary); line-height: 1.5; }
.aitc-sync-banner .aitc-sync-sub { color: var(--el-text-color-regular); }
.aitc-sync-pending { margin-left: auto; flex-shrink: 0; border-radius: 999px; background: var(--el-color-warning-light-7); color: var(--el-color-warning-dark-2); padding: 3px 9px; font-size: 11px; }
.aitc-callout { flex-shrink: 0; border-radius: 10px; border: 1px solid var(--el-border-color-lighter); background: var(--el-fill-color-light); padding: 8px 11px; font-size: 12px; line-height: 1.55; color: var(--el-text-color-regular); }
.aitc-callout.is-ok { background: var(--el-color-success-light-9); border-color: var(--el-color-success-light-8); }
.aitc-callout.is-warn { background: var(--el-color-warning-light-9); border-color: var(--el-color-warning-light-8); }
.aitc-sync-metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
.aitc-sync-metric { border: 1px solid var(--el-border-color-lighter); border-radius: 13px; padding: 12px; background: var(--el-bg-color); display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.aitc-sync-metric > span { font-size: 11.5px; color: var(--el-text-color-secondary); }
.aitc-sync-metric strong { font-size: 23px; line-height: 1.25; letter-spacing: -.02em; }
.aitc-sync-metric small { font-size: 10.5px; line-height: 1.55; color: var(--el-text-color-secondary); }
.aitc-sync-card { border: 1px solid var(--el-border-color-lighter); border-radius: 13px; padding: 13px; background: var(--el-bg-color); min-width: 0; }
.aitc-sync-card-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 8px; }
.aitc-sync-card-head h3 { margin: 0; font-size: 14px; }
.aitc-sync-card-head > span:not(.aitc-state-pill) { font-size: 11px; color: var(--el-text-color-secondary); }
.aitc-sync-grid { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, .9fr); gap: 11px; align-items: start; }
.aitc-card-lead { margin: 0 0 6px; font-size: 12px; color: var(--el-text-color-regular); }
.aitc-card-lead code, .aitc-token-note code { border-radius: 4px; padding: 1px 4px; background: var(--el-fill-color-light); font-size: 11px; }
.aitc-kv { margin: 0; display: flex; flex-direction: column; gap: 4px; }
.aitc-kv > div { display: flex; gap: 8px; font-size: 11.5px; line-height: 1.6; }
.aitc-kv dt { flex: 0 0 76px; color: var(--el-text-color-secondary); }
.aitc-kv dd { margin: 0; min-width: 0; overflow-wrap: anywhere; color: var(--el-text-color-regular); }
.aitc-kv em { font-style: normal; color: var(--el-color-warning-dark-2); }
.aitc-token-note { margin: 8px 0 0; border-top: 1px dashed var(--el-border-color-lighter); padding-top: 7px; font-size: 11px; color: var(--el-text-color-secondary); line-height: 1.65; }
.aitc-rules { margin: 0; padding-left: 17px; display: flex; flex-direction: column; gap: 5px; color: var(--el-text-color-regular); font-size: 12px; line-height: 1.6; }
.aitc-rules code { font-size: 11px; background: var(--el-fill-color-light); border-radius: 4px; padding: 1px 3px; }
.aitc-pending-list { margin: 0; padding-left: 18px; color: var(--el-color-warning-dark-2); font-size: 12px; line-height: 1.7; }
.aitc-sync-empty { padding: 12px; border-radius: 9px; background: var(--el-fill-color-lighter); color: var(--el-text-color-secondary); font-size: 12px; }
.aitc-link-list { display: flex; flex-direction: column; gap: 6px; }
.aitc-link-row { display: grid; grid-template-columns: 92px minmax(160px, 1fr) auto 135px; align-items: center; gap: 8px; padding: 7px 8px; border-radius: 8px; background: var(--el-fill-color-lighter); }
.aitc-link-kind { font-size: 10.5px; border-radius: 5px; padding: 2px 6px; text-align: center; background: var(--el-color-primary-light-9); color: var(--el-color-primary); }
.aitc-link-kind.kind-agent { background: var(--el-color-success-light-9); color: var(--el-color-success-dark-2); }
.aitc-link-kind.kind-package { background: var(--el-color-warning-light-9); color: var(--el-color-warning-dark-2); }
.aitc-link-main { min-width: 0; }
.aitc-link-main strong { display: block; font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.aitc-link-main small { display: block; margin-top: 1px; font-size: 10.5px; color: var(--el-text-color-secondary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.aitc-link-time { text-align: right; font-size: 10.5px; color: var(--el-text-color-secondary); white-space: nowrap; }
.aitc-link-error { grid-column: 1 / -1; color: var(--el-color-danger-dark-2); font-size: 11px; }
.aitc-foot-note { margin: 0; color: var(--el-text-color-secondary); font-size: 11px; line-height: 1.6; }
.aitc-sync-panel .aitc-eyebrow { margin-bottom: 2px; }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: .35; } }
@media (max-width: 1100px) {
  .aitc-page { padding: 12px 12px 0; }
  .aitc-layout { grid-template-columns: 210px minmax(0, 1fr); gap: 10px; }
  .aitc-sync-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .aitc-sync-grid { grid-template-columns: 1fr; }
  .aitc-tools { grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); }
  .aitc-head h1 { font-size: 20px; }
}
@media (max-width: 760px) {
  .aitc-page { height: calc(100dvh - 88px); padding: 10px 8px 0; }
  .aitc-head { align-items: flex-start; gap: 7px; }
  .aitc-head p { font-size: 11.5px; }
  .aitc-head-actions { width: 100%; justify-content: space-between; padding-bottom: 0; }
  .aitc-head-actions .aitc-btn { padding: 5px 9px; font-size: 12px; }
  .aitc-layout { grid-template-columns: 176px minmax(0, 1fr); gap: 8px; padding-bottom: 10px; }
  .aitc-side { border-radius: 12px; }
  .aitc-side-scroll { padding: 9px 5px 12px; }
  .aitc-side-title { padding: 0 4px 7px; font-size: 12px; }
  .aitc-side-label { padding: 0 5px 4px; font-size: 10px; letter-spacing: 0; }
  .aitc-nav-item { gap: 5px; padding: 6px 5px; font-size: 12px; border-radius: 8px; }
  .aitc-nav-glyph { flex-basis: 21px; width: 21px; height: 21px; font-size: 12px; }
  .aitc-nav-count { font-size: 10px; padding-left: 1px; }
  .aitc-nav-item.is-sync .aitc-nav-count { font-size: 9px; }
  .aitc-side-help { margin: 12px 2px 0; padding: 8px; font-size: 10.5px; }
  .aitc-main { gap: 7px; }
  .aitc-main-head h2 { font-size: 16px; }
  .aitc-main-head p { font-size: 11px; }
  .aitc-head-stats { gap: 4px; }
  .aitc-head-stat { font-size: 9.5px; padding: 2px 5px; }
  .aitc-head-stat b { font-size: 10px; }
  .aitc-search { min-width: 0; height: 34px; padding: 0 7px; }
  .aitc-search input { font-size: 11px; }
  .aitc-count { font-size: 10px; }
  .aitc-results { padding-right: 2px; }
  .aitc-guide-grid { grid-template-columns: 1fr; }
  .aitc-guides { padding: 9px; }
  .aitc-guide { padding: 6px 7px; }
  .aitc-tools { grid-template-columns: minmax(0, 1fr); }
  .aitc-tool { padding: 10px; gap: 6px; }
  .aitc-tool-title h4 { font-size: 12.5px; }
  .aitc-tool-desc { font-size: 11.5px; }
  .aitc-tool-head { gap: 5px; }
  .aitc-tool-glyph { flex-basis: 26px; width: 26px; height: 26px; font-size: 12px; }
  .aitc-group-head { margin-bottom: 5px; gap: 4px; }
  .aitc-group-glyph { flex-basis: 27px; width: 27px; height: 27px; font-size: 13px; }
  .aitc-group-head h3 { font-size: 13px; }
  .aitc-group-head p { font-size: 10.5px; }
  .aitc-group-meta { font-size: 9.5px; }
  .aitc-state-pill { font-size: 9.5px; padding: 2px 5px; }
  .aitc-tag { font-size: 9.5px; }
  .aitc-sync-top { align-items: flex-start; gap: 7px; }
  .aitc-sync-top h2 { font-size: 17px; }
  .aitc-sync-top p { font-size: 11px; }
  .aitc-sync-actions { width: 100%; justify-content: flex-end; }
  .aitc-sync-metrics { gap: 6px; }
  .aitc-sync-metric { padding: 9px; }
  .aitc-sync-metric strong { font-size: 19px; }
  .aitc-sync-grid { gap: 8px; }
  .aitc-sync-card { padding: 10px; }
  .aitc-sync-banner { flex-wrap: wrap; padding: 10px; }
  .aitc-sync-pending { margin-left: 0; }
  .aitc-link-row { grid-template-columns: 76px minmax(0, 1fr) auto; }
  .aitc-link-time { grid-column: 1 / -1; text-align: left; white-space: normal; }
  .aitc-link-kind { font-size: 9.5px; }
  .aitc-link-main strong { font-size: 11px; }
}
</style>
