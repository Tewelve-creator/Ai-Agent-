import type { Edge, Node } from "@xyflow/react";
import type { NodeLibraryItem, WorkflowNodeData } from "./types";

export const NODE_LIBRARY: NodeLibraryItem[] = [
  { type: "trigger", label: "触发器", description: "流程启动条件", group: "basic", color: "#2563eb" },
  { type: "condition", label: "条件分支", description: "按结果分流", group: "basic", color: "#7c3aed" },
  { type: "delay", label: "延时等待", description: "等待一段时间", group: "basic", color: "#64748b" },
  { type: "email_recognize", label: "邮件识别", description: "提取正文与附件", group: "ai", color: "#0891b2" },
  { type: "rag_search", label: "RAG 检索", description: "检索知识库", group: "ai", color: "#059669" },
  { type: "rag_optimize", label: "RAG 优化", description: "重排与精炼", group: "ai", color: "#0d9488" },
  { type: "ai_generate", label: "AI 生成", description: "生成回复内容", group: "ai", color: "#d97706" },
  { type: "human_review", label: "人工审核", description: "人工确认后继续", group: "action", color: "#dc2626" },
  { type: "auto_send", label: "自动发送", description: "自动发出邮件", group: "action", color: "#16a34a" },
  { type: "archive", label: "归档", description: "归档并结束", group: "action", color: "#475569" }
];

export const NODE_COLOR_MAP = Object.fromEntries(
  NODE_LIBRARY.map((item) => [item.type, item.color])
) as Record<string, string>;

export const initialNodes: Node<WorkflowNodeData>[] = [
  {
    id: "n1",
    type: "workflow",
    position: { x: 280, y: 0 },
    data: {
      label: "新邮件到达",
      nodeType: "trigger",
      description: "监听收件箱新邮件事件",
      config: { source: "inbox" }
    }
  },
  {
    id: "n2",
    type: "workflow",
    position: { x: 280, y: 110 },
    data: {
      label: "邮件识别",
      nodeType: "email_recognize",
      description: "提取主题、正文与附件",
      config: { extract_attachments: true }
    }
  },
  {
    id: "n3",
    type: "workflow",
    position: { x: 280, y: 220 },
    data: {
      label: "RAG 检索",
      nodeType: "rag_search",
      description: "检索相关知识条目",
      config: { top_k: 5, kb_scope: "default", score_threshold: 0.6 }
    }
  },
  {
    id: "n4",
    type: "workflow",
    position: { x: 280, y: 330 },
    data: {
      label: "AI 生成回复",
      nodeType: "ai_generate",
      description: "根据检索结果生成草稿",
      config: { tone: "professional" }
    }
  },
  {
    id: "n5",
    type: "workflow",
    position: { x: 280, y: 440 },
    data: {
      label: "人工审核",
      nodeType: "human_review",
      description: "人工审核与修改邮件回复内容",
      config: {
        timeout_hours: 24,
        timeout_unit: "hours",
        require_reason: true,
        reviewer_mode: "fixed",
        reviewers: ["张三", "李四"],
        on_timeout: "reject"
      }
    }
  },
  {
    id: "n6",
    type: "workflow",
    position: { x: 80, y: 560 },
    data: {
      label: "自动发送",
      nodeType: "auto_send",
      description: "审核通过后自动发送",
      config: {}
    }
  },
  {
    id: "n7",
    type: "workflow",
    position: { x: 480, y: 560 },
    data: {
      label: "归档",
      nodeType: "archive",
      description: "驳回后归档记录",
      config: {}
    }
  }
];

export const initialEdges: Edge[] = [
  { id: "e1-2", source: "n1", target: "n2" },
  { id: "e2-3", source: "n2", target: "n3" },
  { id: "e3-4", source: "n3", target: "n4" },
  { id: "e4-5", source: "n4", target: "n5" },
  { id: "e5-6", source: "n5", target: "n6", label: "通过", style: { stroke: "#16a34a" }, labelStyle: { fill: "#16a34a" } },
  { id: "e5-7", source: "n5", target: "n7", label: "驳回", style: { stroke: "#dc2626" }, labelStyle: { fill: "#dc2626" } }
];
