/**
 * utils/request.js 单元测试（登录相关链路）
 * 覆盖：请求头注入、renewTicket 成功/失败（statusCode 附加）、
 *       phone 模式 401 → 续期失败清会话并跳登录、demo 模式 401 → 匿名票兜底重试、
 *       重试仅一次
 */
const {
  createWxMock,
  createAppMock,
  seedSession
} = require("../helpers/wx-mock");

let wx;
let app;
let request;
let guard;

beforeEach(() => {
  jest.resetModules();
  wx = createWxMock();
  app = createAppMock(wx);
  global.wx = wx;
  global.getApp = () => app;
  global.getCurrentPages = () => [{ route: "pages/task/index", options: {} }];
  guard = require("../../utils/login_guard");
  request = require("../../utils/request");
});

describe("request：请求头与会话注入", () => {
  test("已登录请求自动携带 X-Owner-Id / X-Owner-Ticket", async () => {
    seedSession(wx, app, {
      ownerId: "owner-a",
      ticket: "ticket-a",
      phone: "13800000000",
      authMode: "phone"
    });
    wx.request.mockImplementation((opts) =>
      setTimeout(() => opts.success({ statusCode: 200, data: { code: 0 } }), 0)
    );
    const res = await request.request({ url: "/attendance/today" });
    expect(res.code).toBe(0);
    const call = wx.request.mock.calls[0][0];
    expect(call.url).toBe("http://127.0.0.1:8000/api/v1/attendance/today");
    expect(call.header["X-Owner-Id"]).toBe("owner-a");
    expect(call.header["X-Owner-Ticket"]).toBe("ticket-a");
    expect(call.header["X-Request-Id"]).toMatch(/^mp_/);
  });
});

describe("renewTicket", () => {
  test("成功：调用 /auth/refresh 并通过 setSession 更新票据", async () => {
    seedSession(wx, app, {
      ownerId: "owner-a",
      ticket: "old",
      authMode: "phone",
      role: "employee"
    });
    wx.request.mockImplementation((opts) =>
      setTimeout(
        () =>
          opts.success({
            statusCode: 200,
            data: {
              code: 0,
              data: { owner_id: "owner-a", ticket: "new-ticket", role: "employee" }
            }
          }),
        0
      )
    );
    const d = await request.renewTicket();
    expect(d.ticket).toBe("new-ticket");
    expect(app.globalData.ticket).toBe("new-ticket");
    const call = wx.request.mock.calls[0][0];
    expect(call.url).toContain("/auth/refresh");
    expect(call.data).toEqual({ owner_id: "owner-a", ticket: "old" });
  });

  test("401：reject 的错误对象携带 statusCode=401", async () => {
    seedSession(wx, app, { ownerId: "owner-a", ticket: "old", authMode: "phone" });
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
    await expect(request.renewTicket()).rejects.toMatchObject({
      statusCode: 401
    });
  });

  test("未登录（无票据）：直接 reject", async () => {
    await expect(request.renewTicket()).rejects.toThrow("未登录");
    expect(wx.request).not.toHaveBeenCalled();
  });
});

