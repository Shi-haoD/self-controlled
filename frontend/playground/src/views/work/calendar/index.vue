<script lang="ts" setup>
/**
 * 工作记录 · 日历
 * 工作日 / 周末 / 法定节假日 / 调休补班，叠加日常记录与自定义日程（可设提醒）
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { useRoute } from 'vue-router';

import { ElMessage, ElMessageBox } from 'element-plus';

import { bizApi } from '#/api/biz';
import AttachmentField from '#/components/attachment-field/index.vue';
import { calendarApi, type CalDay, type CalEvent } from '#/api/calendar';

const route = useRoute();

const today = new Date();
const year = ref(today.getFullYear());
const month = ref(today.getMonth() + 1);
const days = ref<CalDay[]>([]);
const summary = ref<any>({});
const leaveDialog = ref(false);
const leaveSaving = ref(false);
const leaveForm = reactive({ annual_days: 5, welfare_days: 3, comp_days: 0 });

const compInfo = computed(() => {
  const c: any = (summary.value?.leaves || []).find((x: any) => x.kind === 'comp') || {};
  return {
    overtime_days: c.overtime_days ?? 0,
    used_days: c.used_days ?? 0,
    manual_days: c.manual_days ?? 0,
    left_days: c.left_days ?? 0,
  };
});

function fmtDays(v: any) {
  const n = Number(v ?? 0);
  if (!Number.isFinite(n)) return '0';
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}

function openLeave() {
  const list = summary.value?.leaves || [];
  const getDays = (k: string, d: number) => Number(list.find((i: any) => i.kind === k)?.total_days ?? d);
  leaveForm.annual_days = getDays('annual', 5);
  leaveForm.welfare_days = getDays('welfare', 3);
  const comp: any = list.find((i: any) => i.kind === 'comp') || {};
  leaveForm.comp_days = Number(comp.left_days ?? 0);
  leaveDialog.value = true;
}

async function saveLeave() {
  leaveSaving.value = true;
  try {
    await calendarApi.saveLeaves({
      year: year.value,
      annual_days: Number(leaveForm.annual_days) || 0,
      welfare_days: Number(leaveForm.welfare_days) || 0,
      comp_days:
        Number(leaveForm.comp_days) - Number(compInfo.value.overtime_days) + Number(compInfo.value.used_days),
    });
    ElMessage.success('假期额度已保存');
    leaveDialog.value = false;
    await load();
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e?.message || e));
  } finally {
    leaveSaving.value = false;
  }
}
const loading = ref(false);

const options = ref<Record<string, string[]>>({});

const recordDialog = ref(false);
const recordSaving = ref(false);
const recordForm = reactive<any>({
  id: null,
  work_date: '',
  project: '',
  content: '',
  work_type: '',
  difficulty: '',
  urgency: '',
  plan_hours: null,
  actual_hours: null,
  rest_type: '',
  rest_hours: null,
  remark: '',
});

// ---- 工作台账（日历里直接记） ----
const ledgerDialog = ref(false);
const ledgerSaving = ref(false);
const ledgerForm = reactive<any>({
  id: null as number | null,
  record_date: '',
  project: '',
  title: '',
  category: '缺失功能',
  priority: '中',
  status: '待处理',
  source: '',
  owner_names: [] as string[],
  detail: '',
});

// 台账状态筛选：只影响日历格子里的台账标记，不隐藏工时、日程等其他信息。
const ledgerFocus = ref<'all' | 'open' | 'done'>('all');
// 当天台账抽屉里，已解决默认折叠；如果当天没有未解决台账则直接展开。
const ledgerShowDone = ref(false);

const selected = ref<CalDay | null>(null);
const drawerVisible = ref(false);
const dialogVisible = ref(false);

const COLOR_PRESETS = [
  '#3B82F6',
  '#10B981',
  '#F59E0B',
  '#EF4444',
  '#8B5CF6',
  '#EC4899',
  '#0EA5E9',
  '#64748B',
];

const eventForm = reactive<any>({
  id: null,
  title: '',
  event_date: '',
  start_time: '',
  end_time: '',
  color: '#3B82F6',
  category: '日程',
  desc: '',
  remindAt: '',
});

const leading = computed(() => (days.value.length ? days.value[0]!.weekday : 0));
const trailing = computed(() => {
  if (!days.value.length) return 0;
  return 6 - days.value[days.value.length - 1]!.weekday;
});
const monthLabel = computed(() => `${year.value} 年 ${month.value} 月`);

const kindMeta: Record<string, { label: string; chip: string; cell: string }> = {
  work: { label: '工作日', chip: 'bg-blue-50 text-blue-600', cell: '' },
  weekend: { label: '周末', chip: 'bg-emerald-50 text-emerald-600', cell: 'bg-emerald-50/40' },
  holiday: { label: '节假日', chip: 'bg-rose-50 text-rose-600', cell: 'bg-rose-50/50' },
  makeup: { label: '补班', chip: 'bg-amber-50 text-amber-700', cell: 'bg-amber-50/50' },
};

async function load() {
  loading.value = true;
  try {
    const res: any = await calendarApi.month(year.value, month.value);
    days.value = res?.days || [];
    summary.value = res?.summary || {};
    const dateParam = route.query.date as string;
    if (dateParam) {
      const d = days.value.find((x) => x.date === dateParam);
      if (d) openDay(d);
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载日历失败');
  } finally {
    loading.value = false;
  }
}

function prevMonth() {
  if (month.value === 1) {
    month.value = 12;
    year.value -= 1;
  } else {
    month.value -= 1;
  }
  load();
}

function nextMonth() {
  if (month.value === 12) {
    month.value = 1;
    year.value += 1;
  } else {
    month.value += 1;
  }
  load();
}

/* ---------------- 滚轮切月（缓冲：一次手势只翻一页） ---------------- */
let wheelAcc = 0;
let wheelIdleTimer: any = null;
let lastSwitchAt = 0;

function onWheelMonth(e: WheelEvent) {
  // Ctrl/⌘ + 滚轮留给浏览器缩放
  if (e.ctrlKey || e.metaKey) return;

  // 刚翻过页的 650ms 内不再响应，防止惯性滚动连翻
  if (Date.now() - lastSwitchAt < 650) return;

  // 累加同一手势内的滚动量；方向变了就重新开始
  if (Math.sign(e.deltaY) !== Math.sign(wheelAcc)) wheelAcc = 0;
  wheelAcc += e.deltaY;

  // 等手势停止（180ms 无新事件）再决定翻不翻
  clearTimeout(wheelIdleTimer);
  wheelIdleTimer = setTimeout(() => {
    const acc = wheelAcc;
    wheelAcc = 0;
    if (Math.abs(acc) < 40) return; // 太小的抖动忽略
    lastSwitchAt = Date.now();
    if (acc > 0) nextMonth();
    else prevMonth();
  }, 180);
}

function goToday() {
  const t = new Date();
  year.value = t.getFullYear();
  month.value = t.getMonth() + 1;
  load();
}

function openDay(d: CalDay) {
  selected.value = d;
  ledgerShowDone.value = !(d.ledgers || []).some((it) => !it.done);
  drawerVisible.value = true;
}

function refreshSelected() {
  if (!selected.value) return;
  selected.value = days.value.find((x) => x.date === selected.value!.date) || null;
}

