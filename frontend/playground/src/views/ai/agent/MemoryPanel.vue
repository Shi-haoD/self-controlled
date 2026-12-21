<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { aiApi, type AiMemory, type AiMemoryListParams } from '#/api/ai';

import { asItems, asTotal, errText, fmtTime, toTagArray } from './utils';

defineOptions({ name: 'AiAgentMemoryPanel' });

const pageSize = 20;
const CONTENT_LIMIT = 200;

const loading = ref(false);
const error = ref('');
const rows = ref<AiMemory[]>([]);
const total = ref(0);
const page = ref(1);
const queryInput = ref('');
const appliedQuery = ref('');
const deletingId = ref<number | null>(null);
const expandedIds = ref<Set<number>>(new Set());
let loadSeq = 0;

const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)));

function memoryTitle(memory: AiMemory): string {
  const title = typeof memory.title === 'string' ? memory.title.trim() : '';
  return title || '未命名记忆';
}

function memoryContent(memory: AiMemory): string {
  return typeof memory.content === 'string' ? memory.content : '';
}

function memoryTags(memory: AiMemory): string[] {
  return toTagArray(memory.tags)
    .map((tag) => tag.trim())
    .filter(Boolean);
}

function sourceLabel(source?: null | string): string {
  const raw = typeof source === 'string' ? source.trim() : '';
  if (!raw) return '来源未标注';
  return raw.toLowerCase() === 'agent' ? 'AI 保存' : raw;
}

function isLong(memory: AiMemory): boolean {
  return memoryContent(memory).length > CONTENT_LIMIT;
}

function isExpanded(id: number): boolean {
  return expandedIds.value.has(id);
}

function visibleContent(memory: AiMemory): string {
  const text = memoryContent(memory);
  if (!text) return '（无内容）';
  if (isExpanded(memory.id) || text.length <= CONTENT_LIMIT) return text;
  return text.slice(0, CONTENT_LIMIT).replace(/\s+$/, '') + '…';
}

function contentId(id: number): string {
  return 'aia-memory-content-' + id;
}

