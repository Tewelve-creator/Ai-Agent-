import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Background,
  Controls,
  EdgeLabelRenderer,
  MarkerType,
  ReactFlow,
  ReactFlowProvider,
  getSmoothStepPath,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
  Handle,
  Position
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import "./collaboration-flow.css";
import { Button, Modal, Progress, Tag, message } from "antd";
import {
  ApartmentOutlined,
  ExpandAltOutlined,
  FileExcelOutlined,
  FilePptOutlined,
  MailOutlined,
  ReadOutlined,
  RobotOutlined
} from "@ant-design/icons";
import type {
  CollaborationTopology,
  TopologyAgentNode,
  TopologyEdge
} from "../../services/agents";

const STATUS_TAG: Record<string, { color: string; text: string }> = {
  running: { color: "processing", text: "运行中" },
  done: { color: "success", text: "已完成" },
  pending: { color: "default", text: "等待中" }
};

const ICON_MAP: Record<string, ReactNode> = {
  orchestrator: <RobotOutlined className="text-blue-600" />,
  excel_agent: <FileExcelOutlined className="text-emerald-600" />,
  rag_agent: <ReadOutlined className="text-teal-600" />,
  ppt_agent: <FilePptOutlined className="text-orange-500" />,
  email_agent: <MailOutlined className="text-sky-600" />,
  browser_agent: <ApartmentOutlined className="text-violet-500" />,
  calendar_agent: <ApartmentOutlined className="text-indigo-500" />,
  default: <ApartmentOutlined className="text-slate-500" />
};

/** 下游依赖：有依赖的 Agent 放第二层，形成分叉图 */
const DEPENDS_ON: Record<string, string> = {
  ppt_agent: "excel_agent",
  calendar_agent: "email_agent"
};

const NODE_W = 220;
const GAP_X = 270;
const GAP_Y = 170;
const ORCH_Y = 40;
const BASE_CENTER_X = 420;
const DEFAULT_ZOOM = 0.92;

/** 连线画出时长 / 节点淡入时长（需与 CSS 大致一致） */
const EDGE_DRAW_MS = 1400;
const NODE_ENTER_MS = 780;
const STEP_HOLD_MS = 520;

type AppearPhase = "ghost" | "enter" | "show";

type RevealNode = TopologyAgentNode & { appearPhase?: AppearPhase };
type RevealEdge = TopologyEdge & { drawing?: boolean };

type AgentFlowData = RevealNode & Record<string, unknown>;

type DrawEdgeData = {
  label?: string;
  peer?: boolean;
  drawing?: boolean;
  animKey?: string;
  [key: string]: unknown;
};

function AgentFlowCard({ data }: NodeProps) {
  const node = data as AgentFlowData;
  const status = STATUS_TAG[node.status] ?? STATUS_TAG.pending;
  const icon = ICON_MAP[node.id] ?? ICON_MAP.default;
  const phase: AppearPhase = node.appearPhase ?? "show";
  const border =
    node.status === "running"
      ? "border-blue-400 shadow-md"
      : node.status === "done"
        ? "border-emerald-200"
        : "border-slate-200";

  const phaseClass =
    phase === "ghost" ? "is-ghost" : phase === "enter" ? "is-enter" : "is-show";

  return (
    <div
      className={`ma-flow-node w-[220px] rounded-xl border bg-white px-3 py-2.5 ${border} ${phaseClass}`}
    >
      <Handle type="target" position={Position.Top} className="!bg-slate-300 !w-2 !h-2 !border-0" />
      <Handle
        id="side-target"
        type="target"
        position={Position.Left}
        className="!bg-slate-300 !w-2 !h-2 !border-0"
      />
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="h-8 w-8 rounded-full bg-slate-50 flex items-center justify-center shrink-0">
            {icon}
          </span>
          <div className="min-w-0">
            <div className="text-sm font-semibold text-slate-800 truncate">{node.name}</div>
            <div className="text-[11px] text-slate-400 truncate">{node.role}</div>
          </div>
        </div>
        <Tag className="!m-0 shrink-0" color={status.color}>
          {status.text}
        </Tag>
      </div>
      <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
        <span>{node.duration}</span>
        {node.progress && <span className="text-blue-600">{node.progress}</span>}
      </div>
      {node.kind === "orchestrator" && (
        <Progress
          percent={Math.min(95, 40 + (node.progress ? 20 : 0))}
          size="small"
          showInfo={false}
          className="!mt-1 !mb-0"
          strokeColor="#3b82f6"
        />
      )}
      {node.output && (
        <div className="mt-2 rounded-md bg-slate-50 px-2 py-1 text-[11px] text-slate-600 truncate">
          输出: {node.output}
        </div>
      )}
      <Handle type="source" position={Position.Bottom} className="!bg-slate-300 !w-2 !h-2 !border-0" />
      <Handle
        id="side-source"
        type="source"
        position={Position.Right}
        className="!bg-slate-300 !w-2 !h-2 !border-0"
      />
    </div>
  );
}

