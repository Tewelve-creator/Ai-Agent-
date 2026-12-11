/**
 * 运行诊断 —— 答辩展示：请求追踪 / 缓存 / 发件箱 / 网络
 */
const { getBase, renewTicket, request } = require("../../utils/request");
const telemetry = require("../../utils/telemetry");
const cache = require("../../utils/cache");
const outbox = require("../../utils/outbox");

Page({
  data: {
    apiBase: "",
    networkType: "-",
    networkOnline: true,
    role: "",
    authMode: "",
    ownerShort: "",
    teleTotal: 0,
    teleErrors: 0,
    teleAvg: 0,
    teleP95: 0,
    recent: [],
    cacheKeys: 0,
    cacheFresh: 0,
    cacheStale: 0,
    outboxSize: 0,
    probing: false,
    flushing: false
  },

  onShow() {
    this.refresh();
  },

  refresh() {
    const app = getApp();
    const g = app.globalData || {};
    const snap = telemetry.getSnapshot();
    const cs = cache.stats();
    const recent = (snap.recent || []).slice(0, 12).map((r) => ({
      ...r,
      statusLabel: r.ok ? String(r.status) : r.status ? String(r.status) : "ERR",
      msLabel: `${r.ms}ms`,
      idShort: String(r.requestId || "").slice(-10)
    }));
    this.setData({
      apiBase: getBase(),
      networkType: g.networkType || "-",
      networkOnline: g.networkOnline !== false,
      role: g.role || "-",
      authMode: g.authMode || "-",
      ownerShort: g.ownerId ? `${String(g.ownerId).slice(0, 10)}…` : "-",
      teleTotal: snap.total,
      teleErrors: snap.errors,
      teleAvg: snap.avgMs,
      teleP95: snap.p95Ms,
      recent,
      cacheKeys: cs.keys,
      cacheFresh: cs.fresh,
      cacheStale: cs.stale,
      outboxSize: outbox.size()
    });
  },

  async onProbe() {
    if (this.data.probing) return;
    this.setData({ probing: true });
    try {
      // 优先续期；无会话则打一条轻量列表探测
      if (getApp().globalData.ownerId && getApp().globalData.ticket) {
        await renewTicket();
        wx.showToast({ title: "续期探测成功", icon: "none" });
      } else {
        await request({ url: "/dispatch/?box=inbox&limit=1" });
        wx.showToast({ title: "探测成功", icon: "none" });
      }
    } catch (e) {
      wx.showToast({ title: e.message || "探测失败", icon: "none" });
    } finally {
      this.setData({ probing: false });
      this.refresh();
    }
  },

  onClearCache() {
    cache.clearAll();
    wx.showToast({ title: "缓存已清空", icon: "none" });
    this.refresh();
  },

  async onFlushOutbox() {
    if (this.data.flushing) return;
    this.setData({ flushing: true });
    try {
      const dispatchApi = require("../../utils/dispatch");
      const r = await outbox.flush((issueId, payload) =>
        dispatchApi.postMessage(issueId, payload)
      );
      wx.showToast({
        title: `补发 ${r.sent} · 失败 ${r.failed} · 剩余 ${r.remaining}`,
        icon: "none"
      });
    } catch (e) {
      wx.showToast({ title: e.message || "flush 失败", icon: "none" });
    } finally {
      this.setData({ flushing: false });
      this.refresh();
    }
  },

  onClearTelemetry() {
    telemetry.clear();
    this.refresh();
  },

  onCopyApi() {
    wx.setClipboardData({
      data: this.data.apiBase,
      success: () => wx.showToast({ title: "已复制 apiBase", icon: "none" })
    });
  }
});
