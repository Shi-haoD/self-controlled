<script lang="ts" setup>
import { onMounted, ref } from 'vue';

import { bizApi } from '#/api/biz';
import CrudPage from '#/components/crud-page/index.vue';

const options = ref<Record<string, string[]>>({});
onMounted(async () => {
  options.value = await bizApi.options();
});

const fields = [
  { key: 'work_date', label: '日期', type: 'date', required: true, width: '110px' },
  { key: 'project', label: '项目', type: 'select', optionsKey: 'projects', width: '190px' },
  { key: 'content', label: '工作内容', type: 'textarea', span: 2 },
  { key: 'start_time', label: '起始时间', placeholder: '09:00', width: '90px', showInTable: false },
  { key: 'difficulty', label: '难易程度', type: 'select', optionsKey: 'difficulties', width: '100px' },
  { key: 'urgency', label: '紧急程度', type: 'select', optionsKey: 'urgencies', width: '90px' },
  { key: 'work_type', label: '工作类型', type: 'select', optionsKey: 'workTypes', width: '110px' },
  { key: 'actual_hours', label: '实际工时', type: 'number', width: '90px' },
  { key: 'file_note', label: '文件备注', type: 'textarea', showInTable: false },
  { key: 'blocker_note', label: '干扰因素/解决备注', type: 'textarea', showInTable: false },
  { key: 'rest_type', label: '休息类型', type: 'select', optionsKey: 'restTypes', width: '125px', allowEmpty: true, placeholder: '未设置' },
  { key: 'rest_hours', label: '休息时间', type: 'number', width: '90px' },
  { key: 'remark', label: '其他备注', type: 'textarea', showInTable: false },
  { key: 'attachments', label: '附件', width: '150px', showInForm: false },
];

const filters = [
  { key: 'rest_type', label: '休息类型', type: 'select', optionsKey: 'restTypes' },
  // 项目：用记录里真实出现过的项目值，可下拉搜索；关键字搜索保留
  { key: 'project', label: '项目', type: 'select', optionsKey: 'dailyProjects' },
  { key: 'work_type', label: '工作类型', type: 'select', optionsKey: 'workTypes' },
  { key: 'difficulty', label: '难易', type: 'select', optionsKey: 'difficulties' },
];
</script>

<template>
  <CrudPage
    perm-page="work.daily"
    title="日常记录"
    entity="daily"
    :fields="fields"
    :filters="filters"
    :options="options"
    date-field="work_date"
    attachment-field="attachments"
    :page-size="15"
  />
</template>
