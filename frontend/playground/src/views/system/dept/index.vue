<script lang="ts" setup>
import { onMounted, ref } from 'vue';

import { bizApi } from '#/api/biz';
import CrudPage from '#/components/system-table/index.vue';

const optionItems = ref<Record<string, Array<{ label: string; value: any }>>>({});

const showMembers = ref(false);
const currentDept = ref<any>(null);
const members = ref<any[]>([]);

onMounted(async () => {
  const opts = await bizApi.adminOptions();
  optionItems.value = {
    depts: [{ label: '（顶级部门）', value: 0 }, ...(opts.depts || []).map((d: any) => ({ label: d.label, value: d.value }))],
    managers: (opts.users || []).map((u: any) => ({ label: u.label, value: u.value })),
  };
});

async function openMembers(row: any) {
  currentDept.value = row;
  members.value = await bizApi.deptUsers(row.id);
  showMembers.value = true;
}

const fields = [
  { key: 'dept_name', label: '部门名称', required: true, width: '150px' },
  { key: 'dept_code', label: '部门编码', required: true, width: '120px' },
  { key: 'parentName', label: '上级部门', showInForm: false, width: '130px' },
  { key: 'userCount', label: '成员数', showInForm: false, width: '80px' },
  { key: 'managerName', label: '负责人', showInForm: false, width: '100px' },
  { key: 'parent_id', label: '上级部门', type: 'select', optionsKey: 'depts', showInTable: false },
  { key: 'manager_id', label: '负责人', type: 'select', optionsKey: 'managers', showInTable: false },
  { key: 'dept_level', label: '层级', type: 'number', defaultValue: 1, width: '70px' },
  { key: 'sort_order', label: '排序', type: 'number', defaultValue: 0, width: '70px' },
  { key: 'status', label: '状态', type: 'number', defaultValue: 1, width: '70px' },
  { key: 'dept_desc', label: '部门描述', type: 'textarea', showInTable: false },
];
</script>

<template>
  <div class="h-full">
    <CrudPage
      perm-page="system.dept"
      title="部门管理"
      prefix="admin"
      entity="depts"
      :fields="fields"
      :option-items="optionItems"
      :page-size="15"
    >
      <template #row-extra="{ row }">
        <button class="mr-2 text-blue-600" @click="openMembers(row)">
          成员 {{ row.userCount ?? 0 }}
        </button>
      </template>
    </CrudPage>

    <div
      v-if="showMembers"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
      @click.self="showMembers = false"
    >
      <div class="w-[560px] rounded-lg bg-white p-4 dark:bg-gray-900">
        <div class="mb-3 flex items-center justify-between">
          <h3 class="text-base font-medium">
            部门「{{ currentDept?.dept_name }}」的成员
            <span class="text-xs text-gray-400">共 {{ members.length }} 人</span>
          </h3>
          <button class="text-gray-400" @click="showMembers = false">✕</button>
        </div>
        <table class="w-full text-xs">
          <thead class="text-left text-gray-500">
            <tr>
              <th class="py-2">账号</th>
              <th>姓名</th>
              <th>职位</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="u in members" :key="u.id" class="border-t dark:border-gray-800">
              <td class="py-1.5">{{ u.username }}</td>
              <td>{{ u.realName }}</td>
              <td class="text-gray-500">{{ u.position || '-' }}</td>
              <td>{{ u.status === 1 ? '启用' : '停用' }}</td>
            </tr>
            <tr v-if="!members.length">
              <td colspan="4" class="py-6 text-center text-gray-400">该部门下还没有成员</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
