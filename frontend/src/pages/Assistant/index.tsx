import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ClipboardEvent,
  type Dispatch,
  type SetStateAction,
} from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  AudioOutlined,
  BarChartOutlined,
  CheckCircleFilled,
  ClockCircleOutlined,
  CopyOutlined,
  DeleteOutlined,
  DownloadOutlined,
  EditOutlined,
  EyeOutlined,
  FileExcelOutlined,
  FileImageOutlined,
  FileMarkdownOutlined,
  FilePptOutlined,
  FileSearchOutlined,
  FileTextOutlined,
  FileWordOutlined,
  FolderOutlined,
  GlobalOutlined,
  LeftOutlined,
  MoreOutlined,
  PaperClipOutlined,
  PlusOutlined,
  PushpinOutlined,
  RightOutlined,
  SendOutlined,
  SettingOutlined,
  ShareAltOutlined,
  StopOutlined,
  ToolOutlined,
  TranslationOutlined,
  UserOutlined
} from "@ant-design/icons";
import { Avatar, Button, Checkbox, Divider, Drawer, Dropdown, Input, Modal, Progress, Radio, Switch, Tag, Typography, Upload, message as antMessage } from "antd";
import type { MenuProps } from "antd";
import {
  createConversation,
  createShareLink,
  createTask,
  deleteConversation,
  extractTasks as extractTasksApi,
  getAssistantConfig,
  getConversation,
  listAssistantTools,
  listConversations,
  listTasks,
  streamChat,
  updateConversation,
  updateTask,
  uploadAssistantFile,
  parseDuplicateUploadError,
  lookupDuplicateUploadedFile,
  getUploadedFileById
} from "../../services/assistant";
import type { AssistantToolMeta, DuplicateUploadDetail } from "../../services/assistant";
import { useAssistantStore } from "../../stores/assistant";
import { ALL_SKILL_TITLES, useAssistantPrefsStore } from "../../stores/assistantPrefs";
import { useNotificationStore } from "../../stores/notifications";
import type { ChatFileMeta, ChatMessage } from "../../types/assistant";
import type { ConversationSummary } from "../../types/assistant";
import { fetchWithAuth, getAuthHeaders, buildAssistantPath, downloadWithAuth } from "../../utils/ownerId";
import { parseAssistantPptOutline, savePptDraft } from "../../utils/pptDraft";

// ────────────────────── 常量 ──────────────────────

const WEEKLY_REPORT_PROMPT =
  "请帮我写一份完整周报，不要只给大纲或带 XXXX 占位符的空模板。直接输出可提交的正文，包含：汇报周期（请用本周实际日期，从周一到今天）、汇报人、本周工作总结（分条写具体成果）、进行中事项、下周计划、问题与风险。语气正式、内容充实；若未提供真实工作数据，请以企业「AI 办公助手」本周研发工作为示范撰写一份完整周报。";

const MEETING_SUMMARY_PROMPT =
  "请根据当前对话上下文（若上文有会议记录、讨论内容或上传文件摘要，请优先使用）总结会议纪要。输出结构化 Markdown，包含：会议主题、时间（未知则写「待确认」）、参会人员（未知则写「待确认」）、核心结论、讨论要点（分条）、待办事项（任务/负责人/截止时间，未知填「待分配」「待定」）。不要编造原文没有的信息；若上下文不足，请说明需要补充哪些材料后再总结。";

const MEETING_SUMMARY_TEMPLATE =
  "请总结以下会议内容：\n\n【会议主题】\n（填写）\n\n【时间 / 参会人】\n（可写「待确认」）\n\n【讨论记录】\n1. \n2. \n3. \n\n【已达成结论 / 待办】\n- ";

const ANALYZE_DOC_PROMPT =
  "请分析我上传的文档：提取核心摘要、关键要点、主题标签，并给出可执行的洞察建议。若尚未上传文件，请提示我先上传 PDF/Word/文本。";

const TRANSLATE_PROMPT =
  "请翻译以下内容；若未指定目标语言，默认译为中文。只输出译文。";

const TRANSLATE_FILE_PROMPT =
  "请将我上传的文件内容翻译成目标语言；若未指定目标语言，默认译为中文。只输出译文。";

const QUICK_CHIPS = [
  "写周报",
  "总结会议纪要",
  "分析文档",
  "翻译内容",
  "文生图",
  "图生图",
  "生成 PPT",
  "知识库问答",
  "出勤洞察",
];

const TEXT_TO_IMAGE_PROMPT =
  "请根据以下描述生成一张图片：\n";
const IMAGE_TO_IMAGE_PROMPT =
  "请根据我上传的参考图进行图生图改图：\n";

const ALLOWED_EXTENSIONS = new Set([
  "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx",
  "txt", "md", "csv", "png", "jpg", "jpeg", "gif", "webp", "json",
  // 音频可上传；分析文档不会转写音频内容
  // 注意：不包含 svg（与后端 H-05 一致，防 XSS）
  "mp3", "wav", "m4a", "aac", "flac", "ogg", "opus", "amr", "wma", "webm",
]);
const MAX_UPLOAD_SIZE = 50 * 1024 * 1024;
/** 位图上传上限（与后端 MAX_IMAGE_UPLOAD_SIZE 对齐） */
const MAX_IMAGE_UPLOAD_SIZE = 15 * 1024 * 1024;
/** 图文混贴插入纯文本上限，避免超大剪贴板卡死页面 */
const PASTE_TEXT_MAX_CHARS = 100_000;
const IMAGE_UPLOAD_EXTS = new Set(["png", "jpg", "jpeg", "gif", "webp"]);
/** 粘贴图片：MIME → 扩展名（与 ALLOWED_EXTENSIONS 交叉校验；不含 svg） */
const PASTE_IMAGE_MIME_EXT: Record<string, string> = {
  "image/png": "png",
  "image/jpeg": "jpg",
  "image/jpg": "jpg",
  "image/gif": "gif",
  "image/webp": "webp",
};
const AUDIO_UPLOAD_EXTS = new Set([
  "mp3", "wav", "m4a", "aac", "flac", "ogg", "opus", "amr", "wma", "webm",
]);

/** 将剪贴板图片规范化为带可靠文件名的 File（避免 image.png / 无扩展名踩坑） */
function fileFromClipboardImage(blob: Blob, mimeHint?: string): File | null {
  const mime = (mimeHint || blob.type || "image/png").toLowerCase().split(";")[0].trim();
  const ext = PASTE_IMAGE_MIME_EXT[mime];
  if (!ext || !ALLOWED_EXTENSIONS.has(ext)) return null;
  // 交叉校验：Blob 声明的 type 若存在且为 image/*，须与映射一致
  const blobMime = (blob.type || "").toLowerCase().split(";")[0].trim();
  if (blobMime && blobMime.startsWith("image/") && !PASTE_IMAGE_MIME_EXT[blobMime]) {
    return null;
  }
  if (blobMime && PASTE_IMAGE_MIME_EXT[blobMime] && PASTE_IMAGE_MIME_EXT[blobMime] !== ext) {
    return null;
  }
  // 拒绝 SVG（即使被标成其它 MIME，也靠后续魔数再拦）
  if (mime.includes("svg") || blobMime.includes("svg")) return null;
  const name = `paste-${Date.now()}-${Math.random().toString(36).slice(2, 8)}.${ext}`;
  return new File([blob], name, { type: mime });
}

