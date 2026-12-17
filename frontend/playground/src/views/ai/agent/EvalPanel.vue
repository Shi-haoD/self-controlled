<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import {
  aiPlatformApi,
  type AiEvalAttempt,
  type AiEvalCase,
  type AiEvalCasePayload,
  type AiSkill,
} from '#/api/ai/platform';

import { asItems, asTotal, errText, fmtDuration, fmtTime, parseToolList } from './utils';

defineOptions({ name: 'AiAgentEvalPanel' });

const loading = ref(false);
const error = ref('');
const rows = ref<AiEvalCase[]>([]);
const total = ref(0);
const scopeAll = ref(false);
const runningId = ref<number | null>(null);
const deletingId = ref<number | null>(null);

async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    const res = await aiPlatformApi.listEvalCases(scopeAll.value ? { scope: 'all' } : {});
    rows.value = asItems(res);
    total.value = asTotal(res, rows.value.length);
  } catch (e: unknown) {
    error.value = errText(e, '加载评测集失败');
    rows.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

function toolsOf(row: AiEvalCase): string[] {
  const value = row.requiredTools as unknown;
  if (Array.isArray(value)) return value.map((v) => String(v));
  if (typeof value === 'string' && value) return parseToolList(value);
  return [];
}

// ---- 技能选项 ----
const skills = ref<AiSkill[]>([]);

async function loadSkills() {
  try {
    const res = await aiPlatformApi.listSkills({ includeDisabled: 1 });
    skills.value = asItems(res);
  } catch {
    skills.value = [];
  }
}

// ---- 新建 / 编辑 ----
const dialogOpen = ref(false);
const editingId = ref<number | null>(null);
const saving = ref(false);
const form = reactive({
  name: '',
  prompt: '',
  expectedContains: '',
  requiredTools: '',
  model: '',
  skillId: null as number | null,
});

const dialogTitle = computed(() => (editingId.value === null ? '新建评测用例' : '编辑评测用例 ' + editingId.value));

const skillOptions = computed(() => {
  const list = skills.value.map((s) => ({
    id: s.id,
    title: s.title || '技能 #' + s.id + (s.enabled === false || s.enabled === 0 ? '（已禁用）' : ''),
  }));
  if (form.skillId !== null && !list.some((s) => s.id === form.skillId)) {
    list.unshift({ id: form.skillId, title: '技能 #' + form.skillId });
  }
  return list;
});

function resetForm() {
  form.name = '';
  form.prompt = '';
  form.expectedContains = '';
  form.requiredTools = '';
  form.model = '';
  form.skillId = null;
}

function openCreate() {
  editingId.value = null;
  resetForm();
  dialogOpen.value = true;
  void loadSkills();
}

function openEdit(row: AiEvalCase) {
  editingId.value = row.id;
  form.name = row.name || '';
  form.prompt = row.prompt || '';
  form.expectedContains = row.expectedContains || '';
  form.requiredTools = toolsOf(row).join(', ');
  form.model = row.model || '';
  form.skillId = typeof row.skillId === 'number' ? row.skillId : null;
  dialogOpen.value = true;
  void loadSkills();
}

async function saveCase() {
  if (saving.value) return;
  const name = form.name.trim();
  const prompt = form.prompt.trim();
  if (!name) {
    ElMessage.warning('请填写用例名称');
    return;
  }
  if (!prompt) {
    ElMessage.warning('请填写评测提示词');
    return;
  }
  const payload: AiEvalCasePayload = {
    name,
    prompt,
    expectedContains: form.expectedContains.trim(),
    requiredTools: parseToolList(form.requiredTools),
    model: form.model.trim(),
    skillId: form.skillId,
  };
  saving.value = true;
  try {
    if (editingId.value === null) {
      await aiPlatformApi.createEvalCase(payload);
      ElMessage.success('评测用例已创建');
    } else {
      await aiPlatformApi.updateEvalCase(editingId.value, payload);
      ElMessage.success('评测用例已更新');
    }
    dialogOpen.value = false;
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '保存评测用例失败'));
  } finally {
    saving.value = false;
  }
}

