import type { Router } from 'vue-router';

import { LOGIN_PATH } from '@vben/constants';
import { preferences } from '@vben/preferences';
import { useAccessStore, useUserStore } from '@vben/stores';
import { startProgress, stopProgress } from '@vben/utils';

import { accessRoutes, coreRouteNames } from '#/router/routes';
import { useAuthStore } from '#/store';

import { generateAccess } from './access';

/**
 * 使用 Univer 表格的页面（crud-page）。Univer 会自己往容器里塞一堆 DOM，
 * 前端路由在这些页面之间/之后切换时，Vue 的 patch 会被它的 DOM 破坏，
 * 结果是「点完工作台账，再点别的页面全白」。已尝试过 dispose、detach 容器、
 * keepAlive 均无法稳定解决，这里直接用整页跳转：离开这类页面时刷新一次，
 * 保证目标页面一定能正常渲染。
 */
const GRID_ROUTE_NAMES = new Set([
  'WorkDaily',
  'WorkIssue',
  'WorkLedger',
  'WorkStudy',
]);
const GRID_LEAVE_FLAG = '__vben_grid_leave__';

/**
 * 旧版兜底：Univer 页面离开时整页刷新。
 * 2b1「点完表格页再点别的白屏」的真正根因已在 crud-page 修掉
 * （组件模板曾是多根节点，导致上层 Transition 卸载异常）。
 * 保留函数与开关，默认走软跳转（SPA），如需回退把下面改成 true 即可。
 */
const FORCE_RELOAD_ON_GRID_LEAVE = false;

function setupGridLeaveGuard(router: Router) {
  router.beforeEach((to, from) => {
    if (!FORCE_RELOAD_ON_GRID_LEAVE) {
      return true;
    }
    const fromName = String(from.name || '');
    const toName = String(to.name || '');
    if (!fromName || !GRID_ROUTE_NAMES.has(fromName) || fromName === toName) {
      return true;
    }
    if (sessionStorage.getItem(GRID_LEAVE_FLAG)) {
      return true;
    }
    sessionStorage.setItem(GRID_LEAVE_FLAG, '1');
    const base = `${window.location.origin}${window.location.pathname}`;
    window.location.replace(`${base}#${to.fullPath}`);
    return false;
  });

  router.afterEach(() => {
    // 整页刷新已经完成，清掉标记，避免影响后续的正常跳转
    sessionStorage.removeItem(GRID_LEAVE_FLAG);
  });
}

/**
 * 通用守卫配置
 * @param router
 */
function setupCommonGuard(router: Router) {
  // 记录已经加载的页面
  const loadedPaths = new Set<string>();

  router.beforeEach((to) => {
    to.meta.loaded = loadedPaths.has(to.path);

    // 页面加载进度条
    if (!to.meta.loaded && preferences.transition.progress) {
      startProgress();
    }
    return true;
  });

  router.afterEach((to) => {
    // 记录页面是否加载,如果已经加载，后续的页面切换动画等效果不在重复执行
    loadedPaths.add(to.path);

    // 关闭页面加载进度条
    if (preferences.transition.progress) {
      stopProgress();
    }
  });
}

/**
 * 权限访问守卫配置
 * @param router
 */
function setupAccessGuard(router: Router) {
  router.beforeEach(async (to, from) => {
    const accessStore = useAccessStore();
    const userStore = useUserStore();
    const authStore = useAuthStore();
    // 基本路由，这些路由不需要进入权限拦截
    if (coreRouteNames.includes(to.name as string)) {
      if (to.path === LOGIN_PATH && accessStore.accessToken) {
        return decodeURIComponent(
          (to.query?.redirect as string) ||
            userStore.userInfo?.homePath ||
            preferences.app.defaultHomePath,
        );
      }
      return true;
    }

    // accessToken 检查
    if (!accessStore.accessToken) {
      // 明确声明忽略权限访问权限，则可以访问
      if (to.meta.ignoreAccess) {
        return true;
      }

      // 没有访问权限，跳转登录页面
      if (to.fullPath !== LOGIN_PATH) {
        return {
          path: LOGIN_PATH,
          // 如不需要，直接删除 query
          query:
            to.fullPath === preferences.app.defaultHomePath
              ? {}
              : { redirect: encodeURIComponent(to.fullPath) },
          // 携带当前跳转的页面，登录后重新跳转该页面
          replace: true,
        };
      }
      return to;
    }

    // 是否已经生成过动态路由
    if (accessStore.isAccessChecked) {
      return true;
    }

    // 生成路由表
    // 当前登录用户拥有的角色标识列表
    const userInfo = userStore.userInfo || (await authStore.fetchUserInfo());
    const userRoles = userInfo.roles ?? [];

    // 生成菜单和路由
    const { accessibleMenus, accessibleRoutes } = await generateAccess({
      roles: userRoles,
      router,
      // 则会在菜单中显示，但是访问会被重定向到403
      routes: accessRoutes,
    });

    // 保存菜单信息和路由信息
    accessStore.setAccessMenus(accessibleMenus);
    accessStore.setAccessRoutes(accessibleRoutes);
    accessStore.setIsAccessChecked(true);
    let redirectPath: string;
    if (from.query.redirect) {
      redirectPath = from.query.redirect as string;
    } else if (to.fullPath === preferences.app.defaultHomePath) {
      redirectPath = preferences.app.defaultHomePath;
    } else if (userInfo.homePath && to.fullPath === userInfo.homePath) {
      redirectPath = userInfo.homePath;
    } else {
      redirectPath = to.fullPath;
    }
    return {
      ...router.resolve(decodeURIComponent(redirectPath)),
      replace: true,
    };
  });
}

/**
 * 项目守卫配置
 * @param router
 */
function createRouterGuard(router: Router) {
  /** 离开表格页时强制整页跳转 */
  setupGridLeaveGuard(router);
  /** 通用 */
  setupCommonGuard(router);
  /** 权限访问 */
  setupAccessGuard(router);
}

export { createRouterGuard };
