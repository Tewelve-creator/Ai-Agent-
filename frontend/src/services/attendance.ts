import { api } from "./api";

export type AttendanceSettings = {
  id: string;
  name: string;
  timezone: string;
  workdays: number[];
  work_start: string;
  work_end: string;
  late_grace_minutes: number;
  early_leave_grace_minutes: number;
  punch_in_window_start: string;
  punch_in_window_end: string;
  punch_out_window_start: string;
  punch_out_window_end: string;
  max_punch_in_per_day: number;
  max_punch_out_per_day: number;
  enabled: boolean;
};

export type ShiftOut = {
  id: string;
  code: string;
  name: string;
  work_start: string;
  work_end: string;
  late_grace_minutes: number;
  early_leave_grace_minutes: number;
  punch_in_window_start: string;
  punch_in_window_end: string;
  punch_out_window_start: string;
  punch_out_window_end: string;
  enabled: boolean;
};

export type UserShiftDefault = {
  id: string;
  owner_id: string;
  shift_id: string;
  effective_from: string;
  shift_code?: string | null;
  shift_name?: string | null;
  phone?: string | null;
  is_current?: boolean;
  as_of?: string | null;
};

export type UserShiftDefaultClear = {
  owner_id: string;
  deleted: number;
  phone?: string | null;
};

export type SiteOut = {
  id: string;
  name: string;
  lat: number;
  lng: number;
  radius_m: number;
  enabled: boolean;
  created_at?: string | null;
};

export type RecordOut = {
  id: string;
  owner_id: string;
  punch_type: string;
  punched_at: string | null;
  lat: number;
  lng: number;
  distance_m: number;
  site_id: string | null;
  face_score: number | null;
  liveness_ok: boolean;
  is_late?: boolean;
  is_early_leave?: boolean;
  time_status?: string;
  shift_id?: string | null;
  client: string;
  device_info: Record<string, unknown>;
};

export type DailyOut = {
  display_id?: string;
  id?: string | null;
  owner_id: string;
  work_day: string;
  shift_id?: string | null;
  shift_code?: string | null;
  shift_name?: string | null;
  check_in_at?: string | null;
  check_out_at?: string | null;
  work_minutes?: number | null;
  late_minutes: number;
  early_leave_minutes: number;
  is_late: boolean;
  is_early_leave: boolean;
  status: string;
  calculated_at?: string | null;
};

export type MonthSummary = {
  year_month: string;
  from: string;
  to: string;
  days_recorded: number;
  complete_days: number;
  late_days: number;
  early_leave_days: number;
  work_minutes: number;
  late_minutes: number;
  early_leave_minutes: number;
};

export type MakeupOut = {
  id: string;
  owner_id: string;
  work_day: string;
  punch_type: string;
  requested_at?: string | null;
  reason: string;
  status: string;
  reviewer_id?: string | null;
  review_comment?: string;
  reviewed_at?: string | null;
  approval_backend?: string;
  created_at?: string | null;
};

export type AppealOut = {
  id: string;
  owner_id: string;
  work_day: string;
  event_id?: string | null;
  reason: string;
  status: string;
  reviewer_id?: string | null;
  review_comment?: string;
  reviewed_at?: string | null;
  created_at?: string | null;
};

export type EventOut = {
  id: string;
  owner_id: string;
  event_type: string;
  punch_type?: string;
  created_at?: string | null;
  detail?: Record<string, unknown>;
};

export type AuditOut = {
  id: string;
  owner_id: string;
  action: string;
  outcome: string;
  reason_code?: string;
  reason_message?: string;
  created_at?: string | null;
};

export type MonthlyReport = {
  kind?: string;
  year_month: string;
  from?: string;
  to?: string;
  scope?: string;
  total_rows?: number;
  complete_days?: number;
  late_days?: number;
  early_leave_days?: number;
  absent_days?: number;
  work_minutes?: number;
  late_rate?: number;
  complete_rate?: number;
  rows?: DailyOut[];
};

