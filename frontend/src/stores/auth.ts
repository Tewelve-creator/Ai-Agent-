import { create } from "zustand";
import { persist, createJSONStorage, type StateStorage } from "zustand/middleware";
import type { RoleCode } from "../constants/roles";
import { roleLabel } from "../constants/roles";

type AuthUser = {
  /** 登录手机号 */
  phone: string;
  /** 兼容邮件等模块展示；手机号登录后可能为空 */
  email: string;
  name: string;
  role: RoleCode;
  roleLabel: string;
  permissions: string[];
};

type AuthState = {
  token: string | null;
  user: AuthUser | null;
  /** 登录时刻（本地时间戳 ms） */
  loggedAt: number | null;
  login: (payload: {
    phone: string;
    name?: string;
    token?: string;
    role?: string;
    roleLabel?: string;
    permissions?: string[];
  }) => void;
  /** 编辑个人资料后同步展示字段，避免刷新页面才更新 */
  updateUser: (patch: Partial<Pick<AuthUser, "name" | "phone" | "email">>) => void;
  /** 职位变更时立即收回本地权限，避免仍按旧角色进管理页 */
  stripPrivileges: (roleLabel?: string) => void;
  logout: () => void;
  isAuthenticated: () => boolean;
};

const AUTH_KEY = "aioffice-auth";
const EPHEMERAL_FLAG = "aioffice-auth-ephemeral";

/** 票据因角色变更被吊销时派发，供 RoleChangeGuard 弹窗 */
export const AUTH_REVOKED_EVENT = "aioffice:auth-revoked";

/** 与 RequireAuth 一致：仅后端签发的 owner ticket（含 `.`）视为已登录。 */
export function isValidAuthToken(token: string | null | undefined): boolean {
  return Boolean(token && token.includes("."));
}

function normalizeRole(role?: string): RoleCode {
  const code = (role || "employee").trim().toLowerCase();
  if (
    code === "employee" ||
    code === "dept_manager" ||
    code === "hr" ||
    code === "finance" ||
    code === "admin"
  ) {
    return code;
  }
  return "employee";
}

function isEphemeralAuth() {
  if (typeof sessionStorage === "undefined") return false;
  return sessionStorage.getItem(EPHEMERAL_FLAG) === "1";
}

/** 登录前调用：取消「记住我」时会话级存储，关闭标签页即失效 */
export function setAuthRememberMode(remember: boolean) {
  if (typeof window === "undefined") return;
  if (remember) {
    sessionStorage.removeItem(EPHEMERAL_FLAG);
    // 避免旧会话残留干扰长期登录
    sessionStorage.removeItem(AUTH_KEY);
  } else {
    sessionStorage.setItem(EPHEMERAL_FLAG, "1");
    localStorage.removeItem(AUTH_KEY);
  }
}

const dualStorage: StateStorage = {
  getItem: (name) => {
    if (typeof window === "undefined") return null;
    if (isEphemeralAuth()) return sessionStorage.getItem(name);
    return localStorage.getItem(name) ?? sessionStorage.getItem(name);
  },
  setItem: (name, value) => {
    if (typeof window === "undefined") return;
    if (isEphemeralAuth()) {
      sessionStorage.setItem(name, value);
      localStorage.removeItem(name);
    } else {
      localStorage.setItem(name, value);
      sessionStorage.removeItem(name);
    }
  },
  removeItem: (name) => {
    if (typeof window === "undefined") return;
    localStorage.removeItem(name);
    sessionStorage.removeItem(name);
  }
};

export function readPersistedDemoRole(): string | null {
  if (typeof window === "undefined") return null;
  try {
    const raw =
      (isEphemeralAuth() ? sessionStorage.getItem(AUTH_KEY) : null) ||
      localStorage.getItem(AUTH_KEY) ||
      sessionStorage.getItem(AUTH_KEY);
    if (!raw) return null;
    return JSON.parse(raw)?.state?.user?.role || null;
  } catch {
    return null;
  }
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      token: null,
      user: null,
      loggedAt: null,
      login: ({ phone, name, token, role, roleLabel: label, permissions }) => {
        const roleCode = normalizeRole(role);
        set({
          token: token || null,
          loggedAt: Date.now(),
          user: {
            phone,
            email: "",
            name: name || (phone ? `用户${phone.slice(-4)}` : "用户"),
            role: roleCode,
            roleLabel: label || roleLabel(roleCode),
            permissions: permissions || []
          }
        });
      },
      updateUser: (patch) => {
        const cur = get().user;
        if (!cur) return;
        set({ user: { ...cur, ...patch } });
      },
      logout: () => {
        if (typeof window !== "undefined") {
          sessionStorage.removeItem(EPHEMERAL_FLAG);
        }
        set({ token: null, user: null, loggedAt: null });
      },
      stripPrivileges: (label) => {
        const cur = get().user;
        if (!cur) return;
        set({
          user: {
            ...cur,
            role: "employee",
            roleLabel: label || roleLabel("employee"),
            permissions: []
          }
        });
      },
      isAuthenticated: () => isValidAuthToken(get().token)
    }),
    {
      name: AUTH_KEY,
      storage: createJSONStorage(() => dualStorage)
    }
  )
);