/** 读取文件头魔数，判断是否为常见位图（与后端 looks_like_image 对齐） */
async function blobLooksLikeImage(blob: Blob): Promise<boolean> {
  try {
    const buf = new Uint8Array(await blob.slice(0, 12).arrayBuffer());
    if (buf.length < 12) return false;
    if (
      buf[0] === 0x89 && buf[1] === 0x50 && buf[2] === 0x4e && buf[3] === 0x47 &&
      buf[4] === 0x0d && buf[5] === 0x0a && buf[6] === 0x1a && buf[7] === 0x0a
    ) {
      return true;
    }
    if (buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) return true;
    if (
      buf[0] === 0x47 && buf[1] === 0x49 && buf[2] === 0x46 && buf[3] === 0x38 &&
      (buf[4] === 0x37 || buf[4] === 0x39) && buf[5] === 0x61
    ) {
      return true;
    }
    if (
      buf[0] === 0x52 && buf[1] === 0x49 && buf[2] === 0x46 && buf[3] === 0x46 &&
      buf[8] === 0x57 && buf[9] === 0x45 && buf[10] === 0x42 && buf[11] === 0x50
    ) {
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

function uploadedFileContentUrl(fileId: string) {
  return `/api/v1/assistant/files/${encodeURIComponent(fileId)}/content`;
}

function isPreviewableImageFile(filename: string, contentType?: string) {
  if (/\.(png|jpe?g|webp|gif)$/i.test(filename || "")) return true;
  const ct = (contentType || "").toLowerCase();
  return (
    ct.startsWith("image/") &&
    !ct.includes("svg") &&
    /\b(png|jpe?g|jpg|webp|gif)\b/.test(ct)
  );
}

function collectClipboardImageFiles(clipboardData: DataTransfer): File[] {
  const out: File[] = [];
  // 用「来源 + 下标 + 规范化文件名」去重，避免同 MIME/同大小误丢第二张图
  const seen = new Set<string>();
  const pushUnique = (file: File | null, source: string, index: number) => {
    if (!file || file.size <= 0) return;
    const key = `${source}:${index}:${file.name}:${file.type}:${file.size}`;
    if (seen.has(key)) return;
    seen.add(key);
    out.push(file);
  };

  const itemList = Array.from(clipboardData.items ?? []);
  itemList.forEach((item, index) => {
    if (item.kind !== "file" || !item.type.startsWith("image/")) return;
    const raw = item.getAsFile();
    pushUnique(raw ? fileFromClipboardImage(raw, item.type) : null, "item", index);
  });
  // 部分环境 items 为空但 files 有图；仅在 items 未产出时回落，避免同一张图双计
  if (out.length === 0) {
    Array.from(clipboardData.files ?? []).forEach((raw, index) => {
      if (!raw.type.startsWith("image/")) return;
      pushUnique(fileFromClipboardImage(raw, raw.type), "file", index);
    });
  }
  return out;
}

/** 剪贴板是否声明了图片（用于「有图但读不出」时提示，避免乱码进输入框） */
function clipboardClaimsImage(clipboardData: DataTransfer): boolean {
  for (const item of Array.from(clipboardData.items ?? [])) {
    if (item.kind === "file" && item.type.startsWith("image/")) return true;
  }
  for (const file of Array.from(clipboardData.files ?? [])) {
    if (file.type.startsWith("image/")) return true;
  }
  return false;
}

/** 在受控 TextArea 光标处插入纯文本（图文混贴 / 读图失败时保留文字） */
function insertPlainTextAtCursor(
  target: HTMLTextAreaElement,
  plain: string,
  setValue: (updater: (prev: string) => string) => void,
  fallbackLen: number
) {
  if (!plain) return;
  let text = plain;
  if (text.length > PASTE_TEXT_MAX_CHARS) {
    text = text.slice(0, PASTE_TEXT_MAX_CHARS);
    antMessage.warning(`粘贴文本过长，已截断至 ${PASTE_TEXT_MAX_CHARS} 字符`);
  }
  const start = target.selectionStart ?? fallbackLen;
  const end = target.selectionEnd ?? start;
  setValue((prev) => prev.slice(0, start) + text + prev.slice(end));
  const nextPos = start + text.length;
  requestAnimationFrame(() => {
    try {
      target.setSelectionRange(nextPos, nextPos);
    } catch {
      /* ignore */
    }
  });
}
// AI 回复长度达到该值（含）时，自动生成 docx 文档卡片
const DOCX_MIN_LENGTH = 150;
const HISTORY_PREVIEW_LIMIT = 6;

const CHIP_PROMPTS: Record<string, string> = {
  写周报: WEEKLY_REPORT_PROMPT,
  总结会议纪要: MEETING_SUMMARY_PROMPT,
  分析文档: ANALYZE_DOC_PROMPT,
  翻译内容: TRANSLATE_PROMPT,
  文生图: TEXT_TO_IMAGE_PROMPT,
  图生图: IMAGE_TO_IMAGE_PROMPT,
  知识库问答: "查一下公司制度相关资料",
};

/** 上方快捷标签 ↔ 后端 Tool 名称 */
const CHIP_TOOL_MAP: Record<string, string> = {
  写周报: "chat_tool",
  总结会议纪要: "summary_tool",
  分析文档: "document_tool",
  翻译内容: "translate_tool",
  文生图: "image_gen_tool",
  图生图: "image_gen_tool",
  知识库问答: "rag_tool",
  出勤洞察: "attendance_tool",
};

function extractFilenameFromDuplicateMessage(message: string): string | null {
  const matched = message.match(/[「']([^」']+)[」']/);
  return matched?.[1]?.trim() || null;
}

function findLatestFileIdInMessages(messages: ChatMessage[]): string | undefined {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const ids = messages[i].file_ids ?? [];
    if (ids.length > 0) return ids[ids.length - 1];
    const files = messages[i].files ?? [];
    if (files.length > 0) return files[files.length - 1].id;
  }
  return undefined;
}

async function resolveDuplicateExistingFileAsync(
  duplicate: DuplicateUploadDetail,
  messages: ChatMessage[]
): Promise<ChatFileMeta | undefined> {
  if (duplicate.existing_file?.id) return duplicate.existing_file;
  const hint = duplicate.message ? extractFilenameFromDuplicateMessage(duplicate.message) : null;
  if (hint) {
    try {
      return await lookupDuplicateUploadedFile(hint);
    } catch {
      /* lookup 失败时继续回退 */
    }
  }
  const latestId = findLatestFileIdInMessages(messages);
  if (latestId) {
    try {
      return await getUploadedFileById(latestId);
    } catch {
      /* 回退到本地消息附件 */
    }
  }
  return findLatestFileInMessages(messages);
}

function findLatestFileInMessages(messages: ChatMessage[]): ChatFileMeta | undefined {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const files = messages[i].files ?? [];
    if (files.length > 0) return files[files.length - 1];
  }
  return undefined;
}

function quickChipForTool(toolName: string | null | undefined): string | null {
  if (!toolName) return null;
  for (const [chip, name] of Object.entries(CHIP_TOOL_MAP)) {
    if (name === toolName) return chip;
  }
  return null;
}

function findAssistantTool(name: string, tools: AssistantToolMeta[]): AssistantToolMeta | null {
  return tools.find((t) => t.name === name) ?? FALLBACK_ASSISTANT_TOOLS.find((t) => t.name === name) ?? null;
}

/** 工具列表 API 不可用时的兜底（与后端 TOOL_NAMES 一致） */
const FALLBACK_ASSISTANT_TOOLS: AssistantToolMeta[] = [
  { name: "chat_tool", label: "通用对话", hint: "写周报、问答、写作等", description: "" },
  { name: "summary_tool", label: "总结纪要", hint: "提炼要点与待办事项", description: "" },
  { name: "translate_tool", label: "翻译润色", hint: "多语种互译（默认译为中文）", description: "" },
  { name: "ppt_tool", label: "生成 PPT", hint: "生成大纲并导出幻灯片", description: "" },
  { name: "document_tool", label: "分析文档", hint: "理解 PDF / Word 等上传文件", description: "", requires_files: true },
  { name: "image_gen_tool", label: "生成图片", hint: "文生图 / 图生图；多张参考图分别出图（单次最多 3 张）", description: "" },
  { name: "rag_tool", label: "知识库问答", hint: "检索企业制度与内部资料", description: "" },
  { name: "browser_tool", label: "联网搜索", hint: "检索公开新闻与网页资料", description: "" },
  { name: "excel_tool", label: "Excel 分析", hint: "解析表格并输出数据洞察", description: "", requires_files: true },
  { name: "attendance_tool", label: "出勤洞察", hint: "按权限查本人/团队/全员出勤，引导补卡", description: "" },
  { name: "agent_router_tool", label: "多 Agent 协同", hint: "复杂任务拆解与协同执行", description: "" }
];

// ────────────────────── 推荐技能配置 ──────────────────────

const SKILL_LIST = [
  { title: "写周报", desc: "自动生成结构化周报", icon: FileTextOutlined, color: "#246BFE", prompt: WEEKLY_REPORT_PROMPT },
  { title: "总结会议纪要", desc: "提炼重点与待办事项", icon: FileWordOutlined, color: "#22C55E", prompt: MEETING_SUMMARY_PROMPT },
  { title: "分析文档", desc: "提取关键信息与洞察", icon: FileSearchOutlined, color: "#8B5CF6", prompt: ANALYZE_DOC_PROMPT },
  { title: "翻译内容", desc: "默认译为中文，可指定目标语言", icon: TranslationOutlined, color: "#F59E0B", prompt: TRANSLATE_PROMPT },
  { title: "文生图", desc: "按文字描述生成图片", icon: FileImageOutlined, color: "#A855F7", prompt: TEXT_TO_IMAGE_PROMPT },
  { title: "图生图", desc: "上传参考图后改图出图", icon: FileImageOutlined, color: "#EC4899", prompt: IMAGE_TO_IMAGE_PROMPT },
  { title: "生成PPT", desc: "根据主题生成幻灯片", icon: FilePptOutlined, color: "#EF4444", path: "/ppt" },
  { title: "数据分析", desc: "数据解读与可视化", icon: BarChartOutlined, color: "#0EA5E9", path: "/data" },
  {
    title: "出勤洞察",
    desc: "选中后提问：如「我今日出勤」「团队本月出勤」",
    icon: ClockCircleOutlined,
    color: "#0F766E"
  }
];

const GREETING =
  "您好，我是您的 AI 办公助手，有什么可以帮您的吗？\n您可以尝试：写周报、总结会议纪要、分析文档、翻译内容、出勤洞察、文生图、图生图 等任务。";

// ────────────────────── 工具函数 ──────────────────────

function getFileIcon(filename: string) {
  const ext = filename.split(".").pop()?.toLowerCase() ?? "";
  if (["jpg", "jpeg", "png", "gif", "webp"].includes(ext)) return { icon: FileImageOutlined, color: "#8B5CF6", bg: "#F3F0FF", label: "图片" };
  if (["mp3", "wav", "m4a", "aac", "flac", "ogg", "opus", "amr", "wma", "webm"].includes(ext)) {
    return { icon: AudioOutlined, color: "#0EA5E9", bg: "#F0F9FF", label: "音频" };
  }
  if (["ppt", "pptx"].includes(ext)) return { icon: FilePptOutlined, color: "#EF4444", bg: "#FEF2F2", label: "PPT" };
  if (["xls", "xlsx"].includes(ext)) return { icon: FileExcelOutlined, color: "#10B981", bg: "#ECFDF5", label: "Excel" };
  if (["doc", "docx"].includes(ext)) return { icon: FileWordOutlined, color: "#246BFE", bg: "#EFF6FF", label: "Word" };
  if (["md"].includes(ext)) return { icon: FileMarkdownOutlined, color: "#6366F1", bg: "#EEF2FF", label: "Markdown" };
  if (["pdf"].includes(ext)) return { icon: FileTextOutlined, color: "#EF4444", bg: "#FEF2F2", label: "PDF" };
  return { icon: FileTextOutlined, color: "#64748B", bg: "#F8FAFC", label: "文件" };
}

function formatSize(size: number) {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

function formatTime(date: Date) {
  return date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

function previewConversationTitle(text: string): string {
  const t = text.trim().slice(0, 40);
  return t || "新对话";
}

/**
 * 折叠同一轮里连续重复的 stopped 助手气泡。
 * 取消生成时后端曾可能双写，刷新后会出现两条「未生成内容 / 已停止生成」。
 */
function dedupeStoppedAssistantMessages(messages: ChatMessage[]): ChatMessage[] {
  const result: ChatMessage[] = [];
  for (const msg of messages) {
    const prev = result[result.length - 1];
    if (
      prev &&
      prev.role === "assistant" &&
      msg.role === "assistant" &&
      Boolean(prev.stopped) &&
      Boolean(msg.stopped) &&
      (prev.content || "").trim() === (msg.content || "").trim()
    ) {
      // 保留后一条（通常带服务端真实 id）
      result[result.length - 1] = msg;
      continue;
    }
    result.push(msg);
  }
  return result;
}

// ────────────────────── 头像组件 ──────────────────────

function AIAssistantAvatar() {
  return (
    <img
      src="/ai-avatar.svg"
      alt="AI 助手"
      className="w-9 h-9 rounded-full shrink-0 object-cover bg-white"
    />
  );
}

function UserAvatar() {
  return (
    <Avatar size={36} icon={<UserOutlined />} className="!bg-[#246BFE] shrink-0" />
  );
}

// ────────────────────── 文档生成 API ──────────────────────

async function generateDocx(
  title: string,
  content: string,
  opts?: { messageId?: string; conversationId?: string }
): Promise<ChatFileMeta> {
  const res = await fetchWithAuth("/api/v1/assistant/docx/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      title,
      content,
      message_id: opts?.messageId,
      conversation_id: opts?.conversationId
    })
  });
  if (!res.ok) throw new Error("文档生成失败");
  const { data } = await res.json();
  return { id: data.name, filename: data.name, size: data.size, url: data.url };
}

function artifactToMeta(art: {
  name?: string;
  filename?: string;
  size?: number;
  url?: string;
  content_type?: string;
}): ChatFileMeta | null {
  const filename = art.name || art.filename || "";
  if (!filename) return null;
  return {
    id: filename,
    filename,
    size: art.size ?? 0,
    url: art.url,
    content_type: art.content_type
  };
}

/** 与后端 SAFE_ARTIFACT_NAME 对齐，下载前校验，拒绝畸形文件名 */
const SAFE_PPT_NAME = /^(?:ppt)_[a-f0-9-]{8,36}\.pptx$/i;
const SAFE_DOCX_NAME = /^(?:docx)_[a-f0-9-]{8,36}\.docx$/i;
const SAFE_IMG_NAME = /^(?:img)_[a-f0-9-]{8,36}\.(?:png|jpg|jpeg|webp|gif)$/i;

function isSafePptName(name: string) {
  return SAFE_PPT_NAME.test(name);
}

function isSafeDocxName(name: string) {
  return SAFE_DOCX_NAME.test(name);
}

function isSafeImgName(name: string) {
  return SAFE_IMG_NAME.test(name);
}

function isPptFilename(name: string) {
  return /\.pptx?$/i.test(name);
}

function isDocxFilename(name: string) {
  return /\.docx?$/i.test(name);
}

function isImageFilename(name: string) {
  return /\.(png|jpe?g|webp|gif)$/i.test(name);
}

function extractPptNameFromContent(content: string): string | null {
  const m = content.match(/ppt_[a-f0-9-]{8,36}\.pptx/i);
  return m ? m[0] : null;
}

function extractImgNamesFromContent(content: string): string[] {
  const names = content.match(/img_[a-f0-9-]{8,36}\.(?:png|jpe?g|webp|gif)/gi) || [];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of names) {
    const name = raw.toLowerCase();
    if (seen.has(name) || !isSafeImgName(name)) continue;
    seen.add(name);
    out.push(name);
  }
  return out;
}

/** HMR / 旧状态可能把单张 meta 写成对象；统一成数组，避免 .map/.length 静默丢卡 */
function asImageList(value: unknown): ChatFileMeta[] {
  if (!value) return [];
  if (Array.isArray(value)) {
    return value.filter((x): x is ChatFileMeta => Boolean(x && typeof x === "object"));
  }
  if (typeof value === "object" && value !== null && ("filename" in value || "id" in value)) {
    return [value as ChatFileMeta];
  }
  return [];
}

function attachImageCards(
  messageId: string,
  metas: ChatFileMeta[],
  setImageMap: Dispatch<SetStateAction<Record<string, ChatFileMeta[]>>>
) {
  if (!messageId || !metas.length) return false;
  let attached = false;
  setImageMap((prev) => {
    const list = asImageList(prev[messageId]);
    const seen = new Set(list.map((x) => (x.filename || x.id || "").toLowerCase()));
    const next = [...list];
    for (const meta of metas) {
      if (!isSafeImgName(meta.filename)) continue;
      const key = (meta.filename || meta.id || "").toLowerCase();
      if (!key || seen.has(key)) continue;
      seen.add(key);
      next.push(meta);
      attached = true;
    }
    if (!attached) return prev;
    return { ...prev, [messageId]: next };
  });
  return attached;
}

function AuthPreviewImage({
  src,
  alt,
  className = "max-w-full max-h-80 rounded-lg object-contain mx-auto block",
  onClick,
}: {
  src: string;
  alt: string;
  className?: string;
  onClick?: () => void;
}) {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let cancelled = false;
    let objectUrl: string | null = null;
    setFailed(false);
    setBlobUrl(null);
    if (!src) {
      setFailed(true);
      return;
    }
    void (async () => {
      try {
        const res = await fetchWithAuth(src);
        if (!res.ok || cancelled) {
          if (!cancelled) setFailed(true);
          return;
        }
        const blob = await res.blob();
        if (!blob.size) {
          if (!cancelled) setFailed(true);
          return;
        }
        const next = URL.createObjectURL(blob);
        if (cancelled) {
          URL.revokeObjectURL(next);
          return;
        }
        objectUrl = next;
        setBlobUrl(next);
      } catch {
        if (!cancelled) setFailed(true);
      }
    })();
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [src]);
  if (failed) {
    return <div className="text-xs text-slate-400 py-2 text-center shrink-0">预览失败</div>;
  }
  if (!blobUrl) {
    return <div className="text-xs text-slate-400 py-2 text-center shrink-0">…</div>;
  }
  return (
    <img
      src={blobUrl}
      alt={alt}
      className={`${className}${onClick ? " cursor-zoom-in" : ""}`}
      onClick={onClick}
      role={onClick ? "button" : undefined}
      tabIndex={onClick ? 0 : undefined}
      onKeyDown={
        onClick
          ? (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onClick();
              }
            }
          : undefined
      }
    />
  );
}

function attachPptCard(
  messageId: string,
  meta: ChatFileMeta,
  setPptMap: Dispatch<SetStateAction<Record<string, ChatFileMeta>>>
) {
  if (!isSafePptName(meta.filename)) {
    console.warn("忽略不安全 PPT 文件名", meta.filename);
    return false;
  }
  setPptMap((prev) => ({ ...prev, [messageId]: meta }));
  useNotificationStore.getState().push({
    title: "PPT 已生成",
    desc: meta.filename,
    kind: "ppt"
  });
  return true;
}

function buildArtifactMapsFromMessages(
  messages: {
    id: string;
    role: string;
    content: string;
    artifacts?: Array<{
      name?: string;
      filename?: string;
      size?: number;
      url?: string;
      content_type?: string;
    }>;
  }[]
) {
  const docMap: Record<string, ChatFileMeta> = {};
  const pptMap: Record<string, ChatFileMeta> = {};
  const imageMap: Record<string, ChatFileMeta[]> = {};
  const docContentMap: Record<string, string> = {};
  for (const m of messages) {
    if (m.role !== "assistant") continue;
    if (m.artifacts?.length) {
      for (const art of m.artifacts) {
        const meta = artifactToMeta(art);
        if (!meta) continue;
        if (isPptFilename(meta.filename) && isSafePptName(meta.filename)) {
          pptMap[m.id] = meta;
        } else if (
          (isImageFilename(meta.filename) || (meta.content_type || "").startsWith("image/")) &&
          isSafeImgName(meta.filename)
        ) {
          const list = asImageList(imageMap[m.id]);
          if (!list.some((x) => x.filename === meta.filename || x.id === meta.id)) {
            imageMap[m.id] = [...list, meta];
          }
        } else if (
          isDocxFilename(meta.filename) &&
          isSafeDocxName(meta.filename) &&
          !pptMap[m.id] &&
          !asImageList(imageMap[m.id]).length
        ) {
          docMap[m.id] = meta;
          if (m.content) docContentMap[m.id] = m.content;
        }
      }
    }
    if (!pptMap[m.id] && m.content) {
      const name = extractPptNameFromContent(m.content);
      if (name && isSafePptName(name)) {
        pptMap[m.id] = {
          id: name,
          filename: name,
          size: 0,
          url: `/api/v1/ppt/download/${name}`
        };
      }
    }
    // 仅当 artifacts 已有图片时，用正文补全遗漏文件名；禁止仅凭幻觉 img_ 名建 0B 卡片
    if (m.content && asImageList(imageMap[m.id]).length) {
      const names = extractImgNamesFromContent(m.content);
      if (names.length) {
        const list = asImageList(imageMap[m.id]);
        const seen = new Set(list.map((x) => (x.filename || x.id || "").toLowerCase()));
        let changed = false;
        for (const name of names) {
          if (seen.has(name)) continue;
          seen.add(name);
          list.push({
            id: name,
            filename: name,
            size: 0,
            url: `/api/v1/assistant/images/${name}`,
          });
          changed = true;
        }
        if (changed) imageMap[m.id] = list;
      }
    }
    if (pptMap[m.id] || asImageList(imageMap[m.id]).length) {
      delete docMap[m.id];
      delete docContentMap[m.id];
    }
  }
  return { docMap, pptMap, imageMap, docContentMap };
}

