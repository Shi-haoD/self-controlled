<script lang="ts" setup>
import type { AiChatPreview } from '#/api/ai/prompt';

import { computed, ref, watch } from 'vue';

import { displayTime, formatRemaining } from './prompt-preview';

interface Props {
  modelValue: boolean;
  preview: AiChatPreview | null;
  loading?: boolean;
  /** 已点击确认、正在等待后端创建任务 / 流式响应；此时仍可展示冻结的预览内容。 */
  confirming?: boolean;
  error?: string;
  expired?: boolean;
  secondsLeft?: number;
  /** 可选的“本次用户提示词/附加要求”编辑框标题；缺省不显示编辑区。 */
  editLabel?: string;
  /** 当前预览实际使用的本次输入/附加要求，作为编辑草稿的基线。 */
  editValue?: string;
  /** 是否允许清空（例如报告的可选附加要求）。用户提示词必须非空。 */
  editAllowEmpty?: boolean;
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  confirming: false,
  error: '',
  expired: false,
  secondsLeft: 0,
  editLabel: '',
  editValue: '',
  editAllowEmpty: false,
});

const emit = defineEmits<{
  confirm: [];
  retry: [];
  /** 把改写后的本次输入/附加要求交回页面；页面必须重新请求预览和新指纹。 */
  repreview: [text: string];
  'update:modelValue': [value: boolean];
}>();

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
});

const messages = computed(() => props.preview?.messages ?? []);
const tools = computed(() => props.preview?.tools ?? []);
const warnings = computed(() => props.preview?.warnings ?? []);
const excludedTools = computed(() => props.preview?.excludedTools ?? []);
const allowedToolNames = computed(() => props.preview?.allowedToolNames ?? []);

const modeLabel = computed(() => {
  const mode = props.preview?.mode || props.preview?.engine || '';
  if (mode === 'agent') return 'Agent 工具模式';
  if (mode === 'chat') return '普通对话';
  if (mode === 'report') return '报告生成';
  if (mode === 'ppt') return 'PPT 生成';
  if (mode === 'screen_ai') return '自定义页面 AI 调整';
  if (mode === 'plan_advice') return '年度计划建议';
  if (mode === 'plan_generate') return '年度计划草案生成';
  if (mode === 'artifact_edit') return '作品 AI 调整';
  if (mode === 'ui_edit') return '页面展示偏好调整';
  return mode || '—';
});

const expertLabel = computed(() => {
  const expert = props.preview?.expert;
  if (!expert) return '';
  const name = expert.name || expert.title || expert.label || '已选择专家';
  const code = expert.code ? `（${expert.code}）` : '';
  return `${name}${code}`;
});

const skillLabel = computed(() => {
  const skill = props.preview?.skill;
  if (!skill) return '';
  const name = skill.title || skill.name || '已选择技能';
  const code = skill.code ? `（${skill.code}）` : '';
  return `${name}${code}`;
});

const limitItems = computed(() => {
  const limits = props.preview?.limits || {};
  const items: Array<{ label: string; value: string }> = [];
  if (limits.maxModelRounds !== undefined) {
    items.push({ label: '最多模型轮次', value: String(limits.maxModelRounds) });
  }
  if (limits.maxToolCalls !== undefined) {
    items.push({ label: '最多工具调用', value: String(limits.maxToolCalls) });
  }
  if (limits.timeoutSeconds !== undefined) {
    items.push({ label: '超时', value: `${limits.timeoutSeconds} 秒` });
  }
  return items;
});

const paramsText = computed(() => {
  const params = props.preview?.params;
  if (!params || Object.keys(params).length === 0) return '';
  try {
    return JSON.stringify(params, null, 2);
  } catch {
    return String(params);
  }
});

const canConfirm = computed(
  () =>
    !!props.preview &&
    !props.loading &&
    !props.confirming &&
    !props.expired &&
    !props.error &&
    !editDirty.value,
);
const showRetry = computed(
  () => !props.loading && (!props.preview || !!props.error || !!props.expired),
);

