<script lang="ts" setup>
/**
 * 自定义页面 · 数据连接（对齐 SmartBI）
 * 默认右侧是卡片页（全部/关系数据库/多维/NoSQL/外部系统/文件）；选中连接或表后切换成「表数据 / SQL 查询」工作区
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';

type Conn = {
  id: number;
  name: string;
  alias?: string;
  db_type: string;
  host: string;
  port: number | null;
  db_name: string;
  username: string;
  status?: string;
  last_test_at?: string | null;
  last_test_msg?: string | null;
  advanced?: Record<string, any>;
};

type TableItem = { schema: string; name: string; type: string };

type DbType = {
  value: string;
  label: string;
  icon: string;
  port: number;
  group: 'external' | 'file' | 'nosql' | 'olap' | 'relation';
  common?: boolean;
};

const DB_TYPES: DbType[] = [
  { value: 'excel', label: '文件', icon: 'excel', port: 0, group: 'file', common: true },
  { value: 'mysql', label: 'MySQL', icon: 'mysql', port: 3306, group: 'relation', common: true },
  { value: 'mingdao', label: '明道云', icon: 'mingdao', port: 0, group: 'external', common: true },
  { value: 'oracle', label: 'Oracle', icon: 'oracle', port: 1521, group: 'relation', common: true },
  { value: 'sqlserver', label: 'SQL Server', icon: 'sqlserver', port: 1433, group: 'relation', common: true },
  { value: 'clickhouse', label: 'ClickHouse', icon: 'clickhouse', port: 8123, group: 'olap', common: true },
  { value: 'postgres', label: 'PostgreSQL', icon: 'postgres', port: 5432, group: 'relation' },
  { value: 'analyticdb', label: 'Aliyun AnalyticDB', icon: 'analyticdb', port: 3306, group: 'olap' },
  { value: 'maxcompute', label: 'Aliyun MaxCompute', icon: 'maxcompute', port: 443, group: 'olap' },
  { value: 'bytehouse', label: 'ByteHouse', icon: 'bytehouse', port: 8123, group: 'olap' },
  { value: 'cirrodata', label: 'CirroData', icon: 'cirrodata', port: 9190, group: 'olap' },
  { value: 'db2', label: 'DB2', icon: 'db2', port: 50_000, group: 'relation' },
  { value: 'doris', label: 'DORIS', icon: 'doris', port: 9030, group: 'olap' },
  { value: 'essbase', label: 'Oracle Essbase', icon: 'essbase', port: 0, group: 'olap' },
  { value: 'gaussdb', label: 'GaussDB', icon: 'gaussdb', port: 8000, group: 'relation' },
  { value: 'gbase', label: 'GBASE', icon: 'gbase', port: 5258, group: 'relation' },
  { value: 'goldendb', label: 'GoldenDB', icon: 'goldendb', port: 3306, group: 'relation' },
  { value: 'greenplum', label: 'Greenplum', icon: 'greenplum', port: 5432, group: 'relation' },
  { value: 'other', label: '其它（仅端口探测）', icon: 'bytehouse', port: 0, group: 'external' },
];

const TABS = [
  { key: 'all', label: '全部' },
  { key: 'relation', label: '关系数据库' },
  { key: 'olap', label: '多维数据库' },
  { key: 'nosql', label: 'NoSQL数据库' },
  { key: 'external', label: '外部系统' },
  { key: 'file', label: '文件或程序数据源' },
];

const rows = ref<Conn[]>([]);
const loading = ref(false);
const openIds = ref<number[]>([]);
const tablesMap = reactive<Record<number, TableItem[]>>({});
const tableLoading = ref<null | number>(null);

const activeTabKind = ref('all');
const view = ref<'cards' | 'workspace'>('cards');
const activeConn = ref<Conn | null>(null);
const activeTable = ref<null | TableItem>(null);
const activeTab = ref<'data' | 'sql'>('data');

const grid = reactive<{ columns: string[]; elapsed: number; rows: any[][]; sql: string }>({
  columns: [],
  rows: [],
  elapsed: 0,
  sql: '',
});
const gridLoading = ref(false);

const sqlText = ref('select * from ');
const sqlResult = reactive<{ columns: string[]; message: string; rows: any[][] }>({
  columns: [],
  rows: [],
  message: '',
});

const fileDialog = ref(false);
const uploading = ref(false);
const fileInput = ref<HTMLInputElement | null>(null);
const upForm = reactive<any>({
  mode: 'new',
  tableName: '',
  encoding: 'auto',
  removeSpaces: '0',
  file: null as File | null,
});

const dialog = ref(false);
const saving = ref(false);
const testing = ref(false);
const advOpen = ref(false);
const testResult = ref<any>(null);

const form = reactive<any>({
  id: null,
  name: '',
  alias: '',
  db_type: 'postgres',
  host: '',
  port: 5432,
  db_name: '',
  username: '',
  password: '',
  remark: '',
  bigData: false,
  allowExcel: false,
  viaGateway: false,
  adv: {
    charsetSrc: '',
    charsetDst: '',
    maxPool: 100,
    poolWait: -1,
    poolIdle: '',
    sqlTimeout: -1,
    validationSql: '',
    isolation: 'JDBC默认值',
    autoCommit: false,
    quote: '',
    customParams: '',
    description: '',
  },
});

const dialogTitle = computed(() => (form.id ? '编辑数据连接' : '新建数据连接'));
const commonTypes = computed(() => DB_TYPES.filter((t) => t.common));
const allTypes = computed(() =>
  activeTabKind.value === 'all' ? DB_TYPES.filter((t) => !t.common) : DB_TYPES.filter((t) => t.group === activeTabKind.value),
);

function typeMeta(v: string) {
  return DB_TYPES.find((t) => t.value === v) || DB_TYPES[DB_TYPES.length - 1]!;
}

function bizErr(res: any): null | string {
  if (res && typeof res === 'object' && 'code' in res && res.code !== 0) return res.message || '操作失败';
  return null;
}

async function load() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/custom/conns');
    rows.value = Array.isArray(res) ? res : [];
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

async function toggleConn(c: Conn) {
  const i = openIds.value.indexOf(c.id);
  if (i >= 0) {
    openIds.value.splice(i, 1);
    return;
  }
  openIds.value.push(c.id);
  if (!tablesMap[c.id]) await loadTables(c);
}

async function loadTables(c: Conn) {
  tableLoading.value = c.id;
  try {
    const res: any = await requestClient.get(`/custom/conns/${c.id}/tables`);
    const err = bizErr(res);
    if (err) {
      ElMessage.error(err);
      tablesMap[c.id] = [];
      return;
    }
    tablesMap[c.id] = res?.tables || [];
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '读取表失败');
    tablesMap[c.id] = [];
  } finally {
    tableLoading.value = null;
  }
}

async function openTable(c: Conn, t: TableItem) {
  activeConn.value = c;
  activeTable.value = t;
  activeTab.value = 'data';
  view.value = 'workspace';
  gridLoading.value = true;
  grid.columns = [];
  grid.rows = [];
  try {
    const res: any = await requestClient.get(`/custom/conns/${c.id}/preview`, {
      params: { table: t.name, schema: t.schema || undefined, limit: 100 },
    });
    const err = bizErr(res);
    if (err) {
      ElMessage.error(err);
      return;
    }
    grid.columns = res.columns || [];
    grid.rows = res.rows || [];
    grid.elapsed = res.elapsedMs || 0;
    grid.sql = res.sql || '';
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '读取数据失败');
  } finally {
    gridLoading.value = false;
  }
}

function openSql(c: Conn) {
  activeConn.value = c;
  activeTable.value = null;
  activeTab.value = 'sql';
  view.value = 'workspace';
}

async function runSql() {
  if (!activeConn.value) return ElMessage.warning('先在左侧选一个连接');
  if (!sqlText.value.trim()) return ElMessage.warning('请输入 SQL');
  sqlResult.columns = [];
  sqlResult.rows = [];
  try {
    const res: any = await requestClient.post(`/custom/conns/${activeConn.value.id}/query`, {
      sql: sqlText.value,
      limit: 500,
    });
    const err = bizErr(res);
    if (err) {
      sqlResult.message = err;
      ElMessage.error(err);
      return;
    }
    sqlResult.columns = res.columns || [];
    sqlResult.rows = res.rows || [];
    sqlResult.message = `返回 ${res.rowCount ?? 0} 行 · ${res.elapsedMs}ms${res.truncated ? '（已截断）' : ''}`;
  } catch (e: any) {
    sqlResult.message = e?.response?.data?.message || '执行失败';
    ElMessage.error(sqlResult.message);
  }
}

async function testRow(c: Conn) {
  try {
    const res: any = await requestClient.post(`/custom/conns/${c.id}/test`);
    if (res?.ok) ElMessage.success(`${c.name}：连接成功（${res.elapsedMs}ms）`);
    else ElMessage.error(`${c.name}：${res?.message || '连接失败'}`);
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '测试失败');
  }
}

async function removeRow(c: Conn) {
  try {
    await ElMessageBox.confirm(`删除连接「${c.name}」？`, '确认', { type: 'warning' });
  } catch {
    return;
  }
  try {
    await requestClient.delete(`/custom/conns/${c.id}`);
    ElMessage.success('已删除');
    if (activeConn.value?.id === c.id) {
      activeConn.value = null;
      view.value = 'cards';
    }
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

function pickType(t: DbType) {
  if (t.value === 'excel') {
    Object.assign(upForm, { mode: 'new', tableName: '', encoding: 'auto', removeSpaces: '0', file: null });
    fileDialog.value = true;
    return;
  }
  Object.assign(form, {
    id: null,
    name: `${t.label} 连接`,
    alias: '',
    db_type: t.value,
    host: '',
    port: t.port,
    db_name: '',
    username: '',
    password: '',
    remark: '',
    bigData: false,
    allowExcel: false,
    viaGateway: false,
  });
  form.adv = {
    charsetSrc: '',
    charsetDst: '',
    maxPool: 100,
    poolWait: -1,
    poolIdle: '',
    sqlTimeout: -1,
    validationSql: t.value === 'oracle' ? 'SELECT 1 FROM DUAL' : 'SELECT 1',
    isolation: 'JDBC默认值',
    autoCommit: false,
    quote: '',
    customParams: '',
    description: '',
  };
  advOpen.value = false;
  testResult.value = null;
  dialog.value = true;
}

function onDropFile(ev: DragEvent) {
  const f = ev?.dataTransfer?.files?.[0];
  if (!f) return;
  upForm.file = f;
  if (!upForm.tableName) upForm.tableName = String(f.name).replace(/\.[^.]+$/, '');
}

function onPickFile(e: any) {
  const f = e?.target?.files?.[0];
  if (!f) return;
  upForm.file = f;
  if (!upForm.tableName) upForm.tableName = String(f.name).replace(/\.[^.]+$/, '');
}

async function doUpload() {
  if (!upForm.file) return ElMessage.warning('请先选择文件');
  if (upForm.mode === 'new' && !upForm.tableName) return ElMessage.warning('请填写新表名称');
  uploading.value = true;
  try {
    const fd = new FormData();
    fd.append('file', upForm.file);
    fd.append('table_name', upForm.tableName || 'upload');
    fd.append('encoding', upForm.encoding);
    fd.append('remove_spaces', upForm.removeSpaces);
    const res: any = await requestClient.post('/custom/upload', fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    const err = payloadError(res);
    if (err) {
      ElMessage.error(err);
      return;
    }
    ElMessage.success(res?.message || '已导入');
    fileDialog.value = false;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '上传失败');
  } finally {
    uploading.value = false;
  }
}

function payloadError(res: any): null | string {
  return res && typeof res === 'object' && 'code' in res && res.code !== 0 ? res.message || '失败' : null;
}

function openEdit(c: Conn) {
  Object.assign(form, {
    id: c.id,
    name: c.name,
    alias: c.alias || '',
    db_type: c.db_type,
    host: c.host,
    port: c.port,
    db_name: c.db_name || '',
    username: c.username || '',
    password: '',
    remark: '',
    bigData: !!c.advanced?.bigData,
    allowExcel: !!c.advanced?.allowExcel,
    viaGateway: !!c.advanced?.viaGateway,
  });
  form.adv = {
    charsetSrc: '',
    charsetDst: '',
    maxPool: 100,
    poolWait: -1,
    poolIdle: '',
    sqlTimeout: -1,
    validationSql: '',
    isolation: 'JDBC默认值',
    autoCommit: false,
    quote: '',
    customParams: '',
    description: '',
    ...(c.advanced || {}),
  };
  advOpen.value = true;
  testResult.value = null;
  dialog.value = true;
}

function payload(withId = true) {
  const b: any = {
    name: form.name,
    alias: form.alias,
    db_type: form.db_type,
    host: form.host,
    port: form.port,
    db_name: form.db_name,
    username: form.username,
    remark: form.adv.description || form.remark,
    advanced: {
      ...form.adv,
      bigData: form.bigData,
      allowExcel: form.allowExcel,
      viaGateway: form.viaGateway,
    },
  };
  if (form.password) b.password = form.password;
  if (withId && form.id) b.id = form.id;
  return b;
}

async function testForm() {
  testing.value = true;
  testResult.value = null;
  try {
    const res: any = await requestClient.post('/custom/conns/test', payload(false));
    testResult.value = res;
    if (res?.ok) ElMessage.success('连接成功');
    else ElMessage.error(res?.message || '连接失败');
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '测试失败');
  } finally {
    testing.value = false;
  }
}

async function save() {
  if (!form.name || !form.host) return ElMessage.warning('名称和主机必填');
  saving.value = true;
  try {
    if (form.id) await requestClient.put(`/custom/conns/${form.id}`, payload(true));
    else await requestClient.post('/custom/conns', payload(false));
    ElMessage.success('已保存');
    dialog.value = false;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="flex h-full min-h-0 w-full gap-2">
    <!-- 左侧连接树 -->
    <div class="flex w-60 shrink-0 flex-col rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
      <div class="flex items-center gap-1.5 border-b px-2 py-1.5 dark:border-gray-700">
        <span class="text-[13px] font-medium">数据连接</span>
        <button v-if="view === 'workspace'" class="ml-auto text-[11px] text-blue-600 hover:underline" @click="view = 'cards'">← 数据源</button>
      </div>
      <div class="min-h-0 flex-1 overflow-auto p-1 text-[13px]">
        <div v-for="c in rows" :key="c.id">
          <div
            class="flex cursor-pointer items-center gap-1 rounded px-1 py-1 hover:bg-blue-50 dark:hover:bg-gray-800"
            :class="activeConn?.id === c.id ? 'bg-blue-50 dark:bg-gray-800' : ''"
            @click="toggleConn(c)"
          >
            <span class="w-2.5 shrink-0 text-[9px] text-gray-400">{{ openIds.includes(c.id) ? '▾' : '▸' }}</span>
            <img :src="`/db-icons/${typeMeta(c.db_type).icon}.png`" class="size-4 shrink-0 rounded object-cover" alt="" />
            <span class="min-w-0 flex-1 truncate" :title="c.name">{{ c.name }}</span>
            <span
              class="shrink-0 whitespace-nowrap rounded px-1 text-[10px] leading-4"
              :class="c.status === '正常' ? 'bg-emerald-50 text-emerald-600' : c.status === '失败' ? 'bg-rose-50 text-rose-600' : 'bg-gray-100 text-gray-500'"
            >{{ c.status || '未测试' }}</span>
          </div>
          <div v-if="openIds.includes(c.id)" class="ml-3 border-l pl-1.5">
            <div v-if="tableLoading === c.id" class="py-1 text-[11px] text-gray-400">读取中…</div>
            <div v-else-if="!(tablesMap[c.id] || []).length" class="py-1 text-[11px] text-gray-400">没有表</div>
            <div
              v-for="t in tablesMap[c.id] || []"
              :key="t.schema + '.' + t.name"
              class="flex cursor-pointer items-center gap-1 rounded px-1 py-0.5 text-[12px] hover:bg-emerald-50 dark:hover:bg-gray-800"
              :class="activeTable?.name === t.name && activeConn?.id === c.id ? 'bg-emerald-50 font-medium dark:bg-gray-700' : ''"
              :title="`${t.schema}.${t.name}（${t.type}）`"
              @click="openTable(c, t)"
            >
              <span class="w-3 shrink-0 text-[10px] text-gray-400">{{ t.type === '视图' ? '👁' : '▤' }}</span>
              <span class="truncate">{{ t.name }}</span>
            </div>
            <div class="mt-1 flex flex-wrap gap-x-2 border-t pt-1 text-[11px]">
              <button class="text-blue-600 hover:underline" @click="openSql(c)">SQL 查询</button>
              <button class="text-blue-600 hover:underline" @click="testRow(c)">测试</button>
              <button class="text-blue-600 hover:underline" @click="openEdit(c)">编辑</button>
              <button class="text-rose-600 hover:underline" @click="removeRow(c)">删除</button>
            </div>
          </div>
        </div>
        <div v-if="!rows.length" class="py-10 text-center text-xs text-gray-400">
          {{ loading ? '加载中…' : '还没有连接，点上面「+ 新建」' }}
        </div>
      </div>
    </div>

    <!-- 右侧 -->
    <div class="flex min-h-0 min-w-0 flex-1 flex-col rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
      <!-- 卡片页 -->
      <template v-if="view === 'cards'">
        <div class="flex items-center gap-1 border-b px-3 pt-1.5 dark:border-gray-700">
          <button
            v-for="t in TABS"
            :key="t.key"
            class="rounded-t px-3 py-1.5 text-[13px]"
            :class="activeTabKind === t.key ? 'border-b-2 border-blue-600 font-medium text-blue-600' : 'text-gray-500 hover:text-gray-700'"
            @click="activeTabKind = t.key"
          >{{ t.label }}</button>
        </div>

        <div class="min-h-0 flex-1 overflow-auto px-4 py-3">
          <div v-if="activeTabKind === 'all'" class="mb-5">
            <div class="mb-2 flex items-center gap-1.5">
              <span class="h-3.5 w-1 rounded bg-blue-600"></span>
              <span class="text-[13px] font-semibold">常用数据库</span>
            </div>
            <div class="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
              <button
                v-for="t in commonTypes"
                :key="t.value"
                class="overflow-hidden rounded-sm border border-gray-200 bg-white transition hover:-translate-y-0.5 hover:shadow-md dark:border-gray-700"
                @click="pickType(t)"
              >
                <img :src="`/db-icons/${t.icon}.png`" class="mx-auto block h-[124px] w-full bg-white object-contain" :alt="t.label" />
                <div class="border-t py-1.5 text-center text-[12px] text-gray-600 dark:border-gray-700 dark:text-gray-300">{{ t.label }}</div>
              </button>
            </div>
          </div>

          <div>
            <div class="mb-2 flex items-center gap-1.5">
              <span class="h-3.5 w-1 rounded bg-blue-600"></span>
              <span class="text-[13px] font-semibold">{{ activeTabKind === 'all' ? '所有数据库' : (TABS.find((x) => x.key === activeTabKind) || {}).label }}</span>
              <span class="text-[11px] text-gray-400">点卡片新建连接</span>
            </div>
            <div class="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
              <button
                v-for="t in allTypes"
                :key="t.value"
                class="overflow-hidden rounded-sm border border-gray-200 bg-white transition hover:-translate-y-0.5 hover:shadow-md dark:border-gray-700"
                @click="pickType(t)"
              >
                <img :src="`/db-icons/${t.icon}.png`" class="mx-auto block h-[124px] w-full bg-white object-contain" :alt="t.label" />
                <div class="border-t py-1.5 text-center text-[12px] text-gray-600 dark:border-gray-700 dark:text-gray-300">{{ t.label }}</div>
              </button>
            </div>
          </div>
        </div>
      </template>

      <!-- 工作区 -->
      <template v-else>
        <div class="flex items-center gap-3 border-b px-3 py-1.5 dark:border-gray-700">
          <button class="text-xs text-blue-600 hover:underline" @click="view = 'cards'">← 数据源</button>
          <span class="text-[13px] font-medium">{{ activeConn?.name }}</span>
          <span v-if="activeConn" class="whitespace-nowrap rounded bg-gray-100 px-1.5 text-[11px] text-gray-500">{{ typeMeta(activeConn.db_type).label }}</span>
          <div class="ml-3 flex gap-1">
            <button
              class="rounded px-2 py-1 text-xs"
              :class="activeTab === 'data' ? 'bg-blue-600 text-white' : 'text-gray-600 hover:bg-gray-100'"
              @click="activeTab = 'data'"
            >表数据</button>
            <button
              class="rounded px-2 py-1 text-xs"
              :class="activeTab === 'sql' ? 'bg-blue-600 text-white' : 'text-gray-600 hover:bg-gray-100'"
              @click="activeTab = 'sql'"
            >SQL 查询</button>
          </div>
          <span class="ml-auto truncate text-[11px] text-gray-400">
            {{ activeTab === 'data' ? (activeTable ? `${activeTable.schema}.${activeTable.name}` : '选左侧的表查看数据') : '只读查询' }}
          </span>
        </div>

        <div v-show="activeTab === 'data'" class="min-h-0 flex-1 overflow-auto">
          <div v-if="gridLoading" class="py-16 text-center text-xs text-gray-400">加载中…</div>
          <table v-else-if="grid.columns.length" class="w-full text-xs">
            <thead class="sticky top-0 z-10 bg-gray-50 text-gray-500 dark:bg-gray-800">
              <tr>
                <th class="w-12 border-b px-2 py-1 text-right font-normal">#</th>
                <th v-for="c in grid.columns" :key="c" class="whitespace-nowrap border-b px-2 py-1 text-left font-normal">{{ c }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(r, i) in grid.rows" :key="i" class="hover:bg-gray-50 dark:hover:bg-gray-800">
                <td class="border-b px-2 py-1 text-right text-gray-400 dark:border-gray-800">{{ i + 1 }}</td>
                <td v-for="(v, j) in r" :key="j" class="max-w-[380px] truncate border-b px-2 py-1 dark:border-gray-800" :title="String(v ?? '')">
                  <span v-if="v === null" class="text-gray-300">NULL</span>
                  <span v-else>{{ v }}</span>
                </td>
              </tr>
            </tbody>
          </table>
          <div v-else class="py-16 text-center text-xs text-gray-400">双击左侧的表可以查看数据</div>
          <div v-if="grid.columns.length" class="border-t px-3 py-1 text-[11px] text-gray-400">
            {{ grid.rows.length }} 行 · {{ grid.elapsed }}ms · {{ grid.sql }}
          </div>
        </div>

        <div v-show="activeTab === 'sql'" class="flex min-h-0 flex-1 flex-col">
          <div class="flex items-center gap-2 border-b px-3 py-2 dark:border-gray-700">
            <el-button size="small" type="primary" @click="runSql">执行 (Ctrl+Enter)</el-button>
            <span class="text-[11px] text-gray-400">{{ sqlResult.message }}</span>
          </div>
          <textarea
            v-model="sqlText"
            class="h-28 w-full resize-none border-0 border-b px-3 py-2 font-mono text-xs outline-none dark:border-gray-700 dark:bg-gray-900"
            placeholder="select * from ..."
            @keydown.ctrl.enter="runSql"
          ></textarea>
          <div class="min-h-0 flex-1 overflow-auto">
            <table v-if="sqlResult.columns.length" class="w-full text-xs">
              <thead class="sticky top-0 z-10 bg-gray-50 text-gray-500 dark:bg-gray-800">
                <tr>
                  <th class="w-12 border-b px-2 py-1 text-right font-normal">#</th>
                  <th v-for="c in sqlResult.columns" :key="c" class="whitespace-nowrap border-b px-2 py-1 text-left font-normal">{{ c }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(r, i) in sqlResult.rows" :key="i" class="hover:bg-gray-50 dark:hover:bg-gray-800">
                  <td class="border-b px-2 py-1 text-right text-gray-400 dark:border-gray-800">{{ i + 1 }}</td>
                  <td v-for="(v, j) in r" :key="j" class="max-w-[380px] truncate border-b px-2 py-1 dark:border-gray-800" :title="String(v ?? '')">
                    <span v-if="v === null" class="text-gray-300">NULL</span>
                    <span v-else>{{ v }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
            <div v-else class="py-16 text-center text-xs text-gray-400">写一条 select 语句，按 Ctrl+Enter 执行</div>
          </div>
        </div>
      </template>
    </div>

    <!-- 上传文件（照 SmartBI「加载文件数据」） -->
    <el-dialog v-model="fileDialog" title="加载文件数据（上传文件）" width="720px" draggable append-to-body class="upload-dialog">
      <div class="flex justify-center gap-16 py-2">
        <button
          class="group flex w-32 flex-col items-center gap-2 rounded-lg px-2 py-3 transition"
          :class="upForm.mode === 'new' ? 'text-blue-600' : 'text-gray-400 hover:text-gray-600'"
          @click="upForm.mode = 'new'"
        >
          <svg viewBox="0 0 64 64" class="size-14" fill="none" stroke="currentColor" stroke-width="3">
            <rect x="14" y="8" width="30" height="38" rx="3" stroke-linejoin="round" />
            <rect x="22" y="16" width="30" height="38" rx="3" fill="#fff" stroke-linejoin="round" />
            <circle cx="46" cy="46" r="10" fill="#fff" stroke-linejoin="round" />
            <path d="M46 41v10M41 46h10" stroke-linecap="round" />
          </svg>
          <span class="text-xs">新建数据表</span>
        </button>
        <button
          class="group flex w-32 flex-col items-center gap-2 rounded-lg px-2 py-3 transition"
          :class="upForm.mode === 'append' ? 'text-blue-600' : 'text-gray-400 hover:text-gray-600'"
          @click="upForm.mode = 'append'"
        >
          <svg viewBox="0 0 64 64" class="size-14" fill="none" stroke="currentColor" stroke-width="3">
            <rect x="14" y="8" width="30" height="38" rx="3" stroke-linejoin="round" />
            <rect x="22" y="16" width="30" height="38" rx="3" fill="#fff" stroke-linejoin="round" />
            <circle cx="46" cy="46" r="10" fill="#fff" stroke-linejoin="round" />
            <path d="M46 41v7m0 0-3.5-3.5M46 48l3.5-3.5" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          <span class="text-xs">添加到已有表</span>
        </button>
      </div>

      <div class="mb-3 text-center text-[11px] leading-5 text-gray-500">
        支持导入 Excel、CSV、TXT、数据分析包（Excel 最大 100M，其它文件最大 200M），数据量不得超过 100W 行<br />
        默认 CSV、TXT 将自动设为 GBK，其他文件类型为 UTF-8，如有特殊请在下文修改
      </div>

      <!-- 拖拽/选择区域 -->
      <label
        class="mb-3 flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed border-gray-300 bg-gray-50 py-6 text-center transition hover:border-blue-400 hover:bg-blue-50/40 dark:border-gray-600 dark:bg-gray-800"
        @dragover.prevent
        @drop.prevent="onDropFile"
      >
        <input ref="fileInput" type="file" accept=".csv,.txt,.xlsx,.xlsm" class="hidden" @change="onPickFile" />
        <svg viewBox="0 0 48 48" class="size-9 text-gray-400" fill="none" stroke="currentColor" stroke-width="2.5">
          <path d="M24 32V10m0 0-8 8m8-8 8 8" stroke-linecap="round" stroke-linejoin="round" />
          <path d="M8 30v6a4 4 0 0 0 4 4h24a4 4 0 0 0 4-4v-6" stroke-linecap="round" />
        </svg>
        <div v-if="!upForm.file" class="text-xs text-gray-500">点击选择文件，或把文件拖到这里</div>
        <div v-else class="text-xs font-medium text-blue-600">
          {{ upForm.file.name }}
          <span class="ml-1 text-gray-400">({{ Math.round((upForm.file.size || 0) / 1024) }} KB)</span>
        </div>
      </label>

      <el-form label-width="92px" size="small">
        <el-form-item v-if="upForm.mode === 'new'" label="新表名称">
          <el-input v-model="upForm.tableName" placeholder="留空则用文件名，入库后自动加 upload_ 前缀" />
        </el-form-item>
        <el-form-item label="文件编码">
          <el-radio-group v-model="upForm.encoding">
            <el-radio value="auto">自动</el-radio>
            <el-radio value="utf-8">UTF-8</el-radio>
            <el-radio value="gbk">GBK</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="移除空格">
          <el-radio-group v-model="upForm.removeSpaces">
            <el-radio value="1">是</el-radio>
            <el-radio value="0">否</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>

      <div class="rounded border border-rose-100 bg-rose-50 px-3 py-2 text-[11px] leading-5 text-rose-600">
        注意：<br />
        1. 请上传标准行列的一维数据表格（有合并单元格的数据请处理后再上传，否则可能出现表头识别有误）<br />
        2. CSV、TXT 文件中的数据需要以英文逗号作为分隔符
      </div>

      <template #footer>
        <el-button size="small" @click="fileDialog = false">取消</el-button>
        <el-button size="small" type="primary" :loading="uploading" @click="doUpload">上传并导入</el-button>
      </template>
    </el-dialog>

    <!-- 新建/编辑弹窗 -->
    <el-dialog v-model="dialog" :title="dialogTitle" width="780px" draggable append-to-body>
      <el-form label-width="112px" size="small">
        <el-form-item label="名称" required><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="别名"><el-input v-model="form.alias" placeholder="可选" /></el-form-item>
        <el-form-item label="驱动程序类型" required>
          <div class="flex flex-wrap items-center gap-3">
            <el-select v-model="form.db_type" style="width: 180px">
              <el-option v-for="t in DB_TYPES" :key="t.value" :label="t.label" :value="t.value" />
            </el-select>
            <el-checkbox v-model="form.bigData">大数据量兼容</el-checkbox>
            <el-checkbox v-model="form.allowExcel">允许加载 Excel 数据</el-checkbox>
            <el-checkbox v-model="form.viaGateway">通过网络连接</el-checkbox>
          </div>
        </el-form-item>
        <el-form-item label="主机 / 端口" required>
          <div class="flex gap-2">
            <el-input v-model="form.host" placeholder="127.0.0.1" style="width: 340px" />
            <el-input-number v-model="form.port" :min="0" :max="65535" controls-position="right" style="width: 130px" />
          </div>
        </el-form-item>
        <el-form-item label="数据库名"><el-input v-model="form.db_name" placeholder="可留空" /></el-form-item>
        <el-form-item label="用户名"><el-input v-model="form.username" placeholder="可留空" /></el-form-item>
        <el-form-item label="密码">
          <el-input v-model="form.password" type="password" show-password :placeholder="form.id ? '留空则不修改' : '可留空'" />
        </el-form-item>

        <div class="mb-2">
          <button class="text-xs text-blue-600 hover:underline" type="button" @click="advOpen = !advOpen">高级 {{ advOpen ? '▾' : '▸' }}</button>
        </div>
        <div v-show="advOpen" class="rounded bg-gray-50 p-3 dark:bg-gray-800">
          <el-form label-width="150px" size="small">
            <el-form-item label="数据库源字符集"><el-input v-model="form.adv.charsetSrc" /></el-form-item>
            <el-form-item label="数据库目标字符集"><el-input v-model="form.adv.charsetDst" /></el-form-item>
            <el-form-item label="最大连接数"><el-input-number v-model="form.adv.maxPool" :min="1" :max="1000" style="width: 150px" /></el-form-item>
            <el-form-item label="连接池等待时间(秒)"><el-input-number v-model="form.adv.poolWait" :min="-1" style="width: 150px" /></el-form-item>
            <el-form-item label="连接池空闲时间(秒)"><el-input v-model="form.adv.poolIdle" /></el-form-item>
            <el-form-item label="SQL 最大执行时长(秒)"><el-input-number v-model="form.adv.sqlTimeout" :min="-1" style="width: 150px" /></el-form-item>
            <el-form-item label="校验语句"><el-input v-model="form.adv.validationSql" placeholder="如 SELECT 1" /></el-form-item>
            <el-form-item label="事务隔离级别">
              <el-select v-model="form.adv.isolation" style="width: 200px">
                <el-option v-for="o in ['JDBC默认值', 'READ_UNCOMMITTED', 'READ_COMMITTED', 'REPEATABLE_READ', 'SERIALIZABLE']" :key="o" :label="o" :value="o" />
              </el-select>
              <el-checkbox v-model="form.adv.autoCommit" class="ml-3">是否开启事务</el-checkbox>
            </el-form-item>
            <el-form-item label="引用标识符"><el-input v-model="form.adv.quote" style="width: 150px" /></el-form-item>
            <el-form-item label="自定义参数"><el-input v-model="form.adv.customParams" type="textarea" :rows="2" /></el-form-item>
            <el-form-item label="描述"><el-input v-model="form.adv.description" type="textarea" :rows="2" /></el-form-item>
          </el-form>
        </div>
      </el-form>

      <div
        v-if="testResult"
        class="mt-2 rounded px-3 py-2 text-xs"
        :class="testResult.ok ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'"
      >
        <div class="font-medium">{{ testResult.ok ? '✅ 连接成功' : '❌ 连接失败' }} · {{ testResult.elapsedMs }}ms</div>
        <div class="mt-0.5 break-all">{{ testResult.message }}</div>
      </div>

      <template #footer>
        <el-button size="small" :loading="testing" @click="testForm">测试连接</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
        <el-button size="small" @click="dialog = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>
