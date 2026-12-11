const auth = require("../../utils/auth");
const emailApi = require("../../utils/email");

Page({
  data: {
    id: "",
    item: null,
    isReview: false
  },

  onLoad(query) {
    this.setData({ id: query.id || "" });
  },

  async onShow() {
    try {
      const s = await auth.requireLogin();
      if (!s) return;
      const res = await emailApi.getEmail(this.data.id);
      const item = res.data || res;
      const subject = item.subject || "";
      this.setData({
        item,
        isReview: /工作流待审核|待审核|\[工作流/.test(subject)
      });
    } catch (e) {
      wx.showToast({ title: e.message || "加载失败", icon: "none" });
    }
  },

  goReview() {
    wx.switchTab({ url: "/pages/review/index" });
  }
});
