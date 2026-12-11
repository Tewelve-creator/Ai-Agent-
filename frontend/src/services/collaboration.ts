import { api } from "./api";

export type TaskStatus = "todo" | "doing" | "review" | "done";
export type SharedTask = {
  id: string; title: string; description: string; assignee_id: string;
  status: TaskStatus; due_date: string; version: number;
};
export type SpaceSummary = { id: string; name: string; description: string; owner_id: string };
export type SharedDocument = {
  id: string; title: string; content: string; version: number; created_by: string;
  created_at: string; updated_at: string;
};
export type SharedSpreadsheet = {
  id: string; title: string; data: string; version: number; created_by: string;
  created_at: string; updated_at: string;
};
export type SharedArtifactVersion = { version: number; title: string; saved_by: string; created_at: string };
export type SharedAsset = { id: string; filename: string; content_type: string; size_bytes: number; uploader: string; created_at: string };
export type SharedMilestone = { id: string; title: string; due_date: string; status: "todo" | "doing" | "done"; created_by: string; created_at: string };
export type SharedLink = { id: string; source_type: "task" | "milestone" | "document" | "spreadsheet" | "asset"; source_id: string; target_type: "task" | "milestone" | "document" | "spreadsheet" | "asset"; target_id: string; relation: "related" | "delivers" | "depends_on" | "references"; note: string; created_by: string; created_at: string };
export type SharedSpace = SpaceSummary & {
  my_role: "owner" | "editor" | "viewer";
  members: { owner_id: string; name: string; role: "owner" | "editor" | "viewer" }[];
  tasks: SharedTask[];
  documents: SharedDocument[];
  spreadsheets: SharedSpreadsheet[];
  assets: SharedAsset[];
  milestones: SharedMilestone[];
  links: SharedLink[];
  messages: { id: string; author: string; content: string; kind: string; task_id: string; document_id: string; created_at: string }[];
};
export const collab = {
  list: () => api.get<SpaceSummary[]>("/collaboration").then(r => r.data),
  get: (id: string) => api.get<SharedSpace>(`/collaboration/${id}`).then(r => r.data),
  create: (body: { name: string; description: string; display_name: string }) =>
    api.post<{ id: string }>("/collaboration", body).then(r => r.data),
  join: (code: string, display_name: string) => api.post<{ id: string }>("/collaboration/join", { code, display_name }).then(r => r.data),
  invite: (id: string) => api.post<{ code: string; expires_at: string }>(`/collaboration/${id}/invite`).then(r => r.data),
  inviteMember: (id: string, body: { phone: string; display_name: string; role: "editor" | "viewer" }) =>
    api.post<{ owner_id: string; name: string; role: string; message: string }>(`/collaboration/${id}/members`, body).then(r => r.data),
  removeSpace: (id: string) => api.delete(`/collaboration/${id}`),
  task: (id: string, body: Omit<SharedTask, "id" | "version">) => api.post(`/collaboration/${id}/tasks`, body),
  update: (id: string, task: SharedTask) => api.patch(`/collaboration/${id}/tasks/${task.id}`, task),
  start: (id: string, taskId: string) => api.post(`/collaboration/${id}/tasks/${taskId}/start`),
  submit: (id: string, taskId: string, summary: string) => api.post(`/collaboration/${id}/tasks/${taskId}/submit`, { summary }),
  review: (id: string, taskId: string, approved: boolean, comment: string) => api.post(`/collaboration/${id}/tasks/${taskId}/review`, { approved, comment }),
  document: (id: string, body: { title: string; content: string }) => api.post<{ id: string; version: number }>(`/collaboration/${id}/documents`, body).then(r => r.data),
  updateDocument: (id: string, document: SharedDocument) => api.patch<{ ok: boolean; version: number }>(`/collaboration/${id}/documents/${document.id}`, document).then(r => r.data),
  documentVersions: (id: string, documentId: string) => api.get<SharedArtifactVersion[]>(`/collaboration/${id}/documents/${documentId}/versions`).then(r => r.data),
  restoreDocumentVersion: (id: string, documentId: string, version: number) => api.post<{ ok: boolean; version: number }>(`/collaboration/${id}/documents/${documentId}/versions/restore`, { version }).then(r => r.data),
  spreadsheet: (id: string, body: { title: string; data: string }) => api.post<SharedSpreadsheet>(`/collaboration/${id}/spreadsheets`, body).then(r => r.data),
  updateSpreadsheet: (id: string, sheet: SharedSpreadsheet) => api.patch<{ ok: boolean; version: number }>(`/collaboration/${id}/spreadsheets/${sheet.id}`, { title: sheet.title, data: sheet.data }).then(r => r.data),
  spreadsheetVersions: (id: string, sheetId: string) => api.get<SharedArtifactVersion[]>(`/collaboration/${id}/spreadsheets/${sheetId}/versions`).then(r => r.data),
  restoreSpreadsheetVersion: (id: string, sheetId: string, version: number) => api.post<{ ok: boolean; version: number }>(`/collaboration/${id}/spreadsheets/${sheetId}/versions/restore`, { version }).then(r => r.data),
  uploadAsset: (id: string, file: File) => { const form = new FormData(); form.append("file", file); return api.post<SharedAsset>(`/collaboration/${id}/assets/upload`, form, { headers: { "Content-Type": "multipart/form-data" } }).then(r => r.data); },
  downloadAsset: (id: string, assetId: string) => api.get<Blob>(`/collaboration/${id}/assets/${assetId}/download`, { responseType: "blob" }).then(r => r.data),
  milestone: (id: string, body: { title: string; due_date: string }) => api.post<SharedMilestone>(`/collaboration/${id}/milestones`, body).then(r => r.data),
  updateMilestone: (id: string, milestoneId: string, status: SharedMilestone["status"]) => api.patch(`/collaboration/${id}/milestones/${milestoneId}`, { status }),
  link: (id: string, body: Omit<SharedLink, "id" | "created_by" | "created_at">) => api.post<SharedLink>(`/collaboration/${id}/links`, body).then(r => r.data),
  unlink: (id: string, linkId: string) => api.delete(`/collaboration/${id}/links/${linkId}`),
  message: (id: string, content: string, task_id = "", document_id = "") => api.post(`/collaboration/${id}/messages`, { content, task_id, document_id }),
  role: (id: string, member: string, role: "editor" | "viewer") => api.patch(`/collaboration/${id}/members/${member}`, { role }),
  remove: (id: string, member: string) => api.delete(`/collaboration/${id}/members/${member}`)
};
