import { api } from "./api";

export interface HomeStats {
  kpis: {
    total_conversations: number;
    today_conversations: number;
    total_messages: number;
    today_messages: number;
    week_messages: number;
    total_tasks: number;
    done_tasks: number;
    pending_tasks: number;
    total_files: number;
    file_size_bytes: number;
    total_artifacts: number;
  };
  agent_usage?: Array<{ name: string; value: number; color?: string }>;
  recent_tasks: Array<{ name: string; status: string; time: string }>;
  activity_feed?: Array<{
    id: string;
    module: "rag" | "browser" | "workflow" | "multi_agent";
    title: string;
    status: string;
    time: string;
    path: string;
  }>;
  daily_messages: Array<{ date: string; count: number }>;
  daily_tasks: Array<{ date: string; count: number }>;
  modules?: {
    knowledge_bases: number;
    rag_documents: number;
    rag_chunks: number;
    rag_queries: number;
    rag_hit_rate: number;
    browser_runs: number;
    browser_success_rate: number;
    workflows: number;
    workflow_runs: number;
    workflow_success_rate: number;
    multi_agent_runs: number;
    multi_agent_success_rate: number;
    agent_runs: number;
    automation_success_rate: number;
  };
}

export async function getHomeStats() {
  const res = await api.get("/home/stats");
  return res.data.data as HomeStats;
}
