<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { useRouter } from 'vue-router';

import { ElMessage, ElMessageBox } from 'element-plus';

import { screenApi } from '#/api/screen';

const props = withDefaults(defineProps<{ kind?: 'report' | 'screen' }>(), { kind: 'screen' });

const router = useRouter();
const loading = ref(false);
const rows = ref<any[]>([]);
const kw = ref('');
const loadError = ref('');

const label = computed(() => (props.kind === 'report' ? '报表' : '大屏'));
const total = computed(() => rows.value.length);
const filtered = computed(() =>
  kw.value.trim() ? rows.value.filter((r) => (r.name || '').includes(kw.value.trim())) : rows.value,
);

async function load() {
  loading.value = true;
  loadError.value = '';
  try {
    const res: any = await screenApi.list(props.kind);
    rows.value = Array.isArray(res) ? res : res?.items || [];
  } catch (e: any) {
    rows.value = [];
    loadError.value = e?.response?.data?.message || e?.message || '加载失败，请稍后重试';
    ElMessage.error(loadError.value);
  } finally {
    loading.value = false;
  }
}

function create() {
  router.push(props.kind === 'report' ? '/custom/report/edit/0' : '/custom/screen/edit/0');
}

function edit(r: any) {
  router.push(props.kind === 'report' ? `/custom/report/edit/${r.id}` : `/custom/screen/edit/${r.id}`);
}

function preview(r: any) {
  window.open(`/#/custom/view/${r.id}`, '_blank');
}

async function duplicate(r: any) {
  try {
    const detail: any = await screenApi.detail(r.id);
    await screenApi.create({
      name: `${detail.name} 副本`,
      kind: detail.kind,
      width: detail.width,
      height: detail.height,
      spec: detail.spec,
    });
    ElMessage.success('已复制');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.message || '复制失败');
  }
}

async function remove(r: any) {
  try {
    await ElMessageBox.confirm(
      `确定删除「${r.name}」？该操作会一并移除关联的左侧菜单，并永久删除该页面的全部版本历史与 AI 草稿，且不可恢复。`,
      '确认删除',
      {
        type: 'warning',
        confirmButtonText: '确认删除',
        cancelButtonText: '取消',
      },
    );
  } catch {
    return;
  }
  try {
    await screenApi.remove(r.id);
    ElMessage.success('已删除');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '删除失败');
  }
}

function versionLabel(r: any): string {
  const version = Number(r?.version) || 0;
  return version > 0 ? `v${version}` : '未建版本';
}

onMounted(load);
</script>

<template>
  <div class="flex h-full min-h-0 w-full flex-col gap-2 p-3">
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-sm font-medium">自定义{{ label }}</span>
      <el-tag size="small" type="info">共 {{ total }} 个</el-tag>
      <el-input v-model="kw" size="small" placeholder="搜索名称" clearable style="width: 200px" />
      <div class="ml-auto flex gap-1.5">
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
        <el-button size="small" type="primary" @click="create">+ 新建{{ label }}</el-button>
      </div>
    </div>

    <div v-loading="loading" class="min-h-0 flex-1 overflow-auto">
      <div v-if="loadError" class="flex flex-col items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-10 text-sm text-red-600 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-300">
        <span>加载自定义{{ label }}失败：{{ loadError }}</span>
        <el-button size="small" @click="load">重试</el-button>
      </div>
      <div v-else-if="filtered.length" class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        <div
          v-for="r in filtered"
          :key="r.id"
          class="group overflow-hidden rounded-lg border bg-white transition hover:border-primary hover:shadow dark:border-gray-700 dark:bg-gray-900"
        >
          <div
            class="relative h-[130px] cursor-pointer"
            :style="{
              background:
                r.spec?.theme === 'light'
                  ? '#F8FAFC'
                  : 'linear-gradient(150deg,#0B1220,#16233F 55%,#0B1220)',
            }"
            @click="edit(r)"
          >
            <div class="absolute inset-0 flex items-center justify-center text-xs text-white/40">
              {{ (r.spec?.widgets || []).length }} 个组件 · {{ r.width }}×{{ r.height }}
            </div>
            <el-tag v-if="r.menu_id" size="small" class="!absolute top-1 left-1" type="success">已挂菜单</el-tag>
            <el-tag size="small" class="!absolute top-1 right-1" :type="r.kind === 'screen' ? 'primary' : 'warning'">
              {{ r.kind === 'screen' ? '大屏' : '报表' }}
            </el-tag>
          </div>
          <div class="flex items-center gap-1 px-2 py-1.5">
            <div class="min-w-0 flex-1">
              <div class="truncate text-xs font-medium">{{ r.name }}</div>
              <div class="truncate text-[10px] text-gray-400">
                {{ versionLabel(r) }} · {{ r.update_time || r.create_time || '' }}
              </div>
            </div>
            <el-button link size="small" @click="preview(r)">预览</el-button>
            <el-button v-if="r.canEdit !== false" link size="small" @click="edit(r)">编辑</el-button>
            <el-button link size="small" @click="duplicate(r)">复制</el-button>
            <el-button v-if="r.canEdit !== false" link size="small" type="danger" @click="remove(r)">删除</el-button>
          </div>
        </div>
      </div>
      <div v-else-if="!loading" class="flex h-[240px] flex-col items-center justify-center gap-2 text-sm text-gray-400">
        <template v-if="kw.trim()">
          <span>没有名称包含「{{ kw.trim() }}」的自定义{{ label }}</span>
          <el-button size="small" @click="kw = ''">清空搜索</el-button>
        </template>
        <template v-else>
          <span>还没有自定义{{ label }}</span>
          <span class="text-xs text-gray-400">点右上角「新建{{ label }}」开始；有编辑权限的用户可以看到自己创建或可共享的页面</span>
        </template>
      </div>
    </div>
  </div>
</template>
