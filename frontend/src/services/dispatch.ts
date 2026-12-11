import { api } from "./api";

export type DispatchMeetingShare = {
  meeting_code?: string;
  join_url?: string;
  room_name?: string;
  title?: string;
  start_at?: string;
  end_at?: string;
  event_id?: number | null;
};

export type DispatchTimelineItem = {
  id: string;
  side: string;
  actor: string;
  actor_label: string;
  kind: string;
  text: string;
  at?: string | null;
  at_label?: string;
  meeting?: DispatchMeetingShare | null;
};

export type DispatchItem = {
  id: string;
  dispatcher_id: string;
  dispatcher_label: string;
  assignee_label: string;
  assignee_owner_id?: string | null;
  title: string;
  description: string;
  status: string;
  priority: string;
  email_id?: number | null;
  workflow_id?: string | null;
  workflow_run_task_id?: string | null;
  notify_email_id?: number | null;
  due_at?: string | null;
  claimed_at?: string | null;
  finished_at?: string | null;
  overdue?: boolean;
  is_announce?: boolean;
  task_kind?: string;
  extra?: Record<string, unknown>;
  timeline?: DispatchTimelineItem[];
  created_at?: string | null;
  state_machine?: string[];
};

export async function createDispatch(body: {
  title: string;
  description?: string;
  assignee_label?: string;
  assignee_owner_id?: string;
  priority?: string;
  email_id?: number | null;
  workflow_id?: string | null;
  due_hours?: number;
  mailbox?: string;
  dispatcher_label?: string;
}) {
  const res = await api.post("/dispatch/", body);
  return res.data as {
    code: number;
    message: string;
    data: DispatchItem & { next_actions?: Record<string, string | null> };
  };
}

export async function listDispatches(box: "dispatched" | "inbox" | "active" | "all" = "inbox") {
  const res = await api.get("/dispatch/", { params: { box, limit: 40 } });
  return res.data as {
    code: number;
    message: string;
    data: { box: string; items: DispatchItem[]; total: number; state_machine: string[] };
  };
}

export async function getDispatch(id: string) {
  const res = await api.get(`/dispatch/${encodeURIComponent(id)}`);
  return res.data as { code: number; message: string; data: DispatchItem };
}

export async function claimDispatch(id: string, actorLabel?: string) {
  const res = await api.post(`/dispatch/${encodeURIComponent(id)}/claim`, {
    actor_label: actorLabel || ""
  });
  return res.data as { code: number; message: string; data: DispatchItem };
}

function transitionDispatch(id: string, action: string, note?: string, actorLabel?: string) {
  return api
    .post(`/dispatch/${encodeURIComponent(id)}/${action}`, {
      note: note || "",
      actor_label: actorLabel || ""
    })
    .then((res) => res.data as { code: number; message: string; data: DispatchItem });
}

export function startDispatch(id: string, note?: string, actorLabel?: string) {
  return transitionDispatch(id, "start", note, actorLabel);
}

export function submitDispatchForReview(id: string, note?: string, actorLabel?: string) {
  return transitionDispatch(id, "submit-review", note, actorLabel);
}

export function approveDispatch(id: string, note?: string, actorLabel?: string) {
  return transitionDispatch(id, "approve", note, actorLabel);
}

export function returnDispatch(id: string, note?: string, actorLabel?: string) {
  return transitionDispatch(id, "return", note, actorLabel);
}

export function cancelDispatch(id: string, note?: string, actorLabel?: string) {
  return transitionDispatch(id, "cancel", note, actorLabel);
}

export async function startReviewDispatch(id: string, note?: string, actorLabel?: string) {
  const res = await api.post(`/dispatch/${encodeURIComponent(id)}/start-review`, {
    note,
    actor_label: actorLabel || ""
  });
  return res.data as { code: number; message: string; data: DispatchItem };
}

export async function completeDispatch(id: string, note?: string, actorLabel?: string) {
  const res = await api.post(`/dispatch/${encodeURIComponent(id)}/complete`, {
    note,
    actor_label: actorLabel || ""
  });
  return res.data as { code: number; message: string; data: DispatchItem };
}

export async function reassignDispatch(
  id: string,
  body: { assignee_label: string; assignee_owner_id?: string; extend_hours?: number }
) {
  const res = await api.post(`/dispatch/${encodeURIComponent(id)}/reassign`, body);
  return res.data as { code: number; message: string; data: DispatchItem };
}

export async function postDispatchMessage(
  id: string,
  body: {
    text?: string;
    actor_role?: string;
    actor_label?: string;
    kind?: string;
    meeting?: DispatchMeetingShare;
  }
) {
  const res = await api.post(`/dispatch/${encodeURIComponent(id)}/message`, body);
  return res.data as { code: number; message: string; data: DispatchItem };
}

export async function aiParseDispatch(utterance: string) {
  const res = await api.post("/dispatch/ai-parse", { utterance });
  return res.data as {
    code: number;
    message: string;
    data: {
      title: string;
      description: string;
      assignee_label: string;
      priority: string;
      due_hours: number;
      hints?: string[];
      mode?: string;
    };
  };
}

export async function seedDefenseDemo(body: {
  boss_owner_id: string;
  staff_owner_id?: string;
  boss_label?: string;
  staff_label?: string;
  replace?: boolean;
}) {
  const res = await api.post("/dispatch/demo/seed-defense", body);
  return res.data as {
    code: number;
    message: string;
    data: {
      dispatches: { id: string; key: string; status: string; title: string }[];
      email_ids: number[];
      tips?: string[];
    };
  };
}

export async function broadcastAnnounceTask(body: {
  title?: string;
  description?: string;
  priority?: string;
  due_hours?: number;
  dispatcher_label?: string;
  scope?: string;
  target_owner_ids?: string[];
  task_kind?: string;
}) {
  const res = await api.post("/dispatch/broadcast-announce", body);
  return res.data as {
    code: number;
    message: string;
    data: {
      batch_id: string;
      title: string;
      task_kind?: string;
      target_count: number;
      targets: string[];
      items: DispatchItem[];
    };
  };
}

export type IssueTarget = {
  owner_id: string;
  label: string;
  title?: string;
  hint?: string;
  demo_key?: string;
};

export async function listIssueTargets() {
  const res = await api.get("/dispatch/targets");
  return res.data as {
    code: number;
    message: string;
    data: { items: IssueTarget[]; total: number };
  };
}

export async function issueDispatch(body: {
  task_kind: "announce" | "assign" | "followup" | "urgent";
  scope: "one" | "all";
  target_owner_id?: string;
  title?: string;
  description?: string;
  priority?: string;
  due_hours?: number;
  dispatcher_label?: string;
  assignee_label?: string;
  workflow_id?: string;
  start_workflow?: boolean;
}) {
  const res = await api.post("/dispatch/issue", body, {
    // 工作流改为后台启动后，发出接口应快速返回
    timeout: 60000
  });
  return res.data as {
    code: number;
    message: string;
    data: {
      batch_id: string;
      title: string;
      task_kind: string;
      scope: string;
      target_count: number;
      targets: string[];
      items: DispatchItem[];
      workflow?: {
        workflow_id: string;
        workflow_name?: string;
        workflow_run_task_id?: string;
        status?: string;
        started?: boolean;
        async?: boolean;
        error?: string;
      };
    };
  };
}
