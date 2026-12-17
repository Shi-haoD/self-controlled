<script lang="ts" setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { localAiApi, localAiGet, localAiPost } from '#/api/local-ai';

import ChartBox from '../components/ChartBox.vue';
import { CARD_CLASS, fmtNum } from '../utils';

const loading = ref(false);
const status = ref<any>({});
const sys = ref<any>({});
const sensors = ref<any>({});
const metrics = ref<any>({ series: [], active: 0 });
const cfg = reactive<any>({});
const logs = ref<string[]>([]);
const acting = ref('');
const savingCfg = ref(false);
let timer: any = null;

const ACTIONS: any[] = [
  { action: 'start', label: '启动引擎', type: 'success' },
  { action: 'restart', label: '重启引擎', type: 'warning' },
  { action: 'think', label: '思考模式重启', type: 'warning' },
  { action: 'stop', label: '停止引擎', type: 'danger' },
  { action: 'restart-gateway', label: '重启网关', type: 'info' },
  { action: 'restart-frp', label: '重启隧道', type: 'info' },
];

const metricsOption = computed(() => {
  const series = metrics.value?.series || [];
  const labels = series.map((x: any) => {
    try {
      return new Date(x.t).toLocaleTimeString('zh-CN', { hour12: false }).slice(0, 8);
    } catch {
      return '';
    }
  });
  return {
    grid: { left: 56, right: 48, top: 32, bottom: 28 },
    tooltip: { trigger: 'axis' },
    legend: { data: ['显存 MB', 'CPU 核心', '显卡核心', '硬盘'], top: 0, textStyle: { fontSize: 11 } },
    xAxis: { type: 'category', data: labels, axisLabel: { color: '#94a3b8', fontSize: 10, hideOverlap: true } },
    yAxis: [
      { type: 'value', name: 'MB', splitLine: { lineStyle: { color: '#eef2f8' } }, axisLabel: { color: '#94a3b8', fontSize: 10 } },
      { type: 'value', name: '°C', splitLine: { show: false }, axisLabel: { color: '#94a3b8', fontSize: 10 } },
    ],
    series: [
      { name: '显存 MB', type: 'line', smooth: true, symbol: 'none', data: series.map((x: any) => x.vram), lineStyle: { width: 2, color: '#2b6cf6' }, areaStyle: { color: 'rgba(43,108,246,.10)' } },
      { name: 'CPU 核心', type: 'line', smooth: true, symbol: 'none', yAxisIndex: 1, data: series.map((x: any) => x.cpu), lineStyle: { width: 2, color: '#f59e0b' } },
      { name: '显卡核心', type: 'line', smooth: true, symbol: 'none', yAxisIndex: 1, data: series.map((x: any) => x.gpuTemp), lineStyle: { width: 2, color: '#e5484d' } },
      { name: '硬盘', type: 'line', smooth: true, symbol: 'none', yAxisIndex: 1, data: series.map((x: any) => x.disk), lineStyle: { width: 1.5, color: '#0e9f6e', type: 'dashed' } },
    ],
  };
});

const engineUp = computed(() => !!status.value?.engine?.up);

async function loadStatus() {
  const results = await Promise.allSettled([
    localAiApi.opsStatus(),
    localAiApi.opsSysinfo(),
    localAiApi.opsSensors(),
    localAiApi.metrics(),
    localAiApi.opsLogs(80),
  ]);
  const [st, sy, se, me, lo] = results;
  if (st.status === 'fulfilled') status.value = st.value || {};
  if (sy.status === 'fulfilled') sys.value = sy.value || {};
  if (se.status === 'fulfilled') sensors.value = se.value || {};
  if (me.status === 'fulfilled') metrics.value = { series: (me.value as any)?.series || [], active: (me.value as any)?.active || 0 };
  if (lo.status === 'fulfilled') logs.value = (lo.value as any)?.lines || [];
}

async function loadLogs() {
  try {
    const d: any = await localAiApi.opsLogs(80);
    logs.value = d?.lines || [];
  } catch {
    logs.value = [];
  }
}

