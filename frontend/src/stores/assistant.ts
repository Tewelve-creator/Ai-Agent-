import { create } from "zustand";
import type { ChatFileMeta, ChatMessage, ConversationSummary, ExtractedTask } from "../types/assistant";

type AssistantState = {
  conversationId?: string;
  conversations: ConversationSummary[];
  messages: ChatMessage[];
  pendingFiles: ChatFileMeta[];
  tasks: ExtractedTask[];
  streaming: boolean;
  setConversationId: (id?: string) => void;
  setConversations: (list: ConversationSummary[]) => void;
  /** 立即插入或更新侧边栏会话（不等待流式结束） */
  upsertConversation: (item: ConversationSummary) => void;
  setMessages: (messages: ChatMessage[]) => void;
  appendMessage: (msg: ChatMessage) => void;
  updateLastAssistant: (content: string) => void;
  updateLastAssistantId: (id: string) => void;
  updateLastAssistantArtifacts: (
    artifacts: Array<{ name: string; size?: number; url?: string; object_key?: string }>
  ) => void;
  /** 为指定助手消息追加产物（如前端生成的 docx），避免下一轮对话冲掉卡片 */
  appendMessageArtifacts: (
    messageId: string,
    artifacts: Array<{ name: string; size?: number; url?: string; object_key?: string }>
  ) => void;
  /** 将最近一条助手消息标记为已停止生成（内容保留，不删库） */
  markLastAssistantStopped: () => void;
  /**
   * 停止后仅合并服务端 stopped 助手消息的 id/content，
   * 不整表覆盖，避免冲掉用户快速发出的下一轮本地消息。
   */
  mergeStoppedAssistantFromServer: (serverMessages: ChatMessage[]) => void;
  removeLastAssistantIfEmpty: () => void;
  setPendingFiles: (files: ChatFileMeta[]) => void;
  addPendingFile: (file: ChatFileMeta) => void;
  clearPendingFiles: () => void;
  setTasks: (tasks: ExtractedTask[] | ((prev: ExtractedTask[]) => ExtractedTask[])) => void;
  setStreaming: (v: boolean) => void;
  resetSession: () => void;
};

export const useAssistantStore = create<AssistantState>((set) => ({
  conversationId: undefined,
  conversations: [],
  messages: [],
  pendingFiles: [],
  tasks: [],
  streaming: false,
  setConversationId: (id) => set({ conversationId: id }),
  setConversations: (list) => set({ conversations: list }),
  upsertConversation: (item) =>
    set((s) => {
      const filtered = s.conversations.filter((c) => c.id !== item.id);
      const next = [...filtered, item];
      next.sort((a, b) => {
        const pinA = a.pinned ? 1 : 0;
        const pinB = b.pinned ? 1 : 0;
        if (pinA !== pinB) return pinB - pinA;
        const tA = a.updated_at ? Date.parse(a.updated_at) : 0;
        const tB = b.updated_at ? Date.parse(b.updated_at) : 0;
        return tB - tA;
      });
      return { conversations: next };
    }),
  setMessages: (messages) => set({ messages }),
  appendMessage: (msg) => set((s) => ({ messages: [...s.messages, msg] })),
  updateLastAssistant: (content) =>
    set((s) => {
      const messages = [...s.messages];
      for (let i = messages.length - 1; i >= 0; i -= 1) {
        if (messages[i].role === "assistant") {
          messages[i] = { ...messages[i], content };
          break;
        }
      }
      return { messages };
    }),
  updateLastAssistantId: (id) =>
    set((s) => {
      const messages = [...s.messages];
      for (let i = messages.length - 1; i >= 0; i -= 1) {
        if (messages[i].role === "assistant") {
          messages[i] = { ...messages[i], id };
          break;
        }
      }
      return { messages };
    }),
  updateLastAssistantArtifacts: (artifacts) =>
    set((s) => {
      const messages = [...s.messages];
      for (let i = messages.length - 1; i >= 0; i -= 1) {
        if (messages[i].role === "assistant") {
          messages[i] = { ...messages[i], artifacts };
          break;
        }
      }
      return { messages };
    }),
  appendMessageArtifacts: (messageId, artifacts) =>
    set((s) => {
      const messages = s.messages.map((m) => {
        if (m.id !== messageId) return m;
        const existing = m.artifacts ?? [];
        const merged = [...existing];
        for (const art of artifacts) {
          const name = art.name;
          if (!name || merged.some((a) => a.name === name)) continue;
          merged.push(art);
        }
        return { ...m, artifacts: merged };
      });
      return { messages };
    }),
  markLastAssistantStopped: () =>
    set((s) => {
      const messages = [...s.messages];
      for (let i = messages.length - 1; i >= 0; i -= 1) {
        if (messages[i].role === "assistant") {
          messages[i] = { ...messages[i], stopped: true };
          break;
        }
      }
      return { messages };
    }),
  mergeStoppedAssistantFromServer: (serverMessages) =>
    set((s) => {
      // 正在生成下一轮时禁止合并，防止竞态覆盖
      if (s.streaming) return s;
      const serverStopped = [...serverMessages]
        .reverse()
        .find((m) => m.role === "assistant" && m.stopped);
      if (!serverStopped) return s;
      const messages = [...s.messages];
      // 优先匹配本地已标记 stopped 的占位助手消息
      let idx = -1;
      for (let i = messages.length - 1; i >= 0; i -= 1) {
        if (messages[i].role === "assistant" && messages[i].stopped) {
          idx = i;
          break;
        }
      }
      if (idx < 0) {
        for (let i = messages.length - 1; i >= 0; i -= 1) {
          if (messages[i].role === "assistant") {
            idx = i;
            break;
          }
        }
      }
      if (idx < 0) return s;
      // 若该助手之后本地已有更新的用户消息，说明用户已开下一轮，只改匹配项、不截断后续
      messages[idx] = {
        ...messages[idx],
        id: serverStopped.id || messages[idx].id,
        content: serverStopped.content ?? messages[idx].content,
        stopped: true,
        created_at: serverStopped.created_at || messages[idx].created_at
      };
      return { messages };
    }),
  removeLastAssistantIfEmpty: () =>
    set((s) => {
      const messages = [...s.messages];
      for (let i = messages.length - 1; i >= 0; i -= 1) {
        if (messages[i].role === "assistant") {
          if (!(messages[i].content || "").trim() && !messages[i].stopped) {
            messages.splice(i, 1);
          }
          break;
        }
      }
      return { messages };
    }),
  setPendingFiles: (files) => set({ pendingFiles: files }),
  addPendingFile: (file) => set((s) => ({ pendingFiles: [...s.pendingFiles, file] })),
  clearPendingFiles: () => set({ pendingFiles: [] }),
  setTasks: (tasks) => set((s) => ({ tasks: typeof tasks === "function" ? tasks(s.tasks) : tasks })),
  setStreaming: (v) => set({ streaming: v }),
  /** 退出登录 / 切换账号时清空，避免旧 conversation_id 挂到新 owner 上报「会话不存在」 */
  resetSession: () =>
    set({
      conversationId: undefined,
      conversations: [],
      messages: [],
      pendingFiles: [],
      tasks: [],
      streaming: false
    })
}));
