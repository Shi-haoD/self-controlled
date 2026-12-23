import { requestClient } from '#/api/request';

/** R8 AI Lab API：全部落在 Self 自己的 /api/v1/ai-lab，管理员专属。 */
export interface AiLabGateway {
  online: boolean;
  state: string;
  reason?: string;
  checkedAt?: null | string;
  lastOnlineAt?: null | string;
  latencyMs?: number;
  fresh?: boolean;
  staleSnapshot?: boolean;
  schema?: Record<string, any>;
  snapshot?: Record<string, any>;
}

export interface AiLabParameter {
  key: string;
  label: string;
  type: 'float' | 'int' | 'strlist' | string;
  default?: any;
  min?: number;
  max?: number;
  step?: number;
  maxItems?: number;
  what: string;
  direction: string;
  guide: string;
  risk: string;
  supported: boolean;
  schemaSource: string;
}

export interface AiLabTrainer {
  available: boolean;
  configured?: boolean;
  state?: string;
  reason: string;
  methods?: string[];
  parameterDefaults?: Record<string, any>;
  parameterRanges?: Record<string, any>;
  kind?: string;
  isTest?: boolean;
}

export interface AiLabRun {
  id: number;
  mode: string;
  groupKey?: null | string;
  label?: string;
  presetId?: null | number;
  model: string;
  systemPrompt?: string;
  userPrompt?: string;
  params?: Record<string, any>;
  request?: Record<string, any>;
  status: string;
  finishReason?: string;
  answer?: string;
  reasoning?: string;
  usage?: Record<string, any>;
  latencyMs?: number;
  ttftMs?: null | number;
  tokensPerSec?: null | number;
  error?: string;
  errorType?: string;
  cancelRequested?: boolean;
  createdAt?: string;
  startedAt?: null | string;
  finishedAt?: null | string;
}

export interface AiLabPreset {
  id: number;
  name: string;
  description?: string;
  model?: string;
  systemPrompt?: string;
  userPrompt?: string;
  promptTemplate?: string;
  params?: Record<string, any>;
  createdAt?: string;
  updatedAt?: string;
}

export interface AiLabComparison {
  id: number;
  groupKey: string;
  name?: string;
  model?: string;
  prompt?: string;
  systemPrompt?: string;
  status: string;
  winnerRunId?: null | number;
  createdAt?: string;
  updatedAt?: string;
}

export interface AiLabDataset {
  id: number;
  name: string;
  description?: string;
  format: string;
  latestVersion: number;
  createdAt?: string;
  updatedAt?: string;
}

export interface AiLabDatasetVersion {
  id: number;
  dataset_id: number;
  version: number;
  status: string;
  itemCount: number;
  totalChars: number;
  tokenEstimate?: number;
  warnings?: string[];
  stats?: Record<string, any>;
  contentHash?: string;
  createdAt?: string;
  items?: any[];
  itemsShown?: number;
}

export interface AiLabDatasetDetail {
  dataset: AiLabDataset;
  versions: AiLabDatasetVersion[];
  latest?: null | AiLabDatasetVersion;
}

export interface AiLabDatasetListItem {
  dataset: AiLabDataset;
  latest?: null | AiLabDatasetVersion;
}

export interface AiLabRecipe {
  id: number;
  name: string;
  baseModel?: string;
  method: string;
  datasetId: number;
  datasetVersion: number;
  params?: Record<string, any>;
  status: string;
  notes?: string;
  createdAt?: string;
  updatedAt?: string;
}

export interface AiLabTrainingJob {
  id: number;
  recipeId: number;
  datasetId: number;
  datasetVersion: number;
  status: string;
  attempts: number;
  blockedReason?: string;
  error?: string;
  logs?: any[];
  metrics?: Record<string, any>;
  progress?: Record<string, any>;
  checkpointPath?: string;
  checkpointSha256?: string;
  cancelRequested?: boolean;
  createdAt?: string;
  startedAt?: null | string;
  finishedAt?: null | string;
  updatedAt?: null | string;
}

export interface AiLabAdapter {
  id: number;
  name: string;
  trainingJobId?: number;
  baseModel?: string;
  status: string;
  isActive?: boolean;
  checkpointPath?: string;
  checkpointSha256?: string;
  metrics?: Record<string, any>;
  createdAt?: string;
  publishedAt?: null | string;
  rolledBackAt?: null | string;
}

export interface AiLabOverview {
  gateway: AiLabGateway;
  trainer: AiLabTrainer;
  counts: {
    presets: number;
    runs: number;
    datasets: number;
    recipes: number;
    trainingJobs: number;
    adapters: number;
    [key: string]: number;
  };
  parameters: AiLabParameter[];
  recentRuns: AiLabRun[];
}

export interface AiLabMeta {
  gateway: AiLabGateway;
  parameters: AiLabParameter[];
  defaults: Record<string, any>;
  trainer: AiLabTrainer;
  limits: {
    maxCompareSets: number;
    maxPromptChars: number;
    maxDatasetChars: number;
  };
  methods: string[];
  modelIds: string[];
}

