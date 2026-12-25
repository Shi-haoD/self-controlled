import { requestClient } from '#/api/request';

export interface CalDay {
  date: string;
  day: number;
  weekday: number;
  weekName: string;
  kind: 'work' | 'weekend' | 'holiday' | 'makeup';
  holidayName: string;
  isWorkday: boolean;
  isToday: boolean;
  record: {
    hours: number;
    restHours: number;
    count: number;
    projects: string[];
  };
  items: Array<{
    id: number;
    project?: string;
    content?: string;
    hours: number;
    restType?: string;
    restHours: number;
    workType?: string;
  }>;
  events: CalEvent[];
  /** 当天的完整台账列表与状态统计。 */
  ledgers?: CalLedger[];
  ledgerCount?: number;
  ledgerOpen?: number;
}

export interface CalEvent {
  id: number;
  title: string;
  color: string;
  category?: string;
  startTime?: string;
  endTime?: string;
  desc?: string;
  remindAt?: string | null;
  remindDone?: boolean;
}

export interface CalLedger {
  id: number;
  title: string;
  project?: string | null;
  category?: string | null;
  priority?: string | null;
  status?: string | null;
  source?: string | null;
  detail?: string | null;
  ownerNames?: string | null;
  createdBy?: number | null;
  canEdit?: boolean;
  /** 服务端按 已解决 / 已完成 / 关闭 / 已关闭 计算，避免前端各写一套口径。 */
  done: boolean;
}

export interface CalMonth {
  year: number;
  month: number;
  days: CalDay[];
  summary: {
    workDays: number;
    weekendDays: number;
    holidayDays: number;
    makeupDays: number;
    hours: number;
    restHours: number;
    eventCount: number;
    ledgerCount?: number;
    ledgerOpen?: number;
  };
}

export const calendarApi = {
  /** 保存假期额度（法定年假 / 公司福利假 / 调休，单位小时） */
  saveLeaves(data: { year: number; annual_hours: number; welfare_hours: number; comp_hours: number }) {
    return requestClient.put('/calendar/leaves', data);
  },

  month: (year?: number, month?: number) =>
    requestClient.get<CalMonth>('/calendar/month', {
      params: { year, month },
    }),

  createEvent: (data: Record<string, any>) =>
    requestClient.post('/calendar/events', data),

  updateEvent: (id: number, data: Record<string, any>) =>
    requestClient.put(`/calendar/events/${id}`, data),

  deleteEvent: (id: number) => requestClient.delete(`/calendar/events/${id}`),

  dueReminders: () => requestClient.get<any[]>('/calendar/reminders/due'),

  upcoming: () => requestClient.get<any[]>('/calendar/reminders/upcoming'),

  ack: (id: number) => requestClient.post(`/calendar/reminders/${id}/ack`, {}),
};
