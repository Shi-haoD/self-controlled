<script lang="ts" setup>
/**
 * 工作记录 · 配置项（数据字典）
 * 左边字典，右边字典项；每一项可以设置填充色 / 文字色，表格里按颜色渲染
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { bizApi } from '#/api/biz';

const dicts = ref<any[]>([]);
const currentCode = ref('');
const items = ref<any[]>([]);
const loading = ref(false);
const newDict = reactive({ name: '', code: '', remark: '' });
const editItem = ref<any>(null);
const dialogVisible = ref(false);
const form = reactive<any>({
  label: '',
  value: '',
  sort: 0,
  status: 1,
  bg_color: '',
  fg_color: '',
  remark: '',
});

const currentDict = computed(() => dicts.value.find((d) => d.code === currentCode.value));

const palette = [
  '#EEF6FF', '#E3F2FD', '#E8F5E9', '#FFF7E6', '#FFF1E6',
  '#FDE2E1', '#F3E5F5', '#E8EAF6', '#F5F5F5', '#FFEBEE',
];

async function loadDicts() {
  dicts.value = (await bizApi.dicts()) as any;
  if (!currentCode.value && dicts.value.length) currentCode.value = dicts.value[0]!.code;
  if (currentCode.value) await loadItems();
}

async function loadItems() {
  if (!currentCode.value) return;
  loading.value = true;
  try {
    items.value = (await bizApi.dictItems(currentCode.value)) as any;
  } finally {
    loading.value = false;
  }
}

async function selectDict(code: string) {
  currentCode.value = code;
  await loadItems();
}

async function addDict() {
  if (!newDict.name || !newDict.code) return ElMessage.warning('请填写名称和编码');
  try {
    await bizApi.createDict({ ...newDict });
    ElMessage.success('已新增字典');
    newDict.name = '';
    newDict.code = '';
    newDict.remark = '';
    await loadDicts();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '新增失败');
  }
}

async function removeDict(d: any) {
  try {
    await ElMessageBox.confirm(`确定删除字典「${d.name}」？`, '删除确认', { type: 'warning' });
  } catch {
    return;
  }
  await bizApi.deleteDict(d.id);
  ElMessage.success('已删除');
  currentCode.value = '';
  await loadDicts();
}

function openAdd() {
  editItem.value = null;
  Object.assign(form, {
    label: '',
    value: '',
    sort: (items.value.length + 1) * 10,
    status: 1,
    bg_color: '',
    fg_color: '',
    remark: '',
  });
  dialogVisible.value = true;
}

function openEdit(item: any) {
  editItem.value = item;
  Object.assign(form, {
    label: item.label,
    value: item.value,
    sort: item.sort ?? 0,
    status: item.status ?? 1,
    bg_color: item.bg_color || '',
    fg_color: item.fg_color || '',
    remark: item.remark || '',
  });
  dialogVisible.value = true;
}

async function saveItem() {
  if (!form.label) return ElMessage.warning('请填写显示文本');
  const body = {
    dict_code: currentCode.value,
    label: form.label,
    value: form.value || form.label,
    sort: Number(form.sort) || 0,
    status: Number(form.status) || 1,
    bg_color: form.bg_color || null,
    fg_color: form.fg_color || null,
    remark: form.remark || null,
  };
  try {
    if (editItem.value) {
      await bizApi.updateDictItem(editItem.value.id, body);
    } else {
      await bizApi.createDictItem(body);
    }
    ElMessage.success('已保存');
    dialogVisible.value = false;
    await loadItems();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  }
}

async function removeItem(item: any) {
  try {
    await ElMessageBox.confirm(`确定删除「${item.label}」？`, '删除确认', { type: 'warning' });
  } catch {
    return;
  }
  await bizApi.deleteDictItem(item.id);
  ElMessage.success('已删除');
  await loadItems();
}

/** 一键给当前字典铺一套常用配色 */
async function applyPalette() {
  if (!items.value.length) return;
  const colors = [
    { bg: '#EEF6FF', fg: '#1D4ED8' },
    { bg: '#E8F5E9', fg: '#15803D' },
    { bg: '#FFF7E6', fg: '#B45309' },
    { bg: '#FDE2E1', fg: '#B91C1C' },
    { bg: '#F3E5F5', fg: '#7E22CE' },
    { bg: '#F5F5F5', fg: '#374151' },
  ];
  let i = 0;
  for (const it of items.value) {
    const c = colors[i % colors.length]!;
    try {
      await bizApi.updateDictItem(it.id, { bg_color: c.bg, fg_color: c.fg });
    } catch {
      /* 跳过 */
    }
    i += 1;
  }
  ElMessage.success('已套用配色');
  await loadItems();
}

onMounted(loadDicts);
</script>

