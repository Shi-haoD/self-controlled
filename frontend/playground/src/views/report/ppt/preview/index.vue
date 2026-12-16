<script lang="ts" setup>
/**
 * PPT 预览（全屏）
 *  - 文档（?id=）/ 编辑页草稿（?seed=1）：用 PPTist 放映组件真实渲染
 *  - 模板（?templateId=）：模板里存的是「结构」（每页标题/文字），渲染成结构预览卡
 */
import { computed, onMounted, ref } from 'vue';

import { useRoute, useRouter } from 'vue-router';

import { ElMessage } from 'element-plus';
import { MdPreview } from 'md-editor-v3';
import 'md-editor-v3/lib/style.css';

import { requestClient } from '#/api/request';
import { pptApi } from '#/api/ppt';
import PptAiDialog from '../ai-dialog.vue';

const route = useRoute();
const router = useRouter();

const loading = ref(true);
const name = ref('PPT 预览');
const src = ref('');
const docId = ref<number | null>(null);
const aiOpen = ref(false);

/** 模板结构预览 */
const mode = ref<'slides' | 'images' | 'struct'>('slides');
const slideImgs = ref<string[]>([]);
const slideError = ref('');
const slideLoading = ref(false);
const structSlides = ref<any[]>([]);
const structSize = ref('');
const tplFileUrl = ref('');
const genDocId = ref<number | null>(null);
const docContent = ref('');
const docFileUrl = ref('');
const docExt = ref('');
const isPdf = computed(() => {
  if (String(docExt.value || '').toLowerCase() === 'pdf') return true;
  return /\.pdf(\?|$)/i.test(String(docFileUrl.value || ''));
});
const fileKindLabel = computed(() => {
  const k = String(docExt.value || '').toLowerCase();
  if (k === 'pdf') return 'PDF 文档';
  if (k === 'docx' || k === 'doc' || k === 'word') return 'Word 文档';
  if (k === 'xlsx' || k === 'xls' || k === 'excel') return 'Excel 表格';
  return '文档文件';
});

function parseSlides(v: any): any[] {
  if (!v) return [];
  try {
    const arr = typeof v === 'string' ? JSON.parse(v) : v;
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}

function parseStructure(v: any): any {
  if (!v) return null;
  try {
    const obj = typeof v === 'string' ? JSON.parse(v) : v;
    return obj && typeof obj === 'object' ? obj : null;
  } catch {
    return null;
  }
}

async function boot() {
  const id = Number(route.query.id || 0);
  docId.value = id || null;

  // AI 生成并已存到「我的 PPT」的，直接看真实 pptx 页面
  const gid = Number(route.query.docId || 0);
  if (gid) {
    genDocId.value = gid;
    try {
      const doc: any = await requestClient.get(`/biz/pptDocs/${gid}`);
      name.value = doc?.name || 'AI 生成的文档';
      let _k = String(doc?.doc_type || '').toLowerCase();
      if (!_k) _k = !doc?.file_url && doc?.content ? 'md' : 'pptx';
      if (_k === 'md' || (!doc?.file_url && doc?.content && _k !== 'pptx')) {
        docContent.value = String(doc?.content || '');
        mode.value = 'md';
        loading.value = false;
        return;
      }
      docFileUrl.value = String(doc?.file_url || '');
      docExt.value = _k || 'file';
    } catch {
      // ignore
    }
    try {
      slideLoading.value = true;
      const r: any = await requestClient.get(`/ppt/doc/${gid}/slides`, {
        timeout: 300000,
      });
      const pages: string[] = Array.isArray(r?.pages) ? r.pages : [];
      if (pages.length) {
        slideImgs.value = [...pages].sort((a: string, b: string) => {
          const na = Number(String(a).match(/(\d+)\.png$/)?.[1] ?? 0);
          const nb = Number(String(b).match(/(\d+)\.png$/)?.[1] ?? 0);
          return na - nb;
        });
        mode.value = 'images';
        loading.value = false;
        return;
      }
      slideError.value = r?.error || '没有转换出页面';
    } catch (e: any) {
      slideError.value = e?.message || '图片预览不可用';
    } finally {
      slideLoading.value = false;
    }
    // Word / PDF / Excel：同样走逐页图片预览；转不出来就退回文件方式
    if (docFileUrl.value) {
      mode.value = 'file';
      loading.value = false;
      return;
    }
    mode.value = 'struct';
    loading.value = false;
    return;
  }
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
      const tpl: any = await requestClient.get(
        `/biz/pptTemplates/${route.query.templateId}`,
      );
      title = tpl?.name || title;
      tplFileUrl.value = tpl?.file_url || '';
      // 优先：把 pptx 转成逐页图片，看到的就是真实的 PPT
      try {
        slideLoading.value = true;
        const r: any = await requestClient.get(
          `/ppt/${route.query.templateId}/slides`,
          { timeout: 180000 },
        );
        const pages: string[] = Array.isArray(r?.pages) ? r.pages : [];
        if (pages.length > 0) {
          slideImgs.value = [...pages].sort((a: string, b: string) => {
            const na = Number(String(a).match(/(\d+)\.png$/)?.[1] ?? 0);
            const nb = Number(String(b).match(/(\d+)\.png$/)?.[1] ?? 0);
            return na - nb;
          });
          slideError.value = r?.error || '';
          mode.value = 'images';
          name.value = title;
          loading.value = false;
          return;
        }
        slideError.value = r?.error || '没有转换出页面';
      } catch (e: any) {
        slideError.value = e?.message || '图片预览不可用';
      } finally {
        slideLoading.value = false;
      }
      const st = parseStructure(tpl?.slides_json);
      if (st && Array.isArray(st.slides)) {
        mode.value = 'struct';
        structSlides.value = st.slides;
        structSize.value = st.size
          ? `${st.size.width} × ${st.size.height}（${st.size.ratio || ''}）`
          : '';
        name.value = title;
        loading.value = false;
        return;
      }
      slides = parseSlides(tpl?.slides_json);
    }

    name.value = title;
    localStorage.setItem('sc_ppt_preview', JSON.stringify({ title, slides }));
    if (slides.length === 0) {
      // 没有逐页内容时不要塞空 iframe，否则用户只看到一片白
      mode.value = 'struct';
      structSlides.value = [];
      loading.value = false;
      return;
    }
    src.value = `/ppt/preview?v=${Date.now()}`;
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '预览数据加载失败');
    mode.value = 'struct';
    structSlides.value = [];
  } finally {
    loading.value = false;
  }
}

