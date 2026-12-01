import { useAccessStore } from '@vben/stores';

import { requestClient } from '#/api/request';

const apiBase =
  (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';

export interface PptTemplate {
  id: number;
  name: string;
  category?: string;
  cover_url?: string;
  file_url?: string;
  desc?: string;
  is_builtin?: boolean;
  slides_json?: string;
  create_time?: string;
}

export const pptApi = {
  list: () => requestClient.get<PptTemplate[]>('/biz/pptTemplates'),

  structure: (id: number) =>
    requestClient.get<any>(`/ppt/${id}/structure`, { timeout: 60_000 }),

  reanalyze: (id: number) =>
    requestClient.post<any>(`/ppt/${id}/reanalyze`, {}, { timeout: 120_000 }),

  remove: (id: number) => requestClient.delete(`/biz/pptTemplates/${id}`),

  /** 上传（multipart，走 fetch 方便带进度/自定义字段） */
  upload: async (form: FormData) => {
    const accessStore = useAccessStore();
    const resp = await fetch(`${apiBase}/ppt/upload`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${accessStore.accessToken}` },
      body: form,
    });
    const data = await resp.json();
    if (!resp.ok || data.code !== 0) {
      throw new Error(data?.message || `上传失败 ${resp.status}`);
    }
    return data.data;
  },

  /** 下载模板文件 */
  download: async (id: number, filename: string) => {
    const accessStore = useAccessStore();
    const resp = await fetch(`${apiBase}/ppt/${id}/download`, {
      headers: { Authorization: `Bearer ${accessStore.accessToken}` },
    });
    if (!resp.ok) throw new Error(`下载失败 ${resp.status}`);
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  },

  /** 数据集列表 */
  datasets: () => requestClient.get<any[]>('/dataset/list'),

  /** 数据集取数预览 */
  datasetPreview: (body: any) =>
    requestClient.post<any>('/dataset/preview', body, { timeout: 60_000 }),

  /** 按模板 + 数据集生成（异步任务） */
  genStart: (body: any) =>
    requestClient.post<{ id: string }>('/report/task/start', {
      mode: 'ppt',
      ...body,
    }),

  /** 查询生成进度 */
  genGet: (id: string) =>
    requestClient.get<any>(`/report/task/${id}`, { timeout: 30_000 }),

  /** 下载生成结果 */
  genDownload: async (url: string, filename: string) => {
    const accessStore = useAccessStore();
    const resp = await fetch(
      url.startsWith('/api') ? url : `${apiBase}${url.replace(/^\/api\/v1/, '')}`,
      { headers: { Authorization: `Bearer ${accessStore.accessToken}` } },
    );
    if (!resp.ok) throw new Error(`下载失败 ${resp.status}`);
    const blob = await resp.blob();
    const href = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = href;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(href);
  },
};
