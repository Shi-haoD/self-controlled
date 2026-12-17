<script lang="ts" setup>
import { onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import {
  aiPlatformApi,
  type AiSchedule,
  type AiSchedulePayload,
  type AiScheduleRun,
  type AiScheduleType,
  type AiSkill,
} from '#/api/ai/platform';

import {
  asItems,
  asTotal,
  boolOf,
  errText,
  fmtTime,
  scheduleSpecText,
  scheduleTypeLabel,
  WEEKDAY_OPTIONS,
  runStatusMeta,
} from './utils';

defineOptions({ name: 'AiAgentSchedulesPanel' });

const loading = ref(false);
const error = ref('');
const rows = ref<AiSchedule[]>([]);
const total = ref(0);
const scopeAll = ref(false);

async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    const params: { scope?: string } = {};
    if (scopeAll.value) params.scope = 'all';
    const res = await aiPlatformApi.listSchedules(params);
    rows.value = asItems(res);
    total.value = asTotal(res, rows.value.length);
  } catch (e: unknown) {
    error.value = errText(e, '加载定时任务失败');
    rows.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

// ---- 技能选项 ----
const skills = ref<AiSkill[]>([]);

async function loadSkills() {
  try {
    const res = await aiPlatformApi.listSkills({ includeDisabled: 1 });
    skills.value = asItems(res);
  } catch {
    // 技能列表只用于下拉补全，失败时仍可编辑其他字段。
    skills.value = [];
  }
}

function skillLabel(id?: number | null): string {
  if (id === null || id === undefined) return '不使用技能';
  const skill = skills.value.find((s) => s.id === id);
  return skill ? skill.title : '技能 #' + id;
}

function normalizeType(value?: string | null): AiScheduleType {
  if (value === 'daily' || value === 'weekly') return value;
  return 'interval';
}

// ---- 新建 / 编辑 ----
const dialogOpen = ref(false);
const editingId = ref<number | null>(null);
const editingRow = ref<AiSchedule | null>(null);
const saving = ref(false);

const form = reactive({
  name: '',
  prompt: '',
  scheduleType: 'interval' as AiScheduleType,
  intervalMinutes: 30,
  time: '09:00',
  weekday: 0,
  skillId: null as null | number,
  model: '',
  providerId: null as null | number,
  notify: false,
  enabled: true,
});

function resetForm() {
  form.name = '';
  form.prompt = '';
  form.scheduleType = 'interval';
  form.intervalMinutes = 30;
  form.time = '09:00';
  form.weekday = 0;
  form.skillId = null;
  form.model = '';
  form.providerId = null;
  form.notify = false;
  form.enabled = true;
}

function openCreate() {
  editingId.value = null;
  editingRow.value = null;
  resetForm();
  dialogOpen.value = true;
  if (!skills.value.length) void loadSkills();
}

function openEdit(row: AiSchedule) {
  editingId.value = row.id;
  editingRow.value = row;
  form.name = row.name || '';
  form.prompt = row.prompt || '';
  form.scheduleType = normalizeType(row.scheduleType);
  form.intervalMinutes = row.intervalMinutes ?? 30;
  form.time = row.time || '09:00';
  form.weekday = row.weekday ?? 0;
  form.skillId = row.skillId ?? null;
  form.model = row.model || '';
  form.providerId = row.providerId ?? null;
  form.notify = boolOf(row.notify);
  form.enabled = boolOf(row.enabled);
  dialogOpen.value = true;
  if (!skills.value.length) void loadSkills();
}

function validateForm(): string | null {
  if (!form.name.trim()) return '请填写任务名称';
  if (!form.prompt.trim()) return '请填写任务指令（Prompt）';
  if (form.scheduleType === 'interval') {
    const n = Number(form.intervalMinutes);
    if (!Number.isFinite(n) || !Number.isInteger(n) || n < 5 || n > 1440) {
      return '间隔分钟必须是 5–1440 之间的整数';
    }
  } else if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(String(form.time || ''))) {
    return '请选择 HH:MM 格式的执行时间';
  }
  if (form.scheduleType === 'weekly') {
    const w = Number(form.weekday);
    if (!Number.isInteger(w) || w < 0 || w > 6) return '请选择星期（周一至周日）';
  }
  return null;
}

