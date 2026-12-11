import { api } from "./api";
import type { ExecutionLogItem, WorkflowDefinition } from "../pages/Workflow/types";

const STORAGE_KEY = "aioffice.workflow.draft";
const PENDING_REVIEW_KEY = "aioffice.workflow.pending_review";

export interface SavedWorkflowPayload extends WorkflowDefinition {
  workflow_id?: string;
  updated_at?: string;
}

/** 人工审核暂停态：离开页面后可恢复 */
export interface PendingReviewSnapshot {
  workflow_id: string;
  task_id: string;
  draft: string;
  comment: string;
  require_reason: boolean;
  meta: {
    email_id?: number | string;
    email_subject?: string;
    node_id?: string;
    draft_email_id?: number | string;
  };
  logs: ExecutionLogItem[];
  /** 各节点运行态，用于恢复画布高亮 */
  node_statuses: Record<string, "idle" | "running" | "success" | "error">;
  updated_at: string;
}

export function loadLocalWorkflow(): SavedWorkflowPayload | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    return JSON.parse(raw) as SavedWorkflowPayload;
  } catch {
    return null;
  }
}

export function saveLocalWorkflow(payload: SavedWorkflowPayload) {
  const data: SavedWorkflowPayload = {
    ...payload,
    updated_at: new Date().toISOString()
  };
  localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
  return data;
}

export function loadPendingReview(): PendingReviewSnapshot | null {
  try {
    const raw = localStorage.getItem(PENDING_REVIEW_KEY);
    if (!raw) return null;
    const data = JSON.parse(raw) as PendingReviewSnapshot;
    if (!data?.task_id || !data?.workflow_id) return null;
    return data;
  } catch {
    return null;
  }
}

export function savePendingReview(
  payload: Omit<PendingReviewSnapshot, "updated_at"> & { updated_at?: string }
) {
  const data: PendingReviewSnapshot = {
    ...payload,
    updated_at: payload.updated_at ?? new Date().toISOString()
  };
  localStorage.setItem(PENDING_REVIEW_KEY, JSON.stringify(data));
  return data;
}

export function clearPendingReview() {
  localStorage.removeItem(PENDING_REVIEW_KEY);
}

export async function fetchPendingReview(taskId: string) {
  const res = await api.get(`/workflow/pending/${encodeURIComponent(taskId)}`);
  return res.data;
}

/** 跨工作流待人审列表（移动决策端） */
export async function fetchPendingReviewInbox(limit = 20) {
  const res = await api.get("/workflow/pending-reviews", { params: { limit } });
  return res.data as {
    code: number;
    message: string;
    data: {
      items: Array<{
        run_id: string;
        task_id: string;
        workflow_id: string;
        name: string;
        status: string;
        paused_node_id?: string | null;
        draft?: string;
        email_id?: number | string | null;
        email_subject?: string | null;
        draft_email_id?: number | string | null;
        require_reason?: boolean;
        started_at?: string | null;
        created_at?: string | null;
      }>;
      total: number;
      status: string;
    };
  };
}

/** 答辩：模拟 PC 人审并推送到移动端 */
export async function simulateMobilePush(body?: {
  target_owner_id?: string;
  email_subject?: string;
  draft?: string;
  task_id?: string;
}) {
  const res = await api.post("/workflow/demo/simulate-mobile-push", body || {});
  return res.data as {
    code: number;
    message: string;
    data: {
      task_id: string;
      target_owner_id?: string;
      push?: Record<string, unknown>;
      tips?: string[];
    };
  };
}

export type ReviewResultNotice = {
  id: string;
  task_id: string;
  workflow_id: string;
  decision: string;
  decision_label?: string;
  reviewer?: string;
  run_status?: string;
  title?: string;
  subject?: string;
  comment?: string;
  source?: string;
  at?: string;
  unread?: boolean;
};

/** PC 轮询：手机审完回传 */
export async function fetchReviewResults(unreadOnly = true) {
  const res = await api.get("/workflow/demo/review-results", {
    params: { unread_only: unreadOnly }
  });
  return res.data as {
    code: number;
    message: string;
    data: { items: ReviewResultNotice[]; total: number };
  };
}

export async function ackReviewResult(resultId: string) {
  const res = await api.post(`/workflow/demo/review-results/${encodeURIComponent(resultId)}/ack`);
  return res.data as { code: number; message: string };
}

export type ObservePipelineNode = {
  superstep: number;
  node_id: string;
  node_type: string;
  label: string;
  status: string;
  is_current?: boolean;
};

export type ObserveSnapshot = {
  run_id: string;
  task_id: string;
  workflow_id: string;
  name: string;
  status: string;
  review_decision?: string | null;
  paused_node_id?: string | null;
  current_superstep?: number | null;
  current_node?: ObservePipelineNode | null;
  pipeline: ObservePipelineNode[];
  log_count: number;
  logs: Array<Record<string, unknown>>;
  api_calls: Array<{
    time?: string;
    module: string;
    level?: string;
    message: string;
    node_id?: string;
    node_type?: string;
  }>;
  probe?: { kind?: string; source?: string; poll_hint_ms?: number };
  draft_email_id?: number | string | null;
  started_at?: string | null;
  finished_at?: string | null;
  created_at?: string | null;
};

