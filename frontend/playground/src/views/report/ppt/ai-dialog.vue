<script lang="ts" setup>
/**
 * 「用 AI 按这个模板生成」弹窗
 *  - 年份可选（默认当年），也可以直接给一个年份区间
 *  - 模型可选（不选就走 API Key 里的默认模型）
 *  - 生成过程显示步骤，完成后可直接下载 / 去预览
 */
import { computed, ref, watch } from 'vue';

import { ElMessage } from 'element-plus';

import { pptApi } from '#/api/ppt';
import ModelPicker from '#/components/model-picker/index.vue';

const props = defineProps<{
  modelValue: boolean;
  templateId?: null | number;
  templateName?: string;
}>();

const emit = defineEmits<{ 'update:modelValue': [boolean]; done: [any] }>();

const visible = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit('update:modelValue', v),
});

const nowYear = new Date().getFullYear();
const years = [nowYear + 1, nowYear, nowYear - 1, nowYear - 2];

const year = ref<number>(nowYear);
const title = ref('');
const extra = ref('');
const providerId = ref<any>(null);
const model = ref<any>(null);

const dsList = ref<any[]>([]);
const dsSel = ref<string[]>(['daily_by_project', 'daily_by_month', 'ledger']);

const engine = ref<'local' | 'octop'>('local');
const experts = ref<any[]>([]);
const expertId = ref<string>('drcnet-report');
const expertDesc = computed(
  () => experts.value.find((e: any) => e.id === expertId.value)?.description || '',
);

const running = ref(false);
const stepText = ref('');
const steps = ref<any[]>([]);
const openStep = ref<Record<number, boolean>>({});
const out = ref<any>(null);
let timer: any = null;

const stepIcon = (state: string) => (state === 'error' ? '✗' : state === 'warn' ? '!' : '✓');
const stepClass = (state: string) =>
  state === 'error' ? 'text-rose-500' : state === 'warn' ? 'text-amber-500' : 'text-emerald-600';
function toggleStep(i: number) {
  openStep.value[i] = !openStep.value[i];
}
function allStepsOpen() {
  const open = steps.value.every((_: any, i: number) => openStep.value[i]);
  const next: Record<number, boolean> = {};
  steps.value.forEach((_: any, i: number) => {
    next[i] = !open;
  });
  openStep.value = next;
}
function stepPreview(detail: string) {
  const flat = (detail || '').replace(/\s+/g, ' ').trim();
  return flat.length > 60 ? flat.slice(0, 60) + '…' : flat;
}
function detailLen(detail: string) {
  return (detail || '').length;
}

watch(
  () => props.modelValue,
  async (v) => {
    if (!v) return;
    out.value = null;
    stepText.value = '';
    steps.value = [];
    openStep.value = {};
    title.value = `${props.templateName || '工作汇报'} · ${year.value} 年度汇报`;
    if (!experts.value.length) {
      try {
        const r: any = await pptApi.octopExperts();
        experts.value = Array.isArray(r) ? r : (r?.data?.items ?? r?.data ?? []);
      } catch {
        experts.value = [];
      }
    }
    if (!dsList.value.length) {
      try {
        const r: any = await pptApi.datasets();
        dsList.value = Array.isArray(r) ? r : (r?.data ?? []);
      } catch {
        dsList.value = [];
      }
    }
  },
);

function stop() {
  if (timer) {
    clearInterval(timer);
    timer = null;
  }
  running.value = false;
}

async function poll(tid: string) {
  timer = setInterval(async () => {
    try {
      const r: any = await pptApi.genGet(tid);
      const t = r?.data ?? r;
      const list = t?.steps ?? [];
      steps.value = list;
      const last = list[list.length - 1];
      if (last) stepText.value = `${last.text || last.title || ''}${last.detail ? ' · ' + String(last.detail).slice(0, 40) : ''}`;
      if (t?.status === 'done') {
        stop();
        out.value = t.output ?? t;
        ElMessage.success('生成完成');
        emit('done', out.value);
      } else if (t?.status === 'error') {
        stop();
        ElMessage.error(t?.error || '生成失败');
      }
    } catch {
      // 轮询失败忽略
    }
  }, 1200);
}