describe("request：401 自愈链路", () => {
  test("phone 模式：票据失效且续期失败 → 清会话 + 守卫跳登录 + reject", async () => {
    seedSession(wx, app, {
      ownerId: "owner-p",
      ticket: "tk",
      phone: "13800000000",
      authMode: "phone"
    });
    enqueueAll([
      { statusCode: 401, data: { detail: "身份票据无效或已过期" } }, // 业务请求
      { statusCode: 401, data: { detail: "身份票据无效或已过期" } } // /auth/refresh
    ]);
    await expect(request.request({ url: "/attendance/today" })).rejects.toThrow(
      "身份票据无效或已过期"
    );
    expect(app.globalData.ownerId).toBe("");
    expect(wx.getStorageSync("aioffice.session")).toBe("");
    expect(wx.reLaunch).toHaveBeenCalledWith(
      expect.objectContaining({ url: "/pages/login/index" })
    );
    // 回跳目标记录了当前页面
    expect(wx._storage.get("aioffice.login_redirect")).toBe("/pages/task/index");
  });

  test("phone 模式：续期成功后自动重放原请求", async () => {
    seedSession(wx, app, {
      ownerId: "owner-p",
      ticket: "old",
      phone: "13800000000",
      authMode: "phone"
    });
    enqueueAll([
      { statusCode: 401, data: { detail: "已过期" } }, // 业务请求（旧票）
      { statusCode: 200, data: { code: 0, data: { owner_id: "owner-p", ticket: "new" } } }, // refresh
      { statusCode: 200, data: { code: 0, data: { ok: 1 } } } // 重放
    ]);
    const res = await request.request({ url: "/attendance/today" });
    expect(res.data.ok).toBe(1);
    // 第三次请求携带续期后的新票据
    expect(wx.request.mock.calls[2][0].header["X-Owner-Ticket"]).toBe("new");
  });

  test("403 权限拒绝：不续期、不清会话、不跳登录", async () => {
    seedSession(wx, app, {
      ownerId: "owner-p",
      ticket: "tk",
      phone: "13800000000",
      authMode: "phone"
    });
    enqueueAll([
      { statusCode: 403, data: { detail: "当前角色缺少权限：agent:workflow" } }
    ]);
    await expect(request.request({ url: "/workflow/pending-reviews?limit=20" })).rejects.toThrow(
      /缺少权限|HTTP 403/
    );
    expect(app.globalData.ownerId).toBe("owner-p");
    expect(app.globalData.ticket).toBe("tk");
    expect(wx.reLaunch).not.toHaveBeenCalled();
    // 只发业务请求，不走 /auth/refresh
    expect(wx.request).toHaveBeenCalledTimes(1);
  });

  test("重试仅一次：重放仍 401 时直接 reject，不再循环", async () => {
    seedSession(wx, app, {
      ownerId: "owner-p",
      ticket: "old",
      phone: "13800000000",
      authMode: "phone"
    });
    enqueueAll([
      { statusCode: 401, data: { detail: "已过期" } },
      { statusCode: 200, data: { code: 0, data: { owner_id: "owner-p", ticket: "new" } } },
      { statusCode: 401, data: { detail: "又过期了" } }
    ]);
    await expect(request.request({ url: "/attendance/today" })).rejects.toThrow(
      "又过期了"
    );
    expect(wx.request).toHaveBeenCalledTimes(3);
  });

  test("demo 模式：续期失败自动降级匿名票并重放成功", async () => {
    seedSession(wx, app, {
      ownerId: "owner-demo",
      ticket: "tk-demo",
      authMode: "demo",
      accountKey: "staff"
    });
    enqueueAll([
      { statusCode: 401, data: { detail: "已过期" } }, // 业务请求
      { statusCode: 401, data: { detail: "已过期" } }, // refresh（demo 亦走 renew）
      {
        statusCode: 200,
        data: {
          code: 0,
          data: { owner_id: "owner-anon", ticket: "anon-ticket", expires_at: 1 }
        }
      }, // /auth/ticket 匿名票
      { statusCode: 200, data: { code: 0, data: { ok: 1 } } } // 重放
    ]);
    const res = await request.request({ url: "/task/list" });
    expect(res.data.ok).toBe(1);
    expect(wx.request.mock.calls[3][0].header["X-Owner-Id"]).toBe("owner-anon");
    expect(wx.request.mock.calls[3][0].header["X-Owner-Ticket"]).toBe("anon-ticket");
  });
});