async function removeCase(row: AiEvalCase) {
  if (deletingId.value !== null) return;
  try {
    await ElMessageBox.confirm(
      '确定删除评测用例「' + row.name + '」？删除后不可恢复。',
      '删除评测用例',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  deletingId.value = row.id;
  try {
    await aiPlatformApi.deleteEvalCase(row.id);
    ElMessage.success('评测用例已删除');
    if (attemptsCase.value?.id === row.id) attemptsOpen.value = false;
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '删除评测用例失败'));
  } finally {
    deletingId.value = null;
  }
}

// ---- 运行与历史结果 ----
const attemptsOpen = ref(false);
const attemptsCase = ref<AiEvalCase | null>(null);
const attempts = ref<AiEvalAttempt[]>([]);
const attemptsLoading = ref(false);
const attemptsError = ref('');

function detailObject(a: AiEvalAttempt): Record<string, any> | null {
  const detail = a.detail as unknown;
  if (!detail) return null;
  if (typeof detail === 'string') {
    try {
      const parsed = JSON.parse(detail);
      if (parsed && typeof parsed === 'object') return parsed as Record<string, any>;
    } catch {
      return null;
    }
    return null;
  }
  if (typeof detail === 'object') return detail as Record<string, any>;
  return null;
}

function stringList(value: unknown): string[] {
  if (Array.isArray(value)) return value.map((v) => String(v));
  if (typeof value === 'string' && value) return parseToolList(value);
  return [];
}

function missingToolsOf(a: AiEvalAttempt): string[] {
  return stringList(detailObject(a)?.missingTools);
}

function actualToolsOf(a: AiEvalAttempt): string[] {
  return stringList(detailObject(a)?.actualTools);
}

function detailReason(a: AiEvalAttempt): string {
  const d = detailObject(a);
  const reason = d?.reason ?? d?.error;
  if (reason) return String(reason);
  if (typeof a.detail === 'string' && a.detail && !detailObject(a)) return a.detail;
  return '';
}

function attemptLabel(a: AiEvalAttempt): string {
  if (a.status === 'error') return '执行错误';
  return a.passed === true ? '通过' : '未通过';
}

function attemptTagType(a: AiEvalAttempt): 'danger' | 'success' {
  return a.passed === true && a.status !== 'error' ? 'success' : 'danger';
}

function scoreText(a: AiEvalAttempt): string {
  const n = Number(a.score);
  return Number.isFinite(n) ? String(n) : '—';
}

async function fetchAttempts() {
  if (!attemptsCase.value) return;
  attemptsLoading.value = true;
  attemptsError.value = '';
  try {
    const res = await aiPlatformApi.listEvalAttempts(attemptsCase.value.id);
    attempts.value = asItems(res);
  } catch (e: unknown) {
    attemptsError.value = errText(e, '加载评测结果失败');
    attempts.value = [];
  } finally {
    attemptsLoading.value = false;
  }
}

async function openAttempts(row: AiEvalCase) {
  attemptsCase.value = row;
  attempts.value = [];
  attemptsError.value = '';
  attemptsOpen.value = true;
  await fetchAttempts();
}

