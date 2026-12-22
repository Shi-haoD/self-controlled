import { useAccessStore } from '@vben/stores';

import type {
  AiChatPreviewLimits,
  AiChatPreviewMessage,
  AiChatPreviewTool,
} from '#/api/ai/prompt';

import { requestClient } from '#/api/request';
import { useAuthStore } from '#/store';

const apiBase =
  (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

/** 取当前 token：优先 store，兜底 localStorage（刷新后 store 尚未水合的情况） */
function currentToken(): string {
  try {
    const t = (useAccessStore() as any)?.accessToken;
    if (t) return t;
  } catch {
    // ignore
  }
  return localStorage.getItem('accessToken') || '';
}

/** 带认证的二进制下载：401 时提示并走登出，而不是抛一句看不懂的错误 */
async function blobDownload(url: string, filename: string) {
  const full = url.startsWith('/api')
    ? url
    : `${apiBase}${url.replace(/^\/api\/v1/, '')}`;
  const resp = await fetch(full, {
    headers: { Authorization: `Bearer ${currentToken()}` },
  });
  if (resp.status === 401) {
    try {
      await useAuthStore().logout();
    } catch {
      // ignore
    }
    throw new Error('登录已过期，请重新登录后再下载');
  }
  if (!resp.ok) throw new Error(`下载失败 ${resp.status}`);
  const blob = await resp.blob();
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = href;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(href);
}

export interface PptTemplate {
  id: number;
  name: string;
  category?: string;
  cover_url?: string;
  file_url?: string;
  desc?: string;
  is_builtin?: boolean;
  slides_json?: string;
  create_time?: string;
}

/** octop 专家两阶段确认：prepare 只生成可审查的提示词预览，不触网、不创建任务 */
export interface OctopPreviewAttachment {
  type: 'data' | 'template';
  name: string;
  label: string;
  chars?: number;
  note?: string;
}

/** 被运行时策略排除、不会提供给模型的工具。 */
export interface OctopExcludedTool {
  name: string;
  reason: string;
}

/** report/PPT 与聊天预览共用的“本次将发送”manifest。 */
export interface OctopPreviewManifest {
  mode: string;
  engine?: string;
  messages: AiChatPreviewMessage[];
  messageCount?: number;
  totalChars?: number;
  params?: Record<string, unknown>;
  allowedToolNames?: string[];
  tools?: AiChatPreviewTool[];
  toolCount?: number;
  excludedTools?: OctopExcludedTool[];
  limits?: AiChatPreviewLimits;
  warnings?: string[];
  providerId?: number | null;
  providerName?: string;
  requestedModel?: string;
  resolvedModel?: string;
}

export interface OctopPromptPreview {
  previewId: string;
  /** 确认时原样回传；与 previewId 一起组成一次性确认指纹。 */
  previewHash: string;
  kind: 'ppt' | 'report';
  prompt: string;
  promptChars: number;
  dataDigest: string;
  dataDigestChars: number;
  expertId: string;
  model?: string;
  providerId?: number | null;
  providerName?: string;
  requestedModel?: string;
  resolvedModel?: string;
  title: string;
  format: string;
  reportKind?: string;
  period?: string;
  year?: number;
  datasets?: string[];
  template?: { id: number; name: string; fileName: string } | null;
  attachments?: OctopPreviewAttachment[];
  createdAt: number;
  expiresAt: number;
  ttlSeconds: number;
  workHint?: string;
  /** 完整的分层消息、工具、限制与告警；预览确认页以 manifest 为准。 */
  manifest?: OctopPreviewManifest;
  /** 后端同时在顶层回传 manifest 的字段（兼容扁平读取）。 */
  mode?: string;
  engine?: string;
  messages?: AiChatPreviewMessage[];
  messageCount?: number;
  totalChars?: number;
  params?: Record<string, unknown>;
  allowedToolNames?: string[];
  tools?: AiChatPreviewTool[];
  toolCount?: number;
  excludedTools?: OctopExcludedTool[];
  limits?: AiChatPreviewLimits;
  warnings?: string[];
}

/** 一次 S0–S6 报告工作流的持久化阶段记录。 */
export interface OctopWorkflowStage {
  id?: number;
  taskId?: string;
  key: string;
  name?: string;
  status?: string;
  attempt?: number;
  startedAt?: number | null;
  finishedAt?: number | null;
  durationMs?: number;
  providerName?: string;
  model?: string;
  inputSummary?: string;
  inputRef?: any;
  outputText?: string;
  outputJson?: any;
  error?: string | null;
  usage?: Record<string, any>;
  events?: Array<Record<string, any>>;
  createTime?: number | null;
  updateTime?: number | null;
}

/** 报告/PPT 工作流在数据库中的唯一可信轨迹（和任务列表共用 AiReportWorkflow）。 */
export interface OctopWorkflow {
  id?: string;
  taskId?: string;
  userId?: number;
  conversationId?: number | null;
  runId?: number | null;
  previewId?: string;
  status?: string;
  retryable?: boolean;
  title?: string;
  reportKind?: string;
  format?: string;
  stageKey?: string;
  stageTitle?: string;
  attempts?: number;
  error?: string;
  createdAt?: number;
  startedAt?: number;
  finishedAt?: number | null;
  heartbeatAt?: number;
  snapshot?: Record<string, any>;
  state?: Record<string, any>;
  markdown?: string;
  artifactId?: number | null;
  docId?: number | null;
  stages?: OctopWorkflowStage[];
}

export const pptApi = {
  list: () => requestClient.get<PptTemplate[]>('/biz/pptTemplates'),

  structure: (id: number) =>
    requestClient.get<any>(`/ppt/${id}/structure`, { timeout: 60_000 }),

  reanalyze: (id: number) =>
    requestClient.post<any>(`/ppt/${id}/reanalyze`, {}, { timeout: 120_000 }),

  remove: (id: number) => requestClient.delete(`/biz/pptTemplates/${id}`),

  /**
   * 上传模板（multipart）
   * 走 requestClient：会自动带 token、过期自动刷新/跳登录，
   * 用裸 fetch 时 token 过期只会得到 4003「无效的认证凭证」，用户看不懂。
   */
  /**
   * 上传模板（pptx / docx / pdf）。
   * 这里用裸 fetch：requestClient 会把 FormData 转成 JSON，导致后端 422 "body.file Field required"。
   * token 取 currentToken()，401 时登出，避免再出现「无效的认证凭证」的困惑。
   */
  upload: async (form: FormData) => {
    const resp = await fetch(`${apiBase}/ppt/upload`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${currentToken()}` },
      body: form,
    });
    if (resp.status === 401) {
      try {
        await useAuthStore().logout();
      } catch {
        // ignore
      }
      throw new Error('登录已过期，请重新登录后再上传');
    }
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || data.code !== 0) {
      throw new Error(data?.message || `上传失败 ${resp.status}`);
    }
    return data.data;
  },

  /** 下载模板文件 */
  download: async (id: number, filename: string) =>
    blobDownload(`${apiBase}/ppt/${id}/download`, filename),

  /** 数据集列表 */
  datasets: () => requestClient.get<any[]>('/dataset/list'),

  /** 数据集取数预览 */
  datasetPreview: (body: any) =>
    requestClient.post<any>('/dataset/preview', body, { timeout: 60_000 }),

  /** 按模板 + 数据集生成（异步任务） */
  genStart: (body: any) =>
    requestClient.post<{ id: string }>('/report/task/start', {
      mode: 'ppt',
      ...body,
    }),

  /** 查询生成进度 */
  genGet: (id: string) =>
    requestClient.get<any>(`/report/task/${id}`, { timeout: 30_000 }),

  /** 下载生成结果 */
  genDownload: async (url: string, filename: string) =>
    blobDownload(url, filename),

  /** 我的 PPT：删除 */
  removeDoc: (id: number) => requestClient.delete(`/biz/pptDocs/${id}`),

  /** 我的 PPT：列表（生成记录用） */
  docList: (params?: any) =>
    requestClient.get<any>('/biz/pptDocs', { params: { page: 1, pageSize: 100, ...(params || {}) } }),

  /** octop 专家：专家列表 */
  octopExperts: () =>
    requestClient.get<any>('/report/ppt/octop/experts', { timeout: 30_000 }),

  /** octop 专家：第一步——只生成完整提示词预览，不发送、不建任务 */
  octopPrepare: (body: any) =>
    requestClient.post<OctopPromptPreview>('/report/ppt/octop/prepare', body, { timeout: 120_000 }),

  /** octop 专家：第二步——用户确认后按预览内容创建任务 */
  octopConfirm: (body: { previewId: string; previewHash: string }) =>
    requestClient.post<{ taskId: string; id: string }>(
      '/report/ppt/octop/confirm',
      body,
      { timeout: 60_000 },
    ),

  /** octop 专家：启动生成（异步任务） */
  octopStart: (body: any) =>
    requestClient.post<{ id: string }>('/report/ppt/octop/start', body, { timeout: 60_000 }),

  /** octop 专家：查询进度 */
  octopTasks: (limit = 50) =>
    requestClient.get('/report/ppt/octop/tasks', { params: { limit } }),
  octopTask: (id: string) =>
    requestClient.get<any>(`/report/ppt/octop/task/${id}`, { timeout: 30_000 }),
  octopTaskRetry: (id: string) =>
    requestClient.post<any>(`/report/ppt/octop/task/${id}/retry`, {}, { timeout: 30_000 }),

  /** octop 专家：写文字报告（Markdown） */
  octopReport: (body: any) =>
    requestClient.post<{ id: string }>('/report/ppt/octop/report', body, { timeout: 60_000 }),

  /** 我的 PPT（AI 生成）逐页图片 */
  docSlides: (id: number, refresh = 0) =>
    requestClient.get<any>(`/report/ppt/doc/${id}/slides`, {
      params: refresh ? { refresh } : {},
      timeout: 300_000,
    }),

  /** 下载我的 PPT（AI 生成）的 pptx */
  docDownload: async (id: number, filename: string) =>
    blobDownload(`${apiBase}/report/ppt/doc/${id}/file`, filename),
};