export async function fetchTodayRecords(): Promise<RecordOut[]> {
  const res = await api.get("/attendance/records", {
    params: { today_only: true, scope: "self", limit: 100 }
  });
  return (res.data?.data ?? []) as RecordOut[];
}

export async function fetchAttendanceSettings(): Promise<AttendanceSettings> {
  const res = await api.get("/attendance/settings");
  return res.data?.data as AttendanceSettings;
}

export async function updateAttendanceSettings(patch: Partial<AttendanceSettings>) {
  const res = await api.put("/attendance/settings", patch);
  return res.data?.data as AttendanceSettings;
}

export async function fetchShifts(): Promise<ShiftOut[]> {
  const res = await api.get("/attendance/shifts");
  return (res.data?.data ?? []) as ShiftOut[];
}

export async function updateShift(id: string, patch: Partial<ShiftOut>) {
  const res = await api.put(`/attendance/shifts/${id}`, patch);
  return res.data?.data as ShiftOut;
}

export async function fetchUserShiftDefaults(
  limit = 100,
  opts?: { mode?: "current" | "history"; as_of?: string }
): Promise<UserShiftDefault[]> {
  const res = await api.get("/attendance/shift-defaults", {
    params: { limit, mode: opts?.mode ?? "current", as_of: opts?.as_of }
  });
  return (res.data?.data ?? []) as UserShiftDefault[];
}

export async function setUserShiftDefault(body: {
  phone: string;
  shift_id: string;
  effective_from?: string;
}): Promise<UserShiftDefault> {
  const res = await api.put("/attendance/shift-default", body);
  return res.data?.data as UserShiftDefault;
}

export async function clearUserShiftDefault(body: {
  phone?: string;
  owner_id?: string;
}): Promise<UserShiftDefaultClear> {
  const res = await api.delete("/attendance/shift-default", {
    params: { phone: body.phone, owner_id: body.owner_id }
  });
  return res.data?.data as UserShiftDefaultClear;
}

export async function fetchSites(): Promise<SiteOut[]> {
  const res = await api.get("/attendance/sites");
  return (res.data?.data ?? []) as SiteOut[];
}

export async function createSite(body: {
  name: string;
  lat: number;
  lng: number;
  radius_m?: number;
}) {
  const res = await api.post("/attendance/sites", body);
  return res.data?.data as SiteOut;
}

export async function updateSite(id: string, patch: Partial<SiteOut>) {
  const res = await api.put(`/attendance/sites/${id}`, patch);
  return res.data?.data as SiteOut;
}

export async function fetchAttendanceSummary(month?: string) {
  const res = await api.get("/attendance/summary", {
    params: month ? { month } : undefined
  });
  return res.data?.data as { today: DailyOut; month: MonthSummary };
}

export async function fetchDailyList(params?: { from?: string; to?: string; scope?: string }) {
  const res = await api.get("/attendance/daily", {
    params: {
      from: params?.from,
      to: params?.to,
      scope: params?.scope || "self",
      limit: 100
    }
  });
  return (res.data?.data ?? []) as DailyOut[];
}

export async function fetchMakeupList(params?: { scope?: string; status?: string }) {
  const res = await api.get("/attendance/makeup", {
    params: { scope: params?.scope || "self", status: params?.status }
  });
  return (res.data?.data ?? []) as MakeupOut[];
}

export async function createMakeup(body: {
  work_day: string;
  punch_type: string;
  reason: string;
  punch_time?: string;
}) {
  const res = await api.post("/attendance/makeup", body);
  return res.data?.data as MakeupOut;
}

export async function reviewMakeup(
  id: string,
  body: { approve: boolean; comment?: string }
) {
  const res = await api.post(`/attendance/makeup/${id}/review`, body);
  return res.data?.data as MakeupOut;
}

export async function deleteMakeup(id: string) {
  const res = await api.delete(`/attendance/makeup/${id}`);
  return res.data?.data as { id: string; deleted: boolean };
}

