/**
 * AI Office 小程序入口
 * - pages/attendance/*  → 组员：人脸打卡（勿改）
 * - pages/task|review|observe → 编排侧
 *
 * 换电脑 / 换 WiFi 后请改 API_BASE_DEFAULT，并递增 API_BASE_REV，
 * 否则本地缓存的旧 IP 会导致 request:fail timeout。
 */
const push = require("./utils/push");
const outbox = require("./utils/outbox");
const dispatchApi = require("./utils/dispatch");
const { clearUiBlockers } = require("./utils/ui");

async function flushOutboxQuiet() {
  if (!outbox.size()) return;
  try {
    const r = await outbox.flush((issueId, payload) =>
      dispatchApi.postMessage(issueId, payload)
    );
    if (r.sent > 0) {
      wx.showToast({
        title: `已补发 ${r.sent} 条离线消息`,
        icon: "none"
      });
    }
  } catch (_) {
    /* ignore */
  }
}


/** 当前电脑 WLAN IP（ipconfig）；真机调试必须可达本机 8000 */
const API_BASE_DEFAULT = "http://172.26.194.93:8000/api/v1";
/** 默认地址变更时 +1，强制覆盖 storage 里过期的 apiBase */
const API_BASE_REV = 3;

App({
  globalData: {
    /** 后端 API 根路径：真机调试须用电脑局域网 IP */
    apiBase: API_BASE_DEFAULT,
    ownerId: "",
    ticket: "",
    userLabel: "",
    role: "staff",
    title: "",
    accountKey: "",
    /** 手机号登录（与 PC 同步） */
    phone: "",
    roleLabel: "",
    backendRole: "",
    sessionEpoch: 0,
    authMode: "",
    networkType: "unknown",
    networkOnline: true
  },

  onLaunch() {
    // 手动覆盖（可选）：wx.setStorageSync("aioffice.apiBase", "http://x.x.x.x:8000/api/v1")
    // 同时 wx.setStorageSync("aioffice.apiBase.rev", API_BASE_REV)
    // 真机上 127.0.0.1/localhost 会指向手机自身，一律忽略
    const isLoopback = (url) =>
      /https?:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/i.test(String(url || ""));
    try {
      const storedRev = Number(wx.getStorageSync("aioffice.apiBase.rev") || 0);
      const customBase = wx.getStorageSync("aioffice.apiBase");
      const revOk = storedRev === API_BASE_REV;
      if (
        revOk &&
        customBase &&
        /^https?:\/\//i.test(customBase) &&
        !isLoopback(customBase)
      ) {
        this.globalData.apiBase = customBase;
      } else {
        this.globalData.apiBase = API_BASE_DEFAULT;
        try {
          wx.setStorageSync("aioffice.apiBase", API_BASE_DEFAULT);
          wx.setStorageSync("aioffice.apiBase.rev", API_BASE_REV);
        } catch (e) {
          /* ignore */
        }
      }
    } catch (e) {
      this.globalData.apiBase = API_BASE_DEFAULT;
    }

    // 开发者工具可用 127.0.0.1（模拟器跑在电脑上）；真机必须用局域网 IP
    try {
      const info = wx.getSystemInfoSync ? wx.getSystemInfoSync() : {};
      if (info && info.platform === "devtools") {
        // 模拟器优先本机回环，避免局域网防火墙/错误 IP 导致 timeout
        this.globalData.apiBase = "http://127.0.0.1:8000/api/v1";
      } else if (isLoopback(this.globalData.apiBase)) {
        console.warn(
          "[AI Office] 真机运行但 apiBase 指向回环地址（手机自身），所有请求都会失败。",
          "请改为电脑局域网 IP，如",
          API_BASE_DEFAULT,
          "当前 apiBase:",
          this.globalData.apiBase
        );
        this.globalData.apiBase = API_BASE_DEFAULT;
        wx.showToast({
          title: "已改用电脑局域网 IP",
          icon: "none",
          duration: 3000
        });
      }
    } catch (e) {
      /* ignore */
    }

    const saved = wx.getStorageSync("aioffice.session") || {};
    if (saved.ownerId && saved.ticket) {
      this.globalData.ownerId = saved.ownerId;
      this.globalData.ticket = saved.ticket;
      this.globalData.userLabel = saved.userLabel || "";
      this.globalData.role = saved.role || "staff";
      this.globalData.title = saved.title || "";
      this.globalData.accountKey = saved.accountKey || "";
      this.globalData.phone = saved.phone || "";
      this.globalData.roleLabel = saved.roleLabel || "";
      this.globalData.backendRole = saved.backendRole || "";
      this.globalData.sessionEpoch = Number(saved.sessionEpoch || 0);
      this.globalData.authMode = saved.authMode || (saved.phone ? "phone" : "demo");
    }
    // 清理历史人脸落盘（旧版每次拍照新建 face_upload_*.jpg，易撑爆 10MB 配额）
    try {
      require("./utils/attendance").cleanupFaceCache();
    } catch (e) {
      /* ignore */
    }
    // 待审提醒：轮询列表 + 收件箱（非微信系统推送）
    setTimeout(() => push.startPushPoll(5000), 800);

    try {
      wx.getNetworkType({
        success: (res) => {
          this.globalData.networkType = res.networkType || "unknown";
          this.globalData.networkOnline = res.networkType !== "none";
        }
      });
      wx.onNetworkStatusChange((res) => {
        this.globalData.networkType = res.networkType || "unknown";
        this.globalData.networkOnline = !!res.isConnected;
        if (res.isConnected) {
          flushOutboxQuiet();
        }
      });
    } catch (e) {
      /* ignore */
    }
  },

  onShow() {
    // 兜底清掉残留 loading mask，避免「底栏能切、页内按钮全点不动」
    clearUiBlockers();
    push.pollOnce();
    flushOutboxQuiet();
  },

  setSession(partial) {
    Object.assign(this.globalData, partial);
    wx.setStorageSync("aioffice.session", {
      ownerId: this.globalData.ownerId,
      ticket: this.globalData.ticket,
      userLabel: this.globalData.userLabel,
      role: this.globalData.role,
      title: this.globalData.title,
      accountKey: this.globalData.accountKey,
      phone: this.globalData.phone,
      roleLabel: this.globalData.roleLabel,
      backendRole: this.globalData.backendRole,
      sessionEpoch: this.globalData.sessionEpoch || 0,
      authMode: this.globalData.authMode
    });
    push.pollOnce();
  }
});
