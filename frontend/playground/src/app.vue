<script lang="ts" setup>
import { computed } from 'vue';

import { useAntdDesignTokens, useElementPlusDesignTokens } from '@vben/hooks';
import { preferences, usePreferences } from '@vben/preferences';

import { App, ConfigProvider, theme } from 'ant-design-vue';

import { antdLocale } from '#/locales';

defineOptions({ name: 'App' });

const { isDark } = usePreferences();
const { tokens } = useAntdDesignTokens();
useElementPlusDesignTokens();

const tokenTheme = computed(() => {
  const algorithm = isDark.value
    ? [theme.darkAlgorithm]
    : [theme.defaultAlgorithm];

  // antd 紧凑模式算法
  if (preferences.app.compact) {
    algorithm.push(theme.compactAlgorithm);
  }

  return {
    algorithm,
    token: tokens,
  };
});
</script>

<template>
  <ConfigProvider :locale="antdLocale" :theme="tokenTheme">
    <App>
      <RouterView />
    </App>
  </ConfigProvider>
</template>

<style>
/*
 * 移动端（≤768px）适配：el-dialog / el-drawer 的 width 是元素上的固定像素
 *（如 760px / 480px），窄屏会超出视口；这里只加 max-width 限宽，
 * 不改原有 width，桌面端不受影响。
 */
@media (max-width: 768px) {
  .el-dialog {
    max-width: 92vw;
  }

  .el-drawer {
    max-width: 92vw;
  }
}
</style>
