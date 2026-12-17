<script lang="ts" setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import {
  hostsApi,
  type HostCommandLog,
  type HostMetrics,
  type ManagedHost,
} from '#/api/hosts';

import ChartBox from '../local-ai/components/ChartBox.vue';

interface TrendPoint {
  ts: number;
  cpu: number;
  mem: number;
  disk: number;
  netDown: number;
  netUp: number;
}

const hosts = ref<ManagedHost[]>([]);
const loadingHosts = ref(false);
const selectedId = ref<number | null>(null);
const testingId = ref<number | null>(null);

const metrics = ref<HostMetrics | null>(null);
const metricError = ref('');
const collecting = ref(false);
const autoRefresh = ref(true);
const samples = ref<TrendPoint[]>([]);
const lastUpdated = ref<Date | null>(null);

const command = ref('');
const executing = ref(false);
const consoleOutput = ref('');
const execInfo = ref('');
const logs = ref<HostCommandLog[]>([]);

const dialogVisible = ref(false);
const saving = ref(false);
const editingId = ref<number | null>(null);
const form = reactive({
  name: '',
  host: '',
  port: 22,
  username: 'root',
  osType: 'linux',
  authType: 'password',
  password: '',
  privateKey: '',
  remark: '',
  enabled: true,
});

let pollTimer: any = null;

const selectedHost = computed(
  () => hosts.value.find((h) => h.id === selectedId.value) || null,
);

const memPct = computed(() => pct(metrics.value?.memUsed, metrics.value?.memTotal));
const diskPct = computed(() => pct(metrics.value?.diskUsed, metrics.value?.diskTotal));
const swapPct = computed(() => pct(metrics.value?.swapUsed, metrics.value?.swapTotal));

const chartOption = computed(() => {
  const items = samples.value;
  return {
    animationDuration: 200,
    grid: { left: 44, right: 16, top: 30, bottom: 24 },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { fontSize: 11, color: '#64748b' } },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: items.map((i) => fmtClock(i.ts)),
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
        data: items.map((i) => i.cpu),
        lineStyle: { width: 2, color: '#2b6cf6' },
        itemStyle: { color: '#2b6cf6' },
        areaStyle: { color: 'rgba(43,108,246,.08)' },
      },
      {
        name: '内存 %',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => i.mem),
        lineStyle: { width: 2, color: '#0e9f6e' },
        itemStyle: { color: '#0e9f6e' },
      },
      {
        name: '磁盘 %',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => i.disk),
        lineStyle: { width: 2, color: '#f59e0b' },
        itemStyle: { color: '#f59e0b' },
      },
    ],
  };
});

const netOption = computed(() => {
  const items = samples.value;
  return {
    animationDuration: 200,
    grid: { left: 58, right: 16, top: 30, bottom: 24 },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { fontSize: 11, color: '#64748b' } },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: items.map((i) => fmtClock(i.ts)),
      axisLabel: { color: '#94a3b8', fontSize: 10, hideOverlap: true },
    },
    yAxis: {
      type: 'value',
      min: 0,
      axisLabel: {
        color: '#94a3b8',
        fontSize: 10,
        formatter: (v: number) => (v >= 1024 ? (v / 1024).toFixed(1) + 'M' : v + 'K'),
      },
      splitLine: { lineStyle: { color: '#eef2f8' } },
    },
    series: [
      {
        name: '下行 KB/s',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number((i.netDown / 1024).toFixed(2))),
        lineStyle: { width: 2, color: '#0ea5e9' },
        itemStyle: { color: '#0ea5e9' },
      },
      {
        name: '上行 KB/s',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: items.map((i) => Number((i.netUp / 1024).toFixed(2))),
        lineStyle: { width: 2, color: '#a855f7' },
        itemStyle: { color: '#a855f7' },
      },
    ],
  };
});

function pct(used?: number, total?: number): number {
  if (!total) return 0;
  return Math.min(100, Math.round(((used || 0) / total) * 1000) / 10);
}

function fmtBytes(n?: number): string {
  if (!n) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = n;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i++;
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
  return new Date(iso).toLocaleString();
}

function statusDot(h: ManagedHost): string {
  if (!h.enabled) return 'bg-slate-300';
  if (h.lastStatus === 'online') return 'bg-emerald-500';
  if (h.lastStatus === 'offline') return 'bg-red-500';
  return 'bg-slate-300';
}

