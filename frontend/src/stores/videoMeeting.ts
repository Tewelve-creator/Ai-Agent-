import { create } from "zustand";

/** 会议进行中标记：用于跨路由保活 Calendar（避免切到 AI 助手等页面时卸载 WebRTC）。 */
type VideoMeetingUiState = {
  sessionActive: boolean;
  setSessionActive: (active: boolean) => void;
};

export const useVideoMeetingUiStore = create<VideoMeetingUiState>((set) => ({
  sessionActive: false,
  setSessionActive: (sessionActive) => set({ sessionActive })
}));
