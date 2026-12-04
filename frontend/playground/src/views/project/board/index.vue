<script lang="ts" setup>
/**
 * 项目管理 · 项目看板
 * 每个项目的周期、工时、Bug、计划、进度一览
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { useRouter } from 'vue-router';

import { ElMessage } from 'element-plus';

import { requestClient } from '#/api/request';

const router = useRouter();
const loading = ref(false);
const projects = ref<any[]>([]);
const summary = ref<any>({});
const keyword = ref('');
const sortBy = ref<'hours' | 'records'>('hours');
/** 状态筛选：全部 / 开发中 / 维护中 / 已完成 / 已暂停 / 已废弃 */
const statusFilter = ref<string>('全部');

const STATUS_META: Record<string, { label: string; cls: string; dot: string; hint: string }> = {
  进行中: {
    label: '进行中',
    cls: 'bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300',
    dot: 'bg-blue-500',
    hint: '还没开发完',
  },
  维护中: {
    label: '维护中',
    cls: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300',
    dot: 'bg-amber-500',
    hint: '已上线，需要长期维护',
  },
  已完成: {
    label: '已完成',
    cls: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300',
    dot: 'bg-emerald-500',
    hint: '开发完成，但仍可能产生维护工作',
  },
  已暂停: {
    label: '已暂停',
    cls: 'bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200',
    dot: 'bg-slate-500',
    hint: '临时停下',
  },
  已废弃: {
    label: '已废弃',
    cls: 'bg-gray-200 text-gray-500 line-through dark:bg-gray-800 dark:text-gray-400',
    dot: 'bg-gray-400',
    hint: '不再投入',
  },
};

function statusMeta(s?: string) {
  return STATUS_META[s || ''] || { label: s || '未设置', cls: 'bg-gray-100 text-gray-600', dot: 'bg-gray-400', hint: '' };
}

const filtered = computed(() => {
  let list = projects.value;
  if (statusFilter.value !== '全部') {
    list = list.filter((p) => (p.status || '未设置') === statusFilter.value);
  }
  if (keyword.value) {
    const k = keyword.value.toLowerCase();
    list = list.filter(
      (p) =>
        (p.name || '').toLowerCase().includes(k) ||
        (p.owner || '').toLowerCase().includes(k) ||
        (p.dept || '').toLowerCase().includes(k),
    );
  }
  return [...list].sort((a, b) => {
    if (sortBy.value === 'records') {
      // 按记录条数从多到少
      return Number(b.records || 0) - Number(a.records || 0);
    }
    // 默认：按工时从高到低
    return Number(b.hours || 0) - Number(a.hours || 0);
  });
});

/** 状态筛选按钮（带数量） */
const statusTabs = computed(() => [
  { key: '全部', label: '全部', count: summary.value?.total ?? projects.value.length },
  { key: '进行中', label: '进行中', count: summary.value?.doing ?? 0 },
  { key: '维护中', label: '维护中', count: summary.value?.maintain ?? 0 },
  { key: '已完成', label: '已完成', count: summary.value?.done ?? 0 },
  { key: '已暂停', label: '已暂停', count: summary.value?.paused ?? 0 },
  { key: '已废弃', label: '已废弃', count: summary.value?.scrapped ?? 0 },
]);

/** 该项目工时占总工时的百分比 */
function shareOf(p: any) {
  const total = Number(summary.value?.hours || 0);
  const h = Number(p.hours || 0);
  if (!total || !h) return 0;
  return Number(((h / total) * 100).toFixed(1));
}

function remainText(p: any) {
  if (p.remainDays === null || p.remainDays === undefined) return '未设结束日期';
  if (p.remainDays < 0) return `已逾期 ${Math.abs(p.remainDays)} 天`;
  if (p.remainDays === 0) return '今天截止';
  return `剩 ${p.remainDays} 天`;
}

/** 年份筛选：默认当前年，可切到往年/次年或「全部年份」 */
const nowYear = new Date().getFullYear();
const yearOptions = computed(() => {
  const list = [nowYear, nowYear + 1, nowYear - 1, nowYear - 2];
  return Array.from(new Set(list)).sort((a, b) => b - a);
});
const year = ref<number | ''>(nowYear);

