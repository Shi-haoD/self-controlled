<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue';

import { useUserStore } from '@vben/stores';

import { ElMessage, ElMessageBox } from 'element-plus';

import {
  aiPlatformApi,
  type AiSkill,
  type AiSkillPackage,
  type AiSkillPackagePayload,
} from '#/api/ai/platform';

import { asItems, asTotal, boolOf, errText, fmtTime } from './utils';

defineOptions({ name: 'AiAgentSkillPackagesPanel' });

const userStore = useUserStore();
const isAdmin = computed(() => {
  const roles = userStore.userInfo?.roles;
  return Array.isArray(roles) && roles.includes('admin');
});

const loading = ref(false);
const error = ref('');
const rows = ref<AiSkillPackage[]>([]);
const skills = ref<AiSkill[]>([]);
const total = ref(0);
const includeDisabled = ref(true);
const togglingId = ref<number | null>(null);
const deletingId = ref<number | null>(null);

function isEnabled(pkg: AiSkillPackage): boolean {
  return boolOf(pkg.enabled);
}

function memberCount(pkg: AiSkillPackage): number {
  return pkg.skills?.length ?? pkg.skillIds?.length ?? 0;
}

function toolsOf(pkg: AiSkillPackage): string[] {
  const value = pkg.allowedTools;
  return Array.isArray(value) ? value.map((t) => String(t)).filter(Boolean) : [];
}

function memberTitle(skill: { code?: string; id?: number; title?: string }): string {
  return skill.title || skill.code || (skill.id !== undefined ? '技能 #' + skill.id : '未命名技能');
}

function skillLabel(skill: AiSkill): string {
  return (skill.title || skill.code || '技能 #' + skill.id) + (skill.enabled ? '' : '（已停用）');
}

async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    const [pkgRes, skillRes] = await Promise.all([
      aiPlatformApi.listSkillPackages({ includeDisabled: includeDisabled.value ? 1 : 0 }),
      aiPlatformApi.listSkills({ includeDisabled: 1 }),
    ]);
    rows.value = asItems(pkgRes);
    total.value = asTotal(pkgRes, rows.value.length);
    skills.value = asItems<AiSkill>(skillRes);
  } catch (e: unknown) {
    error.value = errText(e, '加载技能包失败');
    rows.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

async function toggleEnabled(row: AiSkillPackage, value: unknown) {
  if (togglingId.value !== null) return;
  togglingId.value = row.id;
  try {
    await aiPlatformApi.updateSkillPackage(row.id, { enabled: boolOf(value) });
    ElMessage.success(boolOf(value) ? '技能包已启用' : '技能包已停用');
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '更新技能包状态失败'));
  } finally {
    togglingId.value = null;
  }
}

// ---- 新建 / 编辑（有序成员） ----
const dialogOpen = ref(false);
const editingId = ref<number | null>(null);
const editingRow = ref<AiSkillPackage | null>(null);
const saving = ref(false);
const pendingSkillId = ref<null | number>(null);
const form = reactive({
  name: '',
  code: '',
  description: '',
  enabled: true,
  skillIds: [] as number[],
});

const addableSkills = computed(() =>
  skills.value.filter((skill) => !form.skillIds.includes(skill.id)),
);

function resetForm() {
  form.name = '';
  form.code = '';
  form.description = '';
  form.enabled = true;
  form.skillIds = [];
  pendingSkillId.value = null;
}

function openCreate() {
  editingId.value = null;
  editingRow.value = null;
  resetForm();
  dialogOpen.value = true;
}

function openEdit(row: AiSkillPackage) {
  editingId.value = row.id;
  editingRow.value = row;
  resetForm();
  form.name = row.name || '';
  form.description = row.description || '';
  form.enabled = isEnabled(row);
  form.skillIds =
    row.skillIds?.length
      ? [...row.skillIds]
      : (row.skills || []).map((skill) => skill.id);
  dialogOpen.value = true;
}

function addMember() {
  const id = pendingSkillId.value;
  if (id === null || id === undefined) {
    ElMessage.warning('请先选择要加入的技能');
    return;
  }
  if (form.skillIds.includes(id)) return;
  form.skillIds.push(id);
  pendingSkillId.value = null;
}

function removeMember(index: number) {
  form.skillIds.splice(index, 1);
}

