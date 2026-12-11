import { readPersistedDemoRole } from "../stores/auth";

const STORAGE_KEY = "ai-agent-owner-id";
const TICKET_KEY = "ai-agent-owner-ticket";
const EPHEMERAL_FLAG = "aioffice-auth-ephemeral";
const AUTH_KEY = "aioffice-auth";

interface OwnerAuth {
  ownerId: string;
  ticket: string;
  expiresAt: number;
}

function createOwnerId(): string {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export function readStoredAuth(): OwnerAuth | null {
  if (typeof localStorage === "undefined") return null;
  try {
    const ephemeral =
      typeof sessionStorage !== "undefined" && sessionStorage.getItem(EPHEMERAL_FLAG) === "1";
    const raw = ephemeral
      ? sessionStorage.getItem(TICKET_KEY)
      : localStorage.getItem(TICKET_KEY) || sessionStorage.getItem(TICKET_KEY);
    if (!raw) return null;
    const a = JSON.parse(raw) as OwnerAuth;
    if (a?.ownerId && a?.ticket && typeof a?.expiresAt === "number") return a;
  } catch {
    /* ignore corrupt cache */
  }
  return null;
}

function persistAuth(a: OwnerAuth): void {
  if (typeof localStorage === "undefined") return;
  const ephemeral =
    typeof sessionStorage !== "undefined" && sessionStorage.getItem(EPHEMERAL_FLAG) === "1";
  const payload = JSON.stringify(a);
  if (ephemeral) {
    sessionStorage.setItem(STORAGE_KEY, a.ownerId);
    sessionStorage.setItem(TICKET_KEY, payload);
    localStorage.removeItem(STORAGE_KEY);
    localStorage.removeItem(TICKET_KEY);
  } else {
    localStorage.setItem(STORAGE_KEY, a.ownerId);
    localStorage.setItem(TICKET_KEY, payload);
    sessionStorage.removeItem(STORAGE_KEY);
    sessionStorage.removeItem(TICKET_KEY);
  }
}

export function getOwnerId(): string {
  if (typeof localStorage === "undefined") {
    return createOwnerId();
  }
  const ephemeral =
    typeof sessionStorage !== "undefined" && sessionStorage.getItem(EPHEMERAL_FLAG) === "1";
  let id = ephemeral
    ? sessionStorage.getItem(STORAGE_KEY)
    : localStorage.getItem(STORAGE_KEY) || sessionStorage.getItem(STORAGE_KEY);
  if (!id) {
    id = createOwnerId();
    if (ephemeral) sessionStorage.setItem(STORAGE_KEY, id);
    else localStorage.setItem(STORAGE_KEY, id);
  }
  return id;
}

export function getShareTokenFromUrl(): string | null {
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get("s");
}

async function requestTicket(): Promise<OwnerAuth> {
  const res = await fetch("/api/v1/auth/ticket", { method: "POST" });
  if (!res.ok) throw new Error("获取身份票据失败");
  const json = await res.json();
  const d = json?.data;
  if (!d?.owner_id || !d?.ticket) throw new Error("身份票据响应异常");
  const auth: OwnerAuth = {
    ownerId: d.owner_id,
    ticket: d.ticket,
    expiresAt: d.expires_at * 1000,
  };
  persistAuth(auth);
  return auth;
}

export async function refreshTicket(): Promise<OwnerAuth> {
  const stored = readStoredAuth();
  if (stored) {
    try {
      const res = await fetch("/api/v1/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ owner_id: stored.ownerId, ticket: stored.ticket }),
      });
      if (res.ok) {
        const json = await res.json();
        const d = json?.data;
        if (d?.owner_id && d?.ticket) {
          const auth: OwnerAuth = {
            ownerId: d.owner_id,
            ticket: d.ticket,
            expiresAt: d.expires_at * 1000,
          };
          persistAuth(auth);
          return auth;
        }
      }
    } catch {
      /* handled below */
    }
    // 已有身份无法续期时不能静默换成匿名 owner，否则会表现为“数据全部丢失”。
    clearOwnerAuth();
    if (typeof localStorage !== "undefined") localStorage.removeItem(AUTH_KEY);
    if (typeof sessionStorage !== "undefined") sessionStorage.removeItem(AUTH_KEY);
    throw new Error("登录已过期，请重新登录");
  }
  return requestTicket();
}

