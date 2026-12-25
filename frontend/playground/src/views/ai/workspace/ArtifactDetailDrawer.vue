<script lang="ts" setup>
import type {
  AiWorkspaceArtifactDetailResult,
  AiWorkspaceArtifactLinks,
  AiWorkspaceEditPreview,
  AiWorkspaceManualEditPayload,
  AiWorkspaceRevision,
  AiWorkspaceRevisionSnapshot,
} from '#/api/ai/workspace';

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';

import { aiWorkspaceApi } from '#/api/ai/workspace';
import PromptPreviewDialog from '#/components/ai-prompt-preview/PromptPreviewDialog.vue';
import {
  isPreviewExpired,
  previewSecondsLeft as getPreviewSecondsLeft,
} from '#/components/ai-prompt-preview/prompt-preview';

import {
  artifactFormat,
  artifactTitle,
  formatBytes,
  formatDateTime,
  formatNumber,
  revisionSourceLabel,
  safeFilename,
  toErrorMessage,
  triggerBlobDownload,
} from './utils';

defineOptions({ name: 'AiWorkspaceArtifactDetailDrawer' });

interface Props {
  modelValue: boolean;
  artifactId: number | null;
}

const props = defineProps<Props>();
const emit = defineEmits<{
  'update:modelValue': [value: boolean];
  changed: [];
  closed: [];
}>();

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
});

type DetailTab = 'content' | 'versions' | 'edits';

const tab = ref<DetailTab>('content');
const detail = ref<AiWorkspaceArtifactDetailResult | null>(null);
const loading = ref(false);
const loadError = ref('');
let loadRequest = 0;
const notice = ref('');
const downloadError = ref('');
const downloading = ref(false);

const artifact = computed(() => detail.value?.artifact ?? null);
const versions = computed(() => detail.value?.versions ?? []);
const edits = computed(() => detail.value?.edits ?? []);
const links = computed<AiWorkspaceArtifactLinks>(() => detail.value?.links ?? {});
const sortedVersions = computed(() =>
  [...versions.value].sort((a, b) => b.revisionNo - a.revisionNo),
);
const sortedEdits = computed(() =>
  [...edits.value].sort((a, b) => b.id - a.id),
);

const manualEditing = ref(false);
const manualDraft = ref('');
const manualError = ref('');
const manualSaving = ref(false);

const aiInstruction = ref('');
const aiEditError = ref('');

const previewOpen = ref(false);
const preview = ref<AiWorkspaceEditPreview | null>(null);
const previewLoading = ref(false);
const previewError = ref('');
const previewConfirming = ref(false);
const previewInstruction = ref('');
const previewNow = ref(Date.now());
let previewRequest = 0;
let previewClock: number | undefined;

const previewExpired = computed(() =>
  preview.value ? isPreviewExpired(preview.value, previewNow.value) : false,
);
const previewRemaining = computed(() =>
  preview.value ? getPreviewSecondsLeft(preview.value, previewNow.value) : 0,
);

const snapshotTarget = ref<AiWorkspaceRevision | null>(null);
const snapshot = ref<AiWorkspaceRevisionSnapshot | null>(null);
const snapshotLoading = ref(false);
const snapshotError = ref('');
let snapshotRequest = 0;

const restoreTargetId = ref<number | null>(null);
const restoreError = ref('');
const restoringId = ref<number | null>(null);

const isNarrow = ref(false);
const drawerSize = computed(() =>
  isNarrow.value ? '100%' : 'min(760px, calc(100vw - 24px))',
);

function providerLabel(
  providerName?: null | string,
  model?: null | string,
): string {
  return [providerName, model].filter(Boolean).join(' · ');
}

function revisionNumber(revisionId: number): string {
  const found = versions.value.find((revision) => revision.id === revisionId);
  return found ? `v${found.revisionNo}` : `版本 #${revisionId}`;
}

function applyDetail(result: AiWorkspaceArtifactDetailResult): void {
  detail.value = {
    artifact: result.artifact,
    versions: result.versions ?? [],
    edits: result.edits ?? [],
    links: result.links ?? {},
  };
  manualDraft.value = result.artifact.editText ?? '';
}

