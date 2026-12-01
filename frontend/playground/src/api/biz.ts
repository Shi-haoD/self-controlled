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
  deptTree: () => requestClient.get<any[]>('/admin/depts/tree'),
  roleUsers: (roleId: number) => requestClient.get<any[]>(`/admin/roles/${roleId}/users`),
  deptUsers: (deptId: number) => requestClient.get<any[]>(`/admin/depts/${deptId}/users`),
};
