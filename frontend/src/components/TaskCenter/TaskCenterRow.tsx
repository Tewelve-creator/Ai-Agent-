import { DeleteOutlined, EditOutlined } from "@ant-design/icons";
import { Button, Checkbox, Input, message as antMessage } from "antd";
import { useEffect, useRef, useState } from "react";
import type { ExtractedTask } from "../../types/assistant";
import { buildTaskMetaLine, taskMetaToForm } from "../../utils/taskMeta";

export type TaskEditForm = { owner: string; team: string; due: string };

export default function TaskCenterRow({
  task,
  initialEditing = false,
  onToggleDone,
  onDelete,
  onSaveMeta,
  onEditEnd
}: {
  task: ExtractedTask;
  initialEditing?: boolean;
  onToggleDone: (done: boolean) => void;
  onDelete: () => void;
  onSaveMeta: (form: TaskEditForm) => Promise<void>;
  onEditEnd?: () => void;
}) {
  const rowRef = useRef<HTMLDivElement>(null);
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState<TaskEditForm>(() => taskMetaToForm(task));

  const metaLine = buildTaskMetaLine(task);

  useEffect(() => {
    if (initialEditing) {
      setForm(taskMetaToForm(task));
      setEditing(true);
      rowRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }, [initialEditing, task]);

  const stopEditing = () => {
    setForm(taskMetaToForm(task));
    setEditing(false);
    onEditEnd?.();
  };

  const startEdit = () => {
    setForm(taskMetaToForm(task));
    setEditing(true);
  };

  const submitEdit = async () => {
    setSaving(true);
    try {
      await onSaveMeta(form);
      setEditing(false);
      onEditEnd?.();
      antMessage.success("任务信息已更新");
    } catch {
      antMessage.error("保存失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div ref={rowRef} className="rounded-xl border border-[#eef2f8] bg-[#f7f9fc] px-3 py-2.5">
      <div className="flex items-start gap-2">
        <Checkbox className="mt-0.5" checked={task.done} onChange={(e) => onToggleDone(e.target.checked)} />
        <div className="min-w-0 flex-1">
          <div className={`text-sm leading-snug ${task.done ? "text-slate-400 line-through" : "text-slate-700"}`}>
            {task.text}
          </div>
          {!editing ? (
            metaLine ? (
              <div className="mt-1 text-xs text-slate-500">{metaLine}</div>
            ) : (
              <div className="mt-1 text-xs text-slate-400">未指定负责人与截止时间</div>
            )
          ) : (
            <div className="mt-2 space-y-2">
              <Input
                size="small"
                placeholder="负责人"
                value={form.owner}
                onChange={(e) => setForm((f) => ({ ...f, owner: e.target.value }))}
              />
              <Input
                size="small"
                placeholder="截止时间，如 本周五 / 5/28"
                value={form.due}
                onChange={(e) => setForm((f) => ({ ...f, due: e.target.value }))}
              />
              <Input
                size="small"
                placeholder="负责团队"
                value={form.team}
                onChange={(e) => setForm((f) => ({ ...f, team: e.target.value }))}
              />
              <div className="flex gap-2">
                <Button type="primary" size="small" loading={saving} onClick={() => void submitEdit()}>
                  保存
                </Button>
                <Button size="small" disabled={saving} onClick={stopEditing}>
                  取消
                </Button>
              </div>
            </div>
          )}
        </div>
        {!editing ? (
          <div className="flex shrink-0 gap-1">
            <button
              type="button"
              className="text-slate-300 hover:text-[#246BFE] transition-colors p-1"
              title="编辑任务信息"
              onClick={startEdit}
            >
              <EditOutlined />
            </button>
            <button
              type="button"
              className="text-slate-300 hover:text-red-500 transition-colors p-1"
              title="删除任务"
              onClick={onDelete}
            >
              <DeleteOutlined />
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
