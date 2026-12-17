<script lang="ts" setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { localAiApi, localAiGet, localAiPost } from '#/api/local-ai';

import { CARD_CLASS, fmtMB } from '../utils';

const loading = ref(false);
const models = ref<any[]>([]);
const modelDir = ref('');
const currentModel = ref('');
const jobs = ref<any[]>([]);
const switching = ref('');
const dl = reactive({ url: '', name: '', starting: false });
const genForm = reactive<Record<string, any>>({});
const genKeys = computed(() => Object.keys(genForm));
const modelMeta = reactive<{ id: string; ctx: number | string; temp: string; topP: string }>({
  id: '',
  ctx: '–',
  temp: '–',
  topP: '–',
});
const paramRows = ref<any[]>([]);
const PARAM_CN: Record<string, string> = {
  seed: '随机种子', temperature: '温度', dynatemp_range: '动态温度范围',
  dynatemp_exponent: '动态温度指数', top_k: 'Top K 候选数', top_p: 'Top P 累计概率',
  min_p: 'Min P 最低概率', xtc_probability: 'XTC 概率', xtc_threshold: 'XTC 阈值',
  typical_p: 'Typical P', repeat_last_n: '重复惩罚窗口', repeat_penalty: '重复惩罚',
  presence_penalty: '存在惩罚', frequency_penalty: '频率惩罚', dry_multiplier: 'DRY 倍数',
  dry_base: 'DRY 基数', dry_allowed_length: 'DRY 允许长度', dry_penalty_last_n: 'DRY 惩罚窗口',
  max_tokens: '最大输出 token', n_predict: '最大预测 token', n_keep: '保留 token',
  n_discard: '丢弃 token', ignore_eos: '忽略结束符', stream: '流式输出', n_probs: '输出概率',
  min_keep: '最少保留', top_n_sigma: 'Top N Sigma', adaptive_target: '自适应目标',
  adaptive_decay: '自适应衰减', mirostat: 'Mirostat', mirostat_tau: 'Mirostat Tau',
  mirostat_eta: 'Mirostat Eta',
};
function paramLabel(k: string) {
  return PARAM_CN[k] ? PARAM_CN[k] + '（' + k + '）' : k;
}
const savingGen = ref(false);
let timer: any = null;

async function load() {
  loading.value = true;
  const results = await Promise.allSettled([
    localAiApi.models(),
    localAiApi.opsModels(),
    localAiApi.modelJobs(),
  ]);
  const [mR, oR, jR] = results;
  if (mR.status === 'fulfilled') {
    const m: any = mR.value || {};
    models.value = m.models || [];
    modelDir.value = m.dir || '';
    currentModel.value = m.currentModel || '';
  }
  if (oR.status === 'fulfilled') {
    const o: any = oR.value;
    const list: any[] = Array.isArray(o) ? o : o?.models || [];
    if (list.length) {
      models.value = list.map((x: any) => {
        const old = models.value.find((y) => y.name === x.name) || {};
        return { ...old, ...x };
      });
    }
  }
  if (jR.status === 'fulfilled') jobs.value = Array.isArray(jR.value) ? jR.value.slice().reverse() : [];
  loading.value = false;
}

async function loadMeta() {
  const [mR, pR] = await Promise.allSettled([localAiGet<any>('/v1/models'), localAiGet<any>('/props')]);
  if (mR.status === 'fulfilled') {
    const list = mR.value?.data || [];
    modelMeta.id = list[0]?.id || currentModel.value || models.value.find((m) => m.active)?.name || '';
  }
  if (pR.status === 'fulfilled') {
    const p: any = pR.value || {};
    const prm = p.default_generation_settings?.params || {};
    modelMeta.ctx = p.n_ctx != null ? p.n_ctx : '–';
    modelMeta.temp = prm.temperature != null ? Number(prm.temperature).toFixed(2) : '–';
    modelMeta.topP = prm.top_p != null ? Number(prm.top_p).toFixed(2) : '–';
    paramRows.value = Object.keys(prm).map((k) => ({ k, v: String(prm[k]) }));
  }
  if (modelMeta.ctx === '–') {
    try {
      const st: any = await localAiApi.opsStatus();
      if (st?.engine?.context != null) modelMeta.ctx = st.engine.context;
    } catch { /* ops unavailable */ }
  }
}

async function loadGen() {
  try {
    const p: any = await localAiGet('/ops-api/params');
    for (const k of Object.keys(genForm)) delete genForm[k];
    if (p && typeof p === 'object') {
      Object.keys(p).forEach((k) => {
        genForm[k] = p[k];
      });
    }
  } catch {
    // engine may be down
  }
}

