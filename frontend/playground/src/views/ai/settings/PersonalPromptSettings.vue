<script lang="ts" setup>
/**
 * 我的提示词设置：发送前确认开关 + 个人补充指令。
 * 属于当前账号的个人偏好，与管理员维护的全局系统提示词、全局模板相互独立。
 */
import { computed, onMounted, ref } from 'vue';
import { message } from 'ant-design-vue';

import {
  aiPromptApi,
  type AiPromptPreferences,
  promptApiErrorMessage,
} from '#/api/ai/prompt';

defineOptions({ name: 'AiPersonalPromptSettings' });

const loading = ref(false);
const loadError = ref('');
const confirmChat = ref(true);
const savedConfirmChat = ref(true);
const extra = ref('');
const savedExtra = ref('');
const maxExtraChars = ref(4000);
const updatedAt = ref<null | string>(null);
const savingConfirm = ref(false);
const savingExtra = ref(false);
const confirmError = ref('');
const extraError = ref('');
const saveNotice = ref('');

let loadSeq = 0;

const busy = computed(() => savingConfirm.value || savingExtra.value);
const extraLength = computed(() => extra.value.length);
const extraOver = computed(() => extra.value.length > maxExtraChars.value);
const extraDirty = computed(() => extra.value !== savedExtra.value);

function applyPreferences(prefs: AiPromptPreferences) {
  confirmChat.value = prefs.confirmChat === true;
  savedConfirmChat.value = confirmChat.value;
  extra.value = prefs.systemPromptExtra || '';
  savedExtra.value = extra.value;
  const max = Number(prefs.maxExtraChars);
  maxExtraChars.value = Number.isFinite(max) && max > 0 ? max : 4000;
  updatedAt.value = prefs.updatedAt || null;
}

async function load() {
  const seq = ++loadSeq;
  loading.value = true;
  loadError.value = '';
  try {
    const prefs = await aiPromptApi.getPromptPreferences();
    if (seq !== loadSeq) return;
    applyPreferences(prefs);
  } catch (e) {
    if (seq !== loadSeq) return;
    loadError.value = promptApiErrorMessage(e, '加载个人提示词设置失败');
  } finally {
    if (seq === loadSeq) loading.value = false;
  }
}

/** 开关切换即保存；失败时恢复原值并给出错误提示。 */
async function onConfirmToggle(event: Event) {
  const input = event.target as HTMLInputElement;
  const next = !!input.checked;
  if (busy.value) {
    input.checked = savedConfirmChat.value;
    return;
  }
  confirmError.value = '';
  confirmChat.value = next;
  savingConfirm.value = true;
  try {
    const saved = await aiPromptApi.updatePromptPreferences({ confirmChat: next });
    const normalized =
      typeof saved?.confirmChat === 'boolean' ? saved.confirmChat : next;
    savedConfirmChat.value = normalized;
    confirmChat.value = normalized;
    if (saved && typeof saved.maxExtraChars === 'number' && saved.maxExtraChars > 0) {
      maxExtraChars.value = saved.maxExtraChars;
    }
    if (saved?.updatedAt) updatedAt.value = saved.updatedAt;
    message.success(
      normalized
        ? '已开启：每次发送前先查看并确认提示词'
        : '已关闭：发送将直接调用模型',
    );
  } catch (e) {
    confirmChat.value = savedConfirmChat.value;
    input.checked = savedConfirmChat.value;
    confirmError.value = promptApiErrorMessage(e, '保存“每次发送前确认提示词”失败，请重试');
  } finally {
    savingConfirm.value = false;
  }
}

async function saveExtra() {
  if (busy.value || extraOver.value || !extraDirty.value) return;
  extraError.value = '';
  saveNotice.value = '';
  savingExtra.value = true;
  try {
    const saved = await aiPromptApi.updatePromptPreferences({
      systemPromptExtra: extra.value,
    });
    const normalized =
      typeof saved?.systemPromptExtra === 'string'
        ? saved.systemPromptExtra
        : extra.value;
    extra.value = normalized;
    savedExtra.value = normalized;
    if (saved && typeof saved.confirmChat === 'boolean') {
      confirmChat.value = saved.confirmChat;
      savedConfirmChat.value = saved.confirmChat;
    }
    if (saved?.updatedAt) updatedAt.value = saved.updatedAt;
    saveNotice.value = '已保存，将在下一次预览与发送中作为个人补充生效（仅当前用户）。';
    message.success('个人补充指令已保存');
  } catch (e) {
    extraError.value = promptApiErrorMessage(e, '保存个人补充指令失败');
  } finally {
    savingExtra.value = false;
  }
}

