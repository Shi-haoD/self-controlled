<script lang="ts" setup>
/**
 * 项目管理 · 项目列表（字典表，领导维护）
 * 用「日常记录」那套 Univer 表格：直接在格子里改，下拉选择器 / 日期选择框
 */
import { onMounted, ref } from 'vue';

import { bizApi } from '#/api/biz';
import CrudPage from '#/components/crud-page/index.vue';

const options = ref<Record<string, string[]>>({});

const STATUS = ['进行中', '维护中', '已完成', '已暂停', '未开始'];
const PRIORITY = ['高', '中', '低'];

onMounted(async () => {
  const [opts, admin] = await Promise.all([bizApi.options(), bizApi.adminOptions()]);

  // 负责人：取系统管理里的用户真实姓名（去掉「（账号）」后缀）
  const owners = (admin.users || []).map((u: any) =>
    String(u.label || '')
      .replace(/（[^）]*）\s*$/, '')
      .replace(/\([^)]*\)\s*$/, '')
      .trim(),
  );
  const depts = (admin.depts || []).map((d: any) => String(d.label || '').trim());

  options.value = {
    ...(opts || {}),
    owners: [...new Set(owners.filter(Boolean))],
    deptNames: [...new Set(depts.filter(Boolean))],
    projectStatus: STATUS,
    priorities: PRIORITY,
  };
});

const fields = [
  { key: 'name', label: '项目名称', required: true, minWidth: 200 },
  { key: 'code', label: '项目编号', width: '110px' },
  { key: 'owner', label: '负责人', type: 'select', optionsKey: 'owners', width: '110px' },
  { key: 'dept', label: '负责部门', type: 'select', optionsKey: 'deptNames', width: '110px' },
  {
    key: 'status',
    label: '状态',
    type: 'select',
    optionsKey: 'projectStatus',
    defaultValue: '进行中',
    width: '100px',
  },
  {
    key: 'priority',
    label: '紧急度',
    type: 'select',
    optionsKey: 'priorities',
    defaultValue: '中',
    width: '90px',
  },
  { key: 'start_date', label: '开始日期', type: 'date', width: '120px' },
  { key: 'end_date', label: '结束日期', type: 'date', width: '120px' },
  { key: 'progress', label: '进度 %', type: 'number', width: '90px' },
  { key: 'online_url', label: '线上地址', minWidth: 200 },
  { key: 'description', label: '项目描述', type: 'textarea', minWidth: 260 },
  { key: 'local_path', label: '本地路径', minWidth: 180, showInTable: false },
  { key: 'svn_url', label: 'SVN 地址', minWidth: 180, showInTable: false },
  { key: 'nginx_conf', label: 'nginx 配置', minWidth: 160, showInTable: false },
  { key: 'node_version', label: 'Node 版本', width: '110px', showInTable: false },
  { key: 'tags', label: '标签', showInTable: false },
] as any;

const filters = [
  { key: 'status', label: '状态', type: 'select', optionsKey: 'projectStatus' },
  { key: 'priority', label: '紧急度', type: 'select', optionsKey: 'priorities' },
  { key: 'owner', label: '负责人', type: 'select', optionsKey: 'owners' },
];
</script>

<template>
  <CrudPage
    perm-page="project.list"
    title="项目"
    prefix="biz"
    entity="projects"
    :fields="fields"
    :filters="filters"
    :options="options"
    date-field="start_date"
    :page-size="100"
  />
</template>
