<script lang="ts" setup>
/**
 * 概览 · 工作台
 * 今日/本周/本月工时、今天记了什么、本周工时分布、台账待办、项目进度、提醒
 */
import { computed, onMounted, ref } from 'vue';

import { useRouter } from 'vue-router';

import { useUserStore } from '@vben/stores';

import { calendarApi } from '#/api/calendar';
import { bizApi } from '#/api/biz';

const router = useRouter();
const userStore = useUserStore();
const loading = ref(false);

const records = ref<any[]>([]);
const projects = ref<any[]>([]);
const issues = ref<any[]>([]);
const learns = ref<any[]>([]);
const ledgers = ref<any[]>([]);
const reminders = ref<any[]>([]);

const now = new Date();
const pad = (n: number) => String(n).padStart(2, '0');
const ymd = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const todayKey = ymd(now);
const monthCursor = ref(new Date(now.getFullYear(), now.getMonth(), 1));
const monthKey = computed(() => `${monthCursor.value.getFullYear()}-${pad(monthCursor.value.getMonth() + 1)}`);
const monthLabel = computed(() => `${monthCursor.value.getFullYear()} 年 ${monthCursor.value.getMonth() + 1} 月`);
const isCurMonth = computed(() => monthKey.value === `${now.getFullYear()}-${pad(now.getMonth() + 1)}`);
function shiftMonth(delta: number) {
  monthCursor.value = new Date(monthCursor.value.getFullYear(), monthCursor.value.getMonth() + delta, 1);
}
function resetMonth() {
  monthCursor.value = new Date(now.getFullYear(), now.getMonth(), 1);
}

const weekStartDate = (() => {
  const d = new Date(now);
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return d;
})();
const weekStart = ymd(weekStartDate);
const weekEnd = ymd(new Date(weekStartDate.getTime() + 6 * 86400000));

const greeting = computed(() => {
  const h = now.getHours();
  if (h < 6) return '夜深了';
  if (h < 11) return '早上好';
  if (h < 14) return '中午好';
  if (h < 18) return '下午好';
  return '晚上好';
});

const dateText = computed(
  () =>
    `${now.getFullYear()} 年 ${now.getMonth() + 1} 月 ${now.getDate()} 日 周${'日一二三四五六'[now.getDay()]}`,
);

const hourOf = (r: any) => Number(r?.actual_hours || 0);
const isWork = (r: any) => {
  const type = String(r?.work_type || '').trim();
  const content = String(r?.content || '').trim();
  return Boolean(type || content);
};

const todayWork = computed(() =>
  records.value.filter((r) => String(r.work_date || '') === todayKey),
);
const weekWork = computed(() =>
  records.value.filter((r) => {
    const d = String(r.work_date || '');
    return d >= weekStart && d <= weekEnd;
  }),
);
const monthWork = computed(() =>
  records.value.filter((r) => String(r.work_date || '').startsWith(monthKey.value)),
);
/** 本月休息天数：按小时折算（8 小时 = 1 天），不含请假（请假单独统计） */
const monthRestOnlyHours = computed(() =>
  monthWork.value.reduce((a, r) => {
    const h = Number(r.rest_hours || 0);
    if (h <= 0 || String(r.rest_type || '').includes('请假')) return a;
    return a + h;
  }, 0),
);
const monthLeaveHours = computed(() =>
  monthWork.value.reduce((a, r) => {
    const h = Number(r.rest_hours || 0);
    if (h <= 0 || !String(r.rest_type || '').includes('请假')) return a;
    return a + h;
  }, 0),
);
const monthRestDays = computed(() => Number((monthRestOnlyHours.value / 8).toFixed(1)));
const monthLeaveDays = computed(() => Number((monthLeaveHours.value / 8).toFixed(1)));

const sumHours = (list: any[]) => Number(list.reduce((a, r) => a + hourOf(r), 0).toFixed(1));
const sumRestHours = (list: any[]) =>
  Number(list.reduce((a, r) => a + Number(r.rest_hours || 0), 0).toFixed(1));

