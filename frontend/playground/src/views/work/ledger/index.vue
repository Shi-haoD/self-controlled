<script lang="ts" setup>
/**
 * 工作记录 · 工作台账
 * 和「日常记录」同一套表格：点格子直接改、自动保存，下拉全部来自字典/系统数据
 */
import { onMounted, ref } from 'vue';

import { bizApi } from '#/api/biz';
import CrudPage from '#/components/crud-page/index.vue';

const options = ref<Record<string, string[]>>({});

onMounted(async () => {
  const [opts, admin] = await Promise.all([bizApi.options(), bizApi.adminOptions()]);
  const owners = (admin.users || []).map((u: any) =>
    String(u.label || '')
      .replace(/（[^）]*）\s*$/, '')
      .trim(),
  );
  options.value = {
    ...(opts || {}),
    ledgerOwners:
      (opts as any)?.ledgerOwners?.length > 0
        ? (opts as any).ledgerOwners
        : [...new Set(owners.filter(Boolean))],
  };
});

const fields = [
  { key: 'record_date', label: '日期', type: 'date', required: true, minWidth: 120 },
  { key: 'project', label: '项目', type: 'select', optionsKey: 'projects', minWidth: 200 },
  { key: 'title', label: '缺失功能 / 待办事项', required: true, minWidth: 280 },
  { key: 'category', label: '类型', type: 'select', optionsKey: 'ledgerCategories', defaultValue: '缺失功能', width: '120px' },
  { key: 'priority', label: '紧急度', type: 'select', optionsKey: 'ledgerPriorities', defaultValue: '中', width: '100px' },
  { key: 'status', label: '状态', type: 'select', optionsKey: 'ledgerStatus', defaultValue: '待处理', width: '110px' },
  { key: 'source', label: '来源', type: 'select', optionsKey: 'ledgerSources', width: '120px' },
  {
    key: 'owner_names',
    label: '负责人（可多选）',
    type: 'select',
    optionsKey: 'ledgerOwners',
    multiple: true,
    width: '140px',
  },
  { key: 'detail', label: '详细说明', type: 'textarea', minWidth: 320 },
] as any;

const filters = [
  { key: 'project', label: '项目', type: 'select', optionsKey: 'projects' },
  { key: 'category', label: '类型', type: 'select', optionsKey: 'ledgerCategories' },
  { key: 'status', label: '状态', type: 'select', optionsKey: 'ledgerStatus' },
  { key: 'priority', label: '紧急度', type: 'select', optionsKey: 'ledgerPriorities' },
];
</script>

<template>
  <CrudPage long-text-fields="['title', 'detail']"
    perm-page="work.ledger"
    title="工作台账"
    prefix="biz"
    entity="ledgers"
    :fields="fields"
    :filters="filters"
    :options="options"
    date-field="record_date"
    :page-size="300"
    auto-sort
    tone-resolved
  />
</template>
