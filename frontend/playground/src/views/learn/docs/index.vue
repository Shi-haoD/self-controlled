<script lang="ts" setup>
/**
 * 学习中心 —— Markdown 文档库
 * 编辑器：md-editor-v3（https://github.com/imzbf/md-editor-v3）
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { ElMessage, ElMessageBox } from 'element-plus';
import { MdCatalog, MdEditor, MdPreview } from 'md-editor-v3';
import 'md-editor-v3/lib/style.css';

import { usePreferences } from '@vben/preferences';

import { bizApi } from '#/api/biz';
import { aiLearningApi, type AiLearningRevision, type AiLearningSource } from '#/api/ai/r9';
import LearningAiDialog from '#/components/learning/LearningAiDialog.vue';

interface Doc {
  id: number;
  category: string;
  title: string;
  doc_url?: string;
  level?: string;
  tags?: string;
  summary?: string;
  content?: string;
  is_pinned?: boolean;
  sort_order?: number;
  update_time?: string;
}

const categories = [
  { key: 'all', label: '全部', icon: '📚' },
  { key: '前端', label: '前端', icon: '🎨' },
  { key: '后端', label: '后端', icon: '⚙️' },
  { key: '数据库', label: '数据库', icon: '🗄️' },
  { key: 'Python', label: 'Python', icon: '🐍' },
  { key: 'Java', label: 'Java', icon: '☕' },
  { key: '运维', label: '服务器运维', icon: '🛠️' },
  { key: '移动端', label: '移动端', icon: '📱' },
  { key: 'Coze', label: 'Coze', icon: '🧩' },
  { key: '大数据', label: '大数据', icon: '📊' },
  { key: 'AI', label: 'AI', icon: '🤖' },
  { key: 'Octop', label: 'Octop', icon: '🐙' },
  { key: 'DeerFlow', label: 'DeerFlow', icon: '🦌' },
  { key: '项目', label: '项目', icon: '🏗️' },
];

// 两个源码课程：各 9 篇（旧导读 sort_order=10 作第 1 章 + 8 章正文 20..90）。
// 旧分类「AI 开源项目学习」不再作为导航入口；历史文档仍可被读取/编辑。
const COURSE_CATEGORIES = ['Octop', 'DeerFlow'] as const;

function isCourseCategory(category?: string | null): boolean {
  return !!category && (COURSE_CATEGORIES as readonly string[]).includes(category);
}

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

function sortOrderOf(d: Doc): number {
  const n = Number(d.sort_order);
  return d.sort_order == null || Number.isNaN(n) ? 100 : n;
}

const docs = ref<Doc[]>([]);
const active = ref('all');
const keyword = ref('');
const loading = ref(false);
const current = ref<Doc | null>(null);
const editing = ref(false);
const saving = ref(false);
const editorId = 'learn-md-editor';
const previewId = 'learn-md-preview';
const showCatalog = ref(false);
const previewTheme = ref<'cyanosis' | 'github' | 'vuepress'>('github');
const codeTheme = ref<'atom' | 'github' | 'vs2015'>('github');
const { isDark } = usePreferences();
const form = ref<any>({});
const route = useRoute();
const router = useRouter();
const scrollId = 'learn-md-scroll';
const contentScrollRef = ref<HTMLElement | null>(null);
const metaMap = ref<Record<string, AiLearningRevision>>({});
const metaLoaded = ref(false);
const historyOpen = ref(false);
const historyLoading = ref(false);
const historyItems = ref<AiLearningRevision[]>([]);
const historyError = ref('');
const rollingVersion = ref<number | null>(null);
const aiOpen = ref(false);
const aiTargetId = ref<number | string | undefined>(undefined);
const aiTitle = ref('');
const aiDraft = ref<Record<string, any> | undefined>(undefined);
const aiInstruction = ref('');

function sourceLabel(value?: string): string {
  if (value === 'ai') return 'AI 生成';
  if (value === 'seed') return '精选资料';
  if (value === 'rollback') return '版本回滚';
  if (value === 'manual') return '人工编辑';
  return '原始文档';
}

function timeText(value?: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false });
}

function safeSourceUrl(value?: string): string {
  return value && /^https?:\/\//i.test(value) ? value : '';
}

const currentMeta = computed(() => {
  if (!current.value) return null;
  return metaMap.value[String(current.value.id)] || null;
});

const currentSources = computed<AiLearningSource[]>(() => currentMeta.value?.sources || []);

const refreshedLabel = computed(() => {
  if (!current.value) return '未记录';
  return timeText(currentMeta.value?.createdAt || current.value.update_time);
});

// 编辑表单：新分类 + 当前值（历史旧分类/自定义分类仍可见、可输入），不因为下拉写死而丢值。
const editCategories = computed(() => {
  const keys = categories.filter((c) => c.key !== 'all').map((c) => c.key);
  const value = form.value?.category;
  return value && !keys.includes(value) ? [...keys, value] : keys;
});

const editLevels = computed(() => {
  const base = ['入门', '进阶', '高级'];
  const value = form.value?.level;
  return value && !base.includes(value) ? [...base, value] : base;
});

/** 两门课程各自按 sort_order 升序的全部文档（不受搜索关键词影响，用于章节编号/导航）。 */
const courseDocs = computed<Record<string, Doc[]>>(() => {
  const map: Record<string, Doc[]> = {};
  for (const key of COURSE_CATEGORIES) {
    map[key] = docs.value
      .filter((d) => d.category === key)
      .sort((a, b) => sortOrderOf(a) - sortOrderOf(b) || a.id - b.id);
  }
  return map;
});

