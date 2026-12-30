import { useAccessStore } from '@vben/stores';

import { requestClient } from '#/api/request';

/**
 * Self Controlled · 项目文档收件箱 API。
 *
 * 后端路由前缀是 /api/v1/project-intake；requestClient 的 baseURL 已是 /api，
 * 因此这里统一使用 /v1/project-intake/... 的相对路径。
 */
const intakeBase = '/v1/project-intake';

const configuredApiBase = String(
  (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api',
).replace(/\/+$/, '');

export interface IntakeProjectBrief {
  id: number;
  name: string;
  code?: null | string;
  status?: null | string;
  description?: null | string;
}

export interface IntakeProject extends IntakeProjectBrief {
  pendingCount?: number;
  documentCount?: number;
  activeLinkCount?: number;
  gapCount?: number;
}

export interface IntakeFieldOption {
  key: string;
  label: string;
  group?: string;
  type?: string;
}

export interface IntakeGaps {
  projectId?: number;
  complete?: boolean;
  missingDocTypes?: string[];
  missingInfoFields?: IntakeFieldOption[];
  expectedDocTypes?: string[];
  expectedInfoFields?: IntakeFieldOption[];
  docTypeProgress?: { done?: number; total?: number };
  infoFieldProgress?: { done?: number; total?: number };
  allowedExtensions?: string[];
  maxFileBytes?: number;
}

export interface IntakeSettings {
  projectId?: number;
  allowedExtensions?: string[];
  requiredDocTypes?: string[];
  requiredInfoFields?: string[];
  maxFileBytes?: number;
  availableExtensions?: string[];
  fieldOptions?: IntakeFieldOption[];
  updatedAt?: null | string;
}

export interface IntakeLink {
  id: number;
  projectId?: number;
  name: string;
  tokenHint?: null | string;
  enabled?: boolean;
  createdAt?: null | string;
  lastUsedAt?: null | string;
  revokedAt?: null | string;
  createdByName?: null | string;
}

export interface IntakeVersion {
  id: number;
  documentId?: number;
  versionNo: number;
  filename?: string;
  sizeBytes?: number;
  sha256?: string;
  mime?: null | string;
  changeNote?: null | string;
  sourceLinkId?: null | number;
  intakeId?: null | number;
  createdAt?: null | string;
  downloadUrl?: string;
  hasPreview?: boolean;
}

export interface IntakeDocument {
  id: number;
  projectId?: number;
  title?: string;
  docType?: string;
  currentVersion?: number;
  createdAt?: null | string;
  updatedAt?: null | string;
  latestVersion?: IntakeVersion | null;
  versions?: IntakeVersion[];
}

export interface IntakeChange {
  field?: string;
  label?: string;
  oldValue?: unknown;
  newValue?: unknown;
  reason?: null | string;
}

export interface IntakeRevision {
  id: number;
  projectId?: number;
  intakeId?: null | number;
  status?: string;
  changes?: IntakeChange[];
  createdAt?: null | string;
  rolledBackAt?: null | string;
}

export interface IntakeDocumentDetail {
  filename?: string;
  docType?: string;
  ext?: string;
  mime?: string;
  sizeBytes?: number;
  sha256?: string;
  changeNote?: null | string;
  summary?: null | string;
  previewText?: null | string;
  fileUrl?: string;
}

export interface IntakeInfoDetail {
  changes?: IntakeChange[];
}

export type IntakeDetail = IntakeDocumentDetail & IntakeInfoDetail;

export interface IntakeItem {
  id: number;
  projectId?: number;
  projectName?: string;
  linkId?: null | number;
  linkName?: null | string;
  kind?: string;
  status?: string;
  title?: string;
  summary?: null | string;
  clientRequestId?: null | string;
  createdAt?: null | string;
  decidedAt?: null | string;
  decisionNote?: null | string;
  resultDocumentId?: null | number;
  resultVersionId?: null | number;
  resultRevisionId?: null | number;
  detail?: IntakeDetail | null;
}

export interface IntakeWorkspace {
  project?: IntakeProjectBrief;
  currentInfo?: Record<string, unknown>;
  settings?: IntakeSettings;
  links?: IntakeLink[];
  documents?: IntakeDocument[];
  revisions?: IntakeRevision[];
  gaps?: IntakeGaps;
  pendingCount?: number;
}

export interface IntakeInboxResult {
  items?: IntakeItem[];
  total?: number;
}

export interface IntakeSecretResult {
  link?: IntakeLink;
  token?: string;
  tokenShownOnce?: boolean;
}

export interface IntakeAcceptResult {
  intake?: IntakeItem;
  document?: IntakeDocument;
  version?: IntakeVersion;
  revision?: IntakeRevision;
}

export interface IntakeSettingsPayload {
  allowedExtensions: string[];
  requiredDocTypes: string[];
  requiredInfoFields: string[];
  maxFileBytes: number;
}

export interface IntakeLinkPatch {
  name?: string;
  enabled?: boolean;
}

export type IntakeInboxStatus = 'accepted' | 'pending' | 'rejected';

function normalizeMessage(value: unknown): string {
  if (typeof value === 'string') return value.trim();
  if (Array.isArray(value)) {
    const parts: string[] = [];
    for (const item of value) {
      const text = normalizeMessage(item);
      if (text) parts.push(text);
    }
    return parts.join('；');
  }
  if (value && typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    return (
      normalizeMessage(obj.message) ||
      normalizeMessage(obj.msg) ||
      normalizeMessage(obj.detail) ||
      normalizeMessage(obj.error)
    );
  }
  return '';
}

function statusOf(error: unknown): number | undefined {
  if (!error || typeof error !== 'object') return undefined;
  const e = error as { response?: { status?: unknown }; status?: unknown };
  const status = e.response?.status ?? e.status;
  return typeof status === 'number' ? status : undefined;
}

/**
 * 把 axios 拦截器抛出的业务错误 / HTTP 错误 / 裸 fetch 的 Error 统一成可提示的中文文本。
 * 后端 403 会返回 {detail: "无权限：..."}，必须自己提取，并明确展示 403。
 */
export function intakeErrorMessage(error: unknown, fallback = '操作失败，请稍后重试'): string {
  if (error instanceof Error && !('response' in error) && !('data' in error)) {
    return error.message.trim() || fallback;
  }
  const e = (error ?? {}) as Record<string, unknown> & { response?: Record<string, unknown> };
  const source = (e.response ?? e) as Record<string, unknown>;
  const data = (source.data ?? {}) as Record<string, unknown>;
  const message =
    normalizeMessage(data.detail) ||
    normalizeMessage(data.message) ||
    normalizeMessage(data.error) ||
    normalizeMessage(source.detail) ||
    normalizeMessage(e.message) ||
    normalizeMessage(error);
  const status = statusOf(error);
  if (status === 403) {
    if (!message || message.includes('403')) {
      return message || '无权限（403）：当前账号没有执行该操作的权限';
    }
    return '无权限（403）：' + message;
  }
  return message || fallback;
}

function resolveIntakeUrl(url: string): string {
  if (/^https?:\/\//i.test(url)) return url;
  if (configuredApiBase && url.startsWith(configuredApiBase + '/')) return url;
  if (url.startsWith('/api/')) {
    if (/^https?:\/\//i.test(configuredApiBase)) {
      try {
        return new URL(configuredApiBase).origin + url;
      } catch {
        return url;
      }
    }
    return url;
  }
  if (url.startsWith('/')) return configuredApiBase + url;
  return configuredApiBase + '/' + url;
}

async function extractFetchError(resp: Response, fallback: string): Promise<string> {
  let message = '';
  try {
    const contentType = resp.headers.get('content-type') || '';
    if (contentType.includes('json')) {
      const payload: unknown = await resp.json();
      const obj = (payload ?? {}) as Record<string, unknown>;
      message =
        normalizeMessage(obj.detail) ||
        normalizeMessage(obj.message) ||
        normalizeMessage(obj.error);
    } else {
      message = (await resp.text()).trim().slice(0, 200);
    }
  } catch {
    // 响应体不是可解析文本时，用状态码兜底。
  }
  if (!message) message = fallback + '（HTTP ' + resp.status + '）';
  if (resp.status === 403) message = '无权限（403）：' + message;
  return message;
}

function dispositionFilename(disposition: string): string {
  if (!disposition) return '';
  const utf8Match = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i.exec(disposition);
  if (utf8Match) {
    const raw = (utf8Match[1] ?? '').trim().replace(/^"|"$/g, '');
    try {
      return decodeURIComponent(raw);
    } catch {
      return raw;
    }
  }
  const match = /filename\s*=\s*"?([^";]+)"?/i.exec(disposition);
  return (match?.[1] ?? '').trim();
}

