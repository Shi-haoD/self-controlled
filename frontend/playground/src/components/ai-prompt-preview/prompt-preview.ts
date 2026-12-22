/**
 * 提示词预览（发送前确认）共用的纯函数：稳定指纹、过期判断、格式化。
 */
import type { AiChatPreview } from '#/api/ai/prompt';

/** 与 JSON.stringify 语义一致的稳定序列化（对象 key 排序），用于判断“本次请求体是否未变”。 */
export function stableStringify(value: unknown): string {
  if (value === null) return 'null';
  const type = typeof value;
  if (type === 'string' || type === 'boolean') return JSON.stringify(value);
  if (type === 'number') {
    return Number.isFinite(value as number) ? String(value) : 'null';
  }
  if (type !== 'object') return 'null';
  if (Array.isArray(value)) {
    return `[${value.map((item) => stableStringify(item)).join(',')}]`;
  }
  const record = value as Record<string, unknown>;
  const keys = Object.keys(record)
    .filter((key) => record[key] !== undefined)
    .sort();
  return `{${keys
    .map((key) => `${JSON.stringify(key)}:${stableStringify(record[key])}`)
    .join(',')}}`;
}

/** 请求体指纹：同一份请求体（字段顺序无关）得到同一个指纹。 */
export function payloadFingerprint(payload: unknown): string {
  if (payload === null || payload === undefined) return '';
  return stableStringify(payload);
}

/** 预览过期时间（毫秒时间戳）；无法判断时返回 null。 */
export function previewExpiresAtMs(preview: AiChatPreview | null | undefined): number | null {
  if (!preview) return null;
  const epoch = Number(preview.expiresAtEpoch);
  if (Number.isFinite(epoch) && epoch > 0) return epoch * 1000;
  if (preview.expiresAt) {
    const normalized = String(preview.expiresAt).replace(' ', 'T');
    const parsed = Date.parse(normalized);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

export function isPreviewExpired(
  preview: AiChatPreview | null | undefined,
  nowMs: number = Date.now(),
): boolean {
  if (!preview) return true;
  const expiresAt = previewExpiresAtMs(preview);
  return expiresAt === null ? false : nowMs >= expiresAt;
}

/** 距离过期的剩余秒数（向上取整，最小 0）。 */
export function previewSecondsLeft(
  preview: AiChatPreview | null | undefined,
  nowMs: number = Date.now(),
): number {
  const expiresAt = previewExpiresAtMs(preview);
  if (expiresAt === null) return 0;
  return Math.max(0, Math.ceil((expiresAt - nowMs) / 1000));
}

/** 人类可读的剩余时间，例如 “1 分 05 秒” / “58 秒”。 */
export function formatRemaining(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  if (safe >= 60) {
    return `${Math.floor(safe / 60)} 分 ${String(safe % 60).padStart(2, '0')} 秒`;
  }
  return `${safe} 秒`;
}

/** 粗略的数据/时间展示：把 “2026-12-22 20:35:00” 这类时间保留原样，空值显示占位符。 */
export function displayTime(value: string | null | undefined): string {
  const text = String(value ?? '').trim();
  return text || '—';
}

export const PROMPT_PREVIEW_OVERLAY_CLASS = 'sc-ai-preview-overlay';
export const PROMPT_PREVIEW_DIALOG_CLASS = 'sc-ai-preview-dialog';