interface ChapterInfo {
  index: number;
  total: number;
  label: string;
}

const chapterInfoById = computed(() => {
  const map = new Map<number, ChapterInfo>();
  for (const key of COURSE_CATEGORIES) {
    const list = courseDocs.value[key] || [];
    list.forEach((d, index) => {
      map.set(d.id, {
        index,
        total: list.length,
        label: `第 ${pad2(index + 1)} 章 / 共 ${pad2(list.length)} 章`,
      });
    });
  }
  return map;
});

function chapterLabel(d: Doc): string {
  return chapterInfoById.value.get(d.id)?.label ?? '';
}

const chapterPosition = computed(() => {
  const doc = current.value;
  if (!doc || !isCourseCategory(doc.category)) return null;
  const list = courseDocs.value[doc.category] || [];
  const index = list.findIndex((d) => d.id === doc.id);
  if (index < 0) return null;
  return {
    course: doc.category,
    index,
    total: list.length,
    label: `第 ${pad2(index + 1)} 章 / 共 ${pad2(list.length)} 章`,
    percent: Math.round(((index + 1) / list.length) * 100),
    siblings: list,
    prev: list[index - 1] ?? null,
    next: list[index + 1] ?? null,
  };
});

const filtered = computed(() => {
  const list = docs.value.filter((d) => {
    if (active.value !== 'all' && d.category !== active.value) return false;
    if (!keyword.value) return true;
    const k = keyword.value.toLowerCase();
    return (
      (d.title || '').toLowerCase().includes(k) ||
      (d.tags || '').toLowerCase().includes(k) ||
      (d.summary || '').toLowerCase().includes(k)
    );
  });
  // 课程分类从旧导读到 8 章正文严格按 sort_order 升序（API 默认倒序返回）。
  if (isCourseCategory(active.value)) {
    return [...list].sort((a, b) => sortOrderOf(a) - sortOrderOf(b) || a.id - b.id);
  }
  return list;
});

const counts = computed(() => {
  const map: Record<string, number> = { all: docs.value.length };
  for (const d of docs.value) map[d.category] = (map[d.category] || 0) + 1;
  return map;
});

const readingTime = computed(() => {
  const chars = (current.value?.content || '').replace(/\s/g, '').length;
  return Math.max(1, Math.round(chars / 350));
});

let selectionInitialized = false;

function defaultDocForActive(): Doc | null {
  if (isCourseCategory(active.value)) {
    return courseDocs.value[active.value]?.[0] ?? null;
  }
  return docs.value[0] ?? null;
}

function findDocByQuery(raw: string): Doc | undefined {
  const value = raw.trim();
  if (!value) return undefined;
  return docs.value.find(
    (d) =>
      String(d.id) === value ||
      (!!d.doc_url && (d.doc_url === value || d.doc_url === `sc-course://${value}`)),
  );
}

/** 首屏读取 ?category=Octop / ?doc=<id|doc_url|course/chapter>，尽量直达目标文档。 */
function applyQuerySelection() {
  const qCategory = typeof route.query.category === 'string' ? route.query.category : '';
  const qDoc = typeof route.query.doc === 'string' ? route.query.doc : '';
  if (qCategory && categories.some((c) => c.key === qCategory)) active.value = qCategory;
  const target = qDoc ? findDocByQuery(qDoc) : undefined;
  if (target) {
    current.value = target;
    if (categories.some((c) => c.key === target.category)) active.value = target.category;
    else if (active.value !== 'all') active.value = 'all';
    return;
  }
  if (qCategory) current.value = filtered.value[0] ?? null;
}

