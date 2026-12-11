import { create } from "zustand";
import { persist } from "zustand/middleware";

type LayoutState = {
  siderCollapsed: boolean;
  setSiderCollapsed: (v: boolean) => void;
  toggleSider: () => void;
};

export const useLayoutStore = create<LayoutState>()(
  persist(
    (set) => ({
      siderCollapsed: false,
      setSiderCollapsed: (v) => set({ siderCollapsed: v }),
      toggleSider: () => set((s) => ({ siderCollapsed: !s.siderCollapsed }))
    }),
    { name: "ai-agent-layout" }
  )
);
