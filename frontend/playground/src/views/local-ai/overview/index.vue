<script lang="ts" setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';

import { ElMessage } from 'element-plus';

import { localAiApi } from '#/api/local-ai';

import ChartBox from '../components/ChartBox.vue';
import { CARD_CLASS, fmtNum, fmtTime, money } from '../utils';

const loading = ref(false);
const ov = ref<any>({
  today: { reqs: 0, inTok: 0, outTok: 0, cost: 0 },
  keys: 0,
  activeKeys: 0,
  balance: 0,
  successRate: 100,
  p95: 0,
  avgMs: 0,
  samples: 0,
  alerts: [],
});
const usage = ref<any[]>([]);
const logs = ref<any[]>([]);
const status = ref<any>({});
const sys = ref<any>({});
const sensors = ref<any>({});
let timer: any = null;

const engineUp = computed(() => !!status.value?.engine?.up);
const recent = computed(() => logs.value.slice(0, 8));
const weekRows = computed(() => usage.value.slice(-7));
const weekTokens = computed(() => weekRows.value.reduce((s, d) => s + (d.tokens || 0), 0));
const weekReqs = computed(() => weekRows.value.reduce((s, d) => s + (d.reqs || 0), 0));
const weekCost = computed(() => weekRows.value.reduce((s, d) => s + (d.cost || 0), 0));
const peak = computed(() => {
  return [...weekRows.value].sort((a, b) => (b.tokens || 0) - (a.tokens || 0))[0] || {};
});

const chartOption = computed(() => {
  const rows = usage.value;
  return {
    grid: { left: 52, right: 24, top: 28, bottom: 30 },
    tooltip: { trigger: 'axis' },
    legend: { data: ['Tokens', '请求数'], top: 0, textStyle: { fontSize: 11 } },
    xAxis: {
      type: 'category',
      data: rows.map((d) => String(d.date || '').slice(5)),
      axisLabel: { color: '#94a3b8' },
      axisLine: { lineStyle: { color: '#e2e8f0' } },
    },
    yAxis: [
      { type: 'value', splitLine: { lineStyle: { color: '#eef2f8' } }, axisLabel: { color: '#94a3b8' } },
      { type: 'value', splitLine: { show: false }, axisLabel: { color: '#94a3b8' } },
    ],
    series: [
      {
        name: 'Tokens',
        type: 'line',
        smooth: true,
        symbolSize: 6,
        data: rows.map((d) => d.tokens || 0),
        lineStyle: { width: 2.5, color: '#2b6cf6' },
        itemStyle: { color: '#2b6cf6' },
        areaStyle: { color: 'rgba(43,108,246,.12)' },
      },
      {
        name: '请求数',
        type: 'line',
        smooth: true,
        symbolSize: 5,
        yAxisIndex: 1,
        data: rows.map((d) => d.reqs || 0),
        lineStyle: { width: 2, color: '#0e9f6e' },
        itemStyle: { color: '#0e9f6e' },
      },
    ],
  };
});

async function load(showError = false) {
  loading.value = true;
  const results = await Promise.allSettled([
    localAiApi.overview(),
    localAiApi.usage(),
    localAiApi.logs(),
    localAiApi.opsStatus(),
    localAiApi.opsSysinfo(),
    localAiApi.opsSensors(),
  ]);
  const [ovR, usageR, logsR, stR, sysR, senR] = results;
  if (ovR.status === 'fulfilled') ov.value = ovR.value || ov.value;
  else if (showError) ElMessage.error((ovR.reason as any)?.message || '加载概览失败');
  usage.value = usageR.status === 'fulfilled' && Array.isArray(usageR.value) ? usageR.value : [];
  logs.value = logsR.status === 'fulfilled' && Array.isArray(logsR.value) ? logsR.value : [];
  status.value = stR.status === 'fulfilled' ? stR.value || {} : {};
  sys.value = sysR.status === 'fulfilled' ? sysR.value || {} : {};
  sensors.value = senR.status === 'fulfilled' ? senR.value || {} : {};
  loading.value = false;
}

