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