async function generate() {
  if (!props.templateId) {
    ElMessage.warning('没有模板 id');
    return;
  }
  running.value = true;
  out.value = null;
  steps.value = [];
  openStep.value = {};
  stepText.value = '准备中…';
  if (engine.value === 'octop') {
    await generateOctop();
    return;
  }
  try {
    const r: any = await pptApi.genStart({
      title: title.value || `${props.templateName || '汇报'}`,
      templateId: props.templateId,
      datasets: dsSel.value,
      year: year.value,
      extra: extra.value || undefined,
      providerId: providerId.value || undefined,
      model: model.value || undefined,
    });
    const tid = r?.id ?? r?.data?.id;
    if (!tid) throw new Error('任务创建失败');
    poll(tid);
  } catch (e: any) {
    stop();
    ElMessage.error(e?.response?.data?.message || e?.message || '生成失败');
  }
}

async function generateOctop() {
  try {
    const r: any = await pptApi.octopStart({
      title: title.value || `${props.templateName || '汇报'}`,
      templateId: props.templateId,
      expertId: expertId.value,
      year: year.value,
      datasets: dsSel.value,
      extra: extra.value || undefined,
    });
    const tid = r?.taskId ?? r?.id ?? r?.data?.taskId ?? r?.data?.id;
    if (!tid) throw new Error('任务创建失败');
    pollOctop(tid);
  } catch (e: any) {
    stop();
    ElMessage.error(e?.response?.data?.message || e?.message || 'octop 生成失败');
  }
}

function pollOctop(tid: string) {
  timer = setInterval(async () => {
    try {
      const r: any = await pptApi.octopTask(tid);
      const t = r?.data ?? r;
      const list = t?.steps ?? [];
      steps.value = list;
      const last = list[list.length - 1];
      if (last) {
        stepText.value = `${last.text || last.title || ''}${last.detail ? ' · ' + String(last.detail).slice(0, 40) : ''}`;
      }
      if (t?.status === 'done') {
        stop();
        out.value = {
          ...(t.output ?? t),
          fileName: `${title.value || 'AI 生成'}.pptx`,
          downloadUrl: (t.output ?? t)?.fileUrl || (t.output ?? t)?.downloadUrl,
        };
        ElMessage.success('octop 专家生成完成');
        emit('done', out.value);
      } else if (t?.status === 'error') {
        stop();
        ElMessage.error(t?.error || '生成失败');
      }
    } catch {
      // 轮询失败忽略
    }
  }, 1500);
}

async function download() {
  const url = out.value?.downloadUrl;
  const fileName = out.value?.fileName || `${title.value}.pptx`;
  if (!url) return;
  try {
    await pptApi.genDownload(url, fileName);
  } catch (e: any) {
    ElMessage.error(e?.message || '下载失败');
  }
}

function goMine() {
  stop();
  visible.value = false;
  emit('done', out.value);
  window.location.hash = '#/report/ppt';
}

