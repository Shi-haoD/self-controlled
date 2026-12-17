<script lang="ts" setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { localAiApi, localAiChatStream, localAiDelete, localAiGet, localAiPost } from '#/api/local-ai';
import { fmtTime } from '../utils';

interface ChatMessage {
  role: 'assistant' | 'user';
  text: string;
}

const sessions = ref<any[]>([]);
const curSid = ref('');
const msgs = ref<ChatMessage[]>([]);
const draft = ref('');
const chatting = ref(false);
const listRef = ref<HTMLElement | null>(null);
const models = ref<any[]>([]);
const chatModel = ref('');
const systemPrompt = ref('');
const temperature = ref(0.7);
const maxTokens = ref(512);
const showParams = ref(false);
const ctxMax = ref(32768);
let ctrl: AbortController | null = null;

const suggestions = ['介绍一下本地模型的运行原理', '帮我写一个 FastAPI 接口示例', '总结一下本地 AI 网关的用途'];

const ctxUsed = computed(() => {
  let n = Math.ceil(systemPrompt.value.length / 1.7);
  for (const m of msgs.value) n += Math.ceil((m.text || '').length / 1.7) + 4;
  return n + Math.ceil(draft.value.length / 1.7);
});
const ctxPct = computed(() => Math.min(100, Math.round((ctxUsed.value / (ctxMax.value || 32768)) * 100)));

function scrollBottom() {
  nextTick(() => {
    if (listRef.value) listRef.value.scrollTop = listRef.value.scrollHeight;
  });
}

function titleOf(): string {
  const first = msgs.value.find((m) => m.role === 'user')?.text || '新会话';
  return first.slice(0, 60) || '新会话';
}

function persist() {
  if (!curSid.value) return;
  const idx = sessions.value.findIndex((s) => s.id === curSid.value);
  const title = titleOf();
  if (idx >= 0) {
    sessions.value[idx].title = title;
    sessions.value[idx].at = Date.now();
    sessions.value[idx].count = msgs.value.length;
  }
  localAiPost('/api/sessions', { id: curSid.value, title, msgs: msgs.value.slice(-200) }).catch(() => {});
}

function newSession() {
  const id = 's' + Date.now() + Math.random().toString(36).slice(2, 5);
  curSid.value = id;
  msgs.value = [];
  draft.value = '';
  sessions.value.unshift({ id, title: '新会话', at: Date.now(), count: 0 });
  persist();
}

async function openSession(id: string) {
  if (id === curSid.value && msgs.value.length) return;
  if (curSid.value && msgs.value.length) persist();
  curSid.value = id;
  draft.value = '';
  try {
    const full: any = await localAiGet('/api/sessions/' + encodeURIComponent(id));
    msgs.value = Array.isArray(full?.msgs) ? full.msgs.map((m: any) => ({ role: m.role, text: m.text || m.content || '' })) : [];
  } catch {
    msgs.value = [];
  }
  scrollBottom();
}

async function delSession(id: string) {
  try {
    await ElMessageBox.confirm('删除这个会话及全部消息？', '删除会话', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    });
  } catch {
    return;
  }
  try {
    await localAiDelete('/api/sessions/' + encodeURIComponent(id));
    sessions.value = sessions.value.filter((s) => s.id !== id);
    if (curSid.value === id) {
      if (sessions.value.length) await openSession(sessions.value[0].id);
      else newSession();
    }
    ElMessage.success('已删除');
  } catch (e: any) {
    ElMessage.error(e?.message || '删除失败');
  }
}

async function loadModels() {
  try {
    const d: any = await localAiGet('/ops-api/models');
    const list = Array.isArray(d) ? d : d?.models || [];
    models.value = list;
    const active = list.find((m: any) => m.active);
    if (active) chatModel.value = active.name;
    else if (list[0] && !chatModel.value) chatModel.value = list[0].name;
  } catch {
    models.value = [];
  }
}

