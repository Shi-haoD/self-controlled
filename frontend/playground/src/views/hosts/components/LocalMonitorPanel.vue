<script lang="ts" setup>
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  watch,
} from 'vue';

import { usePreferences } from '@vben/preferences';

import { ElMessage, ElMessageBox } from 'element-plus';

import {
  monitorApi,
  type MonitorOverview,
  type MonitorSample,
} from '#/api/monitor';

import ChartBox from '../../local-ai/components/ChartBox.vue';

type LocalState = 'offline' | 'online' | 'pending' | 'stale';

interface ChartPalette {
  text: string;
  split: string;
  axis: string;
  tooltipBg: string;
  tooltipBorder: string;
  tooltipText: string;
  cpu: string;
  mem: string;
  netDown: string;
  netUp: string;
  diskRead: string;
  diskWrite: string;
}

const RANGE_OPTIONS = [10, 30, 60, 180, 360] as const;

const FALLBACK_PALETTE: ChartPalette = {
  text: '#909399',
  split: '#ebeef5',
  axis: '#dcdfe6',
  tooltipBg: '#ffffff',
  tooltipBorder: '#e4e7ed',
  tooltipText: '#606266',
  cpu: '#3b82f6',
  mem: '#16a36a',
  netDown: '#0e9fba',
  netUp: '#8b5cf6',
  diskRead: '#3b82f6',
  diskWrite: '#e5484d',
};

const STATE_LABEL: Record<LocalState, string> = {
  online: '实时采样中',
  pending: '等待首次采样',
  offline: '采样异常',
  stale: '数据已过期',
};

const rootRef = ref<HTMLElement | null>(null);
const overview = ref<MonitorOverview | null>(null);
const history = ref<MonitorSample[]>([]);
const loading = ref(false);
const errorText = ref('');
const autoRefresh = ref(true);
const rangeMinutes = ref(60);
const lastUpdated = ref<Date | null>(null);
const nowTick = ref(Date.now());

const settingsVisible = ref(false);
const savingSettings = ref(false);
const cleaning = ref(false);
const settingsForm = reactive({ interval: 30, retentionDays: 7 });

const palette = ref<ChartPalette>({ ...FALLBACK_PALETTE });

let timer: ReturnType<typeof setInterval> | null = null;
let clockTimer: ReturnType<typeof setInterval> | null = null;
let refreshSeq = 0;

const sample = computed(() => overview.value?.sample ?? null);
const host = computed(() => overview.value?.host ?? null);
const settings = computed(() => overview.value?.settings ?? null);

const cores = computed(() => sample.value?.cores || host.value?.cores || 1);
const memPct = computed(() => usagePct(sample.value?.memUsed, sample.value?.memTotal));
const diskPct = computed(() => usagePct(sample.value?.diskUsed, sample.value?.diskTotal));
const swapPct = computed(() => usagePct(sample.value?.swapUsed, sample.value?.swapTotal));
const loadPct = computed(() =>
  Math.min(100, ((sample.value?.load1 || 0) / (cores.value || 1)) * 100),
);
const memAvailable = computed(() =>
  Math.max(0, (sample.value?.memTotal || 0) - (sample.value?.memUsed || 0)),
);
const topProcesses = computed(() => (sample.value?.top || []).slice(0, 8));
const procSource = computed(() => {
  if (!host.value) return '—';
  return host.value.procDir === '/host/proc' ? '宿主机 /host/proc' : '容器 /proc';
});

const samplingState = computed<LocalState>(() => {
  if (!overview.value) return errorText.value ? 'offline' : 'pending';
  if (!sample.value) return 'pending';
  const ts = Date.parse(sample.value.ts);
  const interval = settings.value?.interval ?? 30;
  const limit = Math.max(90, interval * 3) * 1000;
  if (Number.isFinite(ts) && nowTick.value - ts > limit) return 'stale';
  return 'online';
});
const stateLabel = computed(() => STATE_LABEL[samplingState.value]);

const { isDark } = usePreferences();

