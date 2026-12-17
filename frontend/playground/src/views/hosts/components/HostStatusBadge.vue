<script lang="ts" setup>
import { computed } from 'vue';

const props = defineProps<{
  status: 'disabled' | 'offline' | 'online' | 'pending' | 'stale';
}>();

const LABELS: Record<string, string> = {
  online: '在线',
  offline: '离线',
  pending: '待验证',
  disabled: '已停用',
  stale: '数据过期',
};

const label = computed(() => LABELS[props.status] || '待验证');
</script>

<template>
  <span class="host-status-badge" :class="'is-' + status" :data-status="status">
    <span class="host-status-dot" aria-hidden="true"></span>
    <span>{{ label }}</span>
  </span>
</template>

<style scoped>
.host-status-badge {
  --hsb-color: var(--el-color-info, #909399);
  --hsb-soft: var(--el-color-info-light-9, #f4f4f5);
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 9px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: var(--hsb-soft);
  color: var(--hsb-color);
  font-size: 12px;
  font-weight: 550;
  line-height: 1.3;
  white-space: nowrap;
}

.host-status-dot {
  width: 6px;
  height: 6px;
  flex: 0 0 auto;
  border-radius: 50%;
  background: currentColor;
}

.host-status-badge.is-online {
  --hsb-color: var(--el-color-success, #67c23a);
  --hsb-soft: var(--el-color-success-light-9, #f0f9eb);
  border-color: var(--el-color-success-light-7, #c2e7b0);
}

.host-status-badge.is-pending {
  --hsb-color: var(--el-color-warning, #e6a23c);
  --hsb-soft: var(--el-color-warning-light-9, #fdf6ec);
  border-color: var(--el-color-warning-light-7, #f5dab1);
}

.host-status-badge.is-stale {
  --hsb-color: var(--el-color-warning, #e6a23c);
  --hsb-soft: var(--el-color-warning-light-9, #fdf6ec);
  border-color: var(--el-color-warning-light-7, #f5dab1);
}

.host-status-badge.is-offline {
  --hsb-color: var(--el-color-danger, #f56c6c);
  --hsb-soft: var(--el-color-danger-light-9, #fef0f0);
  border-color: var(--el-color-danger-light-7, #fbc4c4);
}

.host-status-badge.is-disabled {
  --hsb-color: var(--el-text-color-secondary, #909399);
  --hsb-soft: var(--el-fill-color-light, #f5f7fa);
  border-color: var(--el-border-color-light, #e4e7ed);
}
</style>
