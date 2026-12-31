import { requestClient } from '#/api/request';

/** R9 server-backed learning center and knowledge/RAG loop. */
export interface AiLearningLabLink { label?: string; tab?: string; url?: string; }
export interface AiLearningLessonSummary {
  id: string;
  courseId: string;
  order: number;
  title: string;
  summary: string;
  durationMinutes: number;
  prerequisites: string[];
  quizCount: number;
  example: string;
  lab: AiLearningLabLink;
  content?: string;
  contentVersion?: number;
  hasRevision?: boolean;
  contentUpdatedAt?: string | null;
  contentOrigin?: string;
  sourceCount?: number;
  sources?: AiLearningSource[];
  changeSummary?: string;
  providerName?: string;
  model?: string;
}
export interface AiLearningCourse {
  id: string;
  title: string;
  version: string;
  updatedAt: string;
  description: string;
  lessonCount: number;
  durationMinutes: number;
  lessons: AiLearningLessonSummary[];
}
export interface AiLearningQuizQuestion { index: number; question: string; options: string[]; answer?: number; explanation?: string; }
export interface AiLearningLessonDetail {
  course: { id: string; title: string; version: string };
  lesson: AiLearningLessonSummary & { content: string };
  quiz: AiLearningQuizQuestion[];
}
export interface AiLearningProgress {
  lessonId: string;
  status: string;
  note: string;
  favorite: boolean;
  quizBest: number | null;
  quizAttempts: number;
  lastViewedAt: string | null;
  completedAt: string | null;
  updatedAt: string | null;
  locked?: boolean;
}
export interface AiLearningState {
  version: string;
  progress: Record<string, AiLearningProgress>;
  completedLessonIds: string[];
  completedCount: number;
  totalLessons: number;
  lastViewedLessonId: string | null;
}
export interface AiLearningQuizResult {
  attemptId: number;
  score: number;
  passed: boolean;
  correct: number;
  total: number;
  results: Array<{ index: number; selected: number; correct: boolean; correctAnswer: number; explanation: string }>;
  progress: AiLearningProgress;
}
export interface AiLearningAttempt {
  id: number; lessonId: string; score: number; total: number; passed: boolean;
  answers: number[]; results: AiLearningQuizResult['results']; createdAt: string | null;
}

export interface AiLearningSource { title: string; url: string; publisher?: string; accessedAt?: string; }
export interface AiLearningRevision {
  id: number; targetType: 'doc' | 'lesson'; targetId: string; version: number;
  title: string; summary: string; category: string; tags: string; contentLength: number;
  changeSummary: string; generatedBy: string; providerName: string; model: string;
  previewId: string; createdBy: number | null; createdAt: string | null;
  sources: AiLearningSource[]; content?: string; docId?: number; lessonId?: string;
  updatedAt?: string | null;
}
export interface AiLearningStudioStatus {
  aiReady: boolean; providerName: string; model: string;
  web: { available: boolean; enabled: boolean; reason: string };
  permissions: { canCreate: boolean; canUpdate: boolean; canManageBoard: boolean };
  categories: string[];
}
export interface AiLearningPromptMessage { index: number; role: string; label: string; chars: number; content: string; }
export interface AiLearningRetrieval {
  used: boolean; reason: string; providerCode?: string; checkedAt?: string; query?: string;
  results?: Array<{ title: string; url: string; snippet: string }>;
}
export interface AiLearningPreview {
  previewId: string; previewHash: string; mode: string; ttlSeconds: number;
  expiresAtEpoch: number; messages: AiLearningPromptMessage[]; messageCount: number; totalChars: number;
  providerId?: number; providerName: string; model: string; resolvedModel?: string;
  targetType: 'doc' | 'lesson'; targetId?: string; creating: boolean;
  instruction: string; title: string; warnings: string[]; sources: AiLearningSource[];
  sourceOrigin: string; retrieval: AiLearningRetrieval; tools: unknown[]; allowedToolNames: string[];
}
export interface AiLearningPreviewPayload {
  targetType: 'doc' | 'lesson'; targetId?: string; instruction: string; useWeb?: boolean;
  providerId?: number; draft?: Record<string, any>;
}
export interface AiLearningModelBoardRow { rank: number; model: string; vendor: string; score: number; note?: string; }
export interface AiLearningModelBoardSource { title: string; url: string; }
export interface AiLearningModelBoard {
  id: string; name: string; shortName: string; metric: string; unit: string; scoreLabel: string;
  sourceName: string; sourceUrl: string; snapshotDate: string; version: string;
  description: string; caveat: string; sources: AiLearningModelBoardSource[]; rows: AiLearningModelBoardRow[];
}
export interface AiLearningModelBoardCheck {
  id: number; checkedAt: string | null; providerCode: string; query: string; ok: boolean;
  resultCount: number; note: string; results: Array<{ title: string; url: string; snippet: string }>;
}
export interface AiLearningBoardState {
  version: string; asOf: string; title: string; intro: string; updateNote: string;
  boards: AiLearningModelBoard[]; methodNotes: string[];
  lastCheck: AiLearningModelBoardCheck | null; permissions: { canRefresh: boolean };
  webAvailable: boolean; webReason: string;
}

