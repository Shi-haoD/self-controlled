<script lang="ts" setup>
import type { AiWorkspaceFile, AiWorkspaceFileList } from '#/api/ai';
import type {
  AiWorkspaceArtifactSummary,
  AiWorkspaceHub,
} from '#/api/ai/workspace';

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';

import { aiApi } from '#/api/ai';
import { aiWorkspaceApi } from '#/api/ai/workspace';

import ArtifactDetailDrawer from './ArtifactDetailDrawer.vue';
import {
  artifactFormat,
  artifactTitle,
  formatBytes,
  formatDateTime,
  formatNumber,
  percentOf,
  safeFilename,
  toErrorMessage,
  triggerBlobDownload,
} from './utils';
import './workspace.css';

defineOptions({ name: 'AiWorkspacePage' });

type WorkspaceTab = 'artifacts' | 'files' | 'recent';

const hub = ref<AiWorkspaceHub | null>(null);
const hubLoading = ref(false);
const hubError = ref('');
const refreshing = ref(false);
let hubRequest = 0;

const tab = ref<WorkspaceTab>('artifacts');
const search = ref('');

const files = ref<AiWorkspaceFile[]>([]);
const filesMeta = ref<AiWorkspaceFileList | null>(null);
const filesLoading = ref(false);
const filesError = ref('');
const filesLoaded = ref(false);
let filesRequest = 0;

const pendingFiles = ref<File[]>([]);
const directory = ref('');
const uploadNotice = ref('');
const uploadError = ref('');
const uploading = ref(false);
const uploadProgress = ref<{ current: number; fileName: string; total: number } | null>(null);
const fileInput = ref<HTMLInputElement | null>(null);

const actionNotice = ref('');
const actionError = ref('');
const downloadingId = ref<number | null>(null);

const detailOpen = ref(false);
const detailId = ref<number | null>(null);

const storage = computed(() => hub.value?.storage ?? null);
const artifacts = computed(() => hub.value?.artifacts ?? []);
const recentFiles = computed(() => hub.value?.recentFiles ?? []);
const storageUsage = computed(() => storage.value?.usageBytes ?? null);
const storageQuota = computed(() => storage.value?.quotaBytes ?? null);
const usagePercent = computed(() => percentOf(storageUsage.value, storageQuota.value));
const quotaAvailable = computed(
  () => typeof storageQuota.value === 'number' && storageQuota.value > 0,
);
const usageText = computed(() =>
  storageUsage.value === null ? '—' : formatBytes(storageUsage.value),
);
const quotaText = computed(() =>
  storageQuota.value === null ? '未设置' : formatBytes(storageQuota.value),
);

const normalizedSearch = computed(() => search.value.trim().toLowerCase());
const filteredArtifacts = computed(() => {
  const query = normalizedSearch.value;
  if (!query) return artifacts.value;
  return artifacts.value.filter((item) => {
    const haystack = [
      artifactTitle(item),
      item.filename,
      item.format,
      String(item.id),
      item.editable ? '可编辑' : '只读',
    ]
      .join(' ')
      .toLowerCase();
    return haystack.includes(query);
  });
});

const pendingSummary = computed(() => {
  const names = pendingFiles.value.slice(0, 3).map((file) => file.name).join('、');
  const more = pendingFiles.value.length > 3 ? ` 等 ${pendingFiles.value.length} 个文件` : '';
  return `${names}${more}`;
});

const uploadButtonLabel = computed(() => {
  if (uploading.value) return '上传中…';
  if (pendingFiles.value.length) return `上传 ${pendingFiles.value.length} 个文件`;
  return '上传文件';
});

const uploadProgressText = computed(() => {
  const current = uploadProgress.value;
  if (!current) return '';
  return `正在上传 ${current.current}/${current.total}：${current.fileName}`;
});

function fileFormat(file: AiWorkspaceFile): string {
  return artifactFormat({ filename: file.name });
}

