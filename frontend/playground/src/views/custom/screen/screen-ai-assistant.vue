<script lang="ts" setup>
/**
 * 自定义页面 AI 调整：提示词确认 → 模型生成草稿（不写库）→ 差异/试跑审阅 → 应用新版本。
 * 只有用户点击“应用草稿”才会调用 apply；模型生成的改动永远先展示。
 */
import type {
  ScreenAiDraft,
  ScreenAiDiffItem,
  ScreenAiPreview,
  ScreenAiWidgetPreview,
} from '#/api/screen';

import { computed, onBeforeUnmount, onMounted, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { screenApi } from '#/api/screen';
import PromptPreviewDialog from '#/components/ai-prompt-preview/PromptPreviewDialog.vue';
import {
  formatRemaining,
  isPreviewExpired,
  previewSecondsLeft,
} from '#/components/ai-prompt-preview/prompt-preview';

const props = withDefaults(
  defineProps<{
    screenId: number;
    version: number;
    kind: 'report' | 'screen';
    /** 报表精简编辑器只编辑 widgets[0]；多组件或改类型的草稿不允许应用。 */
    singleWidgetOnly?: boolean;
    expectedWidgetType?: string;
  }>(),
  { singleWidgetOnly: false, expectedWidgetType: '' },
);

const emit = defineEmits<{
  changed: [version?: number];
  reload: [];
}>();

const visible = ref(false);
const instruction = ref('');
const phase = ref<'draft' | 'input'>('input');

const preview = ref<ScreenAiPreview | null>(null);
const previewOpen = ref(false);
const previewLoading = ref(false);
const previewError = ref('');
const draft = ref<ScreenAiDraft | null>(null);
const draftLoading = ref(false);
const applying = ref(false);
const discarding = ref(false);
const errorText = ref('');
const needsReload = ref(false);
const now = ref(Date.now());

let clock: number | undefined;

const previewExpired = computed(() => isPreviewExpired(preview.value, now.value));
const previewSeconds = computed(() => previewSecondsLeft(preview.value, now.value));

const draftExpiresMs = computed<null | number>(() => {
  const epoch = Number(draft.value?.expiresAtEpoch);
  if (Number.isFinite(epoch) && epoch > 0) return epoch * 1000;
  const parsed = Date.parse(String(draft.value?.expiresAt || '').replace(' ', 'T'));
  return Number.isFinite(parsed) ? parsed : null;
});
const draftExpired = computed(
  () => draftExpiresMs.value !== null && now.value >= draftExpiresMs.value,
);
const draftSeconds = computed(() =>
  draftExpiresMs.value === null
    ? 0
    : Math.max(0, Math.ceil((draftExpiresMs.value - now.value) / 1000)),
);

const validationWarnings = computed(() => draft.value?.validation?.warnings ?? []);
const previewEntries = computed<Array<[string, ScreenAiWidgetPreview]>>(() =>
  Object.entries(draft.value?.previewData?.widgets ?? {}),
);
const candidateJson = computed(() =>
  draft.value ? JSON.stringify(draft.value.candidateSpec, null, 2) : '',
);
// legacy 页面是 v0；首次应用会先补建基线 v1，再生成 v2。不能简单显示成 v1。
const predictedVersion = computed(() => {
  const current = Number(props.version || 0);
  return current > 0 ? current + 1 : 2;
});

const reportGuardMessage = computed(() => {
  if (!props.singleWidgetOnly || !draft.value) return '';
  const widgets = draft.value.candidateSpec?.widgets ?? [];
  if (widgets.length !== 1) {
    return '当前报表精简编辑器只支持单个透视表/明细表组件。这份草稿会改变组件数量，请使用“自定义页面”的通用编辑器应用草稿（可从自定义大屏列表进入）。';
  }
  if (props.expectedWidgetType && widgets[0]?.type !== props.expectedWidgetType) {
    return `当前报表精简编辑器不支持把组件类型从「${props.expectedWidgetType}」改为「${widgets[0]?.type}」；请使用通用编辑器应用。`;
  }
  return '';
});

const applyBlockedMessage = computed(() => {
  if (reportGuardMessage.value) return reportGuardMessage.value;
  if (draftExpired.value) return 'AI 草稿已过期，请丢弃后重新生成。';
  return '';
});

const examples = [
  '把 KPI 卡片的标题改得更简洁，并把主指标单位统一为万元',
  '新增一个展示最近 7 天趋势的折线图，并放在页面顶部',
  '优化整体布局：标题太长时缩短，图表宽度对齐，删除没有 SQL 的文本组件',
];

function errorInfo(error: any): { code: number; message: string } {
  const data = error?.response?.data ?? error?.data ?? {};
  const rawCode = data?.code ?? error?.code;
  const code = Number(rawCode);
  return {
    code: Number.isFinite(code) ? code : 0,
    message: String(data?.message || error?.message || '操作失败'),
  };
}

function isStaleConflict(message: string): boolean {
  return /(页面已被更新|旧版本|配置已变化|确认过程中已更新)/.test(message);
}

function showError(error: any, fallback: string) {
  const info = errorInfo(error);
  errorText.value = info.message || fallback;
  needsReload.value = info.code === 4009 && isStaleConflict(errorText.value);
}

function resetState() {
  instruction.value = '';
  phase.value = 'input';
  preview.value = null;
  previewOpen.value = false;
  previewLoading.value = false;
  previewError.value = '';
  draftLoading.value = false;
  applying.value = false;
  discarding.value = false;
  draft.value = null;
  errorText.value = '';
  needsReload.value = false;
  now.value = Date.now();
}

function openDialog() {
  resetState();
  visible.value = true;
}

async function requestPreview() {
  const text = instruction.value.trim();
  if (!text) {
    ElMessage.warning('请先填写希望 AI 如何调整页面');
    return;
  }
  if (text.length > 2000) {
    ElMessage.warning('调整要求最多 2000 字');
    return;
  }
  errorText.value = '';
  needsReload.value = false;
  previewError.value = '';
  preview.value = null;
  previewLoading.value = true;
  previewOpen.value = true;
  try {
    const res = await screenApi.aiPreview(props.screenId, { instruction: text });
    preview.value = res;
    now.value = Date.now();
  } catch (error: any) {
    previewError.value = errorInfo(error).message || '生成提示词预览失败';
  } finally {
    previewLoading.value = false;
  }
}

async function confirmPreview() {
  const current = preview.value;
  if (!current || previewExpired.value || previewLoading.value || draftLoading.value) return;
  draftLoading.value = true;
  errorText.value = '';
  needsReload.value = false;
  previewOpen.value = false;
  preview.value = null;
  try {
    const res = await screenApi.aiDraft(props.screenId, {
      previewId: current.previewId,
      previewHash: current.previewHash,
    });
    draft.value = res;
    phase.value = 'draft';
    now.value = Date.now();
  } catch (error: any) {
    showError(error, '生成 AI 草稿失败，请稍后重试');
  } finally {
    draftLoading.value = false;
    previewError.value = '';
  }
}

async function applyDraft() {
  const current = draft.value;
  if (!current || applying.value || draftLoading.value) return;
  if (applyBlockedMessage.value) {
    ElMessage.warning(applyBlockedMessage.value);
    return;
  }
  try {
    await ElMessageBox.confirm(
      `将应用这份 AI 草稿并生成新版本 v${predictedVersion.value}。应用会覆盖当前已保存的配置，画布上尚未保存的手工修改将丢失，是否继续？`,
      '应用 AI 草稿',
      {
        type: 'warning',
        confirmButtonText: '确认应用',
        cancelButtonText: '继续查看',
      },
    );
  } catch {
    return;
  }
  applying.value = true;
  errorText.value = '';
  needsReload.value = false;
  try {
    const updated = await screenApi.aiApply(props.screenId, {
      draftId: current.draftId,
      expectedVersion: props.version,
    });
    ElMessage.success(`AI 草稿已应用，当前版本 v${updated?.version ?? predictedVersion.value}`);
    visible.value = false;
    resetState();
    emit('changed', updated?.version);
  } catch (error: any) {
    showError(error, '应用 AI 草稿失败');
  } finally {
    applying.value = false;
  }
}

async function discardDraftAndClose() {
  const current = draft.value;
  if (discarding.value || applying.value) return;
  if (!current) {
    visible.value = false;
    resetState();
    return;
  }
  discarding.value = true;
  try {
    await screenApi.aiDiscard(props.screenId, current.draftId);
  } catch (error: any) {
    // 即使丢弃请求失败，草稿也会在服务端过期；这里不在客户端继续保留引用。
    const info = errorInfo(error);
    if (!/已丢弃|已应用|已过期/.test(info.message)) {
      ElMessage.warning(info.message || '丢弃草稿失败，但不会影响已保存的页面');
    }
  } finally {
    discarding.value = false;
  }
  visible.value = false;
  resetState();
}

function beforeClose(done: () => void) {
  if (applying.value || discarding.value) return;
  if (!draft.value) {
    done();
    return;
  }
  ElMessageBox.confirm(
    '草稿尚未应用。关闭后将丢弃这份草稿，不会改动当前页面。',
    '关闭 AI 调整',
    {
      type: 'warning',
      confirmButtonText: '丢弃草稿并关闭',
      cancelButtonText: '继续查看',
    },
  )
    .then(() => {
      void discardDraftAndClose().then(done);
    })
    .catch(() => {});
}

function reloadLatest() {
  visible.value = false;
  resetState();
  emit('reload');
}

function widgetTitle(widgetId: string): string {
  const widget = draft.value?.candidateSpec?.widgets?.find(
    (item: any) => String(item.id) === widgetId,
  );
  return widget?.title || widgetId;
}

function fieldLabel(field: string): string {
  const labels: Record<string, string> = {
    title: '标题',
    type: '组件类型',
    sql: 'SQL',
    conn_id: '数据连接',
    x: 'X 坐标',
    y: 'Y 坐标',
    w: '宽度',
    h: '高度',
    unit: '单位',
    color: '颜色',
    fontSize: '字号',
    limit: '行数上限',
    dimIndex: '维度列',
    valIndex: '指标列',
    pageSize: '每页行数',
    pivot: '透视配置',
    table: '表格配置',
    filters: '筛选条件',
    heat: '热力图',
    chart: '图表配置',
    echartsOption: 'ECharts 配置',
  };
  return labels[field] || field;
}

function actionLabel(action: ScreenAiDiffItem['action']): string {
  if (action === 'add') return '新增';
  if (action === 'remove') return '删除';
  return '调整';
}

function actionType(action: ScreenAiDiffItem['action']): 'danger' | 'success' | 'warning' {
  if (action === 'add') return 'success';
  if (action === 'remove') return 'danger';
  return 'warning';
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') return value || '（空）';
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    const text = JSON.stringify(value);
    return text.length > 400 ? `${text.slice(0, 400)}…` : text;
  } catch {
    return String(value);
  }
}

