export type FlowType = "leave" | "reimburse" | "trip" | "purchase" | "contract" | "seal";
export type FlowStatus = "pending" | "approved" | "rejected" | "draft";
export type FlowScope = "todo" | "mine" | "done" | "cc";

export interface OAFlow {
  id: number;
  flow_no: string;
  title: string;
  flow_type: FlowType | string;
  applicant: string;
  department: string;
  content: string;
  status: FlowStatus | string;
  scope: FlowScope | string;
  current_node: string;
  nodes: Array<{ name: string; status: string }>;
  detail: Record<string, unknown>;
  attachments: Array<{ name: string; size: string }>;
  comment: string;
  submitted_at: string;
  created_at: string;
  updated_at: string;
}

export interface OAListData {
  items: OAFlow[];
  total: number;
  page: number;
  page_size: number;
  counts: Record<string, number>;
}

export interface OAListQuery {
  page?: number;
  page_size?: number;
  scope?: FlowScope | string;
  flow_type?: string;
  status?: string;
  keyword?: string;
  account_email?: string;
}

export interface ApiResponse<T> {
  code: number;
  message: string;
  data: T;
}
