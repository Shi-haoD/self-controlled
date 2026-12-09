import { useAccessStore } from '@vben/stores';

import { requestClient } from '#/api/request';

const apiBase =
  (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

export const reportApi = {
  dashboard: () => requestClient.get<any>('/report/dashboard'),

  holidays: (year: number) =>
    requestClient.get<any>('/report/holidays', { params: { year } }),

  analytics: (params?: Record<string, any>) =>
    requestClient.get<any>('/report/analytics', { params, timeout: 60_000 }),
  mindmap: (kind: string) =>
    requestClient.get<any>('/report/mindmap', { params: { kind } }),
  generate: (data: Record<string, any>) =>
    requestClient.post<{
      type: string;
      period: string;
      markdown: string;
      aiUsed: boolean;
      digest: any;
    }>('/report/generate', data, { timeout: 300_000 }),

  /** 企微周报（纯文本） */
  weeklyText: (data: Record<string, any>) =>
    requestClient.post<{
      content: string;
      period: string;
      done: string[];
      next: string[];
      byAI: boolean;
    }>('/report/weekly-text', data, { timeout: 180_000 }),

  /** AI 任务：带执行过程 */
  taskStart: (data: Record<string, any>) =>
    requestClient.post<{ id: string }>('/report/task/start', data, { timeout: 30_000 }),

  taskGet: (id: string) =>
    requestClient.get<{
      id: string;
      status: string;
      steps: { at: string; text: string; state: string; detail?: string }[];
      content: string;
      format: string;
      period: string;
      aiUsed: boolean;
      error: string;
      brief: any;
    }>(`/report/task/${id}`, { timeout: 30_000 }),
  /** AI 生成历史（报告 / 企微 / PPT） */
  taskHistory: (params?: Record<string, any>) =>
    requestClient.get<any>('/report/tasks/history', { params }),

  /** 默认提示词 */
  prompts: () => requestClient.get<Record<string, string>>('/report/prompts'),

  /** 导出 Word / PPT / PDF */
  exportReport: async (payload: {
    format: 'docx' | 'pdf' | 'pptx';
    template: string;
    title: string;
    markdown: string;
  }) => {
    const accessStore = useAccessStore();
    const resp = await fetch(`${apiBase}/report/export`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${accessStore.accessToken}`,
      },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) throw new Error(`导出失败 ${resp.status}`);
    const blob = await resp.blob();
    const cd = resp.headers.get('Content-Disposition') || '';
    const m = cd.match(/filename\*=UTF-8''(.+)$/);
    const name = m ? decodeURIComponent(m[1]) : `report.${payload.format}`;
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  },

  /** 下载 CSV（带 token，浏览器直接下） */
  downloadCsv: async (entity: string) => {
    const accessStore = useAccessStore();
    const resp = await fetch(`${apiBase}/report/export/${entity}`, {
      headers: { Authorization: `Bearer ${accessStore.accessToken}` },
    });
    if (!resp.ok) throw new Error(`导出失败 ${resp.status}`);
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${entity}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  },
};
