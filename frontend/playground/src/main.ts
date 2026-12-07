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

/**
 * 发布新版本后，旧页面里的懒加载 chunk 已经被替换掉，
 * 动态 import 会报「Failed to fetch dynamically imported module」，
 * 表现为点菜单后白屏。这里自动刷新一次，避免用户以为系统坏了。
 */
function reloadOnceForNewVersion() {
  try {
    const key = 'app-stale-chunk-reload';
    const last = Number(sessionStorage.getItem(key) || '0');
    if (Date.now() - last < 30_000) return;
    sessionStorage.setItem(key, String(Date.now()));
  } catch {
    /* ignore */
  }
  window.location.reload();
}

window.addEventListener('vite:preloadError', () => reloadOnceForNewVersion());
window.addEventListener('unhandledrejection', (event) => {
  const msg = String((event as PromiseRejectionEvent)?.reason?.message ?? (event as PromiseRejectionEvent)?.reason ?? '');
  if (
    msg.includes('Failed to fetch dynamically imported module') ||
    msg.includes('Importing a module script failed') ||
    msg.includes('error loading dynamically imported module')
  ) {
    reloadOnceForNewVersion();
  }
});

initApplication();


// 清理 /ppt/ 下历史遗留的 service worker（它会把 PPTist 缓存成旧版本）
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.getRegistrations().then((regs) => {
    regs.forEach((r) => {
      if (r.scope.includes('/ppt/')) r.unregister();
    });
  }).catch(() => {});
}

// 屏蔽「新版本可用」阻塞式弹窗（历史遗留，会挡住页面点击）；改为右下角提示。
(function antiBlockUpdateDialog() {
  const kill = () => {
    document
      .querySelectorAll('.el-message-box, .el-overlay, .el-dialog')
      .forEach((el: any) => {
        const t = el?.innerText || '';
        if (t.includes('新版本可用') || t.includes('获取最新版本')) {
          el.style.display = 'none';
          el.remove?.();
        }
      });
  };
  const mo = new MutationObserver(() => kill());
  window.addEventListener('DOMContentLoaded', () => {
    mo.observe(document.body, { childList: true, subtree: true });
    kill();
  });
})();