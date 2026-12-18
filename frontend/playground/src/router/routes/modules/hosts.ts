import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    name: 'Hosts',
    path: '/hosts',
    component: () => import('#/views/hosts/index.vue'),
    meta: {
      fullPathKey: false,
      icon: 'lucide:monitor-smartphone',
      order: 9,
      title: '主机管理',
      authority: ['admin'],
    },
  },
];

export default routes;
