<script lang="ts" setup>
/**
 * 版本历史 / 回滚抽屉：服务端记录每次手动保存、AI 应用与回滚的快照。
 * 回滚采用乐观锁（expectedVersion），并且是“生成新版本”，不会删除任何历史。
 */
import type { ScreenRevision } from '#/api/screen';

import { computed, ref, watch } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { screenApi } from '#/api/screen';

const props = defineProps<{ screenId: number; version: number }>();
const emit = defineEmits<{
  reload: [];
  restored: [version?: number];
}>();

const visible = ref(false);
const loading = ref(false);
const loadError = ref('');
const items = ref<ScreenRevision[]>([]);
const total = ref(0);
const serverVersion = ref(0);
const restoringVersion = ref<null | number>(null);

const stale = computed(
  () => !loading.value && !loadError.value && serverVersion.value !== props.version,
);
const sourceMeta: Record<string, { label: string; type: 'danger' | 'info' | 'primary' | 'success' | 'warning' }> = {
  manual: { label: '手动保存', type: 'info' },
  ai: { label: 'AI 调整', type: 'success' },
  rollback: { label: '回滚', type: 'warning' },
};

async function loadHistory() {
  loading.value = true;
  loadError.value = '';
  try {
    const res = await screenApi.revisions(props.screenId, 100);
    items.value = res.items || [];
    total.value = Number(res.total) || 0;
    serverVersion.value = Number(res.currentVersion) || 0;
  } catch (error: any) {
    loadError.value =
      error?.response?.data?.message || error?.message || '加载版本历史失败，请稍后重试';
  } finally {
    loading.value = false;
  }
}

async function openHistory() {
  visible.value = true;
  await loadHistory();
}

async function loadLatest() {
  visible.value = false;
  emit('reload');
}

