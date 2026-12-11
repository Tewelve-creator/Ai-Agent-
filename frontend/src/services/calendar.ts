import { api } from "./api";
import type {
  ApiResponse,
  CalendarCreatePayload,
  CalendarEvent,
  CalendarListData,
  CalendarUpdatePayload,
  VideoHistoryData,
  VideoRoom,
  VideoRoomsData,
  VideoSession
} from "../types/calendar";
import type { TaskResult } from "../types/task";

function withAccount(
  params: Record<string, unknown> = {},
  accountEmail?: string
): Record<string, unknown> {
  const next = { ...params };
  if (accountEmail) next.account_email = accountEmail;
  return next;
}

export async function fetchCalendarEvents(
  params: {
    start?: string;
    end?: string;
    event_type?: string[];
    keyword?: string;
  } = {},
  accountEmail?: string
) {
  const { data } = await api.get<ApiResponse<CalendarListData>>("/calendar", {
    params: withAccount(params as Record<string, unknown>, accountEmail),
    paramsSerializer: { indexes: null }
  });
  return data.data;
}

export async function createCalendarEvent(
  payload: CalendarCreatePayload,
  force = false,
  accountEmail?: string
) {
  const body = {
    ...payload,
    account_email: payload.account_email || accountEmail || ""
  };
  const { data } = await api.post<ApiResponse<CalendarEvent>>("/calendar", body, {
    params: force ? { force: true } : undefined
  });
  return data.data;
}

export async function updateCalendarEvent(id: number, payload: CalendarUpdatePayload) {
  const { data } = await api.patch<ApiResponse<CalendarEvent>>(`/calendar/${id}`, payload);
  return data.data;
}

export async function deleteCalendarEvent(id: number) {
  const { data } = await api.delete<ApiResponse<{ id: number }>>(`/calendar/${id}`);
  return data.data;
}

export async function checkCalendarConflict(
  start_at: string,
  end_at: string,
  exclude_id?: number,
  accountEmail?: string
) {
  const { data } = await api.post<
    ApiResponse<{ has_conflict: boolean; message: string; conflicts: CalendarEvent[] }>
  >("/calendar/check-conflict", null, {
    params: withAccount(
      {
        start_at,
        end_at,
        ...(exclude_id != null ? { exclude_id } : {})
      },
      accountEmail
    )
  });
  return data.data;
}

export async function suggestCalendarSlot(payload: {
  day: string;
  duration_minutes?: number;
  title_hint?: string;
  max_slots?: number;
  reschedule?: boolean;
  account_email?: string;
}) {
  const { data } = await api.post<TaskResult>("/calendar/suggest-slot", payload, {
    timeout: 120000
  });
  return data;
}

export async function aiCreateCalendar(payload: { text: string; auto_create?: boolean; base_day?: string }) {
  const { data } = await api.post<TaskResult>("/calendar/ai-create", payload, {
    timeout: 120000
  });
  return data;
}

export async function fetchVideoRooms(
  day: string,
  opts: { displayName?: string; accountEmail?: string } = {}
) {
  const { data } = await api.get<ApiResponse<VideoRoomsData>>("/calendar/video/rooms", {
    params: withAccount(
      {
        day,
        ...(opts.displayName ? { display_name: opts.displayName } : {})
      },
      opts.accountEmail
    )
  });
  return data.data;
}

export async function fetchVideoRoom(eventId: number, opts: { displayName?: string } = {}) {
  const { data } = await api.get<ApiResponse<VideoRoom>>(`/calendar/video/rooms/${eventId}`, {
    params: opts.displayName ? { display_name: opts.displayName } : undefined
  });
  return data.data;
}

export async function fetchVideoRoomByCode(meetingCode: string, opts: { displayName?: string } = {}) {
  const code = meetingCode.replace(/\D/g, "");
  const { data } = await api.get<ApiResponse<VideoRoom>>(`/calendar/video/code/${encodeURIComponent(code)}`, {
    params: opts.displayName ? { display_name: opts.displayName } : undefined
  });
  return data.data;
}

export async function createInstantVideo(payload: {
  title?: string;
  duration_minutes?: number;
  create_calendar_event?: boolean;
  account_email?: string;
  display_name?: string;
}) {
  const { data } = await api.post<ApiResponse<VideoRoom>>("/calendar/video/instant", payload);
  return data.data;
}

export async function fetchVideoHistory(limit = 30) {
  const { data } = await api.get<ApiResponse<VideoHistoryData>>("/calendar/video/history", {
    params: { limit }
  });
  return data.data;
}

export async function fetchVideoIce() {
  const { data } = await api.get<
    ApiResponse<{ ice_servers: RTCIceServer[]; turn_configured: boolean }>
  >("/calendar/video/ice");
  return data.data;
}

export async function generateVideoMinutes(payload: {
  title: string;
  duration_seconds: number;
  participants: string[];
  chat_lines: string[];
}) {
  const { data } = await api.post<
    ApiResponse<{ markdown: string; source: string; title: string }>
  >("/calendar/video/minutes", payload, { timeout: 120000 });
  return data.data;
}

export async function saveVideoSession(payload: {
  title: string;
  room_name: string;
  event_id?: number | null;
  started_at: string;
  ended_at: string;
  duration_seconds: number;
  account_email?: string;
  recording?: Blob | null;
}) {
  const form = new FormData();
  form.append("title", payload.title);
  form.append("room_name", payload.room_name);
  if (payload.event_id != null) form.append("event_id", String(payload.event_id));
  form.append("started_at", payload.started_at);
  form.append("ended_at", payload.ended_at);
  form.append("duration_seconds", String(payload.duration_seconds));
  form.append("account_email", payload.account_email || "");
  if (payload.recording && payload.recording.size > 0) {
    form.append("recording", payload.recording, "meeting.webm");
  }
  const { data } = await api.post<ApiResponse<VideoSession>>("/calendar/video/sessions", form, {
    timeout: 180000
  });
  return data.data;
}

export async function fetchVideoRecordingBlob(sessionId: number) {
  const { data } = await api.get<Blob>(`/calendar/video/sessions/${sessionId}/recording`, {
    responseType: "blob",
    timeout: 180000
  });
  return data;
}

export async function deleteVideoSession(sessionId: number) {
  const { data } = await api.delete<ApiResponse<{ id: number }>>(
    `/calendar/video/sessions/${sessionId}`
  );
  return data.data;
}
