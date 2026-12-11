/**
 * utils/login_guard.js 单元测试
 * 覆盖：回跳目标记录/消费、防抖、登录页跳转、登录后回跳（tab/非tab/失败兜底）、验证标记 TTL
 */
const {
  createWxMock,
  createAppMock,
  mockCurrentPages
} = require("../helpers/wx-mock");

const LOGIN_PATH = "/pages/login/index";
const HOME_PATH = "/pages/index/index";
const REDIRECT_KEY = "aioffice.login_redirect";

let wx;
let guard;

beforeEach(() => {
  jest.resetModules();
  wx = createWxMock();
  global.wx = wx;
  global.getApp = () => createAppMock(wx);
  mockCurrentPages([{ route: "pages/index/index", options: {} }]);
  guard = require("../../utils/login_guard");
});

describe("saveLoginRedirect / consumeLoginRedirect", () => {
  test("记录当前页路径与 query 作为回跳目标", () => {
    mockCurrentPages([
      { route: "pages/index/index", options: {} },
      { route: "pages/attendance/punch", options: { type: "in" } }
    ]);
    guard.saveLoginRedirect();
    expect(wx.setStorageSync).toHaveBeenCalledWith(
      REDIRECT_KEY,
      "/pages/attendance/punch?type=in"
    );
  });

  test("当前页是登录页时不记录（避免登录后死循环回登录页）", () => {
    mockCurrentPages([{ route: "pages/login/index", options: {} }]);
    guard.saveLoginRedirect();
    expect(wx._storage.has(REDIRECT_KEY)).toBe(false);
  });

  test("页面栈为空时不记录、不抛错", () => {
    mockCurrentPages([]);
    expect(() => guard.saveLoginRedirect()).not.toThrow();
    expect(wx._storage.has(REDIRECT_KEY)).toBe(false);
  });

  test("consumeLoginRedirect 取出后一次性清除", () => {
    wx.setStorageSync(REDIRECT_KEY, "/pages/task/index");
    expect(guard.consumeLoginRedirect()).toBe("/pages/task/index");
    expect(guard.consumeLoginRedirect()).toBe("");
    expect(wx.removeStorageSync).toHaveBeenCalledWith(REDIRECT_KEY);
  });
});

describe("redirectToLogin", () => {
  test("记录回跳目标并 reLaunch 到登录页（清空页面栈，不可回退）", () => {
    mockCurrentPages([{ route: "pages/mine/index", options: {} }]);
    guard.redirectToLogin();
    expect(wx._storage.get(REDIRECT_KEY)).toBe("/pages/mine/index");
    expect(wx.reLaunch).toHaveBeenCalledWith(
      expect.objectContaining({ url: LOGIN_PATH })
    );
  });

  test("1.5s 防抖窗口内重复触发：只跳转一次，保留首次回跳目标", () => {
    mockCurrentPages([{ route: "pages/attendance/punch", options: { type: "out" } }]);
    guard.redirectToLogin();
    mockCurrentPages([{ route: "pages/index/index", options: {} }]);
    guard.redirectToLogin(); // 防抖窗口内被吞掉
    expect(wx.reLaunch).toHaveBeenCalledTimes(1);
    expect(wx._storage.get(REDIRECT_KEY)).toBe("/pages/attendance/punch?type=out");
  });
});

describe("navigateAfterLogin", () => {
  test("tabBar 页：switchTab 基础路径（剥离 query）", () => {
    wx.setStorageSync(REDIRECT_KEY, "/pages/attendance/index?from=login");
    guard.navigateAfterLogin();
    expect(wx.switchTab).toHaveBeenCalledWith(
      expect.objectContaining({ url: "/pages/attendance/index" })
    );
    // 一次性消费
    expect(guard.consumeLoginRedirect()).toBe("");
  });

  test("非 tabBar 页：redirectTo 完整路径（含 query）", () => {
    wx.setStorageSync(REDIRECT_KEY, "/pages/attendance/punch?type=in");
    guard.navigateAfterLogin();
    expect(wx.redirectTo).toHaveBeenCalledWith(
      expect.objectContaining({ url: "/pages/attendance/punch?type=in" })
    );
  });

  test("无记录：回首页", () => {
    guard.navigateAfterLogin();
    expect(wx.switchTab).toHaveBeenCalledWith(
      expect.objectContaining({ url: HOME_PATH })
    );
  });

  test("switchTab 失败：兜底 reLaunch 首页", () => {
    wx.setStorageSync(REDIRECT_KEY, "/pages/task/index");
    wx.switchTab.mockImplementation((o) => o.fail && o.fail({ errMsg: "fail" }));
    guard.navigateAfterLogin();
    expect(wx.reLaunch).toHaveBeenCalledWith(
      expect.objectContaining({ url: HOME_PATH })
    );
  });

  test("redirectTo 失败：兜底 reLaunch 首页", () => {
    wx.setStorageSync(REDIRECT_KEY, "/pages/drafts/detail?id=1");
    wx.redirectTo.mockImplementation((o) => o.fail && o.fail({ errMsg: "fail" }));
    guard.navigateAfterLogin();
    expect(wx.reLaunch).toHaveBeenCalledWith(
      expect.objectContaining({ url: HOME_PATH })
    );
  });
});

describe("会话验证标记（进程内 TTL）", () => {
  test("初始未验证", () => {
    expect(guard.isSessionVerified()).toBe(false);
  });

  test("标记后验证通过，清除后失效", () => {
    guard.markSessionVerified();
    expect(guard.isSessionVerified()).toBe(true);
    guard.clearSessionVerified();
    expect(guard.isSessionVerified()).toBe(false);
  });

  test("超过 TTL(5min) 后视为未验证，TTL 内仍有效", () => {
    guard.markSessionVerified();
    jest.spyOn(Date, "now").mockReturnValue(Date.now() + 4 * 60 * 1000);
    expect(guard.isSessionVerified()).toBe(true);
    jest.spyOn(Date, "now").mockReturnValue(Date.now() + 301 * 1000);
    expect(guard.isSessionVerified()).toBe(false);
    Date.now.mockRestore();
  });
});
