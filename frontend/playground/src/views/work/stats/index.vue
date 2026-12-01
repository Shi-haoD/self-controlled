<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { bizApi } from '#/api/biz';

const overview = ref<any>({});
const stats = ref<any>({ total: {}, groups: [], byDay: [], byMonth: [] });
const plan = ref<any>({ byMonth: [], byCategory: [], byResult: [] });

const groupBy = ref('project');
const year = ref(new Date().getFullYear());
const loading = ref(false);

/** 默认本年 1/1 ~ 12/31 */
function yearRange(y: number): [string, string] {
  return [`${y}-01-01`, `${y}-12-31`];
}
const range = ref<[string, string]>(yearRange(new Date().getFullYear()));

function ymd(d: Date) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

const rangeShortcuts = [
  {
    text: '本月',
    value: () => {
      const n = new Date();
      return [ymd(new Date(n.getFullYear(), n.getMonth(), 1)), ymd(new Date(n.getFullYear(), n.getMonth() + 1, 0))];
    },
  },
  {
    text: '本季度',
    value: () => {
      const n = new Date();
      const q = Math.floor(n.getMonth() / 3) * 3;
      return [ymd(new Date(n.getFullYear(), q, 1)), ymd(new Date(n.getFullYear(), q + 3, 0))];
    },
  },
  { text: '本年', value: () => yearRange(new Date().getFullYear()) },
  { text: '去年', value: () => yearRange(new Date().getFullYear() - 1) },
  { text: '全部', value: () => ['2000-01-01', ymd(new Date())] },
];

const groupOptions = [
  { key: 'project', label: '按项目' },
  { key: 'workType', label: '按工作类型' },
  { key: 'user', label: '按人员' },
  { key: 'difficulty', label: '按难度' },
  { key: 'urgency', label: '按紧急程度' },
];

const maxGroup = computed(() =>
  Math.max(1, ...(stats.value.groups || []).map((g: any) => g.actual || 0)),
);
const typeStats = computed<any[]>(() => stats.value.byType || []);
const maxTypeCount = computed(() =>
  Math.max(1, ...typeStats.value.map((t: any) => t.count || 0)),
);

/** 工作类型固定配色 */
function typeColor(name: string) {
  const map: Record<string, string> = {
    新增需求: '#3B82F6',
    bug修复: '#EF4444',
    维护任务: '#10B981',
    新增项目开发: '#8B5CF6',
    需求变更: '#F59E0B',
    学习: '#06B6D4',
    文档编辑: '#6B7280',
    会议: '#EC4899',
    其他非代码需求: '#94A3B8',
    附加需求: '#F97316',
  };
  return map[name] || '#3B82F6';
}

async function loadWork() {
  loading.value = true;
  try {
    const [from, to] = range.value || [];
    stats.value = await bizApi.statsWork({
      date_from: from || undefined,
      date_to: to || undefined,
      group_by: groupBy.value,
    });
  } finally {
    loading.value = false;
  }
}

async function loadPlan() {
  plan.value = await bizApi.statsPlan(year.value);
}

onMounted(async () => {
  overview.value = await bizApi.statsOverview();
  await loadWork();
  await loadPlan();
});
</script>

