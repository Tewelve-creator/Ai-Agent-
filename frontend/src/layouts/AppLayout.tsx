import {
  ApartmentOutlined,
  BarChartOutlined,
  CalendarOutlined,
  CheckCircleOutlined,
  CloudOutlined,
  DatabaseOutlined,
  DeleteOutlined,
  EditOutlined,
  FilePptOutlined,
  GlobalOutlined,
  HomeOutlined,
  MailOutlined,
  MessageOutlined,
  RobotOutlined,
  SafetyCertificateOutlined,
  SettingOutlined,
  ShareAltOutlined,
  TableOutlined,
  ThunderboltOutlined,
  UploadOutlined,
  UserOutlined
} from "@ant-design/icons";
import { Avatar, Badge, Button, Checkbox, Drawer, Dropdown, Input, Layout, Menu, Modal, Tag, message as antMessage } from "antd";
import type { MenuProps } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { deleteTask, updateTask } from "../services/assistant";
import { useAssistantStore } from "../stores/assistant";
import { useNotificationStore, type AppNotification } from "../stores/notifications";
import type { ExtractedTask } from "../types/assistant";
import { buildTaskMetaLine, taskMetaToForm } from "../utils/taskMeta";

const { Sider, Header, Content } = Layout;

type MenuItem = Required<MenuProps>["items"][number];

const items: MenuItem[] = [
  { key: "/home", icon: <HomeOutlined />, label: "首页" },
  {
    type: "group",
    label: "AI 办公",
    children: [
      { key: "/assistant", icon: <RobotOutlined />, label: "AI 办公助手" },
      { key: "/email", icon: <MailOutlined />, label: "邮件 Agent" },
      { key: "/calendar", icon: <CalendarOutlined />, label: "日程管理" },
      { key: "/oa", icon: <SafetyCertificateOutlined />, label: "OA 办公管理" }
    ]
  },
  {
    type: "group",
    label: "AI 能力",
    children: [
      { key: "/rag", icon: <DatabaseOutlined />, label: "AI 知识库 RAG" },
      { key: "/workflow", icon: <ApartmentOutlined />, label: "工作流管理" },
      { key: "/multi-agent", icon: <ThunderboltOutlined />, label: "多 Agent 协同" },
      { key: "/excel", icon: <TableOutlined />, label: "Excel Agent" },
      { key: "/ppt", icon: <FilePptOutlined />, label: "PPT Agent" },
      { key: "/data", icon: <BarChartOutlined />, label: "数据分析" },
      { key: "/browser-agent", icon: <GlobalOutlined />, label: "浏览器 Agent" }
    ]
  },
  {
    type: "group",
    label: "系统与集成",
    children: [
      { key: "/integration", icon: <CloudOutlined />, label: "系统集成" },
      { key: "/viz", icon: <BarChartOutlined />, label: "数据可视化" },
      { key: "/settings", icon: <SettingOutlined />, label: "系统设置" }
    ]
  }
];

const FULL_BLEED = new Set(["/", "/assistant", "/ppt"]);

function kindIcon(kind: AppNotification["kind"]) {
  if (kind === "ppt") return <FilePptOutlined className="text-red-400" />;
  if (kind === "upload") return <UploadOutlined className="text-emerald-500" />;
  if (kind === "share") return <ShareAltOutlined className="text-blue-500" />;
  return <CheckCircleOutlined className="text-slate-400" />;
}

type TaskEditForm = { owner: string; team: string; due: string };

