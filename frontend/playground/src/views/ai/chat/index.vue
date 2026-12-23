<script lang="ts" setup>
// /ai/chat 是 AiAssistant 单实例的整页入口，不再维护第二套会话状态与发送链路。
// 路由观察与 page-mode 样式在 AiAssistant 内完成；本组件只提供路由落点。
</script>

<template>
  <div class="sc-ai-chat-route-anchor" aria-hidden="true"></div>
</template>