<template>
  <div class="flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-sm font-medium">配置项</span>
      <span class="text-xs text-gray-400">
        工作记录 / 项目 / 计划 各页面下拉的内容都在这里配，可设置填充色和文字色
      </span>
      <div class="ml-auto flex gap-2">
        <el-button size="small" @click="applyPalette">一键配色</el-button>
        <el-button size="small" type="primary" @click="openAdd">+ 新增字典项</el-button>
      </div>
    </div>

    <div class="flex min-h-0 w-full flex-1 gap-2">
      <!-- 字典列表 -->
      <div class="flex w-64 shrink-0 flex-col gap-2">
        <div class="rounded-lg border bg-white p-2 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-1 text-xs text-gray-400">新增字典</div>
          <el-input v-model="newDict.name" size="small" placeholder="名称，如 工作类型" class="mb-1" />
          <el-input v-model="newDict.code" size="small" placeholder="编码，如 work_type" class="mb-1" />
          <el-button size="small" class="w-full" @click="addDict">新增</el-button>
        </div>
        <div class="min-h-0 flex-1 overflow-auto rounded-lg border bg-white p-1 dark:border-gray-700 dark:bg-gray-900">
          <div
            v-for="d in dicts"
            :key="d.code"
            class="group mb-1 flex cursor-pointer items-center gap-2 rounded-md px-2 py-2 text-sm hover:bg-gray-100 dark:hover:bg-gray-800"
            :class="currentCode === d.code ? 'bg-blue-50 font-medium text-primary dark:bg-gray-800' : ''"
            @click="selectDict(d.code)"
          >
            <span class="flex-1 truncate">{{ d.name }}</span>
            <span class="text-xs text-gray-400">{{ d.code }}</span>
            <span class="hidden text-xs text-red-500 group-hover:inline" @click.stop="removeDict(d)">
              删
            </span>
          </div>
        </div>
      </div>

      <!-- 字典项 -->
      <div v-loading="loading" class="min-w-0 flex-1 overflow-auto rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
        <div class="border-b px-3 py-2 text-xs text-gray-400 dark:border-gray-800">
          {{ currentDict?.name || '-' }} · {{ items.length }} 项 · 颜色会用在表格单元格上
        </div>
        <table class="w-full border-collapse text-sm">
          <thead class="bg-gray-50 text-xs text-gray-500 dark:bg-gray-800">
            <tr>
              <th class="w-16 border-b px-2 py-2 font-normal">排序</th>
              <th class="border-b px-2 py-2 text-left font-normal">显示文本</th>
              <th class="border-b px-2 py-2 text-left font-normal">值</th>
              <th class="w-40 border-b px-2 py-2 text-left font-normal">效果预览</th>
              <th class="w-24 border-b px-2 py-2 font-normal">状态</th>
              <th class="w-32 border-b px-2 py-2 text-right font-normal">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="it in items" :key="it.id" class="hover:bg-gray-50 dark:hover:bg-gray-800">
              <td class="border-b px-2 py-1 text-center text-xs text-gray-400 dark:border-gray-800">
                {{ it.sort }}
              </td>
              <td class="border-b px-2 py-1 dark:border-gray-800">{{ it.label }}</td>
              <td class="border-b px-2 py-1 text-xs text-gray-500 dark:border-gray-800">{{ it.value }}</td>
              <td class="border-b px-2 py-1 dark:border-gray-800">
                <span
                  class="inline-block min-w-[64px] rounded px-2 py-0.5 text-xs"
                  :style="{
                    backgroundColor: it.bg_color || '#f3f4f6',
                    color: it.fg_color || '#374151',
                  }"
                >
                  {{ it.label }}
                </span>
              </td>
              <td class="border-b px-2 py-1 text-center text-xs dark:border-gray-800">
                <span :class="it.status ? 'text-green-600' : 'text-gray-400'">
                  {{ it.status ? '启用' : '停用' }}
                </span>
              </td>
              <td class="border-b px-2 py-1 text-right dark:border-gray-800">
                <el-button link type="primary" size="small" @click="openEdit(it)">编辑</el-button>
                <el-button link type="danger" size="small" @click="removeItem(it)">删除</el-button>
              </td>
            </tr>
            <tr v-if="!items.length">
              <td colspan="6" class="py-16 text-center text-xs text-gray-400">
                这个字典还没有项，点右上角新增
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 编辑弹窗 -->
    <el-dialog draggable
      v-model="dialogVisible"
      :title="editItem ? '编辑字典项' : '新增字典项'"
      width="520px"
      append-to-body
    >
      <el-form label-width="88px" size="small">
        <el-form-item label="显示文本" required>
          <el-input v-model="form.label" placeholder="如：简单" />
        </el-form-item>
        <el-form-item label="值">
          <el-input v-model="form.value" placeholder="留空则与显示文本相同" />
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="form.sort" :min="0" />
        </el-form-item>
        <el-form-item label="填充色">
          <div class="flex items-center gap-2">
            <el-color-picker v-model="form.bg_color" />
            <div class="flex flex-wrap gap-1">
              <span
                v-for="c in palette"
                :key="c"
                class="h-5 w-5 cursor-pointer rounded border"
                :style="{ backgroundColor: c }"
                @click="form.bg_color = c"
              ></span>
            </div>
          </div>
        </el-form-item>
        <el-form-item label="文字色">
          <div class="flex items-center gap-2">
            <el-color-picker v-model="form.fg_color" />
            <span class="text-xs text-gray-400">留空用默认黑色</span>
          </div>
        </el-form-item>
        <el-form-item label="预览">
          <span
            class="inline-block rounded px-3 py-1 text-sm"
            :style="{
              backgroundColor: form.bg_color || '#f3f4f6',
              color: form.fg_color || '#374151',
            }"
          >
            {{ form.label || '示例文本' }}
          </span>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dialogVisible = false">取消</el-button>
        <el-button size="small" type="primary" @click="saveItem">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
