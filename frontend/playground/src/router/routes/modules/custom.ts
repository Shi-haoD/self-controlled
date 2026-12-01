import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    meta: {
      icon: 'lucide:layout-grid',
      order: 90,
      title: '自定义页面',
    },
    name: 'Custom',
    path: '/custom',
    children: [
      {
        path: '/custom/conn',
        name: 'CustomConn',
        meta: { icon: 'lucide:database', title: '数据连接' },
        component: () => import('#/views/custom/conn/index.vue'),
      },
      {
        path: '/custom/screen',
        name: 'CustomScreen',
        meta: { icon: 'lucide:layout-dashboard', title: '自定义大屏' },
        component: () => import('#/views/custom/screen/index.vue'),
      },
      {
        path: '/custom/report',
        name: 'CustomReport',
        meta: { icon: 'lucide:file-bar-chart', title: '自定义报表' },
        component: () => import('#/views/custom/report/index.vue'),
      },
      {
        path: '/custom/screen/edit/:id',
        name: 'CustomScreenEdit',
        meta: { hideInMenu: true, title: '大屏编辑器', activePath: '/custom/screen' },
        component: () => import('#/views/custom/screen/editor.vue'),
      },
      {
        path: '/custom/report/edit/:id',
        name: 'CustomReportEdit',
        meta: { hideInMenu: true, title: '报表编辑器', activePath: '/custom/report' },
        component: () => import('#/views/custom/report/editor.vue'),
      },
      {
        path: '/custom/view/:id',
        name: 'CustomView',
        meta: { hideInMenu: true, title: '自定义页面预览' },
        component: () => import('#/views/custom/view/index.vue'),
      },
    ],
  },
];

export default routes;
