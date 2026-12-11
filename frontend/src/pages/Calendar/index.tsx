import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import {
  Button,
  Calendar,
  Checkbox,
  DatePicker,
  Drawer,
  Input,
  Modal,
  Progress,
  Select,
  Spin,
  Tag,
  message,
  Alert
} from "antd";
import type { CalendarProps } from "antd";
import {
  ClockCircleOutlined,
  DeleteOutlined,
  DownOutlined,
  PlusOutlined,
  SearchOutlined,
  ThunderboltOutlined,
  UnorderedListOutlined,
  VideoCameraOutlined,
  WarningOutlined
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { InputRef } from "antd/es/input";
import dayjs, { type Dayjs } from "dayjs";
import {
  checkCalendarConflict,
  createCalendarEvent,
  deleteCalendarEvent,
  fetchCalendarEvents,
  suggestCalendarSlot,
  aiCreateCalendar,
  updateCalendarEvent
} from "../../services/calendar";
import { fetchOAFlows } from "../../services/oa";
import type { CalendarEvent, EventType } from "../../types/calendar";
import { toLocalISO } from "../../utils/datetime";
import { useSearchParams } from "react-router-dom";
import { useAuthStore } from "../../stores/auth";
import VideoMeetingPanel, {
  isMeetingJoinable,
  meetingJoinHint
} from "./components/VideoMeetingPanel";

/** 周一为一周起始（协作文档日程周视图） */
function weekStartOf(d: Dayjs) {
  return d.startOf("day").subtract((d.day() + 6) % 7, "day");
}

/** 与邮件 AI 面板一致：调用中假进度到 90%，结束冲到 100% */
function useFakeProgress(pending: boolean) {
  const [progress, setProgress] = useState(0);

  useEffect(() => {
    if (!pending) return;
    setProgress(8);
    const timer = window.setInterval(() => {
      setProgress((p) => Math.min(p + 4 + Math.random() * 8, 90));
    }, 320);
    return () => window.clearInterval(timer);
  }, [pending]);

  useEffect(() => {
    if (pending || progress < 100) return;
    const t = window.setTimeout(() => setProgress(0), 900);
    return () => window.clearTimeout(t);
  }, [pending, progress]);

  return [progress, setProgress] as const;
}

function aiProgressLabel(progress: number, tab: "suggest" | "conflict" | "nlp" | "drafts") {
  const labels =
    tab === "suggest"
      ? (["扫描空闲时段…", "评估冲突风险…", "生成推荐说明…", "排期完成"] as const)
      : tab === "conflict"
        ? (["读取当日日程…", "比对重叠区间…", "汇总冲突结果…", "检测完成"] as const)
        : (["解析自然语言…", "抽取会议要素…", "生成日程草稿…", "解析完成"] as const);
  if (progress >= 100) return labels[3];
  if (progress < 28) return labels[0];
  if (progress < 58) return labels[1];
  return labels[2];
}

async function confirmIfConflict(
  startAt: string,
  endAt: string,
  excludeId?: number,
  accountEmail?: string
): Promise<boolean> {
  const conflict = await checkCalendarConflict(startAt, endAt, excludeId, accountEmail);
  if (!conflict.has_conflict) return true;
  const names = (conflict.conflicts || [])
    .map((c) => `「${c.title}」${fmtRange(c.start_at, c.end_at)}`)
    .filter(Boolean);
  return new Promise((resolve) => {
    Modal.confirm({
      title: "该时段已有日程",
      content: (
        <div className="space-y-2">
          <div>{conflict.message}，与以下日程时间重叠：</div>
          <ul className="m-0 pl-4 text-[13px] text-slate-600 leading-6">
            {names.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
          <div>仍要保存吗？</div>
        </div>
      ),
      okText: "继续",
      cancelText: "取消",
      onOk: () => resolve(true),
      onCancel: () => resolve(false)
    });
  });
}

const CN_MONTHS = [
  "一月",
  "二月",
  "三月",
  "四月",
  "五月",
  "六月",
  "七月",
  "八月",
  "九月",
  "十月",
  "十一月",
  "十二月",
];

const FILTERS: Array<{ key: EventType; label: string; color: string }> = [
  { key: "my", label: "我的日程", color: "#246BFE" },
  { key: "team", label: "团队日程", color: "#F59E0B" },
  { key: "room", label: "会议室", color: "#22C55E" },
  { key: "important", label: "重要事项", color: "#EF4444" },
  { key: "personal", label: "个人日历", color: "#64748B" }
];

function fmtTime(iso: string) {
  return dayjs(iso).format("HH:mm");
}

function fmtRange(start: string | Dayjs, end: string | Dayjs) {
  const s = dayjs(start);
  const e = dayjs(end);
  if (s.isSame(e, "day")) return `${s.format("HH:mm")} – ${e.format("HH:mm")}`;
  return `${s.format("MM-DD HH:mm")} – ${e.format("MM-DD HH:mm")}`;
}

/** WakeUp 课表风格周视图：展示时段与每小时高度 */
const WEEK_VIEW_START_H = 8;
const WEEK_VIEW_END_H = 21;
const WEEK_HOUR_PX = 46;
const WEEK_HOURS = Array.from(
  { length: WEEK_VIEW_END_H - WEEK_VIEW_START_H },
  (_, i) => WEEK_VIEW_START_H + i
);

function hexToRgba(color: string, alpha: number) {
  const raw = (color || "#246BFE").trim();
  const m = raw.match(/^#?([0-9a-f]{6})$/i);
  if (!m) return `rgba(36, 107, 254, ${alpha})`;
  const n = parseInt(m[1], 16);
  const r = (n >> 16) & 255;
  const g = (n >> 8) & 255;
  const b = n & 255;
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function weekEventBlockStyle(event: CalendarEvent, day: Dayjs): CSSProperties {
  const start = dayjs(event.start_at);
  const end = dayjs(event.end_at);
  const gridStart = day.hour(WEEK_VIEW_START_H).minute(0).second(0).millisecond(0);
  const gridEnd = day.hour(WEEK_VIEW_END_H).minute(0).second(0).millisecond(0);
  const clampedStart = start.isBefore(gridStart) ? gridStart : start;
  const clampedEnd = end.isAfter(gridEnd) ? gridEnd : end.isBefore(clampedStart) ? clampedStart : end;
  const topMin = Math.max(0, clampedStart.diff(gridStart, "minute"));
  const durMin = Math.max(20, clampedEnd.diff(clampedStart, "minute"));
  const color = event.color || "#246BFE";
  return {
    top: (topMin / 60) * WEEK_HOUR_PX,
    height: (durMin / 60) * WEEK_HOUR_PX,
    background: hexToRgba(color, 0.22),
    borderColor: hexToRgba(color, 0.55),
    color
  };
}

type ConflictPair = {
  a: CalendarEvent;
  b: CalendarEvent;
  overlapStart: Dayjs;
  overlapEnd: Dayjs;
};

type ConflictReport = {
  dayLabel: string;
  events: CalendarEvent[];
  pairs: ConflictPair[];
};

/** 找出同一天内两两时间重叠的日程 */
function findDayOverlapPairs(events: CalendarEvent[], day: Dayjs): ConflictReport {
  const dayStart = day.startOf("day");
  const dayEnd = day.endOf("day");
  const dayEvents = events
    .filter((e) => {
      const s = dayjs(e.start_at);
      const eEnd = dayjs(e.end_at);
      return eEnd.isAfter(dayStart) && s.isBefore(dayEnd);
    })
    .sort((x, y) => dayjs(x.start_at).valueOf() - dayjs(y.start_at).valueOf());

  const pairs: ConflictPair[] = [];
  for (let i = 0; i < dayEvents.length; i += 1) {
    for (let j = i + 1; j < dayEvents.length; j += 1) {
      const a = dayEvents[i];
      const b = dayEvents[j];
      const overlapStart = dayjs(
        Math.max(dayjs(a.start_at).valueOf(), dayjs(b.start_at).valueOf())
      );
      const overlapEnd = dayjs(Math.min(dayjs(a.end_at).valueOf(), dayjs(b.end_at).valueOf()));
      if (overlapStart.isBefore(overlapEnd)) {
        pairs.push({ a, b, overlapStart, overlapEnd });
      }
    }
  }
  return {
    dayLabel: day.format("YYYY年M月D日"),
    events: dayEvents,
    pairs
  };
}

function slotOnDay(day: Dayjs, hour: number, minute = 0) {
  return day.hour(hour).minute(minute).second(0).millisecond(0);
}

/** 把当日全部日程排成互不重叠的连续时段（09:00–18:00，午休 12–13 跳过） */
function buildNonOverlapPack(day: Dayjs, events: CalendarEvent[]) {
  const workStart = slotOnDay(day, 9);
  const workEnd = slotOnDay(day, 18);
  const lunchStart = slotOnDay(day, 12);
  const lunchEnd = slotOnDay(day, 13);
  const availableMin = 8 * 60; // 9–12 + 13–18
  const rawDurations = events.map((e) =>
    Math.max(15, dayjs(e.end_at).diff(dayjs(e.start_at), "minute") || 60)
  );
  const total = rawDurations.reduce((s, n) => s + n, 0);
  const scale = total > availableMin ? availableMin / total : 1;

  let cursor = workStart;
  const plan: Array<{ event: CalendarEvent; start: Dayjs; end: Dayjs }> = [];

  for (let i = 0; i < events.length; i += 1) {
    if (!cursor.isBefore(workEnd)) break;
    if (!cursor.isBefore(lunchStart) && cursor.isBefore(lunchEnd)) {
      cursor = lunchEnd;
    }
    let durationMin = Math.max(15, Math.round(rawDurations[i] * scale));
    let end = cursor.add(durationMin, "minute");
    if (!end.isBefore(lunchStart) && cursor.isBefore(lunchStart)) {
      // 跨午休：上午放到 lunchStart 前结束，不够则整段挪到下午
      if (lunchStart.diff(cursor, "minute") >= 15) {
        end = lunchStart;
        durationMin = end.diff(cursor, "minute");
      } else {
        cursor = lunchEnd;
        end = cursor.add(durationMin, "minute");
      }
    }
    if (end.isAfter(workEnd)) {
      durationMin = Math.max(15, workEnd.diff(cursor, "minute"));
      end = cursor.add(durationMin, "minute");
      if (!end.isAfter(cursor)) break;
    }
    plan.push({ event: events[i], start: cursor, end });
    cursor = end;
  }
  return plan;
}

export default function CalendarPage() {
  // 手机号登录后 email 为空，用 phone 作为账号标识，否则列表查询不会发起
  const accountEmail = useAuthStore((s) => s.user?.email?.trim() || s.user?.phone?.trim()) || "";
  const displayName =
    useAuthStore((s) => {
      const u = s.user;
      if (!u) return "用户";
      const role = (u.roleLabel || "员工").trim();
      const who =
        u.name?.trim() && !/^用户\d{4}$/.test(u.name.trim())
          ? u.name.trim()
          : u.phone?.trim()
            ? `尾号${u.phone.slice(-4)}`
            : "";
      return who ? `${role} · ${who}` : role;
    }) || "用户";
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const titleInputRef = useRef<InputRef>(null);
  const initialDay = useMemo(() => {
    const q = searchParams.get("day");
    const parsed = q ? dayjs(q) : dayjs();
    return parsed.isValid() ? parsed : dayjs();
  }, [searchParams]);
  const [month, setMonth] = useState<Dayjs>(initialDay.startOf("month"));
  const [selectedDay, setSelectedDay] = useState<Dayjs>(initialDay);
  const [viewMode, setViewMode] = useState<"month" | "week">("month");
  const [filters, setFilters] = useState<EventType[]>(["my", "team", "room", "important", "personal"]);
  const [keyword, setKeyword] = useState("");
  const [debouncedKeyword, setDebouncedKeyword] = useState("");
  const [listOpen, setListOpen] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [editing, setEditing] = useState<CalendarEvent | null>(null);
  const [editForm, setEditForm] = useState({
    title: "",
    start_at: dayjs(),
    end_at: dayjs().add(1, "hour"),
    participants: "",
    location: "",
    send_invite: false,
    related_oa_id: undefined as number | undefined
  });
  const [aiTab, setAiTab] = useState<"suggest" | "conflict" | "nlp" | "drafts">("suggest");
  const [rightTab, setRightTab] = useState<"ai" | "video">("ai");
  const [pendingJoinEventId, setPendingJoinEventId] = useState<number | null>(null);
  const [pendingJoinCode, setPendingJoinCode] = useState<string | null>(null);
  const [aiText, setAiText] = useState("明天下午三点和张伟开会");
  const [aiResult, setAiResult] = useState("");
  const [aiBusy, setAiBusy] = useState(false);
  const [aiProgress, setAiProgress] = useFakeProgress(aiBusy);
  const aiPanelRef = useRef<HTMLDivElement | null>(null);
  const [suggestedSlots, setSuggestedSlots] = useState<
    Array<{ start_at: string; end_at: string; score?: number; reason?: string }>
  >([]);
  const [conflictReport, setConflictReport] = useState<ConflictReport | null>(null);
  const [form, setForm] = useState({
    title: "",
    start_at: slotOnDay(dayjs(), 9),
    end_at: slotOnDay(dayjs(), 10),
    participants: "",
    location: "A301会议室",
    send_invite: true,
    related_oa_id: undefined as number | undefined
  });

  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedKeyword(keyword.trim()), 300);
    return () => window.clearTimeout(t);
  }, [keyword]);

  useEffect(() => {
    const q = searchParams.get("day");
    if (!q) return;
    const parsed = dayjs(q);
    if (!parsed.isValid()) return;
    setSelectedDay(parsed);
    setMonth(parsed.startOf("month"));
  }, [searchParams]);

  useEffect(() => {
    const code = (searchParams.get("code") || "").replace(/\D/g, "");
    if (!code) return;
    setRightTab("video");
    setPendingJoinCode((prev) => prev || code);
  }, [searchParams]);

  useEffect(() => {
    setForm((f) => ({
      ...f,
      start_at: slotOnDay(selectedDay, f.start_at.hour(), f.start_at.minute()),
      end_at: slotOnDay(selectedDay, f.end_at.hour(), f.end_at.minute())
    }));
  }, [selectedDay]);

  const weekStart = useMemo(() => weekStartOf(selectedDay), [selectedDay]);
  const weekDays = useMemo(
    () => Array.from({ length: 7 }, (_, i) => weekStart.add(i, "day")),
    [weekStart]
  );
  const rangeStart = toLocalISO(
    viewMode === "week" ? weekStart : month.startOf("month")
  );
  const rangeEnd = toLocalISO(
    viewMode === "week"
      ? weekStart.add(6, "day").hour(23).minute(59).second(59)
      : month.endOf("month").hour(23).minute(59).second(59)
  );

  const listQuery = useQuery({
    queryKey: ["calendar", accountEmail, rangeStart, rangeEnd, filters.join(","), debouncedKeyword],
    queryFn: () =>
      fetchCalendarEvents({
        start: rangeStart,
        end: rangeEnd,
        event_type: filters,
        keyword: debouncedKeyword || undefined
      }, accountEmail),
    enabled: Boolean(accountEmail)
  });

  const oaQuery = useQuery({
    queryKey: ["oa-for-calendar", accountEmail],
    queryFn: () => fetchOAFlows({ page: 1, page_size: 50, account_email: accountEmail }),
    enabled: Boolean(accountEmail)
  });
  const oaOptions = (oaQuery.data?.items || []).map((f) => ({
    value: f.id,
    label: `#${f.id} ${f.title}`
  }));

  const createMutation = useMutation({
    mutationFn: ({
      payload,
      force
    }: {
      payload: Parameters<typeof createCalendarEvent>[0];
      force?: boolean;
    }) => createCalendarEvent({ ...payload, account_email: accountEmail }, Boolean(force), accountEmail),
    onSuccess: async (created) => {
      const withInvite = created.send_invite;
      message.success(
        withInvite
          ? `日程已创建并发送邀请：${created.title}`
          : `日程已保存为草稿：${created.title}`
      );
      const createdDay = dayjs(created.start_at);
      setSelectedDay(createdDay);
      setMonth(createdDay.startOf("month"));
      setSearchParams({ day: createdDay.format("YYYY-MM-DD") });
      setForm((f) => ({ ...f, title: "", participants: "", related_oa_id: undefined }));
      setCreateOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["calendar"] });
      if (withInvite) {
        await queryClient.invalidateQueries({ queryKey: ["emails"] });
      }
    },
    onError: (err: unknown) => {
      const axiosErr = err as { response?: { data?: { detail?: string } }; message?: string };
      const detail = axiosErr.response?.data?.detail;
      message.error(typeof detail === "string" ? `创建失败：${detail}` : "创建失败，请检查时间与后端服务");
    }
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: Parameters<typeof updateCalendarEvent>[1] }) =>
      updateCalendarEvent(id, payload),
    onSuccess: async () => {
      message.success("日程已更新");
      setEditing(null);
      await queryClient.invalidateQueries({ queryKey: ["calendar"] });
    },
    onError: () => message.error("更新失败")
  });

  const deleteMutation = useMutation({
    mutationFn: deleteCalendarEvent,
    onSuccess: async () => {
      message.success("日程已删除");
      setEditing(null);
      await queryClient.invalidateQueries({ queryKey: ["calendar"] });
    },
    onError: () => message.error("删除失败")
  });

  const items = listQuery.data?.items ?? [];
  const draftItems = useMemo(() => items.filter((e) => !e.send_invite), [items]);
  const dayItems = useMemo(
    () =>
      items
        .filter((e) => dayjs(e.start_at).isSame(selectedDay, "day"))
        .sort((a, b) => dayjs(a.start_at).valueOf() - dayjs(b.start_at).valueOf()),
    [items, selectedDay]
  );
  const upcomingSide = useMemo(
    () => (listQuery.data?.upcoming_items || []).slice(0, 3),
    [listQuery.data?.upcoming_items]
  );
  const todoSide = useMemo(() => {
    const upcomingIds = new Set(upcomingSide.map((e) => e.id));
    const rest = (listQuery.data?.todos || []).filter((t) => !upcomingIds.has(t.id));
    // 去重后若为空，不再重复展示即将开始里的同一批
    return rest.slice(0, 5);
  }, [listQuery.data?.todos, upcomingSide]);
  const agendaGroups = useMemo(() => {
    const map = new Map<string, CalendarEvent[]>();
    for (const e of dayItems) {
      const key = dayjs(e.start_at).format("HH:mm");
      const arr = map.get(key) || [];
      arr.push(e);
      map.set(key, arr);
    }
    return Array.from(map.entries());
  }, [dayItems]);
  const [expandedAgendaSlots, setExpandedAgendaSlots] = useState<Record<string, boolean>>({});
  const [agendaExpanded, setAgendaExpanded] = useState(false);

  useEffect(() => {
    setExpandedAgendaSlots({});
    setAgendaExpanded(false);
  }, [selectedDay]);

  const openEvent = (e: CalendarEvent) => {
    setEditing(e);
    setEditForm({
      title: e.title,
      start_at: dayjs(e.start_at),
      end_at: dayjs(e.end_at),
      participants: e.participants || "",
      location: e.location || "",
      send_invite: e.send_invite,
      related_oa_id: e.related_oa_id ?? undefined
    });
  };

  const openCreateModal = () => {
    setCreateOpen(true);
    window.setTimeout(() => titleInputRef.current?.focus(), 200);
  };

  const jumpToEvent = (e: CalendarEvent) => {
    const d = dayjs(e.start_at);
    setSelectedDay(d);
    setMonth(d.startOf("month"));
    setSearchParams({ day: d.format("YYYY-MM-DD") });
    setListOpen(false);
    openEvent(e);
  };

  const eventsByDay = useMemo(() => {
    const map = new Map<string, CalendarEvent[]>();
    for (const e of items) {
      const key = dayjs(e.start_at).format("YYYY-MM-DD");
      const arr = map.get(key) || [];
      arr.push(e);
      map.set(key, arr);
    }
    return map;
  }, [items]);

  const focusAiPanel = (tab: "suggest" | "conflict" | "nlp" | "drafts") => {
    setRightTab("ai");
    setAiTab(tab);
    requestAnimationFrame(() => {
      aiPanelRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  };

  const joinVideoMeeting = (eventId: number, startAt?: string, endAt?: string) => {
    if (startAt && endAt && !isMeetingJoinable(startAt, endAt)) {
      message.warning(meetingJoinHint(startAt, endAt));
      return;
    }
    setRightTab("video");
    setPendingJoinEventId(eventId);
    requestAnimationFrame(() => {
      aiPanelRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  };

  const runSuggest = async () => {
    focusAiPanel("suggest");
    setAiBusy(true);
    setAiResult("正在调用 AI 智能排期…");
    try {
      const dayEvents = findDayOverlapPairs(items, selectedDay).events;
      const willReschedule = dayEvents.length > 0;
      const hint = (form.title || dayEvents[0]?.title || "会议").slice(0, 40);

      const res = await suggestCalendarSlot({
        day: toLocalISO(selectedDay.startOf("day")),
        duration_minutes: 60,
        title_hint: hint,
        max_slots: Math.min(20, Math.max(8, dayEvents.length || 3)),
        reschedule: willReschedule,
        account_email: accountEmail
      });
      const output = (res.output || {}) as {
        slots?: Array<{ start_at: string; end_at: string; score?: number; reason?: string }>;
        explanation?: string;
        mode?: string;
      };
      // 优先高分展示推荐卡；真正写入用「全量互不重叠」打包，避免只挪一部分导致冲突更多
      const slots = [...(output.slots || [])].sort(
        (a, b) => Number(b.score || 0) - Number(a.score || 0) || a.start_at.localeCompare(b.start_at)
      );
      setSuggestedSlots(slots);

      // 当日已有日程：全部重排为互不重叠
      if (willReschedule) {
        const plan = buildNonOverlapPack(selectedDay, dayEvents);
        if (!plan.length) {
          setAiResult("未找到可排空档（工作时段不足以放下全部日程）");
          setAiProgress(100);
          message.warning("未找到可排空档");
          return;
        }

        const leftOut = dayEvents.length - plan.length;
        const preview = plan
          .map(
            (p) =>
              `「${p.event.title.slice(0, 18)}${p.event.title.length > 18 ? "…" : ""}」→ ${p.start.format("HH:mm")}–${p.end.format("HH:mm")}`
          )
          .join("\n");

        const ok = await new Promise<boolean>((resolve) => {
          let settled = false;
          const finish = (v: boolean) => {
            if (settled) return;
            settled = true;
            resolve(v);
          };
          Modal.confirm({
            title: "确认 AI 智能排期",
            width: 440,
            content: (
              <div className="space-y-2">
                <div className="text-[13px] text-slate-600">
                  将把 {selectedDay.format("M月D日")} 的 {plan.length} 项日程全部重排为互不重叠时段
                  （09:00–12:00 / 13:00–18:00）
                  {leftOut > 0 ? `；另有 ${leftOut} 项放不下需手动处理` : ""}：
                </div>
                <pre className="m-0 whitespace-pre-wrap rounded-lg bg-slate-50 border border-slate-100 px-3 py-2 text-[12px] text-slate-700 leading-5 max-h-56 overflow-auto">
                  {preview}
                </pre>
              </div>
            ),
            okText: "确认排期",
            cancelText: "仅查看推荐",
            onOk: () => finish(true),
            onCancel: () => finish(false)
          });
        });

        if (!ok) {
          setAiResult(
            `${output.explanation || "已生成推荐时段"}${output.mode ? `（${output.mode}）` : ""}\n已取消自动写入，可点击下方时段手动采用。`
          );
          setAiProgress(100);
          message.info("已保留推荐，未改动现有日程");
          return;
        }

        const moved: string[] = [];
        for (const p of plan) {
          await updateCalendarEvent(p.event.id, {
            start_at: toLocalISO(p.start),
            end_at: toLocalISO(p.end)
          });
          moved.push(
            `「${p.event.title}」→ ${p.start.format("HH:mm")}–${p.end.format("HH:mm")}`
          );
        }
        await queryClient.invalidateQueries({ queryKey: ["calendar"] });
        setSuggestedSlots(
          plan.slice(0, 5).map((p) => ({
            start_at: toLocalISO(p.start),
            end_at: toLocalISO(p.end),
            score: 0.9,
            reason: "已写入互不重叠排期"
          }))
        );
        setAiResult(
          [
            `${output.explanation || "已生成无冲突排期"}${output.mode ? `（${output.mode}）` : ""}`,
            `已自动排期 ${moved.length} 项（互不重叠）：`,
            ...moved.map((m, idx) => `${idx + 1}. ${m}`),
            leftOut > 0 ? `另有 ${leftOut} 项未能排入工作时段，请缩短时长或改日。` : "再次检测冲突应显示无互相重叠。"
          ].join("\n")
        );
        setAiProgress(100);
        message.success(`AI 排期完成：已调整 ${moved.length} 项，已消除互相冲突`);
        return;
      }

      // 当天无日程：直接用最优空档创建一条
      if (slots[0]) {
        const slot = slots[0];
        const title = (form.title || "AI 推荐会议").trim();
        const created = await createCalendarEvent(
          {
            title,
            start_at: slot.start_at,
            end_at: slot.end_at,
            location: form.location || "",
            participants: form.participants || "",
            send_invite: false,
            event_type: "my",
            color: "#246BFE",
            source: "ai",
            related_oa_id: form.related_oa_id ?? null,
            account_email: accountEmail
          },
          true,
          accountEmail
        );
        setForm((f) => ({
          ...f,
          title: "",
          start_at: dayjs(slot.start_at),
          end_at: dayjs(slot.end_at)
        }));
        await queryClient.invalidateQueries({ queryKey: ["calendar"] });
        setAiResult(
          `${output.explanation || "已生成推荐时段"}${output.mode ? `（${output.mode}）` : ""}\n已写入：${created.title}（${dayjs(slot.start_at).format("HH:mm")}–${dayjs(slot.end_at).format("HH:mm")}）`
        );
        setAiProgress(100);
        message.success(
          `AI 排期完成：已创建「${created.title}」 ${dayjs(slot.start_at).format("HH:mm")}–${dayjs(slot.end_at).format("HH:mm")}`
        );
        return;
      }

      setAiResult(output.explanation || "未找到可用空档");
      setAiProgress(100);
      message.warning("未找到可排期的空档");
    } catch (err: unknown) {
      setAiProgress(0);
      const axiosErr = err as {
        code?: string;
        message?: string;
        response?: { status?: number; data?: { detail?: unknown; message?: string } };
      };
      const detail = axiosErr.response?.data?.detail;
      const detailText =
        typeof detail === "string"
          ? detail
          : detail
            ? JSON.stringify(detail)
            : axiosErr.response?.data?.message || axiosErr.message || "";
      const timedOut =
        axiosErr.code === "ECONNABORTED" || /timeout/i.test(String(axiosErr.message || ""));
      const tip = timedOut
        ? "请求超时（大模型响应过慢）。当天有日程时已改为本地快速重排，请重启后端后再试。"
        : detailText
          ? `AI 排期失败：${detailText}`
          : "AI 排期失败，请检查后端是否已启动";
      setAiResult(tip);
      message.error(timedOut ? "AI 排期超时" : "AI 排期失败");
    } finally {
      setAiBusy(false);
    }
  };

  const runConflict = async () => {
    focusAiPanel("conflict");
    setAiBusy(true);
    setAiResult("正在检测冲突…");
    try {
      // 短暂延迟让进度条有可见反馈；实际比对用已加载日程（当日互撞）
      await new Promise((r) => window.setTimeout(r, 280));
      const report = findDayOverlapPairs(items, selectedDay);
      setConflictReport(report);
      if (!report.events.length) {
        setAiResult(`${report.dayLabel} 暂无日程，无冲突可检。`);
        message.info("当日暂无日程");
      } else if (!report.pairs.length) {
        setAiResult(`${report.dayLabel} 共 ${report.events.length} 项日程，时间互不重叠。`);
        message.success("未发现互相冲突的日程");
      } else {
        setAiResult(
          `${report.dayLabel} 发现 ${report.pairs.length} 处时间重叠（涉及 ${report.events.length} 项日程）。`
        );
        message.warning(`发现 ${report.pairs.length} 处时间冲突`);
      }
      setAiProgress(100);
    } catch {
      setAiProgress(0);
      setConflictReport(null);
      setAiResult("冲突检测失败");
      message.error("冲突检测失败");
    } finally {
      setAiBusy(false);
    }
  };

  const runNlp = async (autoCreate = false) => {
    if (!aiText.trim()) {
      message.warning("请输入自然语言");
      return;
    }
    focusAiPanel("nlp");
    setAiBusy(true);
    setAiResult("正在解析自然语言…");
    try {
      // 规范第二阶段：解析后走冲突检测再创建，不绕过规则版冲突检测
      const res = await aiCreateCalendar({
        text: aiText.trim(),
        base_day: toLocalISO(selectedDay),
        auto_create: false
      });
      const draft = ((res.output || {}) as { draft?: Record<string, string> }).draft;
      if (draft?.start_at && draft?.end_at) {
        setForm((f) => ({
          ...f,
          title: draft.title || f.title,
          start_at: dayjs(draft.start_at),
          end_at: dayjs(draft.end_at),
          participants: draft.participants || f.participants,
          location: draft.location || f.location
        }));
      }
      setAiResult(`解析结果：${draft?.title || ""} ${draft?.start_at || ""} ~ ${draft?.end_at || ""}`);
      setAiProgress(100);
      if (autoCreate && draft?.start_at && draft?.end_at) {
        const ok = await confirmIfConflict(
          String(draft.start_at),
          String(draft.end_at),
          undefined,
          accountEmail
        );
        if (!ok) return;
        createMutation.mutate({
          force: true,
          payload: {
            title: (draft.title || "AI 日程").trim(),
            start_at: String(draft.start_at),
            end_at: String(draft.end_at),
            location: draft.location || form.location,
            participants: draft.participants || form.participants,
            send_invite: form.send_invite,
            event_type: "my",
            color: "#246BFE",
            source: "ai",
            related_oa_id: form.related_oa_id ?? null
          }
        });
        return;
      }
      message.success("已解析，请在新建弹窗中确认后创建");
      setCreateOpen(true);
    } catch {
      setAiProgress(0);
      setAiResult("自然语言创建失败");
      message.error("自然语言创建失败");
    } finally {
      setAiBusy(false);
    }
  };

  const onCreate = async (asDraft = false) => {
    if (!form.title.trim()) {
      message.warning("请先填写会议标题");
      titleInputRef.current?.focus();
      return;
    }
    if (!form.start_at?.isValid() || !form.end_at?.isValid()) {
      message.warning("请选择完整的开始和结束时间");
      return;
    }
    if (!form.end_at.isAfter(form.start_at)) {
      message.warning("结束时间必须晚于开始时间");
      return;
    }
    try {
      let force = false;
      if (!asDraft) {
        const ok = await confirmIfConflict(
          toLocalISO(form.start_at),
          toLocalISO(form.end_at),
          undefined,
          accountEmail
        );
        if (!ok) return;
        force = true;
      }
      createMutation.mutate({
        force,
        payload: {
          title: form.title.trim(),
          start_at: toLocalISO(form.start_at),
          end_at: toLocalISO(form.end_at),
          location: form.location,
          participants: form.participants,
          send_invite: !asDraft && form.send_invite,
          event_type: "my",
          color: "#246BFE",
          related_oa_id: form.related_oa_id ?? null
        }
      });
    } catch (err: unknown) {
      const axiosErr = err as { response?: { data?: { detail?: string } } };
      message.error(
        typeof axiosErr.response?.data?.detail === "string"
          ? axiosErr.response.data.detail
          : "创建失败，请稍后重试"
      );
    }
  };

  const calendarHeaderRender: CalendarProps<Dayjs>["headerRender"] = ({ value, onChange }) => {
    const year = value.year();
    const yearOptions = Array.from({ length: 11 }, (_, i) => {
      const y = year - 5 + i;
      return { value: y, label: `${y}年` };
    });
    const monthOptions = CN_MONTHS.map((label, i) => ({ value: i, label }));

    return (
      <div className="calendar-header">
        <span className="calendar-header-title">{value.format("YYYY年M月")}</span>
        <div className="calendar-header-controls">
          <span className="calendar-header-hint">点日期查看当日安排</span>
          <Select
            size="small"
            value={year}
            className="calendar-header-select"
            popupMatchSelectWidth={false}
            options={yearOptions}
            onChange={(y) => onChange(value.year(y))}
          />
          <Select
            size="small"
            value={value.month()}
            className="calendar-header-select calendar-header-select-month"
            popupMatchSelectWidth={false}
            options={monthOptions}
            onChange={(m) => onChange(value.month(m))}
          />
        </div>
      </div>
    );
  };

  return (
    <div className="calendar-page h-full overflow-auto bg-[#f5f7fb] px-5 pt-3.5 pb-5">
      {searchParams.get("from") === "multi-agent" && (
        <Alert
          type="info"
          showIcon
          className="!mb-3 !rounded-xl"
          message="来自多 Agent 协同"
          description="请在此创建或查看会议日程；协同页仅展示任务是否完成。"
        />
      )}
      <div className="flex items-start justify-between gap-3 mb-4 flex-wrap">
        <div>
          <h1 className="text-[20px] font-semibold text-slate-800 m-0 tracking-tight">日程管理</h1>
          <p className="text-[13px] text-slate-500 mt-1 mb-0">高效管理时间，智能安排每一天</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Input
            allowClear
            prefix={<SearchOutlined className="text-slate-400" />}
            placeholder="搜索日程标题/地点"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            className="!w-[220px] !rounded-xl !h-9"
          />
          <Button data-coach="calendar-create"
            type="primary"
            className="!rounded-xl !h-9 !px-4"
            icon={<PlusOutlined />}
            onClick={openCreateModal}
          >
            新建日程
          </Button>
          <Button
            className="!rounded-xl !h-9"
            icon={<ThunderboltOutlined />}
            loading={aiBusy && aiTab === "suggest"}
            onClick={runSuggest}
          >
            AI 智能排期
          </Button>
          <Button
            className="!rounded-xl !h-9"
            icon={<WarningOutlined />}
            loading={aiBusy && aiTab === "conflict"}
            onClick={runConflict}
          >
            检测冲突
          </Button>
          <Button className="!rounded-xl !h-9" icon={<UnorderedListOutlined />} onClick={() => setListOpen(true)}>
            日程列表
          </Button>
        </div>
      </div>

      {listQuery.isError ? (
        <div className="mb-3 rounded-xl border border-red-100 bg-red-50 text-red-600 px-4 py-3 text-sm">
          日程加载失败，请检查后端服务。
        </div>
      ) : null}

      <div className="grid grid-cols-12 gap-3.5 items-start">
        {/* 左栏 */}
        <div className="col-span-12 xl:col-span-3 flex flex-col gap-3.5">
          <div className="calendar-card p-4">
            <div className="calendar-card-title">
              <span>日历筛选</span>
            </div>
            <div className="flex gap-1.5 mb-3 p-1 rounded-xl bg-[#f1f5f9]">
              <button
                type="button"
                className={`flex-1 h-8 rounded-lg text-[12px] font-medium transition ${
                  viewMode === "month"
                    ? "bg-white text-[#246BFE] shadow-sm"
                    : "text-slate-500"
                }`}
                onClick={() => setViewMode("month")}
              >
                月视图
              </button>
              <button
                type="button"
                className={`flex-1 h-8 rounded-lg text-[12px] font-medium transition ${
                  viewMode === "week"
                    ? "bg-white text-[#246BFE] shadow-sm"
                    : "text-slate-500"
                }`}
                onClick={() => setViewMode("week")}
              >
                周视图
              </button>
            </div>
            <div className="space-y-1">
              {FILTERS.map((f) => {
                const on = filters.includes(f.key);
                return (
                  <label
                    key={f.key}
                    className={`calendar-filter-chip ${on ? "is-on" : ""}`}
                  >
                    <Checkbox
                      checked={on}
                      onChange={(e) =>
                        setFilters((prev) =>
                          e.target.checked ? [...prev, f.key] : prev.filter((x) => x !== f.key)
                        )
                      }
                    />
                    <span
                      className="h-2.5 w-2.5 rounded-full shrink-0"
                      style={{ background: f.color }}
                    />
                    <span className="text-[13px] text-slate-600">{f.label}</span>
                  </label>
                );
              })}
            </div>
          </div>

          <div className="calendar-card p-4">
            <div className="calendar-card-title">
              <span>日程速览</span>
            </div>
            <div className="calendar-side-feed">
              <div>
                <div className="calendar-side-section-label">
                  <span>即将开始</span>
                  <em>{upcomingSide.length}</em>
                </div>
                {upcomingSide.length ? (
                  <div className="calendar-timeline">
                    {upcomingSide.map((e) => (
                      <button
                        key={e.id}
                        type="button"
                        className="calendar-timeline-item"
                        onClick={() => jumpToEvent(e)}
                        title={e.title}
                      >
                        <span className="calendar-timeline-time">
                          {dayjs(e.start_at).format("HH:mm")}
                        </span>
                        <span className="calendar-timeline-rail" aria-hidden>
                          <span className="calendar-timeline-dot" />
                        </span>
                        <span className="calendar-timeline-body">
                          <span className="calendar-timeline-title">{e.title}</span>
                          <span className="calendar-timeline-meta">
                            {dayjs(e.start_at).format("MM-DD")}
                            {e.location ? ` · ${e.location}` : ""}
                          </span>
                        </span>
                      </button>
                    ))}
                  </div>
                ) : (
                  <div className="calendar-list-empty">暂无即将开始的会议</div>
                )}
              </div>

              <div>
                <div className="calendar-side-section-label">
                  <span>我的待办</span>
                  <em>{todoSide.length}</em>
                </div>
                {todoSide.length ? (
                  <div className="calendar-todo-list">
                    {todoSide.map((t) => {
                      const ev = items.find((i) => i.id === t.id);
                      const pri =
                        t.priority === "高" ? "high" : t.priority === "中" ? "mid" : "low";
                      return (
                        <button
                          key={t.id}
                          type="button"
                          className={`calendar-todo-item is-${pri}`}
                          onClick={() => ev && jumpToEvent(ev)}
                          title={t.title}
                        >
                          <span className="calendar-todo-mark" aria-hidden />
                          <span className="calendar-todo-main">
                            <span className="calendar-todo-title">{t.title}</span>
                            {t.due ? <span className="calendar-todo-due">{t.due}</span> : null}
                          </span>
                          <span className="calendar-todo-pri">{t.priority}</span>
                        </button>
                      );
                    })}
                  </div>
                ) : (
                  <div className="calendar-list-empty">
                    {(listQuery.data?.todos || []).length
                      ? "待办已包含在「即将开始」中"
                      : "暂无待办"}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* 中栏：月历/周历 + 当日安排 */}
        <div className="col-span-12 xl:col-span-5 flex flex-col">
          <div data-coach="calendar-board" className="calendar-board calendar-card p-4 flex flex-col">
          {viewMode === "month" ? (
          <Calendar
            fullscreen={false}
            value={selectedDay}
            headerRender={calendarHeaderRender}
            onSelect={(d) => {
              setSelectedDay(d);
              setMonth(d.startOf("month"));
            }}
            onPanelChange={(d) => {
              setMonth(d);
              setSelectedDay(d);
            }}
            className="calendar-widget"
            cellRender={(current) => {
              const key = current.format("YYYY-MM-DD");
              const list = eventsByDay.get(key) || [];
              if (!list.length) return <div className="calendar-day-cell" />;
              const dots = [...new Set(list.map((e) => e.color))].slice(0, 3);
              return (
                <div className="calendar-day-cell">
                  <div className="calendar-day-dots" aria-hidden>
                    {dots.map((color) => (
                      <span key={color} style={{ background: color }} />
                    ))}
                  </div>
                </div>
              );
            }}
          />
          ) : (
            <div className="calendar-week">
              <div className="calendar-week-nav">
                <Button
                  size="small"
                  className="!rounded-lg"
                  onClick={() => {
                    const d = selectedDay.subtract(7, "day");
                    setSelectedDay(d);
                    setMonth(d.startOf("month"));
                    setSearchParams({ day: d.format("YYYY-MM-DD") });
                  }}
                >
                  上周
                </Button>
                <div className="calendar-week-nav-mid">
                  <span className="calendar-week-range">
                    {weekStart.format("M月D日")} – {weekStart.add(6, "day").format("M月D日")}
                  </span>
                  {weekStart.isSame(weekStartOf(dayjs()), "day") ? (
                    <em className="calendar-week-badge">本周</em>
                  ) : (
                    <button
                      type="button"
                      className="calendar-week-jump-today"
                      onClick={() => {
                        const d = dayjs();
                        setSelectedDay(d);
                        setMonth(d.startOf("month"));
                        setSearchParams({ day: d.format("YYYY-MM-DD") });
                      }}
                    >
                      回到本周
                    </button>
                  )}
                </div>
                <Button
                  size="small"
                  className="!rounded-lg"
                  onClick={() => {
                    const d = selectedDay.add(7, "day");
                    setSelectedDay(d);
                    setMonth(d.startOf("month"));
                    setSearchParams({ day: d.format("YYYY-MM-DD") });
                  }}
                >
                  下周
                </Button>
              </div>

              <div className="calendar-week-table">
                <div className="calendar-week-head">
                  <div className="calendar-week-gutter" aria-hidden />
                  {weekDays.map((d) => {
                    const key = d.format("YYYY-MM-DD");
                    const active = d.isSame(selectedDay, "day");
                    const today = d.isSame(dayjs(), "day");
                    const weekday = ["一", "二", "三", "四", "五", "六", "日"][(d.day() + 6) % 7];
                    return (
                      <button
                        key={key}
                        type="button"
                        className={`calendar-week-dayhead${active ? " is-active" : ""}${today ? " is-today" : ""}`}
                        onClick={() => {
                          setSelectedDay(d);
                          setMonth(d.startOf("month"));
                          setSearchParams({ day: key });
                        }}
                      >
                        <span>周{weekday}</span>
                        <strong>{d.format("D")}</strong>
                      </button>
                    );
                  })}
                </div>

                <div className="calendar-week-scroll">
                  <div
                    className="calendar-week-body"
                    style={{ height: WEEK_HOURS.length * WEEK_HOUR_PX }}
                  >
                    <div className="calendar-week-rail" aria-hidden>
                      {WEEK_HOURS.map((h) => (
                        <div key={h} className="calendar-week-rail-slot" style={{ height: WEEK_HOUR_PX }}>
                          <span>{String(h).padStart(2, "0")}:00</span>
                        </div>
                      ))}
                    </div>

                    <div className="calendar-week-cols">
                      {weekDays.map((d) => {
                        const key = d.format("YYYY-MM-DD");
                        const list = eventsByDay.get(key) || [];
                        const active = d.isSame(selectedDay, "day");
                        const today = d.isSame(dayjs(), "day");
                        return (
                          <div
                            key={key}
                            className={`calendar-week-col${active ? " is-active" : ""}${today ? " is-today" : ""}`}
                            onClick={() => {
                              setSelectedDay(d);
                              setMonth(d.startOf("month"));
                              setSearchParams({ day: key });
                            }}
                          >
                            {WEEK_HOURS.map((h) => (
                              <div
                                key={h}
                                className="calendar-week-hourline"
                                style={{ height: WEEK_HOUR_PX }}
                              />
                            ))}
                            {list.map((e) => {
                              const style = weekEventBlockStyle(e, d);
                              return (
                                <button
                                  key={e.id}
                                  type="button"
                                  className="calendar-week-block"
                                  style={style}
                                  title={`${fmtTime(e.start_at)}–${fmtTime(e.end_at)} ${e.title}`}
                                  onClick={(ev) => {
                                    ev.stopPropagation();
                                    openEvent(e);
                                  }}
                                >
                                  <strong>{e.title}</strong>
                                  <em>
                                    {fmtTime(e.start_at)}
                                    {e.location ? ` · ${e.location}` : ""}
                                  </em>
                                </button>
                              );
                            })}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          <div className="calendar-agenda flex flex-col">
            <div className="calendar-agenda-title">
              <span>
                {selectedDay.isSame(dayjs(), "day")
                  ? "今日安排"
                  : `${selectedDay.format("M月D日")}安排`}
              </span>
              <em className="calendar-agenda-count">{dayItems.length} 项</em>
            </div>
            {listQuery.isLoading ? (
              <div className="py-4 flex justify-center">
                <Spin size="small" />
              </div>
            ) : dayItems.length === 0 ? (
              <div className="calendar-empty">
                <strong>这一天暂无日程</strong>
                <span>点击「新建日程」，或从邮件「转为任务」</span>
              </div>
            ) : (
              <>
                <div
                  className={`calendar-agenda-list${
                    agendaGroups.length > 4 && !agendaExpanded ? " is-collapsed" : " is-expanded"
                  }`}
                >
                  {agendaGroups.map(([time, evs]) => {
                    const open = Boolean(expandedAgendaSlots[time]) || evs.length === 1;
                    const head = evs[0];
                    return (
                      <div key={time} className="calendar-agenda-slot">
                        <div className="calendar-agenda-slot-row">
                        <button
                          type="button"
                          className={`calendar-agenda-item${evs.length > 1 ? " is-toggle" : ""}`}
                          onClick={() => {
                            if (evs.length === 1) {
                              openEvent(head);
                              return;
                            }
                            setExpandedAgendaSlots((prev) => ({
                              ...prev,
                              [time]: !prev[time]
                            }));
                          }}
                        >
                          <time>{time}</time>
                          <div
                            style={
                              {
                                ["--event-color"]: head.color || "#246BFE"
                              } as CSSProperties
                            }
                          >
                            <strong>
                              <span className="line-clamp-1 min-w-0">{head.title}</span>
                              {evs.length > 1 ? (
                                <Tag className="!m-0 !rounded-full !text-[10px] !leading-none !px-1.5 !py-0.5" color="orange">
                                  {evs.length} 项
                                </Tag>
                              ) : !head.send_invite ? (
                                <Tag className="!m-0 !rounded-full !text-[10px] !leading-none !px-1.5 !py-0.5" color="default">
                                  草稿
                                </Tag>
                              ) : null}
                              {evs.length > 1 ? (
                                <DownOutlined
                                  className={`calendar-agenda-caret${open ? " is-open" : ""}`}
                                />
                              ) : null}
                            </strong>
                            <span>
                              {evs.length > 1
                                ? open
                                  ? "点击收起"
                                  : `含 ${evs.length} 项，点击展开`
                                : `${fmtTime(head.start_at)}–${fmtTime(head.end_at)}${
                                    head.location ? ` · ${head.location}` : ""
                                  }`}
                            </span>
                          </div>
                        </button>
                        {evs.length === 1 ? (
                          <button
                            type="button"
                            className={`calendar-agenda-video-btn${
                              isMeetingJoinable(head.start_at, head.end_at) ? "" : " is-disabled"
                            }`}
                            title={
                              isMeetingJoinable(head.start_at, head.end_at)
                                ? "进入视频会议"
                                : meetingJoinHint(head.start_at, head.end_at)
                            }
                            disabled={!isMeetingJoinable(head.start_at, head.end_at)}
                            onClick={() => joinVideoMeeting(head.id, head.start_at, head.end_at)}
                          >
                            <VideoCameraOutlined />{" "}
                            {isMeetingJoinable(head.start_at, head.end_at) ? "入会" : "未开始"}
                          </button>
                        ) : null}
                        </div>
                        {evs.length > 1 && open ? (
                          <div className="calendar-agenda-dropdown">
                            {evs.map((e) => (
                              <div key={e.id} className="calendar-agenda-dropdown-row">
                                <button
                                  type="button"
                                  className="calendar-agenda-dropdown-item"
                                  onClick={() => openEvent(e)}
                                >
                                  <strong className="line-clamp-2">{e.title}</strong>
                                  <span>
                                    {fmtTime(e.start_at)}–{fmtTime(e.end_at)}
                                    {!e.send_invite ? " · 草稿" : ""}
                                    {e.location ? ` · ${e.location}` : ""}
                                  </span>
                                </button>
                                <button
                                  type="button"
                                  className={`calendar-agenda-video-btn is-compact${
                                    isMeetingJoinable(e.start_at, e.end_at) ? "" : " is-disabled"
                                  }`}
                                  title={
                                    isMeetingJoinable(e.start_at, e.end_at)
                                      ? "进入视频会议"
                                      : meetingJoinHint(e.start_at, e.end_at)
                                  }
                                  disabled={!isMeetingJoinable(e.start_at, e.end_at)}
                                  onClick={() => joinVideoMeeting(e.id, e.start_at, e.end_at)}
                                >
                                  <VideoCameraOutlined />
                                </button>
                              </div>
                            ))}
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
                {agendaGroups.length > 4 ? (
                  <button
                    type="button"
                    className="calendar-agenda-more"
                    onClick={() => setAgendaExpanded((v) => !v)}
                  >
                    {agendaExpanded ? "收起安排" : `展开全部（${dayItems.length} 项）`}
                    <DownOutlined className={agendaExpanded ? "is-open" : ""} />
                  </button>
                ) : null}
              </>
            )}
          </div>
          </div>
        </div>

        {/* 右栏 */}
        <div className="col-span-12 xl:col-span-4 flex flex-col gap-3.5 calendar-right">
          <div
            ref={aiPanelRef}
            className="calendar-card calendar-right-ai p-0 flex flex-col"
          >
            <div className="calendar-right-mode-tabs px-4 pt-3">
              <button
                type="button"
                className={`calendar-right-mode-tab${rightTab === "ai" ? " is-active" : ""}`}
                onClick={() => setRightTab("ai")}
              >
                <ThunderboltOutlined /> AI 助手
              </button>
              <button
                type="button"
                className={`calendar-right-mode-tab${rightTab === "video" ? " is-active" : ""}`}
                onClick={() => setRightTab("video")}
              >
                <VideoCameraOutlined /> 视频会议
              </button>
            </div>

            {/* 始终挂载会议面板：切到「AI 助手」时仅隐藏大厅，避免卸载导致 WebRTC/信令断开 */}
            <div
              className={`px-4 pb-4 pt-2 flex flex-col flex-1 min-h-0${
                rightTab === "video" ? "" : " hidden"
              }`}
              aria-hidden={rightTab !== "video"}
            >
              <VideoMeetingPanel
                day={selectedDay}
                accountEmail={accountEmail}
                displayName={displayName}
                preferPip={rightTab !== "video"}
                pendingJoinEventId={pendingJoinEventId}
                pendingJoinCode={pendingJoinCode}
                onPendingJoinConsumed={() => {
                  setPendingJoinEventId(null);
                  setPendingJoinCode(null);
                  if (searchParams.get("code") || searchParams.get("meet")) {
                    const next = new URLSearchParams(searchParams);
                    next.delete("code");
                    next.delete("meet");
                    setSearchParams(next, { replace: true });
                  }
                }}
              />
            </div>

            {rightTab === "ai" ? (
              <>
            <div className="calendar-right-ai-head px-4 pt-3 pb-3">
              <div className="calendar-card-title !mb-0">
                <span className="inline-flex items-center gap-2">
                  <span className="calendar-right-icon" aria-hidden>
                    <ThunderboltOutlined />
                  </span>
                  AI 日程助手
                </span>
                <Tag className="!m-0 !rounded-full !border-0 !bg-white/80 !text-[#246BFE] !text-[11px] !font-semibold">
                  GLM
                </Tag>
              </div>
              <p className="calendar-right-desc">排期推荐 · 冲突检测 · 自然语言建会</p>
            </div>

            <div className="px-4 pb-4 flex flex-col flex-1 min-h-0">
              <div className="calendar-right-tabs mb-3">
                {(
                  [
                    ["suggest", "智能推荐"],
                    ["conflict", "冲突检测"],
                    ["nlp", "自然语言"],
                    ["drafts", "草稿箱"]
                  ] as const
                ).map(([k, label]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setAiTab(k)}
                    className={`calendar-right-tab${aiTab === k ? " is-active" : ""}`}
                  >
                    {label}
                  </button>
                ))}
              </div>

              <div className="calendar-right-panel">
                {aiBusy || aiProgress > 0 ? (
                  <div className="mb-2.5">
                    <Progress
                      percent={Math.round(aiProgress)}
                      size="small"
                      status={aiBusy ? "active" : "success"}
                      strokeColor="#246BFE"
                    />
                    <div className="text-[11px] text-slate-400 -mt-1">
                      {aiProgressLabel(aiProgress, aiTab)}
                    </div>
                  </div>
                ) : null}
                {aiTab === "suggest" && (
                  <>
                    <div className="calendar-right-hint">
                      {aiResult || "基于当日空闲时段推荐可开会时间，点击时段可打开新建。"}
                    </div>
                    {suggestedSlots.slice(0, 3).map((s) => (
                      <button
                        key={s.start_at}
                        type="button"
                        className="calendar-right-slot"
                        onClick={async () => {
                          const title = (form.title || "AI 推荐会议").trim();
                          try {
                            await createCalendarEvent(
                              {
                                title,
                                start_at: s.start_at,
                                end_at: s.end_at,
                                location: form.location || "",
                                participants: form.participants || "",
                                send_invite: false,
                                event_type: "my",
                                color: "#246BFE",
                                source: "ai",
                                related_oa_id: form.related_oa_id ?? null,
                                account_email: accountEmail
                              },
                              true,
                              accountEmail
                            );
                            await queryClient.invalidateQueries({ queryKey: ["calendar"] });
                            message.success(
                              `已创建「${title}」 ${dayjs(s.start_at).format("HH:mm")}–${dayjs(s.end_at).format("HH:mm")}`
                            );
                          } catch {
                            message.error("创建失败");
                          }
                        }}
                      >
                        <div className="calendar-right-slot-time">
                          {dayjs(s.start_at).format("HH:mm")} – {dayjs(s.end_at).format("HH:mm")}
                        </div>
                        <div className="calendar-right-slot-meta">
                          {s.reason || "推荐空档"} · 点击写入
                        </div>
                      </button>
                    ))}
                  </>
                )}
                {aiTab === "conflict" && (
                  <>
                    <div className="calendar-right-hint">
                      {aiResult ||
                        "检测所选日日程是否互相时间重叠，并标出冲突区间。点击条目可跳转查看。"}
                    </div>
                    {conflictReport ? (
                      <div className="calendar-conflict-list">
                        <div
                          className={`calendar-conflict-banner${
                            conflictReport.pairs.length ? " is-warn" : " is-ok"
                          }`}
                        >
                          {conflictReport.pairs.length
                            ? `发现 ${conflictReport.pairs.length} 处时间重叠`
                            : conflictReport.events.length
                              ? "当日日程互不重叠"
                              : "当日暂无日程"}
                        </div>

                        {conflictReport.pairs.map((p) => (
                          <div
                            key={`${p.a.id}-${p.b.id}`}
                            className="calendar-conflict-pair"
                          >
                            <div className="calendar-conflict-overlap">
                              重叠时段{" "}
                              <strong>
                                {p.overlapStart.format("HH:mm")} – {p.overlapEnd.format("HH:mm")}
                              </strong>
                              <span>
                                （共 {Math.max(1, p.overlapEnd.diff(p.overlapStart, "minute"))} 分钟）
                              </span>
                            </div>
                            <button
                              type="button"
                              className="calendar-conflict-item"
                              onClick={() => jumpToEvent(p.a)}
                            >
                              <em style={{ background: p.a.color || "#EF4444" }} />
                              <span className="min-w-0 flex-1">
                                <span className="calendar-conflict-title">{p.a.title}</span>
                                <span className="calendar-conflict-time">
                                  {fmtRange(p.a.start_at, p.a.end_at)}
                                  {p.a.location ? ` · ${p.a.location}` : ""}
                                </span>
                              </span>
                            </button>
                            <div className="calendar-conflict-vs">与</div>
                            <button
                              type="button"
                              className="calendar-conflict-item"
                              onClick={() => jumpToEvent(p.b)}
                            >
                              <em style={{ background: p.b.color || "#F59E0B" }} />
                              <span className="min-w-0 flex-1">
                                <span className="calendar-conflict-title">{p.b.title}</span>
                                <span className="calendar-conflict-time">
                                  {fmtRange(p.b.start_at, p.b.end_at)}
                                  {p.b.location ? ` · ${p.b.location}` : ""}
                                </span>
                              </span>
                            </button>
                          </div>
                        ))}

                        {!conflictReport.pairs.length && conflictReport.events.length ? (
                          <div className="calendar-conflict-solo">
                            <div className="calendar-conflict-solo-label">当日日程</div>
                            {conflictReport.events.map((e) => (
                              <button
                                key={e.id}
                                type="button"
                                className="calendar-conflict-item is-solo"
                                onClick={() => jumpToEvent(e)}
                              >
                                <em style={{ background: e.color || "#246BFE" }} />
                                <span className="min-w-0 flex-1">
                                  <span className="calendar-conflict-title">{e.title}</span>
                                  <span className="calendar-conflict-time">
                                    {fmtRange(e.start_at, e.end_at)}
                                    {e.location ? ` · ${e.location}` : ""}
                                  </span>
                                </span>
                              </button>
                            ))}
                          </div>
                        ) : null}
                      </div>
                    ) : null}
                  </>
                )}
                {aiTab === "nlp" && (
                  <>
                    <Input.TextArea
                      rows={3}
                      value={aiText}
                      onChange={(e) => setAiText(e.target.value)}
                      placeholder="例如：明天下午三点和张伟开会"
                      className="!rounded-xl !resize-none"
                    />
                    {aiResult ? <div className="calendar-right-result">{aiResult}</div> : null}
                  </>
                )}
                {aiTab === "drafts" && (
                  <>
                    {!draftItems.length ? (
                      <div className="calendar-right-hint">暂无草稿。保存草稿的日程会出现在这里。</div>
                    ) : (
                      draftItems.slice(0, 6).map((e) => (
                        <button
                          key={e.id}
                          type="button"
                          className="calendar-right-slot"
                          onClick={() => jumpToEvent(e)}
                        >
                          <div className="calendar-right-slot-time truncate">{e.title}</div>
                          <div className="calendar-right-slot-meta">
                            {dayjs(e.start_at).format("MM-DD HH:mm")}
                            {e.location ? ` · ${e.location}` : ""}
                          </div>
                        </button>
                      ))
                    )}
                  </>
                )}
              </div>

              {aiTab !== "drafts" ? (
                <div className="calendar-right-actions mt-3">
                  <Button
                    block
                    type="primary"
                    className="!rounded-xl !h-10 !font-medium"
                    icon={<ThunderboltOutlined />}
                    loading={aiBusy}
                    onClick={() => {
                      if (aiTab === "suggest") runSuggest();
                      else if (aiTab === "conflict") runConflict();
                      else runNlp(false);
                    }}
                  >
                    使用 AI 能力
                  </Button>
                  {aiTab === "nlp" ? (
                    <Button
                      block
                      className="!mt-2 !rounded-xl !h-9"
                      loading={aiBusy}
                      onClick={() => runNlp(true)}
                    >
                      解析并直接创建
                    </Button>
                  ) : null}
                </div>
              ) : null}
            </div>
              </>
            ) : null}
          </div>

          <div className="calendar-card calendar-right-remind p-4 flex flex-col">
            <div className="calendar-card-title">
              <span className="inline-flex items-center gap-2">
                <span className="calendar-right-icon calendar-right-icon-amber" aria-hidden>
                  <ClockCircleOutlined />
                </span>
                提醒事项
              </span>
              <em className="calendar-agenda-count">
                {(listQuery.data?.reminders || []).length} 条
              </em>
            </div>
            <div className="calendar-right-remind-list">
              {(listQuery.data?.reminders || []).map((r) => {
                const ev = items.find((i) => i.id === r.id);
                return (
                  <button
                    key={r.id}
                    type="button"
                    className="calendar-right-remind-item"
                    onClick={() => ev && jumpToEvent(ev)}
                  >
                    <span className="calendar-right-remind-dot" />
                    <span className="min-w-0 flex-1">
                      <span className="calendar-right-remind-title">{r.title}</span>
                      <span className="calendar-right-remind-time">{r.time}</span>
                    </span>
                  </button>
                );
              })}
              {!listQuery.data?.reminders?.length && (
                <div className="calendar-right-remind-empty">
                  暂无提醒
                  <br />
                  接近开始时间的日程会出现在这里
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      <Drawer
        title={`日程列表（${items.length}）`}
        open={listOpen}
        onClose={() => setListOpen(false)}
        width={420}
      >
        <div className="space-y-2">
          {items.map((e) => (
            <button
              key={e.id}
              type="button"
              className="w-full text-left rounded-xl border border-[#eef2f7] bg-[#f8fafc] px-3 py-2.5 hover:border-[#246BFE] transition"
              onClick={() => jumpToEvent(e)}
            >
              <div className="flex items-center gap-2">
                <span className="text-[13px] font-semibold text-slate-800 truncate">{e.title}</span>
                {!e.send_invite ? (
                  <Tag className="!m-0 !rounded-full !text-[10px]">草稿</Tag>
                ) : null}
              </div>
              <div className="text-[12px] text-slate-400 mt-1">
                {dayjs(e.start_at).format("MM-DD HH:mm")}–{dayjs(e.end_at).format("HH:mm")}
                {e.location ? ` · ${e.location}` : ""}
              </div>
            </button>
          ))}
          {!items.length ? (
            <div className="text-[13px] text-slate-400 py-6 text-center">当前范围暂无日程</div>
          ) : null}
        </div>
      </Drawer>

      <Modal
        title="新建日程"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        width={520}
        destroyOnHidden
        footer={
          <div className="flex justify-end gap-2">
            <Button onClick={() => onCreate(true)} loading={createMutation.isPending}>
              保存草稿
            </Button>
            <Button type="primary" onClick={() => onCreate(false)} loading={createMutation.isPending}>
              创建并发送
            </Button>
          </div>
        }
      >
        <div data-coach="calendar-form" className="space-y-2.5 pt-1">
          <Input
            ref={titleInputRef}
            placeholder="会议标题（必填）"
            value={form.title}
            onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
            onPressEnter={() => onCreate(false)}
            className="!rounded-xl"
          />
          <DatePicker
            showTime
            className="w-full !rounded-xl"
            value={form.start_at}
            onChange={(v) => v && setForm((f) => ({ ...f, start_at: v }))}
          />
          <DatePicker
            showTime
            className="w-full !rounded-xl"
            value={form.end_at}
            onChange={(v) => v && setForm((f) => ({ ...f, end_at: v }))}
          />
          <Input
            placeholder="参会人"
            value={form.participants}
            onChange={(e) => setForm((f) => ({ ...f, participants: e.target.value }))}
            className="!rounded-xl"
          />
          <Select
            className="w-full"
            value={form.location}
            onChange={(v) => setForm((f) => ({ ...f, location: v }))}
            options={["A301会议室", "B201", "线上会议室", "C会议室"].map((x) => ({
              value: x,
              label: x
            }))}
          />
          <Select
            allowClear
            className="w-full"
            placeholder="关联 OA 审批（可选）"
            value={form.related_oa_id}
            options={oaOptions}
            onChange={(v) => setForm((f) => ({ ...f, related_oa_id: v }))}
          />
          <Checkbox
            checked={form.send_invite}
            onChange={(e) => setForm((f) => ({ ...f, send_invite: e.target.checked }))}
          >
            发送会议邀请
          </Checkbox>
        </div>
      </Modal>

      <Modal
        title="编辑日程"
        open={Boolean(editing)}
        onCancel={() => setEditing(null)}
        width={520}
        destroyOnHidden
        footer={
          <div className="flex justify-between gap-2">
            <Button
              danger
              icon={<DeleteOutlined />}
              loading={deleteMutation.isPending}
              onClick={() => {
                if (!editing) return;
                Modal.confirm({
                  title: "确认删除该日程？",
                  okText: "删除",
                  okType: "danger",
                  cancelText: "取消",
                  onOk: () => deleteMutation.mutate(editing.id)
                });
              }}
            >
              删除
            </Button>
            <div className="flex gap-2">
              <Button
                icon={<VideoCameraOutlined />}
                disabled={
                  !editing || !isMeetingJoinable(String(editing.start_at), String(editing.end_at))
                }
                title={
                  editing && !isMeetingJoinable(String(editing.start_at), String(editing.end_at))
                    ? meetingJoinHint(String(editing.start_at), String(editing.end_at))
                    : "进入视频会议"
                }
                onClick={() => {
                  if (!editing) return;
                  const id = editing.id;
                  const start = String(editing.start_at);
                  const end = String(editing.end_at);
                  setEditing(null);
                  joinVideoMeeting(id, start, end);
                }}
              >
                进入视频会议
              </Button>
              <Button onClick={() => setEditing(null)}>取消</Button>
              <Button
                type="primary"
                loading={updateMutation.isPending}
                onClick={async () => {
                  if (!editing) return;
                  if (!editForm.title.trim()) {
                    message.warning("请填写标题");
                    return;
                  }
                  if (!editForm.end_at.isAfter(editForm.start_at)) {
                    message.warning("结束时间必须晚于开始时间");
                    return;
                  }
                  const ok = await confirmIfConflict(
                    toLocalISO(editForm.start_at),
                    toLocalISO(editForm.end_at),
                    editing.id,
                    accountEmail
                  );
                  if (!ok) return;
                  updateMutation.mutate({
                    id: editing.id,
                    payload: {
                      title: editForm.title.trim(),
                      start_at: toLocalISO(editForm.start_at),
                      end_at: toLocalISO(editForm.end_at),
                      participants: editForm.participants,
                      location: editForm.location,
                      send_invite: editForm.send_invite,
                      related_oa_id: editForm.related_oa_id ?? null
                    }
                  });
                }}
              >
                保存
              </Button>
            </div>
          </div>
        }
      >
        {editing ? (
          <div className="space-y-2.5 pt-1">
            <Input
              value={editForm.title}
              onChange={(e) => setEditForm((f) => ({ ...f, title: e.target.value }))}
              placeholder="会议标题"
              className="!rounded-xl"
            />
            <DatePicker
              showTime
              className="w-full !rounded-xl"
              value={editForm.start_at}
              onChange={(v) => v && setEditForm((f) => ({ ...f, start_at: v }))}
            />
            <DatePicker
              showTime
              className="w-full !rounded-xl"
              value={editForm.end_at}
              onChange={(v) => v && setEditForm((f) => ({ ...f, end_at: v }))}
            />
            <Input
              value={editForm.participants}
              onChange={(e) => setEditForm((f) => ({ ...f, participants: e.target.value }))}
              placeholder="参会人"
              className="!rounded-xl"
            />
            <Select
              className="w-full"
              value={editForm.location}
              onChange={(v) => setEditForm((f) => ({ ...f, location: v }))}
              options={["A301会议室", "B201", "线上会议室", "C会议室", ""].map((x) => ({
                value: x,
                label: x || "未指定地点"
              }))}
            />
            <Select
              allowClear
              className="w-full"
              placeholder="关联 OA 审批（可选）"
              value={editForm.related_oa_id}
              options={oaOptions}
              onChange={(v) => setEditForm((f) => ({ ...f, related_oa_id: v }))}
            />
            <Checkbox
              checked={editForm.send_invite}
              onChange={(e) => setEditForm((f) => ({ ...f, send_invite: e.target.checked }))}
            >
              已发 / 需发会议邀请
            </Checkbox>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
