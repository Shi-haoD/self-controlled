<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { promptApi, type PromptItem } from '#/api/prompt';

const list = ref<PromptItem[]>([]);
const loading = ref(false);
const saving = ref(false);
const current = ref<string>('');
const draft = ref('');

const active = computed(() => list.value.find((i) => i.key === current.value));

async function load() {
  loading.value = true;
  try {
    const rows = await promptApi.list();
    list.value = rows || [];
    if (!current.value && list.value.length) select(list.value[0]!.key);
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

function select(key: string) {
  current.value = key;
  draft.value = list.value.find((i) => i.key === key)?.content || '';
}

async function save() {
  if (!current.value) return;
  if (!draft.value.trim()) return ElMessage.warning('内容不能为空');
  saving.value = true;
  try {
    await promptApi.save(current.value, draft.value);
    ElMessage.success('已保存');
    await load();
    select(current.value);
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function reset() {
  if (!current.value) return;
  try {
    await ElMessageBox.confirm('恢复成内置默认提示词？当前修改会丢失。', '确认', { type: 'warning' });
  } catch {
    return;
  }
  await promptApi.reset(current.value);
  ElMessage.success('已恢复默认');
  await load();
  select(current.value);
}

function fillDefault() {
  if (!active.value) return;
  draft.value = active.value.default;
}

onMounted(load);
</script>

<template>
  <div class="flex h-full min-h-0 gap-3 p-2">
    <!-- 左侧列表 -->
    <div class="flex w-[240px] shrink-0 flex-col rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
      <div class="flex items-center gap-2 border-b px-3 py-2 dark:border-gray-700">
        <span class="text-sm font-medium">提示词管理</span>
        <span class="ml-auto text-[11px] text-gray-400">{{ list.length }} 个</span>
      </div>
      <div v-loading="loading" class="min-h-0 flex-1 overflow-auto p-1.5">
        <div
          v-for="p in list"
          :key="p.key"
          class="mb-1 cursor-pointer rounded px-2 py-1.5 hover:bg-blue-50 dark:hover:bg-gray-800"
          :class="current === p.key ? 'bg-blue-50 dark:bg-gray-800' : ''"
          @click="select(p.key)"
        >
          <div class="flex items-center gap-1">
            <span class="text-xs font-medium" :class="current === p.key ? 'text-blue-600' : ''">{{ p.name }}</span>
            <el-tag v-if="p.custom" size="small" type="warning">已改</el-tag>
          </div>
          <div class="truncate text-[11px] text-gray-400">{{ p.desc }}</div>
        </div>
      </div>
    </div>

    <!-- 右侧编辑 -->
    <div class="flex min-w-0 flex-1 flex-col rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
      <div class="flex flex-wrap items-center gap-2 border-b px-3 py-2 dark:border-gray-700">
        <span class="text-sm font-medium">{{ active?.name || '请选择提示词' }}</span>
        <el-tag v-if="active?.custom" size="small" type="warning">已自定义</el-tag>
        <el-tag v-else size="small" type="info">使用默认</el-tag>
        <span v-if="active?.updateTime" class="text-[11px] text-gray-400">更新于 {{ active.updateTime }}</span>
        <div class="ml-auto flex gap-1.5">
          <el-button size="small" @click="fillDefault">填入默认内容</el-button>
          <el-button size="small" :disabled="!active?.custom" @click="reset">恢复默认</el-button>
          <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
        </div>
      </div>

      <div v-if="active" class="flex min-h-0 flex-1 flex-col gap-2 p-3">
        <div class="rounded bg-gray-50 px-2 py-1 text-[11px] text-gray-500 dark:bg-gray-800">
          {{ active.desc }} · 变量会在生成时自动拼接（记录数据、统计区间、额外要求）
        </div>
        <el-input
          v-model="draft"
          type="textarea"
          resize="none"
          class="min-h-0 flex-1"
          :rows="20"
          placeholder="提示词内容"
          style="height: 100%"
        />
        <div class="flex items-center gap-3 text-[11px] text-gray-400">
          <span>当前 {{ draft.length }} 字</span>
          <span>默认 {{ active.default.length }} 字</span>
          <span v-if="draft !== active.content" class="text-amber-600">有未保存的修改</span>
        </div>
      </div>
      <div v-else class="flex flex-1 items-center justify-center text-sm text-gray-400">左侧选择一条提示词</div>
    </div>
  </div>
</template>
