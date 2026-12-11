const auth = require("../../utils/auth");
const workflow = require("../../utils/workflow");
const push = require("../../utils/push");

Page({
  data: {
    loading: false,
    items: []
  },

  async onShow() {
    try {
      const s = await auth.requireLogin();
      if (!s) return;
      await this.loadList();
      push.pollOnce();
    } catch (e) {
      wx.showToast({ title: e.message || "登录失败", icon: "none" });
    }
  },

  onPullDownRefresh() {
    this.loadList().finally(() => wx.stopPullDownRefresh());
  },

  async loadList() {
    this.setData({ loading: true });
    try {
      const res = await workflow.listPendingReviews(30);
      const raw = (res.data && res.data.items) || [];
      const items = raw.map((it) => ({
        ...it,
        draftPreview: String(it.draft || "").replace(/\s+/g, " ").slice(0, 80)
      }));
      this.setData({ items });
    } catch (e) {
      wx.showToast({ title: e.message || "加载失败", icon: "none" });
      this.setData({ items: [] });
    } finally {
      this.setData({ loading: false });
    }
  },

  onOpen(e) {
    const ds = e.currentTarget.dataset || {};
    const id = ds.id;
    if (!id) {
      wx.showToast({ title: "缺少任务 id", icon: "none" });
      return;
    }
    const workflowId = ds.workflowId || "";
    const name = ds.name || "";
    const subject = ds.subject || "";
    const q = [
      `task_id=${encodeURIComponent(id)}`,
      workflowId ? `workflow_id=${encodeURIComponent(workflowId)}` : "",
      name ? `name=${encodeURIComponent(name)}` : "",
      subject ? `subject=${encodeURIComponent(subject)}` : ""
    ]
      .filter(Boolean)
      .join("&");
    wx.navigateTo({
      url: `/pages/review/detail?${q}`,
      fail: (err) => {
        wx.showModal({
          title: "无法打开详情",
          content: (err && err.errMsg) || "请重新编译小程序后重试",
          showCancel: false
        });
      }
    });
  }
});