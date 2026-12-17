import type { AiCitation, AiListResult, AiRunStep } from '#/api/ai/platform';

export type TagType = 'danger' | 'info' | 'primary' | 'success' | 'warning';

export function asItems<T>(res: AiListResult<T> | T[] | null | undefined): T[] {
  if (Array.isArray(res)) return res as T[];
  if (res && Array.isArray((res as AiListResult<T>).items)) return (res as AiListResult<T>).items;
  return [];
}

export function asTotal<T>(res: AiListResult<T> | T[] | null | undefined, fallback = 0): number {
  if (Array.isArray(res)) return res.length;
  const total = res && typeof (res as AiListResult<T>).total === 'number' ? (res as AiListResult<T>).total : undefined;
  return typeof total === 'number' ? total : fallback;
}

export function errText(error: unknown, fallback = '请求失败'): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === 'string' && error) return error;
  if (error && typeof error === 'object') {
    const e = error as Record<string, any>;
    if (typeof e.message === 'string' && e.message) return e.message;
    if (typeof e.msg === 'string' && e.msg) return e.msg;
    if (typeof e.detail === 'string' && e.detail) return e.detail;
    if (e.detail && typeof e.detail === 'object') {
      try { return JSON.stringify(e.detail).slice(0, 500); } catch { /* ignore */ }
    }
  }
  return fallback;
}

export function fmtTime(value?: null | string): string {
  if (!value) return '—';
  const s = String(value).replace('T', ' ');
  return s.length >= 19 ? s.slice(0, 19) : s;
}

export function fmtTimeShort(value?: null | string): string {
  if (!value) return '—';
  const s = String(value).replace('T', ' ');
  return s.length >= 16 ? s.slice(0, 16) : s;
}

export function fmtDuration(ms?: null | number): string {
  if (ms === null || ms === undefined || !Number.isFinite(Number(ms))) return '—';
  const n = Number(ms);
  if (n < 1000) return n + ' ms';
  if (n < 60_000) return (n / 1000).toFixed(1) + ' s';
  const m = Math.floor(n / 60_000);
  const s = Math.round((n % 60_000) / 1000);
  return m + ' 分 ' + s + ' 秒';
}

export function prettyValue(value: unknown, maxLength = 20_000): string {
  if (value === undefined || value === null || value === '') return '';
  let text: string;
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
      try { return JSON.stringify(JSON.parse(trimmed), null, 2).slice(0, maxLength); } catch { /* raw */ }
    }
    text = value;
  } else {
    try { text = JSON.stringify(value, null, 2) ?? String(value); } catch { text = String(value); }
  }
  return text.length > maxLength ? text.slice(0, maxLength) + '\n…（已截断）' : text;
}

export function parseTimeMs(value?: null | string): number {
  if (!value) return NaN;
  const s = String(value).trim();
  if (/^\d{4}-\d\d-\d\d[ T]\d\d:\d\d/.test(s)) return new Date(s.replace(' ', 'T')).getTime();
  return new Date(s).getTime();
}

export function boolOf(value: unknown): boolean {
  return value === true || value === 1 || value === '1' || value === 'true';
}

export function toTagArray(tags: unknown): string[] {
  if (Array.isArray(tags)) return tags.map((t) => String(t)).filter(Boolean);
  if (typeof tags === 'string' && tags.trim()) {
    try {
      const parsed = JSON.parse(tags);
      if (Array.isArray(parsed)) return parsed.map((t) => String(t)).filter(Boolean);
    } catch { /* comma separated */ }
    return tags.split(/[,，\n]/).map((t) => t.trim()).filter(Boolean);
  }
  return [];
}

export function parseToolList(text: string): string[] {
  const seen = new Set<string>();
  for (const part of text.split(/[\s,，、;；]+/)) {
    const name = part.trim();
    if (name) seen.add(name);
  }
  return [...seen];
}

export function runStatusMeta(status?: string | null): { label: string; type: TagType } {
  switch (status) {
    case 'success': return { label: '成功', type: 'success' };
    case 'error': return { label: '失败', type: 'danger' };
    case 'running': return { label: '运行中', type: 'warning' };
    case 'cancelled': return { label: '已取消', type: 'info' };
    case 'pending': return { label: '等待中', type: 'info' };
    case 'timeout': return { label: '超时', type: 'danger' };
    default: return { label: status || '未知', type: 'info' };
  }
}

export function approvalStatusMeta(status?: string | null): { label: string; type: TagType } {
  switch (status) {
    case 'pending': return { label: '待审批', type: 'warning' };
    case 'approved': return { label: '已批准', type: 'primary' };
    case 'rejected': return { label: '已拒绝', type: 'danger' };
    case 'expired': return { label: '已过期', type: 'info' };
    case 'cancelled': return { label: '已取消', type: 'info' };
    case 'executing': return { label: '执行中', type: 'warning' };
    case 'executed': return { label: '已执行', type: 'success' };
    case 'failed': return { label: '执行失败', type: 'danger' };
    case 'rolled_back': return { label: '已撤销', type: 'info' };
    default: return { label: status || '未知', type: 'info' };
  }
}

export function visibilityLabel(value?: string | null): string {
  switch (value) {
    case 'private': return '私有';
    case 'team': return '团队';
    case 'role': return '角色';
    case 'public': return '公开';
    default: return value || '私有';
  }
}

export function scheduleTypeLabel(value?: string | null): string {
  switch (value) {
    case 'interval': return '间隔';
    case 'daily': return '每天';
    case 'weekly': return '每周';
    default: return value || '—';
  }
}

export const WEEKDAY_OPTIONS = [
  { value: 0, label: '周一' },
  { value: 1, label: '周二' },
  { value: 2, label: '周三' },
  { value: 3, label: '周四' },
  { value: 4, label: '周五' },
  { value: 5, label: '周六' },
  { value: 6, label: '周日' },
];

export function scheduleSpecText(s: {
  intervalMinutes?: null | number;
  scheduleType?: string;
  time?: string;
  weekday?: null | number;
}): string {
  switch (s.scheduleType) {
    case 'interval': return '每 ' + (s.intervalMinutes ?? '?') + ' 分钟';
    case 'daily': return '每天 ' + (s.time || '—');
    case 'weekly': {
      const w = WEEKDAY_OPTIONS.find((o) => o.value === Number(s.weekday));
      return '每' + (w ? w.label.slice(1) : '周?') + ' ' + (s.time || '—');
    }
    default: return s.scheduleType || '—';
  }
}

/** 从 step 里取 citations：优先结构化字段，退回解析 result JSON。 */
export function citationsOfStep(step: Pick<AiRunStep, 'citations' | 'result'>): AiCitation[] {
  if (Array.isArray(step.citations) && step.citations.length) return step.citations;
  const raw = step.result;
  if (typeof raw === 'string') {
    try {
      const parsed = JSON.parse(raw);
      if (parsed && Array.isArray(parsed.citations)) return parsed.citations;
    } catch { /* ignore */ }
  } else if (raw && typeof raw === 'object' && Array.isArray((raw as Record<string, unknown>).citations)) {
    return (raw as Record<string, unknown>).citations as AiCitation[];
  }
  return Array.isArray(step.citations) ? step.citations : [];
}

export function citationLabel(c: AiCitation): string {
  if (c && typeof c === 'object') {
    return String(c.title || c.source || ('知识 #' + (c.docId ?? '')));
  }
  return String(c);
}