/**
 * 下载项目文件。下载端点返回 FileResponse（不是 code/data envelope），
 * 所以用裸 fetch 带 Bearer token 取 Blob，再经由临时 a[download] 触发保存。
 * 严禁 window.open（浏览器不会带 Authorization 头）。
 */
export async function downloadIntakeFile(url: string, fallbackName = 'download'): Promise<void> {
  if (!url) throw new Error('缺少下载地址');
  const accessStore = useAccessStore();
  const token = accessStore.accessToken;

  let resp: Response;
  try {
    resp = await fetch(resolveIntakeUrl(url), {
      method: 'GET',
      headers: token ? { Authorization: 'Bearer ' + token } : {},
    });
  } catch {
    throw new Error('下载失败，请检查网络连接后重试');
  }

  if (!resp.ok) throw new Error(await extractFetchError(resp, '下载失败'));

  const contentType = resp.headers.get('content-type') || '';
  const disposition = resp.headers.get('content-disposition') || '';
  if (!disposition && contentType.includes('json')) {
    // 下载端点出错时可能是 HTTP 200 + {code, message} 的 JSON；此时没有 Content-Disposition。
    // 文件下载成功的响应一定带 Content-Disposition，因此这里可以安全地按错误处理。
    let message = '';
    try {
      const payload: unknown = await resp.json();
      const obj = (payload ?? {}) as Record<string, unknown>;
      message =
        normalizeMessage(obj.message) ||
        normalizeMessage(obj.detail) ||
        normalizeMessage(obj.error);
    } catch {
      message = '';
    }
    throw new Error(message || '下载失败：文件暂不可用');
  }

  const blob = await resp.blob();
  const filename = dispositionFilename(disposition) || fallbackName || 'download';
  const objectUrl = URL.createObjectURL(blob);
  try {
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = filename;
    link.style.display = 'none';
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  }
}