function discardExtra() {
  if (busy.value) return;
  extra.value = savedExtra.value;
  extraError.value = '';
  saveNotice.value = '';
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section
    class="personal-prompt-settings mb-5 rounded-lg border border-slate-200 bg-slate-50/60 p-4 dark:border-gray-700 dark:bg-gray-800/40"
    aria-labelledby="personal-prompt-settings-title"
  >
    <div class="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h3 id="personal-prompt-settings-title" class="text-base font-medium">我的提示词设置</h3>
        <p class="mt-1 text-xs leading-5 text-gray-500">
          仅对当前账号生效，与管理员配置的全局系统提示词、全局模板相互独立。
        </p>
      </div>
      <button
        v-if="!loading && !loadError"
        type="button"
        class="rounded-md border px-3 py-1 text-xs disabled:opacity-50 dark:border-gray-600"
        :disabled="loading || busy"
        @click="load"
      >
        刷新
      </button>
    </div>

    <div v-if="loading" class="mt-3 text-sm text-gray-500" role="status" aria-live="polite">
      正在加载我的提示词设置…
    </div>

    <div
      v-else-if="loadError"
      class="mt-3 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-600 dark:border-red-800 dark:bg-red-950 dark:text-red-400"
      role="alert"
    >
      加载失败：{{ loadError }}
      <button type="button" class="ml-2 underline disabled:opacity-50" :disabled="loading" @click="load">
        重试
      </button>
    </div>

    <template v-else>
      <div class="mt-4 rounded-md border bg-white p-3 dark:border-gray-700 dark:bg-gray-900">
        <div class="flex flex-wrap items-start justify-between gap-2">
          <label for="personal-prompt-confirm" class="flex cursor-pointer items-start gap-2 text-sm font-medium">
            <input
              id="personal-prompt-confirm"
              type="checkbox"
              class="mt-0.5 h-4 w-4"
              :checked="confirmChat"
              :disabled="busy || loading"
              aria-describedby="personal-prompt-confirm-help"
              @change="onConfirmToggle"
            />
            <span>每次发送前确认提示词</span>
          </label>
          <span class="text-xs text-gray-500" aria-live="polite">
            {{ savingConfirm ? '保存中…' : confirmChat ? '已开启' : '已关闭' }}
          </span>
        </div>
        <p id="personal-prompt-confirm-help" class="mt-2 text-xs leading-5 text-gray-500">
          开启后，点击发送会先展示“本次将发送”的完整提示词（系统提示、历史、本次输入、数据与工具），只有你点击“确认并发送”才会真正请求模型；每次发送都要单独确认。
        </p>
        <p class="mt-1 text-xs leading-5 text-gray-500">
          关闭后，点击发送会直接调用模型；你仍可随时点击输入框旁的「查看本次将发送」查看本次将发送的提示词，并在预览中确认发送。
        </p>
        <p v-if="confirmError" class="mt-2 text-xs text-red-600 dark:text-red-400" role="alert">
          {{ confirmError }}
        </p>
      </div>

      <div class="mt-3 rounded-md border bg-white p-3 dark:border-gray-700 dark:bg-gray-900">
        <label for="personal-prompt-extra" class="block text-sm font-medium">个人补充指令</label>
        <p class="mt-1 text-xs leading-5 text-gray-500">
          作为“个人补充”合并进你下一次预览与发送的系统提示词，仅当前用户可见、仅当前用户生效。和管理员设置的全局系统提示词是分开的两份内容。
        </p>
        <textarea
          id="personal-prompt-extra"
          v-model="extra"
          rows="5"
          class="mt-2 w-full resize-y rounded-md border bg-transparent p-2 text-sm dark:border-gray-600"
          :disabled="busy || loading"
          aria-describedby="personal-prompt-extra-help"
          placeholder="例如：回答尽量简洁，先给结论再给依据。"
          @input="saveNotice = ''"
        ></textarea>
        <div class="mt-1 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span id="personal-prompt-extra-help" class="text-gray-500">
            留空表示不使用个人补充；保存后下一次预览将显示合并后的最终系统提示词。
          </span>
          <span
            class="shrink-0 tabular-nums"
            :class="extraOver ? 'font-medium text-red-600' : 'text-gray-500'"
            aria-live="polite"
          >
            {{ extraLength }} / {{ maxExtraChars }} 字符
          </span>
        </div>
        <p v-if="extraOver" class="mt-1 text-xs text-red-600" role="alert">
          已超出最大长度 {{ maxExtraChars }} 字符，请删减后再保存。
        </p>
        <div class="mt-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            class="rounded-md bg-primary px-4 py-1.5 text-sm text-white disabled:opacity-50"
            :disabled="busy || extraOver || !extraDirty"
            @click="saveExtra"
          >
            {{ savingExtra ? '保存中…' : '保存个人补充' }}
          </button>
          <button
            type="button"
            class="rounded-md border px-4 py-1.5 text-sm disabled:opacity-50 dark:border-gray-600"
            :disabled="busy || !extraDirty"
            @click="discardExtra"
          >
            还原
          </button>
          <span v-if="extraDirty && !extraOver" class="text-xs text-amber-600">有未保存的修改</span>
          <span v-else-if="saveNotice" class="text-xs text-green-600" role="status">{{ saveNotice }}</span>
        </div>
        <p v-if="extraError" class="mt-2 text-xs text-red-600 dark:text-red-400" role="alert">
          {{ extraError }}
        </p>
      </div>

      <p class="mt-3 text-xs leading-5 text-gray-500">
        全局提示词模板请到
        <router-link class="text-primary underline" to="/ai/agent?tab=prompts">AI 运行中心 → 提示词</router-link>
        查看；仅具备 <code>report.prompt.update</code> 权限的管理员可以修改。
      </p>
      <p v-if="updatedAt" class="mt-1 text-xs text-gray-400">最近更新：{{ updatedAt }}</p>
    </template>
  </section>
</template>