<template>
  <div class="h-full space-y-3 overflow-y-auto p-3">
    <!-- 全局看板 -->
    <div class="grid grid-cols-6 gap-3">
      <div
        v-for="card in [
          { label: '项目总数', key: 'projects', sub: `进行中 ${overview.projectsActive ?? 0}` },
          { label: '维护项目', key: 'maintains', sub: '在维护的库' },
          { label: '未关闭问题', key: 'issuesOpen', sub: `累计 ${overview.issuesTotal ?? 0}` },
          { label: '年度计划', key: 'plansThisYear', sub: `完成 ${overview.plansDone ?? 0}` },
          { label: '本月工时', key: 'monthHours', sub: '实际填报' },
          { label: '学习时长', key: 'studyHours', sub: '累计小时' },
        ]"
        :key="card.key"
        class="rounded-lg border bg-white p-3 dark:border-gray-700 dark:bg-gray-900"
      >
        <div class="text-xs text-gray-500">{{ card.label }}</div>
        <div class="mt-1 text-xl font-semibold">{{ overview[card.key] ?? 0 }}</div>
        <div class="mt-0.5 text-xs text-gray-400">{{ card.sub }}</div>
      </div>
    </div>

    <!-- 工作统计 -->
    <div class="rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900">
      <div class="mb-3 flex flex-wrap items-center gap-2">
        <h3 class="text-sm font-medium">工作统计</h3>
        <el-date-picker
          v-model="range"
          type="daterange"
          size="small"
          unlink-panels
          range-separator="~"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          value-format="YYYY-MM-DD"
          :shortcuts="rangeShortcuts"
          style="width: 260px"
          @change="loadWork"
        />
        <el-select v-model="groupBy" size="small" style="width: 130px" @change="loadWork">
          <el-option v-for="g in groupOptions" :key="g.key" :label="g.label" :value="g.key" />
        </el-select>
        <el-button size="small" type="primary" :loading="loading" @click="loadWork">统计</el-button>
        <span class="ml-auto text-xs text-gray-400">
          共 {{ stats.total?.records ?? 0 }} 条记录
        </span>
      </div>

      <div class="mb-4 grid grid-cols-3 gap-3 text-center">
        <div class="rounded bg-gray-50 p-2 dark:bg-gray-800">
          <div class="text-xs text-gray-500">实际工时</div>
          <div class="text-lg font-semibold">{{ stats.total?.actualHours ?? 0 }}</div>
        </div>
        <div class="rounded bg-gray-50 p-2 dark:bg-gray-800">
          <div class="text-xs text-gray-500">单条均值</div>
          <div class="text-lg font-semibold">{{ stats.total?.avgPerRecord ?? 0 }}</div>
        </div>
        <div class="rounded bg-gray-50 p-2 dark:bg-gray-800">
          <div class="text-xs text-gray-500">休息时间</div>
          <div class="text-lg font-semibold">{{ stats.total?.restHours ?? 0 }}</div>
        </div>
      </div>

      <div class="grid grid-cols-2 gap-4">
        <div>
          <div class="mb-2 text-xs text-gray-500">分组明细</div>
          <div class="max-h-72 space-y-1 overflow-auto text-xs">
            <div v-for="g in stats.groups" :key="g.name" class="flex items-center gap-2">
              <span class="w-32 truncate" :title="g.name">{{ g.name }}</span>
              <div class="h-2 flex-1 rounded bg-gray-100 dark:bg-gray-800">
                <div
                  class="h-2 rounded bg-primary"
                  :style="{ width: `${Math.min(100, (g.actual / maxGroup) * 100)}%` }"
                ></div>
              </div>
              <span class="w-24 text-right text-gray-500">
                {{ g.actual }}h / {{ g.count }}条
              </span>
            </div>
            <div v-if="!stats.groups?.length" class="py-6 text-center text-gray-400">
              暂无数据
            </div>
          </div>
        </div>

        <div>
          <div class="mb-1 flex items-center gap-2">
            <span class="text-xs text-gray-500">按类型统计（工作类型）</span>
            <span class="ml-auto text-xs text-gray-400">条数 / 工时</span>
          </div>
          <div class="max-h-72 space-y-1 overflow-auto text-xs">
            <div v-for="t in typeStats" :key="t.name" class="flex items-center gap-2">
              <span class="w-24 truncate" :title="t.name">{{ t.name }}</span>
              <div class="h-2 flex-1 rounded bg-gray-100 dark:bg-gray-800">
                <div
                  class="h-2 rounded"
                  :style="{ width: `${Math.min(100, (t.count / maxTypeCount) * 100)}%`, backgroundColor: typeColor(t.name) }"
                ></div>
              </div>
              <span class="w-20 text-right text-gray-500">{{ t.count }}条 / {{ t.hours }}h</span>
              <span class="w-10 text-right text-gray-400">{{ t.percent }}%</span>
            </div>
            <div v-if="!typeStats.length" class="py-6 text-center text-gray-400">暂无数据</div>
          </div>
        </div>
      </div>
    </div>

    <!-- 年度计划统计 -->
    <div class="rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900">
      <div class="mb-3 flex items-center gap-2">
        <h3 class="text-sm font-medium">年度计划统计</h3>
        <input
          v-model.number="year"
          type="number"
          class="w-24 rounded border bg-transparent px-2 py-1 text-xs dark:border-gray-600"
        />
        <button class="rounded border px-3 py-1 text-xs dark:border-gray-600" @click="loadPlan">
          统计
        </button>
        <span class="ml-auto text-xs text-gray-400">
          完成率 {{ plan.rate ?? 0 }}%（{{ plan.done ?? 0 }}/{{ plan.total ?? 0 }}）
        </span>
      </div>

      <div class="grid grid-cols-2 gap-4">
        <div>
          <div class="mb-2 text-xs text-gray-500">按月</div>
          <div class="space-y-1 text-xs">
            <div v-for="m in plan.byMonth" :key="m.month" class="flex items-center gap-2">
              <span class="w-16 text-gray-500">{{ m.month || '-' }} 月</span>
              <div class="h-2 flex-1 rounded bg-gray-100 dark:bg-gray-800">
                <div
                  class="h-2 rounded bg-green-500"
                  :style="{ width: `${m.total ? (m.done / m.total) * 100 : 0}%` }"
                ></div>
              </div>
              <span class="w-14 text-right">{{ m.done }}/{{ m.total }}</span>
            </div>
          </div>
        </div>
        <div>
          <div class="mb-2 text-xs text-gray-500">按类别 / 结果</div>
          <div class="space-y-1 text-xs">
            <div v-for="c in plan.byCategory" :key="c.name" class="flex justify-between">
              <span>{{ c.name }}</span>
              <span class="text-gray-500">{{ c.done }}/{{ c.total }}</span>
            </div>
            <div class="mt-2 border-t pt-2 dark:border-gray-700">
              <div v-for="r in plan.byResult" :key="r.name" class="flex justify-between">
                <span>{{ r.name }}</span>
                <span class="text-gray-500">{{ r.value }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