export const projectIntakeApi = {
  listProjects: () => requestClient.get<{ projects?: IntakeProject[] }>(intakeBase + '/projects'),

  getWorkspace: (projectId: number) =>
    requestClient.get<IntakeWorkspace>(intakeBase + '/projects/' + projectId),

  updateSettings: (projectId: number, payload: IntakeSettingsPayload) =>
    requestClient.put<IntakeSettings>(intakeBase + '/projects/' + projectId + '/settings', payload),

  createLink: (projectId: number, name: string) =>
    requestClient.post<IntakeSecretResult>(intakeBase + '/projects/' + projectId + '/links', {
      name,
    }),

  rotateLink: (linkId: number) =>
    requestClient.post<IntakeSecretResult>(intakeBase + '/links/' + linkId + '/rotate', {}),

  updateLink: (linkId: number, payload: IntakeLinkPatch) =>
    requestClient.request<IntakeLink>(intakeBase + '/links/' + linkId, {
      method: 'PATCH',
      data: payload,
    }),

  getInbox: (params: { projectId?: number; status?: IntakeInboxStatus; limit?: number }) =>
    requestClient.get<IntakeInboxResult>(intakeBase + '/inbox', { params }),

  acceptIntake: (intakeId: number) =>
    requestClient.post<IntakeAcceptResult>(intakeBase + '/inbox/' + intakeId + '/accept', {}),

  rejectIntake: (intakeId: number, note?: string) =>
    requestClient.post<IntakeItem>(
      intakeBase + '/inbox/' + intakeId + '/reject',
      note ? { note } : {},
    ),

  rollbackRevision: (revisionId: number) =>
    requestClient.post<IntakeRevision>(
      intakeBase + '/info-revisions/' + revisionId + '/rollback',
      {},
    ),
};
