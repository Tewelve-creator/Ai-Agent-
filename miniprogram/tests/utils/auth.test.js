/**
 * utils/auth.js 全局登录守卫单元测试
 * 覆盖：未登录拦截、匿名票封堵、演示账号/手机号会话放行、
 *       票据 401 失效清会话、5xx/网络异常保会话、TTL 放行、并发去重、
 *       revalidateSession、旧 API requirePhoneLogin、loginByPhone/sendLoginCode/logout
 */
const {
  createWxMock,
  createAppMock,
  seedSession,
  mockCurrentPages
} = require("../helpers/wx-mock");

let wx;
let app;
let guard;
let request;
let auth;

const PHONE_SESSION = {
  ownerId: "owner-phone-1",
  ticket: "ticket-old",
  phone: "13800000000",
  authMode: "phone",
  userLabel: "用户0000",
  role: "employee",
  roleLabel: "员工",
  accountKey: ""
};

const DEMO_SESSION = {
  ownerId: "owner-staff",
  ticket: "ticket-staff",
  authMode: "demo",
  accountKey: "staff",
  role: "staff",
  userLabel: "小李专员"
};

const ANON_SESSION = {
  ownerId: "owner-anon",
  ticket: "ticket-anon",
  authMode: "demo",
  accountKey: "",
  phone: "",
  userLabel: "小程序演示用户"
};

beforeEach(() => {
  jest.resetModules();
  wx = createWxMock();
  app = createAppMock(wx);
  global.wx = wx;
  global.getApp = () => app;
  mockCurrentPages([{ route: "pages/index/index", options: {} }]);
  guard = require("../../utils/login_guard");
  request = require("../../utils/request");
  auth = require("../../utils/auth");
});

describe("requireLogin：登录拦截与回跳", () => {
  test("无本地会话：记录回跳目标并跳登录页，不发任何请求", async () => {
    const r = await auth.requireLogin();
    expect(r).toBeNull();
    expect(wx.request).not.toHaveBeenCalled();
    expect(wx._storage.get("aioffice.login_redirect")).toBe("/pages/index/index");
    expect(wx.reLaunch).toHaveBeenCalledWith(
      expect.objectContaining({ url: "/pages/login/index" })
    );
  });

  test("匿名演示票（无 accountKey/phone）：视为未登录跳登录页，不发起续期", async () => {
    seedSession(wx, app, ANON_SESSION);
    const r = await auth.requireLogin();
    expect(r).toBeNull();
    expect(wx.request).not.toHaveBeenCalled();
    expect(wx.reLaunch).toHaveBeenCalled();
  });

  test("演示账号票：/auth/refresh 续期成功 → 返回会话并更新票据", async () => {
    seedSession(wx, app, DEMO_SESSION);
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: {
              code: 0,
              data: { owner_id: "owner-staff", ticket: "ticket-new", role: "staff" }
            }
          }),
        0
      )
    );
    const r = await auth.requireLogin();
    expect(r).toBe(app.globalData);
    expect(r.ticket).toBe("ticket-new");
    expect(app.setSession).toHaveBeenCalledWith(
      expect.objectContaining({ ownerId: "owner-staff", ticket: "ticket-new" })
    );
    expect(wx.reLaunch).not.toHaveBeenCalled();
  });

  test("手机号会话：校验通过返回会话", async () => {
    seedSession(wx, app, PHONE_SESSION);
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: { code: 0, data: { owner_id: "owner-phone-1", ticket: "t2" } }
          }),
        0
      )
    );
    const r = await auth.requireLogin();
    expect(r).not.toBeNull();
    expect(r.authMode).toBe("phone");
  });

  test("phone:true 严格模式 + 演示账号会话：跳登录页（考勤身份要求）", async () => {
    seedSession(wx, app, DEMO_SESSION);
    const r = await auth.requireLogin({ phone: true });
    expect(r).toBeNull();
    expect(wx.request).not.toHaveBeenCalled();
    expect(wx.reLaunch).toHaveBeenCalled();
  });
});

