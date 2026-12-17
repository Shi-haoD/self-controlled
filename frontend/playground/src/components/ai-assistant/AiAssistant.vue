<script lang="ts" setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';

import { useAccessStore } from '@vben/stores';

import { ElMessage, ElMessageBox } from 'element-plus';

import { aiApi, type AiConversation, type AiPublicProvider } from '#/api/ai';

interface ChatMsg {
  role: 'assistant' | 'user';
  content: string;
  pending?: boolean;
  error?: boolean;
}

interface ModelGroup {
  provider: string;
  models: Array<{ label: string; value: string }>;
}

const accessStore = useAccessStore();
const apiBase =
  (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

const open = ref(false);
const loaded = ref(false);
const sidebarOpen = ref(true);
const providers = ref<AiPublicProvider[]>([]);
const defaultInfo = ref<{
  providerId: null | number;
  providerName: string;
  model: string;
} | null>(null);
const modelKey = ref('');
const conversations = ref<AiConversation[]>([]);
const conversationId = ref<number | undefined>();
const messages = ref<ChatMsg[]>([]);
const input = ref('');
const sending = ref(false);
const loadingConv = ref(false);
const abortCtrl = ref<AbortController | null>(null);
const msgRef = ref<HTMLElement>();
const inputRef = ref<HTMLTextAreaElement>();

const suggestions = [
  '总结一下本周的工作要点',
  '帮我写一段述职报告开头',
  '根据项目信息生成汇报提纲',
  '我有哪些待办需要优先处理？',
];

const canUse = computed(() => {
  const codes = accessStore.accessCodes || [];
  return codes.includes('ai.chat.view');
});

const modelGroups = computed<ModelGroup[]>(() =>
  providers.value
    .filter((p) => p.enabled !== 0 && (p.enabled as any) !== false)
    .map((p) => {
      const names = Array.from(
        new Set(
          [p.model, ...(p.models || []), ...(p.modelsPreset || [])].filter(
            Boolean,
          ) as string[],
        ),
      );
      return {
        provider: p.name || `服务商 ${p.id}`,
        models: names.map((m) => ({
          label: m,
          value: `${p.id}::${m}`,
        })),
      };
    })
    .filter((g) => g.models.length > 0),
);

const defaultLabel = computed(() => {
  const d = defaultInfo.value;
  if (d?.model) {
    return `默认模型（${d.providerName || '默认服务商'} · ${d.model}）`;
  }
  return '默认模型';
});

function fmtTime(t?: string) {
  if (!t) return '';
  const d = new Date(t);
  if (Number.isNaN(d.getTime())) return t;
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getMonth() + 1}/${d.getDate()} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function scrollBottom() {
  nextTick(() => {
    const el = msgRef.value;
    if (el) el.scrollTop = el.scrollHeight;
  });
}

function resizeInput() {
  const el = inputRef.value;
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = `${Math.min(el.scrollHeight, 132)}px`;
}

async function loadConversations() {
  try {
    conversations.value = (await aiApi.listConversations()) || [];
  } catch {
    conversations.value = [];
  }
}

async function ensureLoaded() {
  if (loaded.value) return;
  loaded.value = true;
  try {
    const [list, def] = await Promise.all([
      aiApi.publicProviders(),
      aiApi.defaultModel().catch(() => null),
    ]);
    providers.value = list || [];
    defaultInfo.value = def || null;
    await loadConversations();
  } catch (e: any) {
    loaded.value = false;
    ElMessage.error(e?.message || '加载 AI 助手失败');
  }
}

function stop() {
  abortCtrl.value?.abort();
}

function newConversation() {
  if (sending.value) return;
  conversationId.value = undefined;
  messages.value = [];
  input.value = '';
  nextTick(() => {
    resizeInput();
    inputRef.value?.focus();
  });
}

async function selectConversation(c: AiConversation) {
  if (sending.value || loadingConv.value) return;
  loadingConv.value = true;
  try {
    const d = await aiApi.getConversation(c.id);
    conversationId.value = c.id;
    messages.value = (d.messages || [])
      .filter((m) => m.role === 'user' || m.role === 'assistant')
      .map((m) => ({
        role: m.role as 'assistant' | 'user',
        content: m.content || '',
      }));
    nextTick(scrollBottom);
  } catch (e: any) {
    ElMessage.error(e?.message || '加载会话失败');
  } finally {
    loadingConv.value = false;
  }
}

async function removeConversation(c: AiConversation) {
  if (sending.value) return;
  try {
    await ElMessageBox.confirm(
      `删除会话「${c.title || '未命名对话'}」？`,
      '删除会话',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
      },
    );
  } catch {
    return;
  }
  try {
    await aiApi.deleteConversation(c.id);
    if (conversationId.value === c.id) newConversation();
    await loadConversations();
    ElMessage.success('已删除');
  } catch (e: any) {
    ElMessage.error(e?.message || '删除失败');
  }
}

