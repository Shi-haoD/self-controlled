import { requestClient } from '#/api/request';

export interface ScreenWidget {
  id: string;
  type: 'kpi' | 'bar' | 'line' | 'pie' | 'table' | 'text' | 'progress';
  title: string;
  x: number;
  y: number;
  w: number;
  h: number;
  conn_id?: number | null;
  sql?: string;
  unit?: string;
  color?: string;
  fontSize?: number;
  limit?: number;
  /** 图表：维度列下标 / 指标列下标 */
  dimIndex?: number;
  valIndex?: number;
  /** 表格展示行数 */
  pageSize?: number;
  sqlError?: string;
}

export interface ScreenSpec {
  widgets: ScreenWidget[];
  background?: string;
  theme?: 'dark' | 'light';
  params?: Array<{ key: string; label: string; type: 'text' | 'date' }>;
}

export interface ScreenRow {
  id: number;
  name: string;
  kind: 'screen' | 'report';
  conn_id?: number | null;
  spec: ScreenSpec;
  width: number;
  height: number;
  status: number;
  sort_order: number;
  menu_id?: number | null;
  remark?: string;
  update_time?: string;
}

export const screenApi = {
  list: (kind: 'screen' | 'report') =>
    requestClient.get<ScreenRow[]>('/custom/screens', { params: { kind } }),

  detail: (id: number) => requestClient.get<ScreenRow>(`/custom/screens/${id}`),

  create: (data: Partial<ScreenRow>) => requestClient.post<ScreenRow>('/custom/screens', data),

  update: (id: number, data: Partial<ScreenRow>) =>
    requestClient.put<ScreenRow>(`/custom/screens/${id}`, data),

  remove: (id: number) => requestClient.delete(`/custom/screens/${id}`),

  runSql: (data: { conn_id: number | null | undefined; sql: string; limit?: number }) =>
    requestClient.post<any>('/custom/screens/run', data, { timeout: 60_000 }),

  preview: (id: number, params?: Record<string, any>) =>
    requestClient.post<any>(`/custom/screens/${id}/preview`, { params: params || {} }, { timeout: 120_000 }),

  parents: () => requestClient.get<any[]>('/custom/screens/menus/parents'),

  mount: (id: number, data: { pid?: number | null; title?: string; icon?: string; sort_order?: number }) =>
    requestClient.post<any>(`/custom/screens/${id}/mount`, data),

  unmount: (id: number) => requestClient.delete(`/custom/screens/${id}/mount`),
};
