const auth = require("../../utils/auth");
const emailApi = require("../../utils/email");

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
      const res = await emailApi.listEmails({ folder: "drafts", pageSize: 30 });
      // 兼容 ApiResponse / 直接 data
      const payload = res.data || res;
      const list = payload.items || payload.emails || (Array.isArray(payload) ? payload : []);
      const items = (list || []).map((it) => {
        const subject = it.subject || "";
        return {
          id: it.id,
          subject,
          snippet: it.snippet || it.preview || "",
          isReview: /工作流待审核|待审核|\[工作流/.test(subject)
        };
      });
      this.setData({ items });
    } catch (e) {
      wx.showToast({ title: e.message || "加载失败", icon: "none" });
      this.setData({ items: [] });
    } finally {
      this.setData({ loading: false });
    }
  },

  onOpen(e) {
    const id = e.currentTarget.dataset.id;
    wx.navigateTo({ url: `/pages/drafts/detail?id=${id}` });
  }
});