async function loadHub(): Promise<void> {
  const seq = ++hubRequest;
  hubLoading.value = true;
  try {
    const result = await aiWorkspaceApi.getHub();
    if (seq !== hubRequest) return;
    hub.value = result;
    hubError.value = '';
  } catch (error) {
    if (seq !== hubRequest) return;
    hubError.value = toErrorMessage(error, '加载 AI 工作区失败，请稍后重试');
  } finally {
    if (seq === hubRequest) hubLoading.value = false;
  }
}

async function loadFiles(force = false): Promise<void> {
  if (filesLoading.value && !force) return;
  const seq = ++filesRequest;
  filesLoading.value = true;
  try {
    const result = await aiApi.listWorkspaceFiles({ limit: 200 });
    if (seq !== filesRequest) return;
    files.value = result.items ?? [];
    filesMeta.value = result;
    filesLoaded.value = true;
    filesError.value = '';
  } catch (error) {
    if (seq !== filesRequest) return;
    filesError.value = toErrorMessage(error, '加载私有文件失败，请稍后重试');
  } finally {
    if (seq === filesRequest) filesLoading.value = false;
  }
}

async function refreshWorkspace(): Promise<void> {
  if (refreshing.value) return;
  refreshing.value = true;
  actionError.value = '';
  try {
    await loadHub();
    if (tab.value === 'files') await loadFiles(true);
  } finally {
    refreshing.value = false;
  }
}

function openDetail(id: number): void {
  detailId.value = id;
  detailOpen.value = true;
}

function handleDetailChanged(): void {
  actionNotice.value = '产物已更新，正在刷新工作区统计。';
  void loadHub();
}

async function handleDownload(item: AiWorkspaceArtifactSummary): Promise<void> {
  if (downloadingId.value !== null) return;
  downloadingId.value = item.id;
  actionError.value = '';
  try {
    const blob = await aiWorkspaceApi.downloadArtifact(item.id);
    triggerBlobDownload(blob, safeFilename(item.filename, `artifact-${item.id}`));
  } catch (error) {
    actionError.value = `下载「${artifactTitle(item)}」失败：${toErrorMessage(error, '下载失败')}`;
  } finally {
    downloadingId.value = null;
  }
}

function openFilePicker(): void {
  fileInput.value?.click();
}

function onFilesPicked(event: Event): void {
  const input = event.target as HTMLInputElement;
  pendingFiles.value = Array.from(input.files ?? []);
  uploadError.value = '';
  uploadNotice.value = '';
}

function clearPendingFiles(): void {
  pendingFiles.value = [];
  if (fileInput.value) fileInput.value.value = '';
}

async function uploadSelectedFiles(): Promise<void> {
  if (uploading.value || pendingFiles.value.length === 0) return;
  uploading.value = true;
  uploadError.value = '';
  uploadNotice.value = '';
  const queue = [...pendingFiles.value];
  const directoryName = directory.value.trim();
  const failedFiles: File[] = [];
  const failures: string[] = [];
  let succeeded = 0;
  let replaced = 0;
  try {
    for (let index = 0; index < queue.length; index += 1) {
      const file = queue[index]!;
      uploadProgress.value = {
        current: index + 1,
        fileName: file.name,
        total: queue.length,
      };
      try {
        const result = await aiApi.uploadWorkspaceFile(
          file,
          directoryName || undefined,
        );
        succeeded += 1;
        if (result.replaced) replaced += 1;
      } catch (error) {
        failedFiles.push(file);
        failures.push(`${file.name}：${toErrorMessage(error, '上传失败')}`);
      }
    }
    pendingFiles.value = failedFiles;
    if (fileInput.value) fileInput.value.value = '';
    if (succeeded > 0) {
      uploadNotice.value = `已上传 ${succeeded} 个文件${replaced ? `（其中 ${replaced} 个覆盖了同名文件）` : ''}。`;
      await Promise.all([loadFiles(true), loadHub()]);
    }
    if (failures.length) uploadError.value = failures.join('；');
  } finally {
    uploading.value = false;
    uploadProgress.value = null;
  }
}

watch(tab, (next) => {
  if (next === 'files' && !filesLoaded.value && !filesLoading.value) {
    void loadFiles();
  }
});

