import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  Background,
  Controls,
  ReactFlow,
  ReactFlowProvider,
  addEdge,
  useEdgesState,
  useNodesState,
  useReactFlow,
  type Connection,
  type Edge,
  type Node,
  type OnSelectionChangeParams
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  Button,
  Checkbox,
  Input,
  InputNumber,
  Modal,
  Space,
  Tabs,
  Typography,
  Upload,
  message
} from "antd";
import {
  PlayCircleOutlined,
  SaveOutlined,
  ClearOutlined,
  ExportOutlined,
  ImportOutlined,
  SafetyCertificateOutlined,
  ExpandAltOutlined,
  ExperimentOutlined
} from "@ant-design/icons";
import WorkflowCanvasNode from "./WorkflowCanvasNode";
import NodeLibraryPanel from "./NodeLibraryPanel";
import NodeConfigPanel from "./NodeConfigPanel";
import TemplateCenter from "./TemplateCenter";
import WorkflowHistoryPanel from "./WorkflowHistoryPanel";
import WorkflowWorkbench from "./WorkflowWorkbench";
import { NODE_LIBRARY, initialEdges, initialNodes } from "./constants";
import { cloneTemplateGraph, WORKFLOW_TEMPLATES, type WorkflowTemplate } from "./templates";
import FinalOutputPanel from "../MultiAgent/FinalOutputPanel";
import { buildWorkflowFinalOutputs } from "../../utils/workflowOutputs";
import { useNotificationStore } from "../../stores/notifications";
import type { ExpectedOutputItem } from "../../services/agents";
import type {
  ExecutionLogItem,
  WorkflowNodeData,
  WorkflowNodeType
} from "./types";
import {
  clearPendingReview,
  fetchPendingReview,
  fetchWorkflowRunDetail,
  getWorkflow,
  loadLocalWorkflow,
  loadPendingReview,
  resumeWorkflowReview,
  runWorkflow,
  saveLocalWorkflow,
  savePendingReview,
  saveWorkflow,
  type PendingReviewSnapshot
} from "../../services/workflow";
import { fetchEmails, createEmail } from "../../services/email";
import { seedDefenseDemo } from "../../services/dispatch";
import { getOwnerId } from "../../utils/ownerId";
import { useAuthStore } from "../../stores/auth";
import {
  definitionFromGraph,
  parseWorkflowJson,
  validateWorkflowGraph
} from "./validate";

function statusesFromLogs(
  stepLogs: ExecutionLogItem[],
  pauseNodeId?: string | null
): PendingReviewSnapshot["node_statuses"] {
  const statuses: PendingReviewSnapshot["node_statuses"] = {};
  for (const step of stepLogs) {
    if (!step.node_id) continue;
    if (pauseNodeId && step.node_id === pauseNodeId) {
      statuses[step.node_id] = "running";
      break;
    }
    if (step.level === "error") {
      statuses[step.node_id] = "error";
      break;
    }
    statuses[step.node_id] = "success";
  }
  return statuses;
}

function mapStepLogs(
  stepLogs: Array<{
    time?: string;
    level?: string;
    message?: string;
    node_id?: string;
    node_type?: string;
  }>
): ExecutionLogItem[] {
  return stepLogs.map((item) => ({
    time: item.time || nowTime(),
    level: (["info", "success", "warning", "error"].includes(item.level || "")
      ? item.level
      : "info") as ExecutionLogItem["level"],
    message: item.message || "",
    node_id: item.node_id,
    node_type: item.node_type
  }));
}

const nodeTypes = { workflow: WorkflowCanvasNode };

function createNodeId() {
  return `node_${Date.now()}_${Math.floor(Math.random() * 1000)}`;
}

