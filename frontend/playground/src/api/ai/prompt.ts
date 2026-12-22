/**
 * R2/R3 提示词可见性与发送前确认相关的接口封装。
 * 后端返回统一响应包 { code, data, message }，requestClient 已剥离 data 并在业务码非 0 时抛错。
 */
import { requestClient } from '#/api/request';

/** 提示词注册表条目（字段与 GET /ai/prompts 返回保持一致）。 */
export interface AiPromptItem {
  key: string;
  title: string;
  name?: string;
  description: string;
  desc?: string;
  group: string;
  layer: string;
  layerLabel: string;
  editable: boolean;
  readOnly: boolean;
  readOnlyReason: string;
  content: string;
  defaultContent: string;
  default?: string;
  chars: number;
  defaultChars: number;
  custom: boolean;
  variables: string[];
  maxLength: number;
  version: number;
  updatedBy: string;
  updatedAt: string | null;
  updateTime: string | null;
  contentHash: string;
  defaultHash: string;
  inUse: boolean;
  usageNote: string;
}

export interface AiPromptRevision {
  id: number;
  key: string;
  version: number;
  action: 'reset' | 'rollback' | 'save' | string;
  content: string;
  chars: number;
  contentHash: string;
  prevHash: string;
  actorId: number | null;
  actorName: string;
  createTime: string;
}

export interface AiPromptPreferences {
  confirmChat: boolean;
  confirmChatExplicit: boolean;
  systemPromptExtra: string;
  maxExtraChars: number;
  updatedAt: string | null;
}

export type AiPromptPreferencesPatch = Partial<
  Pick<AiPromptPreferences, 'confirmChat' | 'systemPromptExtra'>
>;

export interface AiChatPreviewMessage {
  index: number;
  role: string;
  label: string;
  chars: number;
  content: string;
}

export interface AiChatPreviewTool {
  name: string;
  title: string;
  kind: string;
  needsApproval: boolean;
}

export interface AiChatPreviewLimits {
  maxModelRounds?: number;
  maxToolCalls?: number;
  timeoutSeconds?: number;
}

export interface AiChatPreviewExcludedTool {
  name: string;
  reason: string;
}

export interface AiChatPreview {
  previewId: string;
  previewHash: string;
  mode: string;
  engine?: string;
  providerId?: number | null;
  providerName?: string;
  model?: string;
  /** 服务端解析后实际将使用的模型（报告/PPT 预览的 model 保留请求值）。 */
  resolvedModel?: string;
  messages: AiChatPreviewMessage[];
  messageCount: number;
  totalChars: number;
  params?: Record<string, unknown>;
  allowedToolNames?: string[];
  tools?: AiChatPreviewTool[];
  toolCount?: number;
  /** 本次因策略 / 运行模式被排除的工具及原因（报告、PPT 等）。 */
  excludedTools?: AiChatPreviewExcludedTool[];
  limits?: AiChatPreviewLimits;
  expert?: Record<string, any> | null;
  skill?: Record<string, any> | null;
  warnings?: string[];
  createdAt?: string;
  expiresAt?: string;
  expiresAtEpoch?: number;
  ttlSeconds?: number;
  confirmRequired?: boolean;
}

export const aiPromptApi = {
  /** 提示词注册表（所有登录用户可读）。 */
  listPrompts: () => requestClient.get<AiPromptItem[]>('/ai/prompts'),
  getPrompt: (key: string) =>
    requestClient.get<AiPromptItem>(`/ai/prompts/${encodeURIComponent(key)}`),
  /** 保存提示词，需要 report.prompt.update 权限。 */
  updatePrompt: (key: string, content: string) =>
    requestClient.put<AiPromptItem>(`/ai/prompts/${encodeURIComponent(key)}`, {
      content,
    }),
  resetPrompt: (key: string) =>
    requestClient.post<AiPromptItem>(
      `/ai/prompts/${encodeURIComponent(key)}/reset`,
    ),
  rollbackPrompt: (key: string, revisionId: number) =>
    requestClient.post<AiPromptItem>(
      `/ai/prompts/${encodeURIComponent(key)}/rollback`,
      { revisionId },
    ),
  listPromptRevisions: (key: string, limit = 50) =>
    requestClient.get<AiPromptRevision[]>(
      `/ai/prompts/${encodeURIComponent(key)}/revisions`,
      { params: { limit } },
    ),
  /** 当前用户的个人提示词偏好（确认开关 + 个人补充指令）。 */
  getPromptPreferences: () =>
    requestClient.get<AiPromptPreferences>('/ai/prompt-preferences/me'),
  updatePromptPreferences: (patch: AiPromptPreferencesPatch) =>
    requestClient.put<AiPromptPreferences>(
      '/ai/prompt-preferences/me',
      patch,
    ),
  /** 冻结一份“本次将发送”的预览快照，不发送请求。body 必须与 /ai/chat/stream 完全一致。 */
  previewChat: (payload: Record<string, unknown>) =>
    requestClient.post<AiChatPreview>('/ai/chat/preview', payload),
};

/** 从请求错误里尽量取出后端业务码（如 4020/4009/4030）。 */
export function promptApiErrorCode(error: any): number | string | undefined {
  const data =
    error?.response?.data ?? error?.data ?? error?.cause?.response?.data;
  const code = data?.code ?? data?.data?.code ?? error?.code;
  return typeof code === 'number' || typeof code === 'string' ? code : undefined;
}

/** 从请求错误里尽量取出后端 message，取不到时回退到 fallback。 */
export function promptApiErrorMessage(error: any, fallback = '操作失败'): string {
  const data =
    error?.response?.data ?? error?.data ?? error?.cause?.response?.data;
  const candidates = [
    data?.message,
    data?.error,
    data?.detail,
    error?.message,
    typeof error === 'string' ? error : '',
  ];
  for (const candidate of candidates) {
    if (typeof candidate === 'string' && candidate.trim()) {
      return candidate.trim();
    }
  }
  return fallback;
}
