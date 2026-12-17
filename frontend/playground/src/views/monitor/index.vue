<script lang="ts" setup>
import { onMounted } from 'vue';

import { useRouter } from 'vue-router';

const router = useRouter();

onMounted(() => {
  void router.replace('/hosts?source=local');
});
</script>

<template>
  <div class="monitor-redirect">
    服务器监控已整合到主机管理，正在前往「本机 · self 后端宿主机」…
  </div>
</template>

<style scoped>
.monitor-redirect {
  padding: 48px 16px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 13px;
  text-align: center;
}
</style>
