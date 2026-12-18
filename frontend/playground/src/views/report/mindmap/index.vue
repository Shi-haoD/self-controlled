<script lang="ts" setup>
/**
 * 汇报中心 · 思维导图
 * mind-elixir 引擎：滚轮缩放、拖拽平移、增删节点，支持多张导图的新增/保存/删除
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';

import MindElixir from 'mind-elixir';
import 'mind-elixir/style.css';
import { cn } from 'mind-elixir/i18n';
import { ElMessage, ElMessageBox } from 'element-plus';

import { usePreferences } from '@vben/preferences';

import { requestClient } from '#/api/request';

const list = ref<any[]>([]);
const loading = ref(false);
const currentId = ref<number | null>(null);
const dirty = ref(false);
const saving = ref(false);
const host = ref<HTMLElement>();
let mind: any = null;
let mindResizeObserver: ResizeObserver | null = null;
let mindFitFrame = 0;

const current = computed(() => list.value.find((x) => x.id === currentId.value) || null);
const { isDark } = usePreferences();

watch(isDark, (dark) => {
  mind?.changeTheme(dark ? MindElixir.DARK_THEME : MindElixir.THEME);
});

const aiVisible = ref(false);
const aiLoading = ref(false);
const aiForm = ref({ topic: '', kind: 'project', year: new Date().getFullYear() });

async function load() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/biz/mindmaps', {
      params: { page: 1, pageSize: 200 },
    });
    list.value = (res?.items || []).sort(
      (a: any, b: any) => String(b.update_time || '').localeCompare(String(a.update_time || '')),
    );
    if (!currentId.value && list.value.length) {
      await open(list.value[0]!.id);
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

function defaultData(topic = '中心主题') {
  return {
    nodeData: {
      id: 'root',
      topic,
      root: true,
      children: [
        { id: 'a', topic: '节点 1', children: [{ id: 'a1', topic: '子节点' }] },
        { id: 'b', topic: '节点 2' },
      ],
    },
  };
}

/** 把 src 节点挂到 target 节点下（改数据后重渲染，稳） */
/** 只接管滚轮缩放（引擎默认滚轮是平移）；其余交互全交给 mind-elixir 官方实现 */
function bindWheelZoom() {
  const container = (mind as any)?.container as HTMLElement | undefined;
  if (!container || (container as any).__scWheel) return;
  (container as any).__scWheel = true;

  container.addEventListener(
    'wheel',
    (ev: WheelEvent) => {
      if (ev.shiftKey) return; // Shift+滚轮留给引擎做横向平移
      ev.preventDefault();
      ev.stopPropagation();
      const inst: any = mind;
      if (!inst) return;
      const factor = ev.deltaY > 0 ? 0.9 : 1.1;
      const min = inst.scaleMin ?? 0.2;
      const max = inst.scaleMax ?? 3;
      const next = Math.min(max, Math.max(min, (inst.scaleVal || 1) * factor));
      if (Math.abs(next - (inst.scaleVal || 1)) < 0.0001) return;
      inst.scale(next, { x: ev.clientX, y: ev.clientY });
    },
    { capture: true, passive: false },
  );
}

async function mountMind(data: any) {
  await nextTick();
  stopObservingMind();
  if (mind) {
    try {
      mind.destroy();
    } catch {
      /* ignore */
    }
    mind = null;
  }
  if (!host.value) return;
  host.value.innerHTML = '';
  mind = new MindElixir({
    el: host.value,
    direction: MindElixir.SIDE,
    editable: true,
    // 官方默认：右键菜单（中文）
    contextMenu: { locale: cn },
    toolBar: false,
    keypress: true,
    // 左键拖拽平移画布 / 右键框选
    mouseSelectionButton: 2,
    scaleSensitivity: 40,
    scaleMin: 0.2,
    scaleMax: 3,
    // 使用引擎自带暗色主题，让画布/节点/面板随偏好切换
    theme: isDark.value ? MindElixir.DARK_THEME : MindElixir.THEME,
    // 注意：不要传 overflowHidden，否则引擎不会安装鼠标/右键/展开收起这一整套逻辑
  });
  (window as any).__mm = mind;
  await mind.init(data);
  fit();
  mind.bus.addListener('operation', () => {
    dirty.value = true;
  });
  bindWheelZoom();
  observeMindSize();
}

async function open(id: number) {
  if (dirty.value && currentId.value && currentId.value !== id) {
    const go = await ElMessageBox.confirm('当前导图有未保存的改动，切换会丢失，继续吗？', '提示', {
      type: 'warning',
    }).catch(() => null);
    if (!go) return;
  }
  currentId.value = id;
  const row = list.value.find((x) => x.id === id);
  let data = null;
  try {
    data = row?.data ? JSON.parse(row.data) : null;
  } catch {
    data = null;
  }
  await mountMind(data || defaultData(row?.name || '中心主题'));
  dirty.value = false;
}

