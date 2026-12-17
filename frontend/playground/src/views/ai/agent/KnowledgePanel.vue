<script lang="ts" setup>
import { onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import {
  aiPlatformApi,
  type AiKnowledge,
  type AiKnowledgePayload,
} from '#/api/ai/platform';

import {
  asItems,
  asTotal,
  boolOf,
  errText,
  fmtTime,
  toTagArray,
  visibilityLabel,
} from './utils';

defineOptions({ name: 'AiAgentKnowledgePanel' });

const loading = ref(false);
const error = ref('');
const rows = ref<AiKnowledge[]>([]);
const total = ref(0);
const page = ref(1);
const pageSize = 20;
const q = ref('');
const deletingId = ref<number | null>(null);

function parseTags(text: string): string[] {
  const seen = new Set<string>();
  for (const part of text.split(/[,，;；\n]/)) {
    const v = part.trim();
    if (v) seen.add(v);
  }
  return Array.from(seen);
}

async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    const params: { limit: number; offset: number; q?: string } = {
      limit: pageSize,
      offset: (page.value - 1) * pageSize,
    };
    if (q.value.trim()) params.q = q.value.trim();
    let res = await aiPlatformApi.listKnowledge(params);
    rows.value = asItems(res);
    total.value = asTotal(res, rows.value.length);
    if (rows.value.length === 0 && total.value > 0 && page.value > 1) {
      page.value = Math.max(1, Math.ceil(total.value / pageSize));
      // load() 有 loading guard，不能递归调用；直接按修正后的页码重新取数。
      params.offset = (page.value - 1) * pageSize;
      res = await aiPlatformApi.listKnowledge(params);
      rows.value = asItems(res);
      total.value = asTotal(res, rows.value.length);
    }
  } catch (e: unknown) {
    error.value = errText(e, '加载知识库失败');
    rows.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

function search() {
  page.value = 1;
  void load();
}

function onPageChange(value: number) {
  page.value = value;
  void load();
}

function rowPreview(row: AiKnowledge): string {
  const value = (row.preview ?? row.content ?? '') as unknown;
  return typeof value === 'string' ? value : '';
}

function rowVisibility(row: AiKnowledge): string {
  return visibilityLabel(row.visibility || 'private');
}

// ---- 详情 ----
const detailOpen = ref(false);
const detailLoading = ref(false);
const detailError = ref('');
const detail = ref<AiKnowledge | null>(null);
const detailId = ref<number | null>(null);

async function fetchDetail() {
  if (detailId.value === null) return;
  detailLoading.value = true;
  detailError.value = '';
  try {
    detail.value = await aiPlatformApi.getKnowledge(detailId.value);
  } catch (e: unknown) {
    detail.value = null;
    detailError.value = errText(e, '加载知识详情失败');
  } finally {
    detailLoading.value = false;
  }
}

function openDetail(row: AiKnowledge) {
  detailId.value = row.id;
  detail.value = null;
  detailError.value = '';
  detailOpen.value = true;
  void fetchDetail();
}

// ---- 新建 / 编辑 ----
const dialogOpen = ref(false);
const editingId = ref<number | null>(null);
const saving = ref(false);
const editingLoading = ref(false);
const editingError = ref('');
const form = reactive({
  title: '',
  content: '',
  source: '',
  tagsText: '',
  visibility: 'private',
  roleId: null as number | null,
  enabled: true,
});

const VISIBILITY_OPTIONS = [
  { value: 'private', label: '私有（仅自己可见）' },
  { value: 'team', label: '团队（同一团队成员可见）' },
  { value: 'role', label: '角色（指定角色可见）' },
];

function resetForm() {
  form.title = '';
  form.content = '';
  form.source = '';
  form.tagsText = '';
  form.visibility = 'private';
  form.roleId = null;
  form.enabled = true;
}

function fillForm(doc: AiKnowledge) {
  form.title = doc.title || '';
  form.content = doc.content || '';
  form.source = doc.source || '';
  form.tagsText = toTagArray(doc.tags as unknown).join(', ');
  form.visibility = doc.visibility || 'private';
  form.roleId = typeof doc.roleId === 'number' ? doc.roleId : null;
  form.enabled = boolOf(doc.enabled);
}

function openCreate() {
  editingId.value = null;
  resetForm();
  dialogOpen.value = true;
}

async function openEdit(row: AiKnowledge) {
  editingId.value = row.id;
  resetForm();
  editingError.value = '';
  dialogOpen.value = true;
  editingLoading.value = true;
  try {
    const doc = await aiPlatformApi.getKnowledge(row.id);
    fillForm(doc);
  } catch (e: unknown) {
    editingError.value = errText(e, '加载知识详情失败，无法编辑');
  } finally {
    editingLoading.value = false;
  }
}

async function saveDoc() {
  if (saving.value) return;
  const title = form.title.trim();
  const content = form.content.trim();
  if (!title) {
    ElMessage.warning('请填写知识标题');
    return;
  }
  if (!content) {
    ElMessage.warning('请填写知识内容');
    return;
  }
  if (form.visibility === 'role' && !form.roleId) {
    ElMessage.warning('可见性为角色时必须填写角色 ID');
    return;
  }
  const payload: AiKnowledgePayload = {
    title,
    content,
    source: form.source.trim(),
    tags: parseTags(form.tagsText),
    visibility: form.visibility,
    roleId: form.visibility === 'role' ? form.roleId : null,
    enabled: form.enabled,
  };
  saving.value = true;
  try {
    if (editingId.value === null) {
      await aiPlatformApi.createKnowledge(payload);
      ElMessage.success('知识已创建');
    } else {
      await aiPlatformApi.updateKnowledge(editingId.value, payload);
      ElMessage.success('知识已更新');
    }
    dialogOpen.value = false;
    if (detail.value?.id === editingId.value) await fetchDetail();
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '保存知识失败'));
  } finally {
    saving.value = false;
  }
}