function moveMember(index: number, delta: -1 | 1) {
  const next = index + delta;
  if (next < 0 || next >= form.skillIds.length) return;
  const list = [...form.skillIds];
  const current = list[index];
  if (current === undefined) return;
  list[index] = list[next] as number;
  list[next] = current;
  form.skillIds = list;
}

async function savePackage() {
  if (saving.value) return;
  const name = form.name.trim();
  if (!name) {
    ElMessage.warning('请填写技能包名称');
    return;
  }
  const payload: AiSkillPackagePayload = {
    name,
    description: form.description.trim(),
    enabled: form.enabled,
    skillIds: [...form.skillIds],
  };
  saving.value = true;
  try {
    if (editingId.value === null) {
      if (form.code.trim()) payload.code = form.code.trim();
      const created = await aiPlatformApi.createSkillPackage(payload);
      ElMessage.success('技能包已创建' + (created?.id ? ' #' + created.id : ''));
    } else {
      await aiPlatformApi.updateSkillPackage(editingId.value, payload);
      ElMessage.success('技能包已保存，成员顺序已更新');
    }
    dialogOpen.value = false;
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '保存技能包失败'));
  } finally {
    saving.value = false;
  }
}

async function removePackage(row: AiSkillPackage) {
  if (deletingId.value !== null) return;
  try {
    await ElMessageBox.confirm(
      '确定删除技能包「' + (row.name || row.id) + '」？绑定该包的专家会立即移除这项配置，已产生的运行快照不受影响。',
      '删除技能包',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  deletingId.value = row.id;
  try {
    await aiPlatformApi.deleteSkillPackage(row.id);
    ElMessage.success('技能包已删除');
    await load();
  } catch (e: unknown) {
    ElMessage.error(errText(e, '删除技能包失败'));
  } finally {
    deletingId.value = null;
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="aia-panel" aria-label="技能包">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">技能包</h2>
        <p class="aia-panel-sub">
          把多个技能按固定顺序组合为一个可复用的包。专家默认技能由「专家 → 查看能力 → 配置技能」绑定；技能包本身不改写技能指令，实际生效范围还会按当前账号权限、启用状态和运行环境过滤。
        </p>
      </div>
      <div class="aia-panel-actions">
        <el-button v-if="isAdmin" type="primary" size="small" @click="openCreate">
          新建技能包
        </el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div class="aia-filters">
      <el-checkbox v-if="isAdmin" v-model="includeDisabled" size="small" @change="load">
        显示已禁用
      </el-checkbox>
      <span class="aia-muted aia-small">共 {{ total }} 个技能包</span>
    </div>

    <div v-if="error" class="aia-error" role="alert">
      <span>{{ error }}</span>
      <el-button size="small" @click="load">重试</el-button>
    </div>

    <div class="aia-table-wrap">
      <el-table v-loading="loading" :data="rows" size="small" row-key="id" style="width: 100%">
        <el-table-column label="技能包" min-width="240">
          <template #default="{ row }">
            <div class="aia-cell-title">
              {{ row.name || '未命名技能包' }}
              <el-tag v-if="!isEnabled(row)" size="small" type="info" effect="dark">未启用</el-tag>
            </div>
            <div class="aia-cell-sub">#{{ row.id }}<span v-if="row.code"> · {{ row.code }}</span></div>
            <div class="aia-cell-sub aia-clamp">{{ row.description || '（无描述）' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="有序成员" min-width="300">
          <template #default="{ row }">
            <ol v-if="row.skills?.length" class="aia-pkg-members">
              <li v-for="(member, i) in row.skills" :key="member.id">
                <span class="aia-pkg-index">{{ i + 1 }}</span>
                <span>{{ memberTitle(member) }}</span>
                <el-tag v-if="member.enabled === false" size="small" type="info" effect="plain">已停用</el-tag>
              </li>
            </ol>
            <span v-else class="aia-muted">未选择技能</span>
            <div class="aia-cell-sub">成员 {{ memberCount(row) }} 项 · 成员按顺序去重合并</div>
          </template>
        </el-table-column>
        <el-table-column label="合并工具" min-width="190">
          <template #default="{ row }">
            <div v-if="toolsOf(row).length" class="aia-tag-list">
              <el-tag v-for="t in toolsOf(row).slice(0, 4)" :key="t" size="small" type="info" effect="plain">{{ t }}</el-tag>
              <span v-if="toolsOf(row).length > 4" class="aia-small aia-muted">+{{ toolsOf(row).length - 4 }}</span>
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
                :disabled="!isAdmin || (togglingId !== null && togglingId !== row.id)"
                @change="toggleEnabled(row, $event)"
              />
              <span v-if="!isEnabled(row)" class="aia-skill-state-note">未启用</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="150">
          <template #default="{ row }">{{ fmtTime(row.updateTime || row.createTime) }}</template>
        </el-table-column>
        <el-table-column v-if="isAdmin" label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button
              link
              type="danger"
              size="small"
              :loading="deletingId === row.id"
              @click="removePackage(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div v-if="!loading" class="aia-empty">
            <div class="aia-empty-title">暂无技能包</div>
            <div class="aia-small">点击「新建技能包」组合有序的技能成员。</div>
          </div>
        </template>
      </el-table>
    </div>

    <el-dialog
      v-model="dialogOpen"
      modal-class="aia-dialog-overlay"
      :title="editingId === null ? '新建技能包' : '编辑技能包 ' + (editingRow?.name || '#' + editingId)"
      width="min(760px, 96vw)"
      destroy-on-close
    >
      <el-form label-position="top" @submit.prevent>
        <div class="aia-form-grid">
          <el-form-item label="技能包名称" required>
            <el-input v-model="form.name" maxlength="200" placeholder="例如：运营数据周报" />
          </el-form-item>
          <el-form-item v-if="editingId === null" label="技能包编码（可选）">
            <el-input v-model="form.code" maxlength="80" placeholder="留空由后端生成，例如 weekly_ops" />
          </el-form-item>
        </div>
        <el-form-item label="描述（可选）">
          <el-input v-model="form.description" maxlength="2000" placeholder="一句话说明这个技能包解决什么问题" />
        </el-form-item>
        <el-form-item label="成员技能（有序，可重复操作调整顺序）">
          <div style="width: 100%">
            <div class="aia-pkg-add-row">
              <el-select
                v-model="pendingSkillId"
                filterable
                clearable
                placeholder="选择要加入的技能"
                style="flex: 1"
              >
                <el-option
                  v-for="skill in addableSkills"
                  :key="skill.id"
                  :label="skillLabel(skill)"
                  :value="skill.id"
                />
              </el-select>
              <el-button :disabled="pendingSkillId === null" @click="addMember">添加成员</el-button>
            </div>
            <p class="aia-form-tip">
              当前已选 {{ form.skillIds.length }} 个技能；保存时保留此顺序。没有合适的技能时请先到「技能」中创建。
            </p>
            <ol v-if="form.skillIds.length" class="aia-pkg-edit-list">
              <li v-for="(skillId, i) in form.skillIds" :key="skillId">
                <span class="aia-pkg-index">{{ i + 1 }}</span>
                <span class="aia-pkg-edit-name">
                  {{ memberTitle(skills.find((skill) => skill.id === skillId) || { id: skillId }) }}
                </span>
                <el-button size="small" link :disabled="i === 0" @click="moveMember(i, -1)">上移</el-button>
                <el-button size="small" link :disabled="i === form.skillIds.length - 1" @click="moveMember(i, 1)">下移</el-button>
                <el-button size="small" link type="danger" @click="removeMember(i)">移除</el-button>
              </li>
            </ol>
            <div v-else class="aia-small aia-muted">还没有成员技能。</div>
          </div>
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.enabled" active-text="启用" inactive-text="禁用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="aia-dialog-footer">
          <el-button :disabled="saving" @click="dialogOpen = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="savePackage">保存</el-button>
        </div>
      </template>
    </el-dialog>
  </section>
</template>

<style scoped>
.aia-pkg-members {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
}
.aia-pkg-members li {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.aia-pkg-index {
  display: inline-flex;
  width: 18px;
  height: 18px;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: var(--el-fill-color-light, #f5f7fa);
  font-size: 11px;
  color: var(--el-text-color-secondary, #909399);
}
.aia-pkg-add-row {
  display: flex;
  gap: 8px;
  align-items: center;
}
.aia-pkg-edit-list {
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 8px;
}
.aia-pkg-edit-list li {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 8px;
  border-bottom: 1px solid var(--el-border-color-lighter, #ebeef5);
}
.aia-pkg-edit-list li:last-child {
  border-bottom: 0;
}
.aia-pkg-edit-name {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
</style>