function selectedPayload(): Record<string, any> {
  const key = modelKey.value;
  if (!key) return {};
  const idx = key.indexOf('::');
  if (idx < 0) return {};
  const providerId = Number(key.slice(0, idx));
  return {
    ...(Number.isFinite(providerId) ? { providerId } : {}),
    model: key.slice(idx + 2),
  };
}

async function send() {
  const text = input.value.trim();
  if (!text || sending.value) return;

  const history = messages.value
    .filter(
      (m) =>
        (m.role === 'user' || m.role === 'assistant') &&
        m.content &&
        !m.error &&
        !m.pending,
    )
    .slice(-20)
    .map((m) => ({ role: m.role, content: m.content }));

  messages.value.push({ role: 'user', content: text });
  const aIdx = messages.value.length;
  messages.value.push({ role: 'assistant', content: '', pending: true });
  input.value = '';
  nextTick(resizeInput);
  sending.value = true;
  const ctrl = new AbortController();
  abortCtrl.value = ctrl;
  scrollBottom();

  try {
    const payload: Record<string, any> = {
      content: text,
      history,
      ...selectedPayload(),
    };
    if (conversationId.value) payload.conversationId = conversationId.value;

    const resp = await fetch(`${apiBase}/ai/chat/stream`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${accessStore.accessToken || ''}`,
      },
      body: JSON.stringify(payload),
      signal: ctrl.signal,
    });

    if (!resp.ok) {
      let detail = '';
      try {
        const raw = await resp.text();
        try {
          const j = JSON.parse(raw);
          detail =
            typeof j?.message === 'string'
              ? j.message
              : typeof j?.detail === 'string'
                ? j.detail
                : '';
        } catch {
          detail = raw.slice(0, 300);
        }
      } catch {
        /* ignore */
      }
      if (resp.status === 401) detail = '登录已过期，请刷新页面重新登录';
      if (resp.status === 403)
        detail = detail || '没有使用 AI 对话的权限（需要 ai.chat.view）';
      throw new Error(detail || `服务端返回 ${resp.status}`);
    }

    const ct = resp.headers.get('content-type') || '';
    if (!ct.includes('text/event-stream')) {
      let j: any = null;
      try {
        j = await resp.json();
      } catch {
        /* ignore */
      }
      throw new Error(
        (typeof j?.message === 'string' && j.message) || '服务端未返回流式响应',
      );
    }
    if (!resp.body) throw new Error('当前浏览器不支持流式响应');

    const reader = resp.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let acc = '';

    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      buffer = buffer.replace(/\r/g, '');
      const parts = buffer.split('\n\n');
      buffer = parts.pop() ?? '';
      for (const part of parts) {
        for (const rawLine of part.split('\n')) {
          const line = rawLine.trimStart();
          if (!line.startsWith('data:')) continue;
          const raw = line.slice(5).trim();
          if (!raw || raw === '[DONE]') continue;
          let obj: any;
          try {
            obj = JSON.parse(raw);
          } catch {
            continue;
          }
          if (obj.error) throw new Error(String(obj.error));
          if (typeof obj.delta === 'string' && obj.delta) {
            acc += obj.delta;
            const m = messages.value[aIdx];
            if (m) m.content = acc;
            scrollBottom();
          }
          if (obj.done && obj.conversationId) {
            conversationId.value = Number(obj.conversationId);
          }
        }
      }
    }

    const m = messages.value[aIdx];
    if (m) {
      m.pending = false;
      if (!acc) m.content = '（没有返回内容）';
    }
    await loadConversations();
  } catch (e: any) {
    const m = messages.value[aIdx];
    if (e?.name === 'AbortError' || ctrl.signal.aborted) {
      if (m) {
        m.pending = false;
        if (!m.content) m.content = '已停止生成';
      }
    } else if (m) {
      m.pending = false;
      m.error = true;
      const msg = e?.message || String(e);
      m.content = m.content
        ? `${m.content}\n\n（请求出错：${msg}）`
        : `调用失败：${msg}`;
    } else {
      ElMessage.error(e?.message || '发送失败');
    }
  } finally {
    const m = messages.value[aIdx];
    if (m) m.pending = false;
    sending.value = false;
    abortCtrl.value = null;
    scrollBottom();
  }
}

function onSendClick() {
  if (sending.value) stop();
  else send();
}

function onKeydown(e: KeyboardEvent) {
  const composing =
    e.isComposing || (e as any).keyCode === 229 || (e as any).which === 229;
  if (e.key === 'Enter' && !e.shiftKey && !composing) {
    e.preventDefault();
    if (!sending.value) send();
  }
}

function onInput() {
  resizeInput();
}

function useSuggestion(s: string) {
  input.value = s;
  nextTick(() => {
    resizeInput();
    inputRef.value?.focus();
  });
}

function escHtml(s: string) {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

/** 极简安全 Markdown：转义 HTML 后支持标题/列表/粗体/行内代码/代码块 */
function md2html(md: string) {
  const blocks = (md || '').split(/```/);
  let out = '';
  blocks.forEach((block, i) => {
    if (i % 2 === 1) {
      const code = block.replace(/^[a-zA-Z0-9_-]*\n/, '');
      out += `<pre class="code-block"><code>${escHtml(code)}</code></pre>`;
      return;
    }
    const lines = block.split('\n');
    let inList = false;
    for (const raw of lines) {
      const line = raw.trimEnd();
      if (/^###\s+/.test(line)) {
        if (inList) {
          out += '</ul>';
          inList = false;
        }
        out += `<h4>${escHtml(line.replace(/^###\s+/, ''))}</h4>`;
      } else if (/^##\s+/.test(line)) {
        if (inList) {
          out += '</ul>';
          inList = false;
        }
        out += `<h3>${escHtml(line.replace(/^##\s+/, ''))}</h3>`;
      } else if (/^#\s+/.test(line)) {
        if (inList) {
          out += '</ul>';
          inList = false;
        }
        out += `<h2>${escHtml(line.replace(/^#\s+/, ''))}</h2>`;
      } else if (/^[-*]\s+/.test(line)) {
        if (!inList) {
          out += '<ul>';
          inList = true;
        }
        out += `<li>${escHtml(line.replace(/^[-*]\s+/, ''))}</li>`;
      } else if (line === '') {
        if (inList) {
          out += '</ul>';
          inList = false;
        }
      } else {
        if (inList) {
          out += '</ul>';
          inList = false;
        }
        out += `<p>${escHtml(line)}</p>`;
      }
    }
    if (inList) out += '</ul>';
  });
  return out
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>');
}

async function copyText(text: string) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.top = '-1000px';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }
    ElMessage.success('已复制');
  } catch {
    ElMessage.warning('复制失败，请手动选择文本');
  }
}

