<script lang="ts" setup>
/**
 * 系统管理 · 菜单管理
 * 支持增删改查、权限编码、状态开关、排序；可把前端真实路由树导入数据库
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { useRouter } from 'vue-router';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';

const router = useRouter();
const loading = ref(false);
const rows = ref<any[]>([]);
const total = ref(0);
const keyword = ref('');

const dialogVisible = ref(false);
const saving = ref(false);
const isEdit = ref(false);
const form = reactive<any>({
  id: null,
  pid: null,
  name: '',
  path: '',
  component: '',
  icon: '',
  type: 'menu',
  status: 1,
  sort_order: 10,
  auth_code: '',
  title: '',
});

const TYPE_OPTIONS = [
  { label: '目录', value: 'catalog' },
  { label: '菜单', value: 'menu' },
  { label: '按钮', value: 'button' },
  { label: '外链', value: 'link' },
  { label: '内嵌', value: 'embedded' },
];

const filtered = computed(() => {
  const k = keyword.value.trim().toLowerCase();
  if (!k) return rows.value;
  return rows.value.filter(
    (r) =>
      String(r.name || '').toLowerCase().includes(k) ||
      String(r.path || '').toLowerCase().includes(k) ||
      String(r.auth_code || '').toLowerCase().includes(k),
  );
});

/** 父级候选：目录 + 菜单，排除自己与自己的子孙 */
const parentOptions = computed(() => {
  const banned = new Set<number>();
  if (isEdit.value && form.id) {
    banned.add(form.id);
    let changed = true;
    while (changed) {
      changed = false;
      for (const r of rows.value) {
        if (r.pid && banned.has(r.pid) && !banned.has(r.id)) {
          banned.add(r.id);
          changed = true;
        }
      }
    }
  }
  return rows.value
    .filter((r) => !banned.has(r.id))
    .filter((r) => ['catalog', 'menu'].includes(String(r.type || 'menu')))
    .map((r) => ({
      id: r.id,
      label: `${r.pid ? '　└ ' : ''}${r.name}${r.path ? `（${r.path}）` : ''}`,
    }));
});

async function load() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/admin/menus', {
      params: { page: 1, pageSize: 800 },
    });
    const list = res?.items || [];
    const childrenOf = new Map<any, any[]>();
    for (const r of list) {
      const key = r.pid ?? 0;
      if (!childrenOf.has(key)) childrenOf.set(key, []);
      childrenOf.get(key)!.push(r);
    }
    for (const arr of childrenOf.values()) {
      arr.sort((a, b) => Number(a.sort_order || 0) - Number(b.sort_order || 0));
    }
    const flat: any[] = [];
    const walk = (pid: any, depth: number) => {
      for (const node of childrenOf.get(pid) || []) {
        flat.push({ ...node, _depth: depth });
        walk(node.id, depth + 1);
      }
    };
    walk(0, 0);
    rows.value = flat.length ? flat : list.map((r: any) => ({ ...r, _depth: 0 }));
    total.value = res?.total || rows.value.length;
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

/** 有些路由 title 是 i18n key，兜底显示 */
const TITLE_MAP: Record<string, string> = {
  'page.dashboard.title': '概览',
  'page.dashboard.analytics': '分析页',
  'page.dashboard.workspace': '工作台',
  'page.auth.profile': '个人中心',
};

function titleOf(meta: any): string {
  const raw = String(meta?.title ?? '');
  return TITLE_MAP[raw] || raw;
}

function openCreate() {
  isEdit.value = false;
  Object.assign(form, {
    id: null,
    pid: null,
    name: '',
    path: '',
    component: '',
    icon: '',
    type: 'menu',
    status: 1,
    sort_order: (rows.value.length + 1) * 10,
    auth_code: '',
    title: '',
  });
  dialogVisible.value = true;
}

function openEdit(row: any) {
  isEdit.value = true;
  Object.assign(form, {
    id: row.id,
    pid: row.pid ?? null,
    name: row.name || '',
    path: row.path || '',
    component: row.component || '',
    icon: row.icon || '',
    type: row.type || 'menu',
    status: Number(row.status ?? 1),
    sort_order: Number(row.sort_order ?? 0),
    auth_code: row.auth_code || '',
    title: titleOf(row.meta) || row.name || '',
  });
  dialogVisible.value = true;
}