function toggleExpanded(id: number) {
  const next = new Set(expandedIds.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  expandedIds.value = next;
}

function buildParams(): AiMemoryListParams {
  const params: AiMemoryListParams = {
    limit: pageSize,
    offset: (page.value - 1) * pageSize,
  };
  if (appliedQuery.value) params.query = appliedQuery.value;
  return params;
}

async function load() {
  const seq = ++loadSeq;
  loading.value = true;
  error.value = '';
  try {
    let res = await aiApi.listMemories(buildParams());
    if (seq !== loadSeq) return;
    rows.value = asItems(res);
    total.value = asTotal(res, rows.value.length);
    // 删除后当前页可能越界，自动回退到最后一个有效页。
    if (!rows.value.length && total.value > 0 && page.value > 1) {
      page.value = Math.max(1, Math.ceil(total.value / pageSize));
      res = await aiApi.listMemories(buildParams());
      if (seq !== loadSeq) return;
      rows.value = asItems(res);
      total.value = asTotal(res, rows.value.length);
    }
  } catch (e: unknown) {
    if (seq !== loadSeq) return;
    rows.value = [];
    total.value = 0;
    error.value = errText(e, '加载长期记忆失败');
  } finally {
    if (seq === loadSeq) loading.value = false;
  }
}

function search() {
  appliedQuery.value = queryInput.value.trim();
  page.value = 1;
  void load();
}

function clearSearch() {
  queryInput.value = '';
  appliedQuery.value = '';
  page.value = 1;
  void load();
}

function onPageChange(next: number) {
  if (next === page.value) return;
  page.value = next;
  void load();
}

async function removeMemory(memory: AiMemory) {
  if (deletingId.value !== null) return;
  const title = memoryTitle(memory);
  try {
    await ElMessageBox.confirm(
      '确定删除记忆「' + title + '」？删除后不可恢复。',
      '删除记忆',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  deletingId.value = memory.id;
  try {
    await aiApi.deleteMemory(memory.id);
    ElMessage.success('记忆已删除');
    const next = new Set(expandedIds.value);
    next.delete(memory.id);
    expandedIds.value = next;
    if (rows.value.length <= 1 && page.value > 1) page.value -= 1;
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '删除记忆失败'));
  } finally {
    deletingId.value = null;
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="aia-panel" aria-label="我的长期记忆">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">我的长期记忆</h2>
        <p class="aia-panel-sub">
          AI 在获得你批准后保存的偏好 / 事实，仅当前账号可见。你可以搜索、查看完整内容并删除；删除不可恢复。
        </p>
      </div>
      <div class="aia-panel-actions">
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <form
      class="aia-filters aia-memory-filters"
      role="search"
      aria-label="搜索长期记忆"
      @submit.prevent="search"
    >
      <div class="aia-filter aia-memory-search">
        <label class="aia-filter-label" for="aia-memory-query">搜索记忆</label>
        <el-input
          id="aia-memory-query"
          v-model="queryInput"
          size="small"
          clearable
          aria-label="搜索我的长期记忆"
          placeholder="输入关键词搜索我的记忆"
          @clear="clearSearch"
        />
        <el-button type="primary" size="small" native-type="submit">搜索</el-button>
        <el-button
          size="small"
          :disabled="!queryInput.trim() && !appliedQuery"
          @click="clearSearch"
        >
          清除
        </el-button>
      </div>
      <span class="aia-muted aia-small aia-memory-count" aria-live="polite">
        <template v-if="appliedQuery">搜索「{{ appliedQuery }}」：</template>
        共 {{ total }} 条 · 当前显示 {{ rows.length }} 条
      </span>
    </form>

    <template v-if="loading">
      <div class="aia-memory-loading" role="status" aria-live="polite" aria-busy="true">
        <div class="aia-memory-skeleton" aria-hidden="true">
          <el-skeleton animated :rows="3" />
        </div>
        <div class="aia-memory-skeleton" aria-hidden="true">
          <el-skeleton animated :rows="3" />
        </div>
        <span class="aia-small aia-muted">正在加载长期记忆…</span>
      </div>
    </template>

    <template v-else-if="error">
      <div class="aia-error" role="alert">
        <span>{{ error }}</span>
        <el-button size="small" @click="load">重试</el-button>
      </div>
    </template>

    <template v-else-if="!rows.length">
      <div class="aia-empty">
        <div class="aia-empty-title">
          {{ appliedQuery ? '没有找到匹配的记忆' : '还没有长期记忆' }}
        </div>
        <div class="aia-small">
          {{
            appliedQuery
              ? '换一个关键词试试，或清除搜索查看全部记忆。'
              : '当你在 AI 对话中批准保存偏好或事实后，它们会显示在这里。'
          }}
        </div>
        <el-button v-if="appliedQuery" size="small" @click="clearSearch">清除搜索</el-button>
      </div>
    </template>

    <template v-else>
      <ul class="aia-memory-list" aria-label="长期记忆列表">
        <li v-for="memory in rows" :key="memory.id" class="aia-memory-card">
          <div class="aia-memory-head">
            <h3 class="aia-memory-title">{{ memoryTitle(memory) }}</h3>
            <el-button
              class="aia-memory-delete"
              size="small"
              type="danger"
              plain
              :loading="deletingId === memory.id"
              :disabled="deletingId !== null && deletingId !== memory.id"
              :aria-label="'删除记忆：' + memoryTitle(memory)"
              @click="removeMemory(memory)"
            >
              删除
            </el-button>
          </div>

          <div class="aia-memory-meta">
            <el-tag size="small" type="info" effect="plain">
              {{ sourceLabel(memory.source) }}
            </el-tag>
            <span class="aia-small aia-muted">
              更新于 {{ fmtTime(memory.updateTime || memory.createTime) }}
            </span>
          </div>

          <p :id="contentId(memory.id)" class="aia-memory-content">
            {{ visibleContent(memory) }}
          </p>

          <el-button
            v-if="isLong(memory)"
            class="aia-memory-toggle"
            link
            type="primary"
            size="small"
            :aria-expanded="isExpanded(memory.id) ? 'true' : 'false'"
            :aria-controls="contentId(memory.id)"
            :aria-label="(isExpanded(memory.id) ? '收起' : '展开') + '记忆：' + memoryTitle(memory)"
            @click="toggleExpanded(memory.id)"
          >
            {{ isExpanded(memory.id) ? '收起' : '展开' }}
          </el-button>

          <div
            v-if="memoryTags(memory).length"
            class="aia-tag-list aia-memory-tags"
            aria-label="记忆标签"
          >
            <el-tag
              v-for="(tag, index) in memoryTags(memory)"
              :key="tag + '-' + index"
              size="small"
              type="info"
              effect="plain"
            >
              {{ tag }}
            </el-tag>
          </div>
        </li>
      </ul>

      <div class="aia-pager">
        <span class="aia-muted aia-small">第 {{ page }} / {{ pageCount }} 页</span>
        <el-pagination
          :current-page="page"
          :page-size="pageSize"
          :total="total"
          layout="prev, pager, next"
          small
          background
          @current-change="onPageChange"
        />
      </div>
    </template>
  </section>
</template>

<style scoped>
.aia-memory-filters {
  justify-content: space-between;
}

.aia-memory-search {
  flex: 1 1 380px;
  flex-wrap: wrap;
}

.aia-memory-search :deep(.el-input) {
  flex: 1 1 200px;
  width: auto;
  max-width: 360px;
  min-width: 0;
}

.aia-memory-count {
  margin-left: auto;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.aia-memory-loading {
  display: flex;
  flex-direction: column;
  gap: 10px;
  align-items: center;
}

.aia-memory-skeleton {
  box-sizing: border-box;
  width: 100%;
  padding: 12px 14px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 10px;
}

.aia-memory-list {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 420px), 1fr));
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.aia-memory-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 12px 14px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 10px;
  background: var(--el-bg-color, #ffffff);
}

.aia-memory-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 6px 10px;
}

.aia-memory-title {
  flex: 1 1 160px;
  min-width: 0;
  margin: 0;
  color: var(--el-text-color-primary, #303133);
  font-size: 14px;
  font-weight: 600;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.aia-memory-delete {
  flex: 0 0 auto;
}

.aia-memory-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  align-items: center;
}

.aia-memory-content {
  margin: 0;
  color: var(--el-text-color-primary, #303133);
  font-size: 13px;
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.aia-memory-toggle {
  align-self: flex-start;
  height: auto;
  padding: 0;
}

.aia-memory-tags {
  margin-top: 2px;
}

@media (max-width: 760px) {
  .aia-memory-search :deep(.el-input) {
    flex-basis: 100%;
    width: 100%;
    max-width: none;
  }

  .aia-memory-count {
    flex: 1 1 100%;
    margin-left: 0;
  }

  .aia-memory-card {
    padding: 12px;
  }
}
</style>
