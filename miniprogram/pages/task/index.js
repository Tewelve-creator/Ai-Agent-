/**
 * 任务中心 · IM 工作台
 * 下属：输入发送 + 话术模板；上级：一句话交办 + 会话工具
 */
const auth = require("../../utils/auth");
const dispatchApi = require("../../utils/dispatch");

const STATUS = {
  dispatched: "待接收",
  claimed: "已接收",
  in_review: "办理中",
  done: "已完成",
  rejected: "已驳回",
  expired: "已超时"
};

const BOX_LABEL = {
  dispatched: "我交办的",
  inbox: "待办理",
  active: "进行中"
};

const OPEN_STATUSES = new Set(["dispatched", "claimed", "in_review"]);
const COMPLETABLE = new Set(["claimed", "in_review"]);

const SCRIPT_CATALOG = {
  note: [
    { label: "进度正常", text: "【进度说明】进度正常，按期推进。" },
    { label: "材料已齐", text: "【进度说明】材料已齐，请上级确认后继续。" },
    { label: "遇卡点需延期", text: "【进度说明】推进遇卡点，申请延期并说明原因。" },
    { label: "今日已跟进", text: "【进度说明】今日已跟进相关方，等待反馈后继续。" }
  ],
  support: [
    { label: "缺材料", text: "【请求支援】缺关键材料，请协助协调对方提供。" },
    { label: "人手不够", text: "【请求支援】人手不足，请协调加派或调整范围。" },
    { label: "需改期", text: "【请求支援】当前目标难按期完成，请协助改期或调整。" },
    { label: "需上级拍板", text: "【请求支援】关键决策需上级拍板，请协助确认口径。" }
  ],
  reply: [
    { label: "已收到，马上办", text: "已收到，马上办理，稍后同步进度。" },
    { label: "请补充细节", text: "已看到任务，请再补充一下具体要求和截止期望。" },
    { label: "预计今日回复", text: "正在处理中，预计今日内给出结果。" },
    { label: "感谢提醒", text: "收到催办，正在加急处理，有进展立刻同步。" }
  ]
};

const SCRIPT_TABS = [
  { key: "note", label: "进度说明" },
  { key: "support", label: "请求支援" },
  { key: "reply", label: "常用回复" }
];

