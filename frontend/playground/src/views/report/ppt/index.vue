<script lang="ts" setup>
/**
 * 汇报中心 · 我的文档（PPT / Markdown / Word / PDF 等产出物，含模板库）
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { useRouter } from 'vue-router';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';
import { pptApi } from '#/api/ppt';
import { reportApi } from '#/api/report';
import PptAiDialog from './ai-dialog.vue';

const router = useRouter();

const tab = ref<'mine' | 'template' | 'public'>('mine');
const loading = ref(false);
const docs = ref<any[]>([]);
const templates = ref<any[]>([]);

const previewOpen = ref(false);
const aiOpen = ref(false);
const aiTpl = ref<any>(null);

// 生成记录（AI 生成过的任务）
const genOpen = ref(false);
const genLoading = ref(false);
const genList = ref<any[]>([]);

async function openGen() {
  genOpen.value = true;
  genLoading.value = true;
  try {
    const r: any = await pptApi.docList({ page: 1, pageSize: 100 });
    const items = r?.items || (r as any)?.data?.items || [];
    genList.value = items
      .filter((d: any) => !!d.file_url)
      .map((d: any) => ({
        id: d.id,
        title: d.name,
        pageCount: d.slide_count,
        createdAt: (d.create_time || '').replace('T', ' ').slice(0, 16),
        source: (d.name || '').includes('·') ? 'octop 专家' : 'AI 生成',
      }));
  } catch {
    genList.value = [];
  } finally {
    genLoading.value = false;
  }
}

/** AI 生成的 PPT 自带 pptx 文件，预览走逐页图片 */
function docKind(d: any): string {
    const t = String(d?.doc_type || '').toLowerCase();
    if (t && t !== 'pptx') return t;
    if (!d?.file_url && d?.content) return 'md';
    const u = String(d?.file_url || '').toLowerCase();
    if (u.endsWith('.md')) return 'md';
    if (u.endsWith('.docx')) return 'docx';
    if (u.endsWith('.pdf')) return 'pdf';
    if (u.endsWith('.xlsx')) return 'xlsx';
    return 'pptx';
  }
  function docBadge(d: any): string {
    const k = docKind(d);
    if (k === 'md') return 'Markdown 文档';
    if (k === 'pptx') return 'AI 生成 · 可下载';
    if (k === 'docx') return 'Word 文档';
    if (k === 'pdf') return 'PDF 文档';
    return k.toUpperCase();
  }
  function isGenerated(d: any) {
    return !!d?.file_url || !!d?.content || docKind(d) !== 'pptx';
  }

