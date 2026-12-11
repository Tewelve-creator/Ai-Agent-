const auth = require("../../utils/auth");

Page({
  data: {
    phoneInput: "",
    codeInput: "",
    sending: false,
    logging: false,
    cooldown: 0,
    codeBtnDisabled: false,
    codeBtnText: "获取验证码",
    demoTip: "",
    apiBase: ""
  },

  _timer: null,

  onUnload() {
    if (this._timer) clearInterval(this._timer);
  },

  onShow() {
    try {
      const app = getApp();
      this.setData({ apiBase: (app.globalData && app.globalData.apiBase) || "" });
      if (!auth.isPhoneLoggedIn()) return;
      if (auth.isSessionVerified()) {
        // 已登录且会话通过后端校验：直接回跳原目标页（无记录则回首页）
        auth.afterLoginRedirect();
        return;
      }
      // 本地有缓存但尚未通过后端校验（如网络中断后回到登录页）：静默恢复
      // 节流：切后台往返会反复触发 onShow，10s 内不重复发起校验
      const now = Date.now();
      if (!this._lastRevalidateAt || now - this._lastRevalidateAt > 10 * 1000) {
        this._lastRevalidateAt = now;
        auth.revalidateSession().then((ok) => {
          if (ok) auth.afterLoginRedirect();
        });
      }
    } catch (e) {
      console.warn("login onShow", e);
    }
  },

  onPhoneInput(e) {
    this.setData({ phoneInput: ((e.detail && e.detail.value) || "").trim() });
  },

  onCodeInput(e) {
    this.setData({ codeInput: ((e.detail && e.detail.value) || "").trim() });
  },

  _setCooldown(left) {
    const n = Math.max(0, Number(left) || 0);
    this.setData({
      cooldown: n,
      codeBtnDisabled: n > 0,
      codeBtnText: n > 0 ? n + "s" : "获取验证码"
    });
  },

  _startCooldown(sec) {
    if (this._timer) clearInterval(this._timer);
    let left = Math.max(0, Number(sec) || 60);
    this._setCooldown(left);
    this._timer = setInterval(() => {
      left -= 1;
      if (left <= 0) {
        clearInterval(this._timer);
        this._timer = null;
        this._setCooldown(0);
      } else {
        this._setCooldown(left);
      }
    }, 1000);
  },

  async onSendCode() {
    const phone = (this.data.phoneInput || "").trim();
    if (!/^1\d{10}$/.test(phone)) {
      wx.showModal({ title: "手机号无效", content: "请输入 11 位手机号", showCancel: false });
      return;
    }
    if (this.data.sending || this.data.codeBtnDisabled) return;
    this.setData({ sending: true, demoTip: "" });
    try {
      const data = await auth.sendLoginCode(phone);
      // 真实短信：不回填 / 不展示验证码明文，仅提示已发送
      this.setData({ demoTip: data.tip || "验证码已发送，请查收短信" });
      this._startCooldown(data.cooldown_seconds || 60);
      wx.showToast({ title: "已发送", icon: "success" });
    } catch (e) {
      wx.showModal({
        title: "发送失败",
        content: (e && e.message) || "请稍后重试",
        showCancel: false
      });
    } finally {
      this.setData({ sending: false });
    }
  },

  async onLogin() {
    const phone = (this.data.phoneInput || "").trim();
    const code = (this.data.codeInput || "").trim();
    if (!/^1\d{10}$/.test(phone)) {
      wx.showModal({ title: "手机号无效", content: "请输入 11 位手机号", showCancel: false });
      return;
    }
    if (!code) {
      wx.showModal({ title: "请输入验证码", content: "先获取验证码再登录", showCancel: false });
      return;
    }
    if (this.data.logging) return;
    this.setData({ logging: true });
    try {
      await auth.loginByPhone(phone, code);
      wx.showToast({ title: "登录成功", icon: "success" });
      // 回跳登录前想访问的页面（如首页 / 打卡页）；无记录时回首页
      setTimeout(() => auth.afterLoginRedirect(), 300);
    } catch (e) {
      wx.showModal({
        title: "登录失败",
        content: (e && e.message) || "请检查验证码",
        showCancel: false
      });
    } finally {
      this.setData({ logging: false });
    }
  }
});