function TaskCenterRow({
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

  const cancelEdit = () => {
    stopEditing();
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
        <Checkbox
          className="mt-0.5"
          checked={task.done}
          onChange={(e) => onToggleDone(e.target.checked)}
        />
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
                <Button size="small" disabled={saving} onClick={cancelEdit}>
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

export default function AppLayout() {
  const location = useLocation();
  const navigate = useNavigate();
  const selected = location.pathname === "/" ? "/" : `/${location.pathname.split("/")[1]}`;
  const bleed = FULL_BLEED.has(selected);

  const notifications = useNotificationStore((s) => s.items);
  const unreadCount = useNotificationStore((s) => s.items.filter((n) => !n.read).length);
  const markRead = useNotificationStore((s) => s.markRead);
  const markAllRead = useNotificationStore((s) => s.markAllRead);
  const taskCenterOpen = useNotificationStore((s) => s.taskCenterOpen);
  const taskCenterEditId = useNotificationStore((s) => s.taskCenterEditId);
  const setTaskCenterOpen = useNotificationStore((s) => s.setTaskCenterOpen);
  const openTaskCenter = useNotificationStore((s) => s.openTaskCenter);

  const tasks = useAssistantStore((s) => s.tasks);
  const setTasks = useAssistantStore((s) => s.setTasks);
  const pendingCount = useMemo(() => tasks.filter((t) => !t.done).length, [tasks]);

  if (typeof document !== "undefined") {
    document.title = "AI Agent 智能自动化办公系统";
  }

  const notificationMenu = (
    <div className="w-[320px] max-h-[360px] overflow-auto bg-white rounded-lg shadow-lg border border-[#e8eef7]">
      <div className="flex items-center justify-between px-3 py-2 border-b border-[#eef2f8]">
        <span className="text-sm font-semibold text-slate-800">消息通知</span>
        <button
          type="button"
          className="text-xs text-[#246BFE] hover:underline disabled:text-slate-300"
          disabled={unreadCount === 0}
          onClick={() => markAllRead()}
        >
          全部已读
        </button>
      </div>
      {notifications.length === 0 ? (
        <div className="px-3 py-8 text-center text-xs text-slate-400">暂无通知</div>
      ) : (
        <div className="py-1">
          {notifications.slice(0, 8).map((n) => (
            <button
              key={n.id}
              type="button"
              className={`w-full text-left px-3 py-2.5 flex gap-2.5 hover:bg-[#f5f8ff] border-b border-[#f5f7fb] last:border-0 ${
                n.read ? "opacity-70" : ""
              }`}
              onClick={() => {
                markRead(n.id);
                if (n.link) navigate(n.link);
                else if (n.kind === "ppt") navigate("/ppt");
                else if (n.kind === "multi_agent") navigate("/multi-agent");
                else if (n.kind === "workflow") navigate("/workflow");
                else if (n.kind === "share" || n.kind === "chat" || n.kind === "upload") navigate("/assistant");
              }}
            >
              <div className="mt-0.5 shrink-0">{kindIcon(n.kind)}</div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  {!n.read && <span className="h-1.5 w-1.5 rounded-full bg-[#246BFE] shrink-0" />}
                  <span className="text-sm font-medium text-slate-800 truncate">{n.title}</span>
                </div>
                <div className="text-xs text-slate-400 truncate mt-0.5">{n.desc}</div>
              </div>
              <span className="text-[11px] text-slate-400 shrink-0">{n.time}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );

  return (
    <Layout className="h-screen max-h-screen overflow-hidden bg-[#f3f6fb]">
      <Sider
        width={232}
        theme="light"
        className="!bg-white border-r border-[#e8eef7] !h-screen overflow-y-auto overflow-x-hidden"
      >
        <div
          className="h-16 px-3 flex items-center border-b border-[#eef2f8] cursor-pointer"
          onClick={() => navigate("/")}
        >
          <div className="flex items-center gap-2">
            <img src="/favicon.svg" alt="AI Agent" className="w-10 h-10" />
            <div className="flex flex-col">
              <span className="text-sm font-semibold text-gray-800 leading-tight">AI Agent</span>
              <span className="text-xs text-gray-500 leading-tight">智能自动化办公系统</span>
            </div>
          </div>
        </div>
        <Menu
          mode="inline"
          selectedKeys={[selected]}
          items={items}
          onClick={({ key }) => navigate(key)}
          className="border-0 pt-2 px-1 text-[13px]"
        />
      </Sider>
      <Layout className="min-w-0 !h-screen max-h-screen overflow-hidden flex flex-col">
        <Header className="!bg-white !px-6 !h-16 !leading-[64px] border-b border-[#e8eef7] flex items-center gap-4 shrink-0 z-20">
          <Input.Search
            allowClear
            placeholder="搜索功能、任务、知识库..."
            className="max-w-xl flex-1"
          />
          <div className="ml-auto flex items-center gap-4 text-slate-600">
            <Dropdown
              dropdownRender={() => notificationMenu}
              trigger={["click"]}
              placement="bottomRight"
            >
              <Badge count={unreadCount} size="small" overflowCount={99}>
                <MessageOutlined className="text-lg cursor-pointer hover:text-[#246BFE]" />
              </Badge>
            </Dropdown>
            <button
              type="button"
              className="text-sm cursor-pointer hover:text-[#246BFE] inline-flex items-center gap-1"
              onClick={() => openTaskCenter()}
            >
              任务中心
              {pendingCount > 0 && (
                <Badge count={pendingCount} size="small" className="!ml-0.5" />
              )}
            </button>
            <Tag color="success" className="!m-0 !px-2 !rounded-full">
              API 状态 正常
            </Tag>
            <div className="flex items-center gap-2 pl-2 border-l border-slate-200">
              <Avatar size={32} icon={<UserOutlined />} className="!bg-[#246BFE]" />
              <div className="leading-tight">
                <div className="text-sm font-medium">Admin</div>
                <div className="text-[11px] text-slate-400">超级管理员</div>
              </div>
            </div>
          </div>
        </Header>
        <Content
          className={
            bleed
              ? "p-0 bg-[#f3f6fb] flex-1 min-h-0 overflow-hidden"
              : "p-6 bg-[#f3f6fb] flex-1 min-h-0 overflow-auto"
          }
        >
          <Outlet />
        </Content>
      </Layout>

      <Drawer
        title="任务中心"
        open={taskCenterOpen}
        onClose={() => setTaskCenterOpen(false)}
        width={400}
      >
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
    </Layout>
  );
}
