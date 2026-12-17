<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { ElMessage } from 'element-plus';

import { localAiDownload, localAiGet } from '#/api/local-ai';

import ChartBox from '../components/ChartBox.vue';
import { CARD_CLASS, fmtNum, money } from '../utils';

const loading = ref(false);
const days = ref<any[]>([]);
const hourly = ref<any[]>([]);
const mode = ref<'day' | 'hour'>('day');
const breakdownDays = ref(7);
const breakdown = ref<any>({ keys: [], models: [] });

const totals = computed(() => {
  return days.value.reduce(
    (a, d) => ({ reqs: a.reqs + (d.reqs || 0), tokens: a.tokens + (d.tokens || 0), cost: a.cost + (d.cost || 0) }),
    { reqs: 0, tokens: 0, cost: 0 },
  );
});

const chartOption = computed(() => {
  const rows = mode.value === 'day' ? days.value : hourly.value;
  const labels = rows.map((d: any) => (mode.value === 'day' ? String(d.date || '').slice(5) : d.label));
  return {
    grid: { left: 56, right: 50, top: 32, bottom: 30 },
    tooltip: { trigger: 'axis' },
    legend: { data: ['Tokens', '请求数'], top: 0, textStyle: { fontSize: 11 } },
    xAxis: { type: 'category', data: labels, axisLabel: { color: '#94a3b8', hideOverlap: true } },
    yAxis: [
      { type: 'value', splitLine: { lineStyle: { color: '#eef2f8' } }, axisLabel: { color: '#94a3b8' } },
      { type: 'value', splitLine: { show: false }, axisLabel: { color: '#94a3b8' } },
    ],
    series: [
      {
        name: 'Tokens',
        type: 'line',
        smooth: true,
        data: rows.map((d: any) => d.tokens || 0),
        lineStyle: { width: 2.5, color: '#2b6cf6' },
        itemStyle: { color: '#2b6cf6' },
        areaStyle: { color: 'rgba(43,108,246,.12)' },
      },
      {
        name: '请求数',
        type: 'line',
        smooth: true,
        yAxisIndex: 1,
        data: rows.map((d: any) => d.reqs || 0),
        lineStyle: { width: 2, color: '#0e9f6e' },
        itemStyle: { color: '#0e9f6e' },
      },
    ],
  };
});

async function load() {
  loading.value = true;
  try {
    const [d, h, b] = await Promise.all([
      localAiGet('/admin/api/usage'),
      localAiGet('/admin/api/usage/hourly'),
      localAiGet('/admin/api/usage/breakdown?days=' + breakdownDays.value),
    ]);
    days.value = Array.isArray(d) ? d : [];
    hourly.value = Array.isArray(h) ? h : [];
    breakdown.value = b || { keys: [], models: [] };
  } catch (e: any) {
    ElMessage.error(e?.message || '加载用量失败');
  } finally {
    loading.value = false;
  }
}

async function loadBreakdown() {
  try {
    const b: any = await localAiGet('/admin/api/usage/breakdown?days=' + breakdownDays.value);
    breakdown.value = b || { keys: [], models: [] };
  } catch (e: any) {
    ElMessage.error(e?.message || '加载拆分失败');
  }
}

async function exportCsv() {
  try {
    await localAiDownload('/admin/api/export.csv', 'usage.csv');
    ElMessage.success('已开始下载 usage.csv');
  } catch (e: any) {
    ElMessage.error(e?.message || '导出失败');
  }
}

onMounted(load);
</script>

<template>
  <div class="h-full overflow-y-auto p-4" v-loading="loading">
    <div class="mb-3 flex flex-wrap items-center gap-2">
      <div>
        <div class="text-lg font-semibold">用量统计</div>
        <div class="text-xs text-gray-400">按天 / 按小时查看请求与 Token 消耗</div>
      </div>
      <div class="ml-auto flex gap-2">
        <el-button size="small" @click="load">刷新</el-button>
        <el-button size="small" type="primary" @click="exportCsv">导出 CSV</el-button>
      </div>
    </div>

    <div class="mb-3 grid grid-cols-3 gap-3">
      <div :class="CARD_CLASS"><div class="text-xs text-gray-400">近 14 天请求</div><div class="mt-1 text-2xl font-semibold">{{ fmtNum(totals.reqs) }}</div></div>
      <div :class="CARD_CLASS"><div class="text-xs text-gray-400">近 14 天 Tokens</div><div class="mt-1 text-2xl font-semibold">{{ fmtNum(totals.tokens) }}</div></div>
      <div :class="CARD_CLASS"><div class="text-xs text-gray-400">近 14 天费用</div><div class="mt-1 text-2xl font-semibold">{{ money(totals.cost) }}</div></div>
    </div>

    <div :class="CARD_CLASS" class="mb-3">
      <div class="mb-2 flex items-center gap-2">
        <div class="font-medium">用量趋势</div>
        <el-radio-group v-model="mode" size="small" class="ml-auto">
          <el-radio-button value="day">按天</el-radio-button>
          <el-radio-button value="hour">按小时</el-radio-button>
        </el-radio-group>
      </div>
      <ChartBox :option="chartOption" height="320px" />
    </div>

    <div class="grid gap-3 lg:grid-cols-2">
      <div :class="CARD_CLASS">
        <div class="mb-2 flex items-center gap-2">
          <div class="font-medium">按密钥拆分</div>
          <el-select v-model="breakdownDays" size="small" class="ml-auto" style="width: 110px" @change="loadBreakdown">
            <el-option label="最近 1 天" :value="1" />
            <el-option label="最近 7 天" :value="7" />
            <el-option label="最近 14 天" :value="14" />
          </el-select>
        </div>
        <el-table :data="breakdown.keys || []" size="small" empty-text="暂无数据">
          <el-table-column label="密钥" min-width="140">
            <template #default="{ row }">
              <span class="font-medium">{{ row.name }}</span>
              <el-tag size="small" type="info" effect="plain" class="ml-1">{{ row.id }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="请求" width="90"><template #default="{ row }">{{ fmtNum(row.reqs) }}</template></el-table-column>
          <el-table-column label="Token" width="120"><template #default="{ row }">{{ fmtNum(row.tokens) }}</template></el-table-column>
          <el-table-column label="费用" width="100"><template #default="{ row }">{{ money(row.cost) }}</template></el-table-column>
        </el-table>
      </div>
      <div :class="CARD_CLASS">
        <div class="mb-2 font-medium">按模型拆分</div>
        <el-table :data="breakdown.models || []" size="small" empty-text="暂无数据">
          <el-table-column prop="model" label="模型" min-width="160" show-overflow-tooltip />
          <el-table-column label="请求" width="90"><template #default="{ row }">{{ fmtNum(row.reqs) }}</template></el-table-column>
          <el-table-column label="Token" width="120"><template #default="{ row }">{{ fmtNum(row.tokens) }}</template></el-table-column>
        </el-table>
      </div>
    </div>

    <div :class="CARD_CLASS" class="mt-3">
      <div class="mb-2 font-medium">按天明细</div>
      <el-table :data="[...days].reverse()" size="small" empty-text="暂无数据">
        <el-table-column prop="date" label="日期" min-width="120" />
        <el-table-column label="请求数" width="100"><template #default="{ row }">{{ fmtNum(row.reqs) }}</template></el-table-column>
        <el-table-column label="Tokens" width="130"><template #default="{ row }">{{ fmtNum(row.tokens) }}</template></el-table-column>
        <el-table-column label="费用" width="110"><template #default="{ row }">{{ money(row.cost) }}</template></el-table-column>
      </el-table>
    </div>
  </div>
</template>
