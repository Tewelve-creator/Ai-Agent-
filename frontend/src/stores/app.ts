import { create } from "zustand";

type AppState = {
  activeKnowledgeBaseId?: string;
  setActiveKnowledgeBaseId: (id?: string) => void;
};

export const useAppStore = create<AppState>((set) => ({
  activeKnowledgeBaseId: undefined,
  setActiveKnowledgeBaseId: (id) => set({ activeKnowledgeBaseId: id })
}));
