<script lang="ts" setup>
import { computed, reactive, ref } from 'vue';

import { message } from 'ant-design-vue';

import { useAccess } from '@vben/access';

import { bizApi } from '#/api/biz';
import CrudPage from '#/components/system-table/index.vue';

const { hasAccessByCodes } = useAccess();
const canAssign = computed(() => hasAccessByCodes(['system.role.assign']));

const fields = [
  { key: 'role_name', label: '角色名称', required: true, width: '140px' },
  { key: 'role_code', label: '角色编码', required: true, width: '120px' },
  { key: 'userCount', label: '用户数', showInForm: false, width: '80px' },
  { key: 'permCount', label: '权限数', showInForm: false, width: '80px' },
  { key: 'role_desc', label: '角色描述', type: 'textarea', span: 2 },
  {
    key: 'data_scope',
    label: '数据权限',
    type: 'select',
    options: ['personal', 'team', 'dept', 'department', 'company', 'all'],
    labelMap: {
      personal: '仅本人',
      team: '本团队',
      dept: '本部门',
      department: '本部门',
      company: '全公司',
      all: '全部',
    },
    defaultValue: 'personal',
    width: '100px',
  },
  { key: 'status', label: '状态', type: 'number', defaultValue: 1, width: '70px' },
];

// ---------------- 角色下的用户 ----------------
const showUsers = ref(false);
const roleUsers = ref<any[]>([]);

async function openUsers(role: any) {
  currentRole.value = role;
  roleUsers.value = await bizApi.roleUsers(role.id);
  showUsers.value = true;
}

// ---------------- 权限树 ----------------
const showPerm = ref(false);
const currentRole = ref<any>(null);
const tree = ref<any[]>([]);
const checked = reactive<Record<string, boolean>>({});
const expanded = reactive<Record<string, boolean>>({});
const keyword = ref('');
const saving = ref(false);

const leafCodes = computed(() => {
  const out: string[] = [];
  for (const m of tree.value) for (const p of m.children || []) for (const b of p.children || []) out.push(b.code);
  return out;
});

const selectedCount = computed(() => Object.values(checked).filter(Boolean).length);

function filteredTree() {
  const kw = keyword.value.trim();
  if (!kw) return tree.value;
  return tree.value
    .map((m) => ({
      ...m,
      children: (m.children || []).filter(
        (p: any) => p.name.includes(kw) || p.code.includes(kw) || m.name.includes(kw),
      ),
    }))
    .filter((m) => m.children.length > 0 || m.name.includes(kw));
}

async function openPerm(role: any) {
  currentRole.value = role;
  showPerm.value = true;
  if (!tree.value.length) tree.value = await bizApi.permissionTree();
  for (const k of Object.keys(checked)) delete checked[k];
  const res = await bizApi.rolePermissions(role.id);
  for (const c of res.codes || []) checked[c] = true;
  for (const m of tree.value) expanded[m.code] = true;
}

function togglePage(page: any, val: boolean) {
  for (const b of page.children || []) checked[b.code] = val;
}

function pageState(page: any): 'all' | 'none' | 'part' {
  const list = page.children || [];
  const n = list.filter((b: any) => checked[b.code]).length;
  if (n === 0) return 'none';
  if (n === list.length) return 'all';
  return 'part';
}

function toggleModule(mod: any, val: boolean) {
  for (const p of mod.children || []) togglePage(p, val);
}

function moduleState(mod: any): 'all' | 'none' | 'part' {
  const pages = mod.children || [];
  const total = pages.reduce((s: number, p: any) => s + (p.children?.length || 0), 0);
  const n = pages.reduce(
    (s: number, p: any) => s + (p.children || []).filter((b: any) => checked[b.code]).length,
    0,
  );
  if (n === 0) return 'none';
  if (n === total) return 'all';
  return 'part';
}

function selectAll(val: boolean) {
  for (const c of leafCodes.value) checked[c] = val;
}

