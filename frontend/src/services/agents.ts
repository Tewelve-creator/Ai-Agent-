import { api } from "./api";

export interface MockAgentCard {
  id: string;
  name: string;
  owner: string;
  desc: string;
}

export interface MultiAgentLogItem {
  time: string;
  level: "info" | "success" | "warning" | "error" | string;
  message: string;
  agent?: string;
}

export interface MultiAgentTimelineItem {
  time: string;
  title: string;
  description: string;
  actor: string;
  status: "system" | "done" | "running" | "pending" | string;
}

export interface TopologyAgentNode {
  id: string;
  kind: "orchestrator" | "agent" | string;
  name: string;
  role: string;
  status: "running" | "done" | "pending" | string;
  duration: string;
  progress?: string | null;
  output?: string | null;
  layer: number;
  owner?: string;
}

export interface TopologyEdge {
  id: string;
  source: string;
  target: string;
  label?: string;
  kind?: "peer" | string;
}

export interface CollaborationTopology {
  nodes: TopologyAgentNode[];
  edges: TopologyEdge[];
}

export interface ExpectedOutputItem {
  id: string;
  name: string;
  kind: "pptx" | "xlsx" | "email" | "doc" | "calendar" | string;
  meta: string;
  status: "ready" | "generating" | "waiting" | string;
  agent_id?: string;
  download_url?: string;
  /** 功能板块路由，如 /rag?from=multi-agent */
  view_path?: string;
  view_label?: string;
}

export interface MultiAgentRunResult {
  task_id: string;
  agent: string;
  status: string;
  output: {
    task: string;
    plan: string[];
    selected_agents: MockAgentCard[];
    logs: MultiAgentLogItem[];
    timeline?: MultiAgentTimelineItem[];
    topology?: CollaborationTopology;
    expected_outputs?: ExpectedOutputItem[];
    summary: string;
    draft_email_id?: number | null;
    inquiry_synthesis?: {
      external_draft?: string;
      internal_risks?: string[];
      summary_text?: string;
    };
  };
  artifacts: Array<{ name: string; url: string }>;
  next_action: string | null;
}

export const INQUIRY_COMBO_TASK =
  "理解客户询价邮件诉求，检索产品报价与交付条款知识，再对照销售表格核对库存/区域业绩是否支持承诺，最后输出：可对外回复草稿 + 内部风险提示三条。";

export async function setupInquiryDemo(mailbox?: string) {
  const res = await api.post("/agents/demo/inquiry-setup", null, {
    params: mailbox ? { mailbox } : undefined
  });
  return res.data as {
    code: number;
    message: string;
    data: {
      task: string;
      file_id: string;
      email_id: number;
      knowledge_base_id: string;
      mailbox: string;
      hint: string;
      demo_task: string;
    };
  };
}

export async function runMultiAgentTask(
  task: string,
  options?: { file_id?: string | null; email_id?: number | null }
) {
  const res = await api.post(
    "/agents/run",
    {
      task,
      file_id: options?.file_id || undefined,
      email_id: options?.email_id ?? undefined
    },
    // 邮件 + RAG + Excel + 汇总为串行真实调用，冷启动时可能超过 2 分钟。
    { timeout: 300000 }
  );
  return res.data as { code: number; message: string; data: MultiAgentRunResult };
}

export interface AgentRunHistoryItem {
  run_id: string;
  task_id: string;
  task: string;
  status: string;
  planner_source: string;
  agent_count: number;
  agent_names: string[];
  log_count: number;
  created_at?: string | null;
  finished_at?: string | null;
}

export async function fetchAgentRunHistory(page = 1, pageSize = 20) {
  const res = await api.get("/agents/runs", { params: { page, page_size: pageSize } });
  return res.data as {
    code: number;
    message: string;
    data: { items: AgentRunHistoryItem[]; total: number; page: number; page_size: number };
  };
}

export async function fetchAgentRunDetail(taskId: string) {
  const res = await api.get(`/agents/runs/${encodeURIComponent(taskId)}`);
  return res.data;
}