async function load() {
  loading.value = true;
  try {
    const res = await bizApi.list('biz', 'learns', { page: 1, pageSize: 500 });
    docs.value = (res.items || []).sort(
      (a: Doc, b: Doc) => Number(b.is_pinned || 0) - Number(a.is_pinned || 0),
    );
    if (!selectionInitialized) {
      selectionInitialized = true;
      applyQuerySelection();
    }
    if (current.value) {
      const fresh = docs.value.find((d) => d.id === current.value!.id);
      current.value = fresh ?? defaultDocForActive();
    } else {
      current.value = defaultDocForActive();
    }
    await loadMeta();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

async function loadMeta() {
  try {
    const res = await aiLearningApi.getDocsMeta();
    const map: Record<string, AiLearningRevision> = {};
    for (const item of res.items || []) {
      if (item.docId !== undefined) map[String(item.docId)] = item;
    }
    metaMap.value = map;
  } catch {
    // 旧会话或离线时仍可阅读文档；不要把来源未知显示成已经验证。
  } finally {
    metaLoaded.value = true;
  }
}

async function loadHistory() {
  if (!current.value) return;
  historyLoading.value = true;
  historyError.value = '';
  try {
    const res = await aiLearningApi.getRevisions('doc', current.value.id);
    historyItems.value = res.items || [];
  } catch (e: any) {
    historyItems.value = [];
    historyError.value = e?.response?.data?.message || e?.message || '加载版本记录失败';
  } finally {
    historyLoading.value = false;
  }
}

async function openHistory() {
  if (!current.value) return;
  historyOpen.value = true;
  await loadHistory();
}

async function rollbackHistory(item: AiLearningRevision) {
  if (!current.value) return;
  try {
    await ElMessageBox.confirm(
      `将《${current.value.title}》回滚到版本 v${item.version}？这会生成一个新的版本，已有历史不会被删除。`,
      '回滚内容版本',
      { type: 'warning' },
    );
  } catch {
    return;
  }
  rollingVersion.value = item.version;
  try {
    await aiLearningApi.rollbackRevision('doc', current.value.id, item.version);
    ElMessage.success('已回滚并生成新的内容版本');
    historyOpen.value = false;
    await load();
    await scrollContentToTop();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '回滚失败');
  } finally {
    rollingVersion.value = null;
  }
}

function openAiUpdate() {
  if (!current.value) return;
  aiTargetId.value = current.value.id;
  aiTitle.value = current.value.title;
  aiDraft.value = undefined;
  aiInstruction.value = '';
  aiOpen.value = true;
}

function openAiFill() {
  aiTargetId.value = form.value.id;
  aiTitle.value = form.value.title || '新建学习文档';
  aiDraft.value = { ...form.value };
  aiInstruction.value = '';
  aiOpen.value = true;
}

async function onAiDone(result: any) {
  editing.value = false;
  const docId = Number(result?.docId || form.value?.id || current.value?.id || 0);
  await load();
  const fresh = docs.value.find((item) => item.id === docId);
  if (fresh) {
    current.value = fresh;
    syncQuery();
    await scrollContentToTop();
  }
}

async function scrollContentToTop() {
  await nextTick();
  if (contentScrollRef.value) contentScrollRef.value.scrollTop = 0;
}

async function open(d: Doc) {
  if (!d) return;
  current.value = d;
  editing.value = false;
  await scrollContentToTop();
  syncQuery();
}

function selectCategory(key: string) {
  active.value = key;
  const list = isCourseCategory(key) ? courseDocs.value[key] || [] : [];
  const keepCurrent =
    !!current.value && current.value.category === key && list.some((d) => d.id === current.value!.id);
  if (isCourseCategory(key) && !keepCurrent) {
    // 进入课程（或从别的课程/分类切过来）自动停在第一章（sort_order 最小，即旧导读）。
    const first = list[0];
    if (first) {
      void open(first);
      return;
    }
    current.value = null;
    editing.value = false;
  } else if (!current.value) {
    const first = filtered.value[0];
    if (first) {
      void open(first);
      return;
    }
  }
  syncQuery();
}

function openPrev() {
  const target = chapterPosition.value?.prev;
  if (target) void open(target);
}

function openNext() {
  const target = chapterPosition.value?.next;
  if (target) void open(target);
}

function syncQuery() {
  const query: Record<string, string> = {};
  if (active.value !== 'all') query.category = active.value;
  if (current.value) query.doc = String(current.value.id);
  const sameCategory = (route.query.category ?? '') === (query.category ?? '');
  const sameDoc = (route.query.doc ?? '') === (query.doc ?? '');
  if (sameCategory && sameDoc) return;
  void router.replace({ path: route.path, query }).catch(() => {});
}

watch(
  () => current.value?.id,
  async () => {
    await scrollContentToTop();
  },
)

// fullPathKey=false 后，query 变化会复用本页实例而不是整页重建。
// 仍要响应地址栏/标签链接的变化，避免页面状态与 URL 脱节。
watch(
  () => [route.query.category, route.query.doc],
  () => {
    if (!selectionInitialized || loading.value) return;
    // 这里的 query 常由本页 syncQuery() 写入：与当前状态一致时不要再次反推选择，
    // 否则在「全部」里打开文档会被切回文档所属分类，点分类也会被文档分类覆盖。
    const expectedCategory = active.value === 'all' ? '' : active.value;
    const expectedDoc = current.value ? String(current.value.id) : '';
    const routeCategory = typeof route.query.category === 'string' ? route.query.category : '';
    const routeDoc = typeof route.query.doc === 'string' ? route.query.doc : '';
    if (routeCategory === expectedCategory && routeDoc === expectedDoc) return;
    if (!route.query.category && !route.query.doc) {
      active.value = 'all';
      editing.value = false;
      current.value = defaultDocForActive();
      return;
    }
    applyQuerySelection();
  },
);

function addDoc() {
  form.value = {
    category: active.value === 'all' ? '前端' : active.value,
    title: '',
    level: '入门',
    doc_url: '',
    tags: '',
    summary: '',
    content: `# 新文档\n\n开始写…\n`,
  };
  editing.value = true;
  current.value = null;
}

function editDoc() {
  if (!current.value) return;
  form.value = { ...current.value };
  editing.value = true;
}

async function saveDoc() {
  if (!form.value.title) return ElMessage.warning('请填写标题');
  saving.value = true;
  try {
    if (form.value.id) {
      await bizApi.update('biz', 'learns', form.value.id, form.value);
    } else {
      await bizApi.create('biz', 'learns', form.value);
    }
    ElMessage.success('已保存');
    editing.value = false;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function removeDoc() {
  if (!current.value) return;
  try {
    await ElMessageBox.confirm(`确定删除《${current.value.title}》吗？`, '删除确认', {
      type: 'warning',
    });
  } catch {
    return;
  }
  try {
    await bizApi.remove('biz', 'learns', current.value.id);
    ElMessage.success('已删除');
    current.value = null;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

watch(editing, async (v) => {
  if (v) {
    await nextTick();
    setTimeout(() => {
      watchToolbar();
      // 兜底：按钮可能晚于观察器渲染
      const timer = setInterval(() => {
        decorateToolbar();
        const n = document.querySelectorAll('.md-editor-toolbar-item[tabindex]').length;
        if (n > 0) clearInterval(timer);
      }, 300);
      setTimeout(() => {}, 0);
      setTimeout(() => clearInterval(timer), 6000);
    }, 400);
  }
});

onBeforeUnmount(() => toolbarObserver?.disconnect());

function onUploadImg(files: File[], callback: (urls: string[]) => void) {
  // 本地预览（未接图床），返回 blob url
  callback(files.map((f) => URL.createObjectURL(f)));
}

/* 给工具栏按钮补中文提示、aria-label，并让其可键盘聚焦 */
const TOOL_LABEL: Record<string, string> = {
  bold: '加粗', underline: '下划线', italic: '斜体', 'strike-through': '删除线',
  title: '标题', sub: '下标', sup: '上标', quote: '引用',
  'unordered-list': '无序列表', 'ordered-list': '有序列表', task: '任务列表',
  code: '行内代码', 'code-row': '代码块', link: '链接', image: '图片',
  table: '表格', mermaid: '流程图', katex: '公式', revoke: '撤销', next: '重做',
  save: '保存', preview: '预览', catalog: '目录', fullscreen: '全屏',
};

function decorateToolbar() {
  document.querySelectorAll('.md-editor-toolbar-item').forEach((el) => {
    const key = (el as HTMLElement).getAttribute('data-toolbar') || '';
    const zh = TOOL_LABEL[key];
    const raw = el.getAttribute('title') || '';
    const tip = zh || raw;
    if (tip) {
      el.setAttribute('title', tip);
      el.setAttribute('aria-label', tip);
      el.setAttribute('data-tip', tip);
      el.setAttribute('tabindex', '0');
      el.setAttribute('role', 'button');
    }
  });
}

let toolbarObserver: MutationObserver | null = null;

function watchToolbar() {
  decorateToolbar();
  toolbarObserver?.disconnect();
  toolbarObserver = new MutationObserver(() => decorateToolbar());
  const bar = document.querySelector('.md-editor-toolbar');
  if (bar) toolbarObserver.observe(bar, { childList: true, subtree: true });
}

onMounted(async () => {
  await load();
  setTimeout(watchToolbar, 600);
});
</script>

<template>
  <div
    class="flex w-full min-w-0 flex-col gap-2 overflow-hidden p-2"
    style="height: calc(100dvh - 96px)"
  >
    <!-- 顶栏 -->
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-sm font-medium">学习中心</span>
      <span class="text-xs text-gray-400">共 {{ docs.length }} 篇 · Markdown</span>
      <el-input
        v-model="keyword"
        placeholder="搜索标题 / 标签"
        clearable
        size="small"
        style="width: 190px"
        class="ml-2"
      />
      <div class="ml-auto flex items-center gap-2">
        <el-select v-model="previewTheme" size="small" style="width: 110px" placeholder="预览主题">
          <el-option label="GitHub" value="github" />
          <el-option label="Cyanosis" value="cyanosis" />
          <el-option label="VuePress" value="vuepress" />
        </el-select>
        <RouterLink to="/learn/overview">
          <el-button size="small">项目概览</el-button>
        </RouterLink>
        <RouterLink to="/learn/ai">
          <el-button size="small">AI 学习</el-button>
        </RouterLink>
        <RouterLink to="/learn/models">
          <el-button size="small">AI 模型对比</el-button>
        </RouterLink>
        <el-button size="small" type="primary" @click="addDoc">+ 写文档</el-button>
      </div>
    </div>

    <div class="learn-layout flex min-h-0 w-full flex-1 gap-2">
      <!-- 分类 -->
      <div class="learn-category w-32 shrink-0 overflow-y-auto rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
        <button
          v-for="c in categories"
          :key="c.key"
          class="mb-1 flex w-full items-center gap-2 rounded-md px-2 py-2 text-left text-sm hover:bg-gray-100 dark:hover:bg-gray-800"
          :class="active === c.key ? 'bg-blue-50 font-medium text-primary dark:bg-gray-800' : ''"
          :aria-pressed="active === c.key"
          @click="selectCategory(c.key)"
        >
          <span>{{ c.icon }}</span>
          <span class="flex-1">{{ c.label }}</span>
          <span class="text-xs text-gray-400">{{ counts[c.key] || 0 }}</span>
        </button>
      </div>

      <!-- 列表 -->
      <div
        v-loading="loading"
        class="learn-list w-60 shrink-0 overflow-y-auto rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
      >
        <div
          v-for="d in filtered"
          :key="d.id"
          class="cursor-pointer border-b px-3 py-2.5 hover:bg-gray-50 dark:border-gray-800 dark:hover:bg-gray-800"
          :class="current?.id === d.id ? 'border-l-2 border-l-primary bg-blue-50/60 dark:bg-gray-800' : ''"
          @click="open(d)"
        >
          <div class="flex items-start gap-1 text-sm font-medium leading-5">
            <span v-if="d.is_pinned" class="shrink-0 text-xs text-orange-500">📌</span>
            <span class="line-clamp-2">{{ d.title }}</span>
          </div>
          <div class="mt-1 flex flex-wrap items-center gap-1 text-[11px] text-gray-400">
            <span class="rounded bg-gray-100 px-1 dark:bg-gray-700">{{ d.category }}</span>
            <span
              v-if="chapterLabel(d)"
              class="rounded bg-blue-50 px-1 text-primary dark:bg-gray-700 dark:text-blue-300"
            >
              {{ chapterLabel(d) }}
            </span>
            <span v-if="d.level">{{ d.level }}</span>
          </div>
        </div>
        <div v-if="!filtered.length" class="py-16 text-center text-xs text-gray-400">
          {{ isCourseCategory(active) ? '该课程暂无章节' : '暂无文档' }}
        </div>
      </div>

      <!-- 内容区 -->
      <div class="learn-content flex min-w-0 flex-1 flex-col overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
        <!-- 阅读 -->
        <template v-if="!editing && current">
          <div class="learn-reading-head border-b px-5 py-3 dark:border-gray-800">
            <div class="flex items-start justify-between gap-2">
              <div class="min-w-0">
                <div
                  v-if="chapterPosition"
                  class="mb-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-gray-500 dark:text-gray-400"
                >
                  <span
                    class="rounded bg-blue-50 px-1.5 py-0.5 font-medium text-primary dark:bg-gray-800 dark:text-blue-300"
                  >
                    {{ chapterPosition.course }} 课程
                  </span>
                  <span>{{ chapterPosition.label }}</span>
                  <span
                    class="inline-flex h-1.5 w-20 overflow-hidden rounded-full bg-gray-100 dark:bg-gray-800"
                    aria-hidden="true"
                  >
                    <span
                      class="h-full rounded-full bg-primary"
                      :style="{ width: `${chapterPosition.percent}%` }"
                    />
                  </span>
                  <span class="text-[11px]">{{ chapterPosition.percent }}%</span>
                </div>
                <h1 class="truncate text-lg font-semibold" :title="current.title">
                  {{ current.title }}
                </h1>
                <div class="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-gray-400">
                  <el-tag size="small">{{ current.category }}</el-tag>
                  <el-tag v-if="current.level" size="small" type="info">{{ current.level }}</el-tag>
                  <span v-if="current.tags">· {{ current.tags }}</span>
                  <span>· 约 {{ readingTime }} 分钟读完</span>
                </div>
                <div class="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-gray-500 dark:text-gray-400">
                  <template v-if="currentMeta">
                    <span>内容版本 v{{ currentMeta.version }}</span>
                    <span>· {{ sourceLabel(currentMeta.generatedBy) }}</span>
                    <span>· 更新 {{ refreshedLabel }}</span>
                    <span v-if="currentMeta.providerName">· {{ currentMeta.providerName }} / {{ currentMeta.model }}</span>
                    <span v-if="currentMeta.changeSummary">· {{ currentMeta.changeSummary }}</span>
                  </template>
                  <template v-else>
                    <span>最后更新 {{ refreshedLabel }}</span>
                    <span>· {{ metaLoaded ? '旧文档，暂无来源版本记录' : '正在读取来源记录…' }}</span>
                  </template>
                </div>
              </div>
              <div class="ml-1 flex shrink-0 flex-wrap items-center justify-end gap-2">
                <el-button size="small" type="primary" plain @click="openAiUpdate">AI 更新内容</el-button>
                <el-button size="small" @click="openHistory">版本与来源</el-button>
                <el-button size="small" @click="showCatalog = !showCatalog">
                  {{ showCatalog ? '隐藏目录' : '目录' }}
                </el-button>
                <el-button size="small" @click="editDoc">编辑</el-button>
                <el-button size="small" type="danger" plain @click="removeDoc">删除</el-button>
              </div>
            </div>

            <div
              v-if="chapterPosition"
              class="mt-2 flex flex-wrap items-center justify-between gap-2 border-t pt-2 dark:border-gray-800"
            >
              <div class="flex min-w-0 flex-wrap items-center gap-1">
                <span class="mr-1 text-xs text-gray-400">快速章节</span>
                <button
                  v-for="(ch, i) in chapterPosition.siblings"
                  :key="ch.id"
                  type="button"
                  class="rounded border px-1.5 py-0.5 text-[11px] leading-4 transition-colors"
                  :class="
                    ch.id === current.id
                      ? 'border-primary bg-blue-50 font-medium text-primary dark:bg-gray-800 dark:text-blue-300'
                      : 'border-gray-200 text-gray-500 hover:border-primary hover:text-primary dark:border-gray-700 dark:text-gray-400'
                  "
                  :title="`第 ${pad2(i + 1)} 章：${ch.title}`"
                  :aria-label="`第 ${pad2(i + 1)} 章：${ch.title}`"
                  :aria-current="ch.id === current.id ? 'page' : undefined"
                  @click="open(ch)"
                >
                  {{ pad2(i + 1) }}
                </button>
              </div>
              <div class="flex shrink-0 items-center gap-2">
                <el-button
                  size="small"
                  :disabled="!chapterPosition.prev"
                  :title="chapterPosition.prev?.title"
                  @click="openPrev"
                >
                  ← 上一篇
                </el-button>
                <el-button
                  size="small"
                  :disabled="!chapterPosition.next"
                  :title="chapterPosition.next?.title"
                  @click="openNext"
                >
                  下一篇 →
                </el-button>
              </div>
            </div>
          </div>
          <div class="flex min-h-0 flex-1 overflow-hidden">
            <div
              :id="scrollId"
              ref="contentScrollRef"
              class="relative min-w-0 flex-1 overflow-auto px-6 py-4"
            >
              <div
                v-if="current.summary"
                class="mb-4 rounded-md border-l-2 border-primary bg-blue-50/60 px-3 py-2 text-sm text-gray-600 dark:bg-gray-800 dark:text-gray-300"
              >
                {{ current.summary }}
              </div>
              <details v-if="currentMeta" class="source-record mb-4 rounded-md border px-3 py-2 text-xs dark:border-gray-700">
                <summary class="cursor-pointer select-none text-gray-600 dark:text-gray-300">
                  来源与更新记录 · v{{ currentMeta.version }} · {{ sourceLabel(currentMeta.generatedBy) }} · {{ refreshedLabel }}
                </summary>
                <div class="mt-2 flex flex-col gap-1 text-gray-500 dark:text-gray-400">
                  <div>版本说明：{{ currentMeta.changeSummary || '未填写变更说明' }}。</div>
                  <div v-if="currentMeta.providerName">生成模型：{{ currentMeta.providerName }} / {{ currentMeta.model || '—' }}。</div>
                  <template v-if="currentSources.length">
                    <div>本次引用的来源（访问日期 {{ currentSources[0]?.accessedAt || '未记录' }}）：</div>
                    <ul class="ml-4 list-disc space-y-1 text-gray-600 dark:text-gray-300">
                      <li v-for="source in currentSources" :key="source.url" class="break-words">
                        <a v-if="safeSourceUrl(source.url)" :href="source.url" target="_blank" rel="noopener noreferrer" class="text-primary underline">{{ source.title }}</a>
                        <span v-else>{{ source.title }}</span>
                        <span v-if="source.publisher"> · {{ source.publisher }}</span>
                      </li>
                    </ul>
                  </template>
                  <div v-else>本次没有可引用的外部来源。内容基于通用知识或原有资料，最新版本与事实请以官方文档为准。</div>
                </div>
              </details>
              <MdPreview
                :id="previewId"
                :model-value="current.content || ''"
                :theme="isDark ? 'dark' : 'light'"
                :preview-theme="previewTheme"
                :code-theme="codeTheme"
                :show-code-row-number="true"
              />
              <div
                v-if="chapterPosition"
                class="mt-6 flex flex-wrap items-center justify-between gap-2 border-t pt-4 text-xs text-gray-500 dark:border-gray-800 dark:text-gray-400"
              >
                <span>{{ chapterPosition.course }} · {{ chapterPosition.label }}</span>
                <div class="flex items-center gap-2">
                  <el-button
                    size="small"
                    :disabled="!chapterPosition.prev"
                    @click="openPrev"
                  >
                    ← 上一篇
                  </el-button>
                  <el-button
                    size="small"
                    :disabled="!chapterPosition.next"
                    @click="openNext"
                  >
                    下一篇 →
                  </el-button>
                </div>
              </div>
            </div>
            <div
              v-if="showCatalog"
              class="w-48 shrink-0 overflow-auto border-l px-2 py-3 dark:border-gray-800"
            >
              <MdCatalog
                :key="current.id"
                :editor-id="previewId"
                :scroll-element="`#${scrollId}`"
                :theme="isDark ? 'dark' : 'light'"
                :preview-theme="previewTheme"
              />
            </div>
          </div>
        </template>

        <!-- 编辑 -->
        <template v-else-if="editing">
          <div class="flex items-center justify-between border-b px-4 py-2 dark:border-gray-800">
            <div class="flex items-center gap-2 text-sm">
              <span class="font-medium">{{ form.id ? '编辑文档' : '新建文档' }}</span>
              <span v-if="saving" class="text-xs text-gray-400">保存中…</span>
            </div>
            <div class="flex gap-2">
              <el-button size="small" type="primary" plain @click="openAiFill">✨ AI 填写整篇文档</el-button>
              <el-button size="small" @click="editing = false">取消</el-button>
              <el-button size="small" type="primary" :loading="saving" @click="saveDoc">
                保存
              </el-button>
            </div>
          </div>

          <div class="grid grid-cols-1 gap-x-3 gap-y-2 px-4 py-2 md:grid-cols-4">
            <div>
              <label class="mb-0.5 block text-xs text-gray-500">标题</label>
              <el-input v-model="form.title" size="small" placeholder="文档标题" />
            </div>
            <div>
              <label class="mb-0.5 block text-xs text-gray-500">分类</label>
              <el-select
                v-model="form.category"
                size="small"
                placeholder="选择分类"
                style="width: 100%"
                filterable
                allow-create
                default-first-option
              >
                <el-option v-for="c in editCategories" :key="c" :label="c" :value="c" />
              </el-select>
            </div>
            <div>
              <label class="mb-0.5 block text-xs text-gray-500">难度</label>
              <el-select
                v-model="form.level"
                size="small"
                placeholder="选择难度"
                style="width: 100%"
                filterable
                allow-create
                default-first-option
              >
                <el-option v-for="l in editLevels" :key="l" :label="l" :value="l" />
              </el-select>
            </div>
            <div>
              <label class="mb-0.5 block text-xs text-gray-500">标签</label>
              <el-input v-model="form.tags" size="small" placeholder="逗号分隔，如 rag,检索" />
            </div>
            <div class="md:col-span-2">
              <label class="mb-0.5 block text-xs text-gray-500">摘要</label>
              <el-input v-model="form.summary" size="small" placeholder="可选，一两句话说明这篇讲什么" />
            </div>
          </div>

          <div class="min-h-0 flex-1 px-2 pb-2">
            <MdEditor
              :id="editorId"
              v-model="form.content"
              :theme="isDark ? 'dark' : 'light'"
              :preview-theme="previewTheme"
              :code-theme="codeTheme"
              :show-code-row-number="true"
              :toolbars="[
                'bold','underline','italic','strikeThrough','-',
                'title','sub','sup','quote','unorderedList','orderedList','task','-',
                'code','codeRow','link','image','table','mermaid','katex','-',
                'revoke','next','save','-',
                'preview','catalog','fullscreen',
              ]"
              language="zh-CN"
              style="height: 100%"
              @on-upload-img="onUploadImg"
            />
          </div>
        </template>

        <div
          v-else
          class="flex h-full flex-col items-center justify-center gap-2 px-6 text-center text-sm text-gray-400"
        >
          <template v-if="isCourseCategory(active)">
            <span class="font-medium text-gray-500 dark:text-gray-300">
              {{ active }} 课程暂无章节
            </span>
            <span class="text-xs text-gray-400">
              课程内容尚未发布，可点击右上角「写文档」补充 {{ active }} 章节。
            </span>
          </template>
          <span v-else>左侧选择一篇文档，或点右上角「写文档」</span>
        </div>
      </div>
    </div>
    <LearningAiDialog
      v-model="aiOpen"
      target-type="doc"
      :target-id="aiTargetId"
      :title="aiTitle"
      :draft="aiDraft"
      :instruction="aiInstruction"
      @done="onAiDone"
    />
    <el-drawer v-model="historyOpen" title="内容版本与来源" size="min(560px, 100vw)" append-to-body>
      <div v-if="current" class="flex flex-col gap-3 text-sm">
        <div class="text-xs text-gray-500">《{{ current.title }}》 · 每次 AI 生成、回滚都会保存为新版本，不覆盖旧历史。</div>
        <div v-if="historyLoading" class="py-8 text-center text-xs text-gray-400">正在读取版本记录…</div>
        <div v-else-if="historyError" class="flex flex-col items-start gap-2 rounded border border-red-200 bg-red-50 p-3 text-xs text-red-700">
          <span>{{ historyError }}</span><el-button size="small" @click="loadHistory">重试</el-button>
        </div>
        <div v-else-if="!historyItems.length" class="py-8 text-center text-xs text-gray-400">这篇旧文档还没有来源版本记录，可通过“AI 更新内容”生成第一条。</div>
        <div v-for="item in historyItems" :key="item.id" class="flex flex-col gap-1.5 rounded-lg border p-3 dark:border-gray-700">
          <div class="flex flex-wrap items-center gap-2">
            <b>v{{ item.version }}</b>
            <span v-if="item.version === historyItems[0]?.version" class="rounded bg-blue-50 px-1.5 py-0.5 text-[11px] text-primary">当前内容</span>
            <span class="rounded bg-gray-100 px-1.5 py-0.5 text-[11px] dark:bg-gray-800">{{ sourceLabel(item.generatedBy) }}</span>
            <span class="ml-auto text-[11px] text-gray-400">{{ timeText(item.createdAt) }}</span>
          </div>
          <div class="text-xs text-gray-600 dark:text-gray-300">{{ item.changeSummary || item.title }}</div>
          <div v-if="item.providerName" class="text-[11px] text-gray-400">{{ item.providerName }} / {{ item.model }} · {{ item.contentLength }} 字符</div>
          <div v-if="item.sources?.length" class="text-xs text-gray-500 dark:text-gray-400">
            来源：<template v-for="(source, index) in item.sources" :key="source.url"><span v-if="index">；</span><a v-if="safeSourceUrl(source.url)" :href="source.url" target="_blank" rel="noopener noreferrer" class="text-primary underline">{{ source.title }}</a><span v-else>{{ source.title }}</span><span v-if="source.accessedAt">（{{ source.accessedAt }}）</span></template>
          </div>
          <div v-else class="text-[11px] text-gray-400">此版本无名录来源</div>
          <div class="mt-1 flex justify-end">
            <el-button v-if="item.version !== historyItems[0]?.version" size="small" :loading="rollingVersion === item.version" @click="rollbackHistory(item)">回滚到此版本</el-button>
          </div>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
:deep([data-tip]:hover)::after {
  content: attr(data-tip);
  position: absolute;
  bottom: calc(100% + 4px);
  left: 50%;
  transform: translateX(-50%);
  white-space: nowrap;
  background: #1f2937;
  color: #fff;
  font-size: 12px;
  padding: 2px 6px;
  border-radius: 4px;
  z-index: 20;
}
:deep(.md-editor-toolbar-item:focus-visible) {
  outline: 2px solid var(--el-color-primary, #409eff);
  outline-offset: 2px;
  border-radius: 4px;
}

:deep(.md-editor) {
  height: 100%;
  border: none;
}
:deep(.md-editor-preview-wrapper) {
  padding: 8px 14px;
}

/* 720px 左右时避免三栏挤占正文：分类/列表变可横滚的顶部条带，正文占满宽度。 */
@media (max-width: 900px) {
  .learn-layout {
    flex-direction: column;
    overflow-y: auto;
  }
  .learn-layout > .learn-category,
  .learn-layout > .learn-list {
    display: flex;
    flex: 0 0 auto;
    width: 100%;
    overflow-x: auto;
    overflow-y: hidden;
    white-space: nowrap;
  }
  .learn-category > button {
    flex: 0 0 auto;
    width: auto;
    margin-bottom: 0;
    padding: 0.35rem 0.6rem;
  }
  .learn-list > div {
    flex: 0 0 auto;
    width: 220px;
    border-right: 1px solid var(--el-border-color-lighter);
    border-bottom: 0;
  }
  .learn-content {
    flex: 1 0 520px;
    min-height: 520px;
  }
  .learn-reading-head {
    padding-left: 0.75rem;
    padding-right: 0.75rem;
  }
}
</style>