async function loadSessions() {
  try {
    const r: any = await localAiGet('/api/sessions');
    sessions.value = r?.sessions || [];
    if (sessions.value.length) await openSession(sessions.value[0].id);
    else newSession();
  } catch {
    newSession();
  }
}

async function refreshCtx() {
  try {
    const s: any = await localAiApi.opsStatus();
    ctxMax.value = Number(s?.engine?.context) || 32768;
  } catch {
    // ignore
  }
}

async function send() {
  const text = draft.value.trim();
  if (!text || chatting.value) return;
  if (!chatModel.value) {
    ElMessage.warning('当前没有可用模型，请先在「模型信息」里确认模型');
    return;
  }
  draft.value = '';
  msgs.value.push({ role: 'user', text });
  const reply = reactive<ChatMessage>({ role: 'assistant', text: '' });
  msgs.value.push(reply);
  const history = msgs.value
    .filter((m) => m !== reply && m.text && !m.text.startsWith('[出错'))
    .map((m) => ({ role: m.role, content: m.text }));
  const messages = systemPrompt.value.trim()
    ? [{ role: 'system', content: systemPrompt.value.trim() }, ...history]
    : history;
  chatting.value = true;
  ctrl = new AbortController();
  scrollBottom();
  try {
    await localAiChatStream({
      model: chatModel.value,
      messages,
      temperature: Number(temperature.value),
      max_tokens: Number(maxTokens.value) || 512,
      signal: ctrl.signal,
      onDelta: (delta) => {
        reply.text += delta;
        scrollBottom();
      },
    });
  } catch (e: any) {
    if (e?.name === 'AbortError') {
      if (!reply.text) reply.text = '（已停止）';
    } else {
      const msg = e?.message || '请求失败';
      reply.text += (reply.text ? '\n' : '') + '[出错：' + msg + ']';
      ElMessage.error(msg);
    }
  } finally {
    chatting.value = false;
    ctrl = null;
    persist();
    scrollBottom();
  }
}

function stop() {
  ctrl?.abort();
}

async function clearChat() {
  if (!msgs.value.length) return;
  try {
    await ElMessageBox.confirm('清空当前会话的全部消息？', '清空会话', {
      type: 'warning',
      confirmButtonText: '清空',
      cancelButtonText: '取消',
    });
  } catch {
    return;
  }
  msgs.value = [];
  persist();
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    send();
  }
}

onMounted(async () => {
  await Promise.all([loadModels(), loadSessions(), refreshCtx()]);
});
onBeforeUnmount(() => {
  ctrl?.abort();
});
</script>

