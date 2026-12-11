import type { ExpectedOutputItem } from "../services/agents";

type WorkflowContext = Record<string, unknown>;

function asRecord(value: unknown): WorkflowContext | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as WorkflowContext)
    : null;
}

function shortText(value: unknown, limit = 36): string {
  const text = String(value ?? "").replace(/\s+/g, " ").trim();
  if (!text) return "";
  return text.length <= limit ? text : `${text.slice(0, limit - 1)}…`;
}

function ragQuery(ctx: WorkflowContext): string {
  const q = shortText(ctx.rag_question, 48);
  return encodeURIComponent(q || "公司制度");
}

/**
 * 根据工作流运行结果 context / next_action 生成「最终输出」跳转项（前端兜底）。
 */
export function buildWorkflowFinalOutputs(result: {
  status?: string;
  next_action?: {
    type?: string;
    draft?: string;
    email_id?: number | string;
    email_subject?: string;
    draft_email_id?: number | string;
    email_path?: string;
  } | null;
  output?: {
    pending_review?: WorkflowContext;
    context?: WorkflowContext;
  };
  artifacts?: Array<{ name?: string; url?: string }>;
}): ExpectedOutputItem[] {
  const status = result.status || "";
  const ctx = asRecord(result.output?.context) || {};
  const pending = asRecord(result.output?.pending_review) || {};
  const action = result.next_action || {};
  const items: ExpectedOutputItem[] = [];

  const emailMeta = asRecord(ctx.email) || {};
  const emailId =
    action.email_id ?? pending.email_id ?? ctx.email_id ?? emailMeta.id;
  const emailSubject = shortText(
    action.email_subject ?? pending.email_subject ?? emailMeta.subject,
    40
  );
  const draftEmailId = action.draft_email_id ?? pending.draft_email_id ?? ctx.draft_email_id;
  const draftText = String(action.draft ?? pending.draft ?? ctx.draft ?? "").trim();
  const sentEmailId = ctx.sent_email_id;
  const ragHits = Number(ctx.rag_hits ?? 0);
  const ragItems = Array.isArray(ctx.rag_items) ? ctx.rag_items : [];
  const archived = Boolean(ctx.archived);
  const waitingHuman =
    status === "waiting_human" || action.type === "human_review" || Object.keys(pending).length > 0;

  // 1) 人工审核暂停：草稿箱
  if (waitingHuman && (draftText || draftEmailId != null)) {
    const path =
      (typeof action.email_path === "string" && action.email_path) ||
      "/email?folder=drafts&from=workflow";
    items.push({
      id: "wf_review_draft",
      name: "邮件回复草稿（待审核）",
      kind: "email",
      meta: emailSubject
        ? `原邮件「${emailSubject}」· 请在邮件页核对后回到工作流通过/驳回`
        : "流程已暂停 · 请在邮件草稿箱查看",
      status: "ready",
      view_path: path,
      view_label: "去邮件草稿箱"
    });
  }

  // 2) 已发送
  if (ctx.sent === true || sentEmailId != null) {
    items.push({
      id: "wf_sent",
      name: "已发送邮件",
      kind: "email",
      meta:
        sentEmailId != null
          ? `发件箱 id=${sentEmailId}${emailSubject ? ` · ${emailSubject}` : ""}`
          : "审核通过后已写入发件箱",
      status: "ready",
      view_path: "/email?folder=sent&from=workflow",
      view_label: "去发件箱"
    });
  }

  // 3) 有草稿但已跑完（合规模板：通过后不自动发送）
  if (
    !waitingHuman &&
    draftText &&
    ctx.sent !== true &&
    sentEmailId == null &&
    items.every((i) => i.id !== "wf_review_draft")
  ) {
    items.push({
      id: "wf_draft",
      name: "邮件回复草稿",
      kind: "email",
      meta:
        draftEmailId != null
          ? `草稿 id=${draftEmailId} · 可在邮件模块确认后手动发送`
          : "流程已生成回复正文 · 可在邮件模块查看",
      status: "ready",
      view_path:
        draftEmailId != null
          ? "/email?folder=drafts&from=workflow"
          : "/email?from=workflow",
      view_label: draftEmailId != null ? "去邮件草稿箱" : "去邮件 Agent"
    });
  }

  // 4) RAG 检索结果
  if (ragHits > 0 || ragItems.length > 0) {
    const hits = ragHits || ragItems.length;
    const q = shortText(ctx.rag_question, 28);
    items.push({
      id: "wf_rag",
      name: "知识库检索参考",
      kind: "doc",
      meta: q ? `命中 ${hits} 条 · 问句「${q}」` : `命中 ${hits} 条参考片段`,
      status: "ready",
      view_path: `/rag?from=workflow&tab=search&q=${ragQuery(ctx)}`,
      view_label: "去知识库检索"
    });
  }

  // 5) 归档
  if (archived) {
    items.push({
      id: "wf_archive",
      name: "邮件已归档",
      kind: "email",
      meta:
        emailId != null
          ? `邮件 id=${emailId}${emailSubject ? ` · ${emailSubject}` : ""}`
          : "原邮件已归档",
      status: "ready",
      view_path: "/email?from=workflow",
      view_label: "去邮件 Agent"
    });
  }

  // 6) 后端 artifacts 兜底（有 url 时）
  for (const art of result.artifacts || []) {
    const url = String(art.url || "").trim();
    const name = String(art.name || "").trim();
    if (!url || !url.startsWith("/")) continue;
    if (items.some((i) => i.view_path === url || i.view_path?.startsWith(url))) continue;
    items.push({
      id: `wf_art_${name || url}`,
      name: name || "相关产物",
      kind: url.includes("email") ? "email" : "doc",
      meta: "流程产物",
      status: "ready",
      view_path: url.includes("?") ? `${url}&from=workflow` : `${url}?from=workflow`,
      view_label: "去查看"
    });
  }

  // 7) 成功但无具体产物：给一个总入口
  if (items.length === 0 && status === "success") {
    items.push({
      id: "wf_done",
      name: "流程执行完成",
      kind: "doc",
      meta: "可在邮件 / 知识库等功能页核对业务结果",
      status: "ready",
      view_path: "/email?from=workflow",
      view_label: "去邮件 Agent"
    });
  }

  return items;
}