function looksLikePptResponse(
  full: string,
  payload?: { tool?: string; artifacts?: Array<{ name?: string }> }
) {
  const text = full || "";
  return (
    payload?.tool === "ppt_tool" ||
    Boolean(extractPptNameFromContent(text)) ||
    (payload?.artifacts || []).some((a) => isPptFilename(a.name || "")) ||
    /第\s*\d+\s*页[：:]/m.test(text) ||
    /(?:幻灯片|PPT|pptx|演示文稿|大纲已生成|下载 PPT|在 PPT Agent|已生成.*ppt)/i.test(text)
  );
}

function looksLikeImageResponse(
  full: string,
  payload?: { tool?: string; artifacts?: Array<{ name?: string; content_type?: string }> }
) {
  return (
    payload?.tool === "image_gen_tool" ||
    (payload?.artifacts || []).some(
      (a) => isImageFilename(a.name || "") || (a.content_type || "").startsWith("image/")
    ) ||
    /(?:文生图|图生图|生图已完成|请查看下方预览)/i.test(full || "")
  );
}

function messageHasPptArtifact(
  message: {
    content?: string;
    artifacts?: Array<{ name?: string; filename?: string }>;
  },
  pptMap: Record<string, ChatFileMeta>,
  messageId?: string
) {
  if (messageId && pptMap[messageId]) return true;
  if (looksLikePptResponse(message.content || "")) return true;
  return (message.artifacts || []).some((a) => isPptFilename(a.name || a.filename || ""));
}

function messageHasImageArtifact(
  message: {
    content?: string;
    artifacts?: Array<{ name?: string; filename?: string; content_type?: string }>;
  },
  imageMap: Record<string, ChatFileMeta[]>,
  messageId?: string
) {
  if (messageId && asImageList(imageMap[messageId]).length > 0) return true;
  if (looksLikeImageResponse(message.content || "")) return true;
  return (message.artifacts || []).some(
    (a) =>
      isImageFilename(a.name || a.filename || "") || (a.content_type || "").startsWith("image/")
  );
}

function shouldOfferWordExport(
  messageId: string,
  content: string,
  pptMap: Record<string, ChatFileMeta>,
  artifacts?: Array<{ name?: string; filename?: string; content_type?: string }>,
  imageMap?: Record<string, ChatFileMeta[]>
) {
  if (!useAssistantPrefsStore.getState().autoGenerateDocx) return false;
  if (!content || content.length < DOCX_MIN_LENGTH) return false;
  if (messageHasPptArtifact({ content, artifacts }, pptMap, messageId)) return false;
  if (messageHasImageArtifact({ content, artifacts }, imageMap || {}, messageId)) return false;
  return true;
}

function canAutoGenerateDocx(content: string) {
  if (!useAssistantPrefsStore.getState().autoGenerateDocx) return false;
  if (useAssistantPrefsStore.getState().replyStyle === "简洁") return false;
  return Boolean(content && content.length >= DOCX_MIN_LENGTH);
}

/** 考勤短统计（标准进/晚进等）不自动生成 Word */
function shouldSkipAttendanceAutoDocx(
  content: string,
  output?: Record<string, unknown> | null,
  nextAction?: string | null
) {
  if (output && typeof output === "object" && !Array.isArray(output)) {
    if (output.skip_auto_docx === true) return true;
    if (output.action === "checkin_category") return true;
  }
  const text = content || "";
  if (nextAction === "open_attendance" && /标准进\s*\d+\s*人/.test(text) && /晚进/.test(text)) {
    return true;
  }
  return false;
}

// ────────────────────── 主组件 ──────────────────────

