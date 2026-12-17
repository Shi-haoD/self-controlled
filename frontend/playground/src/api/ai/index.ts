import { requestClient } from '#/api/request';

export interface AiProvider {
  id: number;
  name: string;
  baseUrl: string;
  apiKeyMask: string;
  protocol: string;
  model: string;
  enabled: boolean;
  isDefault: boolean;
  remark?: string;
  createTime?: string;
}

export interface AiPublicProvider {
  id: number;
  name: string;
  baseUrl?: string;
  protocol?: string;
  model: string;
  models?: string[];
  modelsPreset?: string[];
  enabled: number;
  isDefault: number;
  keyMask?: string;
  hasKey?: boolean;
  remark?: string;
}

export interface AiConfig {
  systemPrompt: string;
  model: string;
  temperature: number;
  topP: number;
  topK: number;
  minP: number;
  repeatPenalty: number;
  repeatLastN: number;
  maxTokens: number;
  stream: boolean;
  extra?: Record<string, any>;
}

export interface AiChatResult {
  conversationId: number;
  content: string;
  model: string;
  latencyMs: number;
  usage: Record<string, any>;
  providerName: string;
}

export interface AiConversation {
  id: number;
  title: string;
  model: string;
  messageCount: number;
  updateTime: string;
}

export interface AiMessageStep {
  id: number | string;
  name: string;
  title?: string;
  args?: unknown;
  result?: string;
  ok?: boolean;
  error?: string;
  durationMs?: number;
}

export const aiApi = {
  // 服务商 / Key
  listProviders: () => requestClient.get<AiProvider[]>('/ai/providers'),
  /** 普通登录用户可用的服务商/模型列表（不含密钥） */
  publicProviders: () =>
    requestClient.get<AiPublicProvider[]>('/apikey/providers'),
  /** 后端真正会用的默认模型（is_default 优先） */
  defaultModel: () =>
    requestClient.get<{ providerId: null | number; providerName: string; model: string }>(
      '/apikey/providers/default',
    ),
  createProvider: (data: Record<string, any>) =>
    requestClient.post<AiProvider>('/ai/providers', data),
  updateProvider: (id: number, data: Record<string, any>) =>
    requestClient.put<AiProvider>(`/ai/providers/${id}`, data),
  deleteProvider: (id: number) =>
    requestClient.delete(`/ai/providers/${id}`),
  setDefaultProvider: (id: number) =>
    requestClient.post(`/ai/providers/${id}/default`),
  testProvider: (id: number, data?: Record<string, any>) =>
    requestClient.post<{
      ok: boolean;
      latencyMs: number;
      reply: string;
      model: string;
      usage: Record<string, any>;
    }>(`/ai/providers/${id}/test`, data ?? {}),

  providerModels: (id: number, refresh = false) =>
    requestClient.get<{
      models: Array<{ id: string; name?: string; context?: number | null; tags?: string[] }>;
      default: string;
      protocol: string;
      count: number;
    }>(`/ai/providers/${id}/models`, { params: refresh ? { refresh: true } : {} }),

  // 配置
  getConfig: () => requestClient.get<AiConfig>('/ai/config'),
  saveConfig: (data: Record<string, any>) =>
    requestClient.put<AiConfig>('/ai/config', data),

  // 对话
  chat: (data: Record<string, any>) =>
    requestClient.post<AiChatResult>('/ai/chat', data, { timeout: 300_000 }),

  // 会话
  listConversations: () => requestClient.get<AiConversation[]>('/ai/conversations'),
  getConversation: (id: number) =>
    requestClient.get<{
      id: number;
      title: string;
      model: string;
      messages: Array<{
        id: number;
        role: string;
        content: string;
        tokens: number;
        createTime: string;
        steps?: AiMessageStep[];
        runStatus?: string;
        runError?: null | string;
      }>;
    }>(`/ai/conversations/${id}`),
  renameConversation: (id: number, title: string) =>
    requestClient.put(`/ai/conversations/${id}`, { title }),
  deleteConversation: (id: number) =>
    requestClient.delete(`/ai/conversations/${id}`),

  // 用量
  usageSummary: (days = 30) =>
    requestClient.get<{
      days: number;
      total: {
        requests: number;
        promptTokens: number;
        completionTokens: number;
        totalTokens: number;
        avgLatencyMs: number;
        errors: number;
      };
      byDay: Array<{ day: string; requests: number; tokens: number }>;
      byModel: Array<{ model: string; requests: number; tokens: number }>;
    }>('/ai/usage/summary', { params: { days } }),
  usageLogs: (params: { page: number; pageSize: number }) =>
    requestClient.get<{
      total: number;
      page: number;
      pageSize: number;
      items: Array<Record<string, any>>;
    }>('/ai/usage/logs', { params }),
};