async function savePerm() {
  saving.value = true;
  try {
    const codes = Object.entries(checked)
      .filter(([, v]) => v)
      .map(([k]) => k);
    await bizApi.saveRolePermissions(currentRole.value.id, codes);
    message.success(`已保存 ${codes.length} 项权限`);
    showPerm.value = false;
  } catch (e: any) {
    message.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div class="h-full">
    <CrudPage
      title="角色管理"
      prefix="admin"
      entity="roles"
      perm-page="system.role"
      :fields="fields"
      :page-size="15"
    >
      <template #row-extra="{ row }">
        <button v-if="canAssign" class="mr-2 text-purple-600" @click="openPerm(row)">
          授权
        </button>
        <button class="mr-2 text-blue-600" @click="openUsers(row)">
          用户 {{ row.userCount ?? 0 }}
        </button>
      </template>
    </CrudPage>

    <!-- 权限树弹层 -->
    <div
      v-if="showPerm"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
      @click.self="showPerm = false"
    >
      <div class="flex max-h-[88vh] w-[860px] flex-col rounded-lg bg-white dark:bg-gray-900">
        <div class="flex items-center justify-between border-b p-4 dark:border-gray-700">
          <div>
            <h3 class="text-base font-medium">
              分配权限 · {{ currentRole?.role_name }}
              <span class="ml-2 text-xs text-gray-400">{{ currentRole?.role_code }}</span>
            </h3>
            <p class="mt-1 text-xs text-gray-400">
              勾选到「按钮」即为最小粒度；未勾选的按钮在页面上不会出现，后端也会拒绝。
            </p>
          </div>
          <button class="text-gray-400" @click="showPerm = false">✕</button>
        </div>

        <div class="flex flex-wrap items-center gap-2 border-b p-3 dark:border-gray-700">
          <input
            v-model="keyword"
            class="w-48 rounded border bg-transparent px-2 py-1 text-xs dark:border-gray-600"
            placeholder="搜索页面 / 权限码"
          />
          <button class="rounded border px-2 py-1 text-xs dark:border-gray-600" @click="selectAll(true)">
            全选
          </button>
          <button class="rounded border px-2 py-1 text-xs dark:border-gray-600" @click="selectAll(false)">
            清空
          </button>
          <span class="ml-auto text-xs text-gray-500">
            已选 <b class="text-primary">{{ selectedCount }}</b> / {{ leafCodes.length }} 项
          </span>
        </div>

        <div class="min-h-0 flex-1 overflow-auto p-4">
          <div v-for="m in filteredTree()" :key="m.code" class="mb-3">
            <label class="mb-1 flex cursor-pointer items-center gap-2 text-sm font-medium">
              <input
                type="checkbox"
                :checked="moduleState(m) === 'all'"
                :indeterminate.prop="moduleState(m) === 'part'"
                @change="toggleModule(m, ($event.target as HTMLInputElement).checked)"
              />
              {{ m.name }}
              <span class="text-xs font-normal text-gray-400">{{ m.code }}</span>
            </label>

            <div class="ml-6 space-y-2">
              <div v-for="p in m.children" :key="p.code">
                <label class="flex cursor-pointer items-center gap-2 text-xs">
                  <input
                    type="checkbox"
                    :checked="pageState(p) === 'all'"
                    :indeterminate.prop="pageState(p) === 'part'"
                    @change="togglePage(p, ($event.target as HTMLInputElement).checked)"
                  />
                  <span class="text-[13px]">{{ p.name }}</span>
                  <span class="text-gray-400">{{ p.code }}.*</span>
                </label>
                <div class="ml-6 mt-1 flex flex-wrap gap-3">
                  <label
                    v-for="b in p.children"
                    :key="b.code"
                    class="flex cursor-pointer items-center gap-1 text-xs text-gray-600 dark:text-gray-300"
                  >
                    <input v-model="checked[b.code]" type="checkbox" />
                    {{ b.name }}
                  </label>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="flex justify-end gap-2 border-t p-3 dark:border-gray-700">
          <button class="rounded border px-4 py-1.5 text-sm dark:border-gray-600" @click="showPerm = false">
            取消
          </button>
          <button
            class="rounded bg-primary px-4 py-1.5 text-sm text-white disabled:opacity-50"
            :disabled="saving"
            @click="savePerm"
          >
            {{ saving ? '保存中…' : '保存权限' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 角色下的用户 -->
    <div
      v-if="showUsers"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
      @click.self="showUsers = false"
    >
      <div class="w-[560px] rounded-lg bg-white p-4 dark:bg-gray-900">
        <div class="mb-3 flex items-center justify-between">
          <h3 class="text-base font-medium">
            角色「{{ currentRole?.role_name }}」下的用户
            <span class="text-xs text-gray-400">共 {{ roleUsers.length }} 人</span>
          </h3>
          <button class="text-gray-400" @click="showUsers = false">✕</button>
        </div>
        <table class="w-full text-xs">
          <thead class="text-left text-gray-500">
            <tr>
              <th class="py-2">账号</th>
              <th>姓名</th>
              <th>邮箱</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="u in roleUsers" :key="u.id" class="border-t dark:border-gray-800">
              <td class="py-1.5">{{ u.username }}</td>
              <td>{{ u.realName }}</td>
              <td class="text-gray-500">{{ u.email || '-' }}</td>
              <td>{{ u.status === 1 ? '启用' : '停用' }}</td>
            </tr>
            <tr v-if="!roleUsers.length">
              <td colspan="4" class="py-6 text-center text-gray-400">该角色下还没有用户</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
