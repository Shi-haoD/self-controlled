<script lang="ts" setup>
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from 'vue';

import { usePreferences } from '@vben/preferences';

import { ElMessage, ElMessageBox } from 'element-plus';

import {
  hostsApi,
  type HostCommandLog,
  type HostMetrics,
  type HostSavePayload,
  type ManagedHost,
} from '#/api/hosts';

import { useRoute, useRouter } from 'vue-router';

import ChartBox from '../local-ai/components/ChartBox.vue';
import HostCommandConsole from './components/HostCommandConsole.vue';
import HostFormDialog from './components/HostFormDialog.vue';
import HostStatusBadge from './components/HostStatusBadge.vue';
import LocalMonitorPanel from './components/LocalMonitorPanel.vue';

type HostStatus = 'disabled' | 'offline' | 'online' | 'pending' | 'stale';
type HostTab = 'logs' | 'overview' | 'terminal' | 'trends';
type SourceKey = 'local' | number;

interface TrendPoint {
  ts: number;
  cpu: number;
  mem: number;
  disk: number;
  netDown: number;
  netUp: number;
}

interface HostChartPalette {
  text: string;
  split: string;
  axis: string;
  tooltipBg: string;
  tooltipBorder: string;
  tooltipText: string;
  cpu: string;
  mem: string;
  disk: string;
  netDown: string;
  netUp: string;
}

const HOST_TABS: Array<{ key: HostTab; label: string }> = [
  { key: 'overview', label: '概览' },
  { key: 'trends', label: '资源趋势' },
  { key: 'terminal', label: '远程命令' },
  { key: 'logs', label: '命令记录' },
];

const STALE_AFTER_MS = 5 * 60 * 1000;

const FALLBACK_PALETTE: HostChartPalette = {
  text: '#909399',
  split: '#ebeef5',
  axis: '#dcdfe6',
  tooltipBg: '#ffffff',
  tooltipBorder: '#e4e7ed',
  tooltipText: '#606266',
  cpu: '#3b82f6',
  mem: '#16a36a',
  disk: '#d79922',
  netDown: '#0e9fba',
  netUp: '#8b5cf6',
};

const route = useRoute();
const router = useRouter();
const { isDark } = usePreferences();

const pageRef = ref<HTMLElement | null>(null);
const consoleRef = ref<InstanceType<typeof HostCommandConsole> | null>(null);

const hosts = ref<ManagedHost[]>([]);
const loadingHosts = ref(false);
const hostsError = ref('');
const ready = ref(false);
const selectedSource = ref<SourceKey | null>(null);
const testingId = ref<number | null>(null);

const metrics = ref<HostMetrics | null>(null);
const metricError = ref('');
const collecting = ref(false);
const autoRefresh = ref(true);
const samples = ref<TrendPoint[]>([]);
const lastUpdated = ref<Date | null>(null);

const logs = ref<HostCommandLog[]>([]);
const activeTab = ref<HostTab>('overview');

const dialogVisible = ref(false);
const saving = ref(false);
const editingHost = ref<ManagedHost | null>(null);

const now = ref(Date.now());
const palette = ref<HostChartPalette>({ ...FALLBACK_PALETTE });

let pollTimer: ReturnType<typeof setInterval> | null = null;
let nowTimer: ReturnType<typeof setInterval> | null = null;
let metricsRequestSeq = 0;

const isLocal = computed(() => selectedSource.value === 'local');
const selectedId = computed<number | null>(() =>
  typeof selectedSource.value === 'number' ? selectedSource.value : null,
);
const selectedHost = computed(
  () => hosts.value.find((h) => h.id === selectedId.value) || null,
);

const onlineCount = computed(
  () => hosts.value.filter((h) => hostStatus(h) === 'online').length,
);
const attentionCount = computed(
  () =>
    hosts.value.filter((h) => {
      const status = hostStatus(h);
      return status === 'offline' || status === 'pending' || status === 'stale';
    }).length,
);

const cpuPct = computed(() => clampPct(metrics.value?.cpuPercent));
const memPct = computed(() => pct(metrics.value?.memUsed, metrics.value?.memTotal));
const diskPct = computed(() => pct(metrics.value?.diskUsed, metrics.value?.diskTotal));
const swapPct = computed(() => pct(metrics.value?.swapUsed, metrics.value?.swapTotal));
const loadPct = computed(() => {
  const cores = metrics.value?.cores || 1;
  return Math.min(100, ((metrics.value?.load1 || 0) / cores) * 100);
});

const chartOption = computed(() => {
  const c = palette.value;
  const items = samples.value;
  return {
    animationDuration: 200,
    grid: { left: 44, right: 16, top: 30, bottom: 24 },
    tooltip: {
      trigger: 'axis',
      confine: true,
      backgroundColor: c.tooltipBg,
      borderColor: c.tooltipBorder,
      textStyle: { color: c.tooltipText },
    },
    legend: {
      top: 0,
      itemWidth: 14,
      itemHeight: 8,
      textStyle: { fontSize: 11, color: c.text },
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: items.map((i) => fmtClock(i.ts)),
      axisLabel: { color: c.text, fontSize: 10, hideOverlap: true },
      axisLine: { lineStyle: { color: c.axis } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      axisLabel: { color: c.text, fontSize: 10, formatter: '{value}%' },
      splitLine: { lineStyle: { color: c.split } },
    },
    series: [
      {
        name: 'CPU %',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => i.cpu),
        lineStyle: { width: 2, color: c.cpu },
        itemStyle: { color: c.cpu },
        areaStyle: { color: c.cpu, opacity: 0.1 },
      },
      {
        name: '内存 %',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => i.mem),
        lineStyle: { width: 2, color: c.mem },
        itemStyle: { color: c.mem },
      },
      {
        name: '磁盘 %',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => i.disk),
        lineStyle: { width: 2, color: c.disk },
        itemStyle: { color: c.disk },
      },
    ],
  };
});

