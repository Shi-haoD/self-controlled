/**
 * 报告阅读页「AI 调整页面」展示偏好接口。
 * 后端路由位于 /api/v1/ai/view-preferences，requestClient 已补齐 API 前缀并剥离响应包 data。
 */
import type { AiChatPreview } from '#/api/ai/prompt';

import { requestClient } from '#/api/request';

export type ReportViewPaperWidth = 'normal' | 'wide';
export type ReportViewDensity = 'comfortable' | 'compact';
export type ReportViewTheme = 'default' | 'warm' | 'print';
export type ReportViewAssistantSource = 'ai' | 'local';

export interface ReportViewPrefs {
  fontSize: number;
  lineHeight: number;
  paperWidth: ReportViewPaperWidth;
  density: ReportViewDensity;
  tocVisible: boolean;
  theme: ReportViewTheme;
}

export type ReportViewPrefsPatch = Partial<ReportViewPrefs>;

export interface ReportViewPreferencesLabels {
  fontSize: string;
  lineHeight: string;
  paperWidth: string;
  density: string;
  tocVisible: string;
  theme: string;
}

export interface ReportViewPreferencesLimits {
  fontSize: [number, number];
  lineHeight: [number, number];
  paperWidth: string[];
  density: string[];
  theme: string[];
}

export interface ReportViewChange {
  key: keyof ReportViewPrefs | string;
  label: string;
  before: string;
  after: string;
  beforeValue?: unknown;
  afterValue?: unknown;
}

export interface ReportViewHistoryItem {
  id: number | string;
  role: 'user' | 'assistant';
  content: string;
  createTime?: string;
  /** 仅 assistant 回复会有。 */
  changes?: ReportViewChange[];
  /** 仅 assistant 回复会有。 */
  source?: ReportViewAssistantSource;
  providerName?: string | null;
  model?: string | null;
}

export interface ReportViewPreferencesState {
  page: 'report_reader';
  label: string;
  prefs: ReportViewPrefs;
  defaults: ReportViewPrefs;
  labels: ReportViewPreferencesLabels;
  updatedAt: string | null;
  history: ReportViewHistoryItem[];
  suggestions: string[];
  limits: ReportViewPreferencesLimits;
}

export interface ReportViewUsage {
  promptTokens?: number;
  completionTokens?: number;
  totalTokens?: number;
}

/** confirm 已消费预览并保存偏好，返回最新 state（history 含本轮 user/assistant）与本轮结果。 */
export interface ReportViewConfirmResult extends ReportViewPreferencesState {
  reply: string;
  changes: ReportViewChange[];
  source: ReportViewAssistantSource;
  providerName?: string | null;
  model?: string | null;
  warning?: string | null;
  latencyMs?: number;
  usage?: ReportViewUsage;
}

/** 仅在前端用于首次加载前的兜底渲染；真实值始终以 GET 返回的 prefs 为准。 */
export const DEFAULT_REPORT_VIEW_PREFS: ReportViewPrefs = {
  fontSize: 15,
  lineHeight: 1.85,
  paperWidth: 'normal',
  density: 'comfortable',
  tocVisible: true,
  theme: 'default',
};

export const REPORT_VIEW_PAGE = 'report_reader' as const;

function clampNumber(value: unknown, fallback: number, min: number, max: number): number {
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return Math.min(max, Math.max(min, num));
}

/** 容错归一化：缺失或超出范围的展示偏好回落到默认值，保证 CSS 数值与白名单 class 始终安全。 */
export function normalizeReportViewPrefs(
  input?: Partial<ReportViewPrefs> | null,
): ReportViewPrefs {
  const width = input?.paperWidth;
  const density = input?.density;
  const theme = input?.theme;
  return {
    fontSize: clampNumber(input?.fontSize, DEFAULT_REPORT_VIEW_PREFS.fontSize, 13, 22),
    lineHeight: clampNumber(
      input?.lineHeight,
      DEFAULT_REPORT_VIEW_PREFS.lineHeight,
      1.5,
      2.4,
    ),
    paperWidth: width === 'wide' ? 'wide' : 'normal',
    density: density === 'compact' ? 'compact' : 'comfortable',
    tocVisible: input?.tocVisible !== false,
    theme: theme === 'warm' || theme === 'print' ? theme : 'default',
  };
}

export const viewPreferenceApi = {
  getState: (page: typeof REPORT_VIEW_PAGE = REPORT_VIEW_PAGE) =>
    requestClient.get<ReportViewPreferencesState>('/ai/view-preferences', {
      params: { page },
    }),
  /** 直接保存部分展示偏好（恢复默认等显式设置使用）。 */
  save: (
    prefs: ReportViewPrefsPatch,
    page: typeof REPORT_VIEW_PAGE = REPORT_VIEW_PAGE,
  ) =>
    requestClient.put<ReportViewPreferencesState>('/ai/view-preferences', {
      page,
      prefs,
    }),
  /** 只生成冻结提示词预览，不调用模型；确认时必须使用返回的 previewId + previewHash。 */
  preview: (
    instruction: string,
    page: typeof REPORT_VIEW_PAGE = REPORT_VIEW_PAGE,
  ) =>
    requestClient.post<AiChatPreview>('/ai/view-preferences/preview', {
      page,
      instruction,
    }),
  /** 原子消费预览并保存展示偏好。 */
  confirm: (
    previewId: string,
    previewHash: string,
    page: typeof REPORT_VIEW_PAGE = REPORT_VIEW_PAGE,
  ) =>
    requestClient.post<ReportViewConfirmResult>('/ai/view-preferences/confirm', {
      page,
      previewId,
      previewHash,
    }),
};
