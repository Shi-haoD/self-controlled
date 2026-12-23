<script lang="ts" setup>
import { computed, ref, watch } from 'vue';

import type {
  AiRunDetail,
  AiRunTrace,
  AiRunTraceEvent,
  AiRunTraceSummary,
} from '#/api/ai/platform';

import { fmtDuration, fmtTime, prettyValue } from './utils';

defineOptions({ name: 'AiRunTrace' });

const props = withDefaults(
  defineProps<{
    /** Prefer passing trace directly; detail is accepted for reuse from any run drawer. */
    trace?: AiRunTrace | null;
    run?: AiRunDetail | null;
  }>(),
  { trace: null, run: null },
);

type TraceRow = {
  kind: 'approval' | 'other' | 'question' | 'tool';
  call?: AiRunTraceEvent;
  event?: AiRunTraceEvent;
  result?: AiRunTraceEvent;
};

type RoundGroup = {
  round: number;
  index: number;
  started?: AiRunTraceEvent;
  completed?: AiRunTraceEvent;
  children: AiRunTraceEvent[];
  rows: TraceRow[];
};

type UsageView = {
  prompt: number | null;
  completion: number | null;
  total: number | null;
};

const sortedEvents = computed<AiRunTraceEvent[]>(() =>
  [...(props.trace?.events || [])].sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0)),
);
const summary = computed<AiRunTraceSummary>(() => props.trace?.summary || {});
const hasEvents = computed(() => sortedEvents.value.length > 0);
const legacySteps = computed(() => props.trace?.legacySteps || []);
const openRounds = ref<number[]>([]);

