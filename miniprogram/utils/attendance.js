/**
 * 考勤 API —— 对接 FastAPI /api/v1/attendance/*
 *
 * 人脸图处理策略（修复 USER_DATA 配额写满）：
 * 1. 优先：压缩后直接读临时路径 base64，不落 USER_DATA_PATH
 * 2. 回退：覆盖写入单一文件 face_capture.jpg（不再每次 Date.now 新文件）
 * 3. 启动/写入失败：清理历史 face_upload_* / face_capture*
 */
const { request, getBase, formatApiError, friendlyRequestFail, renewTicket, refreshTicket, clearSession } = require("./request");
const guard = require("./login_guard");
const FACE_FILE_PREFIX = "face_upload_";
const FACE_FILE_FIXED = "face_capture.jpg";
/** 人脸上传超时（大图 base64，略宽于普通 API） */
const UPLOAD_TIMEOUT_MS = 30000;
function getAppSafe() {
  return getApp();
}
function authHeader() {
  const app = getAppSafe();
  const ownerId = (app.globalData && app.globalData.ownerId) || "";
  const ticket = (app.globalData && app.globalData.ticket) || "";
  const h = {};
  if (ownerId) h["X-Owner-Id"] = ownerId;
  if (ticket) h["X-Owner-Ticket"] = ticket;
  return h;
}
function collectDeviceInfo() {
  return new Promise((resolve) => {
    const info = {
      device_model: "",
      os: "",
      app_version: "",
      network: "",
      battery: null
    };
    try {
      const sys = wx.getSystemInfoSync();
      info.device_model = sys.model || sys.brand || "";
      info.os = `${sys.system || ""}`.trim();
      info.app_version = sys.version || "";
    } catch (e) {
      /* ignore */
    }
    wx.getNetworkType({
      success(res) {
        info.network = res.networkType || "";
        finish();
      },
      fail() {
        finish();
      }
    });
    function finish() {
      if (typeof wx.getBatteryInfo === "function") {
        wx.getBatteryInfo({
          success(b) {
            info.battery = typeof b.level === "number" ? b.level : null;
            resolve(info);
          },
          fail() {
            resolve(info);
          }
        });
      } else {
        resolve(info);
      }
    }
  });
}
function todayStatus() {
  return request({ url: "/attendance/today" });
}
function biometricStatus() {
  return request({ url: "/attendance/biometric/status" });
}
function settings() {
  return request({ url: "/attendance/settings" });
}
function userDataRoot() {
  return (wx.env && wx.env.USER_DATA_PATH) || "";
}
function isStorageLimitError(err) {
  const msg = String((err && (err.errMsg || err.message)) || err || "");
  return /maximum size|storage limit|exceeded|文件存储|上限/i.test(msg);
}
function safeUnlink(fs, path) {
  if (!path) return;
  try {
    fs.unlinkSync(path);
  } catch (e) {
    try {
      fs.unlink({ filePath: path });
    } catch (e2) {
      /* ignore */
    }
  }
}
/**
 * 清理本小程序用户目录里堆积的人脸缓存（含历史 face_upload_*.jpg）。
 */
