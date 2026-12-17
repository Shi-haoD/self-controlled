<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { aiPlatformApi, type AiApproval, type AiApprovalQuery } from '#/api/ai/platform';

import {
  approvalStatusMeta,
  asItems,
  asTotal,
  errText,
  fmtTime,
  prettyValue,
  type TagType,
} from './utils';

defineOptions({ name: 'AiAgentApprovalsPanel' });

const STATUS_VALUES = [
  'pending',
  'approved',
  'rejected',
  'expired',
  'cancelled',
  'executing',
  'executed',
  'failed',
  'rolled_back',
];

const loading = ref(false);
const error = ref('');
const rows = ref<AiApproval[]>([]);
const total = ref(0);
const page = ref(1);
const pageSize = ref(20);
const filterStatus = ref('');
const scopeAll = ref(false);

async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    const params: AiApprovalQuery = {
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    };
    if (filterStatus.value) params.status = filterStatus.value;
    if (scopeAll.value) params.scope = 'all';
    let res = await aiPlatformApi.listApprovals(params);
    rows.value = asItems(res);
    total.value = asTotal(res, rows.value.length);
    if (rows.value.length === 0 && total.value > 0 && page.value > 1) {
      page.value = Math.max(1, Math.ceil(total.value / pageSize.value));
      params.offset = (page.value - 1) * pageSize.value;
      res = await aiPlatformApi.listApprovals(params);
      rows.value = asItems(res);
      total.value = asTotal(res, rows.value.length);
    }
  } catch (e: unknown) {
    error.value = errText(e, '加载审批列表失败');
    rows.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

function onFilterChange() {
  page.value = 1;
  void load();
}

function onPageChange(value: number) {
  page.value = value;
  void load();
}

function onPageSizeChange(value: number) {
  pageSize.value = value;
  page.value = 1;
  void load();
}

function riskLabel(level?: string | null): string {
  const v = String(level || '').toLowerCase();
  if (v === 'low') return '低风险';
  if (v === 'medium') return '中风险';
  if (v === 'high') return '高风险';
  return level || '—';
}

function riskType(level?: string | null): TagType {
  const v = String(level || '').toLowerCase();
  if (v === 'low') return 'success';
  if (v === 'medium') return 'warning';
  if (v === 'high') return 'danger';
  return 'info';
}

function statusOf(row: AiApproval): string {
  return String(row.status || '');
}

// ---- 详情 ----
const detailOpen = ref(false);
const detail = ref<AiApproval | null>(null);

function openDetail(row: AiApproval) {
  detail.value = row;
  detailOpen.value = true;
}

// ---- 审批决定 / 回滚 ----
const decidingId = ref<number | null>(null);
const rollingId = ref<number | null>(null);
const isBusy = computed(() => decidingId.value !== null || rollingId.value !== null);

function applyUpdated(id: number, updated?: AiApproval) {
  if (detailOpen.value && detail.value && detail.value.id === id && updated) {
    detail.value = updated;
  }
}

async function approveRow(row: AiApproval) {
  if (isBusy.value) return;
  try {
    await ElMessageBox.confirm(
      '批准后系统将执行该写操作：' + (row.title || row.toolName || '审批 #' + row.id) + '。是否继续？',
      '批准审批',
      { type: 'warning', confirmButtonText: '批准', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  if (isBusy.value) return;
  decidingId.value = row.id;
  try {
    const updated = await aiPlatformApi.decideApproval(row.id, { decision: 'approved' });
    ElMessage.success('已批准该审批');
    applyUpdated(row.id, updated);
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '批准审批失败'));
  } finally {
    decidingId.value = null;
  }
}

async function rejectRow(row: AiApproval) {
  if (isBusy.value) return;
  let reason = '';
  try {
    const result = await ElMessageBox.prompt('请填写拒绝原因（可选，将记录到审批记录中）', '拒绝审批', {
      confirmButtonText: '拒绝',
      cancelButtonText: '取消',
      inputPlaceholder: '拒绝原因（可选）',
      inputType: 'textarea',
    });
    reason = typeof result.value === 'string' ? result.value.trim() : '';
  } catch {
    return;
  }
  if (isBusy.value) return;
  decidingId.value = row.id;
  try {
    const updated = await aiPlatformApi.decideApproval(row.id, {
      decision: 'rejected',
      ...(reason ? { reason } : {}),
    });
    ElMessage.success('已拒绝该审批');
    applyUpdated(row.id, updated);
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '拒绝审批失败'));
  } finally {
    decidingId.value = null;
  }
}

