import { api } from "./api";
import { fetchWithAuth } from "../utils/ownerId";

interface ApiEnvelope<T> {
  code: number;
  message: string;
  data: T;
}

export interface KnowledgeBase {
  id: string;
  name: string;
  description: string;
  category?: string;
  document_count: number;
  created_at?: string | null;
}

export interface RagDocument {
  stage?: string;
  id: string;
  knowledge_base_id: string;
  filename: string;
  file_id: string;
  status: string;
  chunk_count: number;
  error_message?: string | null;
  mime_type?: string;
  content_hash?: string;
  version?: number;
  created_at?: string | null;
}

export interface Citation {
  rank: number;
  chunk_id: string;
  document_id: string;
  filename: string;
  chunk_index: number;
  page?: number;
  sheet?: string;
  location?: string;
  citation_label?: string;
  score: number;
  bm25_score?: number;
  vector_score?: number;
  snippet: string;
}

export interface RagQueryResult {
  answer: string;
  citations: Citation[];
  knowledge_base_id?: string | null;
  mode?: string;
  search_mode?: string;
  latency_ms?: number;
  suggestions?: string[];
  llm_enabled?: boolean;
  confidence?: "high" | "medium" | "low" | "none";
  query_log_id?: string;
  retrieval?: { total_chunks?: number; mode?: string; confidence?: string };
  structured?: {
    relevant_clauses?: string[];
    recommendation?: string;
    confidence?: number;
    summary?: string;
  };
}

export interface SearchHit {
  rank: number;
  chunk_id: string;
  document_id: string;
  filename: string;
  chunk_index: number;
  page?: number;
  sheet?: string;
  score: number;
  bm25_score?: number;
  vector_score?: number;
  snippet: string;
  content?: string;
  token_count?: number;
}

export interface RagSearchResult {
  items: SearchHit[];
  mode: string;
  total_chunks: number;
  question?: string;
  knowledge_base_id?: string | null;
  candidate_count?: number;
  hit_threshold?: number;
  confidence?: "high" | "medium" | "low" | "none";
}

export interface DocumentDetail extends RagDocument {
  chunks: Array<{
    id: string;
    chunk_index: number;
    content: string;
    token_count: number;
    preview: string;
  }>;
  chunk_total: number;
}

export interface QueryLogItem {
  id: string;
  knowledge_base_id?: string | null;
  question: string;
  answer: string;
  citations: Citation[];
  hit: boolean;
  mode: string;
  latency_ms: number;
  rating?: -1 | 0 | 1;
  feedback?: string;
  created_at?: string | null;
}

export interface RagStats {
  knowledge_base_count: number;
  document_count: number;
  vector_count: number;
  hit_rate: number;
  query_count?: number;
  ready_documents: number;
  failed_documents: number;
  parse_progress: number;
  embed_progress: number;
  graphrag_progress: number;
  avg_chunk_length: number;
  index_coverage: number;
  entity_nodes?: number;
  embedding_api_enabled?: boolean;
  embedding_semantic_enabled?: boolean;
  embedding_backend?: "api" | "local_model" | "local_hash";
  embedding_model?: string;
  reindex_required?: number;
  retrieval_profile?: "semantic" | "lexical_enhanced";
  llm_enabled?: boolean;
  llm_model?: string;
  knowledge_bases: Array<{ id: string; name: string; category?: string; document_count: number }>;
}

export type SearchMode = "hybrid" | "bm25" | "vector";

export async function fetchRagStats(): Promise<RagStats> {
  const res = await api.get<ApiEnvelope<RagStats>>("/rag/stats");
  return res.data.data;
}

export async function listKnowledgeBases(): Promise<KnowledgeBase[]> {
  const res = await api.get<ApiEnvelope<{ items: KnowledgeBase[] }>>("/rag/knowledge-bases");
  return res.data.data.items;
}

export async function createKnowledgeBase(
  name: string,
  description = "",
  category = "未分类"
): Promise<KnowledgeBase> {
  const res = await api.post<ApiEnvelope<KnowledgeBase>>("/rag/knowledge-bases", {
    name,
    description,
    category
  });
  return res.data.data;
}

export async function updateKnowledgeBase(
  id: string,
  body: { name?: string; description?: string; category?: string }
): Promise<KnowledgeBase> {
  const res = await api.patch<ApiEnvelope<KnowledgeBase>>(`/rag/knowledge-bases/${id}`, body);
  return res.data.data;
}

export async function deleteKnowledgeBase(id: string): Promise<void> {
  await api.delete(`/rag/knowledge-bases/${id}`);
}

export async function listDocuments(kbId: string): Promise<RagDocument[]> {
  const res = await api.get<ApiEnvelope<{ items: RagDocument[] }>>(`/rag/knowledge-bases/${kbId}/documents`);
  return res.data.data.items;
}

export async function getDocumentDetail(documentId: string, focusChunk?: string): Promise<DocumentDetail> {
  const res = await api.get<ApiEnvelope<DocumentDetail>>(`/rag/documents/${documentId}`, {params: {focus_chunk: focusChunk}});
  return res.data.data;
}

export async function uploadDocument(
  kbId: string,
  file: File,
  onProgress?: (percent: number) => void
): Promise<RagDocument> {
  const form = new FormData();
  form.append("file", file);
  const res = await api.post<ApiEnvelope<RagDocument>>(`/rag/knowledge-bases/${kbId}/documents`, form, {
    onUploadProgress: (e) => {
      if (e.total) onProgress?.(Math.round((e.loaded / e.total) * 100));
    }
  });
  return res.data.data;
}

export async function deleteDocument(documentId: string): Promise<void> {
  await api.delete(`/rag/documents/${documentId}`);
}

