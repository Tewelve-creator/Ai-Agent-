export type EmailStatus = "unread" | "read" | "archived";

export type EmailFolder =
  | "inbox"
  | "starred"
  | "sent"
  | "drafts"
  | "trash"
  | "spam"
  | "archived";

export interface AttachmentMeta {
  name: string;
  size: string;
  path?: string | null;
  minio_path?: string | null;
}

export interface EmailListItem {
  id: number;
  subject: string;
  sender: string;
  recipients: string;
  snippet: string;
  status: EmailStatus | string;
  folder: EmailFolder | string;
  is_starred: boolean;
  category: string;
  is_external: boolean;
  has_attachment: boolean;
  source?: "demo" | "upload" | string;
  received_at: string;
}

export interface EmailDetail extends EmailListItem {
  body: string;
  attachment_meta: AttachmentMeta[];
  created_at: string;
  updated_at: string;
}

export interface EmailListData {
  items: EmailListItem[];
  total: number;
  page: number;
  page_size: number;
  folder_counts: Record<string, number>;
  category_counts: Record<string, number>;
  unread_total: number;
  storage: { used_gb: number; total_gb: number };
  account: { email: string; synced_at: string };
  source?: "demo" | "upload" | string;
}

export interface EmailListQuery {
  page?: number;
  page_size?: number;
  folder?: string;
  status?: string;
  keyword?: string;
  category?: string;
  source?: "demo" | "upload";
  account_email?: string;
}

export interface EmailCreatePayload {
  subject: string;
  sender?: string;
  recipients: string;
  body: string;
  status?: EmailStatus;
  folder?: EmailFolder;
  is_starred?: boolean;
  category?: string;
  is_external?: boolean;
  snippet?: string;
  source?: "demo" | "upload";
  mailbox?: string;
}

export interface EmailUpdatePayload {
  status?: EmailStatus;
  is_starred?: boolean;
  folder?: EmailFolder;
  category?: string;
}

export interface EmailImportData {
  imported: EmailDetail[];
  failed: Array<{ filename: string; error: string }>;
}

export interface ApiResponse<T> {
  code: number;
  message: string;
  data: T;
}
