<script lang="ts" setup>
import { computed, reactive, watch } from 'vue';

import type { OctopWorkflow } from '#/api/ppt';

const props = withDefaults(defineProps<{ workflow: OctopWorkflow | null; retrying?: boolean }>(), {
  retrying: false,
});
const emit = defineEmits<{ (e: 'retry'): void }>();

const STAGE_DEFS = [
  { key: 'S0', name: '数据准备' },
  { key: 'S1', name: '用户确认提示词（一次性快照）' },
  { key: 'S2', name: '模型生成结构化大纲' },
  { key: 'S3', name: '逐节撰写 / PPT 大纲整理' },
  { key: 'S4', name: '质量检查' },
  { key: 'S5', name: '渲染并校验交付文件' },
  { key: 'S6', name: '归档产物并完成' },
];

const open = reactive<Record<string, boolean>>({});
const rows = computed(() => {
  const byKey = new Map((props.workflow?.stages || []).map((s) => [s.key, s]));
  return STAGE_DEFS.map((def) => ({ ...def, stage: byKey.get(def.key) }));
});
const doneCount = computed(
  () => (props.workflow?.stages || []).filter((s) => ['ok', 'skipped'].includes(String(s.status))).length,
);
const allOpen = computed(() => rows.value.every((r) => !!open[r.key]));
const totalStageMs = computed(() =>
  (props.workflow?.stages || []).reduce((n, s) => n + Number(s.durationMs || 0), 0),
);

watch(
  () => [props.workflow?.taskId, props.workflow?.stageKey, props.workflow?.status],
  () => {
    const wf = props.workflow;
    if (!wf) return;
    const cur = wf.stageKey || '';
    const failed = wf.status === 'failed' || wf.status === 'interrupted';
    if (cur && (failed || wf.status === 'running')) open[cur] = true;
  },
  { immediate: true },
);