function openCreate(d?: CalDay | null) {
  Object.assign(eventForm, {
    id: null,
    title: '',
    event_date: d?.date || selected.value?.date || new Date().toISOString().slice(0, 10),
    start_time: '',
    end_time: '',
    color: '#3B82F6',
    category: '日程',
    desc: '',
    remindAt: '',
  });
  dialogVisible.value = true;
}

function editEvent(e: CalEvent, date?: string) {
  Object.assign(eventForm, {
    id: e.id,
    title: e.title,
    event_date: date || selected.value?.date || '',
    start_time: e.startTime || '',
    end_time: e.endTime || '',
    color: e.color || '#3B82F6',
    category: e.category || '日程',
    desc: e.desc || '',
    remindAt: e.remindAt ? e.remindAt.slice(0, 16) : '',
  });
  dialogVisible.value = true;
}

async function saveEvent() {
  if (!eventForm.title) return ElMessage.warning('请填写标题');
  const body = {
    title: eventForm.title,
    event_date: eventForm.event_date,
    startTime: eventForm.start_time,
    endTime: eventForm.end_time,
    color: eventForm.color,
    category: eventForm.category,
    desc: eventForm.desc,
    remindAt: eventForm.remindAt || null,
  };
  try {
    if (eventForm.id) {
      await calendarApi.updateEvent(eventForm.id, body);
    } else {
      await calendarApi.createEvent(body);
    }
    ElMessage.success('已保存');
    dialogVisible.value = false;
    await load();
    refreshSelected();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  }
}

/** 日程提醒：手动标记已读（之后不再弹提醒） */
async function ackEvent(e: CalEvent) {
  try {
    await calendarApi.ack(e.id);
    (e as any).remindDone = true;
    ElMessage.success('已标记已读，不再提醒');
    await load();
    refreshSelected();
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.message || '操作失败');
  }
}

async function removeEvent(e: CalEvent) {
  try {
    await ElMessageBox.confirm(`删除日程「${e.title}」？`, '删除确认', { type: 'warning' });
  } catch {
    return;
  }
  await calendarApi.deleteEvent(e.id);
  ElMessage.success('已删除');
  await load();
  refreshSelected();
}

/** 打开某天的「记一笔」 */
function openRecord(date?: string | null, item?: any) {
  const d = date || selected.value?.date || new Date().toISOString().slice(0, 10);
  Object.assign(recordForm, {
    id: item?.id ?? null,
    work_date: d,
    project: item?.project || '',
    content: item?.content || '',
    work_type: item?.workType || (item?.restType && !item?.content ? '' : '新增需求'),
    difficulty: item?.difficulty || (item?.restType && !item?.content ? '' : '简单'),
    urgency: item?.urgency || (item?.restType && !item?.content ? '' : '低'),
    plan_hours: item?.planHours ?? null,
    actual_hours: item?.hours ?? null,
    rest_type: item?.restType || '',
    rest_hours: item?.restHours ?? null,
    remark: item?.remark || '',
    attachments: Array.isArray(item?.attachments) ? [...item.attachments] : [],
  });
  recordDialog.value = true;
}

function openAttach(u: string) {
  if (u) window.open(u, '_blank');
}

function restOfDay(d: any) {
  const it = (d?.items || []).find((x: any) => Number(x.restHours) > 0);
  if (!it) return '';
  return `${it.restType || '休息'} ${Number(it.restHours)}h`;
}
function weekdayOf(date: string) {
  const names = ['日', '一', '二', '三', '四', '五', '六'];
  const d = new Date(`${date}T00:00:00`);
  return Number.isNaN(d.getTime()) ? '' : `周${names[d.getDay()]}`;
}
function attachCountOf(d: any) {
  const items: any[] = d?.items || [];
  return items.reduce((a, it) => a + (Array.isArray(it.attachments) ? it.attachments.length : 0), 0);
}

// 抽屉里直接给某条记录传附件（图片 / 文件）
function quickUpload(row: any) {
  const input = document.createElement('input');
  input.type = 'file';
  input.multiple = true;
  input.accept =
    '.jpg,.jpeg,.png,.gif,.webp,.bmp,.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,.md,.csv,.zip,.rar,.7z';
  input.onchange = async () => {
    const files = Array.from(input.files || []);
    if (!files.length) return;
    try {
      const list = [...((row as any).attachments || [])];
      let ok = 0;
      for (const f of files) {
        if (f.size > 20 * 1024 * 1024) {
          ElMessage.warning(`${f.name} 超过 20MB，已跳过`);
          continue;
        }
        const r: any = await bizApi.uploadDailyFile(f);
        if (r) {
          list.push({ name: r.name, url: r.url, size: r.size, type: r.type });
          ok += 1;
        }
      }
      if (!ok) return;
      await bizApi.update('biz', 'daily', row.id, { attachments: list });
      ElMessage.success(`已上传 ${ok} 个附件`);
      const keepDate = selected.value?.date;
      await load();
      if (keepDate) {
        const d = days.value.find((x: any) => x.date === keepDate);
        if (d) openDay(d);
      }
    } catch (err: any) {
      ElMessage.error(err?.message || err?.response?.data?.message || '上传失败');
    }
  };
  input.click();
}

// 选了休息类型 且 休息时长 > 0 → 自动清除工作类型/难易程度/紧急程度（以及项目）
function clearWorkMetaForRest() {
  if (!recordForm.rest_type) return;
  if (!(Number(recordForm.rest_hours) > 0)) return;
  if (recordForm.content) return; // 有工作内容的半日假保留工作信息
  recordForm.project = '';
  recordForm.work_type = '';
  recordForm.difficulty = '';
  recordForm.urgency = '';
}
function onRestTypeChange() {
  clearWorkMetaForRest();
}
function onRestChange() {
  clearWorkMetaForRest();
}

async function saveRecord() {  if (!recordForm.work_date) return ElMessage.warning('请选择日期');
  if (!recordForm.content && !recordForm.rest_type) {
    return ElMessage.warning('工作内容或休息类型至少填一个');
  }
  // 纯休息行清掉项目关联信息
  if (recordForm.rest_type && !recordForm.content) {
    recordForm.project = '';
    recordForm.work_type = '';
    recordForm.difficulty = '';
    recordForm.urgency = '';
  }
  recordSaving.value = true;
  try {
    const body: any = {
      work_date: recordForm.work_date,
      project: recordForm.project || null,
      content: recordForm.content || null,
      work_type: recordForm.work_type || null,
      difficulty: recordForm.difficulty || null,
      urgency: recordForm.urgency || null,
      plan_hours: recordForm.plan_hours ?? null,
      actual_hours: recordForm.actual_hours ?? null,
      rest_type: recordForm.rest_type || null,
      rest_hours: recordForm.rest_hours ?? null,
      remark: recordForm.remark || null,
      attachments: recordForm.attachments || [],
    };
    if (recordForm.id) {
      await bizApi.update('biz', 'daily', recordForm.id, body);
    } else {
      await bizApi.create('biz', 'daily', body);
    }
    ElMessage.success('已保存');
    recordDialog.value = false;
    await load();
    refreshSelected();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    recordSaving.value = false;
  }
}