function kindLabel(kind: string): string {
  if (kind === 'read') return '只读';
  if (kind === 'write') return '写入';
  return kind || '工具';
}

// ── 直接改写“本次发送”的输入/附加要求 ─────────────────────────────────────
// 编辑只改草稿。草稿与当前预览基线不同时，必须重新向服务端生成预览；
// 旧 previewId/previewHash 对应的仍是旧文本，因此禁止用旧确认发送新文本。
const editDraft = ref('');
const hasEditField = computed(() => !!props.editLabel);
const normalizedEditDraft = computed(() => editDraft.value.trim());
const normalizedEditBaseline = computed(() => (props.editValue ?? '').trim());
const editDirty = computed(
  () =>
    hasEditField.value &&
    normalizedEditDraft.value !== normalizedEditBaseline.value,
);
const editInvalid = computed(
  () =>
    editDirty.value &&
    !props.editAllowEmpty &&
    !normalizedEditDraft.value,
);
const canRepreview = computed(
  () =>
    hasEditField.value &&
    editDirty.value &&
    !editInvalid.value &&
    !props.confirming &&
    !props.loading,
);

// 打开弹窗、或拿到新 previewId 时，回归到该次预览实际使用的文本。
// 页面重新生成预览时会先进入 loading（preview=null），此处不能清掉用户刚改的草稿。
watch(
  () => [props.modelValue, props.preview?.previewId] as const,
  ([open]) => {
    if (!open) return;
    editDraft.value = props.editValue ?? '';
  },
  { immediate: true },
);

function requestRepreview() {
  if (!canRepreview.value) return;
  emit('repreview', normalizedEditDraft.value);
}
</script>