function readPalette() {
  const el = rootRef.value;
  if (!el) return;
  const styles = getComputedStyle(el);
  const read = (name: string, fallback: string) =>
    styles.getPropertyValue(name).trim() || fallback;
  palette.value = {
    text: read('--lm-chart-text', FALLBACK_PALETTE.text),
    split: read('--lm-chart-split', FALLBACK_PALETTE.split),
    axis: read('--lm-chart-axis', FALLBACK_PALETTE.axis),
    tooltipBg: read('--lm-chart-tooltip-bg', FALLBACK_PALETTE.tooltipBg),
    tooltipBorder: read('--lm-chart-tooltip-border', FALLBACK_PALETTE.tooltipBorder),
    tooltipText: read('--lm-chart-tooltip-text', FALLBACK_PALETTE.tooltipText),
    cpu: read('--lm-chart-cpu', FALLBACK_PALETTE.cpu),
    mem: read('--lm-chart-mem', FALLBACK_PALETTE.mem),
    netDown: read('--lm-chart-net-down', FALLBACK_PALETTE.netDown),
    netUp: read('--lm-chart-net-up', FALLBACK_PALETTE.netUp),
    diskRead: read('--lm-chart-disk-read', FALLBACK_PALETTE.diskRead),
    diskWrite: read('--lm-chart-disk-write', FALLBACK_PALETTE.diskWrite),
  };
}

function commonXAxis() {
  const c = palette.value;
  return {
    type: 'category',
    boundaryGap: false,
    data: history.value.map((i) => formatTime(i.ts)),
    axisLabel: { color: c.text, fontSize: 10, hideOverlap: true },
    axisLine: { lineStyle: { color: c.axis } },
    axisTick: { show: false },
  };
}

function commonYAxis() {
  const c = palette.value;
  return {
    type: 'value',
    min: 0,
    axisLabel: { color: c.text, fontSize: 10 },
    splitLine: { lineStyle: { color: c.split } },
  };
}

function commonTooltip() {
  const c = palette.value;
  return {
    trigger: 'axis',
    confine: true,
    backgroundColor: c.tooltipBg,
    borderColor: c.tooltipBorder,
    textStyle: { color: c.tooltipText },
  };
}

function commonLegend() {
  const c = palette.value;
  return {
    top: 0,
    itemWidth: 14,
    itemHeight: 8,
    textStyle: { fontSize: 11, color: c.text },
  };
}

const cpuOption = computed(() => {
  const c = palette.value;
  const items = history.value;
  return {
    animationDuration: 300,
    grid: { left: 46, right: 20, top: 36, bottom: 26 },
    tooltip: commonTooltip(),
    legend: commonLegend(),
    xAxis: commonXAxis(),
    yAxis: {
      ...commonYAxis(),
      min: 0,
      max: 100,
      axisLabel: { color: c.text, fontSize: 10, formatter: '{value}%' },
    },
    series: [
      {
        name: 'CPU %',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number((i.cpu || 0).toFixed(2))),
        lineStyle: { width: 2, color: c.cpu },
        itemStyle: { color: c.cpu },
        areaStyle: { color: c.cpu, opacity: 0.1 },
      },
      {
        name: '内存 %',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number(usagePct(i.memUsed, i.memTotal).toFixed(2))),
        lineStyle: { width: 2, color: c.mem },
        itemStyle: { color: c.mem },
      },
    ],
  };
});

const networkOption = computed(() => {
  const c = palette.value;
  const items = history.value;
  return {
    animationDuration: 300,
    grid: { left: 62, right: 20, top: 36, bottom: 26 },
    tooltip: {
      ...commonTooltip(),
      valueFormatter: (value: unknown) => rateFromKb(Number(value || 0)),
    },
    legend: commonLegend(),
    xAxis: commonXAxis(),
    yAxis: {
      ...commonYAxis(),
      axisLabel: { color: c.text, fontSize: 10, formatter: (v: number) => rateFromKb(v) },
    },
    series: [
      {
        name: '下行',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number(((i.netDown || 0) / 1024).toFixed(2))),
        lineStyle: { width: 2, color: c.netDown },
        itemStyle: { color: c.netDown },
        areaStyle: { color: c.netDown, opacity: 0.1 },
      },
      {
        name: '上行',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number(((i.netUp || 0) / 1024).toFixed(2))),
        lineStyle: { width: 2, color: c.netUp },
        itemStyle: { color: c.netUp },
      },
    ],
  };
});

const diskOption = computed(() => {
  const c = palette.value;
  const items = history.value;
  return {
    animationDuration: 300,
    grid: { left: 62, right: 20, top: 36, bottom: 26 },
    tooltip: {
      ...commonTooltip(),
      valueFormatter: (value: unknown) => rateFromKb(Number(value || 0)),
    },
    legend: commonLegend(),
    xAxis: commonXAxis(),
    yAxis: {
      ...commonYAxis(),
      axisLabel: { color: c.text, fontSize: 10, formatter: (v: number) => rateFromKb(v) },
    },
    series: [
      {
        name: '读取',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number(((i.diskRead || 0) / 1024).toFixed(2))),
        lineStyle: { width: 2, color: c.diskRead },
        itemStyle: { color: c.diskRead },
        areaStyle: { color: c.diskRead, opacity: 0.1 },
      },
      {
        name: '写入',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number(((i.diskWrite || 0) / 1024).toFixed(2))),
        lineStyle: { width: 2, color: c.diskWrite },
        itemStyle: { color: c.diskWrite },
      },
    ],
  };
});

