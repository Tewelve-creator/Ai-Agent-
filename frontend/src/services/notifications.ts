import { api } from "./api";
import type { ApiResponse } from "../types/oa";

export type ServerNotification = {
  id: string;
  title: string;
  desc: string;
  body?: string;
  kind: string;
  link: string;
  flow_id?: number | null;
  read: boolean;
  time: string;
  created_at?: string | null;
};

export async function fetchNotifications(limit = 50) {
  const { data } = await api.get<ApiResponse<{ items: ServerNotification[]; unread: number }>>(
    "/notifications",
    { params: { limit } }
  );
  return data.data;
}

export async function fetchUnreadCount() {
  const { data } = await api.get<ApiResponse<{ count: number }>>("/notifications/unread");
  return data.data.count;
}

export async function markNotificationRead(id: string) {
  const numeric = id.startsWith("srv-") ? id.slice(4) : id;
  const { data } = await api.post<ApiResponse<{ ok: boolean }>>(
    `/notifications/${numeric}/read`
  );
  return data.data;
}

export async function markAllNotificationsRead() {
  const { data } = await api.post<ApiResponse<{ count: number }>>("/notifications/read-all");
  return data.data;
}
