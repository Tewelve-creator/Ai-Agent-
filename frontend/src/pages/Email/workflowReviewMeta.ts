/** 从待审/已审草稿正文/主题中解析工作流审核元数据 */
export type WorkflowReviewStatus = "pending" | "approved" | "rejected";

export type WorkflowReviewMeta = {
  status: WorkflowReviewStatus;
  taskId: string;
  workflowId?: string;
  sourceEmailId?: number;
};

const TASK_RE = /task_id=([A-Za-z0-9_-]+)/i;
const WORKFLOW_RE = /workflow_id=([A-Za-z0-9_-]+)/i;
const SOURCE_RE = /source_email_id=(\d+)/i;

export function parseWorkflowReviewMeta(input: {
  subject?: string;
  body?: string;
  category?: string;
  snippet?: string;
}): WorkflowReviewMeta | null {
  const blob = [input.subject, input.body, input.snippet, input.category].filter(Boolean).join("\n");
  const category = input.category || "";

  let status: WorkflowReviewStatus | null = null;
  if (
    category === "workflow_review_approved" ||
    /工作流已通过|AI办公·工作流已通过|\[工作流已通过\]/i.test(blob)
  ) {
    status = "approved";
  } else if (
    category === "workflow_review_rejected" ||
    /工作流已驳回|AI办公·工作流已驳回|\[工作流已驳回\]/i.test(blob)
  ) {
    status = "rejected";
  } else if (
    category === "workflow_pending_review" ||
    /工作流待审核|workflow_pending_review|AI办公·工作流待审核/i.test(blob)
  ) {
    status = "pending";
  }
  if (!status) return null;

  const taskMatch = blob.match(TASK_RE);
  // 已审草稿仍展示状态条；task_id 缺失时用占位，避免整块消失
  const taskId = taskMatch?.[1] || (status === "pending" ? "" : "resolved");
  if (status === "pending" && !taskId) return null;

  const wfMatch = blob.match(WORKFLOW_RE);
  const srcMatch = blob.match(SOURCE_RE);
  return {
    status,
    taskId,
    workflowId: wfMatch?.[1],
    sourceEmailId: srcMatch ? Number(srcMatch[1]) : undefined
  };
}

/** 去掉底部系统标记，得到可编辑的 AI 回复正文 */
export function stripWorkflowReviewMarker(body: string): string {
  const idx = body.search(/\n---\s*\n\[AI办公·工作流(待审核|已通过|已驳回)\]/);
  if (idx >= 0) return body.slice(0, idx).trimEnd();
  const idx2 = body.search(/\[AI办公·工作流(待审核|已通过|已驳回)\]/);
  if (idx2 >= 0) return body.slice(0, idx2).replace(/\n---\s*$/, "").trimEnd();
  return body;
}

/** 去掉多 Agent 协同草稿底部系统标记 */
export function stripMultiAgentDraftMarker(body: string): string {
  const idx = body.search(/\n---\s*\n\[AI办公·多Agent协同草稿\]/);
  if (idx >= 0) return body.slice(0, idx).trimEnd();
  const idx2 = body.search(/\[AI办公·多Agent协同草稿\]/);
  if (idx2 >= 0) return body.slice(0, idx2).replace(/\n---\s*$/, "").trimEnd();
  return body;
}

export function isMultiAgentDraft(category?: string): boolean {
  return category === "multi_agent_draft";
}
