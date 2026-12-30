<script lang="ts" setup>
/**
 * 项目管理 · 项目信息知识库（个人维护）
 * 铺满宽度、可拖拽排序、可改紧急度/项目状态
 * 项目架构支持自定义字段，可在表格行内或编辑弹窗中修改
 */
import { computed, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';

import { useAccessStore } from '@vben/stores';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';

type ArchItem = { label: string; value: string };

const accessStore = useAccessStore();
const router = useRouter();
const apiBase = (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

function goIntake(): void {
  void router.push('/project/intake');
}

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
const uploadPercent = ref(0);

const dialog = ref(false);
const editSnapshot = ref('');
function editStateString() {
  return JSON.stringify({ projectId: form.projectId, projectName: form.projectName, localFile: form.localFile, onlineUrl: form.onlineUrl, svnUrl: form.svnUrl, remark: form.remark, architecture: form.architecture, attachments: form.attachments, ownerIds: form.ownerIds, deptIds: form.deptIds });
}
const editDirty = computed(() => dialog.value && editStateString() !== editSnapshot.value);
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

function safeHttpUrl(value: any): string {
  const raw = String(value || '').trim();
  if (!raw) return '';
  try {
    const u = new URL(raw);
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : '';
  } catch {
    return '';
  }
}
function hasUsableEntry(row: any): boolean {
  return Boolean(safeHttpUrl(row.onlineUrl) || String(row.localFile || '').trim());
}
function isIncompleteRow(row: any): boolean {
  return !(row.architecture?.length) || !String(row.remark || '').trim();
}
const filterMode = ref('all');
const stats = computed(() => {
  const list = rows.value;
  return {
    total: list.length,
    online: list.filter((r) => Boolean(safeHttpUrl(r.onlineUrl))).length,
    entries: list.filter(hasUsableEntry).length,
    docs: list.filter((r) => (r.attachments?.length || 0) > 0).length,
    missingArch: list.filter((r) => !(r.architecture?.length)).length,
    missingRemark: list.filter((r) => !String(r.remark || '').trim()).length,
    incomplete: list.filter(isIncompleteRow).length,
  };
});
const detailOpen = ref(false);
const detailRow = ref<any>(null);
function openDetail(row: any) {
  detailRow.value = row;
  detailOpen.value = true;
}
function openEditFromDetail(row: any) {
  detailOpen.value = false;
  openEdit(row);
}
async function copyValue(value: any, label = '内容') {
  const text = String(value || '').trim();
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success(label + '已复制');
  } catch {
    const el = document.createElement('textarea');
    el.value = text;
    document.body.appendChild(el);
    el.select();
    document.execCommand('copy');
    el.remove();
    ElMessage.success(label + '已复制');
  }
}
const filtered = computed(() => {
  const k = keyword.value.trim().toLowerCase();
  return rows.value.filter((r) => {
    if (filterMode.value === 'entry' && !hasUsableEntry(r)) return false;
    if (filterMode.value === 'docs' && !(r.attachments?.length)) return false;
    if (filterMode.value === 'incomplete' && !isIncompleteRow(r)) return false;
    if (!k) return true;
    const archText = (r.architecture || [])
      .map((a: ArchItem) => (a.label || '') + ' ' + (a.value || ''))
      .join(' ');
    const haystack = [r.projectName, r.localFile, r.onlineUrl, r.svnUrl, r.remark, archText]
      .filter(Boolean)
      .join(' ')
      .toLowerCase();
    return haystack.includes(k);
  });
});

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
  const rowEls = () => [...document.querySelectorAll<HTMLElement>('[data-project-row]')];

  const onMove = (e: MouseEvent) => {
    const el = rowEls().find((tr) => {
      const r = tr.getBoundingClientRect();
      return e.clientY >= r.top && e.clientY <= r.bottom;
    });
    if (el) overIndex.value = Number(el.dataset.projectRow);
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
  editSnapshot.value = editStateString();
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
    if (detailRow.value) detailRow.value = rows.value.find((r) => r.projectId === detailRow.value?.projectId) || detailRow.value;
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function cancelEdit() {
  if (editDirty.value) {
    try {
      await ElMessageBox.confirm('当前修改尚未保存，确定放弃并关闭？', '关闭编辑', {
        type: 'warning', confirmButtonText: '放弃修改', cancelButtonText: '继续编辑',
      });
    } catch { return; }
  }
  dialog.value = false;
}
function handleEditBeforeClose(done: () => void) {
  if (!editDirty.value) return done();
  ElMessageBox.confirm('当前修改尚未保存，确定放弃并关闭？', '关闭编辑', {
    type: 'warning', confirmButtonText: '放弃修改', cancelButtonText: '继续编辑',
  }).then(() => done()).catch(() => {});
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
  uploadPercent.value = 0;
  try {
    await new Promise<void>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', apiBase + '/project/upload');
      xhr.setRequestHeader('Authorization', 'Bearer ' + accessStore.accessToken);
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable) uploadPercent.value = Math.round((ev.loaded / ev.total) * 100);
      };
      xhr.onload = () => {
        try {
          const data = JSON.parse(xhr.responseText || '{}');
          if (xhr.status >= 200 && xhr.status < 300 && data.code === 0) {
            form.attachments.push(data.data);
            ElMessage.success('已上传');
            resolve();
          } else {
            reject(new Error(data?.message || '上传失败'));
          }
        } catch (err: any) {
          reject(err);
        }
      };
      xhr.onerror = () => reject(new Error('网络错误，上传失败'));
      const fd = new FormData();
      fd.append('file', file);
      xhr.send(fd);
    });
  } catch (err: any) {
    ElMessage.error(err?.message || '上传失败');
  } finally {
    uploading.value = false;
  }
}

