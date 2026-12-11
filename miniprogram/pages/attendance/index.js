/**
 * 打卡首页
 * 补卡在 PC 完成并通过后，当日该类型已记流水，小程序无需再打，也不必单独做补卡页。
 */
const { clearUiBlockers } = require("../../utils/ui");
const auth = require("../../utils/auth");

function loadAttendanceApi() {
  try {
    return require("../../utils/attendance");
  } catch (e) {
    console.error("[attendance/index] utils/attendance 加载失败", e);
    return null;
  }
}

function statusZh(s, minutes) {
  if (s === "makeup") return "补卡";
  if (s === "late") return minutes > 0 ? `迟到 ${minutes} 分钟` : "迟到";
  if (s === "early_leave") return minutes > 0 ? `早退 ${minutes} 分钟` : "早退";
  if (s === "on_time") return "准时";
  return "";
}

function formatPunchTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

function sourceLabel(src) {
  if (src === "makeup") return "补卡通过";
  if (src === "camera") return "现场打卡";
  return "已记入";
}

Page({
  data: {
    checkIn: "",
    checkOut: "",
    checkInText: "未打卡",
    checkOutText: "未打卡",
    checkInStatus: "",
    checkOutStatus: "",
    checkInDone: false,
    checkOutDone: false,
    checkInSourceLabel: "",
    shiftName: "标准班",
    demo: false,
    enrolled: false,
    tip: "",
    rulesText:
      "班次 标准班\n上班 09:00 / 下班 18:00\n上班窗口 06:00～12:00\n下班窗口 16:00～23:59"
  },

  onLoad() {
    this.setData({ tip: "" });
  },

  async onShow() {
    clearUiBlockers();
    // 打卡须登录：禁止空会话被 request 401 自动签发演示票后「悄悄打卡」
    const s0 = await auth.requireLogin();
    if (!s0) return;
    const attendance = loadAttendanceApi();
    if (!attendance) {
      this.setData({
        tip: "考勤模块加载失败，请在开发者工具点击「编译」后重试"
      });
      return;
    }
    try {
      if (typeof attendance.cleanupFaceCache === "function") {
        attendance.cleanupFaceCache();
      }
    } catch (e) {
      /* ignore */
    }
    await Promise.all([this.loadToday(attendance), this.loadBio(attendance)]);
  },

  async loadToday(attendance) {
    try {
      const res = await attendance.todayStatus();
      const d = (res && res.data) || {};
      const rules = d.rules || {};
      const lateM = d.late_minutes || 0;
      const earlyM = d.early_leave_minutes || 0;
      const shiftName = d.shift_name || rules.shift_name || "标准班";
      const text = [
        `班次 ${shiftName}`,
        `上班 ${rules.work_start || "09:00"} / 下班 ${rules.work_end || "18:00"}`,
        `上班窗口 ${rules.punch_in_window_start || "06:00"}～${rules.punch_in_window_end || "12:00"}`,
        `下班窗口 ${rules.punch_out_window_start || "16:00"}～${rules.punch_out_window_end || "23:59"}`
      ].join("\n");
      const checkInDone = !!d.check_in;
      const checkOutDone = !!d.check_out;
      this.setData({
        checkIn: d.check_in || "",
        checkOut: d.check_out || "",
        checkInText: checkInDone ? formatPunchTime(d.check_in) : "未打卡",
        checkOutText: checkOutDone ? formatPunchTime(d.check_out) : "未打卡",
        checkInStatus: statusZh(d.check_in_status, lateM),
        checkOutStatus: statusZh(d.check_out_status, earlyM),
        checkInDone,
        checkOutDone,
        checkInSourceLabel: sourceLabel(d.check_in_source),
        shiftName,
        rulesText: text,
        demo: !!d.demo,
        tip: ""
      });
    } catch (e) {
      console.warn(e);
      this.setData({ tip: (e && e.message) || "今日状态加载失败（仍可尝试打卡）" });
    }
  },

  async loadBio(attendance) {
    try {
      const res = await attendance.biometricStatus();
      const d = (res && res.data) || {};
      this.setData({ enrolled: !!d.enrolled });
    } catch (e) {
      console.warn(e);
      this.setData({
        enrolled: false,
        tip: (e && e.message) || "人脸状态加载失败，请下拉重试"
      });
    }
  },

  _nav(url) {
    clearUiBlockers();
    wx.navigateTo({
      url,
      fail: (err) => {
        wx.redirectTo({
          url,
          fail: () => {
            wx.showModal({
              title: "无法打开页面",
              content: (err && err.errMsg) || "请重新编译小程序后重试",
              showCancel: false
            });
          }
        });
      }
    });
  },

  goEnroll() {
    clearUiBlockers();
    wx.showToast({ title: "打开人脸录入…", icon: "none", duration: 800 });
    this._nav("/pages/attendance/enroll");
  },

  goPunchIn() {
    clearUiBlockers();
    if (this.data.checkInDone) {
      wx.showModal({
        title: "今日上班已完成",
        content:
          (this.data.checkInSourceLabel === "补卡通过"
            ? "PC 补卡申请已通过，系统已记入今日上班，"
            : "今日已现场打过上班卡，") + "无需再打。若要下班请点「下班打卡」。",
        showCancel: false
      });
      return;
    }
    if (!this.data.enrolled) {
      wx.showModal({
        title: "请先录入人脸",
        content: "打卡前需完成本人脸录入（仅用于考勤比对）",
        confirmText: "去录入",
        success: (r) => {
          if (r.confirm) this.goEnroll();
        }
      });
      return;
    }
    wx.showToast({ title: "打开上班打卡…", icon: "none", duration: 800 });
    this._nav("/pages/attendance/punch?type=in");
  },

  goPunchOut() {
    clearUiBlockers();
    if (this.data.checkOutDone) {
      wx.showModal({
        title: "今日下班已完成",
        content: "今日下班已记入，无需再打。",
        showCancel: false
      });
      return;
    }
    if (!this.data.checkInDone) {
      wx.showModal({
        title: "请先完成上班",
        content: "需先有上班记录（现场打卡或 PC 补卡通过）后，才能下班打卡。",
        showCancel: false
      });
      return;
    }
    if (!this.data.enrolled) {
      wx.showModal({
        title: "请先录入人脸",
        content: "打卡前需完成本人脸录入",
        confirmText: "去录入",
        success: (r) => {
          if (r.confirm) this.goEnroll();
        }
      });
      return;
    }
    wx.showToast({ title: "打开下班打卡…", icon: "none", duration: 800 });
    this._nav("/pages/attendance/punch?type=out");
  }
});
