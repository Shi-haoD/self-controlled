import { requestClient } from '#/api/request';
import type { AiCapabilityState, AiRuntimeContext } from '#/api/ai';

/** 统一的列表信封（P1/P2 新接口除 /ai/agent/tools 外均使用）。 */
export interface AiListResult<T> {
  items: T[];
  total: number;
}

export interface AiAgentTool {
  name: string;
  title: string;
  description: string;
  write: boolean;
  requiresSuperuser: boolean;
}

/** 技能适配档：ready 原生适配 / guidance 方法指导 / unavailable 需外部运行时（默认停用）。 */
export type AiSkillAdapter = 'guidance' | 'ready' | 'unavailable';

/** 技能来源与适配元数据。旧后端可能不返回，全部按可选处理。 */
export interface AiSkillAdapterMeta {
  /** 已知值为 ready / guidance / unavailable，保留 string 以兼容后续扩展。 */
  adapter?: AiSkillAdapter | null | string;
  /** 后端给出的可用性说明（如「原生适配」「方法指导」），缺失时由前端按 adapter 回退。 */
  availabilityLabel?: null | string;
  /** octop 等导入来源；原生技能可能缺省。 */
  origin?: null | string;
  sourceSlug?: null | string;
  sourceVersion?: null | string;
  sourceLicense?: null | string;
  sourceHash?: null | string;
  /** 能力限制说明；容忍字符串或字符串数组。 */
  limitations?: null | string | string[];
}

/** GET /ai/experts 的 skills 元素：专家配套技能摘要。 */
export interface AiSkillSummary extends AiSkillAdapterMeta {
  id: number;
  code?: string;
  title: string;
  description?: string;
  enabled?: boolean | number;
  version?: number | string;
  isDefault?: boolean;
  builtin?: boolean;
  /** 技能声明的工具范围（只表示范围，不代表当前已获准调用）。 */
  allowedTools?: string[];
  /** 当前用户的有效状态（阶段 A，由服务端计算）；旧后端不返回。 */
  state?: AiCapabilityState;
  stateReason?: string;
}

export interface AiSkill extends AiSkillAdapterMeta {
  id: number;
  code?: string;
  title: string;
  description?: string;
  instructions?: string;
  allowedTools?: string[];
  state?: AiCapabilityState;
  stateReason?: string;
  version?: number;
  enabled?: boolean | number;
  builtin?: boolean;
  ownerId?: null | number;
  editable?: boolean;
  shared?: boolean;
  createTime?: string;
  updateTime?: string;
}

export interface AiSkillVersion {
  id: number;
  skillId?: number;
  version?: number;
  title?: string;
  description?: string;
  instructions?: string;
  allowedTools?: string[];
  createTime?: string;
  createdBy?: null | number;
  updateTime?: string;
}

export interface AiSkillPayload {
  title: string;
  description?: string;
  instructions: string;
  allowedTools: string[];
  code?: string;
  shared?: boolean;
  enabled?: boolean;
}

/** R4：专家绑定解析里的一项技能（可来自直绑或技能包）。 */
export interface AiSkillBindingSkill extends AiSkillAdapterMeta {
  id: number;
  code?: string;
  title?: string;
  description?: string;
  version?: number | string;
  enabled?: boolean;
  builtin?: boolean;
  ownerId?: null | number;
  allowedTools?: string[];
  usable?: boolean;
  reason?: string;
  sources?: string[];
  state?: AiCapabilityState;
  stateReason?: string;
}

/** R4：技能包的顺序成员与合并工具摘要。 */
export interface AiSkillBindingPackage {
  id: number;
  code?: string;
  name?: string;
  description?: string;
  version?: number | string;
  enabled?: boolean;
  skillIds?: number[];
  effectiveSkillIds?: number[];
  skills?: AiSkillBindingSkill[];
  reason?: string;
}