export async function fetchAppeals(params?: { scope?: string; status?: string }) {
  const res = await api.get("/attendance/appeals", {
    params: { scope: params?.scope || "self", status: params?.status }
  });
  return (res.data?.data ?? []) as AppealOut[];
}

export async function createAppeal(body: { work_day: string; reason: string }) {
  const res = await api.post("/attendance/appeals", body);
  return res.data?.data as AppealOut;
}

export async function reviewAppeal(
  id: string,
  body: { approve: boolean; comment?: string }
) {
  const res = await api.post(`/attendance/appeals/${id}/review`, body);
  return res.data?.data as AppealOut;
}

export async function fetchMonthlyReport(params?: { month?: string; scope?: string }) {
  const res = await api.get("/attendance/report/monthly", {
    params: { month: params?.month, scope: params?.scope || "team" }
  });
  return (res.data?.data ?? {}) as MonthlyReport;
}

export type TeamTodayItem = {
  owner_id?: string;
  display_id?: string;
  phone_tail: string;
  check_in?: string | null;
  check_out?: string | null;
  check_in_status?: string | null;
  check_out_status?: string | null;
  check_in_source?: string | null;
  check_out_source?: string | null;
  is_late?: boolean;
  is_early_leave?: boolean;
  late_minutes?: number;
  early_leave_minutes?: number;
  work_minutes?: number | null;
  status: string;
  shift_name?: string | null;
};

export type TeamTodayRoster = {
  work_day: string;
  department?: { id: string; name: string; code: string } | null;
  hint?: string | null;
  total: number;
  late_count: number;
  early_leave_count: number;
  absent_count: number;
  complete_count: number;
  pending_count?: number;
  items: TeamTodayItem[];
};

export async function fetchTeamToday(params?: {
  day?: string;
  department_id?: string;
}): Promise<TeamTodayRoster> {
  const res = await api.get("/attendance/team/today", {
    params: { day: params?.day, department_id: params?.department_id }
  });
  return (res.data?.data ?? { work_day: "", total: 0, items: [] }) as TeamTodayRoster;
}

export function monthlyExportUrl(params?: { month?: string; scope?: string; fmt?: string }) {
  const q = new URLSearchParams();
  if (params?.month) q.set("month", params.month);
  q.set("scope", params?.scope || "team");
  q.set("fmt", params?.fmt || "csv");
  return `/api/v1/attendance/report/export?${q.toString()}`;
}

export async function downloadMonthlyExport(params?: {
  month?: string;
  scope?: string;
  fmt?: string;
}) {
  const res = await api.get("/attendance/report/export", {
    params: {
      month: params?.month,
      scope: params?.scope || "team",
      fmt: params?.fmt || "csv"
    },
    responseType: "blob"
  });
  const fmt = params?.fmt || "csv";
  const blob = new Blob([res.data]);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `attendance_monthly.${fmt === "xlsx" ? "xlsx" : "csv"}`;
  a.click();
  URL.revokeObjectURL(url);
}

export async function fetchEvents(params?: { scope?: string; limit?: number }) {
  const res = await api.get("/attendance/events", {
    params: { scope: params?.scope || "self", limit: params?.limit || 50 }
  });
  return (res.data?.data ?? []) as EventOut[];
}

export async function fetchAudit(params?: { scope?: string; limit?: number }) {
  const res = await api.get("/attendance/audit", {
    params: { scope: params?.scope || "self", limit: params?.limit || 50 }
  });
  return (res.data?.data ?? []) as AuditOut[];
}

export async function fetchTodayStatus() {
  const res = await api.get("/attendance/today");
  return res.data?.data as {
    work_day?: string;
    check_in: string | null;
    check_out: string | null;
    check_in_status?: string | null;
    check_out_status?: string | null;
    is_late?: boolean;
    is_early_leave?: boolean;
    late_minutes?: number;
    early_leave_minutes?: number;
    shift_name?: string | null;
    status?: string;
    rules?: AttendanceSettings;
    demo: boolean;
  };
}