async function removeRecord(item: any) {
  try {
    await ElMessageBox.confirm(`删除这条记录？（${item.project || '无项目'} ${item.hours || 0}h）`, '删除确认', {
      type: 'warning',
    });
  } catch {
    return;
  }
  await bizApi.remove('biz', 'daily', item.id);
  ElMessage.success('已删除');
  await load();
  refreshSelected();
}

// ---- 工作台账：改/删只给创建人（管理员不拦） ----
// 权限以服务端 canEdit 为准（管理员、创建人、无创建人的历史台账由后端判定）。
// 不能从 localStorage 猜用户身份：Vben 的登录用户信息只保存在 Pinia userStore 中。
function ledgerOwnerList(value: unknown): string[] {
  return [
    ...new Set(
      String(value || '')
        .split(/[、,，;；]+/)
        .map((name) => name.trim())
        .filter(Boolean),
    ),
  ];
}
function canEditLedger(it: any) {
  return it?.canEdit === true;
}

// ---- 工作台账：打开 / 保存 / 删除 ----
function openLedger(date?: string | null, item?: any) {
  const d = date || selected.value?.date || new Date().toISOString().slice(0, 10);
  Object.assign(ledgerForm, {
    id: item?.id ?? null,
    record_date: d,
    project: item?.project || '',
    title: item?.title || '',
    category: item?.category || '缺失功能',
    priority: item?.priority || '中',
    status: item?.status || '待处理',
    source: item?.source || '',
    owner_names: ledgerOwnerList(item?.ownerNames),
    detail: item?.detail || '',
  });
  ledgerDialog.value = true;
}