function resetForOpen(): void {
  tab.value = 'content';
  notice.value = '';
  downloadError.value = '';
  loading.value = false;
  loadError.value = '';
  manualEditing.value = false;
  manualDraft.value = '';
  manualError.value = '';
  manualSaving.value = false;
  aiInstruction.value = '';
  aiEditError.value = '';
  previewOpen.value = false;
  previewRequest += 1;
  preview.value = null;
  previewError.value = '';
  previewLoading.value = false;
  previewConfirming.value = false;
  previewInstruction.value = '';
  snapshotRequest += 1;
  snapshotTarget.value = null;
  snapshot.value = null;
  snapshotLoading.value = false;
  snapshotError.value = '';
  restoreTargetId.value = null;
  restoreError.value = '';
  restoringId.value = null;
}

async function loadDetail(): Promise<void> {
  const artifactId = props.artifactId;
  if (artifactId === null || artifactId === undefined) return;
  const seq = ++loadRequest;
  loading.value = true;
  loadError.value = '';
  try {
    const result = await aiWorkspaceApi.getArtifact(artifactId);
    if (seq !== loadRequest) return;
    applyDetail(result);
  } catch (error) {
    if (seq !== loadRequest) return;
    loadError.value = toErrorMessage(error, '加载产物详情失败，请稍后重试');
  } finally {
    if (seq === loadRequest) loading.value = false;
  }
}

async function downloadArtifact(): Promise<void> {
  const current = artifact.value;
  if (!current || downloading.value) return;
  downloading.value = true;
  downloadError.value = '';
  try {
    const blob = await aiWorkspaceApi.downloadArtifact(current.id);
    triggerBlobDownload(
      blob,
      safeFilename(current.filename, `artifact-${current.id}`),
    );
  } catch (error) {
    downloadError.value = toErrorMessage(error, '下载失败，请稍后重试');
  } finally {
    downloading.value = false;
  }
}

function beginManualEdit(): void {
  const current = artifact.value;
  if (!current?.editable) return;
  manualEditing.value = true;
  manualDraft.value = current.editText ?? '';
  manualError.value = '';
  notice.value = '';
}

function cancelManualEdit(): void {
  if (manualSaving.value) return;
  manualEditing.value = false;
  manualDraft.value = artifact.value?.editText ?? '';
  manualError.value = '';
}

async function saveManualEdit(): Promise<void> {
  const current = artifact.value;
  if (!current?.editable || manualSaving.value) return;
  if (!manualDraft.value.trim()) {
    manualError.value = '请输入要保存的正文。';
    return;
  }
  if (manualDraft.value === current.editText) {
    manualError.value = '正文没有变化，不需要保存新版本。';
    return;
  }
  manualSaving.value = true;
  manualError.value = '';
  notice.value = '';
  try {
    const payload: AiWorkspaceManualEditPayload = { content: manualDraft.value };
    if (current.currentRevisionId !== null && current.currentRevisionId !== undefined) {
      payload.expectedRevisionId = current.currentRevisionId;
    }
    const result = await aiWorkspaceApi.manualEdit(current.id, payload);
    applyDetail(result);
    manualEditing.value = false;
    clearSnapshot();
    restoreTargetId.value = null;
    restoreError.value = '';
    notice.value = '已保存为手动修订版本，原版本仍然保留。';
    emit('changed');
  } catch (error) {
    manualError.value = toErrorMessage(error, '保存手动修订失败，请重试');
  } finally {
    manualSaving.value = false;
  }
}

function startPreviewClock(): void {
  stopPreviewClock();
  previewNow.value = Date.now();
  previewClock = window.setInterval(() => {
    previewNow.value = Date.now();
  }, 1000);
}

function stopPreviewClock(): void {
  if (previewClock !== undefined) {
    window.clearInterval(previewClock);
    previewClock = undefined;
  }
}

function setPreviewVisible(next: boolean): void {
  if (!next && previewConfirming.value) return;
  previewOpen.value = next;
  if (!next) {
    previewRequest += 1;
    previewLoading.value = false;
    previewError.value = '';
    preview.value = null;
  }
}

