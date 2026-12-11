export type EventType = "my" | "team" | "room" | "important" | "personal";

export interface CalendarEvent {
  id: number;
  title: string;
  description: string;
  start_at: string;
  end_at: string;
  location: string;
  event_type: EventType | string;
  color: string;
  participants: string;
  send_invite: boolean;
  source: string;
  related_email_id?: number | null;
  related_oa_id?: number | null;
  created_at: string;
  updated_at: string;
}

export interface CalendarListData {
  items: CalendarEvent[];
  total: number;
  today_items: CalendarEvent[];
  upcoming_items: CalendarEvent[];
  todos: Array<{ id: number; title: string; due: string; priority: string }>;
  reminders: Array<{ id: number; title: string; time: string }>;
}

export interface CalendarCreatePayload {
  title: string;
  description?: string;
  start_at: string;
  end_at: string;
  location?: string;
  event_type?: EventType;
  color?: string;
  participants?: string;
  send_invite?: boolean;
  source?: string;
  related_email_id?: number | null;
  related_oa_id?: number | null;
  account_email?: string;
}

export type CalendarUpdatePayload = Partial<CalendarCreatePayload>;

export interface ApiResponse<T> {
  code: number;
  message: string;
  data: T;
}

/** 视频会议室；permissions 按体验角色裁剪 */
export interface VideoRoom {
  event_id?: number | null;
  title: string;
  start_at: string;
  end_at: string;
  room_name: string;
  join_url: string;
  meeting_code?: string;
  source?: string;
  joinable?: boolean;
  join_hint?: string;
  permissions?: string[];
  ice_servers?: RTCIceServer[];
}

export interface VideoRoomsData {
  day: string;
  rooms: VideoRoom[];
  permissions?: string[];
}

export interface VideoSession {
  id: number;
  title: string;
  room_name: string;
  event_id?: number | null;
  started_at: string;
  ended_at: string;
  duration_seconds: number;
  duration_label: string;
  has_recording: boolean;
  account_email?: string;
}

export interface VideoHistoryData {
  items: VideoSession[];
  total: number;
}