describe("requireLogin：票据失效 / 网络异常", () => {
  test("401 票据失效：清空本地会话并跳登录页", async () => {
    seedSession(wx, app, PHONE_SESSION);
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 401,
            data: { detail: "身份票据无效或已过期，请刷新后重试" }
          }),
        0
      )
    );
    const r = await auth.requireLogin();
    expect(r).toBeNull();
    expect(app.globalData.ownerId).toBe("");
    expect(app.globalData.authMode).toBe("");
    expect(wx.getStorageSync("aioffice.session")).toBe("");
    expect(wx.showToast).toHaveBeenCalledWith(
      expect.objectContaining({ title: "登录已过期，请重新登录" })
    );
    expect(wx.reLaunch).toHaveBeenCalled();
  });

  test("网络异常（request:fail）：不清会话、不跳登录，放行本地会话避免死循环白屏", async () => {
    seedSession(wx, app, PHONE_SESSION);
    wx.request.mockImplementation((opts) =>
      setTimeout(() => opts.fail && opts.fail({ errMsg: "request:fail timeout" }), 0)
    );
    const r = await auth.requireLogin();
    expect(r).not.toBeNull();
    expect(r.ownerId).toBe("owner-phone-1");
    expect(app.globalData.ownerId).toBe("owner-phone-1");
    expect(wx.showToast).toHaveBeenCalledWith(
      expect.objectContaining({ title: "网络异常，请检查后端连接" })
    );
    expect(wx.reLaunch).not.toHaveBeenCalled();
  });

  test("5xx 空详情：不清会话、不跳登录，放行本地会话", async () => {
    seedSession(wx, app, PHONE_SESSION);
    wx.request.mockImplementation((opts) =>
      setTimeout(() => opts.success({ statusCode: 500, data: {} }), 0)
    );
    const r = await auth.requireLogin();
    expect(r).not.toBeNull();
    expect(app.globalData.ownerId).toBe("owner-phone-1");
    expect(wx.reLaunch).not.toHaveBeenCalled();
  });
});

describe("requireLogin：TTL 与并发去重", () => {
  test("60s 验证 TTL 内二次调用直接放行，不再发请求", async () => {
    seedSession(wx, app, DEMO_SESSION);
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: { code: 0, data: { owner_id: "owner-staff", ticket: "t2" } }
          }),
        0
      )
    );
    await auth.requireLogin();
    await auth.requireLogin();
    expect(wx.request).toHaveBeenCalledTimes(1);
  });

  test("并发调用去重：同类别只发起一次 /auth/refresh", async () => {
    seedSession(wx, app, DEMO_SESSION);
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: { code: 0, data: { owner_id: "owner-staff", ticket: "t2" } }
          }),
        0
      )
    );
    const [a, b] = await Promise.all([auth.requireLogin(), auth.requireLogin()]);
    expect(a).not.toBeNull();
    expect(b).not.toBeNull();
    expect(wx.request).toHaveBeenCalledTimes(1);
  });

  test("phone 与 any 类别互不干扰去重", async () => {
    seedSession(wx, app, PHONE_SESSION);
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: { code: 0, data: { owner_id: "owner-phone-1", ticket: "t2" } }
          }),
        0
      )
    );
    await Promise.all([auth.requireLogin(), auth.requireLogin({ phone: true })]);
    expect(wx.request).toHaveBeenCalledTimes(2);
  });
});

describe("revalidateSession（登录页静默恢复）", () => {
  test("无会话返回 false 且不发请求", async () => {
    await expect(auth.revalidateSession()).resolves.toBe(false);
    expect(wx.request).not.toHaveBeenCalled();
  });

  test("匿名票返回 false（与守卫同口径）", async () => {
    seedSession(wx, app, ANON_SESSION);
    await expect(auth.revalidateSession()).resolves.toBe(false);
    expect(wx.request).not.toHaveBeenCalled();
  });

  test("手机号会话校验成功返回 true 并标记已验证", async () => {
    seedSession(wx, app, PHONE_SESSION);
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: { code: 0, data: { owner_id: "owner-phone-1", ticket: "t2" } }
          }),
        0
      )
    );
    await expect(auth.revalidateSession()).resolves.toBe(true);
    expect(guard.isSessionVerified()).toBe(true);
  });

  test("校验失败返回 false", async () => {
    seedSession(wx, app, PHONE_SESSION);
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () => opts.success({ statusCode: 401, data: { detail: "无效" } }),
        0
      )
    );
    await expect(auth.revalidateSession()).resolves.toBe(false);
    expect(guard.isSessionVerified()).toBe(false);
  });
});

describe("旧 API requirePhoneLogin / goLogin", () => {
  test("已手机号登录返回 true，不跳转", () => {
    seedSession(wx, app, PHONE_SESSION);
    expect(auth.requirePhoneLogin()).toBe(true);
    expect(wx.reLaunch).not.toHaveBeenCalled();
  });

  test("未登录返回 false 并经守卫跳登录页（记录回跳目标）", () => {
    const ok = auth.requirePhoneLogin();
    expect(ok).toBe(false);
    expect(wx._storage.get("aioffice.login_redirect")).toBe("/pages/index/index");
    expect(wx.reLaunch).toHaveBeenCalled();
  });

  test("goLogin 委托守卫跳转", () => {
    auth.goLogin();
    expect(wx.reLaunch).toHaveBeenCalledWith(
      expect.objectContaining({ url: "/pages/login/index" })
    );
  });
});