/** R4：专家默认技能绑定的解析结果（按当前账号权限计算）。 */
export interface AiExpertSkillBinding {
  expertId?: null | number;
  expertCode?: null | string;
  configured?: boolean;
  bindingVersion?: null | number;
  selectionMode?: string;
  boundSkills?: AiSkillBindingSkill[];
  boundPackages?: AiSkillBindingPackage[];
  effectiveSkills?: AiSkillBindingSkill[];
  effectivePackages?: AiSkillBindingPackage[];
  ignoredSkills?: AiSkillBindingSkill[];
  ignoredPackages?: AiSkillBindingPackage[];
  allowedTools?: string[];
  warnings?: string[];
  skillCount?: number;
  packageCount?: number;
  effectiveSkillCount?: number;
}

export interface AiSkillPackage {
  id: number;
  code?: string;
  name: string;
  description?: string;
  version?: number;
  enabled?: boolean;
  skillIds?: number[];
  skills?: AiSkillBindingSkill[];
  allowedTools?: string[];
  createTime?: string;
  updateTime?: string;
}

export interface AiSkillPackagePayload {
  code?: string;
  name: string;
  description?: string;
  enabled?: boolean;
  skillIds?: number[];
}

export interface AiExpertSkillConfigRevision {
  id: number;
  version?: number;
  changedBy?: null | number;
  createTime?: string;
  snapshot?: Record<string, unknown>;
}

export interface AiExpertSkillConfigResponse {
  expertId: number;
  skillBinding: AiExpertSkillBinding;
  canEdit: boolean;
  revisions: AiExpertSkillConfigRevision[];
}

export interface AiExpertSkillConfigPayload {
  skillIds: number[];
  packageIds: number[];
}

export interface AiKnowledge {
  id: number;
  ownerId?: number;
  title: string;
  content?: string;
  preview?: string;
  source?: string;
  tags?: string[] | string;
  visibility?: string;
  roleId?: null | number;
  enabled?: boolean | number;
  editable?: boolean;
  createTime?: string;
  updateTime?: string;
}

export interface AiKnowledgePayload {
  title: string;
  content: string;
  source?: string;
  tags?: string[];
  visibility?: string;
  roleId?: null | number;
  enabled?: boolean;
}

export interface AiRun {
  id: number;
  conversationId?: null | number;
  conversationTitle?: string;
  status?: string;
  mode?: string;
  model?: string;
  createTime?: string;
  finishTime?: string;
  error?: string;
  latencyMs?: number;
  stepCount?: number;
  toolNames?: string[];
  inputPreview?: string;
  assistantPreview?: string;
}

export interface AiCitation {
  docId?: number | string;
  title?: string;
  source?: string;
  /** 联网检索引用页面地址（仅 http/https 才会渲染为外链）。 */
  url?: string;
  [key: string]: unknown;
}

export interface AiRunStep {
  id: number | string;
  name: string;
  title?: string;
  args?: unknown;
  result?: unknown;
  ok?: boolean;
  error?: string;
  durationMs?: number;
  citations?: AiCitation[];
  approvalId?: null | number;
}

export interface AiRunTraceEvent {
  id?: number;
  seq?: number;
  type: string;
  label?: string;
  phase?: string;
  time?: string;
  durationMs?: number | null;
  round?: number | null;
  attempt?: number | null;
  toolCallId?: null | string;
  stepId?: null | number;
  status?: null | string;
  title?: string;
  detail?: string;
  payload?: Record<string, any> | null;
}

export interface AiRunTraceSummary {
  hasEvents?: boolean;
  eventCount?: number;
  modelRoundCount?: number;
  toolCallCount?: number;
  toolResultCount?: number;
  approvalCount?: number;
  questionCount?: number;
  usage?: Record<string, any> | null;
  budgets?: {
    maxModelRounds?: number;
    maxToolCalls?: number;
    timeoutSeconds?: number;
  } | null;
  finished?: boolean;
  finishedAt?: null | string;
  finishedStatus?: null | string;
  legacy?: boolean;
}

export interface AiRunTrace {
  events?: AiRunTraceEvent[];
  summary?: AiRunTraceSummary;
  legacySteps?: AiRunStep[];
}

export interface AiRunDetail extends AiRun {
  steps?: AiRunStep[];
  input?: string;
  answer?: string;
  context?: AiRuntimeContext | null;
  /** R6 append-only per-run execution trace. Older runs expose legacySteps instead. */
  trace?: AiRunTrace | null;
}