/** 确保本地持有未过期票据；无票据或临期时自动签发/续期。 */
export async function ensureOwnerAuth(): Promise<OwnerAuth> {
  const stored = readStoredAuth();
  if (stored && stored.expiresAt > Date.now() + 60_000) return stored;
  return refreshTicket();
}

/** 将配图/PPT 下载地址规范为同源 /api 路径，避免直连 8000 触发 CORS 或 502 */
export function normalizeApiMediaUrl(url: string): string {
  const raw = (url || "").trim();
  if (!raw) return raw;
  if (raw.startsWith("/api/")) return raw;
  if (raw.startsWith("api/")) return `/${raw}`;
  try {
    const base = typeof window !== "undefined" ? window.location.origin : "http://localhost";
    const parsed = new URL(raw, base);
    if (parsed.pathname.startsWith("/api/")) {
      return `${parsed.pathname}${parsed.search}`;
    }
    // 开发态常见：后端绝对地址 http://127.0.0.1:8000/api/...
    if (/^https?:\/\//i.test(raw) && parsed.pathname.startsWith("/api/")) {
      return `${parsed.pathname}${parsed.search}`;
    }
  } catch {
    /* ignore */
  }
  return raw;
}

export function getAuthHeaders(): Record<string, string> {
  const headers: Record<string, string> = { "X-Owner-Id": getOwnerId() };
  const stored = readStoredAuth();
  if (stored) headers["X-Owner-Ticket"] = stored.ticket;
  const role = readPersistedDemoRole();
  if (role) headers["X-Demo-Role"] = role;
  const shareToken = getShareTokenFromUrl();
  if (shareToken) headers["X-Share-Token"] = shareToken;
  return headers;
}

/** 带票据的 fetch：自动确保/续期票据，401 时刷新票据后重试一次。 */
export async function fetchWithAuth(url: string, init: RequestInit = {}): Promise<Response> {
  const signal = init.signal;
  if (signal?.aborted) {
    throw new DOMException("The operation was aborted.", "AbortError");
  }
  const doFetch = (auth: OwnerAuth): Promise<Response> => {
    if (signal?.aborted) {
      return Promise.reject(new DOMException("The operation was aborted.", "AbortError"));
    }
    const headers = new Headers(init.headers ?? {});
    headers.set("X-Owner-Id", auth.ownerId);
    headers.set("X-Owner-Ticket", auth.ticket);
    const role = readPersistedDemoRole();
    if (role) headers.set("X-Demo-Role", role);
    const shareToken = getShareTokenFromUrl();
    if (shareToken) headers.set("X-Share-Token", shareToken);
    return fetch(url, { ...init, headers });
  };
  let res = await doFetch(await ensureOwnerAuth());
  if (res.status === 401) {
    if (signal?.aborted) {
      throw new DOMException("The operation was aborted.", "AbortError");
    }
    res = await doFetch(await refreshTicket());
  }
  return res;
}

export function buildAssistantPath(conversationId: string, shareToken?: string | null): string {
  const q = new URLSearchParams({ c: conversationId });
  if (shareToken !== null) {
    const token = shareToken ?? getShareTokenFromUrl();
    if (token) q.set("s", token);
  }
  return `/assistant?${q.toString()}`;
}

export async function downloadWithAuth(url: string, filename: string): Promise<void> {
  const res = await fetchWithAuth(url);
  if (!res.ok) {
    const payload = await res.json().catch(() => null);
    throw new Error(payload?.detail || payload?.message || "下载失败");
  }
  const blob = await res.blob();
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(objectUrl);
}

/** 保存邮箱登录接口签发的后端身份，替换匿名访客票据。 */
export function setOwnerAuth(ownerId: string, ticket: string, expiresAt: number): void {
  if (!ownerId || !ticket || !Number.isFinite(expiresAt)) {
    throw new Error("登录身份响应异常");
  }
  persistAuth({ ownerId, ticket, expiresAt });
}

export function clearOwnerAuth(): void {
  if (typeof localStorage === "undefined") return;
  localStorage.removeItem(STORAGE_KEY);
  localStorage.removeItem(TICKET_KEY);
  if (typeof sessionStorage !== "undefined") {
    sessionStorage.removeItem(STORAGE_KEY);
    sessionStorage.removeItem(TICKET_KEY);
  }
}