async function saveSchedule() {
  if (saving.value) return;
  const problem = validateForm();
  if (problem) {
    ElMessage.warning(problem);
    return;
  }
  const payload: AiSchedulePayload = {
    name: form.name.trim(),
    prompt: form.prompt.trim(),
    scheduleType: form.scheduleType,
    skillId: typeof form.skillId === 'number' ? form.skillId : null,
    model: form.model.trim(),
    providerId: typeof form.providerId === 'number' ? form.providerId : null,
    notify: form.notify,
    enabled: form.enabled,
  };
  if (form.scheduleType === 'interval') {
    payload.intervalMinutes = Number(form.intervalMinutes);
  } else {
    payload.time = form.time;
    if (form.scheduleType === 'weekly') payload.weekday = Number(form.weekday);
  }
  saving.value = true;
  try {
    if (editingId.value === null) {
      await aiPlatformApi.createSchedule(payload);
      ElMessage.success('定时任务已创建');
    } else {
      await aiPlatformApi.updateSchedule(editingId.value, payload);
      ElMessage.success('定时任务已更新');
    }
    dialogOpen.value = false;
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '保存定时任务失败'));
  } finally {
    saving.value = false;
  }
}

// ---- 启用 / 禁用 ----
const togglingId = ref<number | null>(null);

async function toggleEnabled(row: AiSchedule, value: string | number | boolean) {
  if (togglingId.value !== null) return;
  togglingId.value = row.id;
  try {
    await aiPlatformApi.updateSchedule(row.id, { enabled: boolOf(value) });
    await load();
    ElMessage.success(boolOf(value) ? '定时任务已启用' : '定时任务已暂停');
  } catch (e: unknown) {
    ElMessage.error(errText(e, '切换启用状态失败'));
    await load();
  } finally {
    togglingId.value = null;
  }
}

// ---- 删除 ----
const deletingId = ref<number | null>(null);

async function removeSchedule(row: AiSchedule) {
  if (deletingId.value !== null) return;
  try {
    await ElMessageBox.confirm(
      '确定删除定时任务「' + (row.name || '#' + row.id) + '」？删除后不会再次自动执行，已生成的运行记录仍保留。',
      '删除定时任务',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  deletingId.value = row.id;
  try {
    await aiPlatformApi.deleteSchedule(row.id);
    ElMessage.success('定时任务已删除');
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '删除定时任务失败'));
  } finally {
    deletingId.value = null;
  }
}

// ---- 立即运行 ----
const runningId = ref<number | null>(null);

