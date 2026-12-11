import { api } from "./api";

export type AdjudicateSource = {
  id: string;
  label: string;
  status: string;
  summary: string;
  view_path?: string;
  rejectable?: boolean;
  rejected?: boolean;
};

export type AdjudicateSnapshot = {
  run_id: string;
  task_id: string;
  task: string;
  status: string;
  planner_source?: string;
  has_inquiry: boolean;
  external_draft: string;
  internal_risks: string[];
  sources: AdjudicateSource[];
  rejected_sources: string[];
  draft_email_id?: number | string | null;
  adjudication?: {
    adopted_risk_indexes?: number[];
    updated_at?: string;
    events?: Array<Record<string, unknown>>;
  };
  created_at?: string | null;
};

export async function fetchAdjudicateRuns(limit = 20) {
  const res = await api.get("/agents/adjudicate/runs", { params: { limit } });
  return res.data as {
    code: number;
    message: string;
    data: {
      items: Array<{
        task_id: string;
        run_id: string;
        task: string;
        status: string;
        has_inquiry: boolean;
        risk_count: number;
        draft_email_id?: number | null;
        created_at?: string | null;
      }>;
      total: number;
    };
  };
}

export async function fetchAdjudicateSnapshot(taskId: string) {
  const res = await api.get(`/agents/adjudicate/${encodeURIComponent(taskId)}`);
  return res.data as { code: number; message: string; data: AdjudicateSnapshot };
}

export async function applyAdjudication(
  taskId: string,
  body: {
    external_draft?: string;
    adopt_risk_indexes?: number[];
    reject_sources?: string[];
    sync_draft_mail?: boolean;
  }
) {
  const res = await api.post(`/agents/adjudicate/${encodeURIComponent(taskId)}/apply`, body);
  return res.data as { code: number; message: string; data: AdjudicateSnapshot };
}

export async function resynthAdjudication(taskId: string) {
  const res = await api.post(`/agents/adjudicate/${encodeURIComponent(taskId)}/resynth`);
  return res.data as { code: number; message: string; data: AdjudicateSnapshot };
}
