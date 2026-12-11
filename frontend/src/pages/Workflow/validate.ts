import type { Edge, Node } from "@xyflow/react";
import type { WorkflowDefinition, WorkflowNodeData, WorkflowNodeType } from "./types";

export interface ValidationIssue {
  level: "error" | "warning";
  message: string;
  nodeId?: string;
}

export interface ValidationResult {
  ok: boolean;
  errors: ValidationIssue[];
  warnings: ValidationIssue[];
}

function nodeTypeOf(node: Node<WorkflowNodeData>): WorkflowNodeType | string {
  return node.data?.nodeType || "unknown";
}

export function validateWorkflowGraph(
  nodes: Node<WorkflowNodeData>[],
  edges: Edge[],
  name?: string
): ValidationResult {
  const errors: ValidationIssue[] = [];
  const warnings: ValidationIssue[] = [];

  if (!name?.trim()) {
    warnings.push({ level: "warning", message: "流程名称为空，建议填写名称" });
  }

  if (nodes.length === 0) {
    errors.push({ level: "error", message: "画布没有节点，无法保存或运行" });
    return { ok: false, errors, warnings };
  }

  const idSet = new Set(nodes.map((n) => n.id));
  const targets = new Set(edges.map((e) => e.target));
  const sources = new Set(edges.map((e) => e.source));

  for (const edge of edges) {
    if (!idSet.has(edge.source) || !idSet.has(edge.target)) {
      errors.push({
        level: "error",
        message: `存在无效连线：${edge.source} → ${edge.target}`
      });
    }
    if (edge.source === edge.target) {
      errors.push({
        level: "error",
        message: `节点「${edge.source}」存在自环连线`,
        nodeId: edge.source
      });
    }
  }

  const starts = nodes.filter((n) => !targets.has(n.id));
  const triggers = nodes.filter((n) => nodeTypeOf(n) === "trigger");

  if (triggers.length === 0) {
    errors.push({ level: "error", message: "缺少触发器节点，流程没有明确起点" });
  } else if (triggers.length > 1) {
    warnings.push({
      level: "warning",
      message: `存在 ${triggers.length} 个触发器，运行时通常只从一个起点开始`
    });
  }

  if (starts.length === 0) {
    errors.push({ level: "error", message: "所有节点都有入边，可能形成环，缺少起点" });
  }

  const ends = nodes.filter((n) => !sources.has(n.id));
  if (ends.length === 0) {
    warnings.push({ level: "warning", message: "没有终点节点（所有节点都有出边），请确认是否成环" });
  }

  for (const node of nodes) {
    const outs = edges.filter((e) => e.source === node.id);
    const type = nodeTypeOf(node);

    if (!node.data?.label?.trim()) {
      warnings.push({
        level: "warning",
        message: `节点 ${node.id} 名称为空`,
        nodeId: node.id
      });
    }

    if (type === "human_review" || type === "condition") {
      if (outs.length < 2) {
        warnings.push({
          level: "warning",
          message: `「${node.data.label}」建议至少两条出边（如通过/驳回）`,
          nodeId: node.id
        });
      } else {
        const unlabeled = outs.filter((e) => !String(e.label ?? "").trim());
        if (unlabeled.length > 0) {
          errors.push({
            level: "error",
            message: `「${node.data.label}」的分支出边需要填写标签（如「通过」「驳回」）`,
            nodeId: node.id
          });
        }
      }
    }

    if (outs.length > 1 && type !== "human_review" && type !== "condition") {
      const unlabeled = outs.filter((e) => !String(e.label ?? "").trim());
      if (unlabeled.length === outs.length) {
        warnings.push({
          level: "warning",
          message: `「${node.data.label}」有多条无标签出边，运行时将默认走第一条`,
          nodeId: node.id
        });
      }
    }

    // 孤立节点（无入无出，且不是唯一触发器）
    if (!targets.has(node.id) && !sources.has(node.id) && nodes.length > 1) {
      warnings.push({
        level: "warning",
        message: `「${node.data.label}」未接入流程（无连线）`,
        nodeId: node.id
      });
    }
  }

  return {
    ok: errors.length === 0,
    errors,
    warnings
  };
}

export function definitionFromGraph(
  name: string,
  nodes: Node<WorkflowNodeData>[],
  edges: Edge[]
): WorkflowDefinition {
  return {
    name: name.trim() || "未命名流程",
    nodes: nodes.map((node) => ({
      id: node.id,
      type: node.data.nodeType,
      position: node.position,
      data: {
        label: node.data.label,
        nodeType: node.data.nodeType,
        description: node.data.description,
        config: node.data.config
      }
    })),
    edges: edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      label: typeof edge.label === "string" ? edge.label : undefined
    }))
  };
}

export function parseWorkflowJson(raw: unknown): WorkflowDefinition {
  if (!raw || typeof raw !== "object") {
    throw new Error("JSON 根对象无效");
  }
  const obj = raw as Record<string, unknown>;
  const name = String(obj.name ?? "导入的流程");
  const nodes = obj.nodes;
  const edges = obj.edges;

  if (!Array.isArray(nodes) || !Array.isArray(edges)) {
    throw new Error("缺少 nodes 或 edges 数组");
  }

  const parsedNodes = nodes.map((item, index) => {
    if (!item || typeof item !== "object") {
      throw new Error(`nodes[${index}] 格式错误`);
    }
    const node = item as Record<string, unknown>;
    const data = (node.data as Record<string, unknown>) || {};
    const id = String(node.id ?? `node_${index}`);
    const nodeType = String(data.nodeType ?? node.type ?? "trigger") as WorkflowNodeType;
    const position = (node.position as { x: number; y: number }) || { x: 0, y: index * 100 };
    return {
      id,
      type: nodeType,
      position: {
        x: Number(position.x) || 0,
        y: Number(position.y) || 0
      },
      data: {
        label: String(data.label ?? id),
        nodeType,
        description: data.description ? String(data.description) : undefined,
        config:
          data.config && typeof data.config === "object"
            ? (data.config as WorkflowNodeData["config"])
            : {}
      }
    };
  });

  const parsedEdges = edges.map((item, index) => {
    if (!item || typeof item !== "object") {
      throw new Error(`edges[${index}] 格式错误`);
    }
    const edge = item as Record<string, unknown>;
    return {
      id: String(edge.id ?? `e_${index}`),
      source: String(edge.source ?? ""),
      target: String(edge.target ?? ""),
      label: edge.label != null ? String(edge.label) : undefined
    };
  });

  if (parsedNodes.length === 0) {
    throw new Error("导入的流程没有节点");
  }

  return { name, nodes: parsedNodes, edges: parsedEdges };
}
