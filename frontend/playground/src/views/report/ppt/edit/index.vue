<script lang="ts" setup>
/**
 * PPT 编辑（全屏页面）：iframe 内嵌 PPTist，通过 __scPPT 桥接读写
 */
import { onMounted, ref } from 'vue';

import { useRoute, useRouter } from 'vue-router';

import { ElMessage } from 'element-plus';

import { requestClient } from '#/api/request';
import PptAiDialog from '../ai-dialog.vue';

const route = useRoute();
const router = useRouter();

const name = ref('未命名 PPT');
const docId = ref<number | null>(null);
const frame = ref<HTMLIFrameElement>();
const saving = ref(false);
const ready = ref(false);
const templateId = ref<number | null>(null);
const loading = ref(true);
const pptSrc = ref(`/ppt/editor?v=${Date.now()}`);
const aiOpen = ref(false);

function parseSlides(v: any): any[] {
  if (!v) return [];
  try {
    const arr = typeof v === 'string' ? JSON.parse(v) : v;
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}

function seed(slides: any[], title: string) {
  if (!slides?.length) return;
  localStorage.setItem('sc_ppt_seed', JSON.stringify({ title, slides }));
}

async function boot() {
  const id = Number(route.query.id || 0);
  try {
    if (id) {
      // 直接按 id 取详情（之前用列表 pageSize=1 再 find，永远找不到 → 空白）
      const res: any = await requestClient.get(`/biz/pptDocs/${id}`);
      const doc = res || {};
      docId.value = doc.id ?? id;
      name.value = doc.name || '未命名 PPT';
      seed(parseSlides(doc.slides), name.value);
    } else if (route.query.templateId) {
      templateId.value = Number(route.query.templateId);
      const tpl: any = await requestClient.get(`/biz/pptTemplates/${templateId.value}`);
      if (tpl) {
        name.value = `${tpl.name} - 副本`;
        let slides = parseSlides(tpl.slides_json);
        if (!slides.length) {
          // 上传的 pptx 存的是「结构对象」而不是 slides 数组：
          // 让后端把真实 pptx 转成可编辑的（文字 + 图片）再种进编辑器
          try {
            const conv: any = await requestClient.get(
              `/ppt/${templateId.value}/pptslides`,
              { timeout: 120000 },
            );
            const list: any[] = Array.isArray(conv?.slides) ? conv.slides : [];
            if (list.length) {
              slides = list;
              ElMessage.success(`已把模板转成 ${list.length} 页可编辑内容（含图片）`);
            }
          } catch {
            // ignore
          }
        }
        seed(slides, name.value);
      }
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '载入失败，已打开空白编辑器');
  } finally {
    loading.value = false;
    ready.value = true;
  }
}

function bridge() {
  const w: any = frame.value?.contentWindow;
  return w?.__scPPT;
}

async function save(asNew = false) {
  const api = bridge();
  if (!api?.ready) return ElMessage.error('编辑器还没加载完，稍等一下');
  let slides: any[] = [];
  try {
    slides = api.getSlides();
  } catch {
    return ElMessage.error('读取幻灯片失败');
  }
  if (!slides.length) return ElMessage.warning('还没有页面');

  const body: any = {
    name: name.value || '未命名 PPT',
    slides: JSON.stringify(slides),
    slide_count: slides.length,
    source: docId.value ? 'saved' : templateId.value ? 'template' : 'blank',
    template_id: templateId.value,
  };
  saving.value = true;
  try {
    if (docId.value && !asNew) {
      await requestClient.put(`/biz/pptDocs/${docId.value}`, body);
    } else {
      const res: any = await requestClient.post('/biz/pptDocs', body);
      docId.value = res?.data?.id ?? res?.id ?? null;
    }
    ElMessage.success('已保存');
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

function goPreview() {
  const api = bridge();
  if (!api?.ready) return ElMessage.error('编辑器还没加载完，稍等一下');
  try {
    const slides = api.getSlides();
    localStorage.setItem('sc_ppt_preview', JSON.stringify({ title: name.value, slides }));
  } catch {
    return ElMessage.error('读取幻灯片失败');
  }
  router.push({ path: '/report/ppt/preview', query: { seed: '1' } });
}

function back() {
  router.push('/report/ppt');
}

onMounted(boot);
</script>

<template>
  <div class="flex h-full w-full flex-col gap-1 p-1">
    <div
      class="flex flex-wrap items-center gap-2 rounded border bg-white px-2 py-1.5 dark:border-gray-700 dark:bg-gray-900"
    >
      <el-button size="small" @click="back">← 返回</el-button>
      <el-input v-model="name" size="small" style="width: 260px" placeholder="PPT 名称" />
      <el-button size="small" type="primary" :loading="saving" @click="save()">保存</el-button>
      <el-button size="small" :loading="saving" @click="save(true)">另存为</el-button>
      <el-button size="small" type="primary" plain @click="goPreview">预览</el-button>
      <el-button
        v-if="templateId"
        size="small"
        type="success"
        @click="aiOpen = true"
      >
        AI 按此模板生成
      </el-button>
      <span class="text-xs text-gray-400">
        编辑器里改完点「保存」写回系统；导出 pptx 用编辑器右上角「导出」
      </span>
    </div>
    <div v-loading="loading" class="min-h-0 flex-1 overflow-hidden rounded border dark:border-gray-700">
      <iframe
        v-if="ready"
        ref="frame"
        :src="pptSrc"
        class="h-full w-full"
        style="border: none"
      ></iframe>
    </div>
    <PptAiDialog
      v-model="aiOpen"
      :template-id="templateId"
      :template-name="name.replace(' - 副本', '')"
    />
  </div>
</template>
