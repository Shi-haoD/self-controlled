<script lang="ts" setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue';

import { useAccessStore } from '@vben/stores';

import { ElMessage, ElMessageBox } from 'element-plus';

import {
  aiPlatformApi,
  type AiCitation,
  type AiTeam,
  type AiTeamPayload,
  type AiAgentTool,
} from '#/api/ai/platform';

import {
  asItems,
  asTotal,
  boolOf,
  citationsOfStep,
  errText,
  fmtDuration,
  fmtTime,
  prettyValue,
  type TagType,
} from './utils';

defineOptions({ name: 'AiAgentTeamsPanel' });

const accessStore = useAccessStore();
const apiBase = (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

const loading = ref(false);
const error = ref('');
const rows = ref<AiTeam[]>([]);
const total = ref(0);
const deletingId = ref<number | null>(null);

async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    const res = await aiPlatformApi.listTeams();
    rows.value = asItems(res);
    total.value = asTotal(res, rows.value.length);
  } catch (e: unknown) {
    error.value = errText(e, '加载团队失败');
    rows.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

function membersOf(team: AiTeam) {
  return Array.isArray(team.members) ? team.members : [];
}

function canEdit(team: AiTeam): boolean {
  return team.editable !== false;
}

function isBuiltin(team: AiTeam): boolean {
  return boolOf(team.builtin);
}

// ---- 可用工具 ----
const tools = ref<AiAgentTool[]>([]);
const toolsLoading = ref(false);
const toolsError = ref('');

const readTools = computed(() => tools.value.filter((t) => !t.write));

async function loadTools() {
  if (toolsLoading.value) return;
  toolsLoading.value = true;
  toolsError.value = '';
  try {
    const res = await aiPlatformApi.getAgentTools();
    tools.value = Array.isArray(res) ? res : asItems<AiAgentTool>(res);
  } catch (e: unknown) {
    toolsError.value = errText(e, '加载可用工具失败');
  } finally {
    toolsLoading.value = false;
  }
}

// ---- 新建 / 编辑 ----
interface MemberForm {
  name: string;
  role: string;
  instructions: string;
  allowedTools: string[];
}

const dialogOpen = ref(false);
const editingId = ref<number | null>(null);
const editingRow = ref<AiTeam | null>(null);
const saving = ref(false);
const form = reactive({
  name: '',
  description: '',
  instructions: '',
  enabled: true,
  members: [] as MemberForm[],
});

function emptyMember(): MemberForm {
  return { name: '', role: '', instructions: '', allowedTools: [] };
}

function resetForm() {
  form.name = '';
  form.description = '';
  form.instructions = '';
  form.enabled = true;
  form.members = [emptyMember()];
}

function openCreate() {
  editingId.value = null;
  editingRow.value = null;
  resetForm();
  dialogOpen.value = true;
  if (!tools.value.length) void loadTools();
}

function openEdit(team: AiTeam) {
  editingId.value = team.id;
  editingRow.value = team;
  form.name = team.name || '';
  form.description = team.description || '';
  form.instructions = team.instructions || '';
  form.enabled = team.enabled === undefined ? true : boolOf(team.enabled);
  form.members = membersOf(team).map((m) => ({
    name: m.name || '',
    role: m.role || '',
    instructions: m.instructions || '',
    allowedTools: Array.isArray(m.allowedTools) ? [...m.allowedTools] : [],
  }));
  if (!form.members.length) form.members = [emptyMember()];
  dialogOpen.value = true;
  if (!tools.value.length) void loadTools();
}

function addMember() {
  if (form.members.length >= 4) return;
  form.members.push(emptyMember());
}

function removeMember(index: number) {
  if (form.members.length <= 1) return;
  form.members.splice(index, 1);
}

interface ToolOption {
  name: string;
  title: string;
  requiresSuperuser?: boolean;
  missing?: boolean;
}

function toolOptionsFor(member: MemberForm): ToolOption[] {
  const opts: ToolOption[] = readTools.value.map((t) => ({
    name: t.name,
    title: t.title || t.name,
    requiresSuperuser: !!t.requiresSuperuser,
  }));
  for (const name of member.allowedTools) {
    if (!opts.some((o) => o.name === name)) {
      opts.push({ name, title: name, missing: true });
    }
  }
  return opts;
}

function validateForm(): string | null {
  if (!form.name.trim()) return '请填写团队名称';
  if (form.members.length < 1) return '至少需要一名成员';
  if (form.members.length > 4) return '团队最多 4 名成员';
  for (let i = 0; i < form.members.length; i++) {
    const m = form.members[i];
    if (!m) continue;
    const label = '成员 ' + (i + 1);
    if (!m.name.trim()) return '请填写' + label + '的名称';
    if (!m.role.trim()) return '请填写' + label + '的角色';
    const writes = m.allowedTools.filter((name) => tools.value.some((t) => t.name === name && t.write));
    if (writes.length) return label + '不能使用写操作工具：' + writes.join(', ');
  }
  return null;
}

async function saveTeam() {
  if (saving.value) return;
  const problem = validateForm();
  if (problem) {
    ElMessage.warning(problem);
    return;
  }
  const payload: AiTeamPayload = {
    name: form.name.trim(),
    description: form.description.trim(),
    instructions: form.instructions.trim(),
    enabled: form.enabled,
    members: form.members.map((m) => ({
      name: m.name.trim(),
      role: m.role.trim(),
      instructions: m.instructions.trim(),
      allowedTools: [...m.allowedTools],
    })),
  };
  saving.value = true;
  try {
    if (editingId.value === null) {
      await aiPlatformApi.createTeam(payload);
      ElMessage.success('团队已创建');
    } else {
      await aiPlatformApi.updateTeam(editingId.value, payload);
      ElMessage.success('团队已更新');
    }
    dialogOpen.value = false;
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '保存团队失败'));
  } finally {
    saving.value = false;
  }
}

