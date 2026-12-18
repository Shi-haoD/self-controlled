<script lang="ts" setup>
import { onMounted, ref } from 'vue';

import { ElMessage } from 'element-plus';

import { aiApi, type AiArtifact } from '#/api/ai';

import {
  asItems,
  asTotal,
  downloadErrorText,
  errText,
  fmtBytes,
  fmtTime,
  triggerBlobDownload,
} from './utils';

defineOptions({ name: 'AiAgentArtifactsPanel' });

const loading = ref(false);
const error = ref('');
const rows = ref<AiArtifact[]>([]);
const total = ref(0);
const page = ref(1);
const pageSize = ref(20);
const scopeAll = ref(false);
const downloadingId = ref<number | null>(null);
let loadSeq = 0;

async function load() {
  const seq = ++loadSeq;
  loading.value = true;
  error.value = '';
  try {
    const res = await aiApi.listArtifacts({
      scope: scopeAll.value ? 'all' : 'mine',
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    });
    if (seq !== loadSeq) return;
    rows.value = asItems(res);
    total.value = asTotal(res, rows.value.length);
  } catch (e: unknown) {
    if (seq !== loadSeq) return;
    rows.value = [];
    total.value = 0;
    error.value = errText(e, '加载文档列表失败');
  } finally {
    if (seq === loadSeq) loading.value = false;
  }
}

function search() {
  page.value = 1;
  void load();
}

function onPageChange(next: number) {
  page.value = next;
  void load();
}

function onPageSizeChange(size: number) {
  pageSize.value = size;
  page.value = 1;
  void load();
}

async function download(row: AiArtifact) {
  if (downloadingId.value !== null) return;
  downloadingId.value = row.id;
  try {
    const blob = await aiApi.downloadArtifact(row.id);
    if (!(blob instanceof Blob)) throw new Error('服务端未返回文档文件');
    if (blob.type && blob.type.toLowerCase().includes('application/json')) {
      try {
        const text = await blob.text();
        const parsed = JSON.parse(text);
        if (parsed?.code !== undefined && parsed.code !== 0) {
          throw new Error(parsed.message || parsed.detail || '下载失败');
        }
      } catch (inner: unknown) {
        if (inner instanceof Error && inner.message && !inner.message.includes('Unexpected token')) throw inner;
      }
    }
    triggerBlobDownload(blob, row.filename || 'document-' + row.id + '.' + (row.format || 'bin'));
    ElMessage.success('已开始下载' + (row.filename ? ' ' + row.filename : ''));
  } catch (e: unknown) {
    ElMessage.error(await downloadErrorText(e, '文档下载失败，请稍后重试'));
  } finally {
    downloadingId.value = null;
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="aia-panel" aria-label="文档">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">文档</h2>
        <p class="aia-panel-sub">
          由 AI 使用 generate_document 生成并归你所有的文件。下载通过登录凭证获取，链接不会公开暴露。
        </p>
      </div>
      <div class="aia-panel-actions">
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div class="aia-filters">
      <el-checkbox v-model="scopeAll" size="small" @change="search">
        包含全部用户（管理员）
      </el-checkbox>
      <span class="aia-muted aia-small">共 {{ total }} 份文档</span>
    </div>

    <div v-if="error" class="aia-error" role="alert">
      <span>{{ error }}</span>
      <el-button size="small" @click="load">重试</el-button>
    </div>

    <div class="aia-table-wrap">
      <el-table v-loading="loading" :data="rows" size="small" row-key="id" style="width: 100%">
        <el-table-column label="文档" min-width="260">
          <template #default="{ row }">
            <div class="aia-cell-title">{{ row.title || row.filename || '未命名文档' }}</div>
            <div class="aia-cell-sub aia-mono">{{ row.filename || '—' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="格式" width="86">
          <template #default="{ row }">
            <el-tag v-if="row.format" size="small" type="info" effect="plain">
              {{ String(row.format).toUpperCase() }}
            </el-tag>
            <span v-else class="aia-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="大小" width="96">
          <template #default="{ row }">{{ fmtBytes(row.sizeBytes) }}</template>
        </el-table-column>
        <el-table-column label="生成时间" width="160">
          <template #default="{ row }">{{ fmtTime(row.createTime) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="96" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              size="small"
              :loading="downloadingId === row.id"
              :disabled="downloadingId !== null && downloadingId !== row.id"
              @click="download(row)"
            >
              下载
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div v-if="!loading" class="aia-empty">
            <div class="aia-empty-title">暂无文档</div>
            <div class="aia-small">在 AI 助手中让它生成文档（如“帮我生成一份本周工作总结的 Word 文档”）后，会显示在这里。</div>
          </div>
        </template>
      </el-table>
    </div>

    <div class="aia-pager">
      <span class="aia-muted aia-small">第 {{ page }} 页 / 共 {{ total }} 条</span>
      <el-pagination
        :current-page="page"
        :page-size="pageSize"
        :page-sizes="[10, 20, 50]"
        :total="total"
        layout="sizes, prev, pager, next"
        small
        background
        @current-change="onPageChange"
        @size-change="onPageSizeChange"
      />
    </div>
  </section>
</template>