<template>
  <el-dialog
    v-model="visible"
    class="prompt-preview-dialog sc-ai-preview-dialog"
    modal-class="sc-ai-preview-overlay"
    width="min(960px, calc(100vw - 24px))"
    top="4vh"
    append-to-body
    :close-on-click-modal="false"
    aria-label="本次将发送的提示词预览"
  >
    <template #header>
      <div class="pp-head">
        <div class="pp-head-line">
          <h2 class="pp-title">本次将发送的提示词</h2>
          <span class="pp-pending-pill">尚未发送</span>
        </div>
        <p class="pp-head-desc">
          这里只展示预览，尚未发送。确认后才会按这份冻结快照发送一次；取消不会发送。改写本次输入后，需要重新生成预览并确认。
        </p>
      </div>
    </template>

    <div class="pp-body" aria-live="polite">
      <div v-if="loading" class="pp-state" role="status">
        <span class="pp-spinner" aria-hidden="true"></span>
        <div>
          <p class="pp-state-title">正在生成提示词预览…</p>
          <p class="pp-state-desc">尚未发送。请稍候，生成预览不会发出任何消息。</p>
        </div>
      </div>

      <div v-else-if="error" class="pp-alert pp-alert-error" role="alert">
        <p class="pp-alert-title">预览不可用，尚未发送</p>
        <p>{{ error }}</p>
        <p class="pp-alert-hint">请点击“重新查看”重新生成预览；确认前不会发送。</p>
      </div>

      <div v-else-if="!preview" class="pp-state">
        <div>
          <p class="pp-state-title">暂无预览</p>
          <p class="pp-state-desc">请点击“重新查看”生成本次将发送的提示词。</p>
        </div>
      </div>

      <template v-else>
        <div v-if="expired" class="pp-alert pp-alert-error" role="alert">
          <p class="pp-alert-title">本次预览已过期，尚未发送</p>
          <p>请点击“重新查看”获取新的预览快照，再确认发送。</p>
        </div>

        <section v-if="hasEditField" class="pp-edit" aria-label="修改本次发送内容">
          <div class="pp-section-heading">
            <label class="pp-edit-label" :for="`pp-edit-${preview.previewId}`">
              {{ editLabel }}
            </label>
            <span class="pp-section-note">
              只影响本次发送，不会保存为默认模板（默认模板在 AI 运行中心 → 提示词 管理）。
            </span>
          </div>
          <textarea
            :id="`pp-edit-${preview.previewId}`"
            v-model="editDraft"
            class="pp-edit-input"
            :disabled="confirming"
            rows="6"
            spellcheck="false"
            placeholder="填写本次要发送的提示词或附加要求"
          ></textarea>
          <div class="pp-edit-meta">
            <span>修改只会改变下一条预览的内容，不会改动已展示的这份快照。</span>
            <span>{{ editDraft.length }} 字符</span>
          </div>
          <div class="pp-edit-bar">
            <p
              class="pp-edit-hint"
              :class="{ 'is-warn': editDirty || editInvalid }"
              role="status"
            >
              <template v-if="editInvalid">
                本次输入不能为空。请填写内容后重新生成预览。
              </template>
              <template v-else-if="editDirty">
                已修改但尚未重新预览：当前预览指纹只对应旧文本，不能确认发送。
              </template>
              <template v-else>
                修改后必须点“按修改重新预览”，得到新的预览指纹后才能确认。
              </template>
            </p>
            <el-button size="small" :disabled="!canRepreview" @click="requestRepreview">
              按修改重新预览
            </el-button>
          </div>
        </section>

        <dl class="pp-meta">
          <div class="pp-meta-item">
            <dt>模式</dt>
            <dd>{{ modeLabel }}</dd>
          </div>
          <div class="pp-meta-item">
            <dt>服务商</dt>
            <dd>{{ preview.providerName || '—' }}</dd>
          </div>
          <div class="pp-meta-item">
            <dt>模型</dt>
            <dd>{{ preview.resolvedModel || preview.model || '—' }}</dd>
          </div>
          <div class="pp-meta-item">
            <dt>消息</dt>
            <dd>{{ preview.messageCount ?? messages.length }} 条 · {{ preview.totalChars ?? 0 }} 字符</dd>
          </div>
          <div v-if="preview.engine" class="pp-meta-item">
            <dt>引擎</dt>
            <dd>{{ preview.engine }}</dd>
          </div>
          <div class="pp-meta-item">
            <dt>生成时间</dt>
            <dd>{{ displayTime(preview.createdAt) }}</dd>
          </div>
          <div class="pp-meta-item">
            <dt>有效期至</dt>
            <dd>{{ displayTime(preview.expiresAt) }}</dd>
          </div>
          <div v-if="preview.previewHash" class="pp-meta-item">
            <dt>预览指纹</dt>
            <dd :title="preview.previewHash" class="pp-mono">
              {{ preview.previewHash.slice(0, 16) }}…
            </dd>
          </div>
          <div v-if="expertLabel" class="pp-meta-item">
            <dt>专家</dt>
            <dd>{{ expertLabel }}</dd>
          </div>
          <div v-if="skillLabel" class="pp-meta-item">
            <dt>技能</dt>
            <dd>{{ skillLabel }}</dd>
          </div>
        </dl>

        <p v-if="!expired && preview.expiresAtEpoch" class="pp-expiry">
          预览剩余有效时间约 {{ formatRemaining(secondsLeft) }}；过期后需要重新查看并确认。
        </p>

        <section v-if="warnings.length" class="pp-section" aria-label="提醒">
          <h3 class="pp-section-title">提醒（{{ warnings.length }}）</h3>
          <ul class="pp-warnings">
            <li v-for="(warning, wi) in warnings" :key="wi">{{ warning }}</li>
          </ul>
        </section>

        <section class="pp-section" aria-label="将要发送的消息">
          <div class="pp-section-heading">
            <h3 class="pp-section-title">将要发送的消息（{{ messages.length }}）</h3>
            <span class="pp-section-note">含最终合并后的系统提示词、历史消息与本次输入</span>
          </div>
          <article
            v-for="message in messages"
            :key="message.index"
            class="pp-message"
            :class="`is-${message.role}`"
          >
            <header class="pp-message-head">
              <span class="pp-message-label">{{ message.label || message.role }}</span>
              <span class="pp-role-tag">{{ message.role }}</span>
              <span class="pp-message-chars">{{ message.chars }} 字符</span>
            </header>
            <pre class="pp-message-content">{{ message.content }}</pre>
          </article>
        </section>

        <section class="pp-section" aria-label="可用工具">
          <h3 class="pp-section-title">可用工具（{{ tools.length }}）</h3>
          <ul v-if="tools.length" class="pp-tools">
            <li v-for="tool in tools" :key="tool.name" class="pp-tool">
              <span class="pp-tool-title">{{ tool.title || tool.name }}</span>
              <code class="pp-tool-code">{{ tool.name }}</code>
              <span class="pp-tool-kind">{{ kindLabel(tool.kind) }}</span>
              <span v-if="tool.needsApproval" class="pp-approval-tag">需要审批</span>
            </li>
          </ul>
          <p v-else class="pp-empty-text">
            本次不携带 Agent 工具（普通对话，或当前没有可用工具）。
          </p>
          <p v-if="!tools.length && allowedToolNames.length" class="pp-empty-text">
            允许的工具名：{{ allowedToolNames.join('、') }}
          </p>
        </section>

        <section v-if="excludedTools.length" class="pp-section" aria-label="本次不提供的工具">
          <h3 class="pp-section-title">本次不提供的工具（{{ excludedTools.length }}）</h3>
          <ul class="pp-tools">
            <li v-for="tool in excludedTools" :key="tool.name" class="pp-tool">
              <span class="pp-tool-title">{{ tool.name }}</span>
              <span class="pp-tool-kind">{{ tool.reason }}</span>
            </li>
          </ul>
          <p class="pp-empty-text">这些工具已从本次运行中排除，模型不会调用它们。</p>
        </section>

        <section class="pp-section" aria-label="运行限制">
          <h3 class="pp-section-title">运行限制</h3>
          <ul v-if="limitItems.length" class="pp-limit-list">
            <li v-for="item in limitItems" :key="item.label">
              <span class="pp-limit-label">{{ item.label }}</span>
              <span>{{ item.value }}</span>
            </li>
          </ul>
          <p v-else class="pp-empty-text">服务端未提供额外的运行限制信息。</p>
        </section>

        <details v-if="paramsText" class="pp-params">
          <summary>查看请求参数（params）</summary>
          <pre class="pp-params-content">{{ paramsText }}</pre>
        </details>
      </template>
    </div>

    <template #footer>
      <div class="pp-footer">
        <p class="pp-footer-note">确认仅对本次发送有效；内容或模型发生变化后需要重新查看。</p>
        <div class="pp-footer-actions">
          <el-button :disabled="loading || confirming" @click="visible = false">取消</el-button>
          <el-button v-if="showRetry" :disabled="loading || confirming" @click="emit('retry')">
            重新查看
          </el-button>
          <el-button type="primary" :disabled="!canConfirm" @click="emit('confirm')">
            {{ confirming ? '确认中…' : loading ? '生成预览中…' : '确认并发送' }}
          </el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.pp-head {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-right: 28px;
}
.pp-head-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.pp-title {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
  line-height: 1.4;
}
.pp-pending-pill {
  display: inline-flex;
  align-items: center;
  border-radius: 999px;
  padding: 1px 10px;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.6;
  color: #b45309;
  background: #fef3c7;
  border: 1px solid #fcd34d;
}
:global(html.dark) .pp-pending-pill {
  color: #fcd34d;
  background: rgba(180, 83, 9, 0.25);
  border-color: #92400e;
}
.pp-head-desc {
  margin: 0;
  font-size: 12px;
  color: var(--el-text-color-secondary, #909399);
  line-height: 1.6;
}
.pp-body {
  max-height: min(62vh, 760px);
  overflow-y: auto;
  overflow-x: hidden;
  padding-right: 4px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.pp-state {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 28px 8px;
}
.pp-state-title {
  margin: 0;
  font-size: 14px;
  font-weight: 500;
}
.pp-state-desc {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--el-text-color-secondary, #909399);
}
.pp-spinner {
  width: 18px;
  height: 18px;
  margin-top: 2px;
  border-radius: 50%;
  border: 2px solid var(--el-border-color, #dcdfe6);
  border-top-color: var(--el-color-primary, #409eff);
  animation: pp-spin 0.9s linear infinite;
}
@keyframes pp-spin {
  to {
    transform: rotate(360deg);
  }
}
.pp-alert {
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
}
.pp-alert-error {
  border: 1px solid var(--el-color-danger-light-7, #fab6b6);
  background: var(--el-color-danger-light-9, #fef0f0);
  color: var(--el-color-danger, #f56c6c);
}
.pp-alert-title {
  margin: 0 0 2px;
  font-weight: 600;
}
.pp-alert-hint {
  margin: 4px 0 0;
  opacity: 0.85;
}
.pp-meta {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  gap: 8px 14px;
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--el-fill-color-light, #f5f7fa);
}
.pp-meta-item {
  min-width: 0;
}
.pp-meta-item dt {
  font-size: 11px;
  color: var(--el-text-color-secondary, #909399);
  line-height: 1.5;
}
.pp-meta-item dd {
  margin: 0;
  font-size: 12.5px;
  word-break: break-word;
  line-height: 1.6;
}
.pp-mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.pp-expiry {
  margin: 0;
  font-size: 12px;
  color: var(--el-text-color-secondary, #909399);
}
.pp-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.pp-section-heading {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
}
.pp-section-title {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
}
.pp-section-note {
  font-size: 11.5px;
  color: var(--el-text-color-secondary, #909399);
}
.pp-warnings {
  margin: 0;
  padding: 8px 12px 8px 26px;
  border-radius: 8px;
  border: 1px solid var(--el-color-warning-light-7, #f3d19e);
  background: var(--el-color-warning-light-9, #fdf6ec);
  color: var(--el-color-warning, #e6a23c);
  font-size: 12.5px;
  line-height: 1.7;
}
.pp-message {
  border: 1px solid var(--el-border-color-light, #e4e7ed);
  border-radius: 8px;
  overflow: hidden;
}
.pp-message.is-system {
  border-color: var(--el-color-primary-light-7, #b3d8ff);
}
.pp-message-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 6px 10px;
  background: var(--el-fill-color-light, #f5f7fa);
  font-size: 12px;
}
.pp-message-label {
  font-weight: 600;
}
.pp-role-tag {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  padding: 0 6px;
  border-radius: 4px;
  border: 1px solid var(--el-border-color, #dcdfe6);
  color: var(--el-text-color-secondary, #909399);
}
.pp-message-chars {
  margin-left: auto;
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
}
.pp-message-content {
  margin: 0;
  padding: 10px 12px;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 12.5px;
  line-height: 1.65;
  max-width: 100%;
}
.pp-tools {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.pp-tool {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 5px 8px;
  border-radius: 6px;
  background: var(--el-fill-color-lighter, #fafafa);
  font-size: 12.5px;
}
.pp-tool-title {
  font-weight: 500;
}
.pp-tool-code {
  font-size: 11.5px;
  color: var(--el-text-color-secondary, #909399);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.pp-tool-kind {
  font-size: 11.5px;
  color: var(--el-text-color-secondary, #909399);
}
.pp-approval-tag {
  margin-left: auto;
  font-size: 11.5px;
  padding: 0 6px;
  border-radius: 4px;
  color: var(--el-color-warning, #e6a23c);
  background: var(--el-color-warning-light-9, #fdf6ec);
}
.pp-empty-text {
  margin: 0;
  font-size: 12.5px;
  color: var(--el-text-color-secondary, #909399);
}
.pp-limit-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 12.5px;
}
.pp-limit-label {
  color: var(--el-text-color-secondary, #909399);
  margin-right: 4px;
}
.pp-params {
  border-top: 1px dashed var(--el-border-color, #dcdfe6);
  padding-top: 8px;
  font-size: 12.5px;
}
.pp-params summary {
  cursor: pointer;
  color: var(--el-text-color-secondary, #909399);
}
.pp-params-content {
  margin: 8px 0 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--el-fill-color-light, #f5f7fa);
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 12px;
  line-height: 1.6;
}
.pp-edit {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border: 1px solid var(--el-border-color-light, #e4e7ed);
  border-radius: 8px;
  background: var(--el-fill-color-lighter, #fafafa);
}
.pp-edit-label {
  font-size: 13px;
  font-weight: 600;
}
.pp-edit-input {
  box-sizing: border-box;
  width: 100%;
  min-height: 110px;
  padding: 8px 10px;
  border: 1px solid var(--el-border-color, #dcdfe6);
  border-radius: 6px;
  outline: none;
  background: var(--el-fill-color-blank, #fff);
  color: var(--el-text-color-primary, #303133);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 12.5px;
  line-height: 1.65;
  resize: vertical;
}
.pp-edit-input:focus {
  border-color: var(--el-color-primary, #409eff);
  box-shadow: 0 0 0 2px var(--el-color-primary-light-8, #d9ecff);
}
.pp-edit-meta {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
  font-size: 11.5px;
  color: var(--el-text-color-secondary, #909399);
}
.pp-edit-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.pp-edit-hint {
  flex: 1 1 260px;
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--el-text-color-secondary, #909399);
}
.pp-edit-hint.is-warn {
  color: var(--el-color-warning, #e6a23c);
}
.pp-footer {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pp-footer-note {
  margin: 0;
  text-align: left;
  font-size: 12px;
  color: var(--el-text-color-secondary, #909399);
}
.pp-footer-actions {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
}
@media (max-width: 640px) {
  .pp-body {
    max-height: 56vh;
  }
  .pp-meta {
    grid-template-columns: 1fr 1fr;
  }
}

/* 弹窗由 Element Plus teleport 到 body：把滚动约束放在弹窗自身，
   桌面端只滚动内容区，窄屏（<780px）则占满可视区域，不产生第二根滚动条。 */
:global(.sc-ai-preview-overlay .el-dialog) {
  display: flex;
  flex-direction: column;
  max-height: calc(100dvh - 32px);
  margin: 16px auto !important;
  overflow: hidden;
}
:global(.sc-ai-preview-overlay .el-dialog__header),
:global(.sc-ai-preview-overlay .el-dialog__footer) {
  flex: 0 0 auto;
}
:global(.sc-ai-preview-overlay .el-dialog__body) {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}
:global(.sc-ai-preview-overlay .el-dialog .pp-body) {
  max-height: none;
  overflow: visible;
}
@media (max-width: 779px) {
  :global(.sc-ai-preview-overlay .el-dialog) {
    width: 100vw !important;
    max-width: 100vw !important;
    height: 100dvh;
    max-height: 100dvh;
    margin: 0 !important;
    border-radius: 0;
  }
  :global(.sc-ai-preview-overlay .el-dialog__header),
  :global(.sc-ai-preview-overlay .el-dialog__footer) {
    padding-left: 12px;
    padding-right: 12px;
  }
  :global(.sc-ai-preview-overlay .el-dialog__body) {
    padding: 12px;
  }
  :global(.sc-ai-preview-overlay .el-dialog .pp-body) {
    padding-right: 0;
  }
}
</style>
