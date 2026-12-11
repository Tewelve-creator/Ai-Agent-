import { useState } from "react";
import { RobotOutlined } from "@ant-design/icons";
import type { MockAgentCard } from "../../services/agents";

interface AgentPromptCardProps {
  prompt: string;
  plan: string[];
  selectedAgents: MockAgentCard[];
}

export default function AgentPromptCard({ prompt, plan, selectedAgents }: AgentPromptCardProps) {
  const [expanded, setExpanded] = useState(false);

  return (
    <section className="h-full min-h-0 flex flex-col">
      <div className="flex items-center justify-between mb-2 shrink-0">
        <div className="text-sm font-semibold text-slate-800">Agent 提示词</div>
      </div>
      {!prompt ? (
        <div className="flex-1 min-h-0 rounded-lg bg-slate-50 px-3 py-4 text-sm text-slate-400 flex items-center justify-center text-center">
          开始协同后，将回显总控收到的任务指令
        </div>
      ) : (
        <div className="flex-1 min-h-0 rounded-lg bg-slate-50 px-3 py-3 overflow-auto">
          <div className="flex items-center gap-2 text-sm font-medium text-slate-800">
            <RobotOutlined className="text-blue-600" />
            总控 Agent
          </div>
          <p className={`mt-2 mb-0 text-sm text-slate-700 leading-6 ${expanded ? "" : "line-clamp-4"}`}>
            {prompt}
          </p>
          {expanded && (
            <div className="mt-3 pt-3 border-t border-slate-200 text-xs text-slate-500 space-y-2">
              <div>
                <span className="font-medium text-slate-600">拆解计划：</span>
                {plan.length ? plan.join(" → ") : "尚未生成"}
              </div>
              <div>
                <span className="font-medium text-slate-600">拟调度：</span>
                {selectedAgents.length
                  ? selectedAgents.map((item) => item.name).join("、")
                  : "尚未选定"}
              </div>
            </div>
          )}
          <button
            type="button"
            className="mt-2 text-sm text-blue-600 hover:text-blue-700"
            onClick={() => setExpanded((value) => !value)}
          >
            {expanded ? "收起" : "展开详情 >"}
          </button>
        </div>
      )}
    </section>
  );
}
