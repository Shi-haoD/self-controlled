import type { AiChatPreview } from '#/api/ai/prompt';

import { requestClient } from '#/api/request';

/** R11 annual-plan AI draft API. Old destructive /plan/ai routes are retired. */
export type PlanAiKind = 'advice' | 'generate';

export interface PlanAiChange {
  field: string;
  from: unknown;
  to: unknown;
}

export interface PlanAiDraftItem {
  key: string;
  action: 'new' | 'update' | 'keep' | string;
  existingId?: null | number;
  beforeTitle?: null | string;
  title: string;
  category?: null | string;
  month?: null | number;
  node_estimate?: null | string;
  goal?: null | string;
  difficulty?: null | string;
  reason?: null | string;
  source?: string;
  changes?: PlanAiChange[];
}

export interface PlanAiDraft {
  id: number;
  kind: PlanAiKind | string;
  year: number;
  sourceYear?: null | number;
  providerId?: null | number;
  providerName?: null | string;
  model?: null | string;
  status: string;
  items: PlanAiDraftItem[];
  counts: { new: number; update: number; keep: number };
  beforeCount: number;
  warnings: string[];
  digest: Record<string, unknown>;
  promptChars: number;
  usage: Record<string, unknown>;
  createdAt?: null | string;
  appliedAt?: null | string;
  undoneAt?: null | string;
  beforeSnapshot?: Record<string, unknown>[];
  applied?: { created: number; updated: number };
  restored?: number;
  removed?: number;
}

export interface PlanAiPreview extends AiChatPreview {
  kind: PlanAiKind | string;
  plan?: {
    kind: string;
    year: number;
    sourceYear: number;
    planCount: number;
    workRecords: number;
  };
}

export interface PlanAiPreviewPayload {
  kind: PlanAiKind;
  year: number;
  sourceYear?: number;
  multiDim?: boolean;
  providerId?: null | number;
  model?: string;
}

export interface PlanAiConfirmPayload {
  previewId: string;
  previewHash: string;
  mode: string;
}

export const planAiApi = {
  preview: (payload: PlanAiPreviewPayload) =>
    requestClient.post<PlanAiPreview>('/plan/ai/preview', payload),
  confirm: (payload: PlanAiConfirmPayload) =>
    requestClient.post<PlanAiDraft>('/plan/ai/confirm', payload, { timeout: 210_000 }),
  listDrafts: (limit = 20) =>
    requestClient.get<{ items: PlanAiDraft[] }>('/plan/ai/drafts', { params: { limit } }),
  getDraft: (id: number) => requestClient.get<PlanAiDraft>('/plan/ai/drafts/' + id),
  apply: (id: number, itemKeys: string[]) =>
    requestClient.post<PlanAiDraft>('/plan/ai/drafts/' + id + '/apply', { itemKeys }),
  undo: (id: number) => requestClient.post<PlanAiDraft>('/plan/ai/drafts/' + id + '/undo', {}),
};
