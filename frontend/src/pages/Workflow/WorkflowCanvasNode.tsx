import { Handle, Position, type NodeProps } from "@xyflow/react";
import { NODE_COLOR_MAP } from "./constants";
import type { WorkflowNodeData } from "./types";

const STATUS_STYLE: Record<
  NonNullable<WorkflowNodeData["runStatus"]>,
  { border: string; ring: string; badge: string; badgeText: string }
> = {
  idle: { border: "#e2e8f0", ring: "", badge: "", badgeText: "" },
  running: {
    border: "#2563eb",
    ring: "ring-2 ring-blue-400 ring-offset-1 animate-pulse",
    badge: "bg-blue-600",
    badgeText: "执行中"
  },
  success: {
    border: "#16a34a",
    ring: "ring-2 ring-emerald-300 ring-offset-1",
    badge: "bg-emerald-600",
    badgeText: "完成"
  },
  error: {
    border: "#dc2626",
    ring: "ring-2 ring-red-300 ring-offset-1",
    badge: "bg-red-600",
    badgeText: "失败"
  }
};

export default function WorkflowCanvasNode({ data, selected }: NodeProps) {
  const nodeData = data as WorkflowNodeData;
  const color = NODE_COLOR_MAP[nodeData.nodeType] ?? "#64748b";
  const runStatus = nodeData.runStatus ?? "idle";
  const statusStyle = STATUS_STYLE[runStatus];

  const borderColor =
    runStatus !== "idle" ? statusStyle.border : selected ? color : "#e2e8f0";

  return (
    <div
      className={`relative min-w-[168px] rounded-xl border bg-white px-3 py-2.5 shadow-sm transition ${
        selected && runStatus === "idle" ? "ring-2 ring-offset-1" : ""
      } ${statusStyle.ring}`}
      style={{
        borderColor,
        boxShadow:
          selected && runStatus === "idle" ? `0 0 0 1px ${color}33` : undefined
      }}
    >
      {statusStyle.badgeText && (
        <span
          className={`absolute -top-2 -right-2 rounded px-1.5 py-0.5 text-[10px] text-white ${statusStyle.badge}`}
        >
          {statusStyle.badgeText}
        </span>
      )}
      <Handle type="target" position={Position.Top} className="!h-2.5 !w-2.5 !bg-slate-400 !border-0" />
      <div className="flex items-center gap-2">
        <span className="h-2.5 w-2.5 rounded-full shrink-0" style={{ backgroundColor: color }} />
        <div className="min-w-0">
          <div className="text-sm font-medium text-slate-800 truncate">{nodeData.label}</div>
          <div className="text-[11px] text-slate-400 truncate">
            {nodeData.description || nodeData.nodeType}
          </div>
        </div>
      </div>
      <Handle type="source" position={Position.Bottom} className="!h-2.5 !w-2.5 !bg-slate-400 !border-0" />
    </div>
  );
}
