import type { ComputedRef, Ref, ShallowRef } from 'vue';

import type { AiChatPreview } from '#/api/ai/prompt';

import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue';

import { aiPromptApi, promptApiErrorMessage } from '#/api/ai/prompt';

import {
  isPreviewExpired,
  payloadFingerprint,
  previewSecondsLeft,
} from './prompt-preview';

export interface PromptPreviewGateOptions {
  /** 构造当前编辑态对应的完整请求体（与 /ai/chat/stream 的 body 完全一致）。 */
  getPayload: () => Record<string, any> | null;
  /** 用户在预览弹窗里显式点击“确认并发送”后才调用。 */
  onConfirm: (
    payload: Record<string, any>,
    preview: AiChatPreview,
  ) => void | Promise<void>;
  /** 预览失败且后端未给出 message 时的兜底文案。 */
  errorFallback?: string;
}

export interface PromptPreviewGate {
  dialogOpen: Ref<boolean>;
  preview: ShallowRef<AiChatPreview | null>;
  loading: Ref<boolean>;
  error: Ref<string>;
  expired: ComputedRef<boolean>;
  secondsLeft: ComputedRef<number>;
  hasPendingPreview: ComputedRef<boolean>;
  /** 打开预览：同一请求体的未过期预览直接复用，不重复请求；force 时强制重新生成。 */
  openPreview: (options?: { force?: boolean }) => Promise<boolean>;
  retry: () => Promise<boolean>;
  /** 显式确认。本地只消费一次预览；随后把冻结的 payload + preview 交给 onConfirm。 */
  confirm: () => Promise<void>;
  /** 清空待确认预览（例如输入、模型或上下文变更）。 */
  invalidate: () => void;
}

/**
 * 发送前预览的共享状态机（普通对话页与 AiAssistant 共用）。
 *
 * - 预览请求只读，不发消息；
 * - 任何影响请求体的编辑都会让当前预览失效；
 * - 确认只发生一次，确认后立刻清空本地预览，避免重复提交；
 * - 过期/变更/接口错误都给出可操作的错误文案，由页面提示“重新查看”。
 */
export function usePromptPreviewGate(
  options: PromptPreviewGateOptions,
): PromptPreviewGate {
  const dialogOpen = ref(false);
  const preview = shallowRef<AiChatPreview | null>(null);
  const previewPayload = shallowRef<Record<string, any> | null>(null);
  const previewKey = ref('');
  const loading = ref(false);
  const confirming = ref(false);
  const error = ref('');
  const now = ref(Date.now());
  let seq = 0;
  let timer: ReturnType<typeof setInterval> | undefined;

  const currentKey = computed(() => payloadFingerprint(options.getPayload()));
  const hasPendingPreview = computed(
    () => !!preview.value && !!previewPayload.value,
  );
  const expired = computed(
    () => !!preview.value && isPreviewExpired(preview.value, now.value),
  );
  const secondsLeft = computed(
    () => (preview.value ? previewSecondsLeft(preview.value, now.value) : 0),
  );

  function stopTimer() {
    if (timer !== undefined) {
      clearInterval(timer);
      timer = undefined;
    }
  }

  function startTimer() {
    stopTimer();
    now.value = Date.now();
    timer = setInterval(() => {
      now.value = Date.now();
      if (preview.value && isPreviewExpired(preview.value, now.value)) {
        stopTimer();
      }
    }, 1000);
  }

  watch(
    [dialogOpen, preview],
    ([open, p]) => {
      if (open && p) startTimer();
      else if (!open) stopTimer();
    },
    { immediate: true },
  );

  onBeforeUnmount(stopTimer);

  function clearPreview() {
    seq += 1;
    loading.value = false;
    preview.value = null;
    previewPayload.value = null;
    previewKey.value = '';
  }

  /** 请求体指纹变化（输入/模型/上下文等）→ 旧预览立即失效。 */
  function invalidate() {
    if (!preview.value && !loading.value) return;
    const hadDialog = dialogOpen.value;
    clearPreview();
    error.value = hadDialog
      ? '输入、模型或上下文已发生变更，原预览已失效，请重新查看本次将发送的提示词。'
      : '';
  }

  watch(currentKey, () => {
    if (preview.value && previewKey.value !== currentKey.value) {
      invalidate();
    }
  });

  watch(dialogOpen, (open) => {
    if (open) now.value = Date.now();
  });

  async function openPreview(opts: { force?: boolean } = {}): Promise<boolean> {
    const payload = options.getPayload();
    if (!payload) {
      error.value = '当前没有可预览的发送内容，请先输入内容。';
      dialogOpen.value = true;
      return false;
    }
    const key = payloadFingerprint(payload);
    // 同一请求体、未过期的预览已经生成过：直接展示，避免重复生成新快照。
    if (
      !opts.force &&
      preview.value &&
      previewKey.value === key &&
      !isPreviewExpired(preview.value, Date.now())
    ) {
      error.value = '';
      dialogOpen.value = true;
      return true;
    }

    const mine = ++seq;
    dialogOpen.value = true;
    loading.value = true;
    error.value = '';
    preview.value = null;
    previewPayload.value = null;
    previewKey.value = '';
    try {
      const result = await aiPromptApi.previewChat(payload);
      if (mine !== seq) return false;
      loading.value = false;
      if (payloadFingerprint(options.getPayload()) !== key) {
        error.value = '输入、模型或上下文已发生变更，原预览已失效，请重新查看。';
        return false;
      }
      preview.value = result;
      previewPayload.value = payload;
      previewKey.value = key;
      return true;
    } catch (e) {
      if (mine !== seq) return false;
      loading.value = false;
      error.value = promptApiErrorMessage(
        e,
        options.errorFallback ?? '生成提示词预览失败，请稍后重试',
      );
      return false;
    }
  }

  function retry(): Promise<boolean> {
    return openPreview({ force: true });
  }

  async function confirm(): Promise<void> {
    if (confirming.value || loading.value) return;
    const pending = preview.value;
    const payload = previewPayload.value;
    if (!pending || !payload) return;
    if (previewKey.value !== currentKey.value) {
      clearPreview();
      error.value = '输入、模型或上下文已发生变更，原预览已失效，请重新查看。';
      return;
    }
    if (isPreviewExpired(pending, Date.now())) {
      clearPreview();
      error.value = '本次预览已过期，请重新查看本次将发送的提示词。';
      return;
    }

    // 先本地消费这份预览（前端一侧的一次性约束），再执行真正的发送。
    confirming.value = true;
    clearPreview();
    error.value = '';
    dialogOpen.value = false;
    try {
      await options.onConfirm(payload, pending);
    } finally {
      confirming.value = false;
    }
  }

  return {
    dialogOpen,
    preview,
    loading,
    error,
    expired,
    secondsLeft,
    hasPendingPreview,
    openPreview,
    retry,
    confirm,
    invalidate,
  };
}