async function removeDoc(row: AiKnowledge) {
  if (deletingId.value !== null) return;
  try {
    await ElMessageBox.confirm(
      '确定删除知识「' + (row.title || row.id) + '」？删除后不可恢复。',
      '删除知识',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  deletingId.value = row.id;
  try {
    await aiPlatformApi.deleteKnowledge(row.id);
    ElMessage.success('知识已删除');
    if (detailId.value === row.id) detailOpen.value = false;
    if (rows.value.length === 1 && page.value > 1) page.value -= 1;
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '删除知识失败'));
  } finally {
    deletingId.value = null;
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="aia-panel" aria-label="知识库">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">知识库</h2>
        <p class="aia-panel-sub">
          AI 通过 search_knowledge / get_knowledge_doc 工具检索这些知识，并在回答中附带引用来源。
        </p>
      </div>
      <div class="aia-panel-actions">
        <el-button type="primary" size="small" @click="openCreate">新建知识</el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div class="aia-filters">
      <el-input
        v-model="q"
        size="small"
        clearable
        placeholder="搜索标题 / 内容 / 标签"
        style="width: 280px"
        @keyup.enter="search"
        @clear="search"
      />
      <el-button type="primary" size="small" @click="search">搜索</el-button>
      <span class="aia-muted aia-small">共 {{ total }} 条知识</span>
    </div>

    <div v-if="error" class="aia-error" role="alert">
      <span>{{ error }}</span>
      <el-button size="small" @click="load">重试</el-button>
    </div>

    <div class="aia-table-wrap">
      <el-table
        v-loading="loading"
        :data="rows"
        size="small"
        row-key="id"
        style="width: 100%"
        class="aia-clickable-row"
      >
        <el-table-column label="知识" min-width="300">
          <template #default="{ row }">
            <div class="aia-cell-title" @click="openDetail(row)">{{ row.title || '未命名知识' }}</div>
            <div class="aia-cell-sub aia-clamp">{{ rowPreview(row) || '（无预览）' }}</div>
            <div v-if="toTagArray(row.tags).length" class="aia-tag-list" style="margin-top: 4px">
              <el-tag v-for="tag in toTagArray(row.tags)" :key="tag" size="small" type="info" effect="plain">
                {{ tag }}
              </el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="来源" min-width="120">
          <template #default="{ row }">
            <span v-if="row.source">{{ row.source }}</span>
            <span v-else class="aia-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="可见性" width="120">
          <template #default="{ row }">
            <el-tag size="small" type="info" effect="plain">{{ rowVisibility(row) }}</el-tag>
            <span v-if="row.visibility === 'role' && row.roleId" class="aia-cell-sub">
              角色 #{{ row.roleId }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="boolOf(row.enabled) ? 'success' : 'info'">
              {{ boolOf(row.enabled) ? '启用' : '禁用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="150">
          <template #default="{ row }">{{ fmtTime(row.updateTime || row.createTime) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="190" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click.stop="openDetail(row)">查看</el-button>
            <el-button link type="primary" size="small" @click.stop="openEdit(row)">编辑</el-button>
            <el-button
              link
              type="danger"
              size="small"
              :loading="deletingId === row.id"
              @click.stop="removeDoc(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div v-if="!loading" class="aia-empty">
            <div class="aia-empty-title">{{ q ? '没有匹配的知识' : '暂无知识' }}</div>
            <div class="aia-small">
              {{ q ? '尝试更换关键词，或清空搜索后重试。' : '点击「新建知识」添加一条可被 AI 检索的知识。' }}
            </div>
          </div>
        </template>
      </el-table>
    </div>

    <div class="aia-pager">
      <span class="aia-muted aia-small">共 {{ total }} 条</span>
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

    <el-drawer
      modal-class="aia-drawer-overlay"
      v-model="detailOpen"
      :title="'知识详情 #' + (detailId ?? '')"
      size="min(760px, 96vw)"
      destroy-on-close
    >
      <div class="aia-run-detail">
        <div v-if="detailLoading" class="aia-empty">
          <span class="aia-small">正在加载知识详情…</span>
        </div>
        <div v-else-if="detailError" class="aia-error" role="alert">
          <span>{{ detailError }}</span>
          <el-button size="small" @click="fetchDetail">重试</el-button>
        </div>
        <template v-else-if="detail">
          <h3 style="margin: 0">{{ detail.title }}</h3>
          <div class="aia-tag-list">
            <el-tag size="small" type="info" effect="plain">{{ rowVisibility(detail) }}</el-tag>
            <el-tag size="small" :type="boolOf(detail.enabled) ? 'success' : 'info'">
              {{ boolOf(detail.enabled) ? '启用' : '禁用' }}
            </el-tag>
            <el-tag v-for="tag in toTagArray(detail.tags)" :key="tag" size="small" type="info" effect="plain">
              {{ tag }}
            </el-tag>
          </div>
          <div class="aia-kv-grid">
            <div class="aia-kv">
              <div class="aia-kv-label">来源</div>
              <div class="aia-kv-value">{{ detail.source || '—' }}</div>
            </div>
            <div class="aia-kv">
              <div class="aia-kv-label">更新时间</div>
              <div class="aia-kv-value">{{ fmtTime(detail.updateTime || detail.createTime) }}</div>
            </div>
            <div class="aia-kv">
              <div class="aia-kv-label">角色 ID</div>
              <div class="aia-kv-value">{{ detail.roleId ?? '—' }}</div>
            </div>
          </div>
          <section>
            <div class="aia-section-title">内容</div>
            <pre class="aia-pre is-plain">{{ detail.content || '（无内容）' }}</pre>
          </section>
        </template>
      </div>
    </el-drawer>

    <el-dialog
      modal-class="aia-dialog-overlay"
      v-model="dialogOpen"
      :title="editingId === null ? '新建知识' : '编辑知识 ' + editingId"
      width="min(760px, 96vw)"
      destroy-on-close
    >
      <div v-if="editingError" class="aia-error" role="alert">
        <span>{{ editingError }}</span>
      </div>
      <div v-else-if="editingLoading" class="aia-empty">
        <span class="aia-small">正在加载知识详情…</span>
      </div>
      <el-form v-else label-position="top" @submit.prevent>
        <el-form-item label="标题" required>
          <el-input v-model="form.title" maxlength="200" placeholder="例如：值班交接 SOP" />
        </el-form-item>
        <el-form-item label="内容" required>
          <el-input
            v-model="form.content"
            type="textarea"
            :autosize="{ minRows: 7, maxRows: 18 }"
            placeholder="AI 检索与引用时使用的正文"
          />
        </el-form-item>
        <div class="aia-form-grid">
          <el-form-item label="来源（可选）">
            <el-input v-model="form.source" placeholder="文档路径或链接" />
          </el-form-item>
          <el-form-item label="标签（可选）">
            <el-input v-model="form.tagsText" placeholder="用逗号分隔，例如 运维, 值班" />
          </el-form-item>
        </div>
        <div class="aia-form-grid">
          <el-form-item label="可见性">
            <el-select v-model="form.visibility" popper-class="aia-popper" style="width: 100%">
              <el-option v-for="v in VISIBILITY_OPTIONS" :key="v.value" :label="v.label" :value="v.value" />
            </el-select>
          </el-form-item>
          <el-form-item v-if="form.visibility === 'role'" label="角色 ID" required>
            <el-input-number v-model="form.roleId" :min="1" :controls="false" style="width: 100%" />
          </el-form-item>
          <el-form-item v-else label="启用">
            <el-switch v-model="form.enabled" active-text="启用" inactive-text="禁用" />
          </el-form-item>
        </div>
        <el-form-item v-if="form.visibility === 'role'" label="启用">
          <el-switch v-model="form.enabled" active-text="启用" inactive-text="禁用" />
        </el-form-item>
        <div class="aia-form-tip">
          私有仅自己可见；团队对同团队成员可见；角色需填写角色 ID。禁用后不会被 AI 检索。
        </div>
      </el-form>
      <template #footer>
        <div class="aia-dialog-footer">
          <el-button :disabled="saving" @click="dialogOpen = false">取消</el-button>
          <el-button
            type="primary"
            :loading="saving"
            :disabled="editingLoading || !!editingError"
            @click="saveDoc"
          >
            保存
          </el-button>
        </div>
      </template>
    </el-dialog>
  </section>
</template>
