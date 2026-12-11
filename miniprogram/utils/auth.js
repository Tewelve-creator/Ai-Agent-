/**
 * 演示账号体系：同一小程序切换「上级 / 下属」身份
 * 使用后端稳定 owner（/auth/demo-session），与 PC 人审提醒对齐
 * 另保留手机号登录能力（考勤与 PC 同步 / pages/login）
 */
const {
  refreshTicket,
  renewTicket,
  request,
  clearSession,
  getBase,
  formatApiError,
  friendlyRequestFail
} = require("./request");
const guard = require("./login_guard");
const { safeHideLoading, safeShowLoading } = require("./ui");

const ACCOUNT_VAULT_KEY = "aioffice.accounts";
const SESSION_KEY = "aioffice.session";
const DEMO_SCHEMA_KEY = "aioffice.demo_schema";
const DEMO_SCHEMA_VER = 3;
const LOGIN_PATH = "/pages/login/index";

/** 凭证失效特征（后端 /auth/refresh 返回 401 时的文案） */
const _TICKET_INVALID_RE = /过期|无效|未登录|请刷新/i;
/** 网络类失败特征（不应误清本地会话） */
const _NETWORK_FAIL_RE = /连接|网络|超时|timeout|timed out|request:fail|连不上|无法连接/i;

/** 预设演示账号（灌答辩数据等内部用；界面不再展示切换入口） */
const DEMO_ACCOUNTS = [
  {
    key: "boss",
    name: "王主管",
    title: "销售经理",
    role: "boss",
    hint: "上级：工作交办、待审把关、催办"
  },
  {
    key: "staff",
    name: "小李专员",
    title: "销售专员",
    role: "staff",
    hint: "下属：我的待办、待审办理、打卡"
  }
];

function getAppSafe() {
  return getApp();
}

function readVault() {
  return wx.getStorageSync(ACCOUNT_VAULT_KEY) || {};
}

function writeVault(vault) {
  wx.setStorageSync(ACCOUNT_VAULT_KEY, vault);
}

function ensureDemoSchema() {
  const ver = wx.getStorageSync(DEMO_SCHEMA_KEY);
  if (ver === DEMO_SCHEMA_VER) return;
  // 旧版随机 ticket 与 PC 人审对不上 → 清空演示保险库后走稳定 demo-session
  // 但手机号登录会话必须保留，否则用户刚登录就会被切回「小李」演示号并显示未绑定手机号
  const cached = wx.getStorageSync(SESSION_KEY) || {};
  const keepPhone =
    cached.authMode === "phone" &&
    cached.ownerId &&
    cached.ticket &&
    cached.phone;
  wx.removeStorageSync(ACCOUNT_VAULT_KEY);
  if (!keepPhone) {
    wx.removeStorageSync(SESSION_KEY);
    const app = getAppSafe();
    if (app && app.globalData) {
      app.globalData.ownerId = "";
      app.globalData.ticket = "";
      app.globalData.accountKey = "";
      app.globalData.phone = "";
      app.globalData.authMode = "";
      app.globalData.backendRole = "";
    }
  }
  wx.setStorageSync(DEMO_SCHEMA_KEY, DEMO_SCHEMA_VER);
}

function requestDemoSession(apiBase, accountKey) {
  return new Promise((resolve, reject) => {
    wx.request({
      url: `${apiBase}/auth/demo-session`,
      method: "POST",
      data: { account_key: accountKey },
      // 必须设超时：无 timeout 时后端不可达会一直挂起，配合 showLoading mask 导致全页点击无反应
      timeout: 10000,
      success: (r) => {
        if (r.statusCode >= 200 && r.statusCode < 300) resolve(r.data);
        else reject(new Error((r.data && r.data.detail) || "demo-session failed"));
      },
      fail: (e) => reject(new Error(friendlyRequestFail(e && e.errMsg, "网络异常")))
    });
  });
}

/** 仅写入演示保险库，不切换当前登录会话（手机号登录安全） */
async function ensureVaultSlot(accountKey) {
  ensureDemoSchema();
  const meta = getAccountMeta(accountKey);
  const vault = readVault();
  let slot = vault[meta.key];
  const needFresh = !slot || !slot.ownerId || !slot.ticket || !slot.stableDemo;
  if (needFresh) {
    const app = getAppSafe();
    const res = await requestDemoSession(app.globalData.apiBase || getBase(), meta.key);
    const d = res.data || {};
    slot = {
      ownerId: d.owner_id,
      ticket: d.ticket,
      userLabel: d.name || meta.name,
      role: d.role || meta.role,
      title: d.title || meta.title,
      accountKey: meta.key,
      stableDemo: true
    };
    vault[meta.key] = slot;
    writeVault(vault);
  }
  return slot;
}

