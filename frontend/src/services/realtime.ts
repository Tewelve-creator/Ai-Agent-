/**
 * 实时通知通道（WebSocket）。
 *
 * - 鉴权复用项目票据体系：浏览器 WebSocket 无法自定义请求头，故 owner_id / ticket 走 query。
 * - 自动重连（指数退避 + 抖动）、心跳保活、页面重新可见时立即补连。
 * - 事件为广播式：notification（站内通知）、oa_flows_changed（审批单集合变化）、ready、pong。
 */
import { ensureOwnerAuth } from "../utils/ownerId";

export type ServerNotificationPayload = {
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

export type RealtimeEvent =
  | { type: "ready"; data: { owner_id: string; role: string; heartbeat: number } }
  | { type: "notification"; data: ServerNotificationPayload }
  | { type: "oa_flows_changed"; data: { action: string; flow_id?: number | null } }
  | { type: "pong" };

type Handler = (event: RealtimeEvent) => void;

const API_BASE = "/api/v1";
const WS_PATH = "/realtime/ws";
const HEARTBEAT_MS = 20_000;
const MAX_RETRY_MS = 15_000;

let socket: WebSocket | null = null;
let running = false;
let retry = 0;
let reconnectTimer: number | null = null;
let heartbeatTimer: number | null = null;
let visibilityBound = false;

const handlers = new Set<Handler>();

export function subscribeRealtime(handler: Handler): () => void {
  handlers.add(handler);
  return () => {
    handlers.delete(handler);
  };
}

function dispatch(event: RealtimeEvent) {
  handlers.forEach((handler) => {
    try {
      handler(event);
    } catch (err) {
      console.error("[realtime] handler failed", err);
    }
  });
}

function buildUrl(ownerId: string, ticket: string) {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  const query = new URLSearchParams({ owner_id: ownerId, ticket });
  return `${scheme}://${window.location.host}${API_BASE}${WS_PATH}?${query.toString()}`;
}

function clearTimers() {
  if (reconnectTimer !== null) {
    window.clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (heartbeatTimer !== null) {
    window.clearInterval(heartbeatTimer);
    heartbeatTimer = null;
  }
}

function scheduleReconnect() {
  if (!running || reconnectTimer !== null) return;
  const delay = Math.min(1000 * 2 ** retry, MAX_RETRY_MS) + Math.floor(Math.random() * 500);
  retry += 1;
  reconnectTimer = window.setTimeout(() => {
    reconnectTimer = null;
    void connect();
  }, delay);
}

async function connect(): Promise<void> {
  if (!running) return;
  if (
    socket &&
    (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)
  ) {
    return;
  }
  let auth;
  try {
    auth = await ensureOwnerAuth();
  } catch {
    scheduleReconnect();
    return;
  }
  if (!running) return;

  let ws: WebSocket;
  try {
    ws = new WebSocket(buildUrl(auth.ownerId, auth.ticket));
  } catch {
    scheduleReconnect();
    return;
  }
  socket = ws;

  ws.onopen = () => {
    retry = 0;
    heartbeatTimer = window.setInterval(() => {
      if (ws.readyState === WebSocket.OPEN) ws.send("ping");
    }, HEARTBEAT_MS);
  };

  ws.onmessage = (evt) => {
    const raw = typeof evt.data === "string" ? evt.data : "";
    if (!raw) return;
    let parsed: RealtimeEvent;
    try {
      parsed = JSON.parse(raw) as RealtimeEvent;
    } catch {
      return;
    }
    if (!parsed || parsed.type === "pong") return;
    dispatch(parsed);
  };

  ws.onerror = () => {
    // 交由 onclose 统一重连，避免重复建连
  };

  ws.onclose = (evt) => {
    if (socket === ws) socket = null;
    clearTimers();
    if (evt.code === 4401) {
      // 身份票据无效/过期：拉高退避后重连，ensureOwnerAuth 会在下次建连前续期
      retry = Math.max(retry, 2);
    }
    scheduleReconnect();
  };
}

function onVisibilityChange() {
  if (typeof document === "undefined") return;
  if (document.visibilityState === "visible" && running && !socket) {
    clearTimers();
    void connect();
  }
}

/** 启动实时通道（幂等）。 */
export async function startRealtime(): Promise<void> {
  if (running) return;
  running = true;
  retry = 0;
  if (!visibilityBound && typeof document !== "undefined") {
    visibilityBound = true;
    document.addEventListener("visibilitychange", onVisibilityChange);
  }
  await connect();
}

/** 停止实时通道并释放监听（退出登录/布局卸载时调用）。 */
export function stopRealtime(): void {
  running = false;
  retry = 0;
  clearTimers();
  if (visibilityBound && typeof document !== "undefined") {
    document.removeEventListener("visibilitychange", onVisibilityChange);
    visibilityBound = false;
  }
  const ws = socket;
  socket = null;
  if (ws) {
    ws.onopen = null;
    ws.onmessage = null;
    ws.onerror = null;
    ws.onclose = null;
    try {
      ws.close();
    } catch {
      // ignore
    }
  }
}

export function isRealtimeConnected(): boolean {
  return Boolean(socket && socket.readyState === WebSocket.OPEN);
}
