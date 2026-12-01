<script lang="ts" setup>
import CrudPage from '#/components/crud-page/index.vue';

const fields = [
  { key: 'name', label: '维护项目名称', required: true, width: '200px' },
  { key: 'local_path', label: '本地文件名称', width: '220px' },
  { key: 'online_url', label: '线上地址', width: '200px' },
  { key: 'svn_url', label: 'SVN 地址', width: '200px' },
  { key: 'nginx_conf', label: 'nginx 文件地址', width: '180px' },
  { key: 'node_version', label: 'Node 版本', width: '100px' },
  {
    key: 'status',
    label: '状态',
    type: 'select',
    options: ['维护中', '暂停', '已归档'],
    defaultValue: '维护中',
    width: '100px',
  },
  { key: 'remark', label: '备注', type: 'textarea', showInTable: false },
  { key: 'attachment', label: '附件', showInTable: false },
];
</script>

<template>
  <CrudPage
    perm-page="work.maintain" title="维护项目" entity="maintains" :fields="fields" :page-size="15" />
</template>