function applySession(partial) {
  const app = getAppSafe();
  app.setSession(partial);
  return app.globalData;
}

function getAccountMeta(key) {
  return DEMO_ACCOUNTS.find((a) => a.key === key) || DEMO_ACCOUNTS[1];
}

function listDemoAccounts() {
  const vault = readVault();
  const current = (wx.getStorageSync(SESSION_KEY) || {}).accountKey || "staff";
  return DEMO_ACCOUNTS.map((a) => ({
    ...a,
    active: a.key === current,
    bound: !!(vault[a.key] && vault[a.key].ownerId && vault[a.key].ticket)
  }));
}

/**
 * 确保王主管 / 小李专员演示票都已签发，返回双方 ownerId（用于灌答辩数据）。
 * 只写 vault，不 switchAccount，避免把手机号登录会话冲成演示号，
 * 也避免无超时请求 + loading mask 把整页点死。
 */
async function ensureBothDemoOwners() {
  const app = getAppSafe();
  const boss = await ensureVaultSlot("boss");
  const staff = await ensureVaultSlot("staff");
  return {
    bossOwnerId: boss.ownerId,
    staffOwnerId: staff.ownerId,
    currentKey: app.globalData.accountKey || "staff",
    bossLabel: "王主管",
    staffLabel: "小李专员"
  };
}

/**
 * 切换到指定演示账号；签发稳定 owner（与后端 PC 人审同步名单一致）
 */
async function switchAccount(accountKey) {
  const meta = getAccountMeta(accountKey);
  const slot = await ensureVaultSlot(meta.key);
  return applySession({
    ownerId: slot.ownerId,
    ticket: slot.ticket,
    userLabel: slot.userLabel || meta.name,
    role: slot.role || meta.role,
    title: slot.title || meta.title,
    accountKey: meta.key,
    phone: "",
    roleLabel: "",
    backendRole: "",
    authMode: "demo"
  });
}

async function ensureDemoSession() {
  ensureDemoSchema();
  const app = getAppSafe();
  const cached = wx.getStorageSync(SESSION_KEY) || {};

  // 手机号登录优先：绝不能因 vault 里有演示号 / accountKey=staff 而切回小李演示会话
  if (app.globalData.authMode === "phone" && app.globalData.ownerId && app.globalData.ticket) {
    if (!app.globalData.phone && cached.phone) {
      app.globalData.phone = cached.phone;
    }
    return app.globalData;
  }
  if (cached.authMode === "phone" && cached.ownerId && cached.ticket) {
    return applySession({
      ownerId: cached.ownerId,
      ticket: cached.ticket,
      userLabel: cached.userLabel || "小程序用户",
      role: cached.role || "staff",
      title: cached.title || "",
      accountKey: cached.accountKey || "",
      phone: cached.phone || "",
      roleLabel: cached.roleLabel || "",
      backendRole: cached.backendRole || "",
      authMode: "phone"
    });
  }

  if (
    app.globalData.authMode !== "phone" &&
    app.globalData.ownerId &&
    app.globalData.ticket &&
    app.globalData.accountKey
  ) {
    const vault = readVault();
    const slot = vault[app.globalData.accountKey];
    if (slot && slot.stableDemo) {
      return app.globalData;
    }
  }

  // 演示会话本地缓存：直接恢复，避免无网/无 mock 时卡在 switchAccount
  if (cached.authMode === "demo" && cached.ownerId && cached.ticket) {
    return applySession({
      ownerId: cached.ownerId,
      ticket: cached.ticket,
      userLabel: cached.userLabel || "",
      role: cached.role || "staff",
      title: cached.title || "",
      accountKey: cached.accountKey || "staff",
      phone: "",
      roleLabel: cached.roleLabel || "",
      backendRole: "",
      authMode: "demo"
    });
  }

  const key = cached.accountKey || (cached.role === "boss" ? "boss" : "staff");
  return switchAccount(key);
}

function setRole(role) {
  return switchAccount(role === "boss" ? "boss" : "staff");
}