async function saveGen() {
  try {
    await ElMessageBox.confirm('保存推理参数后会自动重启引擎，期间服务短暂不可用。继续？', '保存参数', {
      type: 'warning',
      confirmButtonText: '保存并重启',
      cancelButtonText: '取消',
    });
  } catch {
    return;
  }
  savingGen.value = true;
  try {
    await localAiPost('/ops-api/params', { ...genForm });
    await localAiPost('/ops-api/action', { action: 'restart' });
    ElMessage.success('已保存，正在重启引擎');
  } catch (e: any) {
    ElMessage.error(e?.message || '保存参数失败');
  } finally {
    savingGen.value = false;
  }
}

async function switchModel(row: any) {
  try {
    await ElMessageBox.confirm('切换到「' + row.name + '」会重启引擎，当前对话会中断。继续？', '切换模型', {
      type: 'warning',
      confirmButtonText: '切换',
      cancelButtonText: '取消',
    });
  } catch {
    return;
  }
  switching.value = row.name;
  try {
    const r: any = await localAiPost('/ops-api/model/switch', { file: row.name });
    if (r && r.ok === false) throw new Error(r.message || '切换失败');
    ElMessage.success('正在切换并重启引擎，约 10 秒…');
    try {
      await localAiPost('/ops-api/action', { action: 'restart' });
    } catch {
      // switch may already restart
    }
    setTimeout(() => {
      switching.value = '';
      load();
    }, 11000);
  } catch (e: any) {
    switching.value = '';
    ElMessage.error(e?.message || '切换失败');
  }
}

async function removeModel(row: any) {
  try {
    await ElMessageBox.confirm('删除本地模型文件「' + row.name + '」？此操作不可恢复。', '删除模型', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    });
  } catch {
    return;
  }
  try {
    await localAiPost('/admin/api/models/delete', { name: row.name });
    ElMessage.success('模型已删除');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.message || '删除失败');
  }
}

async function startDownload() {
  if (!dl.url.trim()) return ElMessage.warning('请输入模型下载地址');
  dl.starting = true;
  try {
    await localAiPost('/admin/api/models/download', { url: dl.url.trim(), name: dl.name.trim() || undefined });
    ElMessage.success('已开始下载');
    dl.url = '';
    dl.name = '';
    await load();
  } catch (e: any) {
    ElMessage.error(e?.message || '下载失败');
  } finally {
    dl.starting = false;
  }
}

function jobPct(j: any) {
  if (!j.total) return 0;
  return Math.min(100, Math.round((j.received / j.total) * 100));
}

function jobStatusLabel(s: string) {
  return s === 'done' ? '已完成' : s === 'failed' ? '失败' : s === 'running' ? '下载中' : s;
}

onMounted(async () => {
  await Promise.all([load(), loadGen(), loadMeta()]);
  timer = setInterval(async () => {
    const hasRunning = jobs.value.some((j) => j.status === 'running');
    if (hasRunning) {
      try {
        const j: any = await localAiApi.modelJobs();
        jobs.value = Array.isArray(j) ? j.slice().reverse() : [];
        if (!jobs.value.some((x) => x.status === 'running')) load();
      } catch {
        // ignore
      }
    }
  }, 2500);
});
onBeforeUnmount(() => {
  if (timer) clearInterval(timer);
});
</script>