async function removeAttachment(i: number | string) {
  const idx = Number(i);
  const item = form.attachments[idx];
  try {
    await ElMessageBox.confirm('移除附件「' + (item?.name || '未命名') + '」？保存项目信息后才会真正生效。', '移除附件', {
      type: 'warning', confirmButtonText: '移除', cancelButtonText: '取消',
    });
  } catch { return; }
  form.attachments.splice(idx, 1);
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
  <div class="pi-page">
    <div class="pi-inner">
      <header class="pi-head">
        <div>
          <h1>项目信息知识库</h1>
          <p>共 {{ rows.length }} 个项目 · 个人维护 · 以下统计只来自现有字段，缺项仅作待补提示</p>
        </div>
        <div class="pi-head-actions">
          <el-button size="small" type="primary" plain @click="goIntake">文档收件箱</el-button>
          <el-button size="small" @click="load">刷新</el-button>
          <el-button size="small" type="primary" @click="openCreate">+ 新增项目信息</el-button>
        </div>
      </header>

      <section class="pi-stats" aria-label="项目资料真实统计">
        <div class="pi-stat"><span>全部项目</span><strong>{{ stats.total }}</strong><small>当前项目信息</small></div>
        <div class="pi-stat"><span>有在线地址</span><strong>{{ stats.online }}</strong><small>仅认可 http(s) 链接</small></div>
        <div class="pi-stat"><span>有文档附件</span><strong>{{ stats.docs }}</strong><small>按真实附件数</small></div>
        <div class="pi-stat"><span>缺架构</span><strong>{{ stats.missingArch }}</strong><small>待补提示</small></div>
        <div class="pi-stat"><span>缺备注</span><strong>{{ stats.missingRemark }}</strong><small>待补提示</small></div>
      </section>

      <div class="pi-toolbar">
        <el-input v-model="keyword" placeholder="搜索项目 / 备注 / 文件 / 地址 / 架构" clearable size="small" class="pi-search" />
        <div class="pi-filters" role="group" aria-label="项目资料筛选">
          <button type="button" class="pi-filter" :class="{ 'is-active': filterMode === 'all' }" @click="filterMode = 'all'">全部 {{ stats.total }}</button>
          <button type="button" class="pi-filter" :class="{ 'is-active': filterMode === 'entry' }" @click="filterMode = 'entry'">有入口 {{ stats.entries }}</button>
          <button type="button" class="pi-filter" :class="{ 'is-active': filterMode === 'docs' }" @click="filterMode = 'docs'">有文档 {{ stats.docs }}</button>
          <button type="button" class="pi-filter" :class="{ 'is-active': filterMode === 'incomplete' }" @click="filterMode = 'incomplete'">资料不全 {{ stats.incomplete }}</button>
        </div>
        <span class="pi-result">显示 {{ filtered.length }} / {{ rows.length }}</span>
      </div>

      <div v-loading="loading" class="pi-card pi-list">
        <div class="pi-list-scroll">
          <div
            v-for="(r, i) in filtered"
            :key="r.projectId"
            class="pi-item"
            :class="[overIndex === i ? 'is-over' : '', dragIndex === i ? 'is-dragging' : '']"
            :data-project-row="i"
            role="button"
            tabindex="0"
            @click="openDetail(r)"
            @keydown.enter="openDetail(r)"
          >
            <span class="pi-grip" title="按住拖拽排序" @click.stop @mousedown.stop="startRowDrag(i, $event)">⠿</span>
            <div class="pi-main">
              <div class="pi-title">{{ r.projectName }}</div>
              <div class="pi-meta">
                <span>负责人 {{ r.owner || '未指定' }}</span>
                <span>{{ r.status || '未设置' }}</span>
                <span>紧急度 {{ r.priority || '中' }}</span>
                <span>{{ r.hours ?? 0 }} 小时</span>
                <span>{{ r.records ?? 0 }} 记录</span>
              </div>
            </div>
            <div class="pi-flags">
              <span class="pi-flag" :class="safeHttpUrl(r.onlineUrl) ? 'is-good' : ''">{{ safeHttpUrl(r.onlineUrl) ? '有在线入口' : '无在线入口' }}</span>
              <span v-if="r.attachments?.length" class="pi-flag is-good">附件 {{ r.attachments.length }}</span>
              <span v-if="!r.architecture?.length" class="pi-flag is-warn">缺架构</span>
              <span v-if="!(r.remark || '').trim()" class="pi-flag is-warn">缺备注</span>
            </div>
            <div class="pi-actions" @click.stop>
              <el-button size="small" @click="openDetail(r)">详情</el-button>
              <el-button size="small" type="primary" @click="openEdit(r)">编辑</el-button>
              <el-dropdown size="small" trigger="click" @command="(c: string) => onRowCommand(c, r)">
                <el-button size="small">更多 ▾</el-button>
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
          </div>
          <div v-if="!filtered.length && !loading" class="pi-empty">没有符合当前搜索或筛选条件的项目</div>
        </div>
        <div class="pi-list-foot">列表内滚动 · 拖拽 ⠿ 调整顺序 · 点任意行打开右侧详情</div>
      </div>
    </div>

    <el-drawer
      v-model="detailOpen"
      :title="detailRow?.projectName || '项目详情'"
      size="min(560px, 100vw)"
      modal-class="pi-detail-modal"
      append-to-body
    >
      <div v-if="detailRow" class="pi-detail">
        <div class="pi-detail-tags">
          <el-tag size="small">{{ detailRow.status || '未设置' }}</el-tag>
          <el-tag size="small" type="warning">紧急度 {{ detailRow.priority || '中' }}</el-tag>
          <span class="pi-muted">负责人 {{ detailRow.owner || '未指定' }}</span>
        </div>

        <div class="pi-quick-row">
          <label>状态
            <el-select :model-value="detailRow.status || '进行中'" size="small" style="width: 120px" @change="(v: string) => quick(detailRow, { status: v })">
              <el-option v-for="st in STATUS" :key="st" :label="st" :value="st" />
            </el-select>
          </label>
          <label>紧急度
            <el-select :model-value="detailRow.priority || '中'" size="small" style="width: 90px" @change="(v: string) => quick(detailRow, { priority: v })">
              <el-option v-for="p in PRIORITY" :key="p" :label="p" :value="p" />
            </el-select>
          </label>
        </div>

        <section class="pi-detail-section">
          <h3>入口与路径</h3>
          <div class="pi-kv">
            <span>在线地址</span>
            <a v-if="safeHttpUrl(detailRow.onlineUrl)" :href="safeHttpUrl(detailRow.onlineUrl)" target="_blank" rel="noopener noreferrer" class="pi-link">{{ detailRow.onlineUrl }}</a>
            <b v-else class="pi-break">{{ detailRow.onlineUrl || '未填写' }}</b>
          </div>
          <div class="pi-kv">
            <span>本地文件名称</span>
            <b class="pi-break">{{ detailRow.localFile || '未填写' }}</b>
            <el-button v-if="detailRow.localFile" link size="small" type="primary" @click="copyValue(detailRow.localFile, '本地路径')">复制</el-button>
          </div>
          <div class="pi-kv">
            <span>SVN 地址</span>
            <b class="pi-break">{{ detailRow.svnUrl || '未填写' }}</b>
            <el-button v-if="detailRow.svnUrl" link size="small" type="primary" @click="copyValue(detailRow.svnUrl, 'SVN 地址')">复制</el-button>
          </div>
        </section>

        <section class="pi-detail-section">
          <h3>项目架构（{{ detailRow.architecture?.length || 0 }} 项）</h3>
          <div v-if="detailRow.architecture?.length" class="pi-arch">
            <div v-for="(a, ai) in detailRow.architecture" :key="ai" class="pi-arch-row">
              <span>{{ a.label || '字段' }}</span><p>{{ a.value || '-' }}</p>
            </div>
          </div>
          <div v-else class="pi-muted">未填写架构</div>
        </section>

        <section class="pi-detail-section">
          <h3>备注</h3>
          <p class="pi-pre">{{ detailRow.remark || '未填写备注' }}</p>
        </section>

        <section class="pi-detail-section">
          <h3>附件（{{ detailRow.attachments?.length || 0 }}）</h3>
          <div v-for="f in detailRow.attachments || []" :key="f.url" class="pi-attach-row">
            <span class="pi-break">{{ f.name }}</span>
            <span class="pi-muted">{{ Math.round((f.size || 0) / 1024) }} KB {{ f.ext ? '· ' + f.ext : '' }}</span>
            <el-button link size="small" type="primary" @click="preview(f)">预览</el-button>
          </div>
          <div v-if="!(detailRow.attachments?.length)" class="pi-muted">暂无附件</div>
        </section>

        <div class="pi-detail-section pi-detail-stats">
          <span>累计工时 {{ detailRow.hours ?? 0 }} 小时</span><span>工作记录 {{ detailRow.records ?? 0 }} 条</span><span>缺陷 {{ detailRow.bugs ?? 0 }}（未关闭 {{ detailRow.bugsOpen ?? 0 }}）</span>
        </div>

        <div class="pi-detail-actions">
          <el-button size="small" @click="detailOpen = false">关闭</el-button>
          <el-button size="small" type="primary" @click="openEditFromDetail(detailRow)">编辑本项目</el-button>
        </div>
      </div>
    </el-drawer>

    <el-dialog v-model="createDialog" title="新增项目信息" width="480px" draggable append-to-body>
      <div class="mb-2 flex gap-3 text-xs">
        <el-radio-group v-model="newProjectMode" size="small">
          <el-radio-button :value="false">选已有项目</el-radio-button>
          <el-radio-button :value="true">新建项目</el-radio-button>
        </el-radio-group>
      </div>
      <template v-if="!newProjectMode">
        <el-select v-model="createForm.projectId" filterable clearable placeholder="选择还没建信息的项目" style="width: 100%" size="small">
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

    <el-dialog v-model="dialog" :title="form.projectName || '项目信息'" width="min(820px, calc(100vw - 24px))" class="pi-edit-dialog" :before-close="handleEditBeforeClose" :close-on-click-modal="false" append-to-body>
      <el-form label-width="130px" size="small">
        <el-form-item label="项目名称" required>
          <el-input v-model="form.projectName" maxlength="150" placeholder="项目名称" />
          <div class="mt-1 text-xs text-gray-400">改名会同步更新工作记录、台账、缺陷、问题中的项目名称</div>
        </el-form-item>
        <el-form-item label="负责人">
          <el-select v-model="form.ownerIds" multiple filterable collapse-tags collapse-tags-tooltip placeholder="可选择多个负责人" style="width: 100%">
            <el-option v-for="u in ownerOptions" :key="u.id" :label="u.name" :value="u.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="负责部门">
          <el-select v-model="form.deptIds" multiple filterable collapse-tags collapse-tags-tooltip placeholder="可选择多个部门" style="width: 100%">
            <el-option v-for="d in deptOptions" :key="d.id" :label="d.name" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="本地文件名称"><el-input v-model="form.localFile" placeholder="如：self-controlled" /></el-form-item>
        <el-form-item label="线上地址"><el-input v-model="form.onlineUrl" placeholder="https://..." /></el-form-item>
        <el-form-item label="svn 地址"><el-input v-model="form.svnUrl" /></el-form-item>
        <el-form-item label="项目架构">
          <div class="w-full space-y-2">
            <div v-for="(item, ai) in form.architecture" :key="ai" class="arch-edit-row arch-form-row">
              <el-input v-model="item.label" size="small" placeholder="字段名" />
              <el-input v-model="item.value" size="small" type="textarea" :autosize="{ minRows: 1, maxRows: 6 }" placeholder="内容，如：Node 20 / Vue 3 / Spring Boot 3 / PostgreSQL 16" />
              <el-button link size="small" type="danger" @click="form.architecture.splice(ai, 1)">删</el-button>
            </div>
            <div v-if="!form.architecture.length" class="rounded border border-dashed px-2 py-1.5 text-xs text-gray-400 dark:border-gray-700">暂无项目架构信息，点击下方「添加字段」或常用字段开始填写</div>
            <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
              <el-button size="small" @click="addArchField(form.architecture)">+ 添加字段</el-button>
              <span class="text-xs text-gray-400">常用：</span>
              <el-button v-for="p in ARCH_PRESETS" :key="p" link type="primary" size="small" @click="addArchPreset(p)">{{ p }}</el-button>
            </div>
          </div>
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="2" /></el-form-item>
        <el-form-item label="附件">
          <div class="w-full">
            <div v-for="(f, i) in form.attachments" :key="f.url" class="pi-attach-row">
              <span class="pi-break">{{ f.name }}</span>
              <span class="pi-muted">{{ Math.max(1, Math.round((f.size || 0) / 1024)) }} KB {{ f.ext ? '· ' + f.ext : '' }}</span>
              <el-button link size="small" type="primary" @click="preview(f)">预览</el-button>
              <el-button link size="small" type="danger" @click="removeAttachment(i)">移除</el-button>
            </div>
            <div class="flex flex-wrap items-center gap-2">
              <label class="inline-flex cursor-pointer items-center rounded border border-dashed px-2 py-1 text-xs text-gray-400 hover:border-primary">
                <input type="file" class="hidden" @change="onUpload" />
                + 上传附件（≤30MB）
              </label>
              <span v-if="uploading" class="text-xs text-gray-400">上传中… {{ uploadPercent }}%</span>
            </div>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="cancelEdit">取消</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="previewOpen" :title="previewTitle" width="min(820px, calc(100vw - 24px))" class="pi-preview-dialog" append-to-body>
      <img v-if="previewKind === 'image'" :src="previewUrl" class="max-h-[70vh] w-full object-contain" />
      <iframe v-else-if="previewKind === 'pdf'" :src="previewUrl" class="h-[70vh] w-full"></iframe>
      <pre v-else-if="previewKind === 'text'" class="max-h-[70vh] overflow-auto whitespace-pre-wrap rounded bg-gray-50 p-3 text-xs dark:bg-gray-800">{{ previewText }}</pre>
      <div v-else class="py-10 text-center text-sm text-gray-500">
        Office 文件无法浏览器内预览，<a :href="previewUrl" target="_blank" rel="noopener noreferrer" class="text-primary">点击下载</a>
      </div>
    </el-dialog>
  </div>
</template>

<style scoped>
.pi-page {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  height: calc(100vh - 88px);
  height: calc(100dvh - 88px);
  min-width: 0;
  padding: 12px;
  overflow: hidden;
}
.pi-inner { display: flex; flex-direction: column; gap: 10px; width: 100%; max-width: 1680px; margin: 0 auto; min-height: 0; flex: 1 1 auto; }
.pi-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.pi-head h1 { font-size: 20px; font-weight: 700; }
.pi-head p { margin-top: 3px; font-size: 12px; color: #909399; }
.pi-head-actions { display: flex; gap: 6px; }
.pi-stats { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; }
.pi-stat { display: flex; flex-direction: column; gap: 2px; padding: 10px 14px; border: 1px solid #e4e7ed; border-radius: 10px; background: #fff; min-width: 0; }
.pi-stat span { font-size: 12px; color: #909399; }
.pi-stat strong { font-size: 22px; line-height: 1.15; }
.pi-stat small { font-size: 11px; color: #909399; }
.pi-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 8px 10px; border: 1px solid #e4e7ed; border-radius: 10px; background: #fff; }
.pi-search { width: 300px; max-width: 100%; }
.pi-filters { display: flex; flex-wrap: wrap; gap: 6px; }
.pi-filter { padding: 4px 10px; border: 1px solid #dcdfe6; border-radius: 999px; font-size: 12px; background: #fff; cursor: pointer; color: #606266; }
.pi-filter.is-active { color: #2563eb; border-color: #2563eb; background: #eff6ff; font-weight: 600; }
.pi-result { margin-left: auto; font-size: 12px; color: #909399; }
.pi-card { border: 1px solid #e4e7ed; border-radius: 10px; background: #fff; }
.pi-list { display: flex; flex-direction: column; flex: 1 1 auto; min-height: 0; overflow: hidden; }
.pi-list-scroll { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 0 8px; }
.pi-item { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 10px 4px; border-bottom: 1px solid #f0f2f5; cursor: pointer; }
.pi-item:hover { background: #f8fafc; }
.pi-item.is-over { background: #eff6ff; }
.pi-item.is-dragging { opacity: 0.45; }
.pi-grip { flex: none; color: #c0c4cc; cursor: grab; user-select: none; font-size: 18px; line-height: 1; }
.pi-main { flex: 1 1 300px; min-width: 0; }
.pi-title { font-weight: 600; font-size: 14px; overflow-wrap: anywhere; }
.pi-meta { margin-top: 4px; display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 12px; color: #909399; }
.pi-flags { display: flex; flex-wrap: wrap; gap: 4px; flex: 0 1 auto; }
.pi-flag { font-size: 11px; padding: 2px 7px; border-radius: 999px; background: #f4f4f5; color: #909399; }
.pi-flag.is-good { color: #15803d; background: #f0fdf4; }
.pi-flag.is-warn { color: #b45309; background: #fffbeb; }
.pi-actions { display: flex; align-items: center; gap: 4px; flex: none; }
.pi-empty { padding: 48px 0; text-align: center; font-size: 13px; color: #909399; }
.pi-list-foot { flex: none; padding: 7px 14px; border-top: 1px solid #f0f2f5; font-size: 11px; color: #909399; }
.pi-detail { display: flex; flex-direction: column; gap: 14px; font-size: 13px; }
.pi-detail-tags { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.pi-muted { font-size: 12px; color: #909399; }
.pi-quick-row { display: flex; flex-wrap: wrap; gap: 14px; }
.pi-quick-row label { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #606266; }
.pi-detail-section { border-top: 1px solid #f0f2f5; padding-top: 10px; }
.pi-detail-section h3 { margin-bottom: 8px; font-weight: 600; font-size: 13px; }
.pi-kv { display: flex; align-items: start; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
.pi-kv > span { width: 92px; color: #909399; flex: none; font-size: 12px; }
.pi-kv > b { min-width: 0; font-weight: 500; }
.pi-link { color: #2563eb; overflow-wrap: anywhere; }
.pi-break { overflow-wrap: anywhere; word-break: break-word; }
.pi-arch { display: flex; flex-direction: column; gap: 6px; }
.pi-arch-row { display: flex; align-items: start; gap: 8px; background: #f8fafc; border: 1px solid #f0f2f5; border-radius: 8px; padding: 7px 10px; }
.pi-arch-row span { width: 100px; flex: none; color: #909399; font-size: 12px; }
.pi-arch-row p { min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.pi-pre { white-space: pre-wrap; overflow-wrap: anywhere; }
.pi-attach-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 4px 0; font-size: 12px; }
.pi-detail-stats { display: flex; flex-wrap: wrap; gap: 6px 14px; color: #606266; font-size: 12px; }
.pi-detail-actions { display: flex; justify-content: flex-end; gap: 8px; padding-top: 8px; }
.arch-edit-row { display: grid; grid-template-columns: 110px minmax(0, 1fr) 28px; gap: 6px; align-items: start; }
.arch-edit-row.arch-form-row { grid-template-columns: 160px minmax(0, 1fr) 28px; }
:global(.pi-edit-dialog .el-dialog__body) { max-height: calc(100dvh - 190px); overflow-y: auto; overscroll-behavior: contain; }
:global(.pi-preview-dialog .el-dialog__body) { max-height: calc(100dvh - 120px); overflow-y: auto; }
@media (max-width: 1100px) {
  .pi-stats { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .pi-actions { margin-left: auto; }
}
@media (max-width: 779px) {
  .pi-page { padding: 8px; }
  .pi-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .pi-stat { padding: 8px 10px; }
  .pi-stat strong { font-size: 19px; }
  .pi-toolbar { padding: 8px; }
  .pi-search { width: 100%; }
  .pi-result { margin-left: 0; }
  .pi-flags { order: 3; width: 100%; padding-left: 26px; }
  .pi-actions { order: 4; width: 100%; justify-content: flex-end; padding-left: 26px; }
  .pi-grip { order: 0; }
  .pi-main { order: 1; flex-basis: calc(100% - 44px); }
  .arch-edit-row.arch-form-row { grid-template-columns: 100px minmax(0, 1fr) 28px; }
  :global(.pi-detail-modal .el-drawer) { width: 100vw !important; max-width: 100vw !important; }
  :global(.pi-edit-dialog) { width: 100vw !important; max-width: 100vw !important; height: 100dvh; max-height: 100dvh; margin: 0 !important; border-radius: 0; display: flex; flex-direction: column; }
  :global(.pi-edit-dialog .el-dialog__header), :global(.pi-edit-dialog .el-dialog__footer) { flex: 0 0 auto; }
  :global(.pi-edit-dialog .el-dialog__body) { flex: 1 1 auto; min-height: 0; max-height: none; overflow-y: auto; }
  :global(.pi-preview-dialog) { width: 100vw !important; max-width: 100vw !important; margin: 0 !important; border-radius: 0; }
}
</style>
