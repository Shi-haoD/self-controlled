<script lang="ts" setup>
/**
 * 系统管理通用表格（vxe-table + Element Plus 弹窗表单）
 * 适合用户/角色/部门/菜单这类「字段多、要弹窗编辑」的页面
 */
import { computed, onMounted, reactive, ref, watch } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { useAccess } from '@vben/access';

import { useVbenVxeGrid } from '#/adapter/vxe-table';
import { bizApi } from '#/api/biz';

export interface FieldDef {
  key: string;
  label: string;
  type?: 'date' | 'number' | 'select' | 'switch' | 'text' | 'textarea' | 'transfer';
  optionsKey?: string;
  options?: string[];
  required?: boolean;
  showInTable?: boolean;
  showInForm?: boolean;
  width?: any;
  placeholder?: string;
  defaultValue?: any;
  /** 值 → 显示文字（如 status: 1→启用） */
  labelMap?: Record<string, string>;
}

const props = withDefaults(
  defineProps<{
    title: string;
    entity: string;
    prefix?: string;
    fields: FieldDef[];
    keywordSearch?: boolean;
    permPage?: string;
    pageSize?: number;
    optionItems?: Record<string, Array<{ label: string; value: any }>>;
  }>(),
  {
    prefix: 'admin',
    keywordSearch: true,
    permPage: '',
    pageSize: 50,
    optionItems: () => ({}),
  },
);

const { hasAccessByCodes } = useAccess();
const canCreate = computed(() => !props.permPage || hasAccessByCodes([`${props.permPage}.create`]));
const canUpdate = computed(() => !props.permPage || hasAccessByCodes([`${props.permPage}.update`]));
const canDelete = computed(() => !props.permPage || hasAccessByCodes([`${props.permPage}.delete`]));

const rows = ref<any[]>([]);
const total = ref(0);
const loading = ref(false);
const keyword = ref('');
const dialogVisible = ref(false);
const saving = ref(false);
const form = reactive<Record<string, any>>({});

const tableFields = computed(() => props.fields.filter((f) => f.showInTable !== false));
const formFields = computed(() => props.fields.filter((f) => f.showInForm !== false));

function visualLen(t: string): number {
  return Array.from(t || '').reduce(
    (n, ch) => n + (/[\u4e00-\u9fa5\u3000-\u303f\uff00-\uffef]/.test(ch) ? 2 : 1),
    0,
  );
}

/** 按表头 + 内容估算列宽，夹在 90~320 */
function fitWidth(f: FieldDef, values: string[]): number {
  let max = visualLen(f.label) + 3;
  for (let i = 0; i < Math.min(values.length, 200); i += 1) {
    const len = visualLen(values[i] || '');
    if (len > max) max = len;
    if (max > 44) {
      max = 44;
      break;
    }
  }
  return Math.max(90, Math.min(320, Math.round(max * 7.4 + 28)));
}

function px(v: any, fallback = 120): number {
  if (typeof v === 'number') return v;
  if (typeof v === 'string') {
    const n = Number.parseInt(v, 10);
    if (!Number.isNaN(n)) return n;
  }
  return fallback;
}

function optionList(f: FieldDef) {
  const items = props.optionItems?.[f.optionsKey || ''];
  if (items?.length) return items;
  return (f.options || []).map((v) => ({ label: v, value: v }));
}

const columns = computed<any[]>(() => {
  const cols: any[] = tableFields.value.map((f) => {
    const values = rows.value.map((r) => String(r[f.key] ?? ''));
    const col: any = {
      field: f.key,
      title: f.label,
      // 用 minWidth（而不是 width），vxe 会把剩余宽度摊给各列，表格铺满整行
      minWidth: fitWidth(f, values),
      sortable: true,
      showOverflow: false,
      showHeaderOverflow: false,
      align: 'left',
    };
    if (f.type === 'transfer') {
      const opts = props.optionItems[f.key] || [];
      col.formatter = ({ cellValue }: any) => {
        let ids: number[] = [];
        try {
          ids = typeof cellValue === 'string' ? JSON.parse(cellValue || '[]') : (cellValue || []);
        } catch {
          ids = [];
        }
        if (!ids?.length) return '-';
        return ids
          .map((id) => opts.find((o) => Number(o.value) === Number(id))?.label ?? id)
          .join('、');
      };
      col.minWidth = 180;
    } else if (f.labelMap) {
      col.formatter = ({ cellValue }: any) => f.labelMap![String(cellValue)] ?? (cellValue ?? '-');
    } else if (f.key === 'status') {
      col.formatter = ({ cellValue }: any) => (Number(cellValue) === 1 ? '启用' : '停用');
    }
    return col;
  });

  cols.push({
    title: '操作',
    width: 190,
    fixed: 'right',
    align: 'center',
    slots: { default: 'action' },
  } as any);
  return cols;
});

const [Grid, gridApi] = useVbenVxeGrid({
  gridOptions: {
    border: true,
    stripe: true,
    size: 'small',
    height: 'auto',
    fit: true,
    showOverflow: true,
    round: true,
    rowConfig: { isHover: true, keyField: 'id', minHeight: 36 },
    columnConfig: { resizable: true, isCurrent: true },
    pagerConfig: { enabled: false },
    scrollY: { enabled: true, gt: 30 },
    emptyText: '还没有数据',
    showOverflow: false,
    keepSource: true,
    columns: [],
    data: [],
  } as any,
} as any);

