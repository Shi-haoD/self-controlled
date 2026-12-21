import { ref } from 'vue';

import { defineStore } from 'pinia';

export type ExpertChatOpenResult = 'busy' | 'invalid' | 'opened';

export interface ExpertChatRequest {
  expertId: number;
  /** 可选的快捷提示：由助手填入输入框，不覆盖用户正在写的草稿。 */
  prompt?: string;
  token: number;
}

/**
 * 悬浮 AI 助手的统一打开入口。真正的对话状态仍由单实例 AiAssistant 持有，
 * 这里只负责打开意图、待应用的专家选择和生成中保护，不复制会话数据。
 */
export const useAiAssistantStore = defineStore('ai-assistant', () => {
  const open = ref(false);
  const generating = ref(false);
  const pendingExpertRequest = ref<ExpertChatRequest | null>(null);
  let sequence = 0;

  function openAssistant() {
    open.value = true;
  }

  function startExpertChat(
    expertId: number,
    prompt?: string,
  ): ExpertChatOpenResult {
    if (!Number.isFinite(expertId) || expertId <= 0) return 'invalid';
    // 生成中不排队、不切换专家，避免改变正在进行的回答上下文。
    if (generating.value) return 'busy';
    const nextPrompt = prompt?.trim();
    pendingExpertRequest.value = {
      expertId,
      token: ++sequence,
      ...(nextPrompt ? { prompt: nextPrompt } : {}),
    };
    open.value = true;
    return 'opened';
  }

  function clearExpertRequest(token?: number) {
    if (token === undefined || pendingExpertRequest.value?.token === token) {
      pendingExpertRequest.value = null;
    }
  }

  function setGenerating(value: boolean) {
    generating.value = value;
  }

  return {
    open,
    generating,
    pendingExpertRequest,
    openAssistant,
    startExpertChat,
    clearExpertRequest,
    setGenerating,
  };
});
