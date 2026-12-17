<script lang="ts" setup>
/**
 * 项目管理 · 项目信息知识库（个人维护）
 * 铺满宽度、可拖拽排序、可改紧急度/项目状态
 * 项目架构支持自定义字段，可在表格行内或编辑弹窗中修改
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { useAccessStore } from '@vben/stores';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';

type ArchItem = { label: string; value: string };

const accessStore = useAccessStore();
const apiBase = (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

const ARCH_PRESETS = [
  'Node 版本',
  'Vue 版本',
  'Spring Boot',
  '数据库',
  'Redis',
  'Nginx 地址',
  '后端地址',
  '部署目录',
];

function cloneArch(list: any): ArchItem[] {
  if (!Array.isArray(list)) return [];
  return list
    .filter((x) => x && typeof x === 'object')
    .map((x) => ({ label: String(x.label || ''), value: String(x.value || '') }));
}

function cleanArch(list: ArchItem[]): ArchItem[] {
  return (list || [])
    .map((x) => ({ label: (x.label || '').trim(), value: (x.value || '').trim() }))
    .filter((x) => x.label || x.value);
}

function addArchField(list: ArchItem[]) {
  list.push({ label: '', value: '' });
}

function normalizeRow(row: any) {
  let arch = cloneArch(row.architecture);
  // 兼容尚未升级的后端：旧 node / nginx 字段仍能显示出来
  if (!arch.length) {
    if (row.nodeVersion) arch.push({ label: 'Node 版本', value: row.nodeVersion });
    if (row.nginxConf) arch.push({ label: 'Nginx 地址', value: row.nginxConf });
  }
  return { ...row, architecture: arch };
}

const loading = ref(false);
const rows = ref<any[]>([]);
const keyword = ref('');
const saving = ref(false);
const uploading = ref(false);

/* ---------------- 项目架构行内编辑 ---------------- */
const ARCH_PREVIEW = 3;
const archExpanded = ref<Record<number, boolean>>({});
const archEditId = ref<number | null>(null);

function archShown(row: any): ArchItem[] {
  const list: ArchItem[] = row.architecture || [];
  return archExpanded.value[row.projectId] ? list : list.slice(0, ARCH_PREVIEW);
}

function toggleArch(id: number) {
  archExpanded.value[id] = !archExpanded.value[id];
}
const archDraft = ref<ArchItem[]>([]);
const archSaving = ref(false);

function startArchEdit(row: any) {
  archEditId.value = row.projectId;
  archDraft.value = cloneArch(row.architecture);
  if (!archDraft.value.length) addArchField(archDraft.value);
}

function cancelArchEdit() {
  archEditId.value = null;
  archDraft.value = [];
}

async function saveInlineArch(row: any) {
  const items = cleanArch(cloneArch(archDraft.value));
  if (items.some((i) => !i.label)) return ElMessage.warning('请填写项目架构的字段名');
  if (items.some((i) => !i.value)) return ElMessage.warning('请填写项目架构的字段内容');
  archSaving.value = true;
  try {
    await requestClient.post('/project/info', { projectId: row.projectId, architecture: items });
    row.architecture = items;
    archEditId.value = null;
    archDraft.value = [];
    ElMessage.success('项目架构已保存');
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '项目架构保存失败');
  } finally {
    archSaving.value = false;
  }
}

const dialog = ref(false);
const form = reactive<any>({
  projectId: null,
  projectName: '',
  localFile: '',
  onlineUrl: '',
  svnUrl: '',
  remark: '',
  architecture: [] as ArchItem[],
  attachments: [],
  ownerIds: [],
  deptIds: [],
});

function addArchPreset(label: string) {
  if (form.architecture.some((x: ArchItem) => (x.label || '').trim() === label)) {
    ElMessage.info('已经添加过「' + label + '」');
    return;
  }
  form.architecture.push({ label, value: '' });
}

const createDialog = ref(false);

