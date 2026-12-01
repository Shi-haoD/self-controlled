import { defineOverridesPreferences } from '@vben/preferences';

/**
 * @description 项目配置
 * 只需要覆盖项目中的一部分配置，不需要的配置不用覆盖，会自动使用默认配置
 * !!! 更改配置后请清空缓存，否则可能不生效
 */
export const overridesPreferences = defineOverridesPreferences({
  app: {
    name: 'Self Controlled',
  },
  // 默认浅色主题（默认配置里是 dark）
  theme: {
    mode: 'light',
    semiDarkSidebar: false,
  },
  // 侧边栏默认展开，别一进来就收起来
  sidebar: {
    collapsed: false,
    width: 224,
  },
  // 自己的 Logo，不再用 vben 的
  logo: {
    enable: true,
    fit: 'contain',
    source: '/logo.svg',
    sourceDark: '/logo.svg',
  },
  // 页脚版权
  copyright: {
    enable: true,
    companyName: 'Self Controlled',
    companySiteLink: '',
    date: '2026',
    icp: '',
    icpLink: '',
    settingShow: false,
  },
});