function usagePct(used?: number, total?: number): number {
  if (!used || !total || total <= 0) return 0;
  return Math.min(100, Math.max(0, (used / total) * 100));
}

function clampPct(value?: number | null): number {
  const n = Number(value || 0);
  if (!Number.isFinite(n)) return 0;
  return Math.min(100, Math.max(0, n));
}

function meterClass(pct: number): string {
  if (pct >= 85) return 'is-danger';
  if (pct >= 60) return 'is-warn';
  return 'is-ok';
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
  return Number.isFinite(v) && v > 0 ? formatBytes(v) + '/s' : '0 B/s';
}

function rateFromKb(kb: number): string {
  const v = Number(kb || 0);
  if (!Number.isFinite(v) || v <= 0) return '0 KB/s';
  return v >= 1024 ? (v / 1024).toFixed(2) + ' MB/s' : v.toFixed(1) + ' KB/s';
}

function formatUptime(seconds?: number | null): string {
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

function formatClock(ts?: string | null): string {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleTimeString('zh-CN', { hour12: false });
}

function formatDateTime(ts?: string | null): string {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString('zh-CN', { hour12: false });
}

function rangeLabel(minutes: number): string {
  return minutes >= 60 && minutes % 60 === 0
    ? minutes / 60 + ' 小时'
    : minutes + ' 分钟';
}

async function refreshAll(showError = false) {
  const seq = ++refreshSeq;
  loading.value = true;
  try {
    const [ov, hi] = await Promise.all([
      monitorApi.overview(),
      monitorApi.history(rangeMinutes.value),
    ]);
    if (seq !== refreshSeq) return;
    overview.value = ov;
    history.value = hi?.items || [];
    lastUpdated.value = new Date();
    errorText.value = '';
  } catch (error: any) {
    if (seq !== refreshSeq) return;
    errorText.value = error?.message || '加载监控数据失败';
    if (showError) ElMessage.error(errorText.value);
  } finally {
    if (seq === refreshSeq) loading.value = false;
  }
}

function startPolling() {
  if (timer) return;
  timer = setInterval(() => {
    void refreshAll(false);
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
  const interval = Number(settingsForm.interval);
  const retentionDays = Number(settingsForm.retentionDays);
  if (!Number.isFinite(interval) || interval < 10 || interval > 300) {
    ElMessage.warning('采样间隔需在 10–300 秒之间');
    return;
  }
  if (!Number.isFinite(retentionDays) || retentionDays < 1 || retentionDays > 90) {
    ElMessage.warning('保留天数需在 1–90 天之间');
    return;
  }
  savingSettings.value = true;
  try {
    const saved = await monitorApi.saveSettings({ interval, retentionDays });
    const next = saved || { interval, retentionDays };
    if (overview.value) {
      overview.value = { ...overview.value, settings: { ...next } };
    }
    Object.assign(settingsForm, next);
    settingsVisible.value = false;
    ElMessage.success('监控设置已保存');
    await refreshAll(false);
  } catch (error: any) {
    ElMessage.error(error?.message || '保存设置失败');
  } finally {
    savingSettings.value = false;
  }
}

async function cleanHistory() {
  // 只使用已保存的 settings.retentionDays，绝不读取 settingsForm 里未保存的草稿。
  const retentionDays = overview.value?.settings?.retentionDays;
  if (!retentionDays) {
    ElMessage.warning('尚未获取已保存的保留策略，请刷新后重试');
    return;
  }
  try {
    await ElMessageBox.confirm(
      '将按已保存的保留策略清理历史采样：删除超过 ' +
        retentionDays +
        ' 天的数据，此操作不可恢复。当前设置弹窗里未保存的修改不会生效。',
      '清理历史采样',
      {
        type: 'warning',
        confirmButtonText: '按已保存设置清理',
        cancelButtonText: '取消',
      },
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
  if (on) startPolling();
  else stopPolling();
});

watch(rangeMinutes, () => {
  void refreshAll(false);
});

watch(isDark, async () => {
  await nextTick();
  readPalette();
});

onMounted(async () => {
  clockTimer = setInterval(() => {
    nowTick.value = Date.now();
  }, 15000);
  await nextTick();
  readPalette();
  await refreshAll(true);
  if (autoRefresh.value) startPolling();
});

onBeforeUnmount(() => {
  stopPolling();
  if (clockTimer) {
    clearInterval(clockTimer);
    clockTimer = null;
  }
});
</script>

<template>
  <section ref="rootRef" class="local-monitor" aria-label="本机服务器监控">
    <header class="lm-header">
      <div class="lm-heading">
        <div class="lm-kicker">SYSTEM SOURCE · 本机监控</div>
        <div class="lm-title-row">
          <h2 class="lm-title">本机 · self 后端宿主机</h2>
          <span class="lm-state" :class="'is-' + samplingState">
            <span class="lm-state-dot"></span>{{ stateLabel }}
          </span>
        </div>
        <p class="lm-subtitle">
          由 self 后端直接采样宿主机指标（{{ procSource }}），无需 SSH 凭证，也不占用主机记录。
        </p>
      </div>
      <div class="lm-tools">
        <label class="lm-autorefresh">
          <el-switch v-model="autoRefresh" size="small" />
          <span>5s 自动刷新</span>
        </label>
        <el-button :loading="loading" @click="refreshAll(true)">刷新</el-button>
        <el-button @click="openSettings">监控设置</el-button>
        <el-button type="danger" plain :loading="cleaning" @click="cleanHistory">
          清理历史
        </el-button>
      </div>
    </header>

    <div v-if="errorText" class="lm-error" role="alert">
      <span class="lm-error-text">{{ errorText }}</span>
      <el-button size="small" @click="refreshAll(true)">重试</el-button>
    </div>

    <div class="lm-statusbar">
      <div class="lm-status-facts">
        <span class="lm-fact">
          <i>最近采样</i>
          <b>{{ sample ? formatDateTime(sample.ts) : '—' }}</b>
        </span>
        <span class="lm-fact">
          <i>上次拉取</i>
          <b>{{ lastUpdated ? lastUpdated.toLocaleTimeString('zh-CN', { hour12: false }) : '—' }}</b>
        </span>
        <span class="lm-fact">
          <i>采样间隔</i>
          <b>{{ settings ? settings.interval + ' 秒' : '—' }}</b>
        </span>
        <span class="lm-fact">
          <i>数据保留</i>
          <b>{{ settings ? settings.retentionDays + ' 天' : '—' }}</b>
        </span>
      </div>
      <div class="lm-range" role="tablist" aria-label="监控时间范围">
        <button
          v-for="m in RANGE_OPTIONS"
          :key="m"
          type="button"
          role="tab"
          class="lm-range-btn"
          :class="{ active: rangeMinutes === m }"
          :aria-selected="rangeMinutes === m"
          @click="rangeMinutes = m"
        >
          {{ rangeLabel(m) }}
        </button>
      </div>
    </div>

    <div v-if="host" class="lm-sysinfo">
      <span class="lm-sysitem"><i>主机</i>{{ host.hostname }}</span>
      <span class="lm-sysitem"><i>内核</i>{{ host.kernel }}（{{ host.arch }}）</span>
      <span class="lm-sysitem"><i>CPU</i>{{ host.cpuModel || '未知型号' }} · {{ host.cores }} 核</span>
      <span class="lm-sysitem"><i>采集源</i>{{ procSource }}</span>
      <span class="lm-sysitem"><i>运行</i>{{ formatUptime(host.uptimeSeconds) }}</span>
    </div>

    <div class="lm-metrics">
      <article class="lm-metric">
        <div class="lm-metric-head">
          <span class="lm-metric-label">CPU 使用率</span>
          <span class="lm-metric-aux">{{ host ? cores : '—' }} 核</span>
        </div>
        <div class="lm-metric-value">
          {{ sample ? sample.cpu.toFixed(1) : '—' }}<small v-if="sample">%</small>
        </div>
        <div class="lm-meter">
          <span
            :class="meterClass(sample?.cpu ?? 0)"
            :style="{ width: clampPct(sample?.cpu) + '%' }"
          ></span>
        </div>
        <div class="lm-metric-foot">
          采样时间 {{ sample ? formatClock(sample.ts) : '—' }}
        </div>
      </article>

      <article class="lm-metric">
        <div class="lm-metric-head">
          <span class="lm-metric-label">内存</span>
          <span class="lm-metric-aux">{{ sample ? memPct.toFixed(1) + '%' : '—' }}</span>
        </div>
        <div class="lm-metric-value lm-metric-value--bytes">
          {{ sample ? formatBytes(sample.memUsed) : '—' }}
          <small v-if="sample">/ {{ formatBytes(sample.memTotal) }}</small>
        </div>
        <div class="lm-meter">
          <span :class="meterClass(memPct)" :style="{ width: clampPct(memPct) + '%' }"></span>
        </div>
        <div class="lm-metric-foot">
          可用 {{ sample ? formatBytes(memAvailable) : '—' }}
          <template v-if="sample?.swapTotal">
            · Swap {{ formatBytes(sample.swapUsed) }} / {{ formatBytes(sample.swapTotal) }}
            （{{ swapPct.toFixed(1) }}%）
          </template>
          <template v-else-if="sample">· 无 Swap</template>
        </div>
      </article>

      <article class="lm-metric">
        <div class="lm-metric-head">
          <span class="lm-metric-label">系统负载</span>
          <span class="lm-metric-aux">{{ host ? host.cores : '—' }} 核</span>
        </div>
        <div class="lm-metric-value">
          {{ sample ? sample.load1.toFixed(2) : '—' }}<small v-if="sample">1 分钟</small>
        </div>
        <div class="lm-meter">
          <span :class="meterClass(loadPct)" :style="{ width: clampPct(loadPct) + '%' }"></span>
        </div>
        <div class="lm-metric-foot">
          5 分钟 {{ sample ? sample.load5.toFixed(2) : '—' }} · 15 分钟
          {{ sample ? sample.load15.toFixed(2) : '—' }} · 按核心数归一
        </div>
      </article>

      <article class="lm-metric">
        <div class="lm-metric-head">
          <span class="lm-metric-label">运行时长</span>
          <span class="lm-metric-aux">宿主机</span>
        </div>
        <div class="lm-metric-value lm-metric-value--text">
          {{ host ? formatUptime(host.uptimeSeconds) : '—' }}
        </div>
        <div class="lm-metric-foot">
          自系统启动至今 · 内核 {{ host ? host.kernel : '—' }}
        </div>
      </article>

      <article class="lm-metric">
        <div class="lm-metric-head">
          <span class="lm-metric-label">网络速率</span>
          <span class="lm-metric-aux">实时吞吐</span>
        </div>
        <div class="lm-duo">
          <span class="lm-duo-item lm-duo-item--down">
            <i>↓ 下行</i>
            <b>{{ sample ? formatRate(sample.netDown) : '—' }}</b>
          </span>
          <span class="lm-duo-item lm-duo-item--up">
            <i>↑ 上行</i>
            <b>{{ sample ? formatRate(sample.netUp) : '—' }}</b>
          </span>
        </div>
        <div class="lm-metric-foot">由 /proc/1/net/dev 计数差值计算</div>
      </article>

      <article class="lm-metric">
        <div class="lm-metric-head">
          <span class="lm-metric-label">磁盘用量</span>
          <span class="lm-metric-aux">{{ sample ? diskPct.toFixed(1) + '%' : '—' }}</span>
        </div>
        <div class="lm-metric-value lm-metric-value--bytes">
          {{ sample ? formatBytes(sample.diskUsed) : '—' }}
          <small v-if="sample">/ {{ formatBytes(sample.diskTotal) }}</small>
        </div>
        <div class="lm-meter">
          <span :class="meterClass(diskPct)" :style="{ width: clampPct(diskPct) + '%' }"></span>
        </div>
        <div class="lm-metric-foot">根分区容量</div>
      </article>

      <article class="lm-metric">
        <div class="lm-metric-head">
          <span class="lm-metric-label">磁盘 IO</span>
          <span class="lm-metric-aux">实时吞吐</span>
        </div>
        <div class="lm-duo">
          <span class="lm-duo-item lm-duo-item--down">
            <i>读</i>
            <b>{{ sample ? formatRate(sample.diskRead) : '—' }}</b>
          </span>
          <span class="lm-duo-item lm-duo-item--up">
            <i>写</i>
            <b>{{ sample ? formatRate(sample.diskWrite) : '—' }}</b>
          </span>
        </div>
        <div class="lm-metric-foot">由 /proc/diskstats 计数差值计算</div>
      </article>
    </div>

    <div class="lm-charts">
      <article class="lm-chart-card">
        <header class="lm-chart-head">
          <div>
            <h3>CPU / 内存</h3>
            <p>使用率 %</p>
          </div>
          <span>最近 {{ rangeLabel(rangeMinutes) }}</span>
        </header>
        <ChartBox v-if="history.length" :option="cpuOption" height="240px" />
        <div v-else class="lm-chart-empty">暂无采样数据</div>
      </article>

      <article class="lm-chart-card">
        <header class="lm-chart-head">
          <div>
            <h3>网络速率</h3>
            <p>下行 / 上行</p>
          </div>
          <span>最近 {{ rangeLabel(rangeMinutes) }}</span>
        </header>
        <ChartBox v-if="history.length" :option="networkOption" height="240px" />
        <div v-else class="lm-chart-empty">暂无采样数据</div>
      </article>

      <article class="lm-chart-card lm-chart-card--wide">
        <header class="lm-chart-head">
          <div>
            <h3>磁盘 IO</h3>
            <p>读取 / 写入</p>
          </div>
          <span>最近 {{ rangeLabel(rangeMinutes) }}</span>
        </header>
        <ChartBox v-if="history.length" :option="diskOption" height="240px" />
        <div v-else class="lm-chart-empty">暂无采样数据</div>
      </article>
    </div>

    <section class="lm-chart-card lm-processes">
      <header class="lm-chart-head">
        <div>
          <h3>进程占用 Top 8</h3>
          <p>按 CPU 排序 · 内存占比为 RSS / 总内存</p>
        </div>
        <span>{{ sample ? sample.top?.length ?? 0 : 0 }} 个进程</span>
      </header>
      <el-table :data="topProcesses" size="small" empty-text="暂无进程数据" style="width: 100%">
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
    </section>

    <el-dialog
      v-model="settingsVisible"
      title="监控设置"
      width="480px"
      :close-on-click-modal="false"
      destroy-on-close
    >
      <el-form label-width="96px">
        <el-form-item label="采样间隔">
          <el-input-number
            v-model="settingsForm.interval"
            :min="10"
            :max="300"
            :step="5"
            controls-position="right"
          />
          <span class="lm-form-hint">秒（10–300）</span>
        </el-form-item>
        <el-form-item label="保留天数">
          <el-input-number
            v-model="settingsForm.retentionDays"
            :min="1"
            :max="90"
            controls-position="right"
          />
          <span class="lm-form-hint">天（1–90）</span>
        </el-form-item>
      </el-form>
      <div class="lm-settings-note">
        当前生效：采样间隔 {{ settings?.interval ?? '—' }} 秒 · 保留
        {{ settings?.retentionDays ?? '—' }} 天。保存后在下一轮采样生效。
        “清理历史”始终按已保存的保留天数执行，不受此处未保存修改的影响。
      </div>
      <template #footer>
        <el-button @click="settingsVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingSettings" @click="saveSettings">
          保存
        </el-button>
      </template>
    </el-dialog>
  </section>
</template>

<style scoped>
.local-monitor {
  --lm-text: var(--el-text-color-primary, #303133);
  --lm-text-2: var(--el-text-color-regular, #606266);
  --lm-text-3: var(--el-text-color-secondary, #909399);
  --lm-border: var(--el-border-color-lighter, #ebeef5);
  --lm-border-strong: var(--el-border-color-light, #e4e7ed);
  --lm-surface: var(--el-bg-color, #ffffff);
  --lm-surface-2: var(--el-fill-color-light, #f5f7fa);
  --lm-primary: var(--el-color-primary, #409eff);
  --lm-primary-soft: var(--el-color-primary-light-9, #ecf5ff);
  --lm-primary-border: var(--el-color-primary-light-7, #c6e2ff);
  --lm-success: var(--el-color-success, #67c23a);
  --lm-success-soft: var(--el-color-success-light-9, #f0f9eb);
  --lm-warning: var(--el-color-warning, #e6a23c);
  --lm-warning-soft: var(--el-color-warning-light-9, #fdf6ec);
  --lm-danger: var(--el-color-danger, #f56c6c);
  --lm-danger-soft: var(--el-color-danger-light-9, #fef0f0);
  --lm-danger-border: var(--el-color-danger-light-7, #fbc4c4);
  --lm-radius: 14px;
  --lm-shadow: 0 1px 2px rgba(16, 24, 40, 0.04), 0 10px 24px -20px rgba(16, 24, 40, 0.25);
  --lm-chart-text: var(--el-text-color-secondary, #909399);
  --lm-chart-split: var(--el-border-color-lighter, #ebeef5);
  --lm-chart-axis: var(--el-border-color, #dcdfe6);
  --lm-chart-tooltip-bg: var(--el-bg-color-overlay, #ffffff);
  --lm-chart-tooltip-border: var(--el-border-color-light, #e4e7ed);
  --lm-chart-tooltip-text: var(--el-text-color-regular, #606266);
  --lm-chart-cpu: #3b82f6;
  --lm-chart-mem: #16a36a;
  --lm-chart-net-down: #0e9fba;
  --lm-chart-net-up: #8b5cf6;
  --lm-chart-disk-read: #3b82f6;
  --lm-chart-disk-write: #e5484d;

  min-width: 0;
  color: var(--lm-text);
  font-size: 13px;
}

:global(html.dark) .local-monitor {
  --el-bg-color: #171b23;
  --el-bg-color-page: #0f1218;
  --el-bg-color-overlay: #1d222c;
  --el-fill-color-blank: #171b23;
  --el-fill-color-light: #1f2530;
  --el-fill-color-lighter: #1b2029;
  --el-fill-color: #252c39;
  --el-border-color: #3a4252;
  --el-border-color-light: #323a48;
  --el-border-color-lighter: #2a303c;
  --el-border-color-extra-light: #232833;
  --el-text-color-primary: #e8ebf2;
  --el-text-color-regular: #c6ccd9;
  --el-text-color-secondary: #929bad;
  --el-text-color-placeholder: #6e7788;
  --el-color-primary-light-9: rgba(110, 168, 255, 0.14);
  --el-color-primary-light-7: rgba(110, 168, 255, 0.28);
  --el-color-success-light-9: rgba(94, 203, 138, 0.14);
  --el-color-warning-light-9: rgba(229, 180, 90, 0.14);
  --el-color-danger-light-9: rgba(242, 124, 124, 0.14);
  --el-color-danger-light-7: rgba(242, 124, 124, 0.3);
  --lm-surface: #171b23;
  --lm-surface-2: #1b2029;
  --lm-border: #2a303c;
  --lm-border-strong: #323a48;
  --lm-chart-text: #929bad;
  --lm-chart-split: #2a303c;
  --lm-chart-axis: #3a4252;
  --lm-chart-tooltip-bg: #1d222c;
  --lm-chart-tooltip-border: #343c4c;
  --lm-chart-tooltip-text: #e2e6ef;
  --lm-chart-cpu: #6ea8ff;
  --lm-chart-mem: #5ecb8a;
  --lm-chart-net-down: #4cc3e8;
  --lm-chart-net-up: #b08cff;
  --lm-chart-disk-read: #6ea8ff;
  --lm-chart-disk-write: #f27c7c;
}

.lm-header {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}

.lm-heading {
  min-width: 0;
}

.lm-kicker {
  margin-bottom: 6px;
  color: var(--lm-primary);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
}

.lm-title-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.lm-title {
  margin: 0;
  font-size: 20px;
  font-weight: 650;
  line-height: 1.3;
  letter-spacing: -0.01em;
}

.lm-state {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 9px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 550;
  line-height: 1.3;
  white-space: nowrap;
}

.lm-state-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.lm-state.is-online {
  border-color: var(--lm-success-soft);
  background: var(--lm-success-soft);
  color: var(--lm-success);
}

.lm-state.is-pending {
  border-color: var(--lm-warning-soft);
  background: var(--lm-warning-soft);
  color: var(--lm-warning);
}

.lm-state.is-stale {
  border-color: var(--lm-warning-soft);
  background: var(--lm-warning-soft);
  color: var(--lm-warning);
}

.lm-state.is-offline {
  border-color: var(--lm-danger-soft);
  background: var(--lm-danger-soft);
  color: var(--lm-danger);
}

.lm-subtitle {
  max-width: 720px;
  margin: 8px 0 0;
  color: var(--lm-text-3);
  font-size: 12.5px;
  line-height: 1.6;
}

.lm-tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.lm-autorefresh {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-right: 2px;
  color: var(--lm-text-3);
  font-size: 12px;
  white-space: nowrap;
}

.lm-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
  padding: 10px 14px;
  border: 1px solid var(--lm-danger-border);
  border-radius: 10px;
  background: var(--lm-danger-soft);
  color: var(--lm-danger);
  font-size: 12.5px;
}

.lm-error-text {
  min-width: 0;
  word-break: break-word;
}

.lm-statusbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px 20px;
  padding: 12px 16px;
  border: 1px solid var(--lm-border);
  border-radius: var(--lm-radius);
  background: var(--lm-surface);
  box-shadow: var(--lm-shadow);
}

.lm-status-facts {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 22px;
  min-width: 0;
}

.lm-fact {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  font-size: 12px;
  white-space: nowrap;
}

.lm-fact i {
  color: var(--lm-text-3);
  font-style: normal;
}

.lm-fact b {
  color: var(--lm-text-2);
  font-weight: 550;
  font-variant-numeric: tabular-nums;
}

.lm-range {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 2px;
  padding: 3px;
  border-radius: 9px;
  background: var(--lm-surface-2);
}

.lm-range-btn {
  padding: 5px 10px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--lm-text-3);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: background-color 0.18s ease, color 0.18s ease;
}

.lm-range-btn:hover {
  color: var(--lm-text);
}

.lm-range-btn.active {
  background: var(--lm-surface);
  color: var(--lm-primary);
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(16, 24, 40, 0.1);
}

.lm-sysinfo {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 22px;
  margin-top: 12px;
  padding: 10px 16px;
  border: 1px dashed var(--lm-border-strong);
  border-radius: 12px;
  color: var(--lm-text-2);
  font-size: 12px;
  line-height: 1.5;
}

.lm-sysitem {
  min-width: 0;
  overflow-wrap: anywhere;
}

.lm-sysitem i {
  margin-right: 5px;
  color: var(--lm-text-3);
  font-style: normal;
}

.lm-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 12px;
  margin-top: 16px;
}

.lm-metric {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 14px 16px 13px;
  border: 1px solid var(--lm-border);
  border-radius: var(--lm-radius);
  background: var(--lm-surface);
  box-shadow: var(--lm-shadow);
}

.lm-metric-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.lm-metric-label {
  color: var(--lm-text-3);
  font-size: 12px;
}

.lm-metric-aux {
  color: var(--lm-text-3);
  font-size: 11px;
  white-space: nowrap;
}

.lm-metric-value {
  margin-top: 6px;
  color: var(--lm-text);
  font-size: 26px;
  font-weight: 650;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
}

.lm-metric-value small {
  margin-left: 4px;
  color: var(--lm-text-3);
  font-size: 12px;
  font-weight: 400;
  letter-spacing: 0;
}

.lm-metric-value--bytes {
  font-size: 23px;
}

.lm-metric-value--text {
  font-size: 21px;
}

.lm-meter {
  height: 6px;
  margin: 10px 0 8px;
  overflow: hidden;
  border-radius: 999px;
  background: var(--lm-surface-2);
}

.lm-meter > span {
  display: block;
  height: 100%;
  border-radius: inherit;
  transition: width 0.3s ease;
}

.lm-meter > span.is-ok {
  background: var(--lm-success);
}

.lm-meter > span.is-warn {
  background: var(--lm-warning);
}

.lm-meter > span.is-danger {
  background: var(--lm-danger);
}

.lm-metric-foot {
  margin-top: auto;
  color: var(--lm-text-3);
  font-size: 11px;
  line-height: 1.5;
  font-variant-numeric: tabular-nums;
}

.lm-duo {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  margin-top: 8px;
}

.lm-duo-item {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
  font-variant-numeric: tabular-nums;
}

.lm-duo-item i {
  color: var(--lm-text-3);
  font-size: 11px;
  font-style: normal;
}

.lm-duo-item b {
  color: var(--lm-text);
  font-size: 16px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.lm-duo-item--down b {
  color: var(--lm-chart-net-down);
}

.lm-duo-item--up b {
  color: var(--lm-chart-net-up);
}

.lm-charts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-top: 16px;
}

.lm-chart-card {
  min-width: 0;
  padding: 14px 16px 12px;
  border: 1px solid var(--lm-border);
  border-radius: var(--lm-radius);
  background: var(--lm-surface);
  box-shadow: var(--lm-shadow);
}

.lm-chart-card--wide {
  grid-column: 1 / -1;
}

.lm-chart-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 4px;
}

.lm-chart-head h3 {
  margin: 0;
  color: var(--lm-text);
  font-size: 13.5px;
  font-weight: 600;
}

.lm-chart-head p {
  margin: 3px 0 0;
  color: var(--lm-text-3);
  font-size: 11px;
}

.lm-chart-head > span {
  color: var(--lm-text-3);
  font-size: 11px;
  white-space: nowrap;
}

.lm-chart-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 240px;
  color: var(--lm-text-3);
  font-size: 12px;
}

.lm-processes {
  margin-top: 16px;
}

.lm-form-hint {
  margin-left: 10px;
  color: var(--lm-text-3);
  font-size: 12px;
}

.lm-settings-note {
  padding: 10px 12px;
  border: 1px solid var(--lm-border);
  border-radius: 10px;
  background: var(--lm-surface-2);
  color: var(--lm-text-3);
  font-size: 12px;
  line-height: 1.7;
}

@media (max-width: 960px) {
  .lm-charts {
    grid-template-columns: minmax(0, 1fr);
  }

  .lm-chart-card--wide {
    grid-column: auto;
  }
}

@media (max-width: 640px) {
  .lm-header {
    gap: 12px;
  }

  .lm-title {
    font-size: 18px;
  }

  .lm-tools {
    width: 100%;
  }

  .lm-metric-value {
    font-size: 24px;
  }

  .lm-statusbar {
    padding: 12px;
  }
}
</style>