/** 负责人 / 负责部门 多选数据（来自系统管理的用户管理与部门管理） */
const ownerOptions = ref<Array<{ id: number; name: string }>>([]);
const deptOptions = ref<Array<{ id: number; name: string }>>([]);
async function loadPeopleOptions() {
  try {
    const res: any = await requestClient.get('/biz/options');
    ownerOptions.value = res?.ownerOptions || [];
    deptOptions.value = res?.deptOptions || [];
  } catch {
    ownerOptions.value = [];
    deptOptions.value = [];
  }
}

const createForm = reactive<{ projectId: number | null; projectName: string }>({
  projectId: null,
  projectName: '',
});
const candidates = ref<any[]>([]);
const newProjectMode = ref(false);

const previewOpen = ref(false);
const previewTitle = ref('');
const previewUrl = ref('');
const previewText = ref('');
const previewKind = ref<'image' | 'office' | 'pdf' | 'text' | ''>('');

const STATUS = ['进行中', '维护中', '已完成', '已暂停', '未开始', '已废弃'];
const PRIORITY = ['高', '中', '低'];

const filtered = computed(() =>
  rows.value.filter((r) => {
    if (!keyword.value) return true;
    const k = keyword.value.toLowerCase();
    const archText = (r.architecture || [])
      .map((a: ArchItem) => (a.label || '') + ' ' + (a.value || ''))
      .join(' ');
    const haystack = [r.projectName, r.localFile, r.onlineUrl, r.svnUrl, r.remark, archText]
      .filter(Boolean)
      .join(' ')
      .toLowerCase();
    return haystack.includes(k);
  }),
);

const statusType = (s: string) =>
  s === '已完成' ? 'success' : s === '维护中' ? 'warning' : s === '已暂停' ? 'info' : s === '未开始' ? 'info' : 'primary';

async function load() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/project/info');
    rows.value = (res || []).map(normalizeRow);
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败（需要 project.detail.view 权限）');
  } finally {
    loading.value = false;
  }
}

/* ---------------- 内联改状态 / 紧急度 ---------------- */
async function quick(row: any, patch: any) {
  try {
    await requestClient.post('/project/info/quick', { projectId: row.projectId, ...patch });
    Object.assign(row, patch);
    ElMessage.success('已保存');
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
    await load();
  }
}

/* ---------------- 拖拽排序 ---------------- */
const dragIndex = ref(-1);
const overIndex = ref(-1);

/** 按住 ⠿ 拖动整行（指针事件，不依赖 HTML5 DnD） */
function startRowDrag(i: number, ev: MouseEvent) {
  ev.preventDefault();
  dragIndex.value = i;
  overIndex.value = i;
  const rowEls = () => [...document.querySelectorAll<HTMLTableRowElement>('tbody tr[data-row]')];

  const onMove = (e: MouseEvent) => {
    const el = rowEls().find((tr) => {
      const r = tr.getBoundingClientRect();
      return e.clientY >= r.top && e.clientY <= r.bottom;
    });
    if (el) overIndex.value = Number(el.dataset.row);
    document.body.style.cursor = 'grabbing';
  };

  const onUp = async () => {
    document.removeEventListener('mousemove', onMove);
    document.removeEventListener('mouseup', onUp);
    document.body.style.cursor = '';
    const from = dragIndex.value;
    const to = overIndex.value;
    dragIndex.value = -1;
    overIndex.value = -1;
    if (from < 0 || to < 0 || from === to) return;
    const list = [...filtered.value];
    const [moved] = list.splice(from, 1);
    list.splice(to, 0, moved);
    rows.value = list;
    await persistOrder();
  };

  document.addEventListener('mousemove', onMove);
  document.addEventListener('mouseup', onUp);
}

/** 上下移按钮 */
async function move(row: any, dir: -1 | 1) {
  const list = [...filtered.value];
  const i = list.findIndex((x) => x.projectId === row.projectId);
  const j = i + dir;
  if (i < 0 || j < 0 || j >= list.length) return;
  [list[i], list[j]] = [list[j], list[i]];
  rows.value = list;
  await persistOrder();
}