async function removeTeam(team: AiTeam) {
  if (deletingId.value !== null) return;
  if (isBuiltin(team) || !canEdit(team)) {
    ElMessage.warning('内置或只读团队不可删除');
    return;
  }
  try {
    await ElMessageBox.confirm(
      '确定删除团队「' + (team.name || team.id) + '」？删除后不可恢复。',
      '删除团队',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  deletingId.value = team.id;
  try {
    await aiPlatformApi.deleteTeam(team.id);
    ElMessage.success('团队已删除');
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '删除团队失败'));
  } finally {
    deletingId.value = null;
  }
}

// ---- 团队顺序运行（SSE） ----
type MemberRunStatus = 'cancelled' | 'done' | 'error' | 'pending' | 'running';
type TeamRunState = 'cancelled' | 'done' | 'error' | 'idle' | 'running';

interface TeamRunTool {
  id: number | string;
  name: string;
  title?: string;
  args?: unknown;
  result?: string;
  ok?: boolean;
  error?: string;
  durationMs?: number;
  running?: boolean;
  citations?: AiCitation[];
}

interface TeamRunMember {
  index: number;
  name: string;
  role?: string;
  runId?: number | null;
  status: MemberRunStatus;
  content: string;
  error?: string;
  tools: TeamRunTool[];
}

const runOpen = ref(false);
const runTeam = ref<AiTeam | null>(null);
const runContent = ref('');
const runModel = ref('');
const runState = ref<TeamRunState>('idle');
const runError = ref('');
const runConversationId = ref<number | null>(null);
const runLatencyMs = ref<number | null>(null);
const runTeamDone = ref(false);
const runTeamOutcome = ref<'error' | 'success' | null>(null);
const runMembers = ref<TeamRunMember[]>([]);
const teamRunBox = ref<HTMLElement | null>(null);
let runAbort: AbortController | null = null;

const isStreaming = computed(() => runState.value === 'running');

function teamStateMeta(state: TeamRunState): { label: string; type: TagType } {
  switch (state) {
    case 'running':
      return { label: '运行中', type: 'warning' };
    case 'done':
      return { label: '已完成', type: 'success' };
    case 'error':
      return { label: '失败', type: 'danger' };
    case 'cancelled':
      return { label: '已停止', type: 'info' };
    default:
      return { label: '待运行', type: 'info' };
  }
}