function nowTime() {
  return new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function toFlowNodes(
  savedNodes: Array<{
    id: string;
    type: WorkflowNodeType;
    position: { x: number; y: number };
    data: WorkflowNodeData;
  }>
): Node<WorkflowNodeData>[] {
  return savedNodes.map((node) => ({
    id: node.id,
    type: "workflow",
    position: node.position,
    data: { ...node.data, runStatus: "idle" as const }
  }));
}

function WorkflowCanvasInner() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const accountEmail = useAuthStore((s) => s.user?.email?.trim() || "");
  const reactFlowWrapper = useRef<HTMLDivElement>(null);
  const { screenToFlowPosition } = useReactFlow();
  const hydratedRef = useRef(false);
  const restoreTriedRef = useRef(false);
  const deepLinkTriedRef = useRef<string>("");
  const logsRef = useRef<ExecutionLogItem[]>([]);

  const draft = useMemo(() => loadLocalWorkflow(), []);

  const [workflowName, setWorkflowName] = useState(draft?.name ?? "智能邮件处理流程");
  const [workflowId, setWorkflowId] = useState<string | null>(draft?.workflow_id ?? null);
  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState(false);
  const [preparingPcDemo, setPreparingPcDemo] = useState(false);
  const [fastDemo, setFastDemo] = useState(true);
  const [runEmailId, setRunEmailId] = useState<number | null>(null);
  const [dirty, setDirty] = useState(false);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [reviewOpen, setReviewOpen] = useState(false);
  const [reviewSubmitting, setReviewSubmitting] = useState(false);
  const [reviewTaskId, setReviewTaskId] = useState<string | null>(null);
  const [reviewDraft, setReviewDraft] = useState("");
  const [reviewComment, setReviewComment] = useState("");
  const [reviewRequireReason, setReviewRequireReason] = useState(true);
  const [reviewMeta, setReviewMeta] = useState<{
    email_id?: number | string;
    email_subject?: string;
    node_id?: string;
    draft_email_id?: number | string;
  }>({});
  const [pendingBanner, setPendingBanner] = useState(false);
  const [pageMode, setPageMode] = useState<"workbench" | "studio">("workbench");
  const [activeTab, setActiveTab] = useState("canvas");
  const [canvasExpandOpen, setCanvasExpandOpen] = useState(false);
  const [finalOutputs, setFinalOutputs] = useState<ExpectedOutputItem[]>([]);
  const [historyRefreshKey, setHistoryRefreshKey] = useState(0);
  const [logs, setLogs] = useState<ExecutionLogItem[]>([
    {
      time: nowTime(),
      level: "info",
      message: draft
        ? `已恢复本地草稿「${draft.name}」`
        : "流程就绪：右侧改配置会写入画布，再点「保存」入库"
    }
  ]);

  useEffect(() => {
    logsRef.current = logs;
  }, [logs]);

  useEffect(() => {
    const applyCoach = (step: number, view?: string) => {
      setPageMode("studio");
      if (view === "templates") {
        setActiveTab("templates");
        return;
      }
      if (view === "run" || view === "studio" || view === "canvas") {
        setActiveTab("canvas");
        return;
      }
      if (view === "history") {
        setActiveTab("history");
        return;
      }
      if (step <= 0) setActiveTab("templates");
      else if (step === 1) setActiveTab("canvas");
      else setActiveTab("history");
    };
    const onCoach = (event: Event) => {
      const detail = (event as CustomEvent<{ path?: string; step?: number; view?: string }>).detail;
      if (detail?.path !== "/workflow") return;
      applyCoach(Number(detail.step ?? 0), detail.view);
    };
    window.addEventListener("aioffice-feature-coach", onCoach);
    if (new URLSearchParams(window.location.search).get("tutorial")) {
      applyCoach(0, "templates");
    }
    return () => window.removeEventListener("aioffice-feature-coach", onCoach);
  }, []);

  const [nodes, setNodes, onNodesChange] = useNodesState(
    draft?.nodes?.length ? toFlowNodes(draft.nodes) : initialNodes
  );
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>(
    draft?.edges?.length
      ? draft.edges.map((edge) => ({
          id: edge.id,
          source: edge.source,
          target: edge.target,
          ...(edge.label ? { label: edge.label } : {})
        }))
      : initialEdges
  );

  const selectedNode = useMemo(
    () => nodes.find((node) => node.id === selectedNodeId) ?? null,
    [nodes, selectedNodeId]
  );

  useEffect(() => {
    // 首屏恢复不算脏数据
    hydratedRef.current = true;
  }, []);

  const applyNodeStatuses = useCallback(
    (statuses: PendingReviewSnapshot["node_statuses"]) => {
      setNodes((nds) =>
        nds.map((node) => ({
          ...node,
          data: {
            ...node.data,
            runStatus: statuses[node.id] ?? "idle"
          }
        }))
      );
    },
    [setNodes]
  );

  const openHumanReview = useCallback(
    (
      result: {
        task_id?: string;
        next_action?: {
          draft?: string;
          email_id?: number | string;
          email_subject?: string;
          node_id?: string;
          draft_email_id?: number | string;
          require_reason?: boolean;
        } | null;
        output?: { pending_review?: Record<string, unknown> };
      },
      options?: {
        workflowIdOverride?: string | null;
        logsSnapshot?: ExecutionLogItem[];
        nodeStatuses?: PendingReviewSnapshot["node_statuses"];
      }
    ) => {
      const action = result.next_action;
      const pending = result.output?.pending_review || {};
      const taskId = result.task_id || null;
      const draftText = String(action?.draft ?? pending.draft ?? "");
      const requireReason = Boolean(action?.require_reason ?? pending.require_reason ?? true);
      const meta = {
        email_id: (action?.email_id ?? pending.email_id) as number | string | undefined,
        email_subject: String(action?.email_subject ?? pending.email_subject ?? ""),
        node_id: String(action?.node_id ?? pending.node_id ?? ""),
        draft_email_id: (action?.draft_email_id ?? pending.draft_email_id) as
          | number
          | string
          | undefined
      };
      const wfId = options?.workflowIdOverride ?? workflowId;
      if (!taskId || !wfId) return;

      setReviewTaskId(taskId);
      setReviewDraft(draftText);
      setReviewComment("");
      setReviewRequireReason(requireReason);
      setReviewMeta(meta);
      setReviewOpen(true);
      setPendingBanner(true);
      if (options?.nodeStatuses) applyNodeStatuses(options.nodeStatuses);
      savePendingReview({
        workflow_id: wfId,
        task_id: taskId,
        draft: draftText,
        comment: "",
        require_reason: requireReason,
        meta,
        logs: options?.logsSnapshot ?? logsRef.current,
        node_statuses: options?.nodeStatuses ?? statusesFromLogs(logsRef.current, meta.node_id)
      });
    },
    [applyNodeStatuses, workflowId]
  );

  // 交办详情深链：/workflow?workflow_id=…&task_id=… → 打开同一条事单关联的 run
  useEffect(() => {
    const wfFromUrl = (searchParams.get("workflow_id") || "").trim();
    const taskFromUrl = (searchParams.get("task_id") || "").trim();
    const linkKey = `${wfFromUrl}|${taskFromUrl}`;
    if (!wfFromUrl && !taskFromUrl) return;
    if (deepLinkTriedRef.current === linkKey) return;
    deepLinkTriedRef.current = linkKey;
    restoreTriedRef.current = true;

    const hydrate = async () => {
      try {
        let wfId = wfFromUrl;
        if (wfFromUrl) {
          const res = await getWorkflow(wfFromUrl);
          const data = res.data;
          if (data?.nodes?.length) {
            setWorkflowId(data.workflow_id);
            setWorkflowName(data.name || "关联流程");
            setNodes(toFlowNodes(data.nodes));
            setEdges(
              (data.edges || []).map((edge) => ({
                id: edge.id,
                source: edge.source,
                target: edge.target,
                ...(edge.label ? { label: edge.label } : {})
              }))
            );
            setSelectedNodeId(null);
            setDirty(false);
            wfId = data.workflow_id;
          }
        }

        if (taskFromUrl) {
          setReviewTaskId(taskFromUrl);
          try {
            const pending = await fetchPendingReview(taskFromUrl);
            const d = pending?.data || pending;
            setPageMode("workbench");
            openHumanReview(
              {
                task_id: taskFromUrl,
                next_action: {
                  draft: String(d?.draft || ""),
                  email_id: d?.email_id,
                  email_subject: d?.email_subject,
                  node_id: d?.paused_node_id || d?.node_id,
                  draft_email_id: d?.draft_email_id,
                  require_reason: Boolean(d?.require_reason)
                },
                output: {
                  pending_review: {
                    draft: d?.draft,
                    email_id: d?.email_id,
                    email_subject: d?.email_subject,
                    draft_email_id: d?.draft_email_id,
                    node_id: d?.paused_node_id || d?.node_id
                  }
                }
              },
              { workflowIdOverride: String(d?.workflow_id || wfId || "") || null }
            );
            message.success("已打开交办关联的待审流程");
            return;
          } catch {
            // 非待审：拉运行详情
          }
          setPageMode("studio");
          setActiveTab("history");
          try {
            const detailRes = await fetchWorkflowRunDetail(taskFromUrl);
            const run = detailRes?.data || detailRes;
            if (run?.workflow_id && !wfId) {
              setWorkflowId(String(run.workflow_id));
            }
            const stepLogs = Array.isArray(run?.logs) ? run.logs : [];
            if (stepLogs.length) {
              const mapped = mapStepLogs(stepLogs);
              setLogs(mapped);
              applyNodeStatuses(statusesFromLogs(mapped, run?.paused_node_id));
            }
            setHistoryRefreshKey((k) => k + 1);
            message.success(
              `已打开交办关联运行「${run?.name || taskFromUrl}」（${run?.status || "未知状态"}）`
            );
          } catch {
            message.warning("已加载流程定义，但未能读取关联运行详情（可能仍在后台启动）");
          }
        } else {
          setPageMode("studio");
          setActiveTab("canvas");
          message.success("已打开交办关联的工作流");
        }
      } catch {
        message.warning("无法打开关联流程，请确认已保存且当前账号有权限");
        deepLinkTriedRef.current = "";
        restoreTriedRef.current = false;
      }
    };

    void hydrate();
  }, [applyNodeStatuses, openHumanReview, searchParams, setEdges, setNodes]);

  useEffect(() => {
    if (restoreTriedRef.current) return;
    restoreTriedRef.current = true;

    const restore = async () => {
      const snapshot = loadPendingReview();
      if (!snapshot) return;

      setWorkflowId(snapshot.workflow_id);
      setReviewTaskId(snapshot.task_id);
      setReviewDraft(snapshot.draft);
      setReviewComment(snapshot.comment);
      setReviewRequireReason(snapshot.require_reason);
      setReviewMeta(snapshot.meta);
      setPendingBanner(true);
      if (snapshot.logs.length) setLogs(snapshot.logs);
      applyNodeStatuses(snapshot.node_statuses);
      setFinalOutputs(
        buildWorkflowFinalOutputs({
          status: "waiting_human",
          next_action: {
            type: "human_review",
            draft: snapshot.draft,
            email_id: snapshot.meta.email_id,
            email_subject: snapshot.meta.email_subject,
            draft_email_id: snapshot.meta.draft_email_id,
            email_path: "/email?folder=drafts&from=workflow"
          },
          output: {
            pending_review: {
              draft: snapshot.draft,
              email_id: snapshot.meta.email_id,
              email_subject: snapshot.meta.email_subject,
              draft_email_id: snapshot.meta.draft_email_id,
              node_id: snapshot.meta.node_id
            }
          }
        })
      );

      try {
        await fetchPendingReview(snapshot.task_id);
        setReviewOpen(true);
      } catch {
        // 服务端已无此待审（换号、手机已审、库重置等）→ 清掉过期本地快照，避免反复黄条
        clearPendingReview();
        setReviewOpen(false);
        setPendingBanner(false);
        setReviewTaskId("");
        setReviewDraft("");
        setReviewComment("");
        message.info("本地待审缓存已过期并清除，请从待审列表或邮件重新触发流程");
      }
    };

    void restore();
  }, [applyNodeStatuses]);

  useEffect(() => {
    if (!reviewOpen || !reviewTaskId || !workflowId) return;
    const existing = loadPendingReview();
    if (!existing || existing.task_id !== reviewTaskId) return;
    savePendingReview({
      ...existing,
      draft: reviewDraft,
      comment: reviewComment,
      require_reason: reviewRequireReason,
      meta: reviewMeta,
      logs: logsRef.current.length ? logsRef.current : existing.logs
    });
  }, [
    reviewOpen,
    reviewTaskId,
    workflowId,
    reviewDraft,
    reviewComment,
    reviewRequireReason,
    reviewMeta
  ]);

  const markDirty = useCallback(() => {
    if (hydratedRef.current) setDirty(true);
  }, []);

  const handleNodesChange: typeof onNodesChange = useCallback(
    (changes) => {
      onNodesChange(changes);
      if (changes.some((change) => change.type !== "select")) {
        markDirty();
      }
    },
    [markDirty, onNodesChange]
  );

  const handleEdgesChange: typeof onEdgesChange = useCallback(
    (changes) => {
      onEdgesChange(changes);
      if (changes.some((change) => change.type !== "select")) {
        markDirty();
      }
    },
    [markDirty, onEdgesChange]
  );

  const onConnect = useCallback(
    (connection: Connection) => {
      setEdges((eds) =>
        addEdge(
          {
            ...connection,
            id: `e_${connection.source}_${connection.target}_${Date.now()}`
          },
          eds
        )
      );
      markDirty();
    },
    [markDirty, setEdges]
  );

  const onSelectionChange = useCallback(({ nodes: selected }: OnSelectionChangeParams) => {
    setSelectedNodeId(selected[0]?.id ?? null);
  }, []);

  const onDragStart = useCallback((event: React.DragEvent, type: WorkflowNodeType) => {
    event.dataTransfer.setData("application/reactflow", type);
    event.dataTransfer.effectAllowed = "move";
  }, []);

  const onDragOver = useCallback((event: React.DragEvent) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
  }, []);

  const onDrop = useCallback(
    (event: React.DragEvent) => {
      event.preventDefault();
      const type = event.dataTransfer.getData("application/reactflow") as WorkflowNodeType;
      if (!type) return;

      const meta = NODE_LIBRARY.find((item) => item.type === type);
      if (!meta) return;

      const position = screenToFlowPosition({
        x: event.clientX,
        y: event.clientY
      });

      const newNode: Node<WorkflowNodeData> = {
        id: createNodeId(),
        type: "workflow",
        position,
        data: {
          label: meta.label,
          nodeType: type,
          description: meta.description,
          config: {}
        }
      };

      setNodes((nds) => nds.concat(newNode));
      setSelectedNodeId(newNode.id);
      markDirty();
      setLogs((prev) => [
        ...prev,
        { time: nowTime(), level: "info", message: `已添加节点「${meta.label}」` }
      ]);
    },
    [markDirty, screenToFlowPosition, setNodes]
  );

  const updateSelectedNode = useCallback(
    (nodeId: string, patch: Partial<WorkflowNodeData>) => {
      setNodes((nds) =>
        nds.map((node) =>
          node.id === nodeId
            ? { ...node, data: { ...node.data, ...patch } }
            : node
        )
      );
      markDirty();
    },
    [markDirty, setNodes]
  );

  const deleteSelectedNode = useCallback(
    (nodeId: string) => {
      setNodes((nds) => nds.filter((node) => node.id !== nodeId));
      setEdges((eds) => eds.filter((edge) => edge.source !== nodeId && edge.target !== nodeId));
      setSelectedNodeId(null);
      markDirty();
      setLogs((prev) => [
        ...prev,
        { time: nowTime(), level: "warning", message: `已删除节点 ${nodeId}` }
      ]);
    },
    [markDirty, setEdges, setNodes]
  );

  const buildDefinition = useCallback(
    () => definitionFromGraph(workflowName, nodes, edges),
    [edges, nodes, workflowName]
  );

  const appendValidationLogs = useCallback((result: ReturnType<typeof validateWorkflowGraph>) => {
    const lines: ExecutionLogItem[] = [
      ...result.errors.map((item) => ({
        time: nowTime(),
        level: "error" as const,
        message: `校验错误：${item.message}`,
        node_id: item.nodeId
      })),
      ...result.warnings.map((item) => ({
        time: nowTime(),
        level: "warning" as const,
        message: `校验警告：${item.message}`,
        node_id: item.nodeId
      }))
    ];
    if (lines.length) {
      setLogs((prev) => [...prev, ...lines]);
    }
    return lines;
  }, []);

  const ensureValid = useCallback(
    (actionLabel: string) => {
      const result = validateWorkflowGraph(nodes, edges, workflowName);
      appendValidationLogs(result);
      if (!result.ok) {
        Modal.error({
          title: `无法${actionLabel}`,
          content: (
            <div className="space-y-1 text-sm">
              {result.errors.map((item, index) => (
                <div key={`e-${index}`} className="text-red-600">
                  · {item.message}
                </div>
              ))}
              {result.warnings.slice(0, 3).map((item, index) => (
                <div key={`w-${index}`} className="text-amber-600">
                  · {item.message}
                </div>
              ))}
            </div>
          )
        });
        return false;
      }
      if (result.warnings.length) {
        message.warning(`存在 ${result.warnings.length} 条警告，仍可继续`);
      }
      return true;
    },
    [appendValidationLogs, edges, nodes, workflowName]
  );

  const clearRunStatuses = useCallback(() => {
    setNodes((nds) =>
      nds.map((node) => ({
        ...node,
        data: { ...node.data, runStatus: "idle" }
      }))
    );
  }, [setNodes]);

  const animateExecution = useCallback(
    async (
      stepLogs: ExecutionLogItem[],
      finalStatus: string,
      options?: {
        pauseAtNodeId?: string | null;
        onPausedAtNode?: () => void;
      }
    ) => {
      clearRunStatuses();
      await sleep(120);
      const nodeSteps = stepLogs.filter((item) => item.node_id);
      let previousId: string | null = null;
      let paused = false;

      for (const step of nodeSteps) {
        const currentId = step.node_id as string;
        const failed = step.level === "error";
        setNodes((nds) =>
          nds.map((node) => {
            if (node.id === currentId) {
              return {
                ...node,
                data: {
                  ...node.data,
                  runStatus: failed ? "error" : "running"
                }
              };
            }
            if (node.id === previousId && node.data.runStatus === "running") {
              return {
                ...node,
                data: { ...node.data, runStatus: "success" }
              };
            }
            return node;
          })
        );
        await sleep(480);
        previousId = currentId;

        if (options?.pauseAtNodeId && currentId === options.pauseAtNodeId) {
          paused = true;
          options.onPausedAtNode?.();
          break;
        }
        if (failed) break;
      }

      if (paused) return;

      setNodes((nds) =>
        nds.map((node) => {
          if (node.data.runStatus === "running") {
            const runStatus =
              finalStatus === "success"
                ? "success"
                : finalStatus === "waiting_human"
                  ? "running"
                  : "error";
            return {
              ...node,
              data: { ...node.data, runStatus }
            };
          }
          return node;
        })
      );
    },
    [clearRunStatuses, setNodes]
  );

  const handleValidate = () => {
    const result = validateWorkflowGraph(nodes, edges, workflowName);
    appendValidationLogs(result);
    if (result.ok && result.warnings.length === 0) {
      message.success("校验通过：流程图结构正常");
      setLogs((prev) => [
        ...prev,
        { time: nowTime(), level: "success", message: "画布校验通过" }
      ]);
      return;
    }
    if (result.ok) {
      message.warning(`校验通过，但有 ${result.warnings.length} 条警告`);
      return;
    }
    message.error(`校验失败：${result.errors.length} 个错误`);
  };

  const handleExport = () => {
    const definition = buildDefinition();
    const blob = new Blob([JSON.stringify(definition, null, 2)], {
      type: "application/json;charset=utf-8"
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    const safeName = definition.name.replace(/[\\/:*?"<>|]/g, "_") || "workflow";
    anchor.href = url;
    anchor.download = `${safeName}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
    message.success("已导出流程 JSON");
    setLogs((prev) => [
      ...prev,
      {
        time: nowTime(),
        level: "success",
        message: `已导出 ${safeName}.json（节点 ${definition.nodes.length}）`
      }
    ]);
  };

  const handleImportFile = async (file: File) => {
    try {
      const text = await file.text();
      const raw = JSON.parse(text) as unknown;
      const definition = parseWorkflowJson(raw);
      setWorkflowName(definition.name);
      setNodes(toFlowNodes(definition.nodes));
      setEdges(
        definition.edges.map((edge) => ({
          id: edge.id,
          source: edge.source,
          target: edge.target,
          ...(edge.label ? { label: edge.label } : {})
        }))
      );
      setSelectedNodeId(null);
      setWorkflowId(null);
      markDirty();
      message.success(`已导入流程「${definition.name}」`);
      setLogs((prev) => [
        ...prev,
        {
          time: nowTime(),
          level: "success",
          message: `导入成功：${definition.name}，节点 ${definition.nodes.length}，连线 ${definition.edges.length}`
        }
      ]);
    } catch (error) {
      const detail = error instanceof Error ? error.message : "解析失败";
      message.error(`导入失败：${detail}`);
      setLogs((prev) => [
        ...prev,
        { time: nowTime(), level: "error", message: `导入失败：${detail}` }
      ]);
    }
    return false;
  };

  const handleSave = async () => {
    if (!ensureValid("保存")) return;
    setSaving(true);
    const definition = buildDefinition();

    const local = saveLocalWorkflow({
      ...definition,
      workflow_id: workflowId ?? undefined
    });

    try {
      let res;
      try {
        res = await saveWorkflow({
          ...definition,
          workflow_id: workflowId
        });
      } catch (err) {
        const ax = err as { response?: { status?: number; data?: { detail?: string } } };
        const forbidden =
          ax.response?.status === 403 || String(ax.response?.data?.detail || "").includes("无权");
        if (!forbidden) throw err;
        const freshId = `workflow_${Date.now().toString(36)}`;
        res = await saveWorkflow({
          ...definition,
          workflow_id: freshId
        });
        message.info("原流程属于其他账号，已另存为当前账号下的新流程");
      }
      const id = res?.data?.workflow_id ?? local.workflow_id ?? "workflow_local";
      setWorkflowId(id);
      saveLocalWorkflow({ ...definition, workflow_id: id });
      setDirty(false);
      message.success("已保存到本地，并同步后端成功");
      setLogs((prev) => [
        ...prev,
        {
          time: nowTime(),
          level: "success",
          message: `保存成功：${definition.name}（${id}），节点 ${definition.nodes.length} 个`
        }
      ]);
    } catch (error) {
      setDirty(false);
      message.warning("已保存到浏览器本地；后端未连通，稍后可再同步");
      const detail = error instanceof Error ? error.message : "network error";
      setLogs((prev) => [
        ...prev,
        {
          time: nowTime(),
          level: "warning",
          message: `本地已保存；后端同步失败（${detail}）`
        }
      ]);
    } finally {
      setSaving(false);
    }
  };

  const handleRun = async () => {
    if (!ensureValid("运行")) return;
    setRunning(true);
    clearRunStatuses();
    setFinalOutputs([]);
    message.loading({
      content: fastDemo
        ? "快速演示运行中（跳过慢模型，通常十几秒内到人审）…"
        : "流程运行中：邮件抽取 / RAG / AI 生成可能需 1～2 分钟，请勿重复点击",
      key: "wf-run",
      duration: 0
    });
    const definition = buildDefinition();

    const mintId = () => `workflow_${Date.now().toString(36)}`;
    let id: string = workflowId ?? mintId();
    if (!workflowId) {
      setWorkflowId(id);
    }
    saveLocalWorkflow({ ...definition, workflow_id: id });

    const isForbidden = (error: unknown) => {
      const ax = error as { response?: { status?: number; data?: { detail?: string } } };
      return ax.response?.status === 403 || String(ax.response?.data?.detail || "").includes("无权");
    };

    const ensureOwnedWorkflow = async (preferredId: string) => {
      let currentId = preferredId;
      try {
        const saved = await saveWorkflow({ ...definition, workflow_id: currentId });
        currentId = saved?.data?.workflow_id ?? currentId;
      } catch (err) {
        if (!isForbidden(err)) throw err;
        // 本地草稿挂在旧账号下：换号后 403 → 为当前账号新建一份
        currentId = mintId();
        setLogs((prev) => [
          ...prev,
          {
            time: nowTime(),
            level: "warning",
            message: "原流程属于其他账号，已为当前登录新建流程副本后重试"
          }
        ]);
        const saved = await saveWorkflow({ ...definition, workflow_id: currentId });
        currentId = saved?.data?.workflow_id ?? currentId;
      }
      setWorkflowId(currentId);
      saveLocalWorkflow({ ...definition, workflow_id: currentId });
      setDirty(false);
      return currentId;
    };

    setLogs((prev) => [
      ...prev,
      { time: nowTime(), level: "info", message: `开始运行流程 ${id}` }
    ]);

    try {
      try {
        id = await ensureOwnedWorkflow(id);
      } catch (err) {
        // 保存仍失败则换新 id 再试一次运行（后端 run 可带 nodes/edges 创建）
        if (isForbidden(err)) {
          id = mintId();
          setWorkflowId(id);
          saveLocalWorkflow({ ...definition, workflow_id: id });
        }
      }

      let res;
      try {
        res = await runWorkflow(id, {
          ...definition,
          email_id: runEmailId ?? undefined,
          context: {
            ...(accountEmail ? { account_email: accountEmail } : {}),
            ...(fastDemo ? { fast_demo: true } : {})
          }
        });
      } catch (err) {
        if (!isForbidden(err)) throw err;
        id = mintId();
        setWorkflowId(id);
        saveLocalWorkflow({ ...definition, workflow_id: id });
        setLogs((prev) => [
          ...prev,
          {
            time: nowTime(),
            level: "warning",
            message: "运行无权访问旧流程，已用新 ID 重试"
          }
        ]);
        await saveWorkflow({ ...definition, workflow_id: id }).catch(() => null);
        res = await runWorkflow(id, {
          ...definition,
          email_id: runEmailId ?? undefined,
          context: {
            ...(accountEmail ? { account_email: accountEmail } : {}),
            ...(fastDemo ? { fast_demo: true } : {})
          }
        });
      }
      const result = res?.data;
      const status = result?.status ?? "failed";
      const stepLogs = (result?.output?.logs ?? []) as Array<{
        time?: string;
        level?: string;
        message?: string;
        node_id?: string;
        node_type?: string;
      }>;

      const mapped = mapStepLogs(stepLogs);
      const combinedLogs = [...logsRef.current, ...mapped];
      setLogs(combinedLogs);

      const needsReview =
        status === "waiting_human" ||
        result?.next_action?.type === "human_review" ||
        Boolean(result?.output?.pending_review);

      const reviewNodeId =
        (result?.next_action?.node_id as string | undefined) ||
        (result?.output?.pending_review?.node_id as string | undefined) ||
        mapped.find((item) => item.node_type === "human_review")?.node_id ||
        null;

      const pauseStatuses = statusesFromLogs(mapped, reviewNodeId);

      let reviewOpened = false;
      const showReview = () => {
        if (reviewOpened) return;
        reviewOpened = true;
        openHumanReview(result, {
          workflowIdOverride: id,
          logsSnapshot: combinedLogs,
          nodeStatuses: pauseStatuses
        });
        const reviewTask = String(result?.task_id ?? "");
        const emailSubject = String(
          result?.output?.pending_review?.email_subject ??
            result?.output?.email_subject ??
            "请审核邮件回复草稿"
        );
        useNotificationStore.getState().push({
          id: reviewTask ? `workflow-review-${reviewTask}` : undefined,
          title: "工作流待人工审核",
          desc: emailSubject,
          kind: "workflow",
          link: "/workflow"
        });
        setLogs((prev) => [
          ...prev,
          {
            time: nowTime(),
            level: "warning",
            message: "已到达人工审核节点：PC 请在弹窗处理；同账号手机「待审」会同步提醒"
          }
        ]);
        message.open({
          type: "warning",
          content: "已到达人工审核：请审核草稿（手机同账号「待审」也会提醒）",
          duration: 5
        });
      };

      await animateExecution(mapped, needsReview ? "waiting_human" : status, {
        pauseAtNodeId: needsReview ? reviewNodeId : null,
        onPausedAtNode: needsReview ? showReview : undefined
      });

      setFinalOutputs(buildWorkflowFinalOutputs(result));

      if (needsReview && !reviewOpened) {
        showReview();
      } else if (!needsReview && status === "success") {
        message.success(`流程执行完成（${mapped.length} 条日志）`);
      } else if (!needsReview) {
        message.warning(`流程结束：${status}`);
      }
    } catch (error) {
      const axiosError = error as {
        message?: string;
        response?: { data?: { detail?: string; message?: string } };
      };
      const detail =
        axiosError.response?.data?.detail ||
        axiosError.response?.data?.message ||
        axiosError.message ||
        "network error";
      message.error(typeof detail === "string" ? `运行失败：${detail}` : "运行失败，请查看底部日志");
      setFinalOutputs([]);
      setLogs((prev) => [
        ...prev,
        { time: nowTime(), level: "error", message: `运行失败：${detail}` }
      ]);
      clearRunStatuses();
    } finally {
      message.destroy("wf-run");
      setRunning(false);
      setHistoryRefreshKey((k) => k + 1);
    }
  };

  const handleResumeReview = async (decision: "approve" | "reject") => {
    if (!workflowId || !reviewTaskId) {
      message.error("缺少 workflow 或 task_id，无法继续");
      return;
    }
    if (decision === "reject" && reviewRequireReason && !reviewComment.trim()) {
      message.warning("驳回时请填写审核意见");
      return;
    }

    setReviewSubmitting(true);
    try {
      const res = await resumeWorkflowReview(workflowId, {
        task_id: reviewTaskId,
        decision,
        draft: reviewDraft,
        comment: reviewComment
      });
      const result = res?.data;
      const status = result?.status ?? "failed";
      const stepLogs = mapStepLogs((result?.output?.logs ?? []) as Parameters<typeof mapStepLogs>[0]);
      const combinedLogs = [...logsRef.current, ...stepLogs];
      setLogs(combinedLogs);
      await animateExecution(stepLogs, status);
      clearPendingReview();
      setReviewOpen(false);
      setPendingBanner(false);
      if (reviewTaskId) {
        useNotificationStore.getState().markRead(`workflow-review-${reviewTaskId}`);
      }
      setReviewTaskId(null);
      setFinalOutputs(buildWorkflowFinalOutputs(result));

      if (status === "success") {
        message.success(decision === "approve" ? "已通过并继续执行" : "已驳回并完成流程");
      } else if (status === "waiting_human") {
        openHumanReview(result, {
          logsSnapshot: combinedLogs,
          nodeStatuses: statusesFromLogs(
            stepLogs,
            (result?.next_action?.node_id as string | undefined) ?? null
          )
        });
      } else {
        message.warning(`流程结束：${status}`);
      }
    } catch (error) {
      const axiosError = error as {
        message?: string;
        response?: { data?: { detail?: string; message?: string } };
      };
      const detail =
        axiosError.response?.data?.detail ||
        axiosError.response?.data?.message ||
        axiosError.message ||
        "network error";
      message.error(`继续流程失败：${detail}`);
    } finally {
      setReviewSubmitting(false);
      setHistoryRefreshKey((k) => k + 1);
    }
  };

  const handleClear = () => {
    setNodes([]);
    setEdges([]);
    setSelectedNodeId(null);
    markDirty();
    setLogs((prev) => [
      ...prev,
      { time: nowTime(), level: "warning", message: "已清空画布" }
    ]);
  };

  const handleExpandCanvas = useCallback(() => {
    if (nodes.length === 0) {
      message.info("画布暂无节点，请先添加节点或使用模板");
      return;
    }
    setActiveTab("canvas");
    setCanvasExpandOpen(true);
  }, [nodes.length]);

  const applyTemplate = useCallback(
    (template: WorkflowTemplate) => {
      const doApply = () => {
        const { nodes: nextNodes, edges: nextEdges } = cloneTemplateGraph(template);
        setWorkflowName(template.name);
        setNodes(toFlowNodes(nextNodes.map((n) => ({
          id: n.id,
          type: n.data.nodeType,
          position: n.position,
          data: n.data
        }))));
        setEdges(nextEdges);
        setSelectedNodeId(null);
        setWorkflowId(null);
        markDirty();
        setActiveTab("canvas");
        message.success(`已载入模板「${template.name}」`);
        setLogs((prev) => [
          ...prev,
          {
            time: nowTime(),
            level: "success",
            message: `已应用模板「${template.name}」（节点 ${nextNodes.length}，连线 ${nextEdges.length}）`
          }
        ]);
      };

      if (nodes.length === 0 && edges.length === 0) {
        doApply();
        return;
      }

      Modal.confirm({
        title: "使用此模板？",
        content: `将替换当前画布内容为「${template.name}」，未保存的修改会丢失。`,
        okText: "载入模板",
        cancelText: "取消",
        onOk: doApply
      });
    },
    [edges.length, markDirty, nodes.length, setEdges, setNodes]
  );

  /** 答辩：准备 PC 真实手动步骤（不走 simulate-push 捷径） */
  const handlePreparePcManualDemo = async () => {
    if (preparingPcDemo) {
      message.info("正在准备中…若超过 20 秒仍转圈，请刷新页面（多半是上次「运行」占住后端）");
      return;
    }
    if (running) {
      message.warning("当前流程还在「运行」中，请等结束后再点准备（否则会一直转圈）");
      return;
    }

    setPreparingPcDemo(true);
    message.loading({ content: "正在准备模板与询价邮件…", key: "pc-demo-prep", duration: 0 });

    const withTimeout = async <T,>(p: Promise<T>, ms: number, label: string): Promise<T> => {
      let timer: ReturnType<typeof setTimeout> | undefined;
      try {
        return await Promise.race([
          p,
          new Promise<T>((_, reject) => {
            timer = setTimeout(
              () =>
                reject(
                  new Error(
                    `${label}超时。请确认没有卡在「运行」；可刷新页面后重试`
                  )
                ),
              ms
            );
          })
        ]);
      } finally {
        if (timer) clearTimeout(timer);
      }
    };

    const applyPricingTemplate = () => {
      const template =
        WORKFLOW_TEMPLATES.find((t) => t.id === "pricing-inquiry") || WORKFLOW_TEMPLATES[0];
      const { nodes: nextNodes, edges: nextEdges } = cloneTemplateGraph(template);
      setWorkflowName(template.name);
      setNodes(
        toFlowNodes(
          nextNodes.map((n) => ({
            id: n.id,
            type: n.data.nodeType,
            position: n.position,
            data: n.data
          }))
        )
      );
      setEdges(nextEdges);
      setSelectedNodeId(null);
      setWorkflowId(null);
      markDirty();
      setActiveTab("canvas");
      return template;
    };

    const findQuoteMail = async (): Promise<number | null> => {
      const mailData = await withTimeout(
        fetchEmails({ folder: "inbox", page_size: 30 }),
        8000,
        "拉取收件箱"
      );
      const items = mailData?.items || [];
      const hit =
        items.find((e) => /询价|30\s*席|星河/.test(String(e.subject || ""))) || items[0];
      return hit?.id != null ? Number(hit.id) : null;
    };

    try {
      // 先本地换模板，立刻有反馈，不依赖后端
      const template = applyPricingTemplate();

      let emailId: number | null = null;
      try {
        emailId = await findQuoteMail();
      } catch {
        /* 后面再灌 */
      }

      if (emailId == null) {
        try {
          const ownerId = getOwnerId();
          await withTimeout(
            seedDefenseDemo({
              boss_owner_id: ownerId,
              staff_owner_id: "",
              boss_label: "王主管",
              staff_label: "小李专员",
              replace: true
            }),
            12000,
            "灌入答辩邮件"
          );
          emailId = await findQuoteMail();
        } catch (seedErr) {
          // 灌数失败时直接建一封询价邮件，保证演示能跑
          try {
            const created = await withTimeout(
              createEmail({
                subject: "【询价】AI办公标准版 30 席位报价咨询",
                sender: "采购部 李婷 <purchase@xinghe-tech.example>",
                recipients: "sales@example.com",
                body:
                  "王经理您好，\n\n我司计划采购 AI 办公系统标准版约 30 个席位，想确认折扣、开通周期与华东实施排期。\n请尽快回复正式报价口径。\n\n李婷",
                folder: "inbox",
                status: "unread"
              }),
              8000,
              "创建询价邮件"
            );
            emailId = created?.id != null ? Number(created.id) : null;
          } catch {
            throw seedErr;
          }
        }
      }

      if (emailId) setRunEmailId(emailId);

      setLogs((prev) => [
        ...prev,
        {
          time: nowTime(),
          level: "success",
          message: emailId
            ? `已准备 PC 真实演示：模板「${template.name}」+ 邮件 ID=${emailId}`
            : `已准备模板「${template.name}」；请手动在「邮件ID」填入收件箱询价邮件编号`
        }
      ]);

      message.destroy("pc-demo-prep");
      message.success(emailId ? `已准备完成（邮件 ID ${emailId}）` : "模板已载入，请手动填邮件 ID");

      Modal.info({
        title: "已准备 · 请按 PC 真实步骤手点",
        width: 560,
        okText: "知道了",
        content: (
          <div className="text-sm text-slate-700 space-y-2 leading-relaxed">
            <p>
              已载入「{template.name}」
              {emailId != null ? `，邮件 ID=${emailId}` : "（请手动填写邮件 ID）"}。
              需你手动 <b>保存 → 运行</b>，走完整节点链。
            </p>
            <ol className="list-decimal pl-5 space-y-1">
              <li>
                可选：打开 <b>邮件 → 收件箱</b> 确认询价原信
              </li>
              <li>
                点 <b>保存</b>，再点 <b>运行</b>（取信 → 识别 → RAG → AI 生成 → 人审）
              </li>
              <li>运行中勿再点「准备」；到人审后可在弹窗或小程序「待审」处理</li>
            </ol>
          </div>
        )
      });
    } catch (e: unknown) {
      message.destroy("pc-demo-prep");
      message.error(e instanceof Error ? e.message : "准备失败");
      // 即便灌数失败，模板可能已载入
      setLogs((prev) => [
        ...prev,
        {
          time: nowTime(),
          level: "error",
          message: `准备 PC 演示失败：${e instanceof Error ? e.message : "unknown"}`
        }
      ]);
    } finally {
      message.destroy("pc-demo-prep");
      setPreparingPcDemo(false);
    }
  };

  const logColor = useMemo(
    () => ({
      info: "text-slate-600",
      success: "text-emerald-600",
      warning: "text-amber-600",
      error: "text-red-600"
    }),
    []
  );

  return (
    <div className="-m-6 h-[calc(100vh-64px)] max-h-[calc(100vh-64px)] flex flex-col overflow-hidden bg-[#f5f7fb]">
      <div className="shrink-0 z-40 flex items-center justify-between gap-4 px-4 py-2 border-b border-slate-200 bg-white">
        <div data-coach="workflow-page-title">
          <Typography.Title level={4} className="!mb-0">
            智能处理 · 待审中心
          </Typography.Title>
          <div className="text-xs text-slate-400">
            日常处理待审与运行结果；画布与模板在「流程配置」
          </div>
        </div>
        <Tabs
          activeKey={pageMode}
          onChange={(key) => setPageMode(key as "workbench" | "studio")}
          size="small"
          className="!mb-0"
          items={[
            { key: "workbench", label: "待审工作台" },
            { key: "studio", label: "流程配置" }
          ]}
        />
      </div>

      {pageMode === "workbench" ? (
        <WorkflowWorkbench onOpenStudio={() => setPageMode("studio")} />
      ) : (
      <>
      {/* 仅固定这一块工具栏，下方内容可滚动 */}
      <div className="shrink-0 z-30 flex items-center justify-between gap-4 px-4 py-2.5 border-b border-slate-200 bg-white shadow-sm">
        <div>
          <Typography.Title level={5} className="!mb-0">
            流程配置 / 画布
          </Typography.Title>
          <div className="text-xs text-slate-400">
            右侧改配置会立即写入画布
            {dirty ? " · 有未保存更改" : workflowId ? ` · ID: ${workflowId}` : ""}
            {" · "}
            <a href="/m/dispatch" className="text-[#7a3e1d] hover:underline">
              任务编排器
            </a>
            {" · "}
            <a href="/m/observe" className="text-[#0f6a5a] hover:underline">
              移动观测台
            </a>
            {" · "}
            <a href="/m/review" className="text-[#1a6bff] hover:underline">
              移动审核台
            </a>
          </div>
          {pendingBanner && reviewTaskId && (
            <div className="mt-1 flex items-center gap-2 text-xs text-amber-700">
              <span>流程已暂停于人工审核（task {reviewTaskId.slice(0, 12)}…）</span>
              {!reviewOpen && (
                <button
                  type="button"
                  className="underline font-medium"
                  onClick={() => setReviewOpen(true)}
                >
                  打开审核面板
                </button>
              )}
            </div>
          )}
        </div>
        <Space wrap>
          <Input
            value={workflowName}
            onChange={(e) => {
              setWorkflowName(e.target.value);
              markDirty();
            }}
            className="!w-[200px]"
            placeholder="流程名称"
          />
          <InputNumber
            className="!w-[120px]"
            min={1}
            value={runEmailId ?? undefined}
            onChange={(value) => setRunEmailId(typeof value === "number" ? value : null)}
            placeholder="邮件ID"
          />
          <Checkbox
            checked={fastDemo}
            onChange={(e) => setFastDemo(e.target.checked)}
            className="!text-xs !text-slate-600 whitespace-nowrap"
          >
            快速演示
          </Checkbox>
          <Button
            icon={<ExperimentOutlined />}
            loading={preparingPcDemo}
            onClick={() => void handlePreparePcManualDemo()}
          >
            准备 PC 真实演示
          </Button>
          <Button icon={<SafetyCertificateOutlined />} onClick={handleValidate}>
            校验
          </Button>
          <Button icon={<ExportOutlined />} onClick={handleExport}>
            导出
          </Button>
          <Upload
            accept="application/json,.json"
            showUploadList={false}
            beforeUpload={(file) => {
              void handleImportFile(file);
              return false;
            }}
          >
            <Button icon={<ImportOutlined />}>导入</Button>
          </Upload>
          <Button icon={<ExpandAltOutlined />} onClick={handleExpandCanvas}>
            展开全部
          </Button>
          <Button icon={<ClearOutlined />} onClick={handleClear}>
            清空
          </Button>
          <Button
            type={dirty ? "primary" : "default"}
            icon={<SaveOutlined />}
            loading={saving}
            onClick={() => void handleSave()}
          >
            {dirty ? "保存*" : "保存"}
          </Button>
          <Button
            type="primary"
            icon={<PlayCircleOutlined />}
            loading={running}
            onClick={() => void handleRun()}
            data-coach="workflow-run"
          >
            运行
          </Button>
        </Space>
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto px-3 pt-1 pb-3">
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          className="workflow-tabs [&_.ant-tabs-nav]:mb-2 [&_.ant-tabs-nav]:bg-[#f5f7fb]"
          items={[
            {
              key: "canvas",
              label: "流程画布",
              children: (
                <div className="h-[calc(100vh-170px)] min-h-[560px] rounded-xl border border-slate-200 bg-white overflow-hidden flex flex-col">
                  <div className="flex-1 flex min-h-0 overflow-hidden">
                    <NodeLibraryPanel onDragStart={onDragStart} />

                    <div className="flex-1 min-w-0" ref={reactFlowWrapper}>
                      <ReactFlow
                        nodes={nodes}
                        edges={edges}
                        onNodesChange={handleNodesChange}
                        onEdgesChange={handleEdgesChange}
                        onConnect={onConnect}
                        onSelectionChange={onSelectionChange}
                        onDrop={onDrop}
                        onDragOver={onDragOver}
                        nodeTypes={nodeTypes}
                        fitView
                        deleteKeyCode={["Backspace", "Delete"]}
                        className="bg-[#f8fafc]"
                      >
                        <Background gap={18} size={1} color="#e2e8f0" />
                        <Controls />
                      </ReactFlow>
                    </div>

                    <NodeConfigPanel
                      selectedNode={selectedNode}
                      onChange={updateSelectedNode}
                      onDelete={deleteSelectedNode}
                    />
                  </div>

                  <div className="h-[200px] shrink-0 flex border-t border-slate-200 bg-slate-50 overflow-hidden">
                    <div className="flex-1 min-w-0 flex flex-col border-r border-slate-200 overflow-hidden">
                      <div className="shrink-0 px-4 pt-2.5 pb-1 text-xs font-semibold text-slate-700">
                        执行日志
                      </div>
                      <div className="flex-1 min-h-0 overflow-y-auto px-4 pb-2.5 space-y-1 font-mono text-[12px] leading-5">
                        {logs.slice(-20).map((item, index) => (
                          <div
                            key={`${item.time}-${index}`}
                            className={`break-words whitespace-pre-wrap ${logColor[item.level]}`}
                          >
                            [{item.time}] {item.message}
                          </div>
                        ))}
                      </div>
                    </div>
                    <div className="w-[320px] shrink-0 flex flex-col bg-white overflow-hidden px-3 py-2.5">
                      <FinalOutputPanel
                        items={finalOutputs}
                        emptyHint="运行流程后，将展示产物与「去功能页查看」入口"
                      />
                    </div>
                  </div>
                </div>
              )
            },
            {
              key: "templates",
              label: "模板中心",
              children: (
                <div data-coach="workflow-templates">
                  <TemplateCenter onApply={applyTemplate} />
                </div>
              )
            },
            {
              key: "history",
              label: "执行历史",
              children: (
                <div data-coach="workflow-history">
                  <WorkflowHistoryPanel workflowId={workflowId} refreshKey={historyRefreshKey} />
                </div>
              )
            }
          ]}
        />
      </div>

      {reviewOpen &&
        createPortal(
          <div
            className="fixed inset-0 z-[6000] flex items-center justify-center bg-black/45 p-4"
            role="dialog"
            aria-modal="true"
          >
            <div className="w-full max-w-[640px] rounded-xl bg-white shadow-2xl border border-slate-200 overflow-hidden">
              <div className="px-5 py-3 border-b border-slate-200 bg-amber-50">
                <Typography.Title level={5} className="!mb-0 !text-amber-900">
                  人工审核 · 请到邮件模块核对
                </Typography.Title>
                <Typography.Text className="text-amber-800 text-xs">
                  回复草稿已写入邮件「草稿箱」
                  {reviewMeta.draft_email_id != null
                    ? `（草稿 id=${reviewMeta.draft_email_id}）`
                    : ""}
                  。请先在邮件模块查看，再回来通过/驳回继续流程。
                </Typography.Text>
              </div>
              <div className="px-5 py-4 space-y-3 max-h-[70vh] overflow-auto">
                {(reviewMeta.email_subject || reviewMeta.email_id) && (
                  <Typography.Paragraph className="!mb-0 text-slate-500 text-sm">
                    原邮件
                    {reviewMeta.email_id != null ? ` #${reviewMeta.email_id}` : ""}
                    {reviewMeta.email_subject ? `「${reviewMeta.email_subject}」` : ""}
                  </Typography.Paragraph>
                )}
                <Button
                  type="primary"
                  block
                  onClick={() => {
                    navigate("/email");
                    message.info("请在左侧切换到「草稿箱」，打开主题含 [工作流待审核] 的邮件");
                  }}
                >
                  打开邮件模块（请切到草稿箱）
                </Button>
                <div>
                  <div className="text-sm font-medium text-slate-700 mb-1">
                    回复草稿预览（可改；通过时优先用此处内容）
                  </div>
                  <Input.TextArea
                    rows={8}
                    value={reviewDraft}
                    onChange={(e) => setReviewDraft(e.target.value)}
                    placeholder="AI 生成的回复内容"
                  />
                </div>
                <div>
                  <div className="text-sm font-medium text-slate-700 mb-1">
                    审核意见{reviewRequireReason ? "（驳回必填）" : "（可选）"}
                  </div>
                  <Input
                    value={reviewComment}
                    onChange={(e) => setReviewComment(e.target.value)}
                    placeholder="通过说明或驳回原因"
                  />
                </div>
              </div>
              <div className="px-5 py-3 border-t border-slate-200 flex justify-between gap-2 bg-slate-50">
                <Button
                  onClick={() => {
                    setReviewOpen(false);
                    message.info("审核面板已收起，可点击顶部「打开审核面板」再次打开");
                  }}
                >
                  先去邮件核对
                </Button>
                <div className="flex gap-2">
                  <Button
                    danger
                    loading={reviewSubmitting}
                    onClick={() => void handleResumeReview("reject")}
                  >
                    驳回
                  </Button>
                  <Button
                    type="primary"
                    loading={reviewSubmitting}
                    onClick={() => void handleResumeReview("approve")}
                  >
                    通过并继续
                  </Button>
                </div>
              </div>
            </div>
          </div>,
          document.body
        )}

      <Modal
        title={`流程全览 · ${workflowName || "未命名流程"}`}
        open={canvasExpandOpen}
        onCancel={() => setCanvasExpandOpen(false)}
        footer={null}
        width="92vw"
        centered
        destroyOnClose
        styles={{ body: { height: "72vh", padding: 0 } }}
      >
        <div className="h-[72vh] overflow-hidden border-t border-slate-200">
          <ReactFlowProvider>
            <WorkflowExpandGraph nodes={nodes} edges={edges} />
          </ReactFlowProvider>
        </div>
      </Modal>
      </>
      )}
    </div>
  );
}

function WorkflowExpandGraph({
  nodes,
  edges
}: {
  nodes: Node<WorkflowNodeData>[];
  edges: Edge[];
}) {
  const { fitView } = useReactFlow();

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void fitView({ padding: 0.2, duration: 280 });
    }, 50);
    return () => window.clearTimeout(timer);
  }, [edges, fitView, nodes]);

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable={false}
      panOnDrag
      zoomOnScroll
      fitView
      fitViewOptions={{ padding: 0.2 }}
      className="bg-[#f8fafc] h-full w-full"
      proOptions={{ hideAttribution: true }}
    >
      <Background gap={18} size={1} color="#e2e8f0" />
      <Controls showInteractive={false} />
    </ReactFlow>
  );
}

export default function WorkflowPage() {
  return (
    <ReactFlowProvider>
      <WorkflowCanvasInner />
    </ReactFlowProvider>
  );
}
