export type WorkflowNodeType =
  | "trigger"
  | "condition"
  | "delay"
  | "email_recognize"
  | "rag_search"
  | "rag_optimize"
  | "ai_generate"
  | "human_review"
  | "auto_send"
  | "archive";

export interface WorkflowNodeConfig {
  [key: string]: string | number | boolean | string[] | undefined;
}

export interface WorkflowNodeData extends Record<string, unknown> {
  label: string;
  nodeType: WorkflowNodeType;
  description?: string;
  config?: WorkflowNodeConfig;
  /** 运行时高亮：idle | running | success | error */
  runStatus?: "idle" | "running" | "success" | "error";
}

export interface NodeLibraryItem {
  type: WorkflowNodeType;
  label: string;
  description: string;
  group: "basic" | "ai" | "action";
  color: string;
}

export interface WorkflowDefinition {
  name: string;
  nodes: Array<{
    id: string;
    type: WorkflowNodeType;
    position: { x: number; y: number };
    data: WorkflowNodeData;
  }>;
  edges: Array<{
    id: string;
    source: string;
    target: string;
    label?: string;
  }>;
}

export interface ExecutionLogItem {
  time: string;
  level: "info" | "success" | "warning" | "error";
  message: string;
  node_id?: string;
  node_type?: string;
}