async function downloadGenerated(d: any) {
    try {
      const k = docKind(d);
      if (k === 'md') {
        const full: any = await requestClient.get(`/biz/pptDocs/${d.id}`);
        const blob = new Blob([String(full?.content || '')], { type: 'text/markdown;charset=utf-8' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = `${d.name || 'document'}.md`;
        a.click();
        URL.revokeObjectURL(a.href);
        return;
      }
      if (k === 'pptx') {
        await pptApi.docDownload(d.id, `${d.name || 'ppt'}.pptx`);
        return;
      }
      if (d.file_url) window.open(d.file_url, '_blank');
    } catch (e: any) {
      ElMessage.error(e?.message || '下载失败');
    }
  }

function openAi(t: any) {
  aiTpl.value = t;
  aiOpen.value = true;
}
const previewSlides = ref<any[]>([]);
const previewName = ref('');

const uploadOpen = ref(false);
const uploading = ref(false);
const uploadForm = reactive({ name: '', category: '通用', desc: '' });
const pickedFile = ref<File | null>(null);

const searchText = ref('');
const sourceFilter = ref<'all' | 'local' | 'octop' | 'manual'>('all');
const sortBy = ref<'new' | 'pages'>('new');
const selecting = ref(false);
const selectedIds = ref<number[]>([]);

const shownDocs = computed(() => {
  let list = docs.value.slice();
  const q = searchText.value.trim().toLowerCase();
  if (q) list = list.filter((d: any) => String(d.name || '').toLowerCase().includes(q));
  if (sourceFilter.value !== 'all') {
    list = list.filter((d: any) => {
      const src = String(d.source || '');
      if (sourceFilter.value === 'manual') return src !== 'ai' && src !== 'octop';
      return src === sourceFilter.value;
    });
  }
  list.sort((a: any, b: any) =>
    sortBy.value === 'pages'
      ? slideCount(b) - slideCount(a)
      : String(b.update_time || '').localeCompare(String(a.update_time || '')),
  );
  return list;
});

function thumbUrl(d: any) {
  return `/uploads/ppt-preview/doc-${d.id}/1.png`;
}
function goAi(t: any) {
  router.push({ path: '/report/ai', query: { pptTemplate: String(t.id) } });
}
function togglePick(id: number) {
  const i = selectedIds.value.indexOf(id);
  if (i >= 0) selectedIds.value.splice(i, 1);
  else selectedIds.value.push(id);
}
async function deleteSelected() {
  if (!selectedIds.value.length) return;
  try {
    await ElMessageBox.confirm(`确定删除选中的 ${selectedIds.value.length} 份 PPT？`, '批量删除', {
      type: 'warning',
    });
    for (const id of [...selectedIds.value]) {
      const d = docs.value.find((x: any) => x.id === id);
      if (d) await pptApi.removeDoc(d.id);
    }
    selectedIds.value = [];
    selecting.value = false;
    await load();
    ElMessage.success('已删除');
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error(e.message || '删除失败');
  }
}

const COLOR_PRESETS = ['#3B82F6', '#6366F1', '#8B5CF6', '#EC4899', '#EF4444', '#F59E0B', '#10B981', '#0EA5E9'];

async function load() {
  loading.value = true;
  try {
    const [d, t] = await Promise.all([
      requestClient.get('/biz/pptDocs', { params: { page: 1, pageSize: 500 } }),
      requestClient.get('/biz/pptTemplates', { params: { page: 1, pageSize: 500 } }),
    ]);
    docs.value = (d as any)?.items || [];
    templates.value = (t as any)?.items || [];
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

const myTemplates = computed(() => templates.value.filter((t) => !t.is_builtin));
const publicTemplates = computed(() => templates.value.filter((t) => t.is_builtin));

function parseSlides(v: any): any[] {
  if (!v) return [];
  try {
    const arr = typeof v === 'string' ? JSON.parse(v) : v;
    if (Array.isArray(arr)) return arr;
    // 模板存的是结构对象 { slideCount, size, slides: [...] }
    if (arr && Array.isArray(arr.slides)) return arr.slides;
    if (arr && typeof arr.slideCount === 'number') {
      return Array.from({ length: arr.slideCount }, () => ({}));
    }
    return [];
  } catch {
    return [];
  }
}

function slideCount(item: any) {
  if (item.slide_count) return item.slide_count;
  return parseSlides(item.slides || item.slides_json).length;
}

/** 首页缩略图数据：取第一页的标题 + 前两行文本 */
function thumbOf(item: any) {
  const slides = parseSlides(item.slides || item.slides_json);
  const first = slides[0];
  const els = first?.elements || [];
  const texts = els
    .filter((e: any) => e.type === 'text')
    .map((e: any) => String(e.content || '').replace(/<[^>]+>/g, '').trim())
    .filter(Boolean);
  const title = texts[0]?.slice(0, 24) || item.name || '未命名';
  const lines = texts.slice(1, 3).map((t: string) => t.slice(0, 20));
  const bg = first?.background?.color || item.cover_color || '#3B82F6';
  return { title, lines, bg: typeof bg === 'string' ? bg : '#3B82F6', count: slides.length };
}

function openItem(doc: any) {
  if (isGenerated(doc)) {
    router.push({ path: '/report/ppt/preview', query: { docId: doc.id } });
    return;
  }
  openEditor(doc);
}

function openEditor(doc?: any, template?: any) {
  if (template) {
    router.push({ path: '/report/ppt/edit', query: { templateId: template.id } });
    return;
  }
  if (doc) {
    router.push({ path: '/report/ppt/edit', query: { id: doc.id } });
    return;
  }
  router.push({ path: '/report/ppt/edit' });
}

function previewDoc(doc: any) {
  if (isGenerated(doc)) {
    router.push({ path: '/report/ppt/preview', query: { docId: doc.id } });
    return;
  }
  router.push({ path: '/report/ppt/preview', query: { id: doc.id } });
}

/** 模板预览用 templateId（模板存在 slides_json 字段，和文档不是同一张表） */
function previewTemplate(t: any) {
  router.push({ path: '/report/ppt/preview', query: { templateId: t.id } });
}

function slideTitle(s: any): string {
  const els = s?.elements || [];
  const texts = els
    .filter((e: any) => e.type === 'text')
    .map((e: any) => (e.content || '').replace(/<[^>]+>/g, '').trim())
    .filter(Boolean);
  return texts[0]?.slice(0, 40) || '（无标题）';
}

function slideTexts(s: any): string[] {
  const els = s?.elements || [];
  return els
    .filter((e: any) => e.type === 'text')
    .map((e: any) => (e.content || '').replace(/<[^>]+>/g, '').trim())
    .filter(Boolean)
    .slice(1, 5);
}

function openTaskFile(g: any) {
  const url = `/api/v1/ppt/gen/${g.taskId}/file`;
  void pptApi.genDownload(url, `${g.title || 'ppt'}.pptx`);
}

async function removeDoc(doc: any) {
  try {
    await ElMessageBox.confirm(`删除「${doc.name}」？`, '删除确认', { type: 'warning' });
  } catch {
    return;
  }
  await requestClient.delete(`/biz/pptDocs/${doc.id}`);
  ElMessage.success('已删除');
  await load();
}

async function removeTemplate(t: any) {
  try {
    await ElMessageBox.confirm(`删除模板「${t.name}」？`, '删除确认', { type: 'warning' });
  } catch {
    return;
  }
  await requestClient.delete(`/biz/pptTemplates/${t.id}`);
  ElMessage.success('已删除');
  await load();
}

function onPickFile(e: Event) {
  pickedFile.value = (e.target as HTMLInputElement).files?.[0] || null;
  const f = pickedFile.value;
  if (f && !uploadForm.name) uploadForm.name = f.name.replace(/\.(pptx|ppt)$/i, '');
}

async function doUpload() {
  if (!pickedFile.value) return ElMessage.warning('请选择 .pptx / .docx / .pdf 文件');
  uploading.value = true;
  try {
    const fd = new FormData();
    fd.append('file', pickedFile.value);
    fd.append('name', uploadForm.name || pickedFile.value.name);
    fd.append('category', uploadForm.category || '通用');
    fd.append('desc', uploadForm.desc || '');
    // 走 pptApi.upload（requestClient）：自动带 token、过期自动刷新/跳登录
    await pptApi.upload(fd);
    ElMessage.success('已上传模板');
    uploadOpen.value = false;
    pickedFile.value = null;
    uploadForm.name = '';
    await load();
  } catch (e: any) {
    ElMessage.error(e.message || '上传失败');
  } finally {
    uploading.value = false;
  }
}

function downloadTemplate(t: any) {
  if (t.file_url) window.open(t.file_url, '_blank');
  else ElMessage.info('这个模板没有源文件');
}

onMounted(load);
</script>

<template>
  <div class="flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <!-- 顶栏 -->
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-sm font-medium">我的文档</span>
      <el-radio-group v-model="tab" size="small">
        <el-radio-button value="mine">我的文档（{{ docs.length }}）</el-radio-button>
        <el-radio-button value="template">我的模板（{{ myTemplates.length }}）</el-radio-button>
        <el-radio-button value="public">公共模板（{{ publicTemplates.length }}）</el-radio-button>
      </el-radio-group>
      <template v-if="tab === 'mine'">
        <el-input
          v-model="searchText"
          size="small"
          placeholder="搜索标题"
          clearable
          style="width: 150px"
        />
        <el-select v-model="sourceFilter" size="small" style="width: 120px">
          <el-option label="全部来源" value="all" />
          <el-option label="AI · 本地" value="local" />
          <el-option label="AI · octop" value="octop" />
          <el-option label="手写" value="manual" />
        </el-select>
        <el-select v-model="sortBy" size="small" style="width: 110px">
          <el-option label="最新在前" value="new" />
          <el-option label="页数多在前" value="pages" />
        </el-select>
        <el-button size="small" :type="selecting ? 'warning' : 'default'" @click="selecting = !selecting; selectedIds = []">
          {{ selecting ? '退出多选' : '多选' }}
        </el-button>
        <el-button v-if="selecting" size="small" type="danger" :disabled="!selectedIds.length" @click="deleteSelected">
          删除所选（{{ selectedIds.length }}）
        </el-button>
      </template>
      <div class="ml-auto flex gap-2">
        <el-button size="small" @click="openGen">生成记录</el-button>
        <el-button size="small" @click="load">刷新</el-button>
        <el-button v-if="tab === 'mine'" size="small" type="primary" @click="openEditor()">
          + 新建 PPT
        </el-button>
        <el-button v-else size="small" type="primary" @click="uploadOpen = true">
          + 上传模板
        </el-button>
      </div>
    </div>

    <div v-loading="loading" class="min-h-0 w-full flex-1 overflow-auto">
      <!-- 我的 PPT -->
      <div v-if="tab === 'mine'" class="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5">
        <div
          v-for="d in shownDocs"
          :key="d.id"
          class="group flex cursor-pointer flex-col overflow-hidden rounded-lg border bg-white shadow-sm transition hover:shadow-md dark:border-gray-700 dark:bg-gray-900"
          @click="selecting ? togglePick(d.id) : openItem(d)"
        >
          <!-- 首页缩略图（真实渲染图，加载失败回落到色块） -->
          <div class="relative aspect-[16/9] w-full overflow-hidden" :style="{ background: thumbOf(d).bg }">
<img
            v-if="docKind(d) !== 'md'"
            :src="thumbUrl(d)"
            class="h-full w-full object-cover"
            loading="lazy"
            alt=""
            @error="(e) => ((e.target as HTMLImageElement).style.display = 'none')"
          />
          <div v-else class="flex h-full flex-col items-center justify-center gap-1 text-gray-400">
            <div class="text-2xl">📄</div>
            <div class="text-[11px]">Markdown 文档</div>
          </div>
            <div class="pointer-events-none absolute inset-0 flex flex-col justify-center px-3 text-white opacity-0">
              <div class="line-clamp-2 text-sm font-semibold drop-shadow">{{ thumbOf(d).title }}</div>
            </div>
            <input
              v-if="selecting"
              type="checkbox"
              class="absolute right-2 top-2 z-20 h-4 w-4"
              :checked="selectedIds.includes(d.id)"
              @click.stop="togglePick(d.id)"
            />
            <div class="absolute bottom-1 right-2 rounded bg-black/40 px-1 text-[10px] text-white">
{{ docKind(d) === 'pptx' ? slideCount(d) + ' 页' : docBadge(d) }}
      </div>
            <div
              v-if="isGenerated(d)"
              class="absolute left-1 top-1 rounded bg-emerald-600/90 px-1.5 py-0.5 text-[10px] text-white"
            >
{{ docBadge(d) }}
        </div>
            <div class="absolute inset-0 hidden items-center justify-center gap-2 bg-black/45 group-hover:flex">
              <el-button v-if="isGenerated(d)" size="small" @click.stop="previewDoc(d)">预览</el-button>
              <el-button v-if="isGenerated(d)" size="small" type="success" @click.stop="downloadGenerated(d)">
                下载
              </el-button>
              <template v-else>
                <el-button size="small" type="primary" @click.stop="openEditor(d)">编辑</el-button>
                <el-button size="small" @click.stop="previewDoc(d)">预览</el-button>
              </template>
            </div>
          </div>
          <div class="flex items-center gap-1 p-2 text-xs">
            <span class="truncate">{{ d.name }}</span>
            <span class="ml-auto text-[10px] text-gray-400">{{ (d.update_time || '').slice(5, 10) }}</span>
            <span class="cursor-pointer text-red-500" @click.stop="removeDoc(d)">删</span>
          </div>
        </div>
        <div v-if="!docs.length" class="col-span-full py-24 text-center text-sm text-gray-400">
          还没有文档，点右上角「+ 新建 PPT」开始
        </div>
      </div>

      <!-- 模板 -->
      <div v-else class="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5">
        <div
          v-for="t in tab === 'template' ? myTemplates : publicTemplates"
          :key="t.id"
          class="group flex flex-col overflow-hidden rounded-lg border bg-white shadow-sm transition hover:shadow-md dark:border-gray-700 dark:bg-gray-900"
        >
          <div class="relative aspect-[16/9] w-full overflow-hidden" :style="thumbOf(t).bg ? { background: thumbOf(t).bg } : {}">
            <!-- 有封面图优先，其次首页缩略图，最后占位 -->
            <img
              v-if="t.cover_url"
              :src="t.cover_url"
              class="h-full w-full object-cover"
              :alt="t.name"
              @error="(e) => ((e.target as HTMLImageElement).style.display = 'none')"
            />
            <div v-else class="flex h-full flex-col justify-center px-3 text-white">
              <div class="line-clamp-2 text-sm font-semibold">{{ thumbOf(t).title }}</div>
              <div v-for="(l, i) in thumbOf(t).lines" :key="i" class="mt-1 truncate text-[10px] opacity-80">
                {{ l }}
              </div>
            </div>
            <div class="absolute bottom-1 right-2 rounded bg-black/40 px-1 text-[10px] text-white">
              {{ thumbOf(t).count || '?' }} 页
            </div>
            <div class="absolute inset-0 hidden items-center justify-center gap-2 bg-black/45 group-hover:flex">
              <el-button size="small" type="success" @click.stop="goAi(t)">AI 生成</el-button>
              <el-button size="small" @click.stop="previewTemplate(t)">预览</el-button>
              <el-button v-if="t.file_url" size="small" @click.stop="downloadTemplate(t)">下载</el-button>
              <el-button size="small" type="danger" plain @click.stop="removeTemplate(t)">删除</el-button>
            </div>
          </div>
          <div class="flex items-center gap-1 p-2 text-xs">
            <span class="truncate">{{ t.name }}</span>
            <span class="ml-auto text-[10px] text-gray-400">{{ t.category }}</span>
            <span
              class="shrink-0 cursor-pointer rounded border border-red-300 px-1.5 py-px text-[10px] text-red-500 hover:bg-red-50 dark:border-red-800 dark:hover:bg-red-900/30"
              title="删除模板"
              @click.stop="removeTemplate(t)"
            >
              删除
            </span>
          </div>
        </div>
        <div
          v-if="!(tab === 'template' ? myTemplates : publicTemplates).length"
          class="col-span-full py-24 text-center text-sm text-gray-400"
        >
          这里还没有模板{{ tab === 'template' ? '，点右上角「+ 上传模板」' : '' }}
        </div>
      </div>
    </div>

    <!-- 预览 -->
    <el-dialog v-model="previewOpen" :title="`预览 · ${previewName}`" width="880px" draggable append-to-body>
      <div class="grid max-h-[70vh] grid-cols-2 gap-3 overflow-auto md:grid-cols-3">
        <div
          v-for="(s, i) in previewSlides"
          :key="i"
          class="overflow-hidden rounded border bg-white dark:border-gray-700"
        >
          <div class="relative aspect-[16/9] bg-white p-3 dark:bg-gray-900">
            <div class="absolute left-2 top-1 text-[10px] text-gray-400">{{ i + 1 }}</div>
            <div class="mt-3 text-center text-xs font-semibold text-gray-800 dark:text-gray-100">
              {{ slideTitle(s) }}
            </div>
            <div class="mt-2 space-y-1 px-2 text-[10px] text-gray-500">
              <div v-for="(tx, j) in slideTexts(s)" :key="j" class="truncate">· {{ tx }}</div>
            </div>
          </div>
        </div>
        <div v-if="!previewSlides.length" class="col-span-full py-16 text-center text-xs text-gray-400">
          这个文档还没有可预览的页面
        </div>
      </div>
    </el-dialog>

    <!-- 上传模板 -->
    <!-- 生成记录 -->
    <el-drawer v-model="genOpen" title="PPT 生成记录" size="620px" append-to-body>
      <div v-loading="genLoading" class="space-y-2 text-xs">
        <div
          v-for="g in genList"
          :key="g.id"
          class="group flex cursor-pointer items-center gap-3 rounded-xl border p-2 transition hover:border-primary/50 hover:bg-primary/5 dark:border-gray-700"
          @click="previewDoc({ id: g.id })"
        >
          <img
            :src="thumbUrl({ id: g.id })"
            class="h-12 w-20 shrink-0 rounded border border-gray-200 object-cover dark:border-gray-600"
            @error="($event.target as any).style.display = 'none'"
          />
          <div class="min-w-0 flex-1">
            <div class="truncate text-xs font-medium">{{ g.title }}</div>
            <div class="mt-0.5 flex items-center gap-2 text-[10px] text-gray-400">
              <span>{{ g.source }}</span>
              <span v-if="g.pageCount">{{ g.pageCount }} 页</span>
              <span>{{ g.createdAt }}</span>
            </div>
          </div>
          <el-button size="small" link type="primary" @click.stop="downloadGenerated({ ...g, file_url: 1 })">下载</el-button>
        </div>
        <div v-if="!genLoading && !genList.length" class="py-16 text-center text-gray-400">
          还没有生成记录，去「我的模板」点「AI 生成」
        </div>
      </div>
    </el-drawer>

    <el-dialog v-model="uploadOpen" title="上传模板（PPT / Word / PDF）" width="520px" draggable append-to-body>
      <el-form label-width="88px" size="small">
        <el-form-item label="模板文件" required>
          <input type="file" accept=".pptx,.docx,.pdf" class="hidden" id="tpl-file" @change="onPickFile" />
          <el-button size="small" onclick="document.getElementById('tpl-file').click()">
            选择 .pptx
          </el-button>
          <span class="ml-2 text-xs text-gray-500">{{ pickedFile?.name || '未选择' }}</span>
        </el-form-item>
        <el-form-item label="名称">
          <el-input v-model="uploadForm.name" placeholder="默认取文件名" />
        </el-form-item>
        <el-form-item label="分类">
          <el-select v-model="uploadForm.category" style="width: 160px">
            <el-option v-for="c in ['通用', '述职', '周报', '月报', '项目汇报']" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="uploadForm.desc" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="uploadOpen = false">取消</el-button>
        <el-button size="small" type="primary" :loading="uploading" @click="doUpload">上传</el-button>
      </template>
    </el-dialog>
    <!-- AI 按模板生成 -->
    <PptAiDialog v-model="aiOpen" :template-id="aiTpl?.id" :template-name="aiTpl?.name" />

  </div>
</template>
