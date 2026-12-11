const auth = require("../../utils/auth");
const workflow = require("../../utils/workflow");

const STYLE_LABEL = {
  concise: "更简洁",
  formal: "更正式",
  followup: "补跟进"
};

Page({
  data: {
    ready: false,
    loading: true,
    error: "",
    taskId: "",
    workflowId: "",
    name: "",
    emailSubject: "",
    draft: "",
    comment: "",
    requireReason: false,
    acting: false,
    rewriting: false,
    aiHint: "",
    styles: [
      { key: "concise", label: "更简洁" },
      { key: "formal", label: "更正式" },
      { key: "followup", label: "补跟进" }
    ]
  },

  onLoad(query) {
    const taskId = decodeURIComponent(query.task_id || "");
    const workflowId = decodeURIComponent(query.workflow_id || "");
    const name = decodeURIComponent(query.name || "");
    const emailSubject = decodeURIComponent(query.subject || "");
    this.setData({
      taskId,
      workflowId,
      name: name || "待审流程",
      emailSubject
    });
  },

  async onShow() {
    try {
      const s = await auth.requireLogin();
      if (!s) return;
      await this.loadDetail();
    } catch (e) {
      this.setData({
        loading: false,
        ready: false,
        error: e.message || "加载失败"
      });
      wx.showToast({ title: e.message || "加载失败", icon: "none" });
    }
  },

  async loadDetail() {
    if (!this.data.taskId) {
      this.setData({ loading: false, ready: false, error: "缺少 task_id，请返回列表重试" });
      return;
    }
    this.setData({ loading: true, error: "" });
    try {
      const res = await workflow.fetchPending(this.data.taskId);
      const d = res.data || {};
      this.setData({
        loading: false,
        ready: true,
        error: "",
        workflowId: String(d.workflow_id || this.data.workflowId || ""),
        name: d.name || d.workflow_name || this.data.name || "待审流程",
        emailSubject: d.email_subject || this.data.emailSubject || "",
        draft: String(d.draft || ""),
        requireReason: Boolean(d.require_reason),
        aiHint: ""
      });
    } catch (e) {
      this.setData({
        loading: false,
        ready: false,
        error: e.message || "待审详情加载失败（可能已处理或不属于当前账号）"
      });
      wx.showToast({ title: e.message || "加载失败", icon: "none", duration: 2800 });
    }
  },

  onRetry() {
    this.loadDetail();
  },

  onDraft(e) {
    this.setData({ draft: e.detail.value, aiHint: "" });
  },

  onComment(e) {
    this.setData({ comment: e.detail.value });
  },

  async onAiRewrite(e) {
    const style = e.currentTarget.dataset.style || "concise";
    this.setData({ rewriting: true });
    try {
      const res = await workflow.aiRewriteDraft({
        draft: this.data.draft,
        style,
        subject: this.data.emailSubject,
        comment: this.data.comment
      });
      const data = res.data || {};
      if (!data.draft) throw new Error("未返回改稿");
      const mode = data.mode === "llm" ? "AI" : "规则";
      const label = STYLE_LABEL[style] || style;
      this.setData({
        draft: data.draft,
        aiHint: `${mode}·${label}：${data.summary || "已更新草稿"}`
      });
      wx.showToast({ title: "已改稿", icon: "none" });
    } catch (err) {
      wx.showToast({ title: err.message || "改稿失败", icon: "none" });
    } finally {
      this.setData({ rewriting: false });
    }
  },

  async resume(decision) {
    if (decision === "reject" && this.data.requireReason && !String(this.data.comment || "").trim()) {
      wx.showToast({ title: "请填写驳回原因", icon: "none" });
      return;
    }
    if (!this.data.workflowId) {
      wx.showToast({ title: "缺少 workflow_id", icon: "none" });
      return;
    }
    this.setData({ acting: true });
    try {
      const app = getApp();
      await workflow.resumeReview(this.data.workflowId, {
        task_id: this.data.taskId,
        decision,
        draft: this.data.draft,
        comment: (this.data.comment || "").trim() || undefined,
        reviewer: app.globalData.userLabel || "miniprogram"
      });
      wx.showToast({
        title: decision === "approve" ? "已通过" : "已驳回",
        icon: "success"
      });
      setTimeout(() => wx.navigateBack(), 500);
    } catch (e) {
      wx.showToast({ title: e.message || "操作失败", icon: "none" });
    } finally {
      this.setData({ acting: false });
    }
  },

  onApprove() {
    this.resume("approve");
  },

  onReject() {
    this.resume("reject");
  },

  onBack() {
    wx.navigateBack({ fail: () => wx.switchTab({ url: "/pages/review/index" }) });
  }
});