function statusTextClass(h: ManagedHost): string {
  if (!h.enabled) return 'text-slate-400';
  if (h.lastStatus === 'online') return 'text-emerald-600';
  if (h.lastStatus === 'offline') return 'text-red-500';
  return 'text-slate-400';
}

function stopTimer() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function startTimer() {
  stopTimer();
  if (!autoRefresh.value) return;
  pollTimer = setInterval(() => {
    if (selectedId.value && !collecting.value) fetchMetrics(true);
  }, 5000);
}

async function loadHosts() {
  loadingHosts.value = true;
  try {
    hosts.value = await hostsApi.list();
    if (selectedId.value && !hosts.value.some((h) => h.id === selectedId.value)) {
      selectedId.value = null;
      metrics.value = null;
      samples.value = [];
    }
    if (!selectedId.value && hosts.value.length > 0) {
      selectHost(hosts.value[0]);
    }
  } catch (error: any) {
    ElMessage.error(error?.message || '加载主机列表失败');
  } finally {
    loadingHosts.value = false;
  }
}

function selectHost(h: ManagedHost) {
  if (selectedId.value === h.id) return;
  selectedId.value = h.id;
  metrics.value = null;
  metricError.value = '';
  samples.value = [];
  consoleOutput.value = '';
  execInfo.value = '';
  logs.value = [];
  command.value = '';
  lastUpdated.value = null;
  fetchMetrics();
  fetchLogs();
  startTimer();
}

async function fetchMetrics(silent = false) {
  const id = selectedId.value;
  if (!id || collecting.value) return;
  collecting.value = true;
  try {
    const data = await hostsApi.metrics(id);
    if (selectedId.value !== id) return;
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
    if (samples.value.length > 60) samples.value.shift();
    const host = hosts.value.find((h) => h.id === id);
    if (host && host.lastStatus !== 'online') {
      host.lastStatus = 'online';
      host.lastCheckAt = data.timestamp;
    }
  } catch (error: any) {
    if (selectedId.value !== id) return;
    metricError.value = error?.message || '采集监控数据失败';
    const host = hosts.value.find((h) => h.id === id);
    if (host) host.lastStatus = 'offline';
    if (!silent) ElMessage.error(metricError.value);
  } finally {
    collecting.value = false;
  }
}

async function fetchLogs() {
  const id = selectedId.value;
  if (!id) return;
  try {
    const res = await hostsApi.logs(id);
    if (selectedId.value === id) logs.value = res || [];
  } catch {
    // 忽略日志加载失败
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
    if (selectedId.value === h.id) fetchMetrics(true);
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
    await ElMessageBox.confirm('确认删除主机「' + h.name + '」？', '删除主机', {
      type: 'warning',
    });
  } catch {
    return;
  }
  try {
    await hostsApi.remove(h.id);
    ElMessage.success('已删除');
    if (selectedId.value === h.id) {
      selectedId.value = null;
      metrics.value = null;
      samples.value = [];
      stopTimer();
    }
    await loadHosts();
  } catch (error: any) {
    ElMessage.error(error?.message || '删除失败');
  }
}

function resetForm() {
  form.name = '';
  form.host = '';
  form.port = 22;
  form.username = 'root';
  form.osType = 'linux';
  form.authType = 'password';
  form.password = '';
  form.privateKey = '';
  form.remark = '';
  form.enabled = true;
}

function openCreate() {
  editingId.value = null;
  resetForm();
  dialogVisible.value = true;
}

function openEdit(h: ManagedHost) {
  editingId.value = h.id;
  form.name = h.name;
  form.host = h.host;
  form.port = h.port;
  form.username = h.username;
  form.osType = h.osType;
  form.authType = h.authType;
  form.password = '';
  form.privateKey = '';
  form.remark = h.remark || '';
  form.enabled = h.enabled;
  dialogVisible.value = true;
}

