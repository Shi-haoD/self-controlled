<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { ElMessage } from 'element-plus';

import { aiPlatformApi, type AiToolCatalog, type AiToolCatalogTool, type AiToolTrialResult } from '#/api/ai/platform';

defineOptions({ name: 'AiMcpServer' });

const loading = ref(false);
const error = ref('');
const catalog = ref<AiToolCatalog | null>(null);
const query = ref('');
const activeGroup = ref('all');
const trialOpen = ref('');
const trialInput = ref<Record<string, string>>({});
const trialBusy = ref('');
const trialResults = ref<Record<string, AiToolTrialResult | undefined>>({});
const trialErrors = ref<Record<string, string>>({});

async function load() {
  loading.value = true;
  error.value = '';
  try {
    catalog.value = await aiPlatformApi.getToolCatalog();
  } catch (e: any) {
    error.value = e?.message || '工具目录加载失败';
  } finally {
    loading.value = false;
  }
}

const visibleTools = computed(() => {
  const q = query.value.trim().toLowerCase();
  return (catalog.value?.tools || []).filter((tool) => {
    if (activeGroup.value !== 'all' && tool.group !== activeGroup.value) return false;
    if (!q) return true;
    return [tool.name, tool.title, tool.description, tool.requiredPermission]
      .join(' ')
      .toLowerCase()
      .includes(q);
  });
});

const visibleGroups = computed(() => {
  const groups = catalog.value?.groups || [];
  return groups
    .map((group) => ({
      ...group,
      tools: visibleTools.value.filter((tool) => tool.group === group.key),
    }))
    .filter((group) => group.tools.length > 0);
});

function stateText(tool: AiToolCatalogTool) {
  return tool.available ? '当前账号可用' : '当前不可用';
}
function pretty(value: unknown) {
  try {
    return JSON.stringify(value ?? {}, null, 2);
  } catch {
    return String(value);
  }
}
function argLabel(arg: any) {
  const req = arg.required ? '（必填）' : '';
  return (arg.name || arg.key || '参数') + req;
}
async function copyExample(tool: AiToolCatalogTool) {
  try {
    await navigator.clipboard.writeText(JSON.stringify(tool.example || {}, null, 2));
    ElMessage.success('已复制 ' + tool.name + ' 的调用示例');
  } catch {
    ElMessage.warning('浏览器未授权剪贴板，请展开参数后手动复制');
  }
}

function toggleTrial(tool: AiToolCatalogTool) {
  if (trialOpen.value === tool.name) {
    trialOpen.value = '';
    return;
  }
  trialOpen.value = tool.name;
  if (trialInput.value[tool.name] === undefined) {
    trialInput.value[tool.name] = pretty(tool.example || {});
  }
}

