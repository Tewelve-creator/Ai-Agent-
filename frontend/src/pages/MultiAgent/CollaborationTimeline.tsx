import { useMemo, useState } from "react";
import type { MultiAgentTimelineItem } from "../../services/agents";

const PREVIEW_COUNT = 6;

const DOT_CLASS: Record<string, string> = {
  system: "border-blue-500 bg-blue-500",
  done: "border-emerald-500 bg-emerald-500",
  running: "border-violet-500 bg-violet-500",
  pending: "border-slate-300 bg-white"
};

interface CollaborationTimelineProps {
  items: MultiAgentTimelineItem[];
}

export default function CollaborationTimeline({ items }: CollaborationTimelineProps) {
  const [expanded, setExpanded] = useState(false);

  const visible = useMemo(
    () => (expanded ? items : items.slice(0, PREVIEW_COUNT)),
    [expanded, items]
  );

  if (items.length === 0) {
    return (
      <div className="h-full min-h-[120px] rounded-lg bg-slate-50 text-slate-400 text-sm flex items-center justify-center text-center px-3">
        点击「开始协同」后展示过程
      </div>
    );
  }

  return (
    <div>
      <div className="relative pl-1">
        <div className="absolute left-[7px] top-2 bottom-2 w-px bg-slate-200" />
        <div className="space-y-4">
          {visible.map((item, index) => {
            const status = item.status || "done";
            const dot = DOT_CLASS[status] ?? DOT_CLASS.done;
            return (
              <div key={`${item.time}-${item.title}-${index}`} className="relative flex gap-3">
                <span
                  className={`relative z-10 mt-1 h-3.5 w-3.5 shrink-0 rounded-full border-2 ${dot}`}
                >
                  {status !== "pending" && (
                    <span className="absolute inset-[3px] rounded-full bg-white" />
                  )}
                </span>
                <div className="min-w-0 flex-1 pb-0.5">
                  <div className="flex items-baseline gap-3">
                    <span className="shrink-0 text-xs text-slate-400 tabular-nums">{item.time}</span>
                    <span className="text-sm font-semibold text-slate-800">{item.title}</span>
                  </div>
                  <div className="mt-0.5 pl-[68px] text-xs text-slate-500">{item.description}</div>
                </div>
              </div>
            );
          })}
        </div>
      </div>
      {items.length > PREVIEW_COUNT && (
        <button
          type="button"
          className="mt-4 w-full text-center text-sm text-blue-600 hover:text-blue-700"
          onClick={() => setExpanded((value) => !value)}
        >
          {expanded ? "收起" : "查看更多 >"}
        </button>
      )}
    </div>
  );
}