/** 负责人 / 负责部门 多选数据（来自系统管理的用户管理、部门管理） */
const ownerOptions = ref<Array<{ id: number; name: string }>>([]);
const deptOptions = ref<Array<{ id: number; name: string }>>([]);
async function loadPeopleOptions() {
  try {
    const res: any = await requestClient.get('/biz/options');
    ownerOptions.value = res?.ownerOptions || [];
    deptOptions.value = res?.deptOptions || [];
  } catch {
    ownerOptions.value = [];
    deptOptions.value = [];
  }
}

async function load() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/bug/project-board', {
      params: year.value ? { year: year.value } : {},
    });
    projects.value = res?.projects || [];
    summary.value = res?.summary || {};
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

const detailOpen = ref(false);
const detail = ref<any>(null);
const detailLoading = ref(false);

/** 退出编辑态并清空编辑表单（切换卡片时必须重置，否则会串到上一个项目） */
function resetEditState() {
  editMode.value = false;
  Object.assign(editForm, {
    name: '',
    status: '',
    priority: '',
    progress: 0,
    start_date: '',
    end_date: '',
    owner: '',
    dept: '',
    owner_ids: [] as number[],
    dept_ids: [] as number[],
    online_url: '',
    description: '',
  });
}

async function openDetail(p: any) {
  resetEditState();
  detailLoading.value = true;
  detailOpen.value = true;
  detail.value = null;
  try {
    const res: any = await requestClient.get(`/project/detail/${p.id}`);
    detail.value = res;
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '需要 project.detail.view 权限');
    detailOpen.value = false;
  } finally {
    detailLoading.value = false;
  }
}


/* ---------------- 详情内编辑 ---------------- */
const editMode = ref(false);
const saving = ref(false);
const editForm = reactive<any>({
  name: '',
  status: '',
  priority: '',
  progress: 0,
  start_date: '',
  end_date: '',
  owner: '',
  dept: '',
  owner_ids: [],
  dept_ids: [],
  online_url: '',
  description: '',
});

const STATUS_OPTS = ['进行中', '维护中', '已完成', '已暂停', '未开始', '已废弃'];
const PRIORITY_OPTS = ['高', '中', '低'];

function openOnline() {
  const url = (detail.value as any)?.info?.onlineUrl;
  if (url) window.open(url, '_blank');
}

function startEdit() {
  const p = detail.value?.project || {};
  editForm.name = p.name || '';
  editForm.status = p.status || '进行中';
  editForm.priority = p.priority || '中';
  editForm.progress = Number(p.progress || 0);
  editForm.start_date = p.startDate || '';
  editForm.end_date = p.endDate || '';
  editForm.owner = p.owner || '';
  editForm.dept = p.dept || '';
  editForm.owner_ids = Array.isArray(p.ownerIds) ? [...p.ownerIds] : [];
  editForm.dept_ids = Array.isArray(p.deptIds) ? [...p.deptIds] : [];
  editForm.online_url = detail.value?.info?.onlineUrl || p.onlineUrl || '';
  editForm.description = p.description || '';
  editMode.value = true;
}