export interface AiRunQuery {
  status?: string;
  model?: string;
  q?: string;
  dateFrom?: string;
  dateTo?: string;
  limit?: number;
  offset?: number;
  scope?: string;
}

export interface AiEvalCase {
  id: number;
  ownerId?: number;
  name: string;
  prompt: string;
  expectedContains?: string;
  requiredTools?: string[];
  model?: string;
  skillId?: null | number;
  createTime?: string;
  updateTime?: string;
}

export interface AiEvalCasePayload {
  name: string;
  prompt: string;
  expectedContains?: string;
  requiredTools?: string[];
  model?: string;
  skillId?: null | number;
}

export interface AiEvalAttempt {
  id: number;
  caseId?: number;
  ownerId?: number;
  runId?: null | number;
  conversationId?: null | number;
  status?: string;
  passed?: boolean;
  score?: number;
  output?: string;
  detail?: Record<string, any> | string | null;
  latencyMs?: number;
  createTime?: string;
}

export interface AiTeamMember {
  name: string;
  role?: string;
  instructions?: string;
  allowedTools?: string[];
}

export interface AiTeam {
  id: number;
  name: string;
  description?: string;
  instructions?: string;
  members?: AiTeamMember[];
  builtin?: boolean;
  ownerId?: null | number;
  editable?: boolean;
  enabled?: boolean | number;
  createTime?: string;
  updateTime?: string;
}

export interface AiTeamPayload {
  name: string;
  description?: string;
  instructions?: string;
  members: AiTeamMember[];
  enabled?: boolean;
}

export interface AiApproval {
  id: number;
  runId?: null | number;
  stepId?: null | number;
  conversationId?: null | number;
  userId?: number;
  toolName?: string;
  title?: string;
  args?: unknown;
  summary?: string;
  riskLevel?: string;
  status?: string;
  decidedBy?: null | number;
  decidedAt?: string;
  expiresAt?: string;
  reason?: string;
  result?: unknown;
  createTime?: string;
  updateTime?: string;
}

export interface AiQuestionItem {
  question: string;
  header?: string;
  options?: string[];
  multiSelect?: boolean;
}

export interface AiQuestion {
  id: number;
  runId?: null | number;
  stepId?: null | number;
  conversationId?: null | number;
  userId?: number;
  questions: AiQuestionItem[];
  status?: string;
  answer?: null | string;
  answeredBy?: null | number;
  answeredAt?: string;
  expiresAt?: string;
  createTime?: string;
  updateTime?: string;
}

export interface AiQuestionQuery {
  status?: string;
  scope?: string;
  limit?: number;
  offset?: number;
}

export interface AiQuestionAnswerItem {
  questionIndex: number;
  answer: string;
}

export type AiScheduleType = 'daily' | 'interval' | 'weekly';

export interface AiSchedule {
  id: number;
  userId?: number;
  name: string;
  prompt: string;
  skillId?: null | number;
  model?: string;
  providerId?: null | number;
  scheduleType?: AiScheduleType | string;
  config?: Record<string, any>;
  intervalMinutes?: null | number;
  time?: string;
  weekday?: null | number;
  enabled?: boolean | number;
  notify?: boolean | number;
  lastRunAt?: string;
  nextRunAt?: string;
  lastStatus?: string;
  lastMessage?: string;
  createTime?: string;
  updateTime?: string;
}

export interface AiSchedulePayload {
  name: string;
  prompt: string;
  scheduleType: AiScheduleType;
  intervalMinutes?: number;
  time?: string;
  weekday?: number;
  skillId?: null | number;
  model?: string;
  providerId?: null | number;
  notify?: boolean;
  enabled?: boolean;
}

export interface AiScheduleRun {
  id: number;
  scheduleId?: number;
  userId?: number;
  conversationId?: null | number;
  runId?: null | number;
  status?: string;
  summary?: string;
  error?: string;
  createTime?: string;
}

export interface AiScheduleRunNowResult {
  run?: AiScheduleRun | null;
  schedule?: AiSchedule | null;
}