Page({
  data: {
    role: "staff",
    userLabel: "",
    jobTitle: "",
    box: "inbox",
    headerTitle: "我的待办",
    sysTip: "",
    staffTabs: [],
    items: [],
    loading: false,
    sending: false,
    draft: "",
    plusOpen: false,
    inputFocus: false,
    composerLift: false,
    panelActions: [],
    activeTaskId: "",
    activeTaskTitle: "",
    timeline: [],
    scrollInto: "",
    chatLoading: false,
    scriptTab: "note",
    scriptTabs: SCRIPT_TABS,
    scriptOptions: SCRIPT_CATALOG.note
  },

  async onShow() {
    try {
      const s = await auth.requireLogin();
      if (!s) return;
      const role = s.role === "boss" ? "boss" : "staff";
      const box =
        role === "boss"
          ? "dispatched"
          : this.data.box === "dispatched"
            ? "inbox"
            : this.data.box || "inbox";
      this.applyShell(role, s.userLabel || "", s.title || "", box);
      await this.loadList();
    } catch (e) {
      wx.showToast({ title: e.message || "登录失败", icon: "none" });
    }
  },

  onPullDownRefresh() {
    this.loadList().finally(() => wx.stopPullDownRefresh());
  },

  applyShell(role, userLabel, jobTitle, box) {
    const safeBox = role === "boss" ? "dispatched" : box === "active" ? "active" : "inbox";
    const headerTitle = role === "boss" ? BOX_LABEL.dispatched : BOX_LABEL[safeBox];
    const sysTip =
      role === "boss"
        ? `${userLabel || "上级"} · 下方一句话交办，+ 为会话工具`
        : `${userLabel || "经办"} · ${BOX_LABEL[safeBox]} · 点任务选中后发消息，左侧可挑话术`;

    const panelActions =
      role === "boss"
        ? [
            { key: "compose", label: "交办任务", icon: "/assets/icons/compose.png" },
            { key: "urge", label: "催办", icon: "/assets/icons/refresh.png" },
            { key: "priority", label: "改优先级", icon: "/assets/icons/active.png" },
            { key: "close", label: "结案", icon: "/assets/icons/review.png" }
          ]
        : [];

    this.setData({
      role,
      userLabel,
      jobTitle,
      box: safeBox,
      headerTitle,
      sysTip,
      staffTabs:
        role === "staff"
          ? [
              { key: "inbox", label: "待办理" },
              { key: "active", label: "进行中" }
            ]
          : [],
      plusOpen: false,
      inputFocus: false,
      composerLift: false,
      panelActions,
      scriptTab: "note",
      scriptOptions: SCRIPT_CATALOG.note,
      activeTaskId: role === "staff" ? this.data.activeTaskId : "",
      activeTaskTitle: role === "staff" ? this.data.activeTaskTitle : ""
    });
  },

  async loadList() {
    this.setData({ loading: true });
    try {
      const res = await dispatchApi.listDispatches(this.data.box);
      const raw = (res.data && res.data.items) || [];
      const asBoss = this.data.role === "boss";
      const items = raw.map((it) => ({
        ...it,
        isAnnounce: !!(it.is_announce || (it.extra && it.extra.is_announce)),
        kindLabel:
          it.task_kind === "announce" || (it.extra && it.extra.is_announce)
            ? "通告"
            : it.task_kind === "followup"
              ? "催办"
              : it.task_kind === "urgent"
                ? "紧急"
                : it.task_kind === "assign"
                  ? "交办"
                  : "",
        statusLabel: STATUS[it.status] || it.status,
        bubbleClass: asBoss ? "out" : "in",
        sub: asBoss
          ? `→ ${it.assignee_label || ""} · ${it.priority || ""}`
          : `来自 ${it.dispatcher_label || "上级"} · ${it.priority || ""}`,
        hint: !asBoss && it.status === "dispatched" ? "点选后回复" : ""
      }));

      let { activeTaskId, activeTaskTitle } = this.data;
      if (activeTaskId && !items.some((it) => it.id === activeTaskId)) {
        activeTaskId = "";
        activeTaskTitle = "";
      }
      if (!asBoss && !activeTaskId && items.length === 1 && OPEN_STATUSES.has(items[0].status)) {
        activeTaskId = items[0].id;
        activeTaskTitle = items[0].title || "未命名任务";
      }

      this.setData({ items, activeTaskId, activeTaskTitle });
    } catch (e) {
      wx.showToast({ title: e.message || "加载失败", icon: "none" });
      this.setData({ items: [] });
    } finally {
      this.setData({ loading: false });
    }
  },

  onRefresh() {
    this.loadList();
  },

  goMine() {
    wx.switchTab({ url: "/pages/mine/index" });
  },

  onSwitchStaffBox(e) {
    const box = e.currentTarget.dataset.box;
    if (!box || box === this.data.box) return;
    this.applyShell(this.data.role, this.data.userLabel, this.data.jobTitle, box);
    this.setData({ activeTaskId: "", activeTaskTitle: "" });
    this.loadList();
  },

  onDraft(e) {
    this.setData({ draft: e.detail.value });
  },

  onFocusInput() {
    if (this.data.role === "staff") {
      this.setData({ composerLift: true });
    }
  },

  togglePlus() {
    const next = !this.data.plusOpen;
    this.setData({
      plusOpen: next,
      composerLift: next || this.data.role === "staff",
      inputFocus: false
    });
    if (next && this.data.role === "staff") {
      // 面板升起后再聚焦，让多行输入框弹起
      setTimeout(() => {
        this.setData({ inputFocus: true });
      }, 80);
    }
  },

  onSwitchScriptTab(e) {
    const key = e.currentTarget.dataset.key;
    if (!key || !SCRIPT_CATALOG[key]) return;
    this.setData({
      scriptTab: key,
      scriptOptions: SCRIPT_CATALOG[key]
    });
  },

  onPickScript(e) {
    const text = e.currentTarget.dataset.text || "";
    if (!text) return;
    this.setData({
      draft: text,
      inputFocus: false
    });
    setTimeout(() => {
      this.setData({ inputFocus: true });
    }, 40);
  },

  decorateTimeline(raw, role) {
    const list = Array.isArray(raw) ? raw : [];
    return list.map((m, i) => {
      const side = m.side || m.actor || "system";
      let align = "sys";
      if (side === "system") align = "sys";
      else if (side === "ai") align = "ai";
      else if (role === "boss") align = side === "boss" ? "mine" : "theirs";
      else align = side === "staff" ? "mine" : "theirs";
      return {
        ...m,
        _key: m.id || `t_${i}`,
        align,
        avatarChar: String(m.actor_label || "·").slice(0, 1)
      };
    });
  },

  applyChat(item) {
    const role = this.data.role;
    const timeline = this.decorateTimeline((item && item.timeline) || [], role);
    const last = timeline.length ? timeline[timeline.length - 1]._key : "";
    this.setData({
      activeTaskId: item.id || this.data.activeTaskId,
      activeTaskTitle: (item && item.title) || this.data.activeTaskTitle || "未命名任务",
      timeline,
      scrollInto: last ? `msg-${last}` : "",
      chatLoading: false
    });
  },

  async loadChat(id) {
    if (!id) return;
    this.setData({ chatLoading: true, timeline: [], scrollInto: "" });
    try {
      const res = await dispatchApi.getDispatch(id);
      this.applyChat(res.data || { id });
    } catch (e) {
      this.setData({ chatLoading: false, timeline: [] });
      wx.showToast({ title: e.message || "会话加载失败", icon: "none" });
    }
  },

  onBackTap() {
    if (this.data.activeTaskId) {
      this.onClearActive();
    }
  },

  onSelectTask(e) {
    const id = e.currentTarget.dataset.id;
    const item = (this.data.items || []).find((it) => it.id === id);
    if (!item) return;

    this.setData({
      activeTaskId: id,
      activeTaskTitle: item.title || "未命名任务",
      plusOpen: false,
      inputFocus: false
    });
    this.loadChat(id);
  },

  onClearActive() {
    this.setData({
      activeTaskId: "",
      activeTaskTitle: "",
      timeline: [],
      scrollInto: "",
      chatLoading: false,
      plusOpen: false
    });
  },

  openTasks(completableOnly) {
    const all = this.data.items || [];
    return all.filter((it) =>
      completableOnly ? COMPLETABLE.has(it.status) : OPEN_STATUSES.has(it.status)
    );
  },

  resolveTargetTask(opts = {}) {
    const { activeTaskId, items } = this.data;
    if (activeTaskId) {
      const hit = (items || []).find((it) => it.id === activeTaskId);
      if (hit) {
        if (opts.completableOnly && !COMPLETABLE.has(hit.status)) {
          wx.showToast({ title: "请先接收后再结案/汇报", icon: "none" });
          return null;
        }
        return hit;
      }
    }
    return null;
  },

  /** 选一条未结案任务再执行回调 */
  pickOpenTask(thenFn, opts = {}) {
    const current = this.resolveTargetTask(opts);
    if (current) {
      thenFn(current);
      return;
    }
    const list = this.openTasks(!!opts.completableOnly);
    if (!list.length) {
      wx.showToast({
        title: opts.completableOnly ? "请先接收后再结案/汇报" : "暂无进行中的事单",
        icon: "none"
      });
      return;
    }
    if (list.length === 1) {
      const only = list[0];
      this.setData({
        activeTaskId: only.id,
        activeTaskTitle: only.title || "未命名任务"
      });
      if (!this.data.timeline.length) {
        void this.loadChat(only.id);
      }
      thenFn(only);
      return;
    }
    wx.showActionSheet({
      itemList: list.slice(0, 6).map((it) => it.title || "未命名任务"),
      success: (res) => {
        const item = list[res.tapIndex];
        if (!item) return;
        this.setData({
          activeTaskId: item.id,
          activeTaskTitle: item.title || "未命名任务"
        });
        void this.loadChat(item.id);
        thenFn(item);
      }
    });
  },

  async postTaskNote(item, text, actorRole, kind = "chat") {
    const res = await dispatchApi.postMessage(item.id, {
      text,
      actor_role: actorRole,
      actor_label: this.data.userLabel || "",
      kind
    });
    return res;
  },

  async onStaffSend() {
    const text = (this.data.draft || "").trim();
    if (!text) {
      wx.showToast({ title: "请输入内容或选话术", icon: "none" });
      return;
    }
    this.pickOpenTask(async (item) => {
      this.setData({ sending: true, plusOpen: false, inputFocus: false });
      try {
        const res = await this.postTaskNote(item, text, "staff");
        this.setData({ draft: "" });
        // 留在本页聊天区刷新气泡
        if (res && res.data) {
          this.applyChat(res.data);
        } else {
          await this.loadChat(item.id);
        }
        wx.showToast({ title: "已发送", icon: "success" });
      } catch (e) {
        wx.showToast({ title: e.message || "发送失败", icon: "none" });
      } finally {
        this.setData({ sending: false });
      }
    });
  },

  onPanel(e) {
    const key = e.currentTarget.dataset.key;
    this.setData({ plusOpen: false });

    if (key === "compose") {
      wx.showToast({ title: "在下方输入后发送", icon: "none" });
      return;
    }
    if (key === "urge") {
      if (this.data.role !== "boss") {
        wx.showToast({ title: "催办仅上级可用", icon: "none" });
        return;
      }
      this.onUrge();
      return;
    }
    if (key === "priority") {
      if (this.data.role !== "boss") return;
      this.onChangePriority();
      return;
    }
    if (key === "close") {
      if (this.data.role !== "boss") return;
      this.onCloseCase();
    }
  },

  onUrge() {
    this.pickOpenTask(async (item) => {
      try {
        const res = await this.postTaskNote(
          item,
          "【催办】请尽快办理并回复进度。",
          "boss",
          "urge"
        );
        wx.showToast({ title: "已催办", icon: "success" });
        if (this.data.activeTaskId === item.id && res && res.data) {
          this.applyChat(res.data);
        }
        await this.loadList();
      } catch (e) {
        wx.showToast({ title: e.message || "操作失败", icon: "none" });
      }
    });
  },

  onChangePriority() {
    this.pickOpenTask((item) => {
      wx.showActionSheet({
        itemList: ["设为高", "设为中", "设为低"],
        success: async (res) => {
          const map = ["high", "normal", "low"];
          const label = ["高", "中", "低"][res.tapIndex];
          const priority = map[res.tapIndex];
          if (!priority) return;
          try {
            await this.postTaskNote(
              item,
              `【改优先级】请按「${label}」优先处理本事项。`,
              "boss"
            );
            wx.showToast({ title: `已记为${label}`, icon: "success" });
            await this.loadList();
          } catch (e) {
            wx.showToast({ title: e.message || "操作失败", icon: "none" });
          }
        }
      });
    });
  },

  onCloseCase() {
    this.pickOpenTask((item) => {
      wx.showModal({
        title: "结案",
        content: `确认将「${item.title}」标记为已完成？`,
        success: async (res) => {
          if (!res.confirm) return;
          try {
            await dispatchApi.completeDispatch(
              item.id,
              "上级结案",
              this.data.userLabel || "上级"
            );
            wx.showToast({ title: "已结案", icon: "success" });
            await this.loadList();
          } catch (e) {
            wx.showToast({ title: e.message || "结案失败", icon: "none" });
          }
        }
      });
    }, { completableOnly: true });
  },

  /** 进度说明：先选事实模板，可选 AI 润色后再发 */
  onProgressNote() {
    const templates = [
      { label: "进度正常，按期推进", text: "【进度说明】进度正常，按期推进。" },
      { label: "材料已齐，待确认", text: "【进度说明】材料已齐，请上级确认后继续。" },
      { label: "遇卡点，需延期", text: "【进度说明】推进遇卡点，申请延期并说明原因。" }
    ];
    this.pickTemplateThenSend("进度说明", "note", templates);
  },

  /** 请求支援：先选诉求，可选 AI 润色 */
  onRequestSupport() {
    const templates = [
      { label: "缺材料，请协调对方", text: "【请求支援】缺关键材料，请协助协调对方提供。" },
      { label: "人手不够，请加派", text: "【请求支援】人手不足，请协调加派或调整范围。" },
      { label: "需改期 / 调整目标", text: "【请求支援】当前目标难按期完成，请协助改期或调整。" }
    ];
    this.pickTemplateThenSend("请求支援", "support", templates);
  },

  pickTemplateThenSend(title, kind, templates) {
    this.pickOpenTask((item) => {
      wx.showActionSheet({
        itemList: templates.map((t) => t.label),
        success: (sheet) => {
          const picked = templates[sheet.tapIndex];
          if (!picked) return;
          wx.showActionSheet({
            itemList: ["直接发送", "AI 润色后再发"],
            success: async (how) => {
              if (how.tapIndex === 0) {
                try {
                  await this.postTaskNote(item, picked.text, "staff");
                  wx.showToast({ title: "已发送", icon: "success" });
                  await this.loadList();
                } catch (e) {
                  wx.showToast({ title: e.message || "发送失败", icon: "none" });
                }
                return;
              }
              if (how.tapIndex === 1) {
                await this.polishAndSend(item, kind, title, picked.label);
              }
            }
          });
        }
      });
    });
  },

  async polishAndSend(item, kind, title, hint) {
    wx.showLoading({ title: "AI 润色中", mask: false });
    try {
      const res = await dispatchApi.aiAssistDispatch({
        kind,
        dispatch_id: item.id,
        title: item.title || "",
        description: item.description || "",
        hint
      });
      const text = (res.data && res.data.text) || "";
      wx.hideLoading();
      if (!text) {
        wx.showToast({ title: "润色失败，请直接发送", icon: "none" });
        return;
      }
      wx.showModal({
        title: `${title}（请确认）`,
        content: text,
        confirmText: "发送",
        cancelText: "取消",
        success: async (modalRes) => {
          if (!modalRes.confirm) return;
          try {
            await this.postTaskNote(item, text, "staff");
            wx.showToast({ title: "已发送", icon: "success" });
            await this.loadList();
          } catch (e) {
            wx.showToast({ title: e.message || "发送失败", icon: "none" });
          }
        }
      });
    } catch (e) {
      wx.hideLoading();
      wx.showToast({ title: e.message || "AI 不可用，请直接发送", icon: "none" });
    }
  },

  onOpenToHandle() {
    this.setData({ plusOpen: false });
    this.pickOpenTask((item) => {
      // 办理动作仍可进详情；聊天已在本页
      wx.navigateTo({ url: `/pages/task/detail?id=${item.id}` });
    });
  },

  onCompleteReport() {
    this.setData({ plusOpen: false });
    this.pickOpenTask((item) => {
      wx.showModal({
        title: "完成汇报",
        content: `确认「${item.title}」已办结？办结后上级可在事单中看到结果。`,
        success: async (res) => {
          if (!res.confirm) return;
          try {
            await dispatchApi.completeDispatch(
              item.id,
              "下属完成汇报",
              this.data.userLabel || "经办"
            );
            wx.showToast({ title: "已汇报完成", icon: "success" });
            await this.loadList();
          } catch (e) {
            wx.showToast({ title: e.message || "汇报失败", icon: "none" });
          }
        }
      });
    }, { completableOnly: true });
  },

  onMicTip() {
    wx.showToast({ title: "后续可接语音识别", icon: "none" });
  },

  onComposerIcon() {
    if (this.data.role === "boss") {
      this.onMicTip();
      return;
    }
    // 下属：图标也打开话术面板并弹起输入
    if (!this.data.plusOpen) {
      this.togglePlus();
    } else {
      this.setData({ inputFocus: false });
      setTimeout(() => this.setData({ inputFocus: true }), 40);
    }
  },

  onComposerConfirm() {
    if (this.data.role === "boss") {
      this.onQuickSend();
      return;
    }
    this.onStaffSend();
  },

  async onQuickSend() {
    const utterance = (this.data.draft || "").trim();
    if (!utterance) {
      wx.showToast({ title: "请输入一句话", icon: "none" });
      return;
    }
    if (this.data.role !== "boss") {
      wx.showToast({ title: "当前账号无交办权限", icon: "none" });
      return;
    }
    this.setData({ sending: true, plusOpen: false });
    try {
      let payload = {};
      try {
        const res = await dispatchApi.aiParseDispatch(utterance);
        payload = res.data || {};
      } catch (_) {
        payload = {};
      }

      // 绑定演示下属稳定 owner，保证小李能看到并互发
      let assigneeOwnerId = "";
      try {
        const t = await dispatchApi.listIssueTargets();
        const items = (t.data && (t.data.items || t.data)) || [];
        const list = Array.isArray(items) ? items : [];
        const hit =
          list.find((x) => x.demo_key === "staff") ||
          list.find((x) => /小李|专员/.test(String(x.label || ""))) ||
          list[0];
        assigneeOwnerId = (hit && hit.owner_id) || "";
      } catch (_) {
        assigneeOwnerId = "";
      }

      const app = getApp();
      await dispatchApi.createDispatch({
        title: payload.title || utterance,
        description: payload.description || `小程序交办：${utterance}`,
        assignee_label: payload.assignee_label || "小李专员",
        assignee_owner_id: assigneeOwnerId,
        priority: payload.priority === "urgent" ? "high" : payload.priority || "high",
        due_hours: payload.due_hours || 4,
        dispatcher_label: app.globalData.userLabel || "王主管"
      });
      this.setData({ draft: "" });
      this.applyShell("boss", this.data.userLabel, this.data.jobTitle, "dispatched");
      wx.showToast({ title: "已交办", icon: "success" });
      await this.loadList();
    } catch (e) {
      wx.showToast({ title: e.message || "交办失败", icon: "none" });
    } finally {
      this.setData({ sending: false });
    }
  }
});
