import { Button, Tag } from "antd";
import type { WorkflowTemplate } from "./templates";
import { WORKFLOW_TEMPLATES } from "./templates";

const BADGE_META: Record<
  WorkflowTemplate["badge"],
  { color: string; text: string }
> = {
  recommended: { color: "blue", text: "推荐" },
  verified: { color: "green", text: "可跑" },
  compliance: { color: "orange", text: "合规" }
};

interface TemplateCenterProps {
  onApply: (template: WorkflowTemplate) => void;
}

export default function TemplateCenter({ onApply }: TemplateCenterProps) {
  return (
    <div className="min-h-[400px] rounded-xl border border-slate-200 bg-white p-5">
      <div className="mb-4">
        <div className="text-base font-semibold text-slate-800">模板中心</div>
        <p className="mt-1 text-sm text-slate-500">
          预置可复用流程：一键载入画布后按需改配置再运行。适合重复性高的邮件处理；一次性复杂任务请用多
          Agent。
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {WORKFLOW_TEMPLATES.map((tpl) => {
          const badge = BADGE_META[tpl.badge];
          return (
            <div
              key={tpl.id}
              className="flex flex-col border border-slate-200 bg-slate-50/80 p-4 hover:border-slate-300 hover:bg-white transition"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="text-sm font-semibold text-slate-800">{tpl.name}</div>
                <Tag color={badge.color} className="m-0 shrink-0">
                  {badge.text}
                </Tag>
              </div>
              <div className="mt-1 text-xs text-emerald-700">{tpl.statusLabel}</div>
              <p className="mt-2 text-sm text-slate-600 leading-relaxed">{tpl.scenario}</p>

              <div className="mt-3">
                <div className="text-[11px] font-medium text-slate-500 mb-1.5">节点链路</div>
                <div className="flex flex-wrap gap-1">
                  {tpl.chain.map((step, i) => (
                    <span key={`${tpl.id}-${step}`} className="inline-flex items-center gap-1">
                      {i > 0 && <span className="text-slate-300 text-[10px]">→</span>}
                      <span className="rounded bg-white border border-slate-200 px-1.5 py-0.5 text-[11px] text-slate-700">
                        {step}
                      </span>
                    </span>
                  ))}
                </div>
              </div>

              <div className="mt-3 flex-1">
                <div className="text-[11px] font-medium text-slate-500 mb-1">前置条件</div>
                <ul className="space-y-1 text-[11px] text-slate-500 list-disc pl-4">
                  {tpl.prerequisites.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>

              <Button
                type="primary"
                className="mt-4 w-full"
                onClick={() => onApply(tpl)}
              >
                使用此模板
              </Button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
