import type { ExtractedTask } from "../types/assistant";

export const TASK_OWNER_PLACEHOLDERS = new Set(["待分配", ""]);
export const TASK_TEAM_PLACEHOLDERS = new Set(["待分配", ""]);
export const TASK_DUE_PLACEHOLDERS = new Set(["待定", ""]);

export function taskMetaValue(value: string | undefined, placeholders: Set<string>): string | null {
  const v = (value ?? "").trim();
  if (!v || placeholders.has(v)) return null;
  return v;
}

export function buildTaskMetaLine(task: Pick<ExtractedTask, "owner" | "team" | "due">): string | null {
  const parts: string[] = [];
  const owner = taskMetaValue(task.owner, TASK_OWNER_PLACEHOLDERS);
  const due = taskMetaValue(task.due, TASK_DUE_PLACEHOLDERS);
  const team = taskMetaValue(task.team, TASK_TEAM_PLACEHOLDERS);
  if (owner) parts.push(`负责人 ${owner}`);
  if (due) parts.push(`截止 ${due}`);
  if (team) parts.push(team);
  return parts.length ? parts.join(" · ") : null;
}

export function hasTaskMeta(task: Pick<ExtractedTask, "owner" | "team" | "due">): boolean {
  return buildTaskMetaLine(task) !== null;
}

/** 编辑表单：占位默认值显示为空，便于用户填写 */
export function taskMetaToForm(task: Pick<ExtractedTask, "owner" | "team" | "due">) {
  return {
    owner: taskMetaValue(task.owner, TASK_OWNER_PLACEHOLDERS) ?? "",
    team: taskMetaValue(task.team, TASK_TEAM_PLACEHOLDERS) ?? "",
    due: taskMetaValue(task.due, TASK_DUE_PLACEHOLDERS) ?? ""
  };
}
