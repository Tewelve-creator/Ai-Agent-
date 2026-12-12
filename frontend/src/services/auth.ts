import { api } from "./api";
import { readStoredAuth } from "../utils/ownerId";

export type SendCodeResult = {
  phone: string;
  expire_seconds: number;
  cooldown_seconds: number;
  demo_code?: string | null;
  tip?: string;
  delivered?: boolean;
};

export type LoginResult = {
  token: string;
  phone: string;
  /** 兼容旧字段；手机号登录后可能为空 */
  email?: string;
  name: string;
  owner_id: string;
  ticket: string;
  expires_at: number;
  role?: string;
  role_label?: string;
  permissions?: string[];
  role_locked?: boolean;
  role_source?: "assigned" | "self" | string;
};

export type AssignedRoleInfo = {
  phone: string;
  role: string | null;
  role_label: string | null;
  role_locked: boolean;
};

export type RbacUserRow = {
  phone: string;
  role: string | null;
  role_label: string | null;
  role_locked: boolean;
  last_role?: string | null;
  last_role_label?: string | null;
  last_login_at?: number | null;
};

export type RoleCatalogItem = {
  code: string;
  label: string;
  desc: string;
};

type ApiResponse<T> = { code: number; message: string; data: T };

export async function sendLoginCode(phone: string) {
  const { data } = await api.post<ApiResponse<SendCodeResult>>("/auth/send-code", { phone });
  return data.data;
}

export async function loginByCode(phone: string, code: string, role?: string) {
  const { data } = await api.post<ApiResponse<LoginResult>>("/auth/login", {
    phone,
    code,
    role: role || "employee"
  });
  return data.data;
}

export async function loginByPassword(username: string, password: string) {
  const { data } = await api.post<ApiResponse<LoginResult>>("/auth/login-password", {
    username,
    password
  });
  return data.data;
}

export async function registerAccount(username: string, password: string) {
  const { data } = await api.post<ApiResponse<LoginResult>>("/auth/register", {
    username,
    password
  });
  return data.data;
}

/** 手机号 + 短信验证码注册（真实短信） */
export async function registerByPhone(
  phone: string,
  code: string,
  password: string,
  name: string
) {
  const { data } = await api.post<ApiResponse<LoginResult>>("/auth/register-phone", {
    phone,
    code,
    password,
    name
  });
  return data.data;
}

/** 手机号 + 密码登录 */
export async function loginByPhone(phone: string, password: string) {
  const { data } = await api.post<ApiResponse<LoginResult>>("/auth/login-phone", {
    phone,
    password
  });
  return data.data;
}

export async function fetchAssignedRole(phone: string) {
  const { data } = await api.get<ApiResponse<AssignedRoleInfo>>("/auth/assigned-role", {
    params: { phone }
  });
  return data.data;
}

export async function fetchRoleCatalog() {
  const { data } = await api.get<ApiResponse<RoleCatalogItem[]>>("/auth/roles");
  return data.data;
}

export async function fetchRbacUsers() {
  const { data } = await api.get<ApiResponse<{ items: RbacUserRow[] }>>("/auth/users");
  return data.data.items;
}

export async function assignUserRole(phone: string, role: string | null) {
  const { data } = await api.put<ApiResponse<AssignedRoleInfo>>("/auth/users/role", {
    phone,
    role
  });
  return data.data;
}

/** 当前登录用户资料（GET/PUT /api/v1/auth/profile） */
export type MyProfile = {
  owner_id: string;
  kind: "username" | "phone" | "guest" | string;
  username: string;
  account_phone: string;
  display_name: string;
  email: string;
  contact_phone: string;
  role?: string;
  role_label?: string;
  updated_at?: number | null;
  editable_fields: string[];
};

export type MyProfilePatch = {
  display_name?: string;
  email?: string;
  contact_phone?: string;
};

export async function fetchMyProfile() {
  const { data } = await api.get<ApiResponse<MyProfile>>("/auth/profile");
  return data.data;
}

export async function updateMyProfile(patch: MyProfilePatch) {
  const { data } = await api.put<ApiResponse<MyProfile>>("/auth/profile", patch);
  return data.data;
}

export type AuthSessionInfo = {
  role: string;
  role_label: string;
  role_locked: boolean;
  mismatch: boolean;
  revoked?: boolean;
};

/** 对比本地角色与服务端期望角色；使用裸 fetch，避免旧票被 axios 静默登出而看不到弹窗 */
export async function fetchAuthSession(clientRole?: string) {
  const stored = readStoredAuth();
  if (!stored?.ownerId || !stored?.ticket) {
    throw new Error("未登录");
  }
  const qs = clientRole ? `?client_role=${encodeURIComponent(clientRole)}` : "";
  const res = await fetch(`/api/v1/auth/session${qs}`, {
    headers: {
      "X-Owner-Id": stored.ownerId,
      "X-Owner-Ticket": stored.ticket
    }
  });
  if (!res.ok) {
    throw new Error(`会话校验 HTTP ${res.status}`);
  }
  const data = (await res.json()) as ApiResponse<AuthSessionInfo>;
  if (!data || typeof data !== "object") {
    throw new Error("会话校验响应异常");
  }
  if (data.code !== 0) {
    throw new Error(data.message || "会话校验失败");
  }
  if (!data.data || typeof data.data !== "object") {
    throw new Error("会话校验数据缺失");
  }
  return data.data;
}