watch(open, async (v) => {
  if (!v) return;
  await ensureLoaded();
  await nextTick();
  scrollBottom();
  inputRef.value?.focus();
});

function onDialogOpened() {
  scrollBottom();
  inputRef.value?.focus();
}

onBeforeUnmount(() => {
  abortCtrl.value?.abort();
});
</script>

<template>
  <div v-if="canUse" class="sc-ai-assist-root">
    <button
      v-show="!open"
      class="sc-ai-fab"
      type="button"
      title="打开 AI 助手"
      @click="open = true"
    >
      <span class="sc-ai-fab-mark">AI</span>
      <span class="sc-ai-fab-text">AI 助手</span>
    </button>

    <el-dialog
      v-model="open"
      class="sc-ai-assist-dialog"
      modal-class="sc-ai-assist-modal"
      width="900px"
      top="8vh"
      draggable
      append-to-body
      :close-on-click-modal="false"
      @opened="onDialogOpened"
    >
      <template #header>
        <div class="sc-ai-head">
          <span class="sc-ai-head-logo">AI</span>
          <div>
            <div class="sc-ai-head-title">AI 助手</div>
            <div class="sc-ai-head-sub">随时提问，支持多轮对话与流式输出</div>
          </div>
        </div>
      </template>

      <div class="sc-ai-body">
        <aside v-if="sidebarOpen" class="sc-ai-side">
          <div class="sc-ai-side-head">
            <span>历史会话</span>
            <span class="sc-ai-side-count">{{ conversations.length }}</span>
          </div>
          <div class="sc-ai-conv-list">
            <div v-if="!conversations.length" class="sc-ai-side-empty">
              暂无历史会话
            </div>
            <div
              v-for="c in conversations"
              :key="c.id"
              class="sc-ai-conv"
              :class="{ active: c.id === conversationId }"
              @click="selectConversation(c)"
            >
              <div class="sc-ai-conv-title" :title="c.title">
                {{ c.title || '未命名对话' }}
              </div>
              <div class="sc-ai-conv-meta">
                {{ fmtTime(c.updateTime) }} · {{ c.messageCount || 0 }} 条
              </div>
              <button
                class="sc-ai-conv-del"
                type="button"
                title="删除会话"
                :disabled="sending"
                @click.stop="removeConversation(c)"
              >
                ×
              </button>
            </div>
          </div>
          <button
            class="sc-ai-new-btn"
            type="button"
            :disabled="sending"
            @click="newConversation"
          >
            ＋ 新建会话
          </button>
        </aside>

        <section class="sc-ai-main">
          <div class="sc-ai-toolbar">
            <button
              class="sc-ai-tool-btn"
              type="button"
              :title="sidebarOpen ? '收起历史会话' : '展开历史会话'"
              @click="sidebarOpen = !sidebarOpen"
            >
              {{ sidebarOpen ? '⟨' : '☰' }}
            </button>
            <el-select
              v-model="modelKey"
              size="small"
              class="sc-ai-model-select"
              placeholder="默认模型"
            >
              <el-option :label="defaultLabel" value="" />
              <el-option-group
                v-for="g in modelGroups"
                :key="g.provider"
                :label="g.provider"
              >
                <el-option
                  v-for="m in g.models"
                  :key="m.value"
                  :label="m.label"
                  :value="m.value"
                />
              </el-option-group>
            </el-select>
            <span class="sc-ai-toolbar-spacer"></span>
            <button
              class="sc-ai-tool-btn sc-ai-tool-new"
              type="button"
              :disabled="sending"
              @click="newConversation"
            >
              新对话
            </button>
          </div>

          <div ref="msgRef" class="sc-ai-messages">
            <div v-if="!messages.length" class="sc-ai-empty">
              <div class="sc-ai-empty-logo">AI</div>
              <div class="sc-ai-empty-title">有什么可以帮你？</div>
              <div class="sc-ai-empty-desc">
                工作记录、项目信息、述职报告，都可以直接问
              </div>
              <div class="sc-ai-suggests">
                <button
                  v-for="s in suggestions"
                  :key="s"
                  class="sc-ai-suggest"
                  type="button"
                  @click="useSuggestion(s)"
                >
                  {{ s }}
                </button>
              </div>
            </div>

            <div
              v-for="(m, i) in messages"
              :key="i"
              class="sc-ai-row"
              :class="m.role"
            >
              <div v-if="m.role === 'assistant'" class="sc-ai-ava">AI</div>
              <div class="sc-ai-msg-wrap">
                <div
                  class="sc-ai-msg"
                  :class="{ 'is-error': m.error, 'is-user': m.role === 'user' }"
                >
                  <div
                    v-if="m.role === 'user'"
                    class="sc-ai-user-text"
                  >
                    {{ m.content }}
                  </div>
                  <div
                    v-else
                    class="sc-ai-md"
                    v-html="md2html(m.content)"
                  ></div>
                  <div v-if="m.pending" class="sc-ai-typing">
                    <span></span><span></span><span></span>
                  </div>
                </div>
                <div
                  v-if="m.content && !m.pending"
                  class="sc-ai-msg-actions"
                >
                  <button
                    class="sc-ai-copy"
                    type="button"
                    @click="copyText(m.content)"
                  >
                    复制
                  </button>
                </div>
              </div>
              <div v-if="m.role === 'user'" class="sc-ai-ava is-user">
                我
              </div>
            </div>
          </div>

          <div class="sc-ai-composer">
            <textarea
              ref="inputRef"
              v-model="input"
              class="sc-ai-input"
              rows="1"
              placeholder="输入问题，Enter 发送，Shift + Enter 换行"
              @input="onInput"
              @keydown="onKeydown"
            ></textarea>
            <button
              class="sc-ai-send"
              type="button"
              :class="{ 'is-stop': sending }"
              :disabled="!sending && !input.trim()"
              @click="onSendClick"
            >
              {{ sending ? '停止' : '发送' }}
            </button>
          </div>
          <div class="sc-ai-hint">
            <span>Enter 发送 · Shift + Enter 换行</span>
            <span v-if="loadingConv">加载会话中…</span>
          </div>
        </section>
      </div>
    </el-dialog>
  </div>