function memberStateMeta(state: MemberRunStatus): { label: string; type: TagType } {
  switch (state) {
    case 'running':
      return { label: '运行中', type: 'warning' };
    case 'done':
      return { label: '已完成', type: 'success' };
    case 'error':
      return { label: '失败', type: 'danger' };
    case 'cancelled':
      return { label: '已停止', type: 'info' };
    default:
      return { label: '等待中', type: 'info' };
  }
}

function toolStateText(tool: TeamRunTool): string {
  if (tool.running) return '运行中';
  if (tool.ok === true) return '成功';
  if (tool.ok === false || tool.error) return '失败';
  return '已返回';
}

function toolStateType(tool: TeamRunTool): TagType {
  if (tool.running) return 'warning';
  if (tool.ok === true) return 'success';
  if (tool.ok === false || tool.error) return 'danger';
  return 'info';
}

function ensureRunMember(index: number, name?: string, role?: string): TeamRunMember {
  let member = runMembers.value.find((m) => m.index === index);
  if (!member) {
    member = {
      index,
      name: name || '成员 ' + (index + 1),
      role: role || '',
      status: 'pending',
      content: '',
      tools: [],
    };
    runMembers.value.push(member);
    runMembers.value.sort((a, b) => a.index - b.index);
  } else {
    if (name) member.name = name;
    if (role) member.role = role;
  }
  return member;
}

function scrollTeamRun() {
  const el = teamRunBox.value;
  if (el) el.scrollTop = el.scrollHeight;
}

function handleTeamEvent(obj: any) {
  if (!obj || typeof obj !== 'object') return;
  const type = typeof obj.type === 'string' ? obj.type : '';
  if (obj.conversationId !== undefined && obj.conversationId !== null) {
    const n = Number(obj.conversationId);
    if (Number.isFinite(n)) runConversationId.value = n;
  }

  if (type === 'team_start') {
    const list = Array.isArray(obj.members) ? obj.members : [];
    list.forEach((item: any, i: number) => {
      const idx = item?.index === undefined || item?.index === null ? i : Number(item.index);
      if (Number.isFinite(idx)) ensureRunMember(idx, item?.name, item?.role);
    });
    return;
  }
  if (type === 'team_done') {
    runTeamDone.value = true;
    if (typeof obj.latencyMs === 'number') runLatencyMs.value = obj.latencyMs;
    const st = String(obj.status || '').toLowerCase();
    const doneError = errText(obj.error, '').trim();
    // team_done 是整条团队流的最终裁决：非 success 或带 error 都按失败收口。
    if ((st !== '' && st !== 'success') || Boolean(obj.error)) {
      runTeamOutcome.value = 'error';
      if (!runError.value) {
        runError.value = doneError || '团队运行失败，请查看各成员状态后重试';
      }
    } else {
      runTeamOutcome.value = 'success';
    }
    return;
  }
  if (type === 'done') {
    return;
  }

  const hasIndex = obj.memberIndex !== undefined && obj.memberIndex !== null;
  const idx = hasIndex ? Number(obj.memberIndex) : NaN;
  const member = Number.isFinite(idx)
    ? ensureRunMember(idx, typeof obj.memberName === 'string' ? obj.memberName : undefined)
    : null;

  switch (type) {
    case 'member_start': {
      if (member) {
        member.status = 'running';
        if (obj.runId !== undefined && obj.runId !== null) member.runId = Number(obj.runId);
      }
      break;
    }
    case 'run_start': {
      if (member) {
        member.status = 'running';
        if (obj.runId !== undefined && obj.runId !== null) member.runId = Number(obj.runId);
      }
      break;
    }
    case 'delta': {
      if (member && typeof obj.delta === 'string') {
        member.content += obj.delta;
        void nextTick(scrollTeamRun);
      }
      break;
    }
    case 'tool_start': {
      if (!member) break;
      member.tools.push({
        id: obj.stepId === undefined || obj.stepId === null ? 'local-' + (member.tools.length + 1) : obj.stepId,
        name: typeof obj.name === 'string' && obj.name ? obj.name : '工具',
        title: typeof obj.title === 'string' && obj.title ? obj.title : undefined,
        args: obj.args,
        running: true,
      });
      void nextTick(scrollTeamRun);
      break;
    }
    case 'tool_result': {
      if (!member) break;
      let step = member.tools.find((t) => String(t.id) === String(obj.stepId));
      if (!step) step = member.tools.find((t) => t.running);
      if (!step) break;
      step.running = false;
      step.ok = typeof obj.ok === 'boolean' ? obj.ok : undefined;
      step.result =
        typeof obj.result === 'string'
          ? obj.result
          : obj.result == null
            ? undefined
            : prettyValue(obj.result);
      step.durationMs = typeof obj.durationMs === 'number' ? obj.durationMs : undefined;
      if (typeof obj.error === 'string') step.error = obj.error;
      if (Array.isArray(obj.citations)) step.citations = obj.citations as AiCitation[];
      void nextTick(scrollTeamRun);
      break;
    }
    case 'error': {
      const message =
        typeof obj.error === 'string' && obj.error
          ? obj.error
          : typeof obj.message === 'string' && obj.message
            ? obj.message
            : '团队运行出错';
      if (!runError.value) runError.value = message;
      if (member) {
        member.status = 'error';
        member.error = message;
      }
      void nextTick(scrollTeamRun);
      break;
    }
    case 'member_done': {
      const st = String(obj.status || '').toLowerCase();
      const memberError = errText(obj.error, '').trim();
      const failed = st !== 'success' || Boolean(memberError);
      if (!member) {
        if (failed && !runError.value) {
          runError.value = memberError || '团队成员执行未成功';
        }
        break;
      }
      member.status = failed ? 'error' : 'done';
      if (memberError) member.error = memberError;
      if (failed) {
        const message =
          memberError ||
          member.error ||
          '成员「' + (member.name || '#' + (member.index + 1)) + '」执行失败';
        if (!member.error) member.error = message;
        if (!runError.value) runError.value = message;
      }
      if (obj.runId !== undefined && obj.runId !== null) member.runId = Number(obj.runId);
      void nextTick(scrollTeamRun);
      break;
    }
    default: {
      // 未知事件忽略，避免影响当前流。
      break;
    }
  }
}