describe("issueDemoTicket / refreshTicket（演示链路）", () => {
  test("issueDemoTicket 成功：写入匿名演示会话并返回票据数据", async () => {
    enqueueAll([
      {
        statusCode: 200,
        data: { code: 0, data: { owner_id: "anon-1", ticket: "anon-tk" } }
      }
    ]);
    const d = await request.issueDemoTicket();
    expect(d.owner_id).toBe("anon-1");
    expect(app.globalData.authMode).toBe("demo");
    expect(app.globalData.ownerId).toBe("anon-1");
    expect(app.globalData.ticket).toBe("anon-tk");
  });

  test("refreshTicket（deprecated）：phone 模式转发 renewTicket", async () => {
    seedSession(wx, app, {
      ownerId: "owner-p",
      ticket: "old",
      phone: "13800000000",
      authMode: "phone"
    });
    enqueueAll([
      {
        statusCode: 200,
        data: { code: 0, data: { owner_id: "owner-p", ticket: "new" } }
      }
    ]);
    const d = await request.refreshTicket();
    expect(d.ticket).toBe("new");
    expect(wx.request.mock.calls[0][0].url).toContain("/auth/refresh");
  });

  test("refreshTicket（deprecated）：非 phone 模式清会话后签发匿名票", async () => {
    seedSession(wx, app, {
      ownerId: "owner-demo",
      ticket: "tk",
      authMode: "demo",
      accountKey: "staff"
    });
    enqueueAll([
      {
        statusCode: 200,
        data: { code: 0, data: { owner_id: "anon-2", ticket: "anon-tk2" } }
      }
    ]);
    const d = await request.refreshTicket();
    expect(d.owner_id).toBe("anon-2");
    expect(app.globalData.authMode).toBe("demo");
    expect(app.globalData.ticket).toBe("anon-tk2");
  });

  test("issueDemoTicket 网络失败：reject 带友好文案", async () => {
    enqueueAll([{ fail: { errMsg: "request:fail timeout" } }]);
    await expect(request.issueDemoTicket()).rejects.toThrow();
  });
});

describe("formatApiError / friendlyRequestFail", () => {
  test("字符串 detail 原样透传", () => {
    expect(request.formatApiError("手机号格式不正确", "默认")).toBe("手机号格式不正确");
  });

  test("HTML 或超长 detail 回退默认文案", () => {
    expect(request.formatApiError("<html>bad", "默认")).toBe("默认");
    expect(request.formatApiError("x".repeat(200), "默认")).toBe("默认");
  });

  test("数组 detail：拼接各项 msg/message", () => {
    const out = request.formatApiError(
      [{ msg: "字段A必填" }, { message: "字段B非法" }, "", null],
      "默认"
    );
    expect(out).toBe("字段A必填；字段B非法");
  });

  test("对象 detail：优先 message → msg → detail", () => {
    expect(request.formatApiError({ message: "m1" }, "默认")).toBe("m1");
    expect(request.formatApiError({ msg: "m2" }, "默认")).toBe("m2");
    expect(request.formatApiError({ detail: "m3" }, "默认")).toBe("m3");
    expect(request.formatApiError(null, "默认")).toBe("默认");
  });

  test("域名不在合法列表：给出配置指引", () => {
    const msg = request.friendlyRequestFail("request:fail url not in domain list", "网络异常");
    expect(msg).toContain("合法域名");
  });

  test("连接被拒：提示后端连接排查", () => {
    const msg = request.friendlyRequestFail("request:fail ERR_CONNECTION_REFUSED", "网络异常");
    expect(msg).toContain("连不上后端");
  });

  test("超时：提示检查 apiBase / WiFi", () => {
    const msg = request.friendlyRequestFail("request:fail timeout", "网络异常");
    expect(msg).toContain("请求超时");
    expect(msg).toContain("apiBase");
  });

  test("未知错误：透传 errMsg 或 fallback", () => {
    expect(request.friendlyRequestFail("some error", "兜底")).toBe("some error");
    expect(request.friendlyRequestFail("", "兜底")).toBe("兜底");
  });
});

/** 按调用顺序入队响应（request() 内部为同步 success 回调亦可） */
function enqueueAll(responses) {
  const queue = [...responses];
  wx.request.mockImplementation((opts) => {
    const r = queue.shift() || { statusCode: 500, data: {} };
    setTimeout(() => {
      if (r.fail) opts.fail && opts.fail(r.fail);
      else opts.success && opts.success(r);
    }, 0);
  });
}
