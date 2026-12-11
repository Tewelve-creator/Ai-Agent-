import { Drawer, Modal, message as antMessage } from "antd";
import { useNavigate } from "react-router-dom";
import { deleteTask, updateTask } from "../../services/assistant";
import { useAssistantStore } from "../../stores/assistant";
import { useNotificationStore } from "../../stores/notifications";
import TaskCenterRow from "./TaskCenterRow";

export default function TaskCenterDrawer() {
  const navigate = useNavigate();
  const taskCenterOpen = useNotificationStore((s) => s.taskCenterOpen);
  const taskCenterEditId = useNotificationStore((s) => s.taskCenterEditId);
  const setTaskCenterOpen = useNotificationStore((s) => s.setTaskCenterOpen);

  const tasks = useAssistantStore((s) => s.tasks);
  const setTasks = useAssistantStore((s) => s.setTasks);

  return (
    <Drawer title="任务中心" open={taskCenterOpen} onClose={() => setTaskCenterOpen(false)} width={400}>
      <div className="text-xs text-slate-400 mb-3">
        来自 AI 办公助手「本次会话」任务提取，不另建业务库
      </div>
      {tasks.length === 0 ? (
        <div className="py-10 text-center text-sm text-slate-400">
          暂无任务。在助手对话中生成待办后会出现在这里。
          <div className="mt-3">
            <button
              type="button"
              className="text-[#246BFE] text-sm hover:underline"
              onClick={() => {
                setTaskCenterOpen(false);
                navigate("/assistant");
              }}
            >
              前往 AI 办公助手
            </button>
          </div>
        </div>
      ) : (
        <div className="space-y-2 max-h-[calc(100vh-180px)] overflow-auto pr-1">
          {tasks.map((t) => (
            <TaskCenterRow
              key={t.id}
              task={t}
              initialEditing={taskCenterEditId === t.id}
              onEditEnd={() => {
                if (taskCenterEditId === t.id) {
                  useNotificationStore.setState({ taskCenterEditId: null });
                }
              }}
              onToggleDone={(done) => {
                setTasks(tasks.map((x) => (x.id === t.id ? { ...x, done } : x)));
                updateTask(t.id, { done }).catch(() => antMessage.error("任务状态更新失败"));
              }}
              onDelete={() => {
                Modal.confirm({
                  title: "删除任务",
                  content: `确定删除「${t.text}」吗？`,
                  okText: "删除",
                  okType: "danger",
                  cancelText: "取消",
                  onOk: async () => {
                    try {
                      await deleteTask(t.id);
                      setTasks(tasks.filter((x) => x.id !== t.id));
                    } catch {
                      antMessage.error("删除失败");
                      throw new Error("delete failed");
                    }
                  }
                });
              }}
              onSaveMeta={async (form) => {
                const updated = await updateTask(t.id, {
                  owner: form.owner.trim(),
                  team: form.team.trim(),
                  due: form.due.trim()
                });
                setTasks(tasks.map((x) => (x.id === t.id ? { ...x, ...updated } : x)));
              }}
            />
          ))}
        </div>
      )}
    </Drawer>
  );
}