export interface AiApprovalQuery {
  status?: string;
  scope?: string;
  limit?: number;
  offset?: number;
}

/** 读取会话详情扩展字段（后端 P1 新增，老返回缺省时按空处理）。 */
export interface AiConversationApproval extends AiApproval {}

// ---- 联网研究（C3） ----
/** 服务商可选配置项（由后端 optionFields 下发，如 google cseId、kimi region）。 */
export interface AiWebProviderOptionField {
  key: string;
  label: string;
  placeholder?: string;
}

/** 联网研究服务商配置；apiKey 只写不读，接口仅返回掩码。 */
export interface AiWebProviderConfig {
  code: string;
  label: string;
  configured: boolean;
  enabled: boolean;
  apiKeyMasked?: null | string;
  options?: Record<string, unknown>;
  optionFields?: AiWebProviderOptionField[];
}

export interface AiWebQuota {
  searchPerDay: number;
  fetchPerDay: number;
}

export interface AiWebLimits {
  maxResults: number;
  fetchMaxBytes: number;
  timeoutSeconds: number;
  fetchTimeoutSeconds: number;
  cacheTtlSeconds: number;
}

export interface AiWebConfig {
  enabled: boolean;
  providers: AiWebProviderConfig[];
  quota: AiWebQuota;
  limits: AiWebLimits;
}

/** PUT /ai/web/providers/{code}：options 按服务商字段填写；apiKey 留空即保持原密钥。 */
export interface AiWebProviderPayload {
  enabled?: boolean;
  apiKey?: string;
  clearApiKey?: boolean;
  options?: Record<string, string>;
}

export interface AiWebTestResultItem {
  title: string;
  url: string;
  snippet?: string;
}

export interface AiWebTestResult {
  ok: boolean;
  elapsedMs: number;
  resultCount: number;
  results: AiWebTestResultItem[];
  message?: string;
}

// ---- R6：AI 运行总览（真实状态 / 迁移证据 / 能力边界） ----
export interface AiOverviewNode {
  key: string;
  title: string;
  enabled: boolean;
  state: string;
  detail: string;
}

export interface AiOverviewProviderCard {
  id: number;
  name: string;
  protocol: string;
  enabled: boolean;
  available: boolean;
  availabilityReason: string;
  isDefault: boolean;
  model: string;
  modelCount: number;
  modelsPreview: string[];
  models: string[];
  lastCheckedAt: null | string;
  lastCheckedNote: string;
  referencedBy: string[];
  remark?: string;
}

export interface AiOverviewFeature {
  key: string;
  title: string;
  state: string;
  stateLabel: string;
  commit: string;
  docsCommit?: string;
  evidenceDate: string;
  summary: string;
  evidence: string;
  limits?: string[];
}

export interface AiOverviewGap {
  key: string;
  title: string;
  state: string;
  detail: string;
}

export interface AiOverviewPromptLayer {
  layer: string;
  label: string;
  editable: boolean;
  count: number;
  customCount: number;
  inUseCount: number;
  totalChars: number;
}

export interface AiOverviewPromptItem {
  key: string;
  title: string;
  layer: string;
  layerLabel: string;
  editable: boolean;
  custom: boolean;
  version: number;
  chars: number;
  inUse: boolean;
}

export interface AiOverviewRecentReport {
  taskId: string;
  title: string;
  status: string;
  retryable: boolean;
  reportKind?: string;
  format?: string;
  stageKey?: string;
  stageTitle?: string;
  runId?: null | number;
  conversationId?: null | number;
  error?: string;
  attempts?: number;
  startedAt?: null | string;
  finishedAt?: null | string;
  createdAt?: null | string;
  updatedAt?: null | string;
  heartbeatAt?: null | string;
}

