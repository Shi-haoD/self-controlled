<script lang="ts" setup>
/**
 * 工作记录 · 问题记录
 * 记录的是「工作上的问题」，与项目无关；类别来自配置项（字典 issue_category）
 */
import { onMounted, ref } from 'vue';

import { bizApi } from '#/api/biz';
import CrudPage from '#/components/crud-page/index.vue';

const options = ref<Record<string, string[]>>({});

onMounted(async () => {
  const [opts, admin] = await Promise.all([bizApi.options(), bizApi.adminOptions()]);
  const users = (admin.users || []).map((u: any) =>
    String(u.label || '')
      .replace(/（[^）]*）\s*$/, '')
      .trim(),
  );
  options.value = {
    ...(opts || {}),
    issueProposers: [...new Set(users.filter(Boolean))],
  };
});

// 第一列是「类别」，其余字段按使用频率排
const fields = [
  { key: 'category', label: '类别', type: 'select', optionsKey: 'issueCategories', width: '120px' },
  { key: 'title', label: '问题内容', type: 'textarea', required: true, span: 2, minWidth: 300 },
  { key: 'severity', label: '严重程度', type: 'select', optionsKey: 'issueSeverities', defaultValue: '一般', width: '100px' },
  { key: 'status', label: '状态', type: 'select', optionsKey: 'issueStatus', defaultValue: '待处理', width: '100px' },
  { key: 'reporter', label: '提出人', type: 'select', optionsKey: 'issueProposers', width: '110px' },
  { key: 'found_date', label: '发现日期', type: 'date', width: '120px' },
  { key: 'fix_date', label: '修复日期', type: 'date', width: '120px' },
  { key: 'root_cause', label: '根本原因', type: 'textarea', showInTable: false },
  { key: 'measure', label: '整改措施', type: 'textarea', showInTable: false },
  { key: 'effect', label: '整改效果', type: 'textarea', showInTable: false },
  { key: 'target', label: '量化目标', type: 'textarea', showInTable: false },
  { key: 'remark', label: '备注', type: 'textarea', showInTable: false },
] as any;

const filters = [
  { key: 'category', label: '类别', type: 'select', optionsKey: 'issueCategories' },
  { key: 'status', label: '状态', type: 'select', optionsKey: 'issueStatus' },
  { key: 'severity', label: '严重程度', type: 'select', optionsKey: 'issueSeverities' },
];
</script>

<template>
  <CrudPage
    perm-page="work.issue"
    title="问题记录"
    entity="issues"
    :fields="fields"
    :filters="filters"
    :options="options"
    :sort-keys="['category', 'found_date']"
    date-field="found_date"
    :page-size="200"
  />
</template>