const kpis = computed(() => [
  {
    label: '今日工时',
    value: sumHours(todayWork.value),
    unit: 'h',
    sub: `${todayWork.value.filter(isWork).length} 条记录`,
    color: 'text-blue-600',
  },
  {
    label: '本周工时',
    value: sumHours(weekWork.value),
    unit: 'h',
    sub: `${weekStart.slice(5)} ~ ${weekEnd.slice(5)}`,
    color: 'text-indigo-600',
  },
  {
    label: isCurMonth.value ? '本月工时' : `${monthCursor.value.getMonth() + 1} 月工时`,
    value: sumHours(monthWork.value),
    unit: 'h',
    sub: `${monthWork.value.filter(isWork).length} 条记录`,
    color: 'text-emerald-600',
  },
  {
    label: isCurMonth.value ? '本月休息' : `${monthCursor.value.getMonth() + 1} 月休息`,
    value: monthRestDays.value,
    unit: '天',
    sub: monthLeaveDays.value > 0 ? `不含请假（请假 ${monthLeaveDays.value} 天）` : '含双休 / 法定节假日',
    color: 'text-orange-500',
  },
]);

/** 本周 7 天的工时，画成小柱 */
const weekBars = computed(() => {
  const names = ['一', '二', '三', '四', '五', '六', '日'];
  const list = names.map((n, i) => {
    const d = new Date(weekStartDate.getTime() + i * 86400000);
    const key = ymd(d);
    const rows = weekWork.value.filter((r) => String(r.work_date || '') === key);
    return {
      name: n,
      key,
      hours: sumHours(rows),
      count: rows.filter(isWork).length,
      isToday: key === todayKey,
      isWeekend: i >= 5,
    };
  });
  const max = Math.max(8, ...list.map((x) => x.hours));
  return { list, max };
});

const todayWorkList = computed(() =>
  [...todayWork.value]
    .filter(isWork)
    .sort((a, b) => Number(b.actual_hours || 0) - Number(a.actual_hours || 0)),
);

const PRIORITY_ORDER: Record<string, number> = { 高: 0, 中: 1, 低: 2 };
const ledgerTodo = computed(() =>
  [...ledgers.value]
    .filter((l) => ['待处理', '进行中'].includes(String(l.status || '')))
    .sort((a, b) => {
      const pa = PRIORITY_ORDER[String(a.priority || '')] ?? 9;
      const pb = PRIORITY_ORDER[String(b.priority || '')] ?? 9;
      if (pa !== pb) return pa - pb;
      return String(b.record_date || '').localeCompare(String(a.record_date || ''));
    })
    .slice(0, 7),
);

const activeProjects = computed(() =>
  [...projects.value]
    .filter((p) => !['已完成', '已结束', '关闭', '已暂停', '已废弃'].includes(String(p.status || '')))
    .sort((a, b) => Number(b.progress || 0) - Number(a.progress || 0))
    .slice(0, 7),
);

const openIssueCount = computed(
  () =>
    issues.value.filter((i) => !['已解决', '已完成', '关闭'].includes(String(i.status || ''))).length,
);
const recentLearns = computed(() => learns.value.slice(0, 4));

const shortcuts = [
  { title: '记一笔', desc: '日常记录', icon: '📝', path: '/work/daily' },
  { title: '工作台账', desc: '待办 / Bug', icon: '📋', path: '/work/ledger' },
  { title: '日历', desc: '日程安排', icon: '📅', path: '/work/calendar' },
  { title: '工作统计', desc: '工时分布', icon: '📈', path: '/work/stats' },
  { title: '项目看板', desc: '卡片视图', icon: '🗂️', path: '/project/board' },
  { title: '数据看板', desc: '多维图表', icon: '📊', path: '/report/board' },
];