</template>

<style>
.sc-ai-assist-root {
  position: relative;
  z-index: 0;
}

.sc-ai-fab {
  position: fixed;
  right: 26px;
  bottom: 30px;
  z-index: 2100;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 48px;
  padding: 0 18px 0 10px;
  color: #fff;
  cursor: pointer;
  background: linear-gradient(135deg, #2563eb, #7c3aed);
  border: none;
  border-radius: 999px;
  box-shadow: 0 10px 28px rgb(37 99 235 / 32%);
  transition: transform 0.18s ease, box-shadow 0.18s ease;
}

.sc-ai-fab:hover {
  box-shadow: 0 14px 34px rgb(37 99 235 / 42%);
  transform: translateY(-2px);
}

.sc-ai-fab-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  font-size: 12px;
  font-weight: 700;
  background: rgb(255 255 255 / 20%);
  border-radius: 50%;
}

.sc-ai-fab-text {
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.5px;
}

.sc-ai-assist-modal .el-dialog {
  padding: 0;
  overflow: hidden;
  border-radius: 16px;
}

.sc-ai-assist-modal .el-dialog__header {
  padding: 14px 20px;
  margin: 0;
  border-bottom: 1px solid #edf1f7;
}

.sc-ai-assist-modal .el-dialog__headerbtn {
  top: 16px;
  right: 16px;
}

