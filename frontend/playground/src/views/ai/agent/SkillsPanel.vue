<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue';

import { useUserStore } from '@vben/stores';

import { ElMessage, ElMessageBox } from 'element-plus';

import {
  aiPlatformApi,
  type AiAgentTool,
  type AiSkill,
  type AiSkillPayload,
  type AiSkillVersion,
} from '#/api/ai/platform';

import {
  asItems,
  asTotal,
  boolOf,
  errText,
  fmtTime,
  isSkillUsable,
  skillAdapterKind,
  skillAdapterLabel,
  skillAdapterTagType,
  skillLimitations,
  skillOriginLabel,
  toTagArray,
} from './utils';

defineOptions({ name: 'AiAgentSkillsPanel' });

const loading = ref(false);
const error = ref('');
const rows = ref<AiSkill[]>([]);
const total = ref(0);
const includeDisabled = ref(true);
const deletingId = ref<number | null>(null);
const togglingId = ref<number | null>(null);

const userStore = useUserStore();
const isAdmin = computed(() => {
  const roles = userStore.userInfo?.roles;
  return Array.isArray(roles) && roles.includes('admin');
});

async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    const res = await aiPlatformApi.listSkills({ includeDisabled: includeDisabled.value ? 1 : 0 });
    rows.value = asItems(res);
    total.value = asTotal(res, rows.value.length);
  } catch (e: unknown) {
    error.value = errText(e, '加载技能失败');
    rows.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

function toolsOf(skill: AiSkill | AiSkillVersion): string[] {
  const value = (skill as { allowedTools?: unknown }).allowedTools;
  if (Array.isArray(value)) return value.map((v) => String(v));
  if (typeof value === 'string' && value) return toTagArray(value);
  return [];
}

function isBuiltin(skill: AiSkill): boolean {
  return boolOf(skill.builtin);
}

function isShared(skill: AiSkill): boolean {
  // 新接口返回 shared；旧接口用 builtin 表示共享技能，保留兜底。
  return boolOf(skill.shared ?? skill.builtin);
}

function isEditable(skill: AiSkill): boolean {
  return skill.editable !== false;
}

function isEnabled(skill: AiSkill): boolean {
  return boolOf(skill.enabled);
}

function skillSourceLine(skill: AiSkill): string {
  const parts: string[] = [];
  const origin = skillOriginLabel(skill.origin);
  if (origin) parts.push(origin);
  if (skill.sourceSlug) parts.push(skill.sourceSlug);
  if (skill.sourceVersion) {
    const version = String(skill.sourceVersion).trim();
    if (version) parts.push(/^v/i.test(version) ? version : 'v' + version);
  }
  if (skill.sourceLicense) parts.push(skill.sourceLicense);
  return parts.join(' · ');
}

function shortHash(hash?: null | string): string {
  const value = typeof hash === 'string' ? hash.trim() : '';
  if (!value) return '';
  return value.length > 16 ? value.slice(0, 12) + '…' : value;
}

// ---- 工具清单 ----
const tools = ref<AiAgentTool[]>([]);
const toolsLoading = ref(false);
const toolsError = ref('');
const toolsLoaded = ref(false);

async function loadTools() {
  if (toolsLoading.value) return;
  toolsLoading.value = true;
  toolsError.value = '';
  try {
    const res = await aiPlatformApi.getAgentTools();
    tools.value = Array.isArray(res) ? res : asItems<AiAgentTool>(res);
    toolsLoaded.value = true;
  } catch (e: unknown) {
    toolsError.value = errText(e, '加载可用工具失败');
  } finally {
    toolsLoading.value = false;
  }
}

// ---- 新建 / 编辑 ----
const dialogOpen = ref(false);
const editingId = ref<number | null>(null);
const editingRow = ref<AiSkill | null>(null);
const saving = ref(false);
const form = reactive({
  title: '',
  description: '',
  instructions: '',
  allowedTools: [] as string[],
  code: '',
  shared: false,
  enabled: true,
});

function resetForm() {
  form.title = '';
  form.description = '';
  form.instructions = '';
  form.allowedTools = [];
  form.code = '';
  form.shared = false;
  form.enabled = true;
}

function openCreate() {
  editingId.value = null;
  editingRow.value = null;
  resetForm();
  dialogOpen.value = true;
  if (!toolsLoaded.value) void loadTools();
}

function openEdit(row: AiSkill) {
  editingId.value = row.id;
  editingRow.value = row;
  form.title = row.title || '';
  form.description = row.description || '';
  form.instructions = row.instructions || '';
  form.allowedTools = toolsOf(row);
  form.code = row.code || '';
  form.shared = isShared(row);
  form.enabled = isEnabled(row);
  dialogOpen.value = true;
  if (!toolsLoaded.value) void loadTools();
}

async function saveSkill() {
  if (saving.value) return;
  const title = form.title.trim();
  const instructions = form.instructions.trim();
  if (!title) {
    ElMessage.warning('请填写技能名称');
    return;
  }
  if (!instructions) {
    ElMessage.warning('请填写技能说明（instructions）');
    return;
  }
  const payload: AiSkillPayload = {
    title,
    description: form.description.trim(),
    instructions,
    allowedTools: [...form.allowedTools],
  };
  saving.value = true;
  try {
    if (editingId.value === null) {
      payload.code = form.code.trim() || undefined;
      if (isAdmin.value) payload.shared = form.shared;
      payload.enabled = form.enabled;
      const created = await aiPlatformApi.createSkill(payload);
      ElMessage.success('技能已创建' + (created?.id ? ' #' + created.id : ''));
    } else {
      payload.enabled = form.enabled;
      // 仅在管理员实际改动共享状态时回传 shared，避免后端按旧 shared=false 改写 owner_id。
      if (
        isAdmin.value &&
        editingRow.value &&
        form.shared !== isShared(editingRow.value)
      ) {
        payload.shared = form.shared;
      }
      await aiPlatformApi.updateSkill(editingId.value, payload);
      ElMessage.success('技能已更新，并生成新版本快照');
    }
    dialogOpen.value = false;
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '保存技能失败'));
  } finally {
    saving.value = false;
  }
}