export const aiLearningApi = {
  getCourses: () => requestClient.get<{ version: string; courses: AiLearningCourse[] }>('/v1/ai-learning/courses'),
  getLesson: (lessonId: string, includeAnswers = false) =>
    requestClient.get<AiLearningLessonDetail>(
      '/v1/ai-learning/courses/' + encodeURIComponent(lessonId),
      { params: includeAnswers ? { includeAnswers: true } : {} },
    ),
  getState: () => requestClient.get<AiLearningState>('/v1/ai-learning/state'),
  updateProgress: (lessonId: string, data: { viewed?: boolean; note?: string; favorite?: boolean; complete?: boolean }) =>
    requestClient.post<AiLearningProgress>('/v1/ai-learning/lessons/' + encodeURIComponent(lessonId) + '/progress', data),
  submitQuiz: (lessonId: string, answers: number[]) =>
    requestClient.post<AiLearningQuizResult>('/v1/ai-learning/lessons/' + encodeURIComponent(lessonId) + '/quiz', { answers }),
  listAttempts: (lessonId?: string, limit = 20) =>
    requestClient.get<{ items: AiLearningAttempt[] }>('/v1/ai-learning/attempts', { params: lessonId ? { lessonId, limit } : { limit } }),

  getStudioStatus: () => requestClient.get<AiLearningStudioStatus>('/v1/ai-learning/studio/status'),
  seedCuratedDocs: () => requestClient.post<Record<string, number>>('/v1/ai-learning/studio/seed-curated', {}),
  getDocsMeta: (docId?: number) =>
    requestClient.get<{ items: AiLearningRevision[] }>('/v1/ai-learning/studio/docs-meta', { params: docId === undefined ? {} : { docId } }),
  getRevisions: (kind: 'doc' | 'lesson', targetId: string | number) =>
    requestClient.get<{ targetType: string; targetId: string; items: AiLearningRevision[] }>(
      '/v1/ai-learning/studio/revisions/' + kind + '/' + encodeURIComponent(String(targetId))),
  rollbackRevision: (kind: 'doc' | 'lesson', targetId: string | number, version: number) =>
    requestClient.post<AiLearningRevision>(
      '/v1/ai-learning/studio/revisions/' + kind + '/' + encodeURIComponent(String(targetId)) + '/rollback', { version }),
  previewLearning: (data: AiLearningPreviewPayload) =>
    requestClient.post<AiLearningPreview>('/v1/ai-learning/studio/preview', data, { timeout: 90_000 }),
  confirmLearning: (previewId: string, previewHash: string) =>
    requestClient.post<AiLearningRevision & { latencyMs?: number; warnings?: string[]; retrieval?: AiLearningRetrieval; sourceOrigin?: string }>(
      '/v1/ai-learning/studio/confirm', { previewId, previewHash }, { timeout: 240_000 }),
  getModelBoard: () => requestClient.get<AiLearningBoardState>('/v1/ai-learning/studio/model-board'),
  refreshModelBoard: (query: string) =>
    requestClient.post<{ check: AiLearningModelBoardCheck; board: AiLearningBoardState }>(
      '/v1/ai-learning/studio/model-board/refresh', { query }, { timeout: 90_000 }),
};

