<script lang="ts" setup>
import CrudPage from '#/components/crud-page/index.vue';

const fields = [
  { key: 'study_date', label: '学习日期', type: 'date', required: true, width: '110px' },
  { key: 'title', label: '学习内容', type: 'textarea', required: true, span: 2 },
  { key: 'category', label: '分类', width: '120px' },
  { key: 'source', label: '来源', type: 'select', options: ['项目', '文档', '视频', '课程', '其他'], width: '90px' },
  { key: 'hours', label: '时长(小时)', type: 'number', width: '100px' },
  { key: 'progress', label: '完成度 %', type: 'number', width: '90px' },
  { key: 'doc_url', label: '文档地址', showInTable: false },
  { key: 'remark', label: '备注', type: 'textarea', showInTable: false },
];
</script>

<template>
  <CrudPage
    perm-page="work.study" title="学习记录" entity="studies" :fields="fields" date-field="study_date" :page-size="15" />
</template>