function cleanupFaceCache() {
  const root = userDataRoot();
  if (!root) return 0;
  const fs = wx.getFileSystemManager();
  let removed = 0;
  try {
    const names = fs.readdirSync(root) || [];
    names.forEach((name) => {
      const n = String(name || "");
      if (
        n === FACE_FILE_FIXED ||
        n.indexOf(FACE_FILE_PREFIX) === 0 ||
        /^face_capture/i.test(n) ||
        /^face_upload/i.test(n)
      ) {
        safeUnlink(fs, `${root}/${n}`);
        removed += 1;
      }
    });
  } catch (e) {
    /* ignore */
  }
  return removed;
}
function removeLocalFaceFile(path) {
  const p = String(path || "").trim();
  if (!p) return;
  const root = userDataRoot();
  // 只删我们写入的用户目录文件，不碰系统临时文件
  if (root && p.indexOf(root) === 0) {
    safeUnlink(wx.getFileSystemManager(), p);
  }
}
function compressImage(src, quality) {
  return new Promise((resolve) => {
    if (typeof wx.compressImage !== "function") {
      resolve(src);
      return;
    }
    wx.compressImage({
      src,
      quality: quality || 70,
      success(c) {
        resolve((c && c.tempFilePath) || src);
      },
      fail() {
        resolve(src);
      }
    });
  });
}
function readFileAsBase64(filePath) {
  return new Promise((resolve, reject) => {
    wx.getFileSystemManager().readFile({
      filePath,
      encoding: "base64",
      success(res) {
        const data = res && res.data;
        if (!data) {
          reject(new Error("读取照片失败，请重拍"));
          return;
        }
        resolve(typeof data === "string" ? data : "");
      },
      fail(err) {
        reject(new Error((err && err.errMsg) || "读取照片失败，请重拍"));
      }
    });
  });
}
function writeBufferToFixedPath(data) {
  return new Promise((resolve, reject) => {
    const root = userDataRoot();
    if (!root) {
      reject(new Error("本地存储不可用，请升级微信或换真机重试"));
      return;
    }
    const fs = wx.getFileSystemManager();
    const dest = `${root}/${FACE_FILE_FIXED}`;
    const doWrite = (retried) => {
      // 覆盖前先删，避免部分机型 writeFile 追加/占额异常
      safeUnlink(fs, dest);
      fs.writeFile({
        filePath: dest,
        data,
        success() {
          try {
            fs.accessSync(dest);
            resolve(dest);
          } catch (e) {
            reject(new Error("照片不可读，请重拍或换真机后重试"));
          }
        },
        fail(err) {
          if (!retried && isStorageLimitError(err)) {
            cleanupFaceCache();
            doWrite(true);
            return;
          }
          reject(new Error((err && err.errMsg) || "保存照片失败，请重拍"));
        }
      });
    };
    cleanupFaceCache();
    doWrite(false);
  });
}
function copyToFixedPath(srcPath) {
  return new Promise((resolve, reject) => {
    const root = userDataRoot();
    if (!root) {
      reject(new Error("本地存储不可用，请升级微信或换真机重试"));
      return;
    }
    const fs = wx.getFileSystemManager();
    const dest = `${root}/${FACE_FILE_FIXED}`;
    const doCopy = (retried) => {
      safeUnlink(fs, dest);
      fs.copyFile({
        srcPath,
        destPath: dest,
        success() {
          try {
            fs.accessSync(dest);
            resolve(dest);
          } catch (e) {
            reject(new Error("照片不可读，请重拍或换真机后重试"));
          }
        },
        fail(err) {
          if (!retried && isStorageLimitError(err)) {
            cleanupFaceCache();
            doCopy(true);
            return;
          }
          // copy 失败：读源再写
          fs.readFile({
            filePath: srcPath,
            success(r) {
              writeBufferToFixedPath(r.data).then(resolve).catch(reject);
            },
            fail(readErr) {
              reject(
                new Error(
                  (readErr && readErr.errMsg) ||
                    (err && err.errMsg) ||
                    "本地图片不可用，请重拍"
                )
              );
            }
          });
        }
      });
    };
    cleanupFaceCache();
    doCopy(false);
  });
}
/**
 * 拍照后准备可上传图片：优先内存 base64，避免占满 USER_DATA。
 * 返回 { path, base64 }；path 可能是临时路径或单一落盘文件。
 */
function prepareFaceImage(tempPath) {
  const src = String(tempPath || "").trim();
  if (!src) {
    return Promise.reject(new Error("未获得图片，请重拍"));
  }
  return compressImage(src, 85).then((compressed) =>
    readFileAsBase64(compressed)
      .then((b64) => {
        if (!b64) {
          return Promise.reject(new Error("照片内容为空，请重拍"));
        }
        return { path: compressed, base64: b64 };
      })
      .catch(() =>
        // 临时路径读失败（部分环境）：落单一固定文件再读
        copyToFixedPath(compressed).then((saved) =>
          readFileAsBase64(saved).then((b64) => {
            if (!b64) {
              return Promise.reject(new Error("照片内容为空，请重拍"));
            }
            return { path: saved, base64: b64 };
          })
        )
      )
  );
}
/**
 * 兼容旧调用：保证返回可读本地路径（尽量覆盖单文件，不再无限新增）。
 */
