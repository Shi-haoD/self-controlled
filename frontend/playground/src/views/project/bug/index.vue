<script lang="ts" setup>
/**
 * 项目管理 · Bug 管理
 * 流程：新建 → 修改中 → 待回归 → 已回归 → 关闭
 * 支持图片 / 附件上传，提出人 / 处理人从用户列表选择
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { useAccessStore } from '@vben/stores';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';

const apiBase =
  (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';
const accessStore = useAccessStore();

const FLOW = ['新建', '修改中', '待回归', '已回归', '关闭'];

/** 状态样式：底色 + 文字色 + 圆点 */
const STATUS_META: Record<string, { bg: string; text: string; dot: string }> = {
  新建: { bg: '#FEE2E2', text: '#B91C1C', dot: '#EF4444' },
  修改中: { bg: '#FEF3C7', text: '#B45309', dot: '#F59E0B' },
  待回归: { bg: '#DBEAFE', text: '#1D4ED8', dot: '#3B82F6' },
  已回归: { bg: '#D1FAE5', text: '#047857', dot: '#10B981' },
  关闭: { bg: '#E5E7EB', text: '#4B5563', dot: '#6B7280' },
};

const SEVERITY_META: Record<string, { type: string; color: string }> = {
  致命: { type: 'danger', color: '#DC2626' },
  严重: { type: 'danger', color: '#EA580C' },
  一般: { type: 'warning', color: '#D97706' },
  轻微: { type: 'info', color: '#6B7280' },
};

const rows = ref<any[]>([]);
const loading = ref(false);
const total = ref(0);
const keyword = ref('');
const filterProject = ref('');
const filterStatus = ref('');
const projects = ref<any[]>([]);
const users = ref<Array<{ id: number; name: string; username: string }>>([]);

const drawer = ref(false);
const current = ref<any>(null);
const form = reactive<any>({});
const saving = ref(false);
const uploading = ref(false);

const pendingCount = computed(
  () => rows.value.filter((r) => r.status === '待回归').length,
);
const openCount = computed(
  () =>
    rows.value.filter((r) => ['新建', '修改中', '待回归'].includes(r.status))
      .length,
);
const statusCounts = computed(() => {
  const m: Record<string, number> = {};
  for (const s of FLOW) m[s] = 0;
  for (const r of rows.value) m[r.status] = (m[r.status] || 0) + 1;
  return m;
});

function statusMeta(s?: string) {
  return STATUS_META[s || ''] || STATUS_META['新建']!;
}
function severityMeta(s?: string) {
  return SEVERITY_META[s || ''] || { type: 'info', color: '#6B7280' };
}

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