function back() {
  if (genDocId.value) {
    router.push('/report/ppt');
    return;
  }
  if (docId.value) {
    router.push({ path: '/report/ppt/edit', query: { id: docId.value } });
  } else if (route.query.templateId) {
    router.push('/report/ppt');
  } else {
    router.push('/report/ppt');
  }
}

async function downloadGen() {
  if (!genDocId.value) return;
  try {
    if (mode.value === 'md') {
      // Markdown 文档：直接把正文存成 .md 文件
      const blob = new Blob([docContent.value || ''], { type: 'text/markdown;charset=utf-8' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `${name.value || 'document'}.md`;
      a.click();
      URL.revokeObjectURL(a.href);
      return;
    }
    if (mode.value === 'file' && docFileUrl.value) {
      window.open(docFileUrl.value, '_blank');
      return;
    }
    await pptApi.docDownload(genDocId.value, `${name.value || 'ppt'}.pptx`);
  } catch (e: any) {
    ElMessage.error(e?.message || '下载失败');
  }
}

function textsOf(s: any): string[] {
  const arr = s?.texts || [];
  return Array.isArray(arr) ? arr.filter(Boolean).slice(0, 8) : [];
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
      <span v-if="mode === 'slides'" class="text-xs text-gray-400">
        ← → 翻页 · 点底部缩略图跳转
      </span>
      <span v-else-if="mode === 'images'" class="text-xs text-gray-400">
        真实页面预览（{{ slideImgs.length }} 页 · 由模板文件转换，首次生成需几秒）
      </span>
      <span v-else-if="mode === 'md'" class="text-xs text-gray-400">Markdown 文档</span>
    <span v-else-if="mode === 'file'" class="text-xs text-gray-400">{{ fileKindLabel }}</span>
    <span v-else class="text-xs text-gray-400">
        模板结构预览（{{ structSlides.length }} 页{{ structSize ? ' · ' + structSize : '' }}）
        · {{ slideError ? '图片预览不可用（' + slideError + '）' : '生成时会按这个页数和结构填充内容' }}
      </span>
      <span v-if="genDocId" class="text-xs text-emerald-600">{{ mode === 'md' ? 'AI 生成 · 可直接下载 .md' : mode === 'file' ? 'AI 生成 · 可打开原文件' : mode === 'images' && docExt && docExt !== 'pptx' ? 'AI 生成 · 可下载原文件' : 'AI 生成 · 可直接下载 pptx' }}</span>
      <el-button
        v-if="genDocId"
        class="ml-auto"
        size="small"
        type="success"
        @click="downloadGen"
      >
        {{ mode === 'md' ? '下载 .md' : mode === 'file' || (mode === 'images' && docExt && docExt !== 'pptx') ? '打开文件' : '下载 PPT' }}
      </el-button>
      <a
        v-else-if="tplFileUrl"
        class="ml-auto text-xs text-blue-600 hover:underline"
        :href="tplFileUrl"
        target="_blank"
      >
        下载模板文件
      </a>
      <el-button
        v-if="route.query.templateId"
        class="ml-auto"
        size="small"
        type="success"
        @click="aiOpen = true"
      >
        AI 按此模板生成
      </el-button>
      <el-button
        size="small"
        type="primary"
        plain
        @click="router.push('/report/ppt')"
      >
        去我的文档
      </el-button>
    </div>

    <!-- 真实放映 -->
    <div v-if="mode === 'slides'" v-loading="loading" class="min-h-0 flex-1">
      <iframe v-if="src" :src="src" class="h-full w-full" style="border: none" />
    </div>

    <!-- 模板逐页图片（真实 PPT 样子） -->
    <div
      v-else-if="mode === 'images'"
      v-loading="slideLoading"
      class="min-h-0 flex-1 overflow-auto bg-gray-100 p-4 dark:bg-gray-900"
    >
      <div class="mx-auto flex max-w-5xl flex-col gap-4">
        <div
          v-for="(u, i) in slideImgs"
          :key="u"
          class="relative rounded-lg border bg-white shadow-sm dark:border-gray-700"
        >
          <span
            class="absolute left-2 top-2 z-10 rounded bg-black/50 px-1.5 py-0.5 text-[11px] text-white"
          >
            第 {{ i + 1 }} / {{ slideImgs.length }} 页
          </span>
          <img :src="u" class="block w-full rounded-lg" :alt="`第 ${i + 1} 页`" />
        </div>
      </div>
    </div>

    <!-- Markdown 文档预览 -->
    <div v-else-if="mode === 'md'" class="min-h-0 flex-1 overflow-auto bg-white p-4 dark:bg-gray-900">
      <div class="mx-auto max-w-4xl rounded-xl border p-6 dark:border-gray-700">
        <MdPreview :modelValue="docContent" :theme="'light'" />
      </div>
    </div>

    <!-- PDF：浏览器自带阅读器 -->
    <div v-else-if="mode === 'file' && isPdf" class="min-h-0 flex-1">
      <iframe :src="docFileUrl" class="h-full w-full" style="border: none" />
    </div>
    <!-- 其他文件（Word / Excel 等转不出来时） -->
    <div v-else-if="mode === 'file'" class="min-h-0 flex-1 flex flex-col items-center justify-center gap-3 text-sm text-gray-500">
      <div>这是一份 {{ docExt || '文件' }} 文件，暂不支持在线预览</div>
      <a v-if="docFileUrl" :href="docFileUrl" target="_blank" class="text-blue-600 hover:underline">下载 / 打开文件</a>
    </div>

    <!-- 模板结构 -->
    <div v-else v-loading="loading" class="min-h-0 flex-1 overflow-auto bg-gray-50 p-4">
      <div
        v-if="!structSlides.length"
        class="flex h-full flex-col items-center justify-center gap-2 text-center"
      >
        <div class="text-3xl">📄</div>
        <div class="text-sm text-gray-600">这个 PPT 还没有可预览的页面</div>
        <div class="text-xs text-gray-400">
          文档版本可能是空的；模板只有上传时的结构信息时也在这里显示大纲
        </div>
        <div v-if="tplFileUrl" class="mt-2">
          <a class="text-xs text-blue-600 hover:underline" :href="tplFileUrl" target="_blank">
            下载原始文件查看
          </a>
        </div>
      </div>

      <div v-else class="grid grid-cols-2 gap-4 xl:grid-cols-3">
        <div
          v-for="(s, i) in structSlides"
          :key="i"
          class="rounded-lg border bg-white p-3 shadow-sm dark:border-gray-700 dark:bg-gray-900"
        >
          <div class="mb-1 flex items-center gap-2">
            <span class="rounded bg-gray-100 px-1.5 text-[11px] text-gray-500">
              第 {{ s.index || i + 1 }} 页
            </span>
            <span class="truncate text-sm font-semibold">{{ s.title || '（无标题）' }}</span>
          </div>
          <div class="text-[11px] text-gray-400">
            {{ s.layout || '' }}
            <span v-if="s.pictures"> · 图 {{ s.pictures }}</span>
            <span v-if="s.tables"> · 表 {{ s.tables }}</span>
            <span v-if="s.charts"> · 图表 {{ s.charts }}</span>
          </div>
          <ul class="mt-2 space-y-1 text-xs text-gray-600 dark:text-gray-300">
            <li v-for="(t, j) in textsOf(s)" :key="j" class="truncate">· {{ t }}</li>
          </ul>
        </div>
      </div>
    </div>

    <PptAiDialog
      v-model="aiOpen"
      :template-id="route.query.templateId ? Number(route.query.templateId) : null"
      :template-name="name"
    />
  </div>
</template>
