export type TaskStatus = "queued" | "running" | "success" | "failed" | "waiting";

export interface TaskResult<T = unknown> {
  task_id: string;
  agent: string;
  status: TaskStatus;
  output: T;
  artifacts: Array<{ name: string; url: string }>;
  next_action: string | null;
}
