import {
  ApiOutlined,
  ApartmentOutlined,
  AppstoreOutlined,
  BarChartOutlined,
  BellOutlined,
  CalendarOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  DatabaseOutlined,
  DeleteOutlined,
  FilePptOutlined,
  FundOutlined,
  HistoryOutlined,
  GlobalOutlined,
  HomeOutlined,
  MailOutlined,
  MenuOutlined,
  RobotOutlined,
  QuestionCircleOutlined,
  ReadOutlined,
  SafetyCertificateOutlined,
  SearchOutlined,
  SettingOutlined,
  ShareAltOutlined,
  TableOutlined,
  ThunderboltOutlined,
  UploadOutlined,
  UserOutlined,
  SendOutlined
} from "@ant-design/icons";
import {
  Avatar,
  Badge,
  Checkbox,
  Drawer,
  Dropdown,
  Grid,
  Input,
  Layout,
  Menu,
  Modal,
  Tag,
  Tooltip,
  Typography,
  message as antMessage
} from "antd";
import type { MenuProps } from "antd";
import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { useBootstrapUserPrefs } from "../../stores/prefsBootstrap";
import { useUserPrefsStore } from "../../stores/userPrefs";
import { deleteTask, updateTask } from "../../services/assistant";
import { useAssistantStore } from "../../stores/assistant";
import { useAuthStore } from "../../stores/auth";
import { useLayoutStore } from "../../stores/layout";
import {
  startNotificationPolling,
  startRealtimeNotifications,
  stopNotificationPolling,
  stopRealtimeNotifications,
  useNotificationStore,
  type AppNotification
} from "../../stores/notifications";
import { useVideoMeetingUiStore } from "../../stores/videoMeeting";
import { clearOwnerAuth } from "../../utils/ownerId";
import { canAccessPath } from "../../constants/roles";
import RoleOnboarding from "./RoleOnboarding";
import FeatureCoach from "./FeatureCoach";

const CalendarPage = lazy(() => import("../../pages/Calendar"));

const { Sider, Header, Content } = Layout;

type MenuItem = Required<MenuProps>["items"][number];

const ALL_MENU_ITEMS: MenuItem[] = [
  { key: "/home", icon: <HomeOutlined />, label: "工作台" },
  { key: "/tutorial", icon: <ReadOutlined />, label: "新手教程" },
  { key: "/operations", icon: <FundOutlined />, label: "运营与治理" },
  { key: "/memory", icon: <HistoryOutlined />, label: "企业智能记忆" },
  { key: "/collaboration", icon: <ShareAltOutlined />, label: "多人协同办公" },
  {
    type: "group",
    label: "智能办公",
    children: [
      { key: "/assistant", icon: <RobotOutlined />, label: "AI 办公助手" },
      { key: "/email", icon: <MailOutlined />, label: "邮件 Agent" },
      { key: "/workflow", icon: <ApartmentOutlined />, label: "智能处理 / 待审" },
      { key: "/dispatch", icon: <SendOutlined />, label: "任务交办" },
      { key: "/multi-agent", icon: <ThunderboltOutlined />, label: "复杂任务 / 协同" },
      { key: "/calendar", icon: <CalendarOutlined />, label: "日程管理" },
      { key: "/oa", icon: <SafetyCertificateOutlined />, label: "OA 审批" },
      { key: "/attendance", icon: <ClockCircleOutlined />, label: "考勤中心" }
    ]
  },
  {
    type: "group",
    label: "Agent 能力",
    children: [
      { key: "/rag", icon: <DatabaseOutlined />, label: "AI 知识库 (RAG)" },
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
      { key: "/integration", icon: <AppstoreOutlined />, label: "系统集成" },
      { key: "/viz", icon: <BarChartOutlined />, label: "数据可视化" },
      { key: "/settings", icon: <SettingOutlined />, label: "系统设置" }
    ]
  }
];

