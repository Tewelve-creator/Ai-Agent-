import { api } from "./api";
import type {
  ApiResponse,
  EmailCreatePayload,
  EmailDetail,
  EmailImportData,
  EmailListData,
  EmailListQuery,
  EmailUpdatePayload
} from "../types/email";
import type { TaskResult } from "../types/task";

/** 分页邮件列表（真实后端） */
export async function fetchEmails(params: EmailListQuery = {}) {
  const { data } = await api.get<ApiResponse<EmailListData>>("/email", { params });
  return data.data;
}

/** 邮件详情 */
export async function fetchEmailDetail(id: number) {
  const { data } = await api.get<ApiResponse<EmailDetail>>(`/email/${id}`);
  return data.data;
}

/** 新增邮件（导入测试数据） */
export async function createEmail(payload: EmailCreatePayload) {
  const { data } = await api.post<ApiResponse<EmailDetail>>("/email", payload);
  return data.data;
}

export async function importEmlFiles(files: File[], accountEmail?: string) {
  const form = new FormData();
  files.forEach((file) => form.append("files", file));
  const { data } = await api.post<ApiResponse<EmailImportData>>("/email/import-eml", form, {
    timeout: 60_000,
    params: accountEmail ? { account_email: accountEmail } : undefined
  });
  return data;
}

/** 更新：已读/未读、星标、移动文件夹、归档 */
export async function updateEmail(id: number, payload: EmailUpdatePayload) {
  const { data } = await api.patch<ApiResponse<EmailDetail>>(`/email/${id}`, payload);
  return data.data;
}

/** 删除邮件（默认软删除到 trash） */
export async function deleteEmail(id: number, hard = false) {
  const { data } = await api.delete<ApiResponse<{ id: number; hard: boolean }>>(`/email/${id}`, {
    params: { hard }
  });
  return data.data;
}

/** 附件下载地址（走 Vite 代理 -> FastAPI -> MinIO/本地回退） */
export function getAttachmentDownloadUrl(emailId: number, index: number) {
  return `/api/v1/email/${emailId}/attachments/${index}/download`;
}

const AI_TIMEOUT_MS = 90_000;

/** 二期 AI：摘要 / 分类 / 提取 / 回复（TaskResult） */
export async function summarizeEmail(id: number) {
  const { data } = await api.post<TaskResult>(`/email/${id}/summarize`, null, {
    timeout: AI_TIMEOUT_MS
  });
  return data;
}

export async function classifyEmail(id: number, persist = true) {
  const { data } = await api.post<TaskResult>(`/email/${id}/classify`, null, {
    params: { persist },
    timeout: AI_TIMEOUT_MS
  });
  return data;
}

export async function extractEmail(id: number) {
  const { data } = await api.post<TaskResult>(`/email/${id}/extract`, null, {
    timeout: AI_TIMEOUT_MS
  });
  return data;
}

export async function replyEmail(id: number) {
  const { data } = await api.post<TaskResult>(`/email/${id}/reply`, null, {
    timeout: AI_TIMEOUT_MS
  });
  return data;
}