function clearAllSessions() {
  wx.removeStorageSync(SESSION_KEY);
  wx.removeStorageSync(ACCOUNT_VAULT_KEY);
  wx.removeStorageSync(DEMO_SCHEMA_KEY);
  const app = getAppSafe();
  app.globalData.ownerId = "";
  app.globalData.ticket = "";
  app.globalData.userLabel = "";
  app.globalData.role = "staff";
  app.globalData.title = "";
  app.globalData.accountKey = "";
  app.globalData.phone = "";
  app.globalData.roleLabel = "";
  app.globalData.backendRole = "";
  app.globalData.authMode = "";
}

/** —— 手机号登录（考勤与 PC 共用 ownerId）—— */

function hydrateFromStorage() {
  const app = getAppSafe();
  if (app.globalData.ownerId && app.globalData.ticket) {
    return app.globalData;
  }
  const cached = wx.getStorageSync(SESSION_KEY) || {};
  if (cached.ownerId && cached.ticket) {
    app.globalData.ownerId = cached.ownerId;
    app.globalData.ticket = cached.ticket;
    app.globalData.userLabel = cached.userLabel || "";
    app.globalData.role = cached.role || "staff";
    app.globalData.roleLabel = cached.roleLabel || "";
    app.globalData.phone = cached.phone || "";
    app.globalData.authMode = cached.authMode || (cached.phone ? "phone" : "demo");
    app.globalData.title = cached.title || "";
    app.globalData.accountKey = cached.accountKey || "";
    app.globalData.backendRole = cached.backendRole || "";
    return app.globalData;
  }
  return null;
}

async function ensurePhoneSession() {
  const s = hydrateFromStorage();
  if (s && s.authMode === "phone" && s.phone && s.ownerId && s.ticket) {
    return s;
  }
  const err = new Error("请先用手机号登录，才能与 PC 端同步打卡");
  err.code = "NEED_PHONE_LOGIN";
  throw err;
}

function isPhoneLoggedIn() {
  const s = hydrateFromStorage() || getAppSafe().globalData;
  return !!(s && s.authMode === "phone" && s.phone && s.ownerId && s.ticket);
}

/** —— 全局登录守卫（进入小程序时由首页统一鉴权；打卡 Tab 不再二次登录）—— */

const _loginInflight = {};

/**
 * 全局登录校验（并发去重：同类别同时触发只发一次 /auth/refresh）：
 * 1. 本地无会话（或仅有匿名票）→ 记录回跳目标并跳登录页，返回 null
 * 2. 本地有会话但后端校验票据失效（/auth/refresh 401）→ 清会话视为未登录，跳登录页
 * 3. 校验通过（顺带续期票据）→ 返回会话
 *
 * @param {object} [opts]
 * @param {boolean} [opts.phone] true=仅接受手机号登录会话；
 *   演示账号会话会被送往登录页（打卡 Tab 已不再调用此守卫）
 * @returns {Promise<object|null>} 会话对象；返回 null 表示已发生跳转，调用方应立即 return
 */
function requireLogin(opts) {
  const key = opts && opts.phone ? "phone" : "any";
  if (_loginInflight[key]) return _loginInflight[key];
  const p = _requireLoginOnce(opts);
  _loginInflight[key] = p;
  const cleanup = () => {
    delete _loginInflight[key];
  };
  p.then(cleanup, cleanup);
  return p;
}

