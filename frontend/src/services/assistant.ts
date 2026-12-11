import { api } from "./api";
import { fetchWithAuth } from "../utils/ownerId";
import type { ConversationSummary, ChatMessage, ChatFileMeta, ExtractedTask } from "../types/assistant";

/** PPT 专用 LLM（尤其 detailed 模式）常需 90s+，需长于默认 60s */
const PPT_LLM_TIMEOUT_MS = 300_000;
/** 自动配图：并行本地插画 + 短预算联网 */
const PPT_ILLUSTRATE_TIMEOUT_MS = 180_000;

export function pptApiErrorMessage(err: unknown, fallback: string): string {
  const ax = err as {
    code?: string;
    message?: string;
    response?: { status?: number; data?: { detail?: string; warning?: string } };
  };
  const status = ax.response?.status;
  if (status === 502 || status === 503) {
    return "后端服务暂时不可用（502），请确认后端已启动后刷新页面";
  }
  if (ax.code === "ECONNABORTED") {
    return "请求超时，详细长文/配图较慢时请稍后重试";
  }
  const detail = ax.response?.data?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  const warning = ax.response?.data?.warning;
  if (typeof warning === "string" && warning.trim()) return warning;
  if (ax.message) return ax.message;
  return fallback;
}

export async function getAssistantConfig() {
  const res = await api.get("/assistant/config");
  return res.data.data as {
    llm_model: string;
    model_label: string;
    llm_provider: string;
  };
}

export async function getPptConfig() {
  const res = await api.get("/ppt/config");
  return res.data.data as {
    ppt_llm_model: string;
    ppt_model_label: string;
    ppt_llm_configured: boolean;
    assistant_llm_model: string;
  };
}

export type AssistantToolMeta = {
  name: string;
  label: string;
  hint: string;
  description: string;
  requires_files?: boolean;
  params_schema?: Record<string, unknown>;
};

export async function listAssistantTools() {
  const res = await api.get("/assistant/tools");
  return res.data.data as AssistantToolMeta[];
}

export async function listConversations() {
  const res = await api.get("/assistant/conversations");
  return res.data.data as ConversationSummary[];
}

export async function createConversation(title = "新对话") {
  const res = await api.post("/assistant/conversations", { title });
  return res.data.data as { id: string; title: string; pinned?: boolean };
}

export async function updateConversation(
  id: string,
  body: { title?: string; pinned?: boolean }
) {
  const res = await api.patch(`/assistant/conversations/${id}`, body);
  return res.data.data as { id: string; title: string; pinned: boolean };
}

export async function deleteConversation(id: string) {
  const res = await api.delete(`/assistant/conversations/${id}`);
  return res.data.data as { id: string };
}

export async function getConversation(id: string) {
  const res = await api.get(`/assistant/conversations/${id}`);
  return res.data.data as {
    id: string;
    title: string;
    messages: ChatMessage[];
  };
}

export async function createShareLink(id: string) {
  const res = await api.post(`/assistant/conversations/${id}/share`);
  return res.data.data as { token: string; conversation_id: string; title: string };
}

export async function getSharedConversation(token: string) {
  const res = await api.get(`/assistant/shares/${token}`);
  return res.data.data as {
    id: string;
    title: string;
    share_token: string;
    messages: ChatMessage[];
  };
}

export type DuplicateUploadDetail = {
  message?: string;
  existing_file?: ChatFileMeta;
};