function isOpen(key: string) {
  return !!open[key];
}
function toggle(key: string) {
  open[key] = !open[key];
}
function toggleAll() {
  const target = !allOpen.value;
  for (const r of rows.value) open[r.key] = target;
}
function statusText(status?: string) {
  return ({ ok: '完成', running: '进行中', failed: '失败', skipped: '跳过', pending: '未开始' } as Record<string, string>)[String(status || 'pending')] || String(status || '未开始');
}
function workflowStatusText(status?: string) {
  return ({ done: '已完成', running: '运行中', failed: '失败', interrupted: '已中断' } as Record<string, string>)[String(status || '')] || String(status || '未开始');
}
function statusClass(status?: string) {
  const s = String(status || '');
  if (['failed', 'interrupted'].includes(s)) return 'bg-rose-50 text-rose-700 dark:bg-rose-900/30 dark:text-rose-300';
  if (s === 'running') return 'bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300';
  if (['ok', 'done', 'skipped'].includes(s)) return 'bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300';
  return 'bg-gray-100 text-gray-500 dark:bg-gray-800 dark:text-gray-400';
}
function dotClass(status?: string) {
  const s = String(status || '');
  if (['failed', 'interrupted'].includes(s)) return 'bg-rose-500 text-white';
  if (s === 'running') return 'animate-pulse bg-blue-500 text-white';
  if (['ok', 'done'].includes(s)) return 'bg-emerald-500 text-white';
  if (s === 'skipped') return 'bg-gray-400 text-white';
  return 'bg-gray-100 text-gray-400 dark:bg-gray-800';
}
function fmtMs(ms?: number | null) {
  const n = Number(ms || 0);
  if (!n) return '—';
  if (n < 1000) return n + ' ms';
  if (n < 60000) return (n / 1000).toFixed(1) + ' 秒';
  return Math.floor(n / 60000) + ' 分 ' + Math.round((n % 60000) / 1000) + ' 秒';
}
function usageText(usage: any) {
  if (!usage || typeof usage !== 'object') return '用量：未提供';
  const p = typeof usage.prompt_tokens === 'number' ? usage.prompt_tokens : null;
  const c = typeof usage.completion_tokens === 'number' ? usage.completion_tokens : null;
  const t = typeof usage.total_tokens === 'number' ? usage.total_tokens : null;
  if (p === null && c === null && t === null) return '用量：未提供';
  const parts: string[] = [];
  if (p !== null) parts.push('输入 ' + p);
  if (c !== null) parts.push('输出 ' + c);
  if (t !== null) parts.push('合计 ' + t);
  return '用量：' + parts.join(' · ');
}
function usageIsKnown(usage: any) {
  return !!usage && typeof usage === 'object' && ['prompt_tokens', 'completion_tokens', 'total_tokens'].some((k) => typeof usage[k] === 'number');
}
const totalUsageText = computed(() => {
  const u = props.workflow?.state?.usageTotal;
  return usageIsKnown(u) ? usageText(u).replace('用量：', '') : '未提供';
});
function pretty(value: any) {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value ?? '');
  }
}
function hasObject(value: any) {
  return !!value && typeof value === 'object' && Object.keys(value).length > 0;
}
function outlineSections(stage: any) {
  const outline = stage?.outputJson?.outline;
  if (Array.isArray(outline)) {
    return outline.map((slide: any, i: number) => ({
      key: 'slide-' + (i + 1),
      title: slide?.title || '未命名幻灯片',
      bullets: Array.isArray(slide?.bullets) ? slide.bullets : [],
    }));
  }
  return outline?.sections || [];
}
function draftSections(stage: any) {
  return stage?.outputJson?.sections || [];
}
function qualityChecks(stage: any) {
  const checks = stage?.outputJson?.deterministic?.checks;
  return Array.isArray(checks) ? checks : [];
}
const templateNotices = computed(() => {
  const out: Array<{ key: string; name: string; reason: string }> = [];
  const seen = new Set<string>();
  for (const stage of props.workflow?.stages || []) {
    const tpl = stage?.outputJson?.template;
    if (!tpl || typeof tpl !== 'object') continue;
    if (tpl.applied === true) continue;
    if (tpl.applied === false || tpl.supported === false) {
      const name = String(tpl.name || tpl.fileName || '上传模板');
      const reason = String(tpl.reason || '该模板未套用，最终文件使用内置样式。');
      const sig = name + '|' + reason;
      if (!seen.has(sig)) {
        seen.add(sig);
        out.push({ key: stage?.key + '-' + out.length, name, reason });
      }
    }
  }
  return out;
});
function visibleEvents(stage: any) {
  const ev = Array.isArray(stage?.events) ? stage.events : [];
  let lastProgress: any = null;
  const out: any[] = [];
  for (const e of ev) {
    if (String(e?.kind || '') === 'progress') lastProgress = e;
    else out.push(e);
  }
  if (lastProgress && stage?.status === 'running') out.push(lastProgress);
  return out;
}
function eventExtras(ev: any) {
  if (!ev || typeof ev !== 'object') return '';
  const skip = new Set(['at', 'kind', 'detail']);
  const rest = Object.fromEntries(Object.entries(ev).filter(([k]) => !skip.has(k)));
  return Object.keys(rest).length ? pretty(rest) : '';
}
function eventTime(at: any) {
  const d = new Date(Number(at || 0));
  if (!at) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
}
</script>

