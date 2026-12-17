import { requestClient } from '#/api/request';

export interface MonitorProc {
  pid: number;
  name: string;
  cpu: number;
  rss: number;
  memPct: number;
}

export interface MonitorSample {
  id: number;
  ts: string;
  cpu: number;
  memUsed: number;
  memTotal: number;
  swapUsed: number;
  swapTotal: number;
  load1: number;
  load5: number;
  load15: number;
  netUp: number;
  netDown: number;
  diskRead: number;
  diskWrite: number;
  diskUsed: number;
  diskTotal: number;
  cores: number;
  top: MonitorProc[];
}

export interface MonitorHost {
  hostname: string;
  kernel: string;
  arch: string;
  cpuModel: string;
  cores: number;
  uptimeSeconds: number;
  procDir: string;
}

export interface MonitorSettings {
  interval: number;
  retentionDays: number;
}

export interface MonitorOverview {
  sample: MonitorSample | null;
  host: MonitorHost;
  settings: MonitorSettings;
}

export interface MonitorHistory {
  minutes: number;
  items: MonitorSample[];
}

export const monitorApi = {
  overview: () => requestClient.get<MonitorOverview>('/v1/monitor/overview'),
  history: (minutes: number) =>
    requestClient.get<MonitorHistory>('/v1/monitor/history', { params: { minutes } }),
  saveSettings: (data: MonitorSettings) =>
    requestClient.put<MonitorSettings>('/v1/monitor/settings', data),
  clean: () => requestClient.post<{ deleted: number }>('/v1/monitor/clean'),
};
