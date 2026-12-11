const auth = require("../../utils/auth");
const workflow = require("../../utils/workflow");
const dispatchApi = require("../../utils/dispatch");
const meetingApi = require("../../utils/meeting");
const cache = require("../../utils/cache");

const HOME_TTL_MS = 45000;

const STATUS_CN = {
  dispatched: "待接收",
  claimed: "已接收",
  in_review: "办理中",
  done: "已完成",
  rejected: "已驳回",
  expired: "已超时"
};

const SHORTCUTS_BOSS = [
  { key: "task", name: "交办" },
  { key: "observe", name: "进程" },
  { key: "review", name: "待审" },
  { key: "drafts", name: "草稿" }
];

const SHORTCUTS_STAFF = [
  { key: "task", name: "待办" },
  { key: "review", name: "待审" },
  { key: "drafts", name: "草稿" },
  { key: "attendance", name: "打卡" }
];

function dueLabel(iso) {
  if (!iso) return "";
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  const diff = t - Date.now();
  if (diff < 0) {
    const h = Math.ceil(-diff / 3600000);
    return h >= 24 ? `超时 ${Math.floor(h / 24)} 天` : `超时 ${h} 小时`;
  }
  const h = Math.ceil(diff / 3600000);
  if (h < 1) return "不到 1 小时";
  if (h < 24) return `剩余 ${h} 小时`;
  return `剩余 ${Math.ceil(h / 24)} 天`;
}

function mapTaskCard(it, tag) {
  return {
    key: `t-${it.id}`,
    kind: "task",
    tag,
    id: it.id,
    title: it.title || "未命名任务",
    sub: it.dispatcher_label
      ? `来自 ${it.dispatcher_label}`
      : `→ ${it.assignee_label || "经办"}`,
    meta: dueLabel(it.due_at) || STATUS_CN[it.status] || it.status || "",
    overdue: !!it.overdue,
    priority: it.priority || "normal"
  };
}

