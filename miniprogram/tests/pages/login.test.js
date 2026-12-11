/**
 * pages/login/index.js 登录页单元测试
 * 覆盖：onShow 三分支（已验证回跳 / 未验证静默恢复 + 10s 节流 / 未登录停留）、
 *       onLogin 成功后回跳原目标页、参数校验
 */
const {
  createWxMock,
  createAppMock,
  seedSession
} = require("../helpers/wx-mock");

const LOGIN_PAGE = "../../pages/login/index";

let wx;
let app;
let guard;
let auth;
let pageCfg;

function loadPage() {
  global.Page = jest.fn((cfg) => {
    pageCfg = cfg;
  });
  require(LOGIN_PAGE);
}

/** 构造页面 this 上下文：原型链挂到 pageCfg，页内 this.xxx 方法均可调用 */
function makeCtx(extraData = {}) {
  const ctx = Object.create(pageCfg);
  ctx.data = { ...pageCfg.data, ...extraData };
  ctx.setData = function (patch) {
    Object.assign(ctx.data, patch);
  };
  ctx._timer = null;
  return ctx;
}

beforeEach(() => {
  jest.resetModules();
  wx = createWxMock();
  app = createAppMock(wx);
  global.wx = wx;
  global.getApp = () => app;
  global.getCurrentPages = () => [{ route: "pages/login/index", options: {} }];
  guard = require("../../utils/login_guard");
  auth = require("../../utils/auth");
  loadPage();
});

describe("登录页 onShow：回跳与静默恢复", () => {
  test("未登录：停留登录页，不回跳也不发起校验", () => {
    const redirectSpy = jest.spyOn(auth, "afterLoginRedirect");
    const revalidateSpy = jest.spyOn(auth, "revalidateSession");
    const ctx = makeCtx();

    pageCfg.onShow.call(ctx);

    expect(redirectSpy).not.toHaveBeenCalled();
    expect(revalidateSpy).not.toHaveBeenCalled();
    expect(ctx.data.apiBase).toBe(app.globalData.apiBase);
  });

  test("已登录且通过后端校验：直接回跳原目标页", () => {
    seedSession(wx, app, {
      ownerId: "o1",
      ticket: "t1",
      phone: "13800000000",
      authMode: "phone"
    });
    guard.markSessionVerified();
    const redirectSpy = jest.spyOn(auth, "afterLoginRedirect");
    const revalidateSpy = jest.spyOn(auth, "revalidateSession");
    const ctx = makeCtx();

    pageCfg.onShow.call(ctx);

    expect(redirectSpy).toHaveBeenCalledTimes(1);
    expect(revalidateSpy).not.toHaveBeenCalled();
  });

  test("已登录但未验证：静默恢复；10s 内重复 onShow 被节流", async () => {
    seedSession(wx, app, {
      ownerId: "o1",
      ticket: "t1",
      phone: "13800000000",
      authMode: "phone"
    });
    const redirectSpy = jest.spyOn(auth, "afterLoginRedirect");
    const revalidateSpy = jest
      .spyOn(auth, "revalidateSession")
      .mockResolvedValue(false);
    const ctx = makeCtx();

    pageCfg.onShow.call(ctx);
    pageCfg.onShow.call(ctx); // 10s 节流窗口内，不应二次请求

    expect(revalidateSpy).toHaveBeenCalledTimes(1);
    expect(redirectSpy).not.toHaveBeenCalled(); // 恢复失败不回跳
  });
});

