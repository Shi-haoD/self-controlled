<script lang="ts" setup>
import { nextTick, onMounted, ref, watch } from 'vue';

import { EchartsUI, useEcharts } from '@vben/plugins/echarts';

const props = withDefaults(
  defineProps<{
    title?: string;
    subtitle?: string;
    option: any;
    height?: string;
    empty?: boolean;
  }>(),
  { height: '320px', empty: false, title: '', subtitle: '' },
);

const chartRef = ref();
const { renderEcharts, getChartInstance } = useEcharts(chartRef);

async function draw() {
  if (!props.option) return;
  await nextTick();
  renderEcharts(props.option, true);
}

function exportPng() {
  const inst = getChartInstance();
  if (!inst) return;
  const url = inst.getDataURL({ pixelRatio: 2, backgroundColor: '#fff' });
  const a = document.createElement('a');
  a.href = url;
  a.download = `${props.title || 'chart'}.png`;
  a.click();
}

onMounted(draw);
watch(() => props.option, draw, { deep: true });
</script>

<template>
  <div class="rounded-lg border bg-white p-3 dark:border-gray-700 dark:bg-gray-900">
    <div class="mb-1 flex items-baseline gap-2">
      <span class="text-sm font-medium">{{ title }}</span>
      <span v-if="subtitle" class="text-xs text-gray-400">{{ subtitle }}</span>
      <button
        class="ml-auto text-xs text-gray-400 hover:text-primary"
        @click="exportPng"
      >
        导出 PNG
      </button>
    </div>
    <div v-if="empty" class="flex items-center justify-center text-xs text-gray-400" :style="{ height }">
      暂无数据
    </div>
    <EchartsUI v-show="!empty" ref="chartRef" :height="height" />
  </div>
</template>