export interface AiOverview {
  generatedAt: string;
  viewer: {
    id: number;
    username: string;
    isAdmin: boolean;
    scope: string;
    permissionCount: number;
    permissions: string[];
  };
  runtime: {
    engine: string;
    version: string;
    ready: boolean;
    enabled: boolean;
    configured: boolean;
    engineSetting: string;
    label: string;
    message: string;
    repairHint: string;
  };
  providerSummary: {
    availableCount: number;
    totalCount: null | number;
    enabledCount: number;
    defaultProviderId: null | number;
    defaultProviderName: string;
    defaultModel: string;
    catalogVersion?: string;
  };
  providers: AiOverviewProviderCard[];
  stats: {
    enabledExperts: number;
    modifiedPromptCount: number;
    totalPromptCount: number;
    pendingApprovals: null | number;
    artifactCount: null | number;
    reportRunning: number;
    reportFailed: number;
    reportDone: number;
  };
  reports: {
    running: number;
    failed: number;
    done: number;
    total: number;
    recent: AiOverviewRecentReport[];
  };
  prompts: {
    total: number;
    modifiedCount: number;
    layers: AiOverviewPromptLayer[];
    items: AiOverviewPromptItem[];
  };
  usage: {
    days: number;
    calls: number;
    promptTokens: number;
    completionTokens: number;
    totalTokens: number;
    since?: string;
  };
  architecture: {
    chain: AiOverviewNode[];
    tools: AiOverviewNode[];
    side: AiOverviewNode[];
  };
  registry: {
    features: AiOverviewFeature[];
    gaps: AiOverviewGap[];
    stateCounts: Record<string, number>;
  };
}

/** R7 真实工具目录：来自后端 tool-catalog，按当前账号实时计算。 */
export interface AiToolCatalogArg {
  name: string;
  type?: string;
  required?: boolean;
  desc?: string;
  description?: string;
  enums?: unknown[];
  enum?: unknown[];
  [key: string]: unknown;
}

export interface AiToolCatalogRelation {
  id: number;
  code?: string;
  title?: string;
  name?: string;
  enabled?: boolean;
}

export interface AiToolCatalogTool {
  name: string;
  title: string;
  description: string;
  group: string;
  kind: 'read' | 'write' | string;
  isWrite: boolean;
  requiresApproval: boolean;
  interactive: boolean;
  available: boolean;
  state: 'available' | 'unavailable' | string;
  availabilityReason: string;
  requiredPermission: string;
  args: AiToolCatalogArg[];
  example: Record<string, unknown>;
  relatedSkills: AiToolCatalogRelation[];
  relatedPackages: AiToolCatalogRelation[];
  relatedExperts: AiToolCatalogRelation[];
  trialEligible: boolean;
  trialReason: string;
}

export interface AiToolCatalogGroup {
  key: string;
  label: string;
  description: string;
  total: number;
  available: number;
  needsApproval: number;
}

export interface AiToolCatalogCapability {
  key: string;
  label: string;
  state: string;
  ready: boolean;
  reason: string;
}

export interface AiToolCatalog {
  generatedAt: string;
  viewer: {
    id: null | number;
    username: string;
    isAdmin: boolean;
    permissions: string[];
  };
  metrics: {
    total: number;
    available: number;
    needsApproval: number;
    unavailable: number;
    trialReady: number;
  };
  groups: AiToolCatalogGroup[];
  tools: AiToolCatalogTool[];
  capabilities: AiToolCatalogCapability[];
  sources: {
    definitions: string;
    availability: string;
    bindings: string;
    notice: string;
  };
}

export interface AiToolTrialResult {
  name: string;
  ok: boolean;
  result: null | string;
  error: null | string;
  durationMs: number;
  citations: unknown[];
}

/** Self → Octop：技能/技能包镜像与 MCP 连接修复（管理员）。 */
export interface AiOctopSyncLink {
  id: number;
  kind: string;
  localKey: string;
  remoteId?: null | string;
  remoteName?: null | string;
  localHash?: null | string;
  status: string;
  error?: null | string;
  lastSyncedAt?: null | string;
  details?: Record<string, unknown>;
}

export interface AiOctopSyncStatus {
  configured: boolean;
  autoSync: boolean;
  status: string;
  message: string;
  lastAttemptAt?: null | string;
  lastSuccessAt?: null | string;
  summary: Record<string, any>;
  connectorVerification: Record<string, any>;
  token: {
    exists: boolean;
    hint?: string;
    enabled?: boolean;
    scopes?: string[];
    createdAt?: null | string;
    lastUsedAt?: null | string;
    revoked?: boolean;
  };
  links: AiOctopSyncLink[];
  local: {
    totalSkills: number;
    sharedEnabledSkills: number;
    enabledPackages: number;
    experts: number;
    enabledExperts: number;
    desiredPackages: number;
  };
  pending: number;
  pendingItems: string[];
}