async function load() {
  loading.value = true;
  try {
    const res = await bizApi.list(props.prefix, props.entity, {
      page: 1,
      pageSize: props.pageSize,
      keyword: keyword.value || undefined,
    });
    rows.value = res.items || [];
    total.value = res.total || 0;
    gridApi.setGridOptions({ data: rows.value });
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

function search() {
  load();
}

function reset() {
  keyword.value = '';
  load();
}

function openCreate() {
  Object.keys(form).forEach((k) => delete form[k]);
  for (const f of formFields.value) {
    if (f.type === 'transfer') form[f.key] = [];
    else if (f.defaultValue !== undefined) form[f.key] = f.defaultValue;
  }
  dialogVisible.value = true;
}

function toArr(v: any): any[] {
  if (Array.isArray(v)) return v;
  if (!v) return [];
  try {
    const arr = JSON.parse(v);
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}

function openEdit(row: any) {
  Object.keys(form).forEach((k) => delete form[k]);
  for (const f of formFields.value) {
    if (f.type === 'transfer') form[f.key] = toArr(row[f.key]);
    else form[f.key] = row[f.key] ?? (f.defaultValue !== undefined ? f.defaultValue : '');
  }
  form.id = row.id;
  dialogVisible.value = true;
}

async function save() {
  for (const f of formFields.value) {
    if (f.required) {
      const v = form[f.key];
      if (v === undefined || v === null || v === '') {
        return ElMessage.warning(`请填写「${f.label}」`);
      }
    }
  }
  const body: Record<string, any> = {};
  for (const f of formFields.value) {
    const v = form[f.key];
    if (f.type === 'transfer') {
      body[f.key] = JSON.stringify(Array.isArray(v) ? v : []);
      continue;
    }
    if (v !== undefined && v !== null && v !== '') body[f.key] = v;
  }
  saving.value = true;
  try {
    if (form.id) {
      await bizApi.update(props.prefix, props.entity, form.id, body);
    } else {
      await bizApi.create(props.prefix, props.entity, body);
    }
    ElMessage.success('已保存');
    dialogVisible.value = false;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function remove(row: any) {
  if (!canDelete.value) return ElMessage.warning('无权限删除');
  try {
    await ElMessageBox.confirm(`确定删除「${row.name || row.username || row.id}」吗？`, '删除确认', {
      type: 'warning',
    });
  } catch {
    return;
  }
  try {
    await bizApi.remove(props.prefix, props.entity, row.id);
    ElMessage.success('已删除');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

watch(columns, () => gridApi.setGridOptions({ columns: columns.value }), { immediate: true });
onMounted(load);

defineExpose({ reload: load });
</script>

<template>
  <div class="flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <!-- 工具栏 -->
    <el-form
      class="w-full rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
      :inline="true"
      size="small"
      @submit.prevent
    >
      <el-form-item :label="title">
        <span class="text-xs text-gray-400">共 {{ total }} 条</span>
      </el-form-item>
      <el-form-item v-if="keywordSearch" label="关键字">
        <el-input
          v-model="keyword"
          placeholder="名称 / 账号"
          clearable
          style="width: 180px"
          @keyup.enter="search"
        />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" @click="search">查询</el-button>
        <el-button @click="reset">重置</el-button>
      </el-form-item>
      <el-form-item class="float-right">
        <el-button v-if="canCreate" type="primary" @click="openCreate">+ 新增</el-button>
      </el-form-item>
    </el-form>

    <!-- 表格 -->
    <div v-loading="loading" class="min-h-0 w-full flex-1 overflow-hidden rounded-lg border dark:border-gray-700">
      <Grid>
        <template #action="{ row }">
          <div class="flex items-center justify-center gap-1">
            <el-button v-if="canUpdate" link type="primary" size="small" @click="openEdit(row)">
              修改
            </el-button>
            <el-button v-if="canDelete" link type="danger" size="small" @click="remove(row)">
              删除
            </el-button>
            <slot name="row-extra" :row="row"></slot>
          </div>
        </template>
      </Grid>
    </div>

    <!-- 弹窗表单 -->
    <el-dialog draggable
      v-model="dialogVisible"
      :title="form.id ? `修改${title}` : `新增${title}`"
      width="560px"
      append-to-body
      destroy-on-close
    >
      <el-form label-width="90px" size="small">
        <el-form-item
          v-for="f in formFields"
          :key="f.key"
          :label="f.label"
          :required="f.required"
        >
          <el-transfer
            v-if="f.type === 'transfer'"
            v-model="form[f.key]"
            :data="optionItems[f.key] || []"
            :titles="['可选', '已选']"
            filterable
            :props="{ key: 'value', label: 'label' }"
            style="width: 100%"
          />

          <el-select
            v-else-if="f.type === 'select'"
            v-model="form[f.key]"
            clearable
            style="width: 100%"
            :placeholder="f.placeholder || `请选择${f.label}`"
          >
            <el-option v-for="o in optionList(f)" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>

          <el-input-number
            v-else-if="f.type === 'number'"
            v-model="form[f.key]"
            :min="0"
            style="width: 100%"
          />

          <el-date-picker
            v-else-if="f.type === 'date'"
            v-model="form[f.key]"
            type="date"
            value-format="YYYY-MM-DD"
            style="width: 100%"
          />

          <el-input
            v-else-if="f.type === 'textarea'"
            v-model="form[f.key]"
            type="textarea"
            :rows="3"
            :placeholder="f.placeholder"
          />

          <el-input
            v-else
            v-model="form[f.key]"
            :type="f.key === 'password' ? 'password' : 'text'"
            :placeholder="f.placeholder || `请输入${f.label}`"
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