function filterMenuItems(items: MenuItem[], permissions: string[] | undefined): MenuItem[] {
  const out: MenuItem[] = [];
  for (const item of items) {
    if (!item) continue;
    if (item.type === "group" && "children" in item && Array.isArray(item.children)) {
      const children = filterMenuItems(item.children as MenuItem[], permissions);
      if (children.length) out.push({ ...item, children });
      continue;
    }
    const key = "key" in item ? String(item.key || "") : "";
    if (key.startsWith("/") && !canAccessPath(permissions, key)) continue;
    out.push(item);
  }
  return out;
}

const userMenuItems = (
  onProfile: () => void,
  onLogout: () => void
): MenuProps["items"] => [
  { key: "profile", label: "个人中心", onClick: onProfile },
  { type: "divider" },
  { key: "logout", label: "退出登录", danger: true, onClick: onLogout }
];

function notificationIcon(kind: AppNotification["kind"]) {
  if (kind === "ppt") return <FilePptOutlined className="text-orange-500" />;
  if (kind === "upload") return <UploadOutlined className="text-emerald-500" />;
  if (kind === "share") return <ShareAltOutlined className="text-blue-500" />;
  if (kind === "multi_agent") return <ThunderboltOutlined className="text-violet-500" />;
  if (kind === "workflow") return <SafetyCertificateOutlined className="text-amber-500" />;
  return <CheckCircleOutlined className="text-slate-400" />;
}