async function runCase(row: AiEvalCase) {
  if (runningId.value !== null) return;
  runningId.value = row.id;
  try {
    const attempt = await aiPlatformApi.runEvalCase(row.id);
    const passed = attempt?.passed === true && attempt?.status !== 'error';
    const text = '评测完成：' + (passed ? '通过' : '未通过') + '（得分 ' + scoreText(attempt) + '）';
    if (passed) ElMessage.success(text);
    else ElMessage.warning(text);
    await load();
    await openAttempts(row);
  } catch (e: unknown) {
    ElMessage.error(errText(e, '运行评测失败'));
  } finally {
    runningId.value = null;
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="aia-panel" aria-label="评测集">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">评测集</h2>
        <p class="aia-panel-sub">
          用固定的提示词校验回答包含文本与必需工具调用；每次运行都会记录结果与缺失工具。
        </p>
      </div>
      <div class="aia-panel-actions">
        <el-button type="primary" size="small" @click="openCreate">新建用例</el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div class="aia-filters">
      <el-checkbox v-model="scopeAll" size="small" @change="load">全部用户（管理员）</el-checkbox>
      <span class="aia-muted aia-small">共 {{ total }} 条用例</span>
    </div>

    <div v-if="error" class="aia-error" role="alert">
      <span>{{ error }}</span>
      <el-button size="small" @click="load">重试</el-button>
    </div>

    <div class="aia-table-wrap">
      <el-table v-loading="loading" :data="rows" size="small" row-key="id" style="width: 100%">
        <el-table-column label="用例" min-width="240">
          <template #default="{ row }">
            <div class="aia-cell-title">{{ row.name }}</div>
            <div class="aia-cell-sub aia-clamp">{{ row.prompt }}</div>
          </template>
        </el-table-column>
        <el-table-column label="期望包含" min-width="150">
          <template #default="{ row }">
            <span v-if="row.expectedContains" class="aia-clamp">{{ row.expectedContains }}</span>
            <span v-else class="aia-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="必需工具" min-width="170">
          <template #default="{ row }">
            <div v-if="toolsOf(row).length" class="aia-tag-list">
              <el-tag v-for="t in toolsOf(row)" :key="t" size="small" type="info" effect="plain">
                {{ t }}
              </el-tag>
            </div>
            <span v-else class="aia-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="模型 / 技能" min-width="140">
          <template #default="{ row }">
            <div class="aia-mono aia-small">{{ row.model || '默认模型' }}</div>
            <div v-if="row.skillId" class="aia-cell-sub">技能 #{{ row.skillId }}</div>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="150">
          <template #default="{ row }">{{ fmtTime(row.updateTime || row.createTime) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="260" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              size="small"
              :loading="runningId === row.id"
              :disabled="runningId !== null && runningId !== row.id"
              @click="runCase(row)"
            >
              运行
            </el-button>
            <el-button link type="primary" size="small" @click="openAttempts(row)">结果</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button
              link
              type="danger"
              size="small"
              :loading="deletingId === row.id"
              @click="removeCase(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div v-if="!loading" class="aia-empty">
            <div class="aia-empty-title">暂无评测用例</div>
            <div class="aia-small">点击「新建用例」手工添加，或在「运行记录」中用一次真实运行建评测。</div>
          </div>
        </template>
      </el-table>
    </div>

    <el-dialog
      modal-class="aia-dialog-overlay"
      v-model="dialogOpen"
      :title="dialogTitle"
      width="min(680px, 96vw)"
      destroy-on-close
    >
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="用例名称" required>
          <el-input v-model="form.name" maxlength="120" placeholder="例如：知识库问答命中引用" />
        </el-form-item>
        <el-form-item label="评测提示词" required>
          <el-input
            v-model="form.prompt"
            type="textarea"
            :autosize="{ minRows: 3, maxRows: 8 }"
            placeholder="发送给 AI 助手的用户消息"
          />
        </el-form-item>
        <el-form-item label="期望回答包含（可选）">
          <el-input v-model="form.expectedContains" placeholder="最终回答应包含的文本" />
        </el-form-item>
        <el-form-item label="必需工具（可选）">
          <el-input
            v-model="form.requiredTools"
            placeholder="逗号分隔，例如 search_knowledge, list_hosts"
          />
          <div class="aia-form-tip">用逗号、分号或空格分隔。判定规则见评测结果中的 missingTools。</div>
        </el-form-item>
        <div class="aia-form-grid">
          <el-form-item label="模型（可选）">
            <el-input v-model="form.model" placeholder="留空则使用默认模型" />
          </el-form-item>
          <el-form-item label="技能（可选）">
            <el-select
              v-model="form.skillId"
              clearable
              filterable
              placeholder="不使用技能"
              popper-class="aia-popper"
              style="width: 100%"
            >
              <el-option
                v-for="s in skillOptions"
                :key="s.id"
                :label="s.title"
                :value="s.id"
              />
            </el-select>
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <div class="aia-dialog-footer">
          <el-button :disabled="saving" @click="dialogOpen = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveCase">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <el-drawer
      modal-class="aia-drawer-overlay"
      v-model="attemptsOpen"
      :title="'评测结果 · ' + (attemptsCase?.name || '')"
      size="min(820px, 96vw)"
      destroy-on-close
    >
      <div class="aia-run-detail">
        <div v-if="attemptsLoading" class="aia-empty">
          <span class="aia-small">正在加载评测结果…</span>
        </div>
        <div v-else-if="attemptsError" class="aia-error" role="alert">
          <span>{{ attemptsError }}</span>
          <el-button size="small" @click="fetchAttempts">重试</el-button>
        </div>
        <template v-else>
          <div class="aia-notice" v-if="attemptsCase">
            <div><b>提示词：</b>{{ attemptsCase.prompt }}</div>
            <div v-if="attemptsCase.expectedContains"><b>期望包含：</b>{{ attemptsCase.expectedContains }}</div>
            <div v-if="toolsOf(attemptsCase).length"><b>必需工具：</b>{{ toolsOf(attemptsCase).join(', ') }}</div>
          </div>
          <div v-if="!attempts.length" class="aia-empty">
            <div class="aia-empty-title">暂无评测结果</div>
            <div class="aia-small">在列表中点击「运行」执行一次评测，结果会显示在这里。</div>
          </div>
          <div v-else class="aia-inline-list">
            <details
              v-for="(a, index) in attempts"
              :key="a.id"
              class="aia-attempt"
              :open="index === 0"
            >
              <summary>
                <el-tag size="small" :type="attemptTagType(a)">{{ attemptLabel(a) }}</el-tag>
                <span class="aia-small">#{{ a.id }}</span>
                <span class="aia-small">得分 {{ scoreText(a) }}</span>
                <span class="aia-small aia-muted">{{ fmtDuration(a.latencyMs) }}</span>
                <span class="aia-small aia-muted">{{ fmtTime(a.createTime) }}</span>
              </summary>
              <div class="aia-attempt-body">
                <div v-if="detailReason(a)" class="aia-notice">{{ detailReason(a) }}</div>
                <div v-if="missingToolsOf(a).length" class="aia-tag-list">
                  <span class="aia-small">缺失工具：</span>
                  <el-tag v-for="t in missingToolsOf(a)" :key="t" size="small" type="danger" effect="plain">
                    {{ t }}
                  </el-tag>
                </div>
                <div v-if="actualToolsOf(a).length" class="aia-tag-list">
                  <span class="aia-small">实际调用：</span>
                  <el-tag v-for="t in actualToolsOf(a)" :key="t" size="small" type="info" effect="plain">
                    {{ t }}
                  </el-tag>
                </div>
                <div v-if="detailObject(a)?.expectedMatched !== undefined" class="aia-small aia-muted">
                  expectedContains 匹配：{{ String(detailObject(a)?.expectedMatched) }}
                </div>
                <div v-if="a.output" class="aia-section-title">回答输出</div>
                <pre v-if="a.output" class="aia-pre is-plain">{{ a.output }}</pre>
                <div class="aia-small aia-muted">
                  运行 #{{ a.runId ?? '—' }} · 会话 #{{ a.conversationId ?? '—' }} ·
                  状态 {{ a.status || '—' }}
                </div>
              </div>
            </details>
          </div>
        </template>
      </div>
    </el-drawer>
  </section>
</template>