async function _requireLoginOnce(opts) {
  const needPhone = !!(opts && opts.phone);
  const s = hydrateFromStorage();
  // 匿名票（issueDemoTicket 自动签发，从未真正登录）不能视为已登录：
  // 其他页面的 ensureDemoSession / request 401 兜底都会产生并持久化这种票，
  // 放行会绕过「必须登录才能进首页」。演示账号（有 accountKey）与手机号会话不受影响。
  const isAnonymous = !!s && s.authMode === "demo" && !s.accountKey && !s.phone;
  if (!s || !s.ownerId || !s.ticket || isAnonymous || (needPhone && !isPhoneLoggedIn())) {
    guard.clearSessionVerified();
    guard.redirectToLogin();
    return null;
  }
  // 短 TTL 内已通过后端校验，直接放行，避免频繁 /auth/refresh
  if (guard.isSessionVerified()) {
    return getAppSafe().globalData;
  }
  // mask:false —— 校验失败/挂起时也不应挡住页面点击；另加硬超时兜底 hide
  safeShowLoading("安全校验中", false);
  const safetyTimer = setTimeout(() => safeHideLoading(), 12000);
  let result = null;
  let failMsg = "";
  try {
    await renewTicket();
    guard.markSessionVerified();
    result = getAppSafe().globalData;
  } catch (e) {
    guard.clearSessionVerified();
    const msg = (e && e.message) || "";
    const status = e && e.statusCode;
    // 有结构化状态码时只信状态码（仅 401=票据失效；403=无权限，不清会话）；
    // 无状态码时才用文案兜底，避免 5xx 空详情被误判为票据失效而误清会话
    const invalid =
      status != null
        ? status === 401
        : _TICKET_INVALID_RE.test(msg) && !_NETWORK_FAIL_RE.test(msg);
    if (invalid) {
      // token 过期/失效：本地有缓存但后端不认 → 视为未登录
      clearSession();
      failMsg = "登录已过期，请重新登录";
      guard.redirectToLogin();
      result = null;
    } else {
      // 网络抖动 / 5xx：保留本地会话并放行。
      // 若此处仍跳登录，登录页会因本地有手机号会话立刻回跳 → 死循环白屏。
      failMsg =
        _NETWORK_FAIL_RE.test(msg) || (status != null && status >= 500)
          ? "网络异常，请检查后端连接"
          : "登录校验暂时失败，已使用本地会话";
      result = getAppSafe().globalData;
    }
  } finally {
    clearTimeout(safetyTimer);
    // 先隐藏 loading 再 toast：微信中 hideLoading 会连带关闭 toast
    safeHideLoading();
  }
  if (failMsg) {
    wx.showToast({ title: failMsg, icon: "none" });
  }
  return result;
}

/** 静默恢复：本地有缓存会话时尝试后端校验（登录页网络恢复后自动回跳用） */
async function revalidateSession() {
  const s = hydrateFromStorage();
  if (!s || !s.ownerId || !s.ticket) return false;
  // 与 requireLogin 同口径：匿名票不算已登录（当前仅登录页调用，此处防御未来新调用点）
  if (s.authMode === "demo" && !s.accountKey && !s.phone) return false;
  try {
    await renewTicket();
    guard.markSessionVerified();
    return true;
  } catch (e) {
    return false;
  }
}

/**
 * @deprecated 旧打卡登录触发逻辑已由全局守卫 requireLogin 取代。
 * 保留同步签名兼容未迁移调用点：现在同样记录回跳目标，登录后可回原页。
 */
function requirePhoneLogin() {
  if (isPhoneLoggedIn()) return true;
  guard.redirectToLogin();
  return false;
}

function goLogin() {
  guard.redirectToLogin();
}

function sendLoginCode(phone) {
  return new Promise((resolve, reject) => {
    wx.request({
      url: `${getBase()}/auth/send-code`,
      method: "POST",
      data: { phone },
      header: { "Content-Type": "application/json" },
      timeout: 20000,
      success(r) {
        if (r.statusCode >= 200 && r.statusCode < 300) {
          resolve((r.data && r.data.data) || {});
          return;
        }
        reject(new Error(formatApiError(r.data && r.data.detail, "发送验证码失败")));
      },
      fail(err) {
        reject(new Error(friendlyRequestFail(err && err.errMsg, "发送验证码失败")));
      }
    });
  });
}

/**
 * 手机号登录后的展示人设（与 PC 角色对应）：
 * - 管理员 → 管理员（交办视角）
 * - 项目经理 / 部门经理 / 产品经理 / 销售经理 → 王主管（交办）
 * - 普通员工 → 小李专员（经办）
 * 手机号本身另在「我的」页按 192****3782 脱敏展示
 */
