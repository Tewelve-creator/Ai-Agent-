import type { Edge, Node } from "@xyflow/react";
import { initialEdges, initialNodes } from "./constants";
import type { WorkflowNodeData } from "./types";

export type TemplateBadge = "recommended" | "verified" | "compliance";

export interface WorkflowTemplate {
  id: string;
  name: string;
  scenario: string;
  badge: TemplateBadge;
  statusLabel: string;
  chain: string[];
  prerequisites: string[];
  nodes: Node<WorkflowNodeData>[];
  edges: Edge[];
}

const approveEdge = (id: string, source: string, target: string): Edge => ({
  id,
  source,
  target,
  label: "通过",
  style: { stroke: "#16a34a" },
  labelStyle: { fill: "#16a34a" }
});

const rejectEdge = (id: string, source: string, target: string): Edge => ({
  id,
  source,
  target,
  label: "驳回",
  style: { stroke: "#dc2626" },
  labelStyle: { fill: "#dc2626" }
});

/** 1. 智能邮件处理 — 与默认画布一致，推荐入门 */
const smartEmailTemplate: WorkflowTemplate = {
  id: "smart-email",
  name: "智能邮件处理流程",
  scenario: "客户来信自动识别 → 查知识库 → AI 起草 → 人工审核后发送或归档",
  badge: "recommended",
  statusLabel: "推荐入门 · 已验证可跑",
  chain: ["触发", "邮件识别", "RAG 检索", "AI 生成", "人工审核", "发送/归档"],
  prerequisites: [
    "登录账号对应邮箱收件箱有邮件，或运行时填写邮件 ID",
    "RAG 节点可按默认知识库检索；无命中时流程仍可继续",
    "审核暂停后草稿会写入邮件草稿箱，可在工作流通过/驳回"
  ],
  nodes: initialNodes,
  edges: initialEdges
};

/** 2. 定价/产品咨询回复 — RAG 预填产品报价范围 */
const pricingInquiryTemplate: WorkflowTemplate = {
  id: "pricing-inquiry",
  name: "定价/产品咨询回复",
  scenario: "询价、席位套餐、产品 FAQ 类邮件：优先检索产品报价知识库后再生成回复",
  badge: "verified",
  statusLabel: "销售测试 · 已验证可跑",
  chain: ["触发", "邮件识别", "报价 RAG", "RAG 优化", "AI 生成", "人工审核", "发送/归档"],
  prerequisites: [
    "先运行 backend/scripts/seed_pricing_kb.py 写入「产品报价FAQ」知识库",
    "RAG 使用 kb_scope=pricing；也可在节点配置里填具体 knowledge_base_id",
    "运行前建议在收件箱放一封询价邮件，或手动填邮件 ID"
  ],
  nodes: [
    {
      id: "n1",
      type: "workflow",
      position: { x: 280, y: 0 },
      data: {
        label: "询价邮件到达",
        nodeType: "trigger",
        description: "监听收件箱新邮件",
        config: { source: "inbox", unread_only: true }
      }
    },
    {
      id: "n2",
      type: "workflow",
      position: { x: 280, y: 110 },
      data: {
        label: "邮件识别",
        nodeType: "email_recognize",
        description: "提取询价诉求与附件",
        config: { extract_attachments: true }
      }
    },
    {
      id: "n3",
      type: "workflow",
      position: { x: 280, y: 220 },
      data: {
        label: "产品报价检索",
        nodeType: "rag_search",
        description: "检索产品报价 / FAQ 知识库",
        config: {
          top_k: 8,
          kb_scope: "pricing",
          score_threshold: 0.5,
          search_mode: "hybrid"
        }
      }
    },
    {
      id: "n4",
      type: "workflow",
      position: { x: 280, y: 330 },
      data: {
        label: "检索结果精炼",
        nodeType: "rag_optimize",
        description: "按相关度重排并保留高分片段",
        config: { keep: 5, rerank: "relevance" }
      }
    },
    {
      id: "n5",
      type: "workflow",
      position: { x: 280, y: 440 },
      data: {
        label: "AI 生成报价回复",
        nodeType: "ai_generate",
        description: "结合报价知识生成正式回复草稿",
        config: { tone: "professional" }
      }
    },
    {
      id: "n6",
      type: "workflow",
      position: { x: 280, y: 550 },
      data: {
        label: "商务审核",
        nodeType: "human_review",
        description: "核对价格与承诺后再外发",
        config: {
          timeout_hours: 24,
          timeout_unit: "hours",
          require_reason: true,
          reviewer_mode: "fixed",
          reviewers: ["商务负责人"],
          on_timeout: "reject"
        }
      }
    },
    {
      id: "n7",
      type: "workflow",
      position: { x: 80, y: 670 },
      data: {
        label: "自动发送",
        nodeType: "auto_send",
        description: "审核通过后写入发件箱",
        config: {}
      }
    },
    {
      id: "n8",
      type: "workflow",
      position: { x: 480, y: 670 },
      data: {
        label: "归档",
        nodeType: "archive",
        description: "驳回后归档原邮件",
        config: {}
      }
    }
  ],
  edges: [
    { id: "e1-2", source: "n1", target: "n2" },
    { id: "e2-3", source: "n2", target: "n3" },
    { id: "e3-4", source: "n3", target: "n4" },
    { id: "e4-5", source: "n4", target: "n5" },
    { id: "e5-6", source: "n5", target: "n6" },
    approveEdge("e6-7", "n6", "n7"),
    rejectEdge("e6-8", "n6", "n8")
  ]
};

