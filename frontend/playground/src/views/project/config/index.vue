<script lang="ts" setup>
import { onMounted, reactive, ref } from 'vue';

import { message, Modal } from 'ant-design-vue';

import { bizApi } from '#/api/biz';

const dicts = ref<any[]>([]);
const current = ref<any>(null);
const items = ref<any[]>([]);
const newDict = reactive({ name: '', code: '', remark: '' });
const newItem = reactive({ label: '', value: '', sort: 0 });

async function loadDicts() {
  dicts.value = await bizApi.dicts();
  if (!current.value && dicts.value.length) selectDict(dicts.value[0]);
}

async function selectDict(d: any) {
  current.value = d;
  items.value = await bizApi.dictItems(d.code);
}

async function addDict() {
  if (!newDict.name || !newDict.code) return message.warning('请填写名称和编码');
  try {
    await bizApi.createDict({ ...newDict });
    message.success('已新增');
    newDict.name = '';
    newDict.code = '';
    newDict.remark = '';
    await loadDicts();
  } catch (e: any) {
    message.error(e?.message || '新增失败');
  }
}

function removeDict(d: any) {
  Modal.confirm({
    title: '删除字典',
    content: `删除「${d.name}」会同时删除其下所有选项，确定？`,
    onOk: async () => {
      await bizApi.deleteDict(d.id);
      current.value = null;
      await loadDicts();
    },
  });
}

async function addItem() {
  if (!current.value) return message.warning('请先选择左侧字典');
  if (!newItem.label) return message.warning('请填写显示文本');
  await bizApi.createDictItem({
    dict_code: current.value.code,
    label: newItem.label,
    value: newItem.value || newItem.label,
    sort: newItem.sort,
  });
  newItem.label = '';
  newItem.value = '';
  newItem.sort = 0;
  await selectDict(current.value);
  await loadDicts();
}

async function saveItem(row: any) {
  await bizApi.updateDictItem(row.id, {
    label: row.label,
    value: row.value,
    sort: row.sort,
    status: row.status,
  });
  message.success('已保存');
}

async function removeItem(row: any) {
  await bizApi.deleteDictItem(row.id);
  await selectDict(current.value);
  await loadDicts();
}

onMounted(loadDicts);
</script>

<template>
  <div class="flex h-full gap-3 p-3">
    <!-- 字典类型 -->
    <div class="flex w-72 shrink-0 flex-col rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
      <div class="border-b p-3 text-sm font-medium dark:border-gray-700">配置项（字典）</div>
      <div class="flex-1 overflow-auto p-2">
        <div
          v-for="d in dicts"
          :key="d.id"
          class="group mb-1 cursor-pointer rounded px-2 py-2 text-xs hover:bg-gray-100 dark:hover:bg-gray-800"
          :class="current?.id === d.id ? 'bg-gray-100 dark:bg-gray-800' : ''"
          @click="selectDict(d)"
        >
          <div class="flex items-center justify-between">
            <span class="text-sm">{{ d.name }}</span>
            <span class="hidden text-red-500 group-hover:inline" @click.stop="removeDict(d)">
              删除
            </span>
          </div>
          <div class="mt-0.5 text-gray-400">{{ d.code }} · {{ d.itemCount }} 项</div>
        </div>
        <div v-if="!dicts.length" class="p-3 text-center text-xs text-gray-400">
          暂无字典
        </div>
      </div>
      <div class="space-y-1 border-t p-2 dark:border-gray-700">
        <input
          v-model="newDict.name"
          class="w-full rounded border bg-transparent px-2 py-1 text-xs dark:border-gray-600"
          placeholder="字典名称，如 工作类型"
        />
        <input
          v-model="newDict.code"
          class="w-full rounded border bg-transparent px-2 py-1 text-xs dark:border-gray-600"
          placeholder="编码，如 work_type"
        />
        <button class="w-full rounded bg-primary px-2 py-1 text-xs text-white" @click="addDict">
          + 新增字典
        </button>
      </div>
    </div>

    <!-- 字典项 -->
    <div class="flex min-w-0 flex-1 flex-col rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
      <div class="flex items-center justify-between border-b p-3 dark:border-gray-700">
        <span class="text-sm font-medium">
          {{ current ? `${current.name}（${current.code}）` : '请选择左侧字典' }}
        </span>
        <span class="text-xs text-gray-400">这些选项会作为各页面的下拉候选</span>
      </div>

      <div class="min-h-0 flex-1 overflow-auto p-3">
        <table class="w-full text-xs">
          <thead class="text-left text-gray-500">
            <tr>
              <th class="py-2">显示文本</th>
              <th>值</th>
              <th>排序</th>
              <th>状态</th>
              <th class="text-right">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in items" :key="row.id" class="border-t dark:border-gray-800">
              <td class="py-1.5">
                <input
                  v-model="row.label"
                  class="w-full rounded border bg-transparent px-1 py-0.5 dark:border-gray-600"
                />
              </td>
              <td>
                <input
                  v-model="row.value"
                  class="w-full rounded border bg-transparent px-1 py-0.5 dark:border-gray-600"
                />
              </td>
              <td class="w-16">
                <input
                  v-model.number="row.sort"
                  type="number"
                  class="w-full rounded border bg-transparent px-1 py-0.5 dark:border-gray-600"
                />
              </td>
              <td class="w-16">
                <input
                  v-model.number="row.status"
                  type="number"
                  class="w-full rounded border bg-transparent px-1 py-0.5 dark:border-gray-600"
                />
              </td>
              <td class="whitespace-nowrap text-right">
                <button class="text-blue-600" @click="saveItem(row)">保存</button>
                <button class="ml-2 text-red-500" @click="removeItem(row)">删除</button>
              </td>
            </tr>
            <tr v-if="!items.length">
              <td colspan="5" class="py-8 text-center text-gray-400">暂无选项</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="flex gap-2 border-t p-2 dark:border-gray-700">
        <input
          v-model="newItem.label"
          class="flex-1 rounded border bg-transparent px-2 py-1 text-xs dark:border-gray-600"
          placeholder="显示文本"
        />
        <input
          v-model="newItem.value"
          class="flex-1 rounded border bg-transparent px-2 py-1 text-xs dark:border-gray-600"
          placeholder="值（留空同文本）"
        />
        <button class="rounded bg-primary px-3 py-1 text-xs text-white" @click="addItem">
          + 新增选项
        </button>
      </div>
    </div>
  </div>
</template>