function persistImageForUpload(tempPath) {
  return prepareFaceImage(tempPath).then((prepared) => prepared.path);
}
function toFormDataStrings(form) {
  const out = {};
  Object.keys(form || {}).forEach((k) => {
    const v = form[k];
    out[k] = v == null ? "" : String(v);
  });
  return out;
}
function handleUploadResponse(res, path, form, filePath, base64, _retried, resolve, reject) {
  let body = res.data;
  try {
    body = typeof body === "string" ? JSON.parse(body) : body;
  } catch (e) {
    /* keep raw */
  }
  if (res.statusCode >= 200 && res.statusCode < 300) {
    resolve(body);
    return;
  }
  if (!_retried && res.statusCode === 401) {
    const app = getAppSafe();
    const mode =
      (app.globalData && app.globalData.authMode) ||
      ((app.globalData && app.globalData.phone) ? "phone" : "");
    const renew = mode === "phone" ? renewTicket() : refreshTicket();
    renew
      .then(() => uploadForm(path, form, filePath, true, base64))
      .then(resolve)
      .catch((err) => {
        const status = err && err.statusCode;
        if (
          (mode === "phone" || (app.globalData && app.globalData.authMode === "phone")) &&
          status === 401
        ) {
          clearSession();
          guard.clearSessionVerified();
          guard.redirectToLogin({ force: true });
          reject(new Error((err && err.message) || "登录已过期，请重新登录"));
          return;
        }
        reject(err);
      });
    return;
  }
  const raw = body && (body.detail != null ? body.detail : body.message);
  reject(new Error(formatApiError(raw, `HTTP ${res.statusCode}`)));
}
/**
 * 小程序优先走 base64 + wx.request，避开开发者工具 wx.uploadFile file not found。
 */
function uploadForm(path, form, filePath, _retried = false, readyBase64 = "") {
  const url = `${getBase()}${path}`;
  const header = authHeader();
  const formData = toFormDataStrings(form);
  if (!filePath && !readyBase64) {
    return request({ url: path, method: "POST", data: form });
  }
  const ensurePayload = readyBase64
    ? Promise.resolve({ localPath: filePath || "", b64: readyBase64 })
    : prepareFaceImage(filePath).then((p) => ({ localPath: p.path, b64: p.base64 }));
  return ensurePayload.then(({ localPath, b64 }) => {
    if (!b64) {
      return Promise.reject(new Error("照片内容为空，请重拍"));
    }
    return new Promise((resolve, reject) => {
      wx.request({
        url,
        method: "POST",
        timeout: UPLOAD_TIMEOUT_MS,
        header: {
          "content-type": "application/x-www-form-urlencoded",
          ...header
        },
        data: {
          ...formData,
          image_base64: b64
        },
        success(res) {
          handleUploadResponse(res, path, form, localPath, b64, _retried, resolve, reject);
        },
        fail(err) {
          if (!localPath) {
            reject(new Error(friendlyRequestFail((err && err.errMsg) || "", "上传失败，请重试")));
            return;
          }
          wx.uploadFile({
            url,
            filePath: localPath,
            name: "file",
            formData,
            header,
            timeout: UPLOAD_TIMEOUT_MS,
            success(res) {
              handleUploadResponse(res, path, form, localPath, b64, _retried, resolve, reject);
            },
            fail(upErr) {
              const msg =
                (err && err.errMsg) ||
                (upErr && upErr.errMsg) ||
                "网络异常，请检查后端地址";
              reject(new Error(friendlyRequestFail(msg, "上传失败，请重试")));
            }
          });
        }
      });
    });
  });
}
async function punch({ type, lat, lng, filePath, base64, client }) {
  const device = await collectDeviceInfo();
  const form = {
    type: type || "in",
    lat: lat == null ? "" : String(lat),
    lng: lng == null ? "" : String(lng),
    client: client || "miniprogram",
    capture_source: "camera",
    device_info: JSON.stringify(device)
  };
  return uploadForm("/attendance/punch", form, filePath, false, base64 || "");
}
async function enrollFace(filePath, base64) {
  const device = await collectDeviceInfo();
  return uploadForm(
    "/attendance/biometric/enroll",
    {
      capture_source: "camera",
      device_info: JSON.stringify(device)
    },
    filePath,
    false,
    base64 || ""
  );
}
/** 仅开发者工具允许「校区定位」演示，正式真机禁用 GPS 伪装入口 */
function allowCampusDemoLocation(systemInfo) {
  try {
    const info = systemInfo || {};
    return info.platform === "devtools";
  } catch (e) {
    return false;
  }
}

module.exports = {
  punch,
  todayStatus,
  biometricStatus,
  settings,
  enrollFace,
  collectDeviceInfo,
  persistImageForUpload,
  prepareFaceImage,
  cleanupFaceCache,
  removeLocalFaceFile,
  allowCampusDemoLocation,
  UPLOAD_TIMEOUT_MS
};

