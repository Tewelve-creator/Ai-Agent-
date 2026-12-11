const auth = require("../../utils/auth");
const dispatchApi = require("../../utils/dispatch");
const push = require("../../utils/push");
const meetingApi = require("../../utils/meeting");

Page({
  data: {
    userLabel: "",
    ownerId: "",
    ownerShort: "",
    roleLabel: "",
    role: "staff",
    title: "",
    apiBase: "",
    avatarText: "用",
    seeding: false,
    pushing: false,
    meetingBusy: false,
    announceBusy: false,
    demoOpen: false
  },

  async onShow() {
    try {
      await auth.ensureDemoSession();
      auth.syncDisplayPersona();
      this.refreshView();
      push.pollOnce();
    } catch (e) {
      wx.showToast({ title: e.message || "登录失败", icon: "none" });
    }
  },

  refreshView() {
    const app = getApp();
    const s = app.globalData;
    const name = s.userLabel || "";
    this.setData({
      userLabel: name,
      ownerId: s.ownerId || "",
      ownerShort: s.ownerId ? `${String(s.ownerId).slice(0, 8)}…` : "",
      role: s.role || "staff",
      roleLabel: s.role === "boss" ? "交办视角（上级）" : "经办视角（下属）",
      title: s.title || s.roleLabel || "",
      apiBase: s.apiBase,
      avatarText: name ? name.slice(0, 1) : "用"
    });
  },

  onToggleDemo() {
    this.setData({ demoOpen: !this.data.demoOpen });
  },

  onCopyOwnerId() {
    const id = this.data.ownerId;
    if (!id) return;
    wx.setClipboardData({
      data: id,
      success: () => wx.showToast({ title: "已复制 owner_id", icon: "none" })
    });
  },

  async onBroadcastMeeting() {
    if (this.data.meetingBusy) return;
    this.setData({ meetingBusy: true });
    try {
      const code = String(Math.floor(100000000 + Math.random() * 900000000));
      const res = await meetingApi.broadcastMeeting({
        title: "内部即时会议",
        text: "请尽快入会（平台下发，不绑任务）",
        meeting_code: code,
        join_url: `/calendar?tab=video&code=${code}`,
        from_label: this.data.userLabel || "王主管",
        scope: "all_demo_staff"
      });
      const n = (res.data && res.data.target_count) || 0;
      wx.showModal({
        title: "已下发",
        content: `会议号 ${code}\n已通知 ${n} 名下属。\n请到下属账号首页查看。`,
        showCancel: false
      });
    } catch (e) {
      wx.showToast({ title: e.message || "下发失败", icon: "none" });
    } finally {
      this.setData({ meetingBusy: false });
    }
  },

  async onBroadcastAnnounce() {
    if (this.data.announceBusy) return;
    const kinds = [
      { key: "announce", name: "通告任务" },
      { key: "assign", name: "工作交办" },
      { key: "followup", name: "跟进催办" },
      { key: "urgent", name: "紧急事项" }
    ];
    wx.showActionSheet({
      itemList: kinds.map((k) => k.name),
      success: (kindRes) => {
        const kind = kinds[kindRes.tapIndex];
        if (!kind) return;
        wx.showActionSheet({
          itemList: ["单独下发（小李）", "全体下发"],
          success: (scopeRes) => {
            const scope = scopeRes.tapIndex === 1 ? "all" : "one";
            void this._doIssue(kind.key, scope);
          }
        });
      }
    });
  },

  async _doIssue(taskKind, scope) {
    if (this.data.announceBusy) return;
    this.setData({ announceBusy: true });
    wx.showLoading({ title: "下发中", mask: true });
    try {
      let targetOwnerId = "";
      if (scope === "one") {
        const t = await dispatchApi.listIssueTargets();
        const items = (t.data && t.data.items) || [];
        targetOwnerId = (items[0] && items[0].owner_id) || "";
      }
      const res = await dispatchApi.issueDispatch({
        task_kind: taskKind,
        scope,
        target_owner_id: targetOwnerId,
        dispatcher_label: this.data.userLabel || "王主管"
      });
      const n = (res.data && res.data.target_count) || 0;
      const title = (res.data && res.data.title) || "任务";
      wx.showModal({
        title: scope === "all" ? "已全体下发" : "已单独下发",
        content: `「${title}」\n已发给 ${n} 人。\n请到下属账号 → 任务中心查看。`,
        showCancel: false
      });
    } catch (e) {
      wx.showToast({ title: e.message || "下发失败", icon: "none" });
    } finally {
      wx.hideLoading();
      this.setData({ announceBusy: false });
    }
  },

  async onSeedDefense() {
    if (this.data.seeding) return;
    this.setData({ seeding: true });
    wx.showLoading({ title: "灌入答辩数据", mask: true });
    try {
      const ids = await auth.ensureBothDemoOwners();
      const res = await dispatchApi.seedDefenseDemo({
        boss_owner_id: ids.bossOwnerId,
        staff_owner_id: ids.staffOwnerId,
        boss_label: ids.bossLabel,
        staff_label: ids.staffLabel,
        replace: true
      });
      const n = ((res.data && res.data.dispatches) || []).length;
      this.refreshView();
      wx.showModal({
        title: "已灌入答辩数据",
        content: `交办 ${n} 条 + 客户邮件样例。\n王主管看「我交办的」；小李专员看「待办理」。可重复点此覆盖。`,
        showCancel: false
      });
    } catch (e) {
      wx.showToast({ title: e.message || "灌入失败", icon: "none" });
    } finally {
      wx.hideLoading();
      this.setData({ seeding: false });
    }
  },

  async onSimulatePushHere() {
    if (this.data.pushing) return;
    this.setData({ pushing: true });
    try {
      await push.simulatePush({
        email_subject: "客户询价邮件 · 请审核回复草稿"
      });
      wx.showToast({ title: "已写入待审，看角标", icon: "none" });
      setTimeout(() => push.pollOnce(), 400);
    } catch (e) {
      wx.showToast({ title: e.message || "失败", icon: "none" });
    } finally {
      this.setData({ pushing: false });
    }
  },

  onLogout() {
    auth.logout();
    auth.redirectToLogin();
  }
});
