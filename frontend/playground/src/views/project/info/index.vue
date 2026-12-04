<script lang="ts" setup>
/**
 * 项目管理 · 项目信息知识库（个人维护）
 * 铺满宽度、可拖拽排序、可改紧急度/项目状态
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { useAccessStore } from '@vben/stores';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';

const accessStore = useAccessStore();
const apiBase = (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

const loading = ref(false);
const rows = ref<any[]>([]);
const keyword = ref('');
const saving = ref(false);
const uploading = ref(false);

const dialog = ref(false);
const form = reactive<any>({
  projectId: null,
  projectName: '',
  localFile: '',
  onlineUrl: '',
  svnUrl: '',
  nginxConf: '',
  nodeVersion: '',
  remark: '',
  attachments: [],
  ownerIds: [],
  deptIds: [],
});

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
    return (
      (r.projectName || '').toLowerCase().includes(k) ||
      (r.localFile || '').toLowerCase().includes(k) ||
      (r.onlineUrl || '').toLowerCase().includes(k)
    );
  }),
);

const statusType = (s: string) =>
  s === '已完成' ? 'success' : s === '维护中' ? 'warning' : s === '已暂停' ? 'info' : s === '未开始' ? 'info' : 'primary';

async function load() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/project/info');
    rows.value = res || [];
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
    ElMessage.success(`已为「${hit.name}」新增信息`);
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
    nginxConf: row.nginxConf || '',
    nodeVersion: row.nodeVersion || '',
    remark: row.remark || '',
    attachments: [...(row.attachments || [])],
    ownerIds: Array.isArray(row.ownerIds) ? [...row.ownerIds] : [],
    deptIds: Array.isArray(row.deptIds) ? [...row.deptIds] : [],
  });
  dialog.value = true;
}

async function save() {
  saving.value = true;
  try {
    await requestClient.post('/project/info', form);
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
    await ElMessageBox.confirm(`删除「${row.projectName}」的项目信息？项目本身仍保留在项目列表里。`, '删除信息', {
      type: 'warning',
      confirmButtonText: '删除信息',
      cancelButtonText: '取消',
    });
  } catch {
    return;
  }
  try {
    await requestClient.delete(`/project/info/${row.projectId}`, { params: { withProject: 0 } });
    ElMessage.success('已删除信息');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

async function removeProject(row: any) {
  try {
    await ElMessageBox.confirm(
      `删除「${row.projectName}」的信息，并删除项目本体？\n（如果该项目已有工作记录，项目会被保留）`,
      '删除项目',
      { type: 'warning', confirmButtonText: '连项目一起删', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  try {
    const res: any = await requestClient.delete(`/project/info/${row.projectId}`, { params: { withProject: 1 } });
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
    const resp = await fetch(`${apiBase}/project/upload`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${accessStore.accessToken}` },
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
  <div class="flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <!-- 工具栏 -->
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3.5 py-2.5 text-sm dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-base font-semibold">项目信息知识库</span>
      <span class="text-xs text-gray-400">共 {{ rows.length }} 个项目 · 个人维护 · 拖拽行可排序</span>
      <el-input v-model="keyword" placeholder="搜索项目 / 文件 / 地址" clearable size="small" style="width: 220px" />
      <div class="ml-auto flex gap-2">
        <el-button size="small" @click="load">刷新</el-button>
        <el-button size="small" type="primary" @click="openCreate">+ 新增项目信息</el-button>
      </div>
    </div>

    <!-- 表格：铺满、无横向滚动 -->
    <div v-loading="loading" class="flex min-h-0 w-full flex-1 flex-col overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
      <div class="min-w-0 flex-1 overflow-x-auto overflow-y-auto">
        <table class="w-full table-fixed text-sm" style="min-width: 1180px">
          <colgroup>
            <col style="width: 3%" />
            <col style="width: 16%" />
            <col style="width: 15%" />
            <col style="width: 8%" />
            <col style="width: 14%" />
            <col style="width: 9%" />
            <col style="width: 8%" />
            <col style="width: 4%" />
            <col style="width: 5%" />
            <col style="width: 8%" />
            <col style="width: 8%" />
            <col style="width: 10%" />
          </colgroup>
          <thead class="sticky top-0 z-10 bg-gray-50 text-xs text-gray-500 dark:bg-gray-800">
            <tr>
              <th class="border-b px-1 py-2 text-center font-normal">排序</th>
              <th class="border-b px-2 py-2 text-left font-normal">项目名称</th>
              <th class="border-b px-2 py-2 text-left font-normal">本地文件名称</th>
              <th class="border-b px-2 py-2 text-left font-normal">线上地址</th>
              <th class="border-b px-2 py-2 text-left font-normal">svn 地址</th>
              <th class="border-b px-2 py-2 text-left font-normal">nginx</th>
              <th class="border-b px-2 py-2 text-left font-normal">备注</th>
              <th class="border-b px-1 py-2 text-center font-normal">附件</th>
              <th class="border-b px-1 py-2 text-center font-normal">node</th>
              <th class="border-b px-2 py-2 text-left font-normal">紧急度</th>
              <th class="border-b px-2 py-2 text-left font-normal">状态</th>
            <th class="sticky right-0 z-20 border-b bg-gray-50 px-2 py-2 text-right font-normal dark:bg-gray-800">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(r, i) in filtered"
              :key="r.projectId"
              :data-row="i"
              class="hover:bg-gray-50 dark:hover:bg-gray-800"
              :class="[overIndex === i ? 'bg-primary/5' : '', dragIndex === i ? 'opacity-50' : '']"
            >
              <td class="border-b px-1 py-1.5 text-center text-xs dark:border-gray-800">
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
              <td class="truncate border-b px-2 py-1.5 dark:border-gray-800" :title="r.projectName">
                {{ r.projectName }}
              </td>
              <td
                class="truncate border-b px-2 py-1.5 text-xs text-gray-600 dark:border-gray-800 dark:text-gray-300"
                :title="r.localFile"
              >
                {{ r.localFile || '-' }}
              </td>
              <td class="border-b px-2 py-1.5 text-xs dark:border-gray-800">
                <a v-if="r.onlineUrl" :href="r.onlineUrl" target="_blank" class="text-primary" :title="r.onlineUrl">
                  打开 ↗
                </a>
                <span v-else class="text-gray-400">-</span>
              </td>
              <td class="truncate border-b px-2 py-1.5 text-xs text-gray-500 dark:border-gray-800" :title="r.svnUrl">
                {{ r.svnUrl || '-' }}
              </td>
              <td class="truncate border-b px-2 py-1.5 text-xs text-gray-500 dark:border-gray-800" :title="r.nginxConf">
                {{ r.nginxConf || '-' }}
              </td>
              <td class="truncate border-b px-2 py-1.5 text-xs text-gray-500 dark:border-gray-800" :title="r.remark">
                {{ r.remark || '-' }}
              </td>
              <td class="border-b px-1 py-1.5 text-center text-xs dark:border-gray-800">
                <span v-if="r.attachments?.length" class="text-primary">{{ r.attachments.length }}</span>
                <span v-else class="text-gray-300">-</span>
              </td>
              <td class="border-b px-1 py-1.5 text-center text-xs dark:border-gray-800">
                {{ r.nodeVersion || '-' }}
              </td>
              <td class="border-b px-2 py-1.5 dark:border-gray-800" @click.stop>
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
              <td class="border-b px-2 py-1.5 dark:border-gray-800">
                <el-select
                  :model-value="r.status || '进行中'"
                  size="small"
                  style="width: 100%"
                  @change="(v: string) => quick(r, { status: v })"
                >
                  <el-option v-for="s in STATUS" :key="s" :label="s" :value="s" />
                </el-select>
              </td>
              <td class="sticky right-0 z-10 whitespace-nowrap border-b bg-white px-2 py-1 text-right align-middle dark:border-gray-800 dark:bg-gray-900">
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
              <td colspan="12" class="py-16 text-center text-xs text-gray-400">没有数据</td>
            </tr>
          </tbody>
        </table>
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

    <!-- 编辑 -->
    <el-dialog v-model="dialog" :title="form.projectName || '项目信息'" width="640px" draggable append-to-body>
      <el-form label-width="130px" size="small">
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
        <el-form-item label="测试服务器 nginx">
          <el-input v-model="form.nginxConf" placeholder="如：/etc/nginx/conf.d/xx.conf" />
        </el-form-item>
        <el-form-item label="node 版本">
          <el-input v-model="form.nodeVersion" placeholder="如：18" />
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
            <label class="inline-flex cursor-pointer items-center rounded border border-dashed px-2 py-1 text-xs text-gray-400 hover:border-primary">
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
      <pre v-else-if="previewKind === 'text'" class="max-h-[70vh] overflow-auto whitespace-pre-wrap rounded bg-gray-50 p-3 text-xs dark:bg-gray-800">{{ previewText }}</pre>
      <div v-else class="py-10 text-center text-sm text-gray-500">
        Office 文件无法浏览器内预览，<a :href="previewUrl" target="_blank" class="text-primary">点击下载</a>
      </div>
    </el-dialog>
  </div>
</template>