export interface AiLabRequestPreview {
  model: string;
  systemPrompt: string;
  userPrompt: string;
  params: Record<string, any>;
  overrides: Record<string, any>;
  requestBody: Record<string, any>;
  messages: Array<{ role: string; content: string }>;
  estimates: {
    promptChars: number;
    promptTokens: number;
    contextWindow: number;
    reservedOutputTokens: number;
    willTruncate: boolean;
    bytesEstimate: number;
    method: string;
  };
  warnings: string[];
}

export interface AiLabTrainingOverview {
  recipes: AiLabRecipe[];
  jobs: AiLabTrainingJob[];
  adapters: AiLabAdapter[];
  trainer: AiLabTrainer;
}

export interface AiLabComparisonItem {
  comparison: AiLabComparison;
  runs: AiLabRun[];
}

export const aiLabApi = {
  getOverview: () => requestClient.get<AiLabOverview>('/v1/ai-lab/overview'),
  getMeta: () => requestClient.get<AiLabMeta>('/v1/ai-lab/meta'),
  preview: (payload: Record<string, any>) => requestClient.post<AiLabRequestPreview>('/v1/ai-lab/preview', payload),
  listPresets: () => requestClient.get<{ items: AiLabPreset[] }>('/v1/ai-lab/presets'),
  createPreset: (payload: Record<string, any>) => requestClient.post<AiLabPreset>('/v1/ai-lab/presets', payload),
  updatePreset: (id: number, payload: Record<string, any>) => requestClient.put<AiLabPreset>('/v1/ai-lab/presets/' + id, payload),
  deletePreset: (id: number) => requestClient.delete('/v1/ai-lab/presets/' + id),
  listRuns: (limit = 100) => requestClient.get<{ items: AiLabRun[]; total: number }>('/v1/ai-lab/runs?limit=' + limit),
  createRun: (payload: Record<string, any>) => requestClient.post<AiLabRun>('/v1/ai-lab/runs', payload),
  getRun: (id: number) => requestClient.get<AiLabRun>('/v1/ai-lab/runs/' + id),
  cancelRun: (id: number) => requestClient.post<{ cancelled: boolean; run: AiLabRun }>('/v1/ai-lab/runs/' + id + '/cancel', {}),
  listComparisons: (limit = 30) => requestClient.get<{ items: AiLabComparisonItem[] }>('/v1/ai-lab/comparisons?limit=' + limit),
  createComparison: (payload: Record<string, any>) => requestClient.post<{ comparison: AiLabComparison; runs: AiLabRun[] }>('/v1/ai-lab/comparisons', payload),
  getComparison: (groupKey: string) => requestClient.get<AiLabComparisonItem>('/v1/ai-lab/comparisons/' + encodeURIComponent(groupKey)),
  cancelComparison: (groupKey: string) => requestClient.post<{ cancelled: boolean; comparison: AiLabComparison }>('/v1/ai-lab/comparisons/' + encodeURIComponent(groupKey) + '/cancel', {}),
  pickWinner: (groupKey: string, runId: number, name?: string) => requestClient.post<AiLabPreset>('/v1/ai-lab/comparisons/' + encodeURIComponent(groupKey) + '/winner', { runId, name }),
  listDatasets: () => requestClient.get<{ items: AiLabDatasetListItem[]; trainer: AiLabTrainer }>('/v1/ai-lab/datasets'),
  getDataset: (id: number) => requestClient.get<AiLabDatasetDetail>('/v1/ai-lab/datasets/' + id),
  createDataset: (payload: Record<string, any>) => requestClient.post<{ dataset: AiLabDataset; version: AiLabDatasetVersion }>('/v1/ai-lab/datasets', payload),
  addDatasetVersion: (id: number, payload: Record<string, any>) => requestClient.post<{ dataset: AiLabDataset; version: AiLabDatasetVersion }>('/v1/ai-lab/datasets/' + id + '/versions', payload),
  deleteDataset: (id: number) => requestClient.delete('/v1/ai-lab/datasets/' + id),
  getTraining: () => requestClient.get<AiLabTrainingOverview>('/v1/ai-lab/training'),
  createRecipe: (payload: Record<string, any>) => requestClient.post<AiLabRecipe>('/v1/ai-lab/training/recipes', payload),
  createTrainingJob: (recipeId: number) => requestClient.post<AiLabTrainingJob>('/v1/ai-lab/training/recipes/' + recipeId + '/jobs', {}),
  getTrainingJob: (jobId: number) => requestClient.get<AiLabTrainingJob>('/v1/ai-lab/training/jobs/' + jobId),
  cancelTrainingJob: (jobId: number) => requestClient.post<{ cancelled: boolean; job: AiLabTrainingJob }>('/v1/ai-lab/training/jobs/' + jobId + '/cancel', {}),
  retryTrainingJob: (jobId: number) => requestClient.post<AiLabTrainingJob>('/v1/ai-lab/training/jobs/' + jobId + '/retry', {}),
  publishTrainingAdapter: (jobId: number, name?: string) => requestClient.post<AiLabAdapter>('/v1/ai-lab/training/jobs/' + jobId + '/publish', name ? { name } : {}),
  rollbackTrainingAdapter: (adapterId: number) => requestClient.post<AiLabAdapter>('/v1/ai-lab/training/adapters/' + adapterId + '/rollback', {}),
};