async function saveLedger() {
  if (!ledgerForm.title || !String(ledgerForm.title).trim())
    return ElMessage.warning('请填写「缺失功能 / 待办事项」');
  if (!ledgerForm.record_date) return ElMessage.warning('请选择日期');
  ledgerSaving.value = true;
  const openBefore = selectedOpenLedgers.value.length;
  const body = {
    record_date: ledgerForm.record_date,
    project: ledgerForm.project || null,
    title: String(ledgerForm.title).trim(),
    category: ledgerForm.category || null,
    priority: ledgerForm.priority || null,
    status: ledgerForm.status || null,
    source: ledgerForm.source || null,
    owner_names: ledgerForm.owner_names?.length ? ledgerForm.owner_names.join('、') : null,
    detail: ledgerForm.detail || null,
  };
  try {
    if (ledgerForm.id) await bizApi.update('biz', 'ledgers', ledgerForm.id, body);
    else await bizApi.create('biz', 'ledgers', body);
    ElMessage.success('台账已保存');
    ledgerDialog.value = false;
    await load();
    refreshSelected();
    if (openBefore > 0 && selectedOpenLedgers.value.length === 0 && selectedDoneLedgers.value.length > 0) {
      ledgerShowDone.value = true;
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    ledgerSaving.value = false;
  }
}

async function removeLedger(it: any) {
  try {
    await ElMessageBox.confirm(`删除台账「${it.title}」？`, '删除确认', { type: 'warning' });
  } catch {
    return;
  }
  try {
    const openBefore = selectedOpenLedgers.value.length;
    await bizApi.remove('biz', 'ledgers', it.id);
    ElMessage.success('已删除');
    await load();
    refreshSelected();
    if (openBefore > 0 && selectedOpenLedgers.value.length === 0 && selectedDoneLedgers.value.length > 0) {
      ledgerShowDone.value = true;
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

const ledgerSummary = computed(() => {
  const total = Math.max(0, Number(summary.value?.ledgerCount ?? 0));
  const open = Math.min(total, Math.max(0, Number(summary.value?.ledgerOpen ?? 0)));
  return {
    total,
    open,
    done: Math.max(0, total - open),
    donePct: total ? Math.round(((total - open) / total) * 100) : 0,
  };
});

function ledgerOpenOf(d: CalDay) {
  return Math.max(0, Number(d.ledgerOpen ?? 0));
}

function ledgerDoneOf(d: CalDay) {
  return Math.max(0, Number(d.ledgerCount ?? 0) - ledgerOpenOf(d));
}

function ledgerOpenItems(d: CalDay) {
  return (d.ledgers || []).filter((it) => !it.done);
}

function ledgerOpenTitle(d: CalDay) {
  return ledgerOpenItems(d)[0]?.title || '';
}

const selectedOpenLedgers = computed(() => (selected.value?.ledgers || []).filter((it) => !it.done));
const selectedDoneLedgers = computed(() => (selected.value?.ledgers || []).filter((it) => it.done));
const ledgerGroups = computed(() => [
  { key: 'open', done: false, label: '未解决', items: selectedOpenLedgers.value },
  { key: 'done', done: true, label: '已解决', items: selectedDoneLedgers.value },
].filter((group) => group.items.length > 0));

function toggleResolvedLedgers() {
  ledgerShowDone.value = !ledgerShowDone.value;
}

onMounted(async () => {
  await load();
  try {
    options.value = await bizApi.options();
  } catch {
    options.value = {};
  }
});
</script>

<template>
  <div class="calendar-page flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <!-- 顶栏 -->
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <el-button-group size="small">
        <el-button @click="prevMonth">‹ 上月</el-button>
        <el-button @click="goToday">今天</el-button>
        <el-button @click="nextMonth">下月 ›</el-button>
      </el-button-group>
      <span class="ml-1 text-base font-medium">{{ monthLabel }}</span>
      <div class="ml-3 flex flex-wrap items-center gap-1.5 text-[11px]">
        <span class="rounded px-1.5 py-0.5" :class="kindMeta.work.chip">工作日 {{ summary.workDays ?? 0 }}</span>
        <span class="rounded px-1.5 py-0.5" :class="kindMeta.weekend.chip">周末 {{ summary.weekendDays ?? 0 }}</span>
        <span class="rounded px-1.5 py-0.5" :class="kindMeta.holiday.chip">节假日 {{ summary.holidayDays ?? 0 }}</span>
        <span class="rounded px-1.5 py-0.5" :class="kindMeta.makeup.chip">补班 {{ summary.makeupDays ?? 0 }}</span>
        <span
          v-for="lv in summary.leaves || []"
          :key="lv.kind"
          class="rounded px-1.5 py-0.5"
          :class="lv.kind === 'annual' ? 'bg-emerald-50 text-emerald-700' : lv.kind === 'welfare' ? 'bg-sky-50 text-sky-700' : 'bg-violet-50 text-violet-700'"
          :title="`${lv.name}：剩余 ${fmtDays(lv.left_days)} 天 / 共 ${fmtDays(lv.total_days)} 天（已用 ${fmtDays(lv.used_days)} 天）`"
        >{{ lv.name }} {{ fmtDays(lv.left_days) }}/{{ fmtDays(lv.total_days) }}天</span>
        <span class="ml-2 text-gray-500">工时 {{ summary.hours ?? 0 }}h</span>
        <span class="text-orange-500">休息 {{ summary.restHours ?? 0 }}h</span>
        <span class="text-orange-600">休息 {{ summary.restDays ?? 0 }} 天</span>
        <span class="text-amber-600">请假 {{ summary.leaveDays ?? 0 }} 天</span>
        <span class="text-gray-500">日程 {{ summary.eventCount ?? 0 }}</span>
      </div>
      <span class="ml-2 text-[11px] text-gray-400">滚轮切换月份</span>
      <div class="ml-auto">
        <el-button size="small" @click="openLeave()">假期设置</el-button>
        <el-button size="small" type="primary" @click="openCreate(null)">+ 新建日程</el-button>
      </div>
    </div>

    <!-- 本月工作台账概览：状态一眼可见，并可只筛选日历格子里的台账标记 -->
    <div
      v-if="ledgerSummary.total > 0"
      class="ledger-board flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-lg border border-gray-200 bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
      aria-label="本月工作台账概览"
    >
      <div class="flex items-center gap-1.5 text-sm font-semibold">
        <span aria-hidden="true">📋</span>
        <span>本月台账</span>
        <span class="font-normal text-gray-400">{{ ledgerSummary.total }} 条</span>
      </div>
      <div
        class="inline-flex items-center gap-0.5 rounded-lg bg-gray-100 p-0.5 dark:bg-gray-800"
        role="group"
        aria-label="按台账状态筛选日历标记"
      >
        <button
          type="button"
          class="ledger-filter"
          :class="ledgerFocus === 'all' ? 'is-active is-neutral' : ''"
          :aria-pressed="ledgerFocus === 'all'"
          @click="ledgerFocus = 'all'"
        >全部 {{ ledgerSummary.total }}</button>
        <button
          type="button"
          class="ledger-filter"
          :class="ledgerFocus === 'open' ? 'is-active is-open' : 'is-open-idle'"
          :aria-pressed="ledgerFocus === 'open'"
          @click="ledgerFocus = 'open'"
        ><span class="ledger-dot" aria-hidden="true">●</span>未解决 {{ ledgerSummary.open }}</button>
        <button
          type="button"
          class="ledger-filter"
          :class="ledgerFocus === 'done' ? 'is-active is-done' : 'is-done-idle'"
          :aria-pressed="ledgerFocus === 'done'"
          @click="ledgerFocus = 'done'"
        ><span class="ledger-dot" aria-hidden="true">✓</span>已解决 {{ ledgerSummary.done }}</button>
      </div>
      <div class="flex items-center gap-2" title="已解决占比">
        <span class="ledger-progress" aria-hidden="true"><i :style="{ width: ledgerSummary.donePct + '%' }"></i></span>
        <span class="text-[11px] text-gray-500">已解决 {{ ledgerSummary.donePct }}%</span>
      </div>
      <span class="ledger-board-hint text-[11px] text-gray-400">
        {{ ledgerFocus === 'open' ? '只显示未解决的台账标记' : ledgerFocus === 'done' ? '只显示已解决的台账标记' : '红色为未解决 · 绿色为已解决 · 点击日期看明细' }}
      </span>
    </div>

    <!-- 12 月：年假/福利假将于 1 月 1 日清零的提醒 -->
    <div
      v-if="summary.leaveReminder"
      class="rounded border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs text-amber-800"
    >
      ⚠ {{ summary.leaveReminder.text }}
      <span class="ml-2 text-amber-600">（公司福利假 / 法定年假 每年 1 月 1 日按额度重置）</span>
    </div>

    <!-- 星期头 -->
    <div class="hidden grid-cols-7 gap-1 text-center text-xs text-gray-400 sm:grid">
      <div v-for="w in ['周一', '周二', '周三', '周四', '周五', '周六', '周日']" :key="w">{{ w }}</div>
    </div>

    <!-- 窄屏（<640px）：日历格子太挤，改成按天列表 -->
    <div v-loading="loading" class="min-h-0 flex-1 space-y-1 overflow-y-auto sm:hidden">
      <div
        v-for="d in days"
        :key="'m' + d.date"
        class="cursor-pointer rounded border bg-white px-2.5 py-2 dark:border-gray-700 dark:bg-gray-900"
        :class="[kindMeta[d.kind]?.cell, d.isToday ? 'ring-2 ring-primary' : '']"
        @click="openDay(d)"
      >
        <div class="flex items-center gap-1.5">
          <span class="text-sm font-semibold">{{ d.date.slice(5) }}</span>
          <span class="text-[11px] text-gray-400">{{ weekdayOf(d.date) }}</span>
          <span
            v-if="d.kind !== 'work'"
            class="rounded px-1 text-[10px]"
            :class="kindMeta[d.kind]?.chip"
          >{{ d.holidayName || kindMeta[d.kind]?.label }}</span>
          <span v-if="attachCountOf(d) > 0" class="rounded bg-sky-100 px-1 text-[10px] text-sky-600">📎{{ attachCountOf(d) }}</span>
          <span class="ml-auto text-[11px] text-gray-500">{{ d.record?.hours ? d.record.hours + 'h' : '' }}</span>
        </div>
        <div v-if="d.record?.projects?.length" class="mt-0.5 truncate text-[11px] text-gray-500">{{ d.record.projects.join(' / ') }}</div>
        <div v-else-if="restOfDay(d)" class="mt-0.5 text-[11px] text-amber-600">{{ restOfDay(d) }}</div>
        <div v-if="d.items?.length" class="mt-0.5 text-[11px] text-gray-400">
              共 {{ d.items.length }} 条记录
            </div>
      </div>
    </div>
    <!-- 月网格（滚轮翻月，带 0.7s 缓冲） -->
    <div v-loading="loading" class="calendar-grid-wrap min-h-0 w-full flex-1" @wheel.prevent="onWheelMonth">
      <div class="hidden h-full grid-cols-7 grid-rows-6 gap-1 sm:grid">
        <div v-for="i in leading" :key="'l' + i"></div>

        <div
          v-for="d in days"
          :key="d.date"
          class="group flex min-h-0 cursor-pointer flex-col gap-0.5 overflow-hidden rounded border bg-white p-1.5 transition hover:border-primary hover:shadow-sm dark:border-gray-700 dark:bg-gray-900"
          :class="[kindMeta[d.kind]?.cell, d.isToday ? 'ring-2 ring-primary' : '']"
          @click="openDay(d)"
        >
          <div class="flex items-center gap-1">
            <span
              class="flex h-5 min-w-5 items-center justify-center rounded px-1 text-xs font-medium"
              :class="d.isToday ? 'bg-primary text-white' : 'text-gray-700 dark:text-gray-200'"
            >
              {{ d.day }}
            </span>
            <span
              v-if="d.kind !== 'work'"
              class="truncate rounded px-1 text-[10px]"
              :class="kindMeta[d.kind]?.chip"
            >
              {{ d.holidayName || kindMeta[d.kind]?.label }}
            </span>
            <span class="ml-auto flex items-center gap-1">
              <span
                v-if="attachCountOf(d) > 0"
                class="rounded bg-sky-100 px-1 text-[10px] text-sky-600"
                :title="`${attachCountOf(d)} 个附件`"
              >
                📎{{ attachCountOf(d) }}
              </span>
              <span v-if="d.record.hours > 0" class="text-[10px] font-medium text-blue-600">
                {{ d.record.hours }}h
              </span>
              <span
                class="hidden rounded px-1 text-[10px] text-primary group-hover:inline"
                title="记一笔"
                @click.stop="openRecord(d.date)"
              >
                + 记
              </span>
            </span>
            <span
              v-if="d.record.restHours > 0"
              class="rounded px-1 text-[10px] text-orange-600"
              :class="d.record.hours > 0 ? '' : 'ml-auto'"
              :title="(d.record.restTypes || []).join(' / ')"
            >
              休{{ d.record.restHours }}h
            </span>
          </div>

          <!-- 台账状态：红色「未解决」优先显示并可预览第一条待办；绿色「已解决」与它明确分开 -->
          <div
            v-if="d.ledgerCount && ((ledgerFocus !== 'done' && ledgerOpenOf(d) > 0) || (ledgerFocus !== 'open' && ledgerDoneOf(d) > 0))"
            class="ledger-cell-status flex flex-wrap items-center gap-1"
          >
            <span
              v-if="ledgerFocus !== 'done' && ledgerOpenOf(d) > 0"
              class="ledger-cell-pill is-open"
              :title="'未解决 ' + ledgerOpenOf(d) + ' 条，点击查看当天台账'"
            ><span aria-hidden="true">●</span> 未解决 {{ ledgerOpenOf(d) }}</span>
            <span
              v-if="ledgerFocus !== 'open' && ledgerDoneOf(d) > 0"
              class="ledger-cell-pill is-done"
              :title="'已解决 ' + ledgerDoneOf(d) + ' 条，点击查看当天台账'"
            ><span aria-hidden="true">✓</span> 已解决 {{ ledgerDoneOf(d) }}</span>
          </div>
          <div
            v-if="ledgerFocus !== 'done' && ledgerOpenOf(d) > 0 && ledgerOpenTitle(d)"
            class="ledger-open-preview"
            :title="ledgerOpenTitle(d)"
          >
            <span class="ledger-open-mark" aria-hidden="true">●</span>
            <span class="min-w-0 flex-1 truncate">{{ ledgerOpenTitle(d) }}</span>
            <span v-if="ledgerOpenOf(d) > 1" class="shrink-0 font-semibold">+{{ ledgerOpenOf(d) - 1 }}</span>
          </div>

          <div v-if="d.record.restTypes?.length" class="flex flex-wrap items-center gap-0.5">
            <span
              v-for="rt in d.record.restTypes"
              :key="rt"
              class="rounded px-1 text-[10px]"
              :class="rt.includes('请假') ? 'bg-amber-100 text-amber-700' : rt === '双休' || rt === '单休' ? 'bg-emerald-100 text-emerald-700' : rt === '加班' ? 'bg-rose-100 text-rose-700' : 'bg-gray-100 text-gray-600'"
            >
              {{ rt }}
            </span>
            <span
              v-if="d.record.restSource"
              class="rounded px-1 text-[10px]"
              :class="d.record.restSource === '自动补' ? 'bg-indigo-100 text-indigo-600' : d.record.restSource === '导入' ? 'bg-sky-100 text-sky-600' : 'bg-gray-100 text-gray-400'"
              :title="d.record.restSource === '自动补' ? '由自动化任务补录' : d.record.restSource === '导入' ? 'Excel 导入的历史数据' : '手动填写'"
            >
              {{ d.record.restSource === '自动补' ? '自动' : d.record.restSource === '导入' ? '导入' : '手填' }}
            </span>
          </div>

          <div
            v-if="d.record.count"
            class="overflow-hidden text-[10px] leading-[1.35] text-gray-400"
            style="display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; word-break: break-all"
            :title="d.record.projects.join(' / ')"
          >
            {{ d.record.projects.join(' / ') }}
          </div>

          <div class="mt-auto flex flex-col gap-0.5">
            <div
              v-for="e in d.events.slice(0, 2)"
              :key="e.id"
              class="truncate rounded px-1 text-[10px] text-white hover:opacity-80"
              :style="{ backgroundColor: e.color || '#3B82F6' }"
              :title="`${e.title}（点击编辑）`"
              @click.stop="editEvent(e, d.date)"
            >
              {{ e.startTime ? e.startTime + ' ' : '' }}{{ e.title }}
            </div>
            <div v-if="d.events.length > 2" class="text-[10px] text-gray-400">
              +{{ d.events.length - 2 }} 条
            </div>
          </div>
        </div>

        <div v-for="i in trailing" :key="'t' + i"></div>
      </div>
    </div>

    <!-- 当天详情 -->
    <el-drawer v-model="drawerVisible" :size="480" :title="selected?.date || '日程'">
      <template v-if="selected">
        <div class="mb-3 flex flex-wrap items-center gap-2 text-xs">
          <el-tag size="small" :type="selected.kind === 'holiday' ? 'danger' : selected.kind === 'work' ? 'primary' : 'success'">
            {{ selected.holidayName || kindMeta[selected.kind]?.label }}
          </el-tag>
          <span class="text-gray-500">{{ selected.weekName }}</span>
          <span v-if="selected.record.hours" class="text-blue-600">工时 {{ selected.record.hours }}h</span>
          <span v-if="selected.record.restHours" class="text-orange-500">休息 {{ selected.record.restHours }}h</span>
        </div>

        <div class="mb-4">
          <div class="mb-1 flex items-center text-xs font-medium text-gray-500">
            当天工作记录
            <el-button class="ml-auto" size="small" link type="primary" @click="openRecord(selected.date)">
              + 添加记录
            </el-button>
          </div>
          <div
            v-for="it in selected.items"
            :key="it.id"
            class="mb-1 rounded border px-2 py-1.5 text-xs dark:border-gray-700"
          >
            <div class="flex flex-wrap items-center gap-2">
              <span class="font-medium">{{ it.project || '（无项目）' }}</span>
              <span v-if="it.workType" class="rounded bg-gray-100 px-1 dark:bg-gray-700">{{ it.workType }}</span>
              <span class="ml-auto text-blue-600">{{ it.hours }}h</span>
              <el-button link size="small" @click="openRecord(selected.date, it)">改</el-button>
              <el-button link size="small" type="danger" @click="removeRecord(it)">删</el-button>
            </div>
            <div v-if="it.content" class="mt-0.5 text-gray-500">{{ it.content }}</div>
            <div v-if="it.restType" class="mt-0.5">
              <span class="rounded bg-amber-100 px-1 text-amber-700">{{ it.restType }}</span>
              <span class="ml-1 text-orange-500">休息 {{ it.restHours }}h</span>
            </div>
            <div
              v-if="(it as any).attachments && (it as any).attachments.length"
              class="mt-1 flex flex-wrap items-center gap-1"
            >
              <template v-for="a in (it as any).attachments" :key="a.url">
                <img
                  v-if="a.type === 'image'"
                  :src="a.url"
                  :alt="a.name"
                  :title="a.name"
                  class="h-9 w-9 cursor-pointer rounded border object-cover"
                  @click="openAttach(a.url)"
                />
                <span
                  v-else
                  class="inline-flex h-9 max-w-[130px] cursor-pointer items-center gap-1 rounded border px-1.5 text-[10px] text-gray-600 hover:border-primary hover:text-primary dark:border-gray-600 dark:text-gray-300"
                  :title="a.name"
                  @click="openAttach(a.url)"
                >
                  <span class="font-semibold">{{ (a.name.split('.').pop() || '').toUpperCase().slice(0, 4) }}</span>
                  <span class="truncate">{{ a.name }}</span>
                </span>
              </template>
            </div>
            <div class="mt-1 flex items-center gap-2">
              <el-button link size="small" type="primary" @click="quickUpload(it)">＋ 图片/文件</el-button>
            </div>
          </div>
          <div v-if="!selected.items.length" class="py-3 text-center text-xs text-gray-400">
            这天还没有工作记录
          </div>
        </div>

        <div class="mb-4">
          <div class="ledger-drawer-head mb-2 flex flex-wrap items-center gap-1.5">
            <span class="text-sm font-semibold text-gray-800 dark:text-gray-100">工作台账</span>
            <span class="ledger-drawer-count is-open"><span aria-hidden="true">●</span> 未解决 {{ selectedOpenLedgers.length }}</span>
            <span class="ledger-drawer-count is-done"><span aria-hidden="true">✓</span> 已解决 {{ selectedDoneLedgers.length }}</span>
            <el-button class="ml-auto" size="small" link type="primary" @click="openLedger(selected.date)">
              + 添加台账
            </el-button>
          </div>
          <div v-for="g in ledgerGroups" :key="g.key" class="ledger-group mb-2">
            <button
              v-if="g.done"
              type="button"
              class="ledger-group-head is-done w-full"
              :aria-expanded="ledgerShowDone"
              :title="ledgerShowDone ? '点击收起已解决台账' : '点击展开已解决台账'"
              @click="toggleResolvedLedgers"
            >
              <span aria-hidden="true">✓</span>
              <span>已解决</span>
              <span class="font-normal opacity-75">{{ g.items.length }} 条</span>
              <span class="ml-auto text-[11px] font-semibold">{{ ledgerShowDone ? '收起 ▲' : '展开查看 ▼' }}</span>
            </button>
            <div v-else class="ledger-group-head is-open">
              <span aria-hidden="true">●</span>
              <span>未解决</span>
              <span class="font-normal opacity-75">{{ g.items.length }} 条</span>
              <span class="ml-auto text-[11px] font-normal opacity-80">优先处理</span>
            </div>
            <template v-if="!g.done || ledgerShowDone">
              <div
                v-for="it in g.items"
                :key="it.id"
                class="ledger-item mb-1.5 rounded-r-md border border-l-4 px-2 py-1.5 text-xs dark:border-gray-700"
                :class="it.done ? 'ledger-item--done border-l-emerald-500 bg-emerald-50/60 dark:bg-emerald-900/10' : 'ledger-item--open border-l-rose-500 bg-rose-50/55 dark:bg-rose-900/10'"
              >
                <div class="flex flex-wrap items-center gap-1.5">
                  <span class="ledger-item-status rounded px-1 text-[10px] font-semibold" :class="it.done ? 'is-done' : 'is-open'">
                    <span aria-hidden="true">{{ it.done ? '✓' : '●' }}</span>
                    {{ it.status || (it.done ? '已解决' : '未解决') }}
                  </span>
                  <span class="font-medium">{{ it.title }}</span>
                  <span v-if="it.category" class="rounded bg-violet-50 px-1 text-[10px] text-violet-600">
                    {{ it.category }}
                  </span>
                  <span v-if="it.priority" class="text-[10px] text-gray-400">紧 {{ it.priority }}</span>
                  <template v-if="canEditLedger(it)">
                    <el-button class="ml-auto" link size="small" @click="openLedger(selected.date, it)">改</el-button>
                    <el-button link size="small" type="danger" @click="removeLedger(it)">删</el-button>
                  </template>
                  <span v-else class="ml-auto text-[10px] text-gray-400" title="只有创建人或管理员可以修改这条台账">只读</span>
                </div>
                <div v-if="it.project" class="mt-0.5 text-gray-500">{{ it.project }}</div>
                <div v-if="it.detail" class="mt-0.5 text-gray-400">{{ it.detail }}</div>
              </div>
            </template>
          </div>
          <div v-if="!((selected as any).ledgers || []).length" class="py-2 text-center text-xs text-gray-400">
            这天没有台账事项
          </div>
        </div>

        <div>
          <div class="mb-1 flex items-center text-xs font-medium text-gray-500">
            日程 / 提醒
            <el-button class="ml-auto" size="small" link type="primary" @click="openCreate(selected)">
              + 添加
            </el-button>
          </div>
          <div
            v-for="e in selected.events"
            :key="e.id"
            class="mb-1 flex items-start gap-2 rounded border px-2 py-1.5 text-xs dark:border-gray-700"
          >
            <span class="mt-1 h-2 w-2 shrink-0 rounded-full" :style="{ backgroundColor: e.color }"></span>
            <div class="min-w-0 flex-1">
              <div class="font-medium">{{ e.title }}</div>
              <div class="text-gray-400">
                {{ e.startTime || '全天' }}{{ e.endTime ? ' - ' + e.endTime : '' }}
                <span v-if="e.category"> · {{ e.category }}</span>
                <span v-if="e.remindAt" class="text-amber-600">
                  · 提醒 {{ e.remindAt.slice(5, 16).replace('T', ' ') }}
                </span>
              </div>
              <div v-if="e.desc" class="text-gray-500">{{ e.desc }}</div>
            </div>
            <el-button
              v-if="e.remindAt && !(e as any).remindDone"
              link
              size="small"
              type="warning"
              @click="ackEvent(e)"
            >
              已读
            </el-button>
            <el-button link size="small" @click="editEvent(e)">改</el-button>
            <el-button link size="small" type="danger" @click="removeEvent(e)">删</el-button>
          </div>
          <div v-if="!selected.events.length" class="py-3 text-center text-xs text-gray-400">
            没有日程
          </div>
        </div>
      </template>
    </el-drawer>

    <!-- 新增 / 编辑当天工作记录 -->
    <el-dialog
      draggable
      v-model="recordDialog"
      :title="recordForm.id ? '编辑工作记录' : '记一笔'"
      width="580px"
      append-to-body
    >
      <el-form label-width="96px" size="small">
        <el-form-item label="日期" required>
          <el-date-picker v-model="recordForm.work_date" type="date" value-format="YYYY-MM-DD" style="width: 180px" />
          <span class="ml-2 text-xs text-gray-400">{{ recordForm.work_date }}</span>
        </el-form-item>
        <el-form-item label="项目">
          <el-select v-model="recordForm.project" filterable clearable placeholder="选择项目" style="width: 100%">
            <el-option v-for="p in options.projects || []" :key="p" :label="p" :value="p" />
          </el-select>
        </el-form-item>
        <el-form-item label="工作内容">
          <el-input v-model="recordForm.content" type="textarea" :rows="3" placeholder="今天做了什么" />
        </el-form-item>
        <el-form-item label="休息">
          <el-select
            v-model="recordForm.rest_type"
            clearable
            placeholder="不填则不是休息日"
            style="width: 46%"
            @change="onRestTypeChange"
          >
            <el-option v-for="r in options.restTypes || []" :key="r" :label="r" :value="r" />
          </el-select>
          <el-input-number
            v-model="recordForm.rest_hours"
            :min="0"
            :precision="1"
            :step="1"
            size="small"
            style="width: 46%"
            class="ml-2"
            placeholder="休息时长(h)"
            @change="onRestChange"
          />
        </el-form-item>
        <el-form-item label="工作类型">
          <el-select v-model="recordForm.work_type" clearable filterable style="width: 100%">
            <el-option v-for="w in options.workTypes || []" :key="w" :label="w" :value="w" />
          </el-select>
        </el-form-item>
        <el-form-item label="难易程度">
          <el-select v-model="recordForm.difficulty" clearable placeholder="选择难易程度" style="width: 100%">
            <el-option v-for="d in options.difficulties || []" :key="d" :label="d" :value="d" />
          </el-select>
        </el-form-item>
        <el-form-item label="紧急程度">
          <el-select v-model="recordForm.urgency" clearable placeholder="选择紧急程度" style="width: 100%">
            <el-option v-for="u in options.urgencies || []" :key="u" :label="u" :value="u" />
          </el-select>
        </el-form-item>
        <el-form-item label="计划 / 实际工时">
          <el-input-number v-model="recordForm.plan_hours" :min="0" :precision="1" :step="0.5" size="small" style="width: 46%" placeholder="计划" />
          <el-input-number v-model="recordForm.actual_hours" :min="0" :precision="1" :step="0.5" size="small" style="width: 46%" class="ml-2" placeholder="实际" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="recordForm.remark" type="textarea" :rows="2" />
        </el-form-item>

        <el-form-item label="附件">
          <AttachmentField v-model="recordForm.attachments" />
          <div class="mt-1 text-[11px] text-gray-400">支持图片（jpg/png/gif/webp/bmp）与 PDF，单个不超过 20MB</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="recordDialog = false">取消</el-button>
        <el-button size="small" type="primary" :loading="recordSaving" @click="saveRecord">保存</el-button>
      </template>
    </el-dialog>

    <!-- 新建 / 编辑日程 -->
    <el-dialog draggable v-model="dialogVisible" :title="eventForm.id ? '编辑日程' : '新建日程'" width="520px" append-to-body>
      <el-form label-width="84px" size="small">
        <el-form-item label="标题" required>
          <el-input v-model="eventForm.title" placeholder="例如：项目评审会" />
        </el-form-item>
        <el-form-item label="日期">
          <el-date-picker v-model="eventForm.event_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="时间">
          <div class="flex flex-wrap items-center gap-2">
            <el-time-picker v-model="eventForm.start_time" format="HH:mm" value-format="HH:mm" placeholder="开始" style="width: 130px" />
            <span class="text-gray-400">-</span>
            <el-time-picker v-model="eventForm.end_time" format="HH:mm" value-format="HH:mm" placeholder="结束" style="width: 130px" />
          </div>
        </el-form-item>
        <el-form-item label="类型">
          <el-radio-group v-model="eventForm.category" size="small">
            <el-radio-button value="日程">日程</el-radio-button>
            <el-radio-button value="会议">会议</el-radio-button>
            <el-radio-button value="任务">任务</el-radio-button>
            <el-radio-button value="提醒">提醒</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="颜色">
          <div class="flex flex-wrap items-center gap-1.5">
            <span
              v-for="c in COLOR_PRESETS"
              :key="c"
              class="h-6 w-6 cursor-pointer rounded-full border-2"
              :style="{ backgroundColor: c, borderColor: eventForm.color === c ? '#111827' : 'transparent' }"
              @click="eventForm.color = c"
            ></span>
            <el-color-picker v-model="eventForm.color" size="small" />
          </div>
        </el-form-item>
        <el-form-item label="提醒时间">
          <el-date-picker
            v-model="eventForm.remindAt"
            type="datetime"
            value-format="YYYY-MM-DDTHH:mm"
            placeholder="到点后在右上角消息里提醒"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="eventForm.desc" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dialogVisible = false">取消</el-button>
        <el-button size="small" type="primary" @click="saveEvent">保存</el-button>
      </template>
    </el-dialog>

    <!-- 假期额度设置 -->
    <!-- 新增 / 编辑工作台账 -->
    <el-dialog
      draggable
      v-model="ledgerDialog"
      :title="ledgerForm.id ? '编辑台账' : '添加台账'"
      width="560px"
      append-to-body
    >
      <el-form label-width="112px" size="small">
        <el-form-item label="日期" required>
          <el-date-picker
            v-model="ledgerForm.record_date"
            type="date"
            value-format="YYYY-MM-DD"
            style="width: 180px"
          />
        </el-form-item>
        <el-form-item label="缺失功能 / 待办" required>
          <el-input v-model="ledgerForm.title" type="textarea" :rows="2" placeholder="一句话说清要做什么" />
        </el-form-item>
        <el-form-item label="项目">
          <el-select v-model="ledgerForm.project" filterable clearable placeholder="可不选" style="width: 100%">
            <el-option v-for="p in options.projects || []" :key="p" :label="p" :value="p" />
          </el-select>
        </el-form-item>
        <div class="grid grid-cols-2 gap-3">
          <el-form-item label="类型">
            <el-select v-model="ledgerForm.category" style="width: 100%">
              <el-option v-for="c in options.ledgerCategories || []" :key="c" :label="c" :value="c" />
            </el-select>
          </el-form-item>
          <el-form-item label="紧急度">
            <el-select v-model="ledgerForm.priority" style="width: 100%">
              <el-option v-for="c in options.ledgerPriorities || []" :key="c" :label="c" :value="c" />
            </el-select>
          </el-form-item>
          <el-form-item label="状态">
            <el-select v-model="ledgerForm.status" style="width: 100%">
              <el-option v-for="c in options.ledgerStatus || []" :key="c" :label="c" :value="c" />
            </el-select>
          </el-form-item>
          <el-form-item label="来源">
            <el-select v-model="ledgerForm.source" clearable style="width: 100%">
              <el-option v-for="c in options.ledgerSources || []" :key="c" :label="c" :value="c" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item label="负责人">
          <el-select v-model="ledgerForm.owner_names" multiple filterable clearable collapse-tags collapse-tags-tooltip placeholder="可多选" style="width: 100%">
            <el-option v-for="p in options.ledgerOwners || []" :key="p" :label="p" :value="p" />
          </el-select>
        </el-form-item>
        <el-form-item label="详细说明">
          <el-input v-model="ledgerForm.detail" type="textarea" :rows="3" placeholder="复现步骤、要改的点…" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="ledgerDialog = false">取消</el-button>
        <el-button type="primary" :loading="ledgerSaving" @click="saveLedger">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="leaveDialog" title="假期额度设置" width="520px" append-to-body>
      <div class="space-y-3 text-sm">
        <div class="text-xs text-gray-500">
          单位：天（最小 0.5 天 = 4 小时）。法定年假与公司福利假每年 1 月 1 日按下面的额度重置，调休不清零。
        </div>
        <el-form label-width="110px">
          <el-form-item label="法定年假">
            <el-input-number v-model="leaveForm.annual_days" :min="0" :max="60" :step="0.5" :precision="1" />
            <span class="ml-2 text-xs text-gray-400">天 · 每年 1 月 1 日重置</span>
          </el-form-item>
          <el-form-item label="公司福利假">
            <el-input-number v-model="leaveForm.welfare_days" :min="0" :max="60" :step="0.5" :precision="1" />
            <span class="ml-2 text-xs text-gray-400">天 · 每年 1 月 1 日重置</span>
          </el-form-item>
          <el-form-item label="调休">
            <el-input-number v-model="leaveForm.comp_days" :min="-60" :max="60" :step="0.5" :precision="1" />
            <span class="ml-2 text-xs text-gray-400">天 · 按加班算出后可自己改</span>
          </el-form-item>
        </el-form>
        <div class="rounded bg-violet-50 p-2 text-xs text-violet-700">
          加班累计 {{ fmtDays(compInfo.overtime_days) }} 天 · 已用 {{ fmtDays(compInfo.used_days) }} 天 ·
          输入框里就是「调休剩余」，系统按加班算好预填，你可以直接改成任意值
          <span class="text-violet-500">（保存后按你填的剩余为准）</span>
        </div>
        <div class="rounded bg-gray-50 p-2 text-xs text-gray-600">
          已用天数按「日常记录」里休息类型为 年假 / 公司福利假 / 调休 的记录自动折算（8 小时 = 1 天）。
        </div>
      </div>
      <template #footer>
        <el-button @click="leaveDialog = false">取消</el-button>
        <el-button type="primary" :loading="leaveSaving" @click="saveLeave">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* 台账状态用红色=未解决、绿色=已解决，和日历中的蓝/紫/橙工时与休息标签区分开来。 */
.ledger-board {
  padding: 5px 10px !important;
  gap: 4px 10px !important;
  border-color: var(--el-border-color-lighter);
}
.ledger-filter {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  border: 0;
  border-radius: 7px;
  padding: 3px 9px;
  color: var(--el-text-color-regular);
  font-size: 11px;
  font-weight: 600;
  line-height: 16px;
  white-space: nowrap;
  cursor: pointer;
  transition: background-color .15s ease, color .15s ease, box-shadow .15s ease;
}
.ledger-filter:hover { background: rgba(100, 116, 139, .1); }
.ledger-filter:focus-visible { outline: 2px solid #fb7185; outline-offset: 1px; }
.ledger-filter.is-active.is-neutral {
  background: var(--el-bg-color);
  color: var(--el-text-color-primary);
  box-shadow: 0 1px 3px rgba(15, 23, 42, .14);
}
.ledger-filter.is-active.is-open { background: #e11d48; color: #fff; }
.ledger-filter.is-open-idle { color: #be123c; }
.ledger-filter.is-open-idle:hover { background: #ffe4e6; }
.ledger-filter.is-active.is-done { background: #059669; color: #fff; }
.ledger-filter.is-done-idle { color: #047857; }
.ledger-filter.is-done-idle:hover { background: #d1fae5; }
.ledger-dot { font-size: 8px; line-height: 1; }
.ledger-progress {
  display: inline-block;
  width: 88px;
  height: 6px;
  border-radius: 999px;
  background: #d1fae5;
  overflow: hidden;
}
.ledger-progress i { display: block; height: 100%; border-radius: 999px; background: #10b981; transition: width .2s ease; }
.ledger-board-hint { margin-left: auto; white-space: nowrap; }

.ledger-cell-status { line-height: 1; }
.ledger-cell-pill {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 1px 5px;
  border: 1px solid transparent;
  border-radius: 5px;
  font-size: 10px;
  font-weight: 700;
  line-height: 14px;
  white-space: nowrap;
}
.ledger-cell-pill.is-open { background: #fff1f2; border-color: #fecdd3; color: #be123c; }
.ledger-cell-pill.is-done { background: #ecfdf5; border-color: #a7f3d0; color: #047857; }
.ledger-open-preview {
  display: flex;
  align-items: center;
  gap: 3px;
  max-width: 100%;
  min-width: 0;
  padding: 1px 4px;
  border-radius: 4px;
  background: #fff1f2;
  color: #be123c;
  font-size: 10px;
  font-weight: 600;
  line-height: 15px;
}
.ledger-open-preview:hover { background: #ffe4e6; }
.ledger-open-mark { flex-shrink: 0; font-size: 7px; }

.ledger-drawer-count {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 7px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  line-height: 16px;
  white-space: nowrap;
}
.ledger-drawer-count.is-open { background: #fff1f2; border-color: #fecdd3; color: #be123c; }
.ledger-drawer-count.is-done { background: #ecfdf5; border-color: #a7f3d0; color: #047857; }
.ledger-group { margin-bottom: 10px; }
.ledger-group-head {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-bottom: 6px;
  padding: 5px 8px;
  border: 1px solid transparent;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 700;
  line-height: 17px;
  text-align: left;
}
.ledger-group-head.is-open { background: #fff1f2; border-color: #fecdd3; color: #be123c; }
.ledger-group-head.is-done { background: #ecfdf5; border-color: #a7f3d0; color: #047857; cursor: pointer; }
.ledger-group-head.is-done:hover { filter: brightness(.98); }
.ledger-group-head.is-done:focus-visible { outline: 2px solid #34d399; outline-offset: 1px; }
.ledger-item--open { box-shadow: 0 1px 2px rgba(225, 29, 72, .06); }
.ledger-item--done { opacity: .92; }
.ledger-item-status.is-open { background: #ffe4e6; color: #be123c; }
.ledger-item-status.is-done { background: #d1fae5; color: #047857; }

:global(html.dark) .ledger-filter.is-active.is-open { background: #be123c; color: #fff; }
:global(html.dark) .ledger-filter.is-active.is-done { background: #047857; color: #fff; }
:global(html.dark) .ledger-filter.is-open-idle { color: #fda4af; }
:global(html.dark) .ledger-filter.is-done-idle { color: #6ee7b7; }
:global(html.dark) .ledger-filter.is-open-idle:hover { background: rgba(190, 18, 60, .25); }
:global(html.dark) .ledger-filter.is-done-idle:hover { background: rgba(5, 150, 105, .25); }
:global(html.dark) .ledger-progress { background: rgba(16, 185, 129, .24); }
:global(html.dark) .ledger-cell-pill.is-open,
:global(html.dark) .ledger-open-preview,
:global(html.dark) .ledger-drawer-count.is-open,
:global(html.dark) .ledger-group-head.is-open { background: rgba(190, 18, 60, .24); border-color: rgba(251, 113, 133, .32); color: #fda4af; }
:global(html.dark) .ledger-cell-pill.is-done,
:global(html.dark) .ledger-drawer-count.is-done,
:global(html.dark) .ledger-group-head.is-done { background: rgba(5, 150, 105, .22); border-color: rgba(52, 211, 153, .3); color: #6ee7b7; }
:global(html.dark) .ledger-item-status.is-open { background: rgba(225, 29, 72, .3); color: #fecdd3; }
:global(html.dark) .ledger-item-status.is-done { background: rgba(5, 150, 105, .3); color: #a7f3d0; }

@media (max-width: 900px) {
  .ledger-board-hint { display: none; }
}
@media (max-width: 760px) {
  .ledger-board { padding: 4px 7px !important; gap: 3px 6px !important; }
  .ledger-filter { padding: 2px 6px; font-size: 10px; line-height: 15px; }
  .ledger-progress { width: 48px; }
  .ledger-cell-pill { padding: 0 4px; font-size: 9.5px; line-height: 13px; }
  .ledger-open-preview { padding: 0 3px; font-size: 9.5px; line-height: 14px; }
}

/* The calendar owns the available viewport height so the page itself never scrolls.
   When the viewport is too short to fit all six weeks, let the calendar scroll
   inside its own pane and grow the rows to keep every ledger badge readable. */
.calendar-page {
  height: calc(100dvh - 88px);
  min-height: 0;
  overflow: hidden;
}
@media (max-height: 850px) {
  .calendar-page { overflow-y: auto; }
  .calendar-grid-wrap { flex: 0 0 auto; }
  .calendar-grid-wrap > div {
    height: auto;
    grid-template-rows: repeat(6, minmax(104px, auto));
  }
}
</style>
