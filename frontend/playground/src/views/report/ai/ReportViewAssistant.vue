<script lang="ts" setup>
import type { AiChatPreview } from '#/api/ai/prompt';
import type {
  ReportViewChange,
  ReportViewHistoryItem,
  ReportViewPreferencesState,
} from '#/api/ai/viewPreference';

import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';

import { promptApiErrorMessage } from '#/api/ai/prompt';
import {
  normalizeReportViewPrefs,
  viewPreferenceApi,
} from '#/api/ai/viewPreference';
import PromptPreviewDialog from '#/components/ai-prompt-preview/PromptPreviewDialog.vue';
import {
  isPreviewExpired,
  previewSecondsLeft as secondsUntilPreviewExpiry,
} from '#/components/ai-prompt-preview/prompt-preview';
import { message } from 'ant-design-vue';
import { ElMessageBox } from 'element-plus';

interface Props {
  modelValue: boolean;
  /** 由阅读页统一读取并持有；确认或恢复默认后通过 saved 事件回写。 */
  state: ReportViewPreferencesState | null;
  loading?: boolean;
  loadError?: string;
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  loadError: '',
});

const emit = defineEmits<{
  'update:modelValue': [value: boolean];
  saved: [state: ReportViewPreferencesState];
  'retry-load': [];
}>();

interface LastApplied {
  changes: ReportViewChange[];
  source: 'ai' | 'local';
  warning: string;
  providerName: string;
  model: string;
  updatedAt: string;
}

const instruction = ref('');
const instructionError = ref('');
const actionError = ref('');
const resetting = ref(false);
const lastResult = ref<LastApplied | null>(null);

const scrollRef = ref<HTMLElement | null>(null);
const instructionInputRef = ref<HTMLTextAreaElement | null>(null);

// ── 提示词冻结预览：preview → 用户确认 → confirm 消费快照 ──────────────────
const previewDialogOpen = ref(false);
const previewData = ref<AiChatPreview | null>(null);
const previewLoading = ref(false);
const previewConfirming = ref(false);
const previewError = ref('');
/** 当前预览服务端实际使用的调整要求（对话框编辑区的基线）。 */
const previewInstruction = ref('');
/** 最近一次请求预览所用的文本（含失败后重新查看），不会绕过预览直接调用模型。 */
const lastRequestedInstruction = ref('');
const previewSequence = ref(0);
const previewNow = ref(Date.now());
let previewClock: ReturnType<typeof setInterval> | null = null;

const previewExpired = computed(() =>
  previewData.value
    ? isPreviewExpired(previewData.value, previewNow.value)
    : false,
);
const previewSecondsLeft = computed(() =>
  previewData.value
    ? secondsUntilPreviewExpiry(previewData.value, previewNow.value)
    : 0,
);

function stopPreviewClock() {
  if (previewClock !== null) {
    clearInterval(previewClock);
    previewClock = null;
  }
}

function startPreviewClock() {
  stopPreviewClock();
  previewNow.value = Date.now();
  if (previewData.value) {
    previewClock = setInterval(() => {
      previewNow.value = Date.now();
    }, 1000);
  }
}

watch(previewData, () => startPreviewClock(), { flush: 'post' });
onBeforeUnmount(stopPreviewClock);

const hasState = computed(() => !!props.state);
const controlsDisabled = computed(
  () =>
    !hasState.value ||
    props.loading ||
    resetting.value ||
    previewLoading.value ||
    previewConfirming.value,
);
const composerDisabled = computed(
  () => controlsDisabled.value || previewDialogOpen.value,
);
const instructionLength = computed(() => instruction.value.length);
const submitDisabled = computed(
  () =>
    composerDisabled.value ||
    instructionLength.value > 1000 ||
    !instruction.value.trim(),
);