export default function AssistantPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const {
    conversationId, conversations, messages, pendingFiles, tasks, streaming,
    setConversationId, setConversations, upsertConversation, setMessages, appendMessage, updateLastAssistant, updateLastAssistantId,
    updateLastAssistantArtifacts, appendMessageArtifacts, markLastAssistantStopped, mergeStoppedAssistantFromServer,
    addPendingFile, clearPendingFiles, setTasks, setStreaming
  } = useAssistantStore();

  const [input, setInput] = useState("");
  const listRef = useRef<HTMLDivElement>(null);
  const bootstrapped = useRef(false);
  /** 当前流式请求的中断控制器 */
  const abortRef = useRef<AbortController | null>(null);
  /** 避免 abort 回调与 finally 重复关 streaming / 重复提示 */
  const abortedRef = useRef(false);
  /** 当前轮流式累计正文（供「停止生成」立即落盘展示） */
  const streamAccRef = useRef("");
  /** 停止提示只弹一次（按钮立即停 + onAbort 可能稍后到达） */
  const stopToastShownRef = useRef(false);
  /** 避免同一条消息重复请求 docx 生成 */
  const docGenInFlightRef = useRef<Set<string>>(new Set());
  // 每条消息关联的文档（messageId -> docx artifact）
  const [docMap, setDocMap] = useState<Record<string, ChatFileMeta>>({});
  // 每条消息关联的 PPT（messageId -> pptx artifact）
  const [pptMap, setPptMap] = useState<Record<string, ChatFileMeta>>({});
  // 每条消息关联的生图产物（messageId -> image artifact）
  const [imageMap, setImageMap] = useState<Record<string, ChatFileMeta[]>>({});
  // 每条消息的文档内容（messageId -> markdown content），用于预览
  const [docContentMap, setDocContentMap] = useState<Record<string, string>>({});
  // 预览 Modal
  const [previewDoc, setPreviewDoc] = useState<ChatFileMeta | null>(null);
  const [previewContent, setPreviewContent] = useState<string>("");
  /** 生图大图预览（支持同条消息多图左右切换） */
  const [previewImage, setPreviewImage] = useState<{
    images: ChatFileMeta[];
    index: number;
  } | null>(null);

  useEffect(() => {
    if (!previewImage || previewImage.images.length <= 1) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowLeft") {
        setPreviewImage((cur) =>
          cur && cur.index > 0 ? { ...cur, index: cur.index - 1 } : cur
        );
      } else if (e.key === "ArrowRight") {
        setPreviewImage((cur) =>
          cur && cur.index < cur.images.length - 1
            ? { ...cur, index: cur.index + 1 }
            : cur
        );
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [previewImage]);
  // 生成中状态
  const [generatingDoc, setGeneratingDoc] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [historyAllOpen, setHistoryAllOpen] = useState(false);
  const [historySearch, setHistorySearch] = useState("");
  const [modelLabel, setModelLabel] = useState("加载中…");
  // 手动添加任务 Modal
  const [addTaskOpen, setAddTaskOpen] = useState(false);
  const [addTaskForm, setAddTaskForm] = useState({ text: "", team: "", owner: "", due: "" });
  // 文件上传进度（专门展示区域）
  const [uploadTask, setUploadTask] = useState<{ filename: string; percent: number; label?: string } | null>(null);
  /** 进行中的上传任务数（发送前拦截，避免粘贴未完成就发出去） */
  const [uploadingCount, setUploadingCount] = useState(0);
  /** 串行上传队列，避免并发互相覆盖进度条 */
  const uploadChainRef = useRef(Promise.resolve());
  /** 当前展示进度所属的上传世代，过期回调不再写 UI */
  const uploadEpochRef = useRef(0);
  const uploadMountedRef = useRef(true);
  /** 上网功能：仍做意图识别，仅对通用对话增强联网 */
  const [webSearchEnabled, setWebSearchEnabled] = useState(false);
  /** 手动指定 Tool（调用工具选择器） */
  const [toolPickerOpen, setToolPickerOpen] = useState(false);
  const [assistantTools, setAssistantTools] = useState<AssistantToolMeta[]>(FALLBACK_ASSISTANT_TOOLS);
  const [toolsLoading, setToolsLoading] = useState(false);
  const [selectedTool, setSelectedTool] = useState<AssistantToolMeta | null>(null);
  /** 文生图 / 图生图共用 image_gen_tool，用此区分快捷标签高亮 */
  const [selectedImageChip, setSelectedImageChip] = useState<"文生图" | "图生图" | null>(null);
  /** Excel→PPT 半自动提示（后端未自动串联时） */
  const [nextActionHint, setNextActionHint] = useState<"ppt" | "open_attendance" | null>(null);
  const [tasksSyncing, setTasksSyncing] = useState(false);

  const openToolPicker = useCallback(async () => {
    setToolPickerOpen(true);
    setToolsLoading(true);
    try {
      const tools = await listAssistantTools();
      if (tools.length) setAssistantTools(tools);
    } catch {
      setAssistantTools(FALLBACK_ASSISTANT_TOOLS);
    } finally {
      setToolsLoading(false);
    }
  }, []);

  /** 生成 PPT：进入独立 PPT Agent 页面，不在助手内挂载 ppt_tool */
  const openPptAgent = useCallback(() => {
    setToolPickerOpen(false);
    setSelectedTool((prev) => (prev?.name === "ppt_tool" ? null : prev));
    navigate("/ppt?from=assistant");
  }, [navigate]);

  const pickAssistantTool = useCallback(
    (tool: AssistantToolMeta) => {
      if (tool.name === "ppt_tool") {
        openPptAgent();
        return;
      }
      setSelectedTool(tool);
      setSelectedImageChip(tool.name === "image_gen_tool" ? "文生图" : null);
      setToolPickerOpen(false);
      antMessage.success(`已选择工具：${tool.label}`);
    },
    [openPptAgent]
  );

  /** 与「已选工具」联动的上方快捷标签（无对应标签的工具如 Excel/联网 不高亮） */
  const activeQuickChip = useMemo(() => {
    if (selectedTool?.name === "image_gen_tool") {
      return selectedImageChip;
    }
    return quickChipForTool(selectedTool?.name);
  }, [selectedTool, selectedImageChip]);

  const selectToolByChip = useCallback(
    (chip: string) => {
      const toolName = CHIP_TOOL_MAP[chip];
      if (!toolName) return;
      const tool = findAssistantTool(toolName, assistantTools);
      if (tool) setSelectedTool(tool);
      if (chip === "文生图" || chip === "图生图") {
        setSelectedImageChip(chip);
      } else {
        setSelectedImageChip(null);
      }
    },
    [assistantTools]
  );

  /** 出勤洞察：只锁定工具，由用户自行提问；权限由后端按登录角色强制收敛 */
  const startAttendanceInsight = useCallback(() => {
    selectToolByChip("出勤洞察");
    antMessage.success("已开启出勤洞察，请直接提问（如：我今日出勤 / 团队今日出勤）");
  }, [selectToolByChip]);

  const pendingHasImage = useMemo(
    () => pendingFiles.some((f) => isPreviewableImageFile(f.filename, f.content_type)),
    [pendingFiles]
  );

  /** 快捷调用文生图 / 图生图：锁定工具并填入提示模板，不立刻发送 */
  const startImageGen = useCallback(
    (mode: "文生图" | "图生图") => {
      selectToolByChip(mode);
      if (mode === "图生图" && !pendingHasImage) {
        setInput((prev) => (prev.trim() ? prev : IMAGE_TO_IMAGE_PROMPT));
        antMessage.info("请先上传或粘贴参考图，再补充改图要求后发送");
        return;
      }
      const template = mode === "文生图" ? TEXT_TO_IMAGE_PROMPT : IMAGE_TO_IMAGE_PROMPT;
      setInput((prev) => (prev.trim() ? prev : template));
      antMessage.success(
        mode === "文生图"
          ? "已锁定「文生图」，请描述画面后发送"
          : "已锁定「图生图」，请补充改图要求后发送"
      );
    },
    [pendingHasImage, selectToolByChip]
  );

  /** 对话/附件中是否已有可总结的会议素材 */
  const hasMeetingContext = useMemo(() => {
    if (pendingFiles.length > 0) return true;
    const userTexts = messages
      .filter((m) => m.role === "user")
      .map((m) => (m.content || "").trim())
      .filter(Boolean);
    if (!userTexts.length) return false;
    const promptLike = new Set([
      MEETING_SUMMARY_PROMPT.trim(),
      WEEKLY_REPORT_PROMPT.trim(),
      ANALYZE_DOC_PROMPT.trim(),
      TRANSLATE_PROMPT.trim(),
      (CHIP_PROMPTS["知识库问答"] || "").trim(),
    ]);
    return userTexts.some((t) => t.length >= 40 && !promptLike.has(t));
  }, [messages, pendingFiles.length]);

  const mentionKnowledgeBase = useCallback(() => {
    const tool = findAssistantTool("rag_tool", assistantTools);
    if (tool) setSelectedTool(tool);
    setInput((prev) => {
      const t = prev.trim();
      if (t.includes("@知识库")) return prev;
      return t ? `${t} @知识库 ` : "@知识库 ";
    });
    antMessage.success("已锁定「知识库问答」，请输入问题后发送");
  }, [assistantTools]);

  /** 提取待办并根据会话进展自动勾选已完成项 */
  const syncSessionTasks = useCallback(
    async (convId: string) => {
      setTasksSyncing(true);
      try {
        let beforeDone = new Set<string>();
        // 先展示已有任务，避免等 extract 才出现列表
        try {
          const current = await listTasks(convId);
          beforeDone = new Set(current.filter((t) => t.done).map((t) => t.id));
          setTasks(current);
        } catch {
          /* 列表失败不阻断 */
        }

        const result = await extractTasksApi(convId);
        const refreshed = result.tasks?.length ? result.tasks : await listTasks(convId);
        setTasks(refreshed);

        const newlyDone = refreshed.filter((t) => t.done && !beforeDone.has(t.id));
        if (newlyDone.length > 0) {
          antMessage.success(`已自动勾选 ${newlyDone.length} 项已完成任务`);
        }
      } catch {
        try {
          setTasks(await listTasks(convId));
        } catch {
          /* ignore */
        }
      } finally {
        setTasksSyncing(false);
      }
    },
    [setTasks]
  );

  const openAddTaskModal = () => {
    if (!conversationId) {
      antMessage.warning("请先开始一个对话");
      return;
    }
    setAddTaskForm({ text: "", team: "", owner: "", due: "" });
    setAddTaskOpen(true);
  };

  const submitAddTask = async () => {
    const text = addTaskForm.text.trim();
    if (!text) {
      antMessage.warning("请输入任务内容");
      return;
    }
    try {
      const t = await createTask({
        conversation_id: conversationId!,
        text,
        team: addTaskForm.team.trim(),
        owner: addTaskForm.owner.trim(),
        due: addTaskForm.due.trim()
      });
      setTasks((prev) => [...prev, t]);
      setAddTaskOpen(false);
      antMessage.success("任务已添加");
    } catch {
      antMessage.error("添加任务失败");
    }
  };

  const replyStyle = useAssistantPrefsStore((s) => s.replyStyle);
  const autoGenerateDocx = useAssistantPrefsStore((s) => s.autoGenerateDocx);
  const enabledSkills = useAssistantPrefsStore((s) => s.enabledSkills);
  const setReplyStyle = useAssistantPrefsStore((s) => s.setReplyStyle);
  const setAutoGenerateDocx = useAssistantPrefsStore((s) => s.setAutoGenerateDocx);
  const setSkillEnabled = useAssistantPrefsStore((s) => s.setSkillEnabled);
  const pushNotification = useNotificationStore((s) => s.push);
  const openTaskCenter = useNotificationStore((s) => s.openTaskCenter);

  useEffect(() => {
    uploadMountedRef.current = true;
    return () => {
      uploadMountedRef.current = false;
    };
  }, []);

  const setUploadTaskSafe = useCallback(
    (epoch: number, next: { filename: string; percent: number; label?: string } | null) => {
      if (!uploadMountedRef.current) return;
      if (epoch !== uploadEpochRef.current) return;
      setUploadTask(next);
    },
    []
  );

  /**
   * 统一上传入口（串行队列）：按钮选择 / 粘贴图片共用。
   * 并发调用会排队，进度条只反映当前队头任务。
   */
  const uploadPendingFile = useCallback(
    (file: File, opts?: { fromPaste?: boolean }): Promise<boolean> => {
      const failHint = opts?.fromPaste
        ? "粘贴图片失败，请改用下方「上传文件」"
        : "上传失败，请确认 MinIO 与后端已启动";

      // 入队即占名额，避免「已排队未开始」时用户仍能发送
      if (uploadMountedRef.current) setUploadingCount((c) => c + 1);

      const run = async (): Promise<boolean> => {
        let epoch = 0;
        try {
          const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
          if (!ALLOWED_EXTENSIONS.has(ext)) {
            antMessage.error(`不支持的文件类型 .${ext || "无扩展名"}`);
            return false;
          }
          const sizeLimit = IMAGE_UPLOAD_EXTS.has(ext) ? MAX_IMAGE_UPLOAD_SIZE : MAX_UPLOAD_SIZE;
          if (file.size > sizeLimit) {
            antMessage.error(
              IMAGE_UPLOAD_EXTS.has(ext)
                ? `图片超过大小限制 ${MAX_IMAGE_UPLOAD_SIZE / 1024 / 1024}MB`
                : "文件超过大小限制 50MB"
            );
            return false;
          }
          if (IMAGE_UPLOAD_EXTS.has(ext)) {
            const okMagic = await blobLooksLikeImage(file);
            if (!okMagic) {
              antMessage.error("文件内容不是有效图片，请重新选择或粘贴真实图片");
              return false;
            }
          }

          epoch = ++uploadEpochRef.current;
          setUploadTaskSafe(epoch, { filename: file.name, percent: 0, label: "正在上传" });

          try {
            const result = await uploadAssistantFile(file, (p) =>
              setUploadTaskSafe(epoch, {
                filename: file.name,
                percent: p,
                label: p >= 99 ? "即将完成" : "正在上传",
              })
            );
            setUploadTaskSafe(epoch, { filename: file.name, percent: 100, label: "上传完成" });
            await new Promise((r) => setTimeout(r, 120));

            const meta = result.meta;
            if (!meta?.id) {
              antMessage.error(failHint);
              return false;
            }
            const already = useAssistantStore.getState().pendingFiles.some((f) => f.id === meta.id);
            if (!already) addPendingFile(meta);
            if (result.duplicate) {
              antMessage.warning(
                `${result.message ?? "该文件内容已上传过，请勿重复上传"}，已自动引用已有文件「${meta.filename}」`
              );
              return true;
            }
            const uploadedExt = meta.filename.split(".").pop()?.toLowerCase() ?? "";
            if (AUDIO_UPLOAD_EXTS.has(uploadedExt)) {
              antMessage.success(`已上传 ${meta.filename}（分析文档不会转写音频内容）`);
            } else {
              antMessage.success(`已上传 ${meta.filename}`);
            }
            pushNotification({ title: "文件上传完成", desc: meta.filename, kind: "upload" });
            return true;
          } catch (e: unknown) {
            const duplicate = parseDuplicateUploadError(e);
            if (duplicate) {
              const existing = await resolveDuplicateExistingFileAsync(
                duplicate,
                useAssistantStore.getState().messages
              );
              const baseMessage = duplicate.message ?? "该文件内容已上传过，请勿重复上传";
              if (existing?.id) {
                const already = useAssistantStore.getState().pendingFiles.some((f) => f.id === existing.id);
                if (!already) addPendingFile(existing);
                antMessage.warning(`${baseMessage}，已自动引用已有文件「${existing.filename}」`);
                return true;
              }
              antMessage.warning(baseMessage);
              return false;
            }
            antMessage.error(failHint);
            return false;
          } finally {
            if (epoch > 0 && uploadMountedRef.current && epoch === uploadEpochRef.current) {
              setUploadTask(null);
            }
          }
        } finally {
          if (uploadMountedRef.current) {
            setUploadingCount((c) => Math.max(0, c - 1));
          }
        }
      };

      const queued = uploadChainRef.current.then(run, run);
      uploadChainRef.current = queued.then(
        () => undefined,
        () => undefined
      );
      return queued;
    },
    [addPendingFile, pushNotification, setUploadTaskSafe]
  );

  /**
   * 输入框粘贴：仅拦截含图片的剪贴板；纯文字不拦。
   * 图文混贴：上传图片，并手动插入纯文本（preventDefault 避免图片乱码进输入框）。
   * 仅用 paste 事件读图，不用 navigator.clipboard.read()。
   */
  const onInputPaste = useCallback(
    (e: ClipboardEvent<HTMLTextAreaElement>) => {
      const cd = e.clipboardData;
      if (!cd) return;

      const insertPlainIfAny = () => {
        const plain = cd.getData("text/plain");
        if (plain) {
          insertPlainTextAtCursor(e.currentTarget, plain, setInput, input.length);
        }
      };

      let images: File[] = [];
      try {
        images = collectClipboardImageFiles(cd);
      } catch {
        if (clipboardClaimsImage(cd)) {
          e.preventDefault();
          insertPlainIfAny();
          antMessage.warning("无法读取剪贴板图片，请用下方「上传文件」");
        }
        return;
      }
      if (images.length === 0) {
        if (clipboardClaimsImage(cd)) {
          e.preventDefault();
          insertPlainIfAny();
          antMessage.warning("无法读取剪贴板图片（类型不支持或被策略拦截），请用下方「上传文件」");
        }
        return;
      }

      e.preventDefault();
      insertPlainIfAny();

      void (async () => {
        try {
          for (const file of images) {
            await uploadPendingFile(file, { fromPaste: true });
          }
        } catch {
          antMessage.error("粘贴图片失败，请改用下方「上传文件」");
        }
      })();
    },
    [input.length, uploadPendingFile]
  );

  // ── 会话操作 ──

  const refreshConversations = useCallback(async () => {
    try { const list = await listConversations(); setConversations(list); } catch {}
  }, [setConversations]);

  useEffect(() => { void refreshConversations(); }, [refreshConversations]);
  useEffect(() => {
    if (!autoGenerateDocx) {
      docGenInFlightRef.current.clear();
      setGeneratingDoc(null);
    }
  }, [autoGenerateDocx]);
  useEffect(() => {
    void getAssistantConfig()
      .then((cfg) => setModelLabel(cfg.model_label || cfg.llm_model || "未配置"))
      .catch(() => setModelLabel("无法读取模型配置"));
  }, []);
  useEffect(() => { listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: "smooth" }); }, [messages, streaming, docMap, pptMap, imageMap]);

  // 从消息重建产物卡片：合并服务端 artifacts 与本地已生成但未落库到 messages 的条目
  useEffect(() => {
    const messageIds = new Set(messages.map((m) => m.id));
    const restored = buildArtifactMapsFromMessages(messages);
    setDocMap((prev) => {
      const merged = { ...restored.docMap };
      for (const [mid, meta] of Object.entries(prev)) {
        if (messageIds.has(mid) && !merged[mid]) merged[mid] = meta;
      }
      return merged;
    });
    setPptMap((prev) => {
      const merged = { ...restored.pptMap };
      for (const [mid, meta] of Object.entries(prev)) {
        if (messageIds.has(mid) && !merged[mid]) merged[mid] = meta;
      }
      return merged;
    });
    setImageMap((prev) => {
      const merged: Record<string, ChatFileMeta[]> = { ...restored.imageMap };
      for (const [mid, raw] of Object.entries(prev)) {
        if (!messageIds.has(mid)) continue;
        const list = asImageList(raw);
        if (!list.length) continue;
        if (!merged[mid]?.length) {
          merged[mid] = list;
          continue;
        }
        const seen = new Set(merged[mid].map((x) => x.filename || x.id));
        for (const meta of list) {
          const key = meta.filename || meta.id;
          if (!seen.has(key)) {
            merged[mid] = [...merged[mid], meta];
            seen.add(key);
          }
        }
      }
      // 归一化：清掉历史 HMR 留下的非数组值
      for (const mid of Object.keys(merged)) {
        merged[mid] = asImageList(merged[mid]);
        if (!merged[mid].length) delete merged[mid];
      }
      return merged;
    });
    setDocContentMap((prev) => {
      const merged = { ...restored.docContentMap };
      for (const [mid, content] of Object.entries(prev)) {
        if (messageIds.has(mid) && !merged[mid]) merged[mid] = content;
      }
      return merged;
    });
  }, [messages]);

  const openConversation = useCallback(
    async (id: string, options?: { syncUrl?: boolean }) => {
      try {
        const data = await getConversation(id);
        setConversationId(data.id);
        const loaded = data.messages.length
          ? dedupeStoppedAssistantMessages(data.messages)
          : [{ id: "greet", role: "assistant" as const, content: GREETING }];
        setMessages(loaded);
        const { docMap: restoredDocs, pptMap: restoredPpts, imageMap: restoredImages, docContentMap: restoredContent } = buildArtifactMapsFromMessages(
          data.messages.length ? loaded : []
        );
        setDocMap(restoredDocs);
        setPptMap(restoredPpts);
        setImageMap(restoredImages);
        setDocContentMap(restoredContent);
        const existing = useAssistantStore.getState().conversations.find((c) => c.id === data.id);
        upsertConversation({
          id: data.id,
          title: data.title,
          pinned: existing?.pinned,
          created_at: existing?.created_at,
          updated_at: existing?.updated_at ?? new Date().toISOString(),
        });
        void syncSessionTasks(id);
        if (options?.syncUrl !== false) navigate(buildAssistantPath(id), { replace: true });
        return true;
      } catch {
        antMessage.warning("该会话不可用或无权访问，已切换为新对话");
        setConversationId(undefined);
        setMessages([{ id: "greet", role: "assistant", content: GREETING }]);
        setTasks([]);
        setDocMap({});
        setPptMap({});
        setImageMap({});
        navigate("/assistant", { replace: true });
        return false;
      }
    },
    [navigate, setConversationId, setMessages, setTasks, syncSessionTasks, upsertConversation]
  );

  useEffect(() => {
    const shareToken = params.get("s");
    const sharedId = params.get("c");
    // 仅 s、无 c：旧版分享入口，跳转独立分享页
    if (shareToken && !sharedId) {
      navigate(`/share/${encodeURIComponent(shareToken)}`, { replace: true });
      return;
    }
    if (!sharedId || conversationId === sharedId) return;
    // 流式生成中禁止按 URL 重载会话，否则会冲掉本地占位消息与预览卡
    if (streaming) return;
    void openConversation(sharedId, { syncUrl: false });
  }, [params, conversationId, openConversation, navigate, streaming]);

  useEffect(() => {
    if (bootstrapped.current) return;
    bootstrapped.current = true;
    if (params.get("s") || params.get("c")) return;
    const q = params.get("q");
    if (q) setInput(q);
    if (messages.length === 0) setMessages([{ id: "greet", role: "assistant", content: GREETING }]);
  }, [params, messages.length, setMessages]);

  const newChat = async () => {
    try {
      const c = await createConversation("新对话");
      upsertConversation({
        id: c.id,
        title: c.title,
        pinned: false,
        updated_at: new Date().toISOString(),
      });
      setConversationId(c.id);
      setMessages([{ id: "greet", role: "assistant", content: GREETING }]);
      setTasks([]); clearPendingFiles(); setDocMap({}); setPptMap({}); setImageMap({});
      navigate(buildAssistantPath(c.id, null), { replace: true });
      await refreshConversations();
    } catch {
      setConversationId(undefined);
      setMessages([{ id: "greet", role: "assistant", content: GREETING }]);
      setTasks([]); setDocMap({}); setPptMap({}); setImageMap({});
      navigate("/assistant", { replace: true });
    }
  };

  const pinConversation = async (id: string, pinned: boolean) => {
    try { await updateConversation(id, { pinned: !pinned }); await refreshConversations(); antMessage.success(pinned ? "已取消置顶" : "已置顶"); } catch { antMessage.error("置顶失败"); }
  };

  const shareConversation = async (id: string, title: string) => {
    try {
      const data = await createShareLink(id);
      const url = `${window.location.origin}/share/${encodeURIComponent(data.token)}`;
      try { await navigator.clipboard.writeText(url); antMessage.success("已复制分享链接"); } catch { Modal.info({ title: "分享链接", content: `${title}\n${url}` }); }
      pushNotification({ title: "分享链接已创建", desc: `「${title}」可对外访问`, kind: "share" });
    } catch { antMessage.error("生成分享链接失败"); }
  };

  const renameConversation = (id: string, currentTitle: string) => {
    let nextTitle = currentTitle;
    Modal.confirm({
      title: "重命名对话",
      content: <Input defaultValue={currentTitle} maxLength={80} onChange={(e) => { nextTitle = e.target.value; }} placeholder="请输入新名称" />,
      okText: "保存", cancelText: "取消",
      onOk: async () => { const t = nextTitle.trim(); if (!t) { antMessage.warning("标题不能为空"); return Promise.reject(); } try { await updateConversation(id, { title: t }); await refreshConversations(); antMessage.success("已重命名"); } catch { antMessage.error("重命名失败"); return Promise.reject(); } }
    });
  };

  const removeConversation = (id: string, title: string) => {
    Modal.confirm({
      title: "删除对话", content: `确定删除「${title}」吗？`, okText: "删除", okType: "danger", cancelText: "取消",
      onOk: async () => {
        try {
          await deleteConversation(id);
          if (conversationId === id) { setConversationId(undefined); setMessages([{ id: "greet", role: "assistant", content: GREETING }]); setTasks([]); setDocMap({}); setPptMap({}); setImageMap({}); }
          await refreshConversations(); antMessage.success("已删除");
        } catch { antMessage.error("删除失败"); }
      }
    });
  };

  const conversationMenu = (c: { id: string; title: string; pinned?: boolean }): MenuProps => ({
    items: [
      { key: "pin", icon: <PushpinOutlined />, label: c.pinned ? "取消置顶" : "置顶", onClick: ({ domEvent }) => { domEvent.stopPropagation(); void pinConversation(c.id, Boolean(c.pinned)); } },
      { key: "share", icon: <ShareAltOutlined />, label: "分享", onClick: ({ domEvent }) => { domEvent.stopPropagation(); void shareConversation(c.id, c.title); } },
      { key: "rename", icon: <EditOutlined />, label: "重命名", onClick: ({ domEvent }) => { domEvent.stopPropagation(); renameConversation(c.id, c.title); } },
      { key: "move", icon: <FolderOutlined />, label: "移动到项目", disabled: true, onClick: ({ domEvent }) => { domEvent.stopPropagation(); antMessage.info("后续版本开放"); } },
      { type: "divider" },
      { key: "delete", icon: <DeleteOutlined />, label: "删除", danger: true, onClick: ({ domEvent }) => { domEvent.stopPropagation(); removeConversation(c.id, c.title); } }
    ]
  });

  const filteredConversations = useMemo(() => {
    const q = historySearch.trim().toLowerCase();
    if (!q) return conversations;
    return conversations.filter((c) => c.title.toLowerCase().includes(q));
  }, [conversations, historySearch]);

  const previewConversations = useMemo(
    () => conversations.slice(0, HISTORY_PREVIEW_LIMIT),
    [conversations]
  );

  const openConversationFromHistory = useCallback(
    (id: string) => {
      setHistoryAllOpen(false);
      void openConversation(id);
    },
    [openConversation]
  );

  const renderConversationItem = (c: ConversationSummary, onSelect: () => void) => (
    <div
      key={c.id}
      role="button"
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect();
        }
      }}
      className={`group relative w-full text-left rounded-lg px-2.5 py-2 border cursor-pointer ${
        conversationId === c.id ? "border-[#246BFE] bg-[#eef4ff]" : "border-transparent hover:bg-[#f5f8ff]"
      }`}
    >
      <div className="flex items-center gap-2 pr-6">
        <FileTextOutlined className="text-slate-400 text-sm shrink-0" />
        <div className="flex-1 min-w-0">
          <div className="text-sm truncate flex items-center gap-1">
            {c.pinned && <PushpinOutlined className="text-[#246BFE] text-xs shrink-0" />}
            <span className="truncate">{c.title}</span>
          </div>
          <div className="text-[11px] text-slate-400 mt-0.5">
            {c.updated_at
              ? new Date(c.updated_at).toLocaleDateString("zh-CN", { month: "numeric", day: "numeric" })
              : ""}
          </div>
        </div>
      </div>
      <Dropdown menu={conversationMenu(c)} trigger={["click"]} placement="bottomRight">
        <button
          type="button"
          className="absolute right-1.5 top-1/2 -translate-y-1/2 h-7 w-7 rounded-md text-slate-400 flex items-center justify-center hover:bg-black/5 hover:text-slate-600 opacity-0 group-hover:opacity-100 transition-opacity"
          onClick={(e) => e.stopPropagation()}
          aria-label="更多操作"
        >
          <MoreOutlined />
        </button>
      </Dropdown>
    </div>
  );

  // ── 自动为 AI 回复生成文档 ──
  const maybeGenerateDoc = useCallback(async (
    messageId: string,
    content: string,
    convId?: string,
    opts?: { force?: boolean; artifacts?: Array<{ name?: string; filename?: string }> }
  ) => {
    if (!useAssistantPrefsStore.getState().autoGenerateDocx) return;
    if (!shouldOfferWordExport(messageId, content, pptMap, opts?.artifacts, imageMap)) return;
    if (!canAutoGenerateDocx(content)) return;
    if (!content || content.length < DOCX_MIN_LENGTH) return;
    if (!messageId || messageId === "greet") return;
    if (docMap[messageId] || docGenInFlightRef.current.has(messageId)) return;
    const firstLine = content.split("\n").find((l) => l.trim()) ?? content.slice(0, 30);
    const title = firstLine.replace(/^#+\s*/, "").replace(/\*\*/g, "").slice(0, 40);
    docGenInFlightRef.current.add(messageId);
    setGeneratingDoc(messageId);
    try {
      const doc = await generateDocx(title, content, {
        messageId,
        conversationId: convId ?? conversationId
      });
      setDocMap((prev) => ({ ...prev, [messageId]: doc }));
      setDocContentMap((prev) => ({ ...prev, [messageId]: content }));
      appendMessageArtifacts(messageId, [
        { name: doc.filename, size: doc.size, url: doc.url }
      ]);
      useNotificationStore.getState().push({
        title: "Word 文档已生成",
        desc: doc.filename,
        kind: "chat"
      });
    } catch (e) {
      console.warn("docx 生成失败", e);
      if (opts?.force) antMessage.error("Word 文档生成失败，请稍后重试");
    } finally {
      docGenInFlightRef.current.delete(messageId);
      setGeneratingDoc((cur) => (cur === messageId ? null : cur));
    }
  }, [docMap, conversationId, appendMessageArtifacts, pptMap, imageMap]);

  const ensureEligibleDocxForMessages = useCallback((msgs: ChatMessage[], convId?: string) => {
    for (const m of msgs) {
      if (m.role !== "assistant" || !m.id || m.id === "greet") continue;
      if (!shouldOfferWordExport(m.id, m.content || "", pptMap, m.artifacts, imageMap)) continue;
      if (!canAutoGenerateDocx(m.content || "")) continue;
      void maybeGenerateDoc(m.id, m.content, convId, { artifacts: m.artifacts });
    }
  }, [maybeGenerateDoc, pptMap, imageMap]);

  // 历史会话中已有长回复但未生成 docx 时，加载后补生成
  useEffect(() => {
    if (streaming || !conversationId) return;
    ensureEligibleDocxForMessages(messages, conversationId);
  }, [messages, streaming, conversationId, ensureEligibleDocxForMessages]);

  // ── 发送 ──

  /** 翻译：必须有输入框文本或已上传文件，禁止空调用 */
  const startTranslate = () => {
    const text = input.trim();
    const hasFiles = pendingFiles.length > 0;
    if (!text && !hasFiles) {
      antMessage.info("请先在输入框粘贴待译文本，或上传文件后再点击「翻译内容」");
      return;
    }
    // 优先使用用户原话（可指定「翻译成英文」等），避免被默认中文提示覆盖
    if (text) {
      void send(text, { forceTool: "translate_tool" });
      return;
    }
    void send(TRANSLATE_FILE_PROMPT, { forceTool: "translate_tool" });
  };

  const stopGenerating = useCallback(() => {
    if (!streaming && !abortRef.current) return;
    abortedRef.current = true;
    // 立即结束 UI 生成态：不等待网络 abort（生图/代理可能长时间不回包）
    const acc = streamAccRef.current.trim();
    if (acc) {
      updateLastAssistant(acc);
    }
    markLastAssistantStopped();
    setStreaming(false);
    if (!stopToastShownRef.current) {
      stopToastShownRef.current = true;
      antMessage.info("已停止生成，可继续提问");
    }
    try {
      abortRef.current?.abort();
    } catch {
      /* ignore */
    }
  }, [streaming, updateLastAssistant, markLastAssistantStopped, setStreaming]);

  const send = async (override?: string, opts?: { forceTool?: string }) => {
    const text = (override ?? input).trim();
    if (!text || streaming) return;
    if (uploadingCount > 0 || uploadTask) {
      antMessage.warning("文件正在上传，请等待上传完成后再发送");
      return;
    }
    const files = [...pendingFiles];
    let forceTool = opts?.forceTool ?? selectedTool?.name;
    if (!forceTool && /@知识库/.test(text)) {
      forceTool = "rag_tool";
    }
    const sendingTool =
      (forceTool ? findAssistantTool(forceTool, assistantTools) : null) ?? selectedTool;
    if (sendingTool?.requires_files && files.length === 0) {
      antMessage.info(`「${sendingTool.label}」需要先上传文件`);
      return;
    }
    const currentStyle = useAssistantPrefsStore.getState().replyStyle;
    console.log("[send] reply_style=", currentStyle, "message=", text.slice(0, 30));
    appendMessage({ id: `u-${Date.now()}`, role: "user", content: text, file_ids: files.map((f) => f.id), files, created_at: new Date().toISOString() });
    appendMessage({ id: `a-${Date.now()}`, role: "assistant", content: "", created_at: new Date().toISOString() });
    setInput(""); clearPendingFiles(); setStreaming(true);
    let acc = "";
    streamAccRef.current = "";
    stopToastShownRef.current = false;
    let streamConvId = conversationId || "";
    /** 是否已进入 SSE（收到 meta/delta）；握手失败不打 stopped */
    let streamStarted = false;
    const turnToken = Date.now();
    abortedRef.current = false;
    const ac = new AbortController();
    abortRef.current = ac;

    // 节流渲染：合并高频 delta，每 50ms 最多渲染一次，防止长回复时 React 卡顿
    let lastRender = 0;
    let renderTimer: number | null = null;
    const flushRender = () => { renderTimer = null; updateLastAssistant(acc); };
    const scheduleRender = (now: number) => {
      if (renderTimer !== null) return;
      renderTimer = window.setTimeout(flushRender, Math.max(0, 50 - (now - lastRender)));
    };

    const applyStoppedLocally = () => {
      if (renderTimer !== null) { clearTimeout(renderTimer); renderTimer = null; }
      const text = (streamAccRef.current || acc).trim();
      updateLastAssistant(text);
      markLastAssistantStopped();
      setStreaming(false);
    };

    const syncStoppedFromServer = async (cid: string, token: number) => {
      if (!cid) return;
      try {
        await new Promise((r) => setTimeout(r, 400));
        // 用户已开下一轮生成则跳过，避免冲掉新消息
        if (useAssistantStore.getState().streaming) return;
        if (abortRef.current && abortRef.current !== ac) return;
        void token;
        const data = await getConversation(cid);
        if (useAssistantStore.getState().streaming) return;
        if (data.messages?.length) {
          mergeStoppedAssistantFromServer(data.messages);
        }
      } catch {
        // 同步失败时保留本地 stopped 展示即可
      }
    };

    try {
      await streamChat(
        {
          message: text,
          conversation_id: conversationId,
          file_ids: files.map((f) => f.id),
          reply_style: useAssistantPrefsStore.getState().replyStyle,
          ...(forceTool ? { force_tool: forceTool } : {}),
          ...(webSearchEnabled && !forceTool ? { web_search: true } : {}),
        },
        {
          onMeta: (id) => {
            streamStarted = true;
            streamConvId = id;
            setConversationId(id);
            navigate(buildAssistantPath(id), { replace: true });
            const existing = useAssistantStore.getState().conversations.find((c) => c.id === id);
            upsertConversation({
              id,
              title: existing?.title ?? previewConversationTitle(text),
              pinned: existing?.pinned ?? false,
              created_at: existing?.created_at,
              updated_at: new Date().toISOString(),
            });
            void refreshConversations();
          },
          onDelta: (chunk) => {
            if (abortedRef.current) return;
            streamStarted = true;
            acc += chunk;
            streamAccRef.current = acc;
            const now = Date.now();
            if (now - lastRender >= 50) { lastRender = now; flushRender(); }
            else scheduleRender(now);
          },
            onDone: async (payload) => {
            if (abortedRef.current) return;
            const full = payload.content || acc;
            const mid = (payload.message_id || "").trim();
            // 占位 id → 真实 id 时同步迁移预览卡，避免 imageMap 挂在旧 key 上
            const prevAssistant = [...useAssistantStore.getState().messages]
              .reverse()
              .find((m) => m.role === "assistant");
            const prevMid = prevAssistant?.id || "";
            if (mid) updateLastAssistantId(mid);
            if (mid && prevMid && prevMid !== mid) {
              setImageMap((prev) => {
                const fromPrev = asImageList(prev[prevMid]);
                if (!fromPrev.length && !prev[prevMid]) return prev;
                const { [prevMid]: _drop, ...rest } = prev;
                const cur = asImageList(rest[mid]);
                const seen = new Set(cur.map((x) => (x.filename || x.id || "").toLowerCase()));
                const merged = [...cur];
                for (const meta of fromPrev) {
                  const key = (meta.filename || meta.id || "").toLowerCase();
                  if (!key || seen.has(key)) continue;
                  seen.add(key);
                  merged.push(meta);
                }
                return merged.length ? { ...rest, [mid]: merged } : rest;
              });
              setPptMap((prev) => {
                if (!prev[prevMid]) return prev;
                const { [prevMid]: card, ...rest } = prev;
                return { ...rest, [mid]: rest[mid] ?? card };
              });
              setDocMap((prev) => {
                if (!prev[prevMid]) return prev;
                const { [prevMid]: card, ...rest } = prev;
                return { ...rest, [mid]: rest[mid] ?? card };
              });
              setDocContentMap((prev) => {
                if (!prev[prevMid]) return prev;
                const { [prevMid]: body, ...rest } = prev;
                return { ...rest, [mid]: rest[mid] ?? body };
              });
            }
            updateLastAssistant(full);
            setConversationId(payload.conversation_id);
            streamConvId = payload.conversation_id;
            navigate(buildAssistantPath(payload.conversation_id), { replace: true });
            void refreshConversations();
            let attachedPpt = false;
            let attachedImage = false;
            const arts = payload.artifacts || [];
            // P1：无 message_id 时不挂卡，避免 pptMap[""]
            if (mid) {
              if (arts.length) {
                updateLastAssistantArtifacts(arts);
              }
              const imageMetas: ChatFileMeta[] = [];
              for (const art of arts) {
                const meta = artifactToMeta(art);
                if (!meta) continue;
                if (isPptFilename(meta.filename)) {
                  attachedPpt = attachPptCard(mid, meta, setPptMap) || attachedPpt;
                } else if (isImageFilename(meta.filename) || (meta.content_type || "").startsWith("image/")) {
                  if (!isSafeImgName(meta.filename)) {
                    console.warn("忽略不安全图片文件名", meta.filename);
                    continue;
                  }
                  imageMetas.push(meta);
                } else if (isDocxFilename(meta.filename)) {
                  if (!isSafeDocxName(meta.filename)) {
                    console.warn("忽略不安全 Word 文件名", meta.filename);
                    continue;
                  }
                  // PPT / 生图回复不附带 Word 产物
                  if (
                    looksLikePptResponse(full, payload) ||
                    attachedPpt ||
                    looksLikeImageResponse(full, payload) ||
                    imageMetas.length > 0
                  ) {
                    continue;
                  }
                  setDocMap((prev) => ({ ...prev, [mid]: meta }));
                  setDocContentMap((prev) => ({ ...prev, [mid]: full }));
                }
              }
              if (imageMetas.length) {
                attachedImage = attachImageCards(mid, imageMetas, setImageMap) || attachedImage;
              }
              // 兜底：仅本轮确认为生图工具且 SSE 漏带 artifacts 时，才从正文解析
              if (!attachedImage && payload?.tool === "image_gen_tool") {
                const imgNames = extractImgNamesFromContent(full);
                if (imgNames.length) {
                  const metas = imgNames.map((name) => ({
                    id: name,
                    filename: name,
                    size: 0,
                    url: `/api/v1/assistant/images/${name}`,
                  }));
                  attachedImage = attachImageCards(mid, metas, setImageMap) || attachedImage;
                  if (attachedImage) {
                    updateLastAssistantArtifacts(
                      imgNames.map((name) => ({
                        name,
                        size: 0,
                        url: `/api/v1/assistant/images/${name}`,
                      }))
                    );
                  }
                }
              }
              // P3：多图只弹一次通知
              if (attachedImage) {
                const imgArts = arts.filter(
                  (a) => isImageFilename(a.name || "") || (a.content_type || "").startsWith("image/")
                );
                const n = Math.max(imgArts.length, imageMetas.length, 1);
                useNotificationStore.getState().push({
                  title: n > 1 ? `已生成 ${n} 张图片` : "图片已生成",
                  desc: n > 1 ? `${n} 张结果可预览下载` : (imgArts[0]?.name || imageMetas[0]?.filename || "生图完成"),
                  kind: "system"
                });
              }
              // 兜底：SSE 未带 artifacts 时，从正文解析 ppt_xxx.pptx
              if (!attachedPpt) {
                const name = extractPptNameFromContent(full);
                if (name) {
                  const meta = {
                    id: name,
                    filename: name,
                    size: 0,
                    url: `/api/v1/ppt/download/${name}`
                  };
                  attachedPpt = attachPptCard(mid, meta, setPptMap) || attachedPpt;
                  updateLastAssistantArtifacts([{ name, size: 0, url: meta.url }]);
                }
              }
            }
            // 自动为长回复生成文档（PPT / 生图 / 考勤短统计不生成 Word）
            const looksLikePpt = looksLikePptResponse(full, payload) || attachedPpt;
            const looksLikeImage = looksLikeImageResponse(full, payload) || attachedImage;
            const skipAttendanceDocx = shouldSkipAttendanceAutoDocx(
              full,
              (payload as { output?: Record<string, unknown> | null }).output,
              payload.next_action
            );
            // 提取待办 + 自动勾选：立即后台同步，不与 Word 生成串行等待
            void syncSessionTasks(payload.conversation_id);
            if (mid && !looksLikePpt && !looksLikeImage && !skipAttendanceDocx) {
              await maybeGenerateDoc(mid, full, payload.conversation_id, { artifacts: arts });
            }
            // 智能数据汇报：若仅完成 Excel 且建议下一步做 PPT，展示半自动入口
            if (payload.next_action === "ppt" && !looksLikePpt) {
              setNextActionHint("ppt");
            } else if (payload.next_action === "open_attendance") {
              setNextActionHint("open_attendance");
            } else {
              setNextActionHint(null);
            }
          },
          onError: (err) => {
            if (abortedRef.current) return;
            if (renderTimer !== null) { clearTimeout(renderTimer); renderTimer = null; }
            const errText = (err || "流式调用失败").trim();
            if (streamStarted) {
              // 流已开始但 LLM 失败：展示具体错误，避免仅显示「未生成内容」
              abortedRef.current = true;
              if (acc.trim()) {
                applyStoppedLocally();
              } else {
                updateLastAssistant(`调用失败：${errText}`);
              }
              antMessage.error(acc.trim() ? `生成中断：${errText}` : "大模型调用失败");
              void refreshConversations();
              void syncStoppedFromServer(streamConvId, turnToken);
              if (streamConvId) void syncSessionTasks(streamConvId);
            } else {
              updateLastAssistant(`调用失败：${errText}\n请检查后端与 LLM 配置。`);
              antMessage.error("大模型调用失败");
            }
          },
          onAbort: () => {
            // 已开下一轮生成时跳过，避免把新回复标成 stopped
            if (abortRef.current && abortRef.current !== ac) return;
            applyStoppedLocally();
            if (!stopToastShownRef.current) {
              stopToastShownRef.current = true;
              antMessage.info("已停止生成，可继续提问");
            }
            void refreshConversations();
            if (streamConvId) void syncSessionTasks(streamConvId);
            void syncStoppedFromServer(streamConvId, turnToken).then(() => {
              const msgs = useAssistantStore.getState().messages;
              const last = [...msgs].reverse().find((m) => m.role === "assistant" && m.stopped);
              if (
                last &&
                last.id &&
                last.id !== "greet" &&
                shouldOfferWordExport(last.id, last.content || "", pptMap, last.artifacts, imageMap)
              ) {
                void maybeGenerateDoc(last.id, last.content, streamConvId, { artifacts: last.artifacts });
              }
            });
          }
        },
        ac.signal
      );
    } finally {
      if (abortRef.current === ac) abortRef.current = null;
      // 兜底：确保流结束后定时器清理，最后一段内容已渲染
      if (renderTimer !== null) { clearTimeout(renderTimer); renderTimer = null; }
      if (!abortedRef.current && acc) flushRender();
      setStreaming(false);
    }
  };

  const displayMessages = useMemo(() => messages, [messages]);

  // ────────────────────── 渲染 ──────────────────────

  return (
    <div className="h-full max-h-full min-h-0 flex overflow-hidden">
      {/* ── 主聊天区 ── */}
      <div className="flex-1 min-w-0 min-h-0 flex flex-col border-r border-[#e8eef7] bg-white">
        {/* 头部 */}
        <div className="h-14 shrink-0 px-5 border-b border-[#eef2f8] flex items-center justify-between">
          <div>
            <div className="flex items-center gap-2">
              <Typography.Title level={4} className="!mb-0 !text-[17px]">AI 办公助手</Typography.Title>
              <Tag color="blue" className="!text-xs !px-1.5 !py-0">BETA</Tag>
            </div>
            <div className="text-xs text-slate-400 -mt-0.5">您的智能办公伙伴，帮您高效处理各类办公任务</div>
          </div>
          <Button icon={<SettingOutlined />} onClick={() => setSettingsOpen(true)}>助手设置</Button>
        </div>

        {/* 消息列表 */}
        <div data-coach="assistant-results" ref={listRef} className="flex-1 min-h-0 overflow-auto px-6 py-5 space-y-5 bg-[#f8fafc]">
          {displayMessages.map((item) => {
            const isUser = item.role === "user";
            return (
              <div key={item.id} className={`flex ${isUser ? "justify-end" : "justify-start"} gap-3`}>
                {/* AI 头像 */}
                {!isUser && <AIAssistantAvatar />}
                {/* 消息内容 */}
                <div className={`max-w-[75%] ${isUser ? "items-end" : "items-start"} flex flex-col`}>
                  {!isUser && <div className="text-xs text-slate-400 mb-1 ml-1">AI 办公助手</div>}
                  <div className={`rounded-2xl px-4 py-3 text-[14px] leading-relaxed whitespace-pre-wrap ${
                    isUser
                      ? "bg-[#246BFE] text-white rounded-br-md"
                      : "bg-white text-slate-700 border border-[#e8eef7] shadow-sm rounded-bl-md"
                  }`}>
                    {item.content || (!isUser && streaming && !item.stopped ? "…" : "")}
                    {!isUser && item.stopped && !(item.content || "").trim() ? (
                      <span className="block text-xs text-slate-400">（未生成内容）</span>
                    ) : null}
                    {item.stopped ? (
                      <span className="block mt-2 text-xs text-slate-400">（已停止生成）</span>
                    ) : null}
                  </div>
                  {/* 时间戳 */}
                  <div className={`text-[11px] text-slate-400 mt-1 ${isUser ? "mr-1" : "ml-1"}`}>
                    {item.created_at ? formatTime(new Date(item.created_at)) : formatTime(new Date())}
                  </div>
                  {/* 文件附件 */}
                  {item.files && item.files.length > 0 && (
                    <div className="mt-2 space-y-2 w-full">
                      {item.files.map((f) => {
                        const fi = getFileIcon(f.filename);
                        const IconComp = fi.icon;
                        const isImg = isPreviewableImageFile(f.filename, f.content_type);
                        const previewSrc = f.id
                          ? uploadedFileContentUrl(f.id)
                          : (f.url && !/^https?:\/\//i.test(f.url) ? f.url : "");
                        return (
                          <div key={f.id} className="rounded-xl border border-[#e8eef7] bg-white px-3 py-2.5 flex items-center gap-3 shadow-sm">
                            {isImg && previewSrc ? (
                              <AuthPreviewImage
                                src={previewSrc}
                                alt={f.filename}
                                className="w-10 h-10 rounded-lg object-cover shrink-0"
                              />
                            ) : (
                              <div className="w-10 h-10 rounded-lg flex items-center justify-center" style={{ background: fi.bg }}>
                                <IconComp style={{ color: fi.color }} className="text-lg" />
                              </div>
                            )}
                            <div className="flex-1 min-w-0">
                              <div className="text-sm font-medium text-slate-700 truncate">{f.filename}</div>
                              <div className="text-xs text-slate-400">{formatSize(f.size)}</div>
                            </div>
                            {isUser && <CheckCircleFilled className="text-[#10B981] text-lg" />}
                          </div>
                        );
                      })}
                    </div>
                  )}
                  {/* AI 回复：PPT 产物卡片 */}
                  {!isUser && (() => {
                    const ppt = pptMap[item.id];
                    if (!ppt) return null;
                    const now = new Date();
                    return (
                      <div className="mt-3 rounded-xl border border-[#fde8e8] bg-[#fff8f8] p-3 w-full">
                        <div className="flex items-center gap-3">
                          <div className="w-10 h-10 rounded-lg bg-[#EF4444]/10 flex items-center justify-center">
                            <FilePptOutlined className="text-[#EF4444] text-lg" />
                          </div>
                          <div className="flex-1 min-w-0">
                            <div className="text-sm font-medium text-slate-700 truncate">{ppt.filename}</div>
                            <div className="text-xs text-slate-400">
                              {formatSize(ppt.size)} · {formatTime(now)} 生成
                            </div>
                          </div>
                          <CheckCircleFilled className="text-[#10B981] text-lg" />
                        </div>
                        <div className="mt-2 flex gap-2">
                          <Button
                            size="small"
                            icon={<DownloadOutlined />}
                            disabled={!isSafePptName(ppt.filename)}
                            onClick={() => {
                              if (!isSafePptName(ppt.filename)) {
                                antMessage.error("文件名不合法，无法下载");
                                return;
                              }
                              void downloadWithAuth(
                                `/api/v1/ppt/download/${encodeURIComponent(ppt.filename)}`,
                                ppt.filename
                              ).catch(() => antMessage.error("下载失败"));
                            }}
                          >
                            下载 PPT
                          </Button>
                          <Button
                            size="small"
                            onClick={() => {
                              const parsed = parseAssistantPptOutline(item.content);
                              const titleLine =
                                parsed.title ||
                                item.content.split("\n").find((l) => l.trim())?.replace(/^#+\s*/, "").slice(0, 40) ||
                                "演示文稿";
                              savePptDraft({
                                title: titleLine.slice(0, 80),
                                subtitle: parsed.subtitle,
                                reference_text: item.content.slice(0, 8000),
                                pages: parsed.pages || parsed.slides.length || 8,
                                style: parsed.style || "科技蓝",
                                slides: parsed.slides.length ? parsed.slides : undefined,
                                filename: ppt.filename,
                                conversation_id: conversationId
                              });
                              navigate("/ppt?from=assistant");
                            }}
                          >
                            在 PPT Agent 中编辑
                          </Button>
                        </div>
                      </div>
                    );
                  })()}
                  {/* AI 回复：生图预览卡片（支持多张） */}
                  {!isUser && (() => {
                    const imgs = asImageList(imageMap[item.id]);
                    if (!imgs.length) return null;
                    return (
                      <div className="mt-3 space-y-3 w-full">
                        {imgs.map((img, idx) => {
                          const downloadUrl =
                            img.url || `/api/v1/assistant/images/${encodeURIComponent(img.filename)}`;
                          const openPreview = () => setPreviewImage({ images: imgs, index: idx });
                          return (
                            <div
                              key={`${img.id || img.filename}-${idx}`}
                              className="rounded-xl border border-[#ebe4ff] bg-[#faf8ff] p-3 w-full"
                            >
                              {imgs.length > 1 ? (
                                <div className="text-xs text-[#6d28d9] mb-2 font-medium">
                                  结果 {idx + 1}/{imgs.length}
                                </div>
                              ) : null}
                              <div
                                className="rounded-lg bg-white border border-[#f0ecff] overflow-hidden mb-2 cursor-zoom-in"
                                onClick={openPreview}
                                title="点击放大预览"
                              >
                                <AuthPreviewImage src={downloadUrl} alt={img.filename} />
                              </div>
                              <div className="flex items-center gap-3">
                                <div className="w-10 h-10 rounded-lg bg-[#8B5CF6]/10 flex items-center justify-center">
                                  <FileImageOutlined className="text-[#8B5CF6] text-lg" />
                                </div>
                                <div className="flex-1 min-w-0">
                                  <div className="text-sm font-medium text-slate-700 truncate">{img.filename}</div>
                                  <div className="text-xs text-slate-400">{formatSize(img.size)}</div>
                                </div>
                                <Button size="small" icon={<EyeOutlined />} onClick={openPreview}>
                                  预览
                                </Button>
                                <Button
                                  size="small"
                                  icon={<DownloadOutlined />}
                                  disabled={!isSafeImgName(img.filename)}
                                  onClick={() => {
                                    if (!isSafeImgName(img.filename)) {
                                      antMessage.error("文件名不合法，无法下载");
                                      return;
                                    }
                                    void downloadWithAuth(downloadUrl, img.filename).catch(() =>
                                      antMessage.error("下载失败")
                                    );
                                  }}
                                >
                                  下载
                                </Button>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    );
                  })()}
                  {/* AI 回复：Word 文档卡片（需开启设置；PPT / 生图相关回复不展示） */}
                  {!isUser && autoGenerateDocx && shouldOfferWordExport(item.id, item.content || "", pptMap, item.artifacts, imageMap) && (
                    (() => {
                      const doc = docMap[item.id];
                      const isGen = generatingDoc === item.id;
                      if (!doc && !isGen) {
                        return (
                          <div className="mt-3 flex items-center gap-2">
                            <Button
                              size="small"
                              icon={<FileWordOutlined />}
                              onClick={() => void maybeGenerateDoc(item.id, item.content, conversationId, { artifacts: item.artifacts })}
                            >
                              导出 Word 文档
                            </Button>
                            <span className="text-xs text-slate-400">
                              {replyStyle !== "简洁" ? "长回复将自动生成" : "简洁模式下需手动导出"}
                            </span>
                          </div>
                        );
                      }
                      const now = new Date();
                      return (
                        <div className="mt-3 rounded-xl border border-[#e4ecf8] bg-[#f7f9fc] p-3 w-full">
                          <div className="flex items-center gap-3">
                            <div className="w-10 h-10 rounded-lg bg-[#246BFE]/10 flex items-center justify-center">
                              <FileWordOutlined className="text-[#246BFE] text-lg" />
                            </div>
                            <div className="flex-1 min-w-0">
                              <div className="text-sm font-medium text-slate-700 truncate">{doc?.filename ?? "正在生成文档..."}</div>
                              <div className="text-xs text-slate-400">
                                {doc ? `${formatSize(doc.size)} · ${formatTime(now)} 生成` : "请稍候..."}
                              </div>
                            </div>
                            {doc && <CheckCircleFilled className="text-[#10B981] text-lg" />}
                          </div>
                          {doc && (
                            <div className="mt-2 flex gap-2">
                              <Button size="small" icon={<EyeOutlined />} onClick={() => { setPreviewDoc(doc); setPreviewContent(docContentMap[item.id] || ""); }}>预览</Button>
                              <Button
                                size="small"
                                icon={<DownloadOutlined />}
                                disabled={!isSafeDocxName(doc.filename)}
                                onClick={() => {
                                  if (!isSafeDocxName(doc.filename)) {
                                    antMessage.error("文件名不合法，无法下载");
                                    return;
                                  }
                                  void downloadWithAuth(
                                    `/api/v1/assistant/docx/download/${encodeURIComponent(doc.filename)}`,
                                    doc.filename
                                  ).catch(() => antMessage.error("下载失败"));
                                }}
                              >
                                下载
                              </Button>
                              <Button size="small" icon={<CopyOutlined />} onClick={() => { void navigator.clipboard.writeText(item.content); antMessage.success("已复制"); }}>复制内容</Button>
                            </div>
                          )}
                        </div>
                      );
                    })()
                  )}
                </div>
                {/* 用户头像 */}
                {isUser && <UserAvatar />}
              </div>
            );
          })}
        </div>

        {/* 输入区 */}
        <div className="border-t border-[#eef2f8] p-4 bg-white shrink-0">
          {nextActionHint === "ppt" && (
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <span className="text-xs text-slate-400">建议下一步</span>
              <button
                type="button"
                className="rounded-full border border-[#246BFE]/40 bg-[#eef4ff] px-3 py-1 text-xs text-[#246BFE] hover:bg-[#e0ebff]"
                onClick={() => {
                  setNextActionHint(null);
                  void send("请根据刚才的 Excel 分析做成数据分析 PPT");
                }}
              >
                根据分析结果生成 PPT
              </button>
            </div>
          )}
          {nextActionHint === "open_attendance" && (
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <span className="text-xs text-slate-400">建议下一步</span>
              <button
                type="button"
                className="rounded-full border border-[#246BFE]/40 bg-[#eef4ff] px-3 py-1 text-xs text-[#246BFE] hover:bg-[#e0ebff]"
                onClick={() => {
                  setNextActionHint(null);
                  window.location.assign("/attendance");
                }}
              >
                打开考勤中心
              </button>
            </div>
          )}
          {/* 待引用文件（含重复上传自动引用） */}
          {pendingFiles.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-2">
              {(() => {
                const pendingImageList = pendingFiles
                  .filter((x) => isPreviewableImageFile(x.filename, x.content_type) && x.id)
                  .map((x) => ({
                    ...x,
                    url: uploadedFileContentUrl(x.id),
                  }));
                return pendingFiles.map((f) => {
                const isImg = isPreviewableImageFile(f.filename, f.content_type);
                const previewSrc = f.id
                  ? uploadedFileContentUrl(f.id)
                  : (f.url && !/^https?:\/\//i.test(f.url) ? f.url : "");
                const pendingIdx = pendingImageList.findIndex((x) => x.id === f.id);
                const openPendingPreview = () => {
                  if (!isImg || !previewSrc || pendingIdx < 0) return;
                  setPreviewImage({ images: pendingImageList, index: pendingIdx });
                };
                return (
                  <div
                    key={f.id}
                    className={`relative inline-flex items-center gap-2 rounded-lg border border-[#e4ecf8] bg-white px-2 py-1.5 ${
                      isImg && previewSrc ? "cursor-zoom-in hover:border-[#c4b5fd]" : ""
                    }`}
                    onClick={openPendingPreview}
                    title={isImg && previewSrc ? "点击预览图片" : undefined}
                    role={isImg && previewSrc ? "button" : undefined}
                    tabIndex={isImg && previewSrc ? 0 : undefined}
                    onKeyDown={
                      isImg && previewSrc
                        ? (e) => {
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              openPendingPreview();
                            }
                          }
                        : undefined
                    }
                  >
                    {isImg && previewSrc ? (
                      <AuthPreviewImage
                        src={previewSrc}
                        alt={f.filename}
                        className="w-10 h-10 rounded object-cover shrink-0 pointer-events-none"
                      />
                    ) : (
                      <FileImageOutlined className={isImg ? "text-[#8B5CF6]" : "text-slate-400"} />
                    )}
                    <span className="text-xs text-slate-600 max-w-[120px] truncate">{f.filename}</span>
                    {isImg && previewSrc ? (
                      <button
                        type="button"
                        className="text-[#8B5CF6] hover:text-[#6d28d9] text-xs inline-flex items-center"
                        title="预览"
                        onClick={(e) => {
                          e.stopPropagation();
                          openPendingPreview();
                        }}
                      >
                        <EyeOutlined />
                      </button>
                    ) : null}
                    <button
                      type="button"
                      className="text-slate-400 hover:text-slate-600 text-xs"
                      title="移除"
                      onClick={(e) => {
                        e.stopPropagation();
                        useAssistantStore
                          .getState()
                          .setPendingFiles(pendingFiles.filter((x) => x.id !== f.id));
                      }}
                    >
                      ×
                    </button>
                  </div>
                );
              });
              })()}
            </div>
          )}
          {/* 快捷标签 */}
          <div className="flex flex-wrap gap-2 mb-3">
            {QUICK_CHIPS.filter((chip) => {
              if (chip === "知识库问答") return true;
              if (chip === "生成 PPT") return enabledSkills.includes("生成PPT");
              return enabledSkills.includes(chip);
            }).map((chip) => {
              const chipSelected = activeQuickChip === chip;
              return (
              <button
                key={chip}
                type="button"
                aria-pressed={chipSelected}
                className={`rounded-full border px-3 py-1 text-xs transition-colors ${
                  chipSelected
                    ? "border-[#246BFE] bg-[#eef4ff] text-[#246BFE] font-medium shadow-sm"
                    : "border-[#e4ecf8] bg-[#f7f9fc] text-slate-600 hover:border-[#246BFE] hover:text-[#246BFE]"
                }`}
                onClick={() => {
                  if (chip === "生成 PPT") {
                    openPptAgent();
                    return;
                  }
                  if (chip === "文生图" || chip === "图生图") {
                    startImageGen(chip);
                    return;
                  }
                  if (chip === "分析文档" && pendingFiles.length === 0) {
                    selectToolByChip(chip);
                    antMessage.info("请先上传 PDF / Word / 文本文件，再点击「分析文档」");
                    return;
                  }
                  if (chip === "翻译内容") {
                    selectToolByChip(chip);
                    startTranslate();
                    return;
                  }
                  if (chip === "总结会议纪要") {
                    selectToolByChip(chip);
                    if (hasMeetingContext) {
                      void send(CHIP_PROMPTS[chip] ?? chip, { forceTool: CHIP_TOOL_MAP[chip] });
                      return;
                    }
                    setInput((prev) => (prev.trim() ? prev : MEETING_SUMMARY_TEMPLATE));
                    antMessage.info("请粘贴会议记录或上传纪要文件后再发送；主题/时间/负责人可不填全");
                    return;
                  }
                  if (chip === "出勤洞察") {
                    startAttendanceInsight();
                    return;
                  }
                  selectToolByChip(chip);
                  void send(CHIP_PROMPTS[chip] ?? chip, { forceTool: CHIP_TOOL_MAP[chip] });
                }}
              >
                {chip}
              </button>
            );
            })}
          </div>
          {/* 文件上传进度区域 */}
          {uploadTask && (
            <div className="mb-2 rounded-xl border border-[#dbe5f3] bg-[#fbfcfe] px-3 py-2">
              <div className="flex items-center justify-between text-xs text-slate-600 mb-1">
                <span className="truncate max-w-[70%]">{uploadTask.label ?? "正在上传"}：{uploadTask.filename}</span>
                <span className="text-[#246BFE] font-medium">{uploadTask.percent}%</span>
              </div>
              <Progress percent={uploadTask.percent} showInfo={false} strokeColor="#246BFE" trailColor="#eef2f8" size="small" />
            </div>
          )}
          {/* 输入框 */}
          <div className="rounded-2xl border border-[#dbe5f3] bg-[#fbfcfe] p-3">
            {selectedTool ? (
              <div className="mb-2 flex items-center gap-2">
                <Tag
                  closable
                  onClose={() => {
                    setSelectedTool(null);
                    setSelectedImageChip(null);
                  }}
                  className="!m-0 !rounded-full !border !border-[#246BFE]/35 !bg-[#eef4ff] !px-2.5 !py-0.5 !text-xs !font-medium !text-[#1d4ed8]"
                >
                  已选工具：{selectedTool.label}
                </Tag>
              </div>
            ) : null}
            <Input.TextArea data-coach="assistant-input"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              autoSize={{ minRows: 2, maxRows: 5 }}
              variant="borderless"
              placeholder="请输入问题或指令；可 Ctrl+V 粘贴图片，或点下方「上传文件」"
              onPaste={onInputPaste}
              onPressEnter={(e) => { if (!e.shiftKey) { e.preventDefault(); void send(); } }}
            />
            <div className="mt-2 flex items-center gap-2 flex-wrap">
              <Upload
                showUploadList={false}
                accept=".pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,.md,.csv,.png,.jpg,.jpeg,.gif,.webp,.json,.mp3,.wav,.m4a,.aac,.flac,.ogg,.opus,.amr,.wma,.webm"
                beforeUpload={(file) => {
                  void uploadPendingFile(file as File);
                  return false;
                }}
              >
                <Button size="small" icon={<PaperClipOutlined />}>上传文件</Button>
              </Upload>
              <Button
                size="small"
                icon={<ToolOutlined />}
                type="default"
                className={
                  selectedTool
                    ? "!border-[#246BFE] !bg-[#eef4ff] !text-[#1d4ed8] !font-medium"
                    : undefined
                }
                onClick={() => void openToolPicker()}
              >
                调用工具
              </Button>
              <Button size="small" onClick={mentionKnowledgeBase}>
                @知识库
              </Button>
              <label
                className={`inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2 py-1 text-xs transition-colors ${
                  webSearchEnabled
                    ? "border-[#246BFE] bg-[#eef4ff] text-[#246BFE]"
                    : "border-[#e4ecf8] bg-white text-slate-600"
                }`}
                title={
                  webSearchEnabled
                    ? "已开启：通用对话将联网搜索，PPT/文档/Excel 等专业任务仍走对应工具"
                    : "开启后，通用对话将联网搜索；专业任务仍走意图识别"
                }
              >
                <GlobalOutlined />
                上网功能
                <Switch size="small" checked={webSearchEnabled} onChange={setWebSearchEnabled} />
              </label>
              {streaming ? (
                <Button
                  danger
                  type="default"
                  htmlType="button"
                  className="!ml-auto"
                  icon={<StopOutlined />}
                  onClick={stopGenerating}
                >
                  停止生成
                </Button>
              ) : (
                <Button
                  type="primary"
                  className="!ml-auto"
                  icon={<SendOutlined />}
                  disabled={uploadingCount > 0 || Boolean(uploadTask)}
                  onClick={() => void send()}
                >
                  发送
                </Button>
              )}
            </div>
          </div>
          <div className="text-xs text-slate-500 mt-2 text-center">
            {streaming ? (
              "生成中可随时点击「停止生成」打断"
            ) : selectedTool ? (
              <>
                已指定
                <span className="mx-0.5 font-semibold text-[#246BFE]">「{selectedTool.label}」</span>
                ，发送时将直接调用该工具
              </>
            ) : webSearchEnabled ? (
              "上网已开启：通用对话将联网搜索，专业任务仍走对应工具"
            ) : (
              "Shift + Enter 换行，Enter 发送"
            )}
          </div>
        </div>
      </div>

      {/* ── 右侧面板 ── */}
      <aside className="w-[340px] shrink-0 min-h-0 bg-[#f8fafc] overflow-auto p-4 space-y-4">
        {/* 推荐技能 */}
        <section className="bg-white rounded-xl border border-[#e8eef7] p-4">
          <div className="flex items-center justify-between mb-3">
            <div className="text-sm font-semibold text-slate-800">推荐技能</div>
            <button type="button" className="text-xs text-[#246BFE] hover:underline" onClick={() => setSettingsOpen(true)}>更多技能 &gt;</button>
          </div>
          <div className="grid grid-cols-2 gap-2">
            {SKILL_LIST.filter((s) => enabledSkills.includes(s.title)).map((s) => {
              const IconComp = s.icon;
              return (
                <button
                  key={s.title}
                  type="button"
                  onClick={() => {
                    if (s.path === "/ppt" || s.title === "生成PPT") {
                      openPptAgent();
                      return;
                    }
                    if (s.path) {
                      navigate(s.path);
                      return;
                    }
                    if (s.title === "文生图" || s.title === "图生图") {
                      startImageGen(s.title);
                      return;
                    }
                    if (s.title === "分析文档" && pendingFiles.length === 0) {
                      antMessage.info("请先上传 PDF / Word / 文本文件，再进行分析");
                      return;
                    }
                    if (s.title === "翻译内容") {
                      startTranslate();
                      return;
                    }
                    if (s.title === "总结会议纪要") {
                      selectToolByChip("总结会议纪要");
                      if (hasMeetingContext) {
                        void send(s.prompt ?? s.title, { forceTool: "summary_tool" });
                        return;
                      }
                      setInput((prev) => (prev.trim() ? prev : MEETING_SUMMARY_TEMPLATE));
                      antMessage.info("请粘贴会议记录或上传纪要文件后再发送；主题/时间/负责人可不填全");
                      return;
                    }
                    if (s.title === "出勤洞察") {
                      startAttendanceInsight();
                      return;
                    }
                    void send(s.prompt ?? s.title);
                  }}
                  className="rounded-xl border border-[#eef2f8] bg-[#f7f9fc] px-2.5 py-2.5 text-left hover:border-[#246BFE] hover:bg-[#eef4ff] hover:shadow-sm transition-all flex items-start gap-2"
                >
                  <div
                    className="w-8 h-8 rounded-lg flex items-center justify-center shrink-0"
                    style={{ background: `${s.color}18` }}
                  >
                    <IconComp style={{ color: s.color, fontSize: 15 }} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="text-[13px] font-semibold text-slate-800 leading-tight truncate">{s.title}</div>
                    <div className="text-[11px] text-slate-400 mt-0.5 leading-snug line-clamp-2">{s.desc}</div>
                  </div>
                </button>
              );
            })}
          </div>
        </section>

        {/* 历史对话 */}
        <section className="bg-white rounded-xl border border-[#e8eef7] p-4">
          <div className="flex items-center justify-between mb-3">
            <div className="text-sm font-semibold text-slate-800">历史对话</div>
            <button data-coach="assistant-history"
              type="button"
              className="text-xs text-[#246BFE] hover:underline"
              onClick={() => {
                void refreshConversations();
                setHistorySearch("");
                setHistoryAllOpen(true);
              }}
            >
              查看全部 &gt;
            </button>
          </div>
          <div className="space-y-1 max-h-56 overflow-auto">
            {conversations.length === 0 && <div className="text-xs text-slate-400 py-2">暂无历史，发送消息后自动保存</div>}
            {previewConversations.map((c) =>
              renderConversationItem(c, () => void openConversation(c.id))
            )}
            {conversations.length > HISTORY_PREVIEW_LIMIT ? (
              <button
                type="button"
                className="w-full text-xs text-[#246BFE] py-2 hover:underline"
                onClick={() => {
                  void refreshConversations();
                  setHistorySearch("");
                  setHistoryAllOpen(true);
                }}
              >
                还有 {conversations.length - HISTORY_PREVIEW_LIMIT} 条对话，点击查看全部
              </button>
            ) : null}
          </div>
        </section>

        {/* 任务提取 */}
        <section className="bg-white rounded-xl border border-[#e8eef7] p-4">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <div className="text-sm font-semibold text-slate-800">任务提取（本次会话）</div>
              {tasksSyncing ? <span className="text-[11px] text-slate-400">同步中…</span> : null}
            </div>
            <button
              type="button"
              className="text-xs text-[#246BFE] hover:underline"
              onClick={() => openTaskCenter()}
            >
              查看全部 &gt;
            </button>
          </div>
          <div className="space-y-2 max-h-56 overflow-auto pr-1">
            {tasks.length === 0 && (
              <div className="text-xs text-slate-400">
                对话中的待办将自动出现在这里；助手完成后会自动勾选
              </div>
            )}
            {tasks.length > 0 && (
              <div className="text-[11px] text-slate-400 pb-1">点击任务可在任务中心编辑负责人与截止时间</div>
            )}
            {tasks.map((t) => (
              <div key={t.id} className="flex items-start gap-2 py-1.5 border-b border-[#f0f4f8] last:border-0">
                <Checkbox
                  className="mt-0.5"
                  checked={t.done}
                  onChange={(e) => {
                    const done = e.target.checked;
                    setTasks(tasks.map((x) => (x.id === t.id ? { ...x, done } : x)));
                    updateTask(t.id, { done }).catch(() => antMessage.error("任务状态更新失败"));
                  }}
                />
                <button
                  type="button"
                  className="flex-1 min-w-0 text-left cursor-pointer rounded-md -mx-1 px-1 hover:bg-[#f5f8ff] transition-colors"
                  onClick={() => openTaskCenter(t.id)}
                  title="在任务中心编辑"
                >
                  <div className={`text-sm leading-snug ${t.done ? "text-slate-400 line-through" : "text-slate-700"}`}>{t.text}</div>
                </button>
              </div>
            ))}
          </div>
        </section>
      </aside>

      {/* ── 文档预览 Modal ── */}
      <Modal
        open={!!previewDoc}
        title={previewDoc?.filename ?? "文档预览"}
        onCancel={() => setPreviewDoc(null)}
        footer={[
          <Button key="copy" icon={<CopyOutlined />} onClick={() => { if (previewContent) { void navigator.clipboard.writeText(previewContent); antMessage.success("已复制内容"); } }}>复制内容</Button>,
          <Button key="download" type="primary" icon={<DownloadOutlined />} onClick={() => { if (previewDoc) void downloadWithAuth(`/api/v1/assistant/docx/download/${previewDoc.filename}`, previewDoc.filename).catch(() => antMessage.error("下载失败")); }}>下载文档</Button>
        ]}
        width={700}
      >
        <div className="max-h-[60vh] overflow-auto prose prose-sm max-w-none">
          <div className="flex items-center gap-3 mb-3 pb-3 border-b border-slate-200">
            <div className="w-10 h-10 rounded-lg bg-[#EFF6FF] flex items-center justify-center">
              <FileWordOutlined className="text-[#246BFE] text-xl" />
            </div>
            <div>
              <div className="text-sm font-medium text-slate-800">{previewDoc?.filename}</div>
              <div className="text-xs text-slate-400">{previewDoc ? formatSize(previewDoc.size) : ""}</div>
            </div>
          </div>
          <div className="whitespace-pre-wrap text-sm text-slate-700 leading-relaxed">
            {previewContent || "暂无内容"}
          </div>
        </div>
      </Modal>

      {/* ── 生图大图预览 Modal ── */}
      <Modal
        open={!!previewImage}
        title={
          previewImage
            ? previewImage.images.length > 1
              ? `图片预览（${previewImage.index + 1}/${previewImage.images.length}）`
              : "图片预览"
            : "图片预览"
        }
        onCancel={() => setPreviewImage(null)}
        width={920}
        styles={{ body: { paddingTop: 12 } }}
        centered
        destroyOnClose
        footer={
          previewImage
            ? [
                ...(previewImage.images.length > 1
                  ? [
                      <Button
                        key="prev"
                        icon={<LeftOutlined />}
                        disabled={previewImage.index <= 0}
                        onClick={() =>
                          setPreviewImage((cur) =>
                            cur ? { ...cur, index: Math.max(0, cur.index - 1) } : cur
                          )
                        }
                      >
                        上一张
                      </Button>,
                      <Button
                        key="next"
                        icon={<RightOutlined />}
                        disabled={previewImage.index >= previewImage.images.length - 1}
                        onClick={() =>
                          setPreviewImage((cur) =>
                            cur
                              ? {
                                  ...cur,
                                  index: Math.min(cur.images.length - 1, cur.index + 1),
                                }
                              : cur
                          )
                        }
                      >
                        下一张
                      </Button>,
                    ]
                  : []),
                <Button
                  key="download"
                  type="primary"
                  icon={<DownloadOutlined />}
                  onClick={() => {
                    const img = previewImage.images[previewImage.index];
                    if (!img) return;
                    const url =
                      (img.url && !/^https?:\/\//i.test(img.url) ? img.url : "") ||
                      (img.id && !isSafeImgName(img.filename)
                        ? uploadedFileContentUrl(img.id)
                        : "") ||
                      (isSafeImgName(img.filename)
                        ? `/api/v1/assistant/images/${encodeURIComponent(img.filename)}`
                        : "") ||
                      (img.id ? uploadedFileContentUrl(img.id) : "");
                    if (!url) {
                      antMessage.error("无法下载该图片");
                      return;
                    }
                    void downloadWithAuth(url, img.filename || "image.jpg").catch(() =>
                      antMessage.error("下载失败")
                    );
                  }}
                >
                  下载图片
                </Button>,
              ]
            : null
        }
      >
        {previewImage ? (
          <div className="flex flex-col items-center gap-3">
            <div className="w-full rounded-lg bg-[#f8fafc] border border-[#eef2f8] overflow-auto max-h-[70vh] flex items-center justify-center p-2">
              <AuthPreviewImage
                src={
                  (() => {
                    const img = previewImage.images[previewImage.index];
                    if (!img) return "";
                    if (img.url && !/^https?:\/\//i.test(img.url)) return img.url;
                    if (isSafeImgName(img.filename || "")) {
                      return `/api/v1/assistant/images/${encodeURIComponent(img.filename)}`;
                    }
                    if (img.id) return uploadedFileContentUrl(img.id);
                    return img.url || "";
                  })()
                }
                alt={previewImage.images[previewImage.index]?.filename || "preview"}
                className="max-w-full max-h-[66vh] object-contain mx-auto block"
              />
            </div>
            <div className="text-sm text-slate-600 truncate max-w-full">
              {previewImage.images[previewImage.index]?.filename}
              {previewImage.images[previewImage.index]?.size
                ? ` · ${formatSize(previewImage.images[previewImage.index].size)}`
                : ""}
            </div>
          </div>
        ) : null}
      </Modal>

      <Drawer
        title="历史对话"
        open={historyAllOpen}
        onClose={() => setHistoryAllOpen(false)}
        width={400}
        destroyOnClose={false}
        extra={
          <Button
            type="primary"
            size="small"
            icon={<PlusOutlined />}
            onClick={() => {
              setHistoryAllOpen(false);
              void newChat();
            }}
          >
            新建对话
          </Button>
        }
      >
        <Input.Search
          allowClear
          placeholder="搜索对话标题"
          value={historySearch}
          onChange={(e) => setHistorySearch(e.target.value)}
          className="mb-4"
        />
        <div className="space-y-1">
          {filteredConversations.length === 0 ? (
            <div className="text-sm text-slate-400 py-8 text-center">
              {historySearch.trim() ? "没有匹配的对话" : "暂无历史，发送消息后自动保存"}
            </div>
          ) : (
            filteredConversations.map((c) =>
              renderConversationItem(c, () => void openConversationFromHistory(c.id))
            )
          )}
        </div>
      </Drawer>

      <Drawer
        title="助手设置"
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        width={360}
        destroyOnClose={false}
      >
        <div className="space-y-5">
          <div>
            <div className="text-sm font-medium text-slate-800 mb-2">回复风格</div>
            <Radio.Group
              value={replyStyle}
              onChange={(e) => setReplyStyle(e.target.value)}
              optionType="button"
              buttonStyle="solid"
              options={[
                { label: "简洁", value: "简洁" },
                { label: "正式", value: "正式" },
                { label: "详细", value: "详细" }
              ]}
            />
            <div className="text-xs text-slate-400 mt-2">影响后续每条回复；切换风格后建议新建对话对比效果最明显</div>
          </div>

          <Divider className="!my-1" />

          <div>
            <div className="text-sm font-medium text-slate-800 mb-1">当前模型</div>
            <div className="text-xs text-slate-500 rounded-lg bg-[#f7f9fc] border border-[#eef2f8] px-3 py-2">
              {modelLabel}
            </div>
            <div className="text-xs text-slate-400 mt-1">只读展示，接入点由服务端 .env 配置</div>
          </div>

          <Divider className="!my-1" />

          <div className="flex items-center justify-between gap-3">
            <div>
              <div className="text-sm font-medium text-slate-800">长回复自动生成 Word</div>
              <div className="text-xs text-slate-400 mt-0.5">关闭后不再显示 Word 导出，也不会自动生成文档卡片</div>
            </div>
            <Switch checked={autoGenerateDocx} onChange={setAutoGenerateDocx} />
          </div>

          <Divider className="!my-1" />

          <div>
            <div className="text-sm font-medium text-slate-800 mb-2">推荐技能显示</div>
            <div className="space-y-2">
              {ALL_SKILL_TITLES.map((title) => (
                <div key={title} className="flex items-center justify-between">
                  <span className="text-sm text-slate-600">{title}</span>
                  <Switch
                    size="small"
                    checked={enabledSkills.includes(title)}
                    onChange={(checked) => setSkillEnabled(title, checked)}
                  />
                </div>
              ))}
            </div>
          </div>
        </div>
      </Drawer>

      <Modal
        title="添加任务"
        open={addTaskOpen}
        onCancel={() => setAddTaskOpen(false)}
        onOk={() => void submitAddTask()}
        okText="添加"
        cancelText="取消"
      >
        <div className="space-y-3 pt-2">
          <div>
            <div className="text-xs text-slate-500 mb-1">任务内容 *</div>
            <Input
              value={addTaskForm.text}
              maxLength={200}
              placeholder="例如：完成周报编写"
              onChange={(e) => setAddTaskForm((f) => ({ ...f, text: e.target.value }))}
            />
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <div className="text-xs text-slate-500 mb-1">团队</div>
              <Input value={addTaskForm.team} placeholder="待分配" onChange={(e) => setAddTaskForm((f) => ({ ...f, team: e.target.value }))} />
            </div>
            <div>
              <div className="text-xs text-slate-500 mb-1">负责人</div>
              <Input value={addTaskForm.owner} placeholder="待分配" onChange={(e) => setAddTaskForm((f) => ({ ...f, owner: e.target.value }))} />
            </div>
            <div>
              <div className="text-xs text-slate-500 mb-1">截止</div>
              <Input value={addTaskForm.due} placeholder="待定" onChange={(e) => setAddTaskForm((f) => ({ ...f, due: e.target.value }))} />
            </div>
          </div>
        </div>
      </Modal>

      <Modal
        title="调用工具"
        open={toolPickerOpen}
        footer={null}
        onCancel={() => setToolPickerOpen(false)}
        width={640}
      >
        <div className="text-xs text-slate-500 mb-3">
          选择后将跳过意图识别，直接调用对应 Tool；发送前可在输入框上方取消选择。
        </div>
        <div className="grid grid-cols-2 gap-2 max-h-[420px] overflow-auto">
          {assistantTools.map((tool) => (
            <button
              key={tool.name}
              type="button"
              disabled={toolsLoading}
              onClick={() => {
                if (tool.name === "ppt_tool") {
                  openPptAgent();
                  return;
                }
                pickAssistantTool(tool);
              }}
              className={`rounded-xl border p-3 text-left transition-all hover:border-[#246BFE] hover:bg-[#eef4ff] ${
                selectedTool?.name === tool.name
                  ? "border-[#246BFE] bg-[#eef4ff] ring-1 ring-[#246BFE]/25"
                  : "border-[#eef2f8] bg-[#f7f9fc]"
              }`}
            >
              <div
                className={`text-sm font-medium ${
                  selectedTool?.name === tool.name ? "text-[#1d4ed8]" : "text-slate-800"
                }`}
              >
                {tool.label}
              </div>
              <div className="text-xs text-slate-500 mt-1 leading-relaxed">
                {tool.name === "ppt_tool" ? "打开 PPT Agent 编辑器" : tool.hint}
              </div>
              {tool.requires_files ? (
                <div className="text-[11px] text-amber-600 mt-1.5">需先上传文件</div>
              ) : null}
            </button>
          ))}
        </div>
      </Modal>
    </div>
  );
}