function close() {
  stop();
  visible.value = false;
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="`用 AI 生成 · ${templateName || '模板'}`"
    width="560px"
    draggable
    append-to-body
    @close="stop"
  >
    <div class="space-y-3 text-xs">
      <div class="flex items-center gap-2">
        <span class="w-16 shrink-0 text-right text-gray-500">标题</span>
        <el-input v-model="title" size="small" placeholder="生成的 PPT 标题" />
      </div>
      <div class="flex items-center gap-2">
        <span class="w-16 shrink-0 text-right text-gray-500">引擎</span>
        <el-radio-group v-model="engine" size="small">
          <el-radio-button value="local">本地模型</el-radio-button>
          <el-radio-button value="octop">octop 专家</el-radio-button>
        </el-radio-group>
        <span class="text-[11px] text-gray-400">
          {{ engine === 'octop' ? '交给 octop 的专家 agent 做（会读模板、自己排版）' : '用本站 AI 直接生成' }}
        </span>
      </div>
      <div v-if="engine === 'octop'" class="flex items-start gap-2">
        <span class="w-16 shrink-0 pt-1 text-right text-gray-500">专家</span>
        <div class="flex-1">
          <el-select v-model="expertId" size="small" filterable class="w-full">
            <el-option
              v-for="e in experts"
              :key="e.id"
              :label="e.name"
              :value="e.id"
            >
              <span>{{ e.name }}</span>
              <span class="ml-2 text-[11px] text-gray-400">{{ e.id }}</span>
            </el-option>
          </el-select>
          <div v-if="expertDesc" class="mt-1 text-[11px] leading-4 text-gray-400">
            {{ expertDesc }}
          </div>
        </div>
      </div>
      <div class="flex items-center gap-2">
        <span class="w-16 shrink-0 text-right text-gray-500">年份</span>
        <el-select v-model="year" size="small" style="width: 140px">
          <el-option v-for="y in years" :key="y" :label="`${y} 年`" :value="y" />
        </el-select>
        <span class="text-[11px] text-gray-400">数据按这一年统计；模板页数不变</span>
      </div>
      <div v-if="engine === 'local'" class="flex items-start gap-2">
        <span class="w-16 shrink-0 pt-1 text-right text-gray-500">模型</span>
        <div class="flex-1">
          <ModelPicker
            v-model:provider-id="providerId"
            v-model:model="model"
            placeholder="不选就用 API Key 里的默认模型"
          />
        </div>
      </div>
      <div class="flex items-start gap-2">
        <span class="w-16 shrink-0 pt-1 text-right text-gray-500">数据</span>
        <el-checkbox-group v-model="dsSel" class="flex flex-col gap-1">
          <el-checkbox
            v-for="d in dsList"
            :key="d.code || d.key || d.name"
            :value="d.code || d.key"
            size="small"
          >
            {{ d.name }}
          </el-checkbox>
        </el-checkbox-group>
      </div>
      <div class="flex items-start gap-2">
        <span class="w-16 shrink-0 pt-1 text-right text-gray-500">额外要求</span>
        <el-input
          v-model="extra"
          type="textarea"
          :rows="2"
          size="small"
          placeholder="例如：语气正式、突出 AI 能力、多写数据"
        />
      </div>

      <div v-if="steps.length || running" class="rounded-lg border bg-gray-50/70 p-2 dark:border-gray-700 dark:bg-gray-800/40">
        <div class="mb-1 flex items-center gap-2 text-[11px] text-gray-500">
          <span class="font-medium text-gray-700 dark:text-gray-200">AI 执行过程</span>
          <span class="text-gray-400">共 {{ steps.length }} 步</span>
          <span v-if="running" class="animate-pulse text-blue-500">进行中…</span>
          <el-button v-if="steps.length" class="ml-auto" size="small" link @click="allStepsOpen()">
            {{ steps.every((_: any, i: number) => openStep[i]) ? '全部收起' : '全部展开' }}
          </el-button>
        </div>
        <div class="max-h-[38vh] space-y-0.5 overflow-auto">
          <div v-for="(s, i) in steps" :key="i">
            <div
              class="flex items-start gap-2 rounded px-1 py-1 text-[11px] leading-5"
              :class="s.detail ? 'cursor-pointer select-none hover:bg-gray-100 dark:hover:bg-gray-700/40' : ''"
              @click="s.detail && toggleStep(i)"
            >
              <span :class="stepClass(s.state)" class="w-3 shrink-0">{{ stepIcon(s.state) }}</span>
              <span class="w-14 shrink-0 font-mono text-gray-400">{{ s.at }}</span>
              <span class="min-w-0 flex-1">
                <span class="font-medium text-gray-700 dark:text-gray-200">{{ s.text }}</span>
                <span v-if="s.detail && !openStep[i]" class="ml-1 text-gray-400">· {{ stepPreview(s.detail) }}</span>
              </span>
              <span v-if="s.detail" class="shrink-0 text-[10px] text-gray-400">
                {{ openStep[i] ? detailLen(s.detail) + ' · 收起' : detailLen(s.detail) + ' · 展开' }}
              </span>
            </div>
            <pre
              v-if="s.detail && openStep[i]"
              class="ml-[64px] mb-1 max-h-56 overflow-auto whitespace-pre-wrap break-all rounded-lg border bg-white px-2 py-1.5 font-mono text-[10.5px] leading-5 text-gray-600 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-300"
            >{{ s.detail }}</pre>
          </div>
          <div v-if="!steps.length" class="py-3 text-center text-[11px] text-gray-400">准备中…</div>
        </div>
      </div>

      <div v-if="out" class="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-[11px] dark:border-emerald-800 dark:bg-emerald-900/20">
        <div class="flex items-center gap-2 text-sm font-medium text-emerald-700 dark:text-emerald-300">
          <span>✓ 已生成 {{ out.pageCount || '' }} 页</span>
          <span v-if="out.docId" class="rounded bg-emerald-600 px-1.5 py-0.5 text-[10px] text-white">已存到我的 PPT</span>
        </div>
        <div class="mt-2 flex flex-wrap gap-2">
          <el-button size="small" type="success" @click="download">下载 PPT</el-button>
          <el-button v-if="out.docId" size="small" @click="goMine">去「我的 PPT」查看</el-button>
          <el-button size="small" @click="close">关闭</el-button>
        </div>
      </div>
    </div>

    <template #footer>
      <el-button size="small" @click="close">取消</el-button>
      <el-button size="small" type="primary" :loading="running" @click="generate">
        {{ running ? '生成中…' : '开始生成' }}
      </el-button>
    </template>
  </el-dialog>
</template>