async function requestPreview(text?: string): Promise<void> {
  const current = artifact.value;
  if (!current?.editable || previewLoading.value || previewConfirming.value) return;
  const instruction = (text ?? aiInstruction.value).trim();
  if (!instruction) {
    aiEditError.value = '请先填写修改要求，再预览 AI 改稿。';
    return;
  }
  aiEditError.value = '';
  previewRequest += 1;
  const seq = previewRequest;
  previewOpen.value = true;
  preview.value = null;
  previewError.value = '';
  previewLoading.value = true;
  previewInstruction.value = instruction;
  aiInstruction.value = instruction;
  previewNow.value = Date.now();
  try {
    const result = await aiWorkspaceApi.previewEdit(current.id, instruction);
    if (seq !== previewRequest) return;
    preview.value = result;
    previewNow.value = Date.now();
  } catch (error) {
    if (seq !== previewRequest) return;
    previewError.value = toErrorMessage(error, '生成修改预览失败，请稍后重试');
  } finally {
    if (seq === previewRequest) previewLoading.value = false;
  }
}

function handlePreviewRetry(): void {
  void requestPreview(previewInstruction.value || aiInstruction.value);
}

function handleRepreview(text: string): void {
  aiInstruction.value = text;
  void requestPreview(text);
}

async function confirmPreview(): Promise<void> {
  const current = artifact.value;
  const currentPreview = preview.value;
  if (!current || !currentPreview || previewLoading.value || previewConfirming.value) {
    return;
  }
  if (isPreviewExpired(currentPreview, previewNow.value)) {
    previewError.value = '本次预览已过期，请重新查看一份新的预览后再确认。';
    return;
  }
  previewConfirming.value = true;
  previewError.value = '';
  try {
    const result = await aiWorkspaceApi.confirmEdit(current.id, {
      previewId: currentPreview.previewId,
      previewHash: currentPreview.previewHash,
    });
    if (props.artifactId !== current.id) {
      emit('changed');
      return;
    }
    applyDetail(result);
    manualEditing.value = false;
    clearSnapshot();
    restoreTargetId.value = null;
    restoreError.value = '';
    previewOpen.value = false;
    previewRequest += 1;
    preview.value = null;
    previewError.value = '';
    previewInstruction.value = '';
    aiInstruction.value = '';
    tab.value = 'content';
    const newRevision = result.version?.revisionNo ?? result.artifact.versionCount;
    notice.value = result.reply?.trim()
      ? `已生成新版本 v${newRevision}。AI 说明：${result.reply.trim()}`
      : `已生成新版本 v${newRevision}，原版本仍然保留。`;
    emit('changed');
  } catch (error) {
    previewError.value = toErrorMessage(
      error,
      'AI 改稿失败，预览可能已失效，请重新查看后再试。',
    );
  } finally {
    previewConfirming.value = false;
  }
}

function clearSnapshot(): void {
  snapshotRequest += 1;
  snapshotTarget.value = null;
  snapshot.value = null;
  snapshotLoading.value = false;
  snapshotError.value = '';
}

async function viewRevision(revision: AiWorkspaceRevision): Promise<void> {
  const current = artifact.value;
  if (!current) return;
  restoreTargetId.value = null;
  restoreError.value = '';
  snapshotRequest += 1;
  const seq = snapshotRequest;
  snapshotTarget.value = revision;
  snapshot.value = null;
  snapshotError.value = '';
  snapshotLoading.value = true;
  try {
    const result = await aiWorkspaceApi.getRevision(current.id, revision.id);
    if (seq !== snapshotRequest) return;
    snapshot.value = result;
  } catch (error) {
    if (seq !== snapshotRequest) return;
    snapshotError.value = toErrorMessage(error, '加载历史正文失败，请重试');
  } finally {
    if (seq === snapshotRequest) snapshotLoading.value = false;
  }
}

function askRestore(revision: AiWorkspaceRevision): void {
  if (restoringId.value !== null) return;
  restoreTargetId.value = revision.id;
  restoreError.value = '';
  clearSnapshot();
}