function extractFilenameFromDuplicateMessage(message: string): string | null {
  const matched = message.match(/[「']([^」']+)[」']/);
  return matched?.[1]?.trim() || null;
}

export function parseDuplicateUploadError(err: unknown): DuplicateUploadDetail | null {
  const res = (err as { response?: { status?: number; data?: Record<string, unknown> } })?.response;
  if (res?.status !== 409) return null;
  const body = res.data ?? {};

  const nested = body.data as { existing_file?: ChatFileMeta } | undefined;
  if (nested?.existing_file?.id) {
    return {
      message: typeof body.message === "string" ? body.message : undefined,
      existing_file: nested.existing_file,
    };
  }

  const detail = body.detail;
  if (typeof detail === "string") {
    return { message: detail };
  }
  if (detail && typeof detail === "object") {
    const payload = detail as DuplicateUploadDetail;
    if (payload.existing_file?.id) {
      return {
        message: payload.message ?? (typeof body.message === "string" ? body.message : undefined),
        existing_file: payload.existing_file,
      };
    }
    if (payload.message) return { message: payload.message };
  }

  if (typeof body.message === "string") {
    return { message: body.message };
  }
  return { message: "该文件内容已上传过，请勿重复上传" };
}

export type UploadAssistantFileResult = {
  meta: ChatFileMeta;
  duplicate: boolean;
  message?: string;
};

export async function lookupDuplicateUploadedFile(filename: string) {
  const res = await api.get("/assistant/files/lookup", { params: { filename } });
  return res.data.data as ChatFileMeta;
}

export async function getUploadedFileById(fileId: string) {
  const res = await api.get(`/assistant/files/${fileId}`);
  return res.data.data as ChatFileMeta;
}

export async function uploadAssistantFile(
  file: File,
  onProgress?: (percent: number) => void
): Promise<UploadAssistantFileResult> {
  const form = new FormData();
  form.append("file", file);
  const res = await api.post("/assistant/upload", form, {
    headers: { "Content-Type": "multipart/form-data" },
    validateStatus: (status) => status === 200 || status === 409,
    onUploadProgress: (e) => {
      if (!onProgress || !e.total) return;
      const raw = Math.round((e.loaded / e.total) * 100);
      onProgress(Math.min(raw, 99));
    }
  });
  if (res.status === 409) {
    const body = res.data as {
      message?: string;
      detail?: string | DuplicateUploadDetail;
      data?: { existing_file?: ChatFileMeta };
    };
    let existing =
      body.data?.existing_file ??
      (typeof body.detail === "object" ? body.detail.existing_file : undefined);
    const message =
      body.message ??
      (typeof body.detail === "string" ? body.detail : body.detail?.message) ??
      "该文件内容已上传过，请勿重复上传";
    if (!existing?.id) {
      const hint = extractFilenameFromDuplicateMessage(message);
      if (hint) {
        try {
          existing = await lookupDuplicateUploadedFile(hint);
        } catch {
          /* 旧后端无 lookup 时由页面层继续回退 */
        }
      }
    }
    if (existing?.id) {
      return { meta: existing, duplicate: true, message };
    }
    const err = new Error(message) as Error & { isAxiosError?: boolean; response?: { status: number; data: unknown } };
    err.isAxiosError = true;
    err.response = { status: 409, data: body };
    throw err;
  }
  return { meta: res.data.data as ChatFileMeta, duplicate: false };
}

export async function listTasks(conversationId: string) {
  const res = await api.get("/assistant/tasks", { params: { conversation_id: conversationId } });
  return res.data.data as ExtractedTask[];
}

export async function createTask(body: {
  conversation_id: string;
  text: string;
  team?: string;
  owner?: string;
  due?: string;
}) {
  const res = await api.post("/assistant/tasks", body);
  return res.data.data as ExtractedTask;
}

export async function extractTasks(conversationId: string) {
  const res = await api.post("/assistant/tasks/extract", null, {
    params: { conversation_id: conversationId }
  });
  return res.data.data as {
    source: string;
    tasks: ExtractedTask[];
    auto_completed?: ExtractedTask[];
  };
}

export async function autoCompleteTasks(conversationId: string) {
  const res = await api.post("/assistant/tasks/auto-complete", null, {
    params: { conversation_id: conversationId }
  });
  return res.data.data as ExtractedTask[];
}

export async function updateTask(
  id: string,
  body: { done?: boolean; text?: string; team?: string; owner?: string; due?: string }
) {
  const res = await api.patch(`/assistant/tasks/${id}`, body);
  return res.data.data as ExtractedTask;
}

export async function deleteTask(id: string) {
  const res = await api.delete(`/assistant/tasks/${id}`);
  return res.data.data as { id: string };
}

export type StreamHandlers = {
  onMeta?: (conversationId: string) => void;
  onDelta?: (text: string) => void;
  onDone?: (payload: {
    conversation_id: string;
    message_id: string;
    content: string;
    tool?: string;
    next_action?: string | null;
    artifacts?: Array<{ name: string; size?: number; url?: string; object_key?: string; content_type?: string }>;
    /** 工具结构化输出（如考勤 skip_auto_docx） */
    output?: Record<string, unknown> | null;
  }) => void | Promise<void>;
  onError?: (message: string) => void;
  /** 用户主动中断或连接被 abort */
  onAbort?: () => void;
};

function isAbortError(err: unknown): boolean {
  if (!err || typeof err !== "object") return false;
  return (err as { name?: string }).name === "AbortError";
}

export async function streamChat(
  body: {
    message: string;
    conversation_id?: string | null;
    file_ids?: string[];
    reply_style?: string;
    /** 手动指定工具（跳过意图识别） */
    force_tool?: string;
    /** 上网功能：仍做意图识别，仅增强通用对话为联网搜索 */
    web_search?: boolean;
  },
  handlers: StreamHandlers,
  signal?: AbortSignal
) {
  // abort 可能在 fetch / read / cancel 多处触发，只回调一次，避免重复打 stopped
  let abortedNotified = false;
  const notifyAbort = () => {
    if (abortedNotified) return;
    abortedNotified = true;
    handlers.onAbort?.();
  };

  if (signal?.aborted) {
    notifyAbort();
    return;
  }

  let res: Response;
  try {
    res = await fetchWithAuth("/api/v1/assistant/chat", {
      method: "POST",
      headers: {
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ ...body, stream: true }),
      signal
    });
  } catch (err) {
    if (signal?.aborted || isAbortError(err)) {
      notifyAbort();
      return;
    }
    handlers.onError?.(err instanceof Error ? err.message : "网络请求失败");
    return;
  }

  if (signal?.aborted) {
    notifyAbort();
    return;
  }

  if (!res.ok) {
    const text = await res.text();
    let detailText = text || `HTTP ${res.status}`;
    try {
      const parsed = JSON.parse(text) as { detail?: unknown };
      if (typeof parsed.detail === "string" && parsed.detail.trim()) {
        detailText = parsed.detail.trim();
      }
    } catch {
      /* keep raw */
    }
    // 换账号/重登后本地仍挂着旧会话 id：后端返回「会话不存在」。自动丢掉 id 开新会话重试一次。
    const staleConv =
      res.status === 404 &&
      Boolean(body.conversation_id) &&
      detailText.includes("会话不存在");
    if (staleConv) {
      return streamChat(
        { ...body, conversation_id: null },
        handlers,
        signal
      );
    }
    handlers.onError?.(detailText);
    return;
  }

  const reader = res.body?.getReader();
  if (!reader) {
    handlers.onError?.("浏览器不支持流式响应");
    return;
  }

  const decoder = new TextDecoder();
  let buffer = "";

  // 卡在 reader.read() 时也要立刻取消（否则生图等长请求看起来「停止无效」）
  const onAbortSignal = () => {
    void reader.cancel().catch(() => undefined);
    notifyAbort();
  };
  signal?.addEventListener("abort", onAbortSignal, { once: true });

  try {
    if (signal?.aborted) {
      await reader.cancel().catch(() => undefined);
      notifyAbort();
      return;
    }
    while (true) {
      if (signal?.aborted) {
        await reader.cancel().catch(() => undefined);
        notifyAbort();
        return;
      }
      let chunk: ReadableStreamReadResult<Uint8Array>;
      try {
        chunk = await reader.read();
      } catch (err) {
        if (signal?.aborted || isAbortError(err)) {
          notifyAbort();
          return;
        }
        throw err;
      }
      const { done, value } = chunk;
      if (done) break;
      // 用户已点停止：丢弃后续缓冲，避免 UI 又被刷出内容
      if (signal?.aborted || abortedNotified) {
        await reader.cancel().catch(() => undefined);
        notifyAbort();
        return;
      }
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop() || "";
      for (const part of parts) {
        if (signal?.aborted || abortedNotified) {
          await reader.cancel().catch(() => undefined);
          notifyAbort();
          return;
        }
        const line = part.trim();
        if (!line.startsWith("data:")) continue;
        const json = line.slice(5).trim();
        try {
          const payload = JSON.parse(json) as {
            type: string;
            conversation_id?: string;
            content?: string;
            message?: string;
            message_id?: string;
            tool?: string;
            next_action?: string | null;
            artifacts?: Array<{ name: string; size?: number; url?: string; object_key?: string; content_type?: string }>;
            output?: Record<string, unknown> | null;
          };
          if (payload.type === "meta" && payload.conversation_id) {
            handlers.onMeta?.(payload.conversation_id);
          } else if (payload.type === "delta" && payload.content) {
            handlers.onDelta?.(payload.content);
          } else if (payload.type === "done") {
            await handlers.onDone?.({
              conversation_id: payload.conversation_id || "",
              message_id: payload.message_id || "",
              content: payload.content || "",
              tool: payload.tool,
              next_action: payload.next_action,
              artifacts: payload.artifacts,
              output: payload.output ?? null
            });
          } else if (payload.type === "error") {
            handlers.onError?.(payload.message || "流式调用失败");
          }
        } catch {
          // ignore malformed chunk
        }
      }
    }
  } catch (err) {
    if (signal?.aborted || isAbortError(err)) {
      notifyAbort();
      return;
    }
    handlers.onError?.(err instanceof Error ? err.message : "流式读取失败");
  } finally {
    signal?.removeEventListener("abort", onAbortSignal);
    try {
      reader.releaseLock();
    } catch {
      // ignore
    }
  }
}