describe("loginByPhone / sendLoginCode", () => {
  test("登录成功：写入手机号会话并标记已验证", async () => {
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: {
              code: 0,
              data: {
                owner_id: "owner-new",
                ticket: "tk-new",
                phone: "13911112222",
                name: "用户2222",
                role: "employee",
                role_label: "员工"
              }
            }
          }),
        0
      )
    );
    const s = await auth.loginByPhone("13911112222", "123456");
    expect(s.authMode).toBe("phone");
    expect(s.ownerId).toBe("owner-new");
    expect(s.ticket).toBe("tk-new");
    expect(s.phone).toBe("13911112222");
    expect(s.userLabel).toBe("小李专员");
    expect(s.role).toBe("staff");
    expect(s.accountKey).toBe("staff");
    expect(wx.getStorageSync("aioffice.session").authMode).toBe("phone");
    expect(guard.isSessionVerified()).toBe(true);
  });

  test("登录成功：部门经理展示为王主管", async () => {
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: {
              code: 0,
              data: {
                owner_id: "owner-mgr",
                ticket: "tk-mgr",
                phone: "13911113333",
                name: "用户3333",
                role: "dept_manager",
                role_label: "部门经理"
              }
            }
          }),
        0
      )
    );
    const s = await auth.loginByPhone("13911113333", "123456");
    expect(s.userLabel).toBe("王主管");
    expect(s.role).toBe("boss");
    expect(s.accountKey).toBe("boss");
    expect(s.title).toBe("部门经理");
  });

  test("登录成功：项目经理展示为王主管", async () => {
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: {
              code: 0,
              data: {
                owner_id: "owner-pm",
                ticket: "tk-pm",
                phone: "13911114444",
                role: "project_manager",
                role_label: "项目经理"
              }
            }
          }),
        0
      )
    );
    const s = await auth.loginByPhone("13911114444", "123456");
    expect(s.userLabel).toBe("王主管");
    expect(s.backendRole).toBe("project_manager");
    expect(s.role).toBe("boss");
  });

  test("登录成功：管理员展示为管理员", async () => {
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: {
              code: 0,
              data: {
                owner_id: "owner-admin",
                ticket: "tk-admin",
                phone: "13911115555",
                role: "admin",
                role_label: "管理员"
              }
            }
          }),
        0
      )
    );
    const s = await auth.loginByPhone("13911115555", "123456");
    expect(s.userLabel).toBe("管理员");
    expect(s.title).toBe("管理员");
    expect(s.backendRole).toBe("admin");
    expect(s.role).toBe("boss");
  });

  test("登录失败：reject 带后端 detail 文案", async () => {
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () => opts.success({ statusCode: 400, data: { detail: "验证码错误，请确认是否为最新短信中的验证码" } }),
        0
      )
    );
    await expect(auth.loginByPhone("13911112222", "000000")).rejects.toThrow("验证码错误");
    expect(guard.isSessionVerified()).toBe(false);
  });

  test("发送验证码成功：返回 data", async () => {
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: { code: 0, data: { cooldown_seconds: 60 } }
          }),
        0
      )
    );
    await expect(auth.sendLoginCode("13911112222")).resolves.toEqual({
      cooldown_seconds: 60
    });
  });

  test("发送验证码失败：reject 带格式化错误", async () => {
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () => opts.success({ statusCode: 429, data: { detail: "发送过于频繁" } }),
        0
      )
    );
    await expect(auth.sendLoginCode("13911112222")).rejects.toThrow("发送过于频繁");
  });
});

describe("logout", () => {
  test("清除本地会话、storage 与验证标记", async () => {
    seedSession(wx, app, PHONE_SESSION);
    guard.markSessionVerified();
    wx.request.mockImplementation((opts) =>
      setTimeout(() => opts.success({ statusCode: 200, data: { code: 0, data: {} } }), 0)
    );
    await auth.revalidateSession();
    expect(guard.isSessionVerified()).toBe(true);

    auth.logout();
    expect(app.globalData.ownerId).toBe("");
    expect(wx.getStorageSync("aioffice.session")).toBe("");
    expect(auth.isPhoneLoggedIn()).toBe(false);
    expect(guard.isSessionVerified()).toBe(false);
  });
});