export async function fetchObserveRuns(limit = 20, status?: string) {
  const res = await api.get("/workflow/observe/runs", {
    params: { limit, status: status || undefined }
  });
  return res.data as {
    code: number;
    message: string;
    data: {
      items: Array<{
        run_id: string;
        task_id: string;
        workflow_id: string;
        name: string;
        status: string;
        paused_node_id?: string | null;
        log_count: number;
        started_at?: string | null;
        finished_at?: string | null;
        created_at?: string | null;
      }>;
      total: number;
    };
  };
}

export async function fetchObserveSnapshot(taskId: string) {
  const res = await api.get(`/workflow/observe/${encodeURIComponent(taskId)}`);
  return res.data as { code: number; message: string; data: ObserveSnapshot };
}

export async function listWorkflowSummaries() {
  const res = await api.get("/workflow/");
  return res.data as {
    code: number;
    message: string;
    data: {
      workflow_id: string;
      name: string;
      status?: string;
      version?: number;
      node_count?: number;
      edge_count?: number;
      updated_at?: string | null;
    }[];
  };
}

export async function getWorkflow(workflowId: string) {
  const res = await api.get(`/workflow/${encodeURIComponent(workflowId)}`);
  return res.data as {
    code: number;
    message: string;
    data: {
      workflow_id: string;
      name: string;
      description?: string;
      nodes: WorkflowDefinition["nodes"];
      edges: WorkflowDefinition["edges"];
      status?: string;
      version?: number;
      updated_at?: string | null;
    };
  };
}

export async function saveWorkflow(definition: WorkflowDefinition & { workflow_id?: string | null }) {
  const res = await api.post("/workflow/", {
    name: definition.name,
    nodes: definition.nodes,
    edges: definition.edges,
    workflow_id: definition.workflow_id ?? undefined
  });
  return res.data;
}

export async function runWorkflow(
  workflowId: string,
  definition?: Pick<WorkflowDefinition, "name" | "nodes" | "edges"> & {
    email_id?: number | null;
    context?: Record<string, unknown>;
  }
) {
  const res = await api.post(`/workflow/${workflowId}/run`, {
    name: definition?.name,
    nodes: definition?.nodes,
    edges: definition?.edges,
    email_id: definition?.email_id ?? undefined,
    context: definition?.context
  }, { timeout: 180000 });
  return res.data;
}

export async function resumeWorkflowReview(
  workflowId: string,
  body: {
    task_id: string;
    decision: "approve" | "reject";
    draft?: string;
    comment?: string;
    reviewer?: string;
  }
) {
  const res = await api.post(`/workflow/${workflowId}/resume`, body);
  return res.data;
}

/** 邮件页用户确认后触发工作流（自动注入 email_id） */
export async function triggerWorkflowFromEmail(emailId: number, workflowId?: string | null) {
  const res = await api.post("/workflow/trigger-from-email", {
    email_id: emailId,
    workflow_id: workflowId || undefined
  }, { timeout: 180000 });
  return res.data as {
    code: number;
    message: string;
    data: {
      task_id?: string;
      status?: string;
      workflow_id?: string;
      workflow_name?: string;
      email_id?: number;
      email_subject?: string;
      output?: {
        logs?: ExecutionLogItem[];
        pending_review?: Record<string, unknown>;
        workflow_id?: string;
        [key: string]: unknown;
      };
      next_action?: {
        type?: string;
        review_in?: string;
        draft_email_id?: number | string;
        [key: string]: unknown;
      };
      [key: string]: unknown;
    };
  };
}

export interface WorkflowRunHistoryItem {
  run_id: string;
  task_id: string;
  workflow_id: string;
  name: string;
  status: string;
  review_decision?: string | null;
  log_count: number;
  started_at?: string | null;
  finished_at?: string | null;
  created_at?: string | null;
}

export interface WorkflowRunHistoryResponse {
  items: WorkflowRunHistoryItem[];
  total: number;
  page: number;
  page_size: number;
  stats: {
    total_runs: number;
    success_runs: number;
    success_rate: number;
  };
}

export async function fetchWorkflowRunHistory(
  workflowId: string,
  page = 1,
  pageSize = 20
) {
  const res = await api.get(`/workflow/${encodeURIComponent(workflowId)}/runs`, {
    params: { page, page_size: pageSize }
  });
  return res.data as {
    code: number;
    message: string;
    data: WorkflowRunHistoryResponse;
  };
}

export async function fetchWorkflowRunDetail(taskId: string) {
  const res = await api.get(`/workflow/runs/${encodeURIComponent(taskId)}`);
  return res.data;
}