async function load() {
  loading.value = true;
  try {
    const [rd, pj, is, ln, lg] = await Promise.all([
      bizApi.list('biz', 'daily', { page: 1, pageSize: 2000 }),
      bizApi.list('biz', 'projects', { page: 1, pageSize: 300 }),
      bizApi.list('biz', 'issues', { page: 1, pageSize: 200 }),
      bizApi.list('biz', 'learns', { page: 1, pageSize: 100 }),
      bizApi.list('biz', 'ledgers', { page: 1, pageSize: 200 }),
    ]);
    records.value = rd.items || [];
    projects.value = pj.items || [];
    issues.value = is.items || [];
    learns.value = ln.items || [];
    ledgers.value = lg.items || [];
  } catch {
    /* ignore */
  } finally {
    loading.value = false;
  }
}

async function loadReminders() {
  try {
    const res: any = await calendarApi.upcoming();
    reminders.value = (res || []).slice(0, 5);
  } catch {
    reminders.value = [];
  }
}

function go(path: string) {
  router.push(path);
}

const priorityTone = (p: string) => {
  if (p === '高') return 'bg-rose-50 text-rose-600 dark:bg-rose-900/30';
  if (p === '中') return 'bg-amber-50 text-amber-600 dark:bg-amber-900/30';
  return 'bg-gray-100 text-gray-500 dark:bg-gray-700';
};

onMounted(async () => {
  await Promise.all([load(), loadReminders()]);
});
</script>

