<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue';

import { ElMessage } from 'element-plus';

import {
  aiPlatformApi,
  type AiRun,
  type AiRunDetail,
  type AiRunQuery,
} from '#/api/ai/platform';

import {
  asItems,
  asTotal,
  citationsOfStep,
  errText,
  fmtDuration,
  fmtTime,
  fmtTimeShort,
  parseToolList,
  prettyValue,
  runStatusMeta,
  summarizeContext,
} from './utils';

defineOptions({ name: 'AiAgentRunsPanel' });
const emit = defineEmits<{ (e: 'open-eval'): void }>();

const STATUS_OPTIONS = [
  { value: '', label: '全部状态' },
  { value: 'success', label: '成功' },
  { value: 'error', label: '失败' },
  { value: 'running', label: '运行中' },
  { value: 'cancelled', label: '已取消' },
];

const loading = ref(false);
const error = ref('');
const rows = ref<AiRun[]>([]);
const detail = ref<AiRunDetail | null>(null);
const contextSummary = computed(() => summarizeContext(detail.value?.context));
const total = ref(0);
const page = ref(1);
const pageSize = ref(20);
const filter = reactive({
  status: '',
  model: '',
  q: '',
  dateRange: [] as string[],
  scopeAll: false,
});

function buildQuery(): AiRunQuery {
  const params: AiRunQuery = {
    limit: pageSize.value,
    offset: (page.value - 1) * pageSize.value,
  };
  if (filter.status) params.status = filter.status;
  if (filter.model.trim()) params.model = filter.model.trim();
  if (filter.q.trim()) params.q = filter.q.trim();
  if (filter.dateRange?.length === 2) {
    params.dateFrom = filter.dateRange[0];
    params.dateTo = filter.dateRange[1];
  }
  if (filter.scopeAll) params.scope = 'all';
  return params;
}