.sc-ai-assist-modal .el-dialog__body {
  padding: 0;
}

.sc-ai-head {
  display: flex;
  align-items: center;
  gap: 10px;
}

.sc-ai-head-logo {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  font-size: 12px;
  font-weight: 700;
  color: #fff;
  background: linear-gradient(135deg, #2563eb, #7c3aed);
  border-radius: 10px;
}

.sc-ai-head-title {
  font-size: 15px;
  font-weight: 600;
  color: #1d2129;
}

.sc-ai-head-sub {
  margin-top: 2px;
  font-size: 11.5px;
  color: #94a3b8;
}

.sc-ai-body {
  display: flex;
  height: min(68vh, 640px);
  min-height: 460px;
  background: #fff;
}

.sc-ai-side {
  display: flex;
  flex: 0 0 196px;
  flex-direction: column;
  min-width: 0;
  background: #f8fafd;
  border-right: 1px solid #edf1f7;
}

.sc-ai-side-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px 8px;
  font-size: 12px;
  font-weight: 600;
  color: #64748b;
}

.sc-ai-side-count {
  padding: 1px 7px;
  font-size: 11px;
  color: #64748b;
  background: #e9eef7;
  border-radius: 999px;
}

.sc-ai-conv-list {
  flex: 1;
  min-height: 0;
  padding: 0 8px;
  overflow-y: auto;
}

.sc-ai-side-empty {
  padding: 24px 8px;
  font-size: 12px;
  color: #94a3b8;
  text-align: center;
}

.sc-ai-conv {
  position: relative;
  padding: 9px 24px 9px 10px;
  margin-bottom: 4px;
  cursor: pointer;
  border-radius: 9px;
  transition: background 0.14s;
}

.sc-ai-conv:hover {
  background: #eef3fb;
}

.sc-ai-conv.active {
  background: #e7efff;
}

.sc-ai-conv-title {
  overflow: hidden;
  font-size: 12.5px;
  font-weight: 500;
  color: #334155;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sc-ai-conv-meta {
  margin-top: 2px;
  overflow: hidden;
  font-size: 10.5px;
  color: #94a3b8;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sc-ai-conv-del {
  position: absolute;
  top: 50%;
  right: 5px;
  width: 20px;
  height: 20px;
  padding: 0;
  font-size: 15px;
  line-height: 18px;
  color: #94a3b8;
  cursor: pointer;
  background: transparent;
  border: none;
  border-radius: 6px;
  opacity: 0;
  transform: translateY(-50%);
  transition: opacity 0.14s, background 0.14s;
}

.sc-ai-conv:hover .sc-ai-conv-del {
  opacity: 1;
}

.sc-ai-conv-del:hover {
  color: #ef4444;
  background: #fee2e2;
}