onMounted(() => {
  load(true);
  timer = setInterval(() => load(false), 15000);
});
onBeforeUnmount(() => {
  if (timer) clearInterval(timer);
});
</script>

<template>
  <div class="h-full overflow-y-auto p-4" v-loading="loading">
    <div class="mb-3 flex flex-wrap items-center gap-2">
      <div>
        <div class="text-lg font-semibold">本地 AI 概览</div>
        <div class="text-xs text-gray-400">用量与状态一览 · 数据来自本地网关与推理引擎</div>
      </div>
      <div class="ml-auto flex items-center gap-2">
        <el-button size="small" @click="load(true)">刷新</el-button>
      </div>
    </div>

    <el-alert
      v-for="(a, i) in ov.alerts || []"
      :key="i"
      class="mb-2"
      :title="a.text"
      :type="a.level === 'danger' ? 'error' : 'warning'"
      show-icon
      :closable="false"
    />

    <div class="mb-3 grid grid-cols-2 gap-3 lg:grid-cols-4">
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">模型引擎</div>
        <div class="mt-1 flex items-center gap-2">
          <span
            class="inline-block h-2 w-2 rounded-full"
            :class="engineUp ? 'bg-emerald-500' : 'bg-rose-500'"
          ></span>
          <span class="text-lg font-semibold" :class="engineUp ? 'text-emerald-600' : 'text-rose-600'">
            {{ engineUp ? '运行中' : '已停止' }}
          </span>
        </div>
        <div class="mt-1 text-xs text-gray-400">
          显存 {{ status?.gpu?.usedMB || 0 }} MB · 上下文 {{ status?.engine?.context || 0 }}
        </div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">网关 / 隧道</div>
        <div class="mt-2 text-sm font-semibold">
          <span :class="sys.gateway ? 'text-emerald-600' : 'text-rose-600'">
            {{ sys.gateway ? '网关在线' : '网关离线' }}
          </span>
          <span class="mx-1 text-gray-300">·</span>
          <span :class="sys.frp ? 'text-emerald-600' : 'text-rose-600'">
            {{ sys.frp ? '隧道在线' : '隧道离线' }}
          </span>
        </div>
        <div class="mt-1 text-xs text-gray-400">主机 {{ sys.host || '-' }} · 开机 {{ sys.uptimeHours ?? '-' }} 小时</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">CPU / 显卡温度</div>
        <div class="mt-2 text-lg font-semibold">
          {{ sensors.cpuMax ?? sensors.cpu ?? '—' }} °C
          <span class="mx-1 text-gray-300">/</span>
          {{ sensors.gpu ?? '—' }} °C
        </div>
        <div class="mt-1 text-xs text-gray-400">
          CPU 负载 {{ sensors.cpuLoad ?? '—' }}% · 内存 {{ sensors.ramPct ?? '—' }}%
        </div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">运行概况</div>
        <div class="mt-2 text-lg font-semibold">{{ fmtNum(status?.engine?.uptimeSec) }} 秒</div>
        <div class="mt-1 text-xs text-gray-400">
          并发 {{ status?.active ?? 0 }} · 模型 {{ sys.gpu || '—' }}
        </div>
      </div>
    </div>

    <div class="mb-3 grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-8">
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">今日请求</div>
        <div class="mt-1 text-xl font-semibold">{{ fmtNum(ov.today?.reqs) }}</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">今日 Tokens</div>
        <div class="mt-1 text-xl font-semibold">{{ fmtNum((ov.today?.inTok || 0) + (ov.today?.outTok || 0)) }}</div>
        <div class="text-[11px] text-gray-400">入 {{ fmtNum(ov.today?.inTok) }} / 出 {{ fmtNum(ov.today?.outTok) }}</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">今日费用</div>
        <div class="mt-1 text-xl font-semibold">{{ money(ov.today?.cost) }}</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">密钥总余额</div>
        <div class="mt-1 text-xl font-semibold" :class="ov.balance < 1 ? 'text-rose-600' : ''">{{ money(ov.balance) }}</div>
        <div class="text-[11px] text-gray-400">{{ ov.activeKeys }}/{{ ov.keys }} 把启用</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">成功率</div>
        <div class="mt-1 text-xl font-semibold">{{ ov.successRate }}%</div>
        <div class="text-[11px] text-gray-400">最近 {{ ov.samples }} 次采样</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">P95 延迟</div>
        <div class="mt-1 text-xl font-semibold">{{ fmtNum(ov.p95) }} ms</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">平均延迟</div>
        <div class="mt-1 text-xl font-semibold">{{ fmtNum(ov.avgMs) }} ms</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">活跃请求</div>
        <div class="mt-1 text-xl font-semibold">{{ status?.active ?? 0 }}</div>
      </div>
    </div>

    <div class="grid gap-3 xl:grid-cols-3">
      <div :class="CARD_CLASS" class="xl:col-span-2">
        <div class="mb-2 flex items-center justify-between">
          <div class="font-medium">近 14 天用量</div>
          <div class="text-xs text-gray-400">按天统计 token 与请求数</div>
        </div>
        <ChartBox :option="chartOption" height="300px" />
      </div>
      <div :class="CARD_CLASS">
        <div class="mb-3 font-medium">周期汇总（近 7 天）</div>
        <div class="space-y-3 text-sm">
          <div class="flex justify-between"><span class="text-gray-500">总 Token</span><span class="font-medium">{{ fmtNum(weekTokens) }}</span></div>
          <div class="flex justify-between"><span class="text-gray-500">总请求</span><span class="font-medium">{{ fmtNum(weekReqs) }}</span></div>
          <div class="flex justify-between"><span class="text-gray-500">总费用</span><span class="font-medium">{{ money(weekCost) }}</span></div>
          <div class="flex justify-between"><span class="text-gray-500">日均 Token</span><span class="font-medium">{{ fmtNum(Math.round(weekTokens / 7)) }}</span></div>
          <div class="flex justify-between"><span class="text-gray-500">峰值日期</span><span class="font-medium">{{ peak.date || '—' }}</span></div>
          <div class="flex justify-between"><span class="text-gray-500">峰值 Token</span><span class="font-medium">{{ fmtNum(peak.tokens) }}</span></div>
        </div>
        <div class="mt-4 border-t pt-3 dark:border-gray-700">
          <div class="mb-2 text-xs text-gray-400">主机资源</div>
          <div class="space-y-1 text-xs">
            <div>CPU 核心 {{ sys.cpuCores ?? '—' }} / 线程 {{ sys.cpuThreads ?? '—' }}</div>
            <div>内存 {{ sys.ramTotalGB != null ? (sys.ramTotalGB - sys.ramFreeGB).toFixed(1) + ' / ' + sys.ramTotalGB + ' GB' : '—' }}</div>
            <div>C 盘可用 {{ sys.diskFreeGB != null ? sys.diskFreeGB + ' GB' : '—' }}</div>
            <div>系统 {{ sys.os || '—' }}</div>
          </div>
        </div>
      </div>
    </div>

    <div :class="CARD_CLASS" class="mt-3">
      <div class="mb-2 flex items-center justify-between">
        <div class="font-medium">最近请求</div>
        <div class="text-xs text-gray-400">最近 {{ logs.length }} 条</div>
      </div>
      <el-table :data="recent" size="small" empty-text="暂无请求">
        <el-table-column label="时间" width="170">
          <template #default="{ row }">{{ fmtTime(row.t) }}</template>
        </el-table-column>
        <el-table-column label="密钥" prop="keyId" min-width="150" show-overflow-tooltip />
        <el-table-column label="模型" prop="model" min-width="150" show-overflow-tooltip />
        <el-table-column label="输入" width="90"><template #default="{ row }">{{ fmtNum(row.inTok) }}</template></el-table-column>
        <el-table-column label="输出" width="90"><template #default="{ row }">{{ fmtNum(row.outTok) }}</template></el-table-column>
        <el-table-column label="耗时" width="90"><template #default="{ row }">{{ row.ms ?? '-' }} ms</template></el-table-column>
        <el-table-column label="结果" width="80">
          <template #default="{ row }">
            <el-tag :type="row.ok === false ? 'danger' : 'success'" size="small" effect="plain">
              {{ row.ok === false ? '失败' : '成功' }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>