async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    let res = await aiPlatformApi.listRuns(buildQuery());
    rows.value = asItems(res);
    total.value = asTotal(res, rows.value.length);
    if (rows.value.length === 0 && total.value > 0 && page.value > 1) {
      page.value = Math.max(1, Math.ceil(total.value / pageSize.value));
      res = await aiPlatformApi.listRuns(buildQuery());
      rows.value = asItems(res);
      total.value = asTotal(res, rows.value.length);
    }
  } catch (e: unknown) {
    error.value = errText(e, '加载运行记录失败');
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

function resetFilters() {
  filter.status = '';
  filter.model = '';
  filter.q = '';
  filter.dateRange = [];
  filter.scopeAll = false;
  search();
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

// ---- 运行详情 ----
const detailOpen = ref(false);
const detailLoading = ref(false);
const detailError = ref('');
const detailId = ref<number | null>(null);

async function fetchDetail() {
  if (detailId.value === null) return;
  detailLoading.value = true;
  detailError.value = '';
  try {
    detail.value = await aiPlatformApi.getRun(detailId.value);
  } catch (e: unknown) {
    detail.value = null;
    detailError.value = errText(e, '加载运行详情失败');
  } finally {
    detailLoading.value = false;
  }
}

function openDetail(row: AiRun) {
  detailId.value = row.id;
  detail.value = null;
  detailOpen.value = true;
  void fetchDetail();
}

function stepStatusText(step: { ok?: boolean; error?: string }): string {
  if (step.ok === true) return '成功';
  if (step.ok === false || step.error) return '失败';
  return '已返回';
}

function stepStatusType(step: { ok?: boolean; error?: string }): 'danger' | 'info' | 'success' {
  if (step.ok === true) return 'success';
  if (step.ok === false || step.error) return 'danger';
  return 'info';
}

// ---- 用运行建评测 ----
const fromRunOpen = ref(false);
const fromRunSaving = ref(false);
const fromRunRunId = ref<number | null>(null);
const fromRunForm = reactive({ name: '', expectedContains: '', requiredTools: '' });

function openFromRun() {
  const d = detail.value;
  if (!d) return;
  fromRunRunId.value = d.id;
  fromRunForm.name = '运行 #' + d.id + (d.conversationTitle ? ' · ' + d.conversationTitle : '');
  fromRunForm.expectedContains = '';
  const tools = d.toolNames?.length
    ? d.toolNames
    : (d.steps || []).map((s) => s.name).filter(Boolean);
  fromRunForm.requiredTools = Array.from(new Set(tools)).join(', ');
  fromRunOpen.value = true;
}

async function submitFromRun() {
  if (fromRunSaving.value || fromRunRunId.value === null) return;
  const name = fromRunForm.name.trim();
  if (!name) {
    ElMessage.warning('请填写评测用例名称');
    return;
  }
  fromRunSaving.value = true;
  try {
    const payload: { name: string; expectedContains?: string; requiredTools?: string[] } = { name };
    const expected = fromRunForm.expectedContains.trim();
    if (expected) payload.expectedContains = expected;
    const tools = parseToolList(fromRunForm.requiredTools);
    if (tools.length) payload.requiredTools = tools;
    await aiPlatformApi.createEvalCaseFromRun(fromRunRunId.value, payload);
    ElMessage.success('已用此运行创建评测用例');
    fromRunOpen.value = false;
    detailOpen.value = false;
    emit('open-eval');
  } catch (e: unknown) {
    ElMessage.error(errText(e, '创建评测用例失败'));
  } finally {
    fromRunSaving.value = false;
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="aia-panel" aria-label="运行记录">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">运行记录</h2>
        <p class="aia-panel-sub">
          查看 Agent 运行的状态、步骤、引用与输入输出。点击行查看详情。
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
          v-model="filter.status"
          size="small"
          style="width: 110px"
          popper-class="aia-popper"
          @change="search"
        >
          <el-option
            v-for="opt in STATUS_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
      </div>
      <div class="aia-filter">
        <span class="aia-filter-label">模型</span>
        <el-input
          v-model="filter.model"
          size="small"
          clearable
          placeholder="模型名"
          style="width: 150px"
          @keyup.enter="search"
        />
      </div>
      <div class="aia-filter">
        <span class="aia-filter-label">关键词</span>
        <el-input
          v-model="filter.q"
          size="small"
          clearable
          placeholder="标题 / 错误 / 工具"
          style="width: 180px"
          @keyup.enter="search"
        />
      </div>
      <div class="aia-filter">
        <span class="aia-filter-label">日期</span>
        <el-date-picker
          v-model="filter.dateRange"
          type="daterange"
          size="small"
          value-format="YYYY-MM-DD"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          popper-class="aia-popper"
          style="width: 230px"
        />
      </div>
      <el-checkbox v-model="filter.scopeAll" size="small" @change="search">
        全部用户（管理员）
      </el-checkbox>
      <el-button type="primary" size="small" @click="search">查询</el-button>
      <el-button size="small" @click="resetFilters">重置</el-button>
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
        @row-click="openDetail"
      >
        <el-table-column label="标题" min-width="220">
          <template #default="{ row }">
            <div class="aia-cell-title">
              {{ row.conversationTitle || '未命名会话' }}
            </div>
            <div class="aia-cell-sub">#{{ row.id }} · {{ row.mode || '—' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="92">
          <template #default="{ row }">
            <el-tag size="small" :type="runStatusMeta(row.status).type">
              {{ runStatusMeta(row.status).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="模型" min-width="130">
          <template #default="{ row }">
            <span class="aia-mono">{{ row.model || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ fmtTimeShort(row.createTime) }}</template>
        </el-table-column>
        <el-table-column label="耗时" width="90">
          <template #default="{ row }">{{ fmtDuration(row.latencyMs) }}</template>
        </el-table-column>
        <el-table-column label="工具数" width="78" align="right">
          <template #default="{ row }">
            {{ row.stepCount ?? (row.toolNames?.length ?? 0) }}
          </template>
        </el-table-column>
        <el-table-column label="工具" min-width="150">
          <template #default="{ row }">
            <div v-if="row.toolNames?.length" class="aia-tag-list">
              <el-tag
                v-for="name in row.toolNames.slice(0, 3)"
                :key="name"
                size="small"
                type="info"
                effect="plain"
              >
                {{ name }}
              </el-tag>
              <span v-if="row.toolNames.length > 3" class="aia-muted aia-small">
                +{{ row.toolNames.length - 3 }}
              </span>
            </div>
            <span v-else class="aia-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click.stop="openDetail(row)">
              查看
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div v-if="!loading" class="aia-empty">
            <div class="aia-empty-title">暂无运行记录</div>
            <div class="aia-small">调整筛选条件后再试，或在 AI 对话中使用只读工具发起一次运行。</div>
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
      :title="'运行详情 #' + (detailId ?? '')"
      size="min(920px, 96vw)"
      destroy-on-close
    >
      <div class="aia-run-detail">
        <div v-if="detailLoading" class="aia-empty">
          <span class="aia-small">正在加载运行详情…</span>
        </div>
        <div v-else-if="detailError" class="aia-error" role="alert">
          <span>{{ detailError }}</span>
          <el-button size="small" @click="fetchDetail">重试</el-button>
        </div>
        <template v-else-if="detail">
          <div class="aia-kv-grid">
            <div class="aia-kv">
              <div class="aia-kv-label">状态</div>
              <div class="aia-kv-value">
                <el-tag size="small" :type="runStatusMeta(detail.status).type">
                  {{ runStatusMeta(detail.status).label }}
                </el-tag>
              </div>
            </div>
            <div class="aia-kv">
              <div class="aia-kv-label">模型</div>
              <div class="aia-kv-value aia-mono">{{ detail.model || '—' }}</div>
            </div>
            <div class="aia-kv">
              <div class="aia-kv-label">模式</div>
              <div class="aia-kv-value">{{ detail.mode || '—' }}</div>
            </div>
            <div class="aia-kv">
              <div class="aia-kv-label">耗时</div>
              <div class="aia-kv-value">{{ fmtDuration(detail.latencyMs) }}</div>
            </div>
            <div class="aia-kv">
              <div class="aia-kv-label">创建时间</div>
              <div class="aia-kv-value">{{ fmtTime(detail.createTime) }}</div>
            </div>
            <div class="aia-kv">
              <div class="aia-kv-label">结束时间</div>
              <div class="aia-kv-value">{{ fmtTime(detail.finishTime) }}</div>
            </div>
          </div>

          <section v-if="contextSummary" class="aia-context" aria-label="执行上下文">
            <div class="aia-section-title">执行上下文</div>
            <div class="aia-kv-grid">
              <div class="aia-kv">
                <div class="aia-kv-label">专家</div>
                <div class="aia-kv-value">
                  {{ contextSummary.expertName || '普通助手' }}
                  <span v-if="contextSummary.expertMeta" class="aia-muted aia-small">
                    · {{ contextSummary.expertMeta }}
                  </span>
                </div>
              </div>
              <div class="aia-kv">
                <div class="aia-kv-label">技能</div>
                <div class="aia-kv-value">
                  {{ contextSummary.skillName || '未使用技能' }}
                  <span v-if="contextSummary.skillMeta" class="aia-muted aia-small">
                    · {{ contextSummary.skillMeta }}
                  </span>
                </div>
              </div>
            </div>
            <div v-if="contextSummary.allowedTools.length" class="aia-context-tools">
              <span class="aia-kv-label">允许工具</span>
              <div class="aia-tag-list">
                <el-tag
                  v-for="name in contextSummary.allowedTools"
                  :key="name"
                  size="small"
                  type="info"
                  effect="plain"
                >
                  {{ name }}
                </el-tag>
              </div>
            </div>
          </section>

          <div v-if="detail.error" class="aia-error" role="alert">
            {{ detail.error }}
          </div>

          <section>
            <div class="aia-section-title">输入</div>
            <pre class="aia-pre is-plain">{{ detail.input || '（无输入）' }}</pre>
          </section>

          <section>
            <div class="aia-section-title">
              工具步骤（{{ detail.steps?.length || 0 }}）
            </div>
            <div v-if="detail.steps?.length" class="aia-inline-list">
              <div
                v-for="(step, index) in detail.steps"
                :key="String(step.id) + '-' + index"
                class="aia-step-card"
              >
                <div class="aia-step-head">
                  <span class="aia-muted aia-small">#{{ index + 1 }}</span>
                  <span class="aia-step-name">{{ step.title || step.name }}</span>
                  <el-tag
                    size="small"
                    :type="stepStatusType(step)"
                    effect="plain"
                  >
                    {{ stepStatusText(step) }}
                  </el-tag>
                  <span class="aia-step-meta">
                    <span class="aia-mono">{{ step.name }}</span>
                    · {{ fmtDuration(step.durationMs) }}
                  </span>
                </div>
                <div class="aia-step-body">
                  <div v-if="step.error" class="aia-error" role="alert">
                    {{ step.error }}
                  </div>
                  <details v-if="step.args !== undefined && step.args !== null">
                    <summary>参数</summary>
                    <pre class="aia-pre">{{ prettyValue(step.args, 8000) }}</pre>
                  </details>
                  <details v-if="step.result !== undefined && step.result !== null">
                    <summary>结果</summary>
                    <pre class="aia-pre">{{ prettyValue(step.result, 12000) }}</pre>
                  </details>
                  <div v-if="citationsOfStep(step).length" class="aia-citations">
                    <div class="aia-citations-title">引用来源</div>
                    <div class="aia-citation-list">
                      <span
                        v-for="(c, ci) in citationsOfStep(step)"
                        :key="ci"
                        class="aia-citation"
                        :title="c.source || ''"
                      >
                        {{ c.title || c.source || ('知识 #' + c.docId) }}
                        <span v-if="c.docId" class="aia-muted"> · #{{ c.docId }}</span>
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
            <div v-else class="aia-muted aia-small">本次运行没有调用工具。</div>
          </section>

          <section>
            <div class="aia-section-title">最终回答</div>
            <pre class="aia-pre is-plain">{{ detail.answer || '（无回答）' }}</pre>
          </section>

          <div class="aia-panel-actions">
            <el-button type="primary" size="small" @click="openFromRun">
              用此运行建评测用例
            </el-button>
          </div>
        </template>
      </div>
    </el-drawer>

    <el-dialog
      modal-class="aia-dialog-overlay"
      v-model="fromRunOpen"
      title="用此运行建评测用例"
      width="min(620px, 96vw)"
      destroy-on-close
      append-to-body
    >
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="用例名称" required>
          <el-input v-model="fromRunForm.name" maxlength="120" placeholder="例如：主机巡检工具调用" />
        </el-form-item>
        <el-form-item label="期望回答包含（可选）">
          <el-input
            v-model="fromRunForm.expectedContains"
            placeholder="最终回答中应当包含的文本"
          />
        </el-form-item>
        <el-form-item label="必需工具（可选）">
          <el-input
            v-model="fromRunForm.requiredTools"
            placeholder="用逗号分隔，例如 list_hosts, host_monitor_status"
          />
          <div class="aia-form-tip">
            留空则不校验工具；填写后要求这些工具都被实际调用，且回答通过 expectedContains 校验才算通过。
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="aia-dialog-footer">
          <el-button :disabled="fromRunSaving" @click="fromRunOpen = false">取消</el-button>
          <el-button type="primary" :loading="fromRunSaving" @click="submitFromRun">
            创建评测用例
          </el-button>
        </div>
      </template>
    </el-dialog>
  </section>
</template>