function cellText(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'object') return formatValue(value);
  return String(value);
}

function previewStateText(item: ScreenAiWidgetPreview): string {
  if (item.error) return item.error;
  if (item.skip) return '该组件未配置 SQL，跳过试跑。';
  if (item.errorCode === 'budget') return '试跑预算已用完，该组件未执行。';
  return '';
}

onMounted(() => {
  clock = window.setInterval(() => {
    if (visible.value || previewOpen.value) now.value = Date.now();
  }, 1000);
});

onBeforeUnmount(() => {
  if (clock) window.clearInterval(clock);
});
</script>

<template>
  <el-button size="small" type="primary" plain @click="openDialog">✨ AI 调整</el-button>

  <el-dialog
    v-model="visible"
    :width="'min(900px, calc(100vw - 24px))'"
    top="5vh"
    append-to-body
    :close-on-click-modal="false"
    :before-close="beforeClose"
    :title="kind === 'report' ? 'AI 调整自定义报表' : 'AI 调整自定义大屏'"
  >
    <div class="ai-screen-body" aria-live="polite">
      <p class="ai-screen-note">
        AI 只读取<strong>已保存的版本 v{{ version }}</strong>并生成草稿，不会直接修改页面。
        请先保存画布上的手工修改。流程：确认提示词 → 查看差异和试跑结果 → 手动应用 → 写入新版本。
      </p>

      <div v-if="errorText" class="ai-screen-error" role="alert">
        <span>{{ errorText }}</span>
        <el-button v-if="needsReload" link size="small" type="primary" @click="reloadLatest">
          载入最新版本
        </el-button>
      </div>

      <template v-if="phase === 'input'">
        <el-input
          v-model="instruction"
          type="textarea"
          :rows="4"
          maxlength="2000"
          show-word-limit
          resize="vertical"
          placeholder="例如：把销售额 KPI 的标题改成“本月营收”，并新增一个近 7 天订单趋势折线图"
          :disabled="draftLoading"
        />
        <div class="ai-screen-examples">
          <span class="ai-screen-examples-label">示例：</span>
          <el-button
            v-for="(item, index) in examples"
            :key="index"
            size="small"
            text
            type="primary"
            :disabled="draftLoading"
            @click="instruction = item"
          >
            示例 {{ index + 1 }}
          </el-button>
        </div>
        <p class="ai-screen-hint">
          只会调整页面配置中的标题、组件、布局与 SQL 查询等内容（不得插入 HTML/JS），
          模型改动还要经过服务端白名单校验；试跑最多 30 个组件、每个 20 行、总预算约 2 秒。
        </p>
        <div v-if="draftLoading" class="ai-screen-loading" role="status">
          正在按已确认的提示词生成 AI 草稿（最长约 90 秒）… 生成后仍需你确认才会应用。
        </div>
      </template>

      <template v-else-if="draft">
        <section class="ai-screen-summary">
          <div class="ai-screen-summary-head">
            <h3>AI 调整摘要</h3>
            <el-tag size="small" type="warning">草稿 · 未应用</el-tag>
            <el-tag v-if="draftExpired" size="small" type="danger">已过期</el-tag>
            <span v-else class="ai-screen-expiry">
              剩余约 {{ formatRemaining(draftSeconds) }} 后可重试或丢弃
            </span>
          </div>
          <p class="ai-screen-summary-text">{{ draft.summary || 'AI 调整页面配置' }}</p>
          <p class="ai-screen-meta">
            服务商 {{ draft.providerName || '—' }} · 模型 {{ draft.model || '—' }} ·
            基于版本 v{{ draft.baseVersion }} · 生成于 {{ draft.createdAt || '—' }}
          </p>
        </section>

        <div v-if="applyBlockedMessage" class="ai-screen-warning" role="alert">
          {{ applyBlockedMessage }}
        </div>

        <section v-if="draft.metaDiff?.length" class="ai-screen-section">
          <h3>页面信息变化</h3>
          <ul class="ai-screen-meta-diff">
            <li v-for="change in draft.metaDiff" :key="change.field">
              <strong>{{ fieldLabel(change.field) }}</strong>：
              <span class="ai-screen-before">{{ change.before || '（空）' }}</span>
              <span class="ai-screen-arrow">→</span>
              <span class="ai-screen-after">{{ change.after || '（空）' }}</span>
            </li>
          </ul>
        </section>

        <section class="ai-screen-section">
          <h3>组件差异（{{ draft.diff?.length || 0 }} 项）</h3>
          <div v-if="draft.diff?.length" class="ai-screen-diff-list">
            <div v-for="item in draft.diff" :key="item.widgetId" class="ai-screen-diff-item">
              <div class="ai-screen-diff-head">
                <el-tag size="small" :type="actionType(item.action)">
                  {{ actionLabel(item.action) }}
                </el-tag>
                <strong>{{ item.title || item.widgetId }}</strong>
                <code>{{ item.widgetId }}</code>
              </div>
              <ul v-if="item.changes?.length" class="ai-screen-changes">
                <li v-for="change in item.changes" :key="change.field">
                  <span class="ai-screen-field">{{ fieldLabel(change.field) }}</span>
                  <span class="ai-screen-before">{{ formatValue(change.before) }}</span>
                  <span class="ai-screen-arrow">→</span>
                  <span class="ai-screen-after">{{ formatValue(change.after) }}</span>
                </li>
              </ul>
              <p v-else class="ai-screen-hint">
                {{ item.action === 'add' ? '新组件配置见下方完整草稿。' : '该组件配置发生变化。' }}
              </p>
            </div>
          </div>
          <p v-else class="ai-screen-hint">组件没有变化，仅调整了页面名称或备注。</p>
        </section>

        <section class="ai-screen-section">
          <h3>试跑结果（只读）</h3>
          <p class="ai-screen-hint">
            服务端用候选配置执行只读 SQL 试跑：最多 30 个组件，每组件最多 20 行，总预算约 2 秒。
            试跑不会改动线上页面或数据库数据。
          </p>
          <div v-if="previewEntries.length" class="ai-screen-preview-list">
            <div v-for="[widgetId, result] in previewEntries" :key="widgetId" class="ai-screen-preview">
              <div class="ai-screen-preview-head">
                <strong>{{ widgetTitle(widgetId) }}</strong>
                <code>{{ widgetId }}</code>
                <span class="ai-screen-preview-stat">
                  {{ result.error ? '试跑失败' : result.skip ? '已跳过' : `${result.rowCount} 行 · ${result.elapsedMs} ms` }}
                  <template v-if="result.truncated"> · 已截断</template>
                </span>
              </div>
              <p v-if="previewStateText(result)" class="ai-screen-preview-error">
                {{ previewStateText(result) }}
              </p>
              <div v-else-if="result.rows?.length" class="ai-screen-table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th v-for="(col, ci) in result.columns" :key="ci">{{ col }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="(row, ri) in result.rows" :key="ri">
                      <td v-for="(cell, ci) in row" :key="ci">{{ cellText(cell) }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <p v-else class="ai-screen-hint">查询成功，没有返回数据。</p>
            </div>
          </div>
          <p v-else class="ai-screen-hint">没有可尝试取数的组件（未配置 SQL）。</p>
          <p v-if="draft.previewData?.truncated" class="ai-screen-warning">
            试跑触及时间预算，部分组件未执行或未完成；应用前请留意。
          </p>
        </section>

        <section v-if="validationWarnings.length" class="ai-screen-section">
          <h3>校验提醒（{{ validationWarnings.length }}）</h3>
          <ul class="ai-screen-warnings">
            <li v-for="(warning, index) in validationWarnings" :key="index">{{ warning }}</li>
          </ul>
        </section>

        <details class="ai-screen-json">
          <summary>查看候选配置 JSON（只读，仅供核对）</summary>
          <pre>{{ candidateJson }}</pre>
        </details>
      </template>
    </div>

    <template #footer>
      <div class="ai-screen-footer">
        <span class="ai-screen-footer-note">应用后生成新版本；可在“版本历史”回滚。</span>
        <div class="ai-screen-footer-actions">
          <el-button :disabled="applying || discarding" @click="beforeClose(() => { visible = false; resetState(); })">
            关闭
          </el-button>
          <el-button
            v-if="phase === 'input'"
            type="primary"
            :loading="draftLoading"
            :disabled="draftLoading || previewLoading || discarding"
            @click="requestPreview"
          >
            查看提示词并生成预览
          </el-button>
          <template v-else-if="draft">
            <el-button :loading="discarding" :disabled="applying" @click="discardDraftAndClose">
              丢弃草稿
            </el-button>
            <el-button
              type="primary"
              :loading="applying"
              :disabled="!!applyBlockedMessage || discarding || draftLoading"
              @click="applyDraft"
            >
               应用草稿（v{{ predictedVersion }}）
            </el-button>
          </template>
        </div>
      </div>
    </template>
  </el-dialog>

  <PromptPreviewDialog
    v-model="previewOpen"
    :preview="preview"
    :loading="previewLoading"
    :confirming="draftLoading"
    :error="previewError"
    :expired="previewExpired"
    :seconds-left="previewSeconds"
    @confirm="confirmPreview"
    @retry="requestPreview"
  />
</template>

<style scoped>
.ai-screen-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.ai-screen-note,
.ai-screen-hint,
.ai-screen-meta {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--el-text-color-secondary);
}
.ai-screen-error,
.ai-screen-warning {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 6px;
  font-size: 13px;
  line-height: 1.6;
}
.ai-screen-error {
  color: var(--el-color-danger);
  background: var(--el-color-danger-light-9);
  border: 1px solid var(--el-color-danger-light-7);
}
.ai-screen-warning {
  color: var(--el-color-warning-dark-2);
  background: var(--el-color-warning-light-9);
  border: 1px solid var(--el-color-warning-light-7);
}
.ai-screen-examples {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px;
}
.ai-screen-examples-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.ai-screen-loading {
  padding: 10px 12px;
  border-radius: 6px;
  font-size: 12px;
  color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}
