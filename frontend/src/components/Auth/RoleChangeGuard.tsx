import { Modal } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { fetchAuthSession } from "../../services/auth";
import { AUTH_REVOKED_EVENT, isValidAuthToken, useAuthStore } from "../../stores/auth";
import { useAssistantStore } from "../../stores/assistant";
import { clearOwnerAuth } from "../../utils/ownerId";

/** 加快感知：管理员改完角色后员工端尽快弹窗 */
const POLL_MS = 5_000;
const AUTO_RELOGIN_MS = 2_000;

/**
 * 轮询 /auth/session：管理员改绑角色后弹窗并强制重登。
 * 角色变更会吊销旧票；session 接口对 revoked 票仍返回 mismatch，保证能弹窗。
 */
export default function RoleChangeGuard() {
  const navigate = useNavigate();
  const token = useAuthStore((s) => s.token);
  const localRole = useAuthStore((s) => s.user?.role);
  const logout = useAuthStore((s) => s.logout);
  const stripPrivileges = useAuthStore((s) => s.stripPrivileges);

  const [open, setOpen] = useState(false);
  const [newRoleLabel, setNewRoleLabel] = useState("新职位");
  const [countdownSec, setCountdownSec] = useState(Math.ceil(AUTO_RELOGIN_MS / 1000));

  const forcingRef = useRef(false);
  const inFlightRef = useRef(false);
  const openRef = useRef(false);
  const cancelledRef = useRef(false);
  const autoTimerRef = useRef<number | null>(null);
  const countdownTimerRef = useRef<number | null>(null);
  /** 避免 stripPrivileges 改 role 后重建 effect / 清掉自动跳转定时器 */
  const localRoleRef = useRef(localRole);
  localRoleRef.current = localRole;
  const forceReLoginRef = useRef<() => void>(() => undefined);

  const clearAutoTimer = useCallback(() => {
    if (autoTimerRef.current != null) {
      window.clearTimeout(autoTimerRef.current);
      autoTimerRef.current = null;
    }
    if (countdownTimerRef.current != null) {
      window.clearInterval(countdownTimerRef.current);
      countdownTimerRef.current = null;
    }
  }, []);

  const forceReLogin = useCallback(() => {
    if (forcingRef.current) return;
    forcingRef.current = true;
    clearAutoTimer();
    openRef.current = false;
    clearOwnerAuth();
    try {
      useAssistantStore.getState().resetSession();
    } catch {
      /* ignore */
    }
    logout();
    setOpen(false);
    // 用 location 硬跳，避免 Guard 随 RequireAuth 卸载后 navigate 失效
    try {
      navigate("/login", { replace: true });
    } catch {
      /* ignore */
    }
    if (typeof window !== "undefined") {
      window.setTimeout(() => {
        if (!window.location.pathname.startsWith("/login")) {
          window.location.assign("/login");
        }
      }, 50);
    }
  }, [clearAutoTimer, logout, navigate]);

  forceReLoginRef.current = forceReLogin;

  const openRoleChangeModal = useCallback(
    (label: string) => {
      if (forcingRef.current || openRef.current) return;
      const text = (label || "").trim() || "新职位";
      const totalSec = Math.ceil(AUTO_RELOGIN_MS / 1000);
      stripPrivileges(text);
      setNewRoleLabel(text);
      setCountdownSec(totalSec);
      openRef.current = true;
      setOpen(true);
      clearAutoTimer();
      autoTimerRef.current = window.setTimeout(() => {
        forceReLoginRef.current();
      }, AUTO_RELOGIN_MS);
      const started = Date.now();
      countdownTimerRef.current = window.setInterval(() => {
        const left = Math.max(0, Math.ceil((AUTO_RELOGIN_MS - (Date.now() - started)) / 1000));
        setCountdownSec(left);
        if (left <= 0 && countdownTimerRef.current != null) {
          window.clearInterval(countdownTimerRef.current);
          countdownTimerRef.current = null;
        }
      }, 250);
    },
    [clearAutoTimer, stripPrivileges]
  );

  const checkSession = useCallback(async () => {
    if (forcingRef.current || openRef.current || inFlightRef.current) return;
    const role = localRoleRef.current;
    if (!isValidAuthToken(token) || !role) return;
    inFlightRef.current = true;
    try {
      const data = await fetchAuthSession(role);
      if (cancelledRef.current || forcingRef.current || openRef.current) return;
      if (!isValidAuthToken(useAuthStore.getState().token)) return;
      if (!data?.mismatch && !data?.revoked) return;
      openRoleChangeModal(data.role_label || data.role || "新职位");
    } catch {
      /* 网络抖动忽略 */
    } finally {
      inFlightRef.current = false;
    }
  }, [token, openRoleChangeModal]);

  useEffect(() => {
    cancelledRef.current = false;
    if (!isValidAuthToken(token)) {
      // 仅在未进入强制重登流程时清理，避免误清正在跳转的定时器
      if (!forcingRef.current) {
        clearAutoTimer();
        openRef.current = false;
        setOpen(false);
      }
      return;
    }
    void checkSession();
    const timer = window.setInterval(() => void checkSession(), POLL_MS);
    const onFocus = () => void checkSession();
    const onVisible = () => {
      if (document.visibilityState === "visible") void checkSession();
    };
    const onRevoked = (ev: Event) => {
      const detail = (ev as CustomEvent<{ roleLabel?: string }>).detail;
      openRoleChangeModal(detail?.roleLabel || "新职位");
    };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener(AUTH_REVOKED_EVENT, onRevoked as EventListener);
    return () => {
      cancelledRef.current = true;
      // 弹窗已打开时保留自动跳转定时器：stripPrivileges 会改 role，
      // 若此处 clearTimeout，会出现「文案倒计时结束却不跳转」
      if (!openRef.current && !forcingRef.current) {
        clearAutoTimer();
      }
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener(AUTH_REVOKED_EVENT, onRevoked as EventListener);
    };
  }, [token, checkSession, clearAutoTimer, openRoleChangeModal]);

  return (
    <Modal
      open={open}
      title="职位已变更"
      centered
      closable={false}
      maskClosable={false}
      keyboard={false}
      okText="立即重新登录"
      cancelButtonProps={{ style: { display: "none" } }}
      onOk={() => forceReLoginRef.current()}
    >
      <p>
        您的职位已变更为「{newRoleLabel}」。请重新登录以解锁对应权限。
      </p>
      <p style={{ marginTop: 8, color: "#64748b", fontSize: 13 }}>
        {countdownSec > 0
          ? `${countdownSec} 秒后将自动跳转登录页…`
          : "正在跳转登录页…"}
      </p>
    </Modal>
  );
}
