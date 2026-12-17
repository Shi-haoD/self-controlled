export function fmtNum(n: any): string {
  return (Number(n) || 0).toLocaleString('zh-CN');
}

export function money(n: any): string {
  const v = Number(n) || 0;
  const digits = v >= 100 ? 2 : v >= 1 ? 3 : 4;
  return '¥' + v.toFixed(digits);
}

export function ymd(d: Date): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate());
}

export function fmtTime(t: any): string {
  if (!t) return '-';
  const d = new Date(Number(t) || t);
  if (Number.isNaN(d.getTime())) return String(t);
  const p = (n: number) => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
}

export function fmtMB(n: any): string {
  const v = Number(n) || 0;
  return v >= 1024 ? (v / 1024).toFixed(2) + ' GB' : v.toFixed(0) + ' MB';
}

export const CHART_COLORS = ['#2b6cf6', '#0e9f6e', '#f59e0b', '#e5484d', '#7c3aed'];

export const CARD_CLASS =
  'rounded-lg border bg-white p-4 dark:border-gray-700 dark:bg-gray-900';
export const BTN_ROW_CLASS = 'flex flex-wrap items-center gap-2';