function numOrNull(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function usageView(usage: unknown): UsageView | null {
  if (!usage || typeof usage !== 'object') return null;
  const u = usage as Record<string, unknown>;
  const prompt = numOrNull(u.prompt_tokens ?? u.promptTokens ?? u.inputTokens);
  const completion = numOrNull(u.completion_tokens ?? u.completionTokens ?? u.outputTokens);
  let total = numOrNull(u.total_tokens ?? u.totalTokens ?? u.total);
  if (total === null && prompt !== null && completion !== null) total = prompt + completion;
  if (prompt === null && completion === null && total === null) return null;
  return { prompt, completion, total };
}

function statValue(value: number | null | undefined): string {
  return value === null || value === undefined ? '未提供' : String(value);
}

const summaryUsage = computed(() => usageView(summary.value.usage));
const modelBudget = computed(() => numOrNull(summary.value.budgets?.maxModelRounds));
const toolBudget = computed(() => numOrNull(summary.value.budgets?.maxToolCalls));
const timeoutBudget = computed(() => numOrNull(summary.value.budgets?.timeoutSeconds));

function usedLimit(used?: number, limit?: number | null): string {
  if (used === undefined || used === null) return '未提供';
  if (limit === null || limit === undefined) return String(used);
  const left = Math.max(0, limit - used);
  return used + ' / ' + limit + '（剩余 ' + left + '）';
}

function statusLabel(status?: null | string): string {
  const map: Record<string, string> = {
    ok: '成功', success: '成功', done: '完成', running: '进行中', error: '失败',
    failed: '失败', timeout: '超时', cancelled: '已取消', pending: '待处理',
    approved: '已批准', rejected: '已拒绝', answered: '已回答', skipped: '已跳过',
  };
  return status ? map[status] || status : '未提供';
}

function statusTone(status?: null | string): string {
  if (status === 'ok' || status === 'success' || status === 'done' || status === 'approved' || status === 'answered') return 'is-ok';
  if (status === 'error' || status === 'failed' || status === 'rejected' || status === 'timeout') return 'is-bad';
  if (status === 'running') return 'is-running';
  return 'is-pending';
}

function matchingResult(children: AiRunTraceEvent[], call: AiRunTraceEvent): AiRunTraceEvent | undefined {
  return children.find((e) => {
    if (e.type !== 'tool_result') return false;
    if (call.toolCallId && e.toolCallId && call.toolCallId === e.toolCallId) return true;
    return call.stepId !== null && call.stepId !== undefined && e.stepId === call.stepId;
  });
}

function pairFor(children: AiRunTraceEvent[], current: AiRunTraceEvent, kind: string, idKey: string): AiRunTraceEvent | undefined {
  const id = current.payload?.[idKey] ?? current.payload?.data?.[idKey];
  if (id === null || id === undefined) return undefined;
  return children.find((e) => e !== current && e.type === kind && String(e.payload?.[idKey]) === String(id));
}

function buildRows(children: AiRunTraceEvent[]): TraceRow[] {
  const used = new Set<AiRunTraceEvent>();
  const rows: TraceRow[] = [];
  for (const e of children) {
    if (used.has(e)) continue;
    if (e.type === 'tool_call') {
      const result = matchingResult(children, e);
      if (result) used.add(result);
      rows.push({ kind: 'tool', call: e, result });
    } else if (e.type === 'tool_result') {
      rows.push({ kind: 'tool', result: e });
    } else if (e.type === 'approval_required') {
      const result = pairFor(children, e, 'approval_resolved', 'approvalId');
      if (result) used.add(result);
      rows.push({ kind: 'approval', call: e, result });
    } else if (e.type === 'approval_resolved') {
      rows.push({ kind: 'approval', result: e });
    } else if (e.type === 'question_required') {
      const result = pairFor(children, e, 'question_resolved', 'questionId');
      if (result) used.add(result);
      rows.push({ kind: 'question', call: e, result });
    } else if (e.type === 'question_resolved') {
      rows.push({ kind: 'question', result: e });
    } else {
      rows.push({ kind: 'other', event: e });
    }
  }
  return rows;
}

const groups = computed<RoundGroup[]>(() => {
  const result: RoundGroup[] = [];
  let current: RoundGroup | null = null;
  for (const e of sortedEvents.value) {
    if (e.type === 'model_round_started') {
      current = {
        round: Number(e.round ?? e.payload?.round ?? result.length + 1),
        index: result.length,
        started: e,
        children: [],
        rows: [],
      };
      result.push(current);
      continue;
    }
    if (e.type === 'model_round_completed') {
      if (current) {
        current.completed = e;
      } else {
        current = {
          round: Number(e.round ?? e.payload?.round ?? result.length + 1),
          index: result.length,
          completed: e,
          children: [],
          rows: [],
        };
        result.push(current);
      }
      continue;
    }
    if (!current) continue;
    if (['tool_call', 'tool_result', 'approval_required', 'approval_resolved', 'question_required', 'question_resolved'].includes(e.type)) {
      current.children.push(e);
    }
  }
  for (const group of result) group.rows = buildRows(group.children);
  return result;
});

watch(
  groups,
  (next) => {
    openRounds.value = next.length ? [next[0]!.round] : [];
  },
  { immediate: true },
);

function isOpen(round: number): boolean {
  return openRounds.value.includes(round);
}

function toggleRound(round: number): void {
  openRounds.value = isOpen(round)
    ? openRounds.value.filter((x) => x !== round)
    : [...openRounds.value, round];
}

function expandAll(): void {
  openRounds.value = groups.value.map((g) => g.round);
}

function collapseAll(): void {
  openRounds.value = [];
}

function roundStatus(group: RoundGroup): string {
  return group.completed ? 'done' : 'running';
}

function roundDurationMs(group: RoundGroup): number | null {
  if (group.completed?.durationMs !== null && group.completed?.durationMs !== undefined) {
    return Number(group.completed.durationMs);
  }
  if (group.started?.time && group.completed?.time) {
    const d = Date.parse(group.completed.time) - Date.parse(group.started.time);
    return Number.isFinite(d) && d >= 0 ? d : null;
  }
  return null;
}

function outputOf(group: RoundGroup): string {
  const output = group.completed?.payload?.output;
  if (typeof output === 'string') return output;
  return output === null || output === undefined ? '' : JSON.stringify(output, null, 2);
}

function reasoningOf(group: RoundGroup): string {
  const p = (group.completed?.payload || {}) as Record<string, unknown>;
  for (const key of ['reasoningContent', 'reasoning_content', 'reasoning', 'thinking', 'analysis']) {
    const value = p[key];
    if (typeof value === 'string' && value.trim()) return value;
  }
  return '';
}

function roundUsage(group: RoundGroup): UsageView | null {
  return usageView(group.completed?.payload?.usage);
}

function roundUsageText(group: RoundGroup): string {
  const u = roundUsage(group);
  if (!u) return '未提供';
  return [u.prompt !== null ? '输入 ' + u.prompt : '输入未提供', u.completion !== null ? '输出 ' + u.completion : '输出未提供', u.total !== null ? '合计 ' + u.total : '合计未提供'].join(' · ');
}

function roundTools(group: RoundGroup): number {
  return group.rows.filter((r) => r.kind === 'tool' && r.call).length;
}

function roundNext(group: RoundGroup): string {
  if (!group.completed) return '等待本轮模型返回';
  const tools = roundTools(group);
  if (tools > 0) return '下一步：执行工具并把结果交给下一轮模型';
  return '下一步：继续下一轮，或结束并返回回答';
}

function roundCompletedText(group: RoundGroup): string {
  if (!group.completed) return '本轮模型调用正在进行；结束后会补充可见输出、完成原因与真实用量。';
  const parts: string[] = [];
  const out = outputOf(group);
  if (out.trim()) parts.push('本轮返回 ' + out.length + ' 字可见文本');
  else parts.push('本轮没有可见文本输出');
  const tools = roundTools(group);
  if (tools > 0) parts.push('调用 ' + tools + ' 个工具');
  if (group.children.some((e) => e.type.startsWith('approval_'))) parts.push('发起或处理了人工审批');
  if (group.children.some((e) => e.type.startsWith('question_'))) parts.push('向用户提问或处理了回答');
  const finish = group.completed.payload?.finishReason;
  if (finish) parts.push('完成原因：' + finish);
  return parts.join('；') + '。';
}

function toolHeading(row: TraceRow): string {
  if (row.call) return String(row.call.payload?.title || row.call.payload?.name || row.call.title || '工具调用');
  return String(row.result?.title || row.result?.toolCallId || '工具返回');
}

function toolName(row: TraceRow): string {
  return String(row.call?.payload?.name || row.result?.toolCallId || '');
}

function toolStatus(row: TraceRow): string {
  if (row.result) return row.result.status === 'ok' || row.result.payload?.ok ? 'ok' : 'error';
  return row.call?.status || 'running';
}

function rowStatus(row: TraceRow): string {
  if (row.kind === 'tool') return toolStatus(row);
  return row.result?.status || row.call?.status || row.event?.status || 'pending';
}

function approvalTitle(row: TraceRow): string {
  return String(row.call?.title || row.call?.payload?.toolName || row.call?.payload?.name || '工具审批');
}

function questionTitle(row: TraceRow): string {
  return row.call ? '向用户提问' : '用户已回答 / 跳过';
}

function citationsOfRow(row: TraceRow): any[] {
  const c = row.result?.payload?.citations;
  return Array.isArray(c) ? c : [];
}

function citationLabel(c: any): string {
  return c?.title || c?.source || c?.url || '引用 #' + (c?.docId ?? '');
}

function citationHref(c: any): string {
  return typeof c?.url === 'string' && /^https?:\/\//i.test(c.url) ? c.url : '';
}

function rawEvent(row: TraceRow): string {
  if (row.call) return prettyValue({ call: row.call, result: row.result ?? null }, 16000);
  if (row.result) return prettyValue(row.result, 16000);
  return prettyValue(row.event, 16000);
}
</script>

<template>
  <section class="rt" aria-label="逐轮真实执行轨迹">
    <header class="rt-head">
      <div>
        <h3 class="rt-title">逐轮真实执行轨迹</h3>
        <p class="rt-sub">
          来自持久化的 AiRunEvent 事件流，按轮次呈现模型、工具、审批与用户提问；未记录的字段显示「未提供」，不补写内部推理。
        </p>
      </div>
      <div v-if="hasEvents" class="rt-tools">
        <button type="button" class="rt-link-btn" @click="expandAll">展开全部</button>
        <button type="button" class="rt-link-btn" @click="collapseAll">收起全部</button>
      </div>
    </header>

    <div v-if="!hasEvents" class="rt-legacy">
      <div class="rt-legacy-title">旧记录 · 无逐轮过程</div>
      <div class="rt-legacy-copy">
        这条运行早于逐轮事件记录，仅保留下面的真实工具步骤摘要；不会把旧步骤回填成模型轮次，也不会推测用量或内部推理。
      </div>
      <div v-if="legacySteps.length" class="rt-legacy-list">
        <details
          v-for="(step, i) in legacySteps"
          :key="String(step.id) + '-' + i"
          class="rt-legacy-step"
        >
          <summary>
            {{ step.title || step.name }}
            <code v-if="step.name">{{ step.name }}</code>
            <span>{{ step.ok === true ? '成功' : (step.ok === false || step.error ? '失败' : '已返回') }}</span>
            <span>{{ fmtDuration(step.durationMs) }}</span>
          </summary>
          <div class="rt-pre-label">参数</div>
          <pre class="rt-pre">{{ prettyValue(step.args, 8000) || '未提供' }}</pre>
          <div class="rt-pre-label">结果</div>
          <pre class="rt-pre">{{ prettyValue(step.result, 12000) || '未提供' }}</pre>
          <pre v-if="step.error" class="rt-error">{{ step.error }}</pre>
        </details>
      </div>
      <div v-else class="rt-empty">这条记录没有可显示的工具步骤。</div>
    </div>

    <template v-else>
      <div class="rt-stats">
        <div class="rt-stat">
          <span class="rt-stat-label">模型轮次</span>
          <strong>{{ usedLimit(summary.modelRoundCount, modelBudget) }}</strong>
        </div>
        <div class="rt-stat">
          <span class="rt-stat-label">工具调用</span>
          <strong>{{ usedLimit(summary.toolCallCount, toolBudget) }}</strong>
        </div>
        <div class="rt-stat">
          <span class="rt-stat-label">审批 / 提问</span>
          <strong>{{ summary.approvalCount ?? 0 }} / {{ summary.questionCount ?? 0 }}</strong>
        </div>
        <div class="rt-stat">
          <span class="rt-stat-label">单次超时预算</span>
          <strong>{{ timeoutBudget !== null ? timeoutBudget + ' 秒' : '未提供' }}</strong>
        </div>
        <div class="rt-stat">
          <span class="rt-stat-label">总用量（token）</span>
          <strong v-if="summaryUsage">
            输入 {{ statValue(summaryUsage.prompt) }} · 输出 {{ statValue(summaryUsage.completion) }} · 合计 {{ statValue(summaryUsage.total) }}
          </strong>
          <strong v-else>未提供</strong>
        </div>
        <div class="rt-stat">
          <span class="rt-stat-label">事件数 / 结束状态</span>
          <strong>{{ summary.eventCount ?? sortedEvents.length }} · {{ statusLabel(summary.finishedStatus || run?.status) }}</strong>
        </div>
      </div>

      <p class="rt-note">
        模型轮次、耗时和用量均来自已落库的运行时事件；若服务商没有返回 reasoning，则「可见思考摘要」为未提供，本页不会生成或补造思维链。
      </p>

      <div v-if="!groups.length" class="rt-empty">
        这条运行有事件记录，但没有完整的模型轮次事件；请展开下方原始事件查看。
      </div>

      <div v-for="group in groups" :key="group.round" class="rt-round">
        <button
          type="button"
          class="rt-round-head"
          :aria-expanded="isOpen(group.round)"
          @click="toggleRound(group.round)"
        >
          <span class="rt-round-index">第 {{ group.round }} 轮</span>
          <span class="rt-round-main">
            <strong>模型调用</strong>
            <span class="rt-round-sub">
              {{ group.started?.payload?.providerName || group.completed?.payload?.providerName || '模型服务商未提供' }}
              · {{ group.started?.payload?.model || group.completed?.payload?.model || '模型未提供' }}
              · {{ roundTools(group) }} 次工具调用
              · {{ roundDurationMs(group) !== null ? fmtDuration(roundDurationMs(group)) : '耗时未提供' }}
            </span>
          </span>
          <span class="rt-pill" :class="statusTone(roundStatus(group))">{{ statusLabel(roundStatus(group)) }}</span>
          <span class="rt-chevron">{{ isOpen(group.round) ? '▾' : '▸' }}</span>
        </button>

        <div v-show="isOpen(group.round)" class="rt-round-body">
          <div class="rt-meta-row">
            <span>开始 {{ fmtTime(group.started?.time) }}</span>
            <span v-if="group.completed">完成 {{ fmtTime(group.completed.time) }}</span>
            <span>尝试 {{ group.completed?.attempt ?? group.started?.attempt ?? '未提供' }}</span>
            <span>完成原因 {{ group.completed?.payload?.finishReason || '未提供' }}</span>
            <span>耗时 {{ roundDurationMs(group) !== null ? fmtDuration(roundDurationMs(group)) : '未提供' }}</span>
            <span>用量 {{ roundUsageText(group) }}</span>
          </div>

          <div class="rt-section-label">本轮做了什么</div>
          <p class="rt-paragraph">
            {{ roundCompletedText(group) }}
          </p>

          <div class="rt-section-label">模型可见输出</div>
          <pre v-if="outputOf(group)" class="rt-output">{{ outputOf(group) }}</pre>
          <div v-else class="rt-muted">本轮没有可见的文字输出（例如模型直接发起了工具调用）。</div>

          <details class="rt-disclosure">
            <summary>可见思考摘要（{{ reasoningOf(group) ? '已提供' : '未提供' }}）</summary>
            <p class="rt-warning">模型服务商提供的可见思考摘要，非完整思维链。未提供时不生成、不补写。</p>
            <pre v-if="reasoningOf(group)" class="rt-pre">{{ reasoningOf(group) }}</pre>
            <div v-else class="rt-muted">未提供</div>
          </details>

          <div v-if="group.rows.length" class="rt-children">
            <div class="rt-section-label">本轮工具、审批与提问</div>
            <template v-for="(row, ri) in group.rows" :key="row.kind + '-' + ri">
              <div v-if="row.kind === 'tool'" class="rt-node rt-node-tool">
                <div class="rt-node-head">
                  <span class="rt-node-kind">工具</span>
                  <strong>{{ toolHeading(row) }}</strong>
                  <code v-if="toolName(row)" class="rt-code">{{ toolName(row) }}</code>
                  <span class="rt-pill" :class="statusTone(toolStatus(row))">{{ statusLabel(toolStatus(row)) }}</span>
                  <span v-if="row.result?.durationMs !== null && row.result?.durationMs !== undefined" class="rt-node-meta">
                    {{ fmtDuration(row.result.durationMs) }}
                  </span>
                </div>
                <div v-if="row.call" class="rt-kv-line">
                  <span class="rt-label">调用参数</span>
                  <pre class="rt-pre">{{ prettyValue(row.call.payload?.args ?? {}, 8000) || '{}' }}</pre>
                </div>
                <div v-if="row.result" class="rt-kv-line">
                  <span class="rt-label">返回结果</span>
                  <pre class="rt-pre">{{ prettyValue(row.result.payload?.result ?? '', 12000) || '未提供' }}</pre>
                </div>
                <div v-if="row.result?.status === 'error' || row.result?.payload?.ok === false" class="rt-error">
                  {{ row.result.detail || row.call?.detail || '工具执行失败' }}
                </div>
                <div v-if="citationsOfRow(row).length" class="rt-cites">
                  <span class="rt-label">引用来源</span>
                  <template v-for="(c, ci) in citationsOfRow(row)" :key="ci">
                    <a v-if="citationHref(c)" :href="citationHref(c)" target="_blank" rel="noopener noreferrer" class="rt-cite">
                      {{ citationLabel(c) }}
                    </a>
                    <span v-else class="rt-cite">{{ citationLabel(c) }}</span>
                  </template>
                </div>
                <details class="rt-disclosure">
                  <summary>原始事件（调用 / 返回）</summary>
                  <pre class="rt-pre">{{ rawEvent(row) }}</pre>
                </details>
              </div>

              <div v-else-if="row.kind === 'approval'" class="rt-node rt-node-approval">
                <div class="rt-node-head">
                  <span class="rt-node-kind">审批</span>
                  <strong>{{ approvalTitle(row) }}</strong>
                  <span class="rt-pill" :class="statusTone(rowStatus(row))">{{ statusLabel(rowStatus(row)) }}</span>
                </div>
                <p class="rt-muted">{{ row.call?.detail || row.result?.detail || '等待人工审批后继续' }}</p>
                <pre class="rt-pre">{{ prettyValue(row.call?.payload || row.result?.payload || {}, 8000) }}</pre>
                <details class="rt-disclosure">
                  <summary>原始事件</summary>
                  <pre class="rt-pre">{{ rawEvent(row) }}</pre>
                </details>
              </div>

              <div v-else-if="row.kind === 'question'" class="rt-node rt-node-question">
                <div class="rt-node-head">
                  <span class="rt-node-kind">用户提问</span>
                  <strong>{{ questionTitle(row) }}</strong>
                  <span class="rt-pill" :class="statusTone(rowStatus(row))">{{ statusLabel(rowStatus(row)) }}</span>
                </div>
                <pre class="rt-pre">{{ prettyValue(row.call?.payload || row.result?.payload || {}, 8000) }}</pre>
                <details class="rt-disclosure">
                  <summary>原始事件</summary>
                  <pre class="rt-pre">{{ rawEvent(row) }}</pre>
                </details>
              </div>

              <div v-else class="rt-node">
                <div class="rt-node-head">
                  <span class="rt-node-kind">事件</span>
                  <strong>{{ row.event?.title || row.event?.type || '事件' }}</strong>
                  <span class="rt-pill" :class="statusTone(row.event?.status)">{{ statusLabel(row.event?.status) }}</span>
                </div>
                <p v-if="row.event?.detail" class="rt-muted">{{ row.event.detail }}</p>
                <pre class="rt-pre">{{ rawEvent(row) }}</pre>
              </div>
            </template>
          </div>

          <div class="rt-next">
            <span class="rt-label">下一步</span> {{ roundNext(group) }}
          </div>

          <details class="rt-disclosure">
            <summary>本轮原始事件（{{ group.children.length + (group.started?.seq ? 1 : 0) + (group.completed ? 1 : 0) }} 条）</summary>
            <pre class="rt-pre">{{ prettyValue([group.started, ...group.children, group.completed].filter(Boolean), 30000) }}</pre>
          </details>
        </div>
      </div>

      <details class="rt-disclosure rt-raw">
        <summary>查看全部原始事件 JSON（管理员排障视图）</summary>
        <pre class="rt-pre">{{ prettyValue(sortedEvents, 40000) }}</pre>
      </details>
    </template>
  </section>
</template>

<style scoped>
.rt { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.rt-head { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-start; justify-content: space-between; }
.rt-title { margin: 0; font-size: 15px; font-weight: 600; color: var(--el-text-color-primary); }
.rt-sub { margin: 4px 0 0; font-size: 12px; line-height: 19px; color: var(--el-text-color-secondary); }
.rt-tools { display: flex; flex-wrap: wrap; gap: 8px; }
.rt-link-btn { border: 1px solid var(--el-border-color); border-radius: 4px; background: transparent; padding: 4px 9px; font-size: 12px; color: var(--el-color-primary); cursor: pointer; }
.rt-link-btn:hover { background: var(--el-fill-color-light); }
.rt-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 8px; }
.rt-stat { padding: 9px 11px; border: 1px solid var(--el-border-color-lighter); border-radius: 7px; background: var(--el-fill-color-light); display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.rt-stat-label { font-size: 11px; color: var(--el-text-color-secondary); }
.rt-stat strong { font-weight: 600; font-size: 12px; line-height: 18px; overflow-wrap: anywhere; }
.rt-note { margin: 0; font-size: 12px; line-height: 18px; color: var(--el-text-color-secondary); }
.rt-round { border: 1px solid var(--el-border-color-lighter); border-radius: 8px; overflow: hidden; background: var(--el-bg-color); }
.rt-round-head { width: 100%; border: 0; background: var(--el-fill-color-light); padding: 10px 12px; display: flex; align-items: center; gap: 10px; text-align: left; cursor: pointer; color: var(--el-text-color-primary); }
.rt-round-head:hover { background: var(--el-fill-color); }
.rt-round-index { flex: none; border-radius: 5px; padding: 2px 7px; background: var(--el-color-primary-light-9); color: var(--el-color-primary); font-size: 12px; font-weight: 600; }
.rt-round-main { display: flex; flex-direction: column; min-width: 0; gap: 2px; flex: 1; }
.rt-round-main strong { font-size: 13px; }
.rt-round-sub { font-size: 12px; color: var(--el-text-color-secondary); overflow-wrap: anywhere; }
.rt-chevron { flex: none; color: var(--el-text-color-secondary); }
.rt-round-body { padding: 12px; display: flex; flex-direction: column; gap: 9px; border-top: 1px solid var(--el-border-color-lighter); }
.rt-meta-row { display: flex; flex-wrap: wrap; gap: 5px 14px; font-size: 12px; line-height: 18px; color: var(--el-text-color-secondary); }
.rt-section-label { font-size: 12px; font-weight: 600; color: var(--el-text-color-regular); margin-top: 3px; }
.rt-paragraph { margin: 0; font-size: 12px; line-height: 19px; color: var(--el-text-color-secondary); overflow-wrap: anywhere; }
.rt-output { margin: 0; max-height: 360px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font-size: 12px; line-height: 19px; background: var(--el-fill-color-light); border-radius: 5px; padding: 9px 10px; color: var(--el-text-color-primary); }
.rt-pre { margin: 0; max-height: 300px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; line-height: 17px; padding: 7px 8px; border-radius: 4px; background: var(--el-fill-color-light); color: var(--el-text-color-regular); }
.rt-disclosure { font-size: 12px; }
.rt-disclosure summary { cursor: pointer; color: var(--el-color-primary); }
.rt-disclosure .rt-pre { margin-top: 5px; }
.rt-warning { color: var(--el-color-warning); margin: 4px 0; font-size: 12px; line-height: 18px; }
.rt-children { display: flex; flex-direction: column; gap: 7px; }
.rt-node { padding: 8px 10px; border: 1px solid var(--el-border-color-lighter); border-left: 3px solid var(--el-color-primary-light-5); border-radius: 5px; min-width: 0; display: flex; flex-direction: column; gap: 5px; }
.rt-node-approval { border-left-color: var(--el-color-warning); }
.rt-node-question { border-left-color: var(--el-color-success); }
.rt-node-head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 12px; }
.rt-node-head strong { font-weight: 600; overflow-wrap: anywhere; }
.rt-node-kind { font-size: 11px; padding: 1px 5px; border-radius: 3px; background: var(--el-fill-color); color: var(--el-text-color-secondary); }
.rt-node-meta { color: var(--el-text-color-secondary); font-size: 11px; }
.rt-code { font-size: 11px; color: var(--el-text-color-secondary); }
.rt-kv-line { display: flex; flex-direction: column; gap: 3px; }
.rt-label { font-size: 11px; color: var(--el-text-color-secondary); }
.rt-cites { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
.rt-cite { font-size: 12px; color: var(--el-color-primary); text-decoration: none; overflow-wrap: anywhere; }
.rt-cite:hover { text-decoration: underline; }
.rt-pill { display: inline-block; flex: none; border-radius: 999px; padding: 1px 7px; font-size: 11px; font-weight: 500; background: var(--el-fill-color); color: var(--el-text-color-secondary); }
.rt-pill.is-ok { background: var(--el-color-success-light-9); color: var(--el-color-success); }
.rt-pill.is-bad { background: var(--el-color-danger-light-9); color: var(--el-color-danger); }
.rt-pill.is-running { background: var(--el-color-primary-light-9); color: var(--el-color-primary); }
.rt-pill.is-pending { background: var(--el-color-warning-light-9); color: var(--el-color-warning); }
.rt-next { margin-top: 2px; border-top: 1px dashed var(--el-border-color-lighter); padding-top: 7px; font-size: 12px; line-height: 18px; color: var(--el-text-color-secondary); }
.rt-muted { font-size: 12px; line-height: 18px; color: var(--el-text-color-secondary); margin: 0; }
.rt-error { padding: 7px 8px; border-radius: 4px; background: var(--el-color-danger-light-9); color: var(--el-color-danger); white-space: pre-wrap; overflow-wrap: anywhere; font-size: 12px; }
.rt-empty { padding: 14px; text-align: center; font-size: 12px; color: var(--el-text-color-secondary); border: 1px dashed var(--el-border-color); border-radius: 6px; }
.rt-legacy { border: 1px solid var(--el-color-warning-light-5); border-radius: 8px; padding: 12px; background: var(--el-color-warning-light-9); }
.rt-legacy-title { font-size: 13px; font-weight: 600; color: var(--el-color-warning); }
.rt-legacy-copy { font-size: 12px; line-height: 19px; color: var(--el-text-color-secondary); margin-top: 5px; }
.rt-legacy-list { display: flex; flex-direction: column; gap: 6px; margin-top: 9px; }
.rt-legacy-step { border: 1px solid var(--el-border-color-lighter); border-radius: 5px; padding: 7px 9px; background: var(--el-bg-color); font-size: 12px; }
.rt-legacy-step summary { cursor: pointer; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.rt-legacy-step summary span, .rt-legacy-step summary code { font-size: 11px; color: var(--el-text-color-secondary); }
.rt-pre-label { font-size: 11px; color: var(--el-text-color-secondary); margin-top: 5px; }
.rt-raw { margin-top: 4px; }
@media (max-width: 600px) {
  .rt-round-head { align-items: flex-start; flex-wrap: wrap; }
  .rt-round-main { flex-basis: calc(100% - 80px); }
  .rt-stats { grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); }
}
</style>