async function save() {
  if (!form.name?.trim()) {
    ElMessage.warning('请填写菜单名称');
    return;
  }
  saving.value = true;
  const payload: any = {
    pid: form.pid || null,
    name: form.name.trim(),
    path: (form.path || '').trim() || null,
    component: (form.component || '').trim() || null,
    icon: (form.icon || '').trim() || null,
    type: form.type,
    status: Number(form.status),
    sort_order: Number(form.sort_order || 0),
    auth_code: (form.auth_code || '').trim() || null,
    meta: { title: (form.title || form.name).trim(), icon: form.icon || undefined },
  };
  try {
    if (isEdit.value) {
      await requestClient.put(`/admin/menus/${form.id}`, payload);
      ElMessage.success('已保存');
    } else {
      await requestClient.post('/admin/menus', payload);
      ElMessage.success('已新增');
    }
    dialogVisible.value = false;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function toggleStatus(row: any, val: any) {
  const status = val ? 1 : 0;
  try {
    await requestClient.put(`/admin/menus/${row.id}`, { status });
    row.status = status;
    ElMessage.success(status ? '已启用' : '已停用');
  } catch (e: any) {
    row.status = status ? 0 : 1;
    ElMessage.error(e?.response?.data?.message || '状态修改失败');
  }
}

async function remove(row: any) {
  try {
    await ElMessageBox.confirm(`删除菜单「${row.name}」？子菜单不会被自动删除。`, '删除确认', {
      type: 'warning',
    });
  } catch {
    return;
  }
  try {
    await requestClient.delete(`/admin/menus/${row.id}`);
    ElMessage.success('已删除');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

/** 把当前前端路由树同步到数据库 */
async function syncFromRoutes() {
  try {
    await ElMessageBox.confirm(
      '会用当前前端路由重建菜单数据（覆盖现有菜单表），确定吗？',
      '导入当前菜单',
      { type: 'warning' },
    );
  } catch {
    return;
  }
  loading.value = true;
  try {
    const routes = router.getRoutes();
    const items: any[] = [];
    const byPath = new Map<string, any>();

    const tops = routes
      .filter((r) => r.path.split('/').filter(Boolean).length === 1)
      .filter((r) => r.meta?.title && !r.meta?.hideInMenu)
      .filter((r) => !String(r.meta?.title).startsWith('page.'))
      .sort((a, b) => Number(a.meta?.order ?? 999) - Number(b.meta?.order ?? 999));

    for (const top of tops) {
      const node = {
        path: top.path,
        name: String(top.name || top.path),
        title: titleOf(top.meta),
        icon: String(top.meta?.icon || ''),
        sort: Number(top.meta?.order ?? 999),
        children: [] as any[],
      };
      byPath.set(top.path, node);
      items.push(node);
    }

    for (const r of routes) {
      const segs = r.path.split('/').filter(Boolean);
      if (segs.length !== 2) continue;
      if (!r.meta?.title || r.meta?.hideInMenu) continue;
      if (segs[0] === 'auth') continue;
      if (String(r.meta?.title).startsWith('page.')) continue;
      const parent = byPath.get('/' + segs[0]);
      if (!parent) continue;
      parent.children.push({
        path: r.path,
        name: String(r.name || r.path),
        title: titleOf(r.meta),
        icon: String(r.meta?.icon || ''),
        sort: parent.children.length + 1,
      });
    }

    const res: any = await requestClient.post('/menu/sync', { items });
    ElMessage.success(`已同步 ${res?.count ?? 0} 个菜单`);
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '同步失败');
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-sm font-medium">菜单管理</span>
      <span class="text-xs text-gray-400">共 {{ total }} 条</span>
      <el-input
        v-model="keyword"
        size="small"
        clearable
        placeholder="搜索名称 / 路径 / 权限码"
        style="width: 240px"
      />
      <div class="ml-auto flex gap-2">
        <el-button size="small" type="primary" @click="openCreate">+ 新增菜单</el-button>
        <el-button size="small" @click="syncFromRoutes">导入当前菜单</el-button>
        <el-button size="small" @click="load">刷新</el-button>
      </div>
    </div>

    <div
      v-loading="loading"
      class="min-h-0 flex-1 overflow-auto rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
    >
      <table class="w-full text-sm">
        <thead class="sticky top-0 z-10 bg-gray-50 text-xs text-gray-500 dark:bg-gray-800">
          <tr>
            <th class="border-b px-2 py-2 text-left font-normal">菜单名称</th>
            <th class="border-b px-2 py-2 text-left font-normal">路由路径</th>
            <th class="border-b px-2 py-2 text-left font-normal">组件</th>
            <th class="border-b px-2 py-2 text-left font-normal">权限码</th>
            <th class="w-20 border-b px-2 py-2 text-center font-normal">类型</th>
            <th class="w-16 border-b px-2 py-2 text-center font-normal">排序</th>
            <th class="w-20 border-b px-2 py-2 text-center font-normal">状态</th>
            <th class="w-28 border-b px-2 py-2 text-right font-normal">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in filtered" :key="r.id" class="hover:bg-gray-50 dark:hover:bg-gray-800">
            <td class="border-b px-2 py-1.5 dark:border-gray-800">
              <span :style="{ paddingLeft: `${(r._depth || 0) * 18}px` }">
                <span v-if="r._depth" class="text-gray-300">└ </span>{{ r.name }}
              </span>
              <span v-if="r.icon" class="ml-1 text-xs text-gray-400">{{ r.icon }}</span>
            </td>
            <td class="border-b px-2 py-1.5 font-mono text-xs text-gray-500 dark:border-gray-800">
              {{ r.path || '-' }}
            </td>
            <td class="max-w-[220px] truncate border-b px-2 py-1.5 font-mono text-xs text-gray-400 dark:border-gray-800">
              {{ r.component || '-' }}
            </td>
            <td class="border-b px-2 py-1.5 font-mono text-xs text-gray-500 dark:border-gray-800">
              {{ r.auth_code || '-' }}
            </td>
            <td class="border-b px-2 py-1.5 text-center dark:border-gray-800">
              <el-tag size="small" :type="r.type === 'catalog' ? 'warning' : 'info'">
                {{ TYPE_OPTIONS.find((t) => t.value === r.type)?.label || r.type || '菜单' }}
              </el-tag>
            </td>
            <td class="border-b px-2 py-1.5 text-center text-xs text-gray-500 dark:border-gray-800">
              {{ r.sort_order }}
            </td>
            <td class="border-b px-2 py-1.5 text-center dark:border-gray-800">
              <el-switch
                :model-value="Number(r.status) === 1"
                size="small"
                @change="(v: any) => toggleStatus(r, v)"
              />
            </td>
            <td class="border-b px-2 py-1.5 text-right dark:border-gray-800">
              <el-button link size="small" type="primary" @click="openEdit(r)">编辑</el-button>
              <el-button link size="small" type="danger" @click="remove(r)">删除</el-button>
            </td>
          </tr>
          <tr v-if="!filtered.length">
            <td colspan="8" class="py-16 text-center text-xs text-gray-400">
              还没有菜单数据，点右上角「导入当前菜单」从现有路由生成
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <el-dialog
      v-model="dialogVisible"
      :title="isEdit ? '编辑菜单' : '新增菜单'"
      width="620px"
      append-to-body
    >
      <el-form :model="form" label-width="96px" size="small">
        <el-form-item label="上级菜单">
          <el-select v-model="form.pid" clearable placeholder="顶级菜单" style="width: 100%">
            <el-option
              v-for="o in parentOptions"
              :key="o.id"
              :label="o.label"
              :value="o.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="菜单名称" required>
          <el-input v-model="form.name" placeholder="显示在左侧的名称" />
        </el-form-item>
        <el-form-item label="路由路径">
          <el-input v-model="form.path" placeholder="如 /work/daily" />
        </el-form-item>
        <el-form-item label="组件路径">
          <el-input v-model="form.component" placeholder="如 /work/daily/index" />
        </el-form-item>
        <el-form-item label="图标">
          <el-input v-model="form.icon" placeholder="如 lucide:calendar" />
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="form.type" style="width: 160px">
            <el-option v-for="t in TYPE_OPTIONS" :key="t.value" :label="t.label" :value="t.value" />
          </el-select>
          <span class="ml-3 text-xs text-gray-400">目录用于分组，菜单用于跳转</span>
        </el-form-item>
        <el-form-item label="权限编码">
          <el-input v-model="form.auth_code" placeholder="如 work.daily.view（可留空）" />
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="form.sort_order" :min="0" :max="9999" size="small" />
          <span class="ml-3 text-xs text-gray-400">数字越小越靠前</span>
        </el-form-item>
        <el-form-item label="状态">
          <el-switch
            :model-value="Number(form.status) === 1"
            active-text="启用"
            inactive-text="停用"
            @change="(v: any) => (form.status = v ? 1 : 0)"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dialogVisible = false">取消</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
