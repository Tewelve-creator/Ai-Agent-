import { NODE_LIBRARY } from "./constants";
import type { WorkflowNodeType } from "./types";

const GROUP_TITLE = {
  basic: "基础节点",
  ai: "AI 能力节点",
  action: "动作节点"
} as const;

interface NodeLibraryPanelProps {
  onDragStart: (event: React.DragEvent, type: WorkflowNodeType) => void;
}

export default function NodeLibraryPanel({ onDragStart }: NodeLibraryPanelProps) {
  const groups = ["basic", "ai", "action"] as const;

  return (
    <aside className="w-[220px] shrink-0 border-r border-slate-200 bg-white overflow-auto">
      <div className="px-4 py-3 border-b border-slate-100">
        <div className="text-sm font-semibold text-slate-800">节点库</div>
        <div className="text-xs text-slate-400 mt-1">拖拽到画布添加节点</div>
      </div>
      <div className="p-3 space-y-4">
        {groups.map((group) => (
          <div key={group}>
            <div className="text-xs font-medium text-slate-500 mb-2 px-1">{GROUP_TITLE[group]}</div>
            <div className="space-y-2">
              {NODE_LIBRARY.filter((item) => item.group === group).map((item) => (
                <div
                  key={item.type}
                  draggable
                  onDragStart={(event) => onDragStart(event, item.type)}
                  className="cursor-grab active:cursor-grabbing rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 hover:border-slate-300 hover:bg-white transition"
                >
                  <div className="flex items-center gap-2">
                    <span className="h-2 w-2 rounded-full" style={{ backgroundColor: item.color }} />
                    <span className="text-sm text-slate-800">{item.label}</span>
                  </div>
                  <div className="text-[11px] text-slate-400 mt-1 pl-4">{item.description}</div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </aside>
  );
}