function resolvePhoneLoginPersona(role, roleLabel, _phone) {
  const code = String(role || "employee")
    .trim()
    .toLowerCase();
  const label = String(roleLabel || "").trim();
  const adminByCode = code === "admin";
  const adminByLabel = /管理员/.test(label);
  if (adminByCode || adminByLabel) {
    return {
      userLabel: "管理员",
      title: "管理员",
      accountKey: "boss",
      role: "boss",
      backendRole: "admin"
    };
  }

  const managerByCode =
    code === "dept_manager" ||
    code === "boss" ||
    code === "product_manager" ||
    code === "sales_manager" ||
    code === "project_manager";
  const managerByLabel = /产品经理|销售经理|项目经理|部门经理/.test(label);
  if (managerByCode || managerByLabel) {
    return {
      userLabel: "王主管",
      title: label || "项目经理",
      accountKey: "boss",
      role: "boss",
      backendRole: managerByCode ? code : "project_manager"
    };
  }

  return {
    userLabel: "小李专员",
    title: label || "员工",
    accountKey: "staff",
    role: "staff",
    backendRole: code === "staff" ? "employee" : code || "employee"
  };
}

/** 按当前角色刷新展示名（已登录会话改人设后无需重登） */
function syncDisplayPersona() {
  const app = getAppSafe();
  const s = app.globalData || {};
  if (!s.ownerId || !s.ticket) return s;
  if (s.authMode !== "phone" && !s.phone) return s;
  // 用后端原始角色，避免 staff/boss 映射后丢 admin / project_manager
  const persona = resolvePhoneLoginPersona(
    s.backendRole || s.role,
    s.roleLabel || s.title,
    s.phone
  );
  if (
    persona.userLabel === s.userLabel &&
    persona.title === s.title &&
    persona.role === s.role &&
    persona.accountKey === s.accountKey &&
    (s.backendRole || "") === (persona.backendRole || "")
  ) {
    return s;
  }
  return applySession({
    userLabel: persona.userLabel,
    title: persona.title,
    role: persona.role,
    accountKey: persona.accountKey,
    roleLabel: s.roleLabel || persona.title,
    backendRole: s.backendRole || persona.backendRole
  });
}

function loginByPhone(phone, code, role) {
  return new Promise((resolve, reject) => {
    wx.request({
      url: `${getBase()}/auth/login`,
      method: "POST",
      data: { phone, code, role: role || "employee" },
      header: { "Content-Type": "application/json" },
      timeout: 20000,
      success(r) {
        if (r.statusCode >= 200 && r.statusCode < 300) {
          const d = (r.data && r.data.data) || {};
          const app = getAppSafe();
          const backendRole = d.role || role || "employee";
          const persona = resolvePhoneLoginPersona(
            backendRole,
            d.role_label || "",
            d.phone || phone
          );
          app.setSession({
            ownerId: d.owner_id,
            ticket: d.ticket,
            phone: d.phone || phone,
            userLabel: persona.userLabel,
            role: persona.role,
            roleLabel: d.role_label || persona.title || "",
            backendRole: persona.backendRole || backendRole,
            authMode: "phone",
            title: persona.title,
            accountKey: persona.accountKey,
            // 递增世代号：进行中的 issueDemoTicket 回调不得覆盖本次登录
            sessionEpoch: Number(app.globalData.sessionEpoch || 0) + 1
          });
          // 标记演示 schema，避免后续 ensureDemoSchema 误清手机号会话
          try {
            wx.setStorageSync(DEMO_SCHEMA_KEY, DEMO_SCHEMA_VER);
          } catch (e) {
            /* ignore */
          }
          // 登录成功：刚从后端拿到新票据，直接标记「已验证」，供守卫放行
          guard.markSessionVerified();
          resolve(app.globalData);
          return;
        }
        reject(new Error(formatApiError(r.data && r.data.detail, "登录失败")));
      },
      fail(err) {
        reject(new Error(friendlyRequestFail(err && err.errMsg, "登录失败")));
      }
    });
  });
}

function logout() {
  clearSession();
  clearAllSessions();
  guard.clearSessionVerified();
}

module.exports = {
  DEMO_ACCOUNTS,
  listDemoAccounts,
  switchAccount,
  ensureDemoSession,
  ensureBothDemoOwners,
  setRole,
  clearAllSessions,
  getAccountMeta,
  refreshTicket,
  renewTicket,
  request,
  ensurePhoneSession,
  isPhoneLoggedIn,
  requirePhoneLogin,
  // 全局登录守卫（首页鉴权 + 打卡复用）
  requireLogin,
  revalidateSession,
  isSessionVerified: guard.isSessionVerified,
  afterLoginRedirect: guard.navigateAfterLogin,
  redirectToLogin: guard.redirectToLogin,
  goLogin,
  sendLoginCode,
  loginByPhone,
  logout,
  resolvePhoneLoginPersona,
  syncDisplayPersona
};
