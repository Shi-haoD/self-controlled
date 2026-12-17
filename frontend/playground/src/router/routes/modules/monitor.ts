import type { RouteRecordRaw } from 'vue-router';

/**
 * 独立服务器监控已整合进 /hosts 的「本机 · self 后端宿主机」来源。
 * 保留 admin 权限与旧地址重定向，仅从菜单隐藏。
 */
const routes: (RouteRecordRaw & { hidden: boolean })[] = [
  {
    name: 'Monitor',
    path: '/monitor',
    redirect: '/hosts?source=local',
    hidden: true,
    meta: {
      icon: 'lucide:server',
      order: 7,
      title: '服务器监控',
      authority: ['admin'],
      hideInMenu: true,
      hideInTab: true,
    },
  },
];

export default routes;