const netOption = computed(() => {
  const c = palette.value;
  const items = samples.value;
  return {
    animationDuration: 200,
    grid: { left: 58, right: 16, top: 30, bottom: 24 },
    tooltip: {
      trigger: 'axis',
      confine: true,
      backgroundColor: c.tooltipBg,
      borderColor: c.tooltipBorder,
      textStyle: { color: c.tooltipText },
    },
    legend: {
      top: 0,
      itemWidth: 14,
      itemHeight: 8,
      textStyle: { fontSize: 11, color: c.text },
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: items.map((i) => fmtClock(i.ts)),
      axisLabel: { color: c.text, fontSize: 10, hideOverlap: true },
      axisLine: { lineStyle: { color: c.axis } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      min: 0,
      axisLabel: {
        color: c.text,
        fontSize: 10,
        formatter: (v: number) => (v >= 1024 ? (v / 1024).toFixed(1) + 'M' : v + 'K'),
      },
      splitLine: { lineStyle: { color: c.split } },
    },
    series: [
      {
        name: '下行 KB/s',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number((i.netDown / 1024).toFixed(2))),
        lineStyle: { width: 2, color: c.netDown },
        itemStyle: { color: c.netDown },
        areaStyle: { color: c.netDown, opacity: 0.1 },
      },
      {
        name: '上行 KB/s',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number((i.netUp / 1024).toFixed(2))),
        lineStyle: { width: 2, color: c.netUp },
        itemStyle: { color: c.netUp },
      },
    ],
  };
});

function pct(used?: number, total?: number): number {
  if (!total) return 0;
  return Math.min(100, Math.round(((used || 0) / total) * 1000) / 10);
}

function clampPct(value?: number): number {
  return Math.min(100, Math.max(0, Number(value || 0)));
}

function meterClass(value: number): string {
  if (value >= 85) return 'is-danger';
  if (value >= 60) return 'is-warn';
  return 'is-ok';
}

function fmtBytes(n?: number): string {
  if (!n) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = n;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i += 1;
  }
  return value.toFixed(value >= 100 ? 0 : 1) + ' ' + units[i];
}

function fmtSpeed(n?: number): string {
  return fmtBytes(n || 0) + '/s';
}

function fmtDuration(seconds?: number): string {
  const s = Math.floor(seconds || 0);
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (d > 0) return d + ' 天 ' + h + ' 小时';
  if (h > 0) return h + ' 小时 ' + m + ' 分钟';
  return m + ' 分钟';
}

function fmtClock(ts: number): string {
  const d = new Date(ts);
  return d.toTimeString().slice(0, 8);
}

function fmtTime(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('zh-CN', { hour12: false });
}

function osLabel(h: ManagedHost): string {
  return h.osType === 'windows' ? 'Windows' : 'Linux';
}

function hostInitial(h: ManagedHost): string {
  const name = (h.name || h.host || '?').trim();
  return name ? name.slice(0, 1).toUpperCase() : '?';
}

function hostStatus(h: ManagedHost): HostStatus {
  if (!h.enabled) return 'disabled';
  if (h.lastStatus === 'online') {
    const checked = h.lastCheckAt ? Date.parse(h.lastCheckAt) : Number.NaN;
    if (Number.isFinite(checked) && now.value - checked > STALE_AFTER_MS) return 'stale';
    return 'online';
  }
  if (h.lastStatus === 'offline') return 'offline';
  return 'pending';
}

function querySourceText(): string | null {
  const raw = route.query.source;
  const text = Array.isArray(raw) ? raw[0] : raw;
  return typeof text === 'string' && text.length > 0 ? text : null;
}

function chosenFromQuery(): SourceKey | null {
  const text = querySourceText();
  if (!text) return null;
  if (text === 'local') return 'local';
  if (/^\d+$/.test(text)) {
    const id = Number(text);
    if (hosts.value.some((h) => h.id === id)) return id;
  }
  return null;
}

function syncSourceToUrl(next: SourceKey) {
  const text = String(next);
  if (querySourceText() === text) return;
  void router.replace({ path: route.path, query: { ...route.query, source: text } });
}

function applySourceFromQuery() {
  if (!ready.value) return;
  const chosen = chosenFromQuery() ?? 'local';
  if (selectedSource.value !== chosen) applySource(chosen, false);
  if (querySourceText() !== String(chosen)) syncSourceToUrl(chosen);
}

function applySource(next: SourceKey, syncUrl = true) {
  let target: SourceKey = next;
  if (target !== 'local' && !hosts.value.some((h) => h.id === target)) {
    target = 'local';
  }
  const changed = selectedSource.value !== target;
  if (changed) {
    selectedSource.value = target;
    metricsRequestSeq += 1;
    metrics.value = null;
    metricError.value = '';
    samples.value = [];
    logs.value = [];
    lastUpdated.value = null;
    collecting.value = false;
    activeTab.value = 'overview';
    stopTimer();
  }
  if (target === 'local') {
    stopTimer();
  } else if (changed) {
    void fetchMetrics();
    void fetchLogs();
    startTimer();
  }
  if (syncUrl) syncSourceToUrl(target);
}

function selectSource(next: SourceKey) {
  applySource(next, true);
}

