import type { RouteRecordRaw } from 'vue-router';

import type { GenerateMenuAndRoutesOptions } from '@vben/types';

import { generateAccessible } from '@vben/access';
import { preferences } from '@vben/preferences';

import { message } from 'ant-design-vue';

import { getAllMenusApi } from '#/api';
import { requestClient } from '#/api/request';
import { BasicLayout, IFrameView } from '#/layouts';
import { $t } from '#/locales';

const forbiddenComponent = () => import('#/views/_core/fallback/forbidden.vue');

/**
 * 把「自定义大屏/报表」挂载的菜单注入到侧边栏。
 * 前端路由模式下侧边栏来自静态路由，这里把 sys_menu 里挂载的条目补进去。
 */
async function injectMountedViews(routes: RouteRecordRaw[]) {
  let mounted: any[] = [];
  try {
    const res: any = await requestClient.get('/custom/screens-mounted');
    mounted = Array.isArray(res) ? res : res?.items || [];
  } catch {
    return routes;
  }
  if (!mounted.length) {
    return routes;
  }

  const extra: RouteRecordRaw[] = mounted.map((m) => ({
    path: m.path || `/custom/view/${m.id}`,
    name: `CustomView_${m.id}`,
    meta: {
      icon: m.icon || 'lucide:layout-dashboard',
      order: 100 + Number(m.sort_order || 0),
      title: m.title,
    },
    component: () => import('#/views/custom/view/index.vue'),
  })) as RouteRecordRaw[];

  const customRoot = routes.find((r) => r.path === '/custom');
  if (customRoot) {
    customRoot.children = [...(customRoot.children || []), ...extra] as any;
    return routes;
  }
  return [...routes, ...extra];
}

async function generateAccess(options: GenerateMenuAndRoutesOptions) {
  const pageMap: ComponentRecordType = import.meta.glob('../views/**/*.vue');

  const layoutMap: ComponentRecordType = {
    BasicLayout,
    IFrameView,
  };

  const accessible = await generateAccessible(preferences.app.accessMode, {
    ...options,
    fetchMenuListAsync: async () => {
      message.loading({
        content: `${$t('common.loadingMenu')}...`,
        duration: 1.5,
      });
      return await getAllMenusApi();
    },
    // 可以指定没有权限跳转403页面
    forbiddenComponent,
    // 如果 route.meta.menuVisibleWithForbidden = true
    layoutMap,
    pageMap,
  });

  // 注入自定义大屏/报表到侧边栏
  if (Array.isArray(accessible)) {
    return await injectMountedViews(accessible as unknown as RouteRecordRaw[]);
  }
  return accessible;
}

type ComponentRecordType = Record<string, () => Promise<any>>;

export { generateAccess };
