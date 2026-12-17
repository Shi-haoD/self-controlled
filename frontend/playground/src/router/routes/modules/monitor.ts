import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    name: 'Monitor',
    path: '/monitor',
    component: () => import('#/views/monitor/index.vue'),
    meta: {
      icon: 'lucide:server',
      order: 7,
      title: '服务器监控',
      authority: ['admin'],
    },
  },
];

export default routes;