async function loadMeta() {
  try {
    const res: any = await requestClient.get('/biz/options');
    users.value = res?.bugUsers || [];
  } catch {
    users.value = [];
  }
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
    reporter: users.value[0]?.name || '',
    assignee: '',
    desc: '',
    attachments: [],
    images: [],
    fix_note: '',
    verify_note: '',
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
    if (!resp.ok || data.code !== 0)
      throw new Error(data?.message || '上传失败');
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
  if (!form.title || !String(form.title).trim())
    return ElMessage.warning('请填写 Bug 标题');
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
    await ElMessageBox.confirm(`删除 Bug「${row.title}」？`, '删除确认', {
      type: 'warning',
    });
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

/** 头像占位：取名字最后两个字 */
function initials(name?: string) {
  const s = (name || '').trim();
  if (!s) return '—';
  return s.length <= 2 ? s : s.slice(-2);
}

onMounted(async () => {
  await Promise.all([load(), loadMeta()]);
});
</script>

<template>
  <div class="flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <!-- 工具栏 -->
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-sm font-semibold">Bug 管理</span>
      <span class="text-xs text-gray-400">
        共 {{ total }} 条 · 未关闭
        <b class="text-rose-500">{{ openCount }}</b> · 待回归
        <b class="text-blue-600">{{ pendingCount }}</b>
      </span>
      <div class="ml-2 flex flex-wrap gap-1 text-[11px]">
        <span
          v-for="s in FLOW"
          :key="s"
          class="flex items-center gap-1 rounded px-1.5 py-0.5"
          :style="{ backgroundColor: statusMeta(s).bg, color: statusMeta(s).text }"
        >
          <span
            class="h-1.5 w-1.5 rounded-full"
            :style="{ backgroundColor: statusMeta(s).dot }"
          ></span>
          {{ s }} {{ statusCounts[s] || 0 }}
        </span>
      </div>
      <div class="ml-auto flex flex-wrap items-center gap-2">
        <el-input
          v-model="keyword"
          placeholder="搜索标题/描述"
          clearable
          size="small"
          style="width: 170px"
          @keyup.enter="load"
        />
        <el-select
          v-model="filterProject"
          placeholder="全部项目"
          clearable
          size="small"
          style="width: 160px"
          @change="load"
        >
          <el-option
            v-for="p in projects"
            :key="p.id"
            :label="p.name"
            :value="p.name"
          />
        </el-select>
        <el-select
          v-model="filterStatus"
          placeholder="全部状态"
          clearable
          size="small"
          style="width: 120px"
          @change="load"
        >
          <el-option v-for="s in FLOW" :key="s" :label="s" :value="s" />
        </el-select>
        <el-button size="small" @click="load">刷新</el-button>
        <el-button size="small" type="primary" @click="openCreate">
          + 提 Bug
        </el-button>
      </div>
    </div>

    <!-- 列表 -->
    <div
      v-loading="loading"
      class="min-h-0 flex-1 overflow-auto rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
    >
      <table class="w-full text-sm">
        <thead
          class="sticky top-0 z-10 bg-gray-50 text-xs text-gray-500 dark:bg-gray-800"
        >
          <tr>
            <th class="w-14 border-b px-2 py-2 text-left font-normal">ID</th>
            <th class="border-b px-2 py-2 text-left font-normal">标题</th>
            <th class="w-40 border-b px-2 py-2 text-left font-normal">项目</th>
            <th class="w-16 border-b px-2 py-2 text-center font-normal">严重</th>
            <th class="w-16 border-b px-2 py-2 text-center font-normal">优先级</th>
            <th class="w-24 border-b px-2 py-2 text-center font-normal">状态</th>
            <th class="w-28 border-b px-2 py-2 text-left font-normal">处理人</th>
            <th class="w-24 border-b px-2 py-2 text-left font-normal">发现</th>
            <th class="w-36 border-b px-2 py-2 text-right font-normal">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="r in rows"
            :key="r.id"
            class="group border-b transition hover:bg-gray-50 dark:border-gray-800 dark:hover:bg-gray-800/60"
          >
            <td class="px-2 py-2 text-xs text-gray-400">#{{ r.id }}</td>
            <td class="px-2 py-2">
              <a
                class="cursor-pointer font-medium hover:text-primary"
                @click="openEdit(r)"
                >{{ r.title }}</a
              >
              <span v-if="r.module" class="ml-1 text-xs text-gray-400"
                >· {{ r.module }}</span
              >
              <span v-if="r.images?.length" class="ml-1 text-xs text-gray-400"
                >🖼{{ r.images.length }}</span
              >
              <span
                v-if="r.attachments?.length"
                class="ml-1 text-xs text-gray-400"
                >📎{{ r.attachments.length }}</span
              >
            </td>
            <td class="px-2 py-2 text-xs text-gray-600 dark:text-gray-300">
              {{ r.project_name || '-' }}
            </td>
            <td class="px-2 py-2 text-center">
              <span
                class="rounded px-1.5 py-0.5 text-[11px] font-medium"
                :style="{
                  color: severityMeta(r.severity).color,
                  backgroundColor: severityMeta(r.severity).color + '1A',
                }"
              >
                {{ r.severity || '一般' }}
              </span>
            </td>
            <td class="px-2 py-2 text-center text-xs text-gray-500">
              {{ r.priority || '-' }}
            </td>
            <td class="px-2 py-2 text-center">
              <span
                class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium"
                :style="{
                  backgroundColor: statusMeta(r.status).bg,
                  color: statusMeta(r.status).text,
                }"
              >
                <span
                  class="h-1.5 w-1.5 rounded-full"
                  :style="{ backgroundColor: statusMeta(r.status).dot }"
                ></span>
                {{ r.status }}
              </span>
            </td>
            <td class="px-2 py-2">
              <div class="flex items-center gap-1.5">
                <span
                  class="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gray-100 text-[10px] text-gray-500 dark:bg-gray-700 dark:text-gray-300"
                >
                  {{ initials(r.assignee) }}
                </span>
                <span class="truncate text-xs">{{
                  r.assignee || '未指派'
                }}</span>
              </div>
            </td>
            <td class="px-2 py-2 text-xs text-gray-500">
              {{ r.found_date }}
            </td>
            <td class="px-2 py-2 text-right">
              <div class="flex items-center justify-end gap-1">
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
                <el-button link size="small" type="danger" @click="remove(r)">
                  删
                </el-button>
              </div>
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
    <el-drawer
      v-model="drawer"
      :title="form.id ? `Bug #${form.id}` : '提 Bug'"
      :size="620"
    >
      <div class="flex flex-col gap-4">
        <!-- 基本信息 -->
        <section class="rounded-lg border p-3 dark:border-gray-700">
          <div class="mb-2 text-xs font-semibold text-gray-500">基本信息</div>
          <el-form label-width="72px" size="small">
            <el-form-item label="标题" required>
              <el-input
                v-model="form.title"
                placeholder="一句话描述问题，例如：订单列表分页点第二页白屏"
              />
            </el-form-item>
            <div class="grid grid-cols-2 gap-x-3">
              <el-form-item label="项目">
                <el-select
                  v-model="form.project_name"
                  filterable
                  clearable
                  placeholder="选择项目"
                  style="width: 100%"
                >
                  <el-option
                    v-for="p in projects"
                    :key="p.id"
                    :label="p.name"
                    :value="p.name"
                  />
                </el-select>
              </el-form-item>
              <el-form-item label="模块">
                <el-input v-model="form.module" placeholder="如：订单列表页" />
              </el-form-item>
            </div>
          </el-form>
        </section>

        <!-- 分级 -->
        <section class="rounded-lg border p-3 dark:border-gray-700">
          <div class="mb-2 text-xs font-semibold text-gray-500">分级</div>
          <el-form label-width="72px" size="small">
            <el-form-item label="严重程度">
              <el-radio-group v-model="form.severity">
                <el-radio-button
                  v-for="s in ['致命', '严重', '一般', '轻微']"
                  :key="s"
                  :value="s"
                >
                  {{ s }}
                </el-radio-button>
              </el-radio-group>
            </el-form-item>
            <el-form-item label="优先级">
              <el-radio-group v-model="form.priority">
                <el-radio-button
                  v-for="s in ['高', '中', '低']"
                  :key="s"
                  :value="s"
                >
                  {{ s }}
                </el-radio-button>
              </el-radio-group>
            </el-form-item>
          </el-form>
        </section>

        <!-- 人员 -->
        <section class="rounded-lg border p-3 dark:border-gray-700">
          <div class="mb-2 text-xs font-semibold text-gray-500">人员</div>
          <el-form label-width="72px" size="small">
            <div class="grid grid-cols-2 gap-x-3">
              <el-form-item label="提出人">
                <el-select
                  v-model="form.reporter"
                  filterable
                  allow-create
                  clearable
                  placeholder="选择或输入"
                  style="width: 100%"
                >
                  <el-option
                    v-for="u in users"
                    :key="u.id"
                    :label="u.name"
                    :value="u.name"
                  />
                </el-select>
              </el-form-item>
              <el-form-item label="处理人">
                <el-select
                  v-model="form.assignee"
                  filterable
                  allow-create
                  clearable
                  placeholder="指派给谁"
                  style="width: 100%"
                >
                  <el-option
                    v-for="u in users"
                    :key="u.id"
                    :label="u.name"
                    :value="u.name"
                  />
                </el-select>
              </el-form-item>
            </div>
          </el-form>
        </section>

        <!-- 流转 -->
        <section class="rounded-lg border p-3 dark:border-gray-700">
          <div class="mb-2 text-xs font-semibold text-gray-500">流转</div>
          <el-form label-width="72px" size="small">
            <div class="grid grid-cols-2 gap-x-3">
              <el-form-item label="状态">
                <el-select v-model="form.status" style="width: 100%">
                  <el-option v-for="s in FLOW" :key="s" :label="s" :value="s" />
                </el-select>
              </el-form-item>
              <el-form-item label="发现日期">
                <el-date-picker
                  v-model="form.found_date"
                  type="date"
                  value-format="YYYY-MM-DD"
                  style="width: 100%"
                />
              </el-form-item>
            </div>
          </el-form>
        </section>

        <!-- 描述与附件 -->
        <section class="rounded-lg border p-3 dark:border-gray-700">
          <div class="mb-2 text-xs font-semibold text-gray-500">描述与附件</div>
          <el-form label-width="72px" size="small">
            <el-form-item label="描述">
              <el-input
                v-model="form.desc"
                type="textarea"
                :rows="4"
                placeholder="复现步骤 / 预期结果 / 实际结果"
              />
            </el-form-item>
            <el-form-item label="修复说明">
              <el-input v-model="form.fix_note" type="textarea" :rows="2" />
            </el-form-item>
            <el-form-item label="回归结论">
              <el-input v-model="form.verify_note" type="textarea" :rows="2" />
            </el-form-item>

            <el-form-item label="截图">
              <div class="flex flex-wrap gap-2">
                <div
                  v-for="(img, i) in form.images"
                  :key="img.url"
                  class="relative h-16 w-16 overflow-hidden rounded border"
                >
                  <img :src="img.url" class="h-full w-full object-cover" />
                  <span
                    class="absolute right-0 top-0 cursor-pointer bg-black/60 px-1 text-[10px] text-white"
                    @click="removeAttachment('images', i)"
                    >×</span
                  >
                </div>
                <label
                  class="flex h-16 w-16 cursor-pointer items-center justify-center rounded border border-dashed text-xs text-gray-400 hover:border-primary"
                >
                  <input
                    type="file"
                    accept="image/*"
                    class="hidden"
                    @change="(e) => onPick(e, 'image')"
                  />
                  + 图片
                </label>
              </div>
              <div v-if="uploading" class="mt-1 text-xs text-gray-400">
                上传中…
              </div>
            </el-form-item>

            <el-form-item label="附件">
              <div class="w-full">
                <div
                  v-for="(f, i) in form.attachments"
                  :key="f.url"
                  class="mb-1 flex items-center gap-2 rounded border px-2 py-1 text-xs dark:border-gray-700"
                >
                  <a :href="f.url" target="_blank" class="truncate text-primary">{{
                    f.name
                  }}</a>
                  <span class="text-gray-400"
                    >{{ Math.round((f.size || 0) / 1024) }}KB</span
                  >
                  <span
                    class="ml-auto cursor-pointer text-red-500"
                    @click="removeAttachment('attachments', i)"
                    >删</span
                  >
                </div>
                <label
                  class="inline-flex cursor-pointer items-center rounded border border-dashed px-2 py-1 text-xs text-gray-400 hover:border-primary"
                >
                  <input
                    type="file"
                    class="hidden"
                    @change="(e) => onPick(e, 'file')"
                  />
                  + 上传附件（≤20MB）
                </label>
              </div>
            </el-form-item>
          </el-form>
        </section>
      </div>

      <template #footer>
        <el-button size="small" @click="drawer = false">取消</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">
          保存
        </el-button>
      </template>
    </el-drawer>
  </div>
</template>