describe("登录页 onLogin", () => {
  beforeEach(() => {
    jest.useFakeTimers();
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  test("手机号格式非法：弹窗提示，不发起登录", async () => {
    const loginSpy = jest.spyOn(auth, "loginByPhone");
    const ctx = makeCtx({ phoneInput: "123", codeInput: "1" });

    await pageCfg.onLogin.call(ctx);

    expect(wx.showModal).toHaveBeenCalledWith(
      expect.objectContaining({ title: "手机号无效" })
    );
    expect(loginSpy).not.toHaveBeenCalled();
  });

  test("验证码为空：弹窗提示", async () => {
    const loginSpy = jest.spyOn(auth, "loginByPhone");
    const ctx = makeCtx({ phoneInput: "13911112222", codeInput: "" });

    await pageCfg.onLogin.call(ctx);

    expect(wx.showModal).toHaveBeenCalledWith(
      expect.objectContaining({ title: "请输入验证码" })
    );
    expect(loginSpy).not.toHaveBeenCalled();
  });

  test("登录成功：回跳原目标页（不再写死回首页）", async () => {
    const redirectSpy = jest.spyOn(auth, "afterLoginRedirect").mockImplementation(() => {});
    jest
      .spyOn(auth, "loginByPhone")
      .mockResolvedValue({ ownerId: "o9", authMode: "phone" });
    const ctx = makeCtx({ phoneInput: "13911112222", codeInput: "123456" });

    await pageCfg.onLogin.call(ctx);
    jest.advanceTimersByTime(350);

    expect(auth.loginByPhone).toHaveBeenCalledWith("13911112222", "123456");
    expect(redirectSpy).toHaveBeenCalledTimes(1);
    expect(ctx.data.logging).toBe(false);
  });

  test("登录失败：弹窗提示并复位 loading", async () => {
    jest
      .spyOn(auth, "loginByPhone")
      .mockRejectedValue(new Error("验证码错误"));
    const redirectSpy = jest.spyOn(auth, "afterLoginRedirect");
    const ctx = makeCtx({ phoneInput: "13911112222", codeInput: "000000" });

    await pageCfg.onLogin.call(ctx);

    expect(wx.showModal).toHaveBeenCalledWith(
      expect.objectContaining({ title: "登录失败" })
    );
    expect(redirectSpy).not.toHaveBeenCalled();
    expect(ctx.data.logging).toBe(false);
  });
});

describe("登录页 onSendCode", () => {
  test("发送成功：展示发送提示并启动倒计时（不回填验证码）", async () => {
    jest
      .spyOn(auth, "sendLoginCode")
      .mockResolvedValue({ tip: "验证码已发送到您的手机，请查收短信", cooldown_seconds: 60, delivered: true });
    const ctx = makeCtx({ phoneInput: "13911112222" });

    await pageCfg.onSendCode.call(ctx);

    expect(auth.sendLoginCode).toHaveBeenCalledWith("13911112222");
    expect(ctx.data.demoTip).toContain("请查收短信");
    expect(ctx.data.codeInput || "").toBe("");
    expect(ctx.data.codeBtnDisabled).toBe(true);
    pageCfg.onUnload.call(ctx); // 清理倒计时定时器
  });

  test("发送失败：弹窗提示", async () => {
    jest.spyOn(auth, "sendLoginCode").mockRejectedValue(new Error("发送过于频繁"));
    const ctx = makeCtx({ phoneInput: "13911112222" });

    await pageCfg.onSendCode.call(ctx);

    expect(wx.showModal).toHaveBeenCalledWith(
      expect.objectContaining({ title: "发送失败" })
    );
    expect(ctx.data.sending).toBe(false);
  });
});

describe("登录页输入与倒计时", () => {
  test("onPhoneInput / onCodeInput：写入并裁剪空白", () => {
    const ctx = makeCtx();
    pageCfg.onPhoneInput.call(ctx, { detail: { value: " 13911112222 " } });
    pageCfg.onCodeInput.call(ctx, { detail: { value: " 1234 " } });
    expect(ctx.data.phoneInput).toBe("13911112222");
    expect(ctx.data.codeInput).toBe("1234");
  });

  test("倒计时：逐秒递减，归零后恢复按钮可用", () => {
    jest.useFakeTimers();
    const ctx = makeCtx();
    pageCfg._startCooldown.call(ctx, 2);
    expect(ctx.data.codeBtnDisabled).toBe(true);

    jest.advanceTimersByTime(1000);
    expect(ctx.data.cooldown).toBe(1);
    expect(ctx.data.codeBtnDisabled).toBe(true);

    jest.advanceTimersByTime(1000);
    expect(ctx.data.cooldown).toBe(0);
    expect(ctx.data.codeBtnDisabled).toBe(false);
    jest.useRealTimers();
  });
});
