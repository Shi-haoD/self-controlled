import { initPreferences } from '@vben/preferences';
import { unmountGlobalLoading } from '@vben/utils';

import { overridesPreferences } from './preferences';

/**
 * 一次性迁移：把历史保存的深色偏好清掉，让新的「默认浅色」生效。
 * 只执行一次，之后用户在右上角自己切换的主题会被正常保留。
 */
function migrateThemeOnce(namespace: string) {
  try {
    const marker = `${namespace}-theme-light-v1`;
    if (localStorage.getItem(marker)) return;
    Object.keys(localStorage)
      .filter((k) => k.includes('preferences'))
      .forEach((k) => localStorage.removeItem(k));
    localStorage.setItem(marker, '1');
  } catch {
    /* localStorage 不可用时忽略 */
  }
}

/**
 * 应用初始化完成之后再进行页面加载渲染
 */
async function initApplication() {
  // name用于指定项目唯一标识
  // 用于区分不同项目的偏好设置以及存储数据的key前缀以及其他一些需要隔离的数据
  const env = import.meta.env.PROD ? 'prod' : 'dev';
  const appVersion = import.meta.env.VITE_APP_VERSION;
  const namespace = `${import.meta.env.VITE_APP_NAMESPACE}-${appVersion}-${env}`;

  migrateThemeOnce(namespace);

  // app偏好设置初始化
  await initPreferences({
    namespace,
    overrides: overridesPreferences,
  });

  // 启动应用并挂载
  // vue应用主要逻辑及视图
  const { bootstrap } = await import('./bootstrap');
  await bootstrap(namespace);

  // 移除并销毁loading
  unmountGlobalLoading();
}

initApplication();


// 清理 /ppt/ 下历史遗留的 service worker（它会把 PPTist 缓存成旧版本）
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.getRegistrations().then((regs) => {
    regs.forEach((r) => {
      if (r.scope.includes('/ppt/')) r.unregister();
    });
  }).catch(() => {});
}
