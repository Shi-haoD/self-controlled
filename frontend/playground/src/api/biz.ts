import { useAccessStore } from '@vben/stores';
import { requestClient } from '#/api/request';

export interface ListResult<T = any> {
  total: number;
  page: number;
  pageSize: number;
  items: T[];
}

export const bizApi = {
  list: (prefix: string, entity: string, params: Record<string, any>) =>
    requestClient.get<ListResult>(`/${prefix}/${entity}`, { params }),
  detail: (prefix: string, entity: string, id: number) =>
    requestClient.get(`/${prefix}/${entity}/${id}`),
  create: (prefix: string, entity: string, data: Record<string, any>) =>
    requestClient.post(`/${prefix}/${entity}`, data),
  update: (prefix: string, entity: string, id: number, data: Record<string, any>) =>
    requestClient.put(`/${prefix}/${entity}/${id}`, data),
  remove: (prefix: string, entity: string, id: number) =>
    requestClient.delete(`/${prefix}/${entity}/${id}`),

  options: () => requestClient.get<Record<string, string[]>>('/biz/options'),

  siteContent: (key: string) =>
    requestClient.get<{ key: string; title: string; content: string; source: string; updateTime: string }>(
      `/biz/site-content/${key}`,
    ),

  statsWork: (params: Record<string, any>) =>
    requestClient.get<any>('/biz/stats/work', { params }),
  statsOverview: () => requestClient.get<any>('/biz/stats/overview'),
  statsPlan: (year: number) =>
    requestClient.get<any>('/biz/stats/plan', { params: { year } }),

  dicts: () => requestClient.get<any[]>('/biz/dicts'),
  dictItems: (code: string) =>
    requestClient.get<any[]>(`/biz/dicts/${code}/items`),
  createDict: (data: Record<string, any>) =>
    requestClient.post('/biz/dicts', data),
  deleteDict: (id: number) => requestClient.delete(`/biz/dicts/${id}`),
  createDictItem: (data: Record<string, any>) =>
    requestClient.post('/biz/dict-items', data),
  updateDictItem: (id: number, data: Record<string, any>) =>
    requestClient.put(`/biz/dict-items/${id}`, data),
  deleteDictItem: (id: number) => requestClient.delete(`/biz/dict-items/${id}`),

  menuTree: () => requestClient.get<any[]>('/admin/menus/tree'),
  resetPassword: (id: number, password: string) =>
    requestClient.post(`/admin/users/${id}/password`, { password }),

  // 权限
  permissionTree: () => requestClient.get<any[]>('/admin/permissions/tree'),
  rolePermissions: (roleId: number) =>
    requestClient.get<{ roleId: number; roleCode: string; codes: string[] }>(
      `/admin/roles/${roleId}/permissions`,
    ),
  saveRolePermissions: (roleId: number, codes: string[]) =>
    requestClient.put(`/admin/roles/${roleId}/permissions`, { codes }),

  // 系统管理关联数据
  adminOptions: () =>
    requestClient.get<{
      roles: Array<{ label: string; value: number; code: string }>;
      depts: Array<{ label: string; value: number }>;
      users: Array<{ label: string; value: number }>;
      menus: Array<{ label: string; value: number }>;
    }>('/admin/options'),
  // 日常记录附件（图片 / PDF）
  uploadDailyFile: async (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    const base = (import.meta as any).env?.VITE_GLOB_API_URL || '/api';
    let token = '';
    try {
      token = (useAccessStore() as any)?.accessToken || '';
    } catch {
      token = '';
    }
    if (!token) {
      try {
        token = localStorage.getItem('accessToken') || '';
      } catch {
        token = '';
      }
    }
    const res = await fetch(`${base}/biz/daily/upload`, {
      method: 'POST',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      body: fd,
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok || json.code !== 0) {
      throw new Error(json?.message || (res.status === 401 ? '登录已过期，请重新登录' : '上传失败'));
    }
    return json.data as { name: string; url: string; size: number; type: 'image' | 'pdf' };
  },

  deptTree: () => requestClient.get<any[]>('/admin/depts/tree'),
  roleUsers: (roleId: number) => requestClient.get<any[]>(`/admin/roles/${roleId}/users`),
  deptUsers: (deptId: number) => requestClient.get<any[]>(`/admin/depts/${deptId}/users`),
};
