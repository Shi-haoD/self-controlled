<script lang="ts" setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { useRoute } from 'vue-router';
import { useAccessStore } from '@vben/stores';
import { message } from 'ant-design-vue';

const ROUTE_TAB_MAP: Record<string, string> = {
  LocalAiOverview: 'dashboard',
  LocalAiChat: 'chat',
  LocalAiKeys: 'keys',
  LocalAiUsage: 'usage',
  LocalAiLogs: 'logs',
  LocalAiApi: 'api',
  LocalAiSettings: 'settings',
  LocalAiModel: 'model',
  LocalAiOps: 'ops',
  LocalAiLearn: 'learn',
  LocalAiDocs: 'docs',
};

const route = useRoute();
const accessStore = useAccessStore();
const frameRef = ref<HTMLIFrameElement | null>(null);
const tab = computed(() => ROUTE_TAB_MAP[String(route.name || '')] ?? 'dashboard');
const src = computed(() => `/api/v1/local-ai/ui?embed=1#/${tab.value}`);
let lastExpiredTip = 0;

function postToken() {
  const frameWindow = frameRef.value?.contentWindow;
  if (!frameWindow) return;
  frameWindow.postMessage(
    { type: 'self-token', token: accessStore.accessToken || '' },
    window.location.origin,
  );
}

function onMessage(event: MessageEvent) {
  if (event.origin !== window.location.origin) return;
  if (event.source !== frameRef.value?.contentWindow) return;
  const data = event.data;
  if (!data || typeof data !== 'object') return;
  if (data.type === 'self-token-request') {
    postToken();
  } else if (data.type === 'self-auth-expired') {
    const now = Date.now();
    if (now - lastExpiredTip > 5000) {
      lastExpiredTip = now;
      message.warning('本地 AI 登录状态已过期，请刷新页面重新登录');
    }
  }
}

function onFrameLoad() {
  postToken();
}

onMounted(() => {
  window.addEventListener('message', onMessage);
});
onBeforeUnmount(() => {
  window.removeEventListener('message', onMessage);
});
</script>

<template>
  <div
    class="overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
    :style="{ height: 'calc(100vh - 96px)' }"
  >
    <iframe
      ref="frameRef"
      :src="src"
      class="h-full w-full border-0"
      title="本地 AI 模型"
      allow="clipboard-read; clipboard-write"
      @load="onFrameLoad"
    ></iframe>
  </div>
</template>