const prefSummary = computed(() => {
  const state = props.state;
  if (!state) return [];
  const p = normalizeReportViewPrefs(state.prefs);
  const labels = state.labels || ({} as ReportViewPreferencesState['labels']);
  const themeLabel =
    p.theme === 'warm' ? '暖色纸张' : p.theme === 'print' ? '打印黑白' : '默认';
  return [
    { key: 'fontSize', label: labels.fontSize || '正文字号', value: p.fontSize + ' px' },
    {
      key: 'lineHeight',
      label: labels.lineHeight || '行距',
      value: Number(p.lineHeight.toFixed(2)) + ' 倍',
    },
    {
      key: 'paperWidth',
      label: labels.paperWidth || '阅读宽度',
      value: p.paperWidth === 'wide' ? '宽幅' : '标准',
    },
    {
      key: 'density',
      label: labels.density || '内容密度',
      value: p.density === 'compact' ? '紧凑' : '舒适',
    },
    {
      key: 'tocVisible',
      label: labels.tocVisible || '目录',
      value: p.tocVisible ? '显示' : '隐藏',
    },
    { key: 'theme', label: labels.theme || '纸张风格', value: themeLabel },
  ];
});

function historyKey(item: ReportViewHistoryItem, index: number): string {
  return item.role + '-' + String(item.id) + '-' + String(index);
}

function sourceLabel(item: ReportViewHistoryItem): string {
  return item.source === 'local' ? '本地规则兜底' : 'AI 建议';
}

function assistantMeta(item: ReportViewHistoryItem): string {
  return [item.providerName, item.model].filter(Boolean).join(' · ');
}

function scrollToBottom() {
  void nextTick(() => {
    const el = scrollRef.value;
    if (el) el.scrollTop = el.scrollHeight;
  });
}

// 首次加载出历史、或确认后新增一轮对话时，滚动抽屉内部到最新消息；
// 不会调用全局 scrollIntoView，阅读页正文滚动区不受影响。
watch(
  [() => props.modelValue, () => props.state?.history.length ?? 0],
  ([open]) => {
    if (!open) return;
    if ((props.state?.history.length ?? 0) > 0) scrollToBottom();
    else void nextTick(() => instructionInputRef.value?.focus());
  },
  { flush: 'post' },
);

watch(instruction, () => {
  if (instructionError.value) instructionError.value = '';
});

function clearPendingPreview() {
  previewSequence.value += 1;
  previewLoading.value = false;
  previewError.value = '';
  previewData.value = null;
  previewDialogOpen.value = false;
}

function closeDrawer() {
  // confirm 已发出时不可关闭：先让服务端给出确定结果，避免用户误以为没保存。
  if (previewConfirming.value) return;
  clearPendingPreview();
  emit('update:modelValue', false);
}

function onDrawerUpdate(value: boolean) {
  if (value) emit('update:modelValue', true);
  else closeDrawer();
}

/** 生成冻结预览（绝不调用模型，也不保存偏好）。 */
async function requestPreview(text: string) {
  const trimmed = text.trim();
  if (!trimmed) {
    previewError.value = '请先填写想让 AI 怎样调整页面展示。';
    previewDialogOpen.value = true;
    return;
  }
  if (trimmed.length > 1000) {
    previewError.value = '调整要求最多 1000 个字符，请精简后再试。';
    previewDialogOpen.value = true;
    return;
  }
  const seq = previewSequence.value + 1;
  previewSequence.value = seq;
  lastRequestedInstruction.value = trimmed;
  previewError.value = '';
  // 重新预览时保留旧 previewData 直到响应返回，避免共用对话框的编辑草稿被清空；
  // loading 已使旧快照不可确认，新响应带来新的 previewId/previewHash 后才可确认。
  previewDialogOpen.value = true;
  previewLoading.value = true;
  try {
    const preview = await viewPreferenceApi.preview(trimmed);
    if (seq !== previewSequence.value || !previewDialogOpen.value) return;
    previewData.value = preview;
    previewInstruction.value = trimmed;
    previewNow.value = Date.now();
  } catch (error) {
    if (seq !== previewSequence.value || !previewDialogOpen.value) return;
    previewData.value = null;
    previewError.value = promptApiErrorMessage(
      error,
      '生成提示词预览失败，请稍后重试',
    );
  } finally {
    if (seq === previewSequence.value) previewLoading.value = false;
  }
}