async function responseErrorText(resp: Response): Promise<string> {
  let detail = '';
  try {
    const raw = await resp.text();
    try {
      const j: any = JSON.parse(raw);
      detail =
        typeof j?.message === 'string'
          ? j.message
          : typeof j?.detail === 'string'
            ? j.detail
            : '';
    } catch {
      detail = raw.slice(0, 300);
    }
  } catch {
    /* ignore */
  }
  if (resp.status === 401) detail = '登录已过期，请刷新页面重新登录';
  if (resp.status === 403) detail = detail || '没有运行团队的权限（需要 ai.chat.view）';
  return detail || '服务端返回 ' + resp.status;
}

function openRun(team: AiTeam) {
  runTeam.value = team;
  runContent.value = '';
  runModel.value = '';
  runState.value = 'idle';
  runError.value = '';
  runConversationId.value = null;
  runLatencyMs.value = null;
  runTeamDone.value = false;
  runTeamOutcome.value = null;
  runMembers.value = membersOf(team).map((m, i) => ({
    index: i,
    name: m.name || '成员 ' + (i + 1),
    role: m.role || '',
    status: 'pending',
    content: '',
    tools: [],
  }));
  runOpen.value = true;
}

function stopRun() {
  if (runState.value !== 'running') return;
  runAbort?.abort();
}

function beforeRunClose(done: () => void) {
  if (runState.value === 'running') {
    ElMessage.info('团队正在运行，请先点击「停止」或等待完成');
    return;
  }
  done();
}