function cancelRestore(): void {
  if (restoringId.value !== null) return;
  restoreTargetId.value = null;
  restoreError.value = '';
}

function restoreConfirmButtonLabel(revision: AiWorkspaceRevision): string {
  return restoringId.value === revision.id ? '恢复中…' : '确认恢复';
}

async function confirmRestore(revision: AiWorkspaceRevision): Promise<void> {
  const current = artifact.value;
  if (!current?.editable || restoringId.value !== null) return;
  if (current.currentRevisionId === null || current.currentRevisionId === undefined) {
    restoreError.value = '无法确认当前版本，请先重新加载产物后再试。';
    return;
  }
  restoringId.value = revision.id;
  restoreError.value = '';
  notice.value = '';
  try {
    const result = await aiWorkspaceApi.restoreRevision(
      current.id,
      revision.id,
      current.currentRevisionId,
    );
    applyDetail(result);
    clearSnapshot();
    restoreTargetId.value = null;
    manualEditing.value = false;
    notice.value = `已恢复 v${revision.revisionNo} 的正文，并追加为新的当前版本；全部历史版本仍保留。`;
    emit('changed');
  } catch (error) {
    restoreError.value = toErrorMessage(error, '恢复版本失败，请重新加载后重试');
  } finally {
    restoringId.value = null;
  }
}

function syncNarrow(): void {
  isNarrow.value = window.innerWidth <= 760;
}

function handleDrawerClosed(): void {
  emit('closed');
}

watch(previewOpen, (open) => {
  if (open) startPreviewClock();
  else stopPreviewClock();
});

watch(
  () => [props.modelValue, props.artifactId] as const,
  ([open, artifactId]) => {
    if (open && typeof artifactId === 'number') {
      resetForOpen();
      detail.value = null;
      loadError.value = '';
      void loadDetail();
      return;
    }
    if (!open) {
      loadRequest += 1;
      previewRequest += 1;
      snapshotRequest += 1;
      previewOpen.value = false;
      previewLoading.value = false;
      previewConfirming.value = false;
      preview.value = null;
      previewError.value = '';
      snapshotLoading.value = false;
    }
  },
  { immediate: true },
);

onMounted(() => {
  syncNarrow();
  window.addEventListener('resize', syncNarrow, { passive: true });
});

onBeforeUnmount(() => {
  window.removeEventListener('resize', syncNarrow);
  stopPreviewClock();
  loadRequest += 1;
  previewRequest += 1;
  snapshotRequest += 1;
});
</script>