export default function MainLayout() {
  useBootstrapUserPrefs();
  const navigate = useNavigate();
  const location = useLocation();
  const compactSidebar = useUserPrefsStore((s) => s.compact_sidebar);
  const { siderCollapsed, setSiderCollapsed, toggleSider } = useLayoutStore();
  const screens = Grid.useBreakpoint();
  const isMobile = screens.md === false;
  const user = useAuthStore((s) => s.user);
  const [onboardingOpen, setOnboardingOpen] = useState(false);
  const logout = useAuthStore((s) => s.logout);
  const menuItems = useMemo(
    () => filterMenuItems(ALL_MENU_ITEMS, user?.permissions),
    [user?.permissions]
  );

  const notifications = useNotificationStore((s) => s.items);
  const unreadCount = useNotificationStore((s) => s.items.filter((n) => !n.read).length);
  const markRead = useNotificationStore((s) => s.markRead);
  const markAllRead = useNotificationStore((s) => s.markAllRead);
  const taskCenterOpen = useNotificationStore((s) => s.taskCenterOpen);
  const setTaskCenterOpen = useNotificationStore((s) => s.setTaskCenterOpen);

  const tasks = useAssistantStore((s) => s.tasks);
  const setTasks = useAssistantStore((s) => s.setTasks);

  const pendingTaskCount = useMemo(() => tasks.filter((t) => !t.done).length, [tasks]);
  const multiAgentNotices = useMemo(
    () => notifications.filter((n) => n.kind === "multi_agent").slice(0, 8),
    [notifications]
  );
  const workflowNotices = useMemo(
    () => notifications.filter((n) => n.kind === "workflow").slice(0, 5),
    [notifications]
  );
  const taskCenterBadge =
    pendingTaskCount +
    notifications.filter(
      (n) => !n.read && (n.kind === "multi_agent" || n.kind === "workflow")
    ).length;

  const meetingActive = useVideoMeetingUiStore((s) => s.sessionActive);
  const isCalendar = location.pathname.startsWith("/calendar");
  const keepCalendarMounted = isCalendar || meetingActive;

  const isFullBleed =
    location.pathname.startsWith("/assistant") ||
    location.pathname.startsWith("/ppt") ||
    location.pathname.startsWith("/email") ||
    location.pathname.startsWith("/calendar") ||
    location.pathname.startsWith("/oa");

  useEffect(() => {
    if (isMobile) setSiderCollapsed(true);
  }, [isMobile, setSiderCollapsed]);

  // 服务端通知准实时：登录后立即拉取并轮询，退出时停止
  useEffect(() => {
    if (user?.phone) {
      startNotificationPolling(15000);
      return () => stopNotificationPolling();
    }
    stopNotificationPolling();
    return undefined;
  }, [user?.phone]);

  // 实时通知通道：WebSocket 常连，审批事件由服务端主动推送（轮询作为兜底）
  useEffect(() => {
    if (!user?.phone) {
      stopRealtimeNotifications();
      return undefined;
    }
    void startRealtimeNotifications();
    return () => stopRealtimeNotifications();
  }, [user?.phone]);

  const handleLogout = () => {
    clearOwnerAuth();
    try {
      useAssistantStore.getState().resetSession();
    } catch {
      /* ignore */
    }
    logout();
    navigate("/login", { replace: true });
  };

  const openNotificationLink = (n: AppNotification) => {
    markRead(n.id);
    if (n.link) {
      navigate(n.link);
      return;
    }
    if (n.kind === "ppt") navigate("/ppt");
    else if (n.kind === "multi_agent") navigate("/multi-agent");
    else if (n.kind === "workflow") navigate("/workflow");
    else if (n.kind === "share" || n.kind === "chat" || n.kind === "upload") navigate("/assistant");
  };

  const notificationMenu = (
    <div className="w-[340px] max-h-[420px] overflow-auto bg-white rounded-2xl shadow-lg border border-[#e4e9f2]">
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
          {notifications.slice(0, 10).map((n) => (
            <button
              key={n.id}
              type="button"
              className={`w-full text-left px-3 py-2.5 flex gap-2.5 hover:bg-[#f5f8ff] border-b border-[#f5f7fb] last:border-0 ${
                n.read ? "opacity-70" : ""
              }`}
              onClick={() => openNotificationLink(n)}
            >
              <div className="mt-0.5 shrink-0">{notificationIcon(n.kind)}</div>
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
    <Layout className={`app-shell h-screen max-h-screen overflow-hidden ${location.pathname === "/home" ? "app-shell-home" : ""}`.trim()}>
      <Sider
        collapsible
        collapsed={siderCollapsed}
        onCollapse={setSiderCollapsed}
        trigger={null}
        width={isMobile ? 280 : compactSidebar ? 200 : 232}
        collapsedWidth={isMobile ? 0 : compactSidebar ? 64 : 72}
        theme="dark"
        className={`app-sider ${isMobile ? "app-sider-mobile" : ""} ${compactSidebar ? "compact-sider" : ""}`}
      >
        <div className={`app-brand h-[72px] flex items-center gap-3 ${siderCollapsed ? "px-4 justify-center" : "px-5"}`}>
          <Tooltip title="双击收起 / 展开导航" mouseEnterDelay={0.4}>
            <div
              className="app-brand-mark app-brand-toggle"
              role="button"
              tabIndex={0}
              aria-label="双击收起或展开导航"
              aria-expanded={!siderCollapsed}
              onDoubleClick={toggleSider}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  toggleSider();
                }
              }}
            >
              <span />
              <span />
              <span />
            </div>
          </Tooltip>
          {!siderCollapsed && (
            <div className="min-w-0">
              <Typography.Text strong className="!text-[15px] !text-white block leading-tight tracking-[0.03em]">
                AIOFFICE
              </Typography.Text>
              <div className="text-[10px] text-slate-400 truncate uppercase tracking-[0.15em]">Agent OS · Enterprise</div>
            </div>
          )}
        </div>

        <Menu
          mode="inline"
          selectedKeys={[location.pathname]}
          items={menuItems}
          onClick={({ key }) => {
            if (typeof key === "string" && key.startsWith("/")) {
              navigate(key);
              if (isMobile) setSiderCollapsed(true);
            }
          }}
          className="app-nav border-0 px-2"
          style={{ background: "transparent" }}
        />

      </Sider>

      {isMobile && !siderCollapsed && (
        <button
          type="button"
          className="app-sider-mask"
          aria-label="关闭导航"
          onClick={() => setSiderCollapsed(true)}
        />
      )}

      <Layout className="min-w-0 !bg-transparent !h-screen max-h-screen overflow-hidden flex flex-col">
        <Header className="app-header !px-6 !h-[72px] !leading-none flex items-center justify-between gap-4 shrink-0 z-20">
          <div className="flex items-center gap-3 flex-1 min-w-0">
            {/* 桌面端：收起/展开统一由双击左上角 Logo 触发；移动端抽屉仍需此入口 */}
            {isMobile && (
              <Tooltip title="收起 / 展开导航（也可双击左上角 Logo）" mouseEnterDelay={0.4}>
                <button
                  type="button"
                  className="app-icon-button h-9 w-9 flex items-center justify-center"
                  onClick={toggleSider}
                  aria-label="收起或展开导航"
                >
                  <MenuOutlined />
                </button>
              </Tooltip>
            )}
            <Input
              allowClear
              prefix={<SearchOutlined className="text-slate-400" />}
              placeholder="搜索功能、任务或知识库"
              className="app-global-search !max-w-xl"
            />
          </div>

          <div className="flex items-center gap-4 shrink-0">
            <Tooltip title="新手教程">
              <button type="button" className="app-icon-button h-9 w-9" onClick={() => setOnboardingOpen(true)}>
                <QuestionCircleOutlined className="text-base" />
              </button>
            </Tooltip>
            <Dropdown popupRender={() => notificationMenu} trigger={["click"]} placement="bottomRight">
            <Tooltip title="消息通知">
                <Badge count={unreadCount} size="small" overflowCount={99}>
                  <button type="button" className="app-icon-button h-9 w-9">
                    <BellOutlined className="text-base" />
                  </button>
                </Badge>
              </Tooltip>
            </Dropdown>
            <Tooltip title="任务中心">
              <Badge count={taskCenterBadge} size="small" overflowCount={99}>
                <button
                  type="button"
                  className="app-header-action h-9 px-3 text-sm flex items-center gap-1.5"
                  onClick={() => setTaskCenterOpen(true)}
                >
                  <AppstoreOutlined />
                  <span className="hidden lg:inline">任务中心</span>
                </button>
              </Badge>
            </Tooltip>
            <Tag
              icon={<ApiOutlined />}
              color="success"
              className="app-service-status !m-0 !px-2.5 !py-0.5 !rounded-full !border-0 !bg-emerald-50 !text-emerald-600"
            >
              服务在线
            </Tag>
            <Dropdown
              menu={{
                items: userMenuItems(() => navigate("/profile"), handleLogout)
              }}
              placement="bottomRight"
            >
              <button type="button" className="app-user-chip flex items-center gap-2 h-10 pl-1 pr-3">
                <Avatar size={30} icon={<UserOutlined />} className="!bg-[#2457E6]" />
                <span className="text-sm text-slate-700 hidden sm:inline">
                  {user?.name || "用户"}
                </span>
                {user?.roleLabel ? (
                  <span className="hidden md:inline text-[11px] font-semibold text-[#246BFE] bg-[#eef4ff] rounded-full px-2 py-0.5">
                    {user.roleLabel}
                  </span>
                ) : null}
              </button>
            </Dropdown>
          </div>
        </Header>

        <Content
          data-testid="app-content"
          className={
            isFullBleed
              ? "app-content flex-1 min-h-0 overflow-hidden p-0"
              : "app-content flex-1 min-h-0 overflow-auto p-6"
          }
        >
          {/* 会议进行中跨路由保活：切到 AI 办公助手等页面时不卸载 Calendar/WebRTC */}
          {keepCalendarMounted ? (
            <div
              className={isCalendar ? "h-full min-h-0" : undefined}
              style={
                isCalendar
                  ? { height: "100%" }
                  : {
                      position: "fixed",
                      width: 1,
                      height: 1,
                      opacity: 0,
                      overflow: "hidden",
                      pointerEvents: "none",
                      zIndex: -1
                    }
              }
              aria-hidden={!isCalendar}
            >
              <Suspense fallback={null}>
                <CalendarPage />
              </Suspense>
            </div>
          ) : null}
          {!isCalendar ? <Outlet /> : null}
        </Content>
      </Layout>

      <Drawer
        title="任务中心"
        open={taskCenterOpen}
        onClose={() => setTaskCenterOpen(false)}
        size={400}
      >
        {workflowNotices.length > 0 && (
          <div className="mb-4">
            <div className="text-xs font-semibold text-slate-600 mb-2">智能处理待办</div>
            <div className="space-y-2">
              {workflowNotices.map((n) => (
                <button
                  key={n.id}
                  type="button"
                  className="w-full text-left rounded-xl border border-amber-100 bg-amber-50/60 px-3 py-2.5 hover:border-amber-200 transition"
                  onClick={() => {
                    setTaskCenterOpen(false);
                    openNotificationLink(n);
                  }}
                >
                  <div className="flex items-center gap-2">
                    <SafetyCertificateOutlined className="text-amber-600 shrink-0" />
                    <span className="text-sm text-slate-800 truncate">{n.title}</span>
                    {!n.read && (
                      <span className="h-1.5 w-1.5 rounded-full bg-[#246BFE] shrink-0" />
                    )}
                  </div>
                  <div className="text-xs text-slate-500 mt-1 truncate pl-6">{n.desc}</div>
                  <div className="text-[11px] text-amber-700 mt-1 pl-6">去待审中心审核 →</div>
                </button>
              ))}
            </div>
          </div>
        )}

        {multiAgentNotices.length > 0 && (
          <div className="mb-4">
            <div className="text-xs font-semibold text-slate-600 mb-2">复杂任务 / 协同</div>
            <div className="space-y-2">
              {multiAgentNotices.map((n) => (
                <button
                  key={n.id}
                  type="button"
                  className="w-full text-left rounded-xl border border-[#eef2f8] bg-[#f7f9fc] px-3 py-2.5 hover:border-blue-200 transition"
                  onClick={() => {
                    setTaskCenterOpen(false);
                    openNotificationLink(n);
                  }}
                >
                  <div className="flex items-center gap-2">
                    <ThunderboltOutlined className="text-violet-500 shrink-0" />
                    <span className="text-sm text-slate-800 truncate">{n.title}</span>
                    {!n.read && (
                      <span className="h-1.5 w-1.5 rounded-full bg-[#246BFE] shrink-0" />
                    )}
                  </div>
                  <div className="text-xs text-slate-400 mt-1 truncate pl-6">{n.desc}</div>
                  <div className="text-[11px] text-blue-600 mt-1 pl-6">点击查看结果 →</div>
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="text-xs text-slate-400 mb-3">
          助手待办与协同通知汇总；点击可跳转到对应功能页
        </div>

        {tasks.length === 0 && multiAgentNotices.length === 0 && workflowNotices.length === 0 ? (
          <div className="py-10 text-center text-sm text-slate-400">
            暂无待办。可在助手对话中提取任务，或在多 Agent 页面运行协同任务。
            <div className="mt-3 flex flex-col gap-2 items-center">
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
              <button
                type="button"
                className="text-[#246BFE] text-sm hover:underline"
                onClick={() => {
                  setTaskCenterOpen(false);
                  navigate("/multi-agent");
                }}
              >
                前往复杂任务协同
              </button>
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            {tasks.map((t) => (
              <div
                key={t.id}
                className="flex items-start gap-2 rounded-xl border border-[#eef2f8] bg-[#f7f9fc] px-3 py-2.5"
              >
                <Checkbox
                  checked={t.done}
                  onChange={(e) => {
                    const done = e.target.checked;
                    setTasks(tasks.map((x) => (x.id === t.id ? { ...x, done } : x)));
                    updateTask(t.id, { done }).catch(() => antMessage.error("任务状态更新失败"));
                  }}
                />
                <div className="min-w-0 flex-1">
                  <div className={`text-sm ${t.done ? "text-slate-400 line-through" : "text-slate-700"}`}>
                    {t.text}
                  </div>
                  <div className="mt-1 flex flex-wrap gap-2 text-xs text-slate-400">
                    <Tag color="blue" className="!m-0 !text-[10px]">{t.team}</Tag>
                    <span>{t.owner}</span>
                    <span>{t.due}</span>
                  </div>
                </div>
                <button
                  type="button"
                  className="text-slate-300 hover:text-red-500 transition-colors"
                  title="删除任务"
                  onClick={() => {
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
                >
                  <DeleteOutlined />
                </button>
              </div>
            ))}
          </div>
        )}
      </Drawer>
      <RoleOnboarding open={onboardingOpen} onClose={() => setOnboardingOpen(false)} />
      <FeatureCoach />
    </Layout>
  );
}
