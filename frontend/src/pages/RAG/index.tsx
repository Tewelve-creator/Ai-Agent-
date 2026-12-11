import { useCoachView } from "../../components/Layout/useCoachView";
/**
 * AI 知识库 RAG（周生栋）— 详细功能版
 * 统计栏 + 分类目录 + 智能问答 + 高级检索 + 历史 + 文档分块详情
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  App as AntdApp,
  Alert,
  Button,
  Card,
  Col,
  Drawer,
  Empty,
  Input,
  Modal,
  Progress,
  Row,
  Segmented,
  Select,
  Slider,
  Space,
  Table,
  Tabs,
  Tag,
  Tree,
  Typography,
  Upload
} from "antd";
import type { DataNode } from "antd/es/tree";
import {
  BookOutlined,
  EyeOutlined,
  FileExcelOutlined,
  FilePdfOutlined,
  FilePptOutlined,
  FileTextOutlined,
  FileWordOutlined,
  FolderOpenOutlined,
  DislikeOutlined,
  LikeOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  SendOutlined,
  StopOutlined,
  UploadOutlined
} from "@ant-design/icons";
import ReactECharts from "echarts-for-react";
import Sharing from "./Sharing";
import type {
  Citation,
  KnowledgeBase,
  QueryLogItem,
  RagDocument,
  RagQueryResult,
  SearchHit,
  SearchMode
} from "../../services/rag";
import {
  createKnowledgeBase,
  deleteDocument,
  reindexDocument,
  retryDocument,
  deleteKnowledgeBase,
  fetchQueryLogs,
  fetchRagStats,
  getDocumentDetail,
  listDocuments,
  listKnowledgeBases,
  queryRag,
  queryRagStream,
  reindexAllDocuments,
  searchRag,
  submitRagFeedback,
  uploadDocument
} from "../../services/rag";

type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  suggestions?: string[];
  structured?: RagQueryResult["structured"];
  meta?: {
    latency_ms?: number;
    search_mode?: string;
    llm_enabled?: boolean;
    confidence?: RagQueryResult["confidence"];
    queryLogId?: string;
    feedback?: -1 | 1;
  };
};

const CATEGORIES = ["公司制度", "产品文档", "项目资料", "市场与销售", "技术资料", "未分类"];
const RAG_ACCEPT = ".pdf,.docx,.xlsx,.xlsm,.txt,.md,.markdown,.csv";
const RAG_MAX_FILE_BYTES = 30 * 1024 * 1024;

function fileIcon(name: string) {
  const lower = name.toLowerCase();
  if (lower.endsWith(".pdf")) return <FilePdfOutlined className="text-red-500" />;
  if (lower.endsWith(".doc") || lower.endsWith(".docx")) return <FileWordOutlined className="text-blue-500" />;
  if (lower.endsWith(".xls") || lower.endsWith(".xlsx") || lower.endsWith(".csv"))
    return <FileExcelOutlined className="text-emerald-600" />;
  if (lower.endsWith(".ppt") || lower.endsWith(".pptx")) return <FilePptOutlined className="text-orange-500" />;
  return <FileTextOutlined className="text-slate-500" />;
}

function statusLabel(status: string) {
  if (status === "ready") return { text: "解析完成", color: "success" as const };
  if (status === "failed") return { text: "失败", color: "error" as const };
  if (status === "processing") return { text: "解析中", color: "processing" as const };
  if (status === "queued") return { text: "等待入库", color: "warning" as const };
  return { text: status, color: "default" as const };
}

export default function RagPage() {
  const { message, modal } = AntdApp.useApp();
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [searchParams] = useSearchParams();
  const deepLinkHandled = useRef(false);
  const queryAbortRef = useRef<AbortController | null>(null);

  const [activeKbId, setActiveKbId] = useState<string | "all">("all");
  const [qaTab, setQaTab] = useCoachView("/rag", "ask");
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [reindexingAll, setReindexingAll] = useState(false);
  const [searchMode, setSearchMode] = useState<SearchMode>("hybrid");
  const [responseFormat, setResponseFormat] = useState<"default" | "oa_policy">("default");
  const [topK, setTopK] = useState(5);
  const [searchHits, setSearchHits] = useState<SearchHit[]>([]);
  const [searchMeta, setSearchMeta] = useState<{ total?: number; mode?: string }>({});
  const [docFilterIds, setDocFilterIds] = useState<string[]>([]);
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailDocId, setDetailDocId] = useState<string>();
  const [citationChunk, setCitationChunk] = useState<string>();
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      content:
        "你好，我是企业知识库助手。可上传 PDF / DOCX / XLSX / TXT / MD，支持 Hybrid / BM25 / 向量检索与 Rerank，回答会带来源引用（含页码）。可在右侧管理文档，或切换「高级检索」只看命中片段。"
    }
  ]);
  const [createOpen, setCreateOpen] = useState(false);
  const [newKbName, setNewKbName] = useState("");
  const [newKbDesc, setNewKbDesc] = useState("");
  const [newKbCategory, setNewKbCategory] = useState("公司制度");

  const statsQuery = useQuery({ queryKey: ["rag-stats"], queryFn: fetchRagStats });
  const kbQuery = useQuery({ queryKey: ["rag-kbs"], queryFn: listKnowledgeBases });
  const selectedKbId = activeKbId === "all" ? undefined : activeKbId;

  const docsQuery = useQuery({
    queryKey: ["rag-docs", selectedKbId ?? "none"],
    queryFn: () => listDocuments(selectedKbId!),
    enabled: !!selectedKbId,
    refetchInterval: (query) => query.state.data?.some(d => ["queued", "processing"].includes(d.status)) ? 2000 : false
  });

  const logsQuery = useQuery({
    queryKey: ["rag-logs", selectedKbId ?? "all"],
    queryFn: () => fetchQueryLogs(selectedKbId, 40),
    enabled: qaTab === "history"
  });

  const detailQuery = useQuery({
    queryKey: ["rag-doc-detail", detailDocId, citationChunk],
    queryFn: () => getDocumentDetail(detailDocId!, citationChunk),
    enabled: !!detailDocId && detailOpen
  });

  const createKbMutation = useMutation({
    mutationFn: () => createKnowledgeBase(newKbName.trim(), newKbDesc.trim(), newKbCategory),
    onSuccess: (kb) => {
      message.success(`已创建：${kb.name}`);
      setCreateOpen(false);
      setNewKbName("");
      setNewKbDesc("");
      queryClient.invalidateQueries({ queryKey: ["rag-kbs"] });
      queryClient.invalidateQueries({ queryKey: ["rag-stats"] });
      setActiveKbId(kb.id);
    },
    onError: (err: unknown) => {
      const axiosErr = err as { response?: { data?: { detail?: string; message?: string } }; message?: string };
      const detail =
        axiosErr.response?.data?.detail ||
        axiosErr.response?.data?.message ||
        axiosErr.message ||
        "请检查后端与数据库";
      message.error(`创建失败：${detail}`);
    }
  });

  const treeData: DataNode[] = useMemo(() => {
    const items = kbQuery.data || [];
    const byCat = new Map<string, KnowledgeBase[]>();
    for (const kb of items) {
      const cat = kb.category || "未分类";
      if (!byCat.has(cat)) byCat.set(cat, []);
      byCat.get(cat)!.push(kb);
    }
    const children: DataNode[] = [...byCat.entries()].map(([cat, list]) => ({
      key: `cat:${cat}`,
      title: `${cat}（${list.length}）`,
      icon: <FolderOpenOutlined />,
      selectable: false,
      children: list.map((kb) => ({
        key: kb.id,
        title: `${kb.name}（${kb.document_count}）`,
        icon: <BookOutlined />,
        isLeaf: true
      }))
    }));
    return [
      {
        title: `全部知识库（${items.length}）`,
        key: "all",
        icon: <BookOutlined />,
        children
      }
    ];
  }, [kbQuery.data]);

  const stats = statsQuery.data;
  const docs: RagDocument[] = docsQuery.data || [];
  const activeKb = kbQuery.data?.find((k) => k.id === selectedKbId);

  const citationPieOption = useMemo(() => {
    const sources = messages
      .filter((m) => m.role === "assistant" && m.citations?.length)
      .flatMap((m) => m.citations || []);
    const byFile = new Map<string, number>();
    for (const c of sources) {
      const name = c.filename || "未知";
      byFile.set(name, (byFile.get(name) || 0) + 1);
    }
    const pieData =
      byFile.size > 0
        ? [...byFile.entries()].map(([name, value]) => ({ name, value }))
        : (stats?.knowledge_bases || [])
            .filter((k) => k.document_count > 0)
            .map((k) => ({ name: k.name, value: k.document_count }));
    return {
      tooltip: { trigger: "item" },
      legend: { bottom: 0, type: "scroll" },
      series: [
        {
          type: "pie",
          radius: ["42%", "68%"],
          label: { show: false },
          data: pieData
        }
      ]
    };
  }, [messages, stats]);

  const refreshAll = () => {
    queryClient.invalidateQueries({ queryKey: ["rag-stats"] });
    queryClient.invalidateQueries({ queryKey: ["rag-kbs"] });
    queryClient.invalidateQueries({ queryKey: ["rag-logs"] });
    if (selectedKbId) queryClient.invalidateQueries({ queryKey: ["rag-docs", selectedKbId] });
  };

  const kbScope = () => {
    const items = kbQuery.data || [];
    if (selectedKbId) return { knowledgeBaseId: selectedKbId };
    if (!items.length) return {};
    return { knowledgeBaseIds: items.map((k) => k.id) };
  };

  const handleAsk = async (override?: string) => {
    const q = (override ?? question).trim();
    if (!q) {
      message.warning("请输入问题");
      return;
    }
    if (!override) setQuestion("");
    setMessages((prev) => [...prev, { id: `u_${Date.now()}`, role: "user", content: q }]);
    setAsking(true);
    const assistantId = `a_${Date.now()}`;
    setMessages((prev) => [...prev, { id: assistantId, role: "assistant", content: "" }]);

    const scope = kbScope();
    let streamFailed = false;
    const controller = new AbortController();
    queryAbortRef.current = controller;

    try {
      await queryRagStream(
        {
          question: q,
          ...scope,
          documentIds: docFilterIds.length ? docFilterIds : undefined,
          topK,
          searchMode,
          responseFormat
        },
        {
        onMeta: ({ citations, confidence }) => {
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantId ? { ...m, citations: citations || [], meta: { ...m.meta, confidence } } : m))
          );
        },
        onToken: (text) => {
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantId ? { ...m, content: m.content + text } : m))
          );
        },
        onDone: ({ latency_ms, suggestions, llm_enabled, structured, query_log_id }) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? {
                    ...m,
                    suggestions: suggestions || m.suggestions,
                    structured: structured || m.structured,
                    meta: { ...m.meta, latency_ms, search_mode: searchMode, llm_enabled, queryLogId: query_log_id }
                  }
                : m
            )
          );
          queryClient.invalidateQueries({ queryKey: ["rag-logs"] });
          queryClient.invalidateQueries({ queryKey: ["rag-stats"] });
        },
        onError: () => {
          streamFailed = true;
        }
        },
        controller.signal
      );
    } catch (error) {
      if (controller.signal.aborted) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId && !m.content ? { ...m, content: "已停止生成。" } : m
          )
        );
      } else {
        streamFailed = true;
      }
    }

    if (controller.signal.aborted) {
      queryAbortRef.current = null;
      setAsking(false);
      return;
    }

    if (streamFailed) {
      try {
        const result = await queryRag({
          question: q,
          ...scope,
          documentIds: docFilterIds.length ? docFilterIds : undefined,
          topK,
          searchMode,
          responseFormat
        });
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? {
                  ...m,
                  content: result.answer,
                  citations: result.citations || [],
                  suggestions: result.suggestions || [],
                  structured: result.structured,
                  meta: {
                    latency_ms: result.latency_ms,
                    search_mode: result.search_mode,
                    confidence: result.confidence,
                    llm_enabled: result.llm_enabled,
                    queryLogId: result.query_log_id
                  }
                }
              : m
          )
        );
        queryClient.invalidateQueries({ queryKey: ["rag-logs"] });
        queryClient.invalidateQueries({ queryKey: ["rag-stats"] });
      } catch {
        message.error("问答失败，请确认后端与数据库已启动");
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId ? { ...m, content: "抱歉，检索失败。请稍后重试。" } : m
          )
        );
      }
    }
    queryAbortRef.current = null;
    setAsking(false);
  };

  const handleFeedback = async (messageId: string, queryLogId: string, rating: -1 | 1) => {
    try {
      await submitRagFeedback(queryLogId, rating);
      setMessages((prev) =>
        prev.map((item) =>
          item.id === messageId ? { ...item, meta: { ...item.meta, feedback: rating } } : item
        )
      );
      message.success(rating === 1 ? "感谢认可" : "已记录，将用于改进检索质量");
    } catch {
      message.error("评价提交失败");
    }
  };

  const handleAdvancedSearch = async () => {
    const q = question.trim();
    if (!q) {
      message.warning("请输入检索词");
      return;
    }
    setAsking(true);
    try {
      const data = await searchRag({
        question: q,
        ...kbScope(),
        documentIds: docFilterIds.length ? docFilterIds : undefined,
        topK,
        searchMode
      });
      setSearchHits(data.items || []);
      setSearchMeta({ total: data.total_chunks, mode: data.mode });
      message.success(`命中 ${data.items?.length || 0} 条`);
    } catch {
      message.error("检索失败");
    } finally {
      setAsking(false);
    }
  };

  const handleUploadFiles = async (fileList: FileList | File[] | null) => {
    if (!selectedKbId) {
      message.warning("请先在左侧选择具体知识库再上传");
      return;
    }
    if (!fileList?.length) return;
    setUploading(true);
    try {
      for (const file of Array.from(fileList)) {
        if (file.size > RAG_MAX_FILE_BYTES) {
          message.error(`${file.name} 超过 30MB 上限`);
          continue;
        }
        if (!RAG_ACCEPT.split(",").some((suffix) => file.name.toLowerCase().endsWith(suffix))) {
          message.error(`${file.name} 文件类型不受支持`);
          continue;
        }
        const doc = await uploadDocument(selectedKbId, file);
        message.success(`${doc.filename} v${doc.version ?? 1} · ${doc.chunk_count} chunks · ${doc.status}`);
      }
      refreshAll();
    } catch (error) {
      const detail = (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(detail || "上传失败，请使用 PDF / DOCX / XLSX / TXT / MD");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const openDetail = (id: string, chunkId?: string) => {
    setCitationChunk(chunkId);
    setDetailDocId(id);
    setDetailOpen(true);
  };

  const replayLog = (log: QueryLogItem) => {
    setQaTab("ask");
    setQuestion(log.question);
    void handleAsk(log.question);
  };

  useEffect(() => {
    if (deepLinkHandled.current) return;
    const from = searchParams.get("from");
    if (from !== "multi-agent") return;
    deepLinkHandled.current = true;
    const tab = searchParams.get("tab");
    const q = (searchParams.get("q") || "").trim();
    if (tab === "search") setQaTab("search");
    if (!q) {
      message.info("来自多 Agent 协同，可在此检索知识库");
      return;
    }
    setQuestion(q);
    if (tab !== "search") return;
    void (async () => {
      setAsking(true);
      try {
        const data = await searchRag({
          question: q,
          ...kbScope(),
          documentIds: docFilterIds.length ? docFilterIds : undefined,
          topK,
          searchMode
        });
        setSearchHits(data.items || []);
        setSearchMeta({ total: data.total_chunks, mode: data.mode });
        message.success(`多 Agent 协同：命中 ${data.items?.length || 0} 条`);
      } catch {
        message.error("检索失败");
      } finally {
        setAsking(false);
      }
    })();
  }, [docFilterIds, searchMode, searchParams, selectedKbId, topK, message]);

  return (
    <div className="space-y-4">
      <div className="flex items-end justify-between" data-coach="rag-page-title">
        <div>
          <Typography.Title level={3} className="!mb-1">
            AI 知识库 (RAG)
          </Typography.Title>
          <Typography.Text type="secondary">
            周生栋 · Hybrid Search · 引用溯源 · DeepSeek 总结 · 文档分块管理
          </Typography.Text>
        </div>
        <Space>
          <Tag color={stats?.llm_enabled ? "green" : "default"}>
            {stats?.llm_enabled ? `LLM · ${stats.llm_model}` : "LLM 未配置"}
          </Tag>
          <Tag color={stats?.embedding_semantic_enabled ? "blue" : "gold"}>
            {stats?.embedding_backend === "local_model"
              ? `本地语义向量 · ${(stats.embedding_model || "").split("/").pop()}`
              : stats?.embedding_backend === "api"
                ? `API 语义向量 · ${stats.embedding_model}`
                : "本地轻量向量"}
          </Tag>
          <Button icon={<ReloadOutlined />} onClick={refreshAll}>
            刷新
          </Button>
        </Space>
      </div>

      <Row gutter={[16, 16]}>
        {[
          { title: "知识库数量", value: stats?.knowledge_base_count ?? 0, hint: "按分类见左侧目录" },
          {
            title: "文档数量",
            value: stats?.document_count ?? 0,
            hint: `就绪 ${stats?.ready_documents ?? 0} · 失败 ${stats?.failed_documents ?? 0}`
          },
          {
            title: "索引分块",
            value: stats?.vector_count ?? 0,
            hint: `轻量实体 ${stats?.entity_nodes ?? 0} · 图谱覆盖 ${stats?.graphrag_progress ?? 0}%`
          },
          {
            title: "命中率",
            value: `${stats?.hit_rate ?? 0}%`,
            hint: `基于 ${stats?.query_count ?? 0} 次问答真实统计`
          }
        ].map((item) => (
          <Col xs={24} sm={12} lg={6} key={item.title}>
            <Card className="shadow-sm border-slate-100" styles={{ body: { padding: "16px 20px" } }}>
              <div className="text-slate-500 text-sm">{item.title}</div>
              <div className="text-2xl font-semibold mt-1 text-slate-800">{item.value}</div>
              <div className="text-xs text-slate-400 mt-2">{item.hint}</div>
            </Card>
          </Col>
        ))}
      </Row>

      {stats && !stats.embedding_semantic_enabled && (
        <Alert
          showIcon
          type="warning"
          title="当前使用本地轻量向量"
          description="Hybrid / BM25 可正常使用，但向量模式主要依赖词法相似度。配置 384 维 Embedding 模型并重新索引后可获得真正语义检索。"
        />
      )}

      {!!stats?.reindex_required && (
        <Alert
          showIcon
          type="info"
          title={`有 ${stats.reindex_required} 个文档需要升级向量`}
          description={`当前模型：${stats.embedding_model}。重新索引在后台执行，原文档不会丢失。`}
          action={
            <Button
              size="small"
              type="primary"
              loading={reindexingAll}
              onClick={async () => {
                setReindexingAll(true);
                try {
                  const result = await reindexAllDocuments();
                  message.success(`已将 ${result.queued} 个文档加入重建队列`);
                  refreshAll();
                } catch {
                  message.error("批量重新索引失败");
                } finally {
                  setReindexingAll(false);
                }
              }}
            >
              升级全部向量
            </Button>
          }
        />
      )}

      <Row gutter={[16, 16]} align="stretch">
        <Col xs={24} xl={5}>
          <Card
            title="知识库目录"
            size="small"
            className="h-full shadow-sm"
            extra={
              <Space><Sharing kbId={selectedKbId} /><Button data-coach="rag-create-kb" type="link" size="small" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
                新建
              </Button></Space>
            }
          >
            <Tree
              showIcon
              defaultExpandAll
              selectedKeys={[activeKbId]}
              treeData={treeData}
              onSelect={(keys) => {
                const key = String(keys[0] || "");
                if (!key || key.startsWith("cat:")) return;
                setActiveKbId(key as string | "all");
                setDocFilterIds([]);
              }}
            />
            {activeKb && (
              <div className="mt-4 pt-3 border-t border-slate-100 space-y-2">
                <Tag>{activeKb.category || "未分类"}</Tag>
                <Typography.Text strong className="block">
                  {activeKb.name}
                </Typography.Text>
                <div className="text-xs text-slate-400">{activeKb.description || "暂无描述"}</div>
                <Button
                  danger
                  size="small"
                  block
                  onClick={() => {
                    modal.confirm({
                      title: "删除知识库？",
                      content: "将删除其中全部文档与向量",
                      onOk: async () => {
                        await deleteKnowledgeBase(activeKb.id);
                        setActiveKbId("all");
                        refreshAll();
                        message.success("已删除");
                      }
                    });
                  }}
                >
                  删除当前知识库
                </Button>
              </div>
            )}
          </Card>
        </Col>

        <Col xs={24} xl={12}>
          <Card className="h-full shadow-sm" styles={{ body: { paddingTop: 8 } }} size="small">
            <Tabs
              activeKey={qaTab}
              onChange={setQaTab}
              items={[
                { key: "ask", label: "智能问答" },
                { key: "search", label: "高级检索" },
                { key: "history", label: "对话历史" }
              ]}
            />

            <div className="mb-3 flex flex-wrap gap-3 items-center">
              <span className="text-xs text-slate-500">检索模式</span>
              <Segmented
                size="small"
                value={searchMode}
                onChange={(v) => setSearchMode(v as SearchMode)}
                options={[
                  { label: "Hybrid", value: "hybrid" },
                  { label: "BM25", value: "bm25" },
                  { label: "向量", value: "vector" }
                ]}
              />
              <span className="text-xs text-slate-500 ml-2">TopK={topK}</span>
              <div className="w-28">
                <Slider min={3} max={12} value={topK} onChange={setTopK} />
              </div>
              <span className="text-xs text-slate-500 ml-2">回答模式</span>
              <Segmented
                size="small"
                value={responseFormat}
                onChange={(v) => setResponseFormat(v as "default" | "oa_policy")}
                options={[
                  { label: "通用问答", value: "default" },
                  { label: "OA 制度", value: "oa_policy" }
                ]}
              />
              {selectedKbId && (
                <Select
                  mode="multiple"
                  allowClear
                  placeholder="限定文档（可选）"
                  className="rag-document-filter w-[240px] max-w-full"
                  size="small"
                  value={docFilterIds}
                  onChange={setDocFilterIds}
                  options={docs.map((d) => ({ value: d.id, label: d.filename }))}
                  maxTagCount={0}
                  maxTagPlaceholder={(omitted) => `已选 ${omitted.length} 份文档`}
                />
              )}
            </div>

            {qaTab === "ask" && (
              <div className="flex flex-col" style={{ minHeight: 520 }}>
                <div data-coach="rag-results" className="flex-1 overflow-y-auto space-y-4 pr-1" style={{ maxHeight: 400 }}>
                  {messages.map((m) => (
                    <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                      <div
                        className={`max-w-[94%] rounded-2xl px-4 py-3 text-sm leading-6 ${
                          m.role === "user"
                            ? "bg-blue-600 text-white"
                            : "bg-slate-50 border border-slate-100 text-slate-700"
                        }`}
                      >
                        <div className="whitespace-pre-wrap">{m.content}</div>
                        {m.structured && (
                          <div className="mt-3 rounded-lg border border-amber-100 bg-amber-50/80 px-3 py-2 text-xs text-slate-700">
                            <div className="font-medium text-amber-800 mb-1">OA 审批建议</div>
                            {m.structured.recommendation && (
                              <div>建议：{m.structured.recommendation}</div>
                            )}
                            {m.structured.confidence != null && (
                              <div className="text-slate-500">置信度：{m.structured.confidence}</div>
                            )}
                            {!!m.structured.relevant_clauses?.length && (
                              <ul className="mt-1 list-disc pl-4 text-slate-600">
                                {m.structured.relevant_clauses.slice(0, 3).map((c, i) => (
                                  <li key={i}>{c}</li>
                                ))}
                              </ul>
                            )}
                          </div>
                        )}
                        {m.meta && (
                          <div className="mt-2 flex flex-wrap gap-1">
                            {m.meta.search_mode && <Tag>{m.meta.search_mode}</Tag>}
                            {m.meta.confidence && m.meta.confidence !== "none" && (
                              <Tag color={m.meta.confidence === "high" ? "green" : m.meta.confidence === "medium" ? "blue" : "orange"}>
                                {m.meta.confidence === "high" ? "高置信" : m.meta.confidence === "medium" ? "中置信" : "低置信"}
                              </Tag>
                            )}
                            {m.meta.latency_ms != null && <Tag color="purple">{m.meta.latency_ms} ms</Tag>}
                            {m.meta.llm_enabled && <Tag color="green">LLM</Tag>}
                          </div>
                        )}
                        {!!m.citations?.length && (
                          <div className="mt-3 pt-3 border-t border-slate-200">
                            <div className="text-xs font-medium text-slate-500 mb-2">引用来源</div>
                            <div className="space-y-2">
                              {m.citations.map((c) => (
                                <div
                                  key={c.chunk_id}
                                  className="flex gap-2 items-start bg-white rounded-lg px-3 py-2 border border-slate-100"
                                >
                                  <span className="mt-0.5">{fileIcon(c.filename)}</span>
                                  <div className="min-w-0 flex-1">
                                    <div className="text-xs font-medium truncate">
                                      [{c.rank}] {c.filename}
                                    </div>
                                    <div className="text-[11px] text-slate-400">
                                      {c.location || `chunk #${c.chunk_index}`} · hybrid {(c.score * 100).toFixed(1)}%
                                      {c.bm25_score != null && ` · bm25 ${c.bm25_score}`}
                                      {c.vector_score != null && ` · vec ${(c.vector_score * 100).toFixed(1)}%`}
                                    </div>
                                    <div className="text-xs text-slate-500 line-clamp-2 mt-1">{c.snippet}</div>
                                    <Button
                                      type="link"
                                      size="small"
                                      className="!px-0"
                                      onClick={() => openDetail(c.document_id, c.chunk_id)}
                                    >
                                      查看文档分块
                                    </Button>
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                        {!!m.suggestions?.length && (
                          <div className="mt-3 flex flex-wrap gap-2">
                            {m.suggestions.map((s) => (
                              <Button key={s} size="small" onClick={() => void handleAsk(s)}>
                                {s}
                              </Button>
                            ))}
                          </div>
                        )}
                        {m.role === "assistant" && m.meta?.queryLogId && (
                          <div className="mt-2 flex items-center gap-1 text-xs text-slate-400">
                            <span>回答有帮助吗？</span>
                            <Button
                              type="text"
                              size="small"
                              icon={<LikeOutlined />}
                              className={m.meta.feedback === 1 ? "!text-emerald-600" : ""}
                              onClick={() => void handleFeedback(m.id, m.meta!.queryLogId!, 1)}
                            />
                            <Button
                              type="text"
                              size="small"
                              icon={<DislikeOutlined />}
                              className={m.meta.feedback === -1 ? "!text-red-500" : ""}
                              onClick={() => void handleFeedback(m.id, m.meta!.queryLogId!, -1)}
                            />
                          </div>
                        )}
                      </div>
                    </div>
                  ))}
                  {asking && <div className="text-slate-400 text-sm px-2">正在检索并生成回答…</div>}
                </div>

                <div className="mt-3 border border-slate-200 rounded-xl p-2 bg-white" data-coach="rag-ask">
                  <Input.TextArea
                    variant="borderless"
                    autoSize={{ minRows: 2, maxRows: 4 }}
                    placeholder="请输入问题，例如：差旅报销标准和审批流程是什么？"
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    onPressEnter={(e) => {
                      if (!e.shiftKey) {
                        e.preventDefault();
                        void handleAsk();
                      }
                    }}
                  />
                  <div className="flex justify-between items-center px-1 pb-1">
                    <Typography.Text type="secondary" className="text-xs">
                      {selectedKbId ? `范围：${activeKb?.name}` : "范围：全部知识库"}
                      {docFilterIds.length ? ` · 已限定 ${docFilterIds.length} 个文档` : ""}
                    </Typography.Text>
                    {asking ? (
                      <Button danger icon={<StopOutlined />} onClick={() => queryAbortRef.current?.abort()}>
                        停止
                      </Button>
                    ) : (
                      <Button type="primary" icon={<SendOutlined />} onClick={() => void handleAsk()}>
                        发送
                      </Button>
                    )}
                  </div>
                </div>
              </div>
            )}

            {qaTab === "search" && (
              <div className="space-y-3" style={{ minHeight: 520 }}>
                <Space.Compact className="w-full">
                  <Input
                    prefix={<SearchOutlined />}
                    placeholder="输入关键词，只检索不生成答案"
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    onPressEnter={() => void handleAdvancedSearch()}
                  />
                  <Button type="primary" loading={asking} onClick={() => void handleAdvancedSearch()}>
                    检索
                  </Button>
                </Space.Compact>
                <div className="text-xs text-slate-400">
                  模式 {searchMeta.mode || searchMode}
                  {searchMeta.total != null ? ` · 语料分块 ${searchMeta.total}` : ""} · 命中 {searchHits.length}
                </div>
                {searchHits.length === 0 ? (
                  <Empty description="执行高级检索后显示命中片段" />
                ) : (
                  <div className="space-y-2 max-h-[420px] overflow-y-auto">
                    {searchHits.map((hit) => (
                      <Card key={hit.chunk_id} size="small" className="bg-slate-50">
                        <div className="flex justify-between gap-2">
                          <div className="font-medium text-sm">
                            [{hit.rank}] {hit.filename}
                            {hit.page ? ` · 第${hit.page}页` : ""}
                            {hit.sheet ? ` · ${hit.sheet}` : ""}
                            {!hit.page && !hit.sheet ? ` · chunk #${hit.chunk_index}` : ""}
                          </div>
                          <Space size={4}>
                            <Tag color="blue">H {(hit.score * 100).toFixed(1)}%</Tag>
                            {hit.bm25_score != null && <Tag>BM25 {hit.bm25_score}</Tag>}
                            {hit.vector_score != null && <Tag>Vec {(hit.vector_score * 100).toFixed(1)}%</Tag>}
                          </Space>
                        </div>
                        <Typography.Paragraph className="text-xs text-slate-600 mt-2 !mb-2 whitespace-pre-wrap">
                          {hit.content || hit.snippet}
                        </Typography.Paragraph>
                        <Button size="small" type="link" icon={<EyeOutlined />} onClick={() => openDetail(hit.document_id)}>
                          文档详情
                        </Button>
                        <Button
                          size="small"
                          type="link"
                          onClick={() => {
                            setQaTab("ask");
                            void handleAsk(`请基于这段资料回答：${hit.snippet.slice(0, 80)}`);
                          }}
                        >
                          据此提问
                        </Button>
                      </Card>
                    ))}
                  </div>
                )}
              </div>
            )}

            {qaTab === "history" && (
              <div className="space-y-2" style={{ minHeight: 520 }}>
                {(logsQuery.data || []).length === 0 ? (
                  <Empty description="暂无问答日志" />
                ) : (
                  <Table
                    size="small"
                    rowKey="id"
                    loading={logsQuery.isLoading}
                    pagination={{ pageSize: 8 }}
                    dataSource={logsQuery.data}
                    columns={[
                      {
                        title: "问题",
                        dataIndex: "question",
                        ellipsis: true,
                        render: (v: string, row: QueryLogItem) => (
                          <Button type="link" className="!px-0" onClick={() => replayLog(row)}>
                            {v}
                          </Button>
                        )
                      },
                      {
                        title: "命中",
                        dataIndex: "hit",
                        width: 70,
                        render: (hit: boolean) => (
                          <Tag color={hit ? "green" : "default"}>{hit ? "是" : "否"}</Tag>
                        )
                      },
                      { title: "模式", dataIndex: "mode", width: 120, ellipsis: true },
                      { title: "耗时", dataIndex: "latency_ms", width: 80, render: (v: number) => `${v}ms` }
                    ]}
                  />
                )}
              </div>
            )}
          </Card>
        </Col>

        <Col xs={24} xl={7}>
          <div className="space-y-4">
            <Card data-coach="rag-documents"
              title="文档管理"
              size="small"
              className="shadow-sm"
              extra={
                <Space>
                  <Button
                    data-coach="rag-upload"
                    type="primary"
                    size="small"
                    icon={<UploadOutlined />}
                    loading={uploading}
                    onClick={() => {
                      if (!selectedKbId) {
                        message.warning("请先选择具体知识库");
                        return;
                      }
                      fileInputRef.current?.click();
                    }}
                  >
                    上传
                  </Button>
                  <Button size="small" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
                    新建库
                  </Button>
                </Space>
              }
            >
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept={RAG_ACCEPT}
                className="hidden"
                onChange={(e) => void handleUploadFiles(e.target.files)}
              />
              {!selectedKbId ? (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="选择知识库后查看文档" />
              ) : docs.length === 0 ? (
                <Upload.Dragger
                  multiple
                  showUploadList={false}
                  beforeUpload={(file) => {
                    void handleUploadFiles([file]);
                    return Upload.LIST_IGNORE;
                  }}
                  accept={RAG_ACCEPT}
                >
                  <p className="text-slate-500 text-sm">拖拽上传，支持 PDF / DOCX / XLSX / TXT / MD / CSV，单文件最大 30MB</p>
                </Upload.Dragger>
              ) : (
                <div className="space-y-2 max-h-52 overflow-y-auto">
                  <div className="text-xs text-slate-400 mb-1">最近上传 · 点击查看分块</div>
                  {docs.map((d) => {
                    const st = statusLabel(d.status);
                    return (
                      <div
                        key={d.id}
                        className="flex items-center gap-2 rounded-lg border border-slate-100 px-2 py-2 hover:bg-slate-50 cursor-pointer"
                        onClick={() => openDetail(d.id)}
                      >
                        {fileIcon(d.filename)}
                        <div className="min-w-0 flex-1">
                          <div className="text-xs font-medium truncate">{d.filename}</div>
                          {d.status === "processing" && <div className="text-xs text-blue-600">{d.stage || "处理中"}</div>}
                          {d.error_message && <div className="text-xs text-red-600">{d.error_message}</div>}
                          <div className="text-[11px] text-slate-400">
                            v{d.version ?? 1} · {d.chunk_count} chunks · {d.created_at?.slice(0, 16) || ""}
                          </div>
                        </div>
                        <Tag color={st.color}>{st.text}</Tag>
                        {d.status === "failed" && (
                          <Button
                            type="link"
                            size="small"
                            onClick={(e) => {
                              e.stopPropagation();
                              void (async () => {
                                await retryDocument(d.id);
                                refreshAll();
                                message.success("已重新解析");
                              })();
                            }}
                          >
                            重试
                          </Button>
                        )}
                        {d.status === "ready" && (
                          <Button
                            type="link"
                            size="small"
                            onClick={(e) => {
                              e.stopPropagation();
                              void (async () => {
                                await reindexDocument(d.id);
                                refreshAll();
                                message.success("已重建索引");
                              })();
                            }}
                          >
                            重建
                          </Button>
                        )}
                        <Button
                          type="text"
                          size="small"
                          danger
                          onClick={(e) => {
                            e.stopPropagation();
                            modal.confirm({
                              title: "删除文档？",
                              onOk: async () => {
                                await deleteDocument(d.id);
                                refreshAll();
                                message.success("已删除");
                              }
                            });
                          }}
                        >
                          删
                        </Button>
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>

            <Card title="处理状态" size="small" className="shadow-sm">
              <div className="space-y-3">
                <div>
                  <div className="flex justify-between text-xs mb-1">
                    <span>文档解析</span>
                    <span>{stats?.parse_progress ?? 0}%</span>
                  </div>
                  <Progress percent={stats?.parse_progress ?? 0} size="small" showInfo={false} />
                </div>
                <div>
                  <div className="flex justify-between text-xs mb-1">
                    <span>Embedding</span>
                    <span>{stats?.embed_progress ?? 0}%</span>
                  </div>
                  <Progress percent={stats?.embed_progress ?? 0} size="small" showInfo={false} status="active" />
                </div>
                <div>
                  <div className="flex justify-between text-xs mb-1">
                    <span>索引覆盖</span>
                    <span>{stats?.index_coverage ?? 0}%</span>
                  </div>
                  <Progress percent={Number(stats?.index_coverage ?? 0)} size="small" showInfo={false} strokeColor="#7c3aed" />
                </div>
              </div>
            </Card>

            <Card title="Chunk 统计" size="small" className="shadow-sm">
              <Row gutter={8}>
                <Col span={8}>
                  <div className="text-xs text-slate-400">总分块</div>
                  <div className="text-lg font-semibold">{stats?.vector_count ?? 0}</div>
                </Col>
                <Col span={8}>
                  <div className="text-xs text-slate-400">平均长度</div>
                  <div className="text-lg font-semibold">{stats?.avg_chunk_length ?? 0}</div>
                </Col>
                <Col span={8}>
                  <div className="text-xs text-slate-400">命中率</div>
                  <div className="text-lg font-semibold">{stats?.hit_rate ?? 0}%</div>
                </Col>
              </Row>
            </Card>

            <Card title="引用来源分布" size="small" className="shadow-sm">
              {citationPieOption.series[0].data.length ? (
                <ReactECharts style={{ height: 200 }} option={citationPieOption} />
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="问答后显示真实引用分布" />
              )}
            </Card>
          </div>
        </Col>
      </Row>

      <Modal
        title="新建知识库"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => {
          if (!newKbName.trim()) {
            message.warning("请输入名称");
            return;
          }
          createKbMutation.mutate();
        }}
        confirmLoading={createKbMutation.isPending}
        okText="创建"
      >
        <div className="space-y-3 pt-2">
          <div>
            <div className="text-sm mb-1">名称</div>
            <Input placeholder="例如：人事制度" value={newKbName} onChange={(e) => setNewKbName(e.target.value)} />
          </div>
          <div>
            <div className="text-sm mb-1">分类</div>
            <Select
              className="w-full"
              value={newKbCategory}
              onChange={setNewKbCategory}
              options={CATEGORIES.map((c) => ({ value: c, label: c }))}
            />
          </div>
          <div>
            <div className="text-sm mb-1">描述</div>
            <Input.TextArea rows={3} placeholder="可选" value={newKbDesc} onChange={(e) => setNewKbDesc(e.target.value)} />
          </div>
        </div>
      </Modal>

      <Drawer
        title={detailQuery.data?.filename || "文档详情"}
        size="large"
        open={detailOpen}
        onClose={() => setDetailOpen(false)}
      >
        {detailQuery.isLoading ? (
          <div>加载中…</div>
        ) : !detailQuery.data ? (
          <Empty />
        ) : (
          <div className="space-y-3">
            <Space wrap>
              <Tag color={statusLabel(detailQuery.data.status).color}>{statusLabel(detailQuery.data.status).text}</Tag>
              <Tag>{detailQuery.data.chunk_total} 个分块</Tag>
              <Tag>{detailQuery.data.mime_type}</Tag>
            </Space>
            <div className="text-xs text-slate-400">file_id: {detailQuery.data.file_id}</div>
            <div className="space-y-2 max-h-[70vh] overflow-y-auto">
              {[...detailQuery.data.chunks].sort((a, b) => Number(b.id === citationChunk) - Number(a.id === citationChunk)).map((c) => (
                <Card key={c.id} size="small" title={`Chunk #${c.chunk_index}`} extra={`${c.token_count} tokens`}>
                  <Typography.Paragraph className="text-xs whitespace-pre-wrap !mb-0">{c.content}</Typography.Paragraph>
                </Card>
              ))}
            </div>
          </div>
        )}
      </Drawer>
    </div>
  );
}