async function startRun() {
  if (runState.value === 'running' || !runTeam.value) return;
  const content = runContent.value.trim();
  if (!content) {
    ElMessage.warning('请输入团队运行内容');
    return;
  }
  const team = runTeam.value;
  runState.value = 'running';
  runError.value = '';
  runConversationId.value = null;
  runLatencyMs.value = null;
  runTeamDone.value = false;
  runTeamOutcome.value = null;
  runMembers.value = membersOf(team).map((m, i) => ({
    index: i,
    name: m.name || '成员 ' + (i + 1),
    role: m.role || '',
    status: 'pending',
    content: '',
    tools: [],
  }));
  const startedAt = Date.now();
  const ctrl = new AbortController();
  runAbort = ctrl;

  try {
    const payload: Record<string, any> = { content };
    if (runModel.value.trim()) payload.model = runModel.value.trim();
    const resp = await fetch(apiBase + '/ai/teams/' + team.id + '/run', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + (accessStore.accessToken || ''),
      },
      body: JSON.stringify(payload),
      signal: ctrl.signal,
    });

    if (!resp.ok) throw new Error(await responseErrorText(resp));

    const ct = resp.headers.get('content-type') || '';
    if (!ct.includes('text/event-stream')) {
      let j: any = null;
      try {
        j = await resp.json();
      } catch {
        /* ignore */
      }
      throw new Error((typeof j?.message === 'string' && j.message) || '服务端未返回流式响应');
    }
    if (!resp.body) throw new Error('当前浏览器不支持流式响应');

    const reader = resp.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';

    const handleBlock = (block: string) => {
      for (const rawLine of block.split('\n')) {
        const line = rawLine.trimStart();
        if (!line.startsWith('data:')) continue;
        const raw = line.slice(5).trim();
        if (!raw || raw === '[DONE]') continue;
        let obj: any;
        try {
          obj = JSON.parse(raw);
        } catch {
          continue;
        }
        handleTeamEvent(obj);
      }
    };

    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        buffer = buffer.replace(/\r/g, '');
        const parts = buffer.split('\n\n');
        buffer = parts.pop() ?? '';
        for (const part of parts) handleBlock(part);
      }
      buffer += decoder.decode();
      buffer = buffer.replace(/\r/g, '').trim();
      if (buffer) handleBlock(buffer);
    } finally {
      try {
        reader.releaseLock();
      } catch {
        /* ignore */
      }
    }

    if (runState.value === 'running') {
      if (runTeamOutcome.value === 'error') runState.value = 'error';
      else if (runTeamOutcome.value === 'success') runState.value = 'done';
      else runState.value = runError.value ? 'error' : 'done';
    }
  } catch (e: unknown) {
    const aborted = (e instanceof Error && e.name === 'AbortError') || ctrl.signal.aborted;
    if (aborted) {
      runState.value = 'cancelled';
      for (const m of runMembers.value) {
        if (m.status === 'running') m.status = 'cancelled';
      }
    } else {
      runState.value = 'error';
      const message = errText(e, '团队运行失败');
      if (!runError.value) runError.value = message;
      for (const m of runMembers.value) {
        if (m.status === 'running') {
          m.status = 'error';
          if (!m.error) m.error = message;
        }
      }
    }
  } finally {
    if (runLatencyMs.value === null) runLatencyMs.value = Date.now() - startedAt;
    if (runAbort === ctrl) runAbort = null;
  }
}

const finalMember = computed(() => {
  const list = runMembers.value;
  return list.length ? list[list.length - 1] : null;
});

onMounted(() => {
  void load();
  void loadTools();
});

onBeforeUnmount(() => {
  runAbort?.abort();
});
</script>