Page({
  data: {
    isBoss: false,
    userLabel: "",
    heroTitle: "今日待办",
    heroSub: "",
    kpis: [],
    shortcuts: SHORTCUTS_STAFF,
    sections: [],
    emptyTitle: "暂无待办",
    emptyHint: "",
    meetingInvites: [],
    hasAnyTodo: false
  },

  async onShow() {
    const s0 = await auth.requireLogin();
    if (!s0) return;
    const s = auth.syncDisplayPersona() || s0;
    try {
      const isBoss = s.role === "boss";
      this.setData({
        isBoss,
        userLabel: s.userLabel || "",
        heroTitle: isBoss ? "团队今日" : "今日待办",
        heroSub: isBoss ? "交办进度与卡住事项" : "待领 · 办理中 · 待审",
        shortcuts: isBoss ? SHORTCUTS_BOSS : SHORTCUTS_STAFF,
        emptyTitle: isBoss ? "今天还没有交办动态" : "今天还没有待办",
        emptyHint: isBoss
          ? "去任务中心给下属交办一条，或等流程出现待审"
          : "上级交办会出现在「待领取」；工作流人审在底栏「待审」"
      });
      await this.loadStats();
      await this.loadMeetingInvites();
    } catch (e) {
      wx.showToast({ title: e.message || "数据加载失败", icon: "none" });
    }
  },

  async loadMeetingInvites() {
    try {
      const res = await meetingApi.listMeetingInvites(true);
      const items = (res.data && res.data.items) || [];
      this.setData({ meetingInvites: items });
    } catch (_) {
      this.setData({ meetingInvites: [] });
    }
  },

  onCopyMeetCode(e) {
    const code = (e.currentTarget.dataset && e.currentTarget.dataset.code) || "";
    if (!code) return;
    wx.setClipboardData({
      data: String(code),
      success: () => wx.showToast({ title: "已复制会议号", icon: "none" })
    });
  },

  async onAckMeet(e) {
    const id = (e.currentTarget.dataset && e.currentTarget.dataset.id) || "";
    if (!id) return;
    try {
      await meetingApi.ackMeetingInvite(id);
      await this.loadMeetingInvites();
    } catch (err) {
      wx.showToast({ title: err.message || "失败", icon: "none" });
    }
  },

  onOpenMeetingInvite(e) {
    const code = (e.currentTarget.dataset && e.currentTarget.dataset.code) || "";
    if (code) {
      wx.setClipboardData({
        data: String(code),
        success: () =>
          wx.showModal({
            title: "会议邀请",
            content: `会议号 ${code}\n已复制。请到 PC 日历「视频会议」输入会议号加入。`,
            showCancel: false
          })
      });
    }
  },

  async loadStats(force = false) {
    const isBoss = this.data.isBoss;
    const app = getApp();
    const oid = (app.globalData && app.globalData.ownerId) || "anon";
    const cacheKey = `home:${isBoss ? "boss" : "staff"}:${oid}`;

    if (!force) {
      const hit = cache.get(cacheKey);
      if (hit && hit.data) {
        this.setData(hit.data);
      }
    }

    try {
      const payload = isBoss
        ? await this._fetchBossHome()
        : await this._fetchStaffHome();
      this.setData(payload);
      cache.set(cacheKey, payload, HOME_TTL_MS);
    } catch (e) {
      console.warn(e);
    }
  },

  async _fetchBossHome() {
    const [mine, waiting, running] = await Promise.all([
      dispatchApi.listDispatches("dispatched").catch(() => ({ data: { items: [] } })),
      workflow.listObserveRuns(20, "waiting_human").catch(() => ({ data: { items: [] } })),
      workflow.listObserveRuns(20, "running").catch(() => ({ data: { items: [] } }))
    ]);
    const dispatched = (mine.data && mine.data.items) || [];
    const paused = (waiting.data && waiting.data.items) || [];
    const runs = (running.data && running.data.items) || [];
    const openTasks = dispatched.filter((t) =>
      ["dispatched", "claimed", "in_review"].includes(t.status)
    );
    const overdue = openTasks.filter((t) => t.overdue);

    const sections = [
      {
        key: "overdue",
        title: "超时需催",
        desc: `${overdue.length} 条`,
        tone: "warn",
        items: overdue.slice(0, 5).map((it) => mapTaskCard(it, "超时"))
      },
      {
        key: "dispatch",
        title: "进行中的交办",
        desc: `${openTasks.length} 条`,
        tone: "brown",
        items: openTasks.slice(0, 6).map((it) =>
          mapTaskCard(it, STATUS_CN[it.status] || "交办")
        )
      },
      {
        key: "review",
        title: "流程待审卡住",
        desc: `${paused.length} 条`,
        tone: "amber",
        items: paused.slice(0, 5).map((it) => ({
          key: `w-${it.task_id}`,
          kind: "review",
          tag: "待审",
          id: it.task_id,
          title: it.name || "待审流程",
          sub: "工作流暂停 · 需人审",
          meta: "去处理",
          overdue: false
        }))
      },
      {
        key: "running",
        title: "流程进行中",
        desc: `${runs.length} 条`,
        tone: "teal",
        items: runs.slice(0, 4).map((it) => ({
          key: `o-${it.task_id}`,
          kind: "run",
          tag: "进程",
          id: it.task_id,
          title: it.name || "流程运行中",
          sub: it.task_id || "",
          meta: "观测",
          overdue: false
        }))
      }
    ].filter((s) => s.items.length > 0);

    return {
      kpis: [
        { key: "dispatched", label: "交办中", value: openTasks.length, tone: "brown" },
        { key: "waiting", label: "待审", value: paused.length, tone: "amber" },
        { key: "overdue", label: "超时", value: overdue.length, tone: "warn" }
      ],
      sections,
      hasAnyTodo: sections.length > 0
    };
  },

  async _fetchStaffHome() {
    const [rev, inbox, active] = await Promise.all([
      workflow.listPendingReviews(20).catch(() => ({ data: { items: [] } })),
      dispatchApi.listDispatches("inbox").catch(() => ({ data: { items: [] } })),
      dispatchApi.listDispatches("active").catch(() => ({ data: { items: [] } }))
    ]);
    const reviews = (rev.data && rev.data.items) || [];
    const tasks = (inbox.data && inbox.data.items) || [];
    const doing = (active.data && active.data.items) || [];

    const sections = [
      {
        key: "inbox",
        title: "待领取",
        desc: `${tasks.length} 条`,
        tone: "blue",
        items: tasks.slice(0, 6).map((it) => mapTaskCard(it, "待领"))
      },
      {
        key: "active",
        title: "办理中",
        desc: `${doing.length} 条`,
        tone: "teal",
        items: doing.slice(0, 6).map((it) =>
          mapTaskCard(it, STATUS_CN[it.status] || "办理中")
        )
      },
      {
        key: "review",
        title: "待我审核",
        desc: `${reviews.length} 条`,
        tone: "amber",
        items: reviews.slice(0, 6).map((it) => ({
          key: `r-${it.task_id}`,
          kind: "review",
          tag: "待审",
          id: it.task_id,
          title: it.email_subject || it.name || "待审流程",
          sub: it.name || "工作流人工审核",
          meta: "去改稿",
          overdue: false
        }))
      }
    ].filter((s) => s.items.length > 0);

    return {
      kpis: [
        { key: "inbox", label: "待领取", value: tasks.length, tone: "blue" },
        { key: "active", label: "办理中", value: doing.length, tone: "teal" },
        { key: "review", label: "待审", value: reviews.length, tone: "amber" }
      ],
      sections,
      hasAnyTodo: sections.length > 0,
      emptyTitle:
        reviews.length + tasks.length + doing.length === 0
          ? "今天还没有待办"
          : "暂无分组条目",
      emptyHint:
        reviews.length > 0
          ? `有 ${reviews.length} 条待审，也可点底栏「待审」`
          : "上级交办会出现在待领取；流程人审看「待审」"
    };
  },

  async onRefresh() {
    await this.loadStats(true);
    await this.loadMeetingInvites();
    wx.showToast({ title: "已刷新", icon: "none" });
  },

  onKpi(e) {
    const key = e.currentTarget.dataset.key;
    if (key === "review" || key === "waiting") {
      wx.switchTab({ url: "/pages/review/index" });
    } else if (key === "running") {
      wx.navigateTo({ url: "/pages/observe/index" });
    } else {
      wx.switchTab({ url: "/pages/task/index" });
    }
  },

  onShortcut(e) {
    const key = e.currentTarget.dataset.key;
    if (key === "review") wx.switchTab({ url: "/pages/review/index" });
    else if (key === "task") wx.switchTab({ url: "/pages/task/index" });
    else if (key === "drafts") wx.navigateTo({ url: "/pages/drafts/index" });
    else if (key === "observe") wx.navigateTo({ url: "/pages/observe/index" });
    else if (key === "attendance") wx.switchTab({ url: "/pages/attendance/index" });
  },

  onTodo(e) {
    const { kind, id } = e.currentTarget.dataset;
    if (kind === "review") {
      wx.navigateTo({ url: `/pages/review/detail?task_id=${id}` });
    } else if (kind === "task") {
      wx.navigateTo({ url: `/pages/task/detail?id=${id}` });
    } else if (kind === "run") {
      wx.navigateTo({ url: `/pages/observe/detail?task_id=${id}` });
    }
  },

  goTask() {
    wx.switchTab({ url: "/pages/task/index" });
  }
});