.sc-ai-conv-del:disabled {
  cursor: not-allowed;
  opacity: 0.4;
}

.sc-ai-new-btn {
  margin: 8px;
  padding: 9px 10px;
  font-size: 12.5px;
  font-weight: 500;
  color: #2563eb;
  cursor: pointer;
  background: #fff;
  border: 1px dashed #bfd3fb;
  border-radius: 9px;
}

.sc-ai-new-btn:hover {
  background: #eef4ff;
}

.sc-ai-new-btn:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.sc-ai-main {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  background: #fff;
}

.sc-ai-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 14px;
  border-bottom: 1px solid #f1f5f9;
}

.sc-ai-tool-btn {
  padding: 5px 9px;
  font-size: 12.5px;
  color: #475569;
  cursor: pointer;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 7px;
}

.sc-ai-tool-btn:hover {
  color: #2563eb;
  background: #f4f8ff;
  border-color: #bfd3fb;
}

.sc-ai-tool-btn:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.sc-ai-toolbar-spacer {
  flex: 1;
}

.sc-ai-model-select {
  width: 290px;
}

.sc-ai-messages {
  flex: 1;
  min-height: 0;
  padding: 18px 18px 10px;
  overflow-y: auto;
  background: #f8fafc;
}

.sc-ai-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 100%;
  padding: 20px 10px;
  text-align: center;
}

.sc-ai-empty-logo {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  margin-bottom: 12px;
  font-size: 15px;
  font-weight: 700;
  color: #fff;
  background: linear-gradient(135deg, #2563eb, #7c3aed);
  border-radius: 15px;
  box-shadow: 0 8px 20px rgb(37 99 235 / 24%);
}

.sc-ai-empty-title {
  font-size: 17px;
  font-weight: 600;
  color: #1e293b;
}

.sc-ai-empty-desc {
  margin-top: 6px;
  font-size: 12.5px;
  color: #94a3b8;
}

.sc-ai-suggests {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  max-width: 520px;
  margin-top: 18px;
}

.sc-ai-suggest {
  padding: 7px 12px;
  font-size: 12.5px;
  color: #475569;
  cursor: pointer;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 999px;
  transition: all 0.14s;
}

.sc-ai-suggest:hover {
  color: #2563eb;
  background: #eef4ff;
  border-color: #bfd3fb;
}

.sc-ai-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 14px;
}

.sc-ai-row.user {
  justify-content: flex-end;
}

.sc-ai-ava {
  display: inline-flex;
  flex: 0 0 28px;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  margin-top: 2px;
  font-size: 11px;
  font-weight: 700;
  color: #2563eb;
  background: #e8f0ff;
  border-radius: 9px;
}

.sc-ai-ava.is-user {
  color: #7c3aed;
  background: #f1eafe;
}

.sc-ai-msg-wrap {
  min-width: 0;
  max-width: 78%;
}

.sc-ai-row.user .sc-ai-msg-wrap {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
}

.sc-ai-msg {
  padding: 10px 13px;
  font-size: 13.5px;
  line-height: 1.75;
  color: #1e293b;
  overflow-wrap: anywhere;
  background: #fff;
  border: 1px solid #e6edf6;
  border-radius: 4px 12px 12px 12px;
  box-shadow: 0 1px 2px rgb(15 23 42 / 3%);
}

