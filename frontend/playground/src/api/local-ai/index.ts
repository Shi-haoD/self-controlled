import { useAccessStore } from '@vben/stores';

/**
 * 本地 AI 网关原生 API 封装。
 *
 * 浏览器只访问 self 后端自己的代理 /api/local-ai/gateway/*，
 * 由后端校验当前 self 管理员身份并注入网关的 embed token。
 * 网关返回的是裸 JSON（不是 self 的 { code, data } 结构），所以这里直接使用 fetch。
 */

function apiBase(): string {
  return (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';
}

export function localAiUrl(path: string): string {
  const p = path.startsWith('/') ? path : '/' + path;
  const base = apiBase().replace(/\/$/, '');
  // 部署环境 nginx 已配置 /api/v1/local-ai/ 直通（含 SSE 长超时），
  // 使用 /api/v1 前缀可同时兼容线上配置与仓库内通用 rewrite。
  return base + '/v1/local-ai/gateway' + p;
}

function withAuth(extra?: HeadersInit): Headers {
  const headers = new Headers(extra || {});
  const token = useAccessStore().accessToken;
  if (token) headers.set('Authorization', 'Bearer ' + token);
  return headers;
}

function errorMessage(text: string, status: number): string {
  try {
    const j = JSON.parse(text);
    return j?.error?.message || j?.error || j?.message || j?.detail || '请求失败（HTTP ' + status + '）';
  } catch {
    return text?.slice(0, 300) || '请求失败（HTTP ' + status + '）';
  }
}

export async function localAiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = withAuth(init.headers);
  const resp = await fetch(localAiUrl(path), { ...init, headers });
  if (!resp.ok) {
    const text = await resp.text().catch(() => '');
    if (resp.status === 401) {
      throw new Error('登录状态已失效，请重新登录后再试');
    }
    throw new Error(errorMessage(text, resp.status));
  }
  return resp;
}

export async function localAiGet<T = any>(path: string): Promise<T> {
  const resp = await localAiFetch(path);
  const text = await resp.text();
  if (!text) return null as T;
  return JSON.parse(text) as T;
}

export async function localAiPost<T = any>(path: string, body?: any): Promise<T> {
  const resp = await localAiFetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await resp.text();
  if (!text) return null as T;
  return JSON.parse(text) as T;
}

export async function localAiDelete<T = any>(path: string): Promise<T> {
  const resp = await localAiFetch(path, { method: 'DELETE' });
  const text = await resp.text();
  if (!text) return null as T;
  return JSON.parse(text) as T;
}

export async function localAiText(path: string): Promise<string> {
  const resp = await localAiFetch(path);
  return resp.text();
}

/** 需要鉴权的文件下载（CSV、日志等不能 window.open，带不上 token） */
export async function localAiDownload(path: string, fileName: string): Promise<void> {
  const resp = await localAiFetch(path);
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export interface LocalAiStreamOptions {
  model: string;
  messages: Array<{ role: string; content: string }>;
  temperature?: number;
  max_tokens?: number;
  signal?: AbortSignal;
  onDelta?: (delta: string) => void;
}

/** 对话流式接口：解析 OpenAI 兼容的 data: 行 */
export async function localAiChatStream(opts: LocalAiStreamOptions): Promise<string> {
  const resp = await localAiFetch('/v1/chat/completions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model: opts.model,
      messages: opts.messages,
      stream: true,
      temperature: opts.temperature,
      max_tokens: opts.max_tokens,
    }),
    signal: opts.signal,
  });
  if (!resp.body) {
    const text = await resp.text();
    return text;
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let full = '';
  const handleLine = (raw: string) => {
    const line = raw.trim();
    if (!line.startsWith('data:')) return;
    const data = line.slice(5).trim();
    if (!data || data === '[DONE]') return;
    try {
      const j = JSON.parse(data);
      if (j?.error) throw new Error(j.error.message || '模型返回错误');
      const delta = j?.choices?.[0]?.delta?.content;
      if (delta) {
        full += delta;
        opts.onDelta?.(delta);
      }
    } catch (e: any) {
      if (e?.message && !String(e.message).includes('JSON')) throw e;
    }
  };
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let i: number;
    while ((i = buffer.indexOf('\n')) >= 0) {
      handleLine(buffer.slice(0, i));
      buffer = buffer.slice(i + 1);
    }
  }
  if (buffer.trim()) handleLine(buffer);
  return full;
}

export interface LocalAiRawResult {
  status: number;
  statusText: string;
  text: string;
  ms: number;
}

/** API 测试页：可直接传任意网关路径和可选的用户密钥 */
export async function localAiRaw(
  path: string,
  options: { method?: string; body?: string; key?: string } = {},
): Promise<LocalAiRawResult> {
  const method = options.method || 'GET';
  const headers = withAuth();
  if (options.key?.trim()) headers.set('X-Gateway-Authorization', 'Bearer ' + options.key.trim());
  if (method !== 'GET' && method !== 'HEAD') headers.set('Content-Type', 'application/json');
  const started = performance.now();
  const resp = await fetch(localAiUrl(path), {
    method,
    headers,
    body: method !== 'GET' && method !== 'HEAD' && options.body?.trim() ? options.body : undefined,
  });
  const text = await resp.text();
  return {
    status: resp.status,
    statusText: resp.statusText,
    text,
    ms: Math.round(performance.now() - started),
  };
}

export interface LocalAiModelFile {
  name: string;
  sizeGB: number;
  estVRAM?: number;
  active?: boolean;
  at?: number;
}

export const localAiApi = {
  overview: () => localAiGet('/admin/api/overview'),
  me: () => localAiGet('/api/me'),
  metrics: () => localAiGet('/admin/api/metrics'),
  keys: () => localAiGet('/admin/api/keys'),
  usage: () => localAiGet('/admin/api/usage'),
  usageHourly: () => localAiGet('/admin/api/usage/hourly'),
  breakdown: (days = 7) => localAiGet('/admin/api/usage/breakdown?days=' + days),
  logs: () => localAiGet('/admin/api/logs'),
  settings: () => localAiGet('/admin/api/settings'),
  models: () => localAiGet('/admin/api/models'),
  modelJobs: () => localAiGet('/admin/api/models/jobs'),
  embed: () => localAiGet('/admin/api/embed'),
  opsStatus: () => localAiGet('/ops-api/status'),
  opsSysinfo: () => localAiGet('/ops-api/sysinfo'),
  opsSensors: () => localAiGet('/ops-api/sensors'),
  opsConfig: () => localAiGet('/ops-api/config'),
  opsParams: () => localAiGet('/ops-api/params'),
  opsModels: () => localAiGet('/ops-api/models'),
  opsLogs: (lines = 80) => localAiGet('/ops-api/logs?lines=' + lines),
  sessions: () => localAiGet('/api/sessions'),
};