export type PptSlideImage = {
  filename?: string;
  url?: string;
  keyword?: string;
  source?: string;
  category?: string;
  provider?: string;
  attribution?: string;
  search_query?: string;
  remote_url?: string;
  landing?: string;
};

export type PptSlide = {
  page?: number;
  title: string;
  content?: string;
  bullets?: string[];
  notes?: string;
  image?: PptSlideImage;
  layout?:
    | "cover"
    | "toc"
    | "content"
    | "comparison"
    | "chart"
    | "summary"
    | "closing"
    | "card-grid"
    | "layers"
    | "timeline"
    | "kpi-trend";
};

export async function generatePptOutline(payload: {
  title: string;
  pages: number;
  style: string;
  reference_text?: string;
  /** brief=仅要点；detailed=要点+每页详细正文 */
  detail_level?: "brief" | "detailed";
}) {
  const res = await api.post("/ppt/outline", payload, { timeout: PPT_LLM_TIMEOUT_MS });
  return res.data.data as {
    title: string;
    subtitle?: string;
    slides: PptSlide[];
    warning?: string;
    detail_level?: string;
  };
}

export async function generatePptNotes(payload: {
  title: string;
  style: string;
  page: number;
  total: number;
  slide_title: string;
  bullets?: string[];
  content?: string;
}) {
  const res = await api.post("/ppt/notes", payload, { timeout: PPT_LLM_TIMEOUT_MS });
  const body = res.data as { code?: number; message?: string; data?: { notes?: string; page?: number } };
  const notes = (body?.data?.notes || "").trim();
  if (body?.code !== 0 || !notes) {
    throw new Error(body?.message || "演讲备注生成失败，请稍后重试");
  }
  return { notes, page: body.data?.page ?? payload.page };
}

