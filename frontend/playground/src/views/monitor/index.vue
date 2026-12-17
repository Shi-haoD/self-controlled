<script lang="ts" setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { monitorApi, type MonitorOverview, type MonitorSample } from '#/api/monitor';

import ChartBox from '../local-ai/components/ChartBox.vue';

const RANGE_OPTIONS = [10, 30, 60, 180, 360];

const overview = ref<MonitorOverview | null>(null);
const history = ref<MonitorSample[]>([]);
const loading = ref(false);
const errorText = ref('');
const autoRefresh = ref(true);
const rangeMinutes = ref(60);
const lastUpdated = ref<Date | null>(null);

const settingsVisible = ref(false);
const savingSettings = ref(false);
const cleaning = ref(false);
const settingsForm = reactive({ interval: 30, retentionDays: 7 });

let timer: any = null;

const sample = computed(() => overview.value?.sample || null);
const host = computed(() => overview.value?.host || null);
const memPct = computed(() => usagePct(sample.value?.memUsed, sample.value?.memTotal));
const diskPct = computed(() => usagePct(sample.value?.diskUsed, sample.value?.diskTotal));
const loadPct = computed(() => {
  const cores = sample.value?.cores || host.value?.cores || 1;
  return Math.min(100, ((sample.value?.load1 || 0) / cores) * 100);
});

const cpuOption = computed(() => {
  const items = history.value;
  return {
    animationDuration: 300,
    grid: { left: 48, right: 24, top: 36, bottom: 28 },
    tooltip: { trigger: 'axis', confine: true },
    legend: { top: 0, textStyle: { fontSize: 12, color: '#64748b' } },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: items.map((i) => formatTime(i.ts)),
      axisLabel: { color: '#94a3b8', fontSize: 10, hideOverlap: true },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      axisLabel: { color: '#94a3b8', fontSize: 10, formatter: '{value}%' },
      splitLine: { lineStyle: { color: '#eef2f8' } },
    },
    series: [
      {
        name: 'CPU %',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number((i.cpu || 0).toFixed(2))),
        lineStyle: { width: 2, color: '#2b6cf6' },
        itemStyle: { color: '#2b6cf6' },
        areaStyle: { color: 'rgba(43,108,246,.08)' },
      },
      {
        name: '内存 %',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number(usagePct(i.memUsed, i.memTotal).toFixed(2))),
        lineStyle: { width: 2, color: '#0e9f6e' },
        itemStyle: { color: '#0e9f6e' },
      },
    ],
  };
});

const networkOption = computed(() => {
  const items = history.value;
  return {
    animationDuration: 300,
    grid: { left: 62, right: 24, top: 36, bottom: 28 },
    tooltip: { trigger: 'axis', confine: true, valueFormatter: (v: any) => rateFromKb(Number(v || 0)) },
    legend: { top: 0, textStyle: { fontSize: 12, color: '#64748b' } },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: items.map((i) => formatTime(i.ts)),
      axisLabel: { color: '#94a3b8', fontSize: 10, hideOverlap: true },
    },
    yAxis: {
      type: 'value',
      min: 0,
      axisLabel: { color: '#94a3b8', fontSize: 10, formatter: (v: number) => rateFromKb(v) },
      splitLine: { lineStyle: { color: '#eef2f8' } },
    },
    series: [
      {
        name: '下行',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number(((i.netDown || 0) / 1024).toFixed(2))),
        lineStyle: { width: 2, color: '#8b5cf6' },
        itemStyle: { color: '#8b5cf6' },
        areaStyle: { color: 'rgba(139,92,246,.08)' },
      },
      {
        name: '上行',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number(((i.netUp || 0) / 1024).toFixed(2))),
        lineStyle: { width: 2, color: '#f59e0b' },
        itemStyle: { color: '#f59e0b' },
      },
    ],
  };
});