async function loadConfig() {
  try {
    const c: any = await localAiGet('/ops-api/config');
    Object.keys(cfg).forEach((k) => delete cfg[k]);
    Object.assign(cfg, {
      contextSize: c?.contextSize,
      gpuLayers: c?.gpuLayers,
      kvCacheType: c?.kvCacheType,
      flashAttention: c?.flashAttention,
      threads: c?.threads,
      port: c?.port,
    });
  } catch {
    // ignore
  }
}

async function load(showError = false) {
  loading.value = true;
  await Promise.all([loadStatus(), loadConfig()]);
  loading.value = false;
  if (showError) ElMessage.success('已刷新');
}

async function saveConfig(restart: boolean) {
  savingCfg.value = true;
  try {
    await localAiPost('/ops-api/config', { ...cfg });
    ElMessage.success('配置已保存');
    if (restart) {
      await localAiPost('/ops-api/action', { action: 'restart' });
      ElMessage.success('正在重启引擎');
      setTimeout(loadStatus, 3000);
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '保存配置失败');
  } finally {
    savingCfg.value = false;
  }
}

async function act(a: any) {
  if (a.action !== 'start') {
    try {
      await ElMessageBox.confirm('将执行「' + a.label + '」，期间服务会短暂不可用。确定继续？', '操作确认', {
        type: 'warning',
        confirmButtonText: '确定执行',
        cancelButtonText: '取消',
      });
    } catch {
      return;
    }
  }
  acting.value = a.action;
  try {
    const r: any = await localAiPost('/ops-api/action', { action: a.action });
    ElMessage.success(r?.message || '已执行');
    setTimeout(async () => {
      await loadStatus();
      acting.value = '';
    }, 2800);
  } catch (e: any) {
    acting.value = '';
    ElMessage.error(e?.message || '操作失败');
  }
}

onMounted(async () => {
  await load();
  timer = setInterval(() => loadStatus(), 8000);
});
onBeforeUnmount(() => {
  if (timer) clearInterval(timer);
});
</script>