async function runNow(row: AiSchedule) {
  if (runningId.value !== null) return;
  try {
    await ElMessageBox.confirm(
      '将立即在后台执行该定时任务「' + (row.name || '#' + row.id) + '」，可能消耗模型额度。是否继续？',
      '立即运行',
      { type: 'warning', confirmButtonText: '立即运行', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  runningId.value = row.id;
  try {
    const res = await aiPlatformApi.runScheduleNow(row.id);
    const run = res?.run;
    if (!run) {
      ElMessage.error('立即运行失败：未返回运行记录');
    } else if (run.status === 'error' || run.error) {
      ElMessage.error(String(run.error || '立即运行失败'));
    } else {
      ElMessage.success('定时任务已立即运行');
    }
    if (historyOpen.value && historySchedule.value?.id === row.id) {
      void loadHistoryRuns(historySchedule.value);
    }
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '立即运行失败'));
  } finally {
    runningId.value = null;
  }
}

// ---- 运行记录 ----
const historyOpen = ref(false);
const historySchedule = ref<AiSchedule | null>(null);
const historyRuns = ref<AiScheduleRun[]>([]);
const historyLoading = ref(false);
const historyError = ref('');

async function loadHistoryRuns(row: AiSchedule) {
  historyLoading.value = true;
  historyError.value = '';
  try {
    const res = await aiPlatformApi.listScheduleRuns(row.id);
    historyRuns.value = asItems(res);
  } catch (e: unknown) {
    historyError.value = errText(e, '加载运行记录失败');
    historyRuns.value = [];
  } finally {
    historyLoading.value = false;
  }
}

function openHistory(row: AiSchedule) {
  historySchedule.value = row;
  historyRuns.value = [];
  historyError.value = '';
  historyOpen.value = true;
  void loadHistoryRuns(row);
}

function refreshHistory() {
  if (historySchedule.value) void loadHistoryRuns(historySchedule.value);
}

onMounted(() => {
  void load();
  void loadSkills();
});
</script>

<template>
  <section class="aia-panel" aria-label="定时任务">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">定时任务</h2>
        <p class="aia-panel-sub">
          按固定间隔或每周的固定时间自动执行 Prompt（可绑定技能），并保留每次运行的记录。
        </p>
      </div>
      <div class="aia-panel-actions">
        <el-button type="primary" size="small" @click="openCreate">新建定时任务</el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div class="aia-filters">
      <el-checkbox v-model="scopeAll" size="small" @change="load">全部用户（管理员）</el-checkbox>
      <span class="aia-muted aia-small">共 {{ total }} 个定时任务</span>
    </div>

    <div v-if="error" class="aia-error" role="alert">
      <span>{{ error }}</span>
      <el-button size="small" @click="load">重试</el-button>
    </div>

    <div class="aia-table-wrap">
      <el-table v-loading="loading" :data="rows" size="small" row-key="id" style="width: 100%">
        <el-table-column label="任务" min-width="220">
          <template #default="{ row }">
            <div class="aia-cell-title">
              {{ row.name }}
              <span class="aia-small aia-muted">#{{ row.id }}</span>
            </div>
            <div class="aia-cell-sub aia-clamp">{{ row.prompt || '—' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="触发规则" width="175">
          <template #default="{ row }">
            <el-tag size="small" effect="plain" type="info">{{ scheduleTypeLabel(row.scheduleType) }}</el-tag>
            <div class="aia-cell-sub">{{ scheduleSpecText(row) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="技能 / 模型" min-width="150">
          <template #default="{ row }">
            <div class="aia-cell-sub">{{ skillLabel(row.skillId) }}</div>
            <div v-if="row.model" class="aia-cell-sub aia-mono">{{ row.model }}</div>
          </template>
        </el-table-column>
        <el-table-column label="下次运行" width="148">
          <template #default="{ row }">
            <div class="aia-cell-sub">{{ fmtTime(row.nextRunAt) }}</div>
            <div v-if="!boolOf(row.enabled)" class="aia-cell-sub">已暂停，不调度</div>
          </template>
        </el-table-column>
        <el-table-column label="最近运行" min-width="190">
          <template #default="{ row }">
            <el-tag
              v-if="row.lastStatus"
              size="small"
              :type="runStatusMeta(row.lastStatus).type"
              effect="plain"
            >
              {{ runStatusMeta(row.lastStatus).label }}
            </el-tag>
            <span v-else class="aia-small aia-muted">尚未运行</span>
            <div class="aia-cell-sub">{{ fmtTime(row.lastRunAt) }}</div>
            <div v-if="row.lastMessage" class="aia-cell-sub aia-clamp" :title="row.lastMessage">
              {{ row.lastMessage }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="启用" width="74" fixed="right">
          <template #default="{ row }">
            <el-switch
              :model-value="boolOf(row.enabled)"
              size="small"
              :loading="togglingId === row.id"
              :disabled="togglingId !== null && togglingId !== row.id"
              @change="(value: string | number | boolean) => toggleEnabled(row, value)"
            />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="228" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              size="small"
              :disabled="runningId !== null && runningId !== row.id"
              :loading="runningId === row.id"
              @click="runNow(row)"
            >
              立即运行
            </el-button>
            <el-button link type="primary" size="small" @click="openHistory(row)">记录</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button
              link
              type="danger"
              size="small"
              :loading="deletingId === row.id"
              :disabled="deletingId !== null && deletingId !== row.id"
              @click="removeSchedule(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div v-if="!loading" class="aia-empty">
            <div class="aia-empty-title">暂无定时任务</div>
            <div class="aia-small">点击「新建定时任务」，让 AI 助手按计划自动运行。</div>
          </div>
        </template>
      </el-table>
    </div>

    <el-dialog
      modal-class="aia-dialog-overlay"
      v-model="dialogOpen"
      :title="editingId === null ? '新建定时任务' : '编辑定时任务 ' + (editingRow?.name || '#' + editingId)"
      width="min(780px, 96vw)"
      top="4vh"
      destroy-on-close
      :close-on-click-modal="false"
    >
      <el-form label-position="top" @submit.prevent>
        <div class="aia-form-grid">
          <el-form-item label="任务名称" required>
            <el-input v-model="form.name" maxlength="80" placeholder="例如：每日经营简报" />
          </el-form-item>
          <el-form-item label="启用">
            <el-switch v-model="form.enabled" active-text="启用" inactive-text="禁用" />
          </el-form-item>
        </div>
        <el-form-item label="任务指令（Prompt）" required>
          <el-input
            v-model="form.prompt"
            type="textarea"
            :autosize="{ minRows: 3, maxRows: 8 }"
            placeholder="到点后交给 AI 助手执行的完整指令"
          />
        </el-form-item>
        <el-form-item label="调度方式" required>
          <el-radio-group v-model="form.scheduleType">
            <el-radio-button value="interval">按间隔</el-radio-button>
            <el-radio-button value="daily">每天</el-radio-button>
            <el-radio-button value="weekly">每周</el-radio-button>
          </el-radio-group>
        </el-form-item>

        <div class="aia-form-grid">
          <template v-if="form.scheduleType === 'interval'">
            <el-form-item label="间隔（分钟）" required>
              <el-input-number v-model="form.intervalMinutes" :min="5" :max="1440" :step="1" step-strictly />
              <div class="aia-form-tip">范围 5–1440 分钟，整数。</div>
            </el-form-item>
          </template>
          <template v-else>
            <el-form-item label="执行时间" required>
              <el-time-picker
                v-model="form.time"
                format="HH:mm"
                value-format="HH:mm"
                placeholder="选择时间"
                popper-class="aia-popper"
              />
              <div class="aia-form-tip">24 小时制 HH:MM。</div>
            </el-form-item>
            <el-form-item v-if="form.scheduleType === 'weekly'" label="星期" required>
              <el-select popper-class="aia-popper" v-model="form.weekday" style="width: 140px">
                <el-option v-for="d in WEEKDAY_OPTIONS" :key="d.value" :label="d.label" :value="d.value" />
              </el-select>
            </el-form-item>
          </template>
        </div>

        <div class="aia-form-grid">
          <el-form-item label="关联技能（可选）">
            <el-select popper-class="aia-popper" v-model="form.skillId" clearable placeholder="不使用技能" style="width: 100%">
              <el-option v-for="s in skills" :key="s.id" :label="s.title" :value="s.id" />
            </el-select>
          </el-form-item>
          <el-form-item label="模型（可选）">
            <el-input v-model="form.model" placeholder="留空使用默认模型" />
          </el-form-item>
        </div>
        <div class="aia-form-grid">
          <el-form-item label="服务商 ID（可选）">
            <el-input-number v-model="form.providerId" :min="1" :step="1" controls-position="right" style="width: 100%" />
          </el-form-item>
          <el-form-item label="完成后站内通知">
            <el-switch v-model="form.notify" active-text="通知" inactive-text="不通知" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <div class="aia-dialog-footer">
          <el-button :disabled="saving" @click="dialogOpen = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveSchedule">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <el-drawer
      modal-class="aia-drawer-overlay"
      v-model="historyOpen"
      :title="'运行记录 · ' + (historySchedule?.name || '')"
      size="min(780px, 96vw)"
      destroy-on-close
    >
      <div class="aia-panel-actions" style="justify-content: space-between; margin-bottom: 10px">
        <span class="aia-small aia-muted">任务 #{{ historySchedule?.id }} · 共 {{ historyRuns.length }} 条</span>
        <el-button size="small" :loading="historyLoading" @click="refreshHistory">刷新</el-button>
      </div>
      <div v-if="historyError" class="aia-error" role="alert">
        <span>{{ historyError }}</span>
        <el-button size="small" @click="refreshHistory">重试</el-button>
      </div>
      <el-table v-loading="historyLoading" :data="historyRuns" size="small" row-key="id" style="width: 100%">
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ fmtTime(row.createTime) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="92">
          <template #default="{ row }">
            <el-tag size="small" :type="runStatusMeta(row.status).type">
              {{ runStatusMeta(row.status).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="会话 / 运行" width="130">
          <template #default="{ row }">
            <div class="aia-cell-sub">会话 {{ row.conversationId ?? '—' }}</div>
            <div class="aia-cell-sub">运行 {{ row.runId ?? '—' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="摘要 / 错误" min-width="240">
          <template #default="{ row }">
            <div v-if="row.summary" class="aia-small" style="white-space: pre-wrap">{{ row.summary }}</div>
            <div v-if="row.error" class="aia-error" style="margin-top: 4px">{{ row.error }}</div>
            <span v-if="!row.summary && !row.error" class="aia-muted">—</span>
          </template>
        </el-table-column>
        <template #empty>
          <div v-if="!historyLoading" class="aia-empty">
            <div class="aia-empty-title">暂无运行记录</div>
            <div class="aia-small">任务尚未运行过，或记录还未生成。</div>
          </div>
        </template>
      </el-table>
    </el-drawer>
  </section>
</template>