<template>
  <section class="aia-panel" aria-label="团队">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">团队</h2>
        <p class="aia-panel-sub">
          把 1–4 名只读工具成员排成顺序流水线：前一位的结论会交给下一位，便于跨领域联合分析。
        </p>
      </div>
      <div class="aia-panel-actions">
        <el-button type="primary" size="small" @click="openCreate">新建团队</el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div class="aia-filters">
      <span class="aia-muted aia-small">共 {{ total }} 个团队；含 1–4 名成员，按顺序运行。</span>
    </div>

    <div v-if="error" class="aia-error" role="alert">
      <span>{{ error }}</span>
      <el-button size="small" @click="load">重试</el-button>
    </div>

    <div class="aia-table-wrap">
      <el-table v-loading="loading" :data="rows" size="small" row-key="id" style="width: 100%">
        <el-table-column label="团队" min-width="230">
          <template #default="{ row }">
            <div class="aia-cell-title">
              {{ row.name }}
              <el-tag v-if="isBuiltin(row)" size="small" type="info" effect="plain">内置</el-tag>
              <el-tag v-if="!canEdit(row)" size="small" type="warning" effect="plain">只读</el-tag>
            </div>
            <div class="aia-cell-sub aia-clamp">{{ row.description || '（无描述）' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="成员（顺序执行）" min-width="260">
          <template #default="{ row }">
            <div class="aia-tag-list">
              <el-tag v-for="(m, i) in membersOf(row)" :key="i" size="small" type="info" effect="plain">
                {{ i + 1 }}. {{ m.name }}<span v-if="m.role"> · {{ m.role }}</span>
              </el-tag>
              <span v-if="!membersOf(row).length" class="aia-muted">—</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="150">
          <template #default="{ row }">{{ fmtTime(row.updateTime || row.createTime) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openRun(row)">运行</el-button>
            <el-button link type="primary" size="small" :disabled="!canEdit(row)" @click="openEdit(row)">
              编辑
            </el-button>
            <el-button
              v-if="!isBuiltin(row) && canEdit(row)"
              link
              type="danger"
              size="small"
              :loading="deletingId === row.id"
              @click="removeTeam(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div v-if="!loading" class="aia-empty">
            <div class="aia-empty-title">暂无团队</div>
            <div class="aia-small">点击「新建团队」编排一组只读工具成员，顺序运行共享上下文。</div>
          </div>
        </template>
      </el-table>
    </div>

    <el-dialog
      modal-class="aia-dialog-overlay"
      v-model="dialogOpen"
      :title="editingId === null ? '新建团队' : '编辑团队 ' + (editingRow?.name || '#' + editingId)"
      width="min(900px, 96vw)"
      top="4vh"
      destroy-on-close
      :close-on-click-modal="false"
    >
      <div v-if="toolsError" class="aia-error" role="alert">
        <span>{{ toolsError }}</span>
        <el-button size="small" @click="loadTools">重试</el-button>
      </div>
      <el-form label-position="top" @submit.prevent>
        <div class="aia-form-grid">
          <el-form-item label="团队名称" required>
            <el-input v-model="form.name" maxlength="80" placeholder="例如：经营×运维联合巡检" />
          </el-form-item>
          <el-form-item label="启用">
            <el-switch v-model="form.enabled" active-text="启用" inactive-text="禁用" />
          </el-form-item>
        </div>
        <el-form-item label="描述（可选）">
          <el-input v-model="form.description" maxlength="500" placeholder="一句话说明团队的用途" />
        </el-form-item>
        <el-form-item label="团队指令（可选）">
          <el-input
            v-model="form.instructions"
            type="textarea"
            :autosize="{ minRows: 2, maxRows: 6 }"
            placeholder="会注入每一位成员的指令中"
          />
        </el-form-item>

        <div class="aia-section-title" style="margin-top: 4px">
          成员（{{ form.members.length }}/4，按列表顺序执行）
        </div>
        <div class="aia-inline-list">
          <div v-for="(m, i) in form.members" :key="i" class="aia-member-editor">
            <div class="aia-member-editor-head">
              <span class="aia-member-editor-title">成员 {{ i + 1 }}</span>
              <el-button
                link
                type="danger"
                size="small"
                :disabled="form.members.length <= 1 || saving"
                @click="removeMember(i)"
              >
                移除
              </el-button>
            </div>
            <div class="aia-form-grid">
              <el-form-item label="成员名称" required>
                <el-input v-model="m.name" maxlength="60" placeholder="例如：经营分析师" />
              </el-form-item>
              <el-form-item label="角色" required>
                <el-input v-model="m.role" maxlength="60" placeholder="例如：财务分析师" />
              </el-form-item>
            </div>
            <el-form-item label="成员指令（可选）">
              <el-input
                v-model="m.instructions"
                type="textarea"
                :autosize="{ minRows: 2, maxRows: 6 }"
                placeholder="这位成员要完成什么、输出什么格式"
              />
            </el-form-item>
            <el-form-item label="只读工具">
              <details style="width: 100%">
                <summary class="aia-small aia-muted" style="cursor: pointer">
                  已选 {{ m.allowedTools.length }} 个 · 点击展开选择（只允许只读工具）
                </summary>
                <div v-if="toolsLoading && !tools.length" class="aia-small aia-muted" style="padding: 6px 0">
                  正在加载可用工具…
                </div>
                <el-checkbox-group v-else v-model="m.allowedTools" class="aia-team-tools-grid">
                  <el-checkbox v-for="t in toolOptionsFor(m)" :key="t.name" :value="t.name">
                    <span class="aia-mono">{{ t.name }}</span>
                    <span class="aia-small aia-muted"> · {{ t.title }}</span>
                    <el-tag v-if="t.requiresSuperuser" size="small" type="warning" effect="plain">需超管</el-tag>
                    <el-tag v-if="t.missing" size="small" type="danger" effect="plain">当前不可用</el-tag>
                  </el-checkbox>
                </el-checkbox-group>
                <div v-if="!toolsLoading && !readTools.length" class="aia-small aia-muted">
                  暂无可用的只读工具。
                </div>
              </details>
            </el-form-item>
          </div>
        </div>

        <div class="aia-panel-actions" style="justify-content: flex-start; margin-top: 8px">
          <el-button size="small" :disabled="form.members.length >= 4 || saving" @click="addMember">
            添加成员
          </el-button>
          <span class="aia-small aia-muted">
            最多 4 名成员；成员只能使用只读工具，写操作工具不可选择。
          </span>
        </div>
      </el-form>
      <template #footer>
        <div class="aia-dialog-footer">
          <el-button :disabled="saving" @click="dialogOpen = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveTeam">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog
      modal-class="aia-dialog-overlay"
      v-model="runOpen"
      :title="'团队运行 · ' + (runTeam?.name || '')"
      width="min(980px, 96vw)"
      top="4vh"
      destroy-on-close
      :close-on-click-modal="false"
      :before-close="beforeRunClose"
    >
      <div class="aia-run-console">
        <div v-if="runTeam?.instructions" class="aia-notice">
          <b>团队指令：</b>{{ runTeam.instructions }}
        </div>
        <el-form label-position="top" @submit.prevent>
          <el-form-item label="运行内容" required>
            <el-input
              v-model="runContent"
              type="textarea"
              :autosize="{ minRows: 2, maxRows: 6 }"
              :disabled="isStreaming"
              placeholder="输入交给团队依次处理的问题或任务"
            />
          </el-form-item>
          <el-form-item label="模型（可选）">
            <el-input
              v-model="runModel"
              :disabled="isStreaming"
              placeholder="留空使用默认模型"
              style="max-width: 360px"
            />
          </el-form-item>
        </el-form>
        <div class="aia-panel-actions">
          <el-button type="primary" size="small" :loading="isStreaming" @click="startRun">
            开始运行
          </el-button>
          <el-button v-if="isStreaming" size="small" @click="stopRun">停止</el-button>
          <span v-if="runConversationId" class="aia-small aia-muted">会话 #{{ runConversationId }}</span>
          <span v-if="runLatencyMs !== null" class="aia-small aia-muted">
            耗时 {{ fmtDuration(runLatencyMs) }}
          </span>
          <el-tag size="small" :type="teamStateMeta(runState).type">{{ teamStateMeta(runState).label }}</el-tag>
        </div>

        <div v-if="runError" class="aia-error" role="alert">{{ runError }}</div>

        <div v-if="runState !== 'idle' || runMembers.length" ref="teamRunBox" class="team-run-stream">
          <div class="aia-team-flow" style="margin-bottom: 8px">
            <span
              v-for="m in runMembers"
              :key="m.index"
              class="aia-team-flow-step"
              :class="{
                'is-running': m.status === 'running',
                'is-done': m.status === 'done',
                'is-error': m.status === 'error',
              }"
            >
              {{ m.name }}
            </span>
          </div>

          <div class="aia-inline-list">
            <div
              v-for="(m, mi) in runMembers"
              :key="m.index"
              class="aia-member-run"
              :class="{ 'is-running': m.status === 'running', 'is-error': m.status === 'error' }"
            >
              <div class="aia-member-head">
                <span class="aia-member-name">{{ mi + 1 }}. {{ m.name }}</span>
                <span v-if="m.role" class="aia-small aia-muted">{{ m.role }}</span>
                <el-tag size="small" :type="memberStateMeta(m.status).type">
                  {{ memberStateMeta(m.status).label }}
                </el-tag>
                <span v-if="m.runId" class="aia-small aia-muted">运行 #{{ m.runId }}</span>
              </div>
              <div class="aia-member-content">
                {{ m.content || (m.status === 'running' ? '正在生成…' : m.status === 'pending' ? '等待前一位成员完成…' : '（暂无输出）') }}
              </div>
              <div v-if="m.error" class="aia-error" role="alert" style="margin-top: 6px">{{ m.error }}</div>

              <details v-if="m.tools.length" style="margin-top: 8px">
                <summary class="aia-small aia-muted" style="cursor: pointer">
                  工具步骤（{{ m.tools.length }}）
                </summary>
                <div class="aia-inline-list" style="margin-top: 6px">
                  <div v-for="t in m.tools" :key="String(t.id)" class="aia-step-card">
                    <div class="aia-step-head">
                      <span class="aia-step-name">{{ t.title || t.name }}</span>
                      <el-tag size="small" :type="toolStateType(t)" effect="plain">
                        {{ toolStateText(t) }}
                      </el-tag>
                      <span class="aia-step-meta">
                        <span class="aia-mono">{{ t.name }}</span> · {{ fmtDuration(t.durationMs) }}
                      </span>
                    </div>
                    <div class="aia-step-body">
                      <div v-if="t.error" class="aia-error">{{ t.error }}</div>
                      <details v-if="t.args !== undefined">
                        <summary>参数</summary>
                        <pre class="aia-pre">{{ prettyValue(t.args, 4000) }}</pre>
                      </details>
                      <details v-if="t.result">
                        <summary>结果</summary>
                        <pre class="aia-pre">{{ t.result }}</pre>
                      </details>
                      <div v-if="citationsOfStep(t).length" class="aia-citations">
                        <div class="aia-citations-title">引用来源</div>
                        <div class="aia-citation-list">
                          <span v-for="(c, ci) in citationsOfStep(t)" :key="ci" class="aia-citation">
                            {{ c.title || c.source || ('知识 #' + (c.docId ?? '')) }}
                          </span>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </details>
            </div>
          </div>

          <div v-if="runState === 'done' && finalMember" class="aia-team-final" style="margin-top: 10px">
            <div class="aia-section-title">最终结果 · {{ finalMember.name }}</div>
            <div class="aia-member-content" style="margin-top: 0">
              {{ finalMember.content || '（最后一位成员没有输出内容）' }}
            </div>
          </div>
        </div>
        <div v-else class="aia-empty">
          <div class="aia-empty-title">等待运行</div>
          <div class="aia-small">填写运行内容并点击「开始运行」，将按成员顺序流式展示过程与最终结果。</div>
        </div>
      </div>
    </el-dialog>
  </section>
</template>

<style scoped>
.aia-team-tools-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 2px 14px;
  width: 100%;
  max-height: 190px;
  padding: 8px 10px;
  margin-top: 5px;
  overflow-y: auto;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 8px;
}

.aia-team-tools-grid :deep(.el-checkbox) {
  height: auto;
  min-height: 26px;
  margin-right: 0;
  white-space: normal;
}

.aia-team-tools-grid :deep(.el-checkbox__label) {
  white-space: normal;
  line-height: 1.45;
}

.team-run-stream {
  max-height: 52vh;
  padding-right: 2px;
  overflow-y: auto;
}

.aia-run-console {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
</style>