async function createNew() {
  try {
    const { value } = await ElMessageBox.prompt('导图名称', '新建思维导图', {
      inputValue: `新导图 ${new Date().toLocaleDateString()}`,
    });
    if (!value) return;
    const res: any = await requestClient.post('/biz/mindmaps', {
      name: value,
      kind: 'custom',
      data: JSON.stringify(defaultData(value)),
    });
    ElMessage.success('已创建');
    await load();
    const id = res?.data?.id;
    if (id) await open(id);
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error(e?.response?.data?.message || '创建失败');
  }
}

async function save() {
  if (!currentId.value || !mind) return;
  saving.value = true;
  try {
    const data = mind.getData();
    await requestClient.put(`/biz/mindmaps/${currentId.value}`, {
      data: JSON.stringify(data),
    });
    dirty.value = false;
    ElMessage.success('已保存');
    const row = list.value.find((x) => x.id === currentId.value);
    if (row) row.data = JSON.stringify(data);
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function remove(id: number) {
  try {
    await ElMessageBox.confirm('确定删除这张导图吗？', '删除确认', { type: 'warning' });
  } catch {
    return;
  }
  await requestClient.delete(`/biz/mindmaps/${id}`);
  ElMessage.success('已删除');
  if (currentId.value === id) {
    currentId.value = null;
    stopObservingMind();
    if (mind) {
      mind.destroy();
      mind = null;
    }
  }
  await load();
}

function rename() {
  if (!currentId.value) return;
  ElMessageBox.prompt('新名称', '重命名', {
    inputValue: current.value?.name || '',
  })
    .then(async ({ value }) => {
      if (!value) return;
      await requestClient.put(`/biz/mindmaps/${currentId.value}`, { name: value });
      ElMessage.success('已重命名');
      await load();
    })
    .catch(() => {});
}

function center() {
  mind?.toCenter();
}

function zoomIn() {
  mind?.scale(mind.scaleVal * 1.2);
}

function zoomOut() {
  mind?.scale(mind.scaleVal / 1.2);
}

function fit() {
  // 初始化后的首屏和容器缩放都按可用空间适配，避免窄屏把整张导图裁掉。
  if (!host.value?.clientWidth || !host.value.clientHeight) return;
  mind?.scaleFit();
}

function stopObservingMind() {
  mindResizeObserver?.disconnect();
  mindResizeObserver = null;
  if (mindFitFrame) {
    cancelAnimationFrame(mindFitFrame);
    mindFitFrame = 0;
  }
}

function observeMindSize() {
  stopObservingMind();
  if (typeof ResizeObserver === 'undefined' || !host.value) return;
  mindResizeObserver = new ResizeObserver(() => {
    if (mindFitFrame) cancelAnimationFrame(mindFitFrame);
    mindFitFrame = requestAnimationFrame(() => {
      mindFitFrame = 0;
      fit();
    });
  });
  mindResizeObserver.observe(host.value);
}

function addChild() {
  mind?.addChild();
}

function removeNode() {
  const nodes = mind?.currentNodes || [];
  if (!nodes.length) return ElMessage.info('先选中一个节点');
  mind.removeNodes(nodes);
}

/** AI 生成一张导图 */
async function aiGenerate() {
  aiLoading.value = true;
  try {
    const res: any = await requestClient.post(
      '/mindmap/ai',
      { topic: aiForm.value.topic, kind: aiForm.value.kind, year: aiForm.value.year },
      { timeout: 180_000 },
    );
    const data = res?.data || {};
    const name = aiForm.value.topic || `${aiForm.value.year} 年度工作总结`;
    const created: any = await requestClient.post('/biz/mindmaps', {
      name,
      kind: 'ai',
      data: JSON.stringify(data.data || defaultData(name)),
      description: data.byAI ? 'AI 生成' : '按工作数据生成',
    });
    ElMessage.success(data.byAI ? 'AI 已生成导图' : 'AI 不可用，已按真实数据生成');
    aiVisible.value = false;
    await load();
    const id = created?.data?.id;
    if (id) await open(id);
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '生成失败');
  } finally {
    aiLoading.value = false;
  }
}

function exportPng() {
  try {
    const url = mind?.exportPng?.();
    if (!url) return ElMessage.info('当前引擎不支持导出，可用截图代替');
    const a = document.createElement('a');
    a.href = url;
    a.download = `${current.value?.name || 'mindmap'}.png`;
    a.click();
  } catch {
    ElMessage.info('导出失败');
  }
}

watch(currentId, () => {
  dirty.value = false;
});

onMounted(load);

onBeforeUnmount(() => {
  stopObservingMind();
  try {
    mind?.destroy();
  } catch {
    /* ignore */
  }
});
</script>

<template>
  <div class="flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <!-- 顶栏 -->
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-sm font-medium">思维导图</span>
      <span class="text-xs text-gray-400">{{ list.length }} 张</span>
      <span v-if="dirty" class="rounded bg-amber-100 px-1.5 py-0.5 text-[11px] text-amber-700">
        未保存
      </span>
      <div class="ml-auto flex flex-wrap gap-2">
        <el-button size="small" @click="createNew">+ 新建</el-button>
        <el-button size="small" @click="aiVisible = true">AI 生成</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
      </div>
    </div>

    <div class="flex min-h-0 w-full flex-1 gap-2">
      <!-- 列表 -->
      <div
        v-loading="loading"
        class="w-56 shrink-0 overflow-auto rounded-lg border bg-white p-1 dark:border-gray-700 dark:bg-gray-900"
      >
        <div
          v-for="m in list"
          :key="m.id"
          class="group mb-1 flex cursor-pointer items-center gap-1 rounded px-2 py-2 text-xs hover:bg-gray-100 dark:hover:bg-gray-800"
          :class="currentId === m.id ? 'bg-blue-50 font-medium text-primary dark:bg-gray-800' : ''"
          @click="open(m.id)"
        >
          <span class="truncate">{{ m.name }}</span>
          <span class="ml-auto hidden gap-1 group-hover:flex">
            <span class="text-gray-400" @click.stop="rename">改</span>
            <span class="text-red-500" @click.stop="remove(m.id)">删</span>
          </span>
        </div>
        <div v-if="!list.length" class="py-10 text-center text-xs text-gray-400">
          还没有导图，点「+ 新建」或「AI 生成」
        </div>
      </div>

      <!-- 画布 -->
      <div class="flex min-w-0 flex-1 flex-col overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
        <div class="flex flex-wrap items-center gap-1 border-b px-2 py-1.5 dark:border-gray-800">
          <el-button size="small" text @click="addChild">+ 子节点</el-button>
          <el-button size="small" text @click="removeNode">删除节点</el-button>
          <span class="mx-1 h-4 w-px bg-gray-200 dark:bg-gray-700"></span>
          <el-button size="small" text @click="zoomOut">缩小</el-button>
          <el-button size="small" text @click="zoomIn">放大</el-button>
          <el-button size="small" text @click="fit">适应</el-button>
          <el-button size="small" text @click="center">居中</el-button>
          <el-button size="small" text @click="exportPng">导出 PNG</el-button>
          <span class="ml-auto text-[11px] text-gray-400">
            滚轮缩放 · 左键拖空白处平移 · 单击选中 · 双击改名 · 右键菜单 · Alt+拖拽挪节点
          </span>
        </div>
        <div ref="host" class="min-h-0 flex-1"></div>
      </div>
    </div>

    <!-- AI 生成 -->
    <el-dialog v-model="aiVisible" title="AI 生成思维导图" width="480px" draggable append-to-body>
      <el-form label-width="80px" size="small">
        <el-form-item label="主题">
          <el-input v-model="aiForm.topic" placeholder="如：2026 年度工作总结" />
        </el-form-item>
        <el-form-item label="数据">
          <el-radio-group v-model="aiForm.kind">
            <el-radio-button value="project">按项目</el-radio-button>
            <el-radio-button value="year">按月份</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="年份">
          <el-input-number v-model="aiForm.year" :min="2020" :max="2035" />
        </el-form-item>
      </el-form>
      <div class="rounded bg-gray-50 px-3 py-2 text-xs text-gray-500 dark:bg-gray-800">
        会把你真实的工时/项目数据作为上下文交给 AI，生成后自动保存成一张新导图。
      </div>
      <template #footer>
        <el-button size="small" @click="aiVisible = false">取消</el-button>
        <el-button size="small" type="primary" :loading="aiLoading" @click="aiGenerate">
          生成
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* 引擎给 .me-epd 写 pointer-events: all（HTML 不认），这里补成 auto 才能点 */
:deep(.me-epd) {
  pointer-events: auto !important;
  cursor: pointer;
}
:deep(.me-epd:hover) {
  opacity: 1;
}

/* 容器由 CSS 收住溢出（不改 overflowHidden，否则引擎不装交互） */
:deep(.map-container) {
  overflow: hidden;
}
:deep(.mind-elixir),
:deep(.map-container),
:deep(.map-canvas) {
  width: 100%;
  height: 100%;
}
</style>
