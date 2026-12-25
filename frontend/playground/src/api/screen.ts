import type { AiChatPreview } from '#/api/ai/prompt';

import { requestClient } from '#/api/request';

export interface ScreenWidget {
  id: string;
  type: 'kpi' | 'bar' | 'line' | 'pie' | 'table' | 'text' | 'progress';
  title: string;
  x: number;
  y: number;
  w: number;
  h: number;
  conn_id?: number | null;
  sql?: string;
  unit?: string;
  color?: string;
  fontSize?: number;
  limit?: number;
  /** 图表：维度列下标 / 指标列下标 */
  dimIndex?: number;
  valIndex?: number;
  /** 表格展示行数 */
  pageSize?: number;
  sqlError?: string;
}

export interface ScreenSpec {
  widgets: ScreenWidget[];
  background?: string;
  theme?: 'dark' | 'light';
  params?: Array<{ key: string; label: string; type: 'text' | 'date' }>;
}

export interface ScreenRow {
  id: number;
  name: string;
  kind: 'screen' | 'report';
  conn_id?: number | null;
  spec: ScreenSpec;
  width: number;
  height: number;
  status: number;
  sort_order: number;
  menu_id?: number | null;
  remark?: string;
  update_time?: string;
  create_time?: string;
  /** 当前版本号；历史数据可能为 0（首次保存时补建基线 v1）。 */
  version?: number;
  owner_id?: number | null;
  canEdit?: boolean;
}

export interface ScreenRevision {
  id: number;
  version: number;
  name: string;
  kind: 'report' | 'screen';
  width: number;
  height: number;
  source: 'ai' | 'manual' | 'rollback' | string;
  summary?: string | null;
  createdBy?: number | null;
  createdByName?: string | null;
  createdAt?: string | null;
  widgetCount: number;
}

export interface ScreenRevisionHistory {
  currentVersion: number;
  total: number;
  items: ScreenRevision[];
}

export interface ScreenAiPreview extends AiChatPreview {
  screenId: number;
  baseVersion: number;
  specHash: string;
  instruction: string;
}

export interface ScreenAiDiffChange {
  field: string;
  /** 已截断的展示值，不可用其回写 */
  before: unknown;
  after: unknown;
}

export interface ScreenAiDiffItem {
  widgetId: string;
  title: string;
  action: 'add' | 'remove' | 'update';
  changes: ScreenAiDiffChange[];
}

export interface ScreenAiMetaDiff {
  field: 'name' | 'remark' | string;
  before: string;
  after: string;
}

export interface ScreenAiWidgetPreview {
  columns: string[];
  rows: any[][];
  rowCount: number;
  elapsedMs: number;
  truncated?: boolean;
  error?: string;
  errorCode?: string;
  skip?: boolean;
}

export interface ScreenAiPreviewData {
  widgets: Record<string, ScreenAiWidgetPreview>;
  renderedAt?: string;
  budgetMs: number;
  maxWidgets: number;
  rowLimit: number;
  truncated?: boolean;
}

export interface ScreenAiDraft {
  draftId: string;
  screenId: number;
  baseVersion: number;
  instruction: string;
  summary: string;
  providerId?: number | null;
  providerName?: string;
  model?: string;
  candidateName: string;
  candidateRemark?: string | null;
  candidateSpec: ScreenSpec & Record<string, any>;
  diff: ScreenAiDiffItem[];
  metaDiff: ScreenAiMetaDiff[];
  validation: { ok: boolean; warnings: string[] };
  previewData?: ScreenAiPreviewData;
  status: string;
  appliedVersion?: number | null;
  expiresAt?: string;
  expiresAtEpoch?: number;
  createdAt?: string;
}

export const screenApi = {
  list: (kind: 'screen' | 'report') =>
    requestClient.get<ScreenRow[]>('/custom/screens', { params: { kind } }),

  detail: (id: number) => requestClient.get<ScreenRow>(`/custom/screens/${id}`),

  create: (data: Partial<ScreenRow>) => requestClient.post<ScreenRow>('/custom/screens', data),

  update: (id: number, data: Partial<ScreenRow>) =>
    requestClient.put<ScreenRow>(`/custom/screens/${id}`, data),

  remove: (id: number) => requestClient.delete(`/custom/screens/${id}`),

  runSql: (data: { conn_id: number | null | undefined; sql: string; limit?: number }) =>
    requestClient.post<any>('/custom/screens/run', data, { timeout: 60_000 }),

  preview: (id: number, params?: Record<string, any>) =>
    requestClient.post<any>(`/custom/screens/${id}/preview`, { params: params || {} }, { timeout: 120_000 }),

  parents: () => requestClient.get<any[]>('/custom/screens/menus/parents'),

  mount: (id: number, data: { pid?: number | null; title?: string; icon?: string; sort_order?: number }) =>
    requestClient.post<any>(`/custom/screens/${id}/mount`, data),

  unmount: (id: number) => requestClient.delete(`/custom/screens/${id}/mount`),

  revisions: (id: number, limit = 30) =>
    requestClient.get<ScreenRevisionHistory>(`/custom/screens/${id}/revisions`, {
      params: { limit },
    }),

  restoreRevision: (id: number, version: number, expectedVersion: number) =>
    requestClient.post<ScreenRow>(`/custom/screens/${id}/revisions/${version}/restore`, {
      expectedVersion,
    }),

  aiPreview: (id: number, data: { instruction: string; model?: string; providerId?: number | null }) =>
    requestClient.post<ScreenAiPreview>(`/custom/screens/${id}/ai/preview`, data),

  aiDraft: (id: number, data: { previewId: string; previewHash: string }) =>
    requestClient.post<ScreenAiDraft>(`/custom/screens/${id}/ai/draft`, data, {
      timeout: 120_000,
    }),

  aiApply: (id: number, data: { draftId: string; expectedVersion: number }) =>
    requestClient.post<ScreenRow>(`/custom/screens/${id}/ai/apply`, data),

  aiDiscard: (id: number, draftId: string) =>
    requestClient.post<{ message?: string }>(`/custom/screens/${id}/ai/draft/${draftId}/discard`),
};
