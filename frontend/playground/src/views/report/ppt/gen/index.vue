<script setup lang="ts">
import type { PptTemplate } from '#/api/ppt';

import { computed, onMounted, onUnmounted, reactive, ref } from 'vue';

import { Page } from '@vben/common-ui';

import {
  ElButton,
  ElCheckbox,
  ElCheckboxGroup,
  ElDatePicker,
  ElInput,
  ElMessage,
  ElOption,
  ElSelect,
  ElTag,
} from 'element-plus';

import { pptApi } from '#/api/ppt';

const templates = ref<PptTemplate[]>([]);
const datasets = ref<any[]>([]);
const loading = ref(false);
const uploading = ref(false);
const genId = ref('');
const taskStatus = ref<'done' | 'error' | 'idle' | 'running'>('idle');
const steps = ref<any[]>([]);
const output = reactive({ content: '', fileName: '', pageCount: 0, downloadUrl: '' });
const timer = ref<any>(null);

const form = reactive({
  title: '2026 年度工作汇报',
  templateId: '' as any,
  datasetCodes: ['daily_by_project', 'daily_work', 'ledger'] as string[],
  range: [] as string[],
  extra: '',
});

const fileInput = ref<HTMLInputElement>();

const currentTpl = computed(() =>
  templates.value.find((t) => String(t.id) === String(form.templateId)),
);

const tplBrief = computed(() => {
  const t: any = currentTpl.value;
  if (!t?.slides_json) return null;
  try {
    const s = JSON.parse(t.slides_json);
    return { count: s.slideCount || 0, kind: s.kind || 'pptx' };
  } catch {
    return null;
  }
});

const kindOf = (t: PptTemplate) => {
  const u = (t.file_url || '').toLowerCase();
  if (u.endsWith('.docx')) return 'Word';
  if (u.endsWith('.pdf')) return 'PDF';
  return 'PPT';
};