/** 3. 对外回复合规审核 — 必须人工审核，不自动外发 */
const complianceReviewTemplate: WorkflowTemplate = {
  id: "compliance-review",
  name: "对外回复合规审核",
  scenario: "制度/合规相关对外回复：强制人工审核，通过后仅留痕，不自动发送",
  badge: "compliance",
  statusLabel: "合规版 · 不自动外发",
  chain: ["触发", "邮件识别", "制度 RAG", "AI 生成", "强制人工审核", "通过留痕/驳回归档"],
  prerequisites: [
    "适合制度咨询、对外承诺类邮件，强调人机协同而非全自动",
    "RAG 使用制度规范库（kb_scope=policy）",
    "审核通过只做留痕归档，需人工在邮件模块确认后再发送"
  ],
  nodes: [
    {
      id: "n1",
      type: "workflow",
      position: { x: 280, y: 0 },
      data: {
        label: "待回复邮件",
        nodeType: "trigger",
        description: "监听收件箱",
        config: { source: "inbox", unread_only: true }
      }
    },
    {
      id: "n2",
      type: "workflow",
      position: { x: 280, y: 110 },
      data: {
        label: "邮件识别",
        nodeType: "email_recognize",
        description: "提取正文与诉求",
        config: { extract_attachments: true }
      }
    },
    {
      id: "n3",
      type: "workflow",
      position: { x: 280, y: 220 },
      data: {
        label: "制度规范检索",
        nodeType: "rag_search",
        description: "检索制度 / 政策知识库",
        config: {
          top_k: 5,
          kb_scope: "policy",
          score_threshold: 0.6,
          search_mode: "hybrid"
        }
      }
    },
    {
      id: "n4",
      type: "workflow",
      position: { x: 280, y: 330 },
      data: {
        label: "AI 生成回复草稿",
        nodeType: "ai_generate",
        description: "生成待审核正式回复",
        config: { tone: "professional" }
      }
    },
    {
      id: "n5",
      type: "workflow",
      position: { x: 280, y: 440 },
      data: {
        label: "强制人工审核",
        nodeType: "human_review",
        description: "必须填写意见；通过后不自动外发",
        config: {
          timeout_hours: 48,
          timeout_unit: "hours",
          require_reason: true,
          reviewer_mode: "fixed",
          reviewers: ["合规负责人", "业务负责人"],
          on_timeout: "reject"
        }
      }
    },
    {
      id: "n6",
      type: "workflow",
      position: { x: 80, y: 560 },
      data: {
        label: "审核通过留痕",
        nodeType: "archive",
        description: "通过后归档留痕，草稿保留待人工发送",
        config: {}
      }
    },
    {
      id: "n7",
      type: "workflow",
      position: { x: 480, y: 560 },
      data: {
        label: "驳回归档",
        nodeType: "archive",
        description: "驳回原因必填后归档",
        config: {}
      }
    }
  ],
  edges: [
    { id: "e1-2", source: "n1", target: "n2" },
    { id: "e2-3", source: "n2", target: "n3" },
    { id: "e3-4", source: "n3", target: "n4" },
    { id: "e4-5", source: "n4", target: "n5" },
    approveEdge("e5-6", "n5", "n6"),
    rejectEdge("e5-7", "n5", "n7")
  ]
};

export const WORKFLOW_TEMPLATES: WorkflowTemplate[] = [
  smartEmailTemplate,
  pricingInquiryTemplate,
  complianceReviewTemplate
];

export function cloneTemplateGraph(template: WorkflowTemplate): {
  nodes: Node<WorkflowNodeData>[];
  edges: Edge[];
} {
  return {
    nodes: structuredClone(template.nodes),
    edges: structuredClone(template.edges)
  };
}