.sc-ai-msg.is-user {
  color: #fff;
  background: linear-gradient(135deg, #2563eb, #3b82f6);
  border: none;
  border-radius: 12px 4px 12px 12px;
}

.sc-ai-msg.is-error {
  border-color: #fecaca;
}

.sc-ai-user-text {
  white-space: pre-wrap;
}

.sc-ai-md > :first-child {
  margin-top: 0;
}

.sc-ai-md > :last-child {
  margin-bottom: 0;
}

.sc-ai-md p {
  margin: 0 0 8px;
}

.sc-ai-md h2,
.sc-ai-md h3,
.sc-ai-md h4 {
  margin: 10px 0 6px;
  font-weight: 600;
  color: #0f172a;
}

.sc-ai-md h2 {
  font-size: 15px;
}

.sc-ai-md h3 {
  font-size: 14px;
}

.sc-ai-md h4 {
  font-size: 13.5px;
}

.sc-ai-md ul {
  padding-left: 18px;
  margin: 0 0 8px;
}

.sc-ai-md li {
  margin: 2px 0;
}

.sc-ai-md .code-block {
  padding: 10px 12px;
  margin: 8px 0;
  overflow-x: auto;
  font-family: Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.65;
  color: #e2e8f0;
  background: #1e293b;
  border-radius: 8px;
}

.sc-ai-md .code-block code {
  font-family: inherit;
}

.sc-ai-md .inline-code {
  padding: 1px 5px;
  font-family: Menlo, Consolas, monospace;
  font-size: 12px;
  color: #c7254e;
  background: #f1f5f9;
  border-radius: 4px;
}

.sc-ai-typing {
  display: flex;
  gap: 4px;
  align-items: center;
  padding: 3px 0 1px;
}

.sc-ai-typing span {
  width: 6px;
  height: 6px;
  background: #94a3b8;
  border-radius: 50%;
  animation: sc-ai-bounce 1.2s infinite ease-in-out;
}

.sc-ai-typing span:nth-child(2) {
  animation-delay: 0.15s;
}

.sc-ai-typing span:nth-child(3) {
  animation-delay: 0.3s;
}

@keyframes sc-ai-bounce {
  0%,
  60%,
  100% {
    opacity: 0.35;
    transform: translateY(0);
  }

  30% {
    opacity: 1;
    transform: translateY(-4px);
  }
}

.sc-ai-msg-actions {
  display: flex;
  gap: 6px;
  margin-top: 4px;
}

.sc-ai-copy {
  padding: 0;
  font-size: 11px;
  color: #94a3b8;
  cursor: pointer;
  background: transparent;
  border: none;
}

.sc-ai-copy:hover {
  color: #2563eb;
}

.sc-ai-composer {
  display: flex;
  gap: 8px;
  align-items: flex-end;
  padding: 10px 14px 6px;
  background: #fff;
  border-top: 1px solid #edf1f7;
}

.sc-ai-input {
  flex: 1;
  min-height: 38px;
  max-height: 132px;
  padding: 9px 11px;
  overflow-y: auto;
  font-family: inherit;
  font-size: 13.5px;
  line-height: 1.5;
  color: #1e293b;
  resize: none;
  outline: none;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  transition: border-color 0.14s, box-shadow 0.14s;
}

.sc-ai-input:focus {
  background: #fff;
  border-color: #93b4fb;
  box-shadow: 0 0 0 3px rgb(59 130 246 / 10%);
}

.sc-ai-send {
  height: 38px;
  padding: 0 18px;
  font-size: 13px;
  font-weight: 600;
  color: #fff;
  cursor: pointer;
  background: linear-gradient(135deg, #2563eb, #3b82f6);
  border: none;
  border-radius: 10px;
  transition: opacity 0.14s;
}

.sc-ai-send.is-stop {
  background: #64748b;
}

.sc-ai-send:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.sc-ai-hint {
  display: flex;
  justify-content: space-between;
  padding: 0 14px 8px;
  font-size: 10.5px;
  color: #94a3b8;
  background: #fff;
}

@media (max-width: 720px) {
  .sc-ai-assist-modal .el-dialog {
    width: calc(100vw - 28px) !important;
    margin-top: 4vh !important;
  }

  .sc-ai-side {
    flex-basis: 150px;
  }

  .sc-ai-model-select {
    width: 190px;
  }
}

@media (prefers-color-scheme: dark) {
  .sc-ai-body,
  .sc-ai-main,
  .sc-ai-toolbar,
  .sc-ai-composer,
  .sc-ai-hint {
    background: #111827;
    border-color: #263244;
  }

  .sc-ai-side {
    background: #0b1220;
    border-color: #263244;
  }

  .sc-ai-messages {
    background: #0f172a;
  }

  .sc-ai-head-title,
  .sc-ai-msg,
  .sc-ai-md h2,
  .sc-ai-md h3,
  .sc-ai-md h4 {
    color: #e2e8f0;
  }

  .sc-ai-msg {
    background: #172133;
    border-color: #253247;
  }

  .sc-ai-input {
    color: #e2e8f0;
    background: #1a2434;
    border-color: #2c3b52;
  }

  .sc-ai-conv-title {
    color: #cbd5e1;
  }

  .sc-ai-conv:hover {
    background: #172133;
  }

  .sc-ai-conv.active {
    background: #1d2b45;
  }

  .sc-ai-tool-btn,
  .sc-ai-suggest {
    color: #cbd5e1;
    background: #172133;
    border-color: #2c3b52;
  }
}
</style>
