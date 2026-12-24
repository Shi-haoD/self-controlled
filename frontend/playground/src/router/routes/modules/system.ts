import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    meta: {
      icon: 'ion:settings-outline',
      order: 9997,
      title: '系统管理',
    },
    name: 'System',
    path: '/system',
    children: [
      {
        path: '/system/user',
        name: 'SystemUser',
        meta: {
          icon: 'mdi:account-multiple',
          title: '用户管理',
        },
        component: () => import('#/views/system/user/index.vue'),
      },
      {
        path: '/system/role',
        name: 'SystemRole',
        meta: {
          icon: 'mdi:account-group',
          title: '角色管理',
        },
        component: () => import('#/views/system/role/index.vue'),
      },
      {
        path: '/system/menu',
        name: 'SystemMenu',
        meta: {
          icon: 'mdi:menu',
          title: '菜单管理',
        },
        component: () => import('#/views/system/menu/index.vue'),
      },
      {
        path: '/system/apikey',
        name: 'SystemApiKey',
        // 旧 AiApiKey 归档页不参与 AI 路由；统一回到真实服务商与用量管理。
        redirect: { path: '/ai/settings', query: { tab: 'providers' } },
        meta: { hideInMenu: true, icon: 'lucide:key-round', title: 'API Key 管理' },
      },
      {
        path: '/system/dept',
        name: 'SystemDept',
        meta: {
          icon: 'charm:organisation',
          title: '部门管理',
        },
        component: () => import('#/views/system/dept/index.vue'),
      },
    ],
  },
];

export default routes;