const diskOption = computed(() => {
  const items = history.value;
  return {
    animationDuration: 300,
    grid: { left: 62, right: 24, top: 36, bottom: 28 },
    tooltip: { trigger: 'axis', confine: true, valueFormatter: (v: any) => rateFromKb(Number(v || 0)) },
    legend: { top: 0, textStyle: { fontSize: 12, color: '#64748b' } },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: items.map((i) => formatTime(i.ts)),
      axisLabel: { color: '#94a3b8', fontSize: 10, hideOverlap: true },
    },
    yAxis: {
      type: 'value',
      min: 0,
      axisLabel: { color: '#94a3b8', fontSize: 10, formatter: (v: number) => rateFromKb(v) },
      splitLine: { lineStyle: { color: '#eef2f8' } },
    },
    series: [
      {
        name: '读取',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number(((i.diskRead || 0) / 1024).toFixed(2))),
        lineStyle: { width: 2, color: '#2b6cf6' },
        itemStyle: { color: '#2b6cf6' },
        areaStyle: { color: 'rgba(43,108,246,.08)' },
      },
      {
        name: '写入',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number(((i.diskWrite || 0) / 1024).toFixed(2))),
        lineStyle: { width: 2, color: '#e5484d' },
        itemStyle: { color: '#e5484d' },
      },
    ],
  };
});

function usagePct(used?: number, total?: number): number {
  if (!used || !total || total <= 0) return 0;
  return Math.min(100, Math.max(0, (used / total) * 100));
}

function levelClass(pct: number): string {
  if (pct >= 85) return 'bar-danger';
  if (pct >= 60) return 'bar-warn';
  return 'bar-ok';
}