export async function illustratePpt(payload: {
  title: string;
  style: string;
  slides: PptSlide[];
  outline?: { title: string; subtitle?: string; slides: PptSlide[] };
}) {
  const res = await api.post("/ppt/illustrate", payload, { timeout: PPT_ILLUSTRATE_TIMEOUT_MS });
  return {
    ...(res.data.data as {
      title: string;
      subtitle?: string;
      slides: PptSlide[];
      illustrated_count: number;
      web_count?: number;
      generated_count?: number;
      style?: string;
    }),
    warning: typeof res.data.warning === "string" ? res.data.warning : undefined,
  };
}

/** 单页配图/换图（素材推荐），使用真实页码，避免整册 illustrate 的 index=0 跳过问题 */
export async function illustratePptSlide(payload: {
  title?: string;
  page: number;
  style: string;
  slide: PptSlide;
  exclude_urls?: string[];
  refresh?: boolean;
}) {
  try {
    const res = await api.post("/ppt/illustrate-slide", payload, { timeout: PPT_ILLUSTRATE_TIMEOUT_MS });
    const body = res.data as {
      code?: number;
      message?: string;
      warning?: string;
      data?: { image?: PptSlideImage; page?: number };
    };
    return {
      image: body.data?.image,
      page: body.data?.page ?? payload.page,
      warning: typeof body.warning === "string" ? body.warning : undefined,
    };
  } catch (err) {
    const status = (err as { response?: { status?: number } })?.response?.status;
    // 旧后端或热重载未挂上单页接口时，回退到整册配图（前面垫一页封面，避免 index=0 被跳过）
    if (status !== 404) throw err;
    const pad: PptSlide = { title: "封面", bullets: ["配图占位"], layout: "cover" };
    const target: PptSlide = { ...payload.slide };
    delete (target as { image?: PptSlideImage }).image;
    const fallback = await illustratePpt({
      title: payload.slide.title || "演示文稿",
      style: payload.style,
      slides: [pad, target],
      outline: {
        title: payload.slide.title || "演示文稿",
        slides: [pad, target],
      },
    });
    const image = fallback.slides?.[1]?.image;
    return {
      image,
      page: payload.page,
      warning: image ? undefined : fallback.warning || "未匹配到新的配图",
    };
  }
}

export async function generatePpt(payload: {
  title: string;
  pages: number;
  style: string;
  outline?: {
    title: string;
    subtitle?: string;
    slides: PptSlide[];
  };
  with_images?: boolean;
}) {
  const res = await api.post("/ppt/generate", payload, { timeout: PPT_LLM_TIMEOUT_MS });
  return res.data.data as {
    task_id: string;
    agent: string;
    status: string;
    output: { title?: string; pages?: number };
    artifacts: Array<{ name: string; url: string }>;
    download_url?: string;
    filename?: string;
    warning?: string;
    notes_warnings?: string[];
  };
}