describe("演示账号体系（switchAccount / ensureDemoSession 等）", () => {
  function enqueueTickets(responses) {
    const queue = [...responses];
    wx.request.mockImplementation((opts) => {
      const r = queue.shift() || { statusCode: 500, data: {} };
      setTimeout(() => opts.success(r), 0);
    });
  }

  const ticketRes = (ownerId, ticket) => ({
    statusCode: 200,
    data: { code: 0, data: { owner_id: ownerId, ticket, expires_at: 999 } }
  });

  test("switchAccount 首次：向后端签发票据并写入账号保险库", async () => {
    enqueueTickets([ticketRes("owner-boss", "tk-boss")]);
    const s = await auth.switchAccount("boss");
    expect(s.role).toBe("boss");
    expect(s.userLabel).toBe("王主管");
    expect(s.authMode).toBe("demo");
    expect(s.accountKey).toBe("boss");
    const vault = wx.getStorageSync("aioffice.accounts");
    expect(vault.boss.ownerId).toBe("owner-boss");
    expect(vault.boss.ticket).toBe("tk-boss");
  });

  test("switchAccount 命中保险库缓存：不再发请求", async () => {
    wx.setStorageSync("aioffice.demo_schema", 2);
    wx.setStorageSync("aioffice.accounts", {
      staff: {
        ownerId: "owner-staff",
        ticket: "tk-staff",
        userLabel: "小李专员",
        stableDemo: true
      }
    });
    const s = await auth.switchAccount("staff");
    expect(s.ownerId).toBe("owner-staff");
    expect(wx.request).not.toHaveBeenCalled();
  });

  test("ensureDemoSession：无缓存时默认进入下属演示号", async () => {
    enqueueTickets([ticketRes("owner-staff", "tk-staff")]);
    const s = await auth.ensureDemoSession();
    expect(s.accountKey).toBe("staff");
    expect(wx.request).toHaveBeenCalledTimes(1);
  });

  test("ensureDemoSession：storage 有缓存时直接恢复，不发请求", async () => {
    wx.setStorageSync("aioffice.demo_schema", 2);
    wx.setStorageSync("aioffice.session", {
      ownerId: "owner-cached",
      ticket: "tk-cached",
      role: "boss",
      accountKey: "boss",
      authMode: "demo"
    });
    const s = await auth.ensureDemoSession();
    expect(s.ownerId).toBe("owner-cached");
    expect(s.accountKey).toBe("boss");
    expect(wx.request).not.toHaveBeenCalled();
  });

  test("ensureBothDemoOwners：签发双方票据并还原当前账号", async () => {
    enqueueTickets([ticketRes("owner-boss", "tk-boss"), ticketRes("owner-staff", "tk-staff")]);
    const ids = await auth.ensureBothDemoOwners();
    expect(ids.bossOwnerId).toBe("owner-boss");
    expect(ids.staffOwnerId).toBe("owner-staff");
    expect(ids.currentKey).toBe("staff");
    expect(wx.request).toHaveBeenCalledTimes(2); // 第三次切换命中缓存
  });

  test("setRole：切角色等价切演示账号", async () => {
    enqueueTickets([ticketRes("owner-boss", "tk-boss")]);
    const s = await auth.setRole("boss");
    expect(s.accountKey).toBe("boss");
  });

  test("ensurePhoneSession：手机号会话返回会话，否则抛 NEED_PHONE_LOGIN", async () => {
    seedSession(wx, app, PHONE_SESSION);
    await expect(auth.ensurePhoneSession()).resolves.toBe(app.globalData);
    seedSession(wx, app, DEMO_SESSION);
    await expect(auth.ensurePhoneSession()).rejects.toMatchObject({
      code: "NEED_PHONE_LOGIN"
    });
  });

  test("listDemoAccounts：返回 active / bound 标记", () => {
    wx.setStorageSync("aioffice.accounts", {
      boss: { ownerId: "o-b", ticket: "t-b" }
    });
    wx.setStorageSync("aioffice.session", { accountKey: "staff" });
    const list = auth.listDemoAccounts();
    const boss = list.find((a) => a.key === "boss");
    const staff = list.find((a) => a.key === "staff");
    expect(boss.bound).toBe(true);
    expect(staff.bound).toBe(false);
    expect(staff.active).toBe(true);
    expect(boss.active).toBe(false);
  });

  test("getAccountMeta：未知 key 回落 staff", () => {
    expect(auth.getAccountMeta("unknown").key).toBe("staff");
    expect(auth.getAccountMeta("boss").key).toBe("boss");
  });
});
