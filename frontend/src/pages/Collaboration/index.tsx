import { useEffect, useRef, useState } from "react";
import * as Y from "yjs";
import * as XLSX from "xlsx";
import { Alert, Button, Drawer, Form, Input, Modal, Popconfirm, Select, Spin, Tag, message } from "antd";
import { AppstoreOutlined, CalendarOutlined, DeleteOutlined, FileTextOutlined, FolderOpenOutlined, MessageOutlined, PaperClipOutlined, PlusOutlined, ReloadOutlined, TeamOutlined, UserAddOutlined } from "@ant-design/icons";
import { collab, type SharedArtifactVersion, type SharedDocument, type SharedSpreadsheet, type SharedSpace, type SharedTask, type SpaceSummary } from "../../services/collaboration";
import { useAuthStore } from "../../stores/auth";
import { ensureOwnerAuth, getOwnerId } from "../../utils/ownerId";
import RichDocumentEditor from "./RichDocumentEditor";
import BasicExcelEditor from "./BasicExcelEditor";
import "./collaboration.css";

const columns = [{ value: "todo", label: "待办" }, { value: "doing", label: "进行中" }, { value: "review", label: "待验收" }, { value: "done", label: "已完成" }] as const;
const roles = { owner: "负责人", editor: "协作成员", viewer: "只读成员" };
const emptyTask: SharedTask = { id: "", title: "", description: "", assignee_id: "", due_date: "", status: "todo", version: 1 };
const documentTemplates = [
  { key: "minutes", label: "会议纪要", note: "结论、行动项、负责人", title: "会议纪要 - ", content: "# 会议主题\n\n# 参会人员\n\n# 讨论结论\n1. \n\n# 行动项\n- [ ] 事项：\n  负责人：\n  截止时间：\n\n# 待确认问题\n- " },
  { key: "project", label: "项目方案", note: "目标、里程碑、风险、验收", title: "项目协作方案 - ", content: "# 项目目标\n\n# 范围与交付物\n\n# 里程碑\n- 阶段一：\n- 阶段二：\n\n# 风险与应对\n- 风险：\n  应对：\n\n# 验收标准\n- " },
  { key: "issue", label: "问题协同", note: "影响、进展、复盘和措施", title: "问题处理记录 - ", content: "# 问题现象\n\n# 影响范围\n\n# 当前处理进展\n\n# 临时方案\n\n# 根因与复盘\n\n# 后续措施\n- [ ] 措施：\n  负责人：\n  截止时间：" },
  { key: "review", label: "材料评审", note: "评审意见与最终确认", title: "材料评审记录 - ", content: "# 评审材料\n\n# 评审维度\n- 准确性：\n- 完整性：\n- 风险与合规：\n\n# 修改意见\n- \n\n# 最终结论\n- [ ] 通过\n- [ ] 修改后复审" },
] as const;
function errorText(error: unknown) {
  const err = error as { response?: { data?: { detail?: unknown } }; message?: string };
  return typeof err.response?.data?.detail === "string" ? err.response.data.detail : err.message || "操作失败，请重试";
}
function fileSize(bytes: number) {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.ceil(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
type Collaborator = { id: string; name: string; editing?: boolean; cell?: string };
type ProjectItemType = "task" | "milestone" | "document" | "spreadsheet" | "asset";
type ProjectItem = { type: ProjectItemType; id: string; label: string };
function projectItems(space: SharedSpace): ProjectItem[] {
  return [
    ...space.tasks.map(item => ({ type: "task" as const, id: item.id, label: `待办 · ${item.title}` })),
    ...space.milestones.map(item => ({ type: "milestone" as const, id: item.id, label: `里程碑 · ${item.title}` })),
    ...space.documents.map(item => ({ type: "document" as const, id: item.id, label: `文档 · ${item.title}` })),
    ...space.spreadsheets.map(item => ({ type: "spreadsheet" as const, id: item.id, label: `表格 · ${item.title}` })),
    ...space.assets.map(item => ({ type: "asset" as const, id: item.id, label: `资料 · ${item.filename}` })),
  ];
}
function collaborationSocketUrl(spaceId: string, documentId: string, ownerId: string, ticket: string, displayName: string) {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const query = new URLSearchParams({ owner_id: ownerId, ticket, display_name: displayName || "协作成员" });
  return `${proto}//${window.location.host}/api/v1/collaboration/${encodeURIComponent(spaceId)}/documents/${encodeURIComponent(documentId)}/ws?${query}`;
}
function spreadsheetSocketUrl(spaceId: string, sheetId: string, ownerId: string, ticket: string, displayName: string) {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const query = new URLSearchParams({ owner_id: ownerId, ticket, display_name: displayName || "协作成员" });
  return `${proto}//${window.location.host}/api/v1/collaboration/${encodeURIComponent(spaceId)}/spreadsheets/${encodeURIComponent(sheetId)}/ws?${query}`;
}
type SheetFieldType = "text" | "number" | "currency" | "date" | "status";
type SheetSnapshot = { rows: number; columns: number; cells: Record<string, string>; fieldTypes: Record<string, SheetFieldType>; frozenRows: number };
const defaultSheet = (): SheetSnapshot => ({ rows: 12, columns: 6, cells: { "0:0": "事项", "0:1": "负责人", "0:2": "截止日期", "0:3": "状态", "0:4": "进度", "0:5": "备注" }, fieldTypes: { E: "number", C: "date", D: "status" }, frozenRows: 1 });
function parseSheet(raw: string): SheetSnapshot { try { const data = JSON.parse(raw) as Partial<SheetSnapshot>; return { rows: Math.max(2, Math.min(100, Number(data.rows) || 12)), columns: Math.max(2, Math.min(26, Number(data.columns) || 6)), cells: typeof data.cells === "object" && data.cells ? data.cells as Record<string, string> : {}, fieldTypes: typeof data.fieldTypes === "object" && data.fieldTypes ? data.fieldTypes as Record<string, SheetFieldType> : {}, frozenRows: Math.max(0, Math.min(3, Number(data.frozenRows) || 1)) }; } catch { return defaultSheet(); } }
function sheetColumns(count: number) { return Array.from({ length: count }, (_, index) => String.fromCharCode(65 + index)); }
function applyTextChange(text: Y.Text, next: string) {
  const current = text.toString(); if (current === next) return;
  let start = 0; while (start < current.length && start < next.length && current[start] === next[start]) start++;
  let currentEnd = current.length; let nextEnd = next.length;
  while (currentEnd > start && nextEnd > start && current[currentEnd - 1] === next[nextEnd - 1]) { currentEnd--; nextEnd--; }
  text.doc?.transact(() => { text.delete(start, currentEnd - start); text.insert(start, next.slice(start, nextEnd)); }, "local");
}
function safeRichHtml(value: string) {
  const document = new DOMParser().parseFromString(value, "text/html");
  document.querySelectorAll("script,style,iframe,object,embed").forEach(node => node.remove());
  document.querySelectorAll("*").forEach(element => {
    [...element.attributes].forEach(attribute => {
      if (attribute.name.toLowerCase().startsWith("on") || (/^(href|src)$/i.test(attribute.name) && /^javascript:/i.test(attribute.value))) element.removeAttribute(attribute.name);
    });
  });
  return document.body.innerHTML;
}
function richHtmlToMarkdown(value: string) {
  const document = new DOMParser().parseFromString(safeRichHtml(value), "text/html");
  const walk = (node: ChildNode): string => {
    if (node.nodeType === Node.TEXT_NODE) return node.textContent || "";
    const element = node as HTMLElement;
    const children = [...node.childNodes].map(walk).join("");
    switch (element.tagName?.toLowerCase()) {
      case "h1": return `# ${children}\n\n`;
      case "h2": return `## ${children}\n\n`;
      case "h3": return `### ${children}\n\n`;
      case "strong": case "b": return `**${children}**`;
      case "em": case "i": return `*${children}*`;
      case "a": return `[${children}](${element.getAttribute("href") || ""})`;
      case "img": return `![${element.getAttribute("alt") || "图片"}](${element.getAttribute("src") || ""})`;
      case "li": return `- ${children.trim()}\n`;
      case "p": return `${children}\n\n`;
      case "br": return "\n";
      default: return children;
    }
  };
  return [...document.body.childNodes].map(walk).join("").replace(/\n{3,}/g, "\n\n").trim();
}

export default function CollaborationPage() {
  const user = useAuthStore(s => s.user);
  const [spaces, setSpaces] = useState<SpaceSummary[]>([]);
  const [selected, setSelected] = useState("");
  const [workspaceTab, setWorkspaceTab] = useState<"overview" | "documents" | "sheets" | "assets" | "milestones" | "discussion" | "links">("overview");
  const [space, setSpace] = useState<SharedSpace | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [synced, setSynced] = useState("");
  const [dialog, setDialog] = useState<"create" | "join" | null>(null);
  const [inviteOpen, setInviteOpen] = useState(false);
  const [invite, setInvite] = useState("");
  const [editing, setEditing] = useState<SharedTask | null>(null);
  const [editingDocument, setEditingDocument] = useState<SharedDocument | null>(null);
  const [editingSheet, setEditingSheet] = useState<SharedSpreadsheet | null>(null);
  const [sheetData, setSheetData] = useState<SheetSnapshot>(defaultSheet());
  const [sheetLiveState, setSheetLiveState] = useState<"connecting" | "live" | "offline">("offline");
  const [sheetCollaborators, setSheetCollaborators] = useState<Collaborator[]>([]);
  const [activeSheetCell, setActiveSheetCell] = useState("");
  const [sheetFilter, setSheetFilter] = useState("");
  const [sheetFieldType, setSheetFieldType] = useState<SheetFieldType>("text");
  const [sheetReconnect, setSheetReconnect] = useState(0);
  const [documentSaveState, setDocumentSaveState] = useState<"saved" | "saving" | "offline">("saved");
  const [documentLiveState, setDocumentLiveState] = useState<"connecting" | "live" | "offline">("offline");
  const [documentReconnect, setDocumentReconnect] = useState(0);
  const [collaborators, setCollaborators] = useState<Collaborator[]>([]);
  const [comment, setComment] = useState("");
  const [documentComment, setDocumentComment] = useState("");
  const [versionHistory, setVersionHistory] = useState<SharedArtifactVersion[]>([]);
  const [versionTarget, setVersionTarget] = useState<{ kind: "document" | "spreadsheet"; id: string; title: string } | null>(null);
  const [handoff, setHandoff] = useState("");
  const [discussion, setDiscussion] = useState("");
  const [mine, setMine] = useState(false);
  const [milestoneTitle, setMilestoneTitle] = useState("");
  const [milestoneDueDate, setMilestoneDueDate] = useState("");
  const [linkSource, setLinkSource] = useState("");
  const [linkTarget, setLinkTarget] = useState("");
  const [linkRelation, setLinkRelation] = useState<"related" | "delivers" | "depends_on" | "references">("related");
  const [linkNote, setLinkNote] = useState("");
  const [form] = Form.useForm();
  const [inviteForm] = Form.useForm();
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const generation = useRef(0);
  const assetInputRef = useRef<HTMLInputElement>(null);
  const editingDocumentRef = useRef<SharedDocument | null>(null);
  editingDocumentRef.current = editingDocument;
  const yDocRef = useRef<Y.Doc | null>(null);
  const yTextRef = useRef<Y.Text | null>(null);
  const documentWsRef = useRef<WebSocket | null>(null);
  const sheetDocRef = useRef<Y.Doc | null>(null);
  const sheetMapRef = useRef<Y.Map<unknown> | null>(null);
  const sheetWsRef = useRef<WebSocket | null>(null);
  const sheetCheckpointTimer = useRef<number | null>(null);
  const checkpointTimer = useRef<number | null>(null);
  const editingTimer = useRef<number | null>(null);
  const canWrite = !!space && space.my_role !== "viewer";
  async function newDocument(template?: typeof documentTemplates[number]) {
    if (!selected) return;
    const title = template ? `${template.title}${new Date().toLocaleDateString("zh-CN")}` : "未命名协作文档";
    const content = template?.content || "";
    setBusy(true);
    try {
      const created = await collab.document(selected, { title, content });
      const document: SharedDocument = { id: created.id, title, content, version: created.version, created_by: getOwnerId(), created_at: "", updated_at: "" };
      setEditingDocument(document); setDocumentComment(""); setDocumentSaveState("saved");
      await refresh(selected);
      message.success("协作文档已创建，后续修改将自动保存");
    } catch (e) { message.error(errorText(e)); }
    finally { setBusy(false); }
  }

  async function loadList(preferred?: string) {
    try {
      const rows = await collab.list();
      setSpaces(rows);
      setSelected(previous => preferred || (rows.some(r => r.id === previous) ? previous : rows[0]?.id || ""));
      setError("");
    } catch (e) { setError(errorText(e)); }
    finally { setLoading(false); }
  }
  async function refresh(id: string) {
    const request = ++generation.current;
    try {
      const next = await collab.get(id);
      if (id !== selectedRef.current || request !== generation.current) return;
      setSpace(next); setError(""); setSynced(new Date().toLocaleTimeString("zh-CN", { hour12: false }));
    } catch (e) {
      if (id !== selectedRef.current || request !== generation.current) return;
      setError(errorText(e));
      const status = (e as { response?: { status?: number } }).response?.status;
      if (status === 403 || status === 404) { setSpace(null); setEditing(null); void loadList(); }
    }
  }
  useEffect(() => { void loadList(); }, []);
  useEffect(() => {
    setSpace(null); setEditing(null); setEditingDocument(null); setEditingSheet(null); setWorkspaceTab("overview"); setInviteOpen(false); setInvite(""); setComment(""); setDocumentComment(""); setHandoff(""); setDiscussion("");
    if (!selected) return;
    void refresh(selected);
    const timer = window.setInterval(() => { if (!document.hidden) void refresh(selected); }, 5000);
    const focus = () => void refresh(selected);
    window.addEventListener("focus", focus);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", focus); generation.current++; };
  }, [selected]);

  async function action(fn: () => Promise<unknown>, success: string) {
    setBusy(true);
    try { await fn(); message.success(success); if (selected) await refresh(selected); return true; }
    catch (e) { message.error(errorText(e)); return false; }
    finally { setBusy(false); }
  }
  async function addProjectLink() {
    if (!space || !linkSource || !linkTarget || linkSource === linkTarget) { message.warning("请选择两个不同的项目对象"); return; }
    const items = projectItems(space);
    const source = items.find(item => `${item.type}:${item.id}` === linkSource);
    const target = items.find(item => `${item.type}:${item.id}` === linkTarget);
    if (!source || !target) return;
    const ok = await action(() => collab.link(selected, { source_type: source.type, source_id: source.id, target_type: target.type, target_id: target.id, relation: linkRelation, note: linkNote }), "项目关联已建立");
    if (ok) { setLinkTarget(""); setLinkNote(""); }
  }
  async function openVersionHistory(kind: "document" | "spreadsheet", id: string, title: string) {
    try {
      const rows = kind === "document" ? await collab.documentVersions(selected, id) : await collab.spreadsheetVersions(selected, id);
      setVersionHistory(rows); setVersionTarget({ kind, id, title });
    } catch (e) { message.error(errorText(e)); }
  }
  async function restoreVersion(version: number) {
    if (!versionTarget || !selected) return;
    const { kind, id } = versionTarget;
    const ok = await action(
      () => kind === "document" ? collab.restoreDocumentVersion(selected, id, version) : collab.restoreSpreadsheetVersion(selected, id, version),
      `已恢复到版本 ${version}，请重新打开内容继续协作`
    );
    if (ok) { setVersionTarget(null); setEditingDocument(null); setEditingSheet(null); }
  }
  async function openSpace() {
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
    setBusy(true);
    try {
      const result = dialog === "create" ? await collab.create(values) : await collab.join(values.code.trim(), values.display_name);
      setDialog(null); await loadList(result.id); message.success(dialog === "create" ? "空间已创建，邀请组员一起开始吧" : "已加入工作空间");
    } catch (e) {
      const detail = errorText(e);
      // 同一账号误用自己生成的邀请码时，不把用户留在一个看似“没有空间”的状态。
      if (dialog === "join" && detail.includes("当前账号已经是空间负责人")) {
        setDialog(null);
        await loadList();
        message.info("当前账号已是负责人，已刷新并恢复你的工作空间");
      } else {
        message.error(detail);
      }
    }
    finally { setBusy(false); }
  }
  function showDialog(mode: "create" | "join") {
    form.resetFields(); form.setFieldsValue({ display_name: user?.name || "", description: "" }); setDialog(mode);
  }
  function showInvite() {
    inviteForm.resetFields(); inviteForm.setFieldsValue({ role: "editor" }); setInvite(""); setInviteOpen(true);
  }
  async function addMember() {
    const values = await inviteForm.validateFields().catch(() => null);
    if (!values) return;
    const ok = await action(() => collab.inviteMember(selected, values), "受邀成员已显示在成员列表中");
    if (ok) inviteForm.resetFields(["phone", "display_name"]);
  }
  async function generateInviteCode() {
    await action(async () => { const result = await collab.invite(selected); setInvite(result.code); }, "邀请码已生成");
  }
  async function deleteSpace() {
    if (!selected) return;
    setBusy(true);
    try {
      await collab.removeSpace(selected);
      generation.current++; setSpace(null); setEditing(null); setSelected("");
      await loadList(); message.success("工作空间已删除");
    } catch (e) { message.error(errorText(e)); }
    finally { setBusy(false); }
  }
  async function saveTask() {
    if (!editing || !editing.title.trim()) { message.warning("请输入任务标题"); return; }
    const ok = await action(() => editing.id ? collab.update(selected, editing) : collab.task(selected, editing), "任务已保存");
    if (ok) setEditing(null);
  }
  function sendDocumentJson(payload: Record<string, unknown>) {
    const socket = documentWsRef.current;
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(payload));
  }
  function scheduleCheckpoint() {
    if (checkpointTimer.current) window.clearTimeout(checkpointTimer.current);
    setDocumentSaveState("saving");
    checkpointTimer.current = window.setTimeout(() => {
      const content = yTextRef.current?.toString();
      const current = editingDocumentRef.current;
      const ydoc = yDocRef.current;
      const socket = documentWsRef.current;
      if (ydoc && socket?.readyState === WebSocket.OPEN) {
        const state = Y.encodeStateAsUpdate(ydoc);
        socket.send(JSON.stringify({ type: "state" }));
        socket.send(state.buffer.slice(state.byteOffset, state.byteOffset + state.byteLength) as ArrayBuffer);
      }
      if (content !== undefined && current) sendDocumentJson({ type: "checkpoint", title: current.title, content });
    }, 1000);
  }
  function markEditing() {
    sendDocumentJson({ type: "editing" });
    if (editingTimer.current) window.clearTimeout(editingTimer.current);
    editingTimer.current = window.setTimeout(() => sendDocumentJson({ type: "idle" }), 1200);
  }
  function exportDocument(format: "word" | "markdown") {
    const currentDocument = editingDocumentRef.current;
    if (!currentDocument) return;
    const title = currentDocument.title.trim() || "协作文档";
    const content = yTextRef.current?.toString() ?? currentDocument.content;
    const filename = title.replace(/[\\/:*?"<>|]/g, "_").slice(0, 100) || "协作文档";
    const escapeHtml = (value: string) => value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/\"/g, "&quot;");
    const richContent = safeRichHtml(content);
    const payload = format === "markdown"
      ? `# ${title}\n\n${richHtmlToMarkdown(content)}\n`
      : `<!doctype html><html><head><meta charset="utf-8"><title>${escapeHtml(title)}</title><style>body{font-family:'Microsoft YaHei',Arial,sans-serif;line-height:1.7;color:#172d54;margin:42px}h1{font-size:24px;border-bottom:1px solid #dce7f7;padding-bottom:12px}img{max-width:100%;height:auto}table{border-collapse:collapse;width:100%;margin:12px 0}th,td{border:1px solid #bdd0ed;padding:7px;text-align:left}th{background:#edf4ff}a{color:#2459f5}</style></head><body><h1>${escapeHtml(title)}</h1><article>${richContent}</article></body></html>`;
    const blob = new Blob([payload], { type: format === "markdown" ? "text/markdown;charset=utf-8" : "application/msword;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = window.document.createElement("a"); anchor.href = url; anchor.download = `${filename}.${format === "markdown" ? "md" : "doc"}`; anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    message.success(format === "markdown" ? "Markdown 已导出" : "Word 文档已导出");
  }
  async function newSpreadsheet() {
    if (!selected) return;
    const data = JSON.stringify(defaultSheet());
    setBusy(true);
    try {
      const sheet = await collab.spreadsheet(selected, { title: `项目协作表 - ${new Date().toLocaleDateString("zh-CN")}`, data });
      setEditingSheet(sheet); setSheetData(defaultSheet()); await refresh(selected);
      message.success("协作 Excel 已创建，可邀请成员同时编辑单元格");
    } catch (e) { message.error(errorText(e)); }
    finally { setBusy(false); }
  }
  function sheetSnapshot(map = sheetMapRef.current): SheetSnapshot {
    if (!map) return defaultSheet();
    const rows = Number(map.get("_rows")) || 12;
    const columns = Number(map.get("_columns")) || 6;
    const cells: Record<string, string> = {};
    map.forEach((value, key) => { if (!key.startsWith("_") && typeof value === "string") cells[key] = value; });
    let fieldTypes: Record<string, SheetFieldType> = {}; try { fieldTypes = JSON.parse(String(map.get("_fieldTypes") || "{}")) as Record<string, SheetFieldType>; } catch { /* use defaults */ }
    return { rows, columns, cells, fieldTypes, frozenRows: Math.max(0, Math.min(3, Number(map.get("_frozenRows")) || 1)) };
  }
  function scheduleSheetCheckpoint() {
    if (sheetCheckpointTimer.current) window.clearTimeout(sheetCheckpointTimer.current);
    sheetCheckpointTimer.current = window.setTimeout(() => {
      const sheet = editingSheet;
      const socket = sheetWsRef.current;
      const ydoc = sheetDocRef.current;
      if (sheet && socket?.readyState === WebSocket.OPEN) {
        if (ydoc) {
          const state = Y.encodeStateAsUpdate(ydoc);
          socket.send(JSON.stringify({ type: "state" }));
          socket.send(state.buffer.slice(state.byteOffset, state.byteOffset + state.byteLength) as ArrayBuffer);
        }
        socket.send(JSON.stringify({ type: "checkpoint", title: sheet.title, data: JSON.stringify(sheetSnapshot()) }));
      }
    }, 800);
  }
  function updateSheetCell(row: number, column: number, value: string) {
    const map = sheetMapRef.current;
    if (!map || !canWrite) return;
    map.doc?.transact(() => map.set(`${row}:${column}`, value), "local");
  }
  function activateSheetCell(row: number, column: number) {
    const cell = `${sheetColumns(sheetData.columns)[column]}${row + 1}`;
    setActiveSheetCell(cell); setSheetFieldType(sheetSnapshot().fieldTypes[sheetColumns(sheetData.columns)[column]] || "text");
    const socket = sheetWsRef.current;
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "editing", cell }));
  }
  function idleSheetCell() {
    const socket = sheetWsRef.current;
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "idle" }));
  }
  function addSheetRow() {
    const map = sheetMapRef.current; if (!map || !canWrite) return;
    map.doc?.transact(() => map.set("_rows", Math.min(100, (Number(map.get("_rows")) || 12) + 1)), "local");
  }
  function addSheetColumn() {
    const map = sheetMapRef.current; if (!map || !canWrite) return;
    map.doc?.transact(() => map.set("_columns", Math.min(26, (Number(map.get("_columns")) || 6) + 1)), "local");
  }
  function locateSheetMatch() {
    const query = sheetFilter.trim().toLocaleLowerCase(); if (!query) return;
    const snapshot = sheetSnapshot(); const found = Object.entries(snapshot.cells).find(([key, value]) => !key.startsWith("_") && value.toLocaleLowerCase().includes(query));
    if (!found) { message.info("当前表格没有匹配内容"); return; }
    const [row, column] = found[0].split(":").map(Number); activateSheetCell(row, column);
    window.setTimeout(() => window.document.querySelector<HTMLInputElement>(`input[aria-label="${sheetColumns(snapshot.columns)[column]}${row + 1}"]`)?.focus(), 0);
  }
  function activeSheetColumn() { return activeSheetCell.replace(/[0-9]/g, "") || "A"; }
  function setActiveColumnType(value: SheetFieldType) {
    const map = sheetMapRef.current; if (!map || !canWrite) return;
    const snapshot = sheetSnapshot(map); const types = { ...snapshot.fieldTypes, [activeSheetColumn()]: value };
    map.doc?.transact(() => map.set("_fieldTypes", JSON.stringify(types)), "local"); setSheetFieldType(value);
  }
  function sortSheetByActiveColumn(direction: "asc" | "desc") {
    const map = sheetMapRef.current; if (!map || !canWrite) return;
    const snapshot = sheetSnapshot(map); const column = sheetColumns(snapshot.columns).indexOf(activeSheetColumn());
    if (column < 0) return;
    const rows = Array.from({ length: Math.max(0, snapshot.rows - 1) }, (_, index) => index + 1);
    rows.sort((left, right) => {
      const a = snapshot.cells[`${left}:${column}`] || ""; const b = snapshot.cells[`${right}:${column}`] || "";
      const numeric = Number(a.replace(/[,￥$]/g, "")) - Number(b.replace(/[,￥$]/g, ""));
      const order = Number.isFinite(numeric) && a !== "" && b !== "" ? numeric : a.localeCompare(b, "zh-CN", { numeric: true });
      return direction === "asc" ? order : -order;
    });
    map.doc?.transact(() => { rows.forEach((sourceRow, targetIndex) => Array.from({ length: snapshot.columns }, (_, col) => map.set(`${targetIndex + 1}:${col}`, snapshot.cells[`${sourceRow}:${col}`] || ""))); }, "local");
  }
  function columnStats() {
    const snapshot = sheetSnapshot(); const column = sheetColumns(snapshot.columns).indexOf(activeSheetColumn());
    const values = Array.from({ length: Math.max(0, snapshot.rows - 1) }, (_, row) => Number((snapshot.cells[`${row + 1}:${column}`] || "").replace(/[,￥$]/g, ""))).filter(value => Number.isFinite(value));
    const sum = values.reduce((total, value) => total + value, 0); return { count: values.length, sum, average: values.length ? sum / values.length : 0 };
  }
  function exportSpreadsheet() {
    const sheet = editingSheet; if (!sheet) return;
    const current = sheetSnapshot();
    const matrix = Array.from({ length: current.rows }, (_, row) => Array.from({ length: current.columns }, (_, column) => current.cells[`${row}:${column}`] || ""));
    const output = XLSX.utils.aoa_to_sheet(matrix); Object.entries(current.cells).forEach(([key, value]) => { if (value.startsWith("=")) { const [row, column] = key.split(":").map(Number); const address = XLSX.utils.encode_cell({ r: row, c: column }); output[address] = { f: value.slice(1) }; } });
    output["!autofilter"] = { ref: XLSX.utils.encode_range({ s: { r: 0, c: 0 }, e: { r: current.rows - 1, c: current.columns - 1 } }) };
    const workbook = XLSX.utils.book_new(); XLSX.utils.book_append_sheet(workbook, output, "协作表");
    XLSX.writeFile(workbook, `${sheet.title.replace(/[\\/:*?"<>|]/g, "_").slice(0, 80) || "协作表格"}.xlsx`);
    message.success("Excel 文件已导出");
  }
  useEffect(() => {
    const document = editingDocument;
    if (!document?.id || !selected) { setDocumentLiveState("offline"); setCollaborators([]); return; }
    let disposed = false;
    const ydoc = new Y.Doc(); const ytext = ydoc.getText("content");
    yDocRef.current = ydoc; yTextRef.current = ytext;
    setDocumentLiveState("connecting"); setCollaborators([]);
    const updateEditor = () => {
      if (disposed) return;
      const content = ytext.toString();
      setEditingDocument(current => current?.id === document.id && current.content !== content ? { ...current, content } : current);
    };
    const onUpdate = (update: Uint8Array, origin: unknown) => {
      updateEditor();
      if (origin === "remote" || origin === "bootstrap") return;
      const socket = documentWsRef.current;
      if (socket?.readyState === WebSocket.OPEN) socket.send(update.buffer.slice(update.byteOffset, update.byteOffset + update.byteLength) as ArrayBuffer);
      scheduleCheckpoint();
    };
    ytext.observe(updateEditor); ydoc.on("update", onUpdate);
    void (async () => {
      try {
        const auth = await ensureOwnerAuth();
        if (disposed) return;
        const socket = new WebSocket(collaborationSocketUrl(selected, document.id, auth.ownerId, auth.ticket, user?.name || "协作成员"));
        socket.binaryType = "arraybuffer"; documentWsRef.current = socket;
        socket.onopen = () => { if (!disposed) setDocumentLiveState("live"); };
        socket.onmessage = (event) => {
          if (typeof event.data !== "string") { Y.applyUpdate(ydoc, new Uint8Array(event.data as ArrayBuffer), "remote"); return; }
          const payload = JSON.parse(event.data) as Record<string, unknown>;
          if (payload.type === "welcome") {
            setCollaborators(Array.isArray(payload.peers) ? payload.peers as Collaborator[] : []);
            if (payload.bootstrap) {
              if (typeof payload.content === "string") ydoc.transact(() => ytext.insert(0, payload.content as string), "bootstrap");
              const state = Y.encodeStateAsUpdate(ydoc);
              sendDocumentJson({ type: "state" }); socket.send(state.buffer.slice(state.byteOffset, state.byteOffset + state.byteLength) as ArrayBuffer);
            }
            if (typeof payload.title === "string") setEditingDocument(current => current?.id === document.id ? { ...current, title: payload.title as string } : current);
          } else if (payload.type === "sync-request") {
            const state = Y.encodeStateAsUpdate(ydoc);
            socket.send(JSON.stringify({ type: "state" })); socket.send(state.buffer.slice(state.byteOffset, state.byteOffset + state.byteLength) as ArrayBuffer);
          } else if (payload.type === "presence") {
            const peerId = String(payload.peer_id || ""); const name = String(payload.name || "协作成员");
            setCollaborators(current => {
              if (payload.action === "leave") return current.filter(peer => peer.id !== peerId);
              const exists = current.some(peer => peer.id === peerId);
              const next = exists ? current.map(peer => peer.id === peerId ? { ...peer, name, editing: payload.action === "editing" } : peer) : [...current, { id: peerId, name, editing: payload.action === "editing" }];
              return payload.action === "idle" ? next.map(peer => peer.id === peerId ? { ...peer, editing: false } : peer) : next;
            });
          } else if (payload.type === "checkpointed") {
            setDocumentSaveState("saved");
            if (typeof payload.version === "number") setEditingDocument(current => current?.id === document.id ? { ...current, version: payload.version as number } : current);
          }
        };
        socket.onclose = () => {
          if (!disposed) {
            setDocumentLiveState("offline"); setDocumentSaveState("offline");
            window.setTimeout(() => { if (!disposed) setDocumentReconnect(value => value + 1); }, 1500);
          }
        };
        socket.onerror = () => { if (!disposed) setDocumentLiveState("offline"); };
      } catch { if (!disposed) setDocumentLiveState("offline"); }
    })();
    return () => {
      disposed = true;
      if (checkpointTimer.current) {
        window.clearTimeout(checkpointTimer.current);
        const current = editingDocumentRef.current;
        const socket = documentWsRef.current;
        const content = ytext.toString();
        if (current && socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "checkpoint", title: current.title, content }));
      }
      if (editingTimer.current) window.clearTimeout(editingTimer.current);
      documentWsRef.current?.close(); documentWsRef.current = null;
      ytext.unobserve(updateEditor); ydoc.off("update", onUpdate); ydoc.destroy();
    };
  }, [editingDocument?.id, selected, documentReconnect]);
  useEffect(() => {
    const sheet = editingSheet;
    if (!sheet?.id || !selected) { setSheetLiveState("offline"); setSheetCollaborators([]); return; }
    let disposed = false;
    const ydoc = new Y.Doc(); const cells = ydoc.getMap<unknown>("cells");
    sheetDocRef.current = ydoc; sheetMapRef.current = cells; setSheetLiveState("connecting"); setSheetCollaborators([]);
    const syncView = () => { if (!disposed) setSheetData(sheetSnapshot(cells)); };
    const onUpdate = (update: Uint8Array, origin: unknown) => {
      syncView();
      if (origin === "remote" || origin === "bootstrap") return;
      const socket = sheetWsRef.current;
      if (socket?.readyState === WebSocket.OPEN) socket.send(update.buffer.slice(update.byteOffset, update.byteOffset + update.byteLength) as ArrayBuffer);
      scheduleSheetCheckpoint();
    };
    cells.observe(syncView); ydoc.on("update", onUpdate);
    void (async () => {
      try {
        const auth = await ensureOwnerAuth(); if (disposed) return;
        const socket = new WebSocket(spreadsheetSocketUrl(selected, sheet.id, auth.ownerId, auth.ticket, user?.name || "协作成员"));
        socket.binaryType = "arraybuffer"; sheetWsRef.current = socket;
        socket.onopen = () => { if (!disposed) setSheetLiveState("live"); };
        socket.onmessage = event => {
          if (typeof event.data !== "string") { Y.applyUpdate(ydoc, new Uint8Array(event.data as ArrayBuffer), "remote"); return; }
          const payload = JSON.parse(event.data) as Record<string, unknown>;
          if (payload.type === "welcome") {
            setSheetCollaborators(Array.isArray(payload.peers) ? payload.peers as Collaborator[] : []);
            if (payload.bootstrap) {
              const initial = parseSheet(typeof payload.data === "string" ? payload.data : sheet.data);
              ydoc.transact(() => { cells.set("_rows", initial.rows); cells.set("_columns", initial.columns); cells.set("_fieldTypes", JSON.stringify(initial.fieldTypes)); cells.set("_frozenRows", initial.frozenRows); Object.entries(initial.cells).forEach(([key, value]) => cells.set(key, value)); }, "bootstrap");
              const state = Y.encodeStateAsUpdate(ydoc); socket.send(JSON.stringify({ type: "state" })); socket.send(state.buffer.slice(state.byteOffset, state.byteOffset + state.byteLength) as ArrayBuffer);
            }
            if (typeof payload.title === "string") setEditingSheet(current => current?.id === sheet.id ? { ...current, title: payload.title as string } : current);
          } else if (payload.type === "sync-request") {
            const state = Y.encodeStateAsUpdate(ydoc);
            socket.send(JSON.stringify({ type: "state" }));
            socket.send(state.buffer.slice(state.byteOffset, state.byteOffset + state.byteLength) as ArrayBuffer);
          } else if (payload.type === "presence") {
            const id = String(payload.peer_id || ""), name = String(payload.name || "协作成员"), cell = String(payload.cell || "");
            setSheetCollaborators(current => {
              if (payload.action === "leave") return current.filter(person => person.id !== id);
              const exists = current.some(person => person.id === id);
              const next = exists ? current.map(person => person.id === id ? { ...person, name, cell: payload.action === "idle" ? "" : cell } : person) : [...current, { id, name, cell: payload.action === "idle" ? "" : cell }];
              return next;
            });
          } else if (payload.type === "checkpointed" && typeof payload.version === "number") setEditingSheet(current => current?.id === sheet.id ? { ...current, version: payload.version as number } : current);
        };
        socket.onclose = () => { if (!disposed) { setSheetLiveState("offline"); window.setTimeout(() => { if (!disposed) setSheetReconnect(value => value + 1); }, 1500); } };
        socket.onerror = () => { if (!disposed) setSheetLiveState("offline"); };
      } catch { if (!disposed) setSheetLiveState("offline"); }
    })();
    return () => { disposed = true; if (sheetCheckpointTimer.current) window.clearTimeout(sheetCheckpointTimer.current); sheetWsRef.current?.close(); sheetWsRef.current = null; cells.unobserve(syncView); ydoc.off("update", onUpdate); ydoc.destroy(); };
  }, [editingSheet?.id, selected, sheetReconnect]);
  async function uploadAsset(file: File) {
    if (!selected) return;
    if (file.size > 50 * 1024 * 1024) { message.warning("单个共享资料不能超过 50MB"); return; }
    await action(() => collab.uploadAsset(selected, file), `已上传共享资料：${file.name}`);
  }
  async function downloadAsset(asset: { id: string; filename: string }) {
    try {
      const blob = await collab.downloadAsset(selected, asset.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a"); anchor.href = url; anchor.download = asset.filename; anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { message.error(errorText(e)); }
  }
  async function addMilestone() {
    if (!milestoneTitle.trim()) { message.warning("请输入里程碑名称"); return; }
    const ok = await action(() => collab.milestone(selected, { title: milestoneTitle, due_date: milestoneDueDate }), "里程碑已添加");
    if (ok) { setMilestoneTitle(""); setMilestoneDueDate(""); }
  }
  async function advanceTask(kind: "start" | "submit" | "approve" | "return") {
    if (!editing?.id) return;
    const request = kind === "start" ? () => collab.start(selected, editing.id)
      : kind === "submit" ? () => collab.submit(selected, editing.id, handoff)
      : () => collab.review(selected, editing.id, kind === "approve", handoff);
    const success = kind === "start" ? "任务已开始，进展会同步给负责人" : kind === "submit" ? "已提交验收，等待负责人处理" : kind === "approve" ? "验收已通过，任务已完成" : "任务已退回给负责人修改";
    const ok = await action(request, success);
    if (ok) { setEditing(null); setHandoff(""); }
  }
  const visibleTasks = (space?.tasks || []).filter(t => !mine || t.assignee_id === getOwnerId());
  // 兼容后端滚动重启期间返回的旧空间详情，避免新模块字段暂缺导致整页白屏。
  const spreadsheets = space?.spreadsheets || [];
  const completed = space?.tasks.filter(t => t.status === "done").length || 0;
  const reviewCount = space?.tasks.filter(t => t.status === "review").length || 0;
  const today = new Date().toISOString().slice(0, 10);
  const overdueCount = space?.tasks.filter(t => t.status !== "done" && !!t.due_date && t.due_date < today).length || 0;
  const isSpaceOwner = space?.owner_id === getOwnerId();
  const canStart = !!editing?.id && editing.status === "todo" && !!editing.assignee_id && (editing.assignee_id === getOwnerId() || isSpaceOwner);
  const canSubmit = !!editing?.id && editing.status === "doing" && editing.assignee_id === getOwnerId();
  const canReview = !!editing?.id && editing.status === "review" && isSpaceOwner;

  return <><div className="co-page">
    <header className="co-heading"><div><span className="co-eyebrow">团队工作空间</span><h1>多人协同办公</h1><p>把同一件事放在同一个空间，共同推进、讨论和交付。</p></div>
      <div className="co-actions"><Button icon={<UserAddOutlined />} onClick={() => showDialog("join")}>加入空间</Button><Button type="primary" icon={<PlusOutlined />} onClick={() => showDialog("create")}>创建空间</Button></div>
    </header>
    {error && <Alert type="error" showIcon title={error} action={<Button onClick={() => selected ? void refresh(selected) : void loadList()}>重试</Button>} />}
    {loading ? <div className="co-empty"><Spin /></div> : <div className="co-layout">
      <nav className="co-spaces" aria-label="工作空间"><h3>我的空间 <span>{spaces.length}</span></h3>
        {spaces.map(s => <button key={s.id} className={selected === s.id ? "active" : ""} onClick={() => setSelected(s.id)}><TeamOutlined /><span>{s.name}</span></button>)}
        {!spaces.length && <p>创建空间，或向组员索取邀请码。</p>}
      </nav>
      {!selected ? <section className="co-empty"><TeamOutlined className="co-empty-icon" /><h2>让团队在这里一起工作</h2><p>创建空间，分享邀请码，在同一份资料和文档中共同产出。</p><Button type="primary" onClick={() => showDialog("create")}>创建第一个空间</Button></section> : !space ? <section className="co-empty"><Spin /></section> : <main className="co-main">
        <section className="co-space-header"><div><h2>{space.name} <Tag>{roles[space.my_role]}</Tag></h2><p>{space.description || "邀请组员后，一起编辑文档、沉淀资料并跟进项目里程碑。"}</p></div>
          <div className="co-actions">{space.my_role === "owner" && <><Button icon={<UserAddOutlined />} loading={busy} onClick={showInvite}>邀请成员</Button><Popconfirm title={`确定删除“${space.name}”？`} description="将永久删除协作文档、共享资料、里程碑、讨论和成员关系。" okText="确认删除" cancelText="取消" okButtonProps={{ danger: true }} onConfirm={() => void deleteSpace()}><Button danger icon={<DeleteOutlined />} disabled={busy}>删除空间</Button></Popconfirm></>}<Button aria-label="刷新空间" icon={<ReloadOutlined />} onClick={() => void refresh(selected)} /></div>
        </section>
        <nav className="co-project-nav" aria-label="项目工作台导航">
          <button className={workspaceTab === "overview" ? "active" : ""} onClick={() => setWorkspaceTab("overview")}><AppstoreOutlined />项目概览</button>
          <button className={workspaceTab === "documents" ? "active" : ""} onClick={() => setWorkspaceTab("documents")}><FileTextOutlined />协作文档 <span>{space.documents.length}</span></button>
          <button className={workspaceTab === "sheets" ? "active" : ""} onClick={() => setWorkspaceTab("sheets")}><AppstoreOutlined />协作表格 <span>{spreadsheets.length}</span></button>
          <button className={workspaceTab === "assets" ? "active" : ""} onClick={() => setWorkspaceTab("assets")}><FolderOpenOutlined />项目资料 <span>{space.assets.length}</span></button>
          <button className={workspaceTab === "milestones" ? "active" : ""} onClick={() => setWorkspaceTab("milestones")}><CalendarOutlined />里程碑 <span>{space.milestones.length}</span></button>
          <button className={workspaceTab === "links" ? "active" : ""} onClick={() => setWorkspaceTab("links")}><FolderOpenOutlined />项目关联 <span>{space.links.length}</span></button>
          <button className={workspaceTab === "discussion" ? "active" : ""} onClick={() => setWorkspaceTab("discussion")}><MessageOutlined />项目讨论</button>
        </nav>
        {workspaceTab === "overview" && <section className="co-overview">
          <div className="co-overview-lead"><span className="co-eyebrow">PROJECT PULSE</span><h3>把项目进展、交付物和团队讨论放在同一个工作台。</h3><p>从这里快速进入协作产出、跟进风险，或查看团队的最新动态。</p><div className="co-overview-actions"><Button type="primary" icon={<FileTextOutlined />} onClick={() => { setWorkspaceTab("documents"); if (!space.documents.length) void newDocument(); }}>新建协作文档</Button><Button icon={<PlusOutlined />} onClick={() => { setWorkspaceTab("sheets"); if (!spreadsheets.length) void newSpreadsheet(); }}>新建协作表格</Button></div></div>
          <div className="co-pulse-grid"><article><strong>{completed}/{space.tasks.length}</strong><span>已完成事项</span></article><article><strong>{reviewCount}</strong><span>等待验收</span></article><article className={overdueCount ? "warning" : ""}><strong>{overdueCount}</strong><span>临近或逾期</span></article><article><strong>{space.members.length}</strong><span>项目成员</span></article></div>
          <div className="co-overview-grid"><section><div className="co-section-head"><div><span className="co-eyebrow">DELIVERABLES</span><h3>最近共同产出</h3></div><Button type="link" onClick={() => setWorkspaceTab("documents")}>查看全部文档</Button></div><div className="co-quick-list">{space.documents.slice(0, 3).map(document => <button key={document.id} onClick={() => { setEditingDocument({ ...document }); setDocumentComment(""); }}><FileTextOutlined /><span><strong>{document.title}</strong><small>文档 · {new Date(document.updated_at).toLocaleString("zh-CN")}</small></span><b>打开</b></button>)}{spreadsheets.slice(0, 2).map(sheet => <button key={sheet.id} onClick={() => { setEditingSheet({ ...sheet }); setSheetData(parseSheet(sheet.data)); }}><AppstoreOutlined /><span><strong>{sheet.title}</strong><small>协作表格 · {new Date(sheet.updated_at).toLocaleString("zh-CN")}</small></span><b>打开</b></button>)}{!space.documents.length && !spreadsheets.length && <p className="co-muted">还没有共同产出，先建立一份会议纪要或项目跟踪表。</p>}</div></section>
            <section><div className="co-section-head"><div><span className="co-eyebrow">ACTIVITY</span><h3>项目动态</h3></div><Button type="link" onClick={() => setWorkspaceTab("discussion")}>进入讨论</Button></div><div className="co-feed">{space.messages.filter(m => m.kind === "event" || m.kind === "comment").slice(0, 5).map(m => <article key={m.id}><strong>{m.author}</strong><p>{m.content}</p><time>{new Date(m.created_at).toLocaleString("zh-CN")}</time></article>)}{!space.messages.length && <p className="co-muted">暂无动态。邀请成员并创建第一个交付物后，活动会显示在这里。</p>}</div></section></div>
        </section>}
        {workspaceTab === "documents" && <section className="co-documents">
          <div className="co-documents-head"><div><span className="co-eyebrow">共同产出区</span><h3>协作文档</h3><p className="co-muted">在同一份项目方案、会议纪要或交付清单上共同编辑；停下输入后会自动同步，避免覆盖他人的最新修改。</p></div>{canWrite && <Button type="primary" icon={<FileTextOutlined />} onClick={() => void newDocument()}>空白文档</Button>}</div>
          {canWrite && <div className="co-template-grid" aria-label="业务协作模板">{documentTemplates.map(template => <button key={template.key} onClick={() => void newDocument(template)}><FileTextOutlined /><span><strong>{template.label}</strong><small>{template.note}</small></span><em>使用模板</em></button>)}</div>}
          <div className="co-document-list">{space.documents.map(document => <button key={document.id} onClick={() => { setEditingDocument({ ...document }); setDocumentComment(""); setDocumentSaveState("saved"); }}><FileTextOutlined /><span><strong>{document.title}</strong><small>版本 {document.version} · {new Date(document.updated_at).toLocaleString("zh-CN")}</small></span><span className="co-document-open">打开</span></button>)}{!space.documents.length && <div className="co-document-empty">还没有共同产出内容。先新建一份会议纪要、方案或交付清单。</div>}</div>
        </section>}
        {workspaceTab === "sheets" && <section className="co-spreadsheets">
          <div className="co-documents-head"><div><span className="co-eyebrow">数据协作区</span><h3>协作 Excel</h3><p className="co-muted">项目跟踪、预算、排期和数据台账使用独立表格；成员编辑不同单元格时会实时合并，不必手动保存。</p></div>{canWrite && <Button type="primary" icon={<PlusOutlined />} onClick={() => void newSpreadsheet()}>新建 Excel</Button>}</div>
          <div className="co-document-list">{spreadsheets.map(sheet => <button key={sheet.id} onClick={() => { setEditingSheet({ ...sheet }); setSheetData(parseSheet(sheet.data)); }}><FileTextOutlined /><span><strong>{sheet.title}</strong><small>Excel 协作表 · 版本 {sheet.version} · {new Date(sheet.updated_at).toLocaleString("zh-CN")}</small></span><span className="co-document-open">打开</span></button>)}{!spreadsheets.length && <div className="co-document-empty">还没有协作 Excel。可创建项目跟踪、预算或排期表，让成员同步填写。</div>}</div>
        </section>}
        {workspaceTab === "assets" && <section className="co-panel co-assets co-work-area"><div className="co-section-head"><div><span className="co-eyebrow">项目资料库</span><h3>共享资料</h3></div>{canWrite && <><input ref={assetInputRef} className="co-file-input" type="file" onChange={e => { const file = e.target.files?.[0]; if (file) void uploadAsset(file); e.target.value = ""; }} /><Button type="primary" icon={<PaperClipOutlined />} onClick={() => assetInputRef.current?.click()}>上传资料</Button></>}</div><p className="co-muted">集中保存报价单、设计稿、表格与交付文件；成员可在此下载项目的统一版本。</p><div className="co-assets-list">{space.assets.map(asset => <div key={asset.id}><PaperClipOutlined /><span><strong>{asset.filename}</strong><small>{fileSize(asset.size_bytes)} · 上传者 {asset.uploader}</small></span><Button type="link" onClick={() => void downloadAsset(asset)}>下载文件</Button></div>)}{!space.assets.length && <p className="co-muted">还没有共享资料。上传第一个交付文件，让团队始终访问同一版本。</p>}</div></section>}
        {workspaceTab === "milestones" && <section className="co-panel co-milestones co-work-area"><div className="co-section-head"><div><span className="co-eyebrow">项目节奏</span><h3>关键里程碑</h3></div><Button icon={<CalendarOutlined />} onClick={() => { window.location.href = "/calendar"; }}>会议与日程</Button></div><p className="co-muted">为阶段性交付设定明确节点。里程碑不是任务列表，而是团队共同承诺的关键成果。</p>{canWrite && <div className="co-milestone-create"><Input aria-label="里程碑名称" value={milestoneTitle} maxLength={160} placeholder="例如：完成客户演示版本" onChange={e => setMilestoneTitle(e.target.value)} /><Input aria-label="里程碑截止日期" type="date" value={milestoneDueDate} onChange={e => setMilestoneDueDate(e.target.value)} /><Button type="primary" onClick={() => void addMilestone()}>添加里程碑</Button></div>}<div className="co-milestone-list">{space.milestones.map(milestone => <div key={milestone.id}><span className={`co-milestone-dot ${milestone.status}`} /><strong>{milestone.title}</strong><small>{milestone.due_date || "未设日期"}</small>{canWrite ? <Select aria-label={`${milestone.title}状态`} size="small" value={milestone.status} options={[{ value: "todo", label: "未开始" }, { value: "doing", label: "进行中" }, { value: "done", label: "已完成" }]} onChange={value => void action(() => collab.updateMilestone(selected, milestone.id, value), "里程碑状态已更新")} /> : <Tag>{milestone.status === "todo" ? "未开始" : milestone.status === "doing" ? "进行中" : "已完成"}</Tag>}</div>)}{!space.milestones.length && <p className="co-muted">还没有里程碑。建议先建立最近一个可验收的项目节点。</p>}</div></section>}
        {workspaceTab === "links" && <section className="co-panel co-work-area"><div className="co-section-head"><div><span className="co-eyebrow">PROJECT GRAPH</span><h3>项目关联</h3></div></div><p className="co-muted">将里程碑、交付文档、协作 Excel、共享资料和统一待办连起来。点击关联对象可直接进入相应工作区。</p>{canWrite && <div className="co-link-builder"><Select aria-label="关联起点" value={linkSource || undefined} placeholder="选择起点" options={projectItems(space).map(item => ({ value: `${item.type}:${item.id}`, label: item.label }))} onChange={setLinkSource} /><Select aria-label="关联类型" value={linkRelation} options={[{ value: "related", label: "关联" }, { value: "delivers", label: "交付支撑" }, { value: "depends_on", label: "依赖" }, { value: "references", label: "引用" }]} onChange={setLinkRelation} /><Select aria-label="关联终点" value={linkTarget || undefined} placeholder="选择终点" options={projectItems(space).filter(item => `${item.type}:${item.id}` !== linkSource).map(item => ({ value: `${item.type}:${item.id}`, label: item.label }))} onChange={setLinkTarget} /><Input aria-label="关联说明" maxLength={300} value={linkNote} placeholder="可选：说明为什么关联" onChange={event => setLinkNote(event.target.value)} /><Button type="primary" onClick={() => void addProjectLink()}>建立关联</Button></div>}<div className="co-link-list">{space.links.map(link => { const items = projectItems(space); const source = items.find(item => item.type === link.source_type && item.id === link.source_id); const target = items.find(item => item.type === link.target_type && item.id === link.target_id); return <div key={link.id}><strong>{source?.label || "已删除对象"}</strong><Tag>{link.relation === "delivers" ? "交付支撑" : link.relation === "depends_on" ? "依赖" : link.relation === "references" ? "引用" : "关联"}</Tag><strong>{target?.label || "已删除对象"}</strong>{link.note && <small>{link.note}</small>}{canWrite && <Button danger type="link" onClick={() => void action(() => collab.unlink(selected, link.id), "项目关联已移除")}>移除</Button>}</div>; })}{!space.links.length && <p className="co-muted">还没有关联。建议先把一个里程碑与它的方案、交付表和关键待办连接起来。</p>}</div></section>}
        {workspaceTab === "discussion" && <div className="co-bottom co-discussion-layout"><section className="co-panel"><h3>项目讨论</h3><p className="co-muted">共同记录问题、决策和需要同步的消息。重要结论应沉淀到文档或里程碑中。</p>
          {canWrite && <div className="co-discuss"><Input.TextArea aria-label="空间讨论内容" value={discussion} maxLength={4000} onChange={e => setDiscussion(e.target.value)} autoSize={{ minRows: 2, maxRows: 5 }} placeholder="有什么需要和大家同步？" /><Button type="primary" disabled={!discussion.trim()} loading={busy} onClick={() => void action(() => collab.message(selected, discussion), "消息已发送").then(ok => { if (ok) setDiscussion(""); })}>发送消息</Button></div>}
          <div className="co-feed">{space.messages.filter(m => m.kind === "comment" && !m.task_id).map(m => <article key={m.id}><strong>{m.author}</strong><time>{new Date(m.created_at).toLocaleString("zh-CN")}</time><p>{m.content}</p></article>)}{!space.messages.some(m => m.kind === "comment" && !m.task_id) && <p className="co-muted">还没有讨论，先和组员打个招呼吧。</p>}</div>
        </section><section className="co-panel"><h3>空间成员</h3>{space.members.map(m => <div className="co-member" key={m.owner_id}><span>{m.name}</span>{space.my_role === "owner" && m.role !== "owner" ? <><Select aria-label={`${m.name}的权限`} value={m.role} size="small" disabled={busy} options={[{ value: "editor", label: "协作成员" }, { value: "viewer", label: "只读成员" }]} onChange={v => void action(() => collab.role(selected, m.owner_id, v), "权限已更新")} /><Popconfirm title="移除后，该成员将无法访问此空间。其任务保留并设为待分配，旧邀请码失效。" onConfirm={() => action(() => collab.remove(selected, m.owner_id), "成员已移除")}><Button danger size="small" disabled={busy}>移除</Button></Popconfirm></> : <Tag>{roles[m.role]}</Tag>}</div>)}
          <h3 className="co-activity-title">最近动态</h3><div className="co-feed">{space.messages.filter(m => m.kind === "event").slice(0, 20).map(m => <article key={m.id}><strong>{m.author}</strong><p>{m.content}</p><time>{new Date(m.created_at).toLocaleString("zh-CN")}</time></article>)}</div>
        </section></div>}
      </main>}
    </div>}
    <Modal title={dialog === "create" ? "创建工作空间" : "加入工作空间"} open={!!dialog} onCancel={() => setDialog(null)} onOk={() => void openSpace()} confirmLoading={busy} okText={dialog === "create" ? "创建" : "加入"} cancelText="取消">
      <Form form={form} layout="vertical"><Form.Item name="display_name" label="你的成员名称" rules={[{ required: true, whitespace: true, message: "请输入名称" }]}><Input maxLength={80} /></Form.Item>
        {dialog === "create" ? <><Form.Item name="name" label="空间名称" rules={[{ required: true, whitespace: true, message: "请输入空间名称" }]}><Input placeholder="例如：产品发布协作组" maxLength={100} /></Form.Item><Form.Item name="description" label="协作目标"><Input.TextArea maxLength={4000} placeholder="这个空间准备共同完成什么？" /></Form.Item></> : <Form.Item name="code" label="邀请码" rules={[{ required: true, whitespace: true, message: "请输入邀请码" }]}><Input placeholder="粘贴负责人分享的邀请码" maxLength={80} /></Form.Item>}
      </Form>
    </Modal>
    <Modal title="邀请组员加入" open={inviteOpen} onCancel={() => setInviteOpen(false)} footer={<Button onClick={() => setInviteOpen(false)}>完成</Button>}>
      <section className="co-invite-section"><h3>按账号直接邀请</h3><p className="co-muted">填写组员登录系统使用的手机号，添加后会立即出现在成员列表中。</p>
        <Form form={inviteForm} layout="vertical"><Form.Item name="phone" label="组员手机号" rules={[{ required: true, pattern: /^1\d{10}$/, message: "请输入 11 位手机号" }]}><Input inputMode="numeric" maxLength={11} placeholder="组员登录使用的手机号" /></Form.Item>
          <Form.Item name="display_name" label="成员名称（可选）"><Input maxLength={80} placeholder="不填写时显示手机号后四位" /></Form.Item>
          <Form.Item name="role" label="协作权限"><Select options={[{ value: "editor", label: "协作成员：可编辑任务和留言" }, { value: "viewer", label: "只读成员：仅查看" }]} /></Form.Item>
          <Button type="primary" loading={busy} onClick={() => void addMember()}>添加成员</Button>
        </Form>
      </section>
      <section className="co-invite-section"><h3>通过邀请码加入</h3><p className="co-muted">适合暂时不知道对方登录手机号的情况。对方输入邀请码完成加入后，才会显示在成员列表中。</p>
        {!invite ? <Button loading={busy} onClick={() => void generateInviteCode()}>生成邀请码</Button> : <><Input aria-label="空间邀请码" readOnly value={invite} onFocus={e => e.target.select()} /><p className="co-muted">选中后复制分享。邀请码 7 天内有效；重新生成后旧码失效。</p></>}
      </section>
    </Modal>
    {editingDocument && <section className="co-workbench" aria-label="协作文档工作区"><header className="co-workbench-header"><div><Button type="text" aria-label="返回项目空间" onClick={() => { setEditingDocument(null); setDocumentComment(""); }}>←</Button><strong>协作文档</strong><span className={`co-live-state ${documentLiveState}`}>{documentLiveState === "live" ? "● 实时协同中" : documentLiveState === "connecting" ? "正在连接…" : "离线"}</span><span className={`co-save-state ${documentSaveState}`}>{documentSaveState === "saving" ? "正在自动保存…" : documentSaveState === "offline" ? "等待网络恢复" : "已自动保存"}</span></div><div><Button onClick={() => void openVersionHistory("document", editingDocument.id, editingDocument.title)}>版本记录</Button><Button onClick={() => exportDocument("markdown")}>导出 Markdown</Button><Button onClick={() => exportDocument("word")}>导出 Word</Button><Button type="primary" onClick={() => { setEditingDocument(null); setDocumentComment(""); }}>返回项目</Button></div></header><div className="co-workbench-body co-document-workbench"><aside className="co-workbench-rail"><span className="co-eyebrow">DOCUMENT</span><strong>{space?.name}</strong><p>在同一份内容上实时共创，修改会自动保存。</p><h4>文档导航</h4>{editingDocument.content.split("\n").filter(line => /^#{1,3}\s/.test(line)).slice(0, 8).map((line, index) => <button key={`${line}-${index}`} onClick={() => document.querySelector<HTMLTextAreaElement>(".co-document-canvas textarea")?.focus()}>{line.replace(/^#+\s*/, "")}</button>)}{!editingDocument.content.includes("#") && <small>使用 # 标题可自动形成文档导航。</small>}</aside><main className="co-document-canvas"><section className="co-live-members"><strong>在线协作者</strong><span className="co-member-pill self">你</span>{collaborators.map(person => <span className={`co-member-pill ${person.editing ? "editing" : ""}`} key={person.id}>{person.name}{person.editing ? " 正在编辑" : ""}</span>)}{documentLiveState === "live" && !collaborators.length && <small>暂时只有你在编辑</small>}</section><Input className="co-document-title" aria-label="文档标题" value={editingDocument.title} disabled={!canWrite} maxLength={160} onChange={e => { const title = e.target.value; setEditingDocument({ ...editingDocument, title }); sendDocumentJson({ type: "title", title }); scheduleCheckpoint(); }} /><Input.TextArea className="co-document-body" aria-label="共同编辑内容" value={editingDocument.content} disabled={!canWrite} maxLength={50000} autoSize={false} placeholder="从这里开始共同撰写。建议使用标题、清单和明确结论，让成员能快速补充和确认。" onChange={e => { if (yTextRef.current) applyTextChange(yTextRef.current, e.target.value); markEditing(); }} /><div className="co-document-meta"><span>版本 {editingDocument.version}</span><span>多人输入会自动合并，无需手动保存。</span></div></main><aside className="co-workbench-comments"><h3>文档评论</h3><p className="co-muted">在这里记录修改建议和待确认事项。</p>{canWrite && <div className="co-discuss"><Input.TextArea aria-label="文档评论" value={documentComment} maxLength={4000} onChange={e => setDocumentComment(e.target.value)} placeholder="写下建议，或 @成员同步" autoSize={{ minRows: 3, maxRows: 6 }} /><Button type="primary" disabled={!documentComment.trim()} loading={busy} onClick={() => void action(() => collab.message(selected, documentComment, "", editingDocument.id), "文档评论已发送").then(ok => { if (ok) setDocumentComment(""); })}>发表评论</Button></div>}<div className="co-feed">{space?.messages.filter(m => m.kind === "document_comment" && m.document_id === editingDocument.id).map(m => <article key={m.id}><strong>{m.author}</strong><time>{new Date(m.created_at).toLocaleString("zh-CN")}</time><p>{m.content}</p></article>)}{!space?.messages.some(m => m.kind === "document_comment" && m.document_id === editingDocument.id) && <p className="co-muted">还没有评论。</p>}</div></aside></div></section>}
    {editingSheet && <section className="co-workbench" aria-label="协作 Excel 工作区"><header className="co-workbench-header"><div><Button type="text" aria-label="返回项目空间" onClick={() => { setEditingSheet(null); setActiveSheetCell(""); }}>←</Button><strong>协作 Excel</strong><span className={`co-live-state ${sheetLiveState}`}>{sheetLiveState === "live" ? "● 实时协同中" : sheetLiveState === "connecting" ? "正在连接…" : "离线"}</span></div><div><Button onClick={exportSpreadsheet}>导出 .xlsx</Button><Button type="primary" onClick={() => { setEditingSheet(null); setActiveSheetCell(""); }}>返回项目</Button></div></header><div className="co-sheet-workbench"><section className="co-live-members"><strong>在线协作者</strong><span className="co-member-pill self">你</span>{sheetCollaborators.map(person => <span className="co-member-pill" key={person.id}>{person.name}{person.cell ? ` 正在编辑 ${person.cell}` : ""}</span>)}{sheetLiveState === "live" && !sheetCollaborators.length && <small>暂时只有你在编辑</small>}</section><div className="co-sheet-titlebar"><label>表格名称<Input value={editingSheet.title} maxLength={160} disabled={!canWrite} onChange={event => { const title = event.target.value; setEditingSheet({ ...editingSheet, title }); scheduleSheetCheckpoint(); }} /></label><div className="co-sheet-toolbar">{canWrite && <Button onClick={addSheetRow}>新增一行</Button>}<span>{activeSheetCell ? <><b>你正在编辑 {activeSheetCell}</b> · 修改会实时同步</> : "点击单元格开始协作"}</span></div></div><div className="co-sheet-grid"><table><thead><tr><th>#</th>{sheetColumns(sheetData.columns).map(column => <th key={column}>{column}</th>)}</tr></thead><tbody>{Array.from({ length: sheetData.rows }, (_, row) => <tr key={row}><th>{row + 1}</th>{Array.from({ length: sheetData.columns }, (_, column) => { const cell = `${sheetColumns(sheetData.columns)[column]}${row + 1}`; const editor = sheetCollaborators.find(person => person.cell === cell); return <td key={column} className={activeSheetCell === cell ? "co-sheet-cell-active" : editor ? "co-sheet-cell-remote" : ""} data-editor={editor ? `${editor.name} 正在编辑` : undefined}><Input value={sheetData.cells[`${row}:${column}`] || ""} disabled={!canWrite} aria-label={cell} onFocus={() => activateSheetCell(row, column)} onBlur={idleSheetCell} onChange={event => updateSheetCell(row, column, event.target.value)} /></td>; })}</tr>)}</tbody></table></div><p className="co-muted">版本 {editingSheet.version} · 单元格修改自动同步，可导出为标准 Excel `.xlsx` 文件。</p></div></section>}
    {editingDocument && <section className="co-rich-editor-overlay" aria-label="富文本协作文档"><RichDocumentEditor value={editingDocument.content} disabled={!canWrite} onChange={html => { if (yTextRef.current) applyTextChange(yTextRef.current, html); markEditing(); }} /></section>}
    {editingSheet && <section className="co-basic-excel-overlay"><BasicExcelEditor data={sheetData} canWrite={canWrite} activeCell={activeSheetCell} collaborators={sheetCollaborators} filter={sheetFilter} fieldType={sheetFieldType} onFilter={setSheetFilter} onFocus={activateSheetCell} onBlur={idleSheetCell} onChange={updateSheetCell} onAddRow={addSheetRow} onAddColumn={addSheetColumn} onSort={sortSheetByActiveColumn} onFieldType={setActiveColumnType} /></section>}
    {editingSheet && <section className="co-sheet-commandbar" aria-label="Excel 数据工具"><div><strong>数据工具</strong><span>当前列 {activeSheetColumn()}</span></div><Input aria-label="筛选定位" value={sheetFilter} placeholder="筛选定位关键词" onChange={event => setSheetFilter(event.target.value)} onPressEnter={locateSheetMatch} /><Button onClick={locateSheetMatch}>定位</Button><Select aria-label="字段类型" value={sheetFieldType} options={[{ value: "text", label: "文本" }, { value: "number", label: "数字" }, { value: "currency", label: "金额" }, { value: "date", label: "日期" }, { value: "status", label: "状态" }]} onChange={setActiveColumnType} /><Button onClick={() => sortSheetByActiveColumn("asc")}>升序</Button><Button onClick={() => sortSheetByActiveColumn("desc")}>降序</Button><Tag color="blue">首行已冻结</Tag><span className="co-sheet-stat">数值 {columnStats().count} · 合计 {columnStats().sum.toLocaleString()} · 均值 {columnStats().average.toFixed(2)}</span><small>输入 <code>=SUM(E2:E8)</code> 等公式后，导出的 Excel 会保留公式。</small></section>}
    <Modal title={`版本记录 · ${versionTarget?.title || ""}`} open={!!versionTarget} footer={null} onCancel={() => setVersionTarget(null)}>
      <p className="co-muted">每次自动保存都会保留一个可恢复的版本。恢复后会生成新版本，不会覆盖历史记录。</p>
      <div className="co-version-list">{versionHistory.map(item => <div key={item.version}><span><strong>版本 {item.version}</strong><small>{item.saved_by} · {new Date(item.created_at).toLocaleString("zh-CN")}</small></span>{canWrite && <Popconfirm title={`恢复到版本 ${item.version}？当前内容会作为新版本保留。`} onConfirm={() => void restoreVersion(item.version)}><Button size="small">恢复此版本</Button></Popconfirm>}</div>)}{!versionHistory.length && <p className="co-muted">暂无历史版本。</p>}</div>
    </Modal>
    <Drawer title={editing?.id ? "任务详情与讨论" : "新建协作任务"} open={!!editing} onClose={() => setEditing(null)} size="large" extra={canWrite && <Button type="primary" loading={busy} onClick={() => void saveTask()}>{editing?.id ? "保存修改" : "创建任务"}</Button>}>
      {editing && <div className="co-detail"><label>任务标题<Input aria-label="任务标题" value={editing.title} disabled={!canWrite} maxLength={200} onChange={e => setEditing({ ...editing, title: e.target.value })} /></label>
        <label>任务说明<Input.TextArea aria-label="任务说明" value={editing.description} disabled={!canWrite} maxLength={10000} autoSize={{ minRows: 4, maxRows: 10 }} onChange={e => setEditing({ ...editing, description: e.target.value })} /></label>
        <label>负责人<Select aria-label="任务负责人" value={editing.assignee_id} disabled={!canWrite} options={[{ value: "", label: "待分配" }, ...(space?.members || []).map(m => ({ value: m.owner_id, label: m.name }))]} onChange={v => setEditing({ ...editing, assignee_id: v })} /></label>
        <label>任务状态<Select aria-label="任务状态" disabled={!!editing.id || !canWrite} value={editing.status} options={editing.id ? [...columns] : [{ value: "todo", label: "待办" }]} onChange={v => setEditing({ ...editing, status: v })} /></label>
        <label>截止日期<Input aria-label="截止日期" type="date" disabled={!canWrite} value={editing.due_date} onChange={e => setEditing({ ...editing, due_date: e.target.value })} /></label>
        {editing.id && <section className="co-workflow"><h3>任务闭环</h3><p className="co-muted">待办 → 开始执行 → 提交验收 → 负责人通过或退回。</p>
          {canStart && <Button type="primary" loading={busy} onClick={() => void advanceTask("start")}>开始任务</Button>}
          {canSubmit && <><label>交付说明<Input.TextArea aria-label="交付说明" value={handoff} maxLength={4000} autoSize={{ minRows: 3, maxRows: 6 }} placeholder="说明完成内容、结果链接或需要负责人确认的事项" onChange={e => setHandoff(e.target.value)} /></label><Button type="primary" loading={busy} disabled={!handoff.trim()} onClick={() => void advanceTask("submit")}>提交验收</Button></>}
          {canReview && <><label>验收意见<Input.TextArea aria-label="验收意见" value={handoff} maxLength={4000} autoSize={{ minRows: 3, maxRows: 6 }} placeholder="填写验收结论，退回时请说明修改项" onChange={e => setHandoff(e.target.value)} /></label><div className="co-workflow-actions"><Button danger loading={busy} onClick={() => void advanceTask("return")}>退回修改</Button><Button type="primary" loading={busy} onClick={() => void advanceTask("approve")}>验收通过</Button></div></>}
          {editing.status === "todo" && !canStart && <p className="co-muted">请由负责人分配任务后，再由任务负责人开始执行。</p>}
          {editing.status === "review" && !canReview && <p className="co-muted">任务已提交验收，等待空间负责人处理。</p>}
          {editing.status === "done" && <p className="co-complete">任务已验收完成</p>}
        </section>}
        {editing.id && <><h3>任务讨论</h3>{canWrite && <><Input.TextArea aria-label="任务留言" value={comment} maxLength={4000} onChange={e => setComment(e.target.value)} placeholder="补充进展或讨论问题" /><Button loading={busy} disabled={!comment.trim()} onClick={() => void action(() => collab.message(selected, comment, editing.id), "留言已发送").then(ok => { if (ok) setComment(""); })}>发送留言</Button></>}<div className="co-feed">{space?.messages.filter(m => m.task_id === editing.id).map(m => <article key={m.id}><strong>{m.author}</strong><p>{m.content}</p><time>{new Date(m.created_at).toLocaleString("zh-CN")}</time></article>)}</div></>}
      </div>}
    </Drawer>
  </div></>;
}
