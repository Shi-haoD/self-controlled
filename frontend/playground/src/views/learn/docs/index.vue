<script lang="ts" setup>
/**
 * 学习中心 —— Markdown 文档库
 * 编辑器：md-editor-v3（https://github.com/imzbf/md-editor-v3）
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';
import { MdCatalog, MdEditor, MdPreview } from 'md-editor-v3';
import 'md-editor-v3/lib/style.css';

import { usePreferences } from '@vben/preferences';

import { bizApi } from '#/api/biz';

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
  update_time?: string;
}

const categories = [
  { key: 'all', label: '全部', icon: '📚' },
  { key: '前端', label: '前端', icon: '🎨' },
  { key: '后端', label: '后端', icon: '⚙️' },
  { key: '大数据', label: '大数据', icon: '📊' },
  { key: 'AI', label: 'AI', icon: '🤖' },
  { key: 'AI 开源项目学习', label: 'AI 开源项目学习', icon: '🧠' },
  { key: '项目', label: '项目', icon: '🏗️' },
];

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

const filtered = computed(() =>
  docs.value.filter((d) => {
    if (active.value !== 'all' && d.category !== active.value) return false;
    if (!keyword.value) return true;
    const k = keyword.value.toLowerCase();
    return (
      (d.title || '').toLowerCase().includes(k) ||
      (d.tags || '').toLowerCase().includes(k) ||
      (d.summary || '').toLowerCase().includes(k)
    );
  }),
);

const counts = computed(() => {
  const map: Record<string, number> = { all: docs.value.length };
  for (const d of docs.value) map[d.category] = (map[d.category] || 0) + 1;
  return map;
});

const readingTime = computed(() => {
  const chars = (current.value?.content || '').replace(/\s/g, '').length;
  return Math.max(1, Math.round(chars / 350));
});

async function load() {
  loading.value = true;
  try {
    const res = await bizApi.list('biz', 'learns', { page: 1, pageSize: 500 });
    docs.value = (res.items || []).sort(
      (a: Doc, b: Doc) => Number(b.is_pinned || 0) - Number(a.is_pinned || 0),
    );
    if (!current.value && docs.value.length) current.value = docs.value[0]!;
    else if (current.value) {
      const fresh = docs.value.find((d) => d.id === current.value!.id);
      if (fresh) current.value = fresh;
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

function open(d: Doc) {
  current.value = d;
  editing.value = false;
}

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
          @click="active = c.key"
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
            <span>{{ d.level }}</span>
          </div>
        </div>
        <div v-if="!filtered.length" class="py-16 text-center text-xs text-gray-400">
          暂无文档
        </div>
      </div>

      <!-- 内容区 -->
      <div class="learn-content flex min-w-0 flex-1 flex-col overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
        <!-- 阅读 -->
        <template v-if="!editing && current">
          <div class="flex items-start justify-between border-b px-5 py-3 dark:border-gray-800">
            <div class="min-w-0">
              <h1 class="truncate text-lg font-semibold">{{ current.title }}</h1>
              <div class="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-gray-400">
                <el-tag size="small">{{ current.category }}</el-tag>
                <el-tag size="small" type="info">{{ current.level }}</el-tag>
                <span v-if="current.tags">· {{ current.tags }}</span>
                <span>· 约 {{ readingTime }} 分钟读完</span>
              </div>
            </div>
            <div class="ml-3 flex shrink-0 gap-2">
              <el-button size="small" @click="showCatalog = !showCatalog">
                {{ showCatalog ? '隐藏目录' : '目录' }}
              </el-button>
              <el-button size="small" @click="editDoc">编辑</el-button>
              <el-button size="small" type="danger" plain @click="removeDoc">删除</el-button>
            </div>
          </div>
          <div class="flex min-h-0 flex-1 overflow-hidden">
            <div class="min-w-0 flex-1 overflow-auto px-6 py-4">
              <div
                v-if="current.summary"
                class="mb-4 rounded-md border-l-2 border-primary bg-blue-50/60 px-3 py-2 text-sm text-gray-600 dark:bg-gray-800 dark:text-gray-300"
              >
                {{ current.summary }}
              </div>
              <MdPreview
                :id="previewId"
                :model-value="current.content || ''"
                :theme="isDark ? 'dark' : 'light'"
                :preview-theme="previewTheme"
                :code-theme="codeTheme"
                :show-code-row-number="true"
              />
            </div>
            <div
              v-if="showCatalog"
              class="w-48 shrink-0 overflow-auto border-l px-2 py-3 dark:border-gray-800"
            >
              <MdCatalog
                :editor-id="previewId"
                :scroll-element="`#${previewId}`"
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
              <el-select v-model="form.category" size="small" placeholder="选择分类" style="width: 100%">
                <el-option v-for="c in ['前端', '后端', '大数据', 'AI', 'AI 开源项目学习', '项目']" :key="c" :label="c" :value="c" />
              </el-select>
            </div>
            <div>
              <label class="mb-0.5 block text-xs text-gray-500">难度</label>
              <el-select v-model="form.level" size="small" placeholder="选择难度" style="width: 100%">
                <el-option v-for="l in ['入门', '进阶', '高级']" :key="l" :label="l" :value="l" />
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

        <div v-else class="flex h-full items-center justify-center text-sm text-gray-400">
          左侧选择一篇文档，或点右上角「写文档」
        </div>
      </div>
    </div>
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
}
</style>