async function saveEdit() {
  const id = detail.value?.project?.id;
  if (!id) return;
  if (!editForm.name.trim()) {
    ElMessage.warning('项目名称不能为空');
    return;
  }
  saving.value = true;
  try {
    await requestClient.put('/biz/projects/' + id, {
      name: editForm.name.trim(),
      status: editForm.status,
      priority: editForm.priority,
      progress: Number(editForm.progress || 0),
      start_date: editForm.start_date || null,
      end_date: editForm.end_date || null,
      owner_ids: editForm.owner_ids,
      dept_ids: editForm.dept_ids,
      online_url: editForm.online_url,
      description: editForm.description,
    });
    ElMessage.success('已保存');
    editMode.value = false;
    await load();
    const keep = detail.value?.project;
    if (keep) await openDetail({ id });
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

function goBugs(p: any) {
  router.push({ path: '/project/bug', query: { project: p.name } });
}

onMounted(() => {
  load();
  loadPeopleOptions();
});
</script>

<template>
  <div class="flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <!-- 汇总 -->
    <div
      class="flex flex-wrap items-center gap-3 rounded-lg border bg-white px-3.5 py-2.5 text-sm dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-base font-semibold">项目看板</span>
      <span class="text-xs text-gray-400">共 {{ summary.total ?? 0 }} 个项目</span>
      <div class="ml-2 flex flex-wrap gap-2 text-[11px]">
        <span class="rounded bg-blue-50 px-1.5 py-0.5 text-blue-700">进行中 {{ summary.doing ?? 0 }}</span>
        <span class="rounded bg-amber-50 px-1.5 py-0.5 text-amber-700">维护中 {{ summary.maintain ?? 0 }}</span>
        <span class="rounded bg-emerald-50 px-1.5 py-0.5 text-emerald-700">已完成 {{ summary.done ?? 0 }}</span>
        <span class="rounded bg-rose-50 px-1.5 py-0.5 text-rose-700">未关闭 Bug {{ summary.bugsOpen ?? 0 }}</span>
        <span
          class="rounded bg-indigo-50 px-1.5 py-0.5 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300"
          :title="`${summary.planYear || year || '本'} 年年度计划完成情况`"
        >
          {{ summary.planYear || year || '本年' }} 年计划 {{ summary.plansDone ?? 0 }}/{{ summary.plansTotal ?? 0 }}
        </span>
        <span class="rounded bg-gray-100 px-2 py-0.5 text-gray-600 dark:bg-gray-800 dark:text-gray-300">
          {{ year ? year + ' 年工时' : '累计工时' }} {{ summary.hours ?? 0 }}h
        </span>
      </div>
      <el-select
        v-model="year"
        size="small"
        style="width: 118px"
        class="ml-2"
        @change="load"
      >
        <el-option label="全部年份" :value="''" />
        <el-option
          v-for="y in yearOptions"
          :key="y"
          :label="`${y} 年`"
          :value="y"
        />
      </el-select>
      <el-input
        v-model="keyword"
        placeholder="搜索项目/负责人"
        clearable
        size="small"
        style="width: 170px"
      />
      <el-radio-group v-model="sortBy" size="small" class="ml-auto">
        <el-radio-button value="hours">按工时</el-radio-button>
        <el-radio-button value="records">按记录数</el-radio-button>
      </el-radio-group>
      <el-button size="small" @click="load">刷新</el-button>
    </div>

    <!-- 状态筛选 + 状态说明 -->
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <div class="flex flex-wrap items-center gap-1.5">
        <button
          v-for="t in statusTabs"
          :key="t.key"
          type="button"
          class="flex items-center gap-1 rounded-md border px-2.5 py-1 text-xs transition"
          :class="
            statusFilter === t.key
              ? 'border-primary bg-primary/10 font-medium text-primary'
              : 'border-gray-200 text-gray-600 hover:border-primary/40 dark:border-gray-700 dark:text-gray-300'
          "
          @click="statusFilter = t.key"
        >
          <span
            v-if="t.key !== '全部'"
            class="h-1.5 w-1.5 rounded-full"
            :class="statusMeta(t.key).dot"
          ></span>
          {{ t.label }}
          <span class="text-[11px] text-gray-400">{{ t.count }}</span>
        </button>
      </div>
      <div class="flex w-full flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-gray-400">
        <span><span class="text-blue-600">进行中</span> = 还没开发完</span>
        <span><span class="text-amber-600">维护中</span> = 已上线，需要长期维护</span>
        <span><span class="text-emerald-600">已完成</span> = 开发完成，但仍可能产生维护工作</span>
        <span><span class="text-gray-500">已废弃</span> = 不再投入（仍保留在列表里）</span>
      </div>
    </div>

    <!-- 卡片 -->
    <div v-loading="loading" class="min-h-0 w-full flex-1 overflow-auto">
      <div class="grid grid-cols-1 gap-2 sm:grid-cols-2 2xl:grid-cols-3">
        <div
          v-for="p in filtered"
          :key="p.id"
          class="cursor-pointer rounded-xl border bg-white p-3.5 transition hover:border-primary/40 hover:shadow-md dark:border-gray-700 dark:bg-gray-900"
          @click="openDetail(p)"
        >
          <!-- 标题行 -->
          <div class="flex items-start gap-2">
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="truncate text-base font-semibold text-gray-800 dark:text-gray-100">{{ p.name }}</span>
                <span
                  class="flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium"
                  :class="statusMeta(p.status).cls"
                  :title="statusMeta(p.status).hint"
                >
                  <span class="h-1.5 w-1.5 rounded-full" :class="statusMeta(p.status).dot"></span>
                  {{ statusMeta(p.status).label }}
                </span>
              </div>
              <div class="mt-1 flex flex-wrap gap-x-3 text-xs text-gray-400">
                <span v-if="p.owner">👤 {{ p.owner }}</span>
                <span v-if="p.dept">🏢 {{ p.dept }}</span>
                <span v-if="p.code">#{{ p.code }}</span>
              </div>
            </div>
            <span
              class="shrink-0 rounded px-2 py-0.5 text-xs"
              :class="p.remainDays !== null && p.remainDays < 0 ? 'bg-rose-50 text-rose-600' : 'bg-gray-100 text-gray-500'"
            >
              {{ remainText(p) }}
            </span>
          </div>

          <!-- 工时占比条 -->
          <div class="mt-3">
            <div class="mb-1 flex items-baseline gap-1.5 text-xs">
              <span class="text-gray-400">工时占比</span>
              <span class="text-base font-semibold text-blue-600">{{ p.hours }}<span class="ml-0.5 text-xs font-normal">h</span></span>
              <span class="text-gray-400">/ 全部 {{ summary.hours ?? 0 }}h</span>
              <span class="ml-auto rounded bg-blue-50 px-1.5 py-0.5 font-medium text-blue-600 dark:bg-blue-900/30">
                {{ shareOf(p) }}%
              </span>
            </div>
            <div class="h-2 w-full overflow-hidden rounded-full bg-gray-100 dark:bg-gray-800">
              <div
                class="h-full rounded-full transition-all"
                :style="{ width: shareOf(p) + '%', backgroundColor: p.bugsOpen ? '#F59E0B' : '#3B82F6' }"
              ></div>
            </div>
          </div>

          <!-- 指标 -->
          <div class="mt-3 grid grid-cols-4 gap-1.5 text-center">
            <div class="rounded-lg bg-gray-50 py-1.5 dark:bg-gray-800">
              <div class="text-xs text-gray-400">工时</div>
              <div class="text-sm font-semibold text-blue-600">{{ p.hours }}h</div>
            </div>
            <div class="rounded-lg bg-gray-50 py-1.5 dark:bg-gray-800">
              <div class="text-xs text-gray-400">记录</div>
              <div class="text-sm font-semibold text-gray-700 dark:text-gray-200">{{ p.records }}</div>
            </div>
            <div class="rounded-lg bg-gray-50 py-1.5 dark:bg-gray-800">
              <div class="text-xs text-gray-400">Bug</div>
              <div class="text-sm font-semibold" :class="p.bugsOpen ? 'text-rose-600' : 'text-gray-700 dark:text-gray-200'">
                {{ p.bugsOpen }}/{{ p.bugsTotal }}
              </div>
            </div>
            <div class="rounded-lg bg-gray-50 py-1.5 dark:bg-gray-800">
              <div class="text-xs text-gray-400">近期记录</div>
              <div class="text-sm font-semibold text-gray-700 dark:text-gray-200">{{ p.lastWork ? p.lastWork.slice(5) : '—' }}</div>
            </div>
          </div>

          <!-- 底部 -->
          <div class="mt-2.5 flex items-center gap-2 text-xs text-gray-400">
            <span>周期 {{ p.startDate || '?' }} → {{ p.endDate || '?' }}</span>
            <div class="ml-auto flex gap-2.5">
              <a v-if="p.onlineUrl" :href="p.onlineUrl" target="_blank" class="text-primary" @click.stop>线上 ↗</a>
              <span class="cursor-pointer text-primary" @click.stop="goBugs(p)">Bug 列表</span>
            </div>
          </div>
        </div>
      </div>
    </div>
    <!-- 项目详情 -->
    <el-dialog
      v-model="detailOpen"
      @closed="resetEditState"
      width="760px"
      draggable
      append-to-body
      class="proj-detail-dialog"
      :show-close="true"
    >
      <template #header>
        <div class="flex flex-wrap items-center gap-2 pr-6">
          <span class="text-base font-semibold">{{ detail?.project?.name || '项目详情' }}</span>
          <el-tag v-if="detail?.project?.status" size="small" type="success" effect="light">
            {{ detail.project.status }}
          </el-tag>
          <el-tag v-if="detail?.project?.priority" size="small" type="warning" effect="plain">
            {{ detail.project.priority }}
          </el-tag>
          <span v-if="detail?.project?.code" class="text-xs text-gray-400">{{ detail.project.code }}</span>
        </div>
      </template>

      <div v-loading="detailLoading" class="max-h-[72vh] overflow-auto pr-1">
        <template v-if="detail">
          <!-- KPI -->
          <div class="mb-3 grid grid-cols-1 gap-2 sm:grid-cols-2 md:grid-cols-4">
            <div class="rounded-lg border border-blue-100 bg-blue-50/60 px-3 py-2 dark:border-blue-900 dark:bg-blue-950/30">
              <div class="text-[11px] text-gray-500">累计工时</div>
              <div class="mt-0.5 text-lg font-semibold text-blue-600">
                {{ detail.stats.hours }}<span class="ml-0.5 text-xs font-normal">h</span>
              </div>
            </div>
            <div class="rounded-lg border bg-gray-50 px-3 py-2 dark:border-gray-700 dark:bg-gray-800">
              <div class="text-[11px] text-gray-500">工作记录</div>
              <div class="mt-0.5 text-lg font-semibold text-gray-800 dark:text-gray-100">
                {{ detail.stats.records }}<span class="ml-0.5 text-xs font-normal text-gray-400">条</span>
              </div>
            </div>
            <div class="rounded-lg border border-rose-100 bg-rose-50/60 px-3 py-2 dark:border-rose-900 dark:bg-rose-950/30">
              <div class="text-[11px] text-gray-500">Bug（未关闭/总数）</div>
              <div class="mt-0.5 text-lg font-semibold text-rose-600">
                {{ detail.stats.bugsOpen }}<span class="text-xs font-normal text-gray-400">/{{ detail.stats.bugs }}</span>
              </div>
            </div>
            <div class="rounded-lg border bg-gray-50 px-3 py-2 dark:border-gray-700 dark:bg-gray-800">
              <div class="text-[11px] text-gray-500">{{ summary.planYear || year || '本年' }} 年计划</div>
              <div class="mt-0.5 text-lg font-semibold text-gray-800 dark:text-gray-100">
                {{ summary.plansDone ?? 0 }}<span class="text-xs font-normal text-gray-400">/{{ summary.plansTotal ?? 0 }}</span>
              </div>
            </div>
          </div>

          <!-- 编辑面板 -->
          <div v-if="editMode" class="mb-3 rounded-lg border border-primary/40 p-3 dark:border-blue-500/40">
            <el-form label-width="88px" size="small">
              <el-form-item label="项目名称">
                <el-input v-model="editForm.name" />
              </el-form-item>
              <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <el-form-item label="状态">
                  <el-select v-model="editForm.status" style="width: 100%">
                    <el-option v-for="s in STATUS_OPTS" :key="s" :label="s" :value="s" />
                  </el-select>
                </el-form-item>
                <el-form-item label="紧急度">
                  <el-select v-model="editForm.priority" style="width: 100%">
                    <el-option v-for="p in PRIORITY_OPTS" :key="p" :label="p" :value="p" />
                  </el-select>
                </el-form-item>
                <el-form-item label="开始日期">
                  <el-date-picker v-model="editForm.start_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
                </el-form-item>
                <el-form-item label="结束日期">
                  <el-date-picker v-model="editForm.end_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
                </el-form-item>
                <el-form-item label="负责人">
                  <el-select
                    v-model="editForm.owner_ids"
                    multiple
                    filterable
                    collapse-tags
                    collapse-tags-tooltip
                    placeholder="可选择多个负责人"
                    style="width: 100%"
                  >
                    <el-option
                      v-for="u in ownerOptions"
                      :key="u.id"
                      :label="u.name"
                      :value="u.id"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item label="负责部门">
                  <el-select
                    v-model="editForm.dept_ids"
                    multiple
                    filterable
                    collapse-tags
                    collapse-tags-tooltip
                    placeholder="可选择多个部门"
                    style="width: 100%"
                  >
                    <el-option
                      v-for="d in deptOptions"
                      :key="d.id"
                      :label="d.name"
                      :value="d.id"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item label="进度 %">
                  <el-input-number v-model="editForm.progress" :min="0" :max="100" style="width: 100%" />
                </el-form-item>
                <el-form-item label="线上地址">
                  <el-input v-model="editForm.online_url" placeholder="https://" />
                </el-form-item>
              </div>
              <el-form-item label="项目描述">
                <el-input v-model="editForm.description" type="textarea" :rows="2" />
              </el-form-item>
            </el-form>
          </div>

          <!-- 基本状态 -->
          <div
            v-if="!editMode"
            class="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg bg-gray-50 px-3 py-2 text-xs text-gray-600 dark:bg-gray-800 dark:text-gray-300"
          >
            <span>
              <span class="text-gray-400">周期</span>
              {{ detail.project.startDate || '未设开始' }}
              <span class="mx-1 text-gray-400">→</span>
              {{ detail.project.endDate || '未设结束' }}
            </span>
            <span><span class="text-gray-400">负责人</span> {{ detail.project.owner || '-' }}</span>
            <span><span class="text-gray-400">部门</span> {{ detail.project.dept || '-' }}</span>
            <span><span class="text-gray-400">进度</span> {{ detail.project.progress ?? 0 }}%</span>
          </div>

          <!-- 工程信息 -->
          <div class="mb-3 overflow-hidden rounded-lg border dark:border-gray-700">
            <div class="border-b bg-gray-50 px-3 py-1.5 text-xs font-medium text-gray-500 dark:border-gray-700 dark:bg-gray-800">
              工程信息
            </div>
            <table class="w-full table-fixed text-xs">
              <colgroup>
                <col style="width: 92px" />
                <col />
              </colgroup>
              <tbody>
                <tr class="border-b last:border-0 dark:border-gray-800">
                  <td class="bg-gray-50/70 px-3 py-1.5 text-gray-500 dark:bg-gray-800/60">本地文件</td>
                  <td class="truncate px-3 py-1.5 font-mono" :title="detail.info.localFile">
                    {{ detail.info.localFile || '-' }}
                  </td>
                </tr>
                <tr class="border-b last:border-0 dark:border-gray-800">
                  <td class="bg-gray-50/70 px-3 py-1.5 text-gray-500 dark:bg-gray-800/60">线上地址</td>
                  <td class="px-3 py-1.5">
                    <a
                      v-if="detail.info.onlineUrl"
                      :href="detail.info.onlineUrl"
                      target="_blank"
                      rel="noreferrer"
                      class="text-primary hover:underline"
                    >
                      {{ detail.info.onlineUrl }}
                    </a>
                    <span v-else class="text-gray-400">-</span>
                  </td>
                </tr>
                <tr class="border-b last:border-0 dark:border-gray-800">
                  <td class="bg-gray-50/70 px-3 py-1.5 text-gray-500 dark:bg-gray-800/60">svn</td>
                  <td class="truncate px-3 py-1.5 font-mono text-gray-600 dark:text-gray-300" :title="detail.info.svnUrl">
                    {{ detail.info.svnUrl || '-' }}
                  </td>
                </tr>
                <tr class="border-b last:border-0 dark:border-gray-800">
                  <td class="bg-gray-50/70 px-3 py-1.5 text-gray-500 dark:bg-gray-800/60">nginx</td>
                  <td class="truncate px-3 py-1.5 font-mono text-gray-600 dark:text-gray-300" :title="detail.info.nginxConf">
                    {{ detail.info.nginxConf || '-' }}
                  </td>
                </tr>
                <tr>
                  <td class="bg-gray-50/70 px-3 py-1.5 text-gray-500 dark:bg-gray-800/60">node</td>
                  <td class="px-3 py-1.5">
                    <span v-if="detail.info.nodeVersion" class="rounded bg-emerald-50 px-1.5 py-0.5 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">
                      v{{ detail.info.nodeVersion }}
                    </span>
                    <span v-else class="text-gray-400">-</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <!-- 最近记录 -->
          <div class="mb-3 overflow-hidden rounded-lg border dark:border-gray-700">
            <div class="flex items-center border-b bg-gray-50 px-3 py-1.5 text-xs font-medium text-gray-500 dark:border-gray-700 dark:bg-gray-800">
              最近记录
              <span class="ml-1 font-normal text-gray-400">（近 {{ detail.recentDays.length }} 条）</span>
            </div>
            <div
              v-for="(d, i) in detail.recentDays.slice(0, 8)"
              :key="i"
              class="flex items-center gap-2 border-b px-3 py-1.5 text-xs last:border-0 dark:border-gray-800"
            >
              <span class="w-20 shrink-0 font-mono text-gray-400">{{ d.date }}</span>
              <span class="min-w-0 flex-1 truncate" :title="d.content">{{ d.content || '-' }}</span>
              <span class="shrink-0 font-medium text-blue-600">{{ d.hours }}h</span>
            </div>
            <div v-if="!detail.recentDays.length" class="py-6 text-center text-xs text-gray-400">
              还没有工作记录
            </div>
          </div>

          <!-- 工作台账 -->
          <div class="mb-3 overflow-hidden rounded-lg border dark:border-gray-700">
            <div
              class="flex items-center border-b bg-gray-50 px-3 py-1.5 text-xs font-medium text-gray-500 dark:border-gray-700 dark:bg-gray-800"
            >
              工作台账
              <span class="ml-1 font-normal text-gray-400">
                （未解决 {{ detail.ledgerStats?.open ?? 0 }} · 已解决
                {{ detail.ledgerStats?.done ?? 0 }}）
              </span>
              <span
                class="ml-auto cursor-pointer text-[11px] text-primary hover:underline"
                @click="
                  detailOpen = false;
                  router.push('/work/ledger');
                "
                >去台账</span
              >
            </div>
            <div
              v-for="l in (detail.ledgers || []).slice(0, 8)"
              :key="l.id"
              class="flex items-center gap-2 border-b px-3 py-1.5 text-xs last:border-0 dark:border-gray-800"
              :class="
                ['已解决', '已完成', '关闭', '已关闭'].includes(l.status)
                  ? 'bg-emerald-50/70 dark:bg-emerald-900/10'
                  : ''
              "
            >
              <span class="w-20 shrink-0 font-mono text-gray-400">{{
                l.date
              }}</span>
              <span class="min-w-0 flex-1 truncate" :title="l.detail || l.title">
                <span v-if="l.category" class="mr-1 text-gray-400"
                  >[{{ l.category }}]</span
                >
                {{ l.title || '-' }}
              </span>
              <span
                v-if="l.priority"
                class="shrink-0 rounded px-1 text-[10px]"
                :class="
                  l.priority === '高'
                    ? 'bg-rose-100 text-rose-700'
                    : l.priority === '中'
                      ? 'bg-amber-100 text-amber-700'
                      : 'bg-emerald-100 text-emerald-700'
                "
                >{{ l.priority }}</span
              >
              <span
                class="w-14 shrink-0 rounded px-1 text-center text-[10px]"
                :class="
                  ['已解决', '已完成', '关闭', '已关闭'].includes(l.status)
                    ? 'bg-emerald-100 text-emerald-700'
                    : 'bg-rose-100 text-rose-700'
                "
                >{{ l.status || '待处理' }}</span
              >
            </div>
            <div
              v-if="!(detail.ledgers || []).length"
              class="py-6 text-center text-xs text-gray-400"
            >
              这个项目没有台账事项
            </div>
          </div>

          <!-- Bug -->
          <div class="overflow-hidden rounded-lg border dark:border-gray-700">
            <div class="flex items-center border-b bg-gray-50 px-3 py-1.5 text-xs font-medium text-gray-500 dark:border-gray-700 dark:bg-gray-800">
              Bug
              <span class="ml-1 font-normal text-gray-400">（{{ detail.bugs.length }} 条）</span>
            </div>
            <div
              v-for="b in detail.bugs.slice(0, 8)"
              :key="b.id"
              class="flex items-center gap-2 border-b px-3 py-1.5 text-xs last:border-0 dark:border-gray-800"
            >
              <span class="w-10 shrink-0 font-mono text-gray-400">#{{ b.id }}</span>
              <span class="min-w-0 flex-1 truncate" :title="b.title">{{ b.title }}</span>
              <el-tag size="small" :type="b.status === '已关闭' ? 'success' : b.status === '修改中' ? 'warning' : 'danger'">
                {{ b.status }}
              </el-tag>
            </div>
            <div v-if="!detail.bugs.length" class="py-6 text-center text-xs text-gray-400">
              这个项目没有 Bug 🎉
            </div>
          </div>
        </template>
      </div>

      <template #footer>
        <div class="flex flex-wrap items-center gap-2">
          <el-button
            size="small"
            @click="openOnline()"
            :disabled="!detail?.info?.onlineUrl"
          >
            打开线上
          </el-button>
          <el-button v-if="!editMode" size="small" type="primary" @click="startEdit">编辑</el-button>
          <el-button v-if="editMode" size="small" type="primary" :loading="saving" @click="saveEdit">保存</el-button>
          <el-button v-if="editMode" size="small" @click="editMode = false">取消</el-button>
          <el-button v-if="!editMode" size="small" type="primary" plain @click="detailOpen = false; router.push('/project/info')">
            去项目信息编辑
          </el-button>
          <el-button class="ml-auto" size="small" @click="detailOpen = false">关闭</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>
