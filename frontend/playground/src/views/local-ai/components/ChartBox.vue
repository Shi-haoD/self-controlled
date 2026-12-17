<script lang="ts" setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';

import * as echarts from 'echarts';

const props = withDefaults(defineProps<{ height?: string; option: any }>(), {
  height: '280px',
});

const el = ref<HTMLDivElement | null>(null);
let chart: echarts.ECharts | null = null;
let ro: ResizeObserver | null = null;

function render() {
  if (!el.value) return;
  if (!chart) chart = echarts.init(el.value);
  chart.setOption(props.option || {}, true);
}

watch(
  () => props.option,
  () => render(),
  { deep: true },
);

onMounted(() => {
  render();
  ro = new ResizeObserver(() => chart?.resize());
  if (el.value) ro.observe(el.value);
});

onBeforeUnmount(() => {
  ro?.disconnect();
  chart?.dispose();
  chart = null;
});
</script>

<template>
  <div ref="el" :style="{ height, width: '100%' }"></div>
</template>