async function removeSkill(row: AiSkill) {
  if (deletingId.value !== null) return;
  if (isBuiltin(row) || !isEditable(row)) {
    ElMessage.warning('内置或只读技能不可删除');
    return;
  }
  try {
    await ElMessageBox.confirm(
      '确定删除技能「' + (row.title || row.id) + '」？删除后不可恢复。',
      '删除技能',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  deletingId.value = row.id;
  try {
    await aiPlatformApi.deleteSkill(row.id);
    ElMessage.success('技能已删除');
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '删除技能失败'));
  } finally {
    deletingId.value = null;
  }
}

async function toggleEnabled(row: AiSkill, value: unknown) {
  if (togglingId.value !== null) return;
  togglingId.value = row.id;
  try {
    await aiPlatformApi.updateSkill(row.id, { enabled: boolOf(value) });
    ElMessage.success(boolOf(value) ? '技能已启用' : '技能已禁用');
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '更新技能状态失败'));
  } finally {
    togglingId.value = null;
  }
}

// ---- 版本 ----
const versionsOpen = ref(false);
const versionsSkill = ref<AiSkill | null>(null);
const versions = ref<AiSkillVersion[]>([]);
const versionsLoading = ref(false);
const versionsError = ref('');

async function fetchVersions() {
  if (!versionsSkill.value) return;
  versionsLoading.value = true;
  versionsError.value = '';
  try {
    const res = await aiPlatformApi.listSkillVersions(versionsSkill.value.id);
    versions.value = asItems(res);
  } catch (e: unknown) {
    versionsError.value = errText(e, '加载版本失败');
    versions.value = [];
  } finally {
    versionsLoading.value = false;
  }
}

function openVersions(row: AiSkill) {
  versionsSkill.value = row;
  versions.value = [];
  versionsError.value = '';
  versionsOpen.value = true;
  void fetchVersions();
}

onMounted(() => {
  void load();
  void loadTools();
});
</script>