<template>
  <div class="h-full overflow-y-auto p-4" v-loading="loading">
    <div class="mb-3 flex flex-wrap items-center gap-2">
      <div>
        <div class="text-lg font-semibold">模型信息</div>
        <div class="text-xs text-gray-400">本地模型文件、推理参数与引擎切换</div>
      </div>
      <div class="ml-auto">
        <el-button size="small" @click="load(); loadGen(); loadMeta()">刷新</el-button>
      </div>
    </div>

    <div class="mb-3 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">模型</div>
        <div class="mt-1 text-base font-semibold break-all">{{ modelMeta.id || '–' }}</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">最大上下文</div>
        <div class="mt-1 text-base font-semibold">{{ modelMeta.ctx }}</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">默认温度</div>
        <div class="mt-1 text-base font-semibold">{{ modelMeta.temp }}</div>
      </div>
      <div :class="CARD_CLASS">
        <div class="text-xs text-gray-400">默认 Top P</div>
        <div class="mt-1 text-base font-semibold">{{ modelMeta.topP }}</div>
      </div>
    </div>

    <div class="mb-3 grid gap-3 xl:grid-cols-2">
      <div :class="CARD_CLASS">
        <div class="mb-2 flex items-center">
          <div class="font-medium">本地模型</div>
          <span class="ml-2 text-xs text-gray-400">当前：{{ currentModel || models.find((m) => m.active)?.name || '—' }}</span>
        </div>
        <div class="mb-2 text-xs text-gray-400 break-all">目录：{{ modelDir || '—' }}</div>
        <el-table :data="models" size="small" empty-text="暂无模型文件">
          <el-table-column label="文件" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="font-medium">{{ row.name }}</span>
              <el-tag v-if="row.active" size="small" type="success" class="ml-1">当前</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="大小" width="90">
            <template #default="{ row }">{{ row.sizeGB != null ? row.sizeGB + ' GB' : '—' }}</template>
          </el-table-column>
          <el-table-column label="预计显存" width="100">
            <template #default="{ row }">{{ row.estVRAM != null ? row.estVRAM + ' GB' : '—' }}</template>
          </el-table-column>
          <el-table-column label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button
                link
                type="primary"
                size="small"
                :loading="switching === row.name"
                :disabled="!!switching || row.active"
                @click="switchModel(row)"
              >切换</el-button>
              <el-button link type="danger" size="small" :disabled="row.active" @click="removeModel(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div :class="CARD_CLASS">
        <div class="mb-2 font-medium">下载模型</div>
        <div class="space-y-2">
          <el-input v-model="dl.url" size="small" placeholder="模型下载地址（https://...）" />
          <el-input v-model="dl.name" size="small" placeholder="文件名（可选，需以 .gguf 结尾）" />
          <div class="flex justify-end">
            <el-button type="primary" size="small" :loading="dl.starting" @click="startDownload">开始下载</el-button>
          </div>
        </div>
        <div v-if="jobs.length" class="mt-3">
          <div class="mb-1 text-xs text-gray-400">最近下载任务</div>
          <div v-for="j in jobs.slice(0, 5)" :key="j.id" class="mb-2 rounded border p-2 text-xs dark:border-gray-700">
            <div class="flex items-center gap-2">
              <span class="min-w-0 flex-1 truncate font-medium" :title="j.name">{{ j.name }}</span>
              <el-tag size="small" :type="j.status === 'done' ? 'success' : j.status === 'failed' ? 'danger' : 'warning'">
                {{ jobStatusLabel(j.status) }}
              </el-tag>
            </div>
            <el-progress v-if="j.status === 'running'" :percentage="jobPct(j)" :stroke-width="4" class="mt-1" />
            <div class="mt-1 text-[11px] text-gray-400">
              {{ fmtMB(j.received) }}<template v-if="j.total"> / {{ fmtMB(j.total) }}</template>
              <span v-if="j.error" class="text-rose-500"> · {{ j.error }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div :class="CARD_CLASS">
      <div class="mb-3 flex items-center">
        <div>
          <div class="font-medium">推理参数</div>
          <div class="text-xs text-gray-400">来自 /ops-api/params，保存后自动重启引擎生效</div>
        </div>
        <el-button type="primary" size="small" class="ml-auto" :loading="savingGen" :disabled="!genKeys.length" @click="saveGen">
          保存并重启
        </el-button>
      </div>
      <div v-if="!genKeys.length" class="py-4 text-center text-xs text-gray-400">未读取到参数（引擎可能未启动）</div>
      <el-form v-else label-width="160px" size="small" class="grid gap-x-4 md:grid-cols-2 xl:grid-cols-3">
        <el-form-item v-for="k in genKeys" :key="k" :label="paramLabel(k)">
          <el-input-number
            v-if="typeof genForm[k] === 'number'"
            v-model="genForm[k]"
            :step="k.toLowerCase().includes('temp') || k.toLowerCase().includes('penalty') || k.toLowerCase().includes('top_p') ? 0.05 : 1"
            controls-position="right"
            class="w-full"
          />
          <el-input v-else v-model="genForm[k]" />
        </el-form-item>
      </el-form>
    </div>

    <div :class="CARD_CLASS" class="mt-3">
      <div class="mb-3">
        <div class="font-medium">推理参数默认值</div>
        <div class="text-xs text-gray-400">当前引擎实际生效的采样参数（来自 /props）</div>
      </div>
      <el-table :data="paramRows" size="small" max-height="520" stripe empty-text="未读取到引擎默认参数">
        <el-table-column label="参数" min-width="260">
          <template #default="{ row }">{{ paramLabel(row.k) }}</template>
        </el-table-column>
        <el-table-column label="值" min-width="160">
          <template #default="{ row }">{{ row.v }}</template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>
