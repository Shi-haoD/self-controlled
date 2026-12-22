import type { AiExpertSkillBinding, AiSkillSummary } from '#/api/ai/platform';

import { useAccessStore } from '@vben/stores';

import { useAuthStore } from '#/store';

import { requestClient } from '#/api/request';

const workspaceApiBase =
  (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

/**
 * 上传 multipart 请求不能走 requestClient（它会把 FormData 转成 JSON），
 * 裸 fetch 需自行带 Authorization；token 只在内存中拼接，不输出日志。
 */
function workspaceUploadToken(): string {
  try {
    const token = (useAccessStore() as any)?.accessToken;
    if (token) return token;
  } catch {
    // ignore
  }
  try {
    return localStorage.getItem('accessToken') || '';
  } catch {
    return '';
  }
}

export type AiCapabilityState = 'limited' | 'ready' | 'unavailable';
export interface AiExpertRuntime {
  engine: string;
  version: string;
  ready: boolean;
}
export interface AiExpertAvailability {
  state: AiCapabilityState;
  reasons: string[];
}
export interface AiExpertCapability {
  label: string;
  state: AiCapabilityState;
  reason: string;
  skillCode: string;
}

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

/** 可用模型目录中的单个模型（后端已过滤停用/未配置的服务商）。 */
export interface AiAvailableModel {
  id: string;
  name: string;
  context: null | number;
  tags: string[];
}

export interface AiAvailableProvider {
  id: number;
  name: string;
  protocol: 'anthropic' | 'openai';
  model: string;
  isDefault: boolean;
  models: AiAvailableModel[];
}

export interface AiAvailableCatalog {
  catalogVersion: string;
  providers: AiAvailableProvider[];
  defaultProviderId: null | number;
  defaultModel: string;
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
  approvalId?: null | number;
  questionId?: null | number;
}

/** 专家联网检索实时状态（旧后端可能不返回）。 */
export interface AiExpertWebResearch {
  state: AiCapabilityState;
  reason: string;
  enabled: boolean;
  fetchReady: boolean;
  searchReady: boolean;
  availableToUser: boolean;
}

/** AI 专家（小办为内置示例）。后端不返回 instructions。 */
export interface AiExpert {
  id: number;
  code: string;
  name: string;
  emoji?: string;
  tagline?: string;
  description?: string;
  welcome?: string;
  quickPrompts?: string[];
  defaultSkillId?: null | number;
  defaultSkillCode?: null | string;
  /** 专家配套技能（含默认技能）；旧后端可能不返回。 */
  skills?: AiSkillSummary[];
  /** R4：真正决定专家默认对话范围的独立技能绑定。 */
  skillBinding?: AiExpertSkillBinding;
  /** 以下为阶段 A 的服务端实际状态，旧后端可能不返回。 */
  runtime?: AiExpertRuntime;
  availability?: AiExpertAvailability;
  capabilities?: AiExpertCapability[];
  /** 联网检索对当前账号的真实可用状态；旧后端不返回。 */
  webResearch?: AiExpertWebResearch;
  /** 专家强调色（manifest 可选字段，可为 hex 等 CSS 颜色）。 */
  color?: null | string;
  /** 专家图标名（manifest 可选字段）。 */
  iconName?: null | string;
  /** 专家内容版本（后端为字符串，如 1.0.0）。 */
  version?: string;
  source?: string;
  sourceVersion?: string;
  sourceHash?: string;
  sourceHashes?: string[];
  builtin?: boolean;
  enabled?: boolean | number;
  sortOrder?: number;
  createTime?: string;
  updateTime?: string;
}

/** run_start.expert / context.expert 的轻量摘要。 */
export interface AiExpertSummary {
  id?: number;
  code?: string;
  name?: string;
  emoji?: string;
  version?: string;
}

export interface AiRuntimeSkillSnapshot {
  id?: number;
  code?: string;
  title?: string;
  name?: string;
  version?: string;
  allowedTools?: string[];
}

/** 会话消息 / run 详情附带的执行上下文。容忍老数据或别名缺失。 */
export interface AiRuntimeContext {
  expert?: AiExpertSummary | null;
  skill?: AiRuntimeSkillSnapshot | null;
  allowedTools?: string[];
  /** R4：该次运行冻结的技能/技能包清单。 */
  skillBinding?: AiExpertSkillBinding & {
    bindingVersion?: null | number;
    createTime?: string;
    runId?: number;
  };
}

export interface AiArtifact {
  id: number;
  userId?: number;
  conversationId?: null | number;
  runId?: null | number;
  title?: string;
  filename: string;
  format?: string;
  mimeType?: string;
  sizeBytes?: number;
  sha256?: string;
  createTime?: string;
}

export interface AiArtifactListResult {
  items: AiArtifact[];
  total: number;
}

/** 当前账号的长期记忆：AI 在用户批准后保存的偏好或事实，仅本人可见。 */
export interface AiMemory {
  id: number;
  title: string;
  content: string;
  tags: string[];
  source: string;
  runId: number | null;
  createTime: string;
  updateTime: string;
}

export interface AiMemoryListResult {
  items: AiMemory[];
  total: number;
}

export interface AiMemoryListParams {
  query?: string;
  limit?: number;
  offset?: number;
}

/** 当前用户私有 AI 工作区里的文件（相对路径，如 notes/a.md）。 */
export interface AiWorkspaceFile {
  path: string;
  name: string;
  bytes: number;
  updatedAt: string;
}

export interface AiWorkspaceFileList {
  items: AiWorkspaceFile[];
  total: number;
  usageBytes: number;
  quotaBytes: number;
  limit: number;
  truncated: boolean;
}

/** 上传成功后返回的 data。 */
export interface AiWorkspaceFileUploadResult extends AiWorkspaceFile {
  sha256: string;
  replaced: boolean;
  message: string;
}

export const aiApi = {
  // 服务商 / Key
  listProviders: () => requestClient.get<AiProvider[]>('/ai/providers'),
  /** 服务端过滤后的可选服务商/模型目录（所有模型选择入口的唯一来源）。 */
  availableProviders: () =>
    requestClient.get<AiAvailableCatalog>('/ai/providers/available'),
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
        runId?: null | number;
        context?: AiRuntimeContext | null;
      }>;
    }>(`/ai/conversations/${id}`),
  renameConversation: (id: number, title: string) =>
    requestClient.put(`/ai/conversations/${id}`, { title }),
  deleteConversation: (id: number) =>
    requestClient.delete(`/ai/conversations/${id}`),

  // 专家 / 文档
  listExperts: () =>
    requestClient.get<{ items: AiExpert[]; total: number }>('/ai/experts'),
  listArtifacts: (
    params: { limit?: number; offset?: number; scope?: 'all' | 'mine' } = {},
  ) => requestClient.get<AiArtifactListResult>('/ai/artifacts', { params }),
  /** 下载接口需要 Authorization，必须经 requestClient 以 blob 取回。 */
  downloadArtifact: (id: number) =>
    requestClient.get<Blob>(`/ai/artifacts/${id}/download`, {
      responseReturn: 'body',
      responseType: 'blob',
    }),

  // 长期记忆（仅当前账号；后端挂载在 /api/v1/ai 下）
  listMemories: (params: AiMemoryListParams = {}) =>
    requestClient.get<AiMemoryListResult>('/v1/ai/memories', { params }),
  deleteMemory: (id: number) =>
    requestClient.delete(`/v1/ai/memories/${id}`),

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

  // 私有工作区文件（上传 / 选择）
  listWorkspaceFiles: (params: { limit?: number } = {}) =>
    requestClient.get<AiWorkspaceFileList>('/v1/ai/workspace/files', {
      params,
    }),
  /**
   * 上传单个文件到私有工作区（multipart）。
   * requestClient 会把 FormData 转成 JSON，这里改用带 Authorization 的裸 fetch；
   * 401 登出并提示，HTTP 200 + code!=0 的业务错误展示后端 message。
   */
  uploadWorkspaceFile: async (
    file: File,
    directory?: string,
  ): Promise<AiWorkspaceFileUploadResult> => {
    const form = new FormData();
    form.append('file', file);
    if (directory) form.append('directory', directory);

    let resp: Response;
    try {
      resp = await fetch(`${workspaceApiBase}/v1/ai/workspace/files`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${workspaceUploadToken()}` },
        body: form,
      });
    } catch {
      throw new Error('上传失败，请检查网络连接后重试');
    }

    if (resp.status === 401) {
      try {
        await useAuthStore().logout();
      } catch {
        // ignore
      }
      throw new Error('登录已过期，请重新登录后再上传');
    }

    let payload: any = null;
    try {
      payload = await resp.json();
    } catch {
      // 非 JSON 响应（如 nginx 413 页面）走状态码兜底信息。
    }
    if (resp.status === 413) {
      throw new Error(payload?.message || '文件过大，单个文件最大 10 MiB');
    }
    if (!resp.ok) {
      throw new Error(payload?.message || `上传失败（HTTP ${resp.status}）`);
    }
    if (
      !payload ||
      payload.code !== 0 ||
      !payload.data ||
      typeof payload.data.path !== 'string'
    ) {
      throw new Error(payload?.message || '上传失败，请稍后重试');
    }
    return payload.data as AiWorkspaceFileUploadResult;
  },
};
