import { requestClient } from '#/api/request';

export interface ManagedHost {
  id: number;
  name: string;
  host: string;
  port: number;
  username: string;
  osType: string;
  authType: string;
  hasPassword: boolean;
  hasKey: boolean;
  remark: string;
  enabled: boolean;
  lastStatus: string;
  lastCheckAt: string | null;
  lastMessage: string;
}

export interface HostSavePayload {
  name: string;
  host: string;
  port: number;
  username: string;
  osType: string;
  authType: string;
  password?: string;
  privateKey?: string;
  remark?: string;
  enabled: boolean;
}

export interface HostMetrics {
  hostname: string;
  os: string;
  cpuPercent: number;
  cores: number;
  memTotal: number;
  memUsed: number;
  swapTotal: number;
  swapUsed: number;
  load1: number;
  load5: number;
  load15: number;
  uptimeSeconds: number;
  diskTotal: number;
  diskUsed: number;
  netDown: number;
  netUp: number;
  timestamp: string;
}

export interface HostExecResult {
  stdout: string;
  stderr: string;
  output: string;
  exitCode: number;
  durationMs: number;
  truncated: boolean;
}

export interface HostCommandLog {
  id: number;
  username: string;
  command: string;
  output: string;
  exitCode: number;
  durationMs: number;
  createdAt: string | null;
}

export const hostsApi = {
  list: () => requestClient.get<ManagedHost[]>('/v1/hosts'),
  create: (data: HostSavePayload) =>
    requestClient.post<ManagedHost>('/v1/hosts', data),
  update: (id: number, data: HostSavePayload) =>
    requestClient.put<ManagedHost>('/v1/hosts/' + id, data),
  remove: (id: number) => requestClient.delete('/v1/hosts/' + id),
  test: (id: number) =>
    requestClient.post<{ ok: boolean; message: string; latencyMs: number }>(
      '/v1/hosts/' + id + '/test',
    ),
  metrics: (id: number) =>
    requestClient.get<HostMetrics>('/v1/hosts/' + id + '/metrics'),
  exec: (id: number, command: string, timeout = 30) =>
    requestClient.post<HostExecResult>('/v1/hosts/' + id + '/exec', {
      command,
      timeout,
    }),
  logs: (id: number) =>
    requestClient.get<HostCommandLog[]>('/v1/hosts/' + id + '/logs'),
};