async function submitInstruction() {
  if (controlsDisabled.value || previewDialogOpen.value) return;
  instructionError.value = '';
  actionError.value = '';
  const trimmed = instruction.value.trim();
  if (!trimmed) {
    instructionError.value = '先告诉 AI 你想怎么调整，例如“把字号调大一点”。';
    return;
  }
  if (trimmed.length > 1000) {
    instructionError.value = '调整要求最多 1000 个字符，请精简后再试。';
    return;
  }
  instruction.value = trimmed;
  await requestPreview(trimmed);
}

function applySuggestion(text: string) {
  if (controlsDisabled.value || previewDialogOpen.value) return;
  instructionError.value = '';
  actionError.value = '';
  instruction.value = text;
  void submitInstruction();
}

async function retryPreview() {
  if (previewLoading.value || previewConfirming.value) return;
  const text = lastRequestedInstruction.value.trim() || instruction.value.trim();
  if (!text) {
    previewError.value = '没有可用的调整要求，请关闭后重新输入。';
    return;
  }
  await requestPreview(text);
}

async function handleRepreview(text: string) {
  if (previewLoading.value || previewConfirming.value) return;
  const trimmed = text.trim();
  if (!trimmed) return;
  instruction.value = trimmed;
  await requestPreview(trimmed);
}

function onPreviewDialogVisibility(value: boolean) {
  if (value) {
    previewDialogOpen.value = true;
    return;
  }
  // 确认请求在途时不关闭；普通取消/加载中关闭都不发送，并让旧响应失效。
  if (previewConfirming.value) return;
  previewSequence.value += 1;
  previewLoading.value = false;
  previewError.value = '';
  previewData.value = null;
  previewDialogOpen.value = false;
}

async function confirmPreview() {
  const current = previewData.value;
  if (
    !current ||
    previewLoading.value ||
    previewConfirming.value ||
    controlsDisabled.value
  ) {
    return;
  }
  if (previewExpired.value) {
    previewError.value = '本次预览已过期，请点击“重新查看”生成新的预览后再确认。';
    previewData.value = null;
    return;
  }
  previewConfirming.value = true;
  previewError.value = '';
  try {
    const result = await viewPreferenceApi.confirm(
      current.previewId,
      current.previewHash,
    );
    previewData.value = null;
    previewDialogOpen.value = false;
    previewInstruction.value = '';
    lastRequestedInstruction.value = '';
    instruction.value = '';
    instructionError.value = '';
    actionError.value = '';
    lastResult.value = {
      changes: result.changes ?? [],
      source: result.source ?? 'ai',
      warning: result.warning ?? '',
      providerName: result.providerName ?? '',
      model: result.model ?? '',
      updatedAt: result.updatedAt ?? '',
    };
    emit('saved', result);
    message.success(
      (result.changes?.length ?? 0) > 0
        ? '已应用并保存 ' + String(result.changes.length) + ' 项展示调整'
        : '已确认；本次没有改变展示设置',
    );
    scrollToBottom();
  } catch (error) {
    // confirm 会原子消费预览：任何失败后旧 previewId/hash 都不应再被重试确认。
    previewData.value = null;
    previewError.value =
      promptApiErrorMessage(error, '确认失败，请重新预览后再试') +
      ' 本次预览已失效，请点击“重新查看”生成新的预览后再确认。';
    previewConfirming.value = false;
  } finally {
    previewConfirming.value = false;
  }
}

async function resetDefaults() {
  const state = props.state;
  if (!state || controlsDisabled.value || previewDialogOpen.value) return;
  try {
    await ElMessageBox.confirm(
      '将字号、行距、阅读宽度、密度、目录和纸张风格恢复为默认值，并保存到你的账号。报告正文不会改变。',
      '恢复默认阅读样式',
      {
        confirmButtonText: '恢复默认',
        cancelButtonText: '取消',
        type: 'warning',
      },
    );
  } catch {
    return;
  }
  resetting.value = true;
  actionError.value = '';
  try {
    const saved = await viewPreferenceApi.save({
      ...normalizeReportViewPrefs(state.defaults),
    });
    lastResult.value = null;
    emit('saved', saved);
    message.success('已恢复默认阅读样式');
  } catch (error) {
    actionError.value = promptApiErrorMessage(
      error,
      '恢复默认失败，请稍后重试',
    );
  } finally {
    resetting.value = false;
  }
}

function onInstructionKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.shiftKey) return;
  if (event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  void submitInstruction();
}
</script>

<template>
  <el-drawer
    :model-value="modelValue"
    :with-header="false"
    :size="'min(420px, 100vw)'"
    append-to-body
    aria-label="AI 调整页面"
    class="report-view-assistant-drawer"
    @update:model-value="onDrawerUpdate"
  >
    <div class="rva-shell">
      <header class="rva-head">
        <div class="rva-heading">
          <p class="rva-eyebrow">报告阅读页 · 展示偏好</p>
          <h2>AI 调整页面</h2>
          <p>用一句话调整阅读样式，只改展示，不改报告正文。</p>
        </div>
        <button
          type="button"
          class="rva-icon-btn"
          aria-label="关闭 AI 调整页面"
          :disabled="previewConfirming"
          @click="closeDrawer"
        >
          <span aria-hidden="true">×</span>
        </button>
      </header>

      <div ref="scrollRef" class="rva-scroll">
        <div v-if="loading && !state" class="rva-state" role="status">
          <span class="rva-spinner" aria-hidden="true"></span>
          <span>正在加载展示偏好…</span>
        </div>

        <div
          v-else-if="loadError && !state"
          class="rva-state rva-state-error"
          role="alert"
        >
          <p>加载展示偏好失败：{{ loadError }}</p>
          <button
            type="button"
            class="rva-outline-btn"
            @click="emit('retry-load')"
          >
            重新加载
          </button>
        </div>

        <template v-else-if="state">
          <div v-if="loadError" class="rva-error" role="alert">
            {{ loadError }}
            <button
              type="button"
              class="rva-inline-btn"
              @click="emit('retry-load')"
            >
              重试
            </button>
          </div>

          <section class="rva-current" aria-label="当前生效的展示偏好">
            <div class="rva-section-title">
              <span>当前生效</span>
              <span v-if="state.updatedAt" class="rva-small">
                保存于 {{ state.updatedAt }}
              </span>
            </div>
            <ul class="rva-pref-list">
              <li v-for="item in prefSummary" :key="item.key">
                <span>{{ item.label }}</span>
                <b>{{ item.value }}</b>
              </li>
            </ul>
            <div class="rva-reset-row">
              <span>满意当前设置？也可以直接恢复默认。</span>
              <button
                type="button"
                class="rva-text-btn"
                :disabled="controlsDisabled"
                @click="resetDefaults"
              >
                {{ resetting ? '正在恢复…' : '恢复默认' }}
              </button>
            </div>
            <p v-if="actionError" class="rva-error" role="alert">
              {{ actionError }}
            </p>
          </section>

          <section class="rva-suggestions" aria-label="快捷调整建议">
            <p class="rva-section-title">试试这样说</p>
            <div class="rva-chips">
              <button
                v-for="suggestion in state.suggestions"
                :key="suggestion"
                type="button"
                class="rva-chip"
                :disabled="controlsDisabled || previewDialogOpen"
                @click="applySuggestion(suggestion)"
              >
                {{ suggestion }}
              </button>
            </div>
          </section>

          <section class="rva-conversation" aria-label="页面调整历史">
            <div
              v-if="state.history.length === 0"
              class="rva-empty"
            >
              还没有调整记录。告诉 AI 你想怎样调整阅读样式，确认后会显示在这里。
            </div>
            <article
              v-for="(item, index) in state.history"
              :key="historyKey(item, index)"
              class="rva-msg"
              :class="item.role === 'user' ? 'is-user' : 'is-assistant'"
            >
              <div class="rva-msg-head">
                <span class="rva-role">
                  {{ item.role === 'user' ? '你' : 'AI' }}
                </span>
                <span
                  v-if="item.role === 'assistant'"
                  class="rva-source"
                  :class="item.source === 'local' ? 'is-local' : 'is-ai'"
                >
                  {{ sourceLabel(item) }}
                </span>
                <time v-if="item.createTime" class="rva-time">
                  {{ item.createTime }}
                </time>
              </div>
              <p class="rva-msg-text">{{ item.content }}</p>
              <ul
                v-if="item.role === 'assistant' && item.changes?.length"
                class="rva-changes"
                aria-label="本次展示变更"
              >
                <li
                  v-for="(change, changeIndex) in item.changes"
                  :key="String(item.id) + '-' + String(changeIndex)"
                >
                  <span class="rva-change-label">{{ change.label }}</span>
                  <span class="rva-before">{{ change.before }}</span>
                  <span class="rva-arrow" aria-hidden="true">→</span>
                  <span class="rva-after">{{ change.after }}</span>
                </li>
              </ul>
              <p
                v-if="item.role === 'assistant' && item.source === 'local'"
                class="rva-inline-warning"
              >
                本次未采用模型建议，已使用本地规则兜底；报告正文没有改动。
              </p>
              <p
                v-if="
                  item.role === 'assistant' &&
                  assistantMeta(item)
                "
                class="rva-msg-meta"
              >
                {{ assistantMeta(item) }}
              </p>
            </article>
          </section>

          <section
            v-if="lastResult"
            class="rva-result"
            role="status"
            aria-live="polite"
          >
            <div class="rva-result-head">
              <span aria-hidden="true">✓</span>
              <strong v-if="lastResult.changes.length">
                已应用并保存 {{ lastResult.changes.length }} 项调整
              </strong>
              <strong v-else>已确认，本次没有可应用的展示变更</strong>
            </div>
            <p v-if="lastResult.warning" class="rva-warning" role="note">
              ⚠ {{ lastResult.warning }}
            </p>
            <p v-if="!lastResult.changes.length" class="rva-muted">
              可以换个说法再试，例如“把字号调大一点”或“隐藏目录”，也可以点击上面的建议。
            </p>
            <p class="rva-muted">
              偏好已保存到你的账号，刷新或重新打开报告仍会生效。
            </p>
          </section>
        </template>
      </div>

      <footer class="rva-composer">
        <form novalidate @submit.prevent="submitInstruction">
          <label class="rva-sr-only" for="rva-instruction">
            描述你想怎样调整页面展示
          </label>
          <textarea
            id="rva-instruction"
            ref="instructionInputRef"
            v-model="instruction"
            maxlength="1000"
            rows="3"
            placeholder="例如：把正文字号调大一点，行距也宽一些"
            :disabled="composerDisabled"
            aria-describedby="rva-instruction-help"
            :aria-invalid="instructionError ? 'true' : undefined"
            @keydown="onInstructionKeydown"
          ></textarea>
          <div class="rva-input-foot">
            <span id="rva-instruction-help">
              Enter 生成预览 · Shift+Enter 换行
            </span>
            <span
              class="rva-count"
              :class="{ 'is-over': instructionLength > 1000 }"
            >
              {{ instructionLength }}/1000
            </span>
          </div>
          <p v-if="instructionError" class="rva-error" role="alert">
            {{ instructionError }}
          </p>
          <button type="submit" class="rva-submit" :disabled="submitDisabled">
            {{
              previewLoading
                ? '正在生成提示词预览…'
                : previewDialogOpen && previewData
                  ? '预览尚未确认，请在上方对话框确认'
                  : '生成发送预览'
            }}
          </button>
          <p class="rva-foot-note">
            点击后会先展示本次将发送给模型的完整提示词，<strong>尚未执行</strong>；只有你在预览中再次确认后，才会调用模型并保存展示偏好。不会修改报告正文。
          </p>
        </form>
      </footer>
    </div>
  </el-drawer>

  <PromptPreviewDialog
    :model-value="previewDialogOpen"
    :preview="previewData"
    :loading="previewLoading"
    :confirming="previewConfirming"
    :error="previewError"
    :expired="previewExpired"
    :seconds-left="previewSecondsLeft"
    edit-label="你的调整要求"
    :edit-value="previewInstruction"
    @update:model-value="onPreviewDialogVisibility"
    @confirm="confirmPreview"
    @retry="retryPreview"
    @repreview="handleRepreview"
  />
