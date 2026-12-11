/**
 * 统一请求封装 —— 打卡 / 任务模块共用
 * 后端：aioffice-system FastAPI  /api/v1/*
 * 能力：X-Request-Id · 网络/5xx 退避重试 · telemetry 耗时
 */
const guard = require("./login_guard");
const telemetry = require("./telemetry");

/**
 * 请求超时：wx.request 默认 60s，后端不可达时守卫页会静默挂起近一分钟
 * （表现为「白屏 / 加载半天」）。10s 快速失败并给出明确提示。
 */
const REQ_TIMEOUT_MS = 10000;
/** 网络失败 / 502–504 额外重试次数（不含首次） */
const NET_RETRY_MAX = 2;
const IS_TEST = typeof jest !== "undefined";
const NET_RETRY_DELAYS = IS_TEST ? [0, 0] : [300, 800];

function makeRequestId() {
  return `mp_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function shouldRetryStatus(statusCode) {
  return statusCode === 502 || statusCode === 503 || statusCode === 504;
}

function getAppSafe() {
  return getApp();
}

function getBase() {
  const app = getAppSafe();
  return (app && app.globalData && app.globalData.apiBase) || "http://192.168.43.7:8000/api/v1";
}

function friendlyRequestFail(errMsg, fallback) {
  const msg = (errMsg || "").toString();
  if (/url not in domain list/i.test(msg)) {
    return (
      "请求域名未在合法列表中。请在微信开发者工具：详情 → 本地设置，勾选「不校验合法域名…」，" +
      "然后重新编译并重新开始「真机调试」（不要用「预览」二维码）。同时确认 app.js 的 apiBase 是电脑局域网 IP，不要用 127.0.0.1。"
    );
  }
  if (/ERR_CONNECTION_REFUSED|connect fail|timed out/i.test(msg)) {
    return (
      "连不上后端。真机请把 app.js 的 apiBase 改成电脑局域网 IP（如 http://10.x.x.x:8000/api/v1），" +
      "并确认电脑已启动后端、手机与电脑同一 WiFi。"
    );
  }
  return msg || fallback || "网络异常";
}

/** 把 FastAPI / 业务错误整理成可读短句（供 Modal，勿塞进 Toast） */
function formatApiError(detail, fallback) {
  if (detail == null || detail === "") return fallback || "请求失败";
  if (typeof detail === "string") {
    if (detail.trim().startsWith("<") || detail.length > 180) {
      return fallback || "服务暂时异常，请重试";
    }
    return detail;
  }
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (!item) return "";
        if (typeof item === "string") return item;
        if (typeof item.msg === "string") return item.msg;
        if (typeof item.message === "string") return item.message;
        return "";
      })
      .filter(Boolean);
    return parts.join("；") || fallback || "请求失败";
  }
  if (typeof detail === "object") {
    if (typeof detail.message === "string") return detail.message;
    if (typeof detail.msg === "string") return detail.msg;
    if (typeof detail.detail === "string") return detail.detail;
  }
  return fallback || "请求失败";
}

function clearSession() {
  const app = getAppSafe();
  if (!app) return;
  app.globalData.ownerId = "";
  app.globalData.ticket = "";
  app.globalData.phone = "";
  app.globalData.authMode = "";
  app.globalData.userLabel = "";
  app.globalData.role = "employee";
  app.globalData.roleLabel = "";
  try {
    wx.removeStorageSync("aioffice.session");
  } catch (e) {
    /* ignore */
  }
}

/**
 * 续期现有票据（保留同一 ownerId / 手机号身份）。
 * 失败时不要悄悄换成匿名票，否则会「换人」导致打卡记录对不上。
 */
function isPhoneSessionActive() {
  try {
    const app = getAppSafe();
    if (app && app.globalData && app.globalData.authMode === "phone" && app.globalData.phone) {
      return true;
    }
    const cached = wx.getStorageSync("aioffice.session") || {};
    return !!(cached.authMode === "phone" && cached.phone && cached.ownerId && cached.ticket);
  } catch (e) {
    return false;
  }
}

function renewTicket() {
  const app = getAppSafe();
  const ownerId = (app.globalData && app.globalData.ownerId) || "";
  const ticket = (app.globalData && app.globalData.ticket) || "";
  if (!ownerId || !ticket) {
    return Promise.reject(new Error("未登录"));
  }
  return new Promise((resolve, reject) => {
    wx.request({
      url: `${getBase()}/auth/refresh`,
      method: "POST",
      data: { owner_id: ownerId, ticket },
      header: { "Content-Type": "application/json" },
      timeout: REQ_TIMEOUT_MS,
      success(r) {
        if (r.statusCode >= 200 && r.statusCode < 300) {
          const d = (r.data && r.data.data) || {};
          if (app && typeof app.setSession === "function") {
            app.setSession({
              ownerId: d.owner_id || ownerId,
              ticket: d.ticket,
              role: d.role || app.globalData.role
            });
          }
          resolve(d);
          return;
        }
        // 附带状态码：守卫据此区分「票据失效(401/403)」与「服务异常(5xx)」，
        // 避免 5xx 空详情落到兜底文案被误判为登录过期
        const err = new Error(formatApiError(r.data && r.data.detail, "登录已过期，请重新登录"));
        err.statusCode = r.statusCode;
        reject(err);
      },
      fail(err) {
        reject(new Error(friendlyRequestFail(err && err.errMsg, "无法连接后端")));
      }
    });
  });
}

/**
 * 演示：用稳定 demo-session（王主管/小李），与 PC 人审 owner 对齐。
 * 勿再签发随机 /auth/ticket，否则交办/人审对不上。
 */
function issueDemoTicket() {
  const app = getAppSafe();
  const accountKey =
    (app && app.globalData && app.globalData.accountKey) ||
    (wx.getStorageSync("aioffice.session") || {}).accountKey ||
    "";
  const role =
    (app && app.globalData && app.globalData.role) ||
    (wx.getStorageSync("aioffice.session") || {}).role ||
    "staff";
  const key = accountKey || (role === "boss" ? "boss" : "staff");

  return new Promise((resolve, reject) => {
    wx.request({
      url: `${getBase()}/auth/demo-session`,
      method: "POST",
      timeout: REQ_TIMEOUT_MS,
      data: { account_key: key },
      header: { "Content-Type": "application/json" },
      success(r) {
        if (r.statusCode >= 200 && r.statusCode < 300) {
          const d = (r.data && r.data.data) || {};
          if (app && typeof app.setSession === "function") {
            app.setSession({
              ownerId: d.owner_id,
              ticket: d.ticket,
              userLabel: d.name || app.globalData.userLabel || "小程序用户",
              role: d.role || key,
              title: d.title || app.globalData.title || "",
              accountKey: d.account_key || key,
              phone: "",
              authMode: "demo",
              roleLabel: ""
            });
          }
          resolve(d);
        } else {
          reject(new Error(formatApiError(r.data && r.data.detail, "登录票据获取失败")));
        }
      },
      fail(err) {
        reject(new Error(friendlyRequestFail(err && err.errMsg, "无法连接后端，请确认 8000 端口已启动")));
      }
    });
  });
}

/** @deprecated 使用 renewTicket / issueDemoTicket；保留别名兼容旧调用 */
function refreshTicket() {
  const app = getAppSafe();
  if (app.globalData && app.globalData.authMode === "phone" && app.globalData.ownerId) {
    return renewTicket();
  }
  // 演示号：优先续期；失败再按 account_key 重签稳定 demo-session
  return renewTicket().catch(() => {
    clearSession();
    return issueDemoTicket();
  });
}

function requestOnce({ url, method, data, header, requestId, timeout }) {
  const app = getAppSafe();
  const ownerId = (app.globalData && app.globalData.ownerId) || "";
  const ticket = (app.globalData && app.globalData.ticket) || "";
  const started = Date.now();
  const reqTimeout = Number(timeout) > 0 ? Number(timeout) : REQ_TIMEOUT_MS;
  return new Promise((resolve, reject) => {
    wx.request({
      url: `${getBase()}${url}`,
      method,
      data,
      timeout: reqTimeout,
      header: {
        "Content-Type": "application/json",
        "X-Request-Id": requestId,
        ...(ownerId ? { "X-Owner-Id": ownerId } : {}),
        ...(ticket ? { "X-Owner-Ticket": ticket } : {}),
        ...header
      },
      success(res) {
        resolve({
          kind: "http",
          statusCode: res.statusCode,
          data: res.data,
          ms: Date.now() - started
        });
      },
      fail(err) {
        reject({
          kind: "network",
          errMsg: (err && err.errMsg) || "",
          ms: Date.now() - started
        });
      }
    });
  });
}

/**
 * @param {{ url: string, method?: string, data?: any, header?: object, timeout?: number, noRetry?: boolean, _authRetried?: boolean, _netAttempt?: number, _requestId?: string }} opts
 */
async function request(opts) {
  const {
    url,
    method = "GET",
    data,
    header = {},
    timeout,
    noRetry = false,
    _authRetried = false,
    _netAttempt = 0,
    _requestId
  } = opts || {};
  const app = getAppSafe();
  const requestId = _requestId || makeRequestId();
  const retried = _netAttempt > 0 || _authRetried;
  const netRetryMax = noRetry ? 0 : NET_RETRY_MAX;

  let outcome;
  try {
    outcome = await requestOnce({
      url,
      method,
      data,
      header,
      requestId,
      timeout
    });
  } catch (netErr) {
    const ms = (netErr && netErr.ms) || 0;
    if (_netAttempt < netRetryMax) {
      await sleep(NET_RETRY_DELAYS[_netAttempt] || 800);
      return request({
        url,
        method,
        data,
        header,
        timeout,
        noRetry,
        _authRetried,
        _netAttempt: _netAttempt + 1,
        _requestId: requestId
      });
    }
    const msg = friendlyRequestFail(
      netErr && netErr.errMsg,
      "网络异常，请确认后端已启动"
    );
    telemetry.record({
      url,
      method,
      status: 0,
      ms,
      requestId,
      retried,
      ok: false,
      error: msg
    });
    throw new Error(msg);
  }

  const { statusCode, data: body, ms } = outcome;

  if (statusCode >= 200 && statusCode < 300) {
    telemetry.record({
      url,
      method,
      status: statusCode,
      ms,
      requestId,
      retried,
      ok: true
    });
    return body;
  }

  const raw = body && (body.detail != null ? body.detail : body.message);

  if (!_authRetried && statusCode === 401) {
    const mode = (app.globalData && app.globalData.authMode) || "";
    const phoneMode =
      mode === "phone" ||
      (typeof isPhoneSessionActive === "function" && isPhoneSessionActive());
    const renew = phoneMode
      ? renewTicket()
      : renewTicket().catch(() => {
          if (typeof isPhoneSessionActive === "function" && isPhoneSessionActive()) {
            return Promise.reject(new Error("当前为手机号登录，禁止签发演示票"));
          }
          clearSession();
          return issueDemoTicket();
        });
    try {
      await renew;
      return request({
        url,
        method,
        data,
        header,
        timeout,
        noRetry,
        _authRetried: true,
        _netAttempt: 0,
        _requestId: requestId
      });
    } catch (err) {
      if (phoneMode || mode === "phone") {
        clearSession();
        guard.clearSessionVerified();
        guard.redirectToLogin();
        const msg = (err && err.message) || "登录已过期，请重新登录";
        telemetry.record({
          url,
          method,
          status: statusCode,
          ms,
          requestId,
          retried: true,
          ok: false,
          error: msg
        });
        throw new Error(msg);
      }
      telemetry.record({
        url,
        method,
        status: statusCode,
        ms,
        requestId,
        retried: true,
        ok: false,
        error: (err && err.message) || "鉴权失败"
      });
      throw err;
    }
  }

  if (shouldRetryStatus(statusCode) && _netAttempt < netRetryMax) {
    await sleep(NET_RETRY_DELAYS[_netAttempt] || 800);
    return request({
      url,
      method,
      data,
      header,
      timeout,
      noRetry,
      _authRetried,
      _netAttempt: _netAttempt + 1,
      _requestId: requestId
    });
  }

  const friendly =
    statusCode >= 500
      ? formatApiError(raw, "服务暂时异常，请重新编译小程序或稍后重试")
      : formatApiError(raw, `HTTP ${statusCode}`);
  telemetry.record({
    url,
    method,
    status: statusCode,
    ms,
    requestId,
    retried,
    ok: false,
    error: friendly
  });
  throw new Error(friendly);
}

module.exports = {
  request,
  isPhoneSessionActive,
  getBase,
  formatApiError,
  friendlyRequestFail,
  refreshTicket,
  renewTicket,
  issueDemoTicket,
  clearSession
};
