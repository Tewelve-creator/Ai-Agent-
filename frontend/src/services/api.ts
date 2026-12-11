import axios from "axios";
import { clearOwnerAuth, ensureOwnerAuth, getShareTokenFromUrl, refreshTicket } from "../utils/ownerId";
import { AUTH_REVOKED_EVENT, readPersistedDemoRole, useAuthStore } from "../stores/auth";

export const api = axios.create({
  baseURL: "/api/v1",
  // 60 秒：上传/大文件分析耗时可能超过默认 30 秒
  timeout: 60000
});

const requestId = () => `web-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

api.interceptors.request.use(async (config) => {
  const url = config.url || "";
  // 登录/发码/票据签发为公开接口，勿阻塞在 ensureOwnerAuth（未登录时无票据）
  const isPublicAuth =
    url.includes("/auth/send-code") ||
    url.includes("/auth/login") ||
    url.includes("/auth/register") ||
    url.includes("/auth/login-password") ||
    url.includes("/auth/login-phone") ||
    url.includes("/auth/register-phone") ||
    url.includes("/auth/ticket") ||
    url.includes("/auth/refresh") ||
    url.includes("/auth/assigned-role") ||
    url.includes("/auth/roles") ||
    url.includes("/auth/session");
  if (!isPublicAuth) {
    const auth = await ensureOwnerAuth();
    config.headers = config.headers ?? {};
    config.headers["X-Owner-Id"] = auth.ownerId;
    config.headers["X-Owner-Ticket"] = auth.ticket;
  }
  const role = readPersistedDemoRole();
  if (role) {
    config.headers = config.headers ?? {};
    config.headers["X-Demo-Role"] = role;
  }
  const shareToken = getShareTokenFromUrl();
  if (shareToken) {
    config.headers = config.headers ?? {};
    config.headers["X-Share-Token"] = shareToken;
  }
  config.headers = config.headers ?? {};
  config.headers["X-Request-Id"] = requestId();
  return config;
});

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const original = error?.config;
    const status = error?.response?.status;
    // 对只读请求自动重试一次，避免后端刚重启或本地连接短暂抖动时直接打断用户。
    if (status >= 500 && original?.method?.toLowerCase() === "get" && !original._serverRetried) {
      original._serverRetried = true;
      await new Promise((resolve) => window.setTimeout(resolve, 400));
      return api(original);
    }
    if (status === 401 && original && !original._authRetried) {
      original._authRetried = true;
      try {
        const auth = await refreshTicket();
        original.headers = original.headers ?? {};
        original.headers["X-Owner-Id"] = auth.ownerId;
        original.headers["X-Owner-Ticket"] = auth.ticket;
        return api(original);
      } catch {
        // 票被角色变更吊销：不立刻 logout 跳登录页，先通知弹窗「职位已变更」
        try {
          clearOwnerAuth();
          useAuthStore.getState().stripPrivileges?.("新职位");
          if (typeof window !== "undefined") {
            window.dispatchEvent(
              new CustomEvent(AUTH_REVOKED_EVENT, {
                detail: { roleLabel: "新职位" }
              })
            );
          }
        } catch {
          /* ignore */
        }
      }
    }
    const traceId = error?.response?.headers?.["x-request-id"];
    if (status >= 500) error.message = `服务暂时不可用，请点击重试；若持续出现，请在运营与治理中心检查服务状态。${traceId ? `（错误编号：${traceId}）` : ""}`;
    else if (!status) error.message = "无法连接服务，请确认后端已启动后重试。";
    return Promise.reject(error);
  }
);
