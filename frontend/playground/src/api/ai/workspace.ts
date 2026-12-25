/**
 * AI 工作区：产物、版本与续改（/api/v1/ai → requestClient 的 /v1/ai 前缀）。
 * 文件私有存储的列表/上传沿用 api/ai/index.ts 中已有实现。
 */
import type { RequestResponse } from '@vben/request';

import type { AiChatPreview } from './prompt';
import type { AiWorkspaceFile } from './index';

import { requestClient } from '#/api/request';

export interface AiWorkspaceArtifactSummary {
  id: number;
  artifactId?: number | string;
  userId?: number;
  title: string;
  filename: string;
  format: string;
  mimeType: string;
  sizeBytes: number;
  sha256?: string;
  runId?: number | string | null;
  conversationId?: number | string | null;
  createTime: string;
  downloadUrl?: string;
  versionCount: number;
  editable: boolean;
  editMode?: string;
  editReason?: string;
  currentRevisionId?: number | null;
}

export interface AiWorkspaceArtifactDetail extends AiWorkspaceArtifactSummary {
  /** 当前可编辑正文（不可编辑的产品为空串）。 */
  editText: string;
}

export interface AiWorkspaceRevision {
  id: number;
  revisionNo: number;
  source: string;
  summary: string;
  instruction?: string | null;
  creator: string;
  createTime: string;
  chars: number;
  sha256?: string;
  isCurrent: boolean;
  providerName?: string | null;
  model?: string | null;
}

export interface AiWorkspaceEdit {
  id: number;
  instruction: string;
  reply: string;
  revisionId: number;
  createTime: string;
  providerName?: string | null;
  model?: string | null;
}

export interface AiWorkspaceArtifactLinks {
  conversationId?: number | string | null;
  reportTaskId?: string | null;
  docId?: number | null;
  openReportUrl?: string | null;
  openPptUrl?: string | null;
}

export interface AiWorkspaceArtifactDetailResult {
  artifact: AiWorkspaceArtifactDetail;
  versions: AiWorkspaceRevision[];
  edits: AiWorkspaceEdit[];
  links: AiWorkspaceArtifactLinks;
}

export interface AiWorkspaceRevisionSnapshot {
  revision: AiWorkspaceRevision;
  editText: string;
  isCurrent: boolean;
}

export interface AiWorkspaceEditPreview extends AiChatPreview {
  artifactId?: number;
  revisionId?: number;
  revisionNo?: number;
  editMode?: string;
}

export interface AiWorkspaceEditConfirmResult
  extends AiWorkspaceArtifactDetailResult {
  version?: AiWorkspaceRevision | null;
  reply?: string | null;
  editText?: string;
}

export interface AiWorkspaceHub {
  stats: {
    artifactCount: number;
    editableArtifactCount: number;
    revisionCount: number;
    editCount: number;
    artifactBytes: number;
  };
  artifacts: AiWorkspaceArtifactSummary[];
  recentFiles: AiWorkspaceFile[];
  storage: {
    usageBytes: number | null;
    quotaBytes: number | null;
    artifactBytes: number;
    revisionBytes: number;
    fileCount: number | null;
  };
}

export interface AiWorkspaceManualEditPayload {
  content: string;
  expectedRevisionId?: number;
}

function errorFromEnvelopeText(text: string): Error | null {
  try {
    const parsed = JSON.parse(text) as {
      code?: unknown;
      message?: unknown;
      error?: unknown;
    };
    if (
      parsed &&
      typeof parsed === 'object' &&
      typeof parsed.code === 'number' &&
      parsed.code !== 0
    ) {
      const message =
        typeof parsed.message === 'string' && parsed.message.trim()
          ? parsed.message.trim()
          : typeof parsed.error === 'string' && parsed.error.trim()
            ? parsed.error.trim()
            : '';
      return new Error(message || '下载失败');
    }
  } catch {
    // 用户产物本身可能就是 JSON，并非所有 JSON 都是业务错误包。
  }
  return null;
}

export const aiWorkspaceApi = {
  getHub: () => requestClient.get<AiWorkspaceHub>('/v1/ai/workspace/hub'),

  getArtifact: (artifactId: number) =>
    requestClient.get<AiWorkspaceArtifactDetailResult>(
      `/v1/ai/artifacts/${artifactId}`,
    ),

  getRevision: (artifactId: number, revisionId: number) =>
    requestClient.get<AiWorkspaceRevisionSnapshot>(
      `/v1/ai/artifacts/${artifactId}/revisions/${revisionId}`,
    ),

  previewEdit: (
    artifactId: number,
    instruction: string,
    providerId?: number | null,
  ) => {
    const payload: Record<string, unknown> = { instruction };
    if (providerId !== undefined && providerId !== null) {
      payload.providerId = providerId;
    }
    return requestClient.post<AiWorkspaceEditPreview>(
      `/v1/ai/artifacts/${artifactId}/edit/preview`,
      payload,
    );
  },

  confirmEdit: (
    artifactId: number,
    payload: { previewHash: string; previewId: string },
  ) =>
    requestClient.post<AiWorkspaceEditConfirmResult>(
      `/v1/ai/artifacts/${artifactId}/edit/confirm`,
      payload,
      { timeout: 220_000 },
    ),

  manualEdit: (artifactId: number, payload: AiWorkspaceManualEditPayload) =>
    requestClient.post<AiWorkspaceArtifactDetailResult>(
      `/v1/ai/artifacts/${artifactId}/edit/manual`,
      payload,
    ),

  restoreRevision: (
    artifactId: number,
    revisionId: number,
    expectedRevisionId: number,
  ) =>
    requestClient.post<AiWorkspaceArtifactDetailResult>(
      `/v1/ai/artifacts/${artifactId}/revisions/${revisionId}/restore`,
      { expectedRevisionId },
    ),

  /**
   * 服务端下载的是真正文件（JSON 产物也会是 application/json），不能仅凭类型当错误。
   * 只有能被识别为统一错误信封（code 非 0 且带 message）时才抛出业务提示。
   */
  downloadArtifact: async (artifactId: number): Promise<Blob> => {
    try {
      const response = await requestClient.get<RequestResponse<Blob>>(
        `/v1/ai/artifacts/${artifactId}/download`,
        {
          responseReturn: 'raw',
          responseType: 'blob',
          timeout: 120_000,
        },
      );
      const blob = response.data;
      // 成功下载一定有 Content-Disposition；无此头时才把 JSON 当作业务错误信封，
      // 避免把内容恰好含有 code/message 的合法 JSON 产物误判为失败。
      const hasAttachment = Boolean(response.headers['content-disposition']);
      if (!hasAttachment && blob instanceof Blob && blob.type.includes('json')) {
        const envelopeError = errorFromEnvelopeText(await blob.text());
        if (envelopeError) throw envelopeError;
      }
      return blob;
    } catch (error) {
      // requestClient 对失败响应抛的是 response.data；blob 下载需自行读出错误包。
      if (error instanceof Blob) {
        const envelopeError = errorFromEnvelopeText(await error.text());
        if (envelopeError) throw envelopeError;
      }
      throw error;
    }
  },
};