async function persistOrder() {
  const ids = filtered.value.map((r) => r.projectId);
  try {
    await requestClient.post('/project/info/reorder', { projectIds: ids });
    ElMessage.success('排序已保存');
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '排序保存失败');
    await load();
  }
}

/* ---------------- 新增 / 编辑 ---------------- */
/** 行操作分发（编辑/上移/下移/删信息/删项目） */
function onRowCommand(cmd: string, row: any) {
  if (cmd === 'edit') openEdit(row);
  else if (cmd === 'up') move(row, -1);
  else if (cmd === 'down') move(row, 1);
  else if (cmd === 'info') removeInfo(row);
  else if (cmd === 'project') removeProject(row);
}

async function openCreate() {
  createForm.projectId = null;
  createForm.projectName = '';
  newProjectMode.value = false;
  createDialog.value = true;
  try {
    const res: any = await requestClient.get('/project/candidates');
    candidates.value = res || [];
  } catch {
    candidates.value = [];
  }
}

async function confirmCreate() {
  if (newProjectMode.value) {
    if (!createForm.projectName.trim()) return ElMessage.warning('请填写项目名称');
    if (rows.value.some((r) => r.projectName === createForm.projectName.trim())) {
      return ElMessage.warning('这个项目已经有信息了，直接编辑即可');
    }
    try {
      await requestClient.post('/project/info', {
        projectName: createForm.projectName.trim(),
        attachments: [],
      });
      ElMessage.success('已新增');
      createDialog.value = false;
      await load();
    } catch (e: any) {
      ElMessage.error(e?.response?.data?.message || '新增失败');
    }
    return;
  }
  const hit = candidates.value.find((c) => c.id === createForm.projectId);
  if (!hit) return ElMessage.warning('请选择一个项目');
  try {
    await requestClient.post('/project/info', { projectId: hit.id, projectName: hit.name, attachments: [] });
    ElMessage.success('已为「' + hit.name + '」新增信息');
    createDialog.value = false;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '新增失败');
  }
}

function openEdit(row: any) {
  if (archEditId.value !== null) cancelArchEdit();
  Object.assign(form, {
    projectId: row.projectId,
    projectName: row.projectName,
    localFile: row.localFile || '',
    onlineUrl: row.onlineUrl || '',
    svnUrl: row.svnUrl || '',
    remark: row.remark || '',
    architecture: cloneArch(row.architecture),
    attachments: [...(row.attachments || [])],
    ownerIds: Array.isArray(row.ownerIds) ? [...row.ownerIds] : [],
    deptIds: Array.isArray(row.deptIds) ? [...row.deptIds] : [],
  });
  dialog.value = true;
}

