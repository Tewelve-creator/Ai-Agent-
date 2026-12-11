/**
 * 人脸打卡页：camera + GPS + multipart 提交
 * camera 原生层会挡住同区域普通 button，拍照用 cover-view；拍完销毁 camera。
 */
const attendance = require("../../utils/attendance");
const auth = require("../../utils/auth");
const { clearUiBlockers } = require("../../utils/ui");
// 与库表 attendance_sites 默认围栏一致（保定理工学院东院，GCJ-02 近似）
const CAMPUS = { name: "保定理工学院东院", lat: 38.818143, lng: 115.484621 };
Page({
  data: {
    type: "in",
    loading: false,
    locating: false,
    locationText: "定位中…",
    locationHint: "",
    lat: null,
    lng: null,
    facePath: "",
    cameraReady: true,
    allowCampusDemo: false
  },
  _faceBase64: "",
  onShow() {
    clearUiBlockers();
  },
  async onLoad(query) {
    const s0 = await auth.requireLogin();
    if (!s0) return;
    let allowCampusDemo = false;
    try {
      allowCampusDemo = attendance.allowCampusDemoLocation(wx.getSystemInfoSync());
    } catch (e) {}
    this.setData({ allowCampusDemo });
    attendance.cleanupFaceCache();
    this.setData({ type: query.type === "out" ? "out" : "in" });
    this._ensureCameraAuth();
    this.onLocate();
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
            content: "打卡需现场拍照，请开启摄像头权限",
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
                content: "无法现场拍照打卡，请允许使用摄像头后重试",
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
  _setLocation(lat, lng, source) {
    const distKm = this._distanceKm(lat, lng, CAMPUS.lat, CAMPUS.lng);
    let hint = `距校区约 ${distKm < 1 ? `${Math.round(distKm * 1000)}m` : `${distKm.toFixed(1)}km`}`;
    if (source.indexOf("校区") >= 0 || distKm < 1) {
      hint = `已位于「${CAMPUS.name}」围栏中心附近（${hint}）`;
    } else if (lat > 22.5 && lat < 24 && lng > 112.5 && lng < 114.5 && distKm > 50) {
      hint +=
        "。当前像是模拟器默认定位（广州），不是保定：请点「演示：校区定位」或重新编译（开发者工具已自动用校区坐标）";
    } else if (distKm > 5) {
      hint += "。离围栏较远，真机请开定位权限后点「重新定位」";
    }
    this.setData({
      lat,
      lng,
      locationText: `${lat.toFixed(5)}, ${lng.toFixed(5)}（${source}）`,
      locationHint: hint,
      locating: false
    });
  },
  _distanceKm(lat1, lng1, lat2, lng2) {
    const toRad = (d) => (d * Math.PI) / 180;
    const r = 6371;
    const dLat = toRad(lat2 - lat1);
    const dLng = toRad(lng2 - lng1);
    const a =
      Math.sin(dLat / 2) ** 2 +
      Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLng / 2) ** 2;
    return 2 * r * Math.asin(Math.sqrt(a));
  },
  onLocate() {
    this.setData({ locating: true, locationText: "定位中…", locationHint: "" });
    let platform = "";
    try {
      platform = (wx.getSystemInfoSync() || {}).platform || "";
    } catch (e) {
      /* ignore */
    }
    if (platform === "devtools") {
      this._setLocation(CAMPUS.lat, CAMPUS.lng, "开发者工具·校区");
      return;
    }
    wx.getLocation({
      type: "gcj02",
      isHighAccuracy: true,
      success: (res) => {
        this._setLocation(res.latitude, res.longitude, "GPS");
      },
      fail: (err) => {
        this.setData({
          locating: false,
          locationText: "定位失败",
          locationHint:
            (err && err.errMsg) ||
            "请授权定位，或在开发者工具中设置模拟位置 / 使用「演示：校区定位」"
        });
        wx.showModal({
          title: "定位失败",
          content: "请检查定位权限。开发者工具请手动设置模拟位置，或使用「演示：校区定位」。",
          showCancel: false
        });
      }
    });
  },
  onUseCampusLocation() {
    if (!this.data.allowCampusDemo) {
      wx.showToast({ title: "正式环境禁用模拟定位", icon: "none" });
      return;
    }
    this._setLocation(CAMPUS.lat, CAMPUS.lng, "演示·校区");
    wx.showToast({ title: "已使用校区坐标", icon: "success" });
  },
  async onSubmit() {
    if (this.data.loading) return;
    if (this.data.lat == null || this.data.lng == null) {
      wx.showModal({
        title: "尚未定位",
        content: "请先获取定位后再提交",
        showCancel: false
      });
      return;
    }
    if (!this.data.facePath && !this._faceBase64) {
      wx.showModal({
        title: "尚未拍照",
        content: "请先现场拍摄人脸后再提交",
        showCancel: false
      });
      return;
    }
    this.setData({ loading: true });
    try {
      const res = await attendance.punch({
        type: this.data.type,
        lat: this.data.lat,
        lng: this.data.lng,
        filePath: this.data.facePath,
        base64: this._faceBase64,
        client: "miniprogram"
      });
      const d = (res && res.data) || {};
      const ok = !!d.ok;
      if (ok) {
        attendance.removeLocalFaceFile(this.data.facePath);
        this._faceBase64 = "";
      }
      wx.showModal({
        title: ok ? "打卡成功" : "打卡未通过",
        content: d.message || (ok ? "已记录" : d.reason_code || "失败"),
        showCancel: !ok,
        cancelText: "重拍",
        confirmText: ok ? "确定" : "知道了",
        success: (r) => {
          if (ok) {
            wx.navigateBack();
            return;
          }
          if (r.cancel) this._clearFace();
        }
      });
    } catch (e) {
      wx.showModal({
        title: "打卡失败",
        content: (e && e.message) || "请稍后重试",
        showCancel: true,
        cancelText: "重拍",
        confirmText: "知道了",
        success: (r) => {
          if (r.cancel) this._clearFace();
        }
      });
    } finally {
      this.setData({ loading: false });
    }
  }
});
