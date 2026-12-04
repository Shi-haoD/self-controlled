<script lang="ts" setup>
/**
 * 项目管理 · 项目链接
 * 单纯记录项目的链接地址（线上 / 测试 / svn），与「项目信息」的项目不做关联
 */
import { onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';

type Link = {
  id: number;
  name: string;
  online_url: string;
  test_url: string;
  svn_url: string;
  remark: string;
  update_time?: string | null;
};

const rows = ref<Link[]>([]);
const loading = ref(false);
const keyword = ref('');
const dialog = ref(false);
const saving = ref(false);
const importing = ref(false);
const form = reactive<any>({ id: null, name: '', online_url: '', test_url: '', svn_url: '', remark: '' });

async function load() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/project/links', { params: { keyword: keyword.value || undefined } });
    rows.value = res || [];
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

function openCreate() {
  Object.assign(form, { id: null, name: '', online_url: '', test_url: '', svn_url: '', remark: '' });
  dialog.value = true;
}

function openEdit(r: Link) {
  Object.assign(form, { ...r });
  dialog.value = true;
}

async function save() {
  if (!form.name) return ElMessage.warning('项目名称必填');
  saving.value = true;
  try {
    const body = {
      name: form.name,
      online_url: form.online_url,
      test_url: form.test_url,
      svn_url: form.svn_url,
      remark: form.remark,
    };
    if (form.id) await requestClient.put(`/project/links/${form.id}`, body);
    else await requestClient.post('/project/links', body);
    ElMessage.success('已保存');
    dialog.value = false;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function removeRow(r: Link) {
  try {
    await ElMessageBox.confirm(`删除「${r.name}」的链接记录？`, '确认', { type: 'warning' });
  } catch {
    return;
  }
  try {
    await requestClient.delete(`/project/links/${r.id}`);
    ElMessage.success('已删除');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

async function importFromInfo() {
  importing.value = true;
  try {
    const res: any = await requestClient.post('/project/links/import', { overwrite: false });
    ElMessage.success(res?.message || '导入完成');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '导入失败');
  } finally {
    importing.value = false;
  }
}

function openUrl(u: string) {
  if (!u) return;
  window.open(u.startsWith('http') ? u : `http://${u}`, '_blank');
}

onMounted(load);
</script>

<template>
  <div class="flex h-full min-h-0 w-full flex-col gap-2">
    <div class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900">
      <span class="text-sm font-medium">项目链接</span>
      <span class="text-xs text-gray-400">共 {{ rows.length }} 条</span>
      <el-input v-model="keyword" placeholder="搜索名称 / 地址 / 备注" clearable size="small" style="width: 220px" @keyup.enter="load" />
      <el-button size="small" @click="load">查询</el-button>
      <div class="ml-auto flex gap-2">
        <el-button size="small" :loading="importing" @click="importFromInfo">从项目信息导入</el-button>
        <el-button size="small" type="primary" @click="openCreate">+ 新增</el-button>
      </div>
    </div>

    <div class="min-h-0 flex-1 overflow-auto rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
      <table class="w-full table-fixed text-sm">
        <colgroup>
          <col style="width: 210px" />
          <col style="width: 300px" />
          <col style="width: 240px" />
          <col style="width: 320px" />
          <col />
          <col style="width: 96px" />
        </colgroup>
        <thead class="sticky top-0 z-10 bg-gray-50 text-xs text-gray-500 dark:bg-gray-800">
          <tr>
            <th class="w-56 border-b px-3 py-2 text-left font-normal">项目名称</th>
            <th class="border-b px-3 py-2 text-left font-normal">线上地址</th>
            <th class="border-b px-3 py-2 text-left font-normal">测试地址</th>
            <th class="border-b px-3 py-2 text-left font-normal">svn 地址</th>
            <th class="border-b px-3 py-2 text-left font-normal">备注</th>
            <th class="sticky right-0 z-20 w-28 border-b bg-gray-50 px-3 py-2 text-right font-normal dark:bg-gray-800">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id" class="hover:bg-gray-50 dark:hover:bg-gray-800">
            <td class="truncate border-b px-3 py-2 font-medium dark:border-gray-800" :title="r.name">{{ r.name }}</td>
            <td class="truncate border-b px-3 py-2 text-xs dark:border-gray-800">
              <a v-if="r.online_url" class="block truncate text-blue-600 hover:underline" :href="r.online_url.startsWith('http') ? r.online_url : 'http://' + r.online_url" target="_blank" rel="noreferrer">{{ r.online_url }}</a>
              <span v-else class="text-gray-300">-</span>
            </td>
            <td class="border-b px-3 py-2 text-xs dark:border-gray-800">
              <a v-if="r.test_url" class="block truncate text-emerald-600 hover:underline" :href="r.test_url.startsWith('http') ? r.test_url : 'http://' + r.test_url" target="_blank" rel="noreferrer">{{ r.test_url }}</a>
              <span v-else class="text-gray-300">-</span>
            </td>
            <td class="border-b px-3 py-2 text-xs dark:border-gray-800">
              <span v-if="r.svn_url" class="block truncate font-mono text-gray-600" :title="r.svn_url">{{ r.svn_url }}</span>
              <span v-else class="text-gray-300">-</span>
            </td>
            <td class="border-b px-3 py-2 text-xs text-gray-500 dark:border-gray-800">
              <div class="truncate" :title="r.remark">{{ r.remark || '-' }}</div>
            </td>
            <td class="sticky right-0 z-10 border-b bg-white px-3 py-2 text-right dark:border-gray-800 dark:bg-gray-900">
              <el-button link size="small" @click="openEdit(r)">编辑</el-button>
              <el-button link size="small" type="danger" @click="removeRow(r)">删除</el-button>
            </td>
          </tr>
          <tr v-if="!rows.length">
            <td colspan="6" class="py-16 text-center text-xs text-gray-400">
              {{ loading ? '加载中…' : '还没有记录，点「从项目信息导入」或「+ 新增」' }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <el-dialog v-model="dialog" :title="form.id ? '编辑项目链接' : '新增项目链接'" width="640px" draggable append-to-body>
      <el-form label-width="90px" size="small">
        <el-form-item label="项目名称" required>
          <el-input v-model="form.name" placeholder="项目名称" />
        </el-form-item>
        <el-form-item label="线上地址">
          <el-input v-model="form.online_url" placeholder="https://..." />
        </el-form-item>
        <el-form-item label="测试地址">
          <el-input v-model="form.test_url" placeholder="http://10.0.0.x:8080/..." />
        </el-form-item>
        <el-form-item label="svn 地址">
          <el-input v-model="form.svn_url" placeholder="http://svn... 或 https://git..." />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" placeholder="补充说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dialog = false">取消</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
