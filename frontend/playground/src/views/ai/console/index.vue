<script lang="ts" setup>
import { ref } from 'vue';

const target = 'http://127.0.0.1:11434/';
const frameKey = ref(0);

function reload() {
  frameKey.value += 1;
}

function openNewTab() {
  window.open(target, '_blank');
}
</script>

<template>
  <div class="flex h-full flex-col gap-2 p-3">
    <div
      class="flex items-center justify-between rounded-lg border bg-white px-3 py-2 text-sm dark:border-gray-700 dark:bg-gray-900"
    >
      <div class="flex items-center gap-2">
        <span class="font-medium">AI 管理控制台</span>
        <a
          :href="target"
          target="_blank"
          class="text-xs text-blue-600 hover:underline"
          >{{ target }}</a
        >
      </div>
      <div class="flex gap-2">
        <button
          class="rounded border px-3 py-1 text-xs dark:border-gray-600"
          @click="reload"
        >
          刷新
        </button>
        <button
          class="rounded border px-3 py-1 text-xs dark:border-gray-600"
          @click="openNewTab"
        >
          新窗口打开
        </button>
      </div>
    </div>

    <div
      class="min-h-0 flex-1 overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
    >
      <iframe
        :key="frameKey"
        :src="target"
        class="h-full w-full border-0"
        title="AI 管理控制台"
        allow="clipboard-read; clipboard-write"
      ></iframe>
    </div>

    <div class="text-xs text-gray-400">
      如果这里白屏，通常是对方站点设置了 X-Frame-Options / CSP 禁止被嵌入，可点「新窗口打开」。
    </div>
  </div>
</template>