<template>
  <section
    v-if="workflow"
    class="wf-card mb-3 overflow-hidden rounded-xl bg-white ring-1 ring-gray-200/70 dark:bg-gray-900 dark:ring-gray-700/60"
    aria-label="报告与 PPT 工作流执行过程"
  >
    <div class="flex flex-wrap items-center gap-2 border-b px-3 py-2 dark:border-gray-700">
      <span class="text-xs font-semibold text-gray-700 dark:text-gray-200">S0–S6 持久化执行过程</span>
      <span class="rounded px-1.5 py-0.5 text-[11px] font-medium" :class="statusClass(workflow.status)">
        {{ workflowStatusText(workflow.status) }}
      </span>
      <span class="text-[11px] text-gray-400">已记录 {{ doneCount }} / 7 阶段</span>
      <span v-if="Number(workflow.attempts || 1) > 1" class="text-[11px] text-amber-600">第 {{ workflow.attempts }} 轮执行</span>
      <span class="text-[11px] text-gray-400">任务 {{ workflow.taskId || workflow.id }}</span>
      <button
        type="button"
        class="ml-auto rounded border border-gray-200 px-2 py-0.5 text-[11px] text-gray-600 hover:bg-gray-50 dark:border-gray-600 dark:text-gray-300"
        @click="toggleAll"
      >
        {{ allOpen ? '收起全部' : '展开全部' }}
      </button>
    </div>

    <div class="flex flex-wrap gap-x-5 gap-y-1 border-b bg-gray-50 px-3 py-2 text-[11px] text-gray-500 dark:border-gray-700 dark:bg-gray-800/50 dark:text-gray-400">
      <span>当前阶段 <b class="text-gray-700 dark:text-gray-200">{{ workflow.stageKey || '—' }} · {{ workflow.stageTitle || '' }}</b></span>
      <span>阶段累计耗时 {{ fmtMs(totalStageMs) }}</span>
      <span>总用量（token）{{ totalUsageText }}</span>
      <span v-if="workflow.runId">run #{{ workflow.runId }}</span>
      <span v-if="workflow.state?.traceId">trace {{ String(workflow.state.traceId).slice(0, 12) }}</span>
      <span v-if="workflow.conversationId">对话 #{{ workflow.conversationId }}</span>
    </div>

    <div
      v-if="workflow.error"
      class="border-b border-rose-200 bg-rose-50 px-3 py-2 text-[11px] text-rose-700 dark:border-rose-900 dark:bg-rose-950/30 dark:text-rose-300"
    >
      <div class="break-words">失败/中断原因：{{ workflow.error }}</div>
      <div v-if="workflow.retryable" class="mt-1.5 flex flex-wrap items-center gap-2">
        <span>已完成的阶段与冻结提示词会保留，重试不会再次确认预览。</span>
        <button
          type="button"
          class="rounded border border-rose-300 bg-white px-2 py-1 font-medium text-rose-700 hover:bg-rose-100 disabled:opacity-50 dark:border-rose-700 dark:bg-gray-900 dark:text-rose-300"
          :disabled="retrying"
          @click="emit('retry')"
        >
          {{ retrying ? '正在继续…' : '从失败阶段重试' }}
        </button>
      </div>
    </div>

    <div
      v-if="templateNotices.length"
      class="border-b border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200"
    >
      <div class="font-semibold">上传模板未套用</div>
      <div v-for="notice in templateNotices" :key="notice.key" class="mt-0.5 break-words">
        {{ notice.name }}：{{ notice.reason }}
      </div>
    </div>

    <ol class="space-y-1 p-2">
      <li
        v-for="r in rows"
        :key="r.key"
        class="rounded-lg border border-transparent"
        :class="r.stage?.status === 'running' ? 'border-blue-200 bg-blue-50/30 dark:border-blue-900 dark:bg-blue-950/10' : ''"
      >
        <button
          type="button"
          class="flex w-full items-start gap-2 rounded-lg px-2 py-2 text-left transition hover:bg-gray-50 dark:hover:bg-gray-800/60"
          :aria-expanded="isOpen(r.key)"
          @click="toggle(r.key)"
        >
          <span class="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold" :class="dotClass(r.stage?.status)">
            {{ r.key }}
          </span>
          <span class="min-w-0 flex-1">
            <span class="block text-xs font-medium text-gray-700 dark:text-gray-200">{{ r.stage?.name || r.name }}</span>
            <span class="block text-[11px] leading-4 text-gray-400">
              {{ r.stage?.status === 'running' ? '正在执行 · ' : '' }}{{ r.stage?.inputSummary || (r.stage ? '点击查看输入、输出与过程事件' : '尚未开始') }}
            </span>
          </span>
          <span class="shrink-0 rounded px-1.5 py-0.5 text-[10px]" :class="statusClass(r.stage?.status)">{{ statusText(r.stage?.status) }}</span>
          <span class="mt-0.5 shrink-0 text-[11px] text-gray-400">{{ isOpen(r.key) ? '▾' : '▸' }}</span>
        </button>

        <div v-if="isOpen(r.key)" class="space-y-3 border-t px-3 py-3 dark:border-gray-700">
          <div v-if="!r.stage" class="text-[11px] text-gray-400">尚未开始；上一阶段完成后会在这里记录真实输入、输出与事件。</div>
          <template v-else>
            <div class="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-gray-500 dark:text-gray-400">
              <span>第 {{ r.stage.attempt || 1 }} 次尝试</span>
              <span>耗时 {{ fmtMs(r.stage.durationMs) }}</span>
              <span v-if="r.stage.providerName">服务商 {{ r.stage.providerName }}</span>
              <span v-if="r.stage.model">模型 {{ r.stage.model }}</span>
              <span v-if="r.stage.startedAt">开始 {{ eventTime(r.stage.startedAt * 1000) }}</span>
            </div>
            <div v-if="r.stage.error" class="rounded bg-rose-50 px-2 py-1.5 text-[11px] break-words text-rose-700 dark:bg-rose-950/30 dark:text-rose-300">
              {{ r.stage.error }}
            </div>

            <div v-if="r.key === 'S4' && r.stage.outputJson?.deterministic" class="rounded border border-emerald-200 bg-emerald-50/50 px-2 py-2 text-[11px] dark:border-emerald-900 dark:bg-emerald-950/20">
              <div class="font-medium">质量门（S4）</div>
              <div>确定性检查：{{ r.stage.outputJson.deterministic.passed ? '通过' : '未通过' }}</div>
              <div v-if="r.stage.outputJson.review">模型复核：{{ r.stage.outputJson.review.passed ? '通过' : '未通过' }}</div>
              <div v-if="qualityChecks(r.stage).length" class="mt-1 space-y-0.5">
                <div v-for="check in qualityChecks(r.stage)" :key="check.key || check.label" class="flex flex-wrap gap-1.5">
                  <span :class="check.passed ? 'text-emerald-700 dark:text-emerald-300' : 'text-rose-700 dark:text-rose-300'">{{ check.passed ? '✓' : '✗' }}</span>
                  <span class="font-medium">{{ check.label || check.key }}</span>
                  <span class="text-gray-500 dark:text-gray-400">{{ check.detail || '' }}</span>
                </div>
              </div>
              <div v-if="r.stage.outputJson.deterministic.issues?.length" class="mt-1 text-amber-700 dark:text-amber-300">
                {{ pretty(r.stage.outputJson.deterministic.issues) }}
              </div>
            </div>

            <div v-if="outlineSections(r.stage).length" class="rounded border px-2 py-2 dark:border-gray-700">
              <div class="mb-1 text-[11px] font-medium text-gray-600 dark:text-gray-300">通过校验的结构化大纲</div>
              <div v-for="sec in outlineSections(r.stage)" :key="sec.key || sec.title" class="border-t border-gray-100 py-1.5 first:border-t-0 dark:border-gray-800">
                <div class="text-xs">{{ sec.title }}</div>
                <ul v-if="sec.bullets?.length" class="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-gray-500 dark:text-gray-400">
                  <li v-for="(bullet, bi) in sec.bullets" :key="bi">{{ bullet }}</li>
                </ul>
                <div v-else class="text-[11px] text-gray-400">目标 {{ sec.targetChars || '—' }} 字 · {{ sec.purpose || '' }}</div>
              </div>
            </div>

            <div v-if="draftSections(r.stage).length" class="space-y-2">
              <div class="text-[11px] font-medium text-gray-600 dark:text-gray-300">逐节草稿（真实输出全文）</div>
              <div v-for="sec in draftSections(r.stage)" :key="sec.key || sec.title" class="rounded border px-2 py-2 dark:border-gray-700">
                <div class="flex flex-wrap items-center gap-2 text-xs font-medium">
                  <span>{{ sec.title }}</span>
                  <span v-if="sec.attempt" class="text-[10px] font-normal text-gray-400">第 {{ sec.attempt }} 次</span>
                  <span v-if="sec.citations?.length" class="text-[10px] font-normal text-emerald-600">引用 {{ sec.citations.length }} 处来源</span>
                </div>
                <pre class="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] leading-5 text-gray-600 dark:text-gray-300">{{ sec.text || '' }}</pre>
              </div>
            </div>

            <details v-if="hasObject(r.stage.inputRef)" class="rounded border dark:border-gray-700">
              <summary class="cursor-pointer px-2 py-1.5 text-[11px] font-medium text-gray-600 dark:text-gray-300">输入与来源快照（系统 / 模板 / 用户片段）</summary>
              <pre class="max-h-80 overflow-auto border-t whitespace-pre-wrap break-words p-2 font-mono text-[11px] leading-5 text-gray-600 dark:border-gray-700 dark:text-gray-300">{{ pretty(r.stage.inputRef) }}</pre>
            </details>
            <details v-if="r.stage.outputText" class="rounded border dark:border-gray-700">
              <summary class="cursor-pointer px-2 py-1.5 text-[11px] font-medium text-gray-600 dark:text-gray-300">输出全文（{{ String(r.stage.outputText).length }} 字）</summary>
              <pre class="max-h-96 overflow-auto border-t whitespace-pre-wrap break-words p-2 font-mono text-[11px] leading-5 text-gray-600 dark:border-gray-700 dark:text-gray-300">{{ r.stage.outputText }}</pre>
            </details>
            <details v-if="hasObject(r.stage.outputJson)" class="rounded border dark:border-gray-700">
              <summary class="cursor-pointer px-2 py-1.5 text-[11px] font-medium text-gray-600 dark:text-gray-300">结构化输出（JSON）</summary>
              <pre class="max-h-96 overflow-auto border-t whitespace-pre-wrap break-words p-2 font-mono text-[11px] leading-5 text-gray-600 dark:border-gray-700 dark:text-gray-300">{{ pretty(r.stage.outputJson) }}</pre>
            </details>

            <div class="flex flex-wrap gap-x-4 text-[11px]" :class="usageIsKnown(r.stage.usage) ? 'text-gray-500 dark:text-gray-400' : 'text-gray-400'">
              <span>{{ usageText(r.stage.usage) }}</span>
              <span>阶段耗时 {{ fmtMs(r.stage.durationMs) }}</span>
            </div>

            <div v-if="visibleEvents(r.stage).length" class="rounded border dark:border-gray-700">
              <div class="border-b px-2 py-1.5 text-[11px] font-medium text-gray-600 dark:border-gray-700 dark:text-gray-300">过程事件（{{ visibleEvents(r.stage).length }}）</div>
              <div class="max-h-80 space-y-1.5 overflow-auto p-2">
                <div v-for="(ev, ei) in visibleEvents(r.stage)" :key="ei" class="text-[11px] leading-5">
                  <span class="mr-1.5 font-mono text-gray-400">{{ eventTime(ev.at) }}</span>
                  <span class="mr-1.5 rounded bg-gray-100 px-1 font-mono text-[10px] text-gray-500 dark:bg-gray-800 dark:text-gray-400">{{ ev.kind }}</span>
                  <span class="break-words text-gray-600 dark:text-gray-300">{{ ev.detail }}</span>
                  <details v-if="eventExtras(ev)" class="mt-0.5 pl-1">
                    <summary class="cursor-pointer text-[10px] text-gray-400">事件附加数据</summary>
                    <pre class="mt-1 max-h-52 overflow-auto whitespace-pre-wrap break-words rounded bg-gray-50 p-1.5 font-mono text-[10px] leading-4 text-gray-500 dark:bg-gray-800 dark:text-gray-400">{{ eventExtras(ev) }}</pre>
                  </details>
                </div>
              </div>
            </div>
          </template>
        </div>
      </li>
    </ol>
  </section>
</template>