.ai-screen-section {
  border-top: 1px solid var(--el-border-color-lighter);
  padding-top: 10px;
}
.ai-screen-section h3,
.ai-screen-summary h3 {
  margin: 0 0 6px;
  font-size: 13px;
  font-weight: 600;
}
.ai-screen-summary-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 6px;
}
.ai-screen-summary-head h3 {
  margin: 0;
}
.ai-screen-expiry {
  margin-left: auto;
  font-size: 12px;
  color: var(--el-color-warning-dark-2);
}
.ai-screen-summary-text {
  margin: 0 0 4px;
  font-size: 14px;
  line-height: 1.6;
}
.ai-screen-meta-diff,
.ai-screen-changes,
.ai-screen-warnings {
  margin: 0;
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.7;
}
.ai-screen-diff-list,
.ai-screen-preview-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ai-screen-diff-item,
.ai-screen-preview {
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  padding: 8px 10px;
}
.ai-screen-diff-head,
.ai-screen-preview-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 4px;
  font-size: 12px;
}
.ai-screen-diff-head code,
.ai-screen-preview-head code {
  color: var(--el-text-color-secondary);
  font-size: 11px;
}
.ai-screen-preview-stat {
  margin-left: auto;
  color: var(--el-text-color-secondary);
  font-size: 11px;
}
.ai-screen-field {
  display: inline-block;
  min-width: 70px;
  color: var(--el-text-color-secondary);
}
.ai-screen-before {
  color: var(--el-color-danger);
  word-break: break-word;
}
.ai-screen-after {
  color: var(--el-color-success);
  word-break: break-word;
}
.ai-screen-arrow {
  margin: 0 6px;
  color: var(--el-text-color-secondary);
}
.ai-screen-preview-error {
  margin: 0;
  font-size: 12px;
  color: var(--el-color-danger);
}
.ai-screen-table-wrap {
  overflow: auto;
  max-height: 240px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
}
.ai-screen-table-wrap table {
  border-collapse: collapse;
  width: 100%;
  font-size: 11px;
  white-space: nowrap;
}
.ai-screen-table-wrap th,
.ai-screen-table-wrap td {
  padding: 4px 6px;
  border-bottom: 1px solid var(--el-border-color-lighter);
  text-align: left;
}
.ai-screen-table-wrap th {
  position: sticky;
  top: 0;
  background: var(--el-fill-color-light);
}
.ai-screen-json summary {
  cursor: pointer;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.ai-screen-json pre {
  margin: 8px 0 0;
  padding: 8px;
  max-height: 260px;
  overflow: auto;
  border-radius: 4px;
  background: var(--el-fill-color-light);
  font-size: 11px;
  white-space: pre-wrap;
  word-break: break-word;
}
.ai-screen-footer {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.ai-screen-footer-note {
  margin-right: auto;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.ai-screen-footer-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
</style>
