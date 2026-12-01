<script lang="ts" setup>
/**
 * 项目管理 · Bug 管理
 * 流程：新建 → 修改中 → 待回归 → 已回归 → 关闭
 * 支持图片 / 附件上传
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue';

import { useAccessStore } from '@vben/stores';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';

const apiBase =
  (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';
const accessStore = useAccessStore();

const FLOW = ['新建', '修改中', '待回归', '已回归', '关闭'];
const statusColor: Record<string, string> = {
  新建: '#EF4444',
  修改中: '#F59E0B',
  待回归: '#3B82F6',
  已回归: '#10B981',
  关闭: '#6B7280',
};

const rows = ref<any[]>([]);
const loading = ref(false);
const total = ref(0);
const keyword = ref('');
const filterProject = ref('');
const filterStatus = ref('');
const projects = ref<any[]>([]);

const drawer = ref(false);
const current = ref<any>(null);
const form = reactive<any>({});
const saving = ref(false);
const uploading = ref(false);

const pendingCount = computed(() => rows.value.filter((r) => r.status === '待回归').length);
const openCount = computed(
  () => rows.value.filter((r) => ['新建', '修改中', '待回归'].includes(r.status)).length,
);

async function load() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/bug/list', {
      params: {
        keyword: keyword.value || undefined,
        project: filterProject.value || undefined,
        status: filterStatus.value || undefined,
        page: 1,
        pageSize: 300,
      },
    });
    rows.value = res?.items || [];
    total.value = res?.total || rows.value.length;
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

async function loadProjects() {
  try {
    const res: any = await requestClient.get('/biz/projects', {
      params: { page: 1, pageSize: 300 },
    });
    projects.value = res?.items || [];
  } catch {
    projects.value = [];
  }
}

function openCreate() {
  Object.assign(form, {
    id: null,
    title: '',
    project_name: filterProject.value || '',
    module: '',
    severity: '一般',
    priority: '中',
    status: '新建',
    reporter: '',
    assignee: '',
    desc: '',
    attachments: [],
    images: [],
    found_date: new Date().toISOString().slice(0, 10),
  });
  current.value = null;
  drawer.value = true;
}

function openEdit(row: any) {
  current.value = row;
  Object.assign(form, {
    ...row,
    attachments: [...(row.attachments || [])],
    images: [...(row.images || [])],
  });
  drawer.value = true;
}

/** 上传：图片单独放 images，其它放 attachments */
async function uploadFile(file: File, kind: 'image' | 'file') {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('kind', kind);
  uploading.value = true;
  try {
    const resp = await fetch(`${apiBase}/bug/upload`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${accessStore.accessToken}` },
      body: fd,
    });
    const data = await resp.json();
    if (!resp.ok || data.code !== 0) throw new Error(data?.message || '上传失败');
    if (kind === 'image') form.images.push(data.data);
    else form.attachments.push(data.data);
    ElMessage.success('已上传');
  } catch (e: any) {
    ElMessage.error(e.message || '上传失败');
  } finally {
    uploading.value = false;
  }
}

function onPick(e: Event, kind: 'image' | 'file') {
  const input = e.target as HTMLInputElement;
  const f = input.files?.[0];
  if (f) uploadFile(f, kind);
  input.value = '';
}

function removeAttachment(list: 'attachments' | 'images', idx: number) {
  form[list].splice(idx, 1);
}

async function save() {
  if (!form.title) return ElMessage.warning('请填写 Bug 标题');
  saving.value = true;
  try {
    await requestClient.post('/bug/save', {
      ...form,
      project_id: projects.value.find((p) => p.name === form.project_name)?.id,
    });
    ElMessage.success('已保存');
    drawer.value = false;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function transition(row: any, to: string) {
  let note = '';
  if (to === '待回归') {
    const r = await ElMessageBox.prompt('修复说明（可选）', '提交回归', {
      inputType: 'textarea',
      inputPlaceholder: '改了什么',
    }).catch(() => null);
    if (!r) return;
    note = r.value || '';
  } else if (to === '已回归') {
    const r = await ElMessageBox.prompt('回归结论（可选）', '回归通过', {
      inputType: 'textarea',
      inputPlaceholder: '验证结果',
    }).catch(() => null);
    if (!r) return;
    note = r.value || '';
  }
  try {
    await requestClient.post(`/bug/${row.id}/transition`, {
      to,
      fix_note: to === '待回归' ? note : undefined,
      verify_note: to === '已回归' ? note : undefined,
    });
    ElMessage.success(`已转为「${to}」`);
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '操作失败');
  }
}

async function remove(row: any) {
  try {
    await ElMessageBox.confirm(`删除 Bug「${row.title}」？`, '删除确认', { type: 'warning' });
  } catch {
    return;
  }
  await requestClient.delete(`/bug/${row.id}`);
  ElMessage.success('已删除');
  await load();
}

function nextStatus(status: string) {
  const i = FLOW.indexOf(status);
  return i >= 0 && i < FLOW.length - 1 ? FLOW[i + 1] : null;
}

onMounted(async () => {
  await Promise.all([load(), loadProjects()]);
});

onBeforeUnmount(() => {});
</script>

<template>
  <div class="flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <!-- 工具栏 -->
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-sm font-medium">Bug 管理</span>
      <span class="text-xs text-gray-400">
        共 {{ total }} 条 · 未关闭 <b class="text-rose-500">{{ openCount }}</b> · 待回归
        <b class="text-blue-600">{{ pendingCount }}</b>
      </span>
      <el-input
        v-model="keyword"
        placeholder="搜索标题/描述"
        clearable
        size="small"
        style="width: 180px"
        class="ml-2"
        @keyup.enter="load"
      />
      <el-select v-model="filterProject" placeholder="全部项目" clearable size="small" style="width: 180px" @change="load">
        <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.name" />
      </el-select>
      <el-select v-model="filterStatus" placeholder="全部状态" clearable size="small" style="width: 120px" @change="load">
        <el-option v-for="s in FLOW" :key="s" :label="s" :value="s" />
      </el-select>
      <div class="ml-auto flex gap-2">
        <el-button size="small" @click="load">刷新</el-button>
        <el-button size="small" type="primary" @click="openCreate">+ 提 Bug</el-button>
      </div>
    </div>

    <!-- 列表 -->
    <div v-loading="loading" class="min-h-0 flex-1 overflow-auto rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
      <table class="w-full text-sm">
        <thead class="sticky top-0 bg-gray-50 text-xs text-gray-500 dark:bg-gray-800">
          <tr>
            <th class="w-16 border-b px-2 py-2 text-left font-normal">ID</th>
            <th class="border-b px-2 py-2 text-left font-normal">标题</th>
            <th class="w-40 border-b px-2 py-2 text-left font-normal">项目</th>
            <th class="w-20 border-b px-2 py-2 text-center font-normal">严重</th>
            <th class="w-24 border-b px-2 py-2 text-center font-normal">状态</th>
            <th class="w-24 border-b px-2 py-2 text-left font-normal">提出</th>
            <th class="w-24 border-b px-2 py-2 text-left font-normal">处理</th>
            <th class="w-28 border-b px-2 py-2 text-left font-normal">发现日期</th>
            <th class="w-36 border-b px-2 py-2 text-right font-normal">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id" class="hover:bg-gray-50 dark:hover:bg-gray-800">
            <td class="border-b px-2 py-1.5 text-xs text-gray-400 dark:border-gray-800">#{{ r.id }}</td>
            <td class="border-b px-2 py-1.5 dark:border-gray-800">
              <a class="cursor-pointer hover:text-primary" @click="openEdit(r)">{{ r.title }}</a>
              <span v-if="r.images?.length" class="ml-1 text-xs text-gray-400">🖼{{ r.images.length }}</span>
              <span v-if="r.attachments?.length" class="ml-1 text-xs text-gray-400">📎{{ r.attachments.length }}</span>
            </td>
            <td class="border-b px-2 py-1.5 text-xs dark:border-gray-800">{{ r.project_name || '-' }}</td>
            <td class="border-b px-2 py-1.5 text-center dark:border-gray-800">
              <el-tag size="small" :type="r.severity === '严重' || r.severity === '致命' ? 'danger' : 'info'">
                {{ r.severity }}
              </el-tag>
            </td>
            <td class="border-b px-2 py-1.5 text-center dark:border-gray-800">
              <span
                class="rounded px-1.5 py-0.5 text-[11px] text-white"
                :style="{ backgroundColor: statusColor[r.status] || '#6B7280' }"
              >
                {{ r.status }}
              </span>
            </td>
            <td class="border-b px-2 py-1.5 text-xs dark:border-gray-800">{{ r.reporter || '-' }}</td>
            <td class="border-b px-2 py-1.5 text-xs dark:border-gray-800">{{ r.assignee || '-' }}</td>
            <td class="border-b px-2 py-1.5 text-xs text-gray-500 dark:border-gray-800">{{ r.found_date }}</td>
            <td class="border-b px-2 py-1.5 text-right dark:border-gray-800">
              <el-button
                v-if="nextStatus(r.status)"
                link
                size="small"
                type="primary"
                @click="transition(r, nextStatus(r.status)!)"
              >
                → {{ nextStatus(r.status) }}
              </el-button>
              <el-button link size="small" @click="openEdit(r)">编辑</el-button>
              <el-button link size="small" type="danger" @click="remove(r)">删</el-button>
            </td>
          </tr>
          <tr v-if="!rows.length">
            <td colspan="9" class="py-16 text-center text-xs text-gray-400">
              还没有 Bug，点右上角「+ 提 Bug」
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 编辑抽屉 -->
    <el-drawer v-model="drawer" :title="form.id ? `Bug #${form.id}` : '提 Bug'" :size="540">
      <el-form label-width="80px" size="small">
        <el-form-item label="标题" required>
          <el-input v-model="form.title" placeholder="一句话描述问题" />
        </el-form-item>
        <el-form-item label="项目">
          <el-select v-model="form.project_name" filterable clearable style="width: 100%">
            <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="模块">
          <el-input v-model="form.module" placeholder="如：订单列表页" />
        </el-form-item>
        <el-form-item label="严重程度">
          <el-radio-group v-model="form.severity" size="small">
            <el-radio-button value="致命">致命</el-radio-button>
            <el-radio-button value="严重">严重</el-radio-button>
            <el-radio-button value="一般">一般</el-radio-button>
            <el-radio-button value="轻微">轻微</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="优先级">
          <el-radio-group v-model="form.priority" size="small">
            <el-radio-button value="高">高</el-radio-button>
            <el-radio-button value="中">中</el-radio-button>
            <el-radio-button value="低">低</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="form.status" style="width: 160px">
            <el-option v-for="s in FLOW" :key="s" :label="s" :value="s" />
          </el-select>
        </el-form-item>
        <el-form-item label="发现日期">
          <el-date-picker v-model="form.found_date" type="date" value-format="YYYY-MM-DD" style="width: 160px" />
        </el-form-item>
        <el-form-item label="提出/处理">
          <div class="flex gap-2">
            <el-input v-model="form.reporter" placeholder="提出人" style="width: 140px" />
            <el-input v-model="form.assignee" placeholder="处理人" style="width: 140px" />
          </div>
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.desc" type="textarea" :rows="4" placeholder="复现步骤 / 预期结果 / 实际结果" />
        </el-form-item>
        <el-form-item label="修复说明">
          <el-input v-model="form.fix_note" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="回归结论">
          <el-input v-model="form.verify_note" type="textarea" :rows="2" />
        </el-form-item>

        <!-- 图片 -->
        <el-form-item label="截图">
          <div class="flex flex-wrap gap-2">
            <div
              v-for="(img, i) in form.images"
              :key="img.url"
              class="relative h-16 w-16 overflow-hidden rounded border"
            >
              <img :src="img.url" class="h-full w-full object-cover" />
              <span class="absolute right-0 top-0 cursor-pointer bg-black/60 px-1 text-[10px] text-white" @click="removeAttachment('images', i)">×</span>
            </div>
            <label class="flex h-16 w-16 cursor-pointer items-center justify-center rounded border border-dashed text-xs text-gray-400 hover:border-primary">
              <input type="file" accept="image/*" class="hidden" @change="(e) => onPick(e, 'image')" />
              + 图片
            </label>
          </div>
          <div v-if="uploading" class="mt-1 text-xs text-gray-400">上传中…</div>
        </el-form-item>

        <!-- 附件 -->
        <el-form-item label="附件">
          <div class="w-full">
            <div
              v-for="(f, i) in form.attachments"
              :key="f.url"
              class="mb-1 flex items-center gap-2 rounded border px-2 py-1 text-xs dark:border-gray-700"
            >
              <a :href="f.url" target="_blank" class="truncate text-primary">{{ f.name }}</a>
              <span class="text-gray-400">{{ Math.round((f.size || 0) / 1024) }}KB</span>
              <span class="ml-auto cursor-pointer text-red-500" @click="removeAttachment('attachments', i)">删</span>
            </div>
            <label class="inline-flex cursor-pointer items-center rounded border border-dashed px-2 py-1 text-xs text-gray-400 hover:border-primary">
              <input type="file" class="hidden" @change="(e) => onPick(e, 'file')" />
              + 上传附件（≤20MB）
            </label>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="drawer = false">取消</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-drawer>
  </div>
</template>
