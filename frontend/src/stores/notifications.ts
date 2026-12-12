import { create } from "zustand";
import { persist } from "zustand/middleware";
import {
  fetchNotifications,
  markAllNotificationsRead,
  markNotificationRead
} from "../services/notifications";
import { startRealtime, stopRealtime, subscribeRealtime } from "../services/realtime";

export type AppNotification = {
  id: string;
  title: string;
  desc: string;
  time: string;
  read: boolean;
  kind: "ppt" | "upload" | "share" | "chat" | "system" | "multi_agent" | "workflow" | "oa";
  /** 点击通知后跳转的路由（可带 query） */
  link?: string;
  flow_id?: number | null;
  source?: "server" | "local";
};

type NotificationState = {
  items: AppNotification[];
  taskCenterOpen: boolean;
  taskCenterEditId: string | null;
  setTaskCenterOpen: (open: boolean) => void;
  openTaskCenter: (editTaskId?: string) => void;
  push: (item: Omit<AppNotification, "id" | "time" | "read"> & { id?: string }) => void;
  markRead: (id: string) => void;
  markAllRead: () => void;
  unreadCount: () => number;
  syncFromServer: () => Promise<void>;
};

function nowLabel() {
  return new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

const SEED: AppNotification[] = [
  {
    id: "n-seed-1",
    title: "PPT 已生成",
    desc: "「智能办公平台介绍」可下载",
    time: "10:24",
    read: false,
    kind: "ppt",
    source: "local"
  },
  {
    id: "n-seed-2",
    title: "文档理解完成",
    desc: "已解析上传的复盘报告摘要",
    time: "09:58",
    read: false,
    kind: "upload",
    source: "local"
  },
  {
    id: "n-seed-3",
    title: "分享链接已创建",
    desc: "会话分享链接已复制到剪贴板",
    time: "09:40",
    read: true,
    kind: "share",
    source: "local"
  },
  {
    id: "n-seed-4",
    title: "助手偏好已保存",
    desc: "回复风格与自动 Word 设置已生效",
    time: "昨天",
    read: true,
    kind: "system",
    source: "local"
  }
];

let pollingTimer: number | null = null;
let visibilityBound = false;

export const useNotificationStore = create<NotificationState>()(
  persist(
    (set, get) => ({
      items: SEED,
      taskCenterOpen: false,
      taskCenterEditId: null,
      setTaskCenterOpen: (open) =>
        set(open ? { taskCenterOpen: true } : { taskCenterOpen: false, taskCenterEditId: null }),
      openTaskCenter: (editTaskId) =>
        set({ taskCenterOpen: true, taskCenterEditId: editTaskId ?? null }),
      push: (item) =>
        set((s) => {
          const id = item.id || `n-${Date.now()}`;
          const withoutDup = item.id ? s.items.filter((n) => n.id !== item.id) : s.items;
          return {
            items: [
              {
                id,
                title: item.title,
                desc: item.desc,
                kind: item.kind,
                link: item.link,
                flow_id: item.flow_id,
                source: "local" as const,
                time: nowLabel(),
                read: false
              },
              ...withoutDup
            ].slice(0, 60)
          };
        }),
      syncFromServer: async () => {
        try {
          const res = await fetchNotifications(50);
          const serverItems: AppNotification[] = res.items.map((n) => ({
            id: n.id,
            title: n.title,
            desc: n.desc || n.body || "",
            time: n.time,
            read: n.read,
            kind: (n.kind as AppNotification["kind"]) || "system",
            link: n.link,
            flow_id: n.flow_id,
            source: "server"
          }));
          set((s) => {
            const local = s.items.filter((n) => n.source !== "server");
            // 服务端通知 + 本地通知；服务端已读状态以服务端为准
            return { items: [...serverItems, ...local].slice(0, 60) };
          });
        } catch {
          // 未登录/网络异常时静默，不影响本地通知
        }
      },
      markRead: (id) => {
        set((s) => ({
          items: s.items.map((n) => (n.id === id ? { ...n, read: true } : n))
        }));
        if (id.startsWith("srv-")) {
          markNotificationRead(id).catch(() => {});
        }
      },
      markAllRead: () => {
        set((s) => ({
          items: s.items.map((n) => ({ ...n, read: true }))
        }));
        markAllNotificationsRead().catch(() => {});
      },
      unreadCount: () => get().items.filter((n) => !n.read).length
    }),
    {
      name: "aioffice-notifications",
      partialize: (state) => ({ items: state.items })
    }
  )
);

/** 启动服务端通知轮询（准实时）：登录后可调用，重复调用安全。 */
export function startNotificationPolling(intervalMs = 15000) {
  const sync = () => useNotificationStore.getState().syncFromServer();
  sync();
  if (pollingTimer !== null) return;
  pollingTimer = window.setInterval(sync, intervalMs);
  if (!visibilityBound) {
    visibilityBound = true;
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") {
        useNotificationStore.getState().syncFromServer();
      }
    });
  }
}

export function stopNotificationPolling() {
  if (pollingTimer !== null) {
    window.clearInterval(pollingTimer);
    pollingTimer = null;
  }
}

let realtimeStarted = false;
let realtimeUnsubscribe: (() => void) | null = null;

/**
 * 启动实时通知通道（WebSocket）：审批产生/流转时服务端主动推送，
 * 收到事件即静默对齐服务端通知列表，无需轮询、无需刷新页面。重复调用安全。
 */
export async function startRealtimeNotifications(): Promise<void> {
  if (realtimeStarted) return;
  realtimeStarted = true;
  realtimeUnsubscribe = subscribeRealtime((event) => {
    if (event.type === "notification" || event.type === "oa_flows_changed") {
      void useNotificationStore.getState().syncFromServer();
    }
  });
  await startRealtime();
}

/** 停止实时通道（退出登录 / 布局卸载时调用）。 */
export function stopRealtimeNotifications(): void {
  if (!realtimeStarted) return;
  realtimeStarted = false;
  if (realtimeUnsubscribe) {
    realtimeUnsubscribe();
    realtimeUnsubscribe = null;
  }
  stopRealtime();
}
