export type ChatRole = "user" | "assistant";

export interface ChatFileMeta {
  id: string;
  filename: string;
  size: number;
  content_type?: string;
  url?: string;
}

export interface ChatMessage {
  id: string;
  role: ChatRole;
  content: string;
  file_ids?: string[];
  files?: ChatFileMeta[];
  artifacts?: Array<{
    name: string;
    size?: number;
    url?: string;
    object_key?: string;
    content_type?: string;
  }>;
  /** 流式中断/异常截断：仅用于展示，后端组装 LLM 上下文时会过滤 */
  stopped?: boolean;
  created_at?: string;
}

export interface ConversationSummary {
  id: string;
  title: string;
  pinned?: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface ExtractedTask {
  id: string;
  conversation_id?: string;
  text: string;
  team: string;
  owner: string;
  due: string;
  done: boolean;
  created_at?: string | null;
}