function stopTimer() {
  if (pollTimer !== null) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function startTimer() {
  stopTimer();
  if (!autoRefresh.value || selectedId.value === null) return;
  pollTimer = setInterval(() => {
    if (selectedId.value !== null && !collecting.value) void fetchMetrics(true);
  }, 5000);
}

async function loadHosts() {
  loadingHosts.value = true;
  hostsError.value = '';
  try {
    hosts.value = (await hostsApi.list()) || [];
    if (
      ready.value &&
      typeof selectedSource.value === 'number' &&
      !hosts.value.some((h) => h.id === selectedSource.value)
    ) {
      applySource('local', true);
    }
  } catch (error: any) {
    hostsError.value = error?.message || '加载主机列表失败';
    ElMessage.error(hostsError.value);
  } finally {
    loadingHosts.value = false;
  }
}

async function refreshHostList() {
  await loadHosts();
}

async function fetchMetrics(silent = false) {
  const id = selectedId.value;
  if (id === null) return;
  const seq = ++metricsRequestSeq;
  collecting.value = true;
  try {
    const data = await hostsApi.metrics(id);
    if (seq !== metricsRequestSeq || selectedId.value !== id) return;
    metrics.value = data;
    metricError.value = '';
    lastUpdated.value = new Date();
    const mem = pct(data.memUsed, data.memTotal);
    const disk = pct(data.diskUsed, data.diskTotal);
    samples.value.push({
      ts: Date.now(),
      cpu: Number((data.cpuPercent || 0).toFixed(2)),
      mem,
      disk,
      netDown: data.netDown || 0,
      netUp: data.netUp || 0,
    });
    if (samples.value.length > 60) {
      samples.value.splice(0, samples.value.length - 60);
    }
    const host = hosts.value.find((h) => h.id === id);
    if (host) {
      host.lastStatus = 'online';
      host.lastCheckAt = data.timestamp || new Date().toISOString();
    }
  } catch (error: any) {
    if (seq !== metricsRequestSeq || selectedId.value !== id) return;
    metricError.value = error?.message || '采集监控数据失败';
    const host = hosts.value.find((h) => h.id === id);
    if (host) {
      host.lastStatus = 'offline';
      host.lastCheckAt = new Date().toISOString();
      host.lastMessage = metricError.value;
    }
    if (!silent) ElMessage.error(metricError.value);
  } finally {
    if (seq === metricsRequestSeq) collecting.value = false;
  }
}

async function fetchLogs() {
  const id = selectedId.value;
  if (id === null) return;
  try {
    const res = await hostsApi.logs(id);
    if (selectedId.value === id) logs.value = res || [];
  } catch {
    // 忽略日志加载失败，不影响主机指标展示
  }
}

async function testHost(h: ManagedHost) {
  testingId.value = h.id;
  try {
    const res = await hostsApi.test(h.id);
    ElMessage.success('连接成功（' + res.latencyMs + ' ms）');
    h.lastStatus = 'online';
    h.lastCheckAt = new Date().toISOString();
    h.lastMessage = res.message || '连接成功';
    if (selectedId.value === h.id) void fetchMetrics(true);
  } catch (error: any) {
    ElMessage.error(error?.message || '连接失败');
    h.lastStatus = 'offline';
    h.lastCheckAt = new Date().toISOString();
    h.lastMessage = error?.message || '连接失败';
  } finally {
    testingId.value = null;
  }
}

async function removeHost(h: ManagedHost) {
  try {
    await ElMessageBox.confirm(
      '确认删除主机「' + h.name + '」？删除后无法恢复。',
      '删除主机',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
      },
    );
  } catch {
    return;
  }
  try {
    await hostsApi.remove(h.id);
    ElMessage.success('已删除');
    if (selectedSource.value === h.id) applySource('local', true);
    await loadHosts();
  } catch (error: any) {
    ElMessage.error(error?.message || '删除失败');
  }
}

function openCreate() {
  editingHost.value = null;
  dialogVisible.value = true;
}

function openEdit(h: ManagedHost) {
  editingHost.value = h;
  dialogVisible.value = true;
}

