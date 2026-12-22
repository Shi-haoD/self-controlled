<script lang="ts" setup>
import type { AiChatPreview } from '#/api/ai/prompt';

import { computed, nextTick, onMounted, ref, watch } from 'vue';

import { message } from 'ant-design-vue';
import { ElMessageBox } from 'element-plus';

import { useAccessStore } from '@vben/stores';

import { aiApi } from '#/api/ai';
import { aiPromptApi, promptApiErrorMessage } from '#/api/ai/prompt';
import PromptPreviewDialog from '#/components/ai-prompt-preview/PromptPreviewDialog.vue';
import { usePromptPreviewGate } from '#/components/ai-prompt-preview/use-prompt-preview';
import { useAvailableModels } from '#/components/model-picker/use-available-models';

interface Msg {
  role: 'assistant' | 'user';
  content: string;
  time?: string;
  pending?: boolean;
  /** 本次回复是否在用户显式确认预览后发送。 */
  confirmed?: boolean;
  tokens?: number;
  latency?: number;
  error?: boolean;
  /** 本次错误要求重新走预览确认（例如 4020/4004/4009）。 */
  retryNeedsPreview?: boolean;
}

const accessStore = useAccessStore();
const apiBase = (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

const conversations = ref<any[]>([]);
const {
  catalog: modelCatalog,
  providers,
  groups: modelGroups,
  loading: modelsLoading,
  error: modelsError,
  hasModel,
  defaultSelection,
  refresh: refreshAvailableModels,
} = useAvailableModels();
const providerId = ref<number | null>(null);
const model = ref('');
const conversationId = ref<number | undefined>();
const messages = ref<Msg[]>([]);
const input = ref('');
const sending = ref(false);
const useStream = ref(true);
const listRef = ref<HTMLElement>();
const abortCtrl = ref<AbortController | null>(null);
const confirmChat = ref(true);
/** “重答”针对的助手消息下标与对应的历史用户文本；普通发送时均为空。 */
const regenIndex = ref<number | null>(null);
const regenText = ref('');
let prefsSeq = 0;

const suggestions = [
  '把这周的工作总结成 5 条要点',
  '帮我写一段述职报告的开头',
  '用表格对比下几个项目的进度',
  '我最近的学习记录有什么规律？',
];

const canSend = computed(() => input.value.trim().length > 0 && !sending.value);
const currentProvider = computed(() => providers.value.find((p) => p.id === providerId.value));

/** 极简 Markdown 渲染（标题/列表/代码块/粗体/行内代码） */
function md2html(md: string) {
  const esc = (s: string) =>
    s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const blocks = (md || '').split(/```/);
  let out = '';
  blocks.forEach((block, i) => {
    if (i % 2 === 1) {
      const code = block.replace(/^[a-zA-Z]*\n/, '');
      out += `<pre class="code-block"><code>${esc(code)}</code></pre>`;
      return;
    }
    const lines = block.split('\n');
    let inList = false;
    for (const raw of lines) {
      const line = raw.trimEnd();
      if (/^###\s+/.test(line)) {
        if (inList) { out += '</ul>'; inList = false; }
        out += `<h4>${esc(line.replace(/^###\s+/, ''))}</h4>`;
      } else if (/^##\s+/.test(line)) {
        if (inList) { out += '</ul>'; inList = false; }
        out += `<h3>${esc(line.replace(/^##\s+/, ''))}</h3>`;
      } else if (/^#\s+/.test(line)) {
        if (inList) { out += '</ul>'; inList = false; }
        out += `<h2>${esc(line.replace(/^#\s+/, ''))}</h2>`;
      } else if (/^[-*]\s+/.test(line)) {
        if (!inList) { out += '<ul>'; inList = true; }
        out += `<li>${esc(line.replace(/^[-*]\s+/, ''))}</li>`;
      } else if (line === '') {
        if (inList) { out += '</ul>'; inList = false; }
      } else {
        if (inList) { out += '</ul>'; inList = false; }
        out += `<p>${esc(line)}</p>`;
      }
    }
    if (inList) out += '</ul>';
  });
  return out
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>');
}

function htmlOf(m: Msg) {
  return md2html(m.content);
}

/** 组合键 `${providerId}::${modelId}` */
const modelKey = computed<string>({
  get() {
    return providerId.value !== null && model.value
      ? `${providerId.value}::${model.value}`
      : '';
  },
  set(v) {
    const [pid, mid] = String(v ?? '').split('::');
    providerId.value = pid ? Number(pid) : null;
    model.value = mid || '';
  },
});

function formatCtx(n?: null | number) {
  if (!n) return '';
  if (n >= 1_000_000) return `${Math.round(n / 1_000_000)}M`;
  if (n >= 1000) return `${Math.round(n / 1000)}K`;
  return String(n);
}

const modelCatalogInitialized = ref(false);

/**
 * 目录每次刷新后校验当前选择：已停用/消失的服务商或模型立即清空，
 * 首次加载时采用后端给出的默认服务商/默认模型。
 */
function applyCatalogSelection() {
  if (!modelCatalog.value) return;
  const hasSelection = providerId.value !== null || !!model.value;
  if (hasSelection && !hasModel(providerId.value, model.value)) {
    providerId.value = null;
    model.value = '';
  } else if (!hasSelection && !modelCatalogInitialized.value) {
    const def = defaultSelection();
    if (def) {
      providerId.value = def.providerId;
      model.value = def.model;
    }
  }
  modelCatalogInitialized.value = true;
}

watch(modelCatalog, applyCatalogSelection);

const modelPlaceholder = computed(() => {
  if (modelGroups.value.length > 0) return '选择模型';
  if (modelsError.value) return '模型加载失败，请重试';
  if (modelsLoading.value || !modelCatalog.value) return '正在加载模型…';
  return '暂无可用模型';
});

const modelNoDataText = computed(() => {
  if (modelsError.value) return `加载失败：${modelsError.value}`;
  if (modelsLoading.value || !modelCatalog.value) return '正在加载可用模型…';
  return '暂无可用模型，请联系管理员启用服务商';
});

const modelSummary = computed(() => {
  if (currentProvider.value && model.value) return `${currentProvider.value.name} · ${model.value}`;
  if (modelCatalog.value && modelGroups.value.length === 0) return '暂无可用模型';
  if (modelsError.value && modelGroups.value.length === 0) return '模型目录加载失败';
  if (!modelCatalogInitialized.value) return '正在加载模型…';
  return '未指定模型（使用后端默认）';
});

async function refreshModels() {
  const ok = await refreshAvailableModels();
  if (ok) message.success('模型列表已刷新');
  else message.error('模型列表刷新失败，请重试');
}

async function loadConversations() {
  try {
    conversations.value = await aiApi.listConversations();
  } catch {
    /* ignore */
  }
}

async function openConversation(id: number) {
  if (sending.value) return;
  conversationId.value = id;
  const detail = await aiApi.getConversation(id);
  messages.value = (detail.messages || []).map((m) => ({
    role: m.role as 'assistant' | 'user',
    content: m.content,
    time: m.createTime,
    tokens: m.tokens,
  }));
  scrollBottom();
}

function newConversation() {
  if (sending.value) return;
  conversationId.value = undefined;
  messages.value = [];
}

async function removeConversation(id: number) {
  const confirmed = await ElMessageBox.confirm(
    '删除后该会话的消息记录不可恢复，确定删除吗？',
    '删除会话',
    { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
  )
    .then(() => true)
    .catch(() => false);
  if (!confirmed) return;

  try {
    await aiApi.deleteConversation(id);
    if (conversationId.value === id) newConversation();
    await loadConversations();
    message.success('已删除会话');
  } catch (e: any) {
    message.error(e?.message || '删除失败');
  }
}

async function renameConversation(c: any) {
  const title = window.prompt('会话标题', c.title || '');
  if (!title) return;
  await aiApi.renameConversation(c.id, title);
  await loadConversations();
}

function scrollBottom() {
  nextTick(() => {
    if (listRef.value) listRef.value.scrollTop = listRef.value.scrollHeight;
  });
}

function nowTime() {
  return new Date().toLocaleTimeString('zh-CN', { hour12: false });
}

/** 当前要发送的正文：普通输入，或“重答”时定位到的历史用户消息。 */
function activeSendText() {
  return regenIndex.value === null ? input.value.trim() : regenText.value;
}

/** 与 /ai/chat/stream 的 body 完全一致的请求体；预览与发送都用这一份结构。 */
function buildSendPayload(text: string): Record<string, any> {
  const payload: Record<string, any> = {
    content: text,
    providerId: providerId.value,
    model: model.value,
  };
  // 旧请求里 conversationId 为 undefined 时不会出现在 JSON 中，这里保持一致。
  if (conversationId.value !== undefined) payload.conversationId = conversationId.value;
  return payload;
}

function currentSendPayload(): null | Record<string, any> {
  const text = activeSendText();
  if (!text || sending.value) return null;
  return buildSendPayload(text);
}

function clearRegenerateIntent() {
  regenIndex.value = null;
  regenText.value = '';
}

function makeApiError(message: string, code?: number) {
  const err = new Error(message) as Error & { code?: number };
  if (code !== undefined) err.code = code;
  return err;
}

function errorNeedsPreview(error: any): boolean {
  const code = error?.code;
  if (code === 4020 || code === 4004 || code === 4009) return true;
  return /预览|确认本次将发送|提示词已发生变化/.test(
    promptApiErrorMessage(error, ''),
  );
}

function failureText(error: any) {
  const raw = promptApiErrorMessage(error, 'AI 服务暂时不可用，请稍后重试');
  const needsPreview = errorNeedsPreview(error);
  const retryHint =
    needsPreview || confirmChat.value
      ? ' 请点击消息下方的「重新查看并发送」，重新查看并确认本次将发送的提示词后再试。'
      : '';
  return `调用失败：${raw}${retryHint}`;
}

async function handleConfirmedSend(payload: Record<string, any>, preview: AiChatPreview) {
  await performSend(payload, preview);
}

const {
  dialogOpen: previewDialogOpen,
  preview: previewData,
  loading: previewLoading,
  error: previewError,
  expired: previewExpired,
  secondsLeft: previewSecondsLeft,
  hasPendingPreview,
  openPreview: openPromptPreview,
  retry: retryPromptPreview,
  confirm: confirmPromptPreview,
} = usePromptPreviewGate({
  getPayload: currentSendPayload,
  onConfirm: handleConfirmedSend,
  errorFallback: '生成提示词预览失败，请稍后重试',
});

function onPreviewDialogVisibility(open: boolean) {
  previewDialogOpen.value = open;
  // 取消/关闭弹窗：不发送，并放弃这次“重答”的待确认意图。
  if (!open) clearRegenerateIntent();
}

function viewCurrentPreview() {
  void openPromptPreview();
}

function confirmPreview() {
  void confirmPromptPreview();
}

function retryPreview() {
  void retryPromptPreview();
}

/** 在确认弹窗里直接改写“本次用户提示词”：只改本次输入，随后强制重新预览换取新指纹。 */
async function handlePreviewTextEdit(text: string) {
  if (regenIndex.value !== null) regenText.value = text;
  else input.value = text;
  await openPromptPreview({ force: true });
}

async function performSend(payload: Record<string, any>, preview: AiChatPreview | null) {
  const text = String(payload.content ?? '').trim();
  if (!text || sending.value) return;

  const regenIdx = regenIndex.value;
  clearRegenerateIntent();
  if (regenIdx === null) {
    messages.value.push({ role: 'user', content: text, time: nowTime() });
  } else {
    if (!messages.value[regenIdx]) return;
    messages.value.splice(regenIdx, 1);
  }
  const idx =
    messages.value.push({
      role: 'assistant',
      content: '',
      pending: true,
      confirmed: !!preview,
      time: nowTime(),
    }) - 1;

  input.value = '';
  sending.value = true;
  scrollBottom();

  const started = Date.now();
  try {
    if (preview) {
      // 已确认：必须携带 previewId + previewHash 走流式接口，后端一次性消费冻结快照。
      await sendStream(payload, preview, idx);
    } else if (useStream.value) {
      await sendStream(payload, null, idx);
    } else {
      const res = await aiApi.chat({
        content: text,
        conversationId: payload.conversationId,
        providerId: payload.providerId,
        model: payload.model,
      });
      messages.value[idx]!.content = res.content;
      messages.value[idx]!.tokens = res.usage?.total_tokens;
      conversationId.value = res.conversationId;
    }
    messages.value[idx]!.pending = false;
    messages.value[idx]!.latency = Date.now() - started;
    await loadConversations();
  } catch (e: any) {
    const m = messages.value[idx]!;
    m.pending = false;
    m.error = true;
    m.retryNeedsPreview = errorNeedsPreview(e);
    const failure = failureText(e);
    m.content = m.content ? `${m.content}\n\n${failure}` : failure;
  } finally {
    sending.value = false;
    abortCtrl.value = null;
    scrollBottom();
  }
}

function send() {
  if (sending.value || !input.value.trim()) return;
  if (confirmChat.value) {
    // 先看预览；用户在弹窗里显式点击“确认并发送”后才真正发送。
    void openPromptPreview();
  } else {
    void performSend(buildSendPayload(input.value.trim()), null);
  }
}

async function sendStream(
  payload: Record<string, any>,
  preview: AiChatPreview | null,
  idx: number,
) {
  const ctrl = new AbortController();
  abortCtrl.value = ctrl;
  const requestBody = preview
    ? { ...payload, previewId: preview.previewId, previewHash: preview.previewHash }
    : payload;
  const resp = await fetch(`${apiBase}/ai/chat/stream`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${accessStore.accessToken}`,
    },
    body: JSON.stringify(requestBody),
    signal: ctrl.signal,
  });

  if (!resp.ok) {
    let text = '';
    try {
      text = await resp.text();
    } catch {
      /* ignore */
    }
    let envelope: any = null;
    try {
      envelope = JSON.parse(text);
    } catch {
      /* ignore */
    }
    throw makeApiError(
      String(envelope?.message || envelope?.detail || `服务端返回 ${resp.status}`),
      typeof envelope?.code === 'number' ? envelope.code : undefined,
    );
  }

  const contentType = (resp.headers.get('content-type') || '').toLowerCase();
  if (!contentType.includes('text/event-stream')) {
    if (!resp.body) throw new Error('服务端未返回响应内容');
    // 需要确认却未带确认信息时，/chat/stream 会以 HTTP 200 + JSON 业务包返回 4020。
    const text = await resp.text();
    let envelope: any = null;
    try {
      envelope = JSON.parse(text);
    } catch {
      /* ignore */
    }
    if (envelope && typeof envelope === 'object') {
      throw makeApiError(
        String(envelope.message || envelope.detail || '服务端未返回可用的流式响应'),
        typeof envelope.code === 'number' ? envelope.code : undefined,
      );
    }
    throw new Error(
      text ? `服务端未返回流式响应：${text.slice(0, 200)}` : '服务端未返回流式响应',
    );
  }
  if (!resp.body) throw new Error('服务端未返回响应内容');

  const reader = resp.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  let acc = '';

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split('\n\n');
    buffer = parts.pop() ?? '';
    for (const part of parts) {
      const line = part.split('\n').find((l) => l.startsWith('data:'));
      if (!line) continue;
      const data = line.slice(5).trim();
      if (!data) continue;
      let obj: any;
      try {
        obj = JSON.parse(data);
      } catch {
        continue;
      }
      if (obj.error) {
        throw makeApiError(
          String(obj.error),
          typeof obj.code === 'number' ? obj.code : undefined,
        );
      }
      if (obj.delta) {
        acc += obj.delta;
        messages.value[idx]!.content = acc;
        scrollBottom();
      }
      if (obj.done) {
        conversationId.value = obj.conversationId;
        messages.value[idx]!.tokens = obj.usage?.total_tokens;
      }
    }
  }
}

function stop() {
  abortCtrl.value?.abort();
  sending.value = false;
}

function regenerate(m: Msg, i: number) {
  if (sending.value) return;
  // 找到该条之前的用户消息。
  for (let j = i - 1; j >= 0; j--) {
    if (messages.value[j]!.role === 'user') {
      regenIndex.value = i;
      regenText.value = messages.value[j]!.content;
      if (confirmChat.value || m.retryNeedsPreview) {
        void openPromptPreview();
      } else {
        void performSend(buildSendPayload(regenText.value), null);
      }
      return;
    }
  }
}

async function loadPromptPreferences() {
  const seq = ++prefsSeq;
  try {
    const prefs = await aiPromptApi.getPromptPreferences();
    if (seq !== prefsSeq) return;
    confirmChat.value = prefs?.confirmChat !== false;
  } catch {
    if (seq !== prefsSeq) return;
    // 读取失败时保守处理：仍先预览确认；后端也会兜底校验。
    confirmChat.value = true;
  }
}

async function copy(m: Msg) {
  await navigator.clipboard.writeText(m.content);
  message.success('已复制');
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    send();
  }
}

function useSuggestion(s: string) {
  input.value = s;
}

onMounted(async () => {
  await Promise.all([loadConversations(), loadPromptPreferences()]);
});
</script>

<template>
  <div class="chat-page flex h-full min-w-0 gap-3 p-3">
    <!-- 会话列表 -->
    <div
      class="chat-sidebar flex w-56 shrink-0 flex-col rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
    >
      <div class="border-b p-2 dark:border-gray-700">
        <button
          class="w-full rounded-md bg-primary px-3 py-2 text-sm text-white"
          @click="newConversation"
        >
          + 新建对话
        </button>
      </div>
      <div class="flex-1 overflow-y-auto p-1">
        <div
          v-for="c in conversations"
          :key="c.id"
          class="group mb-1 cursor-pointer rounded-md px-2 py-2 text-sm hover:bg-gray-100 dark:hover:bg-gray-800"
          :class="conversationId === c.id ? 'bg-gray-100 dark:bg-gray-800' : ''"
          @click="openConversation(c.id)"
        >
          <div class="truncate">{{ c.title || '未命名会话' }}</div>
          <div class="mt-0.5 flex items-center justify-between text-xs text-gray-400">
            <span>{{ c.updateTime }}</span>
            <span class="ml-auto flex shrink-0 items-center gap-1">
              <button
                type="button"
                class="chat-action hover:underline text-blue-500"
                @click.stop="renameConversation(c)"
              >
                改名
              </button>
              <button
                type="button"
                class="chat-action hover:underline text-red-500"
                @click.stop="removeConversation(c.id)"
              >
                删除
              </button>
            </span>
          </div>
        </div>
        <div v-if="conversations.length === 0" class="p-3 text-center text-xs text-gray-400">
          还没有会话
        </div>
      </div>
    </div>

    <!-- 对话区 -->
    <div
      class="chat-main flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
    >
      <!-- 头部：服务商 / 模型 -->
      <div
        class="flex flex-wrap items-center gap-2 border-b px-4 py-2 text-sm dark:border-gray-700"
      >
        <span class="font-medium">AI 对话</span>
        <span class="text-xs text-gray-400">
          {{ conversationId ? `会话 #${conversationId}` : '新会话' }}
        </span>

        <el-select
          v-model="modelKey"
          class="ml-2 model-picker"
          size="small"
          filterable
          :placeholder="modelPlaceholder"
          :no-data-text="modelNoDataText"
        >
          <template #prefix>
            <span class="text-xs text-gray-400">模型</span>
          </template>
          <el-option-group
            v-for="g in modelGroups"
            :key="g.id"
            :label="`${g.name} · ${g.models.length} 个`"
          >
            <el-option
              v-for="m in g.models"
              :key="`${g.id}::${m.id}`"
              :label="m.name || m.id"
              :value="`${g.id}::${m.id}`"
            >
              <div class="flex items-center justify-between gap-3">
                <span class="truncate">{{ m.name || m.id }}</span>
                <span class="shrink-0 text-xs text-gray-400">
                  {{ m.context ? formatCtx(m.context) : '' }}
                </span>
              </div>
            </el-option>
          </el-option-group>
        </el-select>

        <el-button
          size="small"
          :loading="modelsLoading"
          circle
          :title="modelsError ? '重试刷新模型列表' : '刷新模型列表'"
          @click="refreshModels"
        >
          ↻
        </el-button>
        <span v-if="modelsError" class="text-xs text-red-500" :title="modelsError">
          模型目录加载失败，点 ↻ 重试
        </span>
        <span
          v-else-if="!modelsLoading && modelCatalog && modelGroups.length === 0"
          class="text-xs text-gray-400"
        >
          暂无可用模型
        </span>

        <label class="ml-auto flex cursor-pointer items-center gap-1 text-xs text-gray-500">
          <input v-model="useStream" type="checkbox" /> 流式
        </label>
      </div>

      <!-- 消息区 -->
      <div ref="listRef" class="flex-1 space-y-4 overflow-y-auto px-4 py-4">
        <div v-if="messages.length === 0" class="mt-10 text-center">
          <p class="text-base text-gray-500">开始和 AI 对话吧</p>
          <p class="mt-1 text-xs text-gray-400">Enter 发送，Shift + Enter 换行</p>
          <div class="mt-6 flex flex-wrap justify-center gap-2">
            <button
              v-for="s in suggestions"
              :key="s"
              class="rounded-full border px-3 py-1 text-xs text-gray-500 hover:border-primary hover:text-primary dark:border-gray-600"
              @click="useSuggestion(s)"
            >
              {{ s }}
            </button>
          </div>
        </div>

        <div
          v-for="(m, i) in messages"
          :key="i"
          class="group flex gap-3"
          :class="m.role === 'user' ? 'flex-row-reverse' : ''"
        >
          <div
            class="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs text-white"
            :class="m.role === 'user' ? 'bg-primary' : 'bg-gradient-to-br from-purple-500 to-blue-500'"
          >
            {{ m.role === 'user' ? '我' : 'AI' }}
          </div>

          <div class="max-w-[78%]">
            <div
              class="rounded-xl px-3 py-2 text-sm"
              :class="
                m.role === 'user'
                  ? 'bg-primary text-white'
                  : m.error
                    ? 'bg-red-50 text-red-600 dark:bg-red-950'
                    : 'bg-gray-100 dark:bg-gray-800'
              "
            >
              <span v-if="m.pending && !m.content" class="text-gray-400">
                {{ m.confirmed ? '已确认，正在发送' : '正在思考'
                }}<span class="animate-pulse">…</span>
                <span v-if="!m.confirmed" class="ml-1 text-xs">
                  （火山 GLM 会先思考再作答，稍等）
                </span>
              </span>
              <template v-else-if="m.role === 'user'">
                <span class="whitespace-pre-wrap">{{ m.content }}</span>
              </template>
              <div v-else class="md-body" v-html="htmlOf(m)"></div>
              <span v-if="m.pending && m.content" class="animate-pulse">▍</span>
            </div>

            <div
              class="mt-1 flex flex-wrap items-center gap-2 text-xs text-gray-400"
              :class="m.role === 'user' ? 'justify-end' : ''"
            >
              <span>{{ m.time }}</span>
              <span v-if="m.tokens">· {{ m.tokens }} tokens</span>
              <span v-if="m.latency">· {{ m.latency }} ms</span>
              <span v-if="!m.pending" class="flex shrink-0 gap-2">
                <button
                  type="button"
                  class="chat-action hover:text-primary"
                  @click="copy(m)"
                >
                  复制
                </button>
                <button
                  v-if="m.role === 'assistant' && !m.error"
                  type="button"
                  class="chat-action hover:text-primary"
                  @click="regenerate(m, i)"
                >
                  重答
                </button>
                <button
                  v-if="m.role === 'assistant' && m.error"
                  type="button"
                  class="chat-action font-medium text-red-500 hover:underline"
                  @click="regenerate(m, i)"
                >
                  {{
                    confirmChat || m.retryNeedsPreview
                      ? '重新查看并发送'
                      : '重新发送'
                  }}
                </button>
              </span>
            </div>
          </div>
        </div>
      </div>

      <!-- 输入区 -->
      <div class="border-t p-3 dark:border-gray-700">
        <div class="rounded-xl border p-2 focus-within:border-primary dark:border-gray-600">
          <div
            v-if="hasPendingPreview && !sending"
            class="mb-1.5 flex flex-wrap items-center gap-1 text-xs text-amber-600 dark:text-amber-400"
            role="status"
          >
            <span aria-hidden="true">●</span>
            <span>提示词预览已生成，尚未发送。</span>
            <button type="button" class="underline" @click="viewCurrentPreview">
              查看并确认
            </button>
            <span class="text-gray-400">（确认后才会发送）</span>
          </div>
          <textarea
            v-model="input"
            rows="2"
            class="w-full resize-none bg-transparent text-sm outline-none"
            placeholder="输入内容，Enter 发送，Shift + Enter 换行"
            @keydown="onKeydown"
          ></textarea>
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span
              class="text-xs text-gray-400"
              :title="
                confirmChat
                  ? '发送前会先展示本次将发送的提示词，确认后才发送'
                  : '发送前确认已关闭，可直接发送；仍可点击「查看本次将发送」'
              "
            >
              {{ modelSummary }} · 发送前确认：{{ confirmChat ? '开启' : '关闭' }}
            </span>
            <div class="flex gap-2">
              <button
                v-if="sending"
                class="rounded-md border border-red-400 px-3 py-1 text-xs text-red-500"
                @click="stop"
              >
                停止
              </button>
              <button
                type="button"
                class="rounded-md border px-3 py-1.5 text-sm text-gray-600 hover:border-primary hover:text-primary disabled:opacity-40 dark:border-gray-600 dark:text-gray-300"
                :disabled="!canSend"
                @click="viewCurrentPreview"
              >
                查看本次将发送
              </button>
              <button
                type="button"
                class="rounded-md bg-primary px-4 py-1.5 text-sm text-white disabled:opacity-40"
                :disabled="!canSend"
                @click="send()"
              >
                发送
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <PromptPreviewDialog
      :model-value="previewDialogOpen"
      :preview="previewData"
      :loading="previewLoading"
      :error="previewError"
      :expired="previewExpired"
      :seconds-left="previewSecondsLeft"
      edit-label="本次用户提示词"
      :edit-value="activeSendText()"
      @repreview="handlePreviewTextEdit"
      @update:model-value="onPreviewDialogVisibility"
      @confirm="confirmPreview"
      @retry="retryPreview"
    />
  </div>
</template>

<style scoped>
.chat-action {
  border-radius: 4px;
  padding: 1px 2px;
  line-height: 1.4;
}
.chat-action:focus-visible {
  outline: 2px solid var(--el-color-primary);
  outline-offset: 2px;
}

.model-picker {
  width: 260px;
  max-width: 100%;
}
.md-body :deep(h2) {
  font-size: 16px;
  font-weight: 600;
  margin: 10px 0 6px;
}
.md-body :deep(h3) {
  font-size: 15px;
  font-weight: 600;
  margin: 8px 0 4px;
}
.md-body :deep(h4) {
  font-size: 14px;
  font-weight: 600;
  margin: 6px 0 4px;
}
.md-body :deep(p) {
  margin: 4px 0;
  line-height: 1.75;
}
.md-body :deep(ul) {
  margin: 4px 0 4px 18px;
  list-style: disc;
}
.md-body :deep(li) {
  margin: 2px 0;
  line-height: 1.7;
}
.md-body :deep(.code-block) {
  background: #0f172a;
  color: #e2e8f0;
  border-radius: 8px;
  padding: 10px 12px;
  margin: 8px 0;
  overflow-x: auto;
  font-size: 12px;
  line-height: 1.6;
}
.md-body :deep(.inline-code) {
  background: rgb(148 163 184 / 25%);
  border-radius: 4px;
  padding: 1px 4px;
  font-size: 12px;
}

@media (max-width: 760px) {
  .chat-page {
    flex-direction: column;
  }

  .chat-sidebar {
    width: 100%;
    max-height: 28vh;
  }
}
</style>
