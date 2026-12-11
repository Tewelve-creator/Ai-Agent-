import { useEffect } from "react";
import { useAuthStore } from "./auth";
import { useUserPrefsStore } from "./userPrefs";

/** 登录后加载用户偏好（主题、默认页、侧边栏等） */
export function useBootstrapUserPrefs() {
  const token = useAuthStore((s) => s.token);
  const loaded = useUserPrefsStore((s) => s.loaded);
  const load = useUserPrefsStore((s) => s.load);
  const resetLocal = useUserPrefsStore((s) => s.resetLocal);

  useEffect(() => {
    if (token) {
      void load();
    } else {
      resetLocal();
    }
  }, [token, load, resetLocal]);

  return loaded;
}