async function rollbackRow(row: AiApproval) {
  if (isBusy.value) return;
  try {
    await ElMessageBox.confirm(
      '将调用回滚接口尝试撤销此前已执行的「' + (row.title || row.toolName || '审批 #' + row.id) + '」。若补偿失败或无法自动撤销，请根据结果人工处理。是否继续？',
      '回滚已执行操作',
      { type: 'warning', confirmButtonText: '回滚', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  if (isBusy.value) return;
  rollingId.value = row.id;
  try {
    const updated = await aiPlatformApi.rollbackApproval(row.id);
    ElMessage.success('已提交回滚，请查看审批状态确认结果');
    applyUpdated(row.id, updated);
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '回滚审批失败'));
  } finally {
    rollingId.value = null;
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="aia-panel" aria-label="审批">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">审批</h2>
        <p class="aia-panel-sub">
          查看 AI 运行中的写操作审批。待审批可在此批准或拒绝；已执行的写操作可尝试回滚撤销。
        </p>
      </div>
      <div class="aia-panel-actions">
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div class="aia-filters">
      <div class="aia-filter">
        <span class="aia-filter-label">状态</span>
        <el-select
          v-model="filterStatus"
          size="small"
          style="width: 150px"
          popper-class="aia-popper"
          @change="onFilterChange"
        >
          <el-option label="全部状态" value="" />
          <el-option
            v-for="s in STATUS_VALUES"
            :key="s"
            :label="approvalStatusMeta(s).label"
            :value="s"
          />
        </el-select>
      </div>
      <el-checkbox v-model="scopeAll" size="small" @change="onFilterChange">全部用户（管理员）</el-checkbox>
      <span class="aia-muted aia-small">共 {{ total }} 条审批</span>
    </div>

    <div v-if="error" class="aia-error" role="alert">
      <span>{{ error }}</span>
      <el-button size="small" @click="load">重试</el-button>
    </div>

    <div class="aia-table-wrap">
      <el-table v-loading="loading" :data="rows" size="small" row-key="id" style="width: 100%">
        <el-table-column label="审批" min-width="220">
          <template #default="{ row }">
            <div class="aia-cell-title">
              {{ row.title || row.toolName || '审批 #' + row.id }}
              <span class="aia-small aia-muted">#{{ row.id }}</span>
            </div>
            <div class="aia-cell-sub">
              <span class="aia-mono">{{ row.toolName || '—' }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="摘要" min-width="220">
          <template #default="{ row }">
            <div class="aia-clamp">{{ row.summary || '—' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="风险" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="riskType(row.riskLevel)" effect="plain">
              {{ riskLabel(row.riskLevel) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="140">
          <template #default="{ row }">
            <el-tag size="small" :type="approvalStatusMeta(row.status).type">
              {{ approvalStatusMeta(row.status).label }}
            </el-tag>
            <div class="aia-cell-sub">{{ fmtTime(row.updateTime || row.createTime) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="到期时间" width="150">
          <template #default="{ row }">{{ fmtTime(row.expiresAt) }}</template>
        </el-table-column>
        <el-table-column label="创建时间" width="150">
          <template #default="{ row }">{{ fmtTime(row.createTime) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <template v-if="statusOf(row) === 'pending'">
              <el-button
                link
                type="success"
                size="small"
                :disabled="isBusy"
                :loading="decidingId === row.id"
                @click="approveRow(row)"
              >
                批准
              </el-button>
              <el-button
                link
                type="danger"
                size="small"
                :disabled="isBusy"
                :loading="decidingId === row.id"
                @click="rejectRow(row)"
              >
                拒绝
              </el-button>
            </template>
            <el-button
              v-if="statusOf(row) === 'executed'"
              link
              type="warning"
              size="small"
              :disabled="isBusy"
              :loading="rollingId === row.id"
              @click="rollbackRow(row)"
            >
              回滚
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div v-if="!loading" class="aia-empty">
            <div class="aia-empty-title">暂无审批记录</div>
            <div class="aia-small">当 AI 尝试执行需要确认的写操作时，会在这里出现审批记录。</div>
          </div>
        </template>
      </el-table>
    </div>

    <div class="aia-pager">
      <span class="aia-muted aia-small">共 {{ total }} 条</span>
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

    <el-drawer
      modal-class="aia-drawer-overlay"
      v-model="detailOpen"
      :title="'审批详情 #' + (detail?.id ?? '')"
      size="min(640px, 96vw)"
      destroy-on-close
    >
      <div v-if="detail" class="aia-inline-list" style="gap: 12px">
        <el-tag size="small" :type="approvalStatusMeta(detail.status).type">
          {{ approvalStatusMeta(detail.status).label }}
        </el-tag>
        <el-tag size="small" :type="riskType(detail.riskLevel)" effect="plain">
          {{ riskLabel(detail.riskLevel) }}
        </el-tag>
        <span class="aia-small aia-muted">审批 #{{ detail.id }}</span>
      </div>

      <template v-if="detail">
        <div class="aia-kv-grid" style="margin-top: 12px">
          <div class="aia-kv">
            <div class="aia-kv-label">工具</div>
            <div class="aia-kv-value aia-mono">{{ detail.toolName || '—' }}</div>
          </div>
          <div class="aia-kv">
            <div class="aia-kv-label">标题</div>
            <div class="aia-kv-value">{{ detail.title || '—' }}</div>
          </div>
          <div class="aia-kv">
            <div class="aia-kv-label">会话</div>
            <div class="aia-kv-value">{{ detail.conversationId ?? '—' }}</div>
          </div>
          <div class="aia-kv">
            <div class="aia-kv-label">运行 / 步骤</div>
            <div class="aia-kv-value">
              {{ detail.runId ?? '—' }} / {{ detail.stepId ?? '—' }}
            </div>
          </div>
          <div class="aia-kv">
            <div class="aia-kv-label">创建时间</div>
            <div class="aia-kv-value">{{ fmtTime(detail.createTime) }}</div>
          </div>
          <div class="aia-kv">
            <div class="aia-kv-label">到期时间</div>
            <div class="aia-kv-value">{{ fmtTime(detail.expiresAt) }}</div>
          </div>
          <div class="aia-kv">
            <div class="aia-kv-label">决定人</div>
            <div class="aia-kv-value">{{ detail.decidedBy ?? '—' }}</div>
          </div>
          <div class="aia-kv">
            <div class="aia-kv-label">决定时间</div>
            <div class="aia-kv-value">{{ fmtTime(detail.decidedAt) }}</div>
          </div>
        </div>

        <div class="aia-section-title" style="margin-top: 16px">摘要</div>
        <p class="aia-small" style="white-space: pre-wrap; line-height: 1.7">
          {{ detail.summary || '—' }}
        </p>
        <div v-if="detail.reason" class="aia-notice" style="margin-top: 8px">
          <b>决定原因：</b>{{ detail.reason }}
        </div>

        <div class="aia-section-title" style="margin-top: 16px">调用参数</div>
        <pre class="aia-pre">{{ prettyValue(detail.args, 8000) }}</pre>

        <div class="aia-section-title" style="margin-top: 16px">执行结果</div>
        <pre v-if="detail.result !== undefined && detail.result !== null" class="aia-pre">{{
          prettyValue(detail.result, 8000)
        }}</pre>
        <div v-else class="aia-small aia-muted">暂无执行结果。</div>

        <div class="aia-panel-actions" style="justify-content: flex-start; margin-top: 16px">
          <template v-if="detail.status === 'pending'">
            <el-button
              type="success"
              size="small"
              :disabled="isBusy"
              :loading="decidingId === detail.id"
              @click="approveRow(detail)"
            >
              批准
            </el-button>
            <el-button
              type="danger"
              size="small"
              :disabled="isBusy"
              :loading="decidingId === detail.id"
              @click="rejectRow(detail)"
            >
              拒绝
            </el-button>
          </template>
          <el-button
            v-if="detail.status === 'executed'"
            type="warning"
            size="small"
            :disabled="isBusy"
            :loading="rollingId === detail.id"
            @click="rollbackRow(detail)"
          >
            回滚
          </el-button>
        </div>
      </template>
      <div v-else class="aia-empty">
        <span class="aia-small">未选择审批记录。</span>
      </div>
    </el-drawer>
  </section>
</template>
