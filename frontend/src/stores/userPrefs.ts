import { create } from "zustand";
import { fetchUserSettings, updateUserSettings, type UserSettings } from "../services/settings";

const DEFAULT: UserSettings = {
  theme: "light",
  locale: "zh-CN",
  default_module: "/home",
  email_notifications: true,
  compact_sidebar: false,
  dashboard_refresh_seconds: 60,
};

type UserPrefsState = UserSettings & {
  loaded: boolean;
  load: () => Promise<void>;
  apply: (patch: Partial<UserSettings>) => Promise<UserSettings>;
  resetLocal: () => void;
};

function applyTheme(theme: string) {
  document.documentElement.dataset.theme = theme;
  document.body.classList.toggle("theme-dark", theme === "dark");
}

export const useUserPrefsStore = create<UserPrefsState>((set, get) => ({
  ...DEFAULT,
  loaded: false,

  load: async () => {
    try {
      const prefs = await fetchUserSettings();
      applyTheme(prefs.theme);
      set({ ...prefs, loaded: true });
    } catch {
      applyTheme(DEFAULT.theme);
      set({ ...DEFAULT, loaded: true });
    }
  },

  apply: async (patch) => {
    const prefs = await updateUserSettings(patch);
    applyTheme(prefs.theme);
    set({ ...prefs, loaded: true });
    return prefs;
  },

  resetLocal: () => {
    applyTheme(DEFAULT.theme);
    set({ ...DEFAULT, loaded: true });
  },
}));

export function getDefaultModule(): string {
  return useUserPrefsStore.getState().default_module || "/home";
}