<template>
  <el-drawer
    v-model="visible"
    class="aiws-detail-drawer"
    modal-class="aiws-detail-overlay"
    :size="drawerSize"
    :with-header="false"
    append-to-body
    :close-on-click-modal="false"
    @closed="handleDrawerClosed"
  >
    <div class="aiws-detail-shell">
      <header class="aiws-detail-head">
        <div class="aiws-detail-topline">
          <span class="aiws-eyebrow">AI 产物</span>
          <button
            type="button"
            class="aiws-btn is-quiet is-small"
            @click="visible = false"
          >
            关闭
          </button>
        </div>
        <template v-if="artifact">
          <h2 class="aiws-detail-title">{{ artifactTitle(artifact) }}</h2>
          <div class="aiws-detail-meta">
            <span class="aiws-chip">{{ artifactFormat(artifact) }}</span>
            <span class="aiws-detail-filename">{{ artifact.filename }}</span>
            <span>{{ formatBytes(artifact.sizeBytes) }}</span>
            <span>{{ artifact.versionCount }} 个版本</span>
            <span v-if="links.conversationId !== null && links.conversationId !== undefined">
              来自对话 #{{ links.conversationId }}
            </span>
            <span v-if="artifact.runId !== null && artifact.runId !== undefined">
              运行 #{{ artifact.runId }}
            </span>
          </div>
          <p v-if="!artifact.editable" class="aiws-detail-readonly">
            <strong>只读：</strong>
            {{ artifact.editReason || '此产物不支持在线改写，可查看版本或下载原文件。' }}
          </p>
          <div class="aiws-detail-actions">
            <button
              type="button"
              class="aiws-btn is-small"
              :disabled="downloading"
              @click="downloadArtifact"
            >
              {{ downloading ? '下载中…' : '下载原文件' }}
            </button>
            <a
              v-if="links.openReportUrl"
              class="aiws-btn is-quiet is-small"
              :href="links.openReportUrl"
              target="_blank"
              rel="noopener noreferrer"
            >
              打开报告 ↗
            </a>
            <a
              v-if="links.openPptUrl"
              class="aiws-btn is-quiet is-small"
              :href="links.openPptUrl"
              target="_blank"
              rel="noopener noreferrer"
            >
              打开 PPT ↗
            </a>
          </div>
        </template>
      </header>

      <div v-if="loading" class="aiws-detail-state" role="status">
        <span class="aiws-spinner" aria-hidden="true"></span>
        <strong>正在打开产物…</strong>
      </div>
      <div v-else-if="loadError" class="aiws-detail-state" role="alert">
        <strong>产物详情加载失败</strong>
        <p>{{ loadError }}</p>
        <button type="button" class="aiws-btn is-small" @click="loadDetail">重试</button>
      </div>
      <template v-else-if="detail && artifact">
        <div class="aiws-detail-tabs" role="tablist" aria-label="产物详情分类">
          <button
            type="button"
            role="tab"
            class="aiws-detail-tab"
            :aria-selected="tab === 'content'"
            :class="{ 'is-active': tab === 'content' }"
            @click="tab = 'content'"
          >
            正文
          </button>
          <button
            type="button"
            role="tab"
            class="aiws-detail-tab"
            :aria-selected="tab === 'versions'"
            :class="{ 'is-active': tab === 'versions' }"
            @click="tab = 'versions'"
          >
            版本历史 <span>{{ versions.length }}</span>
          </button>
          <button
            type="button"
            role="tab"
            class="aiws-detail-tab"
            :aria-selected="tab === 'edits'"
            :class="{ 'is-active': tab === 'edits' }"
            @click="tab = 'edits'"
          >
            修订记录 <span>{{ edits.length }}</span>
          </button>
        </div>

        <div class="aiws-detail-scroll" tabindex="0" aria-label="产物详情内容">
          <div v-if="notice" class="aiws-notice" role="status">
            <p>{{ notice }}</p>
            <button
              type="button"
              class="aiws-btn is-quiet is-small"
              aria-label="关闭提示"
              @click="notice = ''"
            >
              ×
            </button>
          </div>
          <div v-if="downloadError" class="aiws-alert" role="alert">
            <div class="aiws-alert-text">
              <strong>下载未完成</strong>
              <p>{{ downloadError }}</p>
            </div>
          </div>

          <section
            v-if="tab === 'content'"
            class="aiws-detail-pane"
            role="tabpanel"
            aria-label="正文"
          >
            <section v-if="artifact.editable" class="aiws-edit-prompt">
              <div class="aiws-pane-heading">
                <div>
                  <span class="aiws-eyebrow">AI 改稿</span>
                  <h3>描述你想要的修改</h3>
                </div>
                <span class="aiws-panel-note">先预览，确认后才会生成新版本</span>
              </div>
              <label class="aiws-field-label" for="aiws-ai-instruction">修改要求</label>
              <textarea
                id="aiws-ai-instruction"
                v-model="aiInstruction"
                class="aiws-textarea"
                rows="3"
                :disabled="previewLoading || previewConfirming"
                placeholder="例如：把正文压缩为 5 条要点，保留关键数字和出处，并在末尾补一行适用范围。"
              ></textarea>
              <p v-if="aiEditError" class="aiws-inline-error" role="alert">
                {{ aiEditError }}
              </p>
              <div class="aiws-edit-prompt-bar">
                <button
                  type="button"
                  class="aiws-btn is-primary"
                  :disabled="previewLoading || previewConfirming"
                  @click="requestPreview()"
                >
                  {{ previewLoading ? '生成预览中…' : '预览 AI 改稿' }}
                </button>
                <span class="aiws-panel-note">会先展示将发送的提示词，不会立即改写正文。</span>
              </div>
            </section>

            <div class="aiws-doc-head">
              <h3>当前正文</h3>
              <span v-if="manualEditing">正在手动修订</span>
              <span v-else>{{ formatNumber(artifact.editText.length) }} 字符</span>
            </div>

            <template v-if="!manualEditing">
              <pre v-if="artifact.editText" class="aiws-doc-view" tabindex="0">{{ artifact.editText }}</pre>
              <div v-else class="aiws-state is-compact">
                <strong>没有可展示的文本正文</strong>
                <p>可以查看版本历史，或下载原文件；这类产物暂不支持在线改稿。</p>
              </div>
              <div v-if="artifact.editable" class="aiws-body-actions">
                <button type="button" class="aiws-btn" @click="beginManualEdit">
                  手动修订
                </button>
                <span class="aiws-panel-note">手动修改正文会保存为新版本，原版本仍然保留。</span>
              </div>
            </template>
            <template v-else>
              <label class="aiws-field-label" for="aiws-manual-editor">正文（手动修订）</label>
              <textarea
                id="aiws-manual-editor"
                v-model="manualDraft"
                class="aiws-textarea is-code"
                rows="18"
                spellcheck="false"
                :disabled="manualSaving"
              ></textarea>
              <div class="aiws-edit-meta">
                <span>{{ formatNumber(manualDraft.length) }} 字符</span>
                <span>保存后追加为新版本</span>
              </div>
              <p v-if="manualError" class="aiws-inline-error" role="alert">
                {{ manualError }}
              </p>
              <div class="aiws-body-actions">
                <button
                  type="button"
                  class="aiws-btn is-primary"
                  :disabled="manualSaving"
                  @click="saveManualEdit"
                >
                  {{ manualSaving ? '保存中…' : '保存为手动修订版本' }}
                </button>
                <button
                  type="button"
                  class="aiws-btn"
                  :disabled="manualSaving"
                  @click="cancelManualEdit"
                >
                  取消
                </button>
              </div>
            </template>
          </section>

          <section
            v-else-if="tab === 'versions'"
            class="aiws-detail-pane"
            role="tabpanel"
            aria-label="版本历史"
          >
            <div class="aiws-pane-heading">
              <div>
                <h3>版本历史</h3>
                <p>每次保存都会新增版本，历史版本不会被覆盖。</p>
              </div>
            </div>
            <div v-if="!sortedVersions.length" class="aiws-state is-compact">
              <strong>暂无版本记录</strong>
            </div>
            <div v-else class="aiws-version-list">
              <article
                v-for="revision in sortedVersions"
                :key="revision.id"
                class="aiws-version"
                :class="{ 'is-current': revision.isCurrent }"
              >
                <div class="aiws-version-head">
                  <div class="aiws-version-title">
                    <span class="aiws-chip">v{{ revision.revisionNo }}</span>
                    <strong>{{ revisionSourceLabel(revision.source) }}</strong>
                    <span v-if="revision.isCurrent" class="aiws-badge is-editable">当前版本</span>
                  </div>
                  <time class="aiws-version-time">{{ formatDateTime(revision.createTime) }}</time>
                </div>
                <p v-if="revision.summary" class="aiws-version-summary">
                  {{ revision.summary }}
                </p>
                <p v-if="revision.instruction" class="aiws-version-instruction">
                  <span>改稿要求</span>{{ revision.instruction }}
                </p>
                <div class="aiws-version-meta">
                  <span>{{ formatNumber(revision.chars) }} 字符</span>
                  <span v-if="revision.creator">修订人：{{ revision.creator }}</span>
                  <span v-if="providerLabel(revision.providerName, revision.model)">
                    {{ providerLabel(revision.providerName, revision.model) }}
                  </span>
                </div>
                <div class="aiws-version-actions">
                  <button
                    type="button"
                    class="aiws-btn is-small"
                    @click="viewRevision(revision)"
                  >
                    {{ snapshotTarget && snapshotTarget.id === revision.id ? '刷新正文快照' : '查看正文' }}
                  </button>
                  <button
                    v-if="artifact.editable && !revision.isCurrent"
                    type="button"
                    class="aiws-btn is-small"
                    :disabled="restoringId !== null"
                    @click="askRestore(revision)"
                  >
                    恢复到此版本
                  </button>
                </div>
                <div
                  v-if="restoreTargetId === revision.id"
                  class="aiws-restore-confirm"
                  role="group"
                  aria-label="确认恢复版本"
                >
                  <p>
                    恢复后正文将变为 v{{ revision.revisionNo }} 的内容，并追加为一个新版本；已有版本都会保留。
                  </p>
                  <div class="aiws-restore-actions">
                    <button
                      type="button"
                      class="aiws-btn is-primary is-small"
                      :disabled="restoringId !== null"
                      @click="confirmRestore(revision)"
                    >
                      {{ restoreConfirmButtonLabel(revision) }}
                    </button>
                    <button
                      type="button"
                      class="aiws-btn is-small"
                      :disabled="restoringId !== null"
                      @click="cancelRestore"
                    >
                      取消
                    </button>
                  </div>
                  <p v-if="restoreError" class="aiws-inline-error" role="alert">
                    {{ restoreError }}
                  </p>
                </div>
                <div
                  v-if="snapshotTarget && snapshotTarget.id === revision.id"
                  class="aiws-snapshot"
                >
                  <div class="aiws-snapshot-head">
                    <strong>v{{ revision.revisionNo }} 正文快照</strong>
                    <button type="button" class="aiws-btn is-quiet is-small" @click="clearSnapshot">
                      收起
                    </button>
                  </div>
                  <p v-if="snapshotLoading" class="aiws-snapshot-status" role="status">
                    正在读取历史正文…
                  </p>
                  <div v-else-if="snapshotError" class="aiws-snapshot-error" role="alert">
                    <p>{{ snapshotError }}</p>
                    <button type="button" class="aiws-btn is-small" @click="viewRevision(revision)">
                      重试
                    </button>
                  </div>
                  <pre v-else-if="snapshot" class="aiws-doc-view is-history">{{ snapshot.editText || '该版本没有可展示的文本正文。' }}</pre>
                </div>
              </article>
            </div>
          </section>

          <section
            v-else
            class="aiws-detail-pane"
            role="tabpanel"
            aria-label="修订记录"
          >
            <div class="aiws-pane-heading">
              <div>
                <h3>修订记录</h3>
                <p>最新的修订在前。每次修订都会留下要求、回复和对应版本。</p>
              </div>
            </div>
            <div v-if="!sortedEdits.length" class="aiws-state is-compact">
              <strong>暂无修订记录</strong>
              <p>通过 AI 改稿或手动修订后会出现在这里。</p>
            </div>
            <div v-else class="aiws-edit-list">
              <article v-for="edit in sortedEdits" :key="edit.id" class="aiws-edit-record">
                <header class="aiws-edit-record-head">
                  <time>{{ formatDateTime(edit.createTime) }}</time>
                  <span class="aiws-edit-target">→ {{ revisionNumber(edit.revisionId) }}</span>
                </header>
                <div class="aiws-edit-field">
                  <span>修改要求</span>
                  <p>{{ edit.instruction || '—' }}</p>
                </div>
                <div class="aiws-edit-field">
                  <span>回复</span>
                  <p>{{ edit.reply || '—' }}</p>
                </div>
                <footer v-if="providerLabel(edit.providerName, edit.model)" class="aiws-edit-record-foot">
                  {{ providerLabel(edit.providerName, edit.model) }}
                </footer>
              </article>
            </div>
          </section>
        </div>
      </template>
    </div>
  </el-drawer>

  <PromptPreviewDialog
    class="aiws-edit-preview-dialog"
    :model-value="previewOpen"
    :preview="preview"
    :loading="previewLoading"
    :confirming="previewConfirming"
    :error="previewError"
    :expired="previewExpired"
    :seconds-left="previewRemaining"
    edit-label="本次修改要求"
    :edit-value="previewInstruction"
    :edit-allow-empty="false"
    @update:model-value="setPreviewVisible"
    @confirm="confirmPreview"
    @retry="handlePreviewRetry"
    @repreview="handleRepreview"
  />
</template>
