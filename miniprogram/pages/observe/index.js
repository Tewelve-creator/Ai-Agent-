const auth = require("../../utils/auth");
const workflow = require("../../utils/workflow");

const STATUS = {
  waiting_human: "待审核",
  running: "进行中",
  success: "已完成",
  failed: "失败",
  queued: "排队中",
  idle: "未开始"
};

Page({
  data: {
    loading: false,
    status: "",
    filters: [
      { key: "", label: "全部" },
      { key: "waiting_human", label: "待审核" },
      { key: "running", label: "进行中" },
      { key: "success", label: "已完成" },
      { key: "failed", label: "失败" }
    ],
    items: []
  },

  async onShow() {
    try {
      const s = await auth.requireLogin();
      if (!s) return;
      await this.loadList();
    } catch (e) {
      wx.showToast({ title: e.message || "登录失败", icon: "none" });
    }
  },

  onPullDownRefresh() {
    this.loadList().finally(() => wx.stopPullDownRefresh());
  },

  onFilter(e) {
    this.setData({ status: e.currentTarget.dataset.key || "" }, () => this.loadList());
  },

  async loadList() {
    this.setData({ loading: true });
    try {
      const res = await workflow.listObserveRuns(30, this.data.status || undefined);
      const raw = (res.data && res.data.items) || [];
      this.setData({
        items: raw.map((it) => ({
          ...it,
          statusLabel: STATUS[it.status] || it.status
        }))
      });
    } catch (e) {
      wx.showToast({ title: e.message || "加载失败", icon: "none" });
      this.setData({ items: [] });
    } finally {
      this.setData({ loading: false });
    }
  },

  onOpen(e) {
    wx.navigateTo({ url: `/pages/observe/detail?task_id=${e.currentTarget.dataset.id}` });
  }
});