<template>
  <div class="h-full overflow-y-auto p-4" v-loading="loading">
    <div class="mb-3 flex flex-wrap items-center gap-2">
      <div>
        <div class="text-lg font-semibold">运行监控</div>
        <div class="text-xs text-gray-400">引擎状态、显存、资源占用与运行日志</div>
      </div>
      <div class="ml-auto flex gap-2">
        <el-button size="small" @click="load(true)">刷新</el-button>
        <el-button v-for="a in ACTIONS" :key="a.action" size="small" :type="a.type" :loading="acting === a.action" @click="act(a)">
          {{ a.label }}
        </el-button>
      </div>
    </div>

    <div class="mb-3 grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-6">
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">引擎</div>
        <div class="mt-1 text-lg font-semibold" :class="engineUp ? 'text-emerald-600' : 'text-rose-600'">
          {{ engineUp ? '运行中' : '已停止' }}
        </div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">显存占用</div>
        <div class="mt-1 text-lg font-semibold">{{ fmtNum(status?.gpu?.usedMB) }} MB</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">上下文长度</div>
        <div class="mt-1 text-lg font-semibold">{{ fmtNum(status?.engine?.context) }}</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">运行时长</div>
        <div class="mt-1 text-lg font-semibold">{{ status?.engine?.uptimeSec ? Math.floor(status.engine.uptimeSec / 60) + ' 分钟' : '—' }}</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">活跃请求</div>
        <div class="mt-1 text-lg font-semibold">{{ metrics?.active ?? status?.active ?? 0 }}</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">温度 CPU / GPU</div>
        <div class="mt-1 text-lg font-semibold">{{ sensors?.cpu ?? '—' }} / {{ sensors?.gpu ?? '—' }} °C</div>
      </div>
    </div>

    <div class="mb-3 grid gap-3 xl:grid-cols-3">
      <div :class="CARD_CLASS" class="xl:col-span-2">
        <div class="mb-2 font-medium">显存与温度趋势</div>
        <ChartBox :option="metricsOption" height="300px" />
      </div>
      <div :class="CARD_CLASS">
        <div class="mb-2 font-medium">引擎配置</div>
        <el-form label-width="130px" size="small">
          <el-form-item label="上下文大小">
            <el-input-number v-model="cfg.contextSize" :min="512" :step="1024" controls-position="right" />
          </el-form-item>
          <el-form-item label="GPU 层数">
            <el-input-number v-model="cfg.gpuLayers" :min="0" controls-position="right" />
          </el-form-item>
          <el-form-item label="KV Cache 类型">
            <el-input v-model="cfg.kvCacheType" />
          </el-form-item>
          <el-form-item label="Flash Attention">
            <el-switch v-model="cfg.flashAttention" />
          </el-form-item>
          <el-form-item label="线程数">
            <el-input-number v-model="cfg.threads" :min="1" controls-position="right" />
          </el-form-item>
          <el-form-item label="端口">
            <el-input-number v-model="cfg.port" :min="1" :max="65535" controls-position="right" />
          </el-form-item>
        </el-form>
        <div class="flex justify-end gap-2">
          <el-button size="small" :loading="savingCfg" @click="saveConfig(false)">保存配置</el-button>
          <el-button size="small" type="primary" :loading="savingCfg" @click="saveConfig(true)">保存并重启</el-button>
        </div>
      </div>
    </div>

    <div class="mb-3 grid gap-3 xl:grid-cols-2">
      <div :class="CARD_CLASS">
        <div class="mb-2 font-medium">运行环境</div>
        <div class="space-y-2 text-xs">
          <div class="flex justify-between"><span class="text-gray-400">主机</span><span>{{ sys?.host || '—' }}</span></div>
          <div class="flex justify-between"><span class="text-gray-400">操作系统</span><span>{{ sys?.os || '—' }}</span></div>
          <div class="flex justify-between"><span class="text-gray-400">CPU 核心 / 线程</span><span>{{ sys?.cpuCores ?? '—' }} / {{ sys?.cpuThreads ?? '—' }}</span></div>
          <div class="flex justify-between"><span class="text-gray-400">内存占用 / 总量</span><span>{{ sys?.ramTotalGB != null ? ((sys.ramTotalGB - (sys.ramFreeGB || 0)).toFixed(1) + ' / ' + sys.ramTotalGB + ' GB') : '—' }}</span></div>
          <div class="flex justify-between"><span class="text-gray-400">磁盘可用</span><span>{{ sys?.diskFreeGB != null ? sys.diskFreeGB + ' GB' : '—' }}</span></div>
          <div class="flex justify-between"><span class="text-gray-400">GPU</span><span>{{ sys?.gpu || '—' }}</span></div>
          <div class="flex justify-between"><span class="text-gray-400">网关 / 隧道</span><span><span :class="sys?.gateway ? 'text-emerald-600' : 'text-rose-600'">{{ sys?.gateway ? '在线' : '离线' }}</span> / <span :class="sys?.frp ? 'text-emerald-600' : 'text-rose-600'">{{ sys?.frp ? '在线' : '离线' }}</span></span></div>
          <div class="flex justify-between"><span class="text-gray-400">传感器来源</span><span>{{ sensors?.source || '—' }} · 负载 {{ sensors?.cpuLoad ?? '—' }}% · 内存 {{ sensors?.ramPct ?? '—' }}%</span></div>
        </div>
      </div>
      <div :class="CARD_CLASS">
        <div class="mb-2 flex items-center">
          <div class="font-medium">运行日志</div>
          <span class="ml-2 text-xs text-gray-400">最近 {{ logs.length }} 行</span>
          <el-button size="small" class="ml-auto" @click="loadLogs">刷新日志</el-button>
        </div>
        <pre class="max-h-[260px] overflow-auto rounded bg-gray-50 p-2 text-[11px] leading-relaxed whitespace-pre-wrap break-all dark:bg-gray-800">{{ logs.join('\n') || '暂无日志' }}</pre>
      </div>
    </div>
  </div>
</template>