async function save() {
  if (!form.projectName || !form.projectName.trim()) {
    return ElMessage.warning('请填写项目名称');
  }
  const arch = cleanArch(cloneArch(form.architecture));
  if (arch.some((i) => !i.label)) return ElMessage.warning('请填写项目架构的字段名');
  if (arch.some((i) => !i.value)) return ElMessage.warning('请填写项目架构的字段内容');
  saving.value = true;
  try {
    await requestClient.post('/project/info', {
      projectId: form.projectId,
      projectName: form.projectName.trim(),
      localFile: form.localFile,
      onlineUrl: form.onlineUrl,
      svnUrl: form.svnUrl,
      remark: form.remark,
      architecture: arch,
      attachments: form.attachments,
      ownerIds: form.ownerIds,
      deptIds: form.deptIds,
    });
    ElMessage.success('已保存');
    dialog.value = false;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function removeInfo(row: any) {
  try {
    await ElMessageBox.confirm(
      '删除「' + row.projectName + '」的项目信息？项目本身仍保留在项目列表里。',
      '删除信息',
      {
        type: 'warning',
        confirmButtonText: '删除信息',
        cancelButtonText: '取消',
      },
    );
  } catch {
    return;
  }
  try {
    await requestClient.delete('/project/info/' + row.projectId, { params: { withProject: 0 } });
    ElMessage.success('已删除信息');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

async function removeProject(row: any) {
  try {
    await ElMessageBox.confirm(
      '删除「' + row.projectName + '」的信息，并删除项目本体？（如果该项目已有工作记录，项目会被保留）',
      '删除项目',
      { type: 'warning', confirmButtonText: '连项目一起删', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  try {
    const res: any = await requestClient.delete('/project/info/' + row.projectId, { params: { withProject: 1 } });
    ElMessage.success(res?.message || '已删除');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

/* ---------------- 附件 ---------------- */
async function onUpload(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = '';
  if (!file) return;
  uploading.value = true;
  try {
    const fd = new FormData();
    fd.append('file', file);
    const resp = await fetch(apiBase + '/project/upload', {
      method: 'POST',
      headers: { Authorization: 'Bearer ' + accessStore.accessToken },
      body: fd,
    });
    const data = await resp.json();
    if (!resp.ok || data.code !== 0) throw new Error(data?.message || '上传失败');
    form.attachments.push(data.data);
    ElMessage.success('已上传');
  } catch (err: any) {
    ElMessage.error(err.message || '上传失败');
  } finally {
    uploading.value = false;
  }
}

function removeAttachment(i: number) {
  form.attachments.splice(i, 1);
}

async function preview(file: any) {
  previewTitle.value = file.name;
  previewUrl.value = file.url;
  previewText.value = '';
  const ext = (file.ext || '').toLowerCase();
  if (['gif', 'jpeg', 'jpg', 'png', 'webp'].includes(ext)) previewKind.value = 'image';
  else if (ext === 'pdf') previewKind.value = 'pdf';
  else if (['md', 'txt'].includes(ext)) {
    previewKind.value = 'text';
    try {
      previewText.value = await (await fetch(file.url)).text();
    } catch {
      previewText.value = '读取失败';
    }
  } else previewKind.value = 'office';
  previewOpen.value = true;
}

onMounted(() => {
  load();
  loadPeopleOptions();
});
</script>

<template>
  <div class="flex h-[calc(100vh-88px)] w-full min-w-0 flex-col gap-2 overflow-hidden p-2">
    <div class="flex min-h-0 min-w-0 flex-1 flex-col gap-2">
      <!-- 工具栏 -->
      <div
        class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3.5 py-2.5 text-sm dark:border-gray-700 dark:bg-gray-900"
      >
        <span class="text-base font-semibold">项目信息知识库</span>
        <span class="text-xs text-gray-400">共 {{ rows.length }} 个项目 · 个人维护 · 拖拽行可排序 · 项目架构可在行内修改</span>
        <el-input
          v-model="keyword"
          placeholder="搜索项目 / 文件 / 地址 / 架构"
          clearable
          size="small"
          style="width: 250px"
        />
        <div class="ml-auto flex gap-2">
          <el-button size="small" @click="load">刷新</el-button>
          <el-button size="small" type="primary" @click="openCreate">+ 新增项目信息</el-button>
        </div>
      </div>

      <!-- 表格：固定表头、内容区滚动，操作列吸附右侧 -->
      <div
        v-loading="loading"
        class="flex min-h-0 w-full min-w-0 flex-1 flex-col overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
      >
        <div class="min-h-0 flex-1 overflow-auto">
          <table class="w-full table-fixed text-sm" style="min-width: 1600px">
            <colgroup>
              <col style="width: 44px" />
              <col style="width: 180px" />
              <col style="width: 150px" />
              <col style="width: 80px" />
              <col style="width: 160px" />
              <col style="width: 420px" />
              <col style="width: 150px" />
              <col style="width: 48px" />
              <col style="width: 90px" />
              <col style="width: 110px" />
              <col style="width: 120px" />
            </colgroup>
            <thead class="bg-gray-50 text-xs text-gray-500 dark:bg-gray-800">
              <tr>
                <th class="sticky top-0 z-20 border-b bg-gray-50 px-1 py-2 text-center font-normal dark:border-gray-700 dark:bg-gray-800">排序</th>
                <th class="sticky top-0 z-20 border-b bg-gray-50 px-2 py-2 text-left font-normal dark:border-gray-700 dark:bg-gray-800">项目名称</th>
                <th class="sticky top-0 z-20 border-b bg-gray-50 px-2 py-2 text-left font-normal dark:border-gray-700 dark:bg-gray-800">本地文件名称</th>
                <th class="sticky top-0 z-20 border-b bg-gray-50 px-2 py-2 text-left font-normal dark:border-gray-700 dark:bg-gray-800">线上地址</th>
                <th class="sticky top-0 z-20 border-b bg-gray-50 px-2 py-2 text-left font-normal dark:border-gray-700 dark:bg-gray-800">svn 地址</th>
                <th class="sticky top-0 z-20 border-b bg-gray-50 px-2 py-2 text-left font-normal dark:border-gray-700 dark:bg-gray-800">项目架构</th>
                <th class="sticky top-0 z-20 border-b bg-gray-50 px-2 py-2 text-left font-normal dark:border-gray-700 dark:bg-gray-800">备注</th>
                <th class="sticky top-0 z-20 border-b bg-gray-50 px-1 py-2 text-center font-normal dark:border-gray-700 dark:bg-gray-800">附件</th>
                <th class="sticky top-0 z-20 border-b bg-gray-50 px-2 py-2 text-left font-normal dark:border-gray-700 dark:bg-gray-800">紧急度</th>
                <th class="sticky top-0 z-20 border-b bg-gray-50 px-2 py-2 text-left font-normal dark:border-gray-700 dark:bg-gray-800">状态</th>
                <th
                  class="sticky right-0 top-0 z-30 border-b bg-gray-50 px-2 py-2 text-right font-normal dark:border-gray-700 dark:bg-gray-800"
                >
                  操作
                </th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(r, i) in filtered"
                :key="r.projectId"
                :data-row="i"
                class="group hover:bg-gray-50 dark:hover:bg-gray-800"
                :class="[overIndex === i ? 'bg-primary/5' : '', dragIndex === i ? 'opacity-50' : '']"
              >
                <td class="border-b px-1 py-1.5 text-center align-top text-xs dark:border-gray-800">
                  <div class="flex flex-col items-center leading-none">
                    <span
                      class="cursor-grab select-none text-gray-300 hover:text-primary"
                      title="按住拖拽排序"
                      @mousedown="startRowDrag(i, $event)"
                    >
                      ⠿
                    </span>
                    <span class="mt-0.5 text-[10px] text-gray-400">{{ i + 1 }}</span>
                  </div>
                </td>
                <td class="border-b px-2 py-1.5 align-top font-medium dark:border-gray-800">
                  <div class="line-clamp-2 break-words" :title="r.projectName">{{ r.projectName }}</div>
                </td>
                <td
                  class="border-b px-2 py-1.5 align-top text-xs text-gray-600 dark:border-gray-800 dark:text-gray-300"
                >
                  <div class="truncate" :title="r.localFile || '-'">{{ r.localFile || '-' }}</div>
                </td>
                <td class="border-b px-2 py-1.5 align-top text-xs dark:border-gray-800">
                  <a
                    v-if="r.onlineUrl"
                    :href="r.onlineUrl"
                    target="_blank"
                    class="text-primary break-all"
                    :title="r.onlineUrl"
                  >
                    打开 ↗
                  </a>
                  <span v-else class="text-gray-400">-</span>
                </td>
                <td
                  class="border-b px-2 py-1.5 align-top text-xs text-gray-500 dark:border-gray-800 dark:text-gray-400"
                >
                  <div class="truncate" :title="r.svnUrl || '-'">{{ r.svnUrl || '-' }}</div>
                </td>
                <td class="border-b px-2 py-1.5 align-top text-xs dark:border-gray-800">
                  <template v-if="archEditId === r.projectId">
                    <div class="space-y-1.5">
                      <div v-for="(item, ai) in archDraft" :key="ai" class="arch-edit-row">
                        <el-input v-model="item.label" size="small" placeholder="字段名" />
                        <el-input
                          v-model="item.value"
                          size="small"
                          type="textarea"
                          :autosize="{ minRows: 1, maxRows: 6 }"
                          placeholder="内容"
                        />
                        <el-button link size="small" type="danger" @click="archDraft.splice(ai, 1)">删</el-button>
                      </div>
                      <div class="flex flex-wrap items-center justify-between gap-1">
                        <el-button link size="small" type="primary" @click="addArchField(archDraft)">
                          + 添加字段
                        </el-button>
                        <div class="flex items-center gap-2">
                          <el-button link size="small" :disabled="archSaving" @click="cancelArchEdit">取消</el-button>
                          <el-button size="small" type="primary" :loading="archSaving" @click="saveInlineArch(r)">
                            保存
                          </el-button>
                        </div>
                      </div>
                    </div>
                  </template>
                  <template v-else>
                    <div v-if="r.architecture?.length" class="min-w-0 space-y-0.5">
                      <div
                        v-for="(a, ai) in archShown(r)"
                        :key="ai"
                        class="flex min-w-0 items-center gap-1"
                        :title="(a.label || '字段') + '：' + (a.value || '-')"
                      >
                        <span class="flex-none max-w-[45%] truncate font-medium text-gray-500 dark:text-gray-400">
                          {{ a.label || '字段' }}：
                        </span>
                        <span
                          class="min-w-0 flex-1 text-gray-700 dark:text-gray-200"
                          :class="archExpanded[r.projectId] ? 'whitespace-pre-wrap break-words' : 'truncate'"
                        >
                          {{ a.value || '-' }}
                        </span>
                      </div>
                      <el-button
                        v-if="r.architecture.length > ARCH_PREVIEW"
                        link
                        size="small"
                        type="primary"
                        @click="toggleArch(r.projectId)"
                      >
                        {{ archExpanded[r.projectId] ? '收起' : '展开全部 (' + r.architecture.length + ')' }}
                      </el-button>
                    </div>
                    <span v-else class="text-gray-400">未填写</span>
                    <div class="mt-1">
                      <el-button link size="small" type="primary" @click="startArchEdit(r)">编辑架构</el-button>
                    </div>
                  </template>
                </td>
                <td
                  class="border-b px-2 py-1.5 align-top text-xs text-gray-500 dark:border-gray-800 dark:text-gray-400"
                >
                  <div class="line-clamp-2 break-words" :title="r.remark || '-'">{{ r.remark || '-' }}</div>
                </td>
                <td class="border-b px-1 py-1.5 text-center align-top text-xs dark:border-gray-800">
                  <span v-if="r.attachments?.length" class="text-primary">{{ r.attachments.length }}</span>
                  <span v-else class="text-gray-300">-</span>
                </td>
                <td class="border-b px-2 py-1.5 align-top dark:border-gray-800" @click.stop>
                  <el-select
                    :model-value="r.priority || '中'"
                    size="small"
                    style="width: 76px"
                    @change="(v: string) => quick(r, { priority: v })"
                  >
                    <el-option v-for="p in PRIORITY" :key="p" :label="p" :value="p">
                      <span :class="p === '高' ? 'text-rose-600' : p === '中' ? 'text-amber-600' : 'text-gray-500'">
                        {{ p }}
                      </span>
                    </el-option>
                  </el-select>
                </td>
                <td class="border-b px-2 py-1.5 align-top dark:border-gray-800">
                  <el-select
                    :model-value="r.status || '进行中'"
                    size="small"
                    style="width: 100%"
                    @change="(v: string) => quick(r, { status: v })"
                  >
                    <el-option v-for="s in STATUS" :key="s" :label="s" :value="s" />
                  </el-select>
                </td>
                <td
                  class="sticky right-0 z-10 whitespace-nowrap border-b bg-white px-2 py-1 text-right align-middle group-hover:bg-gray-50 dark:border-gray-800 dark:bg-gray-900 dark:group-hover:bg-gray-800"
                >
                  <div class="action-bar flex items-center justify-end gap-2">
                    <el-button
                      link
                      size="small"
                      type="primary"
                      class="!h-5 !p-0 !text-xs !leading-5"
                      @click="openEdit(r)"
                    >
                      编辑
                    </el-button>
                    <el-dropdown
                      size="small"
                      trigger="click"
                      class="flex items-center"
                      @command="(c: string) => onRowCommand(c, r)"
                    >
                      <el-button link size="small" type="danger" class="!h-5 !p-0 !text-xs !leading-5">
                        删除 ▾
                      </el-button>
                      <template #dropdown>
                        <el-dropdown-menu>
                          <el-dropdown-item command="up">上移</el-dropdown-item>
                          <el-dropdown-item command="down">下移</el-dropdown-item>
                          <el-dropdown-item command="info" divided>只删信息（保留项目）</el-dropdown-item>
                          <el-dropdown-item command="project">删信息 + 项目</el-dropdown-item>
                        </el-dropdown-menu>
                      </template>
                    </el-dropdown>
                  </div>
                </td>
              </tr>
              <tr v-if="!filtered.length">
                <td colspan="11" class="py-16 text-center text-xs text-gray-400">没有数据</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- 新增 -->
    <el-dialog v-model="createDialog" title="新增项目信息" width="480px" draggable append-to-body>
      <div class="mb-2 flex gap-3 text-xs">
        <el-radio-group v-model="newProjectMode" size="small">
          <el-radio-button :value="false">选已有项目</el-radio-button>
          <el-radio-button :value="true">新建项目</el-radio-button>
        </el-radio-group>
      </div>
      <template v-if="!newProjectMode">
        <el-select
          v-model="createForm.projectId"
          filterable
          clearable
          placeholder="选择还没建信息的项目"
          style="width: 100%"
          size="small"
        >
          <el-option v-for="c in candidates" :key="c.id" :label="c.name" :value="c.id" />
        </el-select>
        <div class="mt-2 text-xs text-gray-400">共 {{ candidates.length }} 个项目还没有信息</div>
      </template>
      <template v-else>
        <el-input v-model="createForm.projectName" placeholder="项目名称" size="small" />
        <div class="mt-2 text-xs text-gray-400">会同时在「项目列表」里创建一个同名项目</div>
      </template>
      <template #footer>
        <el-button size="small" @click="createDialog = false">取消</el-button>
        <el-button size="small" type="primary" @click="confirmCreate">确定新增</el-button>
      </template>
    </el-dialog>

    <!-- 编辑 -->
    <el-dialog v-model="dialog" :title="form.projectName || '项目信息'" width="760px" draggable append-to-body>
      <el-form label-width="130px" size="small">
        <el-form-item label="项目名称" required>
          <el-input v-model="form.projectName" maxlength="150" placeholder="项目名称" />
          <div class="mt-1 text-xs text-gray-400">
            改名会同步更新工作记录、台账、缺陷、问题中的项目名称
          </div>
        </el-form-item>
        <el-form-item label="负责人">
          <el-select
            v-model="form.ownerIds"
            multiple
            filterable
            collapse-tags
            collapse-tags-tooltip
            placeholder="可选择多个负责人"
            style="width: 100%"
          >
            <el-option v-for="u in ownerOptions" :key="u.id" :label="u.name" :value="u.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="负责部门">
          <el-select
            v-model="form.deptIds"
            multiple
            filterable
            collapse-tags
            collapse-tags-tooltip
            placeholder="可选择多个部门"
            style="width: 100%"
          >
            <el-option v-for="d in deptOptions" :key="d.id" :label="d.name" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="本地文件名称">
          <el-input v-model="form.localFile" placeholder="如：self-controlled" />
        </el-form-item>
        <el-form-item label="线上地址">
          <el-input v-model="form.onlineUrl" placeholder="https://..." />
        </el-form-item>
        <el-form-item label="svn 地址">
          <el-input v-model="form.svnUrl" />
        </el-form-item>
        <el-form-item label="项目架构">
          <div class="w-full space-y-2">
            <div v-for="(item, ai) in form.architecture" :key="ai" class="arch-edit-row arch-form-row">
              <el-input v-model="item.label" size="small" placeholder="字段名" />
              <el-input
                v-model="item.value"
                size="small"
                type="textarea"
                :autosize="{ minRows: 1, maxRows: 6 }"
                placeholder="内容，如：Node 20 / Vue 3 / Spring Boot 3 / PostgreSQL 16"
              />
              <el-button link size="small" type="danger" @click="form.architecture.splice(ai, 1)">删</el-button>
            </div>
            <div
              v-if="!form.architecture.length"
              class="rounded border border-dashed px-2 py-1.5 text-xs text-gray-400 dark:border-gray-700"
            >
              暂无项目架构信息，点击下方「添加字段」或常用字段开始填写
            </div>
            <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
              <el-button size="small" @click="addArchField(form.architecture)">+ 添加字段</el-button>
              <span class="text-xs text-gray-400">常用：</span>
              <el-button v-for="p in ARCH_PRESETS" :key="p" link type="primary" size="small" @click="addArchPreset(p)">
                {{ p }}
              </el-button>
            </div>
            <div class="text-xs text-gray-400">
              可以自由填写前端/后端技术栈、数据库、Nginx 地址、部署目录等，所有字段都会展示在表格的项目架构列中
            </div>
          </div>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="附件">
          <div class="w-full">
            <div
              v-for="(f, i) in form.attachments"
              :key="f.url"
              class="mb-1 flex items-center gap-2 rounded border px-2 py-1 text-xs dark:border-gray-700"
            >
              <span class="truncate">{{ f.name }}</span>
              <span class="text-gray-400">{{ Math.round((f.size || 0) / 1024) }}KB</span>
              <el-button link size="small" type="primary" @click="preview(f)">预览</el-button>
              <el-button link size="small" type="danger" @click="removeAttachment(i)">删</el-button>
            </div>
            <label
              class="inline-flex cursor-pointer items-center rounded border border-dashed px-2 py-1 text-xs text-gray-400 hover:border-primary"
            >
              <input type="file" class="hidden" @change="onUpload" />
              + 上传附件（≤30MB）
            </label>
            <span v-if="uploading" class="ml-2 text-xs text-gray-400">上传中…</span>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dialog = false">取消</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <!-- 预览 -->
    <el-dialog v-model="previewOpen" :title="previewTitle" width="820px" draggable append-to-body>
      <img v-if="previewKind === 'image'" :src="previewUrl" class="max-h-[70vh] w-full object-contain" />
      <iframe v-else-if="previewKind === 'pdf'" :src="previewUrl" class="h-[70vh] w-full" />
      <pre
        v-else-if="previewKind === 'text'"
        class="max-h-[70vh] overflow-auto whitespace-pre-wrap rounded bg-gray-50 p-3 text-xs dark:bg-gray-800"
      >{{ previewText }}</pre>
      <div v-else class="py-10 text-center text-sm text-gray-500">
        Office 文件无法浏览器内预览，<a :href="previewUrl" target="_blank" class="text-primary">点击下载</a>
      </div>
    </el-dialog>
  </div>
</template>

<style scoped>
.arch-edit-row {
  display: grid;
  grid-template-columns: 110px minmax(0, 1fr) 28px;
  gap: 6px;
  align-items: start;
}
.arch-edit-row.arch-form-row {
  grid-template-columns: 160px minmax(0, 1fr) 28px;
}
</style>