import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    meta: {
      icon: 'lucide:clipboard-list',
      order: 1,
      title: '工作记录',
    },
    name: 'Work',
    path: '/work',
    children: [
      {
        path: '/work/calendar',
        name: 'WorkCalendar',
        meta: { icon: 'lucide:calendar', title: '日历' },
        component: () => import('#/views/work/calendar/index.vue'),
      },
      {
        path: '/work/daily',
        name: 'WorkDaily',
        meta: { icon: 'lucide:calendar-days', title: '日常记录', keepAlive: true },
        component: () => import('#/views/work/daily/index.vue'),
      },
      {
        path: '/work/ledger',
        name: 'WorkLedger',
        meta: { icon: 'lucide:clipboard-list', title: '工作台账', keepAlive: true },
        component: () => import('#/views/work/ledger/index.vue'),
      },
      {
        path: '/work/plan',
        name: 'WorkPlan',
        meta: { icon: 'lucide:target', title: '年度计划' },
        component: () => import('#/views/work/plan/index.vue'),
      },
      {
        path: '/work/issue',
        name: 'WorkIssue',
        meta: { icon: 'lucide:bug', title: '问题记录', keepAlive: true },
        component: () => import('#/views/work/issue/index.vue'),
      },
      {
        path: '/work/study',
        name: 'WorkStudy',
        meta: { icon: 'lucide:book-open', title: '学习记录', keepAlive: true },
        component: () => import('#/views/work/study/index.vue'),
      },
      {
        path: '/work/config',
        name: 'WorkConfig',
        meta: { icon: 'lucide:settings-2', title: '配置项' },
        component: () => import('#/views/work/config/index.vue'),
      },
      {
        path: '/work/stats',
        name: 'WorkStats',
        meta: { icon: 'lucide:bar-chart-3', title: '工作统计' },
        component: () => import('#/views/work/stats/index.vue'),
      },
    ],
  },
  {
    meta: {
      icon: 'lucide:folder-kanban',
      order: 2,
      title: '项目管理',
    },
    name: 'Project',
    path: '/project',
    children: [
      {
        path: '/project/board',
        name: 'ProjectBoard',
        meta: { icon: 'lucide:kanban', title: '项目看板' },
        component: () => import('#/views/project/board/index.vue'),
      },
      {
        path: '/project/links',
        name: 'ProjectLinks',
        meta: { icon: 'lucide:link', title: '项目链接' },
        component: () => import('#/views/project/links/index.vue'),
      },
      {
        path: '/project/info',
        name: 'ProjectInfo',
        meta: { icon: 'lucide:folder-tree', title: '项目信息' },
        component: () => import('#/views/project/info/index.vue'),
      },
      {
        path: '/project/intake',
        name: 'ProjectIntake',
        meta: { icon: 'lucide:inbox', title: '文档收件箱' },
        component: () => import('#/views/project/intake/index.vue'),
      },
      {
        path: '/project/bug',
        name: 'ProjectBug',
        meta: { icon: 'lucide:bug', title: 'Bug 管理' },
        component: () => import('#/views/project/bug/index.vue'),
      },
      // 项目列表页暂时下线（项目信息/看板已覆盖）
      // {
      // path: '/project/list',
      // name: 'ProjectList',
      // meta: { icon: 'lucide:folder', title: '项目列表' },
      // component: () => import('#/views/project/list/index.vue'),
      // },
    ],
  },
];

export default routes;