async function saveHost(payload: HostSavePayload) {
  if (saving.value) return;
  saving.value = true;
  try {
    if (editingHost.value) {
      const id = editingHost.value.id;
      await hostsApi.update(id, payload);
      ElMessage.success('主机已更新');
      dialogVisible.value = false;
      await loadHosts();
      if (selectedSource.value === id) void fetchMetrics(true);
    } else {
      const created = await hostsApi.create(payload);
      ElMessage.success('主机已新增');
      dialogVisible.value = false;
      await loadHosts();
      applySource(created.id, true);
    }
  } catch (error: any) {
    ElMessage.error(error?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

function reuseFromLog(log: HostCommandLog) {
  activeTab.value = 'terminal';
  consoleRef.value?.reuseLog(log);
}

function readChartPalette() {
  const el = pageRef.value;
  if (!el) return;
  const styles = getComputedStyle(el);
  const read = (name: string, fallback: string) =>
    styles.getPropertyValue(name).trim() || fallback;
  palette.value = {
    text: read('--host-chart-text', FALLBACK_PALETTE.text),
    split: read('--host-chart-split', FALLBACK_PALETTE.split),
    axis: read('--host-chart-axis', FALLBACK_PALETTE.axis),
    tooltipBg: read('--host-chart-tooltip-bg', FALLBACK_PALETTE.tooltipBg),
    tooltipBorder: read('--host-chart-tooltip-border', FALLBACK_PALETTE.tooltipBorder),
    tooltipText: read('--host-chart-tooltip-text', FALLBACK_PALETTE.tooltipText),
    cpu: read('--host-chart-cpu', FALLBACK_PALETTE.cpu),
    mem: read('--host-chart-mem', FALLBACK_PALETTE.mem),
    disk: read('--host-chart-disk', FALLBACK_PALETTE.disk),
    netDown: read('--host-chart-net-down', FALLBACK_PALETTE.netDown),
    netUp: read('--host-chart-net-up', FALLBACK_PALETTE.netUp),
  };
}

watch(autoRefresh, (on) => {
  if (on) startTimer();
  else stopTimer();
});

watch(activeTab, (tab) => {
  if (tab === 'logs') void fetchLogs();
});

watch(
  () => route.query.source,
  () => {
    if (ready.value) applySourceFromQuery();
  },
);

watch(isDark, async () => {
  await nextTick();
  readChartPalette();
});

onMounted(async () => {
  nowTimer = setInterval(() => {
    now.value = Date.now();
  }, 30000);
  await nextTick();
  readChartPalette();
  await loadHosts();
  ready.value = true;
  applySourceFromQuery();
});

onBeforeUnmount(() => {
  stopTimer();
  if (nowTimer !== null) {
    clearInterval(nowTimer);
    nowTimer = null;
  }
  metricsRequestSeq += 1;
});
</script>

<template>
  <div ref="pageRef" class="hosts-page">
    <div class="hosts-inner">
      <header class="hosts-hero">
        <div class="hero-copy">
          <div class="hero-kicker">INFRASTRUCTURE · SERVER OPERATIONS</div>
          <h1 class="hero-title">主机与服务器监控</h1>
          <p class="hero-desc">
            统一管理 SSH 主机与本机监控：实时指标、资源趋势、远程命令与命令记录。
            原独立「服务器监控」已整合到这里。
          </p>
        </div>
        <div class="hero-stats" aria-label="主机概况">
          <div class="hero-stat">
            <span class="hero-stat-label">SSH 主机</span>
            <strong class="hero-stat-value">{{ hosts.length }}</strong>
          </div>
          <div class="hero-stat">
            <span class="hero-stat-label">在线</span>
            <strong class="hero-stat-value">{{ onlineCount }}</strong>
          </div>
          <div class="hero-stat" :class="{ 'hero-stat--attention': attentionCount > 0 }">
            <span class="hero-stat-label">需关注</span>
            <strong class="hero-stat-value">{{ attentionCount }}</strong>
          </div>
        </div>
      </header>

      <div class="hosts-layout">
        <aside class="source-panel" aria-label="监控来源">
          <header class="source-panel-head">
            <div>
              <h2 class="source-panel-title">监控来源</h2>
              <p class="source-panel-sub">本机与 SSH 主机统一入口</p>
            </div>
            <el-button type="primary" size="small" @click="openCreate">新增主机</el-button>
          </header>

          <button
            type="button"
            class="source-card source-card--local"
            :class="{ 'is-active': isLocal }"
            :aria-pressed="isLocal"
            @click="selectSource('local')"
          >
            <span class="source-card-top">
              <span class="source-card-name">本机 · self 后端宿主机</span>
              <span class="source-builtin">系统内置</span>
            </span>
            <span class="source-card-meta">无需 SSH · 由 self 后端直接采样</span>
            <span class="source-card-foot">
              <span class="source-os">本机</span>
              <span class="source-remark">CPU / 内存 / 磁盘 / 网络 / Top 8</span>
            </span>
          </button>

          <div class="source-list" aria-label="SSH 主机列表">
            <div v-if="hostsError" class="inline-error source-error" role="alert">
              <span class="inline-error-text">{{ hostsError }}</span>
              <el-button size="small" @click="refreshHostList">重试</el-button>
            </div>
            <div v-if="loadingHosts && hosts.length === 0" class="source-loading">
              正在加载主机列表…
            </div>
            <div
              v-if="!loadingHosts && hosts.length === 0 && !hostsError"
              class="source-empty"
            >
              还没有 SSH 主机，点击「新增主机」接入服务器或个人电脑。
            </div>
            <div
              v-for="h in hosts"
              :key="h.id"
              class="source-card"
              :class="{ 'is-active': selectedSource === h.id }"
              role="button"
              tabindex="0"
              :aria-current="selectedSource === h.id ? 'true' : undefined"
              @click="selectSource(h.id)"
              @keydown.enter.self="selectSource(h.id)"
              @keydown.space.self.prevent="selectSource(h.id)"
            >
              <div class="source-card-top">
                <span class="source-card-name">{{ h.name }}</span>
                <HostStatusBadge
                  :status="hostStatus(h)"
                  :title="hostStatus(h) === 'stale' ? '最近一次检测已超过 5 分钟' : undefined"
                />
              </div>
              <div class="source-card-meta">{{ h.username }}@{{ h.host }}:{{ h.port }}</div>
              <div class="source-card-foot">
                <span class="source-os">{{ osLabel(h) }}</span>
                <span class="source-remark">{{ h.remark || '未填写备注' }}</span>
              </div>
              <div class="source-card-actions" @click.stop>
                <el-button
                  text
                  size="small"
                  :loading="testingId === h.id"
                  @click.stop="testHost(h)"
                >
                  测试连接
                </el-button>
                <el-button text size="small" @click.stop="openEdit(h)">编辑</el-button>
                <el-button text size="small" type="danger" @click.stop="removeHost(h)">
                  删除
                </el-button>
              </div>
            </div>
          </div>

          <footer class="source-panel-foot">
            <el-button size="small" :loading="loadingHosts" @click="refreshHostList">
              刷新列表
            </el-button>
            <span>{{ hosts.length }} 台 SSH 主机</span>
          </footer>
        </aside>

        <main class="host-workspace">
          <div v-if="!ready" class="workspace-placeholder">
            正在加载主机列表与监控来源…
          </div>

          <LocalMonitorPanel v-else-if="isLocal" />

          <template v-else-if="selectedHost">
            <section class="host-hero">
              <div class="host-hero-main">
                <div class="host-identity">
                  <span class="host-avatar" aria-hidden="true">
                    {{ hostInitial(selectedHost) }}
                  </span>
                  <div class="host-identity-text">
                    <div class="host-title-line">
                      <h2>{{ selectedHost.name }}</h2>
                      <HostStatusBadge
                        :status="hostStatus(selectedHost)"
                        :title="
                          hostStatus(selectedHost) === 'stale'
                            ? '最近一次检测已超过 5 分钟'
                            : undefined
                        "
                      />
                    </div>
                    <div class="host-address">
                      {{ selectedHost.username }}@{{ selectedHost.host }}:{{
                        selectedHost.port
                      }}
                      <span class="host-tag">SSH</span>
                      <span class="host-tag">{{ osLabel(selectedHost) }}</span>
                    </div>
                  </div>
                </div>
                <div class="host-hero-actions">
                  <label class="host-autorefresh">
                    <el-switch v-model="autoRefresh" size="small" />
                    <span>自动刷新 5s</span>
                  </label>
                  <el-button
                    size="small"
                    :loading="testingId === selectedHost.id"
                    @click="testHost(selectedHost)"
                  >
                    测试连接
                  </el-button>
                  <el-button size="small" :loading="collecting" @click="fetchMetrics()">
                    刷新指标
                  </el-button>
                  <el-button size="small" @click="openEdit(selectedHost)">编辑</el-button>
                </div>
              </div>

              <p v-if="selectedHost.remark" class="host-remark">{{ selectedHost.remark }}</p>

              <div class="host-hero-meta">
                <span><i>最近检测</i>{{ fmtTime(selectedHost.lastCheckAt) }}</span>
                <span><i>最近消息</i>{{ selectedHost.lastMessage || '尚未检测' }}</span>
                <span><i>系统</i>{{ metrics?.os || '—' }}</span>
                <span><i>主机名</i>{{ metrics?.hostname || '—' }}</span>
                <span>
                  <i>最近更新</i>
                  {{
                    lastUpdated
                      ? lastUpdated.toLocaleTimeString('zh-CN', { hour12: false })
                      : '—'
                  }}
                </span>
              </div>
            </section>

            <div class="host-tabs">
              <div class="segmented" role="tablist" aria-label="主机视图">
                <button
                  v-for="tab in HOST_TABS"
                  :key="tab.key"
                  type="button"
                  role="tab"
                  class="segmented-btn"
                  :class="{ active: activeTab === tab.key }"
                  :aria-selected="activeTab === tab.key"
                  @click="activeTab = tab.key"
                >
                  {{ tab.label
                  }}<span
                    v-if="tab.key === 'logs' && logs.length"
                    class="segmented-count"
                    >{{ logs.length }}</span
                  >
                </button>
              </div>
              <span class="host-tabs-hint">
                SSH 远程采集 · 每 5 秒刷新 · 最近 60 次采样
              </span>
            </div>

            <div v-if="metricError" class="inline-error metric-error" role="alert">
              <span class="inline-error-text">监控数据获取失败：{{ metricError }}</span>
              <el-button size="small" @click="fetchMetrics()">重试</el-button>
            </div>

            <div
              v-if="activeTab === 'overview'"
              class="host-tabpanel"
              role="tabpanel"
              aria-label="概览"
            >
              <div class="hm-grid">
                <article class="hm-card">
                  <div class="hm-head">
                    <span class="hm-label">CPU 使用率</span>
                    <span class="hm-aux">{{ metrics ? metrics.cores + ' 核' : '—' }}</span>
                  </div>
                  <div class="hm-value">
                    {{ metrics ? metrics.cpuPercent.toFixed(1) : '—'
                    }}<small v-if="metrics">%</small>
                  </div>
                  <div class="hm-meter">
                    <span :class="meterClass(cpuPct)" :style="{ width: cpuPct + '%' }"></span>
                  </div>
                  <div class="hm-foot">远程采集 · 按 CPU 使用率</div>
                </article>

                <article class="hm-card">
                  <div class="hm-head">
                    <span class="hm-label">内存</span>
                    <span class="hm-aux">{{ metrics ? memPct.toFixed(1) + '%' : '—' }}</span>
                  </div>
                  <div class="hm-value hm-value--bytes">
                    {{ metrics ? fmtBytes(metrics.memUsed) : '—'
                    }}<small v-if="metrics"> / {{ fmtBytes(metrics.memTotal) }}</small>
                  </div>
                  <div class="hm-meter">
                    <span :class="meterClass(memPct)" :style="{ width: memPct + '%' }"></span>
                  </div>
                  <div class="hm-foot">
                    Swap
                    {{
                      metrics
                        ? swapPct.toFixed(1) +
                          '% · ' +
                          fmtBytes(metrics.swapUsed) +
                          ' / ' +
                          fmtBytes(metrics.swapTotal)
                        : '—'
                    }}
                  </div>
                </article>

                <article class="hm-card">
                  <div class="hm-head">
                    <span class="hm-label">磁盘用量</span>
                    <span class="hm-aux">{{ metrics ? diskPct.toFixed(1) + '%' : '—' }}</span>
                  </div>
                  <div class="hm-value hm-value--bytes">
                    {{ metrics ? fmtBytes(metrics.diskUsed) : '—'
                    }}<small v-if="metrics"> / {{ fmtBytes(metrics.diskTotal) }}</small>
                  </div>
                  <div class="hm-meter">
                    <span :class="meterClass(diskPct)" :style="{ width: diskPct + '%' }"></span>
                  </div>
                  <div class="hm-foot">根分区用量 · 来自远程主机</div>
                </article>

                <article class="hm-card">
                  <div class="hm-head">
                    <span class="hm-label">系统负载</span>
                    <span class="hm-aux">{{ metrics ? metrics.cores + ' 核' : '—' }}</span>
                  </div>
                  <div class="hm-value">
                    {{ metrics ? metrics.load1.toFixed(2) : '—'
                    }}<small v-if="metrics">1 分钟</small>
                  </div>
                  <div class="hm-meter">
                    <span :class="meterClass(loadPct)" :style="{ width: loadPct + '%' }"></span>
                  </div>
                  <div class="hm-foot">
                    5 分钟 {{ metrics ? metrics.load5.toFixed(2) : '—' }} · 15 分钟
                    {{ metrics ? metrics.load15.toFixed(2) : '—' }} · 按核心数归一
                  </div>
                </article>

                <article class="hm-card">
                  <div class="hm-head">
                    <span class="hm-label">运行时长</span>
                    <span class="hm-aux">系统启动至今</span>
                  </div>
                  <div class="hm-value hm-value--text">
                    {{ metrics ? fmtDuration(metrics.uptimeSeconds) : '—' }}
                  </div>
                  <div class="hm-foot">远程采集 · {{ metrics?.os || '—' }}</div>
                </article>

                <article class="hm-card">
                  <div class="hm-head">
                    <span class="hm-label">网络速率</span>
                    <span class="hm-aux">实时吞吐</span>
                  </div>
                  <div class="hm-duo">
                    <span class="hm-duo-item hm-duo-item--down">
                      <i>↓ 下行</i>
                      <b>{{ metrics ? fmtSpeed(metrics.netDown) : '—' }}</b>
                    </span>
                    <span class="hm-duo-item hm-duo-item--up">
                      <i>↑ 上行</i>
                      <b>{{ metrics ? fmtSpeed(metrics.netUp) : '—' }}</b>
                    </span>
                  </div>
                  <div class="hm-foot">字节/秒，由 SSH 远程指标采集</div>
                </article>
              </div>

              <div class="hm-note">
                <span class="hm-note-mark" aria-hidden="true">i</span>
                <span>
                  SSH 主机展示远程采集可得的实时指标。磁盘 IO、进程 Top 8 等本机专属
                  /proc 数据，请在左侧「本机 · self 后端宿主机」查看；不会为 SSH
                  主机显示或补零这些字段。
                </span>
              </div>
            </div>

            <div
              v-if="activeTab === 'trends'"
              class="host-tabpanel"
              role="tabpanel"
              aria-label="资源趋势"
            >
              <div class="host-panel-head">
                <div>
                  <h3>资源使用趋势</h3>
                  <p>最近 60 次采样（每次 5 秒）；切换主机后从新的采样重新累积。</p>
                </div>
                <span class="host-panel-count">{{ samples.length }} / 60 点</span>
              </div>
              <div class="trend-grid">
                <div class="trend-card">
                  <div class="trend-card-head">
                    <h4>CPU / 内存 / 磁盘</h4>
                    <span class="trend-card-sub">使用率 %</span>
                  </div>
                  <ChartBox v-if="samples.length" :option="chartOption" height="230px" />
                  <div v-else class="chart-empty">暂无采样数据，点击「刷新指标」开始采集</div>
                </div>
                <div class="trend-card">
                  <div class="trend-card-head">
                    <h4>网络速率</h4>
                    <span class="trend-card-sub">下行 / 上行</span>
                  </div>
                  <ChartBox v-if="samples.length" :option="netOption" height="230px" />
                  <div v-else class="chart-empty">暂无采样数据，点击「刷新指标」开始采集</div>
                </div>
              </div>
            </div>

            <div
              v-show="activeTab === 'terminal'"
              class="host-tabpanel"
              role="tabpanel"
              aria-label="远程命令"
            >
              <HostCommandConsole
                ref="consoleRef"
                :key="selectedHost.id"
                :host="selectedHost"
                :logs="logs"
                @executed="fetchLogs"
              />
            </div>

            <div
              v-if="activeTab === 'logs'"
              class="host-tabpanel"
              role="tabpanel"
              aria-label="命令记录"
            >
              <div class="host-panel-head">
                <div>
                  <h3>命令记录</h3>
                  <p>最近的 SSH 远程命令输出、退出码与耗时。</p>
                </div>
                <span class="host-panel-count">{{ logs.length }} 条</span>
              </div>
              <div v-if="logs.length === 0" class="host-empty">暂无命令记录</div>
              <div v-else class="log-list">
                <article v-for="log in logs" :key="log.id" class="log-item">
                  <div class="log-item-head">
                    <span class="log-index">#{{ log.id }}</span>
                    <code class="log-cmd">{{ log.command }}</code>
                    <span
                      class="log-exit"
                      :class="log.exitCode === 0 ? 'is-ok' : 'is-fail'"
                    >
                      退出码 {{ log.exitCode }}
                    </span>
                    <span class="log-meta">{{ log.durationMs }} ms</span>
                    <span v-if="log.username" class="log-meta">{{ log.username }}</span>
                    <span class="log-meta">{{ fmtTime(log.createdAt) }}</span>
                    <el-button text size="small" type="primary" @click="reuseFromLog(log)">
                      复用命令
                    </el-button>
                  </div>
                  <details class="log-details">
                    <summary>查看输出</summary>
                    <pre class="log-output">{{ log.output || '(无输出)' }}</pre>
                  </details>
                </article>
              </div>
            </div>
          </template>

          <div v-else class="workspace-placeholder">请选择左侧的监控来源。</div>
        </main>
      </div>
    </div>

    <HostFormDialog
      v-model="dialogVisible"
      :editing-host="editingHost"
      :saving="saving"
      @submit="saveHost"
    />
  </div>
</template>

<style scoped>
.hosts-page {
  --hosts-shadow: 0 1px 2px rgba(16, 24, 40, 0.04), 0 10px 24px -20px rgba(16, 24, 40, 0.25);
  --host-chart-text: var(--el-text-color-secondary, #909399);
  --host-chart-split: var(--el-border-color-lighter, #ebeef5);
  --host-chart-axis: var(--el-border-color, #dcdfe6);
  --host-chart-tooltip-bg: var(--el-bg-color-overlay, #ffffff);
  --host-chart-tooltip-border: var(--el-border-color-light, #e4e7ed);
  --host-chart-tooltip-text: var(--el-text-color-regular, #606266);
  --host-chart-cpu: #3b82f6;
  --host-chart-mem: #16a36a;
  --host-chart-disk: #d79922;
  --host-chart-net-down: #0e9fba;
  --host-chart-net-up: #8b5cf6;

  box-sizing: border-box;
  height: calc(100vh - 88px);
  overflow-y: auto;
  padding: 20px 20px 32px;
  background: var(--el-bg-color-page, #f5f7fa);
  color: var(--el-text-color-primary, #303133);
  font-size: 13px;
}

:global(html.dark) .hosts-page {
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
  --el-color-success-light-7: rgba(94, 203, 138, 0.3);
  --el-color-warning-light-9: rgba(229, 180, 90, 0.14);
  --el-color-warning-light-7: rgba(229, 180, 90, 0.3);
  --el-color-danger-light-9: rgba(242, 124, 124, 0.14);
  --el-color-danger-light-7: rgba(242, 124, 124, 0.3);
  --host-chart-text: #929bad;
  --host-chart-split: #2a303c;
  --host-chart-axis: #3a4252;
  --host-chart-tooltip-bg: #1d222c;
  --host-chart-tooltip-border: #343c4c;
  --host-chart-tooltip-text: #e2e6ef;
  --host-chart-cpu: #6ea8ff;
  --host-chart-mem: #5ecb8a;
  --host-chart-disk: #e0b45c;
  --host-chart-net-down: #4cc3e8;
  --host-chart-net-up: #b08cff;
  --hosts-shadow: 0 1px 2px rgba(0, 0, 0, 0.3), 0 10px 24px -20px rgba(0, 0, 0, 0.6);
}

.hosts-inner {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-width: 1680px;
  margin: 0 auto;
}

.hosts-hero {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 16px 24px;
  padding: 22px 24px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 18px;
  background: var(--el-bg-color, #ffffff);
  box-shadow: var(--hosts-shadow);
}

.hero-copy {
  flex: 1 1 420px;
  min-width: 0;
}

.hero-kicker {
  margin-bottom: 6px;
  color: var(--el-color-primary, #409eff);
  font-size: 11px;
  font-weight: 650;
  letter-spacing: 0.08em;
}

.hero-title {
  margin: 0;
  font-size: 24px;
  font-weight: 680;
  line-height: 1.25;
  letter-spacing: -0.02em;
}

.hero-desc {
  max-width: 760px;
  margin: 8px 0 0;
  color: var(--el-text-color-secondary, #909399);
  font-size: 13px;
  line-height: 1.65;
}

.hero-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.hero-stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 96px;
  padding: 10px 16px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 12px;
  background: var(--el-fill-color-lighter, #fafafa);
}

.hero-stat-label {
  color: var(--el-text-color-secondary, #909399);
  font-size: 11px;
  white-space: nowrap;
}

.hero-stat-value {
  font-size: 22px;
  font-weight: 650;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
}

.hero-stat--attention .hero-stat-value {
  color: var(--el-color-warning, #e6a23c);
}

.hosts-layout {
  display: grid;
  grid-template-columns: 320px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.source-panel {
  min-width: 0;
  padding: 16px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 16px;
  background: var(--el-bg-color, #ffffff);
  box-shadow: var(--hosts-shadow);
}

.source-panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}

.source-panel-title {
  margin: 0;
  font-size: 14px;
  font-weight: 650;
}

.source-panel-sub {
  margin: 3px 0 0;
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
}

.source-card {
  display: block;
  box-sizing: border-box;
  width: 100%;
  padding: 12px 12px 8px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 12px;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s ease, background-color 0.16s ease, box-shadow 0.16s ease;
}

.source-card:hover {
  border-color: var(--el-color-primary-light-5, #a0cfff);
}

.source-card:focus-visible {
  outline: 2px solid var(--el-color-primary, #409eff);
  outline-offset: 2px;
}

.source-card.is-active {
  border-color: var(--el-color-primary, #409eff);
  background: var(--el-color-primary-light-9, #ecf5ff);
  box-shadow: inset 0 0 0 1px var(--el-color-primary, #409eff);
}

.source-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}

.source-card-name {
  min-width: 0;
  overflow: hidden;
  color: var(--el-text-color-primary, #303133);
  font-size: 13.5px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-builtin {
  flex: 0 0 auto;
  padding: 1px 7px;
  border: 1px solid var(--el-color-primary-light-7, #c6e2ff);
  border-radius: 999px;
  background: var(--el-bg-color, #ffffff);
  color: var(--el-color-primary, #409eff);
  font-size: 10.5px;
  font-weight: 550;
  line-height: 1.6;
}

.source-card-meta {
  margin-top: 5px;
  overflow: hidden;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.source-card-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  margin-top: 6px;
}

.source-os {
  flex: 0 0 auto;
  padding: 1px 6px;
  border-radius: 5px;
  background: var(--el-fill-color, #f0f2f5);
  color: var(--el-text-color-regular, #606266);
  font-size: 10.5px;
}

.source-remark {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-card-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 0;
  margin-top: 2px;
}

.source-card-actions .el-button + .el-button {
  margin-left: 0;
}

.source-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 8px;
}

.source-loading {
  padding: 14px 4px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
}

.source-empty {
  padding: 14px 12px;
  border: 1px dashed var(--el-border-color-light, #e4e7ed);
  border-radius: 10px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  line-height: 1.6;
}

.source-error {
  margin-bottom: 2px;
}

.source-panel-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--el-border-color-lighter, #ebeef5);
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
}

.inline-error {
  display: flex;
  box-sizing: border-box;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  padding: 8px 12px;
  border: 1px solid var(--el-color-danger-light-7, #fbc4c4);
  border-radius: 9px;
  background: var(--el-color-danger-light-9, #fef0f0);
  color: var(--el-color-danger, #f56c6c);
  font-size: 12px;
  line-height: 1.5;
}

.inline-error-text {
  min-width: 0;
  overflow-wrap: anywhere;
}

.metric-error {
  margin-top: 12px;
}

.host-workspace {
  min-width: 0;
}

.workspace-placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 360px;
  border: 1px dashed var(--el-border-color-light, #e4e7ed);
  border-radius: 16px;
  background: var(--el-bg-color, #ffffff);
  color: var(--el-text-color-secondary, #909399);
  font-size: 13px;
}

.host-hero {
  padding: 18px 20px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 16px;
  background: var(--el-bg-color, #ffffff);
  box-shadow: var(--hosts-shadow);
}

.host-hero-main {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
}

.host-identity {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.host-avatar {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border: 1px solid var(--el-color-primary-light-7, #c6e2ff);
  border-radius: 12px;
  background: var(--el-color-primary-light-9, #ecf5ff);
  color: var(--el-color-primary, #409eff);
  font-size: 18px;
  font-weight: 700;
}

.host-identity-text {
  min-width: 0;
}

.host-title-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.host-title-line h2 {
  margin: 0;
  font-size: 19px;
  font-weight: 650;
  line-height: 1.3;
  overflow-wrap: anywhere;
}

.host-address {
  margin-top: 4px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.host-tag {
  display: inline-block;
  margin-left: 6px;
  padding: 1px 6px;
  border: 1px solid var(--el-border-color-light, #e4e7ed);
  border-radius: 5px;
  color: var(--el-text-color-regular, #606266);
  font-size: 10.5px;
}

.host-hero-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.host-hero-actions .el-button + .el-button {
  margin-left: 0;
}

.host-autorefresh {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  white-space: nowrap;
}

.host-remark {
  margin: 12px 0 0;
  padding-left: 12px;
  border-left: 2px solid var(--el-border-color-light, #e4e7ed);
  color: var(--el-text-color-regular, #606266);
  font-size: 12.5px;
  line-height: 1.6;
}

.host-hero-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 20px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--el-border-color-lighter, #ebeef5);
  color: var(--el-text-color-regular, #606266);
  font-size: 12px;
  line-height: 1.5;
}

.host-hero-meta span {
  min-width: 0;
  overflow-wrap: anywhere;
}

.host-hero-meta i {
  margin-right: 5px;
  color: var(--el-text-color-secondary, #909399);
  font-style: normal;
}

.host-tabs {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 14px;
}

.segmented {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 2px;
  padding: 3px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 11px;
  background: var(--el-fill-color-light, #f5f7fa);
}

.segmented-btn {
  padding: 6px 14px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--el-text-color-secondary, #909399);
  font: inherit;
  font-size: 12.5px;
  white-space: nowrap;
  cursor: pointer;
  transition: background-color 0.16s ease, color 0.16s ease;
}

.segmented-btn:hover {
  color: var(--el-text-color-primary, #303133);
}

.segmented-btn.active {
  background: var(--el-bg-color, #ffffff);
  color: var(--el-color-primary, #409eff);
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(16, 24, 40, 0.1);
}

.segmented-count {
  display: inline-block;
  min-width: 16px;
  margin-left: 4px;
  padding: 0 5px;
  border-radius: 999px;
  background: var(--el-color-primary-light-9, #ecf5ff);
  color: var(--el-color-primary, #409eff);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 16px;
  text-align: center;
}

.host-tabs-hint {
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
}

.host-tabpanel {
  margin-top: 12px;
}

.hm-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.hm-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 14px 16px 13px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 14px;
  background: var(--el-bg-color, #ffffff);
  box-shadow: var(--hosts-shadow);
}

.hm-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.hm-label {
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
}

.hm-aux {
  color: var(--el-text-color-secondary, #909399);
  font-size: 11px;
  white-space: nowrap;
}

.hm-value {
  margin-top: 6px;
  color: var(--el-text-color-primary, #303133);
  font-size: 26px;
  font-weight: 650;
  line-height: 1.2;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
}

.hm-value small {
  margin-left: 4px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  font-weight: 400;
  letter-spacing: 0;
}

.hm-value--bytes {
  font-size: 23px;
}

.hm-value--text {
  font-size: 21px;
}

.hm-meter {
  height: 6px;
  margin: 10px 0 8px;
  overflow: hidden;
  border-radius: 999px;
  background: var(--el-fill-color-light, #f5f7fa);
}

.hm-meter > span {
  display: block;
  height: 100%;
  border-radius: inherit;
  transition: width 0.3s ease;
}

.hm-meter > span.is-ok {
  background: var(--el-color-success, #67c23a);
}

.hm-meter > span.is-warn {
  background: var(--el-color-warning, #e6a23c);
}

.hm-meter > span.is-danger {
  background: var(--el-color-danger, #f56c6c);
}

.hm-foot {
  margin-top: auto;
  color: var(--el-text-color-secondary, #909399);
  font-size: 11px;
  line-height: 1.5;
  font-variant-numeric: tabular-nums;
}

.hm-duo {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  margin-top: 8px;
}

.hm-duo-item {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
  font-variant-numeric: tabular-nums;
}

.hm-duo-item i {
  color: var(--el-text-color-secondary, #909399);
  font-size: 11px;
  font-style: normal;
}

.hm-duo-item b {
  font-size: 16px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.hm-duo-item--down b {
  color: var(--host-chart-net-down);
}

.hm-duo-item--up b {
  color: var(--host-chart-net-up);
}

.hm-note {
  display: flex;
  gap: 8px;
  margin-top: 12px;
  padding: 10px 14px;
  border: 1px dashed var(--el-border-color-light, #e4e7ed);
  border-radius: 10px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  line-height: 1.65;
}

.hm-note-mark {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  margin-top: 2px;
  border: 1px solid currentColor;
  border-radius: 50%;
  font-size: 11px;
  font-style: normal;
}

.host-panel-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.host-panel-head h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 650;
}

.host-panel-head p {
  margin: 4px 0 0;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
}

.host-panel-count {
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.trend-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.trend-card {
  min-width: 0;
  padding: 14px 16px 12px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 14px;
  background: var(--el-bg-color, #ffffff);
  box-shadow: var(--hosts-shadow);
}

.trend-card-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 4px;
}

.trend-card-head h4 {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
}

.trend-card-sub {
  color: var(--el-text-color-secondary, #909399);
  font-size: 11px;
}

.chart-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 230px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
}

.host-empty {
  padding: 24px;
  border: 1px dashed var(--el-border-color-light, #e4e7ed);
  border-radius: 12px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12.5px;
  text-align: center;
}

.log-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.log-item {
  padding: 10px 12px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 10px;
  background: var(--el-bg-color, #ffffff);
}

.log-item-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}

.log-index {
  color: var(--el-text-color-secondary, #909399);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.log-cmd {
  flex: 1 1 260px;
  min-width: 0;
  color: var(--el-text-color-primary, #303133);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  overflow-wrap: anywhere;
}

.log-exit {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--el-color-success-light-9, #f0f9eb);
  color: var(--el-color-success, #67c23a);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.log-exit.is-fail {
  background: var(--el-color-danger-light-9, #fef0f0);
  color: var(--el-color-danger, #f56c6c);
}

.log-meta {
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.log-details {
  margin-top: 8px;
}

.log-details summary {
  color: var(--el-color-primary, #409eff);
  font-size: 12px;
  cursor: pointer;
}

.log-output {
  max-height: 260px;
  margin: 8px 0 0;
  padding: 10px 12px;
  overflow: auto;
  border-radius: 8px;
  background: var(--el-fill-color-light, #f5f7fa);
  color: var(--el-text-color-regular, #606266);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

@media (max-width: 1279px) {
  .hosts-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .source-list {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  }
}

@media (max-width: 900px) {
  .hm-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .trend-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 640px) {
  .hosts-page {
    height: auto;
    min-height: calc(100vh - 88px);
    padding: 12px 12px 24px;
  }

  .hosts-hero {
    padding: 16px;
  }

  .hero-title {
    font-size: 20px;
  }

  .hm-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .source-panel {
    padding: 12px;
  }

  .source-list {
    grid-template-columns: minmax(0, 1fr);
  }

  .host-hero {
    padding: 14px;
  }

  .hm-value {
    font-size: 24px;
  }
}
</style>