async function loadBase() {
  loading.value = true;
  try {
    const [tpl, ds] = await Promise.all([pptApi.list(), pptApi.datasets()]);
    const t: any = tpl;
    templates.value = Array.isArray(t) ? t : (t?.items ?? []);
    const d: any = ds;
    datasets.value = Array.isArray(d) ? d : (d?.items ?? []);
  } catch (e: any) {
    ElMessage.error(e?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

function pickFile() {
  fileInput.value?.click();
}

async function onUpload(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  uploading.value = true;
  try {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('name', file.name.replace(/\.[^.]+$/, ''));
    fd.append('category', '自定义模板');
    const res: any = await pptApi.upload(fd);
    ElMessage.success('模板已上传并解析');
    await loadBase();
    if (res?.id) form.templateId = res.id;
    else if (res?.template?.id) form.templateId = res.template.id;
  } catch (err: any) {
    ElMessage.error(err?.message || '上传失败');
  } finally {
    uploading.value = false;
    if (input) input.value = '';
  }
}

function stepIcon(state: string) {
  if (state === 'run') return '◐';
  if (state === 'error') return '✕';
  if (state === 'warn') return '!';
  return '✓';
}

function stepClass(state: string) {
  if (state === 'run') return 'text-blue-600';
  if (state === 'error') return 'text-red-600';
  if (state === 'warn') return 'text-amber-600';
  return 'text-emerald-600';
}

function stopPoll() {
  if (timer.value) {
    clearInterval(timer.value);
    timer.value = null;
  }
}

async function poll(id: string) {
  stopPoll();
  timer.value = setInterval(async () => {
    try {
      const t: any = await pptApi.genGet(id);
      steps.value = t.steps || [];
      if (t.status === 'done') {
        stopPoll();
        taskStatus.value = 'done';
        output.content = t.content || '';
        output.fileName = t.output?.fileName || '';
        output.pageCount = t.output?.pageCount || 0;
        output.downloadUrl = t.output?.downloadUrl || '';
        ElMessage.success('生成完成');
      } else if (t.status === 'error') {
        stopPoll();
        taskStatus.value = 'error';
        ElMessage.error(t.error || '生成失败');
      }
    } catch {
      stopPoll();
      taskStatus.value = 'error';
    }
  }, 900);
}

async function generate() {
  if (!form.datasetCodes.length) {
    ElMessage.warning('至少选择一个数据集');
    return;
  }
  steps.value = [];
  taskStatus.value = 'running';
  output.content = '';
  output.downloadUrl = '';
  try {
    const body: any = {
      title: form.title,
      templateId: form.templateId || null,
      datasetCodes: form.datasetCodes,
      extra: form.extra,
    };
    if (form.range?.length === 2) {
      body.start = form.range[0];
      body.end = form.range[1];
    }
    const r: any = await pptApi.genStart(body);
    genId.value = r?.id || '';
    if (!genId.value) throw new Error('任务创建失败');
    poll(genId.value);
  } catch (e: any) {
    taskStatus.value = 'error';
    ElMessage.error(e?.message || '启动失败');
  }
}

async function download() {
  if (!output.downloadUrl) return;
  try {
    await pptApi.genDownload(output.downloadUrl, output.fileName || 'report.pptx');
  } catch (e: any) {
    ElMessage.error(e?.message || '下载失败');
  }
}

onMounted(loadBase);
onUnmounted(stopPoll);
</script>

<template>
  <Page auto-content-height>
    <div class="flex h-full min-h-0 gap-3">
      <!-- 左：配置 -->
      <div class="w-[360px] shrink-0 overflow-auto rounded-lg border bg-card p-3">
        <div class="mb-2 text-sm font-semibold">生成设置</div>

        <div class="mb-3">
          <div class="mb-1 text-xs text-gray-500">报告名称</div>
          <ElInput v-model="form.title" placeholder="例如：2026 年度工作汇报" />
        </div>

        <div class="mb-3">
          <div class="mb-1 flex items-center justify-between">
            <span class="text-xs text-gray-500">模板（PPT / Word / PDF）</span>
            <ElButton size="small" :loading="uploading" @click="pickFile">
              上传模板
            </ElButton>
          </div>
          <input
            ref="fileInput"
            accept=".pptx,.docx,.pdf"
            class="hidden"
            type="file"
            @change="onUpload"
          />
          <ElSelect
            v-model="form.templateId"
            class="w-full"
            clearable
            placeholder="不选则用内置版式"
          >
            <ElOption
              v-for="t in templates"
              :key="t.id"
              :label="t.name"
              :value="t.id"
            >
              <span class="mr-2">{{ t.name }}</span>
              <ElTag size="small" type="info">{{ kindOf(t) }}</ElTag>
            </ElOption>
          </ElSelect>
          <div v-if="tplBrief" class="mt-1 text-xs text-gray-400">
            已解析：{{ tplBrief.count }} 页 · {{ tplBrief.kind }}
          </div>
        </div>

        <div class="mb-3">
          <div class="mb-1 text-xs text-gray-500">数据集（可多选）</div>
          <div class="max-h-[190px] overflow-auto rounded border p-2">
            <ElCheckboxGroup v-model="form.datasetCodes" class="flex flex-col gap-1">
              <ElCheckbox
                v-for="d in datasets"
                :key="d.code"
                :label="d.code"
                class="!mr-0"
              >
                <span class="text-xs">{{ d.name }}</span>
                <span class="ml-1 text-[11px] text-gray-400">
                  {{ (d.fields || []).slice(0, 3).join(' / ') }}
                </span>
              </ElCheckbox>
            </ElCheckboxGroup>
          </div>
        </div>

        <div class="mb-3">
          <div class="mb-1 text-xs text-gray-500">时间范围</div>
          <ElDatePicker
            v-model="form.range"
            class="!w-full"
            end-placeholder="结束"
            range-separator="~"
            start-placeholder="开始"
            type="daterange"
            value-format="YYYY-MM-DD"
          />
        </div>

        <div class="mb-3">
          <div class="mb-1 text-xs text-gray-500">补充要求（可选）</div>
          <ElInput
            v-model="form.extra"
            :rows="2"
            placeholder="例如：突出重点项目与数据成果，面向部门领导"
            type="textarea"
          />
        </div>

        <ElButton
          class="w-full"
          :loading="taskStatus === 'running'"
          type="primary"
          @click="generate"
        >
          {{ taskStatus === 'running' ? '生成中…' : '按模板生成' }}
        </ElButton>
      </div>

      <!-- 右：过程 + 结果 -->
      <div class="min-w-0 flex-1 overflow-auto rounded-lg border bg-card">
        <div class="flex items-center justify-between border-b px-4 py-2">
          <div class="text-sm font-semibold">AI 生成过程</div>
          <div class="flex items-center gap-2">
            <ElTag v-if="taskStatus === 'running'" type="primary">进行中</ElTag>
            <ElTag v-else-if="taskStatus === 'done'" type="success">已完成</ElTag>
            <ElTag v-else-if="taskStatus === 'error'" type="danger">失败</ElTag>
            <ElButton
              v-if="output.downloadUrl"
              size="small"
              type="primary"
              @click="download"
            >
              下载 PPT{{ output.pageCount ? `（${output.pageCount} 页）` : '' }}
            </ElButton>
          </div>
        </div>

        <div class="p-4">
          <div v-if="!steps.length" class="py-16 text-center text-sm text-gray-400">
            左侧选择模板与数据集，点「按模板生成」
            <div class="mt-1 text-xs">
              AI 会读取数据集内容，按模板页数生成大纲并填充成 PPTX
            </div>
          </div>

          <div v-else class="rounded bg-gray-50 p-3">
            <div
              v-for="(s, i) in steps"
              :key="i"
              class="flex items-start gap-2 py-0.5 text-xs"
            >
              <span :class="stepClass(s.state)">{{ stepIcon(s.state) }}</span>
              <span class="text-gray-400">{{ s.at }}</span>
              <span :class="stepClass(s.state)">{{ s.text }}</span>
              <span v-if="s.detail" class="text-gray-400">· {{ s.detail }}</span>
            </div>
          </div>

          <div v-if="output.content" class="mt-4">
            <div class="mb-2 text-sm font-semibold">大纲预览</div>
            <pre class="whitespace-pre-wrap text-xs leading-6 text-gray-700">{{
              output.content
            }}</pre>
          </div>
        </div>
      </div>
    </div>
  </Page>
</template>