async function saveHost() {
  if (!form.name.trim() || !form.host.trim() || !form.username.trim()) {
    ElMessage.warning('名称、地址、用户名必填');
    return;
  }
  if (!form.port || form.port < 1 || form.port > 65535) {
    ElMessage.warning('端口需在 1-65535 之间');
    return;
  }
  if (!editingId.value) {
    if (form.authType === 'password' && !form.password) {
      ElMessage.warning('请填写密码');
      return;
    }
    if (form.authType === 'key' && !form.privateKey.trim()) {
      ElMessage.warning('请填写私钥');
      return;
    }
  }
  saving.value = true;
  try {
    const payload = {
      name: form.name.trim(),
      host: form.host.trim(),
      port: Number(form.port),
      username: form.username.trim(),
      osType: form.osType,
      authType: form.authType,
      password: form.password || undefined,
      privateKey: form.privateKey || undefined,
      remark: form.remark,
      enabled: form.enabled,
    };
    if (editingId.value) {
      await hostsApi.update(editingId.value, payload);
      ElMessage.success('主机已更新');
    } else {
      const created = await hostsApi.create(payload);
      ElMessage.success('主机已新增');
      await loadHosts();
      const h = hosts.value.find((x) => x.id === created.id);
      if (h) selectHost(h);
    }
    dialogVisible.value = false;
    await loadHosts();
  } catch (error: any) {
    ElMessage.error(error?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function runCommand() {
  const id = selectedId.value;
  if (!id) return;
  const cmd = command.value.trim();
  if (!cmd) {
    ElMessage.warning('请输入命令');
    return;
  }
  executing.value = true;
  consoleOutput.value = '';
  execInfo.value = '';
  try {
    const res = await hostsApi.exec(id, cmd);
    consoleOutput.value = res.output || '(无输出)';
    execInfo.value =
      '退出码 ' + res.exitCode + ' · 耗时 ' + res.durationMs + ' ms' +
      (res.truncated ? ' · 输出已截断' : '');
    fetchLogs();
  } catch (error: any) {
    consoleOutput.value = error?.message || String(error);
    execInfo.value = '执行失败';
    fetchLogs();
  } finally {
    executing.value = false;
  }
}

function reuseLog(l: HostCommandLog) {
  command.value = l.command;
}

watch(autoRefresh, (val) => {
  if (val) startTimer();
  else stopTimer();
});

onMounted(async () => {
  await loadHosts();
  startTimer();
});

onBeforeUnmount(stopTimer);
</script>

<template>
  <div class="hosts-page h-[calc(100vh-88px)] overflow-y-auto p-4">
    <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 class="text-lg font-semibold text-slate-800">主机管理</h2>
        <p class="mt-1 text-xs text-slate-500">
          SSH 连接服务器与个人电脑，查看实时指标并发送命令；仅管理员可用。
        </p>
      </div>
      <div class="flex items-center gap-2">
        <el-switch v-model="autoRefresh" />
        <span class="text-xs text-slate-500">自动刷新 5s</span>
        <el-button :loading="loadingHosts" @click="loadHosts">刷新列表</el-button>
        <el-button type="primary" @click="openCreate">新增主机</el-button>
      </div>
    </div>

    <div class="grid grid-cols-12 gap-4">
      <div class="col-span-12 xl:col-span-4 2xl:col-span-3">
        <el-empty
          v-if="!loadingHosts && hosts.length === 0"
          description="还没有主机，点击右上角新增主机"
        />
        <div v-else class="space-y-3">
          <div
            v-for="h in hosts"
            :key="h.id"
            class="cursor-pointer rounded-lg border bg-white p-3 transition-all"
            :class="
              h.id === selectedId
                ? 'border-blue-500 shadow-sm ring-1 ring-blue-200'
                : 'border-slate-200 hover:border-blue-300'
            "
            @click="selectHost(h)"
          >
            <div class="flex items-start justify-between gap-2">
              <div class="min-w-0">
                <div class="flex items-center gap-2">
                  <span class="h-2 w-2 rounded-full" :class="statusDot(h)"></span>
                  <span class="truncate font-medium text-slate-800">{{ h.name }}</span>
                  <el-tag size="small" effect="plain">
                    {{ h.osType === 'windows' ? 'Windows' : 'Linux' }}
                  </el-tag>
                </div>
                <div class="mt-1 truncate text-xs text-slate-500">
                  {{ h.username }}@{{ h.host }}:{{ h.port }}
                </div>
                <div class="mt-1 truncate text-xs text-slate-400">
                  {{ h.remark || '—' }}
                </div>
              </div>
              <div class="flex shrink-0 items-center gap-0.5" @click.stop>
                <el-button text size="small" @click="openEdit(h)">编辑</el-button>
                <el-button text size="small" type="danger" @click="removeHost(h)">
                  删除
                </el-button>
              </div>
            </div>
            <div class="mt-2 flex items-center justify-between gap-2 text-xs">
              <span class="truncate" :class="statusTextClass(h)">
                {{ h.lastMessage || '尚未检测' }}
              </span>
              <el-button
                text
                size="small"
                :loading="testingId === h.id"
                @click.stop="testHost(h)"
              >
                测试连接
              </el-button>
            </div>
          </div>
        </div>
      </div>

      <div class="col-span-12 xl:col-span-8 2xl:col-span-9">
        <el-empty
          v-if="!selectedHost"
          description="选择左侧主机查看实时监控与远程命令"
        />
        <div v-else class="space-y-4">
          <div class="rounded-lg border border-slate-200 bg-white p-4">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-2">
                <span class="h-2.5 w-2.5 rounded-full" :class="statusDot(selectedHost)"></span>
                <span class="text-base font-semibold text-slate-800">
                  {{ selectedHost.name }}
                </span>
                <el-tag size="small" effect="plain">{{ selectedHost.osType }}</el-tag>
                <el-tag v-if="!selectedHost.enabled" size="small" type="info">已停用</el-tag>
              </div>
              <div class="flex items-center gap-2">
                <span class="text-xs text-slate-400">
                  {{ selectedHost.username }}@{{ selectedHost.host }}:{{ selectedHost.port }}
                </span>
                <el-button size="small" :loading="testingId === selectedHost.id" @click="testHost(selectedHost)">
                  测试连接
                </el-button>
                <el-button size="small" :loading="collecting" @click="fetchMetrics()">
                  刷新指标
                </el-button>
              </div>
            </div>
            <div class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
              <span>系统：{{ metrics?.os || '—' }}</span>
              <span>主机名：{{ metrics?.hostname || '—' }}</span>
              <span>最近更新：{{ lastUpdated ? lastUpdated.toLocaleTimeString() : '—' }}</span>
              <span>最近检测：{{ fmtTime(selectedHost.lastCheckAt) }}</span>
            </div>
          </div>

          <div class="grid grid-cols-2 gap-3 md:grid-cols-3 2xl:grid-cols-6">
            <div class="rounded-lg border border-slate-200 bg-white p-3">
              <div class="text-xs text-slate-400">CPU 使用率</div>
              <div class="mt-1 text-xl font-semibold text-slate-800">
                {{ metrics ? metrics.cpuPercent + '%' : '—' }}
              </div>
              <div class="mt-1 text-xs text-slate-400">{{ metrics?.cores || '-' }} 核</div>
            </div>
            <div class="rounded-lg border border-slate-200 bg-white p-3">
              <div class="text-xs text-slate-400">内存</div>
              <div class="mt-1 text-xl font-semibold text-slate-800">{{ memPct }}%</div>
              <div class="mt-1 text-xs text-slate-400">
                {{ fmtBytes(metrics?.memUsed) }} / {{ fmtBytes(metrics?.memTotal) }}
              </div>
            </div>
            <div class="rounded-lg border border-slate-200 bg-white p-3">
              <div class="text-xs text-slate-400">磁盘</div>
              <div class="mt-1 text-xl font-semibold text-slate-800">{{ diskPct }}%</div>
              <div class="mt-1 text-xs text-slate-400">
                {{ fmtBytes(metrics?.diskUsed) }} / {{ fmtBytes(metrics?.diskTotal) }}
              </div>
            </div>
            <div class="rounded-lg border border-slate-200 bg-white p-3">
              <div class="text-xs text-slate-400">系统负载</div>
              <div class="mt-1 text-xl font-semibold text-slate-800">
                {{ metrics ? metrics.load1.toFixed(2) : '—' }}
              </div>
              <div class="mt-1 text-xs text-slate-400">
                5m {{ metrics?.load5?.toFixed(2) ?? '-' }} · 15m {{ metrics?.load15?.toFixed(2) ?? '-' }}
              </div>
            </div>
            <div class="rounded-lg border border-slate-200 bg-white p-3">
              <div class="text-xs text-slate-400">运行时间</div>
              <div class="mt-1 text-lg font-semibold text-slate-800">
                {{ metrics ? fmtDuration(metrics.uptimeSeconds) : '—' }}
              </div>
              <div class="mt-1 text-xs text-slate-400">Swap {{ swapPct }}%</div>
            </div>
            <div class="rounded-lg border border-slate-200 bg-white p-3">
              <div class="text-xs text-slate-400">网络速率</div>
              <div class="mt-1 text-sm font-semibold text-slate-800">
                ↓ {{ fmtSpeed(metrics?.netDown) }}
              </div>
              <div class="mt-1 text-sm font-semibold text-slate-800">
                ↑ {{ fmtSpeed(metrics?.netUp) }}
              </div>
            </div>
          </div>

          <div
            v-if="metricError"
            class="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-600"
          >
            {{ metricError }}
          </div>

          <div class="grid grid-cols-1 gap-4 2xl:grid-cols-2">
            <div class="rounded-lg border border-slate-200 bg-white p-3">
              <div class="mb-1 text-sm font-medium text-slate-700">
                资源使用趋势（最近 60 次采样）
              </div>
              <ChartBox v-if="samples.length" :option="chartOption" height="220px" />
              <div v-else class="py-10 text-center text-xs text-slate-400">暂无采样数据</div>
            </div>
            <div class="rounded-lg border border-slate-200 bg-white p-3">
              <div class="mb-1 text-sm font-medium text-slate-700">网络速率趋势</div>
              <ChartBox v-if="samples.length" :option="netOption" height="220px" />
              <div v-else class="py-10 text-center text-xs text-slate-400">暂无采样数据</div>
            </div>
          </div>

          <div class="rounded-lg border border-slate-200 bg-white p-4">
            <div class="mb-2 flex items-center justify-between">
              <span class="text-sm font-medium text-slate-700">远程命令</span>
              <span class="text-xs text-slate-400">
                {{ selectedHost.osType === 'windows' ? 'Windows 默认 Shell' : 'Linux Shell' }} · Ctrl + Enter 执行
              </span>
            </div>
            <el-input
              v-model="command"
              type="textarea"
              :rows="3"
              placeholder="输入要执行的命令，例如 df -h 或 systemctl status self_backend"
              @keydown.ctrl.enter="runCommand"
            />
            <div class="mt-2 flex items-center justify-end gap-2">
              <el-button @click="command = ''">清空</el-button>
              <el-button type="primary" :loading="executing" @click="runCommand">
                执行命令
              </el-button>
            </div>
            <div v-if="consoleOutput || execInfo" class="mt-3">
              <div class="text-xs text-slate-500">{{ execInfo }}</div>
              <pre
                class="mt-1 max-h-80 overflow-auto whitespace-pre-wrap rounded bg-slate-900 p-3 text-xs text-slate-100"
              >{{ consoleOutput }}</pre>
            </div>
            <div v-if="logs.length > 0" class="mt-3">
              <div class="mb-1 text-xs font-medium text-slate-500">最近命令（点击复用）</div>
              <div class="space-y-1">
                <div
                  v-for="l in logs.slice(0, 8)"
                  :key="l.id"
                  class="flex cursor-pointer items-center justify-between gap-2 rounded border border-slate-100 px-2 py-1 text-xs hover:border-blue-200 hover:bg-blue-50"
                  @click="reuseLog(l)"
                >
                  <span class="min-w-0 flex-1 truncate font-mono text-slate-600">
                    {{ l.command }}
                  </span>
                  <span class="shrink-0 text-slate-400">
                    {{ l.exitCode }} · {{ l.durationMs }}ms
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <el-dialog
      v-model="dialogVisible"
      :title="editingId ? '编辑主机' : '新增主机'"
      width="620px"
      append-to-body
      :close-on-click-modal="false"
    >
      <el-form label-width="90px">
        <el-form-item label="名称" required>
          <el-input v-model="form.name" placeholder="如：腾讯云服务器 / 我的 Windows 电脑" />
        </el-form-item>
        <el-form-item label="地址" required>
          <div class="flex w-full gap-2">
            <el-input v-model="form.host" placeholder="IP 或域名" />
            <el-input v-model.number="form.port" class="!w-28" placeholder="22" />
          </div>
        </el-form-item>
        <el-form-item label="用户名" required>
          <el-input v-model="form.username" placeholder="ubuntu / root / Administrator" />
        </el-form-item>
        <el-form-item label="系统类型">
          <el-select v-model="form.osType" class="!w-40">
            <el-option label="Linux / macOS" value="linux" />
            <el-option label="Windows" value="windows" />
          </el-select>
        </el-form-item>
        <el-form-item label="认证方式">
          <el-radio-group v-model="form.authType">
            <el-radio value="password">密码</el-radio>
            <el-radio value="key">私钥</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="form.authType === 'password'" label="密码">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            :placeholder="editingId ? '留空则保持不变' : 'SSH 登录密码'"
          />
        </el-form-item>
        <el-form-item v-else label="私钥">
          <el-input
            v-model="form.privateKey"
            type="textarea"
            :rows="6"
            :placeholder="editingId ? '留空则保持不变' : '-----BEGIN OPENSSH PRIVATE KEY----- ...'"
          />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" placeholder="用途、位置等" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.enabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveHost">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