<template>
  <div class="flex h-full min-h-0 gap-3 overflow-hidden p-3">
    <aside
      class="hidden w-56 flex-none flex-col overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900 md:flex"
    >
      <div class="border-b p-3 dark:border-gray-700">
        <el-button type="primary" class="w-full" size="small" @click="newSession">＋ 新会话</el-button>
      </div>
      <div class="min-h-0 flex-1 space-y-1 overflow-y-auto p-2">
        <div
          v-for="s in sessions"
          :key="s.id"
          class="group cursor-pointer rounded px-2 py-1.5 text-xs hover:bg-gray-100 dark:hover:bg-gray-800"
          :class="s.id === curSid ? 'bg-primary/10 text-primary' : ''"
          @click="openSession(s.id)"
        >
          <div class="flex items-center gap-1">
            <span class="min-w-0 flex-1 truncate font-medium" :title="s.title">{{ s.title || '新会话' }}</span>
            <el-button link size="small" type="danger" class="opacity-0 group-hover:opacity-100" @click.stop="delSession(s.id)">
              删
            </el-button>
          </div>
          <div class="mt-0.5 text-[10px] text-gray-400">{{ s.count || 0 }} 条 · {{ fmtTime(s.at).slice(5, 16) }}</div>
        </div>
        <div v-if="!sessions.length" class="p-3 text-center text-xs text-gray-400">暂无会话</div>
      </div>
    </aside>

    <section
      class="flex min-w-0 flex-1 flex-col overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
    >
      <div class="flex flex-wrap items-center gap-2 border-b p-3 dark:border-gray-700">
        <div class="text-sm font-semibold">本地模型对话</div>
        <el-select v-model="chatModel" size="small" placeholder="选择模型" style="width: 190px">
          <el-option v-for="m in models" :key="m.name" :label="m.name + (m.active ? '（当前）' : '')" :value="m.name" />
        </el-select>
        <div class="flex items-center gap-1 text-xs text-gray-400">
          <span>上下文 {{ ctxPct }}%</span>
          <el-progress
            :percentage="ctxPct"
            :show-text="false"
            :stroke-width="5"
            style="width: 80px"
            :status="ctxPct > 85 ? 'exception' : undefined"
          />
          <span>约 {{ ctxUsed }} / {{ ctxMax }}</span>
        </div>
        <div class="ml-auto flex items-center gap-2">
          <el-button size="small" @click="showParams = !showParams">
            {{ showParams ? '收起参数' : '对话参数' }}
          </el-button>
          <el-button size="small" @click="clearChat">清空</el-button>
        </div>
      </div>

      <div
        v-if="showParams"
        class="flex flex-wrap items-center gap-2 border-b bg-gray-50 px-3 py-2 text-xs dark:border-gray-700 dark:bg-gray-800/50"
      >
        <span class="text-gray-500">系统提示词</span>
        <el-input v-model="systemPrompt" size="small" placeholder="可选，例如：你是一个乐于助人的中文助手" style="width: 320px" />
        <span class="text-gray-500">温度</span>
        <el-input-number v-model="temperature" size="small" :min="0" :max="2" :step="0.1" controls-position="right" style="width: 96px" />
        <span class="text-gray-500">最大输出</span>
        <el-input-number v-model="maxTokens" size="small" :min="32" :max="32768" :step="64" controls-position="right" style="width: 112px" />
      </div>

      <div ref="listRef" class="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
        <div v-if="!msgs.length" class="flex h-full flex-col items-center justify-center gap-4 text-center">
          <div class="text-4xl">💬</div>
          <div class="text-sm font-medium">与本地模型开始对话</div>
          <div class="text-xs text-gray-400">请求通过后端代理直连本地网关，流式返回，消息会保存在网关会话中</div>
          <div class="flex flex-wrap justify-center gap-2">
            <el-button v-for="s in suggestions" :key="s" size="small" @click="draft = s">{{ s }}</el-button>
          </div>
        </div>
        <div
          v-for="(m, i) in msgs"
          :key="i"
          class="flex gap-2"
          :class="m.role === 'user' ? 'justify-end' : 'justify-start'"
        >
          <div
            class="max-w-[85%] whitespace-pre-wrap break-words rounded-lg px-3 py-2 text-sm leading-relaxed"
            :class="
              m.role === 'user'
                ? 'bg-primary text-white'
                : 'border bg-gray-50 text-gray-800 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-100'
            "
          >
            {{ m.text || (chatting && i === msgs.length - 1 ? '思考中…' : '') }}
          </div>
        </div>
      </div>

      <div class="border-t p-3 dark:border-gray-700">
        <el-input
          v-model="draft"
          type="textarea"
          :autosize="{ minRows: 2, maxRows: 6 }"
          resize="none"
          placeholder="输入问题，Enter 发送，Shift+Enter 换行"
          @keydown="onKeydown"
        />
        <div class="mt-2 flex items-center gap-2">
          <div class="text-xs text-gray-400">
            模型 {{ chatModel || '—' }} · 消息仅保存在本地网关
          </div>
          <div class="ml-auto flex gap-2">
            <el-button v-if="chatting" type="danger" plain size="small" @click="stop">停止生成</el-button>
            <el-button type="primary" size="small" :loading="chatting" :disabled="!draft.trim()" @click="send">
              发送
            </el-button>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>