<template>
  <div v-loading="loading" class="flex h-full w-full flex-col gap-3 overflow-auto p-3">
    <!-- 顶部：问候 + KPI -->
    <div class="rounded-xl border bg-white p-4 dark:border-gray-700 dark:bg-gray-900">
      <div class="flex flex-wrap items-center gap-4">
        <div class="min-w-[180px]">
          <div class="text-lg font-semibold">
            {{ greeting }}，{{ userStore.userInfo?.realName || userStore.userInfo?.username }}
          </div>
          <div class="mt-0.5 text-xs text-gray-500">{{ dateText }}</div>
        </div>
        <div class="flex items-center gap-1 rounded-lg border bg-gray-50/60 px-1.5 py-1 dark:border-gray-700 dark:bg-gray-800/60">
          <span class="text-[11px] text-gray-400">统计月份</span>
          <el-button size="small" circle text @click="shiftMonth(-1)">‹</el-button>
          <span class="min-w-[86px] text-center text-xs font-medium">{{ monthLabel }}</span>
          <el-button size="small" circle text @click="shiftMonth(1)">›</el-button>
          <el-button v-if="!isCurMonth" size="small" text type="primary" @click="resetMonth">回到本月</el-button>
        </div>
        <div class="ml-auto grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-4">
          <div
            v-for="k in kpis"
            :key="k.label"
            class="min-w-[112px] rounded-lg border bg-gray-50/60 px-3 py-2 dark:border-gray-700 dark:bg-gray-800/60"
          >
            <div class="text-[11px] text-gray-400">{{ k.label }}</div>
            <div class="flex items-baseline gap-0.5">
              <span class="text-xl font-semibold" :class="k.color">{{ k.value }}</span>
              <span class="text-xs text-gray-400">{{ k.unit }}</span>
            </div>
            <div class="truncate text-[10px] text-gray-400">{{ k.sub }}</div>
          </div>
        </div>
      </div>
    </div>

    <div class="grid grid-cols-1 gap-3 xl:grid-cols-3">
      <!-- 左 2/3 -->
      <div class="flex flex-col gap-3 xl:col-span-2">
        <!-- 今天记了什么 -->
        <div class="rounded-xl border bg-white p-3 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-2 flex items-center">
            <span class="text-sm font-medium">今天记了什么</span>
            <span class="ml-2 text-xs text-gray-400">
              {{ todayWorkList.length }} 条 · {{ sumHours(todayWork) }}h
            </span>
            <span v-if="sumRestHours(todayWork) > 0" class="ml-1 text-xs text-orange-500">
              休息 {{ sumRestHours(todayWork) }}h
            </span>
            <el-button class="ml-auto" size="small" type="primary" plain @click="go('/work/daily')">
              去记录
            </el-button>
          </div>
          <div v-if="todayWorkList.length" class="flex flex-col gap-1">
            <div
              v-for="r in todayWorkList"
              :key="r.id"
              class="flex items-center gap-2 rounded border px-2 py-1.5 text-xs dark:border-gray-700"
            >
              <span class="w-[150px] shrink-0 truncate font-medium" :title="r.project">
                {{ r.project || (r.rest_type ? r.rest_type : '未关联项目') }}
              </span>
              <span class="min-w-0 flex-1 truncate text-gray-600 dark:text-gray-300" :title="r.content">
                {{ r.content || (r.rest_type ? `${r.rest_type} · 休息 ${r.rest_hours || 0}h` : '-') }}
              </span>
              <el-tag
                v-if="r.work_type && (r.content || Number(r.actual_hours || 0) > 0)"
                size="small"
                type="info"
              >
                {{ r.work_type }}
              </el-tag>
              <el-tag v-else-if="r.rest_type" size="small" type="warning">{{ r.rest_type }}</el-tag>
              <span
                class="w-10 shrink-0 text-right font-medium"
                :class="Number(r.actual_hours || 0) > 0 ? 'text-blue-600' : 'text-orange-500'"
              >
                {{ Number(r.actual_hours || 0) > 0 ? `${r.actual_hours}h` : `休${r.rest_hours || 0}h` }}
              </span>
            </div>
          </div>
          <div v-else class="py-6 text-center text-xs text-gray-400">
            今天还没有记录，点「去记录」补一条
          </div>
        </div>

        <!-- 本周工时分布 -->
        <div class="rounded-xl border bg-white p-3 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-3 flex items-center">
            <span class="text-sm font-medium">本周工时</span>
            <span class="ml-2 text-xs text-gray-400">
              {{ weekStart.slice(5) }} ~ {{ weekEnd.slice(5) }} · 合计 {{ sumHours(weekWork) }}h
            </span>
            <el-button class="ml-auto" size="small" text @click="go('/work/stats')">统计</el-button>
          </div>
          <div class="flex items-end justify-between gap-2" style="height: 110px">
            <div v-for="b in weekBars.list" :key="b.key" class="flex flex-1 flex-col items-center gap-1">
              <span class="text-[10px]" :class="b.hours ? 'text-blue-600' : 'text-gray-300'">
                {{ b.hours || '' }}
              </span>
              <div
                class="w-full rounded-t transition-all"
                :class="b.hours ? 'bg-blue-400' : 'bg-gray-100 dark:bg-gray-800'"
                :style="{ height: `${Math.max(4, (b.hours / weekBars.max) * 72)}px` }"
              ></div>
              <span
                class="text-[11px]"
                :class="b.isToday ? 'font-semibold text-blue-600' : b.isWeekend ? 'text-orange-400' : 'text-gray-500'"
              >
                {{ b.name }}
              </span>
            </div>
          </div>
        </div>

        <!-- 项目进度 -->
        <div class="rounded-xl border bg-white p-3 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-2 flex items-center">
            <span class="text-sm font-medium">进行中的项目</span>
            <span class="ml-2 text-xs text-gray-400">{{ activeProjects.length }}</span>
            <el-button class="ml-auto" size="small" text @click="go('/project/board')">看板</el-button>
          </div>
          <div class="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
            <div
              v-for="p in activeProjects"
              :key="p.id"
              class="rounded border px-2 py-1.5 text-xs dark:border-gray-700"
            >
              <div class="flex items-center gap-1">
                <span class="truncate font-medium" :title="p.name">{{ p.name }}</span>
                <span class="ml-auto shrink-0 text-gray-400">{{ p.progress || 0 }}%</span>
              </div>
              <el-progress
                :percentage="Number(p.progress || 0)"
                :stroke-width="4"
                :show-text="false"
                color="#3B82F6"
              />
              <div class="mt-0.5 flex gap-2 text-[10px] text-gray-400">
                <span v-if="p.status">{{ p.status }}</span>
                <span v-if="p.owner" class="truncate">{{ p.owner }}</span>
                <span v-if="p.end_date" class="ml-auto shrink-0">截止 {{ p.end_date }}</span>
              </div>
            </div>
          </div>
          <div v-if="!activeProjects.length" class="py-6 text-center text-xs text-gray-400">
            没有进行中的项目
          </div>
        </div>
      </div>

      <!-- 右 1/3 -->
      <div class="flex flex-col gap-3">
        <!-- 快捷入口 -->
        <div class="rounded-xl border bg-white p-3 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-2 text-sm font-medium">快捷入口</div>
          <div class="grid grid-cols-3 gap-2">
            <button
              v-for="q in shortcuts"
              :key="q.path"
              class="flex flex-col items-center gap-0.5 rounded-lg border py-2 transition hover:border-primary hover:bg-blue-50/50 dark:border-gray-700"
              @click="go(q.path)"
            >
              <span class="text-base leading-none">{{ q.icon }}</span>
              <span class="text-[11px] font-medium">{{ q.title }}</span>
              <span class="text-[10px] text-gray-400">{{ q.desc }}</span>
            </button>
          </div>
        </div>

        <!-- 台账待办 -->
        <div class="rounded-xl border bg-white p-3 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-2 flex items-center">
            <span class="text-sm font-medium">待办台账</span>
            <span class="ml-2 text-xs text-rose-500">{{ ledgerTodo.length }}</span>
            <el-button class="ml-auto" size="small" text @click="go('/work/ledger')">全部</el-button>
          </div>
          <div v-if="ledgerTodo.length" class="flex flex-col gap-1">
            <div
              v-for="l in ledgerTodo"
              :key="l.id"
              class="rounded border px-2 py-1 text-xs dark:border-gray-700"
            >
              <div class="flex items-center gap-1">
                <span
                  class="shrink-0 rounded px-1 text-[10px]"
                  :class="priorityTone(String(l.priority || ''))"
                >
                  {{ l.priority || '低' }}
                </span>
                <span class="truncate" :title="l.title">{{ l.title }}</span>
              </div>
              <div class="mt-0.5 flex gap-2 text-[10px] text-gray-400">
                <span class="truncate">{{ l.project || '未关联项目' }}</span>
                <span class="ml-auto shrink-0">{{ l.status }}</span>
              </div>
            </div>
          </div>
          <div v-else class="py-5 text-center text-xs text-gray-400">没有待处理台账 🎉</div>
        </div>

        <!-- 提醒 + 问题数 -->
        <div class="rounded-xl border bg-white p-3 dark:border-gray-700 dark:bg-gray-900">
          <div class="mb-2 flex items-center">
            <span class="text-sm font-medium">即将提醒</span>
            <span class="ml-auto text-xs text-gray-400">
              未关闭问题 <span class="font-medium text-rose-500">{{ openIssueCount }}</span>
            </span>
          </div>
          <div v-for="r in reminders" :key="r.id" class="mb-1 flex items-center gap-2 text-xs">
            <span
              class="h-2 w-2 shrink-0 rounded-full"
              :style="{ backgroundColor: r.color || '#3B82F6' }"
            ></span>
            <span class="truncate" :title="r.title">{{ r.title }}</span>
            <span class="ml-auto shrink-0 text-[10px] text-gray-400">
              {{ (r.remindAt || '').slice(5, 16).replace('T', ' ') }}
            </span>
          </div>
          <div v-if="!reminders.length" class="py-4 text-center text-xs text-gray-400">
            没有设置提醒
          </div>
          <div v-if="recentLearns.length" class="mt-2 border-t pt-2 dark:border-gray-800">
            <div class="mb-1 text-[11px] text-gray-400">最近学习</div>
            <div
              v-for="l in recentLearns"
              :key="l.id"
              class="truncate py-0.5 text-xs"
              :title="l.title"
            >
              · {{ l.title }}
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
