/**
 * 全局登录守卫（路由拦截 + 登录回跳）
 *
 * 职责边界：
 * - 只做「页面级拦截」「回跳目标记录」「登录后回跳」「验证态标记」
 * - 不发起网络请求、不 require request/auth（避免循环依赖）
 *   会话的后端校验统一在 utils/auth.requireLogin() 中完成
 *
 * 约定：
 * - 一切进入登录页的跳转都用 wx.reLaunch：清空页面栈，
 *   保证登录页无法回退到未授权页面（含分享直达的首页）
 */
const STORAGE_KEY = "aioffice.login_redirect";
const LOGIN_PATH = "/pages/login/index";
const HOME_PATH = "/pages/index/index";

// tabBar 页面：回跳时必须用 switchTab（redirectTo 打不开 tabBar 页）
const TAB_PATHS = [
  "/pages/index/index",
  "/pages/review/index",
  "/pages/task/index",
  "/pages/attendance/index",
  "/pages/mine/index"
];

// 会话后端校验通过后的缓存时长：TTL 内切页零等待。
// 票据本身 24h 有效，5 分钟窗口兼顾安全与流畅（此前 60s 导致频繁切页都要等 /auth/refresh）
const VERIFY_TTL_MS = 5 * 60 * 1000;

let _verifiedAt = 0;
let _redirectingUntil = 0;

function _pageToPath(page) {
  const route = "/" + (page.route || page.__route__ || "");
  const opts = page.options || {};
  const qs = Object.keys(opts)
    .map((k) => `${k}=${opts[k]}`)
    .join("&");
  return qs ? `${route}?${qs}` : route;
}

/** 记录「当前页面」为登录成功后的回跳目标（登录页自身不记录） */
function saveLoginRedirect() {
  try {
    const pages = getCurrentPages();
    if (!pages.length) return;
    const path = _pageToPath(pages[pages.length - 1]);
    if (!path || path.indexOf(LOGIN_PATH) === 0) return;
    wx.setStorageSync(STORAGE_KEY, path);
  } catch (e) {
    /* ignore */
  }
}

/** 取出并清除回跳目标（一次性） */
function consumeLoginRedirect() {
  try {
    const target = wx.getStorageSync(STORAGE_KEY) || "";
    if (target) wx.removeStorageSync(STORAGE_KEY);
    return target || "";
  } catch (e) {
    return "";
  }
}

/**
 * 跳转登录页（全局唯一入口）：
 * 记录回跳目标 → reLaunch 清空页面栈（登录页不可回退）
 * 内置 1.5s 防抖，避免多页面同时触发重复 reLaunch
 * @param {{ force?: boolean }} [opts] force=true 时忽略防抖（退出登录必须立刻跳转）
 */
function redirectToLogin(opts) {
  const force = !!(opts && opts.force);
  const now = Date.now();
  if (!force && now < _redirectingUntil) return;
  _redirectingUntil = now + 1500;
  if (!force) {
    saveLoginRedirect();
  } else {
    // 主动退出：清掉回跳，避免立刻又回到已退出页
    try {
      wx.removeStorageSync(STORAGE_KEY);
    } catch (e) {
      /* ignore */
    }
  }
  wx.reLaunch({
    url: LOGIN_PATH,
    fail: () => {
      setTimeout(() => wx.reLaunch({ url: LOGIN_PATH }), 0);
    }
  });
}

/** 登录成功后回跳原目标页；无记录时回首页 */
function navigateAfterLogin() {
  const target = consumeLoginRedirect() || HOME_PATH;
  const base = target.split("?")[0];
  if (TAB_PATHS.indexOf(base) >= 0) {
    wx.switchTab({
      url: base,
      fail: () => wx.reLaunch({ url: HOME_PATH })
    });
    return;
  }
  wx.redirectTo({
    url: target,
    fail: () => wx.reLaunch({ url: HOME_PATH })
  });
}

/** —— 会话「已通过后端校验」标记（进程内，短 TTL）—— */

function markSessionVerified() {
  _verifiedAt = Date.now();
}

function clearSessionVerified() {
  _verifiedAt = 0;
}

function isSessionVerified() {
  return _verifiedAt > 0 && Date.now() - _verifiedAt < VERIFY_TTL_MS;
}

module.exports = {
  LOGIN_PATH,
  HOME_PATH,
  saveLoginRedirect,
  consumeLoginRedirect,
  redirectToLogin,
  navigateAfterLogin,
  markSessionVerified,
  clearSessionVerified,
  isSessionVerified
};