<template>
  <section class="aia-panel" aria-label="技能">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">技能</h2>
        <p class="aia-panel-sub">
          技能把固定指令与只读工具组合起来。列表标注适配方式、导入来源与限制；停用的技能仍可查看和管理，但不可选择运行。更新技能会写入新的版本快照，内置技能不可删除。
        </p>
      </div>
      <div class="aia-panel-actions">
        <el-button type="primary" size="small" @click="openCreate">新建技能</el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div class="aia-filters">
      <el-checkbox v-model="includeDisabled" size="small" @change="load">显示已禁用</el-checkbox>
      <span class="aia-muted aia-small">共 {{ total }} 个技能</span>
    </div>

    <div v-if="error" class="aia-error" role="alert">
      <span>{{ error }}</span>
      <el-button size="small" @click="load">重试</el-button>
    </div>

    <div class="aia-table-wrap">
      <el-table v-loading="loading" :data="rows" size="small" row-key="id" style="width: 100%">
        <el-table-column label="技能" min-width="220">
          <template #default="{ row }">
            <div class="aia-cell-title">
              {{ row.title || '未命名技能' }}
              <el-tag v-if="isBuiltin(row)" size="small" type="info" effect="plain">内置</el-tag>
              <el-tag v-if="isShared(row)" size="small" type="success" effect="plain">共享</el-tag>
              <el-tag v-if="!isEditable(row)" size="small" type="warning" effect="plain">只读</el-tag>
              <el-tag v-if="!isEnabled(row)" size="small" type="info" effect="dark">未启用</el-tag>
              <el-tag
                v-if="skillAdapterKind(row) === 'unavailable'"
                size="small"
                type="warning"
                effect="dark"
              >
                不可用
              </el-tag>
            </div>
            <div class="aia-cell-sub">
              #{{ row.id }}<span v-if="row.code"> · {{ row.code }}</span>
            </div>
            <div class="aia-cell-sub aia-clamp">{{ row.description || '（无描述）' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="适配与来源" min-width="220">
          <template #default="{ row }">
            <div class="aia-tag-list">
              <el-tag size="small" effect="plain" :type="skillAdapterTagType(row)">
                {{ skillAdapterLabel(row) || '适配未标注' }}
              </el-tag>
            </div>
            <div v-if="skillSourceLine(row)" class="aia-cell-sub">{{ skillSourceLine(row) }}</div>
            <div v-else class="aia-cell-sub">来源未标注</div>
            <div
              v-if="shortHash(row.sourceHash)"
              class="aia-cell-sub aia-skill-hash"
              :title="'来源哈希：' + row.sourceHash"
            >
              <span class="aia-mono">hash {{ shortHash(row.sourceHash) }}</span>
            </div>
            <div v-if="skillLimitations(row).length" class="aia-cell-sub aia-skill-limit">
              限制：{{ skillLimitations(row).join('；') }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="工具" min-width="170">
          <template #default="{ row }">
            <div v-if="toolsOf(row).length" class="aia-tag-list">
              <el-tag v-for="t in toolsOf(row).slice(0, 4)" :key="t" size="small" type="info" effect="plain">
                {{ t }}
              </el-tag>
              <span v-if="toolsOf(row).length > 4" class="aia-small aia-muted">
                +{{ toolsOf(row).length - 4 }}
              </span>
            </div>
            <span v-else class="aia-muted">无工具</span>
          </template>
        </el-table-column>
        <el-table-column label="版本" width="70" align="center">
          <template #default="{ row }">v{{ row.version ?? 1 }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <div class="aia-skill-state">
              <el-switch
                :model-value="isEnabled(row)"
                size="small"
                :loading="togglingId === row.id"
                :disabled="!isEditable(row) || (togglingId !== null && togglingId !== row.id)"
                @change="toggleEnabled(row, $event)"
              />
              <span v-if="!isEnabled(row)" class="aia-skill-state-note">未启用</span>
              <span v-else-if="!isSkillUsable(row)" class="aia-skill-state-note">不可用</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="150">
          <template #default="{ row }">{{ fmtTime(row.updateTime || row.createTime) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" :disabled="!isEditable(row)" @click="openEdit(row)">
              编辑
            </el-button>
            <el-button link type="primary" size="small" @click="openVersions(row)">版本</el-button>
            <el-button
              v-if="!isBuiltin(row) && isEditable(row)"
              link
              type="danger"
              size="small"
              :loading="deletingId === row.id"
              @click="removeSkill(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div v-if="!loading" class="aia-empty">
            <div class="aia-empty-title">暂无技能</div>
            <div class="aia-small">点击「新建技能」创建，或取消勾选「显示已禁用」查看启用中的技能。</div>
          </div>
        </template>
      </el-table>
    </div>

    <el-dialog
      modal-class="aia-dialog-overlay"
      v-model="dialogOpen"
      :title="editingId === null ? '新建技能' : '编辑技能 ' + (editingRow?.title || '#' + editingId)"
      width="min(760px, 96vw)"
      destroy-on-close
    >
      <el-form label-position="top" @submit.prevent>
        <div class="aia-form-grid">
          <el-form-item label="技能名称" required>
            <el-input v-model="form.title" maxlength="80" placeholder="例如：主机健康巡检" />
          </el-form-item>
          <el-form-item v-if="editingId === null" label="技能编码（可选）">
            <el-input v-model="form.code" maxlength="60" placeholder="留空由后端生成，例如 host_health" />
          </el-form-item>
        </div>
        <el-form-item label="描述（可选）">
          <el-input v-model="form.description" maxlength="500" placeholder="一句话说明这个技能做什么" />
        </el-form-item>
        <el-form-item label="技能说明 instructions" required>
          <el-input
            v-model="form.instructions"
            type="textarea"
            :autosize="{ minRows: 4, maxRows: 10 }"
            placeholder="会作为附加指令注入本次 Agent 运行，说明步骤与输出要求"
          />
        </el-form-item>

        <el-form-item label="可用工具">
          <div style="width: 100%">
            <div v-if="toolsError" class="aia-error" role="alert">
              <span>{{ toolsError }}</span>
              <el-button size="small" @click="loadTools">重试</el-button>
            </div>
            <div v-else-if="toolsLoading && !tools.length" class="aia-small aia-muted">正在加载可用工具…</div>
            <el-checkbox-group v-else v-model="form.allowedTools" class="aia-tool-grid">
              <el-checkbox
                v-for="t in tools"
                :key="t.name"
                :value="t.name"
                class="aia-tool-option"
              >
                <span class="aia-mono">{{ t.name }}</span>
                <el-tag v-if="t.write" size="small" type="danger" effect="plain">写操作</el-tag>
                <el-tag v-if="t.requiresSuperuser" size="small" type="warning" effect="plain">需超级管理员</el-tag>
                <span class="aia-tool-desc">{{ t.title || t.name }}<span v-if="t.description"> — {{ t.description }}</span></span>
              </el-checkbox>
            </el-checkbox-group>
            <div class="aia-form-tip" style="margin: 6px 0 0">
          只能选择当前账号可用的工具；写操作工具被调用前会进入审批。留空（不勾选任何工具）表示该技能不使用工具；如需默认只读工具集，请勾选全部只读工具。
            </div>
          </div>
        </el-form-item>

        <div class="aia-form-grid">
          <el-form-item label="启用">
            <el-switch v-model="form.enabled" active-text="启用" inactive-text="禁用" />
          </el-form-item>
          <el-form-item label="共享">
          <el-checkbox v-if="isAdmin" v-model="form.shared">共享给其他用户（管理员）</el-checkbox>
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <div class="aia-dialog-footer">
          <el-button :disabled="saving" @click="dialogOpen = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveSkill">保存</el-button>
        </div>
      </template>
    </el-dialog>

    <el-drawer
      modal-class="aia-drawer-overlay"
      v-model="versionsOpen"
      :title="'技能版本 · ' + (versionsSkill?.title || '')"
      size="min(760px, 96vw)"
      destroy-on-close
    >
      <div class="aia-run-detail">
        <div v-if="versionsLoading" class="aia-empty">
          <span class="aia-small">正在加载版本历史…</span>
        </div>
        <div v-else-if="versionsError" class="aia-error" role="alert">
          <span>{{ versionsError }}</span>
          <el-button size="small" @click="fetchVersions">重试</el-button>
        </div>
        <template v-else>
          <div v-if="!versions.length" class="aia-empty">
            <div class="aia-empty-title">暂无版本快照</div>
            <div class="aia-small">更新技能后，这里会出现历史版本。</div>
          </div>
          <div v-else class="aia-inline-list">
            <div v-for="v in versions" :key="v.id" class="aia-attempt">
              <div class="aia-step-head">
                <el-tag size="small" type="info" effect="plain">v{{ v.version ?? '—' }}</el-tag>
                <span class="aia-step-name">{{ v.title || versionsSkill?.title || '未命名' }}</span>
                <span class="aia-step-meta">{{ fmtTime(v.createTime) }}</span>
              </div>
              <div v-if="v.description" class="aia-small aia-muted">{{ v.description }}</div>
              <div class="aia-tag-list" style="margin-top: 6px">
                <el-tag v-for="t in toolsOf(v)" :key="t" size="small" type="info" effect="plain">{{ t }}</el-tag>
                <span v-if="!toolsOf(v).length" class="aia-small aia-muted">无工具</span>
              </div>
              <pre class="aia-pre is-plain" style="margin-top: 8px">{{ v.instructions || '（无说明）' }}</pre>
            </div>
          </div>
        </template>
      </div>
    </el-drawer>
  </section>
</template>

<style scoped>
.aia-tool-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 2px 16px;
  width: 100%;
  max-height: 290px;
  padding: 8px 10px;
  overflow-y: auto;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 8px;
}

.aia-tool-option {
  height: auto;
  min-height: 28px;
  margin-right: 0;
  white-space: normal;
  align-items: flex-start;
}

.aia-tool-option :deep(.el-checkbox__label) {
  white-space: normal;
  line-height: 1.5;
}

.aia-tool-desc {
  display: block;
  color: var(--el-text-color-secondary, #909399);
  font-size: 11px;
  line-height: 1.4;
}

.aia-skill-state {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
}

.aia-skill-state-note {
  color: var(--el-text-color-secondary, #909399);
  font-size: 11px;
  line-height: 1.4;
  white-space: nowrap;
}

.aia-skill-hash {
  overflow-wrap: anywhere;
}

.aia-skill-limit {
  line-height: 1.55;
  overflow-wrap: anywhere;
}
</style>
