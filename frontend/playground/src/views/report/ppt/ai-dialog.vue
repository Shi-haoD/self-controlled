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

const running = ref(false);
const stepText = ref('');
const out = ref<any>(null);
let timer: any = null;

watch(
  () => props.modelValue,
  async (v) => {
    if (!v) return;
    out.value = null;
    stepText.value = '';
    title.value = `${props.templateName || '工作汇报'} · ${year.value} 年度汇报`;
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
      const steps = t?.steps ?? [];
      const last = steps[steps.length - 1];
      if (last) stepText.value = `${last.title || ''}${last.detail ? ' · ' + last.detail : ''}`;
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
  stepText.value = '准备中…';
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
        <span class="w-16 shrink-0 text-right text-gray-500">年份</span>
        <el-select v-model="year" size="small" style="width: 140px">
          <el-option v-for="y in years" :key="y" :label="`${y} 年`" :value="y" />
        </el-select>
        <span class="text-[11px] text-gray-400">数据按这一年统计；模板页数不变</span>
      </div>
      <div class="flex items-start gap-2">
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

      <div v-if="stepText || running" class="rounded bg-gray-50 px-2 py-1.5 text-[11px] text-gray-600">
        <span v-if="running" class="mr-1 inline-block animate-pulse text-blue-500">●</span>
        {{ stepText || '执行中…' }}
      </div>

      <div v-if="out" class="rounded border border-emerald-200 bg-emerald-50 px-2 py-2 text-[11px]">
        <div class="font-medium text-emerald-700">已生成 {{ out.pageCount || '' }} 页</div>
        <div class="mt-1 flex gap-2">
          <el-button size="small" type="success" @click="download">下载 PPT</el-button>
          <el-button size="small" @click="visible = false">关闭</el-button>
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