async function restore(rev: ScreenRevision) {
  if (restoringVersion.value !== null || stale.value) return;
  const nextVersion = serverVersion.value + 1;
  try {
    await ElMessageBox.confirm(
      `将用 v${rev.version} 的快照覆盖当前页面，并生成新版本 v${nextVersion}。` +
        '所有历史都会保留，但画布上尚未保存的手工修改会丢失。是否继续？',
      `回滚到 v${rev.version}`,
      { type: 'warning', confirmButtonText: '确认回滚', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  restoringVersion.value = rev.version;
  loadError.value = '';
  try {
    const res = await screenApi.restoreRevision(props.screenId, rev.version, serverVersion.value);
    ElMessage.success(`已回滚到 v${rev.version}，生成新版本 v${res?.version ?? nextVersion}`);
    visible.value = false;
    emit('restored', res?.version);
  } catch (error: any) {
    const code = Number(error?.response?.data?.code ?? error?.code ?? 0);
    loadError.value =
      error?.response?.data?.message || error?.message || '回滚失败，请稍后重试';
    // 409/4009 通常意味着有其他人保存过；重新读取当前版本号，让用户选择是否载入最新版。
    if (code === 4009) await loadHistory();
  } finally {
    restoringVersion.value = null;
  }
}

function sourceOf(source: string) {
  return sourceMeta[source] || { label: source || '版本', type: 'info' as const };
}

function formatTime(value: null | string | undefined): string {
  const text = String(value ?? '').trim();
  return text ? text.replace('T', ' ').replace(/\.\d+.*$/, '').slice(0, 19) : '—';
}

watch(
  () => props.version,
  () => {
    if (visible.value) void loadHistory();
  },
);
</script>

<template>
  <el-button size="small" @click="openHistory">
    版本历史 <span class="ml-1 text-xs text-gray-400">v{{ version }}</span>
  </el-button>

  <el-drawer v-model="visible" title="版本历史" :size="'min(540px, 100vw)'" append-to-body>
    <div class="version-body">
      <p class="version-note">
        每次手动保存、AI 应用和回滚都会生成新的版本快照；回滚不会删除历史。
        当前页面版本：<strong>v{{ version }}</strong>
        <template v-if="total > 0"> · 共 {{ total }} 个版本</template>
      </p>

      <div v-if="stale" class="version-alert" role="alert">
        <span>
          服务端已有更新的版本 v{{ serverVersion }}，当前编辑器仍基于 v{{ version }}。请先载入最新版本，再回滚或编辑。
        </span>
        <el-button link size="small" type="primary" @click="loadLatest">载入最新版本</el-button>
      </div>

      <div v-if="loadError" class="version-alert" role="alert">
        <span>{{ loadError }}</span>
        <el-button link size="small" type="primary" :loading="loading" @click="loadHistory">
          刷新版本
        </el-button>
      </div>

      <div v-if="loading && !items.length" class="version-empty">正在加载版本历史…</div>

      <div v-else-if="!items.length" class="version-empty">
        此页面还没有版本快照（旧数据按 v0 处理）。首次保存时会自动把原内容补建为基线版本 v1，并生成新版本 v2。
      </div>

      <div v-else class="version-list">
        <article
          v-for="rev in items"
          :key="rev.id"
          class="version-item"
          :class="{ 'version-item-current': rev.version === serverVersion }"
        >
          <div class="version-item-head">
            <strong>v{{ rev.version }}</strong>
            <el-tag v-if="rev.version === serverVersion" size="small" type="primary">
              当前版本
            </el-tag>
            <el-tag size="small" :type="sourceOf(rev.source).type">
              {{ sourceOf(rev.source).label }}
            </el-tag>
            <span class="version-time">{{ formatTime(rev.createdAt) }}</span>
          </div>
          <div class="version-name">{{ rev.name || '未命名' }}</div>
          <p class="version-summary">{{ rev.summary || '无摘要' }}</p>
          <div class="version-meta">
            {{ rev.widgetCount }} 个组件 · {{ rev.width }}×{{ rev.height }} ·
            {{ rev.createdByName || '系统 / 历史数据' }}
          </div>
          <div v-if="rev.version !== serverVersion" class="version-actions">
            <el-button
              size="small"
              :loading="restoringVersion === rev.version"
              :disabled="stale || restoringVersion !== null || loading"
              @click="restore(rev)"
            >
              回滚到此版本
            </el-button>
            <span class="version-action-hint">生成新版本 v{{ serverVersion + 1 }}，不删除历史</span>
          </div>
        </article>
        <p v-if="total > items.length" class="version-note">
          仅显示最近 {{ items.length }} 个版本（共 {{ total }} 个）。
        </p>
      </div>
    </div>
  </el-drawer>
</template>

<style scoped>
.version-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.version-note {
  margin: 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--el-text-color-secondary);
}
.version-alert {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 8px 10px;
  border: 1px solid var(--el-color-warning-light-5);
  border-radius: 6px;
  color: var(--el-color-warning-dark-2);
  background: var(--el-color-warning-light-9);
  font-size: 12px;
  line-height: 1.6;
}
.version-empty {
  padding: 24px 12px;
  border: 1px dashed var(--el-border-color);
  border-radius: 8px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  text-align: center;
  line-height: 1.8;
}
.version-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.version-item {
  padding: 10px 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
}
.version-item-current {
  border-color: var(--el-color-primary-light-5);
  background: var(--el-color-primary-light-9);
}
.version-item-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.version-time {
  margin-left: auto;
  font-size: 11px;
  color: var(--el-text-color-secondary);
}
.version-name {
  margin-top: 4px;
  font-size: 13px;
  font-weight: 600;
}
.version-summary {
  margin: 3px 0;
  font-size: 12px;
  line-height: 1.6;
}
.version-meta {
  font-size: 11px;
  color: var(--el-text-color-secondary);
}
.version-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
}
.version-action-hint {
  font-size: 11px;
  color: var(--el-text-color-secondary);
}
</style>
