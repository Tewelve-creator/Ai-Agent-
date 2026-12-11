/**
 * 人脸录入页
 * 注意：camera 为原生组件，普通 button 若叠在其渲染区域会被挡住，表现为点击无反应。
 */
const attendance = require("../../utils/attendance");
const auth = require("../../utils/auth");
const { clearUiBlockers } = require("../../utils/ui");
Page({
  data: {
    loading: false,
    facePath: "",
    cameraReady: true
  },
  _faceBase64: "",
  onShow() {
    clearUiBlockers();
  },
  async onLoad() {
    const s0 = await auth.requireLogin();
    if (!s0) return;
    attendance.cleanupFaceCache();
    this._ensureCameraAuth();
  },
  onUnload() {
    attendance.removeLocalFaceFile(this.data.facePath);
    this._faceBase64 = "";
  },
  _clearFace() {
    attendance.removeLocalFaceFile(this.data.facePath);
    this._faceBase64 = "";
    this.setData({ facePath: "", cameraReady: true });
  },
  _ensureCameraAuth() {
    wx.getSetting({
      success: (res) => {
        if (res.authSetting && res.authSetting["scope.camera"] === false) {
          this.setData({ cameraReady: false });
          wx.showModal({
            title: "需要摄像头权限",
            content: "请在设置中开启摄像头，用于人脸录入",
            confirmText: "去设置",
            success: (r) => {
              if (r.confirm) wx.openSetting({});
            }
          });
          return;
        }
        if (!(res.authSetting && res.authSetting["scope.camera"])) {
          wx.authorize({
            scope: "scope.camera",
            fail: () => {
              this.setData({ cameraReady: false });
              wx.showModal({
                title: "未授权摄像头",
                content: "无法拍照录入，请允许使用摄像头后重试",
                showCancel: false
              });
            }
          });
        }
      }
    });
  },
  onCameraError(e) {
    console.warn("camera error", e);
    this.setData({ cameraReady: false });
    wx.showModal({
      title: "摄像头不可用",
      content: (e && e.detail && e.detail.errMsg) || "请检查权限或换真机重试",
      showCancel: false
    });
  },
  onRetake() {
    this._clearFace();
  },
  onTakePhoto() {
    if (this.data.facePath) {
      wx.showToast({ title: "已拍照，可重拍", icon: "none" });
      return;
    }
    if (!this.data.cameraReady) {
      wx.showModal({
        title: "摄像头不可用",
        content: "请授权摄像头权限后重试",
        showCancel: false
      });
      return;
    }
    let ctx;
    try {
      ctx = wx.createCameraContext("faceCamera", this);
    } catch (err) {
      wx.showModal({
        title: "拍照失败",
        content: "无法初始化摄像头，请重新进入页面",
        showCancel: false
      });
      return;
    }
    wx.showLoading({ title: "拍照中", mask: false });
    ctx.takePhoto({
      quality: "normal",
      success: (res) => {
        const path = (res && res.tempImagePath) || "";
        if (!path) {
          wx.hideLoading();
          wx.showModal({
            title: "拍照失败",
            content: "未获得图片，请重试",
            showCancel: false
          });
          return;
        }
        attendance
          .prepareFaceImage(path)
          .then((prepared) => {
            wx.hideLoading();
            this._faceBase64 = prepared.base64 || "";
            this.setData({ facePath: prepared.path || path });
            wx.showToast({ title: "已拍照", icon: "success" });
          })
          .catch((err) => {
            wx.hideLoading();
            attendance.cleanupFaceCache();
            const msg = (err && err.message) || "请重拍或换真机重试";
            wx.showModal({
              title: "拍照保存失败",
              content: /storage|maximum size|上限/i.test(msg)
                ? "本地缓存已满，已自动清理。请再点一次拍照。"
                : msg,
              showCancel: false
            });
          });
      },
      fail: (err) => {
        wx.hideLoading();
        wx.showModal({
          title: "拍照失败",
          content: (err && err.errMsg) || "请检查摄像头权限后重试",
          showCancel: false
        });
      }
    });
  },
  async onSubmit() {
    if (!this.data.facePath && !this._faceBase64) {
      wx.showModal({
        title: "尚未拍照",
        content: "请先正对镜头拍照后再提交录入",
        showCancel: false
      });
      return;
    }
    if (this.data.loading) return;
    this.setData({ loading: true });
    try {
      await attendance.enrollFace(this.data.facePath, this._faceBase64);
      attendance.removeLocalFaceFile(this.data.facePath);
      this._faceBase64 = "";
      wx.showModal({
        title: "录入成功",
        content: "人脸已保存，可用于打卡比对",
        showCancel: false,
        success: () => wx.navigateBack()
      });
    } catch (e) {
      wx.showModal({
        title: "录入未通过",
        content: (e && e.message) || "请重拍后重试",
        showCancel: false
      });
    } finally {
      this.setData({ loading: false });
    }
  }
});