</template>

<style scoped>
:global(.report-view-assistant-drawer) {
  max-width: 100vw;
  background: var(--el-bg-color, #fff);
  color: var(--el-text-color-primary, #1f2937);
}

:global(.report-view-assistant-drawer .el-drawer__body) {
  padding: 0;
  overflow: hidden;
  background: var(--el-bg-color, #fff);
  color: var(--el-text-color-primary, #1f2937);
}

.rva-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  background: var(--el-bg-color, #fff);
  color: var(--el-text-color-primary, #1f2937);
  font-size: 14px;
  line-height: 1.55;
}

.rva-head {
  display: flex;
  flex: none;
  align-items: flex-start;
  gap: 12px;
  padding: 18px 18px 14px;
  border-bottom: 1px solid var(--el-border-color-lighter, #e5e7eb);
  background: linear-gradient(
    135deg,
    var(--el-color-primary-light-9, #eff6ff),
    var(--el-bg-color, #fff) 72%
  );
}

.rva-heading {
  flex: 1;
  min-width: 0;
}

.rva-eyebrow {
  margin: 0 0 4px;
  color: var(--el-color-primary, #2563eb);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
}

.rva-heading h2 {
  margin: 0;
  color: var(--el-text-color-primary, #1f2937);
  font-size: 19px;
  font-weight: 650;
  line-height: 1.35;
}

.rva-heading p:last-child {
  margin: 6px 0 0;
  color: var(--el-text-color-secondary, #64748b);
  font-size: 12.5px;
  line-height: 1.6;
}

.rva-icon-btn {
  flex: none;
  width: 30px;
  height: 30px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--el-text-color-secondary, #64748b);
  font-size: 21px;
  line-height: 1;
  cursor: pointer;
}

.rva-icon-btn:hover:not(:disabled),
.rva-icon-btn:focus-visible {
  background: var(--el-fill-color-light, #f3f4f6);
  color: var(--el-text-color-primary, #1f2937);
}

.rva-icon-btn:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.rva-scroll {
  flex: 1 1 auto;
  min-height: 0;
  overflow-x: hidden;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 14px 18px 16px;
  scrollbar-width: thin;
}

.rva-scroll::-webkit-scrollbar {
  width: 8px;
}

.rva-scroll::-webkit-scrollbar-thumb {
  border: 2px solid transparent;
  border-radius: 8px;
  background: var(--el-border-color, #d1d5db);
  background-clip: padding-box;
}

.rva-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 32px 12px;
  color: var(--el-text-color-secondary, #64748b);
  font-size: 13px;
  text-align: center;
}

.rva-state-error p {
  margin: 0;
  color: #b91c1c;
  overflow-wrap: anywhere;
}

.rva-state p {
  margin: 0;
}

.rva-spinner {
  width: 20px;
  height: 20px;
  border: 2px solid var(--el-color-primary-light-8, #dbeafe);
  border-top-color: var(--el-color-primary, #2563eb);
  border-radius: 50%;
  animation: rva-spin 0.8s linear infinite;
}

@keyframes rva-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (prefers-reduced-motion: reduce) {
  .rva-spinner {
    animation-duration: 2s;
  }
}

.rva-current {
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter, #e5e7eb);
  border-radius: 12px;
  background: var(--el-fill-color-lighter, #f8fafc);
}

.rva-section-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin: 0 0 8px;
  color: var(--el-text-color-secondary, #64748b);
  font-size: 12px;
  font-weight: 600;
}

.rva-small {
  font-size: 11px;
  font-weight: 400;
}

.rva-pref-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.rva-pref-list li {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
  min-width: 0;
  padding: 5px 8px;
  border-radius: 7px;
  background: var(--el-bg-color, #fff);
  font-size: 12px;
}

.rva-pref-list span {
  overflow: hidden;
  color: var(--el-text-color-secondary, #64748b);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rva-pref-list b {
  color: var(--el-text-color-primary, #1f2937);
  font-weight: 600;
  white-space: nowrap;
}

.rva-reset-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 4px 8px;
  margin-top: 8px;
  color: var(--el-text-color-secondary, #64748b);
  font-size: 11.5px;
  line-height: 1.5;
}

.rva-text-btn {
  padding: 2px 4px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--el-color-primary, #2563eb);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.rva-text-btn:hover:not(:disabled),
.rva-text-btn:focus-visible {
  text-decoration: underline;
  outline: none;
}

.rva-text-btn:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.rva-inline-btn {
  margin-left: 6px;
  padding: 0 4px;
  border: 0;
  background: transparent;
  color: inherit;
  font-weight: 600;
  text-decoration: underline;
  cursor: pointer;
}

.rva-error {
  margin: 8px 0 0;
  padding: 8px 10px;
  border: 1px solid #fecaca;
  border-radius: 8px;
  background: #fef2f2;
  color: #b91c1c;
  font-size: 12.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.rva-suggestions {
  margin-top: 16px;
}

.rva-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.rva-chip {
  max-width: 100%;
  padding: 5px 10px;
  border: 1px solid var(--el-border-color-lighter, #e5e7eb);
  border-radius: 10px;
  background: var(--el-fill-color-light, #f3f4f6);
  color: var(--el-text-color-regular, #374151);
  font-size: 12px;
  line-height: 1.5;
  text-align: left;
  white-space: normal;
  cursor: pointer;
}

.rva-chip:hover:not(:disabled),
.rva-chip:focus-visible {
  border-color: var(--el-color-primary, #2563eb);
  background: var(--el-color-primary-light-9, #eff6ff);
  color: var(--el-color-primary, #2563eb);
}

.rva-chip:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.rva-conversation {
  margin-top: 18px;
}

.rva-empty {
  padding: 16px 12px;
  border: 1px dashed var(--el-border-color, #d1d5db);
  border-radius: 12px;
  color: var(--el-text-color-secondary, #64748b);
  font-size: 12.5px;
  line-height: 1.65;
  text-align: center;
}

.rva-msg {
  max-width: 100%;
  padding: 10px 11px;
  border: 1px solid var(--el-border-color-lighter, #e5e7eb);
  border-radius: 12px;
  background: var(--el-bg-color, #fff);
  overflow-wrap: anywhere;
}

.rva-msg + .rva-msg {
  margin-top: 10px;
}

.rva-msg.is-user {
  margin-left: 26px;
  border-color: var(--el-color-primary-light-8, #dbeafe);
  background: var(--el-color-primary-light-9, #eff6ff);
}

.rva-msg.is-assistant {
  margin-right: 10px;
}

.rva-msg-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-bottom: 5px;
  font-size: 11.5px;
}

.rva-role {
  color: var(--el-text-color-primary, #1f2937);
  font-weight: 700;
}

.rva-source {
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.6;
}

.rva-source.is-ai {
  background: var(--el-color-primary-light-9, #eff6ff);
  color: var(--el-color-primary, #2563eb);
}

.rva-source.is-local {
  border: 1px solid #fde68a;
  background: #fffbeb;
  color: #92400e;
}

.rva-time {
  margin-left: auto;
  color: var(--el-text-color-secondary, #64748b);
  font-size: 10.5px;
  white-space: nowrap;
}

.rva-msg-text {
  margin: 0;
  color: var(--el-text-color-primary, #1f2937);
  font-size: 13px;
  line-height: 1.65;
  white-space: pre-wrap;
}

.rva-changes {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 8px 0 0;
  padding: 8px 0 0;
  border-top: 1px dashed var(--el-border-color-lighter, #e5e7eb);
  list-style: none;
}

.rva-changes li {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 3px 6px;
  margin: 0;
  padding: 0;
  font-size: 12px;
  line-height: 1.55;
}

.rva-change-label {
  color: var(--el-text-color-regular, #374151);
  font-weight: 600;
}

.rva-before {
  color: var(--el-text-color-secondary, #64748b);
  text-decoration: line-through;
}

.rva-arrow {
  color: var(--el-text-color-secondary, #64748b);
}

.rva-after {
  color: var(--el-color-primary, #2563eb);
  font-weight: 600;
}

.rva-inline-warning {
  margin: 7px 0 0;
  padding: 6px 8px;
  border: 1px solid #fde68a;
  border-radius: 7px;
  background: #fffbeb;
  color: #92400e;
  font-size: 12px;
  line-height: 1.55;
}

.rva-msg-meta {
  margin: 6px 0 0;
  color: var(--el-text-color-secondary, #64748b);
  font-size: 10.5px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.rva-result {
  margin-top: 14px;
  padding: 11px 12px;
  border: 1px solid #bbf7d0;
  border-radius: 12px;
  background: #f0fdf4;
  color: #166534;
  font-size: 12.5px;
}

.rva-result-head {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #166534;
  line-height: 1.55;
}

.rva-warning {
  margin: 7px 0 0;
  padding: 6px 8px;
  border: 1px solid #fde68a;
  border-radius: 7px;
  background: #fffbeb;
  color: #92400e;
  font-size: 12px;
  line-height: 1.55;
}

.rva-muted {
  margin: 6px 0 0;
  color: var(--el-text-color-secondary, #64748b);
  font-size: 11.5px;
  line-height: 1.55;
}

.rva-composer {
  flex: none;
  padding: 12px 18px calc(14px + env(safe-area-inset-bottom, 0px));
  border-top: 1px solid var(--el-border-color-lighter, #e5e7eb);
  background: var(--el-bg-color, #fff);
}

.rva-composer form {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.rva-composer textarea {
  box-sizing: border-box;
  width: 100%;
  min-height: 70px;
  max-height: 170px;
  padding: 9px 10px;
  border: 1px solid var(--el-border-color, #d1d5db);
  border-radius: 10px;
  outline: none;
  background: var(--el-fill-color-blank, #fff);
  color: var(--el-text-color-primary, #1f2937);
  font: inherit;
  font-size: 13px;
  line-height: 1.55;
  resize: vertical;
}

.rva-composer textarea:focus {
  border-color: var(--el-color-primary, #2563eb);
  box-shadow: 0 0 0 2px var(--el-color-primary-light-8, #dbeafe);
}

.rva-composer textarea:disabled {
  cursor: not-allowed;
  background: var(--el-fill-color-light, #f3f4f6);
  opacity: 0.65;
}

.rva-input-foot {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  color: var(--el-text-color-secondary, #64748b);
  font-size: 11px;
  line-height: 1.5;
}

.rva-count {
  flex: none;
  font-variant-numeric: tabular-nums;
}

.rva-count.is-over {
  color: #b91c1c;
  font-weight: 600;
}

.rva-submit {
  align-self: stretch;
  min-height: 36px;
  padding: 6px 12px;
  border: 0;
  border-radius: 9px;
  background: var(--el-color-primary, #2563eb);
  color: #fff;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.5;
  cursor: pointer;
}

.rva-submit:hover:not(:disabled),
.rva-submit:focus-visible {
  filter: brightness(1.05);
}

.rva-submit:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.rva-foot-note {
  margin: 0;
  color: var(--el-text-color-secondary, #64748b);
  font-size: 11px;
  line-height: 1.55;
}

.rva-outline-btn {
  min-height: 30px;
  padding: 4px 12px;
  border: 1px solid var(--el-color-primary, #2563eb);
  border-radius: 8px;
  background: transparent;
  color: var(--el-color-primary, #2563eb);
  font-size: 12.5px;
  cursor: pointer;
}

.rva-sr-only {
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

@media (max-width: 380px) {
  .rva-head,
  .rva-scroll,
  .rva-composer {
    padding-right: 14px;
    padding-left: 14px;
  }

  .rva-msg.is-user {
    margin-left: 12px;
  }

  .rva-msg.is-assistant {
    margin-right: 0;
  }

  .rva-pref-list {
    gap: 5px 6px;
  }

  .rva-pref-list li {
    padding: 5px 6px;
    font-size: 11.5px;
  }
}
</style>