function formatBytes(value?: number | null, digits = 1): string {
  let v = Number(value || 0);
  if (!Number.isFinite(v) || v <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return (i === 0 ? v.toFixed(0) : v.toFixed(digits)) + ' ' + units[i];
}

function formatRate(value?: number | null): string {
  const v = Number(value || 0);
  return v > 0 ? formatBytes(v) + '/s' : '0 B/s';
}

function rateFromKb(kb: number): string {
  const v = Number(kb || 0);
  if (!Number.isFinite(v) || v <= 0) return '0 KB/s';
  return v >= 1024 ? (v / 1024).toFixed(2) + ' MB/s' : v.toFixed(1) + ' KB/s';
}

function formatUptime(seconds?: number): string {
  const total = Math.max(0, Math.floor(Number(seconds || 0)));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (days > 0) return days + ' 天 ' + hours + ' 小时';
  if (hours > 0) return hours + ' 小时 ' + minutes + ' 分钟';
  return minutes + ' 分钟';
}

function formatTime(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleTimeString('zh-CN', { hour12: false });
}

function formatDateTime(ts?: string | null): string {
  if (!ts) return '--';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString('zh-CN', { hour12: false });
}

function rangeLabel(minutes: number): string {
  return minutes >= 60 && minutes % 60 === 0 ? minutes / 60 + ' 小时' : minutes + ' 分钟';
}

async function refreshAll(showError = false) {
  if (loading.value) return;
  loading.value = true;
  try {
    const [ov, hi] = await Promise.all([
      monitorApi.overview(),
      monitorApi.history(rangeMinutes.value),
    ]);
    overview.value = ov;
    history.value = hi?.items || [];
    lastUpdated.value = new Date();
    errorText.value = '';
  } catch (error: any) {
    errorText.value = error?.message || '加载监控数据失败';
    if (showError) ElMessage.error(errorText.value);
  } finally {
    loading.value = false;
  }
}

function startPolling() {
  if (timer) return;
  timer = setInterval(() => {
    refreshAll(false);
  }, 5000);
}

function stopPolling() {
  if (timer) {
    clearInterval(timer);
    timer = null;
  }
}

function openSettings() {
  if (overview.value?.settings) {
    Object.assign(settingsForm, overview.value.settings);
  }
  settingsVisible.value = true;
}

async function saveSettings() {
  savingSettings.value = true;
  try {
    const saved = await monitorApi.saveSettings({
      interval: Number(settingsForm.interval),
      retentionDays: Number(settingsForm.retentionDays),
    });
    if (saved) Object.assign(settingsForm, saved);
    if (overview.value) overview.value.settings = { ...settingsForm };
    settingsVisible.value = false;
    ElMessage.success('监控设置已保存');
    await refreshAll(false);
  } catch (error: any) {
    ElMessage.error(error?.message || '保存设置失败');
  } finally {
    savingSettings.value = false;
  }
}

async function handleClean() {
  try {
    await ElMessageBox.confirm(
      '将删除超出保留天数（' + settingsForm.retentionDays + ' 天）的历史采样数据，是否继续？',
      '清理历史采样',
      { type: 'warning', confirmButtonText: '清理', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  cleaning.value = true;
  try {
    const res = await monitorApi.clean();
    ElMessage.success('已清理 ' + (res?.deleted ?? 0) + ' 条历史采样');
    await refreshAll(false);
  } catch (error: any) {
    ElMessage.error(error?.message || '清理失败');
  } finally {
    cleaning.value = false;
  }
}

watch(autoRefresh, (on) => {
  if (on) {
    startPolling();
  } else {
    stopPolling();
  }
});

watch(rangeMinutes, () => {
  refreshAll(false);
});

onMounted(async () => {
  await refreshAll(true);
  if (autoRefresh.value) startPolling();
});

onBeforeUnmount(stopPolling);
</script>

<template>
  <div class="space-y-4 p-4">
    <el-alert v-if="errorText" :title="errorText" type="error" show-icon :closable="false" />

    <div class="flex flex-wrap items-center gap-3 rounded-xl border border-gray-100 bg-white px-4 py-3 shadow-sm">
      <div class="flex items-center gap-2 text-sm font-medium text-gray-700">
        <span
          class="inline-block h-2 w-2 rounded-full"
          :class="sample ? 'bg-emerald-500' : 'bg-amber-400'"
        ></span>
        {{ sample ? '实时监控中' : '等待首次采样' }}
      </div>
      <span v-if="lastUpdated" class="text-xs text-gray-400">
        更新于 {{ lastUpdated.toLocaleTimeString('zh-CN', { hour12: false }) }}
      </span>
      <div class="ml-auto flex flex-wrap items-center gap-3">
        <span class="text-xs text-gray-400">自动刷新</span>
        <el-switch v-model="autoRefresh" size="small" />
        <el-select v-model="rangeMinutes" size="small" style="width: 120px">
          <el-option
            v-for="m in RANGE_OPTIONS"
            :key="m"
            :label="'最近 ' + rangeLabel(m)"
            :value="m"
          />
        </el-select>
        <el-button size="small" :loading="loading" @click="refreshAll(true)">刷新</el-button>
        <el-button size="small" @click="openSettings">设置</el-button>
      </div>
    </div>

    <div
      v-if="host"
      class="flex flex-wrap gap-x-6 gap-y-1 rounded-xl border border-gray-100 bg-gray-50/70 px-4 py-2 text-xs text-gray-500"
    >
      <span>主机名：{{ host.hostname }}</span>
      <span>内核：{{ host.kernel }}（{{ host.arch }}）</span>
      <span>CPU：{{ host.cpuModel || '未知型号' }}</span>
      <span>核心数：{{ host.cores }} 核</span>
      <span>已运行：{{ formatUptime(host.uptimeSeconds) }}</span>
      <span>
        采集源：{{ host.procDir === '/host/proc' ? '宿主机 /host/proc' : '容器 /proc' }}
      </span>
    </div>

    <div class="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
      <div class="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div class="flex items-center justify-between">
          <span class="text-sm text-gray-500">CPU 使用率</span>
          <span class="text-xs text-gray-400">{{ sample?.cores || host?.cores || '--' }} 核</span>
        </div>
        <div class="mt-2 text-2xl font-semibold text-gray-900">
          {{ sample ? sample.cpu.toFixed(1) : '--'
          }}<span v-if="sample" class="ml-1 text-sm font-normal text-gray-400">%</span>
        </div>
        <div class="mt-3 h-2 overflow-hidden rounded-full bg-gray-100">
          <div
            class="h-full rounded-full transition-all"
            :class="levelClass(sample?.cpu || 0)"
            :style="{ width: Math.min(100, sample?.cpu || 0) + '%' }"
          ></div>
        </div>
        <div class="mt-2 text-xs text-gray-400">
          采样时间 {{ sample ? formatDateTime(sample.ts) : '--' }}
        </div>
      </div>

      <div class="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div class="flex items-center justify-between">
          <span class="text-sm text-gray-500">内存</span>
          <span class="text-xs text-gray-400">{{ memPct.toFixed(1) }}%</span>
        </div>
        <div class="mt-2 text-2xl font-semibold text-gray-900">
          {{ formatBytes(sample?.memUsed) }}
          <span class="ml-1 text-sm font-normal text-gray-400">
            / {{ formatBytes(sample?.memTotal) }}
          </span>
        </div>
        <div class="mt-3 h-2 overflow-hidden rounded-full bg-gray-100">
          <div
            class="h-full rounded-full transition-all"
            :class="levelClass(memPct)"
            :style="{ width: memPct + '%' }"
          ></div>
        </div>
        <div class="mt-2 text-xs text-gray-400">
          可用 {{ formatBytes((sample?.memTotal || 0) - (sample?.memUsed || 0)) }}
          <span v-if="sample?.swapTotal">
            · Swap {{ formatBytes(sample.swapUsed) }} / {{ formatBytes(sample.swapTotal) }}
          </span>
        </div>
      </div>

      <div class="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div class="flex items-center justify-between">
          <span class="text-sm text-gray-500">系统负载</span>
          <span class="text-xs text-gray-400">{{ host?.cores || '--' }} 核</span>
        </div>
        <div class="mt-2 text-2xl font-semibold text-gray-900">
          {{ sample ? sample.load1.toFixed(2) : '--' }}
          <span class="ml-1 text-sm font-normal text-gray-400">1 分钟</span>
        </div>
        <div class="mt-3 h-2 overflow-hidden rounded-full bg-gray-100">
          <div
            class="h-full rounded-full transition-all"
            :class="levelClass(loadPct)"
            :style="{ width: loadPct + '%' }"
          ></div>
        </div>
        <div class="mt-2 text-xs text-gray-400">
          5 分钟 {{ sample ? sample.load5.toFixed(2) : '--' }} · 15 分钟
          {{ sample ? sample.load15.toFixed(2) : '--' }} · 按核心数归一
        </div>
      </div>

      <div class="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div class="flex items-center justify-between">
          <span class="text-sm text-gray-500">磁盘使用</span>
          <span class="text-xs text-gray-400">{{ diskPct.toFixed(1) }}%</span>
        </div>
        <div class="mt-2 text-2xl font-semibold text-gray-900">
          {{ formatBytes(sample?.diskUsed) }}
          <span class="ml-1 text-sm font-normal text-gray-400">
            / {{ formatBytes(sample?.diskTotal) }}
          </span>
        </div>
        <div class="mt-3 h-2 overflow-hidden rounded-full bg-gray-100">
          <div
            class="h-full rounded-full transition-all"
            :class="levelClass(diskPct)"
            :style="{ width: diskPct + '%' }"
          ></div>
        </div>
        <div class="mt-2 text-xs text-gray-400">根分区容量</div>
      </div>

      <div class="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div class="flex items-center justify-between">
          <span class="text-sm text-gray-500">网络速率</span>
          <span class="text-xs text-gray-400">实时吞吐</span>
        </div>
        <div class="mt-2 flex items-baseline gap-2 text-2xl font-semibold text-gray-900">
          ↓ {{ formatRate(sample?.netDown) }}
        </div>
        <div class="mt-1 text-sm text-gray-600">↑ {{ formatRate(sample?.netUp) }}</div>
        <div class="mt-2 text-xs text-gray-400">由 /proc/net/dev 差值计算</div>
      </div>

      <div class="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div class="flex items-center justify-between">
          <span class="text-sm text-gray-500">磁盘 IO</span>
          <span class="text-xs text-gray-400">实时吞吐</span>
        </div>
        <div class="mt-2 text-2xl font-semibold text-gray-900">
          读 {{ formatRate(sample?.diskRead) }}
        </div>
        <div class="mt-1 text-sm text-gray-600">写 {{ formatRate(sample?.diskWrite) }}</div>
        <div class="mt-2 text-xs text-gray-400">由 /proc/diskstats 差值计算</div>
      </div>
    </div>

    <div class="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <div class="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div class="mb-2 flex items-center justify-between">
          <span class="text-sm font-medium text-gray-700">CPU / 内存</span>
          <span class="text-xs text-gray-400">最近 {{ rangeLabel(rangeMinutes) }}</span>
        </div>
        <ChartBox v-if="history.length" :option="cpuOption" height="260px" />
        <el-empty v-else description="暂无采样数据" :image-size="60" />
      </div>

      <div class="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div class="mb-2 flex items-center justify-between">
          <span class="text-sm font-medium text-gray-700">网络速率</span>
          <span class="text-xs text-gray-400">最近 {{ rangeLabel(rangeMinutes) }}</span>
        </div>
        <ChartBox v-if="history.length" :option="networkOption" height="260px" />
        <el-empty v-else description="暂无采样数据" :image-size="60" />
      </div>
    </div>

    <div class="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
      <div class="mb-2 flex items-center justify-between">
        <span class="text-sm font-medium text-gray-700">磁盘 IO</span>
        <span class="text-xs text-gray-400">最近 {{ rangeLabel(rangeMinutes) }}</span>
      </div>
      <ChartBox v-if="history.length" :option="diskOption" height="240px" />
      <el-empty v-else description="暂无采样数据" :image-size="60" />
    </div>

    <div class="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
      <div class="mb-3 flex items-center justify-between">
        <span class="text-sm font-medium text-gray-700">进程占用 Top 8</span>
        <span class="text-xs text-gray-400">按 CPU 排序，内存占比为 RSS / 总内存</span>
      </div>
      <el-table :data="sample?.top || []" size="small" empty-text="暂无进程数据">
        <el-table-column prop="pid" label="PID" width="90" />
        <el-table-column prop="name" label="进程名" min-width="180" show-overflow-tooltip />
        <el-table-column prop="cpu" label="CPU %" width="120" sortable>
          <template #default="{ row }">{{ Number(row.cpu || 0).toFixed(1) }}%</template>
        </el-table-column>
        <el-table-column prop="rss" label="内存" width="140" sortable>
          <template #default="{ row }">{{ formatBytes(row.rss) }}</template>
        </el-table-column>
        <el-table-column prop="memPct" label="内存占比" width="120" sortable>
          <template #default="{ row }">{{ Number(row.memPct || 0).toFixed(2) }}%</template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="settingsVisible" title="监控设置" width="480px" append-to-body>
      <el-form label-width="96px">
        <el-form-item label="采样间隔">
          <el-input-number
            v-model="settingsForm.interval"
            :min="10"
            :max="300"
            :step="5"
            controls-position="right"
          />
          <span class="ml-2 text-xs text-gray-400">秒（10–300）</span>
        </el-form-item>
        <el-form-item label="保留天数">
          <el-input-number
            v-model="settingsForm.retentionDays"
            :min="1"
            :max="90"
            controls-position="right"
          />
          <span class="ml-2 text-xs text-gray-400">天（1–90）</span>
        </el-form-item>
        <el-form-item>
          <div class="text-xs leading-5 text-gray-400">
            采样由后端后台任务执行，修改后在下一轮采样生效；超出保留期的数据会在后续采样时自动清理。
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="flex items-center justify-between">
          <el-button type="danger" plain :loading="cleaning" @click="handleClean">
            清理历史
          </el-button>
          <div>
            <el-button @click="settingsVisible = false">取消</el-button>
            <el-button type="primary" :loading="savingSettings" @click="saveSettings">
              保存
            </el-button>
          </div>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.bar-ok {
  background-color: #10b981;
}
.bar-warn {
  background-color: #f59e0b;
}
.bar-danger {
  background-color: #ef4444;
}
</style>