export const aiPlatformApi = {
  getOverview: () => requestClient.get<AiOverview>('/ai/overview'),
  getToolCatalog: () => requestClient.get<AiToolCatalog>('/ai/tool-catalog'),
  trialTool: (payload: { args: Record<string, unknown>; name: string }) =>
    requestClient.post<AiToolTrialResult>('/ai/tool-catalog/trial', payload),
  getOctopSync: () => requestClient.get<AiOctopSyncStatus>('/ai/octop-sync'),
  runOctopSync: () =>
    requestClient.post<AiOctopSyncStatus>('/ai/octop-sync/run', {}, { timeout: 180_000 }),
  // 可用工具
  getAgentTools: () => requestClient.get<AiAgentTool[]>('/ai/agent/tools'),

  // 技能
  listSkills: (params: { includeDisabled?: number | boolean; scope?: string } = {}) =>
    requestClient.get<AiListResult<AiSkill>>('/ai/skills', { params }),
  createSkill: (data: AiSkillPayload) =>
    requestClient.post<AiSkill>('/ai/skills', data),
  updateSkill: (id: number, data: Partial<AiSkillPayload>) =>
    requestClient.put<AiSkill>(`/ai/skills/${id}`, data),
  deleteSkill: (id: number) => requestClient.delete(`/ai/skills/${id}`),
  listSkillVersions: (id: number) =>
    requestClient.get<AiListResult<AiSkillVersion>>(`/ai/skills/${id}/versions`),

  // R4：技能包与专家默认技能绑定
  listSkillPackages: (params: { includeDisabled?: number | boolean } = {}) =>
    requestClient.get<AiListResult<AiSkillPackage>>('/ai/skill-packages', { params }),
  createSkillPackage: (data: AiSkillPackagePayload) =>
    requestClient.post<AiSkillPackage>('/ai/skill-packages', data),
  updateSkillPackage: (id: number, data: Partial<AiSkillPackagePayload>) =>
    requestClient.put<AiSkillPackage>(`/ai/skill-packages/${id}`, data),
  deleteSkillPackage: (id: number) => requestClient.delete(`/ai/skill-packages/${id}`),
  getExpertSkills: (expertId: number) =>
    requestClient.get<AiExpertSkillConfigResponse>(`/ai/experts/${expertId}/skills`),
  saveExpertSkills: (expertId: number, data: AiExpertSkillConfigPayload) =>
    requestClient.put<AiExpertSkillConfigResponse>(`/ai/experts/${expertId}/skills`, data),

  // 知识库
  listKnowledge: (params: { q?: string; limit?: number; offset?: number } = {}) =>
    requestClient.get<AiListResult<AiKnowledge>>('/ai/knowledge', { params }),
  getKnowledge: (id: number) => requestClient.get<AiKnowledge>(`/ai/knowledge/${id}`),
  createKnowledge: (data: AiKnowledgePayload) =>
    requestClient.post<AiKnowledge>('/ai/knowledge', data),
  updateKnowledge: (id: number, data: Partial<AiKnowledgePayload>) =>
    requestClient.put<AiKnowledge>(`/ai/knowledge/${id}`, data),
  deleteKnowledge: (id: number) => requestClient.delete(`/ai/knowledge/${id}`),

  // 运行记录
  listRuns: (params: AiRunQuery = {}) =>
    requestClient.get<AiListResult<AiRun>>('/ai/runs', { params }),
  getRun: (id: number) => requestClient.get<AiRunDetail>(`/ai/runs/${id}`),
  getRunTrace: (id: number) =>
    requestClient.get<{ runId: number; trace: AiRunTrace }>(`/ai/runs/${id}/trace`),

  // 评测
  listEvalCases: (params: { scope?: string } = {}) =>
    requestClient.get<AiListResult<AiEvalCase>>('/ai/eval/cases', { params }),
  createEvalCase: (data: AiEvalCasePayload) =>
    requestClient.post<AiEvalCase>('/ai/eval/cases', data),
  updateEvalCase: (id: number, data: Partial<AiEvalCasePayload>) =>
    requestClient.put<AiEvalCase>(`/ai/eval/cases/${id}`, data),
  deleteEvalCase: (id: number) => requestClient.delete(`/ai/eval/cases/${id}`),
  listEvalAttempts: (caseId: number) =>
    requestClient.get<AiListResult<AiEvalAttempt>>(`/ai/eval/cases/${caseId}/attempts`),
  runEvalCase: (caseId: number, data: { model?: string; providerId?: number } = {}) =>
    requestClient.post<AiEvalAttempt>(`/ai/eval/cases/${caseId}/run`, data, {
      timeout: 600_000,
    }),
  createEvalCaseFromRun: (
    runId: number,
    data: { name: string; expectedContains?: string; requiredTools?: string[] },
  ) => requestClient.post<AiEvalCase>(`/ai/eval/cases/from-run/${runId}`, data),

  // 团队
  listTeams: () => requestClient.get<AiListResult<AiTeam>>('/ai/teams'),
  createTeam: (data: AiTeamPayload) => requestClient.post<AiTeam>('/ai/teams', data),
  updateTeam: (id: number, data: Partial<AiTeamPayload>) =>
    requestClient.put<AiTeam>(`/ai/teams/${id}`, data),
  deleteTeam: (id: number) => requestClient.delete(`/ai/teams/${id}`),

  // 审批
  listApprovals: (params: AiApprovalQuery = {}) =>
    requestClient.get<AiListResult<AiApproval>>('/ai/approvals', { params }),
  decideApproval: (id: number, data: { decision: 'approved' | 'rejected'; reason?: string }) =>
    requestClient.post<AiApproval>(`/ai/approvals/${id}/decision`, data),
  rollbackApproval: (id: number) =>
    requestClient.post<AiApproval>(`/ai/approvals/${id}/rollback`, {}),

  // 向用户提问
  listQuestions: (params: AiQuestionQuery = {}) =>
    requestClient.get<AiListResult<AiQuestion>>('/ai/questions', { params }),
  answerQuestion: (
    id: number,
    data: { answers?: AiQuestionAnswerItem[]; skipped?: boolean },
  ) => requestClient.post<AiQuestion>(`/ai/questions/${id}/answer`, data),

  // 定时任务
  listSchedules: (params: { scope?: string } = {}) =>
    requestClient.get<AiListResult<AiSchedule>>('/ai/schedules', { params }),
  createSchedule: (data: AiSchedulePayload) =>
    requestClient.post<AiSchedule>('/ai/schedules', data),
  updateSchedule: (id: number, data: Partial<AiSchedulePayload>) =>
    requestClient.put<AiSchedule>(`/ai/schedules/${id}`, data),
  deleteSchedule: (id: number) => requestClient.delete(`/ai/schedules/${id}`),
  runScheduleNow: (id: number) =>
    requestClient.post<AiScheduleRunNowResult>(`/ai/schedules/${id}/run-now`, {}, {
      timeout: 600_000,
    }),
  listScheduleRuns: (id: number) =>
    requestClient.get<AiListResult<AiScheduleRun>>(`/ai/schedules/${id}/runs`),

  // 联网研究（管理员配置；密钥只写不读）
  getWebConfig: () => requestClient.get<AiWebConfig>('/ai/web/config'),
  updateWebConfig: (data: { enabled: boolean }) =>
    requestClient.put<AiWebConfig>('/ai/web/config', data),
  saveWebProvider: (code: string, data: AiWebProviderPayload) =>
    requestClient.put<AiWebProviderConfig>(
      `/ai/web/providers/${encodeURIComponent(code)}`,
      data,
    ),
  testWebProvider: (code: string, query?: string) =>
    requestClient.post<AiWebTestResult>(
      `/ai/web/providers/${encodeURIComponent(code)}/test`,
      query ? { query } : {},
      { timeout: 60_000 },
    ),
};
