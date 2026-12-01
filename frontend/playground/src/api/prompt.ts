import { requestClient } from '#/api/request';

export interface PromptItem {
  key: string;
  name: string;
  desc: string;
  content: string;
  default: string;
  custom: boolean;
  updateTime?: string | null;
}

export const promptApi = {
  list(): Promise<PromptItem[]> {
    return requestClient.get('/prompt/list');
  },
  save(key: string, content: string) {
    return requestClient.put(`/prompt/${key}`, { content });
  },
  reset(key: string) {
    return requestClient.post(`/prompt/${key}/reset`);
  },
};
