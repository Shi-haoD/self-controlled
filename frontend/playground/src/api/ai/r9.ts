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