watch(detailOpen, (open) => {
  if (open) {
    actionNotice.value = '';
  }
});

onMounted(() => {
  void loadHub();
});

onBeforeUnmount(() => {
  hubRequest += 1;
  filesRequest += 1;
});
</script>

<template>
  <section class="aiws-page" aria-labelledby="aiws-page-title">
    <div class="aiws-shell">
      <header class="aiws-head">
        <div class="aiws-head-text">
          <p class="aiws-eyebrow">你的 AI 成果</p>
          <h1 id="aiws-page-title">AI 工作区</h1>
          <p class="aiws-head-desc">
            集中查看 AI 生成的文档产物，继续改稿、回看版本，并管理自己的私有文件。
          </p>
        </div>
        <div class="aiws-head-actions">
          <router-link class="aiws-btn is-quiet" to="/ai/chat">去 AI 对话</router-link>
          <button
            type="button"
            class="aiws-btn"
            :disabled="refreshing || hubLoading"
            @click="refreshWorkspace"
          >
            {{ refreshing ? '刷新中…' : '刷新' }}
          </button>
        </div>
      </header>

      <div class="aiws-scroll" tabindex="0" aria-label="AI 工作区内容">
        <div class="aiws-content" :aria-busy="hubLoading">
          <div v-if="hubError" class="aiws-alert" role="alert">
            <div class="aiws-alert-text">
              <strong>{{ hub ? '刷新失败，当前显示上次数据' : '工作区加载失败' }}</strong>
              <p>{{ hubError }}</p>
            </div>
            <button type="button" class="aiws-btn is-small" @click="loadHub">
              {{ hubLoading ? '重试中…' : '重试' }}
            </button>
          </div>
          <div v-if="actionError" class="aiws-alert" role="alert">
            <div class="aiws-alert-text">
              <strong>操作未完成</strong>
              <p>{{ actionError }}</p>
            </div>
            <button type="button" class="aiws-btn is-small" @click="actionError = ''">
              知道了
            </button>
          </div>
          <div v-if="actionNotice" class="aiws-notice" role="status">
            <span>{{ actionNotice }}</span>
            <button
              type="button"
              class="aiws-btn is-quiet is-small"
              aria-label="关闭提示"
              @click="actionNotice = ''"
            >
              ×
            </button>
          </div>
          <div v-if="!hub && hubLoading" class="aiws-state" role="status">
            <span class="aiws-spinner" aria-hidden="true"></span>
            <strong>正在整理工作区…</strong>
          </div>

          <template v-if="hub">
            <section class="aiws-summary" aria-label="工作区概览">
              <div class="aiws-metrics">
                <article class="aiws-metric">
                  <span class="aiws-metric-label">文档产物</span>
                  <strong class="aiws-metric-value">{{ formatNumber(hub.stats.artifactCount) }}</strong>
                  <span class="aiws-metric-hint">已保存的作品</span>
                </article>
                <article class="aiws-metric">
                  <span class="aiws-metric-label">可编辑产物</span>
                  <strong class="aiws-metric-value">{{ formatNumber(hub.stats.editableArtifactCount) }}</strong>
                  <span class="aiws-metric-hint">可在线继续改稿</span>
                </article>
                <article class="aiws-metric">
                  <span class="aiws-metric-label">历史版本</span>
                  <strong class="aiws-metric-value">{{ formatNumber(hub.stats.revisionCount) }}</strong>
                  <span class="aiws-metric-hint">保留每次改动</span>
                </article>
                <article class="aiws-metric">
                  <span class="aiws-metric-label">修改记录</span>
                  <strong class="aiws-metric-value">{{ formatNumber(hub.stats.editCount) }}</strong>
                  <span class="aiws-metric-hint">AI 与手动修订</span>
                </article>
              </div>

              <article class="aiws-storage" aria-label="私有文件存储用量">
                <header class="aiws-storage-head">
                  <div>
                    <span class="aiws-eyebrow">存储</span>
                    <h2>私有文件存储</h2>
                  </div>
                  <span v-if="quotaAvailable" class="aiws-storage-pct">
                    {{ usagePercent }}%
                  </span>
                </header>
                <p class="aiws-storage-amount">
                  <strong>{{ usageText }}</strong>
                  <span>/ {{ quotaText }}</span>
                </p>
                <div
                  v-if="quotaAvailable"
                  class="aiws-progress"
                  role="progressbar"
                  aria-label="私有文件已用额度"
                  aria-valuemin="0"
                  aria-valuemax="100"
                  :aria-valuenow="usagePercent"
                >
                  <span :style="{ width: usagePercent + '%' }"></span>
                </div>
                <p class="aiws-storage-note">
                  {{ quotaAvailable ? '额度仅统计私有文件，不含 AI 产物与历史版本。' : '服务端暂未提供文件配额。' }}
                </p>
                <div class="aiws-storage-facts">
                  <span>AI 产物 {{ formatBytes(hub.stats.artifactBytes) }}</span>
                  <span>历史版本 {{ formatBytes(hub.storage.revisionBytes) }}</span>
                  <span>文件 {{ hub.storage.fileCount === null ? '—' : formatNumber(hub.storage.fileCount) }} 个</span>
                </div>
              </article>
            </section>

            <nav class="aiws-tabs" role="tablist" aria-label="工作区内容分类">
              <button
                type="button"
                role="tab"
                class="aiws-tab"
                :aria-selected="tab === 'artifacts'"
                :tabindex="tab === 'artifacts' ? 0 : -1"
                aria-controls="aiws-panel-artifacts"
                @click="tab = 'artifacts'"
              >
                文档产物 <span class="aiws-tab-count">{{ hub.stats.artifactCount }}</span>
              </button>
              <button
                type="button"
                role="tab"
                class="aiws-tab"
                :aria-selected="tab === 'files'"
                :tabindex="tab === 'files' ? 0 : -1"
                aria-controls="aiws-panel-files"
                @click="tab = 'files'"
              >
                私有文件
                <span class="aiws-tab-count">{{ hub.storage.fileCount === null ? '—' : hub.storage.fileCount }}</span>
              </button>
              <button
                type="button"
                role="tab"
                class="aiws-tab"
                :aria-selected="tab === 'recent'"
                :tabindex="tab === 'recent' ? 0 : -1"
                aria-controls="aiws-panel-recent"
                @click="tab = 'recent'"
              >
                最近使用 <span class="aiws-tab-count">{{ hub.recentFiles.length }}</span>
              </button>
            </nav>

            <section
              v-if="tab === 'artifacts'"
              id="aiws-panel-artifacts"
              class="aiws-panel"
              role="tabpanel"
              aria-label="文档产物"
            >
              <div class="aiws-panel-head">
                <div>
                  <h2>文档产物</h2>
                  <p>打开任一产物即可查看正文、版本历史和修订记录。</p>
                </div>
                <div v-if="artifacts.length" class="aiws-search">
                  <input
                    v-model="search"
                    type="search"
                    aria-label="搜索文档产物"
                    placeholder="搜索标题、文件名或格式"
                  />
                  <button
                    v-if="search"
                    type="button"
                    class="aiws-search-clear"
                    aria-label="清除搜索"
                    @click="search = ''"
                  >
                    <span aria-hidden="true">×</span>
                  </button>
                </div>
              </div>

              <div v-if="!artifacts.length" class="aiws-state">
                <strong>还没有 AI 产物</strong>
                <p>在 AI 对话中生成文档后，它们会出现在这里。</p>
                <router-link class="aiws-btn is-primary is-small" to="/ai/chat">
                  去 AI 对话
                </router-link>
              </div>
              <template v-else-if="filteredArtifacts.length">
                <p class="aiws-result-count">
                  <template v-if="normalizedSearch">找到 {{ filteredArtifacts.length }} 个匹配的产物</template>
                  <template v-else>最近生成的 {{ artifacts.length }} 个产物</template>
                </p>
                <div class="aiws-grid">
                  <article
                    v-for="item in filteredArtifacts"
                    :key="item.id"
                    class="aiws-card"
                  >
                    <div class="aiws-card-head">
                      <span class="aiws-chip">{{ artifactFormat(item) }}</span>
                      <span
                        class="aiws-badge"
                        :class="item.editable ? 'is-editable' : 'is-readonly'"
                      >
                        {{ item.editable ? '可编辑' : '只读' }}
                      </span>
                    </div>
                    <button
                      type="button"
                      class="aiws-card-title"
                      @click="openDetail(item.id)"
                    >
                      <strong>{{ artifactTitle(item) }}</strong>
                      <span class="aiws-card-file">{{ item.filename }}</span>
                    </button>
                    <p
                      v-if="!item.editable && item.editReason"
                      class="aiws-card-reason"
                    >
                      {{ item.editReason }}
                    </p>
                    <dl class="aiws-card-meta">
                      <div><dt>版本</dt><dd>{{ item.versionCount }} 版</dd></div>
                      <div><dt>大小</dt><dd>{{ formatBytes(item.sizeBytes) }}</dd></div>
                      <div><dt>创建</dt><dd>{{ formatDateTime(item.createTime) }}</dd></div>
                      <div v-if="item.conversationId !== null && item.conversationId !== undefined">
                        <dt>来自对话</dt><dd>#{{ item.conversationId }}</dd>
                      </div>
                      <div v-if="item.runId !== null && item.runId !== undefined">
                        <dt>运行</dt><dd>#{{ item.runId }}</dd>
                      </div>
                    </dl>
                    <div class="aiws-card-actions">
                      <button
                        type="button"
                        class="aiws-btn is-primary is-small"
                        @click="openDetail(item.id)"
                      >
                        查看与改稿
                      </button>
                      <button
                        type="button"
                        class="aiws-btn is-quiet is-small"
                        :disabled="downloadingId !== null"
                        @click="handleDownload(item)"
                      >
                        {{ downloadingId === item.id ? '下载中…' : '下载' }}
                      </button>
                    </div>
                  </article>
                </div>
              </template>
              <div v-else class="aiws-state">
                <strong>没有匹配的产物</strong>
                <p>换个关键词，或清除搜索查看全部产物。</p>
                <button type="button" class="aiws-btn is-small" @click="search = ''">
                  清除搜索
                </button>
              </div>
            </section>

            <section
              v-else-if="tab === 'files'"
              id="aiws-panel-files"
              class="aiws-panel"
              role="tabpanel"
              aria-label="私有文件"
            >
              <div class="aiws-panel-head">
                <div>
                  <h2>私有文件</h2>
                  <p>仅你自己可见。上传后，AI 可以在你授权的工作区中使用它们。</p>
                </div>
              </div>

              <div class="aiws-upload">
                <div class="aiws-upload-head">
                  <strong>上传到私有工作区</strong>
                  <span>可选填写文件夹，例如 notes 或 projects/reports</span>
                </div>
                <div class="aiws-upload-controls">
                  <input
                    v-model="directory"
                    class="aiws-input"
                    type="text"
                    aria-label="目标文件夹（可选）"
                    placeholder="目标文件夹（可选）"
                    :disabled="uploading"
                  />
                  <button
                    type="button"
                    class="aiws-btn"
                    :disabled="uploading"
                    @click="openFilePicker"
                  >
                    选择文件
                  </button>
                  <button
                    type="button"
                    class="aiws-btn is-primary"
                    :disabled="uploading || pendingFiles.length === 0"
                    @click="uploadSelectedFiles"
                  >
                    {{ uploadButtonLabel }}
                  </button>
                  <input
                    ref="fileInput"
                    class="aiws-visually-hidden"
                    type="file"
                    multiple
                    aria-label="选择要上传的私有文件"
                    @change="onFilesPicked"
                  />
                </div>
                <div v-if="pendingFiles.length" class="aiws-upload-pending">
                  <span :title="pendingSummary">已选择：{{ pendingSummary }}</span>
                  <button
                    type="button"
                    class="aiws-btn is-quiet is-small"
                    :disabled="uploading"
                    @click="clearPendingFiles"
                  >
                    取消选择
                  </button>
                </div>
                <p v-if="uploadProgress" class="aiws-upload-progress" role="status">
                  {{ uploadProgressText }}
                </p>
                <div v-if="uploadNotice" class="aiws-notice" role="status">
                  <span>{{ uploadNotice }}</span>
                </div>
                <div v-if="uploadError" class="aiws-alert" role="alert">
                  <div class="aiws-alert-text">
                    <strong>部分文件上传失败</strong>
                    <p>{{ uploadError }}</p>
                  </div>
                </div>
              </div>

              <div v-if="filesError && files.length" class="aiws-alert" role="alert">
                <div class="aiws-alert-text">
                  <strong>刷新私有文件失败，当前显示上次结果</strong>
                  <p>{{ filesError }}</p>
                </div>
                <button type="button" class="aiws-btn is-small" @click="loadFiles(true)">
                  重试
                </button>
              </div>
              <div v-if="filesLoading && !files.length" class="aiws-state" role="status">
                <span class="aiws-spinner" aria-hidden="true"></span>
                <strong>正在读取私有文件…</strong>
              </div>
              <div v-else-if="filesError && !files.length" class="aiws-state" role="alert">
                <strong>私有文件加载失败</strong>
                <p>{{ filesError }}</p>
                <button type="button" class="aiws-btn is-small" @click="loadFiles(true)">
                  重试
                </button>
              </div>
              <div v-else-if="!files.length" class="aiws-state">
                <strong>还没有私有文件</strong>
                <p>选择上面的文件，上传到你的私有工作区。</p>
              </div>
              <template v-else>
                <p class="aiws-result-count">
                  共 {{ filesMeta?.total ?? files.length }} 个文件；当前显示 {{ files.length }} 个。
                </p>
                <ul class="aiws-file-list">
                  <li v-for="file in files" :key="file.path" class="aiws-file-row">
                    <span class="aiws-file-type">{{ fileFormat(file) }}</span>
                    <div class="aiws-file-main">
                      <p class="aiws-file-name">{{ file.name }}</p>
                      <p class="aiws-file-path">{{ file.path }}</p>
                    </div>
                    <div class="aiws-file-meta">
                      <span>{{ formatBytes(file.bytes) }}</span>
                      <time>{{ formatDateTime(file.updatedAt) }}</time>
                    </div>
                  </li>
                </ul>
                <p v-if="filesMeta?.truncated" class="aiws-note">
                  文件较多，当前只显示前 {{ filesMeta.limit }} 个；其余文件仍保存在私有工作区。
                </p>
              </template>
            </section>

            <section
              v-else
              id="aiws-panel-recent"
              class="aiws-panel"
              role="tabpanel"
              aria-label="最近使用"
            >
              <div class="aiws-panel-head">
                <div>
                  <h2>最近使用</h2>
                  <p>最近更新的私有文件，共展示最多 12 个。</p>
                </div>
              </div>
              <div v-if="!recentFiles.length" class="aiws-state">
                <strong>还没有最近使用记录</strong>
                <p>上传私有文件后，最近更新的文件会出现在这里。</p>
              </div>
              <ul v-else class="aiws-file-list">
                <li v-for="file in recentFiles" :key="file.path" class="aiws-file-row">
                  <span class="aiws-file-type">{{ fileFormat(file) }}</span>
                  <div class="aiws-file-main">
                    <p class="aiws-file-name">{{ file.name }}</p>
                    <p class="aiws-file-path">{{ file.path }}</p>
                  </div>
                  <div class="aiws-file-meta">
                    <span>{{ formatBytes(file.bytes) }}</span>
                    <time>{{ formatDateTime(file.updatedAt) }}</time>
                  </div>
                </li>
              </ul>
              <router-link class="aiws-btn is-small" to="/ai/chat">去 AI 对话 →</router-link>
            </section>
          </template>
        </div>
      </div>
    </div>

    <ArtifactDetailDrawer
      v-model="detailOpen"
      :artifact-id="detailId"
      @changed="handleDetailChanged"
    />
  </section>
</template>