async function runTrial(tool: AiToolCatalogTool) {
  if (!tool.trialEligible || trialBusy.value) return;
  let args: Record<string, unknown>;
  try {
    const parsed = JSON.parse(trialInput.value[tool.name] || '{}');
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('必须是 JSON 对象');
    args = parsed;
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

onMounted(load);
</script>

<template>
  <div class="aitc-page">
    <div class="aitc-inner">
      <header class="aitc-head">
        <div>
          <h1>AI 工具与 MCP</h1>
          <p>这是 Self 后端此刻真实暴露给当前账号的工具目录：权限、开关、审批要求、技能绑定全部来自服务端，不再手写固定的 9 个工具说明。</p>
        </div>
        <button class="aitc-btn" type="button" :disabled="loading" @click="load">刷新目录</button>
      </header>

      <div v-if="loading" class="aitc-state">正在读取当前账号的真实工具能力…</div>
      <div v-else-if="error" class="aitc-state aitc-error">
        <strong>工具目录加载失败</strong>
        <span>{{ error }}</span>
        <button class="aitc-btn" type="button" @click="load">重试</button>
      </div>

      <template v-else-if="catalog">
        <section class="aitc-summary">
          <div class="aitc-metrics">
            <div class="aitc-metric"><span>全部工具</span><strong>{{ catalog.metrics.total }}</strong></div>
            <div class="aitc-metric is-ok"><span>当前账号可用</span><strong>{{ catalog.metrics.available }}</strong></div>
            <div class="aitc-metric is-warn"><span>需人工审批</span><strong>{{ catalog.metrics.needsApproval }}</strong></div>
            <div class="aitc-metric is-muted"><span>当前不可用</span><strong>{{ catalog.metrics.unavailable }}</strong></div>
            <div class="aitc-metric is-trial"><span>目录可试运行（只读）</span><strong>{{ catalog.metrics.trialReady }}</strong></div>
          </div>
          <p class="aitc-meta">
            当前查看：{{ catalog.viewer.username }}（{{ catalog.viewer.isAdmin ? '管理员' : '普通账号' }}） · 生成于 {{ catalog.generatedAt }}
          </p>
          <div class="aitc-caps">
            <span v-for="cap in catalog.capabilities" :key="cap.key" class="aitc-cap" :class="{ ok: cap.ready }" :title="cap.reason">
              <i aria-hidden="true">{{ cap.ready ? '✓' : '—' }}</i>
              {{ cap.label }}
            </span>
          </div>
        </section>

        <section class="aitc-filters">
          <input v-model="query" class="aitc-search" type="search" placeholder="搜索工具名 / 标题 / 描述 / 权限" aria-label="搜索工具" />
          <div class="aitc-chips">
            <button type="button" class="aitc-chip" :class="{ active: activeGroup === 'all' }" @click="activeGroup = 'all'">
              全部 <small>{{ catalog.tools.length }}</small>
            </button>
            <button v-for="g in catalog.groups" :key="g.key" type="button" class="aitc-chip" :class="{ active: activeGroup === g.key }" @click="activeGroup = g.key">
              {{ g.label }} <small>{{ g.available }}/{{ g.total }}</small>
            </button>
          </div>
        </section>

        <div v-if="!visibleGroups.length" class="aitc-state">没有符合当前筛选条件的工具。</div>

        <section v-for="g in visibleGroups" :key="g.key" class="aitc-group">
          <header class="aitc-group-head">
            <div>
              <h2>{{ g.label }}</h2>
              <p>{{ g.description }}</p>
            </div>
            <span>可用 {{ g.available }} / {{ g.total }} · 需审批 {{ g.needsApproval }}</span>
          </header>
          <div class="aitc-tools">
            <article v-for="t in g.tools" :key="t.name" class="aitc-tool" :class="{ unavailable: !t.available }">
              <div class="aitc-tool-top">
                <div class="aitc-tool-title">
                  <span class="aitc-tool-glyph" aria-hidden="true">{{ t.interactive ? '◌' : t.isWrite ? '✎' : '⌘' }}</span>
                  <h3>{{ t.title }} <code>{{ t.name }}</code></h3>
                </div>
                <span class="aitc-pill" :class="t.available ? 'ok' : 'off'">{{ stateText(t) }}</span>
              </div>
              <p class="aitc-desc">{{ t.description }}</p>
              <div class="aitc-tags">
                <span class="aitc-tag">{{ t.isWrite ? '写操作' : '只读' }}</span>
                <span v-if="t.requiresApproval" class="aitc-tag warn">需人工审批</span>
                <span v-if="t.interactive" class="aitc-tag">交互工具</span>
                <span class="aitc-tag">{{ t.requiredPermission }}</span>
              </div>
              <p class="aitc-reason">{{ t.availabilityReason }}</p>
              <p class="aitc-trial-reason" :class="{ ok: t.trialEligible }">试运行：{{ t.trialReason }}</p>
              <div v-if="t.relatedSkills.length || t.relatedPackages.length || t.relatedExperts.length" class="aitc-related">
                <span v-if="t.relatedSkills.length">技能：{{ t.relatedSkills.map((x) => x.title || x.code).join('、') }}</span>
                <span v-if="t.relatedPackages.length">技能包：{{ t.relatedPackages.map((x) => x.name || x.code).join('、') }}</span>
                <span v-if="t.relatedExperts.length">专家绑定：{{ t.relatedExperts.map((x) => x.name || x.code).join('、') }}</span>
              </div>
              <details class="aitc-details">
                <summary>参数与调用示例</summary>
                <div v-if="t.args.length" class="aitc-args">
                  <div v-for="arg in t.args" :key="String(arg.name)" class="aitc-arg">
                    <code>{{ argLabel(arg) }}</code>
                    <span>{{ arg.type || 'any' }} {{ (arg.desc || arg.description) || '' }}</span>
                  </div>
                </div>
                <p v-else class="aitc-empty-arg">此工具没有参数。</p>
                <pre class="aitc-pre">{{ pretty(t.example) }}</pre>
                <button v-if="Object.keys(t.example || {}).length" class="aitc-btn aitc-copy" type="button" @click="copyExample(t)">复制调用示例</button>
              </details>
              <div v-if="t.trialEligible" class="aitc-trial">
                <button class="aitc-btn aitc-trial-toggle" type="button" :aria-expanded="trialOpen === t.name" @click="toggleTrial(t)">
                  {{ trialOpen === t.name ? '收起只读试运行' : '只读试运行 →' }}
                </button>
                <div v-if="trialOpen === t.name" class="aitc-trial-body">
                  <p>会立即用当前账号权限执行这个只读工具，结果返回在这里并写入工具审计（<code>biz_ai_task</code>）。不会绕过审批或配额；写 / 联网 / 委派 / 交付工具不会出现在这里。</p>
                  <label :for="'aitc-trial-' + t.name">args JSON（按上方参数结构与示例填写）</label>
                  <textarea :id="'aitc-trial-' + t.name" v-model="trialInput[t.name]" class="aitc-trial-input" spellcheck="false" rows="5" :disabled="trialBusy === t.name"></textarea>
                  <div class="aitc-trial-actions">
                    <button class="aitc-btn aitc-trial-run" type="button" :disabled="!!trialBusy" @click="runTrial(t)">
                      {{ trialBusy === t.name ? '正在试运行…' : '执行只读试运行' }}
                    </button>
                  </div>
                  <p v-if="trialErrors[t.name]" class="aitc-trial-fail" role="alert">{{ trialErrors[t.name] }}</p>
                  <div v-if="trialResults[t.name]" class="aitc-trial-result">
                    <strong :class="trialResults[t.name]!.ok ? 'ok' : 'fail'">{{ trialResults[t.name]!.ok ? '试运行成功' : '工具返回失败' }}</strong>
                    <span> · {{ trialResults[t.name]!.durationMs }} ms · 已记录工具审计</span>
                    <p v-if="trialResults[t.name]!.error" class="aitc-trial-fail">{{ trialResults[t.name]!.error }}</p>
                    <pre v-if="trialResultText(trialResults[t.name])" class="aitc-pre">{{ trialResultText(trialResults[t.name]) }}</pre>
                  </div>
                </div>
              </div>
            </article>
          </div>
        </section>

        <footer class="aitc-foot">
          <p>{{ catalog.sources.notice }}</p>
          <p>定义来源：<code>{{ catalog.sources.definitions }}</code> · 可用性来源：<code>{{ catalog.sources.availability }}</code> · 绑定：{{ catalog.sources.bindings }}</p>
          <p class="aitc-warning">标为“目录可试运行”的只读工具可在这里真实执行：会重新校验当前账号权限、返回真实结果并写入工具审计。写 / 联网 / 委派 / 交付工具不能在这里绕过审批或配额，仍由 AI 助手 / 报告运行发起。</p>
        </footer>
      </template>
    </div>
  </div>
</template>

<style scoped>
.aitc-page { height: calc(100vh - 88px); padding: 20px; overflow-y: auto; overflow-x: hidden; overscroll-behavior: contain; }
.aitc-inner { max-width: 1680px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; }
.aitc-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; padding: 18px 22px; background: var(--el-bg-color); border: 1px solid var(--el-border-color-lighter); border-radius: 14px; }
.aitc-head h1 { margin: 0 0 6px; font-size: 22px; }
.aitc-head p { margin: 0; max-width: 920px; color: var(--el-text-color-secondary); line-height: 1.65; font-size: 13px; }
.aitc-btn { flex: 0 0 auto; padding: 7px 14px; font: inherit; font-size: 13px; color: var(--el-text-color-regular); background: var(--el-bg-color); border: 1px solid var(--el-border-color); border-radius: 8px; cursor: pointer; }
.aitc-btn:hover:not(:disabled) { color: var(--el-color-primary); border-color: var(--el-color-primary); }
.aitc-state { padding: 28px; text-align: center; color: var(--el-text-color-secondary); background: var(--el-bg-color); border: 1px solid var(--el-border-color-lighter); border-radius: 12px; display: flex; flex-direction: column; align-items: center; gap: 10px; }
.aitc-error { color: var(--el-color-danger); }
.aitc-summary { padding: 16px 18px; background: var(--el-bg-color); border: 1px solid var(--el-border-color-lighter); border-radius: 12px; }
.aitc-metrics { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; }
.aitc-metric { padding: 10px 12px; border: 1px solid var(--el-border-color-lighter); border-radius: 10px; background: var(--el-fill-color-lighter); }
.aitc-metric span { display: block; font-size: 12px; color: var(--el-text-color-secondary); }
.aitc-metric strong { display: block; margin-top: 3px; font-size: 22px; }
.aitc-metric.is-ok strong { color: #12a06b; } .aitc-metric.is-warn strong { color: #cf8a10; } .aitc-metric.is-muted strong { color: #8a9099; } .aitc-metric.is-trial strong { color: var(--el-color-primary); }
.aitc-meta { margin: 10px 0 8px; font-size: 12px; color: var(--el-text-color-secondary); }
.aitc-caps { display: flex; flex-wrap: wrap; gap: 6px; }
.aitc-cap { display: inline-flex; gap: 5px; align-items: center; padding: 3px 8px; font-size: 12px; color: #9a6d19; background: #fbf3df; border-radius: 999px; }
.aitc-cap.ok { color: #14805e; background: #e9f7f0; }
.aitc-cap i { font-style: normal; font-weight: 700; }
.aitc-filters { display: flex; flex-direction: column; gap: 10px; }
.aitc-search { box-sizing: border-box; width: 100%; padding: 9px 12px; font: inherit; color: var(--el-text-color-primary); background: var(--el-bg-color); border: 1px solid var(--el-border-color); border-radius: 8px; }
.aitc-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.aitc-chip { padding: 5px 10px; font: inherit; font-size: 12px; color: var(--el-text-color-regular); background: var(--el-bg-color); border: 1px solid var(--el-border-color-lighter); border-radius: 999px; cursor: pointer; }
.aitc-chip.active { color: var(--el-color-primary); border-color: var(--el-color-primary); background: var(--el-color-primary-light-9); }
.aitc-chip small { opacity: 0.65; margin-left: 3px; }
.aitc-group { display: flex; flex-direction: column; gap: 8px; }
.aitc-group-head { display: flex; justify-content: space-between; align-items: flex-end; gap: 14px; padding: 2px 4px; }
.aitc-group-head h2 { margin: 0; font-size: 17px; }
.aitc-group-head p { margin: 3px 0 0; font-size: 12px; color: var(--el-text-color-secondary); }
.aitc-group-head > span { flex: 0 0 auto; font-size: 12px; color: var(--el-text-color-secondary); }
.aitc-tools { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.aitc-tool { padding: 14px 16px; background: var(--el-bg-color); border: 1px solid var(--el-border-color-lighter); border-radius: 12px; min-width: 0; }
.aitc-tool.unavailable { background: var(--el-fill-color-lighter); }
.aitc-tool-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }
.aitc-tool-title { display: flex; align-items: flex-start; gap: 8px; min-width: 0; }
.aitc-tool-glyph { flex: 0 0 auto; width: 24px; height: 24px; line-height: 24px; text-align: center; border-radius: 7px; background: var(--el-color-primary-light-9); color: var(--el-color-primary); }
.aitc-tool h3 { margin: 0; font-size: 14px; line-height: 1.5; }
.aitc-tool h3 code { display: block; margin-top: 2px; font-size: 11px; font-weight: 400; color: var(--el-text-color-secondary); word-break: break-all; }
.aitc-pill { flex: 0 0 auto; padding: 2px 7px; font-size: 11px; border-radius: 999px; }
.aitc-pill.ok { color: #14805e; background: #e9f7f0; } .aitc-pill.off { color: #8a6a21; background: #fbf3df; }
.aitc-desc { margin: 9px 0 8px; font-size: 13px; line-height: 1.65; color: var(--el-text-color-regular); white-space: pre-line; overflow-wrap: anywhere; }
.aitc-tags { display: flex; flex-wrap: wrap; gap: 5px; }
.aitc-tag { padding: 2px 6px; font-size: 11px; color: var(--el-text-color-secondary); background: var(--el-fill-color-light); border-radius: 5px; overflow-wrap: anywhere; }
.aitc-tag.warn { color: #9a6d19; background: #fbf3df; }
.aitc-reason { margin: 8px 0 0; font-size: 12px; color: var(--el-text-color-secondary); }
.aitc-trial-reason { margin: 4px 0 0; font-size: 12px; color: var(--el-text-color-secondary); }
.aitc-trial-reason.ok { color: #14805e; }
.aitc-related { display: flex; flex-direction: column; gap: 3px; margin-top: 8px; font-size: 12px; color: var(--el-text-color-secondary); overflow-wrap: anywhere; }
.aitc-details { margin-top: 10px; }
.aitc-details summary { cursor: pointer; font-size: 12px; color: var(--el-color-primary); }
.aitc-args { margin-top: 8px; display: flex; flex-direction: column; gap: 4px; }
.aitc-arg { display: flex; flex-wrap: wrap; gap: 6px; font-size: 12px; } .aitc-arg span { color: var(--el-text-color-secondary); }
.aitc-pre { margin: 8px 0; padding: 10px; max-height: 220px; overflow: auto; font-size: 11.5px; line-height: 1.5; white-space: pre-wrap; word-break: break-word; background: var(--el-fill-color-light); border-radius: 7px; }
.aitc-copy { font-size: 12px; padding: 4px 10px; } .aitc-empty-arg { margin: 8px 0; font-size: 12px; color: var(--el-text-color-secondary); }
.aitc-foot { padding: 12px 16px; font-size: 12px; line-height: 1.7; color: var(--el-text-color-secondary); background: var(--el-bg-color); border: 1px solid var(--el-border-color-lighter); border-radius: 10px; }
.aitc-foot p { margin: 0; overflow-wrap: anywhere; } .aitc-warning { margin-top: 4px !important; color: #9a6d19; }
.aitc-trial { margin-top: 10px; padding-top: 8px; border-top: 1px dashed var(--el-border-color-lighter); }
.aitc-trial-toggle { padding: 4px 10px; font-size: 12px; }
.aitc-trial-body { display: flex; flex-direction: column; gap: 8px; margin-top: 8px; font-size: 12px; color: var(--el-text-color-secondary); }
.aitc-trial-body p { margin: 0; line-height: 1.6; }
.aitc-trial-body label { color: var(--el-text-color-regular); }
.aitc-trial-input { box-sizing: border-box; width: 100%; min-height: 96px; max-height: 360px; padding: 8px; resize: vertical; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12px; line-height: 1.55; color: var(--el-text-color-primary); background: var(--el-fill-color-light); border: 1px solid var(--el-border-color); border-radius: 7px; }
.aitc-trial-actions { display: flex; justify-content: flex-start; }
.aitc-trial-run { color: #fff; background: var(--el-color-primary); border-color: var(--el-color-primary); }
.aitc-trial-run:hover:not(:disabled) { color: #fff; opacity: 0.9; }
.aitc-trial-run:disabled { opacity: 0.55; cursor: wait; }
.aitc-trial-fail { color: #c43c39 !important; overflow-wrap: anywhere; }
.aitc-trial-result strong.ok { color: #14805e; } .aitc-trial-result strong.fail { color: #c43c39; }
.aitc-trial-result > span { color: var(--el-text-color-secondary); }
@media (max-width: 1100px) { .aitc-tools { grid-template-columns: 1fr; } .aitc-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 760px) { .aitc-page { height: calc(100dvh - 88px); padding: 12px; } .aitc-head { flex-direction: column; padding: 14px; } .aitc-group-head { flex-direction: column; align-items: flex-start; } .aitc-tool-top { flex-direction: column; } }
</style>