export async function reindexDocument(documentId: string): Promise<RagDocument> {
  const res = await api.post<ApiEnvelope<RagDocument>>(`/rag/documents/${documentId}/reindex`);
  return res.data.data;
}

export async function reindexAllDocuments(): Promise<{ queued: number; embedding_model: string }> {
  const res = await api.post<ApiEnvelope<{ queued: number; embedding_model: string }>>("/rag/reindex-all");
  return res.data.data;
}

export async function retryDocument(documentId: string): Promise<RagDocument> {
  const res = await api.post<ApiEnvelope<RagDocument>>(`/rag/documents/${documentId}/retry`);
  return res.data.data;
}

export async function queryRag(params: {
  question: string;
  knowledgeBaseId?: string;
  knowledgeBaseIds?: string[];
  documentIds?: string[];
  topK?: number;
  searchMode?: SearchMode;
  withAnswer?: boolean;
  responseFormat?: "default" | "oa_policy";
  minScore?: number;
}): Promise<RagQueryResult> {
  const res = await api.post<ApiEnvelope<RagQueryResult>>("/rag/query", {
    question: params.question,
    knowledge_base_id: params.knowledgeBaseId,
    knowledge_base_ids: params.knowledgeBaseIds,
    document_ids: params.documentIds,
    top_k: params.topK ?? 5,
    search_mode: params.searchMode ?? "hybrid",
    with_answer: params.withAnswer ?? true,
    response_format: params.responseFormat ?? "default",
    min_score: params.minScore
  });
  return res.data.data;
}

export async function searchRag(params: {
  question: string;
  knowledgeBaseId?: string;
  knowledgeBaseIds?: string[];
  documentIds?: string[];
  topK?: number;
  searchMode?: SearchMode;
  minScore?: number;
}): Promise<RagSearchResult> {
  const res = await api.post<ApiEnvelope<RagSearchResult>>("/rag/search", {
    question: params.question,
    knowledge_base_id: params.knowledgeBaseId,
    knowledge_base_ids: params.knowledgeBaseIds,
    document_ids: params.documentIds,
    top_k: params.topK ?? 8,
    search_mode: params.searchMode ?? "hybrid",
    min_score: params.minScore
  });
  return res.data.data;
}

export async function fetchQueryLogs(knowledgeBaseId?: string, limit = 30): Promise<QueryLogItem[]> {
  const res = await api.get<ApiEnvelope<{ items: QueryLogItem[] }>>("/rag/query-logs", {
    params: { knowledge_base_id: knowledgeBaseId, limit }
  });
  return res.data.data.items;
}

export async function submitRagFeedback(
  queryLogId: string,
  rating: -1 | 1,
  feedback = ""
): Promise<{ id: string; rating: -1 | 1; feedback: string }> {
  const res = await api.post<ApiEnvelope<{ id: string; rating: -1 | 1; feedback: string }>>(
    `/rag/query-logs/${queryLogId}/feedback`,
    { rating, feedback }
  );
  return res.data.data;
}

export type RagStreamHandlers = {
  onMeta?: (payload: { citations?: Citation[]; mode?: string; confidence?: RagQueryResult["confidence"] }) => void;
  onToken?: (text: string) => void;
  onDone?: (payload: {
    latency_ms?: number;
    task_id?: string;
    suggestions?: string[];
    llm_enabled?: boolean;
    structured?: RagQueryResult["structured"];
    query_log_id?: string;
  }) => void;
  onError?: (message: string) => void;
};

export async function queryRagStream(
  params: {
    question: string;
    knowledgeBaseId?: string;
    knowledgeBaseIds?: string[];
    documentIds?: string[];
    topK?: number;
    searchMode?: SearchMode;
    responseFormat?: "default" | "oa_policy";
    minScore?: number;
  },
  handlers: RagStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetchWithAuth("/api/v1/rag/query/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    signal,
    body: JSON.stringify({
      question: params.question,
      knowledge_base_id: params.knowledgeBaseId,
      knowledge_base_ids: params.knowledgeBaseIds,
      document_ids: params.documentIds,
      top_k: params.topK ?? 5,
      search_mode: params.searchMode ?? "hybrid",
      with_answer: true,
      response_format: params.responseFormat ?? "default",
      min_score: params.minScore
    })
  });

  if (!res.ok) {
    const text = await res.text();
    handlers.onError?.(text || `HTTP ${res.status}`);
    return;
  }

  const reader = res.body?.getReader();
  if (!reader) {
    handlers.onError?.("浏览器不支持流式响应");
    return;
  }

  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";
    for (const part of parts) {
      const line = part.trim();
      if (!line.startsWith("data:")) continue;
      try {
        const payload = JSON.parse(line.slice(5).trim()) as {
          type: string;
          text?: string;
          citations?: Citation[];
          mode?: string;
          confidence?: RagQueryResult["confidence"];
          latency_ms?: number;
          task_id?: string;
          suggestions?: string[];
          llm_enabled?: boolean;
          structured?: RagQueryResult["structured"];
          query_log_id?: string;
        };
        if (payload.type === "meta") {
          handlers.onMeta?.({ citations: payload.citations, mode: payload.mode, confidence: payload.confidence });
        } else if (payload.type === "token" && payload.text) {
          handlers.onToken?.(payload.text);
        } else if (payload.type === "done") {
          handlers.onDone?.({
            latency_ms: payload.latency_ms,
            task_id: payload.task_id,
            suggestions: payload.suggestions,
            llm_enabled: payload.llm_enabled,
            structured: payload.structured,
            query_log_id: payload.query_log_id
          });
        }
      } catch {
        /* ignore malformed chunk */
      }
    }
  }
}