/** 流程线：用 rAF 驱动 dashoffset，从 0 一点点延伸到终点 */
function DrawEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  data,
  markerEnd
}: EdgeProps) {
  const edgeData = (data || {}) as DrawEdgeData;
  const peer = Boolean(edgeData.peer);
  const drawing = edgeData.drawing === true;
  const pathRef = useRef<SVGPathElement>(null);
  const [length, setLength] = useState(0);
  /** 0 = 未画出，1 = 画满 */
  const [offsetRatio, setOffsetRatio] = useState(drawing ? 1 : 0);

  const [path, labelX, labelY] = getSmoothStepPath({
    sourceX,
    sourceY,
    targetX,
    targetY,
    sourcePosition,
    targetPosition,
    borderRadius: 16
  });

  // 测量路径长度
  useLayoutEffect(() => {
    const el = pathRef.current;
    if (!el) return;
    setLength(Math.max(el.getTotalLength(), 1));
  }, [path]);

  // 真正从 0 画到满：直接改 strokeDashoffset，不用依赖 CSS transition（更稳）
  useEffect(() => {
    if (!length) return;

    if (!drawing) {
      setOffsetRatio(0);
      return;
    }

    setOffsetRatio(1);
    let raf = 0;
    const start = performance.now();
    const duration = EDGE_DRAW_MS;

    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      // ease-out cubic
      const eased = 1 - (1 - t) ** 3;
      setOffsetRatio(1 - eased);
      if (t < 1) {
        raf = requestAnimationFrame(tick);
      }
    };

    // 等一帧，确保 dasharray=length、offset=length 已上屏，再开始收短
    raf = requestAnimationFrame(() => {
      raf = requestAnimationFrame(tick);
    });

    return () => cancelAnimationFrame(raf);
  }, [drawing, length, id, edgeData.animKey]);

  const stroke = drawing ? "#2563eb" : peer ? "#a78bfa" : "#64748b";
  const dashOffset = length * offsetRatio;
  const labelVisible = offsetRatio < 0.45 || !drawing;
  const ready = length > 0;

  return (
    <>
      {/* 底轨：淡灰虚线，衬托蓝色实线一点点盖过去 */}
      {drawing && ready && (
        <path
          d={path}
          fill="none"
          stroke="#cbd5e1"
          strokeWidth={2}
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeDasharray="4 6"
          opacity={0.6}
        />
      )}
      <path
        ref={pathRef}
        d={path}
        className="ma-flow-edge-path"
        fill="none"
        stroke={stroke}
        strokeWidth={drawing ? 2.75 : peer ? 1.6 : 2.25}
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeDasharray={ready ? length : 1}
        strokeDashoffset={ready ? dashOffset : drawing ? 1 : 0}
        opacity={ready ? 1 : 0}
        markerEnd={offsetRatio < 0.12 || !drawing ? (markerEnd as string | undefined) : undefined}
      />
      {edgeData.label && (
        <EdgeLabelRenderer>
          <div
            className={`ma-flow-edge-label ${labelVisible ? "is-visible" : ""}`}
            style={{
              position: "absolute",
              transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
              fontSize: 11,
              color: drawing ? "#2563eb" : "#64748b",
              background: "rgba(248,250,252,0.95)",
              padding: "1px 6px",
              borderRadius: 4,
              border: `1px solid ${drawing ? "#bfdbfe" : "#e2e8f0"}`
            }}
          >
            {edgeData.label}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

const nodeTypes = { agentCard: AgentFlowCard };
const edgeTypes = { drawEdge: DrawEdge };

/** 分叉拓扑：总控扇出 → 并行 Agent；依赖挂下层；同层横向协同 */
function toComplexTopology(topology: CollaborationTopology): CollaborationTopology {
  const orch =
    topology.nodes.find((n) => n.id === "orchestrator" || n.kind === "orchestrator") ??
    topology.nodes[0];
  if (!orch) return topology;

  const agents = topology.nodes.filter((n) => n.id !== orch.id);
  const ids = new Set(agents.map((a) => a.id));

  const roots = agents.filter((a) => {
    const parent = DEPENDS_ON[a.id];
    return !parent || !ids.has(parent);
  });
  const deps = agents.filter((a) => {
    const parent = DEPENDS_ON[a.id];
    return Boolean(parent && ids.has(parent));
  });

  const nodes: TopologyAgentNode[] = [
    { ...orch, layer: 0 },
    ...roots.map((a) => ({ ...a, layer: 1 })),
    ...deps.map((a) => ({ ...a, layer: 2 }))
  ];

  const edges: TopologyEdge[] = [];

  for (const agent of roots) {
    edges.push({
      id: `e_orch_${agent.id}`,
      source: orch.id,
      target: agent.id,
      label: "调度"
    });
  }

  for (let i = 0; i < roots.length - 1; i++) {
    edges.push({
      id: `e_peer_${roots[i].id}_${roots[i + 1].id}`,
      source: roots[i].id,
      target: roots[i + 1].id,
      label: "协同",
      kind: "peer"
    });
  }

  for (const agent of deps) {
    const parentId = DEPENDS_ON[agent.id];
    edges.push({
      id: `e_dep_${parentId}_${agent.id}`,
      source: parentId,
      target: agent.id,
      label: "传递"
    });
  }

  if (agents.length === 1 && edges.length === 0) {
    edges.push({
      id: `e_orch_${agents[0].id}`,
      source: orch.id,
      target: agents[0].id,
      label: "调度"
    });
  }

  return { nodes, edges };
}

function layoutPositions(topology: CollaborationTopology): Record<string, { x: number; y: number }> {
  const byLayer: Record<number, TopologyAgentNode[]> = {};
  for (const n of topology.nodes) {
    const layer = n.layer ?? 0;
    byLayer[layer] = byLayer[layer] || [];
    byLayer[layer].push(n);
  }

  const positions: Record<string, { x: number; y: number }> = {};
  const layers = Object.keys(byLayer)
    .map(Number)
    .sort((a, b) => a - b);

  for (const layer of layers) {
    const row = byLayer[layer];
    const totalW = (row.length - 1) * GAP_X;
    row.forEach((item, index) => {
      const offsetX = layer === 2 ? GAP_X * 0.35 : 0;
      positions[item.id] = {
        x: BASE_CENTER_X - NODE_W / 2 - totalW / 2 + index * GAP_X + offsetX,
        y: ORCH_Y + layer * GAP_Y
      };
    });
  }
  return positions;
}

function layoutTopology(topology: CollaborationTopology): {
  nodes: Node<AgentFlowData>[];
  edges: Edge[];
} {
  // 不要再 toComplexTopology：会丢掉 reveal 阶段的 drawing / appearPhase
  const positions = layoutPositions(topology);

  const flowNodes: Node<AgentFlowData>[] = topology.nodes.map((item) => {
    const reveal = item as RevealNode;
    return {
      id: item.id,
      type: "agentCard",
      position: positions[item.id] ?? { x: BASE_CENTER_X - NODE_W / 2, y: ORCH_Y },
      data: {
        ...item,
        appearPhase: reveal.appearPhase ?? "show"
      },
      draggable: true
    };
  });

  const flowEdges: Edge[] = topology.edges.map((edge) => {
    const reveal = edge as RevealEdge;
    const peer = edge.kind === "peer";
    const drawing = reveal.drawing === true;
    return {
      id: edge.id,
      source: edge.source,
      target: edge.target,
      sourceHandle: peer ? "side-source" : undefined,
      targetHandle: peer ? "side-target" : undefined,
      type: "drawEdge",
      data: {
        label: edge.label,
        peer,
        drawing,
        // 强制每次进入 drawing 时重建动画实例
        animKey: drawing ? `${edge.id}-draw` : `${edge.id}-static`
      },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: peer ? "#a78bfa" : "#3b82f6",
        width: 18,
        height: 18
      }
    };
  });

  return { nodes: flowNodes, edges: flowEdges };
}

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isPlaceholderTopology(topology: CollaborationTopology | null): boolean {
  if (!topology) return false;
  return topology.nodes.length === 1 && topology.nodes[0]?.id === "orchestrator";
}

/** 展开顺序：先画线（目标节点透明占位）→ 再淡入节点 → 运行 → 完成 */
function buildRevealSteps(graph: CollaborationTopology): Array<{
  nodes: RevealNode[];
  edges: RevealEdge[];
}> {
  const orch = graph.nodes.find((n) => n.id === "orchestrator" || n.kind === "orchestrator");
  if (!orch) return [{ nodes: graph.nodes, edges: graph.edges }];

  const nodeMap = new Map(graph.nodes.map((n) => [n.id, n]));
  const dispatchEdges = graph.edges.filter((e) => e.source === orch.id);
  const depEdges = graph.edges.filter((e) => e.source !== orch.id && e.kind !== "peer");
  const peerEdges = graph.edges.filter((e) => e.kind === "peer");

  const steps: Array<{ nodes: RevealNode[]; edges: RevealEdge[] }> = [];
  const visibleNodeIds = new Set<string>([orch.id]);
  const visibleEdgeIds = new Set<string>();
  const phaseMap = new Map<string, AppearPhase>([[orch.id, "show"]]);
  const drawingEdges = new Set<string>();

  const snapshot = (): { nodes: RevealNode[]; edges: RevealEdge[] } => ({
    nodes: graph.nodes
      .filter((n) => visibleNodeIds.has(n.id))
      .map((n) => {
        const phase = phaseMap.get(n.id) ?? "show";
        if (n.id === orch.id) {
          const doneCount = [...visibleNodeIds].filter(
            (id) => id !== orch.id && (phaseMap.get(id) === "show" || phaseMap.get(id) === "enter")
          ).length;
          const total = graph.nodes.length - 1;
          return {
            ...n,
            appearPhase: "show" as AppearPhase,
            status: doneCount >= total ? "done" : "running",
            progress: total ? `${Math.min(doneCount, total)}/${total}` : n.progress
          };
        }
        return { ...n, appearPhase: phase };
      }),
    edges: graph.edges
      .filter((e) => visibleEdgeIds.has(e.id))
      .map((e) => ({
        ...e,
        drawing: drawingEdges.has(e.id)
      }))
  });

  steps.push({
    nodes: [
      {
        ...orch,
        status: "running",
        progress: "规划中…",
        output: null,
        appearPhase: "show"
      }
    ],
    edges: []
  });

  const appendEdgeThenNode = (edge: TopologyEdge) => {
    const target = nodeMap.get(edge.target);
    if (!target) return;

    // 1) 目标先透明占位 + 连线开始从 0 画出
    visibleEdgeIds.add(edge.id);
    visibleNodeIds.add(target.id);
    phaseMap.set(target.id, "ghost");
    drawingEdges.add(edge.id);
    steps.push({
      nodes: snapshot().nodes.map((n) =>
        n.id === edge.source
          ? {
              ...n,
              status: "running",
              progress: n.kind === "orchestrator" ? "向下调度…" : "输出中…"
            }
          : n.id === target.id
            ? { ...n, status: "pending", progress: "", output: null, appearPhase: "ghost" }
            : n
      ),
      edges: snapshot().edges
    });

    // 2) 线画完后，节点淡入
    drawingEdges.delete(edge.id);
    phaseMap.set(target.id, "enter");
    steps.push({
      nodes: snapshot().nodes.map((n) =>
        n.id === target.id
          ? { ...n, status: "pending", progress: "接入中…", output: null, appearPhase: "enter" }
          : n
      ),
      edges: snapshot().edges
    });

    // 3) 节点运行
    phaseMap.set(target.id, "show");
    steps.push({
      nodes: snapshot().nodes.map((n) =>
        n.id === target.id
          ? { ...n, status: "running", progress: "执行中…", output: null, appearPhase: "show" }
          : n
      ),
      edges: snapshot().edges
    });

    // 4) 节点完成
    steps.push({
      nodes: snapshot().nodes.map((n) =>
        n.id === target.id
          ? {
              ...n,
              status: "done",
              progress: target.progress,
              output: target.output,
              appearPhase: "show"
            }
          : n.id === edge.source && n.kind !== "orchestrator"
            ? { ...n, status: "done" }
            : n
      ),
      edges: snapshot().edges
    });
  };

  for (const edge of dispatchEdges) appendEdgeThenNode(edge);
  for (const edge of depEdges) appendEdgeThenNode(edge);

  for (const edge of peerEdges) {
    if (!visibleNodeIds.has(edge.source) || !visibleNodeIds.has(edge.target)) continue;
    visibleEdgeIds.add(edge.id);
    drawingEdges.add(edge.id);
    steps.push(snapshot());
    drawingEdges.delete(edge.id);
    steps.push(snapshot());
  }

  steps.push({
    nodes: graph.nodes.map((n) => ({ ...n, appearPhase: "show" as AppearPhase })),
    edges: graph.edges.map((e) => ({ ...e, drawing: false }))
  });
  return steps;
}

function useProgressiveTopology(
  topology: CollaborationTopology | null,
  flowKey: number
): { displayed: CollaborationTopology | null; revealStep: number } {
  const [displayed, setDisplayed] = useState<CollaborationTopology | null>(topology);
  const [revealStep, setRevealStep] = useState(0);

  useEffect(() => {
    if (!topology) {
      setDisplayed(null);
      setRevealStep(0);
      return;
    }

    if (isPlaceholderTopology(topology)) {
      setDisplayed({
        nodes: topology.nodes.map((n) => ({ ...n, appearPhase: "show" } as RevealNode)),
        edges: topology.edges
      });
      setRevealStep(0);
      return;
    }

    const graph = toComplexTopology(topology);
    const steps = buildRevealSteps(graph);
    let cancelled = false;

    const run = async () => {
      for (let i = 0; i < steps.length; i++) {
        if (cancelled) return;
        const step = steps[i];
        setDisplayed({
          nodes: step.nodes,
          edges: step.edges
        });
        setRevealStep(i);

        const hasDrawing = step.edges.some((e) => e.drawing);
        const hasEnter = step.nodes.some((n) => n.appearPhase === "enter");
        const hasGhost = step.nodes.some((n) => n.appearPhase === "ghost");
        const isFirst = i === 0;

        if (isFirst) {
          await sleep(620);
        } else if (hasDrawing || hasGhost) {
          await sleep(EDGE_DRAW_MS + 80);
        } else if (hasEnter) {
          await sleep(NODE_ENTER_MS + 60);
        } else {
          await sleep(STEP_HOLD_MS);
        }
      }
    };

    void run();
    return () => {
      cancelled = true;
    };
  }, [topology, flowKey]);

  return { displayed, revealStep };
}

/** 单节点不放大；多节点 fitView 且 maxZoom=1 */
function ViewportHelper({
  flowKey,
  revealStep,
  nodeCount,
  enabled
}: {
  flowKey: number;
  revealStep: number;
  nodeCount: number;
  enabled: boolean;
}) {
  const { fitView, setCenter } = useReactFlow();

  useEffect(() => {
    if (!enabled) return;
    const timer = window.setTimeout(() => {
      if (nodeCount <= 1) {
        void setCenter(BASE_CENTER_X, ORCH_Y + 80, { zoom: DEFAULT_ZOOM, duration: 320 });
      } else {
        // 仅在节点数量变化时缓缓适配，避免每一步都「跳镜头」
        void fitView({ padding: 0.24, maxZoom: 1, minZoom: 0.45, duration: 520 });
      }
    }, 80);
    return () => window.clearTimeout(timer);
  }, [enabled, fitView, setCenter, flowKey, nodeCount]);

  return null;
}

interface TopologyGraphProps {
  topology: CollaborationTopology;
  flowKey: number;
  revealStep?: number;
  className?: string;
  lockZoom?: boolean;
}

function TopologyGraph({
  topology,
  flowKey,
  revealStep = 0,
  className,
  lockZoom = false
}: TopologyGraphProps) {
  const { nodes, edges } = useMemo(() => layoutTopology(topology), [topology]);
  const { fitView } = useReactFlow();

  // 弹窗全览：打开后自动适配完整画布
  useEffect(() => {
    if (!lockZoom) return;
    const timer = window.setTimeout(() => {
      void fitView({ padding: 0.2, maxZoom: 1, minZoom: 0.35, duration: 280 });
    }, 80);
    return () => window.clearTimeout(timer);
  }, [lockZoom, fitView, topology]);

  return (
    <div className="h-full w-full min-h-[280px]">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        defaultViewport={{ x: 120, y: 40, zoom: DEFAULT_ZOOM }}
        minZoom={0.35}
        maxZoom={1.2}
        fitView={lockZoom}
        fitViewOptions={{ padding: 0.2, maxZoom: 1 }}
        nodesDraggable
        nodesConnectable={false}
        elementsSelectable
        proOptions={{ hideAttribution: true }}
        className={className ?? "bg-[#f3f5f8] h-full w-full"}
      >
        <ViewportHelper
          flowKey={flowKey}
          revealStep={revealStep}
          nodeCount={nodes.length}
          enabled={!lockZoom}
        />
        <Background gap={20} size={1} color="#e2e8f0" />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}

interface CollaborationFlowProps {
  topology: CollaborationTopology | null;
  flowKey?: number;
}

function CollaborationFlowBody({ topology, flowKey = 0 }: CollaborationFlowProps) {
  const [modalOpen, setModalOpen] = useState(false);
  const { displayed: displayedTopology, revealStep } = useProgressiveTopology(topology, flowKey);
  const hasTopology = Boolean(displayedTopology && displayedTopology.nodes.length > 0);
  const fullGraph = useMemo(
    () => (topology && topology.nodes.length ? toComplexTopology(topology) : null),
    [topology]
  );

  const openFullCanvas = () => {
    if (!hasTopology || !fullGraph) {
      message.info("请先点击「开始协同」生成流程图");
      return;
    }
    setModalOpen(true);
  };

  return (
    <>
      <div className="shrink-0 flex items-center justify-between px-4 py-2 border-b border-slate-200 bg-white">
        <div className="text-sm font-semibold text-slate-800">协同流程</div>
        <Button size="small" icon={<ExpandAltOutlined />} onClick={openFullCanvas}>
          展开全部
        </Button>
      </div>
      <div className="flex-1 min-h-0 relative">
        {!hasTopology ? (
          <div className="h-full min-h-[280px] flex items-center justify-center text-slate-400 text-sm">
            点击「开始协同」后：总控保持正常大小，再分叉连线并逐个生成节点
          </div>
        ) : (
          <TopologyGraph
            key={flowKey}
            topology={displayedTopology!}
            flowKey={flowKey}
            revealStep={revealStep}
          />
        )}
      </div>

      <Modal
        title="协同流程 · 完整画布"
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        footer={null}
        width="92vw"
        centered
        destroyOnClose
        styles={{ body: { height: "72vh", padding: 0 } }}
      >
        {fullGraph ? (
          <div className="h-[72vh] overflow-hidden border-t border-slate-200">
            <ReactFlowProvider>
              <TopologyGraph
                topology={fullGraph}
                flowKey={flowKey + 1000}
                className="bg-[#f3f5f8] h-full"
                lockZoom
              />
            </ReactFlowProvider>
          </div>
        ) : null}
      </Modal>
    </>
  );
}

export default function CollaborationFlow({ topology, flowKey }: CollaborationFlowProps) {
  return (
    <div className="h-full min-h-0 rounded-xl border border-slate-200 overflow-hidden bg-[#f3f5f8] flex flex-col">
      <ReactFlowProvider>
        <CollaborationFlowBody topology={topology} flowKey={flowKey} />
      </ReactFlowProvider>
    </div>
  );
}
