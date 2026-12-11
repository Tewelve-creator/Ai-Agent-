import { api } from "./api";

interface ApiEnvelope<T> {
  code: number;
  message: string;
  data: T;
}

function unwrapEnvelope<T>(envelope: ApiEnvelope<T>): T {
  if (envelope.code !== 0) {
    throw new Error(envelope.message || "浏览器 Agent 请求失败");
  }
  return envelope.data;
}

export interface SearchResultItem {
  title: string;
  url: string;
  snippet: string;
  domain?: string;
  rank?: number;
}

export interface BrowserSearchResult {
  query: string;
  results: SearchResultItem[];
  summary: string;
  latency_ms?: number;
  result_count?: number;
}

export interface BrowserFetchResult {
  url: string;
  title?: string;
  domain?: string;
  content: string;
  char_count?: number;
  full_char_count?: number;
  outbound_links?: string[];
  fetch_engine?: string;
  latency_ms?: number;
}

export interface BrowserStep {
  step: string;
  status: string;
  message: string;
  url?: string;
  count?: number;
}

export interface BrowserResearchResult {
  query: string;
  results: SearchResultItem[];
  pages: BrowserFetchResult[];
  brief: string;
  steps: BrowserStep[];
  latency_ms?: number;
  source_count?: number;
}

export interface BrowserResearchTask {
  task_id: string;
  query: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  progress: number;
  message: string;
  result?: BrowserResearchResult | null;
}

export interface BrowserStats {
  search_count: number;
  fetch_count: number;
  research_count: number;
  last_latency_ms: number;
  status: string;
  playwright_available?: boolean;
  playwright_enabled?: boolean;
  history: Array<{
    task_id: string;
    action: string;
    query: string;
    status: string;
    latency_ms?: number;
  }>;
}

export async function fetchBrowserStats(): Promise<BrowserStats> {
  const res = await api.get<ApiEnvelope<BrowserStats>>("/browser/stats");
  return unwrapEnvelope(res.data);
}

export async function browserSearch(query: string, maxResults = 8): Promise<BrowserSearchResult> {
  const res = await api.post<ApiEnvelope<BrowserSearchResult>>("/browser/search", {
    query,
    max_results: maxResults
  });
  return unwrapEnvelope(res.data);
}

export async function browserFetch(url: string, maxChars = 6000): Promise<BrowserFetchResult> {
  const res = await api.post<ApiEnvelope<BrowserFetchResult>>("/browser/fetch", {
    url,
    max_chars: maxChars
  });
  return unwrapEnvelope(res.data);
}

export async function browserResearch(
  query: string,
  opts?: { maxResults?: number; fetchTop?: number }
): Promise<BrowserResearchResult> {
  const res = await api.post<ApiEnvelope<BrowserResearchResult>>("/browser/research", {
    query,
    max_results: opts?.maxResults ?? 6,
    fetch_top: opts?.fetchTop ?? 3
  });
  return unwrapEnvelope(res.data);
}

export async function startBrowserResearch(
  query: string,
  opts?: { maxResults?: number; fetchTop?: number }
): Promise<BrowserResearchTask> {
  const res = await api.post<ApiEnvelope<BrowserResearchTask>>("/browser/research/tasks", {
    query,
    max_results: opts?.maxResults ?? 6,
    fetch_top: opts?.fetchTop ?? 3
  });
  return unwrapEnvelope(res.data);
}

export async function getBrowserResearchTask(taskId: string): Promise<BrowserResearchTask> {
  const res = await api.get<ApiEnvelope<BrowserResearchTask>>(`/browser/research/tasks/${taskId}`);
  return unwrapEnvelope(res.data);
}

export async function cancelBrowserResearchTask(taskId: string): Promise<BrowserResearchTask> {
  const res = await api.delete<ApiEnvelope<BrowserResearchTask>>(`/browser/research/tasks/${taskId}`);
  return unwrapEnvelope(res.data);
}