export interface AiKnowledgeChunk {
  id: number; sourceId: number; docId: number; chunkIndex: number;
  page: number | null; lineStart: number | null; lineEnd: number | null; heading: string;
  charCount: number; tokenEstimate: number; preview: string; text?: string;
}
export interface AiKnowledgeDocLite {
  id: number; title: string; source: string; tags: string[]; visibility: string; roleId: number | null;
  ownerId: number; enabled: boolean; contentLength?: number; createTime?: string | null; updateTime?: string | null;
}
export interface AiKnowledgeSource {
  id: number; docId: number; ownerId: number; kind: string; format: string; title: string;
  fileName: string; sourceUrl: string; mime: string; fetchedAt: string | null;
  parseStatus: string; parseError: string; notice: string; contentHash: string;
  charCount: number; chunkCount: number; version: number; truncated: boolean; enabled: boolean;
  createdAt: string | null; updatedAt: string | null; chunks?: AiKnowledgeChunk[];
}
export interface AiKnowledgeSourcePreview {
  doc: AiKnowledgeDocLite;
  source: AiKnowledgeSource;
  preview: boolean;
  message: string;
}
export interface AiKnowledgeSourceDetail { doc: AiKnowledgeDocLite; source: AiKnowledgeSource; }
export interface AiKnowledgeRetrievalHit {
  docId: number; title: string; source: string; tags: string[]; preview: string; snippet: string;
  chunkId?: number; chunkIndex?: number; page?: number | null; lineStart?: number | null;
  lineEnd?: number | null; sourceId?: number; sourceUrl?: string; sourceVersion?: number;
}
export interface AiKnowledgeRetrievalResult {
  items: AiKnowledgeRetrievalHit[]; citations: Array<Record<string, unknown>>; query: string;
  count: number; notice: string; usage: { usedToday: number; limit: number }; mode: string;
}
export interface AiKnowledgeRetrievalLog {
  id: number; docId: number | null; sourceId: number | null; query: string;
  hitCount: number; durationMs: number; createdAt: string | null;
}
export interface AiKnowledgeSourceCreatePayload {
  kind: 'text' | 'upload' | 'url';
  title?: string;
  content?: string;
  format?: string;
  fileName?: string;
  contentBase64?: string;
  url?: string;
  source?: string;
  tags?: string[];
  visibility?: string;
  roleId?: number | null;
}

export const aiKnowledgeApi = {
  previewSource: (data: AiKnowledgeSourceCreatePayload) =>
    requestClient.post<AiKnowledgeSourcePreview>('/v1/ai-knowledge/sources/preview', data, { timeout: 120_000 }),
  getSource: (sourceId: number) =>
    requestClient.get<AiKnowledgeSourceDetail>('/v1/ai-knowledge/sources/' + sourceId),
  listDocSources: (docId: number) =>
    requestClient.get<{ doc: AiKnowledgeDocLite; items: AiKnowledgeSource[] }>('/v1/ai-knowledge/docs/' + docId + '/sources'),
  enableSource: (sourceId: number) =>
    requestClient.post<AiKnowledgeSourceDetail>('/v1/ai-knowledge/sources/' + sourceId + '/enable', {}),
  disableSource: (sourceId: number) =>
    requestClient.post<AiKnowledgeSourceDetail>('/v1/ai-knowledge/sources/' + sourceId + '/disable', {}),
  rebuildSource: (sourceId: number) =>
    requestClient.post<AiKnowledgeSource>('/v1/ai-knowledge/sources/' + sourceId + '/rebuild', {}),
  getChunk: (chunkId: number) =>
    requestClient.get<{ doc: AiKnowledgeDocLite; source: AiKnowledgeSource; chunk: AiKnowledgeChunk & { text: string } }>('/v1/ai-knowledge/chunks/' + chunkId),
  retrievalTest: (data: { query: string; limit?: number; docId?: number; sourceId?: number }) =>
    requestClient.post<AiKnowledgeRetrievalResult>('/v1/ai-knowledge/retrieval-test', data),
  listRetrievalLogs: (limit = 20) =>
    requestClient.get<{ items: AiKnowledgeRetrievalLog[]; usedToday: number; limit: number }>('/v1/ai-knowledge/retrieval-logs', { params: { limit } }),
};
