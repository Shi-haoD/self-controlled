import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    meta: { hideInMenu: true, title: 'Univer 测试' },
    name: 'TestGrid',
    path: '/test/grid',
    component: () => import('#/views/test/grid/index.vue'),
  },
];

export default routes;