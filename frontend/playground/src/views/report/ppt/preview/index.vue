<script lang="ts" setup>
/**
 * PPT 预览（全屏）：真实渲染（PPTist 放映组件），带缩略图与翻页
 */
import { onMounted, ref } from 'vue';

import { useRoute, useRouter } from 'vue-router';

import { ElMessage } from 'element-plus';

import { requestClient } from '#/api/request';

const route = useRoute();
const router = useRouter();

const loading = ref(true);
const name = ref('PPT 预览');
const src = ref('');
const docId = ref<number | null>(null);

function parseSlides(v: any): any[] {
  if (!v) return [];
  try {
    const arr = typeof v === 'string' ? JSON.parse(v) : v;
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}

async function boot() {
  const id = Number(route.query.id || 0);
  docId.value = id || null;
  try {
    let slides: any[] = [];
    let title = 'PPT 预览';

    if (route.query.seed === '1') {
      // 从编辑页过来：直接用编辑页种好的数据
      const raw = localStorage.getItem('sc_ppt_preview');
      if (raw) {
        const d = JSON.parse(raw);
        title = d.title || title;
        slides = d.slides || [];
      }
    } else if (id) {
      const doc: any = await requestClient.get(`/biz/pptDocs/${id}`);
      title = doc?.name || title;
      slides = parseSlides(doc?.slides);
    } else if (route.query.templateId) {
      const tpl: any = await requestClient.get(`/biz/pptTemplates/${route.query.templateId}`);
      title = tpl?.name || title;
      slides = parseSlides(tpl?.slides_json);
    }

    name.value = title;
    localStorage.setItem('sc_ppt_preview', JSON.stringify({ title, slides }));
    src.value = `/ppt/preview?v=${Date.now()}`;
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '预览数据加载失败');
    src.value = `/ppt/preview?v=${Date.now()}`;
  } finally {
    loading.value = false;
  }
}

function back() {
  if (docId.value) {
    router.push({ path: '/report/ppt/edit', query: { id: docId.value } });
  } else {
    router.push('/report/ppt');
  }
}

onMounted(boot);
</script>

<template>
  <div class="flex h-full w-full flex-col">
    <div
      class="flex flex-wrap items-center gap-2 border-b bg-white px-3 py-1.5 dark:border-gray-700 dark:bg-gray-900"
    >
      <el-button size="small" @click="back">← 返回</el-button>
      <span class="text-sm font-medium">{{ name }}</span>
      <span class="text-xs text-gray-400">← → 翻页 · 点底部缩略图跳转</span>
      <el-button class="ml-auto" size="small" type="primary" plain @click="back">去编辑</el-button>
    </div>
    <div v-loading="loading" class="min-h-0 flex-1">
      <iframe v-if="src" :src="src" class="h-full w-full" style="border: none"></iframe>
    </div>
  </div>
</template>
