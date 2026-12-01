<script lang="ts" setup>
import { onMounted, ref } from 'vue';

import { bizApi } from '#/api/biz';
import CrudPage from '#/components/system-table/index.vue';

const optionItems = ref<Record<string, Array<{ label: string; value: any }>>>({});

onMounted(async () => {
  const opts = await bizApi.adminOptions();
  optionItems.value = {
    roles: (opts.roles || []).map((r: any) => ({ label: r.label, value: r.value })),
    depts: (opts.depts || []).map((d: any) => ({ label: d.label, value: d.value })),
  };
});

const fields = [
  { key: 'username', label: '账号', required: true, width: '110px' },
  {
    key: 'password',
    label: '密码',
    placeholder: '新增不填默认 123456；编辑留空不改',
    showInTable: false,
  },
  { key: 'real_name', label: '姓名', required: true, width: '100px' },
  { key: 'roleName', label: '角色', showInForm: false, width: '110px' },
  { key: 'deptName', label: '部门', showInForm: false, width: '110px' },
  { key: 'role_id', label: '角色', type: 'select', optionsKey: 'roles', showInTable: false },
  { key: 'dept_id', label: '部门', type: 'select', optionsKey: 'depts', showInTable: false },
  { key: 'email', label: '邮箱', width: '180px' },
  { key: 'phone', label: '手机号', width: '120px' },
  { key: 'position', label: '职位', width: '110px' },
  { key: 'status', label: '状态', type: 'number', defaultValue: 1, labelMap: { '1': '启用', '0': '停用' }, width: '70px' },
];
</script>

<template>
  <CrudPage
    perm-page="system.user"
    title="用户管理"
    prefix="admin"
    entity="users"
    :fields="fields"
    :option-items="optionItems"
    :page-size="15"
  />
</template>
