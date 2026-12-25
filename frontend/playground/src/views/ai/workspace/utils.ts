import { promptApiErrorMessage } from '#/api/ai/prompt';

export function formatBytes(value?: number | null): string {
  const raw = Number(value ?? 0);
  if (!Number.isFinite(raw) || raw <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let amount = raw;
  let index = 0;
  while (amount >= 1024 && index < units.length - 1) {
    amount /= 1024;
    index += 1;
  }
  const digits = index === 0 ? 0 : amount >= 100 ? 0 : amount >= 10 ? 1 : 2;
  const text = amount
    .toFixed(digits)
    .replace(/\.0+$/, '')
    .replace(/(\.\d*[1-9])0+$/, '$1');
  return `${text} ${units[index]}`;
}

export function formatNumber(value?: number | null): string {
  const n = Number(value ?? 0);
  return Number.isFinite(n) ? n.toLocaleString('zh-CN') : '0';
}

export function percentOf(part?: number | null, total?: number | null): number {
  const numerator = Number(part ?? 0);
  const denominator = Number(total ?? 0);
  if (!Number.isFinite(numerator) || !Number.isFinite(denominator) || denominator <= 0) {
    return 0;
  }
  return Math.min(100, Math.max(0, Math.round((numerator / denominator) * 1000) / 10));
}

/** 避免把 0 或无效日期显示成 1970 年。 */
export function formatDateTime(value?: null | string): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (part: number) => String(part).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function toErrorMessage(error: unknown, fallback: string): string {
  return promptApiErrorMessage(error, fallback);
}

export function safeFilename(raw: string, fallback: string): string {
  const clean = raw.replace(/[\\/:*?"<>|\u0000-\u001f\u007f]/g, '_').trim();
  return clean || fallback;
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = filename;
  link.style.display = 'none';
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

export function artifactTitle(item: { filename?: string; title?: string }): string {
  return item.title?.trim() || item.filename?.trim() || '未命名产物';
}

export function artifactFormat(item: { filename?: string; format?: string }): string {
  const explicit = item.format?.trim();
  if (explicit) return explicit.toUpperCase();
  const ext = item.filename?.split('.').pop()?.trim();
  return ext ? ext.toUpperCase() : 'FILE';
}

const SOURCE_LABELS: Record<string, string> = {
  original: '原始生成',
  ai: 'AI 改稿',
  manual: '手动修订',
  restore: '历史回滚',
};

export function revisionSourceLabel(source?: string): string {
  return SOURCE_LABELS[String(source || '').toLowerCase()] || source || '版本';
}
